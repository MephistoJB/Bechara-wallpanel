"""One-use alarm confirmations, private to the trusted host and the HA socket."""

import secrets
from collections import deque
from dataclasses import dataclass
from time import monotonic

from aiohttp import ClientError

DOMAIN = "alarm_control_panel"
ARM = {"armed_home": 1, "armed_away": 2, "armed_night": 4, "armed_vacation": 32}
DISARM = "disarmed"
ACTIVE = {*ARM, "armed_custom_bypass", "pending", "triggered"}
SERVICES = {name: name.replace("armed_", "alarm_arm_") for name in ARM}
SERVICES[DISARM] = "alarm_disarm"
MESSAGES = ("alarm_prepare", "alarm_confirm", "alarm_cancel")


def valid_row(row):
    """Alarm control is a separate protocol, never an ordinary service action."""
    modes = row["alarm"]
    return (
        row.keys()
        <= {
            "alias",
            "entity",
            "read",
            "control",
            "transform",
            "attributes",
            "actions",
            "digits",
            "alarm",
        }
        and row["entity"].startswith(DOMAIN + ".")
        and row.get("control") is True
        and row.get("read") is True
        and row.get("transform", "raw") == "raw"
        and not row.get("attributes")
        and not row.get("actions")
        and isinstance(modes, list)
        and 0 < len(modes) <= len(SERVICES)
        and set(modes) <= SERVICES.keys()
        and len(set(modes)) == len(modes)
    )


def label(value, fallback):
    if isinstance(value, str) and value.strip() and value.isprintable():
        return value.strip()[:96]
    return fallback


def blockers(reported, states):
    """Only acknowledge contacts reported by the panel, not unrelated open windows."""
    if reported is None:
        return []
    if not isinstance(reported, (list, dict)) or len(reported) > 272:
        return ["Kontaktstatus unklar"]
    names = []
    for key in reported:
        if not isinstance(key, str):
            return ["Kontaktstatus unklar"]
        item = states.get(key, {})
        attrs = item.get("a", {})
        # Alarmo can retain the previous failure until the next arming attempt.
        # A current, readable door/window state supersedes that older open report.
        if (
            key.startswith("binary_sensor.")
            and item.get("s") == "off"
            and attrs.get("device_class")
            in ("door", "window", "opening", "garage_door")
            and isinstance(reported, dict)
            and reported[key] == "on"
        ):
            continue
        names.append(label(attrs.get("friendly_name"), f"Kontakt {len(names) + 1}"))
    return names


def permissions(row, states, available):
    item = states.get(row["entity"], {})
    attrs = item.get("a", {})
    state = item.get("s")
    fmt = attrs.get("code_format")
    modes = []
    names = []
    required = True
    if fmt in ("number", "text", None) and "code_format" in attrs:
        if state == DISARM:
            features = attrs.get("supported_features")
            arm_code = attrs.get("code_arm_required")
            if (
                type(features) is int
                and 0 <= features <= 0xFFFFFFFF
                and type(arm_code) is bool
                and (not arm_code or fmt)
            ):
                required = arm_code
                modes = [name for name, bit in ARM.items() if features & bit]
                names = blockers(attrs.get("open_sensors"), states)
        elif state in ACTIVE and fmt:
            # A disarm without a code would allow HA to supply a default credential.
            modes = [DISARM]
    return {
        "id": row["alias"],
        "state": state
        if state in ACTIVE or state in (DISARM, "arming", "disarming")
        else None,
        "modes": [m for m in modes if m in row["alarm"] and SERVICES[m] in available],
        "format": fmt if fmt in ("number", "text") else None,
        "required": required,
        "blockers": names,
    }


@dataclass(slots=True)
class Prompt:
    key: str
    seq: int
    mode: str
    challenge: str
    deadline: float
    policy: dict


@dataclass(slots=True)
class Call:
    serial: int
    key: str
    seq: int
    mode: str
    deadline: float
    accepted: bool = False


# One process per installation. Reconnecting and parallel sessions share the
# same user budget. The table contains only HA user IDs and monotonic times.
_attempts = {}


def reserve(user, now):
    for old in [k for k, v in _attempts.items() if now - v[-1] >= 60]:
        del _attempts[old]
    recent = _attempts.setdefault(user, deque(maxlen=3))
    if recent and (now - recent[-1] < 1 or len(recent) == 3 and now - recent[0] < 60):
        return False
    recent.append(now)
    return True


def valid_code(fmt, value):
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        return False
    if fmt == "number":
        return value.isascii() and value.isdigit()
    return fmt == "text" and bool(value.strip()) and value.isprintable()


