"""Rules, boards and move reading for the chess page. Taken over from an earlier chess program of the same author, without its server."""
import json
import re
import threading


class _Serialized:
    """pyffish is not thread-safe: run every call under one lock."""
    lock = threading.RLock()

    def __getattr__(self, name):
        import pyffish  # at the first game: it makes its tables while it loads, 0.2 s of one core
        attr = getattr(pyffish, name)
        if not callable(attr):
            return attr

        def call(*a, **k):
            with self.lock:
                return attr(*a, **k)
        return call


sf = _Serialized()
SQ = re.compile(r"([a-l])(1[0-2]|[1-9])")


def parse_fen(fen):
    """-> (rows top-to-bottom of cells or None, pocket str or None, side 'w'/'b', rest)."""
    parts = fen.split(" ")
    board, side = parts[0], parts[1] if len(parts) > 1 else "w"
    pocket = None
    m = re.match(r"^(.*)\[(.*)\]$", board)
    if m:
        board, pocket = m.group(1), m.group(2)
    rows = []
    for r in board.split("/"):
        row, i = [], 0
        while i < len(r):
            c = r[i]
            if c.isdigit():
                j = i
                while j < len(r) and r[j].isdigit():
                    j += 1
                row += [None] * int(r[i:j])
                i = j
                continue
            piece = c
            if c == "+" and i + 1 < len(r):
                piece = r[i:i + 2]
                i += 1
            if i + 1 < len(r) and r[i + 1] == "~":
                i += 1
            row.append(piece)
            i += 1
        rows.append(row)
    return rows, pocket, side, parts[2:]


def build_fen(rows, pocket, side, fullmove):
    out = []
    for row in rows:
        s, e = "", 0
        for c in row:
            if c is None:
                e += 1
            else:
                if e:
                    s += str(e)
                    e = 0
                s += c
        out.append(s + (str(e) if e else ""))
    b = "/".join(out) + (f"[{pocket}]" if pocket is not None else "")
    return f"{b} {side} - - 0 {fullmove}"


def sq_index(rows, sq):
    m = SQ.fullmatch(sq)
    if not m:
        return None
    f, r = ord(m.group(1)) - 97, int(m.group(2))
    nr, nf = len(rows), max(len(x) for x in rows)
    if f >= nf or r > nr:
        return None
    return nr - r, f


def ascii_board(fen):
    rows, pocket, side, _ = parse_fen(fen)
    nr, nf = len(rows), max(len(x) for x in rows)
    lines = []
    for i, row in enumerate(rows):
        lines.append(f"{nr - i:>2} " + " ".join((c or ".").ljust(2) for c in row))
    lines.append("   " + " ".join(chr(97 + f).ljust(2) for f in range(nf)))
    if pocket is not None:
        lines.append(f"Pieces in hand: White [{''.join(c for c in pocket if c.isupper()) or '-'}]  Black [{''.join(c for c in pocket if c.islower()) or '-'}]")
    return "\n".join(lines)


VALUES = {"p": 1, "n": 3, "b": 3, "r": 5, "q": 9, "k": 0, "a": 7, "c": 8, "m": 2, "s": 2, "g": 3, "l": 3, "h": 7, "e": 8, "*": 0}


def material(fen):
    rows, pocket, _, _ = parse_fen(fen)
    score = 0
    for c in [x for r in rows for x in r if x] + list(pocket or ""):
        base = c[-1]
        v = VALUES.get(base.lower(), 3) + (2 if c.startswith("+") else 0)
        score += v if base.isupper() else -v
    return score


def side_to_move(fen):
    return fen.split(" ")[1] if " " in fen else "w"


def apply_free(fen, token, ply):
    """Apply an unchecked AI move token: 'Ng1-f3', 'P@e4' or '--' (pass)."""
    rows, pocket, side, _ = parse_fen(fen)
    nxt = "b" if side == "w" else "w"
    full = ply // 2 + 1
    m = re.fullmatch(r"(\+?[A-Za-z*])([a-l](?:1[0-2]|[1-9])|@)-?([a-l](?:1[0-2]|[1-9]))", token)
    if m:
        piece, frm, to = m.groups()
        piece = piece.upper() if side == "w" else piece.lower()
        if frm != "@":
            fi = sq_index(rows, frm)
            if fi:
                rows[fi[0]][fi[1]] = None
        ti = sq_index(rows, to)
        if ti:
            rows[ti[0]][ti[1]] = piece
    return build_fen(rows, pocket, nxt, full)


def result_text(winner):
    return {"w": "1-0", "b": "0-1", None: "1/2-1/2"}[winner]


