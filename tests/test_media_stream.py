"""Media adapter through two real WebSocket hops. No devices or credentials."""

import asyncio
import io
import json
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from PIL import Image

from tests import test_app
from wallpanel import media, stream

ALIASES = ["music", "living", "dining", "guest", "pod1", "pod2", "pod3"]
site = test_app.site
ENT = {a: "media_player.test_" + a for a in ALIASES}
ROOT = "media-source://sonos_web_bridge/apple_music"
LIBRARY = ROOT + "/library_search"
OTHER = "media-source://sonos_web_bridge/other"
NODE = {
    "node": {"media_content_type": "music", "media_content_id": ROOT},
    "image_hosts": [
        "is1-ssl.mzstatic.com",
        "store-033.blobstore.apple.com",
        "store-035.blobstore.apple.com",
        "store-037.blobstore.apple.com",
    ],
}
ICON = "/api/sonos_web_bridge/static/apple_music_test.png"


def panel(spec):
    cfg = {"bedroom": "music", "sonos": ALIASES[:4], "pods": ALIASES[4:]}
    if spec is not None:
        cfg["sources"] = spec
    m = {
        "media": cfg,
        "entities": [
            {
                "alias": k,
                "entity": eid,
                "transform": "media",
                "read": True,
                "control": True,
                "attributes": ["media_title", "group_members", "supported_features"],
            }
            for k, eid in ENT.items()
        ],
    }
    m["entities"][0]["actions"] = [
        {"id": "music_toggle", "service": "media_play_pause"},
        {
            "id": "music_volume",
            "service": "volume_set",
            "params": {"volume_level": [0, 1]},
        },
    ]
    return m


def item(key, title="Same title", folder=False, play=True, **extra):
    return {
        "media_content_type": "music",
        "media_content_id": key,
        "title": title,
        "can_play": play,
        "can_expand": folder,
        **extra,
    }


def test_media_allowlist():
    stream.validate(panel(None))
    stream.validate(panel({"node": NODE["node"]}))
    stream.validate(panel(NODE))
    for src in [
        {"node": {"media_content_id": "private"}},
        {"view": "audio"},
        {
            "node": {
                "media_content_type": "music",
                "media_content_id": "https://forbidden.test",
            }
        },
        {"node": {}},
        dict(NODE, image_hosts=["is6-ssl.mzstatic.com"]),
        dict(NODE, image_hosts=["store-036.blobstore.apple.com"]),
        dict(NODE, image_hosts=["untrusted.example"]),
        dict(NODE, mode="custom"),
        dict(NODE, view="../owner"),
    ]:
        with pytest.raises(ValueError):
            stream.validate(panel(src))
    for name, value in [
        ("transform", "raw"),
        ("entity", "light.lamp"),
        ("read", False),
        ("control", False),
        ("attributes", []),
        ("entity", ENT["living"]),
    ]:
        m = panel(NODE)
        m["entities"][0][name] = value
        with pytest.raises(ValueError):
            stream.validate(m)
    m = panel(NODE)
    m["media"]["pods"].append("guest")
    with pytest.raises(ValueError):
        stream.validate(m)
    m = panel(NODE)
    m["entities"] += [
        {"alias": "a" + str(i), "entity": "light.example"} for i in range(385 - len(m["entities"]))
    ]
    with pytest.raises(ValueError):
        stream.validate(m)
    m["entities"].pop()
    stream.validate(m)


