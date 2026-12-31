"""The file formats of Claude Code, read the way VOSA needs them: skills, commands, sub-agents, plugins, tool servers and CLAUDE.md.
Only reading; who copies is importer.py, who uses it is skills.py."""
import json
import os
import re
from pathlib import Path

from guard import SECRET_FILE

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".in_use"}
ONE_FILE, HEADER = 1_000_000, 20_000  # characters of one text file, and of the header in it
# what the tools of Claude Code are called here; a small model does not guess it
NAMES = {"Bash": "run_command", "PowerShell": "run_command", "Read": "read_file", "Write": "write_file", "Edit": "edit_file", "MultiEdit": "edit_file", "Grep": "search_files", "Glob": "list_files",
         "Task": "subagent", "Agent": "subagent", "TodoWrite": "update_plan", "TaskCreate": "update_plan", "TaskUpdate": "update_plan", "WebSearch": "web_search", "AskUserQuestion": "ask_user", "Skill": "use_skill"}
READS, WRITES, RUNS = {"list_files", "read_file", "search_files"}, {"write_file", "edit_file", "delete_file"}, {"run_command"}
RUN = re.compile(r"```![ \t]*\n")
_cache = {}


def text_of(p, most=ONE_FILE):
    """The text of a file, whatever Windows program wrote it: UTF-8, UTF-16, or the code page of a Czech Windows."""
    with open(p, "rb") as f:
        b = f.read(most)
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace").replace("\r\n", "\n")
    if b[:200].count(0) > len(b[:200]) // 3:
        return b.decode("utf-16-le", "replace").replace("\r\n", "\n")
    try:
        t = b.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        t = b[:e.start].decode("utf-8-sig") if len(b) == most and e.start > most - 4 else b.decode("cp1250", "replace")
    return t.replace("\r\n", "\n")


def _loader():
    """YAML without references to earlier parts: a few lines of them can grow to gigabytes. It is the slow loader on purpose, because the fast one ends the whole program when brackets are nested too deep."""
    import yaml

    class Plain(yaml.SafeLoader):
        def compose_node(self, parent, index):
            if self.check_event(yaml.events.AliasEvent):
                raise yaml.YAMLError("references are not allowed here")
            return super().compose_node(parent, index)
    return yaml, Plain


def front(text):
    """The --- header of a file as a dict, and the body. A header that is not clean YAML, for example with a colon in the description, is read line by line."""
    m = re.match(r"\s{0,20}---[ \t]*\n", text)
    end = re.compile(r"^---[ \t]*$", re.M).search(text, m.end(), m.end() + HEADER) if m else None
    if not end:
        return {}, text
    head, body = text[m.end():end.start()], text[end.end():].removeprefix("\n")
    yaml, loader = _loader()
    try:
        if len(re.findall(r"[\[{]", head)) > 200 or re.search(r"(?:[-?]\s+){12}|[\[{\s]{40}(?<=[\[{])", head):
            raise ValueError("nested too deep")  # it would take seconds, and nobody writes this
        d = yaml.load(head, Loader=loader)
        if isinstance(d, dict):
            return {str(k): v for k, v in d.items() if v is not None}, body
    except Exception:  # YAML has many ways to fail: broken dates, nesting too deep, unknown types
        pass
    out, last = {}, None
    for line in head.splitlines():
        k = re.match(r"([\w-]+):(?:\s+(.*)|$)", line)
        if k:
            last = k[1]
            out[last] = "" if (k[2] or "").strip() in (">", "|", ">-", "|-") else (k[2] or "").strip().strip("\"'")
        elif last and line.strip():
            out[last] = f"{out[last]} {line.strip()}".strip()
    return out, body


def words(v, most=4000):
    """A text or a list of the header as one line."""
    if isinstance(v, (list, tuple)):
        v = " ".join(str(x) for x in v[:200] if isinstance(x, (str, int, float)))
    return " ".join(str(v if isinstance(v, (str, int, float)) or hasattr(v, "isoformat") else "")[:most].split())


