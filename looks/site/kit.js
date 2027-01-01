'use strict';
// What the three looks share: made-up data, the state, what the buttons do, and the small parts (icons, menus, dialogs, toasts).
// A look (bench.js, rack.js, line.js) only draws. Nothing here talks to a server.

// ── made-up data ────────────────────────────────────────────
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const seed = text => { let h = 2166136261; for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return () => { h = Math.imul(h ^ h >>> 15, 2246822507); h = Math.imul(h ^ h >>> 13, 3266489909); return ((h ^= h >>> 16) >>> 0) / 4294967296; }; };
const KINDS = { python: 'Python', node: 'Node', static: 'Static site', docker: 'Docker', compose: 'Compose' };
const WORK = ['Bigger buttons', 'Fix the sort order', 'Faster first page', 'New colours for the header', 'Keep the draft when the tab closes', 'Update packages', 'Shorter addresses', 'Say why a login failed', 'Search by date'];
const NOW_H = 21 + 10 / 60;            // it is always 21:10 here, so that pictures and numbers stay the same
const clock = h => { const m = Math.round(((h % 24 + 24) % 24) * 60); return String(Math.floor(m / 60) % 24).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); };
const ago = h => h < 1 / 60 ? 'just now' : h < 1 ? Math.round(h * 60) + ' min ago' : h < 24 ? Math.round(h) + (Math.round(h) === 1 ? ' hour ago' : ' hours ago') : Math.round(h / 24) + (Math.round(h / 24) === 1 ? ' day ago' : ' days ago');

const SERVERS = [
    { id: 'home', name: 'home', cpu: 12.4, cores: 4, load: 0.8, mem: 46, memUsed: 7.2, memAll: 15.6, temp: 51, up: '12 days', version: '1.0.0', update: false, disks: [{ path: '/', pct: 41, used: 98, all: 238 }, { path: '/srv', pct: 78, used: 717, all: 916 }] },
    { id: 'pi', name: 'pi', cpu: 31, cores: 4, load: 1.2, mem: 58, memUsed: 4.6, memAll: 7.9, temp: 58, up: '12 days', version: '0.9.4', update: true, disks: [{ path: '/', pct: 35, used: 41, all: 117 }] }
];
const ON_HOME = ['bakery', 'blog', 'book-club', 'camera-wall', 'chess', 'docs', 'garden', 'gym-log', 'hello', 'invoices', 'kitchen', 'library', 'maps', 'movies', 'news', 'notes', 'orders', 'paste', 'photos', 'poll', 'quiz', 'radio', 'recipes', 'shop', 'status', 'tasks', 'trips', 'weather'];
const ON_PI = ['dns-filter', 'door-cam', 'heating', 'printer', 'rain-gauge', 'timer'];
const SITES = [...ON_HOME.map(n => [n, 'home']), ...ON_PI.map(n => [n, 'pi'])].map(([name, server], i) => {
    const r = seed(name), busy = name === 'shop' ? 9 : name === 'photos' ? 6 : name === 'blog' ? 5 : r() * r() * 5 + 0.3;
    const visits = Array.from({ length: 24 }, (_, k) => { const h = (NOW_H - 23.5 + k + 48) % 24, day = 0.25 + 0.75 * Math.max(0, Math.sin((h - 6.5) / 17 * Math.PI)); return Math.round(busy * day * (4 + r() * 5)); });
    const mem = Math.round(48 + r() * 190), deployed = [0.4, 3.2, 6.1, 9.5, 27, 31, 50, 74, 98, 120, 190, 260][Math.floor(r() * 12)] * (0.82 + r() * 0.36);
    return { name, server, status: 'running', kind: ['python', 'python', 'node', 'static', 'docker', 'python', 'compose'][i % 7], port: 8000 + i, domain: name + '.example.com', repo: 'github.com/example/' + name, branch: 'main',
        commit: (seed(name + 'c')() * 16 ** 7 | 0).toString(16).padStart(7, '0').slice(0, 7), subject: WORK[Math.floor(r() * WORK.length)], cpu: +(r() * r() * 22 + 0.4).toFixed(1), mem, memMax: 512, quota: 100, workers: 2, visits, errors: 0,
        memory: Array.from({ length: 48 }, (_, k) => mem * (0.88 + 0.1 * Math.sin(k / 5 + i) + r() * 0.05)), load: Array.from({ length: 48 }, () => r() * r() * 30), deployed, deployOk: true, took: Math.round(9 + r() * 40), auto: r() > 0.3, backup: 18.2, up: deployed };
});
const site = name => SITES.find(s => s.name === name);
Object.assign(site('shop'), { deployed: 3.2, took: 21, subject: 'Bigger buttons', commit: 'a1b2c3d', kind: 'node', auto: true, mem: 212, cpu: 6.3 });
Object.assign(site('radio'), { status: 'stopped', stoppedAt: 6.8, cpu: 0, mem: 0, deployed: 98, auto: false });
site('radio').visits = site('radio').visits.map((v, k) => k > 16 ? 0 : v + 4);
site('radio').load = site('radio').load.map((v, k) => k > 34 ? 0 : v);
Object.assign(site('trips'), { kind: 'node', deployOk: false, deployed: 1.4, subject: 'Map on the start page', why: 'npm ERR! missing script: build' });
Object.assign(site('photos'), { mem: 438, cpu: 11.2, deployed: 27 });
site('blog').deployed = 9.5;

