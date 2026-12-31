// Draws one answer: text, steps, plans, questions. Everything from the model goes in as text, never as HTML.
import { actions, h, icon, post, get, toast, guardErr, S, fire } from './core.js';
import { own, patch } from './smooth.js';

let sources = null;  // numbered sources of the answer being drawn
export const withSources = (list, f) => { sources = list; try { return f(); } finally { sources = null; } };
const inlineRe = /(?:\[(\d{1,2})\](?!\())|(`[^`\n]+`)|\*\*(.+?)\*\*|(?<![\w*])\*([^*\n]+)\*(?![\w*])|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?])/g;
export function inline(s) {
  const out = []; let at = 0;
  for (const m of s.matchAll(inlineRe)) {
    out.push(s.slice(at, m.index)); at = m.index + m[0].length;
    if (m[1]) { const s = sources?.find(x => x.n === +m[1]); out.push(s ? h('a.src', { href: s.url, title: `${s.title}\n${s.url}`, 'data-src': s.n, onclick: e => { e.preventDefault(); fire('link', s.url); } }, m[1]) : m[0]); }
    else if (m[2]) out.push(h('code', {}, m[2].slice(1, -1)));
    else if (m[3]) out.push(h('strong', {}, inline(m[3])));
    else if (m[4]) out.push(h('em', {}, m[4]));
    else { const url = m[6] || m[7]; out.push(h('a', { href: url, title: url, onclick: e => { e.preventDefault(); fire('link', url); } }, m[5] || url)); }
  }
  out.push(s.slice(at));
  return out;
}
/** The parts of a text. mark, when given, learns where the last part begins that more words can still change: after `line` lines, `n` parts. */
export function markdown(src, mark) {
  const out = [], lines = src.replace(/\r/g, '').split('\n'); let i = 0, m;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; if (mark && i < lines.length) Object.assign(mark, { line: i, n: out.length }); continue; }
    if (m = l.match(/^\s*```(\S*)/)) {
      const body = []; i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) body.push(lines[i++]);
      i++; const code = body.join('\n');
      out.push(h('div.codebox', {}, h('header', {}, m[1] || 'text', h('button.btn.ghost', { style: 'height:26px;font-size:13px', onclick: () => { navigator.clipboard.writeText(code); toast('Copied'); } }, 'Copy')), h('pre', {}, code)));
    } else if (m = l.match(/^(#{1,4})\s+(.*)/)) { out.push(h(m[1].length < 3 ? 'h3' : 'h4', {}, inline(m[2]))); i++; }
    else if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { out.push(h('hr')); i++; }
    else if (/^\s*>/.test(l)) { const b = []; while (i < lines.length && /^\s*>/.test(lines[i])) b.push(lines[i++].replace(/^\s*> ?/, '')); out.push(h('blockquote', {}, inline(b.join(' ')))); }
    else if (/^\s*\|.*\|/.test(l) && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1] || '')) {
      const cells = x => x.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim()); const head = cells(l); i += 2; const rows = [];
      while (i < lines.length && /\|/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push(h('table', {}, h('tr', {}, head.map(c => h('th', {}, inline(c)))), rows.map(r => h('tr', {}, r.map(c => h('td', {}, inline(c)))))));
    } else if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) { const r = list(lines, i); out.push(r.el); i = r.i; }
    else { const b = []; while (i < lines.length && lines[i].trim() && !/^(\s*```|#{1,4}\s|\s*([-*+]|\d+[.)])\s+|\s*>|\s*\|)/.test(lines[i])) b.push(lines[i++]); if (!b.length) b.push(lines[i++]); out.push(h('p', {}, inline(b.join('\n').replace(/\n/g, ' ')))); }
  }
  return out;
}
function list(lines, i) {
  const re = /^(\s*)([-*+]|\d+[.)])\s+(.*)/, first = lines[i].match(re), ind = first[1].length, el = h(/\d/.test(first[2]) ? 'ol' : 'ul', /\d/.test(first[2]) ? { start: parseInt(first[2]) } : {});
  while (i < lines.length) {
    const m = lines[i].match(re);
    if (m && m[1].length > ind + 1) { const r = list(lines, i); (el.lastChild || el).append(r.el); i = r.i; }
    else if (m && m[1].length >= ind) { el.append(h('li', {}, inline(m[3]))); i++; }
    else if (lines[i].trim() && /^\s+/.test(lines[i]) && !m && el.lastChild) { el.lastChild.append(' ', ...inline(lines[i].trim())); i++; }
    else break;
  }
  return { el, i };
}

const COLOR = { red: 'danger', yellow: 'decide', grey: 'feedback' };
export function question(b, big = true) {
  const done = b.answer != null, answer = guardErr(async o => { if (b.color === 'grey') { b.answer = o.id; fire('say', o.label); } const r = await post('answer', { id: b.id, value: o.id }); if (b.color !== 'grey' && !r.ok) toast('This question is no longer waiting.', true); });
  const label = b.options.find(o => o.id === b.answer)?.label || b.answer;
  const acts = done ? h('span.said', {}, b.answer === '' ? 'Not answered' : 'You said: ' + label) : b.options.map(o => h('button.btn', { class: o.main ? (b.color === 'red' ? 'red' : b.color === 'yellow' ? 'primary' : '') : '', 'data-answer': o.id, onclick: () => answer(o) }, o.label));
  if (b.look === 'pick' && !done) {  // a list to choose from: the choice first, then one button to confirm it
    const main = b.options.filter(o => o.id !== 'cancel'), sel = main.find(o => o.id === b.sel) || main.find(o => o.main) || main[0], e = h('div.ask.decide', { 'data-q': b.id, 'data-color': b.color }, h('h4', {}, b.title), b.body && h('p', {}, b.body),
      h('div.opts-list', {}, main.map(o => h('div.optrow', {}, h('button.choice', { style: 'flex:1', class: o === sel ? 'sel' : '', 'data-pick': o.id, onclick: () => { b.sel = o.id; e.replaceWith(question(b, big)); } }, h('span.rd'), h('div', {}, o.label, o.tag && h('span.tag2', {}, o.tag), o.note && h('small', {}, o.note))), /^(image|edit|video|music|3d)-|^voice:/.test(o.id) && actions.info?.(o.id)))),
      h('div.acts', { style: 'margin-top:12px' }, h('button.btn.primary', { 'data-answer': sel.id, onclick: () => answer(sel) }, 'Use ' + sel.label), h('button.btn.ghost', { 'data-answer': 'cancel', onclick: () => answer(b.options.at(-1)) }, 'Cancel')));
    return own(e, [b.id, b.answer, b.sel]);
  }
  if (b.slot === 'dock' && !big) return h('div.ctxbar', { 'data-q': b.id, 'data-color': b.color }, icon('memory', 'sm'), h('span', {}, h('b', {}, b.title), ' ', b.body), h('span.spacer'), acts);
  return h('div.ask', { class: COLOR[b.color] + (done ? ' answered' : ''), 'data-q': b.id, 'data-color': b.color, 'data-protected': b.protected || null }, h('h4', {}, b.color === 'red' && icon('hand', 'sm'), b.title),
    b.mono && h('span.cmd', {}, b.mono), b.body ? h('p', {}, inline(b.body)) : h('p', { style: 'margin:0 0 8px' }), h('div.acts', {}, acts));
}

const shownText = b => b.text.replace(/\[\[\s*part\s*:[^\]]*(\]\]?|$)/gi, '');
/** More words for an answer that is on screen: only what stands after its last finished paragraph is drawn again, so a long answer costs no more than a short one. */
export function grow(el, b, enter) {
  const src = shownText(b).replace(/\r/g, ''), was = el._grown, from = was && src.startsWith(was.head) && el.childNodes.length >= was.n ? was : { head: '', n: 0 };
  const rest = src.slice(from.head.length), mark = {}, parts = markdown(rest, mark);
  parts.forEach((p, k) => { const old = el.childNodes[from.n + k]; if (old) patch(old, p, enter); else { el.append(p); enter?.(p); } });
  while (el.childNodes.length > from.n + parts.length) el.lastChild.remove();
  el._grown = mark.line ? { head: from.head + rest.split('\n').slice(0, mark.line).join('\n') + '\n', n: from.n + mark.n } : from;
}

export const drawers = {};  // other features add their own block types here
export function block(b, ctx) {
  if (drawers[b.type]) return drawers[b.type](b, ctx);
  if (b.type === 'text') return h('div.answer', { 'data-b': b.id }, markdown(shownText(b)));
  if (b.type === 'think') {
    return h('div.think', { 'data-b': b.id }, h('button', { 'aria-expanded': !!b.open, onclick: e => { b.open = !b.open; e.currentTarget.setAttribute('aria-expanded', b.open); e.currentTarget.nextElementSibling.hidden = !b.open; } }, `Thought for ${b.seconds || 0} s`, icon('down', 'xs')), h('div', { hidden: !b.open }, b.text));
  }
  if (b.type === 'step') {
    const det = b.detail && h('div.detail', { hidden: !b.open }, b.detail);
    const row = h('button.step', { class: b.status || '', 'data-step': b.kind || b.icon, onclick: e => { if (b.kind === 'edit' || b.kind === 'create') fire('open-pane', 'changes'); const d = e.currentTarget.nextElementSibling; if (d) { b.open = !b.open; d.hidden = !b.open; } } },
      b.status === 'running' ? h('span.spin', { 'aria-label': 'running' }) : icon(({ terminal: 'term', file: 'canvas' })[b.icon] || b.icon, 'sm'), b.sub && h('span.sub', {}, 'subagent'), h('span.tx', {}, inline(b.text)),
      b.add ? h('span.add', {}, '+' + b.add) : null, b.rem ? h('span.del', {}, '\u2212' + b.rem) : null, b.good && h('span.good', {}, b.good), b.bad && h('span.bad', {}, b.bad));
    return h('div', { 'data-b': b.id }, row, det);
  }
  if (b.type === 'plan') return h('div.card.plan', { 'data-b': b.id }, h('h4', {}, 'Plan', h('small', {}, `${b.steps.filter(s => s.state === 'done').length} of ${b.steps.length} done`)),
    b.steps.map(s => h('div.pi', { class: s.state }, h('span.cb', {}, s.state === 'done' && icon('check', 'xs')), s.text)));
  if (b.type === 'question') return question(b);
  if (b.type === 'saved') return h('div.step', { 'data-b': b.id }, icon('memory', 'sm'), h('span.tx', {}, b.scope === 'global' ? 'Saved for every chat: ' : 'Saved for this chat: ', b.text), h('button.btn.ghost', { style: 'height:24px;font-size:13px', onclick: () => fire('view', 'settings:memory') }, 'Edit'));
  if (b.type === 'note') return h('div.note', { 'data-b': b.id }, b.text);
  if (b.type === 'error') return h('div.err', { 'data-b': b.id }, b.text);
  return h('div');
}