def items(v):
    """'Read, Bash(git *)' or a YAML list as a list of names."""
    if isinstance(v, list):
        return [str(x).strip() for x in v[:300] if isinstance(x, str)]
    return [x.strip() for x in re.findall(r"[^\s,()]+(?:\([^()]*\))?", str(v or "")[:HEADER])]


def yes(v, default=False):
    return default if v is None else v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "on", "1")


def parsed(f):
    """front() of a file, kept until the file changes: the list of skills is read before every message."""
    s = os.stat(f)
    key, sign = str(f), (s.st_mtime_ns, s.st_size)
    if _cache.get(key, (None,))[0] != sign:
        _cache[key] = (sign, front(text_of(f)))
    return _cache[key][1]


def inside(p, folder):
    return Path(p).resolve().is_relative_to(Path(folder).resolve())


def below(folder, name):
    """folder/name, or None when the text itself leads elsewhere. That is decided before the disk is asked: only looking at //server/share makes Windows sign in there."""
    if not isinstance(name, str) or not name.strip() or name.startswith(("/", "\\", "~")) or ":" in name or ".." in re.split(r"[\\/]", name):
        return None
    p = Path(folder) / name.replace("\\", "/")
    try:
        return p if inside(p, folder) else None
    except (OSError, ValueError):
        return None


def each(fs, read):
    """read(f) for each file; one that cannot be read is left out, and does not take the others with it."""
    out = []
    for f in fs:
        try:
            x = read(f) if Path(f).is_file() else None
        except Exception:
            x = None
        if x:
            out.append(x)
    return out


# ---------- skills ----------
def skill(f):
    h, body = parsed(f)
    name = words(h.get("name")) or f.parent.name
    about = f"{words(h.get('description'))} {words(h.get('when_to_use'))}".strip() or next((x.strip("# ").strip() for x in body.splitlines() if x.strip()), "")
    return {"name": name, "about": about, "path": str(f), "body": body, "mode": words(h.get("mode")), "listed": not yes(h.get("disable-model-invocation")), "menu": yes(h.get("user-invocable"), True)}


def skills_in(root):
    """The skills of one folder: root/<name>/SKILL.md, or root itself."""
    root = Path(root)
    found = [root / "SKILL.md"] if (root / "SKILL.md").is_file() else sorted(f for f in root.glob("*/SKILL.md") if not f.parent.name.startswith(".")) if root.is_dir() else []
    return each(found, skill)


def fill(body, folder, plugin=None):
    """The variables of Claude Code that VOSA knows the value of."""
    for k, v in (("${CLAUDE_SKILL_DIR}", folder), ("${CLAUDE_PLUGIN_ROOT}", plugin), ("${PLUGIN}", plugin)):
        if v:
            body = body.replace(k, str(v))
    return body


def tool_note(text):
    """One line that translates the names of the tools a text of Claude Code talks about. Read, Write and Edit are ordinary words too, so they count only as names."""
    text = text[:200_000]
    has = lambda n: re.search(rf"`{n}\b|\b{n}\(|\b(?:the|use|using|with)\s+{n}\b(?!\w)|\b{n} tool\b", text)
    got = {n: t for n, t in NAMES.items() if has(n)}
    return "Tool names in this text and what they are called here: " + ", ".join(f"{n} = {t}" for n, t in got.items()) + "." if got else ""


# ---------- commands ----------
def command(f, root=None):
    """A slash command as a prompt of the library: git/commit.md becomes git:commit."""
    h, body = parsed(f)
    name = ":".join(Path(f).relative_to(root).with_suffix("").parts) if root else Path(f).stem
    body = re.sub(r"!`([^`\n]+)`", r"(run `\1` first and use what it shows)", body)
    out, i = [], 0
    while (m := RUN.search(body, i)) and (end := body.find("```", m.end())) >= 0:
        out += [body[i:m.start()], "Run this first and use what it shows:\n```\n", body[m.end():end].lstrip(), "```"]
        i = end + 3
    body = "".join(out) + body[i:]
    return {"name": name, "about": words(h.get("description")), "text": body.strip()}


