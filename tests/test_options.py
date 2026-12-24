"""Parameterized number/select actions use the signed-in user's live allowed range."""

import os
from zoneinfo import ZoneInfo

import pytest
from playwright.async_api import async_playwright, expect
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414

from wallpanel import stream


def option(entity, service, name, bounds):
    return {
        "entity": entity,
        "read": True,
        "control": True,
        "alias": name,
        "actions": [{"service": service, "params": {name: bounds}, "id": name}],
    }


def numeric(bounds):
    return option("number.offset", "set_value", "value", bounds)


def mode(options):
    return option("select.profile", "select_option", "option", options)


SETTINGS = numeric([-1.2, 3.6, 0.2])
MODE = mode(["first", "off", "A B"])
NUMBER = {"s": "0.2", "a": {"min": -0.5, "max": 3.0, "step": 0.1}}
SELECT = {"s": "first", "a": {"options": ["first", "off", "other"]}}


@pytest.mark.parametrize(
    "bad",
    [
        numeric([]),
        numeric([0, 5]),
        numeric([0, 5, "1"]),
        numeric([False, 3, 1]),
        numeric([2, 4, 0]),
        numeric([-3, -6, 1]),
        numeric([0, 10, 3]),
        numeric([1, 4, -1]),
        mode([]),
        mode([""]),
        mode(["a", "a"]),
        mode([None]),
        mode([["off"]]),
        mode(["a\n"]),
        mode(["x" * 129]),
        mode(["s" + str(i) for i in range(65)]),
        dict(MODE, control=False),
        dict(SETTINGS, read=False),
        dict(MODE, entity="number.x"),
        dict(MODE, entity="input_select.profile"),
        dict(SETTINGS, entity="input_number.offset"),
        dict(SETTINGS, transform="changed"),
        dict(
            SETTINGS,
            alias="name",
            actions=[],
            transform="changed",
            control=False,
            attributes=["min"],
        ),
    ],
)
def test_bad_options(bad):
    with pytest.raises(ValueError):
        stream.validate({"entities": [bad]})


def send(row, value, state, extra=None):
    k = row["alias"]
    key = row["entity"]
    stream.validate({"entities": [row]})
    params = {k: value}
    params.update(extra or {})
    return stream.command(
        {"t": "action", "id": k, "p": params},
        {k: (key, row["actions"][0])},
        {key: state},
    )


def test_values_and_live_limits():
    for value in [-0.4, -0.2, 0, 0.2, 1.2, 3]:
        assert send(SETTINGS, value, NUMBER) == {
            "type": "call_service",
            "domain": "number",
            "service": "set_value",
            "target": {"entity_id": "number.offset"},
            "service_data": {"value": value},
        }
    for value in [
        -2,
        -1,
        0.1,
        0.4 + 1e-14,
        3.2,
        None,
        False,
        "3",
        float("inf"),
        float("nan"),
    ]:
        with pytest.raises(ValueError):
            send(SETTINGS, value, NUMBER)
    with pytest.raises(ValueError):
        send(SETTINGS, 0.2, {"s": "2", "a": {"min": 0, "max": 3, "step": 0.3}})
    for state in [
        {},
        {"s": "3"},
        dict(NUMBER, s="unknown"),
        dict(NUMBER, s="unavailable"),
    ]:
        with pytest.raises(ValueError):
            send(SETTINGS, 0.2, state)


def test_select_only_declared_live_choices():
    assert send(MODE, "off", SELECT) == {
        "type": "call_service",
        "domain": "select",
        "service": "select_option",
        "target": {"entity_id": "select.profile"},
        "service_data": {"option": "off"},
    }
    for value in [
        "other",
        "A B",
        0,
        "OFF",
        None,
        ["first"],
        {"entity_id": "select.secret"},
    ]:
        with pytest.raises(ValueError):
            send(MODE, value, SELECT)
    for extra in [{"value": 0}, {"entity_id": "select.other"}, {"target": None}]:
        with pytest.raises(ValueError):
            send(MODE, "off", SELECT, extra)
    with pytest.raises(ValueError):
        send(MODE, "off", dict(SELECT, s="unavailable"))


