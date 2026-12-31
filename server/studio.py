"""Video studio: a storyboard of short shots, each with one camera move, made one after the other and joined to one film.
The chat model writes all prompts first, then the video engine starts once for all shots. The words of the camera moves are those that the maker of LTX documents; the others are marked as an experiment."""
import asyncio
import json
import math
import os
import random
import re
import shutil
import time
import uuid
from pathlib import Path

from aiohttp import web

import catalog
import comfy
from agent import as_jpeg, slug
from graphs import GENERATORS
from models import LoadError
from night import Awake
from paths import OUTPUT

FAKE = os.environ.get("VOSA_FAKE_VIDEO")  # self-tests: small drawn clips instead of the real engine
SCHEMA = "create table if not exists films(id text primary key, name text, data text, created real, updated real)"
# id: (name, what it does, words for the prompt, where it ends, documented by the maker, seconds it needs at least)
MOVES = {
    "still": ("Still", "The camera does not move", "Static frame, the camera does not move at all", "the framing stays exactly the same", 1, 2),
    "in": ("Push in", "Slowly closer to the subject", "The camera slowly pushes in on the subject", "the subject fills most of the frame", 1, 4),
    "out": ("Pull back", "Away from the subject", "The camera slowly pulls back from the subject", "the whole surroundings are visible around the subject", 1, 4),
    "pan": ("Pan", "Turns across the scene", "The camera pans across the scene from left to right", "the right side of the scene is in the middle of the frame", 1, 4),
    "orbit": ("Orbit", "Circles around the subject", "The camera circles around the subject", "the subject is seen from the other side", 1, 5),
    "follow": ("Follow", "Moves along behind the subject", "The camera follows the subject from behind", "the subject is still in the middle of the frame, further on its way", 1, 4),
    "track": ("Track", "Moves along beside the subject", "The camera tracks the subject from the side at the same speed", "the subject is still in profile, in front of a new background", 1, 4),
    "tilt": ("Tilt up", "Looks from bottom to top", "The camera tilts upward", "the top of the subject and the sky are in the frame", 1, 4),
    "top": ("From above", "Looks straight down", "Overhead view, the camera looks straight down", "the scene is still seen from directly above", 1, 2),
    "hand": ("Handheld", "Slightly shaky, like a phone", "Handheld movement with small natural shakes", "the subject is still in the frame", 1, 2),
    "shoulder": ("Over the shoulder", "Behind one person, looking at another", "Over-the-shoulder view", "the person in front stays at the edge of the frame, the other one is in focus", 1, 2),
    "crane": ("Crane up", "Rises high above the scene", "The camera rises straight up like on a crane, looking down", "the scene is small and seen from high above", 0, 5),
    "crash": ("Crash zoom", "Very fast zoom, for a surprise", "The camera makes a sudden very fast zoom in on the subject", "the face or main detail fills the frame", 0, 2),
    "vertigo": ("Dolly zoom", "The background stretches away", "Dolly zoom: the subject stays the same size while the background stretches away behind it", "the subject has the same size, the background looks much further away", 0, 4),
    "drone": ("Drone flight", "Flies fast through the scene", "The camera flies forward through the scene like a fast FPV drone", "the camera has passed the subject and shows what lies behind it", 0, 5),
}
SIZE = {"wide": (1280, 704), "portrait": (704, 1280), "square": (960, 960)}
HOW = ("You write the prompt for one shot of a film for the video generator LTX 2.5. One flowing paragraph in English, present tense, 4 to 7 sentences, in exactly this order: the shot size; the place and its light; "
       "what happens, step by step, with a verb in each sentence and where in the frame it happens; the people, with age, hair and clothes (the same words in every shot where they appear again); the camera; the sound. "
       "Only one camera move. No cuts, no list, no words like 'beautiful' or 'cinematic'.")