// What happened in the last day, newest first. h = hours ago.
const EVENTS = [
    { h: 1.4, kind: 'fail', site: 'trips', text: 'Update failed', more: 'The version from before is still running.' },
    { h: 3.2, kind: 'deploy', site: 'shop', text: 'Updated', more: 'Bigger buttons, in 21 s' },
    { h: 6.8, kind: 'down', site: 'radio', text: 'Stopped', more: 'Stopped by you, from the phone' },
    { h: 8.1, kind: 'restart', site: 'photos', text: 'Restarted', more: 'By itself: it used all of its memory' },
    { h: 9.5, kind: 'deploy', site: 'blog', text: 'Updated', more: site('blog').subject + ', in ' + site('blog').took + ' s' },
    { h: 11.0, kind: 'login', site: '', text: 'New sign-in', more: 'Chrome on Windows' },
    { h: 18.2, kind: 'backup', site: '', text: 'Backups made', more: '34 sites, all of them open again' }
];
SITES.filter(s => s.deployed < 24 && !['trips', 'shop', 'blog'].includes(s.name)).forEach(s => EVENTS.push({ h: s.deployed, kind: 'deploy', site: s.name, text: 'Updated', more: s.subject + ', in ' + s.took + ' s' }));
EVENTS.sort((a, b) => a.h - b.h);

const LOG = [
    ['21:09:52', '', 'GET /cart 200 in 14 ms'], ['21:09:47', '', 'GET /products/blue-mug 200 in 22 ms'], ['21:09:31', '', 'POST /cart 302 in 31 ms'], ['21:08:58', 'warn', 'Slow query: 812 ms, orders by customer'], ['21:08:40', '', 'GET / 200 in 11 ms'],
    ['21:07:12', '', 'GET /static/app.css 304 in 1 ms'], ['21:06:55', 'bad', 'Payment answer could not be read: unexpected end of JSON input'], ['21:06:55', '', 'POST /pay/return 502 in 1204 ms'], ['21:05:03', '', 'GET /products 200 in 18 ms'], ['21:04:48', '', 'GET /login 200 in 9 ms'],
    ['21:02:10', '', 'Worker 2 is ready'], ['21:02:10', '', 'Worker 1 is ready'], ['21:02:09', '', 'Listening on port 8023'], ['21:02:08', '', 'Node 22.11.0, production']
];

