"""The hands and eyes on the real desktop: windows, their controls (UI Automation), mouse, keyboard, screenshots. Decides nothing; server/desktop.py
asks the guard before every step. JSON lines on stdin and stdout."""
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

import comtypes
import comtypes.client
import psutil

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
UIA = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation)
P = {n: getattr(U, f"UIA_{n}PropertyId") for n in ("Name", "ControlType", "BoundingRectangle", "IsPassword", "IsEnabled", "IsOffscreen", "ValueValue", "IsInvokePatternAvailable",
                                                   "IsValuePatternAvailable", "IsTogglePatternAvailable", "IsSelectionItemPatternAvailable", "ToggleToggleState")}
KINDS = {U.UIA_ButtonControlTypeId: "button", U.UIA_EditControlTypeId: "field", U.UIA_HyperlinkControlTypeId: "link", U.UIA_CheckBoxControlTypeId: "checkbox", U.UIA_ComboBoxControlTypeId: "choice",
         U.UIA_ListItemControlTypeId: "item", U.UIA_MenuItemControlTypeId: "menu", U.UIA_TabItemControlTypeId: "tab", U.UIA_RadioButtonControlTypeId: "radio", U.UIA_TreeItemControlTypeId: "item",
         U.UIA_DocumentControlTypeId: "document", U.UIA_SplitButtonControlTypeId: "button", U.UIA_DataItemControlTypeId: "cell"}
TEXTS = {U.UIA_TextControlTypeId, U.UIA_HeaderItemControlTypeId}
CONSOLES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY", "VirtualConsoleClass"}
ITEMS = {}


def text_of(h):
    b = ctypes.create_unicode_buffer(400)
    u32.GetWindowTextW(h, b, 400)
    return b.value


def info(h):
    pid, cls = wt.DWORD(), ctypes.create_unicode_buffer(200)
    u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    u32.GetClassNameW(h, cls, 200)
    try:
        exe = psutil.Process(pid.value).exe()
    except psutil.Error:
        exe = ""
    r = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    return {"id": h, "title": text_of(h), "exe": exe, "class": cls.value, "pid": pid.value, "console": cls.value in CONSOLES, "rect": [r.left, r.top, r.right, r.bottom]}


def windows(r=None):
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        cloaked = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
        if u32.IsWindowVisible(h) and not cloaked.value and u32.GetWindowTextLengthW(h):
            i = info(h)
            if i["class"] not in ("Progman", "WorkerW") and i["rect"][2] - i["rect"][0] > 40:
                out.append(i)
        return True
    u32.EnumWindows(each, 0)
    return {"windows": out, "front": u32.GetForegroundWindow() or 0}


def address(h, cls):
    """The folder of an Explorer window or the address of a browser window."""
    if cls == "CabinetWClass":
        try:
            for w in comtypes.client.CreateObject("Shell.Application").Windows():
                if w.HWND == h:
                    return w.Document.Folder.Self.Path
        except (comtypes.COMError, AttributeError, OSError):
            pass
    if cls in ("Chrome_WidgetWin_1", "MozillaWindowClass"):
        e = UIA.ElementFromHandle(h).FindFirst(U.TreeScope_Descendants, UIA.CreateAndCondition(UIA.CreatePropertyCondition(P["ControlType"], U.UIA_EditControlTypeId),
                                                                                              UIA.CreatePropertyCondition(P["IsValuePatternAvailable"], True)))
        if e:
            return e.GetCurrentPropertyValue(P["ValueValue"]) or ""
    return ""


def look(r):
    h = r["window"]
    if not u32.IsWindow(h):
        raise ValueError("This window is closed.")
    i = info(h)
    cr = UIA.CreateCacheRequest()
    for p in P.values():
        cr.AddProperty(p)
    root = UIA.ElementFromHandle(h)
    found = root.FindAllBuildCache(U.TreeScope_Descendants, UIA.ControlViewCondition, cr)
    ITEMS.clear()
    out, texts = [], []
    for k in range(min(found.Length, 3000)):
        e = found.GetElement(k)
        v = lambda n: e.GetCachedPropertyValue(P[n])
        if v("IsOffscreen"):
            continue
        t, name = v("ControlType"), (v("Name") or "").strip()
        if t in TEXTS:
            if name and (not texts or texts[-1] != name):
                texts.append(name[:300])
            continue
        kind = KINDS.get(t)
        if not kind or not v("IsEnabled") or len(out) >= 150 or kind != "field" and not name:
            continue
        n = len(out) + 1
        ITEMS[n] = (h, e, kind)
        secret = bool(v("IsPassword"))
        val = "" if secret or not v("IsValuePatternAvailable") else str(v("ValueValue") or "")
        if kind in ("document", "cell") and (val or name):
            texts.append((val or name)[:4000])
        out.append({"n": n, "kind": kind, "name": name[:120], "value": val[:120], "password": secret, "on": v("ToggleToggleState") == 1 if v("IsTogglePatternAvailable") else None})
    return {**i, "address": address(h, i["class"]), "items": out, "text": "\n".join(texts)[:8000]}


