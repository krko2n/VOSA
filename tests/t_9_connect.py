"""Unlocking and connectors, against a fake server on this PC. No real account is touched."""
import asyncio
import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from harness import DATA, SLOT, check
from t_4_chat import new

API = 11860 + SLOT
SECRET = "tok-THIS-MUST-NEVER-BE-READABLE"
POSTS, ALL = [], []
b = lambda s: base64.urlsafe_b64encode(s.encode()).decode()


ASKED = {}  # path -> what was asked there last


def word():
    """A Word file somebody has put into Drive."""
    import io

    from docx import Document
    d, out = Document(), io.BytesIO()
    d.add_paragraph("Meet at the old mill.")
    d.save(out)
    return out.getvalue()


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, d, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(d if isinstance(d, bytes) else json.dumps(d).encode() if not isinstance(d, str) else d.encode())

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        ALL.append(p)
        ASKED[p] = parse_qs(u.query)
        if SECRET not in (self.headers.get("Authorization") or ""):
            return self.reply({"error": "no token"}, 401)
        self.reply({
            "/gmail/messages": {"messages": [{"id": "m1"}]},
            "/gmail/messages/m1": {"snippet": "The exam moved", "payload": {"mimeType": "text/plain", "headers": [{"name": "From", "value": "teacher@school.test"}, {"name": "Subject", "value": "Exam"}], "body": {"data": b("The exam moved to Thursday 9:40.")}}},
            "/gcal/events": {"items": [{"summary": "Dentist", "start": {"dateTime": "2027-01-12T15:00:00+01:00"}, "end": {"dateTime": "2027-01-12T15:30:00+01:00"}}]},
            "/drive/files": {"files": [{"id": "f1", "name": "Notes", "mimeType": "application/vnd.google-apps.document"}]},
            "/drive/files/f1": {"name": "Notes", "mimeType": "application/vnd.google-apps.document"}, "/drive/files/f1/export": "Buy a red folder.",
            "/drive/files/f2": word() if "media" in u.query else {"name": "Plan", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
            "/discord/users/@me": {"id": "1"}, "/discord/users/@me/guilds": [{"id": "g1", "name": "Robotics"}], "/discord/guilds/g1/channels": [{"id": "c1", "name": "general", "type": 0}],
            "/discord/channels/c1/messages": [{"author": {"username": "Eva"}, "timestamp": "2026-12-20T10:00:00", "content": "Meeting at 6"}],
            "/spotify/search": {"tracks": {"items": [{"name": "Vltava", "artists": [{"name": "Smetana"}], "uri": "spotify:track:1"}]}}, "/spotify/me/player": {"is_playing": True, "item": {"name": "Vltava", "artists": [{"name": "Smetana"}], "uri": "spotify:track:1"}},
            "/spotify/me/playlists": {"items": [{"name": "Study", "id": "p1"}]},
            "/github/user": {"login": "x"}, "/github/user/repos": [{"full_name": "m/robot", "description": "arm", "private": False}], "/github/repos/m/robot/issues": [{"number": 3, "title": "Motor stalls", "user": {"login": "eva"}, "body": "at 5 V"}],
            "/github/repos/m/robot/contents/README.md": {"content": base64.b64encode(b"# Robot arm").decode()},
        }.get(p, {"error": "unknown " + p}))

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        p = urlparse(self.path).path
        if p.endswith("_token"):
            q = parse_qs(body)
            ok = q.get("code") == ["good"] and len(q.get("code_verifier", [""])[0]) > 40 or q.get("refresh_token") == [SECRET + "-refresh"]
            return self.reply({"access_token": SECRET + "-" + p.strip("/"), "refresh_token": SECRET + "-refresh", "expires_in": 1 if "google" in p else 3600} if ok else {"error": "bad"})
        POSTS.append((p, body, self.headers.get("Authorization") or ""))
        self.reply({"id": "new", "html_url": "http://x/1"})
    do_PUT = do_POST


def fake():
    if not getattr(fake, "up", None):
        fake.up = ThreadingHTTPServer(("127.0.0.1", API), Fake)
        threading.Thread(target=fake.up.serve_forever, daemon=True).start()
    POSTS.clear()
    ALL.clear()


ENV = {"VOSA_FAKE_API": f"http://127.0.0.1:{API}"}
PW = "correct horse battery"


async def page(v):
    await v.home()
    await v.page.click("#settings")
    await v.page.click('[data-setting="connectors"]')
    await v.page.wait_for_selector('[data-setup="password"]')


async def ready(v):
    """An open vault with all 4 services connected through the window."""
    fake()
    p = v.page
    (DATA / "vault.json").unlink(missing_ok=True)
    await v.restart()
    p = v.page
    await page(v)
    await p.click('[data-setup="password"] button')
    await p.fill("#n-pass", PW)
    await p.fill("#n-pass2", PW)
    await p.click('.dlg button:has-text("Save password")')
    await p.wait_for_selector('#lockstate[data-open="true"]')
    for s in ("github", "discord"):
        await p.click(f'[data-service="{s}"] button')
        await p.fill("#c-token", SECRET + "-" + s)
        await p.click('.dlg button:has-text("Connect")')
        await p.wait_for_selector(f'[data-service="{s}"]:has-text("connected")')
    for s in ("google", "spotify"):
        await p.click(f'[data-service="{s}"] button')
        await p.fill("#c-id", "client-1")
        if s == "google":
            await p.fill("#c-secret", "client-secret-1")
        await p.click('.dlg button:has-text("Sign in")')
        await v.until("s => import('/ui/core.js').then(m => (m.S.lastOpen || '').includes(s + '_auth'))", s, 10)
        q = parse_qs(urlparse(await p.evaluate("import('/ui/core.js').then(m => m.S.lastOpen)")).query)
        check(q["code_challenge_method"] == ["S256"], "the sign-in uses PKCE")
        import urllib.error
        import urllib.request

        def back(state, code="good"):  # what the browser does after the sign-in
            try:
                return urllib.request.urlopen(f"http://127.0.0.1:{v.port}/oauth?state={state}&code={code}", timeout=20).read().decode()
            except urllib.error.HTTPError as e:
                return f"{e.code}"
        check(await asyncio.to_thread(back, "guessed") == "400", "a sign-in VOSA did not start is refused")
        check("is connected" in await asyncio.to_thread(back, q["state"][0]), f"{s} connects")
        await p.wait_for_selector(f'[data-service="{s}"]:has-text("connected")')


async def test_connectors(v):
    p = v.page
    await ready(v)
    p = v.page
    await v.shot("connectors")
    check("not accept" in (await v.post("connect", do="token", service="github", token="wrong")).get("error", "") and "github" in (await v.get("vault"))["services"], "a wrong token leaves the good one alone")
    raw = b"".join(f.read_bytes() for f in DATA.rglob("*") if f.is_file())
    check(SECRET.encode() not in raw and b"client-secret-1" not in raw and PW.encode() not in raw, "no token, secret or password is readable on the SSD")
    c = await new(v, perm="yolo", title="connectors")

    async def go(tool, **a):
        await v.post("test_script", chat=c, calls=[{"name": tool, "arguments": a}])
        await v.say("Go")

    async def llm():
        import sqlite3
        d = sqlite3.connect(DATA / "vosa.db", timeout=20)
        r = d.execute("select llm from messages where chat=? order by seq desc limit 1", (c,)).fetchone()[0]
        d.close()
        return r
    for tool, a, want in (("google", {"action": "mail_search", "query": "exam"}, "teacher@school.test"), ("google", {"action": "mail_read", "id": "m1"}, "Thursday 9:40"),
                          ("google", {"action": "calendar_list"}, "Dentist"), ("google", {"action": "drive_search", "query": "notes"}, "Notes"), ("google", {"action": "drive_read", "id": "f1"}, "red folder"), ("google", {"action": "drive_read", "id": "f2"}, "old mill"),
                          ("discord", {"action": "channels"}, "Robotics"), ("discord", {"action": "read", "channel": "c1"}, "Meeting at 6"), ("spotify", {"action": "search", "query": "vltava"}, "Smetana"),
                          ("spotify", {"action": "now"}, "Vltava"), ("spotify", {"action": "playlists"}, "Study"), ("github", {"action": "repos"}, "m/robot"), ("github", {"action": "issues", "repo": "m/robot"}, "Motor stalls"),
                          ("github", {"action": "file", "repo": "m/robot", "path": "README.md"}, "Robot arm")):
        await go(tool, **a)
        await v.done(40)
        check(want in await llm(), f"{tool} {a['action']}: {(await llm())[-300:]}")
    from datetime import datetime
    here = lambda *t: datetime(*t).astimezone().isoformat()  # the time zone of this PC, not that of London or Prague
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    check(ASKED["/gcal/events"]["timeMin"] == [today.astimezone().isoformat()], f"the calendar is read from midnight here: {ASKED['/gcal/events']}")
    check(not POSTS, "reading changes nothing")
    sends = [("google", {"action": "mail_send", "to": "a@b.test", "title": "Hi", "text": "Hello"}), ("google", {"action": "calendar_add", "title": "Exam", "start": "2027-01-12T15:00:00", "end": "2027-01-12T16:00:00"}),
             ("google", {"action": "docs_append", "id": "f1", "text": "more"}), ("discord", {"action": "send", "channel": "c1", "text": "On my way"}), ("spotify", {"action": "pause"}),
             ("spotify", {"action": "add", "uri": "spotify:track:1", "playlist": "p1"}), ("github", {"action": "new_issue", "repo": "m/robot", "title": "T", "text": "B"}), ("github", {"action": "comment", "repo": "m/robot", "number": 3, "text": "B"})]
    for n, (tool, a) in enumerate(sends):  # YOLO is on: still a question every time
        await go(tool, **a)
        q = await v.ask_red(30)
        check(q and len(POSTS) == n, f"{tool} {a['action']} asks first")
        check(await p.locator(f'[data-q="{q}"] [data-answer]').evaluate_all("l => l.map(e => e.dataset.answer)") == ["deny", "once"], "a send can only be allowed once")
        await v.answer(q, "deny")
        await v.done(30)
        check(len(POSTS) == n, f"{tool} {a['action']}: Deny sends nothing")
        await go(tool, **a)
        await v.answer(await v.ask_red(30), "once")
        await v.done(30)
        check(len(POSTS) == n + 1 and SECRET in POSTS[-1][2], f"{tool} {a['action']} is sent after the click")
        if a["action"] == "calendar_add":
            e = json.loads(POSTS[-1][1])
            check((e["start"], e["end"]) == ({"dateTime": here(2027, 1, 12, 15)}, {"dateTime": here(2027, 1, 12, 16)}), f"the time of the new event: {e}")
    await go("discord", action="send", channel="c1", text="x" * 2001)
    await v.done(30)
    check(len(POSTS) == len(sends) and "Nothing was posted" in await llm(), "a text that is too long for Discord is not cut in silence")
    await v.post("vault", do="lock")
    n = len(ALL)
    for tool, a in (("google", {"action": "mail_search", "query": "x"}), ("github", {"action": "repos"}), ("discord", {"action": "channels"}), ("spotify", {"action": "now"})):
        await go(tool, **a)
        await v.done(30)
        check("locked" in await llm(), f"{tool} after locking")
    check(len(ALL) == n, "a locked VOSA contacts no service")
    await v.home()
    return "4 services read; 8 kinds of sending ask every time, also in YOLO; locked means off; nothing readable on disk"


test_connectors.env = ENV
test_connectors.fresh = True


async def test_unlock(v):
    import vault
    p = v.page
    await ready(v)
    p = v.page
    # PIN plus Authenticator
    await page(v)
    await p.click('[data-setup="pin"] button')
    await p.fill("#n-pin", "482913")
    await p.click('.dlg button:has-text("Next")')
    secret = await p.locator("#n-secret").inner_text()
    await p.fill("#n-code", vault.totp(secret))
    await v.shot("unlock-qr")
    await p.click('.dlg button:has-text("Save PIN")')
    await p.wait_for_selector('[data-setup="pin"]:has-text("set up")')
    # a phone's passkey, played by the browser's virtual authenticator
    cdp = await v.browser.contexts[0].new_cdp_session(p)
    await cdp.send("WebAuthn.enable")
    dev = (await cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {"protocol": "ctap2", "ctap2Version": "ctap2_1", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                                                                             "hasPrf": True, "isUserVerified": True, "automaticPresenceSimulation": True}}))["authenticatorId"]
    await p.click('[data-setup="passkey"] button')
    await p.click('.dlg button:has-text("Add phone")')
    await p.wait_for_selector('[data-setup="passkey"]:has-text("set up")', timeout=20000)

    async def lock():
        await p.click("#lock")
        await p.wait_for_selector('#lockstate[data-open="false"]')

    async def enter(door, **f):
        await p.click("#unlock-open")
        await p.click(f'[data-door="{door}"]')
        for k, x in f.items():
            await p.fill(f"#v-{k}", x)
        await p.click('.dlg button.primary:has-text("Unlock")')
        await asyncio.sleep(1.6)
        ok = await p.locator('#lockstate[data-open="true"]').count() == 1
        msg = await p.locator(".toast").inner_text() if await p.locator(".toast").count() else ""
        if await p.locator(".dlg").count():
            await p.click('.dlg button:has-text("Cancel")')
        return ok, msg
    await lock()
    check((await enter("passkey"))[0], "the passkey unlocks")
    await lock()
    code = vault.totp(secret, step=1)
    ok, msg = await enter("pin", pin="482914", code=code)
    check(not ok, f"a wrong PIN is refused: {msg}")
    ok, _ = await enter("pin", pin="482913", code="000000" if code != "000000" else "111111")
    check(not ok, "a wrong code is refused")
    ok, msg = await enter("password", **{"pass": "wrong password 1"})
    check(not ok, "a wrong password is refused")
    ok, msg = await enter("password", **{"pass": PW})
    check(not ok and "Wait" in msg, f"after 3 wrong tries even the right password has to wait: {msg}")
    w1 = (await v.get("vault"))["wait"]
    await asyncio.sleep(w1 + 0.6)
    ok, _ = await enter("password", **{"pass": "wrong password 2"})
    w2 = (await v.get("vault"))["wait"]
    check(not ok and w2 > 5, f"the wait grows: {w1} s, then {w2} s")
    await v.restart()
    p = v.page
    check(not (await v.get("vault"))["open"] and (await v.get("vault"))["wait"] > 0, "a restart locks and does not reset the wait")
    await asyncio.sleep((await v.get("vault"))["wait"] + 0.6)
    await page(v)
    await v.browser.contexts[0].set_offline(True)  # the window has no network; VOSA itself is on this PC
    await v.browser.contexts[0].set_offline(False)
    code = vault.totp(secret)
    ok, msg = await enter("pin", pin="482913", code=code)
    check(ok, f"PIN and code unlock: {msg}")
    await lock()
    ok, _ = await enter("pin", pin="482913", code=code)
    check(not ok, "the same code does not work twice")
    ok, _ = await enter("password", **{"pass": PW})
    check(ok and sorted((await v.get("vault"))["services"]) == ["discord", "github", "google", "spotify"], "the password unlocks and the services are back")
    raw = (DATA / "vault.json").read_text("utf8")
    check(SECRET not in raw and secret not in raw and "482913" not in raw, "nothing readable in the vault file")
    refused = [e for e in v.errors if "400 (Bad Request)" in e]
    check(len(refused) == len(v.errors), f"{v.errors}")
    v.errors.clear()  # the browser logs each refused try; those refusals are what this test wants
    await v.home()
    return "passkey, PIN with code and password unlock; wrong ones wait longer each time; a code works once"


