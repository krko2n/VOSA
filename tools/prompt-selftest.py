"""The global prompt as an update, without Windows and without a model: a stand-in for GitHub offers versions, VOSA's own code finds, checks, installs and takes them back.
python tools/prompt-selftest.py         needs aiohttp and psutil; everything it writes is in a temporary folder"""
import asyncio
import base64
import contextlib
import os
import re
import sys
import tempfile
from pathlib import Path

PORT = 18733
T = tempfile.mkdtemp()
os.environ.update(VOSA_DATA=T + "/data", VOSA_BINS=T + "/bins", VOSA_GITHUB=f"http://127.0.0.1:{PORT}", VOSA_HUB=f"http://127.0.0.1:{PORT}")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import aiohttp
from aiohttp import web

import prompt
import updates

served = {"text": None}
async def contents(req):
    if served["text"] is None:
        return web.Response(status=404)
    if served.get("raw"):
        return web.Response(text=served["raw"], content_type="application/json")
    return web.json_response({"content": base64.encodebytes(served["text"].encode()).decode(), "encoding": "base64"})

class Agent:
    @contextlib.asynccontextmanager
    async def alone(self):
        yield
    class gpu:
        locked = staticmethod(lambda: False)
class Db:
    d = {}
    def get(self, k): return self.d.get(k)
    def set(self, k, v): self.d[k] = v
class App:
    agent, db = Agent(), Db()
    class models:
        models = {}
    def emit(self, *a): pass

def ok(cond, what):
    print("ok  " if cond else "FAIL", what)
    if not cond: sys.exit(1)

