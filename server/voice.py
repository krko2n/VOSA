"""Hearing (whisper.cpp) and speaking (Kokoro in English, Piper in Czech). Everything goes through files and memory; nothing here plays or records sound."""
import asyncio
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import aiohttp
import numpy as np
from aiohttp import web

import hw as hwmod
import me
from models import adopt
from paths import BIN, DATA, LOGS

PORT = int(os.environ.get("VOSA_HEAR_PORT") or 11713)
VOICES = {  # id: (name, gender, accent for the pronunciation)
    "af_heart": ("Heart", "female", "en-us"), "af_bella": ("Bella", "female", "en-us"), "bf_emma": ("Emma", "female", "en-gb"),
    "am_michael": ("Michael", "male", "en-us"), "am_fenrir": ("Fenrir", "male", "en-us"), "bm_george": ("George", "male", "en-gb")}
DEFAULT = "am_michael"
KEPT = DATA / "voice"  # short sentences as sound, see Voice.keep()
WINDOW = 512  # the shortest piece of sound the hearing looks at, in steps of 20 ms
SAMPLE = "Hello, I am {name}. The train to Prague leaves at half past seven, so take your keys and a warm coat."
# Names and words the user uses; whisper then writes Czech words inside English speech the Czech way.
HINT = ("[NAME] is a student from Czechia. He speaks English with Czech words in it, for example: Send it to paní učitelka by pátek. The test about Karel Čapek is v úterý. "
        "Buy rohlíky and mléko. We meet na nádraží in Plzeň, then go to Brno and Olomouc. The úkol for češtinu is hotový.")


HINT_EN = ("This is English speech. [NAME] plays chess, writes code and checks tests. A few words are Czech, for example paní učitelka, v úterý, rohlíky, svíčková, nádraží, čeština, úkol, "
           "Karel Čapek, Olomouc, Budějovice.")


# For Jarvis. Measured on 30 Dec 2026 with 80 orders in a Czech accent: 45 whole sentences right; with HINT and HINT_EN one after the other, as before, 34, and five times slower.
ORDERS = ("[NAME] speaks English with a Czech accent and gives orders to Jarvis, the assistant on a PC with Spotify, Discord, Minecraft, a browser, a calculator, timers, windows, screens, volume and settings.")


def unhint(t, hint):
    """Out of near silence the hearing sometimes repeats a sentence of its own hint: "The úkol for češtinu is hotový" (30 Dec 2026). Nobody said that."""
    low = hint.lower()
    keep = [s for s in re.split(r"(?<=[.!?])\s+", t) if len(s.split()) < 4 or s.lower().strip(" .!?") not in low]
    return " ".join(keep)


# English words that the Czech hint likes to spell the Czech way ("Čes" for chess)
CH = set("""chess check checks checked checking chat chats change changes changed changelog choose chose choice chair chairs church child children cheap cheese chicken chance charge chart charts chip chips chapter
channel cheat cherry chest chief chocolate much such each which watch teach teacher match branch search touch lunch march launch catch fetch switch patch batch reach coach speech beach bench inch french kitchen
shop shopping show shows ship sheet sheets share shared shell shelf shirt shoe shoes short should shut push finish finished english fresh wash cash dash fish wish brush crash flash trash polish cache session version
version usual measure vision decision jay jam job john join joke jump just german project object""".split())


def clean(text):
    """Words to speak: no markdown, no links, no code. Signs that mean something stay: C#, 5 * 3, x > 3."""
    text = re.sub(r"```.*?(```|\Z)", " The code is in the chat. ", text, flags=re.S)
    text = re.sub(r"\[\[part:[^\]]*\]\]|\[[1-9]\d?\]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"^\s*\|?[-:| ]{4,}\|?\s*$", "", text, flags=re.M).replace("||", " or ").replace("|", ", ")
    text = re.sub(r"(?m)^[^\S\n]*(?:>[^\S\n]*)*(?:(?:#+|[-*+]|\d{1,2}[.)])\s+)?", "", text)  # "1969. A good year" keeps its year
    text = re.sub(r"<br\s*/?>|&nbsp;", " ", text)
    text = re.sub(r"(?<=\S) \* (?=\S)|(?<=\d)\*(?=\d)", " times ", text)
    text = re.sub(r"(?<=\w)_+(?=\w)", " ", text)  # my_file.py, not "myfile.py"
    return re.sub(r"[*_`]|(?<!\w)#(?!\d)", "", text).strip()


def to_wav(x, rate):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


def spoken(wav):
    """Seconds of a 16-bit mono WAV in which somebody speaks."""
    try:
        with wave.open(io.BytesIO(wav)) as w:
            x, rate = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32), w.getframerate()
    except (wave.Error, EOFError):
        return 0.0
    n = rate // 50
    if len(x) < n * 5:
        return 0.0
    r = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    return float((r > max(150.0, r.max() * 0.06)).sum()) / 50


