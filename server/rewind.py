"""Go back to an earlier message: the files, the chat or both. Before each first change of an answer the old file is kept."""
import asyncio
import json
import os
import time
import uuid
from pathlib import Path

from aiohttp import web

import readers

BIG, MOST = 20_000_000, 1_000_000_000  # bytes of one file, and of one deleted folder, that are kept
AGAIN = {"node_modules", "__pycache__", ".venv", "venv", ".next"}  # thousands of files that one command makes again
SCHEMA = """create table if not exists snaps(id text primary key, chat text, message text, path text, before blob, kept integer, created real);
drop index if exists s_chat;
create index if not exists s_file on snaps(chat, message, path);
create index if not exists s_path on snaps(path);
create table if not exists undos(chat text, kind text, path text, was blob, now blob, rows text, created real);
create table if not exists byhand(path text primary key, created real);"""


class Rewind:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.lock:
            self.db.c.executescript(SCHEMA)
        self.db.x("delete from settings where key='rewind.undo'")  # one place for all chats, from before 1 January 2027: the undo of one chat could change the files of another

    def forever(self, path):
        """What of a file or folder would be gone for good when it is deleted, in words, or nothing. What one command makes again does not count."""
        lost, size, left = 0, 0, MOST
        for d, dirs, files in os.walk(path) if os.path.isdir(path) else [(os.path.dirname(path), [], [os.path.basename(path)])]:
            if os.path.basename(path) in AGAIN:
                break
            dirs[:] = [x for x in dirs if x not in AGAIN and not os.path.isjunction(os.path.join(d, x))]
            for f in files:
                try:
                    n = os.path.getsize(os.path.join(d, f))
                except OSError:
                    continue
                if n > min(BIG, left):
                    lost, size = lost + 1, size + n
                else:
                    left -= n
        return f"{f'{lost:,} files are' if lost > 1 else 'One file in it is' if os.path.isdir(path) else 'It is'} too big to be kept ({size / 1e6:,.0f} MB), so going back could not bring {'it' if lost == 1 else 'them'} back." if lost else ""

    def by_hand(self, path):
        """The user, or a program that is not of this chat, changed this file: going back would take that away too, so the list says it."""
        self.db.x("insert or replace into byhand values(?,?)", str(path), time.time())

    def snap(self, chat, mid, path, before=None, missing=False, at=None):
        """Keep how this file was before the answer touched it. Only the first time in an answer counts. at: the moment from which these bytes are, when it is not now."""
        path = str(path)
        if before is None and not missing and os.path.isdir(path):
            return self._folder(chat, mid, path)
        if self.db.one("select id from snaps where chat=? and message=? and path=?", chat, mid, path):
            return
        kept = 1
        if before is None and not missing and os.path.isfile(path):
            kept = int(os.path.getsize(path) <= BIG)
            before = Path(path).read_bytes() if kept else None
        self._keep(chat, mid, path, before, kept, at)

    def _folder(self, chat, mid, path):
        """All files of a folder that is about to be deleted. Many at once: one by one, a few thousand files took minutes."""
        have, rows, size, left = {r["path"] for r in self.db.q("select path from snaps where chat=? and message=?", chat, mid)}, [], 0, MOST

        def add(p, before, kept):
            if p not in have:
                rows.append((uuid.uuid4().hex[:12], chat, mid, p, before, kept, time.time()))

        def write():
            with self.db.all_or_nothing():
                self.db.c.executemany("insert into snaps values(?,?,?,?,?,?,?)", rows)
            rows.clear()
        if os.path.basename(path) in AGAIN:
            add(path, None, 0)
        else:
            for d, dirs, files in os.walk(path):
                for x in [x for x in dirs if x in AGAIN]:
                    dirs.remove(x)
                    add(os.path.join(d, x), None, 0)
                dirs[:] = [x for x in dirs if not os.path.isjunction(os.path.join(d, x))]  # what a link leads to is not deleted
                for f in files:
                    p = os.path.join(d, f)
                    if os.path.islink(p):
                        continue
                    n = os.path.getsize(p)
                    kept = n <= min(BIG, left)
                    add(p, Path(p).read_bytes() if kept else None, int(kept))
                    left -= n if kept else 0
                    size += n if kept else 0
                    if len(rows) >= 500 or size > 50_000_000:
                        write()
                        size = 0
        write()

    def _keep(self, chat, mid, path, before, kept, at=None):
        if not self.db.one("select id from snaps where chat=? and message=? and path=?", chat, mid, path):
            self.db.x("insert into snaps values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], chat, mid, path, before, kept, at or time.time())

    def lost(self, chat, mid, path):
        """A command changed this file, and how it was before is not known. Going back says so instead of keeping silent."""
        self._keep(chat, mid, str(path), None, 0)

    def bytes_of(self, c, text):
        """The exact bytes of a changed file from before the answer, when they say this text; None when they are not known."""
        for r in self.db.q("select id from snaps where path=? and kept=1 and before is not null order by chat=? desc, message=? desc limit 50", c["path"], c["chat"], c["turn"]):  # after going back in the chat only a copy of the chat may have them
            before = self.db.one("select before from snaps where id=?", r["id"])["before"]
            try:
                if readers.of_bytes(Path(c["path"]).suffix, before) == text:
                    return before
            except Exception:
                pass
        return None

    def back(self, chat, seq):
        """Path -> how it was before the message with this number: (bytes or None, kept)."""
        rows = self.db.q("select s.path, s.before, s.kept, s.created, m.seq from snaps s join messages m on m.id=s.message where s.chat=? and m.seq>=? order by m.seq, s.created", chat, seq)
        out, seen = {}, set()
        for r in rows:
            if (p := os.path.normcase(r["path"])) not in seen:  # readme.md and, after it got a new name, README.md are one file: its oldest bytes count
                seen.add(p)
                out[r["path"]] = r["before"], r["kept"], r["created"]
        return out

    async def get(self, req):
        """What going back to this message would change."""
        chat = req.query["chat"]
        if "seq" not in req.query:  # is there something to undo?
            r = self.db.one("select count(*) n, max(created) t from undos where chat=? and kind='back'", chat)
            return web.json_response({"files": r["n"], "at": r["t"]})
        await self.app.agent.recovered()
        return web.json_response({"files": await asyncio.to_thread(self.would, chat, int(req.query["seq"])), "beside": chat in self.app.agent.beside})

    def would(self, chat, seq):
        files = []
        hands = {r["path"]: r["created"] for r in self.db.q("select * from byhand")}
        last = {c["path"]: c["before"] if c["status"] == "rejected" else c["after"] for c in self.db.q("select path, before, after, status from changes where chat=? order by created", chat)}
        for p, (before, kept, first) in self.back(chat, seq).items():
            try:
                now = Path(p).read_bytes() if os.path.isfile(p) else None
            except OSError:  # another program keeps it for itself
                files.append({"path": p, "do": "held", "hand": False})
                continue
            if now == before and kept:
                continue
            hand = hands.get(p, 0) > first
            if p in last and not hand:
                try:
                    hand = (readers.as_text(p) if now is not None else None) != last[p]
                except ValueError:
                    pass
            files.append({"path": p, "do": "cannot" if not kept else "remove" if before is None else "bring back" if now is None else "restore", "hand": hand})
        return files

    async def post(self, req):
        d = await req.json()
        chat = self.app.there(d["chat"])
        if chat["id"] in self.app.agent.tasks:
            raise ValueError("This chat is still working. Stop it first.")
        await self.app.agent.recovered()
        if d["do"] == "undo":
            return web.json_response(await self.undo(chat, "reject" if d.get("kind") == "reject" else "back"))
        if d["do"] == "forget":
            self.db.x("delete from undos where chat=? and kind='back'", chat["id"])
            return web.json_response({})
        seq, out = int(d["seq"]), {"files": [], "failed": [], "branch": None, "text": "", "attached": []}
        if d["do"] in ("files", "both"):
            out.update(await self.restore(chat, self.back(chat["id"], seq)))
        if d["do"] in ("chat", "both"):
            if chat["id"] in self.app.agent.tasks:  # putting many files back takes a moment
                raise ValueError("A new message was sent here meanwhile, so the chat stays as it is." + (" The files are back." if out["files"] else ""))
            chat = self.app.there(chat["id"])
            out["branch"] = self.cut(chat, seq, d["do"] == "chat")
            out["text"], out["attached"] = self.said
            self.app.emit("rewound", {"chat": chat["id"]})  # another window may show the messages that are gone
        self.db.record("rewind", do=d["do"], files=len(out["files"]))
        return web.json_response(out)

    def remember(self, chat, kind, path, was, now):
        """For Undo: how the file was, what it became, and what the review said about it."""
        rows = self.db.q("select * from changes where chat=? and path=? and status='open'", chat, path)
        self.db.x("insert into undos values(?,?,?,?,?,?,?)", chat, kind, path, was, now, json.dumps(rows), time.time())

    async def undo(self, chat, kind):
        """Take back the last going back, or the last Reject. A file that was changed since stays as it is."""
        done, failed, changed = [], [], []
        end = self.db.one("select id from messages where chat=? and role='assistant' order by seq desc", chat["id"])
        for u in self.db.q("select rowid, * from undos where chat=? and kind=? order by was is not null, rowid", chat["id"], kind):  # what has to go goes first, as in restore()
            p = u["path"]
            try:
                now = Path(p).read_bytes() if os.path.isfile(p) else None
            except OSError:
                failed.append(p)
                continue
            if now != u["was"]:
                if now != u["now"]:
                    changed.append(p)
                    continue
                r = await (self.app.sandbox.call("delete", path=p) if u["was"] is None else self.app.sandbox.call("write", path=p, hex=u["was"].hex()))
                if not r["ok"]:
                    failed.append(p)
                    continue
            done.append(p)
            for c in json.loads(u["rows"]):
                self.db.x("delete from changes where chat=? and path=? and status='open'", chat["id"], p)
                self.db.x("insert or replace into changes values(?,?,?,?,?,?,?,?)", *(c[k] for k in ("id", "chat", "path", "before", "after", "created", "status", "turn")))
            if kind == "back" and end and not self.db.one("select 1 from snaps where chat=? and path=? and kept=1 and before is ?", chat["id"], p, u["now"]):
                self._keep(chat["id"], end["id"], p, u["now"], 1)  # the answer that changed it went with the chat: going back further must still undo it
            self.db.x("delete from undos where rowid=?", u["rowid"])
        if not failed:
            self.db.x("delete from undos where chat=? and kind=?", chat["id"], kind)
        self.app.emit("changes", {"chat": chat["id"]})
        return {"files": done, "failed": failed, "changed": changed}

    async def restore(self, chat, want):
        done, failed, fresh = [], [], False
        end = self.db.one("select id from messages where chat=? and role='assistant' order by seq desc", chat["id"])
        for p, (before, kept, _) in sorted(want.items(), key=lambda x: x[1][0] is not None or not x[1][1]):  # what has to go goes first: after a rename from a.txt to A.txt both names are the same file on Windows, and it was gone
            try:
                now = Path(p).read_bytes() if os.path.isfile(p) else None
            except OSError:  # another program keeps it for itself; the other files go back all the same
                failed.append(p)
                continue
            if not kept or now is not None and len(now) > BIG:
                failed.append(p)
                continue
            if now != before:
                if not fresh:  # only now: going back once more to the same place changes nothing and must not cost the Undo
                    fresh = True
                    self.db.x("delete from undos where chat=? and kind='back'", chat["id"])
                self.remember(chat["id"], "back", p, now, before)  # first: VOSA may be closed in the middle
                r = await (self.app.sandbox.call("delete", path=p) if before is None else self.app.sandbox.call("write", path=p, hex=before.hex()))
                if not r["ok"]:
                    self.db.x("delete from undos where chat=? and kind='back' and path=?", chat["id"], p)
                    failed.append(p)
                    continue
                done.append(p)
                if end:
                    self._keep(chat["id"], end["id"], p, now, 1)  # it was too far back: going to a later message now must bring this file again
            for c in self.db.q("select * from changes where chat=? and path=? and status='open'", chat["id"], p):  # the review follows
                try:
                    text = readers.as_text(p) if before is not None else None
                except ValueError:
                    text = None
                if text == c["before"]:
                    self.db.x("delete from changes where id=?", c["id"])
                else:
                    self.db.x("update changes set after=? where id=?", text, c["id"])
        self.app.emit("changes", {"chat": chat["id"]})
        return {"files": done, "failed": failed}

    def follow(self, chat, new):
        """The copy of a chat can go back as far as the chat itself."""
        for a, b in zip(self.db.messages(chat), self.db.messages(new)):
            self.db.x("insert into snaps select lower(hex(randomblob(6))), ?, ?, path, before, kept, created from snaps where message=?", new, b["id"], a["id"])

    def cut(self, chat, seq, stay=False):
        """The chat as it was before this message. What came after stays in a copy. stay: the files stay as they are now."""
        rows = self.db.messages(chat["id"])
        self.said = next(((m["text"], [b for b in m["blocks"] if b["type"] == "file"]) for m in rows if m["seq"] == seq), ("", []))
        old = self.db.branch(chat["id"], rows[-1]["seq"])
        self.follow(chat["id"], old["id"])
        self.db.set_chat(old["id"], title=(chat["title"] or "Chat") + " (before going back)")
        last = next((m["id"] for m in reversed(rows) if m["seq"] < seq and m["role"] == "assistant"), None)
        for m in rows if stay and last else ():  # those answers are gone from here, their changes are not: going back further must still undo them
            if m["seq"] >= seq:
                self.db.x("insert into snaps select lower(hex(randomblob(6))), chat, ?, path, before, kept, created from snaps s where message=? and not exists "
                          "(select 1 from snaps where message=? and path=s.path)", last, m["id"], last)
        for m in rows:
            if m["seq"] >= seq:
                self.db.x("delete from fts where msg=?", m["id"])
                self.db.x("delete from messages where id=?", m["id"])
                self.db.x("delete from snaps where message=?", m["id"])
        self.app.models.void(chat["id"])
        x = chat["extra"]
        if x.get("plain", 0) >= seq:  # the numbers are used again: the thoughts of the new answers stay
            x = {**x, "plain": seq - 1}
        if x.get("compact_seq", 0) >= seq:  # the summary knows things that are gone now
            x = {k: v for k, v in x.items() if k not in ("compact_seq", "summary")}
        self.db.set_chat(chat["id"], extra={**x, "used": 0})
        for c in (old["id"], chat["id"]):
            self.app.emit("chat", self.db.chat(c))
        return old["id"]


def install(app):
    r = app.agent.rewind = Rewind(app)
    app.web.router.add_get("/api/rewind", r.get)
    app.web.router.add_post("/api/rewind", r.post)
