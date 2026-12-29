"""Generation with the real generators (small size, fixed seed) and the 5-step order; then hearing, voices and the call. Files only: nothing is played or recorded."""
import asyncio
import io
import json
import re
import time
import wave
from pathlib import Path

import numpy as np

from harness import OUT, ROOT, check
from t_3_core import gpu, settled, split
from t_4_chat import FAST, MAIN, new
from t_8_extras import T, attach


async def generate(v, kind, gen, wish, limit, back=FAST, files=()):
    """The whole flow in the window. Returns the made file, after checking the order of the steps and that the memory comes back."""
    p = v.page
    await v.post("unload")
    await v.post("load", model=back, ctx=8192)
    c = await new(v, model=back, title=f"gen {gen}", ctx=8192)
    before, was = await gpu(), (await asyncio.to_thread(split))[0]
    n = len(await v.get("test_history"))
    if files:
        await attach(v, *files)
    await p.evaluate("k => import('/ui/thread.js').then(m => m.flow('gen', 'Make', 'image', { kind: k, small: true, seed: 11 }))", kind)
    t0 = time.time()
    await v.say(wish)
    q = p.locator('[data-q][data-color="yellow"]:not(.answered)')
    await q.wait_for(timeout=30000)
    slots = (await v.get("state"))["slots"]
    check(slots["main"]["state"] == "ready" and len(await v.get("test_history")) == n, "the question comes before anything is unloaded")
    if gen == "image-large":
        await v.shot("generate-ask")
    await q.locator(f'[data-pick="{gen}"]').click()
    await v.answer(await q.get_attribute("data-q"), gen)
    if gen == "image-large":
        await v.until("() => document.querySelector('.jstep.now small')?.innerText.includes('step')", timeout=limit)
        await v.shot("generate-job")
    m = await v.done(limit)
    err = [b["text"] for b in m["blocks"] if b["type"] == "error"]
    check(not err, f"{gen}: {err}")
    took = time.time() - t0
    chat = await v.get(f"chat?id={c}")
    d = Path(chat["folder"])
    pf = list(d.glob("*.prompt.json"))
    check(len(pf) == 1 and json.loads(pf[0].read_text("utf8"))["generator"] == gen, f"the inputs are written for {gen}: {[x.name for x in d.iterdir()]}")
    h = [(x["event"], x["slot"], x["model"]) for x in (await v.get("test_history"))[n:]]
    want = [("unloaded", "main", back), ("loading", "generator", gen), ("loaded", "generator", gen), ("unloaded", "generator", gen), ("loading", "main", back), ("loaded", "main", back)]
    check(h == want, f"order of the swaps: {h}")
    job = next(b for b in m["blocks"] if b["type"] == "job")
    check(all(s["state"] == "done" for s in job["steps"]), f"{job['steps']}")
    check(await p.locator(f'[data-media="{kind}"]').count() == 1, "the result is in the chat")
    after = await settled(before + 300)
    check(after <= before + 400, f"nothing of the generator stays: graphics memory {before} MB before, {after} MB after")
    now = (await asyncio.to_thread(split))[0]
    check(was > 3000 and abs(now - was) <= 200, f"the chat model comes back whole: VOSA held {was} MB before and {now} MB after")
    await v.say("What is 6 times 7? Only the number.")
    r = await v.done(120)
    check("42" in r["text"], f"the next answer works: {r['text'][:80]}")
    f = Path(next(b for b in m["blocks"] if b["type"] == "media")["path"])
    check(f.is_file() and (await v.get("library"))[0]["path"] == str(f), "the file is in the library")
    return f, took


def picture(f, w, h):
    from PIL import Image
    im = np.asarray(Image.open(f).convert("RGB")).astype(float)
    check(im.shape[:2] == (h, w), f"size {im.shape}")
    check(im.std() > 12, f"the picture is almost blank (variation {im.std():.1f})")
    return im


async def image(v, gen, limit):
    f, t = await generate(v, "image", gen, "A square picture of a red apple on a wooden table, photo.", limit)
    im = picture(f, 512, 512)
    red = ((im[..., 0] > im[..., 1] + 40) & (im[..., 0] > im[..., 2] + 40)).mean()
    check(red > 0.03, f"there is red in it ({red:.0%})")
    await v.shot("generate-" + gen)
    return f"512 x 512 in {t:.0f} s with both swaps, {red:.0%} red"


