"""Only the separate, trusted report page may append outside administration."""

import asyncio
import copy
import io
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN, BASE, HOST, ORIGIN, B, login
from test_app import site as site  # noqa: PLC0414

from tools.compare_arch import fixture
from wallpanel import server, todos
from wallpanel.storage import Store, unpack

REPORT = BASE + "report"
API = "/api/fire/todos"
OTHER = "/api/two/todos"
ITEM = {
    "title": "Lichtkachel im Flur bleibt grau",
    "area": "Licht",
    "details": "Nach dem Tippen.\nNur abends.",
    "priority": "high",
}


async def form(client, headers, url=REPORT):
    r = await client.get(url, headers=headers)
    assert r.status == 200
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"
    text = await r.text()
    proof = re.search('data-proof="([a-f0-9]{64})"', text)[1]
    nonce = re.search('data-nonce="([a-f0-9]{32})"', text)[1]
    return {**headers, "X-Wallpanel-Report": proof, "Origin": ORIGIN}, {
        **ITEM,
        "nonce": nonce,
    }


async def listing(admin, path=API, **params):
    r = await admin.get(path, headers=ADMIN, params=params)
    assert r.status == 200
    return await r.json()


async def test_report_login_return_and_no_unconfirmed_write(site):
    _, client, admin, _ = site
    for path in (REPORT, BASE + "?report=1"):
        assert (
            await client.get(path, headers={**HOST, "Sec-Fetch-Dest": "iframe"})
        ).status == 403
        r = await client.get(
            path,
            params={
                "next": "https://outside.invalid/",
                "title": "Küche & Licht",
                "area": "Tür",
            },
            headers=HOST,
            allow_redirects=False,
        )
        q = parse_qs(urlsplit(r.headers["Location"]).query)
        state = q["state"][0]
        assert "Licht" not in r.headers["Location"]
        name = "__Host-wp_login_fire_" + state
        headers = {**HOST, "Cookie": name + "=" + r.cookies[name].value}
        result = await client.get(
            "/callback",
            params={"state": state, "code": "user"},
            headers=headers,
            allow_redirects=False,
        )
        assert result.status == 302
        back = urlsplit(result.headers["Location"])
        assert not back.netloc and back.path == path.split("?")[0]
        assert parse_qs(back.query) == (
            {"title": ["Küche & Licht"], "area": ["Tür"]}
            if path == REPORT
            else {"report": ["1"]}
        )
    assert not (await listing(admin))["entries"]


async def test_view_only_can_report_but_cannot_manage_or_outlive_access(site):
    svc, client, admin, calls = site
    manifest = svc.store.docs["fire"]["manifest"]
    manifest.update(access="selected", users={B: "view"})
    h = await login(client, calls, "guest")
    headers, data = await form(client, h)
    assert (await client.post(REPORT, headers=headers, json=data)).status == 201
    guest = {**ADMIN, "X-Remote-User-Id": B}
    assert (await admin.get(API, headers=guest)).status == 403
    assert (await admin.post(API, headers=guest, json=data)).status == 403
    second, body = await form(client, h)
    manifest["users"].clear()
    assert (await client.post(REPORT, headers=second, json=body)).status == 403
    assert len((await listing(admin))["entries"]) == 1


