"""VOSA's app server. Only on 127.0.0.1, and only for a caller that knows the token of this start."""
import asyncio
import ctypes
import importlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from aiohttp import WSMsgType, web

import catalog
import diffs
import guard
import hw as hwmod
import letter
import me
import memory as mem
import readers
import rescue
import router
from agent import Agent, at_rest, no_room, slug
from db import DB
from models import LoadError, Manager
from paths import DATA, OUTPUT, ROOT, UI
from sandbox import Sandbox, label_low

PORT = int(os.environ.get("VOSA_PORT") or 11700)
TOKEN = os.environ.pop("VOSA_TOKEN", "") or secrets.token_urlsafe(32)
DRAFT = {"id": "", "mode": "chat", "folder": None, "perm": None, "project": None, "extra": {}}  # what a new chat looks like
FEATURES = ("pulse", "rewind", "inbox", "project", "learn", "safety", "parts", "chessgame", "browser", "websearch", "generate", "voice", "call", "skills", "importer", "compare", "understand", "getmodel", "canvas", "studio", "vault", "connectors", "desktop", "scene", "updates", "jarvis")  # each has install(app) and adds its own routes, tools and prompt lines
SHOWN, SHOWN_LINES, SHOWN_FILES = 400_000, 1500, 100  # letters of a file in the window, lines of one file in the review, files whose lines are sent (MOST in panes.js)
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
AUDIO = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".opus"}
VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi"}


def file_kind(name):
    e = Path(name).suffix.lower()
    return "image" if e in IMAGE else "audio" if e in AUDIO else "video" if e in VIDEO else "file"


def _careful(f):
    """A part that cannot start, for example because its program is missing or an antivirus holds it, must not keep the window closed."""
    async def start(app):
        try:
            await f(app)
        except Exception:
            import traceback
            traceback.print_exc()
    return start


