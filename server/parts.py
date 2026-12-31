"""Live answer parts. The model writes text and marks where a part goes: [[part: kind | what it shows]]. A second, short pass fills in
the part's data, held to a JSON schema by llama.cpp. The window draws it and does all the calculating (INTELLIGENT-UI.md, option B)."""
import asyncio
import json
import re

MARK = re.compile(r"[ \t]*\[\[\s*part\s*:\s*([a-z_]+)\s*(?:\|\s*([^\]\n]*))?\]\][ \t]*", re.I)
MAX_PARTS = 4

_s, _n = {"type": "string"}, {"type": "number"}


def _o(**p):
    return {"type": "object", "properties": p, "required": list(p), "additionalProperties": False}


def _l(item, lo, hi):
    return {"type": "array", "items": item, "minItems": lo, "maxItems": hi}


KINDS = {  # kind: (when to use it, schema)
    "stats": ("2 to 4 key numbers side by side", _o(items=_l(_o(label=_s, value=_s, note=_s), 2, 4))),
    "table": ("comparing more than 4 facts", _o(title=_s, columns=_l(_s, 2, 6), rows=_l(_l(_s, 2, 6), 1, 14))),
    "chart": ("numbers that are easier to see than to read", _o(title=_s, type={"enum": ["bar", "line", "pie"]}, unit=_s, labels=_l(_s, 2, 14),
              series=_l(_o(name=_s, values=_l(_n, 2, 14)), 1, 3))),
    "calculator": ("the user will change a value: loan, tip, speed, dose, conversion", _o(title=_s, inputs=_l(_o(
        id={"type": "string", "pattern": "^[a-z][a-z0-9_]{0,11}$"}, label=_s, min=_n, max=_n, step=_n, value=_n, unit=_s), 1, 4),
        results=_l(_o(label=_s, formula=_s, unit=_s, digits={"type": "integer", "minimum": 0, "maximum": 4}), 1, 4))),
    "tabs": ("2 to 5 alternatives the user looks at one by one", _o(tabs=_l(_o(label=_s, text=_s), 2, 5))),
    "choices": ("the user should pick how to go on", _o(question=_s, options=_l(_s, 2, 5))),
    "checklist": ("anything to tick off: packing, shopping, to-do, preparation", _o(title=_s, items=_l(_o(text=_s, note=_s), 2, 14))),
    "timeline": ("events in time", _o(title=_s, items=_l(_o(when=_s, title=_s, text=_s), 2, 10))),
    "quiz": ("the user wants to be tested", _o(title=_s, questions=_l(_o(question=_s, options=_l(_s, 2, 5),
             right={"type": "integer", "minimum": 1, "maximum": 5, "description": "number of the right option, from 1"}, why=_s), 1, 10))),
    "steps": ("a procedure of 3 or more steps", _o(title=_s, items=_l(_o(title=_s, text=_s), 2, 10))),
    "diff": ("a text before and after a rewrite", _o(title=_s, before=_s, after=_s)),
    "callout": ("one warning that must not be missed", _o(title=_s, text=_s)),
    "form": ("you need several answers from the user", _o(title=_s, fields=_l(_o(label=_s, type={"enum": ["text", "number", "choice"]},
             options=_l(_s, 0, 6)), 1, 6), button=_s)),
    "chess": ("a chess position or game", _o(title=_s, fen={"type": "string", "description": "start position, or an empty string for the normal one"},
              moves=_l({"type": "string", "description": "one move in SAN or UCI"}, 0, 80), note=_s)),
}

RULES = """
Live parts: the window can draw small interactive parts inside your answer. To place one, write a line of its own:
[[part: kind | what it shows, with the numbers or items it needs]]
Kinds: """ + "; ".join(f"{k} ({w[0]})" for k, w in KINDS.items()) + """.
Use a part only when the user will change a value, compare more than 4 things, follow a sequence, tick things off, be tested, or read numbers from a chart.
Otherwise plain text: facts, opinions, translations, short explanations, code and letters never get a part. Most answers have none; at most 3.
For these kinds always use a part, never the canvas, a file or a written list.
First answer in 1 or 2 sentences of text, then the part. Never repeat a part's content as text, and never write its data yourself. Examples:
User: What is the capital of Peru? -> only its name, in plain text.
User: Translate "good night" to Czech. -> only the translation, in plain text.
User: How much is the monthly payment on a loan? -> It depends on 3 numbers; move the sliders. [[part: calculator | monthly payment from amount, yearly interest and years]]
User: What do I need for a weekend at the lake? -> Pack light and add something warm for the evening. [[part: checklist | packing list for a weekend at the lake: clothes, swimming, food, documents]]"""
SIMPLE = """
Visual answers are set to Simple. Answer in plain text. Only if the user asks for a chart, calculator, quiz or checklist by name, write a line of its own:
[[part: kind | what it shows]] with kind one of """ + ", ".join(KINDS) + "."

