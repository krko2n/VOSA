"""Nothing of the user's gets lost: the way a file is stored, documents, whole folders, stopped commands, text typed in the window."""
import asyncio
import os
import time
from pathlib import Path

from harness import OUT, check
from t_c_upgrade import again, folder, scripted


async def review(v, cid, name, do="reject", **more):
    c = next(c for c in await v.get(f"changes?chat={cid}") if c["path"].endswith(name))
    return await v.post("review", id=c["id"], do=do, **more)


async def test_files_stay(v):
    """Edits keep the encoding and the line ends; a document, a picture and the whole folder cannot be written over or deleted by mistake."""
    import openpyxl
    import diffs
    d = folder("stay")
    was = {"utf16.txt": "ahoj světe\r\nline two\r\n".encode("utf-16"), "bom.cs": b"\xef\xbb\xbf" + "class Á {}\r\nint x;\r\n".encode(), "cp1250.txt": "příliš\r\nkůň\r\n".encode("cp1250"),
           "both.txt": b"a\r\nb\nc\r\nd\n", "one.txt": b"a\r\nint x;\r\n", "pic.png": b"\x89PNG\0\0" * 9, "broken.docx": b"no zip", "sub/x.txt": b"x\n", ".git/HEAD": b"ref: refs/heads/main\n"}
    for n, b in was.items():
        (d / n).parent.mkdir(exist_ok=True)
        (d / n).write_bytes(b)
    w = openpyxl.Workbook()
    w.active["A1"] = "x"
    w.save(d / "t.xlsx")
    was["t.xlsx"] = (d / "t.xlsx").read_bytes()
    edit = lambda p, a, b: ("edit_file", {"path": p, "old_text": a, "new_text": b})
    cid = await scripted(v, "go", edit("utf16.txt", "line two", "LINE"), edit("bom.cs", "int x;", "int y;"), edit("cp1250.txt", "kůň", "pes ě"), edit("both.txt", "a\nb\n", "A\nb\n"), edit("one.txt", "int x;", "int x;\nint y;"),
                         edit("t.xlsx", "x", "y"), ("write_file", {"path": "t.xlsx", "content": "hi"}), ("write_file", {"path": "pic.png", "content": "hi"}), ("read_file", {"path": "broken.docx"}),
                         ("delete_file", {"path": "."}), ("delete_file", {"path": str(d)}), ("run_command", {"command": ["ls"]}), ("update_plan", {"steps": "x"}), folder=str(d))
    now = {n: (d / n).read_bytes() for n in was}
    check(now["utf16.txt"] == "ahoj světe\r\nLINE\r\n".encode("utf-16") and now["bom.cs"].startswith(b"\xef\xbb\xbfclass") and now["cp1250.txt"] == "příliš\r\npes ě\r\n".encode("cp1250"), f"encoding: {now}")
    check(now["both.txt"] == b"A\r\nb\nc\r\nd\n" and now["one.txt"] == b"a\r\nint x;\r\nint y;\r\n", f"line ends: {now['both.txt']} {now['one.txt']}")
    check(all(now[n] == was[n] for n in ("t.xlsx", "pic.png", ".git/HEAD", "sub/x.txt")), "a document, a picture or the folder was destroyed")
    check(await v.page.locator(".err").count() == 0, "one odd call ended the whole answer")
    for n in ("utf16.txt", "cp1250.txt"):
        await review(v, cid, n)
        check((d / n).read_bytes() == was[n], f"{n} is not the same after Reject all")
    await again(v, cid, "sheet", ("run_command", {"command": "python -c \"import openpyxl;w=openpyxl.load_workbook('t.xlsx');w.active['A1']='new';w.save('t.xlsx')\""}))
    check((d / "t.xlsx").read_bytes() != was["t.xlsx"], "the sheet did not change")
    await review(v, cid, "t.xlsx")
    check((d / "t.xlsx").read_bytes() == was["t.xlsx"], "Reject all broke the Excel file")
    (d / "one.txt").write_bytes(b"a\r\nint x;\r\nint y;\r\nmine\r\n")
    check("press again" in str(await review(v, cid, "one.txt")) and not (await review(v, cid, "one.txt")).get("error"), "after a change from outside Reject is a dead end")
    (d / "long.txt").write_text("0123456789\n" * 50000)
    save = lambda **f: asyncio.to_thread(v._http, "POST", "edit_file", f)
    r = [await save(path=str(d / n), text="hi") for n in ("long.txt", "t.xlsx")]
    check(all("error" in x for x in r) and (d / "long.txt").stat().st_size >= 550000, f"the window saved a part of a file: {r}")
    check((await save(path=str(d / "both.txt"), text="x", was="old"))["changed"] and (d / "both.txt").read_bytes() == b"A\r\nb\nc\r\nd\n", "the window saved over a newer version")
    check(diffs.reject("a\nb\nc\n", "X\nb", 0) == "a\nb\nc\n" and diffs.reject("".join(f"{i}\n" for i in range(12)), "\n".join(["X", *map(str, range(1, 10))]), 1).endswith("\n9\n10\n11\n"), "rejected lines are glued together")
    return "5 ways to store a text, an Excel file, a picture and the folder survived; Reject brings back the same bytes"


