"""Tool server: sums, dates and units. Speaks MCP as JSON lines on stdin and stdout. Only the standard library; nothing here runs text as code."""
import ast
import datetime as dt
import json
import math
import operator as op
import statistics
import sys

sys.set_int_max_str_digits(5000)
BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.FloorDiv: op.floordiv, ast.Mod: op.mod}
ONE = {ast.USub: op.neg, ast.UAdd: op.pos}
NAMES = {"pi": math.pi, "e": math.e}
CALLS = {"abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt, "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp, "floor": math.floor, "ceil": math.ceil, "gcd": math.gcd,
         "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "radians": math.radians, "degrees": math.degrees,
         "sum": lambda *x: math.fsum(x) if any(isinstance(y, float) for y in x) else sum(x), "mean": lambda *x: statistics.mean(x), "median": lambda *x: statistics.median(x), "stdev": lambda *x: statistics.stdev(x)}
# unit: (kind, how many of the base unit)
UNITS = {k: ("length", v) for k, v in {"mm": .001, "cm": .01, "m": 1, "km": 1000, "in": .0254, "ft": .3048, "yd": .9144, "mi": 1609.344, "nmi": 1852}.items()}
UNITS |= {k: ("mass", v) for k, v in {"mg": 1e-6, "g": .001, "dkg": .01, "kg": 1, "t": 1000, "oz": .028349523125, "lb": .45359237}.items()}
UNITS |= {k: ("volume", v) for k, v in {"ml": .001, "cl": .01, "dl": .1, "l": 1, "m3": 1000, "tsp": .00492892159375, "tbsp": .01478676478125, "cup": .2365882365, "floz": .0295735295625, "gal": 3.785411784}.items()}
UNITS |= {k: ("area", v) for k, v in {"cm2": 1e-4, "m2": 1, "ha": 1e4, "km2": 1e6, "ft2": .09290304, "acre": 4046.8564224}.items()}
UNITS |= {k: ("speed", v) for k, v in {"m/s": 1, "km/h": 1 / 3.6, "mph": .44704, "kn": 1852 / 3600}.items()}
UNITS |= {k: ("data", v) for k, v in {"B": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40}.items()}
UNITS |= {k: ("energy", v) for k, v in {"J": 1, "kJ": 1e3, "cal": 4.184, "kcal": 4184, "Wh": 3600, "kWh": 3.6e6}.items()}
UNITS |= {k: ("time", v) for k, v in {"s": 1, "min": 60, "h": 3600, "day": 86400, "week": 604800}.items()}


def value(n):
    if isinstance(n, ast.Expression):
        return value(n.body)
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return n.value
    if isinstance(n, ast.Name) and n.id in NAMES:
        return NAMES[n.id]
    if isinstance(n, ast.UnaryOp) and type(n.op) in ONE:
        return ONE[type(n.op)](value(n.operand))
    if isinstance(n, ast.BinOp):
        a, b = value(n.left), value(n.right)
        if isinstance(n.op, ast.Pow):
            if isinstance(a, int) and isinstance(b, int) and (abs(b) > 10000 or b > 0 and a.bit_length() * b > 16000):
                raise ValueError("the result is too big")
            return a ** b
        if type(n.op) in BIN:
            if isinstance(n.op, ast.Mult) and isinstance(a, int) and isinstance(b, int) and a.bit_length() + b.bit_length() > 16000:
                raise ValueError("the result is too big")
            return BIN[type(n.op)](a, b)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
        args = [y for x in n.args for y in ([value(z) for z in x.elts] if isinstance(x, (ast.List, ast.Tuple)) else [value(x)])]
        if n.func.id == "factorial" and len(args) == 1:
            if not isinstance(args[0], int) or args[0] > 1000:
                raise ValueError("factorial takes whole numbers up to 1000")
            return math.factorial(args[0])
        if n.func.id in CALLS:
            return CALLS[n.func.id](*args)
    raise ValueError(f"'{ast.unparse(n)}' is not allowed. Use numbers, + - * / // % ** and {', '.join(CALLS)}, factorial, pi, e")


def calculate(a):
    text = str(a["expression"]).replace("^", "**").replace("\u00d7", "*").replace("\u00f7", "/").replace("\u2212", "-").strip()
    if len(text) > 2000:
        raise ValueError("the expression is too long")
    r = value(ast.parse(text, mode="eval"))
    if isinstance(r, complex):
        raise ValueError("the result is not a real number")
    return f"{text} = {repr(r) if isinstance(r, int) else format(r, '.12g')}"


