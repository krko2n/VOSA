"""The pages around the chat, used in a hurry: double clicks, empty fields, notes, projects and settings with odd values."""
import asyncio
import base64
import contextlib
import hashlib
import json
import os
import sqlite3
import time

from harness import DATA, OUT, ROOT, SLOT, check, wipe


async def test_dialogs(v):
    """A dialog works once for two clicks, takes Enter, keeps Tab inside and gives the focus back."""
    p = v.page
    await v.home()
    await p.focus("#new-project")
    await p.keyboard.press("Enter")
    await p.fill("#project-name", "Only one")
    for _ in range(9):  # more often than it has fields
        await p.keyboard.press("Tab")
        check(await p.evaluate("!!document.activeElement.closest('.dlg')"), "Tab stays in the dialog")
    await p.keyboard.press("Escape")
    check(await p.evaluate("document.activeElement.id") == "new-project", "after Escape the keyboard is where it was")
    await p.click("#new-project")
    await p.fill("#project-name", "Only one")
    await p.dblclick('.dlg button:has-text("Create project")')
    await p.wait_for_selector('h1.hl:has-text("Only one")')
    check(len([x for x in await v.get("projects") if x["name"] == "Only one"]) == 1, "a double click makes one project")
    await v.home()
    await p.click("#new-project")
    await p.fill("#project-name", "By Enter")
    await p.keyboard.press("Enter")
    await p.wait_for_selector('h1.hl:has-text("By Enter")')
    await v.home()
    return "two clicks count once, Enter confirms, Tab stays inside, the focus comes back"


async def test_projects_by_hand(v):
    """Names in other letters, an empty name, a folder copied from Explorer, and the way to get rid of a project."""
    p = v.page
    a, b = await v.post("project", name="\u0645\u0631\u062d\u0628\u0627"), await v.post("project", name="\u4f60\u597d")
    check(a["folder"].lower() != b["folder"].lower(), f"two projects do not share a folder: {a['folder']}")
    check("name" in (await v.post("project", id=a["id"], name="  ", instructions=""))["error"], "a project keeps a name")
    q = await v.post("project", name="Quoted", folder='"' + a["folder"] + '-q"')
    check(q.get("folder") == a["folder"] + "-q", f"quotation marks around a path do no harm: {q}")
    check("cannot be opened" in (await v.post("project", name="Nowhere", folder="Q:\\nowhere")).get("error", ""), "a drive that is not there is said in words")
    await v.home()
    await p.click(f'[data-project="{q["id"]}"]')
    await p.click("#pick-folder")
    await p.click('.pop .opt:has-text("Pick another folder")')
    await p.fill("#folder-path", str(OUT / "elsewhere"))
    await p.click('.dlg button:has-text("Use this folder")')
    await asyncio.sleep(0.3)
    check("elsewhere" in await p.locator("#pick-folder").inner_text(), "another folder that is picked on the page of a project stays")
    await p.click("#new")
    d = await p.evaluate("import('/ui/core.js').then(m => [m.S.draft.project, m.S.draft.folder])")
    check(d == [None, None], f"after a look at a project a new chat is an ordinary one: {d}")
    c = await v.post("chat", mode="chat", project=q["id"])
    await p.click(f'[data-project="{q["id"]}"]')
    await p.click("#drop-project")
    await p.click('.dlg button:has-text("Delete project")')
    await v.until("id => !document.querySelector(`[data-project='${id}']`)", q["id"], 10)
    check(c["id"] == (await v.get(f"chat?id={c['id']}"))["id"] and (await v.get(f"chat?id={c['id']}"))["project"] is None, "its chat stays")
    for x in (a, b):
        await v.post("project", do="delete", id=x["id"])
    await v.post("delete_chat", id=c["id"])
    await v.home()
    return "own folders, a name always, quotes and missing drives, deleting leaves the chats"


