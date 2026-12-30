"""Instant orders: what Jarvis does without any model. parse() turns a sentence into (name, arguments) or None; everything it does not know for sure goes to the model."""
import re
import time
import unicodedata

NUM = {w: n for n, ws in {0: "zero nula", 1: "one a an jedna jednu jeden", 2: "two dva dve", 3: "three tri", 4: "four ctyri", 5: "five pet", 6: "six sest", 7: "seven sedm", 8: "eight osm", 9: "nine devet",
       10: "ten deset", 11: "eleven jedenact", 12: "twelve dvanact", 15: "fifteen patnact", 20: "twenty dvacet", 25: "twenty-five petadvacet", 30: "thirty tricet", 40: "forty ctyricet", 45: "forty-five",
       50: "fifty padesat", 60: "sixty sedesat", 70: "seventy sedmdesat", 80: "eighty osmdesat", 90: "ninety devadesat", 100: "hundred sto", 0.5: "half pul"}.items() for w in ws.split()}
N = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, NUM), key=len, reverse=True)) + r")"
UNIT = r"(seconds?|sekund\w*|secs?|minut\w*|mins?|hours?|hodin\w*)\b"
SIDE = {"left": "left", "leva": "left", "levo": "left", "vlevo": "left", "doleva": "left", "right": "right", "pravo": "right", "vpravo": "right", "doprava": "right"}
THIS = r"(?:this|it|the|toto|tohle)?\s*(?:window|okno)?"


def plain(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"(?<=\d)\s*%", " percent", s)
    s = re.sub(r"[!?;,\"]+|\.(?=\s|$)", " ", s)
    s = re.sub(r"^(?:(?:please|jarvis|so|okay|ok|yo|hey|hi|hello|well|um|uh|just|ahoj|hele|prosim te|prosim|(?:can|could|would|will) you(?: please)?|muzes|i want you to)\s+)+", "", re.sub(r"\s+", " ", s).strip())
    return re.sub(r"\s+(?:please|prosim|for me|now|right now|thanks|thank you|hned|jarvis)$", "", s).strip()


def number(w):
    w = w.replace(",", ".")
    return NUM[w] if w in NUM else float(w) if "." in w else int(w)


def seconds(n, unit):
    return number(n) * (1 if unit.startswith("s") else 60 if unit.startswith("m") else 3600)


def clock(text, now=None):
    """The time stamp of "at 7", "at half past six", "v 18:30", "at 7 pm"; the next time that hour comes."""
    text = re.sub(r"\b(\d{1,2})\.([0-5]\d)\b(?! ?percent)", r"\1:\2", text)  # the hearing writes 1.15 p.m.
    text = re.sub(r"\b(\d{1,2}) ([0-5]\d)(?= ?[ap]\.? ?m\b)", r"\1:\2", text)  # or 5, 45 p.m.
    m = re.search(rf"\b(?:at|v|ve|o)\s+(?:(half past|quarter past|quarter to|pul|ctvrt na|trictvrte na)\s+)?{N}(?:[:.](\d\d))?\s*(a\.?m\.?|p\.?m\.?|o'?clock|hodin\w*|rano|vecer|odpoledne)?(?=\s|$)", text)
    if not m:
        return None, text
    h, mi, half = number(m[2]), int(m[3] or 0), m[4] or ""
    if h != int(h) or not 0 <= h <= 24:
        return None, text
    h = int(h)
    if m[1]:
        mi = {"half past": 30, "quarter past": 15, "quarter to": -15, "pul": -30, "ctvrt na": -45, "trictvrte na": -15}[m[1]]
    if re.match(r"p|vecer|odpoledne", half) and h < 12:
        h += 12
    t = time.localtime(now)
    day = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    if re.search(r"\b(tomorrow|zitra)\b", text):
        day += 86400
    at = day + h * 3600 + mi * 60
    here = now or time.time()
    if at <= here and h <= 12 and not re.match(r"[ap]|rano|vecer|odpoledne", half) and at + 43200 > here:  # "at 7" said in the afternoon means the evening
        at += 43200
    elif at <= here:
        at += 86400
    return at, (text[:m.start()] + " " + text[m.end():]).replace("tomorrow", " ").replace("zitra", " ")


