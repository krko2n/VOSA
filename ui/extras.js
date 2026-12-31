// Compare, canvas cards, skills and plugins, prompts and personas, and getting a new model.
import { S, h, icon, get, post, on, fire, toast, guardErr, dialog, pop, place, closePop, opt, model, actions } from './core.js';
import { drawers, markdown } from './blocks.js';
import { settings, pages } from './pages.js';
import { flow, setChat } from './thread.js';
import { bringOver } from './bringover.js';

drawers.canvas = b => h('button.card.canvascard', { 'data-b': b.id, 'data-canvas': b.name, onclick: () => fire('open-file', b.path) }, icon('canvas'), h('div', {}, h('b', {}, b.name), h('small', {}, 'Open in the canvas')));
drawers.compare = b => h('div.cmp', { 'data-b': b.id }, b.cols.map(c => h('div.cmpcol', { 'data-col': c.model, 'data-state': c.state }, h('header', {}, h('b', {}, c.name), h('span.t3', {}, { waiting: 'waits', loading: 'loading', writing: 'writing', failed: 'stopped', done: `${c.speed} tokens/s` }[c.state])), h('div.answer', {}, markdown(c.text)))));
actions.compare = () => {
  if (S.models.length < 2) return toast('Comparing needs 2 language models on this SSD.', true, ['Get one', () => fire('view', 'models')]);
  const pair = S.pair || [S.models.some(m => m.id === 'qwen4-small') ? 'qwen4-small' : 'qwen4-35b', ['ornith-9b', 'gemma-4-e4b'].find(i => S.models.some(m => m.id === i))], sel = pair.map((v, i) => h('select.field', { 'aria-label': `Model ${i + 1}`, id: 'cmp' + i }, S.models.map(m => h('option', { value: m.id, selected: m.id === v }, m.name))));
  dialog('Compare 2 models', [h('p.t2', {}, 'Both answer the same question. If they do not fit in memory together, they answer one after the other.'), h('label', {}, 'First'), sel[0], h('label', {}, 'Second'), sel[1]],
    [{ label: 'Choose these', run: () => { S.pair = sel.map(s => s.value); if (S.pair[0] === S.pair[1]) { toast('Pick 2 different models.', true); return false; } post('settings', { compare: S.pair }); flow('compare', `Compare ${model(S.pair[0]).name} and ${model(S.pair[1]).name}`, 'compare', { models: S.pair }); } }]);
};

