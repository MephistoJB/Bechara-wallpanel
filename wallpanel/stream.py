"""Private per-client HA subscription, projection and closed action protocol."""

import asyncio
import hashlib
import io
import json
import math
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

from aiohttp import ClientError, WSMsgType, web
from PIL import Image

from . import alarm, longpress, media, notifications
from .energy_history import Energy
from .room_history import Room

MEDIA = web.ResponseKey("media", media.Media)
NAME = re.compile(r"[a-zA-Z][A-Za-z0-9_-]{0,62}")
ENTITY = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")
ATTR = re.compile(r"[a-zA-Z][A-Za-z0-9_]{0,63}")
PRIVATE = re.compile(
    "token|secret|password|credential|entity_picture|access_key|api_key|url|media_content_id",
    re.IGNORECASE,
)
SWITCH = {"toggle": {}, "turn_on": {}, "turn_off": {}}
OVEN_START = "set_program_and_options"
OVEN_LIMITS = {
    "cooking_oven_option_setpoint_temperature": (30, 275, 5),
    "b_s_h_common_option_duration": (300, 10800, 300),
}
SERVICES = {
    "light": {**SWITCH, "turn_on": {"brightness": (0, 255)}},
    "switch": SWITCH,
    "input_boolean": SWITCH,
    "fan": SWITCH,
    "media_player": {
        "media_play_pause": {},
        "media_play": {},
        "media_pause": {},
        "media_next_track": {},
        "media_previous_track": {},
        "volume_up": {},
        "volume_down": {},
        "volume_set": {"volume_level": (0, 1)},
    },
    "cover": {
        "open_cover": {},
        "close_cover": {},
        "stop_cover": {},
        "set_cover_position": {"position": (0, 100)},
    },
    "climate": {"set_temperature": {"temperature": (5, 35)}},
    "button": {"press": {}},
    "number": {"set_value": {"value": None}},
    "select": {
        "select_option": {"option": None},
        OVEN_START: {"program": None, **OVEN_LIMITS},
    },
}
WEATHER = dict(
    sunny="Sonnig",
    cloudy="Bewölkt",
    rainy="Regen",
    pouring="Starkregen",
    partlycloudy="Heiter bis wolkig",
    fog="Nebel",
    snowy="Schnee",
    hail="Hagel",
    lightning="Gewitter",
    windy="Windig",
    exceptional="Unwetter",
    **{
        "snowy-rainy": "Schneeregen",
        "windy-variant": "Windig",
        "lightning-rainy": "Gewitterregen",
        "clear-night": "Klar",
    },
)
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
CLOCK = "wallpanel.clock"
TRANSFORMS = (
    "raw",
    "available",
    "changed",
    notifications.MODE,
    "number",
    "temperature",
    "date",
    "time",
    "weather",
    "calendar",
    "media",
    "history",
)


def numeric(value):
    return type(value) in (float, int) and abs(value) < 1e100 and math.isfinite(value)


def valid_options(options):
    return (
        isinstance(options, list)
        and 1 <= len(options) <= 64
        and all(
            isinstance(v, str)
            and 1 <= len(v) <= 128
            and v == v.strip()
            and v.isprintable()
            for v in options
        )
        and len(set(options)) == len(options)
    )


def on_grid(value, low, high, step):
    # Compare decimal values exactly, including fractional and negative ranges.
    if not all(map(numeric, (value, low, high, step))):
        return False
    if not low <= value <= high or step <= 0:
        return False
    return not (Fraction(str(value)) - Fraction(str(low))) % Fraction(str(step))


def check(ok):
    if not ok:
        raise ValueError("Ungültige Entitäts-, Aggregat- oder Aktionsfreigabe")


def identifier(value, pattern=NAME):
    return (
        isinstance(value, str)
        and pattern.fullmatch(value)
        and value not in ("prototype", "constructor")
    )


def room_sources(manifest):
    """Resolve the opt-in room allowlist. Clients cannot supply source IDs."""
    entries = manifest.get("room_history", [])
    check(isinstance(entries, list) and len(entries) <= 64)
    if not entries:
        return {}
    rows = {r["alias"]: r for r in manifest["entities"] if r.get("read")}

    def source(alias, attr):
        heater = attr == "hvac_action"
        if alias is None and not heater:
            return None
        row = rows[alias]
        entity = row["entity"]
        if entity.startswith("climate."):
            check(attr in row.get("attributes", []))
        else:
            check(entity.startswith("binary_sensor." if heater else "sensor."))
        return entity

    rooms = {}
    for entry in entries:
        check(
            isinstance(entry, dict)
            and entry.keys() == {"id", "temp", "humidity", "heaters"}
        )
        key, heaters = entry["id"], entry["heaters"]
        check(identifier(key) and key not in rooms)
        check(isinstance(heaters, list) and len(heaters) <= 8)
        devices = tuple(source(h, "hvac_action") for h in heaters)
        check(len(set(devices)) == len(devices))
        rooms[key] = Room(
            source(entry["temp"], "current_temperature"),
            source(entry["humidity"], "current_humidity"),
            devices,
        )
    return rooms


