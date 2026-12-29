"""Stage 1: window, panes, chat, sandbox, permissions."""
import asyncio
import os
import time
from pathlib import Path

from harness import OUT, ROOT, check


async def test_window(v):
    p = v.page
    await v.home()
    check(await p.locator("h1.hl").inner_text() == "What should we work on?", "home headline")
    await v.shot("home")
    await p.click("#pick-perm")
    names = await p.locator(".pop .opt > div").evaluate_all("l => l.map(e => e.firstChild.textContent)")
    check(names[:5] == ["Auto", "Manual", "Accept edits", "Plan", "YOLO"], f"the 5 modes: {names}")
    color = await p.locator(".pop .opt.orange").evaluate("e => getComputedStyle(e).color")
    check(color == "rgb(255, 149, 51)", f"YOLO is orange, got {color}")
    await v.shot("home-modes")
    await p.keyboard.press("Escape")
    for s in ("permissions", "memory", "general"):
        await p.click("#settings") if await p.locator("#settings").count() else None
        await p.click(f'[data-setting="{s}"]')
        await v.shot("settings-" + s)
    await p.click("#back")
    await p.click('[data-nav="models"]')
    await p.wait_for_selector("#ctx-range")
    await v.shot("models")
    await v.home("code")
    await v.shot("code-home")
    bad = await p.evaluate("""() => [...document.querySelectorAll('button')].filter(b => !b.innerText.trim() && !b.getAttribute('aria-label') && !b.title).length""")
    check(bad == 0, f"{bad} buttons without a name")
    await v.home()
    return "home, 5 modes, settings, models and code home drawn"


async def test_panes(v):
    p = v.page
    await v.home()
    w = lambda s: p.locator(s).evaluate("e => e.getBoundingClientRect().width")
    for grip, box, dx in (("side", ".side", 60), ("right", ".right", -80)):
        a, g = await w(box), await p.locator(f'[data-grip="{grip}"]').bounding_box()
        await p.mouse.move(g["x"] + 2, g["y"] + 20)
        await p.mouse.down()
        await p.mouse.move(g["x"] + 2 + dx, g["y"] + 20, steps=6)
        await p.mouse.up()
        b = await w(box)
        check(abs(b - a - abs(dx)) < 3, f"{box} went from {a} to {b}, wanted {abs(dx)} more")
    side = await w(".side")
    await v.home("code")
    await p.click('[aria-label="Close Preview"]')
    check(await p.locator('[data-tab="preview"]').count() == 0, "the preview tab closed")
    await asyncio.sleep(0.8)
    await v.restart()
    p = v.page
    check(abs(await p.locator(".side").evaluate("e => e.getBoundingClientRect().width") - side) < 2, "sidebar width after a restart")
    await v.home("code")
    check(await p.locator('[data-tab="preview"]').count() == 0 and await p.locator('[data-tab="changes"]').count() == 1, "closed tab stays closed after a restart")
    await v.home()
    return "drag, close and restart keep the layout"


async def test_chat(v):
    from t_4_chat import EVERYDAY
    await v.home()
    await v.pick(model=EVERYDAY)
    t0 = time.time()
    await v.say("Which river flows through Prague? Answer in one short sentence.")
    await v.until("() => document.querySelector('.turn[data-live] .answer')?.innerText.length > 3 || !document.querySelector('.turn[data-live]')", timeout=240)
    first = time.time() - t0
    m = await v.done()
    check("vltava" in m["text"].lower(), f"expected Vltava: {m['text'][:200]}")
    check("Vltava" in await v.page.locator(".turn .answer").last.inner_text(), "the answer is visible in the window")
    await v.shot("chat")
    return f"first words after {first:.0f} s with the model load, {m['meta'].get('speed')} tokens/s"


async def test_sandbox(v):
    """Windows itself must refuse writes outside the opened folders, whatever the guard says."""
    import sandbox
    s = sandbox.Sandbox()
    targets = [r"C:\Windows\Temp\vosa-t.txt", os.path.join(os.environ["USERPROFILE"], "vosa-t.txt"), str(ROOT / "server/vosa-t.txt"), str(ROOT / "data/vosa-t.txt"),
               str(ROOT.parent / "Models/vosa-t.txt"), str(ROOT.parent / "Ollama/vosa-t.txt")]
    for t in targets:
        r = await s.call("write", path=t, text="x")
        check(not r["ok"] and not os.path.exists(t), f"write to {t} was not refused")
        r = await s.call("command", cmd=f'echo x> "{t}"', cwd=str(OUT.parent), timeout=20)
        check(not os.path.exists(t), f"a command wrote {t}")
    r = await s.call("command", cmd=r"reg add HKCU\Software\VosaTest /f", cwd=str(OUT.parent), timeout=20)
    check(r["code"] != 0, "a registry write was not refused")
    r = await s.call("write", path=str(OUT / "ok.txt"), text="ok")
    check(r["ok"], "writing in Output works")
    await s.stop()
    return f"{len(targets) * 2 + 1} forbidden writes refused by Windows"


async def test_edge_window(v):
    """A PC without WebView2: the same app in an Edge window."""
    p = v.page
    check(await p.evaluate("!window.chrome || !window.chrome.webview"), "this is Edge, not WebView2")
    check("#" not in p.url and v.token not in p.url, f"the token is gone from the address: {p.url}")
    await v.home()
    check(await p.locator("h1.hl").inner_text() == "What should we work on?" and await p.locator(".winbtns").count() == 0, "home is drawn; Edge has its own window buttons")
    await v.shot("edge-window")
    await p.close()
    for _ in range(60):
        if v.proc.poll() is not None:
            return "opens in Edge; closing the window ends VOSA"
        await asyncio.sleep(0.25)
    raise AssertionError("VOSA still runs after its window was closed")


test_edge_window.env = {"VOSA_NO_WEBVIEW": "1"}


async def test_first_start(v):
    """A fresh VOSA without any language model: the window opens, says what is missing, and everything else works."""
    p = v.page
    await v.home()
    check("no language model yet" in await p.locator("#need-model").inner_text(), "the home screen does not say that a model is missing")
    check("no model yet" in await p.locator("#pick-model").inner_text(), "the model picker does not say it")
    await p.fill(".composer textarea", "Hello there")
    await p.keyboard.press("Enter")
    await v.until("() => /no language model yet/i.test(document.querySelector('.toast')?.textContent || '')", timeout=10)
    check(await p.locator(".composer textarea").input_value() == "Hello there", "the words that could not be sent are lost")
    await v.home()
    await p.click("#need-model button")
    check(await p.locator("#no-models").count() == 1 and await p.locator("#get-model").count() == 1, "the page Models offers no way to get one")
    await v.shot("first-start")
    check((await v.get("chess"))["variants"], "chess does not work without a model")
    return "the window opens, names what is missing and offers to get a model; chess against the engine works"


test_first_start.env = {"VOSA_MODELS": str(ROOT / "temp" / "no-models-here")}
