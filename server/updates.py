"""Newer versions of what VOSA is made of: the engine that runs the models, the models, and the global prompt (prompt.py). Looked up once a day, installed with one click, taken back when a test fails.
Only version lists are fetched; nothing about this PC or its user is sent."""
import asyncio
import base64
import calendar
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import aiohttp
from aiohttp import web

import catalog
import getmodel
import hw as hwmod
import idle
import prompt
from paths import BIN, DATA, MODELS_LLM, ROOT

GITHUB = os.environ.get("VOSA_GITHUB") or "https://api.github.com"
HUB = os.environ.get("VOSA_HUB") or "https://huggingface.co"
FAKE = bool(os.environ.get("VOSA_GITHUB"))
BINS = Path(os.environ.get("VOSA_BINS") or BIN)  # the self-test has its own folder with a small stand-in
STORE = Path(os.environ.get("VOSA_BINS") or ROOT) / "cache" / "updates"
ENGINE = {"llama-cuda13": r"^llama-b\d+-bin-win-cuda-13[\d.]*-x64\.zip$", "llama-cuda12": r"^llama-b\d+-bin-win-cuda-12[\d.]*-x64\.zip$", "llama-vulkan": r"^llama-b\d+-bin-win-vulkan-x64\.zip$",
          "llama-cpu": r"^llama-b\d+-bin-win-cpu-x64\.zip$", "cudart13": r"^cudart-llama-bin-win-cuda-13[\d.]*-x64\.zip$", "cudart12": r"^cudart-llama-bin-win-cuda-12[\d.]*-x64\.zip$"}
DAY = 86400
KEEP = DAY  # how long the replaced engine stays
RIPE = 0 if FAKE else 3 * DAY  # a build that is a few days old has met other people's PCs first
ORIGINS = Path(os.environ.get("VOSA_ORIGINS") or Path(__file__).with_name("origins.json"))
UA = {"User-Agent": "update-check"}
RULES = os.environ.get("VOSA_PROMPT_REPO") or "krko2n/VOSA"  # where a newer global prompt is looked for: only this file, on the main branch


def build_of(folder):
    """The number of the installed engine build, or 0."""
    f = BINS / folder / "llama-server.exe"
    if not f.exists():
        return 0
    try:
        r = subprocess.run([str(f), "--version"], capture_output=True, text=True, errors="replace", timeout=60, creationflags=hwmod.NO_WINDOW, env=hwmod.build_env(next((b for b, d in hwmod.BUILDS.items() if d[0] == folder), "cpu")))
        said = r.stdout + r.stderr
        m = re.search(r"\bbuild:? (\d+)", said) or re.search(r"version: (\d{4,})", said)
        return int(m[1]) if m else 0
    except (OSError, subprocess.TimeoutExpired):
        return 0


def at_three(now=None):
    """The next 3:00 at night."""
    now = now or time.time()
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 3, 0, 0, 0, 0, -1))
    return at if at > now else time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, 3, 0, 0, 0, 0, -1))