def front(h):
    if u32.GetForegroundWindow() == h:
        return True
    if u32.IsIconic(h):
        u32.ShowWindow(h, 9)
    me, other = ctypes.windll.kernel32.GetCurrentThreadId(), u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)
    u32.AttachThreadInput(me, other, True)
    u32.SetForegroundWindow(h)
    u32.BringWindowToTop(h)
    u32.AttachThreadInput(me, other, False)
    time.sleep(0.15)
    return u32.GetForegroundWindow() == h


def mouse(x, y):
    """A real click, only when the point belongs to the window that was looked at."""
    if not u32.SetCursorPos(int(x), int(y)):  # a program with higher rights is in front: a click now would hit another place
        raise ValueError("Windows refused the mouse input for this window.")
    time.sleep(0.05)
    u32.mouse_event(2, 0, 0, 0, 0)
    u32.mouse_event(4, 0, 0, 0, 0)


def top(x, y):
    return u32.GetAncestor(u32.WindowFromPoint(wt.POINT(int(x), int(y))), 2)


def click(r):
    if "n" in r and r["n"]:
        h, e, kind = ITEMS[int(r["n"])]
        for pid, itf, act in ((U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, "Invoke"), (U.UIA_TogglePatternId, U.IUIAutomationTogglePattern, "Toggle"),
                              (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, "Select")):
            try:  # without the mouse where the control allows it
                p = e.GetCurrentPattern(pid)
                if p:
                    getattr(p.QueryInterface(itf), act)()
                    return {"how": act}
            except comtypes.COMError:
                continue
        b = e.CurrentBoundingRectangle
        x, y = (b.left + b.right) / 2, (b.top + b.bottom) / 2
    else:
        h, b = r["window"], wt.RECT()
        u32.GetWindowRect(h, ctypes.byref(b))
        x, y = b.left + r["x"] * (b.right - b.left), b.top + r["y"] * (b.bottom - b.top)
    if not front(h) or top(x, y) != h:
        raise ValueError("Another window is in front of this place. Look again.")
    mouse(x, y)
    return {"how": "mouse", "at": [int(x), int(y)]}


