"""Simulated alarm actions only. No HA accounts or real credentials."""

import asyncio
import secrets
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from wallpanel import alarm, stream

ENTITY = "alarm_control_panel.demo"
DOOR = "binary_sensor.entry"
ROW = {
    "alias": "panel",
    "entity": ENTITY,
    "read": True,
    "control": True,
    "alarm": ["armed_home", "armed_night", "disarmed"],
}
MANIFEST = {"entities": [ROW, {"alias": "entry", "entity": DOOR, "read": True}]}
ATTRS = {
    "supported_features": 15,
    "friendly_name": "Test",
    "code_arm_required": True,
    "code_format": "number",
}
PREPARE = {"t": "alarm_prepare", "id": "panel", "mode": "armed_night", "seq": 10}


def states(status="disarmed", **attrs):
    return {
        ENTITY: {"s": status, "a": dict(ATTRS, **attrs)},
        DOOR: {"s": "on", "a": {"friendly_name": "Eingang", "device_class": "door"}},
    }


def confirm(prompt):
    return dict(
        PREPARE, t="alarm_confirm", mode=prompt["mode"], challenge=prompt["challenge"]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"control": False},
        {"read": False},
        {"entity": "light.room"},
        {"alarm": []},
        {"alarm": ["armed_night"] * 2},
        {"alarm": ["armed_custom_bypass"]},
        {"alarm": ["alarm_trigger"]},
        {"alarm": "disarmed"},
        {"actions": [{"id": "quiet", "service": "alarm_disarm"}]},
        {"code": None},
        {"attributes": ["code"]},
        {"transform": "temperature"},
    ],
)
def test_closed_alarm_manifest(changes):
    with pytest.raises(ValueError):
        stream.validate({"entities": [dict(ROW, **changes)]})


def test_intersect_features_grants_and_available_services():
    stream.validate(MANIFEST)

    available = alarm.SERVICES.values()

    def modes(state, row=ROW, services=available):
        return alarm.permissions(row, state, services)["modes"]

    assert modes(states()) == ["armed_home", "armed_night"]
    assert modes(states(), services=["alarm_arm_home"]) == ["armed_home"]
    assert modes(
        states(supported_features=32), dict(ROW, alarm=["armed_vacation"])
    ) == ["armed_vacation"]
    for state in (
        states(code_format=None),
        states(code_format="other"),
        states(code_arm_required=None),
        states(supported_features=-1),
        states("armed_away", code_format=None),
        states("arming"),
        states("disarming"),
        states("unknown"),
        states("unavailable"),
        {},
    ):
        assert modes(state) == []
    for state in alarm.ACTIVE:
        assert modes(states(state, code_arm_required=False)) == ["disarmed"]
    assert modes(states("triggered"), dict(ROW, alarm=["armed_night"])) == []


def test_only_confirmed_blockers_and_no_unlisted_names():
    data = states()
    assert alarm.blockers(None, data) == []
    reports = {DOOR: "on", "binary_sensor.not_granted": "on"}
    assert alarm.blockers(reports, data) == ["Eingang", "Kontakt 2"]
    data[DOOR]["s"] = "off"
    assert alarm.blockers(reports, data) == ["Kontakt 1"]
    data[DOOR]["s"] = "unavailable"
    assert alarm.blockers(reports, data) == ["Eingang", "Kontakt 2"]


def test_rate_limit_shared_across_connections(monkeypatch):
    monkeypatch.setattr(alarm, "_attempts", {})
    user = secrets.token_hex()
    assert alarm.reserve(user, 10)
    assert not alarm.reserve(user, 10.2)
    assert alarm.reserve(user, 13)
    assert alarm.reserve(user, 16)
    assert not alarm.reserve(user, 69)
    assert alarm.reserve(secrets.token_hex(), 69)
    assert alarm.reserve(user, 70)


@pytest.fixture
async def gate():
    s = SimpleNamespace(
        session={"user": secrets.token_hex()},
        send=AsyncMock(),
        valid=lambda: True,
        ws=AsyncMock(),
        ha=AsyncMock(),
        serial=1,
        stats={"online": True},
        states=states(),
    )
    a = alarm.Alarm(s, [ROW])
    await a.start()
    await a.reply(
        {
            "id": s.serial,
            "success": True,
            "result": {alarm.DOMAIN: dict.fromkeys(alarm.SERVICES.values())},
        }
    )
    s.ha.reset_mock()
    await a.dispatch(PREPARE.copy())
    return a


@pytest.mark.parametrize(
    "invalid",
    [
        "wrong_mode",
        "extra",
        "missing",
        "invalid_format",
        "new_state",
        "expired",
        "cancelled",
        "offline",
        "revoked",
        "reset",
    ],
)
async def test_stale_or_invalid_confirmation_is_single_use(gate, invalid):
    s = gate.stream
    valid = dict(confirm(s.send.call_args.kwargs), code=str(secrets.randbits(24)))
    invalid_request = valid.copy()
    if invalid == "wrong_mode":
        invalid_request["mode"] = "armed_home"
    elif invalid == "extra":
        invalid_request["force"] = True
    elif invalid == "missing":
        del invalid_request["code"]
    elif invalid == "invalid_format":
        invalid_request["code"] = secrets.token_urlsafe(4) + "!"
    elif invalid == "new_state":
        s.states = states("pending")
        await gate.changed()
        s.states = states()
        await gate.changed()
    elif invalid == "expired":
        gate.prompt.deadline = 0
        await gate.expire()
        assert s.send.call_args.kwargs["error"] == "timeout"
    elif invalid == "cancelled":
        await gate.dispatch({"t": "alarm_cancel", "seq": 10, "id": "panel"})
        assert s.send.call_args.kwargs["error"] == "cancelled"
    elif invalid == "offline":
        s.stats["online"] = False
    elif invalid == "revoked":
        s.valid = lambda: False
    elif invalid == "reset":
        gate.reset()
    await gate.dispatch(invalid_request)
    await gate.dispatch(valid)
    s.ha.send_json.assert_not_called()


