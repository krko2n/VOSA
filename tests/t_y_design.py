"""The rules of DESIGN.md that can be measured, on every main screen."""
import re

from harness import ROOT, check

EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u2653\u2660-\u26ff\u2700-\u27bf\u2b50\u2b55]")
SCAN = """() => {
  const lum = c => { const v = c.map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  const rgb = s => (s.match(/[\\d.]+/g) || []).map(Number), out = { low: [], caps: [], grad: [], wide: document.documentElement.scrollWidth - innerWidth, yellow: 0, names: 0 };
  const back = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || c[3] > .95) return c.slice(0, 3); } return [13, 13, 13]; };
  for (const e of document.querySelectorAll('#win *')) {
    const s = getComputedStyle(e), r = e.getBoundingClientRect(); if (!r.width || !r.height || s.visibility === 'hidden') continue;
    if (/gradient/.test(s.backgroundImage) && e.tagName !== 'INPUT') out.grad.push(e.className);
    if (s.backgroundColor === 'rgb(255, 224, 26)') out.yellow += r.width * r.height;
    if (e.tagName === 'BUTTON' && !e.innerText.trim() && !e.getAttribute('aria-label') && !e.title) out.names++;
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()); if (!own || e.disabled || e.closest('.cboard, .brd, [disabled], .ask.answered, .msg-acts')) continue;
    if (s.textTransform === 'uppercase') out.caps.push(e.innerText.slice(0, 30));
    const a = lum(rgb(s.color).slice(0, 3)), b = lum(back(e)), k = (Math.max(a, b) + .05) / (Math.min(a, b) + .05); if (k < 4.5) out.low.push([e.innerText.slice(0, 30), k.toFixed(1)]);
  }
  out.yellow = out.yellow / (innerWidth * innerHeight); return out; }"""


async def test_design(v):
    p = v.page
    n = 0

    async def look(name):
        nonlocal n
        n += 1
        await p.wait_for_timeout(200)  # let the screen settle
        r = await p.evaluate(SCAN)
        text = await p.locator("#win").inner_text()
        check(not r["low"], f"{name}: weak contrast {r['low'][:5]}")
        check(not r["caps"] and not r["grad"], f"{name}: capitals {r['caps'][:3]}, gradients {r['grad'][:3]}")
        check(r["wide"] <= 0 and r["names"] == 0, f"{name}: {r['wide']} px too wide, {r['names']} buttons without a name")
        check(r["yellow"] <= 0.05, f"{name}: yellow covers {r['yellow']:.1%}")
        check(not EMOJI.search(text), f"{name}: an emoji {EMOJI.search(text)}")
    for size in ((1600, 1000), (1100, 700)):
        await p.set_viewport_size({"width": size[0], "height": size[1]})
        await v.home()
        await look(f"home {size}")
        for nav in ("library", "chess", "models"):
            await p.click(f'[data-nav="{nav}"]')
            await look(f"{nav} {size}")
        await p.click("#settings")
        for s in await p.locator("[data-setting]").evaluate_all("l => l.map(e => e.dataset.setting)"):
            await p.click(f'[data-setting="{s}"]')
            await p.wait_for_timeout(250)
            await look(f"settings {s} {size}")
        await v.home("code")
        await look(f"code {size}")
        await v.home()
    # no emoji in anything VOSA ships as its own text either
    bad = [f.name for d in ("ui", "server", "window", "tools", "tests") for f in (ROOT / d).rglob("*") if f.suffix in (".js", ".py", ".css", ".cs", ".html", ".svg") and f.name != "t_y_design.py"
           and EMOJI.search(f.read_text("utf8", "replace"))]
    bad += [f.name for f in ROOT.glob("*.md") if EMOJI.search(f.read_text("utf8", "replace"))]
    check(not bad, f"emoji in {bad}")
    return f"{n} screens: contrast, no capitals, no gradients, yellow under 5%, every button named, no emoji"
