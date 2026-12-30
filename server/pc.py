"""Small things that Windows does at once, without a model: volume, media keys, lock, screenshot, the list of monitors. A self-test only writes down what would have been done."""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time

from paths import OUTPUT

TEST = bool(os.environ.get("VOSA_TEST"))
done = []  # self-tests read here what would have been done
u32 = ctypes.WinDLL("user32")
u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # real pixels, also where Windows enlarges everything


class MON(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("all", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]


def screens():
    """The monitors from left to right: name, whole area, free area (without the taskbar), main, and a name for people."""
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t)
    def each(h, *_):
        m = MON(size=ctypes.sizeof(MON))
        if u32.GetMonitorInfoW(ctypes.c_void_p(h), ctypes.byref(m)):
            box = lambda r: [r.left, r.top, r.right, r.bottom]
            out.append({"name": m.name, "all": box(m.all), "work": box(m.work), "main": bool(m.flags & 1)})
        return True
    u32.EnumDisplayMonitors(None, None, each, 0)
    out.sort(key=lambda m: (m["all"][0], m["all"][1]))
    for i, m in enumerate(out):
        m["title"] = "This screen" if len(out) == 1 else ("Left screen", "Right screen")[i] if len(out) == 2 else f"Screen {i + 1} from the left"
    return out


# ---------- volume (Windows Core Audio) ----------
def _endpoint():
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER as P, c_float as F, c_int as I, c_uint as UI, c_void_p as V

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [COMMETHOD([], HRESULT, n, *a) for n, a in (
            ("RegisterControlChangeNotify", [(["in"], V)]), ("UnregisterControlChangeNotify", [(["in"], V)]), ("GetChannelCount", [(["out"], P(UI))]),
            ("SetMasterVolumeLevel", [(["in"], F), (["in"], V)]), ("SetMasterVolumeLevelScalar", [(["in"], F), (["in"], V)]),
            ("GetMasterVolumeLevel", [(["out"], P(F))]), ("GetMasterVolumeLevelScalar", [(["out"], P(F))]),
            ("SetChannelVolumeLevel", [(["in"], UI), (["in"], F), (["in"], V)]), ("SetChannelVolumeLevelScalar", [(["in"], UI), (["in"], F), (["in"], V)]),
            ("GetChannelVolumeLevel", [(["in"], UI), (["out"], P(F))]), ("GetChannelVolumeLevelScalar", [(["in"], UI), (["out"], P(F))]),
            ("SetMute", [(["in"], I), (["in"], V)]), ("GetMute", [(["out"], P(I))]))]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], P(GUID)), (["in"], wt.DWORD), (["in"], V), (["out"], P(P(IUnknown))))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], wt.DWORD), (["in"], wt.DWORD), (["out"], P(P(IUnknown)))),
                     COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], wt.DWORD), (["in"], wt.DWORD), (["out"], P(P(Device))))]
    d = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_INPROC_SERVER).GetDefaultAudioEndpoint(0, 1)
    return d.Activate(Volume._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Volume)


def volume(do=None, percent=None):
    """(percent, muted) after the change; without do it only reads."""
    if TEST and do:
        done.append(["volume", do, percent])
        return (percent if do == "set" else 50), do == "mute"
    out, err = [], []

    def work():  # COM wants its own thread
        import comtypes
        comtypes.CoInitialize()
        try:
            v = _endpoint()
            now = v.GetMasterVolumeLevelScalar()
            if do in ("mute", "unmute"):
                v.SetMute(int(do == "mute"), None)
            elif do:
                now = max(0.0, min(1.0, percent / 100 if do == "set" else now + (0.1 if do == "up" else -0.1)))
                v.SetMasterVolumeLevelScalar(now, None)
                if v.GetMute() and do != "down":
                    v.SetMute(0, None)
            out.append((round(v.GetMasterVolumeLevelScalar() * 100), bool(v.GetMute())))
            del v
        except Exception as e:
            err.append(e)
        finally:
            comtypes.CoUninitialize()
    t = threading.Thread(target=work)
    t.start()
    t.join(5)
    if not out:
        raise ValueError(f"The volume of this PC cannot be changed ({err[0] if err else 'no answer'}).")
    return out[0]


def media(do):
    """Windows hands this to the program that plays: play and pause are two different orders, so a pause never starts the music."""
    if TEST:
        done.append(["media", do])
        return
    cmd = {"next": 11, "previous": 12, "stop": 13, "play": 46, "pause": 47}[do]
    u32.FindWindowW.restype = ctypes.c_void_p
    tray = u32.FindWindowW("Shell_TrayWnd", None)
    u32.PostMessageW(ctypes.c_void_p(tray), 0x319, ctypes.c_void_p(tray), ctypes.c_ssize_t(cmd << 16))  # WM_APPCOMMAND


def lock():
    if TEST:
        done.append(["lock"])
        return
    u32.LockWorkStation()


def screenshot(area):
    """The given part of the screens as a PNG in Output; returns the file."""
    from PIL import ImageGrab
    d = OUTPUT / "Screenshots"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{time.strftime('%Y-%m-%d %H.%M.%S')}.png"
    if TEST:
        done.append(["screenshot", area])
        return f
    ImageGrab.grab(tuple(area), all_screens=True).save(f)
    return f
