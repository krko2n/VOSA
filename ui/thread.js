// The conversation: messages, live updates, the message box and the row of pickers under it.
import { S, h, icon, get, post, on, fire, toast, guardErr, pop, closePop, opt, dialog, when, K, model, actions } from './core.js';
import { block, grow as growText, question, markdown, withSources } from './blocks.js';
import './parts.js';
import { patch, own, rise, fade } from './smooth.js';
import { pulse, line, goBack } from './live.js';

export const PERMS = [['auto', 'Auto', 'a safety check decides what runs; rarely asks', 'shield'], ['manual', 'Manual', 'asks before edits and most commands', 'user'],
  ['accept', 'Accept edits', 'edits and deletes project files without asking', 'pen'], ['plan', 'Plan', 'explores, then shows a plan before it edits', 'book'],
  ['yolo', 'YOLO', 'runs even dangerous commands; protected things still ask', 'bolt']];
export const permOf = c => c?.perm || S.perm[c?.mode || S.mode];

let opening = 0, asked = 0; const turned = new Set();  // chats in which an answer began, got its model or ended
/** What the person opened or picked in an answer is known to the window only: it stays when the answer comes anew from the server, for example at its end. */
const keepOpen = (was, now) => { for (const o of was) if (o.id && ('open' in o || 'sel' in o)) { const b = now.find(x => x.id === o.id); if (b) { b.open = o.open; b.sel = o.sel; } } return now; };
// While the list of messages is on its way, the answer goes on. What the window heard meanwhile is put on top; else a question that is asked in that moment never shows.
const heard = new Set(), hear = (kind, d) => { for (const l of heard) l.push([kind, structuredClone(d)]); };
async function fresh(id) {
  const late = [], no = ++asked; heard.add(late);
  let all; try { all = await get('messages', { chat: id }); } finally { heard.delete(late); }
  for (const [kind, d] of late) {
    const m = !ended.has(d.message) && all.find(x => x.id === d.message); if (!m) continue;
    const b = m.blocks?.find(x => x.id === (d.block?.id ?? d.id));
    if (kind === 'turn') m.meta = d.meta;
    else if (kind === 'blocks') m.blocks = d.blocks;
    else if (kind === 'block') { if (b) Object.assign(b, d.block); else m.blocks.push(d.block); }
    else if (b && d.at <= b.text.length && d.at + d.text.length > b.text.length) { b.text = b.text.slice(0, d.at) + d.text; if (d.seconds != null) b.seconds = d.seconds; }  // the list may have these words already
  }
  if (S.chat?.id === id) {
    if (S.msgs.no > no) return S.msgs;  // a later question was answered first: this list is older than the one on screen
    keepOpen(S.msgs.flatMap(m => m.blocks), all.flatMap(m => m.blocks));
  }
  all.no = no; return all;
}
export async function openChat(id, seq) {
  const my = ++opening, was = S.chat, view = S.view; let now, msgs;
  do {  // an answer that begins or ends while the chat is on its way is not in what came: the window would never show it, or show it at work for ever
    turned.delete(id); [now, msgs] = await Promise.all([get('chat', { id }), fresh(id)]);
    if (my !== opening || S.chat !== was || S.view !== view) return;  // another chat or page was opened meanwhile
  } while (turned.has(id));
  if (!now) throw new Error('This chat was deleted.');
  S.view = 'chat'; S.chat = S.chats.find(c => c.id === id) || now; S.mode = S.chat.mode = now.mode; S.msgs = known(msgs); S.chat.state = now.state;
  if (typeof S.chat.extra === 'string') S.chat.extra = JSON.parse(S.chat.extra || '{}');
  S.live = ['working', 'needs you'].includes(now.state) ? msgs.findLast(m => m.role === 'assistant')?.id ?? null : null;  // it may be at work already
  fire('render'); fire('chat-open'); await null;  // a chat opens at its end; the jump comes after that
  const el = seq && document.querySelector(`[data-seq="${seq}"]`);
  if (el) { el.scrollIntoView({ block: 'center' }); atEnd(document.getElementById('scroll')); el.animate([{ background: '#2E2E2E' }, { background: 'transparent' }], 1600); }
}
/** Is the reader at the end? Then a picture that loads keeps him there. Asked right after a jump too: the scroll event comes a frame later, and a picture that is quicker pulled him back to the end. */
const atEnd = sc => { sc._follow = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80; };
// What did not change since the last look keeps its objects, what the reader opened stays open, and with them its place on the screen (see drawn).
const known = all => { const old = new Map(S.msgs.map(m => [m.id, m])), out = all.map(m => { const o = old.get(m.id); for (const b of o?.blocks || []) if (b.open) { const n = m.blocks.find(x => x.id === b.id); if (n) n.open = true; } return o && JSON.stringify(o) === JSON.stringify(m) ? o : m; }); out.no = all.no; return out; };
const PLAIN = new Set(['text', 'think', 'step', 'plan', 'note', 'error', 'saved', 'file', 'mention']);  // drawn from their own words only
/** A message for the whole picture. One that stands there already as it is gets a stand-in, so a toggle or a new message in a chat of 300 messages does not draw all of them again. The last one counts as another: only there an empty answer offers "Answer again". */
function drawn(m, there) {
  const make = () => m.role === 'user' ? mine(m) : turn(m); if (S.live === m.id || !m.blocks.every(b => PLAIN.has(b.type))) return make();
  const sig = JSON.stringify(m) + (m === S.msgs.at(-1)), old = there?.get(m.id); if (old && old._sig?.[0] === m && old._sig[1] === sig) { const s = document.createElement(old.nodeName); s.dataset.id = m.id; s._same = true; return s; }
  const el = make(); el._sig = [m, sig]; return el;
}
const mine = m => h('div.mine', { 'data-seq': m.seq, 'data-id': m.id }, m.text, m.blocks.some(b => b.type === 'file' || b.type === 'mention') ? h('div.files-row', { style: 'padding:8px 0 0' }, m.blocks.filter(b => b.type === 'file' || b.type === 'mention').map(fchip)) : null,
  h('button.back', { title: 'Go back to before this message', 'aria-label': 'Go back to before this message', onclick: () => goBack(m) }, icon('refresh', 'sm')));
