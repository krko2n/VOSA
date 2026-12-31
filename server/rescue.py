"""Before VOSA opens: can the file with the chats be used? If not, the window says what is wrong and offers the ways on. Nothing is chosen
by itself, and the damaged file is always kept. A file that is only busy, or an SSD that is full, is waited for."""
import asyncio
import contextlib
import json
import os
import secrets
import shutil
import sqlite3
import time
from pathlib import Path

from aiohttp import web

from db import SCHEMA
from paths import DATA

DB, COPY, MARK = DATA / "vosa.db", DATA / "before-update.db", DATA / "damaged-seen"  # MARK: damage was met while VOSA was running
QUICK = 200 * 2**20  # a file up to this size is read through at every start, which takes well under a second
JSON = {"messages": {"blocks": "[]", "llm": "[]", "meta": "{}"}, "chats": {"extra": "{}"}}


def broken(e):
    return "malformed" in str(e) or "not a database" in str(e) or "decode to UTF-8" in str(e)


def met(e):
    """Damage turned up while VOSA runs: the next start reads the whole file and offers what can be saved."""
    with contextlib.suppress(OSError):
        MARK.touch()


def look():
    """None when all is well, else (what is wrong: busy or damaged, in words)."""
    if not DB.exists() and (DATA / "rescue/new.db").exists():  # VOSA was ended between the two steps of take
        (DATA / "rescue/new.db").replace(DB)
    if DB.exists() and not DB.stat().st_size and COPY.exists():
        return "damaged", "it is empty"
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
            if MARK.exists():  # damage inside a text is only seen by reading it
                for t in ("chats", "messages", "changes", "memory", "settings", "projects"):
                    for _ in c.execute(f"select * from {t}"):
                        pass
    except sqlite3.DatabaseError as e:
        if broken(e):
            return "damaged", str(e)
        s = str(e)
        return "busy", ("The SSD is full. Make some room, and VOSA goes on by itself." if "full" in s or shutil.disk_usage(DATA).free < 2**22 else
                        "Another program is using the file with your chats, for example a backup, a virus scan or a second VOSA. VOSA goes on by itself as soon as it is free." if "locked" in s else
                        "The SSD is write-protected, or VOSA may not write in its folder." if "readonly" in s else f"The file with your chats cannot be opened: {s}.")
    finally:
        if c:
            c.close()
    with contextlib.suppress(OSError):
        MARK.unlink(missing_ok=True)


def count(p):
    """(chats, messages) of a file that is in order, else None."""
    if p.exists() and p.stat().st_size:
        with contextlib.suppress(sqlite3.DatabaseError):
            c = sqlite3.connect(f"file:{p.as_posix()}?immutable=1", uri=True)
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
        except sqlite3.DatabaseError:
            holes += 1

        def reach(gap):
            try:
                return c.execute(f'select rowid, * from "{table}" where rowid>? order by rowid limit 1', (max(last, 0) + gap,)).fetchone() is not None
            except sqlite3.DatabaseError:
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
    """A row whose lists and settings can be read, else with empty ones in their place."""
    r = list(r)
    for k, empty in JSON.get(table, {}).items():
        i = names.index(k)
        try:
            json.loads(r[i] or empty)
        except ValueError:
            r[i] = json.dumps([{"id": "saved", "type": "text", "text": r[names.index("text")] or ""}]) if k == "blocks" else empty
    return r


def save(work):
    """What can still be read of the damaged file, in a new one. Works on a copy, because only looking into a damaged file can change it. Returns (chats, messages) or None."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    for p in DATA.glob("vosa.db*"):
        shutil.copy2(p, work / p.name)
    with open(work / DB.name, "r+b") as f:  # a file whose end is missing is not opened at all: with empty pages in its place the rest can be read
        head = f.read(100)
        size = int.from_bytes(head[16:18]) * int.from_bytes(head[28:32])
        if head[:6] == b"SQLite" and f.seek(0, 2) < size < 2**38:
            f.truncate(size)
    a, b = sqlite3.connect(work / DB.name), sqlite3.connect(work / "saved.db")
    try:
        a.text_factory = lambda x: x.decode("utf8", "replace")
        b.executescript(SCHEMA)
        for name, sql in a.execute("select name, sql from sqlite_master where type='table' and name not like 'fts%' and name not like 'sqlite%'").fetchall():
            with contextlib.suppress(sqlite3.OperationalError):  # the tables of SCHEMA are there already
                b.execute(sql)
            try:
                names = [x[1] for x in a.execute(f'pragma table_info("{name}")')]
                into = f'insert or ignore into "{name}"({",".join(names)}) values({",".join("?" * len(names))})'
                for r in rows(a, name):
                    b.execute(into, whole(name, names, r))
            except sqlite3.DatabaseError as e:
                print("rescue:", name, e, flush=True)
        b.execute("insert into fts(text, msg, chat) select text, id, chat from messages")
        b.commit()
    except sqlite3.DatabaseError as e:  # not even its list of tables
        print("rescue:", e, flush=True)
    finally:
        a.close()
        b.close()
    got = count(work / "saved.db")
    return got if got and got[0] else None


def take(what, work):
    """Go on with one of: saved, copy, empty. The new file is complete before the damaged one is put aside."""
    new = work / "new.db"
    work.mkdir(parents=True, exist_ok=True)
    new.unlink(missing_ok=True)
    if what in ("saved", "copy"):
        shutil.copyfile(work / "saved.db" if what == "saved" else COPY, new)
    aside = DATA / time.strftime("damaged-%Y-%m-%d-%H%M%S")
    aside.mkdir()
    moved = []
    try:
        for p in list(DATA.glob("vosa.db*")):
            p.replace(aside / p.name)
            moved.append(p)
        if what != "empty":
            new.replace(DB)
    except OSError:
        for p in moved:
            (aside / p.name).replace(p)
        raise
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
        self.saved = self.copy = None
        self.read, self.busy, self.tight, self.seen = False, False, False, 0.0
        self.over = asyncio.Event()

    def shown(self):
        kind, why = self.trouble
        d = {"title": "VOSA has to wait", "text": [why], "ways": [], "small": f"The file is {DB}."}
        if kind == "busy":
            return d
        d["title"] = "The file with your chats is damaged"
        d["text"] = ["This happens when an SSD is pulled out or the power goes while something is written. Your files in Output, your projects and your models are not touched by it."]
        if not self.read:
            d["text"].append("VOSA is looking for what can be saved. This can take a few minutes.")
            return d
        if self.tight:
            d["text"].append("There is too little room on the SSD to see what can be saved from it. Make some room, close VOSA and open it again.")
        d["text"].append("Choose how to go on. Whatever you choose, the damaged file is kept.")
        if self.saved:
            d["ways"].append({"id": "saved", "name": "What can still be read", "text": f"{many(self.saved)}, with your settings and notes.", "label": "Save it"})
        if self.copy:
            day = time.localtime(COPY.stat().st_mtime)
            d["ways"].append({"id": "copy", "name": f"The copy of {day.tm_mday} {time.strftime('%B %Y, %H:%M', day)}", "text": f"{many(self.copy)}. VOSA made it before an update; what is newer is not in it.", "label": "Take the copy"})
        d["ways"].append({"id": "empty", "name": "Begin with no chats", "text": "Also without your settings and notes.", "label": "Begin new"})
        d["small"] = f"{DB} ({why}). It will be moved to a folder damaged-... beside it."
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
        self.copy = await asyncio.to_thread(count, COPY)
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
