// Connectors: unlocking, locking and connecting the services.
import { S, h, icon, get, post, on, fire, toast, guardErr, dialog } from './core.js';
import { settings } from './pages.js';

const bytes = s => Uint8Array.from(atob(s.replaceAll('-', '+').replaceAll('_', '/')), c => c.charCodeAt(0)), text = b => btoa(String.fromCharCode(...new Uint8Array(b))).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
async function newPasskey() {
  const salt = crypto.getRandomValues(new Uint8Array(32)), c = await navigator.credentials.create({ publicKey: { rp: { id: 'localhost', name: 'VOSA' }, user: { id: crypto.getRandomValues(new Uint8Array(16)), name: 'VOSA', displayName: 'VOSA' }, challenge: crypto.getRandomValues(new Uint8Array(32)), pubKeyCredParams: [{ type: 'public-key', alg: -7 }, { type: 'public-key', alg: -257 }], authenticatorSelection: { userVerification: 'required', residentKey: 'preferred' }, extensions: { prf: { eval: { first: salt } } } } });
  let prf = c.getClientExtensionResults().prf?.results?.first; const id = text(c.rawId); if (!prf) prf = await ask(id, text(salt)); return { id, salt: text(salt), prf: text(prf) };
}
async function ask(id, salt) {
  const c = await navigator.credentials.get({ publicKey: { rpId: 'localhost', challenge: crypto.getRandomValues(new Uint8Array(32)), userVerification: 'required', allowCredentials: [{ type: 'public-key', id: bytes(id) }], extensions: { prf: { eval: { first: bytes(salt) } } } } });
  const r = c.getClientExtensionResults().prf?.results?.first; if (!r) throw new Error('This phone or browser gives no key with its passkey. Use the PIN or the password.'); return r;
}
const SERVICES = { google: ['Google', 'Gmail, Calendar, Drive, Docs'], discord: ['Discord', 'servers your bot is in'], spotify: ['Spotify', 'search, playlists, playback'], github: ['GitHub', 'repositories, issues, files'] };
const field = (id, label, type = 'password') => [h('label', {}, label), h('input.field', { id, type, autocomplete: 'off', 'aria-label': label })], val = id => document.getElementById(id).value;
let redraw = () => {};
const vault = async b => { const r = await post('vault', b); redraw(r); return r; };

