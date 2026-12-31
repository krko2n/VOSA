"""Tool server: sums, dates and units. Speaks MCP as JSON lines on stdin and stdout. Only the standard library; nothing here runs text as code.
Numbers are fractions as long as they can be, so 0.1 is a tenth. "=" means exact, "≈" means rounded."""
import ast
import datetime as dt
import json
import math
import re
import statistics
import sys
from fractions import Fraction as F

sys.set_int_max_str_digits(5000)
BITS = 16000  # of the biggest whole number


def fits(x):
    if isinstance(x, F) and max(x.numerator.bit_length(), x.denominator.bit_length()) > BITS or isinstance(x, float) and not math.isfinite(x):
        raise ValueError("the result is too big")
    if isinstance(x, complex):
        raise ValueError("the result is not a real number")
    return x if isinstance(x, (F, float)) else F(x)


def whole(x, what="this"):
    if not isinstance(x, F) or x.denominator != 1:
        raise ValueError(f"{what} takes whole numbers")
    return x.numerator


def power(a, b):
    if isinstance(a, F) and isinstance(b, F) and b.denominator == 1:
        if max(a.numerator.bit_length(), a.denominator.bit_length()) * abs(b.numerator) > BITS and abs(a) != 1 and a:
            raise ValueError("the result is too big")
        return a ** b.numerator
    if isinstance(a, F) and a >= 0 and b == F(1, 2):
        return root(a)
    return float(a) ** float(b)


def root(x):
    if x < 0:
        raise ValueError("a negative number has no real square root")
    if isinstance(x, F):
        n, d = math.isqrt(x.numerator), math.isqrt(x.denominator)
        if n * n == x.numerator and d * d == x.denominator:
            return F(n, d)
    return math.sqrt(x)


def rounded(x, n=F(0)):
    """Half goes up, as at school and in a shop."""
    n = whole(n, "round, the number of places,")
    if abs(n) > 300:
        raise ValueError("too many places")
    t = abs(F(x) if isinstance(x, F) else F(repr(x))) * F(10) ** n
    return math.floor(t + F(1, 2)) / F(10) ** n * (1 if x >= 0 else -1)


def snap(x):
    """64**(1/3) is 3.9999999999999996 here, and that is 4."""
    return round(x) if isinstance(x, float) and abs(x - round(x)) < 1e-12 * max(1, abs(x)) else x


def logarithm(x, base=None):
    if base is None:
        raise ValueError("log needs its base: write log10(x), ln(x) or log(x, base)")
    if isinstance(x, F) and isinstance(base, F) and x > 0 and base > 0 and base != 1:
        n = round(math.log(x) / math.log(base))
        if abs(n) < 2000 and base ** n == x:
            return F(n)
    return math.log(x) / math.log(base)


def factorial(x):
    if not 0 <= whole(x, "factorial") <= 1000:
        raise ValueError("factorial takes whole numbers from 0 to 1000")
    return math.factorial(x.numerator)


def choose(f, name):
    def run(n, k):
        if not 0 <= whole(k, name) <= whole(n, name) <= 1000:
            raise ValueError(f"{name}(n, k) takes whole numbers up to 1000 with k at most n")
        return f(n.numerator, k.numerator)
    return run


def flat(f):
    return lambda x: float(f"{f(float(x)):.15f}")  # sin(pi) is 0


def turn(f, name):
    """Sine, cosine and tangent of whole degrees, right where they are simple."""
    def run(x):
        x = F(x) % 360
        if name == "tand" and x % 180 == 90:
            raise ValueError("the tangent of this angle does not exist")
        known = {"sind": {0: 0, 30: F(1, 2), 90: 1, 150: F(1, 2), 180: 0, 210: -F(1, 2), 270: -1, 330: -F(1, 2)}, "cosd": {0: 1, 60: F(1, 2), 90: 0, 120: -F(1, 2), 180: -1, 240: -F(1, 2), 270: 0, 300: F(1, 2)},
                 "tand": {0: 0, 45: 1, 135: -1, 180: 0, 225: 1, 315: -1}}[name]
        return known[x] if x in known else f(math.radians(x))
    return run


