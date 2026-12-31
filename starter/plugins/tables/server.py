"""Tool server: questions in SQL to CSV, Excel and SQLite files. Speaks MCP as JSON lines on stdin and stdout. It only reads: files are opened read-only,
and SQLite itself refuses everything but SELECT. What it had to guess, or left out, it says in a note: a wrong sum that looks exact is worse than none."""
import csv
import datetime as dt
import functools
import json
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
import zipfile
from collections import Counter
from pathlib import Path

ROWS, CELL, TEXT, SECONDS, WIDE = 100, 200, 8000, 20, 1900
MOST = 600_000_000  # bytes of one file
_open, _left = {}, Counter()
READ = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}

# ---------- numbers ----------
SPACES = {ord(c): " " for c in "\u00a0\u202f\u2009\u2007"} | {0x2212: "-", 0x2013: "-"}
UNIT = r"Kč|CZK|€|EUR|\$|USD|£|GBP|CHF|PLN|zł|HUF|Ft|SEK|NOK|DKK|RON|CAD|AUD|JPY|%"
MONEY = re.compile(rf"([-+]?)\s*({UNIT})?\s*([-+]?)\s*([\d][\d .,]*?)\s*({UNIT})?\s*(-?)", re.I)
CODE = {"kč": "czk", "€": "eur", "$": "usd", "£": "gbp", "zł": "pln", "ft": "huf"}
NONE = {"", "-", "--", "n/a", "na", "null", "none", "nan", "?"}
DAY = re.compile(r"(\d{1,2})([./-])\s?(\d{1,2})\2\s?(\d{4}|(?<!-)\d\d)(?:,?\s+(\d{1,2}):(\d\d)(?::(\d\d))?(?:\s?([AP])M)?)?", re.I)
ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)(?:[ T]\d\d:\d\d.*)?")
BIG_FIRST = re.compile(r"((?:19|20)\d\d)([/.])(\d\d?)\2(\d\d?)(?:[ T](\d\d:\d\d(?::\d\d)?))?")  # 2025/01/31
AS_TEXT = re.compile(r"\b(verze|version|release|section|chapter|kapitola|tel|telefon|phone|mobil|psč|psc|zip|iban|isbn|ean|ič|ičo|dič|účet|account)\b", re.I)  # digits, but nothing to add up
COUNTS = re.compile(r"tel|phone|mobil", re.I)  # 5, 12 and 100 are sold phones, not their numbers
AMOUNT = re.compile(r"balance|amount|revenue|sales|obrat|tržb|umsatz|sum|total|price|cost|cena|částk|zůstat|hodnot|celkem|betrag|saldo|preis", re.I)  # "Account balance" is money
TOTAL = re.compile(r"((?:grand[ -]?|sub[ -]?)?totals?|celkem|celkov[áéý]|mezisoučet|součet|suma|sum|(?:gesamt|end|zwischen)?(?:summe|ergebnis|betrag)|(?:ins)?gesamt|spolu|razem)\b(.{0,30})", re.I)
FOLLOWS = re.compile(r"[\s:]*(?:\d.*|(?:za|by|for|of|per|pro|amount|sum|price|cost|balance|částka|kč|czk|eur|usd|úč|řád|pol|led|úno|bře|dub|kvě|čer|srp|zář|říj|lis|pro|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|q[1-4])\b.*|(?:led|úno|bře|dub|kvě|čer|srp|zář|říj|lis|pro)\w+)", re.I)
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
NAMED_DAY = re.compile(r"(?:([a-z]{3,9})\.? (\d{1,2})|(\d{1,2})\.?[ -]([a-z]{3,9})\.?),?[ -](\d{4}|\d\d)(?:,?\s+(\d{1,2}):(\d\d)(?::(\d\d))?(?:\s?([AP])M)?(?:\s+[A-Z]{2,4})?)?", re.I)  # Dec 31, 2025 or 31 Dec 2025
KINDS = [(k, re.compile(p)) for k, p in (
    ("text", r"0\d+|\d{16,}|(\d{1,3}\.){3}\d{1,3}"),  # 007, a card number, an address in a network
    ("phone", r"[1-9]\d\d \d{3} \d{3}"),  # or a big number: the other cells tell
    ("int", r"\d+|\d{1,3}( \d{3})+"),
    ("comma?", r"[1-9]\d{0,2},\d{3}"), ("dot?", r"[1-9]\d{0,2}\.\d{3}"),  # 1,234 is a thousand in one country and a bit more than one in another
    ("comma", r"(\d+|\d{1,3}( \d{3})+|\d{1,3}(\.\d{3})+),\d+|\d{1,3}(\.\d{3}){2,}"),
    ("dot", r"(\d+|\d{1,3}( \d{3})+|\d{1,3}(,\d{3})+)\.\d+|\d{1,3}(,\d{3}){2,}"))]


PLAIN = re.compile(r"-?(0|[1-9]\d{0,14})(?:([.,])(\d+))?")


