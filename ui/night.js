// Night job: what it may do is ticked before it starts; in the morning a card says what was done and what was left out.
import { S, h, icon, fire, dialog, actions } from './core.js';
import { drawers, inline } from './blocks.js';

const MAY = [['files', 'Create and change files in this project', true], ['commands', 'Run commands and tests in this project', true],
  ['delete', 'Delete files in this project', false, 'you can bring them back with "Go back"'], ['install', 'Install packages into this project', false, 'uses the internet'], ['web', 'Read web pages and search the web', false, 'uses the internet']];
/** Asks before the start; the promise gives the list of what is allowed. Cancel leaves the message in the box. */
actions.night = () => new Promise(start => {
  const row = ([id, label, on, note]) => h('label.ck', {}, h('input', { type: 'checkbox', 'data-may': id, checked: on }), h('span', {}, label, note && h('small.t3', {}, ', ' + note)));
  dialog('Night job', [h('p.t2', {}, 'It works alone, without a time limit, and the PC stays awake. Nobody can answer at night, so choose now what it may do.'), h('div', { id: 'night-may' }, MAY.map(row)),
    h('p.t3', { style: 'margin-top:14px;font-size:14px' }, 'Never at night: anything outside the project, Windows and the C: drive, passwords, payments, sending messages, git push and publishing, and tools of plugins that do more than look, unless you allowed them in this chat before. What is not allowed is left out and listed in the morning.')],
  [{ label: 'Start night job', run: () => { start([...document.querySelectorAll('#night-may input:checked')].map(i => i.dataset.may)); } }]);
});

const clock = t => new Date(t * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
const long = s => s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : (m => `${Math.floor(m / 60)} h ${m % 60} min`)(Math.round(s / 60));
const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
const TITLE = { done: 'Night job finished', stopped: 'Night job stopped', failed: 'Night job ended with an error', cut: 'Night job broke off, because VOSA or the PC was closed. It is not finished' };
drawers.night = b => {
  const say = () => fire('say', 'These things were left out in the night job, because nobody could be asked:\n' + b.skipped.map(x => `- ${[x.title.replace(/\?$/, ''), x.what.slice(0, 300)].filter(Boolean).join(': ')}`).join('\n') + '\nDo them now, as far as they are still needed. I am here and answer your questions.');
  return h('div.card.nightrep', { 'data-b': b.id, 'data-night': b.state }, h('h4', {}, icon('clock', 'sm'), TITLE[b.state] || TITLE.done, h('small', {}, b.end ? `${clock(b.start)} to ${clock(b.end)}, ${long(b.end - b.start)}` : `started ${clock(b.start)}`)),
    h('p', {}, [many(b.files, 'file changed', 'files changed'), many(b.commands, 'command', 'commands'), b.tests && `last test run: ${b.tests}`, b.restarts ? `model started again ${many(b.restarts, 'time', 'times')}` : ''].filter(Boolean).join(', ') + '.'),
    b.skipped.length ? [h('h5', {}, 'Left out, because you had not allowed it'), h('ul', {}, b.skipped.map(x => h('li', {}, x.title.replace(/\?$/, ''), x.what && [x.title && ': ', h('code', {}, x.what.slice(0, 200))], x.times > 1 && ` (${x.times} times)`, h('small', {}, x.why))))] : h('p.t3', {}, 'Nothing had to be left out.'),
    b.decided.length ? [h('h5', {}, 'Decided without you'), h('ul', {}, b.decided.map(x => h('li', {}, inline(x.title), ' ', h('b', {}, x.answer))))] : null,
    b.state === 'cut' && h('p.t2', {}, 'What was done until then is kept. Write "continue" and it goes on where it stopped; press "Night job" before you send it if you are leaving again.'),
    b.skipped.length ? h('div.acts', {}, h('button.btn.primary', { id: 'night-rest', disabled: !!S.live, onclick: say }, 'Do the left-out things now')) : null);
};