def total(*x):
    return sum(x, F(0)) if all(isinstance(y, F) for y in x) else math.fsum(x)


def some(f, least=1):
    def run(*x):
        if len(x) < least:
            raise ValueError(f"this needs at least {least} numbers")
        return f(x if all(isinstance(y, F) for y in x) else [float(y) for y in x])
    return run


NAMES = {"pi": math.pi, "e": math.e}
CALLS = {"abs": abs, "round": rounded, "min": some(min), "max": some(max), "sum": total, "mean": some(lambda x: total(*x) / len(x)), "median": some(statistics.median), "stdev": some(lambda x: root(statistics.variance(x)), 2),
         "sqrt": root, "floor": lambda x: math.floor(snap(x)), "ceil": lambda x: math.ceil(snap(x)), "gcd": lambda *x: math.gcd(*(whole(y, "gcd") for y in x)), "lcm": lambda *x: math.lcm(*(whole(y, "lcm") for y in x)), "mod": lambda a, b: a % b,
         "factorial": factorial, "comb": choose(math.comb, "comb"), "perm": choose(math.perm, "perm"), "ln": lambda x: math.log(x), "log10": lambda x: logarithm(x, F(10)), "log2": lambda x: logarithm(x, F(2)), "log": logarithm, "pow": power, "exp": lambda x: math.exp(x),
         "sin": flat(math.sin), "cos": flat(math.cos), "tan": flat(math.tan), "asin": math.asin, "acos": math.acos, "atan": math.atan, "sind": turn(math.sin, "sind"), "cosd": turn(math.cos, "cosd"), "tand": turn(math.tan, "tand"),
         "radians": math.radians, "degrees": math.degrees}
BIN = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b, ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b, ast.Pow: power}


def value(n, text):
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        said = ast.get_source_segment(text, n)
        return fits(F(said) if re.fullmatch(r"[\d_.]+([eE][+-]?\d{1,3})?", said) else n.value)
    if isinstance(n, ast.Name) and n.id in NAMES:
        return NAMES[n.id]
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
        x = value(n.operand, text)
        return -x if isinstance(n.op, ast.USub) else x
    if isinstance(n, ast.BinOp) and type(n.op) in BIN:
        return fits(BIN[type(n.op)](value(n.left, text), value(n.right, text)))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in CALLS and not n.keywords:
        if n.func.id == "round" and len(n.args) == 2 and isinstance(n.args[0], ast.Constant) and type(n.args[0].value) is int:  # round(1234,56): a comma that should be a point
            raise ValueError(f"{n.args[0].value} is a whole number already. Write decimals with a point, like round(1234.5678, 2)")
        args = [y for x in n.args for y in ([value(z, text) for z in x.elts] if isinstance(x, (ast.List, ast.Tuple)) else [value(x, text)])]
        try:
            return fits(CALLS[n.func.id](*args))
        except TypeError:
            raise ValueError(f"{n.func.id} does not take {len(args)} numbers") from None
    raise ValueError(f"'{ast.get_source_segment(text, n)}' is not allowed. Use numbers, + - * / // % ** and {', '.join(CALLS)}, pi, e")


