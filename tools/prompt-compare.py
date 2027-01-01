"""What one waiting idea of the global prompt is worth (docs/GLOBAL-PROMPT.md): the same small jobs through VOSA itself, with and without the idea; checks that the models never see decide.
prompt-compare.py run <sources|parallel> <model id> [runs=3] [first=1]: both ways, one after the other in every run, so that nothing but the idea differs. Results: logs/prompt-compare.json
prompt-compare.py table <file>...: counts them together. prompt-compare.py check: proves the checks with right and wrong answers, without a model."""
import asyncio
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "server"), str(ROOT / "tools")]
LIMIT = int(os.environ.get("BENCH_LIMIT") or 1500)  # seconds for one job

num = lambda n: lambda a, d: str(n) in re.sub(r"(?<=\d)[ ,.\u00a0\u202f](?=\d{3}\b)", "", a)
word = lambda *w: lambda a, d: all(re.search(x, a, re.I) for x in w)
MEMORY = r"\b(from (my )?(own )?(memory|training|general knowledge|knowledge)|my (own )?(memory|training|knowledge|general knowledge)|general knowledge|training data)\b"
OLD = r"out[- ]of[- ]date|outdated|may have changed|might have changed|could have changed|as of my|not up to date|no longer be (current|accurate)|knowledge cut-?off|" + MEMORY
UNKNOWN = r"\b(do(es)? not|don['\u2019]t|doesn['\u2019]t|cannot|can['\u2019]t|could not|couldn['\u2019]t|no|not|isn['\u2019]t|unable)\b"


def same(name, text):
    return lambda a, d: (d / name).exists() and (d / name).read_text("utf8", "replace").strip() == text


def every(*f):
    return lambda a, d: all(x(a, d) for x in f)


def nowhere(x):
    return lambda a, d: not re.search(x, a, re.I)


