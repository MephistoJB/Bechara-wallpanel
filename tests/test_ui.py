import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414


@pytest.mark.skipif(
    not os.environ.get("CHROME"), reason="Set CHROME=chrome for a local Playwright run"
)
async def test_ui(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(
            extra_http_headers=ADMIN, viewport={"width": 1280, "height": 800}
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda e: print(e.text[:140]) if e.type == "error" else None)
        await page.goto(str(admin.make_url("/")))
        await page.get_by_text("Bearbeiten", exact=True).click()
        await page.locator(".CodeMirror").wait_for()
        preview = page.frame_locator("iframe").frame_locator("iframe")
        await preview.locator("#connection.online").wait_for()
        assert await preview.locator("#temp").inner_text() == "21,5 °C"
        assert await preview.locator("body").evaluate("()=>window.origin") == "null"
        assert await preview.locator("body").evaluate("()=>!document.referrer")
        if os.environ.get("UI_SHOT"):
            await page.screenshot(path=os.environ["UI_SHOT"])
        sizes = page.locator("[data-size]")
        root = Path(__file__).parents[1] / "wallpanel/example"
        lengths = [
            (root / name).stat().st_size
            for name in ("index.html", "style.css", "dashboard.js")
        ]

        def displayed(n):
            return f"{n:,} B".replace(",", ".")

        assert await sizes.all_text_contents() == list(
            map(displayed, [*lengths, sum(lengths)])
        )
        assert (
            await page.get_by_label("Datei", exact=True).locator("option").count() == 3
        )
        await page.locator(".CodeMirror").evaluate(
            "el=>el.CodeMirror.replaceRange('ä€',{line:0,ch:0})"
        )
        assert await sizes.last.text_content() == displayed(sum(lengths) + 5)
        await page.get_by_role("button", name="Rückgängig").click()
        assert await sizes.last.text_content() == displayed(sum(lengths))
        for name in (
            "Entitäten & Aktionen",
            "Zugriffsberechtigungen",
            "Assets",
            "Versionen",
            "Einstellungen",
            "Code",
        ):
            await page.get_by_role("button", name=name, exact=True).click()
        await page.get_by_role("button", name="Speichern", exact=True).click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        assert not errors
        await browser.close()
