"""The voice call. The small model talks and takes notes; the big model works on the tasks of the call in the background and hands its questions
to the small one. The voice comes first: when a reply is due, the background work waits."""
import asyncio
import json
import os
import re
import time
import uuid

from aiohttp import web

import catalog
import me

TALKER = "ornith-9b"
BIG = "qwen4-35b"  # catalog.here says which size of it is on this SSD
LIMIT = 4.0  # seconds from the end of the user's speech to the start of the reply; above it the background work waits until the call ends
SYSTEM = """You are VOSA on a phone call with [NAME]. Speak English; Czech words may come up.
Answer in 1 or 2 short spoken sentences. No lists, no markdown, no emoji. Ask at most one question at a time.
A bigger model does the real work (files, research, writing) in the background. When [NAME] asks for such work, say briefly that it is being started. Never claim that it is finished unless a line that starts with [work] says so.
{news}"""
NOTES = {"type": "object", "properties": {"note": {"type": "string", "maxLength": 160}, "task": {"type": "string", "maxLength": 400}, "answer": {"type": "string", "maxLength": 300}},
         "required": ["note", "task", "answer"], "additionalProperties": False}
FIRST = re.compile(r"(\S+(?:\s+\S+){3,}?[,;:.!?])\s", re.S)
SENTENCE = re.compile(r"(.+?(?:[.!?](?=\s)|[!?]|(?<!\d)\.))(\s+|$)", re.S)  # "It is 3." may go on with "5 degrees"


ORDER = re.compile(r"\b(write|draft|make|create|build|prepare|plan|find|look up|search|research|summari[sz]e|translate|compare|check|fix|change|add|send|book|remind|note|save|open|draw|"
                   r"generate|calculate|list|sort|collect|organi[sz]e|do it|napi[s\u0161]|ud\u011blej|najdi|p\u0159iprav)\b", re.I)


def wants_work(said):
    """A plain question was already answered in the call. Only an order becomes work, also one put politely ("Can you find ...?")."""
    return bool(ORDER.search(said)) and not re.match(r"\s*(what|who|when|where|why|which|how (many|much|old|far|long))\b", said, re.I)