async def test_folder_back(v):
    """A deleted folder is in the review and comes back; going back works in a branch and after going back in the chat only."""
    d = folder("back")
    (d / "src").mkdir()
    (d / "src/a.py").write_text("a = 1\n")
    (d / "src/b.bin").write_bytes(b"\0\1" * 9)
    os.chmod(d / "src/b.bin", 0o400)
    (d / "f.txt").write_text("0\n")
    (d / "big.csv").write_text("1,2,3\n" * 100000)
    cid = await scripted(v, "one", ("delete_file", {"path": "src"}), ("run_command", {"command": "python -c \"open('big.csv','w').write('x')\""}), folder=str(d))
    check(not (d / "src").exists() and [Path(c["path"]).name for c in await v.get(f"changes?chat={cid}") if c["gone"]] == ["a.py"], "the review does not show the deleted folder")
    await again(v, cid, "two", ("write_file", {"path": "f.txt", "content": "1\n"}))
    names = lambda r: sorted(Path(f["path"]).name for f in r["files"])
    b = await v.post("branch", chat=cid, seq=4)
    check(names(await v.get(f"rewind?chat={b['id']}&seq=1")) == ["a.py", "b.bin", "big.csv", "f.txt"], "the branch cannot go back")
    r = await v.post("rewind", chat=cid, seq=3, do="chat")
    check(names(await v.get(f"rewind?chat={r['branch']}&seq=1")) == ["a.py", "b.bin", "big.csv", "f.txt"], "the copy cannot go back")
    await v.post("rewind", chat=cid, seq=1, do="files")
    check((d / "src/a.py").read_text() == "a = 1\n" and (d / "src/b.bin").exists() and (d / "f.txt").read_text() == "0\n" and (d / "big.csv").stat().st_size > 9, "not everything came back")
    return "a folder, a big file and a text came back, also after the chat alone went back"


async def test_build_folder(v):
    """A command that takes a few seconds and changes a folder that is left out of the review, such as build, ends neither the answer nor its next command."""
    d = folder("built")
    cid = await scripted(v, "go", ("run_command", {"command": "python -c \"import os,time;time.sleep(3);os.mkdir('build');open('build/a','w')\""}), ("run_command", {"command": "echo on > after.txt"}), folder=str(d))
    check((d / "build/a").exists() and await v.page.locator(".err").count() == 0 and (d / "after.txt").exists(), "the answer broke off after the command")
    check("also changed `build`" in str((await v.messages())[-1]["blocks"]), "no word about the folder that is not in the review")
    return "the note comes and the work goes on"