async def main():
    a = web.Application(); a.router.add_get("/repos/krko2n/VOSA/contents/server/global-prompt.md", contents)
    r = web.AppRunner(a); await r.setup(); await web.TCPSite(r, "127.0.0.1", PORT).start()
    u = updates.Updates(App())
    u.copy_db = lambda: None
    base = re.sub(r"(?m)^version: .*", "version: 1", re.sub(r"(?m)^pending:.*", "pending:", prompt.FILE.read_text("utf8")))  # the real rules, as version 1 with nothing waiting, whatever their number is today
    prompt.FILE = Path(T) / "global-prompt.md"
    prompt.FILE.write_text(base, "utf8")
    async with aiohttp.ClientSession() as http:
        ok(await u.rules(http) == [], "no file on the server: nothing found")
        served["text"] = base
        ok(await u.rules(http) == [], "the same version is not offered")
        v2 = base.replace("version: 1", "version: 2").replace("## helper", "## helper\nName the file you read last.")
        served["text"] = v2.replace("\n", "\r\n")
        f = await u.rules(http)
        ok(len(f) == 1 and f[0]["to"] == "version 2" and "Name the file you read last." in f[0]["text"], "version 2 is found and its new rule is shown")
        u.put(found=f)
        ok("body" not in u.shown()["found"][0] and u.shown()["prompt"] == {"version": 1, "back": False}, "the window gets no body; version 1 in use")
        u.job = {}
        await u.run(["prompt"])
        ok(prompt.version() == 2 and "Name the file you read last." in prompt.part("helper") and u.s["result"]["done"] == ["Global prompt, version 2"] and not u.s["found"], "installed and in use")
        ok(u.shown()["prompt"] == {"version": 2, "back": True}, "going back is offered")
        v3 = v2.replace("version: 2", "version: 3").replace("Name the file", "Always name the file")
        served["text"] = v3
        u.put(found=await u.rules(http)); u.job = {}; await u.run(["prompt"])
        ok(prompt.version() == 3, "version 3 installed over 2")
        class Req:
            def __init__(s, d): s.d = d
            async def json(s): return s.d
        await u.post(Req({"do": "prompt_back"}))
        ok(prompt.version() == 2 and prompt.can_go_back() and u.s["result"] is None, "back gives version 2, and no card says that 3 works")
        ok((await u.rules(http))[0]["to"] == "version 3", "3 is still found")
        u.put(found=await u.rules(http))
        ok(u.shown()["card"] == [], "but its card stays away after going back")
        await u.post(Req({"do": "prompt_back"}))
        ok(prompt.version() == 1 and not prompt.can_go_back() and "Name the file" not in prompt.part("helper"), "back again gives the file that came with VOSA")
        try:
            await u.post(Req({"do": "prompt_back"})); ok(False, "a third back is refused")
        except ValueError:
            ok(True, "a third back is refused")
        for bad, why in ((v2 + "x" * 9000, "too long"), (v2.replace("## helper", "## secret"), "unknown section"), (v2.replace("Name the", "Name\u202e the"), "hidden characters"),
                         (v2.replace("## helper", "## helper\n" + "word " * 100), "over the size limit"), ("no header at all", "no header"), (base.replace("version: 1", "version: two"), "no version number")):
            served["text"] = bad
            try:
                await u.rules(http); ok(False, f"refused: {why}")
            except ValueError as e:
                ok(True, f"refused: {why} ({str(e)[:60]})")
        served["text"] = v2.replace("version: 2", "version: 9").replace("pending:", "pending: helper-x").replace("## helper\nName", "## helper\n[helper-x] Name")
        f = await u.rules(http)
        ok("Name the file" not in f[0]["text"] and "stay as they are" in f[0]["text"], "an idea that still waits is not announced")
        u.put(found=f); u.job = {}; await u.run(["prompt"])
        ok(prompt.version() == 9 and "Name the file" not in prompt.part("helper"), "and not sent after the install")
        # planned for the night with version 10 seen; then version 11 appears: it must not be installed unseen
        updates.FAKE, updates.Updates.free = True, staticmethod(lambda: True)
        App.agent.tasks = {}
        v10 = base.replace("version: 1", "version: 10").replace("## helper", "## helper\nPlanned rule ten.")
        served["text"] = v10
        u.put(found=await u.rules(http))
        await u.post(Req({"do": "schedule", "ids": ["prompt"]}))
        served["text"] = v10.replace("version: 10", "version: 11").replace("rule ten", "rule eleven")
        u.put(found=await u.rules(http), plan={**u.s["plan"], "at": 1})
        import time
        u.put(plan={**u.s["plan"], "at": time.time() - 5}, last=time.time())
        clock = asyncio.create_task(u.clock())
        await asyncio.sleep(2.5)
        ok(prompt.version() == 9 and u.s["plan"] is None and u.shown()["card"] == ["prompt"], "a version that came after the plan is not installed unseen, and its card is there")
        u.put(found=await u.rules(http))
        await u.post(Req({"do": "schedule", "ids": ["prompt"]}))
        u.put(plan={**u.s["plan"], "at": time.time() - 5})
        await asyncio.sleep(2.5)
        clock.cancel()
        ok(prompt.version() == 11, "the planned version he saw is installed at night")
        u.build = 100
        for shape in ("[]", "null", '"text"', '{"content": null}', '{"content": 5}'):
            served["raw"] = shape
            try:
                await u.rules(http); ok(False, f"an answer of the wrong shape is refused: {shape}")
            except ValueError:
                ok(True, f"an answer of the wrong shape is refused: {shape}")
        served["raw"] = None
        try:
            prompt.install(base.replace("version: 1", "version: 9")); ok(False, "a version that is not newer is not installed")
        except ValueError:
            ok(True, "a version that is not newer is not installed")
        for bad, why in (("[Sources] x", "capital letters in a name"), ("- [sources] x", "a name not at the start"), ("[sources]x", "no space after a name"), ("### sub", "another heading"), ("a\u00adb", "soft hyphen"), ("a\u2028b", "line separator"), ("\u043e", "a look-alike letter")):
            try:
                prompt.check(base.replace("version: 1", "version: 20").replace("## helper", "## helper\n" + bad)); ok(False, f"refused: {why}")
            except ValueError:
                ok(True, f"refused: {why}")
        twice = "---\nversion: 30\npending: x\r---\rpending: sources\n---\n## always\n[sources] SECRET\n"
        try:
            prompt.check(twice); ok(False, "refused: a lone carriage return")
        except ValueError:
            ok(True, "refused: a lone carriage return")
        served["text"] = "no header at all"
        wrong = await u.look()
        ok(any(w.startswith("rules") for w in wrong), f"a broken file is reported by look: {wrong}")
    await r.cleanup()
asyncio.run(main())
