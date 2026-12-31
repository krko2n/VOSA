// Chess: board on the left, moves, review and players on the right (mockup 10).
import { S, h, icon, get, post, on, fire, toast, guardErr, pop, opt, dialog, when, actions } from './core.js';
import { pages } from './pages.js';
import { own, glide, calm } from './smooth.js';

const C = { game: null, at: null, tab: 'moves', flip: false, sel: null, info: null };
const GLYPH = { k: '\u265A', q: '\u265B', r: '\u265C', b: '\u265D', n: '\u265E', p: '\u265F' };
const LABEL = { best: 'Best', excellent: 'Excellent', good: 'Good', inaccuracy: 'Inaccuracy', mistake: 'Mistake', blunder: 'Blunder' };
export function parse(fen) {
  const [b, turn] = fen.split(' '), m = b.match(/^(.*?)\[(.*)\]$/), rows = (m ? m[1] : b).split('/').map(r => {
    const out = []; for (let i = 0; i < r.length; i++) { const d = r.slice(i).match(/^\d+/); if (d) { for (let k = 0; k < +d[0]; k++) out.push(null); i += d[0].length - 1; continue; } if (r[i] === '~') continue; if (r[i] === '+') out.push('+' + r[++i]); else out.push(r[i]); } return out; });
  return { rows, turn, hand: m ? m[2] : null, w: Math.max(...rows.map(r => r.length)), ht: rows.length };
}
const face = (c, letters) => { const b = c.at(-1), l = b.toLowerCase(), g = !letters && !c.startsWith('+') && GLYPH[l]; return c === '*' ? h('span.cp.wall', {}, '\u25A0') : h('span.cp', { class: (b === l ? 'b' : 'w') + (g ? '' : ' let') }, g ? g + '\uFE0E' : c.toUpperCase()); };
const sq = (p, x, y) => String.fromCharCode(97 + x) + (p.ht - y);
// "e2e4", "P@e4", "e7e8q", "a1a10", "e2e4,d5d6": where a move starts and lands
const part = u => { const m = u.split(',')[0].match(/^(?:([+A-Za-z]+)@|([a-l]\d+))([a-l]\d+)/); return m ? { from: m[1] ? m[1] + '@' : m[2], to: m[3] } : { from: u, to: u }; };

const play = guardErr(async move => { C.sel = null; const g = await post('chess', { do: 'move', id: C.game.id, move }); show(g); });
const act = (what, extra) => guardErr(async () => show(await post('chess', { do: what, id: C.game.id, ...extra })));
// what ends a game asks first: the buttons stand right under the board
const sure = (title, body, label, what) => () => dialog(title, h('p.t2', {}, body), [{ label, cls: 'red', run: act(what) }]);
const drop = () => { const id = C.game.id; dialog('Delete this game?', h('p.t2', {}, 'Its moves and its review are removed for good, and it no longer counts under Players.'), [{ label: 'Delete game', cls: 'red', run: async () => { await post('chess', { do: 'delete', id }); if (C.game?.id === id) C.game = null; fire('render'); } }]); };
function show(g) { C.game = g; C.at = null; fire('render'); }
const open = guardErr(async id => { C.sel = null; C.flip = false; C.game = await get('chess_game', { id }); C.at = null; C.tab = 'moves'; if (C.game.white !== 'you' && C.game.black === 'you') C.flip = true; fire('view', 'chess'); });

