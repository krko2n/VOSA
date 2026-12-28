"""Fairy-Stockfish (UCI) analysis for game reviews: evaluations, move labels and accuracy like chess.com/lichess."""
import math
import os
import re
import subprocess
import threading

from paths import BIN

EXE = str(BIN / "chess" / "fairy-stockfish.exe")
_lock = threading.Lock()


def available():
    return os.path.isfile(EXE)


class Engine:
    def __init__(self):
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        self.p = subprocess.Popen([EXE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, bufsize=1, creationflags=flags, cwd=os.path.dirname(EXE))
        from models import adopt
        adopt(self.p)
        self.variant = None
        self.send("uci")
        out = self.until("uciok")
        m = re.search(r"option name UCI_Variant type combo default \S+ (.*)", out)
        self.variants = set(re.findall(r"var (\S+)", m.group(1))) if m else {"chess"}
        threads = max(1, min(4, (os.cpu_count() or 2) // 2))
        self.send(f"setoption name Threads value {threads}")
        self.send("setoption name Hash value 128")
        self.ready()

    def send(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def until(self, token):
        lines = []
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("engine stopped")
            lines.append(line)
            if line.startswith(token):
                return "".join(lines)

    def ready(self):
        self.send("isready")
        self.until("readyok")

    def set_variant(self, variant):
        if variant == self.variant:
            return
        self.variant = variant
        self.send(f"setoption name UCI_Variant value {variant}")
        self.send("ucinewgame")
        self.ready()

    def analyse(self, fen, movetime):
        """-> (score in centipawns for the side to move, or None; mate distance or None; best move or None)."""
        self.send(f"position fen {fen}")
        self.send(f"go movetime {movetime}")
        out = self.until("bestmove")
        cp = mate = None
        for m in re.finditer(r"score (cp|mate) (-?\d+)", out):
            if m.group(1) == "cp":
                cp, mate = int(m.group(2)), None
            else:
                mate, cp = int(m.group(2)), None
        best = re.search(r"bestmove (\S+)", out).group(1)
        return cp, mate, (None if best in ("(none)", "0000") else best)

    def close(self):
        try:
            self.send("quit")
            self.p.wait(5)
        except Exception:
            self.p.kill()


def to_cp(cp, mate):
    if mate is not None:
        return (10000 - abs(mate) * 10) * (1 if mate > 0 else -1) if mate != 0 else -10000
    return cp if cp is not None else 0


def win_pct(cp):
    cp = max(-1500, min(1500, cp))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_accuracy(loss):
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669))


def label(loss, played, best, is_only=False):
    if best and played == best:
        return "best"
    if loss >= 30:
        return "blunder"
    if loss >= 20:
        return "mistake"
    if loss >= 10:
        return "inaccuracy"
    if loss <= 2:
        return "excellent"
    return "good"


def analyse_game(variant, fens, moves, valid, progress=None, movetime=400):
    """fens[i] = position before moves[i]. valid[i] = whether fens[i] is a real legal position.
    Returns dict with per-ply eval (White view, cp), per-move label/loss/best, accuracy per side."""
    with _lock:
        eng = Engine()
        try:
            if variant not in eng.variants:
                return None
            eng.set_variant(variant)
            evals, bests = [], []
            for i, fen in enumerate(fens):
                if progress:
                    progress(i, len(fens))
                if not valid[i]:
                    evals.append(None)
                    bests.append(None)
                    continue
                cp, mate, best = eng.analyse(fen, movetime)
                white_to_move = fen.split(" ")[1] == "w"
                v = to_cp(cp, mate)
                if best is None and mate is None and cp is None:
                    v = 0
                evals.append(v if white_to_move else -v)
                bests.append(best)
        finally:
            eng.close()
    per_move, acc = [], {"w": [], "b": []}
    for i, mv in enumerate(moves):
        side = fens[i].split(" ")[1]
        if evals[i] is None or i + 1 >= len(evals) or evals[i + 1] is None:
            per_move.append(None)
            continue
        sign = 1 if side == "w" else -1
        before, after = win_pct(sign * evals[i]), win_pct(sign * evals[i + 1])
        loss = max(0.0, before - after)
        lab = label(loss, mv, bests[i])
        per_move.append({"loss": round(loss, 1), "label": lab, "best": bests[i]})
        acc[side].append(move_accuracy(loss))
    accuracy = {s: (round(sum(v) / len(v)) if v else None) for s, v in acc.items()}
    return {"evals": evals, "moves": per_move, "accuracy": accuracy}
