"""Night job: one long job while nobody is there. No time limit and higher limits for everything, the PC stays awake,
every permission is given before the start; what was not allowed is left out and listed for the morning, never allowed by itself."""
import ctypes
import re
import threading
import time

import guard
import me

STEPS = 1000            # instead of 60
COMMAND = 3 * 3600      # seconds one command may take, instead of 10 minutes
LOADING = 3600          # seconds a model may load, instead of 15 minutes
PATIENCE = 24           # so many times longer until something counts as stuck; then the night helps itself, because nobody can click
CRASHES, RESTARTS = 5, 3
OFFER = ("files", "commands", "delete", "install", "web")
NEED = {"files": "changing files", "commands": "running commands", "delete": "deleting files", "install": "installing packages", "web": "using the internet"}
LOCAL = re.compile(r"^(https?://(127\.0\.0\.1|localhost|\[::1\])(:\d*)?([/?#]|$)|file:|about:|$)", re.I)  # "localhost:x@elsewhere.com" is elsewhere
# commands that put something out into the world under the user's name; "read web pages" does not cover them
ARG = r"""(?:"[^"]*"|'[^']*'|[^\s"'])+"""  # one word of a command line: -C "D:\my project", -c user.name="A B"
PUBLISH = re.compile(rf"\bgit(\.exe)?\s+((-[cC]|--(git-dir|work-tree|namespace))\s+{ARG}\s+|-{ARG}\s+)*(subtree\s+)?(push|send-email)\b|"
                     r"\b(npm|pnpm|yarn|bun|cargo|poetry|uv|flit)(\.cmd|\.exe)?\s+(run\s+)?(publish|deploy|release)\b|\btwine\s+upload\b|\b(docker|dotnet\s+nuget|nuget|gem|hg)\s+push\b|\bsvn\s+(commit|ci)\b|"
                     r"\bgh(\.exe)?\s+((pr|issue|release|repo|gist|workflow|run|secret|variable|label)\s+(create|comment|merge|edit|close|reopen|review|ready|delete|upload|rename|archive|run|rerun|cancel|enable|disable|set)\b|"
                     r"api\b.*\s(-X\s*[\"']?(POST|PUT|PATCH|DELETE)|--method[ =][\"']?(POST|PUT|PATCH|DELETE)|-[fF]\b|--(raw-)?field\b|--input\b))|"
                     r"\b(vercel|netlify|wrangler|firebase|surge|gcloud|az|fly|flyctl|mvn)\s.*(\bdeploy|\bpublish|--prod)\b|\bgh-pages\s+-|\baws\s+s3\s+(cp|sync|mv|rm)\b|\bSend-MailMessage\b|"
                     # a command on another computer, and files that go there
                     r"(?<![\w./\\-])(ssh|sftp|ftp|plink)(\.exe)?\s+(?!-V\b|-Q\b)\S|\b(scp|pscp|rsync)(\.exe)?\s.*\s[\"']?[\w.@-]{2,}:[^\s\"']*[\"']?\s*($|[&|;\n])", re.I)
