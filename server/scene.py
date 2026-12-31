"""3D scenes: the model writes a script, Blender builds and photographs it without a window, the model looks at the picture and improves it."""
import json
import re
from pathlib import Path

import agent as agentmod
from paths import BIN
from tools import S, fn

BLENDER = BIN / "blender" / "blender.exe"
WISH = re.compile(r"\b3d\b|blender|\b(sc[e\u00e9]n[aeuy]?|scene)\b.*\b(build|make|model|postav|vytvo)|\b(build|make|model|postav|vytvo)\w*\b.*\b(sc[e\u00e9]n[aeuy]?|scene)\b", re.I | re.S)
MOST = 8
RULES = """
3D scenes: build_scene runs a complete Blender Python script in an empty scene and shows you the picture. Metres, Z is up, the ground is at 0, things stand on it.
Ready words: box(name, (x, y, z), at, color, turn, bevel), cyl(name, radius, height, at, color, turn), cone(...), ball(name, radius, at, color), ring(name, radius, thick, at, color, turn), text(name, words, size, at, color, turn), ground(color), sky(color), lamp(at, power), camera(at, look).
at is the middle of the object, turn is in degrees, colours are "#2aa198"; rough=, metal=, glow= are optional. A wheel is cyl(..., turn=(90, 0, 0)). bpy and math are there for everything else.
Build it from many named parts with real proportions, small bevels and 4 to 6 matching colours. Then look at the picture, name what is wrong or missing, and send the whole improved script. Finish when it looks right."""
TOOL = fn("build_scene", "Build a 3D scene with a Blender Python script and see its picture. Send the whole script each time.",
          {"name": S("short file name, for example taco-truck"), "script": S("the complete Python script")})


class Scenes:
    def __init__(self, app):
        self.app, self.agent = app, app.agent

    def on(self, chat):
        return BLENDER.exists() and bool(chat["extra"].get("scene")) and not chat["extra"].get("voice")

    async def notice(self, chat, turn, msg):
        """The tool and its rules come into a chat only when 3D is wanted there, so that other chats stay short."""
        if not BLENDER.exists() and msg["text"].startswith("Build a 3D scene"):  # the button on the home page
            turn.add(type="note", text="Blender is not installed, so no 3D scene can be built and the answer is only words. It belongs into the folder bin\\blender; SETUP.md says where to get it.")
        if not chat["extra"].get("scene") and BLENDER.exists() and WISH.search(msg["text"]) and not any(b["type"] == "flow" for b in msg["blocks"]):
            chat["extra"] = {**chat["extra"], "scene": True}
            self.app.db.set_chat(chat["id"], extra={**(self.app.db.chat(chat["id"]) or chat)["extra"], "scene": True})  # hearing an attached film may have taken minutes, and another persona was picked meanwhile

    async def tool(self, chat, turn, a):
        name = re.sub(r"[^\w-]+", "-", a["name"]).strip("-")[:50] or "scene"
        folder = await self.agent.folder(chat)
        ok, why, _ = await self.agent.permit(turn, {"module": "commands", "kind": "command", "command": f"python {name}.py"}, "Build this scene in Blender?", "The script runs with low rights and can write only in the working folder.", a["script"][:3000])
        if not ok:
            return why
        n = turn.scenes = getattr(turn, "scenes", 0) + 1
        b = next((b for b in turn.blocks if b["type"] == "scene" and b["name"] == name), None) or turn.add(type="scene", name=name, path="", state="running", version=0, note="")
        b.update(state="running", note="Blender is building it")
        turn.push(b)
        w = await self.app.sandbox.call("write", path=f"{folder}\\{name}.py", text=a["script"])
        if not w["ok"]:
            return "Error: " + w["error"]
        was = self.agent.pulse.phase(chat["id"], "command", name="Blender")
        r = await self.app.sandbox.call("command", cmd=f'"{BLENDER}" --background --factory-startup --python "{Path(__file__).with_name("blender_run.py")}" -- "{folder}\\{name}.py" "{folder}" "{name}"', cwd=folder, timeout=600)
        if was:
            self.agent.pulse.phase(chat["id"], was[0], **was[1])
        m = re.search(r"^VOSA-SCENE (.*)$", r.get("out") or "", re.M)
        d = json.loads(m[1]) if m else {"ok": False, "error": "Blender stopped before the end" + (" (10 minutes)" if r.get("timeout") else ""), "line": None}
        if not d["ok"]:
            b.update(state="done" if b["version"] else "failed", note=f"Version {n} had a mistake")
            turn.push(b)
            return f"The scene was not built. {d['error']}" + (f"\nLine {d['line']}: {d.get('code', '')}" if d.get("line") else "") + "\nCorrect it and send the whole script again."
        b.update(state="done", version=b["version"] + 1, path=f"{folder}\\{name}.png", view=f"{folder}\\{name}.view.glb", blend=f"{folder}\\{name}.blend", note=f"{d['objects']} parts")
        turn.push(b)
        sees = bool(self.app.models.models.get(turn.meta.get("model"), {}).get("vision"))
        if sees:
            turn.pictures.append((f"Picture of {name}, version {b['version']}. Compare it with the request: what is wrong, missing, floating or out of proportion?", agentmod.as_jpeg(f"{folder}\\{name}.png")))
        return (f"Built: {d['objects']} parts, {' x '.join(str(x) for x in d['size'])} m" + (f", added for you: {', '.join(d['added'])}" if d["added"] else "") + (f". Something lies {-d['low']} m under the ground" if d["low"] < -.05 else "") +
                f". Files: {name}.blend, {name}.glb, {name}.png." + (" The picture follows." if sees else " This model cannot see the picture; check sizes and places by calculation.") +
                ("" if n < MOST else f" This was attempt {n}: finish now with a short summary."))


def install(app):
    s = app.scenes = Scenes(app)
    app.agent.extra_tools["build_scene"] = (TOOL, s.on, s.tool)
    app.agent.before_answer.append(s.notice)
    app.agent.prompt_parts.append(lambda chat: RULES if s.on(chat) else "")
