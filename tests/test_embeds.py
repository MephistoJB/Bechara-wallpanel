"""Exercise ordinary nested frames with the real app and offline HTTPS fixtures."""

import os
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import async_playwright, expect
from test_app import BASE, HOST, login, shell_info
from test_app import site as site  # noqa: PLC0414

from tools.compare_arch import fixture
from wallpanel import server
from wallpanel.storage import encode


async def test_only_live_dashboard_documents_allow_https_frames(site):
    _, client, _, calls = site
    headers = await login(client, calls)
    path, _ = await shell_info(client, headers)
    host = await client.get(BASE, headers=headers)
    csp = "Content-Security-Policy"
    assert f"frame-src https://fire.example{path}" in host.headers[csp].split("; ")
    assert "frame-ancestors 'none'" in host.headers[csp]
    assert host.headers["X-Frame-Options"] == "DENY"
    for policy in (server.ADMIN_CSP, server.PREVIEW_CSP, server.DENIED):
        assert "https:" not in policy
    live = await client.get(path, headers=HOST)
    assert live.headers["Referrer-Policy"] == "no-referrer"
    rules = set(live.headers[csp].split("; "))
    assert {
        "sandbox allow-scripts",
        "frame-ancestors 'self'",
        "frame-src https:",
        "child-src 'none'",
        "connect-src 'none'",
        "worker-src 'none'",
        "form-action 'none'",
        "default-src 'none'",
    } <= rules


async def test_nested_navigation_cannot_start_or_complete_login(site):
    svc, client, _, calls = site
    embedded = {**HOST, "Sec-Fetch-Dest": "iframe"}
    r = await client.get(BASE, headers=embedded, allow_redirects=False)
    assert r.status == 403 and not r.cookies and not svc.auth.pending
    r = await client.get(BASE, headers=HOST, allow_redirects=False)
    state = parse_qs(urlsplit(r.headers["Location"]).query)["state"][0]
    name = "__Host-wp_login_fire_" + state
    embedded["Cookie"] = name + "=" + r.cookies[name].value
    path = "/callback?state=" + state + "&code=user"
    r = await client.get(path, headers=embedded, allow_redirects=False)
    assert r.status == 403 and not calls and state in svc.auth.pending
    embedded["Sec-Fetch-Dest"] = "document"
    r = await client.get(path, headers=embedded, allow_redirects=False)
    assert r.status == 302 and state not in svc.auth.pending


@pytest.mark.skipif(not os.getenv("CHROME"), reason="requires local Chrome")
async def test_external_frame_navigation_and_isolation():
    class Board(server.Store):
        def __init__(self, path):
            super().__init__(path)
            html = b"""<!doctype html><iframe src="https://public.invalid/"></iframe>
            <script>window.violations = [];
            document.addEventListener('securitypolicyviolation',
                e => violations.push(e.effectiveDirective));</script>"""
            self.docs["fire"]["live"]["index.html"] = encode(html)

    requests = []

    async def remote(route):
        req = route.request
        requests.append(req.url)
        path = urlsplit(req.url).path
        if path == "/data":
            assert req.headers["origin"] == "null"
            await route.fulfill(
                body="Ready", headers={"Access-Control-Allow-Origin": "*"}
            )
            return
        assert "referer" not in req.headers
        headers = {
            "/deny": {"X-Frame-Options": "DENY"},
            "/policy": {"Content-Security-Policy": "frame-ancestors 'none'"},
        }.get(path, {})
        await route.fulfill(
            content_type="text/html",
            headers=headers,
            body="""<button id="sample" onclick="this.textContent='Touched'">Wait</button>
            <a href="/away" target="_top">Top</a><a href="/inside">Next</a>
            <script>fetch('/data').then(r=>r.text()).then(s=>{
              document.querySelector('button').textContent=s;
            });</script>""",
        )

    with patch.object(server, "Store", Board):
        async with (
            fixture(server, False) as (url, cookie, stats),
            async_playwright() as pw,
        ):
            browser = await pw.chromium.launch(channel=os.environ["CHROME"])
            page = await browser.new_page(has_touch=True)
            await page.context.add_cookies([cookie])
            await page.route(re.compile(r"^https?://[a-z]+\.invalid(:9443)?/"), remote)
            await page.goto(url)
            board = page.frames[1]
            child = board.child_frames[0]
            button = child.locator("#sample")
            await expect(button).to_have_text("Ready", timeout=15000)
            await button.tap()
            await expect(button).to_have_text("Touched")
            assert await child.evaluate("""() => {
                function denied(f) {
                    try { f(); return false; }
                    catch (e) { return e.name === 'SecurityError'; }
                }
                return origin === 'null' && !document.referrer &&
                    denied(()=>parent.document) && denied(()=>top.document) &&
                    denied(()=>document.cookie) && denied(()=>localStorage.length) &&
                    !window.Wallpanel;
            }""")
            # A nested opaque window cannot claim the channel even if given
            # the correct path before the real client connects.
            await child.evaluate(
                """path => {
                const channel = new MessageChannel();
                window.received = false;
                channel.port1.onmessage = () => { window.received = true; };
                top.postMessage(path, '*', [channel.port2]);
            }""",
                urlsplit(board.url).path,
            )
            await child.get_by_text("Top").tap()
            await board.add_script_tag(url="/client.js")
            await board.evaluate("""() => new Promise(resolve => {
                Wallpanel.onStatus(s => { if (s === 'online') resolve(true); });
                setTimeout(()=>resolve(false),5000);
            }).then(ok => { if(!ok) throw Error('offline'); })""")
            assert not await child.evaluate("window.received")
            await child.get_by_text("Next").tap()
            await child.wait_for_url("https://public.invalid/inside")
            await expect(button).to_have_text("Ready", timeout=15000)

            async def navigate(target):
                await board.evaluate(
                    """target => new Promise(resolve=>{
                    const frame = document.querySelector('iframe');
                    frame.onload = () => resolve(true);
                    frame.src = target;
                })""",
                    target,
                )

            await navigate("https://lan.invalid:9443/")
            await expect(button).to_have_text("Ready", timeout=15000)
            for path in ["deny", "policy"]:
                target = "https://public.invalid/" + path
                await navigate(target)
                assert target in requests
                assert await child.locator("#sample").count() == 0
            await navigate("http://public.invalid/")
            await board.wait_for_function("() => violations.includes('frame-src')")
            assert all(u.startswith("https://") for u in requests)
            assert page.url == url and len(page.context.pages) == 1
            assert stats["websockets"] == 1 and not stats["actions"]
            await browser.close()
