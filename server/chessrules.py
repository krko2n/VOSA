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
        here, legal, bare = fens[-1], sf.legal_moves(variant, start, done), lambda x: re.sub(r"[+#!?]+$", "", x)
        want = bare(m.replace("0-0-0", "O-O-O").replace("0-0", "O-O"))
        san = lambda u: sf.get_san(variant, here, u)  # every call takes some 20 ms: asked for all moves, a game of 60 half moves kept VOSA standing for 40 seconds
        likely = [x for x in legal if x[2:4] in want or want.startswith("O-O") and x[1:2] == x[3:4]]
        u = m if m in legal else next((x for L in (likely, [x for x in legal if x not in likely]) for x in L if bare(san(x)) == want), None)
        if not u:
            raise ValueError(f"{raw} is not a legal move after {' '.join(sans) or 'the start position'}")
        sans.append(san(u))
        done.append(u)
        fens.append(sf.get_fen(variant, start, done))
    return fens, sans