def history_sources(manifest):
    sources = room_sources(manifest)
    config = manifest.get("energy_history", {})
    check(isinstance(config, dict) and config.keys() <= {"day", "plot"})
    if not config:
        return sources
    zone = ZoneInfo(manifest.get("timezone", "Europe/Berlin"))
    rows = {r["alias"]: r["entity"] for r in manifest["entities"] if r.get("read")}
    for mode, series in config.items():
        name = "energyDay" if mode == "day" else "energyPlot"
        check(name not in sources and isinstance(series, dict))
        check(1 <= len(series) <= (128 if mode == "day" else 4))
        resolved = {}
        for key, pair in series.items():
            check(identifier(key) and len(key) <= 24)
            check(isinstance(pair, list) and len(pair) == 2)
            alias, factor = pair
            check(identifier(alias) and rows.get(alias, "").startswith("sensor."))
            check(type(factor) is int and factor in (1, 1000, 1000000))
            resolved[key] = (rows[alias], factor)
        check(len({entity for entity, _ in resolved.values()}) == len(resolved))
        sources[name] = Energy(mode, resolved, zone)
    return sources


def validate(manifest):
    try:
        ZoneInfo(manifest.get("timezone", "Europe/Berlin"))
        aliases, readable, actions = set(), set(), set()
        inbox_alias = None
        rows = manifest.get("entities", [])
        check(isinstance(rows, list) and len(rows) <= 384)
        for row in rows:
            alias, entity = row["alias"], row["entity"]
            check(
                identifier(alias)
                and alias not in aliases
                and identifier(entity, ENTITY)
                and len(entity) <= 255
            )
            aliases.add(alias)
            check(
                type(row.get("read", False)) is bool
                and type(row.get("control", False)) is bool
            )
            if row.get("read") and row.get("transform") not in (
                "changed",
                "available",
                notifications.MODE,
            ):
                readable.add(alias)
            mode = row.get("transform", "raw")
            check(mode in TRANSFORMS or mode in FEEDS)
            check(type(row.get("digits", 1)) is int and 0 <= row.get("digits", 1) <= 4)
            attrs = row.get("attributes", [])
            check(isinstance(attrs, list) and len(attrs) <= 32)
            for attr in attrs:
                check(
                    identifier(attr, ATTR)
                    and not PRIVATE.search(attr)
                    and attr != "state"
                )
                if attr == "cover_version":
                    check(entity.startswith("media_player.") and mode == "media")
            if entity == CLOCK:
                check(mode in ("date", "time") and not attrs and not row.get("control"))
            if mode == "history":
                check(not attrs and entity.startswith("sensor."))
            if mode == "available":
                check(row.get("read") and not attrs)
            if mode == "changed":
                check(row.get("read") and not row.get("control") and not attrs)
            if (
                mode == notifications.MODE
                or entity == notifications.ENTITY
                or "dismiss" in row
            ):
                check(
                    inbox_alias is None
                    and entity == notifications.ENTITY
                    and mode == notifications.MODE
                    and row.get("read")
                    and row.get("control", False) is row.get("dismiss", False)
                    and not attrs
                )
                inbox_alias = alias
            if mode in FEEDS:
                check(entity.startswith(FEEDS[mode].domain + ".") and row.get("read"))
                check(not attrs and not row.get("control"))
            if "alarm" in row:
                check(alarm.valid_row(row))
            allowed = SERVICES.get(entity.split(".")[0], {})
            check(isinstance(row.get("actions", []), list))
            for action in row.get("actions", []):
                key = action["id"]
                check(identifier(key) and key not in actions and row.get("control"))
                actions.add(key)
                service = action["service"]
                check(service in allowed)
                if service == OVEN_START:
                    check(
                        row.get("read")
                        and action.keys() == {"id", "service", "device_id", "params"}
                        and re.fullmatch("[a-f0-9]{32}", action["device_id"])
                    )
                if service == "press":
                    check(row.get("read"))
                params = action.get("params", {})
                check(isinstance(params, dict))
                limits = allowed[service]
                check(
                    params.keys() == limits.keys()
                    or (service == "turn_on" and not params)
                )
                for field, bounds in params.items():
                    if field == "program":
                        check(
                            valid_options(bounds)
                            and all(
                                re.fullmatch("cooking_oven_program_heating_mode_[a-z0-9_]+", v)
                                for v in bounds
                            )
                        )
                        continue
                    if field in OVEN_LIMITS:
                        low, high, step = OVEN_LIMITS[field]
                        check(
                            isinstance(bounds, list)
                            and len(bounds) == 3
                            and all(type(n) is int and n % step == 0 for n in bounds)
                            and low <= bounds[0] <= bounds[1] <= high
                            and on_grid(bounds[1], *bounds)
                        )
                        continue
                    if field == "option":
                        check(row.get("read") and valid_options(bounds))
                        continue
                    if field == "value":
                        check(
                            row.get("read")
                            and isinstance(bounds, list)
                            and len(bounds) == 3
                            and on_grid(bounds[1], *bounds)
                        )
                        continue
                    check(
                        isinstance(bounds, list)
                        and len(bounds) == 2
                        and all(map(numeric, bounds))
                    )
                    check(
                        limits[field][0] <= bounds[0] <= bounds[1] <= limits[field][1]
                    )
        check(inbox_alias not in actions)
        history_sources(manifest)
        media.validate(manifest)
        groups = manifest.get("aggregates", [])
        check(isinstance(groups, list) and len(groups) <= 64)
        for group in groups:
            key, sources = group["alias"], group["sources"]
            check(
                identifier(key)
                and key not in aliases
                and group["op"] in ("sum", "any", "count", "mean")
            )
            check(
                isinstance(sources, list)
                and sources
                and len(set(sources)) == len(sources)
                and set(sources) <= readable
            )
            aliases.add(key)
    except (AttributeError, TypeError, KeyError, OSError) as exc:
        raise ValueError("Ungültiges Manifest") from exc


