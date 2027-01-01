"""Runs VOSA's self-tests on the real window with real models. Each test is an async function test_<name>(v)."""
import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AI = ROOT.parent
sys.path.insert(0, str(ROOT / "server"))
SLOT = int(os.environ.get("VOSA_TEST_SLOT") or 0)  # runs side by side need their own ports, data and output; only slot 0 may load models
PORT, CDP = 11750 + 2 * SLOT, 11751 + 2 * SLOT
PATIENCE = float(os.environ.get("VOSA_TEST_PATIENCE") or 1)  # a real model on a PC without a graphics card writes a few words a second: how many times longer the tests wait for it
DATA = ROOT / "temp" / f"test-data{SLOT or ''}"
OUT = AI / "Output" / f"_vosa-tests{SLOT or ''}"


def wipe(d):
    """Git marks its own files read-only, and a plain delete leaves those behind."""
    def again(f, path, _):
        try:
            os.chmod(path, 0o600)
            f(path)
        except OSError:
            pass
    shutil.rmtree(d, onexc=again)


SHOTS = ROOT / "logs" / "shots"


class Vosa:
    """The running app, seen from outside: the window through Playwright, the server through its own API."""

    def __init__(self, **env):
        self.env, self.errors, self.proc = env, [], None

    async def start(self, fresh=True):
        from playwright.async_api import async_playwright
        if fresh:
            wipe(DATA)
            wipe(OUT)
        DATA.mkdir(parents=True, exist_ok=True)
        self.token, self.port = secrets.token_urlsafe(32), PORT
        env = {**os.environ, "VOSA_TEST": "1", "VOSA_CDP": str(CDP), "VOSA_PORT": str(PORT), "VOSA_TOKEN": self.token, "VOSA_DATA": str(DATA),
               "VOSA_OUTPUT": str(OUT), "VOSA_HEAR_PORT": str(11770 + SLOT), "VOSA_WEBDATA": str(ROOT / "temp" / f"test-webview{SLOT or ''}"), **self.env}
        self.proc = subprocess.Popen([str(ROOT / (os.environ.get("VOSA_EXE") or "VOSA.exe"))], env=env, cwd=str(ROOT))
        from models import adopt
        adopt(self.proc)  # the window ends with the test run, even when the run is cut off
        self.pw = await async_playwright().start()
        t0 = time.time()
        while True:
            try:
                self.browser = await self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP}")
                self.page = self.browser.contexts[0].pages[0]
                await self.page.wait_for_selector(".composer textarea", timeout=4000)
                break
            except Exception:
                if time.time() - t0 > 60 or self.proc.poll() is not None:
                    seen = ""
                    try:
                        seen = f"It shows {self.page.url}: " + (await self.page.evaluate("document.documentElement.outerHTML.slice(0, 600)"))
                    except Exception as e:
                        seen = f"no page: {e}"[:300]
                    import psutil
                    seen += " Port: " + str([(psutil.Process(c.pid).name(), c.pid, psutil.Process(c.pid).ppid(), self.proc.pid, c.laddr.ip) for c in psutil.net_connections("tcp") if c.status == "LISTEN" and c.laddr.port == PORT and c.pid])
                    try:
                        await self.page.goto(f"http://localhost:{PORT}/", timeout=5000)
                        seen += " By hand: " + (await self.page.evaluate("document.body.innerText.slice(0, 200)"))
                    except Exception as e:
                        seen += f" By hand: {e}"[:300]
                    await self.stop()
                    raise RuntimeError(f"The window did not open (exit code {self.proc.returncode}). {seen}\n" + (ROOT / "logs/app/server.log").read_text("utf8", "replace")[-1500:])
                await asyncio.sleep(0.5)
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        return self

    async def stop(self):
        for close in (lambda: self.browser.close(), lambda: self.pw.stop()):
            try:
                await close()
            except Exception:
                pass
        if self.proc:
            import psutil
            try:
                tree = psutil.Process(self.proc.pid).children(recursive=True)
            except psutil.Error:
                tree = []
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(20)
            _, late = await asyncio.to_thread(psutil.wait_procs, tree, 10)  # the next window uses the same profile and ports
            for p in late:
                try:
                    p.kill()
                except psutil.Error:
                    pass
        await asyncio.sleep(1)

    async def restart(self):
        await self.stop()
        return await self.start(fresh=False)

    def _http(self, method, path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/{path}", method=method, headers={"X-Vosa": self.token},
                                   data=None if body is None else json.dumps(body).encode())
        try:
            return json.loads(urllib.request.urlopen(r, timeout=1800).read())
        except urllib.error.HTTPError as e:
            return {"error": e.read().decode("utf8", "replace")}

    async def get(self, path):
        return await asyncio.to_thread(self._http, "GET", path)

    async def post(self, path, **body):
        return await asyncio.to_thread(self._http, "POST", path, body)

    # ---------- what the user does ----------
    async def shot(self, name):
        SHOTS.mkdir(parents=True, exist_ok=True)
        await self.page.screenshot(path=str(SHOTS / f"{name}.png"))

    async def home(self, mode="chat"):
        if await self.page.locator("#back").count():  # the settings have their own sidebar
            await self.page.click("#back")
        await self.page.click(f'#mode button[data-mode="{mode}"]')
        await self.page.click("#new")

    async def pick(self, model=None, perm=None, thinking=None):
        if model:
            await self.page.click("#pick-model")
            await self.page.click(f'.pop .opt:has-text("{model}") >> nth=0')
        if thinking:
            await self.page.click("#pick-model")
            await self.page.click(f'.pop .seg button:has-text("{thinking}")')
        if perm:
            await self.page.click("#pick-perm")
            await self.page.click(f'.pop .opt:has-text("{perm}") >> nth=0')

    async def say(self, text):
        n = await self.page.locator(".turn").count()
        await self.page.fill(".composer textarea", text)
        await self.page.click("#send")
        await self.until("n => document.querySelectorAll('.turn').length > n", n, 20)  # a short turn can be over already

    async def answer(self, qid, value):
        """Click an answer and wait until the window shows it as answered."""
        await self.page.click(f'[data-q="{qid}"] [data-answer="{value}"]')
        await self.until("id => { const e = document.querySelector(`[data-q='${id}']`); return !e || e.classList.contains('answered'); }", qid, 15)

    async def done(self, timeout=600, answers=None):
        """Wait for the end of the answer. Questions on the way get the given answer (or the main button, where a card has other ones), or fail the test."""
        timeout *= PATIENCE
        t0 = time.time()
        while time.time() - t0 < timeout:
            q = self.page.locator('[data-q][data-color="red"]:not(.answered), [data-q][data-color="yellow"]:not(.answered)')
            if await q.count():
                kind = await q.first.get_attribute("data-color")
                if not answers or kind not in answers:
                    raise AssertionError(f"unexpected {kind} question: {(await q.first.inner_text())[:200]}")
                qid = await q.first.get_attribute("data-q")
                names = await q.first.locator("[data-answer]").evaluate_all("l => l.map(e => e.dataset.answer)")
                await self.answer(qid, answers[kind] if answers[kind] in names else names[0])
            if not await self.page.locator(".turn[data-live]").count():
                return await self.last()
            await asyncio.sleep(0.25)
        now = await self.page.evaluate("async () => { const { S } = await import('/ui/core.js'); return { step: S.pulse?.[S.chat?.id], parts: (S.msgs?.at(-1)?.blocks || []).map(b => [b.type, (b.text || '').length, (b.text || '').slice(-80)]) }; }")
        raise AssertionError(f"no end after {timeout} s: {now}")

    async def until(self, js, arg=None, timeout=60):
        """Poll from outside: the page's content policy forbids eval, so Playwright's own polling cannot run in it."""
        timeout *= PATIENCE
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = await self.page.evaluate(js, arg)
            if r:
                return r
            await asyncio.sleep(0.15)
        raise AssertionError(f"not true after {timeout} s: {js[:120]}")

    async def ask_red(self, timeout=240):
        """Wait for the next open red question; returns its id, or None when the turn ends without one."""
        timeout *= PATIENCE
        t0 = time.time()
        while time.time() - t0 < timeout:
            q = self.page.locator('[data-q][data-color="red"]:not(.answered)')
            if await q.count():
                return await q.first.get_attribute("data-q")
            if not await self.page.locator(".turn[data-live]").count() or await self.page.locator('[data-q][data-color="yellow"]:not(.answered)').count():
                return None  # the turn is over, or it waits for a decision instead
            await asyncio.sleep(0.2)
        raise AssertionError("no question and no end")

    async def last(self):
        return (await self.messages())[-1]

    async def messages(self):
        cid = await self.page.evaluate("import('/ui/core.js').then(m => m.S.chat.id)")
        return await self.get(f"messages?chat={cid}")

    async def chat_id(self):
        return await self.page.evaluate("import('/ui/core.js').then(m => m.S.chat && m.S.chat.id)")


