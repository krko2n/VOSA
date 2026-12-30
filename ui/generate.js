// Generation: the job card, the results in the chat and the home chips.
import { S, h, icon, on, fire, post, actions, guardErr } from './core.js';
import { drawers } from './blocks.js';
import { own } from './smooth.js';
import { flow } from './thread.js';

drawers.job = b => h('div.iu.job', { 'data-b': b.id, 'data-job': b.steps.every(s => s.state === 'done') ? 'done' : b.steps.some(s => s.state === 'failed') ? 'failed' : 'running' }, h('div.iu-head', {}, h('b', {}, b.title)),
  h('div.iu-body', {}, b.steps.map(s => [h('div.jstep', { class: s.state }, h('span.jc', {}, s.state === 'done' && icon('check', 'xs')), h('span', {}, s.text), h('small', {}, s.note)), s.state === 'now' && b.progress != null && h('div.prog', { style: 'margin:0 0 8px 30px' }, h('i', { style: `width:${b.progress}%;background:var(--text-2)` }))])),
  b.prompt && h('div.iu-foot', {}, h('button.btn.ghost', { onclick: e => { const p = e.currentTarget.closest('.job').querySelector('.jprompt'); p.hidden = b.open = !p.hidden; b.open = !p.hidden; } }, icon('book', 'sm'), 'Show the prompt'), h('span.spacer'), b.steps.some(s => s.state === 'now') && h('button.btn', { onclick: () => post('stop', { chat: S.chat.id }) }, icon('stop', 'sm'), 'Stop')), b.prompt && h('p.jprompt', { hidden: !b.open }, b.prompt));
export const player = (kind, path, name) => {
  const src = '/api/raw?path=' + encodeURIComponent(path);
  if (kind === 'image' || kind === 'edit') return h('img', { src, alt: name });
  if (kind === 'video') return h('video', { src, controls: true, preload: 'metadata' });
  if (kind === '3d') return h('div.m3d', { 'data-src': src });
  return h('audio', { src, controls: true, preload: 'metadata' });
};
drawers.media = b => {
  const e = h('div.media', { 'data-b': b.id, 'data-media': b.kind }, player(b.kind, b.path, b.name), h('div', { style: 'display:flex;gap:6px;margin-top:8px;align-items:center' }, h('span.t3', { style: 'font-size:13.5px;overflow:hidden;text-overflow:ellipsis' }, b.name), h('span.spacer'), h('button.btn.ghost', { style: 'height:28px;font-size:13.5px', onclick: guardErr(() => post('reveal', { path: b.path })) }, icon('folder', 'sm'), 'Show in folder')));
  if (b.kind === '3d') import('./model3d.js').then(m => m.show(e.querySelector('.m3d')));
  return own(e, 'media ' + b.path);
};
/** A scene that Blender built: its picture, and on a click the same thing to turn around. */
drawers.scene = b => {
  const raw = p => '/api/raw?path=' + encodeURIComponent(p) + '&v=' + b.version, busy = b.state === 'running';
  const stage = h('div.stage', {}, b.version ? h('img', { src: raw(b.path), alt: b.name }) : h('div.wait3d', {}, busy ? h('span.spin') : icon('hand')));
  const turn = h('button.btn', { 'data-do': 'turn', onclick: guardErr(async () => { const m = h('div.m3d', { 'data-src': raw(b.view) }); stage.replaceChildren(m); turn.hidden = true; await (await import('./model3d.js')).show(m); }) }, icon('cube', 'sm'), 'Turn it');
  return own(h('div.media.scene', { 'data-b': b.id, 'data-scene': b.state }, stage, h('div.scene-foot', {}, h('b', {}, b.name), h('small', {}, [b.version ? `Version ${b.version}` : '', b.note].filter(Boolean).join(', ')), busy && b.version ? h('span.spin') : null, h('span.spacer'),
    b.version ? [turn, h('button.btn.ghost', { onclick: guardErr(() => post('reveal', { path: b.blend })) }, icon('folder', 'sm'), 'Show files')] : null)), `scene ${b.state} ${b.version} ${b.note}`);
};
for (const [k, t, ic] of [['image', 'Image', 'image'], ['video', 'Video with sound', 'video'], ['music', 'Music', 'music'], ['3d', '3D model from a photo', 'cube'], ['edit', 'Change a photo', 'pen'], ['voice', 'Voice file', 'wave']]) actions['gen:' + k] = () => flow('gen', t, ic, { kind: k });