def command(message, actions, states=None):
    key = message["id"]
    check(
        identifier(key)
        and message["t"] == "action"
        and set(message) <= {"t", "id", "p"}
    )
    entity, action = actions[key]
    params = message.get("p", {})
    limits = action.get("params", {})
    check(isinstance(params, dict) and params.keys() == limits.keys())
    if action["service"] == "press":
        # A button with no previous press can legitimately have state "unknown".
        check((states or {}).get(entity, {}).get("s") not in (None, "unavailable"))
    for name, value in params.items():
        if name in OVEN_LIMITS:
            check(type(value) is int and on_grid(value, *limits[name]))
            continue
        if name in ("option", "value", "program"):
            item = (states or {}).get(entity, {})
            check(item.get("s") not in (None, "unavailable"))
            # An unselected select may still expose its valid live options.
            if name == "value":
                check(item.get("s") != "unknown")
            attrs = item.get("a", {})
            if name in ("option", "program"):
                check(
                    isinstance(value, str)
                    and value in limits[name]
                    and isinstance(attrs.get("options"), list)
                    and value in attrs["options"]
                )
            else:
                check(on_grid(value, *limits[name]))
                check(
                    on_grid(
                        value, attrs.get("min"), attrs.get("max"), attrs.get("step")
                    )
                )
            continue
        check(numeric(value) and limits[name][0] <= value <= limits[name][1])
        if name in ("brightness", "position"):
            check(type(value) is int)
    if action["service"] == OVEN_START:
        # HA expects device_id in service_data. Neither the device nor the
        # affected program scope may be supplied by the sandbox.
        return {
            "type": "call_service",
            "domain": "home_connect",
            "service": OVEN_START,
            "service_data": {
                "device_id": action["device_id"],
                "affects_to": "active_program",
                **params,
            },
        }
    return {
        "type": "call_service",
        "domain": entity.split(".")[0],
        "service": action["service"],
        "target": {"entity_id": entity},
        "service_data": params,
    }


def scalar(value):
    if isinstance(value, str):
        if len(value) > 2048 or re.search(
            r"(?i)(?:token|authSig|api_key)=|^Bearer |^eyJ[\w-]+\.", value
        ):
            return None
        return value
    return value if type(value) is bool or numeric(value) else None


def number(value):
    try:
        n = float(value)
        return n if numeric(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def version(attrs):
    picture = attrs.get("entity_picture")
    if not picture:
        return None
    return hashlib.sha256(str(picture).encode()).hexdigest()[:20]


def project(row, item, zone):
    value = scalar(item.get("s"))
    mode = row.get("transform", "raw")
    if mode == "available":
        # A button may have no last press ("unknown") and still be usable.
        return value not in (None, "unavailable")
    if value in ("unknown", "unavailable", None):
        return None
    if mode == "changed":
        stamp = item.get("lc")
        return (
            round(stamp * 1000)
            if numeric(stamp) and 0 <= stamp < 253402300800
            else None
        )
    if mode in ("temperature", "number"):
        n = number(value)
        if n is None:
            return None
        value = f"{n:.{row.get('digits', 1)}f}".replace(".", ",")
        if mode == "temperature":
            unit = item.get("a", {}).get("unit_of_measurement")
            value += " " + (unit if unit in ("°F", "K") else "°C")
    if mode in ("date", "time"):
        try:
            if mode == "time" and re.fullmatch(r"\d\d:\d\d(:\d\d)?", value):
                value = value[:5]
            else:
                dt = datetime.fromisoformat(value)
                if dt.tzinfo:
                    dt = dt.astimezone(zone)
                value = (
                    dt.strftime("%H:%M")
                    if mode == "time"
                    else f"{DAYS[dt.weekday()]}, {dt.day}. {MONTHS[dt.month - 1]}"
                )
        except (ValueError, TypeError, OverflowError):
            return None
    if mode == "weather":
        value = WEATHER.get(value, value)
    if mode in ("media", "calendar", "weather") or row.get("attributes"):
        attrs = item.get("a", {})
        result = {"state": value}
        for name in row.get("attributes", []):
            result[name] = (
                version(attrs) if name == "cover_version" else scalar(attrs.get(name))
            )
        return result
    return value


def aggregate(op, values):
    if op in ("any", "count"):
        count = values.count("on")
        if op == "any" and count:
            return "on"
        if count + values.count("off") != len(values):
            return None
        return "off" if op == "any" else count
    numbers = list(map(number, values))
    if None in numbers:
        return None
    total = sum(numbers)
    return round(total if op == "sum" else total / len(values), 4)


async def fetch(http, url, session, limit):
    async with http.get(
        url,
        headers={"Authorization": "Bearer " + session["access_token"]},
        allow_redirects=False,
        timeout=8,
    ) as response:
        if response.status != 200:
            raise ValueError
        data = bytearray()
        async for part in response.content.iter_chunked(65536):
            if len(data) + len(part) > limit:
                raise ValueError
            data.extend(part)
        return bytes(data)


thumbnails = {}


def thumbnail(data, edge=320):
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
        if img.width * img.height > 12000000:
            raise ValueError
        img.thumbnail((edge, edge))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=82)
        return out.getvalue()


