// Right-hand panes: every tab and every pane closes on its own, all of them resize, one can fill the window.
import { markdown } from './blocks.js';
import { patch, own } from './smooth.js';
import { undo } from './live.js';
import { S, h, icon, get, post, on, fire, toast, guardErr, pop, opt, gb, K, model, dialog } from './core.js';

export const TABS = { status: 'Status', preview: 'Preview', changes: 'Changes', files: 'File', browser: 'Browser', terminal: 'Terminal' };
export const defaults = () => ({ chat: { top: ['status'], bottom: [], onTop: 'status', onBottom: null }, code: { top: ['preview', 'changes'], bottom: ['terminal'], onTop: 'preview', onBottom: 'terminal' } });
export const bodies = {};
let env;

export function panes(L, e) {
  env = { L, ...e }; const t = L.tabs[S.mode];
  if (!t.top.length && !t.bottom.length) return opener();
  const r = h('aside.right', { 'aria-label': 'Panes' }, h('span.grip.l', { 'data-grip': 'right', onpointerdown: ev => e.drag(ev, 'x', d => { L.right[S.mode] -= d; }) }));
  for (const where of ['top', 'bottom']) if (t[where].length && (!L.max || L.max === where)) r.append(pane(where, t, r.children.length > 1));
  return r;
}
const opener = () => { queueMicrotask(() => { const m = document.querySelector('.main'); if (m && !m.querySelector('.opener')) m.append(h('button.opener.round', { title: 'Open a pane', 'aria-label': 'Open a pane', style: 'position:absolute;right:8px;top:8px', onclick: ev => addMenu(ev.currentTarget, 'top') }, icon('plus'))); }); return null; };
function pane(where, t, handle) {
  const { L } = env, onKey = where === 'top' ? 'onTop' : 'onBottom', cur = t[onKey] && t[where].includes(t[onKey]) ? t[onKey] : t[where][0];
  const count = S.changes.reduce((a, c) => [a[0] + c.add, a[1] + c.rem], [0, 0]);
  return h('section.pane', { 'data-pane': where }, handle && h('span.hgrip', { 'data-grip': 'bottom', onpointerdown: ev => env.drag(ev, 'y', d => { L.bottom -= d; }) }),
    h('div.phead', {}, h('div.tabs', { role: 'tablist' }, t[where].map(k => h('span.ptab', { class: k === cur ? 'on' : '', 'data-tab': k }, h('button', { role: 'tab', 'aria-selected': k === cur, onclick: () => { t[onKey] = k; env.saveLayout(); env.render(); } }, k === 'files' && S.file ? S.file.name : TABS[k],
      k === 'changes' && count[0] + count[1] ? [h('span.add', {}, '+' + count[0]), h('span.del', {}, '\u2212' + count[1])] : null), h('button.x', { title: 'Close ' + TABS[k], 'aria-label': 'Close ' + TABS[k], onclick: () => { t[where] = t[where].filter(x => x !== k); if (!t[where].length) L.max = null; env.saveLayout(); env.render(); } }, icon('close'))))),
      h('div.pacts', {}, h('button', { title: 'Open a pane', 'aria-label': 'Open a pane', onclick: ev => addMenu(ev.currentTarget, where) }, icon('plus', 'sm')),
        h('button', { title: L.max ? 'Back to normal size' : 'Fill the window', 'aria-label': 'Maximize pane', onclick: () => { L.max = L.max ? null : where; env.render(); } }, icon('maximize', 'sm')),
        h('button', { title: 'Close pane', 'aria-label': 'Close pane', onclick: () => { t[where] = []; L.max = null; env.saveLayout(); env.render(); } }, icon('close', 'sm')))),
    bodies[cur] ? bodies[cur]() : null);
}
function addMenu(a, where) {
  const t = env.L.tabs[S.mode], open = [...t.top, ...t.bottom];
  pop(a, Object.keys(TABS).filter(k => bodies[k] && !open.includes(k)).map(k => opt(({ status: 'sliders', preview: 'play', changes: 'diff', files: 'canvas', browser: 'browser', terminal: 'term' })[k], TABS[k], null, { run: () => show(k, where) })));
}
export function show(k, where) {
  const t = env.L.tabs[S.mode]; where ||= k === 'terminal' ? 'bottom' : 'top';
  if (t.top.includes(k)) where = 'top'; else if (t.bottom.includes(k)) where = 'bottom'; else t[where].push(k);
  t[where === 'top' ? 'onTop' : 'onBottom'] = k; env.L.max = null; env.saveLayout(); env.render();
}
on('open-pane', k => show(k));
const refresh = k => () => { const p = document.querySelector(`.ptab.on[data-tab="${k}"]`)?.closest('.pane'); if (p) patch(p.lastElementChild, bodies[k]()); const t = k === 'changes' && document.querySelector('.cmt textarea'); if (t && document.activeElement !== t) t.focus(); };

