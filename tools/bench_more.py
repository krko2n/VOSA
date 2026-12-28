"""Five more hard coding jobs of other kinds than bench_hard.py: a library in JavaScript, speed, splitting a big file, a written specification, a database upgrade. MORE_RIGHT: right solutions for tools/bench-selftest.py."""
from bench_hard import RUN
from bench_jobs import NODE

JS = RUN + f"N = {str(NODE)!r}\ndef js(code, **k):\n    r = subprocess.run([N, '-e', code], capture_output=True, text=True, encoding='utf8', timeout=60); assert r.returncode == 0, r.stderr[-300:]; return json.loads(r.stdout.strip().splitlines()[-1])\n"

QUEUE = JS + r'''
H = "const Queue=require('./queue.js');const S=ms=>new Promise(r=>setTimeout(r,ms));const g=[];const out=()=>console.log(JSON.stringify(g));(async()=>{"
q = lambda c: js(H + c + ";out()})().catch(e=>{console.error(e);process.exit(1)})")
t(lambda: q("const x=new Queue(2);let now=0,most=0;const f=async()=>{now++;most=Math.max(most,now);await S(15);now--};await Promise.all([1,2,3,4,5].map(()=>x.add(f)));g.push(most)") == [2])
t(lambda: q("const x=new Queue(1);g.push(await x.add(async()=>7),await x.add(()=>8))") == [7, 8])
t(lambda: q("const x=new Queue(1);const p=['a','b','c','d'].map((n,i)=>x.add(async()=>{g.push(n)},{priority:[0,0,5,1][i]}));await Promise.all(p)") == ['c', 'd', 'a', 'b'])
t(lambda: q("const x=new Queue(1);let n=0;g.push(await x.add(async i=>{n++;if(n<3)throw new Error('no');return [n,i]},{retries:2}))") == [[3, 2]])
t(lambda: q("const x=new Queue(1);let n=0;await x.add(async()=>{n++;throw new Error('no')},{retries:1}).catch(e=>g.push(e.message));g.push(n,await x.add(()=>'next'))") == ['no', 2, 'next'])
t(lambda: q("const x=new Queue(1);x.pause();const p=x.add(()=>{g.push('ran')});await S(20);g.push(x.size,x.running);x.resume();await p") == [1, 0, 'ran'])
t(lambda: q("const x=new Queue(1);const c=new AbortController();const a=x.add(()=>S(20));const b=x.add(()=>g.push('never'),{signal:c.signal});c.abort(new Error('stop'));await b.catch(e=>g.push(e.message));await a;await x.idle();g.push(x.size)") == ['stop', 0])
t(lambda: q("const x=new Queue(1);const c=new AbortController();c.abort(new Error('early'));await x.add(()=>g.push('never'),{signal:c.signal}).catch(e=>g.push(e.message))") == ['early'])
t(lambda: q("const x=new Queue(2);await x.idle();x.add(()=>S(20));x.add(()=>S(5));g.push(x.size);await x.idle();g.push(x.running)") == [2, 0])
t(lambda: q("for(const v of [0,-1,1.5,'2'])try{new Queue(v);g.push('ok')}catch(e){g.push(e.constructor.name)}") == ['RangeError'] * 4)
t(lambda: q("const x=new Queue(1);x.add(()=>{throw new Error('sync')}).catch(e=>g.push(e.message));await x.idle();await S(1)") == ['sync'])
print('RESULT', ok, n)
'''
SLOW = '''"""Numbers about visits to the gym. A visit is (name, start, end) with start < end, in minutes; the end no longer counts."""


def most_at_once(visits):
    """The most people inside at the same time, and the first minute when that was so. (0, None) without visits."""
    best, when = 0, None
    for m in sorted({v[1] for v in visits}):
        n = sum(1 for v in visits if v[1] <= m < v[2])
        if n > best:
            best, when = n, m
    return best, when


def regulars(visits, least=2):
    """Names with at least this many visits, in the order of their first visit in the list."""
    out = []
    for v in visits:
        if v[0] not in out and len([x for x in visits if x[0] == v[0]]) >= least:
            out.append(v[0])
    return out


def meetings(visits):
    """How many pairs of visits overlap for at least one minute (also two visits of the same person)."""
    n = 0
    for i, a in enumerate(visits):
        for b in visits[i + 1:]:
            if a[1] < b[2] and b[1] < a[2]:
                n += 1
    return n
'''
SPEED = RUN + "SLOW = " + repr(SLOW) + r'''
import random, time
old = {}; exec(SLOW, old)
import gym
def data(n, days, names, seed):
    r = random.Random(seed); out = []
    for _ in range(n):
        a = r.randrange(days); out.append((f'p{r.randrange(names)}', a, a + 1 + r.randrange(90)))
    return out
for f in ('most_at_once', 'regulars', 'meetings'):
    def same(f=f):
        for s in range(60):
            d = data(s, 40, 6, s); a, b = old[f](list(d)), getattr(gym, f)(d); assert a == b, (f, d, a, b)
    t(same)
    def quick(f=f):
        code = "import random, time, gym\nr = random.Random(1); d = []\nfor _ in range(200000):\n    a = r.randrange(500000); d.append((f'p{r.randrange(60000)}', a, a + 1 + r.randrange(90)))\nt0 = time.time(); gym.%s(d); print(time.time() - t0)" % f
        r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=9); assert float(r.stdout) < 3, r.stdout + r.stderr[-200:]
    t(quick)
def keep():
    d = data(50, 40, 6, 3); c = list(d); gym.most_at_once(d); gym.meetings(d); gym.regulars(d, 3); assert d == c
t(keep)
t(lambda: gym.most_at_once([]) == (0, None) and gym.meetings([]) == 0 and gym.regulars([]) == [])
t(lambda: gym.regulars(data(40, 40, 6, 5), least=9) == old['regulars'](data(40, 40, 6, 5), least=9))
t(lambda: gym.meetings([('a', 0, 5), ('b', 5, 9)]) == 0 and gym.most_at_once([('a', 0, 5), ('b', 5, 9)]) == (1, 0))
print('RESULT', ok, n)
'''
_shapes = "\n\n".join(f'''class {c}(Shape):
    """{c}: {', '.join(a)}."""

    def __init__(self, {', '.join(a)}):
        for v in ({', '.join(a)},):
            check(v)
        {'; '.join(f'self.{x} = {x}' for x in a)}
        COUNT["made"] += 1

    def area(self):
        return {ar}

    def edge(self):
        return {ed}
''' for c, a, ar, ed in (("Circle", ["r"], "math.pi * self.r ** 2", "2 * math.pi * self.r"), ("Square", ["a"], "self.a ** 2", "4 * self.a"), ("Box", ["a", "b"], "self.a * self.b", "2 * (self.a + self.b)"),
                                ("Ring", ["r", "hole"], "Circle(self.r).area() - Circle(self.hole).area()", "Circle(self.r).edge() + Circle(self.hole).edge()"), ("Triangle", ["a", "b", "c"], "heron(self.a, self.b, self.c)", "self.a + self.b + self.c")))