async def test_left_running(v):
    """A command that leaves a server behind ends; the server is stopped with the Stop button; what a stopped command wrote is in the review."""
    d = folder("left")
    (d / "srv.py").write_text("import time\nprint('up', flush=True)\ntime.sleep(300)\n")
    (d / "keep.txt").write_text("old")
    (d / "slow.py").write_text("import time\nopen('keep.txt','w').write('new')\nprint('x', flush=True)\ntime.sleep(300)\n")
    t = time.time()
    cid = await scripted(v, "go", ("run_command", {"command": "start /b python srv.py"}), folder=str(d))
    check(time.time() - t < 30, "the command waited for the server it had started")
    check((await v.get(f"tree?chat={cid}"))["running"] == 1, "the server is not counted")
    await v.page.click("#term-stop")
    await v.until("() => document.getElementById('term-stop').hidden", None, 10)
    await again(v, cid, "slow", ("run_command", {"command": "python slow.py"}), wait=False)
    for _ in range(80):
        if (d / "keep.txt").read_text() == "new":
            break
        await asyncio.sleep(.25)
    await v.post("stop", chat=cid)
    await v.done(20)
    check([Path(c["path"]).name for c in await v.get(f"changes?chat={cid}")] == ["keep.txt"], "what the stopped command changed is not in the review")
    check(await v.page.locator(".step.running").count() == 0, "a step still turns after Stop")
    return "the command ended at once, Stop ended the server, the change of the stopped command can be rejected"


async def test_closed_in_the_middle(v):
    """VOSA ends while a question is open: afterwards the chat says so and goes on."""
    d = folder("closed")
    cid = await scripted(v, "hello", folder=str(d))
    await v.post("chat", id=cid, perm="manual")
    await again(v, cid, "go", ("write_file", {"path": "a.txt", "content": "a"}), wait=False)
    await v.ask_red(30)
    await v.restart()
    m = (await v.get(f"messages?chat={cid}"))[-1]
    check([b["type"] for b in m["blocks"]] == ["question", "note"] and m["blocks"][0].get("gone") and "was closed" in m["blocks"][1]["text"], f"the answer shows {m['blocks']}")
    h = (await v.get(f"test_prompt?chat={cid}"))["history"]
    check(h[-2]["role"] == "tool" and "Interrupted" in h[-2]["content"] and h[-1]["role"] == "assistant", f"the model sees {h[-2:]}")
    return "a note instead of a dead question, and the model knows that the step did not finish"


