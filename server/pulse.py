"""The pulse of a running answer: what it does right now, whether it still moves, and the ways out when it does not."""
import asyncio
import os
import time

import psutil
from aiohttp import web

QUIET = float(os.environ.get("VOSA_STUCK") or 25)  # seconds without any sign of life; the self-tests make it shorter
SLOW, SILENT = QUIET * 10, QUIET * 5                # no new words although it works; a command that shows nothing


class Beat:
    def __init__(self, chat, turn):
        now = time.time()
        self.chat, self.turn, self.phase, self.d = chat, turn, "wait", {}
        self.t0 = self.last = self.moved = now
        self.sign, self.more, self.card, self.restart = (0, 0, 0), 1, None, False


class Pulse:
    def __init__(self, app):
        self.app, self.agent, self.models, self.beats, self.main = app, app.agent, app.models, {}, None
        self.key = f"loads.{app.hw['computer']}"

    # ---------- told by the agent and by the model server ----------
    def open(self, chat, turn):
        self.beats[chat] = Beat(chat, turn)

    def close(self, chat):
        self.beats.pop(chat, None)
        if self.main == chat:
            self.main = None

    def phase(self, chat, phase, **d):
        """A new step of the work, for example a command. Returns the step before, to go back to it."""
        b = self.beats.get(chat)
        if not b:
            return None
        old = (b.phase, b.d)
        b.phase, b.d, b.t0, b.last, b.moved = phase, d, *[time.time()] * 3
        self.clear(b)
        self.show(b)
        return old

    def beat(self, slot, phase, **d):
        """Signs of life from the model server: loading, reading (done, total), writing (n)."""
        if phase == "loaded":
            old = (self.app.db.get(self.key) or {}).get(d["model"])
            self.app.db.set(self.key, {**(self.app.db.get(self.key) or {}), d["model"]: round(d["seconds"] if old is None else (old + d["seconds"]) / 2, 1)})
        b = self.beats.get(self.main) if slot == "main" else None
        if not b:
            return
        if phase == "loading":
            d["usual"] = (self.app.db.get(self.key) or {}).get(d["model"])
            d["name"] = self.models.models[d["model"]]["name"]
        if b.phase != phase:
            self.phase(b.chat, phase, **d)
            return
        b.d.update(d)
        b.last = b.moved = time.time()
        self.clear(b)

    def said(self, chat):
        b = self.beats.get(chat)
        if b:
            b.last = b.moved = time.time()

    # ---------- shown in the window ----------
    def show(self, b):
        ahead = self.beats.get(self.main) if b.phase == "wait" and self.main != b.chat else None
        self.app.emit("pulse", {"chat": b.chat, "message": b.turn.mid, "phase": b.phase, "seconds": round(time.time() - b.t0), "behind": bool(ahead), **b.d})

    def clear(self, b):
        """It moves again: the card has no more meaning."""
        if b.card:
            if b.card in b.turn.blocks:
                b.turn.blocks.remove(b.card)
            b.card = None
            self.app.emit("blocks", {"chat": b.chat, "message": b.turn.mid, "blocks": b.turn.blocks})

    async def tick(self):
        while True:
            await asyncio.sleep(1)
            try:
                for b in list(self.beats.values()):
                    self.show(b)
                    if not b.card:
                        why = await asyncio.to_thread(self.judge, b)
                        if why and self.beats.get(b.chat) is b and b.turn.night:
                            await b.turn.night.stuck(b, why)
                        elif why and self.beats.get(b.chat) is b and not b.card:
                            b.card = b.turn.add(type="stuck", why=why, phase=b.phase, name=b.d.get("name") or b.turn.meta.get("name"))
                for s in self.models.slots.values():  # a model that ended by itself is not "ready"
                    if s.proc and s.state == "ready" and s.proc.poll() is not None and not s.lock.locked():
                        s.state = "stopped"
                        self.models.note("crashed", s.name, s.model)
            except Exception as e:  # the pulse never disturbs an answer
                print("pulse:", type(e).__name__, e, flush=True)

    # ---------- does it still move? ----------
    def judge(self, b):
        now = time.time()
        if b.phase == "command":
            return f"This command has shown nothing for {span(now - b.last)}." if now - b.last > SILENT * b.more else None
        if b.phase not in ("loading", "reading", "writing"):
            return None
        s = self.models.slots["main"]
        if s.proc:
            try:
                p = psutil.Process(s.proc.pid)
                t = p.cpu_times()
                sign = (t.user + t.system, p.memory_info().num_page_faults / 1000, p.io_counters().read_bytes / 1e7)  # it works, or it gets the model from the SSD
                if any(abs(x - y) > 0.1 for x, y in zip(sign, b.sign)):
                    b.sign, b.moved = sign, now
            except psutil.Error:
                return None  # it is gone: the agent notices and loads it again
        name = b.d.get("name") or b.turn.meta.get("name") or "The model"
        if now - max(b.moved, b.last) > QUIET * b.more:
            return f"{name} has not reacted for {span(now - max(b.moved, b.last))}. It writes nothing and does no work."
        slow = max(SLOW, 4 * (b.d.get("usual") or 0) if b.phase == "loading" else 0) * b.more
        if now - b.last > slow:
            m = psutil.virtual_memory()
            full = m.available < 1.2 * 2**30
            return (f"{name} works, but nothing new came for {span(now - b.last)}." +
                    (f" RAM is full ({(m.total - m.available) / 2**30:.1f} of {m.total / 2**30:.0f} GB), so parts of the model come from the SSD again and again. Closing other programs helps." if full else ""))
        return None

    # ---------- the ways out ----------
    async def post(self, req):
        d = await req.json()
        b = self.beats.get(d["chat"])
        if not b:
            return web.json_response({"ok": False})
        if d["do"] == "wait":
            b.more *= 3
            b.last = b.moved = time.time()
            self.clear(b)
        elif d["do"] == "restart":
            b.restart = True
            self.clear(b)
            s = self.models.slots["main"]
            if s.proc and s.proc.poll() is None:
                s.proc.kill()
        elif d["do"] == "command":
            await self.app.sandbox.call("stop", target=self.agent.commands.get(d["chat"]))
        elif d["do"] == "stop":
            await self.agent.stop(d["chat"])
        self.app.db.record("stuck", do=d["do"], phase=b.phase)
        return web.json_response({"ok": True})


def span(s):
    return f"{round(s)} seconds" if s < 100 else f"{round(s / 60)} minutes"


def install(app):
    p = app.pulse = app.agent.pulse = Pulse(app)
    app.models.beat = p.beat
    app.web.router.add_post("/api/stuck", p.post)

    async def start(_):
        app.pulsing = asyncio.create_task(p.tick())

    async def stop(_):
        app.pulsing.cancel()
    app.web.on_startup.append(start)
    app.web.on_cleanup.append(stop)