def kind(v):
    """(kind, unit, the digits) of one text."""
    if m := PLAIN.fullmatch(v):  # most cells; the rest is slower
        return "int" if not m[2] else ("comma" if m[2] == "," else "dot") + ("?" if len(m[3]) == 3 and len(m[1]) < 4 and m[1] != "0" else ""), "", v
    return rare(v)


@functools.lru_cache(100_000)
def rare(v):
    t = re.sub(r"(?<=\d)['\u2019](?=\d{3})", " ", v.translate(SPACES).strip())  # 1'234.50 of Switzerland
    if t.lower() in NONE:
        return "none", "", ""
    if re.fullmatch(r"-?\d+(\.\d+)?e[+-]\d{1,3}", t, re.I):
        return "dot", "", t
    t = re.sub(r"(?<=\d)[,.]\s?-{1,2}(?=\D*$)", "", t)  # 990,- Kč
    less = t[:1] == "(" and t[-1:] == ")"  # (100.00) of a bookkeeper
    if m := MONEY.fullmatch(t[1:-1].strip() if less else t):
        unit, digits = (m[2] or m[5] or "").lower(), m[4].strip()
        unit, less = CODE.get(unit, unit), less or "-" in (m[1], m[3], m[6])
        if "+" in (m[1], m[3]) and re.fullmatch(r"\d{1,3} ?\d{3} \d{3} \d{3}|\d{11,}", digits):  # +420 602 123 456
            return "text", "", ""
        for k, p in KINDS if not (m[6] and digits.isdigit() and not unit) else ():  # "12-" is a code, "100,00-" an amount
            if p.fullmatch(digits):
                return k, unit, ("-" if less else "") + digits
    if ISO.fullmatch(t) or (m := BIG_FIRST.fullmatch(t)) and 1 <= int(m[3]) <= 12 and 1 <= int(m[4]) <= 31:
        return "iso", "", ""
    if (m := NAMED_DAY.fullmatch(t)) and (m[1] or m[4]).lower()[:3] in MONTHS and 1 <= int(m[2] or m[3]) <= 31:
        return "date", "", ""
    if m := DAY.fullmatch(t):
        a, b = int(m[1]), int(m[3])
        if m[2] == "." and 1 <= a <= 31 and 1 <= b <= 12:
            return "date", "", ""
        if m[2] != "." and 1 <= min(a, b) <= 12 and max(a, b) <= 31:
            return "d/m" if a > 12 else "m/d" if b > 12 else "d/d", "", ""
    return "word", "", ""


def full_year(y):
    return y if len(y) == 4 else ("20" if int(y) < 41 else "19") + y


def clock(h, m, s, half):
    return f" {int(h) % (12 if half else 24) + 12 * ((half or '').lower() == 'p'):02}:{m}:{s or '00'}" if h else ""


@functools.lru_cache(100_000)
def as_day(v, us=False):
    if (m := NAMED_DAY.fullmatch(v.strip())) and kind(v)[0] == "date":
        return f"{full_year(m[5])}-{MONTHS[(m[1] or m[4]).lower()[:3]]:02}-{int(m[2] or m[3]):02}{clock(*m.groups()[5:9])}"
    if kind(v)[0] == "iso" and (m := BIG_FIRST.fullmatch(v.strip())):
        return f"{m[1]}-{int(m[3]):02}-{int(m[4]):02}" + (f" {m[5]}" if m[5] else "")
    m = DAY.fullmatch(v.translate(SPACES).strip())
    if not m or kind(v)[0] not in DATES:
        return None if v.strip().lower() in NONE else v
    d, mo = (m[3], m[1]) if us and m[2] != "." else (m[1], m[3])
    y = m[4] if len(m[4]) == 4 else ("20" if int(m[4]) < 41 else "19") + m[4]
    return f"{y}-{int(mo):02}-{int(d):02}" + (f" {int(m[5]) % (12 if m[8] else 24) + 12 * ((m[8] or '').lower() == 'p'):02}:{m[6]}:{m[7] or '00'}" if m[5] else "")


DATES = ("date", "iso", "d/m", "m/d", "d/d")
as_us_day = functools.partial(as_day, us=True)


NEAR = re.compile(r"[\d(+-][\d .,:/'-]*\W*[^\W\d]{0,4}\.?")
NUMBERS = ("int", "comma", "dot", "comma?", "dot?", "phone")


