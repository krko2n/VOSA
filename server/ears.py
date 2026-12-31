"""Jarvis's ears and mouth: the microphone, the wake word and the speakers, straight from Windows (winmm), without another program.
Before "Hey Jarvis" only the last two seconds of sound exist, in memory. A self-test never opens the microphone or the speakers: it hands in its own sound."""
import collections
import ctypes
import ctypes.wintypes as wt
import io
import os
import re
import threading
import time
import wave

import numpy as np

from paths import BIN

TEST = bool(os.environ.get("VOSA_TEST"))
RATE, STEP = 16000, 1280  # 80 ms pieces: the wake word model counts in them
PAUSE, BREATH, MORE, WAIT, MOST = 0.7, 2.0, 1.7, 5.0, 40.0  # seconds: quiet after which he starts to understand what was said so far; quiet that ends an order; so much more when it is only half a sentence; silence after the wake word; longest order
SURE = 0.5  # score of the wake word model


class Format(ctypes.Structure):
    _fields_ = [("tag", wt.WORD), ("channels", wt.WORD), ("rate", wt.DWORD), ("bytes", wt.DWORD), ("align", wt.WORD), ("bits", wt.WORD), ("extra", wt.WORD)]


class Header(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("size", wt.DWORD), ("used", wt.DWORD), ("user", ctypes.c_size_t), ("flags", wt.DWORD), ("loops", wt.DWORD), ("next", ctypes.c_void_p), ("more", ctypes.c_size_t)]


class InCaps(ctypes.Structure):
    _fields_ = [("maker", wt.WORD), ("product", wt.WORD), ("version", wt.DWORD), ("name", wt.WCHAR * 32), ("formats", wt.DWORD), ("channels", wt.WORD), ("reserved", wt.WORD)]


mm = ctypes.WinDLL("winmm")
k32 = ctypes.WinDLL("kernel32")
k32.CreateEventW.restype = wt.HANDLE
k32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
k32.CloseHandle.argtypes = [wt.HANDLE]
for n in ("waveIn", "waveOut"):
    getattr(mm, n + "Open").argtypes = [ctypes.POINTER(ctypes.c_void_p), wt.UINT, ctypes.POINTER(Format), ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
    for f in ("PrepareHeader", "UnprepareHeader"):
        getattr(mm, n + f).argtypes = [ctypes.c_void_p, ctypes.POINTER(Header), wt.UINT]
    for f in ("Reset", "Close"):
        getattr(mm, n + f).argtypes = [ctypes.c_void_p]
mm.waveInAddBuffer.argtypes = mm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(Header), wt.UINT]
mm.waveInStart.argtypes = [ctypes.c_void_p]
mm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(InCaps), wt.UINT]
MAPPER, BY_EVENT, MAPPED, DONE = 0xFFFFFFFF, 0x50000, 4, 1


def microphones():
    """Names of the microphones that Windows knows (it cuts them after 31 letters). Asking for a name records nothing."""
    out = []
    for i in range(0 if TEST else mm.waveInGetNumDevs()):
        c = InCaps()
        if not mm.waveInGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)):
            out.append(c.name)
    return out


def to_wav(x, rate=RATE):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


class Wake:
    """The wake word model from LiveKit (Apache-2.0): one step for 80 ms of sound, about 1 ms of one processor core."""

    def __init__(self, path=None):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = o.inter_op_num_threads = 1
        if not path and not (BIN / "wake" / "hey_jarvis.onnx").exists():  # else the words of the library, with an error number
            raise RuntimeError("the file bin\\wake\\hey_jarvis.onnx is missing. SETUP.md says where to get it.")
        self.s = ort.InferenceSession(str(path or BIN / "wake" / "hey_jarvis.onnx"), o, providers=["CPUExecutionProvider"])
        self.names = [x.name.removesuffix("_out") for x in self.s.get_outputs()[1:]]
        self.state = {i.name: np.zeros(i.shape, np.int64 if "int64" in i.type else np.float32) for i in self.s.get_inputs() if i.name != "chunk"}
        for _ in range(25):  # two seconds of silence: where every stream starts
            self.step(np.zeros(STEP, np.float32))
        self.fresh = self.state

    def step(self, x):
        r = self.s.run(None, {"chunk": x[None].astype(np.float32), **self.state})
        self.state = dict(zip(self.names, r[1:]))
        return float(r[0].reshape(-1)[0])

    def reset(self):
        self.state = self.fresh


