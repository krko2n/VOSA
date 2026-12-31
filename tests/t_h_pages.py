"""The pages around the chat, used in a hurry: double clicks, empty fields, notes, projects and settings with odd values."""
import json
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
