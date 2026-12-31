"""The built-in browser's hands. Runs at Low integrity through lowrun.py and drives the installed Edge with its own profile on the SSD.
JSON lines on stdin and stdout, one request at a time."""
import asyncio
import base64
import json
import os
import shutil
import sys
from urllib.parse import urlparse

PROFILE, SHOW = sys.argv[1], (1280, 860)
LIST = """() => {
  const out = [], vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-vosa-n]').forEach(e => e.removeAttribute('data-vosa-n'));
  let n = 0;
  for (const e of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=link],[role=tab],[role=checkbox],[contenteditable=true],summary')) {
    if (!vis(e) || ++n > 150) continue;
    e.setAttribute('data-vosa-n', n);
    const t = (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.innerText || e.placeholder || e.title || e.name || '').trim().replace(/\\s+/g, ' ').slice(0, 90);
    const kind = e.tagName === 'A' ? 'link' : e.tagName === 'INPUT' ? 'field ' + e.type : e.tagName === 'TEXTAREA' ? 'field text' : e.tagName === 'SELECT' ? 'choice (' + [...e.options].slice(0, 12).map(o => o.text).join(' / ') + ')' : 'button';
    out.push({ n, kind, text: t, value: e.type === 'password' ? '' : String(e.value ?? '').slice(0, 60), href: e.href || '', form: e.form?.action || '' });
  }
  return { title: document.title, url: location.href, text: (document.body?.innerText || '').replace(/\\n{3,}/g, '\\n\\n'), items: out };
}"""


class Gate:
    """Edge's only way out. It lets through hosts that a page asked for. What Edge wants for itself (updates, telemetry, news, address checks)
    never comes from a page, so it stays inside."""

    def __init__(self):
        self.hosts, self.refused = set(), set()

    def want(self, url):
        h = urlparse(url).hostname
        if h:
            self.hosts.add(h.lower())

    async def ok(self, host):
        for _ in range(30):  # after a redirect the page's request and the connection come at the same moment
            if host in self.hosts:
                return True
            await asyncio.sleep(0.05)
        self.refused.add(host)
        return False

    async def client(self, r, w):
        up = None
        try:
            head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 20)
            method, target = head.split(b" ", 2)[:2]
            u = urlparse(("//" if method == b"CONNECT" else "") + target.decode("latin1"))
            host, port = (u.hostname or "").lower(), u.port or (443 if method == b"CONNECT" else 80)
            if not await self.ok(host):
                w.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            up = await asyncio.wait_for(asyncio.open_connection(host, port), 20)
            if method == b"CONNECT":
                w.write(b"HTTP/1.1 200 OK\r\n\r\n")
            else:  # one request per connection, so the next one is judged again
                lines = [x for x in head[:-4].split(b"\r\n") if not x.lower().startswith((b"proxy-connection:", b"connection:"))]
                up[1].write(b"\r\n".join(lines) + b"\r\nConnection: close\r\n\r\n")

            async def pipe(a, b):
                try:
                    while d := await a.read(65536):
                        b.write(d)
                        await b.drain()
                finally:
                    b.close()
            await asyncio.gather(pipe(r, up[1]), pipe(up[0], w), return_exceptions=True)
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            w.close()
            if up:
                up[1].close()

    async def start(self):
        s = await asyncio.start_server(self.client, "127.0.0.1", 0, limit=2**18)
        return s.sockets[0].getsockname()[1]


