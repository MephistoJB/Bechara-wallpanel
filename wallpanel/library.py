"""Versioned component registry. Only the authenticated admin application calls this API."""

import asyncio
import difflib
import gzip
import hashlib
import json
import time
from functools import lru_cache

from aiohttp import web

from . import compiler
from .storage import MB, ROOT, decode, encode, require, validate

ROUTE = "api/components/library"


def key(d):
    return d["id"] + "@" + d["version"]


@lru_cache(maxsize=1)
def builtins():
    result = {}
    for path in sorted((ROOT / "components").glob("*/component.json")):
        d = json.loads(path.read_text())
        folder = path.parent
        for field, name in (
            ("template", "template.html"),
            ("css", "style.css"),
            ("js", "controller.js"),
            ("documentation", "README.md"),
        ):
            if (folder / name).is_file():
                d[field] = (folder / name).read_bytes().decode()
        for sub in ("files", "fragments"):
            for f in sorted((folder / sub).rglob("*")):
                if f.is_file():
                    name = f.relative_to(folder / sub).as_posix()
                    d.setdefault(sub, {})[name] = (
                        encode(f.read_bytes())
                        if sub == "files"
                        else f.read_bytes().decode()
                    )
        compiler.validate_component(d)
        require(key(d) not in result)
        result[key(d)] = d
    return result


