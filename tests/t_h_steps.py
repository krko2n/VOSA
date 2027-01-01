"""What VOSA does between two steps of a job in Code: quicker, and still right. No model needed."""
import asyncio
import os
import random
import time

from harness import OUT, check


async def test_diff_pieces(v):
    """Comparisons of long and repetitive files are quick, and what they show is true: with every piece rejected, the old file is back."""
    import diffs
    R = random.Random(7)
    for n in range(300):
        k = R.choice([1, 3, 30, 1000])
        a = [f"l{R.randrange(k)}" for _ in range(R.choice([0, 1, 5, 40, 400]))]
        b = a[:]
        for _ in range(R.randrange(8)):
            i = R.randrange(len(b) + 1)
            b[i:i + R.randrange(3)] = [f"l{R.randrange(k)}" for _ in range(R.randrange(3))]
        old, new = "".join(x + "\n" for x in a), "".join(x + "\n" for x in b)
        add, rem = diffs.counts(old, new)
        seen = diffs.hunks(old, new)  # after the counts, as the review asks for them
        diffs._seen.clear()
        check(seen == diffs.hunks(old, new), f"{n}: counted before, a change shows other lines around it")
        check(len(a) + add - rem == len(b), f"{n}: +{add} -{rem} for {len(a)} and {len(b)} lines")
        for _ in range(60):
            left = diffs.hunks(old, new)
            if not left:
                break
            new = diffs.reject(old, new, left[-1]["id"])
        check(new == old, f"{n}: not the old file after all pieces were rejected")
    t0 = time.time()
    same = "const a = 1;\n" * 3000
    check(diffs.counts(same, "let b;\n" + same) == (1, 0), "one line before 3,000 equal ones")
    diffs.counts(same, "const a = 1;\nlet b;\n" * 1500)
    many = ["value = 1\n"] * 60_000
    check(diffs.counts("".join(many), "".join("value = 2\n" if i % 100 == 50 else x for i, x in enumerate(many))) == (600, 600), "600 changed lines among 60,000 equal ones")
    code = "".join(f"def f{i}(a):\n    if a:\n        return {i}\n\n" for i in range(1500))
    diffs.counts(code, "".join("  " + x for x in code.splitlines(True)))
    check(time.time() - t0 < 3, f"long files took {time.time() - t0:.1f} s")
    return f"300 comparisons are true, four long ones took {(time.time() - t0) * 1000:.0f} ms"


async def test_search_sees(v):
    """Search keeps files in memory and still sees every change, also one of the same size a moment later."""
    import agent
    d = OUT / "sees"
    (d / "sub").mkdir(parents=True, exist_ok=True)
    look = lambda w: agent.Agent._search_files(None, str(d), {"text": w}, str(d))
    for name, text in (("a.txt", "Alpha one\n"), ("sub/b.txt", "alpha two\n\u017dLU\u0164\u00dd\n"), (".env", "alpha\n")):
        (d / name).write_text(text, "utf8")
        os.utime(d / name, (time.time() - 999,) * 2)
    for _ in range(2):
        check(look("alpha").splitlines() == ["a.txt:1: Alpha one", os.path.join("sub", "b.txt") + ":1: alpha two"], look("alpha"))
    check("LU" in look("\u017elu\u0165\u00fd"), "letters outside of English, small and big")
    for word in ("gamma", "delta", "sigma"):
        (d / "a.txt").write_text(f"{word} one\n", "utf8")
        check(look(word).startswith("a.txt:1") and "a.txt" not in look("alpha"), f"the change to {word} was not seen")
    (d / "a.txt").unlink()
    check(look("sigma") == "No matches.", "a deleted file is still found")
    return "changes, deleted files and other letters are seen; secrets are left out"


async def test_other_file_same_time(v):
    """A file replaced by another one with the same size and time, as unpacking does it: search sees it, and going back brings back the right bytes."""
    import folders
    d = OUT / "sametime"
    d.mkdir(parents=True, exist_ok=True)
    for name, text in (("a.txt", "one"), ("b", "two")):
        (d / name).write_text(text, "utf8")
        os.utime(d / name, (1_500_000_000,) * 2)
    p = str(d / "a.txt")
    look = lambda: folders.contents(str(d), {p: folders.signs([p])[0]})[p]
    check(look() == b"one", "the first file")
    os.replace(d / "b", d / "a.txt")
    check(look() == b"two", "the old bytes were taken from memory")
    return "the new file was read"


