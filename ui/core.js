// Small helpers: DOM, server calls, live events, shared state.
import { listen, calm, EASE } from './smooth.js';
export const S = { chats: [], projects: [], models: [], slots: {}, mem: {}, view: 'home', mode: 'chat', chat: null, msgs: [], tree: null, changes: [], term: {}, draft: {}, files: [] };
export const actions = {};  // home screen chips; a chip shows only when its action exists
const listeners = {};
export const on = (k, f) => (listeners[k] ??= []).push(f);
export const fire = (k, d) => (listeners[k] || []).forEach(f => f(d));

export function h(tag, props, ...kids) {
  const [name, ...cls] = tag.split('.');
  const el = document.createElement(name || 'div');
  if (cls.length) el.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false && !k.startsWith('aria-') && k !== 'data-open') continue;
    if (k.startsWith('on')) listen(el, k.slice(2), v);
    else if (k === 'class') el.className += ' ' + v;
    else if (k === 'title') el.dataset.tip = v;  // shown by the hint below, not by the slow one of Windows
    else if (k === 'style' || k.includes('-') || k === 'role') el.setAttribute(k, v);
    else { el[k] = v; if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'hidden') (el._p ??= {})[k] = v; }
  }
  for (const x of kids.flat(9)) if (x != null && x !== false) el.append(x.nodeType ? x : String(x));
  if (el.dataset.tip && !el.hasAttribute('aria-label') && !el.textContent.trim()) el.setAttribute('aria-label', el.dataset.tip);
  return el;
}
export function icon(name, size = '') {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('class', 'i ' + size); s.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS('http://www.w3.org/2000/svg', 'use'); u.setAttribute('href', '#i-' + name); s.append(u);
  return s;
}
let open = 0;
/** When every answer that a new page waits for has arrived (or after 0.6 s). */
export const settled = async () => { const t = Date.now(); do await new Promise(r => setTimeout(r, 16)); while (open && Date.now() - t < 600); await new Promise(r => setTimeout(r)); };
const ask = (...a) => fetch(...a).catch(() => { throw new Error('VOSA does not answer. Try it again; if that does not help, close VOSA and open it again.'); });
export async function get(path, q) {
  open++; let r; try { r = await ask('/api/' + path + (q ? '?' + new URLSearchParams(q) : '')); } finally { open--; }
  const d = await r.json().catch(() => ({ error: 'VOSA did not answer.' }));
  if (!r.ok) throw new Error(d.error || r.status);
  return d;
}
export async function post(path, body) {
  const r = await ask('/api/' + path, { method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({ error: 'VOSA did not answer.' }));
  if (!r.ok) throw new Error(d.error || r.status);
  return d;
}
const leave = (el, ms = 140) => { if (calm() || !el.isConnected) return el.remove(); el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, easing: EASE, fill: 'forwards' }).onfinish = () => el.remove(); };
export function toast(text, bad, act) {
  document.querySelector('.toast')?.remove(); if (S.test) (S.toasts ??= []).push(text);  // a failed self-test tells what was shown
  const t = h('div.toast', { class: bad ? 'bad' : '', role: 'status' }, text, !!act && h('button.btn', { onclick: () => { t.remove(); act[1](); } }, act[0]));
  document.getElementById('float').append(t);
  setTimeout(() => leave(t), bad || act ? 8000 : 3000);
}
export const guardErr = f => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message, true); } };
export function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = e => { const m = JSON.parse(e.data); fire(m.type, m.data); };
  ws.onopen = () => fire('online');
  ws.onclose = () => setTimeout(connect, 1500);
}
export function when(t) {
  const d = new Date(t * 1000), now = new Date(), days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 7) return d.toLocaleDateString('en-GB', { weekday: 'short' });
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(days > 330 ? { year: 'numeric' } : {}) });
}
export const K = n => n >= 1048576 ? Math.round(n / 104857.6) / 10 + 'M' : Math.round(n / 1024) + 'K';
export const gb = mb => (mb / 1024).toFixed(mb < 10240 ? 1 : 0).replace('.0', '');
export const model = id => S.models.find(m => m.id === id);