# who names the form, gets it: the small models otherwise write such a list or table by hand in one of ten cases (28 Dec 2026)
WISHES = [(k, re.compile(w, re.I)) for k, w in (
    ("chart", r"\b(as|in|into) an?\b[^.?!\n]{0,25}\b(chart|graph)\b|\b(draw|make|create|plot|show|give me)\b[^.?!\n]{0,40}\b(chart|graph)\b|\b(jako|do|v|nakresli|uka[zž]|ud[eě]lej|vytvo[rř])\b[^.?!\n]{0,40}\bgraf(u|em)?\b"),
    ("checklist", r"\bcheck.?list\b|\b(packing|shopping|to.?do) list\b|\b(kontroln[ií]|n[aá]kupn[ií]) seznam|\bseznam (v[eě]c[ií]|[uú]kol[uů])"),
    ("quiz", r"\bquiz\b|\btest me\b|\bkv[ií]z|\b(vyzkou[sš]ej|zkou[sš]ej|otestuj) m[eě]\b"),
    ("timeline", r"\btime.?line\b|\b[cč]asov(á|a|ou|é|e) os[auye]\b"),
    ("chess", r"\bchess ?board\b|\b(moves?|position|opening|game)\b[^.?!\n]{0,60}\bon (a|the) board\b|\b[sš]achovnic"),
    ("diff", r"\bshow me what (you |has |was )?changed\b|\buka[zž]\w* (mi )?,? ?co (jsi|se) zm[eě]n"),
    ("calculator", r"\blet me (change|adjust|move) the\b|\bkalkula[cč]k"))]
ASKS = re.compile(r"\s*(who|what is|what's|what does|what are|why|when|where|which|kdo|co je|co jsou|pro[cč]|kdy|kde|kter)", re.I)  # a question about such a thing is no wish for one
OTHER = re.compile(r"\b(files?|save|script|code|function|python|javascript|html|css|web ?page|app|program|excel|csv|pdf|canvas|picture|image|soubor\w*|skript\w*|k[oó]d\w*|aplikac\w*|str[aá]nk\w*|obr[aá]z\w*|tabulk\w*)\b", re.I)


# "Is A or B better?" wants a few sentences; the small models like to add a table or a card with A and B to pick from (28 Dec 2026)
ADVICE = re.compile(r"(?=.*\b(or|nebo)\b)(?=.*\b(better|nicer|easier|wiser|smarter|should (i|we)|lep[sš][ií]|l[eé]pe|rad[sš]i|rad[eě]ji|m[aá]m(e)? (se|si|za[cč][ií]t|j[ií]t|jet|koupit|vz[ií]t))\b)[^.!?\n]{8,140}\?\s*$", re.I)


def advice(text):
    """True for one short question which of two things is better."""
    return bool(ADVICE.match(text.strip())) and not wished(text) and not OTHER.search(text)


def wished(text):
    """The kind of part that the user asks for by its name, or None; not when it shall become a file or a program."""
    return None if ASKS.match(text) or OTHER.search(text) else next((k for k, w in WISHES if w.search(text)), None)


FUNCS = {"min", "max", "round", "floor", "ceil", "sqrt", "pow", "log", "log10", "exp", "abs", "if"}
TOKEN = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)|([A-Za-z_]\w*)|(<=|>=|==|!=|\*\*|[-+*/%^(),<>=]))")


def formula_error(src, ids):
    """Read the formula the way the window does; the reason it cannot be calculated, or None."""
    toks, at = [], 0
    src = src.strip()
    while at < len(src):
        m = TOKEN.match(src, at)
        if not m or m.end() == at:
            return f"cannot read {src[at:at + 12]!r}"
        toks.append(("n", m[1]) if m[1] else ("id", m[2]) if m[2] else ("op", m[3]))
        at = m.end()
    pos = 0

    def peek():
        return toks[pos][1] if pos < len(toks) else None

    def expr(level=0):
        nonlocal pos
        ops = [("<", ">", "<=", ">=", "==", "=", "!="), ("+", "-"), ("*", "/", "%")]
        if level == 3:
            return power()
        expr(level + 1)
        while peek() in ops[level] and toks[pos][0] == "op":
            pos += 1
            expr(level + 1)

    def power():
        nonlocal pos
        if peek() in ("-", "+"):
            pos += 1
            return power()
        atom()
        if peek() in ("^", "**"):
            pos += 1
            power()

    def atom():
        nonlocal pos
        if pos >= len(toks):
            raise ValueError("it ends too early")
        kind, t = toks[pos]
        pos += 1
        if kind == "n":
            return
        if kind == "id":
            if t in ids and peek() != "(":  # an input may have the name of a function: "round"
                return
            if t in FUNCS:
                if peek() != "(":
                    raise ValueError(f"{t} needs brackets")
                pos += 1
                expr()
                while peek() == ",":
                    pos += 1
                    expr()
                if peek() != ")":
                    raise ValueError("a bracket is missing")
                pos += 1
            elif t not in ids and t not in ("pi", "e"):
                raise ValueError(f"{t} is not one of the inputs {', '.join(ids)}")
            return
        if t == "(":
            expr()
            if peek() != ")":
                raise ValueError("a bracket is missing")
            pos += 1
            return
        raise ValueError(f"{t} is not expected here")
    try:
        expr()
        return None if pos == len(toks) else f"{toks[pos][1]} is not expected here"
    except ValueError as e:
        return str(e)