def check_end_rules(g, moves):
    v, s = g["variant"], g["start_fen"]
    fen = sf.get_fen(v, s, moves)
    stm = side_to_move(fen)
    other = "b" if stm == "w" else "w"
    end, val = by_rule = sf.is_immediate_game_end(v, s, moves)
    if not end and not sf.legal_moves(v, s, moves):
        end, val = True, sf.game_result(v, s, moves)
    if not end:
        opt, oval = sf.is_optional_game_end(v, s, moves)
        if opt and abs(oval) < sf.VALUE_MATE:
            return "1/2-1/2", "draw (repetition / move rule)"
        if opt:  # in xiangqi and shogi whoever gives check for ever loses; before, such a game had no end
            return result_text(stm if oval > 0 else other), "the rules forbid the other side to repeat this"
        if sf.has_insufficient_material(v, fen, []) == (True, True):
            return "1/2-1/2", "draw (insufficient material)"
        return None
    if val == 0:
        return "1/2-1/2", "draw"
    winner = stm if val > 0 else other
    reason = "checkmate" if not by_rule[0] and sf.gives_check(v, s, moves) and not sf.legal_moves(v, s, moves) else "game over by the variant's rules"
    return result_text(winner), reason


def check_end_free(g, fen, ply):
    rows, _, stm, _ = parse_fen(fen)
    cells = [c for r in rows for c in r if c]
    had = parse_fen(g["start_fen"])[0]
    had_cells = [c for r in had for c in r if c]
    for color, king in (("w", "K"), ("b", "k")):
        if king in had_cells and king not in cells:
            return result_text("b" if color == "w" else "w"), "king captured"
    try:
        if sf.validate_fen(fen, g["variant"]) == sf.FEN_OK:
            end, val = sf.is_immediate_game_end(g["variant"], fen, [])
            if not end and not sf.legal_moves(g["variant"], fen, []):
                end, val = True, sf.game_result(g["variant"], fen, [])
            if end:
                other = "b" if stm == "w" else "w"
                return (result_text(None), "draw") if val == 0 else (result_text(stm if val > 0 else other), "checkmate / rules")
    except Exception:
        pass
    if ply >= json.loads(g["settings"]).get("max_plies", 200):
        return "1/2-1/2", "move limit reached"
    return None


def history_text(g, labels):
    out = []
    for i in range(0, len(labels), 2):
        pair = labels[i:i + 2]
        out.append(f"{i // 2 + 1}. " + " ".join(pair))
    return " ".join(out) or "(no moves yet)"


def extract_move(text):
    hits = re.findall(r"MOVE\s*[:=]\s*\**\s*([^\n*`]+)", text, re.I)
    if hits:
        return hits[-1].strip().strip(".`'\" ")
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    return lines[-1].strip(".`'\" ") if lines else ""


def norm_san(s):
    return re.sub(r"[+#!?]", "", s).replace("0-0-0", "O-O-O").replace("0-0", "O-O").strip()


def match_move(cand, lookup):
    """Find a legal move in what the AI wrote: SAN, coordinates, 'Nf6 (g8f6)', 'Ng8-f6', 'e7e8=Q'..."""
    tries = [cand] + [x for x in re.split(r"[\s=(),/;]+", cand) if x]
    for c in tries:
        key = norm_san(c).lower().replace(" ", "")
        if key in lookup:
            return lookup[key]
        m = re.fullmatch(r"[a-z]?([a-l](?:1[0-2]|[1-9]))[-x:]?([a-l](?:1[0-2]|[1-9]))=?([a-z]?)", key)
        if m:
            for k in (m.group(1) + m.group(2) + m.group(3), m.group(1) + m.group(2)):
                if k in lookup:
                    return lookup[k]
    sq = cand.replace("=", "").lower().replace("-", "").replace("x", "")
    return lookup.get(sq)


def short(text, n=220):
    text = re.sub(r"\s+", " ", re.sub(r"MOVE\s*[:=].*", "", text or "", flags=re.I)).strip()
    return text[:n]


PIECE_WORDS = {"king": "K", "queen": "Q", "rook": "R", "bishop": "B", "knight": "N", "pawn": "P"}


SQ_IN_TEXT = re.compile(r"(?<![a-wyz])([a-l])(1[0-2]|[1-9])(?![0-9])")


