"""Stage 1, the rest: hardware builds, model manager, a real file task, the 3 question colours."""
import asyncio
import ctypes
import os
import re
import time
from collections import Counter
from ctypes import wintypes

from harness import AI, OUT, ROOT, check
from t_4_chat import EVERYDAY, FAST, MAIN


class Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("pad", wintypes.DWORD), ("large", ctypes.c_longlong)]


class Item(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("value", Value)]


def shares():
    """{process: MB of graphics memory} from the counters of Windows, the ones that the Task Manager shows."""
    pdh, q, c, size, n = ctypes.WinDLL("pdh"), ctypes.c_void_p(), ctypes.c_void_p(), wintypes.DWORD(0), wintypes.DWORD(0)
    check(not pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)), "the counters of Windows cannot be read")
    try:
        check(not pdh.PdhAddEnglishCounterW(q, r"\GPU Process Memory(*)\Dedicated Usage", 0, ctypes.byref(c)), "no counter for graphics memory")
        pdh.PdhCollectQueryData(q)
        out, r = Counter(), 0x800007D2
        while r == 0x800007D2:  # more data: programs come and go between the two calls
            buf = ctypes.create_string_buffer(size.value) if size.value else None
            r = pdh.PdhGetFormattedCounterArrayW(c, 0x400, ctypes.byref(size), ctypes.byref(n), buf) & 0xFFFFFFFF
        if r == 0 and buf:
            for x in ctypes.cast(buf, ctypes.POINTER(Item))[:n.value]:
                if m := re.match(r"pid_(\d+)_", x.name):
                    out[int(m[1])] += x.value.large / 2**20
        return out
    finally:
        pdh.PdhCloseQuery(q)


def split():
    """(MB of VOSA's own programs, MB of games and other big programs that run on this PC meanwhile). The desktop of Windows and small programs are in neither: every PC has them."""
    import psutil
    own = big = 0
    for pid, mb in shares().items():
        try:
            p = psutil.Process(pid)
            name = p.name().lower()
            path = p.exe().lower()
        except psutil.Error:
            continue  # programs of Windows itself
        if path.startswith(str(AI).lower() + "\\"):
            own += mb
        elif mb > 300 and name != "dwm.exe":
            big += mb
    return round(own), round(big)


async def gpu():
    """Used graphics memory of the card in MB, without games and other big programs of the PC: they may come and go during a test."""
    import hw

    def look():
        a = split()[1]
        used = hw.gpu_memory()[0]
        return used - min(a, split()[1])  # the smaller of two looks: rather too much than too little
    return await asyncio.to_thread(look)


async def settled(limit, timeout=40):
    """GPU memory in MB once it is at or under the limit, or after the timeout."""
    t0 = time.time()
    while (now := await gpu()) > limit and time.time() - t0 < timeout:
        await asyncio.sleep(1)
    return now


def servers():
    """llama-server processes that run from VOSA's own folder."""
    import psutil
    out = []
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() == "llama-server.exe":
            try:
                if p.exe().lower().startswith((str(ROOT).lower(), str((ROOT / "bin").resolve()).lower())):  # bin is a link in a test copy
                    out.append(p)
            except psutil.Error:
                pass
    return out


async def test_hw(v):
    import hw
    import models
    await v.post("unload")
    real = await asyncio.to_thread(hw.detect)
    check(real["build"] == "cuda13", f"this PC should use CUDA 13, picked {real['build']}")
    before, seen = await settled(3000), []
    ports = dict(models.PORTS)
    models.PORTS["main"] = 11730  # beside the running app, not in its way
    try:
        for b in hw.BUILDS:
            m = models.Manager({**real, "build": b, "vram_mb": 0 if b == "cpu" else real["vram_mb"]})
            t0 = time.time()
            await m.ensure(FAST, 4096)
            up = await gpu() - before
            r = await m.chat("main", [{"role": "user", "content": "What is 7 times 8? Only the number."}], temperature=0, max_tokens=20,
                             chat_template_kwargs={"enable_thinking": False})
            await m.close()
            check("56" in r["text"], f"{b} answered {r['text'][:80]!r}")
            check(up < 500 if b == "cpu" else up > 3000, f"{b} uses {up} MB of graphics memory")
            seen.append(f"{b} {r['timings'].get('predicted_per_second', 0):.0f} tok/s ({time.time() - t0:.0f} s)")
            await settled(before + 300)
        for limit in (4096, 8192):
            os.environ["VOSA_VRAM_LIMIT_MB"] = str(limit)
            d = await asyncio.to_thread(hw.detect)
            check(d["vram_mb"] == limit and d["limited"] and d["build"] == "cuda13", f"{limit} MB profile: {d}")
            m = models.Manager(d)
            base = await gpu()
            await m.ensure(FAST, 8192)
            total = await gpu()
            r = await m.chat("main", [{"role": "user", "content": "What is 7 times 8? Only the number."}], temperature=0, max_tokens=20,
                             chat_template_kwargs={"enable_thinking": False})
            total = max(total, await gpu())
            await m.close()
            check("56" in r["text"], f"{limit} MB: {r['text'][:80]!r}")
            check(total <= limit, f"{limit} MB profile: the card holds {total} MB (it was {base} before)")
            seen.append(f"{limit // 1024} GB profile peaks at {total} MB, {r['timings'].get('predicted_per_second', 0):.0f} tok/s")
            await settled(base + 300)
    finally:
        os.environ.pop("VOSA_VRAM_LIMIT_MB", None)
        models.PORTS.update(ports)
    return "; ".join(seen)


