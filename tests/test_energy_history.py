"""Only synthetic credentials, statistics and sensors."""

import json
from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from wallpanel import stream
from wallpanel.energy_history import HOUR

BOARD = {
    "entities": [
        {"alias": "production", "entity": "sensor.pv", "read": True},
        {"alias": "demand", "entity": "sensor.house", "read": True},
        {"alias": "meter", "entity": "sensor.counter", "read": True},
        {"alias": "private", "entity": "sensor.private", "read": False},
        {"alias": "button", "entity": "input_button.a", "read": True},
    ],
    "energy_history": {
        "day": {"pvD": ["meter", 1_000_000]},
        "plot": {"pvW": ["production", 1000], "homeW": ["demand", 1]},
    },
}


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"month": {}},
        {"day": []},
        {"day": {}},
        {"plot": {"pvW": ["private", 1]}},
        {"plot": {"pvW": ["button", 1]}},
        {"plot": {"pvW": ["sensor.pv", 1]}},
        {"plot": {"pvW": ["production", True]}},
        {"plot": {"pvW": ["production", -1]}},
        {"day": {"constructor": ["meter", 1]}},
        {"day": {"bad.key": ["meter", 1]}},
        {"day": {"bad" * 9: ["meter", 1]}},
        {"day": {"a": ["meter", 1], "b": ["meter", 1000]}},
        {"day": {"pvD": ["meter", 1, "extra"]}},
    ],
)
def test_bad_energy_config(bad):
    with pytest.raises(ValueError):
        stream.validate(dict(BOARD, energy_history=bad))


def millis(value):
    return int(datetime.fromisoformat(value).timestamp() * 1000)


@pytest.mark.parametrize(
    "stamp, hours",
    [
        ("2026-03-29T23:59:59+02:00", 22),
        ("2026-10-25T23:59:59+01:00", 24),
        ("2026-10-25T02:25:00+02:00", 2),
        ("2026-10-25T02:25:00+01:00", 3),
    ],
)
def test_hourly_plot_alignment(stamp, hours):
    plot = stream.history_sources(BOARD)["energyPlot"]
    end = millis(stamp)
    assert not plot.query(end, {})
    q = plot.query(end, {"sensor.pv": {}, "sensor.private": {}})
    start = millis(q["start_time"])
    assert q["statistic_ids"] == ["sensor.pv"]
    assert q["period"] == "hour" and q["types"] == ["mean"]
    assert q["type"] == "recorder/statistics_during_period"
    assert millis(q["end_time"]) == end

    def point(index, value):
        at = start + index * HOUR
        return {"start": at, "end": at + HOUR, "mean": value}

    result = plot.project(
        {
            "sensor.pv": [
                point(-1, 15),
                point(hours, 77),
                point(0, 0.524),
                point(1, float("nan")),
            ],
            "sensor.house": [point(0, 1), point(0, 2), point(1, 370)],
        },
        end,
    )
    assert result == {
        "end": end,
        "plot": {
            "pvW": [524] + [None] * (hours - 1),
            "homeW": [None, 370] + [None] * (hours - 2),
        },
    }
    assert plot.query(start + 42, {"sensor.pv": {}}) is None
    assert plot.project({}, start + 42)["plot"] == {"pvW": [], "homeW": []}


def test_day_change_and_null():
    day = stream.history_sources(BOARD)["energyDay"]
    start = millis("2026-03-29T00:00:00+01:00")
    end = start + 13 * HOUR
    row = {"start": start, "end": start + 23 * HOUR, "change": 0.000115, "sum": 998}
    for change, expected in [
        (row["change"], 115),
        (0, 0),
        (-1, None),
        (True, None),
        (float("inf"), None),
        (None, None),
    ]:
        result = day.project({"sensor.counter": [dict(row, change=change)]}, end)
        assert result == {"end": end, "day": {"pvD": expected}}
    for rows in (
        None,
        [],
        [row] * 27,
        [dict(row, end=start + 24 * HOUR)],
        [dict(row, start=start - HOUR)],
    ):
        assert day.project({"sensor.counter": rows}, end)["day"] == {"pvD": None}


