// What happens while an answer is running: the progress line, the card when it looks stuck, messages in line, and going back.
import { S, h, icon, get, post, on, fire, toast, guardErr, dialog } from './core.js';
import { drawers, inline } from './blocks.js';
import { patch, own, rise } from './smooth.js';

S.pulse = {}; S.waiting = [];
const n = x => x.toLocaleString('en-US'), span = s => s < 100 ? `${s} s` : `${Math.round(s / 6) / 10} min`;
const DOES = { write_file: 'Writing a file', edit_file: 'Writing a change', canvas: 'Writing a page', update_plan: 'Writing the plan', subagent: 'Giving a task to a helper' };
/** One quiet line under a running answer: what it does, how far it is and for how long. */
export function pulse(m) {
  const p = S.pulse[S.chat?.id], d = p && p.message === m.id ? p : { phase: 'wait', seconds: 0 };
  let text = 'Working', part = null;
  if (d.phase === 'loading') { text = `Loading ${d.name}, ${span(d.seconds)}` + (d.usual ? ` of about ${span(Math.round(d.usual))}` : ''); part = d.usual ? Math.min(.97, d.seconds / d.usual) : null; }
  else if (d.phase === 'reading') { const all = (d.total || 0) - (d.cached || 0), done = (d.done || 0) - (d.cached || 0); text = all > 0 ? `Reading, ${n(Math.max(0, done))} of ${n(all)} tokens, ${span(d.seconds)}` : `Reading, ${span(d.seconds)}`; part = all > 0 ? done / all : null; }
  else if (d.phase === 'writing') text = `${d.thinking ? 'Thinking' : d.tool ? DOES[d.tool] || 'Preparing the next step' : 'Writing'}, ${span(d.seconds)}` + (d.tool && d.n > 40 ? `, ${n(d.n)} tokens` : '');
  else if (d.phase === 'command') text = `Running a command, ${span(d.seconds)}`;
  else if (d.phase === 'asking') text = 'Waits for your answer';
  else if (d.phase === 'wait' && d.behind) text = 'Starts when the other chat is done';
  return h('div.pulse', { id: 'pulse', 'data-phase': d.phase }, d.phase === 'asking' ? icon('hand', 'sm') : h('span.spin'), h('span', {}, text), part != null && h('div.meter', {}, h('i', { style: `width:${Math.round(100 * part)}%` })));
}
on('pulse', d => { S.pulse[d.chat] = d; const e = document.getElementById('pulse'); if (e && d.chat === S.chat?.id && S.live === d.message) patch(e, pulse({ id: d.message })); });

drawers.stuck = b => {
  const go = what => guardErr(() => post('stuck', { chat: S.chat.id, do: what })), btn = (what, label, cls = '') => h('button.btn', { class: cls, 'data-stuck': what, onclick: go(what) }, label);
  return h('div.ask.decide', { 'data-b': b.id, id: 'stuck' }, h('h4', {}, icon('clock', 'sm'), 'This looks stuck'), h('p', {}, b.why), h('div.acts', {}, b.phase === 'command' ? btn('command', 'Stop the command', 'primary') : btn('restart', 'Restart the model and go on', 'primary'), btn('wait', 'Keep waiting'), btn('stop', 'Stop', 'ghost')));
};
drawers.steer = b => h('div.steer', { 'data-b': b.id }, h('small', {}, 'You, while it was working'), h('div.mine', {}, b.text));

// ---------- messages in line ----------
export const line = () => h('div', { id: 'waiting' }, S.waiting.map(w => h('div.wait', { 'data-key': 'w' + w.id, 'data-waiting': w.id }, icon('clock', 'sm'), h('span.tx', {}, w.text || w.files.map(f => f.name).join(', ')),
  !w.files.length && !w.flow && h('button.btn.ghost', { 'data-do': 'now', title: S.live ? 'The running answer reads it at once' : 'Send it now', onclick: guardErr(() => post('waiting', { id: w.id, do: 'now' })) }, S.live ? 'Now' : 'Send'),
  h('button.btn.ghost', { 'data-do': 'edit', onclick: guardErr(async () => { const r = await post('waiting', { id: w.id, do: 'drop' }); if (!r.ok) return; S.text = [S.text, r.text].filter(Boolean).join('\n'); S.files.push(...r.files); fire('render'); document.querySelector('.composer textarea')?.focus(); }) }, 'Edit'),
  h('button.btn.ghost', { 'data-do': 'drop', 'aria-label': 'Remove this message', title: 'Remove', onclick: guardErr(() => post('waiting', { id: w.id, do: 'drop' })) }, icon('close', 'xs')))));
const showLine = () => { const e = document.getElementById('waiting'); if (e) patch(e, line(), rise); };
on('waiting', d => { if (d.chat === S.chat?.id) { S.waiting = d.items; showLine(); } });
on('chat-open', guardErr(async () => { const id = S.chat?.id; if (!id) return; const w = await get('waiting', { chat: id }); if (S.chat?.id === id) { S.waiting = w; showLine(); } }));

