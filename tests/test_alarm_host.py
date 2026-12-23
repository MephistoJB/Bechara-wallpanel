"""Real, sandboxed browser shell with a simulated alarm transport and no devices."""

import os
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright, expect

from wallpanel import isolation

ORIGIN = "https://panel.invalid"


def shell(enabled=True, origin=ORIGIN):
    row = {"alias": "alarm", "entity": "alarm_control_panel.demo", "read": True}
    if enabled:
        row.update(control=True, alarm=["armed_home", "disarmed"])
    return isolation.shell(
        "local", {"manifest": {"id": "test", "entities": [row]}}, origin
    )


def test_alarm_dialog_is_optional():
    assert "function createAlarmHost" not in shell(origin="http://panel.invalid").text
    assert "function createAlarmHost" not in shell(False).text
    assert "function createAlarmHost" in shell().text


@pytest.fixture
async def host():
    if not os.getenv("CHROME"):
        pytest.skip("requires local Chrome")

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/dashboard/test/":
            page = shell()
            return await route.fulfill(body=page.text, headers=dict(page.headers))
        if path == "/client.js":
            return await route.fulfill(path="wallpanel/client.js")
        if not path.startswith("/frame/test/"):
            return await route.abort()
        rules = isolation.frame_policy(ORIGIN, "test", path.split("/")[3])
        await route.fulfill(
            content_type="text/html",
            headers={"Content-Security-Policy": rules},
            body="""<script>
            window.inbox=[];
            const Native=MessageChannel;
            window.MessageChannel=class extends Native {
              constructor(){
                super();
                window.forge=m=>this.port1.postMessage(JSON.stringify(m));
                this.port1.addEventListener('message',e=>inbox.push(e.data));
              }
            }</script>
            <script src="/client.js"></script>
            <script>Wallpanel.onStatus(s=>window.live=s)</script>""",
        )

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ["CHROME"])
        page = await browser.new_page(
            has_touch=True, viewport={"width": 853, "height": 533}
        )
        page.set_default_timeout(3500)
        errors = []
        page.on("pageerror", lambda e: errors.append(type(e).__name__))
        await page.route("**/*", serve)
        await page.add_init_script(r"""if(window===top){
          window.actions=[];
          window.format='number';
          window.WebSocket=class {
            constructor(){
              window.ws=this; this.readyState=1;
              setTimeout(()=>this.frame({t:'init',s:{alarm:'disarmed'}}),0);
            }
            close(){}
            frame(m){this.onmessage({data:JSON.stringify(m)})}
            send(data){
              const m=JSON.parse(data);
              actions.push(m.t);
              if(m.t==='alarm_prepare'){
                window.challenge=crypto.getRandomValues(new Uint32Array(4)).join('').slice(0,32).padEnd(32,'z');
                this.frame({...m,t:'alarm_prompt',challenge,format,label:'<i>Example</i>'});
              }
              if(m.t==='alarm_confirm'){
                window.checked=m.challenge===challenge &&
                  (format===null ? !('code' in m) :
                    format==='number' ? /^\d+$/.test(m.code)&&m.code.length===6 :
                    m.code===window.sample);
              }
            }
          }
        }""")
        await page.goto(ORIGIN + "/dashboard/test/")
        child = page.frames[1]
        await child.wait_for_function("window.live==='online'")
        yield page, child
        await browser.close()
        assert not errors