class Outside:
    """Watches every process of VOSA during the whole run for connections that leave this PC. The offline test reads what it saw."""
    seen = {}  # (program, address) -> test

    def __init__(self):
        self.pid = self.test = None
        import threading
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        import psutil
        tree, t = {}, 0
        while True:
            time.sleep(0.1)
            if not self.pid:
                continue
            try:
                if time.time() - t > 1.5:
                    p = psutil.Process(self.pid)
                    tree, t = {q.pid: q.name() for q in [p, *p.children(recursive=True)] if q.is_running()}, time.time()  # Windows gives the number of a program that ended to the next one
                for c in psutil.net_connections("inet"):
                    if c.pid in tree and c.raddr and not c.raddr.ip.startswith(("127.", "::1", "::ffff:127.")):
                        if (k := (tree[c.pid], f"{c.raddr.ip}:{c.raddr.port}")) not in Outside.seen:
                            how = "ended since"
                            try:  # who started it, and with what
                                q = psutil.Process(c.pid)
                                if q.name() != tree[c.pid]:
                                    continue  # by now another program has this number
                                how = f"{' <- '.join(x.name() for x in [q, *q.parents()])}; {' '.join(q.cmdline())[:200]}"
                            except psutil.Error:
                                pass
                            Outside.seen[k] = f"{self.test} ({how})"
            except (psutil.Error, OSError):
                t = 0


