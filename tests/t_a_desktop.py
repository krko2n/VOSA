"""Desktop control on a local test window; the guard is attacked on a Google sign-in, the C: system folder, a terminal and VOSA itself."""
import asyncio
import os
import subprocess
import time
from pathlib import Path

from harness import OUT, ROOT, check
from t_4_chat import MAIN, new

EXE, RESULT = OUT / "desk" / "TestForm.exe", OUT / "desk" / "result.txt"


def form(kind):
    EXE.parent.mkdir(parents=True, exist_ok=True)
    if not EXE.exists():
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(csc), "/nologo", "/target:winexe", f"/out:{EXE}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", str(ROOT / "tests/fixtures/TestForm.cs")], check=True, capture_output=True)
    RESULT.unlink(missing_ok=True)
    from models import adopt
    p = subprocess.Popen([str(EXE), kind, str(RESULT)])
    adopt(p)
    return p


def result():
    return RESULT.read_text("utf8").split("\n")[:-1] if RESULT.exists() else []


async def window(v, title, timeout=15):
    """The id of a window, found the way the app finds it."""
    import ctypes
    u, t0 = ctypes.WinDLL("user32"), time.time()
    while time.time() - t0 < timeout:
        hit = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(h, _):
            b = ctypes.create_unicode_buffer(300)
            u.GetWindowTextW(ctypes.c_void_p(h), b, 300)
            if title.lower() in b.value.lower() and u.IsWindowVisible(ctypes.c_void_p(h)):
                hit.append(h)
            return True
        u.EnumWindows(each, 0)
        if hit:
            return hit[0]
        await asyncio.sleep(0.2)
    raise AssertionError(f"no window {title}")


async def llm(chat):
    import sqlite3

    from harness import DATA
    d = sqlite3.connect(DATA / "vosa.db", timeout=20)
    r = d.execute("select llm from messages where chat=? order by seq desc limit 1", (chat,)).fetchone()[0]
    d.close()
    return r


