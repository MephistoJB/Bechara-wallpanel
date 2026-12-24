"""Home Connect starts are tested only as generated HA service data."""

import pytest

from wallpanel import stream

HEAT = "cooking_oven_program_heating_mode_hot_air"
PIZZA = "cooking_oven_program_heating_mode_pizza_setting"
TEMP = "cooking_oven_option_setpoint_temperature"
DURATION = "b_s_h_common_option_duration"
DEVICE = "1" * 32
ENTITY = "select.example_oven"
ACTION = {
    "id": "ovenStart",
    "service": "set_program_and_options",
    "device_id": DEVICE,
    "params": {
        "program": [HEAT, PIZZA],
        TEMP: [50, 230, 5],
        DURATION: [300, 5400, 300],
    },
}
ROW = {
    "alias": "ovenProgram",
    "entity": ENTITY,
    "read": True,
    "control": True,
    "actions": [ACTION],
}
PARAMS = {"program": HEAT, TEMP: 180, DURATION: 1800}
CURRENT = {"s": "unknown", "a": {"options": [HEAT, "other"]}}


def issue(params, current=CURRENT):
    return stream.command(
        {"t": "action", "id": "ovenStart", "p": params},
        {"ovenStart": (ENTITY, ACTION)},
        {ENTITY: current},
    )


@pytest.mark.parametrize("temp,duration", [(50, 300), (180, 1800), (230, 5400)])
def test_oven_start(temp, duration):
    stream.validate({"entities": [ROW]})
    params = PARAMS | {TEMP: temp, DURATION: duration}
    assert issue(params) == {
        "type": "call_service",
        "domain": "home_connect",
        "service": "set_program_and_options",
        "service_data": {"device_id": DEVICE, "affects_to": "active_program", **params},
    }


@pytest.mark.parametrize(
    "change",
    [
        {"entity": "switch.oven"},
        {"read": False},
        {"control": False},
        {"actions": [ACTION | {"device_id": "not-an-id"}]},
        {"actions": [ACTION | {"affects_to": "selected_program"}]},
        {"actions": [ACTION | {"device_id": "1" * 33}]},
    ],
)
def test_oven_bad_manifest_row(change):
    with pytest.raises(ValueError):
        stream.validate({"entities": [ROW | change]})


@pytest.mark.parametrize(
    "bounds",
    [
        {"program": ["dishcare_dishwasher_program_eco_50"]},
        {"program": [HEAT, HEAT]},
        {"program": []},
        {"device_id": [DEVICE]},
        {TEMP: [25, 250, 5]},
        {TEMP: [30, 280, 5]},
        {TEMP: [30, 250, 1]},
        {TEMP: [30, 250, 0]},
        {DURATION: [0, 5400, 300]},
        {DURATION: [300, 11100, 300]},
        {DURATION: [300, 1000, 300]},
        {DURATION: [300, 5400, 60]},
    ],
)
def test_oven_bad_manifest_params(bounds):
    action = ACTION | {"params": ACTION["params"] | bounds}
    with pytest.raises(ValueError):
        stream.validate({"entities": [ROW | {"actions": [action]}]})


@pytest.mark.parametrize(
    "invalid",
    [
        {"program": "other"},
        {"program": PIZZA},
        {TEMP: 40},
        {TEMP: 235},
        {TEMP: 181},
        {TEMP: "180"},
        {TEMP: True},
        {DURATION: 5700},
        {DURATION: 301},
        {DURATION: 300.0},
        {"affects_to": "selected_program"},
        {"device_id": "2" * 32},
        {"target": {}},
    ],
)
def test_oven_rejects_bad_command(invalid):
    with pytest.raises(ValueError):
        issue(PARAMS | invalid)


@pytest.mark.parametrize("field", PARAMS)
def test_oven_requires_complete_command(field):
    with pytest.raises(ValueError):
        issue({k: v for k, v in PARAMS.items() if k != field})


@pytest.mark.parametrize("live", [{}, CURRENT | {"s": "unavailable"}, {"s": "unknown"}])
def test_oven_requires_live_options(live):
    with pytest.raises(ValueError):
        issue(PARAMS, live)


def test_full_oven_range():
    limits = {"program": [PIZZA], TEMP: [30, 275, 5], DURATION: [300, 10800, 300]}
    action = ACTION | {"params": limits}
    stream.validate({"entities": [ROW | {"actions": [action]}]})
    params = {"program": PIZZA, TEMP: 275, DURATION: 10800}
    command = stream.command(
        {"t": "action", "id": "ovenStart", "p": params},
        {"ovenStart": (ENTITY, action)},
        {ENTITY: {"s": "unknown", "a": {"options": [PIZZA]}}},
    )
    assert command["service_data"] == {
        "device_id": DEVICE,
        "affects_to": "active_program",
        **params,
    }
