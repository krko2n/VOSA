// Formulas as the models write them (LaTeX) become MathML, which the window draws by itself. A small reader: what it does not know stays readable as text.
const NS = 'http://www.w3.org/1998/Math/MathML';
const m = (tag, props, ...kids) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(props || {})) e.setAttribute(k, v); e.append(...kids.flat(9)); return e; };
const row = l => l.length === 1 ? l[0] : m('mrow', null, l);
const list = s => Object.fromEntries(s.trim().split(/\s+/).map((x, i, a) => i % 2 ? null : [x, a[i + 1]]).filter(Boolean));
const LETTER = list('alpha α beta β gamma γ delta δ epsilon ϵ varepsilon ε zeta ζ eta η theta θ vartheta ϑ iota ι kappa κ lambda λ mu μ nu ν xi ξ pi π rho ρ varrho ϱ sigma σ varsigma ς tau τ upsilon υ phi ϕ varphi φ chi χ psi ψ omega ω Gamma Γ Delta Δ Theta Θ Lambda Λ Xi Ξ Pi Π Sigma Σ Upsilon Υ Phi Φ Psi Ψ Omega Ω infty ∞ partial ∂ nabla ∇ hbar ℏ ell ℓ emptyset ∅ varnothing ∅ Re ℜ Im ℑ aleph ℵ degree ° dots … ldots … cdots ⋯ vdots ⋮ ddots ⋱ angle ∠ triangle △ prime ′ square □ checkmark \u2713');
const SIGN = list('times × cdot ⋅ div ÷ pm ± mp ∓ ast ∗ star ⋆ circ ∘ bullet • oplus ⊕ otimes ⊗ leq ≤ le ≤ geq ≥ ge ≥ neq ≠ ne ≠ approx ≈ equiv ≡ sim ∼ simeq ≃ cong ≅ propto ∝ ll ≪ gg ≫ in ∈ notin ∉ ni ∋ subset ⊂ subseteq ⊆ supset ⊃ supseteq ⊇ cup ∪ cap ∩ setminus ∖ land ∧ wedge ∧ lor ∨ vee ∨ lnot ¬ neg ¬ forall ∀ exists ∃ to → rightarrow → leftarrow ← leftrightarrow ↔ Rightarrow ⇒ Leftarrow ⇐ Leftrightarrow ⇔ implies ⟹ iff ⟺ longrightarrow ⟶ mapsto ↦ uparrow ↑ downarrow ↓ rightleftharpoons ⇌ perp ⊥ parallel ∥ mid ∣ colon : langle ⟨ rangle ⟩ lfloor ⌊ rfloor ⌋ lceil ⌈ rceil ⌉ lvert | rvert | lVert ‖ rVert ‖ vert | Vert ‖ | ‖ { { } } therefore ∴ because ∵');
const BIG = list('sum ∑ prod ∏ int ∫ iint ∬ iiint ∭ oint ∮ bigcup ⋃ bigcap ⋂');
const NAME = new Set('sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp lim max min sup inf det dim ker gcd deg arg mod Pr'.split(' ')), UNDER = new Set(['lim', 'max', 'min', 'sup', 'inf', 'sum', 'prod', 'bigcup', 'bigcap']);
const SPACE = { ',': .17, ':': .22, ';': .28, ' ': .25, '!': 0, quad: 1, qquad: 2 }, OVER = { hat: '^', widehat: '^', bar: '¯', overline: '¯', vec: '→', overrightarrow: '→', dot: '˙', ddot: '¨', tilde: '~', widetilde: '~' };
const PAIR = { pmatrix: '()', bmatrix: '[]', vmatrix: '||', Vmatrix: '‖‖', Bmatrix: '{}', cases: '{' };
const BB = { R: 'ℝ', N: 'ℕ', Z: 'ℤ', Q: 'ℚ', C: 'ℂ', P: 'ℙ', E: '𝔼' };

