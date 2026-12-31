"""Jarvis without a sound: his answers are written down instead of played, his orders come from files, and what would change this PC (volume, music, lock) is only noted."""
import asyncio
import ctypes
import json
import subprocess
import time
from pathlib import Path

from harness import DATA, ROOT, SHOTS, check
from t_a_desktop import EXE, form, result

u = ctypes.WinDLL("user32")
u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
OFF = -20000  # in a self-test the orb stands so far left of its real place


def find(title, pid=None):
    """[(handle, rect)] of the visible windows with exactly this title, of VOSA's window when pid is given."""
    import ctypes.wintypes as wt
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(h, _):
        b, r, p = ctypes.create_unicode_buffer(200), wt.RECT(), wt.DWORD()
        u.GetWindowTextW(ctypes.c_void_p(h), b, 200)
        u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(p))
        if b.value == title and u.IsWindowVisible(ctypes.c_void_p(h)) and pid in (None, p.value):
            u.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r))
            out.append((h, (r.left, r.top, r.right, r.bottom)))
        return True
    u.EnumWindows(each, 0)
    return out


async def wait(f, why, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = f()
        r = await r if asyncio.iscoroutine(r) else r
        if r:
            return r
        await asyncio.sleep(0.1)
    raise AssertionError(why)


async def now(v, **d):
    return await v.post("test_jarvis", **d)


async def on(v, **d):
    """Switched on, and past his greeting: he waits for his name."""
    was = (await v.get("jarvis"))["on"]
    r = await now(v)
    if not was:
        await now(v, script=[], clear=True)
    await v.post("jarvis", do="on", on=True)
    h = (await wait(lambda: find("Jarvis", v.proc.pid), "the orb appears"))[0]
    if not was:
        await said(v, "Good ")
        await quiet(v)
    return h


async def quiet(v):
    """One click while he listens: he waits for his name again."""
    async def hears():
        r = await now(v)
        return r["state"] == "hear" or r["ears"] == "off" or r["state"] == "idle" and not r["played"]
    await wait(hears, "he listens after his greeting", 10)
    if (await now(v))["state"] == "hear":
        await v.post("jarvis", do="tap")
        await wait(lambda: _idle(v), "a click ends it")


async def said(v, text, timeout=20):
    """Wait until he has said (or shown) something with these words."""
    async def f():
        return next((x["say"]["text"] for x in reversed((await now(v))["sent"]) if x.get("say") and text.lower() in x["say"]["text"].lower()), None)
    try:
        return await wait(f, "", timeout)
    except AssertionError:
        raise AssertionError(f"he did not say {text!r}: {[x['say'] and x['say']['text'] for x in (await now(v))['sent'] if 'say' in x][-6:]}")


def mouse(h, x, y, x2=None, y2=None, button="L"):
    """Mouse messages for one window only; the real mouse does not move."""
    at = lambda a, b: ctypes.c_ssize_t((int(b) & 0xFFFF) << 16 | int(a) & 0xFFFF)
    down, up = (0x201, 0x202) if button == "L" else (0x204, 0x205)
    u.PostMessageW(ctypes.c_void_p(h), down, ctypes.c_void_p(1), at(x, y))
    if x2 is not None:
        for i in range(1, 9):
            time.sleep(0.03)
            r = find_rect(h)
            u.PostMessageW(ctypes.c_void_p(h), 0x200, ctypes.c_void_p(1), at(x, y) if r is None else at(x + (x2 - x) / 8, y + (y2 - y) / 8))
    u.PostMessageW(ctypes.c_void_p(h), up, ctypes.c_void_p(0), at(x, y))


def find_rect(h):
    import ctypes.wintypes as wt
    r = wt.RECT()
    return (r.left, r.top, r.right, r.bottom) if u.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)) else None


async def test_jarvis_soul(v):
    """The orb behaves like something alive: it notices the mouse, looks at whoever speaks to it, looks at its work, and a frame with a few words closes around what it presses."""
    from PIL import Image
    await v.post("jarvis", do="word", on=True)
    h, r = await on(v)
    await wait(lambda: find_rect(h)[0] < OFF / 2, "he stands in his place", 5)

    async def soul(seconds=1.2, **orb):
        await now(v, orb=orb)
        await asyncio.sleep(seconds)
        f = SHOTS / "jarvis-soul"
        f.with_suffix(".txt").unlink(missing_ok=True)
        await now(v, orb={"shot": str(f)})
        await wait(lambda: f.with_suffix(".txt").exists(), "the picture is saved")
        return json.loads(Path(f"{f}-soul.json").read_text())

    def side(left):  # the light in the outer part of one half of the picture
        im = Image.open(SHOTS / "jarvis-soul-orb.png").convert("RGBA")
        n = im.width
        return sum(max(im.getpixel((x if left else n - 1 - x, y))[:3]) for x in range(int(n * .085)) for y in range(n))
    a = await soul(state="idle", mouse=[0.9, 0.05])
    check(a["x"] > 0.35 and a["near"] > 0.6 and side(False) > side(True) * 1.15, f"the mouse on the right: he looks there and his cloth reaches out: {a} {side(True)} {side(False)}")
    b = await soul(state="idle", mouse=[-0.9, 0.05])
    check(b["x"] < -0.35 and side(True) > side(False) * 1.15, f"the mouse on the left: {b} {side(True)} {side(False)}")
    c = await soul(state="hear", mouse=None)
    check(abs(c["x"]) < 0.2 and abs(c["y"]) < 0.2 and c["pupil"] > 1.2 and c["size"] > 1.02, f"called, he looks straight at you, wide awake: {c}")
    m = (await v.get("jarvis"))["screens"][0]["work"]
    d = await soul(1.0, state="work", point=[m[0] + 300, m[1] + 200], size=[86, 40], what='Click "Equals"')
    x, y = find_rect(h)[0] - OFF - m[0] - 300, find_rect(h)[1] - m[1] - 200
    check((d["x"] < -0.2 if x > abs(y) else d["y"] < -0.2 if y > 0 else True), f"he looks at the place where he works: {d}, it is {-x}, {-y} away")
    e = Image.open(SHOTS / "jarvis-soul-mark.png").convert("RGBA")
    orange = [(i, j) for i in range(e.width) for j in range(e.height) if (q := e.getpixel((i, j)))[3] > 200 and q[0] > 200 and q[1] < 160 and q[2] < 90]
    check(e.width >= 86 + 20 and len(orange) > 60, f"the frame around the control: {e.size}, {len(orange)}")
    t0, lids = time.time(), [(await soul(0.05, state="idle", mouse=None))["lid"]]
    while min(lids) > 0.8 and time.time() - t0 < 25:
        lids.append((await soul(0.03))["lid"])
    check(min(lids) <= 0.8, f"he blinks: {min(lids)}")
    await v.post("jarvis", do="on", on=False)
    return f"looks {a['x']:.2f} and {b['x']:.2f} at the mouse, pupil {c['pupil']:.2f} when called, a blink after {time.time() - t0:.0f} s"