class Column:
    """Looks at every value of a column first, and only then decides what it is."""

    def __init__(self, name):
        self.name, self.kinds, self.units, self.odd, self.notes, self.gave_up, self.parts, self.long, self.near = name, Counter(), Counter(), [], [], False, False, 0, 0

    def see(self, v):
        if self.gave_up:
            return
        if not isinstance(v, str):
            self.parts |= isinstance(v, float) and not v.is_integer()
            self.kinds["none" if v is None else "number" if isinstance(v, (int, float)) else "word"] += 1
            return
        k, unit, _ = kind(v)
        self.kinds[k] += 1
        if k in NUMBERS:
            self.units[unit] += 1
            self.long = max(self.long, len(v))
        elif k in ("word", "text"):
            self.near += k == "word" and NEAR.fullmatch(v.strip()) is not None and not re.fullmatch(r"\d\d?:\d\d(:\d\d)?", v.strip())
            if len(self.odd) < 3:
                self.odd.append(v.strip()[:30])
            self.gave_up = self.kinds["word"] > 200 and self.kinds["word"] > self.kinds.total() / 2

    def decide(self, sep, usual=""):
        """(type for SQLite, function that converts a text)"""
        k = self.kinds
        numbers = sum(k[x] for x in (*NUMBERS, "number"))
        full = k.total() - k["none"]
        said = f'Column "{self.name}": '
        label = AS_TEXT.search(self.name)
        named = label and any(k[x] for x in k if x not in ("int", "none")) and not AMOUNT.search(self.name) and not k["number"] and not (COUNTS.search(self.name) and (self.long < 6 or k["comma"] + k["dot"]))
        days = sum(k[x] for x in DATES)
        if days and days >= .8 * full and not (named and not k["iso"]):  # version 3.10.11 is no day
            if k["d/m"] and k["m/d"] or k["d/d"] and not k["d/m"] and not k["m/d"]:
                self.notes.append(said + "it does not say whether 1/2/2026 is in January or in February, so these dates stay as they are and cannot be compared or sorted.")
                return "TEXT", None
            if full > days:
                self.notes.append(said + f"{full - days} of {full} cells are no dates{' (like ' + ', '.join(map(repr, self.odd)) + ')' if self.odd else ''}.")
            return "TEXT", as_us_day if k["m/d"] else as_day
        phones = k["phone"] and k["phone"] == full and not AMOUNT.search(self.name)
        if not numbers or self.gave_up or k["text"] or named or phones or numbers < .8 * full:
            if numbers and numbers + k["text"] >= .8 * full and not label:
                self.notes.append(said + ("these look like phone numbers" if phones else f"some are no ordinary numbers, like {', '.join(map(repr, self.odd))}") + ', so it is text, and > or max compare it letter by letter. Write number("...") if they are numbers.')
            elif numbers and k["word"] and not self.gave_up and numbers > .3 * full:
                self.notes.append(said + f"numbers and texts mixed (like {', '.join(map(repr, self.odd))}), so it is text. number('...') reads what is a number.")
            elif self.near > .5 * full:
                self.notes.append(said + f"it is text, although many cells begin with digits (like {', '.join(map(repr, self.odd))}), so max and order by go letter by letter.")
            return "TEXT" if not k["number"] else "", None
        comma, dot = k["comma"], k["dot"]
        if comma and dot or not comma and not dot and k["comma?"] and k["dot?"]:
            self.notes.append(said + "decimal commas and decimal points mixed, so it is text and cannot be summed.")
            return "TEXT", None
        units = [u for u in self.units if u]
        if len(units) > 1:
            self.notes.append(said + f"different units ({', '.join(units)}), so it is text and cannot be summed.")
            return "TEXT", None
        point = "," if comma else "." if dot else usual or "." if k["dot?"] or sep != ";" else ","
        if not comma and not dot and (k["comma?"] or k["dot?"]):
            self.notes.append(said + (f"1{point}234 was read as a little more than 1, not as a thousand." if k["comma?" if point == "," else "dot?"] else "1,234 was read as one thousand, not as 1.234."))
        if units:
            self.notes.append(said + f"the numbers are in {units[0].upper()}.")
        if full > numbers:
            self.notes.append(said + f"{full - numbers} of {full} cells are no numbers{' (like ' + ', '.join(map(repr, self.odd)) + ')' if self.odd else ''}.")

        def number(v):
            if (m := PLAIN.fullmatch(v)) and (not m[2] or m[2] == point):
                return int(v) if not m[2] else float(v.replace(",", "."))
            what, _, t = kind(v)
            if what == "none":
                return None
            if not t:
                return v
            t = t.replace(" ", "").replace("." if point == "," else ",", "").replace(",", ".")
            return float(t) if "." in t or "e" in t.lower() else int(t)
        return "REAL" if comma or dot or self.parts or k["comma?" if point == "," else "dot?"] else "NUMERIC", number  # 100,00/3 is 33.33 and not 33


# ---------- files ----------
def names(head):
    out, have = [], set()
    for i, h in enumerate(map(plain, head)):
        n = base = re.sub(r"\s+", " ", str(h if h not in (None, "") else f"column {i + 1}")).strip().replace('"', "'") or f"column {i + 1}"
        k = 2
        while n.lower() in have:
            n, k = f"{base} {k}", k + 1
        have.add(n.lower())
        out.append(n)
    return out


def q(s):
    return '"' + s.replace('"', '""') + '"'


def filled(r):
    return sum(x not in (None, "") for x in r)


