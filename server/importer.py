"""Bring over a setup from Claude Code: skills, commands, sub-agents, plugins, tool servers, output styles and CLAUDE.md. It reads the folder of Claude Code
on this PC, any other folder, or a public GitHub repository, shows what it found, and copies only what was ticked. The source is never changed."""
import asyncio
import contextlib
import json
import os
import re
import shutil
import stat
import time
import zipfile
from pathlib import Path

import aiohttp
from aiohttp import web

import claudefiles as cf
import skills
from guard import SECRET_FILE
from paths import DATA, TEMP

FETCHED = TEMP / "import"
GITHUB = (os.environ.get("VOSA_FAKE_GITHUB") if os.environ.get("VOSA_TEST") else None) or "https://codeload.github.com"
REPO = re.compile(r"(?:https?://(?:www\.)?github\.com/)?([A-Za-z0-9][\w.-]*)/([\w.-]+?)(?:\.git)?(?:/tree/([^/\s]+)(?:/(\S*))?)?/?$")
MOST_FILES, MOST_BYTES, MOST_ZIP = 3000, 80_000_000, 120_000_000
KINDS = ("skill", "command", "helper", "plugin", "server", "mine", "style")
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)$", re.I)


def safe(name):
    """A folder or file name that Windows accepts."""
    s = re.sub(r"[^\w.-]+", "-", str(name)).strip("-.")[:60] or "item"
    s = re.sub(r"\.new$", "-new", s, flags=re.I)  # skills.half() leaves such folders out
    return s + "-1" if RESERVED.match(s.split(".")[0]) else s


def home():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(os.environ.get("USERPROFILE") or Path.home()) / ".claude")


def files_of(d):
    """[(name inside d, path)] of what would be copied, and how many files with secrets stay behind."""
    out, kept, size = [], 0, 0
    for base, dirs, names in os.walk(d):
        dirs[:] = sorted(x for x in dirs if x not in cf.SKIP and not (Path(base) / x).is_symlink())
        for n in sorted(names):
            p = Path(base) / n
            if p.is_symlink():
                continue
            if SECRET_FILE.search(n) and p.suffix.lower() not in (".md", ".py", ".js", ".ts"):
                kept += 1
                continue
            size += p.stat().st_size
            out.append((p.relative_to(d).as_posix(), p))
            if len(out) > MOST_FILES or size > MOST_BYTES:
                raise ValueError("It is too big to bring over.")
    return out, kept


def same(files, to):
    """Whether the folder 'to' holds exactly these files."""
    have = {p.relative_to(to).as_posix(): p for p in to.rglob("*") if p.is_file()}
    return have.keys() == {n for n, _ in files} and all(p.stat().st_size == have[n].stat().st_size and p.read_bytes() == have[n].read_bytes() for n, p in files)


def closed(d, h):
    """The licence of Anthropic's own document skills allows them only inside Claude."""
    if re.search(r"proprietary", cf.words(h.get("license")), re.I):
        return True
    f = next((x for x in (d / "LICENSE.txt", d / "LICENSE", d / "LICENSE.md") if x.is_file()), None)
    t = cf.text_of(f)[:6000] if f else ""
    return "Anthropic" in t and bool(re.search(r"all rights reserved", t, re.I)) and not re.search(r"apache license|\bMIT\b", t, re.I)


def read_json(f):
    try:
        d = json.loads(cf.text_of(f))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def why(e):
    return str(e) if isinstance(e, (OSError, ValueError)) and str(e) else f"It is not written the way VOSA knows it ({type(e).__name__})."


def swap(new, to, keep):
    """The finished folder 'new' takes the place of 'to', whose copy goes to 'keep'. When that fails, 'to' is as it was."""
    if not to.exists():
        return move(new, to)
    while keep.exists():
        keep = keep.with_name(keep.name + "+")
    old = new.with_name("old")
    try:
        shutil.copytree(to, keep)  # a copy, because the data folder can lie on another drive
        move(to, old)
        try:
            move(new, to)
        except OSError:
            move(old, to)
            raise
    except OSError:
        if to.exists():  # nothing has changed, so there is nothing to keep
            shutil.rmtree(keep, ignore_errors=True)
            with contextlib.suppress(OSError):
                keep.parent.rmdir()  # only when it is empty
        raise


