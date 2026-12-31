"""Skills, plugins, helpers, the prompt library, personas and the user's own instructions. A skill is a folder with SKILL.md; a plugin is a folder with
plugin.json, or a plugin of Claude Code as it is (.claude-plugin/plugin.json); it brings skills, prompts, helpers and tools (MCP servers, run in the sandbox)."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
from pathlib import Path

from aiohttp import web

import claudefiles as cf
import guard
import me
from claudefiles import front  # noqa: F401
import tools as toolset
from hw import NO_WINDOW
from paths import DATA, LOGS, PYTHON, ROOT, SCRATCH, tool_env
from sandbox import open_own
from tools import S, fn

SKILLS, PLUGINS = Path(os.environ.get("VOSA_SKILLS") or ROOT / "skills"), Path(os.environ.get("VOSA_PLUGINS") or ROOT / "plugins")
HELPERS = Path(os.environ.get("VOSA_HELPERS") or ROOT / "helpers")
STARTER = Path(os.environ.get("VOSA_STARTER") or ROOT / "starter")  # the skills and plugins that come with VOSA
LIST = 6000  # characters: all descriptions of skills together, because the model reads them in every chat
MINE = 8000  # characters: the user's own instructions, as much as the rules of a project get
TOOLS = 40_000  # characters: the tools of all plugins together, about 10,000 tokens in every chat
WAIT, FIRST = 300, 180  # seconds for one call, and for a start: npx fetches the program at the first one
RISKY = re.compile(r'[&|<>^%"\r\n]')  # what cmd.exe takes for its own language


def program(cmd, env):
    """The command as Windows can start it. A .cmd file runs in cmd.exe, which would cut an address at its & and run the rest as a command; npx and npm start without it."""
    if cmd[0].lower() in ("python", "python3", "py", "python.exe"):
        return [str(PYTHON), *cmd[1:]]
    exe = shutil.which(cmd[0], path=env["PATH"])
    if not exe and (exe := shutil.which(cmd[0])):  # one that is installed on this PC, like uvx or docker
        env["PATH"] += os.pathsep + str(Path(exe).parent)
    if not exe:
        raise ValueError(f"The program {cmd[0]} is not on this PC. Install it, then try again.")
    if exe.lower().endswith((".cmd", ".bat")):
        name = Path(exe).stem.lower()
        js, node = Path(exe).parent / f"node_modules/npm/bin/{name}-cli.js", shutil.which("node", path=env["PATH"])
        if name in ("npx", "npm") and js.is_file() and node:
            return [node, str(js), *cmd[1:]]
        if any(RISKY.search(x) for x in cmd[1:]):
            raise ValueError(f"{cmd[0]} cannot be started safely with these signs in its arguments: & | < > ^ % \"")
    return [exe, *cmd[1:]]


def tidy(s, root, deep=0, busy=()):
    """A tool's parameters in the form the model server can read. It refuses the whole chat for one bad line, so a bad schema raises here and the tool gets an open one."""
    if s is True:
        return {}
    if not isinstance(s, dict) or deep > 12:
        raise ValueError("not a schema")
    out = {}
    if isinstance(s.get("description"), str):
        out["description"] = s["description"][:300]
    if isinstance(s.get("$ref"), str):
        at = root
        if s["$ref"] in busy:  # it names itself: open from here on
            return out
        busy = (*busy, s["$ref"])
        if not s["$ref"].startswith("#/"):
            raise ValueError("a reference to somewhere else")
        for k in s["$ref"][2:].split("/"):
            at = at[k.replace("~1", "/").replace("~0", "~")]
        if not isinstance(at, dict) or at is s:
            raise ValueError("a broken reference")
        return {**tidy(at, root, deep + 1, busy), **out}  # put in place
    t = s.get("type")
    kinds = ("object", "array", "string", "number", "integer", "boolean", "null")
    if t is not None:
        if not (t in kinds if isinstance(t, str) else isinstance(t, list) and t and all(isinstance(x, str) and x in kinds for x in t)):
            raise ValueError("an unknown type")
        out["type"] = t
    if isinstance(s.get("enum"), list) and s["enum"]:
        out["enum"] = s["enum"][:100]
    if "const" in s:
        out["const"] = s["const"]
    for k in ("anyOf", "oneOf", "allOf"):
        if isinstance(s.get(k), list) and s[k]:
            out[k] = [tidy(x, root, deep + 1, busy) for x in s[k]]
    if "properties" in s:
        out["properties"] = {str(k): part(v, root, deep + 1, busy) for k, v in s["properties"].items()}
        need = s.get("required")
        if isinstance(need, list) and (need := [x for x in need if isinstance(x, str) and x in out["properties"]]):
            out["required"] = need
    if isinstance(s.get("items"), (dict, bool)):
        out["items"] = part(s["items"], root, deep + 1, busy)
    elif t == "array":
        out["items"] = {}
    if isinstance(s.get("additionalProperties"), dict) and s["additionalProperties"]:
        out["additionalProperties"] = part(s["additionalProperties"], root, deep + 1, busy)
    return out


