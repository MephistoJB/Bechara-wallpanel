"""Alarm grants in the real Ingress editor and at the transport boundary."""

import pytest
from playwright.async_api import expect
from test_app import ADMIN
from test_documentation_ui import site as site  # noqa: PLC0414
from test_documentation_ui import ui as ui  # noqa: PLC0414

from wallpanel.server import stream_manifest


def test_http_never_gets_alarm_grants():
    panel = {
        "entity": "alarm_control_panel.demo",
        "alias": "a",
        "read": True,
        "control": True,
    }
    other = {"entity": "light.demo", "alias": "l", "read": True, "control": True}
    manifest = {"entities": [dict(panel, alarm=["disarmed"]), other]}
    assert stream_manifest(manifest, "http://local")["entities"] == [panel, other]
    assert stream_manifest(manifest, "https://panel.example") is manifest
    assert manifest["entities"][0]["alarm"] == ["disarmed"]


@pytest.mark.asyncio
async def test_alarm_editor_permissions(ui, site):
    _, _, admin, _ = site

    def button(name):
        return ui.get_by_role("button", name=name, exact=True)

    async def current():
        doc = await (await admin.get("/api/fire", headers=ADMIN)).json()
        return doc["manifest"]["entities"][0]

    await button("Bearbeiten").click()
    await button("Entitäten & Aktionen").click()
    await ui.get_by_placeholder("ID, Name, Gerät, Bereich oder Domain").fill(
        "alarm_control_panel.demo"
    )
    await button("ID manuell hinzufügen").click()
    await ui.get_by_label("Steuern", exact=True).first.check()
    await expect(ui.get_by_label("Lesen", exact=True).first).to_be_disabled()
    for name in ("Zuhause", "Entschärfen mit Code"):
        await ui.get_by_label(name, exact=True).check()
    async with ui.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api")
    ):
        await button("Speichern").click()
    await expect(ui.get_by_label("Entschärfen mit Code")).to_be_checked()
    await expect(ui.locator("#toast")).to_have_text("Gespeichert")
    row = await current()
    assert row["alarm"] == ["armed_home", "disarmed"] and row["control"]
    assert row["read"] and not row["attributes"] and not row["actions"]
    ui.on("dialog", lambda dialog: dialog.accept())
    await ui.get_by_label("Steuern", exact=True).first.uncheck()
    async with ui.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api")
    ):
        await button("Speichern").click()
    await expect(ui.get_by_label("Steuern", exact=True).first).not_to_be_checked()
    row = await current()
    assert not row["control"] and "alarm" not in row
