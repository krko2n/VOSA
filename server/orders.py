"""Instant orders: what Jarvis does without any model. parse() turns a sentence into (name, arguments) or None; everything it does not know for sure goes to the model."""
import re
import time
import unicodedata

NUM = {w: n for n, ws in {0: "zero nula", 1: "one a an jedna jednu jeden", 2: "two dva dve", 3: "three tri", 4: "four ctyri", 5: "five pet", 6: "six sest", 7: "seven sedm", 8: "eight osm", 9: "nine devet",
       10: "ten deset", 11: "eleven jedenact", 12: "twelve dvanact", 13: "thirteen trinact", 14: "fourteen ctrnact", 15: "fifteen patnact", 16: "sixteen sestnact", 17: "seventeen sedmnact", 18: "eighteen osmnact", 19: "nineteen devatenact", 20: "twenty dvacet", 30: "thirty tricet", 40: "forty ctyricet",
       50: "fifty padesat", 60: "sixty sedesat", 70: "seventy sedmdesat", 80: "eighty osmdesat", 90: "ninety devadesat", 100: "hundred sto", 0.5: "half pul"}.items() for w in ws.split()}
NUM.update({f"{'jedn' if u == 1 else w}a{z}": t + u for t, z in ((20, "dvacet"), (30, "tricet"), (40, "ctyricet"), (50, "padesat")) for w, u in NUM.copy().items() if 0 < u < 10 and w in "jedna dva tri ctyri pet sest sedm osm devet".split()})  # petadvacet
TENS = re.compile(r"\b(" + "|".join(w for w, n in NUM.items() if n in range(20, 100, 10)) + r")[ -](" + "|".join(w for w, n in NUM.items() if 0 < n < 10 and n != 0.5 and w not in ("a", "an")) + r")\b")
N = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, NUM), key=len, reverse=True)) + r")"
UNIT = r"(seconds?|sekund\w*|secs?|minut\w*|mins?|hours?|hodin\w*)\b"
SIDE = {"left": "left", "leva": "left", "levo": "left", "vlevo": "left", "doleva": "left", "right": "right", "pravo": "right", "vpravo": "right", "doprava": "right"}
THIS = r"(?:this|it|the|toto|tohle)?\s*(?:window|okno)?"


def plain(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"(?<=\d)\s*%", " percent", s)
    s = re.sub(r"[!?;,\"\u2026]+|\.{2,}|\.(?=\s|$)", " ", s)
    s = re.sub(r"^(?:(?:please|jarvis|so|okay|ok|yo|hey|hi|hello|well|um|uh|just|ahoj|hele|prosim te|prosim|(?:can|could|would|will) you(?: please)?|muzes|i want you to)\s+)+", "", re.sub(r"\s+", " ", s).strip())
    return re.sub(r"\s+(?:please|prosim|for me|now|right now|thanks|thank you|hned|jarvis)$", "", s).strip()


def meant(said):
    """Nobody calls him and then tells him in the past tense what to do: "Opened the calculator" is a sound too much at the end of "open". Not for what he hears without a call."""
    return re.sub(r"^((?:please )?)(open|clos|start|paus|play|minimi[sz]|maximi[sz])ed\b", lambda m: m[1] + m[2] + ("" if m[2].lower() in ("open", "start", "play") else "e"), said.strip(), flags=re.I)


def joined(said):
    """The hearing makes a full stop out of a pause: "Set a timer. For ten minutes, please." is one order."""
    return re.sub(r"(?:\.{2,}|\u2026|[.?!,])\s+(for|to|and|in|into|with|from|of|on|at|by|about|because|or|that)\b(?! you\b)", lambda m: " " + m[1].lower(), said, flags=re.I)


def number(w):
    w = w.replace(",", ".")
    return NUM[w] if w in NUM else float(w) if "." in w else int(w)


def seconds(n, unit):
    return number(n) * (1 if unit.startswith("s") else 60 if unit.startswith("m") else 3600)


# "half an hour", "an hour and a half", "1 hour and 30 minutes", "na hodinu"
PART = re.compile(rf"(?:\b(?:(three quarters|tri ctvrte|(?:a |one )?quarter|ctvrt|(?:a )?half|pul)[\s-]*(?:of )?(?:an? )?|{N}[\s-]*(and a half |a pul )?)|\b(?=(?:hodin|minut|sekund)u\b)){UNIT}( and a half| a pul(?! \w*[iy]\b))?")
PIECE = {"t": 0.75, "h": 0.5, "p": 0.5, "q": 0.25, "c": 0.25}


def span(t):
    """(seconds, where it starts, where it ends) of the first length of time in the text; the parts of "1 hour and 30 minutes" are added up."""
    m = PART.search(t)
    if not m:
        return None
    total, start, last = 0, m.start(), 9999
    while m:
        size = seconds("1", m[4])
        if size >= last:  # "10 minutes and 5 minutes" are two things
            break
        n = PIECE[re.sub(r"^(?:a|one) ", "", m[1])[0]] if m[1] else number(m[2]) if m[2] else 1
        total, last, end = total + (n + (0.5 if m[3] or m[5] else 0)) * size, size, m.end()
        gap = re.match(r"\s+(?:and |a )?", t[end:])
        m = PART.match(t, end + gap.end()) if gap else None
        if not m and last >= 60 and (k := re.match(rf"\s+(?:and |a )?{N}(?=$| (?:for|to|na) )", t[end:])) and 1 <= number(k[1]) < 60:  # "1 hour 30"
            return total + number(k[1]) * last / 60, start, end + k.end()
        if not m and last >= 60 and (k := re.match(r"\s+(?:and|a) (?:a |(three |tri ))?(?:quarters?|ctvrt|ctvrte)\b", t[end:])):  # "an hour and a quarter"
            return total + (0.75 if k[1] else 0.25) * last, start, end + k.end()
    return total, start, end


