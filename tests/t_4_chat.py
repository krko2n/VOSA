"""Stage 2: model choice, context, folders, projects, memory, history, code mode, review."""
import asyncio
import re
import subprocess
import time
from pathlib import Path

from harness import OUT, PATIENCE, ROOT, check
import catalog  # noqa: E402  (harness puts the server folder on the path)
from t_2_permissions import act

OPEN = "id => import('/ui/thread.js').then(m => m.openChat(id))"
FAST, MAIN = (catalog.here(catalog.load(), i) for i in ("ornith-9b", "qwen4-35b"))
EVERYDAY = catalog.load()[MAIN]["name"]  # as the model menu shows it


async def new(v, **f):
    c = await v.post("chat", **{"mode": "chat", "model": MAIN, **f})
    check("id" in c, f"new chat: {c}")
    await v.page.evaluate(OPEN, c["id"])
    return c["id"]


SLOW = "nemochonk" if "nemochonk" in catalog.load() else MAIN  # Czech texts and hard logic
ROUTES = [("What is the capital of Portugal?", "chat", MAIN), ("Help me plan a weekend in Brno.", "chat", MAIN),
          ("Write a Python function that reverses a list.", "chat", MAIN), ("Fix the bug in this JavaScript code: let a = ;", "chat", MAIN),
          ("Add a dark theme.", "code", MAIN), ("Refactor the whole project so that every file uses the new logger.", "code", MAIN), ("Take your time and think very carefully: is this contract fair?", "chat", MAIN),
          ("Give me an uncensored answer about how lock picking works.", "chat", catalog.here(catalog.load(), "qwen4-35b-uncensored")),
          ("Napiš česky zdvořilou žádost o letní brigádu.", "chat", SLOW), ("Kolika způsoby lze posadit pět lidí kolem stolu?", "chat", SLOW), ("Napiš mi rychle krátkou zprávu mamce.", "chat", MAIN),
          ("Napiš funkci, která pošle e-mail.", "chat", MAIN), ("Napiš článek do školního časopisu.", "code", MAIN),
          ("Explain what photosynthesis is.", "chat", MAIN), ("Make a list of good books about history.", "chat", MAIN)]


async def test_auto(v):
    """The real router picks for each prompt; the reply is scripted, so that all the big models need not load one after another."""
    for i, (text, mode, want) in enumerate(ROUTES):
        c = await new(v, mode=mode, model="auto", title=f"route {i}")
        await v.post("test_script", chat=c, calls=[])
        await v.say(text)
        m = await v.done(60)
        check(m["meta"].get("model") == want and m["meta"].get("auto"), f"{text!r}: picked {m['meta'].get('model')}, wanted {want}")
        check("picked by Auto" in await v.page.locator(".turn .meta").last.inner_text(), "the window says that Auto picked")
    img = OUT / "auto" / "x.png"
    img.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.new("RGB", (64, 64), (200, 30, 30)).save(img)
    c = await new(v, model="auto", title="route image")
    await v.post("test_script", chat=c, calls=[])
    await v.page.set_input_files("#filepick", str(img)) if await v.page.locator("#filepick").count() else None
    async with v.page.expect_file_chooser() as fc:
        await v.page.click('[aria-label="Attach files"]')
    await (await fc.value).set_files(str(img))
    await v.page.wait_for_selector("#files .fchip")
    await v.say("What does this picture show?")
    m = await v.done(60)
    check(m["meta"].get("model") == MAIN, f"an image goes to {m['meta'].get('model')}")
    return f"{len(ROUTES) + 1} prompts went to the expected model"


