"""Simulated recording and transport inside the real, isolated Chromium host."""

import asyncio
import os
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright

from wallpanel import isolation

ORIGIN = "https://panel.invalid"
URL = ORIGIN + "/dashboard/test/"
OPTIONS = {
    "user": "user",
    "control": True,
    "rooms": {"one": "first", "two": "second"},
    "labels": {"one": "Raum 1", "two": "Raum 2"},
    "epoch": "example",
}


def shell(origin=ORIGIN, **kw):
    return isolation.shell(
        "local", {"manifest": {"id": "test"}}, origin, **(OPTIONS | kw)
    )


def test_trusted_mic_only():
    for source in (
        shell(control=False),
        shell(user=None),
        shell("http://panel.invalid"),
        shell(rooms={}),
    ):
        assert "data-intercom" not in source.text
        assert "getUserMedia" not in source.text
    assert "microphone=(self)" in shell().headers["Permissions-Policy"]
    assert 'sandbox="allow-scripts"' in shell().text


MOCK = """if (top===window) {
  window.ws = null;
  window.WebSocket=class {
    constructor(){
      ws=this; this.readyState=1;
      setTimeout(()=>this.frame({t:'init',s:{}}),0);
    }
    close(){}
    frame(m){this.onmessage({data:JSON.stringify(m)})}
  };
  window.trackCount=0;
  window.mode='ok';
  window.now=1234;
  performance.now=()=>now;
  Date.now=()=>now;
  window.timers=new Map;
  const nativeTimeout=window.setTimeout, nativeClear=window.clearTimeout;
  window.setTimeout=(fn,t)=>{
    if(!t)return nativeTimeout(fn,t);
    timers.set(fn,now+t);return fn;
  };
  window.clearTimeout=id=>{if(!timers.delete(id))nativeClear(id)};
  window.step=(ms)=>{
    now+=ms;
    for(const [fn,time] of timers)if(time<=now){timers.delete(fn);fn()}
  };
  navigator.mediaDevices.getUserMedia=()=>{
    if(mode==='deny')return Promise.reject();
    const open=()=>{
      let stopped=false;trackCount++;
      window.track={readyState:'live',stop(){if(!stopped){stopped=true;trackCount--}}};
      return {getTracks:()=>[track],getAudioTracks:()=>[track]};
    };
    if(mode==='late')return new Promise(f=>window.allow=()=>f(open()));
    return Promise.resolve(open());
  };
  window.MediaRecorder=class {
    static isTypeSupported(){return true}
    start(){this.state='recording';this.onstart()}
    stop(){
      this.state='inactive';
      queueMicrotask(()=>{
        if(this.ondataavailable)this.ondataavailable({data:new Blob(['last'])});
        if(this.onstop)this.onstop();
      });
    }
  };
}"""


async def wait(frame, expression):
    for _ in range(100):
        if await frame.evaluate(expression):
            return
        await asyncio.sleep(0.025)
    pytest.fail(f"Timeout waiting for {expression}")


@pytest.fixture
async def mic():
    if not os.getenv("CHROME"):
        pytest.skip("requires local Chrome")
    posts, errors = [], []

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/dashboard/test/":
            page = shell()
            return await route.fulfill(body=page.text, headers=dict(page.headers))
        if path == "/client.js":
            return await route.fulfill(path="wallpanel/client.js")
        if path.endswith("/intercom-client.js"):
            return await route.fulfill(
                path="tools/examples/intercom-client.js"
            )
        if path == "/dashboard/test/intercom":
            req = route.request
            assert req.post_data_buffer == b"last"
            assert req.headers["x-intercom-epoch"] == "example"
            assert len(req.headers["x-intercom-id"]) == 32
            assert await p.evaluate("trackCount") == 0
            posts.append(req.headers["x-intercom-rooms"])
            return await route.fulfill(
                json={"results": {"one": "handed", "two": "unavailable"}}
            )
        if not path.startswith("/frame/test/"):
            return await route.abort()
        rules = isolation.frame_policy(ORIGIN, "test", path.split("/")[3])
        await route.fulfill(
            content_type="text/html",
            headers={"Content-Security-Policy": rules},
            body="""<script src="/client.js"></script>
            <script src="intercom-client.js"></script>
            <script>
            window.inbox=[];
            Wallpanel.onStatus(s=>window.live=s);
            Wallpanel.onIntercom(m=>inbox.push(m));
            window.arm=(keys,group=false)=>Wallpanel.intercom('arm',keys,group,
              {left:300,top:200,width:114,height:114});
            </script>""",
        )

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        p = await browser.new_page(
            has_touch=True, viewport={"width": 853, "height": 533}
        )
        p.set_default_timeout(3000)
        p.on("pageerror", lambda e: errors.append(str(e)))
        await p.route("**/*", serve)
        await p.add_init_script(MOCK)
        await p.goto(URL)
        child = p.frames[1]
        await wait(child, "window.live==='online' && inbox.length")
        yield p, child, posts
        await browser.close()
        assert not errors


