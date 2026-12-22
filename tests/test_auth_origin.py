"""One host, independent authorizations and one-time legacy configuration import."""

import time
from urllib.parse import parse_qs, urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from wallpanel.auth import Auth, digest
from wallpanel.storage import Store

BASE = "https://panel.example"
OLD = "https://two.example"
FRONT = "https://ha.example:8123"
DEFAULT = {"ha_internal": "http://homeassistant:8123", "ha_url": FRONT}
LEGACY = {
    **DEFAULT,
    "dashboards": [
        {"id": "fire", "origin": BASE + "/"},
        {"id": "two", "origin": OLD},
    ],
}


@pytest.fixture
def store(tmp_path):
    db = Store(tmp_path / "boards.db")
    db.change({"op": "duplicate", "id": "fire", "target": "two"})
    db.change(dict(op="save", publish=True, **db.docs["two"]))
    yield db
    db.db.close()


def req(host="panel.example", cookies=None, path="/", **headers):
    if cookies:
        headers["Cookie"] = "; ".join(k + "=" + v for k, v in cookies.items())
    return make_mocked_request("GET", path, headers={"Host": host, **headers})


def add_session(store, raw, key="fire", origin=BASE, scoped=False):
    s = {
        "user": "a" * 32,
        "admin": True,
        "dashboard": key,
        "origin": origin,
        "blocked": False,
        "expires": time.time() + 120,
        "renew": time.time() + 120,
        "checked": time.time(),
        "access_token": "synthetic",
        "refresh_token": "synthetic",
    }
    if scoped:
        s["scoped"] = True
    store.session(digest(raw), s)
    return s


def test_migration_persists_without_touching_documents_or_sessions(store):
    add_session(store, "previous")
    before = list(store.db.execute("SELECT id,body FROM documents"))
    versions = store.versions("two")
    auth = Auth(store, LEGACY, None, None)
    assert auth.base_url == BASE and auth.aliases == {"two": OLD}
    assert auth.origin(req(), "fire") == auth.origin(req(), "two") == BASE
    assert auth.origin(req("two.example"), "two") == OLD
    with pytest.raises(web.HTTPNotFound):
        auth.origin(req("two.example"), "fire")
    assert Auth(store, DEFAULT, None, None).aliases == {"two": OLD}
    auth.start("two", OLD)
    auth.set_base_url("https://NEW.example:443/")
    assert not auth.pending
    restarted = Auth(store, LEGACY, None, None)
    assert restarted.base_url == "https://new.example" and not restarted.aliases
    assert restarted.origin(req("NEW.EXAMPLE"), "kueche") == restarted.base_url
    assert list(store.db.execute("SELECT id,body FROM documents")) == before
    assert store.versions("two") == versions and digest("previous") in store.sessions
    for host in ("panel.example", "two.example"):
        with pytest.raises(web.HTTPNotFound):
            restarted.origin(req(host), "two")


def test_closed_without_settings_or_when_policy_changes(store):
    auth = Auth(store, DEFAULT, None, None)
    assert not auth.base_url
    with pytest.raises(web.HTTPNotFound):
        auth.origin(req(), "fire")
    auth = Auth(store, dict(DEFAULT, allow_http=True), None, None)
    auth.set_base_url("http://homeassistant:9128")
    assert auth.origin(req("homeassistant:9128"), "fire") == "http://homeassistant:9128"
    response = auth.start("fire", auth.base_url)
    name = next(iter(response.cookies))
    assert name.startswith("wp_login_fire_") and not response.cookies[name]["secure"]
    locked = Auth(store, DEFAULT, None, None)
    assert not locked.base_url
    locked.set_base_url("https://[2001:0db8::1]:9443")
    assert (
        locked.origin(req("[2001:db8::1]:9443"), "fire") == "https://[2001:db8::1]:9443"
    )
    locked.set_base_url("https://127.0.0.1")
    assert locked.origin(req("127.0.0.1"), "fire") == "https://127.0.0.1"