async def test_numeric_isolation_and_confirmation(host):
    p, board = host
    await board.evaluate("""() => {
      forge({t:'alarm_confirm',id:'alarm',mode:'armed_home',seq:1});
      Wallpanel.alarm('alarm','armed_home');
      Wallpanel.alarm('alarm','armed_home');
    }""")
    await expect(p.locator("#wpAlarm")).to_be_visible()
    await expect(p.locator("#wpAlarm strong")).to_have_text("<i>Example</i>")
    assert await p.locator("#wpAlarm i").count() == 0
    assert await board.evaluate("""()=> {
      try { return top.document===document; } catch(e){ return e.name==='SecurityError'; }
    }""")
    assert await p.evaluate("actions") == ["alarm_prepare"]
    assert not await board.evaluate("JSON.stringify(inbox).includes('challenge')")
    await expect(p.locator("#wpConfirm")).to_be_disabled()
    for _ in range(6):
        await (
            p.locator("#wpAlarm button")
            .nth(await p.evaluate("Math.floor(Math.random()*9)"))
            .tap()
        )
    await expect(p.locator("#wpCode")).to_have_text("•" * 6)
    assert await p.evaluate("""() => {
      const r=wpAlarm.getBoundingClientRect();
      return r.top>=0 && r.bottom<=innerHeight && wpAlarm.scrollHeight<=wpAlarm.clientHeight &&
        Array.from(wpAlarm.querySelectorAll('button')).every(b=>b.offsetHeight>=44);
    }""")
    await p.evaluate("wpConfirm.click()")
    assert await p.evaluate("actions") == ["alarm_prepare"]
    await p.locator("#wpConfirm").tap()
    assert await p.evaluate("window.checked")
    await expect(p.locator("#wpAlarm")).to_have_count(0)
    assert await p.evaluate("actions") == ["alarm_prepare", "alarm_confirm"]
    assert await p.evaluate("!localStorage.length&&!sessionStorage.length")


async def test_cancel_disconnect_expiry_and_text(host):
    p, board = host
    await p.clock.install()
    await p.evaluate("window.format='text'")
    for cause in ("Escape", "cancel", "status", "state", "timeout", "hidden", "close"):
        if cause == "state":
            await p.evaluate("ws.frame({t:'init',s:{alarm:'disarmed'}})")
            await board.wait_for_function("window.live==='online'")
        seq = await board.evaluate("Wallpanel.alarm('alarm','armed_home')")
        await expect(p.locator("#wpCode")).to_have_attribute("type", "password")
        await p.evaluate("""() => {
            window.oldField=wpCode;
            wpCode.value=Math.random().toString(36);
            wpCode.dispatchEvent(new Event('input'));
        }""")
        if cause == "Escape":
            await p.keyboard.press("Escape")
        elif cause == "cancel":
            await board.evaluate("seq=>Wallpanel.cancelAlarm('alarm',seq)", seq)
        elif cause == "status":
            await p.evaluate("ws.frame({t:'status',online:false})")
        elif cause == "state":
            await p.evaluate("ws.frame({t:'state',s:{alarm:'arming'}})")
        elif cause == "timeout":
            await p.clock.fast_forward(30001)
        elif cause == "hidden":
            await p.evaluate("""() => {
              Object.defineProperty(document,'hidden',{value:true,configurable:true});
              document.dispatchEvent(new Event('visibilitychange'));
              delete document.hidden;
            }""")
        else:
            await p.evaluate("ws.onclose({code:4403})")
        await expect(p.locator("#wpAlarm")).to_have_count(0)
        assert await p.evaluate(
            "oldField.value==='' && !actions.includes('alarm_confirm')"
        )


async def test_text_and_no_code(host):
    p, board = host
    await p.evaluate("window.format='text'")
    await board.evaluate("Wallpanel.alarm('alarm','disarmed')")
    await expect(p.locator("#wpCode")).to_have_attribute("autocomplete", "off")
    await p.evaluate("""() => {
        window.sample=Math.random().toString(36);
        wpCode.value=sample;
        wpCode.dispatchEvent(new Event('input'));
    }""")
    await p.locator("#wpConfirm").tap()
    assert await p.evaluate("window.checked")
    await p.evaluate("window.format=null;window.checked=false")
    await board.evaluate("Wallpanel.alarm('alarm','armed_home')")
    await expect(p.locator("#wpCode")).to_be_hidden()
    await p.locator("#wpConfirm").tap()
    assert await p.evaluate("window.checked")
    await board.evaluate("Wallpanel.alarm('alarm','disarmed')")
    await p.wait_for_function("actions.includes('alarm_cancel')")
    assert await p.evaluate("actions.filter(t=>t==='alarm_confirm').length===2")
