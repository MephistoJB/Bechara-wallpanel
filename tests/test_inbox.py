"""Simulate persistent notifications through both WebSockets in the user session."""

import asyncio
import os
from contextlib import asynccontextmanager

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright, expect
from test_app import ADMIN
from test_app import site as site  # noqa: PLC0414

from wallpanel import notifications, stream

ROW = {
    "entity": "wallpanel.notifications",
    "alias": "inbox",
    "read": True,
    "transform": "persistent_notifications",
}
BOARD = {"entities": [ROW]}
GRANTED = {"entities": [dict(ROW, control=True, dismiss=True)]}


@pytest.mark.parametrize(
    "bad",
    [
        dict(ROW, entity="sensor.x"),
        dict(ROW, control=True),
        dict(ROW, dismiss=True),
        dict(ROW, dismiss=1, control=True),
        dict(ROW, dismiss=True, control=True, entity="sensor.bad"),
        dict(ROW, read=False),
        dict(ROW, transform="changed"),
        dict(ROW, transform="raw"),
        dict(ROW, attributes=["id"]),
        dict(ROW, actions=[{"id": "dismiss", "service": "dismiss"}]),
    ],
)
def test_bad_row(bad):
    with pytest.raises(ValueError):
        stream.validate({"entities": [bad]})


def test_one_alias_no_indirect_read():
    with pytest.raises(ValueError):
        stream.validate({"entities": [ROW, dict(ROW, alias="other")]})
    with pytest.raises(ValueError):
        stream.validate(
            dict(
                BOARD, aggregates=[{"alias": "has", "sources": ["inbox"], "op": "any"}]
            )
        )