const fchip = (f, gone) => h('span.fchip', { style: 'background:var(--raise)' }, f.kind === 'image' ? h('img', { src: '/api/raw?path=' + encodeURIComponent(f.path), alt: '' }) : icon(({ audio: 'music', video: 'video' })[f.kind] || 'canvas', 'sm'), h('span', {}, f.name), typeof gone === 'function' && h('button', { 'aria-label': 'Remove ' + f.name, onclick: gone }, icon('close', 'xs')));

function turn(m) {
  const t = m.meta || {}, live = S.live === m.id;
  const el = h('div.turn', { 'data-seq': m.seq, 'data-id': m.id, 'data-live': live ? '1' : null },
    t.name && h('div.meta', {}, h('b', {}, t.name), t.auto ? h('span', { title: 'More about this in Settings, Auto' }, `, picked by Auto${t.why ? ': ' + t.why : ''}`) : '', t.speed ? `, ${t.speed} tokens/s` : ''));
  let steps = null;
  for (const b of m.blocks) {
    if (b.type === 'question' && b.slot === 'dock' && b.answer == null) continue;
    const e = withSources(t.sources, () => block(b, { message: m }));
    if (b.type === 'step' || b.type === 'saved') { if (!steps) el.append(steps = h('div.steps')); steps.append(e); } else { steps = null; el.append(e); }
  }
  const again = act('refresh', 'Answer again', () => { const q = [...S.msgs].reverse().find(x => x.role === 'user' && x.seq < m.seq); if (m.text) post('feedback', { message: m.id, again: true, model: t.model }); const w = q?.blocks.find(b => b.type === 'flow'); if (q) send(q.text, q.blocks.filter(b => b.type === 'file'), w ? { ...w, type: undefined } : null); });
  if (!live && !m.text && m.seq === S.msgs.at(-1)?.seq && m.blocks.every(b => ['think', 'step', 'note', 'error'].includes(b.type))) el.append(h('div.msg-acts', {}, again));  // it failed, was stopped or came out empty
  if (!live && m.text) el.append(h('div.msg-acts', {},
    act('clip', 'Copy', () => { navigator.clipboard.writeText(m.text); toast('Copied'); }),
    [[true, 'Good answer'], [false, 'Bad answer']].map(([v, label]) => { const b = act('thumbup', label, () => { const now = S.msgs.find(x => x.id === m.id) || m; t.rated = m.meta.rated = now.meta.rated = t.rated === v ? null : v; post('feedback', { message: m.id, good: t.rated, model: t.model }); redraw(m.id); }); b.setAttribute('aria-pressed', t.rated === v); b.classList.toggle('on', t.rated === v); if (!v) b.classList.add('down'); return b; }),
    again,
    act('branch', 'Branch from here', guardErr(async () => { const c = await post('branch', { chat: S.chat.id, seq: m.seq }); openChat(c.id); toast('New branch. The first chat is unchanged.'); })),
    act('wave', 'Read aloud', () => fire('speak', m))));
  if (live) el.append(pulse(m));
  return el;
}
const act = (ic, label, run) => h('button', { title: label, 'aria-label': label, onclick: e => { if (e.detail < 2) run(); } }, icon(ic, 'sm'));  // a double click must not ask twice or make two branches