async def test_notes_and_names(v):
    """Settings used in a hurry: an empty note, a note written by hand, an empty and a very long name, sections in one order."""
    p = v.page
    await v.home()
    await p.click("#settings")
    names = await p.locator("[data-setting]").evaluate_all("l => l.map(e => e.dataset.setting)")
    check(names[:3] == ["general", "permissions", "auto"] and names[-1] == "updates", f"always in the same order: {names}")
    await p.click('[data-setting="memory"]')
    await p.click('#memory button:has-text("Add note")')
    check("note first" in (await p.locator(".toast").inner_text()) and not (await v.get("memory"))["items"], "an empty note is not kept")
    v.errors[:] = [e for e in v.errors if "400 (Bad Request)" not in e]  # that refusal is wanted
    await p.fill("#new-note", "The spare key hangs by the PELICAN picture")
    await p.keyboard.press("Enter")
    await p.wait_for_selector('[data-memory]:has-text("PELICAN")')
    check(await p.locator('[data-memory] button:has-text("Only its chat")').count() == 0, "a note written by hand has no chat it could go back to")
    note = (await v.get("memory"))["items"][0]
    await v.post("memory", do="move", id=note["id"], scope="chat")  # what a full memory does
    d = sqlite3.connect(DATA / "vosa.db")
    d.row_factory = sqlite3.Row
    import memory

    class Agent:  # only what the search needs
        class db:
            q = staticmethod(lambda sql, *a: [dict(r) for r in d.execute(sql, a)])
            search = staticmethod(lambda *a, **k: [])

    class Turn:
        add = staticmethod(lambda **k: None)
    found = memory.search(Agent, {"id": "x"}, Turn, "pelican")
    d.close()
    check("spare key" in found, f"chats still find it after it moved: {found}")
    await v.post("memory", do="delete", id=note["id"])
    await p.click('[data-setting="general"]')
    was = await p.input_value("#user-name")
    await p.fill("#user-name", "W" * 60)
    await p.click("#save-name")
    await p.click("#back")
    box, side = await p.locator("#settings").bounding_box(), await p.locator("#aside").bounding_box()
    check(box["x"] + box["width"] <= side["x"] + side["width"], "a long name leaves the settings button where it is")
    await p.click("#settings")
    await p.click('[data-setting="general"]')
    await p.fill("#user-name", " ")
    await p.click("#save-name")
    await v.until("n => document.getElementById('user-name')?.value === n", was, 10)
    await v.home()
    return "nothing empty is kept, notes stay findable, a long name breaks nothing, an empty one means the account's"


NEW = ROOT / "temp" / f"fresh-models{SLOT or ''}"


async def test_model_files(v):
    """A PC without a Models folder, a download that was cut off when VOSA was closed, and a file that is no model."""
    p = v.page
    r = await v.get("hub?repo=a/b")
    check("cannot be reached" in str(r) and "WinError" not in str(r), f"without internet it says so: {r}")
    await v.stop()
    part = NEW / ".half.part"
    part.mkdir(parents=True)
    (part / "half.gguf").write_bytes(b"x" * 1000)
    (part / "job.json").write_text(json.dumps({"repo": "a/b", "size": 4000, "parts": [{"path": "half.gguf", "size": 4000, "sha256": "0" * 64}]}), "utf8")
    junk = NEW / ".junk.part"
    junk.mkdir()
    (junk / "junk.gguf").write_bytes(b"x" * 1000)
    (junk / "job.json").write_text(json.dumps({"repo": "a/junk", "size": 1000, "parts": [{"path": "junk.gguf", "size": 1000, "sha256": hashlib.sha256(b"x" * 1000).hexdigest()}]}), "utf8")
    known = NEW / "gemma-4-E4B-it-qat-q4_0" / "gemma-4-E4B_q4_0-it.gguf"  # the folder and name VOSA looks for
    known.parent.mkdir()
    known.write_bytes(b"GGUF\3\0")
    await v.start(fresh=False)
    p = v.page
    await v.home()
    await p.click('[data-nav="models"]')
    await p.wait_for_selector("#damaged")
    check(known.name in await p.locator("#damaged").inner_text(), "the damaged file is named, and VOSA is open")
    check(await p.locator('[data-again="half"]').count() == 1, "the unfinished download can go on")
    await p.click('[data-drop="half"]')
    await v.until("() => !document.querySelector('[data-again=\"half\"]')", None, 10)
    check(not part.exists(), "or it is deleted, with its files")
    await p.click('[data-again="junk"]')
    await p.wait_for_selector('#downloads:has-text("no language model")')
    check("ready" not in await p.locator(".toast").inner_text(), "a file that is no model is not called ready")
    await p.click('[data-drop="junk"]')
    await v.until("() => !document.querySelector('[data-drop]')", None, 10)
    check(not (NEW / "junk").exists(), "it can be deleted here")
    await p.click("#get-model")
    check(await p.locator("[data-start-model]").count() == 2, "somebody who knows no model gets two names")
    await p.keyboard.press("Escape")
    await v.home()
    await p.click('[data-action="compare"]')
    check("2 language models" in await p.locator(".toast").inner_text() and not await p.locator(".dlg").count(), "nothing to compare is said at once")
    wipe(NEW)
    return "no folder, no internet, half a download, a broken file: each says what to do"


