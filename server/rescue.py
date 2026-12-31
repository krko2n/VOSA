"""Before VOSA opens: can the file with the chats be used? If not, the window says what is wrong and offers the ways on. Nothing is chosen
by itself, and the damaged file is always kept. A file that is only busy, or an SSD that is full, is waited for.
For that day one packed copy is kept beside it: about once a week, at a quiet moment, unless that is switched off, and before each update."""
import asyncio
import contextlib
import errno
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
import zlib
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from db import SCHEMA
from paths import DATA

DB, COPY, MARK = DATA / "vosa.db", DATA / "copy.zip", DATA / "damaged-seen"  # MARK: damage was met while VOSA was running
OLD = DATA / "before-update.db"  # the name of the copy until January 2027; the next copy takes its place
WEEK, ROOM = 7 * 86400, 2 * 2**30  # how old the copy gets; bytes that stay free on the SSD
MAP = DATA / "tables.json"  # where each table begins in vosa.db. The file holds this list itself, but partly near its end, and without it nothing at all can be read
PARTS = DATA / "copy.new", DATA / "copy.part"  # while a copy is made: as SQLite writes it, and packed
ONE = threading.Lock()  # one copy at a time: the weekly one and the one before an update
QUICK = 200 * 2**20  # a file up to this size is read through at every start, which takes well under a second
JSON = {"messages": {"blocks": "[]", "llm": "[]", "meta": "{}"}, "chats": {"extra": "{}"}}
KEYS = {"messages": {"id": str, "chat": str, "seq": int, "role": str}, "chats": {"id": str}, "settings": {"key": str, "value": str}, "memory": {"id": str, "scope": str, "text": str}}


def broken(e):
    return isinstance(e, UnicodeDecodeError) or any(x in str(e) for x in ("malformed", "not a database", "decode to UTF-8", "constructor failed"))  # the last one: the search index


def met(e):
    """Damage turned up while VOSA runs: the next start reads the whole file and offers what can be saved."""
    with contextlib.suppress(OSError):
        MARK.touch()


def opened(p, how):
    """Only to read it. The name goes in as an address, so a folder like "AI #1" has to be written like one."""
    return sqlite3.connect(f"file:{quote(p.as_posix(), safe='/:')}?{how}", uri=True, isolation_level=None)


def look():
    """None when all is well, else (what is wrong: busy or damaged, in words)."""
    if not DB.exists() and (DATA / "rescue/new.db").exists():  # VOSA was ended between the two steps of take
        for p in list(DATA.glob("vosa.db-*")):  # what belongs to the damaged file must not be read into the new one
            p.replace(max(DATA.glob("damaged-*/"), default=DATA / "rescue") / p.name)
        (DATA / "rescue/new.db").replace(DB)
    if not (DB.exists() and DB.stat().st_size) and (COPY.exists() or count(OLD)):
        return "damaged", "it is empty" if DB.exists() else "it is gone"
    c = None
    try:
        c = sqlite3.connect(DB, timeout=1)
        c.execute("pragma journal_mode=wal")
        c.execute(f"pragma user_version={c.execute('pragma user_version').fetchone()[0]}")  # a real write: finds a full or a write-protected SSD
        c.executescript(SCHEMA)
        if MARK.exists() or DB.stat().st_size < QUICK:
            bad = [r[0] for r in c.execute("pragma quick_check")]
            if any("inverted index" in x for x in bad):  # only the search is out of step: it is made new from its own texts
                c.execute("insert into fts(fts) values('rebuild')")
                c.commit()
            if bad := [x for x in bad if x != "ok" and "inverted index" not in x]:
                return "damaged", bad[0].split("\n")[-1]
            if MARK.exists():
                read_all(c)
    except (sqlite3.DatabaseError, UnicodeDecodeError) as e:  # damage can also be in the words of the error itself
        s = str(e)
        if broken(e) or not any(x in s for x in ("full", "locked", "busy", "readonly", "unable to open", "disk I/O")):  # nothing else gets better by waiting
            return "damaged", s
        return "busy", ("The SSD is full. Make some room, and VOSA goes on by itself." if "full" in s or shutil.disk_usage(DATA).free < 2**22 else
                        "Another program is using the file with your chats, for example a backup, a virus scan or a second VOSA. VOSA goes on by itself as soon as it is free." if "locked" in s else
                        "The SSD is write-protected, or VOSA may not write in its folder." if "readonly" in s else f"The file with your chats cannot be opened: {s}.")
    finally:
        if c:
            c.close()
    with contextlib.suppress(OSError):
        MARK.unlink(missing_ok=True)


