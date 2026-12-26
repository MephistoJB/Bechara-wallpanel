"""Atomic draft, publication, version and session storage."""

import base64
import io
import json
import re
import sqlite3
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageOps

from . import documentation, stream, todos

ROOT = Path(__file__).parent
MB = 1024**2
ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
ASSET = re.compile(
    r"(?:[a-zA-Z0-9_-]+/){0,6}[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:png|jpe?g|webp|gif|ico|avif|woff2?|ttf|mp3|wav|mp4|svg)"
)
SOURCE = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:html|css|js)")


def require(ok, message="Ungültige Eingabe"):
    if not ok:
        raise ValueError(message)


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(value):
    require(isinstance(value, str))
    return base64.b64decode(value, validate=True)


def validate_files(files, shared=False):
    require(isinstance(files, dict) and len(files) <= 256)
    if not shared:
        require("index.html" in files, "index.html fehlt")
    size = 0
    for name, value in files.items():
        require(
            len(name) <= 180
            and (
                ASSET.fullmatch(name if shared else name.removeprefix("assets/"))
                and (shared or name.startswith("assets/"))
                or not shared
                and SOURCE.fullmatch(name)
            ),
            "Dateipfad oder Typ unzulässig",
        )
        data = decode(value)
        size += len(data)
        require(len(data) <= 8 * MB and size <= 16 * MB, "Dateilimit überschritten")
        if SOURCE.fullmatch(name):
            require(len(data) <= MB)
            data.decode("utf8")


def validate(manifest, files):
    require(isinstance(manifest, dict))
    require(
        ID.fullmatch(manifest["id"]) and manifest["id"] not in ("catalog", "shared"),
        "ID unzulässig",
    )
    require(
        isinstance(manifest["name"], str) and 0 < len(manifest["name"].strip()) <= 128
    )
    require(
        isinstance(manifest.get("description", ""), str)
        and len(json.dumps(manifest)) <= 256 * 1024
    )
    for k in ("width", "height"):
        require(
            type(manifest.get(k, 800)) is int and 100 <= manifest.get(k, 800) <= 8192
        )
    require(manifest["access"] in ("admins", "all", "selected"))
    require(type(manifest.get("display_memory", False)) is bool)
    press = manifest.get("longpress", {})
    require(
        isinstance(press, dict)
        and press.keys() <= {"enabled", "duration", "history"}
        and type(press.get("enabled", False)) is bool
        and type(press.get("history", True)) is bool,
        "Ungültige Einstellungen für Langdruck-Meldungen",
    )
    duration = press.get("duration", 2000)
    require(
        type(duration) is int and 1500 <= duration <= 5000,
        "Auslösedauer in ganzen Millisekunden von 1500 bis 5000 angeben.",
    )
    require(
        isinstance(manifest["users"], dict)
        and all(
            re.fullmatch("[0-9a-f]{32}", uid) and role in ("control", "view")
            for uid, role in manifest["users"].items()
        )
    )
    stream.validate(manifest)
    validate_files(files)