async def test_submission_scope_no_replay_and_privacy(site, monkeypatch):
    svc, client, admin, calls = site
    store = svc.store
    store.change({"op": "duplicate", "id": "fire", "target": "two"})
    assert (await client.get("/dashboard/two/report", headers=HOST)).status == 404
    store.change({**store.docs["two"], "op": "save", "publish": True})
    h = await login(client, calls)
    h2 = await login(client, calls, key="two")
    saved = copy.deepcopy(store.docs)
    headers, data = await form(client, h)
    assert not (await listing(admin))["entries"]
    for bad in [
        {"Origin": "null"},
        {"Origin": "https://other.invalid"},
        {"X-Wallpanel-Report": "bad"},
        {"Sec-Fetch-Dest": "iframe"},
    ]:
        assert (
            await client.post(REPORT, headers=headers | bad, json=data)
        ).status == 403
    assert (await client.post(REPORT, headers=h, json=data)).status == 403
    assert (await client.post(REPORT, headers=headers, data="{}")).status == 403
    assert (await client.post(REPORT, headers=headers | h2, json=data)).status == 401
    assert (
        await client.post("/dashboard/two/report", headers=headers | h2, json=data)
    ).status == 403
    assert (
        await client.post(REPORT, headers=headers, json=data | {"status": "done"})
    ).status == 400
    assert (
        await client.post(REPORT, headers=headers, json=data | {"title": ""})
    ).status == 400
    assert (
        await client.post(REPORT, headers=headers, json=data | {"details": "x" * 4001})
    ).status == 400
    assert (
        await client.post(REPORT, headers=headers, json=data | {"nonce": "0" * 32})
    ).status == 403
    assert (await client.get(API, headers=h)).status == 404
    assert (await admin.get(API)).status == 403
    assert (
        await admin.get(API, headers={**ADMIN, "X-Remote-User-Id": B})
    ).status == 403
    assert (
        await admin.post(
            API, headers={"X-Remote-User-Id": ADMIN["X-Remote-User-Id"]}, json={}
        )
    ).status == 403
    assert (await admin.get("/api/@/todos", headers=ADMIN)).status == 404
    assert (await admin.get("/api/unknown/todos", headers=ADMIN)).status == 404
    result = await asyncio.gather(
        *(client.post(REPORT, headers=headers, json=data) for _ in range(2))
    )
    assert sorted(r.status for r in result) == [200, 201]
    a, b = [await r.json() for r in result]
    assert a == b and set(a) == {"ok", "id"}
    assert (
        await client.post(
            REPORT, headers=headers, json=data | {"title": "Zweite Meldung"}
        )
    ).status == 409
    assert not (await listing(admin, OTHER))["entries"]
    tasks = await listing(
        admin, q=f"#{a['id']} LICHT hoch Meldeformular", status="active", summary=1
    )
    assert tasks["report_url"] == ORIGIN + REPORT
    (brief,) = tasks["entries"]
    assert (
        "details" not in brief and brief["publication"] == saved["fire"]["publication"]
    )
    assert brief["source"] == "panel" and brief["status"] == "open"
    assert (await listing(admin, id=a["id"]))["entries"][0]["details"] == ITEM[
        "details"
    ]
    assert store.docs == saved
    assert ITEM["title"] not in await (await client.get(REPORT, headers=h)).text()
    assert (
        ITEM["title"] not in await (await admin.get("/api/fire", headers=ADMIN)).text()
    )
    assert not (await listing(admin, "/api/fire/documentation"))["entries"]
    monkeypatch.setattr(todos, "REPORT_LIMIT", 1)
    second, body = await form(client, h)
    assert (await client.post(REPORT, headers=second, json=body)).status == 429
    store.change({"op": "enable", "id": "fire", "enabled": False})
    assert not (await listing(admin))["report_url"]
    assert (await client.post(REPORT, headers=second, json=body)).status == 404
    store.change({"op": "enable", "id": "fire", "enabled": True})
    assert (await client.post(REPORT, headers=second, json=body)).status == 403
    headers, data = await form(client, h)
    assert (
        await client.post(BASE + "logout", headers={**h, "Origin": ORIGIN})
    ).status == 204
    assert (await client.post(REPORT, headers=headers, json=data)).status == 401