async def test_second_thoughts(v):
    """Reject and going back can be undone, later too and only in the chat they belong to; text typed by the user is named before it goes; big files are not lost without a word."""
    d, d2 = folder("Thoughts"), folder("thoughts2")
    (d / "a.txt").write_bytes(b"1\r\n2\r\n3\r\n")
    (d / "big.bin").write_bytes(b"x" * 21_000_000)
    (d / "data.csv").write_bytes(b"1,2\n" * 1_000_000)
    cid = await scripted(v, "one", ("edit_file", {"path": "a.txt", "old_text": "2", "new_text": "two\nlines"}), ("write_file", {"path": "data.csv", "content": "x"}), folder=str(d).lower())  # typed in small letters
    check((d / "data.csv").stat().st_size == 4_000_000, "a big file was written over, and it was in no review")
    await again(v, cid, "two", ("run_command", {"command": "python -c \"open('a.txt','ab').write(b'4')\""}))
    rows = await v.get(f"changes?chat={cid}")
    check(len(rows) == 1 and (d / "a.txt").read_bytes() == b"1\r\ntwo\r\nlines\r\n3\r\n4", f"one file has {len(rows)} rows in the review: {[r['path'] for r in rows]}")
    p = str(d / "a.txt")
    r = await v.post("review", id=rows[0]["id"], do="reject")
    check(not r.get("error") and (d / "a.txt").read_bytes() == b"1\r\n2\r\n3\r\n", f"Reject all: {r}")
    await v.post("rewind", chat=cid, do="undo", kind="reject")
    check((d / "a.txt").read_bytes().endswith(b"3\r\n4") and len(await v.get(f"changes?chat={cid}")) == 1, "Reject was not undone")
    now = (await v.get("file?path=" + p.replace("\\", "%5C").replace(" ", "%20")))["text"]
    await asyncio.to_thread(v._http, "POST", "edit_file", {"path": p, "text": now + "\nmine", "was": now})
    f = (await v.get(f"rewind?chat={cid}&seq=1"))["files"]
    check([(Path(x["path"]).name, x["hand"]) for x in f] == [("a.txt", True)], f"the text typed by the user is not named: {f}")
    mine = (d / "a.txt").read_bytes()
    other = await scripted(v, "one", ("write_file", {"path": "b.txt", "content": "b"}), folder=str(d2))
    await v.post("rewind", chat=cid, seq=1, do="files")
    check((d / "a.txt").read_bytes() == b"1\r\n2\r\n3\r\n", "going back did not bring the first bytes")
    await v.post("rewind", chat=other, seq=1, do="files")
    await v.restart()
    await v.home("code")
    await v.page.click(f'[data-chat="{cid}"]')
    await v.page.click('.ptab[data-tab="changes"] button')
    await v.page.click("#undo-back .btn")
    await v.until("() => !document.getElementById('undo-back')", None, 10)
    check((d / "a.txt").read_bytes() == mine and not (d2 / "b.txt").exists() and len(await v.get(f"changes?chat={cid}")) == 1, "Undo was wrong, or it changed the files of another chat")
    await v.post("chat", id=cid, perm="accept")
    await again(v, cid, "three", ("delete_file", {"path": "big.bin"}), wait=False)
    q = await v.ask_red(30)
    check(q and "too big to be kept" in await v.page.locator(f'[data-q="{q}"]').inner_text() and (d / "big.bin").exists(), "a file that cannot come back was deleted without a question")
    await v.answer(q, "deny")
    await v.done(30)
    if os.path.exists(str(d / "A.TXT")):  # Windows: one file, whatever letters its name is written with
        await v.post("chat", id=cid, perm="yolo")
        n = (await v.get(f"messages?chat={cid}"))[-1]["seq"] + 1
        await again(v, cid, "four", ("run_command", {"command": "ren data.csv DATA.csv"}))
        await v.post("rewind", chat=cid, seq=n, do="files")
        check((d / "data.csv").stat().st_size == 4_000_000, "after a new name in capitals, going back deleted the file")
    return "Reject and going back were undone, after a restart too; a big file is asked for; typed text is named"