class Updates:
    def __init__(self, app):
        self.app, self.db, self.job, self.task, self.build = app, app.db, None, None, None

    @property
    def s(self):
        return {"auto": True, "last": 0, "new": True, "found": [], "hidden": {}, "plan": None, "hashes": {}, "result": None, **(self.db.get("updates") or {})}

    def put(self, **k):
        self.db.set("updates", {**self.s, **k})
        self.app.emit("updates", self.shown())

    def shown(self):
        s, now = self.s, time.time()
        found = [{k: f[k] for k in ("id", "kind", "name", "from", "to", "size", "text")} for f in s["found"]]
        return {"found": found, "card": [f["id"] for f in found if s["hidden"].get(f["id"] + f["to"], 0) < now], "auto": s["auto"], "new": s["new"], "last": s["last"], "plan": s["plan"], "job": self.job,
                "result": s["result"], "old": self.old(), "build": self.build, "prompt": {"version": prompt.version(), "back": prompt.can_go_back()}}

    def old(self):
        f = BINS / ".old" / "version.json"
        try:
            return json.loads(f.read_text("utf8"))["build"] if f.exists() else None
        except (OSError, ValueError, KeyError):
            return None

    # ---------- what is new ----------
    async def look(self):
        if self.build is None:
            self.build = await asyncio.to_thread(build_of, "llama-cuda13")
        found, wrong = [], []
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40), headers=UA) as http:
            for part in (self.engine, self.models, self.rules, *([self.fresh] if self.s["new"] else [])):
                try:
                    found += await part(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, OSError, TypeError, AttributeError) as e:  # also an answer of another shape than expected: the daily look must never end for good
                    wrong.append(f"{part.__name__}: {type(e).__name__}")
        if len([w for w in wrong if not w.startswith("rules:")]) < 2:  # the prompt is one small file: when only it could not be read, what the others found still counts
            self.put(found=[f for f in found if not self.stale(f)], last=time.time())  # an install may have finished while the lists were fetched
            p = self.s["plan"]
            if p and not any(f["id"] in p["ids"] for f in self.s["found"]):  # what was planned is not offered any more
                self.put(plan=None)
        return wrong

    @staticmethod
    def age(release):
        return time.time() - calendar.timegm(time.strptime(release["published_at"], "%Y-%m-%dT%H:%M:%SZ"))

    async def engine(self, http):
        rs = []
        for page in range(1, 6):  # there are up to 20 builds a day, and the first few days do not count
            async with http.get(f"{GITHUB}/repos/ggml-org/llama.cpp/releases?per_page=100&page={page}") as r:
                if r.status != 200:
                    raise ValueError(f"GitHub answered {r.status}")
                more = await r.json(content_type=None)
            rs += more
            if len(more) < 100 or self.age(more[-1]) > RIPE + DAY:
                break
        for x in rs:  # newest first
            n = re.fullmatch(r"b(\d+)", x["tag_name"])
            if not n or int(n[1]) <= self.build:
                continue
            if self.age(x) < RIPE:
                continue
            files = []
            for folder, pattern in ENGINE.items():
                a = next((a for a in x["assets"] if re.match(pattern, a["name"]) and re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or "")), None)
                if a:
                    files.append({"folder": folder, "name": a["name"], "url": a["browser_download_url"], "size": a["size"], "sha256": a["digest"][7:]})
            if len(files) == len(ENGINE):
                return [{"id": "engine", "kind": "engine", "name": "Model engine (llama.cpp)", "from": f"build {self.build}", "to": f"build {n[1]}", "build": int(n[1]), "size": sum(f["size"] for f in files), "files": files,
                         "text": "Runs all models. New builds bring speed, fixes and support for new models."}]
        return []

    async def models(self, http):
        """The same file name with another content on its page is a new version of that model."""
        origins, out, hashes = json.loads(ORIGINS.read_text("utf8")), [], self.s["hashes"]
        for mid, o in origins.items():
            m = self.app.models.models.get(mid)
            if not m:
                continue
            async with http.get(f"{HUB}/api/models/{o['repo']}/tree/main?recursive=true") as r:
                if r.status != 200:
                    continue  # the page is gone: nothing newer
                now = {f["path"]: f for f in await r.json(content_type=None) if (f.get("lfs") or {}).get("oid")}
            files = []
            for name, f in o["files"].items():
                n, have = now.get(f["path"]), hashes.get(f"{mid}/{name}") or f["sha256"]
                if n and n["lfs"]["oid"] != have and re.fullmatch(r"[0-9a-f]{64}", n["lfs"]["oid"]):
                    files.append({"name": name, "url": f"{HUB}/{o['repo']}/resolve/main/{f['path']}", "size": n["size"], "sha256": n["lfs"]["oid"]})
            if files:
                out.append({"id": mid, "kind": "model", "name": m["name"], "from": "your version", "to": files[0]["sha256"][:8], "size": sum(f["size"] for f in files), "files": files,
                            "text": "Its maker has published a corrected file. The old file is replaced once the new one has answered a question."})
        return out

    async def rules(self, http):
        """A global prompt with a higher version number. It is small, so its text comes with the look and is checked here; nothing is downloaded later."""
        async with http.get(f"{GITHUB}/repos/{RULES}/contents/server/global-prompt.md?ref=main") as r:
            if r.status != 200:
                return []  # no such file: nothing newer
            d = await r.json(content_type=None)
        if not isinstance(d, dict) or not isinstance(d.get("content"), str):
            raise ValueError("GitHub did not answer with the file")
        text = base64.b64decode(d["content"]).decode("utf8").removeprefix("\ufeff").replace("\r\n", "\n")
        head, parts = prompt.check(text)
        if head["version"] <= prompt.version():
            return []
        was = prompt.load()
        new = [line for s in prompt.LIMIT for line in prompt.sent(head, parts, s) if line not in prompt.sent(*was, s)]  # per section: a rule that moves to another place counts as new there
        gone = [line for s in prompt.LIMIT for line in prompt.sent(*was, s) if line not in prompt.sent(head, parts, s)]
        told = "".join(f"\n{title}\n" + "\n".join("- " + line for line in lines) for title, lines in (("New or changed:", new), ("Taken out:", gone)) if lines) + "\n" if new or gone else " The rules themselves stay as they are."
        # every rule that comes or goes in full: nothing may be installed that he could not read first
        return [{"id": "prompt", "kind": "prompt", "name": "Global prompt", "from": f"version {prompt.version()}", "to": f"version {head['version']}", "size": len(text.encode()), "files": [], "body": text,
                 "sum": hashlib.sha256(text.encode()).hexdigest()[:16], "text": f"The rules every chat starts with.{told} You can go back in Settings."}]

    @staticmethod
    def stale(f):
        """An offered global prompt that is not newer than the one in use any more."""
        n = re.search(r"\d+$", f.get("to") or "")
        return f["kind"] == "prompt" and (not n or int(n[0]) <= prompt.version())

    def seen(self, ids, plan):
        """The ids without a global prompt that is another text than the one he planned: that one is not installed unseen, its card asks again."""
        same = any(f["id"] == "prompt" and f.get("sum") == plan.get("rules") for f in self.s["found"])
        return [i for i in ids if i != "prompt" or same]

    async def fresh(self, http):
        """At most one model that is new, much used, known to the engine that is installed, and fits this PC. From one careful maker of GGUF files."""
        q = "author=unsloth&filter=gguf&sort=trendingScore&direction=-1&limit=20" + "".join(f"&expand[]={x}" for x in ("gguf", "createdAt", "downloads", "pipeline_tag", "tags"))
        async with http.get(f"{HUB}/api/models?{q}") as r:
            if r.status != 200:
                raise ValueError(f"the list answered {r.status}")
            top = await r.json(content_type=None)
        dll = BINS / "llama-cuda13" / "llama.dll"
        knows = await asyncio.to_thread(dll.read_bytes) if dll.exists() else b""
        plain = lambda s: re.sub(r"[^a-z0-9.]", "", s.lower())
        mine = " ".join(plain(m["file"]) for m in self.app.models.models.values())
        room = (self.app.hw["ram_mb"] + self.app.hw["vram_mb"]) * 2**20 * .8
        for x in top:
            name, arch = x["id"].split("/")[-1].removesuffix("-GGUF"), (x.get("gguf") or {}).get("architecture") or ""
            old = time.time() - calendar.timegm(time.strptime(x["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))
            if old > 45 * DAY or (x.get("downloads") or 0) < 100_000 or x.get("pipeline_tag") not in (None, "text-generation", "image-text-to-text") or plain(name) in mine:
                continue
            if not re.fullmatch(r"[\w.\-]+", name) or not arch or arch.encode() + b"\0" not in knows:
                continue
            async with http.get(f"{HUB}/api/models/{x['id']}/tree/main?recursive=true") as r:
                tree = [f for f in await r.json(content_type=None) if f["path"].endswith(".gguf") and re.fullmatch(r"[0-9a-f]{64}", (f.get("lfs") or {}).get("oid") or "")] if r.status == 200 else []
            for kind in ("UD-Q4_K_XL", "Q4_K_M", "UD-Q3_K_XL", "UD-Q2_K_XL", "UD-IQ2_XXS"):
                parts = [f for f in tree if re.search(rf"-{kind}(-\d{{5}}-of-\d{{5}})?\.gguf$", f["path"])]
                size = sum(f["size"] for f in parts)
                if not parts or size > room or size + 20e9 > shutil.disk_usage(getmodel.TARGET).free:
                    continue
                eyes = next((f for k in (r"mmproj.*[-_.]f16\.gguf", r"mmproj.*bf16\.gguf") for f in tree if re.fullmatch(k, f["path"].lower())), None)
                files = [{"name": f["path"].split("/")[-1], "url": f"{HUB}/{x['id']}/resolve/main/{f['path']}", "size": f["size"], "sha256": f["lfs"]["oid"]} for f in parts + ([eyes] if eyes else [])]
                lic = next((t[8:] for t in x.get("tags") or [] if t.startswith("license:")), "")
                return [{"id": "new-" + name, "kind": "new", "name": name, "from": "new model", "to": kind, "folder": f"{name}-{kind}", "size": sum(f["size"] for f in files), "files": files,
                         "text": f"Much used right now: {x['downloads'] / 1e6:.1f} million downloads. It fits this PC{', and reads images' if eyes else ''}. "
                                 f"{'License: ' + lic + '. ' if lic not in ('', 'other') else 'It has a license of its own, see its page. '}Auto does not use it by itself; you pick it under the message box."}]
        return []

    # ---------- doing it ----------
    def undo(self):
        """VOSA was closed in the middle of the test of a new version: at the next start the one before, which is known to work, takes its place again."""
        u = self.db.get("updates.undo")
        if not u:
            return
        try:
            if u == "engine":
                if any((BINS / ".old" / n).exists() for n in ENGINE):
                    self.swap_back()
            else:
                for here, keep in u:
                    if (MODELS_LLM / keep).exists():
                        (MODELS_LLM / keep).replace(MODELS_LLM / here)
                self.app.models.models = catalog.load()
            self.db.set("updates", {**self.s, "result": {"time": time.time(), "done": [], "bad": ["VOSA was closed before the new version had passed its test."]}})
        except OSError as e:
            print("undo:", repr(e), file=sys.stderr)
        self.db.set("updates.undo", None)

    def step(self, text, part=None):
        self.job.update(text=text, part=part)
        self.app.emit("updates", self.shown())

    def replaced(self):
        """An update replaces: the engine of before stays only for a day, in case the new one turns out bad, and then its 2 GB are free again. Downloads that nothing needs any more go too."""
        f = BINS / ".old" / "version.json"
        if gone := f.exists() and time.time() - f.stat().st_mtime > KEEP:
            shutil.rmtree(BINS / ".old", ignore_errors=True)
        wanted = {x["id"] for x in self.s["found"]}
        for d in STORE.glob("*-*"):
            if d.is_dir() and d.name.rsplit("-", 1)[0] not in wanted:
                shutil.rmtree(d, ignore_errors=True)
        return gone

    async def run(self, ids):
        todo = [f for f in self.s["found"] if f["id"] in ids]
        done, bad = [], []
        try:
            await asyncio.to_thread(self.copy_db)
            for u in todo:
                self.job["name"] = u["name"]
                try:
                    self.step("Connecting")
                    folder = None if u["kind"] == "prompt" else await self.fetch(u)
                    if self.app.agent.gpu.locked():
                        self.step("Waiting until the answer is finished")
                    async with self.app.agent.alone():  # waits until no answer is running, and holds new ones back
                        await {"engine": self.put_engine, "model": self.put_model, "new": self.put_new, "prompt": self.put_prompt}[u["kind"]](u, folder)
                    done.append(u)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    print("update:", u["id"], repr(e), file=sys.stderr)
                    bad.append(f"{u['name']}: {e}")
        finally:
            self.job = None
            ids = {u["id"] for u in done}
            self.put(plan=None, found=[f for f in self.s["found"] if f["id"] not in ids and not self.stale(f)],
                     result={"time": time.time(), "done": [f"{u['name']}, {u['to']}" if u["kind"] in ("engine", "prompt") else u["name"] for u in done], "bad": bad} if done or bad else None)
        for u in done:
            for x in STORE.glob(u["id"] + "-*"):
                shutil.rmtree(x, ignore_errors=True)

    def copy_db(self):
        a, b = sqlite3.connect(DATA / "vosa.db"), sqlite3.connect(DATA / "before-update.db")
        try:
            a.backup(b)
        finally:
            a.close()
            b.close()

    async def fetch(self, u):
        """Into a folder of its own; goes on where it stopped; only files with the published SHA-256 get further."""
        d = STORE / f"{u['id']}-{hashlib.sha256(''.join(f['sha256'] for f in u['files']).encode()).hexdigest()[:12]}"  # some files have the same name in every version
        for x in STORE.glob(u["id"] + "-*"):
            if x != d:
                shutil.rmtree(x, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
        if u["size"] * (3 if u["kind"] == "engine" else 1) + 2 * 2**30 > shutil.disk_usage(d).free:
            raise ValueError("there is not enough free space on the SSD")
        got, told, fresh, t0 = 0, 0, 0, time.time()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_read=90), headers=UA) as http:
            for f in u["files"]:
                to, h = d / Path(f["name"]).name, hashlib.sha256()
                have = to.stat().st_size if to.exists() else 0
                if have > f["size"]:
                    to.unlink()
                    have = 0
                if have:
                    self.step("Checking what is already here", (got + have) / u["size"])
                    await asyncio.to_thread(lambda: [h.update(c) for c in iter(lambda s=open(to, "rb"): s.read(2**22), b"")])
                got += have
                if have < f["size"]:
                    async with http.get(f["url"], headers={"Range": f"bytes={have}-"} if have else {}) as r:
                        if r.status not in (200, 206):
                            raise ValueError(f"the download answered {r.status}")
                        if have and r.status == 200:
                            h, got, have = hashlib.sha256(), got - have, 0
                        with open(to, "ab" if have else "wb") as out:
                            async for c in r.content.iter_chunked(2**20):
                                await asyncio.to_thread(out.write, c)
                                h.update(c)
                                got += len(c)
                                fresh += len(c)
                                if time.time() - told > .5:
                                    told = time.time()
                                    left = (u["size"] - got) / max(1, fresh / max(.1, told - t0)) / 60
                                    self.step(f"Downloading, {got / 1e9:.1f} of {u['size'] / 1e9:.1f} GB" + (f", {left:.0f} min left" if left >= 1.5 else ", 1 min left" if left > .5 else "") * (told - t0 > 3), got / u["size"])
                if h.hexdigest() != f["sha256"]:
                    to.unlink()
                    raise ValueError(f"{to.name} does not match its published SHA-256, so it was deleted")
        return d

    async def ask(self, mid):
        """One question that every model can answer, on the engine that is in place now."""
        m = self.app.models
        await m.ensure(mid, 8192)
        r = await m.chat("main", [{"role": "user", "content": "What is the capital of France? One word."}], None, temperature=0, max_tokens=400, chat_template_kwargs={"enable_thinking": False})
        if "paris" not in (r["text"] + r["think"]).lower():
            raise ValueError(f"it answered a simple question with: {r['text'][:80]!r}")

    async def put_engine(self, u, d):
        new, old = BINS / ".new", BINS / ".old"
        self.step("Unpacking")
        await asyncio.to_thread(self.unpack, u, d, new)
        self.step("Testing the new version beside the old one")
        for name in ("llama-cpu", "llama-cuda13"):
            n = await asyncio.to_thread(build_of, f".new/{name}")
            if n != u["build"]:
                raise ValueError(f"the new version does not start ({name})")
        main = self.app.models.slots["main"]
        was = (main.model, main.ctx) if main.model else None
        for s in list(self.app.models.slots):
            await self.app.models.unload(s)
        names = list(ENGINE)
        shutil.rmtree(old, ignore_errors=True)
        old.mkdir()
        moved = []
        self.db.set("updates.undo", "engine")
        try:
            for n in names:
                if (BINS / n).exists():
                    (BINS / n).rename(old / n)
                    moved.append(n)
                (new / n).rename(BINS / n)
            (old / "version.json").write_text(json.dumps({"build": self.build}), "utf8")
            self.step("Asking a model a question with the new version")
            small = min(self.app.models.models.values(), key=lambda m: m["size"])["id"]
            await self.ask(small)
            if was:
                self.step("Loading your model again")
                await self.app.models.ensure(*was)
        except BaseException as e:
            for s in list(self.app.models.slots):
                await self.app.models.unload(s)
            self.swap_back(moved)
            if was and not isinstance(e, asyncio.CancelledError):
                await self.app.models.ensure(*was)
            raise ValueError(f"the new version did not pass its test, the old one is back ({e})") from e
        finally:
            self.db.set("updates.undo", None)
            shutil.rmtree(new, ignore_errors=True)
        self.build = u["build"]

    def swap_back(self, names=None):
        """The version before takes its place again."""
        old, now = BINS / ".old", BINS / ".failed"
        shutil.rmtree(now, ignore_errors=True)
        now.mkdir()
        for n in names if names is not None else [n for n in ENGINE if (old / n).exists()]:
            if (BINS / n).exists():
                (BINS / n).rename(now / n)
            (old / n).rename(BINS / n)
        shutil.rmtree(now, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)

    @staticmethod
    def unpack(u, d, new):
        shutil.rmtree(new, ignore_errors=True)
        for f in u["files"]:
            to = new / f["folder"]
            to.mkdir(parents=True)
            with zipfile.ZipFile(d / f["name"]) as z:
                for i in z.infolist():
                    p = (to / i.filename).resolve()
                    if not p.is_relative_to(to.resolve()):
                        raise ValueError("the archive tries to write outside of its folder")
                z.extractall(to)
            inner = list(to.iterdir())
            if len(inner) == 1 and inner[0].is_dir():  # some archives have one folder at the top
                for x in list(inner[0].iterdir()):
                    x.rename(to / x.name)
                inner[0].rmdir()

    async def put_model(self, u, d):
        m = self.app.models.models[u["id"]]
        folder = (MODELS_LLM / m["file"]).parent
        for s in list(self.app.models.slots):
            await self.app.models.unload(s)
        moved = []
        try:
            for f in u["files"]:
                here = next((p for p in (folder / f["name"], *(MODELS_LLM / x for x in (m["vision"], m["extra"]) if x and Path(x).name == f["name"])) if p.exists()), folder / f["name"])
                keep = here.with_name(here.name + ".old")
                self.db.set("updates.undo", [[os.path.relpath(p, MODELS_LLM) for p in x] for x in (*moved, (here, keep))])
                if here.exists():
                    here.rename(keep)
                moved.append((here, keep))
                shutil.move(str(d / f["name"]), str(here))
            self.app.models.models = catalog.load()
            self.step("Asking the new version a question")
            await self.ask(u["id"])
        except BaseException as e:
            for s in list(self.app.models.slots):
                await self.app.models.unload(s)
            for here, keep in moved:
                here.unlink(missing_ok=True)
                if keep.exists():
                    keep.rename(here)
            self.app.models.models = catalog.load()
            self.db.set("updates.undo", None)
            raise ValueError(f"the new file did not pass its test, the old one is back ({e})") from e
        self.db.set("updates.undo", None)
        for _, keep in moved:
            keep.unlink(missing_ok=True)
        self.db.set("updates", {**self.s, "hashes": {**self.s["hashes"], **{f"{u['id']}/{f['name']}": f["sha256"] for f in u["files"]}}})

    async def put_prompt(self, u, _):
        await asyncio.to_thread(prompt.install, u["body"])  # checked once more there; the next message of every chat reads the new rules

    async def put_new(self, u, d):
        to = getmodel.TARGET / u["folder"]
        if to.exists():
            raise ValueError("it is already on this SSD")
        to.mkdir(parents=True)
        main = self.app.models.slots["main"]
        was = (main.model, main.ctx) if main.model else None
        try:
            for f in u["files"]:
                shutil.move(str(d / f["name"]), str(to / f["name"]))
            self.app.models.models = catalog.load()
            self.step("Asking the new model a question")
            await self.ask(u["folder"].lower())
        except BaseException as e:
            await self.app.models.unload()
            shutil.rmtree(to, ignore_errors=True)
            self.app.models.models = catalog.load()
            raise ValueError(f"the new model did not pass its test and was removed again ({e})") from e
        finally:
            self.app.emit("models", list(self.app.models.models.values()))
            if was:
                await self.app.models.ensure(*was)

    # ---------- once a day, and at 3:00 ----------
    def start(self, ids):
        if self.task and not self.task.done():
            raise ValueError("An update is already running.")
        first = next((f for f in self.s["found"] if f["id"] in ids), None)
        if not first:
            return
        self.job = {"text": "Getting ready", "part": None, "name": first["name"]}  # said at once: the answer to the click already shows it
        self.put(result=None)
        self.task = asyncio.create_task(self.run(ids))

    @staticmethod
    def free():
        return (BINS / "free.txt").exists() if FAKE else idle.look()[0]

    async def clock(self):
        while True:
            await asyncio.sleep(1 if FAKE else 60)
            if not self.job and await asyncio.to_thread(self.replaced):
                self.app.emit("updates", self.shown())
            s = self.s
            busy = self.task and not self.task.done()
            if s["auto"] and time.time() - s["last"] > DAY and not busy:
                if await self.look() and time.time() - self.s["last"] > DAY:
                    await asyncio.sleep(3600)  # no connection: try again later
            p = s["plan"]
            if p and time.time() >= p["at"] and not busy:
                if time.time() - p["at"] > 3 * 3600:  # VOSA was closed at 3:00
                    self.put(plan={**p, "at": at_three(), "missed": True})
                elif not self.app.agent.tasks and await asyncio.to_thread(self.free):
                    ids = self.seen(p["ids"], p)
                    if any(f["id"] in ids for f in self.s["found"]):
                        self.start(ids)
                    else:
                        self.put(plan=None)
                elif time.time() - p["at"] > 2.5 * 3600:
                    self.put(plan={**p, "at": at_three(), "missed": True})
                else:
                    await asyncio.sleep(0 if FAKE else 1740)  # somebody is still here: half an hour later

    async def post(self, req):
        d = await req.json()
        do, ids = d["do"], d.get("ids") or self.shown()["card"]  # without a choice: what the card offers, not what he put off or took back
        if do == "look":
            wrong = await self.look()
            return web.json_response({**self.shown(), "wrong": wrong})
        have = {f["id"] for f in self.s["found"]}
        if do == "now":
            p = self.s["plan"]
            if d.get("plan") and p:  # "Update now" on the planned card starts the plan, with the same care as the night does; when nothing of it is left, the card of the newer version asks again
                ids = self.seen(p["ids"], p)
                if not any(i in have for i in ids):
                    self.put(plan=None)
            self.start(ids)
        elif do == "schedule":
            ids = [i for i in ids if i in have]
            if ids:
                self.put(plan={"ids": ids, "at": at_three(), "rules": next((f.get("sum") for f in self.s["found"] if f["id"] == "prompt" and "prompt" in ids), None)})  # the version of the global prompt whose rules he saw
        elif do == "unplan":
            self.put(plan=None)
        elif do == "later":  # quiet for a week, or until there is something newer
            self.put(plan=None, hidden={**self.s["hidden"], **{f["id"] + f["to"]: time.time() + (365 if f["kind"] == "new" else 7) * DAY for f in self.s["found"] if f["id"] in ids}})
        elif do == "seen":
            self.put(result=None)
        elif do == "auto":
            self.put(auto=bool(d["on"]))
        elif do == "new":
            self.put(new=bool(d["on"]), found=[f for f in self.s["found"] if d["on"] or f["kind"] != "new"])
        elif do == "back":
            if not self.old() or self.task and not self.task.done():
                raise ValueError("There is no older version to go back to.")
            async with self.app.agent.alone():
                build = self.old()
                for s in list(self.app.models.slots):
                    await self.app.models.unload(s)
                await asyncio.to_thread(self.swap_back)
                self.build = build
            self.put(found=[f for f in self.s["found"] if f["id"] != "engine"])
        elif do == "prompt_back":
            if self.task and not self.task.done():
                raise ValueError("An update is running. Go back when it is done.")
            if not prompt.can_go_back():
                raise ValueError("There is no older global prompt to go back to.")
            was = prompt.version()
            async with self.app.agent.alone():
                await asyncio.to_thread(prompt.back)
            plan = self.s["plan"] and {**self.s["plan"], "ids": [i for i in self.s["plan"]["ids"] if i != "prompt"]}
            self.put(plan=plan if plan and plan["ids"] else None, found=[f for f in self.s["found"] if f["id"] != "prompt"], hidden={**self.s["hidden"], f"promptversion {was}": time.time() + 30 * DAY})  # the version he took back is not offered again at once
        return web.json_response(self.shown())


def install(app):
    u = app.updates = Updates(app)
    u.undo()
    app.web.router.add_get("/api/updates", lambda r: _shown(u))
    app.web.router.add_post("/api/updates", u.post)

    async def start(_):
        if FAKE or not os.environ.get("VOSA_TEST"):  # a self-test never looks at the real internet
            app.update_clock = asyncio.create_task(u.clock())

    async def stop(_):
        for t in (getattr(app, "update_clock", None), u.task):
            if t:
                t.cancel()
    app.web.on_startup.append(start)
    app.web.on_cleanup.append(stop)


async def _shown(u):
    return web.json_response(u.shown())
