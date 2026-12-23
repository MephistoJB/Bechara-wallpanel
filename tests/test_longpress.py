"""Authenticated, opt-in long presses. No real device or HA service calls."""

import os
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN, BASE, HOST, ORIGIN, login, shell_info
from test_app import site as site  # noqa: PLC0414

from wallpanel import isolation, longpress

MSG = {
    "t": "hold",
    "id": "h" + "1" * 32,
    "area": "Eingang",
    "label": "Tür",
    "element": "contact1",
    "aliases": ["door"],
    "point": [50, 90, 1280, 800],
    "disabled": False,
    "moving": True,
    "events": ["11:05:12 Tipp contacts"],
    "value": "on",
}


@pytest.mark.parametrize("enabled", [False, True])
async def test_live_socket(site, enabled):
    service, client, admin, calls = site
    doc = service.store.docs["fire"]
    if enabled:
        doc["manifest"]["longpress"] = {"enabled": True}
    h = await login(client, calls)
    frame, proof = await shell_info(client, h)
    response = await client.get(frame, headers=HOST)
    assert ("wp-hold-mark" in await response.text()) is enabled
    async with client.ws_connect(
        BASE + "ws", headers=h, origin=ORIGIN, protocols=[proof]
    ) as ws:
        assert (await ws.receive_json(timeout=4))["t"] == "init"

        async def submit(**fields):
            await ws.send_json({**MSG, **fields})
            reply = await ws.receive_json(timeout=3)
            assert reply["t"] == "hold"
            return reply

        assert "error" in await submit(board="another")
        assert "error" in await submit(events=["private"])
        assert "error" in await submit(events=MSG["events"] * 6)
        assert "error" in await submit(priority="high")
        assert "error" in await submit(point=[0, 0, -1, 50])
        for _ in range(2):
            r = await submit()
            if enabled:
                assert r["number"] == 1
            else:
                assert r["error"] == "denied"
    result = await (await admin.get("/api/fire/todos", headers=ADMIN)).json()
    assert len(result["entries"]) == int(enabled)
    if enabled:
        item = result["entries"][0]
        assert (
            item["source"] == "panel" and item["status"] == "open" and item["created"]
        )
        assert item["dashboard_revision"] == doc["revision"]
        assert all(
            w in item["details"]
            for w in (
                "contact1",
                "door → binary_sensor.eg_fl_haustur",
                "Tipp contacts",
                "1280 × 800",
            )
        )


def test_private_values():
    doc = {
        "manifest": {
            "longpress": {"enabled": True, "history": False},
            "entities": [
                {
                    "alias": "a",
                    "entity": "climate.demo",
                    "read": True,
                    "attributes": ["current_temperature", "code"],
                },
                {"alias": "b", "entity": "sensor.private", "read": False},
                {"alias": "c", "entity": "input_text.demo", "read": True},
            ],
            "aggregates": [{"alias": "combo", "sources": ["a", "c"]}],
        }
    }
    states = {
        "climate.demo": {
            "s": "heat",
            "a": {"current_temperature": 21, "code": "private"},
        },
        "input_text.demo": {"s": "1234"},
    }
    r = longpress.diagnostics(
        dict(MSG, aliases=["combo", "b"], value="private"), doc, states, {}
    )
    assert "current_temperature=21" in r["details"]
    assert not any(w in r["details"] for w in ("private", "1234", "Tipp contacts"))


@pytest.mark.skipif(not os.environ.get("CHROME"), reason="requires Chrome")
async def test_hold_gesture():
    doc = {"manifest": {"id": "test", "longpress": {"enabled": True, "duration": 1500}}}

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/dashboard/test/":
            page = isolation.shell("local", doc, ORIGIN)
            return await route.fulfill(body=page.text, headers=dict(page.headers))
        if path == "/client.js":
            return await route.fulfill(path="wallpanel/client.js")
        if not path.startswith("/frame/test/"):
            return await route.abort()
        markup = b"""<!doctype html><meta charset="utf-8"><script defer src="/client.js"></script>
        <main data-report-area="Home"><button id="light" data-alias="lamp" data-report="Test light" onclick="window.clicked++" onpointerup="window.released++"><span>test</span></button>
        <input type=password value="private"><button disabled id="broken">Unavailable</button>
        <script>window.clicked=window.released=0</script></main>"""
        return await route.fulfill(
            content_type="text/html",
            body=longpress.inject(markup, doc),
            headers={
                "Content-Security-Policy": isolation.frame_policy(
                    ORIGIN, "test", path.split("/")[3]
                )
            },
        )

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page()
        page.set_default_timeout(6500)
        await page.route("**/*", serve)
        await page.add_init_script("""if(window===top){
        window.sent=[];
        window.WebSocket=class {
          constructor(){this.readyState=1;setTimeout(()=>this.onmessage({data:'{"t":"init","s":{}}'}),0)}
          send(d){const m=JSON.parse(d);sent.push(m);this.onmessage({data:JSON.stringify({t:'hold',id:m.id,number:42})})}
          close(){}
        }}""")
        await page.goto(ORIGIN + "/dashboard/test/")
        f = page.frame_locator("#panel")
        button = f.locator("#light")
        await button.click()
        await button.hover()
        await page.mouse.down()
        await expect(button).to_have_class("wp-hold-mark")
        await page.mouse.up()
        await expect(button).to_have_class("")
        assert await page.evaluate("sent") == []
        await page.mouse.down()
        await expect(f.locator("#wp-hold-status")).to_have_text("To-do #42 erstellt")
        await page.mouse.up()
        assert await button.evaluate("()=>[window.clicked,window.released]") == [1, 1]
        await button.click()
        assert await button.evaluate("()=>[window.clicked,window.released]") == [2, 2]
        await f.locator("input").hover()
        await page.mouse.down()
        await page.wait_for_timeout(1650)
        await page.mouse.up()
        reports = await page.evaluate("sent")
        assert len(reports) == 1 and reports[0]["aliases"] == ["lamp"]
        assert reports[0]["area"] == "Home" and reports[0]["label"] == "Test light"
        assert "private" not in str(reports)
        await browser.close()