async def test_as_written(v):
    """What a command holds arrives as it was written, also two backslashes; the words of the Windows command line do what they say."""
    d = folder("as-written")
    cid = await scripted(v, "go", ("run_command", {"command": "cat > a.txt <<'EOF'\nC:\\\\x \\d \"q\" '\nEOF\nprintf '%s' 'a\\\\b' > b.txt; mkdir -p old/deep"}),
                         ("run_command", {"command": "rmdir /s /q old"}), ("run_command", {"command": "set MODE=quick&& node -e \"require('fs').writeFileSync('c.txt', process.env.MODE)\""}),
                         ("run_command", {"command": "timeout /t 1 /nobreak >nul && echo x > d.txt"}), folder=str(d))
    got = {p.name: p.read_text("utf8") for p in d.glob("*.txt")}
    check(got.get("a.txt") == "C:\\\\x \\d \"q\" '\n" and got.get("b.txt") == "a\\\\b", f"the texts came out as {got}")
    check(not (d / "old").exists() and got.get("c.txt") == "quick" and "d.txt" in got, f"rmdir /s, set and timeout /t: {got}, {(await v.get(f'messages?chat={cid}'))[-1]['blocks']}")
    import guard
    long = "".join(f'line {i} "q" \\\\ \u017e\n' for i in range(2500))  # more than Windows takes for one call
    (d / "code.py").write_bytes(b"def f():\n    return 1\x0c\nfoo.bar\n")
    cid = await scripted(v, "go", ("run_command", {"command": "cat > long.txt <<'EOF'\n" + long + "EOF\npython3 -c 'open('\\''p.txt'\\'', '\\''w'\\'').write('\\''a\\nb'\\'')'"}),
                         ("run_command", {"command": "sed -n 2p code.py"}), ("run_command", {"command": "grep -n foo\\.bar code.py"}), ("read_file", {"path": "code.py", "start": 3}), folder=str(d))
    check((d / "long.txt").read_text("utf8") == long, "a long text after <<EOF did not arrive")
    check((d / "p.txt").exists() and (d / "p.txt").read_text() == "a\nb", "python3 after a text, or '\\'' with a backslash behind it")
    said = [b.get("detail") or "" for b in (await v.get(f"messages?chat={cid}"))[-1]["blocks"] if b.get("kind") == "command"]
    check("\n    return 1" in "\n" + said[1] and "3:foo.bar" in said[2], f"the output lost its first spaces, or grep foo\\.bar found nothing: {said[1:]}")
    (d / "cen\u00edk.csv").write_text("x", "utf8")
    cid = await scripted(v, "go", ("run_command", {"command": "git init -q"}), ("run_command", {"command": "git status --short"}), folder=str(d))
    said = [b.get("detail") or "" for b in (await v.get(f"messages?chat={cid}"))[-1]["blocks"] if b.get("kind") == "command"]
    check("cen\u00edk.csv" in said[1], f"git hides the name of a file: {said[1]}")
    import readers
    check(readers.lines("a\x0cb\u2028c\r\nd\n") == ["a\x0cb\u2028c", "d"], "lines are counted as an editor does")
    check(guard.shell_for('type a.txt\npython -c "\nprint(1)\n"') == "bash", "cmd would run only the first of these lines")
    return "backslashes, long texts, python3, rmdir /s, set NAME= and timeout /t"


async def test_killed_in_a_command(v):
    """VOSA is killed while a command runs: what it had changed is in the review and goes back. Stop also ends a command outside the sandbox."""
    d = folder("killed")
    (d / "keep.txt").write_bytes(b"old\r\n")
    (d / "gone.bin").write_bytes(b"\0\1\2")
    (d / "slow.py").write_text("import os, time\nopen('keep.txt', 'w').write('new')\nos.remove('gone.bin')\nopen('made.txt', 'w').write('m')\nprint('x', flush=True)\ntime.sleep(300)\n")

    async def until(f, s=30):
        for _ in range(s * 4):
            if f():
                return
            await asyncio.sleep(.25)
        raise AssertionError("nothing happened")
    cid = await scripted(v, "go", ("run_command", {"command": "python slow.py"}), wait=False, folder=str(d))
    await until((d / "made.txt").exists)
    await v.restart()  # ends it like the task manager does
    for _ in range(40):
        if rows := await v.get(f"changes?chat={cid}"):
            break
        await asyncio.sleep(.25)
    check(sorted(Path(r["path"]).name for r in rows) == ["keep.txt", "made.txt"], f"the review shows {[r['path'] for r in rows]}")
    await v.post("rewind", chat=cid, seq=1, do="files")
    check((d / "keep.txt").read_bytes() == b"old\r\n" and (d / "gone.bin").read_bytes() == b"\0\1\2" and not (d / "made.txt").exists(), "not everything came back")
    (d / "tick.py").write_text("import time\nwhile True:\n    open('tick.txt', 'w').write(str(time.time()))\n    time.sleep(.2)\n")
    cid = await scripted(v, "go", ("run_command", {"command": f"python tick.py {os.environ.get('SystemDrive', 'C:')}/x"}), wait=False, folder=str(d))
    await v.answer(await v.ask_red(30), "once")
    await until((d / "tick.txt").exists)
    await v.post("stop", chat=cid)
    await v.done(20)
    await asyncio.sleep(2)
    was = (d / "tick.txt").read_text()
    await asyncio.sleep(2)
    check((d / "tick.txt").read_text() == was, "a command that was allowed outside the sandbox went on after Stop")
    check([Path(c["path"]).name for c in await v.get(f"changes?chat={cid}")] == ["tick.txt"], "what it changed is not in the review")
    return "the change of the killed command went back; Stop ended a command outside the sandbox"


