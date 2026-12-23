import asyncio
import hashlib
import io
import json
import re
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from wallpanel import server
from wallpanel.auth import allowed
from wallpanel.storage import (
    MB,
    Store,
    archive,
    decode,
    encode,
    optimize,
    unpack,
    validate_files,
)

A = "a" * 32
B = "b" * 32
BASE = "/dashboard/fire/"
ORIGIN = "https://fire.example"
HOST = {"Host": "fire.example"}
ADMIN = {"X-Remote-User-Id": A, "X-Wallpanel": "1"}


@pytest.fixture
async def site(monkeypatch, tmp_path):
    store = Store(tmp_path / "data.sqlite3")
    calls = []

    async def token(req):
        body = dict(await req.post())
        calls.append(body)
        if body.get("action") == "revoke":
            return web.Response()
        if body.get("refresh_token") == "invalid":
            raise web.HTTPBadRequest()
        return web.json_response(
            {
                "access_token": body.get("code", "renewed"),
                "refresh_token": "private",
                "expires_in": 1800,
            }
        )

    async def socket(req):
        ws = web.WebSocketResponse()
        await ws.prepare(req)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        owner = B if auth["access_token"] == "guest" else A
        await ws.send_json({"type": "auth_ok"})
        async for message in ws:
            data = message.json()
            cmd = data["type"]
            if cmd == "auth/current_user":
                result = {"id": owner, "is_admin": owner == A}
            elif cmd == "config/auth/list":
                assert auth["access_token"] == "system"
                result = [
                    {
                        "id": x,
                        "is_active": True,
                        "group_ids": ["system-admin"] if x == A else [],
                    }
                    for x in (A, B)
                ]
            else:
                result = []
            await ws.send_json(
                {"id": data["id"], "success": True, "type": "result", "result": result}
            )
            if cmd == "subscribe_entities":
                assert auth["access_token"] != "system"
                await ws.send_json(
                    {"id": data["id"], "type": "event", "event": {"a": {}}}
                )
        return ws

    mock = web.Application()
    mock.router.add_post("/auth/token", token)
    mock.router.add_get("/api/websocket", socket)
    async with TestServer(mock) as ha, aiohttp.ClientSession() as http:
        monkeypatch.setattr(server, "SUPERVISOR_WS", str(ha.make_url("/api/websocket")))
        monkeypatch.setattr(server, "INGRESS", "127.0.0.1")
        options = {
            "ha_internal": str(ha.make_url("/")),
            "ha_url": "https://ha.example",
            "dashboards": [
                {"id": "fire", "origin": ORIGIN},
                {"id": "two", "origin": "https://two.example"},
            ],
        }
        service = server.Server(store, options, http, "system")
        async with (
            TestClient(TestServer(service.public)) as c,
            TestClient(TestServer(service.admin)) as admin,
        ):
            yield service, c, admin, calls
    store.db.close()


async def login(client, calls, code="user", key="fire"):
    host = HOST.copy()
    r = await client.get("/dashboard/" + key + "/", headers=host, allow_redirects=False)
    assert r.status == 302
    q = parse_qs(urlsplit(r.headers["Location"]).query)
    assert q["code_challenge_method"] == ["S256"]
    login_name = "__Host-wp_login_" + key + "_" + q["state"][0]
    nonce = r.cookies[login_name].value
    path = "/callback?state=" + q["state"][0] + "&code=" + code
    assert (await client.get(path, headers=host)).status == 403
    h = dict(host, Cookie=login_name + "=" + nonce)
    r = await client.get(path, headers=h, allow_redirects=False)
    assert (await client.get(path, headers=h)).status == 403
    if r.status == 403:
        return None
    assert r.status == 302
    verifier = calls[-1]["code_verifier"]
    assert (
        encode(hashlib.sha256(verifier.encode()).digest())
        .replace("+", "-")
        .replace("/", "_")
        .rstrip("=")
        == q["code_challenge"][0]
    )
    name = "__Host-wp_sid_" + key
    cookie = r.cookies[name]
    assert cookie["secure"] and cookie["httponly"] and cookie["samesite"] == "Lax"
    return dict(host, Cookie=name + "=" + cookie.value)


async def shell_info(c, h, key="fire"):
    r = await c.get("/dashboard/" + key + "/", headers=h)
    assert r.status == 200
    html = await r.text()
    assert "<iframe" in html and 'sandbox="allow-scripts"' in html
    assert "allow-same-origin" not in html and "private" not in html
    return re.search('data-frame="([^"]+)"', html)[1], re.search(
        'data-proof="([^"]+)"', html
    )[1]


