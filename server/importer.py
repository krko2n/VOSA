"""Bring over a setup from Claude Code: skills, commands, sub-agents, plugins, tool servers, output styles and CLAUDE.md. It reads the folder of Claude Code
on this PC, any other folder, or a public GitHub repository, shows what it found, and copies only what was ticked. The source is never changed."""
import asyncio
import errno
import json
import os
import re
import shutil
import stat
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import unquote

import aiohttp
from aiohttp import web

import claudefiles as cf
import skills
from guard import SECRET_FILE
from paths import DATA, TEMP

BUILD = TEMP / "build"  # a copy is put together here; only a finished one gets into skills or plugins
SECRETS = re.compile(r"^\.env(\.(?!example|sample|template|dist)|$)|^secrets?\.(json|ya?ml|toml|txt)$|^\.(netrc|npmrc|pypirc|git-credentials)$", re.I)
FETCHED = TEMP / "import"
GITHUB = (os.environ.get("VOSA_FAKE_GITHUB") if os.environ.get("VOSA_TEST") else None) or "https://codeload.github.com"
REPO = re.compile(r"(?:(?:https?://)?(?:www\.)?github\.com/|git@github\.com:)?([A-Za-z0-9][\w.-]*)/([\w.-]+?)(?:\.git)?(?:/(?:tree|blob)/([^/\s]+)(?:/(\S*))?)?/?$", re.I)
MOST_FILES, MOST_BYTES, MOST_ZIP = 8000, 200_000_000, 120_000_000
KINDS = ("skill", "command", "helper", "plugin", "server", "mine", "style")
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)$", re.I)


def safe(name):
    """A folder or file name that Windows accepts."""
    s = re.sub(r"[^\w.-]+", "-", str(name))[:80].strip("-.")[:60].rstrip("-.") or "item"
    return s + "-1" if RESERVED.match(s.split(".")[0]) else s


def home():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(os.environ.get("USERPROFILE") or Path.home()) / ".claude")


def files_of(d, packages=False, links=False, skip=()):
    """([(name inside d, path)] of what would be copied, what stays behind in words). packages: a plugin may need its node_modules to run. links: in his own folder a link stands for its file."""
    out, kept, size, left, tied = [], 0, 0, False, 0
    for base, dirs, names in os.walk(d):
        left |= not packages and "node_modules" in dirs
        tied += sum(x not in cf.SKIP and ((Path(base) / x).is_symlink() or (Path(base) / x).is_junction()) for x in dirs)
        dirs[:] = sorted(x for x in dirs if (x not in cf.SKIP or packages and x == "node_modules") and not (Path(base) / x).is_symlink() and not (Path(base) / x).is_junction() and Path(base) / x not in skip)
        for n in sorted(names):
            p = Path(base) / n
            if n == ".in_use":
                continue
            if p.is_symlink() and not (links and p.is_file() and not SECRETS.search(p.resolve().name) and not SECRET_FILE.search(p.resolve().name)):
                tied += 1
                continue
            if SECRETS.search(n) or SECRET_FILE.search(n) and p.suffix.lower() not in (".md", ".py", ".js", ".ts", ".mjs", ".cjs") and "node_modules" not in p.parts:
                kept += 1
                continue
            size += p.stat().st_size
            out.append((p.relative_to(d).as_posix(), p))
            if len(out) > MOST_FILES or size > MOST_BYTES:
                if packages:
                    return files_of(d, False, links, skip)
                raise ValueError("It is too big to bring over.")
    return out, " · ".join(x for x in (f"{kept} file{'s' if kept > 1 else ''} that may hold secrets stay{'' if kept > 1 else 's'} behind" if kept else "", "comes without its node_modules folder" if left else "", f"{tied} link{'s' if tied > 1 else ''} to other places left out" if tied else "") if x)


def same(files, to):
    """Whether the folder 'to' holds exactly these files. A manifest that VOSA wrote itself does not count."""
    have = {p.relative_to(to).as_posix(): p for p in to.rglob("*") if p.is_file()} if to.is_dir() else {}
    names, own = {n for n, _ in files}, ".claude-plugin/plugin.json"
    if own in have and own not in names and "plugin.json" not in names:
        del have[own]
    return have.keys() == names and all(p.stat().st_size == have[n].stat().st_size and p.read_bytes() == have[n].read_bytes() for n, p in files)


