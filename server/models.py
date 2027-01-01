"""Starts and stops llama-server processes. One main model at a time; a second slot only when it fits."""
import asyncio
import contextlib
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

import aiohttp

import catalog
import craft
import hw as hwmod
import letters
from lowrun import (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
                    JobObjectExtendedLimitInformation, kernel32)
from paths import CACHE, DATA, LOGS, MODELS_LLM

SAVED = CACHE / "slots"
SAVED.mkdir(parents=True, exist_ok=True)
MINE = hashlib.sha256(str(DATA).encode() if os.environ.get("VOSA_DATA") else b"").hexdigest()[:6]  # a second VOSA with other chats uses the same folder
PART = SAVED / f"part-{os.getpid()}.bin"  # a state while it is written
STATES = 8 * 2**30  # bytes that the read states of chats may take on the SSD, all together
SPARE = 5 * 2**30  # bytes that stay free beside them
REST = float(os.environ.get("VOSA_REST") or 180)  # seconds without the model until the chat it read last is saved

PORTS = {k: p + 100 * int(os.environ.get("VOSA_TEST_SLOT") or 0) for k, p in {"main": 11710, "second": 11711, "checker": 11712}.items()}


def _flush(f):
    """Out of the memory of Windows: a portable SSD that is pulled out too early would leave a file of the right size with holes, and the engine does not notice them."""
    with open(f, "r+b") as h:
        os.fsync(h.fileno())


def kill_job():
    """A Windows job: when VOSA ends for any reason, everything in it ends too."""
    job = kernel32.CreateJobObjectW(None, None)
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel32.SetInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info))
    return job


JOB = kill_job()


def adopt(proc):
    kernel32.AssignProcessToJobObject(JOB, int(proc._handle))


def listens(port):
    """The name of the program that already listens on this port, or None."""
    import psutil
    try:
        c = next((c for c in psutil.net_connections("tcp4") if c.status == "LISTEN" and c.laddr.port == port), None)
        return c and (psutil.Process(c.pid).name() if c.pid else "another program")
    except (psutil.Error, OSError):
        return None


class LoadError(Exception):
    pass


# arch: the words for little, normal and much thinking, from the model card
EFFORT = {"nemochonk": ("low", "high", "max")}


def effort(arch, level, on, most):
    """The word for these models. A chat's own level decides, whatever the limit of tokens is: the word stands at the top of the text, and when it changes in the middle of a job the model reads everything again."""
    low, mid, high = EFFORT[arch]
    return {"off": low, "low": low, "medium": mid, "high": high}.get(level) or (low if not on or most and most <= 1024 else mid if most else high)