wipe(NEW)
test_model_files.env = {"VOSA_MODELS": str(NEW), "VOSA_HUB": "http://127.0.0.1:1"}


async def test_damaged_settings(v):
    """One value cut off in the settings, and sizes of panes that make no sense."""
    await v.stop()
    d = sqlite3.connect(DATA / "vosa.db")
    d.execute("insert or replace into settings select 'ctx_for.' || ?, '{\"x\": \"much\"}'", (os.environ.get("COMPUTERNAME", ""),))
    for k, x in (("perm.chat", '"pl'), ("user", '"cut'), ("updates", "{"), ("switches", "[1]"), ("cues", '"loud"'), ("user", "[5]"), ("perm.code", '"everything"'), ("skills.off", "7"), ("visual", "{}"), ("searxng", "3"), ("layout", '{"big": true, "side": "wide", "right": null, "tabs": {"chat": []}}')):
        d.execute("insert or replace into settings values(?,?)", (k, x))
    d.commit()
    d.close()
    await v.start(fresh=False)
    p = v.page
    check(await p.locator("#aside").count() == 1 and (await v.get("state"))["perm"] == {"chat": "auto", "code": "accept"}, "the window opens with its usual values")
    for page in ("permissions", "sounds", "general", "search", "skills"):
        await p.click("#settings") if await p.locator("#settings").count() else None
        await p.click(f'[data-setting="{page}"]')
        await p.wait_for_selector(".page h1")
    await v.home()
    return "VOSA opens and takes the usual value for what is damaged"


test_damaged_settings.fresh = True


async def test_unload_while_working(v):
    """The model cannot be taken away by hand under an answer; when the answer is done, it can."""
    c = (await v.post("chat", mode="code", perm="yolo", folder=str(OUT / "unload"), title="unload"))["id"]
    await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {"command": "python -c \"import time; time.sleep(3)\""}}])
    await v.post("send", chat=c, text="Go")
    await asyncio.sleep(1)
    r = await v.post("unload")
    check("at work" in str(r), f"it says why it does not: {r}")
    t0 = time.time()
    while (await v.get(f"chat?id={c}"))["state"] != "done" and time.time() - t0 < 40:
        await asyncio.sleep(0.3)
    m = (await v.get(f"messages?chat={c}"))[-1]
    check(not any(b["type"] == "error" for b in m["blocks"]) and "error" not in await v.post("unload"), f"the answer came to its end: {m['blocks']}")
    return "refused while a chat works, done afterwards"


