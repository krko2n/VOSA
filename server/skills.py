"""Skills, plugins, the prompt library and personas. A skill is a folder with SKILL.md; a plugin is a folder with plugin.json that brings skills,
prompts and tools (MCP servers, run in the sandbox)."""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from aiohttp import web

from hw import NO_WINDOW
from paths import LOGS, PYTHON, ROOT, SCRATCH, tool_env
from tools import S, fn

SKILLS, PLUGINS = Path(os.environ.get("VOSA_SKILLS") or ROOT / "skills"), Path(os.environ.get("VOSA_PLUGINS") or ROOT / "plugins")


def front(text):
    """The --- header of a SKILL.md as a dict, and the body."""
    m = re.match(r"\s*---\s*\n(.*?)\n---\s*\n?(.*)", text, re.S)
    if not m:
        return {}, text
    out = {}
    for line in m[1].splitlines():
        k, _, v = line.partition(":")
        if v and not k.startswith((" ", "\t")):
            out[k.strip()] = v.strip().strip("\"'")
    return out, m[2]


class Mcp:
    """One tool server of a plugin: JSON lines over stdin and stdout, at Low integrity."""

    def __init__(self, name, cmd, cwd):
        self.name, self.cmd, self.cwd, self.proc, self.n, self.wait = name, cmd, cwd, None, 0, {}

    async def start(self):
        exe = str(PYTHON) if self.cmd[0] == "python" else self.cmd[0]
        self.proc = await asyncio.create_subprocess_exec(str(PYTHON), "-I", str(Path(__file__).parent / "lowrun.py"), exe, *self.cmd[1:], stdin=subprocess.PIPE,
                                                         stdout=subprocess.PIPE, stderr=open(LOGS / "app" / f"plugin-{self.name}.log", "wb"), env=tool_env(), cwd=str(self.cwd),
                                                         creationflags=NO_WINDOW, limit=2**24)
        asyncio.create_task(self._read())
        await self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "VOSA", "version": "1"}})
        await self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return (await self.ask("tools/list", {}))["tools"]

    async def _read(self):
        while line := await self.proc.stdout.readline():
            try:
                m = json.loads(line)
            except ValueError:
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
        self.servers = {}
        for d in (SKILLS, PLUGINS):
            d.mkdir(parents=True, exist_ok=True)

    def off(self):
        return set(self.app.db.get("skills.off") or [])

    def plugins(self):
        out = []
        for f in sorted(PLUGINS.glob("*/plugin.json")):
            try:
                p = json.loads(f.read_text("utf8"))
                out.append({"id": f.parent.name, "name": p.get("name") or f.parent.name, "about": p.get("description", ""), "folder": f.parent, "servers": p.get("mcpServers") or {},
                            "prompts": p.get("prompts") or [], "on": f"plugin:{f.parent.name}" not in self.off()})
            except (OSError, ValueError) as e:
                out.append({"id": f.parent.name, "name": f.parent.name, "about": f"plugin.json is broken: {e}", "folder": f.parent, "servers": {}, "prompts": [], "on": False, "broken": True})
        return out

    def all(self, chat=None):
        off, out = self.off(), {}
        roots = [(SKILLS, "yours")] + [(p["folder"] / "skills", p["name"]) for p in self.plugins() if p["on"]]
        if chat and chat["folder"]:
            roots.append((Path(chat["folder"]) / ".vosa" / "skills", "this project"))
        for root, src in roots:
            for f in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
                h, body = front(f.read_text("utf8", "replace"))
                name = h.get("name") or f.parent.name
                out[name] = {"name": name, "about": h.get("description", "")[:300], "from": src, "path": str(f), "on": name not in off, "body": body}
        return list(out.values())

    def prompt(self, chat):
        on = [s for s in self.all(chat) if s["on"]]
        p = next((p for p in self.app.db.get("personas") or [] if p["name"] == chat["extra"].get("persona")), None)
        s = f"\nPersona for this chat, {p['name']}: {p['text']}" if p else ""
        if on and not chat["extra"].get("voice"):
            s += "\nSkills (call use_skill to read one before a task it fits):\n" + "\n".join(f"- {x['name']}: {x['about']}" for x in on[:30])
        return s

    async def use(self, chat, turn, a):
        s = next((s for s in self.all(chat) if s["on"] and s["name"].lower() == a["name"].strip().lower()), None)
        if not s:
            return f"There is no skill called {a['name']}."
        turn.add(type="step", icon="book", kind="skill", text=f"Used the skill `{s['name']}`")
        files = [str(p.relative_to(Path(s["path"]).parent)) for p in Path(s["path"]).parent.rglob("*") if p.is_file() and p.name != "SKILL.md"][:20]
        return f"Skill {s['name']} (folder {Path(s['path']).parent}):\n{s['body'][:9000]}" + (f"\nFiles in it: {', '.join(files)}" if files else "")

    async def connect(self):
        """Start the tool servers of the plugins that are on, and give their tools to the agent."""
        want = {f"{p['id']}.{n}": (p, c) for p in self.plugins() if p["on"] for n, c in p["servers"].items()}
        for k in list(self.servers):
            if k not in want:
                srv, names = self.servers.pop(k)
                srv.proc.kill()
                for n in names:
                    self.agent.extra_tools.pop(n, None)
        for k, (p, c) in want.items():
            if k in self.servers and self.servers[k][0].proc.returncode is None:
                continue
            srv = Mcp(k, [c["command"], *[a.replace("${PLUGIN}", str(p["folder"])) for a in c.get("args", [])]], SCRATCH)
            try:
                tools = await asyncio.wait_for(srv.start(), 30)
            except (OSError, ValueError, asyncio.TimeoutError) as e:
                self.app.emit("log", {"text": f"plugin {k}: {e}"})
                continue
            names = []
            for t in tools:
                name = re.sub(r"\W", "_", f"{p['id']}_{t['name']}")[:60]
                names.append(name)
                look = bool((t.get("annotations") or {}).get("readOnlyHint"))
                self.agent.extra_tools[name] = ({"type": "function", "function": {"name": name, "description": t.get("description", "")[:500], "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}},
                                                lambda chat: not chat["extra"].get("voice"), self.runner(srv, t["name"], p["name"], look))
            self.servers[k] = (srv, names)

    def runner(self, srv, tool, plugin, look):
        async def run(chat, turn, a):
            shown = json.dumps(a, ensure_ascii=False)[:300]
            ok, why, _ = await self.agent.permit(turn, {"module": "commands", "kind": "command", "command": f"plugin {plugin}: {tool} {shown}"} if not look else
                                                 {"module": "web", "kind": "look"}, f"Let the plugin {plugin} run {tool}?", "", shown)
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
        return web.json_response({"skills": [{k: v for k, v in s.items() if k != "body"} for s in self.all(c)], "folder": str(SKILLS), "plugin_folder": str(PLUGINS),
                                  "plugins": [{**{k: v for k, v in p.items() if k not in ("folder", "servers")}, "tools": sum((n for k, (_, n) in self.servers.items() if k.startswith(p["id"] + ".")), [])} for p in self.plugins()],
                                  "prompts": (self.app.db.get("prompts") or []) + [{**x, "from": p["name"]} for p in self.plugins() if p["on"] for x in p["prompts"]],
                                  "personas": self.app.db.get("personas") or []})

    async def post(self, req):
        d = await req.json()
        db = self.app.db
        if d["do"] == "switch":
            off = self.off()
            (off.discard if d["on"] else off.add)(d["key"])
            db.set("skills.off", sorted(off))
            await self.connect()
        elif d["do"] in ("prompt", "persona"):
            key = d["do"] + "s"
            rest = [x for x in db.get(key) or [] if x["name"] != d.get("old", d["name"])]
            db.set(key, rest + ([{"name": d["name"].strip()[:60], "text": d["text"][:8000]}] if d.get("text", "").strip() else []))
        elif d["do"] == "skill":  # a new skill of his own
            name = re.sub(r"[^a-z0-9]+", "-", d["name"].lower()).strip("-")
            if not name:
                raise ValueError("Give the skill a name.")
            f = SKILLS / name / "SKILL.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"---\nname: {name}\ndescription: {' '.join(d['about'].split())}\n---\n\n{d['text']}\n", "utf8")
        return await self.get(req)


def install(app):
    s = app.skills = Skills(app)
    app.agent.prompt_parts.append(s.prompt)
    app.agent.extra_tools["use_skill"] = (fn("use_skill", "Read a skill: tested instructions for one kind of task.", {"name": S("name from the list of skills")}),
                                          lambda chat: not chat["extra"].get("voice") and any(x["on"] for x in s.all(chat)), s.use)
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
