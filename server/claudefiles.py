"""The file formats of Claude Code, read the way VOSA needs them: skills, commands, sub-agents, plugins, tool servers and CLAUDE.md.
Only reading; who copies is importer.py, who uses it is skills.py."""
import json
import os
import re
from pathlib import Path

from guard import SECRET_FILE

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".in_use"}
ONE_FILE = 1_000_000  # characters of one text file
FRONT = 20_000  # characters of a --- header; real ones have a few hundred
# what the tools of Claude Code are called here; a small model does not guess it
NAMES = {"Bash": "run_command", "PowerShell": "run_command", "Read": "read_file", "Write": "write_file", "Edit": "edit_file", "MultiEdit": "edit_file", "Grep": "search_files", "Glob": "list_files",
         "Task": "subagent", "Agent": "subagent", "TodoWrite": "update_plan", "TaskCreate": "update_plan", "TaskUpdate": "update_plan", "WebSearch": "web_search", "AskUserQuestion": "ask_user", "Skill": "use_skill"}
READS, WRITES, RUNS = {"list_files", "read_file", "search_files"}, {"write_file", "edit_file", "delete_file"}, {"run_command"}
_cache = {}


def text_of(p):
    with open(p, encoding="utf8", errors="replace") as f:
        return f.read(ONE_FILE).lstrip("\ufeff")


def front(text):
    """The --- header of a file as a dict, and the body. A header that is not clean YAML, for example with a colon in the description, is read line by line.
    So is one that uses *names for parts it repeats: a few hundred bytes of them can stand for more text than the memory holds."""
    m = re.match(r"\s*---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)(.*)", text, re.S)
    if not m:
        return {}, text
    import yaml

    class Loader(yaml.SafeLoader):  # not the C one: a header of nothing but [ ends the whole program there, here it is only an error
        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise yaml.YAMLError("repeated parts")
            return super().compose_node(parent, index)
    try:
        d = yaml.load(m[1], Loader=Loader) if len(m[1]) <= FRONT else None
        if isinstance(d, dict):
            str(d)  # what cannot be written as text, like a number with 5000 digits, must show up here
            return {str(k): v for k, v in d.items() if v is not None}, m[2]
    except Exception:  # the loader also lets KeyError, AttributeError and RecursionError out
        pass
    out, last = {}, None
    for line in m[1][:FRONT].splitlines():
        k = re.match(r"([\w-]+):(?:\s+(.*)|$)", line)
        if k:
            last = k[1]
            out[last] = "" if (k[2] or "").strip() in (">", "|", ">-", "|-") else (k[2] or "").strip().strip("\"'")
        elif last and line.strip():
            out[last] = f"{out[last]} {line.strip()}".strip()
    return out, m[2]


def words(v):
    """A text or a list of the header as one line."""
    return " ".join(str(x) for x in v) if isinstance(v, list) else " ".join(str(v if v is not None else "").split())


def items(v):
    """'Read, Bash(git *)' or a YAML list as a list of names."""
    return [str(x).strip() for x in v] if isinstance(v, list) else [x.strip() for x in re.split(r"[,\s]+(?![^()]*\))", str(v or "")) if x.strip()]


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


def far(p):
    """A path to another PC (//host/share). Only asking whether it exists already sends the name and the password hash of the user there."""
    return bool(re.match(r"[\\/]{2}", str(p)))


def within(folder, x):
    """folder/x, or None when x is not a relative path or leads out. Told from the text first, so that nothing outside is touched."""
    if not isinstance(x, str) or re.match(r"[\\/~]|[A-Za-z]:", x) or "\0" in x:
        return None
    p = Path(folder) / x
    return p if inside(p, folder) else None


# ---------- skills ----------
def skill(f):
    h, body = parsed(f)
    name = words(h.get("name")) or f.parent.name
    about = f"{words(h.get('description'))} {words(h.get('when_to_use'))}".strip() or next((x.strip("# ").strip() for x in body.splitlines() if x.strip()), "")
    return {"name": name, "about": about, "path": str(f), "body": body, "mode": words(h.get("mode")), "listed": not yes(h.get("disable-model-invocation")), "menu": yes(h.get("user-invocable"), True)}


def skills_in(root, bad=None):
    """The skills of one folder: root/<name>/SKILL.md, or root itself. One that cannot be read is left out; bad(file, error) hears of it."""
    root = Path(root)
    found = [root / "SKILL.md"] if (root / "SKILL.md").is_file() else sorted(root.glob("*/SKILL.md")) if root.is_dir() else []
    out = []
    for f in found:
        try:
            out.append(skill(f))
        except Exception as e:
            bad and bad(f, e)
    return out


def fill(body, folder, plugin=None):
    """The variables of Claude Code that VOSA knows the value of."""
    for k, v in (("${CLAUDE_SKILL_DIR}", folder), ("${CLAUDE_PLUGIN_ROOT}", plugin), ("${PLUGIN}", plugin)):
        if v:
            body = body.replace(k, str(v))
    return body


