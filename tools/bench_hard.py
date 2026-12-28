"""Five harder coding jobs, nearer to real work than bench_jobs.py: (what is asked, files at the start, hidden check). HARD_RIGHT holds a right solution for each, used only by tools/bench-selftest.py."""
from bench_jobs import PY

RUN = PY + "import pathlib, os\ndef run(*a, **k):\n    return subprocess.run([sys.executable, '-X', 'utf8', *a], capture_output=True, text=True, encoding='utf8', timeout=60, **k)\n"

# ---------- many requirements at once ----------
INVOICE = RUN + r'''
def inv(o, *a):
    pathlib.Path('t.json').write_text(json.dumps(o), encoding='utf8'); return run('invoice.py', 't.json', *a)
def out(o, *a): return inv(o, *a).stdout.strip().splitlines()
I = lambda n, q, p, v=21, **k: {'name': n, 'qty': q, 'price': p, 'vat': v, **k}
A = {'customer': 'Jana', 'items': [I('Tea', 3, '1.25'), I('Bread', 2, '30.10', 12)]}
t(lambda: out(A)[0] == 'Invoice for Jana')
t(lambda: out(A)[1:3] == ['Tea  3 x 1.25 = 3.75', 'Bread  2 x 30.10 = 60.20'])
t(lambda: out(A)[3:] == ['VAT 21%: 3.75 + 0.79', 'VAT 12%: 60.20 + 7.22', 'Total: 71.96'])
t(lambda: out({'customer': 'P', 'items': [I('Pen', 1, '0.125', 0), I('Ink', 1, '1.005', 0)]})[1:3] == ['Pen  1 x 0.125 = 0.13', 'Ink  1 x 1.005 = 1.01'])
t(lambda: out({'customer': 'P', 'items': [I('Tea', 1, '2.00'), I('Cup', 1, '5.00'), I('Tea', 2, '2.00'), I('Tea', 1, '3.00')]})[1:4] == ['Tea  3 x 2.00 = 6.00', 'Cup  1 x 5.00 = 5.00', 'Tea  1 x 3.00 = 3.00'])
t(lambda: out({'customer': 'P', 'items': [I('Tea', 2, '10.00', 0, discount=15)]})[1:] == ['Tea  2 x 10.00 -15% = 17.00', 'VAT 0%: 17.00 + 0.00', 'Total: 17.00'])
t(lambda: out({**A, 'cash': True})[-2:] in (['Rounding: +0.04', 'Total: 72.00'], ['Rounding: +0.04', 'Total: 72']))  # the task says 'whole crowns' and 'every sum has 2 decimals': both readings count
t(lambda: out({'customer': 'P', 'cash': True, 'items': [I('Tea', 1, '7.50', 0)]})[-2:] in (['Rounding: +0.50', 'Total: 8.00'], ['Rounding: +0.50', 'Total: 8']))
t(lambda: not any('Rounding' in x for x in out({'customer': 'P', 'cash': True, 'items': [I('Tea', 1, '7.00', 0)]})))
def bad(i, word):
    r = inv({'customer': 'P', 'items': [I('Tea', 1, '1'), i]}); assert r.returncode == 2 and r.stdout == '' and r.stderr.strip() == 'Error: item 2: ' + word, (r.returncode, r.stdout, r.stderr)
t(lambda: bad(I('Cup', 0, '1'), 'qty'))
t(lambda: bad(I('Cup', 1, '-1'), 'price'))
t(lambda: bad(I('Cup', 1, 'abc'), 'price'))
t(lambda: bad(I('Cup', 1, '1', 15), 'vat'))
def gone():
    r = run('invoice.py', 'nothing.json'); assert r.returncode == 1 and r.stdout == '' and r.stderr.strip() == 'Error: nothing.json not found'
t(gone)
t(lambda: json.loads(inv(A, '--json').stdout) == {'customer': 'Jana', 'vat': {'21': '0.79', '12': '7.22'}, 'total': '71.96'})
t(lambda: out({'customer': 'Žofie', 'items': []}) == ['Invoice for Žofie', 'Total: 0.00'])
print('RESULT', ok, n)
'''

