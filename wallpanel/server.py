"""Two independent HTTP applications sharing only the backend."""

import asyncio
import gzip
import hmac
import json
import logging
import mimetypes
import os
import re
import signal
import time
import zipfile
from functools import lru_cache
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, web
from PIL import Image

from . import documentation, library, longpress, stream, todos
from .auth import Auth, allowed, digest, reject_embedded_login, rpc
from .intercom import Intercom
from .isolation import FRAME, binding, frame_policy, shell
from .storage import MB, ROOT, Store, archive, decode, optimize, require, unpack

LOG = logging.getLogger(__name__)


def stream_manifest(manifest, origin):
    """Only trusted HTTPS dashboard origins may request an alarm challenge."""
    rows = manifest.get("entities", [])
    if origin.startswith("https://") or not any("alarm" in row for row in rows):
        return manifest
    return dict(
        manifest,
        entities=[
            {key: value for key, value in row.items() if key != "alarm"}
            if "alarm" in row
            else row
            for row in rows
        ],
    )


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
            frame = request.path.startswith("/frame/")
            h["Cross-Origin-Resource-Policy"] = (
                "cross-origin"
                if frame or request.path == "/client.js"
                else "same-origin"
            )
            if frame and request.path.endswith((".woff", ".woff2", ".ttf", ".otf")):
                h["Access-Control-Allow-Origin"] = "null"
            h.setdefault(
                "Permissions-Policy",
                "camera=(), microphone=(), geolocation=(), payment=()",
            )
            h["Cross-Origin-Opener-Policy"] = "same-origin"
            h["X-Frame-Options"] = "SAMEORIGIN" if frame else "DENY"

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
        self.grants = {}
        self.auth = Auth(store, options, http, self.disconnect)
        self.admin = app(True)
        self.public = app()
        self.admin.router.add_route("*", "/{path:.*}", self.ingress)
        self.intercom = Intercom(self, options)
        r = self.public.router
        r.add_get("/health", self.health)
        r.add_get("/callback", self.auth.callback)
        r.add_get("/client.js", self.library)
        r.add_get(FRAME + "{path:.*}", self.frame)
        r.add_get("/dashboard/{key}/{path:.*}", self.dashboard)
        r.add_post("/dashboard/{key}/{path:report}", self.dashboard)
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
            for tag, (sid, deadline) in list(self.grants.items()):
                if sid not in self.store.sessions or (
                    deadline < time.monotonic() and sid not in active
                ):
                    self.grants.pop(tag, None)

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
        notes = documentation.ROUTE.fullmatch(path)
        tasks = todos.ROUTE.fullmatch(path)
        if request.method == "POST":
            if (
                (
                    path not in ("api", library.ROUTE, "api/intercom")
                    and not notes
                    and not tasks
                )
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
            if path == "api/intercom":
                return await self.intercom.management.handle(request, api)
            if path == "api/catalog":
                return await self.catalog(api, users)
        if path == library.ROUTE:
            return await library.handle(request, self.store)
        if notes:
            return await documentation.handle(request, self.store, notes[1])
        if tasks:
            return await todos.admin(request, self.store, tasks[1], self.auth.base_url)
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
            open_todos = todos.counts(store.db)
            for key, doc in docs.items():
                origin = self.auth.base_url if doc["enabled"] and doc["live"] else ""
                dashboards.append(
                    {
                        "id": key,
                        "name": doc["manifest"]["name"],
                        "enabled": doc["enabled"],
                        "published": bool(doc["live"]),
                        "open_todos": open_todos.get(key, 0),
                        "updated": doc["updated"],
                        "url": origin + "/dashboard/" + key + "/" if origin else "",
                        "clients": sum(c["dashboard"] == key for c in clients),
                    }
                )
            return web.json_response(
                {
                    "dashboards": dashboards,
                    "base_url": self.auth.base_url,
                    "sessions": sessions,
                    "clients": clients,
                    "ha": True,
                    "shared": store.docs["@"]["files"],
                    "sharedRevision": store.docs["@"]["revision"],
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
                    **({"build": doc["build"]} if doc.get("build") else {}),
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
        if op == "base_url":
            try:
                self.auth.set_base_url(b.get("base_url"))
            except ValueError:
                return web.json_response(
                    {
                        "error": "Basis-URL prüfen. Nur Host und optionaler Port, ohne Pfad oder Zugangsdaten. HA-Anmeldehost getrennt halten und HTTP nur bei aktivierter Freigabe verwenden."
                    },
                    status=400,
                )
            for sid, session in list(self.store.sessions.items()):
                if not self.auth.permits(session["dashboard"], session["origin"]):
                    await self.auth.revoke(sid)
            return web.json_response({"ok": True})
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
        if op == "publish_components" or (
            op == "save" and b["publish"] and "components" in b["manifest"]
        ):
            batch = op == "publish_components"
            inputs = b["boards"] if batch else [b]
            require(isinstance(inputs, list) and 1 <= len(inputs) <= 16)
            db = self.store.db
            versions_before = self.store.docs.copy()
            epoch = library.epoch(db)
            catalog = library.available(db)
            changes = {}
            for item in inputs:
                if batch:
                    key = item["id"]
                    old = before[key]
                    require(isinstance(item["components"], dict))
                    m = dict(old["manifest"], components=item["components"])
                    files = old["files"]
                else:
                    m, files = item["manifest"], item["files"]
                    key = m["id"]
                    old = before.get(key, {})
                require(
                    key not in changes and item["revision"] == old.get("revision", 0),
                    "Veralteter Stand",
                )
                started = time.perf_counter()
                try:
                    prepared = await asyncio.to_thread(
                        library.build,
                        m,
                        files,
                        catalog,
                        item["revision"] + 1,
                        old.get("live"),
                    )
                except ValueError as exc:
                    return library.failed_build(exc, key, item["revision"] + 1, started)
                if "digest" in item and item["digest"] != prepared[1]["digest"]:
                    raise web.HTTPConflict(
                        text='{"error":"Der Build weicht von der Vorschau ab."}',
                        content_type="application/json",
                    )
                changes[key] = self.store.draft(m, files, True, prepared)
            if library.epoch(db) != epoch or any(
                self.store.docs.get(k) is not versions_before.get(k) for k in changes
            ):
                raise web.HTTPConflict()
            self.store.store(changes)
        else:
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
            elif before.get(k, {}).get("live") != doc["live"] or longpress.config(
                before.get(k, {})
            ) != longpress.config(doc):
                await self.disconnect(sid, 4410)
            else:
                await self.disconnect(sid, 1012)
        return web.json_response({"ok": True, "id": key})

    async def logout(self, request):
        key = request.match_info["key"]
        return await self.auth.logout(request, key, self.auth.origin(request, key))

    async def dashboard(self, request):
        key, path = request.match_info["key"], request.match_info["path"]
        if path in ("", "report"):
            reject_embedded_login(request)
        origin = self.auth.origin(request, key)
        doc = self.store.boards().get(key)
        if not doc or not doc["enabled"] or not doc["live"]:
            raise web.HTTPNotFound()
        if request.raw_path.split("?", 1)[0] != f"/dashboard/{key}/{path}":
            raise web.HTTPNotFound()
        if path == "ws" and request.headers.getall("Origin", []) != [origin]:
            raise web.HTTPForbidden()
        sid = digest(self.auth.read(request, key, "sid"))
        if request.method == "POST":
            return await todos.submit(request, self.store, self.auth, key, origin, sid)
        try:
            s, doc, control = await self.auth.ensure(sid, key, origin)
        except web.HTTPUnauthorized:
            if path in ("", "report"):
                raise self.auth.start(
                    key, origin, todos.destination(path, request.query)
                )
            raise
        if path == "report":
            todos.destination(path, request.query)
            return todos.form(sid, key, doc, request.query)
        if not path:
            self.grants[binding(sid, doc, "frame")] = sid, time.monotonic() + 90
            return shell(
                sid,
                doc,
                origin,
                report=request.query.get("report") == "1",
                user=s["user"],
                control=control,
                voice_config=self.intercom.management.config(
                    key, s["user"], control, origin
                ),
            )
        if path not in ("ws", "check"):
            raise web.HTTPNotFound()
        m = doc["manifest"]
        proof = binding(sid, doc, "socket")
        if path == "check":
            if request.headers.get("X-Wallpanel-View") != proof:
                raise web.HTTPConflict()
            return web.Response(status=204)
        if request.headers.getall("Sec-WebSocket-Protocol", []) != [proof]:
            raise web.HTTPForbidden()
        if sum(owner == sid for owner, _ in self.clients.values()) >= 8:
            raise web.HTTPTooManyRequests()
        ws = web.WebSocketResponse(
            protocols=[proof], max_msg_size=4096, heartbeat=45, compress=False
        )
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
        if longpress.config(doc):
            ws[longpress.SINK] = lambda req, states: longpress.append(
                self.store, doc, req, states, stats
            )
        self.clients[ws] = sid, stats
        self.grants[binding(sid, doc, "frame")] = sid, time.monotonic() + 90

        def valid():
            return (
                self.store.sessions.get(sid) is s
                and self.auth.permits(key, origin)
                and s["expires"] > time.time()
                and self.store.docs.get(key) is doc
                and allowed(m, s["user"], s["admin"]) == (True, control)
            )

        try:
            if not valid():
                await ws.close(code=4403)
            else:
                if (
                    request.query_string == "voice=1"
                    and control
                    and origin.startswith("https://")
                ):
                    ws["voice_setup"] = (key, s["user"], control, origin, valid)
                    await self.intercom.management.push(ws)
                await stream.serve(
                    ws,
                    self.http,
                    self.auth.ha,
                    s,
                    stream_manifest(m, origin),
                    control,
                    stats,
                    valid,
                )
        finally:
            self.clients.pop(ws, None)
        return ws

    async def frame(self, request):
        key, tag, path = (request.match_info[k] for k in ("key", "tag", "path"))
        origin = self.auth.origin(request, key)
        doc = self.store.boards().get(key)
        if (
            not doc
            or not doc["enabled"]
            or not doc["live"]
            or len(tag) != 64
            or not tag.isascii()
        ):
            raise web.HTTPNotFound()
        # Opaque documents cannot depend on third-party cookies. A read-only
        # resource grant identifies exactly one session and published version.
        sid, deadline = self.grants.get(tag, (None, 0))
        if (
            not sid
            or sid not in self.store.sessions
            or "Service-Worker" in request.headers
            or not hmac.compare_digest(binding(sid, doc, "frame"), tag)
            or (
                deadline < time.monotonic()
                and not any(owner == sid for owner, _ in self.clients.values())
            )
        ):
            raise web.HTTPForbidden()
        session, current, _ = await self.auth.ensure(sid, key, origin)
        if current is not doc:
            raise web.HTTPConflict()
        if path.startswith("cover/") or (
            "media" in doc["manifest"]
            and re.fullmatch(r"media/[A-Za-z0-9_-]{22}", path)
        ):
            if path.startswith("cover/"):
                data = await stream.cover(
                    self.http, self.auth.ha, session, doc["manifest"], path[6:]
                )
            else:
                # Only a live socket for this session and this publication may
                # resolve a random source thumbnail handle.
                handle = path[6:]
                for socket, (owner, _) in self.clients.items():
                    adapter = socket.get(stream.MEDIA)
                    if (
                        owner == sid
                        and not socket.closed
                        and adapter
                        and adapter.manifest is doc["manifest"]
                        and handle in adapter.sources.items
                    ):
                        data = await adapter.sources.image(
                            handle, stream.fetch, stream.thumbnail
                        )
                        break
                else:
                    raise web.HTTPNotFound()
            if (
                self.store.sessions.get(sid) is not session
                or self.store.docs.get(key) is not doc
                or not self.auth.permits(key, origin)
            ):
                raise web.HTTPForbidden()
            return web.Response(body=data, content_type="image/jpeg")
        path = path or "index.html"
        data = (
            self.store.docs["@"]["files"].get(path[7:])
            if path.startswith("shared/")
            else doc["live"].get(path)
        )
        if data is None:
            raise web.HTTPNotFound()
        csp = DENIED
        if path.endswith(".html"):
            if request.headers.get("Sec-Fetch-Dest", "iframe") != "iframe":
                raise web.HTTPForbidden()
            csp = frame_policy(origin, key, tag)
        raw = decode(data)
        if path == "index.html":
            raw = longpress.inject(raw, doc)
        return static(request, path, raw, csp)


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