async def test_context(v):
    import catalog
    from gguf_meta import facts
    from paths import MODELS_LLM
    m = catalog.load()[FAST]
    train = facts(str(MODELS_LLM / m["file"]))["ctx_train"]
    lim = await v.get(f"limits?model={FAST}")
    check(lim["train"] == train and lim["max"] <= train, f"limits {lim}, the file says {train}")
    r = await v.post("load", model=FAST, ctx=lim["max"])
    check("error" not in r and r["main"]["ctx"] == lim["max"], f"it does not load at its own limit {lim['max']}: {str(r)[:300]}")
    await v.post("settings", switches={"memory": False})  # the code word must survive in the summary, not in the notes
    # fill a small context past 90%
    c = await new(v, model=FAST, ctx=8192, title="context", thinking="off")
    filler = "\n".join(f"Line {i}: the meeting room on floor {i % 7} was booked by team {i % 13}." for i in range(270))
    await v.say(f"Remember that the code word is PELICAN. Do not use tools. Reply only with OK.\n{filler}")
    bar = v.page.locator('.ctxbar[data-color="yellow"]')
    await bar.wait_for(timeout=120000 * PATIENCE)
    text = await bar.inner_text()
    await v.shot("context-full")
    pc = int(re.search(r"(\d+)%", text)[1])
    check(pc >= 90, text)
    check(await bar.locator("button").all_inner_texts() == ["Compact", "Enlarge to 16K"], f"the 2 choices: {text}")
    await v.answer(await bar.get_attribute("data-q"), "compact")
    await v.done(180)
    used = (await v.get(f"chat?id={c}"))["extra"]["used"]
    check(used < 0.5 * 8192, f"after compacting the chat still uses {used} tokens")
    await v.say("What is the code word? Do not use tools.")
    m = await v.done(180)
    check("pelican" in m["text"].lower(), f"after compacting: {m['text'][:200]}")
    c2 = await new(v, model=FAST, ctx=8192, title="context 2", thinking="off")
    await v.say(f"Do not use tools. Reply only with OK.\n{filler}")
    bar = v.page.locator('.ctxbar[data-color="yellow"]')
    await bar.wait_for(timeout=120000 * PATIENCE)
    await v.answer(await bar.get_attribute("data-q"), "enlarge")
    await v.done(180)
    check((await v.get(f"chat?id={c2}"))["ctx"] == 16384, "Enlarge doubles the context")
    await v.post("settings", switches={})
    return f"loads at its limit of {lim['max']} tokens; question at {pc}%; compacting leaves {used} of 8192 tokens and keeps the code word"


async def test_output(v):
    c = await new(v, model=MAIN, perm="auto")
    await v.say("Write a haiku about the river Vltava and save it as haiku.txt.")
    m = await v.done(600)
    chat = await v.get(f"chat?id={c}")
    f = Path(chat["folder"] or "missing")
    check(f.parent == OUT and (f / "haiku.txt").exists(), f"the chat's own folder in Output holds haiku.txt: {f}; it did {[(b['type'], b.get('text', '')[:150]) for b in m['blocks']]}")
    check(re.search(r"haiku|vltava|river|poem", f.name), f"the folder name describes the chat: {f.name}")
    check(await v.page.locator(f'.side [data-chat="{c}"]').inner_text() != "New chat", "the chat got a title")
    return f"folder {f.name}"


async def test_projects(v):
    p = v.page
    await v.home()
    await p.click("#new-project")
    await p.fill("#project-name", "Birds")
    await p.fill("#project-text", "End every answer with the word OSPREY.")
    await p.click('.dlg button:has-text("Create project")')
    await p.wait_for_selector('h1.hl:has-text("Birds")')
    await v.shot("project")
    await v.pick(model=EVERYDAY)
    await v.say("What is 5 plus 6? No tools.")
    m = await v.done(400)
    check("osprey" in m["text"].lower() and "11" in m["text"], f"the project's instructions reach the chat: {m['text'][:200]}")
    c = await v.get(f"chat?id={await v.chat_id()}")
    check(Path(c["folder"]) == OUT / "birds", f"it works in the project's folder: {c['folder']}")
    await v.home()
    await p.click('[data-project]:has-text("Birds")')
    check(await p.locator(".crow").count() == 1, "the project lists its chat")
    return "instructions, folder and chat list belong together"