class Ears:
    """States: off (microphone closed), wait (only the wake word counts, also while Jarvis speaks), hear (an order is spoken)."""

    def __init__(self, woke, order, level, failed=print, alone=None, draft=lambda x: None):
        self.woke, self.order, self.level, self.failed, self.alone, self.draft = woke, order, level, failed, alone, draft  # called from the sound thread
        self.called = False  # by his name, and nothing was said after it yet
        self.least = 0.0025  # what is quieter than this is never a word
        self.breath, self.early, self.enough, self.half = BREATH, None, None, None  # early: what was said up to a pause; enough, half: the same again when nothing more has to come, or something surely does
        self.state, self.word, self.device = "off", True, None
        self.wake = self.thread = None
        self.end = threading.Event()
        self.feed, self.real = collections.deque(), False  # self-tests put their sound here; real: as fast as a person speaks
        self.last = collections.deque(maxlen=25)  # two seconds
        self.floor, self.top, self.parts, self.t0, self.quiet, self.run, self.talking, self.patience, self.waited = 0.004, 0, [], 0, 0, 0, False, WAIT, 0

    # ---------- the microphone ----------
    def start(self, device=None, word=True):
        self.word = word
        if self.thread and self.thread.is_alive():
            if device == self.device:
                return
            self.stop()
        if self.wake is None:
            self.wake = Wake()
        self.device, self.state = device, "wait"
        self.end.clear()
        self.thread = threading.Thread(target=self._fed if TEST else self._run, daemon=True, name="ears")
        self.thread.start()

    def stop(self):
        self.end.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(3)
        self.thread, self.state = None, "off"
        self.last.clear()

    def _fed(self):
        silence = np.zeros(STEP, np.float32)
        while not self.end.is_set():
            self._step(self.feed.popleft() if self.feed else silence)
            time.sleep(0.004 if (self.feed or self.state == "hear") and not self.real else 0.078)  # silence comes as fast as from a microphone, else its cost would look four times higher

    def _run(self):
        h, ev = ctypes.c_void_p(), k32.CreateEventW(None, False, False, None)
        names = microphones()
        dev = names.index(self.device) if self.device in names else MAPPER
        fmt = Format(1, 1, RATE, RATE * 2, 2, 16, 0)
        err = mm.waveInOpen(ctypes.byref(h), dev, ctypes.byref(fmt), ev, 0, BY_EVENT | (0 if dev == MAPPER else MAPPED))
        if err:
            k32.CloseHandle(ev)
            self.state = "off"
            self.failed("Windows does not give me the microphone. Is one connected, and is it allowed for desktop apps in the privacy settings?" if err in (2, 4, 6) else f"The microphone does not open (error {err}).")
            return
        size, bufs = ctypes.sizeof(Header), []
        for _ in range(6):
            raw = ctypes.create_string_buffer(STEP * 2)
            hd = Header(ctypes.cast(raw, ctypes.c_void_p), STEP * 2)
            mm.waveInPrepareHeader(h, ctypes.byref(hd), size)
            mm.waveInAddBuffer(h, ctypes.byref(hd), size)
            bufs.append((hd, raw))
        mm.waveInStart(h)
        silent = 0
        try:
            while not self.end.is_set():
                if k32.WaitForSingleObject(ev, 1000) and (silent := silent + 1) > 5:  # unplugged: Windows sends nothing any more
                    self.state = "off"
                    self.failed("The microphone is gone.")
                    return
                while bufs[0][0].flags & DONE:
                    silent = 0
                    hd, raw = bufs.pop(0)
                    x = np.frombuffer(raw.raw[:hd.used], "<i2").astype(np.float32) / 32768
                    hd.flags &= ~DONE
                    mm.waveInAddBuffer(h, ctypes.byref(hd), size)
                    bufs.append((hd, raw))
                    if len(x) == STEP:
                        self._step(x)
        finally:
            mm.waveInReset(h)
            for hd, _ in bufs:
                mm.waveInUnprepareHeader(h, ctypes.byref(hd), size)
            mm.waveInClose(h)
            k32.CloseHandle(ev)

    # ---------- what is heard ----------
    def listen(self, patience=WAIT, on=False):
        """An order comes now, without the wake word: the key, a click, or an answer to Jarvis's question. on: the sentence goes on, so what was said since its first half counts too."""
        tail = list(self.last) if on else []
        self.parts, self.t0, self.quiet, self.run, self.top, self.patience, self.waited, self.early, self.enough, self.half = tail, time.time(), 0, 0, 0, patience, 0, None, None, None
        self.talking = sum(float(np.sqrt((x ** 2).mean())) > max(self.least, self.floor * 2.6) for x in tail) * STEP / RATE > 0.15
        self.state, self.called = "hear", False

    def _said(self):
        """Everything up to now, without the long silence at its end: out of silence the hearing makes words."""
        n = int((self.quiet - 0.4) * RATE / STEP)
        return np.concatenate(self.parts[:-n] if 0 < n < len(self.parts) else self.parts)

    def _step(self, x):
        s = self.state
        r = float(np.sqrt((x ** 2).mean()))
        if s == "wait":
            self.floor = min(0.02, self.floor * 0.97 + r * 0.03) if r < self.floor * 3 else self.floor * 1.003
            self.last.append(x)
            if self.word and self.wake.step(x) > SURE:
                self.wake.reset()
                tail = list(self.last)[-17:]  # with his whole name: half of it would be heard as another word
                self.listen()
                self.parts, self.called = tail, self.alone is not None
                self.last.clear()
                self.woke()
            return
        self.parts.append(x)
        if not self.talking:  # the silence before the first word: only its end belongs to the order, else a minute of it would go to the hearing
            del self.parts[:-25]
            if self.run == 0:
                self.floor = min(0.02, self.floor * 0.97 + r * 0.03) if r < self.floor * 3 else self.floor * 1.003
        sec = STEP / RATE
        self.run = self.run + sec if r > max(self.least, self.floor * 2.6, self.top * 0.07) else 0  # a breath is much quieter than the words before it
        self.level(r)
        if self.run > (0.2 if self.quiet and self.talking else 0.15):  # one or two steps alone are a click of the mouse or a key: that does not make a pause longer
            self.talking, self.quiet, self.early, self.top = True, 0, None, max(self.top * 0.98, r)
        else:
            self.quiet += sec
        self.waited += 0 if self.talking else sec
        # Measured on 30 Dec 2026 with 6 voices at 2 speeds: his name ends at most one step after it was recognised, "stop" right behind it is two steps or more, an order comes within 0.3 s.
        if self.called and not self.talking and (self.quiet > PAUSE or self.waited > 2):  # 2 s: clicks of a mouse are neither silence nor words
            self.state, self.called, self.parts = "wait", False, []
            self.wake.reset()
            self.last.clear()
            self.alone()
            return
        long = len(self.parts) * sec
        if self.talking and self.quiet > PAUSE and self.early is None:
            self.early = self._said()
            self.draft(self.early)
        same = lambda x: x is not None and x is self.early
        if self.talking and (self.quiet > self.breath + MORE * same(self.half) and self.run == 0 or same(self.enough)) or long > MOST or not self.talking and self.waited > self.patience:
            said, self.parts = (self._said() if self.early is None else self.early) if self.talking else None, []
            self.state = "wait"
            self.wake.reset()
            self.last.clear()
            self.order(said)