async def test_damaged_journal(v):
    """A damaged list of files from before a command is thrown away, and the next command has a new one; of two spellings of one name the oldest bytes count."""
    import db
    import journal
    import rewind
    from types import SimpleNamespace as N
    d = folder("journal")
    (d / "j.db").write_bytes(b"SQLite format 3\0" + b"\7" * 9000)
    j = journal.Journal(d / "j.db")
    check(j.left() is None, "it read something out of a damaged file")
    j.clear()
    j.begin("c", "m", d, {"a": (1, 2)}, {"a": b"xy"})
    j.c.close()
    check(journal.Journal(d / "j.db").left()[5] == {"a": b"xy"}, "there is no new one after a damaged one")
    x = db.DB(str(d / "t.db"))
    r, c = rewind.Rewind(N(db=x)), x.new_chat()["id"]
    for name, b in (("readme.md", b"first"), ("README.md", b"second")):
        r.snap(c, x.add_message(c, "assistant"), str(d / name), b)
    check([b[0] for b in r.back(c, 1).values()] == [b"first"], "a file whose name got capitals goes back to the wrong bytes")
    x.c.close()
    return "a new list after a damaged one; one file, whatever letters its name has"


async def test_other_letter(v):
    """The SSD has another drive letter on the next PC: chats, reviews and going back find the files again; other disks keep their letters."""
    import json
    import db
    import letter
    d = folder("letter")
    x, here = db.DB(str(d / "t.db")), str(d)
    for t in ("snaps(path, k)", "undos(path, rows)", "byhand(path)", "waiting(files, flow)", "films(data)"):
        x.c.execute("create table " + t)
    new, old = here[:2].upper(), "Q:"
    away = old + here[2:]
    c = x.new_chat(folder=away)
    elsewhere = x.new_chat(folder="R:\\x")
    x.add_message(c["id"], "user", "", [{"type": "file", "path": away + "\\p.png", "text": "see " + away}])
    x.x("insert into snaps values(?,1)", away + "\\sub\\gone.txt")
    x.x("insert into undos values(?,?)", away + "\\u.txt", json.dumps([{"path": away + "\\u.txt", "before": away}]))
    x.set("drafts", [{"path": away + "\\d.txt", "text": away, "was": ""}])
    x.set("drive", old)
    check(letter.follow(x, new) and not letter.follow(x, new), "it did not see the new letter, or saw it twice")
    b = x.messages(c["id"])[0]["blocks"][0]
    check(x.chat(c["id"])["folder"].lower() == here.lower() and x.chat(elsewhere["id"])["folder"] == "R:\\x" and b["path"][:2] == new and b["text"] == "see " + away, f"{x.chat(c['id'])['folder']} {b}")
    check(x.one("select path from snaps")["path"] == new + away[2:] + "\\sub\\gone.txt" and json.loads(x.one("select value from settings where key='drive'")["value"]) == new, "the files for going back stayed behind")
    u, w = json.loads(x.one("select rows from undos")["rows"])[0], x.get("drafts")[0]
    check([u["path"][:2], u["before"][:2], w["path"][:2], w["text"][:2]] == [new, old, new, old], f"Undo or the text that is not saved stayed behind: {u} {w}")
    top = here[:3] + Path(here).parts[1]  # a folder at the top of another disk, which the next PC has too
    check(letter.mover(new, "Q:")[0](top) == top and letter.mover("Q:", new)[0]("Q:" + top[2:]) == top, "a folder that is still there got another letter")
    x.c.close()
    return "chat, picture and old files were found under the new letter"