def width(r):
    return next((n + 1 for n in range(len(r) - 1, -1, -1) if r[n] not in (None, "")), 0)


def what(x):
    x = plain(x)
    return "none" if x in (None, "") else kind(x)[0] if isinstance(x, str) else "dot" if isinstance(x, float) and not x.is_integer() else "int"


def plain(v):
    if isinstance(v, dt.datetime) and not (v.hour or v.minute or v.second):
        v = v.date()
    return v if v is None or isinstance(v, (str, int, float)) else str(v)


def fill(db, table, again, sep, notes):
    """again() gives the rows from the beginning: they are read twice, first to find the head and what each column holds."""
    first = []
    for r in again():
        first.append((width(r), r))
        if len(first) >= 200:
            break
    usual = Counter(n for n, _ in first if n)
    if not usual:
        return
    near = lambda w: {n: c for n, c in usual.items() if w >= n >= max(min(w, 3), .6 * w)}  # the lines of one table: the last cells can be empty
    wide = max(usual, key=lambda w: (sum(near(w).values()) * (w - 1), usual[w]))  # wide lines count for more: what stands above a table is narrow
    usual = max(near(wide), key=lambda n: (usual[n], n))
    at = next(i for i, (n, _) in enumerate(first) if n >= usual)  # above the head: a title, empty lines, "Account;123"
    if at and usual > 2 and first[at - 1][0] == usual - 1 and {what(x) for x in first[at - 1][1]} <= {"word", "none"} and {what(x) for x in first[at][1]} - {"word", "none"}:
        at -= 1  # its last column has no name
    if skipped := sum(n > 0 for n, _ in first[:at]):
        notes.append(f"{skipped} line{'s' if skipped > 1 else ''} above the head of the table left out.")
    wide = 0
    for i, r in enumerate(again()):
        if i >= at and len(r) > wide:
            wide = max(wide, width(r))
    if wide > WIDE:
        notes.append(f"Only the first {WIDE} of {wide} columns are here.")
        wide = WIDE
    rows = again()
    for _ in range(at):
        next(rows)
    head = list(next(rows))
    cols = [Column(n) for n in names((head + [None] * wide)[:wide])]
    body = [r for r in rows if filled(r)] if sep is None else None
    more, second, torn, count = 0, None, 0, 0
    top = width(head)
    for r in body if body is not None else rows:
        for c, x in zip(cols, r):
            c.see(x if sep else plain(x))
        if n := width(r):
            more, count, second = more + (n > top), count + 1, second or r
            torn += sep is not None and any("\n" in x and x.split("\n", 1)[1].count(sep) >= usual - 1 > 0 for x in r)
    if 0 < more < count:
        notes.append(f"{more} of {count} rows have more cells than the head, perhaps a \"{sep or ''}\" inside a number or a text. What stands in them is moved to the right.")
    if torn:
        notes.append('A quotation mark (") in this file is never closed, so some rows swallowed the lines below them. Correct the file first.')
    mostly = lambda c, ks, but=0: sum(c.kinds[x] for x in ks) > .8 * (c.kinds.total() - c.kinds["none"] - but) > 0
    told, digits = [(c, what(x), str(x).strip()) for c, x in zip(cols, head)], (*NUMBERS, "number")
    named = any(k in ("word", "text") and (mostly(c, digits) or mostly(c, DATES)) for c, k, _ in told)  # "Price" above numbers
    if not named and any(k in DATES and mostly(c, DATES) or k in ("comma", "dot") and mostly(c, digits) and (c.parts or c.kinds["comma"] + c.kinds["dot"]) and not re.fullmatch(r"(0?[1-9]|1[0-2])[.,](19|20)\d\d", x) for c, k, x in told):
        notes.append("The file has no head: the first line is a row like the others, so the columns are called column 1, column 2 and so on.")
        for i, (c, x) in enumerate(zip(cols, head)):
            c.name = f"column {i + 1}"
            c.see(x if sep else plain(x))
        at -= 1
        if body is not None:
            body.insert(0, head)
    elif not named and (ints := [int(x) for c, k, x in told if k == "int" and x.isdigit() and mostly(c, digits)]) and not all(1900 <= n <= 2100 for n in ints) and ints != list(range(ints[0], ints[0] + len(ints))) + [0] * (len(ints) == 1):
        notes.append(f"The first line ({', '.join(x for _, _, x in told)[:80]}) was taken for the names of the columns. If it is a row like the others, count it too.")
    if second and sum(what(x) == "word" and (mostly(c, digits, 1) or mostly(c, DATES, 1)) for c, x in zip(cols, second)) > 1:
        notes.append(f"The first row under the head ({', '.join(str(x).strip() for x in second)[:80]}) is no data. Perhaps it holds the real names of the columns.")
    commas, dots = (sum(c.kinds[x] > 0 for c in cols) for x in ("comma", "dot"))
    made = [c.decide(sep, "," if commas > dots else "." if dots > commas else "") for c in cols]
    for c in cols:
        notes += c.notes
    db.execute(f"create table {q(table)} ({', '.join(f'{q(c.name)} {t}' + (' collate words' if t == 'TEXT' else '') for c, (t, _) in zip(cols, made))})")

    def values():
        rows = iter(body) if body is not None else again()
        if body is None:
            for _ in range(at + 1):
                next(rows)
        for r in rows:
            if filled(r):
                r = ([plain(x) for x in r[:wide]] if sep is None else r[:wide]) + [None] * (wide - len(r))
                yield [(f(x) if f and isinstance(x, str) else None if x == "" else x) for x, (_, f) in zip(r, made)]
    db.executemany(f"insert into {q(table)} values ({','.join('?' * wide)})", values())
    totals(db, table, [c.name for c, (t, _) in zip(cols, made) if t == "TEXT"], [c.name for c, (t, _) in zip(cols, made) if t != "TEXT"], notes)


