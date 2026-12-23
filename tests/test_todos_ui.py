"""Ingress to-do workflow in Chrome, with a loopback server and mock HA."""

import os
from pathlib import Path

import pytest
from playwright.async_api import expect
from test_app import ADMIN, BASE, ORIGIN
from test_app import site as site  # noqa: PLC0414
from test_documentation_ui import ui as ui  # noqa: PLC0414

pytestmark = pytest.mark.skipif(
    not os.environ.get("CHROME"), reason="Set CHROME=chrome for a local Playwright run"
)
PATH = "/api/fire/todos"


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


async def layout(page, width, name):
    await page.set_viewport_size({"width": width, "height": 840})
    await page.evaluate("window.scrollTo(0, 0)")
    assert await page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
    if directory := os.getenv("TODO_UI_SHOTS"):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        await page.locator("#toast").wait_for(state="hidden")
        await page.screenshot(path=path / f"{name}.png", full_page=True)


async def save_from_codex(admin, title, **fields):
    """Simulate a separate maintenance session with its own read and write."""
    current = await (await admin.get(PATH, headers=ADMIN)).json()
    entry = {
        "id": 0,
        "revision": 0,
        "title": title,
        "area": "",
        "details": "",
        "status": "open",
        "priority": "normal",
        "resolution": "",
        **fields,
    }
    result = await admin.post(
        PATH,
        headers=ADMIN,
        json={"generation": current["generation"], "op": "save", "entry": entry},
    )
    assert result.status == 200
    return await result.json()


async def test_report_links_and_independent_task_lifecycle(ui, site):
    _, _, admin, _ = site
    board = await (await admin.get("/api/fire", headers=ADMIN)).json()
    await button(ui, "Bearbeiten").click()
    await button(ui, "Einstellungen").click()
    draft = "Ungespeicherte Änderung am Dashboard"
    await ui.get_by_label("Beschreibung").fill(draft)
    await button(ui, "To-dos").click()
    await ui.locator("#report-copy").click()
    assert await ui.evaluate("window.copied") == ORIGIN + BASE + "report"
    await ui.locator("#report-panel").click()
    assert await ui.evaluate("window.copied") == ORIGIN + BASE + "?report=1"

    await button(ui, "Neues To-do").click()
    title = "Wecker fehlt nach dem Aufwachen"
    await ui.locator("#todo-title").fill(title)
    await ui.locator("#todo-area").fill("Startseite")
    await ui.locator("#todo-priority").select_option("high")
    sample = '<img id="unsafe" src="x" onerror="alert(1)">'
    await ui.locator("#todo-details").fill(sample + "\n" + "x" * 300)
    ui.once("dialog", lambda d: d.dismiss())
    await button(ui, "Einstellungen").click()
    await expect(ui.locator("#todo-title")).to_have_value(title)
    await button(ui, "To-do speichern").click()
    reader = ui.locator("#todo-reader")
    await expect(reader).to_contain_text(sample)
    await expect(ui.locator("#unsafe")).to_have_count(0)
    await layout(ui, 390, "mobile-long")
    await button(reader, "Abschließen").click()
    await expect(ui.locator("#todo-priority")).to_have_value("high")
    await expect(ui.locator("#todo-status")).to_have_value("done")
    await button(ui, "To-do speichern").click()
    await expect(ui.locator("#todo-resolution")).to_be_focused()
    await expect(ui.locator("#toast.error")).to_be_visible()
    resolution = "Zuordnung geprüft und Kachel nach dem Aufwachen getestet."
    await ui.locator("#todo-resolution").fill(resolution)
    await button(ui, "To-do speichern").click()
    await expect(reader).to_contain_text(resolution)
    await expect(ui.locator("#todo-filter")).to_have_value("done")
    await button(ui, "Einstellungen").click()
    await expect(ui.get_by_label("Beschreibung")).to_have_value(draft)
    await button(ui, "To-dos").click()
    await expect(ui.locator("#todo-filter")).to_have_value("unfinished")
    await expect(ui.locator("#todo-list button")).to_have_count(0)
    await ui.locator("#todo-filter").select_option("done")
    await expect(reader).to_contain_text(resolution)
    await button(reader, "Wieder öffnen").click()
    await expect(ui.locator("#todo-status")).to_have_value("open")
    await expect(ui.locator("#todo-resolution")).to_have_value(resolution)
    await button(ui, "To-do speichern").click()
    await expect(ui.locator("#todo-filter")).to_have_value("unfinished")
    ui.once("dialog", lambda d: d.dismiss())
    await button(reader, "Löschen").click()
    await expect(reader).to_contain_text(title)
    ui.once("dialog", lambda d: d.accept())
    await button(reader, "Löschen").click()
    await expect(ui.locator("#todo-list button")).to_have_count(0)
    assert not (await (await admin.get(PATH, headers=ADMIN)).json())["entries"]
    assert await (await admin.get("/api/fire", headers=ADMIN)).json() == board


