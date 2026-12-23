import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect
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


@pytest.mark.skipif(
    not os.environ.get("CHROME"), reason="Set CHROME=chrome for a local Playwright run"
)
async def test_publication_urls(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(extra_http_headers=ADMIN)
        # Capture both copy paths without changing the workstation's clipboard.
        await page.add_init_script("""
            Object.defineProperty(navigator, 'clipboard', {
                configurable: true, value: {writeText: async text => {window.copied = text;}}
            });
            document.execCommand = cmd => {
                const node = document.activeElement;
                if (cmd !== 'copy' || node.tagName !== 'TEXTAREA') return false;
                window.copied = node.value.slice(node.selectionStart, node.selectionEnd);
                return true;
            };
        """)
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda dialog: dialog.accept())
        await page.goto(str(admin.make_url("/")))

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        await page.locator(".base-settings summary").click()
        field = page.get_by_label("Basis-URL für alle Dashboards")
        base = "https://panel.example.org"
        await field.fill(base + "/dashboard/fire/")
        await button("Basis-URL speichern").click()
        await page.locator("#toast.error").wait_for()
        await expect(field).to_be_visible()
        await field.fill(base)
        await button("Basis-URL speichern").click()
        await page.get_by_text("Basis-URL gespeichert", exact=True).wait_for()
        await page.reload()
        await expect(page.locator(".base-settings summary code")).to_have_text(base)
        await expect(page.locator(".tiles code")).to_have_text(
            base + "/dashboard/fire/"
        )

        await button("+ Neues Dashboard").click()
        await page.get_by_label("Name", exact=True).fill("Küche")
        await page.get_by_label("ID ·").fill("kueche")
        await button("Speichern").click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        await expect(button("URL kopieren")).to_have_count(0)
        await expect(page.locator("#workspace")).to_contain_text(
            "Nach der Veröffentlichung verfügbar"
        )
        await button("Veröffentlichen").click()
        await page.get_by_text("Veröffentlicht", exact=True).wait_for()
        url = base + "/dashboard/kueche/"
        await expect(page.locator("#workspace")).to_contain_text(url)
        await button("URL kopieren").click()
        await page.get_by_text("Kopiert", exact=True).wait_for()
        assert await page.evaluate("window.copied") == url

        await button("Dashboard deaktivieren").click()
        await button("Dashboard aktivieren").wait_for()
        await expect(button("URL kopieren")).to_have_count(0)
        await expect(page.locator("#workspace")).to_contain_text("aber deaktiviert")
        await button("‹ Übersicht").click()
        tile = page.locator(".tiles section").filter(has_text="Küche")
        copy = tile.get_by_role("button", name="URL kopieren")
        await expect(tile).to_contain_text("Deaktiviert")
        await expect(copy).to_have_count(0)
        await tile.get_by_role("button", name="Aktivieren", exact=True).click()
        await expect(tile.locator("code")).to_have_text(url)
        # A plain HTTP Ingress page has no Clipboard API.
        await page.evaluate("""() => {
            window.copied = null;
            Object.defineProperty(navigator,'clipboard',{value:undefined});
        }""")
        await copy.click()
        await page.get_by_text("Kopiert", exact=True).wait_for()
        assert await page.evaluate("window.copied") == url
        assert not errors
        await browser.close()


@pytest.mark.skipif(
    not os.environ.get("CHROME"), reason="Set CHROME=chrome for a local Playwright run"
)
async def test_direct_subscriptions_editor(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(extra_http_headers=ADMIN)
        page.set_default_timeout(7000)
        await page.goto(str(admin.make_url("/")))
        await page.get_by_text("Bearbeiten", exact=True).click()
        await page.get_by_role("button", name="Entitäten & Aktionen").click()
        query = page.get_by_placeholder("ID, Name, Gerät, Bereich oder Domain")
        modes = page.get_by_label("Aufbereitung")
        for entity, mode, other in (
            ("weather.forecast_home", "forecast", "todo"),
            ("weather.forecast_home", "forecast_daily", "todo"),
            ("weather.forecast_home", "forecast_hourly", "todo"),
            ("todo.shopping", "todo", "forecast"),
        ):
            await query.fill(entity)
            await page.get_by_role("button", name="ID manuell hinzufügen").click()
            await expect(modes.first.locator(f'option[value="{other}"]')).to_have_count(
                0
            )
            await modes.first.select_option(mode)
            await expect(modes.first).to_have_value(mode)
        await page.get_by_role("button", name="Speichern", exact=True).click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        await page.reload()
        await page.get_by_text("Bearbeiten", exact=True).click()
        await page.get_by_role("button", name="Entitäten & Aktionen").click()
        await expect(modes.first).to_have_value("todo")
        for i, mode in enumerate(("forecast_hourly", "forecast_daily", "forecast"), 1):
            await expect(modes.first.locator(f'option[value="{mode}"]')).to_have_count(
                0
            )
            await expect(modes.nth(i)).to_have_value(mode)
        await browser.close()
