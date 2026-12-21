"""Two independent HTTP applications sharing only the backend."""

import asyncio
import gzip
import json
import logging
import mimetypes
import os
import signal
import time
import zipfile
from functools import lru_cache
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, web
from PIL import Image

from . import stream
from .auth import Auth, allowed, digest, rpc
from .storage import MB, ROOT, Store, archive, decode, optimize, require, unpack

LOG = logging.getLogger(__name__)
PREVIEW = """<!doctype html><meta charset="utf-8"><script>
window.addEventListener("message", function(e) {
  if(e.source!==window.parent || typeof e.data!=="string") return;
  if(!e.data.startsWith("data:text/html;base64,")) return;
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox","allow-scripts");
  frame.referrerPolicy="no-referrer";
  frame.style.cssText="position:fixed;inset:0;border:0;width:100%;height:100%";
  frame.src=e.data;
  document.body.appendChild(frame);
}, {once:true});
</script><body></body>"""
PREVIEW_CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' data:; "
    "style-src 'unsafe-inline' data:; img-src data:; font-src data:; media-src data:; "
    "frame-ancestors 'self'; base-uri 'none'; form-action 'none'; connect-src 'none'; frame-src data:"
)
INGRESS = "172.30.32.2"
SUPERVISOR_WS = "ws://supervisor/core/websocket"
ADMIN_CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-src 'self'; connect-src 'self'; img-src data: 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
DENIED = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; sandbox"


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
        zipfile.BadZipFile,
        RuntimeError,
        Image.DecompressionBombError,
    ):
        return web.json_response(
            {"error": "Ungültige Anfrage, Dateiformat oder veralteter Stand"},
            status=400,
        )
    except (TimeoutError, ClientError, OSError):
        return web.json_response(
            {"error": "Dienst vorübergehend nicht erreichbar"}, status=503
        )
    except Exception as exc:  # noqa: BLE001 - prevent exception payloads entering access logs
        LOG.error("Request failed (%s)", type(exc).__name__)
        return web.json_response({"error": "Interner Fehler"}, status=500)


def app(admin=False):
    application = web.Application(
        middlewares=[errors], client_max_size=90 * MB if admin else 8192
    )

    async def secure(request, response):
        h = response.headers
        h.setdefault("Cache-Control", "no-store")
        h.setdefault("Content-Security-Policy", ADMIN_CSP if admin else DENIED)
        h["Referrer-Policy"] = "no-referrer"
        h["X-Content-Type-Options"] = "nosniff"
        if not admin:
            h["Cross-Origin-Resource-Policy"] = "same-origin"
            h["Cross-Origin-Opener-Policy"] = "same-origin"
            h["X-Frame-Options"] = "DENY"

    application.on_response_prepare.append(secure)
    return application


@lru_cache(maxsize=64)
def compressed(data):
    return gzip.compress(data, compresslevel=5, mtime=0)


def static(request, path, data, csp):
    headers = {
        "Cache-Control": "private, no-cache, must-revalidate",
        "Vary": "Accept-Encoding",
        "Content-Security-Policy": csp,
    }
    if (
        path.endswith((".html", ".css", ".js"))
        and "gzip" in request.headers.get("Accept-Encoding", "")
        and len(data) > 512
    ):
        data = compressed(data)
        headers["Content-Encoding"] = "gzip"
    import hashlib

    headers["ETag"] = '"' + hashlib.sha256(data).hexdigest() + '"'
    if request.headers.get("If-None-Match") == headers["ETag"]:
        raise web.HTTPNotModified(headers=headers)
    return web.Response(
        body=data,
        headers=headers,
        content_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
    )


