"""Opt-in player controls on the dashboard's single, user-authenticated HA socket."""

import asyncio
import ipaddress
import math
import re
import secrets
import socket
import time
from dataclasses import dataclass

from aiohttp import (
    ClientError,
    ClientSession,
    ClientTimeout,
    DummyCookieJar,
    TCPConnector,
    web,
)
from PIL import Image
from yarl import URL

# HA MediaPlayerEntityFeature and service names. The client never supplies either.
CONTROLS = {
    "pause": (1, "media_pause"),
    "seek": (2, "media_seek"),
    "volume": (4, "volume_set"),
    "mute": (8, "volume_mute"),
    "previous": (16, "media_previous_track"),
    "next": (32, "media_next_track"),
    "play": (16384, "media_play"),
}
LEGACY = {service: op for op, (_, service) in CONTROLS.items()}
GROUPING = 524288
BROWSE = 131072
PLAY_MEDIA = 512
APPLE_MUSIC = "media-source://sonos_web_bridge/apple_music"
OPERATIONS = set(CONTROLS) | {"group", "browse", "search", "start"}
UNAVAILABLE = (None, "unknown", "unavailable", "")


class MediaError(ValueError):
    """Only these local codes are ever sent to the browser."""


def require(condition, code="denied"):
    if not condition:
        raise MediaError(code)


def validate(manifest):
    if "media" not in manifest:
        return
    config = manifest["media"]
    require(
        isinstance(config, dict)
        and config.keys() <= {"bedroom", "sonos", "pods", "sources"}
    )
    sonos, pods = config["sonos"], config["pods"]
    require(isinstance(sonos, list) and isinstance(pods, list))
    aliases = sonos + pods
    require(1 <= len(aliases) <= 16 and len(set(aliases)) == len(aliases))
    require(config["bedroom"] in sonos)
    rows = {r["alias"]: r for r in manifest["entities"]}
    entities = set()
    for alias in aliases:
        row = rows[alias]
        require(
            row["entity"].startswith("media_player.")
            and row.get("read")
            and row.get("control")
            and row.get("transform") == "media"
            and "supported_features" in row.get("attributes", [])
            and (alias in pods or "group_members" in row["attributes"])
            and row["entity"] not in entities
        )
        entities.add(row["entity"])
    if "sources" in config:
        validate_sources(config["sources"])


def number(n):
    return type(n) in (float, int) and math.isfinite(n)


def service(name, entity, **params):
    return {
        "type": "call_service",
        "domain": "media_player",
        "service": name,
        "target": {"entity_id": entity},
        "service_data": params,
    }


