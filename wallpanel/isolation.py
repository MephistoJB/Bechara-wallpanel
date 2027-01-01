"""Trusted shell and narrow, independent bindings for sockets and frame files."""

import base64
import hashlib
import hmac
import html
import json

from aiohttp import web

from .storage import ROOT

HOST_JS = (ROOT / "host.js").read_text()
ALARM_JS = (ROOT / "alarm-host.js").read_text() + "\n" + HOST_JS
MEMORY_JS = (ROOT / "memory-host.js").read_text() + "\n"
INTERCOM_JS = (ROOT / "intercom-host.js").read_text() + "\n"
HASHES = {
    prefix + script: base64.b64encode(
        hashlib.sha256((prefix + script).encode()).digest()
    ).decode()
    for prefix in ("", INTERCOM_JS)
    for script in (HOST_JS, ALARM_JS, MEMORY_JS + HOST_JS, MEMORY_JS + ALARM_JS)
}
HOST = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wallpanel</title><link rel="icon" href="data:,">
<style>body{margin:0;background:#111}iframe{position:fixed;width:100%%;height:100%%;border:0}
button{position:fixed;top:8px;right:8px;min-height:44px}#stale{position:fixed;top:0;left:0;right:0;padding:6px;text-align:center;background:#242220;color:#ffdea2;font:16px sans-serif;pointer-events:none}</style></head>
<body><iframe id="panel" title="Dashboard" sandbox="allow-scripts" referrerpolicy="no-referrer"
data-frame="%s" data-proof="%s"%s></iframe>
<div hidden role="status" id="stale">Daten möglicherweise veraltet · Verbindung wird hergestellt</div>
<button hidden id="refresh">Dashboard neu laden</button>
%s<script>%s</script></body></html>"""
REPORT = """<a href="report?panel=1" style="position:fixed;right:8px;bottom:8px;
padding:0 15px;line-height:46px;background:#075e52;color:white;
border:1px solid #fff9;border-radius:12px;font-family:sans-serif;text-decoration:none">Problem melden</a>"""
FRAME = "/frame/{key}/{tag}/"


def binding(sid, doc, scope):
    # The cookie digest never leaves the server. An asset grant cannot be
    # replayed as a WebSocket protocol or exchanged for an OAuth credential.
    message = f"{scope}:{doc['manifest']['id']}:{doc.get('generation', 0)}:{doc.get('publication', 0)}"
    return hmac.digest(sid.encode(), message.encode(), "sha256").hex()


def shell(
    sid,
    doc,
    origin,
    report=False,
    *,
    user=None,
    control=False,
    rooms=None,
    labels=None,
    epoch=None,
    voice_config=None,
):
    alarm = origin.startswith("https://") and any(
        row.get("control") and row.get("alarm")
        for row in doc["manifest"].get("entities", [])
    )
    script = ALARM_JS if alarm else HOST_JS
    scope = ""
    if user and doc["manifest"].get("display_memory") is True:
        script = MEMORY_JS + script
        # The device store must never cross users, rights or dashboard generations.
        identity = (
            user,
            doc["manifest"]["id"],
            doc.get("generation", 0),
            doc.get("publication", 0),
            bool(control),
        )
        tag = hashlib.sha256(repr(identity).encode()).hexdigest()
        scope = f' data-store="{tag}"'
    if voice_config is not None:
        rooms = voice_config["rooms"]
        labels = voice_config["labels"]
        epoch = voice_config["epoch"]
    mic = bool(
        control
        and user
        and (voice_config is not None or (rooms and labels))
        and epoch
        and origin.startswith("https://")
    )
    if mic:
        script = INTERCOM_JS + script
        cfg = {"rooms": rooms, "labels": {k: labels[k] for k in rooms}, "epoch": epoch}
        if voice_config is not None:
            cfg.update(multi=voice_config["multi"], delay=voice_config["delay"])
        scope += f' data-intercom="{html.escape(json.dumps(cfg))}"'
    path = FRAME.format(key=doc["manifest"]["id"], tag=binding(sid, doc, "frame"))
    proof = binding(sid, doc, "socket")
    ws = origin.replace("http", "ws", 1)
    csp = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
        f"script-src 'sha256-{HASHES[script]}'; style-src 'unsafe-inline'; img-src data:; "
        f"frame-src {origin}{path}; connect-src {ws} {origin}/dashboard/"
    )
    response = web.Response(
        text=HOST % (path, proof, scope, REPORT if report else "", script),
        content_type="text/html",
        headers={"Content-Security-Policy": csp},
    )
    if mic:
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(self), geolocation=(), payment=()"
        )
    response.enable_compression()
    return response


def frame_policy(origin, key, tag):
    source = origin + FRAME.format(key=key, tag=tag)
    # Descendant documents inherit the opaque sandbox. Keep the worker
    # fallback (child-src) closed even on older WebViews.
    return (
        "sandbox allow-scripts; default-src 'none'; base-uri 'none'; "
        "frame-ancestors 'self'; form-action 'none'; connect-src 'none'; "
        "worker-src 'none'; frame-src https:; child-src 'none'; "
        f"script-src 'unsafe-inline' {origin}/client.js {source}; "
        f"style-src 'unsafe-inline' {source}; img-src {source} data:; "
        f"font-src {source} data:; media-src {source} data:"
    )
