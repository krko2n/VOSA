"""The update card with a stand-in engine: found, put off, planned, failed and taken back, done, undone. No model, no internet."""
import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from harness import ROOT, SLOT, check

PORT = 11790 + SLOT
MODELS = ROOT.parent / "Models" / "LLM"
T = ROOT / "temp" / f"updates{SLOT or ''}"
DIRS = ("llama-cuda13", "llama-cuda12", "llama-vulkan", "llama-cpu", "cudart13", "cudart12")
NAMES = {"llama-cuda13": "llama-b{}-bin-win-cuda-13.5-x64.zip", "llama-cuda12": "llama-b{}-bin-win-cuda-12.4-x64.zip", "llama-vulkan": "llama-b{}-bin-win-vulkan-x64.zip", "llama-cpu": "llama-b{}-bin-win-cpu-x64.zip",
         "cudart13": "cudart-llama-bin-win-cuda-13.5-x64.zip", "cudart12": "cudart-llama-bin-win-cuda-12.4-x64.zip"}
WEB, HITS, STATE = {}, [], {"releases": [], "tree": [], "top": [], "new": []}


class Hub(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        HITS.append((self.path, dict(self.headers)))
        d = json.dumps(STATE["releases"]).encode() if path.endswith("/releases") else json.dumps(STATE["top"]).encode() if path == "/api/models" else json.dumps(STATE["new"] if "Shiny" in path else STATE["tree"]).encode() if path.startswith("/api/models/") else WEB.get(path)
        self.send_response(200 if d is not None else 404)
        self.send_header("Content-Length", str(len(d or b"")))
        self.end_headers()
        self.wfile.write(d or b"")

    def log_message(self, *a):
        pass


def release(n, answer="Paris", wrong=False, without=None):
    """One release the way GitHub describes it, with archives of the stand-in."""
    assets = []
    for d in DIRS:
        if d == without:
            continue
        b, name = io.BytesIO(), NAMES[d].format(n)
        with zipfile.ZipFile(b, "w") as z:
            if d.startswith("llama"):
                z.write(T / "llama-server.exe", "llama-server.exe")
                z.writestr("build.txt", str(n))
                z.writestr("answer.txt", answer)
            else:
                z.writestr("cudart64.dll", f"runtime {n}")
        WEB[f"/dl/{n}/{name}"] = b.getvalue()
        sha = hashlib.sha256(b.getvalue() + (b"x" if wrong else b"")).hexdigest()
        assets.append({"name": name, "size": len(b.getvalue()), "digest": "sha256:" + sha, "browser_download_url": f"http://127.0.0.1:{PORT}/dl/{n}/{name}"})
    return {"tag_name": f"b{n}", "published_at": "2026-01-01T00:00:00Z", "assets": assets}


def prepare():
    shutil.rmtree(T, ignore_errors=True)
    (T / "models" / "tiny").mkdir(parents=True)
    csc = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    r = subprocess.run([str(csc), "/nologo", "/optimize+", f"/out:{T / 'llama-server.exe'}", str(ROOT / "tests" / "fake-engine.cs")], capture_output=True, text=True)
    check(r.returncode == 0, r.stdout)
    for d in DIRS:
        (T / "bins" / d).mkdir(parents=True)
        if d.startswith("llama"):
            shutil.copy(T / "llama-server.exe", T / "bins" / d)
            (T / "bins" / d / "build.txt").write_text("100")
            (T / "bins" / d / "answer.txt").write_text("Paris")
    with open(ROOT / "cache/testmodels/Qwen3-0.6B-Q8_0.gguf", "rb") as f:
        head = f.read(12_000_000)
    (T / "models/tiny/tiny.gguf").write_bytes(head)
    WEB["/test/tiny/resolve/main/tiny.gguf"] = head + b"corrected"
    STATE["tree"] = [{"path": "tiny.gguf", "size": len(head), "lfs": {"oid": hashlib.sha256(head).hexdigest()}}]
    (T / "origins.json").write_text(json.dumps({"tiny": {"repo": "test/tiny", "files": {"tiny.gguf": {"path": "tiny.gguf", "size": len(head), "sha256": hashlib.sha256(head).hexdigest()}}}}))
    STATE["releases"] = [release(400, without="llama-cpu"), release(300)]
    if not getattr(prepare, "up", None):
        prepare.up = ThreadingHTTPServer(("127.0.0.1", PORT), Hub)
        threading.Thread(target=prepare.up.serve_forever, daemon=True).start()


def number(d="llama-cuda13"):
    return (T / "bins" / d / "build.txt").read_text()


async def test_updates(v):
    await v.post("settings", updates={"auto": False})
    prepare()
    await v.post("settings", updates={})
    await v.stop()
    HITS.clear()  # only what the fresh start asks counts
    await v.start()
    p = v.page
    looks = lambda: sum("/releases" in h[0] for h in HITS)

    async def ended():
        for _ in range(240):
            u = await v.get("updates")
            if not u["job"] and u["result"]:
                return u["result"]
            await asyncio.sleep(.25)
        raise AssertionError(f"the update does not end: {u}")
    await p.wait_for_selector('.upd[data-state="new"]', timeout=20000)  # it has looked by itself
    check(looks() == 1, f"{looks()} looks")
    text = await p.locator(".upd").inner_text()
    check("build 100 to build 300" in text and "400" not in text, f"the newest complete build is offered: {text}")
    card, foot = await p.locator(".upd").bounding_box(), await p.locator(".side-foot").bounding_box()
    check(card["y"] + card["height"] <= foot["y"] + 1 and foot["y"] + foot["height"] <= await p.evaluate("innerHeight") + 1, f"above the name, not over it: {card} {foot}")
    await v.shot("update-card")
    await p.click('.upd [data-update="details"]')
    await p.wait_for_selector("#upd-list .upd-row")
    await asyncio.sleep(.4)
    await v.shot("update-details")
    await p.click('.dlg button:has-text("Cancel")')
    # put off, and back again only for something newer
    await p.click('.upd [data-update="later"]')
    await p.wait_for_selector(".upd", state="detached")
    await v.post("updates", do="look")
    check(await p.locator(".upd").count() == 0, "it comes back although it was put off")
    STATE["releases"] = [release(301, answer="Berlin")]
    await v.post("updates", do="look")
    await p.wait_for_selector('.upd[data-state="new"]')
    # planned for the night: waits while somebody is here, runs when nobody is
    await p.click('.upd [data-update="schedule"]')
    await p.wait_for_selector('.upd[data-state="planned"]')
    u = await v.get("updates")
    check(time.localtime(u["plan"]["at"]).tm_hour == 3 and 0 < u["plan"]["at"] - time.time() <= 90000, str(u["plan"]))
    await v.shot("update-planned")
    s = (await v.get("settings"))["updates"]
    await v.post("settings", updates={**s, "plan": {"ids": ["engine"], "at": time.time() - 5}})
    await asyncio.sleep(3)
    check(not (await v.get("updates"))["job"] and number() == "100", "it runs although somebody is at the PC")
    await v.post("load", model="tiny", ctx=8192)
    (T / "bins" / "free.txt").write_text("")
    r = await ended()  # this build gives a wrong answer
    check(r["bad"] and "Berlin" in r["bad"][0] and "old one is back" in r["bad"][0] and number() == "100" == number("llama-cpu"), f"{r} {number()}")
    check((await v.get("state"))["slots"]["main"]["model"] == "tiny", "the model from before is loaded again")
    await p.wait_for_selector('.upd[data-state="failed"]')
    await v.shot("update-failed")
    (T / "bins" / "free.txt").unlink()
    # a file that is not what was published
    STATE["releases"] = [release(302, wrong=True)]
    await v.post("updates", do="look")
    await v.post("updates", do="now", ids=["engine"])
    r = await ended()
    check("does not match its published SHA-256" in r["bad"][0] and number() == "100", str(r))
    # and one that works, by the button on the card
    await v.post("chat", title="before the update")  # without a chat there is nothing to copy
    STATE["releases"] = [release(303)]
    await v.post("updates", do="seen")
    await v.post("updates", do="look")
    at_once = await p.evaluate("""() => { document.querySelector('.upd[data-state="new"] [data-update="now"]').click(); return document.querySelector('.upd').dataset.state; }""")
    check(at_once == "running", f"the card answers the click before the server does: {at_once}")
    r = await ended()
    check(r["done"] == ["Model engine (llama.cpp), build 303"] and not r["bad"] and all(number(d) == "303" for d in DIRS[:4]), f"{r}")
    await p.wait_for_selector('.upd[data-state="done"]')
    await v.shot("update-done")
    check((ROOT / "temp" / f"test-data{SLOT or ''}" / "copy.zip").exists(), "the chats were copied first")
    check((await v.get("state"))["slots"]["main"]["model"] == "tiny", "the model is loaded again")
    # settings: look, switch off, go back
    await p.click('.upd [data-update="seen"]')
    await p.click("#settings")
    await p.click('[data-setting="updates"]')
    await p.click("#upd-look")
    await p.wait_for_selector("text=Everything is up to date")
    await v.shot("update-settings")
    await p.click('[data-update="back"]')
    await p.wait_for_selector("text=The old engine is back")
    check(number() == "100" and (await v.get("updates"))["old"] is None, "back at the old build")
    # an update replaces: the engine of before goes by itself after a day, and so does a download that nothing needs
    old, rest = T / "bins/.old", T / "bins/cache/updates/gone-7"
    for d in (old, rest):
        d.mkdir(parents=True, exist_ok=True)
    (old / "version.json").write_text('{"build": 99}')
    await asyncio.sleep(2.5)
    check(old.exists() and (await v.get("updates"))["old"] == 99 and not rest.exists(), "the old engine stays on the first day, the leftover goes")
    os.utime(old / "version.json", (time.time() - 90000,) * 2)
    await asyncio.sleep(2.5)
    check(not old.exists() and (await v.get("updates"))["old"] is None, "after a day it is deleted")
    # a model whose maker corrected the file
    new = WEB["/test/tiny/resolve/main/tiny.gguf"]
    STATE["releases"], STATE["tree"] = [], [{"path": "tiny.gguf", "size": len(new), "lfs": {"oid": hashlib.sha256(new).hexdigest()}}]
    u = await v.post("updates", do="look")
    check([f["id"] for f in u["found"]] == ["tiny"], str(u["found"]))
    await v.post("updates", do="now")
    r = await ended()
    check(r["done"] == ["tiny"] and (T / "models/tiny/tiny.gguf").read_bytes() == new and [x.name for x in (T / "models/tiny").iterdir()] == ["tiny.gguf"], f"{r} {list((T / 'models/tiny').iterdir())}")
    check(not (await v.post("updates", do="look"))["found"], "the same file is offered again")
    # a new model is suggested: only one that is known to the engine, new, much used and not here yet
    day = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 5 * 86400))
    x = lambda n, **k: {"id": f"unsloth/{n}-GGUF", "createdAt": day, "downloads": 2_000_000, "pipeline_tag": "text-generation", "gguf": {"architecture": "shiny"}, "tags": ["license:mit"], **k}
    STATE["top"] = [x("Unknown-9B", gguf={"architecture": "alien"}), x("Old-9B", createdAt="2025-01-01T00:00:00.000Z"), x("Rare-9B", downloads=50), x("Shiny-9B")]
    STATE["new"] = [{"path": p_, "size": s, "lfs": {"oid": hashlib.sha256(new).hexdigest()}} for p_, s in (("Shiny-9B-UD-Q4_K_XL.gguf", len(new)), ("Shiny-9B-BF16.gguf", 10**12))]
    WEB["/unsloth/Shiny-9B-GGUF/resolve/main/Shiny-9B-UD-Q4_K_XL.gguf"] = new
    (T / "bins/llama-cuda13/llama.dll").write_bytes(b"..qwen3\0shiny\0..")
    u = await v.post("updates", do="look")
    check([f["name"] for f in u["found"]] == ["Shiny-9B"] and "2.0 million" in u["found"][0]["text"], str(u["found"]))
    await v.home()
    await v.post("updates", do="seen")
    await p.wait_for_selector('.upd[data-state="new"] >> text=Get it')
    await v.shot("update-new-model")
    await p.click('.upd [data-update="now"]')
    r = await ended()
    check(r["done"] == ["Shiny-9B"] and any(m["id"] == "shiny-9b-ud-q4_k_xl" for m in (await v.get("state"))["models"]), f"{r}")
    check(not (await v.post("updates", do="look"))["found"], "a model that is here is suggested")
    # closed while a new version was being tested: the one before is back at the next start
    await v.post("updates", do="seen")
    tiny, was = T / "models/tiny/tiny.gguf", (T / "models/tiny/tiny.gguf").read_bytes()
    n = looks()
    await v.post("updates", do="auto", on=False)
    await v.post("settings", **{"updates.undo": [[os.path.relpath(tiny, MODELS), os.path.relpath(tiny, MODELS) + ".old"]]})
    await v.stop()
    tiny.rename(tiny.with_name("tiny.gguf.old"))
    tiny.write_bytes(was + b"untested")
    await v.start(fresh=False)
    p = v.page
    check(tiny.read_bytes() == was and [x.name for x in tiny.parent.iterdir()] == ["tiny.gguf"] and "closed" in (await v.get("updates"))["result"]["bad"][0], "an update that was cut off is taken back")
    (T / "bins/.old/llama-cpu").mkdir(parents=True)
    (T / "bins/.old/llama-cpu/build.txt").write_text("77")
    await v.post("settings", **{"updates.undo": "engine"})
    await v.restart()
    p = v.page
    check(number("llama-cpu") == "77" and not (T / "bins/.old").exists() and (await v.get("settings"))["updates.undo"] is None, "and so is a new engine")
    await v.post("updates", do="seen")
    s = (await v.get("settings"))["updates"]
    await v.post("settings", updates={**s, "last": 0})
    await asyncio.sleep(3)
    check(looks() == n, "it looks although that is switched off")
    told = {k: x for _, h in HITS for k, x in h.items() if k not in ("Host", "Accept", "Accept-Encoding", "Range")}
    check(told == {"User-Agent": "update-check"} and all(h[0].startswith(("/repos/ggml-org/llama.cpp/releases", "/repos/krko2n/VOSA/contents/server/global-prompt.md", "/api/models?author=unsloth", "/api/models/test/tiny/tree", "/api/models/unsloth/Shiny-9B-GGUF/tree", "/dl/", "/test/tiny/", "/unsloth/Shiny-9B-GGUF/")) for h in HITS), f"what goes out: {told} {sorted({h[0] for h in HITS})}")
    await v.home()
    return "looked by itself once, card above the name; put off, planned, waited for a free PC; a bad build and a wrong file were taken back; a good one stayed, going back works; a corrected model replaced; a new model suggested and added"


test_updates.env = {"VOSA_BINS": str(T / "bins"), "VOSA_GITHUB": f"http://127.0.0.1:{PORT}", "VOSA_HUB": f"http://127.0.0.1:{PORT}", "VOSA_ORIGINS": str(T / "origins.json"), "VOSA_MODELS_NEW": str(T / "models")}
test_updates.fresh = True