// ---------- skills, plugins, prompts, personas ----------
const K1 = n => n.toLocaleString('en');
const short = (t, n = 220) => t.length <= n ? t : t.slice(0, n).replace(/\s+\S*$/, '') + ' ...';
/** A dialog with fields. An error from run stays in front of what was typed. */
const edit = (title, d, fields, run) => {
  const f = fields.map(([k, l, big, hint]) => [k, l, h(big ? 'textarea.field' : 'input.field.keep', { id: 'x-' + k, value: d[k] || '', rows: big ? 10 : undefined, maxLength: k === 'name' ? 60 : undefined, spellcheck: k !== 'whole' }), hint]);
  dialog(title, f.map(([k, l, e, hint]) => [h('label', { htmlFor: 'x-' + k }, l), e, hint && h('small.hint', {}, hint)]), [{ label: 'Save', run: async () => {
    const miss = f.find(x => !x[2].value.trim()); if (miss) { miss[2].focus(); throw new Error(`Fill in "${miss[1]}" first.`); }
    await run(Object.fromEntries(f.map(x => [x[0], x[2].value]))); } }]);
};
const sw = (on, label, run) => h('button.switch', { class: on ? 'on' : '', role: 'switch', 'aria-checked': !!on, 'aria-label': label, onclick: e => { const now = e.currentTarget.classList.toggle('on'); e.currentTarget.setAttribute('aria-checked', now); run(now); } });  // it moves at once, whatever the server still does
const about = t => h('small.about', {}, t), acts = (...k) => h('span.st.row-acts', {}, ...k), text = (...k) => h('div.what', {}, ...k), group = (id, title, lead, ...k) => h('section.s', { id: 's-' + id }, h('h2.sh', {}, title), h('p', {}, lead), ...k);
const STATE = { locked: 'waits for its password. Unlock the connectors, then it starts by itself.', starts: 'is starting. The first time it is downloaded, which can take a minute.', runs: 'runs', stopped: 'stopped. It starts again at the next use.', off: 'is off' };
let redrawSkills = null; on('skills', () => { if (S.view === 'settings:skills' && redrawSkills) redrawSkills(); }); on('online', () => { if (S.view === 'settings:skills' && redrawSkills) redrawSkills(); });
settings.skills = { title: 'Skills and plugins', draw: () => {
  const box = h('div', { id: 'skills' }, h('p.empty', {}, 'Loading ...')); let nth = 0, drawn = 0;
  const fresh = async ask => { const n = ++nth, d = await ask(); if (n > drawn) { drawn = n; draw(d); } };  // an older answer never covers a newer one
  const again = redrawSkills = async () => { try { await fresh(() => get('skills')); } catch (e) { if (!S.extras || !drawn) box.replaceChildren(h('p.empty', {}, e.message), h('button.btn', { onclick: again }, 'Try again')); } };
  const send = body => fresh(() => post('skills', body)), go = async body => { try { await send(body); } catch (e) { toast(e.message, true); if (S.extras && drawn) draw(S.extras); } };
  const sure = (name, why, run) => dialog(`${why ? 'Remove' : 'Delete'} ${name}?`, h('p.t2', {}, why || 'This cannot be undone.'), [{ label: why ? 'Remove' : 'Delete', cls: 'danger', run }]);
  const remove = (key, name) => h('button.btn.danger', { 'aria-label': `Remove ${name}`, onclick: () => sure(name, 'It moves to the folder data\\removed of VOSA.' + (!key.startsWith('plugin') ? '' : S.locked ? ' A password it had stays, encrypted: unlock the connectors first if it should go too.' : ' A password it had is deleted.'), () => send({ do: 'remove', key })) }, 'Remove');
  const own = (kind, what, x, fields) => [h('button.btn.ghost', { 'aria-label': `Edit ${x.name}`, onclick: () => edit(what, x, fields, async v => { await send({ do: kind, old: x.name, ...v }); if (kind === 'persona' && S.draft.persona === x.name) S.draft.persona = v.name.trim(); }) }, 'Edit'), h('button.btn.danger', { 'aria-label': `Delete ${x.name}`, onclick: () => sure(x.name, '', async () => { await send({ do: kind, name: x.name, text: '' }); if (kind === 'persona' && S.draft.persona === x.name) S.draft.persona = null; }) }, 'Delete')];
  const add = (id, label, fields, body) => h('button.btn', { id, style: 'margin-top:10px', onclick: () => edit(label, {}, fields, v => send({ ...body, new: true, ...v })) }, label);
  const NAME = ['name', 'Name'], TEXT = [NAME, ['text', 'Text', 1]], HOW = [NAME, ['text', 'How it answers', 1]];
  const skill = s => h('div.block', { 'data-skill': s.name }, sw(s.on, s.name, now => go({ do: 'switch', key: s.name, on: now })), text(s.name, s.mode && h('span.tag2', {}, s.mode === 'code' ? 'Code' : 'Chat'), !s.listed && h('span.tag2', {}, 'only with /'), about(short(s.about))), acts(s.from, s.from === 'yours' && [h('button.btn.ghost', { 'aria-label': `Edit ${s.name}`, onclick: guardErr(async () => edit(`Skill ${s.name}`, await get('skills', { read: s.name }), [['whole', 'SKILL.md', 1, 'The lines between --- say its name and when to use it. The rest is what the model reads.']], v => send({ do: 'skill', old: s.name, ...v }))) }, 'Edit'), remove('skill:' + s.name, s.name)]));
  const plugin = p => { const waits = p.on && !p.runs && p.servers.length, sick = p.on && p.runs && p.servers.filter(x => x.state.startsWith('failed'));
    return h('div.block', { 'data-plugin': p.id }, !p.broken && sw(p.on, p.name, now => go({ do: 'switch', key: 'plugin:' + p.id, on: now })), text(p.name, p.about && about(short(p.about)), p.tools.length ? about(short(`${p.tools.length} tool${p.tools.length > 1 ? 's' : ''}: ${p.tools.join(', ')}`)) : null, p.left.length ? about(`Not used: ${p.left.join(', ')}.`) : null,
      waits ? h('small.about.warn', {}, 'Its tools are off, because they are programs on this PC. Press Start tools if you trust them.') : p.on && p.servers.filter(x => x.state !== 'runs').map(x => h('small.about', { class: x.state.startsWith('failed') ? 'warn' : '' }, `${x.name} ${x.state.startsWith('failed') ? 'did not start. ' + x.state.slice(8) : STATE[x.state] || x.state}`, x.state === 'locked' && [' ', h('button.link', { onclick: () => fire('view', 'settings:connectors') }, 'Open Connectors')])),
      p.on && p.servers.filter(x => x.cut).map(x => h('small.about.warn', {}, `${x.cut} tools of ${x.name} are left out, because the list for the model is full.`))),
    acts(p.from, sick?.length ? h('button.btn', { 'data-retry': p.id, onclick: () => go({ do: 'retry' }) }, 'Try again') : null, p.on && p.from !== 'VOSA' && p.servers.length ? h('button.btn', { 'data-runs': p.id, onclick: () => go({ do: 'switch', key: 'servers:' + p.id, on: !p.runs }) }, p.runs ? 'Stop tools' : 'Start tools') : null, p.from === 'yours' && remove('plugin:' + p.id, p.name))); };
  const mine = m => h('div.block', { 'data-mine': m.name }, text(m.name, h('small.about', { class: m.read < m.text.length ? 'warn' : '' }, m.read === m.text.length ? `About ${K1(Math.max(1, m.tokens))} tokens in every Code chat` : m.read ? `Only the first ${K1(m.read)} of ${K1(m.text.length)} characters are read` : 'Not read: there is no room left after the ones above')),
    acts('In Chat too', sw(m.chat, `${m.name} in Chat too`, now => go({ do: 'mine', name: m.name, chat: now })), own('mine', 'Your instructions', m, TEXT)));
  const line = (kind, x, k) => h('div.block', { ['data-' + kind]: x.name }, text(x.name, about(short(x.text, 110))), acts(x.from || k));
  const from = h('button.btn', { id: 'import-from', onclick: () => { const i = h('input.field', { id: 'import-path', placeholder: 'D:\\backup\\.claude or owner/name', 'aria-label': 'Folder or GitHub address' });
    dialog('Import from somewhere else', [h('p.t2', {}, 'A folder, for example a copy of .claude from another PC, or a public GitHub repository with skills or plugins.'), i], [{ label: 'Look inside', wait: 'Looking ...', run: async () => { const d = i.closest('.dlg'); if (!i.value.trim()) { i.focus(); return false; } await bringOver(i.value, again, () => d.isConnected); } }]); } }, 'From a folder or GitHub');
  const here = h('button.btn.primary', { id: 'import-here', onclick: guardErr(async () => { if (here.busy) return; here.busy = true; here.textContent = 'Looking ...'; try { await bringOver('', again, () => here.isConnected); } finally { here.busy = false; here.textContent = 'Look on this PC'; } }) }, 'Look on this PC');
  const draw = d => {
    const at = document.activeElement, mark = box.contains(at) && [at.closest('.block'), at.closest('.block') && [...at.closest('.block').querySelectorAll('button')].indexOf(at), at.id], key = mark && mark[0] && Object.entries(mark[0].dataset)[0]; S.extras = d; if (S.draft.persona && !d.personas.some(x => x.name === S.draft.persona)) S.draft.persona = null;  // its plugin is off or gone
    box.replaceChildren(
      group('import', 'From Claude Code', 'Bring over your skills, commands, helpers, plugins, tool servers and your CLAUDE.md. You choose from a list first, and nothing changes in Claude Code.', h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, here, from)),
      group('skills', 'Skills', ['Tested instructions the model reads when a task fits. A skill is a folder with SKILL.md in ', h('span.mono', {}, d.folder), '.'], d.skills.length ? d.skills.map(skill) : h('p.empty', {}, 'None yet.'), add('new-skill', 'New skill', [NAME, ['about', 'When to use it', 0, 'One sentence with the words you would use to ask for it. The model decides by it.'], ['text', 'Instructions', 1, 'Short numbered steps work best. The last one checks the result.']], { do: 'skill' })),
      group('plugins', 'Plugins', ['A plugin is a folder with plugin.json in ', h('span.mono', {}, d.plugin_folder), '; plugins of Claude Code work as they are. Their tools run in the sandbox and pass the safety guard.', d.tool_tokens > 0 && ` All tools together take about ${K1(d.tool_tokens)} tokens in every chat.`], d.plugins.length ? d.plugins.map(plugin) : h('p.empty', {}, 'None yet.')),
      d.helpers.length ? group('helpers', 'Helpers', 'Sub-agents with their own instructions. In Code mode the model can give one of them a separate task.', d.helpers.map(a => h('div.block', { 'data-helper': a.name }, sw(a.on, a.name, now => go({ do: 'switch', key: 'helper:' + a.name, on: now })), text(a.name, about(short(a.about))), acts(a.from, a.from === 'yours' && remove('helper:' + a.name, a.name))))) : '',
      group('mine', 'Your instructions', `What every project should follow, like the CLAUDE.md in your home folder. Code always reads it; Chat only where you switch it on, because long texts slow down the first answer. The first ${K1(d.cap)} characters of all together count.`, d.mine.map(mine), add('new-mine', 'New instructions', TEXT, { do: 'mine' })),
      group('prompts', 'Prompts', 'Texts you use often. Type / in the message box to insert one.', d.prompts.map(p => line('prompt', p, own('prompt', 'Prompt', p, TEXT))), add('new-prompt', 'New prompt', TEXT, { do: 'prompt' })),
      group('personas', 'Personas', 'A way of answering that you can pick for a chat, also with /.', d.personas.map(p => line('persona', p, own('persona', 'Persona', p, HOW))), add('new-persona', 'New persona', HOW, { do: 'persona' })));
    const now = key ? [...box.querySelectorAll('.block')].find(x => x.dataset[key[0]] === key[1])?.querySelectorAll('button')[mark[1]] : mark && mark[2] && document.getElementById(mark[2]); if (now) now.focus({ focusVisible: false });
  };
  again(); return [h('h1.hl', {}, 'Skills and plugins'), box];
} };