def closed(d, h):
    """The licence of Anthropic's own document skills allows them only inside Claude."""
    if re.search(r"proprietary", cf.words(h.get("license")), re.I):
        return True
    f = next((x for x in (d / "LICENSE.txt", d / "LICENSE", d / "LICENSE.md") if x.is_file()), None)
    t = cf.text_of(f)[:6000] if f else ""
    return "Anthropic" in t and bool(re.search(r"all rights reserved", t, re.I)) and not re.search(r"apache license|\bMIT\b", t, re.I)


def read_json(f):
    try:
        d = json.loads(cf.text_of(f, 100_000_000))  # .claude.json also keeps the history and gets big
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def table(v):
    return v if isinstance(v, dict) else {}


class Found:
    """What one source holds. items: {id: item}; left: what stays behind, with the reason. trusted: it is his own folder, not a repository of somebody else."""

    def __init__(self, app, root, trusted, lost=(), name=""):
        self.app, self.root, self.trusted, self.items, self.left, self.goals = app, Path(root), trusted, {}, [], {}
        self.lost, self.name, self.links = lost, name or self.root.name, trusted and home() in (self.root, self.root / ".claude")  # lost: files of the download whose names this PC does not take
        if skills.PLUGINS != skills.STARTER / "plugins" and (skills.STARTER / "plugins").is_dir():  # a plugin of somebody else never takes the place of one that comes with VOSA
            self.goals = {(str(skills.PLUGINS), d.name.lower()): "VOSA" for d in (skills.STARTER / "plugins").iterdir()}
        db = app.db
        self.prompts = {x["name"]: x["text"] for x in db.get("prompts") or []}
        self.styles = {x["name"]: x["text"] for x in db.get("personas") or []}
        self.mine = {x["name"]: x["text"] for x in db.get("rules.mine") or []}
        yours = cf.skills_in(skills.SKILLS)
        self.folders = {s["name"].lower(): Path(s["path"]).parent for s in yours}
        self.files = {h["name"].lower(): Path(h["path"]) for h in cf.helpers_in(sorted(skills.HELPERS.glob("*.md")))}
        self.known = {s["name"].lower(): s["from"] for s in (app.skills.all() if hasattr(app, "skills") else []) if s["from"] != "yours"}

    def add(self, kind, name, about, state, tick=True, note="", **more):
        key, name = f"{kind}:{name}", str(name)
        had = self.items.get(key)
        if had:
            if (had.get("text"), had.get("src")) != (more.get("text"), more.get("src")) and (kind in ("command", "style", "mine", "server") and had["text"] != more["text"] or kind in ("skill", "plugin", "helper")):
                self.stay(name, "There are two with this name. The first one is in the list.")
            return
        self.items[key] = {"id": key, "kind": kind, "name": name, "about": about if len(about) <= 200 else about[:200].rsplit(" ", 1)[0] + " ...", "state": state, "tick": tick and state == "new" and self.trusted, "note": note, **more}

    def stay(self, name, why):
        if {"name": str(name), "why": why} not in self.left:
            self.left.append({"name": str(name), "why": why})

    def each(self, xs, do, name=lambda x: getattr(x, "name", str(x))):
        """do(x) for each; whatever is wrong with one of them does not stop the others."""
        for x in xs:
            try:
                do(x)
            except Exception as e:
                self.stay(name(x), str(e) if isinstance(e, ValueError) and str(e).endswith(".") else f"It could not be read ({type(e).__name__}).")

    def goal(self, root, name, key):
        """A place that nothing else has: Windows takes A-b and a-B for the same name, and two names can become the same one."""
        n, k = safe(name), 2
        while (self.goals.setdefault((str(root), n.lower()), key)) != key:
            n, k = f"{safe(name)[:55]}-{k}", k + 1
        return root / n

    @staticmethod
    def state(old, new):
        return "new" if old is None else "same" if old == new else "differs"

    # ---------- one kind each ----------
    def folder(self, kind, d, name, about, to, note="", **more):
        skip = more.get("skip") or ()
        files, kept = files_of(d, kind == "plugin", self.links, skip)
        if kind == "skill" and "skill.md" not in {n.lower() for n, _ in files}:  # Windows reads skill.md as well
            return self.stay(name, "Its SKILL.md is only a link to another place. Give the folder it points to.")
        st = "new" if not to.exists() else "same" if same(files, to) else "differs"
        lost = sum(p.is_relative_to(d) for p in self.lost)
        self.add(kind, name, about, st, note=" · ".join(x for x in (note, kept, f"{lost} file{'s are' if lost > 1 else ' is'} missing, because Windows does not take the name{'s' if lost > 1 else ''}" if lost else "") if x), src=d, to=to, links=self.links, **more)

    def skill(self, s):
        d, name = Path(s["path"]).parent, s["name"]
        if closed(d, cf.parsed(s["path"])[0]):
            return self.stay(name, "Its licence allows it only inside Claude.")
        if not s["body"].strip():
            return self.stay(name, "Its SKILL.md is empty.")
        to = self.folders.get(name.lower())
        if not to:  # a folder of that name may hold another skill
            to = self.goal(skills.SKILLS, name if d == self.root else d.name, f"skill:{name}")
            if to.exists():
                to = self.goal(skills.SKILLS, f"{to.name}-{safe(name)}", f"skill:{name}")
        self.folder("skill", d, name, s["about"], to, note=f"takes the place of the skill of the same name from {self.known[name.lower()]}" if name.lower() in self.known else "")
        if name.lower() in self.known and f"skill:{name}" in self.items:
            self.items[f"skill:{name}"]["tick"] = False

    def skills(self, root):
        self.each(cf.skills_in(root), self.skill, lambda s: s["name"])

    def commands(self, root):
        for c in cf.commands_in(root):
            self.add("command", c["name"], c["about"] or " ".join(c["text"].split()), self.state(self.prompts.get(c["name"]), c["text"]), text=c["text"])

    def helper(self, h):
        to = self.files.get(h["name"].lower()) or self.goal(skills.HELPERS, re.sub(r"(\.md)+$", "", h["name"], flags=re.I) or "helper", f"helper:{h['name']}")
        to, k = to if to.suffix == ".md" else to.with_name(to.name + ".md"), 2
        while to.exists() and h["name"].lower() not in self.files:  # a file of this name holds another helper
            to, k = self.goal(skills.HELPERS, f"{h['name']}-{k}", f"helper:{h['name']}"), k + 1
            to = to.with_name(to.name + ".md")
        self.add("helper", h["name"], h["about"], "new" if not to.exists() else "same" if to.read_bytes() == Path(h["path"]).read_bytes() else "differs", src=Path(h["path"]), to=to)

    def helpers(self, paths):
        self.each(cf.helpers_in(paths), self.helper, lambda h: h["name"])

    def styles_in(self, root):
        for x in cf.each(sorted(root.glob("*.md")) if root.is_dir() else [], cf.style):
            self.add("style", x["name"], x["about"], self.state(self.styles.get(x["name"]), x["text"]), text=x["text"])

    def plugin(self, d, on=True, name=None):
        try:
            p = cf.plugin(d)
        except Exception as e:
            line = f" (line {e.lineno})" if isinstance(e, json.JSONDecodeError) else ""
            return self.stay(name or d.name, f"There is a mistake in its plugin.json{line}.")
        m = cf.manifest(d)
        name = cf.words(name) or (cf.words(read_json(m).get("name")) if m else "") or d.name
        if closed(d, {}):
            return self.stay(name, "Its licence allows it only inside Claude.")
        inside = [s for r in p["skills"] for s in cf.skills_in(r)]
        shut = [s for s in inside if closed(Path(s["path"]).parent, cf.parsed(s["path"])[0])]
        got = [f"{n} {w}{'s' if n > 1 else ''}" for n, w in ((len(inside) - len(shut), "skill"), (len(p["prompts"]), "command"), (len(cf.helpers_in(p["agents"])), "helper"), (len(p["styles"]), "output style"),
                                                             (len(p["servers"]), "tool server")) if n]
        if not got:
            return self.stay(name, f"It only has {' and '.join(p['left'])}, which VOSA does not use." if p["left"] else "There is nothing in it that VOSA can use.")
        open_ = [k for k, s in p["servers"].items() if cf.take_secrets(s)[1]]
        self.folder("plugin", d, name, p["about"], self.goal(skills.PLUGINS, name, f"plugin:{name}"), servers=list(p["servers"]), text=None, skip=[Path(s["path"]).parent for s in shut],
                    note=" · ".join(x for x in (", ".join(got), f"without its {' and '.join(p['left'])}" if p["left"] else "", f"without {', '.join(s['name'] for s in shut)}, whose licence allows it only inside Claude" if shut else "", "a password stands openly in its files" if open_ else "", "" if on else "switched off in Claude Code") if x))
        if not on and f"plugin:{name}" in self.items:
            self.items[f"plugin:{name}"]["tick"] = False

    def servers(self, d, place=""):
        """The tool servers of one settings file. Two projects can use the same name for different servers: the second gets the name of its project too."""
        found, raw = cf.servers_of(d), d.get("mcpServers", d)
        for name in raw if isinstance(raw, dict) else []:
            if str(name) not in found:
                self.stay(name, "Its settings name no program.")
        for name, c in found.items():
            self.each([(name, c)], lambda x: self.server(*x, place), lambda x: x[0])

    def server(self, name, c, place):
        if not c.get("command"):
            return self.stay(name, "An online tool server. VOSA only starts tool servers that run on this PC.")
        if c.get("broken"):
            return self.stay(name, c["broken"])
        if "CLAUDE_PLUGIN_ROOT" in json.dumps(c):
            return self.stay(name, "It belongs to a plugin. Give the folder of that plugin.")
        clean, box = cf.take_secrets(c)
        if (had := self.items.get(f"server:{name}")) and (had["raw"] == c or not place):
            return
        name = f"{name} ({place})" if had else name
        to = self.goal(skills.PLUGINS, f"server-{name}", f"server:{name}")
        old, vault = read_json(to / "plugin.json") if (to / "plugin.json").is_file() else None, self.app.vault
        state = "new" if old is None else "same" if old.get("mcpServers") == {name: clean} else "differs"
        if state == "same" and box and vault.open and (vault.tokens().get("mcp") or {}).get(f"{old.get('vault')}.{name}") != box:
            state = "differs"  # the password is another one now
        key = uuid.uuid4().hex  # nobody else's plugin can know under which name the password lies
        body = json.dumps({"name": name, "description": "Tool server from Claude Code.", "mcpServers": {name: clean}, **({"vault": key} if box else {})}, indent=1, ensure_ascii=False)
        locked = bool(box) and not vault.open
        self.add("server", name, " ".join([clean["command"], *clean["args"]]), state, tick=not locked, to=to, text=body, raw=c, box=box, vault=key, locked=locked,
                 note=("Needs a password. Open Settings, Connectors and unlock (or first set a password there), then look again." if locked else "Its password goes into the encrypted place of the connectors") if box else "")

    def instructions(self, f, name, root):
        if f.is_file():
            t = cf.instructions(f, root)
            if t:
                n = min(len(t), skills.MINE)
                self.add("mine", name, " ".join(t.split()), self.state(self.mine.get(name), t), text=t,
                         note=f"about {max(1, n // 4):,} tokens in every Code chat" + (f". It has {len(t):,} characters, and only the first {skills.MINE:,} of all your instructions are read" if len(t) > skills.MINE else ""))

    # ---------- whole places ----------
    def config(self, d, own):
        """The .claude folder of a person (own), of a project, or in somebody's repository."""
        self.skills(d / "skills")
        for more in sorted((d / "skills/synced").glob("*")) if own else []:
            self.skills(more)
        self.commands(d / "commands")
        self.helpers(sorted((d / "agents").rglob("*.md")))
        self.styles_in(d / "output-styles")
        settings, root = read_json(d / "settings.json"), None if d == home() else d
        rules = sorted(f for f in (d / "rules").rglob("*.md") if f.is_file())
        if own:
            self.each([d / "CLAUDE.md"], lambda f: self.instructions(f, "CLAUDE.md", root))

            def rule(f):
                name = "rules/" + f.relative_to(d / "rules").as_posix()
                if cf.parsed(f)[0].get("paths"):
                    self.stay(name, "It counts only for some files. Put it into the AGENTS.md of that project.")
                else:
                    self.instructions(f, name, root)
            self.each(rules, rule)
            self.installed(d, table(settings.get("enabledPlugins")))
            state = read_json(d / ".claude.json") or read_json(d.parent / ".claude.json")
            self.servers({"mcpServers": state.get("mcpServers") or {}})
            for path, p in table(state.get("projects")).items():
                self.servers({"mcpServers": table(p).get("mcpServers") or {}}, re.split(r"[\\/]", str(path).rstrip("\\/"))[-1])
        else:
            for f in [*(x for x in (d / "CLAUDE.md", d.parent / "CLAUDE.md") if x.is_file()), *rules]:
                self.stay(f.relative_to(d.parent).as_posix(), "It belongs to this project. " + ("VOSA has no rules folder; put it into the AGENTS.md of the project." if f in rules else "VOSA reads it by itself when you work in its folder in Code."))
        for k, why in (("hooks", "They are programs that run with all your rights. VOSA has its own guard and starts nothing outside the sandbox by itself."),
                       ("permissions", "VOSA has its own permission modes, see Settings, Permissions.")):
            if settings.get(k):
                self.stay(k.capitalize(), why)

    def installed(self, d, on):
        seen = set()

        def one(key, x):
            path = str(table(x).get("installPath") or "").replace("\\", "/")
            p = Path(path)
            if d != home() or path.startswith("//") or not p.is_dir():  # a folder copied from another PC: the same place below this one
                p = cf.below(d / "plugins", path.split("/plugins/")[-1])
            if not path or not p or not p.is_dir() or p == d / "plugins":
                return self.stay(key.split("@")[0], "Claude Code lists this plugin, but its folder is not there.")
            if p not in seen:
                seen.add(p)
                self.plugin(p, on.get(key) is not False, key.split("@")[0])
        for key, x in table(read_json(d / "plugins/installed_plugins.json").get("plugins")).items():
            self.each(x if isinstance(x, list) else [x], lambda y, key=key: one(str(key), y), lambda y, key=key: str(key))
        self.each(sorted((d / "plugins/synced").glob("*/*/.claude-plugin/plugin.json")), lambda f: self.plugin(f.parent.parent), lambda f: f.parent.parent.name)

    def market(self, r, market):
        base = cf.below(r, str(table(market.get("metadata")).get("pluginRoot") or ".")) or r

        beside = {}

        def one(p):
            name, src = cf.words(p.get("name")), p.get("source")
            d = next((x for x in (cf.below(r, src), cf.below(base, src)) if x and x.is_dir()), None) if isinstance(src, str) else None
            if not d:
                return self.stay(name or "a plugin", address(src) if isinstance(src, dict) else "Its folder is not in this repository.")
            inline = p.get("mcpServers")
            p = {**p, "mcpServers": read_json(x) if isinstance(inline, str) and (x := cf.below(d, inline)) else table(inline)}
            if all(not p.get(k) or isinstance(p[k], str) and p[k].strip("./") == k for k in ("skills", "commands", "agents")) or d.resolve() != r.resolve() and cf.manifest(d):
                if p["mcpServers"] and not any((d / x).exists() for x in ("skills", "commands", "agents", ".mcp.json", "output-styles")) and not cf.manifest(d):
                    return self.servers(p)
                self.plugin(d, name=name)
                if p["mcpServers"] and not cf.plugin(d)["servers"]:
                    self.servers(p)
                return
            beside.setdefault(d.resolve(), d)
            if p["mcpServers"]:
                self.servers(p)
            for x in each_below(d, p.get("skills")):  # the list itself says what is in the plugin
                self.skills(x)
            for x in each_below(d, p.get("commands")):
                self.commands(x) if x.is_dir() else [self.add("command", c["name"], c["about"] or " ".join(c["text"].split()), self.state(self.prompts.get(c["name"]), c["text"]), text=c["text"]) for c in cf.each([x], cf.command) if c["text"]]
            for x in each_below(d, p.get("agents")):
                self.helpers(sorted(x.rglob("*.md")) if x.is_dir() else [x])
        ps = market.get("plugins")
        self.each([p for p in ps if isinstance(p, dict)] if isinstance(ps, list) else [], one, lambda p: cf.words(p.get("name")) or "a plugin")
        for d in beside.values():  # what lies there too and stands in no list
            self.beside(d)

    def beside(self, r):
        self.skills(r / "skills")
        self.commands(r / "commands")
        self.helpers(sorted((r / "agents").rglob("*.md")))
        self.servers(read_json(r / ".mcp.json"))

    def deep(self, r):
        """A collection of skills: they can lie a few folders deep."""
        found, places, agents = [], 0, []
        for base, dirs, names in os.walk(r):
            places += 1
            names = ["SKILL.md" if x.lower() == "skill.md" else x for x in names]
            dirs[:] = [] if len(Path(base).relative_to(r).parts) >= 8 or places > 20_000 or "SKILL.md" in names and Path(base) != r else sorted(x for x in dirs if x not in cf.SKIP)
            found += [Path(base)] if "SKILL.md" in names else []
            if "SKILL.md" not in names and re.search(r"(^|[\\/])(sub-?)?agents?([\\/]|$)", os.path.relpath(base, r), re.I) and len(agents) < 3000:
                agents += [Path(base) / x for x in sorted(names) if x.endswith(".md")]
        for f in found[:1000]:
            self.skills(f)
        self.helpers(agents)
        if len(found) > 1000:
            self.stay(f"{len(found) - 1000} more skills", "Only the first 1000 are listed. Give the address of one folder.")

    def look(self):
        r = self.root
        inner = r / ".claude"
        its = any((r / x).exists() for x in ("settings.json", "commands", "agents", "plugins", "output-styles", "rules")) or r.name == ".claude" or (r / "CLAUDE.md").is_file() and (r / "skills").is_dir()
        own = False
        if inner.is_dir():
            own = self.trusted and ((inner / "plugins").is_dir() or (inner / "projects").is_dir() or (r / ".claude.json").is_file() or inner == home())
            self.config(inner, own)
        elif its and not (r / ".claude-plugin").is_dir():
            own = self.trusted and (r.name == ".claude" or r == home() or any((r / x).is_dir() for x in ("plugins", "projects")) or (r / "settings.json").is_file())
            self.config(r, own)  # a cloned repository can hold agents and a CLAUDE.md too
        market = read_json(r / ".claude-plugin/marketplace.json")
        if not market and not cf.manifest(r):
            self.beside(r) if inner.is_dir() and not own else self.servers(read_json(r / ".mcp.json"))
        if market:
            self.market(r, market)
        elif cf.manifest(r):
            self.plugin(r)
        if not market and not cf.manifest(r) and not own:  # in his own .claude the rest belongs to plugins, also to some he never installed
            self.deep(r)
        if not market and not cf.manifest(r) and not own and not any(x["kind"] in ("skill", "plugin", "helper") for x in self.items.values()):  # a folder of nothing but agents or commands
            self.helpers(sorted(x for x in r.rglob("*.md") if not set(x.relative_to(r).parts) & cf.SKIP)[:1000])
            if not any(x["kind"] in ("helper", "command") for x in self.items.values()) and re.search(r"commands?$", self.name, re.I):
                self.commands(r)
        homes = [x["src"] for x in self.items.values() if x["kind"] in ("skill", "plugin")]
        for p in [p for p in self.lost if p.is_relative_to(r) and p.suffix == ".md" and not any(p.is_relative_to(h) for h in homes)][:20]:
            self.stay(p.relative_to(r).as_posix(), "Windows does not take this name.")
        return self

    def shown(self, name=None):
        hide = ("src", "to", "text", "box", "servers", "raw", "vault", "skip", "links")
        items = sorted(self.items.values(), key=lambda x: (KINDS.index(x["kind"]), x["name"].lower()))
        return {"from": name or str(self.root), "stranger": not self.trusted, "items": [{k: v for k, v in x.items() if k not in hide} for x in items], "left": self.left}


