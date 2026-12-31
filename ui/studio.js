// Video studio: a storyboard. Every shot has words, a picture to start from if you like, one camera move and a length; then all shots become one film.
import { S, h, icon, get, post, on, fire, toast, guardErr, pop, opt, dialog, actions } from './core.js';
import { pages } from './pages.js';
import { patch } from './smooth.js';

const T = { films: [], moves: [], gens: [], id: null, step: {}, busy: null };
const raw = p => '/api/raw?path=' + encodeURIComponent(p), film = () => T.films.find(f => f.id === T.id), working = () => T.busy === T.id;
let saveT; const send = guardErr(async () => { clearTimeout(saveT); saveT = null; const f = film(); if (!f) return; const r = await post('films', { do: 'save', film: { ...f, shots: f.shots.map(({ id, what, move, seconds, picture, prompt, own }) => ({ id, what, move, seconds, picture, prompt, own })) } }); take(r); });
const save = now => { clearTimeout(saveT); if (now) return send(); saveT = setTimeout(send, 500); };
// What you write belongs to the window, what was made belongs to the server: an answer that comes late never overwrites newer words.
const MADE = ['prompt', 'clip', 'state', 'note', 'film_old'];
const take = f => { const o = T.films.find(x => x.id === f.id); if (!o) T.films.unshift(f); else { for (const k of ['film', 'film_seconds', 'folder']) o[k] = f[k]; for (const n of f.shots) { const s = o.shots.find(x => x.id === n.id); if (s) for (const k of MADE) if (!(k === 'prompt' && s.own)) s[k] = n[k]; } } draw(); };
const draw = () => { const e = document.getElementById('studio'); if (e) patch(e, body()); };
const blank = () => ({ id: Math.random().toString(16).slice(2, 10), what: '', move: 'in', seconds: 5, picture: null, prompt: '', own: false, clip: null, state: '', note: '' });