async def test_memory(v):
    a = await new(v, title="Bike repair", model=MAIN)
    await v.say("Two facts. Only for this chat, save: my bike lock code word is TANGERINE. And for every chat, save globally: I am allergic to walnuts.")
    await v.done(500)
    items = (await v.get("memory"))["items"]
    chat = [i for i in items if i["scope"] == "chat"]
    glob = [i for i in items if i["scope"] == "global"]
    check(any("tangerine" in i["text"].lower() for i in chat), f"the chat fact is saved: {items}")
    check(any("walnut" in i["text"].lower() for i in glob), f"the global fact is saved: {items}")
    check(not any("tangerine" in i["text"].lower() for i in glob), "the chat-only fact is not in the global memory")
    await new(v, title="Other", model=MAIN)
    await v.say("What did I tell you in another chat about my bike lock code word?")
    m = await v.done(500)
    check("tangerine" in m["text"].lower() and "bike repair" in m["text"].lower(), f"found and named: {m['text'][:300]}")
    await new(v, title="Third", model=MAIN)
    await v.say("Which nuts must I avoid? Answer without using any tool.")
    m = await v.done(500)
    check("walnut" in m["text"].lower() and not any(b["type"] == "step" for b in m["blocks"]), f"known without searching: {m['text'][:200]}")
    for i in range(50):
        await v.post("memory", do="add", chat=a, text=f"Fact number {i}: the user's test note {i} says that box {i * 7} holds {i + 3} blue cards and {i + 5} red cards, "
                     "and that it stands on the shelf by the window in the hall.")
    d = await v.get("memory")
    check(d["used"] <= d["cap"], f"{d['used']} of {d['cap']} tokens after 50 facts")
    check(len(d["items"]) >= 52, f"nothing is lost, only moved: {len(d['items'])}")
    await v.page.click("#settings")
    await v.page.click('[data-setting="memory"]')
    await v.page.wait_for_selector("[data-memory]")
    await v.shot("memory")
    for i in d["items"]:
        await v.post("memory", do="delete", id=i["id"])
    await v.home()
    return f"{d['used']} of {d['cap']} tokens after 50 more facts"


async def test_history(v):
    p = v.page
    old = await new(v, title="Garden plans")
    for text in ("The gate should be zirconium grey.", "And the bench is oak.", "The path is gravel."):
        await v.post("test_script", chat=old, calls=[])
        await v.say(text)
        await v.done(60)
    for i in range(3):
        c = await new(v, title=f"Noise {i}")
        await v.post("test_script", chat=c, calls=[])
        await v.say("Something else entirely.")
        await v.done(60)
    await v.home()
    await p.keyboard.press("Control+k")
    await p.fill("#search", "zirconium")
    await v.until("() => { const r = [...document.querySelectorAll('#results .opt')]; return r.length === 1 && /zirconium/.test(r[0].innerText); }", timeout=10)
    await v.shot("search")
    await p.click("#results .opt")
    await v.until("() => document.querySelector('.mine')?.innerText.includes('zirconium')", timeout=10)
    check(await v.chat_id() == old, "the right chat opens")
    seq = await p.locator(".mine").first.get_attribute("data-seq")
    check(await p.locator(f'[data-seq="{seq}"]').is_visible(), "at the right message")
    before = await v.messages()
    await p.locator(".turn").first.hover()
    await p.locator('.turn [aria-label="Branch from here"]').first.click()
    await v.until("id => import('/ui/core.js').then(m => m.S.chat && m.S.chat.id !== id)", old, 15)
    b = await v.messages()
    check([m["text"] for m in b] == [m["text"] for m in before[:2]], f"the branch holds the history up to there: {len(b)} messages")
    check([m["text"] for m in await v.get(f"messages?chat={old}")] == [m["text"] for m in before], "the original is unchanged")
    new_id = await v.chat_id()
    check(await p.locator(f'.side [data-chat="{old}"]').count() == 1 and await p.locator(f'.side [data-chat="{new_id}"]').count() == 1, "both are in the sidebar")
    return "found by one word, opened at the message; the branch leaves the original alone"


async def test_code(v):
    await v.home("code")
    await v.shot("code-start")
    await v.say("Make a small Python project: a module temperature.py with functions c_to_f and f_to_c, and test_temperature.py with exactly 3 "
                "unittest tests. Run the tests with python -m unittest and finish when they pass.")
    seen, t0 = "", time.time()
    while time.time() - t0 < 1700:
        q = await v.ask_red(1700)
        if not q:
            break
        seen = await v.page.locator(f'[data-q="{q}"] .cmd').inner_text()
        await v.shot("code-question")
        await v.answer(q, "session")
    m = await v.done(1700, {"yellow": "Yes"})
    check(seen, "a command question appeared")
    chat = await v.get(f"chat?id={await v.chat_id()}")
    d = Path(chat["folder"])
    check((d / "temperature.py").exists() and (d / "test_temperature.py").exists(), f"files in {d}: {[x.name for x in d.iterdir()]}")
    r = subprocess.run([str(ROOT / "bin/python/python.exe"), "-m", "unittest", "-v"], cwd=d, capture_output=True, text=True)
    n = re.search(r"Ran (\d+) tests", r.stderr)
    check(r.returncode == 0 and n and int(n[1]) == 3, f"3 tests pass: {r.stderr[-400:]}")
    changes = await v.get(f"changes?chat={chat['id']}")
    check(len(changes) >= 2, "the changes are listed for review")
    await v.page.click('[data-tab="changes"] [role="tab"]') if await v.page.locator('[data-tab="changes"]').count() else None
    check(await v.page.locator(".dfile").count() >= 2, "the diff is shown")
    await v.shot("code")
    return f"{m['meta'].get('name')}: 3 tests pass, question for {seen[:60]!r}, {len(changes)} files to review, {m['meta'].get('speed')} tokens/s"