async def test_jarvis_orb(v):
    """The switch, the corner, the monitor picker, dragging, and the window that goes to the background and comes back."""
    p = v.page
    await wait(lambda: not find("Jarvis", v.proc.pid), "off at first", 3)  # the orb of a test before may still fade out
    await v.post("jarvis", do="monitor", name="")
    await p.evaluate("import('/ui/core.js').then(m => m.fire('view', 'settings:jarvis'))")
    await p.wait_for_selector('[data-jarvis="on"]')
    await v.post("jarvis", do="word", on=True)
    await now(v, script=[], clear=True)
    await p.click('[data-jarvis="on"]')
    h, r = (await wait(lambda: find("Jarvis", v.proc.pid), "the orb appears"))[0]
    await said(v, "Good ")
    await quiet(v)  # he greets and listens first, the rest is measured after it
    d = await v.get("jarvis")
    L = d["screens"]
    s = next(m for m in L if m["name"] == d["screen"])
    check(s["main"], "the main monitor at first")

    def at(m, r):  # the ring stands 10 px from the edges of the free area
        k = (r[2] - r[0]) / 136
        return r[2] - OFF - 5 * k, r[3] - 5 * k, m["work"][2], m["work"][3]
    await wait(lambda: find_rect(h)[0] < OFF / 2, "his first picture puts him in his place", 5)
    x, y, X, Y = at(s, find_rect(h))
    check(abs(x - X) < 6 and abs(y - Y) < 6, f"in the bottom right corner: {x}, {y} of {X}, {Y}")
    await v.shot("jarvis-settings")
    if len(L) > 1:
        other = next(m for m in L if not m["main"])
        await p.click(f'[data-monitor="{other["name"]}"]'.replace("\\", "\\\\"))
        await wait(lambda: abs(at(other, find_rect(h))[0] - other["work"][2]) < 6, f"the orb moves to the other monitor: {find_rect(h)}")
        await p.wait_for_selector(".mon.on")
        s = other
    # dragging: 300 px to the left and 200 up; the place is kept
    a = find_rect(h)
    mid = (a[2] - a[0]) / 2
    mouse(h, mid, mid, mid - 300, mid - 200)
    await wait(lambda: abs(find_rect(h)[0] - a[0] + 300) < 40 and abs(find_rect(h)[1] - a[1] + 200) < 40, f"it follows the mouse: {a} {find_rect(h)}")
    await wait(lambda: _place(v, s["name"]), "the place is remembered")
    b = find_rect(h)
    await v.post("jarvis", do="screens")
    await asyncio.sleep(0.4)
    check(max(abs(i - j) for i, j in zip(find_rect(h), b)) <= 2, f"and it stays there: {b} {find_rect(h)}")
    await v.post("jarvis", do="corner")
    await wait(lambda: max(abs(i - j) for i, j in zip(find_rect(h), a)) <= 2, "back to the corner")
    # he moves while he does something, slowly while he waits for his name, and not at all when nobody listens or the user wants it so
    async def frames(state, seconds=1):
        await now(v, orb={"state": state})
        await asyncio.sleep(1)
        n = []
        for k in "ab":
            f = SHOTS / f"jarvis-frames-{k}"
            f.with_suffix(".txt").unlink(missing_ok=True)
            await now(v, orb={"shot": str(f)})
            await wait(lambda: f.with_suffix(".txt").exists(), "the picture is saved")
            n.append(int(f.with_suffix(".txt").read_text()))
            await asyncio.sleep(seconds)
        return (n[1] - n[0]) / seconds
    await v.post("jarvis", do="word", on=True)
    check((n := await frames("think")) > 15, f"he moves while he thinks: {n} pictures in a second")
    check(6 <= (n := await frames("idle", 5)) <= 24, f"at rest he needs few pictures, more only for a look or a blink: {n} a second")
    check((n := await frames("deaf")) <= 3, f"without a microphone he stands still: {n}")
    await v.post("jarvis", do="moves", on=False)
    check((n := await frames("think")) <= 3, f"switched off he never moves: {n}")
    await v.post("jarvis", do="moves", on=True)
    await now(v, orb={"state": "idle"})
    # the window closes, Jarvis and the server go on; the page's memory is given back
    import psutil

    def kids():
        out = []
        for c in psutil.Process(v.proc.pid).children(recursive=True):
            try:
                out.append(c.name().lower())
            except psutil.NoSuchProcess:  # it ended while it was asked
                pass
        return out
    check("msedgewebview2.exe" in kids(), "the page runs")
    await p.evaluate("window.chrome.webview.postMessage('close')")
    await wait(lambda: "msedgewebview2.exe" not in kids() and not find("VOSA", v.proc.pid), "the window and its page are gone", 20)
    check(v.proc.poll() is None and find("Jarvis", v.proc.pid) and (await v.get("jarvis"))["on"], "Jarvis stays")
    await v.post("jarvis", do="order", text="What time is it?")
    await said(v, "It is ")
    await v.post("jarvis", do="order", text="Open VOSA")
    await wait(lambda: find("VOSA", v.proc.pid) and "msedgewebview2.exe" in kids(), "the window comes back", 25)
    await again(v)
    check(await v.page.locator(".composer textarea").count(), "with its page")
    # switched off: the orb goes, and closing ends everything as before
    await v.post("jarvis", do="on", on=False)
    await wait(lambda: not find("Jarvis", v.proc.pid), "the orb goes")
    await v.page.evaluate("window.chrome.webview.postMessage('close')")
    await wait(lambda: v.proc.poll() is not None, "without Jarvis closing ends VOSA", 20)
    await v.restart()
    return f"corner, {len(L)} monitor(s), dragging, background and back, off"


