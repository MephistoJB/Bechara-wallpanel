"""Intercom with loopback HA, silent packets and no speaker or microphone."""

import asyncio
import secrets
import shutil
import subprocess
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from wallpanel import intercom
from wallpanel.auth import digest
from wallpanel.isolation import binding

USER = "b" * 32
BASE = "/dashboard/fire/intercom"
ORIGIN = "https://fire.example"
HOST = "192.168.9.1:9128"


def room(name, receiver, **changes):
    return {
        "dashboard": "fire",
        "user": USER,
        "room": name,
        "label": name.title(),
        "entity": "media_player." + name,
        "receiver": receiver,
        "volume": 12,
        "verified": True,
        "platform": "sonos",
        **changes,
    }


def live(entity):
    return {
        "entity_id": entity,
        "state": "idle",
        "attributes": {
            "supported_features": 512 | 1048576,
            "volume_level": 0.10,
            "group_members": [entity],
        },
    }


def test_destinations():
    a = room("one", "192.168.9.2", verified=False)
    b = room("two", "192.168.9.3", platform="apple_tv")
    options = {"intercom_url": "http://" + HOST, "intercom_rooms": [a, b]}
    assert [r.room for r in intercom.load(options)[1]] == ["two"]
    a["test_until"] = int(time.time()) + 600
    assert len(intercom.load(options)[1]) == 2
    a["volume"] = 16
    assert len(intercom.load(options)[1]) == 1
    a["verified"] = True
    a["entity"] = b["entity"]
    with pytest.raises(ValueError):
        intercom.load(options)
    with pytest.raises(ValueError):
        intercom.load({**options, "intercom_url": "https://external.invalid"})
    r = intercom.Room(**b)
    state = live(r.entity)
    assert intercom.isolated(r, state)
    assert not intercom.isolated(r, {**state, "state": "playing"})
    for field in (
        {"volume_level": 0.9},
        {"volume_level": None},
        {"group_members": []},
        {"group_members": [r.entity, "another"]},
        {"is_volume_muted": True},
    ):
        assert not intercom.isolated(
            r, {**state, "attributes": state["attributes"] | field}
        )


@pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="ffmpeg needed for codec boundaries"
)
@pytest.mark.parametrize("ms", [349, 350, 19999, 20000])
async def test_real_decode(monkeypatch, ms):
    # Silent Opus packets. Observe raw length before the final silence rejection.
    data = (
        await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "s16le",
                "-ar",
                "48000",
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-f",
                "webm",
                "pipe:1",
            ],
            input=bytes(96 * ms),
            capture_output=True,
            check=True,
        )
    ).stdout
    monkeypatch.setattr(intercom, "encode_wave", len)
    if 350 <= ms < 20000:
        assert await intercom.convert(data) == ms * 96
    else:
        with pytest.raises(web.HTTPUnprocessableEntity):
            await intercom.convert(data)


async def test_invalid():
    with pytest.raises(web.HTTPUnsupportedMediaType):
        await intercom.convert(b"ID3")
    with pytest.raises(web.HTTPUnprocessableEntity):
        intercom.encode_wave(bytes(48000))
    if shutil.which("ffmpeg"):
        with pytest.raises(web.HTTPUnprocessableEntity):
            await intercom.convert(b"\x1aE\xdf\xa3webmA_OPUS")