BIGFILE = '"""Shapes, their report and their file format, all in one file."""\nimport json\nimport math\nimport sys\n\nCOUNT = {"made": 0}\nPRECISION = 2\n\n\ndef check(v):\n    if v <= 0:\n        raise ValueError("sizes must be above 0")\n\n\ndef heron(a, b, c):\n    s = (a + b + c) / 2\n    x = s * (s - a) * (s - b) * (s - c)\n    if x <= 0:\n        raise ValueError("not a triangle")\n    return math.sqrt(x)\n\n\nclass Shape:\n    def report(self):\n        return f"{type(self).__name__}: area {round(self.area(), PRECISION)}, edge {round(self.edge(), PRECISION)}"\n\n\n' + _shapes + '''

KINDS = {c.__name__.lower(): c for c in (Circle, Square, Box, Ring, Triangle)}


def load(text):
    """[["circle", 1], ["box", 2, 3]] as JSON."""
    return [KINDS[k](*v) for k, *v in json.loads(text)]


def dump(shapes):
    return json.dumps([[type(s).__name__.lower(), *vars(s).values()] for s in shapes])


def set_precision(n):
    global PRECISION
    PRECISION = n


def total(shapes):
    return round(sum(s.area() for s in shapes), PRECISION)


def main(argv):
    if "--digits" in argv:
        i = argv.index("--digits")
        set_precision(int(argv[i + 1]))
        argv = argv[:i] + argv[i + 2:]
    shapes = load(open(argv[0], encoding="utf8").read())
    for s in shapes:
        print(s.report())
    print("total", total(shapes))


if __name__ == "__main__":
    main(sys.argv[1:])
'''
SPLIT = RUN + r'''
pathlib.Path('s.json').write_text('[["circle", 1], ["box", 2, 3], ["ring", 3, 1], ["triangle", 3, 4, 5], ["square", 2]]')
WANT = ['Circle: area 3.14, edge 6.28', 'Box: area 6, edge 10', 'Ring: area 25.13, edge 25.13', 'Triangle: area 6.0, edge 12', 'Square: area 4, edge 8', 'total 44.27']
t(lambda: run('-m', 'shapes', 's.json').stdout.split('\n')[:-1] == WANT)
t(lambda: run('-m', 'shapes', 's.json', '--digits', '1').stdout.split('\n')[-2] == 'total 44.3' and 'area 3.1,' in run('-m', 'shapes', 's.json', '--digits', '1').stdout)
mods = sorted(p for p in pathlib.Path('shapes').glob('*.py')) if pathlib.Path('shapes').is_dir() else []
t(lambda: not pathlib.Path('shapes.py').exists() and len(mods) >= 5)
t(lambda: bool(mods) and all(len(p.read_text(encoding='utf8').splitlines()) <= 70 for p in mods))
t(lambda: bool(mods) and all(run('-c', f'import shapes.{p.stem}').returncode == 0 for p in mods if p.stem not in ('__init__', '__main__')))
import shapes as S
t(lambda: len([S.Circle, S.Square, S.Box, S.Ring, S.Triangle, S.Shape, S.load, S.dump, S.total, S.main, S.check, S.heron, S.KINDS]) == 13 and S.dump(S.load('[["box", 2, 3]]')) == '[["box", 2, 3]]')
def digits():
    S.set_precision(4); a = S.Circle(1).report(), S.total([S.Circle(1)]); S.set_precision(2); assert a == ('Circle: area 3.1416, edge 6.2832', 3.1416), a; assert S.Circle(1).report() == 'Circle: area 3.14, edge 6.28'
t(digits)
def count():
    a = S.COUNT['made']; S.Box(1, 2); assert S.COUNT['made'] == a + 1
t(count)
t(lambda: run('-m', 'unittest', 'test_shapes').returncode == 0)
print('RESULT', ok, n)
'''
SPEC = """# mdlite

`render(text)` in mdlite.js turns a small part of Markdown into HTML. Export it with module.exports = { render }.

1. The text is made of blocks. Blank lines (also lines with only spaces) separate them. Blocks are joined with one newline, without one at the end. An empty text gives "".
2. A line with 1 to 3 `#` and a space is a heading: `## Two` is `<h2>Two</h2>`. It is a block of its own, also without blank lines around it. Four `#` are ordinary text.
3. Lines that begin with `- ` form a list: `<ul><li>a</li><li>b</li></ul>`. A line that begins with two spaces continues the item above, joined with one space.
4. Lines that begin with `1. `, `2. ` and so on form `<ol>`. When the first number is not 1, write `<ol start="3">`.
5. Three backticks on a line of their own begin a code block, which ends at the next such line or at the end of the text: `<pre><code>`, the lines joined with newlines, `</code></pre>`. Inside, nothing is changed except rule 7, and blank lines stay. A word after the first backticks is the language: `<pre><code class="js">`.
6. All other lines are a paragraph: `<p>`, the lines joined with one space, `</p>`. A list or a code block also ends a paragraph without a blank line.
7. `&`, `<`, `>` and `"` become `&amp;`, `&lt;`, `&gt;` and `&quot;` everywhere.
8. Inside headings, items and paragraphs: `**bold**` is `<strong>`, `*thin*` is `<em>`, a piece between single backticks is `<code>`. Inside `<code>` nothing else is changed except rule 7. Marks without a partner stay as they are.
9. `[text](address)` is `<a href="address">text</a>`; the text may contain bold and thin. Only addresses that begin with http://, https:// or / become links. Any other link stays as it was written.
10. A backslash before `*`, a backtick, `[`, `#`, `-` or a backslash makes it an ordinary character, and the backslash is not shown. Not in code.
"""
MD = JS + r'''
r = lambda x: js("const {render}=require('./mdlite.js');console.log(JSON.stringify(render(" + json.dumps(x) + ")))")
for a, b in [("", ""), ("a\nb\n\n  \nc", "<p>a b</p>\n<p>c</p>"), ("text\n## Two\nmore", "<p>text</p>\n<h2>Two</h2>\n<p>more</p>"), ("#### four", "<p>#### four</p>"), ("#no", "<p>#no</p>"), ("- a\n- b\n  more\n\nend", "<ul><li>a</li><li>b more</li></ul>\n<p>end</p>"),
             ("3. x\n4. y", "<ol start=\"3\"><li>x</li><li>y</li></ol>"), ("1. x", "<ol><li>x</li></ol>"), ("intro\n- a", "<p>intro</p>\n<ul><li>a</li></ul>"), ("```js\nif (a < b) {\n\n  *x*\n}\n```\nend", "<pre><code class=\"js\">if (a &lt; b) {\n\n  *x*\n}</code></pre>\n<p>end</p>"),
             ("```\nopen", "<pre><code>open</code></pre>"), ("a & \"b\" <i>", "<p>a &amp; &quot;b&quot; &lt;i&gt;</p>"), ("**b** and *t* and `a*b*<`", "<p><strong>b</strong> and <em>t</em> and <code>a*b*&lt;</code></p>"), ("2 * 3 and `x", "<p>2 * 3 and `x</p>"),
             ("[go **now**](https://a.cz/?x=1&y=2)", "<p><a href=\"https://a.cz/?x=1&amp;y=2\">go <strong>now</strong></a></p>"), ("[x](javascript:alert)", "<p>[x](javascript:alert)</p>"), ("[x](/home)", "<p><a href=\"/home\">x</a></p>"),
             ("\\*no\\* \\\\ `\\*`", "<p>*no* \\ <code>\\*</code></p>"), ("\\# no\n\\- no", "<p># no - no</p>"), ("# A *b*\n- `c`", "<h1>A <em>b</em></h1>\n<ul><li><code>c</code></li></ul>"), ("- a\n1. b", "<ul><li>a</li></ul>\n<ol><li>b</li></ol>")]:
    t(lambda a=a, b=b: r(a) == b)
print('RESULT', ok, n)
'''
MAKE = '''import sqlite3
import sys

c = sqlite3.connect(sys.argv[1])
c.executescript("""
create table people(id integer primary key, name text, phone text);
create table orders(id integer primary key, person int, made text, price real);
insert into people values(1, 'Jana Mala', '+420 777 123 456'), (2, 'Petr', null), (3, 'Eva Nova Kralova', '777123457');
insert into orders values(1, 1, '22.12.2026', 12.5), (2, 1, '1.3.2026', 0.1), (3, 3, '05.01.2025', 1999.99);
pragma user_version = 1;
""")
c.commit()
'''
UPGRADE = RUN + r'''
import sqlite3
def base(extra=''):
    p = pathlib.Path('t.db')
    if p.exists(): p.unlink()
    assert run('make_old.py', 't.db').returncode == 0
    if extra:
        c = sqlite3.connect('t.db'); c.executescript(extra); c.commit(); c.close()
def rows(sql):
    c = sqlite3.connect('t.db')
    try: return c.execute(sql).fetchall()
    finally: c.close()
def go(): return run('upgrade.py', 't.db')
def names():
    base(); r = go(); assert r.returncode == 0 and r.stdout.strip() == 'version 1 -> 3', r; assert rows('select id, first, last from people order by id') == [(1, 'Jana', 'Mala'), (2, 'Petr', ''), (3, 'Eva', 'Nova Kralova')]
t(names)
t(lambda: rows('select id, phone from people order by id') == [(1, '+420777123456'), (2, None), (3, '+420777123457')])
t(lambda: rows('select id, person, made, cents from orders order by id') == [(1, 1, '2026-12-22', 1250), (2, 1, '2026-03-01', 10), (3, 3, '2025-01-05', 199999)])
t(lambda: rows('pragma user_version') == [(3,)])
t(lambda: [x[1] for x in rows('pragma table_info(people)')] == ['id', 'first', 'last', 'phone'] and [x[1] for x in rows('pragma table_info(orders)')] == ['id', 'person', 'made', 'cents'])
def again():
    r = go(); assert r.returncode == 0 and r.stdout.strip() == 'nothing to do' and len(rows('select * from people')) == 3
t(again)
def index(): assert any(x[2] == 'orders' for x in rows("select type, name, tbl_name from sqlite_master where type='index' and sql like '%person%'"))
t(index)
def broken():
    base("insert into orders values(4, 2, 'yesterday', 5);"); b = pathlib.Path('t.db').read_bytes(); r = go(); assert r.returncode == 1 and r.stderr.strip() == 'order 4: bad date yesterday', r
    assert rows('pragma user_version') == [(1,)] and rows('select name from people where id=1') == [('Jana Mala',)] and rows('select count(*) from orders') == [(4,)]
t(broken)
def from2():
    base("alter table people rename to p; create table people(id integer primary key, first text, last text, phone text); insert into people values(1, 'Jana', 'Mala', '+420777123456'); drop table p; pragma user_version = 2;")
    r = go(); assert r.stdout.strip() == 'version 2 -> 3' and rows('select first from people') == [('Jana',)] and rows('select cents from orders where id=1') == [(1250,)], r
t(from2)
def newer():
    base('pragma user_version = 9;'); r = go(); assert r.returncode == 1 and r.stderr.strip() == 'version 9 is newer than this program'
t(newer)
def nofile(): r = run('upgrade.py', 'no.db'); assert r.returncode == 1 and r.stderr.strip() == 'no.db not found' and not pathlib.Path('no.db').exists()
t(nofile)
print('RESULT', ok, n)
'''