def english(a, b):
    """Take single words from the second hearing where the first spelled a common English word the Czech way."""
    from difflib import SequenceMatcher
    A, B = a.split(), b.split()
    key = lambda w: re.sub(r"\W", "", w.lower())
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [key(w) for w in A], [key(w) for w in B], autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            for i, j in zip(range(i1, i2), range(j1, j2)):
                if key(B[j]) in CH and re.search(r"[^\x00-\x7f]", A[i]):
                    A[i] = B[j]
    return " ".join(A)


def both(a, b, most):
    """Two hearings of the same speech in one text. Where they simply disagree the first one wins; where each has words that the other lacks,
    both are kept, as long as nobody could have spoken faster than that."""
    from difflib import SequenceMatcher
    A, B = a.split(), b.split()
    if not A or not B:
        return a or b
    key = lambda w: re.sub(r"\W", "", w.lower())
    out, spare = [], most - len(A)
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [key(w) for w in A], [key(w) for w in B], autojunk=False).get_opcodes():
        x, y = A[i1:i2], B[j1:j2]
        out += x
        alike = SequenceMatcher(None, "".join(map(key, x)), "".join(map(key, y))).ratio()
        if op == "insert" and len(y) >= 2 or op == "replace" and len(x) >= 2 and len(y) >= 2 and alike < 0.45:
            if len(y) <= spare:
                if out:
                    out[-1] = out[-1].rstrip(".,!?")
                out += y
                spare -= len(y)
    return " ".join(out)


def once(text):
    """The hearing sometimes writes a short sentence two or three times. The same sentence directly after itself is kept once; single words may repeat ("No. No.")."""
    parts, out = re.findall(r"[^.!?]+[.!?]*\s*", text) or [text], []
    key = lambda s: re.sub(r"\W+", " ", s.lower()).strip()
    for p in parts:
        if out and key(p) == key(out[-1]) and len(key(p).split()) > 1:
            continue
        out.append(p)
    return "".join(out).strip()


def there(folder, what):
    """A clear sentence instead of "file not found" when somebody did not install this part."""
    if not (BIN / folder).exists():
        raise RuntimeError(f"{what} is not installed: the folder bin\\{folder} is missing. SETUP.md says where to get it.")