class Films:
    def __init__(self, app):
        self.app, self.db, self.busy = app, app.db, None  # busy: (film id, task)
        self.db.x(SCHEMA)
        for f in self.all():  # VOSA was closed in the middle of it
            if any(s["state"] in ("waits", "writing", "making") for s in f["shots"]):
                for s in f["shots"]:
                    if s["state"] in ("waits", "writing", "making"):
                        s.update(state="done" if s.get("clip") else "", note="")
                self.keep(f, tell=False)  # no window is there yet

    # ---------- storage ----------
    def all(self):
        return [{**json.loads(r["data"]), "id": r["id"], "name": r["name"]} for r in self.db.q("select * from films order by updated desc")]

    def film(self, fid):
        r = self.db.one("select * from films where id=?", fid)
        if not r:
            raise ValueError("This film does not exist any more.")
        return {**json.loads(r["data"]), "id": r["id"], "name": r["name"]}

    def keep(self, f, tell=True):
        now = time.time()
        self.db.x("insert into films values(?,?,?,?,?) on conflict(id) do update set name=excluded.name, data=excluded.data, updated=excluded.updated", f["id"], f["name"],
                  json.dumps({k: v for k, v in f.items() if k not in ("id", "name")}), now, now)
        if tell:
            self.app.emit("film", f)

    def folder(self, f):
        if not f.get("folder"):
            base, n = slug(f["name"]) or "film", 2
            p = OUTPUT / "films" / base
            while p.exists():
                p, n = OUTPUT / "films" / f"{base}-{n}", n + 1
            now = self.film(f["id"])  # kept at once, so that all shots of a film land in one folder
            f["folder"] = now["folder"] = str(p)
            self.keep(now, tell=False)
        Path(f["folder"]).mkdir(parents=True, exist_ok=True)
        return Path(f["folder"])

    def new(self, name="My film"):
        f = {"id": uuid.uuid4().hex[:10], "name": name, "shape": "wide", "gen": next(iter(self.gens()), None), "style": "", "chain": False, "soft": True, "film": None, "shots": [self.shot()]}
        self.keep(f)
        return f

    @staticmethod
    def shot():
        return {"id": uuid.uuid4().hex[:8], "what": "", "move": "in", "seconds": 5, "picture": None, "prompt": "", "own": False, "clip": None, "state": "", "note": ""}

    def gens(self):
        return [g["id"] for g in self.app.studio.found if g["kind"] == "video"]

    def change(self, d):
        """What the window may change; a shot whose content changed keeps its old clip, but says so."""
        f = self.film(d["id"])
        for k in ("name", "shape", "gen", "style", "chain", "soft"):
            if k in d:
                f[k] = d[k]
        if "small" in d and os.environ.get("VOSA_TEST"):
            f["small"] = bool(d["small"])
        if f["shape"] not in SIZE:
            raise ValueError("This shape does not exist.")
        if f["gen"] not in (gens := self.gens()):  # none installed yet, or that one was deleted: what was written is kept all the same
            f["gen"] = next(iter(gens), None)
        if "shots" in d:
            old = {s["id"]: s for s in f["shots"]}
            f["shots"] = []
            for n in d["shots"][:40]:
                s = {**self.shot(), **old.get(n.get("id"), {})}
                if re.fullmatch(r"[0-9a-f]{6,12}", str(n.get("id"))):  # the window names its new shots itself
                    s["id"] = n["id"]
                was = [s[k] for k in ("what", "move", "seconds", "picture")]
                s.update({k: n[k] for k in ("what", "move", "seconds", "picture") if k in n})
                if s["move"] not in MOVES:
                    raise ValueError("This camera move does not exist.")
                if s["picture"]:
                    self.app.visible(s["picture"])
                s["seconds"] = max(2, min(int(s["seconds"]), 10))
                if n.get("own"):
                    s.update(prompt=n["prompt"], own=True)
                elif "own" in n:
                    s.update(own=False)
                if was != [s[k] for k in ("what", "move", "seconds", "picture")] and not s["own"]:
                    s["prompt"] = ""
                f["shots"].append(s)
        self.keep(f, tell=False)
        return f

    # ---------- making ----------
    def start(self, fid, ids):
        if self.busy and not self.busy[1].done():
            raise ValueError("The studio is still working on a film.")
        f = self.film(fid)
        if f["gen"] not in self.gens():
            raise ValueError("There is no video model on this SSD, so no shot can be made. SETUP.md says how to add ComfyUI and one.")
        todo = [s["id"] for s in f["shots"] if s["id"] in ids and (s["what"].strip() or s["prompt"].strip())]
        if not todo:
            raise ValueError("Write first what happens in the shot.")
        t = asyncio.create_task(self.run(fid, todo))
        self.busy = (fid, t)
        self.app.agent.tasks["film:" + fid] = t  # an update at night waits for it
        t.add_done_callback(lambda _: self.app.agent.tasks.pop("film:" + fid, None))

    def set(self, fid, sid, **more):
        """The window may have changed the film meanwhile, so it is read again each time."""
        f = self.film(fid)
        s = next((s for s in f["shots"] if s["id"] == sid), None)
        if s:
            s.update(more)
            self.keep(f)
        return f, s

    async def run(self, fid, todo):
        m, awake = self.app.models, Awake()
        for sid in todo:
            self.set(fid, sid, state="waits", note="")
        back = None
        try:
            async with self.app.agent.gpu:
                main = m.slots["main"]
                back = (main.model, main.ctx) if main.model else None
                try:
                    for sid in todo:  # all words first, so that the big models change places only once
                        f, s = self.set(fid, sid, state="writing")
                        if s and not s["prompt"]:
                            self.set(fid, sid, prompt=await self.write(f, s))
                        self.set(fid, sid, state="waits")
                    if not FAKE:
                        await m.unload("second")
                        await m.unload("main")
                        await m.settled()
                        hw = self.app.hw
                        extra = ["--reserve-vram", str(round(hw["vram_real_mb"] / 1024 - hw["vram_mb"] / 1024 + 0.6, 1))] if hw["limited"] else []
                    for sid in todo:
                        f, s = self.set(fid, sid, state="making", note="")
                        if not s:
                            continue
                        t0 = time.time()
                        try:
                            if not FAKE:
                                await self.app.studio.comfy.start(*extra)  # for each shot: when it broke down at one, the others are still made
                            clip = await self.make(f, s)
                            self.set(fid, sid, state="done", clip=str(clip), note=f"{time.time() - t0:.0f} s", film_old=True)
                            self.app.db.x("insert into library values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], "", "video", str(clip), s["what"], json.dumps({"generator": f["gen"], "film": f["name"]}), time.time())
                        except (RuntimeError, OSError, ValueError) as e:
                            self.set(fid, sid, state="failed", note=brief(e))
                            if not FAKE and not self.app.studio.comfy.proc:
                                raise
                finally:  # before a chat that waits gets the model: it needs the memory of the generator
                    if not FAKE:
                        await self.app.studio.comfy.stop()
                        m.freed = time.time()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print("studio:", type(e).__name__, e, flush=True)
            for sid in todo:
                f, s = self.set(fid, sid)
                if s and s["state"] in ("waits", "writing", "making"):
                    self.set(fid, sid, state="failed", note=brief(e))
        finally:
            awake.close()
            f = self.film(fid)
            for s in f["shots"]:
                if s["state"] in ("waits", "writing", "making"):
                    s.update(state="done" if s["clip"] else "", note="stopped")
            self.keep(f)
            self.app.emit("library", {})
            if back and not FAKE:
                self.after = asyncio.create_task(self.again(*back))

    async def again(self, mid, ctx):
        """The chat model comes back by itself, unless a chat that waited has loaded its own meanwhile: that one would lose its model in the middle of the answer."""
        m = self.app.models
        async with self.app.agent.gpu:
            if not m.slots["main"].model and mid in m.models:
                try:
                    await m.ensure(mid, ctx)
                except (RuntimeError, LoadError, OSError) as e:  # the next message loads it and says what is wrong
                    print("studio:", e, flush=True)

    async def write(self, f, s):
        """The prompt for one shot. The camera words stand in it exactly, whatever the chat model does."""
        name, _, words, end, _, _ = MOVES[s["move"]]
        i = f["shots"].index(next(x for x in f["shots"] if x["id"] == s["id"]))
        if FAKE:
            text = s["what"].strip()
        else:
            m = self.app.models
            mid = m.slots["main"].model or (mid if (mid := catalog.here(m.models, "qwen4-35b")) in m.models else next(iter(m.models)))
            await m.ensure(mid, m.slots["main"].ctx or self.app.agent.default_ctx(mid))
            story = "\n".join(f"Shot {n + 1}{' (this one)' if n == i else ''}: {x['what']}" for n, x in enumerate(f["shots"]) if x["what"].strip())
            before = f["shots"][i - 1]["prompt"] if i else ""
            ask = (f"{HOW}\n\nThe film: {f['name']}\n{story}\n" + (f"Style of the whole film: {f['style']}\n" if f["style"].strip() else "") + (f"The prompt of the shot before, for the same people and light:\n{before}\n" if before else "") +
                   ("The attached picture is the first frame. Do not describe again how it looks; describe what moves from there on.\n" if s["picture"] else "") +
                   f"\nWrite the prompt for shot {i + 1}, {s['seconds']} seconds long. The camera sentence is exactly: \"{words}; when the move ends, {end}.\" Only the paragraph, nothing else.")
            see = [{"type": "text", "text": ask}, {"type": "image_url", "image_url": {"url": as_jpeg(s["picture"])}}] if s["picture"] and m.models[mid]["vision"] else ask
            r = await m.chat("main", [{"role": "user", "content": see}], temperature=0.5, max_tokens=700, chat_template_kwargs={"enable_thinking": False})
            text = " ".join(r["text"].split("</think>")[-1].split()).strip('" ') or s["what"].strip()
        if words.lower() not in text.lower():
            text = text.rstrip(". ") + f". {words}; when the move ends, {end}."
        if f["style"].strip() and FAKE:
            text += " " + f["style"].strip()
        return text

    async def make(self, f, s):
        folder, i = self.folder(f), [x["id"] for x in f["shots"]].index(s["id"])
        picture = s["picture"]
        if not picture and f["chain"] and i and f["shots"][i - 1].get("clip"):  # it goes on where the shot before ended
            picture = str(folder / f".last-{f['shots'][i - 1]['id']}.png")
            await asyncio.to_thread(last_picture, f["shots"][i - 1]["clip"], picture)
        n = 1
        while (to := folder / f"shot-{s['id']}-{n}.mp4").exists():
            n += 1
        if FAKE:
            await asyncio.to_thread(draw, to, s["seconds"], f["shape"], i, picture)
            return to
        p = {"prompt": s["prompt"], "shape": {"wide": "landscape"}.get(f["shape"], f["shape"]), "seconds": s["seconds"]}
        if picture:
            p["image"] = f"{uuid.uuid4().hex[:8]}{Path(picture).suffix.lower()}"
            shutil.copy2(picture, comfy.WORK / "in" / p["image"])
        last = 0

        def progress(done, total, node):
            nonlocal last
            if total and time.time() - last > 0.7:
                last = time.time()
                self.app.emit("film_step", {"film": f["id"], "shot": s["id"], "part": round(100 * done / total), "note": f"step {done} of {total}"})
        g = GENERATORS[f["gen"]]
        made = await self.app.studio.comfy.run(g[6](p, random.randrange(2**31), bool(f.get("small")), g[5]), progress)
        if not made:
            raise RuntimeError("The video engine finished without a clip.")
        shutil.copyfile(made[0], to)
        made[0].unlink()
        return to

    async def join(self, fid):
        f = self.film(fid)
        clips = [s["clip"] for s in f["shots"] if s.get("clip") and Path(s["clip"]).exists()]
        if len(clips) < 2:
            raise ValueError("Make at least two shots first.")
        folder, n = self.folder(f), 1
        while (to := folder / f"{slug(f['name']) or 'film'}{f'-{n}' if n > 1 else ''}.mp4").exists():
            n += 1
        long = await asyncio.to_thread(join, clips, str(to), 0.4 if f["soft"] else 0.0)
        f = self.film(fid)
        f.update(film=str(to), film_seconds=round(long, 1))
        for s in f["shots"]:
            s.pop("film_old", None)
        self.keep(f)
        self.app.db.x("insert into library values(?,?,?,?,?,?,?)", uuid.uuid4().hex[:12], "", "video", str(to), f["name"], json.dumps({"generator": f["gen"], "film": f["name"]}), time.time())
        self.app.emit("library", {})
        return f

    # ---------- from the window ----------
    async def get(self, req):
        return web.json_response({"films": self.all(), "busy": self.busy[0] if self.busy and not self.busy[1].done() else None,
                                  "moves": [{"id": k, "name": v[0], "good": v[1], "sure": bool(v[4]), "least": v[5]} for k, v in MOVES.items()],
                                  "gens": [g for g in self.app.studio.found if g["kind"] == "video"]})

    async def post(self, req):
        d = await req.json()
        do = d["do"]
        if do == "new":
            return web.json_response(self.new((d.get("name") or "My film").strip()[:80]))
        if do == "save":
            return web.json_response(self.change(d["film"]))
        if do == "make":
            self.start(d["id"], d["shots"])
        elif do == "stop":
            if self.busy:
                self.busy[1].cancel()
        elif do == "join":
            return web.json_response(await self.join(d["id"]))
        elif do == "delete":  # only the storyboard; the clips stay in their folder and in the Library
            if self.busy and self.busy[0] == d["id"] and not self.busy[1].done():
                raise ValueError("Stop the work on this film first.")
            self.db.x("delete from films where id=?", d["id"])
        return web.json_response({"ok": True})


def brief(e):
    """An error for the line of a shot. The last lines of a log hold the reason, not the first."""
    t = str(e) or type(e).__name__
    return t if len(t) <= 300 else t.split("\n", 1)[0][:100] + " ... " + t[-190:].split("\n", 1)[-1].strip()


# ---------- clips ----------
def last_picture(clip, to):
    import av
    with av.open(clip) as c:
        frame = None
        for frame in c.decode(video=0):
            pass
    frame.to_image().save(to)


def sound(clip, rate, seconds):
    """The sound of a clip as stereo, exactly as long as its picture; silence when it has none."""
    import av
    import numpy as np
    parts, want = [], round(seconds * rate)
    with av.open(clip) as c:
        if c.streams.audio:
            r = av.AudioResampler(format="fltp", layout="stereo", rate=rate)
            for x in c.decode(audio=0):
                parts += [y.to_ndarray() for y in r.resample(x)]
            parts += [y.to_ndarray() for y in r.resample(None)]
    a = np.concatenate(parts, axis=1)[:, :want] if parts else np.zeros((2, 0), np.float32)
    return np.pad(a, ((0, 0), (0, want - a.shape[1]))).astype(np.float32)


def fit(fr, w, h):
    """One picture in the size of the film. A clip from before the shape was changed gets black edges; stretched, its people would be too thin."""
    import numpy as np
    k = min(w / fr.width, h / fr.height)
    a, b = min(w, round(fr.width * k)), min(h, round(fr.height * k))
    if w - a < 4 and h - b < 4:
        return fr.to_ndarray(format="rgb24", width=w, height=h)
    out = np.zeros((h, w, 3), np.uint8)
    x, y = (w - a) // 2, (h - b) // 2
    out[y:y + b, x:x + a] = fr.to_ndarray(format="rgb24", width=a, height=b)
    return out


def join(clips, to, soft):
    """One film from many clips, with hard cuts or a short soft change. Returns its length in seconds."""
    import av
    import numpy as np
    rate = 48000
    with av.open(clips[0]) as c:
        v0 = c.streams.video[0]
        w, h, fps = v0.width, v0.height, v0.average_rate
    lens = []
    for x in clips:
        with av.open(x) as c:
            lens.append(sum(1 for _ in c.decode(video=0)))
    n = min(round(soft * fps), min(lens) // 3)
    lap = round(n / fps * rate)
    track = None
    for x, k in zip(clips, lens):
        a = sound(x, rate, float(k / fps))
        if track is None:
            track = a
        elif lap:
            up = np.linspace(0, 1, lap, dtype=np.float32)
            track = np.concatenate([track[:, :-lap], track[:, -lap:] * (1 - up) + a[:, :lap] * up, a[:, lap:]], axis=1)
        else:
            track = np.concatenate([track, a], axis=1)
    out = av.open(to, "w")
    v = out.add_stream("libx264", rate=fps, options={"crf": "17", "preset": "medium"})
    v.width, v.height, v.pix_fmt = w, h, "yuv420p"
    s = out.add_stream("aac", rate=rate, layout="stereo")
    count = at = 0

    def put(img):
        nonlocal count, at
        out.mux(v.encode(av.VideoFrame.from_ndarray(img, format="rgb24")))
        count += 1
        till = min(track.shape[1], round(count / fps * rate))
        while at + 1024 <= till:
            piece(1024)

    def piece(size):
        nonlocal at
        f = av.AudioFrame.from_ndarray(np.ascontiguousarray(track[:, at:at + size]), format="fltp", layout="stereo")
        f.sample_rate, f.pts = rate, at
        out.mux(s.encode(f))
        at += size
    held = []
    for i, x in enumerate(clips):
        keep, last = n if i < len(clips) - 1 else 0, []
        with av.open(x) as c:
            for k, fr in enumerate(c.decode(video=0)):
                img = fit(fr, w, h)
                if k < len(held):
                    p = (k + 1) / (len(held) + 1)
                    img = (held[k] * (1 - p) + img * p).astype(np.uint8)
                if k >= lens[i] - keep:
                    last.append(img)
                else:
                    put(img)
        held = last
    if at < track.shape[1]:
        piece(track.shape[1] - at)
    out.mux(v.encode())
    out.mux(s.encode())
    out.close()
    return count / float(fps)


def draw(to, seconds, shape, i, picture):
    """A small drawn clip with a tone, for the self-tests: shot i has its own colour and its own tone."""
    import av
    import numpy as np
    w, h = (x // 4 // 2 * 2 for x in SIZE[shape])
    base = np.array(Image_open(picture, w, h)) if picture else np.full((h, w, 3), [(200, 60, 40), (40, 160, 80), (50, 80, 200), (190, 170, 50)][i % 4], np.uint8)
    out = av.open(str(to), "w")
    v = out.add_stream("libx264", rate=25)
    v.width, v.height, v.pix_fmt = w, h, "yuv420p"
    s = out.add_stream("aac", rate=48000, layout="stereo")
    for k in range(seconds * 25):
        img = base.copy()
        x = int((w - 30) * k / (seconds * 25))
        img[h // 2 - 15:h // 2 + 15, x:x + 30] = 255
        out.mux(v.encode(av.VideoFrame.from_ndarray(img, format="rgb24")))
    t = np.arange(seconds * 48000) / 48000
    tone = (0.2 * np.sin(2 * math.pi * (300 + 200 * i) * t)).astype(np.float32)
    for at in range(0, len(t) - 1023, 1024):
        f = av.AudioFrame.from_ndarray(np.ascontiguousarray(np.stack([tone[at:at + 1024]] * 2)), format="fltp", layout="stereo")
        f.sample_rate, f.pts = 48000, at
        out.mux(s.encode(f))
    out.mux(v.encode())
    out.mux(s.encode())
    out.close()
    time.sleep(0.6)


def Image_open(p, w, h):
    from PIL import Image
    return Image.open(p).convert("RGB").resize((w, h))


def install(app):
    f = app.films = Films(app)
    app.web.router.add_get("/api/films", f.get)
    app.web.router.add_post("/api/films", f.post)
