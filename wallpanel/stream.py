"""Private per-client HA subscription, projection and closed action protocol."""

import asyncio
import hashlib
import io
import json
import math
import re
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import ClientError, WSMsgType, web
from PIL import Image

NAME = re.compile(r"[a-zA-Z][A-Za-z0-9_-]{0,62}")
ENTITY = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")
ATTR = re.compile(r"[a-zA-Z][A-Za-z0-9_]{0,63}")
PRIVATE = re.compile(
    "token|secret|password|credential|entity_picture|access_key|api_key|url|media_content_id",
    re.IGNORECASE,
)
SWITCH = {"toggle": {}, "turn_on": {}, "turn_off": {}}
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


def check(ok):
    if not ok:
        raise ValueError("Ungültige Entitäts-, Aggregat- oder Aktionsfreigabe")


def identifier(value, pattern=NAME):
    return (
        isinstance(value, str)
        and pattern.fullmatch(value)
        and value not in ("prototype", "constructor")
    )


def validate(manifest):
    try:
        ZoneInfo(manifest.get("timezone", "Europe/Berlin"))
        aliases, readable, actions = set(), set(), set()
        rows = manifest.get("entities", [])
        check(isinstance(rows, list) and len(rows) <= 256)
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
            if row.get("read"):
                readable.add(alias)
            mode = row.get("transform", "raw")
            check(mode in TRANSFORMS)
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
            allowed = SERVICES.get(entity.split(".")[0], {})
            check(isinstance(row.get("actions", []), list))
            for action in row.get("actions", []):
                key = action["id"]
                check(identifier(key) and key not in actions and row.get("control"))
                actions.add(key)
                service = action["service"]
                check(service in allowed)
                params = action.get("params", {})
                check(isinstance(params, dict))
                limits = allowed[service]
                check(
                    params.keys() == limits.keys()
                    or (service == "turn_on" and not params)
                )
                for field, bounds in params.items():
                    check(
                        isinstance(bounds, list)
                        and len(bounds) == 2
                        and all(map(numeric, bounds))
                    )
                    check(
                        limits[field][0] <= bounds[0] <= bounds[1] <= limits[field][1]
                    )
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


def command(message, actions):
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
    for name, value in params.items():
        check(numeric(value) and limits[name][0] <= value <= limits[name][1])
        if name in ("brightness", "position"):
            check(type(value) is int)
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
    if value in ("unknown", "unavailable", None):
        return None
    mode = row.get("transform", "raw")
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


def thumbnail(data):
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
        if img.width * img.height > 12000000:
            raise ValueError
        img.thumbnail((320, 320))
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


def patch(states, event, entities):
    for entity in event.get("r", []):
        states.pop(entity, None)
    for entity, data in event.get("a", {}).items():
        if entity in entities:
            states[entity] = {"s": data.get("s"), "a": data.get("a", {})}
    for entity, delta in event.get("c", {}).items():
        if entity not in states:
            continue
        additions = delta.get("+", {})
        if "s" in additions:
            states[entity]["s"] = additions["s"]
        attrs = states[entity]["a"]
        attrs.update(additions.get("a", {}))
        for name in delta.get("-", {}).get("a", []):
            attrs.pop(name, None)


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
        self.actions = {
            a["id"]: (row["entity"], a)
            for row in manifest.get("entities", [])
            if control and row.get("control")
            for a in row.get("actions", [])
        }
        self.entities = {r["entity"] for r in self.rows}
        self.clock = CLOCK in self.entities
        self.entities.discard(CLOCK)
        self.pending = {}
        self.serial = 1
        self.ha = None
        self.delay = 1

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
                payload = command(request, self.actions)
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
        for group in self.groups:
            result[group["alias"]] = aggregate(
                group["op"], [raw[k] for k in group["sources"]]
            )
        return result

    async def connected(self, ha):
        self.states, self.histories = {}, {}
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
        self.delay = 1
        pending = {}
        flush = None
        minute = int(time.time() / 60)
        while self.valid() and not self.ws.closed:
            # One deadline for idle clock boundaries, outstanding commands and burst coalescing.
            now = time.monotonic()
            deadlines = [d for _, d in self.pending.values()]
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
            if msg is not None:
                if msg.type != WSMsgType.TEXT:
                    return
                reply = msg.json()
                if reply["type"] == "result" and reply["id"] in self.pending:
                    key, _ = self.pending.pop(reply["id"])
                    await self.ack(key, None if reply.get("success") else "failed")
                if reply["type"] == "event" and reply["id"] == 1:
                    patch(self.states, reply["event"], self.entities)
            for serial, (key, end) in list(self.pending.items()):
                if time.monotonic() >= end:
                    self.pending.pop(serial)
                    await self.ack(key, "timeout")
            if msg is not None or (self.clock and int(time.time() / 60) != minute):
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
        if not ws.closed:
            await ws.close()
    return ws