async def test_search_filters_and_board_isolation(ui, site):
    _, _, admin, _ = site
    await save_from_codex(
        admin, "Licht reagiert verzögert", area="Wohnzimmer", status="working"
    )
    await save_from_codex(
        admin, "Fensterkontakt fehlt", status="done", resolution="Zuordnung geprüft"
    )
    title = "Wettervorhersage bleibt leer"
    details = "Seit dem Update fehlen die drei Folgetage. Die aktuelle Temperatur ist sichtbar."
    await save_from_codex(admin, title, area="Wetter", details=details, priority="high")
    await ui.reload()
    await button(ui, "2 offene To-dos").click()
    items = ui.locator("#todo-list button")
    await expect(items).to_have_count(2)
    await items.filter(has_text=title).click()
    await expect(ui.locator("#todo-reader")).to_contain_text(details)
    await expect(ui.locator("#todo-reader")).not_to_contain_text("null")
    await layout(ui, 1280, "desktop")
    await layout(ui, 390, "mobile")
    await button(ui, "Für Codex kopieren").click()
    copied = await ui.evaluate("window.copied")
    assert title in copied and details in copied and "fire" in copied
    search = ui.locator("#todo-search")
    await search.fill("FOLGETAGE")
    await expect(items).to_have_count(1)
    await expect(items).to_contain_text(title)
    await search.fill("")
    await ui.locator("#todo-filter").select_option("working")
    await expect(items).to_have_count(1)
    await expect(items).to_contain_text("Licht reagiert verzögert")
    await ui.locator("#todo-filter").select_option("all")
    await expect(items).to_have_count(3)
    await button(ui, "‹ Übersicht").click()
    await button(ui, "+ Neues Dashboard").click()
    await ui.get_by_label("Name", exact=True).fill("Küche")
    await ui.get_by_label("ID ·").fill("kueche")
    await button(ui, "To-dos").click()
    await expect(button(ui, "Neues To-do")).to_have_count(0)
    await button(ui, "Dashboard speichern").click()
    await expect(button(ui, "Neues To-do")).to_be_visible()
    await expect(ui.locator("#report-copy:enabled")).to_have_count(0)
    await expect(ui.locator("#report-panel:enabled")).to_have_count(0)
    await ui.locator("#todo-filter").select_option("all")
    await expect(items).to_have_count(0)
    await expect(ui.locator("#todos")).not_to_contain_text(title)


async def test_concurrent_todo_update_retains_local_input(ui, site):
    _, _, admin, _ = site
    task = await save_from_codex(admin, "Lampe offline")
    await button(ui, "Bearbeiten").click()
    await button(ui, "To-dos").click()
    await button(ui.locator("#todo-reader"), "Bearbeiten").click()
    field = ui.locator("#todo-details")
    await field.fill("Eigene Beobachtung")
    await save_from_codex(
        admin,
        "Lampe offline",
        id=task["id"],
        revision=task["revision"],
        details="Ergänzung von Codex",
    )
    async with ui.expect_response("**/api/fire/todos") as response:
        await button(ui, "To-do speichern").click()
    assert (await response.value).status == 409
    await expect(ui.locator("#toast.error")).to_be_visible()
    await expect(field).to_have_value("Eigene Beobachtung")
    data = await (await admin.get(PATH, headers=ADMIN)).json()
    assert data["entries"][0]["details"] == "Ergänzung von Codex"