class Call:
    def __init__(self, app, chat):
        self.app, self.chat = app, chat
        self.talk, self.notes, self.tasks, self.news = [], [], [], []
        self.saved = 0             # so many lines of the talk are in the chat already
        self.turn = asyncio.Lock()  # who speaks again before the reply is over is heard next, not at the same time
        self.open = None           # a question of the big model that the small one has to ask
        self.started, self.latency, self.held = time.time(), [], False
        self.free = asyncio.Event()  # set while nobody waits for a reply
        self.free.set()
        self.worker = self.noting = None
        self.unnoted = []          # turns that were not read for notes yet
        self.on = True

    def tell(self, **d):
        self.app.emit("call", {"chat": self.chat["id"], **d})

    async def begin(self):
        """The small model on the graphics card, hearing beside it, the big model in RAM when there is room for it."""
        m = self.app.models
        for n in ("main", "second"):
            if m.slots[n].model not in (None, catalog.here(m.models, TALKER)):
                await m.unload(n)
        await m.ensure(catalog.here(m.models, TALKER), 8192, "main", tight=True)
        await self.app.voice.start_hearing(gpu=self.app.hw["build"].startswith("cuda") and self.app.hw["vram_mb"] >= 10000)
        await self.app.voice.speak("Ready.")
        self.tell(state="ready", talker=m.models[catalog.here(m.models, TALKER)]["name"], worker=m.models[catalog.here(m.models, BIG)]["name"])

    def save(self):
        """The talk goes into the chat turn by turn, so that nothing is lost when VOSA or the PC goes off in the middle of a call."""
        db, cid = self.app.db, self.chat["id"]
        c = db.chat(cid)
        if not c:  # deleted during the call
            return None
        for m in self.talk[self.saved:]:
            db.add_message(cid, m["role"], m["content"], [{"type": "text", "id": uuid.uuid4().hex[:8], "text": m["content"]}],
                           [{"role": "assistant", "content": m["content"]}] if m["role"] == "assistant" else None, {"name": "Voice call"} if m["role"] == "assistant" else None)
        self.saved = len(self.talk)
        call = {"minutes": round((time.time() - self.started) / 60, 1), "notes": self.notes}
        db.set_chat(cid, extra={**c["extra"], "call": {**call, "open": [t["task"] for t in self.tasks if t["state"] != "done"], "results": [t["result"] for t in self.tasks if t["state"] == "done"]}} if self.on else
                    {**{k: v for k, v in c["extra"].items() if k != "voice"}, "call": call})
        return db.chat(cid)

    async def reply(self, wav, text=None):
        async with self.turn:
            return await self._reply(wav, text)

    async def _reply(self, wav, text=None):
        """One spoken turn: hear, answer sentence by sentence. Returns the transcript, the reply and the time to the first sound."""
        t0 = time.time()
        self.free.clear()
        if self.noting and not self.noting.done():
            self.noting.cancel()  # the user speaks: notes can wait
        try:
            text = text or await self.app.voice.listen(wav)
            if not text:
                return {"text": "", "reply": "", "first": None}
            t_heard = time.time() - t0
            self.tell(state="heard", text=text)
            asked, self.open = self.open, None
            news = "\n".join(self.news[-3:])
            if asked:
                news += f"\nThe big model needs to know: {asked['question']} {me.name} is probably answering that now."
            waiting = next((t for t in self.tasks if t.get("question") and not t.get("asked")), None)
            if waiting:
                news += f"\nBefore anything else, ask {me.name} this for the big model: {waiting['question']}"
                waiting["asked"] = True
                self.open = waiting
            self.talk.append({"role": "user", "content": text})
            first, spoken, buf, n = None, [], "", 0
            queue = asyncio.Queue()

            async def on_delta(kind, piece):
                nonlocal buf
                if kind == "text":
                    buf += piece
                    if not n and not queue.qsize() and (m := FIRST.match(buf)):  # the first words start the voice, the rest follows while it speaks
                        queue.put_nowait(m[1].strip())
                        buf = buf[m.end():]
                    while m := SENTENCE.match(buf):
                        queue.put_nowait(m[1].strip())
                        buf = buf[m.end():]

            async def think():
                m = self.app.models
                await m.ensure(catalog.here(m.models, TALKER), 8192, "main", tight=True)  # it may have stopped since the last words
                r = await self.app.models.chat("main", [{"role": "system", "content": me.fill(SYSTEM.format(news=news))}] + self.talk[-16:], None, on_delta, temperature=0.4,
                                               max_tokens=110, chat_template_kwargs={"enable_thinking": False})
                if buf.strip():
                    queue.put_nowait(buf.strip())
                queue.put_nowait(None)
                return r["text"].strip()
            job = asyncio.create_task(think())
            job.add_done_callback(lambda j: (j.cancelled() or j.exception()) and queue.put_nowait(None))  # without an end the call would stay silent for ever
            while (s := await queue.get()) is not None:
                wav_out = await self.app.voice.speak(s)
                if first is None:
                    first = time.time() - t0
                name = f"{uuid.uuid4().hex}.wav"
                self.app.call_audio[name] = wav_out
                n += 1
                spoken.append(s)
                self.tell(state="say", text=s, audio=name, n=n)
            try:
                answer = await job
            except Exception:
                self.talk.pop()
                raise
            self.talk.append({"role": "assistant", "content": answer})
            self.save()
            self.latency.append(first or 0)
            self.tell(state="said", first=round(first or 0, 2), heard=round(t_heard, 2))
            if self.worker and not self.worker.done() and first and first > LIMIT and not self.held:
                self.held = True  # the voice lags: the work goes on after the call
                self.tell(state="work", text="Paused until the call ends, so that the voice stays fast", work="held")
            self.unnoted.append((text, answer, asked))
            self.noting = asyncio.create_task(self.note())
            return {"text": text, "reply": answer, "first": first, "heard": t_heard}
        finally:
            self.free.set()

    async def note(self):
        """After each turn: what is worth noting, and whether there is work for the big model. A turn stays on the list until it was read."""
        await asyncio.sleep(0.3)
        while self.unnoted:
            await self.note_one(*self.unnoted[0])
            self.unnoted.pop(0)

    async def note_one(self, said, answer, asked):
        try:
            r = await self.app.models.chat("main", [{"role": "user", "content":
                f"Phone call. {me.name} said: \"{said}\"\nThe assistant replied: \"{answer}\"\n" + (f"A pending question to {me.name} was: \"{asked['question']}\"\n" if asked else "") +
                f"Fill in three fields. note: one lasting fact about {me.name} or a wish, in a few words; empty if there is none. "
                f"task: when {me.name} gives an order for work (write, make, find, look up, plan, translate, save), that order as one full sentence with every detail that was given, also when the assistant has already answered; empty for questions, small talk and thanks. "
                f"answer: {me.name}'s answer to the pending question; empty without one."}], temperature=0, max_tokens=220, chat_template_kwargs={"enable_thinking": False},
                response_format={"type": "json_schema", "json_schema": {"name": "notes", "strict": True, "schema": NOTES}})
            d = json.loads(r["text"])
        except Exception as e:
            self.app.emit("log", {"text": f"notes: {e}"})
            return
        if asked:
            asked["reply"] = d["answer"].strip() or said
            asked["go"].set()
        if d["note"].strip():
            self.notes.append(d["note"].strip())
            self.save()
            self.tell(state="notes", notes=self.notes)
        if d["task"].strip() and not asked and wants_work(said):
            self.tasks.append({"id": uuid.uuid4().hex[:6], "task": d["task"].strip(), "said": said, "state": "waiting", "go": asyncio.Event()})
            self.save()
            self.tell(state="work", text=d["task"].strip(), work="waiting")
            if self.worker is None or self.worker.done():
                self.worker = asyncio.create_task(self.work())

    async def work(self):
        """The big model in the background. It reads and writes in RAM on the processor, so the graphics card stays with the voice."""
        m = self.app.models
        if self.held or not self.room():
            self.held = True
            self.tell(state="work", text="Waiting until the call ends: both models do not fit in memory together", work="held")
            return
        while self.on and (t := next((t for t in self.tasks if t["state"] == "waiting"), None)):
            t["state"] = "running"
            try:
                await m.ensure(catalog.here(m.models, BIG), 8192, "second", gpu=False, low=True)
                self.tell(state="work", text=t["task"], work="running")
                t["started"] = time.time()
                r = await self.ask(f"{me.name} asked for this on the phone: {t['task']}\nThe exact words: {t['said']}\nIs an important detail missing, without which the result would be useless? "
                                   "If so, give the one question to ask, short. Otherwise an empty string.",
                                   {"type": "object", "properties": {"question": {"type": "string", "maxLength": 160}}, "required": ["question"]}, 80)
                q = json.loads(r)["question"].strip()
                if q:
                    t["question"] = q
                    self.tell(state="question", text=q)
                    while self.on and not t["go"].is_set() and not self.held:
                        await asyncio.sleep(0.2)
                if not self.on or self.held:
                    t["state"] = "waiting"
                    return
                t["result"] = await self.ask(f"Do this for {me.name}: {t['task']}\nThe exact words: {t['said']}" + (f"\nYou asked: {t['question']} The answer was: {t['reply']}" if t.get("reply") else "") +
                                             "\nGive the finished result, complete but short.", None, 600)
                t["state"] = "done"
                self.save()
                self.news.append(f"[work] Finished: {t['task']} Result: {t['result'][:400]}")
                self.tell(state="work", text=t["task"], work="done", result=t["result"])
            except asyncio.CancelledError:
                t["state"] = "waiting"
                raise
            except Exception as e:
                t["state"] = "waiting"
                self.held = True
                self.tell(state="work", text=f"The big model waits for the end of the call ({str(e)[:120]})", work="held")
                return

    def room(self):
        """The big model has to fit in free RAM. Measured on 22 Dec 2026 with 32 GB: reading it from the SSD during a call made one reply take 27 s."""
        import psutil
        return psutil.virtual_memory().available > self.app.models.models[catalog.here(self.app.models.models, BIG)]["size"] * 0.75 and self.app.hw["vram_mb"] >= 10000

    async def ask(self, prompt, schema, tokens):
        """The big model writes in short pieces and lets a waiting reply go first."""
        extra = {"response_format": {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}}} if schema else {}

        async def polite(kind, piece):
            await self.free.wait()  # while the call needs the processor, nothing is read, so the server pauses writing
            if self.held or not self.on:
                raise RuntimeError("stopped for the voice")
        return (await self.app.models.chat("second", [{"role": "user", "content": prompt}], None, polite, temperature=0.3, max_tokens=tokens,
                                           chat_template_kwargs={"enable_thinking": False}, **extra))["text"]

    async def end(self):
        self.on = False
        if self.unnoted and (self.noting is None or self.noting.done()):
            self.noting = asyncio.create_task(self.note())
        if self.noting:
            await asyncio.wait({self.noting}, timeout=20)
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.wait({self.worker}, timeout=10)
        await self.app.models.unload("second")
        await self.app.voice.close()
        db, cid = self.app.db, self.chat["id"]
        talk = [f"{me.name if m['role'] == 'user' else 'VOSA'}: {m['content']}" for m in self.talk]
        c = self.save()
        if not c:
            return {"notes": self.notes, "done": [], "left": [], "latency": self.latency, "held": self.held}
        for t in self.tasks:
            if t["state"] == "done":
                db.add_message(cid, "assistant", t["result"], [{"type": "text", "id": uuid.uuid4().hex[:8], "text": t["result"]}], [{"role": "assistant", "content": t["result"]}],
                               {"name": self.app.models.models[catalog.here(self.app.models.models, BIG)]["name"], "work": t["task"]})
        left = [t for t in self.tasks if t["state"] != "done"]
        if not c["title"] and talk:
            await self.app.agent.name_chat(db.chat(cid))
        self.app.emit("chat", db.chat(cid))
        if left:  # the rest goes to the big model as a normal message, with the notes of the call
            text = "From our call, please do this now:\n" + "\n".join(f"- {t['task']}" + (f" ({t['question']} {t['reply']})" if t.get("reply") else "") for t in left) + \
                   ("\n\nNotes of the call:\n" + "\n".join("- " + n for n in self.notes) if self.notes else "")
            db.set_chat(cid, model=catalog.here(self.app.models.models, BIG))
            self.app.agent.start(cid, text)
        return {"notes": self.notes, "done": [t["task"] for t in self.tasks if t["state"] == "done"], "left": [t["task"] for t in left], "latency": self.latency, "held": self.held}


