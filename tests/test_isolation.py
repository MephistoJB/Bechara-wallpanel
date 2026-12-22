"""One browser profile, two sessions, actual isolated documents, mock HA only."""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN, BASE, HOST, ORIGIN, A, B, login, shell_info
from test_app import site as site  # noqa: PLC0414

from wallpanel.auth import digest
from wallpanel.storage import encode


async def test_publication_and_rotation(site):
    svc, c, admin, calls = site

    async def urls():
        o = await (await admin.get("/api", headers=ADMIN)).json()
        return {d["id"]: d["url"] for d in o["dashboards"]}

    async def write(**body):
        assert (await admin.post("/api", headers=ADMIN, json=body)).status == 200

    src = svc.store.docs["fire"]
    manifest = dict(src["manifest"], id="kueche")
    base = "/dashboard/kueche/"
    await write(
        op="save", revision=0, files=src["files"], manifest=manifest, publish=False
    )
    assert (await urls())["kueche"] == ""
    assert (await c.get(base, headers=HOST)).status == 404
    await write(
        op="save", revision=1, files=src["files"], manifest=manifest, publish=True
    )
    assert await urls() == {"fire": ORIGIN + BASE, "kueche": ORIGIN + base}
    h = await login(c, calls, key="kueche")
    frame, proof = await shell_info(c, h, "kueche")
    assert (await c.get(frame, headers=HOST)).status == 200
    await write(op="enable", id="kueche", enabled=False)
    assert (await urls())["kueche"] == ""
    assert (await c.get(base, headers=h)).status == 404
    assert (await c.get(frame, headers=HOST)).status == 404
    await write(op="enable", id="kueche", enabled=True)
    await write(
        op="save",
        revision=4,
        files={"index.html": encode(b"Hello")},
        manifest=manifest,
        publish=True,
    )
    assert (await c.get(frame, headers=HOST)).status == 403
    assert (
        await c.get(base + "check", headers={**h, "X-Wallpanel-View": proof})
    ).status == 409
    updated, _ = await shell_info(c, h, "kueche")
    svc.grants[updated.split("/")[-2]] = (next(iter(svc.store.sessions)), 0)
    assert (await c.get(updated, headers=HOST)).status == 403
    await write(op="base_url", base_url="https://wall.example")
    assert not svc.store.sessions
    assert (await urls())["kueche"] == "https://wall.example" + base
    assert (await c.get(base, headers=h)).status == 404


