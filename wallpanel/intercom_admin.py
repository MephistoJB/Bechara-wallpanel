"""Private Intercom policy. Supervisor options are always the upper bound."""

import asyncio
import hashlib
import json
import secrets
import time
from collections import deque
from dataclasses import replace

from aiohttp import web

from .intercom_diagnostics import inspect_rooms, test_audio

STATUS = {
    "busy": "Belegt",
    "unavailable": "Nicht verfügbar",
    "failed": "Fehlgeschlagen",
    "unclear": "Abruf unbestätigt",
    "handed": "Vom Lautsprecher abgerufen",
}
DEFAULT = {"multi": True, "delay": 2, "gain": True, "boost": 8}


def check(ok):
    if not ok:
        raise web.HTTPBadRequest()


def identifier(room):
    return hashlib.sha256(room.entity.encode()).hexdigest()[:24]


class Management:
    def __init__(self, voice):
        self.voice = voice
        self.server = voice.server
        self.original = voice.targets
        self.base = [
            r
            for r in self.original
            if r.verified and r.platform in ("sonos", "playbar", "apple_tv")
        ]
        self.events = deque(maxlen=40)
        self.next_test = 0
        self.settings = DEFAULT.copy()
        self.selection = {}
        self.revision = secrets.token_hex(16)
        self.db = getattr(getattr(self.server, "store", None), "db", None)
        if self.db is not None:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS intercom_policy (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)"
            )
            row = self.db.execute(
                "SELECT body FROM intercom_policy WHERE id=1"
            ).fetchone()
            if row:
                body = json.loads(row[0])
                self.apply(body)

    def apply(self, body):
        self.settings = {key: body[key] for key in DEFAULT}
        self.selection = {row["id"]: row for row in body["rooms"]}
        targets = []
        for r in self.original:
            if r not in self.base:
                targets.append(r)
                continue
            row = self.selection.get(identifier(r))
            if row and r.dashboard in row["boards"]:
                targets.append(replace(r, volume=row["volume"]))
        self.voice.targets = tuple(targets)

    def eligible(self, r):
        doc = self.server.store.docs.get(r.dashboard)
        return bool(
            doc
            and not doc.get("deleted")
            and doc.get("enabled", True)
            and doc["manifest"]["users"].get(r.user) == "control"
            and r.room in self.voice.rooms(r.dashboard, r.user, True, potential=True)
        )

    def config(self, key, user, control, origin):
        if not origin.startswith("https://") or not self.voice.rooms(
            key, user, control, potential=True
        ):
            return None
        rooms = self.voice.rooms(key, user, control)
        return {
            "rooms": rooms,
            "labels": {k: v for k, v in self.voice.labels(key).items() if k in rooms},
            "multi": self.settings["multi"],
            "delay": self.settings["delay"],
            "epoch": self.voice.epoch,
        }

    async def push(self, ws):
        setup = ws.get("voice_setup")
        if not setup:
            return
        key, user, control, origin, valid = setup
        if not valid():
            return
        cfg = self.config(key, user, control, origin)
        if cfg is not None:
            try:
                async with asyncio.timeout(3):
                    await ws.send_str(
                        json.dumps({"t": "intercom", **cfg}, separators=(",", ":"))
                    )
            except (TimeoutError, ConnectionError, RuntimeError):
                await ws.close()

    def snapshot(self, info):
        boards = {}
        rooms = {}
        for r in self.base:
            key = r.dashboard
            doc = self.server.store.docs.get(key)
            if not doc or doc.get("deleted"):
                continue
            if key not in boards:
                m = doc["manifest"]
                profile = (
                    (m.get("profile") or "").removeprefix("local-").replace("-", " ")
                )
                boards[key] = {
                    "id": key,
                    "name": m["name"],
                    "profile": "iPad"
                    if profile == "ipad"
                    else profile.title().replace(" Hd", " HD"),
                    "online": sum(
                        s["dashboard"] == key and s["online"]
                        for _, s in self.server.clients.values()
                    ),
                }
            i = identifier(r)
            entry = rooms.setdefault(
                i,
                dict(
                    id=i,
                    label=r.label,
                    volume_limit=r.platform == "apple_tv" and not r.temporary_volume,
                    temporary_volume=r.temporary_volume,
                    volume=self.selection.get(i, {}).get("volume", r.volume),
                    boards=[],
                    eligible=[],
                    **info[r.entity],
                ),
            )
            if self.eligible(r) and key not in entry["eligible"]:
                entry["eligible"].append(key)
                if any(
                    t.dashboard == key and t.entity == r.entity and t.verified
                    for t in self.voice.targets
                ):
                    entry["boards"].append(key)
        return dict(
            revision=self.revision,
            boards=list(boards.values()),
            rooms=list(rooms.values()),
            events=list(self.events),
            **self.settings,
        )

    def record(self, r, board, result):
        self.events.appendleft(
            {
                "time": int(time.time()),
                "room": r.label,
                "board": board,
                "status": STATUS[result],
            }
        )

    async def test(self, i):
        r = next(
            (
                r
                for r in self.voice.targets
                if r.verified
                and r.platform in ("sonos", "playbar", "apple_tv")
                and identifier(r) == i
                and self.eligible(r)
            ),
            None,
        )
        if not r:
            raise web.HTTPForbidden()
        if time.monotonic() < self.next_test:
            raise web.HTTPTooManyRequests()
        self.next_test = time.monotonic() + 3
        revision = self.revision

        async def allowed(room):
            return self.revision == revision and self.eligible(room)

        result = await self.voice.send(
            r, await asyncio.to_thread(test_audio), None, allowed
        )
        self.record(r, "Testton", result)
        return web.json_response({"status": STATUS[result]})

    async def handle(self, request, api):
        body = None
        if request.method == "POST":
            check(request.content_length and request.content_length <= 65536)
            body = await request.json()
            check(type(body) is dict and body.get("op") in ("test", "save"))
            if body.get("revision") != self.revision:
                raise web.HTTPConflict()
            if body["op"] == "test":
                check(set(body) == {"op", "revision", "id"})
                return await self.test(body["id"])

        selection = self.selection
        if body is not None:
            rows = body.get("rooms")
            check(type(rows) is list)
            selection = {}
            for row in rows:
                check(type(row) is dict and set(row) == {"id", "volume", "boards"})
                check(type(row["id"]) is str and row["id"] not in selection)
                check(type(row["volume"]) is int and 1 <= row["volume"] <= 30)
                selection[row["id"]] = row
        targets = [
            replace(r, volume=selection.get(identifier(r), {}).get("volume", r.volume))
            for r in self.base
        ]
        info = await inspect_rooms(api, targets)
        if body is not None:
            if body["revision"] != self.revision:
                raise web.HTTPConflict()
            check(set(body) == {"op", "revision", "rooms", *DEFAULT})
            for k, limit in (("delay", 5), ("boost", 12)):
                check(type(body[k]) is int and 1 <= body[k] <= limit)
            check(type(body["multi"]) is bool and type(body["gain"]) is bool)
            remaining = {r["id"]: r["eligible"] for r in self.snapshot(info)["rooms"]}
            check(selection.keys() == remaining.keys())
            for key, row in selection.items():
                allowed = remaining[key]
                ids = row["boards"]
                check(
                    type(ids) is list
                    and all(i in allowed for i in ids)
                    and len(ids) == len(set(ids))
                )
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO intercom_policy VALUES(1,?)",
                    (json.dumps(body),),
                )
            self.apply(body)
            self.revision = secrets.token_hex(16)
            self.voice.epoch = secrets.token_hex(16)
            self.voice.clips.clear()
            await asyncio.gather(*(self.push(ws) for ws in list(self.server.clients)))
        return web.json_response(
            self.snapshot(info), headers={"Cache-Control": "no-store"}
        )