async def test_generate_image(v):
    return await image(v, "image-large", 420)


async def test_generate_image_medium(v):
    return await image(v, "image-medium", 420)


async def test_picture_choice(v):
    """Which picture model: the card shows all of them before anything is unloaded, the one without refusals in a fast and a slow way."""
    p = v.page
    await new(v, title="which picture model")
    await p.evaluate("() => import('/ui/thread.js').then(m => m.flow('gen', 'Make', 'image', { kind: 'image' }))")
    await v.say("A poster of a red train.")
    q = p.locator('[data-q][data-color="yellow"]:not(.answered)')
    await q.wait_for(timeout=30000)
    want = [g["id"] for g in await v.get("generators") if g["kind"] == "image"]
    got = await q.locator("[data-pick]").evaluate_all("l => l.map(e => e.dataset.pick)")
    check(got == want, f"the card offers {got}, wanted {want}")
    t = {k: await q.locator(f'[data-pick="{k}"]').inner_text() for k in ("image-large-u", "image-large-u-slow")}
    check("fast" in t["image-large-u"] and "15 seconds" in t["image-large-u"] and "slow" in t["image-large-u-slow"] and "90 seconds" in t["image-large-u-slow"], f"fast and slow are named: {t}")
    await v.shot("picture-choice")
    await v.answer(await q.get_attribute("data-q"), "cancel")
    m = await v.done(30)
    check(not [b for b in m["blocks"] if b["type"] in ("job", "media", "error")], f"cancel makes nothing: {m['blocks']}")
    return f"{len(want)} models to choose from; fast and slow are told apart"


async def test_generate_image_uncensored(v):
    return await image(v, "image-large-u", 420)


async def test_generate_image_uncensored_slow(v):
    return await image(v, "image-large-u-slow", 420)


def apple():
    from PIL import Image, ImageDraw
    T.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (768, 768), (235, 235, 235))
    d = ImageDraw.Draw(im)
    for r in range(250, 0, -2):  # a shaded ball: enough shape for editing and 3D
        k = 1 - r / 250
        d.ellipse((384 - r + 60 * k * -1, 400 - r - 70 * k, 384 + r - 60 * k, 400 + r - 70 * k), fill=(int(120 + 130 * k), int(20 + 90 * k), int(20 + 80 * k)))
    d.rectangle((374, 110, 390, 190), fill=(90, 60, 30))
    im.save(T / "ball.png")


