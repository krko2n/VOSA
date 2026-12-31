"""Chess: every variant starts and stays legal, a real game in the window, model against model, review, profiles."""
import asyncio
import os
import random
import time

from harness import check
from t_4_chat import FAST

SHARES = 4


async def variants(v, share):
    """A quarter of the variants: new game, then moves from the window's list and from the engine, each checked by the rules library."""
    from chessfree import sf
    allv = (await v.get("chess"))["variants"]
    check(len(allv) == 118, f"{len(allv)} variants")
    rnd, n = random.Random(share), 0
    for x in allv[share::SHARES]:
        g = await v.post("chess", do="new", variant=x["id"], white="you", black="engine:easy" if x["engine"] else "you")
        check("id" in g and g["legal"], f"{x['id']}: a new game starts: {str(g)[:200]}")
        t0 = time.time()
        while g["status"] == "active" and len(g["moves"]) < 8:
            check(time.time() - t0 < 40, f"{x['id']}: the engine hangs: {g['live']}")
            if not g.get("legal"):
                check(not (g["live"] or {}).get("error"), f"{x['id']}: {g['live']}")
                await asyncio.sleep(0.03)
                g = await v.get(f"chess_game?id={g['id']}")
                continue
            g = await v.post("chess", do="move", id=g["id"], move=rnd.choice(g["legal"])["uci"])
            check("moves" in g, f"{x['id']}: {g}")
        done = []
        for m in g["moves"]:
            check(m in sf.legal_moves(x["id"], g["start_fen"], done), f"{x['id']}: {m} after {done} is not legal")
            done.append(m)
        n += len(done)
        if g["status"] == "active":
            await v.post("chess", do="stop", id=g["id"])
        r = await v.post("chess", do="move", id=g["id"], move="a1a1")
        check("error" in r, "a finished game takes no moves")
    return f"{len(allv[share::SHARES])} variants, {n} moves, all legal"


async def test_chess_variants_1(v):
    return await variants(v, 0)


async def test_chess_variants_2(v):
    return await variants(v, 1)


async def test_chess_variants_3(v):
    return await variants(v, 2)


async def test_chess_variants_4(v):
    return await variants(v, 3)


async def test_chess_page(v):
    """Play in the window with the mouse, find a planted blunder, and keep the profile over a restart."""
    p = v.page
    await v.home()
    await p.click('[data-nav="chess"]')
    await v.shot("chess-home")
    await p.click("#new-game")
    await p.fill("#variant-search", "crazy")
    await p.click('[data-variant="crazyhouse"]')
    await v.shot("chess-new")
    await p.select_option("#chess-black", "you")
    await p.click('button:has-text("Start the game")')
    await p.wait_for_selector("#board")

    async def move(a, b):
        n = await p.locator("#moves .mv").count()
        await p.click(f'[data-hand="{a}"]' if len(a) == 1 else f'[data-sq="{a}"]')
        await p.click(f'[data-sq="{b}"]')
        await v.until("n => document.querySelectorAll('#moves .mv').length > n", n, 10)
    for a, b in (("e2", "e4"), ("d7", "d5"), ("e4", "d5"), ("d8", "d5"), ("b1", "c3"), ("d5", "a5")):
        await move(a, b)
    await move("P", "d5")
    check(await p.locator('[data-sq="d5"] .cp.w').count() == 1, "a pawn dropped from the hand stands on d5")
    await v.shot("chess-play")
    await p.click('button:has-text("Resign")')
    await p.click('.dlg button:has-text("Cancel")')
    check(not await p.locator("#result").count(), "one slip of the mouse does not end a game")
    await p.click('button:has-text("Resign")')
    await p.click(".dlg button.red")
    await p.wait_for_selector("#result")
    # a game with a planted blunder: Black walks into the scholar's mate
    g = await v.post("chess", do="new", variant="chess", white="you", black="you")
    for m in ("e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"):
        g = await v.post("chess", do="move", id=g["id"], move=m)
    check(g["result"] == "1-0" and g["reason"] == "checkmate", f"mate ends the game: {g['result']} {g['reason']}")
    await p.click("#drop-game")  # the game that was resigned
    await p.click(".dlg button.red")
    await p.wait_for_selector(f'[data-game="{g["id"]}"]')
    check(await p.locator("[data-game]").count() == 1, "the deleted game is gone from the list")
    await p.click(f'[data-game="{g["id"]}"]')
    await p.wait_for_selector("#board")
    await p.click('[data-ctab="review"]')
    await p.select_option("#review-model", "")
    await p.click("#review-go")
    await p.wait_for_selector('[data-acc="b"]', timeout=40000)
    g = await v.get(f"chess_game?id={g['id']}")
    bad = [g["labels"][i] for i, m in enumerate(g["review"]["engine"]["moves"]) if m and m["label"] == "blunder"]
    check(bad == ["Nf6"], f"the review finds the blunder Nf6: {bad}")
    check("Nf6" in await p.locator("#chess-side").inner_text(), "and shows it")
    await v.shot("chess-review")
    await v.restart()
    p = v.page
    await p.click('[data-nav="chess"]')
    await p.click("[data-game] >> nth=0")
    await p.click('[data-ctab="players"]')
    await p.wait_for_selector('[data-player="you"]')
    check("Games" in await p.locator('[data-player="you"]').inner_text() and (await v.get("chess_players"))[0]["games"] >= 1, "the profile survives a restart")
    await v.home()
    return "mouse moves, drop from hand, resign, mate, blunder Nf6 found, profile kept"