export function thread() {
  const there = S.jump === false ? new Map([...document.getElementById('thread')?.children || []].map(e => [e.dataset.id, e])) : null;
  const col = h('div.column.thread', { id: 'thread' }, S.msgs.map(m => drawn(m, there)));
  const sc = h('div.scroll', { id: 'scroll' }, col);
  if (S.jump !== false) queueMicrotask(() => { const s = document.getElementById('scroll'); if (s) s.scrollTop = s.scrollHeight; });
  // a picture or video has its height only after loading: whoever is at the end stays at the end, whoever reads further up is left alone
  sc._follow = S.jump !== false; const down = () => { if (sc._follow) sc.scrollTop = sc.scrollHeight; };
  sc.addEventListener('scroll', () => atEnd(sc), { passive: true });
  sc.addEventListener('load', down, true); sc.addEventListener('loadedmetadata', down, true);
  return [sc, h('div.column.dock', { id: 'dock' }, h('div', { id: 'dock-asks' }, dockAsk()), line(), composer(S.mode === 'code' ? 'Tell the agent what to change next' : 'Reply'))];
}
const dockAsk = () => S.msgs.flatMap(m => m.blocks).filter(b => b.type === 'question' && b.slot === 'dock' && b.answer == null && !b.gone).map(b => question(b, false));

// a new block of a running answer comes in with a short move; single words only fade
const enter = el => el.nodeType === 1 && (el.closest('.answer') ? fade(el) : el.closest('svg, table, .detail') || rise(el, 6));
const toEnd = () => { const s = document.getElementById('scroll'); if (s) s.scrollTop = s.scrollHeight; };
let raf = {};
function redraw(id) {
  if (raf[id]) return;
  raf[id] = requestAnimationFrame(() => {
    delete raf[id]; const m = S.msgs.find(x => x.id === id), old = document.querySelector(`.turn[data-id="${id}"]`), sc = document.getElementById('scroll');
    if (!m || !old) return;
    const end = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80;
    patch(old, turn(m), S.live === id ? enter : null); if (end) sc.scrollTop = sc.scrollHeight;
    const box = document.getElementById('dock-asks'); if (box) patch(box, h('div', { id: 'dock-asks' }, dockAsk()), rise);
  });
}
// Only the words or the state of blocks that are on screen changed: those are drawn again, not the whole answer.
let soft = {};
function touch(m, id) {
  if (raf[m.id]) return;
  if (soft[m.id]) return void soft[m.id].add(id);
  soft[m.id] = new Set([id]);
  requestAnimationFrame(() => {
    const ids = soft[m.id]; delete soft[m.id]; if (raf[m.id]) return;
    const el = document.querySelector(`.turn[data-id="${m.id}"]`), sc = document.getElementById('scroll'), now = S.msgs.find(x => x.id === m.id); if (!el || !now) return;
    const end = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80, how = S.live === m.id ? enter : null; el._sig = null;
    for (const i of ids) {
      const b = now.blocks.find(x => x.id === i), old = b && el.querySelector(`[data-b="${CSS.escape(i)}"]`); if (!old) return redraw(m.id);
      withSources(now.meta?.sources, () => b.type === 'text' ? growText(old, b, how) : patch(old, block(b, { message: now }), how));
    }
    if (end) sc.scrollTop = sc.scrollHeight;
  });
}
/** A new block at the end of a running answer goes in alone: the 400 steps before it are not drawn again. False when the whole turn has to be drawn. */
function added(m, b) {
  const el = S.live === m.id && !raf[m.id] && document.querySelector(`.turn[data-id="${m.id}"]`), foot = el && el.lastElementChild, sc = document.getElementById('scroll');
  if (!foot || foot.id !== 'pulse') return false;
  const last = m.blocks.at(-2), step = b.type === 'step', was = foot.previousElementSibling; if (!last || !was || (was.matches('.steps') ? was.lastElementChild : was)?.dataset.b !== last.id) return false;  // the one before is not there yet
  const end = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80, e = withSources(m.meta?.sources, () => block(b, { message: m })); el._sig = null;
  if (step && was.matches('.steps')) { was.append(e); enter(e); } else { const x = step ? h('div.steps', {}, e) : e; foot.before(x); enter(x); }
  if (end) sc.scrollTop = sc.scrollHeight; return true;
}
const LIGHT = new Set(['text', 'think', 'step', 'plan']);
on('block', d => { hear('block', d); const m = d.chat === S.chat?.id && S.msgs.find(x => x.id === d.message); if (!m) return; const i = m.blocks.findIndex(b => b.id === d.block.id); if (i < 0) { m.blocks.push(d.block); if (LIGHT.has(d.block.type) && added(m, d.block)) return; } else { const same = m.blocks[i].type === d.block.type; Object.assign(m.blocks[i], d.block); if (same && LIGHT.has(d.block.type)) return touch(m, d.block.id); } redraw(m.id); });
on('blocks', d => { hear('blocks', d); const m = d.chat === S.chat?.id && S.msgs.find(x => x.id === d.message); if (m) { m.blocks = keepOpen(m.blocks, d.blocks); redraw(m.id); } });
on('delta', d => { hear('delta', d); const m = d.chat === S.chat?.id && S.msgs.find(x => x.id === d.message), b = m && m.blocks.find(x => x.id === d.id); if (!b) return; if (d.at > b.text.length) return heal(); b.text = b.text.slice(0, d.at) + d.text; if (d.seconds != null) b.seconds = d.seconds; touch(m, b.id); });
/** The open chat as the server has it now: after a lost connection, or when words of a running answer are missing. */
let healing = false;
const heal = guardErr(async () => {
  const id = S.view === 'chat' && S.chat?.id; if (!id || healing) return; healing = true;
  try { const [now, msgs] = await Promise.all([get('chat', { id }), fresh(id)]); if (S.chat?.id !== id || !now) return; S.msgs = known(msgs); S.live = ['working', 'needs you'].includes(now.state) ? msgs.findLast(m => m.role === 'assistant')?.id ?? null : null; const s = document.getElementById('scroll'), end = s && s.scrollHeight - s.scrollTop - s.clientHeight < 80; fire('render'); if (end) toEnd(); } finally { healing = false; }
});
on('online', async () => { await heal(); if (S.chat) fire('chat-open'); });
const ended = new Set();  // a short turn can end before its send call returns
on('turn', async d => {
  if (d.state === 'end') ended.add(d.message); turned.add(d.chat);
  if (d.chat !== S.chat?.id) return;
  if (d.state === 'start') { S.live = d.message; if (!S.msgs.some(x => x.id === d.message)) { const id = S.chat.id, all = await fresh(id); if (S.chat?.id === id) { S.msgs = known(all); fire('render'); toEnd(); } } }
  if (d.state === 'model') { hear('turn', d); const m = S.msgs.find(x => x.id === d.message); if (m) { m.meta = d.meta; redraw(m.id); } }
  if (d.state === 'end') { if (S.live === d.message) S.live = null; const id = S.chat.id, all = await fresh(id); if (S.chat?.id === id) { S.msgs = known(all); redraw(d.message); fire('chat-open'); } }
  sendButton();
});
const back = text => { S.text = [text, S.text].filter(Boolean).join('\n'); };  // before what was written meanwhile
on('say', async text => { if (!await send(text)) { back(text); fire('render'); } });

