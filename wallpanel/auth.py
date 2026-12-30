"""HA OAuth code flow, server-side credentials, scoped opaque cookies."""

import asyncio
import hashlib
import ipaddress
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlsplit
from weakref import WeakValueDictionary

import aiohttp
from aiohttp import web

from .storage import ID, encode, require


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def reject_embedded_login(request):
    # X-Frame-Options alone doesn't prevent OAuth redirects or state changes.
    # Legacy WebViews may omit Fetch Metadata altogether.
    if request.headers.get("Sec-Fetch-Dest") in ("frame", "iframe", "embed", "object"):
        raise web.HTTPForbidden()


def allowed(manifest, user, admin):
    role = manifest["users"].get(user)
    mode = manifest["access"]
    return (
        mode == "all"
        or (mode == "admins" and admin)
        or (mode == "selected" and role is not None)
    ), role == "control"


@asynccontextmanager
async def rpc(http, url, token):
    async with http.ws_connect(url, max_msg_size=32 * 1024**2) as ws:
        async with asyncio.timeout(12):
            if (await ws.receive_json()).get("type") != "auth_required":
                raise web.HTTPBadGateway()
            await ws.send_json({"type": "auth", "access_token": token})
            if (await ws.receive_json()).get("type") != "auth_ok":
                raise web.HTTPUnauthorized()
        seq = 0

        async def call(command, *, entity_id=None):
            nonlocal seq
            seq += 1
            message = {"type": command, "id": seq}
            if entity_id is not None:
                message["entity_id"] = entity_id
            await ws.send_json(message)
            msg = await ws.receive_json(timeout=15)
            if msg.get("id") != seq or not msg.get("success"):
                raise web.HTTPBadGateway()
            return msg["result"]

        yield call


