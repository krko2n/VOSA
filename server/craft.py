"""What helps a model to code well, apart from the model itself (RESEARCH-HARNESS.md). Every part can be switched off with VOSA_CRAFT_OFF=think,verify,... to measure it."""
import ast
import contextlib
import difflib
import json
import os
import re
import subprocess
import time
import tomllib
from collections import Counter
from functools import lru_cache
from pathlib import Path

import yaml

import readers
from paths import DEV, NODE_DIR, PYTHON, SCRATCH

OFF = set(filter(None, os.environ.get("VOSA_CRAFT_OFF", "").split(",")))
ALIAS = {"file_path": "path", "filename": "path", "file": "path", "old_string": "old_text", "new_string": "new_text", "old_str": "old_text", "new_str": "new_text", "cmd": "command",
         "contents": "content", "timeout": "seconds", "timeout_ms": "seconds", "query": "text", "pattern": "text"}


SOURCE = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".rb", ".php", ".kt", ".swift", ".html", ".css", ".vue", ".svelte", ".sql", ".sh", ".ps1", ".lua", ".gd"}
_big = {}


def big(folder):
    """More than 100 KB of source text: a real project, not a small job. Looked up once per folder and hour."""
    if not folder:
        return False
    key = (str(folder), int(time.time() // 3600))
    if key not in _big:
        size = seen = 0
        for d, dirs, files in os.walk(folder):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__", "venv", "dist", "build", "target", "vendor")]
            for f in files:
                seen += 1
                if os.path.splitext(f)[1].lower() in SOURCE:
                    with contextlib.suppress(OSError):
                        size += os.path.getsize(os.path.join(d, f))
            if size > 100_000 or seen > 20_000:
                break
        _big[key] = size > 100_000
    return _big[key]


def on(part):
    return part not in OFF and "all" not in OFF


# ---------- calls ----------
def nullable(s):
    """May a field with this schema be null? Tools of plugins have such fields; a field that says nothing about its type takes everything."""
    if not isinstance(s, dict):
        return True
    if either := s.get("anyOf") or s.get("oneOf"):
        return any(map(nullable, either))
    kind = s.get("type")
    return s.get("nullable") is True or (None in s["enum"] if isinstance(s.get("enum"), list) else kind is None or "null" in (kind if isinstance(kind, list) else [kind]))


def arguments(text, schema, cut=False):
    """The arguments of a call. A missing bracket at the end and the usual other names are put right; the rest is an error in plain words. cut: the model did not come to the end of its answer."""
    try:
        a = json.loads(text or "{}")
    except ValueError:
        a = None
        if cut:  # half a text must not replace a whole file
            raise ValueError("The call was cut off before its end, so nothing was done. Send it again; write a long file in parts: first a short one, then add to it with edit_file.") from None
        for end in ('"}', "}", "]}", '"]}', "}}") if on("errors") else ():
            try:
                a = json.loads(text + end)
                break
            except ValueError:
                continue
        if a is None:
            raise ValueError("The arguments are not valid JSON. Send the whole call again; quotes and line breaks inside a text must be escaped.") from None
    p = (schema or {}).get("parameters") or {}
    props = p.get("properties") or {}
    if not isinstance(a, dict):
        raise ValueError(f"The arguments must be an object with {', '.join(props)}.")
    if on("errors") and props:
        for k in [k for k in a if k not in props and ALIAS.get(k) in props and ALIAS[k] not in a]:
            a[ALIAS[k]] = a.pop(k)
        gone = [k for k in p.get("required") or [] if k not in a or a[k] is None and not nullable(props.get(k))]
        if gone:
            raise ValueError(f"{schema['name']} needs {', '.join(p['required'])}. Missing: {', '.join(gone)}. You sent: {', '.join(a) or 'nothing'}.")
    return a


# ---------- edits ----------
def swap(text, old, new):
    """(new text, "") or (None, what is wrong and where to look). The line ends of the file stay as they are."""
    if not old:
        return None, "old_text is empty. Use write_file for a new file, or give the text that stands before the new part."
    n = text.count(old)
    if n == 1 and ("\r\n" not in text or "\n" not in new):
        return text.replace(old, new, 1), ""
    if not on("errors"):
        return None, f"old_text occurs {n} times; it must occur exactly once. Read the file and copy the text exactly."
    flat, o, w = (x.replace("\r\n", "\n") for x in (text, old, new))
    back = lambda s: readers.ends(text, s)
    n = flat.count(o)
    if n == 1:
        return back(flat.replace(o, w, 1)), ""
    lines, want = flat.split("\n"), o.strip("\n").split("\n")
    if n > 1:
        at, i = [], flat.find(o)
        while i >= 0 and len(at) < 8:
            at.append(str(flat.count("\n", 0, i) + 1))
            i = flat.find(o, i + 1)
        return None, f"old_text occurs {n} times, at lines {', '.join(at)}. Add a line before or after it, so that it fits only one place."
    # the same lines, only indented differently or with spaces at the end
    bare = [x.strip() for x in want]
    hits = [i for i in range(len(lines) - len(want) + 1) if [x.strip() for x in lines[i:i + len(want)]] == bare] if any(bare) else []
    if len(hits) == 1:
        i = hits[0]
        lead = lambda s: s[:len(s) - len(s.lstrip())]
        pairs = {(lead(a), lead(b)) for a, b in zip(want, lines[i:i + len(want)]) if a.strip()}
        if len({len(b) - len(a) for a, b in pairs}) == 1 and len({b[:1] for _, b in pairs if b}) < 2:  # all lines are shifted by the same step
            by, sign = len(next(iter(pairs))[1]) - len(next(iter(pairs))[0]), next((b[:1] for _, b in pairs if b), " ")
            fit = [(sign * by + x if by >= 0 else x[min(-by, len(lead(x))):]) if x.strip() else x for x in w.strip("\n").split("\n")]
            return back("\n".join(lines[:i] + fit + lines[i + len(want):])), ""
    best = _closest(lines, len(want), o)
    a, b = max(0, best - 1), min(len(lines), best + min(len(want), 25) + 1)
    return None, f"old_text is not in the file. The closest place, lines {a + 1} to {b}, is exactly:\n" + "\n".join(lines[a:b]) + "\nCopy from there."


def _closest(lines, size, old):
    """The line where the most similar place of this many lines begins. The cheap look counts letters, moving down line by line; the exact comparison is slow, so only the best six get it, and only while they can still win."""
    if len(lines) > 20_000:
        return 0
    want, have, both, room, rank = Counter(old), Counter(), 0, -1, []
    letters = [Counter(x + "\n") for x in lines]
    for i in range(len(lines)):
        for c, n in letters[i].items():  # both: how many letters the place and old_text have in common
            h, w = have[c], want[c]
            have[c] = h + n
            both += min(h + n, w) - h if h < w else 0
        room += len(lines[i]) + 1
        if i >= size:
            for c, n in letters[i - size].items():
                h, w = have[c], want[c]
                have[c] = h - n
                both -= min(h, w) - min(h - n, w)
            room -= len(lines[i - size]) + 1
        if i >= size - 1 or i == len(lines) - 1:
            end = have["\n"] <= want["\n"]  # the last line of a place has no line end
            rank.append((-2 * (both - end) / ((room + len(old)) or 1), max(0, i - size + 1)))
    best, top = 0, -1
    for quick, i in sorted(rank)[:6]:
        if -quick > top:
            r = difflib.SequenceMatcher(None, "\n".join(lines[i:i + size]), old, autojunk=False).ratio()
            if r > top:
                best, top = i, r
    return best


def shown(before, after, cap=1500):
    """The changed places of a file after an edit, as they stand there now (no line numbers in the text, the model would copy them into its next edit). Without them models read the file again: 15 to 27% of all edits instead of 9 to 12% (Harness Leaderboard, Dec 2026)."""
    if not on("shown") or before is None or after is None or before == after:
        return ""
    a, b = (x.replace("\r\n", "\n").split("\n") for x in (before, after))
    head = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))  # equal lines at both ends are cut off first: quick even in big files
    tail = next((i for i, (x, y) in enumerate(zip(reversed(a[head:]), reversed(b[head:]))) if x != y), min(len(a), len(b)) - head)
    ops = difflib.SequenceMatcher(None, a[head:len(a) - tail], b[head:len(b) - tail], autojunk=False).get_opcodes() if len(a) + len(b) - 2 * (head + tail) < 1200 else [("replace", 0, 0, 0, len(b) - tail - head)]
    spans = []
    for tag, _, _, j1, j2 in ops:
        if tag != "equal":
            lo, hi = max(0, head + j1 - 2), min(len(b), head + j2 + 2)
            if spans and lo <= spans[-1][1]:
                spans[-1][1] = max(hi, spans[-1][1])
            else:
                spans.append([lo, hi])
    out, used = [], 0
    for lo, hi in spans:
        out.append(f"Lines {lo + 1} to {hi} are now:")
        for i in range(lo, hi):
            used += min(len(b[i]), 300) + 1
            if used > cap:
                return "\n" + "\n".join(out) + "\n[... the rest of the change is as you wrote it ...]"
            out.append(b[i][:300])
    return "\n" + "\n".join(out) if out else ""


