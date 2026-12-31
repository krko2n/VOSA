// Bring over from Claude Code: show what was found, let him tick, copy only that.
import { h, get, post, toast, dialog } from './core.js';

const KINDS = { skill: 'Skills', command: 'Commands, as prompts behind /', helper: 'Helpers (sub-agents)', plugin: 'Plugins', server: 'Tool servers (MCP)', mine: 'Your instructions', style: 'Output styles, as personas' };
const STATE = { new: '', differs: 'different here', same: 'already here' }, SIDE = ['new', 'differs', 'same'];
/** still(): false when he has gone on to something else while it was looking. */
export async function bringOver(from, done, still = () => true) {
  toast(/^([A-Za-z]:|[\\/~%]|$)/.test(from.trim().replace(/^"/, '')) ? 'Looking' : 'Downloading from GitHub');
  const d = await get('import', { from }); if (!still()) return;
  const picked = new Set(d.items.filter(x => x.tick).map(x => x.id)), can = x => x.state !== 'same' && !x.locked;
  const go = h('span.t3', { role: 'status' }), count = () => { go.textContent = picked.size ? `${picked.size} chosen` : 'Nothing chosen'; };
  const row = x => { const c = h('input', { type: 'checkbox', checked: picked.has(x.id), disabled: !can(x), onchange: () => { picked[c.checked ? 'add' : 'delete'](x.id); count(); } });
    return h('label.upd-row.bring', { 'data-import': x.id }, c, h('div.what', {}, x.name, STATE[x.state] && h('span.tag2', {}, STATE[x.state]), x.about && h('small', {}, x.about), x.state === 'differs' && h('small', {}, 'Ticking it replaces the one here. A copy is kept.'), x.note && h('small', { class: x.locked ? 'warn' : '' }, x.note))); };
  const group = ([k, name]) => {
    const l = d.items.filter(x => x.kind === k).sort((a, b) => SIDE.indexOf(a.state) - SIDE.indexOf(b.state)), free = l.filter(can), old = l.filter(x => x.state === 'same'), now = l.filter(x => x.state !== 'same'); if (!l.length) return null;
    const rows = h('div'), all = h('button.btn.ghost', { type: 'button', onclick: () => { const on = !free.every(x => picked.has(x.id)); free.forEach(x => picked[on ? 'add' : 'delete'](x.id)); draw(); count(); } });
    const draw = () => { all.textContent = free.every(x => picked.has(x.id)) ? 'Untick all' : 'Tick all'; all.setAttribute('aria-label', `${all.textContent}: ${name}`); rows.replaceChildren(...now.map(row)); }; draw(); rows.addEventListener('change', () => { all.textContent = free.every(x => picked.has(x.id)) ? 'Untick all' : 'Tick all'; });
    return h('section', { 'data-kind': k }, h('div.bring-head', {}, h('b', {}, name), h('span.t3', {}, l.length), free.length > 1 && all), rows, old.length ? h('details.bring-left', {}, h('summary', {}, `Already here: ${old.length}`), h('p', {}, old.map(x => x.name).join(', '))) : null); };
  const left = d.left.length ? h('details.bring-left', { open: !d.items.length }, h('summary', {}, `Stays behind: ${d.left.length}`), d.left.map(x => h('p', {}, h('b', {}, x.name), ' ', x.why))) : null; count();
  const some = d.items.some(can), box = dialog('What to bring over', [h('p.t2.what', {}, 'Found in ', h('span.mono', {}, d.from)), d.stranger && d.items.length && h('p.warn', {}, 'This was written by somebody else. Skills tell the model what to do, so choose only what you trust.'),
    d.items.length ? [!some && h('p.t2', {}, 'Nothing new. Everything that can come over is here already.'), Object.entries(KINDS).map(group)] : h('p.empty', {}, 'There is nothing here that VOSA can use. Give the folder that holds the skills, the plugin or the .claude folder.'), left],
    some ? [{ label: 'Bring over', wait: 'Bringing over ...', run: async () => {
      if (!picked.size) { toast('Tick something first.', true); return false; }
      const r = await post('import', { from, ids: [...picked] }); await done?.(); box.close();
      const said = [`${r.done.length} brought over.`, r.asleep.length && `${r.asleep.length} of them ${r.asleep.length > 1 ? 'have' : 'has'} tools that are still off. They are programs, so you start them yourself under Plugins.`, r.kept && `What was here before is in ${r.kept}.`].filter(Boolean);
      if (r.bad.length || r.asleep.length || r.kept) dialog(r.bad.length ? 'Not everything came over' : 'Done', [said.map(x => h('p.t2.what', {}, x)), r.bad.map(b => h('p.t2.what', {}, h('b', {}, b.name), ': ', b.why))], []); else toast(said[0]);
      return false; } }] : []);
  box.classList.add('wide'); if (some) box.querySelector('.acts').prepend(go); (box.querySelector('input:not(:disabled)') || box.querySelector('.acts .btn')).focus({ focusVisible: false });
}