NEVER = re.compile(r"\b(?:never ?mind|(?<!not )(?<!n't )(?<!nt )forget (?:it|that|about (?:it|that|what))|it'?s (?:really )?nothing|(?:it )?was nothing|by mistake|wasn'?t (?:talking|speaking) to you|to nic|nic nechci|zapomen(?: na to)?|omylem)\b")
VERB = re.compile(r"\b(?:open|close|set|start|play|pause|remind|write|type|move|send|turn|add|subtract|multiply|divide|calculate|show|search|find|click|save|put|otevri|zavri|nastav|zapni|vypni|pust|pripomen|napis|posli|najdi)\b|\b(?:what|who|when|where|how|why|which)(?:'?s|'?re)? (?:is|are|was|were|do|does|did|can|many|much|old|long|far|to|the|time)\b|\b(?:kdo|co|kdy|kde|jak|kolik|proc) (?:je|jsou|byl\w*|se|to)\b")


def nothing(said):
    """"It's nothing, forget it": he was called by mistake. A model once closed a program at these words."""
    t = plain(said)
    m = NEVER.search(t)
    return bool(m) and not VERB.search(NEVER.sub(" ", re.sub(r"(?:about )?what i (?:asked|said|wanted).*", " ", t)))


def unfinished(said):
    """Half a sentence with a pause after it: "no, not 221 times 25 ..." or "in the calculator ...". Then he listens on instead of answering."""
    t = plain(said)
    if re.search(r"\b(?:and|or|but|the|a|for|because)$", t) and len(t.split()) > 1 and not re.match(r"wh|how", t) and not said.rstrip().endswith("?"):
        return True
    if len(t.split()) < 2 or said.rstrip().endswith("?") or VERB.search(t) or re.search(r"\b(?:tell|mute|unmute|lock|make|take|give|explain|translate|stop|thanks?|thank)\b", t) or nothing(said):
        return False
    return bool(re.match(r"(?:no|not|nope|hum|hmm+|um+|uh+|wait|actually|in (?:the|my)|on (?:the|my)|when|if|ne|v|na)\b", t) or re.search(r"\b(?:and|or|but|the|a|to|in|on|at|with|for|then|so|because|a|ale|nebo|do|na|v|s)$", t))


WELL = r"(?:(?:no|well|good|great|perfect|nice|alright|all right|right|super|cool|dobre|fajn|tak|jo|ne|to) )*(?:(?:thank you|thanks|dekuji|dekuju|diky|dik)(?: (?:very much|so much|a lot|moc|mockrat))? )?"
# Three ways to end: "bye" closes the conversation and he waits for his name; "stop listening" closes the microphone; "thank you for today" switches him off.
OFF = (WELL + r"(?:(?:thank you|thanks|dekuji|dekuju|diky|dik)(?: (?:very much|so much|a lot|moc|mockrat))? (?:for|za) (?:today|tonight|the day|your help today|your help for today|dnesek|dnes)|(?:that(?:'?s| is| was| will be|'?ll be)? )?(?:all|it|everything|enough) for (?:today|tonight)"
       r"|(?:we(?:'?re| are)|i(?:'?m| am)) (?:done|finished) for (?:today|tonight|the day)|i (?:do not|don'?t|won'?t|will not) need you (?:any ?more|any longer)?(?: ?(?:today|tonight|for today|for tonight))?|you(?: can|'?re free to| may) (?:go(?: home)?|leave|rest|go off|turn (?:yourself )?off|switch (?:yourself )?off|shut (?:yourself )?down)"
       r"|(?:turn|switch|shut) (?:yourself|jarvis) (?:off|down)|(?:turn|switch|shut) (?:off|down) (?:yourself|jarvis)|good ?night|(?:good ?)?bye for today|see you tomorrow|(?:pro dnesek|na dnesek|pro dnes)(?: je to)? (?:vse|vsechno|konec)|(?:je )?(?:pro dnesek|na dnesek|pro dnes) (?:vse|vsechno)|(?:uz )?te (?:dnes )?(?:uz )?nepotrebuji|vypni se|dobrou(?: noc)?|muzes jit|uvidime se zitra)(?: (?:thank you|thanks|bye|goodbye|good night))?")