const PAGES = [['overview', 'Overview', 'home'], ['services', 'Services', 'list'], ['ai', 'AI sessions', 'spark'], ['terminal', 'Terminal', 'term'], ['activity', 'Activity', 'pulse'], ['databases', 'Databases', 'db'], ['docker', 'Docker', 'box'], ['settings', 'Settings', 'gear']];
const SETTINGS = [['Your servers', ['Servers', 'This server', 'Alerts', 'Backups', 'Git & DNS']], ['Several servers', ['Move a site', 'Load balancing']], ['People and AI', ['AI access', 'API and MCP', 'People']], ['You and this device', ['Account', 'Devices', 'Security', 'Appearance', 'App']]];
const TABS = [['overview', 'Overview'], ['logs', 'Logs'], ['visits', 'Visits'], ['config', 'Configuration'], ['deploys', 'Updates & health'], ['backups', 'Backups'], ['git', 'Git & webhook'], ['signin', 'Sign-in'], ['jobs', 'Jobs'], ['tests', 'Test copies']];
const ALERTS = {
    to: [
        { id: 'phone', name: 'The Monitor app', on: true, note: 'On your Android phone, right away', fields: [] },
        { id: 'telegram', name: 'Telegram', on: true, note: 'Sends to your own bot', fields: [['Bot token', '••••••••••••4f2a', 'Saved. Type a new one to replace it.'], ['Chat ID', '5550147', '']] },
        { id: 'ntfy', name: 'ntfy', on: false, note: 'Free push messages, no account', fields: [['Topic address', '', 'For example https://ntfy.sh/your-topic'], ['Access token', '', 'Only for a topic that needs one']] },
        { id: 'webhook', name: 'Webhook', on: false, note: 'Sends JSON to an address of yours', fields: [['HTTPS address', '', 'Gets the title, the message and how bad it is']] }
    ],
    when: [
        ['Servers', [
            { id: 'down', name: 'A server stops answering', on: true, value: 3, before: 'after', unit: 'failed checks' },
            { id: 'disk', name: 'A disk is almost full', on: true, value: 90, before: 'at', unit: '%' },
            { id: 'memory', name: 'Memory is almost full', on: true, value: 95, before: 'at', unit: '%' },
            { id: 'heat', name: 'The CPU is hot', on: true, value: 85, before: 'at', unit: '°C' },
            { id: 'mount', name: 'A disk is missing', on: true }, { id: 'smart', name: 'A disk reports a fault', on: true }, { id: 'unit', name: 'A Linux service failed', on: false }]],
        ['Sites', [
            { id: 'site', name: 'A site is down', on: true }, { id: 'health', name: 'A health check keeps failing', on: true }, { id: 'deploy', name: 'An update failed', on: true }, { id: 'backup', name: 'A backup failed', on: true }]]
    ]
};

let CLEAN = JSON.stringify(ALERTS);

// ── state ───────────────────────────────────────────────────
const store = { get: (k, d) => { try { return localStorage.getItem('looks.' + k) || d; } catch { return d; } }, set: (k, v) => { try { localStorage.setItem('looks.' + k, v); } catch { /* only a convenience */ } } };
const params = new URLSearchParams(location.search);
const S = { look: params.get('look') || store.get('look', 'bench'), theme: params.get('theme') || store.get('theme', ''), page: 'overview', site: '', tab: 'overview', section: 'Alerts', server: 'all', filter: 'all', query: '', sort: 'problem', busy: {}, dirty: false, open: '', range: '24h', peek: '', hour: null, fresh: true };
const LOOKS = {};
const phone = () => innerWidth <= 760;
const GIVEN = document.documentElement.dataset.theme || '';        // the page around this one may have chosen
const dark = () => S.theme || GIVEN ? (S.theme || GIVEN) === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
const shown = () => SITES.filter(s => S.server === 'all' || s.server === S.server);
const broken = s => s.status !== 'running' || !s.deployOk;
const word = s => S.busy[s.name] ? ['wait', S.busy[s.name]] : s.status === 'stopped' ? ['bad', 'Stopped'] : ['ok', 'Running'];
const problems = () => [
    ...SITES.filter(s => s.status === 'stopped').map(s => ({ level: 'bad', word: 'Stopped', what: s.name, site: s.name, text: `Since ${clock(NOW_H - s.stoppedAt)}, ${ago(s.stoppedAt)}. Visitors see the “Back soon” page.`, act: ['start', 'Start'], second: ['logs', 'Logs'] })),
    ...SITES.filter(s => !s.deployOk).map(s => ({ level: 'warn', word: 'Update failed', what: s.name, site: s.name, text: `${s.subject} did not build: no “build” script. The version from before still runs.`, act: ['redeploy', 'Try again'], second: ['logs', 'Logs'] })),
    { level: 'warn', word: 'Disk', what: '/srv on home', text: '199 GB of 916 GB left. You get an alert at 90%.', act: ['space', 'Free up space'] }
];
const rows = () => shown().filter(s => (S.filter === 'all' || S.filter === 'problem' && broken(s) || S.filter === s.status) && (!S.query || [s.name, s.domain, s.repo, s.port, KINDS[s.kind]].join(' ').toLowerCase().includes(S.query.toLowerCase())))
    .sort((a, b) => S.sort === 'problem' ? broken(b) - broken(a) || a.name.localeCompare(b.name) : S.sort === 'deployed' ? a.deployed - b.deployed : S.sort === 'mem' ? b.mem - a.mem : S.sort === 'visits' ? sum(b.visits) - sum(a.visits) : a.name.localeCompare(b.name));
const sum = list => list.reduce((a, b) => a + b, 0);
const downCount = () => SITES.filter(s => s.status === 'stopped').length;
const headline = () => downCount() ? (downCount() === 1 ? '1 site is down' : downCount() + ' sites are down') : 'Every site is up';
const underline = () => `${SITES.length - downCount()} of ${SITES.length} sites are running on 2 servers. Checked 20 seconds ago.`;

