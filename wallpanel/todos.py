"""Per-dashboard issue inbox. Authenticated forms and opted-in long presses can append outside Ingress."""

import base64
import hashlib
import hmac
import html
import json
import re
import secrets
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import web

ROUTE = re.compile(r"api/([a-z][a-z0-9-]{0,47})/todos")
SCHEMA = """
CREATE TABLE todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board TEXT NOT NULL,
    revision INTEGER NOT NULL,
    dashboard_revision INTEGER NOT NULL,
    publication INTEGER,
    created INTEGER NOT NULL,
    updated INTEGER NOT NULL,
    status TEXT NOT NULL,
    nonce TEXT,
    submitted BLOB,
    content TEXT NOT NULL,
    UNIQUE(board,nonce)
)
"""
LIMIT = 300
REPORT_LIMIT = 10
STALE = "Stand geändert. Eigene Änderungen kopieren und neu laden."
FIELDS = {"title", "area", "details", "priority"}


class Invalid(ValueError):
    pass


def check(ok, message="Ungültige Eingabe."):
    if not ok:
        raise Invalid(message)


def clean(value, limit, multiline=False):
    check(isinstance(value, str))
    value = value.strip()
    check(len(value) <= limit, f"Maximal {limit} Zeichen pro Feld.")
    check(
        all(c.isprintable() or (multiline and c in "\r\n\t") for c in value),
        "Unzulässiges Steuerzeichen.",
    )
    return value


def content(entry, panel):
    title = clean(entry["title"], 160)
    check(title, "Bitte einen Titel eingeben.")
    check(entry["priority"] in ("normal", "high"))
    resolution = "" if panel else clean(entry["resolution"], 4000, True)
    if not panel and entry["status"] == "done":
        check(resolution, "Bitte die Lösung und ihre Prüfung dokumentieren.")
    return json.dumps(
        {
            "title": title,
            "area": clean(entry["area"], 100),
            "details": clean(entry["details"], 4000, True),
            "priority": entry["priority"],
            "resolution": resolution,
        },
        ensure_ascii=False,
    )


def counts(db):
    return dict(
        db.execute(
            "SELECT board,count(*) FROM todos WHERE status!='done' GROUP BY board"
        )
    )


def listing(db, key, doc, base, query):
    url = (
        f"{base}/dashboard/{key}/report"
        if base and doc["enabled"] and doc["live"]
        else ""
    )
    terms = clean(query.get("q", ""), 200).casefold().split()
    state = query.get("status", "all")
    check(state in ("all", "active", "open", "working", "done"))
    target = query.get("id")
    entries = []
    rows = db.execute(
        "SELECT id,revision,dashboard_revision,publication,created,updated,status,nonce IS NOT NULL,content "
        "FROM todos WHERE board=? ORDER BY id DESC",
        (key,),
    )
    for (
        number,
        revision,
        version,
        publication,
        created,
        updated,
        status,
        panel,
        raw,
    ) in rows:
        if target is not None and target != str(number):
            continue
        if state not in ("all", status) and not (
            state == "active" and status != "done"
        ):
            continue
        entry = json.loads(raw)
        if terms:
            label = {"open": "Offen", "working": "In Arbeit", "done": "Erledigt"}
            text = "\n".join(
                [
                    f"#{number}",
                    *entry.values(),
                    status,
                    label[status],
                    "Meldeformular" if panel else "Verwaltung",
                    "Hoch" if entry["priority"] == "high" else "Normal",
                ]
            ).casefold()
            if not all(word in text for word in terms):
                continue
        if query.get("summary") == "1":
            del entry["details"], entry["resolution"]
        entries.append(
            {
                **entry,
                "id": number,
                "revision": revision,
                "dashboard_revision": version,
                "publication": publication,
                "created": created,
                "updated": updated,
                "status": status,
                "source": "panel" if panel else "admin",
            }
        )
    return web.json_response(
        {
            "dashboard": key,
            "generation": doc.get("generation", 0),
            "report_url": url,
            "entries": entries,
        }
    )