class Fixture:
    def __init__(self):
        self.upstream = []
        self.states = {
            eid: {
                "s": "playing",
                "a": {
                    "group_members": [eid],
                    "media_duration": 17,
                    "supported_features": 8321599,
                    "media_title": "Audio",
                    "media_content_id": "must not be forwarded",
                },
            }
            for eid in ENT.values()
        }
        self.catalog = {
            ROOT: [
                item("a"),
                item("b", folder=True, thumbnail=ICON + "?token=hidden"),
            ],
            "b": [item("c")],
        }
        self.results = []
        self.library = []
        self.defer_library = False
        self.defer_query = False
        self.waiting = asyncio.Queue()
        self.searchable = True
        self.not_shown = 0
        self.calls = []
        self.clients = []
        self.allow = True

    async def set_groups(self, *groups):
        states = {}
        for group in groups:
            members = [ENT[a] for a in group]
            for eid in members:
                self.states[eid]["a"]["group_members"] = members
                states[eid] = self.states[eid]
        await self.ha.send_json({"id": 1, "type": "event", "event": {"a": states}})

    async def receive(self, ws, kind):
        while True:
            result = await ws.receive_json()
            if result["t"] == kind:
                return result
            assert result["t"] == "state", result

    async def ask(self, ws, alias, op, **kw):
        msg = {"t": "media", "id": alias, "op": op, "seq": 1, **kw}
        await ws.send_json(msg)
        reply = await self.receive(ws, "media")
        assert reply["id"] == alias and reply["op"] == op and reply["seq"] == 1
        return reply

    async def upstream_socket(self, req):
        ws = self.ha = web.WebSocketResponse()
        await ws.prepare(req)
        await ws.send_json({"type": "auth_required"})
        assert (await ws.receive_json())["type"] == "auth"
        await ws.send_json({"type": "auth_ok"})
        sub = await ws.receive_json()
        assert sub == {
            "type": "subscribe_entities",
            "id": 1,
            "entity_ids": sorted(ENT.values()),
        }
        await ws.send_json({"type": "result", "id": 1, "success": True})
        await self.set_groups(*[[a] for a in ENT])
        async for message in ws:
            query = message.json()
            self.upstream.append(query)
            reply = {
                "type": "result",
                "id": query["id"],
                "success": True,
                "result": None,
            }
            kind = query["type"]
            if kind == "call_service":
                self.calls.append(query)
                if query["service"] == "join":
                    await self.set_groups(["music", "living"])
                elif query["service"] == "unjoin":
                    await self.set_groups(["music"], ["dining"])
            elif kind == "media_player/browse_media":
                if self.allow:
                    reply["result"] = {
                        "children": self.catalog[query["media_content_id"]],
                        "not_shown": self.not_shown,
                        "can_search": self.searchable
                        and query["media_content_id"] in (ROOT, OTHER),
                    }
                else:
                    reply.update(
                        success=False,
                        error={"code": "unauthorized", "message": "hidden"},
                    )
            elif kind == "media_source/search_media":
                assert query["media_content_id"] in (ROOT, LIBRARY, OTHER)
                assert set(query) == {"type", "id", "media_content_id", "search_query"}
                if query["media_content_id"] == LIBRARY:
                    reply["result"] = {"result": self.library}
                    if self.library is None:
                        reply.update(success=False, error={"code": "unsupported"})
                    if self.defer_library:
                        await self.waiting.put(reply)
                        continue
                else:
                    reply["result"] = {"result": self.results}
                    if self.defer_query:
                        await self.waiting.put(reply)
                        continue
            else:
                raise AssertionError(kind)
            await ws.send_json(reply)
        return ws


@asynccontextmanager
async def running(spec=NODE, control=True):
    f = Fixture()
    ha = web.Application()
    ha.router.add_get("/api/websocket", f.upstream_socket)
    async with TestServer(ha) as backend, ClientSession() as http, asyncio.timeout(10):

        async def handler(req):
            ws = web.WebSocketResponse()
            await ws.prepare(req)
            f.clients.append(ws)
            return await stream.serve(
                ws,
                http,
                str(backend.make_url("/")),
                {"access_token": "fake"},
                panel(spec),
                control,
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: True,
            )

        app = web.Application()
        app.router.add_get("/", handler)
        async with (
            TestServer(app) as frontend,
            http.ws_connect(frontend.make_url("/")) as ws,
        ):
            init = await ws.receive_json()
            assert init["t"] == "init" and init["s"]["music"]["group_members"] == [
                "music"
            ]
            assert "media_player." not in json.dumps(init)
            f.sources = f.clients[0][stream.MEDIA].sources
            yield f, ws


