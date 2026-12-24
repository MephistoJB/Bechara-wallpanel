"""Simulate two actual WebSocket hops. No HA credentials or devices."""

import asyncio
import io
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from PIL import Image

from wallpanel import stream

LAMP = {
    "alias": "lamp",
    "entity": "light.desk",
    "read": True,
    "control": True,
    "attributes": ["brightness"],
    "actions": [{"id": "on", "service": "turn_on", "params": {"brightness": [0, 200]}}],
}
SONOS = {
    "alias": "music",
    "entity": "media_player.room",
    "read": True,
    "transform": "media",
    "attributes": ["media_title", "cover_version"],
}
PANEL = {
    "entities": [
        {
            "alias": "canStart",
            "entity": "button.start",
            "read": True,
            "control": True,
            "transform": "available",
            "actions": [{"id": "start", "service": "press"}],
        },
        LAMP,
        {
            "alias": "air",
            "entity": "sensor.air",
            "read": True,
            "transform": "temperature",
        },
        {"alias": "secret", "entity": "sensor.private", "read": False},
    ],
    "aggregates": [{"alias": "any", "op": "any", "sources": ["lamp"]}],
}


@pytest.mark.parametrize(
    "bad",
    [
        dict(LAMP, alias="0"),
        dict(LAMP, entity="light.desk/../x"),
        dict(LAMP, read="false"),
        dict(LAMP, control=False),
        dict(LAMP, attributes=["entity_picture"]),
        dict(LAMP, attributes=["access_token"]),
        dict(
            LAMP,
            actions=[{"service": "toggle", "id": "a", "params": {"target": [0, 1]}}],
        ),
        dict(
            LAMP,
            actions=[
                {"service": "turn_on", "id": "a", "params": {"brightness": [0, 256]}}
            ],
        ),
        dict(LAMP, actions=[{"service": "bad", "id": "a"}]),
        dict(LAMP, actions=[{"service": "toggle", "id": "a"}] * 2),
    ],
)
def test_bad_row(bad):
    with pytest.raises(ValueError):
        stream.validate({"entities": [bad]})


def test_groups():
    with pytest.raises(ValueError):
        stream.validate(
            dict(
                PANEL,
                aggregates=[{"alias": "avg", "op": "mean", "sources": ["secret"]}],
            )
        )
    assert stream.aggregate("any", ["off", None]) is None
    assert stream.aggregate("any", ["on", None]) == "on"
    assert stream.aggregate("count", ["on", "off", "on"]) == 2
    assert stream.aggregate("mean", ["2", "3"]) == 2.5


def test_projections():
    zone = ZoneInfo("Europe/Berlin")

    def render(mode, state, **attrs):
        return stream.project(
            {"transform": mode, "attributes": list(attrs)},
            {"s": state, "a": attrs},
            zone,
        )

    assert render("time", "2026-03-01T22:42:00+00:00") == "23:42"
    assert render("date", "2026-12-21") == "Montag, 21. Dezember"
    assert render("temperature", "24.77") == "24,8 °C"
    assert render("number", "nan") is None
    assert render("calendar", "on", message="Heute") == {
        "state": "on",
        "message": "Heute",
    }
    assert render("weather", "sunny", temperature=20) == {
        "state": "Sonnig",
        "temperature": 20,
    }
    assert (
        render("media", "playing", media_title="?token=opaque")["media_title"] is None
    )
    assert render("media", "unavailable") is None


