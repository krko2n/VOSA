"""Speed: what VOSA remembers instead of doing it again must be right all the same. No model needed."""
import asyncio
import json
import os
import time

from harness import DATA, OUT, check


async def test_drawn_in_pieces(v):
    """An answer that is drawn piece by piece looks exactly like one that is drawn at once."""
    r = await v.page.evaluate("""async () => {
      const { grow, markdown } = await import('/ui/blocks.js'), { h } = await import('/ui/core.js');
      const bits = ['word ', 'two words ', '\\n', '\\n\\n', '\\n\\n', '# Title\\n', '- item\\n', '  - deep\\n', '1. one\\n', '```js\\n', '```\\n', '```\\n', '  ```py\\n', '| a | b |\\n', '|---|---|\\n', '| 1 | 2 |\\n', '> quote\\n', '---\\n',
        '**bold** ', '`code` ', '[x](https://a.b/c) ', '[1] ', '   \\n', '\\r\\n', '[[part: chart | x]]\\n', '[[part: qu', '    more\\n', '#', '-', '|', '   ```js\\n', '   ```\\n', '~~~\\n', '> - q\\n', '  \\n', '***', '$x^2$ ', '$$', '\\\\['];
      let seed = 7, steps = 0; const R = n => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) % n, look = e => { const d = e.cloneNode(true); d.normalize(); return d.innerHTML; };
      for (let t = 0; t < 400; t++) {
        let s = ''; for (let i = 5 + R(35); i--;) s += bits[R(bits.length)];
        const el = h('div.answer');
        for (let at = 0; at < s.length;) {
          at = Math.min(s.length, at + 1 + R(9)); const text = s.slice(0, at); grow(el, { text }); steps++;
          if (look(el) !== look(h('div.answer', {}, markdown(text.replace(/\\[\\[\\s*part\\s*:[^\\]]*(\\]\\]?|$)/gi, ''))))) return { steps, bad: text };
        }
      }
      return { steps };
    }""")
    check("bad" not in r, f"drawn in another way: {r}")
    return f"{r['steps']} steps the same"


async def test_markdown(v):
    """What models write all the time is drawn as it is meant: a code box and a second paragraph inside a list, poems and addresses line by line, signs inside tables."""
    want = {
        "1. Do:\n   ```bash\n   a\n     b\n   ```\n2. Then": "<ol><li>Do:<pre>a\n  b</pre></li><li>Then</li></ol>",
        "- a\n\n  more\n\n- b": "<ul><li>a<p>more</p></li><li>b</li></ul>",
        "Roses,  \nviolets.\nEnd": "<p>Roses,<br>violets.<br>End</p>",
        "| A | B |\n|---|---|\n| `x \\| y` | 1<br>2 |": "<table><tr><th>A</th><th>B</th></tr><tr><td><code>x | y</code></td><td>1<br>2</td></tr></table>",
        "````md\n```js\nx\n```\n````": "<pre>```js\nx\n```</pre>",
        "3 * 4 * 5 and __init__ and D:\\_a_\\b": "<p>3 * 4 * 5 and __init__ and D:\\_a_\\b</p>",
        "##### Small": "<h4>Small</h4>",
        "1. Make:\n   ```\n   all:\n   \tgcc\n   ```": "<ol><li>Make:<pre>all:\n\tgcc</pre></li></ol>",
        "5 \\* 3 = \\$15&nbsp;&lt; D:\\_x and src\\*.py": "<p>5 * 3 = $15&nbsp;&lt; D:\\_x and src\\*.py</p>",
        "*a **b** c* 2**3 + 4**5 `a\nb` `<br>`": "<p><em>a <strong>b</strong> c</em> 2**3 + 4**5 <code>a b</code> <code>&lt;br&gt;</code></p>",
        "$x^2$ costs $5 and $10": "<p><math><mrow><msup><mi>x</mi><mn>2</mn></msup></mrow></math> costs $5 and $10</p>",
        "\\[\n\\frac{a}{\\pi}\n\\]": "<div><math><mrow><mfrac><mi>a</mi><mi>\u03c0</mi></mfrac></mrow></math></div>",
        "[w](https://a.b/P_(d)) <script>x</script>": '<p><a href="https://a.b/P_(d)">w</a> &lt;script&gt;x&lt;/script&gt;</p>'}
    got = await v.page.evaluate("""async l => { const { markdown } = await import('/ui/blocks.js'), { h } = await import('/ui/core.js');
      return l.map(s => { const e = h('div', {}, markdown(s)); e.querySelectorAll('.codebox').forEach(c => c.replaceWith(c.querySelector('pre'))); e.querySelectorAll('*').forEach(x => [...x.attributes].forEach(a => a.name !== 'href' && a.name !== 'start' && x.removeAttribute(a.name))); return e.innerHTML.replaceAll(' start="1"', ''); }); }""", list(want))
    for (src, w), g in zip(want.items(), got):
        check(g == w, f"{src!r} was drawn as {g!r}")
    return f"{len(want)} texts drawn as meant"


