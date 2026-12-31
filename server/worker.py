"""The hands of the agents. Runs at Low integrity (through lowrun.py), so Windows refuses its writes to C:, to the
registry and to every SSD folder that VOSA did not open for it. Speaks JSON lines on stdin and stdout.
With --once it does a single request and ends (used for one allowed action outside the sandbox)."""
import codecs
import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque

OUT = threading.Lock()
RUNNING = {}
CAP, SHOW = 200_000, 2_000_000  # letters that are kept of an output, and that are shown while it comes


def oem(e):
    """Bytes that are no UTF-8 are mostly the old letters of the Windows console: ipconfig, net or tasklist in bash on a Czech PC."""
    try:
        return e.object[e.start:e.end].decode("oem", "replace"), e.end
    except LookupError:
        return "\ufffd", e.end


codecs.register_error("oem", oem)


def send(o):
    with OUT:
        sys.stdout.write(json.dumps(o) + "\n")
        sys.stdout.flush()


def write(r):
    p = r["path"]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = bytes.fromhex(r["hex"]) if "hex" in r else r["text"].encode("utf8")
    old = None
    if os.path.isfile(p):
        with open(p, "rb") as f:
            old = f.read()
    f = open(p, "wb")
    try:
        with f:
            f.write(data)
    except OSError as e:  # mostly a full SSD: opening it had already emptied the file, and half of the new text stands in it
        if old is None:
            os.remove(p)
        else:
            with open(p, "wb") as f:
                f.write(old)
        raise OSError(("The disk is full." if shutil.disk_usage(os.path.dirname(p)).free < len(data) else f"It could not be written ({e}).") + " Nothing was changed.") from None
    return {"bytes": len(data)}


def delete(r):
    p = r["path"]

    def again(f, path, _):  # git marks its own files read-only; without this half of the folder would stay
        os.chmod(path, 0o600)
        f(path)
    shutil.rmtree(p, onexc=again) if os.path.isdir(p) and not os.path.islink(p) and not os.path.isjunction(p) else os.remove(p)  # of a link only the link goes, never what it leads to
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

    def __init__(self, proc, mb=None):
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
        k.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
        self.ct, self.most, self.h = ctypes, mb and mb * 2**20, k.CreateJobObjectW(None, None)
        if mb:
            i = self.Info()
            i.basic.flags, i.job = 0x200, self.most  # the limit counts all programs of the job together
            k.SetInformationJobObject(self.h, 9, ctypes.byref(i), ctypes.sizeof(i))
        k.AssignProcessToJobObject(self.h, int(proc._handle))

    def full(self):
        """Did it come to the limit? Asked once, at the end."""
        i = self.Info()
        self.k.QueryInformationJobObject(self.h, 9, self.ct.byref(i), self.ct.sizeof(i), None)
        return bool(self.most) and i.peak > 0.93 * self.most

    def close(self):
        h, self.h = self.h, None
        if h:
            self.k.CloseHandle(h)

    def end(self):
        """End everything the command started, also what outlived it: with the shell gone, taskkill finds no tree any more."""
        if self.h:
            self.k.TerminateJobObject(self.h, 1)


