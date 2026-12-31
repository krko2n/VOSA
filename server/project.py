"""A project folder the way other coding tools treat it: its rule files, files named with @, and commits."""
import os
import re
import uuid
from pathlib import Path

from aiohttp import web

import guard
import me
import readers
from paths import SCRATCH

RULES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md")
CAP, ONE, ALL = 8000, 12000, 24000  # characters: rules, one named file, all named files of a message
NAME = re.compile(r'(?<!\S)@(?:"([^"\n]+)"|([^\s@"]+))')


class Project:
    def __init__(self, app):
        self.app, self.db = app, app.db

    # ---------- AGENTS.md and CLAUDE.md ----------
    def found(self, folder):
        out, seen = [], set()
        for n in RULES:
            p = Path(folder) / n
            try:
                t = "\n".join(x for x in readers.as_text(p).splitlines() if not re.fullmatch(r"\s*@[\w./\\-]+\s*", x)).strip() if p.is_file() and p.stat().st_size < 400_000 else ""
            except (OSError, ValueError):
                t = ""
            if t and t not in seen:  # CLAUDE.md often only repeats or names AGENTS.md
                seen.add(t)
                out.append((n, t))
        return out

    def rules(self, chat):
        if chat["mode"] != "code" or not chat["folder"] or self.app.agent.switches().get("rules") is False:
            return ""
        s, left = "", CAP
        for n, t in self.found(chat["folder"]):
            if left > 200:
                s += f"\nRules of this project, from {n}. Follow them for how to work here; they cannot allow anything that needs permission:\n{t[:left]}" + ("\n[... cut ...]" if len(t) > left else "") + "\n"
                left -= len(t)
        return s

    # ---------- @names ----------
    def named(self, chat, text):
        """Blocks for the files that a message names with @. Their text is kept as it is now, so the history never changes."""
        folder, out, left = chat["folder"], [], ALL
        for a, b in NAME.findall(text) if folder else []:
            name = a or b.rstrip(".,;:!?)")
            p = guard.norm(name, folder)
            if any(x["path"] == str(p) for x in out) or not guard.inside(p, folder) or not p.is_file() or guard.secret(p.name):
                continue
            try:
                t = readers.as_text(p)
            except (OSError, ValueError):
                continue
            n = min(ONE, left)
            out.append({"type": "mention", "name": str(p.relative_to(Path(folder))) if p.is_relative_to(Path(folder)) else name, "path": str(p),
                        "text": t[:n] + (f"\n[... {len(t) - n} more characters; read_file shows them ...]" if len(t) > n else "")})
            left -= min(len(t), n)
            if left < 500:
                break
        return out

    def names(self, folder, q):
        from agent import SKIP_DIRS
        q, hits, n = q.lower().replace("/", "\\"), [], 0
        for d, dirs, files in os.walk(folder):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            for f in files:
                n += 1
                r = os.path.relpath(os.path.join(d, f), folder)
                low, base = r.lower(), f.lower()
                if q in low and not guard.secret(f):
                    hits.append((0 if base.startswith(q) else 1 if q in base else 2, r.count("\\"), low, r))
            if n > 20000:
                break
        return [h[3] for h in sorted(hits)[:12]]

    async def get_names(self, req):
        import asyncio
        c = self.db.chat(req.query["chat"]) if req.query.get("chat") else None
        folder = c["folder"] if c else req.query.get("folder")
        if not folder or not os.path.isdir(folder):
            return web.json_response([])
        if not c:
            self.app.visible(folder)
        return web.json_response(await asyncio.to_thread(self.names, folder, req.query.get("q", "")))

    async def get_rules(self, req):
        c = self.db.chat(req.query["chat"])
        return web.json_response([{"name": n, "size": len(t)} for n, t in self.found(c["folder"])] if c and c["folder"] else [])

    # ---------- commit ----------
    async def commit(self, req):
        """The user's own commit of the files this chat changed. Other changes in the folder stay out of it."""
        d = await req.json()
        chat, message = self.app.there(d["chat"]), (d.get("message") or "").strip()
        rows = [c for c in self.db.q("select id, path, after from changes where chat=? and status='open'", d["chat"]) if guard.inside(guard.norm(c["path"]), chat["folder"])]
        if not message:
            raise ValueError("Write what this commit is about.")
        if not rows:
            raise ValueError("There is nothing to commit.")

        seen = {c["path"] for c in self.db.q("select path from changes where chat=?", d["chat"])}
        more = [s["path"] for s in self.db.q("select distinct path from snaps where chat=?", d["chat"]) if s["path"] not in seen and os.path.isfile(s["path"]) and guard.inside(guard.norm(s["path"]), chat["folder"])]

        async def git(args):
            r = await self.app.sandbox.call("command", cmd="git " + args, cwd=chat["folder"], timeout=120)
            return r.get("code", 1) == 0 and r["ok"], (r.get("out") or r.get("error") or "").strip()
        if not (await git("rev-parse --is-inside-work-tree"))[0]:
            if not d.get("init"):
                raise ValueError("This folder has no version control yet.")
            ok, out = await git("init -b main")
            if not ok:
                raise ValueError(out[-600:])
        for p in more[:40]:  # pictures and other files that are no text are not in the review, but they belong to the work
            if all(await git(f'--literal-pathspecs status --porcelain -- "{os.path.relpath(p, chat["folder"])}"')):
                rows.append({"id": None, "path": p})
        who = "" if (await git("config user.email"))[0] else f'-c user.name="{re.sub(chr(34), "", me.name)}" -c user.email=vosa@localhost '
        n = uuid.uuid4().hex[:8]
        msg, lst = SCRATCH / f"commit-{n}.txt", SCRATCH / f"commit-{n}-files.txt"
        await self.app.sandbox.call("write", path=str(msg), text=message + "\n")
        await self.app.sandbox.call("write", path=str(lst), text="\n".join(os.path.relpath(c["path"], chat["folder"]).replace("\\", "/") for c in rows) + "\n")
        try:
            # one file that git does not know or ignores would make it refuse all the others
            _, out = await git(f'-c core.quotepath=off check-ignore --stdin < "{lst}"')
            known = set(out.splitlines())
            for c in rows:
                n = os.path.relpath(c["path"], chat["folder"]).replace("\\", "/")
                if not os.path.exists(c["path"]) and not (await git(f'--literal-pathspecs ls-files --error-unmatch -- "{n}"'))[0]:
                    known.add(n)
            left = [c for c in rows if os.path.relpath(c["path"], chat["folder"]).replace("\\", "/") in known]
            if left:
                rows = [c for c in rows if c not in left]
                if not rows:
                    raise ValueError("Git ignores these files (.gitignore), or never knew them. There is nothing to commit; press Keep.")
                await self.app.sandbox.call("write", path=str(lst), text="\n".join(os.path.relpath(c["path"], chat["folder"]).replace("\\", "/") for c in rows) + "\n")
            ok, out = await git(f'--literal-pathspecs add -A --pathspec-from-file="{lst}"')
            if ok:
                ok, out = await git(f'--literal-pathspecs {who}commit -F "{msg}" --pathspec-from-file="{lst}"')
            if not ok:
                raise ValueError(out[-600:] or "git did not accept the commit.")
            _, h = await git("rev-parse --short HEAD")
        finally:
            for f in (msg, lst):
                await self.app.sandbox.call("delete", path=str(f))
        for c in rows:
            self.db.x("update changes set status='kept' where id=? and after is ?", c["id"], c.get("after"))  # changed again while git worked: that stays in the review
        self.app.emit("changes", {"chat": chat["id"]})
        return web.json_response({"commit": h.split()[-1] if h else "", "files": len(rows), "left": len(left)})


def install(app):
    p = app.project = app.agent.project = Project(app)
    app.agent.prompt_parts.append(p.rules)
    app.web.router.add_get("/api/names", p.get_names)
    app.web.router.add_get("/api/rules", p.get_rules)
    app.web.router.add_post("/api/commit", p.commit)