/** Whether it went out. What did not goes back into the message box. */
export const send = async (text, files = [], flow = null, now = false, night) => { const sent = {}; await guardErr(deliver)(sent, text, files, flow, now, night); return !!sent.yes && sent.id; };
const deliver = async (sent, text, files, flow, now, night) => {
  let id = S.view === 'chat' && S.chat?.id;
  if (!id) {
    const pick = d => ({ mode: S.mode, model: d.model || 'auto', perm: d.perm || null, thinking: d.thinking || 'low', ctx: d.ctx || 0, folder: d.folder || null, project: d.project || null, persona: d.persona || null });
    const view = S.view, was = S.chat, first = pick(S.draft), still = () => S.view === view && S.chat === was; let c = await post('chat', first);
    if (still()) { const now = pick(S.draft), late = Object.keys(now).filter(k => now[k] !== first[k]); if (late.length) c = await post('chat', { id: c.id, ...Object.fromEntries(late.map(k => [k, now[k]])) }); }  // chosen while the chat was made
    if (!S.chats.some(x => x.id === c.id)) S.chats.unshift(c);
    id = c.id; if (still()) { S.chat = c; S.view = 'chat'; S.msgs = []; S.live = null; S.draft = {}; }  // else he went on to something else meanwhile
  }
  sent.id = id;
  const r = await post('send', { chat: id, text, files, flow, now, night }); sent.yes = true; if (S.view !== 'chat' || S.chat?.id !== id) return;  // he looks at another chat by now
  if (!r.message) { fire('render'); document.querySelector('.composer textarea')?.focus(); return; }  // it waits in line, or the running answer reads it
  S.live = ended.has(r.message) ? null : r.message; const all = await fresh(id); if (S.chat?.id !== id) return; S.msgs = known(all); if (ended.has(r.message)) S.live = null;
  fire('render'); toEnd(); document.querySelector('.composer textarea')?.focus();
};
export const flow = (name, label, ic, more) => { S.flow = { flow: name, label, icon: ic, ...more }; fire('render'); document.querySelector('.composer textarea')?.focus(); };

