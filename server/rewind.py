"""Go back to an earlier message: the files, the chat or both. Before each first change of an answer the old file is kept."""
import os
import time
import uuid
from pathlib import Path

from aiohttp import web

import readers

BIG = 20_000_000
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
        if self.db.one("select id from snaps where chat=? and message=? and path=?", chat, mid, path):
            return
        kept = 1
        if before is None and not missing:
            if os.path.isdir(path):
                for d, _, files in os.walk(path):
                    for f in files:
                        self.snap(chat, mid, os.path.join(d, f))
                return
            if os.path.isfile(path):
                kept = int(os.path.getsize(path) <= BIG)
                before = Path(path).read_bytes() if kept else None
        self.db.x("insert into snaps values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], chat, mid, path, before, kept, time.time())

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
        last = {c["path"]: c["after"] for c in self.db.q("select path, after from changes where chat=? and status='open' order by created", chat)}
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
        chat = self.db.chat(d["chat"])
        if chat["id"] in self.app.agent.tasks:
            raise ValueError("This chat is still working. Stop it first.")
        if d["do"] == "undo":
            return web.json_response(await self.restore(chat, {u["path"]: (bytes.fromhex(u["hex"]) if u["hex"] is not None else None, 1) for u in self.db.get("rewind.undo") or []}))
        seq, out = int(d["seq"]), {"files": [], "failed": [], "branch": None, "text": ""}
        if d["do"] in ("files", "both"):
            out.update(await self.restore(chat, self.back(chat["id"], seq), keep=True))
        if d["do"] in ("chat", "both"):
            out["branch"] = self.cut(chat, seq)
            out["text"] = self.text
        self.db.record("rewind", do=d["do"], files=len(out["files"]))
        return web.json_response(out)

    async def restore(self, chat, want, keep=False):
        done, failed, undo = [], [], []
        for p, (before, kept) in sorted(want.items(), key=lambda x: x[1][0] is not None or not x[1][1]):  # what has to go goes first: after a rename from a.txt to A.txt both names are the same file on Windows, and it was gone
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

    def cut(self, chat, seq):
        """The chat as it was before this message. What came after stays in a copy."""
        rows = self.db.messages(chat["id"])
        self.text = next((m["text"] for m in rows if m["seq"] == seq), "")
        old = self.db.branch(chat["id"], rows[-1]["seq"])
        self.db.set_chat(old["id"], title=(chat["title"] or "Chat") + " (before going back)")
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
