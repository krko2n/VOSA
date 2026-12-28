"""Is somebody using this PC? Asked before the graphics card is taken for something nobody waits for."""
import ctypes
import subprocess
import time

QUIET = 10 * 60  # seconds without mouse and keyboard


class Last(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]


def look():
    """(free, reason)"""
    last = Last(ctypes.sizeof(Last), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    idle = ((ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF) / 1000
    if idle < QUIET:
        return False, f"mouse or keyboard used {idle / 60:.0f} min ago"
    state = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    if state.value in (2, 3, 4):
        return False, "a full-screen program, game or presentation is open"
    most = [0, 0]
    for _ in range(5):  # a film uses the video decoder, a game or a render the card
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,utilization.decoder", "--format=csv,noheader,nounits"], capture_output=True, text=True, creationflags=0x08000000)
        most = [max(a, int(b)) for a, b in zip(most, r.stdout.split(","))]
        time.sleep(1)
    if most[0] > 25 or most[1] > 0:
        return False, f"the graphics card is at work ({most[0]}%, video {most[1]}%)"
    return True, f"no mouse or keyboard for {idle / 60:.0f} min, the graphics card is quiet"