async def test_links_and_names(v):
    """Deleting a link never touches what it leads to, also inside a deleted folder; a file may be called $path.tsx."""
    import _winapi
    d, t = folder("links"), folder("links-target")
    (t / "keep.txt").write_text("k")
    (d / "f").mkdir()
    (d / "f/own.txt").write_text("own")
    for x in ("j", "f/j"):
        _winapi.CreateJunction(str(t), str(d / x))
    cid = await scripted(v, "go", ("write_file", {"path": "$path.tsx", "content": "a"}), ("edit_file", {"path": "$path.tsx", "old_text": "a", "new_text": "b"}), ("delete_file", {"path": "f"}), folder=str(d))
    await v.post("chat", id=cid, perm="accept")
    await again(v, cid, "the link", ("delete_file", {"path": "j"}), wait=False)
    q = await v.ask_red(30)
    check("only a link" in await v.page.locator(f'[data-q="{q}"]').inner_text(), "nothing says that it is a link")
    await v.answer(q, "once")
    await v.done(30)
    check(sorted(os.listdir(d)) == ["$path.tsx"] and (d / "$path.tsx").read_text() == "b", f"in the folder: {os.listdir(d)}")
    check((t / "keep.txt").read_text() == "k", "what the link led to was deleted")
    check(sorted(Path(f["path"]).name for f in (await v.get(f"rewind?chat={cid}&seq=1"))["files"]) == ["$path.tsx", "own.txt"], "files behind the link count as deleted")
    return "the links are gone, the files behind them are there"


async def test_back_again(v):
    """Going back a second time keeps the Undo; after Undo the chat can go back further; a file held by another program stops nothing; text saved during a command is named."""
    import ctypes
    d = folder("again")
    (d / "a.txt").write_text("0\n")
    (d / "held.txt").write_text("0\n")
    w = lambda n, t: ("write_file", {"path": n, "content": t})
    cid = await scripted(v, "one", w("a.txt", "1\n"), folder=str(d))
    await again(v, cid, "two", w("a.txt", "2\n"), w("z.txt", "z\n"))
    back = lambda do, seq=3: v.post("rewind", chat=cid, seq=seq, do=do)
    await back("files")
    await back("files")
    check((await v.get(f"rewind?chat={cid}"))["files"] == 2, "going back again to the same place took the Undo away")
    await v.post("rewind", chat=cid, do="undo")
    await back("files", 1)
    await back("files")
    check((d / "a.txt").read_text() == "1\n", "after going back too far, going to a later message does not bring the files of that moment")
    await v.post("rewind", chat=cid, do="undo")
    await again(v, cid, "again", w("a.txt", "2\n"), w("z.txt", "z\n"))
    await back("both", 5)
    await v.post("rewind", chat=cid, do="undo")
    check((d / "a.txt").read_text() == "2\n" and (d / "z.txt").exists(), "Undo did not bring the files")
    await back("files", 1)
    check((d / "a.txt").read_text() == "0\n" and not (d / "z.txt").exists(), "a file of the answer that is gone could not go back")
    await v.home("code")
    await v.page.click(f'[data-chat="{cid}"]')
    (d / "slow.py").write_text("import time\nprint('x', flush=True)\ntime.sleep(4)\n")
    n = (await v.get(f"messages?chat={cid}"))[-1]["seq"] + 1
    await again(v, cid, "three", w("held.txt", "1\n"), ("run_command", {"command": "python slow.py"}), wait=False)
    for _ in range(80):
        if "x" in str((await v.get(f"messages?chat={cid}"))[-1]["blocks"]) and (d / "held.txt").read_text() == "1\n":
            break
        await asyncio.sleep(.25)
    await asyncio.sleep(1.5)
    await asyncio.to_thread(v._http, "POST", "edit_file", {"path": str(d / "a.txt"), "text": "mine\n", "was": "0\n"})
    await v.done(30)
    k = ctypes.WinDLL("kernel32")
    k.CreateFileW.restype, k.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    h = k.CreateFileW(str(d / "held.txt"), 0xC0000000, 0, None, 3, 0, None)
    try:
        f = {Path(x["path"]).name: (x["do"], x["hand"]) for x in (await v.get(f"rewind?chat={cid}&seq={n}"))["files"]}
        r = await back("files", n)
    finally:
        k.CloseHandle(h)
    check(f == {"a.txt": ("restore", True), "held.txt": ("held", False)}, f"going back says {f}")
    check([Path(p).name for p in r["failed"]] == ["held.txt"] and (d / "a.txt").read_text() == "0\n", f"one held file stopped the others: {r}")
    return "Undo stayed, the chat went back further, the held file was named"


