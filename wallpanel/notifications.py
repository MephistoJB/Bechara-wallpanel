"""One bounded Home Assistant inbox per authenticated stream."""

import hashlib
import re
import secrets
from datetime import datetime

ENTITY = "wallpanel.notifications"
MODE = "persistent_notifications"
LIMIT = 32
# Never retain raw service messages, attachments or links. This is a conservative
# extra guard; only grant an inbox if its ordinary text may appear on the display.
PRIVATE = re.compile(
    r"(?i)://|\b(?:credentials?|authsig|bearer|password|passwort|passwd|secret|"
    r"api[ _-]?key|(?:access[ _-]?|refresh[ _-]?)?token|pin|passcode|"
    r"zugangsdaten|kennwort|einmalcode|alarmcode|otp)\b|\beyJ[\w-]+\."
    r"|\bcode\s*(?:[:=]\s*)?\d|[\ud800-\udfff]"
)


def plain(value, limit):
    if not isinstance(value, str) or PRIVATE.search(value):
        return ""
    return value if len(value) <= limit else value[: limit - 1] + "…"


def project(key, notification):
    timestamp = None
    try:
        when = datetime.fromisoformat(notification.get("created_at"))
        if when.tzinfo:
            timestamp = round(when.timestamp() * 1000)
    except (TypeError, ValueError, OSError, OverflowError):
        pass
    return {
        "id": key,
        "time": timestamp,
        "title": plain(notification.get("title"), 160),
        "message": plain(notification.get("message"), 2048),
    }


def opaque(source):
    if not isinstance(source, str) or not source:
        raise ValueError
    return hashlib.sha256(source.encode()).hexdigest()[:24]


class Inbox:
    """The subscription includes a full 'current' event after every reconnect."""

    def __init__(self, dismiss_alias=None):
        self.subscription = None
        self.refresh = None
        self.value = None
        self.dismiss_alias = dismiss_alias
        self.handles = {}

    async def start(self, stream, ha):
        stream.serial += 1
        self.subscription = stream.serial
        await ha.send_json(
            {"id": stream.serial, "type": "persistent_notification/subscribe"}
        )

    def accepts(self, serial):
        return serial is not None and serial in (self.subscription, self.refresh)

    def dismiss(self, request):
        # Only the user session which received this version may dismiss it.
        if (
            not self.dismiss_alias
            or request.keys() != {"t", "id", "item"}
            or request["id"] != self.dismiss_alias
            or request["t"] != "dismiss"
            or not self.value
            or not isinstance(request["item"], str)
        ):
            raise ValueError
        source = self.handles[request["item"]]
        return {
            "type": "call_service",
            "domain": "persistent_notification",
            "service": "dismiss",
            "service_data": {"notification_id": source},
        }

    def invalidate(self):
        self.value = None
        self.handles.clear()

    def update(self, mode, changes):
        initial = mode == "current"
        if not initial and self.value is None:
            raise ValueError
        items = {} if initial else {v["id"]: v for v in self.value["items"]}
        handles = {} if initial else self.handles.copy()
        truncated = not initial and self.value["truncated"]
        if mode not in ("current", "added", "removed", "updated"):
            raise ValueError
        for source, record in changes:
            key = opaque(source)
            if key in items and self.dismiss_alias:
                handles.pop(items[key]["item"], None)
            if mode == "removed":
                items.pop(key, None)
                continue
            if (
                not isinstance(record, dict)
                or record.get("notification_id", source) != source
            ):
                raise ValueError
            if key not in items and len(items) >= LIMIT:
                truncated = True
                continue
            items[key] = project(key, record)
            if self.dismiss_alias:
                handle = secrets.token_hex(16)
                items[key]["item"] = handle
                handles[handle] = source
        # Replacing rather than mutating the old value preserves delta detection.
        self.handles = handles
        self.value = {"items": list(items.values()), "truncated": truncated}

    async def receive(self, reply, stream, ha):
        if reply["type"] == "result":
            if reply["id"] == self.subscription:
                if reply.get("success"):
                    return False
                self.subscription = self.refresh = None
                self.invalidate()
                return True
            self.refresh = None
            try:
                rows = reply["result"]
                if not reply.get("success") or not isinstance(rows, list):
                    raise ValueError
                self.update("current", ((r["notification_id"], r) for r in rows))
            except (TypeError, ValueError, KeyError):
                self.invalidate()
            return True

        if reply["type"] != "event" or reply["id"] != self.subscription:
            return False
        try:
            event = reply["event"]
            mode = event["type"]
            records = event["notifications"]
            if not isinstance(records, dict):
                raise TypeError
            # Refill a bounded list only when a deletion frees a slot, using
            # the same authorized socket. A partial set is never an all-clear.
            refill = mode == "removed" and self.value and self.value["truncated"]
            self.update(mode, records.items())
        except (TypeError, ValueError, KeyError):
            self.invalidate()
            return True
        if refill and self.refresh is None:
            stream.serial += 1
            self.refresh = stream.serial
            await ha.send_json(
                {"id": stream.serial, "type": "persistent_notification/get"}
            )
        return True