def test_changed_time_includes_only_state_changes():
    states = {}
    entity = "binary_sensor.gate"
    row = {"alias": "stamp", "entity": entity, "transform": "changed", "read": True}
    stream.validate({"entities": [row]})

    def read(event):
        stream.patch(states, event, {entity})
        return stream.project(row, states.get(entity, {}), ZoneInfo("UTC"))

    assert read({"a": {entity: {"s": "off", "lc": 1234.125, "lu": 4567}}}) == 1234125
    assert (
        read({"c": {entity: {"+": {"a": {"friendly_name": "Other"}, "lu": 1334}}}})
        == 1234125
    )
    assert read({"c": {entity: {"+": {"s": "on", "lc": 1345}}}}) == 1345000
    assert read({"c": {entity: {"+": {"s": "unavailable", "lc": 1900}}}}) is None
    assert read({"c": {entity: {"+": {"s": "off"}}}}) is None
    assert read({"r": [entity]}) is None


@pytest.mark.skipif(not os.environ.get("CHROME"), reason="A local Chrome is required")
async def test_edit_device_options(site):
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
        for key in ("number.offset", "select.profile", "button.test"):
            await page.get_by_placeholder("ID, Name, Gerät, Bereich oder Domain").fill(
                key
            )
            await page.get_by_role("button", name="ID manuell hinzufügen").click()
            await page.get_by_label("Steuern", exact=True).first.check()
            await page.get_by_role("button", name="+ Aktion", exact=True).first.click()
        availability = page.get_by_label("Aufbereitung").first
        await availability.select_option("available")
        for label, v in (("Min.", "-1.2"), ("Max.", "3.6"), ("Schrittweite", "0.2")):
            await page.get_by_label(label, exact=True).first.fill(v)
        options = page.get_by_label("Erlaubte HA-Optionen", exact=False)
        await options.fill("off\nA B")
        await page.get_by_role("button", name="Speichern", exact=True).click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        await page.reload()
        await edit()
        await expect(page.get_by_role("code").filter(has_text="press")).to_be_visible()
        await expect(availability).to_have_value("available")
        await expect(options).to_have_value("off\nA B")
        await expect(page.get_by_label("Schrittweite", exact=True)).to_have_value("0.2")
        await browser.close()


def test_initial_select_without_current_choice():
    value = "a" * 53
    row = mode([value])
    state = {"s": "unknown", "a": {"options": [value, "other"]}}
    assert send(row, value, state)["service_data"] == {"option": value}
    for invalid in [
        dict(state, s=None),
        {"s": "unknown"},
        SELECT,
        dict(state, s="unavailable"),
    ]:
        with pytest.raises(ValueError):
            send(row, value, invalid)
    with pytest.raises(ValueError):
        send(row, "other", state)
    with pytest.raises(ValueError):
        send(SETTINGS, 0.2, dict(NUMBER, s="unknown"))


def test_button_press_requires_live_entity_and_no_parameters():
    entity = "button.test"
    action = {"id": "testPress", "service": "press"}
    row = {
        "alias": "testButton",
        "entity": entity,
        "read": True,
        "control": True,
        "actions": [action],
    }
    stream.validate({"entities": [row]})
    for invalid in [
        dict(row, read=False),
        dict(row, control=False),
        dict(row, entity="input_button.test"),
        dict(row, actions=[dict(action, service="toggle")]),
        dict(row, actions=[dict(action, params={"value": [0, 1, 1]})]),
    ]:
        with pytest.raises(ValueError):
            stream.validate({"entities": [invalid]})
    actions = {"testPress": (entity, action)}
    msg = {"t": "action", "id": "testPress"}
    for state in ("unknown", "2026-01-01T12:00:00+00:00"):
        assert stream.command(msg, actions, {entity: {"s": state}}) == {
            "type": "call_service",
            "domain": "button",
            "service": "press",
            "target": {"entity_id": entity},
            "service_data": {},
        }
    for states in ({}, {entity: {"s": "unavailable"}}):
        with pytest.raises(ValueError):
            stream.command(msg, actions, states)
    with pytest.raises(ValueError):
        stream.command(
            dict(msg, p={"entity_id": "button.other"}),
            actions,
            {entity: {"s": "unknown"}},
        )


def test_availability_is_only_a_readable_boolean():
    row = {
        "alias": "ready",
        "entity": "sensor.room",
        "read": True,
        "transform": "available",
    }
    stream.validate({"entities": [row]})
    for changes in ({"read": False}, {"attributes": ["temperature"]}):
        with pytest.raises(ValueError):
            stream.validate({"entities": [row | changes]})
    # Aggregates operate on raw states. Never expose the source value through them.
    with pytest.raises(ValueError):
        stream.validate(
            {
                "entities": [row],
                "aggregates": [{"alias": "leak", "sources": ["ready"], "op": "sum"}],
            }
        )
