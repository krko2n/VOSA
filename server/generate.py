"""Making images, video, music, voice files and 3D models. Always the same 5 steps (Q14): ask which generator, write its inputs, unload the
chat model and run the generator, show the result, load the chat model again."""
import asyncio
import json
import random
import re
import shutil
import time
import uuid
from pathlib import Path

from aiohttp import web

import catalog
import comfy
from agent import slug
from graphs import GENERATORS
from paths import BIN, COMFY
from tools import S, fn

KINDS = {"image": "an image", "edit": "a changed picture", "video": "a video", "music": "music", "voice": "a voice file", "3d": "a 3D model"}
_s = {"type": "string", "maxLength": 1200}
_few = {"type": "string", "maxLength": 200}
_long = {"type": "string", "maxLength": 3000}
_shape = {"enum": ["square", "portrait", "landscape", "wide"]}
INPUTS = {
    "image": ({"prompt": _s, "negative": _few, "shape": _shape}, "prompt: one paragraph in English: subject, setting, composition, light, colours, style, camera or medium. Text that must appear in the "
              "picture goes in double quotes, spelled exactly. negative: what must not appear, a few words. shape: what fits the use."),
    "edit": ({"prompt": _s}, "prompt: in English, what to change and what must stay the same."),
    "video": ({"prompt": _s, "negative": _few, "shape": _shape, "seconds": {"type": "integer", "minimum": 2, "maximum": 10}},
              "prompt: one paragraph in English in the present tense: the scene, then what moves and how, in order, then the camera, then the sound."),
    "music": ({"tags": {"type": "string", "maxLength": 300}, "lyrics": _long, "bpm": {"type": "integer", "minimum": 40, "maximum": 220}, "seconds": {"type": "integer", "minimum": 10, "maximum": 240},
               "language": {"enum": ["en", "cs", "de", "es", "fr", "it", "ja", "unknown"]}, "key": {"enum": [f"{n} {m}" for n in "CDEFGAB" for m in ("major", "minor")]}},
              "tags: genre, mood, instruments and voice, separated by commas. lyrics: with [Verse], [Chorus]; or exactly [Instrumental] when nobody sings."),
    "voice": ({"text": _long, "language": {"enum": ["en", "cs"]}}, "text: exactly the words to speak, nothing else. language: the language of the text."),
    "3d": ({}, ""),
}


WISH = re.compile(r"image|picture|photo|draw|paint|sketch|illustrat|poster|logo|icon|wallpaper|avatar|portrait|video|clip|film|animat|music|song|tune|melody|sound|voice|speak|read .*aloud|\b3d\b|model|"
                  r"obr[a\u00e1]z|fotk|fotogr|nakresl|namaluj|ilustrac|plak[a\u00e1]t|hudb|p[i\u00ed]se?[n\u0148]|zvuk|hlas", re.I)


