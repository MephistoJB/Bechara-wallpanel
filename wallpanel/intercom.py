"""Private, bounded, in-memory push-to-talk transport. No playback retries."""

import asyncio
import io
import ipaddress
import os
import re
import secrets
import sys
import time
import wave
from dataclasses import dataclass

from aiohttp import ClientError, web

from .auth import digest, rpc
from .isolation import binding

MAX_UPLOAD = 1024 * 1024
RATE = 48000
PLAY_MEDIA = 512
MEDIA_ANNOUNCE = 1048576
CLIP_TTL = 32
FETCH_WAIT = 3
NETWORKS = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12")
)


def local(value):
    address = ipaddress.IPv4Address(value)
    return any(address in net for net in NETWORKS)


@dataclass(frozen=True)
class Room:
    dashboard: str
    user: str
    room: str
    label: str
    entity: str
    platform: str
    volume: int
    receiver: str
    verified: bool
    test_until: int = 0
    extended_trial: bool = False
    temporary_volume: bool = False


def load(options):
    """Never infer device eligibility from general media-player permissions."""
    url = options.get("intercom_url") or ""
    if not url:
        return "", ()
    match = re.fullmatch(r"http://([0-9.]+):9128", url)
    if not match or not local(match[1]):
        raise ValueError
    rooms = []
    rows = options.get("intercom_rooms", [])
    now = time.time()
    for row in rows:
        r = Room(**row)
        if not (
            re.fullmatch(r"[a-z][a-z0-9_]{0,31}", r.room)
            and re.fullmatch(r"[0-9a-f]{32}", r.user)
            and re.fullmatch(r"media_player\.[a-z0-9_]{1,240}", r.entity)
            and r.label.isprintable()
            and 0 < len(r.label.strip()) <= 40
            and r.platform in ("sonos", "playbar", "apple_tv")
            and type(r.volume) is int
            and 1 <= r.volume <= 30
            and type(r.verified) is bool
            and type(r.test_until) is int
            and type(r.extended_trial) is bool
            and type(r.temporary_volume) is bool
            and (not r.temporary_volume or (r.verified and r.platform == "apple_tv"))
            and local(r.receiver)
        ):
            raise ValueError
        # An extended trial is exclusive, quieter and never a permanent grant.
        if r.extended_trial:
            if len(rows) != 1 or r.verified or r.volume > 10:
                raise ValueError
            if not now < r.test_until <= now + 14 * 3600:
                continue
        elif not r.verified and not (
            r.volume <= 15 and now < r.test_until <= now + 900
        ):
            continue
        for other in rooms:
            if other.dashboard == r.dashboard and (
                (
                    other.room == r.room
                    and (
                        other.user == r.user
                        or other.entity != r.entity
                        or other.label != r.label
                    )
                )
                or (
                    other.room != r.room
                    and (other.entity == r.entity or other.label == r.label)
                )
            ):
                raise ValueError
            if (
                other.entity == r.entity
                and (other.receiver, other.platform, other.temporary_volume)
                != (r.receiver, r.platform, r.temporary_volume)
                or other.entity != r.entity
                and other.receiver == r.receiver
                and (r.platform != "apple_tv" or other.platform != "apple_tv")
            ):
                raise ValueError
        rooms.append(r)
    return url, tuple(rooms)


async def convert(data, gain=True, boost=8):
    """Decode a single WebM Opus audio stream into bounded mono PCM in a child."""
    if (
        not data.startswith(b"\x1aE\xdf\xa3")
        or b"webm" not in data[:128]
        or b"A_OPUS" not in data[:8192]
    ):
        raise web.HTTPUnsupportedMediaType()
    command, kwargs = [], {}
    if sys.platform == "linux":
        command = ["prlimit", "--as=805306368", "--cpu=3", "--core=0", "--"]
        if os.getuid() == 0:
            kwargs.update(user=65534, group=65534, extra_groups=[])
    # No inherited HA credentials, other protocols, file names or diagnostic logs.
    makeup = 2.5 if boost == 8 else 10 ** (boost / 20)
    compressor = (
        f"acompressor=threshold=0.16:ratio=4:attack=5:release=180:makeup={makeup},"
        if gain
        else ""
    )
    proc = await asyncio.create_subprocess_exec(
        *command,
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-xerror",
        "-max_alloc",
        "16777216",
        "-protocol_whitelist",
        "pipe",
        "-threads",
        "1",
        "-f",
        "webm",
        "-c:a",
        "opus",
        "-i",
        "pipe:0",
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(RATE),
        "-filter_threads",
        "1",
        "-af",
        # Gain below the speech threshold, compression above it and a
        # look-ahead peak ceiling. Keep the original duration and mono layout.
        "asetpts=N/SR/TB,highpass=f=85,"
        f"{compressor}"
        "alimiter=limit=0.89:attack=5:release=60:level=false:latency=true",
        "-t",
        "20.1",
        "-f",
        "s16le",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": os.environ["PATH"], "OPENBLAS_NUM_THREADS": "1"},
        **kwargs,
    )
    try:
        async with asyncio.timeout(4):
            pcm, _ = await proc.communicate(data)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode or not 2 * RATE * 0.35 <= len(pcm) < 2 * RATE * 20:
        raise web.HTTPUnprocessableEntity()
    return encode_wave(pcm)