test_unlock.env = ENV
test_unlock.fresh = True


async def test_vault_mishaps(v):
    """Two clicks at once, a forgotten password and a damaged file: none of them may lock him out for good."""
    f = DATA / "vault.json"
    await asyncio.gather(*(v.post("vault", do="add", kind="password", password=PW) for _ in range(2)))
    await v.post("vault", do="lock")
    r = await v.post("vault", do="enter", kind="password", password=PW)
    check(r.get("open"), f"two first passwords at once leave a box that opens: {r}")
    await v.post("vault", do="lock")
    await page(v)
    p = v.page
    await p.click("#vault-reset")
    await p.click('.dlg button:has-text("Delete the logins")')
    await v.until("() => !document.querySelector('#lockstate') && document.querySelector('[data-setup=\"password\"] button')", None, 10)
    check(not f.exists() and not (await v.get("vault"))["exists"], "after a forgotten password there is a way to start again")
    f.write_text('{"doors": {"passw', "utf8")
    await v.restart()
    await page(v)
    check(await v.page.locator("#vault-damaged").count() == 1 and (DATA / "vault-damaged.json").exists(), "VOSA opens with a damaged file, says so and keeps the file")
    await v.post("vault", do="add", kind="password", password=PW)
    check(not (await v.get("vault"))["damaged"], "the word goes away with a new way in")
    await v.home()
    return "two clicks make one box; forgotten: start again; a damaged file does not keep VOSA closed"


test_vault_mishaps.fresh = True