async def test_command_memory(v):
    """The files as they were before a command come from memory when nothing touched them, and never when something did."""
    d = OUT / "speed"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.txt").write_text("one\n", "utf8")
    (d / "b.txt").write_text("one\n", "utf8")
    c = (await v.post("chat", mode="code", folder=str(d), perm="yolo"))["id"]

    async def run(cmd):
        await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {"command": cmd}}])
        await v.post("send", chat=c, text="go")
        t0 = time.time()
        while (await v.get(f"chat?id={c}"))["state"] != "done":
            check(time.time() - t0 < 60, "no end")
            await asyncio.sleep(0.1)
        return {os.path.basename(x["path"]): (x["add"], x["rem"]) for x in await v.get(f"changes?chat={c}")}
    check(await run("echo hello") == {}, "a command that changes nothing left a change")
    (d / "b.txt").write_text("by hand\nby hand\n", "utf8")  # somebody else, between two commands
    got = await run("echo two>> a.txt")
    check(got == {"a.txt": (1, 0)}, f"after the second command: {got}")
    got = await run("echo three>> b.txt")
    check(got == {"a.txt": (1, 0), "b.txt": (1, 0)}, f"the change by hand was counted as one of the chat: {got}")
    return "2 changes, the one by hand is not among them"


async def test_thoughts_stay(v):
    """After a job the model gets the same text again that it has read, thoughts included, while there is room; else none of them."""
    import agent
    from db import DB
    db = DB(DATA / "speed.db")
    try:
        a = agent.Agent(db, None, None, lambda *x: None)
        chat = db.new_chat(mode="code")
        db.add_message(chat["id"], "user", "do it")
        job = [{"role": "assistant", "content": "", "reasoning_content": "I look first. " * 20, "tool_calls": [{"id": "1", "type": "function", "function": {"name": "list_files", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "1", "content": "a.txt"}, {"role": "assistant", "content": "Done."}]
        db.add_message(chat["id"], "assistant", "Done.", [], job)
        db.add_message(chat["id"], "user", "and now?")
        roomy, tight = a.history(chat, ctx=32768), a.history(chat, ctx=100)
        check(roomy[1:4] == job, "with room, the job is not the same text any more")
        check(not any("reasoning_content" in m for m in tight) and len(tight) == len(roomy), "without room, the thoughts are still there")
    finally:
        db.c.close()
    return "the same with room, shorter without"


async def test_found_again(v):
    """The search finds the last words of an answer that was saved many times, also after a new start."""
    from db import DB
    f = DATA / "speed-search.db"
    db = DB(f)
    c = db.new_chat()["id"]
    m = db.add_message(c, "assistant", "")
    other = db.add_message(c, "user", "walrus")
    for w in ("first", "second", "pelican"):
        db.save_message(m, w, [], [], {})
    db.c.close()
    db = DB(f)
    db.save_message(m, "flamingo", [], [], {})
    hits = {w: [r["msg"] for r in db.search(w)] for w in ("pelican", "flamingo", "walrus")}
    db.c.close()
    check(hits == {"pelican": [], "flamingo": [m], "walrus": [other]}, f"found: {hits}")
    return "found under its last words only"


class Engine:
    """Stands in for llama-server: keeps no model, but writes and reads the files of its slot."""
    async def __aenter__(self):
        import models
        from aiohttp import web
        self.log, self.slow, self.late, self.fail, self.cold = [], 0, 0, False, False

        async def chat(req):
            body = await req.json()
            words = body["messages"][-1]["content"]
            self.log.append(("ask", words))
            if self.late:
                await asyncio.sleep(self.late)
                return web.Response()  # the other side is gone
            r = web.StreamResponse()
            await r.prepare(req)
            n = 50000 if len(body["messages"]) > 1 else 20
            await r.write(b'data: {"prompt_progress": {"processed": %d, "total": %d, "cache": %d}}\n\n' % (n, n, 0 if self.cold else n))
            await r.write(b'data: {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}], "usage": {"total_tokens": %d}, "timings": {"prompt_n": 600, "prompt_per_second": 300}}\n\ndata: [DONE]\n\n' % n)
            return r

        async def slot(req):
            do, f = req.query["action"], models.SAVED / (await req.json())["filename"]
            self.log.append((do, f.name))
            if do == "save":
                f.write_bytes(b"x" * 100)
                await asyncio.sleep(self.slow)
            return web.json_response({"n_saved": 50000, "n_restored": 50000}, status=400 if self.fail else 200)
        app = web.Application()
        app.add_routes([web.post("/v1/chat/completions", chat), web.post("/slots/0", slot)])
        self.run = web.AppRunner(app)
        await self.run.setup()
        site = web.TCPSite(self.run, "127.0.0.1", 0)
        await site.start()
        self.m = m = models.Manager({"build": "cpu", "vram_mb": 0})
        m.models = {"m": {"kv_bytes_per_token": 1, "sampling": {}, "arch": "x", "file": "m", "name": "m"}}
        self.s = s = m.slots["main"]
        s.port = site._server.sockets[0].getsockname()[1]
        s.kind = "speedtest0"
        self.fresh()
        return self

    def fresh(self):
        """As after a new start of the engine."""
        self.s.clean()
        self.s.model, self.s.state, self.s.proc = "m", "ready", type("Proc", (), {"poll": lambda s: None})()

    def files(self):
        import models
        return sorted(f.name for f in models.SAVED.glob("*-speedtest0-*.bin")) + [f.name for f in [models.PART] if f.exists()]

    async def ask(self, chat, words, start="You help.", **k):
        self.log.clear()
        await self.m.chat("main", [{"role": "system", "content": start}, {"role": "user", "content": words}], owner=chat, **k)
        return [x[0] for x in self.log]

    async def __aexit__(self, *e):
        self.m._stir()
        for c in ("aaa", "bbb"):
            self.m.forget(c)
        await self.m.http.close()
        await self.run.cleanup()


async def test_read_state(v):
    """What a chat has read comes back after a new start of the engine, only to the same chat with the same start, and never outlives the chat or a deleted fact."""
    import models
    async with Engine() as e:
        m = e.m
        check(await e.ask("aaa", "one") == ["ask"], "a new chat asked for a saved state")
        await m.store()
        check(len(e.files()) == 1 and "-aaa-" in e.files()[0], f"saved: {e.files()}")
        await m.store()
        check([x[0] for x in e.log] == ["ask", "save"], "the same text was written twice")
        e.fresh()
        check(await e.ask("bbb", "two") == ["ask"], "another chat got the state")
        check(await e.ask("aaa", "three") == ["ask", "restore", "ask"] and e.log[0][1] == "Hi", f"the state in the slot was not moved away first: {e.log}")
        check(await e.ask("aaa", "four") == ["ask"], "restored again without need")
        # a question beside the chat stands in the slot: the chat comes to the front before it is saved, but only when that costs nothing
        await m.chat("main", [{"role": "user", "content": "A title"}])
        e.log.clear()
        m.saved.clear()
        await m.store()
        check([x[0] for x in e.log] == ["ask", "save"] and e.log[0][1] == "four", f"the title was saved: {e.log}")
        await m.chat("main", [{"role": "user", "content": "A title"}])
        e.log.clear()
        m.saved.clear()
        e.cold = True
        await m.store()
        check([x[0] for x in e.log] == ["ask"], "the whole chat was read to save it")
        e.cold = False
        # another start of the text, another engine
        e.fresh()
        check(await e.ask("aaa", "five", start="You help. More.") == ["ask"], "a state with another start was used")
        e.fresh()
        e.s.kind = "speedtest1"
        check(await e.ask("aaa", "five") == ["ask"], "a state of another engine was used")
        e.s.kind = "speedtest0"
        # a state that does not load
        e.fresh()
        e.fail = True
        check(await e.ask("aaa", "six") == ["restore", "ask"] and not e.files(), "after a failed restore the file is still there, or the chat did not go on")
        await m.store()
        check(not e.files(), f"a failed save left {e.files()}")
        e.fail = False
        # Stop while it is written
        e.slow = 5
        job = asyncio.create_task(m.store())
        await asyncio.sleep(0.3)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        check(not e.files() and not m.writing, f"after Stop: {e.files()}")
        # in a quiet moment only when a good part is new: each time the whole state is written
        await e.ask("aaa", "seven")
        await m.store()
        name = e.files()[0]
        for have, saves in ((40000, 0), (30000, 1)):  # of 50,000; reading 10,000 takes 33 seconds here
            m.saved[name] = have
            e.log.clear()
            await m.store(least=20)
            check(len([x for x in e.log if x[0] == "save"]) == saves, f"{have} of 50,000 were saved already: {e.log}")
        m.void("aaa")
        await e.ask("aaa", "eight")
        # deleted while it is written
        e.slow = 0.6
        job = asyncio.create_task(m.store())
        await asyncio.sleep(0.2)
        m.forget("aaa")
        await job
        check(not e.files(), "a deleted chat was saved")
        # a deleted fact
        e.slow = 0
        await e.ask("bbb", "my cat is \"Otter\"")
        await m.store()
        check(len(e.files()) == 1, "nothing saved")
        m.wipe(["cat is \"Otter\""])
        await m.store()
        check(not e.files(), "a deleted fact is still on the SSD")
        # Stop before the engine begins to read the next request: the slot still holds the fact
        e.late = 5
        job = asyncio.create_task(e.ask("bbb", "without it"))
        await asyncio.sleep(0.3)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        e.late = 0
        await m.store()
        check(not e.files(), "after Stop the old text with a deleted fact was saved")
        await e.ask("bbb", "my cat is \"Otter\"")
        # the fact is there again: chats with it are saved again; made longer, it is no secret either
        m.wipe([], ["my cat is \"Otter\" and five"])
        await m.store()
        check(len(e.files()) == 1, "a fact that was added again still keeps its chats from being saved")
        # going back in the chat: what was taken back is on the SSD no more, also when it is just written, and the shorter chat is saved again
        m.void("bbb")
        await m.store()
        check(not e.files(), f"after going back the old state is still there: {e.files()}")
        await e.ask("bbb", "shorter")
        e.slow = 0.6
        job = asyncio.create_task(m.store())
        await asyncio.sleep(0.2)
        m.void("bbb")
        await job
        e.slow = 0
        check(not e.files(), "a chat that went back while it was written is on the SSD as it was before")
        await e.ask("bbb", "shorter")
        await m.store()
        check(len(e.files()) == 1, "after going back nothing is saved any more")
        # Windows does not let go of the file: it goes later
        real, cut = type(models.SAVED).unlink, models.os.truncate

        def held(*a, **k):
            raise PermissionError("in use")
        type(models.SAVED).unlink = models.os.truncate = held
        try:
            m.wipe(["shorter"])
        finally:
            type(models.SAVED).unlink, models.os.truncate = real, cut
        check(len(e.files()) == 1, "the test held nothing")
        m.sweep()
        check(not e.files(), "a file that was in use was not deleted later")
        m.unsaid.clear()
        # no room
        real, models.STATES = models.STATES, 10
        await m.store()
        models.STATES = real
        check(not e.files(), "the limit was not kept")
        real, models.shutil.disk_usage = models.shutil.disk_usage, lambda p: type("Use", (), {"free": 1000})
        await m.store()
        models.shutil.disk_usage = real
        check(not e.files(), "written although the SSD is nearly full")
        await m.store()
        check(len(e.files()) == 1, "nothing saved in the end")
        m.sweep({"aaa"})
        check(not e.files(), "the state of a chat that no longer exists stayed")
    return "same chat, same start, same engine only; gone after Stop, a failure, a deleted chat and a deleted fact"


async def test_facts_leave(v):
    """The saved states are wiped when a fact is deleted, edited or no longer global, but not when a note is saved or a fact becomes global."""
    import memory
    from db import DB
    f, gone = DATA / "speed-facts.db", []
    f.unlink(missing_ok=True)
    db = DB(f)
    agent = type("Agent", (), {"db": db, "models": type("Models", (), {"wipe": lambda self, texts, known: gone.append(sorted(texts))})()})()
    for i, scope in (("a", "global"), ("b", "global"), ("c", "chat"), ("d", "chat")):
        db.x("insert into memory values(?,?,'x',?,0,1)", i, scope, "fact " + i)
    memory.shrink(agent)
    for sql in ("update memory set scope='global' where id='d'", "update memory set scope='chat' where id='a'", "update memory set text='other' where id='b'", "delete from memory where id='c'"):
        db.x(sql)
        memory.shrink(agent)
    db.c.close()
    check(gone == [[], [], ["fact a"], ["fact b"], ["fact c"]], f"wiped: {gone}")
    return "wiped with the fact"


async def test_pieces_go(v):
    """A state that was cut off while it was written goes at the next start; a second VOSA leaves the one of the first alone."""
    import models
    import psutil
    first, dead, old, stuck = models.SAVED / f"part-{psutil.Process().ppid()}.bin", models.SAVED / "part-999999999.bin", models.SAVED / "held.bin", models.SAVED / "part-x.bin"
    for f in (first, dead, old):
        f.write_bytes(b"x")
    stuck.mkdir(exist_ok=True)  # cannot be deleted like a file, as one that is open on Windows
    try:
        models.Manager({})
        check(first.exists() and not dead.exists() and not old.exists(), "a second VOSA took the file of the first, or left one that nobody needs")
    finally:
        first.unlink(missing_ok=True)
        stuck.rmdir()
    return "2 pieces gone, 1 kept"


async def test_start_stays(v):
    """The instructions of a running chat stay the same when a fact is added or plan mode is switched; a deleted or edited fact is gone from everything."""
    import agent
    import memory
    from db import DB
    f = DATA / "speed-start.db"
    f.unlink(missing_ok=True)
    db = DB(f)
    gone = []
    try:
        a = agent.Agent(db, type("M", (), {"wipe": lambda s, t, known=(): gone.extend(t), "models": {}})(), None, lambda *x: None)
        cid = db.new_chat()["id"]

        def fact(text):
            memory.save(a, {"id": cid}, None, text, "global")
            return db.one("select id from memory where text=?", text)["id"]

        def say(perm="auto"):
            """(instructions, everything after them) as they go to the model with a new message"""
            db.set_chat(cid, perm=perm)
            db.add_message(cid, "user", "hello")
            c = db.chat(cid)
            a.settle(c, next(m for m in reversed(db.messages(cid)) if m["role"] == "user"))
            out = a.system(c), a.history(c, ctx=32768)
            db.add_message(cid, "assistant", "hi", [], [{"role": "assistant", "content": "hi"}])
            return out
        one = fact("likes tea")
        s1, h1 = say()
        check("likes tea" in s1 and "New in" not in str(h1), "the first fact")
        two = fact("likes jazz")
        s2, h2 = say()
        check(s2 == s1 and h2[0] == h1[0] and str(h2).count("likes jazz") == 1, f"a new fact: {h2}")
        s3, h3 = say("plan")
        check(s3 == s1 and h3[:len(h2)] == h2 and "Plan mode is on" in str(h3[-1]) and str(h3).count("likes jazz") == 1, "plan mode on")
        beside = str(a.history(db.chat(cid), told=False))
        check("jazz" not in beside and "Plan mode" not in beside, "a comparison or a picture gets the facts and the plan mode too")
        s4, h4 = say()
        check(s4 == s1 and h4[:len(h3)] == h3 and "Plan mode is off now" in str(h4[-1]), "plan mode off")
        s5, h5 = say()
        check(s5 == s1 and h5[:len(h4)] == h4 and "Plan mode" not in str(h5[-1]), "after plan mode")
        db.x("update memory set pinned=1 where id=?", two)
        check(say()[0] == s1, "a pin changed the start")
        db.x("delete from memory where id=?", two)
        memory.shrink(a)
        s6, h6 = say()
        check(s6 == s1 and "jazz" not in str(h6) and gone == ["likes jazz"], "a deleted fact is still there")
        db.x("update memory set text='likes coffee' where id=?", one)
        memory.shrink(a)
        s7, h7 = say()
        check("tea" not in s7 + str(h7) and (s7 + str(h7)).count("likes coffee") == 1 and gone == ["likes jazz", "likes tea"], f"an edited fact: {s7[-200:]} {h7}")
        db.set("switches", {"memory": False})
        s8, h8 = say()
        check("coffee" not in s8 + str(h8), "the memory is off and still told")
        db.set("switches", {"memory": True})
        s9, h9 = say()
        check((s9 + str(h9)).count("likes coffee") == 1, "the memory is on again and not told")
    finally:
        db.c.close()
    return "one start for 6 messages; deleted and edited facts gone"


async def test_thoughts_go_once(v):
    """Thoughts that had to go for room stay away when there is more room later: otherwise the text would change twice."""
    import agent
    import rewind
    from db import DB
    db = DB(DATA / "speed-plain.db")
    try:
        a = agent.Agent(db, None, None, lambda *x: None)
        cid = db.new_chat(mode="code")["id"]
        step = lambda w: [{"role": "assistant", "content": w, "reasoning_content": "I think. " * 100}]
        db.add_message(cid, "user", "do it")
        db.add_message(cid, "assistant", "a", [], step("a"))
        db.add_message(cid, "user", "more")
        small = a.history(db.chat(cid), ctx=300)
        db.add_message(cid, "assistant", "b", [], step("b"))
        db.add_message(cid, "user", "and more")
        big = a.history(db.chat(cid), ctx=65536)
        check(big[:3] == small and "reasoning_content" not in small[1] and "reasoning_content" in big[3], f"{big}")
        # going back to the first message: the numbers are used again, and the thoughts of the new answers stay
        app = type("App", (), {"db": db, "agent": a, "models": type("M", (), {"void": lambda s, c: None})(), "emit": lambda s, *x: None})()
        rewind.Rewind(app).cut(db.chat(cid), 1)
        for w in ("do it", "more"):
            db.add_message(cid, "user", w)
            db.add_message(cid, "assistant", w, [], step(w))
        check(str(a.history(db.chat(cid), ctx=65536)).count("reasoning_content") == 2, "after going back the new thoughts are dropped")
    finally:
        db.c.close()
    return "gone once, the new ones stay"


async def test_same_words_again(v):
    """A file with a wrong name gives the model the same words each time; anything else would make it read the whole chat again."""
    import readers
    from openpyxl import Workbook
    f = DATA / "speed.docx"
    Workbook().save(f)
    said = []
    for _ in range(2):
        try:
            readers.as_text(f)
        except ValueError as e:
            said.append((str(e), bytearray(9999)))  # keeps the memory in use, so that the next try gets another place
    check(len(said) == 2 and said[0][0] == said[1][0] and "0x" not in said[0][0], f"said: {[x for x, _ in said]}")
    return said[0][0]


async def test_thoughts_go_first(v):
    """When the memory gets full, the thoughts of earlier answers go before the job loses its steps or stops."""
    import agent
    old = {"role": "assistant", "content": "", "reasoning_content": "x" * 4000}
    new = {"role": "assistant", "content": "", "reasoning_content": "y" * 4000}
    msgs = [{"role": "system", "content": "s"}, old, new]
    check(agent.lighter(msgs, 2) == 1000 and "reasoning_content" not in msgs[1] and msgs[2] is new, "the wrong thoughts went")
    check("reasoning_content" in old and agent.lighter(msgs, 2) == 0, "the saved chat was changed, or the thoughts counted twice")
    return "1,000 tokens back"


async def test_only_what_is_new(v):
    """Steps that go in alone and messages that keep their place look exactly like a chat that is drawn from nothing."""
    c = (await v.post("chat", mode="code", title="speed"))["id"]
    r = await v.page.evaluate("""async id => {
      const { S, fire } = await import('/ui/core.js'), { thread, openChat } = await import('/ui/thread.js'), wait = () => new Promise(r => requestAnimationFrame(() => setTimeout(r, 5)));
      await openChat(id); const kinds = ['step', 'think', 'text', 'step', 'plan', 'note', 'step', 'steer', 'step'], bad = [];
      const make = (t, i) => ({ id: t + i, type: t, text: 'Word `' + i + '` **b** [1]', icon: 'file', kind: 'read', status: 'running', seconds: i, steps: t === 'plan' ? [{ text: 'a', state: 'open' }] : undefined });
      S.msgs = [1, 2, 3, 4, 5].flatMap(i => [{ id: 'u' + i, seq: 2 * i - 1, role: 'user', text: 'Q' + i, blocks: [], meta: {} }, { id: 'a' + i, seq: 2 * i, role: 'assistant', text: 'A' + i, blocks: [make('text', i)], meta: { name: 'M', sources: [{ n: 1, title: 't', url: 'http://x/' }] } }]);
      fire('render'); await wait(); const first = document.querySelector('[data-id="a1"]');
      const same = what => { S.jump = true; const a = document.getElementById('thread').cloneNode(true), b = thread()[0].firstChild.cloneNode(true); a.normalize(); b.normalize(); if (a.innerHTML !== b.innerHTML) bad.push(what); };
      S.live = 'a5'; fire('render'); await wait(); same('start');
      for (let i = 0; i < 40; i++) {
        const t = kinds[i % kinds.length], b = make(t, 100 + i); fire('block', { chat: id, message: 'a5', block: b }); if (i % 3) await wait();
        if (t === 'step') fire('block', { chat: id, message: 'a5', block: { ...b, status: 'done', add: 3, detail: 'x' } }); if (t === 'text') fire('delta', { chat: id, message: 'a5', id: b.id, text: ' more\\n\\nwords' });
        if (i % 7 === 0) { const a = S.msgs.filter(m => m.role === 'assistant'); a[i % a.length].meta.rated = i % 2 === 0; fire('render'); } if (i % 11 === 0) { S.msgs.splice(2, 1); fire('render'); }
        await wait(); same(t + i); }
      const kept = first === document.querySelector('[data-id="a1"]'); S.live = null; fire('render'); await wait(); same('end'); await openChat(id); return { bad, kept };
    }""", c)
    await v.post("delete_chat", id=c)
    check(not r["bad"], f"drawn in another way after: {r['bad'][:5]}")
    check(r["kept"], "an old message was drawn again")
    return "40 blocks, the same as drawn from nothing"


async def test_jump(v):
    """A message that was found is on the screen when its chat opens, not the end of the chat."""
    c = (await v.post("chat", mode="chat", title="jump"))["id"]
    try:
        for i in range(12):
            await v.post("test_script", chat=c, calls=[])
            await v.post("send", chat=c, text=f"Question {i}. " + "Many words to fill the screen. " * 60)
            t0 = time.time()
            while (await v.get(f"chat?id={c}"))["state"] != "done":
                check(time.time() - t0 < 60, "no end")
                await asyncio.sleep(0.1)
        await v.page.evaluate("import('/ui/core.js').then(m => m.fire('home'))")
        await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id, 3))", c)
        await asyncio.sleep(0.6)
        at = await v.page.evaluate("(r => [r.top, r.bottom, innerHeight])(document.querySelector('[data-seq=\"3\"]').getBoundingClientRect())")
        check(at[0] < at[2] and at[1] > 0, f"the message is from {at[0]:.0f} to {at[1]:.0f} of {at[2]} px")
        await v.page.evaluate("import('/ui/core.js').then(m => m.fire('home'))")
        moved = await v.page.evaluate("""async id => { await (await import('/ui/thread.js')).openChat(id, 3); const s = document.getElementById('scroll'), at = s.scrollTop;
          s.firstChild.dispatchEvent(new Event('load')); return Math.abs(s.scrollTop - at); }""", c)  # a picture that is there before the first frame
        check(moved < 2, f"a quick picture moved the chat by {moved} px")
    finally:
        await v.post("delete_chat", id=c)
    return "in the middle of the screen"


async def test_opened_as_it_begins(v):
    """A question is sent, or its answer ends, in the moment in which its chat opens in the window: it shows, and it does not stay at work for ever."""
    p, c = v.page, (await v.post("chat", mode="chat", title="as it begins"))["id"]
    slow = [{"name": "run_command", "arguments": {"command": "python -c \"import time; time.sleep(4)\""}}]

    async def opened(then):
        """Opens the chat, and does this after the server has answered but before the window has it."""
        once = []

        async def hold(route):
            r = await route.fetch()
            if not once:
                once.append(1)
                await then()
            await route.fulfill(response=r)
        await v.home()
        await p.route("**/api/messages?*", hold)
        try:
            await p.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
        finally:
            await p.unroute("**/api/messages?*")

    async def begin():
        await v.post("test_script", chat=c, calls=slow)
        await v.post("send", chat=c, text="Go")
        await asyncio.sleep(0.4)

    async def end():
        for _ in range(100):
            await asyncio.sleep(0.2)
            if (await v.get(f"chat?id={c}"))["state"] == "done":
                break
        await asyncio.sleep(0.3)
    try:
        await v.post("chat", id=c, perm="yolo", mode="code")
        await opened(begin)
        check(await p.locator(".turn[data-live]").count() == 1, "the answer that began is not on the screen")
        await opened(end)
        check(await p.locator(".turn").count() == 1 and not await p.locator(".turn[data-live]").count(), "the answer that ended still looks at work")
    finally:
        await v.post("delete_chat", id=c)
    return "shown when it began and quiet when it had ended"


async def test_start_memory(v):
    """What the start remembers about this PC and about the model files is asked again as soon as something is different."""
    import struct

    import gguf_meta as g
    import hw
    f, tries, was = DATA / "speed.gguf", [], (g.HEADS, g._heads, hw.FOUND, hw._try_builds, hw.gpu_memory, hw._card_facts)

    def head(layers):
        t = lambda s: struct.pack("<Q", len(s)) + s
        f.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 2) + t(b"general.architecture") + struct.pack("<I", 8) + t(b"x") + t(b"x.block_count") + struct.pack("<II", 4, layers))
    try:
        g.HEADS, g._heads = DATA / "speed-heads.json", None
        g.HEADS.unlink(missing_ok=True)
        seen = []
        for layers, forget in ((7, 0), (7, 1), (9, 1), (9, 2)):
            if layers not in seen:
                head(layers)
                os.utime(f, (1e9 + layers, 1e9 + layers))
            if forget:
                g._heads = None  # a new start
            if forget == 2:
                g.HEADS.write_text("[1, {", "utf8")  # broken by a power cut
            seen.append(g.facts(str(f))["layers"])
        check(seen == [7, 7, 9, 9], f"layers read: {seen}")
        for odd in ("[" * 100000, '{"a": {"x": 1, "y": 2, "z": 3}}', "null", "\0" * 20):
            g.HEADS.write_text(odd, "utf8")
            g._heads = None
            check(g.facts(str(f))["layers"] == 9, f"the heads with {odd[:20]}")
        hw.FOUND, hw.gpu_memory, card = DATA / "speed-builds.json", lambda: (100, 12000), ["Card", "1.0", 13.0]
        hw.FOUND.unlink(missing_ok=True)
        works = ["cuda13"]
        hw._card_facts, hw._try_builds = lambda: tuple(card), lambda *a: tries.append(1) or works[0]
        a, b = hw.detect(), hw.detect()
        check(len(tries) == 1 and a["build"] == b["build"] == "cuda13" and b["vram_mb"] == a["vram_mb"] > 0, f"{len(tries)} trials: {a} {b}")
        works[0] = "cpu"
        check(hw.recheck(b) and b["build"] == "cpu" and b["vram_mb"] == 0 and hw.detect()["build"] == "cpu", f"the trial after the start changed nothing: {b}")
        for odd in ("[" * 100000, json.dumps({b["computer"]: {"key": hw._key("Card", "1.0", 13.0), "build": []}}), "null"):
            hw.FOUND.write_text(odd, "utf8")
            check(hw.detect()["build"] == "cpu", f"the builds with {odd[:20]}")
        card[1], works[0] = "2.0", "vulkan"
        check(hw.detect()["build"] == "vulkan", "a new driver was not noticed")
    finally:
        g.HEADS, g._heads, hw.FOUND, hw._try_builds, hw.gpu_memory, hw._card_facts = was
    return "remembered, and asked again after a change"


