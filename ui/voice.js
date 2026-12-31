// Dictation, reading aloud, the voice call and the voice settings.
import { actions, S, h, icon, get, post, on, fire, toast, guardErr } from './core.js';
import { pages, settings } from './pages.js';
import { openChat } from './thread.js';

// ---------- microphone: 16 kHz mono pieces, cut at pauses ----------
export const mic = { source: () => navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } }) };  // the self-tests put a recorded file here
function wav(parts) {
  const n = parts.reduce((a, p) => a + p.length, 0), b = new ArrayBuffer(44 + n * 2), v = new DataView(b), s = (o, t) => [...t].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  s(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); s(8, 'WAVEfmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); s(36, 'data'); v.setUint32(40, n * 2, true);
  let o = 44; for (const p of parts) for (const x of p) { v.setInt16(o, Math.max(-1, Math.min(1, x)) * 32767, true); o += 2; } return b;
}
async function hear({ level, piece, pause = 650 }) {
  const stream = await mic.source().catch(e => { throw new Error({ NotFoundError: 'No microphone was found. Connect one and try again.', NotAllowedError: 'The microphone is not allowed. Allow it for desktop apps in Windows under Settings, Privacy, Microphone.', NotReadableError: 'Another program uses the microphone. Close it and try again.' }[e.name] || e.message); }), cx = new AudioContext({ sampleRate: 16000 }), src = cx.createMediaStreamSource(stream);
  await cx.audioWorklet.addModule('/ui/mic.js'); const node = new AudioWorkletNode(cx, 'mic', { numberOfOutputs: 0 }); src.connect(node);
  let parts = [], pre = [], talking = false, quiet = 0, loud = 0, floor = .004, muted = false;
  const flush = async () => { const p = parts; parts = []; talking = false; quiet = loud = 0; if (p.reduce((a, x) => a + x.length, 0) > 4000) await piece(wav(p)); };
  node.port.onmessage = e => {
    const x = e.data; if (muted) return; const r = Math.sqrt(x.reduce((a, v) => a + v * v, 0) / x.length), ms = x.length / 16; level?.(r);
    if (!talking) floor = Math.min(.02, floor * .97 + r * .03); const on = r > Math.max(.008, floor * 2.6);
    if (on) { loud += ms; quiet = 0; } else quiet += ms;
    if (!talking) { pre.push(x); if (pre.length > 12) pre.shift(); if (on && loud > 90) { talking = true; parts = pre; pre = []; } if (!on) loud = 0; } else { parts.push(x); if (quiet > pause) flush(); }
  };
  return { mute: m => { muted = m; }, get muted() { return muted; }, async stop() { if (talking) await flush(); stream.getTracks().forEach(t => t.stop()); await cx.close(); } };
}

// ---------- dictation: the words go into the message box, the answer stays text ----------
let dict = null;
on('dictate', guardErr(async () => {
  const b = () => document.getElementById('dictate');
  if (dict) { const d = dict; dict = null; b()?.classList.remove('live'); await d.stop(); return; }
  dict = await hear({ pause: 700, level: r => { const e = b(); if (e) e.style.setProperty('--lv', Math.min(1, r * 14)); }, piece: guardErr(async w => {
    const r = await (await fetch('/api/listen', { method: 'POST', body: w })).json(); if (r.error) throw new Error(r.error); if (!r.text) return;
    const ta = document.querySelector('.composer textarea'); S.text = ((S.text || '').trim() + ' ' + r.text).trim(); if (ta) { ta.value = S.text; ta.dispatchEvent(new Event('input')); }
  }) }); b()?.classList.add('live');
}));

// ---------- playing: one queue, so sentences never overlap ----------
let playing = null; const queue = [];
function next() { if (playing || !queue.length) return; const q = queue.shift(), a = playing = new Audio(q.url); a.onended = a.onerror = () => { URL.revokeObjectURL(q.url); playing = null; q.done?.(); next(); }; a.play().catch(() => a.onerror()); }
const play = (url, done) => { queue.push({ url, done }); next(); };
const hush = () => { queue.length = 0; playing?.pause(); playing = null; };
on('speak', guardErr(async m => { if (playing) return hush(); const r = await fetch('/api/speak', { method: 'POST', body: JSON.stringify({ text: m.text }) }); if (!r.ok) throw new Error((await r.json()).error); play(URL.createObjectURL(await r.blob())); }));

// ---------- the call ----------
const C = { on: false, lines: [], notes: [], work: null, level: 0, state: '', t0: 0, caps: true };
on('call', guardErr(async ev => {
  if (ev?.state) return onCall(ev);
  if (C.on) return fire('view', 'call');
  Object.assign(C, { on: true, lines: [], notes: [], work: null, question: null, talker: null, worker: null, state: 'Connecting', t0: Date.now(), ear: null, chat: null }); fire('view', 'call');
  try {
    const r = await post('call', { do: 'start', chat: S.callChat || null }); Object.assign(C, r, { state: 'Listening to you' });
    C.ear = await hear({ level: r => { C.level = r; meter(); }, piece: async w => {
      hush(); C.state = 'Thinking'; paint(); const d = await (await fetch('/api/call_turn', { method: 'POST', body: w })).json(); if (d.error) toast(d.error, true); C.state = 'Listening to you'; paint(); } });
    paint();
  } catch (e) { C.on = false; fire('view', 'home'); if (C.worker) post('call', { do: 'end' }).catch(() => {}); throw e; }
}));
const end = guardErr(async () => { C.state = 'Ending the call'; paint(); hush(); await C.ear?.stop().catch(e => toast(e.message, true)); let r; try { r = await post('call', { do: 'end' }); } catch (e) { C.on = false; fire('view', 'home'); throw e; } C.on = false; S.callEnd = r; await openChat(r.chat); });
export function onCall(d) {
  if (d.state === 'heard') C.lines.push(['You', d.text]);
  if (d.state === 'say') { C.state = 'Speaking'; const l = C.lines.at(-1); if (l && l[0] === 'AI' && d.n > 1) l[1] += ' ' + d.text; else C.lines.push(['AI', d.text]); fetch('/api/call_audio?name=' + d.audio).then(r => r.blob()).then(b => play(URL.createObjectURL(b))); }
  if (d.state === 'notes') C.notes = d.notes; if (d.state === 'work') C.work = d; if (d.state === 'question') C.question = d.text;
  paint();
}

const paint = () => { if (S.view === 'call') { const o = document.getElementById('call'); if (o) o.replaceWith(view()); } };
const bars = []; const meter = () => { bars.push(C.level); if (bars.length > 28) bars.shift(); document.querySelectorAll('#level i').forEach((e, i) => { e.style.height = Math.max(4, Math.min(38, (bars[i] || 0) * 420)) + 'px'; }); };
function view() {
  const s = Math.round((Date.now() - C.t0) / 1000), who = (t, n, on) => h('div.who', { class: on ? 'on' : '' }, h('b', {}, t), h('small', {}, n)), w = { waiting: 'gets the task', running: 'works on it now', done: 'finished a task', held: 'starts when the call ends' }[C.work?.work] || 'when there is work';
  return h('div.call', { id: 'call' }, h('div.callmain', {}, h('div', { style: 'display:flex;align-items:baseline;gap:16px' }, h('h1.hl', {}, 'On a call'), h('span.t3', { id: 'calltime' }, `${Math.floor(s / 60)} min ${s % 60} s`)), h('div', { id: 'level' }, Array.from({ length: 28 }, () => h('i'))), h('p.t3', { id: 'callstate' }, C.ear?.muted ? 'Muted' : C.state),
    h('div', { style: 'display:flex;align-items:center;gap:14px;margin:22px 0 30px' }, who(`${C.talker || 'Ornith 1.5 9B'} listens and takes notes`, 'fast, so the PC does not lag', true), icon('right', 'sm'), who(`${C.worker || 'Qwen4 35B-A3B'} does the heavy work`, w, C.work?.work === 'running')),
    h('div.caps', { id: 'captions', hidden: !C.caps }, C.lines.slice(-8).map(([a, t]) => h('div', {}, h('span', {}, a), h('p', {}, t)))),
    h('div', { style: 'margin-top:auto;display:flex;gap:8px;flex-wrap:wrap;padding-top:20px' }, h('button.btn', { id: 'mute', onclick: () => { C.ear?.mute(!C.ear.muted); paint(); } }, icon(C.ear?.muted ? 'mic' : 'micoff', 'sm'), C.ear?.muted ? 'Unmute' : 'Mute'), h('button.btn', { onclick: () => { C.caps = !C.caps; paint(); } }, icon('cc', 'sm'), C.caps ? 'Captions on' : 'Captions off'), h('button.btn', { onclick: () => fire('view', 'settings:voice') }, icon('sliders', 'sm'), 'Voice'), h('button.btn.red', { id: 'endcall', onclick: end }, icon('phoneoff', 'sm'), 'End call'))),
    h('aside.panel', {}, h('div.phead', {}, h('span.ptab.on', {}, h('button', {}, 'Notes'))), h('div.pbody', { id: 'callnotes' }, h('h2.sh', {}, 'Noted so far'), h('p.t3', { style: 'font-size:13.5px;margin-bottom:10px' }, `${C.worker || 'The big model'} gets these when the call ends`), C.notes.length ? C.notes.map(n => h('div.crow', { style: 'display:block' }, n)) : h('p.empty', {}, 'Nothing yet.'), C.work && [h('h2.sh', { style: 'margin-top:22px' }, 'Work'), h('p.t2', { id: 'callwork', style: 'font-size:14.5px' }, C.work.text, C.work.result && [h('br'), h('br'), C.work.result])], C.question && h('p', { style: 'color:var(--y-text);font-size:14.5px;margin-top:10px' }, 'Question for you: ' + C.question))));
}
pages.call = view;
setInterval(() => { const e = document.getElementById('calltime'); if (e) { const s = Math.round((Date.now() - C.t0) / 1000); e.textContent = `${Math.floor(s / 60)} min ${s % 60} s`; } }, 1000);

// ---------- settings ----------
settings.voice = { title: 'Voice', draw: () => {
  const box = h('div', { id: 'voices' }), draw = guardErr(async () => {
    const d = await get('voices'), cur = d.voices.find(v => v.voice === d.current), g = S.gender || cur?.gender || 'male';
    box.replaceChildren(h('div.seg', { style: 'margin-bottom:12px' }, ['female', 'male'].map(x => h('button', { class: g === x ? 'on' : '', 'data-gender': x, onclick: guardErr(async () => { S.gender = x; if (cur?.gender !== x) await post('settings', { voice: d.voices.find(v => v.gender === x).voice }); draw(); }) }, x[0].toUpperCase() + x.slice(1)))),
      ...d.voices.filter(v => v.gender === g).map(v => h('div.block', { 'data-voice': v.voice }, h('button.choice', { class: v.voice === d.current ? 'sel' : '', style: 'border:0;padding:0', onclick: guardErr(async () => { await post('settings', { voice: v.voice }); draw(); }) }, h('span.rd'), h('div', {}, v.name.replace('Voice ', ''), h('small', {}, `${v.good}, ${v.model}`))), h('button.btn', { style: 'margin-left:auto', 'data-sample': v.voice, onclick: guardErr(async () => { hush(); const r = await fetch('/api/speak', { method: 'POST', body: JSON.stringify({ voice: v.voice }) }); if (!r.ok) throw new Error((await r.json()).error); S.lastSample = v.voice; play(URL.createObjectURL(await r.blob())); }) }, icon('play', 'sm'), 'Play sample'))));
  }); draw();
  return [h('h1.hl', {}, 'Voice'), h('p.lead', {}, 'The voice of calls and of Read aloud. Dictation types and is never spoken.'), h('section.s', {}, h('h2.sh', {}, 'Reply voice ', actions.info?.('speaking')), box), h('section.s', {}, h('h2.sh', {}, 'Hearing ', actions.info?.('hearing')), h('p', {}, 'Whisper listens in calls, dictation and recordings, in Czech and English.'))];
} };