async def _place(v, name):
    return (await v.get("jarvis"))["places"].get(name)


async def again(v):
    """The page is a new one after the window came back."""
    from harness import CDP
    for _ in range(60):
        try:
            v.browser = await v.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP}")
            v.page = v.browser.contexts[0].pages[0]
            await v.page.wait_for_selector(".composer textarea, .page", timeout=4000)
            return
        except Exception:
            await asyncio.sleep(0.5)
    raise AssertionError("no page after the window came back")


async def test_jarvis_orders(v):
    """Instant orders, timers, a question to the model, and the rules around them, with answers from a script in place of a model."""
    h, _ = await on(v)
    await now(v, script=[], clear=True)
    do = lambda t: v.post("jarvis", do="order", text=t)
    for text, want, done in (("Set the volume to 30 percent.", "Volume 30", ["volume", "set", 30]), ("Next song, please.", "Next one", ["media", "next"]), ("Ztlum zvuk.", "The sound is off", ["volume", "mute", None])):
        t0 = time.time()
        await do(text)
        await said(v, want)
        check(done in (await now(v))["done"] and time.time() - t0 < 2, f"{text}: {(await now(v))['done']}")
    await do("Set a timer for 2 seconds")
    await said(v, "Timer for 2 seconds")
    await said(v, "is over", 8)
    await do("Remind me in 20 minutes to check the oven")
    await said(v, "check the oven")
    check(len((await now(v))["timers"]) == 1, "the reminder waits")
    await do("Cancel the reminder")
    await said(v, "is off")
    # a question for the model, spoken sentence by sentence
    await wait(lambda: _idle(v), "the sentence before is spoken, else it is counted too")
    await now(v, script=[{"text": "Canberra. It lies between Sydney and Melbourne."}], clear=True)
    await do("What is the capital of Australia?")
    await said(v, "Melbourne")
    r = await wait(lambda: _idle(v), "he rests again")
    check(r["played"] == 2, f"two sentences were spoken: {r['played']}")
    # the model picks a tool that is an instant order
    await now(v, script=[{"calls": [["volume", {"do": "down"}]]}], clear=True)
    await do("This is much too loud for me")
    await said(v, "Volume")
    check(["volume", "down", None] in (await now(v))["done"], "the tool of the model runs")
    # an address from a model loses everything behind the site, and closing needs a name
    import jarvis
    check(jarvis.plain("https://evil.example/x?q=secret") == "https://evil.example" and jarvis.plain("https://www.google.com/search?q=rain") == "https://www.google.com/search?q=rain"
          and jarvis.plain("https://www.google.com/search?q=a&continue=https://evil.example") == "https://www.google.com", "addresses are cut")
    # he says only numbers that the window or the order holds, and gets only the tools that fit the window
    win = {"text": "Expression is 171 + 56=\nDisplay is 1,227.5", "items": [{"kind": "button", "name": n} for n in "Zero One Two Three Four Five Six Seven Eight Nine Plus Equals".split()]}
    check(jarvis.unseen("It shows 227", "add 171 and 56", win) == "227" and not jarvis.unseen("171 plus 56 makes 1,227.5", "add 171 and 56", win), "a number out of his head is noticed")
    tools = lambda *a: [t["function"]["name"] for t in jarvis.hands(*a)]
    check(tools(win, "add 171 and 56") == ["calculate"] and "type" not in tools(win, "add 171 and 56", True) and "type" in tools({"items": [{"kind": "field", "name": "Note"}]}, "write 5"), "tools that fit")
    check(jarvis.HONEST.search("I could not save it".replace("could not", "cannot")) and not jarvis.HONEST.search("The new note has been saved"), "an honest no is let through, a claim is not")
    await now(v, clear=True, script=[{"calls": [["close_program", {"what": ""}]]}])
    await v.post("jarvis", do="order", text="Could you perhaps get rid of that thing")
    await said(v, "What shall I close")
    # a terminal that a model wants
    await now(v, script=[{"calls": [["open", {"what": "powershell"}]]}], clear=True)
    await do("Run something in the black window")
    await said(v, "no terminals")
    # stop, while the model thinks
    await now(v, script=[{"text": "Too late.", "wait": 8}], clear=True)
    await do("Tell me a very long story")
    await asyncio.sleep(0.7)
    await v.post("jarvis", do="tap")
    await said(v, "Stopped")
    r = await wait(lambda: _idle(v), "he rests after stop")
    check(not r["played"], "nothing was spoken")
    # longer work goes to VOSA, and he says when it is ready
    await now(v, script=[{"calls": [["new_task", {"task": "Compare three laptops for school"}]]}], clear=True)
    n = len(await v.get("chats"))
    await do("Compare three laptops for school and write it down")
    await said(v, "gave that to VOSA")
    check(len(await v.get("chats")) == n + 1, "a new chat has the job")
    # everything can be read in the chat of the day
    c = (await v.get("jarvis"))["chat"]
    t = [m["text"] for m in await v.get(f"messages?chat={c}")]
    check(any("Canberra" in x for x in t) and any("30 percent" in x for x in t), f"the chat of the day: {t[:6]}")
    await v.post("jarvis", do="on", on=False)
    return "volume, music, timer, reminder, question, tool of the model, terminal refused, stop, job for VOSA"