def address(src):
    """Where a marketplace says that a plugin lives, in the form the window takes."""
    if src.get("package"):
        return f"It is the npm package {cf.words(src['package'])[:100]}. VOSA does not take plugins from there."
    path, ref = re.sub(r"^(\./)+|/+$", "", cf.words(src.get("path"))), cf.words(src.get("ref")) or "HEAD"
    at = cf.words(src.get("repo")) or re.sub(r"\.git$", "", cf.words(src.get("url")))
    return f"It lives in another repository. Look there: {at}/tree/{ref}/{path}"[:400] if at and path else f"It lives in another repository. Look there: {at[:300]}" if at else "It lives somewhere else, and it does not say where."


def each_below(d, v):
    return [x for s in (v if isinstance(v, list) else [v] if isinstance(v, str) else [])[:500] if (x := cf.below(d, s)) and x.exists()]


def unzip(f, to):
    """Only ordinary files, only below 'to', and not more than expected: a zip from the internet can claim anything. Returns the files that could not be written."""
    size, n, lost = 0, 0, []
    with zipfile.ZipFile(f) as z:
        for i in z.infolist():
            parts = i.filename.replace("\\", "/").split("/")[1:]  # the first folder is <repository>-<branch>
            if i.is_dir() or not parts or stat.S_ISLNK(i.external_attr >> 16) or set(parts) & cf.SKIP:
                continue
            if any(x in ("", ".", "..") or x[-1] in " ." or re.search(r'[:*?"<>|\x00-\x1f]', x) or RESERVED.match(x.split(".")[0]) for x in parts):
                if not {"", ".", ".."} & set(parts):
                    lost.append(to.joinpath(*parts))
                continue
            size, n = size + i.file_size, n + 1
            if size > 3 * MOST_ZIP or n > 40_000:
                raise ValueError("This repository is too big. Give the address of one folder in a smaller one, or download it yourself.")
            p = to.joinpath(*parts)
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as a, open(p, "wb") as b:
                    shutil.copyfileobj(a, b)
            except OSError as e:
                if e.errno == errno.ENOSPC:
                    raise ValueError("The disk is full.") from e
                p.is_file() and p.unlink()  # a name that Windows does not take, or a file where another entry wants a folder
                lost.append(p)
    return lost


