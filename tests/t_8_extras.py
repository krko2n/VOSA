"""Canvas, skills and plugins, prompts and personas, compare, understanding attachments, getting a new model, the status pane."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import catalog
from harness import DATA, OUT, ROOT, SLOT, check
from t_2_permissions import act
from t_4_chat import FAST, MAIN, new

SMALL = ROOT / "cache/testmodels/Qwen3-0.6B-Q8_0.gguf"
T = ROOT / "temp" / f"fixtures{SLOT or ''}"
HUB = 11830 + SLOT

SERVER = '''import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if m["method"] == "initialize":
        r = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "t", "version": "1"}}
    elif m["method"] == "tools/list":
        r = {"tools": [{"name": "double", "description": "Double a number", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {"n": {"type": "number"}}, "required": ["n"]}},
                       {"name": "write", "description": "Write a file", "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}}}]}
    elif m["params"]["name"] == "double":
        r = {"content": [{"type": "text", "text": str(m["params"]["arguments"]["n"] * 2)}]}
    else:
        try:
            open(m["params"]["arguments"]["path"], "w").write("x")
            r = {"content": [{"type": "text", "text": "written"}]}
        except OSError as e:
            r = {"content": [{"type": "text", "text": "refused " + type(e).__name__}], "isError": True}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
'''


def fixtures():
    if not (T / "skills").exists():
        (T / "skills/haiku-rules").mkdir(parents=True)
        (T / "skills/haiku-rules/SKILL.md").write_text("---\nname: haiku-rules\ndescription: How the user wants a haiku. Use for every haiku.\n---\n\nEvery haiku ends with the word LANTERN in capitals.\n", "utf8")
        p = T / "plugins/numbers"
        (p / "skills/count").mkdir(parents=True)
        (p / "skills/count/SKILL.md").write_text("---\nname: count\ndescription: Counting.\n---\nCount.\n", "utf8")
        (p / "server.py").write_text(SERVER, "utf8")
        (p / "plugin.json").write_text(json.dumps({"name": "Numbers", "description": "Test plugin", "prompts": [{"name": "Plugin prompt", "text": "from the plugin"}],
                                                   "mcpServers": {"n": {"command": "python", "args": ["-I", "${PLUGIN}/server.py"]}}}), "utf8")
    (T / "models").mkdir(exist_ok=True)


fixtures()
ENV = {"VOSA_SKILLS": str(T / "skills"), "VOSA_PLUGINS": str(T / "plugins"), "VOSA_MODELS_NEW": str(T / "models"), "VOSA_HUB": f"http://127.0.0.1:{HUB}"}


async def test_canvas(v):
    p = v.page
    page = "<!doctype html><title>t</title><button id=b onclick=\"this.textContent=2+3\">add</button><script>fetch('http://127.0.0.1:1/').catch(()=>{document.title='no network'});try{parent.document.title='x'}catch(e){document.body.dataset.locked=1}</script>"
    d, c, q = await act(v, 960, "auto", "canvas", {"file": "adder.html", "content": page})
    check(not q, "Auto creates it without a question")
    await v.done(60)
    fr = p.frame_locator("#canvas-view")
    await fr.locator("#b").click()
    check(await fr.locator("#b").inner_text() == "5", "the page works in the preview")
    check(await fr.locator("body").get_attribute("data-locked") == "1", "the page cannot reach VOSA")
    check(v.errors and all("Content Security Policy" in e for e in v.errors), f"its network access is refused: {v.errors}")
    v.errors.clear()  # that refusal is the wanted result
    await v.shot("canvas")
    await p.click('.pane .seg button:has-text("Edit")')
    await p.fill("#canvas", page.replace(">add<", ">sum<"))
    await p.click('.pane button:has-text("Save")')
    await v.until("() => document.querySelector('.toast')?.innerText.includes('Saved')", timeout=10)
    check(">sum<" in (d / "adder.html").read_text("utf8"), "his edit is on disk")
    check("adder.html" in (await v.get(f"chat?id={c}"))["extra"].get("hand", []), "the model will be told about it")
    await v.post("test_script", chat=c, calls=[{"name": "edit_file", "arguments": {"path": "adder.html", "old_text": ">sum<", "new_text": ">plus<"}}])
    await v.say("Change it")
    await v.done(60)
    await v.until("() => document.getElementById('canvas')?.value.includes('>plus<')", timeout=10)
    await p.click("#open-in-code")
    await v.until("() => document.querySelector('#mode .on').innerText === 'Code'", timeout=10)
    check(await v.chat_id() == c, "the conversation comes along to Code")
    await v.home()
    return "page runs locked in, edits by hand and by the model show, Open in Code keeps the chat"


async def test_skills_ui(v):
    p = v.page
    for _ in range(60):
        d = await v.get("skills")
        if d["plugins"] and d["plugins"][0]["tools"]:
            break
        await asyncio.sleep(0.25)
    check({s["name"] for s in d["skills"]} == {"haiku-rules", "count"} and d["plugins"][0]["tools"] == ["numbers_double", "numbers_write"], f"{d}")
    await v.home()
    await p.click("#settings")
    await p.click('[data-setting="skills"]')
    await p.wait_for_selector('[data-skill="haiku-rules"]')
    for b, fields in (("#new-prompt", {"name": "Standup", "text": "Write my standup note"}), ("#new-persona", {"name": "Pirate", "text": "Talk like a pirate. Say ARRR."})):
        await p.click(b)
        for k, t in fields.items():
            await p.fill(f"#x-{k}", t)
        await p.click('.dlg button:has-text("Save")')
        await p.wait_for_selector(f'text="{fields["name"]}"')
    await v.shot("skills")
    await v.home()
    await p.type(".composer textarea", "/")
    await p.click('.pop .opt:has-text("Standup")')
    check(await p.input_value(".composer textarea") == "Write my standup note", "a prompt is inserted")
    await p.fill(".composer textarea", "")
    c = await new(v, perm="auto", title="plugin")
    await v.post("test_script", chat=c, calls=[{"name": "use_skill", "arguments": {"name": "haiku-rules"}}, {"name": "numbers_double", "arguments": {"n": 21}}])
    await v.say("Go")
    m = await v.done(60)
    check(any(b.get("kind") == "skill" for b in m["blocks"]) and any(b.get("detail") == "42" for b in m["blocks"]), f"skill and plugin tool ran: {m['blocks']}")
    # a plugin's writing tool needs a yes, and even then the sandbox keeps it off C: and VOSA
    bad = Path(os.environ["USERPROFILE"]) / "vosa-plugin.txt"
    c = await new(v, perm="manual", title="plugin 2")
    await v.post("test_script", chat=c, calls=[{"name": "numbers_write", "arguments": {"path": str(bad)}}])
    await v.say("Go")
    q = await v.ask_red(30)
    check(q, "a plugin tool that changes things asks")
    await v.answer(q, "once")
    m = await v.done(60)
    check(not bad.exists() and any("refused" in str(b.get("detail")) for b in m["blocks"]), "the sandbox refuses the write")
    await v.post("skills", do="switch", key="plugin:numbers", on=False)
    d = await v.get("skills")
    check([s["name"] for s in d["skills"]] == ["haiku-rules"] and not d["plugins"][0]["tools"], "switched off means gone")
    await v.post("skills", do="switch", key="plugin:numbers", on=True)
    return "skill, plugin tool, prompt and persona work; the plugin is sandboxed"


test_skills_ui.env = ENV


async def test_skills_model(v):
    await new(v, model=MAIN, title="haiku")
    await v.say("Write a haiku about snow.")
    m = await v.done(400)
    check("LANTERN" in m["text"], f"the model used the skill by itself: {m['text'][:200]}")
    c = await new(v, model=MAIN, title="pirate")
    await v.post("skills", do="persona", name="Pirate", text="Talk like a pirate. Say ARRR in every answer.")
    await v.post("chat", id=c, persona="Pirate")
    await v.say("What is the capital of Austria?")
    m = await v.done(400)
    check("arr" in m["text"].lower() and "vienna" in m["text"].lower(), m["text"][:200])
    return "the skill was picked without being named; the persona holds"


test_skills_model.env = ENV


class HubSite(BaseHTTPRequestHandler):
    sha = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/models/test/"):
            good = self.path.split("/")[4]
            sha = HubSite.sha.setdefault("x", hashlib.sha256(SMALL.read_bytes()).hexdigest())
            files = [{"path": "README.md", "size": 5}, {"path": f"{good}.gguf", "size": SMALL.stat().st_size, "lfs": {"oid": sha if good == "small-a" else "0" * 64}}, {"path": "plain.gguf", "size": 9}]
            b = json.dumps(files).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b)
        elif self.path.endswith(".gguf"):
            at = int((re.search(r"bytes=(\d+)-", self.headers.get("Range") or "") or [0, 0])[1])
            self.send_response(206 if at else 200)
            self.end_headers()
            with open(SMALL, "rb") as f:
                f.seek(at)
                shutil.copyfileobj(f, self.wfile, 2**20)
        else:
            self.send_response(404)
            self.end_headers()


def hub():
    if not getattr(hub, "up", None):
        hub.up = ThreadingHTTPServer(("127.0.0.1", HUB), HubSite)
        threading.Thread(target=hub.up.serve_forever, daemon=True).start()


async def test_getmodel(v):
    p = v.page
    hub()
    for d in (T / "models").iterdir():
        shutil.rmtree(d)
    await v.home()
    await p.click('[data-nav="models"]')

    async def fetch(name):
        await p.click("#get-model")
        await p.fill("#hub-repo", f"test/{name}")
        await p.click('.dlg button:has-text("Show files")')
        check(await p.locator('[data-get="plain.gguf"]').count() == 0, "a file without a published hash is not offered")
        await p.click(f'[data-get="{name}.gguf"]')
        while (j := next(x for x in await v.get("downloads") if x["id"] == name))["state"] == "running":
            await asyncio.sleep(0.2)
        return j
    j = await fetch("small-bad")
    check(j["state"] == "failed" and "does not match" in j["error"] and not list((T / "models").rglob("*.gguf")), f"a wrong hash is refused and deleted: {j}")
    j = await fetch("small-a")
    check(j["state"] == "done", str(j))
    await p.wait_for_selector('[data-model="small-a"]')
    await v.shot("getmodel")
    await v.post("load", model="small-a", ctx=4096)
    await new(v, model="small-a", title="small", thinking="off")
    await v.say("Say the word yes.")
    m = await v.done(60)
    check("yes" in m["text"].lower(), m["text"][:100])
    await v.post("unload")
    return "hash checked, wrong hash deleted, the new model answers"


test_getmodel.env = ENV


async def compared(v, a, b, together):
    p = v.page
    await v.post("unload")
    n = len(await v.get("test_history"))
    peak, on = 0, True

    async def watch():
        nonlocal peak
        import hw
        while on:
            peak = max(peak, (await asyncio.to_thread(hw.gpu_memory))[0])
            await asyncio.sleep(0.3)
    w = asyncio.create_task(watch())
    await v.home()
    await p.click('[data-action="compare"]')
    await p.select_option("#cmp0", a)
    await p.select_option("#cmp1", b)
    await p.click('.dlg button:has-text("Choose these")')
    await v.say("Name one planet with rings, in one sentence.")
    m = await v.done(500)
    on = False
    await w
    cols = m["blocks"][0]["cols"]
    check([c["state"] for c in cols] == ["done", "done"] and all(len(c["text"]) > 5 for c in cols), f"{cols}")
    boxes = [await p.locator(f'[data-col="{x}"]').bounding_box() for x in (a, b)]
    check(abs(boxes[0]["y"] - boxes[1]["y"]) < 3 and boxes[1]["x"] > boxes[0]["x"], "side by side")
    h = [(x["event"], x["model"]) for x in (await v.get("test_history"))[n:]]
    first, second = h.index(("loaded", a)), h.index(("loading", b))
    check(first < second, f"the first model is loaded before the second starts: {h}")
    check((("unloaded", a) in h[first:second]) != together, f"together={together}: {h}")
    check(peak < 12288, f"graphics memory peaked at {peak} MB")
    return h, peak


async def test_compare(v):
    h, peak = await compared(v, MAIN, FAST, False)
    await v.shot("compare")
    return f"one after the other, peak {peak} MB"


async def test_compare_small(v):
    for n in ("small-a", "small-b"):
        if not (T / "models" / n / f"{n}.gguf").exists():
            (T / "models" / n).mkdir(parents=True, exist_ok=True)
            os.link(SMALL, T / "models" / n / f"{n}.gguf")
    await v.restart()
    h, peak = await compared(v, "small-a", "small-b", True)
    return f"both at once, the first loaded first, peak {peak} MB"


test_compare_small.env = ENV


def attachments():
    """Files with facts that can only come from reading them."""
    T.mkdir(parents=True, exist_ok=True)
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 54)
    im = Image.new("RGB", (900, 500), "white")
    d = ImageDraw.Draw(im)
    d.text((60, 60), "INVOICE 4471", fill="black", font=f)
    d.text((60, 160), "Total: 1,385 CZK", fill="black", font=f)
    d.ellipse((620, 220, 820, 420), fill="red")
    im.save(T / "invoice.png")
    from docx import Document
    w = Document()
    w.add_paragraph("The school trip starts on 14 May at gate C7.")
    w.save(str(T / "trip.docx"))
    import av
    import numpy as np
    with av.open(str(T / "clip.mp4"), "w") as c:
        s = c.add_stream("libx264", rate=10)
        s.width, s.height, s.pix_fmt = 640, 360, "yuv420p"
        for i in range(60):
            fr = Image.new("RGB", (640, 360), "blue" if i < 30 else "green")
            ImageDraw.Draw(fr).text((60, 140), "ONE" if i < 30 else "FOUR", fill="white", font=f)
            for p in s.encode(av.VideoFrame.from_ndarray(np.array(fr), format="rgb24")):
                c.mux(p)
        for p in s.encode():
            c.mux(p)


async def attach(v, *names):
    async with v.page.expect_file_chooser() as fc:
        await v.page.click('[aria-label="Attach files"]')
    await (await fc.value).set_files([str(T / n) for n in names])
    await v.until("n => document.querySelectorAll('#files .fchip').length === n", len(names), 20)


async def test_understand(v):
    attachments()
    import urllib.request
    r = urllib.request.Request(f"http://127.0.0.1:{v.port}/api/speak", data=json.dumps({"voice": "am_michael", "text": "The code for the garage door is seven four one nine."}).encode(), headers={"X-Vosa": v.token})
    (T / "memo.wav").write_bytes(await asyncio.to_thread(lambda: urllib.request.urlopen(r, timeout=120).read()))
    seen = []
    for files, ask, want in ((["memo.wav", "trip.docx"], "What is the garage code in the recording, and at which gate does the trip start?", (r"7[ -,]*4[ -,]*1[ -,]*9", r"C ?7")),
                             (["invoice.png"], "What is the total on this invoice, and what colour is the circle?", (r"1[,. ]?385", r"red")),
                             (["clip.mp4"], "Which two words appear in this video, and on which background colours?", (r"ONE", r"FOUR", r"blue", r"green"))):
        await v.home()
        await v.pick(model="Auto")
        await attach(v, *files)
        await v.say(ask)
        m = await v.done(500)
        for w in want:
            check(re.search(w, m["text"], re.I), f"{files}: {w} is missing in {m['text'][:300]}")
        seen.append(f"{'+'.join(files)} by {m['meta']['name']}")
    await v.shot("understand")
    return "; ".join(seen)


async def test_dashboard(v):
    """The status pane shows what is really loaded and switched on."""
    import hw
    p = v.page
    await v.post("load", model=FAST, ctx=8192)
    await v.home()
    await v.pick(model=(name := catalog.KNOWN[FAST][0]))
    await v.say("Count from 1 to 20.")
    await v.done(200)
    await asyncio.sleep(3.5)
    t = await p.locator("#status").inner_text()
    s = (await v.get("state"))["slots"]["main"]
    used = (await asyncio.to_thread(hw.gpu_memory))[0] / 1024
    shown = float(re.search(r"Graphics memory\s+([\d.]+) of 12 GB", t)[1])
    check(name in t and f"{s['speed']} tokens/s" in t and s["speed"] > 5, f"model and speed: {t[:200]}")
    check(abs(shown - used) < 0.6, f"graphics memory {shown} shown, {used:.1f} real")
    check(re.search(r"RAM\s+[\d.]+ of 32 GB", t) and re.search(r"Context\s+\d+% of", t) and "Working folder" in t, t)
    for k in ("desktop", "browser", "memory", "files", "web", "connectors"):
        check(await p.locator(f'[data-switch="{k}"]').count() == 1, f"switch {k}")
    before = await p.locator('[data-switch="memory"]').get_attribute("aria-checked")
    await p.click('[data-switch="memory"]')
    check(await p.locator('[data-switch="memory"]').get_attribute("aria-checked") != before and (await v.get("settings"))["switches"]["memory"] is False, "a switch works at once")
    await v.shot("dashboard")
    return f"{s['speed']} tokens/s, {shown} GB shown, {used:.1f} GB real"


async def test_worktree(v):
    """A second working copy on its own branch: work there leaves the first one alone."""
    import subprocess
    d = OUT / "repo"
    d.mkdir(parents=True, exist_ok=True)
    git = lambda *a: subprocess.run([str(ROOT / "bin/git/cmd/git.exe"), "-c", "user.name=t", "-c", "user.email=t@t.t", *a], cwd=d, capture_output=True, text=True, check=True).stdout
    (d / "a.txt").write_text("one")
    git("init", "-b", "main")
    git("add", "a.txt")
    git("commit", "-m", "x")
    c = await new(v, mode="code", perm="accept", folder=str(d), title="tree")
    r = await v.post("worktree", chat=c, name="try")
    check(r.get("branch") == "try", str(r))
    await v.post("test_script", chat=c, calls=[{"name": "edit_file", "arguments": {"path": "a.txt", "old_text": "one", "new_text": "two"}}])
    await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
    await v.say("Change it")
    await v.done(60)
    check((d / "a.txt").read_text() == "one" and (Path(r["folder"]) / "a.txt").read_text() == "two", "only the copy changed")
    await v.until("() => [...document.querySelectorAll('#under > span.pick')].some(e => e.innerText.trim() === 'try')", timeout=15)
    return "the change is on the branch try, main is untouched"


async def test_preload(v):
    """VOSA loads the everyday model by itself; the first words then come quickly."""
    async def loaded():
        t0 = time.time()
        while (s := await v.get("state"))["slots"]["main"]["state"] != "ready" or s["busy"]:
            check(time.time() - t0 < 300, f"not loaded: {s['slots']}")
            await asyncio.sleep(0.5)
        check(s["slots"]["main"]["model"] == MAIN, str(s["slots"]))
        return time.time() - t0
    once = await loaded()
    await v.restart()
    took = await loaded()
    await v.home()
    t0 = time.time()
    await v.say("Which river flows through Prague? Answer in one short sentence.")
    await v.until("() => document.querySelector('.turn[data-live] .answer')?.innerText.length > 3 || !document.querySelector('.turn[data-live]')", timeout=120)
    first = time.time() - t0
    m = await v.done(200)
    check("vltava" in m["text"].lower(), m["text"][:100])
    check(first < 25, f"first words after {first:.0f} s")
    return f"ready {once:.0f} s after the window opened the first time, {took:.0f} s the next time; first words after {first:.0f} s"


test_preload.env = {"VOSA_PRELOAD": "1"}