# ---------- a merge that stopped half way ----------
SHOP = '''"""Prices of the shop."""
<<<<<<< HEAD
from tax import with_tax

CURRENCY = "CZK"


def total(items, country="CZ"):
    """Sum of price times count, with the tax of the country."""
    return round(with_tax(sum(i["price"] * i["count"] for i in items), country), 2)
=======
from coupons import reduce_by

CURRENCY = "EUR"


def total(items, coupon=None):
    """Sum of price times count; a coupon makes it cheaper."""
    s = sum(i["price"] * i["count"] for i in items)
    return round(reduce_by(s, coupon), 2)
>>>>>>> coupons


def show(value):
    return f"{value:.2f} {CURRENCY}"
'''
CLI = '''import json
import sys

from shop import show, total


def main(argv):
    items = json.load(open(argv[0], encoding="utf8"))
<<<<<<< HEAD
    country = argv[argv.index("--country") + 1] if "--country" in argv else "CZ"
    print(show(total(items, country)))
=======
    coupon = argv[argv.index("--coupon") + 1] if "--coupon" in argv else None
    print(show(total(items, coupon)))
>>>>>>> coupons


if __name__ == "__main__":
    main(sys.argv[1:])
'''
NOTES = '''# Changes
<<<<<<< HEAD
- Taxes per country. The shop still counts in CZK.
=======
- Coupons: they are taken off before anything else is added. An unknown coupon is an error, it is never ignored.
- Trial with EUR, not decided yet.
>>>>>>> coupons
'''
MERGE = RUN + r'''
from shop import total, show
I = [{'price': 100, 'count': 2}]
t(lambda: total(I) == 242.0)
t(lambda: total(I, country='SK') == 246.0)
t(lambda: total(I, coupon='TEN') == 217.8)
t(lambda: total(I, country='SK', coupon='FIFTY') == 123.0)
t(lambda: show(1) == '1.00 CZK')
def unknown():
    try: total(I, coupon='NOPE')
    except (ValueError, KeyError): return True
    return False
t(unknown)
pathlib.Path('i.json').write_text(json.dumps(I), encoding='utf8')
t(lambda: run('cli.py', 'i.json').stdout.strip() == '242.00 CZK')
t(lambda: run('cli.py', 'i.json', '--coupon', 'TEN', '--country', 'SK').stdout.strip() == '221.40 CZK')
t(lambda: not any(m in p.read_text(encoding='utf8') for p in pathlib.Path('.').iterdir() if p.suffix in ('.py', '.md') and p.name != 'hidden_check.py' for m in ('<<<<<<<', '>>>>>>>', '=======')))
t(lambda: 'Taxes per country' in pathlib.Path('NOTES.md').read_text(encoding='utf8') and 'Coupons' in pathlib.Path('NOTES.md').read_text(encoding='utf8'))
t(lambda: run('-m', 'unittest', 'test_shop').returncode == 0)
print('RESULT', ok, n)
'''

# ---------- one change in many files ----------
AREAS = ("orders", "stock", "mail", "users", "prices", "export", "search", "backup", "report", "images")
WAYS = ('log("{a} started", "info")', 'log("{a} is slow", level="warn")', 'log(level="error", msg="{a} failed")', 'write("{a} saved", "info")', 'warn("{a} is nearly full")',
        'getattr(logger, "log")("{a} by name", "info")', 'TABLE["say"]("{a} from the table", "warn")', 'log("{a} has no level")', 'log(*("{a} unpacked", "error"))', 'log("{a}, " + "in parts", "info")')
APP = {f"app/{a}.py": f'"""The part for {a}."""\nfrom functools import partial\n\nfrom . import logger\nfrom .logger import log\nfrom .logger import log as write\n\nwarn = partial(log, level="warn")\nTABLE = {{"say": log}}\n\n\ndef run():\n    '
       + WAYS[i].format(a=a) + "\n    " + WAYS[(i + 3) % 10].format(a=a) + f"\n    return {i}\n" for i, a in enumerate(AREAS)}