async def fetch(owner, repo, branch, sub, more=3):
    """(the folder, the files that could not be written)"""
    shutil.rmtree(FETCHED, ignore_errors=True)
    to = FETCHED / f"{safe(owner)}-{safe(repo)}"
    to.mkdir(parents=True)
    z, size = FETCHED / "it.zip", 0
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, sock_connect=20)) as s, s.get(f"{GITHUB}/{owner}/{repo}/zip/{branch or 'HEAD'}") as r:
            if r.status == 404 and sub and more:  # the name of a branch can hold a / itself
                first, _, rest = sub.partition("/")
                return await fetch(owner, repo, f"{branch}/{first}", rest, more - 1)
            if r.status == 404:
                raise ValueError("GitHub does not know this repository or branch, or it is private.")
            if r.status != 200:
                raise ValueError(f"GitHub answered with an error ({r.status}).")
            with open(z, "wb") as f:
                async for b in r.content.iter_chunked(1 << 16):
                    size += len(b)
                    if size > MOST_ZIP:
                        raise ValueError("This repository is too big.")
                    f.write(b)
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise ValueError("GitHub cannot be reached. Is this PC online?") from e
    try:
        lost = await asyncio.to_thread(unzip, z, to)
    except (zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError) as e:
        raise ValueError("What GitHub sent is damaged. Try again.") from e
    z.unlink(missing_ok=True)
    root = cf.below(to, unquote(sub).rstrip("/")) if sub else to
    root = root.parent if root and root.is_file() else root
    if not root or not root.is_dir():
        raise ValueError("This folder is not in the repository.")
    return root, lost