def test_reject_invalid_settings_and_untrusted_hosts(store):
    auth = Auth(store, LEGACY, None, None)
    for value in [
        "",
        None,
        "http://panel.example",
        FRONT,
        "https://HA.EXAMPLE:9128",
        "https://panel.example/path",
        "https://panel.example//",
        "https://panel.example?",
        "https://panel.example/#x",
        "https://user:pass@panel.example",
        "https://@panel.example",
        "https://host:0",
        "https://host:",
        "https://host:65536",
        "https://host:00443",
        "https://.example",
        "https://panel..example",
        "https://host.example.",
        "https://127.1",
        "https://0x7f000001",
        "https://127.0.0.01",
        "https://127.0.0.256",
        "https://[::1%25lo]",
        "https://panel\\foo",
        "https://host\r\n.test",
        "https://*.example",
    ]:
        with pytest.raises(ValueError):
            auth.set_base_url(value)
    assert auth.base_url == BASE and auth.aliases == {"two": OLD}
    for host in [
        "panel.example:456",
        "panel.example.",
        "panel.example.other",
        "unknown",
    ]:
        with pytest.raises(web.HTTPNotFound):
            auth.origin(req(host, **{"X-Forwarded-Host": "panel.example"}), "fire")
    with pytest.raises(web.HTTPNotFound):
        auth.origin(req(), "two/../fire")


async def test_legacy_isolation_and_logout(store):
    closed = []

    async def close(sid, code):
        closed.append((sid, code))

    async def exchange(data):
        assert data["action"] == "revoke"

    auth = Auth(store, LEGACY, None, close)
    auth.exchange = exchange
    old = add_session(store, "old")
    add_session(store, "new", scoped=True)
    add_session(store, "other", key="two", scoped=True)
    cookies = {"__Host-wp_sid": "old"}
    assert auth.read(req(cookies=cookies), "fire", "sid") == "old"
    assert not auth.read(req(cookies=cookies), "two", "sid")
    assert not auth.read(req(cookies={"__Host-wp_sid": "new"}), "fire", "sid")
    assert (await auth.ensure(digest("old"), "fire", BASE))[0] is old
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(digest("old"), "two", BASE)
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(digest("other"), "two", OLD)
    cookies.update({"__Host-wp_sid_fire": "new", "__Host-wp_sid_two": "other"})
    assert auth.read(req(cookies=cookies), "fire", "sid") == "new"
    for origin in ("null", OLD, FRONT):
        with pytest.raises(web.HTTPForbidden):
            await auth.logout(req(cookies=cookies, Origin=origin), "fire", BASE)
    assert not closed
    r = await auth.logout(req(cookies=cookies, Origin=BASE), "fire", BASE)
    assert r.status == 204
    assert set(r.cookies) == {"__Host-wp_sid_fire", "__Host-wp_sid"}
    assert set(closed) == {(digest("new"), 4401), (digest("old"), 4401)}
    assert list(store.sessions) == [digest("other")]
    assert not auth.read(req(cookies={"__Host-wp_sid": "old"}), "fire", "sid")
    assert await auth.ensure(digest("other"), "two", BASE)


async def test_parallel_oauth_bound_to_flow_dashboard_and_origin(store):
    auth = Auth(store, LEGACY, None, None)

    async def exchange(body):
        assert body["client_id"] == BASE + "/"
        return {
            "access_token": body["code"],
            "refresh_token": "synthetic",
            "expires_in": 1800,
        }

    async def identity(token):
        return {"id": token, "is_admin": True}

    auth.exchange, auth.identity = exchange, identity
    cookies, paths = {}, []
    for key in ["fire", "two", "two"]:
        redirect = auth.start(key, BASE)
        state = parse_qs(urlsplit(redirect.location).query)["state"][0]
        name = f"__Host-wp_login_{key}_{state}"
        cookies[name] = redirect.cookies[name].value
        paths.append(f"/callback?state={state}&code={key}")
    assert len(cookies) == 3
    with pytest.raises(web.HTTPForbidden):
        await auth.callback(req("two.example", cookies, paths[1]))
    with pytest.raises(web.HTTPForbidden):
        await auth.callback(
            req(
                cookies=dict.fromkeys(cookies, next(iter(cookies.values()))),
                path=paths[1],
            )
        )
    for key, path in zip(["two", "fire"], [paths[1], paths[0]], strict=True):
        with pytest.raises(web.HTTPFound) as result:
            await auth.callback(req(cookies=cookies, path=path))
        response = result.value
        assert response.location == "/dashboard/" + key + "/"
        name = "__Host-wp_sid_" + key
        cookie = response.cookies[name]
        assert cookie["secure"] and cookie["httponly"] and cookie["samesite"] == "Lax"
        assert cookie["path"] == "/"
        cookies[name] = cookie.value
        with pytest.raises(web.HTTPForbidden):
            await auth.callback(req(cookies=cookies, path=path))
    assert len(auth.pending) == 1
    for key in ("fire", "two"):
        raw = auth.read(req(cookies=cookies), key, "sid")
        s, doc, _ = await auth.ensure(digest(raw), key, BASE)
        assert s["user"] == doc["manifest"]["id"] == key
    auth.set_base_url("https://next.example")
    with pytest.raises(web.HTTPForbidden):
        await auth.callback(req(cookies=cookies, path=paths[2]))
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(digest(cookies["__Host-wp_sid_fire"]), "fire")