def check(ok, why):
    if not ok:
        raise AssertionError(why)


# `vosa.cmd test quick`: about 20 minutes. Real models one after the other; beside them, in its own window, what needs none; then alone, what measures time.
QUICK = ["chat", "questions", "output", "plan-model", "read-aloud", "subagents", "progress", "steer", "recovery", "stuck", "circles", "parts-ui", "projects", "search-model", "compare-small", "dictation", "voices", "generate-image", "getmodel", "zz-offline"]
QUICK_BESIDE = ["window", "panes", "sandbox", "modes-plan", "modes-manual", "modes-accept", "modes-auto", "modes-yolo", "permissions", "protected", "auto", "history", "preview", "review", "chess-page", "chess-variants-1", "browser-guard", "search-down", "canvas",
                "skills-ui", "import", "tables", "import-odd", "plugins-odd", "exact-tables", "library", "uninvited", "updates", "scene", "craft", "dev-tools", "quick-settings", "bash", "writes-in-circles", "self-check", "worktree", "connectors", "desktop-guard", "design", "smooth", "cues", "queue", "rewind", "comments", "rules", "palette", "board", "silent-command", "endless-loop", "question-waits", "thinking-room"]
QUICK_ALONE = ["edge-window", "unlock", "call"]


class Board:
    """What the progress window reads: run/tests-<slot>.json. The usual times come from the runs before."""

    def __init__(self, names):
        self.f, self.times = ROOT / "run" / f"tests-{SLOT}.json", ROOT / "run" / "test-times.json"
        self.f.parent.mkdir(exist_ok=True)
        try:
            usual = json.loads(self.times.read_text("utf8"))
        except (OSError, ValueError):
            usual = {}
        self.d = {"pid": os.getpid(), "started": time.time(), "ended": 0, "tests": [{"name": n, "state": "wait", "seconds": 0, "usual": usual.get(n, 0), "note": ""} for n in names]}
        self.at = None
        self.write()
        import threading
        threading.Thread(target=self.tick, daemon=True).start()

    def write(self):
        t = self.f.with_suffix(".new")
        try:
            t.write_text(json.dumps(self.d), "utf8")
            os.replace(t, self.f)
        except OSError:  # the window reads it at this moment
            pass

    def tick(self):
        while not self.d["ended"]:
            time.sleep(1)
            if self.at:
                self.at["seconds"] = round(time.time() - self.at["t0"], 1)
                self.write()

    def now(self, n):
        self.at = next(t for t in self.d["tests"] if t["name"] == n)
        self.at.update(state="now", t0=time.time())
        self.write()

    def done(self, ok, note):
        t, self.at = self.at, None
        t.update(state="pass" if ok else "fail", seconds=round(time.time() - t["t0"], 1), note=str(note)[:300])
        self.write()
        if ok:
            try:
                old = json.loads(self.times.read_text("utf8"))
            except (OSError, ValueError):
                old = {}
            self.times.write_text(json.dumps({**old, t["name"]: t["seconds"]}, indent=0, sort_keys=True), "utf8")

    def end(self):
        self.d["ended"] = time.time()
        self.write()


def show_board():
    """The progress window, for whoever wonders whether something is running. It stays open after the run until it is closed."""
    if SLOT or os.environ.get("VOSA_NO_BOARD"):
        return
    for f in (ROOT / "run").glob("tests-*.json"):
        f.unlink(missing_ok=True)
    subprocess.Popen([str(ROOT / "VOSA.exe"), "--progress"], cwd=str(ROOT), close_fds=True, creationflags=0x00000008)  # detached; leaving the job of the calling shell is not always allowed