def encode_wave(pcm):
    if not pcm.strip(b"\0"):
        raise web.HTTPUnprocessableEntity()
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        file.writeframes(pcm)
    return output.getvalue()


async def output_confirmed(api, entity):
    """Only an explicit single output matching the AirPlay receiver qualifies."""
    try:
        async with asyncio.timeout(2):
            data = await api("wallpanel_airplay_probe/inspect", entity_id=entity)
        return (
            isinstance(data, dict)
            and data.get("status") == "single"
            and type(data.get("count")) is int
            and data["count"] == 1
            and data.get("airplay_id_available") is True
            and data.get("airplay_match") is True
        )
    except (TimeoutError, ClientError, OSError, web.HTTPException, ValueError):
        return False


def isolated(room, state, *, confirmed=False):
    attrs = state.get("attributes", {})
    if not (
        state.get("entity_id") == room.entity
        and state.get("state") in ("idle", "playing", "paused", "on", "buffering")
        and (
            attrs.get("group_members") == [room.entity]
            or (
                room.platform == "apple_tv"
                and confirmed
                and attrs.get("group_members") is None
            )
        )
        and attrs.get("supported_features", 0) & PLAY_MEDIA
        and not attrs.get("is_volume_muted")
    ):
        return False
    # A rejected Sonos AudioClip can fall back to normal playback at the
    # current player volume. Never exceed a trial's cap on that path either.
    if not room.verified:
        level = attrs.get("volume_level")
        if type(level) not in (int, float) or not 0 < level <= room.volume / 100:
            return False
    if room.platform == "apple_tv":
        # No announce-volume override on RAOP. Never alter someone else's stream.
        level = attrs.get("volume_level")
        return (
            state["state"] in ("idle", "on")
            and type(level) in (int, float)
            and 0 < level <= (1 if room.temporary_volume else room.volume / 100)
        )
    return bool(attrs["supported_features"] & MEDIA_ANNOUNCE)


@dataclass
class Clip:
    data: bytes
    receiver: str
    expires: float
    fetched: asyncio.Event
    reads: int = 0
    fetched_at: float | None = None


