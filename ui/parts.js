// Live parts inside answers. The app draws them and does the calculating; a part cannot reach the network, the disk or a tool.
import { S, h, icon, post, toast, fire } from './core.js';
import { inline, drawers } from './blocks.js';
import { own } from './smooth.js';

// ---------- formulas: a small reader, no eval ----------
const FN = { min: Math.min, max: Math.max, round: (x, d = 0) => Math.round(x * 10 ** d) / 10 ** d, floor: Math.floor, ceil: Math.ceil, sqrt: Math.sqrt, pow: Math.pow, log: Math.log, log10: Math.log10, exp: Math.exp, abs: Math.abs, if: (c, a, b) => c ? a : b };
export function calc(src, vars) {
  const t = src.match(/\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+|[A-Za-z_]\w*|<=|>=|==|!=|\*\*|[-+*/%^(),<>=]/g) || []; let i = 0;
  const ops = [['<', '>', '<=', '>=', '==', '=', '!='], ['+', '-'], ['*', '/', '%']];
  const act = { '<': (a, b) => +(a < b), '>': (a, b) => +(a > b), '<=': (a, b) => +(a <= b), '>=': (a, b) => +(a >= b), '==': (a, b) => +(a === b), '=': (a, b) => +(a === b), '!=': (a, b) => +(a !== b), '+': (a, b) => a + b, '-': (a, b) => a - b, '*': (a, b) => a * b, '/': (a, b) => a / b, '%': (a, b) => a % b };
  const ex = (l = 0) => { if (l === 3) return pw(); let v = ex(l + 1); while (ops[l].includes(t[i])) { const o = t[i++]; v = act[o](v, ex(l + 1)); } return v; };
  const pw = () => { if (t[i] === '-') { i++; return -pw(); } if (t[i] === '+') { i++; return pw(); } const v = at(); if (t[i] === '^' || t[i] === '**') { i++; return v ** pw(); } return v; };
  const at = () => {
    const x = t[i++];
    if (/^[\d.]/.test(x)) return parseFloat(x);
    if (x === '(') { const v = ex(); i++; return v; }
    if (Object.hasOwn(FN, x) && t[i] === '(') { i++; const a = [ex()]; while (t[i] === ',') { i++; a.push(ex()); } i++; return FN[x](...a); }
    if (Object.hasOwn(vars, x)) return vars[x];
    if (x === 'pi') return Math.PI; if (x === 'e') return Math.E;
    return NaN;
  };
  return ex();
}
const num = (v, d) => Number.isFinite(v) ? v && d == null && Math.abs(v) < .1 ? v.toLocaleString('en-GB', { maximumSignificantDigits: 3 }) : v.toLocaleString('en-GB', { minimumFractionDigits: d, maximumFractionDigits: d ?? 2 }) : '-';
const unit = u => !u ? '' : /^[%\u00b0]/.test(u) ? u : ' ' + u;

const box = (b, title, right, body, foot) => h('div.iu', { 'data-b': b.id, 'data-part': b.kind }, (title || right) && h('div.iu-head', {}, h('b', {}, title), right), h('div.iu-body', {}, body), (foot || b.note) && h('div.iu-foot', {}, foot, h('span.spacer'), b.note && h('span', { style: 'padding-right:6px' }, b.note)));
const small = (ic, label, run) => h('button.btn.ghost', { onclick: run }, icon(ic, 'sm'), label);
const copyTable = rows => small('clip', 'Copy as table', () => { navigator.clipboard.writeText(rows.map(r => r.join('\t')).join('\n')); toast('Copied'); });
const table = (cols, rows) => h('table.t.tight', {}, cols && h('tr', {}, cols.map((c, i) => h('th', { class: isNum(rows, i) ? 'n' : '' }, c))), rows.map(r => h('tr', {}, r.map((c, i) => h('td', { class: isNum(rows, i) ? 'n' : '' }, inline(String(c)))))));
const isNum = (rows, i) => i > 0 && rows.length > 0 && rows.every(r => /^[\s\d.,%+\-\u2212\u20ac$]+\D{0,6}$/.test(r[i] || ''));