MORE = {
    "queue": ("Write queue.js: a class Queue(limit) for asynchronous work, exported with module.exports = Queue. limit is a whole number of at least 1, anything else is a RangeError.\n"
              "- add(fn, { priority = 0, retries = 0, signal } = {}) returns a promise for the result of fn. At most limit functions run at the same time. fn may also be an ordinary function.\n"
              "- Work never starts inside add itself: things that are added one after the other in the same go are first sorted, the highest priority first, equal ones in the order they were added.\n"
              "- fn gets the number of the attempt, from 0. When it fails it is tried again up to retries times; then the promise is rejected with the last error. A failure never stops the queue.\n"
              "- signal is an AbortSignal: work that has not started yet is taken out of the queue and its promise is rejected with signal.reason; also when it was aborted before add. Work that runs is not touched.\n"
              "- pause() lets nothing new start, resume() goes on. size is the number that waits, running the number that runs.\n"
              "- idle() returns a promise that is fulfilled when nothing waits and nothing runs, at once if that is so already.", {}, QUEUE),
    "speed": ("gym.py is right but far too slow: with 200000 visits every function has to finish within 3 seconds. Make all three fast. Results, names and arguments stay exactly the same, only the standard library may be used, and the list that is passed in must not be changed.", {"gym.py": SLOW}, SPEED),
    "split": ("shapes.py has grown too big. Turn it into a package shapes with at least 5 modules (no file longer than 70 lines) and remove shapes.py. Everything that could be imported from shapes before can still be imported from shapes, 'python -m shapes file.json [--digits N]' prints the same as "
              "'python shapes.py file.json [--digits N]' did, every module can be imported on its own, and set_precision and COUNT still work for everything. test_shapes.py must pass unchanged.",
              {"shapes.py": BIGFILE, "test_shapes.py": 'import unittest\n\nimport shapes\n\n\nclass T(unittest.TestCase):\n    def test_box(self):\n        self.assertEqual(shapes.Box(2, 3).report(), "Box: area 6, edge 10")\n\n    def test_precision(self):\n        shapes.set_precision(0)\n        try:\n            self.assertEqual(shapes.total([shapes.Circle(1)]), 3.0)\n        finally:\n            shapes.set_precision(2)\n\n    def test_bad(self):\n        with self.assertRaises(ValueError):\n            shapes.Circle(0)\n\n\nif __name__ == "__main__":\n    unittest.main()\n'}, SPLIT),
    "mdlite": ("Write mdlite.js as SPEC.md describes it. No packages.", {"SPEC.md": SPEC}, MD),
    "upgrade": ("make_old.py makes a database of version 1 (look at it). Write upgrade.py: 'python upgrade.py shop.db' brings a database to version 3 (pragma user_version) and prints 'version 1 -> 3', or 'nothing to do' when it is there already.\n"
                "- Version 2: people has the columns id, first, last, phone. first is the first word of name, last is the rest (empty text if there is none). phone keeps only + and digits; numbers without + get +420 in front; a missing phone stays null.\n"
                "- Version 3: orders has the columns id, person, made, cents: made as 2026-12-22 instead of 22.12.2026, cents as a whole number. There is an index on orders(person).\n"
                "- A database of version 2 only gets the second step and prints 'version 2 -> 3'.\n"
                "- A date that cannot be read: 'order 4: bad date yesterday' on stderr, code 1, and the database stays exactly as it was, also the steps before.\n"
                "- A newer database: 'version 9 is newer than this program' on stderr, code 1. A missing file: 'no.db not found' on stderr, code 1, and no file is made.", {"make_old.py": MAKE}, UPGRADE),
}

