"""Tool server: questions in SQL to CSV, Excel and SQLite files. Speaks MCP as JSON lines on stdin and stdout. It only reads: files are opened read-only,
and SQLite itself refuses everything but SELECT."""
import csv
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


def number(v):
    """'1 234,50' and '12.5' as numbers; '007' and '+420...' stay text."""
    if not isinstance(v, str):
        return v
    t = v.strip().replace("\u00a0", " ")
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})", t):
        return int(t)
    if re.fullmatch(r"-?(\d{1,3}( \d{3})+|0|[1-9]\d*)([.,]\d+)?", t):
        return float(t.replace(" ", "").replace(",", "."))
    return v if t else None


def names(head):
    out = []
    for i, h in enumerate(head):
        n = base = re.sub(r"\s+", " ", str(h if h not in (None, "") else f"column {i + 1}")).strip().replace('"', "'")
        k = 2
        while n.lower() in [x.lower() for x in out]:
            n, k = f"{base} {k}", k + 1
        out.append(n)
    return out


def fill(db, table, rows):
    rows = iter(rows)
    head = names(next(rows, []))
    if not head:
        return
    q = lambda s: '"' + s.replace('"', '""') + '"'
    db.execute(f"create table {q(table)} ({', '.join(map(q, head))})")
    n = len(head)
    db.executemany(f"insert into {q(table)} values ({','.join('?' * n)})", ([number(x) if isinstance(x, (str, int, float, type(None))) else str(x) for x in (list(r) + [None] * n)[:n]] for r in rows if any(x not in (None, "") for x in r)))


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
    p = Path(path)
    if not p.is_absolute():
        raise ValueError("give the whole path of the file")
    if not p.is_file():
        raise ValueError(f"there is no file {p}")
    s = p.stat()
    if s.st_size > MOST:
        raise ValueError("this file is too big")
    sign = (s.st_mtime_ns, s.st_size)
    if _open.get(str(p), (None,))[0] == sign:
        return _open[str(p)][1]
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
            fill(db, "data", csv.reader(f, delimiter=sep))
    elif ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        db, wb = sqlite3.connect(":memory:"), load_workbook(p, read_only=True, data_only=True)
        for ws in wb.worksheets:
            fill(db, ws.title, ws.iter_rows(values_only=True))
        wb.close()
    else:
        raise ValueError("only .csv, .tsv, .xlsx, .db and .sqlite files")
    db.commit()
    db.set_authorizer(lambda what, a, b, *_: sqlite3.SQLITE_OK if what in READ and (b or "").lower() != "load_extension" else sqlite3.SQLITE_DENY)
    while len(_open) > 2:  # the oldest go first
        _open.pop(next(iter(_open)))[1].close()
    if str(p) in _open:
        _open.pop(str(p))[1].close()
    _open[str(p)] = (sign, db)
    return db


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
    db, out = database(a["file"]), []
    tables = [r[0] for r in db.execute("select name from sqlite_master where type in ('table','view') and name not like 'sqlite_%'")]
    for t in tables[:20]:
        q = '"' + t.replace('"', '""') + '"'
        n = db.execute(f"select count(*) from {q}").fetchone()[0]
        out.append(f"Table {q}, {n} rows. The first ones:\n{show(db.execute(f'select * from {q} limit 3'), 3)}")
    return "\n\n".join(out)[:TEXT] or "The file is empty."


def ask(a):
    db, end = database(a["file"]), time.time() + SECONDS
    db.set_progress_handler(lambda: time.time() > end, 100_000)
    try:
        cur = db.execute(str(a["sql"]))
        if not cur.description:
            raise ValueError("only SELECT is possible")
        return show(cur, ROWS)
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
