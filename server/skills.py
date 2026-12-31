"""Skills, plugins, helpers, the prompt library, personas and the user's own instructions. A skill is a folder with SKILL.md; a plugin is a folder with
plugin.json, or a plugin of Claude Code as it is (.claude-plugin/plugin.json); it brings skills, prompts, helpers and tools (MCP servers, run in the sandbox)."""
import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from aiohttp import web

import claudefiles as cf
import guard
import me
from claudefiles import front  # noqa: F401
from hw import NO_WINDOW
from paths import DATA, LOGS, PYTHON, ROOT, SCRATCH, tool_env
from sandbox import open_own
from tools import S, fn

SKILLS, PLUGINS = Path(os.environ.get("VOSA_SKILLS") or ROOT / "skills"), Path(os.environ.get("VOSA_PLUGINS") or ROOT / "plugins")
HELPERS = Path(os.environ.get("VOSA_HELPERS") or ROOT / "helpers")
STARTER = Path(os.environ.get("VOSA_STARTER") or ROOT / "starter")  # the skills and plugins that come with VOSA
LIST = 6000  # characters: all descriptions of skills together, because the model reads them in every chat
MINE = 8000  # characters: the user's own instructions, as much as the rules of a project get


class Mcp:
    """One tool server of a plugin: JSON lines over stdin and stdout, at Low integrity."""

    def __init__(self, name, cmd, cwd, env=None):
        self.name, self.cmd, self.cwd, self.env, self.proc, self.n, self.wait = name, cmd, cwd, env or {}, None, 0, {}

    async def start(self):
        await open_own()
        env = {**tool_env(), **self.env}
        exe = str(PYTHON) if self.cmd[0] in ("python", "python3", "py") else shutil.which(self.cmd[0], path=env["PATH"]) or self.cmd[0]  # npx is npx.cmd: Windows starts it only by its whole name
        self.proc = await asyncio.create_subprocess_exec(str(PYTHON), "-I", str(Path(__file__).parent / "lowrun.py"), exe, *self.cmd[1:], stdin=subprocess.PIPE,
                                                         stdout=subprocess.PIPE, stderr=open(LOGS / "app" / f"plugin-{self.name}.log", "wb"), env=env, cwd=str(self.cwd),
                                                         creationflags=NO_WINDOW, limit=2**24)
        asyncio.create_task(self._read())
        await self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "VOSA", "version": "1"}})
        await self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        r = await self.ask("tools/list", {})
        tools = r["tools"]
        while r.get("nextCursor") and len(tools) < 500:
            r = await self.ask("tools/list", {"cursor": r["nextCursor"]})
            tools += r["tools"]
        return tools

    async def _read(self):
        while line := await self.proc.stdout.readline():
            try:
                m = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(m, dict) or isinstance(m.get("id"), (list, dict)):
                continue
            if "method" in m:  # the server asks VOSA something; its numbers have nothing to do with ours
                if "id" in m:
                    await self.send({"jsonrpc": "2.0", "id": m["id"], **({"result": {}} if m["method"] == "ping" else {"error": {"code": -32601, "message": "not supported"}})})
                continue
            f = self.wait.pop(m.get("id"), None)
            if f and not f.done():
                f.set_result(m)
        for f in self.wait.values():
            f.done() or f.set_result({"error": {"message": "The plugin stopped."}})

    async def send(self, m):
        self.proc.stdin.write((json.dumps(m) + "\n").encode())
        await self.proc.stdin.drain()

    async def ask(self, method, params, timeout=60):
        self.n += 1
        f = self.wait[self.n] = asyncio.get_running_loop().create_future()
        await self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        r = await asyncio.wait_for(f, timeout)
        if "error" in r:
            raise ValueError(r["error"].get("message", "plugin error"))
        return r["result"]