// "/" at the start of the message box opens the library. What is typed after it searches; the keyboard stays in the box.
let lib = null;
const box = () => document.querySelector('.composer textarea');
const put = x => { lib = null; S.text = x; fire('render'); const n = box(), m = /\$ARGUMENTS|\$1\b/.exec(x); n.focus(); m ? n.setSelectionRange(m.index, m.index + m[0].length) : n.selectionStart = n.value.length; };  // the place of a command that wants to be filled in
const persona = name => { put(''); setChat({ persona: name }); toast(name ? `This chat answers as ${name}` : 'No persona for this chat'); };
const choices = d => [
  ...d.prompts.map(p => ({ cap: 'Prompts', name: p.name, small: p.text, ic: 'clip', run: () => put(p.text) })),
  ...d.skills.filter(s => s.on && s.menu).map(s => ({ cap: 'Skills', name: s.name, small: s.about, ic: 'book', run: () => put(`Use the skill ${s.name}: `) })),
  ...(d.personas.length ? [{ cap: 'Persona for this chat', name: 'None', ic: 'user', on: !lib.persona, run: () => persona(null) }] : []), ...d.personas.map(p => ({ cap: 'Persona for this chat', name: p.name, small: p.text, ic: 'user', on: lib.persona === p.name, run: () => persona(p.name) }))];