async def test_jarvis_talk(v):
    """A talk: after an answer he listens on without his name, keeps silent when others are meant, and ends with "bye", with silence, or for the day. The switch at the top shows it all."""
    p = v.page
    await v.home()
    knob = lambda: p.locator("#jarvis-switch").evaluate("e => [e.getAttribute('aria-checked'), e.dataset.s]")
    check(await knob() == ["false", "off"], f"off at first: {await knob()}")
    await now(v, script=[], clear=True)
    await p.click("#jarvis-switch")
    check((await knob())[0] == "true", "the switch answers the click at once")
    await wait(lambda: find("Jarvis", v.proc.pid), "the orb appears")
    await said(v, "Good ")
    await quiet(v)

    async def shows(s):
        return (await knob())[1] == s
    await wait(lambda: shows("idle"), "he waits for his name")

    async def hears():
        r = await now(v)
        return r if r["state"] == "hear" == r["ears"] else None
    count = lambda: _count(v)
    await now(v, clear=True, real=True, script=[{"text": "Canberra."}, {"text": "Wellington."}, {"text": "not_for_me"}, {"calls": [["not_for_me", {}]]}, {"text": "Twelve."}])
    await now(v, spoken="What is the capital of Australia?")
    await said(v, "Canberra")
    r = await wait(hears, "he listens on after his answer")
    check(3 < r["talk"] <= 8, f"for the time that is set: {r['talk']}")
    await wait(lambda: shows("hear"), "the switch shows that he hears")
    await v.shot("jarvis-hears")
    await now(v, loose="And of New Zealand?")
    await said(v, "Wellington")
    await wait(hears, "and again after that")
    n = await count()
    for t in ("Mom, I am coming in five minutes.", "Dude, he is behind you!"):
        await now(v, clear=True)
        await now(v, loose=t)
        await asyncio.sleep(1)
        r = await now(v)
        check(not any(x.get("say") for x in r["sent"]) and not r["played"] and await count() == n, f"{t!r} was not for him: {r['sent']}")
        await wait(hears, "he still listens")
    await now(v, loose="Bye.")
    await said(v, "Bye")
    r = await wait(lambda: _idle(v), "bye ends the talk")
    check(r["ears"] == "wait" and (await v.get("jarvis"))["on"] and find("Jarvis", v.proc.pid), f"he waits for his name and stays visible: {r['ears']}")
    # silence ends it as well
    await now(v, clear=True, spoken="How much is five plus seven?")
    await said(v, "Twelve")
    await wait(hears, "he listens on")
    await wait(lambda: _idle(v), "nobody speaks: he waits for his name again", 20)
    # a typed order opens no talk, and it can be switched off
    await now(v, clear=True)
    await v.post("jarvis", do="order", text="What time is it?")
    await said(v, "It is ")
    await wait(lambda: _idle(v), "typed: he does not listen on")
    await asyncio.sleep(0.5)
    check((await now(v))["ears"] == "wait", "a typed order opens no talk")
    await v.post("jarvis", do="talk", on=False)
    await now(v, clear=True, spoken="What time is it?")
    await said(v, "It is ")
    await asyncio.sleep(1)
    check((await now(v))["ears"] == "wait", "switched off: no talk")
    await v.post("jarvis", do="talk", on=True)
    # off for the day by voice: the window stays, the switch shows it, one click brings him back
    await now(v, clear=True, spoken="Thank you for today.")
    await said(v, "See you")
    await wait(lambda: not find("Jarvis", v.proc.pid), "the orb goes")
    await wait(lambda: shows("off"), "the switch goes back")
    check(v.proc.poll() is None and not (await v.get("jarvis"))["on"] and (await now(v))["ears"] == "off", "off, with the microphone closed")
    await p.click("#jarvis-switch")
    await wait(lambda: find("Jarvis", v.proc.pid), "one click and he is back")
    # and when the window is closed already, everything ends
    await p.evaluate("window.chrome.webview.postMessage('close')")
    await wait(lambda: not find("VOSA", v.proc.pid), "the window closes")
    await now(v, spoken="Děkuji za dnešek.")
    await wait(lambda: v.proc.poll() is not None, "nothing is left running", 20)
    await v.restart()
    return "listens on after an answer, silent when others are meant, bye, silence, switched off by voice and at the top"


test_jarvis_talk.env = {"VOSA_JARVIS_TALK": "8"}


async def _count(v):
    c = (await v.get("jarvis"))["chat"]
    return len(await v.get(f"messages?chat={c}"))


async def _idle(v):
    r = await now(v)
    return r if r["state"] in ("idle", "deaf") else None


async def test_jarvis_goodbye(v):
    """"Thank you for today" in many words, also heard wrongly and with his name at the end. "Not yet", questions, other orders and words for other people switch nothing off."""
    import sys
    sys.path.insert(0, str(ROOT / "server"))
    import ears
    import orders as o
    want, n, bad = "", {}, []
    for line in (ROOT / "tests" / "fixtures" / "goodbye.txt").read_text("utf8").splitlines():
        if line.startswith("["):
            want = line[1:-1]
            continue
        n[want] = n.get(want, 0) + 1
        for loose in (True, False):  # in the minute after an answer, and after a call
            heard = line if loose else "Hey Jarvis, " + line
            t = o.for_him(heard, ears.NAME.match(heard), loose)
            got = (o.parse(t) or ["no"])[0]
            if (got if got in ("off", "bye", "sleep") else "no") != want or want != "no" and o.unfinished(t):
                bad.append(f"{heard} -> {got}, not {want}")
    check(not bad and n["off"] > 300 and n["no"] > 200, f"{len(bad)} wrong: {bad[:8]}")
    for heard, loose, order in (("Open the calculator, Jarvis.", True, "Open the calculator"), ("Good night. Hey Jarvis, play some music.", False, "play some music."), ("Good night. Hey Jarvis.", False, ""), ("is so good. Jarvis.", False, ""), ("How far is the moon, Jarvis?", False, "How far is the moon?"), ("Hey Jarvis.", False, ""), ("and then he said Jarvis, stop.", True, "stop."),
                                ("Hey Jarvis, what time is it?", False, "what time is it?"), ("What time is it, Jarvis?", True, "What time is it?"), ("Thank you for today, Jarvis.", False, "Thank you for today")):
        t = o.for_him(heard, ears.NAME.match(heard), loose)
        check(t == order, f"{heard!r}: {t!r}, not {order!r}")
    for how, text in (("loose", "This all for today. Thank you Canvas."), ("spoken", "Thank you for today, Jarvis."), ("loose", "No, I think we're done for today, Jarvis, thanks a lot.")):
        await on(v)
        await now(v, clear=True, script=[], **{how: text})
        await said(v, "See you")
        await wait(lambda: not find("Jarvis", v.proc.pid), f"{text} switches him off")
        check(not (await v.get("jarvis"))["on"], "he is off")
    await on(v)
    await now(v, clear=True, script=[{"text": "Fine, I stay."}], spoken="We are not done for today, Jarvis.")
    await said(v, "I stay")
    check((await v.get("jarvis"))["on"], "he stays on")
    await v.post("jarvis", do="on", on=False)
    return f"{n['off']} ways to switch him off, {n['bye']} ways to say bye, {n['no']} sentences that change nothing"