async def test_case_rename(v):
    """A command that only changes a.txt to A.txt: on Windows both are the same file, and going back must not lose it."""
    d = OUT / "letters"
    d.mkdir(parents=True, exist_ok=True)
    for i in range(6):
        for f in d.iterdir():
            f.unlink()
        (d / "name.txt").write_text("one\n", "utf8")
        c = (await v.post("chat", mode="code", folder=str(d), perm="yolo"))["id"]
        await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {"command": "python -c \"import os; os.rename('name.txt','x'); os.rename('x','NAME.txt')\""}}])
        await v.post("send", chat=c, text="go")
        for _ in range(300):
            await asyncio.sleep(0.1)
            if (await v.get(f"chat?id={c}"))["state"] == "done":
                break
        check(os.listdir(d) == ["NAME.txt"], f"after the command: {os.listdir(d)}")
        await v.post("rewind", chat=c, seq=1, do="files")
        check([x.lower() for x in os.listdir(d)] == ["name.txt"] and (d / "name.txt").read_text("utf8") == "one\n", f"{i}: after going back: {os.listdir(d)}")
    return "six times the file was still there"


async def test_case_undo(v):
    """Going back over name.txt that was deleted and written again as NAME.txt, and then Undo: on Windows both are the same file."""
    d = OUT / "letters-undo"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.iterdir():
        f.unlink()
    (d / "name.txt").write_text("one\n", "utf8")
    c = (await v.post("chat", mode="code", folder=str(d), perm="yolo"))["id"]
    await v.post("test_script", chat=c, calls=[{"name": "delete_file", "arguments": {"path": "name.txt"}}], then=[[{"name": "write_file", "arguments": {"path": "NAME.txt", "content": "two\n"}}]])
    await v.post("send", chat=c, text="go")
    for _ in range(300):
        await asyncio.sleep(0.1)
        if (await v.get(f"chat?id={c}"))["state"] == "done":
            break
    look = lambda: [(x.lower(), (d / x).read_text("utf8")) for x in os.listdir(d)]
    check(look() == [("name.txt", "two\n")], f"after the answer: {look()}")
    await v.post("rewind", chat=c, seq=1, do="files")
    check(look() == [("name.txt", "one\n")], f"after going back: {look()}")
    r = await v.post("rewind", chat=c, do="undo")
    check(look() == [("name.txt", "two\n")], f"after Undo: {look()}, {r}")
    return "there and back"


async def test_stop_command(v):
    """Stop in the middle of a command: the files it had written by then can be taken back."""
    d = OUT / "halfway"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.txt").write_text("one\n", "utf8")
    c = (await v.post("chat", mode="code", folder=str(d), perm="yolo"))["id"]
    await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {"command": "python -c \"open('a.txt','w').write('two'); open('b.txt','w').write('new'); import time; time.sleep(30)\""}}])
    await v.post("send", chat=c, text="go")
    for _ in range(300):
        await asyncio.sleep(0.1)
        if (d / "b.txt").exists():
            break
    await asyncio.sleep(0.3)
    await v.post("stop", chat=c)
    for _ in range(200):
        if (await v.get(f"chat?id={c}"))["state"] == "done":
            break
        await asyncio.sleep(0.1)
    got = sorted(os.path.basename(x["path"]) for x in await v.get(f"changes?chat={c}"))
    check(got == ["a.txt", "b.txt"], f"in the review: {got}")
    await v.post("rewind", chat=c, seq=1, do="files")
    check((d / "a.txt").read_text("utf8") == "one\n" and not (d / "b.txt").exists(), "the files were not taken back")
    await v.post("test_script", chat=c, calls=[{"name": "run_command", "arguments": {"command": "python -c \"[open(f'n{i}.txt','w').write('new') for i in range(900)]; open('c.txt','w').write('new'); import time; time.sleep(30)\""}}])
    await v.post("send", chat=c, text="go")
    for _ in range(300):
        await asyncio.sleep(0.1)
        if (d / "c.txt").exists():
            break
    await asyncio.sleep(0.3)
    await v.post("delete_chat", id=c)
    await asyncio.sleep(1)
    check(await v.get(f"changes?chat={c}") == [], "something of the deleted chat stays")
    return "both files are in the review and were taken back; a chat deleted in the middle leaves nothing"


async def test_quiet_engine(v):
    """The engine closes a connection that was quiet for a while. A request at that very moment must not fail: VOSA took the model for dead then and loaded it again."""
    import aiohttp
    import models
    idle = 0.2

    async def engine(r, w):
        try:
            while True:
                head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), idle)
                await r.readexactly(next((int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.lower().startswith(b"content-length")), 0))
                w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                await w.drain()
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass
        w.close()
    server = await asyncio.start_server(engine, "127.0.0.1", 0)
    url, m, bad = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/", type("Engine", (), {"http": None})(), 0
    try:
        for i in range(120):
            for wait in (idle - 0.008 + 0.016 * (i % 40) / 40, 0):
                try:
                    async with (await models.Manager.session(m)).post(url, data=b"x") as r:
                        await r.read()
                except aiohttp.ClientError:
                    bad += 1
                await asyncio.sleep(wait)
    finally:
        await m.http.close()
        server.close()
    check(not bad, f"{bad} of 240 requests broke")
    return "240 requests around the moment when the engine closes a quiet connection, none broke"