// ── small parts ─────────────────────────────────────────────
const ICON = {
    home: '<path d="M3.5 9 10 3.5 16.5 9v7.5h-4.3v-4.7H7.8v4.7H3.5z"/>', list: '<path d="M7 5h10M7 10h10M7 15h10"/><path d="M3.2 5h.1M3.2 10h.1M3.2 15h.1" stroke-width="2.4"/>', spark: '<path d="M10 3c.6 4 2.9 6.3 7 7-4.1.7-6.4 3-7 7-.6-4-2.9-6.3-7-7 4.1-.7 6.4-3 7-7z"/>',
    term: '<path d="m4 6 4 4-4 4M10.5 14.5H16"/>', pulse: '<path d="M2.5 10.5h3.2l2.1-5.5 3.9 10.5 2.2-5h3.6"/>', db: '<ellipse cx="10" cy="5" rx="6" ry="2.2"/><path d="M4 5v10c0 1.2 2.7 2.2 6 2.2s6-1 6-2.2V5M4 10c0 1.2 2.7 2.2 6 2.2s6-1 6-2.2"/>',
    box: '<path d="m10 2.8 6.5 3.5v7.4L10 17.2l-6.5-3.5V6.3z"/><path d="M3.5 6.3 10 9.8l6.5-3.5M10 9.8v7.4"/>', gear: '<circle cx="10" cy="10" r="2.6"/><path d="M10 2.8v2.3M10 14.9v2.3M2.8 10h2.3M14.9 10h2.3M4.9 4.9l1.6 1.6M13.5 13.5l1.6 1.6M15.1 4.9l-1.6 1.6M6.5 13.5l-1.6 1.6"/>',
    find: '<circle cx="8.8" cy="8.8" r="5"/><path d="m12.6 12.6 4.1 4.1"/>', more: '<path d="M4.5 10h.1M10 10h.1M15.5 10h.1" stroke-width="2.6"/>', back: '<path d="M12.3 4.5 6.8 10l5.5 5.5"/>', next: '<path d="M7.7 4.5 13.2 10l-5.5 5.5"/>', down: '<path d="m5 7.7 5 5 5-5"/>', out: '<path d="M8 4.5H4.5v11h11V12M11.5 4h4.5v4.5M16 4l-7 7"/>', plus: '<path d="M10 4v12M4 10h12"/>',
    close: '<path d="m5 5 10 10M15 5 5 15"/>', restart: '<path d="M15.8 8.2A6.2 6.2 0 1 0 16.2 11M16.3 4.3v4h-4"/>', stop: '<rect x="5.5" y="5.5" width="9" height="9" rx="1"/>', play: '<path d="M6.5 4.3v11.4L15.5 10z"/>', pull: '<path d="M10 3.5v9M6.2 9 10 12.8 13.8 9M4 16.3h12"/>', menu: '<path d="M3.5 5.5h13M3.5 10h13M3.5 14.5h13"/>', moon: '<path d="M15.8 11.9A6.4 6.4 0 0 1 8.1 4.2a6.4 6.4 0 1 0 7.7 7.7z"/>', check: '<path d="m4.5 10.5 3.7 3.7 7.3-8"/>', bell: '<path d="M5.3 13.5V9a4.7 4.7 0 0 1 9.4 0v4.5l1.3 1.5H4zM8.4 17.2h3.2"/>'
};
const icon = (name, size = 18) => `<svg class="i" aria-hidden="true" viewBox="0 0 20 20" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICON[name]}</svg>`;
const mark = (size = 22) => `<svg class="mark" aria-hidden="true" viewBox="0 0 24 24" width="${size}" height="${size}"><rect x="1.2" y="1.2" width="21.6" height="21.6" fill="none" stroke="currentColor" stroke-width="1.8"/><rect x="8.2" y="8.2" width="7.6" height="7.6" class="mark-in"/></svg>`;
const state = (kind, text) => `<span class="state ${kind}"><i aria-hidden="true"></i>${esc(text)}</span>`;
const go = (to, body, cls = '', more = '') => `<a href="#/${to}" class="${cls}" ${more}>${body}</a>`;
const act = (what, body, cls = '', more = '') => `<button type="button" class="${cls}" data-act="${esc(what)}" ${more}>${body}</button>`;
const meter = (pct, label, warn = 75, bad = 90) => `<span class="meter ${pct >= bad ? 'bad' : pct >= warn ? 'warn' : ''}" role="img" aria-label="${esc(label)}: ${Math.round(pct)}%"><i style="width:${Math.max(1, Math.min(100, pct))}%"></i></span>`;
const toggle = (id, on, label) => `<button type="button" class="switch" role="switch" aria-checked="${on}" aria-label="${esc(label)}" data-act="toggle:${id}"><i></i></button>`;
const line = (values, w, h, cls = '', floor = 0) => { const top = Math.max(...values) * 1.08, low = floor == null ? Math.min(...values) * 0.9 : floor, pts = values.map((v, i) => `${(i / (values.length - 1) * w).toFixed(1)},${(h - (v - low) / (top - low || 1) * h).toFixed(1)}`); return `<svg class="spark ${cls}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><path class="fill" d="M0 ${h}L${pts.join('L')}L${w} ${h}Z"/><path class="stroke" d="M${pts.join('L')}" vector-effect="non-scaling-stroke"/></svg>`; };
const menuBtn = s => `<span class="pop"><button type="button" class="btn icon-only" aria-haspopup="menu" aria-expanded="${S.open === 'm:' + s.name}" aria-label="More for ${esc(s.name)}" data-act="open:m:${s.name}">${icon('more')}</button>${S.open === 'm:' + s.name ? `<span class="menu" role="menu">
    ${s.status === 'running' ? act('stop:' + s.name, icon('stop') + 'Stop', '', 'role="menuitem"') : ''}${act('redeploy:' + s.name, icon('pull') + 'Get the newest code', '', 'role="menuitem"')}${act('say:Change source opens here', icon('out') + 'Change source…', '', 'role="menuitem"')}<hr>${act('delete:' + s.name, icon('close') + 'Delete…', 'danger', 'role="menuitem"')}</span>` : ''}</span>`;
