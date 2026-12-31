"""Go back to an earlier message: the files, the chat or both. Before each first change of an answer the old file is kept."""
import os
import time
import uuid
from pathlib import Path

from aiohttp import web

import readers

BIG = 20_000_000
AGAIN = {"node_modules", "__pycache__", ".venv", "venv", ".next"}  # thousands of files that one command makes again
SCHEMA = """create table if not exists snaps(id text primary key, chat text, message text, path text, before blob, kept integer, created real);
create index if not exists s_chat on snaps(chat, message);"""


class Rewind:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.lock:
            self.db.c.executescript(SCHEMA)

    def snap(self, chat, mid, path, before=None, missing=False):
        """Keep how this file was before the answer touched it. Only the first time in an answer counts."""
        path = str(path)
        if before is None and not missing and os.path.isdir(path):
            for d, dirs, files in os.walk(path):
                for x in [x for x in dirs if x in AGAIN]:
                    dirs.remove(x)
                    self._keep(chat, mid, os.path.join(d, x), None, 0)
                for f in files:
                    self.snap(chat, mid, os.path.join(d, f))
            return
        if self.db.one("select id from snaps where chat=? and message=? and path=?", chat, mid, path):
            return
        kept = 1
        if before is None and not missing and os.path.isfile(path):
            kept = int(os.path.getsize(path) <= BIG)
            before = Path(path).read_bytes() if kept else None
        self._keep(chat, mid, path, before, kept)

    def _keep(self, chat, mid, path, before, kept):
        if not self.db.one("select id from snaps where chat=? and message=? and path=?", chat, mid, path):
            self.db.x("insert into snaps values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], chat, mid, path, before, kept, time.time())

    def lost(self, chat, mid, path):
        """A command changed this file, and how it was before is not known. Going back says so instead of keeping silent."""
        self._keep(chat, mid, str(path), None, 0)

    def bytes_of(self, c, text):
        """The exact bytes of a changed file from before the answer, when they say this text; None when they are not known."""
        r = self.db.one("select before from snaps where chat=? and message=? and path=? and kept=1", c["chat"], c["turn"], c["path"])
        try:
            return r["before"] if r and r["before"] is not None and readers.of_bytes(Path(c["path"]).suffix, r["before"]) == text else None
        except Exception:
            return None

    def back(self, chat, seq):
        """Path -> how it was before the message with this number: (bytes or None, kept)."""
        rows = self.db.q("select s.path, s.before, s.kept, m.seq from snaps s join messages m on m.id=s.message where s.chat=? and m.seq>=? order by m.seq, s.created", chat, seq)
        out = {}
        for r in rows:
            out.setdefault(r["path"], (r["before"], r["kept"]))
        return out

    async def get(self, req):
        """What going back to this message would change."""
        chat, files = req.query["chat"], []
        last = {c["path"]: c["before"] if c["status"] == "rejected" else c["after"] for c in self.db.q("select path, before, after, status from changes where chat=? order by created", chat)}
        for p, (before, kept) in self.back(chat, int(req.query["seq"])).items():
            now = Path(p).read_bytes() if os.path.isfile(p) else None
            if now == before and kept:
                continue
            hand = False
            if p in last:
                try:
                    hand = (readers.as_text(p) if now is not None else None) != last[p]
                except ValueError:
                    pass
            files.append({"path": p, "do": "cannot" if not kept else "remove" if before is None else "bring back" if now is None else "restore", "hand": hand})
        return web.json_response({"files": files})

    async def post(self, req):
        d = await req.json()
        chat = self.app.there(d["chat"])
        if chat["id"] in self.app.agent.tasks:
            raise ValueError("This chat is still working. Stop it first.")
        if d["do"] == "undo":
            return web.json_response(await self.restore(chat, {u["path"]: (bytes.fromhex(u["hex"]) if u["hex"] is not None else None, 1) for u in self.db.get("rewind.undo") or []}))
        seq, out = int(d["seq"]), {"files": [], "failed": [], "branch": None, "text": "", "attached": []}
        if d["do"] in ("files", "both"):
            out.update(await self.restore(chat, self.back(chat["id"], seq), keep=True))
        if d["do"] in ("chat", "both"):
            if chat["id"] in self.app.agent.tasks:  # putting many files back takes a moment
                raise ValueError("A new message was sent here meanwhile, so the chat stays as it is." + (" The files are back." if out["files"] else ""))
            chat = self.app.there(chat["id"])
            out["branch"] = self.cut(chat, seq, d["do"] == "chat")
            out["text"], out["attached"] = self.said
            self.app.emit("rewound", {"chat": chat["id"]})  # another window may show the messages that are gone
        self.db.record("rewind", do=d["do"], files=len(out["files"]))
        return web.json_response(out)

    async def restore(self, chat, want, keep=False):
        done, failed, undo = [], [], []
        for p, (before, kept) in want.items():
            now = Path(p).read_bytes() if os.path.isfile(p) else None
            if not kept or now is not None and len(now) > BIG:
                failed.append(p)
                continue
            if now == before:
                continue
            r = await (self.app.sandbox.call("delete", path=p) if before is None else self.app.sandbox.call("write", path=p, hex=before.hex()))
            if not r["ok"]:
                failed.append(p)
                continue
            done.append(p)
            undo.append({"path": p, "hex": None if now is None else now.hex()})
            for c in self.db.q("select * from changes where chat=? and path=? and status='open'", chat["id"], p):  # the review follows
                try:
                    text = readers.as_text(p) if before is not None else None
                except ValueError:
                    text = None
                if text == c["before"]:
                    self.db.x("delete from changes where id=?", c["id"])
                else:
                    self.db.x("update changes set after=? where id=?", text, c["id"])
        if keep:
            self.db.set("rewind.undo", undo)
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
        x = chat["extra"]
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
