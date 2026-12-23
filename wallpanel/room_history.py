"""One fixed-day HA recorder query. Expose only numeric samples and heating flags."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime

DAY = 86_400_000
MAX_POINTS = 4000


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def _reading(entity, item, kind):
    state = item.get("s")
    if not isinstance(state, str) or state in ("unknown", "unavailable", ""):
        return None
    attrs = item.get("a")
    if not isinstance(attrs, dict):
        attrs = {}
    if kind == "heat":
        if entity.startswith("binary_sensor."):
            return {"on": 1, "off": 0}.get(state)
        action = attrs.get("hvac_action")
        if action == "heating":
            return 1
        if action in ("idle", "off", "cooling", "drying", "fan", "defrosting"):
            return 0
        return None
    if entity.startswith("climate."):
        state = attrs.get(
            "current_temperature" if kind == "temp" else "current_humidity"
        )
    if type(state) not in (str, int, float):
        return None
    try:
        value = float(state)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(value) or abs(value) >= 1e100:
        return None
    if kind == "humidity" and not 0 <= value <= 100:
        return None
    return value


def _series(result, entity, kind, end):
    rows = result.get(entity)
    if not isinstance(rows, list) or len(rows) > MAX_POINTS:
        return []
    points = {}
    for item in rows:
        # In HA's compressed history lu changes even when only hvac_action changed.
        # Never backdate a change to lc (the last change of mode).
        stamp = item.get("lu") if isinstance(item, dict) else None
        if type(stamp) not in (int, float) or not 0 <= stamp < 1e11:
            return []
        at = max(end - DAY, round(stamp * 1000))
        if at <= end:
            points[at] = _reading(entity, item, kind)
    return sorted(points.items())


def _union(series):
    # Apply simultaneous transitions together so handovers have no off pulse.
    changes = {}
    for index, timeline in enumerate(series):
        for at, value in timeline:
            changes.setdefault(at, []).append((index, value))
    states = [None] * len(series)
    points = []
    for at in sorted(changes):
        for index, value in changes[at]:
            states[index] = value
        active = 1 if 1 in states else None if None in states else 0
        if not points or points[-1][1] != active:
            points.append((at, active))
            if len(points) > MAX_POINTS:
                return []
    return points


@dataclass(frozen=True)
class Room:
    temp: str | None
    humidity: str | None
    heaters: tuple[str, ...]

    def query(self, end, states):
        # Never send an empty filter or request entities outside the HA snapshot.
        allowed = {self.temp, self.humidity, *self.heaters} & states.keys()
        if not allowed:
            return None
        return {
            "type": "history/history_during_period",
            "entity_ids": sorted(allowed),
            "start_time": _iso(end - DAY),
            "end_time": _iso(end),
            "include_start_time_state": True,
            "significant_changes_only": False,
            "minimal_response": False,
            "no_attributes": False,
        }

    def project(self, result, end):
        return {
            "end": end,
            "temp": _series(result, self.temp, "temp", end),
            "humidity": _series(result, self.humidity, "humidity", end),
            "heat": _union([_series(result, h, "heat", end) for h in self.heaters]),
        }
