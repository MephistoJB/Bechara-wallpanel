"""Append-only diagnostics from an opted-in, authenticated dashboard stream."""

import json
import re
import sqlite3
from pathlib import Path

from aiohttp import web

from . import todos

SINK = web.ResponseKey("longpress", object)
SCRIPT = (Path(__file__).with_name("longpress.js")).read_bytes()
VERSION = "3.0.0"
FIELDS = {
    "t",
    "id",
    "area",
    "label",
    "element",
    "aliases",
    "value",
    "point",
    "events",
    "disabled",
    "moving",
}
SAFE = re.compile(
    r"(?:-?\d{1,8}(?:[.,]\d{1,5})?\s*(?:°C|°F|%|W|kW|kWh|V|A|km/h|hPa|lx|ppm)?|"
    r"on|off|open|closed|opening|closing|unknown|unavailable|playing|paused|idle|"
    r"heat|cool|auto|dry|fan_only|heat_cool|locked|unlocked|cloudy|sunny|rainy|"
    r"partlycloudy|clear-night|fog|snowy|windy|home|not_home|true|false)",
    re.IGNORECASE,
)
ATTRS = (
    "temperature",
    "current_temperature",
    "current_humidity",
    "current_position",
    "brightness",
    "volume_level",
    "is_volume_muted",
    "hvac_action",
)


def config(doc):
    value = doc.get("manifest", {}).get("longpress")
    if isinstance(value, dict) and value.get("enabled") is True:
        duration = value.get("duration", 2000)
        if type(duration) is int and 1500 <= duration <= 5000:
            return duration, value.get("history", True) is True
    return None


def inject(data, doc):
    options = config(doc)
    if not options:
        return data
    # Only bounded integer and boolean literals enter this script.
    args = json.dumps(options).encode()
    return data + b"\n<script>" + SCRIPT + b".apply(null," + args + b")</script>"


def safe(value):
    text = str(value).strip()
    return text if SAFE.fullmatch(text) else ""


def describe(rows, states, aliases):
    lines = []
    for alias in aliases:
        row = rows.get(alias)
        if not row:
            continue
        entity = row["entity"]
        state = states.get(entity, {})
        values = []
        if entity.split(".")[0] not in (
            "input_text",
            "text",
            "alarm_control_panel",
            "person",
            "device_tracker",
        ):
            value = safe(state.get("s"))
            if value:
                values.append(value)
            for attr in row.get("attributes", []):
                if attr in ATTRS and (v := safe(state.get("a", {}).get(attr))):
                    values.append(attr + "=" + v)
        lines.append(
            f"{alias} → {entity}" + (" · " + ", ".join(values) if values else "")
        )
    return lines


def diagnostics(request, doc, states, stats):
    check = todos.check
    check(
        request.keys() - {"trail"} == FIELDS
        and re.fullmatch("h[a-f0-9]{32}", request["id"])
    )
    label = todos.clean(request["label"], 100)
    area = todos.clean(request["area"], 80) or "Dashboard"
    element = todos.clean(request["element"], 100)
    check(label and element)
    check(type(request["disabled"]) is bool and type(request["moving"]) is bool)
    point = request["point"]
    check(
        isinstance(point, list)
        and len(point) == 4
        and all(type(n) is int and 0 <= n <= 32768 for n in point)
    )
    aliases = request["aliases"]
    check(
        isinstance(aliases, list)
        and len(aliases) <= 32
        and all(
            isinstance(a, str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,62}", a)
            for a in aliases
        )
    )
    manifest = doc["manifest"]
    rows = {r["alias"]: r for r in manifest.get("entities", []) if r.get("read")}
    groups = {g["alias"]: g["sources"] for g in manifest.get("aggregates", [])}
    sources = dict.fromkeys(k for a in aliases for k in groups.get(a, [a]))
    duration, history = config(doc)
    lines = [f"Langdruck · {duration} ms · {area}", f"GUI · {label} · {element}"]
    if request["disabled"]:
        lines.append("Bedienelement deaktiviert")
    if request["moving"]:
        lines.append("Animation aktiv")
    value = safe(todos.clean(request["value"], 42))
    if value:
        lines.append("Anzeige · " + value)
    x, y, w, h = point
    lines.append(f"Position {x}/{y} · Ansicht {w} × {h} CSS-Pixel")
    agent = stats.get("agent", "")
    device = re.findall(
        r"\b(?:Android [0-9.]+|KF[A-Z0-9]{3,12}|Chrome/[0-9.]+|Fully(?:Kiosk)?(?:/[\d.]+)?|wv)\b",
        agent,
        re.IGNORECASE,
    )
    lines.append(f"Wallpanel {VERSION} · HA online · " + " · ".join(device[:6]))
    events = request["events"]
    check(isinstance(events, list) and len(events) <= 5)
    if history:
        for entry in events:
            check(
                isinstance(entry, str)
                and re.fullmatch(
                    r"\d{2}:\d{2}:\d{2} (?:Aktion|Antwort|Fehler|Medien|Tipp) [a-zA-Z0-9_.:-]{1,90}",
                    entry,
                )
            )
            lines.append(entry)
    if aliases:
        lines.append("Aliase · " + ", ".join(aliases))
    lines.extend(
        describe(rows, states, sources) or ["Keine lesbare Einzelentität zugeordnet"]
    )
    details = "\n".join(lines)
    if len(details) > 4000:
        details = details[:3960] + "\n… weitere Einträge gekürzt"
    return {
        "title": (area + " – " + label)[:160],
        "area": area,
        "details": details,
        "priority": "normal",
        "nonce": request["id"][1:],
    }


def reference(store, doc, request):
    report = doc.get("build") or {}
    trail = request.get("trail", [])
    todos.check(
        isinstance(trail, list)
        and len(trail) <= 6
        and all(
            isinstance(t, str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,62}", t)
            for t in trail
        )
    )
    index = report.get("elements", {})
    instance = next(
        (index[k] for k in [*trail, request["element"]] if index.get(k)), None
    )
    owner = next(
        (x for x in report.get("instances", []) if x["instance"] == instance), None
    )
    if not owner:
        return ""
    name = owner["id"]
    others = [
        k
        for k, d in store.boards().items()
        if k != doc["manifest"]["id"]
        and name in (d.get("build") or {}).get("versions", {})
    ]
    rows = [
        f"Komponente {name}@{owner['version']} · Instanz {instance} · Build {report['digest'][:12]}"
    ]
    if owner.get("variant"):
        rows.append("Variante " + owner["variant"])
    for label, items in (
        ("Bindungen", owner["bindings"]),
        ("Aktionen", owner["actions"]),
        ("Weitere Anzeigen", others),
    ):
        if items:
            rows.append(label + " · " + ", ".join(items[:12]))
    return "\n".join(rows)[:1200]


def append(store, doc, request, states, stats):
    """No client-supplied dashboard, priority, nonce reuse across boards or admin operations."""
    key = doc["manifest"]["id"]
    if not config(doc) or store.docs.get(key) is not doc or not stats["online"]:
        return {"error": "offline"}
    try:
        entry = diagnostics(request, doc, states, stats)
        hint = reference(store, doc, request)
        if hint:
            entry["details"] = (hint + "\n" + entry["details"])[:4000]
        response = todos.save(store.db, key, doc, entry, nonce=entry["nonce"])
        if response.status in (200, 201):
            return {"number": json.loads(response.body)["id"]}
        return {"error": "limit" if response.status == 429 else "conflict"}
    except (ValueError, TypeError, KeyError, sqlite3.Error, UnicodeError):
        return {"error": "invalid"}
