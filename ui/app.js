// The window: title bar, sidebar, home, the right-hand panes and their sizes.
import { S, h, icon, get, post, on, fire, toast, guardErr, connect, pop, opt, dialog, when, gb, model, K, actions, settled } from './core.js';
import { patch, fade, calm, swap } from './smooth.js';
import { openChat, thread, composer, send } from './thread.js';
import { panes, defaults } from './panes.js';
import { pages } from './pages.js';
import { card } from './updates.js';
import { knob } from './jswitch.js';

const [sprite, state] = await Promise.all([fetch('/ui/sprite.svg').then(r => r.text()), get('state')]);
document.getElementById('sprite').innerHTML = sprite.replaceAll(' id="', ' id="i-');  // icon names must not clash with element ids
Object.assign(S, state); S.mem = S.memory;
const L = S.layout = { side: 284, sideOpen: true, right: { chat: 330, code: 580 }, bottom: 290, tabs: defaults(), max: null, ...S.layout };
if (!(L.right?.chat > 0 && L.right.code > 0 && L.bottom > 0 && L.side > 0 && ['chat', 'code'].every(m => Array.isArray(L.tabs?.[m]?.top) && Array.isArray(L.tabs[m].bottom)))) Object.assign(L, { side: 284, right: { chat: 330, code: 580 }, bottom: 290, tabs: defaults() });  // damaged sizes must not leave an empty window
if (!L.big) { L.big = true; L.side = Math.max(284, L.side); L.right.chat = Math.max(330, L.right.chat); }  // the text is one step bigger since 30 Dec 2026
// In the settings the sidebar is the list of pages and the way back, so there it shows also when it is hidden elsewhere; the button hides it only until he leaves.
let nav = true; const inSettings = () => S.view.startsWith('settings:'), sideShown = () => inSettings() ? nav : L.sideOpen;
const flipSide = () => { if (inSettings()) nav = !nav; else { L.sideOpen = !L.sideOpen; saveLayout(); } render(); };
let saveT; export const saveLayout = () => { clearTimeout(saveT); saveT = setTimeout(() => post('settings', { layout: { big: true, side: L.side, sideOpen: L.sideOpen, right: L.right, bottom: L.bottom, tabs: L.tabs } }), 250); };
const host = m => window.chrome?.webview ? window.chrome.webview.postMessage(m) : m.startsWith('open ') && window.open(m.slice(5), '_blank', 'noopener');

function titlebar() {
  const cur = S.view === 'chat' && S.chat, p = cur && S.projects.find(x => x.id === cur.project), s = S.slots.main || {}, m = S.mem;
  const read = S.mode === 'code' && S.view === 'chat' ? [s.name && h('span', {}, s.name + ', ', h('b', {}, `${s.speed || 0} tok/s`)), h('span', {}, 'RAM ', h('b', {}, `${gb(m.ram_used_mb)} of ${gb(m.ram_total_mb)} GB`))]
    : cur ? [p && h('span', {}, 'Project ', h('b', {}, p.name)), m.vram_total_mb ? h('span', {}, 'Graphics memory ', h('b', {}, `${gb(m.vram_used_mb)} of ${gb(m.vram_total_mb)} GB`)) : null]
      : [h('span', {}, navigator.onLine ? 'Online' : 'Offline'), h('span', {}, `${m.drive} `, h('b', {}, `${m.disk_free_gb} GB`), ' free')];
  return h('div.titlebar', {}, h('button.tbicon', { id: 'side-toggle', title: 'Show or hide the sidebar', 'aria-label': 'Show or hide the sidebar', onclick: flipSide }, icon('sidebar')),
    h('div.brand', {}, h('span.mark', {}, icon('vosa')), 'VOSA'),
    h('div.seg', { id: 'mode' }, ['chat', 'code'].map(x => h('button', { class: S.mode === x ? 'on' : '', 'data-mode': x, onclick: () => setMode(x) }, x === 'chat' ? 'Chat' : 'Code'))),
    h('div.spacer'), h('div.readout', { id: 'readout' }, read), knob(),
    window.chrome?.webview && h('div.winbtns', {}, [['min', 'Minimize'], ['max', 'Maximize'], ['close', 'Close']].map(([i, t]) => h('button', { title: t, 'aria-label': t, onclick: () => host(i) }, icon(i, 'sm')))));
}
on('jarvis-switch', () => bar());
const setMode = guardErr(async m => {
  if (m === S.mode) return;
  S.mode = m; S.flow = null; const c = S.view === 'chat' && S.chat;  // the words in the box stay; "Image" and the other tasks of the home screen are there only in Chat
  if (c) { const now = await post('chat', { id: c.id, mode: m }); if (S.chat?.id !== c.id) return; S.chat = Object.assign(S.chats.find(x => x.id === c.id) || c, now); }  // the conversation comes along
  render();
});