_parts = {"base": '"""What all shapes share."""\nimport math\n\nCOUNT = {"made": 0}\nPRECISION = 2\n\n\ndef set_precision(n):\n    global PRECISION\n    PRECISION = n\n\n\ndef check(v):\n    if v <= 0:\n        raise ValueError("sizes must be above 0")\n\n\ndef heron(a, b, c):\n    s = (a + b + c) / 2\n    x = s * (s - a) * (s - b) * (s - c)\n    if x <= 0:\n        raise ValueError("not a triangle")\n    return math.sqrt(x)\n\n\nclass Shape:\n    def report(self):\n        return f"{type(self).__name__}: area {round(self.area(), PRECISION)}, edge {round(self.edge(), PRECISION)}"\n'}
_c = ["class " + x.rstrip() + "\n" for x in ("\n\n" + _shapes).split("\n\nclass ")[1:]]
_head = "import math\n\nfrom .base import COUNT, Shape, check, heron  # noqa: F401\n\n\n"
_parts |= {"round": _head + _c[0] + "\n\n" + _c[3], "square": _head + _c[1] + "\n\n" + _c[2], "triangle": _head + _c[4],
           "files": 'import json\n\nfrom . import base\nfrom .round import Circle, Ring\nfrom .square import Box, Square\nfrom .triangle import Triangle\n\nKINDS = {c.__name__.lower(): c for c in (Circle, Square, Box, Ring, Triangle)}\n\n\n' + BIGFILE[BIGFILE.index("def load"):BIGFILE.index("def set_precision")] + "def total(shapes):\n    return round(sum(s.area() for s in shapes), base.PRECISION)\n",
           "cli": "from .base import set_precision\nfrom .files import load, total\n\n\n" + BIGFILE[BIGFILE.index("def main"):BIGFILE.index("if __name__")].rstrip() + "\n",
           "__init__": "from .base import COUNT, Shape, check, heron, set_precision\nfrom .cli import main\nfrom .files import KINDS, dump, load, total\nfrom .round import Circle, Ring\nfrom .square import Box, Square\nfrom .triangle import Triangle\n",
           "__main__": "import sys\n\nfrom .cli import main\n\nmain(sys.argv[1:])\n"}
