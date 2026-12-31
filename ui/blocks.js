// Draws one answer: text, steps, plans, questions. Everything from the model goes in as text, never as HTML.
import { actions, h, icon, post, get, toast, guardErr, S, fire } from './core.js';
import { own, patch } from './smooth.js';
import { tex } from './tex.js';

let sources = null;  // numbered sources of the answer being drawn
export const withSources = (list, f) => { sources = list; try { return f(); } finally { sources = null; } };
const inlineRe = /\[(\d{1,2})\](?!\()|(?<!`)(`{1,2})(?!`)(.+?)(?<!`)\2(?!`)|\*\*\*(?=\S)([^*\n]+)\*\*\*|(?<!\d)\*\*(?=\S)(.+?)\*\*|(?<![\w\\/])__(?!\w+__)(?=\S)([^\n]+?)__(?!\w)|~~(?=\S)([^~\n]+)~~|(?<![\w*])\*(?=[^\s*])((?:[^*\n]|\*\*[^*\n]+\*\*)+)(?<=\S)\*(?![\w*])|(?<![\w\\/.])_(?=[^\s_])([^_\n]+)(?<=\S)_(?![\w./\\])|\[([^\]\n]{1,500})\]\((https?:\/\/(?:[^\s()]|\([^\s()]*\))+)(?:\s+"[^"\n]*")?\)|<(https?:\/\/[^\s<>]+)>|(https?:\/\/(?:[^\s<>()]|\([^\s<>()]*\))*(?:[^\s<>().,;:!?]|\([^\s<>()]*\)))|(<[bB][rR]\s*\/?>|\v)|\\\((.{1,1000}?)\\\)|\\\[(.{1,2000}?)\\\]|\$\$([^$\n]{1,2000})\$\$|(?<![\w$\\])\$(?=[^\s$])([^$\n]{0,400}?[^\s$\\])\$(?![\w$])|(?<!\b[A-Za-z]:(?:\\\S*)?|\\\\\S*)\\([_#$~`|<>+!]|\*(?!\.\w)|(?<=\d\\)\.|(?<=(?:^|\s)\\)-)|&(#\d{1,7}|#[xX][\da-fA-F]{1,6}|[A-Za-z]\w{1,30});/g;
const sign = s => { const t = document.createElement('textarea'); t.innerHTML = s; return t.value; };  // &nbsp; and &lt; as the letters they stand for; a text box runs nothing
const formula = (s, big) => { try { return own(tex(s, big), s); } catch { return h('code', {}, s); } };  // thousands of nested signs are no formula
export function inline(s) {
  const out = []; let at = 0;
  for (const m of s.matchAll(inlineRe)) {
    out.push(s.slice(at, m.index)); at = m.index + m[0].length;
    if (m[1]) { const s = sources?.find(x => x.n === +m[1]); out.push(s ? h('a.src', { href: s.url, title: `${s.title}\n${s.url}`, 'data-src': s.n, onclick: e => { e.preventDefault(); fire('link', s.url); } }, m[1]) : m[0]); }
    else if (m[2]) out.push(h('code', {}, (m[2].length > 1 ? m[3].trim() : m[3]).replaceAll('\v', ' ')));
    else if (m[4]) out.push(h('strong', {}, h('em', {}, inline(m[4]))));
    else if (m[5] || m[6]) out.push(h('strong', {}, inline(m[5] || m[6])));
    else if (m[7]) out.push(h('s', {}, inline(m[7])));
    else if (m[8] || m[9]) out.push(h('em', {}, inline(m[8] || m[9])));
    else if (m[14]) out.push(h('br'));
    else if (m[15] || m[16] || m[17]) out.push(formula(m[15] || m[16] || m[17]));
    else if (m[18]) out.push(/[\\^_=+<>'(]|^[A-Za-z]'?$/.test(m[18]) ? formula(m[18]) : m[0]);  // "$5" and "$10" are money
    else if (m[19]) out.push(m[19]);  // \* and \$ are meant to be seen as * and $
    else if (m[20]) out.push(sign(m[0]));
    else { const url = m[11] || m[12] || m[13]; out.push(h('a', { href: url, title: url, onclick: e => { e.preventDefault(); fire('link', url); } }, m[10]?.replaceAll('\v', ' ') || url)); }
  }
  out.push(s.slice(at));
  return out;
}
const fence = l => l.match(/^(\s*)(`{3,}|~{3,})\s*([^\s`]*)[^`]*$/), shuts = (l, f) => { const t = l.trim(); return t.length >= f[2].length && !t.replaceAll(f[2][0], ''); };  // three signs open a code box, as many or more close it: a box may show a smaller one inside
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/, ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)/, NEXT = /^(\s*(```|~~~)|#{1,6}\s|\s*([-*+]|\d+[.)])\s+|\s*>|\s*\||\s*([-*_])(\s*\4){2,}\s*$|\s*(\$\$|\\\[))/;
/** The cells of a table line. "\|" is a sign, not a border; so is one inside `code`, when the line would have too many cells otherwise. */
function cells(l, most) {
  const cut = re => l.trim().replace(/^\||(?<!\\)\|$/g, '').split(re).map(c => c.trim().replaceAll('\\|', '|')), all = cut(/(?<!\\)\|/);
  return all.length > most && l.includes('`') ? cut(/(?<!\\)\|(?=(?:[^`]*`[^`]*`)*[^`]*$)/) : all;
}
/** The parts of a text. mark, when given, learns where the last part begins that more words can still change: after `line` lines, `n` parts. A new line stays a new line (poems, addresses, letters) unless wrap says that the text is only broken at a width. */
export const markdown = (src, mark, wrap) => parts(src.replace(/\r/g, '').split('\n'), mark, wrap, 0);
// Inside a paragraph \v stands for a new line that stays one; as <br> it showed up in `code` and between two lone `
function parts(lines, mark, wrap, deep) {
  const out = []; let i = 0, m;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; if (mark && i < lines.length && !/^[UO]L$/.test(out.at(-1)?.nodeName)) Object.assign(mark, { line: i, n: out.length }); continue; }  // a list can go on after an empty line
    if (m = fence(l)) {
      const body = [], gap = m[1].length; i++;
      while (i < lines.length && !shuts(lines[i], m)) { const x = lines[i++]; body.push(x.slice(Math.min(gap, x.length - x.trimStart().length))); }  // a box that stands further in: its code does not
      i++; const code = body.join('\n');
      out.push(h('div.codebox', {}, h('header', {}, m[3] || 'text', h('button.btn.ghost', { style: 'height:26px;font-size:13px', onclick: () => { navigator.clipboard.writeText(code); toast('Copied'); } }, 'Copy')), h('pre', {}, code)));
    } else if ((m = l.match(/^\s*(\$\$|\\\[)(.*)/)) && (m = display(lines, i, m))) { out.push(h('div.formula', {}, formula(m.src, true))); i = m.i; }
    else if (m = l.match(/^(#{1,6})\s+(.*)/)) { out.push(h(m[1].length < 3 ? 'h3' : 'h4', {}, inline(m[2]))); i++; }
    else if (RULE.test(l)) { out.push(h('hr')); i++; }
    else if (/^\s*>/.test(l) && deep < 12) { const b = []; while (i < lines.length && /^\s*>/.test(lines[i])) b.push(lines[i++].replace(/^\s*> ?/, '')); out.push(h('blockquote', {}, parts(b, null, wrap, deep + 1))); }
    else if (/^\s*\|.*\|/.test(l) && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1] || '')) {
      const head = cells(l, 99); i += 2; const rows = [];
      while (i < lines.length && /\|/.test(lines[i])) rows.push(cells(lines[i++], head.length));
      out.push(h('table', {}, h('tr', {}, head.map(c => h('th', {}, inline(c)))), rows.map(r => h('tr', {}, r.map(c => h('td', {}, inline(c)))))));
    } else if (ITEM.test(l) && deep < 12) { const r = list(lines, i, wrap, deep); out.push(r.el); i = r.i; }
    else { const b = [lines[i++]]; while (i < lines.length && lines[i].trim() && !NEXT.test(lines[i])) b.push(lines[i++]); out.push(h('p', {}, inline(b.map(x => x.replaceAll('\v', '').trimStart()).join('\n').trimEnd().replace(wrap ? / {2,}\n/g : /\s*\n/g, '\v').replace(/\n/g, ' ')))); }
  }
  return out;
}
/** A formula on lines of its own: $$ ... $$ or \\[ ... \\]. Null while its end is missing or when more words stand behind it. */
function display(lines, i, m) {
  const end = m[1] === '$$' ? '$$' : '\\]', src = []; let l = m[2];
  for (;;) { const at = l.indexOf(end); if (at >= 0) return l.slice(at + 2).trim().replace(/^[.,]$/, '') || !(src.push(l.slice(0, at)), src.join(' ').trim()) ? null : { src: src.join(' '), i: i + 1 }; src.push(l); l = lines[++i]; if (!l?.trim()) return null; }
}
/** A list. What stands further in than its sign belongs to the item: more text, a code box, a list of its own. */
function list(lines, i, wrap, deep) {
  const far = l => l.match(/^\s*/)[0].replaceAll('\t', '    ').length, first = lines[i].match(ITEM), ind = far(lines[i]), num = /\d/.test(first[2]), el = h(num ? 'ol' : 'ul', num ? { start: parseInt(first[2]) } : {});
  while (i < lines.length) {
    const m = lines[i].match(ITEM); if (!m || RULE.test(lines[i]) || far(lines[i]) < ind || /\d/.test(m[2]) !== num) break;
    const body = [m[3]], w = far(lines[i]) + m[2].length + 1; let box = fence(m[3]); i++;
    while (i < lines.length) {
      const l = lines[i]; let k = i; while (k < lines.length && !lines[k].trim()) k++;
      if (!box && (k === lines.length || (ITEM.test(lines[k]) || k > i ? far(lines[k]) <= ind + 1 : !far(lines[k])))) break;
      let at = 0, col = 0; while (col < w && /[ \t]/.test(l[at] || '')) col += l[at++] === '\t' ? 4 : 1;
      body.push(' '.repeat(Math.max(0, col - w)) + l.slice(at)); i++;  // a tab behind that stays one: a Makefile is nothing without it
      if (box) { if (shuts(l, box)) box = null; } else box = fence(l);
    }
    const kids = parts(body, null, wrap, deep + 1); el.append(h('li', {}, kids[0]?.nodeName === 'P' ? [...kids.shift().childNodes] : null, kids));
    let k = i; while (k < lines.length && !lines[k].trim()) k++;
    if (k > i && k < lines.length && ITEM.test(lines[k]) && !RULE.test(lines[k]) && far(lines[k]) >= ind && far(lines[k]) <= ind + 1 && /\d/.test(lines[k].match(ITEM)[2]) === num) i = k;  // an empty line between two items
  }
  return { el, i };
}

const COLOR = { red: 'danger', yellow: 'decide', grey: 'feedback' };
export function question(b, big = true) {
  const done = b.answer != null || b.gone, answer = guardErr(async o => { if (b.color === 'grey') { b.answer = o.id; fire('say', o.label); } const r = await post('answer', { id: b.id, value: o.id }); if (b.color !== 'grey' && !r.ok) toast('This question is no longer waiting.', true); });
  const label = b.options.find(o => o.id === b.answer)?.label || b.answer;
  const acts = done ? h('span.said', {}, b.answer != null ? 'You said: ' + label : 'This was not answered.') : b.options.map(o => h('button.btn', { class: o.main ? (b.color === 'red' ? 'red' : b.color === 'yellow' ? 'primary' : '') : '', 'data-answer': o.id, onclick: () => answer(o) }, o.label));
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

/** A command stands there as it runs: it may hold ` and ** and several lines, which are no signs of ours. */
const stepText = b => { const m = b.kind === 'command' && b.text.match(/^([^`]*)`([^]*)`([^`]*)$/); return m ? [m[1], h('code', {}, m[2]), m[3]] : inline(b.text); };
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
      b.status === 'running' ? h('span.spin', { 'aria-label': 'running' }) : icon(({ terminal: 'term', file: 'canvas' })[b.icon] || b.icon, 'sm'), b.sub && h('span.sub', {}, 'subagent'), h('span.tx', {}, stepText(b)),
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