function land(to, el) {
  const fit = C.game.legal.filter(m => { const p = part(m.uci); return p.from === C.sel && p.to === to; });
  if (fit.length === 1) return play(fit[0].uci);
  if (fit.length) pop(el, [h('div.cap', {}, fit.length > 8 ? 'Finish the move' : 'Which move?'), fit.map(m => opt(null, m.san, m.uci, { run: () => play(m.uci) }))], 230);
}
function board(g) {
  const k = C.at ?? g.fens.length - 1, p = parse(g.fens[k]), last = k > 0 && g.moves[k - 1], lp = last ? (g.mode === 'free' ? { from: (last.match(/([a-l]\d+)-/) || [])[1], to: (last.match(/([a-l]\d+)$/) || [])[1] } : part(last)) : {}, live = k === g.fens.length - 1 && g.legal;
  const targets = live && C.sel ? new Set(g.legal.map(m => part(m.uci)).filter(x => x.from === C.sel).map(x => x.to)) : new Set(), starts = live ? new Set(g.legal.map(m => part(m.uci).from)) : new Set();
  const cells = [], ys = [...Array(p.ht).keys()], xs = [...Array(p.w).keys()]; if (C.flip) { ys.reverse(); xs.reverse(); }
  for (const y of ys) for (const x of xs) {
    const s = sq(p, x, y), c = p.rows[y][x];
    cells.push(h('button.sq', { class: ((x + y) % 2 ? 'dk' : 'lt') + (s === lp.from || s === lp.to ? ' hot' : '') + (s === C.sel ? ' sel' : '') + (targets.has(s) ? ' to' : ''), 'data-sq': s, 'aria-label': s + (c ? ' ' + c : ''),
      onclick: e => { if (targets.has(s)) return land(s, e.currentTarget); const grow = live && !C.sel && p.hand == null && g.legal.find(m => /@/.test(m.uci) && part(m.uci).to === s); if (grow) return play(grow.uci); C.sel = starts.has(s) && C.sel !== s ? s : null; fire('render'); } }, c && face(c, g.letters)));
  }
  const hand = side => { if (p.hand == null) return null; const n = {}; for (const m of p.hand.match(/\+?[A-Za-z]/g) || []) if ((m === m.toUpperCase()) === (side === 'w')) n[m] = (n[m] || 0) + 1;
    return h('span.hand', { 'aria-label': 'In hand' }, Object.entries(n).map(([c, q]) => { const from = [...starts].find(s => s.endsWith('@') && s.slice(0, -1).toUpperCase() === c.toUpperCase()); return h('button', { class: from && C.sel === from ? 'sel' : '', disabled: !from || g.turn !== side, 'data-hand': c, onclick: () => { C.sel = C.sel === from ? null : from; fire('render'); } }, face(c, g.letters), h('small', {}, q)); })); };
  const strip = side => h('div.pl', {}, h('b', {}, g.names[side]), h('span.t3', {}, side === 'w' ? 'White' : 'Black'), hand(side), h('span.spacer'), g.live && !g.live.review && g.live.side === side ? h('span.t2', { 'data-thinking': 1 }, g.live.phase) : k === g.fens.length - 1 && g.status === 'active' && g.turn === side ? h('span', { style: 'color:var(--y-text)' }, g.check ? 'Check. Your move' : 'To move') : null);
  const ev = g.review?.engine?.evals[k], pc = ev == null ? null : 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * Math.max(-1500, Math.min(1500, ev)))) - 1), size = `min(calc((100vh - 270px) / ${p.ht}), calc((100vw - ${(S.layout.sideOpen ? S.layout.side : 0) + 480}px) / ${p.w}), 84px)`;
  slide(k, lp, p);
  return h('div.cwrap', {}, pc != null && h('div.ev', { title: 'Evaluation', class: C.flip ? 'flip' : '' }, h('i', { style: `height:${pc}%` })), h('div', {}, strip(C.flip ? 'w' : 'b'), h('div.brd', { id: 'board', style: `--s:${size};grid-template-columns:repeat(${p.w},var(--s))` }, cells), strip(C.flip ? 'b' : 'w'),
    h('div', { style: 'display:flex;gap:6px;margin-top:6px;flex-wrap:wrap' }, step('Start', 0), step('Back', k - 1), step('Next', k + 1), step('End', null), h('span.spacer'), h('button.btn.ghost', { onclick: () => { C.flip = !C.flip; fire('render'); } }, 'Flip'), g.status === 'active' && !g.legal && !g.live && h('button.btn', { id: 'go-on', onclick: act('go_on') }, 'Go on'), g.status === 'active' ? (mine(g) ? [h('button.btn.ghost', { onclick: sure('Agree a draw?', 'The game ends now, without a winner.', 'Agree a draw', 'draw') }, 'Agree a draw'), h('button.btn.danger', { onclick: sure('Resign this game?', 'The game ends now, and the other side wins.', 'Resign', 'resign') }, 'Resign')] : h('button.btn.danger', { onclick: sure('Stop this game?', 'It ends without a result and cannot go on later.', 'Stop the game', 'stop') }, 'Stop the game')) : null)));
}
// after a step forward or back, the piece that moved glides from where it stood
let was = {};
function slide(k, lp, p) {
  const id = C.game.id, before = was; was = { id, k, lp }; if (before.id !== id || Math.abs(k - before.k) !== 1 || calm()) return;
  const fwd = k > before.k, m = fwd ? lp : before.lp, from = fwd ? m.from : m.to, to = fwd ? m.to : m.from; if (!from || !to || from.endsWith('@') || to.endsWith('@')) return;
  requestAnimationFrame(() => { const a = document.querySelector(`#board [data-sq="${from}"]`), b = document.querySelector(`#board [data-sq="${to}"]`), pc = b?.querySelector('.cp'); if (!a || !pc) return; const x = a.getBoundingClientRect(), y = b.getBoundingClientRect(); b.style.zIndex = 3; glide(pc, x.left - y.left, x.top - y.top); setTimeout(() => { b.style.zIndex = ''; }, 260); fire('cue-tap'); });
}
const mine = g => g.white === 'you' || g.black === 'you';
const step = (t, to) => h('button.btn', { 'data-step': t, onclick: () => { const n = C.game.fens.length - 1; C.at = to == null || to >= n ? null : Math.max(0, to); C.sel = null; fire('render'); } }, t);