async def cover(http, ha_url, session, manifest, alias):
    row = next(
        (
            r
            for r in manifest.get("entities", [])
            if r["alias"] == alias
            and r.get("read")
            and r.get("transform") == "media"
            and "cover_version" in r.get("attributes", [])
        ),
        None,
    )
    if (
        not row
        or not row["entity"].startswith("media_player.")
        or not identifier(row["entity"], ENTITY)
    ):
        raise web.HTTPNotFound()
    entity = row["entity"]
    try:
        # The proxy alone authenticates but does not check entity read permission.
        data = await fetch(http, ha_url + "/api/states/" + entity, session, 256000)
        current = version(json.loads(data)["attributes"])
        if not current:
            raise ValueError
        key = (ha_url, entity, current)
        if key in thumbnails:
            return thumbnails[key]
        body = await fetch(
            http, ha_url + "/api/media_player_proxy/" + entity, session, 5000000
        )
        jpeg = await asyncio.to_thread(thumbnail, body)
        if len(thumbnails) >= 32:
            thumbnails.pop(next(iter(thumbnails)))
        thumbnails[key] = jpeg
        return jpeg
    except (
        ClientError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        Image.DecompressionBombError,
    ):
        raise web.HTTPNotFound() from None


async def history(http, ha_url, session, entity):
    # Only requested once per subscription, after HA granted read access.
    url = f"{ha_url}/api/history/period?filter_entity_id={entity}&no_attributes&minimal_response"
    values = deque(maxlen=32)
    try:
        rows = json.loads(await fetch(http, url, session, 1048576))
        if rows and rows[0] and rows[0][0]["entity_id"] == entity:
            for record in rows[0][-32:]:
                n = number(record["state"])
                if n is not None:
                    values.append(n)
    except (
        ClientError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        IndexError,
    ):
        pass
    return values


def daily_items(event):
    """Retain only the fields needed for local rollover until the next push."""
    if not isinstance(event, dict) or event.get("type") != "daily":
        return []
    items = event.get("forecast")
    if not isinstance(items, list):
        return []
    fields = ("datetime", "condition", "temperature", "templow")
    return [
        {key: scalar(row.get(key)) for key in fields}
        for row in items[:16]
        if isinstance(row, dict)
    ]


def project_forecast(items, today, zone):
    """Keep local calendar slots fixed even if the provider skips a day."""
    if not isinstance(items, list):
        return None
    days = {"day1": None, "day2": None, "day3": None}
    for item in items[:16]:
        if not isinstance(item, dict):
            continue
        when, condition = item.get("datetime"), item.get("condition")
        high, low = item.get("temperature"), item.get("templow")
        if not (
            isinstance(when, str)
            and isinstance(condition, str)
            and condition in WEATHER
            and numeric(high)
            and numeric(low)
        ):
            continue
        try:
            dt = datetime.fromisoformat(when)
            day = (dt.astimezone(zone) if dt.tzinfo else dt).date()
        except (ValueError, OverflowError):
            continue
        offset = (day - today).days
        if 1 <= offset <= 3:
            label = f"{DAYS[day.weekday()][:2]} {day.day}."
            days[f"day{offset}"] = f"{label}|{condition}|{round(high)}|{round(low)}"
    if not any(days.values()):
        return None
    return {"state": f"{today.day}. {MONTHS[today.month - 1]}", **days}


FORECAST_NUMBERS = (
    "temperature",
    "templow",
    "apparent_temperature",
    "wind_speed",
    "wind_gust_speed",
    "wind_bearing",
    "humidity",
    "pressure",
    "precipitation",
    "precipitation_probability",
)


