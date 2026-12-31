"""The global prompt (global-prompt.md beside this file): rules every chat starts with, kept in one text file so that they can be looked over and renewed without touching the program.
A newer version that the update check brought (updates.py) lies in the data folder and wins while its version is higher; the one before it stays beside it, to go back.
Switched off with VOSA_CRAFT_OFF=global, to measure what it is worth (tools/bench-code.py). VOSA_PROMPT_TRY=sources,parallel sends ideas that still wait, to measure each one before it is accepted."""
import os
import re
import shutil
import threading
from pathlib import Path

import craft
import me
from paths import DATA

FILE = Path(__file__).with_name("global-prompt.md")
LOCAL, OLD = DATA / "global-prompt.md", DATA / "global-prompt.old.md"
TRY = {x.strip() for x in os.environ.get("VOSA_PROMPT_TRY", "").split(",") if x.strip()}
IDEA = re.compile(r"\[([a-z0-9-]+)\] +(?=\S)")
# What a text from outside may be made of: English and Czech letters, digits, the usual signs. Everything else is refused, so that nothing unseen and no look-alike letter can change what a line means.
PLAIN = re.compile(r"[\n\x20-\x7e\xa1-\xac\xae-\u017f\u2010-\u2014\u2018-\u201e\u2026]*")
HEAD = {"version": r"[1-9]\d{0,5}", "date": r"\d{4}-\d\d-\d\d", "pending": r"(?:[a-z0-9-]+(?:, ?[a-z0-9-]+)*)?"}
_lock = threading.Lock()
LIMIT = {"always": 300, "code": 150, "helper": 60}  # tokens with every idea in; Chat gets "always", Code gets "always" and "code"
MOST = 8000  # characters of the whole file
_read = {}


def parse(text):
    """(header, {section: [(idea or None, line)]}); ValueError when it has no header. Lines end with a line feed only, here and in check, so that both read a text the same way."""
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        raise ValueError("the global prompt has no header")
    head, parts, now = {}, {}, None
    for line in m[1].split("\n"):
        k, _, v = line.partition(":")
        head[k.strip()] = v.strip()
    for line in m[2].split("\n"):
        line = line.strip()
        if line.startswith("## "):
            now = parts.setdefault(line[3:].strip(), [])
        elif line and now is not None:
            i = IDEA.match(line)
            now.append((i[1], line[i.end():]) if i else (None, line))
    head["pending"] = {x.strip() for x in head.get("pending", "").split(",") if x.strip()}
    head["version"] = int(head["version"]) if re.fullmatch(HEAD["version"], head.get("version", "")) else 0
    return head, parts


def tokens(text):
    return len(text) // 4  # close enough for English text


def sent(head, parts, section, everything=False):
    return [text for idea, text in parts.get(section, []) if everything or idea in TRY or idea not in head["pending"]]


def check(text):
    """A text from outside may become the global prompt only when it is a small, whole file of exactly the known shape: then what is checked here is what the models get later.
    Returns what parse returns; ValueError says what is wrong."""
    if len(text) > MOST:
        raise ValueError(f"the global prompt is longer than {MOST} characters")
    if not PLAIN.fullmatch(text):
        bad = text[PLAIN.match(text).end()]
        raise ValueError(f"the global prompt holds a character that is not allowed (U+{ord(bad):04X})")
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        raise ValueError("the global prompt has no header")
    keys = [line.partition(":")[0] for line in m[1].split("\n")]
    if sorted(keys) != sorted(set(keys)) or not {"version"} <= set(keys) <= set(HEAD):
        raise ValueError("the header of the global prompt needs version, and may have date and pending, each once")
    for line in m[1].split("\n"):
        k, _, v = line.partition(":")
        if not re.fullmatch(HEAD[k], v.strip()):
            raise ValueError(f"the header line '{k}' of the global prompt is not as it should be")
    names = []
    for line in m[2].split("\n"):
        line = line.strip()
        if line.startswith("#"):
            name = line[3:]
            if not line.startswith("## ") or name not in LIMIT:
                raise ValueError(f"the heading '{line[:40]}' is not one of the known sections")
            if name in names:
                raise ValueError(f"the section '{name}' is there twice")
            names.append(name)
        elif names and "[" in line.replace("[NAME]", ""):
            if not IDEA.match(line) or "[" in line[1:].replace("[NAME]", ""):  # a name in brackets only at the start of a line, in small letters: every other form would be sent as a rule
                raise ValueError(f"brackets are only for the name of an idea at the start of a line: '{line[:40]}'")
    head, parts = parse(text)
    ideas = {i for lines in parts.values() for i, _ in lines if i}
    if head["pending"] - ideas:
        raise ValueError(f"'{sorted(head['pending'] - ideas)[0]}' waits for a yes, but no line carries that name")
    for s in names:
        if not parts.get(s):
            raise ValueError(f"the section '{s}' is empty")
        n = tokens("\n".join(sent(head, parts, s, True)))
        if n > LIMIT[s]:
            raise ValueError(f"'{s}' is {n} tokens with every idea, more than {LIMIT[s]}")
    if "always" not in names:
        raise ValueError("the global prompt has no rules for every chat")
    return head, parts


def load(path=None):
    """Read once; a broken or missing file means no global prompt, never a chat that does not start. Without a path: the newer one of the file that came with VOSA and the one an update brought."""
    if path is None:
        mine, new = load(FILE), load(LOCAL)
        return new if new[0]["version"] > mine[0]["version"] else mine
    got = _read.get(path)
    if got is None:
        try:
            text = path.read_text("utf-8-sig").replace("\r\n", "\n")
            got = check(text) if path == LOCAL else parse(text)  # what an update brought is checked each time it is read; the file in the program folder is trusted
        except (OSError, ValueError):
            got = {"pending": set(), "version": 0}, {}
        _read[path] = got
    return got


def part(section, everything=False, path=None):
    """The text of one section as the models get it, with a line break before it and the user's name filled in. everything: also the ideas that still wait for a yes."""
    if not craft.on("global"):
        return ""
    lines = sent(*load(path), section, everything)
    return me.fill("\n" + "\n".join(lines)) if lines else ""


def version():
    return load()[0]["version"]


def can_go_back():
    """An update is in use: the version before it can take its place again."""
    return LOCAL.exists() and load() is load(LOCAL)


def install(text):
    """Put a checked text in place. What was in use before stays in OLD (nothing there means: the file that came with VOSA).
    The new file is whole before anything is moved, so a full disk or a locked file leaves everything as it was."""
    head, _ = check(text)
    with _lock:
        if head["version"] <= version():
            raise ValueError(f"version {head['version']} of the global prompt is not newer than version {version()}")
        new, keep, was = LOCAL.with_name(LOCAL.name + ".new"), OLD.with_name(OLD.name + ".new"), can_go_back()
        try:
            new.write_text(text, "utf8", newline="\n")
            if was:  # a copy, not a move: when the last step fails, the version in use is still in its place
                shutil.copyfile(LOCAL, keep)
                keep.replace(OLD)
            new.replace(LOCAL)
            if not was:
                OLD.unlink(missing_ok=True)
        finally:
            new.unlink(missing_ok=True)
            keep.unlink(missing_ok=True)
            _read.clear()


def back():
    with _lock:
        try:
            if OLD.exists():
                OLD.replace(LOCAL)
            else:
                LOCAL.unlink(missing_ok=True)
        finally:
            _read.clear()
