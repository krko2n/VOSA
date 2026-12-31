// Bring over from Claude Code: show what was found, let him tick, copy only that.
import { h, get, post, toast, guardErr, dialog } from './core.js';

const KINDS = { skill: 'Skills', command: 'Commands, as prompts behind /', helper: 'Helpers (sub-agents)', plugin: 'Plugins', server: 'Tool servers (MCP)', mine: 'Your instructions', style: 'Output styles, as personas' };
const STATE = { same: 'already here', differs: 'here in another version' };
export async function bringOver(from, done) {
  toast(/^[\w.-]+\/[\w.-]+$|github\.com/.test(from.trim()) ? 'Downloading from GitHub' : 'Looking');
  const d = await get('import', { from }), picked = new Set(d.items.filter(x => x.tick).map(x => x.id)), stranger = d.items.length && !/^([A-Za-z]:|[\\/]|~|%|$)/.test(from.trim());
  const go = h('span'), count = () => { go.textContent = picked.size ? `${picked.size} chosen` : 'Nothing chosen'; };
  const row = x => { const c = h('input', { type: 'checkbox', checked: picked.has(x.id), disabled: x.state === 'same' || !!x.locked, onchange: () => { picked[c.checked ? 'add' : 'delete'](x.id); count(); } });
    return h('label.upd-row.bring', { 'data-import': x.id }, c, h('div', { style: 'min-width:0;overflow-wrap:anywhere' }, x.name, STATE[x.state] && h('span.tag2', {}, STATE[x.state]), h('small', {}, x.about), x.note && h('small', { style: x.locked ? 'color:var(--orange)' : '' }, x.note))); };
  const group = ([k, name]) => { const l = d.items.filter(x => x.kind === k), free = l.filter(x => x.state !== 'same' && !x.locked); if (!l.length) return null; const rows = h('div', {}, l.map(row));
    return h('section', { 'data-kind': k }, h('div.bring-head', {}, h('b', {}, name), h('span.t3', {}, l.length), free.length > 1 && h('button.btn.ghost', { type: 'button', onclick: () => { const all = free.every(x => picked.has(x.id)); free.forEach(x => picked[all ? 'delete' : 'add'](x.id)); rows.replaceChildren(...l.map(row)); count(); } }, 'All or none')), rows); };
  const left = d.left.length ? h('details.bring-left', {}, h('summary', {}, `Stays behind: ${d.left.length}`), d.left.map(x => h('p', {}, h('b', {}, x.name), ' ', x.why))) : null; count();
  const box = dialog('What to bring over', [h('p.t2', {}, 'Found in ', h('span.mono', {}, d.from)), stranger && h('p', { style: 'color:var(--orange);font-size:14px;margin-top:6px' }, 'This was written by somebody else. Skills tell the model what to do, so choose only what you trust.'), d.items.length ? Object.entries(KINDS).map(group) : h('p.empty', {}, 'Nothing here that VOSA can use.'), left],
    d.items.length ? [{ label: 'Bring over', run: async () => {
      if (!picked.size) { toast('Tick something first.', true); return false; }
      const old = d.items.filter(x => picked.has(x.id) && x.state === 'differs').length, r = await post('import', { from, ids: [...picked] });
      done?.(); if (r.bad.length) dialog('Not everything came over', r.bad.map(b => h('p.t2', {}, h('b', {}, b.name), ': ', b.why)), []);
      toast(`${r.done.length} brought over${old && r.kept ? '. The versions from before are in data\\before-import' : ''}`); } }] : []);
  box.classList.add('wide'); box.querySelector('.acts').prepend(go); go.className = 't3'; go.style.marginRight = 'auto';
}
