"""Tool server: questions in SQL to CSV, Excel and SQLite files. Speaks MCP as JSON lines on stdin and stdout. It only reads: files are opened read-only,
and SQLite itself refuses everything but SELECT."""
import csv
import itertools
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROWS, CELL, TEXT, SECONDS = 100, 200, 8000, 20
MOST = 600_000_000  # bytes of one file
_open = {}
READ = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


MARK = {d: re.compile(rf"-?(0|[1-9]\d*|[1-9]\d{{0,2}}(?:([ {o}])\d{{3}})(?:\2\d{{3}})*)({re.escape(d)}\d+)?") for d, o in ((",", "."), (".", ","))}  # by the decimal mark
# not amounts: 007, +420777123456, 3.10.2, 110 00, a card number
CODE = re.compile(r"-?0\d[\d .,/-]*|\+\d[\d ]{6,}|\d+(\.\d+){2,}|\d+( \d+)+|\d{16,}")
NETWORK = re.compile(r"(\d{1,3}\.){3}\d{1,3}")  # 192.168.100.200, also when it looks like thousands
DIGITS = set("0123456789")
VERSION = re.compile(r"\b(ver|verze|versions?|release)\b", re.I)
PHONE = re.compile(r"\b(tel|telefon\w*|(tele)?phones?|mobil|mobile|fax)\b", re.I)


def clean(v):
    return v.strip() if v.isascii() else re.sub("[\u00a0\u2009\u202f]", " ", v).strip().replace("\u2212", "-")


def number(t, mark):
    """The text as a number with this decimal mark, or None."""
    m = MARK[mark].fullmatch(t)
    if not m or len(m[1]) > 15 and len(re.sub(r"\D", "", m[1])) > 15 or m[2] == "." and NETWORK.fullmatch(t):
        return None
    whole = t if m[2] is None else t.replace(m[2], "")
    return float(whole.replace(",", ".")) if m[3] else int(whole)


class Column:
    """How the numbers of one column are written, found out from all its values before one is read: 1 234,50 or 1,234.50, or no amounts at all."""

    def __init__(self, name):
        self.name, self.sure, self.open, self.text, self.example, self.guess = name, {",": 0, ".": 0}, {",": 0, ".": 0}, "", "", False
        self.count = self.solid = self.nine = self.round = self.big = self.minus = 0
        self.tails, self.mark = set(), "."

    def see(self, v):
        if v.isdecimal() and v.isascii() and v[0] != "0" and len(v) < 16:  # most numbers: nothing to find out
            self.count, self.solid, self.big = self.count + 1, self.solid + (len(v) == 9), self.big or len(v) > 3
            return
        t = clean(v)
        if t[:1] not in DIGITS and t[1:2] not in DIGITS:
            return
        can = [d for d in ",." if number(t, d) is not None]
        if not can:
            if not self.text and CODE.fullmatch(t):
                self.text = t
            return
        self.count += 1
        self.minus += t[0] == "-"
        used = "," if "," in t else "."
        if len(can) == 1:
            self.sure[can[0]] += 1
        elif used in t:
            self.open[used] += 1  # 1,234 or 1.234: both are possible
        elif " " not in t:
            self.big = self.big or len(t) > 4
            return
        if not self.example or (len(can) == 1 and self.sure[can[0]] == 1):
            self.example = t
        if can == ["."] and re.fullmatch(r"\d+\.\d+", t):
            self.tails.add(t.split(".")[1])
        if re.fullmatch(r"\d{3}([ .])\d{3}\1\d{3}", t):
            self.nine, self.round = self.nine + 1, self.round + t.endswith("000")

    def names(self):
        """Phone numbers and versions only look like amounts."""
        sure = self.sure
        if not self.text and self.nine and not self.minus and (PHONE.search(self.name) or self.nine + self.solid == self.count and self.round * 2 < self.count):
            self.text, self.guess = self.example, True
        # 3.9 beside 3.10 is a version; 2.5 beside 2.05 or 1.90 is a price
        elif not self.text and sure["."] and not sure[","] and not self.minus and self.tails and (VERSION.search(self.name) or {len(x) for x in self.tails} == {1, 2} and any(
                len(x) == 2 and x[1] == "0" for x in self.tails) and all(len(x) == 1 or "0" < x[0] < "5" for x in self.tails)):
            self.text, self.guess = self.example, True

    def decide(self, sep, style):
        """sep is what stands between the columns of the file, style the decimal mark of its other columns."""
        sure, unsure = self.sure, self.open
        if self.text:
            return
        if sure[","] != sure["."]:
            self.mark = max(sure, key=sure.get)
        elif unsure[","] or unsure["."]:
            used, self.guess = max(unsure, key=unsure.get), True
            if used == sep:
                self.mark = "."
            elif self.big:  # 12500 beside 1.234: the thousands have no mark here
                self.mark = used
            else:  # a file with ; comes from a country with a decimal comma
                self.mark = style or ("," if sep == ";" else ".")
        self.guess = self.guess or bool(sure[","] and sure["."])

    def read(self, v):
        if not isinstance(v, str):
            return v if isinstance(v, (int, float, type(None))) else str(v)
        if v.isdecimal() and v.isascii() and v[0] != "0" and len(v) < 16 and not self.text:
            return int(v)
        t = clean(v)
        if not t or self.text or t[:1] not in DIGITS and t[1:2] not in DIGITS:
            return v if t else None
        n = number(t, self.mark)
        if n is None:
            n = number(t, "." if self.mark == "," else ",")
        return v if n is None else n

    def said(self):
        if self.text:
            return f'"{self.name}" is text, not numbers, because of values like {self.text}' if self.count else ""
        return f'"{self.name}": {self.example} was read as {self.read(self.example)}' + (" (a guess from the rest of the file)" if self.guess else "") if self.example else ""


