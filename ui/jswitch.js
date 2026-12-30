// Jarvis's switch in the top bar: one click from every page. The little orb beside it shows the same state as the big one on the screen.
import { S, h, get, post, on, fire, toast } from './core.js';

const NS = 'http://www.w3.org/2000/svg', el = (n, a, ...kids) => { const e = document.createElementNS(NS, n); for (const [k, v] of Object.entries(a)) e.setAttribute(k, v); e.append(...kids); return e; };
const orb = () => el('svg', { viewBox: '0 0 26 26', 'aria-hidden': 'true' },
  el('g', { class: 'o' }, el('circle', { cx: 13, cy: 13, r: 11.4, 'stroke-width': 1.5, 'stroke-dasharray': '13 3 5 2.6 19 3 8 3.4 11 3.6' })),
  el('g', { class: 'n' }, el('circle', { cx: 13, cy: 13, r: 7.6, 'stroke-width': 2, 'stroke-dasharray': '3.4 2 9 2.4 5 2 14 2.6 4 3.3', 'stroke-linecap': 'butt' })),
  el('circle', { class: 'c', cx: 13, cy: 13, r: 3.1 }));
const SAYS = { idle: 'Jarvis waits for "Hey Jarvis"', hear: 'Jarvis hears you', think: 'Jarvis thinks', work: 'Jarvis works', speak: 'Jarvis speaks', ask: 'Jarvis waits for your answer', deaf: 'Jarvis has no microphone', shut: 'Jarvis is on, his microphone is closed', start: 'Jarvis is starting' };

export function knob() {
  const j = S.jarvis; if (!j) return null;
  const s = !j.on ? 'off' : j.state === 'idle' && !j.word ? 'shut' : j.state || 'idle';
  return h('button.jsw', { id: 'jarvis-switch', class: (j.on ? 'on ' : '') + (j.moves ? 'moves' : ''), role: 'switch', 'aria-checked': j.on, 'aria-label': 'Jarvis', 'data-s': s, title: j.on ? `${SAYS[s] || 'Jarvis is on'}. Click to switch him off` : 'Switch Jarvis on, then say "Hey Jarvis"', onclick: flip },
    h('span.jorb', {}, orb()), h('b', {}, 'Jarvis'), h('span.switch', { class: j.on ? 'on' : '' }));
}
async function flip() {
  const j = S.jarvis, want = !j.on; Object.assign(j, { on: want, state: want ? 'start' : 'off' }); fire('jarvis-switch');  // it moves with the click; the microphone needs a moment
  try { await post('jarvis', { do: 'on', on: want }); await load(); if (want && S.jarvis.note) toast(S.jarvis.note, true); } catch (e) { Object.assign(j, { on: !want, state: 'idle' }); fire('jarvis-switch'); toast(e.message, true); }
}
const load = async () => { const d = await get('jarvis'); S.jarvis = { on: d.on, state: d.state, word: d.word, moves: d.moves, note: d.note }; fire('jarvis-switch'); };
on('jarvis', d => { const j = S.jarvis; if (!j) return; let new_ = false; for (const k of ['on', 'state', 'word', 'moves']) if (k in d && j[k] !== d[k]) { j[k] = d[k]; new_ = true; } if (new_) fire('jarvis-switch'); });
on('online', () => load().catch(() => {}));
load().catch(() => {});