class Server:
    def __init__(self, store, options, http, supervisor):
        self.store, self.http, self.supervisor = store, http, supervisor
        self.clients = {}
        self.auth = Auth(store, options, http, self.disconnect)
        self.admin = app(True)
        self.public = app()
        self.admin.router.add_route("*", "/{path:.*}", self.ingress)
        r = self.public.router
        r.add_get("/health", self.health)
        r.add_get("/callback", self.auth.callback)
        r.add_get("/client.js", self.library)
        r.add_get("/dashboard/{key}/{path:.*}", self.dashboard)
        r.add_post("/dashboard/{key}/logout", self.logout)
        self.client_js = (ROOT / "client.js").read_bytes()
        self.files = {
            p.name: p.read_bytes()
            for p in (ROOT / "admin").iterdir()
            if p.suffix in (".html", ".css", ".js", ".svg")
        }

    async def health(self, request):
        self.store.db.execute("SELECT 1")
        return web.Response(text="ok")

    async def library(self, request):
        return static(request, "client.js", self.client_js, DENIED)

    async def disconnect(self, sid, code):
        await asyncio.gather(
            *(
                ws.close(code=code)
                for ws, (owner, _) in list(self.clients.items())
                if owner == sid
            )
        )

    async def monitor(self):
        while True:
            await asyncio.sleep(15)
            active = {sid for sid, _ in self.clients.values()}

            async def check(sid, s, active=active):
                try:
                    if s["expires"] <= time.time():
                        await self.auth.revoke(sid)
                    elif sid in active:
                        await self.auth.ensure(sid, s["dashboard"])
                except web.HTTPForbidden:
                    await self.disconnect(sid, 4403)
                except web.HTTPUnauthorized:
                    await self.disconnect(sid, 4401)
                except Exception:  # noqa: BLE001 - fail closed on every revalidation failure
                    await self.disconnect(sid, 1013)

            await asyncio.gather(
                *(check(sid, s) for sid, s in list(self.store.sessions.items()))
            )

    async def users(self, api):
        users = await api("config/auth/list")
        return {
            u["id"]: {
                "id": u["id"],
                "name": u.get("name") or u["id"],
                "admin": bool(
                    u.get("is_owner") or "system-admin" in u.get("group_ids", [])
                ),
            }
            for u in users
            if u.get("is_active") and not u.get("system_generated")
        }

    async def catalog(self, api, users):
        states = await api("get_states")
        areas = {
            a["area_id"]: a["name"] for a in await api("config/area_registry/list")
        }
        devices = {d["id"]: d for d in await api("config/device_registry/list")}
        registry = {e["entity_id"]: e for e in await api("config/entity_registry/list")}
        result = []
        for item in states:
            entity = item["entity_id"]
            record = registry.get(entity, {})
            device = devices.get(record.get("device_id"), {})
            a = item["attributes"]
            result.append(
                {
                    "entity": entity,
                    "name": a.get("friendly_name") or entity,
                    "device": device.get("name_by_user") or device.get("name") or "",
                    "area": areas.get(
                        record.get("area_id") or device.get("area_id"), ""
                    ),
                    "attributes": [k for k in a if not stream.PRIVATE.search(k)],
                }
            )
        return web.json_response({"users": list(users.values()), "entities": result})

    async def ingress(self, request):
        uid = request.headers.get("X-Remote-User-Id")
        if request.remote != INGRESS or not uid:
            raise web.HTTPForbidden()
        path = request.match_info["path"] or "index.html"
        if request.method == "POST":
            if (
                path != "api"
                or request.headers.get("X-Wallpanel") != "1"
                or request.content_type != "application/json"
            ):
                raise web.HTTPForbidden()
        elif request.method != "GET":
            raise web.HTTPForbidden()
        async with rpc(self.http, SUPERVISOR_WS, self.supervisor) as api:
            users = await self.users(api)
            if not users.get(uid, {}).get("admin"):
                raise web.HTTPForbidden()
            if path == "api/catalog":
                return await self.catalog(api, users)
        if request.method == "POST":
            return await self.write(await request.json())
        if path == "preview":
            return web.Response(
                text=PREVIEW,
                content_type="text/html",
                headers={"Content-Security-Policy": PREVIEW_CSP},
            )
        if path in self.files:
            return web.Response(
                body=self.files[path], content_type=mimetypes.guess_type(path)[0]
            )
        store = self.store
        docs = store.boards()
        if path == "api":
            clients = [c.copy() for _, c in self.clients.values()]
            sessions = [
                {k: s[k] for k in ("id", "user", "dashboard", "expires", "blocked")}
                for s in store.sessions.values()
            ]
            dashboards = []
            for key, doc in docs.items():
                origin = self.auth.origins.get(key)
                dashboards.append(
                    {
                        "id": key,
                        "name": doc["manifest"]["name"],
                        "enabled": doc["enabled"],
                        "published": bool(doc["live"]),
                        "updated": doc["updated"],
                        "url": origin + "/dashboard/" + key + "/" if origin else "",
                        "clients": sum(c["dashboard"] == key for c in clients),
                    }
                )
            return web.json_response(
                {
                    "dashboards": dashboards,
                    "sessions": sessions,
                    "clients": clients,
                    "ha": True,
                    "shared": store.docs["@"]["files"],
                    "sharedVersions": store.versions("@"),
                }
            )
        prefix, _, key = path.partition("/")
        if prefix == "api" and key in docs:
            doc = docs[key]
            return web.json_response(
                {
                    "manifest": doc["manifest"],
                    "files": doc["files"],
                    "revision": doc["revision"],
                    "versions": store.versions(key),
                }
            )
        if prefix == "export" and (not key or key in docs):
            items = [
                (d["manifest"], d["files"])
                for k, d in docs.items()
                if not key or k == key
            ]
            data = await asyncio.to_thread(
                archive, items, store.docs["@"]["files"], bool(key)
            )
            return web.Response(
                body=data,
                content_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{key or "wallpanel"}.zip"'
                },
            )
        raise web.HTTPNotFound()

    async def write(self, b):
        op = b["op"]
        if op == "optimize":
            data = await asyncio.to_thread(
                optimize, decode(b["data"]), b["width"], b["height"]
            )
            return web.json_response({"ok": True, "data": data})
        if op in ("block", "revoke"):
            sid = next(
                (k for k, v in self.store.sessions.items() if v["id"] == b["id"]), None
            )
            require(sid)
            if op == "revoke":
                await self.auth.revoke(sid)
            else:
                require(type(b["blocked"]) is bool)
                self.store.session(
                    sid, dict(self.store.sessions[sid], blocked=b["blocked"])
                )
                await self.disconnect(sid, 4403)
            return web.json_response({"ok": True})
        items = (
            await asyncio.to_thread(unpack, decode(b["data"]))
            if op == "import"
            else None
        )
        before = self.store.boards()
        key, changes = self.store.change(b, items)
        for sid, s in list(self.store.sessions.items()):
            k = s["dashboard"]
            if k not in changes:
                continue
            doc = changes[k]
            if doc.get("deleted") or op == "import":
                await self.auth.revoke(sid)
            elif (
                not doc["enabled"]
                or not allowed(doc["manifest"], s["user"], s["admin"])[0]
            ):
                await self.disconnect(sid, 4403)
            elif before.get(k, {}).get("live") != doc["live"]:
                await self.disconnect(sid, 4410)
            else:
                await self.disconnect(sid, 1012)
        return web.json_response({"ok": True, "id": key})

    async def logout(self, request):
        key = request.match_info["key"]
        if request.headers.get("Origin") != self.auth.origin(request, key):
            raise web.HTTPForbidden()
        sid = digest(self.auth.read(request, key, "sid"))
        if self.store.sessions.get(sid, {}).get("dashboard") == key:
            await self.auth.revoke(sid)
        response = web.Response(status=204)
        self.auth.cookie(response, key, "sid", "", 0)
        return response

    async def dashboard(self, request):
        key, path = request.match_info["key"], request.match_info["path"]
        origin = self.auth.origin(request, key)
        doc = self.store.boards().get(key)
        if not doc or not doc["enabled"] or not doc["live"]:
            raise web.HTTPNotFound()
        if path == "ws" and request.headers.get("Origin") != origin:
            raise web.HTTPForbidden()
        sid = digest(self.auth.read(request, key, "sid"))
        try:
            s, doc, control = await self.auth.ensure(sid, key)
        except web.HTTPUnauthorized:
            if not path:
                raise self.auth.start(key)
            raise
        m = doc["manifest"]
        if path == "ws":
            if sum(owner == sid for owner, _ in self.clients.values()) >= 8:
                raise web.HTTPTooManyRequests()
            ws = web.WebSocketResponse(max_msg_size=4096, heartbeat=45, compress=False)
            await ws.prepare(request)
            now = time.time()
            stats = {
                "dashboard": key,
                "user": s["user"],
                "agent": request.headers.get("User-Agent", "")[:250],
                "connected": now,
                "last": now,
                "messages": 0,
                "bytes": 0,
                "reconnects": s["connections"],
                "errors": 0,
                "online": False,
            }
            s["connections"] += 1
            self.clients[ws] = sid, stats

            def valid():
                return (
                    self.store.sessions.get(sid) is s
                    and s["expires"] > time.time()
                    and self.store.docs.get(key) is doc
                    and allowed(m, s["user"], s["admin"]) == (True, control)
                )

            try:
                if not valid():
                    await ws.close(code=4403)
                else:
                    await stream.serve(
                        ws, self.http, self.auth.ha, s, m, control, stats, valid
                    )
            finally:
                self.clients.pop(ws, None)
            return ws
        if path.startswith("cover/"):
            data = await stream.cover(self.http, self.auth.ha, s, m, path[6:])
            return web.Response(body=data, content_type="image/jpeg")
        path = path or "index.html"
        data = (
            self.store.docs["@"]["files"].get(path[7:])
            if path.startswith("shared/")
            else doc["live"].get(path)
        )
        if data is None:
            raise web.HTTPNotFound()
        ws_origin = origin.replace("http", "ws", 1)
        csp = (
            "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "object-src 'none'; form-action 'none'; worker-src 'none'; connect-src 'self' "
            + ws_origin
        )
        return static(
            request, path, decode(data), DENIED if path.endswith(".svg") else csp
        )


async def main():
    os.umask(0o077)
    options = json.loads(await asyncio.to_thread(Path("/data/options.json").read_text))
    store = Store("/data/wallpanel.sqlite3")
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with ClientSession(
        timeout=ClientTimeout(total=25), cookie_jar=DummyCookieJar()
    ) as http:
        server = Server(store, options, http, os.environ["SUPERVISOR_TOKEN"])
        runners = []
        for application, port in ((server.admin, 8099), (server.public, 9128)):
            runner = web.AppRunner(application, access_log=None, shutdown_timeout=5)
            await runner.setup()
            await web.TCPSite(runner, "0.0.0.0", port).start()
            runners.append(runner)
        task = asyncio.create_task(server.monitor())
        LOG.warning("Wallpanel ready")
        await stop.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.gather(*(ws.close(code=1001) for ws in list(server.clients)))
        for runner in runners:
            await runner.cleanup()
    store.db.close()


if __name__ == "__main__":
    asyncio.run(main())
