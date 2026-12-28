"""Writes server/learn-start.json: what our own coding comparison says about the models, as the first examples for Auto (server/learn.py). Run it again after a new comparison."""
import json
import sys
from pathlib import Path

R = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(R / "server"), str(R / "tools")]
import learn  # noqa: E402
from bench_jobs import JOBS  # noqa: E402

out = []
for model, jobs in json.loads((R / "logs/bench-code.json").read_text("utf8")).items():
    for name, r in jobs.items():
        if name in JOBS and r.get("of"):
            text = JOBS[name][0]
            rules = "qwen4-35b"  # the common name of both sizes, see catalog.SAME
            out.append([learn.look(text, "code"), model, rules, round(r["good"] / r["of"], 3) if r["good"] < r["of"] else 1.0])
(R / "server/learn-start.json").write_text("[\n" + ",\n".join(json.dumps(x) for x in out) + "\n]\n", "utf8", newline="\n")
print(len(out), "examples,", {m: round(sum(x[3] for x in out if x[1] == m) / max(1, sum(x[1] == m for x in out)), 2) for m in {x[1] for x in out}})