def optimize(data, width, height):
    require(all(type(n) is int and 1 <= n <= 4096 for n in (width, height)))
    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP", "GIF"]) as source:
        require(source.width * source.height <= 16000000)
        image = ImageOps.exif_transpose(source)
        image.thumbnail((width, height), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        image.save(buf, "WEBP", quality=82)
        return encode(buf.getvalue())


def unpack(data):
    require(len(data) <= 64 * MB)
    groups = {}
    shared = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        require(len(entries) <= 2048)
        flat = "index.html" in archive.namelist()
        for item in entries:
            path = item.filename
            require(
                item.orig_filename == path
                and not path.startswith("/")
                and "\\" not in path
                and not any(p in (".", "..", "") for p in path.rstrip("/").split("/"))
            )
            require((item.external_attr >> 16) & 0o170000 in (0, 0o040000, 0o100000))
            if item.is_dir():
                continue
            total += item.file_size
            require(
                item.compress_type in (0, 8)
                and item.file_size <= 8 * MB
                and total <= 64 * MB
            )
            key, sep, name = path.partition("/")
            if flat and key != "shared":
                key, name = "", path
            else:
                require(sep and ID.fullmatch(key))
            files = shared if key == "shared" else groups.setdefault(key, {})
            require(name not in files)
            files[name] = encode(archive.read(item))
    require(groups)
    validate_files(shared, True)
    result = {}
    for folder, files in groups.items():
        manifest = json.loads(decode(files.pop("manifest.json")))
        validate(manifest, files)
        key = manifest["id"]
        require(key not in result and (not folder or key == folder))
        result[key] = (manifest, files)
    return result, shared


def archive(items, shared, single):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for m, files in items:
            prefix = "" if single else m["id"] + "/"
            z.writestr(
                prefix + "manifest.json", json.dumps(m, indent=2, ensure_ascii=False)
            )
            for name, data in files.items():
                z.writestr(prefix + name, decode(data))
        for name, data in shared.items():
            z.writestr("shared/" + name, decode(data))
    return buf.getvalue()


class Store:
    def __init__(self, path):
        self.db = db = sqlite3.connect(path)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 4:
            raise RuntimeError("Newer database format")
        with db:
            # sqlite3's legacy mode doesn't start a transaction for DDL.
            db.execute("BEGIN")
            if version == 0:
                db.execute("CREATE TABLE documents(id PRIMARY KEY, body TEXT)")
                db.execute(
                    "CREATE TABLE versions(num INTEGER PRIMARY KEY AUTOINCREMENT, id, updated, body)"
                )
                db.execute("CREATE TABLE sessions(id PRIMARY KEY, body TEXT)")
                db.execute("PRAGMA user_version=1")
            if version < 2:
                db.execute("CREATE INDEX IF NOT EXISTS by_document ON versions(id,num)")
                db.execute("PRAGMA user_version=2")
            if version < 3:
                db.execute(documentation.SCHEMA)
                db.execute("PRAGMA user_version=3")
            if version < 4:
                db.execute(todos.SCHEMA)
                db.execute("PRAGMA user_version=4")
        from . import library

        with db:
            library.init(db)
        self.docs = {
            k: json.loads(v) for k, v in db.execute("SELECT id,body FROM documents")
        }
        self.sessions = {
            k: json.loads(v) for k, v in db.execute("SELECT id,body FROM sessions")
        }
        if "@" not in self.docs:
            root = ROOT / "example"
            manifest = json.loads((root / "manifest.json").read_text())
            files = {
                p.name: encode(p.read_bytes())
                for p in root.iterdir()
                if SOURCE.fullmatch(p.name)
            }
            self.store(
                {"@": {"files": {}}, manifest["id"]: self.draft(manifest, files, True)}
            )

    def boards(self):
        return {k: d for k, d in self.docs.items() if k != "@" and not d.get("deleted")}

    def draft(self, m, files, publish=False, prepared=None):
        validate(m, files)
        old = self.boards().get(m["id"], {})
        live = files if publish else old.get("live")
        report = None if publish else old.get("build")
        if "components" in m:
            require(isinstance(m["components"], dict))
            if publish:
                from . import library

                live, report = prepared or library.build(
                    m,
                    files,
                    library.available(self.db),
                    old.get("revision", 0) + 1,
                    old.get("live"),
                )
                # Keep explicit pins of inactive profiles in the editable source.
                m = dict(m, components={**m["components"], **report["versions"]})
        return {
            "manifest": m,
            "files": files,
            "live": live,
            **({"build": report} if report else {}),
            "publication": old.get("publication", 0)
            + int(publish and live != old.get("live")),
            "enabled": old.get("enabled", True),
        }

    def store(self, changes):
        now = int(time.time())
        with self.db:
            for k, doc in changes.items():
                old = self.docs.get(k, {})
                if old and not old.get("deleted"):
                    self.db.execute(
                        "INSERT INTO versions(id,updated,body) VALUES(?,?,?)",
                        (k, old["updated"], json.dumps(old)),
                    )
                    self.db.execute(
                        "DELETE FROM versions WHERE id=? AND num NOT IN (SELECT num FROM versions WHERE id=? ORDER BY num DESC LIMIT 20)",
                        (k, k),
                    )
                # A removed or replaced dashboard must not inherit authorizations,
                # even if HA revocation is still pending when this transaction commits.
                if k != "@":
                    doc.setdefault("generation", old.get("generation", 0))
                    if doc.get("deleted"):
                        self.db.execute("DELETE FROM notes WHERE board=?", (k,))
                        self.db.execute("DELETE FROM todos WHERE board=?", (k,))
                        doc["generation"] += 1
                if doc.get("build") and doc["build"] is not old.get("build"):
                    from . import library

                    library.retain(self.db, doc["build"])
                doc.update(updated=now, revision=old.get("revision", 0) + 1)
                self.db.execute(
                    "REPLACE INTO documents VALUES(?,?)", (k, json.dumps(doc))
                )
        self.docs.update(changes)

    def versions(self, key):
        return [
            {"id": n, "updated": t}
            for n, t in self.db.execute(
                "SELECT num,updated FROM versions WHERE id=? ORDER BY num DESC", (key,)
            )
        ]

    def session(self, sid, value):
        with self.db:
            if value is None:
                self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))
                self.sessions.pop(sid, None)
            else:
                self.db.execute(
                    "REPLACE INTO sessions VALUES(?,?)", (sid, json.dumps(value))
                )
                self.sessions[sid] = value

    def change(self, b, unpacked=None, prepared=None):
        op = b["op"]
        key = b.get("id")
        docs = self.boards()
        if op == "save":
            key = b["manifest"]["id"]
            require(
                b["revision"] == docs.get(key, {}).get("revision", 0),
                "Veralteter Stand, bitte neu öffnen",
            )
            require(type(b["publish"]) is bool)
            changes = {
                key: self.draft(b["manifest"], b["files"], b["publish"], prepared)
            }
        elif op == "shared":
            if "revision" in b:
                require(
                    type(b["revision"]) is int
                    and b["revision"] == self.docs["@"]["revision"],
                    "Veralteter Stand, bitte neu öffnen",
                )
            validate_files(b["files"], True)
            changes = {"@": {"files": b["files"]}}
        elif op == "import":
            items, shared = unpacked
            changes = {}
            for key, (m, f) in items.items():
                # Imported grants never affect an existing live session.
                changes[key] = dict(
                    self.draft(m, f),
                    enabled=False,
                    live=None,
                    build=None,
                    generation=self.docs.get(key, {}).get("generation", 0) + 1,
                )
            if shared:
                merged = dict(self.docs["@"]["files"])
                require(
                    all(merged.get(k, v) == v for k, v in shared.items()),
                    "Konflikt bei gemeinsamen Dateien",
                )
                merged.update(shared)
                validate_files(merged, True)
                changes["@"] = {"files": merged}
        elif op == "restore":
            row = self.db.execute(
                "SELECT body FROM versions WHERE id=? AND num=?",
                (key, int(b["version"])),
            ).fetchone()
            require(row)
            old = json.loads(row[0])
            current = self.docs.get(key, {})
            if "revision" in b or any(
                "components" in doc.get("manifest", {}) or doc.get("build")
                for doc in (current, old)
            ):
                require(
                    type(b.get("revision")) is int
                    and b["revision"] == current.get("revision", 0),
                    "Veralteter Stand, bitte neu öffnen",
                )
            changes = {
                key: self.draft(old["manifest"], old["files"])
                if key != "@"
                else {"files": old["files"]}
            }
        elif op == "duplicate":
            source = docs[key]
            key = b["target"]
            require(key not in docs, "ID vergeben")
            m = dict(
                source["manifest"], name=source["manifest"]["name"] + " Kopie", id=key
            )
            changes = {key: self.draft(m, source["files"])}
        elif op == "enable":
            require(type(b["enabled"]) is bool)
            changes = {key: dict(docs[key], enabled=b["enabled"])}
        elif op == "delete":
            require(key in docs)
            changes = {key: {"deleted": True}}
        else:
            raise ValueError("Unbekannte Operation")
        self.store(changes)
        return key, changes