const mainAct = (s, cls = 'btn') => s.status === 'stopped' ? act('start:' + s.name, icon('play') + 'Start', cls + ' primary', S.busy[s.name] ? 'disabled' : '') : act('restart:' + s.name, icon('restart') + 'Restart', cls, S.busy[s.name] ? 'disabled' : '');
const logHtml = (n = 99, back = 0) => `<ol class="log" tabindex="0" aria-label="Log of this site, newest first">${LOG.slice(0, n).map(([t, k, x]) => [back ? clock(+t.slice(0, 2) + t.slice(3, 5) / 60 - back) + t.slice(5) : t, k, x]).map(([t, k, x]) => `<li class="${k}"><time>${t}</time><span>${k ? `<b>${k === 'bad' ? 'Error' : 'Warning'}</b> ` : ''}${esc(x)}</span></li>`).join('')}</ol>`;
const facts = s => [['Address', `<a class="link" href="#/service/${s.name}">${s.domain}</a>`], ['Runs as', KINDS[s.kind] + (s.kind === 'static' ? '' : `, ${s.workers} workers`)], ['Port', s.port], ['Server', s.server], ['Code', `${s.repo.replace('github.com/', '')}, ${s.branch}`], ['Version', `<code>${s.commit}</code> ${esc(s.subject)}`], ['Updates', s.auto ? 'By itself, on every push' : 'Only when you ask'], ['Limits', `${s.memMax} MB memory, ${s.quota}% of a core`], ['Last backup', `Today, ${clock(NOW_H - s.backup)}`]];
const factsHtml = s => `<dl class="facts">${facts(s).map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
const filters = () => { const all = shown(), n = { all: all.length, problem: all.filter(broken).length, running: all.filter(s => s.status === 'running').length, stopped: all.filter(s => s.status === 'stopped').length }; return `<div class="seg" role="group" aria-label="Show">${[['all', 'All'], ['problem', 'Needs you'], ['running', 'Running'], ['stopped', 'Stopped']].map(([k, l]) => act('filter:' + k, `${l} <b>${n[k]}</b>`, '', `aria-pressed="${S.filter === k}"`)).join('')}</div>`; };
const search = () => `<label class="search">${icon('find', 16)}<span class="sr">Search services</span><input id="q" type="search" placeholder="Name, address, port" value="${esc(S.query)}" autocomplete="off" spellcheck="false"></label>`;
const nothing = () => `<div class="nothing"><h3>No site matches</h3><p>Nothing here has “${esc(S.query || S.filter)}” in its name, address or port.</p>${act('clear', 'Show all sites', 'btn')}</div>`;
const notDrawn = name => `<div class="nothing"><h3>${esc(name)} is not drawn in this preview</h3><p>Overview, Services, a site and Settings, Alerts are. The rest follows in the look you pick.</p>${go('overview', 'Back to Overview', 'btn')}</div>`;
const tabsHtml = s => `<div class="tabs" role="tablist" aria-label="Parts of ${esc(s.name)}">${TABS.map(([k, l]) => `<a role="tab" href="#/service/${s.name}/${k}" aria-selected="${S.tab === k}">${l}</a>`).join('')}</div>`;
// Alerts: one list instead of two boxes, each rule with its own number beside it.
const field = ([label, value, hint], i, id) => `<div class="field"><label for="f-${id}-${i}">${label}</label><input id="f-${id}-${i}" value="${esc(value)}" data-dirty spellcheck="false" autocomplete="off">${hint ? `<small>${esc(hint)}</small>` : ''}</div>`;
const alertsHtml = () => `
    <section class="group"><h2>Where alerts go</h2>${ALERTS.to.map(t => `<div class="rule${t.on && t.fields.length ? ' wide' : ''}"><div class="rule-t"><b>${t.name}</b><small>${t.note}</small></div><div class="rule-c">${t.on ? act('test:' + t.name, 'Send a test', 'btn small') : ''}${toggle('to.' + t.id, t.on, t.name)}</div>${t.on && t.fields.length ? `<div class="fields">${t.fields.map((f, i) => field(f, i, t.id)).join('')}</div>` : ''}</div>`).join('')}</section>
    ${ALERTS.when.map(([title, list]) => `<section class="group"><h2>${title === 'Servers' ? 'Tell me about servers' : 'Tell me about sites'}</h2>${list.map(r => `<div class="rule"><div class="rule-t"><b>${r.name}</b></div><div class="rule-c">${r.unit ? `<label class="num${r.on ? '' : ' off'}"><span>${r.before}</span><input inputmode="numeric" value="${r.value}" data-dirty aria-label="${esc(r.name)}, ${r.before} how many ${r.unit}" ${r.on ? '' : 'disabled'}><span>${r.unit}</span></label>` : ''}${toggle('when.' + r.id, r.on, r.name)}</div></div>`).join('')}</section>`).join('')}
    <section class="group"><h2>Muted</h2><p class="quiet">Nothing is muted. To mute a warning for an hour, a day or until it is fixed, open its menu on the Overview.</p></section>`;
const saveBar = () => S.dirty ? `<div class="savebar" role="region" aria-label="Changes that are not saved"><span>You have changes that are not saved</span>${act('undo', 'Undo', 'btn')}${act('save', 'Save changes', 'btn primary')}</div>` : '';
const settingsNav = () => SETTINGS.map(([g, list]) => `<div class="set-group"><h3>${g}</h3>${list.map(n => go('settings/' + encodeURIComponent(n), n.replace('&', '&amp;'), '', S.section === n ? 'aria-current="page"' : '')).join('')}</div>`).join('');

// ── what the buttons do ─────────────────────────────────────
function toast(text, kind = 'ok', undo) {
    const box = document.getElementById('toasts'), same = [...box.children].find(t => t.dataset.text === text);
    if (same) { const n = same.querySelector('em'); n.textContent = '×' + ((+n.textContent.slice(1) || 1) + 1); return; }
    const t = document.createElement('div'); t.className = 'toast ' + kind; t.dataset.text = text; t.setAttribute('role', kind === 'bad' ? 'alert' : 'status');
    t.innerHTML = `<i aria-hidden="true"></i><span>${esc(text)}</span><em></em>${undo ? '<button type="button" data-undo>Undo</button>' : ''}<button type="button" aria-label="Close" data-close>${icon('close', 14)}</button>`;
    box.append(t);
    let left = 5000 + text.length * 50, timer, since;
    const run = () => { since = Date.now(); timer = setTimeout(end, left); }, hold = () => { clearTimeout(timer); left -= Date.now() - since; }, end = () => { t.classList.add('out'); setTimeout(() => t.remove(), 180); };
    if (kind !== 'bad') { run(); t.addEventListener('pointerenter', hold); t.addEventListener('pointerleave', run); t.addEventListener('focusin', hold); t.addEventListener('focusout', run); }
    t.addEventListener('click', e => { if (e.target.closest('[data-undo]')) { undo(); end(); } else if (e.target.closest('[data-close]')) end(); });
}
function ask(title, text, yes, then, danger) {
    const d = document.getElementById('ask');
    d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2><p>${esc(text)}</p><div class="row"><button class="btn" value="">Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" value="yes">${esc(yes)}</button></div></form>`;
    d.onclose = () => { if (d.returnValue === 'yes') then(); }; d.returnValue = ''; d.showModal();
}
function work(s, doing, done, change, ms = 1600) { S.busy[s.name] = doing; draw(); setTimeout(() => { delete S.busy[s.name]; change(); draw(); toast(done); }, ms); }
const ACTS = {
    start: n => work(site(n), 'Starting', n + ' is running again', () => { site(n).status = 'running'; site(n).mem = 96; site(n).up = 0; }),
    restart: n => work(site(n), 'Restarting', n + ' restarted', () => { site(n).up = 0; }),
    stop: n => ask(`Stop ${n}?`, 'Visitors see the “Back soon” page until you start it again.', 'Stop ' + n, () => work(site(n), 'Stopping', n + ' is stopped', () => { Object.assign(site(n), { status: 'stopped', stoppedAt: 0.01 }); }, 900), true),
    redeploy: n => work(site(n), 'Updating', n + ' is up to date', () => { site(n).deployOk = true; site(n).deployed = 0.01; }, 2200),
    delete: n => ask(`Delete ${n}?`, 'Its code, settings and address go away. Its backups stay for 30 days.', 'Delete ' + n, () => toast('This is a preview: nothing is deleted'), true),
    logs: n => goTo('#/service/' + n + '/logs'), space: () => toast('Docker, Free up space opens here'), say: t => toast(t), deploy: () => toast('The form for a new site opens here'),
    filter: k => { S.filter = k; }, sort: k => { S.sort = k; }, clear: () => { S.filter = 'all'; S.query = ''; }, server: k => { S.server = k; S.open = ''; }, open: k => { S.open = S.open === k ? '' : k; }, range: k => { S.range = k; }, peek: n => { S.peek = S.peek === n ? '' : n; S.fresh = true; },
    toggle: id => { const [a, b] = id.split('.'), all = a === 'to' ? ALERTS.to : ALERTS.when.flatMap(x => x[1]), r = all.find(x => x.id === b); r.on = !r.on; S.dirty = true; },
    test: n => toast('Test sent to ' + n), save: () => { S.dirty = false; CLEAN = JSON.stringify(ALERTS); toast('Alert settings saved'); }, undo: () => { S.dirty = false; Object.assign(ALERTS, JSON.parse(CLEAN)); toast('Changes undone'); },
    theme: k => { S.theme = k; store.set('theme', k); }, look: k => { S.look = k; S.peek = ''; store.set('look', k); wear(); }, find: () => openFinder()
};
document.addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) { if (S.open && !e.target.closest('.menu')) { S.open = ''; draw(); } return; }
    const [name, ...rest] = b.dataset.act.split(':');
    if (name !== 'open' && name !== 'server') S.open = '';
    ACTS[name](rest.join(':')); if (!S.busy[rest[0]]) draw();
});
document.addEventListener('input', e => {
    if (e.target.id === 'q') { S.query = e.target.value.trim(); draw(); return; }
    if (e.target.id === 'fq') { listFinder(); return; }
    if (e.target.matches('[data-dirty]') && !S.dirty) { S.dirty = true; const bar = document.createElement('div'); bar.innerHTML = saveBar(); document.querySelector('[data-save]')?.replaceChildren(...bar.children); }
});
document.addEventListener('keydown', e => {
    const typing = e.target.closest('input, textarea');
    if ((e.key === '/' && !typing) || (e.key.toLowerCase() === 'k' && (e.ctrlKey || e.metaKey))) { e.preventDefault(); openFinder(); }
    if (e.key === 'Escape' && (S.open || S.peek) && !document.querySelector('dialog[open]')) { S.open = ''; S.peek = ''; draw(); }
    const row = e.target.closest('[data-row]');
    if (row && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { const all = [...document.querySelectorAll('[data-row]')]; e.preventDefault(); all[all.indexOf(row) + (e.key === 'ArrowDown' ? 1 : -1)]?.focus(); }
});

// Find anything: pages, sites with their two most used actions, settings.
function openFinder() {
    const d = document.getElementById('finder'); d.innerHTML = `<label class="search big">${icon('find')}<span class="sr">Find anything</span><input id="fq" type="search" placeholder="A site, a page or a setting" autocomplete="off" spellcheck="false"></label><div id="fl"></div>`;
    listFinder(); d.showModal(); d.onclick = e => { if (e.target === d || e.target.closest('a')) d.close(); };
    d.onkeydown = e => { const all = [...d.querySelectorAll('a')], i = all.indexOf(document.activeElement); if (e.key === 'Enter' && i < 0) { e.preventDefault(); all[0]?.click(); } if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); (all[i + (e.key === 'ArrowDown' ? 1 : -1)] || document.getElementById('fq')).focus(); } };
}
function listFinder() {
    const q = document.getElementById('fq').value.trim().toLowerCase(), has = t => t.toLowerCase().includes(q);
    const part = (title, list) => list.length ? `<section><h3>${title}</h3>${list.join('')}</section>` : '';
    const html = part('Sites', SITES.filter(s => q ? has(s.name) : broken(s)).slice(0, 6).map(s => go('service/' + s.name, `<span>${s.name}</span><small>${s.server}</small>${s.status === 'running' && !s.deployOk ? state('warn', 'Update failed') : state(...word(s))}`))) + part('Pages', PAGES.filter(p => has(p[1])).map(p => go(p[0], icon(p[2], 16) + `<span>${p[1]}</span>`))) + part('Settings', SETTINGS.flatMap(g => g[1]).filter(n => q && has(n)).map(n => go('settings/' + encodeURIComponent(n), icon('gear', 16) + `<span>${esc(n)}</span>`)));
    document.getElementById('fl').innerHTML = html || `<p class="quiet">Nothing is called “${esc(q)}”. Try another word.</p>`;
}