def totals(db, table, texts, numbers, notes):
    """Rows that hold sums of the others: by their name, or the last one by what it says."""
    found, n = set(), db.execute(f"select max(rowid) from {q(table)}").fetchone()[0] or 0
    for c in texts:
        found |= {(i, x) for i, x in db.execute(f"select rowid, {q(c)} from {q(table)} where lower(substr({q(c)}, 1, 3)) in ('tot','cel','mez','sou','sum','ges','ins','end','zwi','spo','raz','gra','sub','erg') limit 2000") if isinstance(x, str) and (m := TOTAL.fullmatch(x.strip().rstrip(":"))) and (not m[2] or i == n or FOLLOWS.fullmatch(m[2]))}
    rows = {i: x for i, x in found}
    if len(rows) > max(5, .3 * n):  # so many: it is the name of something
        return
    if rows:
        name = rows[max(rows)].strip()[:40]
        notes.append(f'{len(rows)} row{"s look like totals" if len(rows) > 1 else " looks like a total"}, "{name}"' + (f" and {len(rows) - 1} more" if len(rows) > 1 else "") + f". Leave {'them' if len(rows) > 1 else 'it'} out with where, else sums count everything twice.")
        return
    if n < 3 or texts and any(x not in (None, "") for x in db.execute(f"select {', '.join(map(q, texts))} from {q(table)} where rowid = {n}").fetchone()):
        return
    if all(x not in (None, "") for x in db.execute(f"select * from {q(table)} where rowid = {n}").fetchone()):
        return  # a whole row like the others: that it is their sum is chance
    for c in numbers:
        whole, end = db.execute(f"select sum({q(c)}), (select {q(c)} from {q(table)} where rowid = {n}) from {q(table)} where rowid < {n}").fetchone()
        if end and isinstance(end, (int, float)) and whole and abs(whole - end) < 1e-6 * abs(end):
            notes.append(f'The last row is the sum of the others ("{c}": {end}). Leave it out with where, else sums count everything twice.')
            return


def letters(p):
    """How the letters of a text file are written: UTF-8, UTF-16 (the "Unicode text" of Excel), else a code page of Windows: the one of Prague, or the one of Paris and London when the letters speak for it."""
    with open(p, "rb") as f:
        if f.read(2) in (b"\xff\xfe", b"\xfe\xff"):
            return "utf-16"
    try:
        with open(p, encoding="utf-8-sig") as f:
            for _ in iter(lambda: f.read(1 << 20), ""):
                pass
        return "utf-8-sig"
    except UnicodeDecodeError:
        pass
    with open(p, "rb") as f:
        b = f.read(4_000_000)
    count = lambda *ps: sum(len(re.findall(x, b)) for x in ps)
    cons, vow = rb"[b-df-hj-np-tv-zB-DF-HJ-NP-TV-Z]", rb"[aeiouyAEIOUY\xe1\xe9\xed\xf3]"
    east = count(rb"[\x9a\x9d\x9e\x8a\x8d\x8e\xec\xcc]", rb"[a-z][\xb3\xb9\xbf]", rb"\xe8" + vow, vow + rb"\xe8", rb"\xf8" + vow, rb"\xf9" + cons)
    west = count(rb"\xa3\s?\d", rb"[\xe0\xe5\xc5\xf1\x9c]", cons + rb"\xe8" + cons, cons + rb"[\xea\xf8]" + cons, rb"\xf1" + vow, rb"\xe3o|\xe7\xe3|\xe7\xf5", rb"\xe6[a-z]")
    return "cp1252" if west > east else "cp1250"