async def test_codex_workflow_and_lifecycle(site):
    svc, c, admin, calls = site
    store = svc.store
    h = await login(c, calls)
    headers, payload = await form(c, h)
    response = await c.post(REPORT, headers=headers, json=payload)
    number = (await response.json())["id"]
    store.change({"op": "duplicate", "id": "fire", "target": "two"})
    no = await listing(admin, OTHER)
    assert not no["entries"] and not no["report_url"]
    entry = {**ITEM, "status": "working", "resolution": "", "id": number, "revision": 1}
    change = {"generation": 0, "op": "save", "entry": entry}
    assert (await admin.post(OTHER, headers=ADMIN, json=change)).status == 409
    assert (await admin.post(API, headers=ADMIN, json=change)).status == 200
    assert (await admin.post(API, headers=ADMIN, json=change)).status == 409
    entry.update(revision=2, status="done")
    assert (await admin.post(API, headers=ADMIN, json=change)).status == 400
    entry["resolution"] = "Entität korrigiert und Lichtanzeige geprüft."
    assert (await admin.post(API, headers=ADMIN, json=change)).status == 200
    assert not (await listing(admin, status="active"))["entries"]
    (done,) = (await listing(admin, status="done"))["entries"]
    assert done["source"] == "panel" and done["revision"] == 3
    assert (await c.post(REPORT, headers=headers, json=payload)).status == 200
    zip_data = await (await admin.get("/export/fire", headers=ADMIN)).read()
    with ZipFile(io.BytesIO(zip_data)) as z:
        assert all(ITEM["title"].encode() not in z.read(p) for p in z.namelist())
    store.change({"op": "import"}, unpack(zip_data))
    assert (await listing(admin))["entries"] == [done]
    entry.update(revision=3, status="open")
    assert (await admin.post(API, headers=ADMIN, json=change)).status == 409
    store.change({"op": "delete", "id": "fire"})
    store.change({"op": "duplicate", "id": "two", "target": "fire"})
    assert not (await listing(admin))["entries"]


def test_v3_migration_and_restart(tmp_path):
    path = tmp_path / "test.sqlite3"
    store = Store(path)
    old = store.docs
    with store.db:
        store.db.execute("DROP TABLE todos")
        store.db.execute("PRAGMA user_version=3")
    store.db.close()
    store = Store(path)
    assert store.docs == old
    todos.save(store.db, "fire", store.docs["fire"], {**ITEM, "nonce": "x"}, nonce="x")
    store.db.close()
    store = Store(path)
    assert todos.counts(store.db) == {"fire": 1}
    assert store.db.execute("PRAGMA user_version").fetchone() == (4,)
    store.db.close()


@pytest.mark.skipif(not os.getenv("CHROME"), reason="requires local Chrome")
async def test_touch_and_mobile_report():
    async with fixture(server, False) as (url, cookie, stats), async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(
            has_touch=True, viewport={"width": 1280, "height": 799}
        )
        await page.context.add_cookies([cookie])
        failed = []
        page.on("pageerror", lambda e: failed.append(e))
        await page.goto(url)
        link = page.get_by_role("link", name="Problem melden")
        assert not await link.count()
        assert stats["requests"] and not stats["actions"]
        await page.goto(url + "?report=1")
        await link.tap()
        await page.wait_for_url(url + "report?panel=1")
        await expect(page.locator("#send")).to_be_enabled()
        await page.locator("#title").fill("Heizungsanzeige bleibt leer")
        await page.locator("#area").fill("Heizung")
        await page.locator("#details").fill(
            "Nach dem Raumwechsel fehlt die Temperatur."
        )
        await page.locator("#priority").select_option("high")
        if folder := os.getenv("TODO_UI_SHOTS"):
            Path(folder).mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=Path(folder) / "tablet.png")
        await page.set_viewport_size({"width": 390, "height": 844})
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if folder:
            await page.screenshot(path=Path(folder) / "phone.png")
        await page.locator("#send").tap()
        await expect(page.locator("#success")).to_contain_text("#1")
        await page.get_by_role("link", name="Zurück zum Dashboard").tap()
        await expect(link).to_be_visible()
        await page.goto(
            url + "report?title=%22%3E%3Csvg%20onload%3Dalert(1)%3E&area={{PROOF}}"
        )
        await expect(page.locator("#area")).to_have_value("{{PROOF}}")
        assert not await page.locator("svg[onload]").count()
        await page.locator("#title").fill("")
        await page.locator("#send").tap()
        await expect(page.locator("#error")).to_be_visible()
        assert not failed and not stats["actions"]
        await browser.close()
