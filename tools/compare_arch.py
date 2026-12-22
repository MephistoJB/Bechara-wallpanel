"""Loopback A/B test of 1.0.1 and the current HTTP servers, with a mock HA feed."""

import argparse
import asyncio
import importlib
import io
import json
import platform
import secrets
import socket
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, web
from playwright.async_api import Error, async_playwright

from tools.benchmark import STATE

ROOT = Path(__file__).resolve().parents[1]
# Export only the reviewed app code. No working tree checkout or credentials.
BASELINE = "32a4b491fc1fb91cd084b8cd3be4bcd3f7772f1b"
READY = """
document.addEventListener('DOMContentLoaded', () => {
    const lamp = document.querySelector('#light');
    if (!lamp) return;
    function observe() {
        if (lamp.disabled || !document.querySelector('#connection.online')) return;
        window.readyAt = performance.timeOrigin + performance.now();
        observer.disconnect();
    }
    const observer = new MutationObserver(observe);
    observer.observe(lamp, {attributes:true});
    observe();
});
"""
CLICKS = """
async n => {
    const lamp = document.querySelector('#light');
    const timings = [];
    for (let i=0; i<n; i++) {
        const previous = lamp.getAttribute('aria-pressed');
        await new Promise(resolve => {
            const observer = new MutationObserver(() => {
                if (lamp.getAttribute('aria-pressed') === previous) return;
                timings.push(performance.now() - start);
                observer.disconnect();
                resolve();
            });
            observer.observe(lamp, {attributes:true, attributeFilter:['aria-pressed']});
            const start = performance.now();
            lamp.click();
        });
        await new Promise(resolve => setTimeout(resolve, 200));
    }
    return timings;
}
"""