const NAV = { chat: [['search', 'Search', 'search', 'Ctrl K'], ['library', 'Library', 'image'], ['studio', 'Video studio', 'video'], ['chess', 'Chess', 'chess'], ['models', 'Models', 'cpu']], code: [['search', 'Search', 'search', 'Ctrl K']] };
function sidebar() {
  const code = S.mode === 'code', list = S.chats.filter(c => c.mode === S.mode), cur = S.view === 'chat' && S.chat?.id;
  const entry = c => h('button.entry', { class: cur === c.id ? 'on' : '', 'data-chat': c.id, onclick: guardErr(() => openChat(c.id)), oncontextmenu: e => { e.preventDefault(); chatMenu(e.currentTarget, c); } }, h('span', {}, c.title || 'New chat'),
    c.state === 'working' ? h('span.when', { title: 'Working', 'aria-label': 'Working' }, h('span.spin')) : h('span.when', { class: c.state === 'needs you' ? 'need' : '' }, c.state !== 'done' ? c.state : code ? 'done' : when(c.updated)));
  if (S.view.startsWith('settings')) return pages.settingsNav();
  const inProj = c => S.projects.some(p => p.id === c.project), own = list.filter(c => code || !inProj(c)); S.many ??= 80;
  return h('aside.side', { 'aria-label': 'Sidebar' }, grip('r', d => { L.side = Math.max(200, Math.min(440, L.side + d)); }, 'side'),
    h('button.nav', { id: 'new', class: S.view === 'home' ? 'on' : '', onclick: () => home() }, icon('pen'), code ? 'New session' : 'New chat'),
    NAV[S.mode].filter(([v]) => pages[v]).map(([v, t, i, k]) => h('button.nav', { class: S.view === v ? 'on' : '', 'data-nav': v, onclick: () => v === 'search' ? fire('search') : go(v) }, icon(i), t, k && h('span.k', {}, k))),
    flips(h('div.lists', {},
      !code && [h('div.group', {}, 'Projects', h('button', { id: 'new-project', title: 'New project', 'aria-label': 'New project', onclick: () => projectDialog() }, icon('plus', 'xs'))),
        S.projects.map(p => h('button.entry', { class: S.view === 'project:' + p.id ? 'on' : '', 'data-project': p.id, onclick: () => go('project:' + p.id) }, h('span', {}, p.name)))],
      list.length ? h('div.group', {}, code ? 'Sessions' : 'Recent') : null, own.slice(0, S.many).map(entry), own.length > S.many && h('button.entry', { id: 'older', onclick: () => { S.many += 200; side(); } }, h('span', { style: 'color:var(--text-3)' }, 'Show older')),
      code && S.view === 'chat' && S.switches.files !== false && S.tree?.files.length ? [h('div.group', {}, 'Files'), pages.tree()] : null)),
    card(), h('div.side-foot', {}, h('span', {}, S.user), h('small', {}, S.hw.computer), h('button.iconbtn', { id: 'settings', style: 'margin-left:auto', title: 'Settings', 'aria-label': 'Settings', onclick: () => go('settings:permissions') }, icon('gear'))));
}
const flips = el => { el._flip = true; return el; };  // chats that move up the list glide there
function chatMenu(a, c) {
  pop(a, [opt('pen', 'Rename', null, { run: () => { const i = h('input.field', { value: c.title }); dialog('Rename chat', i, [{ label: 'Rename', run: () => post('chat', { id: c.id, title: i.value.trim() || c.title }) }]); } }),
    opt('close', 'Delete', null, { run: () => dialog('Delete this chat?', h('p.t2', {}, `"${c.title}" and its notes are removed for good. Files it made stay in their folder. The copy that VOSA keeps for emergencies forgets it with the next one, about once a week.`), [{ label: 'Delete chat', cls: 'red', run: () => post('delete_chat', { id: c.id }) }]) })]);
}
export function projectDialog(p) {
  const n = h('input.field', { id: 'project-name', value: p?.name || '' }), f = h('input.field', { id: 'project-folder', value: p?.folder || '', placeholder: 'empty: a new folder in ' + S.output, disabled: !!p }), t = h('textarea.field', { id: 'project-text', rows: 5, value: p?.instructions || '' });
  dialog(p ? 'Project' : 'New project', [h('label', {}, 'Name'), n, h('label', {}, 'Folder'), f, h('label', {}, 'Instructions for every chat in it'), t],
    [{ label: p ? 'Save project' : 'Create project', run: async () => { const r = await post('project', { id: p?.id, name: n.value, folder: f.value || null, instructions: t.value }); S.projects = (await get('state')).projects; go('project:' + r.id); } }]);
}
function grip(side, move, what) {
  return h('span.grip.' + side, { 'data-grip': what, role: 'separator', 'aria-label': 'Resize', onpointerdown: e => drag(e, 'x', move) });
}
function drag(e, axis, move) {
  document.querySelector('.cols').classList.add('still'); e.preventDefault(); let at = axis === 'x' ? e.clientX : e.clientY; const t = e.currentTarget; t.setPointerCapture(e.pointerId);
  t.onpointermove = m => { const v = axis === 'x' ? m.clientX : m.clientY; move(v - at); at = v; size(true); };
  t.onpointerup = () => { t.onpointermove = t.onpointerup = null; document.querySelector('.cols').classList.remove('still'); saveLayout(); };
}