def begin_fire(auth):
    redirect = auth.start("fire", BASE)
    state = parse_qs(urlsplit(redirect.location).query)["state"][0]
    name = f"__Host-wp_login_fire_{state}"
    return req(
        cookies={name: redirect.cookies[name].value},
        path=f"/callback?state={state}&code=fire",
    )


def replace_fire(store, operation):
    old = store.docs["fire"]
    if operation == "import":
        store.change({"op": "import"}, ({"fire": (old["manifest"], old["files"])}, {}))
        store.change({"op": "enable", "id": "fire", "enabled": True})
    else:
        store.change({"op": "delete", "id": "fire"})
    store.change(
        {
            "op": "save",
            "publish": True,
            "files": old["files"],
            "manifest": old["manifest"],
            "revision": store.boards().get("fire", {}).get("revision", 0),
        }
    )


@pytest.mark.parametrize("operation", ["recreate", "import"])
async def test_generation_invalidates_old_sessions_and_pending_login(store, operation):
    auth = Auth(store, LEGACY, None, None)
    add_session(store, "previous")
    prior = begin_fire(auth)
    replace_fire(store, operation)
    assert not auth.read(req(cookies={"__Host-wp_sid": "previous"}), "fire", "sid")
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(digest("previous"), "fire", BASE)
    with pytest.raises(web.HTTPForbidden):
        await auth.callback(prior)

    async def exchange(body):
        return {
            "access_token": "synthetic",
            "refresh_token": "synthetic",
            "expires_in": 1800,
        }

    async def identity(token):
        return {"id": "a" * 32, "is_admin": True}

    auth.exchange, auth.identity = exchange, identity
    with pytest.raises(web.HTTPFound) as result:
        await auth.callback(begin_fire(auth))
    sid = digest(result.value.cookies["__Host-wp_sid_fire"].value)
    s, doc, _ = await auth.ensure(sid, "fire", BASE)
    assert s["generation"] == doc["generation"] != 0
    store.change(dict(op="save", publish=True, **doc))
    assert await auth.ensure(sid, "fire", BASE)
    replace_fire(store, operation)
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(sid, "fire", BASE)


async def test_generation_rechecked_after_identity_roundtrip(store):
    auth = Auth(store, LEGACY, None, None)
    revoked = []

    async def exchange(body):
        if body.get("action") == "revoke":
            revoked.append(body["token"])
            return None
        return {
            "access_token": "synthetic",
            "refresh_token": "synthetic",
            "expires_in": 1800,
        }

    async def identity(token):
        replace_fire(store, "recreate")
        return {"id": "a" * 32, "is_admin": True}

    auth.exchange, auth.identity = exchange, identity
    s = add_session(store, "before")
    s["checked"] = 0
    with pytest.raises(web.HTTPUnauthorized):
        await auth.ensure(digest("before"), "fire", BASE)
    with pytest.raises(web.HTTPForbidden):
        await auth.callback(begin_fire(auth))
    assert revoked == ["synthetic"]
    assert list(store.sessions) == [digest("before")]
    store.change({"op": "delete", "id": "fire"})
    with pytest.raises(web.HTTPNotFound):
        auth.start("fire", BASE)