def airplay_audio(audio):
    # Both conversion and diagnostics produce canonical mono PCM16 WAV.
    pcm = bytes(2 * RATE * 800 // 1000) + audio[44:]
    return encode_wave(pcm), len(pcm) / (2 * RATE)


class AirPlayVolume:
    def __init__(self, app, room, api, headers, state):
        self.app, self.room, self.api, self.headers = app, room, api, headers
        self.original = state["attributes"]["volume_level"]
        self.target = room.volume / 100

    async def set_level(self, level):
        async with self.app.server.http.post(
            self.api + "services/media_player/volume_set",
            json={"entity_id": self.room.entity, "volume_level": level},
            headers=self.headers,
            allow_redirects=False,
            timeout=3,
        ) as res:
            if res.status != 200:
                raise ValueError

    async def ready(self, level, seconds):
        # Only while a transfer is active. Never change groups or interrupt media.
        async with asyncio.timeout(seconds):
            while True:
                async with self.app.server.http.get(
                    self.api + "states/" + self.room.entity,
                    headers=self.headers,
                    allow_redirects=False,
                    timeout=2,
                ) as res:
                    if res.status != 200:
                        return False
                    state = await res.json()
                current = state.get("attributes", {}).get("volume_level")
                if current == level and isolated(self.room, state, confirmed=True):
                    return await self.app.confirm_output(self.room)
                if current not in (self.original, self.target):
                    return False
                await asyncio.sleep(0.4)

    async def restore(self, clip, duration):
        if clip is not None:
            # Even a timed-out service may have started playback. Keep the
            # original level untouched until the last possible fetch is past.
            if clip.fetched_at is None:
                try:
                    await asyncio.wait_for(
                        clip.fetched.wait(), max(0, clip.expires - time.monotonic())
                    )
                except TimeoutError:
                    pass
            if clip.fetched_at is not None:
                await asyncio.sleep(
                    max(0, clip.fetched_at + duration + 2 - time.monotonic())
                )
            clip.expires = time.monotonic()
        if not await self.ready(self.target, 9):
            return False
        await self.set_level(self.original)
        return await self.ready(self.original, 5)


class Intercom:
    def __init__(self, server, options):
        self.server = server
        self.epoch = secrets.token_hex(16)
        self.seen, self.busy, self.active, self.clips = set(), set(), set(), {}
        try:
            self.url, self.targets = load(options)
        except (ValueError, TypeError, AttributeError):
            self.url, self.targets = "", ()
        from .intercom_admin import Management

        self.management = Management(self)
        server.public.router.add_post("/dashboard/{key}/intercom", self.upload)
        server.public.router.add_get("/intercom/{token}.wav", self.fetch)
        server.public.on_cleanup.append(self.cleanup)
        self.timers = set()

    async def cleanup(self, app):
        for handle in self.timers:
            handle.cancel()
        self.timers.clear()
        self.clips.clear()
        self.busy.clear()

    def later(self, delay, callback, *args):
        def expire():
            self.timers.discard(timer)
            callback(*args)

        timer = asyncio.get_running_loop().call_later(delay, expire)
        self.timers.add(timer)

    def labels(self, key):
        return {r.room: r.label for r in self.targets if r.dashboard == key}

    def rooms(self, key, user, control, *, potential=False):
        targets = self.management.original if potential else self.targets
        if not control or not targets:
            return {}
        manifest = self.server.store.docs[key]["manifest"]
        aliases = {
            e["entity"]: e["alias"]
            for e in manifest.get("entities", [])
            if e.get("read") and "group_members" in e.get("attributes", [])
        }
        return {
            r.room: aliases[r.entity]
            for r in targets
            if r.dashboard == key
            and r.user == user
            and r.entity in aliases
            and (r.verified or r.test_until > time.time())
        }

    async def fetch(self, request):
        token = request.match_info["token"]
        clip = self.clips.get(token)
        if not (
            clip
            and request.remote == clip.receiver
            and time.monotonic() < clip.expires
            and request.headers.getall("Host", []) == [self.url[7:]]
            and not any(
                k.lower().startswith(("forwarded", "x-forwarded", "x-real-ip"))
                for k in request.headers
            )
            and request.raw_path == f"/intercom/{token}.wav"
            and clip.reads < 8
        ):
            raise web.HTTPNotFound()
        data = clip.data
        headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
        status = 200
        if "Range" in request.headers:
            try:
                part = request.http_range
            except ValueError:
                raise web.HTTPRequestRangeNotSatisfiable() from None
            start, end, _ = part.indices(len(data))
            if start >= end:
                raise web.HTTPRequestRangeNotSatisfiable()
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end - 1}/{len(data)}"
            data = data[start:end]
        if request.method == "GET":
            clip.reads += 1
            if clip.fetched_at is None:
                clip.fetched_at = time.monotonic()
            clip.fetched.set()
        return web.Response(
            body=data, status=status, headers=headers, content_type="audio/wav"
        )

    async def upload(self, request):
        key = request.match_info["key"]
        auth = self.server.auth
        origin = auth.origin(request, key)
        h = request.headers
        if not (
            origin.startswith("https://")
            and h.getall("Origin", []) == [origin]
            and request.raw_path == f"/dashboard/{key}/intercom"
            and h.getall("X-Intercom-Epoch", []) == [self.epoch]
        ):
            raise web.HTTPForbidden()
        sid = digest(auth.read(request, key, "sid"))
        session, doc, control = await auth.ensure(sid, key, origin)
        names = h.get("X-Intercom-Rooms", "").split(",")
        nonce = h.get("X-Intercom-Id", "")
        if not (
            1 <= len(names) <= 7
            and len(set(names)) == len(names)
            and re.fullmatch("[a-f0-9]{32}", nonce)
            and all(
                len(h.getall(k, [])) == 1 for k in ("X-Intercom-Rooms", "X-Intercom-Id")
            )
            and h.getall("X-Wallpanel-View", []) == [binding(sid, doc, "socket")]
            and set(names) <= self.rooms(key, session["user"], control).keys()
        ):
            raise web.HTTPForbidden()
        targets = {
            r.room: r
            for r in self.targets
            if r.user == session["user"] and r.dashboard == key and r.room in names
        }
        if len(targets) > 1 and (
            not self.management.settings["multi"]
            or not all(r.verified for r in targets.values())
        ):
            raise web.HTTPForbidden()
        if nonce in self.seen:
            raise web.HTTPConflict()
        if len(self.active) >= 2 or sid in self.active or len(self.seen) >= 65536:
            raise web.HTTPTooManyRequests()
        if request.content_type != "audio/webm" or "Content-Encoding" in h:
            raise web.HTTPUnsupportedMediaType()
        if not request.content_length or request.content_length > MAX_UPLOAD:
            raise web.HTTPBadRequest()
        self.active.add(sid)
        try:
            async with asyncio.timeout(4):
                data = await request.content.readexactly(request.content_length)
            settings = self.management.settings
            if settings["gain"] and settings["boost"] == 8:
                audio = await convert(data)
            else:
                audio = await convert(data, settings["gain"], settings["boost"])
            if nonce in self.seen:
                raise web.HTTPConflict()
            self.seen.add(nonce)

            async def allowed(room):
                async with asyncio.timeout(1):
                    s, d, c = await auth.ensure(sid, key, origin)
                return (
                    s is session
                    and h["X-Intercom-Epoch"] == self.epoch
                    and d is doc
                    and room.room in self.rooms(key, s["user"], c)
                    and request.transport is not None
                    and not request.transport.is_closing()
                )

            results = await asyncio.gather(
                *(self.send(r, audio, session, allowed) for r in targets.values())
            )
            for room, result in zip(targets.values(), results):
                self.management.record(room, doc["manifest"].get("name", key), result)
            return web.json_response({"results": dict(zip(targets, results))})
        finally:
            self.active.discard(sid)

    async def confirm_output(self, room):
        async with asyncio.timeout(3):
            async with rpc(
                self.server.http,
                "ws://supervisor/core/websocket",
                self.server.supervisor,
            ) as query:
                return await output_confirmed(query, room.entity)

    async def send(self, room, audio, session, allowed):
        if room.entity in self.busy:
            return "busy"
        self.busy.add(room.entity)
        sent = handed = False
        volume = None
        pod = room.platform == "apple_tv"
        duration = 0
        clip = None
        try:
            if session is None:
                api, token = "http://supervisor/core/api/", self.server.supervisor
            else:
                api, token = self.server.auth.ha + "/api/", session["access_token"]
            http = self.server.http
            headers = {"Authorization": "Bearer " + token}
            async with http.get(
                api + "states/" + room.entity,
                headers=headers,
                allow_redirects=False,
                timeout=2,
            ) as res:
                if res.status != 200:
                    return "unavailable"
                state = await res.json()
                confirmed = False
                if room.platform == "apple_tv":
                    confirmed = await self.confirm_output(room)
                    if not confirmed:
                        return "unavailable"
                if not isolated(room, state, confirmed=confirmed):
                    return "unavailable"
            if not await allowed(room):
                return "failed"
            if pod:
                audio, duration = airplay_audio(audio)
                if (
                    room.temporary_volume
                    and state["attributes"]["volume_level"] != room.volume / 100
                ):
                    volume = AirPlayVolume(self, room, api, headers, state)
                    await volume.set_level(volume.target)
                    if not await volume.ready(volume.target, 5) or not await allowed(
                        room
                    ):
                        return "failed"
            token = secrets.token_urlsafe(24)
            clip = Clip(
                audio, room.receiver, time.monotonic() + CLIP_TTL, asyncio.Event()
            )
            self.clips[token] = clip
            self.later(CLIP_TTL, self.clips.pop, token, None)
            payload = {
                "entity_id": room.entity,
                "media_content_id": f"{self.url}/intercom/{token}.wav",
                "media_content_type": "music",
            }
            if room.platform != "apple_tv":
                payload.update(announce=True, extra={"volume": room.volume})
            sent = True
            async with http.post(
                api + "services/media_player/play_media",
                json=payload,
                headers=headers,
                allow_redirects=False,
                timeout=duration + 18 if pod else 5,
            ) as res:
                if res.status != 200:
                    self.clips.pop(token, None)
                    if pod:
                        clip.expires = time.monotonic()
                    return "failed" if 400 <= res.status < 500 else "unclear"
            await asyncio.wait_for(clip.fetched.wait(), FETCH_WAIT)
            handed = True
        except (
            TimeoutError,
            ClientError,
            OSError,
            web.HTTPException,
            ValueError,
            TypeError,
            AttributeError,
        ):
            return "unclear" if sent else "failed"
        finally:
            restored = True
            try:
                if volume is not None:
                    restored = await volume.restore(clip if sent else None, duration)
            except (
                TimeoutError,
                ClientError,
                OSError,
                web.HTTPException,
                ValueError,
                TypeError,
                AttributeError,
            ):
                restored = False
            if sent:
                remaining = max(0, clip.expires - time.monotonic())
                if pod and clip.fetched_at is not None:
                    remaining = max(
                        remaining, clip.fetched_at + duration + 2 - time.monotonic()
                    )
                if handed and room.platform != "apple_tv":
                    # Mono PCM16 from encode_wave. Round up by including the
                    # header, and allow one second for speaker buffering.
                    remaining = min(remaining, 1 + len(audio) / (2 * RATE))
                self.later(remaining, self.busy.discard, room.entity)
            else:
                self.busy.discard(room.entity)
        return "handed" if restored else "unclear"
