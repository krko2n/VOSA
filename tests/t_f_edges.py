"""The real window on a desktop that nobody sees: its edges in full screen, its size after that, the hints and the update button."""
import asyncio
import ctypes
import ctypes.wintypes as wt
import os
import threading

from harness import CDP, DATA, OUT, PORT, ROOT, SHOTS, SLOT, check, wipe

u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
u.CreateDesktopW.restype = ctypes.c_void_p


class Startup(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("r", wt.LPWSTR), ("desk", wt.LPWSTR), ("t", wt.LPWSTR), *[(f"d{i}", wt.DWORD) for i in range(8)], ("w1", wt.WORD), ("w2", wt.WORD), *[(x, ctypes.c_void_p) for x in "pioe"]]


class Started(ctypes.Structure):
    _fields_ = [("p", ctypes.c_void_p), ("t", ctypes.c_void_p), ("pid", wt.DWORD), ("tid", wt.DWORD)]


def edges(desk, pid):
    """(window, inside) of VOSA's window there, as (left, top, right, bottom)."""
    out = []

    def look():
        u.SetThreadDesktop(ctypes.c_void_p(desk))

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(h, _):
            h, b, p, r, c, z = ctypes.c_void_p(h), ctypes.create_unicode_buffer(99), wt.DWORD(), wt.RECT(), wt.RECT(), wt.POINT()
            u.GetWindowTextW(h, b, 99)
            u.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and b.value == "VOSA" and u.IsWindowVisible(h):
                u.GetWindowRect(h, ctypes.byref(r))
                u.GetClientRect(h, ctypes.byref(c))
                u.ClientToScreen(h, ctypes.byref(z))
                out[:] = [(r.left, r.top, r.right, r.bottom), (z.x, z.y, z.x + c.right, z.y + c.bottom)]
            return True
        u.EnumDesktopWindows(ctypes.c_void_p(desk), each, 0)
    t = threading.Thread(target=look)
    t.start()
    t.join()
    return out


async def test_edges(v):
    import psutil
    from playwright.async_api import async_playwright
    await v.stop()
    wipe(DATA)
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    name = f"vosa-hidden{SLOT}"
    desk = u.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    check(desk, "the hidden desktop")
    env = {**os.environ, "VOSA_TEST": "1", "VOSA_CDP": str(CDP), "VOSA_PORT": str(PORT), "VOSA_TOKEN": v.token, "VOSA_DATA": str(DATA), "VOSA_OUTPUT": str(OUT), "VOSA_HEAR_PORT": str(11770 + SLOT),
           "VOSA_WEBDATA": str(ROOT / "temp" / f"test-webview{SLOT or ''}")}
    block = ctypes.create_unicode_buffer("\0".join(f"{a}={b}" for a, b in sorted(env.items(), key=lambda x: x[0].upper())) + "\0\0")
    s, p = Startup(), Started()
    s.cb, s.desk = ctypes.sizeof(s), name
    check(k.CreateProcessW(None, ctypes.create_unicode_buffer(f'"{ROOT / "VOSA.exe"}"'), None, None, False, 0x400, block, str(ROOT), ctypes.byref(s), ctypes.byref(p)), "it starts there")
    try:
        async with async_playwright() as pw:
            for _ in range(40):
                try:
                    page = (await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP}")).contexts[0].pages[0]
                    await page.wait_for_selector(".composer textarea", timeout=4000)
                    break
                except Exception:
                    await asyncio.sleep(0.5)
            first = edges(desk, p.pid)[0]
            area = wt.RECT()
            u.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)
            for turn in (1, 2):
                await page.evaluate("window.chrome.webview.postMessage('max')")
                await asyncio.sleep(1.2)
                inside = edges(desk, p.pid)[1]
                check(inside == (area.left, area.top, area.right, area.bottom), f"in full screen it fills the free area and no more: {inside}")
                if turn == 1:
                    SHOTS.mkdir(parents=True, exist_ok=True)
                    await page.screenshot(path=str(SHOTS / "fullscreen.png"))
                await page.evaluate("window.chrome.webview.postMessage('max')")
                await asyncio.sleep(1)
                check(edges(desk, p.pid)[0] == first, f"back to the size of before: {first} {edges(desk, p.pid)[0]}")
    finally:
        try:
            q = psutil.Process(p.pid)
            kids = q.children(recursive=True)
            q.kill()
            await asyncio.to_thread(psutil.wait_procs, kids, 10)
        except psutil.Error:
            pass
        u.CloseDesktop(ctypes.c_void_p(desk))
        await v.start()
    return "full screen ends at the edges of the screen, and the window has its size again after it"


async def test_hints(v):
    """What a sign without words means is said when the mouse rests on it; what has words beside it says nothing."""
    p = v.page
    await v.home()

    async def hint(sel):
        await p.mouse.move(700, 900)
        await p.wait_for_timeout(500)
        await p.hover(sel)
        await p.wait_for_timeout(600)
        t = p.locator(".tip")
        return await t.inner_text() if await t.count() else ""
    for sel, want in (("#settings", "Settings"), ("#side-toggle", "sidebar"), ("#dictate", ""), ('[data-nav="library"]', None), ("#new", None)):
        got = await hint(sel)
        check(not got if want is None else got and want.lower() in got.lower(), f"{sel} says {got!r}")
    await hint("#settings")
    await v.shot("hint")
    b = await p.locator(".tip").bounding_box()
    w, h = await p.evaluate("[innerWidth, innerHeight]")
    check(b["x"] >= 0 and b["y"] >= 0 and b["x"] + b["width"] <= w and b["y"] + b["height"] <= h, f"inside the window: {b}")
    await p.click("#settings")
    await p.wait_for_timeout(300)
    check(not await p.locator(".tip").count(), "a click takes the hint away")
    # every button without words can say what it is, on every page
    bad = []
    for where in ("home", "library", "studio", "chess", "models"):
        await v.home() if where == "home" else await p.click(f'[data-nav="{where}"]') if await p.locator(f'[data-nav="{where}"]').count() else await v.home()
        await p.wait_for_timeout(300)
        bad += [f"{where}: {x}" for x in await p.evaluate("() => [...document.querySelectorAll('button')].filter(b => b.offsetParent && !b.innerText.trim() && !b.dataset.tip && !b.getAttribute('aria-label')).map(b => b.outerHTML.slice(0, 90))")]
    check(not bad, f"no hint for {bad}")
    return "settings, sidebar and microphone say what they are; words are not repeated; inside the window; gone after a click"
