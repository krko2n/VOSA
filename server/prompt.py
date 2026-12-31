"""The global prompt (global-prompt.md beside this file): rules every chat starts with, kept in one text file so that they can be looked over and renewed without touching the program.
Switched off with VOSA_CRAFT_OFF=global, to measure what it is worth (tools/bench-code.py). VOSA_PROMPT_TRY=sources,parallel sends ideas that still wait, to measure each one before it is accepted."""
import os
import re
from pathlib import Path

import craft

FILE = Path(__file__).with_name("global-prompt.md")
TRY = set(filter(None, os.environ.get("VOSA_PROMPT_TRY", "").split(",")))
IDEA = re.compile(r"\[([a-z0-9-]+)\]\s+")
_read = {}


def load(path=FILE):
    """(header, {section: [(idea or None, line)]}). Read once; a broken or missing file means no global prompt, never a chat that does not start."""
    if path not in _read:
        head, parts, now = {}, {}, None
        try:
            m = re.match(r"\s*---\s*\n(.*?)\n---\s*\n(.*)", path.read_text("utf8"), re.S)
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
        except (OSError, TypeError):
            head, parts = {}, {}
        head["pending"] = {x.strip() for x in head.get("pending", "").split(",") if x.strip()}
        _read[path] = head, parts
    return _read[path]


def part(section, everything=False, path=FILE):
    """The text of one section as the models get it, with a line break before it. everything: also the ideas that still wait for a yes."""
    if not craft.on("global"):
        return ""
    head, parts = load(path)
    lines = [text for idea, text in parts.get(section, []) if everything or idea in TRY or idea not in head["pending"]]
    return "\n" + "\n".join(lines) if lines else ""
