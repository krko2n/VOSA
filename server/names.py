"""Finds the control a model or a person means by its name. Small models say "3" for the button "Three" and "times" for "Multiply by"; here that is the same."""
import re
import unicodedata
from difflib import SequenceMatcher

WORDS = {"0": "zero nula", "1": "one jedna", "2": "two dva", "3": "three tri", "4": "four ctyri", "5": "five pet", "6": "six sest", "7": "seven sedm", "8": "eight osm", "9": "nine devet",
         "+": "plus add addition secist pricist", "-": "minus subtract subtraction odecist", "*": "x \u00d7 times multiply multiplyby multiplication nasobit krat", "/": "\u00f7 divide divideby division delit deleno",
         "=": "equals equal result rovnase rovna je", ".": ", decimalseparator decimalpoint point comma oddelovacdesetinnychmist carka"}
SAME = {w: k for k, ws in WORDS.items() for w in ws.split()}
KIND = re.compile(r"\b(button|field|box|checkbox|link|menu|tab|item|icon|tlacitko|pole)\b")


def flat(s):
    """Lower case, no accents, no quotes, no marks at the edges."""
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[\"'`\u201e\u201c\u201d:*_&\[\]()]+", " ", s) if len(s.strip()) > 1 else s).strip()


def core(s):
    k = flat(s)
    j = k.replace(" ", "")
    return SAME.get(j, j)


def unique(items):
    """Gives controls with the same name a number, so that each can be named."""
    n, seen = {}, {}
    for i in items:
        n[flat(i["name"])] = n.get(flat(i["name"]), 0) + 1
    for i in items:
        k = flat(i["name"])
        seen[k] = seen.get(k, 0) + 1
        i["name"] = (i["name"] or i["kind"]) + (f" ({seen[k]})" if n[k] > 1 else "")
    return items


def find(items, want, kinds=None):
    """(control, None) or (None, the names that come close). items: dicts with name and kind."""
    L = [i for i in items if not kinds or i["kind"] in kinds]
    w, c = flat(want), core(want)
    for same in (lambda i: str(i["name"]) == str(want), lambda i: flat(i["name"]) == w, lambda i: core(i["name"]) == c, lambda i: core(re.sub(r" \(\d+\)$", "", i["name"])) == c):
        hit = [i for i in L if same(i)]
        if hit:
            return hit[0], None
    bare = KIND.sub("", w).strip()
    if bare and bare != w:
        i, near = find(L, bare)
        if i:
            return i, None
    if len(w) >= 3:
        part = [i for i in L if re.search(r"(^|\W)" + re.escape(w) + r"(\W|$)", flat(i["name"])) or len(flat(i["name"])) >= 3 and re.search(r"(^|\W)" + re.escape(flat(i["name"])) + r"(\W|$)", w)]
        if len(part) == 1:
            return part[0], None
        if part:
            return None, [i["name"] for i in part[:8]]
        rate = sorted(((SequenceMatcher(None, w, flat(i["name"])).ratio(), n) for n, i in enumerate(L)), reverse=True)
        if rate and rate[0][0] >= 0.82 and (len(rate) == 1 or rate[0][0] - rate[1][0] > 0.05):
            return L[rate[0][1]], None
        return None, [L[n]["name"] for r, n in rate[:8] if r > 0.4]
    return None, []


def spell(items, want):
    """"125+48=" on a calculator: the buttons for its characters, or None when one of them has none."""
    t = re.sub(r"\s+", "", str(want))
    if not 2 <= len(t) <= 24 or not re.fullmatch(r"[\d+\-*/x\u00d7\u00f7=.,]+", t):
        return None
    by = {core(i["name"]): i for i in reversed(items) if i["kind"] == "button"}
    out = [by.get(SAME.get(c, c)) for c in t]
    return out if all(out) else None


CLEAR = re.compile(r"(clear|clear all|all clear|vymazat|c|ac)$")
GO = re.compile(r"address|search|adres|hledat|vyhled|url\b", re.I)


def goes(name):
    """A field where a text means nothing without Enter: address bars and search fields."""
    return bool(GO.search(name))
