"""Speed: what VOSA remembers instead of doing it again must be right all the same. No model needed."""
import asyncio
import contextlib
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