class Auth:
    def __init__(self, store, options, http, disconnect):
        self.store, self.http, self.disconnect = store, http, disconnect
        self.ha = options["ha_internal"].rstrip("/")
        self.front = options["ha_url"].rstrip("/")
        self.days = options.get("session_days", 90)
        self.allow_http = options.get("allow_http") is True
        self.pending = {}
        self.locks = WeakValueDictionary()
        self.base_url = ""
        self.aliases = {}
        with store.db as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            row = db.execute("SELECT value FROM settings WHERE name='urls'").fetchone()
        # The old Supervisor options remain readable for the first upgrade.
        # Subsequent boots must not revive aliases removed through Ingress.
        try:
            if row:
                base, aliases = json.loads(row[0])
            else:
                legacy = options.get("dashboards") or []
                aliases = {item["id"]: item["origin"] for item in legacy}
                base = options.get("base_url") or next(iter(aliases.values()), "")
            if base:
                self._configure(base, aliases, persist=not row)
        except (ValueError, KeyError, TypeError):
            # A change in the HTTP policy or HA address can invalidate old
            # settings. Leave the editor available, but serve no dashboards.
            pass

    def _normalize(self, value):
        require(isinstance(value, str) and value.isascii() and len(value) <= 300)
        require(
            re.fullmatch(
                r"https?://(?:[a-z0-9.-]+|\[[0-9a-f:.]+\])(?::[1-9][0-9]{0,4})?/?",
                value,
                re.IGNORECASE,
            )
        )
        url = urlsplit(value)
        require(url.scheme == "https" or self.allow_http)
        host = url.hostname
        require(host and len(host) <= 253)
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host)}]"
        elif re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", host.split(".")[-1]):
            # Browsers interpret numeric suffixes as IPv4, including forms
            # that differ from RFC dotted decimal (octal, hex, short forms).
            host = str(ipaddress.IPv4Address(host))
        else:
            require(
                all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split(".")
                )
            )
        front = urlsplit(self.front).hostname
        require(front)
        if ":" in front:
            front = f"[{ipaddress.IPv6Address(front)}]"
        require(host != front.rstrip(".").encode("idna").decode("ascii"))
        port = url.port
        if port and port != (443 if url.scheme == "https" else 80):
            host += f":{port}"
        return url.scheme + "://" + host

    def _configure(self, value, aliases, persist=True):
        base = self._normalize(value)
        allowed_aliases = {}
        for key, url in aliases.items():
            require(ID.fullmatch(key))
            origin = self._normalize(url)
            if origin != base:
                require(urlsplit(origin).hostname != urlsplit(base).hostname)
                allowed_aliases[key] = origin
        if persist:
            with self.store.db as db:
                db.execute(
                    "REPLACE INTO settings VALUES('urls',?)",
                    (json.dumps([base, allowed_aliases]),),
                )
        self.base_url, self.aliases = base, allowed_aliases
        self.pending.clear()

    def set_base_url(self, value):
        self._configure(value, {})

    def permits(self, key, origin):
        return bool(
            self.base_url
            and origin
            and origin in (self.base_url, self.aliases.get(key))
        )

    def origin(self, request, key):
        hosts = request.headers.getall("Host", [])
        if len(hosts) == 1 and hosts[0].isascii() and ID.fullmatch(key):
            for origin in (self.base_url, self.aliases.get(key)):
                if origin and hosts[0].lower() == urlsplit(origin).netloc:
                    return origin
        raise web.HTTPNotFound()

    @staticmethod
    def _name(origin, key, kind):
        prefix = "__Host-" if origin.startswith("https:") else ""
        return prefix + "wp_" + kind + ("_" + key if key else "")

    def cookie(self, response, key, kind, value, seconds, origin):
        response.set_cookie(
            self._name(origin, key, kind),
            value,
            httponly=True,
            secure=origin.startswith("https:"),
            samesite="Lax",
            path="/",
            max_age=seconds,
        )

    def _legacy(self, request, key, origin):
        raw = request.cookies.get(self._name(origin, "", "sid"))
        s = self.store.sessions.get(digest(raw)) if raw else None
        if (
            s
            and not s.get("scoped")
            and s["dashboard"] == key
            and s["origin"] == origin
            and s.get("generation", 0) == self._generation(key)
        ):
            return raw
        return ""

    def read(self, request, key, kind):
        origin = self.origin(request, key)
        name = self._name(origin, key, kind)
        if name in request.cookies or kind != "sid":
            return request.cookies.get(name, "")
        return self._legacy(request, key, origin)

    async def logout(self, request, key, origin):
        if request.headers.getall("Origin", []) != [origin] or origin != self.origin(
            request, key
        ):
            raise web.HTTPForbidden()
        response = web.Response(status=204)
        legacy = self._legacy(request, key, origin)
        if legacy:
            self.cookie(response, "", "sid", "", 0, origin)
        for raw in {self.read(request, key, "sid"), legacy}:
            sid = digest(raw)
            session = self.store.sessions.get(sid)
            if session and session["dashboard"] == key and session["origin"] == origin:
                await self.revoke(sid)
        self.cookie(response, key, "sid", "", 0, origin)
        return response

    def _generation(self, key):
        # A reused ID must not inherit a prior login, even if a process
        # stopped after replacing the document but before revoking sessions.
        doc = self.store.docs.get(key)
        if not doc or doc.get("deleted"):
            return None
        return doc.get("generation", 0)

    def start(self, key, origin, destination=""):
        generation = self._generation(key)
        if generation is None or not self.permits(key, origin):
            raise web.HTTPNotFound()
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        if len(self.pending) >= 512:
            raise web.HTTPTooManyRequests()
        state, nonce, verifier = (secrets.token_urlsafe(36) for _ in range(3))
        self.pending[state] = (
            now + 300,
            key,
            digest(nonce),
            verifier,
            origin,
            generation,
            destination,
        )
        challenge = (
            encode(hashlib.sha256(verifier.encode()).digest())
            .replace("+", "-")
            .replace("/", "_")
            .rstrip("=")
        )
        query = urlencode(
            {
                "client_id": origin + "/",
                "redirect_uri": origin + "/callback",
                "response_type": "code",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        result = web.HTTPFound(self.front + "/auth/authorize?" + query)
        self.cookie(result, key + "_" + state, "login", nonce, 300, origin)
        return result

    async def exchange(self, body):
        async with self.http.post(
            self.ha + "/auth/token", data=body, allow_redirects=False
        ) as response:
            if response.status in (400, 401, 403):
                raise web.HTTPUnauthorized()
            if response.status != 200:
                raise web.HTTPBadGateway()
            if body.get("action") != "revoke":
                return await response.json()

    async def identity(self, token):
        async with rpc(self.http, self.ha + "/api/websocket", token) as api:
            return await api("auth/current_user")

    async def callback(self, request):
        reject_embedded_login(request)
        state = request.query.get("state", "")
        entry = self.pending.get(state)
        if not entry or entry[0] < time.time() or not request.query.get("code"):
            raise web.HTTPForbidden()
        _, key, nonce, verifier, origin, generation, destination = entry
        login_key = key + "_" + state
        raw = request.cookies.get(self._name(origin, login_key, "login"), "")
        if self.origin(request, key) != origin or not secrets.compare_digest(
            nonce, digest(raw)
        ):
            raise web.HTTPForbidden()
        del self.pending[state]
        if self._generation(key) != generation:
            raise web.HTTPForbidden()
        token = await self.exchange(
            {
                "grant_type": "authorization_code",
                "code": request.query["code"],
                "client_id": origin + "/",
                "code_verifier": verifier,
                "redirect_uri": origin + "/callback",
            }
        )
        identity = await self.identity(token["access_token"])
        legacy = self._legacy(request, key, origin)
        if legacy:
            await self.revoke(digest(legacy))
        now = time.time()
        user = identity["id"]
        doc = self.store.boards().get(key)
        if (
            not self.permits(key, origin)
            or not doc
            or doc.get("generation", 0) != generation
            or not doc["enabled"]
            or not doc["live"]
            or not allowed(doc["manifest"], user, identity["is_admin"])[0]
        ):
            await self.exchange({"action": "revoke", "token": token["refresh_token"]})
            raise web.HTTPForbidden()
        raw = secrets.token_urlsafe(36)
        value = {
            "scoped": True,
            "generation": generation,
            "user": user,
            "admin": identity["is_admin"],
            "id": secrets.token_hex(16),
            "dashboard": key,
            "expires": now + self.days * 86400,
            "blocked": False,
            "origin": origin,
            "access_token": token["access_token"],
            "refresh_token": token["refresh_token"],
            "renew": now + token["expires_in"] - 60,
            "checked": now,
            "connections": 0,
        }
        self.store.session(digest(raw), value)
        result = web.HTTPFound("/dashboard/" + key + "/" + destination)
        if legacy:
            self.cookie(result, "", "sid", "", 0, origin)
        self.cookie(result, key, "sid", raw, self.days * 86400, origin)
        self.cookie(result, login_key, "login", "", 0, origin)
        raise result

    async def revoke(self, sid):
        value = self.store.sessions.get(sid)
        if not value:
            return
        self.store.session(sid, None)
        await self.disconnect(sid, 4401)
        try:
            await self.exchange({"action": "revoke", "token": value["refresh_token"]})
        except (aiohttp.ClientError, web.HTTPException, TimeoutError):
            pass

    async def ensure(self, sid, key, origin=None):
        async with self.locks.setdefault(sid, asyncio.Lock()):
            s = self.store.sessions.get(sid)
            if (
                not s
                or s["dashboard"] != key
                or s.get("generation", 0) != self._generation(key)
                or not self.permits(key, s["origin"])
                or (origin is not None and origin != s["origin"])
            ):
                raise web.HTTPUnauthorized()
            if s["blocked"]:
                raise web.HTTPForbidden()
            now = time.time()
            if s["expires"] <= now:
                await self.revoke(sid)
                raise web.HTTPUnauthorized()
            try:
                changed = False
                if s["renew"] <= now:
                    token = await self.exchange(
                        {
                            "grant_type": "refresh_token",
                            "client_id": s["origin"] + "/",
                            "refresh_token": s["refresh_token"],
                        }
                    )
                    s.update(
                        access_token=token["access_token"],
                        renew=now + token["expires_in"] - 60,
                        refresh_token=token.get("refresh_token", s["refresh_token"]),
                    )
                    changed = True
                if changed or now - s.get("checked", 0) > 60:
                    identity = await self.identity(s["access_token"])
                    if identity["id"] != s["user"]:
                        raise web.HTTPUnauthorized()
                    s.update(checked=now, admin=identity["is_admin"])
                    if changed and self.store.sessions.get(sid) is s:
                        self.store.session(sid, s)
            except web.HTTPUnauthorized:
                await self.revoke(sid)
                raise
            if (
                self.store.sessions.get(sid) is not s
                or s["blocked"]
                or not self.permits(key, s["origin"])
            ):
                raise web.HTTPForbidden()
            doc = self.store.boards().get(key)
            if not doc or doc.get("generation", 0) != s.get("generation", 0):
                raise web.HTTPUnauthorized()
            if not doc["enabled"] or not doc["live"]:
                raise web.HTTPForbidden()
            can_read, control = allowed(doc["manifest"], s["user"], s["admin"])
            if not can_read:
                raise web.HTTPForbidden()
            return s, doc, control
