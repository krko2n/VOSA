"""Auto learns from your ratings. Every answer leaves one line on the SSD: what kind of task it was (numbers, not the text), which model took it, how long it took, and good or bad when you say so.
After 200 rated tasks a small classifier is trained. Auto listens to it only while it beats the fixed rules (router.py) on tasks it has not seen; otherwise the rules stay."""
import asyncio
import json
import math
import os
import re
import time
import zlib
from pathlib import Path

import numpy as np
from aiohttp import web

import catalog
import router

SCHEMA = """create table if not exists tasks(id text primary key, t real, mode text, model text, rules text, why text, auto integer, x text, seconds real, speed real, outcome real)"""
NEED = int(os.environ.get("VOSA_LEARN_NEED") or 200)  # rated tasks before the first training; the self-test needs fewer
SIDES = 15          # so many unseen tasks where it and the rules disagree, on each side
WORDS = 64
OPEN = {"everyday", "code", "hard code"}  # only these choices may change; pictures, voice, no refusals and small PCs keep their rule
CZECH = re.compile("[\u011b\u0161\u010d\u0159\u017e\u016f\u0165\u010f\u0148]", re.I)


def look(text, mode, kinds=()):
    """The task as numbers: its form, what the rules look for, and its words put into 64 boxes. The words themselves are not kept."""
    v = [1.0, mode == "code", min(len(text), 8000) / 8000, math.log1p(len(text)) / 9, "?" in text, "```" in text, min(text.count("\n"), 60) / 60, bool(CZECH.search(text)), bool(kinds),
         bool(router.CODE.search(text)), bool(router.BUILD.search(text)), bool(router.HARD.search(text))]
    w = [0.0] * WORDS
    words = re.findall(r"[^\W\d_]{3,}", text.lower())[:400]
    for x in words:
        w[zlib.crc32(x.encode()) % WORDS] += 1
    n = math.sqrt(sum(a * a for a in w)) or 1
    return [round(float(a), 3) for a in v] + [round(a / n, 3) for a in w]


def spread(x, k, many):
    """One part that all models share and one part of its own for each model, so that few ratings are enough."""
    out = np.zeros(len(x) * (many + 1))
    out[:len(x)] = x
    out[len(x) * (k + 1):len(x) * (k + 2)] = x
    return out


def fit(X, y, w, hold=3.0):
    """Logistic regression, held back so that rare words cannot decide alone."""
    b = np.zeros(X.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-np.clip(X @ b, -30, 30)))
        g = X.T @ (w * (p - y)) + hold * b
        h = (X * (w * p * (1 - p) + 1e-6)[:, None]).T @ X + hold * np.eye(len(b))
        step = np.linalg.solve(h, g)
        b -= step
        if np.abs(step).max() < 1e-4:
            break
    return b


def chance(b, x, k, many):
    return float(1 / (1 + math.exp(-max(-30, min(30, spread(np.asarray(x), k, many) @ b)))))


def choose(b, names, x, rules, have=None):
    """(model, its chance, the chance of the rules' model). It leaves the rules' choice only for a clear gain."""
    if rules not in names:
        return rules, None, None
    many, base = len(names), chance(b, x, names.index(rules), len(names))
    best = max(((chance(b, x, i, many), n) for i, n in enumerate(names) if have is None or n in have), default=(base, rules))
    return (best[1], best[0], base) if best[0] - base >= 0.05 else (rules, base, base)


def train(rows, start):
    """rows: [(x, model, rules, outcome)], the oldest first. Returns the classifier with what it proved on tasks it had not seen."""
    count = {}
    for r in rows:
        count[r[1]] = count.get(r[1], 0) + 1
    names = sorted(n for n, c in count.items() if c >= 20)
    rows = [r for r in rows if r[1] in names]
    if len(names) < 2:
        return {"use": False, "note": "Only one model has enough ratings, so there is nothing to choose between."}
    seed = [r for r in start if r[1] in names]

    def model(part):
        both = part + seed
        X = np.array([spread(np.asarray(r[0]), names.index(r[1]), len(names)) for r in both])
        return fit(X, np.array([r[3] for r in both], float), np.array([1.0] * len(part) + [0.5] * len(seed)))
    mine, theirs = [], []
    for f in range(5):
        b = model([r for i, r in enumerate(rows) if i % 5 != f])
        for r in (r for i, r in enumerate(rows) if i % 5 == f):
            pick = choose(b, names, r[0], r[2])[0]
            if pick != r[2]:  # only where they disagree can one be better than the other
                if r[1] == pick:
                    mine.append(r[3])
                elif r[1] == r[2]:
                    theirs.append(r[3])
    a, c = (sum(v) / len(v) if v else 0 for v in (mine, theirs))
    enough = min(len(mine), len(theirs)) >= SIDES
    noise = math.sqrt((a * (1 - a) + 0.25 / max(len(mine), 1)) / max(len(mine), 1) + (c * (1 - c) + 0.25 / max(len(theirs), 1)) / max(len(theirs), 1))
    use = enough and a - c >= 0.05 and a - c > 1.28 * noise
    note = (f"On {len(mine) + len(theirs)} unseen tasks where they disagree: learned {a:.0%} good, fixed rules {c:.0%} good." if enough else
            f"It disagrees with the rules on too few rated tasks to prove anything ({len(mine)} and {len(theirs)}, {SIDES} each are needed).")
    return {"use": use, "note": note, "names": names, "b": [round(float(v), 4) for v in model(rows)]}