def error(kind, d):
    """What the schema cannot check. None when the part can be drawn."""
    try:
        if kind == "table" and any(len(r) != len(d["columns"]) for r in d["rows"]):
            return f"every row needs exactly {len(d['columns'])} cells"
        if kind == "chart":
            if any(len(s["values"]) != len(d["labels"]) for s in d["series"]):
                return f"every series needs exactly {len(d['labels'])} values, one per label"
            if d["type"] == "pie" and any(v < 0 for s in d["series"] for v in s["values"]):
                return "a pie cannot show negative values"
        if kind == "calculator":
            ids = [i["id"] for i in d["inputs"]]
            if len(set(ids)) != len(ids):
                return "two inputs have the same id"
            for i in d["inputs"]:
                if not i["min"] < i["max"] or i["step"] <= 0:
                    return f"input {i['id']}: min must be below max and step above 0"
                i["value"] = min(max(i["value"], i["min"]), i["max"])
            for r in d["results"]:
                if why := formula_error(r["formula"], ids):
                    return f"formula {r['formula']!r}: {why}. Use only + - * / ^ ( ), < > <= >= = != inside if(condition, then, else), {', '.join(sorted(FUNCS))} and the input ids"
        if kind == "quiz" and any(q["right"] > len(q["options"]) for q in d["questions"]):
            return "'right' must be the number of one of the options"
        if kind == "form" and any(f["type"] == "choice" and len(f["options"]) < 2 for f in d["fields"]):
            return "a choice field needs at least 2 options"
        if kind == "chess":
            import chessrules
            try:
                d["fens"], d["sans"] = chessrules.replay(d["fen"], d["moves"])
            except ValueError:  # often the position after the moves was given: then the moves work from the normal start
                if not d["moves"]:
                    raise
                d["fens"], d["sans"] = chessrules.replay("", d["moves"])
                d["fen"] = ""
        return None
    except (KeyError, TypeError, ValueError) as e:
        return str(e)


def as_rows(d):
    """The data of a broken part as plain table rows, so that nothing is lost."""
    out = []

    def walk(k, x):
        if isinstance(x, dict):
            for a, b in x.items():
                walk(f"{k} {a}".strip(), b)
        elif isinstance(x, list):
            if all(not isinstance(y, (dict, list)) for y in x):
                out.append([k, ", ".join(map(str, x))])
            else:
                for i, y in enumerate(x, 1):
                    walk(f"{k} {i}".strip(), y)
        else:
            out.append([k, str(x)])
    walk("", d)
    return out[:40]


def made_up(kind, d, seen):
    """Numbers of a chart or of readouts that appear nowhere in the chat."""
    if kind not in ("chart", "stats"):
        return []
    text = " ".join(seen).replace("\u00a0", " ")
    have = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", text) if x.replace(",", "").strip(".")}
    vals = [v for s in d["series"] for v in s["values"]] if kind == "chart" else \
        [float(x.replace(",", "")) for i in d["items"] for x in re.findall(r"\d[\d,]*\.?\d*", i["value"])]
    return [v for v in vals if not any(abs(abs(v) - h) < 1e-6 + abs(h) * 0.006 for h in have)]