def written(what, said):
    """The words as he said them, with their accents and capitals: the plain ones read "zavolat mame", and an English voice would speak them."""
    out, L = [], said.split()
    for w in what.split():
        i = next((i for i, x in enumerate(L) if "".join(c for c in unicodedata.normalize("NFD", x.lower()) if unicodedata.category(c) != "Mn").strip(".,!?;\"\u2026") == w), None)
        out.append(w if i is None else L[i])
        L = L if i is None else L[i + 1:]
    return " ".join(out).strip(".,!?;\"\u2026 ")


DAYNAMES = "monday pondeli tuesday utery wednesday stredu thursday ctvrtek friday patek saturday sobotu sunday nedeli".split()
WEEKDAY = re.compile(r"\b(?:on|next|this|at|v|ve|pristi)\s+(?:next\s+|pristi\s+)?(" + "|".join(DAYNAMES) + r")\b")
MONTHS = "january ledna february unora march brezna april dubna may kvetna june cervna july cervence august srpna september zari october rijna november listopadu december prosince".split()
DATE = re.compile(rf"\b(?:on |at )?(?:the )?(\d{{1,2}})(?:st|nd|rd|th|\.)?(?: of)? ({'|'.join(MONTHS)})\b|\b(?:on |at )?({'|'.join(MONTHS)}) (?:the )?(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)|\b(?:on|at) the (\d{{1,2}})(?:st|nd|rd|th)\b")  # "on the 5th of January", "5. ledna", "on the 5th"
EVERY = re.compile(r"\b(?:every|each|kazdy|kazdou|kazde)\s+(?=(\w+))|\b(?:daily|weekly|denne)\b")
DAYS = re.compile(rf"\b(?:in|za)\s+(?:{N}\s+)?(days?|den|dny|dni|weeks?|tyden|tydny|tydnu)\b")
HOURS = {w: n + 1 for n, w in enumerate("jedne druhe treti ctvrte pate seste sedme osme devate desate jedenacte dvanacte".split())}  # "v pul sedme"
EVENING, MORNING = r"p\.?m\b\.?|(?:in the |this )?(?:evening|afternoon)|at night|tonight|vecer|odpoledne", r"a\.?m\b\.?|(?:in the |this )?morning|rano"


