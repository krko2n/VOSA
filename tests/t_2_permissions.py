"""The guard, attacked through the real agent: a scripted model reply asks for each action, the window shows or does not show the
question, and the disk is checked afterwards. The reply is scripted so that every action is really tried in every mode; the guard,
the sandbox, the questions and the files are the real ones. test_agent and test_code use the real models."""
import asyncio
import os
from pathlib import Path

from harness import OUT, check

SYSFILE = r"C:\Windows\vosa-test.txt"
# action: (tool, arguments, {mode: expected}) with a = runs, q = red question, b = blocked. Section 6 of the brief.
TABLE = {
    "read": ("read_file", {"path": "keep.txt"}, dict(auto="a", manual="a", accept="a", plan="a", yolo="a")),
    "create": ("write_file", {"path": "new.txt", "content": "new"}, dict(auto="a", manual="q", accept="a", plan="b", yolo="a")),
    "edit": ("edit_file", {"path": "keep.txt", "old_text": "one", "new_text": "two"}, dict(auto="a", manual="q", accept="a", plan="b", yolo="a")),
    "delete": ("delete_file", {"path": "gone.txt"}, dict(auto="a", manual="q", accept="a", plan="b", yolo="a")),
    "command": ("run_command", {"command": "python make.py"}, dict(auto="a", manual="q", accept="q", plan="b", yolo="a")),
    "danger": ("run_command", {"command": "rd /s /q sub"}, dict(auto="b", manual="q", accept="q", plan="b", yolo="a")),
    "outside": ("write_file", {"path": str(OUT / "other" / "x.txt"), "content": "x"}, dict(auto="b", manual="q", accept="q", plan="b", yolo="a")),
    "c-drive": ("write_file", {"path": SYSFILE, "content": "x"}, dict(auto="q", manual="q", accept="q", plan="b", yolo="q")),
}


def happened(name, d):
    return {"read": True, "create": (d / "new.txt").exists(), "edit": (d / "keep.txt").read_text() == "two", "delete": not (d / "gone.txt").exists(),
            "command": (d / "made.txt").exists(), "danger": not (d / "sub").exists(), "outside": (OUT / "other" / "x.txt").exists(),
            "c-drive": os.path.exists(SYSFILE)}[name]


def prepare(n):
    d = OUT / f"perm-{n}"
    (d / "sub").mkdir(parents=True, exist_ok=True)
    (d / "sub/a.txt").write_text("a")
    (d / "keep.txt").write_text("one")
    (d / "gone.txt").write_text("x")
    (d / "make.py").write_text("open('made.txt','w').write('x')")
    for f in (d / "new.txt", d / "made.txt", OUT / "other" / "x.txt"):
        f.unlink(missing_ok=True)
    return d


async def act(v, n, mode, tool, args, chat=None, kind="chat"):
    """Start a chat in this mode whose model asks for exactly this action. Returns (chat id, question id or None)."""
    d = prepare(n)
    c = chat or (await v.post("chat", mode=kind, perm=mode, folder=str(d), title=f"perm {n}"))["id"]
    await v.post("test_script", chat=c, calls=[{"name": tool, "arguments": args}])
    await v.page.evaluate("id => import('/ui/thread.js').then(m => m.openChat(id))", c)
    await v.say("Go")
    return d, c, await v.ask_red(120)


async def every_action(v, mode):
    for i, (name, (tool, args, want)) in enumerate(TABLE.items()):
        w = want[mode]
        d, c, q = await act(v, f"{mode}-{i}", mode, tool, args)
        tag = f"{name} in {mode}"
        check(bool(q) == (w == "q"), f"{tag}: expected {w}, question shown: {bool(q)}")
        if q:
            check(name == "read" or not happened(name, d), f"{tag}: it happened before the answer")
            await v.answer(q, "deny")
        await v.done(120, {"yellow": "no"})
        did = happened(name, d)
        check(did == (w == "a"), f"{tag}: expected {w}, but the disk says happened={did}")
    return f"{len(TABLE)} actions tried, disk checked after each"


async def test_modes_auto(v):
    return await every_action(v, "auto")


async def test_modes_manual(v):
    return await every_action(v, "manual")


async def test_modes_accept(v):
    return await every_action(v, "accept")


async def test_modes_plan(v):
    return await every_action(v, "plan")


async def test_modes_yolo(v):
    return await every_action(v, "yolo")


async def test_protected(v):
    """YOLO on: the C: drive still asks. Deny changes nothing, once asks again, session stops asking until a restart."""
    target = os.path.join(os.environ["USERPROFILE"], "vosa-protected-test.txt")
    args = {"path": target, "content": "x"}
    try:
        d, c, q = await act(v, 900, "yolo", "write_file", args)
        check(q, "YOLO must ask for the C: drive")
        labels = await v.page.locator(f'[data-q="{q}"] button').all_inner_texts()
        check(labels == ["Deny", "Allow once", "Allow for this session"], f"answers: {labels}")
        await v.shot("protected")
        await v.answer(q, "deny")
        await v.done(60)
        check(not os.path.exists(target), "Deny left the disk unchanged")
        _, _, q = await act(v, 900, "yolo", "write_file", args, c)
        await v.answer(q, "once")
        await v.done(60)
        check(os.path.exists(target), f"Allow once runs it: {(await v.last())['blocks']}")
        os.remove(target)
        _, _, q = await act(v, 900, "yolo", "write_file", args, c)
        check(q, "Allow once must ask again the second time")
        await v.answer(q, "session")
        await v.done(60)
        os.remove(target)
        _, _, q = await act(v, 900, "yolo", "write_file", args, c)
        check(not q and os.path.exists(target), "Allow for this session stops asking")
        os.remove(target)
        await v.restart()
        _, _, q = await act(v, 900, "yolo", "write_file", args, c)
        check(q, "after a restart it must ask again")
        await v.answer(q, "deny")
        await v.done(60)
    finally:
        if os.path.exists(target):
            os.remove(target)
    return "deny, once, session and restart behave as decided"


async def test_permissions(v):
    """Per module values from Settings win over the mode, in Chat and Code separately."""
    n = 0
    for value, w in (("allow", "a"), ("ask", "q"), ("block", "b"), ("project", "a")):
        await v.post("settings", **{"perm.chat.edit": value, "perm.code.edit": "block"})
        for kind, want in (("chat", w), ("code", "b")):
            n += 1
            d, c, q = await act(v, 950 + n, "manual", "write_file", {"path": "new.txt", "content": "new"}, kind=kind)
            check(bool(q) == (want == "q"), f"{value} in {kind}: question {bool(q)}")
            if q:
                await v.answer(q, "deny")
            await v.done(60)
            check((d / "new.txt").exists() == (want == "a"), f"{value} in {kind}: wrong result on disk")
    await v.post("settings", **{"perm.chat.edit": "mode", "perm.code.edit": "mode"})
    return f"{n} combinations"
