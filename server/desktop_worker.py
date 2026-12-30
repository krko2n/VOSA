"""The hands and eyes on the real desktop: windows, their controls (UI Automation), mouse, keyboard, screenshots. Decides nothing; server/desktop.py
asks the guard before every step. JSON lines on stdin and stdout."""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import subprocess
import sys
import time

import comtypes
import comtypes.client
import psutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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
    if r.get("raise") and u32.IsIconic(h):  # a minimised window has nothing to read: it comes back, without taking the front
        u32.ShowWindow(h, 4)
        time.sleep(0.5)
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


def idle():
    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
    last = Last(8, 0)
    u32.GetLastInputInfo(ctypes.byref(last))
    return ((ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF) / 1000


def playing(h, game):
    """A game, or a program that fills a whole screen (a film, a presentation): nothing may be taken away from it."""
    if not h:
        return False
    if game and re.search(game, info(h)["exe"], re.I):
        return True
    b, a = wt.RECT(), area(h).all
    u32.GetWindowRect(h, ctypes.byref(b))
    c = ctypes.create_unicode_buffer(64)
    u32.GetClassNameW(h, c, 64)
    return (b.left, b.top, b.right, b.bottom) == (a.left, a.top, a.right, a.bottom) and c.value not in ("Progman", "WorkerW", "Shell_TrayWnd")


class borrow:
    """The real mouse or keyboard for one moment: only while the user pauses, and afterwards everything is where it was."""
    def __init__(self, r, h):
        self.on, self.h, self.game = bool(r.get("beside")), h, r.get("beside")

    def __enter__(self):
        if not self.on:
            return
        self.front, p = u32.GetForegroundWindow(), wt.POINT()
        if self.front != self.h:
            if playing(self.front, self.game):
                raise ValueError("The user is in a game or a full-screen program, and this step needs the mouse or the keyboard. Do not try it again: call done and say so.")
            t0 = time.time()
            while idle() < 0.6:
                if time.time() - t0 > 15:
                    raise ValueError("The user is typing or moving the mouse all the time, and this step needs mouse or keyboard for a moment.")
                time.sleep(0.05)
        u32.GetCursorPos(ctypes.byref(p))
        self.at = p

    def __exit__(self, *_):
        if self.on:
            time.sleep(0.06)
            u32.SetCursorPos(self.at.x, self.at.y)
            if self.front and self.front != self.h:
                front(self.front)


def native(e, kind):
    """The handle of a classic Windows control of this kind (edit, button), or 0. Windows' own helpers pull its whole window to the front for each action; a message does not."""
    try:
        return (e.CurrentNativeWindowHandle or 0) if re.search(kind, e.CurrentClassName or "", re.I) else 0
    except comtypes.COMError:
        return 0


def tell(h, msg, w=0, text=None):
    out = ctypes.c_size_t()
    if not u32.SendMessageTimeoutW(wt.HWND(h), msg, ctypes.c_size_t(w), ctypes.c_wchar_p(text) if text is not None else ctypes.c_ssize_t(w), 2, 3000, ctypes.byref(out)):
        raise ValueError("The program does not answer.")
    return out.value


class stay:
    """For actions that need no mouse but may pull their window to the front: the user's window comes back at once; during a game they are not done."""
    def __init__(self, r, h, e):
        self.on, self.h, self.game, self.e = bool(r.get("beside")), h, r.get("beside"), e

    def __enter__(self):
        self.front = u32.GetForegroundWindow()
        if self.on and self.front != self.h and self.e.CurrentNativeWindowHandle and playing(self.front, self.game):
            raise ValueError("The user is in a game or a full-screen program, and this step would take it away. Do not try it again: call done and say so.")

    def __exit__(self, *_):
        if self.on and self.front and self.front != self.h:
            for _ in range(4):
                time.sleep(0.02)
                now = u32.GetForegroundWindow()
                if now != self.front and now and u32.GetAncestor(now, 3) == self.h:
                    front(self.front)
                    break


def top(x, y):
    return u32.GetAncestor(u32.WindowFromPoint(wt.POINT(int(x), int(y))), 2)


def spot(r):
    """Where a control is on the screen."""
    b = ITEMS[int(r["n"])][1].CurrentBoundingRectangle
    return {"at": [(b.left + b.right) // 2, (b.top + b.bottom) // 2], "size": [b.right - b.left, b.bottom - b.top]}


def click(r):
    if "n" in r and r["n"]:
        h, e, kind = ITEMS[int(r["n"])]
        b = r.get("beside") and native(e, "button")
        if b:
            u32.PostMessageW(wt.HWND(b), 0xF5, 0, 0)  # BM_CLICK, not waited for: it may open a dialog
            return {"how": "message"}
        for pid, itf, act in ((U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, "Invoke"), (U.UIA_TogglePatternId, U.IUIAutomationTogglePattern, "Toggle"),
                              (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, "Select")):
            try:  # without the mouse where the control allows it
                p = e.GetCurrentPattern(pid)
                if p:
                    with stay(r, h, e):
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
    with borrow(r, h):
        if not front(h) or top(x, y) != h:
            raise ValueError("Another window is in front of this place. Look again.")
        mouse(x, y)
    return {"how": "mouse"} if r.get("beside") else {"how": "mouse", "at": [int(x), int(y)]}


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
                old = p.CurrentValue or ""
                more = bool(old.strip()) and (kind == "document" or "\n" in old.strip() or "\r" in old.strip() or len(old) > 200)
                b = r.get("beside") and native(e, "edit|memo")
                if b:
                    n = tell(b, 0xE) if more else 0  # WM_GETTEXTLENGTH
                    u32.SendMessageTimeoutW(wt.HWND(b), 0xB1, ctypes.c_size_t(n), ctypes.c_ssize_t(n if more else -1), 2, 3000, None)  # EM_SETSEL: the end, or everything
                    tell(b, 0xC2, 1, ("" if not more or old.endswith("\n") else "\r\n") + re.sub(r"\r?\n", "\r\n", r["text"]))  # EM_REPLACESEL, can be undone
                else:
                    with stay(r, h, e):
                        p.SetValue(old.rstrip("\r\n") + "\r\n" + r["text"] if more else r["text"])  # a longer text belongs to the user: it is never overwritten, only added to
                if r.get("enter"):
                    with borrow(r, h):
                        front(h)
                        e.SetFocus()
                        keys({"window": h, "keys": "enter"})
                return {"how": "added" if more else "value"}
    except comtypes.COMError:
        pass
    with borrow(r, h):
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
    part = [k.strip().lower() for k in r["keys"].split("+")]
    codes = [VK.get(k) or (ord(k.upper()) if len(k) == 1 and k.isalnum() else None) for k in part]
    if None in codes:
        raise ValueError(f"Unknown key in {r['keys']}.")
    with borrow(r, r["window"]):
        if not front(r["window"]):
            raise ValueError("The window does not come to the front.")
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


APPS = {"t": 0, "all": []}


def apps():
    """Every program of the Start menu, also those from the Store: [(name, address)]."""
    if time.time() - APPS["t"] > 600 or not APPS["all"]:
        folder = comtypes.client.CreateObject("Shell.Application").NameSpace("shell:AppsFolder")
        APPS.update(t=time.time(), all=[(i.Name, i.Path) for i in folder.Items()])
    return APPS["all"]


FOLDERS = {"downloads": "Downloads", "download": "Downloads", "stazene": "Downloads", "documents": "Personal", "dokumenty": "Personal", "pictures": "My Pictures", "photos folder": "My Pictures", "obrazky": "My Pictures",
           "desktop": "Desktop", "plocha": "Desktop", "music folder": "My Music", "videos": "My Video", "recycle bin": "RecycleBinFolder", "kos": "RecycleBinFolder"}
SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "wikipedia": "wikipedia.org", "github": "github.com", "facebook": "facebook.com", "instagram": "instagram.com", "messenger": "messenger.com",
         "whatsapp": "web.whatsapp.com", "netflix": "netflix.com", "reddit": "reddit.com", "twitch": "twitch.tv", "google maps": "maps.google.com", "maps": "maps.google.com", "seznam": "seznam.cz", "google drive": "drive.google.com",
         "chatgpt": "chatgpt.com", "claude": "claude.ai", "idos": "idos.cz", "csfd": "csfd.cz"}
OWN = {"blender": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "blender", "blender-launcher.exe")}  # programs that came with VOSA
KNOWN = {"browser": "browser", "the browser": "browser", "internet": "browser", "web browser": "browser", "prohlizec": "browser", "explorer": "file explorer", "files": "file explorer", "my files": "file explorer", "vs code": "visual studio code",
         "word": "word", "kalkulacka": "calculator", "poznamkovy blok": "notepad", "nastaveni": "settings", "hodiny": "clock"}


def browser():
    """The program that opens web pages on this PC."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            pid = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, pid + r"\shell\open\command") as k:
            c = winreg.QueryValueEx(k, "")[0]
        exe = c.split('"')[1] if c.startswith('"') else c.split(" ")[0]
        return exe if os.path.isfile(exe) else ""
    except (OSError, IndexError):
        return ""


def find(r):
    """What a name means: {"kind": folder, site or app, "name", "path"}. Nothing is started here; desktop.py judges it first."""
    import names
    what = r["what"].strip()
    want = re.sub(r"^(the|my|a) | (folder|app|application|program|website|page|slozka)$", "", names.flat(what)) or names.flat(what)
    want = KNOWN.get(want, want)
    if os.path.isdir(what):
        return {"kind": "folder", "name": what, "path": os.path.normpath(what)}
    if want in FOLDERS:
        return {"kind": "folder", "name": what, "path": "shell:" + FOLDERS[want]}
    if re.match(r"https?://[\w.-]+", what):
        return {"kind": "site", "name": re.match(r"https?://(?:www\.)?([\w.-]+)", what)[1], "path": what}
    if want == "browser":
        return {"kind": "site", "name": "the browser", "path": ""}
    if re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)*\.[a-z]{2,}(:\d+)?(/\S*)?", want) and not want.endswith((".exe", ".lnk", ".txt")):
        return {"kind": "site", "name": want.split("//")[-1].split("/")[0], "path": what if "//" in what else "https://" + what.strip().rstrip(".")}
    if want in OWN and os.path.isfile(OWN[want]):
        return {"kind": "exe", "name": what, "path": OWN[want]}
    L = [(names.flat(n), n, p) for n, p in apps()]
    skip = re.compile(r"uninstall|odinstal|readme|help|manual|website|release notes|documentation")
    for fits in (lambda n: n == want, lambda n: n.startswith(want + " "), lambda n: re.search(r"\b" + re.escape(want) + r"\b", n), lambda n: len(want) > 3 and want.replace(" ", "") in n.replace(" ", "")):
        hit = sorted((x for x in L if fits(x[0]) and not skip.search(x[0])), key=lambda x: len(x[0]))
        if hit:
            return {"kind": "app", "name": hit[0][1], "path": hit[0][2]}
    if want in SITES:
        return {"kind": "site", "name": want, "path": "https://" + SITES[want]}
    i, near = names.find([{"kind": "app", "name": n} for _, n, _ in L if not skip.search(n.lower())], what)
    if i:
        return {"kind": "app", "name": i["name"], "path": next(p for _, n, p in L if n == i["name"])}
    raise ValueError(f"There is no program called {what}." + (f" Close to it: {', '.join(near[:4])}." if near else ""))


def start(r):
    """Start what find() found. Quiet: Windows is asked not to give the new window the front."""
    show = 4 if r.get("quiet") else 1
    if r["kind"] == "site":
        exe = browser()
        if not exe:
            os.startfile(r["path"] or "https://www.google.com")
        else:
            new = "-new-window" if "firefox" in exe.lower() else "--new-window"
            subprocess.Popen([exe, new, *([r["path"]] if r["path"] else [])], close_fds=True)
    elif r["kind"] == "exe":
        subprocess.Popen([r["path"]], cwd=os.path.dirname(r["path"]), close_fds=True, startupinfo=subprocess.STARTUPINFO(dwFlags=1, wShowWindow=show))
    else:
        path = r["path"] if r["kind"] == "folder" else "shell:AppsFolder\\" + r["path"]
        if not r.get("quiet") or ctypes.windll.shell32.ShellExecuteW(None, None, path, None, None, show) <= 32:
            subprocess.Popen(["explorer.exe", path])
    return {}


# ---------- windows on the screens ----------
class MON(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("all", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]


def area(h):
    m = MON(size=ctypes.sizeof(MON))
    u32.MonitorFromWindow.restype = ctypes.c_void_p
    u32.GetMonitorInfoW(ctypes.c_void_p(u32.MonitorFromWindow(wt.HWND(h), 2)), ctypes.byref(m))
    return m


def place(r):
    """Move one window: into an area (centre, left, right, max, keep), minimise it, bring it to the front or close it."""
    h, do = r["window"], r["do"]
    if do == "close":
        u32.PostMessageW(h, 0x10, 0, 0)  # the program itself may still ask to save
        return {}
    if do == "min":
        u32.ShowWindowAsync(h, 6)
        return {}
    if do == "front":
        return {"front": front(h)}
    big = bool(u32.IsZoomed(h))
    if u32.IsIconic(h) or big:
        u32.ShowWindow(h, 9 if u32.IsIconic(h) else 1)
        time.sleep(0.05)
    b, f = wt.RECT(), wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(b))
    ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(f), 16)
    edge = (f.left - b.left, f.top - b.top, b.right - f.right, b.bottom - f.bottom) if f.right else (0, 0, 0, 0)  # the invisible border of Windows
    L, T, R, B = r["area"]
    w, t = b.right - b.left - edge[0] - edge[2], b.bottom - b.top - edge[1] - edge[3]
    if do in ("left", "right"):
        half = (R - L) // 2
        x, y, w, t = L if do == "left" else L + half, T, half, B - T
    else:
        w, t = min(w, R - L), min(t, B - T)
        x, y = L + (R - L - w) // 2, T + (B - T - t) // 2
    flags = 0x4014 | (0x1 if not u32.GetWindowLongW(h, -16) & 0x40000 else 0)  # async, no activation, no order; a window of fixed size keeps its size
    u32.SetWindowPos(h, 0, x - edge[0], y - edge[1], w + edge[0] + edge[2], t + edge[1] + edge[3], flags)
    if do == "max" or do == "keep" and big:
        time.sleep(0.05)
        u32.ShowWindow(h, 3)
    return {}


def where(r):
    """The front window, the mouse, and how long nobody has touched mouse and keyboard."""
    f = u32.GetForegroundWindow() or 0
    m = area(f) if f else None
    return {**cursor(r), "front": f, "screen": m.name if m else "", "idle": idle(), "playing": playing(f, r.get("game")), "min": bool(r.get("window") and u32.IsIconic(r["window"]))}


OPS = {"windows": windows, "look": look, "click": click, "write": write, "keys": keys, "shot": shot, "cursor": cursor, "start": start, "find": find, "spot": spot, "place": place, "where": where}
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