async def test_controls_fixed_targets_and_capabilities():
    async with running() as (f, ws):
        for alias, op, data, name in [
            ("pod1", "volume", {"value": 0.2}, "volume_set"),
            ("living", "mute", {"value": True}, "volume_mute"),
            ("music", "seek", {"value": 4}, "media_seek"),
            ("dining", "pause", {}, "media_pause"),
            ("guest", "play", {}, "media_play"),
            ("pod2", "previous", {}, "media_previous_track"),
            ("pod3", "next", {}, "media_next_track"),
        ]:
            assert (await f.ask(ws, alias, op, **data))["ok"]
            assert f.calls[-1]["target"] == {"entity_id": ENT[alias]}
            assert f.calls[-1]["service"] == name


async def test_bad_values_and_capabilities():
    async with running() as (f, ws):
        for op, value in [
            ("volume", True),
            ("volume", 1.01),
            ("mute", 1),
            ("seek", 18),
            ("seek", -1),
            ("start", "not_an_id"),
        ]:
            assert not (await f.ask(ws, "music", op, value=value))["ok"]
        assert not (await f.ask(ws, "missing", "play"))["ok"]
        assert not (
            await f.ask(
                ws,
                "pod1",
                "group",
                value={"before": ["pod1"], "after": ["pod1", "music"]},
            )
        )["ok"]
        assert not (await f.ask(ws, "pod1", "browse"))["ok"]
        assert not (await f.ask(ws, "living", "play", entity_id=ENT["music"]))["ok"]
        f.states[ENT["pod1"]]["a"]["supported_features"] = 4
        await f.set_groups(["pod1"])
        await f.receive(ws, "state")
        assert not (await f.ask(ws, "pod1", "play"))["ok"]
        assert not f.calls


async def test_legacy_and_group_control_protection():
    async with running() as (f, ws):
        await f.set_groups(["living", "music"])
        msg = await f.receive(ws, "state")
        assert msg["s"]["living"]["group_members"] == ["living", "music"]
        assert not (await f.ask(ws, "living", "play"))["ok"]
        assert (await f.ask(ws, "living", "mute", value=True))["ok"]
        await ws.send_json({"t": "action", "id": "music_toggle"})
        assert (await f.receive(ws, "ack"))["ok"]
        assert f.calls[-1]["service"] == "media_pause"
        assert f.calls[-1]["target"] == {"entity_id": ENT["living"]}
        await ws.send_json(
            {"t": "action", "id": "music_volume", "p": {"volume_level": 0.12}}
        )
        assert (await f.receive(ws, "ack"))["ok"]
        assert f.calls[-1]["target"] == {"entity_id": ENT["music"]}
        await f.set_groups(["music", "dining"], ["living"])
        await f.receive(ws, "state")
        for after in [
            ["music", "pod1"],
            ["living", "dining"],
            ["music", "living", "living"],
        ]:
            assert not (
                await f.ask(
                    ws,
                    "music",
                    "group",
                    value={"before": ["music", "dining"], "after": after},
                )
            )["ok"]
        stale = await f.ask(
            ws,
            "music",
            "group",
            value={"before": ["music"], "after": ["music", "living"]},
        )
        assert stale["error"] == "stale"
        assert len(f.calls) == 3
        assert (
            await f.ask(
                ws,
                "music",
                "group",
                value={"before": ["music", "dining"], "after": ["music", "living"]},
            )
        )["ok"]
        remove, join = f.calls[-2:]
        assert remove["service"] == "unjoin" and remove["target"]["entity_id"] == [
            ENT["dining"]
        ]
        assert join["service"] == "join" and join["target"]["entity_id"] == ENT["music"]
        assert join["service_data"] == {"group_members": [ENT["living"]]}
        f.states[ENT["music"]]["a"]["group_members"] = [
            ENT["music"],
            "media_player.elsewhere",
        ]
        await f.ha.send_json({"id": 1, "type": "event", "event": {"a": f.states}})
        state = await f.receive(ws, "state")
        if state["s"]["music"]["group_members"] == ["music", "living"]:
            state = await f.receive(ws, "state")
        assert state["s"]["music"]["group_members"] is None
        assert not (await f.ask(ws, "music", "play"))["ok"]