function library(t) {
  const q = t.value.slice(1).toLowerCase(), all = choices(lib.d), first = x => x.name.toLowerCase().startsWith(q), hit = q ? [...all.filter(first), ...all.filter(x => !first(x) && x.name.toLowerCase().includes(q)), ...all.filter(x => !x.name.toLowerCase().includes(q) && q.length > 2 && x.small?.toLowerCase().includes(q))].slice(0, 12) : all;
  if (!hit.length && q || q[0] === ' ' || q.includes(' ') && !all.some(x => x.name.toLowerCase().includes(q))) { closePop(); return; }
  let cap = ''; const rows = hit.map(x => [!q && x.cap !== cap ? h('div.cap', {}, cap = x.cap) : null, opt(x.ic, x.name, x.small && short(x.small, 70), { on: x.on, run: x.run })]);
  if (!lib.p?.isConnected) { lib.p = pop(t, rows, 380, true); lib.p.setAttribute('role', 'listbox'); lib.p.setAttribute('aria-label', 'Prompts, skills and personas'); lib.p.gone = () => ['aria-controls', 'aria-activedescendant'].forEach(a => t.removeAttribute(a)); t.setAttribute('aria-autocomplete', 'list'); t.setAttribute('aria-controls', 'library'); } else lib.p.replaceChildren(...rows.flat().filter(Boolean));
  lib.p.id = 'library'; if (!q) lib.p.append(h('hr'), opt('gear', 'Edit in Settings', null, { run: () => fire('view', 'settings:skills') }));
  place(lib.p); lib.p.querySelectorAll('.opt').forEach((x, i) => { x.id = 'library-' + i; x.setAttribute('role', 'option'); }); point(t, lib.p.querySelector('.opt'));
}
/** The row that Enter takes, also for a screen reader: the keyboard itself stays in the box. */
const point = (t, x) => { if (!x) return; document.querySelectorAll('#library .opt').forEach(o => { o.classList.toggle('cur', o === x); o.setAttribute('aria-selected', o === x); }); t.setAttribute('aria-activedescendant', x.id); };
/** Enter came before the list: it counts for what stood there then, and what was typed after it stays. */
function early(t, word) {
  const rest = t.value.slice(word.length); t.value = word; library(t);
  const x = document.querySelector('#library .opt.cur');
  if (x) { x.click(); const n = box(); if (rest) { n.setRangeText(rest, n.selectionStart, n.selectionEnd, 'end'); S.text = n.value; fire('render'); } }
  else { lib = null; t.value = S.text = word + rest; if (!rest) document.getElementById('send')?.click(); }
}
document.addEventListener('input', guardErr(async e => {
  const t = e.target; if (!t.matches?.('.composer textarea')) return;
  const v = t.value, open = () => document.getElementById('library');
  if (lib && !v.startsWith('/')) { lib = null; if (open()) closePop(); return; }
  if (v === '/' && !/^delete/.test(e.inputType || '')) lib = null;  // every new / asks again: what was read before may be old
  if (v === '/' && !lib) { const f = S.draft.folder, mine = lib = { persona: S.view === 'chat' && S.chat ? S.chat.extra?.persona : S.draft.persona }; let d; try { d = await get('skills', S.view === 'chat' && S.chat ? { chat: S.chat.id } : { mode: S.mode, ...(f ? { folder: f } : {}) }); } catch (x) { if (lib === mine) lib = null; throw x; } if (lib !== mine) return; lib.d = d; }
  if (!lib?.d || !t.isConnected) return;
  if (lib.enter && document.activeElement === t && t.value.startsWith(lib.enter)) return early(t, lib.enter);
  if (document.activeElement !== t) { lib = null; return; }  // he has gone on to something else
  const word = /^\/([^\n]+) $/.exec(t.value), more = t.value.slice(1).toLowerCase(), x = word && !choices(lib.d).some(c => c.name.toLowerCase().startsWith(more)) && choices(lib.d).find(c => c.cap !== 'Persona for this chat' && c.name.toLowerCase() === word[1].toLowerCase());
  if (x) { lib = null; closePop(); x.run(); } else if (/^\/[^\n]*$/.test(t.value)) library(t); else if (open()) closePop();
}));
document.addEventListener('keydown', e => {
  const p = document.getElementById('library'); if (e.isComposing || !e.target.matches?.('.composer textarea')) return;
  if (!p) { if (e.key === 'Enter' && !e.shiftKey && lib && !lib.d) { lib.enter ||= e.target.value; e.preventDefault(); e.stopImmediatePropagation(); } else if (e.key === 'Enter' || e.key === 'Escape') lib = null; return; }  // faster than the list: it waits for it
  if (e.key === 'Escape') { lib = null; return; }
  const l = [...p.querySelectorAll('.opt')], i = l.findIndex(x => x.classList.contains('cur')), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step) { const n = l[(i + step + l.length) % l.length]; point(e.target, n); n.scrollIntoView({ block: 'nearest' }); } else if (e.key === 'Enter' && !e.shiftKey || e.key === 'Tab') l[Math.max(0, i)].click(); else return;
  e.preventDefault(); e.stopImmediatePropagation();
}, true);

