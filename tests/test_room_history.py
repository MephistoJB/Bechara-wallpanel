"""HA recorder protocol and permissions without production data or live access."""

import asyncio
from datetime import datetime

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from wallpanel import stream
from wallpanel.room_history import DAY, MAX_POINTS, Room

ROOM = {"id": "r1", "temp": "t", "humidity": "h", "heaters": ["rad", "valve"]}
BOARD = {
    "entities": [
        {"alias": "t", "entity": "sensor.temp", "read": True},
        {"alias": "h", "entity": "sensor.hum", "read": True},
        {
            "alias": "rad",
            "entity": "climate.rad",
            "read": True,
            "attributes": ["hvac_action", "current_temperature"],
        },
        {"alias": "valve", "entity": "binary_sensor.valve", "read": True},
        {"alias": "private", "entity": "sensor.private", "read": False},
        {"alias": "other", "entity": "climate.other", "read": True},
    ],
    "room_history": [ROOM],
}


@pytest.mark.parametrize(
    "bad",
    [
        [ROOM, ROOM],
        [dict(ROOM, id="../")],
        [dict(ROOM, temp="private")],
        [dict(ROOM, heaters=["rad", "rad"])],
        [dict(ROOM, heaters=["other"])],
        [dict(ROOM, humidity="rad")],
        [dict(ROOM, heaters=["h"])],
        [dict(ROOM, temp="sensor.temp")],
        [dict(ROOM, extra=True)],
    ],
)
def test_bad_sources(bad):
    with pytest.raises(ValueError):
        stream.validate(dict(BOARD, room_history=bad))


def test_history_window_and_gaps():
    end = int(datetime.fromisoformat("2026-03-29T04:30:00+02:00").timestamp() * 1000)
    start = end - DAY
    room = Room("climate.a", "sensor.h", ("climate.a", "binary_sensor.b"))
    assert room.query(end, {}) is None
    request = room.query(end, {"climate.a": {}, "other": {}})
    assert request["start_time"] == "2026-03-28T02:30:00+00:00"
    assert request["end_time"] == "2026-03-29T02:30:00+00:00"
    assert request["entity_ids"] == ["climate.a"]

    def point(seconds, state, **attrs):
        return {
            "lu": start / 1000 + seconds,
            "lc": start / 1000 - 60,
            "s": state,
            "a": attrs,
        }

    # The first phase was active before this window, the last one is ongoing.
    result = room.project(
        {
            "climate.a": [
                point(-30, "heat", hvac_action="heating", current_temperature=19),
                point(90, "heat", hvac_action="idle", current_temperature=20),
                point(
                    240, "unavailable", hvac_action="heating", current_temperature=99
                ),
                point(260, "heat"),
                point(300, "heat", hvac_action="heating", current_temperature=21),
                point(86401, "heat", hvac_action="idle"),
            ],
            "binary_sensor.b": [point(-30, "off"), point(30, "on"), point(180, "off")],
            "sensor.h": [point(150, "60.25"), point(250, "unknown"), point(850, "50")],
        },
        end,
    )
    assert result["heat"] == [
        (start, 1),
        (start + 180000, 0),
        (start + 240000, None),
        (start + 300000, 1),
    ]
    assert result["temp"] == [
        (start, 19),
        (start + 90000, 20),
        (start + 240000, None),
        (start + 260000, None),
        (start + 300000, 21),
    ]
    assert result["humidity"] == [
        (start + 150000, 60.25),
        (start + 250000, None),
        (start + 850000, 50),
    ]
    sparse = room.project(
        {
            "climate.a": [
                point(0, "heat", hvac_action="idle"),
                point(20, "heat", hvac_action="heating"),
            ],
            "sensor.h": [point(0, "55")] * (MAX_POINTS + 1),
        },
        end,
    )
    assert sparse["heat"] == [(start, None), (start + 20000, 1)]
    assert sparse["humidity"] == []
    assert (
        room.project(
            {
                "climate.a": [
                    {"s": "heat", "a": {"hvac_action": "heating"}, "lc": start / 1000}
                ]
            },
            end,
        )["heat"]
        == []
    )