BYE = WELL + r"(?:good ?bye|bye(?: ?bye)?|see you(?: later| soon| around)?|(?:talk|speak) to you (?:later|soon)|later|that(?:'?s| is| was| will be|'?ll be) (?:all|it|everything)(?: for now)?|i(?:'?m| am) done(?: for now)?|nothing (?:else|more)|nashle(?:danou)?|na shledanou|mej se|(?:je )?(?:vse|vsechno)|nic vic|sbohem|zatim)(?: (?:thank you|thanks|bye))?"


def parse(said, now=None):
    t = plain(said)
    if nothing(said):
        return "stop", {}
    if not t or len(t) > 160:
        return None
    full = lambda p: re.fullmatch(p, t)
    # ---------- Jarvis himself
    if full(r"(stop|stop it|stop that|cancel|cancel that|never ?mind|forget it|quiet|be quiet|shut up|silence|enough|dost|ticho|zrus to|nech toho|nic)"):
        return "stop", {}
    if full(r"(go to sleep|sleep|stop listening|don'?t listen(?: anymore)?|prestan poslouchat|spi)"):
        return "sleep", {}
    if full(OFF) or full(r"(?:turn|switch|shut) (?:off|down)") and re.search(r"jarvis\W*$", said, re.I):
        return "off", {}
    if full(BYE):
        return "bye", {}
    if full(r"(?:thank you|thanks|cheers|dekuji|dekuju|diky|dik)(?: (?:very much|so much|a lot|again|moc|mockrat))?(?: (?:that(?:'?s| is|'?ll do)|this is) ?(?:great|perfect|nice|good|helpful|it)?)?"):
        return "thanks", {}
    if full(r"(open|show|show me|ukaz|otevri) vosa"):
        return "vosa", {}
    if full(r"(?:(?:come|move|go|jump|switch|hop|prejdi|bez|skoc)(?: yourself)?|move yourself)\s+(?:over\s+)?(?:to|onto|na)\s+(?:the |my )?(?:other|second|next|druhy|jiny)\s*(?:one|monitor|screen|display|obrazovku)?"):
        return "move_me", {"to": "other"}
    # ---------- time
    if full(r"(what time is it|what'?s the time|what is the time|tell me the time|(do you know )?the time|kolik je(?: hodin)?|jaky je cas)"):
        return "time", {}
    if full(r"(what(?:'s| is)? (?:the )?(?:date|day)(?: is it)?(?: today)?|what day is (?:it|today)|what(?:'s| is) today|kolikateho je(?: dnes)?|co je dnes za den|jaky je dnes den)"):
        return "date", {}
    # ---------- sound
    if m := full(rf"(?:set |turn |put |nastav |dej )?(?:the )?(?:volume|sound|hlasitost|zvuk)(?: up| down)?(?: to| at| na)?\s+{N}(?: percent| procent\w*)?") or full(rf"(?:volume|hlasitost) {N}(?: percent| procent\w*)?"):
        return "volume", {"do": "set", "percent": int(min(100, number(m[1])))}
    if full(r"(?:turn |make |put )?(?:the |it )?(?:volume |sound |music )?(?:a (?:bit|little) )?(?:up|louder|higher)(?: a (?:bit|little))?|turn (?:it|the (?:volume|sound|music)) up(?: a (?:bit|little))?|zesil(?: to| zvuk| hudbu)?|hlasiteji|pridej (?:zvuk|hlasitost)"):
        return "volume", {"do": "up"}
    if full(r"(?:turn |make |put )?(?:the |it )?(?:volume |sound |music )?(?:a (?:bit|little) )?(?:down|quieter|lower|softer)(?: a (?:bit|little))?|turn (?:it|the (?:volume|sound|music)) down(?: a (?:bit|little))?|zes?lab(?: to| zvuk| hudbu)?|ztis(?: to| zvuk| hudbu)?|tiseji|uber (?:zvuk|hlasitost)"):
        return "volume", {"do": "down"}
    if full(r"(?:mute|silence)(?: (?:the |my )?(?:sound|volume|pc|computer|audio|everything|it))?|(?:turn|switch) (?:the )?sound off|(?:turn|switch) off (?:the )?sound|ztlum(?: zvuk| to)?|vypni zvuk"):
        return "volume", {"do": "mute"}
    if full(r"unmute(?: (?:the |my )?(?:sound|volume|pc|computer|audio|it))?|(?:turn|switch) (?:the )?sound (?:back )?on|(?:turn|switch) on (?:the )?sound|zapni zvuk"):
        return "volume", {"do": "unmute"}
    music = r"(?: (?:the |my |this |a )?(?:music|song|track|video|playback|spotify|it|hudbu|pisnicku|pisen|video|skladbu))?"
    if full(rf"(?:pause|zastav|pozastav){music}|stop (?:the |my )?(?:music|song|track|video)"):
        return "media", {"do": "pause"}
    if full(r"(?:play|resume|continue|unpause|pust|prehraj)(?: (?:the |my |some )?(?:music|playback|it|hudbu|video))?"):
        return "media", {"do": "play"}
    if full(r"(?:play |skip to |pust )?(?:the )?(?:next|dalsi)(?: (?:song|track|one|video|pisnick\w*|pisen|skladb\w*))|(?:next|skip)(?: (?:this|it|the song|this song|song))?|dalsi pisnick\w*"):
        return "media", {"do": "next"}
    if full(r"(?:play |go back to |pust )?(?:the )?(?:previous|last|predchozi|minul\w*)(?: (?:song|track|one|video|pisnick\w*|pisen|skladb\w*))"):
        return "media", {"do": "previous"}
    # ---------- timers and reminders
    if full(r"(?:cancel|stop|delete|remove|zrus|vypni)(?: (?:the|my|all))?(?: (?:the|my))? (?:timers?|reminders?|alarms?|casovac\w*|minutk\w*|pripominky?)"):
        return "timers_off", {}
    if m := re.search(rf"\b(?:timer|casovac|minutk\w*|budik|alarm)\b.*?\b(?:for|to|of|na)?\s*{N}[\s-]*(?:and a half )?{UNIT}", t) or re.search(rf"\b{N}[\s-]*{UNIT}[\s-]*(?:timer|casovac)", t):
        half = 0.5 if "and a half" in t else 0
        s = seconds(m[1], m[2]) * (1 + half / max(1, number(m[1])))
        what = re.search(r"\b(?:for|called|named) (?:the |my )?((?!\d|a\b|an\b)[a-z][\w ]{1,40})$", t)
        what = what[1] if what and not re.match(rf"{N}\b", what[1]) and not re.search(UNIT, what[1]) else ""
        return ("timer", {"seconds": s, "label": what}) if 1 <= s <= 86400 * 2 else None
    if m := re.match(r"(?:remind me|set a reminder|pripomen mi|upozorni me)\b\s*(.*)", t):
        first = re.split(r"(?<!\b[ap]\.m)(?<!\b[DMJS]r)(?<!\bMrs)[.!?]\s+(?=[A-Z])", said.strip())  # "... to feed the cat. I always forget." The second sentence is no part of it
        rest, at = (re.match(r"(?:remind me|set a reminder|pripomen mi|upozorni me)\b\s*(.*)", plain(first[0])) or m)[1], None
        if k := re.search(rf"\b(?:in|za)\s+{N}[\s-]*{UNIT}", rest):
            at, rest = (now or time.time()) + seconds(k[1], k[2]), rest[:k.start()] + " " + rest[k.end():]
        else:
            at, rest = clock(rest, now)
        what = re.sub(r"^\s*(?:that|ze) (?:i|we) (?:need|have|must|should|want|wanted|got|ought)(?: to)? ", "", re.sub(r"\s+", " ", rest))
        rest = what
        what = re.sub(r"^(?:to|that|about|of|ze|abych|at|na|o)\s+", "", re.sub(r"\s+", " ", rest).strip())
        return ("reminder", {"at": at, "text": what}) if at and what else None
    # ---------- the PC
    if full(r"(?:lock|zamkni)(?: (?:the |my |this )?(?:pc|computer|screen|laptop|pocitac|obrazovku))?"):
        return "lock", {}
    if full(r"(?:take|make|do|udelej|vyfot)(?: me)? (?:a |an )?(?:screen ?shot|screen ?grab|picture of (?:the|my) screen|snimek(?: obrazovky)?|obrazovku)(?: of (?:the|my) screen)?|screenshot"):
        return "screenshot", {}
    to = r"(?:to|on|onto|at|na|over to)?\s*(?:the |my )?"
    if m := full(rf"(?:snap|put|move|dej|posun|presun) (.+?) {to}({'|'.join(SIDE)})(?: half| side| polovinu| stranu)?(?: of (?:the )?screen)?"):
        return "window", {"what": _what(m[1]), "do": SIDE[m[2]]}
    if m := full(rf"(?:move|send|throw|put|bring|presun|dej|posli) (.+?) (?:{to}(?:other|second|next|druhy|jiny) (?:monitor|screen|display|obrazovku)|(?:to )?(?:your|tvuj|svuj) (?:monitor|screen|side)|(?:over )?here|sem|k sobe)"):
        return "window", {"what": _what(m[1]), "do": "other" if re.search(r"other|second|next|druhy|jiny", t[m.end(1):]) else "here"}
    if m := full(r"(?:minimi[sz]e|hide|minimalizuj|schovej)\b ?(.*)"):
        return "window", {"what": _what(m[1]), "do": "min"}
    if m := full(r"(?:maximi[sz]e|maximalizuj|zvetsi)\b ?(.*)") or full(r"make (.+?) (?:full ?screen|bigger|as big as possible)"):
        return "window", {"what": _what(m[1]), "do": "max"}
    if m := full(r"(?:close|quit|exit|zavri|ukonci)\b ?(.*)"):
        return ("close", {"what": _what(m[1])}) if _name(m[1]) and not re.search(r"\b(tabs?|file|chat|document|kart\w*|soubor)\b", m[1]) else None
    if m := full(r"(?:switch to|bring up|go to|focus|prepni na) (.+?)(?: window)?"):
        if re.search(r"\.\w{2,}$", m[1]):
            return "open", {"what": m[1]}
        return ("window", {"what": _what(m[1]), "do": "front"}) if _name(m[1]) else None
    if m := full(r"(?:open|start|launch|run|otevri|spust|zapni)(?: up| the| my| mi)?(?: (?:program|app|application|website|page|folder|slozku|stranku|aplikaci))? (.+?)(?: (?:app|application|program|folder|website))?"):
        return ("open", {"what": m[1]}) if _name(m[1]) and not re.search(r"\b(timer|stopwatch|new|tabs?|file|chat|document|light|mode|lights?|wifi|bluetooth)\b", m[1]) else None
    return None


def _what(s):
    """An empty name means the window in front."""
    s = re.sub(r"^(?:the|my|this|that|all|toto|tohle|to)\s+", "", (s or "").strip())
    s = re.sub(r"\s*\b(?:window|windows|app|program|okno)$", "", s).strip()
    return "" if s in ("", "it", "this", "that", "window", "to", "okno", "toto", "tohle") else s


def _name(s):
    """Only the name of one program or place, not a longer order: "open Spotify and play something" needs the model."""
    s = (s or "").strip()
    return bool(s) and len(s.split()) <= 4 and not re.search(r"\b(and|then|with|where|which|that|for|in|on|a|potom|ktery|ktera)\b", s)


def spoken_time(t=None):
    return time.strftime("%H:%M", time.localtime(t)).lstrip("0").replace(":0", ":0")


def length(s):
    """600 -> "10 minutes"."""
    s = int(round(s))
    out = []
    for n, w in ((s // 3600, "hour"), (s % 3600 // 60, "minute"), (s % 60, "second")):
        if n:
            out.append(f"{n} {w}" + ("s" if n != 1 else ""))
    return " and ".join(out[:2]) or "0 seconds"