// ---------- status: always shows what is running and what is switched on ----------
const row = (a, b) => h('div.row', {}, h('span', {}, a), h('span', {}, b));
const meter = p => h('div.meter', {}, h('i', { style: `width:${Math.min(100, p)}%` }));
export const switchRows = [['desktop', 'Desktop control'], ['browser', 'Built-in browser'], ['memory', 'Memory', () => `${S.notes} ${S.notes === 1 ? 'note' : 'notes'}`], ['files', 'File tree'], ['rules', 'Project rules', () => 'AGENTS.md, CLAUDE.md'], ['web', 'Web search', () => navigator.onLine ? '' : 'offline'], ['connectors', 'Connectors', () => S.locked === false ? 'unlocked' : 'locked']];
bodies.status = () => {
  const m = S.mem, s = S.slots.main || {}, c = S.chat, used = c?.extra?.used || 0, size = c?.ctx || s.ctx || 0;
  return h('div.pbody', { id: 'status' }, h('h2.sh', {}, 'Running now'), row('Model', s.model ? (s.state === 'loading' ? 'Loading ' : '') + s.name : 'none loaded'), row('Speed', s.speed ? `${s.speed} tokens/s` : '-'),
    m.vram_total_mb ? [row('Graphics memory', `${gb(m.vram_used_mb)} of ${gb(m.vram_total_mb)} GB`), meter(100 * m.vram_used_mb / m.vram_total_mb)] : row('Graphics memory', 'no card, runs on the CPU'),
    row('RAM', `${gb(m.ram_used_mb)} of ${gb(m.ram_total_mb)} GB`), meter(100 * m.ram_used_mb / m.ram_total_mb), size ? [row('Context', `${Math.round(100 * used / size)}% of ${K(size)}`), meter(100 * used / size)] : null,
    row('Working folder', h('span', { style: 'overflow-wrap:anywhere' }, c?.folder || S.output)), h('div.sep'), h('h2.sh', {}, 'Switched on'),
    switchRows.map(([k, t, n]) => h('div.toggle', {}, h('button.switch', { class: S.switches[k] ?? k === 'files' ? 'on' : '', role: 'switch', 'aria-checked': !!(S.switches[k] ?? k === 'files'), 'aria-label': t, 'data-switch': k, onclick: () => { S.switches[k] = !(S.switches[k] ?? k === 'files'); post('settings', { switch: { [k]: S.switches[k] } }); env.render(); } }), t, n && h('small', {}, n()))));
};
on('status', refresh('status')); on('notes', d => { S.notes = d.n; refresh('status')(); });