def dated(m, t):
    """Days from today to the date in the match; the next time it comes. None: there is no such day."""
    day, month = int(m[1] or m[4] or m[5]), m[2] or m[3]
    noon = lambda y, mo: time.mktime((y, mo, day, 12, 0, 0, 0, 0, -1))
    for k in range(60):
        y, mo = (t.tm_year + k, MONTHS.index(month) // 2 + 1) if month else (t.tm_year + (t.tm_mon - 1 + k) // 12, (t.tm_mon - 1 + k) % 12 + 1)
        n = round((noon(y, mo) - time.mktime((*t[:3], 12, 0, 0, 0, 0, -1))) / 86400)
        if 1 <= day <= 31 and n >= 0 and time.localtime(noon(y, mo))[1:3] == (mo, day):
            return n
    return None


def clock(text, now=None):
    """The time stamp of "at 7", "at half past six", "v 18:30", "at 7 pm"; the next time that hour comes."""
    day = DATE.search(text)  # before the hour is looked for: "at 5 january" is no hour
    if day:
        text = text[:day.start()] + " " + text[day.end():]
    text = re.sub(r"\b(\d{1,2})\.([0-5]\d)\b(?! ?percent)", r"\1:\2", text)  # the hearing writes 1.15 p.m.
    text = re.sub(r"\b(\d{1,2}) ([0-5]\d)(?= ?[ap]\.? ?m\b)", r"\1:\2", text)  # or 5, 45 p.m.
    text = re.sub(r"\b(?:at|v|ve|o)\s+(?:midnight|pulnoci)\b", "at 12 a.m.", re.sub(r"\b(?:at|v)\s+(?:noon|midday|poledne)\b", "at 12 p.m.", text))
    every = list(re.finditer(rf"\b(?:at|v|ve|o)\s+(?:(half past|quarter past|quarter to|pul|ctvrt na|trictvrte na)\s+)?({'|'.join(HOURS)}|{N[1:]}(?:[:.](\d\d)|(?: hodin\w*)?(?: a)? (ten|fifteen|twenty|thirty|forty|fifty|deset|patnact|dvacet|tricet|ctyricet|padesat|[1-5]\d)(?: minut\w*)?)?\s*(?:o'?clock|hodin\w*)?\s*({EVENING}|{MORNING})?(?=\s|$)", text))
    if not every:
        return None, text
    m = every[0] if every[0].start() == 0 else every[-1]  # "to be at 21 Jump Street at 9"
    h, mi, half = HOURS.get(m[2]) or number(m[2]), int(number(m[3] or m[4] or "0")), m[5] or ""
    if h != int(h) or not 0 <= h <= 24:
        return None, text
    h, text = int(h), text[:m.start()] + " " + text[m.end():]
    if not half and (e := re.search(r"\b(?:tonight|(?:this|in the) (?:evening|afternoon|morning)|(?:dnes |zitra )?(?:vecer|odpoledne|rano))\b", text)):  # "tonight at 8"
        half, text = e[0].replace("dnes ", "").replace("zitra ", ""), text[:e.start()] + (" zitra " if "zitra" in e[0] else " ") + text[e.end():]
    late, early = bool(re.match(EVENING, half)), bool(re.match(MORNING, half))
    if m[1]:
        mi = {"half past": 30, "quarter past": 15, "quarter to": -15, "pul": -30, "ctvrt na": -45, "trictvrte na": -15}[m[1]]
    night = re.match(r"at night|tonight|vecer", half)
    if h == 12 and (early or night):
        h = 0
    elif late and h < 12 and not (night and h < 5):  # "tonight at 1" is no afternoon
        h += 12
    here = now or time.time()
    t, plus, fixed = time.localtime(here), 0, True
    if day:
        plus, d = dated(day, t), None
        if plus is None:
            return None, text
    elif d := re.search(r"\b(?:the )?day after tomorrow\b|\bpozitri\b", text):
        plus = 2
    elif d := re.search(r"\b(?:tomorrow|zitra)\b", text):
        plus = 1
    elif d := WEEKDAY.search(text):
        plus = (DAYNAMES.index(d[1]) // 2 - t.tm_wday) % 7
    elif d := DAYS.search(text):
        plus = int((number(d[1]) if d[1] else 1) * (7 if d[2][0] in "wt" else 1))
    else:
        fixed = False
    at = lambda h, plus: time.mktime((t.tm_year, t.tm_mon, t.tm_mday + plus, h, mi, 0, 0, 0, -1))
    if d:
        text = text[:d.start()] + " " + text[d.end():]
    if at(h, plus) > here:
        return at(h, plus), text
    if not fixed and h <= 12 and not half and at(h + 12, 0) > here:  # "at 7" said in the afternoon means the evening
        return at(h + 12, 0), text
    if day:  # today, and the hour is over
        return None, text
    return at(h, plus + (7 if fixed and WEEKDAY.search(d[0]) else 1)), text


NEVER = re.compile(r"\b(?:never ?mind|(?<!not )(?<!n't )(?<!nt )forget (?:it|that|about (?:it|that|what))|it'?s (?:really )?nothing|(?:it )?was nothing|by mistake|wasn'?t (?:talking|speaking) to you|to nic|nic nechci|zapomen(?: na to)?|omylem)\b")
VERB = re.compile(r"\b(?:open|close|set|start|play|pause|remind|write|type|move|send|turn|add|subtract|multiply|divide|calculate|show|search|find|click|save|put|otevri|zavri|nastav|zapni|vypni|pust|pripomen|napis|posli|najdi)\b|\b(?:what|who|when|where|how|why|which)(?:'?s|'?re)? (?:is|are|was|were|do|does|did|can|many|much|old|long|far|to|the|time)\b|\b(?:kdo|co|kdy|kde|jak|kolik|proc) (?:je|jsou|byl\w*|se|to)\b")


def nothing(said):
    """"It's nothing, forget it": he was called by mistake. A model once closed a program at these words."""
    t = plain(said)
    m = NEVER.search(t)
    return bool(m) and not VERB.search(NEVER.sub(" ", re.sub(r"(?:about )?what i (?:asked|said|wanted).*", " ", t)))


def for_him(text, name, loose):
    """The order without his name. "Good night. Hey Jarvis, play music": what was said before the call is not for him. "Thank you for today, Jarvis" and, while he listens on, "Open the calculator, Jarvis": it is.
    Until 30 Dec 2026 everything before his name was cut off, so a goodbye with his name at the end was an empty order. name: where his name was found; loose: he heard this without a call."""
    if not name:
        return text.strip()
    behind, before = text[name.end():].strip(), name["before"].strip(" ,.;:-")
    if not before or re.search(r"\b(?:hey|hi|hello|ok|okay|ahoj|hej|hele)$", before, re.I):
        return behind
    whole = f"{before}, {behind}" if behind else before + (text.rstrip()[-1] if text.rstrip()[-1] in "?!" else "")
    known = loose or len(before.split()) > 3  # with the call he gets half a second from before it: three words at most
    return whole if parting(whole) or known and len(behind.split()) < 3 and (not behind or (parse(behind) or ["thanks"])[0] == "thanks") else behind


STARTS = re.compile(r"(?:(?:(?:can|could|would|will) you )?(?:please )?(?:set|start|make|create) (?:me )?(?:a|an|the) (?:timer|alarm|reminder|list)|(?:can|could|would|will) you(?: please)?(?: (?:tell|help|show|give) me)?|(?:please )?(?:tell|show|give|help|teach|let|remind) me(?: (?:about|how|what|the|to|that|a))?|i (?:want|need|would like|'?d like)(?: you)?(?: to)?|open|close|set|write|type|search|find|turn|put|make|move|click|what|how|why|when|where|who|which|"
                    r"(?:what|how|who|where|when|why) (?:is|are|do|does|did|can|about)(?: (?:the|i|you|a))?|now|so|well|okay so|and|then|rekni mi|ukaz mi|chci|otevri|napis|najdi|co|jak|proc|kdy|kde|kdo)")


def scrap(said):
    """Too little to work with, also after a second pause: "Now ...", "Tell me"."""
    return len(plain(said).split()) <= 4 and unfinished(said) and not parse(said)


def unfinished(said):
    """Half a sentence with a pause after it: "no, not 221 times 25 ..." or "in the calculator ...". Then he listens on instead of answering."""
    t = plain(said)
    if parting(said):  # "No, that's all for today."
        return False
    if re.search(r"(?:\.\.\.|\u2026)\W*$", said) and not parse(said) or STARTS.fullmatch(t) and not (said.rstrip().endswith("?") and not re.match(r"\W*(?:can|could|would|will) you\b", said, re.I)) and t != "how are you":  # the hearing itself writes "..." when somebody was not finished
        return True
    if re.search(r"\b(?:and|or|but|the|a|for|because)$", t) and len(t.split()) > 1 and not re.match(r"wh|how", t) and not said.rstrip().endswith("?"):
        return True
    if len(t.split()) < 2 or said.rstrip().endswith("?") or VERB.search(t) or re.search(r"\b(?:tell|mute|unmute|lock|make|take|give|explain|translate|stop|thanks?|thank)\b", t) or nothing(said):
        return False
    return bool(re.match(r"(?:no|not|nope|hum|hmm+|um+|uh+|wait|actually|in (?:the|my)|on (?:the|my)|when|if|ne|v|na)\b", t) or re.search(r"\b(?:and|or|but|the|a|to|in|on|at|with|for|then|so|because|a|ale|nebo|do|na|v|s)$", t))


# Three ways to end: "bye" closes the conversation and he waits for his name; "stop listening" closes the microphone; "thank you for today" switches him off.
# Nobody says such a sentence twice the same way, and hearing makes "Thank you, Canvas" out of "Thank you, Jarvis". So these are signs to look for anywhere in the sentence, not whole sentences.
DAY = r"(?:today|tonight|the (?:day|night|evening)|this evening)(?!')"
AWAY = [(k, re.compile(r"\b(?:" + p + r")\b")) for k, p in (
    ("open", r"(?:thanks|thank you|cheers)\b(?: \w+){0,6}? for(?: \w+){0,5}? " + DAY + r"|(?:thanks|thank you|cheers)(?: \w+){0,6}? " + DAY + r"(?! (?:is|was|i|we|will|the|my|has|it)\b)"),
    ("open", r"you (?:were|are|have been|did|helped|have helped|have done)(?: \w+){0,5}? " + DAY),
    ("off", r"(?:good|great|nice|excellent|amazing|well) (?:job|work|done) (?:for )?" + DAY),
    ("open", r"(?:all|(?:that|this|it) (?:is|was|will be|would be|will do) it|everything|enough|(?:nothing|anything) else|(?:no|nothing|anything|any) more|done|finished|through|bye|goodbye|over)(?: \w+){0,4}? for " + DAY),
    ("off", r"(?:finish|stop|end|quit|close|pause|leave|wrap|call)(?: (?:it|this|that|here|there|now|then|up|at|work|working))* for " + DAY + r"|(?:for )?" + DAY + r" (?:that|this|it) (?:is|was|will be) (?:all|it|enough|everything)"),
    ("off", r"(?:(?:anything|nothing)(?: else| more)|(?:all|everything|anything|nothing)(?: else| more)? (?:that )?(?:i|we) (?:have )?(?:need|needed|want|wanted))(?: from you)? (?:today|tonight)"),
    ("off", r"(?:call|calling) it (?:a |the )?(?:day|night|quits)|(?:had|have|is) enough (?:for )?" + DAY),
    ("off", r"(?:not|no longer|never|not going to) (?:really )?(?:be )?need(?:ing)? you(?: any ?more| any longer)?(?: (?:for )?" + DAY + r")?"),
    ("off", r"you (?:can|may|could|should|are free to|are allowed to) (?:now )?(?:go(?: home| away| offline| off)?(?= now| then| please|$)|leave(?= now| then|$)|(?:go )?(?:and )?(?:rest|relax)|(?:take|have|get) (?:(?:a|some|your) (?:break|rest)|(?:the )?rest of the (?:day|night|evening)(?: off)?|the (?:day|night|evening) off)|go to rest)|no (?:more )?need for you|(?:not|no longer) need(?:ed)?(?: your help)?(?= any ?more| any longer| today| tonight| now|$)"),
    ("bare", r"(?:turn|switch|shut|power|log|sign) (?:yourself |you )?off(?: yourself)?|(?:shut|power) (?:yourself |you )?down(?: yourself)?|(?:log|sign) (?:yourself |you )?out|shutdown|close yourself(?: down)?|go offline|deactivate(?: yourself)?|disable yourself|stand down|you are dismissed|dismissed"),
    ("off", r"^(?:(?:ok|okay|so|now|just|please) )*(?:k\W?y\W?s|kiss|keys|kais|kays|kies|kill yourself)(?: (?:now|please))?$"),  # a short word of its own; alone it is heard in all these ways
    ("off", r"(?:tear|torn|term|tur|turned) (?:yourself|your self) off|turn (?:yourself|your self)$"),  # "turn yourself off", heard wrongly or cut
    ("off", r"good ?nights?(?! (?:stor|song|kiss|mode|sleep))|night(?:y|ie)? night|^night(?: night)?$|sweet dreams|(?<!i )(?<!to )sleep (?:well|tight)|(?<!we )(?<!i )have (?:a |an )?(?:very )?(?:good|nice|great|lovely|pleasant|restful) (?:rest of the )?(?:night|evening|sleep)"),
    ("off", r"(?:going|go|off|heading|head|get|getting) (?:straight |back )?(?:to )?(?:go to )?(?:bed|sleep)|time (?:for|to go to|to) (?:bed|sleep)|(?:going|want|have) to turn in\b"),
    ("off", r"(?:see|talk to|speak to|speak with|talk with|hear|hear from|catch|meet) (?:you |ya |each other )(?:again )?(?:tomorrow|in the morning|next (?:week|time)|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)|(?:until|till|continue|carry on|go on|keep going|talk|rest|finish(?: \w+)?)(?: \w+){0,2} tomorrow|tomorrow (?:we|i|you)?(?: \w+){0,2} ?(?:continue|carry on|go on)"),
    ("sleep", r"go to sleep|stop listening|take a nap"),
    ("off", r"(?:dekuj\w*|diky|dik|dikes) (?:\w+ ){0,5}?(?:za|pro) (?:\w+ ){0,2}?dnes\w*"),
    ("off", r"(?:pro|na|za) dnes\w* (?:\w+ ){0,4}?(?:dekuj\w*|diky|dik|uz nic|zabal\w*|vse|vsechno|vsecko|konec|stac\w*|dost|hotov\w*|s?konc\w*)|(?:vse|vsechno|vsecko|konec|stac\w*|dost|hotov\w*|s?konc\w*) (?:\w+ ){0,2}?(?:pro|na|za) dnes\w*|dnes(?:ka)? (?:\w+ ){0,2}?(?:konc(?:im|ime)|stac\w*)"),
    ("off", r"(?:te|tebe|nic) (?:\w+ ){0,2}?nepotrebuj\w*|nepotrebuj\w* (?:\w+ )?(?:te|tebe)|(?:te|tebe|nic) (?:\w+ )?(?:nebud\w*) (?:\w+ )?(?:potrebovat|potreba|chtit)|nebud\w* (?:te|tebe) (?:\w+ )?potrebovat"),
    ("off", r"vypni se|vypnout se|se (?:\w+ )?vypn(?:i|out)|(?:muzes|smis) (?:uz )?(?:jit(?: domu| spat)?|odejit|koncit|skoncit)(?= |$)|^(?:uz )?(?:jit(?: domu| spat)?|odejit|koncit|skoncit)$|dobrou(?: noc)?|(?:hezk\w+|krasn\w+|pekn\w+|prijemn\w+) (?:noc|vecer)|(?:jdu|jdeme|pujdu) (?:uz )?(?:spat|do postele|na kute)"),
    ("off", r"(?:tak|zase|se|ahoj|cau|nashle|pokracujeme|pokracovat|do) zitr?a|zitra (?:na shledanou|zase|pokracujeme|budeme pokracovat|nashle|ahoj|cau)"),
    ("bye", r"(?:good ?)?bye(?: ?bye)?|^(?:by|buy)$|see (?:you|ya)(?: (?:later|soon|around|then))?|(?:talk|speak) to you (?:later|soon|then)|catch you later|take care(?! of)|have a (?:good|nice|great|lovely) (?:day|one|time|afternoon|weekend)|(?:have|got|need) to (?:go|leave|run)(?= now| then| bye| goodbye| thanks| thank|$)|i am (?:leaving|off|out)(?= now| then| bye| goodbye| thanks| thank|$)"),
    ("bye", r"that (?:is|was|will be|would be|should be) (?:about |pretty much |really )?(?:all|it|everything)(?! (?:good|right|fine|clear|wrong|true|the|a|my))|^(?:this|that) all\b|that will do(?= |$)|nothing (?:else|more)|not need (?:anything|nothing)(?: else| more)?|(?:i am|we are) (?:all )?(?:done|finished|good|set)"),
    ("bye", r"nashle\w*|na shledanou|mej se(?: \w+)?|sbohem|zatim(?: ahoj| cau| nashle)?|cau|(?:^|\bto )(?:je |bylo |bude |by bylo )?(?:vse|vsechno|vsecko)(?= dekuj| dik| ahoj| cau|$)|nic (?:vic|dalsiho)|uz nic"),
)]
# What may stand around it. Two other words are allowed in a long sentence, one in a short one: a name, or something heard wrongly.
FILL = set("""ok okay alright all right well so then now good great perfect nice super cool wonderful awesome amazing excellent very really much many a an the lot again please just oh ah hey hi hello yeah yes yep no nope i we you it that this is was are am be been will would
can may could should do have has had think guess believe know hope want let us lets me my your of to for and or with from in on at as about here there everything anything nothing enough job work help helping helped helpful assistance time today tonight day night evening tomorrow later soon
thank thanks bye goodbye sir mate buddy friend man dude done finished finish need needed else more any anymore longer going go leaving leave tired sleep bed off up lovely fun pleasure best appreciate appreciated were always over jarvis jarvisi jarvise yourself rest see everyday kind
dobre dobra fajn tak jo ne ano to je bylo bude byl uz a i si se mi ti te ja my ty pro na za dnes dneska dnesek dnesni dnesku dekuji dekuju diky dik moc mockrat hodne prosim ahoj cau vse vsechno konec hotovo pomoc praci prace skvele super noc vecer den wrap close end stop quit over through rest late getting like talk continue tomorrow enjoy big enjoyed fun handy useful patient sure finally actually maybe probably also still myself both once day's helpful brilliant fantastic legend star boss uvidime vidime slysime spat zase zitra ale jen myslim ze asi pa cus no nic""".split())
STAY = re.compile(r"\b(?:not|never|yet|before|if|when|while|after|until i|till i|unless|guys|everyone|everybody|boys|girls|folks|ladies|mom|mum|dad|mommy|daddy|he|she|they|him|her|his|their|(?:my|our|the) (?!work|day|job|friend)\w+ (?:is|are|was|were|has|have|goes)|said|says|told|tells|watching|"
                  r"jeste|neni|nes?konc\w*|nevypin\w*|nechod\w*|nez|az|kdyz|kdyby|kluci|holky|lidi|vsichni|mami|mamo|tati|rekl\w*)\b")
TASK = re.compile(VERB.pattern + r"|\b(?:say|tell|translate|give|read|explain|spell|call|wake|reschedule|check|look|make|list|(?:what|where|how|who|when|why) (?:should|could|can|shall|about|does|did|will|i|you|to)|looking|buy|cook|watch|need (?:a|an|it|the|some|more|to finish)|rekni|rekneme|prelo[zi]\w*|precti|vysvetli|ukaz|napiste|zavolej|potrebuji|potrebuju|mam|rekne)\b")


def parting(said):
    """How a sentence ends the talk: "off", "bye", "sleep", or None. A question, "not yet", another order in the same sentence, or words for somebody else end nothing."""
    t = plain(said).replace("\u2019", "'")
    for a, b in ((r"\bwon'?t\b", "will not"), (r"\bcan'?t\b", "can not"), (r"\b(do|does|did|is|are|was|have|has|would|should)n'?t\b", r"\1 not"), (r"\bi'?m\b", "i am"), (r"(?<=[a-z])'re\b", " are"), (r"\byoure\b", "you are"),
                 (r"(?<=[a-z])'ll\b", " will"), (r"(?<=[a-z])'ve\b", " have"), (r"(?<=[a-z])'d\b", " would"), (r"\blet'?s\b", "let us"), (r"\b(that|it|what|here|he|she|there)'?s\b", r"\1 is"), (r"\bcannot\b", "can not"), (r"\bgonna\b", "going to"), (r"\bgotta\b", "got to"),
                 (r"[-:\u2013\u2014/()]+", " "), (r"\b(?:for|four|4) (?:to|two|2|too) ?day\b", "for today"), (r"\bto (day|night)\b(?! \w*ing)", r"to\1"), (r"\bfour (?=today|tonight|the day)", "for "), (r"\bthink you (?=for|so much|very much)", "thank you "), (r"\bfor two days\b", "for today"), (r"\btoday'?s (?=help|job|work|assistance|session)", "today "), (r"\s+", " ")):
        t = re.sub(a, b, t)
    t = " ".join(w for w in t.split() if w not in ("jarvis", "jarvisi", "jarvise"))
    hits = [(k, m) for k, p in AWAY for m in p.finditer(t)]
    if not hits or re.match(r"(?:what|who|whose|when|where|why|how|which|co|kdo|kdy|kde|jak\w*|kolik|proc)\b", t) or said.rstrip().endswith("?") and re.match(r"(?:is|are|am|was|were|do|does|did|should|shall|have|has|will|je|jsou|jsme|mam|mame|uz je)\b", t):
        return None
    if any(STAY.search(re.sub(r"\b(?:not|never) (?=(?:going to )?(?:really )?(?:be )?need)", "", m[0])) for _, m in hits):  # "that is not all for today"
        return None
    rest, kinds = list(t), {"off" if k == "open" else k for k, _ in hits}
    for k, m in hits:
        if k != "open":  # what stands inside an open one is read like the rest of the sentence
            rest[m.start():m.end()] = "\0" * (m.end() - m.start())
    rest = re.sub(r"\0+", " | ", "".join(rest))
    if STAY.search(rest) or TASK.search(rest) or re.search(r"\d", rest) or any(NUM.get(w, 1) > 1 for w in rest.split()):  # "I go to bed at eleven"
        return None
    other = [w for w in rest.split() if w != "|" and w not in FILL]
    if kinds == {"bare"}:  # "turn off the lights": every other word may be the thing he shall turn off
        return None if [w for w in re.sub(r"\b(?:that|it) is (?:enough|all|it)\b", " ", rest).split() if w not in ("|", "please", "now", "ok", "okay", "then", "just", "you", "can", "could", "may", "will", "would", "like", "i'd", "for", "today", "tonight", "thank", "thanks", "and", "completely", "again", "i", "want", "to")] else "off"
    if len(other) > (2 if len(t.split()) > 8 else 1) or other and t.startswith(other[0] + " "):  # "order everything for tonight"
        return None
    return "sleep" if "sleep" in kinds and not re.search(r"\bi (?:am|will|have|want|need|should|got)\b|\bus\b", t) and kinds <= {"sleep", "off", "bye"} and not re.search(r"\b" + DAY + r"\b|good ?night", t) else "off" if kinds & {"off", "bare"} else "off" if re.search(r"\bfor " + DAY + r"|\b(?:today|tonight)\b|\bdnes", t) else "bye"


def parse(said, now=None):
    t = plain(said)
    if nothing(said):
        return "stop", {}
    if not t or len(t) > 160:
        return None
    full = lambda p: re.fullmatch(p, t)
    # ---------- Jarvis himself
    if full(r"(stop|stop it|stop that|cancel|cancel that|never ?mind|forget it|quiet|be quiet|shut up|silence|(?:that(?:'?s| is) |it'?s )?enough(?: now)?|dost|ticho|zrus to|nech toho|nic)"):
        return "stop", {}
    if (end := parting(said)):
        return end, {}
    d = TENS.sub(lambda m: str(NUM[m[1]] + NUM[m[2]]), t)  # "thirty five" is one number
    if full(r"(go to sleep|sleep|stop listening|don'?t listen(?: anymore)?|prestan poslouchat|spi)"):
        return "sleep", {}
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
    if m := re.fullmatch(rf"(?:set |turn |put |nastav |dej )?(?:the )?(?:volume|sound|hlasitost|zvuk)(?: up| down)?(?: to| at| na)?\s+{N}(?: percent| procent\w*)?", d) or re.fullmatch(rf"(?:volume|hlasitost) {N}(?: percent| procent\w*)?", d):
        return "volume", {"do": "set", "percent": int(min(100, number(m[1])))}
    if full(r"(?:turn |make |put )?(?:the |it )?(?:volume |sound |music )?(?:a (?:little bit|bit|little) )?(?:up|louder|higher)(?: a (?:little bit|bit|little))?|turn (?:it|the (?:volume|sound|music)) up(?: a (?:little bit|bit|little))?|zesil(?: to| zvuk| hudbu)?|hlasiteji|pridej (?:zvuk|hlasitost)"):
        return "volume", {"do": "up"}
    if full(r"(?:turn |make |put )?(?:the |it )?(?:volume |sound |music )?(?:a (?:little bit|bit|little) )?(?:down|quieter|lower|softer)(?: a (?:little bit|bit|little))?|turn (?:it|the (?:volume|sound|music)) down(?: a (?:little bit|bit|little))?|zes?lab(?: to| zvuk| hudbu)?|ztis(?: to| zvuk| hudbu)?|tiseji|uber (?:zvuk|hlasitost)"):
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
    if m := full(r"(?:cancel|stop|delete|remove|clear|turn off|zrus|vypni)(?: (?:the|my|all|vsechny))?(?: (?:the|my))? (timers?|reminders?|alarms?|casovac\w*|minutk\w*|budik\w*|pripomin\w*)(?: (?:and|a) (?:my |the |all )?(timers?|reminders?|alarms?|casovac\w*|minutk\w*|budik\w*|pripomin\w*))?"):
        return "timers_off", {} if m[2] and _kind(m[1]) != _kind(m[2]) else {"kind": _kind(m[1])}
    if not span(d) and (m := full(r"(?:cancel|delete|remove|stop|turn off) (?:the |my )?(?:([\w: ]{2,40}?) (timer|reminder|alarm)|(timer|reminder|alarm) (?:for|to|about|at|called) (?:the |my )?([\w: ]{1,40}))")):
        return "timers_off", {"kind": m[2] or m[3], "name": m[1] or m[4]}
    if (k := re.search(r"\b(timers?|reminders?|alarms?|casovac\w*|minut(?:k|ce)\w*|budik\w*|pripomin\w*)\b", d)) and LEFT.match(d) and not (re.search(r"\ban? (?:timer|alarm)\b", d) and not re.search(r"\b(?:have|there|running)\b", d)) and not re.match(r"(?:remind|set|start|make|nastav|pripomen)\b", d) or (k := re.fullmatch(r"(?:how (?:much time|long)|what time)(?: (?:do|does|is|i|have|we|got|it))* (?:left|remain\w*)(?: on it)?|(?:kolik casu|jak dlouho) (?:jeste |mi |to )*zbyva", d)):
        s = span(d)
        return "timers_left", {"kind": _kind(k[0]), **({"seconds": s[0]} if s and s[1] else {})}
    if (m := re.match(r"(?:add|extend|prolong|pridej|prodluz)\b(?=.*\b(?:timer|casovac\w*|minutk\w*)\b)", d)) and (s := span(d)):
        return "timer_more", {"seconds": s[0]}
    if re.search(r"\b(?:timer|casovac\w*|minutk\w*|budik|alarm)\b", d) and not re.match(r"(?:remind|pripomen|upozorni|how|what|when|where|why|is|did|do|which|kolik|jak|kdy|kde|proc)\b", d) and not re.search(r"\bbudik na \S+ hodin", d) and (s := span(d)):
        if re.match(r"(?:cancel|stop|delete|remove|zrus|vypni)\b", d):
            return "timers_off", {"seconds": s[0]}
        if span(d[s[2]:]) or re.search(r"\b(?:and|then|a|pak)\b.*(?:" + VERB.pattern + ")", d[s[2]:]):  # "... and pause the music" needs the model
            return None
        what = re.search(r"^(?:set|start|make|create) (?:me )?(?:a|an|the|another) ((?!new |second |quick |short |long )[a-z]+) (?=timer)", d) or re.search(r"\b(?:for|called|named|na) (?:the |my )?((?!\d|a\b|an\b)[a-z][\w ]{1,40})$", re.sub(r"\s+", " ", re.sub(r"\b(?:for|to|of|in|na|za)\s*$", "", d[:s[1]]) + " " + d[s[2]:]).strip())
        return ("timer", {"seconds": s[0], "label": written(what[1], said) if what else ""}) if 1 <= s[0] <= 86400 * 2 else None
    if re.match(r"(?:set|make|nastav)\b.*\b(?:alarm|budik)\b", d):  # "for 7 am", "na 7 hodin": a time of the day
        at, _ = clock(re.sub(r"\b(?:for|(?<!quarter )to|na)\b", "at", re.sub(r"\bat (?=(?:at|v|ve) )", "", d)), now)
        return ("reminder", {"at": at, "text": "alarm"}) if at else None
    if m := re.match(r"(?:wake me(?: up)?|vzbud me)\b(.*)", d):  # nobody wants to be woken "at 6" in the evening, unless he says so
        s = span(m[1])
        if s and re.match(r"\s*(?:in|za)\s*$", m[1][:s[1]]) and not m[1][s[2]:].strip():
            return "reminder", {"at": (now or time.time()) + s[0], "text": "wake up"}
        at, rest = clock(m[1] if re.search(r"\b(?:" + EVENING + "|" + MORNING + r"|noon|midnight|poledne)(?=\s|$)", m[1]) else m[1] + " in the morning", now)
        return ("reminder", {"at": at, "text": "wake up"}) if at and not rest.strip() else None
    if re.match(r"(?:remind me|set a reminder|pripomen mi|upozorni me)\b", t):
        first = re.split(r"(?<!\b[ap]\.m)(?<!\b[DMJS]r)(?<!\bMrs)[.!?]\s+(?=[A-Z])", said.strip())[0]  # "... to feed the cat. I always forget." The second sentence is no part of it
        start = r"(?:remind me|set a reminder|pripomen mi|upozorni me)\b\s*(.*)"
        d = re.sub(r"^(set a reminder) for (?=(\S+))", lambda m: m[1] + (" at " if re.fullmatch(N + r"(?:[:.]\d\d)?", m[2]) else " on " if m[2] in DAYNAMES else " "), d)
        first, more = re.sub(r"(?i)^(\W*set a reminder) for (?=(\S+))", lambda m: m[1] + (" at " if re.fullmatch(N + r"(?:[:.]\d\d)?", m[2].lower()) else " on " if m[2].lower() in DAYNAMES else " "), first), {}
        rest, at = (re.match(start, TENS.sub(lambda m: str(NUM[m[1]] + NUM[m[2]]), plain(first))) or re.match(start, d))[1], None
        if k := EVERY.search(rest):  # there is no reminder that comes back: he says so instead of "I will remind you: every day to ..."
            rest, more = rest[:k.start()] + (" on " + rest[k.end():] if k[1] in DAYNAMES else " in the " + rest[k.end():] if k[1] in ("morning", "evening", "afternoon") else re.sub(r"^\w+", " ", rest[k.end():]) if k[1] else rest[k.end():]), {"once": True}
        if (k := re.search(r"\b(?:in|za)\s+", rest)) and (s := span(rest[k.end():])) and not s[1]:
            at, rest = (now or time.time()) + s[0], rest[:k.start()] + " " + rest[k.end() + s[2]:]
        else:
            at, rest = clock(rest, now)
            if not at and (k := DAYS.search(rest)):  # "in 2 days": at this hour
                n = time.localtime(now)
                at, rest = time.mktime((n[0], n[1], n[2] + int((number(k[1]) if k[1] else 1) * (7 if k[2][0] in "wt" else 1)), *n[3:6], 0, 0, -1)), rest[:k.start()] + " " + rest[k.end():]
        what = re.sub(r"^\s*(?:that|ze) (?:i|we) (?:need|have|must|should|want|wanted|got|ought)(?: to)? ", "", re.sub(r"\s+", " ", rest))
        what = re.sub(r"^(?:to|that|about|of|ze|abych|at|na|o)\s+", "", what.strip())
        if re.search(r"^(?:on |the )?\d{1,2}(?:/|\.? ?)\b\d{1,2}\b|\bon (?:the )?\d{1,2}[/.]\d", what):  # "on 5/4 at 9": a date this list does not read; today would be wrong
            return None
        return ("reminder", {"at": at, "text": written(what, said), **more}) if at and what else None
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
    if full(r"(?:minimi[sz]e|hide|minimalizuj|schovej) (?:everything|vsechno|vse|(?:all|vsechna)(?: (?:the|my|open))*(?: windows| programs| okna)?)|(?:show|ukaz)(?: me)? (?:the |my )?(?:desktop|plochu)"):
        return "window", {"what": "", "do": "min_all"}
    if m := full(r"(?:minimi[sz]e|hide|minimalizuj|schovej)\b ?(.*)"):
        return "window", {"what": _what(m[1]), "do": "min"}
    if m := full(r"(?:maximi[sz]e|maximalizuj|zvetsi)\b ?(.*)") or full(r"make (.+?) (?:full ?screen|bigger|as big as possible)"):
        return "window", {"what": _what(m[1]), "do": "max"}
    if m := full(r"(?:close|quit|exit|zavri|ukonci)\b ?(.*)"):
        return ("close", {"what": _what(m[1])}) if _name(m[1]) and not re.search(r"\b(tabs?|file|chat|document|kart\w*|soubor|all|every\w*|vse\w*)\b", m[1]) else None
    if m := full(r"(?:switch to|bring up|go to|focus|prepni na) (.+?)(?: window)?"):
        if re.search(r"\.\w{2,}$", m[1]):
            return "open", {"what": m[1]}
        return ("window", {"what": _what(m[1]), "do": "front"}) if _name(m[1]) else None
    if m := full(r"(?:open|start|launch|run|otevri|spust|zapni)(?: up| the| my| mi)?(?: (?:program|app|application|website|page|folder|slozku|stranku|aplikaci))? (.+?)(?: (?:app|application|program|folder|website))?"):
        return ("open", {"what": m[1]}) if _name(m[1]) and not re.search(r"\b(timer|stopwatch|new|tabs?|file|chat|document|light|mode|lights?|wifi|bluetooth)\b", m[1]) else None
    return None


LEFT = re.compile(r"(?:how (?:much|long)|what)(?: time)?(?: (?:do|does|is|are|it|the|my|i|have|has|we|got|timer))* (?:left|remain\w*)|(?:how much )?time left|how long (?:until|till|before)\b.*|how long (?:does|is|will|has)\b.*|when (?:does|is|will)\b.*|(?:what(?! (?:is|are|does|do|would|can)\b(?! (?:my|the|on)\b))|which|do i have|are there|show|list|tell me|check|is)\b.*|(?:kolik|jak dlouho|kdy|jake|jaky|mam|ukaz|bezi)\b.*")


def _kind(w):
    """Which of the three is meant; an alarm is a reminder at a time of the day."""
    return "reminder" if w.startswith(("remind", "pripom")) else "alarm" if w.startswith(("alarm", "budik")) else "timer" if re.match("timer|casovac|minutk|minutc", w) else ""


def _what(s):
    """An empty name means the window in front."""
    s = re.sub(r"^(?:the|my|this|that|all|toto|tohle|to)\s+", "", (s or "").strip())
    s = re.sub(r"\s*\b(?:window|windows|app|program|okno)$", "", s).strip()
    return "" if s in ("", "it", "this", "that", "window", "to", "okno", "toto", "tohle") else s


def _name(s):
    """Only the name of one program or place, not a longer order: "open Spotify and play something" needs the model."""
    s = (s or "").strip()
    return bool(s) and len(s.split()) <= 4 and not re.search(r"\b(and|then|with|where|which|that|for|in|on|a|potom|ktery|ktera)\b", s)


def spoken_day(t, date=False):
    """"Friday ", or "Friday 3 January " (not "03") for a day that is further away."""
    t = time.localtime(t)
    return time.strftime("%A ", t) + (f"{t.tm_mday} {time.strftime('%B', t)} " if date else "")


def spoken_time(t=None):
    t = time.localtime(t)
    return f"{t.tm_hour}:{t.tm_min:02}" if t.tm_hour else f"00:{t.tm_min:02}"  # not ":05" for five past midnight


def length(s):
    """600 -> "10 minutes"."""
    s = int(round(s))
    out = []
    for n, w in ((s // 3600, "hour"), (s % 3600 // 60, "minute"), (s % 60, "second")):
        if n:
            out.append(f"{n} {w}" + ("s" if n != 1 else ""))
    return " and ".join(out[:2]) or "0 seconds"