async def test_start_waits(v):
    """While the engine is still being tried after the start, no model loads, also not by its button; and the chess page does not wait for a review that has the engine."""
    import threading

    import chessgame
    import models
    m = object.__new__(models.Manager)
    m.sure = asyncio.create_task(asyncio.sleep(0.3))
    m.slots = {}  # so that ensure() ends with a KeyError as soon as it goes on
    env = {k: os.environ.pop(k, None) for k in ("VOSA_TEST_SLOT",)}
    try:
        t0 = time.time()
        try:
            await m.ensure("x", 1)
        except KeyError:
            pass
        check(time.time() - t0 > 0.25, "it did not wait for the trial")
    finally:
        os.environ.update({k: x for k, x in env.items() if x is not None})
    c = object.__new__(chessgame.Chess)
    c.names, c.first, c.eng, c.eng_lock = None, asyncio.Lock(), type("Engine", (), {"variants": {"chess"}})(), threading.Lock()
    with c.eng_lock:
        check(await asyncio.wait_for(c.known(), 2) == {"chess"}, "the engine that runs was not used")
    return "the load waits, chess does not"


async def test_stays_open(v):
    """What the reader opened in an older answer is still open after the next answer and after the whole window is drawn again."""
    c = (await v.post("chat", mode="code", folder=str(OUT / "speed"), perm="yolo"))["id"]
    (OUT / "speed").mkdir(parents=True, exist_ok=True)

    async def run(calls):
        await v.post("test_script", chat=c, calls=calls)
        await v.post("send", chat=c, text="go")
        t0 = time.time()
        while (await v.get(f"chat?id={c}"))["state"] != "done":
            check(time.time() - t0 < 60, "no end")
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
    try:
        await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
        await run([{"name": "run_command", "arguments": {"command": "echo hello"}}])
        await v.page.evaluate("document.querySelector('#thread [data-step=command]').click()")
        seen, look = [], "!document.querySelector('#thread .detail').hidden"
        for what in ("click", "next answer", "drawing"):
            if what == "next answer":
                await run([])
            if what == "drawing":
                await v.page.evaluate("import('/ui/core.js').then(m => m.fire('render'))")
                await asyncio.sleep(0.2)
            seen.append(await v.page.evaluate(look))
        check(seen == [True] * 3, f"open after the click, the next answer, the drawing: {seen}")
    finally:
        await v.post("delete_chat", id=c)
    return "open until it is closed by hand"


