"""How much time VOSA itself takes, apart from the models: chat storage, commands, search, attachments, opening a long chat. No model and no graphics card needed, nothing of yours is touched.
usage: python -X utf8 tools\\bench-speed.py [another VOSA folder]      the folder is for a comparison, for example an older copy"""
import asyncio
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
TMP = Path(tempfile.mkdtemp(prefix="vosa-speed-"))
os.environ.update(VOSA_DATA=str(TMP / "data"), VOSA_OUTPUT=str(TMP / "out"), VOSA_TEST="1")
sys.path.insert(0, str(ROOT / "server"))
WORDS = "the quick model reads a file and writes the answer with numbers tables code words and a plan for tomorrow".split()


def ms(f, n=15):
    """The middle of n runs, in milliseconds."""
    out = []
    for _ in range(n):
        t = time.perf_counter()
        f()
        out.append((time.perf_counter() - t) * 1000)
    return statistics.median(out)


def text(n, k=0):
    return " ".join(WORDS[(i * 7 + k) % len(WORDS)] for i in range(n))


class Box:
    """In place of the sandbox: a command that changes one file and takes no time."""
    async def call(self, op, on_stream=None, on_start=None, **a):
        if op == "command":
            Path(a["cwd"], "pkg0", "m0.py").write_text(f"x = {time.time()}\n", "utf8")
            return {"ok": True, "code": 0, "out": "ok", "timeout": False}
        return {"ok": True}


def fill(db, chats, each):
    for c in range(chats):
        cid = db.new_chat(title=f"Chat {c}")["id"]
        for i in range(each):
            db.add_message(cid, "assistant" if i % 2 else "user", text(120, c + i))
    return cid


async def main():
    import agent as agentmod
    import hw
    from db import DB
    (TMP / "data").mkdir(exist_ok=True)
    out = {}
    db = DB()
    fill(db, 100, 40)
    cid = db.new_chat(title="Long job", mode="code")["id"]
    db.add_message(cid, "user", "Do a long job")
    mid = db.add_message(cid, "assistant", "")
    llm = [{"role": "tool", "tool_call_id": str(i), "content": text(300, i)} for i in range(100)]
    blocks = [{"type": "step", "id": str(i), "text": "Read a file"} for i in range(100)] + [{"type": "text", "id": "t", "text": text(300)}]
    out["Save a running answer, 4,000 older messages"] = ms(lambda: db.save_message(mid, text(300), blocks, llm, {}))
    out["One small write to the database"] = ms(lambda: db.set("x", 1), 50)
    for i in range(60):
        db.add_message(cid, "assistant" if i % 2 else "user", text(200, i), blocks, llm)
    out["Read a long Code chat for the window"] = ms(lambda: db.messages(cid))

    proj = TMP / "out" / "proj"
    for d in range(50):
        (proj / f"pkg{d}").mkdir(parents=True)
        for f in range(40):
            (proj / f"pkg{d}" / f"m{f}.py").write_text("\n".join(f"def f{i}(a, b):\n    return a + b * {i}  # {WORDS[i % 19]}" for i in range(90)), "utf8")

    class Models:
        hw = {"ram_mb": 32000, "vram_mb": 0}
    a = agentmod.Agent(db, Models(), Box(), lambda *x: None)
    (TMP / "data").mkdir(exist_ok=True)

    class Pulse:
        phase, said = (lambda *x, **k: None), (lambda *x: None)
    a.pulse = Pulse()
    a.rewind = type("R", (), {"snap": lambda *x, **k: None})()
    db.set_chat(cid, folder=str(proj), perm="yolo")
    chat = db.chat(cid)
    turn = agentmod.Turn(a, chat, mid)

    async def allow(*x, **k):
        return True, "", False
    a.permit = allow
    took, stall = [], []
    for _ in range(6):
        gap, on = [0.0], True

        async def beat():
            t = time.perf_counter()
            while on:
                await asyncio.sleep(0.001)
                now = time.perf_counter()
                gap[0], t = max(gap[0], now - t), now
        w = asyncio.create_task(beat())
        await asyncio.sleep(0.01)
        t = time.perf_counter()
        await a._command(chat, turn, {"command": "echo ok"}, {})
        took.append((time.perf_counter() - t) * 1000)
        on = False
        await w
        stall.append(gap[0] * 1000)
    out["Around a command, project of 2,000 files: the first one"] = took[0]
    out["Around a command, project of 2,000 files: every later one"] = statistics.median(took[1:])
    out["  the window stands still during a later one"] = statistics.median(stall[1:])
    out["Search text in 2,000 files"] = ms(lambda: a._search_files(str(proj), {"text": "Zebra"}, str(proj)), 5)

    from docx import Document
    d = Document()
    for i in range(1500):
        d.add_paragraph(text(30, i))
    d.save(str(TMP / "long.docx"))
    from PIL import Image
    Image.effect_noise((3000, 2000), 60).convert("RGB").save(TMP / "photo.png")
    m = {"text": "look", "meta": {}, "blocks": [{"type": "file", "name": "long.docx", "path": str(TMP / "long.docx"), "kind": "file"}, {"type": "file", "name": "photo.png", "path": str(TMP / "photo.png"), "kind": "image"}]}
    a.user_content(m)
    out["Attached document and photo, at every later message"] = ms(lambda: a.user_content(m), 5)
    if hw.gpu_memory()[1]:
        out["Ask how full the graphics card is"] = ms(hw.gpu_memory, 10)
    if hasattr(db, "c"):
        db.c.close()
    return out


try:
    got = asyncio.run(main())
    print(json.dumps(got) if "--json" in sys.argv else "\n".join(f"{v:9.1f} ms  {k}" for k, v in got.items()))
finally:
    shutil.rmtree(TMP, ignore_errors=True)