def baseline(path):
    data = subprocess.check_output(["git", "archive", BASELINE, "wallpanel"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(path, filter="data")
    (path / "wallpanel").rename(path / "baseline_app")
    sys.path.insert(0, str(path))
    try:
        return importlib.import_module("baseline_app.server")
    finally:
        sys.path.pop(0)


@asynccontextmanager
async def fixture(server, old):
    stats = {"requests": 0, "websockets": 0, "actions": 0, "payload": 0}

    async def serve(ws, *args):
        stats["websockets"] += 1
        await ws.send_json({"t": "init", "s": STATE})
        async for message in ws:
            action = message.json()
            assert action["t"] == "action" and action["id"] == "light_toggle"
            stats["actions"] += 1
            state = "off" if stats["actions"] % 2 else "on"
            await ws.send_json({"t": "state", "s": {"light": state}})
            await ws.send_json({"t": "ack", "id": "light_toggle", "ok": True})

    async def count(request, response):
        if response.status != 101:
            stats["requests"] += 1
            stats["payload"] += response.content_length or 0

    store = server.Store(":memory:")
    async with ClientSession() as http:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        options = {
            "ha_internal": origin,
            "ha_url": "http://localhost:8123",
            "dashboards": [{"id": "fire", "origin": origin}],
            "allow_http": True,
        }
        app = server.Server(store, options, http, "fixture")
        app.public.on_response_prepare.append(count)
        raw = secrets.token_urlsafe(36)
        now = time.time()
        store.session(
            server.digest(raw),
            {
                "user": "a" * 32,
                "admin": True,
                "id": "fixture",
                "dashboard": "fire",
                "origin": origin,
                "checked": now,
                "renew": now + 600,
                "expires": now + 600,
                "blocked": False,
                "connections": 0,
            },
        )
        cookie = {
            "name": "wp_sid" if old else "wp_sid_fire",
            "value": raw,
            "url": origin + "/",
            "httpOnly": True,
            "sameSite": "Lax",
        }
        runner = web.AppRunner(app.public, access_log=None)
        with patch.object(server.stream, "serve", serve):
            try:
                await runner.setup()
                await web.SockSite(runner, sock).start()
                yield origin + "/dashboard/fire/", cookie, stats
            finally:
                await runner.cleanup()
                sock.close()
                store.db.close()


async def sample(browser_cdp, targets):
    proc = (await browser_cdp.send("SystemInfo.getProcessInfo"))["processInfo"]
    cpu = {p["id"]: p["cpuTime"] for p in proc if p["type"] == "renderer"}
    rows = await asyncio.to_thread(
        subprocess.check_output,
        ["ps", "-o", "pid=,time=,rss=", "-p", ",".join(map(str, cpu))],
        text=True,
    )
    rss = 0
    for row in rows.splitlines():
        pid, elapsed, size = row.split()
        rss += int(size)
        # macOS Chrome may report zero cpuTime via SystemInfo.
        if platform.system() == "Darwin":
            parts = reversed(elapsed.split(":"))
            cpu[int(pid)] = sum(float(x) * 60**i for i, x in enumerate(parts))
    assert rss and len(cpu) == len(rows.splitlines())
    perf = {"TaskDuration": 0, "JSHeapUsedSize": 0}
    for target in targets:
        metrics = (await target.send("Performance.getMetrics"))["metrics"]
        for item in metrics:
            if item["name"] in perf:
                perf[item["name"]] += item["value"]
    return time.monotonic(), cpu, perf, rss


def usage(before, after):
    t, cpu, perf, _ = before
    duration = after[0] - t
    assert cpu and cpu.keys() == after[1].keys(), "Renderer set changed"
    delta = sum(after[1].values()) - sum(cpu.values())
    task = after[2]["TaskDuration"] - perf["TaskDuration"]
    return 100 * delta / duration, 100 * task / duration


async def run(browser, server, old, args):
    async with fixture(server, old) as (url, cookie, stats):
        page = await browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(type(e).__name__))
        await page.context.add_cookies([cookie])
        await page.add_init_script(READY)
        cdp = await page.context.new_cdp_session(page)
        root = await browser.new_browser_cdp_session()
        await cdp.send("Performance.enable")
        response = await page.goto(url)
        assert response.status == 200 and page.url == url
        assert len(page.frames) == (1 if old else 2)
        frame = page.frames[-1]
        await frame.wait_for_function("() => !!window.readyAt", timeout=10000)
        if not old:
            assert await frame.evaluate("window.origin") == "null"
        ready_at = await frame.evaluate("window.readyAt")
        start, load = await page.evaluate(
            "[performance.timeOrigin, performance.getEntriesByType('navigation')[0].loadEventEnd]"
        )
        elements = sum(
            [
                await f.evaluate("document.querySelectorAll('*').length")
                for f in page.frames
            ]
        )
        targets = [cdp]
        if not old:
            try:
                child = await page.context.new_cdp_session(frame)
            except Error as e:
                if "part of the parent frame" not in str(e):
                    raise
            else:
                await child.send("Performance.enable")
                targets.append(child)
        await asyncio.sleep(1)
        initial = stats.copy()
        t0 = await sample(root, targets)
        await asyncio.sleep(args.idle)
        idle = await sample(root, targets)
        idle_cpu, idle_task = usage(t0, idle)
        assert stats == initial
        t1 = await sample(root, targets)
        times = await asyncio.wait_for(frame.evaluate(CLICKS, args.clicks), timeout=30)
        active = await sample(root, targets)
        active_cpu, active_task = usage(t1, active)
        assert not errors and stats["websockets"] == 1
        assert stats["actions"] == args.clicks
        assert stats["requests"] == initial["requests"]
        await page.close()
        return dict(
            load_ms=load,
            ready_ms=ready_at - start,
            click_ms=statistics.median(times),
            idle_renderer_pct=idle_cpu,
            active_renderer_pct=active_cpu,
            idle_task_pct=idle_task,
            active_task_pct=active_task,
            rss_mib=idle[3] / 1024,
            targets=len(targets),
            renderers=len(idle[1]),
            js_heap_mib=idle[2]["JSHeapUsedSize"] / 2**20,
            elements=elements,
            **stats,
        )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--idle", type=float, default=10)
    parser.add_argument("--clicks", type=int, default=20)
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    if args.rounds < 1 or not 0 < args.idle <= 30 or not 1 <= args.clicks <= 100:
        parser.error("Use positive rounds, idle <= 30 s, clicks <= 100")
    with tempfile.TemporaryDirectory() as temp:
        old = baseline(Path(temp))
        new = importlib.import_module("wallpanel.server")
        for code in ("index.html", "dashboard.js", "style.css"):
            assert (old.ROOT / "example" / code).read_bytes() == (
                new.ROOT / "example" / code
            ).read_bytes()
        samples = {"baseline": [], "current": []}
        async with async_playwright() as pw:
            for i in range(args.rounds):
                order = ["baseline", "current"]
                if i % 2:
                    order.reverse()
                for label in order:
                    async with await pw.chromium.launch(
                        channel=args.channel
                    ) as browser:
                        if not i and label == "baseline":
                            print(browser.version, platform.platform(), vars(args))
                        item = await run(
                            browser,
                            old if label == "baseline" else new,
                            label == "baseline",
                            args,
                        )
                    samples[label].append(item)
                    print(label, json.dumps(item), flush=True)
        for label, rows in samples.items():
            summary = {
                k: round(statistics.median(r[k] for r in rows), 3) for k in rows[0]
            }
            print("median", label, json.dumps(summary))


if __name__ == "__main__":
    asyncio.run(main())