@asynccontextmanager
async def running():
    sockets = asyncio.Queue()
    actions = []

    async def upstream(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        assert auth["type"] == "auth"
        await ws.send_json({"type": "auth_ok"})
        sub = await ws.receive_json()
        assert sub == {
            "type": "subscribe_entities",
            "id": 1,
            "entity_ids": ["button.start", "light.desk", "sensor.air"],
        }
        await ws.send_json({"type": "result", "id": 1, "success": True})
        await ws.send_json(
            {
                "type": "event",
                "id": 1,
                "event": {
                    "a": {
                        "sensor.air": {"s": "20.51", "a": {}},
                        "sensor.private": {"s": "secret"},
                        "light.desk": {
                            "s": "off",
                            "a": {"brightness": 100, "extra": "private"},
                        },
                    }
                },
            }
        )
        await sockets.put((auth["access_token"], ws))
        async for message in ws:
            action = message.json()
            actions.append(action)
            await ws.send_json(
                {
                    "type": "result",
                    "id": action["id"],
                    "success": len(actions) == 1,
                    "error": "private",
                }
            )
        return ws

    ha = web.Application()
    ha.router.add_get("/api/websocket", upstream)
    async with TestServer(ha) as server, ClientSession() as http:

        async def panel(request):
            user = request.match_info["user"]
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            return await stream.serve(
                ws,
                http,
                str(server.make_url("/")),
                {"access_token": user},
                PANEL,
                user == "admin",
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: True,
            )

        app = web.Application()
        app.router.add_get("/{user}", panel)
        async with TestServer(app) as proxy, asyncio.timeout(8):

            async def connect(user):
                ws = await http.ws_connect(proxy.make_url("/" + user))
                init = await ws.receive_json()
                assert init == {
                    "t": "init",
                    "v": 1,
                    "s": {
                        "lamp": {"state": "off", "brightness": 100},
                        "air": "20,5 °C",
                        "canStart": False,
                        "any": "off",
                    },
                }
                who, ha_ws = await sockets.get()
                assert who == user
                return ws, ha_ws

            yield connect, actions, sockets


@pytest.mark.asyncio
async def test_available_without_last_press():
    stream.validate(PANEL)
    async with running() as (connect, actions, _):
        client, ha = await connect("admin")
        async with client:
            button = "button.start"
            press = {"t": "action", "id": "start"}

            async def check(event, available):
                await ha.send_json({"type": "event", "id": 1, "event": event})
                assert await client.receive_json() == {
                    "t": "state",
                    "s": {"canStart": available},
                }

            await check({"a": {button: {"s": "unknown"}}}, True)
            await client.send_json(press)
            assert (await client.receive_json())["ok"]
            await check({"c": {button: {"+": {"s": "unavailable"}}}}, False)
            await client.send_json(press)
            assert (await client.receive_json())["error"] == "denied"
            await check({"c": {button: {"+": {"s": "2026-01-01T00:00:00Z"}}}}, True)
            await check({"r": [button]}, False)
            await client.send_json(press)
            assert (await client.receive_json())["error"] == "denied"
            assert len(actions) == 1


@pytest.mark.asyncio
async def test_isolation_changes_reconnect():
    async with running() as (connect, _, sockets):
        client, ha = await connect("admin")
        viewer, ha_view = await connect("viewer")
        async with client, viewer:

            async def event(ws, content):
                await ws.send_json({"type": "event", "id": 1, "event": content})

            await event(ha, {"c": {"sensor.air": {"+": {"s": "20.52"}}}})
            await event(
                ha,
                {"c": {"light.desk": {"+": {"s": "on"}, "-": {"a": ["brightness"]}}}},
            )
            await event(ha, {"c": {"light.desk": {"+": {"s": "off"}}}})
            for state in ("on", "off"):
                assert await client.receive_json() == {
                    "t": "state",
                    "s": {"lamp": {"state": state, "brightness": None}, "any": state},
                }
            await event(ha_view, {"r": ["sensor.air"]})
            assert await viewer.receive_json() == {"t": "state", "s": {"air": None}}
            await ha.close()
            assert await client.receive_json() == {"t": "status", "online": False}
            assert (await client.receive_json())["t"] == "init"
            assert (await sockets.get())[0] == "admin"


@pytest.mark.asyncio
async def test_user_commands_and_failures():
    async with running() as (connect, actions, _):
        client, _ = await connect("admin")
        viewer, _ = await connect("viewer")
        good = {"t": "action", "id": "on", "p": {"brightness": 200}}
        async with client, viewer:
            await viewer.send_json(good)
            assert not (await viewer.receive_json())["ok"]
            for payload in [
                None,
                {"t": "call_service"},
                dict(good, target="other"),
                dict(good, id="other"),
                dict(good, p={"brightness": True}),
                dict(good, p={"brightness": 201}),
                dict(good, p={}),
            ]:
                await client.send_json(payload)
                assert (await client.receive_json())["error"] == "denied"
            assert not actions
            await client.send_json(good)
            assert await client.receive_json() == {"t": "ack", "id": "on", "ok": True}
            assert actions == [
                {
                    "type": "call_service",
                    "id": 2,
                    "domain": "light",
                    "service": "turn_on",
                    "target": {"entity_id": "light.desk"},
                    "service_data": {"brightness": 200},
                }
            ]
            await client.send_json(good)
            assert (await client.receive_json())["error"] == "failed"
            for _ in range(5):
                await client.send_str("!")
            while not client.closed:
                await client.receive()
            assert client.close_code == 1008


@pytest.mark.asyncio
async def test_cover_history():
    hits = []

    async def api(request):
        hits.append(request.path)
        if request.headers.get("Authorization") != "Bearer fixture":
            raise web.HTTPForbidden()
        if request.path == "/api/states/media_player.room":
            return web.json_response(
                {"attributes": {"entity_picture": "/art?token=opaque"}}
            )
        if request.path == "/api/history/period":
            assert request.query["filter_entity_id"] == "sensor.air"
            return web.json_response(
                [
                    [
                        {"entity_id": "sensor.air", "state": "10"},
                        {"state": "11"},
                        {"state": "nan"},
                    ]
                ]
            )
        assert request.path == "/api/media_player_proxy/media_player.room"
        out = io.BytesIO()
        Image.new("RGB", (640, 300)).save(out, "PNG")
        return web.Response(body=out.getvalue())

    app = web.Application()
    app.router.add_get("/{path:.*}", api)
    async with TestServer(app) as server, ClientSession() as http:
        url = str(server.make_url("/")).rstrip("/")
        session = {"access_token": "fixture"}

        async def cover(token, alias):
            return await stream.cover(http, url, token, {"entities": [SONOS]}, alias)

        with pytest.raises(web.HTTPNotFound):
            await cover(session, "other")
        assert not hits
        assert Image.open(io.BytesIO(await cover(session, "music"))).size == (320, 150)
        assert await cover(session, "music")
        assert len(hits) == 3
        with pytest.raises(web.HTTPNotFound):
            await cover({"access_token": "wrong"}, "music")
        assert list(await stream.history(http, url, session, "sensor.air")) == [10, 11]