def save(db, key, doc, payload, *, nonce=None):
    """Synchronous transaction with optimistic updates and retry-safe submissions."""
    panel = nonce is not None
    check(isinstance(payload, dict))
    if panel:
        check(set(payload) == FIELDS | {"nonce"})
        number = revision = 0
        op, status, entry = "save", "open", payload
    else:
        check(type(payload.get("generation")) is int)
        if payload["generation"] != doc.get("generation", 0):
            return web.json_response({"error": STALE}, status=409)
        op = payload.get("op")
        if op == "delete":
            check(set(payload) == {"op", "generation", "id", "revision"})
            entry = payload
        else:
            check(op == "save" and set(payload) == {"op", "generation", "entry"})
            entry = payload["entry"]
            check(
                isinstance(entry, dict)
                and set(entry) == FIELDS | {"id", "revision", "status", "resolution"}
            )
            status = entry["status"]
            check(status in ("open", "working", "done"))
        number, revision = entry["id"], entry["revision"]
        check(all(type(n) is int and 0 <= n < 2**53 for n in (number, revision)))
        check(bool(number) == bool(revision) and (number or op == "save"))

    now = int(time.time())
    with db:
        db.execute("BEGIN IMMEDIATE")
        if number:
            old = db.execute(
                "SELECT revision,content,status FROM todos WHERE board=? AND id=?",
                (key, number),
            ).fetchone()
            if not old or revision != old[0]:
                return web.json_response({"error": STALE}, status=409)
            if op == "delete":
                db.execute("DELETE FROM todos WHERE board=? AND id=?", (key, number))
                return web.json_response(
                    {"ok": True, "id": number, "revision": revision}
                )
            raw = content(entry, False)
            if (raw, status) != old[1:]:
                revision += 1
                db.execute(
                    "UPDATE todos SET status=?,content=?,revision=?,updated=? WHERE board=? AND id=?",
                    (status, raw, revision, now, key, number),
                )
        else:
            raw = content(entry, panel)
            submitted = hashlib.sha256(raw.encode()).digest() if panel else None
            if panel:
                saved = db.execute(
                    "SELECT id,submitted FROM todos WHERE board=? AND nonce=?",
                    (key, nonce),
                ).fetchone()
                if saved:
                    if saved[1] != submitted:
                        return web.json_response(
                            {
                                "error": f"To-do #{saved[0]} wurde bereits erfasst. Nachträgliche Änderungen wurden nicht gespeichert."
                            },
                            status=409,
                        )
                    return web.json_response({"ok": True, "id": saved[0]})
                recent = db.execute(
                    "SELECT count(*) FROM todos WHERE board=? AND nonce IS NOT NULL AND created>?",
                    (key, now - 300),
                ).fetchone()[0]
                if recent >= REPORT_LIMIT:
                    return web.json_response(
                        {
                            "error": "Zu viele Meldungen. Bitte in fünf Minuten erneut versuchen."
                        },
                        status=429,
                    )
            if (
                db.execute(
                    "SELECT count(*) FROM todos WHERE board=?", (key,)
                ).fetchone()[0]
                >= LIMIT
            ):
                return web.json_response(
                    {
                        "error": "Liste voll. Bitte erledigte To-dos in der Verwaltung löschen."
                    },
                    status=409,
                )
            revision = 1
            number = db.execute(
                "INSERT INTO todos(board,revision,dashboard_revision,publication,created,updated,status,nonce,submitted,content) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    revision,
                    doc["revision"],
                    doc.get("publication", 0) if doc.get("live") else None,
                    now,
                    now,
                    status,
                    nonce,
                    submitted,
                    raw,
                ),
            ).lastrowid
    if panel:
        return web.json_response({"ok": True, "id": number}, status=201)
    return web.json_response({"ok": True, "id": number, "revision": revision})


async def admin(request, store, key, base):
    try:
        if request.method == "POST":
            payload = await request.clone(client_max_size=96 * 1024).json()
        doc = store.boards().get(key)
        if not doc:
            raise web.HTTPNotFound()
        if request.method == "POST":
            return save(store.db, key, doc, payload)
        return listing(store.db, key, doc, base, request.query)
    except Invalid as exc:
        return web.json_response({"error": str(exc)}, status=400)


def destination(path, query):
    # Only a fixed relative route with a closed set of prefill fields can survive OAuth.
    if not path:
        return "?report=1" if query.get("report") == "1" else ""
    try:
        values = {
            k: clean(query[k], n)
            for k, n in (("title", 160), ("area", 100))
            if k in query
        }
    except Invalid as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    if query.get("panel") == "1":
        values["panel"] = "1"
    return "report" + ("?" + urlencode(values) if values else "")


@lru_cache(maxsize=1)
def template():
    source = Path(__file__).with_name("report.html").read_text()
    script = source.split("<script>")[1].split("</script>")[0]
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return source, (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'none'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; "
        f"script-src 'sha256-{digest}'"
    )


def proof(sid, key, doc, nonce):
    msg = f"report:{key}:{doc.get('generation', 0)}:{doc['revision']}:{nonce}"
    return hmac.digest(sid.encode(), msg.encode(), "sha256").hex()


def form(sid, key, doc, query):
    source, policy = template()
    nonce = secrets.token_hex(16)
    values = {
        "ID": key,
        "BOARD": doc["manifest"]["name"],
        "TITLE": query.get("title", "").strip(),
        "AREA": query.get("area", "").strip(),
        "BACK": "./?report=1" if query.get("panel") == "1" else "./",
        "NONCE": nonce,
        "PROOF": proof(sid, key, doc, nonce),
    }
    page = re.sub(r"{{([A-Z]+)}}", lambda m: html.escape(values[m[1]]), source)
    return web.Response(
        text=page, content_type="text/html", headers={"Content-Security-Policy": policy}
    )


async def submit(request, store, auth, key, origin, sid):
    if (
        request.headers.getall("Origin", []) != [origin]
        or request.content_type != "application/json"
        or "X-Wallpanel-Report" not in request.headers
    ):
        raise web.HTTPForbidden()
    try:
        payload = await request.clone(client_max_size=48 * 1024).json()
        nonce = payload.get("nonce") if isinstance(payload, dict) else None
        check(isinstance(nonce, str) and re.fullmatch("[0-9a-f]{32}", nonce))
        _, doc, _ = await auth.ensure(sid, key, origin)
        if not hmac.compare_digest(
            request.headers["X-Wallpanel-Report"].encode(),
            proof(sid, key, doc, nonce).encode(),
        ):
            return web.json_response(
                {
                    "error": "Formular abgelaufen. Bitte Text kopieren und Seite neu öffnen."
                },
                status=403,
            )
        return save(store.db, key, doc, payload, nonce=nonce)
    except Invalid as exc:
        return web.json_response({"error": str(exc)}, status=400)