def commands_in(root):
    return [c for c in each(sorted(Path(root).rglob("*.md"))[:2000] if Path(root).is_dir() else [], lambda f: {**command(f, root), "path": str(f)}) if c["text"]]


# ---------- sub-agents ----------
def helper(f):
    """A sub-agent, or None for a file that is none. 'can' says which tools of VOSA it gets; None means all."""
    h, body = parsed(f)
    if not h.get("name") or not h.get("description") or not body.strip():
        return None
    want = [x.split("(")[0] for x in items(h.get("tools"))]
    can = {NAMES.get(x) for x in want} - {None} if want and "*" not in want else None
    no = {NAMES.get(x.split("(")[0]) for x in items(h.get("disallowedTools"))} - {None}
    if can is not None:
        can |= READS if can & READS or not can & (WRITES | RUNS) else set()  # one that only searches the web can at least look into the files here
    if no:
        can = (can if can is not None else READS | WRITES | RUNS) - no
    return {"name": words(h["name"]), "about": words(h["description"]), "text": body.strip(), "path": str(f), "can": sorted(can) if can is not None else None}


def helpers_in(paths):
    return each(paths, helper)


# ---------- plugins ----------
def manifest(folder):
    """plugin.json of VOSA, or .claude-plugin/plugin.json of Claude Code."""
    for f in (Path(folder) / "plugin.json", Path(folder) / ".claude-plugin" / "plugin.json"):
        if f.is_file():
            return f


def _some(folder, v, default):
    """Paths of a manifest inside the plugin; a path that leads out of it is left out."""
    ps = [below(folder, x) for x in ([v] if isinstance(v, str) else v if isinstance(v, list) else default)[:200]]
    return [p for p in ps if p and p.exists()]


def server(d):
    """One tool server with everything in the form it should have, or None."""
    if not isinstance(d, dict) or not (isinstance(d.get("command"), str) and d["command"].strip() or isinstance(d.get("url"), str)):
        return None
    if not d.get("command"):
        return {"url": d["url"]}
    a, e = d.get("args") or [], d.get("env") or {}
    plain = (str, int, float)
    bad = "Its args have to be a list in [ ]." if not isinstance(a, list) else "Its env has to be a list of names and values in { }." if not isinstance(e, dict) else ""
    return {"command": d["command"].strip(), "args": [] if bad else [str(x) for x in a if isinstance(x, plain)], "env": {} if bad else {str(k): str(v) for k, v in e.items() if isinstance(v, plain)}, **({"broken": bad} if bad else {})}


def servers_of(d):
    """{name: server} from .mcp.json or from the value in a manifest."""
    d = d.get("mcpServers", d) if isinstance(d, dict) else {}
    return {str(k): s for k, v in d.items() if (s := server(v))} if isinstance(d, dict) else {}


