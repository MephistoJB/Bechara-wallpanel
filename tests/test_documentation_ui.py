"""Use the real Ingress app and local HA fixture. No dashboard device is needed."""

import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414

pytestmark = pytest.mark.skipif(
    not os.environ.get("CHROME"), reason="Set CHROME=chrome for a local Playwright run"
)


@pytest.fixture
async def ui(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(
            extra_http_headers={"X-Remote-User-Id": ADMIN["X-Remote-User-Id"]},
            viewport={"width": 1280, "height": 800},
        )
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(15000)
        # Do not use the system clipboard during the copy test.
        await page.add_init_script("""
            Object.defineProperty(navigator, 'clipboard', {
                value: {writeText: async text => {window.copied = text;}}
            });
        """)
        await page.goto(str(admin.make_url("/")))
        yield page
        await browser.close()
        assert not errors


async def check_layout(page, width, name):
    await page.set_viewport_size({"width": width, "height": 840})
    await page.evaluate("window.scrollTo(0, 0)")
    if directory := os.getenv("DOC_UI_SHOTS"):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        await page.locator("#toast").wait_for(state="hidden")
        await page.screenshot(path=path / f"{name}.png", full_page=True)
    assert await page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


async def test_edit_notes_independently_of_the_dashboard(ui, site):
    _, _, admin, _ = site
    board = await (await admin.get("/api/fire", headers=ADMIN)).json()
    requests = []
    ui.on(
        "request",
        lambda r: (
            requests.append(r.url) if "/api/fire/documentation" in r.url else None
        ),
    )

    def button(name):
        return ui.get_by_role("button", name=name, exact=True)

    assert await ui.locator("#nav").get_by_text("Dokumentation").count() == 0
    await button("Bearbeiten").click()
    await button("Einstellungen").click()
    draft = "Änderung nur im Entwurf"
    await ui.get_by_label("Beschreibung").fill(draft)
    assert not requests
    await button("Dokumentation").click()
    await button("Neuer Eintrag").click()
    assert len(requests) == 1
    await ui.locator("#doc-title").fill("Licht nach einer Umbenennung prüfen")
    await expect(ui.locator("#doc-id")).to_have_value(
        "licht-nach-einer-umbenennung-prufen"
    )
    await ui.locator("#doc-id").fill("licht-umbenennung")
    await ui.locator("#doc-status").select_option("verified")
    await ui.locator("#doc-tags").fill("Zigbee, light.wohnzimmer")
    body = (
        "Symptom\nDie Lichtkachel bleibt nach dem Umbenennen grau.\n\n"
        "Lösung\nIn Entitäten & Aktionen die neue Entitäts-ID hinterlegen. "
        "Den Alias der Kachel beibehalten.\n\n"
        "Prüfung\nDashboard öffnen und den Schaltzustand mit Home Assistant vergleichen."
    )
    await ui.locator("#doc-body").fill(body)
    rejected = []

    async def cancel(dialog):
        rejected.append(dialog.type)
        await dialog.dismiss()

    ui.once("dialog", cancel)
    await button("Einstellungen").click()
    await expect(ui.locator("#doc-body")).to_have_value(body)
    assert rejected == ["confirm"]
    await button("Eintrag speichern").click()
    reader = ui.locator("#doc-reader")
    await expect(reader).to_contain_text("Schaltzustand")
    await button("Kopieren").click()
    await ui.wait_for_function("() => !!window.copied")
    assert body in await ui.evaluate("window.copied")
    await button("Einstellungen").click()
    await expect(ui.get_by_label("Beschreibung")).to_have_value(draft)
    await button("Dokumentation").click()
    await expect(reader).to_contain_text("Schaltzustand")
    await check_layout(ui, 1280, "desktop")
    await check_layout(ui, 390, "mobile")

    await button("Bearbeiten").click()
    await expect(ui.locator("#doc-title")).to_have_value(
        "Licht nach einer Umbenennung prüfen"
    )
    sample = '<img id="unsafe" src="x" onerror="alert(1)">'
    await ui.locator("#doc-body").fill(sample + "\n" + "x" * 300)
    await check_layout(ui, 390, "mobile-edit")
    await button("Eintrag speichern").click()
    await expect(reader).to_contain_text(sample)
    await expect(ui.locator("#unsafe")).to_have_count(0)
    await check_layout(ui, 390, "mobile-long")
    ui.once("dialog", cancel)
    await button("Löschen").click()
    assert rejected == ["confirm", "confirm"]
    await expect(reader).to_contain_text(sample)
    ui.once("dialog", lambda dialog: dialog.accept())
    await button("Löschen").click()
    await expect(ui.locator("#doc-list")).to_contain_text("Noch keine Einträge")
    assert await (await admin.get("/api/fire", headers=ADMIN)).json() == board


async def write_note(admin, key, title, tag, body="Gerätezuordnung prüfen."):
    """Simulate a Codex write outside of the open browser tab."""
    path = "/api/fire/documentation"
    docs = await (await admin.get(path, headers=ADMIN)).json()
    revision = next((e["revision"] for e in docs["entries"] if e["id"] == key), 0)
    entry = {
        "id": key,
        "title": title,
        "tags": [tag],
        "status": "open",
        "body": body,
        "revision": revision,
    }
    response = await admin.post(
        path,
        headers=ADMIN,
        json={"op": "save", "generation": docs["generation"], "entry": entry},
    )
    assert response.status == 200


async def test_dashboard_scoped_search_for_external_writes(ui, site):
    _, _, admin, _ = site

    def button(name):
        return ui.get_by_role("button", name=name, exact=True)

    for key, title, tag in [
        ("lampe", "Licht reagiert nicht", "light"),
        ("fenster", "Fensterkontakt prüfen", "binary_sensor.fenster"),
    ]:
        await write_note(admin, key, title, tag)
    await button("Bearbeiten").click()
    await button("Dokumentation").click()
    results = ui.locator("#doc-list")
    await expect(results).to_contain_text("Licht reagiert nicht")
    await expect(results).to_contain_text("Fensterkontakt prüfen")
    search = ui.locator("#doc-search")
    # Find the alias-tagged entry via its action in the saved manifest.
    await search.fill("LIGHT_TOGGLE")
    await search.press("Enter")
    await expect(results).not_to_contain_text("Fensterkontakt prüfen")
    await expect(results).to_contain_text("Licht reagiert nicht")
    await results.get_by_role("button", name="Licht reagiert nicht").click()
    await expect(ui.locator("#doc-reader")).to_contain_text("Gerätezuordnung prüfen.")
    await ui.locator(".doc-references summary").click()
    await expect(ui.locator(".doc-references")).to_contain_text("light.eg_wz_licht")
    await button("‹ Übersicht").click()
    await button("+ Neues Dashboard").click()
    await ui.get_by_label("Name", exact=True).fill("Küche")
    await ui.get_by_label("ID ·").fill("kueche")
    await button("Dokumentation").click()
    await expect(button("Neuer Eintrag")).to_have_count(0)
    await button("Dashboard speichern").click()
    await expect(button("Neuer Eintrag")).to_be_visible()
    await expect(ui.locator("#doc-list")).to_contain_text("Noch keine Einträge")
    await expect(ui.locator("#documentation")).not_to_contain_text(
        "Licht reagiert nicht"
    )
    await expect(ui.locator("#documentation")).not_to_contain_text(
        "Fensterkontakt prüfen"
    )


async def test_concurrent_update_retains_unsaved_text(ui, site):
    _, _, admin, _ = site
    await write_note(admin, "licht", "Lampe offline", "light")
    await ui.get_by_role("button", name="Bearbeiten", exact=True).click()
    await ui.get_by_role("button", name="Dokumentation").click()
    await ui.locator("#doc-reader").get_by_role("button", name="Bearbeiten").click()
    body = ui.locator("#doc-body")
    await body.fill("Lokaler Entwurf")
    await write_note(admin, "licht", "Lampe offline", "light", "Externe Änderung")
    async with ui.expect_response("**/api/fire/documentation") as response:
        await ui.get_by_role("button", name="Eintrag speichern").click()
    assert (await response.value).status == 409
    await expect(ui.locator("#toast.error")).to_be_visible()
    await expect(body).to_have_value("Lokaler Entwurf")
    docs = await (await admin.get("/api/fire/documentation", headers=ADMIN)).json()
    assert docs["entries"][0]["body"] == "Externe Änderung"
