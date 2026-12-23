"""Lokale Dashboard-Projekte. Kein Zugriff auf Home Assistant."""

import argparse
import html
import json
import mimetypes
from pathlib import Path
from urllib.parse import urlsplit

from wallpanel import storage

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "dashboards"
OUTPUT = ROOT / "generated" / "dashboards"


def folder(key):
    if not storage.ID.fullmatch(key) or key in ("catalog", "shared"):
        raise ValueError(
            "ID muss [a-z][a-z0-9-]{0,47} entsprechen. catalog und shared sind reserviert."
        )
    path = BOARDS / key
    if path.is_symlink():
        raise ValueError("Verknüpfungen sind nicht erlaubt")
    return path


def create(key, name):
    path = folder(key)
    template = BOARDS / "_vorlage"
    manifest = json.loads((template / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(id=key, name=name)
    storage.validate(manifest, {"index.html": ""})
    path.mkdir(exist_ok=False)
    (path / "assets").mkdir()
    for file in (
        "index.html",
        "style.css",
        "dashboard.js",
        "preview.json",
        "README.md",
    ):
        content = (template / file).read_text(encoding="utf-8")
        if file in ("index.html", "README.md"):
            content = content.replace("Wandanzeige", html.escape(name))
        (path / file).write_text(content, encoding="utf-8")
    (path / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def package(key):
    path = folder(key)
    manifest_path = path / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Manifest darf keine Verknüpfung sein")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["id"] != key:
        raise ValueError("Ordner und manifest.id stimmen nicht überein")
    files = {}
    for item in sorted(path.rglob("*")):
        name = item.relative_to(path).as_posix()
        if item.is_symlink():
            raise ValueError(f"Verknüpfung abgelehnt: {name}")
        if item.is_dir() or item.name == ".DS_Store":
            continue
        if not (storage.SOURCE.fullmatch(name) or name.startswith("assets/")):
            continue
        if not item.is_file() or item.stat().st_size > 8 * storage.MB:
            raise ValueError(f"Unzulässige Datei: {name}")
        files[name] = storage.encode(item.read_bytes())
    storage.validate(manifest, files)
    data = storage.archive([(manifest, files)], {}, True)
    if storage.unpack(data) != ({key: (manifest, files)}, {}):
        raise ValueError("ZIP-Rückprüfung fehlgeschlagen")
    return manifest, {k: storage.decode(v) for k, v in files.items()}, data


def preview(manifest, files, destination):
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    key = manifest["id"]
    source = folder(key) / "preview.json"
    state = json.loads(source.read_text(encoding="utf-8"))
    aliases = {e["alias"] for e in manifest.get("entities", []) if e.get("read")}
    aliases.update(g["alias"] for g in manifest.get("aggregates", []))
    if not isinstance(state, dict) or set(state) != aliases:
        raise ValueError(
            "preview.json muss genau die lesbaren Aliase und Aggregate enthalten"
        )

    prefix = f"/dashboard/{key}/"
    origin = "http://wallpanel.invalid"
    resources = {prefix + k: v for k, v in files.items()}
    resources[prefix] = files["index.html"]
    resources["/client.js"] = (storage.ROOT / "client.js").read_bytes()
    failures = []

    def serve(route):
        request = route.request
        url = request.url
        if (
            url.startswith("https://")
            and request.resource_type == "document"
            and request.frame.parent_frame is not None
        ):
            # Keep offline previews independent of external sites.
            route.fulfill(
                content_type="text/html; charset=utf-8",
                headers={"Content-Security-Policy": "default-src 'none'; sandbox"},
                body="Externe Seite in der lokalen Vorschau deaktiviert",
            )
            return
        path = urlsplit(url).path
        if not url.startswith(origin + "/") or path not in resources:
            failures.append("Unbekannte oder externe Ressource")
            route.abort()
            return
        mime = mimetypes.guess_type(path)[0] or "text/html"
        route.fulfill(body=resources[path], content_type=mime)

    sockets = []

    def connect(ws):
        if ws.url != "ws://wallpanel.invalid" + prefix + "ws":
            failures.append("Falscher WebSocket-Pfad")
            ws.close()
            return
        sockets.append(ws)
        ws.send(json.dumps({"t": "init", "v": 1, "s": state}))
        ws.on_message(lambda _: failures.append("Unerwarteter Befehl beim Laden"))

    width, height = manifest.get("width", 1280), manifest.get("height", 800)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for w, h in dict.fromkeys(
            [(width, height), (853, 533) if width >= height else (533, 853)]
        ):
            sockets.clear()
            page = browser.new_page(
                viewport={"width": w, "height": h}, service_workers="block"
            )
            page.route("**/*", serve)
            page.route_web_socket("**/*", connect)
            page.on("pageerror", lambda _: failures.append("JavaScript-Fehler"))
            page.goto(origin + prefix)
            online = page.evaluate("""() => new Promise(resolve => {
                if (!window.Wallpanel) return resolve(false);
                const timeout = setTimeout(() => resolve(false), 5000);
                Wallpanel.onStatus(status => {
                    if (status === 'online') {
                        clearTimeout(timeout);
                        resolve(true);
                    }
                });
            })""")
            if not online:
                failures.append("Keine Initialisierung über /client.js")
            if len(sockets) != 1:
                failures.append("Genau ein WebSocket erwartet")
            image = destination / f"{w}x{h}.png"
            # Headless Chrome can report an empty compositor surface just
            # after navigation. Wait for paint only on this specific error.
            try:
                page.screenshot(path=image)
            except BrowserError as error:
                if "Unable to capture screenshot" not in str(error):
                    raise
                page.evaluate(
                    "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                )
                page.screenshot(path=image)
            print(image)
            page.close()
        browser.close()
    if failures:
        raise ValueError(", ".join(sorted(set(failures))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["new", "check", "preview", "zip"])
    parser.add_argument("id")
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    if (args.command == "new") != (args.name is not None):
        parser.error("Nur new benötigt einen zusätzlichen Namen in Anführungszeichen.")
    try:
        if args.command == "new":
            print(create(args.id, args.name))
        manifest, files, data = package(args.id)
        sizes = {k: len(v) for k, v in files.items() if storage.SOURCE.fullmatch(k)}
        for k, size in sizes.items():
            print(f"{k}  {size} B")
        total = sum(sizes.values())
        print(f"Quelltext gesamt  {total} B · ZIP geprüft  {len(data)} B")
        if total + (storage.ROOT / "client.js").stat().st_size > 50000:
            print("Hinweis: Quelltext mit /client.js überschreitet das Ziel von 50 KB.")
        if args.command in ("zip", "preview"):
            out = OUTPUT / args.id
            out.mkdir(parents=True, exist_ok=True)
            if args.command == "zip":
                target = out / (args.id + ".zip")
                target.write_bytes(data)
                print(target)
            else:
                preview(manifest, files, out)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