class Skills:
    def __init__(self, app):
        self.app, self.agent = app, app.agent
        self.servers, self.state, self.busy = {}, {}, asyncio.Lock()
        self.since = 0  # when the tool servers were started last
        for d in (SKILLS, PLUGINS, HELPERS):
            d.mkdir(parents=True, exist_ok=True)

    def off(self):
        return set(self.app.db.get("skills.off") or [])

    def switch(self, key, on):
        """Both answers are kept, because some plugins start switched off."""
        for k, yes in (("skills.off", not on), ("skills.on", on)):
            have = set(self.app.db.get(k) or [])
            (have.add if yes else have.discard)(key)
            self.app.db.set(k, sorted(have))

    def plugins(self):
        out, off, on = [], self.off(), set(self.app.db.get("skills.on") or [])
        found = {d.name: (d, src) for root, src in ((STARTER / "plugins", "VOSA"), (PLUGINS, "yours")) if root.is_dir() for d in sorted(root.iterdir()) if d.is_dir() and not half(d) and cf.manifest(d)}
        for i, (d, src) in found.items():
            try:
                p, bad = cf.plugin(d), {}
            except Exception as e:  # a file from outside can be wrong in any way; the other plugins go on
                p, bad = {"id": i, "name": i, "about": f"plugin.json is broken: {e}", "folder": d, "servers": {}, "prompts": [], "skills": [], "agents": [], "left": [], "default": False}, {"broken": True}
            key = f"plugin:{i}"
            out.append({**p, "from": src, "on": not bad and key not in off and (p["default"] or key in on), "runs": f"servers:{i}" not in off, **bad})
        return out

    def all(self, chat=None):
        """Every skill by name. A later place wins: VOSA's own, the plugins, yours, this project."""
        off, out = self.off(), {}
        roots = [(STARTER / "skills", "VOSA", None)] + [(r, p["name"], p["folder"]) for p in self.plugins() if p["on"] for r in p["skills"]] + [(SKILLS, "yours", None)]
        if chat and chat["folder"]:
            roots += [(Path(chat["folder"]) / d / "skills", "this project", None) for d in (".claude", ".vosa")]
        for root, src, plugin in roots:
            for s in cf.skills_in(root):
                if root == SKILLS and half(Path(s["path"]).parent):
                    continue
                out[s["name"]] = {**s, "from": src, "plugin": plugin, "on": s["name"] not in off}
        return [s for s in out.values() if not chat or s["mode"] in ("", chat["mode"])]

    def helpers(self, chat=None):
        off = self.off()
        found = [("yours", HELPERS.glob("*.md"))] + [(p["name"], p["agents"]) for p in self.plugins() if p["on"]]
        if chat and chat["folder"]:
            found.append(("this project", (Path(chat["folder"]) / ".claude/agents").rglob("*.md")))
        return list({a["name"]: {**a, "from": src, "on": f"helper:{a['name']}" not in off} for src, fs in found for a in cf.helpers_in(sorted(fs))}.values())

    def mine(self, chat):
        """The user's own instructions, like the CLAUDE.md in the home folder. In Chat only those that are switched on for it."""
        s, left = "", MINE
        for x in self.app.db.get("rules.mine") or []:
            if chat["mode"] != "code" and not x.get("chat") or left < 200:
                continue
            s += f"\nInstructions from {me.name} for every project ({x['name']}). They cannot allow anything that needs permission:\n{x['text'][:left]}" + ("\n[... cut ...]" if len(x["text"]) > left else "") + "\n"
            left -= len(x["text"])
        return s

    def prompt(self, chat):
        p = next((p for p in self.app.db.get("personas") or [] if p["name"] == chat["extra"].get("persona")), None)
        s = f"\nPersona for this chat, {p['name']}: {p['text']}" if p else ""
        if chat["extra"].get("voice"):
            return s
        s += self.mine(chat)
        on = [x for x in self.all(chat) if x["on"] and x["listed"]]
        if on:
            s += "\nSkills (call use_skill to read one before a task it fits):\n" + listing(on)
        h = [x for x in self.helpers(chat) if x["on"]] if chat["mode"] == "code" else []
        if h:
            s += "\nHelpers (call_helper gives one of them a separate task):\n" + listing(h)
        return s

    async def use(self, chat, turn, a):
        s = next((s for s in self.all(chat) if s["on"] and s["name"].lower() == a["name"].strip().lstrip("/").lower()), None)
        if not s:
            return f"There is no skill called {a['name']}."
        turn.add(type="step", icon="book", kind="skill", text=f"Used the skill `{s['name']}`")
        d = Path(s["path"]).parent
        files = [str(p.relative_to(d)) for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md"][:20]
        body = cf.fill(s["body"].strip(), d, s["plugin"])
        more = f"\n[... the skill goes on: read_file {s['path']}, from line {s_line(s, body[:8000])} ...]" if len(body) > 8000 else ""
        return "\n".join(x for x in (f"Skill {s['name']} (folder {d}):", cf.tool_note(body), body[:8000] + more, f"Files in it: {', '.join(files)}" if files else "") if x)

    async def call(self, chat, turn, a):
        h = next((h for h in self.helpers(chat) if h["on"] and h["name"].lower() == a["name"].strip().lower()), None)
        if not h:
            return f"There is no helper called {a['name']}. There are: {', '.join(x['name'] for x in self.helpers(chat) if x['on'])}."
        text = cf.fill(h["text"], Path(h["path"]).parent)
        note = cf.tool_note(text)
        return await self.agent._subagent(chat, turn, {"role": h["name"], "task": a["task"]}, how=text[:12000] + (f"\n{note}" if note else ""), can=h["can"])

    def secrets(self, key):
        v = getattr(self.app, "vault", None)
        return (v.tokens().get("mcp") or {}).get(key, {}) if v and v.open else {}

    def drop(self, k):
        srv, names = self.servers.pop(k)
        if srv.proc.returncode is None:
            srv.proc.kill()
        for n in names:
            self.agent.extra_tools.pop(n, None)
        return srv

    async def halt(self, plugin):
        """End the tool servers of one plugin, because its folder is about to change. They are switched off already, so none starts meanwhile."""
        mine = lambda k: k.startswith(plugin + ".")
        if any(mine(k) and v == "starts" for k, v in self.state.items()):
            async with self.busy:  # it cannot be ended before it has started
                pass
        for srv in [self.drop(k) for k in list(self.servers) if mine(k)]:
            try:
                await asyncio.wait_for(srv.proc.wait(), 10)  # until then Windows holds its files
            except asyncio.TimeoutError:
                pass  # then the folder cannot be moved, and that says so

    async def connect(self):
        """Start the tool servers of the plugins that are on, and give their tools to the agent."""
        async with self.busy:
            self.since = time.time()
            want = {f"{p['id']}.{n}": (p, c) for p in self.plugins() if p["on"] and p["runs"] for n, c in p["servers"].items()}
            for k in list(self.servers):
                if k not in want:
                    self.drop(k)
            go = {k: w for k, w in want.items() if k not in self.servers or self.servers[k][0].proc.returncode is not None}
            self.state = {k: v for k, v in self.state.items() if k in want} | dict.fromkeys(go, "starts")
            await asyncio.gather(*(self.begin(k, *w) for k, w in go.items()))
        self.app.emit("skills", {})

    async def begin(self, k, p, c):
        vault = getattr(self.app, "vault", None)
        if "${vault:" in json.dumps(c) and not (vault and vault.open):
            self.state[k] = "locked"  # its password is in the vault; ready() tries again before the next message
            return
        self.state[k], srv, names = "starts", None, []
        try:
            cf.checked(c)
            env, box = tool_env(), self.secrets(k)
            x = lambda s: cf.expand(s, env, box, p["folder"])
            srv = Mcp(k, [x(c["command"]), *map(x, c.get("args") or [])], SCRATCH, {n: x(v) for n, v in (c.get("env") or {}).items()})
            tools = await asyncio.wait_for(srv.start(), 30 if p["from"] == "VOSA" else 180)  # npx fetches the program at its first start
            for t in tools:
                name = re.sub(r"\W", "_", f"{p['id']}_{t['name']}")[:60]
                look = bool((t.get("annotations") or {}).get("readOnlyHint"))
                self.agent.extra_tools[name] = ({"type": "function", "function": {"name": name, "description": (t.get("description") or "")[:500], "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}},
                                                lambda chat: not chat["extra"].get("voice"), self.runner(srv, t["name"], p, look))
                names.append(name)
        except Exception as e:  # whatever is wrong with this one, the others start
            self.state[k] = "failed: " + ("it did not answer in time" if isinstance(e, asyncio.TimeoutError) else str(e) or type(e).__name__)
            for n in names:
                self.agent.extra_tools.pop(n, None)
            self.app.emit("log", {"text": f"plugin {k}: {self.state[k]}"})
            if srv and srv.proc and srv.proc.returncode is None:
                srv.proc.kill()
            return
        self.servers[k], self.state[k] = (srv, names), "runs"

    async def ready(self, chat, turn, message):
        """The connectors were unlocked meanwhile: the tool servers that waited for their password can start. The others get 15 seconds from their start, not from each message:
        a tool that arrives after the first message makes the model read the whole chat again at the second, but one that hangs may take three minutes until it is given up."""
        left = self.since + 15 - time.time()
        if (first := getattr(self.app, "plug", None)) and not first.done() and left > 0:
            await asyncio.wait({first}, timeout=left)
        if self.app.vault.open and "locked" in self.state.values():
            await self.connect()

    def runner(self, srv, tool, p, look):
        plugin = p["name"]

        async def run(chat, turn, a):
            shown, ok, why = json.dumps(a, ensure_ascii=False)[:300], True, ""
            if not look:
                ok, why, _ = await self.agent.permit(turn, {"module": "commands", "kind": "command", "command": f"plugin {plugin}: {tool} {shown}"}, f"Let the plugin {plugin} run {tool}?", "", shown)
            else:
                files = await asyncio.to_thread(guard.files_named, a, [chat["folder"] or guard.OUTPUT, SCRATCH])
                if files:  # the same question as for read_file
                    ok, why, _ = await self.agent.permit(turn, {"module": "files", "kind": "read", "paths": files}, f"Let the plugin {plugin} read this file?", "", "\n".join(files)[:1000])
                if ok and p["from"] != "VOSA":  # it may look on the web; those that come with VOSA stay on this PC
                    ok, why, _ = await self.agent.permit(turn, {"module": "web", "kind": "look"}, f"Let the plugin {plugin} run {tool}?", "", shown)
            if not ok:
                return why
            r = await srv.ask("tools/call", {"name": tool, "arguments": a}, 300)
            text = "\n".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
            turn.add(type="step", icon="layers", kind="plugin", text=f"`{tool}` from {plugin}", detail=text[:4000], status="failed" if r.get("isError") else "done")
            return text or "(no text)"
        return run

    # ---------- routes ----------
    async def get(self, req):
        c = self.app.db.chat(req.query["chat"]) if req.query.get("chat") else None
        ps = self.plugins()
        shown = lambda p: {**{k: v for k, v in p.items() if k not in ("folder", "servers", "skills", "agents", "prompts", "default")}, "servers": [{"name": n, "state": self.state.get(f"{p['id']}.{n}", "off")} for n in p["servers"]],
                           "tools": sum((n for k, (_, n) in self.servers.items() if k.startswith(p["id"] + ".")), [])}
        less = lambda x: {k: v for k, v in x.items() if k not in ("body", "plugin", "text")}
        return web.json_response({"skills": [less(s) for s in self.all(c)], "folder": str(SKILLS), "plugin_folder": str(PLUGINS), "helpers": [less(h) for h in self.helpers(c)],
                                  "plugins": [shown(p) for p in ps], "mine": self.app.db.get("rules.mine") or [], "cap": MINE,
                                  "prompts": (self.app.db.get("prompts") or []) + [{**x, "from": p["name"]} for p in ps if p["on"] for x in p["prompts"]] + self.project_prompts(c),
                                  "personas": self.app.db.get("personas") or []})

    def project_prompts(self, chat):
        return [{"name": c["name"], "text": c["text"], "from": "this project"} for c in cf.commands_in(Path(chat["folder"]) / ".claude/commands")] if chat and chat["folder"] else []

    async def post(self, req):
        d = await req.json()
        db = self.app.db
        if d["do"] == "switch":
            self.switch(d["key"], d["on"])
            if d["key"].startswith(("plugin:", "servers:")):
                self.app.plug = asyncio.create_task(self.connect())
                await asyncio.wait({self.app.plug}, timeout=5)  # a slow one goes on by itself; the page hears of it
        elif d["do"] in ("prompt", "persona"):
            key = d["do"] + "s"
            rest = [x for x in db.get(key) or [] if x["name"] != d.get("old", d["name"])]
            db.set(key, rest + ([{"name": d["name"].strip()[:60], "text": d["text"][:40000]}] if d.get("text", "").strip() else []))
        elif d["do"] == "mine":  # his own instructions: the order stays, an empty text deletes
            rows, old = db.get("rules.mine") or [], d.get("old", d["name"])
            new = {"name": d["name"].strip()[:60] or "Instructions", "text": d["text"][:40000], "chat": bool(d.get("chat"))}
            db.set("rules.mine", [x for x in ([new if x["name"] == old else x for x in rows] if any(x["name"] == old for x in rows) else [*rows, new]) if x["text"].strip()])
        elif d["do"] == "remove":  # out of the window; the files wait in the data folder
            kind, _, name = d["key"].partition(":")
            row = next((x for x in {"skill": self.all, "plugin": self.plugins, "helper": self.helpers}[kind]() if (x["id"] if kind == "plugin" else x["name"]) == name and x["from"] == "yours"), None)
            if not row:
                raise ValueError("Only what you added yourself can be removed.")
            src = {"skill": lambda: Path(row["path"]).parent, "plugin": lambda: row["folder"], "helper": lambda: Path(row["path"])}[kind]()
            if kind == "plugin":  # its programs hold the folder open
                self.switch(d["key"], False)
                await self.connect()
            to = DATA / "removed" / f"{time.strftime('%Y%m%d-%H%M%S')}-{src.name}"
            to.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(src), str(to))
            for k in ("skills.off", "skills.on"):
                db.set(k, [x for x in db.get(k) or [] if x not in (d["key"], f"servers:{name}" if kind == "plugin" else name if kind == "skill" else "")])
        elif d["do"] == "skill":  # a new skill of his own
            name = re.sub(r"[^a-z0-9]+", "-", d["name"].lower()).strip("-")
            if not name:
                raise ValueError("Give the skill a name.")
            f = SKILLS / name / "SKILL.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"---\nname: {name}\ndescription: {' '.join(d['about'].split())}\n---\n\n{d['text']}\n", "utf8")
        return await self.get(req)


def half(d):
    """A copy that an earlier VOSA did not finish."""
    return d.name.lower().endswith(".new")


def listing(rows):
    """One line for each, all of them within the same room: with many, each description gets shorter instead of the last ones being dropped."""
    n = max(60, min(300, LIST // len(rows)))
    cut = lambda t: t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " ..."
    return "\n".join(f"- {x['name']}: {cut(x['about'])}" for x in rows)


def s_line(s, seen):
    """The line of the file where the text that was shown ends."""
    whole = cf.text_of(s["path"])
    return whole[:max(0, len(whole) - len(s["body"].lstrip()))].count("\n") + seen.count("\n") + 1


def install(app):
    s = app.skills = Skills(app)
    app.agent.prompt_parts.append(s.prompt)
    app.agent.extra_tools["use_skill"] = (fn("use_skill", "Read a skill: tested instructions for one kind of task.", {"name": S("name from the list of skills")}),
                                          lambda chat: not chat["extra"].get("voice") and any(x["on"] for x in s.all(chat)), s.use)
    app.agent.extra_tools["call_helper"] = (fn("call_helper", "Give one separate task to a helper with a fresh memory. It returns a report.", {"name": S("name from the list of helpers"), "task": S("the full task with all it needs to know")}),
                                            lambda chat: chat["mode"] == "code" and not chat["extra"].get("voice") and any(h["on"] for h in s.helpers(chat)), s.call)
    app.agent.before_answer.append(s.ready)
    app.web.router.add_get("/api/skills", s.get)
    app.web.router.add_post("/api/skills", s.post)

    async def start(_):
        app.plug = asyncio.create_task(s.connect())

    async def stop(_):
        for srv, _n in s.servers.values():
            if srv.proc.returncode is None:
                srv.proc.kill()
    app.web.on_startup.append(start)
    app.web.on_cleanup.append(stop)