def plugin(folder):
    """What a plugin brings. One of Claude Code may have no manifest at all: then its folders say it."""
    folder = Path(folder)
    f = manifest(folder)
    p = json.loads(text_of(f)) if f else {}
    if not isinstance(p, dict):
        raise ValueError("it is not an object")
    servers, raw = {}, p.get("mcpServers")
    for x in _some(folder, None, [".mcp.json"]) + [y for y in (raw if isinstance(raw, list) else [raw]) if y]:
        if isinstance(x, str):
            x = next((q for q in _some(folder, x, []) if q.suffix == ".json"), None)
        if isinstance(x, Path):
            try:
                x = json.loads(text_of(x))
            except (OSError, ValueError, RecursionError):
                continue
        servers |= servers_of(x)
    given = p.get("prompts")
    prompts = [{"name": words(x["name"]), "text": x["text"]} for x in (given if isinstance(given, list) else []) if isinstance(x, dict) and words(x.get("name")) and isinstance(x.get("text"), str) and x["text"].strip()]
    cmds = p.get("commands")
    for k, v in cmds.items() if isinstance(cmds, dict) else []:
        src = next(iter(_some(folder, v.get("source"), [])), None) if isinstance(v, dict) else None
        text = next((c["text"] for c in each([src], command)), None) if src else v.get("content") if isinstance(v, dict) else None
        if isinstance(text, str) and text.strip():
            prompts.append({"name": k, "text": text})
    for x in _some(folder, cmds, ["commands"]) if not isinstance(cmds, dict) else []:
        prompts += [{"name": c["name"], "text": c["text"]} for c in (commands_in(x) if x.is_dir() else each([x], command) if x.suffix == ".md" else []) if c["text"]]
    agents = [y for x in _some(folder, p.get("agents"), ["agents"]) for y in (sorted(x.rglob("*.md")) if x.is_dir() else [x])]
    styles = [s for x in _some(folder, p.get("outputStyles"), ["output-styles"]) for s in each(sorted(x.glob("*.md")) if x.is_dir() else [x], style)]
    left = [n for n, there in (("hooks", p.get("hooks") or (folder / "hooks/hooks.json").is_file()), ("language servers", p.get("lspServers") or (folder / ".lsp.json").is_file()),
                               ("workflows", (folder / "workflows").is_dir()), ("online tool servers", any(not s.get("command") for s in servers.values()))) if there]
    return {"id": folder.name, "name": words(p.get("displayName")) or words(p.get("name")) or folder.name, "about": words(p.get("description"))[:600], "folder": folder, "servers": {k: s for k, s in servers.items() if s.get("command")},
            "prompts": prompts, "styles": styles, "skills": [x for x in _some(folder, p.get("skills"), []) + _some(folder, None, ["skills"]) if x.is_dir()] or ([folder] if (folder / "SKILL.md").is_file() else []), "agents": agents, "left": left,
            "default": p.get("defaultEnabled") is not False, "vault": words(p.get("vault"))}


def style(f):
    """An output style as a persona."""
    h, body = parsed(f)
    return {"name": (words(h.get("name")) or Path(f).stem)[:60], "about": words(h.get("description")), "text": body.strip()} if body.strip() else None


# ---------- tool servers ----------
_NAME = r"(?:key|apikey|token|secret|pass|passwd|password|passwort|heslo|passphrase|pwd|pw|pat|credentials?|auth|authorization|cookie|session|dsn|webhook|bearer|jwt|private)"
SECRET_NAME = re.compile(rf"(?:^|[_\-.\s]){_NAME}(?:$|[_\-.\s])|(?:key|token|secret|password|passwd)s?$|(?:_API|CONNECTION_STRING|DATABASE_URL)$", re.I)
SECRET_TEXT = re.compile(r"(?:^|[^\w-])(?:(?:sk|pk|rk|xox[abeprs]|glpat|pat)-|(?:ghp|gho|ghs|ghu|github_pat|hf|npm|ntn|secret|sk|pk|rk|lin_api|figd)_|AKIA|AIza|ya29\.|eyJ)(?=[\w\-.]*\d)[\w\-.]{12,}|://[^/\s:@]*:[^@\s/]+@|(?<!http)(?<!https)://[^/\s:]*:[^@\s]+@|https?://[\w-]{16,}@|discord(?:app)?\.com/api/webhooks/|\b(?:Bearer|Basic)\s+[^\s$]|\b(?:Token|ApiKey)\s+(?=\S*\d)[^\s$-]\S{5,}", re.I)
SECRET_PART = re.compile(r"(?:^|[?&;,#{:\s\"'])-{0,2}([\w.\-]{1,60})(?:\\?[\"'])?\s?[=:]\s{0,3}(?:\\?[\"'])?(?=([^\s&;,\"'\\}][^\s\"']{0,300}))", re.I)  # API_KEY=x, ?tavilyApiKey=x, X-Api-Key: x, Password=x; {"apiKey":"x"}
SECRET_WORD = re.compile(r"(?:^|\s)--?([\w\-]{1,60})\s+([^\s\-$%]\S*)")  # a whole command in one argument: npx x --api-key abc