def programs(d):
    """Whether a plugin brings programs. One that cannot be read counts as one."""
    try:
        return bool(cf.plugin(d)["servers"])
    except Exception:
        return True


def spare(p):
    """p, or p-2, p-3 ... when that is taken."""
    n, k = p, 2
    while n.exists():
        n, k = p.with_name(f"{p.stem}-{k}{p.suffix}"), k + 1
    return n


def apart(a, b):
    return a.drive.lower() != b.drive.lower()


def move(a, b):
    """Windows holds a file of a program that has just ended for a moment longer."""
    for n in range(20):
        try:
            if not apart(a, b):
                return os.replace(a, b)
            aside = a.with_name(f"{a.name}-{uuid.uuid4().hex[:6]}.new")  # another drive: first see that nobody holds it, then copy, and only then delete
            os.replace(a, aside)
            try:
                shutil.copytree(aside, b)
            except BaseException:
                shutil.rmtree(b, ignore_errors=True)
                os.replace(aside, a)
                raise
            return shutil.rmtree(aside, ignore_errors=True)
        except PermissionError:
            if n == 19:
                raise ValueError("Another program is using its files. Close it and try again.") from None
            time.sleep(.15)


class Importer:
    def __init__(self, app):
        self.app, self.got, self.lock = app, {}, asyncio.Lock()

    async def source(self, text, again=False):
        """(folder, whether it is his own, the name to show). again: the second call of one import must not download anew."""
        text = (text or "").strip().strip('"').strip()
        if not text:
            if not home().is_dir():
                raise ValueError(f"There is no Claude Code on this PC ({home()}). Give a folder instead, for example a copy of .claude from another PC.")
            return home(), True, None, ()
        p = Path(os.path.expandvars(os.path.expanduser(text)))
        if p.is_absolute():
            if p.is_file():
                raise ValueError("This is a file. Give the folder it is in.")
            if not p.is_dir():
                raise ValueError("This folder does not exist.")
            return p, True, None, ()
        m = REPO.match(re.split(r"[?#]", text)[0])
        if not m or ".." in text:
            raise ValueError("Give the whole path of a folder, or a GitHub address like owner/name.")
        if not (again and text in self.got and self.got[text][0].is_dir()):
            self.got = {}  # a download that fails must not leave half of it for the next step
            try:
                self.got = {text: await fetch(*m.groups())}
            except BaseException:
                await asyncio.to_thread(shutil.rmtree, FETCHED, True)
                raise
        return self.got[text][0], False, f"{m[1]}/{m[2]} on GitHub", self.got[text][1]  # somebody else wrote it: nothing is ticked before it was looked at

    async def look(self, req):
        async with self.lock:
            root, trusted, name, lost = await self.source(req.query.get("from"))
            return web.json_response((await asyncio.to_thread(lambda: Found(self.app, root, trusted, lost, (name or "").split(" ")[0]).look())).shown(name))

    async def take(self, req):
        d = await req.json()
        ids = [str(i) for i in d.get("ids") or []] if isinstance(d.get("ids"), list) else []
        async with self.lock:
            root, trusted, name, lost = await self.source(d.get("from"), True)
            f = await asyncio.to_thread(lambda: Found(self.app, root, trusted, lost, (name or "").split(" ")[0]).look())
            done, bad, asleep = [], [{"name": i.partition(":")[2], "why": "It is not there any more. Look again."} for i in ids if i not in f.items], []
            keep = spare(DATA / "before-import" / time.strftime("%Y%m%d-%H%M%S"))
            sk = self.app.skills
            for x in (f.items[i] for i in dict.fromkeys(ids) if i in f.items):
                try:
                    if x.get("locked"):
                        raise ValueError(x["note"])
                    if x["kind"] in ("plugin", "server"):
                        key = f"servers:{x['to'].name}"
                        ran = key not in sk.off()
                        sk.switch(key, False)  # programs of others start only when he says so, also those of a new version
                        await sk.halt(x["to"].name)  # Windows does not move a folder while a program runs in it
                        try:
                            await asyncio.to_thread(self.put, x, keep)
                        except BaseException:
                            sk.switch(key, ran)
                            raise
                        if not await asyncio.to_thread(programs, x["to"]):  # what really lies there counts, not what was seen before
                            sk.switch(key, True)
                        else:
                            asleep.append(x["name"])
                    else:
                        await asyncio.to_thread(self.put, x, keep)
                    done.append(x["name"])
                except Exception as e:
                    bad.append({"name": x["name"], "why": str(e) if isinstance(e, ValueError) else f"The files could not be copied: {getattr(e, 'strerror', None) or type(e).__name__}."})
        self.app.plug = asyncio.create_task(self.app.skills.connect())
        self.app.db.record("import", source="folder" if trusted else "github", done=len(done), failed=len(bad))
        return web.json_response({"done": done, "bad": bad, "asleep": asleep, "kept": str(keep) if keep.exists() else None})

    def put(self, x, keep):
        db, kind = self.app.db, x["kind"]
        if kind in ("command", "style", "mine"):
            key = {"command": "prompts", "style": "personas", "mine": "rules.mine"}[kind]
            rows, new = db.get(key) or [], {"name": x["name"], "text": x["text"]}
            old = next((r for r in rows if r["name"] == x["name"]), None)
            if old and old["text"] != x["text"]:
                keep.mkdir(parents=True, exist_ok=True)
                spare(keep / f"{kind}-{safe(x['name'])}.md").write_text(old["text"], "utf8")
            if kind == "mine":
                new["chat"] = bool(old and old.get("chat"))
            db.set(key, [new if r is old else r for r in rows] if old else [*rows, new])
            return
        to = x["to"]
        if kind == "helper":
            data = x["src"].read_bytes()
            if to.exists():
                keep.mkdir(parents=True, exist_ok=True)
                shutil.copy2(to, spare(keep / f"helper-{to.name}"))
            new = to.with_suffix(".new")
            new.write_bytes(data)
            os.replace(new, to)
            return
        files = [("plugin.json", x["text"].encode("utf8"))] if kind == "server" else files_of(x["src"], kind == "plugin", x["links"], x.get("skip") or ())[0]
        if kind == "plugin" and not cf.manifest(x["src"]):
            files.append((".claude-plugin/plugin.json", json.dumps({"name": x["name"]}).encode("utf8")))
        new = BUILD / uuid.uuid4().hex
        try:
            for n, p in files:
                t = new / n
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_bytes(p if isinstance(p, bytes) else p.read_bytes())
            old = None
            if to.exists():
                keep.mkdir(parents=True, exist_ok=True)
                old = spare(keep / f"{kind}-{to.name}")
                move(to, old)
            try:
                if kind == "server" and x["box"]:
                    self.app.vault.put("mcp", {**(self.app.vault.tokens().get("mcp") or {}), f"{x['vault']}.{x['name']}": x["box"]})
                to.parent.mkdir(parents=True, exist_ok=True)
                move(new, to)
            except BaseException:
                if old and not to.exists():
                    move(old, to)
                raise
        finally:
            shutil.rmtree(new, ignore_errors=True)


def install(app):
    for d in (FETCHED, BUILD):
        shutil.rmtree(d, ignore_errors=True)
    i = app.importer = Importer(app)
    app.web.router.add_get("/api/import", i.look)
    app.web.router.add_post("/api/import", i.take)
