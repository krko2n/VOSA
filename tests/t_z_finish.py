"""The last checks: school PCs, offline, and what the whole run left on the PC."""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from harness import Outside, ROOT, check
from t_3_core import gpu
from t_7_web import test_search_model
from t_a_desktop import test_desktop_model
from t_4_chat import new


async def school(v, limit):
    """Chat, code, desktop control and web search with a smaller graphics card. The card may never hold more than that."""
    hw = (await v.get("state"))["hw"]
    check(hw["vram_mb"] == limit and hw["limited"], str(hw))
    peak, on = 0, True

    async def watch():
        nonlocal peak
        while on:
            peak = max(peak, await gpu())
            await asyncio.sleep(0.5)
    w = asyncio.create_task(watch())
    notes = []
    try:
        await new(v, model="auto", title="school chat")
        await v.say("Which river flows through Prague? One short sentence.")
        m = await v.done(600)
        check("vltava" in m["text"].lower(), m["text"][:200])
        notes.append(f"chat {m['meta'].get('speed')} tokens/s with {m['meta'].get('name')}")
        d = Path((await new_code(v)))
        r = subprocess.run([str(ROOT / "bin/python/python.exe"), "-m", "unittest"], cwd=d, capture_output=True, text=True)
        check(r.returncode == 0 and re.search(r"Ran [1-9]", r.stderr), f"the code works: {r.stderr[-300:]}")
        notes.append("code ok")
        await test_desktop_model(v)
        notes.append("desktop ok")
        await test_search_model(v)
        notes.append("search ok")
    finally:
        on = False
        await w
    check(peak <= limit, f"the card held {peak} MB, the school PC has {limit}")
    return f"{', '.join(notes)}; peak {peak} of {limit} MB"


async def new_code(v):
    c = await new(v, mode="code", model="auto", perm="yolo", title="school code")
    await v.say("Make add.py with a function add(a, b) and test_add.py with 1 unittest test, then run python -m unittest.")
    await v.done(1500, {"yellow": "Yes"})
    return (await v.get(f"chat?id={c}"))["folder"]


async def test_school_4(v):
    return await school(v, 4096)


async def test_school_8(v):
    return await school(v, 8192)


test_school_4.env, test_school_8.env = {"VOSA_VRAM_LIMIT_MB": "4096"}, {"VOSA_VRAM_LIMIT_MB": "8192"}
test_school_4.limit = test_school_8.limit = 3600


async def test_zz_offline(v):
    """Reads what the watch over the whole run saw (harness.Outside): every test before this one was watched."""
    c = await new(v, title="offline")
    await v.post("test_script", chat=c, calls=[{"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}])
    await v.say("Go")
    await v.done(60)
    await asyncio.sleep(3)
    check(not Outside.seen, f"connections that left this PC: { {f'{k[0]} to {k[1]}': t for k, t in Outside.seen.items()} }")
    return "no connection left this PC during the whole run"


async def test_zz_host(v):
    """A new host snapshot against the one from before the first line of VOSA. Changes that another program made are named in host-not-vosa.txt, each with its proof, and shown in the result; any other change fails."""
    snap = ROOT / "logs/snapshots/host-test.json"
    tools = ROOT.parent / "AgentStack/tools"
    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    r = await asyncio.to_thread(lambda: subprocess.run([*ps, str(tools / "snapshot-host.ps1"), str(snap)], capture_output=True, text=True, timeout=600))
    check(snap.exists(), r.stderr[-400:])
    r = await asyncio.to_thread(lambda: subprocess.run([*ps, str(tools / "compare-host.ps1"), str(ROOT / "logs/snapshots/host-00-start.json"), str(snap)], capture_output=True, text=True, timeout=300))
    out = (r.stdout + r.stderr).strip()
    (ROOT / "logs/snapshots/last-compare.txt").write_text(out, "utf8")
    if re.search(r"no differences|0 differences|identical", out, re.I):
        return "no differences from the snapshot before the build"
    known = [x.split(" | ", 1) for x in (ROOT / "tests/host-not-vosa.txt").read_text("utf8").splitlines() if " | " in x and x[0] != "#"]
    why = {x: next((w for r, w in known if re.fullmatch(r, re.sub(r"\s+", " ", x).strip())), None) for x in out.splitlines() if x.strip()}
    check(why and None not in why.values(), "the PC changed: " + "; ".join(x for x, w in why.items() if w is None)[:800])
    return "nothing from VOSA; made by other programs meanwhile: " + "; ".join(f"{list(why.values()).count(w)} x {w}" for w in dict.fromkeys(why.values()))