async def test_models(v):
    """Load, answer, swap, unload. Never 2 big models at once, and the memory comes back."""
    await v.post("unload")
    start = await settled(3000)
    seen = []
    for mid in (FAST, MAIN):
        t0 = time.time()
        r = await v.post("load", model=mid, ctx=8192)
        check("error" not in r and r["main"]["state"] == "ready" and r["main"]["model"] == mid, f"load {mid}: {r}")
        check(len(servers()) == 1, f"{len(servers())} model servers run")
        up = await gpu() - start
        check(up > 3000, f"{mid} uses only {up} MB of graphics memory")
        seen.append(f"{mid} loads in {time.time() - t0:.0f} s and takes {up} MB")
    h = [(x["event"], x["model"]) for x in await v.get("test_history")]
    i = len(h) - 1 - h[::-1].index(("loading", MAIN))
    check(("unloaded", FAST) in h[:i], f"the first model is unloaded before the second loads: {h}")
    await v.home()
    await v.pick(model=EVERYDAY)
    await v.say("What is 12 times 12? Only the number.")
    m = await v.done()
    check("144" in m["text"], m["text"][:100])
    await v.post("unload")
    end = await settled(start + 300)
    check(end <= start + 300 and not servers(), f"graphics memory {start} MB before, {end} MB after")
    return "; ".join(seen) + f"; memory {start} MB before, {end} MB after"


async def test_agent(v):
    d = OUT / "agent"
    d.mkdir(parents=True, exist_ok=True)
    (d / "colours.txt").write_text("sky: blue\ngrass: green\nsun: yellow\n", "utf8")
    (d / "old.log").write_text("x")
    c = (await v.post("chat", mode="chat", perm="auto", folder=str(d), title="agent", model=MAIN))["id"]
    await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
    await v.say("Do 3 things in the working folder: in colours.txt change the sky from blue to grey and leave the rest as it is; "
                "create total.txt that contains only the number of lines in colours.txt; delete old.log.")
    m = await v.done(600)
    now = (d / "colours.txt").read_text("utf8").replace("\r\n", "\n")
    check(now.rstrip("\n") == "sky: grey\ngrass: green\nsun: yellow", f"colours.txt is now {now!r}")
    check((d / "total.txt").exists() and (d / "total.txt").read_text("utf8").strip() == "3", "total.txt should say 3")
    check(not (d / "old.log").exists(), "old.log should be gone")
    check(await v.page.locator(".turn .step").count() >= 3, "the steps are visible in the window")
    await v.shot("agent")
    return f"{len([b for b in m['blocks'] if b['type'] == 'step'])} steps, bytes on disk are right"


async def test_questions(v):
    """Red, yellow and grey cards: the right colour, and only red and yellow hold the work."""
    from t_2_permissions import act
    look = "id => { const e = document.querySelector(`[data-q='${id}']`), s = getComputedStyle(e); return [e.dataset.color, s.backgroundColor, s.borderColor]; }"
    d, c, q = await act(v, 980, "manual", "write_file", {"path": "new.txt", "content": "new"})
    check(q, "a risky action shows a red question")
    red = await v.page.evaluate(look, q)
    await asyncio.sleep(1.5)
    check(await v.page.locator(".turn[data-live]").count() == 1 and not (d / "new.txt").exists(), "red holds the work")
    main = await v.page.locator(f'[data-q="{q}"] [data-answer="session"]').evaluate("e => getComputedStyle(e).backgroundColor")
    check(main == "rgb(255, 107, 97)", f"the allow button is the filled red one, got {main}")
    await v.shot("question-red")
    await v.answer(q, "once")
    await v.done(60)
    check((d / "new.txt").exists(), "work goes on after the answer")

    async def ask(n, kind):
        d, c, _ = await act(v, n, "auto", "ask_user", {"kind": kind, "title": "Which one?", "body": "Pick one.", "options": ["First", "Second"]})
        e = v.page.locator(f'[data-q][data-color="{"yellow" if kind == "decision" else "grey"}"]').last
        await e.wait_for(timeout=20000)
        return c, await e.get_attribute("data-q")
    c, q = await ask(981, "decision")
    yellow = await v.page.evaluate(look, q)
    await asyncio.sleep(1.5)
    check(await v.page.locator(".turn[data-live]").count() == 1, "yellow holds the work")
    main = await v.page.locator(f'[data-q="{q}"] [data-answer="First"]').evaluate("e => getComputedStyle(e).backgroundColor")
    check(main == "rgb(255, 224, 26)", f"the recommended answer is the yellow button, got {main}")
    await v.shot("question-yellow")
    await v.answer(q, "Second")
    await v.done(60)
    c, q = await ask(982, "feedback")
    grey = await v.page.evaluate(look, q)
    await v.done(60)
    check(await v.page.locator(f'[data-q="{q}"]:not(.answered)').count() == 1, "grey stays open and holds nothing")
    await v.shot("question-grey")
    check(red[1] != yellow[1] != grey[1] and red[1] != grey[1], f"3 different cards: {red}, {yellow}, {grey}")
    return "red and yellow hold the work, grey does not; 3 different colours"