const draw = {
  stats: (b, d) => h('div.stats', { 'data-b': b.id, 'data-part': 'stats', title: b.note || null }, d.items.map(x => h('div.stat', {}, h('small', {}, x.label), h('b', {}, x.value), h('span', {}, x.note)))),
  table: (b, d) => box(b, d.title, null, table(d.columns, d.rows), copyTable([d.columns, ...d.rows])),
  chart(b, d, keep) {
    const k = b.kept?.tab || 0, s = d.series[k] || d.series[0];
    const tabs = d.series.length > 1 && h('div.seg', {}, d.series.map((x, i) => h('button', { class: i === k ? 'on' : '', onclick: () => keep({ tab: i }) }, x.name)));
    const top = Math.max(...s.values.map(Math.abs), 1e-9), val = v => num(v, Number.isInteger(v) ? 0 : undefined) + unit(d.unit);
    const body = d.type === 'line' ? line(d, s, val) : d.type === 'pie' ? shares(d, s, val)
      : h('div.bars', {}, d.labels.map((l, i) => h('div.bar', {}, h('span', {}, l), h('div.trk', {}, h('i', { style: `width:${100 * Math.abs(s.values[i]) / top}%` })), h('b', {}, val(s.values[i])))));
    return box(b, d.title, tabs, body, copyTable([['', ...d.series.map(x => x.name)], ...d.labels.map((l, i) => [l, ...d.series.map(x => x.values[i])])]));
  },
  calculator(b, d, keep) {
    const vars = Object.fromEntries(d.inputs.map(i => [i.id, b.kept?.vars?.[i.id] ?? i.value])), out = d.results.map(() => h('b'));
    const show = () => d.results.forEach((r, i) => { out[i].textContent = num(calc(r.formula, vars), r.digits) + unit(r.unit); });
    const rows = d.inputs.map(i => {
      const at = v => (v - i.min) / (i.max - i.min) * 100, dig = (String(i.step).split('.')[1] || '').length, val = h('b', {}, num(vars[i.id], dig) + unit(i.unit));
      const r = h('input', { type: 'range', min: i.min, max: i.max, step: i.step, 'aria-label': i.label, 'data-input': i.id, style: `--v:${at(vars[i.id])}%`, oninput: () => { vars[i.id] = +r.value; r.style.setProperty('--v', at(+r.value) + '%'); val.textContent = num(+r.value, dig) + unit(i.unit); show(); }, onchange: () => keep({ vars }, true) });
      r.value = vars[i.id];
      return h('div.range', {}, h('span', {}, i.label), r, val);
    });
    show();
    return box(b, d.title, null, [rows, h('div.stats', {}, d.results.map((r, i) => h('div.stat', { 'data-result': i }, h('small', {}, r.label), out[i])))], small('refresh', 'Reset', () => keep({ vars: null })));
  },
  tabs(b, d, keep) { const k = b.kept?.tab || 0; return box(b, null, null, [h('div.seg', {}, d.tabs.map((t, i) => h('button', { class: i === k ? 'on' : '', onclick: () => keep({ tab: i }) }, t.label))), h('p', { style: 'margin-top:10px;white-space:pre-wrap' }, inline(d.tabs[k].text))]); },
  choices(b, d, keep) {
    const sel = b.kept?.sel, sent = b.kept?.sent;
    return h('div.ask.decide', { 'data-b': b.id, 'data-part': 'choices', class: sent ? 'answered' : '' }, h('h4', {}, d.question), h('p', {}, 'Your choice is sent as your next message.'),
      h('div.opts-list', {}, d.options.map((o, i) => h('button.choice', { class: sel === i ? 'sel' : '', disabled: !!sent, onclick: () => keep({ sel: i }) }, h('span.rd'), o))),
      sent ? null : h('div.acts', { style: 'margin-top:12px' }, h('button.btn.primary', { disabled: sel == null, onclick: () => { keep({ sel, sent: true }, true); fire('say', d.options[sel]); } }, 'Use this')));
  },
  checklist(b, d, keep) {
    const on = b.kept?.done || [], n = d.items.filter((_, i) => on.includes(i)).length;
    return box(b, d.title, h('span.t3', { style: 'margin-left:auto;font-size:13.5px' }, `${n} of ${d.items.length} done`), [h('div.prog', { style: 'margin-bottom:6px' }, h('i', { style: `width:${100 * n / d.items.length}%` })),
      d.items.map((x, i) => h('button.todo', { role: 'checkbox', 'aria-checked': on.includes(i), class: on.includes(i) ? 'done' : '', onclick: () => keep({ done: on.includes(i) ? on.filter(y => y !== i) : [...on, i] }) }, h('span.cb', {}, on.includes(i) && icon('check', 'xs')), x.text, x.note && h('small', {}, x.note)))]);
  },
  timeline(b, d, keep) {
    const k = b.kept?.at ?? 0, n = d.items.length;
    return box(b, d.title, null, [h('div.tl', { style: `--n:${n}` }, d.items.map((x, i) => h('button', { class: (i === k ? 'on ' : '') + (i % 2 ? 'low' : ''), 'aria-pressed': i === k, onclick: () => keep({ at: i }) }, h('span', {}, h('b', {}, x.title), h('small', {}, x.when)), h('i')))),
      h('p.tlnote', {}, h('b', {}, `${d.items[k].title}, ${d.items[k].when}. `), inline(d.items[k].text))]);
  },
  quiz(b, d, keep) {
    const a = b.kept?.answers || {}, k = b.kept?.at || 0, q = d.questions[k], mine = a[k], right = q.right - 1, ok = Object.entries(a).filter(([i, v]) => d.questions[i].right - 1 === v).length;
    return box(b, q.question, h('span.t3', { style: 'margin-left:auto;font-size:13.5px;white-space:nowrap' }, `question ${k + 1} of ${d.questions.length}`), [h('div.opts-list', {}, q.options.map((o, i) => h('button.choice', { class: mine != null && i === right ? 'right' : mine === i ? 'wrong' : '', disabled: mine != null, onclick: () => keep({ at: k, answers: { ...a, [k]: i } }) }, h('span.rd'), o, mine != null && i === right ? h('small', {}, 'Right') : mine === i ? h('small', {}, 'Wrong') : null))),
      mine != null && h('p.t2', { style: 'margin-top:10px;font-size:14.5px' }, inline(q.why))],
      [h('span', { style: 'padding-left:6px' }, `${ok} of ${Object.keys(a).length} right so far`), h('span.spacer'), k + 1 < d.questions.length ? h('button.btn', { onclick: () => keep({ at: k + 1, answers: a }) }, 'Next question', icon('right', 'xs')) : h('button.btn', { onclick: () => keep({ at: 0, answers: {} }) }, 'Start again')]);
  },
  steps: (b, d) => box(b, d.title, null, h('ol.stp', {}, d.items.map((x, i) => h('li', {}, h('span', {}, i + 1), h('div', {}, h('b', {}, x.title), h('p', {}, inline(x.text))))))),
  diff(b, d, keep) {
    const k = b.kept?.tab || 0, A = d.before.split(/(\s+)/), B = d.after.split(/(\s+)/);
    return box(b, d.title, h('div.seg', {}, ['Changes', 'Before', 'After'].map((t, i) => h('button', { class: i === k ? 'on' : '', onclick: () => keep({ tab: i }) }, t))), h('p', { style: 'white-space:pre-wrap;line-height:1.7' }, k === 1 ? d.before : k === 2 ? d.after : words(A, B)), small('clip', 'Copy the new text', () => { navigator.clipboard.writeText(d.after); toast('Copied'); }));
  },
  callout: (b, d) => box(b, d.title, null, h('p.t2', {}, inline(d.text))),
  form(b, d, keep) {
    const sent = b.kept?.sent, f = d.fields.map(x => x.type === 'choice' ? h('select.field', { 'aria-label': x.label, disabled: !!sent }, x.options.map(o => h('option', {}, o))) : h('input.field', { type: x.type === 'number' ? 'number' : 'text', 'aria-label': x.label, disabled: !!sent }));
    f.forEach((e, i) => { if (b.kept?.values?.[i] != null) e.value = b.kept.values[i]; });
    const text = () => d.fields.map((x, i) => `${x.label}: ${f[i].value || '-'}`).join('\n'), prev = h('p.t3', { style: 'white-space:pre-wrap;font-size:13.5px;margin-top:10px' }, 'Sent as your next message:\n' + text());
    f.forEach(e => e.addEventListener('input', () => { prev.textContent = 'Sent as your next message:\n' + text(); }));
    return box(b, d.title, null, [d.fields.map((x, i) => h('label', { style: 'display:block;font-size:14px;color:var(--text-2);margin-top:8px' }, x.label, f[i])), prev, sent ? null : h('button.btn.primary', { style: 'margin-top:12px', onclick: () => { keep({ sent: true, values: f.map(e => e.value) }, true); fire('say', text()); } }, d.button || 'Send')]);
  },
  chess(b, d, keep) {
    const n = d.fens.length, k = Math.min(b.kept?.at ?? n - 1, n - 1), to = i => () => keep({ at: Math.max(0, Math.min(n - 1, i)) }), first = d.fens[0].split(' '), num0 = +first[5] || 1, black = first[1] === 'b';
    return box(b, d.title, h('span.t3', { style: 'margin-left:auto;font-size:13.5px' }, d.fens[k].split(' ')[1] === 'w' ? 'White to move' : 'Black to move'), h('div', { style: 'display:flex;gap:16px;flex-wrap:wrap' }, board(d.fens[k]),
      h('div', { style: 'flex:1;min-width:150px' }, h('p', { style: 'line-height:2' }, d.sans.map((m, i) => { const p = i + (black ? 1 : 0); return [p % 2 === 0 ? h('span.t3', {}, ` ${num0 + p / 2}. `) : i === 0 ? h('span.t3', {}, `${num0}... `) : ' ', h('button.mv', { class: i + 1 === k ? 'on' : '', onclick: to(i + 1) }, m)]; })), d.note && h('p.t2', { style: 'margin-top:8px;font-size:14.5px' }, inline(d.note)))),
      n > 1 ? [h('button.btn.ghost', { onclick: to(0) }, 'Start'), h('button.btn.ghost', { onclick: to(k - 1) }, 'Back'), h('button.btn.ghost', { onclick: to(k + 1) }, 'Next'), h('button.btn.ghost', { onclick: to(n - 1) }, 'End')] : small('clip', 'Copy position', () => { navigator.clipboard.writeText(d.fens[k]); toast('Copied'); }));
  },
};
const GLYPH = { k: '\u265A', q: '\u265B', r: '\u265C', b: '\u265D', n: '\u265E', p: '\u265F' };
export function board(fen) {
  const cells = []; fen.split(' ')[0].split('/').forEach((r, y) => { let x = 0; for (const c of r.replace(/\[.*/, '')) { if (/\d/.test(c)) for (let i = 0; i < +c; i++) cells.push(sq(x++, y)); else cells.push(sq(x++, y, c)); } });
  return h('div.cboard', { role: 'img', 'aria-label': 'Chess board: ' + fen }, cells);
}
const sq = (x, y, c) => h('span', { class: (x + y) % 2 ? 'dk' : 'lt' }, c && h('span.cp', { class: c === c.toLowerCase() ? 'b' : 'w' }, GLYPH[c.toLowerCase()] + '\uFE0E'));
function words(A, B) {
  if (A.length * B.length > 4e6) return B.join('');
  const L = Array.from({ length: A.length + 1 }, () => new Uint16Array(B.length + 1)), out = [];
  for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  let i = 0, j = 0;
  while (i < A.length || j < B.length) { if (i < A.length && j < B.length && A[i] === B[j]) { out.push(A[i]); i++; j++; } else if (j >= B.length || i < A.length && L[i + 1][j] >= L[i][j + 1]) out.push(h('del', {}, A[i++])); else out.push(h('ins', {}, B[j++])); }
  return out;
}
const NS = 'http://www.w3.org/2000/svg', svg = (t, a, ...k) => { const e = document.createElementNS(NS, t); for (const [n, v] of Object.entries(a)) e.setAttribute(n, v); e.append(...k); return e; };
function line(d, s, val) {
  const W = 700, H = 190, lo = Math.min(0, ...s.values), hi = Math.max(...s.values, lo + 1e-9), x = i => 10 + i * (W - 20) / Math.max(1, s.values.length - 1), y = v => 12 + (1 - (v - lo) / (hi - lo)) * (H - 24);
  const tip = h('p.t2', { style: 'font-size:14px;min-height:20px' }, `${d.labels.at(-1)}: ${val(s.values.at(-1))}`);
  const g = svg('svg', { viewBox: `0 0 ${W} ${H}`, style: 'width:100%;display:block', role: 'img', 'aria-label': d.title }, svg('line', { x1: 10, x2: W - 10, y1: y(lo), y2: y(lo), stroke: '#333' }), svg('path', { d: s.values.map((v, i) => `${i ? 'L' : 'M'}${x(i)} ${y(v)}`).join(''), fill: 'none', stroke: '#FFE01A', 'stroke-width': 2.5, 'stroke-linejoin': 'round' }),
    ...s.values.map((v, i) => { const c = svg('circle', { cx: x(i), cy: y(v), r: 4.5, fill: '#FFE01A' }); c.addEventListener('pointerenter', () => { tip.textContent = `${d.labels[i]}: ${val(v)}`; }); return c; }));
  const every = Math.ceil(d.labels.length / 8);
  return [tip, g, h('div', { style: 'display:flex;justify-content:space-between;font-size:13px;color:var(--text-3)' }, d.labels.filter((_, i) => i % every === 0).map(l => h('span', {}, l)))];
}
function shares(d, s, val) {  // a pie as one divided bar with its list: small shares stay readable
  const sum = s.values.reduce((a, v) => a + v, 0) || 1, tone = i => i ? ['#B3B3B3', '#8C8C8C', '#6E6E6E', '#565656', '#444444'][Math.min(i - 1, 4)] : 'var(--y)', ord = s.values.map((v, i) => [v, i]).sort((a, b) => b[0] - a[0]);
  return [h('div.share', {}, ord.map(([v], n) => h('i', { style: `width:${100 * v / sum}%;background:${tone(n)}` }))), ord.map(([v, i], n) => h('div.row', {}, h('span', {}, h('i.dot', { style: `background:${tone(n)}` }), d.labels[i]), h('span', {}, `${val(v)}, ${num(100 * v / sum, 0)}%`)))];
}

drawers.part = (b, ctx) => {
  if (b.state === 'waiting') return h('div.iu.wait', { 'data-b': b.id, 'data-part': b.kind, 'data-state': 'waiting' }, `Drawing: ${b.about || b.kind}`);
  if (b.state === 'broken') return h('div.iu', { 'data-b': b.id, 'data-part': b.kind, 'data-state': 'broken' }, h('div.iu-body', {}, h('p.t3', { style: 'font-size:14px' }, 'This part could not be drawn, so here is its data.'), b.data?.rows?.length ? table(null, b.data.rows) : h('p.t2', {}, b.about)));
  const chat = S.chat?.id, keep = (k, quiet) => { b.kept = { ...b.kept, ...k }; post('part', { chat, message: ctx.message.id, id: b.id, kept: b.kept }).catch(e => toast(e.message, true)); if (!quiet) document.querySelector(`[data-b="${b.id}"]`)?.replaceWith(drawers.part(b, ctx)); };
  try { const e = draw[b.kind](b, b.data, keep); e.dataset.state = 'ready'; return own(e, [b.id, b.kept, b.note, b.data]); } catch (e) { console.error('part', b.kind, e); return h('div.err', {}, 'This part could not be drawn.'); }
};
