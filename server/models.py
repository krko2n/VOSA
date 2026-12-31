"""Starts and stops llama-server processes. One main model at a time; a second slot only when it fits."""
import asyncio
import contextlib
import ctypes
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
from paths import CACHE, LOGS, MODELS_LLM

SAVED = CACHE / "slots"
HELD = SAVED / f"held-{os.getpid()}.bin"  # with its own number, so that a second VOSA does not touch the file of the first
SAVED.mkdir(parents=True, exist_ok=True)

PORTS = {k: p + 100 * int(os.environ.get("VOSA_TEST_SLOT") or 0) for k, p in {"main": 11710, "second": 11711, "checker": 11712}.items()}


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

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


class Manager:
    beside = False  # Jarvis is on: every model leaves room for the hearing

    def __init__(self, hw, emit=lambda *a: None):
        import psutil
        self.hw, self.emit = hw, emit
        self.models = catalog.load()
        self.held = None  # the file with the read state, while a model is loaded again with more memory
        for old in SAVED.glob("held-*.bin"):  # left behind when VOSA was ended while it held one
            n = old.stem[5:]
            if not n.isdigit() or int(n) == os.getpid() or not psutil.pid_exists(int(n)):
                with contextlib.suppress(OSError):
                    old.unlink()
        self.slots = {n: Slot(n) for n in PORTS}
        self.history = []  # (time, event, slot, model): the tests read the order of swaps from here
        self.http, self.freed = None, 0.0
        self.patience = 900  # seconds a model may load; a night job allows more
        self.beat = lambda slot, phase, **d: None  # signs of life, for the progress line and the stuck card

    async def session(self):
        if self.http is None or self.http.closed:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10))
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

    # ---------- the read instructions, kept on the SSD ----------
    def _kept(self, mid, system, tools):
        import hashlib
        import json
        m = self.models[mid]
        k = json.dumps([m["file"], m["size"], self.hw["build"], self.hw["vram_mb"], system, tools])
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
        for old in sorted(SAVED.glob("start-*.bin"), key=lambda p: -p.stat().st_mtime)[4:]:
            old.unlink(missing_ok=True)
        return ok

    async def hold(self, mid):
        """Before the same model is loaded again with more memory: all it has read so far goes to the SSD. Returns the file, or None when it is not worth it or does not fit."""
        s = self.slots["main"]
        if s.model != mid or s.state != "ready" or s.used_ctx < 4000:
            return None
        f = HELD
        try:
            need = s.used_ctx * max(self.models[mid]["kv_bytes_per_token"], 1) * 1.2 + 2 * 2**30  # with room to spare for what hybrid models keep beside it
            if shutil.disk_usage(SAVED).free < need:
                return None
            http = await self.session()
            async with http.post(s.url + "/slots/0?action=save", json={"filename": f.name}, timeout=aiohttp.ClientTimeout(total=120)) as r:
                if r.status == 200:
                    self.held = f
                    return f
                print("hold:", (await r.text())[:300], file=sys.stderr, flush=True)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            print("hold:", type(e).__name__, e, file=sys.stderr, flush=True)
        finally:
            if not self.held:  # also after Stop
                self.drop()
        return None

    def drop(self):
        """The held file has several GB and is of no use after the moment it was made for. While the engine still has it open Windows keeps it: then it goes when the engine ends."""
        self.held = None
        with contextlib.suppress(OSError):
            HELD.unlink()

    async def back(self, f):
        """Give the freshly loaded model what it had read before."""
        try:
            http = await self.session()
            async with http.post(self.slots["main"].url + "/slots/0?action=restore", json={"filename": f.name}, timeout=aiohttp.ClientTimeout(total=120)) as r:
                if r.status != 200:
                    print("back:", (await r.text())[:300], file=sys.stderr, flush=True)
                return r.status == 200
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            print("back:", type(e).__name__, e, file=sys.stderr, flush=True)
            return False

    async def ensure(self, mid, ctx, slot="main", gpu=True, tight=False, low=False):
        """Make sure this model is loaded with at least this context; returns its address."""
        if int(os.environ.get("VOSA_TEST_SLOT") or 0) and not os.environ.get("VOSA_BINS"):  # two test windows with models would fight over the card, the RAM and the ports
            raise LoadError("Only the first self-test window may load a model.")
        s = self.slots[slot]
        async with s.lock:
            try:
                return await self._ensure(s, mid, ctx, slot, gpu, tight, low)
            except asyncio.CancelledError:  # Stop while it loads: nobody waits for this model any more
                if s.state in ("loading", "stopping"):
                    await self._stop(s)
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
            if slot == "main" and not self.held:
                self.drop()  # Stop came while it was written
            return s.url
        await self._stop(s)
        m = self.models[mid]
        if who := await asyncio.to_thread(listens, s.port):  # it would answer in the place of the model
            raise LoadError(f"{m['name']} cannot start, because {who} uses its port {s.port}. Is VOSA open twice? Close that program and try again.")
        s.model, s.ctx, s.state, s.speed = mid, ctx, "loading", 0.0  # the speed of the model before says nothing about this one
        self.note("loading", slot, mid)
        self.beat(slot, "loading", model=mid)
        before = await self.settled() if gpu and self.hw["build"] != "cpu" else 0
        log = open(LOGS / "app" / f"llama-{slot}.log", "w", encoding="utf8", errors="replace")
        env = hwmod.build_env(self.hw["build"] if gpu else "cpu")
        t0 = time.time()
        s.proc = subprocess.Popen(self._args(s, m, ctx, gpu, tight, low), stdout=log, stderr=subprocess.STDOUT, env=env,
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
            mid, s.state = s.model, "stopping"  # before the wait: Stop may cut it off, and a program that is ending must not pass for ready
            if s.proc.poll() is None:
                s.proc.kill()
                await asyncio.to_thread(s.proc.wait)
            s.proc = s.model = None
            if s.name == "main" and not self.held:
                self.drop()
            self.freed = time.time()
            s.state, s.used_ctx = "empty", 0
            self.note("unloaded", s.name, mid)

    async def unload(self, slot="main"):
        s = self.slots[slot]
        async with s.lock:
            await self._stop(s)

    async def close(self):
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

    async def chat(self, slot, messages, tools=None, on_delta=None, level=None, prose=False, **opts):
        """One streamed completion. Returns text, thinking, tool calls and timings. prose: an ordinary conversation, not work on code."""
        s = self.slots[slot]
        m = self.models[s.model]
        body = {"messages": messages, "stream": True, "stream_options": {"include_usage": True}, "timings_per_token": False,
                "cache_prompt": True, "return_progress": True, **m["sampling"], **(await self.prose(m, messages, opts) if prose else {}), **{k: v for k, v in opts.items() if v is not None}}
        if tools:
            body["tools"] = tools
        if m["arch"] in EFFORT and "enable_thinking" in (body.get("chat_template_kwargs") or {}):  # these models know levels instead of on and off
            body["chat_template_kwargs"] = {**body["chat_template_kwargs"], "reasoning_effort": effort(m["arch"], level, body["chat_template_kwargs"]["enable_thinking"], body.get("thinking_budget_tokens"))}
        if m["arch"] == "gemma4" and (body.get("chat_template_kwargs") or {}).get("enable_thinking") is False:
            body["thinking_budget_tokens"] = 0  # this one often thinks all the same, and a short answer is then empty (28 Dec 2026)
        text, think, calls, t = [], [], {}, {}
        finish = loop = None
        import json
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
                    self.beat(slot, "reading", done=p["processed"], total=p["total"], cached=p.get("cache", 0))
                if d.get("timings"):
                    t = d["timings"]
                if d.get("usage"):
                    s.used_ctx = d["usage"].get("total_tokens", s.used_ctx)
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
        self.emit("model", self.status())
        return {"text": "".join(text), "think": "".join(think), "finish": finish, "loop": loop, "timings": t, "used": s.used_ctx,
                "calls": [calls[i] for i in sorted(calls)]}