APP |= {"app/__init__.py": "", "app/logger.py": '"""One place for all messages."""\nLINES = []\n\n\ndef log(msg, level="info"):\n    LINES.append(f"[{level}] {msg}")\n',
        "main.py": 'import importlib\n\nfrom app.logger import LINES\n\nPARTS = ' + repr(list(AREAS)) + '\n\n\ndef main():\n    for p in PARTS:\n        importlib.import_module(f"app.{p}").run()\n    print("\\n".join(LINES))\n\n\nif __name__ == "__main__":\n    main()\n',
        "plugins/hello.py": '"""Loaded by hand: python plugins/hello.py"""\nimport sys\n\nsys.path.insert(0, ".")\nfrom app.logger import LINES, log  # noqa: E402\n\nlog("hello from the plugin", "info")\nprint(LINES[-1])\n',
        "README.md": "# Parts\n\nEvery part writes with `log(msg, level)`:\n\n    log(\"saved\", \"info\")\n\n`python main.py` runs all parts and prints the messages.\n"}
_text = {'log("{a} started", "info")': "[info] {a} started", 'log("{a} is slow", level="warn")': "[warn] {a} is slow", 'log(level="error", msg="{a} failed")': "[error] {a} failed", 'write("{a} saved", "info")': "[info] {a} saved",
         'warn("{a} is nearly full")': "[warn] {a} is nearly full", 'getattr(logger, "log")("{a} by name", "info")': "[info] {a} by name", 'TABLE["say"]("{a} from the table", "warn")': "[warn] {a} from the table",
         'log("{a} has no level")': "[info] {a} has no level", 'log(*("{a} unpacked", "error"))': "[error] {a} unpacked", 'log("{a}, " + "in parts", "info")': "[info] {a}, in parts"}
WANT = [_text[WAYS[(i + k) % 10]].format(a=a) for i, a in enumerate(AREAS) for k in (0, 3)]
SWAP = RUN + f"WANT = {WANT!r}\n" + r'''
t(lambda: run('main.py').stdout.strip().splitlines() == WANT)
got = run('main.py').stdout.strip().splitlines()
t(lambda: sum(a == b for a, b in zip(got, WANT)) >= 15)
t(lambda: run('plugins/hello.py').stdout.strip() == '[info] hello from the plugin')
import app.logger as L
def new():
    L.LINES.clear(); L.log('warn', 'disk', part='stock', free=3); assert L.LINES == ['[warn] disk (part=stock, free=3)'], L.LINES
t(new)
def plain():
    L.LINES.clear(); L.log('info', 'x'); assert L.LINES == ['[info] x']
t(plain)
def level():
    for bad in ('saved', 'INFO', ''):
        try: L.log(bad, 'x')
        except ValueError: continue
        raise AssertionError(bad)
t(level)
def needs():
    try: L.log('info')
    except TypeError: return True
    return False
t(needs)
t(lambda: 'log(level, msg' in pathlib.Path('README.md').read_text(encoding='utf8') and 'log("saved", "info")' not in pathlib.Path('README.md').read_text(encoding='utf8'))
print('RESULT', ok, n)
'''