// ---------- message box ----------
const persona = () => S.view === 'chat' && S.chat ? S.chat.extra?.persona : S.draft.persona;
export function composer(ph) {
  const ta = h('textarea', { rows: 1, placeholder: ph, 'aria-label': 'Message', value: S.text || '', oninput: () => { S.text = ta.value; grow(); sendButton(); }, onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if ((S.text || '').trim() || S.files.length) go(e.ctrlKey); } },
    onpaste: e => { const f = [...e.clipboardData.files]; if (f.length && !e.clipboardData.getData('text/plain').trim()) { e.preventDefault(); upload(f); } } });
  const grow = () => { ta.style.height = 'auto'; ta.style.height = ta.scrollHeight + 'px'; };
  setTimeout(grow);
  const box = h('div.composer', {},
    h('div.files-row', { id: 'files', hidden: !S.files.length && !S.adding }, S.files.map((f, i) => fchip(f, () => { S.files.splice(i, 1); fire('render'); })), S.adding ? h('span.fchip', { id: 'adding' }, h('span.spin'), h('span', {}, S.adding)) : null), S.flow && h('div.files-row', {}, h('span.fchip', { id: 'flow' }, icon(S.flow.icon || 'book', 'sm'), h('span', {}, S.flow.label), h('button', { 'aria-label': 'Cancel ' + S.flow.label, onclick: () => { S.flow = null; fire('render'); } }, icon('close', 'xs')))), persona() && h('div.files-row', {}, h('span.fchip', { id: 'persona' }, icon('user', 'sm'), h('span', {}, 'Answers as ' + persona()), h('button', { 'aria-label': `Stop answering as ${persona()}`, onclick: async () => { await setChat({ persona: null }); document.querySelector('.composer textarea')?.focus(); } }, icon('close', 'xs')))), ta,
    h('div.bar', {}, h('button.round', { title: 'Attach files', 'aria-label': 'Attach files', onclick: () => { const i = h('input', { type: 'file', multiple: true, id: 'filepick', onchange: () => { upload([...i.files]); i.remove(); }, style: 'display:none' }); document.body.append(i); i.click(); } }, icon('plus')),
      S.mode === 'chat' ? [tool('web', 'globe', 'Web'), tool('desktop', 'desktop', 'Desktop')] : h('button.tool', { id: 'planfirst', class: permOf(cur()) === 'plan' ? 'on' : '', 'aria-pressed': permOf(cur()) === 'plan', onclick: () => flip('plan') }, 'Plan first'),
      S.mode === 'code' && h('button.tool', { id: 'night', class: S.night ? 'on' : '', 'aria-pressed': !!S.night, title: 'A long job without you: no time limit, and every permission is given before it starts', onclick: () => { S.night = !S.night; fire('render'); } }, icon('clock', 'sm'), 'Night job'),
      h('div.spacer'), h('button.round', { id: 'dictate', title: 'Dictate', 'aria-label': 'Dictate', onclick: () => fire('dictate') }, icon('mic')), h('button.round', { id: 'halt', title: 'Stop', 'aria-label': 'Stop', hidden: true, onclick: () => post('stop', { chat: S.chat.id }) }, icon('stop')), h('button.round.fill', { id: 'send', onclick: e => { if (e.detail < 2) go(e.ctrlKey); } })));
  setTimeout(sendButton);
  own(box, [ph, S.mode, S.night, S.files, S.adding, S.flow, persona(), S.switches.web, S.switches.desktop, permOf(cur())], () => { const t = box.querySelector('textarea'); if (t.value !== (S.text || '')) { t.value = S.text || ''; grow(); } sendButton(); });
  return [box, h('div.under', { id: 'under' }, pickers())];
}
const tool = (key, ic, label) => h('button.tool', { class: S.switches[key] ? 'on' : '', 'aria-pressed': !!S.switches[key], onclick: () => { S.switches[key] = !S.switches[key]; post('settings', { switch: { [key]: S.switches[key] } }); fire('render'); } }, icon(ic, 'sm'), label);
function sendButton() {
  const b = document.getElementById('send'); if (!b) return;
  const busy = S.live && S.view === 'chat', has = (S.text || '').trim() || S.files.length;
  const [ic, label] = busy && !has ? ['stop', 'Stop'] : has ? ['up', busy ? 'Send after this answer (Ctrl+Enter: now)' : 'Send'] : ['wave', 'Voice call'];
  const t = document.querySelector('.composer textarea'), halt = document.getElementById('halt'); halt.hidden = !(busy && has); t.dataset.ph ??= t.placeholder; t.placeholder = busy ? 'Write the next message, or change the running answer with Ctrl+Enter' : t.dataset.ph;
  if (b.dataset.k !== ic) { b.dataset.k = ic; b.replaceChildren(icon(ic)); } if (b.title !== label) { b.title = label; b.setAttribute('aria-label', label); }
}
let sending = null, waits = false, loading = null;
const parked = {}; on('chat-open', () => { const p = parked[S.chat?.id]; if (!p) return; delete parked[S.chat.id]; p(); });  // what did not go out waits in its own chat
const go = guardErr(async now => {
  if (waits) return;  // two quick presses of Enter are one
  if (sending) {
    if (!(S.text || '').trim() && !S.files.length) return;
    const at = S.view === 'chat' && S.chat?.id; waits = true; const id = await sending.finally(() => { waits = false; });
    if (!id || S.view !== 'chat' || S.chat?.id !== (at || id) || !(S.text || '').trim() && !S.files.length) return;  // it failed, or he is somewhere else: the words stay in the box
  }
  if (loading) { waits = true; const all = await loading; waits = false; if (!all) return; }  // a file that did not arrive: nothing goes out without it
  const t = (S.text || '').replace(/^\s*\n/, '').trimEnd().replace(/^\s+(?=.*$)/, ''), busy = S.live && S.view === 'chat';
  if (busy && !t && !S.files.length) return post('stop', { chat: S.chat.id });
  if (!t && !S.files.length) return fire('call');
  if (!S.models.length) return toast('There is no language model yet. Open Models and press Get a new model.', true);  // the words stay in the box
  const night = S.night && S.mode === 'code' && !busy ? await actions.night() : undefined;
  const f = S.files, w = S.flow, n = S.night, at = S.view === 'chat' && S.chat?.id; S.text = ''; S.files = []; S.flow = null; S.night = false; fire('render');
  sending = send(t, f, w, busy && now === true, night); const ok = await sending; sending = null;
  const again = () => { back(t); S.files = [...f, ...S.files]; S.flow ??= w; S.night ||= n; fire('render'); };
  if (!ok) at && (S.view !== 'chat' || S.chat?.id !== at) ? parked[at] = again : again();
});
/** Files that are being copied show as a chip, and Enter waits until they are here. */
export const upload = files => {
  if (!files.length) return; const fd = new FormData(); files.forEach(f => fd.append('f', f, f.name)); const before = loading; S.adding = files.length > 1 ? `Adding ${files.length} files` : `Adding ${files[0].name}`; fire('render');
  const one = guardErr(async () => { S.files.push(...await post('upload', fd)); return true; })(), all = Promise.all([before ?? true, one]).then(x => x.every(Boolean)); loading = all;
  all.then(() => { if (loading === all) { loading = null; S.adding = ''; } fire('render'); }); return one;
};
// Files can be dropped anywhere in a window that has a message box; dragged words go where Windows puts them.
const drops = e => [...e.dataTransfer?.types || []].includes('Files') && !e.defaultPrevented && document.querySelector('.composer'), unmark = () => document.querySelector('.composer.drop')?.classList.remove('drop');
addEventListener('dragover', e => { const box = drops(e); if (box) { e.preventDefault(); box.classList.add('drop'); } });
addEventListener('dragleave', e => { if (!e.relatedTarget) unmark(); });
addEventListener('drop', e => {
  if (!drops(e)) return; e.preventDefault(); unmark();
  const dirs = [...e.dataTransfer.items].filter(i => i.webkitGetAsEntry?.()?.isDirectory).length, files = [...e.dataTransfer.files].filter((_, n) => !e.dataTransfer.items[n]?.webkitGetAsEntry?.()?.isDirectory);
  if (dirs) toast('A folder cannot be attached. Drop its files, or choose it under the message box to work in it.', true); upload(files);
});