def names(head):
    out = []
    for i, h in enumerate(head):
        n = base = re.sub(r"\s+", " ", str(h if h not in (None, "") else f"column {i + 1}")).strip().replace('"', "'")
        k = 2
        while n.lower() in [x.lower() for x in out]:
            n, k = f"{base} {k}", k + 1
        out.append(n)
    return out


def fill(db, table, rows, sep=""):
    """rows() starts at the first row again: the first look finds out how the numbers are written, the second one reads them."""
    head = names(next(rows(), []))
    if not head:
        return []
    cols, n = [Column(h) for h in head], len(head)
    for r in itertools.islice(rows(), 1, None):
        for c, x in zip(cols, r):
            if x and isinstance(x, str):
                c.see(x)
    for c in cols:
        c.names()
    styles = {max(c.sure, key=c.sure.get) for c in cols if not c.text and c.sure[","] != c.sure["."]}
    for c in cols:
        c.decide(sep, min(styles) if len(styles) == 1 else "")
    q = lambda s: '"' + s.replace('"', '""') + '"'
    db.execute(f"create table {q(table)} ({', '.join(map(q, head))})")
    db.executemany(f"insert into {q(table)} values ({','.join('?' * n)})", ([c.read(x) for c, x in zip(cols, list(r) + [None] * n)] for r in itertools.islice(rows(), 1, None) if any(x not in (None, "") for x in r)))
    return [(table, c) for c in cols]


def text_file(p):
    """The file with the right letters: UTF-8, else the code page of Czech Windows."""
    try:
        with open(p, encoding="utf-8-sig") as f:
            for _ in iter(lambda: f.read(1 << 20), ""):
                pass
        return open(p, encoding="utf-8-sig", newline="")
    except UnicodeDecodeError:
        return open(p, encoding="cp1250", errors="replace", newline="")


