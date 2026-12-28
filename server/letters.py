"""Models with a big Chinese part put single Chinese or Russian words into Czech answers (measured on 26 Dec 2026: 31 in 40 texts). In a chat where nobody uses such letters, the pieces of words that contain them are switched off."""
import json
import re

from gguf_meta import pieces
from paths import CACHE

# first bytes of a letter in UTF-8: Cyrillic, Hebrew, Arabic and other scripts, India and Thailand, Japanese, Chinese, Korean; F0 = pictures. Czech uses C3 to C5, Greek (formulas) CE and CF, signs and arrows E2
FOREIGN = frozenset([*range(0xD0, 0xE1), *range(0xE3, 0xEE), 0xF0])
SEEN = re.compile("[\u0400-\u1cff\u3040-\ud7ff\uff00-\uffef\U0001f000-\U0003ffff]")
# whoever talks about languages or signs may need them
TOPIC = re.compile(r"čín|japon|korej|rusk|rušt|ukraj|bulhar|srbsk|cyril|azbuk|arab|hebrej|hind|thaj|gruz|armén|persk|jazyk|abeced|přel[oož]|překl|smajl|chinese|japanese|korean|russian|ukrain|bulgar|serbian|cyrillic|"
                   r"hebrew|georgian|armenian|persian|farsi|urdu|kanji|hiragana|katakana|mandarin|languages?\b|alphabet|translat|unicode|emoji", re.I)
_known = {}


def off(model):
    """The numbers of the pieces to switch off for this model; read once from its file, then kept."""
    if model["id"] not in _known:
        f = CACHE / "letters" / f"{re.sub(r'[^a-z0-9-]', '-', model['id'])}.json"
        name = str(model["path"])
        old = json.loads(f.read_text("utf8")) if f.exists() else {}
        if old.get("file") != name:
            old = {"file": name, "off": [i for i, b in enumerate(pieces(name)) if b and not FOREIGN.isdisjoint(b)]}
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(old), "utf8")
        _known[model["id"]] = old["off"]
    return _known[model["id"]]


def words(m):
    c = m.get("content")
    return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


def plain(messages):
    """True when nothing in this chat needs other letters: not in what was written, read or looked up, and no talk about languages."""
    return not any(SEEN.search(words(m)) or m.get("role") == "user" and TOPIC.search(words(m)) for m in messages if m.get("role") not in ("assistant", "system"))