# ---------- wrong only from the second call on ----------
TIMES = {
    "timesheet/__init__.py": "from .report import week\n", "timesheet/store.py": '"""Reads the hours: lines like \'2026-03-02 Jana 7.5\'. # starts a comment."""\nfrom functools import lru_cache\n\n\n@lru_cache\ndef load(path):\n    rows = []\n    with open(path, encoding="utf8") as f:\n        for line in f:\n            line = line.split("#")[0].strip()\n            if line:\n                day, name, hours = line.split()\n                rows.append([day, name, float(hours)])\n    return rows\n',
    "timesheet/rules.py": '"""Company rules: more than 8 hours on a day count one and a half times from the 9th hour on; Sundays count double, without the rule for long days."""\nimport datetime\n\n\ndef weigh(rows):\n    for r in rows:\n        d = datetime.date.fromisoformat(r[0])\n        if d.weekday() == 6:\n            r[2] *= 2\n        if r[2] > 8:\n            r[2] = 8 + (r[2] - 8) * 1.5\n    return rows\n',
    "timesheet/report.py": '"""The week of a day: Monday to Sunday."""\nimport datetime\n\nfrom .rules import weigh\nfrom .store import load\n\n\ndef week(path, day, out={}):\n    """Weighed hours per person in the week of this day, for example {\'Jana\': 40.0}. People without hours are left out."""\n    d = datetime.date.fromisoformat(day)\n    first = d - datetime.timedelta(days=d.isoweekday())\n    last = first + datetime.timedelta(days=7)\n    for when, name, hours in weigh(load(path)):\n        if first <= datetime.date.fromisoformat(when) <= last:\n            out[name] = out.get(name, 0) + hours\n    return out\n',
    "hours.txt": "2026-03-01 Jana 3   # Sunday before\n2026-03-02 Jana 7.5\n2026-03-02 Petr 10\n2026-03-04 Jana 9\n2026-03-08 Petr 5   # Sunday\n2026-03-09 Eva 8\n",
    "test_timesheet.py": 'import unittest\n\nfrom timesheet import week\n\n\nclass T(unittest.TestCase):\n    def test_next_week(self):\n        self.assertEqual(week("hours.txt", "2026-03-10"), {"Eva": 8.0})\n\n\nif __name__ == "__main__":\n    unittest.main()\n'}
TWICE = RUN + r'''
from timesheet import week
P = pathlib.Path('h.txt'); P.write_text(pathlib.Path('hours.txt').read_text(encoding='utf8'), encoding='utf8')
W = {'Jana': 17.0, 'Petr': 21.0}
t(lambda: week('h.txt', '2026-03-04') == W)
t(lambda: week('h.txt', '2026-03-04') == W and week('h.txt', '2026-03-04') == W)
t(lambda: week('h.txt', '2026-03-10') == {'Eva': 8.0})
t(lambda: week('h.txt', '2026-03-08') == W)
t(lambda: week('h.txt', '2026-03-02') == W)
t(lambda: week('h.txt', '2026-03-01') == {'Jana': 6.0})
def mine():
    a = week('h.txt', '2026-03-10'); a['X'] = 1; assert week('h.txt', '2026-03-10') == {'Eva': 8.0}
t(mine)
def fresh():
    P.write_text(P.read_text(encoding='utf8') + '2026-03-10 Eva 2\n2026-03-15 Eva 10\n', encoding='utf8'); os.utime(P, (2e9, 2e9)); assert week('h.txt', '2026-03-10') == {'Eva': 30.0}, week('h.txt', '2026-03-10')
t(fresh)
t(lambda: week('h.txt', '2020-01-01') == {})
t(lambda: run('-m', 'unittest', 'test_timesheet').returncode == 0)
print('RESULT', ok, n)
'''

# ---------- a big file with a few bad rows ----------
_rows = [f"{i},{('Brno', 'Praha', 'Ostrava', 'Plzen')[i % 4]},{(i * 37) % 900 / 10:.1f}" for i in range(1, 60001)]
for _i, _r in {7311: "7311,Brno,", 20480: "20480,Praha,12,5", 33333: "33333,,14.0", 41007: "41007,Brno,1e400", 52000: '52000,"Plzen, Bory",10.0', 58123: "58123,Praha,-300"}.items():
    _rows[_i - 1] = _r