/** The MathML of one formula. */
export function tex(src, display) {
  const t = src.match(/\\[A-Za-z]+|\\[^]|\d+(?:[.,]\d+)*|\s+|[^]/g) || []; let i = 0, deep = 0;
  const skip = () => { while (i < t.length && !t[i].trim()) i++; }, raw = () => { skip(); if (t[i] !== '{') return t[i++] || ''; let s = '', n = 1; i++; while (i < t.length) { if (t[i] === '{') n++; if (t[i] === '}' && !--n) { i++; break; } s += t[i++]; } return s; };
  const arg = () => { skip(); return i >= t.length ? m('mrow') : t[i] === '{' ? (i++, row(many(x => x === '}'))) : atom(); };
  const many = end => {  // the parts up to the end mark, which is taken too
    const out = []; if (++deep > 60) { const s = t.slice(i).join(''); i = t.length; deep--; return [m('mtext', null, s)]; }
    for (skip(); i < t.length; skip()) { if (end(t[i])) { i++; break; } out.push(scripts(atom())); }
    deep--; return out;
  };
  const scripts = base => {
    let sub, sup;
    for (skip(); t[i] === '_' || t[i] === '^' || t[i] === "'"; skip()) { const k = t[i++]; if (k === '_') sub = arg(); else if (k === '^') sup = sup ? row([sup, arg()]) : arg(); else { const p = m('mo', null, '′'); sup = sup ? row([sup, p]) : p; } }
    if (!sub && !sup) return base; const k = base._under && display ? ['munder', 'mover', 'munderover'] : ['msub', 'msup', 'msubsup'];
    return sub && sup ? m(k[2], null, base, sub, sup) : sub ? m(k[0], null, base, sub) : m(k[1], null, base, sup);
  };
  const fence = x => { const s = x?.startsWith('\\') ? SIGN[x.slice(1)] || x.slice(1) : x || ''; return s === '.' ? null : m('mo', { stretchy: 'true' }, s); };
  const table = env => {
    if (env === 'array') raw(); const rows = [[]]; let cell = []; const shut = () => { rows.at(-1).push(cell); cell = []; };
    for (skip(); i < t.length; skip()) { const x = t[i]; if (x === '\\end') { i++; raw(); break; } if (x === '&') { i++; shut(); } else if (x === '\\\\') { i++; shut(); rows.push([]); } else if (x === '\\hline') i++; else cell.push(scripts(atom())); }
    if (cell.length || rows.at(-1).length) shut(); const align = /align|split|gather/.test(env), left = align || env === 'cases', p = PAIR[env] || '';
    const g = m('mtable', align ? { displaystyle: 'true' } : null, rows.filter(r => r.length).map(r => m('mtr', null, r.map((c, k) => m('mtd', left ? { style: `padding:.3ex 0;text-align:${align && !(k % 2) ? 'right' : 'left'};padding-left:${align && k % 2 ? 0 : '.4em'};` } : { style: 'padding:.3ex .4em' }, c)))));
    return p ? m('mrow', null, m('mo', { stretchy: 'true' }, p[0]), g, p[1] ? m('mo', { stretchy: 'true' }, p[1]) : []) : g;
  };
  const atom = () => {
    const x = t[i++];
    if (x === '{') return row(many(y => y === '}'));
    if (/^\d/.test(x)) return m('mn', null, x);
    if (/^\p{L}$/u.test(x)) return m('mi', null, x);
    if (x[0] !== '\\' || x.length < 2) return m('mo', '()[]|'.includes(x) ? { stretchy: 'false' } : null, x === '-' ? '−' : x === '*' ? '∗' : x);
    const c = x.slice(1);
    if (Object.hasOwn(LETTER, c)) return m('mi', null, LETTER[c]);
    if (Object.hasOwn(BIG, c)) { const e = m('mo', { largeop: 'true' }, BIG[c]); e._under = UNDER.has(c); return e; }
    if (Object.hasOwn(SIGN, c)) return m('mo', { stretchy: 'false' }, SIGN[c]);
    if (NAME.has(c)) { const e = m('mi', null, c); e._under = UNDER.has(c); return m2(e); }
    if (Object.hasOwn(SPACE, c)) return m('mspace', { width: SPACE[c] + 'em' });
    if (/^[dtc]?frac$/.test(c)) { const a = arg(); return m('mfrac', c === 'dfrac' ? { displaystyle: 'true' } : null, a, arg()); }
    if (/^[dt]?binom$/.test(c)) { const a = arg(); return m('mrow', null, m('mo', null, '('), m('mfrac', { linethickness: '0' }, a, arg()), m('mo', null, ')')); }
    if (c === 'sqrt') { skip(); if (t[i] !== '[') return m('msqrt', null, arg()); i++; const n = row(many(y => y === ']')); return m('mroot', null, arg(), n); }
    if (Object.hasOwn(OVER, c)) return m('mover', { accent: 'true' }, arg(), m('mo', { stretchy: String(/over|wide/.test(c)) }, OVER[c]));
    if (c === 'underline') return m('munder', null, arg(), m('mo', { stretchy: 'true' }, '_'));
    if (c === 'mathbb') { const s = raw(); return m('mi', null, BB[s] || s); }
    if (/^(text(bf|it|rm|sf|tt)?|mbox|mathrm|operatorname|mathsf|mathtt)$/.test(c)) return m('mtext', c === 'textbf' ? { style: 'font-weight:600' } : null, raw().replace(/^ | $/g, '\u00a0'));
    if (/^(mathbf|boldsymbol|bm)$/.test(c)) return m('mrow', { style: 'font-weight:700' }, arg());
    if (/^(mathcal|mathscr|mathfrak|mathit|mathnormal|displaystyle|textstyle|limits|nolimits|big|Big|bigg|Bigg|bigl|bigr|Bigl|Bigr)$/.test(c)) return m('mrow');
    if (c === 'boxed') return m('mrow', { style: 'border:1px solid currentColor;padding:.2em .4em' }, arg());
    if (c === 'left') { skip(); const a = fence(t[i++]), body = many(y => y === '\\right'); skip(); const b = fence(t[i++]); return m('mrow', null, a || [], body, b || []); }
    if (c === 'begin') return table(raw().replace('*', ''));
    if (c === 'tag') return m('mtext', null, `\u2003(${raw()})`);
    if (c === '\\') return m('mspace', { linebreak: 'newline' });
    return m('mtext', null, /^[A-Za-z]/.test(c) ? '\\' + c : c);
  };
  const m2 = e => { e.setAttribute('mathvariant', 'normal'); return e; };
  return m('math', display ? { display: 'block' } : null, m('mrow', null, many(() => false)));
}
