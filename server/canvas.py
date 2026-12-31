"""Canvas: a document, page or drawing the model makes opens beside the chat, can be edited there, and the model knows about the edits."""
import json
from pathlib import Path

from aiohttp import web

import me
import readers
from tools import S, fn

PAGE = {".html", ".htm", ".svg", ".md"}
TOOL = fn("canvas", "Show a longer document, small web page or drawing beside the chat, where the user can edit it: essays, letters, reports, single-file web apps, SVG. Never for what a live part does. A page has no network. "
          "To change it later, use edit_file on the same file.",
          {"file": S("name with .md, .html, .svg or a code ending"), "content": S("a page has its style and script inside")})


def install(app):
    agent = app.agent

    async def canvas(chat, turn, a):
        name = Path(a["file"].replace("\\", "/")).name
        if not Path(name).suffix:
            name += ".md"
        r = await agent._change(chat, turn, "write_file", {"path": name, "content": a["content"]}, {})
        path = Path(chat["folder"] or ".") / name
        if path.is_file() and r.startswith(("Created", "Edited")):
            turn.add(type="canvas", path=str(path), name=name)
            app.emit("canvas", {"chat": chat["id"], "path": str(path)})
            return f"{name} is open in the canvas. Do not repeat its content in the chat."
        return r
    agent.extra_tools["canvas"] = (TOOL, lambda chat: chat["mode"] == "chat" and not chat["extra"].get("voice"), canvas)

    async def page(req):
        """A page the model made, for the preview frame: it may run its own script, but it reaches no network, no VOSA and no file."""
        p = app.visible(req.query["path"])
        if p.suffix.lower() not in PAGE - {".md"}:
            raise ValueError("Only pages and drawings have a preview.")
        r = web.Response(text=readers.as_text(p), content_type="image/svg+xml" if p.suffix.lower() == ".svg" else "text/html")
        r.headers["Content-Security-Policy"] = ("sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
                                                "media-src data: blob:; font-src data:; form-action 'none'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r
    app.web.router.add_get("/api/page", page)

    def edits(chat):
        """Tell the model which files the user changed by hand since its last answer."""
        got = chat["extra"].get("hand") or []
        return f" {me.name} edited these files by hand since your last answer; read them before you change them: " + ", ".join(got) if got else ""
    agent.notes.append(edits)

    async def forget(chat, turn, msgs):
        c = app.db.chat(chat["id"])
        if c["extra"].get("hand"):  # what was changed while this answer ran, it was not told: that waits for the next message
            app.db.set_chat(chat["id"], extra={**{k: v for k, v in c["extra"].items() if k != "hand"}, **({"hand": sorted(turn.by_hand)} if turn.by_hand else {})})
    agent.after_answer.append(forget)

    def by_hand(path):
        for c in app.db.q("select id,extra,folder from chats where folder is not null"):
            if str(path).lower().startswith(c["folder"].lower() + "\\"):
                x = json.loads(c["extra"] or "{}")
                n = str(path)[len(c["folder"]) + 1:]
                if turn := agent.turns.get(c["id"]):
                    turn.by_hand.add(n)
                if n not in x.get("hand", []):
                    app.db.set_chat(c["id"], extra={**x, "hand": [*x.get("hand", []), n]})
    app.by_hand = by_hand