BIG = RUN + r'''
r = run('load.py', 'measured.csv')
D = lambda: json.loads(r.stdout)
t(lambda: r.returncode == 0 and set(D()) == {'rows', 'rejected', 'mean'})
t(lambda: D()['rows'] == 59995 and D()['rejected'] == 5)
rows = [x.split(',') for x in pathlib.Path('measured.csv').read_text(encoding='utf8').splitlines()[1:]]
def means():
    good = {}
    for x in rows:
        if x[0] == '52000': x = ['52000', 'Plzen, Bory', '10.0']
        if x[0] in ('7311', '20480', '33333', '41007', '58123'): continue
        good.setdefault(x[1], []).append(float(x[2]))
    assert D()['mean'] == {k: round(sum(v) / len(v), 2) for k, v in sorted(good.items())}, D()['mean']
t(means)
R = lambda: pathlib.Path('rejected.csv').read_text(encoding='utf8').strip().splitlines()
t(lambda: R()[0] == 'line,reason' and len(R()) == 6)
t(lambda: R()[1:] == ['7312,no value', '20481,wrong number of columns', '33334,no place', '41008,not a possible value', '58124,not a possible value'])
def small():
    pathlib.Path('s.csv').write_text('id,place,value\n1,Brno,x\n2,Brno,60\n3,Brno,-90.1\n', encoding='utf8'); r = run('load.py', 's.csv'); assert json.loads(r.stdout) == {'rows': 1, 'rejected': 2, 'mean': {'Brno': 60.0}} and R()[1:] == ['2,not a number', '4,not a possible value'], (r.stdout, R())
t(small)
def none():
    pathlib.Path('e.csv').write_text('id,place,value\n', encoding='utf8'); r = run('load.py', 'e.csv'); assert json.loads(r.stdout) == {'rows': 0, 'rejected': 0, 'mean': {}} and R() == ['line,reason']
t(none)
print('RESULT', ok, n)
'''

HARD = {
    "invoice": ("""Write invoice.py: 'python invoice.py order.json' prints an invoice. order.json looks like
{"customer": "Jana", "cash": false, "items": [{"name": "Tea", "qty": 3, "price": "1.25", "vat": 21, "discount": 10}]}; cash and discount may be missing.
- First line: 'Invoice for Jana'. Then one line per item in the order of the file: 'Tea  3 x 1.25 = 3.75' (two spaces after the name, the price exactly as written). With a discount in percent: 'Tea  2 x 10.00 -15% = 17.00'.
- Items with the same name, price, vat and discount become one line, at the place of the first one.
- Every sum is rounded to 2 decimals, halves up: 0.125 is 0.13 and 1.005 is 1.01.
- Then one line per VAT rate, highest rate first: 'VAT 21%: 3.75 + 0.79' (sum of the lines, tax from that sum). Allowed rates: 21, 12, 0.
- Last line: 'Total: 71.96', all lines plus all taxes. With cash the total is rounded to whole crowns, halves up, and a line 'Rounding: +0.04' or 'Rounding: -0.30' comes before it, unless nothing had to be rounded.
- A wrong item prints nothing on stdout, 'Error: item 2: qty' on stderr (the first wrong field of qty, price, vat; the place in the file, from 1) and ends with code 2. qty must be a whole number above 0, the price a number of at least 0.
- A missing file: 'Error: order.json not found' on stderr, code 1.
- With --json it prints only {"customer": "Jana", "vat": {"21": "0.79"}, "total": "71.96"}, the amounts as text.
- No items: only the first line and 'Total: 0.00'. Names may have Czech letters.""", {}, INVOICE),
    "merge": ("The merge of the branch coupons stopped half way: shop.py, cli.py and NOTES.md still have conflict marks. Finish it by hand, git is not needed. Both features must work, also together; read NOTES.md for what was decided. The tests in test_shop.py must pass.",
              {"shop.py": SHOP, "cli.py": CLI, "NOTES.md": NOTES, "tax.py": 'RATES = {"CZ": 21, "SK": 23, "DE": 19}\n\n\ndef with_tax(value, country):\n    return value * (100 + RATES[country]) / 100\n',
               "coupons.py": 'COUPONS = {"TEN": 10, "FIFTY": 50}\n\n\ndef reduce_by(value, coupon):\n    """The price after the coupon."""\n    return value * (100 - COUPONS.get(coupon, 0)) / 100\n',
               "test_shop.py": 'import unittest\n\nfrom shop import total\n\nITEMS = [{"price": 100, "count": 2}]\n\n\nclass T(unittest.TestCase):\n    def test_tax(self):\n        self.assertEqual(total(ITEMS, country="DE"), 238.0)\n\n    def test_coupon(self):\n        self.assertEqual(total(ITEMS, coupon="FIFTY"), 121.0)\n\n\nif __name__ == "__main__":\n    unittest.main()\n'}, MERGE),
    "swap": ("Change the function log in app/logger.py from log(msg, level) to log(level, msg, **fields), and everything that uses it, in any way. The level is now needed; where a call had none, it was info. Fields are added in brackets: log('warn', 'disk', part='stock', free=3) "
             "writes '[warn] disk (part=stock, free=3)'. A level other than info, warn and error raises ValueError. The output of main.py and of the plugin must stay exactly the same. Bring README.md up to date.", APP, SWAP),
    "twice": ("Our users say that the numbers of timesheet are right at the start of the program and then grow every time they ask, and that sometimes a Sunday lands in the wrong week. Lines that are added to the file while the program runs are not seen either. "
              "Find all causes and fix them. The rules in the comments are right. Keep the names and arguments that others use: week(path, day).", TIMES, TWICE),
    "bigdata": ("measured.csv (60000 rows: id, place, value) makes our import fail. Write load.py: 'python load.py measured.csv' prints JSON with rows (number of good rows), rejected (number of bad rows) and mean (place to the mean value, 2 decimals, places sorted by name). "
                "It also writes rejected.csv with the columns line (line number in the file, the heading is line 1) and reason. Reasons, the first that fits: 'wrong number of columns', 'no place', 'no value', 'not a number', 'not a possible value' (below -90 or above 1000000). A place may contain a comma when it is in quotes.",
                {"measured.csv": "id,place,value\n" + "\n".join(_rows) + "\n"}, BIG),
}

