// Four quiet sounds and a word from Windows: finished, needs you, stuck, failed. By default only when VOSA is not in front of you.
import { S, h, on, fire, post, get, guardErr } from './core.js';
import { settings } from './pages.js';

const TONES = { done: [[659, .16], [880, .3]], ask: [[587, .16], [587, .28]], stuck: [[392, .22], [349, .36]], fail: [[294, .18], [220, .42]], tap: [[520, .05, .35]] };
const SAY = { done: 'has finished', ask: 'needs you', stuck: 'looks stuck', fail: 'ran into a problem' };
const conf = () => ({ when: 'away', volume: 50, notify: true, tap: false, ...(S.cueSet || {}) });
S.cues = [];  // what was played and shown; the self-tests read it, because they never make a sound
let cx;
function play(kind, force) {
  const c = conf(); if (!force && (c.when === 'never' || c.when === 'away' && document.hasFocus())) return;
  S.cues.push(['sound', kind]); if (S.test || !c.volume) return;
  cx ||= new AudioContext(); cx.resume(); let t = cx.currentTime + .02;
  for (const [f, d, g = 1] of TONES[kind]) { const o = cx.createOscillator(), a = cx.createGain(), v = .16 * g * (c.volume / 100) ** 1.6; o.frequency.value = f; a.gain.setValueAtTime(0, t); a.gain.linearRampToValueAtTime(v, t + .012); a.gain.exponentialRampToValueAtTime(.0004, t + d); o.connect(a).connect(cx.destination); o.start(t); o.stop(t + d + .02); t += d * .55; }
}
function tell(kind, chat, text) {
  if (document.hasFocus() || !conf().notify) return; const c = S.chats.find(x => x.id === chat);
  S.cues.push(['notice', kind, chat]); window.chrome?.webview?.postMessage(`attention ${chat}\t${(c?.title || 'A chat').replace(/\s+/g, ' ')} ${SAY[kind]}\t${(text || '').replace(/\s+/g, ' ').slice(0, 140)}`);
}
const cue = (kind, chat, text) => { play(kind); tell(kind, chat, text); };
const failed = new Set(), t0 = {};
on('block', d => {
  const b = d.block; if (b.type === 'question' && b.answer == null && b.color !== 'grey' && !b._cued) { b._cued = true; if (!failed.has('q' + b.id)) { failed.add('q' + b.id); cue('ask', d.chat, b.title); } }
  if (b.type === 'stuck' && !b.over && !failed.has('s' + b.id)) { failed.add('s' + b.id); cue('stuck', d.chat, b.why); }
  if (b.type === 'error' && !failed.has(d.message)) { failed.add(d.message); cue('fail', d.chat, b.text); }
});
on('turn', d => { if (d.state === 'start') t0[d.message] = Date.now(); if (d.state === 'end') { const long = Date.now() - (t0[d.message] || 0) > 4000; delete t0[d.message]; if (!failed.delete(d.message) && !d.stopped && long) cue('done', d.chat, d.text); } });
on('cue-tap', () => { if (conf().tap) play('tap', true); });
window.chrome?.webview?.addEventListener('message', e => { if (typeof e.data === 'string' && e.data.startsWith('show ')) { const to = e.data.slice(5); to.startsWith('settings:') ? fire('view', to) : fire('open-chat', to); } });

settings.sounds = { title: 'Sounds', draw: () => {
  const c = conf(), save = guardErr(async x => { S.cueSet = { ...conf(), ...x }; await post('settings', { cues: S.cueSet }); fire('render'); });
  const sw = (k, label, note) => h('div.toggle', {}, h('button.switch', { class: c[k] ? 'on' : '', role: 'switch', 'aria-checked': !!c[k], 'aria-label': label, 'data-cue': k, onclick: () => save({ [k]: !c[k] }) }), label, note && h('small', {}, note));
  const vol = h('input', { type: 'range', id: 'cue-volume', min: 0, max: 100, step: 5, value: c.volume, 'aria-label': 'Volume', style: `--v:${c.volume}%;width:240px`, oninput: () => vol.style.setProperty('--v', vol.value + '%'), onchange: () => { save({ volume: +vol.value }); play('done', true); } });
  return [h('h1.hl', {}, 'Sounds'), h('p.lead', {}, 'Quiet signals for when you look away.'),
    h('section.s', {}, h('h2.sh', {}, 'When to play'), h('div.seg', { style: 'margin-top:8px' }, [['away', 'Only when VOSA is not in front'], ['always', 'Always'], ['never', 'Never']].map(([k, t]) => h('button', { class: c.when === k ? 'on' : '', 'data-when': k, onclick: () => save({ when: k }) }, t))), h('div', { style: 'display:flex;gap:14px;align-items:center;margin-top:16px;font-size:13.5px' }, 'Volume', vol)),
    h('section.s', {}, h('h2.sh', {}, 'The sounds'), [['done', 'Finished'], ['ask', 'Needs you'], ['stuck', 'Looks stuck'], ['fail', 'Something failed']].map(([k, t]) => h('div.block', {}, t, h('span.st', {}, h('button.btn', { 'data-play': k, onclick: () => play(k, true) }, 'Play'))))),
    h('section.s', {}, h('h2.sh', {}, 'More'), sw('notify', 'Windows notification and flashing taskbar button', 'only when VOSA is not in front'), sw('tap', 'A soft tap when a chess piece moves'))];
} };