def separator(p, enc):
    """(separator, whether the first line only names it). The right one cuts the most lines into the same number of cells."""
    with open(p, encoding=enc, errors="replace", newline="") as f:
        lines = f.read(60_000)
    if m := re.match(r'"?sep=(.)"?\r?\n', lines, re.I):
        return m[1], True
    best = (0, 0, ",")
    for sep in ";\t,|":
        try:
            got = Counter(len(r) for r in list(csv.reader(lines.splitlines(True), delimiter=sep))[:200][:-1 if len(lines) == 60_000 else None] if filled(r))
        except csv.Error:
            continue
        w, n = max(got.items(), key=lambda x: x[1] * (x[0] - 1)) if got else (0, 0)
        good = n * (w - 1) * (4 if len(got) == 1 else 1)  # all lines the same: surely this one
        if w > 1 and (good, n) > best[:2]:  # a decimal comma in each line makes two cells too
            best = (good, n, sep)
    return best[2], False


def unmerge(p, ws, rows, notes):
    """Excel keeps the value of merged cells only in the first one. A name counts for all their rows; a number does not, or a sum would count it again and again."""
    from openpyxl.utils import range_boundaries
    with zipfile.ZipFile(p) as z:
        found = re.findall(rb'<mergeCell [^>]*ref="([A-Z]+\d+:[A-Z]+\d+)"', z.read(getattr(ws, "_worksheet_path", "").lstrip("/"))) if getattr(ws, "_worksheet_path", "") else []
    names = numbers = 0
    for ref in found[:20_000]:
        c, top, _, low = range_boundaries(ref.decode())
        if low == top or top > len(rows) or len(rows[top - 1]) < c or (v := rows[top - 1][c - 1]) in (None, ""):
            continue
        if isinstance(v, (int, float)) or isinstance(v, str) and kind(v)[0] in NUMBERS:
            numbers += 1
            continue
        names += 1
        for i in range(top, min(low, len(rows))):
            r = list(rows[i]) + [None] * (c - len(rows[i]))
            r[c - 1] = v if filled(rows[i]) else None
            rows[i] = tuple(r)
    if names:
        notes.append(f"{names} merged cells were filled in: each of their rows has the text.")
    if numbers:
        notes.append(f"{numbers} merged cells hold a number: only the first of their rows has it.")


def sheets(p, db, notes):
    from openpyxl import load_workbook
    wb = load_workbook(p, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            if not hasattr(ws, "iter_rows"):
                continue
            ws.reset_dimensions()  # what the file says about its size is often wrong
            rows, mine = [r for r in ws.iter_rows(values_only=True)], []
            unmerge(p, ws, rows, mine)
            first = min((next((i for i, x in enumerate(r) if x not in (None, "")), 1 << 20) for r in rows), default=0)
            fill(db, ws.title, lambda: (r[first:] for r in rows), None, mine)
            notes[ws.title] = mine
    finally:
        wb.close()
    n = 0
    with zipfile.ZipFile(p) as z:
        for i in z.namelist():
            if re.fullmatch(r"xl/worksheets/[^/]+\.xml", i):
                n += len(re.findall(rb'<c\b(?![^>]*t="str")[^>]*>\s*(?:<f[^>]*/>|<f[^>]*>[^<]*</f>)\s*(?:<v\s*/>|<v></v>)?\s*</c>', z.read(i)))
    if n:
        notes[""] = [f"{n} formulas have no saved result and look empty here. Open the file in Excel, save it, and ask again."]


def sql_file(p):
    """A SQLite file, read-only. One whose folder cannot be written to opens only as a file that nobody changes."""
    path = p.as_posix()
    uri = "file://" + urllib.parse.quote(path if path.startswith("/") else "/" + path) + "?mode=ro"
    for more in ("", "&immutable=1"):
        db = sqlite3.connect(uri + more, uri=True)
        try:
            db.execute("select count(*) from sqlite_master").fetchone()
            return db
        except sqlite3.OperationalError:
            db.close()
            wal = Path(f"{p}-wal")
            if more or wal.exists() and wal.stat().st_size:
                raise ValueError("another program is using this database. Close it, or copy the file, and ask again") from None
        except sqlite3.DatabaseError:
            db.close()
            raise ValueError("this is not a SQLite file") from None


# ---------- what SQLite does not know ----------
@functools.lru_cache(4096)
def spelled(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c)), s


@functools.lru_cache(64)
def pattern(p, esc):
    out, i = "", 0
    while i < len(p):
        c = p[i]
        if esc and c == esc and i + 1 < len(p):
            i += 1
            out += re.escape(p[i])
        else:
            out += ".*" if c == "%" else "." if c == "_" else re.escape(c)
        i += 1
    return re.compile(out, re.S | re.I)


class Sum:
    """sum, avg and total that do not take the first digits of a text for a number, and say what they left out."""
    mean = zero = False

    def __init__(self):
        self.s, self.n, self.rest = 0, 0, 0

    def step(self, v, way=1):
        if isinstance(v, str):
            try:
                v = int(v) if re.fullmatch(r"-?\d{1,15}", v) else float(v)
            except ValueError:
                _left[v[:30]] += 1
                return
        if isinstance(v, (int, float)):
            v, s = way * v, self.s
            self.s, self.n = s + v, self.n + way
            if type(self.s) is float:  # what the last digits lose, else 10,000 prices end in ...0399999
                self.rest += (s - self.s) + v if abs(s) >= abs(v) else (v - self.s) + s

    def inverse(self, v):
        self.step(v, -1)

    def value(self):
        s = self.s + self.rest if self.rest else self.s
        return (0.0 if self.zero else None) if not self.n else s / self.n if self.mean else float(s) if self.zero or abs(s) >= 2**63 else s
    finalize = value