class Hands:
    page = ctx = pw = None
    gate = Gate()

    async def start(self):
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        shutil.rmtree(os.path.join(PROFILE, "Default", "Sessions"), ignore_errors=True)  # never reopen the pages of a run that was cut off
        self.ctx = await self.pw.chromium.launch_persistent_context(
            PROFILE, channel=os.environ.get("VOSA_TEST") and os.environ.get("VOSA_BROWSER_CHANNEL") or "msedge", headless=True, chromium_sandbox=False, accept_downloads=False, viewport={"width": SHOW[0], "height": SHOW[1]},
            args=["--mute-audio", "--disable-background-networking", "--no-first-run", "--disable-sync", "--disable-component-update", "--disable-domain-reliability", "--disable-default-apps", "--no-pings", "--disable-features=msEdgeSidebarV2,msSmartScreenProtection,OptimizationHints,MediaRouter,msImplicitSignin,msLoadOneAuthInBackground,msIdentityCore,msEnableMATSTelemetry,msOneAuthWAM,msForceOneAuthWAM",
                  f"--proxy-server=http://127.0.0.1:{await self.gate.start()}", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic"], service_workers="block")

        async def route(r):
            self.gate.want(r.request.url)
            await r.continue_()
        self.ctx.on("request", lambda q: self.gate.want(q.url))
        await self.ctx.route("**/*", route)
        old = list(self.ctx.pages)
        self.page = await self.ctx.new_page()
        for p in old:
            await p.close()
        self.ctx.on("page", self.adopt)
        self.adopt(self.page)

    def adopt(self, p):  # a link that opens a new tab: follow it, there is one visible page
        self.page = p
        p.on("dialog", lambda d: asyncio.ensure_future(d.dismiss()))
        p.on("websocket", lambda s: self.gate.want(s.url))

    async def state(self, r=None):
        d = await self.page.evaluate(LIST)
        d["text"] = d["text"][:(r or {}).get("chars", 20000)]
        return d

    async def settle(self):
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=8000)
            await self.page.wait_for_load_state("networkidle", timeout=2500)
        except Exception:
            pass

    async def open(self, r):
        resp = await self.page.goto(r["url"], timeout=30000, wait_until="domcontentloaded")
        await self.settle()
        return {**await self.state(r), "status": resp.status if resp else 0}

    def item(self, r):
        return self.page.locator(f'[data-vosa-n="{int(r["n"])}"]')

    async def click(self, r):
        await self.item(r).click(timeout=8000)
        await self.settle()
        return await self.state()

    async def type(self, r):
        e = self.item(r)
        if await e.evaluate("e => e.tagName") == "SELECT":
            await e.select_option(label=r["text"], timeout=8000)
        else:
            await e.fill(r["text"], timeout=8000)
        if r.get("enter"):
            await e.press("Enter")
            await self.settle()
        return await self.state()

    async def back(self, r):
        await self.page.go_back(timeout=15000)
        await self.settle()
        return await self.state()

    async def shot(self, r):
        b = await self.page.screenshot(type="jpeg", quality=70, timeout=8000)
        return {"jpg": base64.b64encode(b).decode(), "url": self.page.url, "title": await self.page.title()}

    async def at(self, r):
        """What is under a point, and then the click or key itself, for the user's own use of the pane."""
        if r["do"] == "click":
            await self.page.mouse.click(r["x"] * SHOW[0], r["y"] * SHOW[1])
        elif r["do"] == "wheel":
            await self.page.mouse.wheel(0, r["dy"])
        elif r["do"] == "text":
            await self.page.keyboard.insert_text(r["text"])
        else:
            await self.page.keyboard.press(r["key"])
        await asyncio.sleep(0.25)
        return await self.shot(r)


async def main():
    h, loop = Hands(), asyncio.get_running_loop()
    while line := await loop.run_in_executor(None, sys.stdin.readline):
        r = json.loads(line)
        try:
            if h.page is None:
                await h.start()
            out = {"id": r["id"], "ok": True, **await getattr(h, r["op"])(r)}
        except Exception as e:
            out = {"id": r["id"], "ok": False, "error": str(e).split("\nCall log")[0].strip()[:400]}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    if h.ctx:
        await h.ctx.close()
        await h.pw.stop()

sys.stdin.reconfigure(encoding="utf8")
sys.stdout.reconfigure(encoding="utf8", newline="\n")
asyncio.run(main())