// ---------- go back to an earlier message ----------
const BESIDE = 'What was typed in the terminal, or written by a program in the background, stays as it is.';
const DO = { restore: 'goes back to its earlier text', remove: 'did not exist yet and is removed', 'bring back': 'comes back', cannot: 'is too big to be kept, so it stays as it is', held: 'is open in another program; close it there first, or it stays as it is' };
export const goBack = guardErr(async m => {
  if (S.live) return toast('Stop the answer first.', true);
  const id = S.chat.id, { files, beside } = await get('rewind', { chat: id, seq: m.seq }), some = files.some(f => f.do !== 'cannot'); let what = some ? 'both' : 'chat';
  const list = h('div', { id: 'rewind-files', style: 'margin-top:12px;max-height:180px;overflow:auto;font-size:14px' }, files.map(f => h('div', { style: 'padding:3px 0;overflow-wrap:anywhere' }, h('b', {}, f.path.split('\\').slice(-2).join('\\')), ' ', DO[f.do], f.hand && h('span', { style: 'color:var(--orange)' }, ', changed since by you or another program'))));
  const box = h('div', { style: 'display:grid;gap:8px;margin-top:10px' }), draw = () => box.replaceChildren(...[['both', 'Files and chat', 'as if this message was never sent'], ['files', 'Only the files', 'the chat stays as it is'], ['chat', 'Only the chat', 'the files stay as they are']].map(([k, t, s]) => h('button.choice', { class: what === k ? 'sel' : '', 'data-rewind': k, disabled: k !== 'chat' && !some, onclick: () => { what = k; draw(); } }, h('span.rd'), h('div', {}, t, h('small', {}, s))))); draw();
  dialog('Go back to before this message', [h('p.t2', {}, 'The chat as it is now stays in the sidebar as a copy.'), box, files.length ? list : h('p.t3', { style: 'margin-top:12px;font-size:14px' }, 'No files were changed after this message.'), beside && h('p.t3', { id: 'beside', style: 'margin-top:12px;font-size:14px' }, BESIDE)], [{ label: 'Go back', run: async () => {
    const r = await post('rewind', { chat: id, seq: m.seq, do: what });
    if (what !== 'files') { const typed = (S.text || '').trim(); S.text = [r.text, typed !== r.text.trim() && typed].filter(Boolean).join('\n'); S.files = [...r.attached, ...S.files.filter(f => !r.attached.some(x => x.path === f.path))]; S.chats = (await get('state')).chats; fire('open-chat', id); setTimeout(() => document.querySelector('.composer textarea')?.focus()); }
    const say = [r.files.length ? `${r.files.length} ${r.files.length === 1 ? 'file is' : 'files are'} back` : '', r.failed.length ? `${r.failed.length} could not be changed` : ''].filter(Boolean).join(', ') || 'Done';
    toast(say, !!r.failed.length, r.files.length && ['Undo', () => undo(id)]);
  } }]);
});
/** Takes back the last going back (it is also offered in the pane Changes), or the last Reject. */
export const undo = guardErr(async (id, kind) => {
  const r = await post('rewind', { chat: id, do: 'undo', kind }), n = (l, s) => l.length ? `${l.length} ${l.length === 1 ? 'file' : 'files'} ${s}` : '';
  toast([n(r.changed, 'changed since and stayed as ' + (r.changed.length === 1 ? 'it is' : 'they are')), n(r.failed, 'could not be changed')].filter(Boolean).join(', ') || 'The files are as they were', !!(r.changed.length || r.failed.length));
});

// ---------- @ names a file of the project ----------
let menu = null;
const shut = () => { menu?.el.remove(); menu = null; };
const word = t => t.value.slice(0, t.selectionStart).match(/(^|\s)@([^\s@"]*)$/);
const pick = f => { const { t } = menu, w = word(t), at = t.selectionStart, name = /\s/.test(f) ? `@"${f}" ` : `@${f} `, from = at - w[2].length - 1; t.setRangeText(name, from, at, 'end'); S.text = t.value; shut(); t.dispatchEvent(new Event('input', { bubbles: true })); t.focus(); };
const paint = () => menu.el.replaceChildren(...menu.items.map((f, i) => h('button.opt', { class: i === menu.i ? 'on' : '', role: 'option', 'aria-selected': i === menu.i, 'data-name': f, onpointerdown: e => { e.preventDefault(); pick(f); } }, icon('canvas', 'sm'), h('div', {}, f.split('\\').at(-1), f.includes('\\') && h('small', {}, f)))));
document.addEventListener('input', guardErr(async e => {
  const t = e.target; if (!t.matches?.('.composer textarea')) return; const w = word(t), folder = S.view === 'chat' ? S.chat?.folder : S.draft.folder; if (!w || !folder) return shut();
  const items = await get('names', S.view === 'chat' && S.chat ? { chat: S.chat.id, q: w[2] } : { folder, q: w[2] }); if (!word(t) || !items.length) return shut();
  if (!menu) { menu = { el: h('div.pop', { id: 'names', role: 'listbox', 'aria-label': 'Files' }) }; document.getElementById('float').append(menu.el); }
  Object.assign(menu, { t, items, i: 0 }); paint(); const r = t.closest('.composer').getBoundingClientRect(); menu.el.style.cssText = `left:${r.left + 14}px;bottom:${innerHeight - r.top + 6}px;top:auto;width:340px;max-height:320px;overflow:auto`;
}));
document.addEventListener('keydown', e => {
  if (!menu) return; const k = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (k) menu.i = (menu.i + k + menu.items.length) % menu.items.length, paint(); else if (e.key === 'Enter' || e.key === 'Tab') pick(menu.items[menu.i]); else if (e.key === 'Escape') shut(); else return;
  e.preventDefault(); e.stopPropagation();
}, true);
document.addEventListener('focusout', e => { if (e.target.matches?.('.composer textarea')) setTimeout(shut, 150); });