def command(r):
    doubled = r["cmd"].replace("\\", "\\\\").replace('"', '\\"')  # bash halves every double backslash of its own command line: grep and sed looked for something else, files came out changed, and what ran was not what the rules had read
    script = None
    if r.get("shell") == "bash" and len(doubled) > 30_000:  # Windows takes 32,767 letters for a whole call: a long file written with cat <<EOF did not arrive
        script = os.path.join(tempfile.gettempdir(), f"vosa-{os.getpid()}-{r['id']}.sh")
        with open(script, "w", encoding="utf8", newline="") as f:
            f.write(r["cmd"])
    args = ([r["bash"], "-c", '. "$0"', script.replace("\\", "/")] if script else ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + r["cmd"]] if r.get("shell") == "powershell"
            else f'"{r["bash"]}" -c "{doubled}"' if r.get("shell") == "bash"
            else 'cmd.exe /d /s /c "chcp 65001>nul & ' + r["cmd"] + '"')
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}  # otherwise a program that prints its progress looks silent and is stopped, and a server does not say its address
    n = int(env["GIT_CONFIG_COUNT"]) if env.get("GIT_CONFIG_COUNT", "").isdigit() else 0
    env |= {"GIT_CONFIG_COUNT": str(n + 1), f"GIT_CONFIG_KEY_{n}": "core.quotepath", f"GIT_CONFIG_VALUE_{n}": "off"}  # git writes "cen\303\255k.csv" for ceník.csv, and no tool finds a file of that name
    if r.get("shell") == "bash":  # the Unix tools before the Windows ones with the same names (find, sort)
        g = os.path.dirname(os.path.dirname(os.path.dirname(r["bash"])))
        env = {**env, "PATH": ";".join([os.path.join(g, "usr", "bin"), os.path.join(g, "mingw64", "bin"), os.environ["PATH"]]), "MSYSTEM": "MINGW64", "LC_ALL": "C.UTF-8"}
    p = subprocess.Popen(args, cwd=r["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         creationflags=0x08000000)
    fence = Fence(p, r.get("memory"))

    def end():
        kill_tree(p.pid)
        fence.end()
    RUNNING[r["id"]] = end
    out, late, size, timed, came = [], deque(), 0, [], queue.Queue(64)
    words, held, told, gone, left = codecs.getincrementaldecoder("utf8")("oem"), 0, 0, None, []  # a letter of two bytes can be cut by the end of a piece
    timer = None
    if r.get("timeout"):
        def stop():
            timed.append(1)
            end()
        timer = threading.Timer(r["timeout"], stop)
        timer.start()
    fd = p.stdout.fileno()

    def read():
        while b := os.read(fd, 65536):
            if not left:
                came.put(b)
        came.put(b"")
        if left:  # what outlived the command has ended now
            RUNNING.pop(r["id"], None)
            fence.close()
            send({"id": r["id"], "ended": True})
    threading.Thread(target=read, daemon=True).start()

    def piece():
        """What came in the last moment as one piece (a program that prints line by line would send thousands), None for silence, b"" for the end."""
        b, t0 = None, time.time()
        while len(b or b"") < 60_000 and time.time() - t0 < 0.1:
            try:
                more = came.get(timeout=0.5 if b is None else 0.05)
            except queue.Empty:
                break
            if not more:
                if b is None:
                    return b""
                came.put(b"")  # the reader is done, so there is room
                break
            b = (b or b"") + more
        return b
    while True:
        b = piece()
        if b == b"":
            break
        if gone is None and p.poll() is not None:
            gone = time.time()
        if gone and (b is None or time.time() - gone > 3):  # the command is over, but a program it started ("server &", "start /b") still holds its output open
            left.append(1)
            while not came.empty():
                came.get()
            break
        if b is None:
            continue
        t = words.decode(b)
        if size < CAP // 2:
            out.append(t)
        else:  # of very long output the start and the end count
            late.append(t)
            held += len(t)
            while held - len(late[0]) > CAP // 2:
                held -= len(late.popleft())
        size += len(t)
        if size < SHOW or time.time() - told > 1:  # a program that writes without end must not flood the window
            told = time.time()
            send({"id": r["id"], "stream": t if size < SHOW else "\n[...]\n" + t})
    code, full = p.wait(), fence.full()
    if timer:
        timer.cancel()
    if script:
        with contextlib.suppress(OSError):  # a program it left running may still read it
            os.remove(script)
    if not left:
        RUNNING.pop(r["id"], None)
        fence.close()
    return {"code": code, "out": "".join([*out, "\n[... cut ...]\n" if size > CAP else "", *late]), "timeout": bool(timed), "full": full, "left": bool(left)}


def stop(r):
    end = RUNNING.get(r["target"])
    if end:
        end()
    return {"stopped": bool(end)}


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
        for end in list(RUNNING.values()):
            end()