SECRET_PATH = re.compile(r"://[^\s?#]*/(?=[\w-]{0,200}\d)(?=[\w-]{0,200}[A-Za-z])(?:[A-Za-z0-9_]{20,200}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:[/?#]|$)", re.I)  # an address that is its own password
PLAIN = re.compile(r"\d{1,7}(?:\.\d+)?(?:ms|[smhd])?|true|false|yes|no|on|off|none|null|basic|bearer|oauth2?|api[_-]?key|token|jwt", re.I)
PATH = re.compile(r"(?:[a-z]:[\\/]|~[\\/]|\.{1,2}[\\/]|/(?=[^/]+/))[^\r\n]*", re.I)
PASS = re.compile(r"pass|pwd|secret|heslo|(?:^|[_-])(?:pw|pin)(?:$|[_-])", re.I)


def _camel(n):
    return re.sub(r"(?<=[a-z\d])(?=[A-Z])", "_", n)


def _names_one(name, value):
    """Whether this is the name of a password and the value can be one: SORT_KEY=name, TOKEN_FILE=... and MAX_TOKENS=4096 are none."""
    n, v = re.sub(r"\d+$", "", _camel(name.lstrip("-"))), value.strip().strip("\\\"'")
    if not SECRET_NAME.search(n) or re.search(r"(?:path|file|dir|folder)s?$|(?:project|sort|primary|partition|cache|foreign)[_-]key$", n, re.I) or PATH.fullmatch(v):
        return False
    if "://" in v and re.search(r"(?:ur[li]|api|dsn|string)$", n, re.I):  # an address counts only when a password stands in it
        return False
    return bool(PASS.search(n)) or not PLAIN.fullmatch(v)


def is_secret(text, flag=""):
    """Whether a value or an argument holds a password. What only names a variable, like ${GITHUB_TOKEN}, does not."""
    if len(text) > 3000:
        return any(is_secret(text[i:i + 3000], flag) for i in range(0, min(len(text), 60_000), 2800))
    t = re.sub(r"(?:\b(?:Bearer|Basic|token)\s+)?\$\{[^}]*\}|\$[A-Z][A-Z\d_]*\b|%[A-Z][A-Z\d_]*%", "", text)  # $uper1 is a password, $TOKEN a name
    if not t.strip():
        return False
    return bool(flag and _names_one(flag, t) or SECRET_PATH.search(t) and "google.com/" not in t or SECRET_TEXT.search(t) or
                any(not re.match(r"https?$", m[1], re.I) and _names_one(m[1], re.split(r"[\s&;,\"'}]", m[2], maxsplit=1)[0]) for m in SECRET_PART.finditer(t)) or any(_names_one(m[1], m[2]) for m in SECRET_WORD.finditer(t)))


RUNNER = re.compile(r"(?:^|[\\/])(?:npx|npm|pnpm|bunx?|yarn|uvx?|pipx|docker|podman|node|deno)(?:\.\w+)?$", re.I)  # their -p and -u mean something else


def take_secrets(server):
    """(server with ${vault:NAME} in place of each password, {NAME: value})."""
    out, box = {"command": server["command"], "args": [], "env": {}}, {}

    def put(name, v):
        box[name] = v
        return "${vault:" + name + "}"
    before = ""
    for i, a in enumerate(server["args"]):
        flag, eq, v = a.partition("=")
        if eq and re.fullmatch(r"--?[\w-]+", flag) and is_secret(v, flag):  # --api-key=x keeps its name readable
            a = f"{flag}={put(f'arg{i}', v)}"
        elif not RUNNER.search(server["command"]) and (before in ("-p", "-k") and re.fullmatch(r"(?=.*[A-Za-z])(?=.*[\d!#%&*+?@^])[^\s/\\:$-][^\s/\\:$]{3,}", a) or re.match(r"-p[^\s=]{3,}$", a) and re.search(r"mysql|maria", server["command"], re.I) or before in ("-u", "-U", "--user") and re.fullmatch(r"[^\s:/$]+:[^\s/$]+", a) and not re.fullmatch(r"[\d:]+", a)):  # mysql -p hunter2, curl -u me:pw
            a = put(f"arg{i}", a)
        elif is_secret(a, before if before.startswith("-") and "=" not in before and not a.startswith("--") else ""):
            a = put(f"arg{i}", a)
        out["args"].append(a)
        before = a
    for k, v in server["env"].items():
        out["env"][k] = put(k, v) if is_secret(v, k) else v
    return out, box