class Studio:
    def __init__(self, app):
        self.app, self.agent = app, app.agent
        self.comfy = comfy.Comfy()
        self.found = [{"id": k, "kind": g[0], "name": g[1], "model": g[2], "uncensored": g[3], "good": g[4]} for k, g in GENERATORS.items()
                      if g[5] is None or any((COMFY / "ComfyUI/models" / d / g[5]).exists() for d in ("diffusion_models", "checkpoints")) and (k != "music-medium" or comfy.knows("TextEncodeAceMusicFlash"))]
        self.voices = None  # set by voice.py: voice files need no graphics memory

    def options(self, kind):
        if kind == "voice":
            return [{"id": v["id"], "kind": "voice", "name": v["name"], "model": v["model"], "uncensored": False, "good": v["good"]} for v in (self.voices.list() if self.voices else [])
                    if (BIN / v["model"].split()[0].lower()).exists()]
        return [g for g in self.found if g["kind"] == kind]

    def picture(self, chat, msg):
        """The picture to work on: the one attached to this message, else the newest one in this chat."""
        for m in [msg] + list(reversed(self.app.db.messages(chat["id"]))):
            for b in m["blocks"]:
                if b["type"] == "file" and b.get("kind") == "image":
                    return b["path"]
        r = self.app.db.one("select path from library where chat=? and kind in ('image','edit') order by created desc limit 1", chat["id"])
        return r and r["path"]

    async def flow(self, chat, turn, msg, flow):
        await self.make(chat, turn, flow["kind"], msg["text"], msg, small=bool(flow.get("small")), seed=flow.get("seed"))

    async def tool(self, chat, turn, a):
        msg = next(m for m in reversed(self.app.db.messages(chat["id"])) if m["role"] == "user")
        if not WISH.search(msg["text"]) and not getattr(turn, "wished", False):  # small models reach for this tool without being asked
            turn.wished = True
            return "Nothing was made: the user's message does not seem to ask for a picture, video, sound or 3D model. Answer it in words. Only if it clearly asks for one, call this again."
        r = await self.make(chat, turn, a["kind"], a["request"], msg)
        return r or "Nothing was made."

    async def make(self, chat, turn, kind, wish, msg, small=False, seed=None):
        m = self.app.models
        opts = self.options(kind)
        if not opts:
            files = sorted({g[5] for g in GENERATORS.values() if g[0] == kind and g[5]})
            turn.add(type="text", text=f"There is no generator for {KINDS[kind]} on this SSD yet. " + ("VOSA needs `kokoro` (English) or `piper` (Czech) in its `bin` folder for that; SETUP.md says where to get them." if kind == "voice" else
                     f"VOSA needs ComfyUI in `{COMFY}`, with {'this model' if len(files) == 1 else 'one of these models'} in `ComfyUI\\models\\diffusion_models`: {', '.join(f'`{f}`' for f in files)}. Start VOSA again after adding it."))
            return
        pic = self.picture(chat, msg) if kind in ("edit", "3d", "video") else None
        if kind in ("edit", "3d") and not pic:
            turn.add(type="text", text="Attach a picture first: this generator starts from one.")
            return
        if kind == "video" and pic and not any(b.get("kind") == "image" for b in msg["blocks"]):
            pic = None  # a video starts from a picture only when it was attached to this message
        if pic and not Path(pic).is_file():
            turn.add(type="text", text=f"The picture `{Path(pic).name}` is no longer in `{Path(pic).parent}`. Attach it again.")
            return
        ok, why, _ = await self.agent.permit(turn, {"module": "generate", "kind": "create"}, f"Make {KINDS[kind]}?", "", wish[:300])
        if not ok:
            return why
        # 1. ask, before anything is unloaded
        a = await self.agent.question(turn, "yellow", f"Which {'voice' if kind == 'voice' else {'3d': '3D', 'edit': 'photo edit'}.get(kind, kind) + ' model'}?",
                                      "" if kind == "voice" else "While it works, the chat model is unloaded, so the next reply takes longer.",
                                      options=[{"id": o["id"], "label": o["name"], "note": f"{o['model']}: {o['good']}", "tag": "abliterated" if o["uncensored"] else None, "main": i == 0}
                                               for i, o in enumerate(opts)] + [{"id": "cancel", "label": "Cancel"}], look="pick", lend=True)
        g = next((o for o in opts if o["id"] == a), None)
        if not g:
            turn.add(type="note", text="Nothing was made.")
            return
        main = m.slots["main"]
        back = (main.model, main.ctx) if main.model else (chat["model"] if chat["model"] != "auto" else catalog.here(self.app.models.models, "qwen4-35b"), None)
        if back[0] not in m.models:
            back = (next(iter(m.models)), None)
        chat_name = m.models[back[0]]["name"]
        steps = [f"Prompt written for {g['name']}"] + ([] if kind == "voice" else [f"{chat_name} unloaded"]) + \
                [{"image": "Drawing", "edit": "Changing the picture", "video": "Making the video", "music": "Making the music", "voice": "Speaking", "3d": "Building the model"}[kind],
                 "Result in this chat"] + ([] if kind == "voice" else [f"{g['name']} unloaded, {chat_name} loaded again"])
        job = turn.add(type="job", title=f"Making {KINDS[kind]} with {g['name']}", steps=[{"text": s, "state": "todo", "note": ""} for s in steps], progress=None, prompt="")
        at = -1

        def go(note=""):
            nonlocal at
            if at >= 0:
                job["steps"][at].update(state="done", note=note)
            at += 1
            if at < len(job["steps"]):
                job["steps"][at]["state"] = "now"
            job["progress"] = None
            turn.push(job)
        go()
        inputs, last = {}, 0
        seed = random.randrange(2**31) if seed is None else int(seed)
        t0 = time.time()
        try:
            # 2. the chat model writes the inputs for exactly this generator
            props, how = INPUTS[kind]
            if props:
                await m.ensure(back[0], back[1] or self.agent.default_ctx(back[0]))
                back = (back[0], m.slots["main"].ctx)
                ask = {"role": "user", "content": f"Write the inputs for the generator {g['model']} to make this: {wish}\n{how}"
                       + ("\nThe picture that is attached becomes the first frame." if kind == "video" and pic else "")}
                schema = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
                for n in range(2):
                    r = await m.chat("main", self.agent.history(chat, bool(m.models[back[0]]["vision"]), told=False)[-6:] + [ask], temperature=0.4, repeat_penalty=1.08, seed=(seed + n) % 1000, max_tokens=1500,
                                     chat_template_kwargs={"enable_thinking": False}, response_format={"type": "json_schema", "json_schema": {"name": "inputs", "strict": True, "schema": schema}})
                    try:
                        inputs = json.loads(r["text"])
                        break
                    except ValueError:  # it went on without an end
                        inputs = {}
                if not inputs:  # the user's own words are a usable prompt too
                    inputs = {"tags" if kind == "music" else "text" if kind == "voice" else "prompt": wish}
            await self.agent.name_chat(chat)
            folder = Path(await self.agent.folder(chat))
            base = slug(" ".join(wish.split()[:7])) or kind
            stem, n = f"{base}-{g['id']}", 2
            while list(folder.glob(stem + ".*")):
                stem, n = f"{base}-{g['id']}-{n}", n + 1
            await self.app.sandbox.call("write", path=str(folder / f"{stem}.prompt.json"), text=json.dumps({"generator": g["id"], "model": g["model"], "seed": seed, "wish": wish, **inputs},
                                        indent=1, ensure_ascii=False))
            job["prompt"] = "\n".join(f"{k}: {v}" for k, v in inputs.items())
            go(f"{stem}.prompt.json")

            def progress(done, total, node):
                nonlocal last
                if total and (time.time() - last > 0.4 or done == total):
                    last = time.time()
                    job["progress"] = round(100 * done / total)
                    job["steps"][at]["note"] = f"step {done} of {total}"
                    turn.push(job)
            if kind == "voice":
                files = [await self.voices.to_file(g["id"], inputs["text"], folder / f"{stem}.wav")]
            else:
                # 3. swap
                await m.unload("second")
                await m.unload("main")
                used, total = await m.settled(), self.app.hw["vram_real_mb"]
                go(f"{(total - used) / 1024:.1f} GB graphics memory free")
                m.note("loading", "generator", g["id"])
                extra = ["--reserve-vram", str(round(self.app.hw["vram_real_mb"] / 1024 - self.app.hw["vram_mb"] / 1024 + 0.6, 1))] if self.app.hw["limited"] else []
                await self.comfy.start(*extra)
                m.note("loaded", "generator", g["id"])
                if pic:
                    name = f"{uuid.uuid4().hex[:8]}{Path(pic).suffix.lower()}"
                    shutil.copy2(pic, comfy.WORK / "in" / name)
                    inputs["image"] = name
                made = await self.comfy.run(GENERATORS[g["id"]][6](inputs, seed, small, GENERATORS[g["id"]][5]), progress)
                if not made:
                    raise RuntimeError("The generator finished without a file.")
                files = []
                for i, f in enumerate(made):
                    to = folder / f"{stem}{f'-{i + 1}' if i else ''}{f.suffix}"
                    shutil.copyfile(f, to)
                    f.unlink()
                    files.append(to)
            go(f"{time.time() - t0:.0f} s")
            # 4. show
            for f in files:
                turn.add(type="media", kind=kind, path=str(f), name=f.name)
                self.app.db.x("insert into library values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], chat["id"], kind, str(f), wish, json.dumps({"generator": g["id"], "seed": seed}), time.time())
            turn.llm.append({"role": "assistant", "content": f"Made {KINDS[kind]} with {g['name']} ({g['model']}): {', '.join(f.name for f in files)}"})
            turn.meta["made"] = [str(f) for f in files]
            turn.save()
            go(files[0].name)
        except BaseException as e:
            if at < len(job["steps"]):
                job["steps"][at].update(state="failed", note="stopped" if isinstance(e, asyncio.CancelledError) else "failed")
            job["progress"] = None
            turn.push(job)
            raise
        finally:
            # 5. swap back, also after an error or Stop
            if kind != "voice" and at >= 1:
                if self.comfy.proc:
                    await self.comfy.stop()
                    m.note("unloaded", "generator", g["id"])
                    m.freed = time.time()
                back_task = asyncio.create_task(m.ensure(back[0], back[1] or self.agent.default_ctx(back[0])))
                try:
                    await asyncio.shield(back_task)
                except asyncio.CancelledError:
                    pass
        if kind != "voice":
            go()
        self.app.emit("library", {})
        return f"Done. {KINDS[kind]} is shown in the chat: {', '.join(f.name for f in files)}. Do not describe it as if you had seen it."


def install(app):
    st = app.studio = Studio(app)
    app.generators = st.found
    app.agent.flows["gen"] = st.flow
    app.agent.extra_tools["make_media"] = (
        fn("make_media", "Make an image, video, music, voice file or 3D model, or change a picture the user attached. The user picks the generator. Use it only when the user asks for one.",
           {"kind": {"type": "string", "enum": list(KINDS)}, "request": S("what the user wants, complete, in their words")}), lambda chat: chat["mode"] == "chat" and not chat["extra"].get("voice"), st.tool)

    async def close(_):
        await st.comfy.stop()
    app.web.on_cleanup.append(close)

    async def options(req):
        return web.json_response(st.found + st.options("voice"))
    app.web.router.add_get("/api/generators", options)
