"""Auto model choice: fixed rules first. A trained router may replace them later, only if it beats them (Q13)."""
import re

import catalog

CODE = re.compile(r"\b(code|function|script|bug|refactor|compile|unit tests?|python|javascript|typescript|c\+\+|c#|java|html|css|sql|regex|api|"
                  r"class|program|repo(sitory)?|stack ?trace|exception)\b", re.I)
BUILD = re.compile(r"\b(write|build|make|create|implement|fix|refactor|debug|port|program)\b", re.I)
CAREFUL = re.compile(r"(take your time|think (it through )?(very )?(carefully|hard)|slow and careful|double.?check everything|be very careful)", re.I)
HARD = re.compile(r"\b(refactor|rewrite|migrate|redesign|architecture|codebase|(whole|entire) (project|app|program|repo\w*)|(many|all) (the )?files|complex|complicated|difficult|hard)\b", re.I)
# the two jobs where the slow NemoChonk is clearly better than every Qwen4 (blind reading and two rounds of questions, 26 Dec 2026): Czech texts that somebody will read, and hard logic
CZECH_TEXT = re.compile(r"\b(napi[sš]|sepi[sš]|vytvo[rř]|p[rř]epi[sš]|zformuluj|uprav|dopi[sš])\w*\b.{0,60}?\b(dopis|e-?mail|[cč]l[aá]n|slohov|esej|[uú]vah|refer[aá]t|projev|reklamac|st[ií][zž]nost|[zž][aá]dost|motiva[cč]n|[zž]ivotopis|pov[ií]dk|"
                        r"p[rř][ií]b[eě]h|poh[aá]dk|b[aá]s(e[nň]|ni[cč]k)|ozn[aá]men|pozv[aá]nk|blahop[rř]|zpr[aá]v|recenz|inzer|omluv|vypr[aá]v)", re.I | re.S)
LOGIC = re.compile(r"\b(riddle|brain.?teaser|logic (puzzle|problem|question)|knights and knaves|prove that|olympiad|h[aá]dank|hlavolam|logick\w+ ([uú]loh|h[aá]dan|probl)|doka[zž](te)?\b|"
                   r"kolika? (r[uů]zn\w+ )?zp[uů]sob|in how many (different )?ways)", re.I)
CZECH_CODE = re.compile(r"\b(funkc|skript|k[oó]d|program|aplikac|str[aá]nk|datab[aá]z|makro)", re.I)
HURRY = re.compile(r"\b(quick(ly)?|fast|short answer|asap|rychl[eéo]|narychlo|hned|stru[cč]n[eě]|jen kr[aá]tce)\b", re.I)
FREE = re.compile(r"\b(uncensored|no refusals|without refus\w+|abliterated)\b", re.I)


def code_models(agent):
    """Code goes to the model that won tools/bench-code.py. That is Qwen4 also for hard work: 99% of the checks at 2 minutes a job, the 80B model 80% at 11 minutes (24 Dec 2026)."""
    return ("qwen4-35b",) if agent.models.hw["vram_mb"] < 10000 else ("qwen4-35b", "coder-next")  # the 80B model is far too slow on school PCs


def usual(agent, mode):
    """What Auto takes for an ordinary message; the window shows it before anything is written."""
    return pick(agent, {"mode": mode, "extra": {}}, {"text": "", "blocks": []})[0]


def pick(agent, chat, message):
    """(model id, reason in words)"""
    have = agent.models.models
    text = message["text"]
    kinds = {b.get("kind") for b in message["blocks"] if b["type"] == "file"}

    def first(*ids):
        return next((i for i in (catalog.here(have, x) for x in ids) if i in have), next(iter(have), None))
    if chat["extra"].get("voice"):
        return first("ornith-9b"), "voice"
    if kinds & {"image", "video"}:
        return first(*(("qwen4-35b", "inkling-2") if agent.models.hw["ram_mb"] >= 24000 else ("ornith-9b", "qwen4-35b"))), "reading an image"
    if FREE.search(text):
        return first("qwen4-35b-uncensored"), "no refusals"
    if "nemochonk" in have and agent.models.hw["ram_mb"] >= 24000 and agent.models.hw["vram_mb"] >= 10000 and chat["mode"] != "code" and not HURRY.search(text):
        if LOGIC.search(text):
            return "nemochonk", "hard logic, takes a few minutes"
        if CZECH_TEXT.search(text) and not CZECH_CODE.search(text) and not CODE.search(text):
            return "nemochonk", "a Czech text, takes a few minutes"
    if CAREFUL.search(text):
        return first("qwen4-35b"), "careful"
    if agent.models.hw["ram_mb"] < 24000 and not CAREFUL.search(text):  # the 35B and 80B models do not fit in 16 GB of RAM
        return first("ornith-9b", "qwen4-35b"), "a PC with little memory"
    if chat["mode"] == "code" or (CODE.search(text) and BUILD.search(text)):
        hard = bool(HARD.search(text)) or len(text) > 3000
        return first(*code_models(agent)), "hard code" if hard else "code"
    return first("qwen4-35b", "ornith-9b"), "everyday"