MORE_RIGHT = {
    "queue": {"queue.js": r'''class Queue {
  constructor(limit) {
    if (!Number.isInteger(limit) || limit < 1) throw new RangeError('limit');
    Object.assign(this, { limit, wait: [], running: 0, paused: false, idlers: [], n: 0 });
  }
  get size() { return this.wait.length; }
  add(fn, { priority = 0, retries = 0, signal } = {}) {
    return new Promise((res, rej) => {
      if (signal?.aborted) return rej(signal.reason);
      const job = { fn, priority, retries, signal, res, rej, n: this.n++ };
      job.off = () => { this.wait = this.wait.filter(x => x !== job); rej(signal.reason); this.check(); };
      signal?.addEventListener('abort', job.off, { once: true });
      this.wait.push(job);
      this.wait.sort((a, b) => b.priority - a.priority || a.n - b.n);
      queueMicrotask(() => this.next());
    });
  }
  next() {
    while (!this.paused && this.running < this.limit && this.wait.length) {
      const j = this.wait.shift();
      j.signal?.removeEventListener('abort', j.off);
      this.running++;
      this.go(j);
    }
  }
  async go(j) {
    try {
      for (let i = 0; ; i++) {
        try { j.res(await j.fn(i)); break; } catch (e) { if (i >= j.retries) throw e; }
      }
    } catch (e) { j.rej(e); }
    this.running--;
    this.next();
    this.check();
  }
  check() { if (!this.running && !this.wait.length) this.idlers.splice(0).forEach(f => f()); }
  pause() { this.paused = true; }
  resume() { this.paused = false; this.next(); }
  idle() { return this.running || this.wait.length ? new Promise(r => this.idlers.push(r)) : Promise.resolve(); }
}
module.exports = Queue;
'''},
    "speed": {"gym.py": '''from bisect import bisect_left
from collections import Counter


def most_at_once(visits):
    ev = sorted([(v[1], 1) for v in visits] + [(v[2], -1) for v in visits])
    best, when, n = 0, None, 0
    for m, d in ev:
        n += d
        if n > best:
            best, when = n, m
    return best, when


def regulars(visits, least=2):
    c = Counter(v[0] for v in visits)
    return [x for x in dict.fromkeys(v[0] for v in visits) if c[x] >= least]


def meetings(visits):
    starts = sorted(v[1] for v in visits)
    return sum(bisect_left(starts, v[2]) for v in visits) - sum(range(1, len(visits) + 1)) - _before(visits)


def _before(visits):
    return 0


def meetings(visits):  # noqa: F811
    s, e = sorted(v[1] for v in visits), sorted(v[2] for v in visits)
    n = len(visits)
    apart = sum(n - bisect_left(s, x) for x in e)
    return n * (n - 1) // 2 - apart
'''},
    "split": {"shapes.py": None, **{f"shapes/{k}.py": v for k, v in _parts.items()}},
    "mdlite": {"mdlite.js": r'''const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
function inline(s) {
  const kept = [];
  const keep = h => `\u0001${kept.push(h) - 1}\u0002`;
  s = s.replace(/\\([*`[#\-\\])|`([^`]+)`/g, (m, a, c) => keep(a !== undefined ? esc(a) : `<code>${esc(c)}</code>`));
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, u) => /^(https?:\/\/|\/)/.test(u) ? keep(`<a href="${esc(u)}">`) + t + keep('</a>') : m);
  s = esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/\*([^*\s](?:[^*]*[^*\s])?)\*/g, '<em>$1</em>');
  for (let i = 0; i < 3; i++) s = s.replace(/\u0001(\d+)\u0002/g, (m, n) => kept[n]);
  return s;
}
function render(text) {
  const out = [], lines = text.split('\n');
  let cur = null;
  const end = () => {
    if (!cur) return;
    if (cur.k === 'p') out.push(`<p>${inline(cur.l.join(' '))}</p>`);
    else out.push(`<${cur.k}${cur.k === 'ol' && cur.s !== 1 ? ` start="${cur.s}"` : ''}>${cur.l.map(x => `<li>${inline(x)}</li>`).join('')}</${cur.k}>`);
    cur = null;
  };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    let m;
    if ((m = /^```(\w*)\s*$/.exec(l))) {
      end();
      const code = [];
      while (++i < lines.length && !/^```\s*$/.test(lines[i])) code.push(lines[i]);
      out.push(`<pre><code${m[1] ? ` class="${m[1]}"` : ''}>${esc(code.join('\n'))}</code></pre>`);
    } else if (!l.trim()) end();
    else if ((m = /^(#{1,3}) (.*)$/.exec(l))) { end(); out.push(`<h${m[1].length}>${inline(m[2].trim())}</h${m[1].length}>`); }
    else if ((m = /^- (.*)$/.exec(l)) || (m = /^(\d+)\. (.*)$/.exec(l))) {
      const k = m.length === 2 ? 'ul' : 'ol';
      if (!cur || cur.k !== k) { end(); cur = { k, l: [], s: k === 'ol' ? +m[1] : 1 }; }
      cur.l.push(m[m.length - 1]);
    } else if (cur && cur.k !== 'p' && /^ {2}/.test(l)) cur.l[cur.l.length - 1] += ' ' + l.trim();
    else { if (!cur || cur.k !== 'p') { end(); cur = { k: 'p', l: [] }; } cur.l.push(l.trim()); }
  }
  end();
  return out.join('\n');
}
module.exports = { render };
'''},
    "upgrade": {"upgrade.py": r'''import datetime
import os
import re
import sqlite3
import sys


class Bad(Exception):
    pass


def two(c):
    rows = c.execute("select id, name, phone from people").fetchall()
    c.execute("alter table people rename to people_old")
    c.execute("create table people(id integer primary key, first text, last text, phone text)")
    for i, name, phone in rows:
        first, _, last = (name or "").strip().partition(" ")
        if phone is not None:
            phone = re.sub(r"[^+\d]", "", phone)
            phone = phone if phone.startswith("+") else "+420" + phone
        c.execute("insert into people values(?,?,?,?)", (i, first, last.strip(), phone))
    c.execute("drop table people_old")


def three(c):
    rows = c.execute("select id, person, made, price from orders").fetchall()
    c.execute("alter table orders rename to orders_old")
    c.execute("create table orders(id integer primary key, person int, made text, cents int)")
    for i, person, made, price in rows:
        try:
            made = datetime.datetime.strptime(made, "%d.%m.%Y").date().isoformat()
        except ValueError:
            raise Bad(f"order {i}: bad date {made}") from None
        c.execute("insert into orders values(?,?,?,?)", (i, person, made, round(price * 100)))
    c.execute("drop table orders_old")
    c.execute("create index orders_person on orders(person)")


def main(path):
    if not os.path.exists(path):
        raise Bad(f"{path} not found")
    c = sqlite3.connect(path, isolation_level=None)
    v = c.execute("pragma user_version").fetchone()[0]
    if v > 3:
        raise Bad(f"version {v} is newer than this program")
    if v == 3:
        print("nothing to do")
        return
    c.execute("begin")
    try:
        if v < 2:
            two(c)
        three(c)
        c.execute("pragma user_version = 3")
        c.execute("commit")
    except BaseException:
        c.execute("rollback")
        raise
    print(f"version {v} -> 3")


try:
    main(sys.argv[1])
except Bad as e:
    sys.exit(str(e))
'''},
}