// ---------- changes: line by line, keep or reject each piece ----------
const wentBack = () => S.undo?.files ? h('div', { id: 'undo-back', style: 'display:flex;gap:8px;align-items:center;margin-bottom:12px' }, h('span.t2', {}, `You went back at ${new Date(S.undo.at * 1000).toTimeString().slice(0, 5)}, which changed ${S.undo.files} ${S.undo.files === 1 ? 'file' : 'files'}.`), h('button.btn', { onclick: () => undo(S.chat.id) }, 'Undo'), h('button.btn.ghost', { 'aria-label': 'Do not offer this any more', onclick: guardErr(async () => { await post('rewind', { chat: S.chat.id, do: 'forget' }); fire('chat-open'); }) }, icon('close', 'xs'))) : null;
const MOST = 100;  // files that are drawn; thousands, for example of an unpacked archive, would freeze the window
bodies.changes = () => h('div.pbody', { id: 'changes' }, wentBack(), S.changes.length ? [h('div', { style: 'display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap' }, said().length ? h('button.btn.primary', { id: 'send-comments', onclick: sendSaid }, said().length === 1 ? 'Send 1 comment' : `Send ${said().length} comments`) : null, h('button.btn', { id: 'commit', onclick: commit }, 'Commit'), h('button.btn', { onclick: guardErr(() => post('review', { do: 'keep', chat: S.chat.id, ids: S.changes.map(c => c.id) })) }, 'Keep all')), S.changes.slice(0, MOST).map(file), S.changes.length > MOST ? h('p', { id: 'more-files' }, `And ${(S.changes.length - MOST).toLocaleString('en-US')} more files. They come up here when you keep or reject the ones above; Keep all counts for them too.`) : null] : h('p.empty', {}, 'No changes to review. Files the agent changes appear here line by line.'), S.changes.length ? h('p.empty', { style: 'margin-top:4px' }, 'Click a line to comment on it.') : null, S.tree?.beside && h('p.empty', { id: 'beside', style: 'margin-top:4px' }, 'Not listed here: what was typed in the terminal, or written by a program in the background.'));
// comments on single lines, sent together; the agent then changes the files
S.said = {}; const said = () => S.said[S.chat?.id] ??= [];
const sendSaid = guardErr(async () => { const s = said(), t = 'Please change this:\n' + s.map(x => `- ${x.name}, line ${x.line}, \`${x.code.trim().slice(0, 160)}\`: ${x.text}`).join('\n'); S.said[S.chat.id] = []; refresh('changes')(); fire('say', t); });
const under = (c, l) => {
  const line = l[2] || l[1], key = c.path + ':' + l[0] + line, have = said().find(x => x.key === key), open = S.saying === key; if (!have && !open) return null;
  if (!open) return h('div.cmt', { 'data-key': 'c' + key }, h('span', {}, have.text), h('button.btn.ghost', { onclick: () => { S.saying = key; refresh('changes')(); } }, 'Edit'), h('button.btn.ghost', { onclick: () => { said().splice(said().indexOf(have), 1); refresh('changes')(); } }, 'Remove'));
  const t = h('textarea.field', { rows: 2, value: have?.text || '', 'aria-label': `Comment on line ${line}`, placeholder: 'What should change here?', onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); keep(); } if (e.key === 'Escape') { e.stopPropagation(); S.saying = null; refresh('changes')(); } } });
  const keep = () => { const x = t.value.trim(), s = said(); if (have) s.splice(s.indexOf(have), 1); if (x) s.push({ key, name: c.path.startsWith(S.chat.folder + '\\') ? c.path.slice(S.chat.folder.length + 1) : c.path, line, code: l[3], text: x }); S.saying = null; refresh('changes')(); };
  return own(h('div.cmt', { 'data-key': 'e' + key }, t, h('button.btn', { 'data-do': 'comment', onclick: keep }, 'Add comment')), 'edit ' + key);
};
const commit = () => {
  const first = !S.tree?.branch, i = h('input.field', { id: 'commit-text', value: S.chat.title || '' });
  dialog('Commit these changes', [h('p.t2', {}, `${S.changes.length} ${S.changes.length === 1 ? 'file' : 'files'} from this session. Other changes in the folder stay out of it. Nothing is sent anywhere.` + (first ? ' This folder has no version control yet, so VOSA starts it here with git.' : ` Branch: ${S.tree.branch}.`)), h('label', {}, 'What changed'), i],
    [{ label: first ? 'Start git and commit' : 'Commit', run: async () => { const r = await post('commit', { chat: S.chat.id, message: i.value, init: first }); toast(`${r.files} ${r.files === 1 ? 'file' : 'files'} committed as ${r.commit}` + (r.left ? `. ${r.left} ${r.left === 1 ? 'is' : 'are'} ignored by git or unknown to it and stayed out` : '')); fire('chat-open'); } }]);
};
const review = (c, what, hunk) => guardErr(async () => { const id = S.chat.id, r = await post('review', { id: c.id, do: what, hunk, rev: c.rev }); if (what === 'reject' && r.ok !== false) toast(c.new ? 'File removed' : c.gone ? 'File restored' : 'Rejected', false, ['Undo', () => undo(id, 'reject')]); });
const file = c => h('div.dfile', { 'data-file': c.path }, h('header', {}, h('span', { style: 'overflow:hidden;text-overflow:ellipsis' }, c.path.split('\\').slice(-2).join('\\')), h('span.add', {}, '+' + c.add), h('span.del', {}, '\u2212' + c.rem), h('span.spacer'),
  h('button.btn', { 'data-do': 'reject', onclick: review(c, 'reject') }, c.new ? 'Remove file' : c.gone ? 'Restore file' : 'Reject all'), h('button.btn', { 'data-do': 'keep', onclick: review(c, 'keep') }, 'Keep')),
  c.hunks.map(k => h('div.hunk', { 'data-hunk': k.id }, h('header', {}, 'Line ' + k.at, h('span.spacer'), !c.new && !c.gone && h('button.btn.ghost', { 'data-do': 'reject-hunk', onclick: review(c, 'reject', k.id) }, 'Reject this part')),
    k.lines.map(l => [h('div.dl', { class: l[0] === '+' ? 'plus' : l[0] === '-' ? 'minus' : '', 'data-line': l[0] + (l[2] || l[1]), onclick: () => { if (getSelection().toString()) return; S.saying = c.path + ':' + l[0] + (l[2] || l[1]); refresh('changes')(); } }, h('i', {}, l[1] || ''), h('i', {}, l[2] || ''), h('b', {}, l[0] === ' ' ? '' : l[0]), h('span', {}, l[3])), under(c, l)]), k.more ? h('p.empty', { style: 'padding:6px 12px' }, `${k.more.toLocaleString('en-US')} more lines; open the file to see them.`) : null)));