const CHIPS = [['image', 'Make an image', 'gen:image'], ['video', 'Video with sound', 'gen:video'], ['music', 'Music', 'gen:music'], ['cube', '3D model from a photo', 'gen:3d'], ['cube', 'Build a 3D scene', 'scene'], ['book', 'Deep research', 'research'], ['chess', 'Play chess', 'chess'], ['compare', 'Compare 2 models', 'compare'], ['code', 'Build an app', 'build']];
actions.build = () => setMode('code');
actions.scene = () => { S.text = 'Build a 3D scene: '; render(); const t = document.querySelector('.composer textarea'); t?.focus(); t?.setSelectionRange(t.value.length, t.value.length); };
function homeView() {
  if (S.draft.page) S.draft = { ...S.draft, project: null, folder: null, page: false };  // looking at a project does not put the next new chat into it
  const last = S.chats.filter(c => c.mode === S.mode).slice(0, 3);
  return h('div.scroll', {}, h('div.column.home', {}, h('h1.hl', {}, S.mode === 'code' ? 'What should we build?' : 'What should we work on?'), h('div', { style: 'margin-top:22px' }, composer(S.mode === 'code' ? 'Describe the app, script or change' : 'Ask anything, or drop files, images, audio or video')),
    S.mode === 'chat' && h('div.chips', {}, CHIPS.filter(c => actions[c[2]]).map(([i, t, a]) => h('button.chip', { 'data-action': a, onclick: () => actions[a]() }, icon(i, 'sm'), t))),
    !S.models.length && h('p.t2', { id: 'need-model', style: 'margin-top:18px' }, 'There is no language model yet. ', h('button.btn', { onclick: () => fire('view', 'models') }, 'Get one')),
    last.length ? h('div.cont', {}, h('h2.sh', {}, 'Continue'), last.map(c => h('button.crow', { onclick: guardErr(() => openChat(c.id)) }, h('b', {}, c.title || 'New chat'), h('span', {}, c.folder || (model(c.model)?.name ?? 'Auto')), h('em', {}, when(c.updated))))) : null));
}
export const home = () => { S.view = 'home'; S.chat = null; S.msgs = []; S.tree = null; S.changes = []; render(); document.querySelector('.composer textarea')?.focus(); };
export const go = v => { S.view = v; if (!v.startsWith('chat')) { S.chat = null; S.msgs = []; } render(); };

