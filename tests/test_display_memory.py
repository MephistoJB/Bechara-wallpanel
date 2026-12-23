import os
import re

from playwright.async_api import async_playwright

from wallpanel.isolation import shell

ORIGIN = "https://panel.invalid"


def render(user="one", board="first", generation=1, control=False, enable=True):
    doc = {
        "manifest": {"id": board, "display_memory": enable},
        "generation": generation,
    }
    return shell("sid", doc, ORIGIN, user=user, control=control).text


def test_private_scope():
    assert "display:" not in render(enable=False)
    assert "display:" not in render(user=None)
    values = [
        render(),
        render("two"),
        render(board="other"),
        render(generation=2),
        render(control=True),
    ]
    assert len({re.search('data-store="([^"]+)"', s)[1] for s in values}) == 5


async def test_display_reloads_only_bounded_numeric_values():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("CHROME") or None)
        page = await browser.new_page()
        html = render()

        async def route(r):
            content = (
                html
                if r.request.url == ORIGIN + "/"
                else """
<script>
const pair=new MessageChannel();
pair.port1.onmessage=e=>window.result=e.data;
parent.postMessage('display:'+location.pathname,location.origin,[pair.port2]);
</script>"""
            )
            await r.fulfill(content_type="text/html", body=content)

        await page.route("**/*", route)

        async def read():
            await page.goto(ORIGIN)
            child = page.frames[1]
            await child.wait_for_function("window.result!==undefined")
            return await child.evaluate("window.result")

        assert await read() == []
        await page.frames[1].evaluate("""()=>{
          pair.port1.postMessage([[2,1,333]]);
          pair.port1.postMessage([["private"]]);
          pair.port1.postMessage([[Infinity]]);
          pair.port1.postMessage([[-1]]);
          pair.port1.postMessage([[1.1]]);
          pair.port1.postMessage(Array(129).fill([2]));
          pair.port1.postMessage([Array(13).fill(2)]);
        }""")
        await page.wait_for_function("localStorage.length===1")
        assert await read() == [[2, 1, 333]]
        html = render("new")
        assert await read() == []
        await browser.close()