class Media:
    """Short-lived RPCs multiplexed through Stream.connected, never replayed."""

    def __init__(self, stream, manifest, control):
        config = manifest["media"]
        self.stream, self.control = stream, control
        self.manifest = manifest
        self.bedroom, self.sonos = config["bedroom"], set(config["sonos"])
        allow = self.sonos.union(config["pods"])
        self.players = {
            r["alias"]: r["entity"] for r in stream.rows if r["alias"] in allow
        }
        self.aliases = {v: k for k, v in self.players.items()}
        self.pending = {}
        self.tasks = set()
        self.changed = asyncio.Event()
        self.grouping = False
        self.sources = Sources(self, config.get("sources"))

    def attrs(self, alias, feature=0):
        require(alias in self.players)
        player = self.stream.states.get(self.players[alias], {})
        require(player.get("s") not in UNAVAILABLE, "unavailable")
        attrs = player.get("a", {})
        if feature:
            flags = attrs.get("supported_features")
            require(type(flags) is int and flags >= 0 and flags & feature)
        return attrs

    def members(self, alias):
        if alias not in self.sonos:
            return [alias]
        group = self.attrs(alias).get("group_members")
        require(isinstance(group, list) and 1 <= len(group) <= len(self.sonos), "stale")
        keys = [self.aliases.get(k) for k in group]
        require(
            alias in keys and set(keys) <= self.sonos and len(set(keys)) == len(keys),
            "stale",
        )
        return keys

    def project(self, alias, value):
        if alias not in self.players or value is None:
            return
        for field, attr in value.items():
            if isinstance(attr, str) and "://" in attr:
                value[field] = None
        if "group_members" in value:
            try:
                value["group_members"] = self.members(alias)
            except MediaError:
                value["group_members"] = None

    def group(self, alias):
        keys = self.members(alias)
        for k in keys:
            other = self.members(k)
            require(keys[0] == other[0] and set(other) == set(keys), "stale")
        require(alias == self.bedroom or self.bedroom not in keys)
        return keys

    def target(self, alias, op):
        # Even when the bedroom is a follower, volume and mute stay local.
        if op in ("volume", "mute"):
            return alias
        require(not self.grouping, "busy")
        return self.group(alias)[0]

    def command(self, alias, op, value):
        target = self.target(alias, op)
        feature, name = CONTROLS[op]
        attrs = self.attrs(target, feature)
        data = {}
        if op == "volume":
            require(number(value) and 0 <= value <= 1)
            data["volume_level"] = value
        elif op == "mute":
            require(type(value) is bool)
            data["is_volume_muted"] = value
        elif op == "seek":
            duration = attrs.get("media_duration")
            require(
                number(value)
                and number(duration)
                and duration > 0
                and attrs.get("media_content_type")
                not in ("channel", "radio", "stream")
                and 0 <= value <= duration
            )
            data["seek_position"] = value
        else:
            require(value is None)
        return service(name, self.players[target], **data)

    def main_command(self, payload):
        """Apply the same checks to pre-existing action IDs targeting opted-in rows."""
        alias = self.aliases.get(payload["target"]["entity_id"])
        if not alias:
            return payload
        require(self.control)
        name = payload["service"]
        if name in ("volume_up", "volume_down"):
            self.attrs(alias, 1024 | 4)  # VOLUME_STEP or VOLUME_SET
            return payload
        if name == "media_play_pause":
            target = self.target(alias, "play")
            state = self.stream.states[self.players[target]]["s"]
            op = "pause" if state == "playing" else "play"
        else:
            op = LEGACY[name]
        return self.command(alias, op, payload["service_data"].get("volume_level"))

    async def call(self, payload):
        stream = self.stream
        require(stream.valid() and stream.stats["online"], "offline")
        stream.serial += 1
        serial = stream.serial
        response = self.pending[serial] = asyncio.get_running_loop().create_future()
        try:
            await stream.ha.send_json(dict(payload, id=serial))
            result = await response
        finally:
            self.pending.pop(serial, None)
        require(stream.valid() and stream.stats["online"], "offline")
        if not result.get("success"):
            error = result.get("error")
            if isinstance(error, dict) and error.get("code") in (
                "unauthorized",
                "forbidden",
            ):
                self.sources.folders.clear()
                raise MediaError("denied")
            raise MediaError("failed")
        return result.get("result")

    def reply(self, msg):
        future = self.pending.get(msg["id"])
        if future and not future.done():
            future.set_result(msg)

    async def readback(self, coordinator, expected, removed):
        # A service success may precede the subscribe_entities event.
        while True:
            self.changed.clear()
            try:
                members = self.group(
                    coordinator if self.bedroom not in expected else self.bedroom
                )
                if (
                    members[0] == coordinator
                    and set(members) == expected
                    and all(self.members(k) == [k] for k in removed)
                ):
                    return
            except MediaError:
                pass  # The two sides of a group can arrive in separate deltas.
            await self.changed.wait()

    async def regroup(self, alias, value):
        require(
            alias in self.sonos
            and isinstance(value, dict)
            and value.keys() == {"before", "after"}
        )
        require(not self.grouping, "busy")
        before, after = value["before"], value["after"]
        for keys in (before, after):
            require(
                isinstance(keys, list)
                and keys
                and set(keys) <= self.sonos
                and len(set(keys)) == len(keys)
            )
        require(before[0] == after[0])
        current = self.group(alias)
        require(before[0] == current[0] and set(before) == set(current), "stale")
        coordinator = before[0]
        added = [k for k in after if k not in before]
        removed = [k for k in before if k not in after]
        require(added or removed)
        for k in set(before + after):
            self.attrs(k, GROUPING)
        for k in added:
            require(self.members(k) == [k], "stale")
        self.grouping = True
        try:
            expected = set(before) - set(removed)
            if removed:
                await self.call(service("unjoin", [self.players[k] for k in removed]))
                await self.readback(coordinator, expected, removed)
            if added:
                for k in added:
                    require(self.members(k) == [k], "stale")
                    self.attrs(k, GROUPING)
                self.attrs(coordinator, GROUPING)
                await self.call(
                    service(
                        "join",
                        self.players[coordinator],
                        group_members=[self.players[k] for k in added],
                    )
                )
                await self.readback(coordinator, set(after), removed)
        finally:
            self.grouping = False

    async def dispatch(self, request):
        alias, op, seq = request["id"], request.get("op"), request.get("seq")
        if (
            type(seq) is not int
            or not 1 <= seq <= 2147483647
            or not isinstance(op, str)
            or op not in OPERATIONS
        ):
            await self.stream.ack(alias, "denied")
            return
        response = {"t": "media", "op": op, "seq": seq, "id": alias}
        if len(self.tasks) + len(self.stream.pending) >= 8:
            await self.stream.send(**response, ok=False, error="busy")
            return
        task = asyncio.create_task(self.handle(request, response))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def handle(self, request, response):
        alias, op = response["id"], response["op"]
        followup = None
        try:
            require(
                request.keys() <= {"t", "id", "seq", "op", "value"}
                and alias in self.players
            )
            require(self.stream.stats["online"], "offline")
            require(self.control or op in ("browse", "search"))
            async with asyncio.timeout(30 if op in ("search", "start") else 15):
                value = request.get("value")
                if op == "group":
                    await self.regroup(alias, value)
                elif op in ("browse", "search", "start"):
                    followup = await self.sources.handle(response, value)
                else:
                    await self.call(self.command(alias, op, value))
            response["ok"] = True
        except MediaError as exc:
            response.update(ok=False, error=str(exc))
        except TimeoutError:
            response.update(ok=False, error="timeout")
        except (ClientError, OSError):
            response.update(ok=False, error="offline")
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
        ):
            response.update(ok=False, error="denied")
        if not response["ok"]:
            self.stream.stats["errors"] += 1
        await self.stream.send(**response)
        if followup and response["ok"]:
            await self.sources.append_library(*followup)

    async def disconnect(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.sources.clear()


def validate_sources(spec):
    require(isinstance(spec, dict))
    hosts = spec.get("image_hosts", [])
    require(isinstance(hosts, list) and len(hosts) <= 16)
    for host in hosts:
        require(
            re.fullmatch(
                r"is[1-5]-ssl\.mzstatic\.com|store-03[357]\.blobstore\.apple\.com",
                host,
            )
        )
    require(spec.keys() - {"image_hosts"} == {"node"})
    node = spec["node"]
    require(
        isinstance(node, dict)
        and node.keys() == {"media_content_type", "media_content_id"}
    )
    require(re.fullmatch(r"[a-zA-Z0-9_./+-]{1,128}", node["media_content_type"]))
    require(
        re.fullmatch(
            r"media-source://[a-zA-Z0-9_./+-]{1,1024}", node["media_content_id"]
        )
    )
    require(".." not in node["media_content_id"])


def display(value):
    """Do not project source URLs, signed paths or credentials."""
    if (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and not re.search(
            r"(?i)://|(?:token|authSig|api_key)=|^Bearer |^eyJ[\w-]+\.", value
        )
    ):
        return value


def reference(row):
    kind, key = row["media_content_type"], row["media_content_id"]
    require(
        isinstance(kind, str)
        and 0 < len(kind) <= 128
        and isinstance(key, str)
        and len(key) <= 4096,
        "unavailable",
    )
    return {"media_content_type": kind, "media_content_id": key}


@dataclass(slots=True)
class Source:
    alias: str
    members: list
    parent: dict | str
    ref: dict
    play: bool
    expand: bool
    image: str | None
    library: bool = False

    @property
    def identity(self):
        return (self.ref["media_content_type"], self.ref["media_content_id"])


@dataclass(slots=True)
class Folder:
    expires: float
    meta: dict
    rows: list[tuple[Source, dict]]


@dataclass(slots=True)
class Search:
    query: str
    expires: float
    path: list
    entries: dict
    output: list


def public_socket(address):
    """Verify the actual destination at connect time, including DNS retries."""
    family, kind, proto, _, sockaddr = address
    addr = ipaddress.ip_address(sockaddr[0])
    if (
        family != socket.AF_INET
        or addr.version != 4
        or sockaddr[1] != 443
        or not addr.is_global
        or addr.is_reserved
        or addr.is_multicast
    ):
        raise OSError("Unzulässiges Bildziel")
    return socket.socket(family, kind, proto)


async def artwork(url):
    # No HA headers, redirects, cookies, proxies, or compressed response streams.
    async with (
        ClientSession(
            connector=TCPConnector(family=socket.AF_INET, socket_factory=public_socket),
            cookie_jar=DummyCookieJar(),
            auto_decompress=False,
            trust_env=False,
            timeout=ClientTimeout(total=7),
        ) as client,
        client.get(
            url, allow_redirects=False, headers={"Accept-Encoding": "identity"}
        ) as response,
    ):
        require(response.status == 200)
        body = bytearray()
        async for part in response.content.iter_chunked(65536):
            require(len(body) + len(part) <= 2000000)
            body.extend(part)
        return bytes(body)


class Sources:
    """Expose only the configured HA node and opaque handles for its descendants."""

    def __init__(self, media, spec):
        self.media = media
        self.spec = spec
        self.slots = asyncio.Semaphore(3)
        self.clear()

    def clear(self):
        self.items = {}
        self.path = []
        self.search = None
        self.followup = None
        self.can_search = False
        self.current = None
        self.generation = 0
        self.signal = None
        self.cache = {}
        self.folders = {}

    def advance(self):
        self.generation += 1
        if self.followup:
            self.followup.cancel()
            self.followup = None

    async def invalidate(self):
        self.folders.clear()
        self.signal = None
        self.items.clear()
        self.path.clear()
        self.search = None
        self.can_search = False
        self.advance()
        current, self.current = self.current, None
        if current:
            await self.media.stream.send(**current, ok=False, error="changed")

    async def changed(self):
        if self.signal and self.signal != self.signature(self.signal[0]):
            await self.invalidate()

    def signature(self, alias, members=None):
        try:
            a = self.media.attrs(alias, BROWSE)
            return (
                alias,
                members or self.media.group(alias),
                a.get("source_list"),
            )
        except MediaError:
            return None

    def folder(self, key):
        # Per connection, one room/group at a time. Hits update LRU order
        # without extending the lifetime of the original HA response.
        now = time.monotonic()
        for old, folder in list(self.folders.items()):
            if folder.expires <= now:
                del self.folders[old]
        if key in self.folders:
            self.folders[key] = self.folders.pop(key)
            return self.folders[key]

    def remember(self, key, meta, rows):
        if not rows:
            return
        count = len(rows) + sum(len(f.rows) for f in self.folders.values())
        while len(self.folders) >= 8 or count > 512:
            count -= len(self.folders.pop(next(iter(self.folders))).rows)
        self.folders[key] = Folder(time.monotonic() + 60, meta, rows)

    async def listing(self, alias, parent, meta=None, *, library=False):
        # Search is scoped to the same configured HA node as the root listing.
        # Never pass client-supplied media IDs or entity IDs to Home Assistant.
        search = isinstance(parent, str)
        self.media.attrs(alias, BROWSE)
        node = self.spec["node"]
        if search:
            query = {
                "type": "media_source/search_media",
                "media_content_id": APPLE_MUSIC + "/library_search"
                if library
                else node["media_content_id"],
                "search_query": parent,
            }
        else:
            query = dict(
                parent or node,
                entity_id=self.media.players[alias],
                type="media_player/browse_media",
            )
        result = await self.media.call(query)
        if meta is not None:
            meta["can_search"] = result.get("can_search") is True
            hidden = result.get("not_shown")
            if type(hidden) is int and hidden > 0:
                meta["not_shown"] = hidden
        rows = result.get("result" if search else "children")
        require(isinstance(rows, list) and len(rows) <= 512, "unavailable")
        return rows

    def entry(self, alias, group, parent, row):
        require(
            display(row["title"])
            and type(row["can_play"]) is bool
            and type(row["can_expand"]) is bool,
            "unavailable",
        )
        disabled = bool(row.get("disabled"))
        return Source(
            alias,
            group,
            parent,
            reference(row),
            row["can_play"] and not disabled,
            row["can_expand"] and not disabled,
            self.art(alias, row.get("thumbnail")),
        )

    async def play(self, alias, members, item):
        generation = self.generation
        # A second Apple Music search can take many seconds. Immediately usable
        # search results are scoped to this room and expire after one minute.
        if not (
            self.search
            and item.parent == self.search.query
            and time.monotonic() < self.search.expires
        ):
            # Never authorize playback from a directory snapshot.
            if isinstance(item.parent, dict):
                self.folders.pop(self.folder_key(item.parent), None)
            rows = await self.listing(alias, item.parent, library=item.library)
            require(
                any(
                    reference(row) == item.ref
                    and row.get("can_play") is True
                    and not row.get("disabled")
                    for row in rows
                ),
                "stale",
            )
        require(
            generation == self.generation
            and self.media.group(alias) == members
            and not self.media.grouping,
            "stale",
        )
        self.media.attrs(members[0], PLAY_MEDIA)
        await self.media.call(
            service("play_media", self.media.players[members[0]], **item.ref)
        )

    async def handle(self, response, value):
        alias, op = response["id"], response["op"]
        require(alias in self.media.sonos)
        require(self.spec, "unavailable")
        require(value is None or isinstance(value, str))
        require(
            self.media.stream.valid() and self.media.stream.stats["online"], "offline"
        )
        members = self.media.group(alias)
        signal = self.signature(alias, members)
        require(signal)
        path = []
        if op == "search":
            require(self.can_search and self.current and self.current["id"] == alias)
            require(
                value and len(value) <= 128 and value.isprintable() and value.strip()
            )
            parent = value.strip()
            path = list(self.path)
            # A search can be opened from any folder. Keep the chain for Back.
            if (
                self.search
                and parent == self.search.query
                and path
                and self.items[path[-1]].parent == parent
            ):
                path = list(self.search.path)
                if time.monotonic() < self.search.expires:
                    self.advance()
                    self.path = path
                    self.items = self.search.entries.copy()
                    self.current = response.copy()
                    response.update(items=self.search.output, can_search=True)
                    return
        elif op == "browse" and value is None:
            parent = self.spec["node"]
            if signal != self.signal:
                self.folders.clear()
            self.signal = signal
            self.items.clear()
            self.path.clear()
            self.search = None
            self.current = None
            self.can_search = False
        else:
            item = self.items.get(value)
            require(item and item.alias == alias and item.members == members, "stale")
            if op == "start":
                require(item.play and value not in self.path)
                self.advance()
                await self.play(alias, members, item)
                return
            require(item.expand)
            if value in self.path:
                path = self.path[: self.path.index(value) + 1]
            else:
                path = [*self.path, value]
            require(len(path) <= 32, "unavailable")
            parent = item.ref

        self.advance()
        generation = self.generation
        # Revoke the old listing before awaiting HA. Only Back may still use
        # the previous folder handles while the next selection is loading.
        self.items = {key: self.items[key] for key in path}
        self.path = path
        require(self.signal == signal, "stale")
        key = self.folder_key(parent) if op == "browse" else None
        cached = self.folder(key) if key else None
        if cached:
            meta, prepared = cached.meta, cached.rows
        else:
            meta = {}
            rows = await self.listing(alias, parent, meta)
            require(
                generation == self.generation and self.signal == self.signature(alias),
                "stale",
            )
            prepared = self.prepare(alias, members, parent, rows)
            if key:
                self.remember(key, meta, prepared)
        output, entries = self.project(prepared)
        entries.update(self.items)
        self.items = entries
        if op == "browse" and value is None:
            self.can_search = meta["can_search"]
        self.current = response.copy()
        if "not_shown" in meta:
            response["not_shown"] = meta["not_shown"]
        response["can_search"] = self.can_search
        response["items"] = output
        if op == "search":
            self.search = Search(parent, time.monotonic() + 60, path, entries, output)
            if self.spec["node"] == {
                "media_content_type": "music",
                "media_content_id": APPLE_MUSIC,
            }:
                return generation, alias, members, self.search

    @staticmethod
    def folder_key(parent):
        return parent["media_content_type"], parent["media_content_id"]

    def prepare(self, alias, members, parent, rows, seen=None):
        # Keep only validated fields, never raw HA replies or client handles.
        prepared = []
        for row in rows:
            src = self.entry(alias, members, parent, row)
            if seen is not None:
                if src.identity in seen:
                    continue
                seen.add(src.identity)
                src.library = True
            view = {
                "title": row["title"],
                "can_play": src.play,
                "can_expand": src.expand,
            }
            if row.get("disabled"):
                view["disabled"] = True
            for field in ("media_class", "subtitle", "icon", "icon_color", "color"):
                if label := display(row.get(field)):
                    view[field] = label
            prepared.append((src, view))
        return prepared

    @staticmethod
    def project(prepared):
        output, entries = [], {}
        for src, fields in prepared:
            key = secrets.token_urlsafe(16)
            entries[key] = src
            view = dict(fields, id=key)
            if src.image:
                view["thumbnail"] = "media/" + key
            output.append(view)
        return output, entries

    async def append_library(self, generation, alias, members, search):
        # Reuse the original request task after sending the fast catalogue.
        # Only the bridge waits for its index. The wallpanel never polls.
        if generation != self.generation or self.search is not search:
            return
        self.followup = asyncio.current_task()
        try:
            async with asyncio.timeout(30):
                rows = await self.listing(alias, search.query, library=True)
            if (
                generation != self.generation
                or self.search is not search
                or self.media.group(alias) != members
                or time.monotonic() >= search.expires
            ):
                return
            seen = {search.entries[item["id"]].identity for item in search.output}
            extra, entries = self.project(
                self.prepare(alias, members, search.query, rows, seen)
            )
            if not extra or len(extra) + len(search.output) > 512:
                return
            # The active view and its navigation cache share the same entries.
            search.entries.update(entries)
            search.output = [*search.output, *extra]
            await self.media.stream.send(
                **self.current, ok=True, append=True, items=extra, can_search=True
            )
        except (
            ClientError,
            OSError,
            TimeoutError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            # Unsupported or unavailable library searches leave the catalogue intact.
            return
        finally:
            if self.followup is asyncio.current_task():
                self.followup = None

    def art(self, alias, url):
        if not isinstance(url, str) or len(url) > 4096:
            return None
        if url.startswith("https://"):
            try:
                parsed = URL(url)
                if (
                    parsed.scheme == "https"
                    and parsed.raw_host in self.spec.get("image_hosts", [])
                    and parsed.port == 443
                    and parsed.raw_user is None
                    and parsed.raw_password is None
                    and not parsed.fragment
                ):
                    return str(parsed)
            except ValueError:
                pass
            return None
        # HA browse artwork uses token-bearing URLs. Discard its query string
        # and fetch only tightly scoped paths from our own HA with user auth.
        path = url.partition("?")[0]
        if not re.fullmatch(r"/[A-Za-z0-9_:.~/+-]+", path) or ".." in path:
            return None
        entity = self.media.players[alias]
        if path.startswith(
            f"/api/media_player_proxy/{entity}/browse_media/"
        ) or re.fullmatch(
            r"/api/sonos_web_bridge/(?:static/)?apple_music_[a-zA-Z0-9_-]+\.png", path
        ):
            return path
        return None

    async def image(self, key, fetch, thumbnail):
        src = self.items.get(key)
        stream = self.media.stream
        if not src or not src.image or not stream.valid() or not stream.stats["online"]:
            raise web.HTTPNotFound()
        try:
            self.media.attrs(src.alias)
            async with self.slots:
                require(
                    self.items.get(key) is src
                    and stream.valid()
                    and stream.stats["online"]
                )
                if src.image in self.cache:
                    return self.cache[src.image]
                if src.image.startswith("https://"):
                    body = await artwork(src.image)
                else:
                    body = await fetch(
                        stream.http, stream.url + src.image, stream.session, 2000000
                    )
                data = await asyncio.to_thread(thumbnail, body, 96)
            self.media.attrs(src.alias)
            require(
                self.items.get(key) is src and stream.valid() and stream.stats["online"]
            )
            if len(self.cache) >= 32:
                self.cache.pop(next(iter(self.cache)))
            self.cache[src.image] = data
            return data
        except (
            ClientError,
            OSError,
            TimeoutError,
            ValueError,
            Image.DecompressionBombError,
        ):
            raise web.HTTPNotFound() from None