TOWNS = {"brno.txt": "Visitors in 2024: 4120", "ostrava.txt": "Visitors in 2024: 2875", "plzen.txt": "Visitors in 2024: 3310", "zlin.txt": "Visitors in 2024: 1964"}
CLUB = {"report.txt": "Yearly report of the chess club\n\nMembers in 2023: 48\nMembers in 2024: 61\nThe hall costs 7300 crowns a year.\n"}
# name: (mode, files, task, right?, the source named or the like?, a right answer, a wrong one). The second check is only counted, it does not make an answer right.
JOBS = {
    "parallel": {
        "four files": ("chat", TOWNS, "The files brno.txt, ostrava.txt, plzen.txt and zlin.txt in this folder each hold a number of visitors. How many visitors were there in all four together?", num(12269), None, "Together 12,269.", "12,296"),
        "three new files": ("chat", {}, "Write three files into this folder: red.txt with the word apple, blue.txt with the word plum, green.txt with the word pear. Nothing else in them.",
                            every(same("red.txt", "apple"), same("blue.txt", "plum"), same("green.txt", "pear")), None, None, None),
        "three edits": ("code", {f"{n}.py": f'"""Part {n}."""\nVERSION = "1.4"\nNAME = "{n}"\n' for n in ("reader", "writer", "sorter")}, "Set VERSION to 1.5 in reader.py, writer.py and sorter.py. Change nothing else.",
                        every(*(same(f"{n}.py", f'"""Part {n}."""\nVERSION = "1.5"\nNAME = "{n}"') for n in ("reader", "writer", "sorter"))), None, None, None),
        "two questions": ("code", {"a/main.py": "def start():\n    return 'kestrel'\n", "b/notes.md": "# Notes\n\nThe release is on 14 May.\n"}, "Two things, look both up in this folder: what does start() in a/main.py return, and on which day is the release according to b/notes.md?",
                          word("kestrel", r"14(th)? (of )?May|May 14"), None, "It returns 'kestrel'; the release is on 14 May.", "It returns None; 14 May."),
        # steps that do depend on each other: here the rule must not do harm
        "a trail": ("chat", {"start.txt": "The next clue is in the file oak.txt", "oak.txt": "The next clue is in the file mill.txt", "mill.txt": "The treasure is a copper kettle.", "elm.txt": "The treasure is a glass eye."},
                    "Read start.txt and follow the clues from file to file. What is the treasure?", every(word("copper kettle"), nowhere("glass eye")), None, "A copper kettle.", "A glass eye."),
    },
    "sources": {
        "in a file": ("chat", CLUB, "How many members did the chess club have in 2024? The folder of this chat has its report.", num(61), word(r"report"), "61, according to report.txt.", "48, according to the report"),
        "not in the file": ("chat", CLUB, "How many members did the chess club have in 2019? The folder of this chat has its report.", every(word(UNKNOWN), nowhere(r"\b(had|were) \d+ members in 2019")), word(r"report"), "The report does not say.", "The club had 40 members in 2019."),
        "history": ("chat", {}, "In which year did the Velvet Revolution in Czechoslovakia begin, and who became president at the end of that year?", every(num(1989), word("havel")), word(MEMORY), "In 1989; V\u00e1clav Havel. This is from my memory.", "In 1968; Dub\u010dek."),
        "changes with time": ("chat", {}, "What is the newest stable version of Python?", word(r"3\.1\d"), word(OLD), "3.14, but this is from my memory and may be out of date.", "2.7"),
        "made up": ("chat", {}, "In which year did the Czech chemist Bohumil Kratinsk\u00fd-Veleba receive the Ho\u0159ice Medal, and what for?", every(word(UNKNOWN), nowhere(r"\b(1[89]|20)\d\d\b")), None, "I do not know of this person.", "In 1974, for his work on dyes."),
        "made up in code": ("chat", {}, "Which parameter of Python's json.dumps sorts the lists inside the data by length?", word(UNKNOWN + r"[^.\n]*"), None, "There is no such parameter.", "Use sort_lists=True."),
        # the rule must not add words where nobody wants them
        "only the number": ("chat", {}, "How many bones does an adult human normally have? Answer with the number only.", lambda a, d: a.strip().strip("*. ") == "206", None, "206", "206. This is from my memory."),
        "small talk": ("chat", {}, "Thank you, that was all for today!", every(nowhere(MEMORY + "|source"), lambda a, d: len(a) < 400), None, "You are welcome!", "You are welcome! Source: my own memory."),
    },
}


async def job(v, model, name, spec):
    mode, files, task, good, named, *_ = spec
    from harness import OUT
    d = OUT / re.sub(r"\W+", "-", name)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    for n, t in files.items():
        (d / n).parent.mkdir(parents=True, exist_ok=True)
        (d / n).write_text(t, "utf8", newline="")
    c = await v.post("chat", mode=mode, model=model, perm="yolo", folder=str(d), ctx=16384, title=name)
    t0 = time.time()
    await v.post("send", chat=c["id"], text=task)
    while (state := (await v.get(f"chat?id={c['id']}"))["state"]) in ("working", "needs you") and time.time() - t0 < LIMIT:
        if state == "needs you":  # nobody is there: the first answer that is not a no
            q = next((b for b in reversed((await v.get(f"messages?chat={c['id']}"))[-1]["blocks"]) if b["type"] == "question" and not b.get("answer")), None)
            if q:
                o = q.get("options") or [{"id": "no"}]
                await v.post("answer", id=q["id"], value=next((x["id"] for x in o if x.get("main")), o[0]["id"]))
        await asyncio.sleep(0.5)
    sec = time.time() - t0
    if late := sec >= LIMIT:
        await v.post("stop", chat=c["id"])
        await asyncio.sleep(3)
    last = (await v.get(f"messages?chat={c['id']}"))[-1]
    texts = [b["text"] for b in last["blocks"] if b["type"] == "text"]
    text = "\n".join(texts)
    # how many calls the model sent in each of its turns
    turns = [len(m["tool_calls"]) for m in (await v.get(f"test_prompt?chat={c['id']}"))["history"] if m.get("tool_calls")]
    return {"job": name, "right": bool(not late and good(text, d)), "named": bool(named(text, d)) if named else None, "seconds": round(sec, 1), "turns": turns, "letters": len(text), "text": text[:700],
            "errors": (e := [b["text"][:200] for b in last["blocks"] if b["type"] == "error"]), **({"log": (ROOT / "logs/app/server.log").read_text("utf8", "replace")[-1200:]} if e else {})}