@pytest.mark.skipif(not os.getenv("CHROME"), reason="requires local Chrome")
async def test_frames_in_one_profile(site):
    svc, c, admin, _calls = site
    origin = str(c.make_url("/")).rstrip("/")
    svc.auth.allow_http = True
    svc.auth.set_base_url(origin)
    store = svc.store
    root = Path(__file__).parents[1] / "dashboards/schlafzimmer"
    # If the project includes the optional room example, also exercise its fonts.
    if root.is_dir():
        files = {
            str(f.relative_to(root)): encode(f.read_bytes())
            for f in root.rglob("*")
            if f.is_file()
            and (
                f.name in ("index.html", "style.css", "dashboard.js")
                or f.parent.name == "assets"
            )
        }
        manifest = json.loads((root / "manifest.json").read_text())
    else:
        files = store.docs["fire"]["files"]
        manifest = dict(store.docs["fire"]["manifest"], id="schlafzimmer")
    manifest.update(access="selected", users={B: "view"})
    store.change(
        {
            "op": "save",
            "manifest": manifest,
            "files": files,
            "revision": 0,
            "publish": True,
        }
    )
    store.docs["fire"]["manifest"]["users"] = {A: "control"}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        ctx = await browser.new_context(viewport={"width": 1280, "height": 800})
        pages = []
        for key, user in [("fire", A), ("schlafzimmer", B)]:
            now = time.time()
            store.session(
                digest(key),
                {
                    "user": user,
                    "admin": user == A,
                    "origin": origin,
                    "access_token": "guest" if user == B else "user",
                    "refresh_token": "fixture",
                    "id": key,
                    "dashboard": key,
                    "expires": now + 600,
                    "checked": now,
                    "renew": now + 500,
                    "blocked": False,
                    "connections": 0,
                },
            )
            await ctx.add_cookies(
                [
                    {
                        "name": "wp_sid_" + key,
                        "value": key,
                        "url": origin + "/",
                        "httpOnly": True,
                        "sameSite": "Lax",
                    }
                ]
            )
            pages.append(await ctx.new_page())

        async def open_board(page, key):
            await page.goto(origin + "/dashboard/" + key + "/", timeout=60000)
            child = page.frames[1]
            await child.wait_for_function("() => !!window.Wallpanel")
            assert await child.evaluate("""() => new Promise(resolve => {
                Wallpanel.onStatus(s=>{if(s==='online') resolve(true)});
                setTimeout(()=>resolve(false),8000);
            })""")
            assert await child.evaluate("()=>window.origin") == "null"
            assert await child.evaluate("""() => {
              function blocked(f) { try { f(); return false; } catch(e) { return e.name==='SecurityError'; } }
              return blocked(()=>parent.document) && blocked(()=>document.cookie) &&
                     blocked(()=>localStorage.length) && blocked(()=>sessionStorage.length) &&
                     !document.referrer && !window.frameElement;
            }""")
            assert await child.evaluate(
                """async base => {
              try {await fetch(base+'/dashboard/fire/check');return false} catch(e) {return true}
            }""",
                origin,
            )
            return child

        fire, room = await asyncio.gather(
            open_board(pages[0], "fire"), open_board(pages[1], "schlafzimmer")
        )
        assert len(svc.clients) == 2
        if root.is_dir():
            assert await room.evaluate(
                """async()=>{await document.fonts.ready;return Array.from(document.fonts).some(f=>f.status==='loaded') && !Array.from(document.fonts).some(f=>f.status==='error')}"""
            )

        async def click(child, action):
            return await child.evaluate(
                """id=>new Promise(resolve=>{
              Wallpanel.onAck(resolve);Wallpanel.action(id);
              setTimeout(()=>resolve({}),5000);
            })""",
                action,
            )

        assert (await click(fire, "light_toggle"))["ok"]
        assert (await click(room, "light_toggle"))["error"] == "denied"
        await fire.evaluate(
            """()=>{var c=new MessageChannel();parent.postMessage(location.pathname,'*',[c.port2])}"""
        )
        assert (await click(fire, "light_toggle"))["ok"]
        assert store.sessions[digest("fire")]["connections"] == 1
        await svc.disconnect(digest("fire"), 1012)
        await expect(fire.locator("#connection.offline")).to_be_visible()
        await expect(fire.locator("#connection.online")).to_be_visible(timeout=10000)
        assert store.sessions[digest("fire")]["connections"] == 2
        assert store.sessions[digest("schlafzimmer")]["connections"] == 1
        assert (
            await pages[0].evaluate(
                "async()=>(await fetch('logout',{method:'POST'})).status"
            )
            == 204
        )
        await expect(fire.locator("#connection.expired")).to_be_visible()
        assert {k["name"] for k in await ctx.cookies()} == {"wp_sid_schlafzimmer"}
        assert (await click(room, "light_toggle"))["error"] == "denied"
        # Revoke while disconnected. A failed handshake exposes only code
        # 1006 to JS, the same-origin check must stop the reconnect loop.
        await svc.disconnect(digest("schlafzimmer"), 1012)
        async with pages[1].expect_response(
            lambda r: r.url.endswith("/schlafzimmer/check"), timeout=15000
        ) as checked:
            assert (
                await admin.post(
                    "/api", headers=ADMIN, json={"op": "revoke", "id": "schlafzimmer"}
                )
            ).status == 200
        assert (await checked.value).status == 401
        await expect(pages[1].locator("#refresh")).to_be_visible()
        assert not store.sessions
        await browser.close()
