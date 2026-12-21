"""HA OAuth code flow, server-side credentials, scoped opaque cookies."""

import asyncio
import hashlib
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlsplit
from weakref import WeakValueDictionary

import aiohttp
from aiohttp import web

from .storage import encode, require


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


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

        async def call(command):
            nonlocal seq
            seq += 1
            await ws.send_json({"type": command, "id": seq})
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
        self.origins = {}
        self.pending = {}
        self.locks = WeakValueDictionary()
        for item in options["dashboards"]:
            key, origin = item["id"], item["origin"].rstrip("/")
            u = urlsplit(origin)
            require(
                u.scheme == "https"
                or (u.scheme == "http" and options.get("allow_http") is True)
            )
            require(
                u.hostname
                and not u.username
                and origin == u.scheme + "://" + u.netloc
                and u.hostname != urlsplit(self.front).hostname
            )
            require(
                key not in self.origins
                and all(
                    urlsplit(o).hostname != u.hostname for o in self.origins.values()
                )
            )
            self.origins[key] = origin

    def origin(self, request, key):
        origin = self.origins.get(key)
        if not origin or request.host.lower() != urlsplit(origin).netloc:
            raise web.HTTPNotFound()
        return origin

    def cookie(self, response, key, kind, value, seconds):
        secure = self.origins[key].startswith("https:")
        response.set_cookie(
            ("__Host-" if secure else "") + "wp_" + kind,
            value,
            httponly=True,
            secure=secure,
            samesite="Lax",
            path="/",
            max_age=seconds,
        )

    def read(self, request, key, kind):
        return request.cookies.get(
            ("__Host-" if self.origins[key].startswith("https:") else "")
            + "wp_"
            + kind,
            "",
        )

    def start(self, key):
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        if len(self.pending) >= 512:
            raise web.HTTPTooManyRequests()
        state, nonce, verifier = (secrets.token_urlsafe(36) for _ in range(3))
        self.pending[state] = (now + 300, key, digest(nonce), verifier)
        origin = self.origins[key]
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
        self.cookie(result, key, "login", nonce, 300)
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
        state = request.query.get("state", "")
        entry = self.pending.get(state)
        if not entry or entry[0] < time.time() or not request.query.get("code"):
            raise web.HTTPForbidden()
        _, key, nonce, verifier = entry
        origin = self.origin(request, key)
        if not secrets.compare_digest(nonce, digest(self.read(request, key, "login"))):
            raise web.HTTPForbidden()
        del self.pending[state]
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
        now = time.time()
        user = identity["id"]
        doc = self.store.boards().get(key)
        if (
            not doc
            or not doc["enabled"]
            or not doc["live"]
            or not allowed(doc["manifest"], user, identity["is_admin"])[0]
        ):
            await self.exchange({"action": "revoke", "token": token["refresh_token"]})
            raise web.HTTPForbidden()
        raw = secrets.token_urlsafe(36)
        value = {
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
        result = web.HTTPFound("/dashboard/" + key + "/")
        self.cookie(result, key, "sid", raw, self.days * 86400)
        self.cookie(result, key, "login", "", 0)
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

    async def ensure(self, sid, key):
        async with self.locks.setdefault(sid, asyncio.Lock()):
            s = self.store.sessions.get(sid)
            if not s or s["dashboard"] != key or s["origin"] != self.origins.get(key):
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
            if self.store.sessions.get(sid) is not s or s["blocked"]:
                raise web.HTTPForbidden()
            doc = self.store.boards().get(key)
            if not doc or not doc["enabled"] or not doc["live"]:
                raise web.HTTPForbidden()
            can_read, control = allowed(doc["manifest"], s["user"], s["admin"])
            if not can_read:
                raise web.HTTPForbidden()
            return s, doc, control