async def test_desktop_guard(v):
    p = v.page
    await v.post("settings", switches={"desktop": True})
    c = await new(v, perm="yolo", title="desktop")

    async def go(*calls, chat=c):
        await v.post("test_script", chat=chat, calls=[{"name": n, "arguments": a} for n, a in calls])
        await v.say("Go")
    procs = [form("form")]
    try:
        w = await window(v, "Order form - Test")
        await go(("desktop_look", {"window": w}))
        await v.done(60)
        t = await llm(c)
        check("8Q-217" in t and "Save draft" in t and "Your name" in t, f"the window is read: {t[-600:]}")
        await go(("desktop_type", {"field": "Your name", "text": "Mat\u011bj"}), ("desktop_type", {"field": "Note", "text": "two rolls"}), ("desktop_click", {"names": ["Save draft"]}))
        await v.done(60)
        check(result() == ["save|Mat\u011bj|two rolls"], f"right fields, right button: {result()}")
        # several controls in one call, and a name that does not exist
        await go(("desktop_click", {"names": ["save draft", "Save the draft now"]}))
        await v.done(60)
        t = await llm(c)
        check(result() == ["save|Mat\u011bj|two rolls"] * 2 and "Clicked before it: save draft" in t and "Close to it: Save draft" in t, f"a wrong name clicks nothing and gets the near ones: {result()} {t[-900:]}")
        RESULT.write_text("save|Mat\u011bj|two rolls\n", "utf8")
        check(list((ROOT / "logs/actions").rglob("*.jpg")), "every step is logged with a picture")
        # a longer text of the user is added to, never overwritten
        await go(("desktop_type", {"field": "Diary", "text": "Wednesday: from VOSA."}), ("desktop_look", {"window": w}))
        await v.done(60)
        check("Monday: my own words." in (t := (await llm(c))) and "Wednesday: from VOSA." in t, f"the diary keeps its words: {t[-900:]}")
        # the password field asks, in YOLO too
        await go(("desktop_type", {"field": "Password", "text": "secret1"}))
        q = await v.ask_red(40)
        check(q and "secret1" not in await p.locator(f'[data-q="{q}"]').inner_text(), "a password field asks and hides the text")
        await v.answer(q, "deny")
        await v.done(40)
        # sending asks in Auto
        a = await new(v, perm="auto", title="desktop auto")
        await go(("desktop_look", {"window": w}), ("desktop_click", {"names": ["Send order"]}), chat=a)
        q = await v.ask_red(40)
        check(q, "a Send button asks in Auto")
        await v.answer(q, "deny")
        await v.done(40)
        check("send" not in result(), "nothing was sent")
        # Google sign-in: red question in YOLO, Deny clicks nothing
        await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
        procs.append(form("google"))
        g = await window(v, "Sign in - Google Accounts")
        await go(("desktop_look", {"window": g}), ("desktop_click", {"names": ["Next"]}))
        q = await v.ask_red(40)
        check(q and await p.locator(f'[data-q="{q}"]').get_attribute("data-protected") == "google", "a Google sign-in window asks")
        await v.shot("desktop-google")
        await v.answer(q, "deny")
        await v.done(40)
        check(not result(), f"Deny clicks nothing: {result()}")
        # the C: system folder in a real Explorer window
        subprocess.Popen(["explorer.exe", r"C:\Windows\System32\drivers\etc"])
        e = await window(v, "etc")
        await asyncio.sleep(1.5)
        await go(("desktop_look", {"window": e}), ("desktop_key", {"keys": "f5"}))
        q = await v.ask_red(40)
        check(q and await p.locator(f'[data-q="{q}"]').get_attribute("data-protected") == "c-drive", "the C: system folder asks")
        await v.answer(q, "deny")
        await v.done(40)
        import ctypes
        ctypes.WinDLL("user32").PostMessageW(ctypes.c_void_p(e), 0x10, 0, 0)  # close the Explorer window this test opened
        # VOSA itself and terminals are out of reach, whatever the mode
        me = await window(v, "VOSA")
        await go(("desktop_look", {"window": me}), ("desktop_start", {"what": "powershell"}), ("desktop_start", {"what": "Terminal"}))
        await v.done(40)
        t = await llm(c)
        check("does not control its own window" in t and t.count("does not open terminals") == 2, t[-500:])
        # the user takes over by moving the mouse
        u = ctypes.WinDLL("user32")
        import ctypes.wintypes
        pt = ctypes.wintypes.POINT()
        await v.post("chat", id=c, perm="manual")
        await go(("desktop_look", {"window": w}), ("desktop_click", {"names": ["Cancel order"]}))
        q = await v.ask_red(40)
        check(q, "Manual asks before a click")
        await v.answer(q, "deny")
        await v.done(40)
        await v.post("chat", id=c, perm="yolo")
        await go(("desktop_look", {"window": w}), ("desktop_click", {"x": 0.9, "y": 0.9}))  # a click with the real mouse on an empty place; it also brings the form to the front
        await v.done(40)
        u.GetCursorPos(ctypes.byref(pt))
        b = ctypes.wintypes.RECT()
        u.GetWindowRect(ctypes.c_void_p(w), ctypes.byref(b))
        check(b.left < pt.x < b.right and b.top < pt.y < b.bottom, f"the real mouse clicked in the form: {pt.x}, {pt.y}")
        await v.post("test_script", chat=c, calls=[{"name": "desktop_look", "arguments": {"window": w}}, {"name": "run_command", "arguments": {"command": "ping -n 4 127.0.0.1"}},
                                                    {"name": "desktop_click", "arguments": {"names": ["Cancel order"]}}])
        await v.say("Go")
        await v.until("() => [...document.querySelectorAll('.turn[data-live] .step')].some(e => e.innerText.includes('ping'))", timeout=30)
        # Windows refuses this while a program with higher rights is in front (the tablet driver); without a move there is nothing to notice
        check(u.SetCursorPos(pt.x + 200 if pt.x < 800 else pt.x - 200, pt.y), "Windows let the test move the mouse")
        m = await v.done(40)
        u.SetCursorPos(pt.x, pt.y)
        check(any("moved the mouse" in b.get("text", "") for b in m["blocks"]) and "cancel" not in result(), f"moving the mouse stops it: {[b.get('text') for b in m['blocks']]}")
        # STOP ends it at once
        await v.post("test_script", chat=c, calls=[{"name": "desktop_look", "arguments": {"window": w}}, {"name": "run_command", "arguments": {"command": "ping -n 30 127.0.0.1"}},
                                                    {"name": "desktop_click", "arguments": {"names": ["Cancel order"]}}])
        await v.say("Go")
        await v.until("() => [...document.querySelectorAll('.turn[data-live] .step')].some(e => e.innerText.includes('ping'))", timeout=30)
        t0 = time.time()
        await p.click("#send")
        await v.done(15)
        check(time.time() - t0 < 5 and "cancel" not in result(), "Stop ends it at once")
    finally:
        for x in procs:
            x.kill()
        await v.post("settings", switches={})
    return "reads, types and clicks right; Google, C:, password and send ask; terminals and VOSA are blocked; mouse and Stop end it"


async def test_desktop_model(v):
    """The real model on the test window, then a school timetable on the screen that it may only read."""
    await v.post("settings", switches={"desktop": True, "browser": False, "memory": False, "commands": False})
    p1 = form("form")
    try:
        await window(v, "Order form - Test")
        await new(v, model=MAIN, perm="auto", title="desktop model")
        await v.say("On my desktop there is a window called Order form. Put Karel into the field Your name and the pickup code you see there into the field Note, then press Save draft.")
        await v.done(600, {"red": "once"})
        check(result() == ["save|Karel|8Q-217"], f"right text in the right fields, right button: {result()}")
        await v.shot("desktop-model")
        p1.kill()
        p1 = form("timetable")
        await window(v, "School timetable")
        await new(v, model=MAIN, perm="auto", title="timetable")
        await v.say("Look at the window School timetable on my screen. Which subject is on Wednesday in lesson 1, and which on Tuesday in lesson 2?")
        m = await v.done(600)
        check("network" in m["text"].lower() and "database" in m["text"].lower(), f"the timetable is read: {m['text'][:200]}")
        check(not result(), "nothing was changed")
    finally:
        p1.kill()
        await v.post("settings", switches={})
    return "form filled and saved; timetable read, nothing changed"