class Learn:
    def __init__(self, app):
        self.app, self.db, self.task = app, app.db, None
        self.db.x(SCHEMA)
        f = Path(__file__).with_name("learn-start.json")
        self.start = [tuple(r) for r in json.loads(f.read_text("utf8"))] if f.exists() else []

    @property
    def on(self):
        return self.db.get("learn.on") is not False

    def pick(self, chat, message, rules, why):
        """Called for every choice of Auto. The learned choice, when it has proved itself; else what the rules said."""
        m = self.db.get("learn.model") or {}
        if not (self.on and m.get("use") and why in OPEN):
            return rules, why
        x = look(message["text"], chat["mode"], {b.get("kind") for b in message["blocks"] if b["type"] == "file"})
        got, p, base = choose(np.array(m["b"]), m["names"], x, catalog.family(rules), {catalog.family(i) for i in self.app.models.models})
        got = catalog.here(self.app.models.models, got)
        if got == rules:
            return rules, why
        name = self.app.models.models[rules]["name"]
        return got, f"learned from your ratings: {p:.0%} good for tasks like this, {name} {base:.0%}"

    async def after(self, chat, turn, msgs):
        """One line for every answer of a model, also when you chose the model yourself: that is how it sees other choices than its own."""
        if not self.on or not turn.meta.get("model") or turn.meta.get("flow"):
            return
        msg = next(m for m in reversed(self.db.messages(chat["id"])) if m["role"] == "user")
        rules, why = router.pick(self.app.agent, chat, msg)
        x = look(msg["text"], chat["mode"], {b.get("kind") for b in msg["blocks"] if b["type"] == "file"})
        self.db.x("insert or replace into tasks values(?,?,?,?,?,?,?,?,?,?,?)", turn.mid, time.time(), chat["mode"], catalog.family(turn.meta["model"]), catalog.family(rules), why, int(bool(turn.meta.get("auto"))), json.dumps(x),
                  round(time.time() - turn.began, 1), turn.meta.get("speed"), None)

    def rate(self, mid, good):
        """good: True, False or None (taken back)."""
        self.db.x("update tasks set outcome=? where id=?", None if good is None else float(good), mid)
        self.again()

    def rated(self):
        return self.db.one("select count(*) n from tasks where outcome is not null")["n"]

    def again(self):
        """Train when there are enough ratings, and again after every 20 more."""
        n, old = self.rated(), (self.db.get("learn.model") or {}).get("n", 0)
        if self.on and n >= NEED and abs(n - old) >= (20 if old else 0) and not (self.task and not self.task.done()):
            self.task = asyncio.create_task(self.run(n))

    async def run(self, n):
        rows = [(json.loads(r["x"]), r["model"], r["rules"], r["outcome"]) for r in self.db.q("select * from tasks where outcome is not null and why in ('everyday','code','hard code') order by t")]
        got = await asyncio.to_thread(train, rows, self.start)
        if self.rated():  # else everything was cleared meanwhile
            self.db.set("learn.model", {**got, "n": n, "t": time.time()})

    def state(self):
        m, by = self.db.get("learn.model") or {}, self.db.q("select model, count(*) n, count(outcome) rated, avg(outcome) good, avg(speed) speed from tasks group by model order by n desc")
        names = self.app.models.models
        last = self.db.q("select id, t, mode, model, why, auto, outcome from tasks order by t desc limit 8")
        return {"on": self.on, "need": NEED, "rated": self.rated(), "all": sum(r["n"] for r in by), "use": bool(m.get("use")), "note": m.get("note"), "start": len(self.start),
                "models": [{**r, "name": names.get(catalog.here(names, r["model"]), {}).get("name", r["model"])} for r in by], "last": [{**r, "name": names.get(catalog.here(names, r["model"]), {}).get("name", r["model"])} for r in last]}

    async def post(self, req):
        d = await req.json()
        if d["do"] == "on":
            self.db.set("learn.on", bool(d["on"]))
        elif d["do"] == "clear":
            self.db.x("delete from tasks")
            self.db.x("delete from records where kind in ('route','feedback','model_switch')")
            self.db.set("learn.model", None)
        return web.json_response(self.state())


def install(app):
    n = app.learn = app.agent.learn = Learn(app)
    app.agent.after_answer.append(n.after)

    async def get(_):
        return web.json_response(n.state())
    app.web.router.add_get("/api/learn", get)
    app.web.router.add_post("/api/learn", n.post)