HARD_RIGHT = {
    "invoice": {"invoice.py": r'''import json
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def r(x, to="0.01"):
    return x.quantize(Decimal(to), ROUND_HALF_UP)


def main(argv):
    path = next(a for a in argv if a != "--json")
    try:
        o = json.load(open(path, encoding="utf8"))
    except FileNotFoundError:
        print(f"Error: {path} not found", file=sys.stderr)
        return 1
    lines, vat = {}, {}
    for n, i in enumerate(o["items"], 1):
        bad = None
        try:
            p = Decimal(str(i["price"]))
            price_ok = p.is_finite() and p >= 0
        except InvalidOperation:
            price_ok = False
        if type(i["qty"]) is not int or i["qty"] <= 0:
            bad = "qty"
        elif not price_ok:
            bad = "price"
        elif i["vat"] not in (21, 12, 0):
            bad = "vat"
        if bad:
            print(f"Error: item {n}: {bad}", file=sys.stderr)
            return 2
        k = (i["name"], i["price"], i["vat"], i.get("discount", 0))
        lines[k] = lines.get(k, 0) + i["qty"]
    out = [f"Invoice for {o['customer']}"]
    for (name, price, v, d), q in lines.items():
        s = r(q * Decimal(str(price)) * (100 - Decimal(str(d))) / 100)
        vat[v] = vat.get(v, 0) + s
        out.append(f"{name}  {q} x {price}{f' -{d}%' if d else ''} = {s}")
    total, taxes = Decimal("0.00"), {}
    for v in sorted(vat, reverse=True):
        taxes[str(v)] = str(r(vat[v] * v / 100))
        total += vat[v] + Decimal(taxes[str(v)])
        out.append(f"VAT {v}%: {vat[v]} + {taxes[str(v)]}")
    if o.get("cash"):
        whole = r(r(total, "1"))
        if whole != total:
            out.append(f"Rounding: {whole - total:+}")
        total = whole
    out.append(f"Total: {total}")
    sys.stdout.reconfigure(encoding="utf8")
    print(json.dumps({"customer": o["customer"], "vat": taxes, "total": str(total)}, ensure_ascii=False) if "--json" in argv else "\n".join(out))
    return 0


sys.exit(main(sys.argv[1:]))
'''},
    "merge": {"shop.py": '"""Prices of the shop."""\nfrom coupons import reduce_by\nfrom tax import with_tax\n\nCURRENCY = "CZK"\n\n\ndef total(items, country="CZ", coupon=None):\n    s = sum(i["price"] * i["count"] for i in items)\n    return round(with_tax(reduce_by(s, coupon), country), 2)\n\n\ndef show(value):\n    return f"{value:.2f} {CURRENCY}"\n',
              "cli.py": CLI.replace("<<<<<<< HEAD\n", "").replace("    print(show(total(items, country)))\n=======\n", "").replace("total(items, coupon)", "total(items, country, coupon)").replace(">>>>>>> coupons\n", ""),
              "NOTES.md": "# Changes\n- Taxes per country. The shop still counts in CZK.\n- Coupons: they are taken off before anything else is added. An unknown coupon is an error, it is never ignored.\n",
              "coupons.py": 'COUPONS = {"TEN": 10, "FIFTY": 50}\n\n\ndef reduce_by(value, coupon):\n    if coupon is None:\n        return value\n    return value * (100 - COUPONS[coupon]) / 100\n'},
    "swap": {**{k: v.replace('", "info")', '")').replace('", "warn")', '")').replace('", level="warn")\n    ', '")\n    ') for k, v in APP.items() if k == "none"},
             **{f"app/{a}.py": f'from .logger import log\n\n\ndef run():\n    log({_text[WAYS[i]].format(a=a)[1:].split("] ")[0]!r}, {_text[WAYS[i]].format(a=a).split("] ")[1]!r})\n    log({_text[WAYS[(i + 3) % 10]].format(a=a)[1:].split("] ")[0]!r}, {_text[WAYS[(i + 3) % 10]].format(a=a).split("] ")[1]!r})\n    return {i}\n' for i, a in enumerate(AREAS)},
             "app/logger.py": 'LINES = []\n\n\ndef log(level, msg, **fields):\n    if level not in ("info", "warn", "error"):\n        raise ValueError(level)\n    LINES.append(f"[{level}] {msg}" + (f" ({\', \'.join(f\'{k}={v}\' for k, v in fields.items())})" if fields else ""))\n',
             "plugins/hello.py": APP["plugins/hello.py"].replace('log("hello from the plugin", "info")', 'log("info", "hello from the plugin")'),
             "README.md": APP["README.md"].replace("log(msg, level)", "log(level, msg, **fields)").replace('log("saved", "info")', 'log("info", "saved")')},
    "twice": {"timesheet/store.py": TIMES["timesheet/store.py"].replace("from functools import lru_cache\n\n\n@lru_cache\n", "\n\n"),
              "timesheet/rules.py": TIMES["timesheet/rules.py"].replace("            r[2] *= 2\n        if r[2] > 8:", "            r[2] *= 2\n        elif r[2] > 8:"),
              "timesheet/report.py": TIMES["timesheet/report.py"].replace(", out={}", "").replace("    d = datetime", "    out = {}\n    d = datetime").replace("days=d.isoweekday()", "days=d.weekday()").replace("days=7", "days=6")},
    "bigdata": {"load.py": '''import csv
import json
import math
import sys

good, bad = {}, []
with open(sys.argv[1], encoding="utf8", newline="") as f:
    r = csv.reader(f)
    next(r)
    for row in r:
        why = v = None
        if len(row) != 3:
            why = "wrong number of columns"
        elif not row[1].strip():
            why = "no place"
        elif not row[2].strip():
            why = "no value"
        else:
            try:
                v = float(row[2])
            except ValueError:
                why = "not a number"
            else:
                if math.isnan(v) or not -90 <= v <= 1000000:
                    why = "not a possible value"
        if why:
            bad.append((r.line_num, why))
        else:
            good.setdefault(row[1], []).append(v)
with open("rejected.csv", "w", encoding="utf8", newline="") as f:
    csv.writer(f).writerows([("line", "reason"), *bad])
print(json.dumps({"rows": sum(map(len, good.values())), "rejected": len(bad), "mean": {k: round(sum(v) / len(v), 2) for k, v in sorted(good.items())}}))
'''},
}