async def test_auth_and_refresh(site):
    svc, c, _, calls = site
    assert await login(c, calls, "guest") is None
    h = await login(c, calls)
    s = next(iter(svc.store.sessions.values()))
    s["renew"] = 0
    responses = await asyncio.gather(*(c.get(BASE, headers=h) for _ in range(3)))
    assert all(r.status == 200 for r in responses)
    assert sum(b.get("grant_type") == "refresh_token" for b in calls) == 1
    assert s["access_token"] == "renewed"
    frame, _proof = await shell_info(c, h)
    assert (await c.get(BASE + "index.html", headers=h)).status == 404
    assert "no-store" in responses[0].headers["Cache-Control"]
    resource = await c.get(frame, headers=HOST)
    assert "sandbox allow-scripts" in resource.headers["Content-Security-Policy"]
    data = await resource.read()
    assert data == decode(svc.store.docs["fire"]["live"]["index.html"])
    etag = resource.headers["ETag"]
    assert (await c.get(frame, headers={**h, "If-None-Match": etag})).status == 304
    s.update(renew=0, refresh_token="invalid")
    assert (await c.get(BASE + "style.css", headers=h)).status == 401
    assert not svc.store.sessions


async def test_ingress_and_files(site, monkeypatch):
    _svc, c, admin, calls = site
    assert (await c.get("/api", headers=ADMIN)).status == 404
    assert (await admin.get("/api")).status == 403
    assert (await admin.get("/api", headers={"X-Remote-User-Id": B})).status == 403
    assert (
        await admin.post("/api", headers={"X-Remote-User-Id": A}, json={})
    ).status == 403
    assert (await admin.get("/api/catalog", headers=ADMIN)).status == 200
    h = await login(c, calls)
    assert (await c.get(BASE + "manifest.json", headers=h)).status == 404
    assert (await c.get(BASE + "style.css", headers=HOST)).status == 401
    doc = await (await admin.get("/api/fire", headers=ADMIN)).json()
    doc["files"]["assets/new.png"] = encode(b"asset")
    doc.update(op="save", publish=False)
    assert (await admin.post("/api", headers=ADMIN, json=doc)).status == 200
    assert (await c.get(BASE + "assets/new.png", headers=h)).status == 404
    assert (await admin.post("/api", headers=ADMIN, json=doc)).status == 400
    doc.update(revision=doc["revision"] + 1, publish=True)
    assert (await admin.post("/api", headers=ADMIN, json=doc)).status == 200
    frame, _ = await shell_info(c, h)
    assert (
        await (await c.get(frame + "assets/new.png", headers=HOST)).read()
    ) == b"asset"
    assert (
        await c.get(
            frame + "dashboard.js", headers={**HOST, "Service-Worker": "script"}
        )
    ).status == 403
    assert (await c.get(BASE + "assets/new.png", headers=HOST)).status == 401
    assert (await c.post(BASE + "logout", headers=h)).status == 403
    assert (await c.post(BASE + "logout", headers=dict(h, Origin=ORIGIN))).status == 204
    assert (await c.get(BASE + "assets/new.png", headers=h)).status == 401
    assert (await c.get(frame + "assets/new.png", headers=HOST)).status == 403
    monkeypatch.setattr(server, "INGRESS", "172.30.32.2")
    assert (await admin.get("/api", headers=ADMIN)).status == 403