// The hint. Whatever has no words beside it says what it is when the mouse rests on it; a name that is cut off is shown whole.
let hint, hintT, hintOff = 0, over;
const words = el => { const t = el.innerText?.trim() || '', n = el.dataset.tip || el.getAttribute('aria-label') || ''; if (n && !t.toLowerCase().includes(n.toLowerCase())) return n; const cut = [el, ...el.querySelectorAll('span, b')].find(x => x.scrollWidth > x.clientWidth + 1 && getComputedStyle(x).textOverflow === 'ellipsis'); return cut ? cut.innerText.trim() : ''; };
export function noHint() { clearTimeout(hintT); if (hint) { hint.remove(); hint = null; hintOff = Date.now(); } over = null; }
function showHint(el) {
  const text = el.isConnected && words(el); if (!text) return; hint?.remove(); hint = h('div.tip', { role: 'tooltip' }, text, el.dataset.keys && h('kbd', {}, el.dataset.keys)); document.getElementById('float').append(hint);
  const a = el.getBoundingClientRect(), b = hint.getBoundingClientRect(), low = a.bottom + 8 + b.height < innerHeight - 6;
  hint.style.left = Math.max(8, Math.min(a.left + a.width / 2 - b.width / 2, innerWidth - b.width - 8)) + 'px'; hint.style.top = (low ? a.bottom + 8 : a.top - b.height - 8) + 'px';
}
document.addEventListener('pointerover', e => {
  const el = e.target.closest?.('[data-tip], button, [role="switch"], [role="button"], select, .pick'); if (el === over) return;
  const soon = hint || Date.now() - hintOff < 350; noHint(); if (!el || e.buttons || e.pointerType === 'touch' || el.closest('.brd, .hand')) return; over = el; hintT = setTimeout(() => over === el && showHint(el), soon ? 60 : 380);
});
for (const t of ['pointerdown', 'keydown', 'wheel', 'blur']) addEventListener(t, noHint, { capture: true, passive: true });
document.addEventListener('pointerleave', noHint);