async def fill(agent, msgs, kind, about, seen, slot="main"):
    """Second pass for one part. Returns (state, data, note); state is ready or broken."""
    ask = (f"Now give the data for this live part of your answer. Kind: {kind}. It shows: {about or 'what your answer describes'}. "
           "Take every number and name from this chat; do not invent measurements. Short labels.")
    if kind == "calculator":
        ask += " Formulas use the input ids, + - * / ^ ( ) and min, max, round, sqrt, pow, log, exp. A percent input of 5 means 5, so divide it by 100 in the formula."
    talk = msgs + [{"role": "user", "content": ask}]
    d, why = None, ""
    for attempt in range(2):
        r = await agent.models.chat(slot, talk, temperature=0, max_tokens=2600, chat_template_kwargs={"enable_thinking": False},
                                    response_format={"type": "json_schema", "json_schema": {"name": kind, "strict": True, "schema": KINDS[kind][1]}})
        try:
            d = json.loads(r["text"])
            why = await asyncio.to_thread(error, kind, d)  # a long chess game takes seconds, and VOSA would stand still
        except ValueError:
            why = "the JSON is cut off or broken; make it shorter"
        if not why:
            note = "The numbers in this part are the model's own estimate." if made_up(kind, d, seen) else ""
            return "ready", d, note
        talk = talk + [{"role": "assistant", "content": r["text"][:6000]}, {"role": "user", "content": f"That does not work: {why}. Send the corrected data."}]
    return "broken", {"rows": as_rows(d) if d else []}, why


def split(blocks):
    """Replace the marks in the text blocks by waiting parts. Returns the new list and the parts."""
    import uuid
    out, parts = [], []
    for b in blocks:
        if b["type"] != "text" or not MARK.search(b["text"]):
            out.append(b)
            continue
        at, first = 0, True
        for m in MARK.finditer(b["text"]):
            before = b["text"][at:m.start()].strip("\n")
            at = m.end()
            if before.strip():
                out.append({**b, "text": before} if first else {"type": "text", "id": uuid.uuid4().hex[:8], "text": before})
                first = False
            kind = m[1].lower()
            if kind in KINDS and len(parts) < MAX_PARTS:
                p = {"type": "part", "id": uuid.uuid4().hex[:8], "kind": kind, "about": (m[2] or "").strip(), "state": "waiting", "data": None}
                out.append(p)
                parts.append(p)
            elif (m[2] or "").strip():  # not a kind VOSA has: keep the words, an answer must not vanish
                out.append({"type": "text", "id": uuid.uuid4().hex[:8], "text": m[2].strip()})
        rest = b["text"][at:].strip("\n")
        if rest.strip():
            out.append({"type": "text", "id": uuid.uuid4().hex[:8], "text": rest})
    return out, parts


def install(app):
    agent = app.agent

    def rules(chat):
        if chat["mode"] != "chat" or chat["extra"].get("voice"):
            return ""
        return RULES if (agent.db.get("visual") or "rich") == "rich" else SIMPLE

    async def after(chat, turn, msgs):
        """Runs when the text of an answer is complete."""
        turn.blocks[:], parts = split(turn.blocks)
        if not parts:
            return
        agent.emit("blocks", {"chat": chat["id"], "message": turn.mid, "blocks": turn.blocks})
        turn.save()
        seen = [str(m.get("content") or "") for m in msgs if m["role"] != "system"]
        for p in parts:
            p["state"], p["data"], p["note"] = await fill(agent, msgs, p["kind"], p["about"], seen)
            turn.push(p)
            turn.save()

    async def before(chat, turn, last):
        """The form that the message names is added to it as a note, which stays there, so that nothing is read again later."""
        free = rules(chat) and not last["meta"].get("part") and not any(b["type"] in ("flow", "file") for b in last["blocks"])
        kind = (wished(last["text"]) or ("none" if advice(last["text"]) else None)) if free else None
        if kind:
            say = "Give your advice in a few sentences of plain text, without a live part." if kind == "none" else f"Show it with a live part: 1 or 2 sentences, then the line [[part: {kind} | what it shows]]."
            last["meta"].update(part=kind, note=f"{last['meta'].get('note') or ''} {say}".strip())
            app.db.save_message(last["id"], last["text"], last["blocks"], last["llm"] or [], last["meta"])
    agent.before_answer.append(before)
    agent.prompt_parts.append(rules)
    agent.after_answer.append(after)

    async def post_part(req):
        """What the user did in a part (ticks, answers, slider positions); it stays in this chat only."""
        from aiohttp import web
        d = await req.json()
        m = next(m for m in app.db.messages(d["chat"], llm=True) if m["id"] == d["message"])
        b = next(b for b in m["blocks"] if b["id"] == d["id"] and b["type"] == "part")
        b["kept"] = d["kept"]
        turn = agent.turns.get(d["chat"])
        for x in turn.blocks if turn and turn.mid == d["message"] else ():  # other parts of this answer are still being made, and it is saved again
            if x["id"] == d["id"]:
                x["kept"] = d["kept"]
        app.db.save_message(m["id"], m["text"], m["blocks"], m["llm"], m["meta"])
        return web.json_response({})
    app.web.router.add_post("/api/part", post_part)
