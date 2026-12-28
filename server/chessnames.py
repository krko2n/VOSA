"""Names and short rule descriptions shown to players and given to the AI."""

TITLES = {
    "chess": "Chess (orthodox)", "normal": "Chess (normal)", "fischerandom": "Chess960 (Fischer Random)",
    "crazyhouse": "Crazyhouse", "atomic": "Atomic", "kingofthehill": "King of the Hill", "3check": "Three-check",
    "5check": "Five-check", "antichess": "Antichess", "giveaway": "Giveaway", "suicide": "Suicide", "losers": "Losers",
    "horde": "Horde", "racingkings": "Racing Kings", "duck": "Duck Chess", "seirawan": "S-Chess (Seirawan)",
    "capablanca": "Capablanca Chess", "grand": "Grand Chess", "xiangqi": "Xiangqi (Chinese chess)",
    "shogi": "Shogi (Japanese chess)", "janggi": "Janggi (Korean chess)", "makruk": "Makruk (Thai chess)",
    "shatranj": "Shatranj", "chaturanga": "Chaturanga", "minishogi": "Minishogi", "minixiangqi": "Mini Xiangqi",
    "gardner": "Gardner Minichess (5x5)", "los alamos": "Los Alamos", "losalamos": "Los Alamos (6x6)",
    "knightmate": "Knightmate", "extinction": "Extinction chess", "placement": "Placement chess",
    "berolina": "Berolina chess", "spartan": "Spartan chess", "shako": "Shako", "janus": "Janus chess",
    "embassy": "Embassy chess", "gothic": "Gothic chess", "chigorin": "Chigorin chess", "almost": "Almost chess",
    "amazon": "Amazon chess", "grasshopper": "Grasshopper chess", "nightrider": "Nightrider chess",
    "torpedo": "Torpedo chess", "pawnback": "Pawn-back chess", "pawnsideways": "Pawn-sideways chess",
    "nocastle": "No-castling chess", "threekings": "Three Kings", "kinglet": "Kinglet", "coregal": "Coregal chess",
    "atomar": "Atomar", "nocheckatomic": "Atomic (no check)", "petrified": "Petrified chess", "joust": "Joust",
    "snailtrail": "Snail trail", "isolation": "Isolation", "ataxx": "Ataxx", "breakthrough": "Breakthrough",
    "clobber": "Clobber", "flipello": "Flipello (Othello)", "kyotoshogi": "Kyoto shogi", "dobutsu": "Dobutsu shogi",
    "euroshogi": "Euroshogi", "torishogi": "Tori shogi", "yarishogi": "Yari shogi", "checkshogi": "Check shogi",
    "sittuyin": "Sittuyin (Burmese chess)", "cambodian": "Ouk Chatrang (Cambodian)", "asean": "ASEAN chess",
    "shatar": "Shatar (Mongolian)", "courier": "Courier chess", "manchu": "Manchu chess", "orda": "Orda",
    "hoppelpoppel": "Hoppel-Poppel", "chessgi": "Chessgi", "pocketknight": "Pocket Knight", "shouse": "S-House",
    "capahouse": "Capahouse", "caparandom": "Capablanca Random", "armageddon": "Armageddon",
    "mini": "Mini chess", "micro": "Micro chess", "judkins": "Judkins shogi", "gorogoro": "Goro goro shogi",
    "wolf": "Wolf chess", "tencubed": "Ten Cubed", "opulent": "Opulent chess", "centaur": "Centaur chess",
    "chancellor": "Chancellor chess", "modern": "Modern chess", "dragon": "Dragon chess", "misere": "Misère chess",
}