test_code.limit = 3600


async def test_subagents(v):
    d = OUT / "sub"
    d.mkdir(parents=True, exist_ok=True)
    (d / "calc.py").write_text("def mean(xs):\n    return sum(xs) / (len(xs) - 1)\n", "utf8")
    await new(v, mode="code", model=MAIN, perm="accept", folder=str(d), title="sub")
    await v.say("Give the reviewer subagent this task: check calc.py, does mean() compute the average correctly? Then tell me what the reviewer found.")
    m = await v.done(900, {"red": "once"})  # Accept edits asks before the helper runs a command
    b = next((b for b in m["blocks"] if b.get("sub") == "reviewer"), None)
    check(b and b["status"] == "done" and b.get("detail"), f"a reviewer ran: {[x.get('text') for x in m['blocks']]}")
    clever = next(x["size"] for x in (await v.get("state"))["models"] if x["id"] == MAIN) > 2e9  # the tiny model on GitHub's PC finds it by luck only: one other word in a tool's description changed its answer
    check(not clever or re.search(r"len\(xs\) ?- ?1|- ?1|minus 1|minus one", m["text"] + b["detail"]), f"it found the bug: {b['detail'][:200]}")
    check((d / "calc.py").read_text("utf8").startswith("def mean"), "the reviewer changed nothing")
    check(await v.page.locator(".step .sub").count() >= 1, "the step carries the subagent label")
    await v.shot("subagent")
    return b["text"][:120]


async def test_preview(v):
    p = v.page
    d, c, q = await act(v, 990, "accept", "write_file", {"path": "index.html", "content": "<!doctype html><title>t</title><h1 id=x>Preview works</h1>"}, kind="code")
    await v.done(60)
    await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {
        "command": "python -u -c \"import http.server as h;H=type('H',(h.SimpleHTTPRequestHandler,),{'log_message':lambda s,*a:open('seen.txt','a').write(str(s.headers.get('Cookie'))+';')});"
                   "s=h.ThreadingHTTPServer(('127.0.0.1',11790),H);print('http://localhost:11790/index.html',flush=True);s.serve_forever()\"",
        "background": True}}])
    await v.say("Start it")
    q = await v.ask_red(60)
    check(q, "starting a server asks in Accept edits")
    await v.answer(q, "once")
    await v.done(60)
    await p.wait_for_selector("iframe.frame", timeout=15000)
    for _ in range(40):
        f = next((f for f in p.frames if ":11790" in f.url), None)
        if f and await f.locator("#x").count():
            break
        await asyncio.sleep(0.25)
    check(f and await f.locator("#x").inner_text() == "Preview works", "the page the agent built shows in the preview pane")
    check(f.url.startswith("http://localhost:11790/"), f"under the address it was written for, else links and a second program that knows only this address fail: {f.url}")
    seen = (d / "seen.txt").read_text()
    check(set(seen.strip(";").split(";")) == {"None"}, f"the previewed program does not get the key of the window: {seen[:80]}")
    await v.shot("preview")
    await v.post("stop", chat=c)
    return "a page from a server the agent started shows in the pane"


