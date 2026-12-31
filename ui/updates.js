// The card above the name when there is something newer, its details, and the switch in the settings.
import { S, h, icon, get, post, on, fire, toast, guardErr, dialog, when } from './core.js';
import { patch, rise } from './smooth.js';
import { settings } from './pages.js';

S.updates = null;
let goingBack = false;  // kept here, not on the button: the page is drawn again while the answer is on its way
const GB = n => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 5e5 ? `${Math.max(1, Math.round(n / 1e6))} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`, sum = l => l.reduce((a, f) => a + f.size, 0);
const send = (what, more = {}) => guardErr(async () => {
  const was = S.updates;
  if (what === 'now' && !was.job) { const first = was.found.find(f => (more.ids || was.found.map(x => x.id)).includes(f.id)); if (first) { S.updates = { ...was, result: null, job: { name: first.name, text: 'Starting', part: null } }; show(); } }  // the click is answered before the server is
  try { S.updates = await post('updates', { do: what, ...more }); } catch (e) { S.updates = was; throw e; } finally { show(); }
});
const at = t => new Date(t * 1000).toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit' });
const btn = (what, label, cls = '', more = {}) => h('button.btn', { class: cls, 'data-update': what, onclick: e => { e.stopPropagation(); send(what, more)(); } }, label);