async def test_chess_edges(v):
    """Checks for ever lose in xiangqi, a stopped game is no draw, a game whose opponent was thinking when VOSA closed goes on, and Ataxx is played on the board."""
    from chessfree import check_end_rules
    m = "a2a10 d10d9 a10a9 d9d10 a9a10 d10d9 a10a9 d9d10 a9a10".split()
    end = check_end_rules({"variant": "xiangqi", "start_fen": "3k5/9/9/9/9/9/9/9/R8/4K4 w - - 0 1"}, m)
    check(end and end[0] == "0-1", f"White gives check for ever and loses: {end}")
    end = check_end_rules({"variant": "chess", "start_fen": "7k/8/8/8/8/8/8/R3K3 w - - 0 1"}, "a1a8 h8h7 a8a7 h7h8 a7a8 h8h7 a8a7 h7h8 a7a8".split())
    check(end and end[0] == "1/2-1/2", f"in chess the same is a draw: {end}")
    was = next((x["draws"] for x in await v.get("chess_players") if x["id"] == "you"), 0)
    g = await v.post("chess", do="new", variant="chess", white="you", black="you")
    await v.post("chess", do="stop", id=g["id"])
    check(next(x["draws"] for x in await v.get("chess_players") if x["id"] == "you") == was, "a stopped game is counted as a draw")
    g = await v.post("chess", do="new", variant="chess", white="you", black="engine:easy")
    await v.stop()
    import sqlite3
    from harness import DATA
    db = sqlite3.connect(next(DATA.glob("*.db")))
    with db:
        db.execute("update chess set moves='e2e4', meta='[{}]' where id=?", (g["id"],))
    db.close()
    await v.start(fresh=False)
    a = await v.post("chess", do="new", variant="ataxx", white="you", black="you")
    p = v.page
    await p.click('[data-nav="chess"]')
    await p.click(f'[data-game="{g["id"]}"]')
    await v.until("() => document.querySelectorAll('#moves .mv').length === 2", None, 15)
    await p.click("#all-games")
    await p.click(f'[data-game="{a["id"]}"]')
    await p.click(f'[data-sq="{next(x["uci"] for x in a["legal"] if "@" in x["uci"])[2:]}"]')
    await v.until("() => document.querySelectorAll('#moves .mv').length === 1", None, 10)
    await v.home()
    return "checks for ever lose, a stopped game is no draw, the engine moves after a restart, Ataxx by a click"


async def test_chess_models(v):
    """Real models: one plays a full game against another to the end, then the everyday model explains it."""
    p = v.page
    g = await v.post("chess", do="new", variant="kingofthehill", white=FAST, black=FAST, max_plies=200)
    t0 = time.time()
    seen = 0
    while g["status"] == "active":
        check(time.time() - t0 < 1500, f"no end after {len(g['moves'])} moves")
        check(not (g["live"] or {}).get("error"), str(g["live"]))
        await asyncio.sleep(2)
        g = await v.get(f"chess_game?id={g['id']}")
        if len(g["moves"]) >= 160 and not seen:
            seen = 1
    check(g["result"] != "*" and g["reason"] not in ("stopped",), f"{g['result']} {g['reason']}")
    from chessfree import sf
    done = []
    for m in g["moves"]:
        check(m in sf.legal_moves("kingofthehill", g["start_fen"], done), f"{m} is not legal")
        done.append(m)
    s = await v.post("chess", do="new", variant="chess", white="you", black="you")
    for m in ("e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"):
        s = await v.post("chess", do="move", id=s["id"], move=m)
    await v.post("chess", do="review", id=s["id"], model=FAST)
    while not (s := await v.get(f"chess_game?id={s['id']}"))["review"]:
        check(not (s["live"] or {}).get("error") and time.time() - t0 < 1700, f"review: {s['live']}")
        await asyncio.sleep(1)
    w = s["review"]["words"]
    check(any("Nf6" in k["move"] for k in w["key_moments"]), f"the words name the blunder: {w['key_moments']}")
    await v.home()
    await p.click('[data-nav="chess"]')
    await p.click(f'[data-game="{s["id"]}"]')
    await p.click('[data-ctab="review"]')
    await p.wait_for_selector("#review-words")
    await v.shot("chess-words")
    await v.home()
    ill = sum(bool(m.get("a")) for m in g["meta"])
    return f"{len(g['moves'])} moves to {g['result']} ({g['reason']}), {ill} random fallbacks; blunder explained"
