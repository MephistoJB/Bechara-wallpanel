"""Dashboard maintenance notes. Never sent to a published client or a ZIP."""

import json
import re
import time

from aiohttp import web

ROUTE = re.compile(r"api/([a-z][a-z0-9-]{0,47})/documentation")
NOTE_ID = re.compile(r"[a-z][a-z0-9-]{0,63}")
SCHEMA = """
CREATE TABLE notes (
    revision INTEGER PRIMARY KEY AUTOINCREMENT,
    board TEXT NOT NULL,
    id TEXT NOT NULL,
    updated INTEGER NOT NULL,
    content TEXT NOT NULL,
    UNIQUE(board,id)
)
"""
MAX_NOTES = 200
MAX_BYTES = 2 * 1024**2
STATUS = {"open": "offen", "verified": "geprüft", "outdated": "veraltet"}
STALE = "Stand geändert. Eigene Änderungen kopieren und neu laden."


class InvalidNote(ValueError):
    pass


def check(condition, message="Ungültiger Dokumentationseintrag."):
    if not condition:
        raise InvalidNote(message)


def line(value, limit):
    check(isinstance(value, str))
    value = value.strip()
    check(
        0 < len(value) <= limit and value.isprintable(),
        f"Einzeiliger Text mit 1 bis {limit} Zeichen erforderlich.",
    )
    return value


def content(entry):
    check(set(entry) == {"id", "revision", "title", "body", "tags", "status"})
    title = line(entry["title"], 160)
    body = entry["body"]
    check(
        isinstance(body, str) and body.strip() and "\0" not in body,
        "Bitte einen Text eintragen.",
    )
    check(len(body.encode()) <= 32768, "Der Text überschreitet 32 KiB.")
    status = entry["status"]
    check(isinstance(status, str) and status in STATUS, "Unbekannter Status.")
    tags = entry["tags"]
    check(isinstance(tags, list) and len(tags) <= 24, "Maximal 24 Schlagwörter.")
    unique = {}
    for tag in tags:
        tag = line(tag, 100)
        check("," not in tag, "Kommas trennen Schlagwörter.")
        unique.setdefault(tag.casefold(), tag)
    return json.dumps(
        {"title": title, "body": body, "status": status, "tags": list(unique.values())},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def search(db, board, doc, query, *, note_id=None, summary=False):
    check(len(query) <= 200, "Suchtext zu lang (maximal 200 Zeichen).")
    check(note_id is None or NOTE_ID.fullmatch(note_id), "Ungültige Eintrags-ID.")
    terms = query.casefold().split()
    references = []
    by_tag = {}
    for item in doc["manifest"].get("entities", []):
        actions = [a["id"] for a in item.get("actions", [])]
        actions.extend(item.get("alarm", []))
        fields = [item["alias"], item["entity"], *actions]
        text = " ".join(fields).casefold()
        for field in fields:
            by_tag.setdefault(field.casefold(), []).append(text)
        if note_id is None and all(word in text for word in terms):
            references.append(
                {"alias": item["alias"], "entity": item["entity"], "actions": actions}
            )
    components = []
    for row in (doc.get("build") or {}).get("instances", []):
        fields = [
            row["id"],
            row["version"],
            row["instance"],
            row["variant"],
            *row["bindings"],
            *row["actions"],
        ]
        text = " ".join(fields).casefold()
        for field in fields:
            if field:
                by_tag.setdefault(field.casefold(), []).append(text)
        if note_id is None and all(word in text for word in terms):
            components.append(row)
    entries = []
    for revision, key, updated, raw in db.execute(
        "SELECT revision,id,updated,content FROM notes WHERE board=? "
        "AND (? IS NULL OR id=?) ORDER BY revision DESC",
        (board, note_id, note_id),
    ):
        note = json.loads(raw)
        if terms:
            fields = [key, note["title"], note["status"], note["body"], *note["tags"]]
            fields.append(STATUS[note["status"]])
            for tag in note["tags"]:
                fields.extend(by_tag.get(tag.casefold(), ()))
            text = "\n".join(fields).casefold()
            if not all(word in text for word in terms):
                continue
        if summary:
            del note["body"]
        entries.append(dict(id=key, revision=revision, updated=updated, **note))
    return {
        "dashboard": board,
        "generation": doc.get("generation", 0),
        "dashboard_revision": doc["revision"],
        "entries": entries,
        "references": references,
        **({"components": components} if components else {}),
    }


def change(db, board, doc, payload):
    check(isinstance(payload, dict))
    op = payload.get("op")
    check(op in ("save", "delete"))
    check(type(payload.get("generation")) is int)
    if payload["generation"] != doc.get("generation", 0):
        return web.json_response({"error": STALE}, status=409)
    if op == "save":
        check(set(payload) == {"op", "generation", "entry"})
        entry = payload["entry"]
        check(isinstance(entry, dict))
    else:
        check(set(payload) == {"op", "generation", "id", "revision"})
        entry = payload
    key, revision = entry.get("id"), entry.get("revision")
    check(isinstance(key, str) and NOTE_ID.fullmatch(key), "Ungültige Eintrags-ID.")
    check(type(revision) is int and revision >= 0)
    # One synchronous transaction. A removed/recreated ID never reuses a revision.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT revision,content FROM notes WHERE board=? AND id=?", (board, key)
        ).fetchone()
        if revision != (row[0] if row else 0) or (op == "delete" and not row):
            return web.json_response({"error": STALE}, status=409)
        if op == "delete":
            db.execute("DELETE FROM notes WHERE board=? AND id=?", (board, key))
            return web.json_response({"ok": True})
        raw = content(entry)
        if row and raw == row[1]:
            return web.json_response({"ok": True, "revision": revision})
        count, used = db.execute(
            "SELECT count(*),coalesce(sum(length(CAST(content AS BLOB))),0) "
            "FROM notes WHERE board=? AND id<>?",
            (board, key),
        ).fetchone()
        check(count < MAX_NOTES, "Maximal 200 Einträge pro Dashboard.")
        check(
            used + len(raw.encode()) <= MAX_BYTES, "Dokumentation überschreitet 2 MiB."
        )
        saved = db.execute(
            "INSERT OR REPLACE INTO notes(board,id,updated,content) VALUES (?,?,?,?)",
            (board, key, int(time.time()), raw),
        )
        return web.json_response({"ok": True, "revision": saved.lastrowid})


async def handle(request, store, board):
    try:
        # Read before resolving the dashboard: it may be replaced during upload.
        if request.method == "POST":
            payload = await request.clone(client_max_size=256 * 1024).json()
        doc = store.boards().get(board)
        if not doc:
            raise web.HTTPNotFound()
        if request.method == "POST":
            return change(store.db, board, doc, payload)
        query = request.query
        return web.json_response(
            search(
                store.db,
                board,
                doc,
                query.get("q", ""),
                note_id=query.get("id"),
                summary=query.get("summary") == "1",
            )
        )
    except InvalidNote as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except (ValueError, RecursionError):
        return web.json_response({"error": "Ungültige JSON-Daten."}, status=400)
