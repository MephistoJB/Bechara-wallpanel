"""One-shot Intercom diagnostics. Never grant permission from a snapshot."""

import math
import re
import struct

from . import intercom


def _model(room, device):
    if room.platform == "apple_tv":
        model = str(device.get("model") or "").lower()
        if model in ("homepod mini", "audioaccessory5,1"):
            return "HomePod mini"
        if model.startswith("homepod"):
            return "HomePod"
        return "Apple TV"
    fallback = "Sonos Playbar" if room.platform == "playbar" else "Sonos"
    model = device.get("model")
    if not isinstance(model, str) or not re.fullmatch(
        r"[a-zA-Z0-9 .()+:-]{1,60}", model
    ):
        return fallback
    # Ignore user-assigned names, serial numbers and device identifiers.
    name = re.sub(r"^sonos\b", "", model.strip(), flags=re.IGNORECASE).strip()
    return f"Sonos {name}" if name else fallback


def _status(room, state, confirmed=False):
    attrs = state.get("attributes")
    if state.get("state") in (None, "unavailable", "unknown"):
        return False, "Gerät nicht erreichbar oder Zustand unbekannt"
    if state.get("state") in ("off", "standby"):
        return False, "Gerät ausgeschaltet oder im Standby"
    if room.platform == "apple_tv" and not confirmed:
        return False, "AirPlay-Ausgabe nicht bestätigt"
    if not isinstance(attrs, dict):
        return False, "Gruppenstatus unbekannt"
    group = attrs.get("group_members")
    if group == [] or (group is None and room.platform != "apple_tv"):
        return False, "Gruppenstatus unbekannt"
    if group is not None and group != [room.entity]:
        return False, "Gruppiert – nur einzelne Lautsprecher sind zulässig"
    if attrs.get("is_volume_muted"):
        return False, "Lautsprecher stummgeschaltet"
    features = attrs.get("supported_features")
    if type(features) is not int or features < 0 or not features & intercom.PLAY_MEDIA:
        return False, "Medienwiedergabe nicht bestätigt"
    if intercom.isolated(room, state, confirmed=confirmed):
        return True, "Erreichbar und nicht gruppiert"
    if room.platform != "apple_tv" and not features & intercom.MEDIA_ANNOUNCE:
        return False, "Durchsagefunktion nicht bestätigt"
    if room.platform == "apple_tv" and state["state"] not in ("idle", "on"):
        return False, "AirPlay-Gerät nicht im Ruhezustand"
    if not room.verified or room.platform == "apple_tv":
        return False, "Lautstärke unbekannt oder außerhalb des erlaubten Bereichs"
    return False, "Gerätezustand für Durchsagen ungeeignet"


async def inspect_rooms(api, targets):
    """Read each HA collection once, returning only configured destinations."""
    if not targets:
        return {}
    wanted = {room.entity for room in targets}
    registry = {
        row["entity_id"]: row["device_id"]
        for row in await api("config/entity_registry/list")
        if row.get("entity_id") in wanted and row.get("device_id")
    }
    ids = set(registry.values())
    devices = {
        row["id"]: row
        for row in await api("config/device_registry/list")
        if row.get("id") in ids
    }
    states = {
        row["entity_id"]: row
        for row in await api("get_states")
        if row.get("entity_id") in wanted
    }
    result = {}
    confirmations = {}
    for room in targets:
        state = states.get(room.entity, {})
        if (
            room.platform == "apple_tv"
            and isinstance(state.get("attributes"), dict)
            and room.entity not in confirmations
        ):
            confirmations[room.entity] = await intercom.output_confirmed(
                api, room.entity
            )
        available, reason = _status(room, state, confirmations.get(room.entity, False))
        device = devices.get(registry.get(room.entity), {})
        # For shared destinations prefer the stricter result over a false green.
        if room.entity not in result or not available:
            result[room.entity] = {
                "model": _model(room, device),
                "available": available,
                "reason": reason,
            }
    return result


def test_audio() -> bytes:
    """Generate a half-second 600 Hz signal with soft attack and release."""
    count = intercom.RATE // 2
    ramp = intercom.RATE // 10
    pcm = bytearray(count * 2)
    for i in range(count):
        phase = min(i, count - 1 - i, ramp) / ramp
        envelope = 0.5 - 0.5 * math.cos(math.pi * phase)
        sample = 8191 * envelope * math.sin(math.tau * 600 * i / intercom.RATE)
        struct.pack_into("<h", pcm, i * 2, round(sample))
    return intercom.encode_wave(bytes(pcm))
