"""Makes the recordings of the dictation test once: English sentences (Kokoro) with Czech words (Piper) inside. Run it only to change the sentences;
the Czech voice sounds a little different every time, and a test needs the same recordings."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import numpy as np  # noqa: E402

import voice  # noqa: E402
from t_b_media import MIXED, samples, to_file  # noqa: E402


class App:
    class db:
        get = staticmethod(lambda k: None)


async def main():
    v, out = voice.Voice(App()), ROOT / "tests/fixtures/speech"
    out.mkdir(parents=True, exist_ok=True)
    voices = ("am_michael", "af_heart", "bm_george", "bf_emma", "am_fenrir")
    for n, (pieces, _) in enumerate(MIXED):
        x = [np.zeros(4000, np.float32)]
        for lang, t in pieces:
            s = samples(await v.speak(t, "cs_jirka" if lang == "cs" else voices[n % len(voices)]))
            on = np.flatnonzero(np.abs(s) > 0.01)
            x += [s[on[0]:on[-1]] * (0.35 / np.abs(s).max()), np.zeros(900, np.float32)]
        (out / f"mixed-{n}.wav").write_bytes(to_file(np.concatenate(x + [np.zeros(8000, np.float32)])))
    print(len(MIXED), "recordings")

asyncio.run(main())