async def test_parallel_acl(site):
    svc, c, admin, calls = site
    h = await login(c, calls)
    svc.store.change({"op": "duplicate", "id": "fire", "target": "two"})
    doc = svc.store.docs["two"]
    doc["manifest"].update(access="selected", users={B: "view"})
    svc.store.change(dict(op="save", publish=True, **doc))
    h2 = await login(c, calls, "guest", "two")
    assert h2
    frame1, p1 = await shell_info(c, h)
    frame2, p2 = await shell_info(c, h2, "two")
    assert frame1 != frame2 and p1 != p2
    assert (await c.get(frame1.replace("/fire/", "/two/"), headers=h2)).status == 403
    assert (
        await c.get(BASE + "check", headers={**h2, "X-Wallpanel-View": p1})
    ).status == 401
    assert (await c.get(BASE, headers=h2, allow_redirects=False)).status == 302
    assert (await c.get(BASE + "style.css", headers=dict(h2, **HOST))).status == 401
    for headers in [
        h,
        dict(h, Origin="https://evil.example"),
        dict(HOST, Origin=ORIGIN),
    ]:
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await c.ws_connect(BASE + "ws", headers=headers)
    both = dict(HOST, Cookie=h["Cookie"] + "; " + h2["Cookie"])
    for protocol, origin in [
        (p2, ORIGIN),
        (p1, "null"),
        (p1, "https://other.example"),
        (frame1.split("/")[-2], ORIGIN),
    ]:
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await c.ws_connect(
                BASE + "ws", headers=both, origin=origin, protocols=[protocol]
            )
    first = await c.ws_connect(BASE + "ws", headers=both, origin=ORIGIN, protocols=[p1])
    second = await c.ws_connect(
        "/dashboard/two/ws", headers=both, origin=ORIGIN, protocols=[p2]
    )
    for ws in (first, second):
        assert (await ws.receive_json(timeout=3))["t"] == "init"
    doc = await (await admin.get("/api/fire", headers=ADMIN)).json()
    doc["manifest"].update(access="selected", users={})

    async def close(ws):
        return await ws.receive(timeout=4)

    task = asyncio.create_task(close(first))
    assert (
        await admin.post(
            "/api", headers=ADMIN, json=dict(doc, op="save", publish=False)
        )
    ).status == 200
    assert (await task).data == 4403
    assert (await c.get(BASE, headers=h)).status == 403
    overview = await (await admin.get("/api", headers=ADMIN)).json()
    assert "private" not in json.dumps(overview)
    sid = next(s["id"] for s in overview["sessions"] if s["user"] == B)
    task = asyncio.create_task(close(second))
    assert (
        await admin.post(
            "/api", headers=ADMIN, json={"op": "block", "id": sid, "blocked": True}
        )
    ).status == 200
    assert (await task).data == 4403
    assert (await c.get("/dashboard/two/", headers=h2)).status == 403
    assert (
        await admin.post("/api", headers=ADMIN, json={"op": "revoke", "id": sid})
    ).status == 200
    assert calls[-1]["action"] == "revoke"


def test_roles():
    m = {"access": "all", "users": {A: "view", B: "control"}}
    assert allowed(m, A, True) == (True, False)
    assert allowed(m, B, False) == (True, True)
    m["access"] = "admins"
    assert not allowed(m, B, False)[0]


def test_recovery_and_migration(tmp_path):
    path = tmp_path / "db"
    s = Store(path)
    d = s.docs["fire"]
    s.session("key", {"user": A, "expires": time.time() + 100})
    s.change(
        dict(op="save", publish=True, **{**d, "files": {"index.html": encode(b"next")}})
    )
    s.db.execute("DROP INDEX by_document")
    s.db.execute("DROP TABLE notes")
    s.db.execute("DROP TABLE todos")
    s.db.execute("PRAGMA user_version=1")
    s.db.close()
    s = Store(path)
    assert s.db.execute("PRAGMA user_version").fetchone() == (4,)
    assert s.sessions["key"]["user"] == A
    s.change({"op": "restore", "id": "fire", "version": s.versions("fire")[0]["id"]})
    assert s.docs["fire"]["files"] == d["files"]
    assert s.docs["fire"]["live"]["index.html"] == encode(b"next")
    s.db.close()
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(RuntimeError):
        Store(path)


def test_zip():
    s = Store(":memory:")
    doc = s.docs["fire"]
    for single in (True, False):
        data = archive(
            [(doc["manifest"], doc["files"])], {"one.jpg": encode(b"a")}, single
        )
        entries = unpack(data)
        s.change({"op": "import"}, entries)
        assert s.docs["fire"]["files"] == doc["files"] and not s.docs["fire"]["enabled"]
    for path in ["../secret", "/secret", r"assets\..\file", "./a", "foo/../asset"]:
        with pytest.raises(ValueError):
            validate_files({"index.html": "", path: ""})
        f = io.BytesIO()
        with ZipFile(f, "w") as z:
            z.writestr(path, b"x")
        with pytest.raises(ValueError):
            unpack(f.getvalue())
    f = io.BytesIO()
    with ZipFile(f, "w", ZIP_DEFLATED) as z:
        z.writestr("index.html", b"x" * 9 * MB)
    with pytest.raises(ValueError):
        unpack(f.getvalue())
    s.db.close()


def test_image():
    buf = io.BytesIO()
    Image.new("RGB", (500, 250)).save(buf, "PNG")
    result = optimize(buf.getvalue(), 100, 100)
    assert Image.open(io.BytesIO(decode(result))).size == (100, 50)
