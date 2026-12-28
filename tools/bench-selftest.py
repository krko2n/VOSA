"""Do the hidden checks accept a right solution, and refuse the untouched start? No model needed."""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_jobs import JOBS  # noqa: E402
from bench_hard import HARD, HARD_RIGHT  # noqa: E402
from bench_more import MORE, MORE_RIGHT  # noqa: E402

E = JOBS["events"][1]
C = JOBS["bigfile"][1]["convert.py"]
RIGHT = {
    "crlf": {"stock.py": JOBS["crlf"][1]["stock.py"].replace("def add(self, name, count, price):\r\n", "def add(self, name, count, price):\r\n        if count <= 0:\r\n            raise ValueError('count')\r\n")
             .replace('self.items[name]["count"] += count\r\n', 'self.items[name]["count"] += count\r\n            self.items[name]["price"] = price\r\n')
             .replace("def sell(self, name, count):\r\n", "def low(self, limit=5):\r\n        return sorted((n for n, x in self.items.items() if x['count'] <= limit), key=lambda n: (self.items[n]['count'], n))\r\n\r\n    def sell(self, name, count):\r\n        if name not in self.items or count > self.items[name]['count']:\r\n            raise ValueError(name)\r\n")},
    "events": {**E, "src/list.js": "function remove(list, item) {\n  const i = list.indexOf(item);\n  if (i >= 0) list.splice(i, 1);\n}\nmodule.exports = { remove };\n",
               "src/emitter.js": "const { remove } = require('./list');\nclass Emitter {\n  constructor() { this.map = new Map(); }\n  on(name, fn) {\n    const x = { fn, live: true };\n    if (!this.map.has(name)) this.map.set(name, []);\n    this.map.get(name).push(x);\n    return () => { x.live = false; remove(this.map.get(name), x); };\n  }\n"
               "  once(name, fn) { const off = this.on(name, (...a) => { off(); fn(...a); }); return off; }\n  emit(name, ...args) {\n    let n = 0;\n    for (const x of [...(this.map.get(name) || [])]) if (x.live) { n++; x.fn(...args); }\n    return n;\n  }\n}\nmodule.exports = { Emitter };\n"},
    "order": {"order.py": "import heapq\n\n\ndef order(jobs):\n    need = {k: set(v) for k, v in jobs.items()}\n    for v in jobs.values():\n        for x in v:\n            need.setdefault(x, set())\n    after = {k: [] for k in need}\n    for k, v in need.items():\n        for x in v:\n            after[x].append(k)\n    left = {k: len(v) for k, v in need.items()}\n    q = [k for k in need if not left[k]]\n    heapq.heapify(q)\n    out = []\n"
              "    while q:\n        k = heapq.heappop(q)\n        out.append(k)\n        for x in after[k]:\n            left[x] -= 1\n            if not left[x]:\n                heapq.heappush(q, x)\n    if len(out) < len(need):\n        k = min(x for x in need if left[x])\n        path, at = [], {}\n        while k not in at:\n            at[k] = len(path)\n            path.append(k)\n            k = min(x for x in need[k] if left[x])\n        raise ValueError(' -> '.join(path[at[k]:] + [k]))\n    return out\n"},
    "bigfile": {"convert.py": C.replace("range(len(rows) - 2)", "range(len(rows) - 1)").replace('    """Temperature."""\n    if x is None:\n        return None\n', '    """Temperature."""\n    if x is None:\n        return None\n    if isinstance(x, list):\n        return [celsius_to_fahrenheit(v) for v in x]\n')},
    "library": {"overdue.py": "import sqlite3\nimport sys\nfrom datetime import date\n\nc = sqlite3.connect(sys.argv[1])\nday = date.fromisoformat(sys.argv[2])\nby = {}\nfor m, name, taken in c.execute('select m.id, m.name, l.taken from loans l join members m on m.id = l.member where l.returned is null'):\n    d = (day - date.fromisoformat(taken)).days - 21\n    if d > 0:\n        x = by.setdefault(m, [name, 0, 0])\n        x[1] += 1\n        x[2] += d\n"
                "for name, n, d in sorted(by.values(), key=lambda x: (-x[2], x[0])):\n    print(f\"{name}: {n} book{'s' * (n != 1)}, {d} day{'s' * (d != 1)}\")\nif not by:\n    print('Nothing overdue')\n"},
    "semver": {"semver.js": r"""const N = '(0|[1-9]\\d*)', I = '(?:0|[1-9]\\d*|\\d*[a-zA-Z-][0-9a-zA-Z-]*)';
const R = new RegExp(`^${N}\\.${N}\\.${N}(?:-(${I}(?:\\.${I})*))?(?:\\+[0-9A-Za-z-]+(?:\\.[0-9A-Za-z-]+)*)?$`);
function parse(v) { const m = R.exec(v); if (!m) throw new Error('not a version: ' + v); return { n: [+m[1], +m[2], +m[3]], p: m[4] ? m[4].split('.') : [] }; }
function compare(a, b) {
  a = parse(a); b = parse(b);
  for (let i = 0; i < 3; i++) if (a.n[i] !== b.n[i]) return a.n[i] < b.n[i] ? -1 : 1;
  if (!a.p.length || !b.p.length) return a.p.length ? -1 : b.p.length ? 1 : 0;
  for (let i = 0; i < Math.max(a.p.length, b.p.length); i++) {
    const x = a.p[i], y = b.p[i];
    if (x === undefined) return -1; if (y === undefined) return 1; if (x === y) continue;
    const p = /^\d+$/.test(x), q = /^\d+$/.test(y);
    if (p && q) return +x < +y ? -1 : 1; if (p !== q) return p ? -1 : 1; return x < y ? -1 : 1;
  }
  return 0;
}
function part(v, s) {
  const [, op, w] = /^(>=|<=|>|<|\^|~)?(.*)$/.exec(s), c = compare(v, w), [a, b, d] = parse(w).n;
  if (!op) return c === 0; if (op === '>') return c > 0; if (op === '>=') return c >= 0; if (op === '<') return c < 0; if (op === '<=') return c <= 0;
  const top = op === '~' ? [a, b + 1, 0] : a ? [a + 1, 0, 0] : b ? [0, b + 1, 0] : [0, 0, d + 1];
  return c >= 0 && compare(v, top.join('.')) < 0;
}
const matches = (v, r) => r.split('||').map(x => x.trim().split(/\s+/).map(s => part(v, s)).every(Boolean)).some(Boolean);
module.exports = { compare, matches };
""".replace("\\\\", "\\\\")},
}


def run(job, files):
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / "temp") as d:
        for n, t in files.items():
            if t is None:  # the solution removes this file
                continue
            Path(d, n).parent.mkdir(parents=True, exist_ok=True)
            Path(d, n).write_text(t, "utf8", newline="")
        Path(d, "hidden_check.py").write_text(JOBS[job][2], "utf8")
        r = subprocess.run([sys.executable, "-X", "utf8", "hidden_check.py"], cwd=d, capture_output=True, text=True, timeout=120)
        return next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), "RESULT 0 1").split()[1:], (r.stdout + r.stderr)[-900:]


JOBS = {**JOBS, **HARD, **MORE}
RIGHT.update({**HARD_RIGHT, **MORE_RIGHT})


if __name__ == "__main__":
    bad = 0
    only = sys.argv[1:]
    for job, files in RIGHT.items():
        if only and job not in only:
            continue
        (good, n), why = run(job, {**JOBS[job][1], **files})
        (start, _), _ = run(job, JOBS[job][1])
        bad += good != n or start == n
        print(f"{job:8} right solution {good} of {n}, untouched {start}" + ("" if good == n else "\n" + why))
    sys.exit(bool(bad))
