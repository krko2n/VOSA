"""Chess in VOSA: all variants, you against a model or the engine, model against model, player profiles and game review."""
import asyncio
import functools
import json
import random
import re
import sys
import threading
import time

from aiohttp import web

import chessengine
import chessnames as V
import me
from chessfree import (REVIEW_SCHEMA, apply_free, ascii_board, check_end_free, check_end_rules, extract_move, history_text, is_plausibly_legal,
                       match_move, material, norm_san, parse_free, result_text, sf, short, side_to_move)

@functools.cache
def variants():
    return sorted(v for v in sf.variants() if not sf.two_boards(v))


TABLE = """create table if not exists chess(id integer primary key, variant text, mode text, white text, black text, start_fen text, moves text default '',
 status text default 'active', result text default '*', reason text default '', settings text default '{}', meta text default '[]', review text,
 created real, ended real)"""
OTHER_RULES = {"ataxx", "dobutsu", "karouk"}  # Fairy-Stockfish 14 and pyffish 0.0.91 list different legal moves (compared 22 Dec 2026)
LEVELS = {"easy": (0, 30), "medium": (8, 100), "strong": (20, 400)}


class Chess:
    def __init__(self, app):
        self.app, self.db, self.agent = app, app.db, app.agent
        self.db.x(TABLE)
        self.live, self.tasks, self.cache = {}, {}, {}
        self.eng, self.eng_lock, self.eng_used = None, threading.Lock(), 0
        self.eng_timer = threading.Timer(0, print)  # not started; replaced at the first use
        r = app.web.router
        r.add_get("/api/chess", self.info)
        r.add_get("/api/chess_game", self.open)
        r.add_get("/api/chess_games", self.games)
        r.add_get("/api/chess_players", self.players)
        r.add_post("/api/chess", self.act)
        self.names, self.first = None, asyncio.Lock()
        app.web.on_cleanup.append(self.close)

    async def known(self):
        """The variants that the engine plays. It is asked when the first game is prepared, not at every start of VOSA: until then the window would wait for a program of 365 MB."""
        async with self.first:
            if self.names is None and (e := self.eng):  # it runs already, perhaps for a review that takes half a minute: it said this when it started
                self.names = e.variants - OTHER_RULES
            if self.names is None:
                try:
                    self.names = await asyncio.to_thread(lambda: self.engine(lambda e: e.variants - OTHER_RULES))
                    await asyncio.to_thread(self.rest, 0)  # the next game starts it again
                except (RuntimeError, OSError) as e:
                    self.names = set()  # without the engine program the models still play
                    print("chess engine:", type(e).__name__, e, file=sys.stderr)
        return self.names

    async def close(self, _):
        for t in self.tasks.values():
            t.cancel()
        self.eng_timer.cancel()
        if self.eng:
            self.eng.close()

    # ---------- engine ----------
    def rest(self, after=120):
        """Close the engine when nobody has asked it for two minutes."""
        with self.eng_lock:
            if self.eng and time.time() - self.eng_used >= after:
                self.eng.close()
                self.eng = None

    def engine(self, f):
        """Use the one engine process; it is started when it is first needed and again if it ever stops."""
        with self.eng_lock:
            for again in (True, False):
                try:
                    if self.eng is None:
                        self.eng = chessengine.Engine()
                    r = f(self.eng)
                    self.eng_used = time.time()
                    self.eng_timer.cancel()
                    self.eng_timer = threading.Timer(121, self.rest)
                    self.eng_timer.daemon = True
                    self.eng_timer.start()
                    return r
                except (RuntimeError, OSError):
                    self.eng = None
                    if not again:
                        raise

    def engine_move(self, g, level):
        skill, ms = LEVELS[level]

        def go(e):
            e.set_variant(g["variant"])
            e.send(f"setoption name Skill Level value {skill}")
            e.send(f"position fen {g['start_fen']}" + (f" moves {g['moves']}" if g["moves"] else ""))
            e.send(f"go movetime {ms}")
            return re.search(r"bestmove (\S+)", e.until("bestmove"))[1]
        return self.engine(go)

    def review_engine(self, g, fens, uci, valid, note):
        def go(e):
            if g["variant"] not in e.variants - OTHER_RULES:
                return None
            e.set_variant(g["variant"])
            e.send("setoption name Skill Level value 20")
            evals, bests = [], []
            for i, fen in enumerate(fens):
                note(f"Engine: position {i + 1} of {len(fens)}")
                if not valid[i]:
                    evals.append(None)
                    bests.append(None)
                    continue
                cp, mate, best = e.analyse(fen, 150 if len(fens) > 80 else 300)
                v = chessengine.to_cp(cp, mate)
                evals.append(v if side_to_move(fen) == "w" else -v)
                bests.append(best)
            return evals, bests
        got = self.engine(go)
        if not got:
            return None
        evals, bests = got
        per, acc = [], {"w": [], "b": []}
        for i, mv in enumerate(uci):
            if evals[i] is None or evals[i + 1] is None:
                per.append(None)
                continue
            side = side_to_move(fens[i])
            sign = 1 if side == "w" else -1
            loss = max(0.0, chessengine.win_pct(sign * evals[i]) - chessengine.win_pct(sign * evals[i + 1]))
            best = bests[i]
            try:
                san = sf.get_san(g["variant"], fens[i], best) if best else None
            except Exception:
                san = best
            per.append({"loss": round(loss, 1), "label": chessengine.label(loss, mv, best), "best": best, "best_san": san})
            acc[side].append(chessengine.move_accuracy(loss))
        return {"evals": evals, "moves": per, "accuracy": {s: round(sum(v) / len(v)) if v else None for s, v in acc.items()}}

    # ---------- games ----------
    def row(self, gid):
        g = self.db.one("select * from chess where id=?", gid)
        if not g:
            raise ValueError("This game no longer exists.")
        return g

    def positions(self, g):
        moves = g["moves"].split()
        old = self.cache.get(g["id"])
        if old and old[0] == moves[:len(old[0])]:
            fens, labels = list(old[1]), list(old[2])
        else:
            fens, labels = [g["start_fen"]], []
        for i in range(len(labels), len(moves)):
            if g["mode"] == "rules":
                labels.append(sf.get_san(g["variant"], fens[-1], moves[i]))
                fens.append(sf.get_fen(g["variant"], g["start_fen"], moves[:i + 1]))
            else:
                labels.append(moves[i])
                fens.append(apply_free(fens[-1], moves[i], i + 1))
        self.cache[g["id"]] = (moves, fens, labels)
        return fens, labels

    def name(self, p):
        return me.name if p == "you" else "Engine, " + p[7:] if p.startswith("engine:") else \
            self.app.models.models.get(p, {}).get("name", p)

    def full(self, gid):
        g = self.row(gid)
        fens, labels = self.positions(g)
        moves = g["moves"].split()
        turn = side_to_move(fens[-1])
        d = {**g, "settings": json.loads(g["settings"]), "meta": json.loads(g["meta"]), "review": json.loads(g["review"]) if g["review"] else None,
             "fens": fens, "labels": labels, "moves": moves, "turn": turn, "title": V.title(g["variant"]), "rules": V.rules(g["variant"]),
             "letters": V.uses_letters(g["variant"]), "names": {"w": self.name(g["white"]), "b": self.name(g["black"])}, "live": self.live.get(gid)}
        if g["status"] == "active" and g["mode"] == "rules":
            d["check"] = bool(sf.gives_check(g["variant"], g["start_fen"], moves))
            if (g["white"] if turn == "w" else g["black"]) == "you":
                legal = sf.legal_moves(g["variant"], g["start_fen"], moves)
                d["legal"] = [{"uci": u, "san": u if len(legal) > 200 else sf.get_san(g["variant"], fens[-1], u)} for u in legal]
        return d

    async def open(self, req):
        """VOSA was closed while the opponent was thinking: his move comes as soon as you look at the game again."""
        gid = int(req.query["id"])
        g = self.row(gid)
        if g["status"] == "active" and "you" in (g["white"], g["black"]) and gid not in self.live:
            turn = side_to_move((await asyncio.to_thread(self.positions, g))[0][-1])
            if (g["white"] if turn == "w" else g["black"]) != "you":  # else every look would tell the window to look again
                self.kick(gid)
        return await self.reply(gid)

    async def reply(self, gid):
        return web.json_response(await asyncio.to_thread(self.full, gid))

    def tell(self, gid):
        self.app.emit("chess", {"id": gid, "live": self.live.get(gid)})

    def finish(self, gid, result, reason):
        self.db.x("update chess set status='finished', result=?, reason=?, ended=? where id=? and status='active'", result, reason, time.time(), gid)

    def push(self, g, move, info):
        """Add one move that was already checked; ends the game when the rules say so."""
        moves = (g["moves"] + " " + move).strip()
        self.db.x("update chess set moves=?, meta=? where id=? and status='active'", moves, json.dumps(json.loads(g["meta"]) + [info]), g["id"])
        g = self.row(g["id"])
        end = check_end_rules(g, moves.split()) if g["mode"] == "rules" else check_end_free(g, self.positions(g)[0][-1], len(moves.split()))
        if end:
            self.finish(g["id"], *end)
        return g

    def kick(self, gid):
        if gid not in self.tasks:
            self.tasks[gid] = asyncio.create_task(self.play(gid))
            self.tasks[gid].add_done_callback(lambda _: self.tasks.pop(gid, None))

    async def play(self, gid):
        """Plays for the models and the engine until the user is to move or the game is over."""
        try:
            while True:
                g = self.row(gid)
                fens, _ = await asyncio.to_thread(self.positions, g)
                turn = side_to_move(fens[-1])
                who = g["white"] if turn == "w" else g["black"]
                if g["status"] != "active" or who == "you":
                    break
                self.live[gid] = {"who": self.name(who), "side": turn, "phase": "Thinking", "since": time.time()}
                self.tell(gid)
                t0 = time.time()
                if who.startswith("engine:"):
                    mv = await asyncio.to_thread(self.engine_move, g, who[7:])
                    if mv not in sf.legal_moves(g["variant"], g["start_fen"], g["moves"].split()):
                        raise RuntimeError(f"The engine offered {mv}, which is not legal here.")
                    info = {"t": round(time.time() - t0, 1)}
                else:
                    async with self.agent.gpu:
                        await self.app.models.ensure(who, self.agent.default_ctx(who))
                        mv, info = await (self.think if g["mode"] == "rules" else self.think_free)(g, turn, who, fens)
                    info["t"] = round(time.time() - t0)
                if mv == "resign":
                    self.finish(gid, result_text("b" if turn == "w" else "w"), f"{'White' if turn == 'w' else 'Black'} resigned")
                    break
                await asyncio.to_thread(self.push, g, mv, info)
                self.live.pop(gid, None)
                self.tell(gid)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.live[gid] = {"phase": "error", "error": str(e)[:300]}
            self.tell(gid)
            return
        self.live.pop(gid, None)
        self.tell(gid)

    async def ask(self, gid, msgs, **opts):
        n = 0

        async def on_delta(kind, piece):
            nonlocal n
            n += 1
            if n % 25 == 0 and gid in self.live:
                self.live[gid].update(phase="Thinking" if kind == "think" else "Answering")
                self.tell(gid)
        r = await self.app.models.chat("main", msgs, None, on_delta, **opts)
        return r["text"]

    def talk(self, g, turn, fens, end):
        me = "White" if turn == "w" else "Black"
        _, labels = self.positions(g)
        return [{"role": "system", "content": f"You play {V.title(g['variant'])} as {me} and want to win. Rules: {V.rules(g['variant'])} "
                 "Uppercase letters are White's pieces, lowercase are Black's."},
                {"role": "user", "content": f"Board, {me} to move:\n{ascii_board(fens[-1])}\n\nFEN: {fens[-1]}\nMoves so far: {history_text(g, labels)}\n{end}"}]

    async def think(self, g, turn, model, fens):
        """A model's move, checked by the rules. After too many illegal tries a random legal move is played and marked."""
        st = json.loads(g["settings"])
        legal = sf.legal_moves(g["variant"], g["start_fen"], g["moves"].split())
        sans = [sf.get_san(g["variant"], fens[-1], u) for u in legal]
        listing = ", ".join(f"{s} ({u})" for s, u in zip(sans, legal))
        msgs = self.talk(g, turn, fens, (f"Legal moves: {listing}\n" if st.get("show_legal", True) else "") +
                         "\nPick the best move. Say why in one short sentence, then end with one line:\nMOVE: <your move>")
        if not st.get("think") and st.get("show_legal", True) and len(legal) <= 250:  # the answer can only be a legal move, so no retries are needed
            schema = {"type": "object", "properties": {"why": {"type": "string", "maxLength": 140}, "move": {"enum": sans}}, "required": ["why", "move"], "additionalProperties": False}
            ask = self.talk(g, turn, fens, f"Legal moves: {', '.join(sans)}\nFirst say in one short sentence why, then give the best move.")
            text = await self.ask(g["id"], ask, temperature=0.4, max_tokens=200, chat_template_kwargs={"enable_thinking": False},
                                  response_format={"type": "json_schema", "json_schema": {"name": "move", "strict": True, "schema": schema}})
            try:
                d = json.loads(text)
                return legal[sans.index(d["move"])], {"r": 0, "c": d["why"]}
            except (ValueError, KeyError):
                pass  # cut off: ask the long way below
        lookup = {u.lower(): u for u in legal} | {norm_san(s).lower(): u for s, u in zip(sans, legal)}
        deep = bool(st.get("think"))
        for tries in range(int(st.get("retries", 4)) + 1):
            text = await self.ask(g["id"], msgs, temperature=0.3, max_tokens=3000 if deep else 300, chat_template_kwargs={"enable_thinking": deep},
                                  thinking_budget_tokens=2000 if deep else None)
            if hit := match_move(extract_move(text), lookup):
                return hit, {"r": tries, "c": short(text)}
            msgs += [{"role": "assistant", "content": text or "(nothing)"}, {"role": "user", "content": f"That is not a legal move. Legal moves: {listing}\nEnd with: MOVE: <move>"}]
        return random.choice(legal), {"r": tries + 1, "a": True, "c": ""}

    async def think_free(self, g, turn, model, fens):
        """Model against model without a referee: what it says is played, impossible moves included (marked)."""
        msgs = self.talk(g, turn, fens, "\nSay why in one short sentence, then end with one line:\nMOVE: <piece letter> <from square> <to square>   (example: MOVE: N g1 f3)\n"
                         "To place a piece from your hand: MOVE: <piece letter> @ <square>\nTo give up: MOVE: resign")
        text = ""
        for tries in range(3):
            text = await self.ask(g["id"], msgs, temperature=0.3, max_tokens=300, chat_template_kwargs={"enable_thinking": False})
            if tok := parse_free(extract_move(text), fens[-1], g["variant"]):
                return tok, {"r": tries, "i": tok != "resign" and not is_plausibly_legal(g["variant"], fens[-1], tok), "c": short(text)}
            msgs += [{"role": "assistant", "content": text or "(nothing)"}, {"role": "user", "content": "I could not read a move. End with one line like: MOVE: N g1 f3"}]
        return "--", {"r": 3, "i": True, "c": short(text)}

    # ---------- review ----------
    async def review(self, gid, model):
        def note(t):
            self.live[gid] = {"phase": t, "review": True}
            loop.call_soon_threadsafe(self.tell, gid)
        loop = asyncio.get_running_loop()
        try:
            g = self.row(gid)
            fens, labels = await asyncio.to_thread(self.positions, g)
            moves, meta = g["moves"].split(), json.loads(g["meta"])
            if g["mode"] == "rules":
                uci, valid = moves, [True] * len(fens)
            else:
                uci = [re.sub(r"^\+?[A-Za-z*]([a-l]\d+)-([a-l]\d+)$", r"\1\2", m) for m in moves]
                valid = [sf.validate_fen(f, g["variant"]) == sf.FEN_OK for f in fens]
            eng = await asyncio.to_thread(self.review_engine, g, fens, uci, valid, note)
            out = {"model": model, "engine": eng, "material": [material(f) for f in fens], "counts": {"w": {}, "b": {}}}
            for i, m in enumerate(eng["moves"] if eng else []):
                if m:
                    c = out["counts"][side_to_move(fens[i])]
                    c[m["label"]] = c.get(m["label"], 0) + 1
            if model:
                note(f"{self.name(model)} explains the game")
                lines = []
                for i, lab in enumerate(labels):
                    w = side_to_move(fens[i]) == "w"
                    ev, m = eng and eng["evals"][i + 1], eng and eng["moves"][i]
                    x = [f"eval {ev / 100:+.1f}" if abs(ev) < 9000 else "forced mate"] if ev is not None and eng else [f"material {out['material'][i + 1]:+d}"]
                    if m and m["label"] in ("inaccuracy", "mistake", "blunder"):
                        x.append(f"{m['label'].upper()}, better was {m['best_san']}")
                    if meta[i].get("i"):
                        x.append("IMPOSSIBLE MOVE")
                    lines.append(f"{i // 2 + 1}{'.' if w else '...'} {lab} ({', '.join(x)})")
                async with self.agent.gpu:
                    await self.app.models.ensure(model, self.agent.default_ctx(model))
                    r = await self.app.models.chat("main", [{"role": "user", "content":
                        f"Explain this {V.title(g['variant'])} game to a club player.\nRules: {V.rules(g['variant'])}\nWhite: {self.name(g['white'])}, Black: {self.name(g['black'])}. "
                        f"Result {g['result']} ({g['reason']}).\nMoves, with the engine's judgement after each (plus is good for White):\n" + "\n".join(lines) +
                        "\n\nGive a short summary, 2 to 6 key moments (every blunder first; use the move text and the engine's label; say what went wrong and the better move) "
                        "and up to 3 tips for each side. Plain words."}], temperature=0.2, max_tokens=2500, chat_template_kwargs={"enable_thinking": False},
                        response_format={"type": "json_schema", "json_schema": {"name": "review", "strict": True, "schema": SLIM}})
                out["words"] = json.loads(r["text"])
            self.db.x("update chess set review=? where id=?", json.dumps(out), gid)
            self.live.pop(gid, None)
        except Exception as e:
            self.live[gid] = {"phase": "error", "error": str(e)[:300]}
        self.tell(gid)

    # ---------- routes ----------
    async def info(self, req):
        names = await self.known()
        return web.json_response({"variants": [{"id": v, "title": V.title(v), "rules": V.rules(v), "engine": v in names} for v in
                                               sorted(variants(), key=lambda v: (v != "chess", V.title(v).lower()))]})

    async def games(self, req):
        out = self.db.q("select id,variant,mode,white,black,status,result,reason,created,moves from chess order by id desc limit 300")
        for g in out:
            g.update(title=V.title(g["variant"]), names=[self.name(g["white"]), self.name(g["black"])], plies=len(g.pop("moves").split()))
        return web.json_response(out)

    async def players(self, req):
        out = {}
        for g in self.db.q("select * from chess"):
            meta = json.loads(g["meta"])
            first = side_to_move(g["start_fen"])
            for side, p in (("w", g["white"]), ("b", g["black"])):
                s = out.setdefault(p, {"id": p, "name": self.name(p), "games": 0, "wins": 0, "draws": 0, "losses": 0, "moves": 0, "bad": 0, "accuracy": [], "variants": {}})
                mine = meta[0 if side == first else 1::2]
                s["moves"] += len(mine)
                s["bad"] += sum(bool(m.get("i") or m.get("a") or m.get("r")) for m in mine)
                if g["status"] != "finished" or g["reason"] == "stopped":  # a game that was broken off is no draw
                    continue
                s["games"] += 1
                s["draws" if g["result"] == "1/2-1/2" else "wins" if (g["result"] == "1-0") == (side == "w") else "losses"] += 1
                t = V.title(g["variant"])
                s["variants"][t] = s["variants"].get(t, 0) + 1
                r = json.loads(g["review"]) if g["review"] else None
                if r and r.get("engine") and r["engine"]["accuracy"][side] is not None:
                    s["accuracy"].append(r["engine"]["accuracy"][side])
        for s in out.values():
            s["accuracy"] = round(sum(s["accuracy"]) / len(s["accuracy"])) if s["accuracy"] else None
            s["score"] = round(100 * (s["wins"] + s["draws"] / 2) / s["games"]) if s["games"] else None
        return web.json_response(sorted(out.values(), key=lambda s: (-s["games"], s["name"])))

    async def act(self, req):
        d = await req.json()
        do = d["do"]
        if do == "new":
            names = await self.known()
            if d["variant"] not in variants():
                raise ValueError("VOSA does not know this variant.")
            for p in (d["white"], d["black"]):
                if p.startswith("engine:") and (p[7:] not in LEVELS or d["variant"] not in names):
                    raise ValueError(f"The engine does not know {V.title(d['variant'])}. Pick a model as the opponent.")
                if p != "you" and not p.startswith("engine:") and p not in self.app.models.models:
                    raise ValueError("That model is not on this SSD.")
            models = all(p != "you" and not p.startswith("engine:") for p in (d["white"], d["black"]))
            st = {k: d[k] for k in ("think", "show_legal", "retries", "max_plies") if k in d}
            with self.db.lock:
                gid = self.db.c.execute("insert into chess(variant,mode,white,black,start_fen,settings,created) values(?,?,?,?,?,?,?)",
                                        (d["variant"], "free" if models and d.get("free") else "rules", d["white"], d["black"], sf.start_fen(d["variant"]),
                                         json.dumps(st), time.time())).lastrowid
                self.db.c.commit()
            self.kick(gid)
            return await self.reply(gid)
        gid = int(d["id"])
        g = self.row(gid)
        if do == "delete":
            if self.live.get(gid, {}).get("review") and self.live[gid]["phase"] != "error":
                raise ValueError("The review of this game is still running. Delete it when it is done.")
            if t := self.tasks.get(gid):
                t.cancel()
                await asyncio.wait({t}, timeout=5)
            self.db.x("delete from chess where id=?", gid)
            self.live.pop(gid, None)  # the next game may get the same number
            self.cache.pop(gid, None)
            return web.json_response({})
        if do == "review":
            if self.live.get(gid, {}).get("phase", "error") != "error":  # after an error you may try again
                raise ValueError("This game is still busy.")
            self.live[gid] = {"phase": "Starting the review", "review": True}
            self.rev = asyncio.create_task(self.review(gid, d.get("model") or ""))
            return await self.reply(gid)
        if g["status"] != "active":
            raise ValueError("This game is over.")
        turn = side_to_move(self.positions(g)[0][-1])
        if do == "move":
            if (g["white"] if turn == "w" else g["black"]) != "you":
                raise ValueError("It is not your move.")
            if d["move"] not in sf.legal_moves(g["variant"], g["start_fen"], g["moves"].split()):
                raise ValueError("That move is not legal here.")
            await asyncio.to_thread(self.push, g, d["move"], {"t": 0})
            self.kick(gid)
        elif do == "go_on":
            self.live.pop(gid, None)
            self.kick(gid)
        elif do in ("resign", "draw", "stop"):
            if t := self.tasks.get(gid):
                t.cancel()
                await asyncio.sleep(0)
            self.live.pop(gid, None)
            if do == "resign":
                me = turn if g["white"] == g["black"] == "you" else "w" if g["white"] == "you" else "b"
                self.finish(gid, result_text("b" if me == "w" else "w"), f"{'White' if me == 'w' else 'Black'} resigned")
            else:
                self.finish(gid, "1/2-1/2", "draw agreed" if do == "draw" else "stopped")
        self.tell(gid)
        return await self.reply(gid)


_p = REVIEW_SCHEMA["properties"]
SLIM = {"type": "object", "properties": {"summary": {"type": "string", "maxLength": 900}, "key_moments": _p["key_moments"], "tips_white": _p["tips_white"],
        "tips_black": _p["tips_black"]}, "required": ["summary", "key_moments", "tips_white", "tips_black"]}


def install(app):
    app.chess = Chess(app)
