"""The pages around the chat, used in a hurry: double clicks, empty fields, notes, projects and settings with odd values."""
import sqlite3

from harness import DATA, check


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
    check(names[:3] == ["permissions", "memory", "general"] and names[-1] == "skills", f"always in the same order: {names}")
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
