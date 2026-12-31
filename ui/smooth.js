// Drawing that changes only what changed, and the motion that this makes possible.
// Every screen is still built as a fresh tree; patch() moves the differences into the tree on screen. What did not change keeps its node, so
// focus, scroll, a slider in the hand, a playing video and running transitions survive.
export const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
export const EASE = 'cubic-bezier(.2,.7,.2,1)';

/** Mark a part as one piece: it has inner references, so it is kept whole while its signature stays the same and replaced whole when it changes. */
export const own = (el, sig, sync) => { el._own = typeof sig === 'string' ? sig : JSON.stringify(sig); if (sync) el._sync = sync; return el; };
const KEYS = ['data-b', 'data-key', 'data-chat', 'data-nav', 'data-project', 'data-tab', 'data-sq', 'data-id', 'id'];
// asked for every node of a tree at every drawing, so it looks at nothing it does not need: most nodes have a class and no more
const keyOf = n => { if (n.nodeType !== 1) return ''; const c = n.attributes.length; if (!c || c === 1 && n.hasAttribute('class')) return ''; for (const k of KEYS) { const v = n.getAttribute(k); if (v) return v; } return ''; };
const relay = function (e) { return this._on?.[e.type]?.call(this, e); };
export function listen(el, type, f) { if (!el._on) el._on = {}; if (!(type in el._on)) el.addEventListener(type, relay); el._on[type] = f; }

/** Replace a part. The cursor stays in the field it was in, so that typing goes on while the screen changes. */
export function swap(a, b) {
  const f = a.contains(document.activeElement) && document.activeElement, at = f && f.selectionStart, to = f && f.selectionEnd; a.replaceWith(b); if (!f || f === document.body) return b;
  const n = f.id ? b.querySelector('#' + CSS.escape(f.id)) : /TEXTAREA|INPUT/.test(f.nodeName) ? b.querySelector(f.nodeName) : f.getAttribute('aria-label') && [...b.querySelectorAll(f.nodeName)].find(x => x.getAttribute('aria-label') === f.getAttribute('aria-label')); if (n) { n.focus({ preventScroll: true }); if (at != null && n.setSelectionRange) try { n.setSelectionRange(at, to); } catch { /* a number field has no cursor place */ } } return b;
}
export function patch(a, b, enter) {
  if (a === b || b._same) return a;  // _same: a stand-in for a part that is on screen already, word for word
  if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName || keyOf(a) !== keyOf(b)) { a.replaceWith(b); enter?.(b); return b; }
  if (a.nodeType === 3) { if (a.data !== b.data) a.data = b.data; return a; }
  if (a._own != null || b._own != null) { if (a._own === b._own) { a._sync?.(b); return a; } return swap(a, b); }
  if (a.nodeName === 'svg') { if (!a.isEqualNode(b)) { a.replaceWith(b); return b; } return a; }
  for (const { name, value } of [...b.attributes]) if (a.getAttribute(name) !== value) a.setAttribute(name, value);
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name)) a.removeAttribute(name);
  if (a._on) for (const k of Object.keys(a._on)) if (!b._on?.[k]) a._on[k] = null;
  if (b._on) for (const [k, f] of Object.entries(b._on)) listen(a, k, f);
  for (const k of ['value', 'checked', 'disabled', 'hidden']) if (b._p && k in b._p && a[k] !== b[k] && document.activeElement !== a) a[k] = b[k];
  children(a, b, enter); if (a._sig || b._sig) a._sig = b._sig; return a;
}
const like = (x, n) => x && x.nodeName === n.nodeName && x.className === n.className;
function children(a, b, enter) {
  const keyed = new Map(), loose = []; for (const c of a.childNodes) { const k = keyOf(c); k ? keyed.set(k, c) : loose.push(c); }
  const flip = a._flip || b._flip ? new Map([...a.children].map(c => [c, c.getBoundingClientRect().top])) : null; a._flip = b._flip;
  const used = new Set(); let at = a.firstChild, moved = false, next = 0;  // next: the first loose one that has no new place yet, nearly always the right one
  for (const n of [...b.childNodes]) {
    const k = keyOf(n); while (next < loose.length && used.has(loose[next])) next++;
    let o = k ? keyed.get(k) : like(loose[next], n) ? loose[next] : loose.find(x => !used.has(x) && x.nodeName === n.nodeName && x.className === n.className) || loose.find(x => !used.has(x) && x.nodeName === n.nodeName);
    if (o && used.has(o)) o = null;
    if (o) { used.add(o); if (o === at) at = at.nextSibling; else { a.insertBefore(o, at); moved = true; } const r = patch(o, n, enter); if (r !== o && at === o) at = r.nextSibling; }
    else { a.insertBefore(n, at); used.add(n); enter?.(n); }
  }
  while (at) { const after = at.nextSibling; if (!used.has(at)) at.remove(); at = after; }
  for (const c of [...keyed.values(), ...loose]) if (!used.has(c) && c.parentNode === a) c.remove();
  if (flip && moved && !calm()) for (const [c, top] of flip) if (c.isConnected) { const d = top - c.getBoundingClientRect().top; if (Math.abs(d) > 1 && Math.abs(d) < 900) c.animate([{ transform: `translateY(${d}px)` }, { transform: 'none' }], { duration: 220, easing: EASE }); }
}

// ---------- motion: short, once, and never in the way ----------
export const rise = (el, d = 8, ms = 200) => { if (el.nodeType === 1 && !calm()) el.animate([{ opacity: 0, transform: `translateY(${d}px)` }, { opacity: 1, transform: 'none' }], { duration: ms, easing: EASE }); return el; };
export const fade = (el, ms = 160) => { if (el.nodeType === 1 && !calm()) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms, easing: 'ease-out' }); return el; };
export const nudge = el => { if (!calm()) el.animate([{ transform: 'none' }, { transform: 'translateX(-4px)' }, { transform: 'translateX(3px)' }, { transform: 'none' }], { duration: 240 }); return el; };
export const glide = (el, dx, dy, ms = 240) => { if (!calm()) el.animate([{ transform: `translate(${dx}px,${dy}px)`, zIndex: 3 }, { transform: 'none', zIndex: 3 }], { duration: ms, easing: 'cubic-bezier(.2,.8,.2,1)' }); return el; };