async def test_source_handles_read_only_refresh_and_scope():
    async with running() as (f, ws):
        reply = await f.ask(ws, "dining", "browse")
        first, second = reply["items"]
        assert first["title"] == second["title"] and first["id"] != second["id"]
        assert second["can_expand"] and second["can_play"]
        assert second["thumbnail"] == "media/" + second["id"]
        assert "hidden" not in json.dumps(
            reply
        ) and "media_content_id" not in json.dumps(reply)
        assert not (await f.ask(ws, "music", "start", value=second["id"]))["ok"]
        assert not (await f.ask(ws, "dining", "browse", value=first["id"]))["ok"]
        assert not f.calls
        child = await f.ask(ws, "dining", "browse", value=second["id"])
        assert len(child["items"]) == 1
        assert not f.calls
        assert not (await f.ask(ws, "dining", "start", value=second["id"]))["ok"]
        second = (await f.ask(ws, "dining", "browse"))["items"][1]
        assert (await f.ask(ws, "dining", "start", value=second["id"]))["ok"]
        assert f.calls[-1]["target"]["entity_id"] == ENT["dining"]
        assert f.calls[-1]["service_data"] == {
            "media_content_type": "music",
            "media_content_id": "b",
        }
        f.catalog[ROOT] = []
        assert not (await f.ask(ws, "dining", "start", value=second["id"]))["ok"]
        assert not (await f.ask(ws, "dining", "start", value=child["items"][0]["id"]))[
            "ok"
        ]
        assert (await f.ask(ws, "dining", "browse"))["items"] == []
        assert len(f.calls) == 1
        f.allow = False
        denied = await f.ask(ws, "music", "browse")
        assert denied["error"] == "denied" and "hidden" not in json.dumps(denied)
    async with running(control=False) as (f, ws):
        first = (await f.ask(ws, "music", "browse"))["items"][0]
        assert not (await f.ask(ws, "music", "start", value=first["id"]))["ok"]
        assert not (await f.ask(ws, "music", "volume", value=0.1))["ok"]
        assert not f.calls
    async with running(spec=None) as (f, ws):
        assert (await f.ask(ws, "music", "browse"))["error"] == "unavailable"
        assert not f.upstream


async def test_back_and_reopen_use_cached_rows_but_reissue_private_handles():
    async with running() as (f, ws):
        f.not_shown = 3
        root = await f.ask(ws, "music", "browse")
        folder = root["items"][1]["id"]
        child = await f.ask(ws, "music", "browse", value=folder)
        old_track = child["items"][0]["id"]
        f.not_shown = 0
        back = await f.ask(ws, "music", "browse")
        assert back["can_search"] and back["not_shown"] == 3
        assert "hidden" not in json.dumps(back) and ROOT not in json.dumps(back)
        fresh = back["items"][1]
        assert fresh["id"] != folder and fresh["thumbnail"] == "media/" + fresh["id"]
        assert not (await f.ask(ws, "music", "browse", value=folder))["ok"]
        reopened = await f.ask(ws, "music", "browse", value=fresh["id"])
        track = reopened["items"][0]["id"]
        assert track != old_track
        assert not (await f.ask(ws, "music", "start", value=old_track))["ok"]
        assert [q["media_content_id"] for q in f.upstream] == [ROOT, "b"]
        # A cached directory can never authorize playback.
        f.allow = False
        assert (await f.ask(ws, "music", "start", value=track))["error"] == "denied"
        assert len(f.upstream) == 3 and f.upstream[-1]["media_content_id"] == "b"
        assert not f.calls