def expand(s, env, vault, folder):
    """The variables in a command, an argument or a value: the plugin's folder, the vault, and the variables of Windows with their defaults. A password can name variables too, like Bearer ${TOKEN}."""
    names = {k.upper(): v for k, v in env.items()}  # Windows does not care for capitals

    def one(m):
        name, has, default = m[1].partition(":-")
        if name.startswith("vault:"):
            if name[6:] not in vault:
                raise ValueError("Its password is missing. Bring this server over again.")
            return re.sub(r"\$\{((?!vault:)[^}]+)\}", one, vault[name[6:]])
        if name in ("CLAUDE_PLUGIN_ROOT", "PLUGIN", "CLAUDE_SKILL_DIR"):
            return str(folder)
        if name == "CLAUDE_PLUGIN_DATA":
            return names.get("HOME", "")
        if name.upper() not in names and not has:
            raise ValueError(f"It needs the variable {name}, which is not set on this PC.")
        return names.get(name.upper()) or default
    return re.sub(r"\$\{([^{}]+)\}", one, str(s))


# ---------- CLAUDE.md ----------
def no_comments(text):
    """Without <!-- comments -->, but code keeps them. One pass from front to end, however strange the text is."""
    out, note, code, inline = [], None, "", False
    for line in text.split("\n"):
        if note is None and (m := re.match(r"\s{0,20}(`{3,}|~{3,})", line)):
            code = "" if code and m[1].startswith(code) else code or m[1]
        if code and note is None:
            out.append(line)
            continue
        kept, i = "", 0
        while i <= len(line):
            if note is None:
                j = line.find("<!--", i)
                if j < 0:
                    kept += line[i:]
                    break
                kept, i, note, inline = kept + line[i:j], j + 4, [line[j:]], False
            else:
                j = line.find("-->", i)
                if j < 0:
                    if len(note) > 1 or i == 0:
                        note.append(line)
                    break
                i, note = j + 3, None
        if note is None or kept.strip():
            out.append(kept)
            inline = bool(note)
    if note and inline:
        out[-1] += note.pop(0)
    return "\n".join(out + (note or []))  # a comment that never ends is none


def instructions(f, root=None, depth=4, seen=None):
    """A CLAUDE.md with the files it names with @path put in their place, as Claude Code does it (four levels deep, not inside code). With a root, only files inside it."""
    f, seen = Path(f), seen if seen is not None else set()
    seen.add(str(f.resolve()))
    out, code = [], False
    for line in no_comments(front(text_of(f))[1]).split("\n"):
        code ^= line.lstrip().startswith("```")

        def one(m):
            name = m[1].replace("\\ ", " ").rstrip(".,;:)")
            if name.startswith(("//", "\\\\")) or len(seen) > 40 or not depth:
                return m[0]
            if root:
                p = below(f.parent, name.removeprefix("./"))
            else:
                p = Path(os.path.expanduser(name))
                p = p if p.is_absolute() else f.parent / p
            try:
                if p and p.suffix.lower() in (".md", ".txt", "") and p.is_file() and str(p.resolve()) not in seen and not SECRET_FILE.search(p.name) and (not root or inside(p, root)):
                    return instructions(p, root, depth - 1, seen)
            except (OSError, ValueError):
                pass
            return m[0]
        out.append(line if code or "@" not in line else re.sub(r"(?<![\w`])@((?:\\ |[^\s`]){1,400})", one, line))
    return "\n".join(out).strip()