def part(s, root, deep, busy):
    """One field: a bad one is open, and the others keep what they say."""
    try:
        return tidy(s, root, deep, busy)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        about = s.get("description") if isinstance(s, dict) else None
        return {"description": about[:300]} if isinstance(about, str) else {}


def params(t):
    try:
        out = tidy(t.get("inputSchema") or {}, t.get("inputSchema") or {})
        if out.get("type", "object") == "object" and len(json.dumps(out)) < TOOLS // 2:
            return {"properties": {}, **out, "type": "object"}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return {"type": "object", "properties": {}}


def said(r):
    """What a tool answered, as text."""
    out = []
    for c in r.get("content") if isinstance(r.get("content"), list) else []:
        if not isinstance(c, dict):
            out.append(str(c))
        elif isinstance(c.get("text"), str):
            out.append(c["text"])
        elif isinstance(c.get("resource"), dict):
            x = c["resource"]
            out.append(f"{x.get('uri', '')}\n{x['text']}".strip() if isinstance(x.get("text"), str) else f"(a file that is no text: {x.get('uri', '')})")
        elif c.get("type") == "resource_link":
            out.append(f"{c.get('name') or 'Link'}: {c.get('uri', '')} {c.get('description') or ''}".strip())
        else:
            out.append(f"({c.get('type')}, which cannot be shown here)")
    if not out and r.get("structuredContent") is not None:
        out = [json.dumps(r["structuredContent"], ensure_ascii=False)]
    return "\n".join(out)


class Mcp:
    """One tool server of a plugin: JSON lines over stdin and stdout, at Low integrity."""

    def __init__(self, name, cmd, cwd, env=None):
        self.name, self.cmd, self.cwd, self.env, self.proc, self.n, self.wait, self.over = name, cmd, cwd, env or {}, None, 0, {}, False
        self.log = LOGS / "app" / f"plugin-{re.sub(r'[^A-Za-z0-9.-]+', '_', name)[:80]}.log"

    @property
    def dead(self):
        return self.over or not self.proc or self.proc.returncode is not None

    async def start(self):
        await open_own()
        env = {**tool_env(), **self.env}
        cmd = program(self.cmd, env)
        with open(self.log, "wb") as log:
            self.proc = await asyncio.create_subprocess_exec(str(PYTHON), "-I", str(Path(__file__).parent / "lowrun.py"), *cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env, cwd=str(self.cwd),
                                                             creationflags=NO_WINDOW, limit=2**24)
        self.reader = asyncio.create_task(self._read())
        await self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "VOSA", "version": "1"}}, FIRST)
        await self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools, more = [], {}
        while len(tools) < 500:
            r = await self.ask("tools/list", more)
            tools += [t for t in r.get("tools") or [] if isinstance(t, dict) and isinstance(t.get("name"), str) and t["name"]]
            if not r.get("nextCursor"):
                break
            more = {"cursor": r["nextCursor"]}
        return tools

    async def _read(self):
        why = ""
        try:
            while line := await self.proc.stdout.readline():
                try:
                    m = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(m, dict):
                    continue
                if "method" in m:  # the server asks VOSA something; its numbers have nothing to do with ours
                    if "id" in m:
                        await self.send({"jsonrpc": "2.0", "id": m["id"], **({"result": {}} if m["method"] == "ping" else {"error": {"code": -32601, "message": "not supported"}})})
                    continue
                f = self.wait.pop(m.get("id"), None) if isinstance(m.get("id"), int) else None
                if f and not f.done():
                    f.set_result(m)
        except ValueError:
            why = "Its answer was too long."
        except (OSError, RuntimeError):
            pass
        self.close(why or "It stopped." + self.last())

    def last(self):
        """The end of its log says most often why."""
        try:
            lines = [x.strip() for x in cf.text_of(self.log)[-4000:].splitlines() if x.strip()]
            return f" It said: {lines[-1][:200]}" if lines else ""
        except OSError:
            return ""

    def close(self, why="It was stopped."):
        self.over = True
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        for f in self.wait.values():
            f.done() or f.set_result({"error": {"message": why}})
        self.wait.clear()

    async def send(self, m):
        try:
            self.proc.stdin.write((json.dumps(m) + "\n").encode())
            await self.proc.stdin.drain()
        except (OSError, RuntimeError):
            await asyncio.sleep(.1)  # the reader sees the end and says why
            raise ValueError("It stopped." + self.last()) from None

    async def ask(self, method, params, timeout=60):
        self.n += 1
        n, f = self.n, asyncio.get_running_loop().create_future()
        self.wait[n] = f
        try:
            await self.send({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
            r = await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            self.close()  # it may hang for good; the next call starts it anew
            raise ValueError(f"It did not answer within {timeout} seconds and was stopped.") from None
        except asyncio.CancelledError:  # Stop: the server can stop this work too
            if not self.dead and method != "initialize":
                self.proc.stdin.write((json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}}) + "\n").encode())
            raise
        finally:
            self.wait.pop(n, None)
        if r.get("error") is not None:
            e = r["error"]
            raise ValueError(str(e.get("message") or "The plugin reports an error.") if isinstance(e, dict) else str(e))
        if not isinstance(r.get("result"), dict):
            raise ValueError("The plugin sent an answer without a result.")
        return r["result"]