def forecast_rows(event, kind):
    """Keep only HA weather fields and unambiguous instants, ordered in UTC."""
    if not isinstance(event, dict) or event.get("type") != kind:
        return []
    items = event.get("forecast")
    if not isinstance(items, list):
        return []
    rows = {}
    for item in items[: 48 if kind == "hourly" else 16]:
        stamp = item.get("datetime") if isinstance(item, dict) else None
        if not isinstance(stamp, str) or len(stamp) > 40:
            continue
        try:
            instant = datetime.fromisoformat(stamp)
            if not instant.tzinfo:
                continue
            instant = instant.astimezone(UTC)
        except (ValueError, OverflowError):
            continue
        if instant in rows:
            continue
        row = {k: item[k] for k in FORECAST_NUMBERS if numeric(item.get(k))}
        condition = item.get("condition")
        if isinstance(condition, str) and condition in WEATHER:
            row["condition"] = condition
        bearing = item.get("wind_bearing")
        if isinstance(bearing, str) and re.fullmatch(
            r"N|NNE|NE|ENE|E|ESE|SE|SSE|S|SSW|SW|WSW|W|WNW|NW|NNW",
            bearing,
            re.IGNORECASE | re.ASCII,
        ):
            row["wind_bearing"] = bearing.upper()
        if row:
            row["datetime"] = instant.isoformat().replace("+00:00", "Z")
            rows[instant] = row
    return sorted(rows.items())


def forecast_days(items, now):
    today = now.date()
    days = {}
    for instant, row in items:
        try:
            day = instant.astimezone(now.tzinfo).date()
        except OverflowError:
            continue
        if day >= today:
            days.setdefault(day, row)
            if len(days) == 7:
                break
    return {"forecast": list(days.values())} if days else None


def forecast_hours(items, now):
    # Compare in UTC so both occurrences of a repeated local hour survive.
    cutoff = now.astimezone(UTC)
    hours = [row for instant, row in items if instant > cutoff][:23]
    return {"forecast": hours} if hours else None


def open_tasks(event):
    """Discard identifiers, descriptions, URLs and closed items at the boundary."""
    if not isinstance(event, dict) or not isinstance(event.get("items"), list):
        return None
    titles = []
    for item in event["items"]:
        if not isinstance(item, dict) or item.get("status") != "needs_action":
            continue
        title = scalar(item.get("summary"))
        if isinstance(title, str) and title.strip():
            titles.append(title.strip()[:160])
            if len(titles) == 10:
                break
    return {"items": titles}


@dataclass(frozen=True, slots=True)
class Feed:
    domain: str
    command: dict
    decode: Callable
    # Only time-dependent projections retain decoded input for local rollover.
    calendar: Callable | None = None
    shared_with: str | None = None


# A transform selects a fixed read-only command and a bounded result schema.
# Neither a client nor an imported manifest can pass commands or arbitrary options.
DAILY_FORECAST = {"type": "weather/subscribe_forecast", "forecast_type": "daily"}
WEATHER_FEATURES = {"forecast": 1, "forecast_hourly": 2}
FEEDS = {
    "forecast": Feed(
        "weather",
        DAILY_FORECAST,
        daily_items,
        lambda items, now: project_forecast(items, now.date(), now.tzinfo),
    ),
    "forecast_daily": Feed(
        "weather",
        DAILY_FORECAST,
        lambda event: forecast_rows(event, "daily"),
        forecast_days,
        shared_with="forecast",
    ),
    "forecast_hourly": Feed(
        "weather",
        {"type": "weather/subscribe_forecast", "forecast_type": "hourly"},
        lambda event: forecast_rows(event, "hourly"),
        forecast_hours,
    ),
    "todo": Feed("todo", {"type": "todo/item/subscribe"}, open_tasks),
}


class Subscriptions:
    """One HA subscription per fixed command and authorized entity."""

    def __init__(self, rows, zone):
        self.sources = {}
        for row in rows:
            mode = row.get("transform")
            if mode in FEEDS:
                source = FEEDS[mode].shared_with or mode
                entity = row["entity"]
                self.sources.setdefault((source, entity), set()).add((mode, entity))
        self.zone = zone
        self.now = datetime.now(zone)
        self.hourly = any(k == "forecast_hourly" for k, _ in self.sources)
        self.active = {}
        self.denied = set()
        self.calendar = {}
        self.values = {}

    def forget(self, serial):
        source = self.active.pop(serial)
        for key in self.sources[source]:
            self.values.pop(key, None)
            self.calendar.pop(key, None)
        return source

    async def sync(self, stream, ha):
        # Wait for the state supplied by subscribe_entities in this user's session.
        eligible = set()
        for mode, entity in self.sources:
            item = stream.states.get(entity, {})
            if item.get("s") in (None, "unknown", "unavailable"):
                continue
            required = WEATHER_FEATURES.get(mode)
            features = item.get("a", {}).get("supported_features")
            if required and type(features) is int and not features & required:
                continue
            eligible.add((mode, entity))
        self.denied.intersection_update(eligible)
        for serial, key in list(self.active.items()):
            if key not in eligible:
                self.forget(serial)
                stream.serial += 1
                await ha.send_json(
                    {
                        "id": stream.serial,
                        "type": "unsubscribe_events",
                        "subscription": serial,
                    }
                )
        for key in sorted(eligible.difference(self.active.values(), self.denied)):
            mode, entity = key
            stream.serial += 1
            self.active[stream.serial] = key
            await ha.send_json(
                {"id": stream.serial, "entity_id": entity, **FEEDS[mode].command}
            )

    def receive(self, reply):
        serial = reply["id"]
        if reply["type"] == "result" and not reply.get("success"):
            self.denied.add(self.forget(serial))
            return True
        if reply["type"] != "event":
            return False
        for key in self.sources[self.active[serial]]:
            feed = FEEDS[key[0]]
            data = feed.decode(reply.get("event"))
            if feed.calendar:
                self.calendar[key] = data
                data = feed.calendar(data, datetime.now(self.zone))
            self.values[key] = data
        return True

    def rollover(self):
        if not self.calendar:
            return False
        now = datetime.now(self.zone)
        day_changed = self.now.date() != now.date()
        if not day_changed and (
            not self.hourly
            or int(now.timestamp() / 60) == int(self.now.timestamp() / 60)
        ):
            return False
        self.now = now
        changed = False
        for key, data in self.calendar.items():
            if day_changed or key[0] == "forecast_hourly":
                value = FEEDS[key[0]].calendar(data, now)
                if self.values[key] != value:
                    self.values[key] = value
                    changed = True
        return changed