// ---------- get a new model ----------
const GB = n => (n / 1e9).toFixed(n < 1e10 ? 1 : 0) + ' GB';
const START = [['gemma-4-e4b', 'Gemma 4 E4B', '6 GB, runs on most PCs: short answers, voice calls', 'google/gemma-4-E4B-it-qat-q4_0-gguf'], ['qwen4-small', 'Qwen4 35B small', '27 GB, for a card with 12 GB and 32 GB of RAM: everyday, code, pictures', 'ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF']];  // the two that SETUP.md names
export const getModel = () => {
  const i = h('input.field', { id: 'hub-repo', placeholder: 'owner/name, or the page address from Hugging Face' }), out = h('div', { id: 'hub-files', style: 'margin-top:12px;max-height:320px;overflow:auto' });
  const start = START.filter(([id]) => !S.models.some(m => m.id === id)).map(([id, name, note, repo]) => h('button.opt', { type: 'button', 'data-start-model': id, style: 'width:100%;text-align:left;padding:8px 10px;border-radius:8px', onclick: () => { i.value = repo; d.querySelector('.acts').lastChild.click(); } }, h('b', { style: 'font-weight:600' }, name), h('small', { style: 'display:block;color:var(--text-3)' }, note)));
  const d = dialog('Get a new model', [h('p.t2', {}, 'VOSA downloads GGUF files to the Models folder on the SSD and checks each one against its published SHA-256.'), start.length ? [h('label', {}, 'Good to start with'), start] : null, h('label', {}, start.length ? 'Or another model from huggingface.co' : 'Model'), i, out], [{ label: 'Show files', run: async () => { const r = await get('hub', { repo: i.value }); out.replaceChildren(h('p.t3', { style: 'font-size:13.5px;margin-bottom:6px' }, `${GB(r.free)} free on the SSD`), ...r.files.map(f => { const fit = f.size < r.vram * .85 ? 'fits in graphics memory' : f.size < r.ram * .75 ? 'partly in RAM, slower' : 'too big for quick use here'; return h('div.block', {}, h('div', { style: 'min-width:0;overflow-wrap:anywhere' }, f.name, h('small', { style: 'display:block;color:var(--text-3)' }, `${GB(f.size)}, ${fit}`)), h('button.btn', { style: 'margin-left:auto', 'data-get': f.name, onclick: guardErr(async () => { await post('hub', { do: 'get', repo: r.repo, name: f.name, parts: [...f.parts, ...(r.vision ? [r.vision] : [])] }); d.remove(); fire('render'); }) }, 'Download')); })); return false; } }]);
};
on('models', async l => { S.models = l; const s = await get('state'); S.auto = s.auto; S.ctx = s.ctx; S.damaged = s.damaged; if (S.view === 'models') fire('render'); });
on('model_ready', () => toast('The new model is ready.'));
const D = {}; get('downloads').then(l => { for (const d of l) D[d.id] ??= d; document.getElementById('downloads')?.replaceWith(downloads()); }).catch(() => {});  // what is running or was left unfinished
on('download', d => { D[d.id] = d; const e = document.getElementById('downloads'); if (e) e.replaceWith(downloads()); if (d.state === 'failed' || d.state === 'bad') toast(d.error, true); });
const downloads = () => h('div', { id: 'downloads' }, Object.values(D).filter(d => d.state !== 'done' && d.state !== 'gone').map(d => h('div.card', { style: 'padding:12px 16px;margin-top:12px' }, h('div', { style: 'display:flex;align-items:center;gap:10px' }, h('b', {}, d.id), h('span.t3', {}, d.state === 'running' ? `${GB(d.done)} of ${GB(d.size)}` : d.error), h('span.spacer'), d.state === 'running' ? h('button.btn', { onclick: guardErr(() => post('hub', { do: 'stop', id: d.id })) }, 'Stop') : [d.state !== 'bad' && h('button.btn', { 'data-again': d.id, onclick: guardErr(() => post('hub', { do: 'again', id: d.id })) }, 'Go on'), h('button.btn.danger', { 'data-drop': d.id, onclick: guardErr(() => post('hub', { do: 'drop', id: d.id })) }, 'Delete')]), h('div.prog', { style: 'margin-top:8px' }, h('i', { style: `width:${100 * d.done / d.size}%;background:var(--text-2)` })))));
const old = pages.models;
pages.models = () => { const p = old(), head = p.querySelector('h1.hl'), gens = h('section.s', { id: 'generators' }, h('h2.sh', {}, 'Generators'), h('p', {}, 'Named by what they make, plus a size.'));
  head.replaceWith(h('div', { style: 'display:flex;align-items:center' }, head.cloneNode(true), h('span.spacer'), h('button.btn.primary', { id: 'get-model', onclick: getModel }, icon('plus', 'sm'), 'Get a new model'))); p.querySelector('.page').append(downloads(), S.damaged?.length ? h('p.t2', { id: 'damaged', style: 'color:var(--orange);margin-top:12px' }, `Cannot be read, so left out: ${S.damaged.join(', ')}. The file is cut off or damaged. Delete it from Models\\LLM and get it again.`) : '', gens);
  guardErr(async () => { const l = await get('generators'); gens.append(h('table.t', {}, h('tr', {}, h('th', {}, 'Name in VOSA'), h('th', {}, 'Model'), h('th')), l.map(g => h('tr', { 'data-gen': g.id }, h('td', {}, h('b', { style: 'font-weight:600' }, g.name)), h('td.t2', {}, g.model, ' ', actions.info?.(g.id)), h('td', {}, g.uncensored && h('span.tag2', { style: 'color:var(--orange)' }, 'abliterated')))), [['hearing', 'Hearing', 'Whisper turbo']].map(([id, a, m]) => h('tr', { 'data-gen': id }, h('td', {}, h('b', { style: 'font-weight:600' }, a)), h('td.t2', {}, m, ' ', actions.info?.(id)), h('td'))))); })(); return p; };
