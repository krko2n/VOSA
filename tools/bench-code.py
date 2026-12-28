"""The same 12 coding jobs through VOSA itself; checks that the models never see decide. For models, and for changes of the harness.
Usage: python -X utf8 -I tools/bench-code.py <model id> [runs=3] [label=new] [off=think,verify] [think=medium] [ctx=65536] [jobs=order,semver or hard] [start=2: adds runs from this number on]   Results: logs/bench-runs.json"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "server"), str(ROOT / "tools")]
from bench_hard import HARD  # noqa: E402
from bench_more import MORE  # noqa: E402
from bench_deep import DEEP, clear, ready  # noqa: E402
from bench_poly import POLY  # noqa: E402
from bench_jobs import JOBS  # noqa: E402
from harness import OUT, Vosa  # noqa: E402
from bench_idle import look  # noqa: E402

LIMIT = int(os.environ.get("BENCH_LIMIT") or 900)  # seconds for one job
LABEL, CTX = "", 32768


async def job(v, model, name, think=""):
    task, files, test = DEEP[name] if name in DEEP else {**JOBS, **HARD, **MORE, **POLY}[name]
    d = OUT / f"bench-{name}"
    clear(d)
    d.mkdir(parents=True, exist_ok=True)
    for n, t in files.items():
        (d / n).parent.mkdir(parents=True, exist_ok=True)
        (d / n).write_text(t, "utf8", newline="")
    if name in DEEP:
        ready(d)
    c = await v.post("chat", mode="code", model=model, perm="yolo", folder=str(d), ctx=CTX, **({"thinking": think} if think else {}))
    t0 = time.time()
    await v.post("send", chat=c["id"], text=task)
    asked = 0
    while (state := (await v.get(f"chat?id={c['id']}"))["state"]) in ("working", "needs you") and time.time() - t0 < LIMIT:
        if state == "needs you":  # nobody is there: a protected action is not allowed, any other question gets the recommended answer
            q = next((b for b in reversed((await v.get(f"messages?chat={c['id']}"))[-1]["blocks"]) if b["type"] == "question" and not b.get("answer")), None)
            if q:
                o = q.get("options") or [{"id": "no"}]
                await v.post("answer", id=q["id"], value=next((x["id"] for x in o if x["id"] in ("deny", "no")), o[-1]["id"]) if q["color"] == "red" else next((x["id"] for x in o if x.get("main")), o[0]["id"]))
                asked += 1
        await asyncio.sleep(1)
    sec = time.time() - t0
    if sec >= LIMIT:
        await v.post("stop", chat=c["id"])
        await asyncio.sleep(3)
    good, n, why = grade(d, test)
    msgs = await v.get(f"messages?chat={c['id']}")
    (ROOT / "logs" / "bench-traces").mkdir(exist_ok=True)
    (ROOT / "logs" / "bench-traces" / f"{LABEL}-{name}-{time.strftime('%d-%H%M')}.json").write_text(json.dumps({"meta": msgs[-1]["meta"], "seconds": round(sec), "blocks": [{k: x[k] for k in ("type", "kind", "text", "seconds") if k in x} for x in msgs[-1]["blocks"]], "history": (await v.get(f"test_prompt?chat={c['id']}"))["history"]}, indent=1, ensure_ascii=False), "utf8")  # what the model saw and did, to find out why a job went wrong
    last = msgs[-1]
    return {"good": good, "of": n, "seconds": round(sec), "speed": last["meta"].get("speed"), "steps": sum(b["type"] == "step" for b in last["blocks"]), "why": why, "asked": asked}


def grade(d, test):
    (d / "hidden_check.py").write_text(test, "utf8")
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "hidden_check.py"], cwd=d, capture_output=True, text=True, timeout=1100 if "bench_deep" in test else 120)
        line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), "RESULT 0 1")
        why = (r.stdout + r.stderr)[-300:] if line.split()[1] != line.split()[2] else ""
    except subprocess.TimeoutExpired:
        line, why = "RESULT 0 1", "the check took too long"
    return *map(int, line.split()[1:]), why


def table(out):
    for label, jobs in out.items():
        rs = [r for l in jobs.values() for r in l]
        whole = sum(r["good"] == r["of"] for r in rs)
        print(f"{label:24} whole jobs {whole} of {len(rs)} ({whole / len(rs):.0%}), always whole {sum(all(r['good'] == r['of'] for r in l) for l in jobs.values())} of {len(jobs)}, "
              f"mean score {sum(r['good'] / r['of'] for r in rs) / len(rs):.0%}, {sum(r['seconds'] for r in rs) / len(rs):.0f} s per job", flush=True)


async def main(model, runs="1", label="", off="", jobs="", start="1", think="", ctx="32768"):
    f = ROOT / "logs" / "bench-runs.json"
    out = json.loads(f.read_text("utf8")) if f.exists() else {}
    label = label or model + (f" without {off}" if off else "")
    global LABEL, CTX
    LABEL, CTX = label, int(ctx)
    mine = out[label] = out.get(label, {}) if start != "1" else {}
    for run in range(int(start), int(start) + int(runs)):
        v = await Vosa(VOSA_STUCK="60", VOSA_TEST_SEED=str(100 + run), VOSA_CRAFT_OFF=off).start()
        try:
            await v.post("load", model=model, ctx=CTX)
            for name in HARD if jobs == "hard" else MORE if jobs == "more" else POLY if jobs == "poly" else DEEP if jobs == "deep" else jobs.split(",") if jobs else JOBS:
                while not (why := await asyncio.to_thread(look))[0]:  # the user is back: give him the PC, go on later
                    print(time.strftime("%H:%M"), "waits,", why[1], flush=True)
                    await v.post("unload")
                    await asyncio.sleep(1800)
                    if (await asyncio.to_thread(look))[0]:
                        await v.post("load", model=model, ctx=CTX)
                r = await job(v, model, name, think)
                mine.setdefault(name, []).append(r)
                f.write_text(json.dumps(out, indent=1), "utf8")
                print(label, run, name, f"{r['good']} of {r['of']}", f"{r['seconds']} s", r["steps"], "steps", r["why"].replace("\n", " | ")[:200], flush=True)
        finally:
            await v.stop()
    table(out)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], **dict(x.split("=", 1) for x in sys.argv[2:])))