def number(v):
    """number("...") in a question: the number that a text holds, or nothing."""
    if not isinstance(v, str):
        return v if isinstance(v, (int, float)) else None
    k, _, t = kind(v)
    if k == "text":
        t = v.translate(SPACES)
        return int(re.sub(r"\D", "", t)) if re.fullmatch(r"[\d ]{1,18}", t.strip()) else None
    if k not in NUMBERS:
        return None
    t = t.replace(" ", "")
    t = t.replace(".", "").replace(",", ".") if k.startswith("comma") else t if k in ("dot?", "int", "phone") else t.replace(",", "")
    return float(t)


def prepare(db):
    a, b = spelled, None
    db.create_collation("words", lambda x, y: (a(x) > a(y)) - (a(x) < a(y)))
    for name, more in (("sum", {}), ("avg", {"mean": True}), ("total", {"zero": True})):
        db.create_window_function(name, 1, type(name, (Sum,), more))
    like = lambda p, v, esc=b: None if p is None or v is None else pattern(str(p), esc).fullmatch(str(v)) is not None
    db.create_function("like", 2, like, deterministic=True)
    db.create_function("like", 3, like, deterministic=True)
    db.create_function("number", 1, number, deterministic=True)
    for name, f in (("lower", str.lower), ("upper", str.upper)):
        db.create_function(name, 1, lambda v, f=f: v if v is None or isinstance(v, bytes) else f(str(v)), deterministic=True)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)  # else a column name with a mistake in it counts as a text, and the sum is 0
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 20_000_000)
    db.set_authorizer(lambda what, a, b, *_: sqlite3.SQLITE_OK if what in READ and (b or "").lower() != "load_extension" else sqlite3.SQLITE_DENY)


def database(path):
    """(the file as a database, {table: [notes]}, whether it stays open)"""
    p = Path(path)
    if not p.is_absolute():
        raise ValueError("give the whole path of the file")
    if not p.is_file():
        raise ValueError(f"there is no file {p}")
    s, ext, notes = p.stat(), p.suffix.lower(), {}
    if ext in (".db", ".sqlite", ".sqlite3"):  # not kept open: Windows would not let anybody delete or replace it
        db = sql_file(p)
        prepare(db)
        return db, notes, False
    if s.st_size > MOST:
        raise ValueError("this file is too big")
    sign = (s.st_mtime_ns, s.st_size)
    if _open.get(str(p), (None,))[0] == sign:
        return *_open[str(p)][1:], True
    db = sqlite3.connect(":memory:")
    db.create_collation("words", lambda x, y: 0)
    if ext in (".csv", ".tsv", ".txt"):
        csv.field_size_limit(10_000_000)
        enc, mine = letters(p), []
        sep, named = separator(p, enc)

        def again():
            with open(p, encoding=enc, errors="replace", newline="") as f:
                rows = csv.reader((x.replace("\0", "") for x in f), delimiter=sep)
                if named:
                    next(rows)
                yield from rows
        fill(db, "data", again, sep, mine)
        notes["data"] = mine
    elif ext in (".xlsx", ".xlsm"):
        sheets(p, db, notes)
    else:
        raise ValueError("only .csv, .tsv, .txt, .xlsx, .xlsm, .db and .sqlite files")
    db.commit()
    prepare(db)
    if str(p) in _open:
        _open.pop(str(p))[1].close()
    while len(_open) > 1:  # the oldest go first
        _open.pop(next(iter(_open)))[1].close()
    _open[str(p)] = (sign, db, notes)
    return db, notes, True


# ---------- answers ----------
def cell(v):
    v = f"{v:.15g}" if isinstance(v, float) else f"({len(v)} bytes)" if isinstance(v, bytes) else "" if v is None else str(v)
    v = re.sub(r"\s+", " ", v[:CELL * 4])
    return (v if len(v) <= CELL else v[:CELL] + "...").replace("|", "\\|")


def show(cur, most):
    rows = cur.fetchmany(most + 1)
    line = lambda r: "| " + " | ".join(map(cell, r)) + " |"
    out, size = [line([d[0] for d in cur.description]), "|" + "---|" * len(cur.description)], 0
    for r in rows[:most]:
        t = line(r)
        size += len(t)
        if size > TEXT:
            return "\n".join(out) + f"\n(only {len(out) - 2} rows fit here; ask for fewer columns or a sum)"
        out.append(t)
    return "\n".join(out) + (f"\n(there are more than {most} rows; use where, group by or limit)" if len(rows) > most else f"\n({len(rows)} rows)")