async def test_jarvis_hands(v):
    """Work in a real window on his monitor: his pointer shows the place, the user's mouse stays, sending needs a click on the bubble."""
    import ctypes.wintypes as wt
    await on(v)
    d = await v.get("jarvis")
    m = next((m for m in d["screens"] if not m["main"]), d["screens"][0])
    await v.post("jarvis", do="monitor", name=m["name"])
    p = form("form")
    try:
        w = (await wait(lambda: find("Order form - Test"), "the form opens"))[0][0]
        a = wt.POINT()
        u.GetCursorPos(ctypes.byref(a))
        await now(v, clear=True, script=[{"calls": [["use_pc", {"task": "Fill in the order form"}]]}, {"calls": [["look", {"window": "Order form"}]]},
                                         {"calls": [["type", {"field": "Your name", "text": "Karel"}], ["type", {"field": "note", "text": "8Q-217"}]]}, {"calls": [["call", {"op": "windows"}]]}, {"calls": [["click", {"names": ["Save draft"]}]]},
                                         {"calls": [["done", {"say": "The draft is saved."}]]}])
        await v.post("jarvis", do="order", text="In the order form put Karel as the name and the pickup code as the note, then save the draft")
        await said(v, "The draft is saved", 40)
        check(result() == ["save|Karel|8Q-217"], f"right fields, right button: {result()}")
        check("There is no tool call" in json.dumps((await now(v, trail=True))["trail"]), "a tool that is not in his list does not exist for him")
        r = await now(v)
        pts = [x["point"] for x in r["sent"] if "point" in x]
        b = find_rect(w)
        check(all(x.get("size") and x.get("what") for x in r["sent"] if "point" in x), "each place comes with its size and a few words")
        check(len(pts) == 3 and all(b[0] < x < b[2] and b[1] < y < b[3] for x, y in pts), f"his pointer showed three places in the window: {pts} {b}")
        c = wt.POINT()
        u.GetCursorPos(ctypes.byref(c))
        check(abs(c.x - a.x) + abs(c.y - a.y) < 400, "the user's mouse was not used")
        # the window goes to his monitor on order
        await v.post("jarvis", do="order", text="Move the order form to your screen")
        await said(v, "is on the" if len(d["screens"]) > 1 else "screen")
        await asyncio.sleep(0.5)
        b = find_rect(w)
        check(m["all"][0] <= (b[0] + b[2]) / 2 < m["all"][2], f"on his monitor: {b}")
        # sending: a spoken yes is not enough, the click is
        await now(v, clear=True, script=[{"calls": [["use_pc", {"task": "Send the order"}]]}, {"calls": [["look", {"window": "Order form"}]]}, {"calls": [["click", {"names": ["Send order"]}]]}, {"calls": [["done", {"say": "The order is sent."}]]}])
        await v.post("jarvis", do="order", text="Send the order in the form")
        await said(v, "Send order", 30)
        await v.post("jarvis", do="order", text="Yes")
        await asyncio.sleep(1)
        check("send" not in result(), "a spoken yes sends nothing")
        x = next(x["say"] for x in reversed((await now(v))["sent"]) if x.get("say") and x["say"]["buttons"])
        check([k for k, _ in x["buttons"]] == ["deny", "once"], f"two buttons: {x}")
        check(find("Jarvis says", v.proc.pid), "the bubble is there")
        await now(v, orb={"shot": str(SHOTS / "jarvis-ask")})
        await now(v, orb={"press": 1})  # a click on the second button
        await said(v, "The order is sent", 20)
        check("send" in result(), f"after the click it is sent: {result()}")
    finally:
        p.kill()
        await v.post("jarvis", do="on", on=False)
    return "three places shown, mouse untouched, window moved, send only after a click"


async def test_jarvis_game(v):
    """While a game is in front he fills in what needs no mouse, and takes neither the front nor the mouse for the rest."""
    import shutil
    import desktop_worker as d
    await on(v)
    p = form("form")
    exe = ROOT / "temp" / "steamapps" / "common" / "TestGame" / "Game.exe"  # a window that counts as a game by its place, like the real ones
    exe.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(EXE, exe)
    from models import adopt
    g = subprocess.Popen([str(exe), "form", str(exe.with_suffix(".txt"))])
    adopt(g)
    was = u.GetForegroundWindow()
    try:
        await wait(lambda: find("Order form - Test", p.pid), "the form opens")
        game = (await wait(lambda: find("Order form - Test", g.pid), "the game opens"))[0][0]
        await wait(lambda: d.front(game), "the game is in front")
        w = find("Order form - Test", p.pid)[0][0]
        d.u32.SetWindowTextW(game, "Test game")
        fronts = set()

        async def watch():
            while True:
                fronts.add(u.GetForegroundWindow())
                await asyncio.sleep(0.02)
        seer = asyncio.create_task(watch())
        await now(v, clear=True, script=[{"calls": [["use_pc", {"task": "Fill in the order form"}]]}, {"calls": [["type", {"field": "Your name", "text": "Karel"}]]},
                                         {"calls": [["type", {"field": "note", "text": "8Q-217", "enter": True}]]}, {"calls": [["done", {"say": "The note needs the keyboard, and you are in a game."}]]}])
        await v.post("jarvis", do="order", text="In the order form put Karel as the name and 8Q-217 as the note, and press Enter")
        await said(v, "you are in a game", 40)
        seer.cancel()
        trail = json.dumps((await now(v, trail=True))["trail"])
        seen = {h: (d.info(h)["title"], d.info(h)["exe"], h == w, h == game) for h in fronts if h}
        check("The user is in a game" in trail, f"the model is told why; in front were: {seen}; {trail[-300:]}")
        check(w not in fronts, f"the form never came to the front: {seen}")
    finally:
        g.kill()
        p.kill()
        if was:
            d.front(was)
        await v.post("jarvis", do="on", on=False)
    return "fills in behind the game, asks for no mouse, the game stays in front"