class Voice:
    def __init__(self, app):
        self.app = app
        self.kokoro = self.piper = self.hear = None
        self.lock, self.hear_lock = asyncio.Lock(), asyncio.Lock()
        self.on_gpu = None

    # ---------- speaking ----------
    def list(self):
        return [{"id": "voice:" + k, "voice": k, "name": f"Voice {n}", "gender": g, "model": "Kokoro 82M", "good": f"English, {g}, {'British' if a == 'en-gb' else 'American'}"}
                for k, (n, g, a) in VOICES.items()] + [{"id": "voice:cs_jirka", "voice": "cs_jirka", "name": "Voice Jirka", "gender": "male", "model": "Piper", "good": "Czech, male"}]

    def current(self):
        v = self.app.db.get("voice") or DEFAULT
        return v if v in VOICES or v == "cs_jirka" else DEFAULT

    def _kokoro(self):
        there("kokoro", "The voice")
        if self.kokoro is None:
            from kokoro_onnx import Kokoro
            pack = BIN / "kokoro" / "voices.npz"
            if not pack.exists():
                np.savez(pack, **{v: np.fromfile(BIN / "kokoro" / f"{v}.bin", dtype=np.float32).reshape(-1, 1, 256) for v in VOICES})
            self.kokoro = Kokoro(str(BIN / "kokoro" / "model.onnx"), str(pack))
        return self.kokoro

    def _czech(self, text):
        there("piper", "The Czech voice")
        import espeakng_loader
        import onnxruntime as ort
        from phonemizer.backend.espeak.wrapper import EspeakWrapper
        from phonemizer import phonemize
        if self.piper is None:
            EspeakWrapper.set_library(espeakng_loader.get_library_path())
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
            self.piper = (ort.InferenceSession(str(BIN / "piper/cs_CZ-jirka-medium.onnx"), providers=["CPUExecutionProvider"]),
                          json.loads((BIN / "piper/cs_CZ-jirka-medium.onnx.json").read_text("utf8")))
        net, cfg = self.piper
        ids, rate, out = cfg["phoneme_id_map"], cfg["audio"]["sample_rate"], []
        for part in re.findall(r"[^.!?\n]+[.!?]?", text):
            if not part.strip():
                continue
            ph = phonemize(part.strip(), language="cs", backend="espeak", preserve_punctuation=True, with_stress=True, strip=True)
            import unicodedata
            seq = [*ids["^"], *ids["_"]]
            for c in unicodedata.normalize("NFD", ph):
                if c in ids:
                    seq += [*ids[c], *ids["_"]]
            seq += ids["$"]
            inf = cfg["inference"]
            feed = {"input": np.array([seq], np.int64), "input_lengths": np.array([len(seq)], np.int64),
                    "scales": np.array([inf["noise_scale"], inf["length_scale"], inf["noise_w"]], np.float32)}
            out += [net.run(None, feed)[0].squeeze(), np.zeros(int(rate * 0.25), np.float32)]
        return np.concatenate(out), rate

    def _speak(self, text, voice):
        text = clean(text)
        if not text:
            return np.zeros(2400, np.float32), 24000
        if voice == "cs_jirka":
            return self._czech(text)
        return self._kokoro().create(text, voice=voice, speed=1.0, lang=VOICES[voice][2])

    def _kept(self, text, voice=None):
        return KEPT / f"{voice or self.current()}-{hashlib.sha1(text.encode()).hexdigest()[:12]}.wav"

    async def keep(self, texts):
        """Short sentences that must come at once lie ready as files: about 50 KB each, and the voice (2 s to load) stays out of the memory. Those of a voice he had before go. True when something had to be made."""
        want = {self._kept(t): t for t in texts}
        new = [f for f in want if not f.exists()]
        for f in KEPT.glob("*.wav") if new else ():
            if f not in want:
                f.unlink(missing_ok=True)
        for f in new:
            wav = await self.speak(want[f])
            KEPT.mkdir(parents=True, exist_ok=True)
            part = f.with_suffix(".part")
            part.write_bytes(wav)
            part.replace(f)
        return bool(new)

    async def speak(self, text, voice=None):
        """Text to WAV bytes."""
        f = self._kept(text, voice)
        if f.exists():
            return await asyncio.to_thread(f.read_bytes)
        async with self.lock:
            x, rate = await asyncio.to_thread(self._speak, text, voice or self.current())
        return await asyncio.to_thread(to_wav, x, rate)

    async def to_file(self, vid, text, path):
        wav = await self.speak(text, vid.split(":")[-1])
        await asyncio.to_thread(Path(path).write_bytes, wav)
        return Path(path)

    # ---------- hearing ----------
    async def start_hearing(self, gpu=None):
        """One whisper server; on the graphics card when there is room, else on the CPU."""
        there("whisper", "Hearing")
        async with self.hear_lock:
            if gpu is None:
                used, total = await asyncio.to_thread(hwmod.gpu_memory)
                gpu = self.on_gpu if self.hear and self.hear.poll() is None else self.app.hw["build"].startswith("cuda") and self.app.hw["vram_mb"] - used > 1500
            if self.hear and self.hear.poll() is None:
                if gpu == self.on_gpu:
                    return
                self.hear.kill()
                await asyncio.to_thread(self.hear.wait)
            env = hwmod.build_env("cuda12")
            a = [str(BIN / "whisper/whisper-server.exe"), "-m", str(BIN / "whisper/ggml-large-v3-turbo-q5_0.bin"), "--host", "127.0.0.1", "--port", str(PORT),
                 "-t", str(max(2, self.app.hw["cores"] - 2)), "-l", "en", "-nt", "-sns"] + ([] if gpu else ["-ng"])
            log = open(LOGS / "app" / "whisper.log", "w", encoding="utf8", errors="replace")
            self.hear = subprocess.Popen(a, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, creationflags=hwmod.NO_WINDOW)
            adopt(self.hear)
            log.close()
            self.on_gpu, t0 = gpu, time.time()
            async with aiohttp.ClientSession() as s:
                while True:
                    if self.hear.poll() is not None or time.time() - t0 > 60:
                        raise RuntimeError("Hearing did not start. " + (LOGS / "app" / "whisper.log").read_text("utf8", "replace")[-400:])
                    try:
                        async with s.get(f"http://127.0.0.1:{PORT}/", timeout=aiohttp.ClientTimeout(total=2)):
                            return
                    except (aiohttp.ClientError, asyncio.TimeoutError):
                        await asyncio.sleep(0.15)

    async def listen(self, wav, language="en", hint=HINT):
        await self.start_hearing()
        try:
            t = await self._listen(wav, language, hint, full=self.on_gpu)  # the short window is faster on the processor, but it can miss words
            if hint is ORDERS:
                return t
            sec, second = spoken(wav), None
            if self.on_gpu and language == "en" and hint is HINT and sec > 1.2:  # 0.1 s more: a second hearing that leans to English
                second = await self._listen(wav, language, HINT_EN, full=True)
                t = english(both(t, second, 4.2 * sec), second)
            if sec > 1.2 and len(t.split()) < 2.7 * sec:  # few words for this much speech: a slow speaker, or one language was left out
                for lang, h in ((language, hint), (language, ""), ("cs", hint))[int(bool(self.on_gpu)):]:
                    t = both(t, await self._listen(wav, lang, h, full=True), 4.2 * sec)
                    if len(t.split()) >= 2.9 * sec:
                        break
            if second is None and language == "en" and hint is HINT and re.search(r"[\u010d\u0161\u017e\u010f]", t, re.I):
                t = english(t, await self._listen(wav, language, HINT_EN, full=True))
            return t
        except (aiohttp.ClientError, OSError, RuntimeError) as e:  # most often the graphics card is full: once more on the processor
            print("hearing:", type(e).__name__, e, "exit code", self.hear and self.hear.poll(), flush=True, file=sys.stderr)
            await self.close()
            await self.start_hearing(gpu=False)
            return await self._listen(wav, language, hint)

    async def _listen(self, wav, language, hint, full=False):
        k_hint = me.fill(hint)
        f = aiohttp.FormData()
        f.add_field("file", wav, filename="a.wav", content_type="audio/wav")
        secs = max(0.5, (len(wav) - 44) / 32000)
        # A short clip needs only a short window: 3 to 4 times faster on the processor. Below WINDOW it repeats itself: 14 of 38 short orders, with it 1 of 38 (29 Dec 2026)
        for k, v in {"audio_ctx": str(1500 if full else min(1500, max(WINDOW, int(secs * 50) + 256))), "temperature": "0", "response_format": "json", "language": language, "prompt": me.fill(hint)}.items():
            f.add_field(k, v)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300 + secs * 6)) as s, s.post(f"http://127.0.0.1:{PORT}/inference", data=f) as r:
            d = await r.json(content_type=None)
        if "text" not in d:
            raise RuntimeError(f"Hearing failed: {str(d)[:200]}")
        t = unhint(once(" ".join(d["text"].split())), k_hint)
        return "" if re.fullmatch(r"[\s\[\](){}.*\u266a-]*|(\[|\()[^\])]*(\]|\))", t) else t

    async def close(self, _=None):
        if self.hear and self.hear.poll() is None:
            self.hear.kill()
            await asyncio.to_thread(self.hear.wait)
        self.hear = None

    async def rest(self):
        """Nobody has spoken for a while: give the memory back. The next word loads it again, about two seconds."""
        await self.close()
        async with self.lock:
            self.kokoro = self.piper = None

    # ---------- routes ----------
    async def post_listen(self, req):
        t0 = time.time()
        text = await self.listen(await req.read(), req.query.get("language") or "en")
        return web.json_response({"text": text, "seconds": round(time.time() - t0, 2)})

    async def post_speak(self, req):
        d = await req.json()
        v = d.get("voice") or self.current()
        text = d.get("text") or SAMPLE.format(name=VOICES.get(v, ("Jirka",))[0])
        return web.Response(body=await self.speak(text[:6000], v), content_type="audio/wav")


def install(app):
    v = app.voice = Voice(app)
    app.studio.voices = v
    app.web.router.add_get("/api/voices", lambda r: _answer({"voices": v.list(), "current": v.current()}))
    app.web.router.add_post("/api/listen", v.post_listen)
    app.web.router.add_post("/api/speak", v.post_speak)
    app.web.on_cleanup.append(v.close)


async def _answer(d):
    return web.json_response(d)