def read_all(c):
    """Damage inside a text is only seen by reading it. The bytes of files in between cannot be wrong in that way."""
    for t, in c.execute("select name from sqlite_master where type='table' and name not like 'fts%' and name not like 'sqlite%'").fetchall():
        names = [f'"{x[1]}"' for x in c.execute(f'pragma table_info("{t}")') if x[2].lower() != "blob"]
        for _ in c.execute(f'select {",".join(names)} from "{t}"'):
            pass


def tables(c):
    """What MAP holds: the size of a page and, for each table, its name, how it is made, its columns, the one that is only the number of the row, and its first page."""
    out = []
    for name, sql, root in c.execute("select name, sql, rootpage from sqlite_master where type='table' and rootpage>0 and name not like 'fts%' and name not like 'sqlite%' order by name").fetchall():
        info = c.execute(f'pragma table_info("{name}")').fetchall()
        out.append([name, sql, [x[1] for x in info], next((x[1] for x in info if x[5] and x[2].lower() == "integer" and sum(y[5] > 0 for y in info) == 1), None), root])
    return {"page": c.execute("pragma page_size").fetchone()[0], "tables": out}


def remember(c):
    """At every start, when all tables are there."""
    try:
        new = json.dumps(tables(c), indent=1)
        if not MAP.exists() or MAP.read_text("utf8", "replace") != new:
            tmp = MAP.with_suffix(".new")
            tmp.write_text(new, "utf8")
            tmp.replace(MAP)
    except (sqlite3.DatabaseError, OSError) as e:  # never a reason not to open
        print("tables:", e, flush=True)


def known():
    """The list of tables from MAP, else from a copy: SQLite copies page by page, so the places are the same, else the places in every file that VOSA made new."""
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        m = json.loads(MAP.read_text("utf8"))
        return m["page"], [(str(n), str(q), list(c), k, int(p)) for n, q, c, k, p in m["tables"]]
    for p in (COPY, OLD):
        if count(p):
            if p == COPY:
                m = about(p)
                return m["page"], m["tables"]
            c = opened(p, "immutable=1")
            try:
                m = tables(c)
                return m["page"], m["tables"]
            finally:
                c.close()
    c = sqlite3.connect(":memory:")
    c.executescript(SCHEMA)
    m = tables(c)
    return m["page"], [t for t in m["tables"] if t[0] in KEYS]