class Alarm:
    def __init__(self, stream, rows):
        self.stream = stream
        self.rows = {r["alias"]: r for r in rows}
        self.reset()

    def reset(self):
        self.services = set()
        self.pending_services = None
        self.last = {}
        self.prompt = self.call = None

    async def start(self):
        # Obtain service availability once per authenticated HA connection.
        self.reset()
        self.stream.serial += 1
        self.pending_services = self.stream.serial
        await self.stream.ha.send_json(
            {"id": self.pending_services, "type": "get_services"}
        )

    async def result(self, key, seq, error):
        await self.stream.send(t="alarm_result", id=key, seq=seq, error=error)

    async def reply(self, msg):
        if msg["id"] == self.pending_services:
            self.pending_services = None
            services = (
                (msg.get("result") or {}).get(DOMAIN) if msg.get("success") else None
            )
            if isinstance(services, dict):
                self.services = set(services) & set(SERVICES.values())
            await self.changed()
            return True
        call = self.call
        if not call or call.serial != msg["id"]:
            return False
        if msg.get("success"):
            call.accepted = True
            await self.changed()
        else:
            self.call = None
            await self.result(call.key, call.seq, "failed")
        return True

    async def changed(self):
        if self.pending_services is not None:
            return
        for key, row in self.rows.items():
            current = permissions(row, self.stream.states, self.services)
            if self.last.get(key) != current:
                self.last[key] = current
                if self.prompt and self.prompt.key == key:
                    stale, self.prompt = self.prompt, None
                    await self.result(key, stale.seq, "cancelled")
                await self.stream.send(t="alarm", **current)
            call = self.call
            if call and call.key == key and call.accepted:
                # A successful service reply alone does not mean a valid PIN.
                desired = (
                    (DISARM, "disarming")
                    if call.mode == DISARM
                    else (call.mode, "arming")
                )
                if current["state"] in desired or current["blockers"]:
                    self.call = None
                    await self.result(
                        key, call.seq, "blocked" if current["blockers"] else None
                    )

    async def expire(self):
        now = monotonic()
        if self.prompt and now >= self.prompt.deadline:
            stale, self.prompt = self.prompt, None
            await self.result(stale.key, stale.seq, "timeout")
        if self.call and now >= self.call.deadline:
            stale, self.call = self.call, None
            await self.result(stale.key, stale.seq, "timeout")

    async def dispatch(self, request):
        s = self.stream
        if not s.valid():
            await s.ws.close(code=4403)
            return
        key, seq, kind = request["id"], request.get("seq"), request["t"]
        if type(seq) is not int or not 1 <= seq <= 2147483647:
            raise ValueError
        prompt, self.prompt = self.prompt, None
        if not s.stats["online"] or key not in self.rows or self.call:
            return await self.result(key, seq, "denied")
        mode = request.get("mode")
        matched = prompt and prompt.key == key and prompt.seq == seq
        fields = {"t", "id", "seq"}
        if kind == "alarm_cancel":
            if matched and request.keys() == fields:
                return await self.result(key, seq, "cancelled")
            return await self.result(key, seq, "denied")
        row = self.rows[key]
        policy = permissions(row, s.states, self.services)
        if mode not in policy["modes"] or self.last.get(key) != policy:
            return await self.result(key, seq, "denied")
        if policy["blockers"]:
            return await self.result(key, seq, "blocked")
        fields.add("mode")
        fmt = policy["format"] if policy["required"] else None
        now = monotonic()
        if kind == "alarm_prepare" and request.keys() == fields:
            challenge = secrets.token_urlsafe(24)
            self.prompt = Prompt(key, seq, mode, challenge, now + 30, policy)
            name = s.states[row["entity"]]["a"].get("friendly_name")
            return await s.send(
                t="alarm_prompt",
                id=key,
                seq=seq,
                mode=mode,
                challenge=challenge,
                format=fmt,
                label=label(name, key),
            )
        fields.add("challenge")
        if fmt:
            fields.add("code")
        if (
            kind != "alarm_confirm"
            or not matched
            or request.keys() != fields
            or prompt.mode != mode
            or request["challenge"] != prompt.challenge
            or prompt.policy != policy
            or now >= prompt.deadline
            or fmt
            and not valid_code(fmt, request["code"])
            or not reserve(s.session["user"], now)
        ):
            return await self.result(key, seq, "denied")
        # No await between validation, consuming the challenge, reserving the
        # operation and handing the command to the current user's HA socket.
        s.serial += 1
        self.call = Call(s.serial, key, seq, mode, now + 12)
        try:
            await s.ha.send_json(
                {
                    "id": s.serial,
                    "type": "call_service",
                    "domain": DOMAIN,
                    "service": SERVICES[mode],
                    "target": {"entity_id": row["entity"]},
                    "service_data": {"code": request.pop("code")} if fmt else {},
                }
            )
        except (ClientError, OSError):
            self.call = None
            await self.result(key, seq, "failed")