class Mouth:
    """Plays one sentence after the other. A self-test gets the sentences in a list, and nothing is played."""

    def __init__(self):
        self.halt, self.played, self.muted = threading.Event(), [], False

    def play(self, wav):
        """Blocks until the sound has ended or stop() was called. True when it was played to the end."""
        self.halt.clear()
        with wave.open(io.BytesIO(wav)) as w:
            rate, pcm = w.getframerate(), w.readframes(w.getnframes())
        if TEST or self.muted:
            self.played.append(wav)
            return not self.halt.wait(0.05)
        h, ev = ctypes.c_void_p(), k32.CreateEventW(None, False, False, None)
        fmt = Format(1, 1, rate, rate * 2, 2, 16, 0)
        if mm.waveOutOpen(ctypes.byref(h), MAPPER, ctypes.byref(fmt), ev, 0, BY_EVENT):
            k32.CloseHandle(ev)
            return True  # no loudspeaker: the words are in the bubble
        raw = ctypes.create_string_buffer(pcm, len(pcm))
        hd, size = Header(ctypes.cast(raw, ctypes.c_void_p), len(pcm)), ctypes.sizeof(Header)
        try:
            mm.waveOutPrepareHeader(h, ctypes.byref(hd), size)
            mm.waveOutWrite(h, ctypes.byref(hd), size)
            t = time.time() + len(pcm) / rate / 2 + 3
            while not hd.flags & DONE and time.time() < t:
                k32.WaitForSingleObject(ev, 60)
                if self.halt.is_set():
                    mm.waveOutReset(h)
                    return False
            return True
        finally:
            mm.waveOutReset(h)
            mm.waveOutUnprepareHeader(h, ctypes.byref(hd), size)
            mm.waveOutClose(h)
            k32.CloseHandle(ev)

    def stop(self):
        self.halt.set()


NAME = re.compile(r"^(?P<before>.{0,48}?)\b(?:hey|hej)?(?:jarvis|jarvi[cs]e?s?|jarves|jervis|d[\u017ez]\u00e1rvis\w*|d[\u017ez]arvis\w*|charvis|garvis|travis)\b['\u2019s]*\W*", re.I | re.S)