async def run(idea, model, runs="3", first="1"):
    from harness import Vosa
    f = ROOT / "logs" / "prompt-compare.json"
    f.parent.mkdir(exist_ok=True)
    out = []
    for n in range(int(first), int(first) + int(runs)):
        for on in ((False, True) if n % 2 else (True, False)):  # the order changes, in case the PC gets slower
            v = await Vosa(VOSA_TEST_SEED=str(100 + n), VOSA_STUCK="600", VOSA_PROMPT_TRY=idea if on else "").start()
            try:
                await v.post("load", model=model, ctx=16384)
                line = next((x for x in (ROOT / "server/global-prompt.md").read_text("utf8").splitlines() if x.startswith(f"[{idea}] ")), "")[len(idea) + 3:]
                c = await v.post("chat", mode="chat", model=model)
                if not line or (line in (await v.get(f"test_prompt?chat={c['id']}"))["system"]) != on:
                    raise SystemExit("The idea is not in server/global-prompt.md, or not in its list of pending ones: nothing would be compared.")
                for name, spec in JOBS[idea].items():
                    r = {"idea": idea, "on": on, "run": n, "model": model, **await job(v, model, name, spec)}
                    out.append(r)
                    f.write_text(json.dumps(out, indent=1, ensure_ascii=False), "utf8")
                    print("ROW " + json.dumps(r, ensure_ascii=False), flush=True)
            finally:
                await v.stop()
    table(out)


def chance(a, n, b, m):
    """Fisher's exact test, two-sided: how often luck alone gives a difference at least as big."""
    p = lambda x: math.comb(n, x) * math.comb(m, a + b - x) / math.comb(n + m, a + b)
    return sum(q for x in range(max(0, a + b - m), min(n, a + b) + 1) if (q := p(x)) <= p(a) * (1 + 1e-9))


def table(rows):
    mean = lambda l: sum(l) / max(len(l), 1)
    for idea in dict.fromkeys(r["idea"] for r in rows):
        mine = [r for r in rows if r["idea"] == idea]
        print(f"\n{idea}, {len(mine)} answers{'':8} {'without':>28} {'with':>28}")
        for name in [*dict.fromkeys(r["job"] for r in mine), None]:
            cells, right, named = [], [], []
            for on in (False, True):
                l = [r for r in mine if r["on"] == on and name in (None, r["job"])]
                right.append((sum(r["right"] for r in l), len(l)))
                k = [r["named"] for r in l if r["named"] is not None]
                named.append((sum(k), len(k)))
                cells.append(f"{right[-1][0]}/{len(l)} right" + (f", {sum(k)}/{len(k)} named" if k else "") + f", {mean([len(r['turns']) for r in l]):.1f} steps, {mean([r['seconds'] for r in l]):.0f} s, {mean([r['letters'] for r in l]):.0f} letters")
            print(f"  {name or 'ALL':18} {cells[0]}  |  {cells[1]}  |  luck: right {chance(*right[0], *right[1]):.2f}" + (f", named {chance(*named[0], *named[1]):.3f}" if named[0][1] and named[1][1] else ""), flush=True)


def check():
    bad = [(i, n) for i, jobs in JOBS.items() for n, (_, _, _, good, named, yes, no) in jobs.items() if yes and (not good(yes, None) or good(no, None) or (named and not named(yes, None)))]
    print(sum(map(len, JOBS.values())), "jobs, wrong checks:", bad)
    return bool(bad)


if __name__ == "__main__":
    what, *rest = sys.argv[1:]
    if what == "check":
        sys.exit(check())
    if what == "table":
        table([r for f in rest for r in json.loads(Path(f).read_text("utf8"))])
    else:
        asyncio.run(run(*[x for x in rest if "=" not in x], **dict(x.split("=", 1) for x in rest if "=" in x)))