@asynccontextmanager
async def running(board=BOARD, control=False):
    sockets = asyncio.Queue()
    requests = asyncio.Queue()

    async def upstream(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert await ws.receive_json() == {"type": "auth", "access_token": "fixture"}
        await ws.send_json({"type": "auth_ok"})
        await sockets.put(ws)
        async for message in ws:
            await requests.put(message.json())
        return ws

    ha = web.Application()
    ha.router.add_get("/api/websocket", upstream)
    async with TestServer(ha) as server, ClientSession() as http:

        async def panel(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            return await stream.serve(
                ws,
                http,
                str(server.make_url("/")),
                {"access_token": "fixture"},
                board,
                control,
                {"messages": 0, "errors": 0, "bytes": 0},
                lambda: True,
            )

        app = web.Application()
        app.router.add_get("/", panel)
        async with (
            TestServer(app) as proxy,
            asyncio.timeout(15),
            http.ws_connect(proxy.make_url("/")) as client,
        ):
            yield client, sockets, requests


async def establish(client, sockets, requests, success=True):
    ws = await sockets.get()
    assert await client.receive_json() == {"t": "init", "v": 1, "s": {"inbox": None}}
    cmd = await requests.get()
    # The virtual source must never trigger subscribe_entities with an empty filter.
    assert cmd == {"id": cmd["id"], "type": "persistent_notification/subscribe"}
    await ws.send_json({"type": "result", "id": cmd["id"], "success": success})

    async def event(op, items):
        await ws.send_json(
            {
                "type": "event",
                "id": cmd["id"],
                "event": {"type": op, "notifications": items},
            }
        )

    return ws, event


async def delta(client):
    frame = await client.receive_json()
    assert frame["t"] == "state"
    return frame["s"]["inbox"]


async def test_notification_lifecycle():
    async with running() as (client, sockets, requests):
        ws, event = await establish(client, sockets, requests)
        await event("current", {})
        assert await delta(client) == {"items": [], "truncated": False}
        row = {
            "notification_id": "source",
            "title": "HA",
            "message": "hello",
            "created_at": "2024-01-01T01:00:00+01:00",
            "extra": "ignored",
        }
        await event("added", {"source": row})
        result = await delta(client)
        first = result["items"][0]
        assert first == {
            "id": notifications.opaque("source"),
            "title": "HA",
            "message": "hello",
            "time": 1704067200000,
        }
        await event("updated", {"source": row})
        await event(
            "updated", {"source": dict(row, title="PIN 1234", message="Bearer example")}
        )
        assert await delta(client) == {
            "items": [dict(first, title="", message="")],
            "truncated": False,
        }
        await event("removed", {"source": row})
        assert await delta(client) == {"items": [], "truncated": False}
        await event("added", {"source": row})
        assert await delta(client) == result
        await ws.close()
        assert await client.receive_json() == {"t": "status", "online": False}
        ws, event = await establish(client, sockets, requests)
        await event("current", {})
        assert await delta(client) == {"items": [], "truncated": False}
        assert requests.empty()


async def test_no_access_no_polling():
    async with running() as (client, sockets, requests):
        _ws, event = await establish(client, sockets, requests, False)
        await event("current", {"stale": {"message": "stale"}})
        await client.send_json({"t": "action", "id": "dismiss"})
        assert await client.receive_json() == {
            "t": "ack",
            "id": "dismiss",
            "ok": False,
            "error": "denied",
        }
        assert requests.empty()


@pytest.mark.parametrize(("board", "control"), [(BOARD, True), (GRANTED, False)])
async def test_dismiss_requires_manifest_and_user_permission(board, control):
    async with running(board, control) as (client, sockets, requests):
        _, event = await establish(client, sockets, requests)
        await event("current", {"a": {"notification_id": "a", "message": "demo"}})
        item = (await delta(client))["items"][0]
        assert "item" not in item
        await client.send_json({"t": "dismiss", "id": "inbox", "item": item["id"]})
        assert (await client.receive_json())["error"] == "denied"
        assert requests.empty()


async def test_dismiss_rejects_replaced_or_unsubscribed_items():
    async with running(GRANTED, True) as (client, sockets, requests):
        ws, event = await establish(client, sockets, requests)
        row = {"notification_id": "original", "message": "first"}
        await event("current", {"original": row})
        record = (await delta(client))["items"][0]
        cmd = {"t": "dismiss", "id": "inbox", "item": record["item"]}
        assert len(cmd["item"]) == 32
        assert "original" not in str(record)
        await event("updated", {"original": dict(row, message="next")})
        updated = (await delta(client))["items"][0]
        assert updated["id"] == record["id"] and updated["item"] != record["item"]
        good = dict(cmd, item=updated["item"])
        for bad in (
            cmd,
            dict(good, item="original"),
            dict(good, id="other"),
            dict(good, all=True),
            dict(good, t="dismiss_all"),
        ):
            await client.send_json(bad)
            assert (await client.receive_json())["error"] == "denied"
            assert requests.empty()
        await client.send_json(good)
        action = await requests.get()
        assert action == {
            "id": action["id"],
            "type": "call_service",
            "domain": "persistent_notification",
            "service": "dismiss",
            "service_data": {"notification_id": "original"},
        }
        await ws.send_json({"type": "result", "id": action["id"], "success": True})
        assert await client.receive_json() == {"t": "ack", "id": "inbox", "ok": True}
        await event("removed", {"original": row})
        assert not (await delta(client))["items"]
        await client.send_json(good)
        assert (await client.receive_json())["error"] == "denied"
        await event("added", {"original": row})
        token = (await delta(client))["items"][0]["item"]
        await ws.close()
        assert await client.receive_json() == {"t": "status", "online": False}
        ws, event = await establish(client, sockets, requests)
        await event("current", {"original": row})
        current = (await delta(client))["items"][0]["item"]
        assert token != current
        await client.send_json(dict(good, item=token))
        assert (await client.receive_json())["error"] == "denied"
        assert requests.empty()
        await client.send_json(dict(good, item=current))
        call = await requests.get()
        await ws.send_json({"type": "result", "id": call["id"], "success": False})
        assert (await client.receive_json())["error"] == "failed"
        assert requests.empty()


async def test_refill_on_removal_in_partial_snapshot():
    async with running() as (client, sockets, requests):
        ws, event = await establish(client, sockets, requests)
        records = {
            str(i): {
                "notification_id": str(i),
                "title": "x" * 220,
                "message": "y" * 3200,
            }
            for i in range(33)
        }
        await event("current", records)
        first = await delta(client)
        assert first["truncated"] and len(first["items"]) == 32
        assert len(first["items"][0]["title"]) == 160
        assert len(first["items"][0]["message"]) == 2048
        assert first["items"][0]["time"] is None
        await event("removed", {"0": records.pop("0")})
        cmd = await requests.get()
        assert cmd["type"] == "persistent_notification/get"
        assert (await delta(client))["truncated"]
        await ws.send_json(
            {
                "type": "result",
                "success": True,
                "id": cmd["id"],
                "result": list(records.values()),
            }
        )
        second = await delta(client)
        assert not second["truncated"] and len(second["items"]) == 32
        assert second["items"][-1]["id"] == notifications.opaque("32")
        await event("removed", None)
        assert await delta(client) is None
        assert requests.empty()


@pytest.mark.skipif(not os.environ.get("CHROME"), reason="A local Chrome is required")
async def test_add_inbox_in_editor(site):
    _, _, admin, _ = site
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(extra_http_headers=ADMIN)
        page.set_default_timeout(12000)
        await page.goto(str(admin.make_url("/")))

        async def edit():
            await page.get_by_text("Bearbeiten", exact=True).click()
            await page.get_by_role("button", name="Entitäten & Aktionen").click()

        await edit()
        await page.get_by_placeholder("ID, Name, Gerät, Bereich oder Domain").fill(
            "wallpanel.notifications"
        )
        await page.get_by_role("button", name="ID manuell hinzufügen").click()
        mode = page.get_by_label("Aufbereitung").first
        await expect(mode).to_have_value("persistent_notifications")
        page.on("dialog", lambda dialog: dialog.accept())
        grant = page.get_by_label("Einzeln in HA entfernen")
        await grant.check()
        await page.get_by_role("button", name="Speichern", exact=True).click()
        await page.get_by_text("Gespeichert", exact=True).wait_for()
        await page.reload()
        await edit()
        await expect(mode).to_have_value("persistent_notifications")
        await expect(grant).to_be_checked()
        await browser.close()