def timed(a, work):
    db, notes, stays = database(a["file"])
    end = time.time() + SECONDS
    db.set_progress_handler(lambda: time.time() > end, 100_000)
    _left.clear()
    try:
        return work(db, notes)
    except sqlite3.OperationalError as e:
        why = str(e)
        if "no such column" in why:
            why += ". The columns are: " + ", ".join(f"{q(t)}: {', '.join(q(c[1]) for c in cols)}" for t, cols in columns(db))[:1500]
        raise ValueError(f"it took longer than {SECONDS} seconds" if "interrupted" in why else why) from e
    except (sqlite3.DatabaseError, sqlite3.DataError) as e:
        raise ValueError("only SELECT is possible" if "not authorized" in str(e) else e) from e
    finally:
        db.set_progress_handler(None, 0)
        if not stays:
            db.close()


def columns(db):
    db.set_authorizer(None)
    tables = [r[0] for r in db.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite^_%' escape '^' limit 20")]
    out = [(t, db.execute(f"pragma table_info({q(t)})").fetchall()) for t in tables]
    prepare(db)
    return out


def look(a):
    def work(db, notes):
        out = [f"Note: {n}" for n in notes.get("", [])]
        found = db.execute("select name, type from sqlite_master where type in ('table', 'view') and name not like 'sqlite^_%' escape '^' order by type, rowid").fetchall()
        for t, what in found[:20]:
            if what == "view":  # it can be a question that takes for ever
                out.append(f"View {q(t)}")
                continue
            n = db.execute(f"select count(*) from {q(t)}").fetchone()[0]
            out.append(f"Table {q(t)}, {n} rows. The first ones:\n{show(db.execute(f'select * from {q(t)} limit 3'), 3)}" + (f"\nThe last one:\n{show(db.execute(f'select * from {q(t)} limit 1 offset {n - 1}'), 1)}" if n > 3 else "") + "".join(f"\nNote: {x}" for x in notes.get(t, [])))
        if len(found) > 20:
            out.append("More: " + ", ".join(q(t) for t, _ in found[20:200]))
        whole = "\n\n".join(out)
        return (whole[:TEXT] + "\n[... cut; ask for one table ...]" if len(whole) > TEXT else whole) or "The file is empty."
    return timed(a, work)


def ask(a):
    sql = str(a["sql"])

    def work(db, notes):
        cur, everything = db.execute(sql), re.search(r"(?:select|distinct|,|\.)\s*\*", sql, re.I)
        if not cur.description:
            raise ValueError("only SELECT is possible")
        out = show(cur, ROWS)
        said = [n for ns in notes.values() for n in ns if not n.startswith('Column "') or everything or n[8:].split('": ')[0].lower() in sql.lower()]
        if _left:
            said.append(f"sum and avg left out {_left.total()} cells that are no numbers, like {', '.join(map(repr, list(_left)[:3]))}.")
        bare = re.sub(r"--.*|/\*.*?\*/", " ", re.sub(r""""[^"]*"|'[^']*'|\[[^\]]*\]""", "x", sql), flags=re.S)
        if "/" in bare and not re.search(r"\d\.\d+\s*[*/]|[*/]\s*\d+\.\d|\bas\s+(real|float)\b|\b(avg|total)\s*\([^()]*\)\s*/|/\s*(avg|total)\s*\(", bare, re.I):
            said.append("if both sides of / are whole numbers, the result is one too (5/2 is 2). Write 1.0*a/b for the exact result.")
        return out + "".join(f"\nNote: {x}" for x in said)
    return timed(a, work)


FILE = {"type": "string", "description": "whole path of a .csv, .xlsx or .sqlite file"}
TOOLS = {
    "look": (look, "Show the tables, columns and first rows of a CSV, Excel or SQLite file. Do this before ask.", {"file": FILE}, ["file"]),
    "ask": (ask, "Ask such a file a question in SQL (SQLite, SELECT only). A CSV is the table data, an Excel sheet has its own name. Dates are texts like 2027-01-31. For shares write 100.0*a/b.", {"file": FILE, "sql": {"type": "string", "description": 'like select "City", sum("Price") from data group by 1 order by 2 desc'}}, ["file", "sql"]),
}


def answer(m):
    if m["method"] == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "tables", "version": "1"}}
    if m["method"] == "tools/list":
        return {"tools": [{"name": k, "description": d, "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": p, "required": r}} for k, (_, d, p, r) in TOOLS.items()]}
    if m["method"] == "tools/call":
        try:
            return {"content": [{"type": "text", "text": TOOLS[m["params"]["name"]][0](m["params"].get("arguments") or {})}]}
        except Exception as e:  # the model reads the reason and tries again
            return {"content": [{"type": "text", "text": f"Error: {f'{e} is missing' if isinstance(e, KeyError) else e}"}], "isError": True}
    return {}


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf8")
    sys.stdout.reconfigure(encoding="utf8", newline="\n")
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and "id" in m:
            print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": answer(m)}), flush=True)
