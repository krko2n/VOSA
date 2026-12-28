// The small "i" at every model: a card when the pointer rests on it, a tab with everything on a click.
import { S, h, get, on, fire, closePop, actions } from './core.js';
import { TABS, bodies, show } from './panes.js';

let facts = null, card = null, timer;
const load = async () => facts ||= await get('about').catch(() => ({}));
const nameOf = id => S.models.find(m => m.id === id)?.name || facts?.[id]?.name || 'this model';
const speed = f => f.here ? [`${Math.round(f.here)} tokens/s`, 'measured on this PC'] : [f.speed, f.measured ? 'measured on this PC' : /^not |^-|faster/.test(f.speed) ? '' : 'estimated'];
const gone = () => { clearTimeout(timer); card?.remove(); card = null; };
/** The button. Works with the pointer, the keyboard and a finger. */
export function info(id) {
  if (id.startsWith('voice:')) id = 'speaking';
  const open = async e => { const b = e.currentTarget; clearTimeout(timer); timer = setTimeout(async () => { await load(); if (!b.isConnected || !facts[id]) return; gone(); const f = facts[id], [sp, how] = speed(f), r = b.getBoundingClientRect();
    card = h('div.infocard', { role: 'tooltip' }, h('b', {}, nameOf(id)), h('p', {}, f.for), ...[['Speed here', sp, how], ['Size', f.gb + ' GB'], ['Memory needed', f.mem]].map(([a, x, y]) => h('div', {}, h('span', {}, a), h('span', {}, x, y && h('small', {}, y)))), h('small', {}, 'Click for strengths, weaknesses and test results'));
    document.getElementById('float').append(card); const c = card.getBoundingClientRect(); card.style.left = Math.max(8, Math.min(r.right + 8 + c.width < innerWidth ? r.right + 8 : r.left - c.width - 8, innerWidth - c.width - 8)) + 'px'; card.style.top = Math.max(8, Math.min(r.top - 10, innerHeight - c.height - 8)) + 'px'; }, 180); };
  return h('button.info', { 'data-info': id, 'aria-label': 'About ' + nameOf(id), onpointerenter: open, onfocus: open, onpointerleave: gone, onblur: gone, onclick: async e => { e.stopPropagation(); e.preventDefault(); gone(); closePop(); await load(); S.about = id; S.view === 'home' || S.view === 'chat' ? show('about') : fire('view', 'model:' + id); } }, 'i');
}
/** Everything about one model. */
export function about(id) {
  const f = facts?.[id]; if (!f) { load().then(() => facts[id] && fire('render')); return h('p.empty', {}, 'Nothing is known about this model yet.'); }
  const [sp, how] = speed(f), list = (t, a) => a?.length ? [h('h2.sh', {}, t), h('ul', {}, a.map(x => h('li', {}, x)))] : null, line = (a, b, c) => h('div.row', {}, h('span', {}, a), h('span', {}, b, c && h('small', {}, c)));
  return h('div.about', { 'data-about': id }, h('h2.hl', {}, nameOf(id)), h('p.lead', {}, f.for), line('Speed on this PC', sp, how), line('Size on the SSD', f.gb + ' GB'), line('Memory needed', f.mem), line('Suitable PC', f.pc), f.date && line('Published', new Date(f.date).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })),
    h('h2.sh', {}, 'What to expect'), h('p', {}, f.expect, h('small', { style: 'display:block;color:var(--text-3)' }, 'From its maker and from experience, not measured.')), list('Best jobs', f.best), list('Strengths', f.pro), list('Weaknesses', f.con),
    h('h2.sh', {}, 'Our own tests'), f.tests.length ? f.tests.map(([a, b]) => line(a, b)) : h('p.t3', {}, 'Not tested on this PC yet. What stands here comes from its maker.'));
}
actions.info = info; TABS.about = 'Model'; bodies.about = () => h('div.pbody', {}, about(S.about || (S.models.some(m => m.id === 'qwen4-small') ? 'qwen4-small' : 'qwen4-35b')));
addEventListener('scroll', () => card && gone(), true); addEventListener('keydown', e => e.key === 'Escape' && gone()); on('render', gone);
import('./pages.js').then(({ pages }) => { pages.model = id => h('div.page', {}, h('button.btn.ghost', { id: 'about-back', style: 'margin-bottom:10px', onclick: () => fire('view', 'models') }, 'Back to all models'), about(id)); });