def move(a, b):
    """Whole or not at all: shutil.move would go on file by file. A virus scanner can hold a new folder for a moment."""
    for wait in (.2, .5, 1, None):
        try:
            return os.rename(a, b)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


class Found:
    """What one source holds. items: {id: item}; left: what stays behind, with the reason."""

    def __init__(self, app, root, trusted):
        self.app, self.root, self.trusted, self.items, self.left = app, Path(root), trusted, {}, []
        db = app.db
        self.prompts = {x["name"]: x["text"] for x in db.get("prompts") or []}
        self.styles = {x["name"]: x["text"] for x in db.get("personas") or []}
        self.mine = {x["name"]: x["text"] for x in db.get("rules.mine") or []}

    def add(self, kind, name, about, state, tick=True, note="", **more):
        name, about = str(name), str(about)
        key = f"{kind}:{name}"
        if key not in self.items:
            self.items[key] = {"id": key, "kind": kind, "name": name, "about": about[:200], "state": state, "tick": tick and state == "new" and self.trusted, "note": note, **more}

    def stay(self, name, why):
        name = str(name)
        if {"name": name, "why": why} not in self.left:
            self.left.append({"name": name, "why": why})

    def each(self, name, do, *a):
        """One item: when it is broken it stays behind with the reason, and the others go on."""
        try:
            return do(*a)
        except Exception as e:  # files from outside can be wrong in any way
            self.stay(name, why(e))

    def bad(self, f, e):
        self.stay(f.parent.name if f.name == "SKILL.md" else f.name, why(e))

    def table(self, name, v, kind=dict):
        """v when it is a table (or a list), else an empty one; what is there but is something else is named."""
        if v and not isinstance(v, kind):
            self.stay(name, "It is not written the way VOSA knows it.")
        return v if isinstance(v, kind) else kind()

    def json(self, f):
        if f.is_file():
            try:
                return self.table(f.name, json.loads(cf.text_of(f)))
            except (OSError, ValueError, RecursionError) as e:
                self.stay(f.name, f"It cannot be read: {e}")
        return {}

    @staticmethod
    def state(old, new):
        return "new" if old is None else "same" if old == new else "differs"

    # ---------- one kind each ----------
    def folder(self, kind, d, name, about, to, **more):
        try:
            files, kept = files_of(d)
            st = "new" if not to.exists() else "same" if same(files, to) else "differs"
        except (OSError, ValueError) as e:
            return self.stay(name, str(e))
        note = f"{kept} file{'s' if kept > 1 else ''} that may hold secrets stay{'' if kept > 1 else 's'} behind" if kept else ""
        self.add(kind, name, about, st, note=" · ".join(x for x in (more.pop("note", ""), note) if x), src=d, to=to, **more)

    def skills(self, root):
        for s in cf.skills_in(root, self.bad):
            self.each(s["name"], self.skill, s)

    def skill(self, s):
        d = Path(s["path"]).parent
        if closed(d, cf.parsed(s["path"])[0]):
            self.stay(s["name"], "Its licence allows it only inside Claude.")
        else:
            self.folder("skill", d, s["name"], s["about"], skills.SKILLS / safe(d.name))

    def commands(self, root):
        for c in cf.commands_in(root, self.bad):
            self.add("command", c["name"], c["about"] or c["text"][:120], self.state(self.prompts.get(c["name"]), c["text"]), text=c["text"])

    def helpers(self, paths):
        for h in cf.helpers_in(paths, self.bad):
            self.each(h["name"], self.helper, h)

    def helper(self, h):
        to = skills.HELPERS / (safe(h["name"]) + ".md")
        self.add("helper", h["name"], h["about"], "new" if not to.exists() else "same" if to.read_bytes() == Path(h["path"]).read_bytes() else "differs", src=Path(h["path"]), to=to)

    def styles_in(self, root):
        for f in sorted(root.glob("*.md")) if root.is_dir() else []:
            self.each(f.name, self.style, f)

    def style(self, f):
        h, body = cf.parsed(f)
        name = (cf.words(h.get("name")) or f.stem)[:60]
        self.add("style", name, cf.words(h.get("description")), self.state(self.styles.get(name), body.strip()), text=body.strip())

    def plugin(self, d, on=True, name=None):
        try:
            p = cf.plugin(d)
        except Exception as e:
            return self.stay(name or d.name, f"Its plugin.json cannot be read: {e}")
        name = cf.words(name or read_json(cf.manifest(d)).get("name")) or d.name
        if closed(d, {}):
            return self.stay(name, "Its licence allows it only inside Claude.")
        got = [f"{n} {w}{'s' if n > 1 else ''}" for n, w in ((sum(len(cf.skills_in(r)) for r in p["skills"]), "skill"), (len(p["prompts"]), "command"), (len(cf.helpers_in(p["agents"])), "helper"), (len(p["servers"]), "tool server")) if n]
        if not got:
            return self.stay(name, f"It only has {' and '.join(p['left'])}, which VOSA does not use." if p["left"] else "There is nothing in it that VOSA can use.")
        self.folder("plugin", d, name, p["about"], skills.PLUGINS / safe(name), servers=list(p["servers"]),
                    note=" · ".join(x for x in (", ".join(got), f"without its {' and '.join(p['left'])}" if p["left"] else "", "" if on else "switched off in Claude Code") if x))
        if not on and f"plugin:{name}" in self.items:
            self.items[f"plugin:{name}"]["tick"] = False

    def servers(self, d):
        for name, c in self.table("mcpServers", d.get("mcpServers")).items():
            if not isinstance(c, dict) or not (c.get("command") or c.get("url")):
                self.stay(name, "It has neither a command nor an address.")
        for name, c in cf.servers_of(d).items():
            self.each(name, self.server, name, c)

    def server(self, name, c):
        if not c.get("command"):
            return self.stay(name, "An online tool server. VOSA only starts tool servers that run on this PC.")
        clean, box = cf.take_secrets(c)
        to = skills.PLUGINS / safe(f"server-{name}")
        body = json.dumps({"name": name, "description": "Tool server from Claude Code", "mcpServers": {name: clean}}, indent=1)
        locked = bool(box) and not self.app.vault.open
        self.add("server", name, " ".join([clean["command"], *clean["args"]]), self.state(cf.text_of(to / "plugin.json") if (to / "plugin.json").is_file() else None, body), tick=not locked, to=to, text=body, box=box, locked=locked,
                 note="It has a password. Unlock Settings, Connectors first; the password then goes into that encrypted place." if locked else "Its password goes into the encrypted place of the connectors" if box else "")

    def instructions(self, f, name):
        if f.is_file():
            t = cf.instructions(f)
            if t:
                n = max(1, len(t) // 4)
                self.add("mine", name, " ".join(t.split())[:160], self.state(self.mine.get(name), t), text=t,
                         note=f"about {n:,} tokens in every Code chat" + (f"; only the first {skills.MINE:,} characters of all instructions are read" if len(t) > skills.MINE else ""))

    # ---------- whole places ----------
    def config(self, d):
        """The .claude folder of a person or of a project."""
        own = self.trusted and ((d / "plugins").is_dir() or (d.parent / ".claude.json").is_file() or (d / ".claude.json").is_file() or (d / "projects").is_dir())  # a repository with such names in it is still somebody else's
        self.skills(d / "skills")
        for more in sorted((d / "skills/synced").glob("*")) if own else []:
            self.skills(more)
        self.commands(d / "commands")
        self.helpers(sorted((d / "agents").rglob("*.md")))
        self.styles_in(d / "output-styles")
        settings = self.json(d / "settings.json")
        if own:
            self.each("CLAUDE.md", self.instructions, d / "CLAUDE.md", "CLAUDE.md")
            for f in sorted((d / "rules").rglob("*.md")):
                name = "rules/" + f.relative_to(d / "rules").as_posix()
                self.each(name, self.rule, f, name)
            self.installed(d, self.table("enabledPlugins", settings.get("enabledPlugins")))
            state = self.json(d / ".claude.json") or self.json(d.parent / ".claude.json")
            self.servers(state)
            for k, p in self.table("projects", state.get("projects")).items():
                self.servers({"mcpServers": self.table(k, p).get("mcpServers") or {}})
        for k, why in (("hooks", "They are programs that run with all your rights. VOSA has its own guard and starts nothing outside the sandbox by itself."),
                       ("permissions", "VOSA has its own permission modes, see Settings, Permissions.")):
            if settings.get(k):
                self.stay(k.capitalize(), why)

    def rule(self, f, name):
        if cf.parsed(f)[0].get("paths"):
            self.stay(name, "It counts only for some files. Put it into the AGENTS.md of that project.")
        else:
            self.instructions(f, name)

    def installed(self, d, on):
        seen = set()
        for key, x in self.table("installed_plugins.json", self.json(d / "plugins/installed_plugins.json").get("plugins")).items():
            for one in x if isinstance(x, list) else [x]:
                at = one.get("installPath") if isinstance(one, dict) else None
                if not at or not isinstance(at, str):
                    self.stay(key.split("@")[0], "It does not say where the plugin is.")
                    continue
                self.each(key.split("@")[0], self.one_installed, d, at, key, on, seen)
        for f in sorted((d / "plugins/synced").glob("*/*/.claude-plugin/plugin.json")):
            self.plugin(f.parent.parent)

    def one_installed(self, d, at, key, on, seen):
        p = None if cf.far(at) else Path(at)
        if not p or not p.is_absolute() or not p.is_dir():  # the folder was copied from another PC: the same place below this one
            p = cf.within(d / "plugins", re.split(r"[\\/]plugins[\\/]", at)[-1].replace("\\", "/"))
        if not p or not tail_ok(p, d) or not cf.manifest(p):
            raise ValueError("Its folder is not on this PC.")
        if p not in seen:
            seen.add(p)
            self.plugin(p, on.get(key) is not False, key.split("@")[0])

    def look(self):
        r = self.root
        if (r / ".claude").is_dir():
            self.config(r / ".claude")
            self.servers(self.json(r / ".mcp.json"))
            return self
        market = self.json(r / ".claude-plugin/marketplace.json")
        if market:
            root = self.table("metadata", market.get("metadata")).get("pluginRoot")
            for n, p in enumerate(self.table("plugins", market.get("plugins"), list), 1):
                name = p.get("name") if isinstance(p, dict) else None
                self.each(name or f"Plugin {n} of the list", self.listed, r, root, p, name)
        elif cf.manifest(r):
            self.plugin(r)
        elif any((r / x).exists() for x in ("CLAUDE.md", "settings.json", "commands", "agents", "plugins", "output-styles")) or r.name == ".claude":
            self.config(r)
        if not self.items:  # a repository of skills: they can lie a few folders deep
            for f in sorted(x for n in range(5) for x in r.glob("*/" * n + "SKILL.md") if not set(x.relative_to(r).parts) & cf.SKIP):
                self.skills(f.parent)
        return self

    def listed(self, r, root, p, name):
        """One plugin of the list of a marketplace. Its paths count only inside the repository."""
        if not isinstance(p, dict):
            raise ValueError("It is not written the way VOSA knows it.")
        src = p.get("source")
        there = [x for x in (cf.within(r, src), cf.within(r, f"{root}/{src}") if isinstance(root, str) and isinstance(src, str) else None) if x]
        d = next((x for x in there if x.is_dir()), None)
        if d and cf.manifest(d):
            self.plugin(d, name=name)
        elif d:  # the list itself says what is in the plugin
            its = p.get("skills") or ["skills"]
            for s in its if isinstance(its, list) else [its]:
                at = cf.within(r, f"{d.relative_to(r).as_posix()}/{s}") if isinstance(s, str) else None
                if at:
                    self.skills(at)
            self.commands(d / "commands")
            self.helpers(sorted((d / "agents").rglob("*.md")))
        elif isinstance(src, str):
            self.stay(name, "Its folder is not in this repository.")
        elif name:
            self.stay(name, "It lives in another repository. Give the address of that one.")

    def shown(self):
        hide = ("src", "to", "text", "box", "servers")
        items = sorted(self.items.values(), key=lambda x: (KINDS.index(x["kind"]), x["name"].lower()))
        return {"from": str(self.root), "items": [{k: v for k, v in x.items() if k not in hide} for x in items], "left": self.left}


def tail_ok(p, d):
    return p.is_dir() and p not in (d, d / "plugins")


def unzip(f, to):
    """Only ordinary files, only below 'to', and not more than expected: a zip from the internet can claim anything."""
    size = 0
    with zipfile.ZipFile(f) as z:
        for i in z.infolist():
            parts = i.filename.replace("\\", "/").split("/")[1:]  # the first folder is <repository>-<branch>
            if i.is_dir() or not parts or stat.S_ISLNK(i.external_attr >> 16) or set(parts) & cf.SKIP:
                continue
            if any(x in ("", ".", "..") or re.search(r'[:*?"<>|\x00-\x1f]', x) or RESERVED.match(x.split(".")[0]) for x in parts):
                continue
            size += i.file_size
            if size > 3 * MOST_ZIP:
                raise ValueError("This repository is too big.")
            p = to.joinpath(*parts)
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as a, open(p, "wb") as b:
                shutil.copyfileobj(a, b)


async def fetch(owner, repo, branch, sub):
    shutil.rmtree(FETCHED, ignore_errors=True)
    to = FETCHED / f"{safe(owner)}-{safe(repo)}"
    to.mkdir(parents=True)
    z, size = FETCHED / "it.zip", 0
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, sock_connect=20)) as s, s.get(f"{GITHUB}/{owner}/{repo}/zip/{branch or 'HEAD'}") as r:
            if r.status == 404:
                raise ValueError("GitHub does not know this repository, or it is private.")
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
    await asyncio.to_thread(unzip, z, to)
    z.unlink(missing_ok=True)
    root = cf.within(to, sub) if sub else to
    if not root or not root.is_dir():
        raise ValueError("This folder is not in the repository.")
    return root


