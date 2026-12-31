"""The server's side of the Low-integrity worker."""
import asyncio
import itertools
import json
import subprocess
import time
from pathlib import Path

from hw import NO_WINDOW
from paths import AI, LOGS, OUTPUT, PYTHON, ROOT, SCRATCH, SYSTEM_DRIVE, HOME, tool_env

HERE = Path(__file__).parent


def label_low(folder):
    """Let Low-integrity agents write in this SSD folder. Never used on the system drive or on whole program folders."""
    p = Path(folder).resolve()
    if p.drive.upper() == SYSTEM_DRIVE:
        raise PermissionError("Folders on the system drive are never opened to agents.")
    models = AI / "Models"
    if p == Path(p.anchor) or p == AI or p in (ROOT, models) or ROOT in p.parents and p != SCRATCH and HOME not in p.parents \
            or models in p.parents or (AI / "Ollama") in (p, *p.parents):
        raise PermissionError(f"{p} is not opened to agents.")
    p.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["icacls", str(p), "/setintegritylevel", "(OI)(CI)low", "/T", "/C", "/Q"],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    return r.returncode == 0


_own = asyncio.Lock()
_opened = False


async def open_own():
    """The folders where everything with low rights may write, opened once. Whoever starts such a program calls this first: on a fresh VOSA the browser or a plugin can come before the first command."""
    global _opened
    async with _own:  # several plugins start side by side
        if not _opened:
            _opened = all(await asyncio.gather(*(asyncio.to_thread(label_low, d) for d in (OUTPUT, SCRATCH, HOME / "low"))))


class Sandbox:
    def __init__(self, ids=None):
        """ids: this one works outside the sandbox, for a single command that the user allowed there; the numbers of the commands go on."""
        self.proc, self.low = None, ids is None
        self.ids = ids or itertools.count(1)
        self.outside = {}  # id of a command -> the Sandbox object that runs it at normal rights
        self.wait, self.streams = {}, {}
        self.lock = asyncio.Lock()
        self.on_end = lambda i: None  # a program that outlived its command has ended

    async def start(self):
        await open_own()
        self.proc = await asyncio.create_subprocess_exec(
            *([str(PYTHON), "-I", str(HERE / "lowrun.py")] if self.low else []), str(PYTHON), "-I", str(HERE / "worker.py"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(LOGS / "app" / "worker.log", "wb") if self.low else subprocess.DEVNULL,
            env=tool_env(), cwd=str(SCRATCH), creationflags=NO_WINDOW, limit=2**26)
        asyncio.create_task(self._read(self.proc))

    async def _read(self, proc):
        while line := await proc.stdout.readline():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "stream" in m:
                cb = self.streams.get(m["id"])
                if cb:
                    cb(m["stream"])
            elif "ended" in m:
                self.on_end(m["id"])
            elif m["id"] in self.wait:
                f = self.wait.pop(m["id"])
                if not f.done():  # whoever asked may have given up meanwhile
                    f.set_result(m)
        for f in self.wait.values():
            if not f.done():
                f.set_result({"ok": False, "error": "The sandbox worker stopped."})
        self.wait.clear()

    async def ready(self):
        """Start the worker if it does not run. Asked for when a job in Code begins: marking a big output folder takes seconds, and now they pass while the model is still reading."""
        async with self.lock:
            if self.proc is None or self.proc.returncode is not None:
                await self.start()

    async def call(self, op, on_stream=None, on_start=None, **args):
        if op == "stop" and args["target"] in self.outside:
            return await self.outside[args["target"]].call(op, **args)
        await self.ready()
        i = next(self.ids)
        fut = asyncio.get_running_loop().create_future()
        self.wait[i] = fut
        if on_stream:
            self.streams[i] = on_stream
        if on_start:
            on_start(i)
        self.proc.stdin.write((json.dumps({"id": i, "op": op, **args}) + "\n").encode())
        await self.proc.stdin.drain()
        try:
            return await fut
        except asyncio.CancelledError:  # nobody waits for this command any more, so it ends too
            if op == "command" and self.proc.returncode is None:
                self.proc.stdin.write((json.dumps({"id": next(self.ids), "op": "stop", "target": i}) + "\n").encode())
            raise
        finally:
            self.streams.pop(i, None)

    async def outside_command(self, reason, on_start=None, **args):
        """One command that the user allowed outside the sandbox. It has a worker of its own at normal rights, and Stop reaches it and what it leaves running like every other command."""
        self._log("command", reason, args)
        box, mine = Sandbox(self.ids), []

        def started(i):
            mine.append(i)
            self.outside[i] = box
            if on_start:
                on_start(i)

        def over():
            self.outside.pop(mine[0], None) if mine else None
            box.closing = asyncio.create_task(box.stop())

        def ended(i):
            over()
            self.on_end(i)
        box.on_end, r = ended, {}
        try:
            r = await box.call("command", on_start=started, **args)
            return r
        finally:
            if not r.get("left"):
                over()

    def _log(self, op, reason, args):
        with open(LOGS / "app" / "outside-sandbox.log", "a", encoding="utf8") as f:
            shown = {k: (v if len(str(v)) < 300 else str(v)[:300] + "...") for k, v in args.items() if not callable(v)}
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "op": op, "reason": reason, **shown}) + "\n")

    async def outside_once(self, op, reason, **args):
        """One action that the user allowed outside the sandbox. It runs alone at normal rights and is written to the log."""
        self._log(op, reason, args)
        p = await asyncio.create_subprocess_exec(str(PYTHON), "-I", str(HERE / "worker.py"), "--once", stdin=subprocess.PIPE,
                                                 stdout=subprocess.PIPE, env=tool_env(), creationflags=NO_WINDOW, limit=2**26)
        out, _ = await p.communicate((json.dumps({"id": 0, "op": op, **args}) + "\n").encode())
        return json.loads(out.decode("utf8").strip().splitlines()[-1])

    async def stop(self):
        for box in list(self.outside.values()):
            await box.stop()
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.proc.kill()
