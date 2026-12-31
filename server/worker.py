"""The hands of the agents. Runs at Low integrity (through lowrun.py), so Windows refuses its writes to C:, to the
registry and to every SSD folder that VOSA did not open for it. Speaks JSON lines on stdin and stdout.
With --once it does a single request and ends (used for one allowed action outside the sandbox)."""
import codecs
import json
import os
import shutil
import subprocess
import sys
import threading
import time

OUT = threading.Lock()
RUNNING = {}
CAP = 200_000


def send(o):
    with OUT:
        sys.stdout.write(json.dumps(o) + "\n")
        sys.stdout.flush()


def write(r):
    p = r["path"]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = bytes.fromhex(r["hex"]) if "hex" in r else r["text"].encode("utf8")
    with open(p, "wb") as f:
        f.write(data)
    return {"bytes": len(data)}


def delete(r):
    p = r["path"]
    shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    return {}


def mkdir(r):
    os.makedirs(r["path"], exist_ok=True)
    return {}


def move(r):
    os.makedirs(os.path.dirname(r["to"]), exist_ok=True)
    shutil.move(r["path"], r["to"])
    return {}


def kill_tree(pid):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)


class Fence:
    """A memory limit for a command and everything it starts (a Windows job object). A runaway program gets an error of its own instead of taking the RAM of the PC and of the language model."""

    def __init__(self, proc, mb):
        import ctypes
        from ctypes import wintypes as wt
        size, u64 = ctypes.c_size_t, ctypes.c_uint64
        basic = type("Basic", (ctypes.Structure,), {"_fields_": [("a", u64), ("b", u64), ("flags", wt.DWORD), ("c", size), ("d", size), ("e", wt.DWORD), ("f", size), ("g", wt.DWORD), ("h", wt.DWORD)]})
        self.Info = type("Info", (ctypes.Structure,), {"_fields_": [("basic", basic), ("io", u64 * 6), ("process", size), ("job", size), ("peak_process", size), ("peak", size)]})
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wt.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        k.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p]
        k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k.CloseHandle.argtypes = [wt.HANDLE]
        self.ct, self.most, self.h = ctypes, mb * 2**20, k.CreateJobObjectW(None, None)
        i = self.Info()
        i.basic.flags, i.job = 0x200, self.most  # the limit counts all programs of the job together
        k.SetInformationJobObject(self.h, 9, ctypes.byref(i), ctypes.sizeof(i))
        k.AssignProcessToJobObject(self.h, int(proc._handle))

    def full(self):
        """Did it come to the limit? Asked once, at the end."""
        i = self.Info()
        self.k.QueryInformationJobObject(self.h, 9, self.ct.byref(i), self.ct.sizeof(i), None)
        self.k.CloseHandle(self.h)
        return i.peak > 0.93 * self.most


class Show:
    """Sends the output on while the command runs: the first piece at once, then what came together, at most 25 times a second. A command that prints a lot no longer keeps the window busy with thousands of small messages."""

    def __init__(self, i):
        self.i, self.parts, self.size, self.lock, self.some, self.over, self.last = i, [], 0, threading.Lock(), threading.Event(), False, 0
        threading.Thread(target=self.later, daemon=True).start()

    def add(self, t):
        with self.lock:
            self.parts.append(t)
            self.size += len(t)
            if self.size > 200_000 or time.monotonic() - self.last > 0.04:
                self.flush()
            else:
                self.some.set()

    def flush(self):
        if self.parts:
            send({"id": self.i, "stream": "".join(self.parts)})
            self.parts, self.size, self.last = [], 0, time.monotonic()

    def later(self):
        while not self.over:
            self.some.wait()
            time.sleep(0.04)
            with self.lock:
                if not self.over:
                    self.some.clear()
                self.flush()

    def end(self):
        with self.lock:
            self.flush()
            self.over = True
            self.some.set()


def command(r):
    args = (["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + r["cmd"]] if r.get("shell") == "powershell"
            else [r["bash"], "-c", r["cmd"]] if r.get("shell") == "bash"
            else 'cmd.exe /d /s /c "chcp 65001>nul & ' + r["cmd"] + '"')
    env = None
    if r.get("shell") == "bash":  # the Unix tools before the Windows ones with the same names (find, sort)
        g = os.path.dirname(os.path.dirname(os.path.dirname(r["bash"])))
        env = {**os.environ, "PATH": ";".join([os.path.join(g, "usr", "bin"), os.path.join(g, "mingw64", "bin"), os.environ["PATH"]]), "MSYSTEM": "MINGW64", "LC_ALL": "C.UTF-8"}
    p = subprocess.Popen(args, cwd=r["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         creationflags=0x08000000)
    fence = Fence(p, r["memory"]) if r.get("memory") else None
    RUNNING[r["id"]] = p
    out, size, timed = [], 0, []
    timer = None
    if r.get("timeout"):
        def stop():
            timed.append(1)
            kill_tree(p.pid)
        timer = threading.Timer(r["timeout"], stop)
        timer.start()
    show = Show(r["id"])
    fd, text = p.stdout.fileno(), codecs.getincrementaldecoder("utf8")("replace")  # a letter of 2 bytes may stand half in one piece and half in the next
    while True:
        b = os.read(fd, 65536)
        t = text.decode(b, not b)
        if t:
            if size < CAP:
                out.append(t[:CAP - size])
            size += len(t)
            show.add(t)
        if not b:
            break
    show.end()
    code = p.wait()
    if timer:
        timer.cancel()
    RUNNING.pop(r["id"], None)
    return {"code": code, "out": "".join(out), "timeout": bool(timed), "full": bool(fence and fence.full())}


def stop(r):
    p = RUNNING.get(r["target"])
    if p:
        kill_tree(p.pid)
    return {"stopped": bool(p)}


OPS = {"write": write, "delete": delete, "mkdir": mkdir, "move": move, "command": command, "stop": stop, "ping": lambda r: {}}


def handle(r):
    try:
        send({"id": r["id"], "ok": True, **OPS[r["op"]](r)})
    except Exception as e:
        send({"id": r["id"], "ok": False, "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf8")
    sys.stdout.reconfigure(encoding="utf8", newline="\n")
    if "--once" in sys.argv:
        handle(json.loads(sys.stdin.readline()))
    else:
        for line in sys.stdin:
            threading.Thread(target=handle, args=(json.loads(line),), daemon=True).start()
        for p in list(RUNNING.values()):
            kill_tree(p.pid)