const tabs = {
  moves(g) {
    const k = C.at ?? g.fens.length - 1, e = g.review?.engine?.moves, off = g.start_fen.split(' ')[1] === 'b' ? 1 : 0, rows = [];
    const mv = i => i < 0 || i >= g.labels.length ? h('span') : h('button.mv', { class: (i + 1 === k ? 'on ' : '') + (g.meta[i]?.i || g.meta[i]?.a ? 'bad ' : '') + (e?.[i]?.label === 'blunder' || e?.[i]?.label === 'mistake' ? e[i].label : ''), title: [e?.[i] && LABEL[e[i].label], g.meta[i]?.i && 'impossible move', g.meta[i]?.a && 'random move after too many illegal tries', g.meta[i]?.c].filter(Boolean).join('. '), onclick: () => { C.at = i + 1; fire('render'); } }, g.labels[i]);
    for (let i = -off; i < g.labels.length; i += 2) rows.push(h('div.mvr', {}, h('i', {}, (i + off) / 2 + 1 + '.'), mv(i), mv(i + 1)));
    const note = g.meta[k - 1]?.c;
    return [g.status === 'finished' && h('div.card', { style: 'padding:10px 14px;margin-bottom:12px', id: 'result' }, h('b', {}, g.result.replaceAll('1/2', '\u00bd')), h('span.t2', {}, '  ' + g.reason)), g.status === 'active' && g.live?.error && h('div.err', {}, g.live.error, h('button.btn', { style: 'margin-top:8px;display:flex', onclick: act('go_on') }, 'Try again')),
      h('div', { id: 'moves' }, rows.length ? rows : h('p.empty', {}, 'No moves yet.')), note && h('p.t2', { style: 'font-size:14.5px;margin-top:12px' }, note), g.legal?.length ? h('select.field', { style: 'margin-top:14px', 'aria-label': 'Choose a move from the list', id: 'move-list', onchange: ev => ev.target.value && play(ev.target.value) }, h('option', { value: '' }, `Choose from ${g.legal.length} moves`), g.legal.map(m => h('option', { value: m.uci }, m.san === m.uci ? m.uci : `${m.san}  (${m.uci})`))) : null,
      h('h2.sh', { style: 'margin:22px 0 6px' }, 'Rules'), h('p.t2', { style: 'font-size:14px' }, g.rules)];
  },
  review(g) {
    const r = g.review, sel = h('select.field', { 'aria-label': 'Who explains the game', id: 'review-model' }, S.models.map(m => h('option', { value: m.id }, m.name)), h('option', { value: '' }, 'Engine only, no words'));
    if (S.rmodel != null) sel.value = S.rmodel; sel.onchange = () => { S.rmodel = sel.value; };
    const start = [h('label', { style: 'display:block;font-size:14px;color:var(--text-2);margin:12px 0 5px' }, 'Explained by'), sel, h('button.btn', { class: r ? '' : 'primary', id: 'review-go', style: 'margin-top:10px', disabled: !g.moves.length, onclick: guardErr(async () => { C.game = await post('chess', { do: 'review', id: g.id, model: sel.value }); fire('render'); }) }, r ? 'Review again' : 'Review this game')];
    if (g.live?.error) return [h('div.err', { style: 'margin-bottom:12px' }, g.live.error), start];
    if (g.live?.review) return h('p.empty', { id: 'review-wait' }, g.live.phase);
    if (!r) return [h('p.t2', {}, 'The engine checks every move, then a model explains the key moments.'), start];
    const e = r.engine, w = r.words, cnt = s => ['blunder', 'mistake', 'inaccuracy'].map(l => (n => `${n} ${n === 1 ? l : l === 'inaccuracy' ? 'inaccuracies' : l + 's'}`)(r.counts[s][l] || 0)).join(', ');
    return [e ? [h('div.stats', { style: 'margin:0 0 6px' }, ['w', 'b'].map(s => h('div.stat', { 'data-acc': s }, h('small', {}, g.names[s]), h('b', {}, (e.accuracy[s] ?? '-') + '%'), h('span', {}, cnt(s))))), graph(e.evals)] : h('p.t3', { style: 'font-size:14px' }, 'The engine does not know this variant, so this review comes from the model alone.'),
      w && [h('p', { style: 'margin:12px 0', id: 'review-words' }, w.summary), w.key_moments.map(m => h('div.key', {}, h('b', {}, m.move), h('span.tag2', { class: m.label }, LABEL[m.label] || m.label), h('p.t2', {}, m.comment))), [['White', w.tips_white], ['Black', w.tips_black]].map(([n, t]) => t.length ? [h('h2.sh', { style: 'margin:14px 0 4px' }, 'Tips for ' + n), h('ul', { style: 'padding-left:18px;font-size:14.5px;color:var(--text-2)' }, t.map(x => h('li', {}, x)))] : null)],
      !w && e && h('div', {}, e.moves.map((m, i) => m && ['blunder', 'mistake'].includes(m.label) ? h('button.key', { onclick: () => { C.at = i + 1; fire('render'); } }, h('b', {}, g.labels[i]), h('span.tag2', { class: m.label }, LABEL[m.label]), h('p.t2', {}, 'Better: ' + m.best_san)) : null)), start];
  },
  players: () => { const el = h('div', { id: 'players' }); guardErr(async () => { const l = await get('chess_players'); el.replaceChildren(...(l.length ? l.map(p => h('div.card', { style: 'padding:10px 14px;margin-bottom:10px', 'data-player': p.id }, h('b', {}, p.name), h('div.row', {}, h('span', {}, 'Games'), h('span', {}, `${p.games}: ${p.wins} won, ${p.draws} drawn, ${p.losses} lost`)), p.score != null && h('div.row', {}, h('span', {}, 'Score'), h('span', {}, p.score + '%')), p.accuracy != null && h('div.row', {}, h('span', {}, 'Accuracy in reviews'), h('span', {}, p.accuracy + '%')), p.id !== 'you' && !p.id.startsWith('engine') && h('div.row', {}, h('span', {}, 'Illegal tries'), h('span', {}, p.moves ? Math.round(100 * p.bad / p.moves) + '% of moves' : '-')), h('div.row', {}, h('span', {}, 'Played'), h('span', {}, Object.entries(p.variants).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([v, n]) => `${v} ${n}`).join(', ') || '-')))) : [h('p.empty', {}, 'No games yet.')])); })(); return el; },
};
function graph(evals) {
  const NS = 'http://www.w3.org/2000/svg', s = document.createElementNS(NS, 'svg'), n = evals.length, y = v => 45 - 43 * (2 / (1 + Math.exp(-0.00368208 * Math.max(-1500, Math.min(1500, v ?? 0)))) - 1), x = i => i * 340 / Math.max(1, n - 1);
  s.setAttribute('viewBox', '0 0 340 90'); s.setAttribute('style', 'width:100%;display:block;margin:8px 0'); s.setAttribute('id', 'eval-graph'); s.setAttribute('role', 'img'); s.setAttribute('aria-label', 'Evaluation, White above the line');
  const add = (t, a) => { const e = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a)) e.setAttribute(k, v); s.append(e); };
  add('line', { x1: 0, x2: 340, y1: 45, y2: 45, stroke: '#333' }); add('path', { d: evals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(''), fill: 'none', stroke: '#FFE01A', 'stroke-width': 2 });
  if (C.at != null) add('line', { x1: x(C.at), x2: x(C.at), y1: 0, y2: 90, stroke: '#8C8C8C' });
  s.addEventListener('click', e => { const b = s.getBoundingClientRect(); C.at = Math.round((e.clientX - b.left) / b.width * (n - 1)); fire('render'); });
  return s;
}
const start = guardErr(async () => {
  C.info ||= await get('chess'); const seat = (id, v) => h('select.field', { id, 'aria-label': id }, h('option', { value: 'you' }, S.user), ['easy', 'medium', 'strong'].map(l => h('option', { value: 'engine:' + l, 'data-engine': 1 }, 'Engine, ' + l)), S.models.map(m => h('option', { value: m.id }, m.name)));
  const w = seat('chess-white'), b = seat('chess-black'), find = h('input.field', { placeholder: 'Search 118 variants', 'aria-label': 'Search variants', id: 'variant-search' }), list = h('div.vlist', { role: 'listbox', id: 'variants' }), rule = h('p.t2', { style: 'font-size:14px;min-height:58px;margin-top:8px' }); let v = C.info.variants[0];
  const free = h('input', { type: 'checkbox', id: 'chess-free' }), think = h('input', { type: 'checkbox', id: 'chess-think' }); b.value = 'engine:medium';
  const pick = x => { v = x; rule.textContent = x.rules + (x.engine ? '' : ' The engine does not know this one: play a model.'); for (const o of document.querySelectorAll('[data-engine]')) o.disabled = !x.engine; for (const s of [w, b]) if (!x.engine && s.value.startsWith('engine:')) s.value = (S.models.find(m => m.id === 'ornith-9b') || S.models[0] || { id: 'you' }).id; draw(); };
  const draw = () => { const q = find.value.toLowerCase(); list.replaceChildren(...C.info.variants.filter(x => (x.title + x.id).toLowerCase().includes(q)).map(x => h('button.opt', { class: x === v ? 'on' : '', 'data-variant': x.id, onclick: () => pick(x) }, x.title))); };
  find.oninput = draw; find.onkeydown = e => { if (e.key !== 'Enter' || e.isComposing || !find.value.trim()) return; e.preventDefault(); e.stopPropagation(); const x = list.querySelector('.opt'); if (x) { x.click(); find.value = ''; draw(); list.querySelector('.on')?.scrollIntoView({ block: 'nearest' }); } }; const swap = h('button.btn.ghost', { onclick: () => { [w.value, b.value] = [b.value, w.value]; } }, 'Swap sides');
  dialog('New game', [h('label', {}, 'Variant'), find, list, rule, h('div', { style: 'display:grid;grid-template-columns:1fr 1fr;gap:12px' }, h('div', {}, h('label', {}, 'White'), w), h('div', {}, h('label', {}, 'Black'), b)), h('div', { style: 'margin-top:8px' }, swap), h('label', { class: 'ck' }, think, ' Models think longer before each move'), h('label', { class: 'ck' }, free, ' Model against model without a referee: impossible moves are played and marked')],
    [{ label: 'Start the game', run: async () => { const g = await post('chess', { do: 'new', variant: v.id, white: w.value, black: b.value, think: think.checked, free: free.checked }); C.flip = g.white !== 'you' && g.black === 'you'; C.tab = 'moves'; C.sel = null; show(g); } }]);
  pick(v);
});
function all() {
  const list = h('div'); guardErr(async () => { const l = await get('chess_games'); list.replaceChildren(...(l.length ? l.map(g => h('button.crow', { style: 'grid-template-columns:200px 1fr 130px 70px', 'data-game': g.id, onclick: () => open(g.id) }, h('b', {}, g.title), h('span', {}, g.names.join(' against ')), h('span', {}, g.status === 'active' ? 'in play' : `${g.result.replaceAll('1/2', '\u00bd')}, ${Math.ceil(g.plies / 2)} moves`), h('em', {}, when(g.created)))) : [h('p.empty', {}, 'No games yet. Start one with "New game".')])); })();
  return h('div.page', {}, h('div', { style: 'display:flex;align-items:center;margin-bottom:18px' }, h('h1.hl', {}, 'Chess'), h('span.spacer'), h('button.btn.primary', { id: 'new-game', onclick: start }, 'New game')), list);
}
pages.chess = () => {
  const g = C.game; if (!g) return all();
  return h('div.chess', {}, h('div', { style: 'padding:22px 30px;overflow:auto' }, h('div', { style: 'display:flex;align-items:center;gap:12px;margin-bottom:6px' }, h('h1.hl', { style: 'font-size:22px' }, g.title), h('span.t3', {}, `move ${Math.floor(g.moves.length / 2) + 1}`), h('span.spacer'), h('button.btn.ghost', { id: 'drop-game', onclick: drop }, 'Delete'), h('button.btn', { id: 'all-games', onclick: () => { C.game = null; fire('render'); } }, 'All games'), h('button.btn.primary', { id: 'new-game', onclick: start }, 'New game')), board(g)),
    h('aside.panel', {}, h('div.phead', { role: 'tablist' }, [['moves', 'Moves'], ['review', 'Review'], ['players', 'Players']].map(([k, t]) => h('button.ptab', { role: 'tab', 'aria-selected': C.tab === k, class: C.tab === k ? 'on' : '', style: 'padding:0 10px', 'data-ctab': k, onclick: () => { C.tab = k; fire('render'); } }, t))), h('div.pbody', { id: 'chess-side' }, C.tab === 'moves' ? tabs.moves(g) : own(h('div', { 'data-key': 'tab-' + C.tab }, tabs[C.tab](g)), [C.tab, g.id, g.review, g.live, C.at, g.moves.length]))));
};
on('chess', async d => { if (!C.game || C.game.id !== d.id || S.view !== 'chess') return; if (d.live && C.game.live && d.live.side === C.game.live.side && !d.live.review === !C.game.live.review && !d.live.error) { C.game.live = d.live; const e = document.querySelector(d.live.review ? '#review-wait' : '[data-thinking]'); if (e) e.textContent = d.live.phase; return; } const g = await get('chess_game', { id: d.id }).catch(() => null); if (g && C.game?.id === g.id && g.moves.length >= C.game.moves.length) { const n = C.game.moves.length; C.game = g; if (g.moves.length !== n) { C.at = null; C.sel = null; } fire('render'); } });
addEventListener('keydown', e => { if (S.view !== 'chess' || !C.game || /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName)) return; const n = C.game.fens.length - 1, k = C.at ?? n; if (e.key === 'ArrowLeft') C.at = Math.max(0, k - 1); else if (e.key === 'ArrowRight') C.at = k + 1 >= n ? null : k + 1; else return; e.preventDefault(); fire('render'); });
actions.chess = () => fire('view', 'chess');
export const openGame = open;