/** A tiny scene that shows the move: hills, sun and a person; the camera is the frame around it. */
const scene = id => h('span.cam', { 'data-cam': id, 'aria-hidden': 'true' }, h('span.set', {}, h('i.sun'), h('i.hill'), h('i.hill.two'), h('i.man')));
function moveMenu(a, s) {
  const p = pop(a, [h('div.cams', {}, T.moves.map(m => h('button.camopt', { 'data-move': m.id, class: s.move === m.id ? 'on' : '', role: 'menuitemradio', 'aria-checked': s.move === m.id, onclick: () => { s.move = m.id; if (s.seconds < m.least) s.seconds = m.least; p.remove(); draw(); save(true); } }, scene(m.id), h('b', {}, m.name), h('small', {}, m.good), !m.sure && h('small.try', {}, 'experiment')))),
    h('p.t3', { style: 'padding:4px 10px 8px;font-size:13.5px' }, 'The others use the camera words that the maker of the video model documents. "Experiment" works less often.')], 640);
}
const pick = guardErr(async (s, file) => { const fd = new FormData(); fd.append('f', file, file.name); const [f] = await post('upload', fd); if (f.kind !== 'image') throw new Error('Choose a picture.'); s.picture = f.path; draw(); save(true); });
function pictureMenu(a, s) {
  pop(a, [opt('image', 'A picture from this PC', null, { run: () => { const i = h('input', { type: 'file', accept: 'image/*', id: 'shot-file', style: 'display:none', onchange: () => { if (i.files[0]) pick(s, i.files[0]); i.remove(); } }); document.body.append(i); i.click(); } }),
    opt('grid', 'From the Library', 'pictures made in VOSA', { run: guardErr(async () => { const l = (await get('library')).filter(x => ['image', 'edit'].includes(x.kind)); const d = dialog('Choose the first picture', l.length ? h('div.libpick', {}, l.map(x => h('button', { title: x.prompt, onclick: () => { s.picture = x.path; d.remove(); draw(); save(true); } }, h('img', { src: raw(x.path), alt: x.prompt, loading: 'lazy' })))) : h('p.t2', {}, 'No pictures yet. Make one in a chat with "Make an image".'), []); }) }),
    s.picture && opt('close', 'Without a picture', null, { run: () => { s.picture = null; draw(); save(true); } })], 300);
}
function shotCard(s, i, f) {
  const m = T.moves.find(x => x.id === s.move) || {}, st = T.step[s.id], busy = ['waits', 'writing', 'making'].includes(s.state), ta = h('textarea.field', { rows: 3, 'data-what': s.id, 'aria-label': `What happens in shot ${i + 1}`, placeholder: 'What happens? For example: a girl in a red coat opens an old door, warm light falls on her face', value: s.what, oninput: e => { s.what = e.target.value; save(); } });
  const say = { waits: 'Waits for its turn', writing: 'Writing the words', making: st ? `Making it, ${st.note}` : 'Making it, the engine starts' }[s.state];
  const move = d => { const j = i + d; [f.shots[i], f.shots[j]] = [f.shots[j], f.shots[i]]; draw(); save(true); };
  return h('article.shot', { 'data-key': s.id, 'data-shot': s.id, 'data-state': s.state },
    h('div.look', { class: f.shape }, s.clip ? h('video', { src: raw(s.clip), controls: true, preload: 'metadata', playsinline: true }) : s.picture ? h('img', { src: raw(s.picture), alt: 'First picture' }) : busy ? null : f.chain && i ? h('span.t3', {}, 'Starts with the last picture of shot ' + i) : h('span.t3', {}, 'No clip yet'),
      busy && h('div.over', {}, h('span.spin'), h('span', {}, say), h('div.meter', {}, h('i', { style: `width:${s.state === 'making' && st ? st.part : 0}%` })))),
    h('div.told', {}, h('div.top', {}, h('b', {}, 'Shot ' + (i + 1)), s.state === 'failed' ? h('span', { style: 'color:var(--red)' }, s.note) : s.note && h('span.t3', {}, s.note), h('span.spacer'),
      h('button.btn.ghost', { title: 'Earlier', 'aria-label': `Move shot ${i + 1} earlier`, disabled: !i || busy, onclick: () => move(-1) }, icon('up', 'xs')), h('button.btn.ghost', { title: 'Later', 'aria-label': `Move shot ${i + 1} later`, disabled: i === f.shots.length - 1 || busy, onclick: () => move(1) }, icon('down', 'xs')),
      h('button.btn.ghost', { title: 'Remove this shot', 'aria-label': `Remove shot ${i + 1}`, disabled: busy || f.shots.length < 2, onclick: () => { f.shots.splice(i, 1); draw(); save(true); } }, icon('close', 'xs'))), ta,
      h('div.acts', {}, h('button.btn', { 'data-do': 'move', onclick: e => moveMenu(e.currentTarget, s) }, scene(s.move), m.name || '', icon('down', 'xs')), h('button.btn', { 'data-do': 'picture', onclick: e => pictureMenu(e.currentTarget, s) }, icon('image', 'sm'), s.picture ? 'Change picture' : 'Start from a picture'),
        h('select.field', { style: 'width:84px;height:34px', 'aria-label': `Length of shot ${i + 1}`, 'data-do': 'seconds', onchange: e => { s.seconds = +e.target.value; draw(); save(true); } }, [2, 3, 4, 5, 6, 7, 8, 9, 10].map(n => h('option', { value: n, selected: s.seconds === n }, n + ' s'))), h('span.spacer'),
        h('button.btn', { 'data-do': 'make', disabled: !!T.busy || !T.gens.length || !s.what.trim() && !s.prompt, onclick: () => make([s.id]) }, s.clip ? 'Make again' : 'Make this shot')),
      s.seconds < (m.least || 0) && h('p.t3', {}, `"${m.name}" needs about ${m.least} seconds, or it is cut off.`),
      s.prompt && h('details', { open: s.open, ontoggle: e => { s.open = e.currentTarget.open; } }, h('summary', {}, s.own ? 'Your own words for the video model' : 'The words for the video model'), h('textarea.field', { rows: 5, 'data-prompt': s.id, 'aria-label': `Words for the video model, shot ${i + 1}`, value: s.prompt, onchange: e => { s.prompt = e.target.value; s.own = true; draw(); save(true); } }), s.own && h('button.btn.ghost', { onclick: () => { s.own = false; s.prompt = ''; draw(); save(true); } }, 'Let VOSA write them again'))));
}
const make = guardErr(async ids => { if (T.busy) return; T.busy = T.id; T.step = {}; draw(); try { await save(true); await post('films', { do: 'make', id: T.id, shots: ids }); } catch (e) { T.busy = null; draw(); throw e; } });
function body() {
  const f = film(); if (!f) return h('div', { id: 'studio' }, h('p.lead', {}, 'Loading'));
  const ready = f.shots.filter(s => s.clip), todo = f.shots.filter(s => !s.clip && (s.what.trim() || s.prompt)), secs = f.shots.reduce((a, s) => a + s.seconds, 0), name = h('input.field', { id: 'film-name', value: f.name, 'aria-label': 'Name of the film', style: 'width:260px', onchange: e => { f.name = e.target.value.trim() || 'My film'; draw(); save(true); } });
  const flag = (k, t, n) => h('div.toggle', {}, h('button.switch', { role: 'switch', class: f[k] ? 'on' : '', 'aria-checked': !!f[k], 'aria-label': t, 'data-flag': k, onclick: () => { f[k] = !f[k]; draw(); save(true); } }), t, h('small', {}, n));
  const style = h('input.field', { id: 'film-style', value: f.style, placeholder: 'For example: rainy evening, neon light, 35 mm film', 'aria-label': 'Style of the whole film', onchange: e => { f.style = e.target.value; save(true); } });
  return h('div', { id: 'studio', 'data-busy': working() || null },
    h('div.filmbar', {}, h('button.btn', { id: 'film-menu', onclick: e => pop(e.currentTarget, [T.films.map(x => opt('video', x.name, `${x.shots.length} ${x.shots.length === 1 ? 'shot' : 'shots'}`, { on: x.id === T.id, run: () => { T.id = x.id; draw(); } })), h('hr'), opt('plus', 'New film', null, { run: guardErr(async () => { const n = await post('films', { do: 'new' }); T.id = n.id; take(n); }) }),
      T.films.length > 1 && opt('close', 'Delete this storyboard', 'the clips stay in the Library', { run: () => dialog('Delete this storyboard?', h('p.t2', {}, `"${f.name}" and everything written in it are removed for good. Its clips stay in the Library.`), [{ label: 'Delete storyboard', cls: 'red', run: async () => { await post('films', { do: 'delete', id: f.id }); T.films = T.films.filter(x => x.id !== f.id); T.id = T.films[0].id; draw(); } }]) })], 300) }, icon('layers', 'sm'), 'Films', icon('down', 'xs')), name, h('span.spacer'), h('span.t3', {}, `${f.shots.length} ${f.shots.length === 1 ? 'shot' : 'shots'}, ${secs} s`)),
    h('section.s', {}, h('div.filmset', {}, h('label', {}, 'Shape', h('div.seg', {}, [['wide', 'Wide'], ['portrait', 'Portrait'], ['square', 'Square']].map(([v, t]) => h('button', { class: f.shape === v ? 'on' : '', 'data-shape': v, onclick: () => { f.shape = v; draw(); save(true); } }, t)))),
      h('label', {}, 'Video model', h('div.optrow', {}, h('select.field', { id: 'film-gen', onchange: e => { f.gen = e.target.value; draw(); save(true); } }, T.gens.map(g => h('option', { value: g.id, selected: g.id === f.gen }, g.model))), f.gen && actions.info?.(f.gen))), h('label.wide', {}, 'Style of the whole film', style)),
      flag('chain', 'Each shot goes on where the last one ended', 'its first picture is the last one of the shot before'), flag('soft', 'Soft change between shots', '0.4 seconds; otherwise a hard cut')),
    !T.gens.length && h('p', { id: 'no-gen', role: 'note', style: 'color:var(--y-text);margin-bottom:14px' }, 'There is no video model on this SSD yet. You can write the storyboard now; making the shots needs ComfyUI with a video model (see SETUP.md).'),
    h('div.shots', {}, f.shots.map((s, i) => shotCard(s, i, f)), h('button.addshot', { id: 'add-shot', onclick: () => { f.shots.push(blank()); draw(); save(true); } }, icon('plus', 'sm'), 'Add a shot')),
    h('div.filmend', {}, working() ? h('button.btn', { id: 'film-stop', onclick: guardErr(() => post('films', { do: 'stop' })) }, icon('stop', 'sm'), 'Stop') : h('button.btn.primary', { id: 'make-all', disabled: !!T.busy || !T.gens.length || !todo.length, onclick: () => make(todo.map(s => s.id)) }, todo.length > 1 ? `Make ${todo.length} shots` : todo.length || !ready.length ? 'Make the shot' : 'All shots are made'),
      h('button.btn', { id: 'join', disabled: !!T.busy || ready.length < 2, onclick: guardErr(async e => { const b = e.currentTarget; b.disabled = true; toast('Joining the shots'); take(await post('films', { do: 'join', id: f.id })); toast('The film is ready'); }) }, icon('video', 'sm'), f.film ? 'Join again' : 'Join to one film'),
      h('span.t3', {}, 'A shot of 5 seconds takes about 4 minutes. The chat model leaves the memory meanwhile and comes back.')),
    f.film && h('section.s', { id: 'film-done' }, h('h2.sh', {}, f.name), h('video', { src: raw(f.film), controls: true, preload: 'metadata', class: f.shape }), h('p.t3', {}, `${f.film_seconds} s, ${f.film}${f.shots.some(s => s.film_old) ? '. A shot was made again since then: join once more.' : ''}`)));
}
pages.studio = () => { guardErr(async () => { const d = await get('films'); Object.assign(T, { films: d.films, moves: d.moves, gens: d.gens, busy: d.busy }); if (!T.films.length) T.films = [await post('films', { do: 'new' })]; if (!film()) T.id = T.busy || T.films[0].id; draw(); })();
  return h('div.page.wide', {}, h('h1.hl', {}, 'Video studio'), h('p.lead', {}, 'Describe the shots, choose one camera move for each, and join them to a film. Everything is made on this PC.'), body()); };
on('film', f => { if (T.films.some(x => x.id === f.id)) { if (!f.shots.some(s => ['waits', 'writing', 'making'].includes(s.state)) && T.busy === f.id) T.busy = null; else if (f.shots.some(s => s.state === 'waits' || s.state === 'writing' || s.state === 'making')) T.busy = f.id; take(f); } });
on('film_step', d => { T.step[d.shot] = d; draw(); });
actions.studio = () => fire('view', 'studio');