def plain(out):
    """What a person would see of a command's output: no colours, and of a progress bar only its last state."""
    out = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", out.replace("\r\n", "\n"))
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in out.split("\n")) if "\r" in out else out


def tested(out, code=0):
    """(passed, failed) of the last run of tests in an output; None where no such number stands. "pytest | tail" ends with 0 whatever failed, so the words count as well."""
    cargo = [(int(a), int(b)) for a, b in re.findall(r"(?m)^test result: \w+\. (\d+) passed; (\d+) failed", out)]
    if cargo:  # one line for each part of the project
        return sum(a for a, _ in cargo), sum(b for _, b in cargo)
    bad = re.findall(r"(?m)^\s*(?:=+ |Tests:?\s+)?(\d+) (?:failed|failing)(?=,| in | \||\s*(?:$|\())|^\S fail (\d+)|^FAILED \((?:failures|errors)=(\d+)|^Failed!.*?Failed:\s+(\d+)", out)
    err = re.findall(r"(?m)^=* ?(?:\d+ (?:failed|passed), )*(\d+) errors? in [\d.]+s", out)
    good = re.findall(r"(\d+) pass(?:ed|ing)?\b|^\S pass (\d+)|^Ran (\d+) tests?|^(?:Passed|Failed)!.*?Passed:\s+(\d+)", out, re.M)
    one = lambda L: int(next(x for x in L[-1] if x)) if L else None
    n, f = one(good), (one(bad) or 0) + (int(err[-1]) if err else 0)
    if n is not None and re.search(r"(?m)^Ran \d+ tests?", out) and f:  # unittest counts the failed ones too
        n -= f
    return n, f or (0 if n is not None and not code else None)


