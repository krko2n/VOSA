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
