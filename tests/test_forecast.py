"""Scoped weather and to-do subscriptions across two local WebSocket hops."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from wallpanel import stream

ZONE = ZoneInfo("Europe/Berlin")
TODAY = date(2026, 12, 23)
HOME = "weather.home"
ROW = {"alias": "forecast", "entity": HOME, "read": True, "transform": "forecast"}
TASKS = {"alias": "tasks", "entity": "todo.home", "read": True, "transform": "todo"}
DETAILS = [
    dict(ROW, alias="days", transform="forecast_daily"),
    dict(ROW, alias="hours", transform="forecast_hourly"),
]
BOARD = {
    "entities": [
        ROW,
        dict(ROW, alias="copy"),
        {"alias": "current", "entity": HOME, "read": True},
        {"alias": "other", "entity": "sensor.other", "read": True},
    ]
}
# Local midnight already belongs to Thursday, even though UTC still says Wednesday.
DAY = {
    "datetime": "2026-12-23T23:00:00+00:00",
    "condition": "rainy",
    "temperature": 12.2,
    "templow": 9.9,
    "extra": "never sent",
}
VALUE = {
    "state": "23. Dezember",
    "day1": "Do 24.|rainy|12|10",
    "day2": None,
    "day3": None,
}


@pytest.mark.parametrize(
    "change",
    [
        {"entity": "sensor.home"},
        {"attributes": ["temperature"]},
        {"control": True},
        {"read": False},
    ],
)
@pytest.mark.parametrize("row", [ROW, *DETAILS])
def test_forecast_requires_read_only_weather_row(change, row):
    with pytest.raises(ValueError):
        stream.validate({"entities": [dict(row, **change)]})


def test_project_by_local_date_not_response_order():
    items = [
        dict(DAY, datetime="2026-12-26T12:00:00Z", condition="snowy", templow=-2),
        dict(DAY, datetime="2026-12-23T12:00:00Z"),
        dict(DAY, datetime="2026-12-27T12:00:00Z"),
        DAY,
    ]
    assert stream.project_forecast(items, TODAY, ZONE) == dict(
        VALUE, day3="Sa 26.|snowy|12|-2"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"datetime": "invalid"},
        {"temperature": True},
        {"temperature": float("inf")},
        {"templow": None},
        {"condition": "unknown"},
        {"condition": "rainy|0|0"},
    ],
)
def test_invalid_day_does_not_replace_valid_days(change):
    malformed = dict(DAY, datetime="2026-12-25T12:00:00Z")
    malformed.update(change)
    assert stream.project_forecast([malformed, DAY], TODAY, ZONE) == VALUE


@asynccontextmanager
async def running(monkeypatch, *, permitted=True, tasks=False, details=False):
    class FixedClock(datetime):
        local_day = 23
        local_hour = 12

        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, cls.local_day, cls.local_hour, tzinfo=ZONE).astimezone(
                tz
            )

    monkeypatch.setattr(stream, "datetime", FixedClock)
    sockets = asyncio.Queue()
    requests = asyncio.Queue()
    board = BOARD
    expected_ids = ["sensor.other", HOME]
    if tasks:
        board = {"entities": [*BOARD["entities"], TASKS, dict(TASKS, alias="list2")]}
        expected_ids = ["sensor.other", "todo.home", HOME]
    if details:
        board = {"entities": [*board["entities"], *DETAILS]}
    stream.validate(board)

    async def upstream(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert await ws.receive_json() == {"type": "auth", "access_token": "fixture"}
        await ws.send_json({"type": "auth_ok"})
        assert await ws.receive_json() == {
            "id": 1,
            "type": "subscribe_entities",
            "entity_ids": expected_ids,
        }
        await ws.send_json({"type": "result", "id": 1, "success": True})
        states = {"sensor.other": {"s": "0"}}
        if permitted:
            states[HOME] = {"s": "cloudy"}
            if tasks:
                states["todo.home"] = {"s": "2"}
        await event(ws, 1, {"a": states})
        await sockets.put(ws)
        async for message in ws:
            await requests.put(message.json())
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
                {"access_token": "fixture"},
                board,
                False,
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: True,
            )

        app = web.Application()
        app.router.add_get("/", panel)
        async with (
            TestServer(app) as proxy,
            asyncio.timeout(8),
            http.ws_connect(proxy.make_url("/")) as client,
        ):
            assert await client.receive_json() == {
                "t": "init",
                "v": 1,
                "s": {
                    "current": "cloudy" if permitted else None,
                    "forecast": None,
                    "copy": None,
                    "other": "0",
                    **({"tasks": None, "list2": None} if tasks else {}),
                    **({"days": None, "hours": None} if details else {}),
                },
            }
            yield client, await sockets.get(), requests


async def event(ws, serial, body):
    await ws.send_json({"type": "event", "id": serial, "event": body})


def check_daily(request):
    serial = request["id"]
    assert serial > 1
    assert request == {
        "type": "weather/subscribe_forecast",
        "forecast_type": "daily",
        "entity_id": HOME,
        "id": serial,
    }
    return serial


async def subscribe(requests):
    return check_daily(await requests.get())


async def daily(ws, serial, item):
    await event(ws, serial, {"type": "daily", "forecast": [item]})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "loss",
    [
        {"r": [HOME]},
        {"c": {HOME: {"+": {"s": "unknown"}}}},
        {"c": {HOME: {"+": {"s": "unavailable"}}}},
    ],
)
async def test_daily_subscription_is_shared_and_revoked(monkeypatch, loss):
    async with running(monkeypatch) as (client, ha, requests):
        serial = await subscribe(requests)
        await ha.send_json({"type": "result", "id": serial, "success": True})
        await daily(ha, serial, DAY)
        assert await client.receive_json() == {
            "t": "state",
            "s": {"forecast": VALUE, "copy": VALUE},
        }
        # The same data and current weather updates must not create another feed.
        await daily(ha, serial, DAY)
        await event(ha, 1, {"c": {HOME: {"+": {"s": "sunny"}}}})
        assert await client.receive_json() == {"t": "state", "s": {"current": "sunny"}}
        await daily(ha, serial, dict(DAY, temperature=14))
        updated = dict(VALUE, day1="Do 24.|rainy|14|10")
        assert await client.receive_json() == {
            "t": "state",
            "s": {"forecast": updated, "copy": updated},
        }
        await event(ha, 1, loss)
        assert await client.receive_json() == {
            "t": "state",
            "s": {"current": None, "forecast": None, "copy": None},
        }
        unsubscribe = await requests.get()
        assert unsubscribe["type"] == "unsubscribe_events"
        assert unsubscribe["subscription"] == serial
        await daily(ha, serial, DAY)
        if "r" in loss:
            await event(ha, 1, {"a": {HOME: {"s": "rainy"}}})
        else:
            await event(ha, 1, {"c": {HOME: {"+": {"s": "rainy"}}}})
        assert await client.receive_json() == {"t": "state", "s": {"current": "rainy"}}
        new = await subscribe(requests)
        assert new != serial
        await daily(ha, serial, DAY)
        await ha.send_json({"type": "result", "id": new, "success": True})
        await daily(ha, new, dict(DAY, temperature=14))
        assert await client.receive_json() == {
            "t": "state",
            "s": {"forecast": updated, "copy": updated},
        }
        assert requests.empty()


@pytest.mark.asyncio
async def test_rollover_reuses_daily_data_without_new_subscription(monkeypatch):
    async with running(monkeypatch) as (client, ha, requests):
        serial = await subscribe(requests)
        await ha.send_json({"type": "result", "id": serial, "success": True})
        friday = dict(DAY, datetime="2026-12-25T10:00:00Z")
        await event(ha, serial, {"type": "daily", "forecast": [DAY, friday]})
        before = dict(VALUE, day2="Fr 25.|rainy|12|10")
        assert (await client.receive_json())["s"] == {
            "forecast": before,
            "copy": before,
        }
        stream.datetime.local_day = 24
        # Wake the stream after midnight without a new forecast from the provider.
        await event(ha, 1, {"c": {"sensor.other": {"+": {"s": "1"}}}})
        after = dict(VALUE, state="24. Dezember", day1="Fr 25.|rainy|12|10")
        assert (await client.receive_json())["s"] == {
            "forecast": after,
            "copy": after,
            "other": "1",
        }
        await event(ha, serial, {"type": "daily", "forecast": []})
        assert (await client.receive_json())["s"] == {"forecast": None, "copy": None}
        assert requests.empty()


@pytest.mark.asyncio
async def test_missing_entity_access_does_not_start_feeds(monkeypatch):
    async with running(monkeypatch, permitted=False, tasks=True) as (
        client,
        ha,
        requests,
    ):
        await event(ha, 1, {"c": {"sensor.other": {"+": {"s": "1"}}}})
        assert await client.receive_json() == {"t": "state", "s": {"other": "1"}}
        assert requests.empty()


@pytest.mark.asyncio
async def test_rejected_forecast_does_not_disconnect_current_weather(monkeypatch):
    async with running(monkeypatch) as (client, ha, requests):
        serial = await subscribe(requests)
        await ha.send_json(
            {
                "type": "result",
                "id": serial,
                "success": False,
                "error": {"code": "unauthorized", "message": "private"},
            }
        )
        await daily(ha, serial, DAY)
        await event(ha, 1, {"c": {HOME: {"+": {"s": "rainy"}}}})
        assert await client.receive_json() == {"t": "state", "s": {"current": "rainy"}}
        assert requests.empty()


@pytest.mark.parametrize(
    "change",
    [
        {"entity": HOME},
        {"attributes": ["summary"]},
        {"control": True},
        {"read": False},
    ],
)
def test_todo_requires_read_only_list(change):
    with pytest.raises(ValueError):
        stream.validate({"entities": [dict(TASKS, **change)]})


async def mixed_subscriptions(requests):
    # Command ordering is immaterial, but aliases must share one ID per feed.
    first, second = await requests.get(), await requests.get()
    assert 1 < first["id"] < second["id"]
    feeds = {r["entity_id"]: r for r in (first, second)}
    daily_id = check_daily(feeds[HOME])
    todo_id = feeds["todo.home"]["id"]
    assert feeds["todo.home"] == {
        "type": "todo/item/subscribe",
        "entity_id": "todo.home",
        "id": todo_id,
    }
    return daily_id, todo_id


@pytest.mark.asyncio
async def test_mixed_feeds_bound_titles_and_revoke_independently(monkeypatch):
    async with running(monkeypatch, tasks=True) as (client, ha, requests):
        weather, tasks = await mixed_subscriptions(requests)
        for serial in (tasks, weather):
            await ha.send_json({"type": "result", "id": serial, "success": True})
        item = {
            "summary": "Example",
            "status": "needs_action",
            "uid": "not for the dashboard",
            "description": "private",
        }
        items = [
            None,
            {"summary": "missing status"},
            dict(item, status="completed"),
            dict(item, status="unknown"),
            dict(item, summary=False),
            dict(item, summary="  "),
            dict(item, summary="x" * 2049),
            dict(item, summary="Bearer example"),
            dict(item, summary="  " + "x" * 170),
            *(dict(item, summary=f"Task {i}") for i in range(12)),
        ]
        await event(ha, tasks, {"items": items})
        value = {"items": ["x" * 160, *(f"Task {i}" for i in range(9))]}
        assert await client.receive_json() == {
            "t": "state",
            "s": {"tasks": value, "list2": value},
        }
        await event(ha, tasks, {"items": items})
        await daily(ha, weather, DAY)
        assert (await client.receive_json())["s"] == {"forecast": VALUE, "copy": VALUE}
        await event(ha, 1, {"r": ["todo.home"]})
        assert (await client.receive_json())["s"] == {"tasks": None, "list2": None}
        cancel = await requests.get()
        assert (
            cancel["type"] == "unsubscribe_events" and cancel["subscription"] == tasks
        )
        await event(ha, tasks, {"items": [item]})
        await daily(ha, weather, dict(DAY, temperature=16))
        changed = dict(VALUE, day1="Do 24.|rainy|16|10")
        assert (await client.receive_json())["s"] == {
            "forecast": changed,
            "copy": changed,
        }
        assert requests.empty()


@pytest.mark.asyncio
async def test_empty_list_is_distinct_from_malformed_todo_data(monkeypatch):
    async with running(monkeypatch, tasks=True) as (client, ha, requests):
        _, tasks = await mixed_subscriptions(requests)
        await ha.send_json({"type": "result", "id": tasks, "success": True})
        for malformed in (None, {}, {"items": "invalid"}, {"items": None}):
            await event(ha, tasks, {"items": []})
            empty = {"items": []}
            assert (await client.receive_json())["s"] == {
                "tasks": empty,
                "list2": empty,
            }
            await event(ha, tasks, malformed)
            assert (await client.receive_json())["s"] == {"tasks": None, "list2": None}


@pytest.mark.asyncio
async def test_denied_todo_cannot_be_overridden_by_client_or_late_push(monkeypatch):
    async with running(monkeypatch, tasks=True) as (client, ha, requests):
        weather, tasks = await mixed_subscriptions(requests)
        await ha.send_json({"type": "result", "id": weather, "success": True})
        await ha.send_json({"type": "result", "id": tasks, "success": False})
        await client.send_json(
            {"t": "todo/item/subscribe", "id": "tasks", "entity_id": "todo.secret"}
        )
        assert await client.receive_json() == {
            "t": "ack",
            "id": "tasks",
            "ok": False,
            "error": "denied",
        }
        await event(
            ha, tasks, {"items": [{"summary": "late", "status": "needs_action"}]}
        )
        await event(ha, 1, {"c": {"todo.home": {"+": {"s": "3"}}}})
        await daily(ha, weather, DAY)
        assert (await client.receive_json())["s"] == {"forecast": VALUE, "copy": VALUE}
        assert requests.empty()


def test_forecast_details_filter_deduplicate_and_bound_before_projection():
    now = datetime(2026, 12, 23, 12, tzinfo=ZONE)
    incoming = [
        {"datetime": (now + timedelta(hours=i)).isoformat(), "temperature": i}
        for i in range(-2, 29)
    ]
    incoming.extend([None, {}, {"datetime": "malformed"}, dict(incoming[3])])
    data = stream.forecast_rows(
        {"type": "hourly", "forecast": incoming[::-1]}, "hourly"
    )
    assert [
        r["temperature"] for r in stream.forecast_hours(data, now)["forecast"]
    ] == list(range(1, 24))
    assert [
        r["temperature"]
        for r in stream.forecast_hours(data, now + timedelta(hours=2))["forecast"]
    ] == list(range(3, 26))

    # Include today, retain genuine gaps and choose the earliest instant per day.
    incoming = [
        {"datetime": (now + timedelta(days=i)).isoformat(), "temperature": i}
        for i in (-1, 0, 1, 3, 4, 5, 6, 7, 8)
    ]
    incoming.append({"datetime": "2026-12-23T23:00:00Z", "temperature": -1})
    data = stream.forecast_rows({"type": "daily", "forecast": incoming}, "daily")
    assert [r["temperature"] for r in stream.forecast_days(data, now)["forecast"]] == [
        0,
        -1,
        3,
        4,
        5,
        6,
        7,
    ]
    assert stream.forecast_days(data, now + timedelta(days=9)) is None


def test_forecast_repeated_hour_and_calendar_date_are_distinct():
    now = datetime(2026, 10, 25, 1, 30, tzinfo=ZONE)
    first = {"datetime": "2026-10-25T02:00:00+02:00", "temperature": 10}
    second = {"datetime": "2026-10-25T02:00:00+01:00", "temperature": 11}
    rows = stream.forecast_rows(
        {"type": "hourly", "forecast": [second, first]}, "hourly"
    )
    assert [
        item["temperature"] for item in stream.forecast_hours(rows, now)["forecast"]
    ] == [10, 11]
    assert [
        item["temperature"]
        for item in stream.forecast_hours(rows, now.replace(hour=2))["forecast"]
    ] == [11]
    assert stream.forecast_hours(rows, now.replace(hour=2, fold=1)) is None


def test_forecast_details_drop_unapproved_and_invalid_data_and_keep_zero():
    item = {
        "datetime": "2026-12-24T11:00:00Z",
        "condition": "exceptional",
        "temperature": 0,
        "humidity": 0,
        "wind_bearing": "NNE",
        "apparent_temperature": -3,
        "pressure": 1012,
        "wind_gust_speed": 23.7,
        "precipitation_probability": 0,
        "precipitation": 0,
    }
    incoming = [
        dict(item, temperature=False, datetime="2026-12-23T12:00:00"),
        dict(item, datetime="2026-13-24T22:00:00Z"),
        dict(item, datetime="9999-12-31T23:00:00-03:00"),
        dict(item, private="secret", templow=float("inf"), wind_speed=True),
        {
            "datetime": "2026-12-25T12:00:00Z",
            "condition": "private",
            "wind_bearing": "secret",
            "wind_speed": {},
        },
    ]
    event = {"type": "daily", "forecast": incoming}
    assert stream.forecast_rows(event, "daily") == [
        (datetime(2026, 12, 24, 11, tzinfo=UTC), item)
    ]
    assert stream.forecast_rows(event, "hourly") == []
    for invalid in [None, {"type": "daily", "forecast": None}]:
        assert stream.forecast_rows(invalid, "daily") == []


async def detail_ids(requests):
    messages = [await requests.get(), await requests.get()]
    by_kind = {item["forecast_type"]: item for item in messages}
    day = check_daily(by_kind["daily"])
    hourly = by_kind["hourly"]
    assert hourly == {
        "id": hourly["id"],
        "type": "weather/subscribe_forecast",
        "forecast_type": "hourly",
        "entity_id": HOME,
    }
    return day, hourly["id"]


@pytest.mark.asyncio
async def test_shared_daily_and_independent_hourly_lifecycle(monkeypatch):
    async with running(monkeypatch, details=True) as (client, ha, requests):
        day, hour = await detail_ids(requests)
        assert requests.empty()
        details = {
            "forecast": [
                {
                    "datetime": "2026-12-23T23:00:00Z",
                    "condition": "rainy",
                    "temperature": 12.2,
                    "templow": 9.9,
                }
            ]
        }
        await daily(ha, day, DAY)
        assert (await client.receive_json())["s"] == {
            "days": details,
            "forecast": VALUE,
            "copy": VALUE,
        }
        hours = [
            {"datetime": "2026-12-23T12:00:00Z", "temperature": 1},
            {"datetime": "2026-12-23T13:00:00Z", "temperature": 2},
        ]
        push = {"type": "hourly", "forecast": hours}
        await event(ha, hour, push)
        assert (await client.receive_json())["s"] == {"hours": {"forecast": hours}}
        await event(ha, hour, push)
        stream.datetime.local_hour = 13
        await event(ha, 1, {"c": {"sensor.other": {"+": {"s": "1"}}}})
        assert (await client.receive_json())["s"] == {
            "hours": {"forecast": hours[1:]},
            "other": "1",
        }

        # Lose only the hourly capability. No late data or re-subscription.
        await event(ha, 1, {"c": {HOME: {"+": {"a": {"supported_features": 1}}}}})
        assert (await client.receive_json())["s"] == {"hours": None}
        assert (await requests.get())["subscription"] == hour
        await event(ha, hour, push)
        stream.datetime.local_day = 24
        await event(ha, 1, {"c": {"sensor.other": {"+": {"s": "2"}}}})
        assert (await client.receive_json())["s"] == {
            "other": "2",
            "forecast": None,
            "copy": None,
        }
        stream.datetime.local_day = 25
        await event(ha, 1, {"c": {"sensor.other": {"+": {"s": "3"}}}})
        assert (await client.receive_json())["s"] == {"other": "3", "days": None}
        assert requests.empty()


@pytest.mark.asyncio
async def test_denied_hourly_keeps_daily_and_revoke_clears_all(monkeypatch):
    async with running(monkeypatch, details=True) as (client, ha, requests):
        day, hour = await detail_ids(requests)
        await ha.send_json({"type": "result", "id": hour, "success": False})
        await daily(ha, day, DAY)
        data = (await client.receive_json())["s"]
        assert data.keys() == {"forecast", "copy", "days"} and data["days"]
        await event(ha, 1, {"r": [HOME]})
        assert (await client.receive_json())["s"] == {
            "current": None,
            "forecast": None,
            "copy": None,
            "days": None,
        }
        assert (await requests.get())["subscription"] == day
        await daily(ha, day, DAY)
        await event(
            ha, 1, {"a": {HOME: {"s": "rainy", "a": {"supported_features": 2}}}}
        )
        assert (await client.receive_json())["s"] == {"current": "rainy"}
        assert (await requests.get())["forecast_type"] == "hourly"
        assert requests.empty()