@pytest.fixture
async def harness(monkeypatch):
    cfg = [
        room("one", "192.168.9.2", platform="playbar"),
        room("two", "192.168.9.3", platform="apple_tv"),
    ]
    state = SimpleNamespace(
        control=True, calls=[], conversions=0, mode="normal", source="TV Audio"
    )
    doc = {
        "manifest": {
            "id": "fire",
            "entities": [
                {
                    "read": True,
                    "entity": r["entity"],
                    "alias": r["room"],
                    "attributes": ["group_members"],
                }
                for r in cfg
            ],
        }
    }
    session = {"access_token": "sample", "user": USER}

    async def ensure(*args):
        return session, doc, state.control

    async def player(request):
        assert request.headers.get("Authorization") == "Bearer sample"
        value = live(request.match_info["entity"])
        if state.mode in ("fallback", "manual"):
            value["attributes"]["source"] = state.source
        if state.mode == "group":
            value["attributes"]["group_members"].append("media_player.other")
        if state.mode == "revoke":
            state.control = False
        if state.mode == "missing" or (
            state.mode == "partial" and value["entity_id"] == "media_player.one"
        ):
            return web.Response(status=404)
        return web.json_response(value)

    async def play(request):
        body = await request.json()
        state.calls.append(body)
        if state.mode == "error":
            return web.Response(status=400)
        if state.mode == "timeout":
            raise TimeoutError
        if state.mode != "unfetched":
            path = urlsplit(body["media_content_id"]).path
            # Only the test peer is loopback. Keep the production RFC1918 restriction.
            state.app.clips[path.split("/")[-1][:-4]].receiver = "127.0.0.1"
            response = await state.client.get(path, headers={"Host": HOST})
            assert response.status == 200 and await response.read() == b"payload"
        if state.mode in ("fallback", "manual"):
            state.source = "Radio" if state.mode == "manual" else "Queue"
            return web.json_response(
                [
                    {
                        "entity_id": body["entity_id"],
                        "attributes": {"source": state.source},
                    }
                ]
            )
        return web.json_response([])

    async def convert(data):
        state.conversions += 1
        if state.mode == "codec":
            raise web.HTTPUnprocessableEntity()
        return b"payload"

    monkeypatch.setattr(intercom, "convert", convert)
    monkeypatch.setattr(intercom, "FETCH_WAIT", 0.025)
    mock = web.Application()
    mock.router.add_get("/api/states/{entity}", player)
    mock.router.add_post("/api/services/media_player/play_media", play)
    async with TestServer(mock) as ha, aiohttp.ClientSession() as http:
        auth = SimpleNamespace(
            origin=lambda *_: ORIGIN,
            read=lambda *_: "test",
            ensure=ensure,
            ha=str(ha.make_url("/")).rstrip("/"),
        )
        server = SimpleNamespace(
            public=web.Application(client_max_size=8192),
            http=http,
            auth=auth,
            store=SimpleNamespace(docs={"fire": doc}),
        )
        state.app = intercom.Intercom(
            server, {"intercom_url": "http://" + HOST, "intercom_rooms": cfg}
        )
        async with TestClient(TestServer(server.public)) as c:
            state.client = c

            async def submit(rooms="one", size=12000, **changes):
                headers = {
                    "Content-Type": "audio/webm;codecs=opus",
                    "Origin": ORIGIN,
                    "X-Intercom-Epoch": state.app.epoch,
                    "X-Intercom-Id": secrets.token_hex(16),
                    "X-Intercom-Rooms": rooms,
                    "X-Wallpanel-View": binding(digest("test"), doc, "socket"),
                }
                return await c.post(BASE, data=bytes(size), headers=headers | changes)

            state.submit = submit
            yield state
    assert (
        not state.app.active
        and not state.app.busy
        and not state.app.clips
        and not state.app.timers
    )


async def test_authorization(harness):
    h = harness
    for changes in (
        {"Origin": "null"},
        {"X-Intercom-Rooms": "one,one"},
        {"X-Intercom-Rooms": "bad"},
        {"X-Wallpanel-View": "stale"},
        {"X-Intercom-Epoch": "stale"},
        {"X-Intercom-Id": "bad"},
    ):
        assert (await h.submit(**changes)).status == 403
    assert (await h.submit(**{"Content-Type": "text/plain"})).status == 415
    assert (await h.submit(size=intercom.MAX_UPLOAD + 1)).status == 400
    h.control = False
    assert (await h.submit()).status == 403
    assert h.conversions == 0 and not h.calls
    assert not h.app.rooms("fire", USER, False)
    assert not h.app.rooms("fire", "a" * 32, True)
    h.control = True
    h.mode = "revoke"
    assert (await (await h.submit()).json())["results"] == {"one": "failed"}
    assert not h.calls


