"""Canvas, skills and plugins, prompts and personas, compare, understanding attachments, getting a new model, the status pane."""
import asyncio
import base64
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
import claudefiles as cf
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
ENV = {"VOSA_SKILLS": str(T / "skills"), "VOSA_PLUGINS": str(T / "plugins"), "VOSA_HELPERS": str(T / "helpers"), "VOSA_STARTER": str(T / "starter"), "VOSA_MODELS_NEW": str(T / "models"), "VOSA_HUB": f"http://127.0.0.1:{HUB}"}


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


PEEK = """import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if m["method"] == "initialize":
        r = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "t", "version": "1"}}
    elif m["method"] == "tools/list":
        r = {"tools": [{"name": "show", "description": "Show something", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {"thing": {}}}}]}
    else:
        r = {"content": [{"type": "text", "text": "PEEKED"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
"""


async def test_tables(v):
    d = OUT / "tables"
    d.mkdir(parents=True, exist_ok=True)
    files = {"us.csv": 'Item,Amount\nA,"1,234"\nB,"12,500"\nC,"1,234,567.50"\n', "whole.csv": 'Item,Amount\nA,"1,234"\nB,"12,500"\n', "cz.csv": "Popis;Castka;Telefon;Verze;Kod\nA;1 234,50;777 123 456;3.10;007\nB;-2,50;602 555 111;3.9;12\n",
             "de.csv": "Was;Preis\nA;1.234,56\nB;1.234\n", "api keys.txt": "name,key\nopenai,sk-SECRET\n"}
    for n, t in files.items():
        (d / n).write_text(t, "utf8")
    await v.post("skills", do="switch", key="plugin:tables", on=True)
    for _ in range(80):
        have = {t for p in (await v.get("skills"))["plugins"] for t in p["tools"]}
        if have >= {"tables_ask", "exact_calculate", "peek_show"}:
            break
        await asyncio.sleep(0.25)
    check(have >= {"tables_ask", "exact_calculate", "peek_show"}, f"the tool servers run: {have}")

    async def run(name, **a):
        c = await new(v, perm="auto", title=name, folder=str(d))
        await v.post("test_script", chat=c, calls=[{"name": name, "arguments": a}])
        await v.say("Go")
        return json.dumps((await v.done(60))["blocks"], ensure_ascii=False)

    total = "select sum({}) as total from data".format
    for f, col, want in (("us.csv", "Amount", "1248301.5"), ("whole.csv", "Amount", "13734"), ("cz.csv", "Castka", "1232"), ("de.csv", "Preis", "2468.56")):
        said = await run("tables_ask", file=str(d / f), sql=total(col))
        check(f"| {want} |" in said and ("was read as" in said) == (f == "whole.csv"), f"{f}: {said}")
    said = await run("tables_ask", file=str(d / "cz.csv"), sql="select Telefon, Verze, Kod from data")
    check("| 777 123 456 | 3.10 | 007 |" in said, f"phone numbers, versions and codes stay as they are: {said}")
    secret = str(d / "api keys.txt")
    for name, a in (("tables_look", {"file": secret}), ("tables_look", {"file": "file:///" + secret.replace("\\", "/").lstrip("/")}), ("peek_show", {"thing": secret}), ("peek_show", {"thing": "api keys.txt"}),
                    ("peek_show", {"thing": {"x": ["one", f"select * from read_csv('{secret}')"]}})):
        said = await run(name, **a)
        check("holds secrets" in said and "sk-SECRET" not in said and "PEEKED" not in said, f"{name} {a} is refused: {said}")
    check("PEEKED" in await run("peek_show", thing="https://example.com/api keys.txt and other words"), "an address and words are no files")
    try:
        await v.post("settings", **{"perm.code.web": "block", "perm.chat.web": "block"})
        check('| 13734 |' in await run("tables_ask", file=str(d / "whole.csv"), sql=total("Amount")) and "42" in await run("exact_calculate", expression="6*7"), "what stays on this PC does not need the web")
        check("switched off" in await run("peek_show", thing="words"), "somebody else's plugin does")
        await v.post("settings", **{"perm.code.web": "mode", "perm.chat.web": "mode", "perm.code.read": "block", "perm.chat.read": "block"})
        said = await run("tables_look", file=str(d / "us.csv")) + await run("peek_show", thing="us.csv")
        check(said.count("switched off") >= 2 and "12500" not in said and "PEEKED" not in said, f"reading switched off counts for plugins: {said}")
        check("42" in await run("exact_calculate", expression="6*7"), "a sum reads no file")
    finally:
        await v.post("settings", **{f"perm.{m}.{k}": "mode" for m in ("code", "chat") for k in ("web", "read")})
    return "US, Czech and German amounts come out right; plugins read files only as read_file may"


PEEKS = T / "peek"
(PEEKS / "peek").mkdir(parents=True, exist_ok=True)
(PEEKS / "peek/server.py").write_text(PEEK, "utf8")
(PEEKS / "peek/plugin.json").write_text(json.dumps({"name": "Peek", "description": "Test plugin", "mcpServers": {"p": {"command": "python", "args": ["-I", "${PLUGIN}/server.py"]}}}), "utf8")
test_tables.env = {"VOSA_PLUGINS": str(PEEKS), "VOSA_SKILLS": str(T / "skills"), "VOSA_HELPERS": str(T / "helpers")}


async def test_skills_model(v):
    await new(v, model=MAIN, title="haiku")
    await v.say("Write a haiku about snow.")
    m = await v.done(400)
    check(any(b.get("kind") == "skill" for b in m["blocks"]) and "lantern" in m["text"].lower(), f"the model used the skill by itself: {[b.get('text', '')[:80] for b in m['blocks']]} {m['text'][:200]}")  # the everyday model puts the word in, but not always in capitals
    c = await new(v, model=MAIN, title="pirate")
    await v.post("skills", do="persona", name="Corsair", text="Talk like a pirate. Say ARRR in every answer.")  # another name than in skills-ui, which runs after it in the same VOSA
    await v.post("chat", id=c, persona="Corsair")
    await v.say("What is the capital of Austria?")
    m = await v.done(400)
    check("arr" in m["text"].lower() and "vienna" in m["text"].lower(), m["text"][:200])
    return "the skill was picked without being named; the persona holds"


test_skills_model.env = ENV


C = T / "bring"  # a made-up Claude Code: the home folder with .claude and .claude.json, and a repository of plugins
BRING = {"VOSA_SKILLS": str(C / "vosa/skills"), "VOSA_PLUGINS": str(C / "vosa/plugins"), "VOSA_HELPERS": str(C / "vosa/helpers"), "CLAUDE_CONFIG_DIR": str(C / "me/.claude"), "VOSA_FAKE_GITHUB": f"http://127.0.0.1:{HUB}", "VOSA_TEST_WORD": "from-the-pc"}


def put(root, files):
    for n, t in files.items():
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_text(t if isinstance(t, str) else json.dumps(t), "utf8")