on('files', () => { const p = document.querySelector('.ptab[data-tab="changes"]'), old = document.getElementById('right'); if (!p || !old) return; const r = panes(env.L, env); r.id = 'right'; patch(old, r); env.size(); });  // only the panes show them

// ---------- terminal ----------
bodies.terminal = () => {
  const id = S.chat?.id, stop = guardErr(() => post('terminal_stop', { chat: id })), out = h('div.term', { id: 'term' }, (S.term[id] || []).map(line)), i = h('input', { 'aria-label': 'Command', placeholder: id ? 'Type a command' : 'Start a session first', disabled: !id, onkeydown: guardErr(async e => {
    if (e.key === 'c' && e.ctrlKey && i.selectionStart === i.selectionEnd && S.running?.[id]) return stop();
    if (e.key === 'Enter' && i.value.trim()) { const cmd = i.value; i.value = ''; await post('terminal', { chat: id, cmd }); } }) });
  setTimeout(() => { out.scrollTop = out.scrollHeight; });
  return own(h('div', { style: 'display:contents', 'data-key': 'terminal' }, out, h('div.termin', {}, '>', i, h('button.btn.ghost', { id: 'term-stop', hidden: !S.running?.[id], title: 'End the commands and servers that run in this session', onclick: stop }, 'Stop'))), 'terminal ' + id);
};
on('running', d => { (S.running ??= {})[d.chat] = d.n; const b = document.getElementById('term-stop'); if (b && d.chat === S.chat?.id) b.hidden = !d.n; });
const line = x => x.cmd ? h('div', {}, h('span.p', {}, `${x.cwd}> ${x.cmd}`)) : h('span', {}, x.text.replace(/\r+$/, ''));
/** No colours, and of a line that a program writes again and again (a progress bar) the last state. What is cut in the middle stays for the next piece. */
const settled = s => s.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, '').replace(/\r+\n/g, '\n').replace(/[^\n\r]*\r+(?=[^\r\n])/g, '');
on('terminal', d => {
  const t = S.term[d.chat] ??= [], last = t.at(-1), more = d.text && last?.text && !last.text.endsWith('\n'), el = d.chat === S.chat?.id && document.getElementById('term');
  if (more) { last.text = settled(last.text + d.text); if (el) el.lastChild?.remove(); } else { if (d.text) d.text = settled(d.text); t.push(d); }
  if (t.length > 3000) t.splice(0, 1000);
  if (el) { el.append(line(t.at(-1))); el.scrollTop = el.scrollHeight; }
});