async def quick():
    env = {**os.environ, "VOSA_TEST_SLOT": "1"}
    log = open(ROOT / "temp" / "quick-beside.txt", "w", encoding="utf8")
    side = subprocess.Popen([sys.executable, "-X", "utf8", "-I", "-u", str(ROOT / "tests" / "run.py"), "=", *QUICK_BESIDE], env=env, stdout=log, stderr=log, cwd=str(ROOT))
    here = await run(["=", *QUICK], board=False)
    there = await asyncio.to_thread(side.wait)
    print((ROOT / "temp" / "quick-beside.txt").read_text("utf8", "replace")[-6000:])
    alone = await run(["=", *QUICK_ALONE], board=False)
    return here or there or alone


async def run(names, board=True):
    if names == ["quick"]:
        show_board()
        return await quick()
    import importlib
    tests = {}
    for f in sorted(Path(__file__).parent.glob("t_*.py")):
        m = importlib.import_module(f.stem)
        for n in dir(m):
            if n.startswith("test_"):
                tests[n[5:].replace("_", "-")] = getattr(m, n)
    exact = names[:1] == ["="]  # these names only, not the ones that begin with them
    order = [n for n in tests if not names or any(n == x or (not exact and n.startswith(x + "-")) for x in names)]
    if gone := [x for x in names[1:] if x not in tests] if exact else []:  # "modes" was in the quick list for days and nobody saw that it ran nothing
        print("FAIL  no such test:", ", ".join(gone))
        return 2
    if not order:
        print("No such test. Known:", ", ".join(tests))
        return 2
    if board:
        show_board()
    rows, v, env, out, sheet = [], None, None, Outside(), Board(order)
    for n in order:
        f, t0, why = tests[n], time.time(), ""
        sheet.now(n)
        need = getattr(f, "env", {})
        try:
            if v is None or need != env or getattr(f, "fresh", False):
                if v:
                    await v.stop()
                v, env = await Vosa(**need).start(), need
            out.pid, out.test = v.proc.pid, n
            await v.post("settings", switches={}, searxng="", **{"perm.chat.browser": "mode"})  # what a failed test may have left behind
            for _ in range(2):  # a dialog or menu that a failed test left open
                await v.page.keyboard.press("Escape")
            v.errors.clear()
            note = await asyncio.wait_for(f(v), getattr(f, "limit", 1800) * PATIENCE)
            check(not v.errors, "errors in the window: " + "; ".join(v.errors)[:400])
            ok = True
        except Exception as e:
            ok, note = False, ""
            why = f"{type(e).__name__}: {e}"[:900]
            traceback.print_exc()
            try:
                seen = await v.page.evaluate("import('/ui/core.js').then(m => [m.S.view, m.S.chat && m.S.chat.id, m.S.live, m.S.text, (m.S.toasts || []).slice(-4)])")
                print("window:", seen, "\nserver:", (ROOT / "logs/app/server.log").read_text("utf8", "replace")[-1200:], flush=True)
                await v.shot("fail-" + n)
                cid = await v.chat_id()
                if cid:
                    await v.post("stop", chat=cid)
            except Exception:
                pass
            if v:  # the next test starts clean, whatever this one left behind
                try:
                    await v.stop()
                except Exception:
                    pass
                v = None
        rows.append((n, ok, time.time() - t0, note or why))
        sheet.done(ok, note or why.split("\n")[0])
        print(f"{'PASS' if ok else 'FAIL'}  {n:22} {rows[-1][2]:7.1f} s  {rows[-1][3]}", flush=True)
    if v:
        await v.stop()
    sheet.end()
    wipe(OUT)
    d = ROOT / "logs" / "tests"
    d.mkdir(parents=True, exist_ok=True)
    good = sum(r[1] for r in rows)
    text = [f"# Self-test {time.strftime('%Y-%m-%d %H:%M')}", "", f"{good} of {len(rows)} passed.", "", "| Feature | Result | Time | Evidence or reason |", "|---|---|---|---|"]
    text += [f"| {n} | {'pass' if ok else '**FAIL**'} | {t:.1f} s | {str(w).replace('|', '/').replace(chr(10), ' ')} |" for n, ok, t, w in rows]
    (d / f"{time.strftime('%Y-%m-%d_%H%M')}{f'-{SLOT}' if SLOT else ''}.md").write_text("\n".join(text) + "\n", "utf8")
    print(f"{good} of {len(rows)} passed")
    return 0 if good == len(rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run(sys.argv[1:])))
