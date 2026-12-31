// Every command by name (Ctrl+Shift+P), and the keyboard shortcuts.
import { S, h, icon, post, on, fire, toast, guardErr, closePop } from './core.js';
import { settings, sections } from './pages.js';
import { setChat, permOf, PERMS } from './thread.js';
import { TABS, show } from './panes.js';

const stop = () => S.live && S.view === 'chat' && post('stop', { chat: S.chat.id }), chat = () => S.view === 'chat' && S.chat;
const nextMode = () => { const m = PERMS.map(p => p[0]).filter(x => x !== 'yolo'), x = m[(m.indexOf(permOf(chat() || { ...S.draft, mode: S.mode })) + 1) % m.length]; setChat({ perm: x }); toast(`Permissions: ${PERMS.find(p => p[0] === x)[1]}`); };  // YOLO is only ever chosen by hand
const panes = () => S.view === 'home' || S.view === 'chat';
export const KEYS = [['Ctrl+Shift+P', 'All commands'], ['Ctrl+K', 'Search every chat'], ['Ctrl+N', 'New chat or session'], ['Ctrl+B', 'Show or hide the sidebar', () => fire('sidebar')], ['Ctrl+J', 'Terminal', () => panes() && show('terminal')], ['Ctrl+M', 'Next permission mode', nextMode], ['Ctrl+.', 'Stop the answer', stop], ['Ctrl+,', 'Settings', () => fire('view', 'settings:permissions')],
  ['Enter', 'Send; while it works, put the message in line'], ['Ctrl+Enter', 'Send now: the running answer reads it at once'], ['Shift+Enter', 'New line'], ['@', 'Name a file of the project'], ['/', 'Prompts, skills and personas']];
const all = () => [['pen', 'New chat', () => { fire('home'); fire('mode', 'chat'); }, 'Ctrl+N'], ['code', 'New code session', () => { fire('home'); fire('mode', 'code'); }], ['search', 'Search every chat', () => fire('search'), 'Ctrl+K'],
  S.live && chat() && ['stop', 'Stop the answer', stop, 'Ctrl+.'], [S.mode === 'code' ? 'chat' : 'code', S.mode === 'code' ? 'Switch to Chat' : 'Switch to Code', () => fire('mode', S.mode === 'code' ? 'chat' : 'code')], ['sidebar', 'Show or hide the sidebar', () => fire('sidebar'), 'Ctrl+B'],
  ...(panes() ? Object.entries(TABS).map(([k, t]) => ['layers', `Open pane: ${t}`, () => show(k), k === 'terminal' ? 'Ctrl+J' : '']) : []),
  ...PERMS.map(([k, t, note, ic]) => [ic, `Permissions: ${t}`, () => setChat({ perm: k }), '', note]), ...['off', 'low', 'medium', 'high'].map(x => ['sliders', `Thinking: ${x}`, () => setChat({ thinking: x })]),
  ['cpu', 'Model: Auto', () => setChat({ model: 'auto' })], ...S.models.map(m => ['cpu', `Model: ${m.name}`, () => setChat({ model: m.id }), '', m.job]),
  chat() && ['memory', 'Compact older messages', async () => { toast('Compacting'); await post('compact', { chat: S.chat.id }); toast('Older messages are now a summary'); }],
  ['chess', 'Play chess', () => fire('view', 'chess')], ['image', 'Library', () => fire('view', 'library')], ['cpu', 'Models', () => fire('view', 'models')], ...sections().map(([k, s]) => ['gear', `Settings: ${s.title}`, () => fire('view', 'settings:' + k)])].filter(Boolean);
/** Letters in order are enough: "opt" finds "Open pane: Terminal". Whole words come first. */
const score = (t, q) => { t = t.toLowerCase(); const i = t.indexOf(q); if (i >= 0) return i ? /\W/.test(t[i - 1]) ? 1 : 2 : 0; let k = 0; for (const c of t) if (c === q[k]) k++; return k === q.length ? 3 : 9; };
export function palette() {
  closePop(); const from = document.activeElement; document.querySelector('.dlg')?.remove(); let at = 0, hits = []; const items = all(), list = h('div', { id: 'commands', role: 'listbox', 'aria-label': 'Commands' });
  const run = guardErr(async c => { d.remove(); await c[2](); }), paint = () => { list.replaceChildren(...hits.map((c, i) => h('button.opt', { class: i === at ? 'on' : '', role: 'option', 'aria-selected': i === at, onclick: () => run(c) }, icon(c[0], 'sm'), h('div', {}, c[1], c[4] && h('small', {}, c[4])), c[3] && h('span.k', {}, c[3])))); if (!hits.length) list.append(h('p.empty', { style: 'padding:8px 10px' }, 'No such command.')); list.children[at]?.scrollIntoView({ block: 'nearest' }); };
  const find = () => { const q = i.value.trim().toLowerCase(); hits = q ? items.map((c, n) => [score(c[1], q), n, c]).filter(x => x[0] < 9).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]) : items; at = 0; paint(); };
  const i = h('input.field', { id: 'command', placeholder: 'What do you want to do?', 'aria-label': 'Command', oninput: find, onkeydown: e => { const k = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (k && hits.length) { at = (at + k + hits.length) % hits.length; paint(); e.preventDefault(); } else if (e.key === 'Enter' && hits[at]) { e.preventDefault(); run(hits[at]); } } });
  const d = h('div.dlg.top', { role: 'dialog', 'aria-label': 'Commands', onpointerdown: e => { if (e.target === d) d.remove(); } }, h('div', {}, i, list)); document.getElementById('float').append(d); find(); i.focus();
  d.leave = () => { d.remove(); if (from?.isConnected) from.focus({ focusVisible: false }); };
}
on('palette', palette);
addEventListener('keydown', e => {
  if (!e.ctrlKey || e.altKey) return; const key = 'Ctrl+' + (e.shiftKey ? 'Shift+' : '') + (e.key.length === 1 ? e.key.toUpperCase() : e.key), k = KEYS.find(x => x[0] === key);
  if (key === 'Ctrl+Shift+P') { e.preventDefault(); palette(); } else if (k?.[2]) { e.preventDefault(); if (!document.querySelector('.dlg')) k[2](); }  // nothing changes behind an open dialog
});
settings.keys = { title: 'Shortcuts', draw: () => [h('h1.hl', {}, 'Shortcuts'), h('p.lead', {}, 'Every command is also in the list that Ctrl+Shift+P opens.'), h('section.s', {}, KEYS.map(([k, t]) => h('div.block', {}, t, h('span.st', {}, h('kbd', {}, k)))), h('button.btn', { style: 'margin-top:14px', onclick: palette }, 'Show all commands'))] };
