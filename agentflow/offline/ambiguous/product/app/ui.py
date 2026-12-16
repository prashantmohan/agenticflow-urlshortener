"""The single-page web app for business customers (OR-218, OR-219).

One self-contained HTML page: no external fonts, scripts or images, so the nonce-based content
security policy can forbid everything else. Stored values reach the page only as text nodes.
"""

from __future__ import annotations

STYLE = r"""
:root{--bg:#f3f5f8;--surf:#fff;--surf2:#f8fafc;--ink:#0e1a2b;--mute:#5a6a7e;--line:#dde4ec;
--brand:#0b7a6e;--brand-ink:#fff;--brand-soft:#dff3ef;--warn:#b45309;--warn-soft:#fdf0dc;
--bad:#b42318;--bad-soft:#fde8e6;--ok:#157a3d;--shadow:0 1px 2px rgba(14,26,43,.06),0 6px 18px rgba(14,26,43,.05);
--r-owner:#0b7a6e;--r-admin:#4a4fc4;--r-editor:#a35a00;--r-viewer:#5a6a7e;--chart:#0b7a6e;--chart-soft:rgba(11,122,110,.14);
--font:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0a121c;--surf:#111c2a;--surf2:#152233;--ink:#e8eef6;--mute:#93a3b8;--line:#223249;--brand:#2dd4bf;--brand-ink:#04211d;--brand-soft:#0f3a37;--warn:#f0a14d;--warn-soft:#3a2a12;--bad:#ff8f84;--bad-soft:#3d1a17;--ok:#5fd68a;--shadow:0 1px 2px rgba(0,0,0,.4);--r-owner:#2dd4bf;--r-admin:#9aa0ff;--r-editor:#f0a14d;--r-viewer:#93a3b8;--chart:#2dd4bf;--chart-soft:rgba(45,212,191,.16);color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0a121c;--surf:#111c2a;--surf2:#152233;--ink:#e8eef6;--mute:#93a3b8;--line:#223249;--brand:#2dd4bf;--brand-ink:#04211d;--brand-soft:#0f3a37;--warn:#f0a14d;--warn-soft:#3a2a12;--bad:#ff8f84;--bad-soft:#3d1a17;--ok:#5fd68a;--shadow:0 1px 2px rgba(0,0,0,.4);--r-owner:#2dd4bf;--r-admin:#9aa0ff;--r-editor:#f0a14d;--r-viewer:#93a3b8;--chart:#2dd4bf;--chart-soft:rgba(45,212,191,.16);color-scheme:dark}
*{box-sizing:border-box}
html,body{margin:0}
body{background:var(--bg);color:var(--ink);font:15px/1.5 var(--font);-webkit-font-smoothing:antialiased}
button,input,select{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
h1,h2,h3{margin:0;line-height:1.2;letter-spacing:-.01em}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.mono{font-family:var(--mono);font-size:.9em}
.mute{color:var(--mute)}
/* shell */
.app{display:grid;grid-template-columns:240px 1fr;min-height:100vh}
.side{background:var(--surf);border-right:1px solid var(--line);padding:18px 14px;display:flex;flex-direction:column;gap:18px;position:sticky;top:0;height:100vh}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:1.05rem;padding:4px 8px}
.brand svg{width:28px;height:28px}
.ws{padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surf2)}
.ws small{display:block;color:var(--mute);font-size:.72rem;text-transform:uppercase;letter-spacing:.08em}
.ws b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
nav{display:flex;flex-direction:column;gap:2px}
.nav{display:flex;align-items:center;gap:10px;padding:9px 10px;border-radius:9px;color:var(--mute);text-decoration:none;font-weight:550;border:0;background:none;text-align:left;cursor:pointer;width:100%}
.nav svg{width:18px;height:18px;flex:none}
.nav:hover{background:var(--surf2);color:var(--ink)}
.nav[aria-current="page"]{background:var(--brand-soft);color:var(--brand)}
.side .grow{flex:1}
.me{display:flex;gap:10px;align-items:center;padding:8px;border-radius:10px}
.avatar{width:34px;height:34px;border-radius:50%;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center;font-weight:700;flex:none}
.me .who{min-width:0;flex:1}.me .who b,.me .who span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.me .who span{font-size:.8rem;color:var(--mute)}
main{padding:26px clamp(16px,3vw,40px) 60px;min-width:0}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:20px}
.top h1{font-size:1.55rem}
.actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
/* controls */
.btn{display:inline-flex;align-items:center;gap:7px;padding:8px 14px;border-radius:9px;border:1px solid var(--line);background:var(--surf);cursor:pointer;font-weight:600;white-space:nowrap}
.btn:hover{background:var(--surf2)}
.btn.primary{background:var(--brand);border-color:var(--brand);color:var(--brand-ink)}
.btn.primary:hover{filter:brightness(1.06)}
.btn.danger{color:var(--bad);border-color:var(--bad-soft)}
.btn.sm{padding:4px 10px;font-size:.85rem}
.btn[disabled]{opacity:.5;cursor:not-allowed}
.btn svg{width:16px;height:16px}
.field{display:flex;flex-direction:column;gap:5px;margin-bottom:14px}
.field label{font-weight:600;font-size:.88rem}
.field .hint{font-size:.8rem;color:var(--mute);min-height:1.2em}
.field .hint.ok{color:var(--ok)}.field .hint.bad{color:var(--bad)}
input[type=text],input[type=email],input[type=password],input[type=search],select{width:100%;padding:9px 11px;border-radius:9px;border:1px solid var(--line);background:var(--surf);min-height:40px}
input:focus,select:focus{border-color:var(--brand)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
/* cards */
.card{background:var(--surf);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:18px}
.card h2{font-size:1rem;margin-bottom:12px}
.grid{display:grid;gap:16px}
.kpis{grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin-bottom:16px}
.kpi small{color:var(--mute);font-weight:600;font-size:.78rem;text-transform:uppercase;letter-spacing:.06em}
.kpi b{display:block;font-size:2rem;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin-top:2px}
.two{grid-template-columns:minmax(0,2fr) minmax(0,1fr)}
.three{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}
.chart svg{width:100%;height:auto;display:block}
.chart .ax{fill:var(--mute);font-size:11px}
.bars{display:flex;flex-direction:column;gap:9px}
.bar{display:grid;grid-template-columns:minmax(70px,120px) 1fr auto;gap:10px;align-items:center;font-size:.9rem}
.bar .t{height:8px;border-radius:99px;background:var(--surf2);overflow:hidden}
.bar .t i{display:block;height:100%;background:var(--chart);border-radius:99px}
.bar span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar b{font-variant-numeric:tabular-nums}
/* tables */
.tw{overflow-x:auto}
table.tbl{width:100%;border-collapse:collapse}
.tbl th{font-size:.72rem;text-transform:uppercase;letter-spacing:.07em;color:var(--mute);text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
.tbl td{padding:12px 10px;border-bottom:1px solid var(--line);vertical-align:middle}
.tbl tr:last-child td{border-bottom:0}
.tbl tr.click{cursor:pointer}.tbl tr.click:hover td{background:var(--surf2)}
.cell-main{display:flex;flex-direction:column;min-width:0;max-width:340px}
.cell-main b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cell-main span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute);font-size:.85rem}
.num{font-variant-numeric:tabular-nums;text-align:right}
.chip{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:99px;font-size:.78rem;font-weight:650;background:var(--surf2);border:1px solid var(--line);color:var(--mute)}
.chip.on{background:var(--brand-soft);border-color:transparent;color:var(--brand)}
.chip.off{background:var(--bad-soft);border-color:transparent;color:var(--bad)}
.chip.exp{background:var(--warn-soft);border-color:transparent;color:var(--warn)}
.role{display:inline-block;padding:2px 9px;border-radius:99px;font-size:.78rem;font-weight:700;border:1px solid currentColor;text-transform:capitalize}
.role.owner{color:var(--r-owner)}.role.admin{color:var(--r-admin)}.role.editor{color:var(--r-editor)}.role.viewer{color:var(--r-viewer)}
.toolbar{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap}
.toolbar input{max-width:320px}
.empty{text-align:center;padding:44px 16px;color:var(--mute)}
.empty b{display:block;color:var(--ink);font-size:1.05rem;margin-bottom:4px}
.matrix td,.matrix th{text-align:center}.matrix td:first-child,.matrix th:first-child{text-align:left}
.matrix .me-col{background:var(--brand-soft)}
.yes{color:var(--ok);font-weight:800}.no{color:var(--mute)}
.callout{border:1px solid var(--warn);background:var(--warn-soft);border-radius:12px;padding:12px 14px;margin:0 0 14px}
.callout .mono{background:var(--surf);padding:2px 7px;border-radius:6px;border:1px solid var(--line)}
.ev{display:grid;grid-template-columns:150px 1fr;gap:12px;padding:10px 0;border-bottom:1px solid var(--line)}
.ev:last-child{border-bottom:0}
/* overlays */
.scrim{position:fixed;inset:0;background:rgba(5,12,22,.5);display:flex;justify-content:center;align-items:flex-start;padding:7vh 16px;z-index:30;overflow-y:auto}
.dlg{background:var(--surf);border-radius:16px;width:min(520px,100%);padding:22px;box-shadow:0 20px 60px rgba(0,0,0,.35);border:1px solid var(--line)}
.dlg h2{font-size:1.2rem;margin-bottom:14px}
.dlg .foot{display:flex;justify-content:flex-end;gap:8px;margin-top:6px}
.drawer{align-self:stretch;margin-left:auto;margin-right:0;width:min(520px,100%);border-radius:16px 0 0 16px;max-height:none;min-height:100%}
.scrim.right{padding:0;justify-content:flex-end}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--ink);color:var(--bg);padding:10px 16px;border-radius:10px;font-weight:600;z-index:50;max-width:90vw;box-shadow:var(--shadow)}
.toast.err{background:var(--bad);color:#fff}
.copy{border:0;background:none;color:var(--brand);cursor:pointer;font-weight:650;padding:0 4px}
/* auth */
.auth{min-height:100vh;display:grid;grid-template-columns:1.05fr 1fr}
.hero{background:linear-gradient(155deg,#08323a,#0b5a5a 55%,#0b7a6e);color:#e8fffb;padding:clamp(28px,6vw,72px);display:flex;flex-direction:column;justify-content:space-between;gap:30px}
.hero h1{font-size:clamp(1.9rem,3.6vw,2.9rem);max-width:15ch}
.hero p{max-width:42ch;color:#bfeee6}
.hero ul{list-style:none;padding:0;margin:0;display:grid;gap:12px}
.hero li{display:flex;gap:10px;align-items:flex-start}
.hero li i{flex:none;width:22px;height:22px;border-radius:7px;background:rgba(255,255,255,.14);display:grid;place-items:center;font-style:normal;font-weight:800}
.pane{display:grid;place-items:center;padding:28px 18px}
.formcard{width:min(420px,100%)}
.tabs{display:flex;gap:4px;background:var(--surf2);padding:4px;border-radius:11px;border:1px solid var(--line);margin-bottom:20px}
.tabs button{flex:1;border:0;background:none;padding:8px;border-radius:8px;font-weight:650;color:var(--mute);cursor:pointer}
.tabs button[aria-selected="true"]{background:var(--surf);color:var(--ink);box-shadow:var(--shadow)}
.err{color:var(--bad);min-height:1.4em;font-size:.9rem;margin:2px 0 10px}
@media (max-width:860px){.auth{grid-template-columns:1fr}.hero{padding:26px 22px}.hero ul{display:none}.two{grid-template-columns:1fr}}
@media (max-width:760px){
.app{grid-template-columns:1fr}
.side{position:fixed;inset:auto 0 0 0;height:auto;flex-direction:row;padding:6px 8px calc(6px + env(safe-area-inset-bottom,0px));border-right:0;border-top:1px solid var(--line);z-index:20;gap:0;justify-content:space-around}
.side .brand,.side .ws,.side .grow,.side .me{display:none}
nav{flex-direction:row;width:100%;justify-content:space-around}
.nav{flex-direction:column;gap:2px;font-size:.7rem;padding:6px 4px;width:auto;align-items:center}
main{padding-bottom:96px}
.row2{grid-template-columns:1fr}
.bar{grid-template-columns:minmax(60px,90px) 1fr auto}
.ev{grid-template-columns:1fr}
.drawer{border-radius:16px 16px 0 0;margin-top:8vh}.scrim.right{align-items:flex-end}
}
@media (prefers-reduced-motion:no-preference){.dlg,.toast{animation:pop .16s ease-out}@keyframes pop{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}.toast{animation-name:popt}@keyframes popt{from{opacity:0;transform:translate(-50%,6px)}to{opacity:1;transform:translate(-50%,0)}}}
"""  # noqa: E501