class Importer:
    def __init__(self, app):
        self.app, self.got, self.lock = app, {}, asyncio.Lock()

    async def source(self, text, again=False):
        """(folder, whether its items are ticked at once). again: the second call of one import must not download anew."""
        text = (text or "").strip().strip('"')
        if not text:
            if not home().is_dir():
                raise ValueError(f"There is no Claude Code on this PC ({home()}). Give a folder instead, for example a copy of .claude from another PC.")
            return home(), True
        p = Path(os.path.expandvars(os.path.expanduser(text)))
        if p.is_absolute():
            if not p.is_dir():
                raise ValueError("This folder does not exist.")
            return p, True
        m = REPO.match(text)
        if not m or ".." in text:
            raise ValueError("Give the whole path of a folder, or a GitHub address like owner/name.")
        if not (again and text in self.got and self.got[text].is_dir()):
            self.got = {text: await fetch(*m.groups())}
        return self.got[text], False  # somebody else wrote it: nothing is ticked before it was looked at

    async def look(self, req):
        async with self.lock:
            root, trusted = await self.source(req.query.get("from"))
            return web.json_response((await asyncio.to_thread(lambda: Found(self.app, root, trusted).look())).shown())

    async def take(self, req):
        d = await req.json()
        async with self.lock:
            root, trusted = await self.source(d.get("from"), True)
            f = await asyncio.to_thread(lambda: Found(self.app, root, trusted).look())
            want, done, bad = [f.items[i] for i in d["ids"] if i in f.items], [], []
            keep = DATA / "before-import" / time.strftime("%Y%m%d-%H%M%S")
            for x in want:
                try:
                    if x.get("locked"):
                        raise ValueError(x["note"])
                    await self.bring(x, keep)
                    done.append(x["name"])
                except Exception as e:  # one that fails must not cost the others
                    bad.append({"name": x["name"], "why": why(e)})
        self.app.plug = asyncio.create_task(self.app.skills.connect())
        self.app.db.record("import", source="github" if not trusted else "folder", kinds=[x["kind"] for x in want], failed=len(bad))
        return web.json_response({"done": done, "bad": bad, "kept": str(keep) if keep.exists() else None})

    async def bring(self, x, keep):
        """put(), and around it what the programs of a plugin need: they are off before its folder is there, and the old ones have ended."""
        if x["kind"] not in ("plugin", "server"):
            return await asyncio.to_thread(self.put, x, keep)
        s, name = self.app.skills, x["to"].name
        ran = x["to"].exists() and f"servers:{name}" not in s.off()
        s.switch(f"servers:{name}", False)  # programs of others start only when he says so
        try:
            await s.halt(name)
            await asyncio.to_thread(self.put, x, keep)
        except Exception:
            if ran and x["to"].exists():  # still the old one, which he had allowed
                s.switch(f"servers:{name}", True)
            raise

    def put(self, x, keep):
        db, kind = self.app.db, x["kind"]
        if kind in ("command", "style", "mine"):
            key = {"command": "prompts", "style": "personas", "mine": "rules.mine"}[kind]
            rows, new = db.get(key) or [], {"name": x["name"], "text": x["text"]}
            old = next((r for r in rows if r["name"] == x["name"]), None)
            if old and old["text"] != x["text"]:
                keep.mkdir(parents=True, exist_ok=True)
                (keep / f"{kind}-{safe(x['name'])}.md").write_text(old["text"], "utf8")
            if kind == "mine":
                new["chat"] = bool(old and old.get("chat"))
            db.set(key, [new if r is old else r for r in rows] if old else [*rows, new])
            return
        to = x["to"]
        if kind == "helper":
            if to.exists():
                keep.mkdir(parents=True, exist_ok=True)
                shutil.copy2(to, keep / to.name)
            new = to.with_suffix(".new")
            try:
                new.write_bytes(x["src"].read_bytes())
                os.replace(new, to)
            finally:
                new.unlink(missing_ok=True)
            return
        files = [("plugin.json", x["text"].encode("utf8"))] if kind == "server" else files_of(x["src"])[0]
        # Built beside the folder of the skills or plugins, never in it: there a half one would count. Beside it is the same drive, so the finished one lands in one step.
        place = to.parent.resolve()
        work = place.with_name(place.name + ".incoming")
        shutil.rmtree(work, ignore_errors=True)
        new = work / str(time.time_ns()) / "new"
        had = None
        try:
            for n, p in files:
                t = new / n
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_bytes(p if isinstance(p, bytes) else p.read_bytes())
            if x.get("box"):  # before the folder is there: a server without its password is of no use
                had = dict(self.app.vault.tokens().get("mcp") or {})
                self.app.vault.put("mcp", {**had, f"{to.name}.{x['name']}": x["box"]})
            swap(new, place / to.name, keep / f"{kind}-{to.name}")
        except Exception:
            if had is not None:
                self.app.vault.put("mcp", had)  # the old server goes on with the old password
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)


def install(app):
    shutil.rmtree(FETCHED, ignore_errors=True)
    i = app.importer = Importer(app)
    app.web.router.add_get("/api/import", i.look)
    app.web.router.add_post("/api/import", i.take)