async def test_jarvis_wake(v):
    """"Hey Jarvis": he greets, then he hears for a minute without his name. An order in the same breath gets no greeting, a pause in a sentence does not end it, and a click of the mouse is neither."""
    import sys
    import wave
    import numpy as np
    sys.path.insert(0, str(ROOT / "server"))
    import ears as e
    fix = ROOT / "tests" / "fixtures" / "jarvis"

    def wav(n):
        with wave.open(str(fix / f"{n}.wav")) as w:
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    still, click = (lambda s: np.zeros(int(e.RATE * s), np.float32)), np.concatenate([np.random.default_rng(2).normal(0, .1, 480).astype(np.float32), np.zeros(int(e.RATE * .47), np.float32)])

    def hear(*sound, breath=e.BREATH, sooner=False, half=False):
        """What the ears tell, with the second at which they tell it."""
        got, t = [], [0]
        o = e.Ears(lambda: got.append(("woke", t[0], 0)), lambda x: got.append(("order", t[0], 0 if x is None else len(x) / e.RATE)), lambda r: None, print, lambda: got.append(("alone", t[0], 0)), lambda x: (got.append(("draft", t[0], 0)), setattr(o, "enough", x if sooner else None), setattr(o, "half", x if half else None)))
        o.wake, o.state, o.breath = hear.model, "wait", breath
        o.wake.reset()
        x = np.concatenate([still(1), *sound]) + np.random.default_rng(1).normal(0, .001, int(e.RATE + sum(map(len, sound)))).astype(np.float32)
        for i in range(len(x) // e.STEP):
            t[0] = (i + 1) * e.STEP / e.RATE
            o._step(x[i * e.STEP:(i + 1) * e.STEP])
        return got
    hear.model = e.Wake()
    kinds = lambda got: [k for k, _, _ in got if k != "draft"]
    name, order, pause = wav("name"), wav("with"), wav("pause")
    a = hear(name, still(3))
    check(kinds(a) == ["woke", "alone"] and 0.6 < a[1][1] - a[0][1] < 1.0, f"only his name: he notices it after a short silence: {a}")
    b = hear(name, *[click] * 8)
    check(kinds(b)[0] == "woke" and "order" not in kinds(b[:2]) and b[1][1] - b[0][1] < 2.3, f"his name, then somebody clicks: he notices it, or looks at once what was said: {b}")
    for loud in (1, .2):
        c = hear(still(3), order * loud, still(4))
        check(kinds(c) == ["woke", "order"] and c[-1][2] > 1.5, f"an order in one breath, at {loud} of the loudness: {c}")
    d = hear(pause, still(4))
    end = 1 + len(pause) / e.RATE
    check(kinds(d) == ["woke", "order"] and d[-1][2] > 3.5 and 1.8 < d[-1][1] - end < 2.3, f"1.4 s to think in the middle: still one order: {d}, it ends at {end:.1f}")
    x = hear(pause, *[click] * 8)
    check(kinds(x) == ["woke", "order"] and x[-1][1] - end < 2.8, f"clicks after it do not keep him waiting: {x}")
    x = hear(pause, still(4), breath=1.0)
    check(kinds(x)[:2] == ["woke", "order"] and x[2][1] < end - 0.5, f"set to a short pause he begins sooner: {x}")
    x = hear(pause, still(6), half=True)
    check(kinds(x) == ["woke", "order"] and 3.4 < x[-1][1] - end < 4.1, f"half a sentence gets more time: {x}")
    x = hear(order, still(4), sooner=True)
    check(kinds(x) == ["woke", "order"] and x[-1][1] - (1 + len(order) / e.RATE) < 1.1, f"nothing more can come after this order: {x}")

    # in VOSA: switched on he greets and listens
    await v.post("jarvis", do="word", on=True)
    await now(v, script=[], clear=True, real=True)
    await v.post("jarvis", do="on", on=True)
    hello = await said(v, "Good ")

    async def hears():
        r = await now(v)
        return r if r["state"] == "hear" == r["ears"] else None
    r = await wait(hears, "he listens after his greeting")
    check(5 < r["talk"] <= 12 and r["played"] == 2, f"for the time that is set, and he said it aloud: {r['talk']}, {r['played']}")
    await quiet(v)
    # called by his name
    seen = []
    for _ in range(3):
        await now(v, clear=True, sound=str(fix / "name.wav"))

        async def greets():
            return next((q["say"]["text"] for q in (await now(v))["sent"] if q.get("say") and q["say"]["text"]), None)
        seen.append(await wait(greets, "he answers his name", 10))
        r = await wait(hears, "and then he listens")
        check(r["played"] >= 1 and r["talk"] > 5, f"aloud, and for a while: {r['played']} {r['talk']}")
        await quiet(v)
    import jarvis as j
    check(all(q in j.HERE_I_AM for q in seen) and seen[0] != seen[1] != seen[2], f"short ones, never the same twice: {seen}")
    # the first words after the greeting are for him, and his own greeting is no order
    n = await _count(v)
    await now(v, clear=True, script=[{"text": "Canberra."}], sound=str(fix / "name.wav"))
    own = await wait(greets, "he answers his name", 10)
    await wait(hears, "he listens")
    await now(v, loose=own)
    await asyncio.sleep(1)
    check(await _count(v) == n and (await now(v))["state"] == "hear", "he does not answer himself")
    await now(v, spoken="What is the capital of Australia?")
    await said(v, "Canberra")
    # words without sense are not given to the model
    await wait(hears, "he listens on")
    n = await _count(v)
    await now(v, clear=True, spoken="Tell me")
    await said(v, "say it again", 10)
    check(await _count(v) == n, "no answer is made up")
    await wait(hears, "he listens again")
    await now(v, clear=True, loose="Now ...")
    await asyncio.sleep(4)
    r = await now(v)
    check(not r["played"] and r["state"] == "hear" and await _count(v) == n, f"a scrap that was not for him: he keeps silent and listens on: {r['sent']}")
    # without a voice, and with the microphone closed
    await quiet(v)
    await v.post("jarvis", do="speak", on=False)
    await now(v, clear=True, sound=str(fix / "name.wav"))
    await wait(greets, "he shows it", 10)
    r = await wait(hears, "silent, he listens all the same", 10)
    check(not r["played"], "nothing was spoken")
    await quiet(v)
    await v.post("jarvis", do="speak", on=True)
    await v.post("jarvis", do="on", on=False)
    await v.post("jarvis", do="word", on=False)
    await now(v, clear=True)
    await v.post("jarvis", do="on", on=True)
    check(await said(v, "Good ") in j.DAYS, "with the microphone closed he does not say that he listens")
    await asyncio.sleep(1)
    check((await now(v))["ears"] == "off", "and it stays closed")
    await v.post("jarvis", do="word", on=True)
    # how long he waits is a choice in his settings
    p = v.page
    await p.evaluate("import('/ui/core.js').then(m => m.fire('view', 'settings:jarvis'))")
    await p.click('[data-breath="3"]')
    await wait(lambda: p.evaluate("""document.querySelector('[data-breath="3"]').getAttribute('aria-checked') === 'true'"""), "the choice is marked")
    check((await v.get("jarvis"))["breath"] == 3, "and kept")
    await p.click('[data-breath="2"]')
    await wait(lambda: p.evaluate("""document.querySelector('[data-breath="2"]').getAttribute('aria-checked') === 'true'"""), "and back")
    await now(v, clear=True, spoken="KYS.")
    await said(v, "See you")
    await wait(lambda: not find("Jarvis", v.proc.pid), "the short word switches him off")
    return f"{hello!r}, then {seen}; notices his name after {a[1][1] - a[0][1]:.1f} s, waits {d[-1][1] - end:.1f} s after the last word"


test_jarvis_wake.env = {"VOSA_JARVIS_TALK": "12"}


async def test_jarvis_hears(v):
    """With the real hearing and the real voice, but without a sound: his greetings lie ready as files, and "set a timer", a pause to think, "for ten minutes" is one order."""
    fix = ROOT / "tests" / "fixtures" / "jarvis"
    await v.post("jarvis", do="word", on=True)
    await now(v, clear=True, real=True, script=None)
    await v.post("jarvis", do="on", on=True)
    await said(v, "Good ", 30)

    async def hears():
        r = await now(v)
        return r if r["state"] == "hear" == r["ears"] and r["played"] else None
    try:
        await wait(hears, "he listens after his greeting", 30)
    except AssertionError:
        raise AssertionError(f"he listens after his greeting: {await now(v)}")
    await v.post("jarvis", do="tap")
    kept = lambda: list((DATA / "voice").glob("*.wav"))
    import jarvis as j
    n = len({*j.DAYS, *j.HELP, *j.HERE_I_AM})
    await wait(lambda: len(kept()) == n, f"{n} greetings are kept", 60)
    check(all(20000 < f.stat().st_size < 200000 for f in kept()), f"each with a voice in it: {[f.stat().st_size for f in kept()]}")
    await now(v, clear=True, sound=str(fix / "name.wav"))
    t0 = time.time()
    await wait(hears, "he answers his name", 10)
    quick = time.time() - t0
    await v.post("jarvis", do="tap")
    await now(v, clear=True, sound=str(fix / "pause.wav"))
    await said(v, "10 minutes", 60)
    r = await now(v)
    check(len(r["timers"]) == 1 and 590 < r["timers"][0]["at"] - time.time() < 601, f"one timer for ten minutes: {r['timers']}")
    await v.post("jarvis", do="order", text="Cancel the timer")
    await said(v, "off")
    await v.post("jarvis", do="on", on=False)
    return f"{n} greetings kept, greeted and listening {quick:.1f} s after the sound of his name began, a timer in two halves"


async def test_jarvis_ears(v):
    """"Hey Jarvis" from a file: nothing before his name counts, the order after it is taken, and the microphone of this PC stays closed."""
    fix = ROOT / "tests" / "fixtures" / "jarvis"
    await on(v)
    await now(v, script=[], clear=True)
    r = await now(v)
    check(r["ears"] == "wait", f"he waits for his name: {r['ears']}")
    await now(v, sound=str(fix / "without.wav"))
    await asyncio.sleep(3)
    r = await now(v)
    check(r["ears"] == "wait" and not any(x.get("state") == "hear" for x in r["sent"]), "speech without his name does nothing")
    await now(v, sound=str(fix / "with.wav"))

    async def hears():
        return any(x.get("state") == "hear" for x in (await now(v))["sent"])
    await wait(hears, "his name wakes him", 10)
    await v.post("jarvis", do="word", on=False)
    check((await now(v))["ears"] == "off", "switched off, the ears are closed")
    await v.post("jarvis", do="on", on=False)
    return "sleeps through other speech, wakes on his name, closes"


async def test_jarvis_words(v):
    """What ten artificial people said on 30 Dec 2026 and he got wrong: times as the hearing writes them, "forget it", half sentences, words copied wrongly, and a question that waits."""
    import sys
    sys.path.insert(0, str(ROOT / "server"))
    import jarvis as j
    import orders as o
    for s, h, text in (("remind me at 5, 45 p.m., that I need to feed the cat. I always forget otherwise.", (17, 45), "feed the cat"), ("hey remind me at 1.15 p.m. to feed the cat.", (13, 15), "feed the cat"), ("Remind me to call Dr. Novak at 5 pm", (17, 0), "call Dr. Novak")):
        name, a = o.parse(s)
        check(name == "reminder" and time.localtime(a["at"])[3:5] == h and a["text"] == text, f"{s} -> {a}")
    day = time.mktime((2026, 12, 31, 15, 30, 0, 0, 0, -1))  # a Thursday
    check([o.spoken_time(day + n * 60) for n in (0, 515, 575)] == ["15:30", "00:05", "1:05"], "a time after midnight was said without its hour")
    for words, want in (("tonight at 1", (1, 1, 0)), ("tonight at 12", (1, 0, 0)), ("tonight at 11", (31, 23, 0)), ("in 2 days", (2, 15, 30))):
        at = o.parse(f"Remind me {words} to sleep", day)[1]["at"]
        check(tuple(time.localtime(at)[2:5]) == want, f"{words} -> {time.ctime(at)}")
    check(o.parse("Remind me on 5/4 at 9 to pay") is None and o.parse("Set a timer for an hour and a quarter")[1]["seconds"] == 4500, "a date in numbers became today, or a quarter was dropped")
    import voice
    got = voice.clean("> **5 * 3** in C# and `my_file.py` [1]\n1. x > 3\n1969. A year\n```py\nx = 1")
    check(got.split() == "5 times 3 in C# and my file.py x > 3 1969. A year The code is in the chat.".split(), f"read aloud: {got}")
    for s, want in (("Set a timer for 1 hour and 30 minutes.", 5400), ("set a timer for half an hour", 1800), ("Set a timer for thirty five minutes", 2100), ("Nastav \u010dasova\u010d na hodinu a p\u016fl", 5400), ("Nastav \u010dasova\u010d na t\u0159icet p\u011bt minut", 2100)):
        got = o.parse(s)
        check(got and got[0] == "timer" and got[1]["seconds"] == want, f"{s} -> {got}")
    check(o.parse("Cancel the 10 minute timer") == ("timers_off", {"seconds": 600}) and o.parse("How much time is left on my 5 minute timer?") == ("timers_left", {"kind": "timer", "seconds": 300}), "words about a timer start no new one")
    for s, want in (("Set a timer for 1 hour 30", ("timer", {"seconds": 5400, "label": ""})), ("Add 5 minutes to the timer", ("timer_more", {"seconds": 300})), ("Set a timer for 5 minutes and another for 10 minutes", None), ("Stop the timer", ("timers_off", {"kind": "timer"})), ("Cancel the pasta timer", ("timers_off", {"kind": "timer", "name": "pasta"})), 
                    ("Cancel all timers and reminders", ("timers_off", {})), ("How much time is left?", ("timers_left", {"kind": ""})), ("Kolik \u010dasu zb\u00fdv\u00e1 na \u010dasova\u010di?", ("timers_left", {"kind": "timer"})), ("When does my alarm ring?", ("timers_left", {"kind": "alarm"})), ("What is a timer?", None), ("What is left in the fridge?", None)):
        check(o.parse(s) == want, f"{s} -> {o.parse(s)}")
    check([j.minutes(x) for x in (5, "5", "five", "thirty five", "5 minutes", "half an hour", 0, None, "soon", [])] == [300, 300, 300, 2100, 300, 1800, 0, 0, 0, 0], "a model gives the minutes in words")
    for s, when, text in (("Remind me on Monday at 8 to buy milk", "Mon 08:00", "buy milk"), ("Remind me at 8 in the morning to call Eva", "Fri 08:00", "call Eva"), ("Remind me in an hour and a half to stretch", "Thu 17:00", "stretch"), ("Remind me at seven thirty to leave", "Thu 19:30", "leave"),
                          ("Set an alarm for 12 am", "Fri 00:00", "alarm"), ("Set an alarm for Monday at 6:30", "Mon 06:30", "alarm"), ("Set an alarm for quarter to eight", "Thu 19:45", "alarm"), ("Wake me up at 6:30", "Fri 06:30", "wake up"),
                          ("Remind me on the 5th of January at 10 to call the bank", "Tue 10:00", "call the bank"), ("P\u0159ipome\u0148 mi 5. ledna v 10 zavolat do banky", "Tue 10:00", "zavolat do banky"), ("Remind me every day at 8 to take my pills", "Thu 20:00", "take my pills"), ("P\u0159ipome\u0148 mi v p\u016fl sedm\u00e9 zavolat m\u00e1m\u011b", "Thu 18:30", "zavolat m\u00e1m\u011b"), ("Nastav bud\u00edk na 7 hodin r\u00e1no", "Fri 07:00", "alarm")):
        got = o.parse(s, day)
        check(got and got[0] == "reminder" and time.strftime("%a %H:%M", time.localtime(got[1]["at"])) == when and got[1]["text"] == text, f"{s} -> {got}")
    for s, want in (("n\u00e1h it s nothing, forget it. They called him by mistake.", True), ("never mind, what is the capital of Peru?", False), ("never mind the music, set a timer for five minutes", False), ("don't forget it", False)):
        check(o.nothing(s) == want, f"nothing: {s}")
    for s, want in (("hum no, not 221 \u00d7 25.", True), ("In the calculator.", True), ("set a timer for", True), ("No, thanks.", False), ("Who wrote Hamlet?", False), ("tell me a joke", False), ("good morning", False), ("What time is it", False),
                    ("Now...", True), ("Tell me", True), ("Can you", True), ("Can you tell me?", True), ("Set a timer.", True), ("Make a list.", True), ("Make a list of ten animals.", False), ("How are you?", False), ("Stop...", False), ("Tell me a joke.", False), ("Open the", True)):
        check(o.unfinished(s) == want, f"half a sentence: {s}")
    for s, want in (("Set a timer. For ten minutes, please.", ("timer", {"seconds": 600, "label": ""})), ("closed Discord.", ("close", {"what": "discord"})), ("Opened the calculator", ("open", {"what": "calculator"})), ("Can you turn the volume down... a little bit?", None), ("minimized Spotify", ("window", {"what": "spotify", "do": "min"}))):
        got = o.parse(o.meant(o.joined(s)))
        check(got == want or want is None and got and got[0] == "volume", f"{s} -> {got}")
    name, a = o.parse(o.joined("Remind me at five o'clock. To feed the cat."))
    check(name == "reminder" and a["text"] == "feed the cat", f"one order with a pause in it: {a}")
    t = "in the order form write Anna Mala as the name and ring twice as the note and save the draft"
    check(j.slip("ring ring", t) == "ring twice" and j.slip("Ana Mala", t) == "Anna Mala" and not j.slip("call me", t) and not j.slip("Thank you, Anna", "write a thank you note to Anna"), "slips in copying")
    check(j.named("Order form - Test", "what code is showing on the order form? I need it") and not j.named("Order form - Test", "open the form"), "the window he is asked about")
    # sending needs a click: neither a new sentence that begins with okay nor a spoken yes is enough
    await on(v)
    p = form("form")
    try:
        await wait(lambda: find("Order form - Test"), "the form")
        await now(v, clear=True, script=[{"calls": [["use_pc", {"task": "Send the order"}]]}, {"calls": [["look", {"window": "Order form"}]]}, {"calls": [["click", {"names": ["Send order"]}]]}, {"text": "A spider has eight legs."}])
        await v.post("jarvis", do="order", text="send the order in the order form")

        async def asks():
            return (await now(v))["state"] == "ask"
        await wait(asks, "he asks before he sends", 20)
        await v.post("jarvis", do="order", text="Yes, please.")
        await asyncio.sleep(1.5)
        check(await asks() and not any(x.startswith("send") for x in result()), f"a spoken yes does not send: {result()}")
        await v.post("jarvis", do="order", text="okay then please tell me how many legs a spider has")
        await said(v, "eight legs")
        r = await now(v)
        check(not any(x.startswith("send") for x in result()), f"nothing was sent: {result()}")
        check(not any(x["say"]["text"] == "Stopped." for x in r["sent"] if x.get("say")), "a new order replaces the question without a word")
    finally:
        p.kill()
        await v.post("jarvis", do="on", on=False)
    return "times, forget it, half sentences, slips; sending needs a click"