async def test_history_requests_independent_and_rechecked(monkeypatch):
    stream.validate(BOARD)
    ws = AsyncMock()
    s = stream.Stream(
        ws, None, "", None, BOARD, False, {"messages": 0, "bytes": 0}, lambda: True
    )
    s.ha = AsyncMock()
    s.stats["online"] = True
    s.states = {"sensor.counter": {}, "sensor.pv": {}}
    day = {"t": "history", "id": "energyDay", "seq": 10}
    plot = {"t": "history", "id": "energyPlot", "seq": 11}
    start = millis("2026-01-08T00:00:00+01:00")
    end = start + 2 * HOUR
    monkeypatch.setattr(stream.time, "time_ns", lambda: end * 1000000)
    with pytest.raises(ValueError):
        await s.request_room(dict(day, statistic_ids=["sensor.private"]), 0)
    await s.request_room(dict(day, id="other"), 0)
    assert json.loads(ws.send_str.await_args.args[0])["error"] == "denied"
    s.ha.send_json.assert_not_called()
    await s.request_room(day, 1)
    first = s.serial
    await s.request_room(day, 2)
    sent_day = s.serial
    assert first not in s.periods
    q = s.ha.send_json.await_args.args[0]
    assert q["period"] == "day" and q["types"] == ["change"]
    assert q["statistic_ids"] == ["sensor.counter"]
    await s.request_room(plot, 3)
    assert s.ha.send_json.await_args.args[0]["statistic_ids"] == ["sensor.pv"]
    assert len(s.periods) == 2
    del s.states["sensor.pv"]
    s.states["sensor.house"] = {}
    row = {"start": start, "end": start + HOUR, "mean": 1}
    await s.room_result(
        {
            "success": True,
            "id": s.serial,
            "result": {"sensor.pv": [row], "sensor.house": [row]},
        }
    )
    assert json.loads(ws.send_str.await_args.args[0]) == dict(
        plot, end=end, plot={"pvW": [None, None], "homeW": [None, None]}
    )
    await s.room_result(
        {
            "success": True,
            "id": sent_day,
            "result": {
                "sensor.counter": [dict(row, end=start + 24 * HOUR, change=0.001)]
            },
        }
    )
    assert json.loads(ws.send_str.await_args.args[0]) == dict(
        day, end=end, day={"pvD": 1000}
    )
    assert not s.periods
    s.valid = lambda: False
    await s.request_room(day, 5)
    ws.close.assert_awaited_once_with(code=4403)


def test_no_ambiguous_history_ids():
    room = {"id": "energyDay", "temp": "production", "humidity": None, "heaters": []}
    with pytest.raises(ValueError):
        stream.validate(dict(BOARD, room_history=[room]))


async def test_room_and_energy_limits(monkeypatch):
    room = {"id": "r1", "temp": "production", "humidity": None, "heaters": []}
    manifest = dict(BOARD, room_history=[room, dict(room, id="r2")])
    stream.validate(manifest)
    ws = AsyncMock()
    s = stream.Stream(
        ws, None, "", None, manifest, False, {"messages": 0, "bytes": 0}, lambda: True
    )
    s.ha = AsyncMock()
    s.stats["online"] = True
    s.states = {"sensor.counter": {}, "sensor.pv": {}}
    end = millis("2026-10-25T02:25:00+01:00")
    monkeypatch.setattr(stream.time, "time_ns", lambda: end * 1000000)
    for i, k in enumerate(["r1", "energyPlot", "energyDay", "r2", "r1", "r2"], 1):
        await s.request_room({"id": k, "t": "history", "seq": i}, 1)
        assert len(s.periods) <= 3
    assert {q.request["id"] for q in s.periods.values()} == {
        "r2",
        "energyDay",
        "energyPlot",
    }
    assert s.ha.send_json.await_count == 6
    await s.request_room({"id": "energyDay", "t": "history", "seq": 7}, 1)
    assert json.loads(ws.send_str.await_args.args[0])["error"] == "busy"
    assert s.ha.send_json.await_count == 6
    await s.request_room({"id": "energyDay", "t": "history", "seq": 8}, 8)
    await s.room_result({"success": False, "id": s.serial})
    assert json.loads(ws.send_str.await_args.args[0])["error"] == "unavailable"
