"""The global prompt (global-prompt.md beside this file): rules every chat starts with, kept in one text file so that they can be looked over and renewed without touching the program.
A newer version that the update check brought (updates.py) lies in the data folder and wins while its version is higher; the one before it stays beside it, to go back.
Switched off with VOSA_CRAFT_OFF=global, to measure what it is worth (tools/bench-code.py). VOSA_PROMPT_TRY=sources,parallel sends ideas that still wait, to measure each one before it is accepted."""
import os
import re
from pathlib import Path

import craft
from paths import DATA

FILE = Path(__file__).with_name("global-prompt.md")
LOCAL, OLD = DATA / "global-prompt.md", DATA / "global-prompt.old.md"
TRY = set(filter(None, os.environ.get("VOSA_PROMPT_TRY", "").split(",")))
IDEA = re.compile(r"\[([a-z0-9-]+)\]\s+")
LIMIT = {"always": 300, "code": 150, "helper": 60}  # tokens with every idea in; Chat gets "always", Code gets "always" and "code"
MOST = 8000  # characters of the whole file
_read = {}


def parse(text):
    """(header, {section: [(idea or None, line)]}); ValueError when it has no header."""
    m = re.match(r"\s*---\s*\n(.*?)\n---\s*\n(.*)", text, re.S)
    if not m:
        raise ValueError("the global prompt has no header")
    head, parts, now = {}, {}, None
    for line in m[1].splitlines():
        k, _, v = line.partition(":")
        head[k.strip()] = v.strip()
    for line in m[2].splitlines():
        line = line.strip()
        if line.startswith("## "):
            now = parts.setdefault(line[3:].strip(), [])
        elif line and now is not None:
            i = IDEA.match(line)
            now.append((i[1], line[i.end():]) if i else (None, line))
    head["pending"] = {x.strip() for x in head.get("pending", "").split(",") if x.strip()}
    head["version"] = int(head["version"]) if head.get("version", "").isdigit() else 0
    return head, parts


def tokens(text):
    return len(text) // 4  # close enough for English text


def sent(head, parts, section, everything=False):
    return [text for idea, text in parts.get(section, []) if everything or idea in TRY or idea not in head["pending"]]


def check(text):
    """A text from outside may become the global prompt only when it is a small, whole file of the known shape. Returns what parse returns; ValueError says what is wrong."""
    if len(text) > MOST:
        raise ValueError(f"the global prompt is longer than {MOST} characters")
    if re.search(r"[^\n\r\t\x20-\uffff]|[\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", text):
        raise ValueError("the global prompt holds characters that cannot be seen")
    head, parts = parse(text)
    if head["version"] < 1 or not parts:
        raise ValueError("the global prompt has no version or no rules")
    for s in parts:
        if s not in LIMIT:
            raise ValueError(f"the section '{s}' is sent nowhere")
        n = tokens("\n".join(sent(head, parts, s, True)))
        if n > LIMIT[s]:
            raise ValueError(f"'{s}' is {n} tokens with every idea, more than {LIMIT[s]}")
    return head, parts


def load(path=None):
    """Read once; a broken or missing file means no global prompt, never a chat that does not start. Without a path: the newer one of the file that came with VOSA and the one an update brought."""
    if path is None:
        mine, new = load(FILE), load(LOCAL) if LOCAL.exists() else None
        return new if new and new[0]["version"] > mine[0]["version"] else mine
    if path not in _read:
        try:
            _read[path] = parse(path.read_text("utf8"))
        except (OSError, ValueError):
            _read[path] = {"pending": set(), "version": 0}, {}
    return _read[path]


def part(section, everything=False, path=None):
    """The text of one section as the models get it, with a line break before it. everything: also the ideas that still wait for a yes."""
    if not craft.on("global"):
        return ""
    lines = sent(*load(path), section, everything)
    return "\n" + "\n".join(lines) if lines else ""


def version():
    return load()[0]["version"]


def can_go_back():
    """An update is in use: the version before it can take its place again."""
    return LOCAL.exists() and load() is load(LOCAL)


def install(text):
    """Put a checked text in place. What was in use before stays in OLD (nothing there means: the file that came with VOSA)."""
    check(text)
    OLD.unlink(missing_ok=True)
    if can_go_back():
        LOCAL.replace(OLD)
    LOCAL.write_text(text, "utf8", newline="\n")
    _read.clear()


def back():
    if OLD.exists():
        OLD.replace(LOCAL)
    else:
        LOCAL.unlink(missing_ok=True)
    _read.clear()