RULES = {
    "chess": "Standard chess rules.",
    "normal": "Standard chess rules.",
    "fischerandom": "Chess960: standard rules but the back rank starts shuffled; castling puts king and rook on the usual castled squares.",
    "crazyhouse": "Standard chess, but captured pieces change color and go to your hand; instead of moving you may drop a piece from your hand on an empty square (written like P@e4). Pawns cannot be dropped on the 1st or 8th rank.",
    "atomic": "Every capture is an explosion: the capturing piece and all non-pawn pieces on the 8 surrounding squares are removed. Blowing up the enemy king wins. Kings cannot capture.",
    "kingofthehill": "Standard chess, but you also win instantly by moving your king to one of the 4 center squares (d4, e4, d5, e5).",
    "3check": "Standard chess, but giving check 3 times wins the game.",
    "5check": "Standard chess, but giving check 5 times wins the game.",
    "antichess": "Captures are compulsory. The king is an ordinary piece (no check). You win by losing all your pieces or by having no legal move.",
    "giveaway": "Captures are compulsory; the king is an ordinary piece. Lose all your pieces (or get stalemated) to win.",
    "suicide": "Captures are compulsory; the king is an ordinary piece. Lose all your pieces to win.",
    "losers": "Captures are compulsory; the goal is to lose all pieces but the king, or to be checkmated.",
    "horde": "White has 36 pawns and no king; Black has a normal army. Black wins by capturing every white piece, White wins by checkmating.",
    "racingkings": "No checks are allowed. Both kings race: the first king to reach the 8th rank wins.",
    "duck": "Standard chess without check; after each move the player must move the duck (a blocking piece, *) to any empty square. Capturing the king wins. A move is written like e2e4,d5d6 (piece move, then duck move).",
    "seirawan": "Standard chess plus a Hawk (H: bishop+knight) and an Elephant (E: rook+knight) in hand; when a back-rank piece first moves, you may gate one in on the square it left (move suffix h or e).",
    "capablanca": "10x8 board with Archbishop (A: bishop+knight) and Chancellor (C: rook+knight) added; otherwise standard chess.",
    "grand": "10x10 board with Marshal (C: rook+knight) and Cardinal (A: bishop+knight); pawns promote on the 8th-10th rank.",
    "xiangqi": "Chinese chess on a 9x10 board: General (K) stays in the palace, Advisors (A) and Elephants (B) defend, Horses (N) can be blocked, Cannons (C) capture by jumping exactly one piece, Chariots (R) move like rooks, Soldiers (P) move forward and sideways after crossing the river. Kings may not face each other on an open file.",
    "shogi": "Japanese chess on 9x9: captured pieces go to your hand and can be dropped back (P@e5); pieces promote (+) in the last three ranks. Pieces: K king, R rook, B bishop, G gold, S silver, N knight, L lance, P pawn.",
    "janggi": "Korean chess on 9x10 with palace rules similar to xiangqi; cannons must jump to move or capture and cannot jump/capture cannons. Passing is allowed.",
    "makruk": "Thai chess: Met (M, moves one square diagonally), Khon (S, like a silver general), pawns start on the 3rd rank and promote to Met on the 6th rank.",
    "shatranj": "Ancient chess: Ferz (Q) moves one square diagonally, Alfil (B) jumps two squares diagonally. Baring the opponent's king also wins.",
    "minishogi": "Shogi on a 5x5 board with drops and promotion.",
    "gardner": "Chess on a 5x5 board.",
    "losalamos": "Chess on 6x6 without bishops, no castling, no double pawn step.",
    "knightmate": "The royal piece is a knight-moving king (K moves as a knight); ordinary 'kings' (C) are mere men.",
    "extinction": "Win by capturing all pieces of one type of the opponent (e.g. all knights). The king is not royal.",
    "placement": "Players first place their back-rank pieces from hand, then play normal chess.",
    "berolina": "Pawns move diagonally and capture straight forward.",
    "spartan": "Black plays the Spartan army (two kings, hoplites, lieutenants, generals, warlords, captains) against standard white pieces.",
    "amazon": "The queen also moves like a knight (Amazon).",
    "atomar": "Atomic variant with a different explosion rule set.",
    "ataxx": "Ataxx on a 7x7 board: clone to an adjacent square or jump two squares; converted neighbours flip to your color. Most stones wins.",
    "breakthrough": "Pawns only: get one pawn to the opponent's back rank to win.",
}


def title(v: str) -> str:
    return TITLES.get(v, v.replace("-", " ").title())


def rules(v: str) -> str:
    return RULES.get(v, f"The '{v}' variant as defined by the Fairy-Stockfish rule set (a chess variant). Uppercase letters are White's pieces, lowercase are Black's.")


# Families drawn with letters instead of western chess pieces.
LETTER_FAMILIES = ("shogi", "xiangqi", "janggi", "dobutsu", "gorogoro", "manchu", "judkins", "ataxx", "flipello",
                   "flipersi", "clobber", "isolation", "breakthrough", "makruk", "makpong", "cambodian", "sittuyin",
                   "asean", "raazuvaa", "karouk", "ai-wok")


def uses_letters(v: str) -> bool:
    return any(f in v for f in LETTER_FAMILIES)