function size(drawn) {
  const cols = document.querySelector('.cols'); if (!cols) return;
  const r = document.querySelector('.right'), max = L.max && r;
  const side = sideShown() ? Math.min(L.side, Math.max(200, innerWidth * .36)) : 0, room = innerWidth - side - 450, wide = room < 240 ? 0 : Math.max(240, Math.min(room, L.right[S.mode]));  // in a small window the chat comes first; the width that was chosen is kept for a bigger one
  if (drawn && wide) L.right[S.mode] = wide;
  cols.style.gridTemplateColumns = max ? '0px 0px minmax(0,1fr)' : `${side}px minmax(0,1fr) ${r ? wide : 0}px`;
  if (r) { const two = r.children.length > 2 || r.querySelectorAll('.pane').length > 1; L.bottom = Math.max(110, Math.min(innerHeight - 220, L.bottom)); r.style.gridTemplateRows = two ? `minmax(0,1fr) ${L.bottom}px` : 'minmax(0,1fr)'; }
}
// Every region is patched on its own. Pages that load their data are swapped only when it is there, so nothing flashes.
let shown = {}, turnNo = 0;
export function render() {
  const v = S.view, key = v.split(':')[0], chat = v === 'home' || v === 'chat', soft = chat || key === 'chess' && document.querySelector('.main > .chess'), win = document.getElementById('win'), same = shown.view === v && shown.chat === S.chat?.id;
  if (!inSettings()) nav = true;
  S.jump = !same; const main = h('main.main', { id: 'main' }, v === 'home' ? homeView() : v === 'chat' ? thread() : pages[key](v.split(':')[1])); S.jump = true;
  const right = chat && panes(L, { drag, saveLayout, render, size }), aside = sideShown() ? sidebar() : h('aside', { id: 'aside' }); aside.id = 'aside'; if (right) right.id = 'right';
  if (!win.querySelector('.cols')) win.replaceChildren(titlebar(), h('div.cols', {}, aside, main, right || null));
  else {
    const cols = win.querySelector('.cols'), old = document.getElementById('main'), was = document.getElementById('right'), my = ++turnNo;
    patch(win.firstChild, titlebar()); const s0 = document.getElementById('aside'); s0.className === aside.className ? patch(s0, aside) : s0.replaceWith(aside);
    if (right) { if (was) patch(was, right); else { cols.append(right); fade(right, 200); } } else was?.remove();
    if (soft && same) patch(old, main);
    else if (same) { main.style.display = 'none'; document.body.append(main); settled().then(() => { main.style.display = ''; if (my === turnNo && old.isConnected) { const top = old.querySelector('.page')?.scrollTop; swap(old, main); const p = main.querySelector('.page'); if (p && top) p.scrollTop = top; } else main.remove(); }); }
    else { swap(old, main); fade(main, 180); }
  }
  shown = { view: v, chat: S.chat?.id }; size();
}
on('render', render); on('view', go);
const bar = () => { const t = document.querySelector('.titlebar'); if (t) patch(t, titlebar()); fire('status'); };
on('memory_use', d => { S.mem = d; bar(); });
on('model', d => { S.slots = d; bar(); });
on('hw', d => { S.hw = d; render(); });
const side = () => { const o = document.getElementById('aside'); if (!o || !sideShown()) return; const n = sidebar(); n.id = 'aside'; patch(o, n, el => el.nodeType === 1 && el.matches('.entry') && fade(el)); };
on('chat', c => { if (!c) return; if (typeof c.extra === 'string') c.extra = JSON.parse(c.extra || '{}'); const was = S.chat?.extra?.persona, moved = S.chat?.id === c.id && S.chat.mode !== c.mode && S.mode !== c.mode, i = S.chats.findIndex(x => x.id === c.id); i < 0 ? S.chats.unshift(c) : Object.assign(S.chats[i], c); if (S.chat?.id === c.id) { Object.assign(S.chat, c); fire(was === c.extra?.persona ? 'pickers' : 'render'); if (S.view === 'chat') { if (moved) { S.mode = c.mode; render(); } if ((S.tree?.folder ?? null) !== (c.folder ?? null)) files(); } } S.chats.sort((a, b) => b.updated - a.updated); side(); });
on('chat_gone', d => { S.chats = S.chats.filter(c => c.id !== d.id); S.chat?.id === d.id ? home() : side(); });
on('settings', d => {  // changed here or in another window
  if (d.switches) Object.assign(S.switches, d.switches); if (d.visual) S.visual = d.visual; if (d.cues) S.cueSet = d.cues; if (d[`ctx_for.${S.hw.computer}`]) S.ctxFor = d[`ctx_for.${S.hw.computer}`];
  for (const m of ['chat', 'code']) if (d['perm.' + m]) S.perm[m] = d['perm.' + m];
  if (['home', 'chat'].includes(S.view) && !d.layout) render();
});
on('project', async () => { S.projects = (await get('state')).projects; if (S.view.startsWith('project:') && !S.projects.some(p => 'project:' + p.id === S.view)) home(); else side(); });
const files = guardErr(async () => { const id = S.chat?.id; if (!id) return; const [t, c, u] = await Promise.all([get('tree', { chat: id }), get('changes', { chat: id }), get('rewind', { chat: id })]); if (S.chat?.id === id) { S.tree = t; S.changes = c; S.undo = u; fire('running', { chat: id, n: t.running || 0 }); side(); fire('pickers'); fire('files'); } });
on('chat-open', files); on('changes', d => { if (d.chat === S.chat?.id) files(); });
on('online', async () => { const s = await get('state'); S.chats = s.chats; S.slots = s.slots; side(); });
on('link', url => dialog('Open this link?', h('p.mono', { style: 'overflow-wrap:anywhere' }, url), [{ label: 'Open link', run: () => { host('open ' + url); } }]));
on('to-code', () => setMode('code')); on('mode', setMode); on('home', () => home()); on('sidebar', flipSide);
on('open-chat', guardErr(id => openChat(id)));
addEventListener('resize', () => { const c = document.querySelector('.cols'); c?.classList.add('still'); size(); requestAnimationFrame(() => c?.classList.remove('still')); }); addEventListener('online', bar); addEventListener('offline', bar);
addEventListener('keydown', e => { if (e.ctrlKey && e.key.toLowerCase() === 'k') { e.preventDefault(); fire('search'); } if (e.ctrlKey && e.key.toLowerCase() === 'n') { e.preventDefault(); document.getElementById('search')?.closest('.dlg').remove(); if (!document.querySelector('.dlg')) home(); } });
S.chats.forEach(c => { c.extra = typeof c.extra === 'string' ? JSON.parse(c.extra || '{}') : c.extra; });
await Promise.all(['chess', 'web', 'generate', 'voice', 'extras', 'connect', 'cues', 'palette', 'night', 'learn', 'info', 'studio', 'jarvis'].map(f => import(`./${f}.js`)));  // pages and panes of the bigger features
let tabbed = 0; addEventListener('keydown', e => { if (e.key === 'Tab') tabbed = Date.now(); }, true);
addEventListener('focusin', e => { if (e.target.id === 'side-toggle' && Date.now() - tabbed > 400 && !e.target.matches(':active')) document.querySelector('.composer textarea')?.focus(); });  // Windows gives the first button the focus when the window comes to the front, and it stood there with a white frame
render(); connect(); document.querySelector('.composer textarea')?.focus(); host('first'); fire('unsaved');  // VOSA.exe may have a chat or page to show