def init(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS components(pin TEXT PRIMARY KEY,body TEXT NOT NULL,state TEXT NOT NULL,updated INTEGER NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS component_epoch(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)"
    )
    db.execute("INSERT OR IGNORE INTO component_epoch VALUES(1,0)")


def epoch(db):
    return db.execute("SELECT revision FROM component_epoch").fetchone()[0]


def records(db):
    rows = {k: (d, "released", 0) for k, d in builtins().items()}
    for k, data, state, t in db.execute("SELECT * FROM components"):
        rows[k] = (json.loads(data), state, t)
    return rows


def available(db):
    return {k: d for k, (d, s, _) in records(db).items() if s == "released"}


def usages(store):
    result = {}
    for board, doc in store.boards().items():
        report = doc.get("build") or {}
        for source, versions in (
            ("draft", doc["manifest"].get("components", {})),
            ("live", report.get("versions", {})),
        ):
            if not isinstance(versions, dict):
                continue
            for name, v in versions.items():
                instances = (
                    [x for x in report.get("instances", []) if x["id"] == name]
                    if source == "live"
                    else []
                )
                result.setdefault(f"{name}@{v}", []).append(
                    {
                        "dashboard": board,
                        "source": source,
                        "revision": doc["revision"],
                        "instances": instances,
                    }
                )
    return result


def summary(d, state, t, uses):
    raw = json.dumps(d, ensure_ascii=False, sort_keys=True).encode()
    return dict(
        {
            k: v
            for k, v in d.items()
            if k not in ("template", "css", "js", "files", "fragments")
        },
        state=state,
        updated=t,
        uses=uses,
        size=len(raw),
        gzip=len(gzip.compress(raw, mtime=0)),
        resources=list(d.get("files", {})) + list(d.get("fragments", {})),
    )


def change(db, b):
    op = b["op"]
    require(type(b["revision"]) is int)
    if b["revision"] != epoch(db):
        raise web.HTTPConflict(
            text='{"error":"Bibliothek geändert. Bitte neu laden."}',
            content_type="application/json",
        )
    rows = records(db)
    if op in ("release", "draft"):
        d = b["definition"]
        compiler.validate_component(d)
        pin = key(d)
        require(
            pin not in rows or rows[pin][1] == "draft", "Version ist unveränderlich"
        )
        if op == "release":
            for dep in d.get("dependencies", []):
                require(
                    dep in rows and rows[dep][1] == "released",
                    "Abhängigkeit fehlt: " + dep,
                )
        state = "released" if op == "release" else "draft"
    else:
        require(op in ("disable", "enable"))
        pin = b["pin"]
        d, previous, _ = rows[pin]
        state = "disabled" if op == "disable" else "released"
        require(previous == ("released" if op == "disable" else "disabled"))
    data = json.dumps(d, ensure_ascii=False)
    require(len(data.encode()) <= 24 * MB)
    with db:
        cursor = db.execute(
            "UPDATE component_epoch SET revision=revision+1 WHERE id=1 AND revision=?",
            (b["revision"],),
        )
        if not cursor.rowcount:
            raise web.HTTPConflict(
                text='{"error":"Bibliothek wurde geändert. Neu laden."}',
                content_type="application/json",
            )
        db.execute(
            "REPLACE INTO components VALUES(?,?,?,?)",
            (pin, data, state, int(time.time())),
        )
    return {"revision": epoch(db), "pin": pin}


def build(manifest, files, catalog, revision, previous):
    validate(manifest, files)
    output, report = compiler.compile_dashboard(manifest, files, catalog, revision)
    validate(manifest, output)
    if previous:
        report["previous_hashes"] = {
            k: hashlib.sha256(decode(v)).hexdigest() for k, v in previous.items()
        }
        report["changes"] = {
            "added": sorted(output.keys() - previous.keys()),
            "removed": sorted(previous.keys() - output.keys()),
            "modified": sorted(
                k for k in output.keys() & previous.keys() if previous[k] != output[k]
            ),
        }
        report["delta"] = sum(len(decode(v)) for v in output.values()) - sum(
            len(decode(v)) for v in previous.values()
        )
    return output, report


def failed_build(exc, dashboard, revision, started):
    message = str(exc)[:300] or "Build fehlgeschlagen"
    report = {
        "dashboard": dashboard,
        "revision": revision,
        "compiler": compiler.VERSION,
        "timestamp": int(time.time()),
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "errors": [message],
        "warnings": [],
    }
    return web.json_response({"error": message, "report": report}, status=400)


async def handle(request, store):
    db = store.db
    if request.method == "GET":
        rows = records(db)
        q = request.query
        if q.get("export") == "released":
            return web.json_response(
                {k: d for k, (d, s, _) in rows.items() if s == "released"}
            )
        if "pin" in q:
            d, s, t = rows[q["pin"]]
            result = {"definition": d, "state": s, "updated": t, "revision": epoch(db)}
            if "compare" in q:

                def lines(item):
                    return (
                        json.dumps(item, indent=2, sort_keys=True, ensure_ascii=False)
                        .replace("\\n", "\n")
                        .splitlines()
                    )

                result["diff"] = "\n".join(
                    difflib.unified_diff(
                        lines(rows[q["compare"]][0]), lines(d), lineterm=""
                    )
                )
            return web.json_response(result)
        uses = usages(store)
        needle = q.get("q", "").casefold()
        items = [
            summary(d, s, t, uses.get(k, []))
            for k, (d, s, t) in sorted(rows.items())
            if not needle
            or needle
            in " ".join(
                d.get(f, "")
                for f in ("id", "category", "name", "description", "documentation")
            ).casefold()
        ]
        return web.json_response({"revision": epoch(db), "items": items})
    b = await request.json()
    started = time.perf_counter()
    try:
        if b["op"] == "layout":
            return web.json_response(
                await asyncio.to_thread(
                    compiler.edit_layout,
                    b["source"],
                    b.get("action", "list"),
                    b.get("index"),
                )
            )
        if b["op"] == "import":
            return web.json_response(
                import_releases(db, b["definitions"], b["revision"])
            )
        if b["op"] in ("compile", "validate"):
            catalog = available(db)
            if "definition" in b:
                d = b["definition"]
                compiler.validate_component(d)
                catalog[key(d)] = d
            if b["op"] == "validate":
                require("definition" in b)
                for dep in d.get("dependencies", []):
                    require(
                        dep in catalog and dep != key(d),
                        "Fehlende oder zyklische Abhängigkeit " + dep,
                    )
                return web.json_response({"ok": True})
            m = b["manifest"]
            old = store.boards().get(m["id"], {})
            out, report = await asyncio.to_thread(
                build,
                m,
                b["files"],
                catalog,
                old.get("revision", 0) + 1,
                old.get("live"),
            )
            return web.json_response(
                {
                    "files": out,
                    "report": report,
                    "permissions_changed": any(
                        m.get(k) != old.get("manifest", {}).get(k)
                        for k in (
                            "access",
                            "users",
                            "entities",
                            "aggregates",
                            "longpress",
                            "display_memory",
                        )
                    ),
                }
            )
        return web.json_response(change(db, b))
    except ValueError as exc:
        if b.get("op") == "compile" and isinstance(b.get("manifest"), dict):
            dashboard = b["manifest"].get("id")
            if isinstance(dashboard, str):
                revision = store.boards().get(dashboard, {}).get("revision", 0) + 1
                return failed_build(exc, dashboard[:48], revision, started)
        return web.json_response({"error": str(exc)[:300]}, status=400)


def import_releases(db, definitions, revision):
    """Atomic install of an immutable catalog. Never replace an existing pin."""
    require(isinstance(definitions, dict) and 0 < len(definitions) <= 512)
    require(type(revision) is int)
    existing = records(db)
    pending = []
    for pin, d in definitions.items():
        compiler.validate_component(d)
        require(key(d) == pin, "Import enthält eine falsche Versionskennung")
        if pin in existing:
            require(existing[pin][:2] == (d, "released"), "Versionskonflikt " + pin)
            continue
        data = json.dumps(d, ensure_ascii=False)
        require(len(data.encode()) <= 24 * MB)
        pending.append((pin, data, "released", int(time.time())))
    visited = set()

    def check(pin, path):
        require(
            pin not in path and len(path) < 32, "Zyklische oder zu tiefe Abhängigkeit"
        )
        if pin in visited:
            return
        if pin in definitions:
            for dep in definitions[pin].get("dependencies", []):
                check(dep, path + (pin,))
        else:
            require(
                pin in existing and existing[pin][1] == "released",
                "Fehlende Abhängigkeit " + pin,
            )
        visited.add(pin)

    for pin in definitions:
        check(pin, ())
    with db:
        cursor = db.execute(
            "UPDATE component_epoch SET revision=revision+1 WHERE id=1 AND revision=?",
            (revision,),
        )
        if not cursor.rowcount:
            raise web.HTTPConflict()
        db.executemany("INSERT INTO components VALUES(?,?,?,?)", pending)
    return {"revision": epoch(db), "installed": len(pending)}


def retain(db, report):
    """Keep bundled versions used by a release even after a later image replacement."""
    if not report:
        return
    definitions = builtins()
    for name, version in report["versions"].items():
        pin = name + "@" + version
        if pin in definitions:
            db.execute(
                "INSERT OR IGNORE INTO components VALUES(?,?,'released',0)",
                (pin, json.dumps(definitions[pin], ensure_ascii=False)),
            )