// ---------- preview of what the agent built ----------
// A browser sends its cookies to every port of a host, so the previewed program would get the key of this window. "credentialless" gives the frame a cookie store of its own.
// The address stays localhost: an app of two programs, or with a whole address in a link, only works under the name it was written for. A browser without it gets another name that also leads to this PC.
const apart = u => 'credentialless' in HTMLIFrameElement.prototype ? u : u.replace(/^http:\/\/localhost(?=[:/]|$)/i, 'http://preview.localhost');
bodies.preview = () => {
  const url = S.preview?.[S.chat?.id] || '', i = h('input', { value: url, 'aria-label': 'Address', placeholder: 'http://127.0.0.1:5173/', onkeydown: e => { if (e.key === 'Enter') go(i.value); } });
  const go = u => { u = u.trim().replace(/^(?!\w+:\/\/)(?=.)/, 'http://').replace(/^(http:\/\/)0\.0\.0\.0(?=[:/]|$)/, '$1localhost'); if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/.test(u)) return toast('The preview only opens apps running on this PC. Use the browser pane for the web.', true); (S.preview ??= {})[S.chat?.id] = u; env.render(); };
  const page = S.tree?.files.find(f => /(^|\\)index\.html$/.test(f));
  return own(h('div', { style: 'display:contents', id: 'preview' }, h('div.url', {}, h('button', { title: 'Reload', 'aria-label': 'Reload', onclick: () => { const f = document.querySelector('.frame'); if (f) f.src = f.src; } }, icon('refresh', 'sm')), i),
    url ? h('iframe.frame', { credentialless: true, src: apart(url), title: 'Preview', sandbox: 'allow-scripts allow-forms allow-same-origin' }) : h('div.pbody', {}, h('p.empty', {}, 'Nothing is running yet. When the agent starts an app, it shows here.'), page && h('button.btn', { style: 'margin-top:12px', onclick: () => show('terminal') }, 'Open the terminal'))), ['preview', S.chat?.id, url, !!page]);
};
on('preview', d => { (S.preview ??= {})[d.chat] = d.url; if (d.chat === S.chat?.id) show('preview'); });