def parse_free(raw, fen, variant):
    """Read an unchecked AI move. Returns 'Pe2-e4', 'N@f3', 'resign' or None."""
    if not raw:
        return None
    if re.search(r"\bresign", raw, re.I):
        return "resign"
    rows = parse_fen(fen)[0]

    def on(sq):
        i = sq_index(rows, sq)
        return rows[i[0]][i[1]] if i else None

    side = parse_fen(fen)[2]
    n_sq = len(SQ_IN_TEXT.findall(raw))
    # 1) a normal move (SAN or coordinates) when the position is a legal one
    try:
        if "@" not in raw and n_sq < 2 and sf.validate_fen(fen, variant) == sf.FEN_OK:
            legal = sf.legal_moves(variant, fen, [])
            lookup = {u.lower(): u for u in legal}
            lookup.update({norm_san(sf.get_san(variant, fen, u)).lower(): u for u in legal})
            u = match_move(raw, lookup)
            if u:
                s = SQ.findall(u)
                if "@" in u:
                    return f"{u[0]}@{''.join(s[-1])}"
                frm, to = "".join(s[0]), "".join(s[1])
                return f"{(on(frm) or 'P').lstrip('+')[-1]}{frm}-{to}"
    except Exception:
        pass
    # 2) free form: piece, from, to (whatever it is)
    text = raw
    for w, l in PIECE_WORDS.items():
        text = re.sub(rf"\b{w}s?\b", l, text, flags=re.I)
    text = re.sub(r"\b(to|from|moves?|takes|captures?|on|the|my|square)\b", " ", text, flags=re.I)
    sqs = list(SQ_IN_TEXT.finditer(text))
    if not sqs:
        return None
    def letter_before(pos):
        m = re.search(r"(?<![A-Za-z])(\+?[A-Za-z*])[\s:,x]*$", text[:pos])
        return m.group(1) if m and not SQ_IN_TEXT.fullmatch(m.group(1) + "1") else None
    if "@" in text:
        at = text.index("@")
        after = [m for m in sqs if m.start() > at]
        if after:
            p = letter_before(at) or "P"
            return f"{p.upper()}@{after[0].group(0)}"
    if len(sqs) >= 2:
        frm, to = sqs[0].group(0), sqs[1].group(0)
        p = letter_before(sqs[0].start())
        if not p or p.lower() in "abcdefghijkl" and len(p) == 1 and p.islower():
            p = on(frm) or "P"
        return f"{p.lstrip('+')[-1].upper() if not p.startswith('+') else p.upper()}{frm}-{to}"
    # one square (SAN-like 'Nf3', 'e4', 'Bxf7'): move the nearest own piece of that type there
    to = sqs[0].group(0)
    p = (letter_before(sqs[0].start()) or "P").upper()
    if p.lower() in "abcdefghijkl" and len(p) == 1 and text[:sqs[0].start()].rstrip().endswith(p.lower()):
        p = "P"
    want = p if side == "w" else p.lower()
    ti = sq_index(rows, to)
    best = None
    for r, row in enumerate(rows):
        for f, c in enumerate(row):
            if c == want and ti and (r, f) != ti:
                d = (abs(f - ti[1]), abs(r - ti[0])) if p == "P" else (max(abs(r - ti[0]), abs(f - ti[1])), abs(r - ti[0]) + abs(f - ti[1]))
                if best is None or d < best[0]:
                    best = (d, f"{chr(97 + f)}{len(rows) - r}")
    return f"{p}{best[1]}-{to}" if best else f"{p}@{to}"


def is_plausibly_legal(variant, fen, token):
    try:
        if sf.validate_fen(fen, variant) != sf.FEN_OK:
            return False
        sqs = SQ.findall(token)
        legal = sf.legal_moves(variant, fen, [])
        rows = parse_fen(fen)[0]
        if "@" in token:
            return any(m.startswith(token[0].upper() + "@" + "".join(sqs[-1])) for m in legal)
        frm, to = "".join(sqs[0]), "".join(sqs[1])
        idx = sq_index(rows, frm)
        real = rows[idx[0]][idx[1]] if idx else None
        if not real or real[-1].lower() != token.lstrip("+")[0].lower():
            return False
        return any(re.match(frm + to + r"(?![0-9])", m) for m in legal)
    except Exception:
        return False


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "maxLength": 1200},
        "white_accuracy": {"type": "integer"}, "black_accuracy": {"type": "integer"},
        "white_rating_estimate": {"type": "integer"}, "black_rating_estimate": {"type": "integer"},
        "key_moments": {"type": "array", "items": {"type": "object", "properties": {
            "move": {"type": "string"}, "side": {"type": "string"},
            "label": {"type": "string", "enum": ["brilliant", "great", "best", "good", "book", "inaccuracy", "mistake", "blunder", "hallucination"]},
            "comment": {"type": "string", "maxLength": 400}}, "required": ["move", "side", "label", "comment"]}, "minItems": 1, "maxItems": 8},
        "tips_white": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 4},
        "tips_black": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 4},
    },
    "required": ["summary", "white_accuracy", "black_accuracy", "white_rating_estimate", "black_rating_estimate", "key_moments", "tips_white", "tips_black"],
}