class KI(ctypes.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _I(ctypes.Union):
        _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("i",)
    _fields_ = [("type", wt.DWORD), ("i", _I)]


def send(keys):
    a = (INPUT * len(keys))(*[INPUT(type=1, ki=KI(*k, 0, 0)) for k in keys])
    if u32.SendInput(len(a), a, ctypes.sizeof(INPUT)) != len(a):
        raise ValueError("Windows refused the keyboard input for this window.")


def write(r):
    h, e, kind = ITEMS[int(r["n"])]
    if e.CurrentIsPassword and not r.get("secret"):
        raise ValueError("This is a password field.")
    try:
        p = e.GetCurrentPattern(U.UIA_ValuePatternId)
        if p:
            p = p.QueryInterface(U.IUIAutomationValuePattern)
            if not p.CurrentIsReadOnly:
                p.SetValue(r["text"])
                if r.get("enter"):
                    e.SetFocus()
                    front(h)
                    keys({"window": h, "keys": "enter"})
                return {"how": "value"}
    except comtypes.COMError:
        pass
    if not front(h):
        raise ValueError("The window does not come to the front.")
    e.SetFocus()
    time.sleep(0.1)
    if u32.GetForegroundWindow() != h:
        raise ValueError("Another window took the focus.")
    units = r["text"].encode("utf-16-le")
    send([(0, units[i] | units[i + 1] << 8, f) for i in range(0, len(units), 2) for f in (4, 6)])
    if r.get("enter"):
        keys({"window": h, "keys": "enter"})
    return {"how": "keys"}


VK = {"enter": 13, "tab": 9, "esc": 27, "escape": 27, "space": 32, "backspace": 8, "delete": 46, "up": 38, "down": 40, "left": 37, "right": 39, "home": 36, "end": 35, "pageup": 33,
      "pagedown": 34, "ctrl": 17, "shift": 16, "alt": 18, **{f"f{i}": 111 + i for i in range(1, 13)}}


def keys(r):
    if not front(r["window"]):
        raise ValueError("The window does not come to the front.")
    part = [k.strip().lower() for k in r["keys"].split("+")]
    codes = [VK.get(k) or (ord(k.upper()) if len(k) == 1 and k.isalnum() else None) for k in part]
    if None in codes:
        raise ValueError(f"Unknown key in {r['keys']}.")
    send([(c, 0, 0) for c in codes] + [(c, 0, 2) for c in reversed(codes)])
    return {}


def shot(r):
    """A picture of one window as it is, also when something covers it."""
    from PIL import Image
    import base64
    import io
    h = r["window"]
    b = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(b))
    w, t = b.right - b.left, b.bottom - b.top
    g = ctypes.WinDLL("gdi32")
    for f in (u32.GetWindowDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.SelectObject):
        f.restype = ctypes.c_void_p
    dc = ctypes.c_void_p(u32.GetWindowDC(wt.HWND(h)))
    mem = ctypes.c_void_p(g.CreateCompatibleDC(dc))
    bmp = ctypes.c_void_p(g.CreateCompatibleBitmap(dc, w, t))
    g.SelectObject(mem, bmp)
    u32.PrintWindow(wt.HWND(h), mem, 2)
    head = (ctypes.c_byte * 40).from_buffer_copy(__import__("struct").pack("<IiiHHIIiiII", 40, w, -t, 1, 32, 0, 0, 0, 0, 0, 0))
    buf = ctypes.create_string_buffer(w * t * 4)
    g.GetDIBits(mem, bmp, 0, t, buf, head, 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u32.ReleaseDC(wt.HWND(h), dc)
    im = Image.frombuffer("RGB", (w, t), buf, "raw", "BGRX", 0, 1)
    im.thumbnail((1400, 1400))
    o = io.BytesIO()
    im.save(o, "JPEG", quality=80)
    return {"jpg": base64.b64encode(o.getvalue()).decode()}


def cursor(r):
    p = wt.POINT()
    u32.GetCursorPos(ctypes.byref(p))
    return {"at": [p.x, p.y], "esc": bool(u32.GetAsyncKeyState(27) & 0x8000)}


def start(r):
    """Open a program from the Start menu, or a folder."""
    want = r["what"].strip().lower()
    if os.path.isdir(r["what"]):
        subprocess.Popen(["explorer.exe", os.path.normpath(r["what"])])
        return {"started": r["what"]}
    best = None
    for root in (os.path.join(os.environ["PROGRAMDATA"], r"Microsoft\Windows\Start Menu\Programs"), os.path.join(r["appdata"], r"Microsoft\Windows\Start Menu\Programs")):
        for d, _, fs in os.walk(root):
            for f in fs:
                n = f[:-4].lower()
                if f.lower().endswith(".lnk") and want in n and (best is None or len(n) < len(best[0])):
                    best = (n, os.path.join(d, f))
    known = {"notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe", "explorer": "explorer.exe", "file explorer": "explorer.exe"}
    if want in known:
        subprocess.Popen([known[want]])
    elif best:
        os.startfile(best[1])
    else:
        raise ValueError(f"There is no program called {r['what']} in the Start menu.")
    return {"started": want if want in known else best[0]}


OPS = {"windows": windows, "look": look, "click": click, "write": write, "keys": keys, "shot": shot, "cursor": cursor, "start": start}
if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf8")
    sys.stdout.reconfigure(encoding="utf8", newline="\n")
    for line in sys.stdin:
        q = json.loads(line)
        try:
            a = {**OPS[q["op"]](q), "reply": q["id"], "ok": True}
        except Exception as e:
            a = {"reply": q["id"], "ok": False, "error": f"{e}"[:300] or type(e).__name__}
        sys.stdout.write(json.dumps(a) + "\n")
        sys.stdout.flush()