// ---------- one file, editable ----------
const same = (a, b) => a === b || a === b?.replace(/\r\n?/g, '\n');  // a text box has no \r
// What was typed and not saved stays, whatever else is opened or changes meanwhile, and also when VOSA is closed: it lies on the SSD until it is saved or thrown away.
const drafts = () => Array.isArray(S.drafts) ? S.drafts = Object.fromEntries(S.drafts.map(d => [d.path, d])) : S.drafts ??= {}, late = {};
const draft = (path, d) => { if (d) drafts()[path] = { path, ...d }; else delete drafts()[path]; clearTimeout(late[path]); late[path] = setTimeout(() => post('draft', drafts()[path] || { path }).catch(() => {}), d ? 400 : 0); };
const unsaved = () => Object.keys(drafts()).map(p => h('div', { style: 'display:flex;gap:8px;align-items:center;margin-top:12px', 'data-draft': p }, h('span', { style: 'flex:1;min-width:0;overflow-wrap:anywhere' }, p.split('\\').slice(-2).join('\\'), h('span.t3', {}, ', not saved yet')), h('button.btn', { onclick: () => openFile(p) }, 'Open'), h('button.btn.ghost', { onclick: () => { draft(p); env.render(); } }, 'Throw away')));
on('unsaved', () => { const l = Object.keys(drafts()); if (l.length) toast(l.length === 1 ? `Your text in ${l[0].split('\\').pop()} is not saved yet` : `Your text in ${l.length} files is not saved yet`, false, ['Show', () => { if (l.length === 1) return openFile(l[0]); S.file = null; show('files'); }]); });
bodies.files = () => {
  const f = S.file; if (!f) return h('div.pbody', {}, h('p.empty', {}, 'Pick a file in the sidebar.'), unsaved());
  const raw = '/api/raw?path=' + encodeURIComponent(f.path);
  if (f.kind === 'image') return h('div.pbody', {}, h('img', { src: raw, alt: f.name, style: 'max-width:100%;border-radius:8px' }));
  if (f.kind === 'audio') return h('div.pbody', {}, h('audio', { src: raw, controls: true, style: 'width:100%' }));
  if (f.kind === 'video') return h('div.pbody', {}, h('video', { src: raw, controls: true, style: 'width:100%' }));
  const live = /\.(html?|svg|md)$/i.test(f.name), view = live && (f.view ?? true), code = S.chat && S.mode === 'chat' && h('button.btn.ghost', { id: 'open-in-code', onclick: () => fire('to-code') }, icon('code', 'sm'), 'Open in Code');
  const seg = live && h('div.seg', { style: 'margin:10px 14px 0;align-self:flex-start' }, [['Preview', true], ['Edit', false]].map(([n, v]) => h('button', { class: view === v ? 'on' : '', onclick: () => { f.view = v; env.render(); } }, n)));
  const sig = ['file', f.path, f.text, view, view && drafts()[f.path]?.text, f.t, S.mode, !!S.chat];
  if (view) return own(h('div', { style: 'display:contents', 'data-key': 'file' }, seg, /\.md$/i.test(f.name) ? h('div.pbody.answer', { id: 'canvas-view' }, markdown(drafts()[f.path]?.text ?? f.text, null, true)) : h('iframe.frame', { id: 'canvas-view', title: f.name, sandbox: 'allow-scripts allow-forms', src: '/api/page?path=' + encodeURIComponent(f.path) + '&t=' + (f.t ||= Date.now()) }), h('div', { style: 'display:flex;gap:8px;padding:0 12px 10px' }, code)), sig);
  const t = h('textarea', { id: 'canvas', value: drafts()[f.path]?.text ?? f.text, spellcheck: false, 'aria-label': f.name, style: 'flex:1;min-height:0;padding:12px 16px;font:13.5px/1.65 var(--mono);resize:none;user-select:text;-webkit-user-select:text', readOnly: !!f.locked, oninput: () => { draft(f.path, same(t.value, f.text) ? null : { text: t.value, was: drafts()[f.path]?.was ?? f.text }); save.disabled = !drafts()[f.path]; } });
  const save = h('button.btn', { disabled: !drafts()[f.path], onclick: guardErr(() => write()) }, 'Save');
  const write = async force => {
    const r = await post('edit_file', { path: f.path, text: t.value, was: drafts()[f.path]?.was ?? f.text, force });
    if (r.changed) return void dialog('This file was changed in the meantime', h('p.t2', {}, `The agent or another program has changed ${f.name} since you began to write. Saving replaces its version with yours.`),
      [{ label: 'Load the new version', cls: ' ', run: () => { draft(f.path); openFile(f.path); } }, { label: 'Save mine', run: () => write(true) }]);
    f.text = t.value; draft(f.path); f.t = Date.now(); save.disabled = true; toast('Saved'); fire('chat-open');
  };
  return own(h('div', { style: 'display:contents', 'data-key': 'file' }, seg, t, h('div', { style: 'display:flex;gap:8px;padding:8px 12px;border-top:1px solid var(--line);align-items:center' }, f.locked ? h('span.t3', { id: 'locked', style: 'font-size:13px' }, f.locked) : save, h('button.btn.ghost', { onclick: () => { navigator.clipboard.writeText(t.value); toast('Copied'); } }, 'Copy'), code)), sig);
};
export const openFile = guardErr(async path => { S.file = await get('file', { path }).catch(e => { if (!drafts()[path]) throw e; return { path, name: path.split('\\').pop(), kind: 'file', text: '' }; }); show('files'); });
on('open-file', openFile);
on('canvas', d => { if (d.chat === S.chat?.id) openFile(d.path); });
on('changes', async d => { const f = S.file; if (f && f.text != null && d.chat === S.chat?.id && !document.querySelector('#canvas:focus')) { const n = await get('file', { path: f.path }).catch(() => null); if (n && S.file === f && n.text !== f.text) { S.file = { ...n, view: f.view }; env.render(); } } });