def patch(states, event, entities):
    for entity in event.get("r", []):
        states.pop(entity, None)
    for entity, data in event.get("a", {}).items():
        if entity in entities:
            states[entity] = {
                "s": data.get("s"),
                "a": data.get("a", {}),
                "lc": data.get("lc"),
            }
    for entity, delta in event.get("c", {}).items():
        if entity not in states:
            continue
        additions = delta.get("+", {})
        if "lc" in additions or "s" in additions:
            states[entity]["lc"] = additions.get("lc")
        if "s" in additions:
            states[entity]["s"] = additions["s"]
        attrs = states[entity]["a"]
        attrs.update(additions.get("a", {}))
        for name in delta.get("-", {}).get("a", []):
            attrs.pop(name, None)


@dataclass(slots=True)
class PendingRoom:
    serial: int
    deadline: float
    request: dict
    end: int
    entities: list[str]


class Stream:
    def __init__(self, ws, http, ha_url, session, manifest, control, stats, valid):
        self.ws, self.http, self.url, self.session = (
            ws,
            http,
            ha_url.rstrip("/"),
            session,
        )
        self.stats, self.valid = stats, valid
        self.stats["online"] = False
        self.stats.setdefault("reconnects", 0)
        self.zone = ZoneInfo(manifest.get("timezone", "Europe/Berlin"))
        self.rows = [row for row in manifest.get("entities", []) if row.get("read")]
        self.groups = manifest.get("aggregates", [])
        self.rooms = history_sources(manifest)
        self.room_requests = deque(maxlen=6)
        self.periods = {}
        self.actions = {
            a["id"]: (row["entity"], a)
            for row in manifest.get("entities", [])
            if control and row.get("control")
            for a in row.get("actions", [])
        }
        self.entities = {r["entity"] for r in self.rows}
        panels = [row for row in self.rows if control and "alarm" in row]
        self.alarm = alarm.Alarm(self, panels) if panels else None
        self.clock = CLOCK in self.entities
        self.entities.discard(CLOCK)
        self.notifications = notifications.ENTITY in self.entities
        self.dismiss_alias = next(
            (r["alias"] for r in self.rows if control and r.get("dismiss")),
            None,
        )
        self.entities.discard(notifications.ENTITY)
        self.inbox = None
        self.feeds = None
        self.pending = {}
        self.serial = 1
        self.ha = None
        self.delay = 1
        self.media = (
            media.Media(self, manifest, control) if "media" in manifest else None
        )
        if self.media:
            ws[MEDIA] = self.media

    async def send(self, **msg):
        if not self.valid():
            await self.ws.close(code=4403)
            return
        data = json.dumps(
            msg, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        await self.ws.send_str(data)
        self.stats["messages"] += 1
        self.stats["bytes"] += len(data.encode())
        self.stats["last"] = time.time()

    async def ack(self, key, error=None):
        if error:
            self.stats["errors"] += 1
            await self.send(t="ack", id=key, ok=False, error=error)
        else:
            await self.send(t="ack", id=key, ok=True)

    async def request_room(self, request, now):
        key, seq = request["id"], request.get("seq")
        check(request.keys() == {"t", "id", "seq"})
        check(type(seq) is int and 0 < seq <= 2147483647)
        if not self.valid():
            await self.ws.close(code=4403)
            return
        room = self.rooms.get(key)
        if not room:
            await self.send(**request, error="denied")
            return
        # At most one room, one day and one plot. Newer requests supersede
        # only their own kind, so opening the plot cannot discard today's totals.
        for serial, item in list(self.periods.items()):
            if item.request["id"] == key or (
                isinstance(room, Room)
                and isinstance(self.rooms[item.request["id"]], Room)
            ):
                self.periods.pop(serial)
        times = self.room_requests
        if not self.stats["online"] or (
            len(times) == times.maxlen and now - times[0] < 5
        ):
            await self.send(**request, error="busy")
            return
        end = time.time_ns() // 1_000_000
        query = room.query(end, self.states)
        if not query:
            await self.send(**request, **room.project({}, end))
            return
        times.append(now)
        self.serial += 1
        serial = self.serial
        self.periods[serial] = PendingRoom(
            serial,
            now + 15,
            request,
            end,
            query.get("statistic_ids") or query["entity_ids"],
        )
        try:
            await self.ha.send_json(dict(query, id=self.serial))
        except (ClientError, OSError):
            self.periods.pop(serial, None)
            await self.send(**request, error="offline")

    async def room_result(self, reply):
        pending = self.periods.pop(reply["id"])
        data = reply.get("result")
        if not reply.get("success") or not isinstance(data, dict):
            await self.send(**pending.request, error="unavailable")
            return
        room = self.rooms[pending.request["id"]]
        allowed = {
            e: data[e] for e in pending.entities if e in self.states and e in data
        }
        await self.send(**pending.request, **room.project(allowed, pending.end))

    async def client(self):
        arrivals = deque(maxlen=12)
        async for msg in self.ws:
            if msg.type != WSMsgType.TEXT or len(msg.data) > 2048:
                return
            now = time.monotonic()
            if len(arrivals) == 12 and now - arrivals[0] < 1:
                await self.ws.close(code=1008)
                return
            arrivals.append(now)
            key = None
            try:
                request = json.loads(msg.data)
                if isinstance(request, dict) and identifier(request.get("id")):
                    key = request["id"]
                    if request.get("t") == "hold":
                        if not self.valid():
                            await self.ws.close(code=4403)
                            return
                        sink = self.ws.get(longpress.SINK)
                        result = (
                            sink(request, getattr(self, "states", {}))
                            if sink
                            else {"error": "denied"}
                        )
                        await self.send(t="hold", id=key, **result)
                        continue
                    if self.alarm and request.get("t") in alarm.MESSAGES:
                        # Discard both the raw frame and any rejected code before
                        # waiting for the next message in this long-lived task.
                        del msg
                        try:
                            await self.alarm.dispatch(request)
                        finally:
                            request.clear()
                        continue
                    if self.media and request.get("t") == "media":
                        await self.media.dispatch(request)
                        continue
                    if request.get("t") == "history":
                        await self.request_room(request, now)
                        continue
                if key and request.get("t") == "dismiss" and self.inbox:
                    payload = self.inbox.dismiss(request)
                else:
                    payload = command(
                        request, self.actions, getattr(self, "states", None)
                    )
                if self.media and payload["domain"] == "media_player":
                    payload = self.media.main_command(payload)
            except (TypeError, KeyError, ValueError, RecursionError):
                await self.ack(key, "denied")
                continue
            if not self.valid():
                await self.ws.close(code=4403)
                return
            if not self.stats["online"] or len(self.pending) >= 8:
                await self.ack(key, "busy")
                continue
            self.serial += 1
            self.pending[self.serial] = (key, now + 15)
            try:
                await self.ha.send_json(dict(payload, id=self.serial))
            except (ClientError, OSError):
                if self.pending.pop(self.serial, None):
                    await self.ack(key, "offline")

    async def snapshot(self):
        result, raw = {}, {}
        if self.clock:
            self.states[CLOCK] = {"s": datetime.now(self.zone).isoformat()}
        for row in self.rows:
            key, entity = row["alias"], row["entity"]
            item = self.states.get(entity, {})
            raw[key] = item.get("s")
            if entity == notifications.ENTITY:
                result[key] = self.inbox.value if self.inbox else None
                continue
            if row.get("transform") in FEEDS:
                result[key] = self.feeds.values.get((row["transform"], entity))
                continue
            if row.get("transform") == "history" and item:
                if entity not in self.histories:
                    self.histories[entity] = await history(
                        self.http, self.url, self.session, entity
                    )
                records = self.histories[entity]
                n = number(raw[key])
                if n is not None and (not records or records[-1] != n):
                    records.append(n)
                result[key] = list(records) if n is not None else None
            else:
                result[key] = project(row, item, self.zone)
                if self.media and row.get("transform") == "media":
                    self.media.project(key, result[key])
        for group in self.groups:
            result[group["alias"]] = aggregate(
                group["op"], [raw[k] for k in group["sources"]]
            )
        return result

    async def connected(self, ha):
        self.states, self.histories = {}, {}
        # Closing the upstream socket cancels all remaining HA subscriptions.
        self.feeds = Subscriptions(self.rows, self.zone)
        self.inbox = (
            notifications.Inbox(self.dismiss_alias) if self.notifications else None
        )
        async with asyncio.timeout(15):
            check((await ha.receive_json())["type"] == "auth_required")
            await ha.send_json(
                {"type": "auth", "access_token": self.session["access_token"]}
            )
            auth = await ha.receive_json()
            if auth["type"] == "auth_invalid":
                await self.ws.close(code=4401)
                return
            check(auth["type"] == "auth_ok")
            if self.entities:
                await ha.send_json(
                    {
                        "id": 1,
                        "type": "subscribe_entities",
                        "entity_ids": sorted(self.entities),
                    }
                )
                check((await ha.receive_json()).get("success"))
                patch(self.states, (await ha.receive_json())["event"], self.entities)
        previous = await self.snapshot()
        self.ha = ha
        self.stats["online"] = True
        await self.send(t="init", s=previous, v=1)
        if self.alarm:
            await self.alarm.start()
        if self.feeds.sources:
            await self.feeds.sync(self, ha)
        if self.inbox:
            await self.inbox.start(self, ha)
        self.delay = 1
        pending = {}
        flush = None
        minute = int(time.time() / 60)
        while self.valid() and not self.ws.closed:
            # One deadline for idle clock boundaries, outstanding commands and burst coalescing.
            now = time.monotonic()
            deadlines = [d for _, d in self.pending.values()]
            if self.alarm:
                if self.alarm.prompt:
                    deadlines.append(self.alarm.prompt.deadline)
                if self.alarm.call:
                    deadlines.append(self.alarm.call.deadline)
            if self.periods:
                deadlines.extend(p.deadline for p in self.periods.values())
            if self.clock:
                deadlines.append(now + 60 - time.time() % 60)
            if flush:
                deadlines.append(flush)
            # Cap idle wait while a new client command can introduce a deadline.
            timeout = max(0.001, min(deadlines, default=now + 15) - now)
            try:
                msg = await ha.receive(timeout=min(timeout, 15))
            except TimeoutError:
                msg = None
            state_update = False
            if msg is not None:
                if msg.type != WSMsgType.TEXT:
                    return
                reply = msg.json()
                if reply["type"] == "result" and reply["id"] in self.pending:
                    key, _ = self.pending.pop(reply["id"])
                    await self.ack(key, None if reply.get("success") else "failed")
                elif reply["type"] == "result" and reply["id"] in self.periods:
                    await self.room_result(reply)
                elif reply.get("id") in self.feeds.active:
                    state_update = self.feeds.receive(reply)
                elif self.inbox and self.inbox.accepts(reply.get("id")):
                    state_update = await self.inbox.receive(reply, self, ha)
                elif (
                    self.alarm
                    and reply["type"] == "result"
                    and await self.alarm.reply(reply)
                ):
                    pass
                elif self.media and reply["type"] == "result":
                    self.media.reply(reply)
                if reply["type"] == "event" and reply["id"] == 1:
                    event = reply["event"]
                    patch(self.states, event, self.entities)
                    if self.alarm:
                        await self.alarm.changed()
                    if self.feeds.sources and any(
                        entity in event.get(section, ())
                        for _, entity in self.feeds.sources
                        for section in ("a", "c", "r")
                    ):
                        await self.feeds.sync(self, ha)
                    state_update = True
                    if self.media:
                        self.media.changed.set()
                        await self.media.sources.changed()
            if self.alarm:
                await self.alarm.expire()
            if self.feeds.rollover():
                state_update = True
            for serial, (key, end) in list(self.pending.items()):
                if time.monotonic() >= end:
                    self.pending.pop(serial)
                    await self.ack(key, "timeout")
            if self.periods:
                for serial, item in list(self.periods.items()):
                    if (
                        time.monotonic() >= item.deadline
                        and self.periods.pop(serial, None) is not None
                    ):
                        await self.send(**item.request, error="timeout")
            if state_update or (self.clock and int(time.time() / 60) != minute):
                minute = int(time.time() / 60)
                current = await self.snapshot()
                changed = {k: v for k, v in current.items() if v != previous[k]}
                previous = current
                # Preserve transitions of the same alias, e.g. a short contact pulse.
                if pending.keys() & changed.keys():
                    await self.send(t="state", s=pending)
                    pending = {}
                    flush = None
                if changed:
                    pending.update(changed)
                    flush = flush or time.monotonic() + 0.025
            if flush and time.monotonic() >= flush:
                await self.send(t="state", s=pending)
                pending = {}
                flush = None

    async def upstream(self):
        while self.valid() and not self.ws.closed:
            try:
                async with self.http.ws_connect(
                    self.url + "/api/websocket", heartbeat=30, max_msg_size=8388608
                ) as ha:
                    await self.connected(ha)
            except (
                ClientError,
                OSError,
                TimeoutError,
                KeyError,
                ValueError,
                TypeError,
            ):
                pass
            self.stats["online"] = False
            if self.inbox:
                self.inbox.invalidate()
            if self.alarm:
                self.alarm.reset()
            if self.media:
                await self.media.disconnect()
            self.periods.clear()
            if self.ws.closed or not self.valid():
                break
            await self.send(t="status", online=False)
            while self.pending:
                _, (key, _) = self.pending.popitem()
                await self.ack(key, "offline")
            await asyncio.sleep(self.delay)
            self.stats["reconnects"] += 1
            self.delay = min(self.delay * 2, 60)


async def serve(ws, http, ha_url, session, manifest, control, stats, valid):
    validate(manifest)
    stream = Stream(ws, http, ha_url, session, manifest, control, stats, valid)
    tasks = [
        asyncio.create_task(stream.upstream()),
        asyncio.create_task(stream.client()),
    ]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (ClientError, OSError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        stats["online"] = False
        if stream.media:
            await stream.media.disconnect()
            ws.pop(MEDIA, None)
        if not ws.closed:
            await ws.close()
    return ws