async def test_damaged_chats(v):
    """The file with the chats breaks, first in one text while VOSA is open, then in the middle and at its end: VOSA opens, says so and saves what can be read."""
    ids = []
    for i in range(3):
        ids.append((await v.post("chat", title=f"kept {i}"))["id"])
        await v.post("test_script", chat=ids[-1], calls=[], say="word " * 3000)
        await v.post("send", chat=ids[-1], text=f"Hello {i}")
        for _ in range(100):
            if (await v.get(f"chat?id={ids[-1]}"))["state"] == "done":
                break
            await asyncio.sleep(0.1)

    async def rescue(harm):
        await v.stop()
        await asyncio.to_thread(harm)
        opening = asyncio.create_task(v.start(fresh=False))
        t0 = time.time()
        while time.time() - t0 < 40:
            with contextlib.suppress(Exception):
                if await v.page.locator('[data-way="saved"]').count():
                    break
            await asyncio.sleep(0.3)
        said = await v.page.inner_text("body")
        await v.shot("damaged-chats")
        await v.page.click('[data-way="saved"]')
        await opening
        return said

    def bad_text():
        d = sqlite3.connect(DATA / "vosa.db")
        d.execute("update messages set text=cast(x'A5A5FF' as text) where chat=? and role='user'", (ids[0],))
        d.commit()
        d.close()
    await v.stop()
    await asyncio.to_thread(bad_text)
    await v.start(fresh=False)
    r = await v.get(f"messages?chat={ids[0]}")
    check("damaged" in str(r) and (DATA / "damaged-seen").exists(), f"a chat that cannot be read says why: {str(r)[:200]}")
    said = await rescue(lambda: None)
    check("is damaged" in said and "3 chats" in said and "Begin with no chats" in said, f"the window says {said[:400]}")
    check([len(await v.get(f"messages?chat={i}")) for i in ids] == [2, 2, 2] and not (DATA / "damaged-seen").exists(), "every chat opens again")

    def cut():
        d = sqlite3.connect(DATA / "vosa.db")
        page = d.execute("pragma page_size").fetchone()[0]

        def last():  # the page with the end of the list of tables
            d.commit()
            d.execute("pragma wal_checkpoint(truncate)")
            head = (DATA / "vosa.db").read_bytes()[:112]
            return int.from_bytes(head[108:112]) if head[100] == 5 else 0
        was = now = last()
        for i in range(60):  # an update that adds tables writes it at the end of the file; when that is missing, the file answers nothing at all
            d.execute(f"create table later{i}(id text, {', '.join(f'column_number_{k} text' for k in range(20))})")
            if (now := last()) != was:
                break
        d.close()
        assert now != was
        os.truncate(DATA / "vosa.db", (now - 1) * page)
    said = await rescue(cut)
    n = await v.get("chats")
    check(isinstance(n, list) and len(n) >= 1 and len(list(DATA.glob("damaged-*/vosa.db"))) == 2, f"both damaged files are kept, and the chats that could be read are there: {n}")
    left = len(n)

    def no_list():  # the list of tables is partly near the end of an old file, and nothing can be asked without it
        d = sqlite3.connect(DATA / "vosa.db")
        d.execute("pragma wal_checkpoint(truncate)")
        d.close()
        with open(DATA / "vosa.db", "r+b") as f:
            f.write(b"\xa5" * 4096)
    said = await rescue(no_list)
    n = await v.get("chats")
    check(len(n) == left and f"{left} chat" in said and all([await v.get(f"messages?chat={c['id']}") for c in n]), f"without the list of tables {len(n)} of {left} chats came back: {said[:400]}")
    await v.home()
    return "a damaged text, a file without its end and one without its list of tables: VOSA opens with what can be read and keeps the damaged file"


test_damaged_chats.fresh = True