SCRIPT = r"""
'use strict';
const root = document.getElementById('root');
const state = {me: null, page: 'overview', links: [], q: ''};
const NS = 'http://www.w3.org/2000/svg';

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v === true) e.setAttribute(k, '');
    else if (v !== false && v != null) e.setAttribute(k, String(v));
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    e.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return e;
}
function s(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
  for (const c of kids.flat()) if (c != null) e.append(c.nodeType ? c : document.createTextNode(String(c)));
  return e;
}
const ICON = {
  overview: 'M3 13h4v8H3zM10 3h4v18h-4zM17 9h4v12h-4z',
  links: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3A4 4 0 0 0 11 18.7l1-1',
  team: 'M16 11a4 4 0 1 0-8 0 4 4 0 0 0 8 0zM4 21c0-4 3.6-6 8-6s8 2 8 6',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  plus: 'M12 5v14M5 12h14', copy: 'M9 9h10v10H9zM5 15V5h10', moon: 'M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z',
  out: 'M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10'
};
function icon(name) {
  return s('svg', {viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2,
    'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true'}, s('path', {d: ICON[name]}));
}

async function api(method, path, body) {
  const res = await fetch('/api/v1' + path, {
    method, credentials: 'same-origin',
    headers: {'X-Portal': '1', 'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) {
    const err = new Error(data.error || 'Something went wrong');
    err.status = res.status;
    throw err;
  }
  return data;
}

function toast(msg, bad) {
  const old = document.querySelector('.toast'); if (old) old.remove();
  const t = h('div', {class: 'toast' + (bad ? ' err' : ''), role: 'status'}, msg);
  document.body.append(t); setTimeout(() => t.remove(), 3200);
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast('Copied'); }
  catch (e) {
    const i = h('input', {value: text}); document.body.append(i); i.select();
    try { document.execCommand('copy'); toast('Copied'); } catch (e2) { toast('Press Ctrl+C to copy', true); }
    i.remove();
  }
}
const fmtDate = ts => ts ? new Intl.DateTimeFormat(undefined, {dateStyle: 'medium'}).format(new Date(ts * 1000)) : '';
const fmtTime = ts => new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'}).format(new Date(ts * 1000));
const num = n => new Intl.NumberFormat().format(n || 0);
const can = a => !!(state.me && state.me.can[a]);
const roleChip = r => h('span', {class: 'role ' + r}, r);

/* theme */
function applyTheme(t) {
  if (t) document.documentElement.setAttribute('data-theme', t); else document.documentElement.removeAttribute('data-theme');
}
function toggleTheme() {
  const dark = document.documentElement.getAttribute('data-theme') === 'dark' ||
    (!document.documentElement.getAttribute('data-theme') && matchMedia('(prefers-color-scheme: dark)').matches);
  const next = dark ? 'light' : 'dark'; applyTheme(next);
  try { localStorage.setItem('theme', next); } catch (e) { /* private mode */ }
}
try { const saved = localStorage.getItem('theme'); if (saved === 'dark' || saved === 'light') applyTheme(saved); } catch (e) { /* ignore */ }

/* auth */
function brandMark() {
  return s('svg', {viewBox: '0 0 32 32'}, s('rect', {x: 1, y: 1, width: 30, height: 30, rx: 9, fill: 'var(--brand)'}),
    s('path', {d: 'M12 20l8-8M13.5 11.5l1.2-1.2a3.4 3.4 0 0 1 4.8 4.8l-1.2 1.2M18.5 20.5l-1.2 1.2a3.4 3.4 0 0 1-4.8-4.8l1.2-1.2',
      fill: 'none', stroke: 'var(--brand-ink)', 'stroke-width': 2.2, 'stroke-linecap': 'round'}));
}
function authView(mode) {
  mode = mode || 'login';
  const err = h('div', {class: 'err', role: 'alert'});
  const f = {};
  const field = (id, label, type, ph, auto) => {
    f[id] = h('input', {id: 'f-' + id, type, placeholder: ph || '', autocomplete: auto || 'off', required: true});
    return h('div', {class: 'field'}, h('label', {for: 'f-' + id}, label), f[id]);
  };
  const signup = mode === 'signup';
  const form = h('form', {novalidate: true, onsubmit: async ev => {
    ev.preventDefault(); err.textContent = '';
    const body = {email: f.email.value, password: f.password.value};
    if (signup) { body.name = f.name.value; body.workspace = f.workspace.value; }
    try {
      state.me = await api('POST', signup ? '/auth/signup' : '/auth/login', body);
      location.hash = 'overview'; boot();
    } catch (e) { err.textContent = e.message; }
  }},
    signup ? field('name', 'Your name', 'text', 'Ada Lovelace', 'name') : null,
    signup ? field('workspace', 'Workspace name', 'text', 'Acme Marketing', 'organization') : null,
    field('email', 'Work email', 'email', 'you@company.com', 'email'),
    field('password', 'Password', 'password', signup ? '10 or more characters' : '', signup ? 'new-password' : 'current-password'),
    err,
    h('button', {class: 'btn primary', type: 'submit', style: false}, signup ? 'Create workspace' : 'Sign in'));
  form.lastChild.classList.add('block');
  const tab = (m, label) => h('button', {type: 'button', role: 'tab', 'aria-selected': String(mode === m), onclick: () => root.replaceChildren(authView(m))}, label);
  return h('div', {class: 'auth'},
    h('section', {class: 'hero'},
      h('div', {class: 'brand'}, brandMark(), 'Shortline'),
      h('div', null, h('h1', null, 'Short links your whole team can trust.'),
        h('p', null, 'Create branded links, see who clicks, and decide who on your team can change what.')),
      h('ul', null,
        h('li', null, h('i', null, '1'), 'Roles for owners, admins, editors and viewers'),
        h('li', null, h('i', null, '2'), 'Per-link analytics without storing visitor IPs'),
        h('li', null, h('i', null, '3'), 'An activity log of every team and link change'))),
    h('section', {class: 'pane'}, h('div', {class: 'formcard'},
      h('h2', {class: 'sr'}, 'Account'),
      h('div', {class: 'tabs', role: 'tablist'}, tab('login', 'Sign in'), tab('signup', 'Create workspace')),
      form)));
}

/* shell */
const PAGES = [['overview', 'Overview'], ['links', 'Links'], ['team', 'Team'], ['activity', 'Activity']];
function shell() {
  const me = state.me;
  const nav = h('nav', {'aria-label': 'Main'}, PAGES.filter(p => p[0] !== 'activity' || can('view_activity')).map(([id, label]) =>
    h('button', {class: 'nav', 'aria-current': state.page === id ? 'page' : null, onclick: () => { location.hash = id; }}, icon(id), label)));
  const side = h('aside', {class: 'side'},
    h('div', {class: 'brand'}, brandMark(), 'Shortline'),
    h('div', {class: 'ws'}, h('small', null, 'Workspace'), h('b', null, me.workspace)),
    nav, h('div', {class: 'grow'}),
    h('div', {class: 'me'}, h('div', {class: 'avatar'}, (me.user.name || '?').trim().charAt(0).toUpperCase()),
      h('div', {class: 'who'}, h('b', null, me.user.name), h('span', null, me.user.email)), roleChip(me.role)),
    h('button', {class: 'nav', onclick: toggleTheme}, icon('moon'), 'Theme'),
    h('button', {class: 'nav', onclick: async () => { try { await api('POST', '/auth/logout', {}); } catch (e) { /* already out */ } state.me = null; boot(); }}, icon('out'), 'Sign out'));
  return h('div', {class: 'app'}, side, h('main', {id: 'main'}));
}
function page(title, actions, ...body) {
  return h('div', null, h('div', {class: 'top'}, h('h1', null, title), h('div', {class: 'actions'}, actions)), body);
}
function emptyState(title, text, action) {
  return h('div', {class: 'empty'}, h('b', null, title), h('div', null, text), action ? h('div', {style: false, class: 'mt'}, action) : null);
}

/* overview */
function areaChart(days) {
  const W = 640, H = 210, L = 34, B = 26, T = 10, R = 8;
  const max = Math.max(4, ...days.map(d => d.clicks));
  const step = Math.ceil(max / 4), top = step * 4;
  const x = i => L + (i * (W - L - R)) / (days.length - 1);
  const y = v => T + (H - T - B) * (1 - v / top);
  const svg = s('svg', {viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Clicks per day for the last 14 days'});
  for (let i = 0; i <= 4; i++) {
    const v = step * i;
    svg.append(s('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: 'var(--line)', 'stroke-width': 1}),
      s('text', {x: L - 6, y: y(v) + 4, 'text-anchor': 'end', class: 'ax'}, v));
  }
  const pts = days.map((d, i) => [x(i), y(d.clicks)]);
  svg.append(s('path', {d: 'M' + pts.map(p => p.join(',')).join('L') + `L${x(days.length - 1)},${y(0)}L${x(0)},${y(0)}Z`, fill: 'var(--chart-soft)'}),
    s('path', {d: 'M' + pts.map(p => p.join(',')).join('L'), fill: 'none', stroke: 'var(--chart)', 'stroke-width': 2.4, 'stroke-linejoin': 'round'}));
  const last = pts[pts.length - 1];
  svg.append(s('circle', {cx: last[0], cy: last[1], r: 4, fill: 'var(--chart)'}));
  [0, 6, 13].forEach(i => svg.append(s('text', {x: x(i), y: H - 6, 'text-anchor': i === 0 ? 'start' : i === 13 ? 'end' : 'middle', class: 'ax'}, days[i].day.slice(5))));
  return h('div', {class: 'chart'}, svg);
}
function bars(obj, empty) {
  const entries = Object.entries(obj || {});
  if (!entries.length) return h('div', {class: 'mute'}, empty);
  const max = Math.max(...entries.map(e => e[1]));
  return h('div', {class: 'bars'}, entries.map(([k, v]) => {
    const fill = h('i'); fill.style.width = Math.max(4, (v / max) * 100) + '%';
    return h('div', {class: 'bar'}, h('span', {title: k}, k || '(direct)'), h('div', {class: 't'}, fill), h('b', null, num(v)));
  }));
}
async function overviewView(main) {
  const o = await api('GET', '/overview');
  const kpi = (label, value) => h('div', {class: 'card kpi'}, h('small', null, label), h('b', null, num(value)));
  main.replaceChildren(page('Overview', can('create_link') ? h('button', {class: 'btn primary', onclick: () => newLinkDialog()}, icon('plus'), 'New link') : null,
    h('div', {class: 'grid kpis'}, kpi('Links', o.links), kpi('Active links', o.active_links), kpi('Total clicks', o.clicks), kpi('Team members', o.members)),
    h('div', {class: 'grid two'},
      h('div', {class: 'card'}, h('h2', null, 'Clicks, last 14 days'), areaChart(o.days)),
      h('div', {class: 'card'}, h('h2', null, 'Top links'),
        o.top.length && o.clicks ? h('div', {class: 'bars'}, o.top.filter(t => t.clicks).map(t => {
          const fill = h('i'); fill.style.width = Math.max(4, (t.clicks / o.top[0].clicks) * 100) + '%';
          return h('div', {class: 'bar'}, h('span', {title: t.title || t.code}, t.title || t.code), h('div', {class: 't'}, fill), h('b', null, num(t.clicks)));
        })) : h('div', {class: 'mute'}, 'Clicks will appear here once people use your links.'))),
    h('div', {class: 'grid three', id: 'mt'},
      h('div', {class: 'card'}, h('h2', null, 'Devices'), bars(o.devices, 'No clicks yet')),
      h('div', {class: 'card'}, h('h2', null, 'Referrers'), bars(o.referrers, 'No clicks yet')))));
  main.lastChild.lastChild.style.marginTop = '16px';
}

/* links */
function statusChip(l) {
  if (!l.enabled) return h('span', {class: 'chip off'}, 'Disabled');
  if (l.expires_at && l.expires_at * 1000 < Date.now()) return h('span', {class: 'chip exp'}, 'Expired');
  return h('span', {class: 'chip on'}, 'Active');
}
async function linksView(main) {
  const holder = h('div', {class: 'card'});
  const search = h('input', {type: 'search', placeholder: 'Search by name or title', 'aria-label': 'Search links', value: state.q});
  let timer;
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { state.q = search.value; load(); }, 250); });
  async function load() {
    const data = await api('GET', '/links?limit=100&q=' + encodeURIComponent(state.q));
    state.links = data.links;
    holder.replaceChildren(data.links.length ? h('div', {class: 'tw'}, h('table', {class: 'tbl'},
      h('thead', null, h('tr', null, ['Link', 'Destination', 'Clicks', 'Status', 'Created', ''].map((t, i) => h('th', {class: i === 2 ? 'num' : ''}, t)))),
      h('tbody', null, data.links.map(l => h('tr', {class: 'click', tabindex: 0, onclick: () => linkDrawer(l.code), onkeydown: e => { if (e.key === 'Enter') linkDrawer(l.code); }},
        h('td', null, h('div', {class: 'cell-main'}, h('b', null, l.title || l.code), h('span', {class: 'mono'}, l.short_url.replace('http://', '')))),
        h('td', null, h('div', {class: 'cell-main'}, h('span', null, l.url))),
        h('td', {class: 'num'}, num(l.clicks)), h('td', null, statusChip(l)), h('td', {class: 'mute'}, fmtDate(l.created_at)),
        h('td', null, h('button', {class: 'copy', 'aria-label': 'Copy short link', onclick: e => { e.stopPropagation(); copy(l.short_url); }}, 'Copy'))))))) :
      emptyState(state.q ? 'No matching links' : 'No links yet', state.q ? 'Try a different search.' : (can('create_link') ? 'Create your first short link.' : 'An editor on your team can create links.'),
        !state.q && can('create_link') ? h('button', {class: 'btn primary', onclick: () => newLinkDialog()}, icon('plus'), 'New link') : null));
  }
  main.replaceChildren(page('Links', can('create_link') ? h('button', {class: 'btn primary', onclick: () => newLinkDialog()}, icon('plus'), 'New link') : null,
    h('div', {class: 'toolbar'}, search), holder));
  await load();
}
function modal(title, content, opts) {
  const close = () => scrim.remove();
  const box = h('div', {class: 'dlg' + (opts && opts.drawer ? ' drawer' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-label': title}, content);
  const scrim = h('div', {class: 'scrim' + (opts && opts.drawer ? ' right' : ''), onmousedown: e => { if (e.target === scrim) close(); }}, box);
  scrim.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  document.body.append(scrim);
  const first = box.querySelector('input,button,select'); if (first) first.focus();
  return close;
}
function newLinkDialog() {
  const url = h('input', {id: 'nl-url', type: 'text', placeholder: 'https://example.com/a/long/page', autocomplete: 'off'});
  const alias = h('input', {id: 'nl-alias', type: 'text', placeholder: 'spring-sale', autocomplete: 'off'});
  const title = h('input', {id: 'nl-title', type: 'text', placeholder: 'Spring sale landing page', autocomplete: 'off', maxlength: 120});
  const expiry = h('select', {id: 'nl-exp'}, [['', 'Never expires'], ['86400', '1 day'], ['604800', '7 days'], ['2592000', '30 days'], ['7776000', '90 days']].map(([v, t]) => h('option', {value: v}, t)));
  const hint = h('div', {class: 'hint'}), err = h('div', {class: 'err', role: 'alert'});
  let timer;
  alias.addEventListener('input', () => {
    clearTimeout(timer); const a = alias.value.trim();
    if (!a) { hint.textContent = ''; hint.className = 'hint'; return; }
    timer = setTimeout(async () => {
      try {
        const r = await (await fetch('/api/aliases/' + encodeURIComponent(a))).json();
        hint.className = 'hint ' + (r.available ? 'ok' : 'bad');
        hint.textContent = r.available ? 'Available' : ({taken: 'Already taken', reserved: 'Reserved', invalid: 'Use 3 to 32 letters, digits, - or _'}[r.reason] || 'Not available');
      } catch (e) { hint.textContent = ''; }
    }, 250);
  });
  const submit = h('button', {class: 'btn primary', type: 'submit'}, 'Create link');
  let close;
  const form = h('form', {novalidate: true, onsubmit: async ev => {
    ev.preventDefault(); err.textContent = ''; submit.disabled = true;
    const body = {url: url.value.trim()};
    if (alias.value.trim()) body.alias = alias.value.trim();
    if (title.value.trim()) body.title = title.value.trim();
    if (expiry.value) body.expires_in = Number(expiry.value);
    try {
      const made = await api('POST', '/links', body);
      close(); await copy(made.short_url); route();
    } catch (e) { err.textContent = e.message; submit.disabled = false; }
  }},
    h('div', {class: 'field'}, h('label', {for: 'nl-url'}, 'Destination URL'), url),
    h('div', {class: 'row2'},
      h('div', {class: 'field'}, h('label', {for: 'nl-alias'}, 'Custom name (optional)'), alias, hint),
      h('div', {class: 'field'}, h('label', {for: 'nl-exp'}, 'Expires'), expiry)),
    h('div', {class: 'field'}, h('label', {for: 'nl-title'}, 'Title (optional)'), title),
    err, h('div', {class: 'foot'}, h('button', {class: 'btn', type: 'button', onclick: () => close()}, 'Cancel'), submit));
  close = modal('New link', [h('h2', null, 'New link'), form]);
}
async function linkDrawer(code) {
  let link, stats;
  try { [link, stats] = await Promise.all([api('GET', '/links/' + encodeURIComponent(code)), api('GET', '/links/' + encodeURIComponent(code) + '/stats')]); }
  catch (e) { toast(e.message, true); return; }
  const editable = link.own ? can('edit_own') : can('edit_any');
  let close;
  const title = h('input', {id: 'ld-title', type: 'text', value: link.title || '', maxlength: 120, disabled: !editable});
  const days = Object.entries(stats.clicks_by_day || {}).slice(-14).map(([day, clicks]) => ({day, clicks}));
  const body = h('div', null, h('h2', null, link.title || link.code),
    h('p', null, h('span', {class: 'mono'}, link.short_url), ' ', h('button', {class: 'copy', onclick: () => copy(link.short_url)}, 'Copy')),
    h('p', {class: 'mute'}, link.url), h('p', null, statusChip(link), ' ', h('span', {class: 'mute'}, 'created by ' + link.owner + ' on ' + fmtDate(link.created_at))),
    h('div', {class: 'grid kpis'}, h('div', {class: 'card kpi'}, h('small', null, 'Clicks'), h('b', null, num(stats.total_clicks))),
      h('div', {class: 'card kpi'}, h('small', null, 'Unique visitors'), h('b', null, num(stats.unique_visitors)))),
    days.length >= 2 ? h('div', {class: 'card'}, h('h2', null, 'Clicks by day'), miniChart(days)) : null,
    h('div', {class: 'grid three'}, h('div', {class: 'card'}, h('h2', null, 'Referrers'), bars(stats.referrers, 'No clicks yet')),
      h('div', {class: 'card'}, h('h2', null, 'Devices'), bars(stats.devices, 'No clicks yet'))),
    editable ? h('div', {class: 'card'}, h('h2', null, 'Manage'), h('div', {class: 'field'}, h('label', {for: 'ld-title'}, 'Title'), title),
      h('div', {class: 'actions'},
        h('button', {class: 'btn primary', onclick: async () => { try { await api('PATCH', '/links/' + encodeURIComponent(code), {title: title.value}); toast('Saved'); route(); } catch (e) { toast(e.message, true); } }}, 'Save title'),
        h('button', {class: link.enabled ? 'btn danger' : 'btn', onclick: async () => { try { await api('PATCH', '/links/' + encodeURIComponent(code), {enabled: !link.enabled}); toast(link.enabled ? 'Link disabled' : 'Link enabled'); close(); route(); } catch (e) { toast(e.message, true); } }}, link.enabled ? 'Disable link' : 'Enable link'))) :
      h('p', {class: 'mute'}, 'Your role can view this link but not change it.'),
    h('div', {class: 'foot'}, h('button', {class: 'btn', onclick: () => close()}, 'Close')));
  close = modal('Link details', body, {drawer: true});
}
function miniChart(days) {
  const W = 460, H = 110, max = Math.max(1, ...days.map(d => d.clicks));
  const bw = (W - 10) / days.length;
  const svg = s('svg', {viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Clicks by day'});
  days.forEach((d, i) => { const bh = Math.max(2, (d.clicks / max) * (H - 24)); svg.append(s('rect', {x: 5 + i * bw + 2, y: H - 16 - bh, width: Math.max(2, bw - 4), height: bh, rx: 3, fill: 'var(--chart)'}, s('title', {}, d.day + ': ' + d.clicks))); });
  svg.append(s('text', {x: 5, y: H - 2, class: 'ax'}, days[0].day.slice(5)), s('text', {x: W - 5, y: H - 2, 'text-anchor': 'end', class: 'ax'}, days[days.length - 1].day.slice(5)));
  return h('div', {class: 'chart'}, svg);
}

/* team */
const LABELS = {view_links: 'View links and analytics', create_link: 'Create links', edit_own: 'Rename or disable own links', edit_any: 'Rename or disable any link',
  view_team: 'View team', manage_members: 'Add, change or remove members', view_activity: 'View activity'};
function canManage(target) {
  const r = state.me.role; return r === 'owner' || (r === 'admin' && target.role !== 'owner');
}
async function teamView(main) {
  const data = await api('GET', '/members');
  const me = state.me;
  const note = h('div');
  const rows = data.members.map(m => {
    const manage = can('manage_members') && canManage(m);
    const roles = me.roles.filter(r => me.role === 'owner' || r !== 'owner');
    const sel = h('select', {'aria-label': 'Role for ' + m.name, disabled: !manage, onchange: async () => {
      try { await api('PATCH', '/members/' + m.id, {role: sel.value}); toast('Role updated'); route(); } catch (e) { toast(e.message, true); sel.value = m.role; } }},
      roles.concat(roles.includes(m.role) ? [] : [m.role]).map(r => h('option', {value: r, selected: r === m.role}, r)));
    return h('tr', null,
      h('td', null, h('div', {class: 'cell-main'}, h('b', null, m.name + (m.id === me.user.id ? ' (you)' : '')), h('span', null, m.email))),
      h('td', null, manage ? sel : roleChip(m.role)), h('td', {class: 'mute'}, fmtDate(m.added)),
      h('td', null, manage && m.id !== me.user.id ? h('button', {class: 'btn sm danger', onclick: async () => {
        if (!confirm_(m)) return;
        try { await api('DELETE', '/members/' + m.id); toast('Member removed'); route(); } catch (e) { toast(e.message, true); } }}, 'Remove') : null));
  });
  function confirm_(m) { return window.__ok === m.id ? true : (window.__ok = m.id, toast('Click Remove again to confirm'), false); }
  const invite = can('manage_members') ? (() => {
    const email = h('input', {id: 'im-email', type: 'email', placeholder: 'teammate@company.com', autocomplete: 'off'});
    const name = h('input', {id: 'im-name', type: 'text', placeholder: 'Full name', autocomplete: 'off'});
    const role = h('select', {id: 'im-role'}, me.roles.filter(r => me.role === 'owner' || r !== 'owner').map(r => h('option', {value: r, selected: r === 'editor'}, r)));
    const err = h('div', {class: 'err', role: 'alert'});
    return h('div', {class: 'card'}, h('h2', null, 'Add a team member'), note,
      h('form', {novalidate: true, onsubmit: async ev => {
        ev.preventDefault(); err.textContent = '';
        try {
          const made = await api('POST', '/members', {email: email.value, name: name.value, role: role.value});
          let done;
          done = modal('Member added', [h('h2', null, made.name + ' was added as ' + made.role),
            h('div', {class: 'callout'}, 'Share this temporary password now. It is shown once and cannot be looked up later: ',
              h('span', {class: 'mono', id: 'tmp-pw'}, made.temporary_password), ' ',
              h('button', {class: 'copy', type: 'button', onclick: () => copy(made.temporary_password)}, 'Copy')),
            h('div', {class: 'foot'}, h('button', {class: 'btn primary', onclick: () => { done(); route(); }}, 'Done'))]);
        } catch (e) { err.textContent = e.message; }
      }},
        h('div', {class: 'row2'}, h('div', {class: 'field'}, h('label', {for: 'im-email'}, 'Email'), email), h('div', {class: 'field'}, h('label', {for: 'im-name'}, 'Name'), name)),
        h('div', {class: 'field'}, h('label', {for: 'im-role'}, 'Role'), role), err, h('button', {class: 'btn primary', type: 'submit'}, 'Add member')));
  })() : null;
  const roleCols = me.roles;
  const matrix = h('div', {class: 'card'}, h('h2', null, 'What each role can do'), h('div', {class: 'tw'}, h('table', {class: 'tbl matrix'},
    h('thead', null, h('tr', null, h('th', null, 'Action'), roleCols.map(r => h('th', {class: r === me.role ? 'me-col' : ''}, r)))),
    h('tbody', null, Object.keys(me.matrix).map(a => h('tr', null, h('td', null, LABELS[a] || a),
      roleCols.map(r => h('td', {class: r === me.role ? 'me-col' : ''}, me.matrix[a].includes(r) ? h('span', {class: 'yes', 'aria-label': 'yes'}, '✓') : h('span', {class: 'no', 'aria-label': 'no'}, '–'))))))),
    ), h('p', {class: 'mute'}, 'Admins cannot change Owners. A workspace always keeps at least one Owner.'));
  main.replaceChildren(page('Team', null, h('div', {class: 'card'}, h('div', {class: 'tw'}, h('table', {class: 'tbl'},
    h('thead', null, h('tr', null, ['Member', 'Role', 'Joined', ''].map(t => h('th', null, t)))), h('tbody', null, rows)))),
    invite ? h('div', {class: 'mt'}, invite) : null, h('div', {class: 'mt'}, matrix)));
  main.querySelectorAll('.mt').forEach(n => { n.style.marginTop = '16px'; });
}

/* activity */
const ACTIONS = {'link.created': 'created link', 'link.renamed': 'renamed link', 'link.disabled': 'disabled link', 'link.enabled': 'enabled link',
  'member.added': 'added member', 'member.removed': 'removed member', 'member.role_changed': 'changed role of', 'auth.login': 'signed in', 'workspace.created': 'created workspace'};
async function activityView(main) {
  const data = await api('GET', '/activity');
  main.replaceChildren(page('Activity', null, h('div', {class: 'card'}, data.events.length ?
    data.events.map(e => h('div', {class: 'ev'}, h('span', {class: 'mute'}, fmtTime(e.ts)),
      h('span', null, h('b', null, e.actor), ' ' + (ACTIONS[e.action] || e.action) + ' ', e.target ? h('span', {class: 'mono'}, e.target) : null, e.detail ? h('span', {class: 'mute'}, '  ' + e.detail) : null))) :
    emptyState('No activity yet', 'Changes to links and your team are listed here.'))));
}

/* router */
const VIEWS = {overview: overviewView, links: linksView, team: teamView, activity: activityView};
async function route() {
  if (!state.me) return;
  const wanted = location.hash.replace('#', '');
  state.page = VIEWS[wanted] && (wanted !== 'activity' || can('view_activity')) ? wanted : 'overview';
  const main = document.getElementById('main'); if (!main) return;
  document.querySelectorAll('.nav[aria-current]').forEach(n => n.removeAttribute('aria-current'));
  document.querySelectorAll('nav .nav').forEach((n, i) => {
    const ids = PAGES.filter(p => p[0] !== 'activity' || can('view_activity')).map(p => p[0]);
    if (ids[i] === state.page) n.setAttribute('aria-current', 'page');
  });
  try { await VIEWS[state.page](main); }
  catch (e) {
    if (e.status === 401) { state.me = null; boot(); return; }
    main.replaceChildren(emptyState('Could not load this page', e.message));
  }
}
async function boot() {
  if (!state.me) {
    try { state.me = await api('GET', '/me'); } catch (e) { state.me = null; }
  }
  if (!state.me) { root.replaceChildren(authView('login')); return; }
  root.replaceChildren(shell());
  route();
}
addEventListener('hashchange', route);
boot();
"""  # noqa: E501

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Shortline</title>
<style nonce="__NONCE__">__STYLE__</style></head>
<body><div id="root"></div><noscript>Shortline needs JavaScript.</noscript>
<script nonce="__NONCE__">__SCRIPT__</script></body></html>
"""


def render_app(nonce: str) -> str:
    return (
        PAGE.replace("__STYLE__", STYLE).replace("__SCRIPT__", SCRIPT).replace("__NONCE__", nonce)
    )
