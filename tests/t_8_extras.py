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
    for f, col, want in (("us.csv", "Amount", "1248301.5"), ("whole.csv", "Amount", "13734"), ("cz.csv", "Castka", "1232.0"), ("de.csv", "Preis", "2468.56")):
        said = await run("tables_ask", file=str(d / f), sql=total(col))
        check(f"| {want} |" in said and ("a guess" in said) == (f == "whole.csv"), f"{f}: {said}")
    said = await run("tables_ask", file=str(d / "cz.csv"), sql="select Telefon, Verze, Kod from data")
    check("| 777 123 456 | 3.10 | 007 |" in said and "is text" in said, f"phone numbers, versions and codes stay as they are: {said}")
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
    check("LANTERN" in m["text"], f"the model used the skill by itself: {m['text'][:200]}")
    c = await new(v, model=MAIN, title="pirate")
    await v.post("skills", do="persona", name="Pirate", text="Talk like a pirate. Say ARRR in every answer.")
    await v.post("chat", id=c, persona="Pirate")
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
        check(out[1].endswith("= 117.596666667"), out[1])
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
        check({x["name"] for x in d["left"]} == {"enabledPlugins", "gone", "p", "one", "two", "three"} and all(x["why"] for x in d["left"]), f"the broken ones have a reason: {d['left']}")
        d = await v.get(f"import?from={C / 'shop'}")
        check({x["id"] for x in d["items"]} == {"plugin:ok", "skill:s"} and {x["name"] for x in d["left"]} == {"metadata", "Plugin 2 of the list", "far"}, f"a list with mistakes: {d}")
        # a copy that fails: the plugin from before stays whole and goes on, and nothing half-finished counts
        plugins, box = C / "vosa/plugins", f"{home / 'plugins/cache/shop/toolbox/1.0'}"
        old = {f: f.read_bytes() for f in (plugins / "toolbox").rglob("*") if f.is_file()}
        (C / "vosa/plugins.incoming").write_text("in the way", "utf8")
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
        (C / "vosa/plugins.incoming").unlink()
        r = await v.post("import", ids=["plugin:toolbox"], **{"from": box})
        q = {q["id"]: q for q in (await v.get("skills"))["plugins"]}
        check(r["done"] == ["toolbox"] and not q["toolbox"]["runs"] and not q["toolbox"]["tools"] and not (C / "vosa/plugins.incoming").exists(), f"a new version waits for a new yes: {r} {q['toolbox']}")
        for i in ("half.new", "wrong"):
            shutil.rmtree(plugins / i)
        # paths and headers that are made to do harm
        check(not any(cf.within(C, x) for x in ("//h/s", "\\\\h\\s", "/etc", "~/x", "C:/x", "c:x", "../x", "a/../../x", 5)) and cf.within(C, "./a/../b"), "only relative paths that stay inside")
        t = time.time()
        many = "a0: &a0 [x,x,x,x,x,x,x,x,x]\n" + "".join(f"a{i}: &a{i} [{','.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 10))
        check(cf.words(cf.front(f"---\n{many}name: z\nd: *a9\n---\nb")[0]["d"]) == "*a9" and cf.front("---\nname: z\nd: " + "[" * 100_000 + "\n---\nb")[0]["name"] == "z", "headers that grow or nest without end")
        check(cf.uncommented("a<!-- b -->c" + "<!--" * 120_000).startswith("ac<!--") and time.time() - t < 5, "comments that never end")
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
    m = await v.done(120)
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
    m = await v.done(120)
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