async def test_browse_cache_is_private_to_socket_and_room():
    async with running() as (f, ws), running() as (other, second):
        folder = (await f.ask(ws, "music", "browse"))["items"][1]["id"]
        other.allow = False
        assert (await other.ask(second, "music", "browse"))["error"] == "denied"
        assert not (await other.ask(second, "music", "browse", value=folder))["ok"]
        assert len(other.upstream) == 1
        f.catalog[ROOT] = [item("new", "Other room")]
        living = await f.ask(ws, "living", "browse")
        assert living["items"][0]["title"] == "Other room"
        f.allow = False
        assert (await f.ask(ws, "music", "browse"))["error"] == "denied"
        f.allow = True
        f.catalog[ROOT] = []
        assert (await f.ask(ws, "music", "browse"))["items"] == []
        f.catalog[ROOT] = [item("ready")]
        assert len((await f.ask(ws, "music", "browse"))["items"]) == 1
        assert len(f.upstream) == 5


@pytest.mark.parametrize("folders, size", [(8, 1), (2, 256)])
async def test_browse_cache_bounds_evict_oldest_child(folders, size):
    async with running() as (f, ws):
        f.catalog[ROOT] = [item("0", folder=True), item("last", folder=True)]
        child = await f.ask(ws, "music", "browse")
        for i in range(folders - 1):
            f.catalog[str(i)] = [item(str(i + 1), folder=True)]
            f.catalog[str(i)] += [item("track" + str(n)) for n in range(size - 1)]
            child = await f.ask(ws, "music", "browse", value=child["items"][0]["id"])
        # Touch root before exceeding the limit. The oldest child should
        # then be evicted instead of the root.
        root = await f.ask(ws, "music", "browse")
        f.catalog["last"] = [item(str(n)) for n in range(size)]
        last = await f.ask(ws, "music", "browse", value=root["items"][1]["id"])
        assert len(last["items"]) == size
        root = await f.ask(ws, "music", "browse")
        assert len(f.upstream) == folders + 1
        await f.ask(ws, "music", "browse", value=root["items"][0]["id"])
        assert len(f.upstream) == folders + 2
        assert f.upstream[-1]["media_content_id"] == "0"


async def test_source_changes_and_group_coordinator():
    async with running() as (f, ws):
        first = (await f.ask(ws, "dining", "browse"))["items"][0]
        await f.set_groups(["living", "dining"])
        assert (await f.receive(ws, "media"))["error"] == "changed"
        assert not (await f.ask(ws, "dining", "start", value=first["id"]))["ok"]
        f.catalog[ROOT] = [item("group", "Group")]
        second = (await f.ask(ws, "dining", "browse"))["items"][0]
        assert second["title"] == "Group"
        assert (await f.ask(ws, "dining", "start", value=second["id"]))["ok"]
        assert f.calls[-1]["target"] == {"entity_id": ENT["living"]}
        f.states[ENT["dining"]]["a"]["source_list"] = ["Changed"]
        await f.set_groups(["living", "dining"])
        assert (await f.receive(ws, "media"))["error"] == "changed"
        assert not (await f.ask(ws, "dining", "start", value=second["id"]))["ok"]
        assert len(f.calls) == 1
        f.catalog[ROOT] = [item("new", "New source")]
        updated = await f.ask(ws, "dining", "browse")
        assert updated["items"][0]["title"] == "New source"
        f.states[ENT["dining"]]["a"]["supported_features"] &= ~media.BROWSE
        await f.set_groups(["living", "dining"])
        assert (await f.receive(ws, "media"))["error"] == "changed"
        assert not (await f.ask(ws, "dining", "browse"))["ok"]


