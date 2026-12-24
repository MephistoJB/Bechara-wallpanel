"""Edit a Home Connect start action in isolated Ingress without calling HA."""

import os

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414


@pytest.mark.skipif(not os.environ.get("CHROME"), reason="A local Chrome is required")
async def test_edit_oven_action(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(extra_http_headers=ADMIN)
        page.set_default_timeout(12000)
        await page.goto(str(admin.make_url("/")))

        async def edit():
            await page.get_by_text("Bearbeiten", exact=True).click()
            await page.get_by_role("button", name="Entitäten & Aktionen").click()

        await edit()
        await page.get_by_placeholder("ID, Name, Gerät, Bereich oder Domain").fill(
            "select.oven_active"
        )
        await page.get_by_role("button", name="ID manuell hinzufügen").click()
        await page.get_by_label("Steuern", exact=True).first.check()
        service = "set_program_and_options"
        await page.locator(
            "select:has(option[value=set_program_and_options])"
        ).select_option(service)
        await page.get_by_role("button", name="+ Aktion", exact=True).first.click()
        await expect(
            page.get_by_text("Diese Aktion startet den Ofen.", exact=False)
        ).to_be_visible()
        fields = {
            "HA-Geräte-ID des Backofens": "a" * 32,
            "Erlaubte Heizarten (HA-IDs), eine je Zeile": "cooking_oven_program_heating_mode_hot_air",
            "Temperatur (°C) · Min.": "100",
            "Temperatur (°C) · Max.": "200",
            "Dauer (Sekunden) · Min.": "600",
            "Dauer (Sekunden) · Max.": "3600",
        }
        for label, value in fields.items():
            field = page.get_by_label(label, exact=True)
            await expect(field).to_be_empty()
            await field.fill(value)
        await page.get_by_role("button", name="Speichern", exact=True).click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        await page.reload()
        await edit()
        fields["Temperatur (°C) · Schrittweite"] = "5"
        fields["Dauer (Sekunden) · Schrittweite"] = "300"
        for label, value in fields.items():
            await expect(page.get_by_label(label, exact=True)).to_have_value(value)
        await browser.close()