async def test_too_long_grows(v):
    """A question that does not fit is asked again with more room, after what the chat had read was saved."""
    import agent
    from db import DB
    from models import TooLong
    db, asked = DB(DATA / "speed-long.db"), []

    class Models:
        models = {"m": {"name": "M"}}
        slots = {"main": type("S", (), {"model": "m", "ctx": 8192})()}
        limits = lambda s, m: {"fast": 32768, "max": 65536}

        async def ensure(self, m, ctx):
            asked.append(ctx)
            self.slots["main"].ctx = ctx

        async def chat(self, slot, msgs, tools, on_delta, **k):
            if self.slots["main"].ctx < 20000:
                raise TooLong(20000)
            return {"text": "Read.", "think": "", "calls": [], "used": 20000, "timings": {}, "finish": "stop"}
    try:
        a = agent.Agent(db, Models(), None, lambda *x: None)
        a.pulse = type("P", (), {"beats": {}, "phase": lambda s, *x, **k: None})()
        chat = db.new_chat(mode="chat", ctx=8192)
        turn = agent.Turn(a, chat, db.add_message(chat["id"], "assistant"))
        await a.loop(chat, turn, [{"role": "system", "content": "s"}, {"role": "user", "content": "long"}], [], 8192)
        if turn.late:
            turn.late.cancel()
        check(asked == [32768] and db.chat(chat["id"])["ctx"] == 32768 and [b.get("kind") for b in turn.blocks if b["type"] == "step"] == ["grow"], f"loaded with {asked}: {turn.blocks}")
    finally:
        db.c.close()
    return "asked again with 32K"