async def test_apple_music_browse_search_play_and_back():
    track = dict(
        item("media-source://sonos_web_bridge/track/1", "Title", media_class="track"),
        media_content_type="audio/aac",
    )
    album = item("album", "Album", folder=True, play=False, media_class="album")
    async with running() as (f, ws):
        f.results = [album, track]
        f.catalog["album"] = [item("sub", "Subfolder", folder=True, play=False)]
        f.catalog["sub"] = [track]
        await f.ask(ws, "dining", "browse")
        results = await f.ask(ws, "dining", "search", value=" Mozart ")
        assert f.upstream[-1]["search_query"] == "Mozart"
        assert results["can_search"]
        assert [x["media_class"] for x in results["items"]] == ["album", "track"]
        assert "media-source" not in json.dumps(results)
        folder, hit = results["items"]
        assert not (await f.ask(ws, "dining", "start", value=folder["id"]))["ok"]
        first = await f.ask(ws, "dining", "browse", value=folder["id"])
        second = await f.ask(ws, "dining", "browse", value=first["items"][0]["id"])
        assert first["can_search"] and second["can_search"]
        assert second["items"][0]["title"] == "Title"
        back = await f.ask(ws, "dining", "browse", value=folder["id"])
        assert back["items"][0]["title"] == "Subfolder"
        assert not (await f.ask(ws, "dining", "start", value=hit["id"]))["ok"]
        assert not f.calls
        hit = (await f.ask(ws, "dining", "search", value="Mozart"))["items"][1]
        assert (await f.ask(ws, "dining", "start", value=hit["id"]))["ok"]
        assert f.calls[-1]["target"] == {"entity_id": ENT["dining"]}
        assert f.calls[-1]["service"] == "play_media"
        assert f.calls[-1]["service_data"] == {
            "media_content_type": "audio/aac",
            "media_content_id": track["media_content_id"],
        }
        assert [
            x["media_content_id"]
            for x in f.upstream
            if x["type"] == "media_source/search_media"
        ] == [ROOT, LIBRARY]
        f.sources.search.expires = 0
        f.results = []
        assert not (await f.ask(ws, "dining", "start", value=hit["id"]))["ok"]
        assert len(f.calls) == 1
        assert (await f.ask(ws, "dining", "search", value="Absent"))["items"] == []


async def test_search_from_a_folder_preserves_back_path_and_ha_visibility():
    async with running() as (f, ws):
        f.results = [item("t1", "Song")]
        f.not_shown = 3
        root = await f.ask(ws, "music", "browse")
        assert root["not_shown"] == 3 and len(root["items"]) == 2
        folder = root["items"][1]["id"]
        first = await f.ask(ws, "music", "browse", value=folder)
        assert first["can_search"]
        query = await f.ask(ws, "music", "search", value="Test")
        assert query["items"][0]["title"] == "Song"
        back = await f.ask(ws, "music", "browse", value=folder)
        assert back["items"][0]["title"] == first["items"][0]["title"]
        assert not (await f.ask(ws, "music", "start", value=query["items"][0]["id"]))[
            "ok"
        ]
        assert not f.calls


async def test_library_appends_new_refs_and_reuses_all_handles():
    async with running() as (f, ws):
        f.defer_library = True
        album = item("b", "Album", folder=True, play=False)
        song = item("song")
        private = item("library", thumbnail=ICON)
        f.results = [album, song]
        f.library = [song, private, private]
        await f.ask(ws, "dining", "browse")
        first = await f.ask(ws, "dining", "search", value="Test")
        pending = await f.waiting.get()
        assert [x["title"] for x in first["items"]] == ["Album", "Same title"]
        assert [x.get("search_query") for x in f.upstream[1:]] == ["Test", "Test"]
        assert "append" not in first
        await f.ha.send_json(pending)
        extra = await f.receive(ws, "media")
        assert extra == {
            "t": "media",
            "id": "dining",
            "op": "search",
            "seq": 1,
            "can_search": True,
            "ok": True,
            "append": True,
            "items": extra["items"],
        }
        (added,) = extra["items"]
        assert added["title"] == "Same title"
        assert added["thumbnail"] == "media/" + added["id"]
        assert "library" not in json.dumps(extra)
        assert not f.calls
        await f.ask(ws, "dining", "browse", value=first["items"][0]["id"])
        back = await f.ask(ws, "dining", "search", value="Test")
        assert back["items"] == first["items"] + [added]
        assert sum(x["type"] == "media_source/search_media" for x in f.upstream) == 2
        assert (await f.ask(ws, "dining", "start", value=first["items"][1]["id"]))["ok"]
        assert f.calls[-1]["service_data"]["media_content_id"] == "song"
        assert (await f.ask(ws, "dining", "start", value=added["id"]))["ok"]
        assert f.calls[-1]["service_data"]["media_content_id"] == "library"
        f.defer_library = False
        f.sources.search.expires = 0
        assert (await f.ask(ws, "dining", "start", value=added["id"]))["ok"]
        assert f.upstream[-2]["media_content_id"] == LIBRARY