def install(app):
    app.call, app.call_audio = None, {}
    for c in app.db.q("select id from chats where extra like '%\"voice\": true%'"):  # VOSA was closed in the middle of a call
        extra = {k: v for k, v in app.db.chat(c["id"])["extra"].items() if k != "voice"}
        cut = extra.get("call") or {}
        if not app.db.messages(c["id"]):  # nobody had said anything yet
            app.db.x("delete from chats where id=?", c["id"])
            continue
        for t in cut.pop("results", []):
            app.db.add_message(c["id"], "assistant", t, [{"type": "text", "id": uuid.uuid4().hex[:8], "text": t}], [{"role": "assistant", "content": t}], {"name": "Voice call"})
        if left := cut.pop("open", None):
            t = "The call broke off because VOSA was closed. This was asked for and is not done yet:\n\n" + "\n".join("- " + x for x in left) + '\n\nWrite "continue" and it is done now.'
            app.db.add_message(c["id"], "assistant", t, [{"type": "text", "id": uuid.uuid4().hex[:8], "text": t}], [{"role": "assistant", "content": t}], {"name": "Voice call"})
        app.db.set_chat(c["id"], extra=extra, **({} if app.db.chat(c["id"])["title"] else {"title": "Voice call"}))
    r = app.web.router

    async def post_call(req):
        d = await req.json()
        if d["do"] == "start":
            for m in (TALKER, BIG):
                if catalog.here(app.models.models, m) not in app.models.models:
                    raise ValueError("A call needs a small and a big model, and one of them is missing on this SSD. SETUP.md says which.")
            if app.call:  # the window was loaded again in the middle of it: nobody hears that call any more
                before, app.call = app.call, None
                await before.end()
            if app.agent.tasks:
                raise ValueError("A chat is still working. Wait for it or stop it, then call.")
            if app.agent.gpu.locked():  # a film needs the whole graphics memory
                raise ValueError("The graphics card is busy, for example with a film in the studio. Wait for it or stop it, then call.")
            old = app.db.chat(d["chat"]) if d.get("chat") else None
            chat = old or app.db.new_chat(model=catalog.here(app.models.models, BIG) if catalog.here(app.models.models, BIG) in app.models.models else "auto")
            app.db.set_chat(chat["id"], extra={**chat["extra"], "voice": True})
            app.call = Call(app, app.db.chat(chat["id"]))
            try:
                await app.call.begin()
            except Exception:
                app.call = None
                if old:  # with the mark of a call it would have no tools for ever
                    app.db.set_chat(chat["id"], extra=old["extra"])
                else:
                    app.db.x("delete from chats where id=?", chat["id"])
                await app.voice.close()
                raise
            return web.json_response({"chat": chat["id"], "talker": app.models.models[catalog.here(app.models.models, TALKER)]["name"], "worker": app.models.models[catalog.here(app.models.models, BIG)]["name"]})
        if not app.call:
            raise ValueError("There is no call.")
        c, app.call = app.call, None
        out = await c.end()
        app.call_audio.clear()
        return web.json_response({**out, "chat": c.chat["id"]})

    async def post_call_turn(req):
        if not app.call:
            raise ValueError("There is no call.")
        out = await app.call.reply(await req.read())
        return web.json_response(out)

    async def get_call_audio(req):
        b = app.call_audio.pop(req.query["name"], None)
        return web.Response(body=b, content_type="audio/wav") if b else web.Response(status=404)
    r.add_post("/api/call", post_call)
    r.add_post("/api/call_turn", post_call_turn)
    r.add_get("/api/call_audio", get_call_audio)
    if os.environ.get("VOSA_TEST"):
        async def state(req):
            c = app.call
            return web.json_response(None if not c else {"tasks": [{k: v for k, v in t.items() if k != "go"} for t in c.tasks], "notes": c.notes, "latency": c.latency, "held": c.held})
        r.add_get("/api/test_call", state)