def tool_note(text):
    """One line that translates the names of the tools a text of Claude Code talks about. Read, Write and Edit are ordinary words too, so they count only as names."""
    has = lambda n: re.search(rf"`{n}\b|\b{n}\(|\b(?:the|use|using|with)\s+{n}\b(?!\w)|\b{n} tool\b", text)
    got = {n: t for n, t in NAMES.items() if has(n)}
    return "Tool names in this text and what they are called here: " + ", ".join(f"{n} = {t}" for n, t in got.items()) + "." if got else ""


# ---------- commands ----------
def command(f, root=None):
    """A slash command as a prompt of the library: git/commit.md becomes git:commit."""
    h, body = parsed(f)
    name = ":".join(Path(f).relative_to(root).with_suffix("").parts) if root else Path(f).stem
    body = re.sub(r"!`([^`\n]+)`", r"(run `\1` first and use what it shows)", body)
    body = re.sub(r"```![ \t]*\n(.*?)```", r"Run this first and use what it shows:\n```\n\1```", body, flags=re.S)
    return {"name": name, "about": words(h.get("description")), "text": body.strip()}


def commands_in(root, bad=None):
    out = []
    for f in sorted(Path(root).rglob("*.md")) if Path(root).is_dir() else []:
        try:
            c = command(f, root)
        except Exception as e:
            bad and bad(f, e)
            continue
        if c["text"]:
            out.append({**c, "path": str(f)})
    return out


# ---------- sub-agents ----------
def helper(f):
    """A sub-agent, or None for a file that is none. 'can' says which tools of VOSA it gets; None means all."""
    h, body = parsed(f)
    if not h.get("name") or not h.get("description") or not body.strip():
        return None
    can = {NAMES.get(re.sub(r"\(.*", "", x, flags=re.S)) for x in items(h["tools"])} - {None} if h.get("tools") else None
    no = {NAMES.get(re.sub(r"\(.*", "", x, flags=re.S)) for x in items(h.get("disallowedTools"))} - {None}
    if can is not None:
        can |= READS if can & READS or not can else set()
    if no:
        can = (can if can is not None else READS | WRITES | RUNS) - no
    return {"name": words(h["name"]), "about": words(h["description"]), "text": body.strip(), "path": str(f), "can": sorted(can) if can is not None else None}


def helpers_in(paths, bad=None):
    out = []
    for f in paths:
        try:
            a = helper(f)
        except Exception as e:
            bad and bad(f, e)
            continue
        if a:
            out.append(a)
    return out


# ---------- plugins ----------
def manifest(folder):
    """plugin.json of VOSA, or .claude-plugin/plugin.json of Claude Code."""
    for f in (Path(folder) / "plugin.json", Path(folder) / ".claude-plugin" / "plugin.json"):
        if f.is_file():
            return f


def _some(folder, v, default):
    """Paths of a manifest inside the plugin; a path that leads out of it is left out."""
    ps = [within(folder, x) for x in ([v] if isinstance(v, str) else v if isinstance(v, list) else default)]
    return [p for p in ps if p and p.exists()]


def servers_of(d):
    """{name: server} from .mcp.json or from the value in a manifest."""
    d = d.get("mcpServers", d) if isinstance(d, dict) else {}
    return {str(k): v for k, v in d.items() if isinstance(v, dict) and (v.get("command") or v.get("url"))} if isinstance(d, dict) else {}


def plugin(folder):
    folder = Path(folder)
    f = manifest(folder)
    p = json.loads(text_of(f))
    if not isinstance(p, dict):
        raise ValueError("it is not an object")
    servers, raw = {}, p.get("mcpServers")
    for x in _some(folder, None, [".mcp.json"]) + [y for y in (raw if isinstance(raw, list) else [raw]) if y]:
        if isinstance(x, str):
            x = next((q for q in _some(folder, x, []) if q.suffix == ".json"), None)
        if isinstance(x, Path):
            try:
                x = json.loads(text_of(x))
            except (OSError, ValueError):
                continue
        servers |= servers_of(x)
    prompts = [x for x in p.get("prompts") or [] if isinstance(x, dict) and x.get("name") and x.get("text")]
    cmds = p.get("commands")
    for k, v in cmds.items() if isinstance(cmds, dict) else []:
        src = next(iter(_some(folder, v.get("source"), [])), None) if isinstance(v, dict) else None
        text = command(src)["text"] if src and src.is_file() else v.get("content") if isinstance(v, dict) else None
        if text:
            prompts.append({"name": k, "text": text})
    for x in _some(folder, cmds, ["commands"]) if not isinstance(cmds, dict) else []:
        prompts += [{"name": c["name"], "text": c["text"]} for c in (commands_in(x) if x.is_dir() else [command(x)] if x.suffix == ".md" else [])]
    agents = [y for x in _some(folder, p.get("agents"), ["agents"]) for y in (sorted(x.rglob("*.md")) if x.is_dir() else [x])]
    left = [n for n, there in (("hooks", p.get("hooks") or (folder / "hooks/hooks.json").is_file()), ("language servers", p.get("lspServers") or (folder / ".lsp.json").is_file()),
                               ("workflows", (folder / "workflows").is_dir()), ("online tool servers", any(not s.get("command") for s in servers.values()))) if there]
    return {"id": folder.name, "name": words(p.get("displayName") or p.get("name")) or folder.name, "about": words(p.get("description")), "folder": folder, "servers": {k: s for k, s in servers.items() if s.get("command")},
            "prompts": prompts, "skills": _some(folder, p.get("skills"), []) + _some(folder, None, ["skills"]), "agents": agents, "left": left, "default": p.get("defaultEnabled") is not False}


