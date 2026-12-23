"""Per-dashboard long-press options in the manifest and Ingress editor."""

import os

import pytest
from playwright.async_api import expect
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414
from test_documentation_ui import ui as ui  # noqa: PLC0414

from wallpanel.storage import validate


def validate_settings(press):
    validate(
        {
            "id": "test",
            "name": "Test",
            "access": "admins",
            "users": {},
            "longpress": press,
        },
        {"index.html": ""},
    )


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"enabled": True},
        {"enabled": False, "duration": 1500, "history": False},
        {"duration": 5000, "history": True},
    ],
)
def test_settings_valid(settings):
    validate_settings(settings)


@pytest.mark.parametrize(
    "settings",
    [
        None,
        [],
        True,
        {"enabled": 1},
        {"history": "false"},
        {"other": 1},
        {"duration": 1499},
        {"duration": 5001},
        {"duration": "2000"},
        {"duration": 1700.5},
        {"duration": None},
        {"duration": False},
    ],
)
def test_invalid_settings_rejected(settings):
    with pytest.raises(ValueError, match="Langdruck|Auslösedauer"):
        validate_settings(settings)


@pytest.mark.skipif(not os.getenv("CHROME"), reason="Set CHROME=chrome for Playwright")
async def test_longpress_settings_roundtrip(ui, site):
    _, _, admin, _ = site

    async def manifest():
        return (await (await admin.get("/api/fire", headers=ADMIN)).json())["manifest"]

    original = await manifest()
    assert "longpress" not in original

    def button(name):
        return ui.get_by_role("button", name=name, exact=True)

    await button("Bearbeiten").click()
    await button("Einstellungen").click()
    enabled = ui.get_by_label("Langdruck-Meldungen aktivieren")
    duration = ui.get_by_label("Auslösedauer")
    history = ui.get_by_label("Letzte fünf Aktionen")
    await expect(enabled).not_to_be_checked()
    await expect(duration).to_be_disabled()
    await expect(duration).to_have_value("2000")
    await expect(history).to_be_checked()
    await expect(history).to_be_disabled()
    await enabled.check()
    await duration.fill("5500")
    await button("Speichern").click()
    await expect(ui.locator("#toast.error")).to_contain_text("Auslösedauer")
    assert await manifest() == original
    await duration.fill("2800")
    await history.uncheck()
    await button("Speichern").click()
    await expect(ui.locator("#toast")).to_have_text("Gespeichert")
    settings = {"enabled": True, "duration": 2800, "history": False}
    assert await manifest() == {**original, "longpress": settings}
    await expect(enabled).to_be_checked()
    await expect(duration).to_have_value("2800")
    await expect(history).not_to_be_checked()
    await enabled.uncheck()
    await button("Veröffentlichen").click()
    await expect(ui.locator("#toast")).to_have_text("Veröffentlicht")
    settings["enabled"] = False
    assert await manifest() == {**original, "longpress": settings}
