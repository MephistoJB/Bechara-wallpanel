"""Isolated reference fixture. With --url, measure only and never issue actions."""

import argparse
import asyncio
import json
import platform
import re
import statistics
import subprocess
import time
from pathlib import Path

from aiohttp import web
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1] / "wallpanel"
STATE = {
    "time": "17:28",
    "date": "Montag, 21. Dezember",
    "weather": {"state": "Sonnig", "temperature": 15},
    "temp": "21,5 °C",
    "humidity": "45",
    "light": "on",
    "window": "off",
    "door": "off",
    "person": "home",
    "sonos": {
        "state": "playing",
        "media_title": "Gold",
        "media_artist": "Beispiel",
        "volume_level": 0.3,
    },
}


async def fixture():
    app = web.Application()
    clients = set()

    async def socket(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        clients.add(ws)
        try:
            await ws.send_json({"t": "init", "s": STATE})
            async for msg in ws:
                action = msg.json()["id"]
                if action == "light_toggle":
                    await ws.send_json({"t": "state", "s": {"light": "off"}})
                await ws.send_json(
                    {"t": "ack", "id": action, "ok": action == "light_toggle"}
                )
        finally:
            clients.discard(ws)
        return ws

    async def static(request):
        name = request.match_info.get("name") or "index.html"
        file = ROOT / "client.js" if name == "client.js" else ROOT / "example" / name
        response = web.Response(
            body=file.read_bytes(),
            content_type={
                ".js": "application/javascript",
                ".css": "text/css",
                ".html": "text/html",
            }[file.suffix],
        )
        response.enable_compression()
        return response

    app.router.add_get("/dashboard/fire/ws", socket)
    app.router.add_get("/dashboard/fire/", static)
    app.router.add_get("/dashboard/fire/{name:style.css|dashboard.js}", static)
    app.router.add_get("/{name:client.js}", static)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return runner, f"http://127.0.0.1:{runner.addresses[0][1]}/dashboard/fire/", clients


def native_reference(manifest):
    """Native HA cards, selected only in the temporary comparison browser."""
    ids = {e["alias"]: e["entity"] for e in manifest["entities"]}
    cards = [
        {"type": "clock"},
        {"type": "weather-forecast", "entity": ids["weather"], "show_forecast": False},
        {
            "type": "entities",
            "entities": [
                ids[k] for k in ("temp", "humidity", "window", "door", "person")
            ],
        },
        {"type": "light", "entity": ids["light"]},
        {"type": "media-control", "entity": ids["sonos"]},
    ]
    return {"views": [{"title": "Wallpanel-Vergleich", "cards": cards}]}


async def local_view(page, manifest):
    config = native_reference(json.loads(manifest.read_text()))

    async def route(ws):
        server = ws.connect_to_server()

        async def message(raw):
            data = json.loads(raw)
            if data.get("type") == "lovelace/config":
                ws.send(
                    json.dumps(
                        {
                            "id": data["id"],
                            "type": "result",
                            "success": True,
                            "result": config,
                        }
                    )
                )
            elif data.get("type", "").startswith("lovelace/") and data["type"].endswith(
                ("/save", "/delete", "/create", "/update")
            ):
                ws.send(
                    json.dumps(
                        {
                            "id": data["id"],
                            "type": "result",
                            "success": False,
                            "error": {"code": "blocked", "message": "Benchmark"},
                        }
                    )
                )
            else:
                server.send(raw)

        ws.on_message(message)

    await page.route_web_socket(re.compile(r".*/api/websocket$"), route)


async def run(browser, args, url, clients):
    page = await browser.new_page(viewport={"width": args.width, "height": args.height})
    tab = await page.context.new_cdp_session(page)
    root = await browser.new_browser_cdp_session()
    await tab.send("Performance.enable")
    counters = {"http": 0, "ws": 0, "ws_bytes": 0, "errors": 0}

    def count(key, value=1):
        counters[key] += value

    def opened(sock):
        count("ws")
        for event in ("framereceived", "framesent"):
            sock.on(
                event,
                lambda msg: count(
                    "ws_bytes", len(msg.encode() if isinstance(msg, str) else msg)
                ),
            )

    page.on("websocket", opened)
    page.on("request", lambda req: count("http"))
    page.on("pageerror", lambda err: count("errors"))

    async def sample():
        perf = {
            m["name"]: m["value"]
            for m in (await tab.send("Performance.getMetrics"))["metrics"]
        }
        procs = (await root.send("SystemInfo.getProcessInfo"))["processInfo"]
        renderers = [str(p["id"]) for p in procs if p["type"] == "renderer"]
        rss = None
        if renderers and platform.system() in ("Darwin", "Linux"):
            result = await asyncio.to_thread(
                subprocess.run,
                ["ps", "-o", "rss=", "-p", ",".join(renderers)],
                capture_output=True,
                check=False,
                text=True,
            )
            if result.stdout.strip():
                rss = sum(map(int, result.stdout.split()))
        return dict(
            seconds=time.monotonic() - start,
            heap=perf["JSHeapUsedSize"],
            nodes=perf["Nodes"],
            task=perf["TaskDuration"],
            renderer_rss_kib=rss,
            **counters,
        )

    def usage(a, b):
        return round((b["task"] - a["task"]) * 100 / (b["seconds"] - a["seconds"]), 3)

    if args.url:
        await page.goto(url)
        await asyncio.to_thread(
            input, "Anmelden und nach Laden der Testansicht Enter drücken. "
        )
        await tab.send("Network.enable")
        await tab.send("Network.clearBrowserCache")
    if args.native_manifest:
        await local_view(page, args.native_manifest)
    counters.update(http=0, ws=0, ws_bytes=0, errors=0)
    start = time.monotonic()
    await page.goto(url)
    view = page
    if args.url and await page.locator("iframe#panel[data-frame]").count():
        view = page.frame_locator("iframe#panel")
    await view.locator(args.ready).first.wait_for(timeout=60000)
    ready = round(1000 * (time.monotonic() - start), 1)
    if args.native_manifest:
        assert (
            await page.locator(
                "hui-clock-card,hui-entities-card,hui-light-card,hui-weather-forecast-card,hui-media-control-card"
            ).count()
            == 5
        )
    result = await page.evaluate("""() => ({
        elements:document.querySelectorAll("*").length,
        load_ms:performance.getEntriesByType("navigation")[0].loadEventEnd,
        js_encoded_bytes:performance.getEntriesByType("resource")
          .filter(e=>e.initiatorType==="script"||/\\.js($|[?#])/.test(e.name))
          .reduce((n,e)=>n+e.encodedBodySize,0)
    })""")
    result.update(
        mode="live" if args.url else "fixture",
        browser=browser.version,
        host=platform.platform(),
        width=args.width,
        height=args.height,
        ready_ms=ready,
    )
    if args.screenshot:
        await page.screenshot(path=args.screenshot)
    initial = await sample()
    deadline = time.monotonic() + args.idle
    while time.monotonic() < deadline:
        await asyncio.sleep(min(300, max(0, deadline - time.monotonic())))
        if args.idle > 300:
            print(json.dumps(await sample()), flush=True)
    idle = await sample()
    result.update(initial=initial, idle=idle, idle_main_thread_pct=usage(initial, idle))
    if not args.url:
        assert len(clients) == 1 and idle["ws"] == 1 and idle["http"] == initial["http"]
        (ws,) = clients
        start_click = time.monotonic()
        await page.locator("#light").click()
        await page.locator("#light[aria-pressed=false]").wait_for()
        result["click_to_dom_ms"] = round((time.monotonic() - start_click) * 1000, 1)
        timings = []
        for i in range(20):
            value = str(30 + i)
            t = time.monotonic()
            await ws.send_json({"t": "state", "s": {"humidity": value}})
            await page.wait_for_function(
                "v=>document.getElementById('humidity').textContent===v",
                arg=value + " %",
            )
            timings.append((time.monotonic() - t) * 1000)
            await asyncio.sleep(0.2)
        result["state_to_dom_median_ms"] = round(statistics.median(timings), 1)
        final = await sample()
        result.update(
            end=final,
            updates_main_thread_pct=usage(idle, final),
            overall_main_thread_pct=usage(initial, final),
        )
        assert not final["errors"]
    print(json.dumps(result, indent=2), flush=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--idle", type=float, default=10)
    parser.add_argument("--screenshot")
    parser.add_argument("--url")
    parser.add_argument("--ready", default="#connection.online")
    parser.add_argument(
        "--native-manifest",
        type=Path,
        help="Local test manifest with the example aliases. Only with --url pointing to HA /lovelace/0.",
    )
    args = parser.parse_args()
    if args.native_manifest:
        if not args.url:
            parser.error("--native-manifest requires --url")
        args.ready = "hui-media-control-card"
    runner, url, clients = (None, args.url, None) if args.url else await fixture()
    try:
        async with (
            async_playwright() as p,
            await p.chromium.launch(
                channel=args.channel, headless=not args.url
            ) as browser,
        ):
            await run(browser, args, url, clients)
    finally:
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