@pytest.mark.parametrize("library", [None, [], [item("same")], [{}]])
async def test_optional_library_keeps_catalogue_on_no_updates(library):
    async with running() as (f, ws):
        f.results = [item("same")]
        f.library = library
        await f.ask(ws, "music", "browse")
        first = await f.ask(ws, "music", "search", value="Test")
        tasks = list(f.sources.media.tasks)
        await asyncio.gather(*tasks)
        assert len(f.sources.items) == 1
        assert len(f.upstream) == 3
        assert (await f.ask(ws, "music", "start", value=first["items"][0]["id"]))["ok"]
        assert f.sources.media.stream.stats["errors"] == 0


async def test_cancel_library_on_new_room_or_new_query():
    async with running() as (f, ws):
        f.defer_library = True
        f.library = [item("hidden")]
        await f.ask(ws, "dining", "browse")
        await f.ask(ws, "dining", "search", value="Old")
        old = await f.waiting.get()
        await f.ask(ws, "dining", "search", value="New")
        new = await f.waiting.get()
        await f.ha.send_json(old)
        await f.ask(ws, "music", "browse")
        await f.ha.send_json(new)
        assert (await f.ask(ws, "music", "volume", value=0.1))["ok"]
        assert not f.sources.search and not f.sources.followup
        assert len(f.sources.items) == 2
        assert all(src.alias == "music" for src in f.sources.items.values())


async def test_no_library_for_other_nodes():
    spec = {"node": dict(NODE["node"], media_content_id=OTHER)}
    async with running(spec) as (f, ws):
        f.catalog[OTHER] = []
        await f.ask(ws, "music", "browse")
        assert (await f.ask(ws, "music", "search", value="Test"))["ok"]
        await asyncio.gather(*list(f.sources.media.tasks))
        assert [q["media_content_id"] for q in f.upstream] == [OTHER, OTHER]


async def test_old_library_handle_revoked_before_next_catalogue_arrives():
    async with running() as (f, ws):
        f.library = [item("personal")]
        await f.ask(ws, "music", "browse")
        await f.ask(ws, "music", "search", value="Old")
        old = (await f.receive(ws, "media"))["items"][0]["id"]
        f.defer_query = True
        f.library = []
        await ws.send_json(
            {"t": "media", "id": "music", "op": "search", "seq": 2, "value": "New"}
        )
        pending = await f.waiting.get()
        assert not (await f.ask(ws, "music", "start", value=old))["ok"]
        assert not f.calls
        await f.ha.send_json(pending)
        next_result = await f.receive(ws, "media")
        assert next_result["seq"] == 2 and next_result["items"] == []