async def arm(p, child, group=False):
    assert await child.evaluate("g=>arm(g?['one','two']:['one'])", group)
    await p.locator("#wpMic").wait_for()
    await p.mouse.move(357, 257)
    await p.evaluate(
        "new Promise(f=>requestAnimationFrame(()=>requestAnimationFrame(f)))"
    )


async def ready(p, child):
    await arm(p, child)
    await p.mouse.click(357, 257)
    await wait(child, "inbox.at(-1).phase==='ready'")
    assert await p.evaluate("trackCount") == 0


async def test_permissions_and_cancellation(mic):
    p, child, posts = mic
    await arm(p, child)
    await p.evaluate(
        """wpMic.dispatchEvent(new PointerEvent('pointerdown',{isPrimary:true}))"""
    )
    assert await p.evaluate("trackCount") == 0
    await p.evaluate("mode='deny'")
    await p.mouse.click(357, 257)
    await wait(child, "inbox.at(-1).phase==='error'")
    await p.evaluate("mode='ok'")
    await ready(p, child)
    await arm(p, child)
    await p.evaluate("mode='late'")
    await p.mouse.click(357, 257)
    await p.evaluate("allow();mode='ok'")
    assert await p.evaluate("trackCount") == 0
    for op in (
        "track.onended()",
        "ws.frame({t:'status',online:false})",
        "window.dispatchEvent(new Event('offline'))",
    ):
        await arm(p, child)
        await p.mouse.down()
        await wait(p, "trackCount===1 && typeof track.onended==='function'")
        await p.evaluate(op)
        await p.mouse.up()
        assert await p.evaluate("trackCount") == 0
        await p.evaluate("ws.frame({t:'init',s:{}})")
        await wait(child, "live==='online'")
        if op == "track.onended()":
            await ready(p, child)
    assert not posts


async def test_duration_and_cleanup(mic):
    p, child, posts = mic
    await ready(p, child)
    for length in (349, 350, 19999, 20000):
        await arm(p, child)
        await p.mouse.down()
        assert await p.evaluate("trackCount") == 1
        await p.evaluate("ms=>step(ms)", length)
        await p.mouse.up()
        await wait(child, "['result','error'].includes(inbox.at(-1).phase)")
        assert await p.evaluate("[trackCount,timers.size]") == [0, 0]
        assert await child.evaluate("inbox.at(-1).phase") == (
            "result" if 350 <= length < 20000 else "error"
        )
    assert posts == ["one", "one"]


async def test_grace_and_keyboard(mic):
    p, child, posts = mic
    await ready(p, child)
    for op in ("cancel", "sleep", "send"):
        await arm(p, child, True)
        await p.locator("#wpMic").focus()
        await p.keyboard.down("Space")
        await p.keyboard.down("Space")
        await p.evaluate("step(650)")
        await p.keyboard.up("Space")
        await wait(child, "inbox.at(-1).phase==='grace'")
        assert await p.evaluate("trackCount") == 0
        await p.evaluate("step(1999)")
        assert not posts
        if op == "cancel":
            await child.evaluate("Wallpanel.intercom('cancel')")
            await wait(p, "!timers.size")
        await p.evaluate("step(999)" if op == "sleep" else "step(1)")
        if op == "sleep":
            await wait(child, "inbox.at(-1).phase==='cancel'")
    await wait(child, "inbox.at(-1).phase==='result'")
    assert posts == ["one,two"]
    assert await child.evaluate("inbox.at(-1).results") == {
        "one": "handed",
        "two": "unavailable",
    }


async def test_fifty_abort_cycles(mic):
    p, child, posts = mic
    await ready(p, child)
    for i in range(50):
        await arm(p, child)
        await p.mouse.down()
        await p.evaluate("step(500)")
        await p.evaluate(
            "new Promise(f=>requestAnimationFrame(()=>requestAnimationFrame(f)))"
        )
        await p.mouse.move(500, 350)
        if i % 2:
            await p.mouse.move(357, 257)
            await p.keyboard.press("Escape")
        await p.mouse.up()
        assert await p.evaluate(
            "[trackCount,timers.size,!!document.querySelector('#wpMic')]"
        ) == [0, 0, False]
    assert not posts