def day(s):
    s = str(s).strip()
    if s.lower() == "today":
        return dt.date.today()
    for f in ("%Y-%m-%d", "%d.%m.%Y", "%d. %m. %Y"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    raise ValueError(f"'{s}' is not a date. Write it as 2027-01-31")


def dates(a):
    d, said = day(a["date"]), lambda x: f"{x:%A} {x.day} {x:%B} {x.year} ({x.isoformat()}, week {x.isocalendar()[1]})"
    if a.get("until"):
        e = day(a["until"])
        first, last = sorted((d, e))
        n, months = (last - first).days, (last.year - first.year) * 12 + last.month - first.month - (last.day < first.day)
        full, rest = divmod(n, 7)
        work = full * 5 + sum((first.weekday() + i) % 7 < 5 for i in range(1, rest + 1))
        return f"From {said(d)} to {said(e)}: {(e - d).days} days, that is {full} weeks and {rest} days, or {months} whole months. Working days Monday to Friday, without the first day and without regard to holidays: {work}."
    if any(a.get(k) for k in ("add_days", "add_weeks", "add_months")):
        m = d.month - 1 + int(a.get("add_months") or 0)
        y, m = d.year + m // 12, m % 12 + 1
        last = (dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(1)).day
        return said(dt.date(y, m, min(d.day, last)) + dt.timedelta(days=int(a.get("add_days") or 0) + 7 * int(a.get("add_weeks") or 0)))
    return said(d)


def convert(a):
    n, f, t = float(a["amount"]), str(a["from"]).strip(), str(a["to"]).strip()
    heat = {"C": (lambda x: x, lambda x: x), "F": (lambda x: (x - 32) / 1.8, lambda x: x * 1.8 + 32), "K": (lambda x: x - 273.15, lambda x: x + 273.15)}
    c, b = f.strip("\u00b0"), t.strip("\u00b0")
    if c in heat and b in heat:
        return f"{n:.12g} {f} = {heat[b][1](heat[c][0](n)):.10g} {t}"
    low = {k.lower(): k for k in reversed(UNITS)}
    f, t = (u if u in UNITS else low.get(u.lower(), u) for u in (f, t))
    if f not in UNITS or t not in UNITS or UNITS[f][0] != UNITS[t][0]:
        raise ValueError(f"cannot turn {f} into {t}. Units: {', '.join(UNITS)}, C, F, K")
    return f"{n:.12g} {f} = {n * UNITS[f][1] / UNITS[t][1]:.10g} {t}"


S, N = {"type": "string"}, {"type": "integer"}
TOOLS = {
    "calculate": (calculate, "Work out a sum exactly. Use it for every sum with more than two small numbers.", {"expression": {**S, "description": "like (1299*0.21+80)/3 or mean(4,8,15)"}}, ["expression"]),
    "dates": (dates, "The weekday of a date, the days between two dates, or a date some time later.", {"date": {**S, "description": "2027-01-31 or today"}, "until": S, "add_days": N, "add_weeks": N, "add_months": N}, ["date"]),
    "convert": (convert, "Convert units: length, mass, volume, area, speed, data, energy, time, temperature. No currencies.", {"amount": {"type": "number"}, "from": S, "to": S}, ["amount", "from", "to"]),
}


def answer(m):
    if m["method"] == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "exact", "version": "1"}}
    if m["method"] == "tools/list":
        return {"tools": [{"name": k, "description": d, "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": p, "required": r}} for k, (_, d, p, r) in TOOLS.items()]}
    if m["method"] == "tools/call":
        try:
            return {"content": [{"type": "text", "text": TOOLS[m["params"]["name"]][0](m["params"].get("arguments") or {})}]}
        except Exception as e:  # the model reads the reason and tries again
            return {"content": [{"type": "text", "text": f"Error: {e if not isinstance(e, KeyError) else f'{e} is missing'}"}], "isError": True}
    return {}


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf8")
    sys.stdout.reconfigure(encoding="utf8", newline="\n")
    for line in sys.stdin:
        q = json.loads(line)
        if "id" in q:
            print(json.dumps({"jsonrpc": "2.0", "id": q["id"], "result": answer(q)}), flush=True)