def database(path):
    """(the file as a database, its columns with how they were read)"""
    p, cols = Path(path), []
    if not p.is_absolute():
        raise ValueError("give the whole path of the file")
    if not p.is_file():
        raise ValueError(f"there is no file {p}")
    s = p.stat()
    if s.st_size > MOST:
        raise ValueError("this file is too big")
    sign = (s.st_mtime_ns, s.st_size)
    if _open.get(str(p), (None,))[0] == sign:
        return _open[str(p)][1:]
    ext = p.suffix.lower()
    if ext in (".db", ".sqlite", ".sqlite3"):
        db = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)
    elif ext in (".csv", ".tsv", ".txt"):
        db = sqlite3.connect(":memory:")
        csv.field_size_limit(10_000_000)
        with text_file(p) as f:
            start = f.read(20000)
            f.seek(0)
            try:
                sep = "\t" if ext == ".tsv" else csv.Sniffer().sniff(start, ",;\t|").delimiter
            except csv.Error:
                sep = max(",;\t|", key=start.split("\n")[0].count)
            cols = fill(db, "data", lambda: (f.seek(0), csv.reader(f, delimiter=sep))[1], sep)
    elif ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        db, wb = sqlite3.connect(":memory:"), load_workbook(p, read_only=True, data_only=True)
        for ws in wb.worksheets:
            cols += fill(db, ws.title, lambda: ws.iter_rows(values_only=True))
        wb.close()
    else:
        raise ValueError("only .csv, .tsv, .xlsx, .db and .sqlite files")
    db.commit()
    db.set_authorizer(lambda what, a, b, *_: sqlite3.SQLITE_OK if what in READ and (b or "").lower() != "load_extension" else sqlite3.SQLITE_DENY)
    while len(_open) > 2:  # the oldest go first
        _open.pop(next(iter(_open)))[1].close()
    if str(p) in _open:
        _open.pop(str(p))[1].close()
    _open[str(p)] = (sign, db, cols)
    return db, cols


def how(said):
    said = [x for x in said if x]
    return "\nHow the numbers were read: " + "; ".join(said[:12]) + (f"; and {len(said) - 12} more columns" if len(said) > 12 else "") + "." if said else ""


def show(cur, most):
    rows = cur.fetchmany(most + 1)
    cell = lambda v: "" if v is None else f"({len(v)} bytes)" if isinstance(v, bytes) else re.sub(r"\s+", " ", str(v))[:CELL].replace("|", "\\|")
    line = lambda r: "| " + " | ".join(map(cell, r)) + " |"
    out, size = [line([d[0] for d in cur.description]), "|" + "---|" * len(cur.description)], 0
    for r in rows[:most]:
        t = line(r)
        size += len(t)
        if size > TEXT:
            return "\n".join(out) + f"\n(only {len(out) - 2} rows fit here; ask for fewer columns or a sum)"
        out.append(t)
    return "\n".join(out) + (f"\n(there are more than {most} rows; use where, group by or limit)" if len(rows) > most else f"\n({len(rows)} rows)")


def look(a):
    (db, cols), out = database(a["file"]), []
    tables = [r[0] for r in db.execute("select name from sqlite_master where type in ('table','view') and name not like 'sqlite_%'")]
    for t in tables[:20]:
        q = '"' + t.replace('"', '""') + '"'
        n = db.execute(f"select count(*) from {q}").fetchone()[0]
        out.append(f"Table {q}, {n} rows. The first ones:\n{show(db.execute(f'select * from {q} limit 3'), 3)}{how(c.said() for x, c in cols if x == t)}")
    return "\n\n".join(out)[:TEXT] or "The file is empty."


def ask(a):
    (db, cols), end = database(a["file"]), time.time() + SECONDS
    db.set_progress_handler(lambda: time.time() > end, 100_000)
    try:
        sql = str(a["sql"])
        cur = db.execute(sql)
        if not cur.description:
            raise ValueError("only SELECT is possible")
        return show(cur, ROWS) + how(c.said() for _, c in cols if c.guess and ("*" in sql or c.name.lower() in sql.lower()))
    except sqlite3.OperationalError as e:
        raise ValueError(f"it took longer than {SECONDS} seconds" if "interrupted" in str(e) else e) from e
    except sqlite3.DatabaseError as e:
        raise ValueError("only SELECT is possible" if "not authorized" in str(e) else e) from e
    finally:
        db.set_progress_handler(None, 0)


FILE = {"type": "string", "description": "whole path of a .csv, .xlsx or .sqlite file"}
TOOLS = {
    "look": (look, "Show the tables, columns and first rows of a CSV, Excel or SQLite file. Do this before ask.", {"file": FILE}, ["file"]),
    "ask": (ask, "Ask such a file a question in SQL (SQLite, SELECT only). A CSV is the table data, an Excel sheet has its own name.", {"file": FILE, "sql": {"type": "string", "description": 'like select "City", sum("Price") from data group by 1 order by 2 desc'}}, ["file", "sql"]),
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
        q = json.loads(line)
        if "id" in q:
            print(json.dumps({"jsonrpc": "2.0", "id": q["id"], "result": answer(q)}), flush=True)