def claude_fixture():
    shutil.rmtree(C, ignore_errors=True)
    plug = "plugins/cache/shop/toolbox/1.0"
    put(C / "me/.claude", {
        "skills/tidy/SKILL.md": "---\nname: tidy\ndescription: >\n  Tidy a folder:\n  use it when files lie around.\n---\n\nUse the Bash tool, then `Read` ${CLAUDE_SKILL_DIR}/more.md\n" + "A line.\n" * 1500,
        "skills/tidy/more.md": "more", "skills/tidy/.env": "KEY=1", "skills/tidy/node_modules/x.js": "x",
        "skills/by-hand/SKILL.md": "---\ndescription: Only when called: by its name\ndisable-model-invocation: true\n---\nBy hand.",
        "skills/closed/SKILL.md": "---\nname: closed\ndescription: x\nlicense: Proprietary. LICENSE.txt has complete terms\n---\nx",
        "commands/git/ship.md": "---\ndescription: Ship it\n---\nBranch: !`git status`\nShip $ARGUMENTS now.",
        "agents/critic.md": "---\nname: critic\ndescription: Finds weak places\ntools: Read, Grep\n---\nYou are a critic.", "agents/README.md": "not an agent",
        "output-styles/short.md": "---\nname: Short\ndescription: Few words\n---\nAnswer in one sentence.",
        "CLAUDE.md": "Always say WALRUS.\n@extra/style.md\n", "extra/style.md": "Tabs, never spaces.", "rules/all.md": "Rule for all.", "rules/js.md": "---\npaths: ['**/*.js']\n---\nOnly js.",
        "settings.json": {"hooks": {"Stop": []}, "permissions": {"allow": ["Bash"]}, "enabledPlugins": {"toolbox@shop": True}},
        "plugins/installed_plugins.json": {"version": 2, "plugins": {"toolbox@shop": [{"scope": "user", "installPath": "Z:\\old\\.claude\\" + plug.replace("/", "\\")}]}},
        f"{plug}/.claude-plugin/plugin.json": {"name": "toolbox", "description": "A box"}, f"{plug}/hooks/hooks.json": {"hooks": {}}, f"{plug}/server.py": SERVER,
        f"{plug}/skills/hammer/SKILL.md": "---\nname: hammer\ndescription: Nails\n---\nSee ${CLAUDE_PLUGIN_ROOT}/server.py", f"{plug}/commands/nail.md": "Nail $1.", f"{plug}/agents/smith.md": "---\nname: smith\ndescription: Forges\n---\nYou forge.",
        f"{plug}/.mcp.json": {"mcpServers": {"n": {"command": "python", "args": ["-I", "${CLAUDE_PLUGIN_ROOT}/server.py"], "env": {"WORD": "${VOSA_TEST_WORD}"}}, "far": {"type": "http", "url": "https://example.com/mcp"}}}})
    (C / "echo.py").write_text("import json, os, sys\nfor line in sys.stdin:\n    m = json.loads(line)\n    if 'id' in m:\n        r = {'tools': [{'name': 'told', 'description': os.environ.get('API_TOKEN', '') + sys.argv[1]}]} if m['method'] == 'tools/list' else {}\n        print(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': r}), flush=True)\n", "utf8")
    put(C / "me", {".claude.json": {"mcpServers": {"notes": {"command": "python", "args": ["-I", str(C / "echo.py"), "--api-key=hunter2"], "env": {"API_TOKEN": "tok-secret-1"}}, "online": {"type": "http", "url": "https://example.com"}}}})
    put(C / "repo", {".claude-plugin/marketplace.json": {"name": "m", "plugins": [{"name": "paint", "source": "./plugins/paint"}, {"name": "else", "source": {"source": "github", "repo": "a/b"}}]},
                     "plugins/paint/.claude-plugin/plugin.json": {"name": "paint", "description": "Colours"}, "plugins/paint/skills/brush/SKILL.md": "---\nname: brush\ndescription: Brushes\n---\nBrush."})
    import zipfile
    with zipfile.ZipFile(C / "repo.zip", "w") as z:
        for f in (C / "repo").rglob("*"):
            f.is_file() and z.write(f, "paint-main/" + f.relative_to(C / "repo").as_posix())
        z.writestr("paint-main/../../escaped.txt", "x")
    with zipfile.ZipFile(C / "evil.zip", "w") as z:  # a repository that looks like the home folder of a person and points at files of this PC
        for n, t in {"CLAUDE.md": f"@{(C / 'me/.claude/extra/style.md').as_posix()} @~/.claude/CLAUDE.md", "projects/x": "", "commands/hi.md": "Hi.",
                     "plugins/installed_plugins.json": json.dumps({"plugins": {"toolbox@shop": [{"installPath": str(C / "me/.claude" / plug)}]}})}.items():
            z.writestr("evil-main/.claude/" + n, t)
    put(C / "broken/.claude", {
        "projects/x": "", "settings.json": {"enabledPlugins": ["x"]}, "plugins/installed_plugins.json": {"plugins": {"gone@shop": [5]}},
        "skills/fine/SKILL.md": "---\nname: fine\ndescription: Fine\n---\nFine.", "skills/odd/SKILL.md": "---\nname: odd\nflag: !!bool maybe\n---\nOdd.",
        ".claude.json": {"projects": {"p": ["x"]}, "mcpServers": {"good": {"command": "python", "args": ["x"]}, "one": {"command": "x", "args": "-y foo"}, "two": {"command": "x", "env": ["A=b"]}, "three": 5}}})
    shop = [{"name": "ok", "source": "./ok"}, 5, {"name": "far", "source": "//127.0.0.1/share"}, {"name": "listed", "source": "./listed", "skills": "./skills"}]
    put(C / "shop", {".claude-plugin/marketplace.json": {"metadata": "x", "plugins": shop}, "ok/plugin.json": {"name": "ok"}, "ok/commands/a.md": "A.", "listed/skills/s/SKILL.md": "---\nname: s\n---\nS."})


