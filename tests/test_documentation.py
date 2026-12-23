"""Maintenance notes use authenticated Ingress and their own revision sequence."""

import asyncio
import copy
import io
import json
from zipfile import ZipFile

from test_app import ADMIN, HOST, B, login, shell_info
from test_app import site as site  # noqa: PLC0414

from wallpanel import documentation, server
from wallpanel.storage import Store, unpack

PATH = "/api/fire/documentation"
OTHER = "/api/two/documentation"


def save(**changes):
    entry = {
        "id": "licht-status",
        "title": "Zustand nach Update prüfen",
        "body": "Bei Störung prüfen, ob der Alias noch stimmt.",
        "status": "verified",
        "tags": ["light", "Zigbee", "zigbee"],
        "revision": 0,
    }
    return {"op": "save", "entry": entry | changes, "generation": 0}


async def read(admin, path=PATH, **params):
    response = await admin.get(path, headers=ADMIN, params=params)
    assert response.status == 200
    return await response.json()


async def write(admin, payload, path=PATH, status=200):
    response = await admin.post(path, headers=ADMIN, json=payload)
    assert response.status == status
    return await response.json()


async def test_ingress_only(site, monkeypatch):
    _, public, admin, calls = site
    h = await login(public, calls)
    frame, _ = await shell_info(public, h)
    for path in (PATH, "/dashboard/fire/documentation", frame + "documentation"):
        assert (await public.get(path, headers={**h, **ADMIN})).status == 404
    assert (await public.post(PATH, headers=ADMIN, json=save())).status != 200
    for headers in ({}, {**ADMIN, "X-Remote-User-Id": B}):
        assert (await admin.get(PATH, headers=headers)).status == 403
        assert (await admin.post(PATH, headers=headers, json=save())).status == 403
    no_marker = {"X-Remote-User-Id": ADMIN["X-Remote-User-Id"]}
    assert (await admin.post(PATH, headers=no_marker, json=save())).status == 403
    assert (await admin.post(PATH, headers=ADMIN, data="{}")).status == 403
    assert (await admin.get(OTHER, headers=ADMIN)).status == 404
    assert (await admin.post(OTHER, headers=ADMIN, json=save())).status == 404
    assert (await admin.get("/api/@/documentation", headers=ADMIN)).status == 404
    monkeypatch.setattr(server, "INGRESS", "192.0.2.1")
    assert (await admin.get(PATH, headers=ADMIN)).status == 403


async def test_codex_search_and_concurrency(site):
    svc, public, admin, calls = site
    h = await login(public, calls)
    before = copy.deepcopy(svc.store.docs)
    versions = svc.store.versions("fire")
    initial = await read(admin)
    assert initial["dashboard"] == "fire" and initial["entries"] == []
    light = next(ref for ref in initial["references"] if ref["alias"] == "light")
    assert light["actions"] == ["light_toggle"]
    assert not ({"users", "sessions", "files"} & set(initial))

    first = (await write(admin, save()))["revision"]
    assert first > 0
    note = (await read(admin, q="ZIGBEE störung"))["entries"][0]
    brief = (await read(admin, summary=1, q="GEPRÜFT"))["entries"]
    assert brief == [{k: v for k, v in note.items() if k != "body"}]
    exact = await read(admin, id=note["id"])
    assert exact["entries"] == [note] and not exact["references"]
    assert not (await read(admin, id="licht"))["entries"]
    assert note["tags"] == ["light", "Zigbee"] and note["updated"] > 0
    for term in (light["entity"], "light_toggle", "LICHT-STATUS", "Prüfen Zigbee"):
        assert (await read(admin, q=term))["entries"] == [note]
    assert (await read(admin, q="light_toggle"))["references"] == [light]
    assert not (await read(admin, q="%"))["entries"]
    assert not (await read(admin, q="zigbee darüber"))["entries"]
    assert (await write(admin, save(revision=first)))["revision"] == first
    await write(admin, save(), status=409)
    responses = await asyncio.gather(
        *(
            admin.post(PATH, headers=ADMIN, json=save(revision=first, body=body))
            for body in ("A", "B")
        )
    )
    assert sorted(r.status for r in responses) == [200, 409]
    revision = (await read(admin))["entries"][0]["revision"]
    assert revision > first
    deletion = {"op": "delete", "generation": 0, "id": note["id"], "revision": first}
    await write(admin, deletion, status=409)
    await write(admin, deletion | {"revision": revision})
    assert not (await read(admin))["entries"]
    assert (await write(admin, save()))["revision"] > revision
    await write(admin, deletion | {"revision": revision}, status=409)
    assert before == svc.store.docs and versions == svc.store.versions("fire")
    frame, _ = await shell_info(public, h)
    assert (await public.get(frame, headers=HOST)).status == 200