# ---------- tool servers ----------
SECRET_NAME = re.compile(r"key|token|secret|passw|pwd|credential|auth|cookie|session|dsn|connection", re.I)
SECRET_TEXT = re.compile(r"\b(sk|pk|ghp|gho|ghs|github_pat|glpat|xox[abp]|AKIA|AIza|hf|npm|ntn|secret)[-_]?[A-Za-z0-9_\-]{12,}|://[^/\s:@]+:[^@\s/]+@|\bBearer\s+\S+", re.I)
SECRET_FLAG = re.compile(r"^--?[\w-]*(key|token|secret|passw|pwd|auth|credential)[\w-]*$", re.I)


def checked(server):
    """The server itself, or a ValueError that says what is wrong with it."""
    args, env = server.get("args") or [], server.get("env") or {}
    if not isinstance(server.get("command"), str):
        raise ValueError("Its command is not a text.")
    if not isinstance(args, list) or any(isinstance(x, (list, dict)) for x in args):
        raise ValueError("Its args are not a list of texts.")
    if not isinstance(env, dict) or any(isinstance(x, (list, dict)) for x in env.values()):
        raise ValueError("Its env is not a list of names with a text each.")
    return server


def take_secrets(server):
    """(server with ${vault:NAME} in place of each password, {NAME: value}). What only names a variable of Windows, like ${GITHUB_TOKEN}, stays."""
    checked(server)
    out, box = {"command": str(server["command"]), "args": [], "env": {}}, {}
    var = lambda v: re.fullmatch(r"\$\{[^}]+\}", v)

    def put(name, v):
        box[name] = v
        return "${vault:" + name + "}"
    before = ""
    for i, a in enumerate(str(x) for x in server.get("args") or []):
        flag, eq, v = a.partition("=")
        if eq and SECRET_FLAG.match(flag) and v and not var(v):
            a = f"{flag}={put(f'arg{i}', v)}"
        elif not var(a) and (SECRET_TEXT.search(a) or SECRET_FLAG.match(before) and not a.startswith("-")):
            a = put(f"arg{i}", a)
        out["args"].append(a)
        before = a
    for k, v in (server.get("env") or {}).items():
        v = str(v)
        out["env"][k] = put(k, v) if v and not var(v) and (SECRET_NAME.search(k) or SECRET_TEXT.search(v)) else v
    return out, box


def expand(s, env, vault, folder):
    """The variables in a command, an argument or a value: the plugin's folder, the vault, and the variables of Windows with their defaults."""
    s = fill(str(s), folder, folder)

    def one(m):
        name, _, default = m[1].partition(":-")
        if name.startswith("vault:"):
            if name[6:] not in vault:
                raise ValueError("Its password is missing. Import it again.")
            return vault[name[6:]]
        if name == "CLAUDE_PLUGIN_DATA":
            return env.get("HOME", "")
        if name not in env and not _:
            raise ValueError(f"It needs the variable {name}, which is not set on this PC.")
        return env.get(name) or default
    return re.sub(r"\$\{([^}]+)\}", one, s)


# ---------- CLAUDE.md ----------
def uncommented(s):
    """Without <!-- comments -->, in one pass: a pattern looks through the whole rest again for each one that is never closed."""
    out, at = [], 0
    while (a := s.find("<!--", at)) >= 0 and (b := s.find("-->", a + 4)) >= 0:
        out.append(s[at:a])
        at = b + 3
    return "".join(out) + s[at:]


def instructions(f, depth=4, seen=None):
    """A CLAUDE.md with the files it names with @path put in their place, as Claude Code does it (four levels deep, not inside code)."""
    f, seen = Path(f), seen if seen is not None else set()
    seen.add(str(f.resolve()))
    out, code = [], False
    for line in uncommented(front(text_of(f))[1]).splitlines():
        code ^= line.lstrip().startswith("```")

        def one(m):
            p = Path(os.path.expanduser(m[1].replace("\\ ", " ")))
            try:
                if far(p):
                    return m[0]
                p = p if p.is_absolute() else f.parent / p
                if depth and p.suffix.lower() in (".md", ".txt", "") and p.is_file() and str(p.resolve()) not in seen and not SECRET_FILE.search(p.name):
                    return instructions(p, depth - 1, seen)
            except (OSError, ValueError):
                pass
            return m[0]
        out.append(line if code else re.sub(r"(?<![\w`])@((?:~|\.{1,2}|[A-Za-z]:)?(?:\\ |[^\s`\\])+)", one, line))
    return "\n".join(out).strip()