async def test_no_default_disarm_and_no_unconfirmed_success(gate):
    s = gate.stream
    s.states = states("triggered", code_format="text", code_arm_required=False)
    await gate.changed()
    await gate.dispatch(dict(PREPARE, mode="disarmed"))
    prompt = s.send.call_args.kwargs
    assert prompt["format"] == "text"
    await gate.dispatch(confirm(prompt))
    s.ha.send_json.assert_not_called()
    await gate.dispatch(dict(PREPARE, mode="disarmed"))
    await gate.dispatch(
        dict(confirm(s.send.call_args.kwargs), code=secrets.token_urlsafe())
    )
    cmd = s.ha.send_json.call_args.args[0]
    assert cmd["service"] == "alarm_disarm"
    s.send.reset_mock()
    await gate.reply({"id": cmd["id"], "success": True})
    s.send.assert_not_called()
    gate.call.deadline = 0
    await gate.expire()
    assert s.send.call_args.kwargs["error"] == "timeout"


async def test_no_code_arm_still_needs_host_confirm(gate):
    s = gate.stream
    s.states = states(code_format=None, code_arm_required=False)
    await gate.changed()
    await gate.dispatch(PREPARE.copy())
    s.ha.send_json.assert_not_called()
    await gate.dispatch(confirm(s.send.call_args.kwargs))
    cmd = s.ha.send_json.call_args.args[0]
    assert cmd["service_data"] == {}
    await gate.reply({"id": cmd["id"], "success": False, "error": secrets.token_hex()})
    assert s.send.call_args.kwargs == {
        "t": "alarm_result",
        "id": "panel",
        "seq": 10,
        "error": "failed",
    }


@asynccontextmanager
async def running(control):
    calls = []

    async def upstream(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert (await ws.receive_json())["type"] == "auth"
        await ws.send_json({"type": "auth_ok"})
        sub = await ws.receive_json()
        assert sub["type"] == "subscribe_entities" and sub["entity_ids"] == [
            ENTITY,
            DOOR,
        ]
        await ws.send_json({"type": "result", "id": 1, "success": True})
        await ws.send_json({"type": "event", "id": 1, "event": {"a": states()}})
        async for message in ws:
            action = message.json()
            serial = action["id"]
            if action["type"] == "get_services":
                assert control
                await ws.send_json(
                    {
                        "type": "result",
                        "id": serial,
                        "success": True,
                        "result": {
                            alarm.DOMAIN: dict.fromkeys(alarm.SERVICES.values())
                        },
                    }
                )
            else:
                code = action.pop("service_data").pop("code")
                assert isinstance(code, str) and code.isdigit()
                calls.append(action)
                await ws.send_json({"type": "result", "id": serial, "success": True})
                await ws.send_json(
                    {
                        "type": "event",
                        "id": 1,
                        "event": {"c": {ENTITY: {"+": {"s": "armed_night"}}}},
                    }
                )
        return ws

    ha = web.Application()
    ha.router.add_get("/api/websocket", upstream)
    async with TestServer(ha) as server, ClientSession() as http:

        async def panel(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            return await stream.serve(
                ws,
                http,
                str(server.make_url("/")),
                {"access_token": secrets.token_hex(), "user": secrets.token_hex()},
                MANIFEST,
                control,
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: True,
            )

        app = web.Application()
        app.router.add_get("/", panel)
        async with (
            TestServer(app) as proxy,
            asyncio.timeout(6),
            http.ws_connect(proxy.make_url("/")) as ws,
        ):
            assert await ws.receive_json() == {
                "t": "init",
                "v": 1,
                "s": {"panel": "disarmed", "entry": "on"},
            }
            yield ws, calls


async def test_two_hops_private_confirmation_and_no_replay():
    async with running(False) as (ws, calls):
        await ws.send_json(PREPARE)
        assert (await ws.receive_json())["error"] == "denied"
        assert not calls
    async with running(True) as (ws, calls):
        allowed = await ws.receive_json()
        assert allowed["t"] == "alarm" and allowed["modes"] == [
            "armed_home",
            "armed_night",
        ]
        await ws.send_json(PREPARE)
        prompt = await ws.receive_json()
        assert prompt["t"] == "alarm_prompt" and not calls
        message = dict(confirm(prompt), code=str(secrets.randbits(32)))
        await ws.send_json(message)
        changed, result, delta = [await ws.receive_json() for _ in range(3)]
        assert changed["t"] == "alarm" and changed["modes"] == ["disarmed"]
        assert result == {"t": "alarm_result", "id": "panel", "error": None, "seq": 10}
        assert delta == {"t": "state", "s": {"panel": "armed_night"}}
        await ws.send_json(message)
        assert (await ws.receive_json())["error"] == "denied"
        assert len(calls) == 1
        assert calls[0]["service"] == "alarm_arm_night" and calls[0]["target"] == {
            "entity_id": ENTITY
        }