async def test_copy_of_chats(v):
    """VOSA makes a copy of its chats by itself. When the file with them is broken beyond reading, or gone, the copy is offered with its date; after an empty start it is kept beside the damaged file."""
    for i in range(2):
        c = (await v.post("chat", title=f"kept {i}"))["id"]
        await v.post("test_script", chat=c, calls=[], say="word " * 300)
        await v.post("send", chat=c, text=f"Hello {i}")
        while (await v.get(f"chat?id={c}"))["state"] != "done":
            await asyncio.sleep(0.1)
    v.env["VOSA_COPY_AFTER"] = "1"
    await v.restart()
    for _ in range(100):
        if (DATA / "copy.zip").exists():
            break
        await asyncio.sleep(0.2)
    v.env.pop("VOSA_COPY_AFTER")
    check((DATA / "copy.zip").exists() and not list(DATA.glob("copy.[np]*")), "a copy was made")
    size = sum(p.stat().st_size for p in DATA.glob("vosa.db*"))
    check((DATA / "copy.zip").stat().st_size < size / 2, f"packed: {(DATA / 'copy.zip').stat().st_size} of {size} bytes")

    async def choose(harm, way):
        await v.stop()
        harm()
        opening = asyncio.create_task(v.start(fresh=False))
        t0 = time.time()
        while time.time() - t0 < 40:
            with contextlib.suppress(Exception):
                if await v.page.locator(f'[data-way="{way}"]').count():
                    break
            await asyncio.sleep(0.3)
        said = await v.page.inner_text("body")
        await v.shot("copy-of-chats")
        await v.page.click(f'[data-way="{way}"]')
        await opening
        return said, len(await v.get("chats"))

    def head():
        with open(DATA / "vosa.db", "r+b") as f:
            f.write(b"\xa5" * (DATA / "vosa.db").stat().st_size)
        for x in DATA.glob("vosa.db-*"):
            x.unlink()
    said, n = await choose(head, "copy")
    check("damaged" in said and f"The copy of {time.localtime().tm_mday} " in said and "2 chats with 4 messages" in said and "can still be read" not in said and n == 2, f"the copy brings {n} chats: {said[:600]}")

    def gone():
        for x in DATA.glob("vosa.db*"):
            x.unlink()
    said, n = await choose(gone, "empty")
    check("is gone" in said and "2 chats with 4 messages" in said and n == 0, f"an empty start: {n} chats, {said[:600]}")
    check(not (DATA / "copy.zip").exists() and len(list(DATA.glob("damaged-*/copy.zip"))) == 1, "the good copy is kept, and no copy of the empty start takes its place")
    await v.restart()
    check(await v.get("chats") == [], "the next start asks nothing")
    return "made by itself, offered for a broken and a lost file, kept after an empty start"


test_copy_of_chats.fresh = True