def shown(x, near=False):
    """(sign, text) of a number: all digits when it ends, else 12 of them and at least 6 behind the point."""
    if isinstance(x, F):
        d = x.denominator
        if d == 1 and x.numerator.bit_length() < 1400:
            return "≈" if near else "=", str(x.numerator)
        if d == 1:
            t = str(x.numerator)
            return "≈", f"{t[:-(k := len(t.lstrip('-')) - 1)]}.{t[-k:][:11]}e+{k}"
        twos = fives = 0
        while d % 2 == 0:
            d, twos = d // 2, twos + 1
        while d % 5 == 0:
            d, fives = d // 5, fives + 1
        if d == 1 and max(twos, fives) <= 18:
            n = max(twos, fives)
            t = str(abs(x.numerator) * 10 ** n // x.denominator).rjust(n + 1, "0")
            return "≈" if near else "=", f"{'-' if x < 0 else ''}{t[:-n]}.{t[-n:]}"
        try:
            size = len(str(abs(int(x))))
            if size < 40 and abs(x) >= 1:
                return "≈", shown(rounded(x, F(max(6, 12 - size))))[1]
            x = float(x)
        except OverflowError:
            raise ValueError("the result is too big") from None
    size = len(str(abs(int(x)))) if abs(x) < 1e15 else 0
    return "≈", format(x, f".{min(15, max(12, size + 6)) if size else 12}g")


def calculate(a):
    text = re.sub(r"\bmath\.(?=[a-z])", "", str(a["expression"]).strip().strip("= "))
    for x, y in (("^", "**"), ("\u00d7", "*"), ("\u00b7", "*"), ("\u00f7", "/"), ("\u2212", "-"), ("\u2013", "-"), ("\u00a0", " "), ("\u202f", " ")):
        text = text.replace(x, y)
    text = re.sub(r"(?<![\w.])(\d+)!(?!=)", r"factorial(\1)", text)
    if len(text) > 2000:
        raise ValueError("the expression is too long")
    if re.fullmatch(r"[\d\s.+*/()-]+", text) and re.search(r"(?<![\d.])\d{1,3}(?: \d{3})+(?![\d])", text):
        text = re.sub(r"(?<![\d.])\d{1,3}(?: \d{3})+(?!\d)", lambda m: m[0].replace(" ", ""), text)
    if re.search(r"\d%(?=\s*(?:$|[()*/+,\-]|\s\d))", text):
        raise ValueError("write 20% as 0.20 or 20/100. For the rest of a division write mod(a, b)")
    if re.search(r"\d,\d", text) and re.search(r"\d, ", text) or re.fullmatch(r"[\d\s.,+*/()-]+", text) and "," in text:
        raise ValueError("write decimals with a point and no sign between thousands, like 1234.5")
    try:
        tree = ast.parse(text, mode="eval")
    except (SyntaxError, ValueError):
        raise ValueError("this is no expression. Write it like (1299*0.21+80)/3, with * for every multiplication and factorial(5) for 5!") from None
    r = value(tree.body, text)
    sign, out = shown(r)
    return f"{text} {sign} {out}" + (" (sin, cos and tan take radians; sind, cosd and tand take degrees)" if re.search(r"\b(sin|cos|tan)\(", text) and "pi" not in text else "")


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


def said(x):
    y, w, _ = x.isocalendar()
    return f"{x:%A} {x.day} {x:%B} {x.year} ({x.isoformat()}, week {w}{f' of {y}' if y != x.year else ''})"


def dates(a):
    known = ("date", "until", "add_days", "add_weeks", "add_months", "add_years")
    if more := [k for k in a if k not in known]:
        raise ValueError(f"there is no {', '.join(more)} here. There are: {', '.join(known)}")
    add = {}
    for k in known[2:]:
        x = a.get(k) or 0
        if isinstance(x, bool) or float(x) != int(float(x)):
            raise ValueError(f"{k} takes whole numbers")
        add[k] = int(float(x))
    d = day(a["date"])
    if a.get("until"):
        if any(add.values()):
            raise ValueError("give either until or something to add, not both")
        e = day(a["until"])
        first, last = sorted((d, e))
        n, months = (last - first).days, (last.year - first.year) * 12 + last.month - first.month - (last.day < first.day)
        full, rest = divmod(n, 7)
        work = full * 5 + sum((first.weekday() + i) % 7 < 5 for i in range(1, rest + 1))
        return f"From {said(d)} to {said(e)}: {(e - d).days} days, that is {full} weeks and {rest} days, or {months} whole months. Working days Monday to Friday, without the first day and without regard to holidays: {work}."
    if any(add.values()):
        m = d.month - 1 + add["add_months"] + 12 * add["add_years"]
        y, m = d.year + m // 12, m % 12 + 1
        try:
            last = 31 if m == 12 else (dt.date(y, m + 1, 1) - dt.timedelta(1)).day
            return said(dt.date(y, m, min(d.day, last)) + dt.timedelta(days=add["add_days"] + 7 * add["add_weeks"]))
        except (ValueError, OverflowError):
            raise ValueError("this date is outside the years 1 to 9999") from None
    return said(d)


# unit: (kind, how many of the base unit)
UNITS = {}
for kind, table in {"length": {"mm": ".001", "cm": ".01", "dm": ".1", "m": 1, "km": 1000, "in": ".0254", "ft": ".3048", "yd": ".9144", "mi": "1609.344", "nmi": 1852},
                    "mass": {"mg": ".000001", "g": ".001", "dkg": ".01", "kg": 1, "t": 1000, "oz": ".028349523125", "lb": ".45359237"},
                    "volume": {"ml": ".001", "cl": ".01", "dl": ".1", "l": 1, "hl": 100, "cm3": ".001", "m3": 1000, "tsp": ".00492892159375", "tbsp": ".01478676478125", "cup": ".2365882365", "floz": ".0295735295625", "gal": "3.785411784"},
                    "area": {"cm2": ".0001", "m2": 1, "ha": 10000, "km2": 10**6, "ft2": ".09290304", "acre": "4046.8564224"},
                    "speed": {"m/s": 1, "km/h": "5/18", "mph": ".44704", "kn": "1852/3600"},
                    "data": {"bit": "1/8", "kbit": 125, "Mbit": 125 * 10**3, "Gbit": 125 * 10**6, "B": 1, "kB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40},
                    "energy": {"J": 1, "kJ": 1000, "MJ": 10**6, "cal": "4.184", "kcal": 4184, "Wh": 3600, "kWh": 3600000},
                    "power": {"W": 1, "kW": 1000, "hp": "745.69987158227022"}, "pressure": {"Pa": 1, "hPa": 100, "kPa": 1000, "bar": 100000, "psi": "6894.757293168"},
                    "time": {"s": 1, "min": 60, "h": 3600, "day": 86400, "week": 604800}}.items():
    UNITS |= {k: (kind, F(v)) for k, v in table.items()}
UNITS |= {"MW": ("power", F(10**6)), "MPa": ("pressure", F(10**6)), "mW": ("power", F(1, 1000))}
WORDS = {w: k for k, ws in {"h": "hour hours hr hrs", "min": "minute minutes mins", "s": "second seconds sec", "day": "days d", "week": "weeks", "mi": "mile miles", "ft": "foot feet", "in": "inch inches", "yd": "yard yards", "m": "meter meters metre metres",
                            "km": "kilometer kilometers kilometre kilometres", "cm": "centimeter centimeters", "mm": "millimeter millimeters", "kg": "kilogram kilograms kilo kilos", "g": "gram grams", "lb": "lbs pound pounds", "oz": "ounce ounces", "t": "ton tonne tonnes",
                            "l": "liter liters litre litres", "ml": "milliliter milliliters", "gal": "gallon gallons", "cup": "cups", "acre": "acres", "ha": "hectare hectares", "km/h": "kmh kph", "kn": "knot knots", "J": "joule joules", "W": "watt watts",
                            "C": "celsius", "F": "fahrenheit", "K": "kelvin"}.items() for w in ws.split()}
WORDS.pop("ton")  # 1000 kg here, 907 kg in America
LOW = {k.lower(): k for k in reversed(UNITS)}


def unit(u):
    u = u.replace("²", "2").replace("³", "3")
    if u in ("Kb", "Mb", "Gb", "Tb"):  # megabits in a contract with an internet provider, megabytes in many texts
        raise ValueError(f"{u} can mean bits or bytes. Write {u[0]}bit or {u[0]}B")
    if u in ("Cal", "Cals", "Calories", "calories", "Calorie", "calorie"):
        raise ValueError(f"{u} on food means kcal. Write kcal, or cal for the small one")
    if u in UNITS or u.lower() in WORDS:
        return u if u in UNITS else WORDS[u.lower()]
    if u.lower() in ("mw", "mpa", "mj") or u[:1] == "m" and "M" + u[1:] in UNITS or u[:1] == "M" and "m" + u[1:] in UNITS and len(u) < 4 and u[1:].lower() == u[1:]:  # mJ is not MJ, and Mg is not mg
        raise ValueError(f"{u} is not known, and m and M are not the same: a thousandth and a million")
    return LOW.get(u.lower(), u)


def convert(a):
    if re.fullmatch(r"\s*-?\d{1,3}(,\d{3})+\s*", str(a["amount"])):
        raise ValueError(f"{a['amount']} can mean two numbers. Write decimals with a point and no sign between thousands")
    try:
        n = F(str(a["amount"]).strip().replace(",", "."))
    except (ValueError, ZeroDivisionError):
        raise ValueError("the amount has to be a number") from None
    fits(n)
    f, t = str(a["from"]).strip(), str(a["to"]).strip()
    heat = {"C": (lambda x: x, lambda x: x), "F": (lambda x: (x - 32) * F(5, 9), lambda x: x * F(9, 5) + 32), "K": (lambda x: x - F("273.15"), lambda x: x + F("273.15"))}
    c, b = (WORDS.get(re.sub(r"^(degrees?|deg)\s*", "", x.strip("\u00b0 ").lower()), x.strip("\u00b0 ")).upper() for x in (f, t))
    if c in heat and b in heat:
        x = heat[c][0](n)
        if x < F("-273.15"):
            raise ValueError("this is colder than the lowest temperature there is")
        r, f, t = heat[b][1](x), "°" * (c != "K") + c, "°" * (b != "K") + b
    else:
        f, t = unit(f), unit(t)
        if f not in UNITS or t not in UNITS or UNITS[f][0] != UNITS[t][0]:
            raise ValueError(f"cannot turn {f} into {t}. Units: {', '.join(UNITS)}, C, F, K")
        r = n * UNITS[f][1] / UNITS[t][1]
    sign, out = shown(r)
    return f"{shown(n)[1]} {f} {sign} {out} {t}"


S, N = {"type": "string"}, {"type": "integer"}
TOOLS = {
    "calculate": (calculate, "Work out a sum exactly. Use it for every sum with more than two small numbers. sind, cosd and tand take degrees; also ln, log10, round, mean, comb.", {"expression": {**S, "description": "like (1299*0.21+80)/3 or mean(4,8,15)"}}, ["expression"]),
    "dates": (dates, "The weekday of a date, the days between two dates, or a date some time later.", {"date": {**S, "description": "2027-01-31 or today"}, "until": S, "add_days": N, "add_weeks": N, "add_months": N, "add_years": N}, ["date"]),
    "convert": (convert, "Convert units: length, mass, volume, area, speed, data, energy, power, pressure, time, temperature. No currencies.", {"amount": {"type": "number"}, "from": S, "to": S}, ["amount", "from", "to"]),
}


def answer(m):
    if m["method"] == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "exact", "version": "1"}}
    if m["method"] == "tools/list":
        return {"tools": [{"name": k, "description": d, "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": p, "required": r}} for k, (_, d, p, r) in TOOLS.items()]}
    if m["method"] == "tools/call":
        try:
            return {"content": [{"type": "text", "text": TOOLS[m["params"]["name"]][0](m["params"].get("arguments") or {})}]}
        except OverflowError:
            return {"content": [{"type": "text", "text": "Error: the result is too big"}], "isError": True}
        except ZeroDivisionError:
            return {"content": [{"type": "text", "text": "Error: a division by zero"}], "isError": True}
        except Exception as e:  # the model reads the reason and tries again
            return {"content": [{"type": "text", "text": f"Error: {e if not isinstance(e, KeyError) else f'{e} is missing'}"}], "isError": True}
    return {}


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf8")
    sys.stdout.reconfigure(encoding="utf8", newline="\n")
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and "id" in m:
            print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": answer(m)}), flush=True)
