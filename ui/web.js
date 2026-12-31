// The browser pane, the search message and the web search settings.
import { S, h, icon, get, post, on, fire, toast, guardErr, actions } from './core.js';
import { bodies, show } from './panes.js';
import { drawers } from './blocks.js';
import { settings } from './pages.js';
import { flow } from './thread.js';
import { own } from './smooth.js';

const B = { url: '', title: '', jpg: null, busy: false };
const paint = r => { Object.assign(B, r); const i = document.getElementById('bshot'), u = document.getElementById('burl'); if (i) { i.hidden = !B.jpg; if (B.jpg) i.src = 'data:image/jpeg;base64,' + B.jpg; } const e = document.getElementById('bempty'); if (e) e.hidden = !!B.jpg; if (u && document.activeElement !== u) u.value = B.url; };
const go = guardErr(async d => { B.busy = true; try { paint(await post('browser', d)); } finally { B.busy = false; } });
bodies.browser = () => {
  const u = h('input', { id: 'burl', value: B.url, 'aria-label': 'Web address', placeholder: 'Web address', onkeydown: e => { if (e.key === 'Enter') go({ do: 'open', url: u.value }); } });
  const img = h('img', { id: 'bshot', alt: B.title || 'The page', hidden: !B.jpg, tabIndex: 0, style: 'width:100%;display:block;border-radius:8px;outline-offset:2px', src: B.jpg ? 'data:image/jpeg;base64,' + B.jpg : '',
    onclick: e => { img.focus(); const b = img.getBoundingClientRect(); go({ do: 'click', x: (e.clientX - b.left) / b.width, y: (e.clientY - b.top) / b.height }); }, onwheel: e => { e.preventDefault(); if (!B.busy) go({ do: 'wheel', dy: e.deltaY }); },
    onkeydown: e => { if (e.ctrlKey || e.altKey) return; e.preventDefault(); go(e.key.length === 1 ? { do: 'text', text: e.key } : { do: 'key', key: e.key }); } });
  return own(h('div', { style: 'display:contents', 'data-key': 'browser' }, h('div.url', {}, h('button', { title: 'Back', 'aria-label': 'Back', onclick: () => go({ do: 'back' }) }, h('span', { style: 'display:grid;transform:rotate(180deg)' }, icon('right', 'sm'))), h('button', { title: 'Refresh the picture', 'aria-label': 'Refresh the picture', onclick: () => go({ do: 'shot' }) }, icon('refresh', 'sm')), u),
    h('div.pbody', { style: 'padding:10px 14px' }, h('p.empty', { id: 'bempty', hidden: !!B.jpg }, 'The AI\u2019s own browser. Watch it here, or type an address and click the page yourself.'), img)), 'browser');
};
on('browser', d => { Object.assign(B, d); if (S.view === 'chat' && !document.getElementById('bshot')) show('browser'); go({ do: 'shot' }); });
drawers.searchdown = b => h('div.ask.decide', { 'data-b': b.id, 'data-searchdown': 1 }, h('h4', {}, 'Web search is not reachable'), h('p', {}, b.text), h('div.acts', {}, h('button.btn.primary', { onclick: () => { S.switches.browser = true; post('settings', { switch: { browser: true } }); fire('say', `Use the built-in browser instead to find: ${b.query}`); } }, 'Use the browser'), h('button.btn', { onclick: () => fire('view', 'settings:search') }, 'Search settings')));
settings.search = { title: 'Web search', draw: () => {
  const i = h('input.field', { id: 'searxng', onkeydown: e => e.key === 'Enter' && i.nextSibling.click(), placeholder: 'http://my-server:8080', style: 'width:380px;min-width:0', 'aria-label': 'Address of your SearXNG' }), out = h('p.t2', { id: 'searxng-out', style: 'margin-top:10px' }); guardErr(async () => { const v = (await get('settings')).searxng || ''; if (!i.value) i.value = v; })();
  return [h('h1.hl', {}, 'Web search'), h('p.lead', {}, 'VOSA searches only through your own SearXNG. If it cannot be reached, VOSA says so.'), h('p.t2', { id: 'what-is-searxng' }, 'SearXNG is a free search program that you run yourself, on this PC or a server at home: ', h('button.link', { onclick: () => fire('link', 'https://docs.searxng.org') }, 'docs.searxng.org'), '. Without it, the built-in browser can still look things up.'), h('section.s', {}, h('h2.sh', {}, 'Address'), h('p', {}, 'Its settings.yml must allow json under search, formats.'), h('div', { style: 'display:flex;gap:8px' }, i, h('button.btn.primary', { id: 'searxng-save', onclick: guardErr(async () => { out.textContent = 'Checking'; const r = await post('searxng', { url: i.value }).catch(e => ({ error: e.message })); if (r.url != null) i.value = r.url; out.textContent = r.error || `Works: ${r.found} results for a test search.`; }) }, 'Save and test')), out)];
} };
actions.research = () => flow('research', 'Deep research', 'book');