class Skills:
    def __init__(self, app):
        self.app, self.agent = app, app.agent
        self.cut = {}  # (plugin, server): how many of its tools found no room
        self.signs = {}  # what each was last started with
        self.servers, self.state, self.starting, self.own, self.seen = {}, {}, {}, {}, (0, [])  # the first three by (plugin, server); own: the tools given to the agent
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

    def plugins(self, fresh=False):
        """What is there now. The files are read again after two seconds at the latest, not three times for every message."""
        off, on = self.off(), set(self.app.db.get("skills.on") or [])
        if fresh or time.monotonic() - self.seen[0] > 2 or os.environ.get("VOSA_TEST"):
            found = {d.name: (d, src) for root, src in ((STARTER / "plugins", "VOSA"), (PLUGINS, "yours")) if root.is_dir() for d in sorted(root.iterdir()) if d.is_dir() and not d.name.endswith(".new") and cf.manifest(d)}
            rows = []
            for i, (d, src) in found.items():
                try:
                    p = cf.plugin(d)
                except Exception as e:
                    line = f" (line {e.lineno})" if isinstance(e, json.JSONDecodeError) else ""
                    p = {"id": i, "name": i, "about": f"There is a mistake in its plugin.json{line}, so it cannot be used.", "folder": d, "servers": {}, "prompts": [], "styles": [], "skills": [], "agents": [], "left": [], "default": False, "vault": "", "broken": True}
                if src != "VOSA" and p["name"].strip().lower() in ("vosa", "yours", "this project"):
                    p["name"] = f"{i} (plugin)"  # the page says by this name where a thing comes from
                rows.append({**p, "from": src})
            self.seen = time.monotonic(), rows
        return [{**p, "on": not p.get("broken") and f"plugin:{p['id']}" not in off and (p["default"] or f"plugin:{p['id']}" in on), "runs": f"servers:{p['id']}" not in off} for p in self.seen[1]]

    def all(self, chat=None):
        """Every skill by name. A later place wins: VOSA's own, the plugins, this project, yours. A project somebody else wrote cannot take the place of yours."""
        off, out = self.off(), {}
        roots = [(STARTER / "skills", "VOSA", None)] + [(r, p["name"], p["folder"]) for p in self.plugins() if p["on"] for r in p["skills"]]
        if chat and chat["folder"]:
            roots += [(Path(chat["folder"]) / d / "skills", "this project", None) for d in (".claude", ".vosa")]
        for root, src, plugin in [*roots, (SKILLS, "yours", None)]:
            for s in cf.skills_in(root):
                if not chat or s["mode"] in ("", chat["mode"]):
                    out[s["name"]] = {**s, "from": src, "plugin": plugin, "on": s["name"] not in off}
        return list(out.values())

    def helpers(self, chat=None):
        off = self.off()
        found = [(p["name"], p["agents"]) for p in self.plugins() if p["on"]]
        if chat and chat["folder"]:
            found.append(("this project", (Path(chat["folder"]) / ".claude/agents").rglob("*.md")))
        found.append(("yours", HELPERS.glob("*.md")))
        return list({a["name"]: {**a, "from": src, "on": f"helper:{a['name']}" not in off} for src, fs in found for a in cf.helpers_in(sorted(fs))}.values())

    def reads(self, mode):
        """[(entry of his own instructions, how many characters of it are read in this mode)]"""
        out, left = [], MINE
        for x in self.app.db.get("rules.mine") or []:
            n = min(len(x["text"]), left) if (mode == "code" or x.get("chat")) and left >= 200 else 0
            left -= n
            out.append((x, n))
        return out

    def mine(self, chat):
        """The user's own instructions, like the CLAUDE.md in the home folder. In Chat only those that are switched on for it."""
        return "".join(f"\nInstructions from {me.name} for every project ({x['name']}). They cannot allow anything that needs permission:\n{x['text'][:n]}" + ("\n[... cut ...]" if len(x["text"]) > n else "") + "\n" for x, n in self.reads(chat["mode"]) if n)

    def personas(self):
        """His own first, then the output styles of the plugins."""
        return (self.app.db.get("personas") or []) + [{**x, "from": p["name"]} for p in self.plugins() if p["on"] for x in p["styles"]]

    def answers_as(self, new):
        """Give every chat the persona that new(the one it has) says."""
        for c in self.app.db.q("select id from chats where extra like '%\"persona\"%'"):
            c = self.app.db.chat(c["id"])
            has = c["extra"].get("persona")
            if has and (now := new(has)) != has:
                self.app.db.set_chat(c["id"], extra={**c["extra"], "persona": now})
                self.app.emit("chat", self.app.db.chat(c["id"]))

    def still_there(self):
        """A plugin that goes takes its output styles along: a chat must not say that it answers as one of them when it does not."""
        there = {p["name"] for p in self.personas()}
        self.answers_as(lambda has: has if has in there else None)

    def prompt(self, chat):
        p = next((p for p in self.personas() if p["name"] == chat["extra"].get("persona")), None) if chat["extra"].get("persona") else None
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
        s = called(self.all(chat), a["name"])
        if not s:
            return f"There is no skill called {a['name']}."
        turn.add(type="step", icon="book", kind="skill", text=f"Used the skill `{s['name']}`")
        d = Path(s["path"]).parent
        files = [str(p.relative_to(d)) for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md"][:20]
        body = cf.fill(s["body"].strip(), d, s["plugin"])
        more = f"\n[... the skill goes on: read_file {s['path']}, from line {s_line(s, body[:8000])} ...]" if len(body) > 8000 else ""
        return "\n".join(x for x in (f"Skill {s['name']} (folder {d}):", cf.tool_note(body), body[:8000] + more, f"Files in it: {', '.join(files)}" if files else "") if x)

    async def call(self, chat, turn, a):
        h = called(self.helpers(chat), a["name"])
        if not h:
            return f"There is no helper called {a['name']}. There are: {', '.join(x['name'] for x in self.helpers(chat) if x['on'])}."
        text = cf.fill(h["text"], Path(h["path"]).parent)
        note = cf.tool_note(text)
        return await self.agent._subagent(chat, turn, {"role": h["name"], "task": str(a["task"])}, how=text[:12000] + (f"\n{note}" if note else ""), can=h["can"])

    # ---------- tool servers ----------
    def wanted(self):
        """{(plugin, server): (plugin, its command, how both look as text)} of everything that should run now."""
        return {(p["id"], n): (p, c, json.dumps([str(p["folder"]), p["vault"], c])) for p in self.plugins() if p["on"] and p["runs"] for n, c in p["servers"].items()}

    def locked(self, c):
        vault = getattr(self.app, "vault", None)
        return "${vault:" in json.dumps(c) and not (vault and vault.open)

    def drop(self, k):
        t, had = self.starting.pop(k, None), self.servers.pop(k, None)
        if t:
            t.cancel()  # begin() ends its program
        if had:
            had["srv"].close()
        return had["srv"] if had else None

    async def halt(self, plugin):
        """End the programs of one plugin and wait until they are gone: Windows keeps their folder until then."""
        gone = [self.drop(k) for k in {*self.servers, *self.starting} if k[0] == plugin]
        self.seen = (0, [])
        self.offer()
        for srv in gone:
            if srv and srv.proc:
                try:
                    await asyncio.wait_for(srv.proc.wait(), 5)
                except asyncio.TimeoutError:
                    pass

    async def connect(self):
        """Start the tool servers of the plugins that are on, each by itself, and stop the others. What has to end ends at once, whatever still starts."""
        self.seen, self.since = (0, []), time.time()
        want = self.wanted()
        for k in {*self.servers, *self.starting}:
            now = self.servers.get(k)
            if k not in want or self.locked(want[k][1]) or (now["sign"] if now else self.signs.get(k)) != want[k][2] or now and now["srv"].dead:
                self.drop(k)
        self.state = {k: v for k, v in self.state.items() if k in want}
        self.offer()
        await asyncio.gather(*(self.awake(k) for k in want if k not in self.servers), return_exceptions=True)
        self.app.emit("skills", {})

    async def awake(self, k):
        """The server k, started if it does not run. Several can wait for the same start."""
        if k in self.servers and not self.servers[k]["srv"].dead:
            return self.servers[k]
        t = self.starting.get(k)
        if not t:
            t = self.starting[k] = asyncio.create_task(self.begin(k))
            t.add_done_callback(lambda t: self.starting.pop(k) if self.starting.get(k) is t else None)
        await asyncio.wait({t})
        if k not in self.servers and k in self.starting and self.starting[k] is not t:  # its command changed meanwhile
            await asyncio.wait({self.starting[k]})
        return self.servers.get(k)

    async def begin(self, k):
        p, c, sign = self.wanted().get(k) or (None,) * 3
        self.servers.pop(k, None)
        if not p:
            return
        if self.locked(c):
            self.state[k] = "locked"  # its password is in the vault; it starts when that is opened
            return
        self.state[k], self.signs[k], srv, ok = "starts", sign, None, False
        try:
            if c.get("broken"):
                raise ValueError(c["broken"])
            env, box = tool_env(), (self.app.vault.tokens().get("mcp") or {}).get(f"{p['vault'] or p['id']}.{k[1]}", {}) if "${vault:" in json.dumps(c) else {}
            x = lambda s: cf.expand(s, env, box, p["folder"])
            srv = Mcp(".".join(k), [x(c["command"]), *map(x, c["args"])], SCRATCH, {n: x(v) for n, v in c["env"].items()})
            tools = await asyncio.wait_for(srv.start(), 30 if p["from"] == "VOSA" else FIRST)
            self.servers[k], self.state[k], ok = {"srv": srv, "tools": tools, "plugin": p, "sign": sign}, "runs", True
        except asyncio.TimeoutError:
            self.state[k] = "failed: It did not answer in time." + srv.last()
        except Exception as e:
            self.state[k] = "failed: " + (str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}")
        finally:
            if srv and not ok:  # also when the start was called off
                srv.close()
        if not ok:
            self.app.emit("log", {"text": f"plugin {'.'.join(k)}: {self.state[k]}"})
        self.offer()
        self.app.emit("skills", {})

    def offer(self):
        """Give the tools of all running servers to the agent, always in the same order: the saved start of a chat counts only for exactly the same list."""
        tools = self.agent.extra_tools
        for n, x in self.own.items():
            if tools.get(n) is x:
                del tools[n]
        self.own, self.cut, left, rows, taken = {}, {}, TOOLS, {}, set()
        ours = {t["function"]["name"] for mode in ("chat", "code") for t in toolset.for_chat(mode, {})} | set(tools)
        for k in sorted(self.servers):
            s, rows[k] = self.servers[k], []
            p = s["plugin"]
            for t in s["tools"]:
                name = re.sub(r"\W", "_", f"{p['id']}_{k[1]}_{t['name']}" if len(p["servers"]) > 1 else f"{p['id']}_{t['name']}", flags=re.A)
                if len(name) > 60 or name in ours or name in taken or name.startswith(("browser_", "desktop_")):  # never the name of another tool
                    name = f"{'p_' + name if len(name) <= 50 else name[:50]}_{hashlib.sha1(json.dumps([*k, t['name']]).encode()).hexdigest()[:6]}"
                if name in taken:  # the same tool twice in one list
                    continue
                taken.add(name)
                about = t.get("description") if isinstance(t.get("description"), str) else ""
                schema = {"type": "function", "function": {"name": name, "description": about[:500], "parameters": params(t)}}
                look = isinstance(t.get("annotations"), dict) and t["annotations"].get("readOnlyHint") is True
                rows[k].append((name, len(json.dumps(schema, ensure_ascii=False)), (schema, lambda chat: not chat["extra"].get("voice"), self.runner(k, t["name"], p, look))))
        for k in sorted(rows, key=lambda k: (sum(x[1] for x in rows[k]), k)):  # the small ones find room first, so that one with hundreds of tools does not push out the others
            fits = []
            for x in rows[k]:
                if x[1] > left:
                    continue
                left -= x[1]
                fits.append(x)
            self.cut[k], rows[k] = len(rows[k]) - len(fits), fits
        for k, xs in rows.items():
            self.servers[k]["names"] = [x[0] for x in xs]
            for name, _, tool in xs:
                tools[name] = self.own[name] = tool

    async def ready(self, chat, turn, message):
        """The tool servers get 15 seconds from their start, not from each message: a tool that arrives after the first message makes the model read the whole chat again at the second,
        but one that hangs may take three minutes until it is given up."""
        left = self.since + 15 - time.time()
        if left > 0 and (wait := {*self.starting.values(), *([self.app.plug] if getattr(self.app, "plug", None) else [])}):
            await asyncio.wait(wait, timeout=left)

    def runner(self, k, tool, p, look):
        async def run(chat, turn, a):
            whole = json.dumps(a, ensure_ascii=False)
            shown = whole if len(whole) <= 1500 else f"{whole[:1000]}\n[... {len(whole) - 1400} more characters ...]\n{whole[-400:]}"
            title = f"Let the plugin {p['name']} run {tool}?"
            if not look:
                acts = [({"module": "commands", "kind": "command", "command": f"plugin {p['name']}: {tool} {whole}", "who": [*k, tool]}, title, shown)]
            else:
                files = await asyncio.to_thread(guard.files_named, a, [chat["folder"] or guard.OUTPUT, SCRATCH])  # the same question as for read_file
                acts = [({"module": "files", "kind": "read", "paths": files}, f"Let the plugin {p['name']} read this file?", "\n".join(files)[:1500])] if files else []
                if p["from"] != "VOSA":  # it may look on the web; those that come with VOSA stay on this PC
                    acts.append(({"module": "web", "kind": "look"}, title, shown))
            for act, ask, mono in acts:
                ok, why, _ = await self.agent.permit(turn, act, ask, "", mono)
                if not ok:
                    return why
            try:
                s = await self.awake(k)
                if not s:
                    raise ValueError(self.state.get(k, "It is switched off.").removeprefix("failed: "))
                r = await s["srv"].ask("tools/call", {"name": tool, "arguments": a}, WAIT)
            except ValueError as e:
                raise ValueError(f"The plugin {p['name']} could not do this. {e}") from e
            text = said(r)
            turn.add(type="step", icon="layers", kind="plugin", text=f"`{tool}` from {p['name']}", detail=text[:4000], status="failed" if r.get("isError") else "done")
            return text or "(The tool gave no text back.)"
        return run

    # ---------- routes ----------
    def state_of(self, k):
        s = self.servers.get(k)
        return "stopped" if s and s["srv"].dead else self.state.get(k, "off")

    async def get(self, req):
        if req.query.get("read"):  # one of his own, to change it
            return web.json_response({"whole": cf.text_of(self.own_skill(req.query["read"])["path"], 1_000_000)})
        c = self.app.db.chat(req.query["chat"]) if req.query.get("chat") else {"folder": req.query.get("folder") or None, "mode": req.query["mode"], "extra": {}} if req.query.get("mode") else None
        ps = self.plugins(True)
        shown = lambda p: {**{k: v for k, v in p.items() if k not in ("folder", "servers", "skills", "agents", "prompts", "styles", "default", "vault")}, "servers": [{"name": n, "state": self.state_of((p["id"], n)), "cut": self.cut.get((p["id"], n), 0)} for n in p["servers"]],
                           "tools": [n for k in sorted(self.servers) if k[0] == p["id"] for n in self.servers[k].get("names", [])]}
        less = lambda x: {k: v for k, v in x.items() if k not in ("body", "plugin", "text")}
        return web.json_response({"skills": [less(s) for s in self.all(c)], "folder": str(SKILLS), "plugin_folder": str(PLUGINS), "helpers": [less(h) for h in self.helpers(c)],
                                  "plugins": [shown(p) for p in ps], "mine": [{**x, "read": n, "tokens": round(n / 4)} for x, n in self.reads("code")], "cap": MINE, "tool_tokens": sum(len(json.dumps(x[0], ensure_ascii=False)) for x in self.own.values()) // 4,
                                  "prompts": (self.app.db.get("prompts") or []) + [{**x, "from": p["name"]} for p in ps if p["on"] for x in p["prompts"]] + self.project_prompts(c),
                                  "personas": self.personas()})

    def own_skill(self, name):
        s = next((s for s in self.all() if s["name"] == name and s["from"] == "yours"), None)
        if not s or Path(s["path"]).stat().st_size > 900_000:
            raise ValueError("Only a skill that you added yourself can be changed here.")
        return s

    def project_prompts(self, chat):
        return [{"name": c["name"], "text": c["text"], "from": "this project"} for c in cf.commands_in(Path(chat["folder"]) / ".claude/commands")] if chat and chat["folder"] else []

    async def post(self, req):
        d = await req.json()
        db, do = self.app.db, d["do"]
        name = " ".join(str(d.get("name") or "").split())[:60]
        if do == "switch":
            self.switch(d["key"], bool(d["on"]))
            if d["key"].startswith("plugin:") and not d["on"]:
                self.still_there()
        if do == "retry" or do == "switch" and d["key"].startswith(("plugin:", "servers:")):
            self.app.plug = asyncio.create_task(self.connect())
            await asyncio.wait({self.app.plug}, timeout=1)  # a slow one goes on by itself; the page hears of it
        elif do in ("prompt", "persona", "mine"):  # the order stays; an empty text deletes
            key = {"prompt": "prompts", "persona": "personas", "mine": "rules.mine"}[do]
            rows, old = db.get(key) or [], d.get("old", name)
            now = next((x for x in rows if x["name"] == old), None)
            text = str(d["text"]) if "text" in d else (now or {}).get("text", "")
            if not name:
                raise ValueError("Give it a name.")
            if len(text) > 200_000:
                raise ValueError("This text is too long. 200,000 characters are the most.")
            if text.strip() and any(x["name"] == name for x in rows) and (old != name or d.get("new")):
                raise ValueError(f"There is already one called {name}. Choose another name.")
            new = {"name": name, "text": text, **({"chat": bool(d.get("chat", (now or {}).get("chat")))} if do == "mine" else {})}
            db.set(key, [x for x in ([new if x is now else x for x in rows] if now else [*rows, new]) if x["text"].strip()])
            if do == "persona" and now and (old != name or not text.strip()):  # the chats that use it come along
                self.answers_as(lambda has: (name if text.strip() else None) if has == old else has)
        elif do == "remove":  # out of the window; the files wait in the data folder
            kind, _, name = d["key"].partition(":")
            row = next((x for x in {"skill": self.all, "plugin": self.plugins, "helper": self.helpers}[kind]() if (x["id"] if kind == "plugin" else x["name"]) == name and x["from"] == "yours"), None)
            if not row:
                raise ValueError("Only what you added yourself can be removed.")
            src = {"skill": lambda: Path(row["path"]).parent, "plugin": lambda: row["folder"], "helper": lambda: Path(row["path"])}[kind]()
            if kind == "plugin":  # its programs hold the folder open
                self.switch(d["key"], False)
                await self.halt(name)
            to = DATA / "removed" / f"{time.strftime('%Y%m%d-%H%M%S')}-{src.name}"
            to.parent.mkdir(parents=True, exist_ok=True)
            for n in range(20):
                try:
                    await asyncio.to_thread(shutil.move, str(src), str(to))
                    break
                except PermissionError:
                    if n == 19:
                        raise ValueError("Another program is using its files. Close it and try again.") from None
                    await asyncio.sleep(.15)
            vault = getattr(self.app, "vault", None)
            if kind == "plugin" and row["vault"] and vault and vault.open:  # its passwords go too
                vault.put("mcp", {k: v for k, v in (vault.tokens().get("mcp") or {}).items() if not k.startswith(row["vault"] + ".")})
            gone = {"skill": (name,), "helper": (d["key"],), "plugin": (d["key"], f"servers:{name}")}[kind]
            for k in ("skills.off", "skills.on"):
                db.set(k, [x for x in db.get(k) or [] if x not in gone])
            self.seen = (0, [])
            if kind == "plugin":
                self.still_there()
        elif do == "skill" and "old" in d:
            s, text = self.own_skill(d["old"]), str(d["whole"]).strip() + "\n"
            h = cf.front(text)[0]
            new = cf.words(h.get("name")).strip() or Path(s["path"]).parent.name
            if not text.startswith("---") or not cf.words(h.get("description")).strip():
                raise ValueError("It has to begin with --- and the lines name: and description:, then --- again.")
            if new != s["name"] and any(x["name"].lower() == new.lower() and x["from"] == "yours" and x["path"] != s["path"] for x in self.all()):
                raise ValueError(f"There is already a skill called {new}. Choose another name.")
            f = Path(s["path"])
            f.with_name("SKILL.md.new").write_text(text, "utf8", newline="\n")
            os.replace(f.with_name("SKILL.md.new"), f)
            db.set("skills.off", [new if x == s["name"] else x for x in db.get("skills.off") or []])
        elif do == "skill":  # a new skill of his own
            slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()).strip("-") or re.sub(r"\W+", "-", name.lower()).strip("-")
            slug = f"{slug}-skill" if re.fullmatch(r"con|prn|aux|nul|(com|lpt)\d", slug) else slug  # Windows keeps these names for itself
            about, text = " ".join(str(d.get("about") or "").split()), str(d.get("text") or "").strip()
            if not slug or not about or not text:
                raise ValueError("A skill needs a name, a sentence that says when to use it, and instructions.")
            f = SKILLS / slug / "SKILL.md"
            if f.parent.exists() or any(s["name"].lower() == slug and s["from"] == "yours" for s in self.all()):
                raise ValueError(f"There is already a skill called {slug}. Choose another name.")
            f.parent.mkdir(parents=True)
            f.write_text(f"---\nname: {json.dumps(slug)}\ndescription: {json.dumps(about, ensure_ascii=False)}\n---\n\n{text}\n", "utf8", newline="\n")
        return await self.get(req)


def called(rows, name):
    """The one that is meant: by its name, or by the way Claude Code writes those of a plugin (superpowers:write-plans)."""
    name = str(name).strip().lstrip("/@").lower()
    on = {x["name"].lower(): x for x in rows if x["on"]}
    return on.get(name) or on.get(name.rpartition(":")[2])


def listing(rows):
    """One line for each, all of them within the same room: with many, each description gets shorter instead of the last ones being dropped."""
    names = sum(len(x["name"]) + 5 for x in rows)
    n = min(300, (LIST - names) // len(rows))
    cut = lambda t: t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " ..."
    if n >= 25:
        return "\n".join(f"- {x['name']}: {cut(x['about'])}" for x in rows)
    out = ", ".join(x["name"] for x in rows)
    return out if len(out) <= LIST else out[:LIST].rsplit(",", 1)[0] + f", and more ({len(rows)} in all)"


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
        for k in {*s.servers, *s.starting}:
            s.drop(k)
        await asyncio.sleep(0)  # a start that was called off ends its program now
    app.web.on_startup.append(start)
    app.web.on_cleanup.append(stop)