class App:
    def __init__(self):
        self.sockets, self.port = set(), PORT
        self.reviewing = asyncio.Lock()
        self.watchers = []  # (kind, data): parts of the server that want to know what the page is told
        self.db = DB()
        me.load(self.db)
        self.hw = hwmod.detect()
        self.models = Manager(self.hw, self.emit)
        self.sandbox = Sandbox()
        self.comparing = asyncio.Lock()
        self.agent = Agent(self.db, self.models, self.sandbox, self.emit)
        self.web = web.Application(middlewares=[self.gate], client_max_size=2**31)
        self.routes()
        for name in FEATURES:
            importlib.import_module(name).install(self)
        self.web.on_startup[1:] = [_careful(f) for f in self.web.on_startup[1:]]  # the first one is VOSA itself
        try:
            self.agent.moved = letter.follow(self.db)
        except Exception as e:  # never a reason not to open; the next start tries it again
            print("letter:", type(e).__name__, e, flush=True)
        rescue.remember(self.db.c)
        self.interrupted()

    def interrupted(self):
        """Answers that were running when VOSA ended: say so, instead of a step that turns forever and a question nobody waits for."""
        for c in self.db.q("select id from chats where state in ('working','needs you')"):
            m = next((m for m in reversed(self.db.messages(c["id"], llm=True)) if m["role"] == "assistant"), None)
            if m and not any(b.get("closed") for b in m["blocks"]):
                blocks = at_rest(m["blocks"])
                if not any(b["type"] == "night" for b in blocks):  # the report of a night job says it already
                    blocks += [{"id": uuid.uuid4().hex[:8], "type": "note", "closed": True, "text": "VOSA was closed before this answer was complete. What was done until then is kept; write 'continue' to go on."}]
                self.db.save_message(m["id"], m["text"], blocks, m["llm"], m["meta"])
        self.db.x("update chats set state='done' where state in ('working','needs you')")

    # ---------- events ----------
    def emit(self, kind, data):
        if kind == "chat" and data is None:  # deleted in the meantime
            return
        msg = json.dumps({"type": kind, "data": data})
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # called from a worker thread
            if self.sockets:  # before the start there is neither a window nor a loop, and an error here would keep VOSA closed
                self.loop.call_soon_threadsafe(self._spread, msg)
        else:
            self._spread(msg)
            for f in self.watchers:
                f(kind, data)

    def _spread(self, msg):
        for ws in list(self.sockets):
            if not ws.closed:
                self.loop.create_task(self._send(ws, msg))

    async def _send(self, ws, msg):
        try:
            await ws.send_str(msg)
        except (ConnectionError, RuntimeError):
            self.sockets.discard(ws)

    # ---------- door ----------
    @web.middleware
    async def gate(self, req, handler):
        if req.host.split(":")[0] not in ("127.0.0.1", "localhost"):  # a web page cannot reach VOSA under another name
            return web.Response(status=403)
        if req.path not in ("/open", "/oauth", "/ui/enter.html", "/ui/enter.js"):  # /oauth checks the state of the sign-in it belongs to
            sent = req.cookies.get("vosa") or req.headers.get("X-Vosa", "")
            if not secrets.compare_digest(sent.encode(), TOKEN.encode()):
                return web.Response(status=403, text="Open VOSA with VOSA.exe.")
            origin = req.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
                return web.Response(status=403)
        try:
            r = await handler(req)
        except web.HTTPException:
            raise
        except (KeyError, ValueError, RuntimeError, LoadError, OSError) as e:
            return web.json_response({"error": str(e) or type(e).__name__}, status=400)
        except sqlite3.DatabaseError as e:
            print("database:", e, file=sys.stderr, flush=True)
            return web.json_response({"error": no_room(e)}, status=503)
        except Exception as e:  # a bug: say what it was instead of a bare "500"
            import traceback
            traceback.print_exc()
            return web.json_response({"error": f"{type(e).__name__}: {e}"}, status=500)
        if req.path == "/":
            r.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self' blob:; "
                f"frame-src 'self' http://127.0.0.1:* http://localhost:* http://preview.localhost:*; connect-src 'self' ws://127.0.0.1:{PORT} ws://localhost:{PORT}; object-src 'none'; frame-ancestors 'none'")
        r.headers["Cache-Control"] = "no-store"
        return r

    async def open(self, req):
        """The window hands over the token once in a POST body; after that the cookie carries it."""
        given = (await req.post()).get("token", "")
        if not secrets.compare_digest(str(given).encode(), TOKEN.encode()):
            return web.Response(status=403)
        r = web.HTTPSeeOther("/")
        r.set_cookie("vosa", TOKEN, httponly=True, samesite="Strict")
        return r

    # ---------- routes ----------
    def routes(self):
        a = self.web.router
        a.add_post("/open", self.open)
        a.add_get("/", lambda r: _file(UI / "index.html"))
        a.add_get("/ws", self.ws)
        for name in ("state", "chats", "chat", "messages", "search", "settings", "memory", "changes", "tree", "file", "raw", "projects",
                     "limits", "library", "media", "about"):
            a.add_get(f"/api/{name}", getattr(self, "get_" + name))
        for name in ("chat", "send", "stop", "answer", "branch", "worktree", "settings", "memory", "review", "upload", "project", "compact", "load",
                     "unload", "feedback", "reveal", "delete_chat", "context", "edit_file", "terminal", "terminal_stop", "draft"):
            a.add_post(f"/api/{name}", getattr(self, "post_" + name))
        if os.environ.get("VOSA_TEST"):  # this door does not exist outside the self-tests
            a.add_post("/api/test_script", self.post_test_script)
            a.add_get("/api/test_history", lambda r: _answer(self.models.history))
            a.add_get("/api/test_prompt", self.get_test_prompt)
        a.add_static("/ui", UI)
        self.web.on_startup.insert(0, self.startup)
        self.web.on_cleanup.append(self.cleanup)

    async def startup(self, _):
        self.loop = asyncio.get_running_loop()
        for d in (ROOT / "temp").glob("tmp*"):  # the voice library leaves a copy of its DLL behind at every start
            if d.is_dir() and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
        self.ticker = asyncio.create_task(self.tick())
        self.sure = self.models.sure = asyncio.create_task(self.recheck())
        self.models.sweep({c["id"] for c in self.db.q("select id from chats")})
        mem.shrink(self.agent)
        self.agent.recovery = asyncio.create_task(asyncio.to_thread(self.agent.recover))
        self.copying = asyncio.create_task(rescue.weekly(lambda: not self.agent.tasks and not self.agent.gpu.locked(), lambda: self.db.get("copies") is not False))

        if self.db.get("preload") is not False and (not os.environ.get("VOSA_TEST") or os.environ.get("VOSA_PRELOAD")):
            self.early = asyncio.create_task(self.preload())

    async def recheck(self):
        """The window did not wait for the trial of the engine. No model loads until it is done, so a first question waits for it as it always did."""
        async with self.agent.gpu:
            try:
                if await asyncio.to_thread(hwmod.recheck, self.hw):
                    print("another engine build works now:", self.hw["build"], file=sys.stderr)
                    self.emit("hw", self.hw)  # the window has already shown the other one
            except Exception as e:
                print("recheck:", type(e).__name__, e, file=sys.stderr)

    async def preload(self):
        """Load the everyday model while the user is still reading the home screen; the first words then come without the load."""
        await asyncio.sleep(1.5)
        await asyncio.wait([self.sure])  # not gather: Load and Unload end this preparation, and the trial of the engine would end with it
        if getattr(self, "plug", None):  # the tools of the plugins belong to the instructions: read without them, they would be read again at the first question
            await asyncio.wait({self.plug}, timeout=10)
        mid = next((m for m in ((catalog.here(self.models.models, "qwen4-35b"), catalog.here(self.models.models, "ornith-9b")) if self.hw["ram_mb"] >= 24000 and not self.jarvis.cfg()["on"] else (catalog.here(self.models.models, "ornith-9b"),)) if m in self.models.models), None)
        used, total = await asyncio.to_thread(hwmod.gpu_memory)
        if mid and not self.agent.tasks and not self.agent.gpu.locked() and self.models.slots["main"].proc is None and (not total or used < total // 2):  # another program may need the card
            async with self.agent.gpu:
                try:
                    await self.models.ensure(mid, self.agent.default_ctx(mid))
                    tools = self.agent.offers(DRAFT)
                    if not await self.models.recall(mid, self.agent.system(DRAFT), tools):  # else the instructions are read now, not at the first question
                        await self.models.keep(mid, self.agent.system(DRAFT), tools)
                    # a few words of practice bring the often used parts of the model from the SSD into memory
                    await self.models.chat("main", [{"role": "system", "content": self.agent.system(DRAFT)}, {"role": "user", "content": "Name 3 rivers and 3 towns."}], tools, max_tokens=60)
                except (LoadError, RuntimeError, OSError) as e:
                    print("preload:", e, file=sys.stderr)

    async def cleanup(self, _):
        self.ticker.cancel()
        self.sure.cancel()
        self.copying.cancel()
        if getattr(self, "early", None):
            self.early.cancel()
        for t in list(self.agent.tasks.values()):
            t.cancel()
        await self.models.close()
        await self.sandbox.stop()

    async def tick(self):
        while True:
            if self.sockets:
                self.emit("memory_use", await asyncio.to_thread(hwmod.memory, self.hw))
            await asyncio.sleep(3)

    async def ws(self, req):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(req)
        self.sockets.add(ws)
        try:
            async for m in ws:
                if m.type == WSMsgType.ERROR:
                    break
        finally:
            self.sockets.discard(ws)
            if os.environ.get("VOSA_LAST_WINDOW") and not self.sockets:
                self.loop.call_later(5, self.alone)
        return ws

    def alone(self):
        """In the Edge window there is nobody else to notice that the window was closed."""
        if not self.sockets:
            import signal
            signal.raise_signal(signal.SIGINT)

    # ---------- reading ----------
    async def get_state(self, req):
        return _json({"hw": self.hw, "memory": await asyncio.to_thread(hwmod.memory, self.hw), "models": list(self.models.models.values()), "damaged": catalog.damaged, "ctxFor": self.db.get(f"ctx_for.{self.hw['computer']}") or {},
                      "slots": self.models.status(), "busy": self.agent.gpu.locked(), "chats": self.db.q("select * from chats order by updated desc limit 400"),
                      "projects": self.db.q("select * from projects order by name"), "switches": self.agent.switches(),
                      "output": str(OUTPUT), "root": str(ROOT), "layout": self.db.get("layout") or {}, "speeds": self.db.get(f"speeds.{self.hw['computer']}") or {}, "visual": self.db.get("visual") or "rich",
                      "perm": {m: self.agent.start_mode(m) for m in ("chat", "code")},
                      "locked": not self.vault.open, "auto": {m: router.usual(self.agent, m) for m in ("chat", "code")}, "ctx": self.agent.default_ctx(router.usual(self.agent, "chat")) if self.models.models else 32768, "test": bool(os.environ.get("VOSA_TEST")), "cueSet": self.db.get("cues") or {}, "drafts": self.db.get("drafts") or [], "notes": self.db.one("select count(*) n from memory")["n"], "user": me.name})

    async def get_chats(self, req):
        return _json(self.db.q("select * from chats order by updated desc limit 400"))

    async def get_chat(self, req):
        return _json(self.db.chat(req.query["id"]))

    async def get_messages(self, req):
        rows, turn = self.db.messages(req.query["chat"]), self.agent.turns.get(req.query["chat"])
        for m in rows:
            if turn and m["id"] == turn.mid:  # the answer that is being written: as it is now, not as it was last saved
                m["blocks"], m["meta"] = turn.blocks, turn.meta
            else:
                m["blocks"] = at_rest(m["blocks"])
        return _json(rows)

    async def get_search(self, req):
        return _json(self.db.search(req.query["q"]))

    async def get_settings(self, req):
        return _json(self.db.settings())

    async def get_memory(self, req):
        used = sum(len(r["text"]) + 3 for r in self.db.q("select text from memory where scope='global'"))
        return _json({"items": self.db.q("select m.*, c.title from memory m left join chats c on c.id=m.chat order by pinned desc, m.created desc"),
                      "used": used // 4, "cap": mem.cap_chars(self.agent) // 4})

    async def get_changes(self, req):
        async with self.comparing:  # one after the other: an older answer that comes last would show a review that is no longer true
            return _json(await asyncio.to_thread(self._changes, req.query["chat"]))  # long files take a moment to compare, and the window asks after every change

    def _changes(self, chat):
        out, room = [], 10 * SHOWN_LINES
        rows = self.db.q("select * from changes where chat=? and status='open' order by created", chat)
        if len(rows) > SHOWN_FILES:  # an unpacked archive: what was there before and is different now comes first
            rows.sort(key=lambda c: c["before"] is None)
        for i, c in enumerate(rows):
            if c["before"] is None or c["after"] is None:
                add, rem = len((c["after"] or "").splitlines()), len((c["before"] or "").splitlines())
            else:
                add, rem = diffs.counts(c["before"], c["after"])
            parts = diffs.hunks(c["before"], c["after"]) if i < SHOWN_FILES else []
            left = min(SHOWN_LINES, max(room, 5))
            for k in parts:  # thousands of lines at once would freeze the window; nobody reads them there
                k["more"], k["lines"] = max(0, len(k["lines"]) - left), k["lines"][:left]
                left -= len(k["lines"])
                room -= len(k["lines"])
            out.append({"id": c["id"], "rev": _rev(c["after"]), "path": c["path"], "add": add, "rem": rem, "new": c["before"] is None, "gone": c["after"] is None,
                        "hunks": parts})
        return out

    async def get_tree(self, req):
        chat = self.db.chat(req.query["chat"])
        if not chat or not chat["folder"] or not os.path.isdir(chat["folder"]):
            return _json({"folder": chat and chat["folder"], "files": [], "branch": None})
        files = await asyncio.to_thread(self.agent._list_files, chat["folder"], {}, chat["folder"])
        git = Path(chat["folder"]) / ".git"
        if git.is_file():  # a worktree: the file names the real place
            git = Path(chat["folder"]) / git.read_text("utf8").split("gitdir:")[-1].strip()
            if guard.far(git, chat["folder"]):  # a project from the web must not lead to another computer
                git = Path(chat["folder"])
        head = git / "HEAD"
        branch = head.read_text().strip().split("refs/heads/")[-1] if head.is_file() else None
        marks = {c["path"]: "new" if c["before"] is None else "M" for c in self.db.q("select path,before from changes where chat=? and status='open'", chat["id"])}
        return _json({"folder": chat["folder"], "running": len(self.agent.background.get(chat["id"], [])), "beside": chat["id"] in self.agent.beside, "branch": branch, "marks": marks, "files": [] if files == "(empty)" else files.split("\n")})

    def visible(self, path):
        """Files the window may show: the SSD's Output and data, project folders and folders of chats."""
        p = guard.norm(path)
        roots = [str(OUTPUT), str(DATA / "uploads")] + [r["folder"] for r in self.db.q("select folder from chats where folder is not null union "
                                                                         "select folder from projects where folder is not null")]
        if not any(guard.inside(p, r) for r in roots) or guard.secret(p.name):
            raise ValueError("VOSA does not show files from there.")
        return p

    async def get_file(self, req):
        p = self.visible(req.query["path"])
        if file_kind(p.name) != "file":
            return _json({"path": str(p), "name": p.name, "kind": file_kind(p.name), "text": None})
        return _json({"path": str(p), "name": p.name, "kind": "file", "text": readers.as_text(p)[:SHOWN], "locked": await asyncio.to_thread(_locked, p, p.read_bytes())})

    async def get_raw(self, req):
        r = web.FileResponse(self.visible(req.query["path"]))
        r.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; media-src 'self'"
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r

    async def get_projects(self, req):
        out = self.db.q("select * from projects order by name")
        for p in out:
            p["files"] = [r["path"] for r in self.db.q("select path from project_files where project=?", p["id"])]
        return _json(out)

    async def get_limits(self, req):
        return _json(await asyncio.to_thread(self.models.limits, req.query["model"]))

    async def get_library(self, req):
        return _json(self.db.q("select * from library order by created desc limit 300"))

    async def get_media(self, req):
        return _json(getattr(self, "generators", []))

    async def get_about(self, req):
        """The facts behind the small "i" at every model, with the speed that was measured on this very PC."""
        f = json.loads((ROOT / "server/about.json").read_text("utf8"))
        names, speeds = {g["id"]: g["model"] for g in getattr(self, "generators", [])}, self.db.get(f"speeds.{self.models.hw['computer']}") or {}
        for k, x in f.items():
            x["name"], x["here"] = names.get(k) or {"hearing": "Whisper turbo", "speaking": "Kokoro and Piper"}.get(k), speeds.get(k)
        return _json(f)

    def there(self, cid):
        """The chat, or a clear word when it was deleted, for example in another window."""
        c = self.db.chat(cid)
        if not c:
            raise ValueError("This chat is not there any more.")
        return c

    # ---------- changing ----------
    async def post_chat(self, req):
        d = await req.json()
        allowed = {"title", "mode", "project", "folder", "model", "perm", "thinking", "ctx"}
        if d.get("id"):
            self.there(d["id"])
        if "persona" in d and d.get("id"):
            c = self.db.chat(d["id"])
            self.db.set_chat(d["id"], extra={**c["extra"], "persona": d["persona"]})
        f = {k: v for k, v in d.items() if k in allowed}
        if f.get("perm") and f["perm"] not in guard.MODES:
            raise ValueError("Unknown permission mode.")
        if f.get("model") and f["model"] != "auto" and f["model"] not in self.models.models:
            raise ValueError("That model is not on this SSD.")
        if f.get("project") and not self.db.one("select 1 from projects where id=?", f["project"]):
            raise ValueError("This project is not there any more.")
        if f.get("project") and "folder" not in f:  # none on purpose: a new folder of its own
            f["folder"] = (self.db.one("select folder from projects where id=?", f["project"]) or {}).get("folder")
        if f.get("folder"):
            f["folder"] = _folder(f["folder"])
            await asyncio.to_thread(label_low, f["folder"])
        if d.get("id"):
            old = self.db.chat(d["id"])
            if "model" in f and f["model"] != old["model"]:
                self.db.record("model_switch", chat=d["id"], old=old["model"], new=f["model"])
            if f:
                self.db.set_chat(d["id"], **f)
            c = self.db.chat(d["id"])
            if ("perm" in f or "mode" in f) and (turn := self.agent.turns.get(d["id"])):  # the answer that is running keeps to what the window shows from its next step on; Chat and Code start in different modes
                turn.chat["perm"] = self.agent.mode_for(c)
        else:
            c = self.db.new_chat(**f)
            if d.get("persona"):
                self.db.set_chat(c["id"], extra={"persona": d["persona"]})
                c = self.db.chat(c["id"])
        self.emit("chat", c)
        return _json(c)

    async def post_send(self, req):
        d = await req.json()
        self.there(d["chat"])
        for a in d.get("files") or []:
            self.visible(a["path"])
        text = d["text"].strip()
        if not text and not d.get("files"):
            raise ValueError("Write a message first.")
        if not self.models.models and d["chat"] not in self.agent.scripts:
            raise ValueError("There is no language model yet. Open Models and press Get a new model.")
        if d["chat"] in self.agent.tasks:  # it is still working: steer it now, or wait in line
            if d.get("now") and not d.get("files") and not d.get("flow") and self.agent.steer(d["chat"], text):
                return _json({"steered": True})
            if d.get("night") is not None:
                raise ValueError("This chat is still working. Start the night job when it is done.")
            return _json({"waiting": self.agent.inbox.add(d["chat"], text, d.get("files"), d.get("flow"))})
        return _json({"message": self.agent.start(d["chat"], text, d.get("files"), d.get("flow"), d.get("night"))})

    async def post_test_script(self, req):
        d = await req.json()
        self.agent.scripts[d["chat"]] = {"calls": d["calls"], "more": d.get("more", 0), "check": d.get("check"), **{k: d[k] for k in ("then", "top", "say") if k in d}}  # more: this many messages after it get a plain answer too
        return _json({})

    async def get_test_prompt(self, req):
        c = self.db.chat(req.query["chat"])
        return _json({"system": self.agent.system(c), "history": self.agent.history(c),
                      "tools": self.agent.offers(c)})

    async def post_stop(self, req):
        await self.agent.stop((await req.json())["chat"])
        return _json({})

    async def post_answer(self, req):
        d = await req.json()
        ok = self.agent.answer(d["id"], d["value"])
        return _json({"ok": ok})

    async def post_branch(self, req):
        d = await req.json()
        self.there(d["chat"])
        c = self.db.branch(d["chat"], int(d["seq"]))
        await asyncio.to_thread(self.agent.rewind.follow, d["chat"], c["id"])
        self.emit("chat", c)
        return _json(c)

    async def post_worktree(self, req):
        """A second working copy of a git project on its own branch, so that a session does not disturb the other files."""
        d = await req.json()
        c = self.there(d["chat"]) if d.get("chat") else None
        src = Path(c["folder"] if c else d["folder"])
        if not (src / ".git").exists():
            raise ValueError("This folder is not a git project.")
        name = slug(d.get("name") or "") or f"session-{time.strftime('%m%d-%H%M%S')}"
        to = OUTPUT / f"{src.name}-{name}"
        git = lambda cmd: self.sandbox.call("command", cmd="git " + cmd, cwd=str(src), timeout=120)
        if (await git("rev-parse --verify -q HEAD")).get("code"):
            raise ValueError("There is no commit in this project yet, and a worktree starts from the last commit. Commit first, then try again.")
        if not d.get("sure") and (n := len([x for x in ((await git("status --porcelain")).get("out") or "").splitlines() if re.match(r"[ MTADRCU?]{2} ", x)])):
            return _json({"open": n})  # the window says it before anything is made
        r = await self.sandbox.call("command", cmd=f'git worktree add -b {name} "{to}"', cwd=str(src), timeout=120)
        if not r["ok"] or r["code"]:
            raise ValueError(r.get("out") or r.get("error"))
        if c:
            self.db.set_chat(c["id"], folder=str(to))
            c = self.db.chat(c["id"])
            self.emit("chat", c)
        return _json({"folder": str(to), "branch": name, "chat": c})

    async def post_settings(self, req):
        d = await req.json()
        if "switch" in d:  # only the ones that were clicked: another window may have changed others
            d["switches"] = {**(self.db.get("switches") or {}), **d.pop("switch")}
        for k, v in d.items():
            if k.startswith("perm.") and v not in (guard.MODES if k.count(".") == 1 else guard.VALUES):
                raise ValueError("Unknown permission mode.")
            self.db.set(k, v)
        if d.get("copies") is False:
            await asyncio.to_thread(rescue.drop)
        me.load(self.db)
        self.emit("settings", {**d, "switches": self.agent.switches()} if "switches" in d else d)
        return _json({})

    async def post_memory(self, req):
        d = await req.json()
        if d["do"] in ("add", "edit"):
            d["text"] = " ".join(d["text"].split())
            if not d["text"]:
                raise ValueError("Write a note first." if d["do"] == "add" else "Write a note first, or delete it.")
            if len(d["text"]) > 400:  # every chat reads these notes; cutting one off without a word would lose its end
                raise ValueError(f"A note can have 400 letters, this one has {len(d['text'])}. Make it shorter or split it.")
        if d["do"] == "delete":
            self.db.x("delete from memory where id=?", d["id"])
        elif d["do"] == "edit":
            self.db.x("update memory set text=? where id=?", d["text"], d["id"])
        elif d["do"] == "pin":
            self.db.x("update memory set pinned=? where id=?", int(d["pinned"]), d["id"])
        elif d["do"] == "move":
            self.db.x("update memory set scope=? where id=?", "global" if d["scope"] == "global" else "chat", d["id"])
        elif d["do"] == "add":
            mem.save(self.agent, {"id": d.get("chat")}, None, d["text"], "global")
        mem.shrink(self.agent)
        mem.count(self.agent)
        return _json({})

    async def post_review(self, req):
        """Keep or reject a file, or one hunk of it. One after the other: a double click is one wish."""
        d = await req.json()
        async with self.reviewing:
            if d["do"] == "keep" and "ids" in d:  # Keep all: what the window showed, not what came in the meantime; one by one, the window would draw the rest anew after each
                for i in range(0, len(d["ids"]), 500):
                    part = d["ids"][i:i + 500]
                    self.db.x(f"update changes set status='kept' where chat=? and status='open' and id in ({','.join('?' * len(part))})", d["chat"], *part)
                self.db.record("review", do="keep", n=len(d["ids"]))
                self.emit("changes", {"chat": d["chat"]})
                return _json({})
            return await self._review(d)

    async def _review(self, d):
        c = self.db.one("select * from changes where id=? and status='open'", d["id"])
        if not c or d.get("hunk") is not None and d.get("rev", _rev(c["after"])) != _rev(c["after"]):  # a second click: the parts have other numbers by now
            self.emit("changes", {"chat": c["chat"]}) if c else None
            return _json({"ok": False})
        if d["do"] == "keep":
            self.db.x("update changes set status='kept' where id=?", c["id"])
        else:
            raw = Path(c["path"]).read_bytes() if os.path.isfile(c["path"]) else None
            ext = Path(c["path"]).suffix
            try:
                now = None if raw is None else readers.of_bytes(ext, raw)
            except Exception:
                raise ValueError("The file is no text any more, so nothing was changed. Going back to an earlier message still restores it.") from None
            if now != c["after"]:  # show it as it is now, so that the next click knows what it puts back
                if now == c["before"]:
                    self.db.x("update changes set status='rejected' where id=?", c["id"])
                else:
                    self.db.x("update changes set after=? where id=?", now, c["id"])
                self.emit("changes", {"chat": c["chat"]})
                raise ValueError("The file was changed since by you or another program. The review now shows it as it is; look at it and press again.")
            new = c["before"] if d.get("hunk") is None else diffs.reject(c["before"], c["after"], int(d["hunk"]))
            data = self.agent.rewind.bytes_of(c, new) if new is not None else None
            if data is None and new is not None:
                if ext.lower() in readers.DOCS or raw is not None and not readers.whole(ext, raw):
                    raise ValueError("This file is no plain text, so it can only go back as a whole. " + ("Press Reject all." if d.get("hunk") is not None else "Go back to an earlier message to restore it."))
                data = readers.alike(raw, new)
            self.db.x("delete from undos where chat=? and kind='reject'", c["chat"])
            self.agent.rewind.remember(c["chat"], "reject", c["path"], raw, data)
            r = await (self.sandbox.call("delete", path=c["path"]) if new is None else self.sandbox.call("write", path=c["path"], hex=data.hex()))
            if not r["ok"]:
                raise RuntimeError(r["error"])
            if new == c["before"]:
                self.db.x("update changes set status='rejected' where id=?", c["id"])
            else:
                self.db.x("update changes set after=? where id=?", new, c["id"])
        self.db.record("review", do=d["do"], hunk=d.get("hunk"))
        self.emit("changes", {"chat": c["chat"]})
        return _json({})

    async def post_edit_file(self, req):
        """The user edits a file in the canvas himself."""
        d = await req.json()
        p = self.visible(d["path"])
        raw = p.read_bytes() if p.is_file() else None
        why = _locked(p, raw)
        if why:
            raise ValueError(why)
        before = None if raw is None else readers.of_bytes(p.suffix, raw)
        flat = lambda t: t if t is None else t.replace("\r\n", "\n").replace("\r", "\n")
        if "was" in d and flat(d["was"]) != flat(before) and not d.get("force"):  # the agent or another program was quicker; the window asks what to do
            return _json({"changed": True})
        data = readers.alike(raw, d["text"])
        d["text"] = readers.of_bytes(p.suffix, data)
        r = await self.sandbox.call("write", path=str(p), hex=data.hex())
        if not r["ok"]:
            raise RuntimeError(r["error"])
        self.by_hand(p)
        self.agent.rewind.by_hand(p)
        self.db.x("update changes set after=? where path=? and status='open'", d["text"], str(p))
        self.db.x("delete from changes where path=? and status='open' and before=after", str(p))  # put back by hand: nothing is left to review
        return _json({})

    async def post_draft(self, req):
        """What stands in the file pane and is not saved yet, so that closing VOSA does not lose it. Without a text it is gone."""
        d = await req.json()
        rest = [x for x in self.db.get("drafts") or [] if isinstance(x, dict) and x.get("path") != d["path"]]
        self.db.set("drafts", rest + ([{k: d[k] for k in ("path", "text", "was")}] if "text" in d else []))
        return _json({})

    async def post_terminal(self, req):
        """A command the user types himself in the terminal pane. It runs in the sandbox like the agent's."""
        d = await req.json()
        chat = self.there(d["chat"])
        folder = await self.agent.folder(chat)
        if not os.path.isdir(folder):
            raise ValueError(f"The folder {folder} does not exist any more. Pick another one under the message box.")
        self.emit("terminal", {"chat": chat["id"], "cmd": d["cmd"], "cwd": folder})
        ids = []
        r = await self.sandbox.call("command", on_stream=lambda t: self.emit("terminal", {"chat": chat["id"], "text": t}),
                                    on_start=lambda i: (ids.append(i), self.agent.runs(chat["id"], i)), cmd=d["cmd"], cwd=folder)  # no time limit: it may be a server, and there is a Stop button
        if not r.get("left"):
            self.agent.ran(chat["id"], ids)
        if r.get("error"):
            self.emit("terminal", {"chat": chat["id"], "text": r["error"] + "\n"})
        return _json({"code": r.get("code"), "error": r.get("error")})

    async def post_terminal_stop(self, req):
        """Ends what runs beside the chat: commands typed in the terminal pane and servers the agent started."""
        await self.agent.end_background((await req.json())["chat"])
        return _json({})

    async def post_upload(self, req):
        out = []
        folder = DATA / "uploads" / uuid.uuid4().hex[:8]
        folder.mkdir(parents=True)
        async for part in await req.multipart():
            if part.filename:
                name = Path(part.filename.replace("\\", "/")).name
                name = Path(name).stem[:100].rstrip(" .") + Path(name).suffix[:20]  # Windows allows about 260 letters for the whole path
                p, n = folder / name, 2
                while p.exists():  # two pasted pictures have the same name
                    p, n = folder / f"{Path(name).stem}-{n}{Path(name).suffix}", n + 1
                with open(p, "wb") as f:
                    while chunk := await part.read_chunk(2**20):
                        f.write(chunk)
                out.append({"path": str(p), "name": name, "kind": file_kind(name), "size": p.stat().st_size})
        return _json(out)

    async def post_project(self, req):
        d = await req.json()
        if d.get("do") == "delete":
            self.db.x("delete from projects where id=?", d["id"])
            self.db.x("update chats set project=null where project=?", d["id"])
            self.emit("project", {"id": d["id"]})
            return _json({})
        name = d["name"].strip()
        if not name:
            raise ValueError("Give the project a name.")
        if d.get("id"):
            self.db.x("update projects set name=?, instructions=? where id=?", name, d.get("instructions", ""), d["id"])
            self.emit("project", {"id": d["id"]})
            return _json(self.db.one("select * from projects where id=?", d["id"]))
        folder, n = _folder(d["folder"]) if (d.get("folder") or "").strip() else "", 1
        if not folder:
            taken = {(r["folder"] or "").lower() for r in self.db.q("select folder from projects")}
            while not folder or folder.lower() in taken:  # names in other letters all become "project"; two projects must not share their files unasked
                folder, n = str(OUTPUT / ((slug(name) or "project") + (f"-{n}" if n > 1 else ""))), n + 1
        try:
            await asyncio.to_thread(label_low, folder)
        except PermissionError:
            raise
        except OSError:
            raise ValueError(f"The folder {folder} cannot be opened or made. Is the drive there, and is the name allowed in Windows?") from None
        pid = uuid.uuid4().hex[:10]
        self.db.x("insert into projects values(?,?,?,?,?)", pid, name, folder, d.get("instructions", ""), time.time())
        p = self.db.one("select * from projects where id=?", pid)
        self.emit("project", p)
        return _json(p)

    async def post_compact(self, req):
        chat, main = self.there((await req.json())["chat"]), self.models.slots["main"]
        if chat["id"] in self.agent.tasks:
            raise ValueError("This chat is still working. Compact it when the answer is done.")
        async with self.agent.gpu:  # another chat may be writing
            if not main.proc or main.proc.poll() is not None:  # nothing is loaded yet, or not any more
                mid = chat["model"] if chat["model"] in self.models.models else router.usual(self.agent, chat["mode"])
                await self.models.ensure(mid, self.agent.chat_ctx(chat, mid))
            return _json({"used": await self.agent.compact(chat["id"])})

    async def post_context(self, req):
        d = await req.json()
        self.there(d["chat"])
        top = await asyncio.to_thread(self.models.limits, d["model"])
        self.db.set_chat(d["chat"], ctx=max(4096, min(int(d["ctx"]), top["max"])))
        c = self.db.chat(d["chat"])
        self.emit("chat", c)
        return _json(c)

    async def idle(self):
        """The lock of the model, for a model that is loaded or unloaded by hand: under an answer that would end the answer."""
        await asyncio.wait([self.sure])  # right after the start it tries the engine and has the lock; the size of the memory depends on what it finds
        if (early := getattr(self, "early", None)) and not early.done():  # only the preparation after the start: the user's wish comes first
            early.cancel()
            await asyncio.wait({early})
        if self.agent.gpu.locked():
            raise ValueError("The model is at work right now, on an answer, a picture or a game. Wait until that is done, or stop it first.")
        return self.agent.gpu

    async def post_load(self, req):
        d = await req.json()
        if d["model"] not in self.models.models:
            raise ValueError("That model is not on this SSD.")
        async with await self.idle():
            await self.models.ensure(d["model"], int(d.get("ctx") or self.agent.default_ctx(d["model"])))
        return _json(self.models.status())

    async def post_unload(self, req):
        slot = (await req.json()).get("slot", "main")
        async with await self.idle():
            await self.models.unload(slot)
        return _json(self.models.status())

    async def post_feedback(self, req):
        d = await req.json()
        self.db.record("feedback", **d)
        if "good" in d:  # good, bad, or null when it is taken back; the message remembers it
            self.learn.rate(d["message"], d["good"])
            m = self.db.one("select meta from messages where id=?", d["message"])
            if m:
                self.db.x("update messages set meta=? where id=?", json.dumps({**json.loads(m["meta"] or "{}"), "rated": d["good"]}), d["message"])
        return _json({})

    async def post_reveal(self, req):
        p = self.visible((await req.json())["path"])
        subprocess.Popen(["explorer.exe", "/select,", str(p)] if p.is_file() else ["explorer.exe", str(p)])
        return _json({})

    async def post_delete_chat(self, req):
        cid = (await req.json())["id"]
        await self.agent.leave(cid)
        self.db.delete_chat(cid)
        self.models.forget(cid)
        self.emit("chat_gone", {"id": cid})
        return _json({})


def _folder(p):
    """A folder as the user typed or pasted it: "Copy as path" of Windows puts quotes round it, and a bar at the end or the other slashes would make the same folder a different one."""
    p = os.path.normpath(p.strip().strip('"').strip())
    if not os.path.isabs(p):
        raise ValueError("Give the whole path of the folder, for example E:\\my-project.")
    if os.path.isfile(p):
        raise ValueError("This is a file. Give the folder it is in.")
    return p


def _rev(text):
    """A short name for one state of a text."""
    return zlib.crc32((text or "").encode("utf8", "replace"))


def _locked(p, raw):
    """Why the window may show this file but not save it, or nothing. Saving writes what is in the box, so the box must hold all of it."""
    if raw is None:
        return ""
    if p.suffix.lower() in readers.DOCS:
        return f"This is {readers.DOCS[p.suffix.lower()]}. Here you see only its text; change it in its own program or ask the agent."
    try:
        if len(readers.of_bytes(p.suffix, raw)) > SHOWN:
            return "This file is too long to be changed here. You see its beginning."
    except ValueError as e:
        return str(e)
    return "" if readers.whole(p.suffix, raw) else "This file has characters that would be lost, so it can only be read here."


def _json(d):
    return web.json_response(d)


async def _answer(d):
    return _json(d)


async def _file(p):
    return web.FileResponse(p)


def main():
    # Children inherit this: when one crashes, Windows sends no crash report with a piece of its memory to Microsoft
    ctypes.windll.kernel32.SetErrorMode(0x8003)
    rescue.open_up(PORT, TOKEN, "--ready" in sys.argv)  # a damaged or busy file with the chats: the window says so and offers ways on
    app = App()
    # VOSA.exe waits for this line; aiohttp calls it only when the port is really open
    ready = (lambda *_: print(f"READY {PORT}", flush=True)) if "--ready" in sys.argv else None
    web.run_app(app.web, host="127.0.0.1", port=PORT, print=ready, access_log=None)


if __name__ == "__main__":
    main()