// ── drawing ─────────────────────────────────────────────────
let here = location.hash;            // kept here: the address bar of a shared page does not carry it
function goTo(to) { here = to; read(); draw(); scrollTo(0, 0); }
function read() {
    const [page = 'overview', a = '', b = ''] = here.replace(/^#\//, '').split('/').map(decodeURIComponent);
    S.page = page || 'overview'; S.open = ''; S.peek = ''; S.hour = null; S.fresh = true;
    if (page === 'service') { S.site = site(a) ? a : 'shop'; S.tab = TABS.some(t => t[0] === b) ? b : 'overview'; }
    if (page === 'settings') S.section = a || (phone() ? '' : 'Alerts');
}
function wear() { document.documentElement.dataset.look = S.look; for (const l of document.querySelectorAll('link[data-for]')) l.disabled = l.dataset.for !== S.look; }
function draw() {
    const root = document.getElementById('app'), on = document.activeElement, id = on && root.contains(on) ? on.id : '', at = on && id && on.selectionStart, key = on && root.contains(on) ? on.dataset.act || on.getAttribute('href') : '';
    const scrolls = Object.fromEntries([...root.querySelectorAll('[data-scroll]')].map(x => [x.dataset.scroll, x.scrollTop]));
    document.documentElement.dataset.theme = dark() ? 'dark' : 'light';
    document.title = (S.page === 'service' ? S.site : (PAGES.find(p => p[0] === S.page) || [, 'Overview'])[1]) + ' · ATS Monitor';
    root.innerHTML = LOOKS[S.look].draw();
    root.classList.toggle('fresh', S.fresh); S.fresh = false;
    for (const x of root.querySelectorAll('[data-scroll]')) x.scrollTop = scrolls[x.dataset.scroll] || 0;
    const back = id ? document.getElementById(id) : key ? [...root.querySelectorAll('[data-act],a')].find(x => (x.dataset.act || x.getAttribute('href')) === key) : null;
    if (back) { back.focus({ preventScroll: true }); if (at != null && id) try { back.setSelectionRange(at, at); } catch { /* not a text box */ } }
    root.querySelector('.tabs [aria-selected=true]')?.scrollIntoView({ block: 'nearest', inline: 'center' });
    LOOKS[S.look].after?.(root);
    const bar = document.getElementById('pick');
    if (bar) bar.innerHTML = `<b>Look</b>${Object.entries(LOOKS).map(([k, l], i) => act('look:' + k, `<span>${i + 1}</span> ${l.name}`, '', `aria-pressed="${S.look === k}"`)).join('')}<span class="push"></span>${act('theme:' + (dark() ? 'light' : 'dark'), dark() ? 'Light' : 'Dark')}`;
}
document.addEventListener('click', e => { const a = e.target.closest('a[href^="#/"]'); if (a) { e.preventDefault(); goTo(a.getAttribute('href')); } });
let wide = innerWidth > 760; addEventListener('resize', () => { if (wide !== innerWidth > 760) { wide = !wide; read(); draw(); } });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
function begin() { if (!LOOKS[S.look]) S.look = 'bench'; if (params.has('shot')) document.documentElement.classList.add('shot'); wear(); read(); draw(); }