// ---------- pickers under the message box ----------
export const setChat = guardErr(async f => {
  if (S.view === 'chat' && S.chat) {
    const c = S.chat, began = S.msgs.find(m => m.id === S.live)?.meta?.model, later = ['model', 'thinking', 'ctx', 'persona'].some(k => k in f) || 'folder' in f && c.folder && f.folder !== c.folder;
    Object.assign(c, await post('chat', { id: c.id, ...f })); if (began && later) toast('This counts from your next message. The running answer goes on as it began.');
  } else Object.assign(S.draft, f);
  fire('render');
});
const cur = () => S.view === 'chat' && S.chat ? S.chat : { ...S.draft, mode: S.mode, extra: {} };
/** Plan first and YOLO on and off again: back to the mode that was there before, not to the one Code starts in. */
const before = {}, flip = m => { const c = cur(), k = c.id || ''; if (permOf(c) === m) return setChat({ perm: before[k] || null }); before[k] = c.perm; return setChat({ perm: m }); };
function pickers() {
  const c = cur(), auto = !c.model || c.model === 'auto', last = [...S.msgs].reverse().find(m => m.meta?.model), id = auto ? (S.view === 'chat' && last?.meta.model) || S.auto[S.mode] : c.model;
  const p = PERMS.find(x => x[0] === permOf(c)), used = c.extra?.used || 0, size = c.ctx || c.extra?.ctx_now || S.ctxFor?.[c.model] || S.ctx, pc = Math.round(100 * used / size);
  const short = (model(id)?.name || id || 'no model yet').replace(/ (80B|119B|320B)?(-A3B)?$/, '').replace('35B-A3B', '35B');
  const folder = c.folder || S.output + '\\';
  return [h('button.pick', { id: 'pick-model', onclick: e => modelMenu(e.currentTarget, c, auto, id) }, auto && 'Auto ', h('b', {}, short), c.thinking && c.thinking !== 'low' ? ', thinking ' + c.thinking : '', icon('down', 'xs')),
    h('button.pick', { id: 'pick-perm', class: p[0] === 'yolo' ? 'yolo' : '', 'data-mode': p[0], onclick: e => permMenu(e.currentTarget, c) }, icon(p[3], 'sm'), h('b', {}, p[1]), icon('down', 'xs')),
    S.mode === 'code' && h('button.pick', { id: 'yolo', role: 'switch', 'aria-checked': p[0] === 'yolo', onclick: () => flip('yolo') }, 'YOLO', h('span.switch', { class: p[0] === 'yolo' ? 'orange' : '' })),
    S.mode === 'code' && h('span.pick', {}, 'Subagents ', h('b', {}, S.msgs.flatMap(m => m.blocks).filter(b => b.sub).length)),
    h('button.pick', { id: 'pick-ctx', class: pc >= 90 ? 'warn' : '', onclick: e => ctxMenu(e.currentTarget, c, id, size) }, 'Context ', pc >= 90 ? h('b', {}, pc + '%') : pc + '%', ` of ${K(size)}`), h('span.spacer'),
    S.mode === 'chat' && h('button.pick', { id: 'pick-visual', onclick: e => pop(e.currentTarget, [['rich', 'Rich', 'charts, sliders, quizzes and checklists where they help'], ['simple', 'Simple', 'mostly plain text']].map(([v, t, n]) => opt(null, t, n, { on: S.visual === v, run: () => { S.visual = v; post('settings', { visual: v }); fire('pickers'); } })), 320) }, 'Visual answers ', h('b', {}, S.visual === 'simple' ? 'Simple' : 'Rich'), icon('down', 'xs')),
    h('button.pick', { id: 'pick-folder', title: folder, onclick: e => folderMenu(e.currentTarget, c) }, icon('folder', 'sm'), h('span.path', {}, folder)),
    S.mode === 'code' && S.tree?.branch && h('span.pick', {}, icon('branch', 'sm'), S.tree.branch)];
}
on('pickers', () => { const u = document.getElementById('under'); if (u) patch(u, h('div.under', { id: 'under' }, pickers())); });
function modelMenu(a, c, auto, id) {
  const lv = c.thinking || 'low';
  pop(a, [opt('sliders', 'Auto', 'picks the model for each task', { on: auto, run: () => setChat({ model: 'auto' }) }), h('hr'),
    S.models.map(m => h('div.optrow', {}, opt(null, m.name, m.job || m.good, { on: !auto && id === m.id, tag: m.uncensored ? 'abliterated' : null, run: () => setChat({ model: m.id }) }), actions.info?.(m.id))), h('hr'), h('div.cap', {}, 'Thinking'),
    h('div.seg', { style: 'margin:0 8px 6px;background:var(--raise)' }, ['off', 'low', 'medium', 'high'].map(x => h('button', { class: lv === x ? 'on' : '', onclick: () => { closePop(); setChat({ thinking: x }); } }, x[0].toUpperCase() + x.slice(1))))], 340);
}
function permMenu(a, c) {
  pop(a, [PERMS.map(([id, n, s, ic]) => opt(ic, n, s, { on: permOf(c) === id, tag: id === 'auto' ? 'recommended' : null, cls: id === 'yolo' ? 'orange' : '', run: () => setChat({ perm: id }) })), h('hr'),
    opt('gear', 'Set it per module in Settings', null, { run: () => fire('view', 'settings:permissions') })], 400);
}
const ctxMenu = guardErr(async (a, c, id, size) => { const lim = await get('limits', { model: id }); pop(a, ctxSlider(id, lim, size, v => setChat({ ctx: v }), c), 380); });
export function ctxSlider(id, lim, size, set, c) {
  const lo = 12, hi = Math.log2(lim.train), pos = v => (Math.log2(v) - lo) / (hi - lo) * 100, val = p => { const v = Math.round(2 ** (lo + (hi - lo) * p / 100) / 1024) * 1024; return Math.min(v, lim.train); };
  const out = h('b', {}, K(size)), zone = h('span.t3'), say = v => { out.textContent = K(v); zone.textContent = v <= lim.fast ? 'fast, in graphics memory' : v <= lim.max ? 'slower, uses RAM' : 'does not fit on this PC'; r.style.setProperty('--v', pos(v) + '%'); r.setAttribute('aria-valuetext', `${out.textContent}, ${zone.textContent}`); };
  const r = h('input', { type: 'range', id: 'ctx-range', min: 0, max: 100, step: .1, value: pos(size), 'aria-label': 'Context size', oninput: () => say(val(+r.value)), onchange: () => { const v = Math.min(val(+r.value), lim.max); r.value = pos(v); say(v); set(v); },
    onkeydown: e => { const k = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key]; if (!k) return; e.preventDefault(); const now = val(+r.value), v = Math.max(4096, Math.min(now + k * Math.max(1024, 2 ** Math.floor(Math.log2(now) - 3)), lim.max)); r.value = pos(v); say(v); set(v); } });  // a tenth of a percent is less than the 1K it is rounded to: with the arrow keys it never moved
  say(size);
  return h('div', { style: 'padding:8px 10px' }, h('div', { style: 'display:flex;gap:8px;font-size:14.5px;margin-bottom:8px' }, 'Context', out, zone), r,
    h('div.zones', {}, h('i', { style: `width:${pos(lim.fast)}%` }), h('i', { style: `width:${pos(lim.max) - pos(lim.fast)}%` }), h('i', { style: 'flex:1' })),
    h('div', { style: 'display:flex;justify-content:space-between;gap:8px;font-size:13px;color:var(--text-3)' }, h('span', {}, '4K'), h('span', {}, `fits ${K(lim.max)}`), h('span', {}, `limit ${K(lim.train)}`)),
    c?.id && h('button.btn', { style: 'margin-top:12px', onclick: guardErr(async () => { closePop(); toast('Compacting'); await post('compact', { chat: c.id }); toast('Older messages are now a summary'); }) }, 'Compact older messages'));
}
function folderMenu(a, c) {
  pop(a, [h('div.cap', {}, 'Work in'), opt('folder', 'A new folder in Output', 'named after the chat', { on: !c.folder, run: () => setChat({ folder: null }) }), S.projects.map(p => opt('layers', p.name, p.folder, { on: c.project === p.id, run: () => setChat({ project: p.id, folder: p.folder }) })), h('hr'),
    opt('folder', 'Pick another folder', 'on the SSD', { run: () => { S.pickedFolder = x => { const e = document.getElementById('folder-path'); if (e) e.value = x; }; const i = h('input.field', { id: 'folder-path', placeholder: 'E:\\my-project' }), look = h('button.btn', { style: 'margin-top:8px', onclick: () => window.chrome?.webview?.postMessage('folder') }, icon('folder', 'sm'), 'Browse'); dialog('Work in this folder', [h('p.t2', {}, 'The agent may read and change files in this folder. Folders on the C: drive are not opened to agents.'), h('label', {}, 'Folder'), i, look], [{ label: 'Use this folder', run: () => setChat({ folder: i.value.trim() }) }]); } }),
    S.mode === 'code' && c.id && S.tree?.branch && opt('branch', 'New worktree', 'a separate copy on its own branch', { run: guardErr(async () => { const make = async sure => { const r = await post('worktree', { chat: c.id, sure }); if (r.open) return void dialog('Some changes are not committed', h('p.t2', {}, `The new copy starts from the last commit. ${r.open === 1 ? 'One change in this folder is' : `${r.open} changes in this folder are`} not committed, so ${r.open === 1 ? 'it stays' : 'they stay'} here and will be missing in the copy. Commit first if you need them there.`), [{ label: 'Go on without them', run: () => make(true) }]); toast(`Now working on the branch ${r.branch}`); fire('chat-open'); }; await make(); }) }),
    c.folder && c.id && opt('external', 'Show in Explorer', null, { run: guardErr(() => post('reveal', { path: c.folder })) })], 380);
}
window.chrome?.webview?.addEventListener('message', e => { if (typeof e.data === 'string' && e.data.startsWith('folder ')) S.pickedFolder?.(e.data.slice(7)); });
on('rewound', d => { if (S.chat?.id === d.chat) openChat(d.chat); });  // the server took words out of the chat that were not meant for Jarvis
