// Settings, Auto: how Auto chooses, what it has learned from the good and bad buttons, and a button that deletes all of it.
import { h, get, post, when, dialog, guardErr, fire } from './core.js';
import { settings } from './pages.js';

const mark = o => o == null ? h('span.t3', {}, 'not rated') : o ? h('span', { style: 'color:var(--green)' }, 'good') : h('span', { style: 'color:var(--red)' }, 'bad');
settings.auto = { title: 'Auto', draw: () => {
  const box = h('div', { id: 'auto-page' }), show = d => {
    const sw = h('button.switch', { id: 'learn-on', role: 'switch', class: d.on ? 'on' : '', 'aria-checked': d.on, 'aria-label': 'Learn from my ratings', onclick: guardErr(async () => show(await post('learn', { do: 'on', on: !d.on }))) });
    box.replaceChildren(...[h('section.s', {}, h('h2.sh', {}, 'Learning'), h('div.toggle', {}, sw, 'Learn from my ratings', h('small', {}, 'everything stays on the SSD; your words are not kept in this list')),
      h('div.meter', { style: 'margin:14px 0 6px', role: 'img', 'aria-label': `${d.rated} of ${d.need} rated` }, h('i', { style: `width:${Math.min(100, 100 * d.rated / d.need)}%` })),
      h('p', { id: 'learn-state' }, d.use ? 'Auto uses what it learned, because it beats the fixed rules on tasks it had not seen.' : d.rated < d.need ? `${d.rated} of ${d.need} answers rated. Until then Auto keeps its fixed rules.` : 'Auto keeps its fixed rules, because what it learned has not proved to be better.', d.note && h('small', { style: 'display:block' }, d.note))),
    h('section.s', {}, h('h2.sh', {}, 'Fixed rules'), [['Everyday, code, pictures and videos', 'Qwen4 35B'], ['"Uncensored", "no refusals"', 'Qwen4 35B Abliterated'], ['Czech letters, stories and articles, hard logic', 'Mistral 5 Nano 95B'], ['Voice calls, PCs with little memory', 'Gemma 4 E4B']].map(([a, b]) => h('div.block', {}, a, h('span.st', {}, b)))),
    d.models.length ? h('section.s', {}, h('h2.sh', {}, 'Your answers so far'), h('table.t.tight', {}, h('tr', {}, ['Model', 'Answers', 'Rated', 'Good', 'Speed'].map(x => h('th', {}, x))), d.models.map(m => h('tr', {}, h('td', {}, m.name), h('td', {}, m.n), h('td', {}, m.rated), h('td', {}, m.rated ? Math.round(100 * m.good) + '%' : '-'), h('td', {}, m.speed ? Math.round(m.speed) + ' tokens/s' : '-'))))) : null,
    d.last.length ? h('section.s', {}, h('h2.sh', {}, 'The last choices'), h('table.t.tight', { id: 'learn-last' }, d.last.map(r => h('tr', {}, h('td', {}, when(r.t)), h('td', {}, r.name), h('td', {}, r.auto ? 'Auto: ' + r.why : 'chosen by you'), h('td', {}, mark(r.outcome)))))) : null,
    h('button.btn', { id: 'learn-clear', style: 'margin-top:18px', onclick: () => dialog('Delete the list and what Auto learned?', h('p.t2', {}, 'Your chats stay. Auto goes back to its fixed rules.'), [{ label: 'Delete', cls: 'red', run: async () => show(await post('learn', { do: 'clear' })) }]) }, 'Delete the list')].filter(Boolean));
  };
  guardErr(async () => show(await get('learn')))();
  return [h('h1.hl', {}, 'Auto'), h('p.t2', {}, 'Auto picks a model for every message. The reason stands above each answer.'), box];
} };