async def test_stop_pressed_twice(v):
    """The second Stop does not cut off what the first one waits for, and the engine ends also when its folder for saved states is gone."""
    import threading

    import agent
    import models
    go, done = threading.Event(), []

    async def job():
        await agent.whole(lambda: (go.wait(5), done.append(1)))
        done.append("not stopped")
    t = asyncio.create_task(job())
    for _ in range(3):
        await asyncio.sleep(0.05)
        t.cancel()
    await asyncio.sleep(0.05)
    check(not t.done(), "it did not wait for the end")
    go.set()
    await asyncio.wait({t})
    check(t.cancelled() and done == [1], f"after three times Stop: {done}")
    async with Engine() as e:
        await e.ask("aaa", "one")
        ended, was = [], models.SAVED
        e.s.proc = type("Proc", (), {"poll": lambda s: None, "kill": lambda s: ended.append(1), "wait": lambda s: None})()
        try:
            models.SAVED = was / "not-there"
            await e.m.unload("main")
        finally:
            models.SAVED = was
        check(ended and e.s.state == "empty", f"the engine still runs: {e.s.state}")
    return "waited to the end, then stopped"


async def test_start_trial_stays(v):
    """Unload right after the start ends the preparation of the first model, not the trial of the engine, and does not say that the model is at work."""
    import app
    a, go, left = app.App.__new__(app.App), asyncio.Event(), []
    a.agent = type("A", (), {"gpu": asyncio.Lock()})()

    async def trial():
        async with a.agent.gpu:
            await go.wait()
            left.append("done")
    a.sure, a.preload = asyncio.create_task(trial()), app.App.preload.__get__(a)
    a.plug = asyncio.create_task(asyncio.sleep(9))  # so that the preparation comes no further than this
    a.early = asyncio.create_task(a.preload())
    await asyncio.sleep(1.7)  # it waits for the trial now
    t = asyncio.create_task(a.idle())
    await asyncio.sleep(0.1)
    check(not a.sure.done() and not t.done(), "the trial was ended")
    go.set()
    check(await t is a.agent.gpu and left == ["done"] and a.early.cancelled(), f"{left}")
    a.plug.cancel()
    return "the trial ran to its end"


