"""Speed: what VOSA remembers instead of doing it again must be right all the same. No model needed."""
import asyncio
import contextlib
import json
import os
import time

from harness import DATA, OUT, check


async def test_drawn_in_pieces(v):
    """An answer that is drawn piece by piece looks exactly like one that is drawn at once."""
    r = await v.page.evaluate("""async () => {
      const { grow, markdown } = await import('/ui/blocks.js'), { h } = await import('/ui/core.js');
      const bits = ['word ', 'two words ', '\\n', '\\n\\n', '\\n\\n', '# Title\\n', '- item\\n', '  - deep\\n', '1. one\\n', '```js\\n', '```\\n', '```\\n', '  ```py\\n', '| a | b |\\n', '|---|---|\\n', '| 1 | 2 |\\n', '> quote\\n', '---\\n',
        '**bold** ', '`code` ', '[x](https://a.b/c) ', '[1] ', '   \\n', '\\r\\n', '[[part: chart | x]]\\n', '[[part: qu', '    more\\n', '#', '-', '|'];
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


async def test_held_file_goes(v):
    """The read state of a model has several GB: it is gone after every way out of growing, also after Stop, and a second VOSA leaves the one of the first alone."""
    import agent
    import models
    import psutil
    from db import DB

    class Models(models.Manager):
        def __init__(self, ensure):
            self.held, self.ensure = None, ensure
            self.slots = {"main": type("Slot", (), {"model": "m", "state": "ready", "used_ctx": 9000, "url": ""})()}
            self.models = {"m": {"kv_bytes_per_token": 1}}

        async def session(self):
            return self

        async def recall(self, *a):
            return True

        @contextlib.asynccontextmanager
        async def post(self, url, json, timeout):
            (models.SAVED / json["filename"]).write_bytes(b"x")
            await asyncio.sleep(self.saving)
            yield type("Answer", (), {"status": 200})()

    async def slow(*a):
        await asyncio.sleep(9)

    async def fails(*a):
        raise models.LoadError("no")

    async def works(*a):
        check(models.HELD.exists(), "nothing was held while the model loaded")
    db = DB(DATA / "speed-held.db")
    try:
        for name, saving, ensure in (("Stop while saving", 9, slow), ("Stop while loading", 0, slow), ("nothing loads", 0, fails), ("all well", 0, works)):
            m = Models(ensure)
            m.saving = saving
            a = agent.Agent(db, m, None, lambda *x: None)
            c = db.new_chat(mode="code")
            job = asyncio.create_task(a.grow(c, agent.Turn(a, c, "x"), "m", 1024, 2048, "", []))
            await asyncio.sleep(0.2)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            check(not models.HELD.exists(), f"{name}: the file is still there")
    finally:
        db.c.close()
    first, dead, stuck = models.SAVED / f"held-{psutil.Process().ppid()}.bin", models.SAVED / "held-999999999.bin", models.SAVED / "held-x.bin"
    first.write_bytes(b"x")
    dead.write_bytes(b"x")
    stuck.mkdir(exist_ok=True)  # cannot be deleted like a file, as one that is open on Windows
    try:
        models.Manager({})
        check(first.exists() and not dead.exists(), "a second VOSA took the file of the first, or left one that nobody needs")
    finally:
        first.unlink(missing_ok=True)
        stuck.rmdir()
    return "4 ways out, 2 windows"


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