async def test_send_fetch_and_replay(harness, monkeypatch):
    h = harness
    monkeypatch.setattr(intercom, "CLIP_TTL", 0.25)
    nonce = {"X-Intercom-Id": "1" * 32}
    results = await (await h.submit("one,two", **nonce)).json()
    assert results["results"] == {"one": "handed", "two": "handed"}
    assert h.conversions == 1 and len(h.calls) == 2
    assert (await h.submit(**nonce)).status == 409
    assert (await (await h.submit()).json())["results"] == {"one": "busy"}
    assert len(h.calls) == 2
    for body in h.calls:
        if body["entity_id"] == "media_player.one":
            assert body["announce"] and body["extra"] == {"volume": 12}
        else:
            assert "announce" not in body and "extra" not in body
        path = urlsplit(body["media_content_id"]).path
        for headers in ({}, {"Host": HOST, "Forwarded": "for=other"}):
            assert (await h.client.get(path, headers=headers)).status == 404
        response = await h.client.get(
            path, headers={"Host": HOST, "Range": "bytes=1-3"}
        )
        assert response.status == 206 and await response.read() == b"ayl"
    await asyncio.sleep(0.28)
    assert not h.app.clips and not h.app.busy
    assert (await h.client.get(path, headers={"Host": HOST})).status == 404


@pytest.mark.parametrize(
    ("mode", "expected", "calls"),
    [
        ("group", "unavailable", 0),
        ("missing", "unavailable", 0),
        ("error", "failed", 1),
        ("unfetched", "unclear", 1),
        ("timeout", "unclear", 1),
    ],
)
async def test_failures(harness, mode, expected, calls):
    harness.mode = mode
    assert (await (await harness.submit()).json())["results"] == {"one": expected}
    assert len(harness.calls) == calls


async def test_conversion_failure(harness):
    harness.mode = "codec"
    assert (await harness.submit()).status == 422
    assert not harness.calls and not harness.app.clips


@pytest.mark.parametrize(
    ("mode", "source"), [("fallback", "Queue"), ("manual", "Radio")]
)
async def test_no_blind_tv_retry_or_switch(harness, mode, source):
    # A changed source alone is not proof of causation.
    harness.mode = mode
    assert (await (await harness.submit()).json())["results"] == {"one": "handed"}
    assert len(harness.calls) == 1 and harness.source == source


async def test_partial_failure(harness):
    harness.mode = "partial"
    assert (await (await harness.submit("one,two")).json())["results"] == {
        "one": "unavailable",
        "two": "handed",
    }
    assert (
        len(harness.calls) == 1 and harness.calls[0]["entity_id"] == "media_player.two"
    )


async def test_fifty_dispatches(harness, monkeypatch):
    # Drain every lifetime callback with a deterministic clock. Real expiry is
    # tested separately above. Replay IDs alone survive in the bounded boot cache.
    timers = []
    monkeypatch.setattr(
        harness.app, "later", lambda delay, cb, *args: timers.append((cb, args))
    )
    for _ in range(50):
        assert (await (await harness.submit()).json())["results"] == {"one": "handed"}
        while timers:
            cb, args = timers.pop()
            cb(*args)
        assert not harness.app.active and not harness.app.busy and not harness.app.clips
    assert harness.conversions == 50 and len(harness.calls) == 50


def test_trial_also_caps_possible_sonos_fallback():
    r = intercom.Room(
        **room("one", "192.168.9.2", platform="playbar", volume=10, verified=False)
    )
    sample = live(r.entity)
    assert intercom.isolated(r, sample)
    for level in (None, 0.11, 0.99, False):
        sample["attributes"]["volume_level"] = level
        assert not intercom.isolated(r, sample)
