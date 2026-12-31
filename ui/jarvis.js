// The settings of Jarvis: the switch, his screen, listening and speaking. The orb itself is drawn by VOSA.exe, not by this page.
import { S, h, icon, get, post, on, fire, guardErr } from './core.js';
import { settings } from './pages.js';
import { KEYS } from './palette.js';

let J = null;
const load = guardErr(async () => { J = await get('jarvis'); if (S.view === 'settings:jarvis') fire('render'); });
const tell = guardErr(async d => { await post('jarvis', d); await load(); });
on('jarvis', d => { if (J && ('on' in d || 'monitor' in d || 'word' in d)) load(); else if (J && 'state' in d) { J.state = d.state; const e = document.getElementById('j-state'); if (e) e.textContent = WORDS[d.state] || 'Ready'; } });
KEYS.push(['Ctrl+Alt+J', 'Speak to Jarvis, also when VOSA is closed']);
const COLOURS = [['#F5AE3D', 'Gold', 'he waits for "Hey Jarvis", or speaks and swings with his voice'], ['#4FD8CC', 'Blue-green', 'he hears you: just talk'], ['#FF7F35', 'Orange, fast', 'he works on it'], ['#9A9A9A', 'Grey', 'his microphone is closed'], ['#FF6B61', 'Red', 'there is no microphone']];
const WAYS = [['"Bye"', 'he waits for "Hey Jarvis" again'], ['"Thank you for today", "Good night", "You can switch off"', 'he switches himself off. Your own words work too, in English and Czech'],
  ['"KYS"', 'the short way to switch him off'], ['"Stop"', 'he stops what he does']];
const WORDS = { idle: 'Ready', hear: 'Listening', think: 'Thinking', work: 'Working', speak: 'Speaking', ask: 'Waits for your answer', deaf: 'No microphone', off: 'Off' };
const sw = (k, label, note, v = J[k]) => h('div.toggle', {}, h('button.switch', { class: v ? 'on' : '', role: 'switch', 'aria-checked': !!v, 'aria-label': label, 'data-jarvis': k, onclick: () => tell({ do: k, on: !v }) }), label, note && h('small', {}, note));

/** The monitors as they stand on the desk. A click makes one his; the dot is where the orb stands. */
function monitors() {
  const L = J.screens, x0 = Math.min(...L.map(m => m.all[0])), y0 = Math.min(...L.map(m => m.all[1])), w = Math.max(...L.map(m => m.all[2])) - x0, t = Math.max(...L.map(m => m.all[3])) - y0;
  const wide = Math.min(620, 260 * L.length), k = wide / w;
  return h('div.desk', { role: 'radiogroup', 'aria-label': 'The screen he works on', style: `width:${wide}px;height:${Math.round(t * k)}px` }, L.map(m => {
    const own = J.screen === m.name, p = J.places[m.name] || [1, 1], a = m.all;
    return h('button.mon', { class: own ? 'on' : '', role: 'radio', 'aria-checked': own, 'aria-label': m.title + (m.main ? ', the main one' : ''), 'data-monitor': m.name, onclick: () => tell({ do: 'monitor', name: m.name }),
      style: `left:${(a[0] - x0) * k}px;top:${(a[1] - y0) * k}px;width:${(a[2] - a[0]) * k - 8}px;height:${(a[3] - a[1]) * k}px` },
    h('b', {}, m.title), h('span', {}, `${a[2] - a[0]} x ${a[3] - a[1]}${m.main ? ', main' : ''}`), own && h('i.dot', { style: `left:calc(9px + ${p[0]} * (100% - 34px));top:calc(9px + ${p[1]} * (100% - 34px))` }));
  }));
}