async def test_generate_edit(v):
    apple()
    f, t = await generate(v, "edit", "edit-large", "Make the red ball blue. Keep everything else.", 480, files=["ball.png"])
    from PIL import Image
    im = np.asarray(Image.open(f).convert("RGB")).astype(float)
    h, w = im.shape[:2]
    mid = im[h // 2 - 40:h // 2 + 40, w // 2 - 40:w // 2 + 40].mean((0, 1))
    check(mid[2] > mid[0] + 20, f"the ball is blue now, middle colour {mid.round()}")
    return f"red became blue in {t:.0f} s"


async def video(v, gen):
    f, t = await generate(v, "video", gen, "Waves roll onto a beach at sunset, with the sound of the sea.", 1500)
    import av
    with av.open(str(f)) as c:
        fr = [x.to_ndarray(format="rgb24").astype(float) for x in c.decode(video=0)]
        sec = float(c.duration / 1e6)
    with av.open(str(f)) as c:
        snd = np.concatenate([x.to_ndarray().reshape(-1) for x in c.decode(audio=0)]).astype(float)
    check(len(fr) >= 40 and 1.5 < sec < 3, f"{len(fr)} pictures, {sec:.1f} s")
    check(fr[0].std() > 10 and np.abs(fr[0] - fr[-1]).mean() > 1, "it is not blank and it moves")
    check(np.abs(snd).max() > 0.001, "it has sound")
    return f"{len(fr)} pictures, {sec:.1f} s with sound, made in {t:.0f} s"


async def test_generate_video(v):
    return await video(v, "video-large")


async def test_generate_video_uncensored(v):
    return await video(v, "video-large-u")


async def test_generate_music(v):
    f, t = await generate(v, "music", "music-medium", "Calm piano music without singing.", 700)
    import av
    with av.open(str(f)) as c:
        x = np.concatenate([a.to_ndarray().mean(0) for a in c.decode(audio=0)])
        rate = c.streams.audio[0].rate
    check(f.suffix == ".mp3" and 12 < len(x) / rate < 18, f"{f.name}, {len(x) / rate:.1f} s")
    check(np.sqrt((x ** 2).mean()) > 0.005, "it is not silent")
    return f"{len(x) / rate:.0f} s MP3 in {t:.0f} s"


async def solid(v, gen):
    apple()
    f, t = await generate(v, "3d", gen, "A 3D model of this ball.", 1200, files=["ball.png"])
    b = f.read_bytes()
    j = json.loads(b[20:20 + int.from_bytes(b[12:16], "little")])
    pos = j["accessors"][j["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    size = [h - l for l, h in zip(pos["min"], pos["max"])]
    check(b[:4] == b"glTF" and pos["count"] > 1000 and min(size) > 0.1 * max(size), f"{pos['count']} points, size {size}")
    await v.until("() => +document.querySelector('.m3d')?.dataset.faces > 1000", timeout=30)
    dark = await v.page.locator(".m3d canvas").evaluate("c => { const x = document.createElement('canvas'); x.width = x.height = 60; const g = x.getContext('2d'); g.drawImage(c, 0, 0, 60, 60); const d = g.getImageData(0, 0, 60, 60).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 110) n++; return n / 3600; }")
    check(dark > 0.05, f"the viewer shows the model ({dark:.0%} of the picture)")
    await v.shot("generate-" + gen)
    return f"{pos['count']} points in {t:.0f} s, drawn in the chat"


async def test_generate_3d(v):
    return await solid(v, "3d-large")


async def test_generate_3d_medium(v):
    return await solid(v, "3d-medium")


# ---------- speech ----------
NUMBERS = {"nine": "9", "twenty": "20", "ten": "10", "eight": "8", "half": "half"}


def words(t):
    """Words for comparing; a number counts the same written as a word or in digits."""
    return [NUMBERS.get(w, w) for w in re.findall(r"[^\W_]+", t.lower())]


def wer(want, got):
    a, b = words(want), words(got)
    d = np.arange(len(b) + 1)
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[-1] / max(1, len(a))


def plain(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


async def raw(v, path, body, kind="application/json"):
    import urllib.request
    r = urllib.request.Request(f"http://127.0.0.1:{v.port}/api/{path}", data=body, headers={"X-Vosa": v.token, "Content-Type": kind})
    return await asyncio.to_thread(lambda: urllib.request.urlopen(r, timeout=200).read())


async def say(v, text, voice="am_michael"):
    return await raw(v, "speak", json.dumps({"text": text, "voice": voice}).encode())


def samples(b, rate=16000):
    with wave.open(io.BytesIO(b)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        r = w.getframerate()
    return np.interp(np.arange(0, len(x), r / rate), np.arange(len(x)), x).astype(np.float32)


def to_file(x, rate=16000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


# English speech with Czech words: (English voice, text) and (Czech voice, text) pieces that follow each other
MIXED = [
    ([("en", "Send the essay to"), ("cs", "pan\u00ed u\u010ditelka"), ("en", "by Friday.")], ["pan\u00ed", "u\u010ditelka"]),
    ([("en", "Remind me about the trip"), ("cs", "do Olomouce"), ("en", "tomorrow evening.")], ["do", "olomouce"]),
    ([("en", "Please buy ten"), ("cs", "rohl\u00edky"), ("en", "and some milk on the way home.")], ["rohl\u00edky"]),
    ([("en", "The test about"), ("cs", "Karel \u010capek"), ("en", "is on Thursday.")], ["karel", "\u010dapek"]),
    ([("en", "The meeting is"), ("cs", "v \u00fater\u00fd odpoledne"), ("en", "in the big room.")], ["\u00fater\u00fd", "odpoledne"]),
    ([("en", "I finished the"), ("cs", "\u00fakol z matematiky"), ("en", "before dinner.")], ["\u00fakol", "matematiky"]),
    ([("en", "For lunch we had"), ("cs", "sv\u00ed\u010dkov\u00e1"), ("en", "and it was very good.")], ["sv\u00ed\u010dkov\u00e1"]),
    ([("en", "We go to"), ("cs", "hodina \u010de\u0161tiny"), ("en", "after the break.")], ["hodina", "\u010de\u0161tiny"]),
    ([("en", "Tell"), ("cs", "moje maminka"), ("en", "that I will be late.")], ["moje", "maminka"]),
    ([("en", "My friend lives"), ("cs", "v \u010cesk\u00fdch Bud\u011bjovic\u00edch"), ("en", "near the river.")], ["\u010desk\u00fdch", "bud\u011bjovic\u00edch"]),
]


async def test_dictation(v):
    """Recorded files through the real dictation button: the page's microphone is replaced by a file."""
    p = v.page
    await v.home()
    errs, lost, out = [], [], []
    for n, (pieces, czech) in enumerate(MIXED):
        got = json.loads(await raw(v, "listen", (ROOT / "tests/fixtures/speech" / f"mixed-{n}.wav").read_bytes(), "audio/wav"))["text"]
        out.append(got)
        en = " ".join(t for l, t in pieces if l == "en")
        g = [w for w in words(got) if plain(w) not in [plain(c) for c in czech]]
        errs.append(wer(en, " ".join(g)))
        lost += [c for c in czech if plain(c) not in [plain(w) for w in words(got)]]
    print("dictation:", out, flush=True)
    check(np.mean(errs) <= 0.1, f"English word error rate {np.mean(errs):.0%}: {out}")
    total = sum(len(c) for _, c in MIXED)
    check(len(lost) <= 0.1 * total, f"Czech words lost: {lost} in {out}")
    # plain English must stay English, although the hearing expects Czech words
    plain_en = [("Add a chess tab where I can review my last game.", "am_michael"), ("What does the function return when the list is empty?", "bm_george"), ("Please rename the folder and push the branch.", "af_bella"),
                ("Let's play chess at ten, then watch a movie.", "bf_emma")]
    e2 = [wer(t, json.loads(await raw(v, "listen", await say(v, t, x), "audio/wav"))["text"]) for t, x in plain_en]
    check(np.mean(e2) <= 0.06, f"plain English: {e2}")
    # the button itself
    await feed(v, [await say(v, "Add a chess tab where I can review my last game.")])
    await p.click("#dictate")
    await v.until("() => /chess tab/i.test(document.querySelector('.composer textarea').value)", timeout=60)
    await v.shot("dictation")
    await p.click("#dictate")
    check(await p.locator(".turn").count() == 0, "dictation types and sends nothing")
    await p.fill(".composer textarea", "")
    return f"plain English {np.mean(e2):.0%} wrong; English word error rate {np.mean(errs):.0%} over {len(MIXED)} mixed sentences, {total - len(lost)} of {total} Czech words right"


async def feed(v, wavs, gap=1.6):
    """Replace the page's microphone by recorded files. Nothing is connected to the speakers."""
    import base64
    x = np.concatenate([np.zeros(10, np.float32)] + [np.concatenate([samples(w) * 0.9, np.zeros(int(16000 * gap), np.float32)]) for w in wavs])
    await v.page.evaluate("""async b64 => { const m = await import('/ui/voice.js'), cx = new AudioContext({ sampleRate: 16000 }), out = cx.createMediaStreamDestination(); window.__cx = cx; window.__out = out;
        window.__say = async b => { const d = await cx.decodeAudioData(Uint8Array.from(atob(b), c => c.charCodeAt(0)).buffer), s = cx.createBufferSource(); s.buffer = d; s.connect(out); s.start(); window.__end = performance.now() + d.duration * 1000; };
        m.mic.source = async () => { if (b64) setTimeout(() => window.__say(b64), 600); return out.stream; }; }""", base64.b64encode(to_file(x)).decode() if len(wavs) else "")


async def test_voices(v):
    d = json.loads(await asyncio.to_thread(lambda: __import__("urllib.request").request.urlopen(__import__("urllib.request").request.Request(f"http://127.0.0.1:{v.port}/api/voices", headers={"X-Vosa": v.token})).read()))
    en = [x for x in d["voices"] if x["model"].startswith("Kokoro")]
    by = {g: [x for x in en if x["gender"] == g] for g in ("male", "female")}
    check(all(2 <= len(l) <= 3 for l in by.values()), f"2 or 3 per gender: { {k: len(l) for k, l in by.items()} }")
    text, pitch, seen = "The blue bus stops near the old library at twenty past nine.", {}, {}
    for x in en:
        w = await say(v, text, x["voice"])
        got = json.loads(await raw(v, "listen", w, "audio/wav"))["text"]
        check(wer(text, got) <= 0.17, f"{x['name']}: {got}")
        s = samples(w)
        seen[x["voice"]] = s
        f0 = []
        for i in range(0, len(s) - 1024, 512):  # pitch by autocorrelation
            fr = s[i:i + 1024] - s[i:i + 1024].mean()
            if np.sqrt((fr ** 2).mean()) > 0.03:
                ac = np.correlate(fr, fr, "full")[1023:]
                k = 40 + int(np.argmax(ac[40:230]))
                if ac[k] > 0.4 * ac[0]:
                    f0.append(16000 / k)
        pitch[x["voice"]] = float(np.median(f0))
    lo, hi = max(pitch[x["voice"]] for x in by["male"]), min(pitch[x["voice"]] for x in by["female"])
    check(lo < hi, f"male voices are lower than female ones: {pitch}")
    ids = list(seen)
    check(all(len(seen[a]) != len(seen[b]) or np.abs(seen[a] - seen[b]).mean() > 0.01 for i, a in enumerate(ids) for b in ids[i + 1:]), "all voices really differ")
    p = v.page
    await v.home()
    await p.click("#settings")
    await p.click('[data-setting="voice"]')
    await p.click('[data-gender="female"]')
    await p.click('[data-voice="bf_emma"] .choice')
    await v.until("() => document.querySelector('[data-voice=\"bf_emma\"] .choice.sel')", timeout=10)
    await p.click('[data-sample="bf_emma"]')
    await v.until("() => import('/ui/core.js').then(m => m.S.lastSample === 'bf_emma')", timeout=20)
    await v.shot("voices")
    a = await raw(v, "speak", json.dumps({"text": text}).encode())
    check(abs(len(samples(a)) - len(seen["bf_emma"])) < 800, "the chosen voice speaks from now on")
    await v.home()
    return "; ".join(f"{k} {p:.0f} Hz" for k, p in pitch.items())


async def turn(v, text, timeout=60):
    """The user speaks one recorded sentence into the call. Returns (transcript, reply, seconds from the end of speech to the first sound)."""
    import base64
    n = len((await v.get("test_call"))["latency"])
    w = to_file(np.concatenate([samples(await say(v, text)), np.zeros(200, np.float32)]))
    await v.page.evaluate("b => window.__say(b)", base64.b64encode(w).decode())
    t0 = time.time()
    while len((s := await v.get("test_call"))["latency"]) == n:
        check(time.time() - t0 < timeout, f"no reply to {text!r}")
        await asyncio.sleep(0.05)
    lines = await v.page.evaluate("[...document.querySelectorAll('#captions > div')].map(e => e.innerText)")
    you = [l for l in lines if l.startswith("You")][-1]
    ai = [l for l in lines if l.startswith("AI")][-1]
    return you, ai, s["latency"][-1] + 0.65  # the pause that ends a sentence belongs to the wait


async def call(v):
    p = v.page
    await v.home()
    await feed(v, [])
    await p.fill(".composer textarea", "")
    await p.click("#send")
    await v.until("() => /Listening/.test(document.getElementById('callstate')?.innerText || '')", timeout=200)


async def test_call(v):
    await call(v)
    first = []
    for ask, heard, reply in (("Hello, can you hear me?", "hear me", None), ("What is the capital of France?", "capital of france", "paris"), ("And which river flows through it?", "river", "seine")):
        you, ai, t = await turn(v, ask)
        check(heard in you.lower(), f"heard: {you}")
        check(not reply or reply in ai.lower(), f"answered: {ai}")
        first.append(t)
    await v.shot("call")
    check(max(first) <= 4.0, f"seconds from the end of speech to the voice: {[round(x, 1) for x in first]}")
    await v.page.click("#endcall")
    await v.until("() => document.querySelectorAll('.mine').length === 3", timeout=60)
    return f"first sound after {', '.join(f'{x:.1f}' for x in first)} s; the call is saved as a chat"


async def test_call_work(v):
    """The big model works during the call, asks its question through the small one, and the voice stays fast, or the work waits."""
    from call import wants_work
    check(all(map(wants_work, ("Please write a short poem.", "Can you find the cheapest train to Brno?", "Look up the opening hours and save them.")))
          and not any(map(wants_work, ("What is the weather usually like in May?", "How many days does a leap year have?", "Thank you, that is all."))), "orders become work, questions do not")
    await v.post("settings", switches={"browser": False, "web": False})
    await call(v)
    lat = []
    _, _, t = await turn(v, "Please write a short birthday poem for my friend. Do it in the background.")
    lat.append(t)
    t0 = time.time()
    while not (s := await v.get("test_call"))["tasks"]:
        check(time.time() - t0 < 40, "the task was not picked up")
        await asyncio.sleep(0.5)
    asked = started = False
    for ask in ("What is the weather usually like in May?", "How many days does a leap year have?", "Tell me one fact about Brno.", "Her name is Eva and she likes climbing.", "Thank you. Anything else you need?", "Which planet is the biggest?"):
        you, ai, t = await turn(v, ask)
        lat.append(t)
        s = await v.get("test_call")
        started |= any(x["state"] in ("running", "done") or x.get("started") for x in s["tasks"])
        asked |= bool(s["tasks"][0].get("asked"))
        if s["held"] or s["tasks"][0]["state"] == "done":
            break
        await asyncio.sleep(12 if not started else 5)
    await v.shot("call-work")
    s = await v.get("test_call")
    print("call-work:", json.dumps(s)[:1500], flush=True)
    check(started or s["held"], "the big model starts during the call, or the work is held back by itself")
    check(s["held"] or max(lat) <= 4.8, f"the voice stays fast while the work runs: {[round(x, 1) for x in lat]}")
    await v.page.click("#endcall")
    await v.until("() => document.querySelectorAll('.mine').length >= 2", timeout=90)
    c = await v.chat_id()
    m = await v.done(600, {"yellow": "ok"})
    err = [b["text"] for b in m["blocks"] if b["type"] == "error"]
    check(not err and (await v.get(f"chat?id={c}"))["state"] == "done", f"the work after the call failed: {err}")
    poem = next((x["text"] for x in reversed(await v.get(f"messages?chat={c}")) if x["role"] == "assistant" and x["meta"].get("name", "").startswith("Qwen4")), "")
    check(poem.count("\n") >= 3 or len(poem) > 120 or any(b["type"] == "canvas" for b in m["blocks"]), f"the big model's poem is in the chat: {poem[:300]}")
    await v.post("settings", switches={})
    how = "held until the end of the call" if s["held"] else f"done during the call, question asked: {asked}"
    return f"voice after {', '.join(f'{x:.1f}' for x in lat)} s; work {how}"


async def test_generate_studio(v):
    """The Video studio with the real engine: two small shots, the second goes on where the first ended, joined to one film."""
    import av
    import numpy as np

    def ends(f):
        with av.open(f) as c:
            x = [y.to_ndarray(format="rgb24") for y in c.decode(video=0)]
        return x[0].astype(int), x[-1].astype(int), len(x)
    await v.home("chat")
    await v.page.click('[data-nav="studio"]')
    await v.page.wait_for_selector("[data-shot]")
    f = (await v.get("films"))["films"][0]
    r = await v.post("films", do="save", film={"id": f["id"], "name": "Lighthouse", "small": True, "chain": True, "soft": False, "style": "evening light", "shots": [
        {"what": "A white lighthouse on a cliff, waves roll in below.", "move": "in", "seconds": 2}, {"what": "The lamp of the lighthouse begins to shine.", "move": "still", "seconds": 2}]})
    ids = [s["id"] for s in r["shots"]]
    t0 = time.time()
    check((await v.post("films", do="make", id=f["id"], shots=ids)).get("ok"), "it does not start")
    while (await v.get("films"))["busy"]:
        check(time.time() - t0 < 1500, "no end after 25 minutes")
        await asyncio.sleep(3)
    took = time.time() - t0
    f = (await v.get("films"))["films"][0]
    check(all(s["state"] == "done" and s["clip"] for s in f["shots"]), f"not all shots are there: {[(s['state'], s['note']) for s in f['shots']]}")
    check("pushes in" in f["shots"][0]["prompt"] and "Static frame" in f["shots"][1]["prompt"] and len(f["shots"][0]["prompt"]) > 200, f"the words: {[s['prompt'] for s in f['shots']]}")
    (_, last, n), (first, _, _) = [await asyncio.to_thread(ends, s["clip"]) for s in f["shots"]]
    far = float(np.abs(last - first).mean())
    check(far < 25, f"the second shot does not go on from the first: {far:.0f} of 255 apart")
    f = await v.post("films", do="join", id=f["id"])
    check(abs(f["film_seconds"] - 2 * n / 25) < 0.2, f"the film: {f.get('film_seconds')} s")
    return f"2 shots of 2 s in {took:.0f} s, the second goes on from the first ({far:.0f} of 255 apart), joined to {f['film_seconds']} s"