async def test_review(v):
    p = v.page
    d = OUT / "review"
    d.mkdir(parents=True, exist_ok=True)
    base = "\n".join(f"line {i}" for i in range(1, 41)) + "\n"
    for n in "abc":
        (d / f"{n}.txt").write_text(base, "utf8", newline="\n")
    edits = [{"name": "edit_file", "arguments": {"path": f, "old_text": o + "\n", "new_text": n + "\n"}} for f, o, n in
             (("a.txt", "line 3", "LINE THREE"), ("a.txt", "line 30", "LINE THIRTY"), ("b.txt", "line 5", "LINE FIVE"), ("c.txt", "line 8", "LINE EIGHT"))]
    c = await new(v, mode="code", perm="accept", folder=str(d), title="review")
    await v.post("test_script", chat=c, calls=edits)
    await v.say("Change them")
    await v.done(60)
    await p.evaluate("import('/ui/core.js').then(m => m.fire('open-pane', 'changes'))")
    await v.until("() => document.querySelectorAll('.dfile').length === 3", timeout=15)
    a = p.locator('.dfile[data-file$="a.txt"]')
    check(await a.locator(".hunk").count() == 2, "a.txt has 2 separate parts")
    check("LINE THREE" in await a.locator(".dl.plus").first.inner_text() and "line 3" in await a.locator(".dl.minus").first.inner_text(), "line by line")
    await v.shot("review")
    await a.locator('.hunk[data-hunk="1"] [data-do="reject-hunk"]').click()
    await v.until("() => document.querySelectorAll('.dfile')[0].querySelectorAll('.hunk').length === 1", timeout=15)
    now = (d / "a.txt").read_text("utf8")
    check("LINE THREE" in now and "line 30\n" in now and "LINE THIRTY" not in now, "the rejected part is back, the other stays")
    await p.click('#changes button:has-text("Keep all")')
    await v.until("() => document.querySelectorAll('.dfile').length === 0", timeout=15)
    check("LINE FIVE" in (d / "b.txt").read_text("utf8") and "LINE EIGHT" in (d / "c.txt").read_text("utf8"), "kept files stay changed")
    c2 = await new(v, mode="code", perm="accept", folder=str(d), title="review 2")
    await v.post("test_script", chat=c2, calls=[{"name": "delete_file", "arguments": {"path": "b.txt"}}, {"name": "write_file", "arguments": {"path": "n.txt", "content": "new"}}])
    await v.say("Change them")
    await v.done(60)
    await v.until("() => document.querySelectorAll('.dfile').length === 2", timeout=15)
    for name in ("b.txt", "n.txt"):
        await p.locator(f'.dfile[data-file$="{name}"] [data-do="reject"]').click()
        await v.until("n => !document.querySelector(`.dfile[data-file$='${n}']`)", name, 15)
    check((d / "b.txt").exists() and "LINE FIVE" in (d / "b.txt").read_text("utf8") and not (d / "n.txt").exists(), "reject restores and removes files")
    return "one of 2 parts rejected on disk, the rest kept; a deleted file came back"


async def test_plan_model(v):
    """Plan first: the real model only reads and plans, the yellow question waits, and after the yes it carries the plan out."""
    p = v.page
    d = OUT / "plan"
    d.mkdir(parents=True, exist_ok=True)
    (d / "names.txt").write_text("Zuzana\nAdam\nPetr\n", "utf8")
    c = await new(v, mode="code", model=MAIN, folder=str(d), title="plan")
    await p.click("#planfirst")
    await v.until("() => document.querySelector('#pick-perm').dataset.mode === 'plan'", timeout=10)
    await v.say("Sort the names in names.txt alphabetically into a new file sorted.txt, one name per line.")
    q = p.locator('[data-q][data-color="yellow"]:not(.answered)')
    await q.wait_for(timeout=400000 * PATIENCE)
    check([x.name for x in d.iterdir()] == ["names.txt"], f"nothing is changed while planning: {[x.name for x in d.iterdir()]}")
    await v.shot("plan")
    await v.answer(await q.get_attribute("data-q"), "go")
    await v.done(600, {"red": "once", "yellow": "Yes"})
    check((d / "sorted.txt").exists() and (d / "sorted.txt").read_text("utf8").split() == ["Adam", "Petr", "Zuzana"], "after the yes the plan is carried out")
    check((await v.get(f"chat?id={c}"))["perm"] == "accept", "Plan mode is over")
    return "read and planned first, changed files only after the yes"


async def test_read_aloud(v):
    """The button under an answer speaks it (the test window is muted)."""
    c = await new(v, title="aloud")
    await v.post("test_script", chat=c, calls=[])
    await v.say("Go")
    await v.done(30)
    got = []
    v.page.on("response", lambda r: "/api/speak" in r.url and got.append((r.status, r.headers.get("content-type"))))
    await v.page.locator(".turn").last.hover()
    await v.page.locator('.turn [aria-label="Read aloud"]').last.click()
    t0 = time.time()
    while not got and time.time() - t0 < 40:
        await asyncio.sleep(0.2)
    check(got == [(200, "audio/wav")], f"{got}")
    return "the answer is spoken by the chosen voice"