export const unlock = async d => {
  d ||= await get('vault'); const box = h('div', { id: 'unlock' }), ways = { passkey: ['Phone', [h('p.t2', {}, 'Approve on your phone with fingerprint or face. Windows shows a QR code to scan. This needs the internet.')], async () => vault({ do: 'enter', kind: 'passkey', prf: text(await ask(d.passkey.id, d.passkey.salt)) })],
    pin: ['PIN and code', [field('v-pin', 'PIN'), field('v-code', 'Code from Google Authenticator', 'text')], () => vault({ do: 'enter', kind: 'pin', pin: val('v-pin'), code: val('v-code').trim() })], password: ['Password', [field('v-pass', 'Password, works offline')], () => vault({ do: 'enter', kind: 'password', password: val('v-pass') })] };
  const order = ['passkey', 'pin', 'password'].filter(k => d.doors.includes(k)); let k = navigator.onLine ? order[0] : order.includes('password') ? 'password' : order[0];
  const draw = () => box.replaceChildren(h('div.seg', { style: 'margin-bottom:12px' }, order.map(x => h('button', { class: x === k ? 'on' : '', 'data-door': x, onclick: () => { k = x; draw(); } }, ways[x][0]))), ...[ways[k][1]].flat(9)); draw();
  dialog('Unlock the connectors', box, [{ label: 'Unlock', run: async () => { await ways[k][2](); toast('Unlocked'); } }]);
};
const SETUP = {
  password: ['Password', 'works offline', () => dialog('Set a password', [h('p.t2', {}, 'At least 10 characters. If every way in is lost, the tokens cannot be recovered; you then connect the services again.'), field('n-pass', 'Password'), field('n-pass2', 'The same again')], [{ label: 'Save password', run: async () => { if (val('n-pass') !== val('n-pass2')) throw new Error('The two passwords differ.'); await vault({ do: 'add', kind: 'password', password: val('n-pass') }); } }])],
  pin: ['PIN and Google Authenticator', 'a short PIN plus the 6-digit code', async () => { const pin = field('n-pin', 'PIN, at least 6 digits'); dialog('Set a PIN', pin, [{ label: 'Next', run: async () => { const p = val('n-pin'), r = await post('vault', { do: 'add', kind: 'pin', pin: p }); setTimeout(() => dialog('Scan with Google Authenticator', [h('img', { src: r.qr, alt: 'QR code for Google Authenticator', style: 'display:block;margin:0 auto;border-radius:8px' }), h('p.t2', { style: 'margin-top:10px;font-size:13px' }, 'Or type this key: ', h('span.mono', { id: 'n-secret' }, r.secret)), field('n-code', 'The code it shows now', 'text')], [{ label: 'Save PIN', run: () => vault({ do: 'add', kind: 'pin', pin: p, secret: r.secret, code: val('n-code').trim() }) }])); } }]); }],
  passkey: ['Phone with fingerprint or face', 'a passkey; needs the internet and Bluetooth', () => dialog('Add your phone', h('p.t2', {}, 'Windows asks where to save the passkey. Choose your phone and scan the QR code.'), [{ label: 'Add phone', run: async () => vault({ do: 'add', kind: 'passkey', ...await newPasskey() }) }])],
};
const connect = s => {
  const forget = 'The token is stored encrypted on the SSD.';
  if (s === 'github' || s === 'discord') return dialog('Connect ' + SERVICES[s][0], [h('p.t2', {}, s === 'github' ? 'Make a fine-grained token on github.com under Settings, Developer settings, with access to the repositories you want. ' : 'Make a bot on discord.com/developers, add it to your server and copy its token. ', forget), field('c-token', 'Token')], [{ label: 'Connect', run: async () => redraw(await post('connect', { do: 'token', service: s, token: val('c-token') })) }]);
  dialog('Connect ' + SERVICES[s][0], [h('p.t2', {}, s === 'google' ? 'In the Google Cloud console make an OAuth client of the type Desktop app, then paste it here. ' : 'On developer.spotify.com make an app with this address allowed: ' + `http://127.0.0.1:${location.port}/oauth. `, 'The sign-in opens in your normal browser; VOSA never sees your password. ', forget), field('c-id', 'Client ID', 'text'), s === 'google' && field('c-secret', 'Client secret')], [{ label: 'Sign in', run: async () => { const r = await post('connect', { do: 'login', service: s, client: val('c-id'), secret: s === 'google' ? val('c-secret') : '' }); S.lastOpen = r.open; window.chrome?.webview?.postMessage('open ' + r.open); toast('Finish the sign-in in your browser'); } }]);
};
settings.connectors = { title: 'Connectors', draw: () => {
  const box = h('div', { id: 'connectors' }); redraw = d => { S.locked = !d.open; box.replaceChildren(
    h('section.s', {}, h('h2.sh', {}, 'Lock'), h('p', {}, 'Login tokens are encrypted on the SSD. VOSA starts locked.'), d.exists ? h('div.block', { id: 'lockstate', 'data-open': d.open }, icon('lock', 'sm'), d.open ? 'Unlocked until VOSA closes' : 'Locked', d.wait ? h('small.t3', {}, `next try in ${d.wait} s`) : null, h('span.st', {}, d.open ? h('button.btn', { id: 'lock', onclick: () => vault({ do: 'lock' }) }, 'Lock now') : h('button.btn.primary', { id: 'unlock-open', onclick: guardErr(() => unlock(d)) }, 'Unlock'))) : h('p.empty', {}, 'Set up a way in first. Start with the password, because it also works offline.'),
      Object.entries(SETUP).map(([k, [n, a, run]]) => h('div.block', { 'data-setup': k }, h('div', {}, n, h('small', { style: 'display:block;color:var(--text-3)' }, a)), h('span.st', { style: 'display:flex;gap:8px;align-items:center' }, d.doors.includes(k) && 'set up', (d.open || !d.exists) && h('button.btn', { onclick: run }, d.doors.includes(k) ? 'Change' : 'Set up'))))),
    h('section.s', {}, h('h2.sh', {}, 'Services'), h('p', {}, 'Reading follows the permission mode. Sending, posting and changing always asks. Teams and school systems have no connector: VOSA looks at them in the browser or on the screen.'), Object.entries(SERVICES).map(([k, [n, a]]) => h('div.block', { 'data-service': k }, h('div', {}, n, h('small', { style: 'display:block;color:var(--text-3)' }, a)), h('span.st', { style: 'display:flex;gap:8px;align-items:center' }, d.services.includes(k) ? ['connected', h('button.btn.danger', { onclick: guardErr(async () => redraw(await post('connect', { do: 'forget', service: k }))) }, 'Disconnect')] : h('button.btn', { disabled: !d.open, onclick: () => connect(k) }, 'Connect')))))); };
  guardErr(async () => redraw(await get('vault')))(); return [h('h1.hl', {}, 'Connectors'), h('p.lead', {}, 'Google, Discord, Spotify and GitHub.'), box];
} };
on('vault', d => { S.locked = !d.open; if (S.view === 'settings:connectors') redraw(d); fire('status'); });