def circle(s):
    """The length of the piece that a text repeats word for word at its end, else 0. Three rounds and 3,000 characters, so that tables and lists do not count."""
    s = s[-24000:]
    end = s[-60:]
    i = s.rfind(end, 0, -1) if len(s) >= 3000 else -1
    if i < 0:
        return 0
    n = len(s) - 60 - i
    rounds = max(3, -(-3000 // n))
    return n * (rounds // 3) if len(s) >= n * rounds and s.endswith(s[-n:] * rounds) else 0


class ModelGone(RuntimeError):
    """The model server ended in the middle of an answer."""


class TooLong(RuntimeError):
    """The request does not fit into the memory the model was loaded with."""

    def __init__(self, need):
        super().__init__(f"This needs {need:,} tokens, more than the model has room for.")
        self.need = need


class Slot:
    def __init__(self, name):
        self.name, self.port = name, PORTS[name]
        self.proc = self.model = self.ctx = None
        self.state, self.speed, self.used_ctx, self.loaded_at = "empty", 0.0, 0, 0
        self.lock = asyncio.Lock()
        self.pace, self.kind, self.busy = 0, "", 0  # tokens it reads in a second; model, program and options, as a short sum; requests that run
        self.clean()

    def clean(self):
        """A new engine has read nothing yet."""
        self.seen, self.last, self.holds, self.warm = set(), None, None, False  # chats it has read; (chat, request, tokens) read last; the chat whose text stands in the slot now; it knows some instructions

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


class Manager:
    sure = None  # the trial of the engine after the start (App.recheck)
    beside = False  # Jarvis is on: every model leaves room for the hearing

    def __init__(self, hw, emit=lambda *a: None):
        self.hw, self.emit = hw, emit
        self.models = catalog.load()
        self.gone, self.resting, self.writing = set(), None, False  # chats that were deleted; the wait before a chat is saved; a state is on its way to the SSD
        self.saved, self.sizes = {}, {}  # file -> tokens in it; model -> bytes a token took in its last saved state
        self.unsaid = set()  # texts of deleted facts: a request that holds one is not saved
        self.left = set()  # files that Windows would not let go
        self.sweep()
        self.slots = {n: Slot(n) for n in PORTS}
        self.history = []  # (time, event, slot, model): the tests read the order of swaps from here
        self.http, self.freed = None, 0.0
        self.patience = 900  # seconds a model may load; a night job allows more
        self.beat = lambda slot, phase, **d: None  # signs of life, for the progress line and the stuck card

    async def session(self):
        if self.http is None or self.http.closed:
            # A new connection for every request. The engine closes one that was quiet for some seconds; a request sent at that very moment came back as "disconnected",
            # and VOSA then ended and loaded again a model that was healthy.
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10), connector=aiohttp.TCPConnector(force_close=True, limit=0))
        return self.http

    def note(self, event, slot, model, mb=0):
        self.history.append({"t": time.time(), "event": event, "slot": slot, "model": model, "mb": mb})
        self.emit("model", self.status())

    def status(self):
        return {n: {"model": s.model, "name": self.models[s.model]["name"] if s.model in self.models else None,
                    "state": s.state, "ctx": s.ctx, "speed": round(s.speed, 1), "used_ctx": s.used_ctx}
                for n, s in self.slots.items()}

    def limits(self, mid):
        m = self.models[mid]
        import psutil
        s = self.slots["main"]
        used, _ = hwmod.gpu_memory() if self.hw["vram_mb"] and not s.proc else (0, 0)
        # a loaded model gives its memory back on reload, so count from the empty state
        free = self.hw["vram_mb"] - (1300 if s.proc else min(used, self.hw["vram_mb"] // 2))
        ram = psutil.virtual_memory().available // 2**20
        if s.proc:
            try:
                ram += psutil.Process(s.proc.pid).memory_info().rss // 2**20
            except psutil.Error:
                pass
        return catalog.context_limits(m, self.hw, max(free, 0), ram)

    def _speed(self, m, target):
        """The quickest way to run a model here, measured on 24 Dec 2026 with Qwen4 35B. The expert cache keeps the most used experts on the card and all of them in the RAM;
        without enough RAM the layers are split as before. Models with a layer for it guess the next two words ahead, which changes nothing in what they write."""
        import psutil
        big = self.hw["vram_mb"] >= 8000
        a, guess = ["-fa", "on", "--fit-target", str(target)], True
        if big and self.hw["build"].startswith("cuda") and m.get("expert_mb") and m["expert_mb"] + 5000 < psutil.virtual_memory().available // 2**20:
            a += ["--moe-cache-fit"]
            guess = m["expert_mb"] < 13500  # with bigger experts the guesses push useful ones out of the cache: 45 instead of 50 tokens/s
        else:
            a += ["--fit", "on", *(["-b", "2048", "-ub", "2048"] if big else [])]  # reads prompts 1.7 times faster; small cards need the memory for layers
        return a + (["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"] if big and guess and m.get("mtp") else [])

    def _args(self, slot, m, ctx, gpu, tight=False, low=False):
        a = [str(hwmod.exe(self.hw["build"] if gpu else "cpu")), "--host", "127.0.0.1", "--port", str(slot.port),
             "--jinja", "-np", "1", "--no-webui", "--metrics", "--slots", "--slot-save-path", str(SAVED), "-c", str(ctx), "-m", str(MODELS_LLM / m["file"])]
        if m["extra"] and self.hw["ram_mb"] >= 24000:
            a += ["--ple", str(MODELS_LLM / m["extra"])]
        if m["vision"] and slot.name != "checker":
            a += ["--mmproj", str(MODELS_LLM / m["vision"])]
            if m["arch"].startswith("qwen"):  # small pictures get at least so many tokens: 29 of 30 right instead of 24, and signs are no longer misspelt (24 Dec 2026)
                a += ["--image-min-tokens", "1024"]
        if gpu and self.hw["build"] != "cpu":
            target = 1900 if tight or self.beside else 900  # tight: room for hearing beside the talking model, also while Jarvis is on
            if self.hw["limited"]:  # leave everything above the pretended card size free
                target = max(900, hwmod.gpu_memory()[1] - self.hw["vram_mb"] + 900)
            if os.environ.get("VOSA_ENGINE_ARGS") and m["id"] == "qwen4-35b":  # the comparisons try other engine settings
                return a + os.environ["VOSA_ENGINE_ARGS"].split()
            a += self._speed(m, target)
        else:
            a += ["-ngl", "0", "-t", str(max(2, self.hw["cores"] // 2 if low else self.hw["cores"] - 1))]
        return a

    def _kind(self, m, args):
        """Model, program and options as a short sum: a saved state fits only the same ones. The size of the memory may differ, and the drive letter."""
        out = [m["file"]]
        for a in (args[0], *(MODELS_LLM / m[k] for k in ("file", "vision", "extra") if m[k])):
            try:
                st = os.stat(a)
                out += [st.st_size, int(st.st_mtime)]
            except OSError:
                out.append(0)
        i = args.index("-c")
        out += [a.replace(str(MODELS_LLM), "") for a in args[args.index("-np"):i] + args[i + 2:] if a != str(SAVED)]
        return hashlib.sha256(json.dumps(out).encode()).hexdigest()[:10]

    # ---------- the read instructions, kept on the SSD ----------
    def _kept(self, mid, system, tools):
        m = self.models[mid]
        k = json.dumps([m["file"], self.slots["main"].kind, system, tools])
        return "start-" + hashlib.sha256(k.encode()).hexdigest()[:20] + ".bin"

    async def recall(self, mid, system, tools):
        """Give a freshly loaded model the state it had after reading these instructions. Seconds instead of a minute; False when there is none."""
        f = SAVED / self._kept(mid, system, tools)
        if not f.exists():
            return False
        s = await self.session()
        async with s.post(self.slots["main"].url + "/slots/0?action=restore", json={"filename": f.name}) as r:
            if r.status != 200:
                print("recall:", (await r.text())[:300], file=sys.stderr, flush=True)
                f.unlink(missing_ok=True)
                return False
        os.utime(f)
        self.slots["main"].warm = True
        return True

    async def keep(self, mid, system, tools):
        """Read the instructions once and save the state. Old states make room."""
        f = SAVED / self._kept(mid, system, tools)
        await self.chat("main", [{"role": "system", "content": system}, {"role": "user", "content": "Hi"}], tools, max_tokens=1)
        s = await self.session()
        async with s.post(self.slots["main"].url + "/slots/0?action=save", json={"filename": f.name}) as r:
            ok = r.status == 200
            if not ok:
                print("keep:", (await r.text())[:300], file=sys.stderr, flush=True)
        if any(t in json.dumps(system) for t in self.unsaid):  # deleted while the model read it
            self._drop(f)
            ok = False
        for old in sorted(SAVED.glob("start-*.bin"), key=lambda p: -p.stat().st_mtime)[4:]:
            old.unlink(missing_ok=True)
        return ok

    # ---------- what a chat has read, kept on the SSD while the engine is away ----------
    # A chat of 60,000 tokens takes minutes to read. The engine forgets it when it ends: for a picture, another model, more memory, or because VOSA was closed.
    def _state(self, chat, head):
        """The file for this chat, this start of its text and exactly this engine."""
        s = self.slots["main"]
        return SAVED / f"chat-{MINE}-{chat}-{s.kind}-{hashlib.sha256(json.dumps(head).encode()).hexdigest()[:12]}.bin"

    def forget(self, chat):
        """A deleted chat: nothing of it stays on the SSD."""
        self.gone.add(chat)
        self.void(chat)
        for s in self.slots.values():
            s.seen.discard(chat)

    def void(self, chat):
        """The end of this chat was taken back or became a summary: what is on the SSD holds more than the chat does. Its next request can be saved again."""
        for s in self.slots.values():
            if s.last and s.last[0] == chat:
                s.last = None  # store() sees it too, when it is just writing
        for f in SAVED.glob(f"chat-{MINE}-{chat}-*.bin"):
            self._drop(f)
        self.sweep()

    def wipe(self, texts, known=()):
        """Facts were deleted or changed, and the saved states still know them. known: the facts there are now; what stands in one of them is no secret (added again, or only made longer)."""
        known = [json.dumps(t)[1:-1] for t in known]
        self.unsaid = {t for t in self.unsaid | {json.dumps(t)[1:-1] for t in texts} if not any(t in k for k in known)}
        if texts:
            for f in [*SAVED.glob(f"chat-{MINE}-*.bin"), *SAVED.glob("start-*.bin")]:
                self._drop(f)
            self.sweep()

    def _drop(self, f):
        self.saved.pop(f.name, None)
        self.left.discard(f)
        try:
            f.unlink(missing_ok=True)
        except OSError:  # Windows keeps a file that the engine has open: then it goes the next time, and is of no use until then
            self.left.add(f)
            with contextlib.suppress(OSError):
                os.truncate(f, 0)

    def sweep(self, chats=None):
        """Remove what nobody needs: states of deleted chats (chats: all that exist), the oldest ones above the limit, and pieces of a VOSA that ended while it wrote."""
        import psutil
        for f in list(self.left):
            if not (f == PART and self.writing):
                self._drop(f)
        for f in [*SAVED.glob("part-*.bin"), *SAVED.glob("held*.bin")]:
            n = f.stem.partition("-")[2]
            with contextlib.suppress(OSError):  # an hour: on another PC the number may belong to another program
                if not (f == PART and self.writing) and (f == PART or not n.isdigit() or not psutil.pid_exists(int(n)) or time.time() - f.stat().st_mtime > 3600):
                    self._drop(f)
        rows = []
        for f in SAVED.glob("chat-*.bin"):
            with contextlib.suppress(OSError):
                tag, chat, st = *f.name.split("-")[1:3], f.stat()
                if tag == MINE and (chat in self.gone or chats is not None and chat not in chats) or not st.st_size or time.time() - st.st_mtime > 14 * 86400:
                    self._drop(f)
                else:
                    rows.append((st.st_mtime, st.st_size, f))
        room = STATES
        for _, size, f in sorted(rows, reverse=True):
            room -= size
            if room < 0:
                self._drop(f)

    async def _slot(self, do, f, seconds=120):
        """Save or restore what stands in the slot. Returns the engine's numbers, or None."""
        try:
            http = await self.session()
            async with http.post(self.slots["main"].url + f"/slots/0?action={do}", json={"filename": f.name}, timeout=aiohttp.ClientTimeout(total=seconds)) as r:
                if r.status == 200:
                    return await r.json()
                print(do, f.name, (await r.text())[:300], file=sys.stderr, flush=True)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            print(do, f.name, type(e).__name__, e, file=sys.stderr, flush=True)
        return None

    async def _front(self, s):
        """Another request stands in the slot (a title, a safety check): the chat comes back from the RAM of the engine. False when the engine would have to read it."""
        chat, body, _ = s.last
        http = await self.session()
        async with http.post(s.url + "/v1/chat/completions", json={**body, "max_tokens": 1}, timeout=aiohttp.ClientTimeout(total=60)) as r:
            async for raw in r.content:
                if b'"prompt_progress"' in raw:
                    p = json.loads(raw.decode("utf8", "replace").strip()[5:])["prompt_progress"]
                    if p["total"] - p.get("cache", 0) > 4000:
                        return False  # leaving here ends the request
            if r.status == 200:
                s.holds = chat
        return r.status == 200

    def _secret(self, body):
        """Does this request still hold a fact that was deleted since?"""
        said = json.dumps(body["messages"]) if self.unsaid else ""
        return any(t in said for t in self.unsaid)

    async def store(self, least=0):
        """Save what the chat that used the main model last has read, when reading it again takes longer than writing and loading it. least: in a quiet moment, for at least so many seconds and when a quarter of it is new,
        so that a chat of 4 GB that grows all day is written about seven times and not at every pause: that would be up to 400 GB a day for the SSD. Nothing that goes wrong here may stop anybody."""
        s = self.slots["main"]
        if not s.last or s.busy or s.state != "ready" or s.proc is None or s.proc.poll() is not None or self.writing:
            return
        chat, body, used = s.last
        secret = lambda: chat in self.gone or not s.last or s.last[1] is not body or self._secret(body)
        try:
            free = shutil.disk_usage(SAVED).free
        except OSError:  # somebody deleted the folder: the engine must end all the same
            return
        size = used * (self.sizes.get(s.model) or self.models[s.model]["kv_bytes_per_token"] * 1.2)
        f = self._state(chat, [body["messages"][0], body.get("tools")])
        have = self.saved.get(f.name, 0) if f.exists() else 0
        if used < 4000 or (used - have) / (s.pace or 400) < max(least, 3 + 2 * size / 400e6) or least and used - have < used / 4 or size > STATES or secret() or free < size + SPARE:
            return
        self.writing = True
        try:
            if s.holds != chat and not await self._front(s):
                return
            r = await self._slot("save", PART)
            if r and not secret():  # the chat may be deleted meanwhile, or a fact in it
                for old in SAVED.glob("-".join(f.name.split("-")[:4]) + "-*.bin"):
                    if old != f:
                        self._drop(old)  # its start is another one now
                await asyncio.to_thread(_flush, PART)
                if secret():
                    return
                os.replace(PART, f)
                self.saved[f.name] = r.get("n_saved") or used
                self.sizes[s.model] = f.stat().st_size / max(self.saved[f.name], 1)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError) as e:
            print("store:", type(e).__name__, e, file=sys.stderr, flush=True)
        finally:
            self.writing = False
            self.sweep()

    async def _wake(self, s, chat, head):
        """Before a chat's first request to a new engine: what it had read before comes from the SSD, else at least the instructions. Returns the file that was used."""
        f = self._state(chat, head)
        if f.exists():
            if s.holds:  # restoring writes over what stands in the slot; another request moves it to the RAM of the engine first
                http = await self.session()
                async with http.post(s.url + "/v1/chat/completions", json={"messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1}, timeout=aiohttp.ClientTimeout(total=60)) as r:
                    await r.read()
            s.holds = None
            r = await self._slot("restore", f)
            if r:
                self.saved[f.name] = r.get("n_restored") or 0
                s.warm = True
                with contextlib.suppress(OSError):
                    os.utime(f)
                return f
            self._drop(f)
            s.warm = False
        if not s.warm:
            await self.recall(s.model, head[0]["content"], head[1])
        return None

    async def _rest(self):
        """VOSA is closed without a warning, so a long chat is saved when the model has nothing to do for a while. Only when that spares the next start a real wait, because each time some GB are written."""
        await asyncio.sleep(REST)
        s = self.slots["main"]
        async with s.lock:
            await self.store(least=20)

    def _stir(self, quiet=False):
        """The wait for a quiet moment starts again, or ends."""
        if self.resting and not self.writing:
            self.resting.cancel()
        self.resting = asyncio.create_task(self._rest()) if quiet else None

    async def ensure(self, mid, ctx, slot="main", gpu=True, tight=False, low=False):
        """Make sure this model is loaded with at least this context; returns its address."""
        if int(os.environ.get("VOSA_TEST_SLOT") or 0) and not os.environ.get("VOSA_BINS"):  # two test windows with models would fight over the card, the RAM and the ports
            raise LoadError("Only the first self-test window may load a model.")
        if self.sure and not self.sure.done():  # right after the start: which engine works here is still being tried
            await asyncio.wait([self.sure])
        s = self.slots[slot]
        async with s.lock:
            try:
                return await self._ensure(s, mid, ctx, slot, gpu, tight, low)
            except asyncio.CancelledError:  # Stop while it loads: nobody waits for this model any more
                if s.state in ("loading", "stopping"):
                    try:
                        await self._stop(s)
                    finally:  # also when Stop is pressed twice
                        s.state, s.model = "empty", None
                        self.emit("model", self.status())
                raise
            except OSError as e:  # its program is gone or not allowed to run, or its log cannot be written: "Loading" must not stay for ever
                with contextlib.suppress(OSError):
                    await self._stop(s)
                s.state, s.model, s.proc = "empty", None, None
                self.note("failed", slot, mid)
                exe = hwmod.exe(self.hw["build"] if gpu else "cpu")
                raise LoadError(f"The program that runs the models could not start ({e.strerror or e}). " + ("" if exe.exists() else f"{exe} is missing. ") +
                                "An antivirus may have taken it away or may block it: allow the VOSA folder there and put the file back. A full SSD can be the reason too.") from e

    async def _ensure(self, s, mid, ctx, slot, gpu, tight, low):
        if s.proc and s.proc.poll() is None and s.model == mid and s.state == "ready" and s.ctx == ctx:
            return s.url
        await self._stop(s)
        m = self.models[mid]
        if who := await asyncio.to_thread(listens, s.port):  # it would answer in the place of the model
            raise LoadError(f"{m['name']} cannot start, because {who} uses its port {s.port}. Is VOSA open twice? Close that program and try again.")
        s.model, s.ctx, s.state, s.speed = mid, ctx, "loading", 0.0  # the speed of the model before says nothing about this one
        self.note("loading", slot, mid)
        self.beat(slot, "loading", model=mid)
        args = self._args(s, m, ctx, gpu, tight, low)
        s.kind = self._kind(m, args)
        before = await self.settled() if gpu and self.hw["build"] != "cpu" else 0
        log = open(LOGS / "app" / f"llama-{slot}.log", "w", encoding="utf8", errors="replace")
        env = hwmod.build_env(self.hw["build"] if gpu else "cpu")
        t0 = time.time()
        s.proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=env,
                                  stdin=subprocess.DEVNULL, creationflags=hwmod.NO_WINDOW | (0x4000 if low else 0))  # below normal priority
        adopt(s.proc)
        log.close()
        http = await self.session()
        while True:
            if s.proc.poll() is not None:
                tail = (LOGS / "app" / f"llama-{slot}.log").read_text("utf8", "replace")[-1500:]
                s.state, s.proc, s.model = "empty", None, None
                self.note("failed", slot, mid)
                raise LoadError(f"{m['name']} did not start with a context of {ctx}.\n{tail}")
            try:
                async with http.get(s.url + "/health", timeout=aiohttp.ClientTimeout(total=3)) as r:
                    if r.status == 200:
                        break
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass
            if time.time() - t0 > self.patience:
                await self._stop(s)
                raise LoadError(f"{m['name']} took more than {self.patience // 60} minutes to load.")
            await asyncio.sleep(0.1)
        s.state, s.loaded_at, s.used_ctx = "ready", time.time(), 0
        after = (await asyncio.to_thread(hwmod.gpu_memory))[0] if before else 0
        print(f"{slot}: {mid} loaded in {time.time() - t0:.0f} s, graphics memory {before} MB before, {after} MB after", file=sys.stderr, flush=True)
        self.note("loaded", slot, mid, after - before)
        self.beat(slot, "loaded", model=mid, seconds=time.time() - t0)
        return s.url

    async def settled(self):
        """Used graphics memory in MB, once it no longer falls. After a program ends, Windows gives it back in pieces, and the engine fits a model into what is free at that moment."""
        used, same = (await asyncio.to_thread(hwmod.gpu_memory))[0], 0
        for _ in range(60 if time.time() - self.freed < 20 else 0):
            await asyncio.sleep(0.2)
            now = (await asyncio.to_thread(hwmod.gpu_memory))[0]
            same = same + 1 if now >= used - 16 else 0
            used = now
            if same >= 3:
                break
        return used

    async def lines(self, r, slot, proc):
        try:
            async for raw in r.content:
                yield raw
        except (aiohttp.ClientError, OSError) as e:
            raise await self._gone(slot, proc, e) from e

    async def _gone(self, slot, proc, e):
        """The connection broke. Windows calls the program alive for a moment longer; one that stays without answering is ended."""
        print(f"{slot}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        for _ in range(50):
            if proc is None or proc.poll() is not None:
                break
            await asyncio.sleep(0.1)
        else:
            proc.kill()
            await asyncio.to_thread(proc.wait)
            return ModelGone("It no longer answered.")
        return ModelGone(self.reason(slot, proc))

    def reason(self, slot, proc):
        """Why the model server ended, in words, from the end of its log."""
        if proc is None or proc.poll() is None:
            return "It is not running."
        try:
            tail = (LOGS / "app" / f"llama-{slot}.log").read_text("utf8", "replace")[-6000:].lower()
        except OSError:
            tail = ""
        if re.search(r"out of memory|failed to allocate|unable to allocate|bad_alloc|erroroutofdevicememory", tail):
            return "It ran out of memory."
        if "cuda error" in tail or "device lost" in tail:
            return "The graphics card reported an error."
        return f"The program ended by itself (code {proc.returncode})."

    async def _stop(self, s):
        if s.proc:
            if s.name == "main":
                await self.store()
            s.clean()
            mid, s.state = s.model, "stopping"  # before the wait: Stop may cut it off, and a program that is ending must not pass for ready
            if s.proc.poll() is None:
                s.proc.kill()
                await asyncio.to_thread(s.proc.wait)
            s.proc = s.model = None
            if self.left:
                self.sweep()  # nobody has them open any more
            self.freed = time.time()
            s.state, s.used_ctx = "empty", 0
            self.note("unloaded", s.name, mid)

    async def unload(self, slot="main"):
        s = self.slots[slot]
        async with s.lock:
            await self._stop(s)

    async def close(self):
        self._stir()
        for n in self.slots:
            await self.unload(n)
        if self.http:
            await self.http.close()

    async def prose(self, m, messages, opts):
        """What makes ordinary answers cleaner: the maker's values for answers without thinking, and no letters of other scripts."""
        out = dict(catalog.QUICK) if m["sampling"] == catalog.QWEN and not (opts.get("chat_template_kwargs") or {}).get("enable_thinking", True) else {}
        if craft.on("letters") and letters.plain(messages):
            try:
                out["logit_bias"] = [[i, False] for i in await asyncio.to_thread(letters.off, {"id": m["id"], "path": MODELS_LLM / m["file"]})]
            except (OSError, ValueError, KeyError):  # a file that is built in another way: then without it
                pass
        return out

    async def chat(self, slot, messages, tools=None, on_delta=None, level=None, prose=False, owner=None, **opts):
        """One streamed completion. Returns text, thinking, tool calls and timings. prose: an ordinary conversation, not work on code. owner: the chat whose own text this is, not a question beside it."""
        s = self.slots[slot]
        m = self.models[s.model]
        body = {"messages": list(messages), "stream": True, "stream_options": {"include_usage": True}, "timings_per_token": False,
                "cache_prompt": True, "return_progress": True, **m["sampling"], **(await self.prose(m, messages, opts) if prose else {}), **{k: v for k, v in opts.items() if v is not None}}
        if tools:
            body["tools"] = tools
        if m["arch"] in EFFORT and "enable_thinking" in (body.get("chat_template_kwargs") or {}):  # these models know levels instead of on and off
            body["chat_template_kwargs"] = {**body["chat_template_kwargs"], "reasoning_effort": effort(m["arch"], level, body["chat_template_kwargs"]["enable_thinking"], body.get("thinking_budget_tokens"))}
        if m["arch"] == "gemma4" and (body.get("chat_template_kwargs") or {}).get("enable_thinking") is False:
            body["thinking_budget_tokens"] = 0  # this one often thinks all the same, and a short answer is then empty (28 Dec 2026)
        if slot != "main":
            return await self._write(slot, body, on_delta)
        while self.writing:  # a state goes to the SSD: this request would change what is written
            await asyncio.sleep(0.02)
        self._stir()
        s.busy += 1
        woken = None
        try:
            self.beat(slot, "reading")
            if owner and owner not in s.seen:
                woken = await self._wake(s, owner, [messages[0], body.get("tools")])
            s.holds = owner
            if owner:
                s.seen.add(owner)
                before = s.last[2] if s.last and s.last[0] == owner and not self._secret(s.last[1]) else self.saved.get(woken.name, 0) if woken else 0  # what it surely has, when Stop comes before the first sign. A slot that still holds a deleted fact has nothing
                s.last, s.warm = (owner, body, before), True
            return await self._write(slot, body, on_delta)
        except ModelGone:
            if woken:  # perhaps because of it: not a second time
                self._drop(woken)
            raise
        finally:
            s.busy -= 1
            if s.last and not s.busy and s.proc:
                self._stir(True)

    async def _write(self, slot, body, on_delta):
        s = self.slots[slot]

        def read(n):
            if s.last and s.last[1] is body:
                s.last = (s.last[0], body, n)
        text, think, calls, t = [], [], {}, {}
        finish = loop = None
        http, n, proc = await self.session(), 0, s.proc
        self.beat(slot, "reading")
        try:
            r = await http.post(s.url + "/v1/chat/completions", json=body)
        except (aiohttp.ClientError, OSError) as e:
            raise await self._gone(slot, proc, e) from e
        async with r:
            if r.status != 200:
                said = await r.text()
                try:
                    e = json.loads(said)["error"]
                    if e.get("type") == "exceed_context_size_error":
                        raise TooLong(e.get("n_prompt_tokens") or 0)
                    said = e.get("message") or said
                except (ValueError, KeyError, TypeError, AttributeError):  # not the usual form: then as it came
                    pass
                raise RuntimeError(f"The model server answered {r.status}: {said[:600]}")
            async for raw in self.lines(r, slot, proc):
                line = raw.decode("utf8", "replace").strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                d = json.loads(line[5:])
                if d.get("error"):
                    raise RuntimeError(str(d["error"])[:600])
                if d.get("prompt_progress"):
                    p = d["prompt_progress"]
                    read(p["processed"])
                    self.beat(slot, "reading", done=p["processed"], total=p["total"], cached=p.get("cache", 0))
                if d.get("timings"):
                    t = d["timings"]
                if d.get("usage"):
                    s.used_ctx = d["usage"].get("total_tokens", s.used_ctx)
                    read(s.used_ctx)
                for c in d.get("choices", []):
                    finish = c.get("finish_reason") or finish
                    delta = c.get("delta") or {}
                    if delta.get("reasoning_content") or delta.get("content") or delta.get("tool_calls"):
                        n += 1
                        self.beat(slot, "writing", n=n, tool=next((x["name"] for x in reversed(calls.values())), None) or next(((x.get("function") or {}).get("name") for x in delta.get("tool_calls") or []), None),
                                  thinking=bool(delta.get("reasoning_content")))
                    if delta.get("reasoning_content"):
                        think.append(delta["reasoning_content"])
                        if on_delta:
                            await on_delta("think", delta["reasoning_content"])
                    if delta.get("content"):
                        text.append(delta["content"])
                        if on_delta:
                            await on_delta("text", delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        x = calls.setdefault(tc["index"], {"id": "", "name": "", "arguments": ""})
                        x["id"] = tc.get("id") or x["id"]
                        fn = tc.get("function") or {}
                        x["name"] += fn.get("name") or ""
                        x["arguments"] += fn.get("arguments") or ""
                if n % 50 == 49:
                    loop = next((k for k, s2 in (("call", next(reversed(calls.values()), {}).get("arguments", "")), ("text", "".join(text)), ("think", "".join(think))) if circle(s2)), None)
                    if loop:  # it would go on until the context is full
                        r.close()
                        break
        if loop:
            finish = "loop"
            if loop == "text":
                text = ["".join(text)[:-2 * circle("".join(text))].rstrip()]  # one round of it stays
        if finish is None and proc and proc.poll() is not None:
            raise ModelGone(self.reason(slot, proc))
        self.beat(slot, "between")
        if t.get("predicted_per_second"):
            s.speed = t["predicted_per_second"]
        if t.get("prompt_n", 0) >= 500 and t.get("prompt_per_second"):
            s.pace = t["prompt_per_second"]
        self.emit("model", self.status())
        return {"text": "".join(text), "think": "".join(think), "finish": finish, "loop": loop, "timings": t, "used": s.used_ctx,
                "calls": [calls[i] for i in sorted(calls)]}