async def test_answer_again_moves(v):
    """"Answer again" of an empty answer stands only at the last one, also when the older answers are not drawn anew."""
    seen = await v.page.evaluate("""async () => {
        const { S } = await import('/ui/core.js'), { thread } = await import('/ui/thread.js'), was = [S.msgs, S.live, S.jump, S.view], host = document.createElement('div');
        const m = (id, seq, role, text) => ({ id, seq, role, text, meta: {}, blocks: text ? [] : [{ id: 'b' + id, type: 'note', text: 'Stopped.' }] });
        try {
            document.getElementById('thread')?.removeAttribute('id'); document.getElementById('scroll')?.removeAttribute('id'); document.body.append(host); S.live = null;
            const { patch } = await import('/ui/smooth.js'), count = () => host.querySelectorAll('[data-id="t-a"] [aria-label="Answer again"]').length, a = m('t-a', 2, 'assistant', '');
            S.msgs = [m('t-q', 1, 'user', 'one'), a]; S.jump = true; host.append(thread()[0]); const n = [count()];
            S.msgs = [...S.msgs, m('t-r', 3, 'user', 'two')]; S.jump = false; patch(host.firstChild, thread()[0]); n.push(count());
            S.msgs = S.msgs.slice(0, 2); patch(host.firstChild, thread()[0]); n.push(count()); return n;
        } finally { host.remove(); [S.msgs, S.live, S.jump, S.view] = was; const c = await import('/ui/core.js'); c.fire('render'); }
    }""")
    check(seen == [1, 0, 1], f"last, not last, last again: {seen}")
    return "only at the last one"