/** Nothing, or one card: new versions, the update that is running, or how it ended. */
export function card() {
  const u = S.updates; if (!u) return h('div', { id: 'update' });
  const box = (state, ...kids) => h('div', { id: 'update' }, h('div.upd', { 'data-state': state, role: 'status' }, kids));
  if (u.job) return box('running', h('div.upd-top', {}, h('span.spin'), h('b', {}, `Getting ${u.job.name.replace(/ \(.*/, '')}`)), h('p', {}, u.job.text), h('div.meter', { class: u.job.part == null ? 'unknown' : '' }, h('i', { style: `width:${Math.round(100 * (u.job.part ?? .35))}%` })), h('small', {}, 'Your chats stay as they are. New answers wait until it is done.'));
  if (u.result) { const ok = !u.result.bad.length; return box(ok ? 'done' : 'failed', h('div.upd-top', {}, icon(ok ? 'check' : 'hand', 'sm'), h('b', {}, ok ? 'Updated, and it works' : 'The old version is back'), h('button.upd-x', { 'data-update': 'seen', 'aria-label': 'Close', title: 'Close', onclick: send('seen') }, icon('close', 'xs'))), h('p', {}, ok ? u.result.done.join(', ') : u.result.bad.join(' '))); }
  if (u.plan) return box('planned', h('button.upd-top', { 'data-update': 'details', onclick: () => details() }, icon('clock', 'sm'), h('b', {}, u.plan.missed ? 'Planned again for ' + at(u.plan.at) : 'Planned for ' + at(u.plan.at))), h('p', {}, u.plan.missed ? 'It could not run last night. Leave VOSA open and the PC on.' : 'Leave VOSA open and the PC on. It waits while you use the PC.'), h('div.upd-acts', {}, btn('now', 'Update now', '', { ids: u.plan.ids, plan: true }), btn('unplan', 'Cancel', 'ghost')));  // before the list: a plan for something he had put off is shown too, and it starts what was planned, nothing more
  const all = u.found.filter(f => u.card.includes(f.id)), newer = all.filter(f => f.kind !== 'new'), list = newer.length ? newer : all; if (!list.length) return h('div', { id: 'update' });  // what he has comes first
  const fresh = list[0].kind === 'new', ids = list.map(f => f.id), title = list.length === 1 ? list[0].name.replace(/ \(.*/, '') : `${list.length} new versions`;
  return box('new', h('button.upd-top', { 'data-update': 'details', title: 'What is new', onclick: () => details() }, icon('download', 'sm'), h('b', {}, title), h('span.upd-size', {}, GB(sum(list)))), h('p', {}, fresh ? 'A new model that many use, and it fits this PC' : list.length === 1 ? `${list[0].from} to ${list[0].to}` : list.map(f => f.name.replace(/ \(.*/, '')).join(', ')),
    h('div.upd-acts', {}, list.some(f => f.kind === 'prompt') ? h('button.btn.primary', { 'data-update': 'details', onclick: e => { e.stopPropagation(); details(); } }, 'Show the new rules')  // rules are read before they are installed
      : [btn('now', fresh ? 'Get it' : 'Update now', 'primary', { ids }), btn('schedule', 'Schedule', '', { ids })], btn('later', 'Not now', 'ghost', { ids })));
}
function show() { const e = document.getElementById('update'); if (e) patch(e, card(), rise); if (S.view === 'settings:updates') fire('render'); }

function details() {
  const u = S.updates, own = u.found.filter(f => f.kind !== 'new'), picked = new Set(u.plan ? u.plan.ids : (own.length ? own : u.found).filter(f => u.card.includes(f.id)).map(f => f.id));  // ticked is what is planned, else what the card offers; what he put off or took back is only listed
  const row = f => h('label.upd-row', {}, h('input', { type: 'checkbox', checked: picked.has(f.id), 'data-pick': f.id, onchange: e => e.target.checked ? picked.add(f.id) : picked.delete(f.id) }), h('div', {}, h('b', {}, f.name), h('small', {}, f.kind === 'new' ? `New model, ${GB(f.size)}` : `${f.from} to ${f.to}, ${GB(f.size)}`), h('p', {}, f.text)));
  const need = run => async () => { if (!picked.size) { toast('Pick at least one.', true); return false; } await run(); };
  dialog('What is new', [h('div', { id: 'upd-list' }, u.found.map(row)), picked.size ? null : h('p.t3', { style: 'margin-top:12px;font-size:14px' }, 'Nothing is ticked, because you put these off or went back. Tick what you want after all.'), h('p.t3', { style: 'margin-top:12px;font-size:14px' }, 'The new version takes the place of the old one. Each file is checked against its published SHA-256 and tested first; when a test fails, the old version comes back by itself.' + (u.found.some(f => f.kind === 'prompt') ? ' The global prompt is a short text: its shape is checked, and you can go back to the one before in Settings.' : ''))], [
    { label: 'Schedule for 3:00', cls: ' ', run: need(send('schedule', { get ids() { return [...picked]; } })) }, { label: 'Update now', run: need(send('now', { get ids() { return [...picked]; } })) }]);
}

settings.updates = { title: 'Updates', draw: () => {
  const u = S.updates || { found: [], auto: true };
  const row = (t, sub, right) => h('div.upd-set', {}, h('div', {}, h('b', {}, t), h('small', {}, sub)), right);
  return [h('h1.hl', {}, 'Updates'), h('p.lead', {}, 'Newer versions of the engine, the models and the global prompt. Your chats and settings stay.'), h('section.s', { style: 'display:grid;gap:10px;max-width:720px' }, row('Look for new versions once a day', 'Fetches version lists from GitHub and Hugging Face. Nothing about you or this PC is sent.', h('button.switch', { id: 'upd-auto', role: 'switch', 'aria-checked': String(!!u.auto), 'aria-label': 'Look for new versions once a day', class: u.auto ? 'on' : '', onclick: () => send('auto', { on: !S.updates.auto })() })),
    row('Suggest new models too', 'At most one at a time: new, much used, and it has to fit this PC.', h('button.switch', { id: 'upd-new', role: 'switch', 'aria-checked': String(!!u.new), 'aria-label': 'Suggest new models too', class: u.new ? 'on' : '', onclick: () => send('new', { on: !S.updates.new })() })),
    row(u.found.length ? `${u.found.length} new` : u.last ? 'Everything is up to date' : 'New versions', u.last ? `Last look: ${when(u.last)}` : 'Not looked yet', h('div', { style: 'display:flex;gap:8px' }, u.found.length ? h('button.btn', { 'data-update': 'details', onclick: details }, 'Show') : null,
      h('button.btn', { id: 'upd-look', onclick: guardErr(async e => { const b = e.currentTarget; b.disabled = true; b.textContent = 'Looking'; const r = await post('updates', { do: 'look' }).catch(x => { fire('render'); throw x; }); S.updates = r; show(); fire('render'); if (r.wrong.length) toast(r.wrong.every(w => w.startsWith('rules')) ? 'The newer global prompt on GitHub could not be read or is not as it should be, so it is not offered.' : 'Not every list could be fetched. Is there a connection?', true); }) }, 'Look now'))),
    u.old ? row('Go back', `An update replaces the version before. The engine of before (build ${u.old}) stays for one day, in case the new one is worse, and is then deleted by itself.`, h('button.btn', { 'data-update': 'back', onclick: guardErr(async () => { S.updates = await post('updates', { do: 'back' }); show(); fire('render'); toast('The old engine is back'); }) }, 'Go back')) : null,
    u.prompt?.back ? row('Go back to the global prompt of before', `Version ${u.prompt.version} of the rules every chat starts with came with an update. The version before it takes its place again.`, h('button.btn', { 'data-update': 'prompt_back', onclick: guardErr(async () => { if (goingBack) return; goingBack = true; try { S.updates = await post('updates', { do: 'prompt_back' }); } finally { goingBack = false; } show(); fire('render'); toast('The global prompt of before is back'); }) }, 'Go back')) : null)];
} };
on('updates', d => { S.updates = d; show(); });
get('updates').then(d => { S.updates = d; show(); }).catch(() => {});
