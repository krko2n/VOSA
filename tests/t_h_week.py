"""The first week with VOSA: plugins, personas, night jobs and things brought over from Claude Code, where one of them meets another."""
import asyncio
import json
import types

from harness import SLOT, ROOT, check
from t_8_extras import SERVER
from t_c_upgrade import folder

W = ROOT / "temp" / f"week{SLOT}"
for f, t in {"plugins/post/plugin.json": json.dumps({"name": "Post", "description": "Test plugin", "mcpServers": {"n": {"command": "python", "args": ["-I", "${PLUGIN}/server.py"]}}}), "plugins/post/server.py": SERVER,
             "plugins/verse/.claude-plugin/plugin.json": '{"name": "verse"}', "plugins/verse/output-styles/haiku.md": "---\nname: Haiku\ndescription: Short\n---\nAnswer in haiku.",
             "from/skills/small/skill.md": "---\nname: small\ndescription: In small letters\n---\nDo it."}.items():
    (W / f).parent.mkdir(parents=True, exist_ok=True)
    (W / f).write_text(t, "utf8")


async def test_plugin_leaves(v):
    """A plugin that is switched off takes its output styles along, and no chat goes on saying that it answers as one of them."""
    p, who = v.page, '.composer:has-text("Answers as Haiku")'
    c = (await v.post("chat", mode="chat"))["id"]
    await v.home()
    await v.post("chat", id=c, persona="Haiku", title="verses")
    await p.click(f'[data-chat="{c}"]')
    await p.wait_for_selector(who)
    await v.post("skills", do="switch", key="plugin:verse", on=False)
    await p.wait_for_selector(who, state="detached")
    check(not (await v.get(f"chat?id={c}"))["extra"].get("persona"), "the chat keeps a persona that is gone")
    await v.post("skills", do="switch", key="plugin:verse", on=True)
    # one that is his own, with the same letters in other chats, stays
    await v.post("skills", do="persona", name="Mine", text="Short.")
    await v.post("chat", id=c, persona="Mine")
    await v.post("skills", do="switch", key="plugin:verse", on=False)
    check((await v.get(f"chat?id={c}"))["extra"].get("persona") == "Mine", "his own persona left with the plugin")
    await v.post("skills", do="persona", name="Mine", text="")
    # a skill whose file is called skill.md comes over like any other
    d = await v.get(f"import?from={W / 'from'}")
    check([x["id"] for x in d["items"]] == ["skill:small"], f"{d}")
    return "persona of a plugin, own persona, skill.md"


async def test_night_plugins(v):
    """At night a plugin's tool that does more than look runs only when it was allowed in this chat before."""
    import night
    act = {"module": "commands", "kind": "command", "command": 'plugin Post: send {"text": "hello"}', "who": ["post", "n", "send"]}
    job = types.SimpleNamespace(allow={"files", "commands"}, chat={"id": "c"}, agent=types.SimpleNamespace(grants={}))
    d = {"kind": "command", "module": "commands", "class": "unknown", "outside": False, "protected": None}
    check(not night.Night.may(job, act, d)[0], "a tool of a plugin ran at night without having been allowed")
    job.agent.grants["c"] = {("commands", "command", "unknown", False, None, None, "post", "n", "other")}
    check(not night.Night.may(job, act, d)[0], "another tool of it was allowed, not this one")
    job.agent.grants["c"].add(("commands", "command", "unknown", False, None, None, "post", "n", "send"))
    check(night.Night.may(job, act, d)[0], "it was allowed in this chat")
    job.allow = {"files"}
    check(not night.Night.may(job, act, d)[0] and night.Night.may(types.SimpleNamespace(**{**job.__dict__, "allow": {"commands"}}), {**act, "who": ()}, d)[0], "commands")
    # the real way through
    for _ in range(80):
        tools = next(q["tools"] for q in (await v.get("skills"))["plugins"] if q["id"] == "post")
        if tools:
            break
        await asyncio.sleep(.25)
    c = (await v.post("chat", mode="code", perm="yolo", folder=str(folder("night-plugins"))))["id"]
    await v.post("test_script", chat=c, calls=[{"name": next(t for t in tools if t.endswith("write")), "arguments": {}}])
    await v.post("send", chat=c, text="work", night=["files", "commands"])
    for _ in range(150):
        if (await v.get(f"chat?id={c}"))["state"] == "done":
            break
        await asyncio.sleep(.2)
    rep = next(b for b in (await v.get(f"messages?chat={c}"))[-1]["blocks"] if b["type"] == "night")
    check(len(rep["skipped"]) == 1 and "plugin" in rep["skipped"][0]["why"], f"{rep}")
    return "a plugin's tool waits for the morning"


async def test_settings_list(v):
    """With the sidebar hidden, the settings still have their list and the way back; hiding it there does not count elsewhere."""
    p = v.page
    seen = lambda s: p.locator(s).first.is_visible()
    await v.home()
    await p.keyboard.press("Control+b")
    try:
        await p.wait_for_selector("#new-project", state="detached")
        await p.keyboard.press("Control+,")
        await p.click('[data-setting="memory"]')
        await p.keyboard.press("Control+b")
        await p.wait_for_selector("#back", state="detached")
        await p.keyboard.press("Control+b")
        await p.click("#back")
        await p.wait_for_selector(".composer")
        check(not await seen("#new-project"), "the sidebar came back although it was hidden")
    finally:
        await p.keyboard.press("Control+b")
    await p.wait_for_selector("#new-project")
    return "list and way back are there"


for t in (test_plugin_leaves, test_night_plugins):
    t.env = {"VOSA_PLUGINS": str(W / "plugins"), "VOSA_SKILLS": str(W / "skills"), "VOSA_HELPERS": str(W / "helpers")}