async def test_unsaved_text(v):
    """Text typed in the file pane and not saved is there again after VOSA was closed."""
    d = folder("unsaved")
    (d / "a.txt").write_text("old\n")
    cid = await scripted(v, "hello", folder=str(d))
    openit = lambda: v.page.click('#tree button:has-text("a.txt")')
    await openit()
    await v.page.fill("#canvas", "typed \u0159\n")
    await asyncio.sleep(1)
    await v.restart()
    await v.home("code")
    await v.page.click(f'[data-chat="{cid}"]')
    await v.page.wait_for_selector("#tree")
    check("not saved" in await v.page.locator("#tree").inner_text(), "nothing says that a text is not saved")
    await openit()
    await v.page.wait_for_selector("#canvas")
    check(await v.page.input_value("#canvas") == "typed \u0159\n" and (d / "a.txt").read_text() == "old\n", "the typed text is gone")
    await v.page.click('button:text-is("Save")')
    for _ in range(40):
        if not (await v.get("state"))["drafts"]:
            break
        await asyncio.sleep(.25)
    check((d / "a.txt").read_text("utf8") == "typed \u0159\n" and not (await v.get("state"))["drafts"], "after Save it still counts as not saved")
    return "the text was there after a restart, and Save ended it"


async def test_many_files(v):
    """A command that unpacks a lot must not freeze the window: 100 files are drawn, Keep all keeps all. What changes in dist is said once."""
    d = folder("many")
    (d / "dist").mkdir()
    (d / "mk.py").write_text("import os\nos.makedirs('new')\nfor i in range(400):\n    open(f'new/{i}.txt', 'w').write('x\\n')\nopen('dist/a.js', 'w').write('1')\nopen('mk.py', 'a').write('#')\n")
    cid = await scripted(v, "go", ("run_command", {"command": "python mk.py"}), ("run_command", {"command": "echo 2> dist/b.js"}), folder=str(d))
    notes = [b["text"] for b in (await v.get(f"messages?chat={cid}"))[-1]["blocks"] if b["type"] == "note"]
    check(len(notes) == 1 and "`dist`" in notes[0], f"about dist it says {notes}")
    rows = await v.get(f"changes?chat={cid}")
    check(len(rows) == 401 and rows[0]["path"].endswith("mk.py") and sum(bool(r["hunks"]) for r in rows) == 100, "not what was there before comes first, or too many lines are sent")
    await v.page.click('.ptab[data-tab="changes"] button')
    await v.page.wait_for_selector("#more-files")
    check(await v.page.locator(".dfile").count() == 100, "the window draws all of them")
    await v.page.click('button:has-text("Keep all")')
    await v.until("() => !document.querySelector('.dfile')", None, 15)
    check(not await v.get(f"changes?chat={cid}"), "Keep all left some")
    return "401 changed files, 100 drawn, all kept at once"
