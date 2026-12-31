"""Messages written while an answer is still running: they wait in line, or steer the running answer at once."""
import json
import time
import uuid

from aiohttp import web

SCHEMA = "create table if not exists waiting(id text primary key, chat text, text text, files text, flow text, created real)"


class Inbox:
    def __init__(self, app):
        self.app, self.db, self.agent = app, app.db, app.agent
        self.db.x(SCHEMA)

    def items(self, chat):
        return [{**r, "files": json.loads(r["files"]), "flow": json.loads(r["flow"])} for r in self.db.q("select * from waiting where chat=? order by created", chat)]

    def tell(self, chat):
        self.app.emit("waiting", {"chat": chat, "items": self.items(chat)})

    def add(self, chat, text, files=None, flow=None):
        i = uuid.uuid4().hex[:10]
        self.db.x("insert into waiting values(?,?,?,?,?,?)", i, chat, text, json.dumps(files or []), json.dumps(flow), time.time())
        self.tell(chat)
        return i

    def take(self, i):
        r = self.db.one("select * from waiting where id=?", i)
        if r:
            self.db.x("delete from waiting where id=?", i)
            self.tell(r["chat"])
            return {**r, "files": json.loads(r["files"]), "flow": json.loads(r["flow"])}

    def next(self, chat):
        """Called when an answer is complete: the first message in line starts the next one."""
        w = self.items(chat)
        if w and chat not in self.agent.tasks and self.db.chat(chat):
            self.agent.start(chat, w[0]["text"], w[0]["files"], w[0]["flow"])
            self.take(w[0]["id"])  # only when it has really started, else it would be lost

    async def get(self, req):
        return web.json_response(self.items(req.query["chat"]))

    async def post(self, req):
        d = await req.json()
        r = self.db.one("select chat from waiting where id=?", d["id"])
        if not r:
            return web.json_response({"ok": False})
        x = next(i for i in self.items(r["chat"]) if i["id"] == d["id"])
        if d["do"] == "now":  # it leaves the line only when somebody has it, and keeps its place otherwise
            if x["chat"] not in self.agent.tasks:
                self.agent.start(x["chat"], x["text"], x["files"], x["flow"])
            elif x["files"] or x["flow"] or not self.agent.steer(x["chat"], x["text"]):
                raise ValueError("This message has files or a task of its own, so it waits for its turn." if x["files"] or x["flow"] else "The answer that is running cannot read messages. This one waits for its turn.")
        self.take(x["id"])
        return web.json_response({"ok": True, "text": x["text"], "files": x["files"]})


def install(app):
    b = app.agent.inbox = Inbox(app)
    app.web.router.add_get("/api/waiting", b.get)
    app.web.router.add_post("/api/waiting", b.post)