settings.jarvis = { title: 'Jarvis', draw: () => {
  if (!J) { load(); return [h('h1.hl', {}, 'Jarvis')]; }
  const type = h('input.field', { id: 'j-order', placeholder: 'For example: open the calculator', style: 'width:340px', 'aria-label': 'Order for Jarvis', onkeydown: e => { if (e.key === 'Enter' && type.value.trim()) { const t = type.value.trim(); type.value = ''; tell({ do: 'order', text: t }); } } });
  const mic = h('select.field', { style: 'width:340px', 'aria-label': 'Microphone', id: 'j-mic', onchange: e => tell({ do: 'mic', value: e.target.value }) }, h('option', { value: '' }, 'The one Windows uses'), J.mics.map(m => h('option', { value: m, selected: m === J.mic }, m)));
  return [h('h1.hl', {}, 'Jarvis'), h('p.lead', {}, 'Say "Hey Jarvis". He greets you and then listens; or say at once what you want. He works from the corner of the screen, also when this window is closed.'),
    h('section.s', {}, sw('on', 'Jarvis on this PC', J.on ? h('span', { id: 'j-state' }, WORDS[J.state] || 'Ready') : 'off until you switch it on, on each PC'), J.note && h('p', { role: 'alert', style: 'color:var(--red)' }, J.note)),
    h('section.s', {}, h('h2.sh', {}, J.screens.length > 1 ? 'His screen' : 'His place'), h('p', {}, J.screens.length > 1 ? 'He opens windows there and works there. Click the other one, or drag the orb over.' : 'Drag the orb where you like it.'), monitors(),
      J.places[J.screen] && h('button.btn', { style: 'margin-top:12px', id: 'j-corner', onclick: () => tell({ do: 'corner' }) }, 'Back to the corner'), h('div', { style: 'margin-top:10px' }, sw('hidden', 'Hide the orb until I call him', ''), sw('moves', 'The orb moves while he listens, works and speaks', ''))),
    h('section.s', {}, h('h2.sh', {}, 'Listening'), sw('word', 'Listen for "Hey Jarvis"', J.word ? 'nothing is recorded before his name' : 'the microphone is closed; click the orb or press Ctrl+Alt+J'), sw('talk', 'Go on listening for a minute after an answer', 'then you can talk on without his name'),
      h('p', { style: 'margin:12px 0 8px' }, 'How long you may pause before he begins'), h('div.seg', { role: 'radiogroup', 'aria-label': 'How long you may pause', style: 'margin-bottom:6px' }, [[1, 'Short, 1 s'], [2, 'Normal, 2 s'], [3, 'Long, 3 s']].map(([k, t]) => h('button', { class: J.breath === k ? 'on' : '', role: 'radio', 'aria-checked': J.breath === k, 'data-breath': k, onclick: () => tell({ do: 'breath', value: k }) }, t))),
      h('div', { style: 'display:grid;gap:10px;margin-top:8px' }, mic, h('div.seg', { role: 'radiogroup', 'aria-label': 'Language you speak', style: 'justify-self:start' }, [['en', 'English'], ['cs', 'Czech'], ['auto', 'Both']].map(([k, t]) => h('button', { class: J.language === k ? 'on' : '', role: 'radio', 'aria-checked': J.language === k, 'data-lang': k, onclick: () => tell({ do: 'language', value: k }) }, t))))),
    h('section.s', {}, h('h2.sh', {}, 'Answering'), sw('speak', 'Speak the answers', 'off: only the words beside the orb'), h('button.btn', { style: 'margin-top:6px', onclick: () => fire('view', 'settings:voice') }, 'Choose his voice')),
    h('section.s', {}, h('h2.sh', {}, 'His colours'), COLOURS.map(([c, a, b]) => h('div.block', {}, h('i', { style: `width:14px;height:14px;border-radius:50%;flex:none;background:${c}` }), a, h('span.st', {}, b)))),
    h('section.s', {}, h('h2.sh', {}, 'Ending a talk'), WAYS.map(([a, b]) => h('div.block', {}, a, h('span.st', {}, b)))),
    J.on && h('section.s', {}, h('h2.sh', {}, 'Type an order'), h('p', {}, 'The same as speaking, for rooms where nobody should talk.'), type),
    J.timers.length > 0 && h('section.s', {}, h('h2.sh', {}, 'Timers and reminders'), J.timers.map(t => h('div.block', {}, t.text || `Timer, ${t.long}`, h('span.st', {}, new Date(t.at * 1000).toLocaleString('en-GB', { weekday: 'short', ...(t.at * 1000 - Date.now() > 6 * 864e5 ? { day: 'numeric', month: 'short' } : {}), hour: '2-digit', minute: '2-digit' }))))),
    h('section.s', {}, h('h2.sh', {}, 'What he does'), [['At once, without a model', 'volume, music, timers, reminders, opening, closing and moving windows, lock, screenshot, time'], ['With the small model', 'questions, what is on your screen, clicking and typing in programs'],
      ['With the big model', 'longer work: he opens a chat in VOSA and tells you when it is ready'], ['Only after your click', 'sending, buying, deleting, passwords'], ['Never', 'games, terminals and system tools']].map(([a, b]) => h('div.block', {}, a, h('span.st', {}, b))),
      J.chat && h('button.btn', { style: 'margin-top:14px', onclick: () => fire('open-chat', J.chat) }, 'Read what was said today'))];
} };