def by_place(f, page, name, columns, number, root):
    """Open a damaged file for one table alone: its first page, with the list of all tables, is replaced by one that knows only this table."""
    tmp = f.with_name("page.db")
    tmp.unlink(missing_ok=True)
    c = sqlite3.connect(tmp, isolation_level=None)
    try:
        c.execute(f"pragma page_size={page}")
        c.execute(f'create table "{name}"({",".join(chr(34) + x + chr(34) + " integer primary key" * (x == number) for x in columns)})')
        c.execute("pragma writable_schema=1")
        c.execute("update sqlite_master set rootpage=?", (root,))
    finally:
        c.close()
    first = bytearray(tmp.read_bytes()[:page])
    first[28:32] = (f.stat().st_size // page).to_bytes(4)  # how many pages the file has
    with open(f, "r+b") as out:
        out.write(first)
    return sqlite3.connect(f)


def due():
    """Is it time for a new copy? Not when damage was met: then the old one is worth more."""
    ages = [time.time() - p.stat().st_mtime for p in (COPY, OLD) if p.exists()]
    return not MARK.exists() and not any(0 <= a < WEEK for a in ages)


def drop():
    """The copy is switched off: its room is free again. Not when damage was met, then it may be the only good file."""
    if not MARK.exists():
        for p in (COPY, OLD):
            p.unlink(missing_ok=True)


def clear():
    with contextlib.suppress(OSError):
        for p in PARTS:
            p.unlink(missing_ok=True)


def about(p):
    """What the packed copy says of itself: how many chats and messages, and where its tables begin."""
    with zipfile.ZipFile(p) as z:
        return json.loads(z.read("about.json"))


def pack(f, to, facts, busy):
    """Packed it takes about a fifth: the same words stand in it several times. A zip, so that Windows can open it without VOSA."""
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("about.json", json.dumps(facts))
        with open(f, "rb") as a, z.open(zipfile.ZipInfo("vosa.db", time.localtime()[:6]), "w", force_zip64=True) as b:
            while part := a.read(2**20):
                b.write(part)
                time.sleep(.2 if busy() else .001)


def keep(busy=lambda: False, wanted=lambda: True):
    """A copy of the file with the chats, made by SQLite itself while VOSA goes on. It takes the place of the last one only when it is complete, in order and has chats in it.
    Returns why there is none, or an empty text. busy: somebody works with VOSA, so it goes slowly. wanted: it can be switched off meanwhile."""
    with ONE:
        return _keep(busy, wanted)


def _keep(busy, wanted):
    new, packed = PARTS
    try:
        clear()
        if shutil.disk_usage(DATA).free < ROOM + 1.5 * sum(p.stat().st_size for p in DATA.glob("vosa.db*")):
            return "There is too little room on the SSD for a copy of your chats."
        a, b = opened(DB, "mode=ro"), sqlite3.connect(new)
        try:
            b.execute("pragma journal_mode=off")  # nobody needs half a copy
            a.execute("begin")  # one state of it: else every message saved meanwhile would start the copy again
            a.execute("select count(*) from sqlite_master").fetchone()
            a.backup(b, pages=256, progress=lambda *_: time.sleep(.2 if busy() else .005))
        finally:
            a.close()
            b.close()
        c = opened(new, "immutable=1")
        try:
            if (bad := c.execute("pragma quick_check(1)").fetchone()[0]) != "ok" and "inverted index" not in bad:
                raise sqlite3.DatabaseError(f"malformed: {bad}")
            read_all(c)
            chats, messages = (c.execute(f"select count(*) from {t}").fetchone()[0] for t in ("chats", "messages"))
            facts = {"count": [chats, messages], **tables(c)}
        finally:
            c.close()
        if chats:
            pack(new, packed, facts, busy)
            with open(packed, "r+b") as f:
                os.fsync(f.fileno())
            if not count(packed):
                raise OSError("the packed file cannot be read")
            if not wanted():
                return ""
            packed.replace(COPY)
            OLD.unlink(missing_ok=True)
        return ""
    except sqlite3.DatabaseError as e:
        print("copy:", e, flush=True)
        if broken(e):
            met(e)
            return "The file with your chats is damaged. Close VOSA and open it again: it then shows what can be saved."
        return f"No copy of your chats could be made: {e}."
    except OSError as e:
        print("copy:", e, flush=True)
        return f"No copy of your chats could be made: {e.strerror or e}."
    finally:
        clear()


async def weekly(quiet, wanted, first=int(os.environ.get("VOSA_COPY_AFTER") or 180), every=600):
    """Runs while VOSA is open. quiet: no answer is written and no model works. wanted: the switch in Settings."""
    clear()  # VOSA was closed while it made one
    await asyncio.sleep(first)
    while True:
        why = ""
        if quiet() and due():
            if wanted():
                why = await asyncio.to_thread(keep, lambda: not quiet(), wanted)
            else:  # the one from before an update has done its work after a week
                with contextlib.suppress(OSError):
                    drop()
        await asyncio.sleep(every * 36 if why else every)


def count(p):
    """(chats, messages) of a file that is in order, else None."""
    if p.exists() and p in (COPY, PARTS[1]):
        with contextlib.suppress(OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
            with zipfile.ZipFile(p) as z:
                if z.testzip() is None and z.getinfo("vosa.db"):  # reads all of it: each part has its check sum
                    return tuple(about(p)["count"])
    elif p.exists() and p.stat().st_size:
        with contextlib.suppress(sqlite3.DatabaseError):
            c = opened(p, "immutable=1")
            try:
                if c.execute("pragma quick_check(1)").fetchone()[0] == "ok":
                    return tuple(c.execute(f"select count(*) from {t}").fetchone()[0] for t in ("chats", "messages"))
            finally:
                c.close()


def rows(c, table):
    """Every row that can still be read. Behind a damaged place it goes on with the next row that can be reached."""
    last, holes = -2**62, 0
    while holes < 5000:
        try:
            for r in c.execute(f'select rowid, * from "{table}" where rowid>? order by rowid', (last,)):
                last = r[0]
                yield r[1:]
            return
        except (sqlite3.DatabaseError, UnicodeDecodeError):
            holes += 1

        def reach(gap):
            try:
                return c.execute(f'select rowid, * from "{table}" where rowid>? order by rowid limit 1', (max(last, 0) + gap,)).fetchone() is not None
            except (sqlite3.DatabaseError, UnicodeDecodeError):
                return False
        far = next((2**k for k in range(48) if reach(2**k)), 0)
        if not far:
            return
        near = far // 2
        while far - near > 1:  # the nearest place from which it goes on
            mid = (near + far) // 2
            near, far = (near, mid) if reach(mid) else (mid, far)
        last = max(last, 0) + far


def whole(table, names, r):
    """A row whose lists and settings can be read, else with empty ones in their place. None for a row that is none: a damaged table can show pieces of another one."""
    r = list(r)
    if any(k in names and not isinstance(r[names.index(k)], kind) for k, kind in KEYS.get(table, {}).items()):
        return None
    for k, empty in JSON.get(table, {}).items():
        i = names.index(k)
        try:
            r[i] = r[i] or empty
            if type(json.loads(r[i])) is not type(json.loads(empty)):
                raise ValueError
        except (ValueError, TypeError):
            r[i] = json.dumps([{"id": "saved", "type": "text", "text": str(r[names.index("text")] or "")}]) if k == "blocks" else empty
    return r


def orphans(c):
    """The list of chats is small, and one damaged place in it takes away many: their messages are still there, so they get a new line in it, named after their first words."""
    for cid, first, last in c.execute("select chat, min(created), max(created) from messages where typeof(chat)='text' and chat not in (select id from chats) group by chat").fetchall():
        t = c.execute("select text from messages where chat=? and role='user' order by seq limit 1", (cid,)).fetchone()
        c.execute("insert into chats(id,title,mode,model,thinking,ctx,created,updated) values(?,?,'chat','auto','low',0,?,?)", (cid, " ".join(str(t and t[0] or "").split())[:60] or "Saved chat", first or 0, last or 0))


def room(e):
    """A full SSD is no damage: with less room, less would seem to be left of the chats."""
    if "full" in str(e) or "disk I/O" in str(e) and shutil.disk_usage(DATA).free < 2**22:
        raise OSError(errno.ENOSPC, "The SSD is full")


def save(work):
    """What can still be read of the damaged file, in a new one. Works on a copy, because only looking into a damaged file can change it. Returns (chats, messages) or None."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    if not DB.exists():
        return None
    for p in DATA.glob("vosa.db*"):
        shutil.copy2(p, work / p.name)
    with open(work / DB.name, "r+b") as f:  # a file whose end is missing is not opened at all: with empty pages in its place the rest can be read
        head = f.read(100)
        size = int.from_bytes(head[16:18]) * int.from_bytes(head[28:32])
        if head[:6] == b"SQLite" and f.seek(0, 2) < size < 2**38:
            f.truncate(size)
    b, done = sqlite3.connect(work / "saved.db"), False

    def bring(a, name, sql, names):
        a.text_factory = lambda x: x.decode("utf8", "replace")
        with contextlib.suppress(sqlite3.OperationalError):  # the tables of SCHEMA are there already
            b.execute(sql)
        try:
            into = f'insert or ignore into "{name}"({",".join(names)}) values({",".join("?" * len(names))})'
            for r in rows(a, name):
                if r := whole(name, names, r):
                    b.execute(into, r)
        except (sqlite3.DatabaseError, UnicodeDecodeError) as e:
            print("rescue:", name, e, flush=True)
            room(e)
    try:
        b.executescript(SCHEMA)
        a = sqlite3.connect(work / DB.name)
        try:
            for name, sql in a.execute("select name, sql from sqlite_master where type='table' and name not like 'fts%' and name not like 'sqlite%'").fetchall():
                bring(a, name, sql, [x[1] for x in a.execute(f'pragma table_info("{name}")')])
                done = True
        except (sqlite3.DatabaseError, UnicodeDecodeError) as e:  # not even its list of tables
            print("rescue:", e, flush=True)
            room(e)
        finally:
            a.close()
        if not done:
            m = known()
            for p in work.glob("vosa.db-*"):
                p.unlink()
            page = m[0]
            with open(work / DB.name, "r+b") as f:  # whole pages only
                f.truncate(max(1, -(-f.seek(0, 2) // page)) * page)
            for name, sql, names, number, root in m[1]:
                a = None
                try:
                    a = by_place(work / DB.name, page, name, names, number, root)
                    bring(a, name, sql, names)
                except (sqlite3.DatabaseError, UnicodeDecodeError) as e:
                    print("rescue:", name, e, flush=True)
                    room(e)
                finally:
                    if a:
                        a.close()
        orphans(b)
        b.execute("insert into fts(text, msg, chat) select text, id, chat from messages")
        b.commit()
    except sqlite3.DatabaseError as e:
        print("rescue:", e, flush=True)
        room(e)
    finally:
        b.close()
    got = count(work / "saved.db")
    return got if got and got[0] else None


BACK = """VOSA put these files aside because vosa.db here is damaged. copy.zip or before-update.db, if there is one, is a good copy from some days before.
To go back to one of them: close VOSA. In the folder data (one above this one) move every file whose name begins with vosa.db to another place. Open copy.zip and drag the vosa.db in it into the folder data, or copy before-update.db there and call it vosa.db. Open VOSA.
When you do not miss anything, you can delete this folder.
"""


def take(what, work):
    """Go on with one of: saved, copy, old, empty. The new file is complete before the damaged one is put aside."""
    new = work / "new.db"
    work.mkdir(parents=True, exist_ok=True)
    new.unlink(missing_ok=True)
    if what == "empty":  # also a file, else it would be missing again at the next start
        c = sqlite3.connect(new)
        c.executescript(SCHEMA)
        c.close()
    elif what == "copy":
        try:
            with zipfile.ZipFile(COPY) as z, z.open("vosa.db") as a, open(new, "wb") as b:
                shutil.copyfileobj(a, b, 2**20)
        except (zipfile.BadZipFile, zlib.error, EOFError, KeyError) as e:
            raise OSError(f"the copy cannot be read: {e}") from e
    else:
        shutil.copyfile({"saved": work / "saved.db", "old": OLD}[what], new)
    with open(new, "r+b") as f:
        os.fsync(f.fileno())
    aside = DATA / time.strftime("damaged-%Y-%m-%d-%H%M%S")
    aside.mkdir()
    moved = []
    try:
        for p in list(DATA.glob("vosa.db*")):
            p.replace(aside / p.name)
            moved.append(p)
        new.replace(DB)
    except OSError:
        for p in moved:
            (aside / p.name).replace(p)
        raise
    with contextlib.suppress(OSError):
        for p in (COPY, OLD) if what in ("saved", "empty") else ():  # else the next copy, made from much less, would take its place
            if p.exists():
                p.replace(aside / p.name)
        (aside / "how to go back.txt").write_text(BACK, "utf8")
    shutil.rmtree(work, ignore_errors=True)
    MARK.unlink(missing_ok=True)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>VOSA</title><style>
body{margin:0;background:#0D0D0D;color:#EDEDED;font:15px/1.6 "Segoe UI Variable Text","Segoe UI",sans-serif}
header{height:44px;app-region:drag;display:flex;justify-content:flex-end}header button{app-region:no-drag;width:46px;border:0;border-radius:0;background:none;color:#8C8C8C;font-size:16px;padding:0}
main{max-width:620px;margin:8vh auto 40px;padding:0 24px}h1{font-size:24px;color:#fff;margin:0 0 12px}p{margin:0 0 14px;color:#B3B3B3}
.o{border:1px solid #333;border-radius:12px;padding:14px 16px;margin:12px 0;display:flex;gap:16px;align-items:center}.o div{flex:1}.o b{color:#fff;display:block}.o span{color:#B3B3B3;font-size:14px}
button{border:0;border-radius:8px;padding:9px 16px;background:#242424;color:#fff;font:600 14px "Segoe UI",sans-serif;cursor:pointer}button.main{background:#FFE01A;color:#0D0D0D}button:disabled{opacity:.5}
button:focus-visible{outline:2px solid #FFE01A;outline-offset:2px}small{color:#8C8C8C;font-size:13px;overflow-wrap:anywhere}#e{color:#FF6B61}</style></head>
<body><header id="h"></header><main id="m"><h1>One moment</h1></main><script src="/rescue.js"></script></body></html>"""

SCRIPT = """const m = document.getElementById('m'), E = (t, x, ...k) => { const e = document.createElement(t); if (x) e.textContent = x; e.append(...k); return e; };
if (window.chrome?.webview) { const b = E('button', '\\u2715'); b.ariaLabel = 'Close'; b.onclick = () => chrome.webview.postMessage('close'); document.getElementById('h').append(b); }
let shown = '';
const take = async what => { document.querySelectorAll('.o button').forEach(b => b.disabled = true); const r = await fetch('/rescue', { method: 'POST', body: what }); if (!r.ok) { document.getElementById('e').textContent = await r.text(); document.querySelectorAll('.o button').forEach(b => b.disabled = false); } };
const tick = async () => {
  let r; try { r = await fetch('/rescue'); } catch { return; }
  if (r.status === 404) return location.replace('/');
  if (!r.ok) return;
  const t = await r.text(); if (t === shown) return; shown = t; const d = JSON.parse(t);
  m.replaceChildren(E('h1', d.title), ...d.text.map(x => E('p', x)), ...d.ways.map((w, i) => { const b = E('button', w.label), o = E('div', '', E('div', '', E('b', w.name), E('span', w.text)), b); o.className = 'o'; b.className = i ? '' : 'main'; b.dataset.way = w.id; b.onclick = () => take(w.id); return o; }), E('p', '', E('small', d.small)), Object.assign(E('p'), { id: 'e' }));
};
tick(); setInterval(tick, 1000);"""


def many(n):
    return f"{n[0]:,} {'chat' if n[0] == 1 else 'chats'} with {n[1]:,} {'message' if n[1] == 1 else 'messages'}"


class Rescue:
    def __init__(self, port, token, trouble):
        self.port, self.token, self.trouble, self.work = port, token, trouble, DATA / "rescue"
        self.saved, self.copies = None, []
        self.read, self.busy, self.tight, self.seen = False, False, False, 0.0
        self.over = asyncio.Event()

    def shown(self):
        kind, why = self.trouble
        d = {"title": "VOSA has to wait", "text": [why], "ways": [], "small": f"The file is {DB}."}
        if kind == "busy":
            return d
        gone = why == "it is gone"
        d["title"] = f"The file with your chats is {'gone' if gone else 'damaged'}"
        d["text"] = [("Something moved or deleted it, perhaps an antivirus. " if gone else "This happens when an SSD is pulled out or the power goes while something is written. ") + "Your files in Output, your projects and your models are not touched by it."]
        if not self.read:
            d["text"].append("VOSA is looking for what can be saved. This can take a few minutes.")
            return d
        if self.tight:
            d["text"].append("There is too little room on the SSD to see what can be saved from it. Make some room, close VOSA and open it again.")
        d["text"].append("Choose how to go on." + " Whatever you choose, the damaged file is kept." * (not gone))
        if self.saved:
            d["ways"].append({"id": "saved", "name": "What can still be read", "text": f"{many(self.saved)}, with your settings and notes.", "label": "Save it"})
        for way, t, n in self.copies:
            day = time.localtime(t)
            d["ways"].append({"id": way, "name": f"The copy of {day.tm_mday} {time.strftime('%B %Y, %H:%M', day)}", "text": f"{many(n)}. VOSA made it by itself; what is newer is not in it.", "label": "Take the copy"})
        d["ways"].append({"id": "empty", "name": "Begin with no chats", "text": "Also without your settings and notes.", "label": "Begin new"})
        d["small"] = f"{DB} ({why})." + " It will be moved to a folder damaged-... beside it." * (not gone)
        return d

    @web.middleware
    async def gate(self, req, handler):
        if req.host.split(":")[0] not in ("127.0.0.1", "localhost"):
            return web.Response(status=403)
        if req.path not in ("/open", "/ui/enter.html", "/ui/enter.js"):
            origin = req.headers.get("Origin")
            if not secrets.compare_digest((req.cookies.get("vosa") or req.headers.get("X-Vosa", "")).encode(), self.token.encode()) or origin and origin not in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
                return web.Response(status=403, text="Open VOSA with VOSA.exe.")
        r = await handler(req)
        r.headers["Cache-Control"] = "no-store"
        r.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'"
        return r

    async def open(self, req):
        if not secrets.compare_digest(str((await req.post()).get("token", "")).encode(), self.token.encode()):
            return web.Response(status=403)
        r = web.Response(status=303, headers={"Location": "/"})
        r.set_cookie("vosa", self.token, httponly=True, samesite="Strict")
        return r

    async def get(self, req):
        self.seen = time.time()
        return web.json_response(self.shown())

    async def post(self, req):
        what = await req.text()
        if self.busy or self.trouble[0] != "damaged" or what not in [w["id"] for w in self.shown()["ways"]]:
            return web.Response(status=400, text="This is not possible now.")
        self.busy = True
        try:
            if await asyncio.to_thread(look):  # else it is in order by now, for example because a scan gave it back
                await asyncio.to_thread(take, what, self.work)
        except OSError as e:
            return web.Response(status=400, text=f"That did not work, and nothing was changed: {e.strerror or e}. Is the SSD full, or does another program use the file?")
        finally:
            self.busy = False
        self.over.set()
        return web.json_response({})

    async def salvage(self):
        try:
            self.saved = await asyncio.to_thread(save, self.work)
        except OSError as e:  # no room for a copy
            print("rescue:", e, flush=True)
            self.tight = True
        except Exception as e:  # whatever is in the file: the other ways must be offered
            print("rescue:", repr(e), flush=True)
        for way, p in (("copy", COPY), ("old", OLD)):
            if n := await asyncio.to_thread(count, p):
                self.copies.append((way, p.stat().st_mtime, n))
        self.read = True

    async def run(self, ready):
        app = web.Application(middlewares=[self.gate])
        page = lambda text, kind: lambda r: asyncio.sleep(0, web.Response(text=text, content_type=kind))
        ui = Path(__file__).parent.parent / "ui"
        app.router.add_get("/", page(PAGE, "text/html"))
        app.router.add_get("/rescue.js", page(SCRIPT, "text/javascript"))
        for n in ("enter.html", "enter.js"):
            app.router.add_get(f"/ui/{n}", lambda r, n=n: asyncio.sleep(0, web.FileResponse(ui / n)))
        app.router.add_post("/open", self.open)
        app.router.add_get("/rescue", self.get)
        app.router.add_post("/rescue", self.post)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", self.port, shutdown_timeout=1).start()
        if ready:
            print(f"READY {self.port}", flush=True)
        job = None
        while not self.over.is_set():
            if self.trouble[0] == "damaged":
                job = job or asyncio.create_task(self.salvage())
            else:
                now = await asyncio.to_thread(look)
                if not now:
                    break
                self.trouble = now
            if os.environ.get("VOSA_LAST_WINDOW") and self.seen and time.time() - self.seen > 10:  # the Edge window was closed
                os._exit(0)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.over.wait(), 2)
        await asyncio.sleep(0.2)  # the answer to the click goes out first
        await runner.cleanup()


def open_up(port, token, ready):
    """Returns when the file with the chats can be used."""
    while trouble := look():
        print("rescue:", *trouble, flush=True)
        asyncio.run(Rescue(port, token, trouble).run(ready))