/** The arrow keys walk through a menu or a list of results. */
export const arrows = el => { el.addEventListener('keydown', e => { const k = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (!k || e.defaultPrevented || e.target.type === 'range') return; const l = [...el.querySelectorAll('.opt, input')].filter(x => !x.disabled && x.offsetParent !== null), i = l.indexOf(document.activeElement); if (!l.length) return; e.preventDefault(); l[(i + k + l.length) % l.length].focus(); }); return el; };
// Pop-up menu next to a button. Closes on Escape, on a click elsewhere and on a choice.
export function pop(anchor, content, width, typing) {  // typing: the keyboard stays where it is
  closePop();
  const p = arrows(h('div.pop', { role: 'menu', style: width ? `width:${width}px` : '' }, content));
  document.getElementById('float').append(p);
  p.anchor = anchor; place(p);
  setTimeout(() => document.addEventListener('pointerdown', outside));
  if (!typing) (p.querySelector('.opt, input, button') || p).focus?.();
  return p;
}
/** Below its button, or above it, wherever it fits. When it fits nowhere, it gets shorter instead of covering the button. */
export function place(p) {
  p.style.maxHeight = ''; const a = p.anchor.getBoundingClientRect(), b = { width: p.offsetWidth, height: p.offsetHeight }, low = innerHeight - a.bottom - 14, high = a.top - 14, below = b.height <= low || low >= high, tall = Math.min(b.height, Math.max(90, below ? low : high));
  p.style.left = Math.max(8, Math.min(a.left, innerWidth - b.width - 8)) + 'px'; if (tall < b.height) p.style.maxHeight = tall + 'px';
  p.style.top = (below ? Math.min(a.bottom + 6, innerHeight - tall - 8) : Math.max(8, a.top - tall - 6)) + 'px';
}
const outside = e => { const p = document.querySelector('.pop'); if (p && !p.contains(e.target)) closePop(); };
export function closePop() { document.querySelectorAll('#float .pop').forEach(p => { p.anchor?.focus?.({ focusVisible: false }); p.remove(); p.gone?.(); }); document.removeEventListener('pointerdown', outside); }
export function opt(ic, label, small, props = {}) {
  const { on: sel, tag, cls, run } = props;
  return h('button.opt', { role: 'menuitem', class: (sel ? 'on ' : '') + (cls || ''), onclick: () => { closePop(); run?.(); } }, ic && icon(ic, 'sm'),
    h('div', {}, label, tag && h('span.tag2', {}, tag), small && h('small', {}, small)), sel && h('span.tick', {}, icon('check', 'sm')));
}
export function dialog(title, body, acts) {
  closePop();
  const from = document.activeElement, part = from?.closest('section[id]')?.id, name = from?.getAttribute('aria-label');
  const back = () => from?.isConnected ? from : from?.id && document.getElementById(from.id) || name && document.querySelector(`[aria-label="${CSS.escape(name)}"]`) || part && [...document.querySelectorAll(`#${CSS.escape(part)} .btn`)].at(-1);  // the page may have been drawn again meanwhile
  const close = () => d.remove();
  const act = async (a, b) => {  // once, however often it is pressed; an error leaves the dialog and what was typed into it
    if (d.busy) return; d.busy = b.disabled = true; if (a.wait) b.textContent = a.wait;
    try { if (await a.run() !== false && d.isConnected) close(); } catch (e) { if (d.isConnected || !a.wait) toast(e.message, true); } finally { d.busy = b.disabled = false; if (a.wait) b.textContent = a.label; if (d.isConnected && document.activeElement === document.body) b.focus({ focusVisible: false }); }
  };
  const d = h('div.dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': title, onkeydown: e => {
    if (e.key === 'Enter' && e.target.matches('input:not([type=checkbox], [type=radio], [type=range])') && !e.isComposing && !e.defaultPrevented && main.length === 1) { e.preventDefault(); act(acts[0], main[0]); }
  } }, h('div', {}, h('h3', {}, title), body, h('div.acts', {}, h('button.btn', { onclick: close }, acts.length ? 'Cancel' : 'Close'), acts.map(a => h('button.btn', { class: a.cls || 'primary', onclick: e => act(a, e.currentTarget) }, a.label)))));
  const main = [...d.querySelectorAll('.acts .btn')].slice(1);
  const typed = () => [...d.querySelectorAll('textarea, input.keep')].map(x => x.value).join('\n'), first = typed();
  d.close = close;
  d.remove = () => { Element.prototype.remove.call(d); if (!document.querySelector('.dlg')) (back() || null)?.focus({ focusVisible: false }); };  // the keyboard goes on where it was
  d.leave = () => { if (typed() === first || d.sure > Date.now() - 8000) return close(); d.sure = Date.now(); toast('Press Escape again to throw away what you typed.', true); };
  document.getElementById('float').append(d);
  d.querySelector('input,textarea,button')?.focus();
  return d;
}
addEventListener('keydown', e => {
  if (e.isComposing) return;
  const d = [...document.querySelectorAll('.dlg')].at(-1);  // the one in front
  if (e.key === 'Escape') { if (document.querySelector('#float .pop')) closePop(); else if (d?.leave) d.leave(); else d?.remove(); }
  if (e.key === 'Tab' && d) { const l = [...d.querySelectorAll('button, input, select, textarea, summary, a[href]')].filter(x => !x.disabled && x.offsetParent), at = l.indexOf(document.activeElement); if (l.length && (at < 0 || at === (e.shiftKey ? 0 : l.length - 1))) { e.preventDefault(); l.at(e.shiftKey ? -1 : 0).focus(); } }  // Tab stays in the dialog, not in the page behind it
});