def short(text, cap):
    """Long results keep whole lines: a third from the start, two thirds from the end, where the last error stands in 2 of 3 cases."""
    if len(text) <= cap:
        return text
    if not on("trim"):
        return text[:cap // 2] + "\n[... cut ...]\n" + text[-cap // 2:]
    a, b = text[:cap // 3], text[-(cap * 2 // 3):]
    a, b = a[:a.rfind("\n") + 1] or a, b[b.find("\n") + 1:] if "\n" in b[:-1] else b
    first, last, n = a.count("\n") + 1, text.count("\n", 0, len(text) - len(b)), text.count("\n") + 1
    where = f"lines {first} to {last} of {n}" if last >= first else f"{len(text) - len(a) - len(b)} characters"
    return a.rstrip("\n") + f"\n[... {where} left out; for a part of them use a narrower call, such as grep, head or sed -n ...]\n" + b


def _read(tool, *args, text):
    """What one of the portable coding tools says about a text. It gets the text only, no settings of the project, and runs nothing of it."""
    exe = next((p for p in (DEV / tool, NODE_DIR / tool, PYTHON.parent / tool) if p.exists()), None)
    if not exe:
        return ""
    r = subprocess.run([str(exe), *args], input=text, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=10, creationflags=0x08000000, cwd=str(SCRATCH))
    return r.stderr + "\n" + (r.stdout if r.returncode or tool.startswith("php") else "")


def _scripts(html):
    """The scripts inside a page, each on its own lines, so that the numbers fit the file."""
    for m in re.finditer(r"(?is)<script\b([^>]*)>(.*?)</script\s*>", html):
        kind = re.search(r"""(?i)\btype\s*=\s*["']?([^"'\s>]+)""", m[1])
        if not re.search(r"(?i)\bsrc\s*=", m[1]) and (not kind or kind[1].lower() in ("module", "text/javascript", "application/javascript")):
            yield "\n" * html.count("\n", 0, m.start(2)) + m[2]


ESBUILD = "node/node_modules/@esbuild/win32-x64/esbuild.exe"
JS = r"\[ERROR\] (?P<what>.+)\s+<stdin>:(?P<line>\d+)"
# ending -> (program, arguments, how it names the mistake and the line)
READS = {
    **{x: (ESBUILD, ["--loader=" + x[1:].replace("mts", "ts").replace("cts", "ts"), "--log-level=error", "--log-limit=1", "--color=false"], JS) for x in (".ts", ".mts", ".cts", ".tsx", ".jsx")},
    ".css": (ESBUILD, ["--loader=css", "--log-level=warning", "--log-limit=1", "--color=false"], r"\[WARNING\] (?P<what>.+) \[css-syntax-error\]\s+<stdin>:(?P<line>\d+)"),
    ".go": ("go/bin/gofmt.exe", ["-e"], r"<standard input>:(?P<line>\d+):\d+: (?P<what>.+)"),
    ".rs": ("rust/bin/rustfmt.exe", ["--edition", "2024", "--emit", "stdout"], r"error(?:\[\w+\])?: (?P<what>.+)\s+--> <stdin>:(?P<line>\d+)"),
    ".php": ("php/php.exe", ["-n", "-l"], r"Parse error:\s*(?P<what>.+?) in .+ on line (?P<line>\d+)"),
    ".sh": ("bin/shfmt.exe", [], r"<standard input>:(?P<line>\d+):\d+: (?P<what>.+)"),
}
NAMES = ["check", "--isolated", "--no-cache", "--select", "F821,F823", "--output-format", "concise", "--stdin-filename", "x.py", "-"]


@lru_cache(maxsize=8)
def names(text):
    """Names in a Python file that exist nowhere: a forgotten import or a misspelt variable, which otherwise show only when that line runs. Kept, because the text after an edit is the text before the next one."""
    return [(int(m[1]), m[2]) for m in re.finditer(r"(?m)^x\.py:(\d+):\d+: F82\d (.+)$", _read("bin/ruff.exe", *NAMES, text=text))] if text else []


def syntax(path, text, before=None):
    """One line about a mistake that would stop the file from running, or nothing. The file is only read, never run."""
    if not on("syntax") or text is None or len(text) > 400_000:
        return ""
    p = Path(path)
    ext, line, what = p.suffix.lower(), None, ""
    try:
        if ext == ".py":
            ast.parse(text)
            if on("names"):
                new = names(text)
                old = {w for _, w in names(before)} if new else ()  # nothing to report needs no look at the text before: one program start less for nearly every edit
                new = [f"line {n}: {w}" for n, w in new if w not in old]
                if new:
                    return "\nNote: " + "; ".join(new[:4]) + ". Add what is missing (an import, a definition), or put the name right."
        elif ext == ".json" and not (p.name.startswith(("tsconfig", "jsconfig")) or p.parent.name == ".vscode"):  # these may hold comments
            json.loads(text)
        elif ext == ".toml":
            tomllib.loads(text)
        elif ext in (".yml", ".yaml") and "{{" not in text and "{%" not in text:
            for _ in yaml.parse(text):
                pass
        elif ext in (".js", ".mjs", ".cjs"):
            r = subprocess.run([str(NODE_DIR / "node.exe"), "--check", str(path)], capture_output=True, text=True, encoding="utf8", errors="replace", timeout=10, creationflags=0x08000000)
            if r.returncode:
                at, m = re.search(r":(\d+)\s*$", r.stderr.split("\n")[0].strip()), re.search(r"(?m)^SyntaxError: .*", r.stderr)
                line, what = at and at[1], m[0] if m else ""
        elif ext in READS or ext in (".html", ".htm"):
            tool, args, how = READS.get(ext) or (ESBUILD, ["--loader=js", *READS[".ts"][1][1:]], JS)
            for part in [text] if ext in READS else _scripts(text):
                m = re.search(how, _read(tool, *args, text=part))
                if m:
                    line, what = m["line"], m["what"].strip()
                    break
        if what:
            return f"\nBut it does not run: {what}{f' in line {line}' if line else ''}. Fix this first."
    except SyntaxError as e:
        return f"\nBut it does not run: {type(e).__name__}: {e.msg} in line {e.lineno}. Fix this first."
    except json.JSONDecodeError as e:
        return f"\nBut it is not valid JSON: {e.msg} in line {e.lineno}. Fix this first."
    except tomllib.TOMLDecodeError as e:
        return f"\nBut it is not valid TOML: {e}. Fix this first."
    except yaml.YAMLError as e:
        at = getattr(e, "problem_mark", None)
        return f"\nBut it is not valid YAML: {getattr(e, 'problem', e)}{f' in line {at.line + 1}' if at else ''}. Fix this first."
    except (ValueError, RecursionError, MemoryError, OSError, subprocess.TimeoutExpired):
        pass
    return ""


def eaten(cmd):
    """Code between double quotes on the bash command line loses its `...` and $... before the program sees it; the output then says something about other code. One line that shows the safe way, or nothing."""
    if not on("quotes"):
        return ""
    for m in re.finditer(r'\b(node|python3?|php|ruby|perl)(?:\s+-[\w=-]+)*?\s+-(?:e|c|r|p|pe)\s+"((?:[^"\\]|\\.)*)"', cmd, re.S):
        if re.search(r"(?<!\\)(?:\\\\)*(?:`|\$[\w{(])", m[2]):
            return (f"\nNote: between double quotes bash replaced the `...` and $... in this code before {m[1]} saw it, so this did not test what you wrote. "
                    f"Send code like this: {m[1]} - <<'EOF' (the code) EOF, each on its own line.")
    return ""


TESTS = re.compile(r"\b(pytest|unittest|vitest|jest|mocha|phpunit|ctest|(npm|pnpm|yarn)( run)? test|node --test|(go|cargo|dotnet|mvn) test)\b")


def patience(cmd, asked, download, night):
    """Seconds without any output after which a command is stopped. An endless loop in a test must not cost ten minutes (seen on 24 Dec 2026); downloads and Night jobs may be silent for longer."""
    try:
        asked = float(asked or 0)
    except (TypeError, ValueError):
        asked = 0
    if asked:
        return max(5, min(asked / 1000 if asked > 3600 else asked, 3600))  # other tools count in thousandths
    if night:
        return 600 if TESTS.search(cmd) else None
    return 600 if download else 120


SOURCE = set(".py .js .mjs .cjs .ts .tsx .jsx .html .htm .css .go .rs .c .h .cpp .hpp .cc .java .cs .php .rb .sh .bat .ps1 .sql .vue .svelte .md .toml .yml .yaml .xml .ini .cfg".split())


# ---------- one job from start to end ----------
def ponder(level, speed, code):
    """How many tokens one thought may have; -1: as many as it wants. "Low" means about a minute. The 1,024 tokens of before were a minute for a slow model; a quick one was cut off in the
    middle of the thought 20 times in one long job and then had to repair what it had half thought through (592 s instead of 218 s, 24 Dec 2026). A chat answers quickly, so it keeps the short limit."""
    n = {"off": 0, "low": 1024, "medium": 4096, "high": -1}[level]
    return max(n, min(4096, int(speed * 70))) if level == "low" and code and on("room") else n


WANTS = re.compile(r"\b(write|make|build|create|implement|fix|add|change|modify|update|remove|delete|rename|replace|refactor|rewrite|convert|port|extend|improve|finish|complete|split|merge|upgrade|solve|"
                   r"nap\u00ed\u0161|ud\u011blej|vytvo\u0159|oprav|p\u0159idej|zm\u011b\u0148|uprav|sma\u017e|odstra\u0148|p\u0159ejmenuj|nahra\u010f|p\u0159epi\u0161|p\u0159eve\u010f|dopl\u0148|roz\u0161i\u0159|vylep\u0161i|dokon\u010di)\w*", re.I)
CLAIMS = re.compile(r"\b(implemented|fixed|added|created|updated|changed|wrote|written|rewrote|refactored|replaced|removed|renamed|built|converted|extended|done|finished|completed?|all tests pass|"
                    r"hotovo|opravil|p\u0159idal|vytvo\u0159il|upravil|napsal|zm\u011bnil|implementoval|doplnil|p\u0159ejmenoval|odstranil|nahradil|p\u0159epsal|dokon\u010dil)\w*", re.I)
ASKS = re.compile(r"\?\s*$|^\W*(who|what|where|when|which|why|how|is|are|was|were|does|do|did|explain|tell|show|kdo|co|kde|kdy|kter\w*|pro\u010d|jak\w*|je|jsou|vysv\u011btli|\u0159ekni|uka\u017e)\b", re.I)


def plans(wish, blocks):
    """Plan mode: is this answer something to approve, or only an answer to a question?"""
    says = "\n".join(b.get("text", "") for b in blocks if b["type"] == "text")
    if not says.strip():
        return False
    if any(b["type"] == "plan" for b in blocks) or len(re.findall(r"(?m)^\W*\d+[.)]\s", says)) > 1 or re.search(r"\b(plan|pl\u00e1n)", says, re.I):
        return True
    return bool(WANTS.search(wish)) and not ASKS.search(wish.strip())


UNCLEAR = (" 'Probably fine' is not an answer: where a sentence can be read in two ways, take the reading that fits all the other sentences and examples, make sure the files do that, and name the point in the summary.")


DOCUMENT = re.compile(r"\b[\w-]+\.(md|txt|rst|pdf|docx)\b", re.I)


def detailed(wish):
    """Has the request so many points that one can be forgotten? A longer text, or one that names a document with the rules. Saved runs of 24 and 25 Dec 2026: the last look over the work put four of 138 jobs
    right, all of this kind, and cost almost half of all thinking, for short requests too."""
    said = wish.split("\n\n(Today: ")[0]
    return len(said) >= 400 or bool(DOCUMENT.search(said))


CHECK_THINKS = 2560  # tokens for the last look over the work; the looks that found something needed up to 2,300


def looks(budget, level, spent, found):
    """How many tokens the next thought of the last look may have. All its thoughts together share one amount: seen on 25 Dec 2026, the same comparison three times over, 38 seconds each, to say "OK" at the end.
    found: it has changed a file since, so it found something, and the repair may think as usual."""
    if budget <= 0 or not on("ponder"):
        return budget
    if level != "low" or not on("brief"):
        return max(budget, 4096)
    return budget if found else max(384, CHECK_THINKS - spent)


def all_right(text, changed):
    """Did the last look find nothing? Then the summary from before it stands. Some models explain first and put the OK at the end."""
    return bool(re.fullmatch(r"\W*(ok|okay)?\W*", text, re.I)) or (not changed and bool(re.search(r"(^|[\n.:!])\W*(ok|okay)\W*$", text, re.I)))


class Work:
    """What happened to the files in one answer: enough to know whether it was checked, and whether it goes in circles."""

    def __init__(self):
        self.edits, self.fails, self.fresh, self.changed, self.asked, self.changes, self.made, self.bad = {}, {}, False, False, False, 0, set(), 0

    def edit(self, path, kind="edit"):
        self.changes += 1
        if kind == "delete" and path in self.made:  # its own test script, tidied away: what was checked before is still checked
            self.made.discard(path)
            self.edits.pop(path, None)
            return ""
        if kind == "create":
            self.made.add(path)
        self.changed, self.fresh = True, False
        n = self.edits[path] = self.edits.get(path, 0) + 1
        if on("rethink") and self.bad > 1 and n >= 5 and n % 3 == 2:  # five small changes at once after one error are not a circle
            return f"\nThis was change {n} to this file without a passing run in between. If the same problem stays, stop changing details: read the whole file and the last error again, then try a different way."
        return ""

    def ran(self, cmd, code):
        """After a command. A passing one counts as a check of everything changed before it."""
        if code == 0:
            self.fresh = True
            self.edits.clear()
            self.bad = 0
            self.fails.pop(cmd, None)
            return ""
        self.bad += 1
        n = self.fails[cmd] = self.fails.get(cmd, 0) + 1
        return f"\nThis command has now failed {n} times. Say in one sentence what the error really means before the next change." if on("rethink") and n in (3, 6, 9) else ""

    def check(self, says="", wish=""):
        """The words that send the model over its work once more before it says that it is done. says: its last words, wish: the request."""
        if not on("verify") or self.asked:
            return None
        if not self.changed:  # seen on 24 Dec 2026: "I implemented the four rules", and no file had changed
            if not on("claims") or not WANTS.search(wish) or not (CLAIMS.search(says) or re.search(r"```.*\n(?:.*\n){3,}?```", says)):
                return None
            self.asked = True
            return ("(Check from VOSA) No file has been changed in this answer. If the request asks you to make or change something, do it now with the tools and check it, then give the final summary for the user, complete, without mentioning this check. "
                    "If it only asked a question, change nothing and answer only: OK")
        if on("brief") and self.fresh and not detailed(wish):  # a short request, and what was changed has run without an error
            return None
        self.asked = True
        run = "" if self.fresh else " Nothing has run without an error since your last change: run the tests, or try the new behaviour once with a short command, also with an unusual input."
        return ("(Check from VOSA, before you finish) Read the request at the start again and compare it point by point with what the files do now, not with what you meant to do." + run + (UNCLEAR if on("ponder") else "") +
                (" Fix what is missing or wrong, then give the final summary for the user, complete, without mentioning this check. If all of it is right already, change nothing and answer only: OK" if on("short") else
                 " Fix what is missing or wrong. If all of it is right, change nothing. Then give the final summary for the user, complete, without mentioning this check."))


def project(folder, skip):
    """A short map of the folder for the first message: what is there, how it is tested."""
    if not on("map") or not folder or not Path(folder).is_dir():
        return ""
    rows, n = [], 0
    for d, dirs, files in os.walk(folder):
        dirs[:] = sorted(x for x in dirs if x not in skip and not x.startswith("."))
        r = os.path.relpath(d, folder)
        depth = 0 if r == "." else r.count(os.sep) + 1
        n += len(files)
        if n > 5000:
            break
        if depth > 2 or len(rows) >= 40:
            continue
        some = sorted(files)
        rows.append(("" if r == "." else r.replace(os.sep, "/") + "/ ") + ", ".join(some[:14]) + (f" and {len(some) - 14} more" if len(some) > 14 else ""))
    if not n:
        return " The folder is empty."
    tests = []
    try:
        s = json.loads(Path(folder, "package.json").read_text("utf8")).get("scripts") or {}
        tests += [f"npm run {k}" if k not in ("test", "start") else f"npm {k}" for k in list(s)[:6]]
    except (OSError, ValueError, AttributeError):
        pass
    if any(Path(folder, x).exists() for x in ("pytest.ini", "conftest.py", "tests/conftest.py")):
        tests.append("python -m pytest")
    elif any(Path(folder).glob("test_*.py")) or any(Path(folder).glob("tests/test_*.py")):
        tests.append("python -m unittest")
    out = "\n".join(x for x in rows if x)
    return f"\nFiles there ({n}):\n{out[:2500]}" + (f"\nCommands it has: {', '.join(tests)}" if tests else "")