async def test_search_requires_root_and_clean_query(monkeypatch):
    now = 100
    monkeypatch.setattr(media, "time", SimpleNamespace(monotonic=lambda: now))
    async with running() as (f, ws):
        assert not (await f.ask(ws, "dining", "search", value="Test"))["ok"]
        root = await f.ask(ws, "dining", "browse")
        assert root["can_search"] and f.upstream[-1]["media_content_id"] == ROOT
        for invalid in [
            "",
            " ",
            "x" * 129,
            "x\n",
            ["test"],
            {"media_content_id": ROOT},
        ]:
            assert not (await f.ask(ws, "dining", "search", value=invalid))["ok"]
        assert not (await f.ask(ws, "music", "search", value="Test"))["ok"]
        assert len(f.upstream) == 1
        f.searchable = False
        now += 59
        assert (await f.ask(ws, "dining", "browse"))["can_search"]
        assert len(f.upstream) == 1
        now += 1  # Hits must not extend the lifetime of a listing.
        assert not (await f.ask(ws, "dining", "browse"))["can_search"]
        assert len(f.upstream) == 2
        assert not (await f.ask(ws, "dining", "search", value="Mozart"))["ok"]


async def test_thumbnail_security_and_resizing():
    async with running(NODE) as (f, ws):
        for url in [
            "https://is1-ssl.mzstatic.com:444/cover.png",
            "https://is1-ssl.mzstatic.com.evil.example/a",
            "https://is1-ssl.mzstatic.com@localhost/a",
            "https://owner@is1-ssl.mzstatic.com/a",
            "https://[::1]/a",
            "http://is1-ssl.mzstatic.com/image.jpg",
            "/local/../auth",
            "/local/%2E%2E/config",
            "/api/states",
            "//localhost/tmp.jpeg",
        ]:
            assert not f.sources.art("music", url)
        for host in NODE["image_hosts"]:
            url = f"https://{host}/img.jpg"
            assert f.sources.art("music", url) == url
        assert not f.sources.art("music", "https://is2-ssl.mzstatic.com/img.jpg")
        for addr in [
            "192.168.1.1",
            "169.254.169.254",
            "127.0.0.1",
            "0.0.0.0",
            "10.0.0.1",
            "224.0.0.1",
            "::1",
            "::ffff:127.0.0.1",
        ]:
            with pytest.raises(OSError):
                media.public_socket(
                    (socket.AF_INET, socket.SOCK_STREAM, 6, None, (addr, 443))
                )
    async with running() as (f, ws):
        key = (await f.ask(ws, "music", "browse"))["items"][1]["id"]
        calls = []

        async def fetch(http, url, session, limit):
            assert url.endswith(ICON)
            calls.append(url)
            out = io.BytesIO()
            Image.new("RGB", (800, 400)).save(out, "JPEG")
            return out.getvalue()

        for _ in range(2):
            data = await f.sources.image(key, fetch, stream.thumbnail)
            assert Image.open(io.BytesIO(data)).size == (96, 48)
        assert len(calls) == 1
        await f.ask(ws, "music", "browse")
        with pytest.raises(web.HTTPNotFound):
            await f.sources.image(key, fetch, stream.thumbnail)


async def test_thumbnail_requires_the_matching_frame_and_live_socket(site):
    from tests.test_app import BASE, HOST, ORIGIN, login, shell_info

    service, client, _, calls = site
    service.store.docs["fire"]["manifest"].update(panel(NODE))
    owner = await login(client, calls)
    frame, proof = await shell_info(client, owner)
    other, _ = await shell_info(client, await login(client, calls))
    assert other != frame
    async with client.ws_connect(
        BASE + "ws", headers=owner, origin=ORIGIN, protocols=[proof]
    ) as ws:
        assert (await ws.receive_json())["t"] == "init"
        adapter = next(iter(service.clients))[stream.MEDIA]
        alias = "music"
        adapter.stream.states[ENT[alias]] = {"s": "playing"}
        key = "a" * 22
        path = "media/" + key
        adapter.sources.items[key] = media.Source(
            alias, [alias], None, {}, True, False, ICON
        )
        adapter.sources.cache[ICON] = b"thumbnail"
        response = await client.get(frame + path, headers=HOST)
        assert response.content_type == "image/jpeg"
        assert await response.read() == b"thumbnail"
        assert (await client.get(other + path, headers=HOST)).status == 404
        assert (await client.get(frame + path[::-1], headers=HOST)).status == 404
    assert (await client.get(frame + path, headers=HOST)).status == 404