async def test_history_socket():
    incoming = asyncio.Queue()
    sockets = asyncio.Queue()
    valid = True

    async def upstream(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert (await ws.receive_json())["type"] == "auth"
        await ws.send_json({"type": "auth_ok"})
        sub = await ws.receive_json()
        assert (
            sub["type"] == "subscribe_entities"
            and "sensor.private" not in sub["entity_ids"]
        )
        await ws.send_json({"type": "result", "id": 1, "success": True})
        await ws.send_json(
            {
                "type": "event",
                "id": 1,
                "event": {
                    "a": {
                        "climate.rad": {"s": "heat", "a": {"hvac_action": "heating"}},
                        "sensor.temp": {"s": "21"},
                        "binary_sensor.valve": {"s": "off"},
                        "climate.other": {"s": "heat"},
                    }
                },
            }
        )
        await sockets.put(ws)
        async for message in ws:
            await incoming.put(message.json())
        return ws

    ha = web.Application()
    ha.router.add_get("/api/websocket", upstream)
    async with TestServer(ha) as server, ClientSession() as http, asyncio.timeout(6):

        async def panel(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            return await stream.serve(
                ws,
                http,
                str(server.make_url("/")),
                {"access_token": "fixture"},
                BOARD,
                False,
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: valid,
            )

        app = web.Application()
        app.router.add_get("/", panel)
        async with (
            TestServer(app) as proxy,
            http.ws_connect(proxy.make_url("/")) as client,
        ):
            assert (await client.receive_json())["s"]["rad"]["hvac_action"] == "heating"
            source = await sockets.get()
            message = {"t": "history", "id": "r1", "seq": 1}
            for bad in [
                dict(message, id="other"),
                dict(message, seq=True),
                dict(message, entity_ids=["sensor.temp"]),
            ]:
                await client.send_json(bad)
                assert (await client.receive_json())["error"] == "denied"
            assert incoming.empty()
            await client.send_json(message)
            old = await incoming.get()
            await client.send_json(dict(message, seq=2))
            command = await incoming.get()
            assert command["type"] == "history/history_during_period"
            assert command["entity_ids"] == [
                "binary_sensor.valve",
                "climate.rad",
                "sensor.temp",
            ]
            assert command["include_start_time_state"]
            for key in (
                "significant_changes_only",
                "minimal_response",
                "no_attributes",
            ):
                assert command[key] is False

            # Attribute-only changes must not wait for the pending recorder request.
            for patch, expected in [
                ({"+": {"a": {"hvac_action": "idle"}}}, "idle"),
                ({"-": {"a": ["hvac_action"]}}, None),
            ]:
                await source.send_json(
                    {"type": "event", "id": 1, "event": {"c": {"climate.rad": patch}}}
                )
                delta = (await client.receive_json())["s"]["rad"]
                assert delta["state"] == "heat" and delta["hvac_action"] == expected

            start = datetime.fromisoformat(command["start_time"]).timestamp()
            await source.send_json(
                {"type": "result", "id": old["id"], "success": False}
            )
            await source.send_json(
                {
                    "type": "result",
                    "id": command["id"],
                    "success": True,
                    "result": {
                        "sensor.temp": [
                            {"s": "21", "lu": start, "a": {"extra": "private"}}
                        ],
                        "sensor.hum": [{"s": "70", "lu": start}],
                        "climate.rad": [
                            {"s": "heat", "lu": start, "a": {"hvac_action": "heating"}}
                        ],
                    },
                }
            )
            begin = round(start * 1000)
            assert await client.receive_json() == dict(
                message,
                seq=2,
                end=begin + DAY,
                temp=[[begin, 21]],
                heat=[[begin, 1]],
                humidity=[],
            )
            await client.send_json(dict(message, seq=3))
            cmd = await incoming.get()
            await source.send_json(
                {
                    "type": "result",
                    "id": cmd["id"],
                    "success": False,
                    "error": "private",
                }
            )
            assert await client.receive_json() == dict(
                message, seq=3, error="unavailable"
            )
            await client.send_json(dict(message, seq=4))
            cmd = await incoming.get()
            valid = False
            await source.send_json(
                {"type": "result", "id": cmd["id"], "success": True, "result": {}}
            )
            await client.receive()
            assert client.close_code == 4403