async def test_lifecycle_and_no_zip_leak(site):
    svc, _, admin, _ = site
    store = svc.store
    await write(admin, save(body="Internal-only-text"))
    store.change({"op": "duplicate", "id": "fire", "target": "two"})
    assert not (await read(admin, OTHER))["entries"]
    await write(admin, save(body="Other board"), OTHER)
    assert not (await read(admin, OTHER, q="Internal-only-text"))["entries"]
    assert not (await read(admin, q="Other"))["entries"]
    for path in ("/api", "/api/fire", "/api/two"):
        assert (
            "Internal-only-text"
            not in await (await admin.get(path, headers=ADMIN)).text()
        )
    for path in ("/export/", "/export/fire"):
        zip_data = await (await admin.get(path, headers=ADMIN)).read()
        with ZipFile(io.BytesIO(zip_data)) as z:
            assert all(b"Internal-only-text" not in z.read(n) for n in z.namelist())
    store.change({"op": "import"}, unpack(zip_data))
    assert (await read(admin))["entries"][0]["body"] == "Internal-only-text"
    await write(admin, save(id="stale"), status=409)
    store.change({"op": "delete", "id": "fire"})
    store.change({"op": "duplicate", "id": "two", "target": "fire"})
    assert not (await read(admin))["entries"]
    assert len((await read(admin, OTHER))["entries"]) == 1
    await write(admin, save(id="stale"), status=409)


def test_upgrade_from_v2_and_restart(tmp_path):
    path = tmp_path / "wallpanel.sqlite3"
    store = Store(path)
    old = store.docs
    with store.db:
        store.db.execute("DROP TABLE notes")
        store.db.execute("DROP TABLE todos")
        store.db.execute("PRAGMA user_version=2")
    store.db.close()
    store = Store(path)
    assert store.docs == old
    documentation.change(store.db, "fire", store.docs["fire"], save())
    store.db.close()
    store = Store(path)
    try:
        assert store.docs == old
        result = documentation.search(store.db, "fire", store.docs["fire"], "Zigbee")
        assert result["entries"][0]["id"] == "licht-status"
        assert not documentation.search(
            store.db, "new", {"manifest": {}, "revision": 1}, ""
        )["references"]
    finally:
        store.db.close()


async def test_invalid_input_and_limits(site, monkeypatch):
    _, _, admin, _ = site
    for bad in (
        save(id="../wrong"),
        save(title=" "),
        save(title=None),
        save(tags=["a,b"]),
        save(body=" "),
        save(tags=[""] * 25),
        save(revision=True),
        save(body="ä" * 16385),
        save(status="other"),
        save(tags="wrong"),
        save(body="bad\0"),
        save(board="two"),
        save() | {"generation": False},
        [],
        {"op": "clear"},
    ):
        result = await write(admin, bad, status=400)
        assert result.get("error")
    raw = json.dumps(save(body="a" * 300000))
    headers = {**ADMIN, "Content-Type": "application/json"}
    assert (await admin.post(PATH, headers=headers, data=raw)).status == 413
    assert (await admin.get(PATH, headers=ADMIN, params={"q": "x" * 201})).status == 400
    assert not (await read(admin))["entries"]
    monkeypatch.setattr(documentation, "MAX_NOTES", 1)
    first = await write(admin, save())
    await write(admin, save(id="second"), status=400)
    monkeypatch.setattr(documentation, "MAX_BYTES", 100)
    await write(admin, save(revision=first["revision"], body="a" * 200), status=400)
    assert (await read(admin))["entries"][0]["revision"] == first["revision"]