async def test_copy_switched_off(v):
    """The switch in Settings: off deletes the copy and makes no new one, also not one that is just being made; on brings it back. One from before an update goes after a week."""
    import subprocess
    import sys

    def alone(code):
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", f"import sys; sys.path.insert(0, r'{ROOT / 'server'}'); import rescue; {code}"], env={**os.environ, "VOSA_DATA": str(DATA)}, capture_output=True, text=True)
        return r.stdout.strip() or r.stderr[-300:]
    c = (await v.post("chat", title="kept"))["id"]
    await v.post("test_script", chat=c, calls=[], say="word")
    await v.post("send", chat=c, text="Hello")
    v.env["VOSA_COPY_AFTER"] = "1"
    try:
        await v.restart()
        for _ in range(100):
            if (DATA / "copy.zip").exists():
                break
            await asyncio.sleep(0.2)
        check((DATA / "copy.zip").exists(), "no copy at first")
        await v.page.evaluate("import('/ui/core.js').then(m => m.fire('view', 'settings:general'))")
        await v.page.wait_for_selector("#copies.on")
        await v.page.click("#copies")
        await v.page.wait_for_selector("#copies:not(.on)")
        for _ in range(50):
            if not (DATA / "copy.zip").exists():
                break
            await asyncio.sleep(0.1)
        check(not (DATA / "copy.zip").exists(), "the copy is still there")
        await v.shot("copy-switch")
        await v.restart()
        await asyncio.sleep(3)
        check(not (DATA / "copy.zip").exists(), "a copy was made although it is off")
        check((r := alone("print([rescue.keep(wanted=lambda: False)])")) == "['']" and not list(DATA.glob("copy.*")), f"{r}: switched off while one was made: it was kept")
        check((r := alone("print([rescue.keep(), rescue.count(rescue.COPY)])")) == "['', (1, 2)]", f"{r}: no copy before an update")
        os.utime(DATA / "copy.zip", (time.time() - 8 * 86400,) * 2)
        await v.restart()
        await asyncio.sleep(3)
        check(not (DATA / "copy.zip").exists(), "the one from before an update stays for ever")
        await v.page.evaluate("import('/ui/core.js').then(m => m.fire('view', 'settings:general'))")
        await v.page.wait_for_selector("#copies[aria-checked=false]")
        await v.page.click("#copies")
        await v.restart()
        await asyncio.sleep(3)
        check((DATA / "copy.zip").exists(), "switched on again, and there is no copy")
        raw = (DATA / "copy.zip").read_bytes()
        (DATA / "copy.zip").write_bytes(raw[:len(raw) // 2] + b"\0" * 50 + raw[len(raw) // 2 + 50:])
        check((r := alone("print(rescue.count(rescue.COPY))")) == "None", f"{r}: a damaged copy counts as a good one")
    finally:
        v.env.pop("VOSA_COPY_AFTER")
    return "deleted, not made again, back when it is on"


test_copy_switched_off.fresh = True


async def test_pages_by_keyboard(v):
    """The Models page and a switch without a mouse; the size of the context that was set there holds."""
    p = v.page
    await v.home()
    await p.click('[data-nav="models"]')
    last = p.locator("[data-model]").last
    mid = await last.get_attribute("data-model")
    await last.focus()
    await p.keyboard.press("Enter")
    await v.until("m => document.querySelector(`[data-model='${m}']`).getAttribute('aria-current') === 'true' && document.querySelector('#ctx-range')", mid, 10)
    await p.focus("#ctx-range")
    was = await p.locator("#model-detail b").first.inner_text()
    for _ in range(3):
        await p.keyboard.press("ArrowLeft")
    now = await p.locator("#model-detail b").first.inner_text()
    check(int(now[:-1]) < int(was[:-1]), f"the arrow keys move the slider: {was}, then {now}")
    await v.until("() => import('/ui/core.js').then(m => Object.keys(m.S.ctxFor || {}).length === 1)", None, 10)
    await asyncio.sleep(0.5)
    await v.restart()
    p = v.page
    check((await v.get("state"))["ctxFor"].get(mid) == int(now[:-1]) * 1024, "the size is still there after a restart")
    await p.click('[data-nav="models"]')
    await p.click(f'[data-model="{mid}"]')
    await p.wait_for_selector("#ctx-usual:visible")
    await p.click("#ctx-usual")
    await v.until("() => import('/ui/core.js').then(m => !Object.keys(m.S.ctxFor).length)", None, 10)
    await p.click("#settings")
    await p.click('[data-setting="updates"]')
    await p.focus("#upd-new")
    await p.keyboard.press("Space")
    await v.until("() => document.querySelector('#upd-new').getAttribute('aria-checked') === 'false'", None, 10)
    await asyncio.sleep(0.8)
    check(await p.evaluate("document.activeElement.id") == "upd-new", "the switch keeps the focus")
    await p.keyboard.press("Space")
    await v.home()
    return "models are picked, the slider moves, its size stays, a switch keeps the focus"


test_pages_by_keyboard.fresh = True


async def test_library_page(v):
    """A picture stays reachable after its chat was deleted; a file that is gone leaves a card, not a broken picture."""
    p = v.page
    OUT.mkdir(parents=True, exist_ok=True)
    pic = OUT / "blue \u0161\u010d\u0159.png"
    pic.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPj/HwADBwIAMCbHYQAAAABJRU5ErkJggg=="))
    d = sqlite3.connect(DATA / "vosa.db", timeout=20)
    for i, f in (("t-here", pic), ("t-gone", OUT / "gone.png")):
        d.execute("insert into library values(?,?,?,?,?,?,?)", (i, "no-such-chat", "image", str(f), i, "{}", time.time()))
    d.commit()
    try:
        await v.home()
        await p.click('[data-nav="library"]')
        await v.until("() => [...document.querySelectorAll('.page .card')].some(e => e.innerText.includes('Cannot be shown'))", None, 10)
        v.errors[:] = [e for e in v.errors if "404" not in e]  # the file that is gone
        await p.click('.page button:has-text("t-here")')
        await v.until("() => document.querySelector('#right img[src*=\"blue\"]')", None, 10)
        check(await p.evaluate("import('/ui/core.js').then(m => m.S.view)") == "home", "beside the home screen, because its chat is gone")
        await v.home()
        v.errors[:] = [e for e in v.errors if "404" not in e]
    finally:
        d.execute("delete from library where id in ('t-here','t-gone')")
        d.commit()
        d.close()
    return "opens without its chat; a missing file says so"
