"""Somebody changes his mind while something is running: what he chose last counts, and nothing he wrote or did gets lost."""
import asyncio
import types

from harness import OUT, check
from t_c_upgrade import again, core, folder, scripted

SLOW = ("run_command", {"command": "ping -n 5 127.0.0.1 >nul"})
busy = "() => document.getElementById('pulse')?.dataset.phase === 'command'"


async def test_plan_midway(v):
    """Manual is chosen while a plan waits for the yes: the yes starts the work, and Manual stays."""
    d = folder("plan-midway")
    await v.home("code")
    c = (await v.post("chat", mode="code", perm="plan", folder=str(d)))["id"]
    await v.page.wait_for_selector(f'[data-chat="{c}"]')
    await v.page.click(f'[data-chat="{c}"]')
    write = {"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}
    await v.post("test_script", chat=c, more=3, calls=[{"name": "update_plan", "arguments": {"steps": [{"text": "write a.txt", "state": "todo"}]}}], then=[[], [write]])
    await v.say("Make a plan for the file a.txt")
    await v.until("() => document.querySelector('[data-q][data-color=\"yellow\"]:not(.answered)')", None, 20)
    await v.page.click("#pick-perm")
    await v.page.click('.pop .opt:has-text("Manual")')
    await v.answer(await v.page.locator('[data-q][data-color="yellow"]:not(.answered)').first.get_attribute("data-q"), "go")
    q = await v.ask_red(20)
    check(q and not (d / "a.txt").exists() and (await v.get(f"chat?id={c}"))["perm"] == "manual", f"the yes to the plan switched Manual off: {q}, {[(b['type'], b.get('text')) for b in (await v.last())['blocks']]}")
    await v.answer(q, "once")
    await v.done(30)
    check((d / "a.txt").exists(), "the file that was allowed is missing")
    # a night job: the ticks at its start no longer count for what he took back
    c = (await v.post("chat", mode="code", perm="accept", folder=str(d)))["id"]
    await v.post("test_script", chat=c, calls=[{"name": n, "arguments": a} for n, a in (SLOW, ("write_file", {"path": "night.txt", "content": "x"}))])
    await v.post("send", chat=c, text="work", night=["files", "commands"])
    await asyncio.sleep(2)
    await v.post("chat", id=c, perm="plan")
    for _ in range(100):
        if (await v.get(f"chat?id={c}"))["state"] == "done":
            break
        await asyncio.sleep(0.2)
    check(not (d / "night.txt").exists(), "the night job wrote a file although the chat was on Plan")
    return "Manual survives the yes to a plan, and a night job keeps to Plan"


async def test_switched_off(v):
    """A switch counts from the next step of the running answer, and one window does not put back what another one switched."""
    before = (await v.get("state"))["switches"]
    try:
        await scripted(v, "remember it", SLOW, ("remember", {"text": "a note nobody wants", "scope": "global"}), wait=False, folder=str(folder("switched")))
        await v.until(busy, None, 20)
        await v.post("settings", switch={"memory": False})
        await v.done(30)
        check(not any("nobody wants" in m["text"] for m in (await v.get("memory"))["items"]), "a note was saved although memory was switched off")
        await core(v, "S.switches.memory = true")  # like a window that has not heard of it
        await v.post("settings", switch={"rules": False})
        now = (await v.get("state"))["switches"]
        check(now["memory"] is False and now["rules"] is False and not await core(v, "return S.switches.memory"), f"one switch changed another: {now}")
    finally:
        await v.post("settings", switches=before)
    return "a tool that is switched off is not used any more"


async def test_mind_changed(v):
    """The folder while a message waits, a file changed by hand, a persona for a new chat, and the words in the box when going back."""
    a, b, p = folder("first"), folder("second"), v.page
    (b / "own.txt").write_text("one\n", "utf8")
    busy_one = await scripted(v, "keeps the model", SLOW, wait=False, folder=str(a))
    c = (await v.post("chat", mode="code", perm="yolo", folder=str(a)))["id"]
    await v.post("test_script", chat=c, more=1, calls=[{"name": n, "arguments": x} for n, x in (SLOW, ("write_file", {"path": "b.txt", "content": "x"}))])
    await v.post("send", chat=c, text="waits behind it")
    await v.post("chat", id=c, folder=str(b))
    await p.click(f'[data-chat="{c}"]')
    for _ in range(150):  # until the first answer is over: its command looks the same in the window
        if (await v.get(f"chat?id={busy_one}"))["state"] == "done":
            break
        await asyncio.sleep(0.2)
    await v.until(busy, None, 30)
    note = (await v.get(f"test_prompt?chat={c}"))["history"][0]["content"]
    check(str(b) in note and str(a) not in note, f"the model was told the old folder: {note[-200:]}")
    await asyncio.to_thread(v._http, "POST", "edit_file", {"path": str(b / "own.txt"), "text": "two\n"})
    await v.done(30)
    check((b / "b.txt").exists() and "own.txt" in str((await v.get(f"chat?id={c}"))["extra"].get("hand")), "a file changed by hand during the answer was forgotten")
    check(await core(v, "return S.tree?.folder") == str(b), "the sidebar shows the files of another folder")
    await p.fill(".composer textarea", "typed since")
    await p.hover(".mine")
    await p.click(".mine .back")
    await p.click('[data-rewind="chat"]')
    await p.click('.dlg .btn.primary')
    await v.until("() => document.querySelector('.composer textarea').value.includes('waits behind it')", None, 20)
    check("typed since" in await p.input_value(".composer textarea"), "going back threw away the words in the box")
    await p.fill(".composer textarea", "")
    await v.post("skills", do="persona", name="Pirate", text="Talk like a pirate.")
    await v.home("chat")
    await p.press(".composer textarea", "/")
    await p.click('.pop .opt:has-text("Pirate")')
    await p.fill(".composer textarea", "hello")
    await p.click("#send")
    await v.until("async () => { const { S } = await import('/ui/core.js'); return S.view === 'chat' && S.chat?.id; }", None, 20)
    new = await core(v, "return S.chat.id")
    await v.post("stop", chat=new)
    got = (await v.get(f"chat?id={new}"))["extra"].get("persona")  # before it is deleted: a deleted persona leaves its chats
    await v.post("skills", do="persona", name="Pirate", text="")
    check(got == "Pirate", "the persona picked for a new chat was forgotten")
    await v.post("stop", chat=busy_one)
    return "folder, files, words and persona as chosen last"


async def test_back_while_compacting(v):
    """Going back while the summary is being written: a summary of messages that are gone would hide the next ones from the model."""
    from agent import Agent
    from db import DB
    f = OUT / "compact.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.unlink(missing_ok=True)
    db = DB(f)
    db.c.executescript("create table if not exists snaps(chat text); create table if not exists waiting(chat text);")
    c = db.new_chat()["id"]
    for i in range(3):
        db.add_message(c, "user", f"question {i}")
        db.add_message(c, "assistant", f"answer {i}")

    async def summary(*_, **__):
        db.x("delete from messages where chat=? and seq>2", c)  # what going back does
        return {"text": "a summary", "timings": {}}
    slot = types.SimpleNamespace(ctx=16384)
    me = types.SimpleNamespace(db=db, emit=lambda *_: None, models=types.SimpleNamespace(slots={"main": slot}, chat=summary))
    try:
        await Agent.compact(me, c)
    except ValueError:
        pass
    left = db.chat(c)["extra"].get("compact_seq", 0)
    db.c.close()
    check(left <= 2, f"the summary covers messages up to {left}, but the chat ends at 2: the model would not see the next ones")
    return "no summary of messages that are gone"