QUOTED = r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|[^&|"'])*"""  # up to the end of this command; & and | inside quotes belong to it
POSTS = re.compile(rf"(?i:\bcurl(\.exe)?)\b{QUOTED}\s(-[a-zA-Z]*X\s*[\"']?(POST|PUT|PATCH|DELETE)|--request[ =][\"']?(POST|PUT|PATCH|DELETE)|-[a-zA-Z]*[dFT]\b|-[dF][\w@]|--data|--form|--json|--upload-file)|\bwget\b{QUOTED}\s--(post-|method[= ](POST|PUT|PATCH|DELETE))|"
                   r"(?i:\b(iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b.*-Method[\s:]+[\"']?(Post|Put|Patch|Delete))")
CARGO = re.compile(r"""(?:\s-[dFH]|\s--(?:data(?:-\w+)?|json|form(?:-string)?|header))[\s=]*(?:"(?:\\.|[^"\\])*"|'[^']*')""")  # what is sent, not where to


def sends(cmd):
    """Whether a command sends something out. A test of an own server on this PC does not, also when an address stands in what it is sent."""
    bare = CARGO.sub(" ", cmd)
    to = re.findall(r"https?://[^\s\"']+", bare)
    return bool(PUBLISH.search(cmd)) or bool(POSTS.search(cmd)) and (any(not LOCAL.match(x) for x in to) or not to and not re.search(r"\blocalhost\b|\b127\.0\.0\.1\b", bare))


class Awake:
    """Keeps Windows from going to sleep while a job runs. The screen may still turn off."""

    def __init__(self):
        self.end, self.held = threading.Event(), threading.Event()
        threading.Thread(target=self._hold, daemon=True).start()
        self.held.wait(5)

    def _hold(self):
        state = ctypes.windll.kernel32.SetThreadExecutionState
        state.argtypes, state.restype = [ctypes.c_uint], ctypes.c_uint
        state(0x80000001)  # continuous, system required; it belongs to this thread and ends with it
        self.held.set()
        self.end.wait()
        state(0x80000000)

    def close(self):
        self.end.set()


class Night:
    def __init__(self, agent, chat, turn, allow):
        self.agent, self.chat, self.turn = agent, chat, turn
        self.allow, self.mode = {x for x in allow if x in OFFER}, agent.mode_for(chat)
        self.skipped, self.decided, self.restarts, self.t0 = [], [], 0, time.time()
        self.awake, agent.models.patience = Awake(), LOADING
        turn.add(type="note", text="Night job. No time limit, and the PC stays awake. Allowed: " + (", ".join(NEED[x] for x in OFFER if x in self.allow) or "only reading") +
                                   ". Everything else is left out and listed at the end.")

    # ---------- permissions ----------
    def may(self, action, d, value=None):
        """(allowed, reason): only what was ticked before the start."""
        kind, module, c = d["kind"], d["module"], d.get("class")
        look = kind in ("read", "look") or c == "read"
        if d["protected"]:
            return False, d["why"] or "This touches something protected."
        if d.get("secret"):
            return False, "This file holds secrets."
        if d.get("share"):
            return False, "This is on another computer."
        if d.get("history"):
            return False, "It would change the version history of the project."
        if d.get("forever"):
            return False, d["forever"]
        if value == "block":
            return False, "This is switched off in Settings, Permissions."
        if kind == "send":
            return False, "This sends something in your name."
        if module == "desktop":
            return False, "A night job does not use the mouse and the windows of this PC."
        if module in ("web", "browser"):
            need = "commands" if module == "browser" and LOCAL.match(action.get("url") or "") else "web"
        elif look:
            return True, ""
        elif d["outside"]:
            return False, "This is outside the project folder."
        elif module == "commands":
            if c in ("danger", "system"):
                return False, "This command can destroy data or change Windows."
            who = tuple(action.get("who") or ())  # a tool of a plugin: nobody can see from here whether it posts a message or only keeps a note
            if who and not any(k[-len(who):] == who for k in self.agent.grants.get(self.chat["id"], ())):
                return False, "A plugin's tool may send something in your name. It runs at night only when you have allowed it for this chat before."
            if sends(action.get("command") or ""):
                return False, "This sends or publishes something in your name."
            need = {"install": "install", "network": "web", "delete": "delete"}.get(c, "commands")
        elif module == "files":
            need = "delete" if kind == "delete" else "files"
        elif module == "generate":
            need = "files"
        else:
            return False, "This was not offered for the night."
        return (True, "") if need in self.allow else (False, f"{NEED[need].capitalize()} was not allowed for this night job.")

    async def permit(self, action, d, title, body, mono):
        """The same three values as Agent.permit, without ever asking."""
        mode, value = self.agent.mode_for(self.chat), self.agent.db.get(f"perm.{self.chat['mode']}.{guard.row(d)}")
        ok, why = self.may(action, d, value)
        if ok and mode != self.mode and mode in ("plan", "manual") and not (d["kind"] in ("read", "look") or d.get("class") == "read"):  # somebody came back and took the reins
            ok, why = False, f"The chat was switched to {mode.capitalize()} while the night job ran."
        if ok and mode == "auto" and guard.decide_for(mode, value, d)[0] == "check":  # Auto's own safety check still has its say
            verdict, why = await self.agent.safety_check(self.chat, action, d)
            ok = verdict == "allow"
        if ok:
            return True, "", False
        self.skip(title, mono or body, why)
        return False, (f"Not done: {why} This is a night job and nobody can be asked. Leave this part out, do everything else, and do not look for another way around it. "
                       "It is on the list for the morning."), False

    def skip(self, title, what, why):
        same = next((x for x in self.skipped if (x["title"], x["what"]) == (title, what)), None)
        if same:
            same["times"] += 1
            return
        self.skipped.append({"title": title, "what": what, "why": why, "times": 1})
        self.turn.add(type="step", icon="shield", text=f"Left out for the morning: {why}", detail=what, status="blocked")

    def question(self, color, title, body, mono, options):
        """Nobody can answer. A red question is a no; a decision takes the recommended choice and is listed."""
        if color == "red":
            self.skip(title, mono or body, "This needs your yes.")
            return next((o["id"] for o in options or [] if o["id"] in ("deny", "no", "cancel")), None)
        main = next((o for o in options or [] if o.get("main")), (options or [None])[0])
        if main:
            self.decided.append({"title": title, "answer": main["label"]})
            self.turn.add(type="step", icon="check", kind="decided", text=f"Chose: {main['label']}", detail=f"{title}\n{body}".strip(), status="done")
        return main and main["id"]

    # ---------- when something hangs ----------
    async def stuck(self, beat, why):
        """Nobody can click the card: a silent command is stopped, a model that does nothing is started again, at most three times."""
        beat.last = beat.moved = time.time()
        if beat.phase == "command":
            self.turn.add(type="note", text=f"{why} The night job stopped it and goes on.")
            await self.agent.sandbox.call("stop", target=self.agent.commands.get(self.chat["id"]))
            return
        self.restarts += 1
        if self.restarts > RESTARTS:
            self.turn.add(type="note", text=f"{why} It was already started again {RESTARTS} times, so the night job ends here.")
            await self.agent.stop(self.chat["id"])
            return
        beat.restart = True
        s = self.agent.models.slots["main"]
        if s.proc and s.proc.poll() is None:
            s.proc.kill()

    # ---------- the end ----------
    def close(self, state):
        """The report for the morning, whatever the end was."""
        self.awake.close()
        self.agent.models.patience = LOADING if any(t.night and t is not self.turn for t in self.agent.turns.values()) else 900  # two jobs can overlap
        self.turn.add(type="night", state="stopped" if self.turn.stopped else state, start=self.t0, end=time.time(), restarts=self.restarts, skipped=self.skipped, decided=self.decided,
                      **count(self.agent.db, self.chat["id"], self.turn.mid, self.turn.blocks))


def count(db, chat, mid, blocks):
    """What was done, for the report."""
    steps = [b for b in blocks if b["type"] == "step"]
    runs = [b for b in steps if b.get("kind") == "command"]
    files = {x["path"] for x in db.q("select path from changes where chat=? and turn=?", chat, mid)} | {b["path"] for b in steps if b.get("path") and b.get("kind") in ("create", "edit", "delete")}
    return {"steps": len(steps), "commands": len(runs), "files": len(files), "tests": next((b["tests"] for b in reversed(runs) if b.get("tests")), None)}


def morning(db):
    """The PC went off in the middle of a night job, for example for an update of Windows: the report says so, instead of an answer that just ends. Called at the start, before the chats are marked as done."""
    for c in db.q("select id from chats where state in ('working','needs you')"):
        two = db.messages(c["id"], llm=True)[-2:]
        if len(two) < 2 or two[1]["role"] != "assistant" or not any(b["type"] == "night" for b in two[0]["blocks"]) or any(b["type"] == "night" for b in two[1]["blocks"]):
            continue
        m, B = two[1], two[1]["blocks"]
        left = [{"title": "", "what": b.get("detail") or "", "why": b["text"].split(": ", 1)[-1], "times": 1} for b in B if b["type"] == "step" and b.get("status") == "blocked"]
        done = [{"title": (b.get("detail") or "").split("\n")[0], "answer": b["text"].split(": ", 1)[-1]} for b in B if b["type"] == "step" and b.get("kind") == "decided"]
        B.append({"id": "night", "type": "night", "state": "cut", "start": m["created"], "end": None, "restarts": 0, "skipped": left, "decided": done, **count(db, c["id"], m["id"], B)})
        db.save_message(m["id"], m["text"], B, m["llm"], m["meta"])


def recount(db, chat, mid):
    """What the last command had changed is found only after the report of a job that broke off was written."""
    m = next((m for m in db.messages(chat, llm=True) if m["id"] == mid), None)
    b = next((b for b in (m or {}).get("blocks", []) if b["type"] == "night"), None)
    if b:
        b.update(count(db, chat, mid, m["blocks"]))
        db.save_message(mid, m["text"], m["blocks"], m["llm"], m["meta"])
        return m["blocks"]


def over(db, chat):
    """For the first message after a night job: the model has just read several times that nobody can be asked."""
    last = next((m for m in reversed(db.messages(chat)) if m["role"] == "assistant"), None)
    return f" The night job is over; {me.name} is here now and can be asked again." if last and any(b["type"] == "night" for b in last["blocks"]) else ""


def begin(agent, chat, turn):
    """A night job, when the last message asks for one."""
    last = next((m for m in reversed(agent.db.messages(chat["id"])) if m["role"] == "user"), None)
    b = next((b for b in (last or {}).get("blocks", []) if b["type"] == "night"), None)
    return Night(agent, chat, turn, b["allow"]) if b else None