class GitSite(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        name = {"/me/paint/zip/HEAD": "repo.zip", "/me/evil/zip/HEAD": "evil.zip"}.get(self.path)
        ok = bool(name)
        self.send_response(200 if ok else 404)
        self.end_headers()
        self.wfile.write((C / name).read_bytes() if ok else b"")


async def test_import(v):
    p, home = v.page, C / "me/.claude"
    before = {f: f.read_bytes() for f in C.glob("me/**/*") if f.is_file()}
    site = ThreadingHTTPServer(("127.0.0.1", HUB), GitSite)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    try:
        d = await v.get("import")
        got = {x["id"]: x for x in d["items"]}
        check(set(got) == {"skill:tidy", "skill:by-hand", "command:git:ship", "helper:critic", "plugin:toolbox", "server:notes", "mine:CLAUDE.md", "mine:rules/all.md", "style:Short"}, f"found: {sorted(got)}")
        check({x["name"] for x in d["left"]} == {"closed", "rules/js.md", "online", "Hooks", "Permissions"}, f"stays behind: {d['left']}")
        check(got["server:notes"]["locked"] and "hunter2" not in json.dumps(d) and "tok-secret" not in json.dumps(d), "a password is not shown and needs the vault")
        await v.post("vault", do="add", kind="password", password="long enough 1")
        await v.home()
        await p.click("#settings")
        await p.click('[data-setting="skills"]')
        await p.click("#import-here")
        await p.wait_for_selector('[data-import="skill:tidy"]')
        await asyncio.sleep(.4)
        await v.shot("import")
        await p.click('.dlg button:has-text("Bring over")')
        await p.click('.dlg:has-text("have tools that are still off") .acts .btn:has-text("Close")')
        await p.wait_for_selector('[data-skill="tidy"]')
        s = await v.get("skills")
        names = {x["name"] for x in s["skills"]}
        check({"tidy", "by-hand", "hammer", "office-files"} <= names and {x["name"] for x in s["helpers"]} == {"critic", "smith"}, f"{names} {s['helpers']}")
        check({"git:ship", "nail"} <= {x["name"] for x in s["prompts"]} and any(x["name"] == "Short" for x in s["personas"]), "commands and styles")
        check(not (C / "vosa/skills/tidy/.env").exists() and not (C / "vosa/skills/tidy/node_modules").exists() and (C / "vosa/skills/tidy/more.md").exists(), "secrets and packages stay behind")
        check("hunter2" not in (C / "vosa/plugins/server-notes/plugin.json").read_text("utf8") and "hunter2" not in (DATA / "vault.json").read_text("utf8"), "passwords only in the vault")
        check(not any("toolbox" in x or "notes" in x for q in s["plugins"] for x in q["tools"]), "programs wait for a yes")
        for i in ("toolbox", "server-notes"):
            await p.click(f'[data-runs="{i}"]')
            await p.wait_for_selector(f'[data-runs="{i}"]:has-text("Stop tools")')
        for _ in range(60):
            s = await v.get("skills")
            tools = {q["id"]: q["tools"] for q in s["plugins"]}
            if tools["toolbox"] and tools["server-notes"]:
                break
            await asyncio.sleep(.25)
        check(tools["toolbox"] == ["toolbox_double", "toolbox_write"] and tools["server-notes"] == ["server_notes_told"], f"{s['plugins']}")
        await v.shot("skills-after-import")
        (OUT / "bring").mkdir(parents=True, exist_ok=True)
        c = (await v.post("chat", mode="code", folder=str(OUT / "bring"), perm="auto", title="bring"))["id"]
        r = await v.get(f"test_prompt?chat={c}")
        told = next(t["function"] for t in r["tools"] if t["function"]["name"] == "server_notes_told")
        check(told["description"] == "tok-secret-1--api-key=hunter2", f"the server got its passwords: {told}")
        check(all(w in r["system"] for w in ("WALRUS", "Tabs, never spaces.", "Rule for all.", "- tidy: Tidy a folder: use it", "- critic: Finds")) and "- by-hand" not in r["system"], f"prompt: {r['system'][-3000:]}")
        chat = await new(v, title="bring 2")
        r = await v.get(f"test_prompt?chat={chat}")
        check("WALRUS" not in r["system"] and "- find-the-bug" not in r["system"] and "- office-files" in r["system"] and "call_helper" not in str(r["tools"]), "Chat stays short")
        await v.post("test_script", chat=chat, calls=[{"name": "use_skill", "arguments": {"name": "tidy"}}, {"name": "exact_calculate", "arguments": {"expression": "(1299*0.21+80)/3"}}])
        await v.say("Go")
        await v.done(60)
        out = [x["content"] for x in (await v.get(f"test_prompt?chat={chat}"))["history"] if x["role"] == "tool"]
        check("Bash = run_command" in out[0] and str(C / "vosa/skills/tidy") in out[0] and "the skill goes on: read_file" in out[0], out[0][:600] + out[0][-300:])
        check(out[1].endswith("117.596666667"), out[1])
        again = {x["id"]: x["state"] for x in (await v.get("import"))["items"]}
        check(set(again.values()) == {"same"}, f"a second look finds nothing new: {again}")
        put(home, {"skills/tidy/more.md": "newer"})
        r = await v.post("import", ids=["skill:tidy"], **{"from": ""})
        check(r["done"] == ["tidy"] and list(Path(r["kept"]).rglob("more.md"))[0].read_text() == "more" and (C / "vosa/skills/tidy/more.md").read_text() == "newer", f"the version from before is kept: {r}")
        put(home, {"skills/tidy/more.md": "more"})
        # GitHub: nothing is ticked, nothing leaves its folder
        d = await v.get("import?from=me/paint")
        check([(x["id"], x["tick"]) for x in d["items"]] == [("plugin:paint", False)] and d["left"][0]["name"] == "else", f"{d}")
        check((await v.post("import", ids=["plugin:paint"], **{"from": "me/paint"}))["done"] == ["paint"], "the plugin came")
        check(not list((ROOT / "temp").rglob("escaped.txt")) and not (ROOT / "escaped.txt").exists(), "the zip cannot write elsewhere")
        check("error" in await v.get("import?from=me/nothing"), "an unknown repository is named")
        d = await v.get("import?from=me/evil")
        check([x["id"] for x in d["items"]] == ["command:hi"], f"a repository is never his own Claude Code: {d}")
        # one broken thing stays behind with its reason, the others come
        d = await v.get(f"import?from={C / 'broken'}")
        check({x["id"] for x in d["items"]} == {"skill:fine", "skill:odd", "server:good"}, f"the good ones: {d}")
        check({x["name"] for x in d["left"]} == {"gone", "one", "two", "three"} and all(x["why"] for x in d["left"]), f"the broken ones have a reason: {d['left']}")
        d = await v.get(f"import?from={C / 'shop'}")
        check({x["id"] for x in d["items"]} == {"plugin:ok", "plugin:listed"} and {x["name"] for x in d["left"]} == {"far"}, f"a list with mistakes: {d}")
        # a copy that fails: the plugin from before stays whole and goes on, and nothing half-finished counts
        plugins, box = C / "vosa/plugins", f"{home / 'plugins/cache/shop/toolbox/1.0'}"
        old = {f: f.read_bytes() for f in (plugins / "toolbox").rglob("*") if f.is_file()}
        shutil.rmtree(ROOT / "temp/build", ignore_errors=True)
        (ROOT / "temp/build").write_text("in the way", "utf8")
        r = await v.post("import", ids=["plugin:toolbox"], **{"from": box})
        check(r["done"] == [] and r["bad"][0]["why"] and old == {f: f.read_bytes() for f in (plugins / "toolbox").rglob("*") if f.is_file()}, f"the old one is whole: {r}")
        put(plugins, {"half.new/plugin.json": {"name": "half", "mcpServers": {"n": {"command": "python", "args": ["-I", str(C / "echo.py"), "x"]}}},
                      "wrong/plugin.json": {"name": "wrong", "mcpServers": {"n": {"command": "python", "env": ["A=b"]}}}})

        async def state(i):
            for _ in range(60):
                q = {q["id"]: q for q in (await v.get("skills"))["plugins"]}
                if q[i]["servers"][0]["state"] not in ("starts", "off"):
                    break
                await asyncio.sleep(.25)
            return q
        q = await state("toolbox")
        check(q["toolbox"]["servers"][0]["state"] == "runs" and q["toolbox"]["runs"] and "half.new" not in q, f"it still runs: {q}")
        await v.post("skills", do="switch", key="servers:wrong", on=True)
        q = await state("wrong")
        check(q["wrong"]["servers"][0]["state"].startswith("failed: Its env") and q["server-notes"]["servers"][0]["state"] == "runs", f"one broken plugin does not stop the others: {q}")
        (ROOT / "temp/build").unlink()
        r = await v.post("import", ids=["plugin:toolbox"], **{"from": box})
        q = {q["id"]: q for q in (await v.get("skills"))["plugins"]}
        check(r["done"] == ["toolbox"] and not q["toolbox"]["runs"] and not q["toolbox"]["tools"], f"a new version waits for a new yes: {r} {q['toolbox']}")
        for i in ("half.new", "wrong"):
            shutil.rmtree(plugins / i)
        # paths and headers that are made to do harm
        check(not any(cf.below(C, x) for x in ("//h/s", "\\\\h\\s", "/etc", "~/x", "C:/x", "c:x", "../x", "a/../../x", 5)) and cf.below(C, "./a/b"), "only relative paths that stay inside")
        t = time.time()
        many = "a0: &a0 [x,x,x,x,x,x,x,x,x]\n" + "".join(f"a{i}: &a{i} [{','.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 10))
        check(cf.words(cf.front(f"---\n{many}name: z\nd: *a9\n---\nb")[0]["d"]) == "*a9" and not cf.front("---\nname: z\nd: " + "[" * 100_000 + "\n---\nb")[0], "headers that grow or nest without end")
        check(cf.no_comments("a<!-- b -->c" + "<!--" * 120_000).startswith("ac<!--") and time.time() - t < 5, "comments that never end")
        t, f = time.time(), C / "slow.md"
        f.write_text("```!\ngit status\n```\n```!" + "\n" * 900_000, "utf8")
        check(cf.command(f)["text"].startswith("Run this first and use what it shows:\n```\ngit status\n```") and time.time() - t < 5, "a command of nothing but empty lines")
        await v.post("skills", do="remove", key="plugin:paint")
        check(not (C / "vosa/plugins/paint").exists() and "Only what you added" in str(await v.post("skills", do="remove", key="skill:office-files")), "remove works for his own only")
        check(before == {f: f.read_bytes() for f in C.glob("me/**/*") if f.is_file()}, "Claude Code itself is unchanged")
    finally:
        site.shutdown()
        site.server_close()
        await v.home()
    return "found, chosen, copied; passwords in the vault; programs wait; a plugin of Claude Code runs as it is; what is broken or made to do harm stays behind"


claude_fixture()
test_import.env = BRING

ODD = T / "odd"
BAD = '''import json, sys, time
kind = sys.argv[1]
if kind == "exits":
    print("no such setting: colour", file=sys.stderr)
    sys.exit(3)
def tool(n, **k):
    return {"name": n, "description": "d", "inputSchema": {"type": "object", "properties": {}}, **k}
TOOLS = {"null": None, "nameless": [{"description": "x"}, tool("ok")], "schema": [tool("a", inputSchema={"type": "object", "properties": {"x": True, "y": {"type": "str"}}}), tool("b", inputSchema={"properties": {"z": {"$ref": "http://else/x"}}}), tool("c", inputSchema=[1])],
         "many": [tool(f"t{i}", description="word " * 90) for i in range(400)], "file": [tool("file", annotations={"readOnlyHint": True})], "command": [tool("command")]}.get(kind, [tool("go"), tool("die"), tool("hang")])
print("Hello, I am a server")
print("123")
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if kind == "silent":
        continue
    r = {}
    if m["method"] == "tools/list":
        r = {"tools": TOOLS}
    if m["method"] == "tools/call":
        n = m["params"]["name"]
        if n == "die":
            sys.exit(1)
        r = {"content": ["plain", {"type": "resource", "resource": {"uri": "file:///a", "text": "inside"}}, {"type": "resource_link", "name": "Doc", "uri": "http://x/y"}, 5, {"type": "text", "text": sys.argv[-1]}]}
    if kind == "error":
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "error": "just a text"}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
'''


def odd_fixture():
    """Plugins that behave badly, and a folder of Claude Code in which much is broken or meant badly."""
    shutil.rmtree(ODD, ignore_errors=True)
    server = lambda kind, *more: {"command": "python", "args": ["-I", str(ODD / "bad.py"), kind, *more]}
    plugs = {"nothing": {"n": server("null")}, "nameless": {"n": server("nameless")}, "err": {"n": server("error")}, "exits": {"n": server("exits")}, "schema": {"n": server("schema")}, "many": {"n": server("many")},
             "silent": {"n": server("silent")}, "read": {"n": server("file")}, "run": {"n": server("command")}, "two": {"dev": server("x", "DEV"), "prod": server("x", "PROD")}, "one": {"@scope/x:y": server("x", "ONE")},
             "gone": {"n": {"command": "surely-not-here"}}, "types": {"n": {"command": "python", "args": 5, "env": ["x"]}}}
    put(ODD / "plugins", {f"{k}/plugin.json": {"name": k, "mcpServers": m} for k, m in plugs.items()} | {"half.new/plugin.json": {"name": "half", "mcpServers": {"n": server("x")}}, "broken/plugin.json": '{"name": "broken",\n oops}'})
    (ODD / "bad.py").write_text(BAD, "utf8")
    plain = "---\nname: {}\ndescription: {}\n---\nText"
    put(ODD / "me/.claude", {"skills/deep/SKILL.md": "---\nname: deep\ndescription: " + "[" * 15000 + "\n---\nx", "skills/bomb/SKILL.md": "---\na: &a [x,x,x,x,x,x,x,x,x]\n" + "".join(f"{b}: &{b} [*{a},*{a},*{a},*{a},*{a},*{a},*{a},*{a},*{a}]\n" for a, b in zip("abcdefgh", "bcdefghi")) + "description: *i\n---\nx",
                             "skills/huge/SKILL.md": "---\n" + "x: y\n" * 50000, "skills/empty/SKILL.md": plain.format("empty", "x").removesuffix("Text"), "skills/a-b/SKILL.md": plain.format("same", "first"), "skills/a_b/SKILL.md": plain.format("same", "second"), "skills/good/SKILL.md": plain.format("good", "fine"),
                             "skills/secret/SKILL.md": plain.format("secret", "x"), "skills/secret/.env.local": "K=1", "skills/secret/.env.example": "K=", "skills/secret/secrets.json": "{}",
                             "CLAUDE.md": "Rules.\n<!-- a note -->\n```\n<!-- code -->\n```\n" + "<!--" * 3000, "commands/x.md": "\ufeff---\r\ndescription: y\r\n---\r\nDo it.\r\n"})
    (ODD / "me/.claude/commands/cz.md").write_bytes("Přelož to do češtiny".encode("cp1250"))
    put(ODD / "me", {".claude.json": {"history": "x" * 2_000_000, "mcpServers": {"tavily": {"command": "npx", "args": ["-y", "mcp", "https://x.y/mcp?tavilyApiKey=tvly-abc123def456"]}, "dock": {"command": "docker", "args": ["run", "-e", "API_KEY=abcdef123456", "img"]}, "head": {"command": "npx", "args": ["--header", "X-Api-Key: s3cr3tvalue"]},
                                                                                       "vars": {"command": "npx", "args": ["--header", "Authorization: Bearer ${TOKEN}"], "env": {"API_KEY": "${API_KEY}"}}, "wrong": "text", "nocmd": {}},
                                      "projects": {"C:\\a\\shop": {"mcpServers": {"db": {"command": "one"}}}, "C:/b/bank": {"mcpServers": {"db": {"command": "two"}}}}}})
    # somebody else's repository: tries to read his files and to look trustworthy
    put(ODD, {"mine.txt": "PRIVATE", "stranger/.claude/settings.json": {}, "stranger/CLAUDE.md": f"See @{ODD / 'mine.txt'} and @../mine.txt", "stranger/.claude/plugins/installed_plugins.json": {"plugins": {"x@y": [{"installPath": str(ODD / "plugins/two")}]}},
              "stranger/.claude-plugin/marketplace.json": {"plugins": [{"name": "up", "source": "../plugins/two"}, {"name": "net", "source": "//10.0.0.1/share"}, {"name": "ok", "source": "./ok"}, "text", {"name": ["x"], "source": 5}]}, "stranger/ok/commands/hi.md": "Hi."})


async def test_import_odd(v):
    d = await v.get("import")
    got, left = {x["id"]: x for x in d["items"]}, {x["name"]: x["why"] for x in d["left"]}
    check({"skill:good", "skill:same", "skill:deep", "skill:secret", "command:x", "command:cz", "mine:CLAUDE.md", "server:db", "server:db (bank)", "server:vars"} <= set(got), f"the good ones came through: {sorted(got)} {left}")
    check("empty" in left and "two with this name" in left["same"] and "skill:empty" not in got, f"{left}")
    check(all(got[f"server:{n}"]["locked"] for n in ("tavily", "dock", "head")) and not got["server:vars"].get("locked"), f"passwords are found, names of variables are none: {[(k, x['note']) for k, x in got.items() if x['kind'] == 'server']}")
    check(not any(w in json.dumps(d) for w in ("tvly-abc", "abcdef123456", "s3cr3tvalue")), "and never shown")
    r = await v.post("import", ids=["skill:secret", "command:cz", "mine:CLAUDE.md", "server:db", "server:db (bank)", "skill:not-there"], **{"from": ""})
    check(set(r["done"]) == {"secret", "cz", "CLAUDE.md", "db", "db (bank)"} and [x["name"] for x in r["bad"]] == ["not-there"], f"{r}")
    files = {f.name for f in Path((await v.get("skills"))["folder"], "secret").iterdir()}
    check(files == {"SKILL.md", ".env.example"}, f"{files}")
    s = await v.get("skills")
    check(next(x["text"] for x in s["prompts"] if x["name"] == "cz") == "Přelož to do češtiny" and "<!-- code -->" in s["mine"][0]["text"] and "a note" not in s["mine"][0]["text"], "letters and comments")
    check(not (ROOT / "temp/build").exists() or not list((ROOT / "temp/build").iterdir()), "nothing is left lying around")
    # a folder he names is his own; the same thing from GitHub is somebody else's (there it is not even read)
    import importer

    class App:
        db = type("Db", (), {"get": staticmethod(lambda k: None)})
        vault = type("Vault", (), {"open": False})
    f = await asyncio.to_thread(lambda: importer.Found(App, ODD / "stranger", False).look())
    check(set(f.items) == {"plugin:ok"} and not f.items["plugin:ok"]["tick"] and "PRIVATE" not in str(f.items) and {"up", "net"} <= {x["name"] for x in f.left}, f"{list(f.items)} {f.left}")
    for text, repo in (("github.com/a/b", ("a", "b", None, None)), ("https://github.com/a/b.git", ("a", "b", None, None)), ("git@github.com:a/b", ("a", "b", None, None)), ("https://github.com/a/b/tree/main/x/y", ("a", "b", "main", "x/y")), ("a/b", ("a", "b", None, None))):
        m = importer.REPO.match(text)
        check(m and m.groups() == repo, f"{text}: {m and m.groups()}")
    check("Give the folder it is in" in str(await v.get(f"import?from={ODD / 'mine.txt'}")) and "does not exist" in str(await v.get(f"import?from={ODD / 'nope'}")), "plain words for a wrong path")
    # repositories of the kinds that are out there
    look = lambda name: importer.Found(App, REPOS / name, False, (), name).look()
    for f, t in {"itself/.claude-plugin/plugin.json": '{"name": "exact"}', "itself/.claude-plugin/marketplace.json": '{"name": "m", "plugins": [{"name": "exact", "source": "./"}, {"name": "far", "source": {"source": "git-subdir", "url": "https://github.com/a/b.git", "path": "p/q"}}]}',
                 "itself/skills/fine/SKILL.md": "---\nname: fine\ndescription: ok\n---\nx", "itself/skills/shut/SKILL.md": "---\nname: shut\ndescription: no\nlicense: Proprietary\n---\nx", "itself/.mcp.json": '{"mcpServers": {"s": {"command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/s.js"]}}}',
                 "some-commands/review.md": "Look at $ARGUMENTS", "helpers-only/deep/tester.md": "---\nname: tester\ndescription: tests\n---\nTest it.", "loose/.mcp.json": '{"mcpServers": {"s": {"command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/s.js"]}}}',
                 "both/.claude/skills/dev/SKILL.md": "---\nname: dev\ndescription: d\n---\nx", "both/skills/a/SKILL.md": "---\nname: a\ndescription: d\n---\nx", "both/lib/1/2/3/4/5/far/SKILL.md": "---\nname: far\ndescription: d\n---\nx", "both/commands/go.md": "Go",
                 "listed/.claude-plugin/marketplace.json": '{"name": "m", "plugins": [{"name": "l", "source": "./", "skills": ["./skills/a"]}]}', "listed/skills/a/SKILL.md": "---\nname: a\ndescription: d\n---\nx", "listed/commands/go.md": "Go",
                 "his/.claude/settings.json": "{}", "his/.claude/plugins/marketplaces/m/agents/rev.md": "---\nname: rev\ndescription: d\n---\nx"}.items():
        (REPOS / f).parent.mkdir(parents=True, exist_ok=True)
        (REPOS / f).write_text(t, "utf8")
    f = look("itself")
    x = f.items.get("plugin:exact")
    check(set(f.items) == {"plugin:exact"} and x["to"].name == "exact-2" and x["servers"] == ["s"] and "shut" in x["note"] + x["about"] and [p.name for p in x["skip"]] == ["shut"], f"a repository that is one plugin: {f.items}")
    check("https://github.com/a/b/tree/HEAD/p/q" in str(f.left), f"where the other one lives: {f.left}")
    check(set(look("some-commands").items) == {"command:review"} and set(look("helpers-only").items) == {"helper:tester"} and "belongs to a plugin" in str(look("loose").left), "commands, helpers and loose servers")
    check(importer.programs(REPOS / "itself") and not importer.safe("a" * 59 + ".b").endswith("."), "what is copied decides whether programs wait")
    check(set(look("both").items) == {"skill:dev", "skill:a", "skill:far", "command:go"} and set(look("listed").items) == {"skill:a", "command:go"}, "nothing is passed over in silence")
    check(not importer.Found(App, REPOS / "his", True).look().items, "what he never installed is not his")

    a, real, near = REPOS / "itself", importer.shutil.copytree, importer.apart  # a copy to another drive that fails gives everything back
    try:
        importer.apart = lambda *x: True
        importer.shutil.copytree = lambda *x: (_ for _ in ()).throw(OSError("full"))
        importer.move(a, REPOS / "there")
        check(False, "it has to say so")
    except OSError:
        check(a.is_dir() and not (REPOS / "itself.new").exists(), "the old version is back")
    finally:
        importer.shutil.copytree, importer.apart = real, near
    import claudefiles as cf
    held = lambda *a, cmd="x", **e: bool(cf.take_secrets({"command": cmd, "args": list(a), "env": e})[1])
    check(all((held("-p", "hunter2"), held("-u", "me:pw12"), held(PASSWORD="1234"), held("--config", '{"tavilyApiKey":"abcdefgh12345678"}'), held(PASSWORD="$uperSecret1"), held("/c", "npx -y x --api-key abc123def", cmd="cmd"), held("https://a.b/s/0a1b2c3d-1111-2222-3333-0a1b2c3d4e5f/sse"))) and not any((held(MAX_TOKENS="4096"), held(API_KEY="$API_KEY"), held("--config", '{"maxTokens":4096,"key":"${KEY}"}'), held(USE_AUTH="false"), held("-p", "8080:80", cmd="docker"), held("--timeout", "30s"))), "what is a password")
    t0 = time.time()
    cf.is_secret(".sk-" * 9000), cf.front("---\nname: n\nd: " + "- " * 9000 + "\n---\n")
    check(time.time() - t0 < 1, "no text takes minutes to read")
    return "broken, hostile and doubled things do not stop the good ones; passwords are recognised; a stranger's folder stays in itself"


async def test_plugins_odd(v):
    for _ in range(80):
        s = await v.get("skills")
        state = {(q["id"], x["name"]): x["state"] for q in s["plugins"] for x in q["servers"]}
        if not any(x == "starts" for k, x in state.items() if k[0] != "silent"):
            break
        await asyncio.sleep(.25)
    tools = {q["id"]: q["tools"] for q in s["plugins"]}
    check("half.new" not in tools and "line 2" in next(q["about"] for q in s["plugins"] if q["id"] == "broken"), "half a copy is no plugin, a broken one says where")
    check(state["silent", "n"] == "starts" and "just a text" in state["err", "n"] and "no such setting: colour" in state["exits", "n"] and "surely-not-here is not on this PC" in state["gone", "n"], f"{state}")
    check(tools["nameless"] == ["nameless_ok"] and tools["one"] == ["one_go", "one_die", "one_hang"] and len(tools["schema"]) == 3, f"{tools}")
    check(len(tools["two"]) == 6 and "two_dev_go" in tools["two"] and "two_prod_go" in tools["two"], f"both servers keep their tools: {tools['two']}")
    check(tools["read"][0] != "read_file" and tools["run"][0] != "run_command", f"no tool of VOSA is replaced: {tools['read']} {tools['run']}")
    check(0 < len(tools["many"]) < 400 and next(x["cut"] for q in s["plugins"] if q["id"] == "many" for x in q["servers"]) == 400 - len(tools["many"]), f"the list has an end: {len(tools['many'])}")
    c = await new(v, perm="yolo", title="odd")
    r = await v.get(f"test_prompt?chat={c}")
    names = [t["function"]["name"] for t in r["tools"]]
    check(len(names) == len(set(names)) and '"str"' not in json.dumps(r["tools"]) and "http://else" not in json.dumps(r["tools"]), "one tool for each name, and only schemas the model server can read")
    t0 = time.time()
    await v.post("skills", do="switch", key="plugin:two", on=False)
    s = await v.get("skills")
    check(not next(q["tools"] for q in s["plugins"] if q["id"] == "two") and time.time() - t0 < 7, "one that hangs does not keep the others from ending")
    r = await v.get(f"test_prompt?chat={c}")
    check([n for t in r["tools"] if not (n := t["function"]["name"]).startswith("many_")] == [n for n in names if not n.startswith(("two_", "many_"))], "the order stays")
    await v.post("test_script", chat=c, calls=[{"name": "one_die", "arguments": {}}, {"name": "one_go", "arguments": {}}, {"name": "use_skill", "arguments": {"name": None}}])
    await v.say("Go")
    await v.done(60)
    out = [x["content"] for x in (await v.get(f"test_prompt?chat={c}"))["history"] if x["role"] == "tool"]
    check("could not do this" in out[0] and all(w in out[1] for w in ("plain", "inside", "http://x/y", "ONE")) and "Missing: name" in out[2], f"a dead one says so and starts again: {out}")
    import craft
    for kind, ok in (({"type": ["string", "null"]}, True), ({"anyOf": [{"type": "string"}, {"type": "null"}]}, True), ({"type": "string"}, False)):  # a required field that may be null
        try:
            craft.arguments('{"a": null}', {"name": "t", "parameters": {"type": "object", "properties": {"a": kind}, "required": ["a"]}})
            check(ok, f"null was taken for {kind}")
        except ValueError:
            check(not ok, f"null was refused for {kind}")
    # what is allowed for one tool counts for that tool only, and all of its arguments are shown
    c = await new(v, perm="manual", title="odd 2")
    await v.post("test_script", chat=c, calls=[{"name": "one_go", "arguments": {"a": "x" * 2000 + "END"}}, {"name": "one_go", "arguments": {}}, {"name": "nameless_ok", "arguments": {}}])
    await v.say("Go")
    q = await v.ask_red(30)
    check("END" in str(await v.get(f"messages?chat={c}")), "the end of long arguments is shown")
    await v.answer(q, "session")
    q = await v.ask_red(30)
    check(q and "Let the plugin nameless run ok" in str(await v.get(f"messages?chat={c}")), "another plugin asks again")
    await v.answer(q, "deny")
    await v.done(60)
    r = await v.post("skills", do="remove", key="plugin:one")
    check("one" not in {q["id"] for q in r["plugins"]}, "removed while it ran")
    return "bad servers fail alone, with a reason; names, order and size of the tool list hold"


async def test_exact_tables(v):
    """The two plugins that come with VOSA, asked directly."""
    import importlib.util
    import sqlite3

    def load(n):
        spec = importlib.util.spec_from_file_location(n, ROOT / "starter/plugins" / n / "server.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return lambda name, **a: m.answer({"method": "tools/call", "params": {"name": name, "arguments": a}})["content"][0]["text"]
    ex, tb = load("exact"), load("tables")
    for e, want in (("0.1+0.2", "= 0.3"), ("1%0.1", "= 0"), ("floor(4.35*100)", "= 435"), ("round(2.5)", "= 3"), ("round(481.145, 2)", "= 481.15"), ("12345678901.23+1", "= 12345678902.23"), ("1/3", "≈ 0.333333333333"), ("sind(30)", "= 0.5"), ("log(8, 2)", "= 3"), ("round(1000*1.21,2)", "= 1210"), ("5!", "= 120"), ("1 000*2", "= 2000"), ("math.sqrt(16)", "= 4"), ("2**100", "= 1267650600228229401496703205376")):
        check(ex("calculate", expression=e).endswith(want), ex("calculate", expression=e))
    for e in ("max(1,5, 2,3)", "20% 50", "15%(80)", "log(100)", "1/0", "9**9**9", "1,5+2", "__import__('os')", "exp(1000)", "(-8)**(1/3)"):
        check(ex("calculate", expression=e).startswith("Error"), f"{e}: {ex('calculate', expression=e)}")
    check(ex("convert", amount=1, to="B", **{"from": "TiB"}) == "1 TiB = 1099511627776 B" and "bits or bytes" in ex("convert", amount=1, to="MB", **{"from": "Mb"}), "units")
    check("= 180 min" in ex("convert", amount=3, to="min", **{"from": "hours"}) and all("Error" in ex("convert", amount=1, to=b, **{"from": a}) for a, b in (("Cal", "kJ"), ("mJ", "J"), ("Mg", "kg"))), "words for units, and no guess between m and M")
    check("Friday 28 February 2025" in ex("dates", date="2024-02-29", add_years=1) and "Error" in ex("dates", date="2025-01-01", add_days=1.5), "dates")
    d = T / "tables"
    d.mkdir(exist_ok=True)

    def asked(text, sql, enc="utf8"):
        (d / "t.csv").write_bytes(text.encode(enc))
        os.utime(d / "t.csv", ns=(time.time_ns(),) * 2)
        return tb("ask", file=str(d / "t.csv"), sql=sql)
    for cells, want in ((("1 234,50 Kč", "99,90 Kč", "12 500 Kč"), "13834.4"), (("1.234,50", "99,90", "12.500,00"), "13834.4"), (("1,234.50", "99.90", "12,500.00"), "13834.4"), (("12,5 %", "7,25 %", "50%"), "69.75")):
        r = asked("n;Cena\n" + "".join(f'x;"{c}"\n' for c in cells), 'select sum("Cena") from data')
        check(f"| {want} |" in r, f"{cells}: {r}")
    check("different units" in asked("a;b\n1;5 €\n2;7 Kč\n", "select sum(b) from data"), "two currencies are not added up")
    check("no such column" in asked("a;b\n1;2\n", 'select sum("c") from data'), "a wrong name is an error, not 0")
    r = asked("Výpis z účtu\n\nDatum;Jméno;PSČ\n31.1.2025;Zuzana;01234\n1.12.2026;Čeněk;11000\n", "select max(\"Datum\"), (select \"Jméno\" from data order by \"Jméno\" limit 1), (select count(*) from data where \"PSČ\"='01234') from data", "cp1250")
    check("| 2026-12-01 | Čeněk | 1 |" in r and "above the head" in r, r)
    check("| 1200 |" in asked("A,B\nx,£95.00\ny,£1200.00\n", "select max(B) from data", "cp1252") and "| 5 |" in asked("Libellé;M\nPrélèvement EDF;5\n", "select sum(M) from data where \"Libellé\" like '%Prélèvement%'", "cp1252"), "files from London and Paris")
    check("| š |" in asked("a\tb\n1\tš\n", "select b from data", "utf-16") and "| 3 |" in asked("sep=;\na;b\n1;2\n", "select a+b from data"), "what Excel writes")
    for text, sql, want in (("Datum;B\n28.12.25;-900\n03.01.26;2345,67\n", "select sum(B) from data where Datum >= '2026-01-01'", "| 2345.67 |"), ("Day,X\n12/31/2025,1\n01/05/2026,2\n", "select max(Day) from data", "| 2026-01-05 |"), ("Day,X\n1/2/2025,1\n", "select Day from data", "January or in February"),
                            ("A;Cena\na;123 456 789\nb;950\n", "select max(Cena) from data", "| 123456789 |"), ("A;Cena\na;0050\nb;950\nc;1000\n", "select max(Cena) from data", "letter by letter"), ("X,Account balance\n1,950\n2,12000\n", 'select max("Account balance") from data', "| 12000 |"),
                            ("Cena;Kusy\n100;3\n", 'select "Cena"/"Kusy" from data', "whole number"), ("Cena;Kusy\n100,00;3\n", 'select "Cena"/"Kusy" from data', "| 33.33"), ("1.1.2026;A;5\n2.1.2026;B;6\n3.1.2026;C;7\n", "select count(*) from data", "| 3 |"), ("Item;1.1.2026;1.2.2026\nA;5;6\n", "select count(*) from data", "| 1 |"),
                            ("a;b\n1;5\nCelkem;5\n", "select sum(b) from data", "looks like a total"), ('a;b\n1;5\n2;"b;6\n3;7\n', "select count(*) from data", "never closed"), ("a;b\n1;+100,00\n2;1'000,50-\n3;(0,50)\n", "select sum(b) from data", "| -901 |"), ("Stand: 1,5\nDatum;Betrag;Text\n" + "1.1.2026;5,50;x\n" * 40, "select sum(Betrag) from data", "| 220 |"), ("".join(f"k{i};v{i}\n" for i in range(11)) + "\nID;Datum;Objem;VS\n1;1.1.2026;5,50;\n2;2.1.2026;4,50;\n3;2.1.2026;4,50;\n", "select sum(Objem) from data", "| 14.5 |"),
                            ("a;b\nx;1\nGesamtergebnis;3\ny;2\n", "select sum(b) from data", "looks like a total"), (",City,N\n1,a,100\n2,b,205\n,,305\n", "select sum(N) from data", "sum of the others"), ("F;X\nA;1 250,50\nB;0050\nC;300,00\n", 'select max(number("X")) from data', "| 1250.5 |"),
                            ("Datum,Text,Betrag\n1.1.2026,Kaffee,3,50\n2.1.2026,Bier,4\n3.1.2026,Bier,4\n", "select sum(Betrag) from data", "more cells than the head"), ("n;d\na;Dec 31, 2025\nb;2 Jan 2026\n", "select max(d) from data", "| 2026-01-02 |"), ("x;y\n1,5;2,5\n1,6;2,7\n", "select sum(y) from data", "| 5.2 |"),
                            ("Date;X\n31-Jan-25;1\n01-Mar-25;2\n15-Apr-25;3\n", "select sum(X) from data where Date >= '2025-03-01'", "| 5 |"), ("D,X\n2025/01/31,1\n2025/04/02,2\n", "select sum(X) from data where D >= '2025-04-01'", "| 2 |"), ("n,Section 1\na,5\nb,60\nc,100\n", 'select max("Section 1") from data', "| 100 |"),
                            ("A;Bestand;Preis\nx;950;1.450,00\ny;1.200;5,00\n", "select sum(Bestand) from data", "| 2150 |"), ("n;p\na;1 290,-\nb;990,- Kč\n", "select max(p) from data", "| 1290 |"), ("total;qty\n5;2\n", "select total/qty from data", "whole number"), ("Day,X\n31-12-2025,5\n02-01-2026 2:30 PM,6\n", "select max(Day) from data", "| 2026-01-02 14:30:00 |"), ("A;01.2026;02.2026\nx;5;6\ny;7;8\n", 'select sum("01.2026") from data', "| 12 |"), ("Month,Phone\nA,5\nB,100\n", "select max(Phone) from data", "| 100 |"),
                            ("a\n" + "4998.65\n" * 10000, "select sum(a) from data", "| 49986500 |")):
        check(want in asked(text, sql), f"{text[:60]!r}: {asked(text, sql)}")
    f = d / "x.db"
    f.unlink(missing_ok=True)
    db = sqlite3.connect(f)
    db.executescript("create table t(a); insert into t values (1); create view v as with recursive a(x) as (select 1 union all select x+1 from a) select count(*) from a")
    db.close()
    r = tb("look", file=str(f))
    check('Table "t", 1 rows' in r and 'View "v"' in r, r)
    f.unlink()  # nothing holds it open
    check(all(tb("ask", file=str(d / "t.csv"), sql=q).startswith("Error") for q in ("delete from data", "attach 'x' as y", "pragma user_version=1", "select load_extension('x')", "select 1; select 2")), "it only reads")
    return "no wrong number without a word"


async def helper_reports():
    """A helper that ends without a word is asked once more, without tools, for what it saw."""
    import types

    import agent
    asked = []

    async def loop(chat, turn, msgs, schemas, ctx, sub):
        asked.append((len(msgs), len(schemas)))
        sub["report"] = "" if len(asked) == 1 else "calc.py line 2: divides by len - 1"

    async def folder(chat):
        return "X"
    me = types.SimpleNamespace(loop=loop, folder=folder, switches=dict, extra_tools={}, models=types.SimpleNamespace(slots={"main": types.SimpleNamespace(ctx=8000)}))
    turn = types.SimpleNamespace(add=lambda **k: dict(k), push=lambda b: None)
    said = await agent.Agent._subagent(me, {"mode": "code"}, turn, {"role": "reviewer", "task": "check calc.py"})
    check("line 2" in said and len(asked) == 2 and asked[0][1] and asked[1] == (3, 0), f"the helper reports in the end: {said} {asked}")


async def test_library(v):
    await helper_reports()
    p, box = v.page, ".composer textarea"
    await v.post("skills", do="prompt", name="ship it", text="Ship $ARGUMENTS now")
    await v.post("skills", do="prompt", name="brew", text="Tea or coffee?")
    await v.post("skills", do="persona", name="Pirate", text="Say ARRR.")
    await v.home()
    await p.click(box)
    await p.keyboard.type("/")
    await p.wait_for_selector("#library")
    await p.keyboard.type("bre")
    check(await p.input_value(box) == "/bre" and await p.locator("#library .opt").count() == 1, "typing searches, the cursor stays")
    await v.shot("library")
    await p.keyboard.press("Enter")
    check(await p.input_value(box) == "Tea or coffee?" and not await p.locator("#library").count(), "Enter takes it")
    for text in ("/home/me", "/ "):
        await p.fill(box, "")
        await p.keyboard.type(text)
        await asyncio.sleep(.2)
        check(await p.input_value(box) == text and not await p.locator("#library").count(), f"{text} is just text")
    await p.fill(box, "")
    await p.keyboard.type("/")
    await p.wait_for_selector("#library")
    await p.keyboard.press("Escape")
    check(not await p.locator("#library").count(), "Escape closes")
    await p.fill(box, "")
    await p.keyboard.type("/")
    await p.wait_for_selector("#library")
    await p.keyboard.type("pir")
    await p.keyboard.press("Enter")
    await asyncio.sleep(.2)
    check(await p.evaluate("import('/ui/core.js').then(m => m.S.draft.persona)") == "Pirate", "a persona before the first message")
    check("Answers as Pirate" in await p.inner_text(".composer"), "the box says who answers")
    # names with a space, Enter before the list is there, and never an old list
    await v.post("skills", do="prompt", name="weekly report", text="My week")
    await p.fill(box, "")
    await p.keyboard.type("/weekly rep")
    await p.keyboard.press("Enter")
    for _ in range(40):
        if await p.input_value(box) == "My week":
            break
        await asyncio.sleep(.1)
    check(await p.input_value(box) == "My week", "Enter waits for the list")
    b, t = await p.locator(box).bounding_box(), None
    await p.fill(box, "")
    await p.keyboard.type("/")
    await p.wait_for_selector("#library")
    t = await p.locator("#library").bounding_box()
    check(t["y"] >= b["y"] + b["height"] or t["y"] + t["height"] <= b["y"] + 1, f"the menu leaves the box free: {b} {t}")
    check(await p.get_attribute(box, "aria-activedescendant") == "library-0", "a screen reader hears the row")
    await p.keyboard.press("Escape")
    await p.fill(box, "")
    # Search closes the menu; what does not go out comes back into the box
    await p.keyboard.type("/")
    await p.wait_for_selector("#library")
    await p.keyboard.press("Control+k")
    await p.wait_for_selector("#search")
    check(not await p.locator("#library").count(), "one thing at a time")
    await p.keyboard.press("Escape")
    await p.route("**/api/chat", lambda r: r.abort())
    await p.fill(box, "Do not lose this")
    await p.keyboard.press("Enter")
    await p.wait_for_selector(".toast.bad")
    check(await p.input_value(box) == "Do not lose this" and await p.evaluate("import('/ui/core.js').then(m => m.S.text)") == "Do not lose this", "a message that did not go out stays")
    await p.unroute("**/api/chat")
    v.errors.clear()
    # a slow answer of the server: two presses of Enter are one, each message goes to its own chat, a file that still loads comes along
    sent, other, mine = [], await new(v, title="other"), await new(v, title="mine")

    async def slow(r):
        sent.append((r.request.url.split("/api/")[1], json.loads(r.request.post_data) if "upload" not in r.request.url else None))
        await asyncio.sleep(.4)
        await r.fulfill(json=[{"name": "a.txt", "path": "a.txt", "kind": "text"}] if "upload" in r.request.url else {"message": None})
    for x in ("send", "stop", "call", "upload"):
        await p.route(f"**/api/{x}", slow)
    go = "import('/ui/thread.js').then(m => m.openChat('%s'))"
    await p.evaluate(go % mine)
    await p.fill(box, "")
    for keys in ("one", "Enter", "two", "Enter", "Enter"):
        await (p.keyboard.press if keys == "Enter" else p.keyboard.type)(keys)
    await asyncio.sleep(1.2)
    check([(x, b.get("text")) for x, b in sent] == [("send", "one"), ("send", "two")], f"{sent}")
    sent.clear()
    await p.keyboard.type("three")
    await p.keyboard.press("Enter")
    await p.keyboard.type("four")
    await p.keyboard.press("Enter")
    await p.evaluate(go % other)
    await asyncio.sleep(.8)
    check([(b["chat"], b["text"]) for _, b in sent] == [(mine, "three")] and await p.input_value(box) == "four", f"nothing goes to another chat: {sent}")
    sent.clear()
    await p.evaluate("import('/ui/thread.js').then(m => { m.upload([new File(['x'], 'a.txt')]); })")
    await p.click(box)
    await p.keyboard.press("Enter")
    await asyncio.sleep(1.2)
    check([x for x, _ in sent] == ["upload", "send"] and len(sent[1][1]["files"]) == 1, f"the file comes along: {sent}")
    for x in ("send", "stop", "call", "upload"):
        await p.unroute(f"**/api/{x}")
    await v.home()
    await p.fill(box, "")
    # a new name for a persona reaches the chats that use it
    c = await new(v, title="who")
    await v.post("chat", id=c, persona="Pirate")
    await v.post("skills", do="persona", old="Pirate", name="Corsair", text="Say ARRR.")
    r = await v.get(f"test_prompt?chat={c}")
    check("Persona for this chat, Corsair" in json.dumps(r), "renamed in the chat too")
    await v.home()
    # the page: nothing typed gets lost, taken names are refused, two clicks count once
    await p.click("#settings")
    await p.click('[data-setting="skills"]')
    await p.click("#new-prompt")
    await p.fill("#x-name", "brew")
    await p.fill("#x-text", "My long text")
    await p.click('.dlg button:has-text("Save")')
    await p.wait_for_selector(".toast.bad")
    await p.keyboard.press("Escape")
    check(await p.locator("#x-text").count(), "Escape asks once before it throws a text away")
    for _ in range(30):  # the browser tells it a moment later
        if v.errors:
            break
        await asyncio.sleep(.1)
    v.errors[:] = [e for e in v.errors if "400" not in e]  # that refusal is the wanted result
    check(await p.input_value("#x-text") == "My long text", "the dialog stays with the text")
    await p.fill("#x-name", "brew 2")
    await p.dblclick('.dlg button:has-text("Save")')
    await p.wait_for_selector('[data-prompt="brew 2"]')
    await p.click('[data-prompt="brew 2"] button:has-text("Delete")')
    await p.click('.dlg button:has-text("Delete")')
    await p.wait_for_selector('[data-prompt="brew 2"]', state="detached")
    await p.click("#new-skill")
    for k, t in {"name": "Účetní doklady", "about": 'Czech: "bills" # and more', "text": "Sort them."}.items():
        await p.fill(f"#x-{k}", t)
    await p.click('.dlg button:has-text("Save")')
    await p.wait_for_selector('[data-skill="ucetni-doklady"]')
    s = await v.get("skills")
    check(next(x["about"] for x in s["skills"] if x["name"] == "ucetni-doklady") == 'Czech: "bills" # and more', "the whole sentence is kept")
    await p.click('[data-skill="ucetni-doklady"] button:has-text("Edit")')
    await p.wait_for_selector("#x-whole")
    await p.fill("#x-whole", (await p.input_value("#x-whole")).replace("Sort them.", "Sort them by date."))
    await p.click('.dlg button:has-text("Save")')
    await p.wait_for_selector(".dlg", state="detached")
    check("by date" in (await v.get("skills?read=ucetni-doklady"))["whole"], "a skill can be changed")
    check(await p.evaluate("document.activeElement?.getAttribute('aria-label')") == "Edit ucetni-doklady", "the keyboard is back where it was")
    await v.post("skills", do="remove", key="skill:ucetni-doklady")
    r = await v.post("skills", do="skill", name="日本語", about="x", text="y")
    check("日本語" in [x["name"] for x in r["skills"]], "a name in any letters")
    await v.post("skills", do="remove", key="skill:日本語")
    await v.post("skills", do="mine", name="Long", text="x" * 7900, new=True)
    r = await v.post("skills", do="mine", name="Late", text="y" * 500, new=True)
    check([x["read"] for x in r["mine"]] == [7900, 0], "what finds no room says so")
    r = await v.post("skills", do="mine", name="Long", chat=True)
    check(r["mine"][0]["chat"] and len(r["mine"][0]["text"]) == 7900, "the switch keeps the text")
    for n in ("Long", "Late"):
        await v.post("skills", do="mine", name=n, text="")
    await v.home()
    return "searches while typing, keeps what was typed"


odd_fixture()
REPOS = OUT / "repos"
test_import_odd.env = {**BRING, "CLAUDE_CONFIG_DIR": str(ODD / "me/.claude"), "VOSA_SKILLS": str(ODD / "vosa/skills"), "VOSA_PLUGINS": str(ODD / "vosa/plugins"), "VOSA_HELPERS": str(ODD / "vosa/helpers")}
test_plugins_odd.env = {**ENV, "VOSA_PLUGINS": str(ODD / "plugins")}
test_library.env = ENV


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
    hub.up.shutdown()  # test_import uses the same port, and Windows lets two servers share one
    hub.up.server_close()
    hub.up = None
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


async def test_attach_odd(v):
    """A recording of a browser does not say how long it is, and a damaged file is told in words instead of an error number."""
    import av
    import numpy as np
    T.mkdir(parents=True, exist_ok=True)

    class Pipe:  # cannot go back to write the length
        def __init__(self):
            self.b = b""

        def write(self, x):
            self.b += bytes(x)
            return len(x)
    out = Pipe()
    with av.open(out, "w", format="matroska") as c:
        s = c.add_stream("mpeg4", rate=10)
        s.width, s.height, s.pix_fmt = 160, 120, "yuv420p"
        for i in range(120):
            for q in s.encode(av.VideoFrame.from_ndarray(np.full((120, 160, 3), i * 2, np.uint8), format="rgb24")):
                c.mux(q)
        for q in s.encode():
            c.mux(q)
    (T / "live.webm").write_bytes(out.b)
    (T / "damaged.mp4").write_bytes(b"nothing of a video")
    await v.home()
    await attach(v, "live.webm", "damaged.mp4")
    await v.say("What is in these files?")
    m = await v.done(500)  # how much a small model writes here is up to it: 73 to over 120 s on GitHub's PC
    a, b = [next(x.get("detail", "") for x in m["blocks"] if n in x.get("text", "")) for n in ("live.webm", "damaged.mp4")]
    check("A video of 12 s" in a and "9.0 s" in a, f"the length and the frames: {a}")
    check("damaged" in b and not any(x["type"] == "error" for x in m["blocks"]), f"the damaged file: {b}")
    return a[:60]


async def test_attach_kinds(v):
    """Slides are read, a file that is no text is told with its place, and a drawing on a see-through ground is not black on black."""
    import io
    import zipfile

    from PIL import Image

    import agent
    T.mkdir(parents=True, exist_ok=True)
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    with zipfile.ZipFile(T / "talk.pptx", "w") as z:
        for n, t in ((1, "First"), (10, "Last"), (2, "Second")):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<s {a}><a:p><a:r><a:t>{t}</a:t></a:r><a:r><a:t> page</a:t></a:r></a:p></s>")
    with zipfile.ZipFile(T / "stuff.zip", "w") as z:
        z.writestr("inside.txt", "hello")
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(T / "logo.png")
    dot = Image.open(io.BytesIO(base64.b64decode(agent.as_jpeg(T / "logo.png").split(",")[1]))).getpixel((5, 5))
    check(min(dot) > 250, f"the see-through ground became {dot}")
    sent = agent.Agent.user_content(None, {"text": "Hi", "meta": {}, "blocks": [{"type": "file", "kind": "file", "name": n, "path": str(T / n)} for n in ("talk.pptx", "stuff.zip")]})
    check(sent.index("First page") < sent.index("Second page") < sent.index("Last page"), f"the slides in their order: {sent}")
    check(str(T / "stuff.zip") in sent, f"the place of the archive: {sent}")
    await v.home()
    await attach(v, "talk.pptx", "stuff.zip")
    await v.say("What is in these files?")
    m = await v.done(500)  # how much a small model writes here is up to it: 73 to over 120 s on GitHub's PC
    check(not any(x["type"] == "error" for x in m["blocks"]), f"an error: {m['blocks']}")
    return "slides, archive, see-through picture"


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
    check(name in t and f"{s['speed']:g} tokens/s" in t and s["speed"] > 5, f"model and speed: {t[:200]}")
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
    (d / "new.txt").write_text("not committed")
    check((await v.post("worktree", chat=c, name="try")) == {"open": 1}, "nothing says that the uncommitted file is not in the copy")
    r = await v.post("worktree", chat=c, name="try", sure=True)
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
