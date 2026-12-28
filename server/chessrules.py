"""Chess rules through pyffish (Fairy-Stockfish), used by the chess page and by chess boards inside answers."""
import re

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def replay(fen, moves, variant="chess"):
    """Play SAN or UCI moves from a position. Returns every position and the moves in SAN; an illegal move raises ValueError."""
    import pyffish as sf
    start = fen.strip() or START
    if variant == "chess" and sf.validate_fen(start, variant) != 1:
        raise ValueError(f"this is not a valid position: {start}")
    fens, sans, done = [start], [], []
    for raw in moves:
        m = re.sub(r"^\d+\.(\.\.)?\s*", "", raw.strip())
        legal = sf.legal_moves(variant, start, done)
        named = {sf.get_san(variant, start_now(sf, variant, start, done), u): u for u in legal}
        plain = {k.rstrip("+#"): u for k, u in named.items()}
        u = m if m in legal else plain.get(re.sub(r"[+#!?]+$", "", m.replace("0-0-0", "O-O-O").replace("0-0", "O-O")))
        if not u:
            raise ValueError(f"{raw} is not a legal move after {' '.join(sans) or 'the start position'}")
        sans.append(next(k for k, x in named.items() if x == u))
        done.append(u)
        fens.append(sf.get_fen(variant, start, done))
    return fens, sans


def start_now(sf, variant, start, done):
    return sf.get_fen(variant, start, done) if done else start
