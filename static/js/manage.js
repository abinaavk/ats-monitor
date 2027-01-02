'use strict';

// Services page: service list, service panel, deploy, host settings and the Cloudflare panel.
// Talks to /api/manage/* (manage_api.py). Relies on esc() and stamp() from main.js.
// Everything lives inside this IIFE so it cannot collide with main.js / docker.js globals.
(() => {

const API = '/api/manage';
const $ = id => document.getElementById(id);
const qs = (sel, root = document) => root.querySelector(sel);
const qsa = (sel, root = document) => [...root.querySelectorAll(sel)];
const POLL_MS = 10000;
const DEPS_MS = 10 * 60000;          // the host's tools start eight programs to answer, and change when someone installs one (which asks again)
const HOST_RE = /^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/i;
const NAME_RE = /^[A-Za-z0-9_-]{1,64}$/;
const ENVKEY_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;
const BRANCH_RE = /^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$/;
const DEFAULT_LIMITS = { workers: [1, 32], max_memory_mb: [64, 65536], cpu_quota: [5, 800] };

const mg = {
    usage: {}, statsGlobal: null,
    loaded: false, loading: false, err: null, last: 0, depsAt: 0,
    services: [], all: [], settings: null, deps: null, docker: null,
    jobs: new Map(),            // id -> tracked job (running ones are polled)
    history: [],                // recent job summaries from /jobs
    filter: 'all', runtime: 'all', query: '', sort: { key: 'dep', dir: -1 },      // newest deploy first; never deployed last
    sig: ''
};

// ── API ─────────────────────────────────────────────────────
async function call(method, path, json) {
    const o = { method, headers: {} };
    if (method !== 'GET') {
        o.headers['X-Requested-With'] = 'ats-monitor';
        if (json !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(json); }
    }
    try {
        const r = await fetch(API + path, o);
        if (r.status === 401) { window.atsToLogin(); return { ok: false, error: 'Signed out', code: 'unauthorized' }; }
        const d = await r.json().catch(() => null);
        if (!d) return { ok: false, error: 'Unexpected response (HTTP ' + r.status + ')', code: 'http', status: r.status };
        // Every ATS answer is {ok: true, data} or {ok: false, error}; anything else (an older server, a proxy page) is an error, not success.
        if (d.ok === true && d.data && d.data.pending && method !== 'GET') return pendingAnswer(d.data, startsJob(method, path, json));
        if (!r.ok || d.ok !== true) return { ...d, ok: false, status: r.status, error: d.error || (r.ok ? 'Unexpected response from the server.' : 'HTTP ' + r.status) };
        return { ok: true, data: d.data, status: r.status };
    } catch {
        return { ok: false, error: 'The monitor did not respond (network error)', code: 'network' };
    }
}
// Requests that are answered with a job on every server. The others are normally done at once; when one is not (the connection to the
// server was lost, or it is not connected at all), the Monitor answers with a job as well (docs/jobs.md).
const JOB_REQUESTS = /^(POST \/services(\/[^/]+\/(redeploy|build|rollback|webhook\/test|tests(\/[^/]+\/update)?))?|DELETE \/services\/[^/]+(\/tests\/[^/]+)?|POST \/backups(\/restore|\/verify)?|POST \/dependencies\/install|PUT \/cloudflare\/config|POST \/cloudflare\/restore|POST \/tunnels(\/setup|\/[^/]+\/(action|server|move))?|DELETE \/tunnels\/[^/]+)$/;
const startsJob = (method, path, json) => JOB_REQUESTS.test(method + ' ' + path.split('?')[0]) || (/\/action$/.test(path) && /^\/services/.test(path) && !['start', 'stop', 'restart'].includes(json && json.action)) || /^\/databases\//.test(path);
const GIVE_UP = 20000;          // a server that has been gone for this long: the job is shown above the list, and the form is free again
function pendingAnswer(data, asJob) {
    if (asJob) return { ok: true, data, status: 202 };
    const j = trackJob(data.job_id, data.op, data.name);
    if (data.status) { j.phase = data.status; j.note = data.note || ''; }
    const since = Date.now();
    j.quiet = true;
    return new Promise(resolve => {
        const look = () => {
            const over = j.status !== 'running';
            if (!over && !['waiting', 'confirm'].includes(j.phase) && !(j.phase === 'lost' && Date.now() - since > GIVE_UP)) return;
            j.subs.delete(look);
            if (over) { resolve(j.status === 'done' ? { ok: true, data: (j.result && j.result.data) || {}, status: 200 } : { ok: false, ...(j.result || {}), error: (j.result && j.result.error) || 'It failed' }); return; }
            j.quiet = false;
            renderJobStrip();
            resolve({ ok: false, code: 'waiting', error: j.note || 'The server is not connected. This is done when it is back.' });
        };
        j.subs.add(look); look();
    });
}
const GET = p => call('GET', p);
const POST = (p, j = {}) => call('POST', p, j);
const PUT = (p, j) => call('PUT', p, j);
const PATCH = (p, j) => call('PATCH', p, j);
const DEL = (p, j) => call('DELETE', p, j);
const svcPath = (name, rest = '') => '/services/' + encodeURIComponent(name) + rest;

// ── formatting ──────────────────────────────────────────────
const num = v => (v == null || v === '' ? '—' : String(v));
function fmtBytes(n) {
    if (n == null) return '—';
    const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0, v = Number(n);
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return (i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)) + ' ' + u[i];
}
function fmtMem(mb) { if (mb == null || mb === '' || !Number.isFinite(+mb)) return '—'; mb = +mb; return mb >= 1024 && mb % 1024 === 0 ? (mb / 1024) + ' GB' : mb + ' MB'; }
// ATS's database stamps rows with SQLite CURRENT_TIMESTAMP: UTC, written without a zone ("2026-12-10 09:30:00"). A browser reads a
// zoneless time as LOCAL time, so in India every deploy looked 5 h 30 min older than it was (and the Overview, which already read
// it as UTC, disagreed with this page). Times with a zone (the Monitor's jobs: "...+00:00") are read as they are.
function tsOf(value) {
    if (value == null || value === '') return NaN;
    if (typeof value === 'number') return value < 1e11 ? value * 1000 : value;          // epoch seconds or milliseconds
    const text = String(value).trim();
    const sqlite = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(text) && text.includes(' ');
    return new Date(sqlite ? text.replace(' ', 'T') + 'Z' : text).getTime();
}
function fmtAgo(iso) {
    if (!iso) return 'never';
    const t = tsOf(iso);
    if (isNaN(t)) return String(iso);
    const s = Math.max(0, Math.round((Date.now() - t) / 1000));
    if (s < 45) return 'just now';
    if (s < 3600) return Math.round(s / 60) + 'm ago';
    if (s < 86400) return Math.round(s / 3600) + 'h ago';
    if (s < 86400 * 30) return Math.round(s / 86400) + 'd ago';
    return new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function fmtDate(iso) {
    const d = new Date(tsOf(iso));
    return isNaN(d) ? String(iso || '—') : d.toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}
function fmtUptime(s) {
    s = Math.max(0, Math.round(s || 0));
    const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    return d ? d + 'd ' + h + 'h' : h ? h + 'h ' + m + 'm' : m ? m + 'm' : s + 's';
}
function fmtDur(s) { return s == null ? '' : s >= 60 ? Math.floor(s / 60) + 'm ' + Math.round(s % 60) + 's' : Math.round(s * 10) / 10 + 's'; }
function repoShort(url) {
    return String(url || '').replace(/^ats-app:/, 'App store: ').replace(/^https?:\/\/(?:[^@/]*@)?/, '').replace(/^git@([^:]+):/, '$1/').replace(/\.git$/, '');
}
const RT = { python: 'Python', node: 'Node', static: 'Static site', docker: 'Docker', compose: 'Docker Compose' };
const rtBadge = r => `<span class="mg-rt">${esc(RT[r] || r || '—')}</span>`;

function stInfo(s) {
    switch (s.status) {
        case 'active': return s.healthy === false ? ['warn', 'Unhealthy'] : ['ok', 'Running'];
        case 'activating': return ['warn', 'Starting'];
        case 'failed': return ['bad', 'Failed'];
        case 'inactive': return ['off', 'Stopped'];
        default: return ['off', 'Unknown'];
    }
}
const stHtml = s => { const [c, l] = stInfo(s); return `<span class="mg-st ${c}">${l}</span>`; };
const groupOf = s => (s.status === 'active' || s.status === 'activating') ? 'running' : s.status === 'failed' ? 'failed' : 'stopped';
const needsAttention = s => s.status === 'failed' || (s.status === 'active' && s.healthy === false);
const isRunning = s => s && (s.status === 'active' || s.status === 'activating');
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

// ── toast (popover => stays above open modal dialogs) ───────
let toastTimer = null;
function toast(msg, bad) {
    const el = $('mgToast');
    el.textContent = msg;
    el.classList.toggle('bad', !!bad);
    el.hidden = false;
    if (el.showPopover) { try { el.hidePopover(); } catch { /* not open */ } try { el.showPopover(); } catch { /* unsupported */ } }
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; try { el.hidePopover(); } catch { /* ignore */ } }, bad ? 8000 : 3200);
}

function copyText(text, what) {
    const done = () => toast((what || 'Value') + ' copied');
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, () => legacyCopy(text, done));
    } else legacyCopy(text, done);
}
function legacyCopy(text, done) {
    const t = document.createElement('textarea');
    t.value = text; t.setAttribute('readonly', ''); t.style.cssText = 'position:fixed;top:0;opacity:0';
    document.body.appendChild(t); t.select();
    try { document.execCommand('copy'); done(); } catch { toast('Copy failed', true); }
    t.remove();
}

// ── dialog helpers ──────────────────────────────────────────
const openDlg = d => { if (!d.open) d.showModal(); };
const closeDlg = d => { if (d.open) d.close(); };
document.addEventListener('click', e => {
    const dlg = e.target.closest('dialog.mg-panel, dialog.mg-wide, dialog.mg-confirm');
    if (!dlg) return;
    if (e.target.closest('[data-close]')) { closeDlg(dlg); }
});
// the service panel is a drawer: a click on its backdrop closes it (forms in other dialogs must not)
$('mgPanel').addEventListener('click', e => { if (e.target === $('mgPanel')) requestClosePanel(); });

// on phones the visual viewport shrinks when the keyboard opens; keep sheets inside it
function syncSheets() {
    const vv = window.visualViewport;
    const r = document.documentElement.style;
    if (!vv) return;
    r.setProperty('--mg-vh', vv.height + 'px');
    r.setProperty('--mg-vt', vv.offsetTop + 'px');
}
if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncSheets);
    window.visualViewport.addEventListener('scroll', syncSheets);
}
syncSheets();
document.addEventListener('focusin', e => {
    if (!e.target.matches('input, textarea, select') || !e.target.closest('dialog.mg-panel, dialog.mg-wide')) return;
    const vv = window.visualViewport;
    if (vv && vv.height < window.innerHeight * 0.8) setTimeout(() => e.target.scrollIntoView({ block: 'center', behavior: 'smooth' }), 250);
});

// generic confirm. Resolves null when cancelled, else { checks: {id: bool} }.
function confirmDlg({ title, body, confirm = 'Confirm', danger = false, type = null, checks = [], cancel = 'Cancel', fields = [], validate = null }) {
    const d = $('mgConfirm');
    return new Promise(resolve => {
        let result = null;
        d.innerHTML = `<form method="dialog" id="mgConfirmForm" autocomplete="off">
            <div class="dk-dhead"><h2 id="mgConfirmTitle">${esc(title)}</h2></div>
            <div class="mg-cbody">
                <div class="mg-cmsg">${body || ''}</div>
                ${checks.map(c => `<label class="toggle-label mg-ccheck"><input type="checkbox" data-check="${esc(c.id)}"${c.checked ? ' checked' : ''}><span>${esc(c.label)}</span></label>`).join('')}
                ${fields.map((f, i) => `<div class="mg-f"><label for="mgcf-${i}">${esc(f.label)}</label><input class="filter-input" id="mgcf-${i}"${f.type === 'password' ? ' type="password"' : ''} data-field="${esc(f.id)}" value="${esc(f.value || '')}" spellcheck="false" autocapitalize="off" autocomplete="off"${f.inputmode ? ` inputmode="${f.inputmode}"` : ''}${i === 0 ? ' autofocus' : ''}></div>`).join('')}
                <p class="mg-form-err" id="mgConfirmErr" role="alert" hidden></p>
                ${type ? `<label class="mg-ctype" for="mgConfirmType">Type <b>${esc(type)}</b> to confirm</label>
                <input class="filter-input" id="mgConfirmType" autocomplete="off" autocapitalize="off" spellcheck="false" aria-describedby="mgConfirmTitle" autofocus>` : ''}
            </div>
            <div class="dk-form-actions">
                <button type="button" class="term-btn mg-lg" data-close${!type && danger && !fields.length ? ' autofocus' : ''}>${esc(cancel)}</button>
                <button type="submit" class="${danger ? 'dk-danger' : 'dk-primary'} mg-lg" id="mgConfirmGo"${type ? ' disabled' : ''}${!type && !danger && !fields.length ? ' autofocus' : ''}>${esc(confirm)}</button>
            </div></form>`;
        const go = qs('#mgConfirmGo', d), input = qs('#mgConfirmType', d);
        if (input) input.addEventListener('input', () => { go.disabled = input.value !== type; });
        qs('form', d).addEventListener('submit', e => {
            e.preventDefault();
            if (go.disabled) return;
            const values = Object.fromEntries(qsa('[data-field]', d).map(c => [c.dataset.field, c.value.trim()]));
            const checked = Object.fromEntries(qsa('[data-check]', d).map(c => [c.dataset.check, c.checked]));
            const problem = validate ? validate(values, checked) : '';
            if (problem) { const er = qs('#mgConfirmErr', d); er.textContent = problem; er.hidden = false; return; }
            result = { checks: checked, values };
            d.close();
        });
        d.addEventListener('close', () => resolve(result), { once: true });
        d.showModal();
    });
}

window.confirmDlg = confirmDlg;      // github.js asks before disconnecting

// ── error / empty / skeleton blocks ─────────────────────────
function errBlock(r, retry) {
    const bridge = r && (r.code === 'unreachable' || r.bridge);
    if (bridge) {
        const cmd = r.command ? `<dt>Configured command</dt><dd><code>${esc(r.command)} --api &lt;op&gt;</code></dd>` : '';
        const out = r.detail ? `<dt>Last output</dt><dd><pre class="mg-pre mg-pre-sm">${esc(r.detail)}</pre></dd>` : '';
        return `<div class="mg-state bad" role="alert">
            <h3>ats CLI not reachable</h3>
            <p>The monitor could not get an answer from the ats command line, so nothing can be listed or changed yet. ${esc(r.error || '')}</p>
            <dl class="mg-dl mg-dl-wide">${cmd}${out}</dl>
            <p class="mg-muted">Set <code>ATS_CLI</code> for the monitor and allow it in sudoers. Setup steps are in <code>docs/manage.md</code>.</p>
            ${retry ? `<div class="mg-state-act"><button class="term-btn mg-lg" data-act="${retry}">Retry</button></div>` : ''}
        </div>`;
    }
    if (r && r.code === 'not_configured') {
        return `<div class="mg-state bad" role="alert"><h3>ats is not configured on this host</h3>
            <p>${esc(r.error || 'Run the ats first-time setup, then reload this page.')}</p>
            ${retry ? `<div class="mg-state-act"><button class="term-btn mg-lg" data-act="${retry}">Retry</button></div>` : ''}</div>`;
    }
    return `<div class="mg-state bad" role="alert"><h3>Could not load this</h3><p>${esc((r && r.error) || 'Unknown error')}</p>
        ${retry ? `<div class="mg-state-act"><button class="term-btn mg-lg" data-act="${retry}">Retry</button></div>` : ''}</div>`;
}
const emptyBlock = (title, text, act) => `<div class="mg-state"><h3>${esc(title)}</h3>${text ? `<p>${text}</p>` : ''}${act ? `<div class="mg-state-act">${act}</div>` : ''}</div>`;
const skelRows = (n, cls = '') => Array.from({ length: n }, (_, i) => `<div class="mg-skel mg-skel-line ${cls}" style="width:${[92, 78, 86, 64, 80, 70][i % 6]}%"></div>`).join('');

// ═══════════════════════════════════════════════════════════
//   HEADER: dependencies, hints, running jobs
// ═══════════════════════════════════════════════════════════
const dockerState = () => {
    const dk = mg.docker, dep = mg.deps && mg.deps.docker, acc = mg.deps && mg.deps.docker_access;
    if (!dk && !dep) return null;
    const installed = dk ? !!dk.available : !!(dep && dep.ok);
    const access = dk ? !!dk.access : !!(acc && acc.ok);
    return { installed, access, usable: installed && access, version: (dk && dk.version) || (dep && dep.version) || '',
        hint: (dk && dk.hint) || (acc && acc.hint) || (dep && dep.hint) || '', installable: !!(dep && dep.installable) };
};
const dockerUsable = () => { const d = dockerState(); return !!(d && d.usable); };

$('mgToolsToggle').addEventListener('click', () => {
    document.querySelector('.nav-link[data-tab="settings"]')?.click();
    document.querySelector('[data-settings="general"]')?.click();
    setTimeout(() => $('stHostTools')?.scrollIntoView({ block: 'center', behavior: 'smooth' }), 150);
});

function renderDeps() {
    const box = $('mgDeps'), hints = $('mgHints');
    if (!mg.deps) {
        if (mg.err) { $('mgToolsToggle').hidden = true; box.innerHTML = '<span class="mg-muted">Host tool status is unavailable</span>'; hints.hidden = true; }
        return;
    }
    const d = mg.deps, dk = dockerState();
    const items = [
        ['git', d.git, true], ['docker', dk ? { ok: dk.usable, version: dk.version, hint: dk.hint || (dk.installed ? 'The service user cannot reach the Docker socket.' : 'Docker is not installed.'),
            label: dk.installed && !dk.access ? 'no access' : '', installable: !dk.installed && dk.installable } : null, false],
        ['cloudflared', d.cloudflared, true], ['node', d.node, false], ['rclone', d.rclone, false], ['docker-compose', d['docker-compose'], false]
    ];
    // Node.js is only worth a reminder where a service needs it.
    const missing = items.filter(([n, x]) => x && !x.ok && (!{ node: 1, 'docker-compose': 1 }[n] || mg.services.some(s => s.runtime === (n === 'node' ? n : 'compose'))));
    const required = missing.some(([, , req]) => req);
    $('mgToolsToggle').hidden = !missing.length || !!(window.ATS_ME && !window.ATS_ME.admin);          // whoever cannot install them need not read about them
    $('mgToolsToggle').innerHTML = `<span class="mg-dotx ${required ? 'bad' : 'warn'}" aria-hidden="true"></span>${missing.length} host tool${missing.length === 1 ? ' is' : 's are'} ${required ? 'missing' : 'not ready'}: ${missing.map(([n]) => esc(n)).join(', ')}<span class="mg-muted">${required ? ' · deployments may fail' : ' · optional'}</span><span class="mg-toolsline-go">Set up in Settings →</span>`;
    $('mgToolsToggle').classList.toggle('mg-warn', required);
    const hl = [];
    box.innerHTML = items.map(([name, x, required]) => {
        if (!x) return '';
        const cls = x.ok ? 'ok' : required ? 'fail' : 'warn';
        if (!x.ok && x.hint) hl.push(`<b>${esc(name)}</b> ${esc(x.hint)}`);
        const meta = x.ok ? (x.version ? esc(String(x.version).replace(/^v/, '')) : 'ok') : (x.label || (required ? 'missing' : 'optional, unavailable'));
        const install = !x.ok && x.installable ? ` <button class="term-btn mg-mini" data-act="dep-install" data-dep="${esc(name)}" aria-label="Install ${esc(name)} on this server">Install</button>` : '';
        return `<span class="pill ${cls}" role="listitem" tabindex="0" title="${esc(x.hint || (x.ok ? name + ' is available' : name + ' is not available'))}">${esc(name)} <span class="mg-pill-v">${meta}</span>${install}</span>`;
    }).join('');
    hints.hidden = !hl.length;
    hints.innerHTML = hl.map(h => `<p>${h}</p>`).join('');
}

// Where an unfinished job is: 'running', 'queued' (behind another one on the server), 'waiting' (for the server to connect), 'confirm' (it
// waited long and wants another yes) or 'lost' (it goes on there, but the server cannot be asked now).
const UNFINISHED = ['running', 'queued', 'waiting', 'confirm'];
const PHASES = { queued: 'waits for its turn', waiting: 'waits for the server to connect', confirm: 'needs your yes again', lost: 'the server is not connected, the work goes on there' };
const phaseText = j => PHASES[j.phase] || '';
const phaseButtons = j => (j.phase === 'confirm' ? `<button class="term-btn" data-act="job-confirm" data-job="${esc(j.id)}">Do it now</button>` : '') +
    (['queued', 'waiting', 'confirm'].includes(j.phase) ? `<button class="term-btn" data-act="job-cancel" data-job="${esc(j.id)}">Cancel</button>` : '');
async function answerJob(id, act) {
    const j = mg.jobs.get(id);
    if (!j) return;
    const r = act === 'job-cancel' ? await DEL('/jobs/' + id) : await POST('/jobs/' + id + '/confirm');
    if (!r.ok) toast(r.error, true);
    clearTimeout(j.timer);
    pollJob(j);
}

function renderJobStrip() {
    const box = $('mgJobs');
    const run = [...mg.jobs.values()].filter(j => j.status === 'running');
    box.hidden = !run.length;
    box.innerHTML = run.map(j => {
        const cur = [...j.steps].reverse().find(s => s.state === 'start');
        const say = phaseText(j) || (cur ? stepLabel(cur.id, j.op) : '');
        return `<div class="mg-job-pill">${j.phase === 'running' ? '<span class="mg-spin" aria-hidden="true"></span>' : ''}<span title="${esc(j.note || '')}"><b>${esc(jobLabel(j))}</b> ${esc(j.name)}${say ? ' <span class="mg-muted">· ' + esc(say) + '</span>' : ''}</span>${phaseButtons(j)}
            <button class="term-btn" data-act="job-view" data-job="${esc(j.id)}">View</button></div>`;
    }).join('');
}

// ═══════════════════════════════════════════════════════════
//   SERVICE LIST
// ═══════════════════════════════════════════════════════════
const COLS = [['status', 'Status'], ['name', 'Service'], ['runtime', 'Runtime'], ['domain', 'Domain'], ['port', 'Port'], ['usage', 'Use of limits'], ['dep', 'Last deploy'], ['auto', 'Updates']];
const ST_ORDER = { failed: 0, activating: 1, active: 2, inactive: 3, unknown: 4 };

function sortVal(s, k) {
    switch (k) {
        case 'status': return ST_ORDER[s.status] ?? 9;
        case 'dep': return s.last_deploy ? tsOf(s.last_deploy.timestamp) || 0 : 0;
        case 'auto': return s.auto_update ? 1 : 0;
        case 'usage': { const u = mg.usage[s.name]; return u ? -(u.cpu || 0) : 1; }
        default: return s[k] == null ? '' : s[k];
    }
}

function visibleServices() {
    const q = mg.query.toLowerCase();
    const rows = mg.services.filter(s =>
        (mg.filter === 'all' || (mg.filter === 'attention' ? needsAttention(s) : groupOf(s) === mg.filter)) &&
        (mg.runtime === 'all' || s.runtime === mg.runtime) &&
        (!q || [s.name, s.domain, s.repo_url, s.port, s.runtime, s.branch].join(' ').toLowerCase().includes(q)));
    const { key, dir } = mg.sort;
    rows.sort((a, b) => {
        const x = sortVal(a, key), y = sortVal(b, key);
        const c = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
        return c ? c * dir : a.name.localeCompare(b.name);      // ties (e.g. never deployed) always A→Z, whichever direction
    });
    return rows;
}

function renderChips() {
    const c = { all: mg.services.length, attention: mg.services.filter(needsAttention).length, running: 0, stopped: 0, failed: 0 };
    mg.services.forEach(s => { c[groupOf(s)]++; });
    const chip = (k, l, tone) => `<button class="dk-chip${mg.filter === k ? ' active' : ''}${tone && c[k] ? ' ' + tone : ''}" data-filter="${k}" aria-pressed="${mg.filter === k}">${l} <b>${c[k]}</b></button>`;
    $('mgChips').innerHTML = chip('all', 'All') + chip('attention', 'Needs attention', 'mg-chip-warn') + chip('running', 'Running') + chip('stopped', 'Stopped') + chip('failed', 'Failed', 'mg-chip-bad');
}

// Live CPU and memory per service (the list used to show only the configured limits).
function usageCell(s) {
    const u = mg.usage[s.name];
    if (!u) return `<span class="mg-muted">${s.status === 'active' ? 'no samples yet' : '—'}</span>`;
    const memPct = s.max_memory_mb ? Math.min(100, (u.ram_mb || 0) / s.max_memory_mb * 100) : 0;
    const cpuPct = s.cpu_quota ? Math.min(100, (u.cpu || 0) / s.cpu_quota * 100) : 0;
    const tone = p => p >= 90 ? 'bad' : p >= 75 ? 'warn' : '';
    const detail = `CPU ${(Math.round((u.cpu || 0) * 10) / 10)}% of its ${s.cpu_quota}% limit · memory ${Math.round(u.ram_mb || 0)} of ${fmtMem(s.max_memory_mb)}` +
        (u.at ? ` · sampled ${fmtAgo(u.at)}` : '');
    // One compact meter (CPU over memory, each against the service's own limit); the figures are in the tooltip.
    return `<div class="mg-meter" role="img" aria-label="${esc(detail)}" title="${esc(detail)}">
        <span class="mg-meter-bars"><i class="${tone(cpuPct)}" style="--w:${cpuPct.toFixed(1)}%"></i><i class="${tone(memPct)}" style="--w:${memPct.toFixed(1)}%"></i></span>
        <span class="mg-meter-v num">${Math.round(Math.max(cpuPct, memPct))}%</span></div>`;
}

function renderSummary() {
    const box = $('svcSummary');
    if (!box) return;
    if (!mg.loaded) { box.innerHTML = ''; return; }
    // How many run, stopped or failed is on the filters beside this; here stands only what they do not say.
    const g = mg.statsGlobal || {}, n = (count, word) => `<span><b>${num(count)}</b> ${word}${count === 1 ? '' : 's'}</span>`;
    const rate = g.deployment_success_rate, tone = rate >= 90 ? 'ok' : rate >= 70 ? 'warn' : 'bad';
    box.innerHTML = (g.total_deployments != null ? n(g.total_deployments, 'deploy') : '') + (g.total_deployments ? `<span class="${tone}"><b>${num(rate)}%</b> succeeded</span>` : '') +
        (g.total_backups != null ? n(g.total_backups, 'backup') : '');
}

function lastDeployCell(s) {
    const d = s.last_deploy;
    if (!d) return '<span class="mg-muted">never</span>';
    const cls = d.status === 'success' ? 'ok' : d.status === 'failed' ? 'bad' : 'warn';
    return `<span class="mg-dep ${cls}" title="${esc(d.status + (d.duration_seconds != null ? ', took ' + fmtDur(d.duration_seconds) : '') + ', ' + fmtDate(d.timestamp))}">${esc(fmtAgo(d.timestamp))}</span>`;
}

const copiesOf = name => mg.all.filter(s => s.test_copy_of === name).length;
const copiesChip = s => { const n = copiesOf(s.name); return n ? `<button class="mg-copies" data-service-tab="tests">${n === 1 ? '1 test copy' : n + ' test copies'}</button>` : ''; };

function rowHtml(s) {
    const link = s.domain ? `<a href="https://${esc(s.domain)}" target="_blank" rel="noopener noreferrer" class="mg-dom" title="Open ${esc(s.domain)}">${esc(s.domain)}</a>` : '<span class="mg-muted">none</span>';
    return `<tr class="mg-row${needsAttention(s) ? ' mg-attention' : ''}" data-name="${esc(s.name)}">
        <td class="c-status" data-label="Status">${stHtml(s)}</td>
        <td class="c-name" data-label="Service"><button class="mg-name" data-open="${esc(s.name)}" aria-label="Open ${esc(s.name)}">${esc(s.name)}</button><span class="mg-sub">${esc(repoShort(s.repo_url))} · ${esc(s.branch)}</span>${copiesChip(s)}</td>
        <td class="c-rt" data-label="Runtime">${rtBadge(s.runtime)}</td>
        <td class="c-dom" data-label="Domain">${link}</td>
        <td class="c-port" data-label="Port">${num(s.port)}</td>
        <td class="c-res c-usage" data-label="Usage">${usageCell(s)}</td>
        <td class="c-dep" data-label="Last deploy">${lastDeployCell(s)}</td>
        <td class="c-auto" data-label="Updates">${s.auto_update ? '<span class="mg-auto on" title="Redeploys on every push to the tracked branch">auto</span>' : '<span class="mg-auto" title="Updates only when you trigger them">manual</span>'}</td>
        <td class="c-quick"><button class="term-btn" data-service-tab="logs" aria-label="View logs for ${esc(s.name)}">Logs</button><button class="term-btn" data-service-tab="config" aria-label="Edit configuration and resources for ${esc(s.name)}">Configure</button></td>
    </tr>`;
}

function renderList() {
    const el = $('mgList');
    if (!mg.loaded && !mg.err) {
        el.innerHTML = `<div class="mg-tablewrap" aria-busy="true">${Array.from({ length: 5 }, () => '<div class="mg-skel-row"><span class="mg-skel" style="width:9%"></span><span class="mg-skel" style="width:22%"></span><span class="mg-skel" style="width:8%"></span><span class="mg-skel" style="width:24%"></span><span class="mg-skel" style="width:12%"></span></div>').join('')}</div>`;
        return;
    }
    if (mg.err && !mg.loaded) { $('mgChips').innerHTML = ''; el.innerHTML = errBlock(mg.err, 'retry'); return; }
    renderChips();
    const rows = visibleServices();
    const filtered = mg.filter !== 'all' || mg.runtime !== 'all' || !!mg.query;
    $('mgResultCount').textContent = `${rows.length} of ${mg.services.length} services`;
    $('mgClearFilters').hidden = !filtered;
    renderSummary();
    const banner = mg.err ? `<div class="mg-note bad" role="alert">Last refresh failed: ${esc(mg.err.error)}. Showing the previous data. <button class="mg-link" data-act="retry">Retry</button></div>` : '';
    if (!mg.services.length) {
        el.innerHTML = banner + emptyBlock('No services yet', window.ATS_ME?.admin === false ? 'An administrator has not given you a service on this server.' : 'Deploy a service from a Git repository. The monitor will pick it up here once ats has created it.',
            '<button class="dk-primary mg-lg" data-act="deploy">Deploy service</button>');
        return;
    }
    if (!rows.length) {
        el.innerHTML = banner + emptyBlock('No services match', 'Nothing matches the current search and filters.', '<button class="term-btn mg-lg" data-act="clear-filters">Clear filters</button>');
        return;
    }
    const th = COLS.map(([k, l]) => `<th scope="col" class="c-${k === 'runtime' ? 'rt' : k === 'domain' ? 'dom' : k}" aria-sort="${mg.sort.key === k ? (mg.sort.dir > 0 ? 'ascending' : 'descending') : 'none'}"><button class="mg-th" data-sort="${k}">${l}<i aria-hidden="true">${mg.sort.key === k ? (mg.sort.dir > 0 ? '&#9650;' : '&#9660;') : ''}</i></button></th>`).join('') + '<th scope="col" class="c-quick"><span class="sr-only">Shortcuts</span></th>';
    el.innerHTML = banner + `<div class="mg-tablewrap"><table class="mg-table"><thead><tr>${th}</tr></thead><tbody>${rows.map(rowHtml).join('')}</tbody></table></div>`;
}

// list toolbar + delegation
$('mgSearch').addEventListener('input', e => { mg.query = e.target.value.trim(); renderList(); });
$('mgSortSel').addEventListener('change', e => { mg.sort = { key: e.target.value, dir: e.target.value === 'dep' ? -1 : 1 }; renderList(); });
$('mgRuntime').addEventListener('change', e => { mg.runtime = e.target.value; renderList(); });
$('tab-manage').addEventListener('click', e => {
    const t = e.target;
    let b;
    if ((b = t.closest('[data-filter]'))) { mg.filter = b.dataset.filter; renderList(); qs(`[data-filter="${mg.filter}"]`, $('tab-manage'))?.focus({ preventScroll: true }); return; }
    if ((b = t.closest('[data-sort]'))) {
        const k = b.dataset.sort;
        mg.sort = { key: k, dir: mg.sort.key === k ? -mg.sort.dir : k === 'dep' ? -1 : 1 };      // Last deploy starts newest first
        renderList();
        qs(`[data-sort="${k}"]`, $('mgList'))?.focus();
        return;
    }
    if ((b = t.closest('[data-act]'))) {
        const a = b.dataset.act;
        if (a === 'retry') { fetchManage(true); return; }
        if (a === 'deploy') { openDeploy(); return; }
        if (a === 'clear-filters') { mg.filter = 'all'; mg.runtime = 'all'; mg.query = ''; $('mgSearch').value = ''; $('mgRuntime').value = 'all'; renderList(); $('mgSearch').focus({ preventScroll: true }); return; }
        if (a === 'job-view') { const j = mg.jobs.get(b.dataset.job); if (j) openJob(j); return; }
        if (a === 'job-cancel' || a === 'job-confirm') { b.disabled = true; answerJob(b.dataset.job, a); return; }
    }
    if (t.closest('a')) return;
    const row = t.closest('.mg-row');
    if (row) openPanel(row.dataset.name, t.closest('[data-service-tab]')?.dataset.serviceTab || 'overview');
});
$('mgDeployBtn').addEventListener('click', () => openDeploy());

// ── data loading (called from main.js refreshActive every 5 s, throttled to POLL_MS) ──
let depsRequest = null;
function loadDeps() {           // one request at a time: callers share the one already on its way
    return depsRequest || (depsRequest = (async () => {
        const r = await GET('/dependencies');
        if (r.ok) { mg.deps = r.data.dependencies; mg.docker = r.data.docker; mg.depsAt = Date.now(); renderDeps(); }
        else if (!mg.deps) renderDeps();
        return r;
    })().finally(() => { depsRequest = null; }));
}
let settingsRequest = null;
function loadSettings() {       // shared like loadDeps: the Services page prefetches it, the deploy dialog may ask again
    return settingsRequest || (settingsRequest = (async () => {
        const r = await GET('/settings');
        if (r.ok) mg.settings = r.data;
        return r;
    })().finally(() => { settingsRequest = null; }));
}

async function fetchManage(force) {
    if (mg.loading || (document.hidden && !force)) return;
    if (!force && mg.loaded && Date.now() - mg.last < POLL_MS) return;
    mg.loading = true;
    const first = !mg.loaded;
    if (first || force && mg.err) renderList();
    const statsReply = fetch('/api/stats').then(r => r.ok ? r.json() : null).catch(() => null);      // live usage + deploy totals
    if (first && !mg.settings) loadSettings();                     // ready before anyone clicks Deploy service
    const [svc, jobs] = await Promise.all([GET('/services'), GET('/jobs')]);
    const stats = await statsReply;
    if (stats && Array.isArray(stats.services)) {
        mg.usage = Object.fromEntries(stats.services.filter(x => x.trend && x.trend.length || x.live).map(x => [x.name, Object.assign({ at: x.sampled_at, live: x.live }, x.current_metrics || {})]));
        mg.statsGlobal = stats.global || null;
    }
    if (svc.ok) {
        mg.err = null; mg.loaded = true;
        mg.all = svc.data.services || [];
        mg.services = mg.all.filter(s => !s.test_copy_of);          // a test copy is shown with its service
        $('mgDeployBtn').disabled = false;
        if (!mg.settings) loadSettings();
        if (!mg.deps || force || Date.now() - mg.depsAt > DEPS_MS) loadDeps();
    } else {
        mg.err = svc;
        if (!mg.loaded) { renderDeps(); }
    }
    if (jobs.ok) {
        mg.history = jobs.data.jobs || [];
        mg.history.filter(j => UNFINISHED.includes(j.status) && !mg.jobs.has(j.id)).forEach(j => trackJob(j.id, j.op, j.name));
    }
    mg.last = Date.now();
    mg.loading = false;
    const sig = JSON.stringify([mg.all, mg.err && mg.err.error, mg.filter, mg.runtime, mg.sort, mg.history.map(j => j.id + j.status), mg.usage, mg.statsGlobal]);
    if (sig !== mg.sig || first) { mg.sig = sig; renderList(); }
    stamp();
    onListRefreshed();
}
window.fetchManage = fetchManage;
// What databases.js builds on: the same requests, jobs, messages and formats as this page.
window.mgKit = { testWords: t => testWords(t), pendingAnswer: (...a) => pendingAnswer(...a), phaseText: j => phaseText(j), phaseButtons: j => phaseButtons(j), answerJob: (...a) => answerJob(...a), UNFINISHED, GET, POST, PUT, PATCH, DEL, toast, copyText, trackJob: (...a) => trackJob(...a), openJob: (...a) => openJob(...a), jobLabel: j => jobLabel(j), errBlock, emptyBlock, skelRows, fmtBytes, fmtAgo, fmtDate, openDlg, closeDlg, envEditorHtml: (...a) => envEditorHtml(...a), readEnv: (...a) => readEnv(...a), bindEnv: (...a) => bindEnv(...a), domainFieldHtml: (...a) => domainFieldHtml(...a), bindDomain: (...a) => bindDomain(...a), loadSettings: () => loadSettings() };
window.openPanel = (name, tab) => openPanel(name, tab);           // Overview, Activity and the fleet open a service directly
window.mgReady = () => mg.loaded && !mg.err;                        // Settings asks before opening the host settings dialog
window.mgLoadDeps = () => loadDeps();                               // Settings → This server shows the host tools

// ═══════════════════════════════════════════════════════════
//   JOBS (deploy, update, backups ... run detached on the server)
// ═══════════════════════════════════════════════════════════
const STEP_LABELS = {
    tunnel: 'Make its own tunnel', clone: 'Clone repository', build: 'Dependencies and build', deps: 'Dependencies', compile: 'Build the app', unit: 'Systemd unit', cloudflare: 'Cloudflare route and DNS',
    start: 'Start service', health: 'Health check', fetch: 'Fetch source', restart: 'Restart service', stop: 'Stop service',
    archive: 'Archive files', checksum: 'Checksum', upload: 'Upload to Google Drive', verify: 'Verify', extract: 'Extract archive',
    backup: 'Backup', remove: 'Remove', deliver: 'Deliver test push', update: 'Run update',
    disable: 'Disable at boot', container: 'Remove container and image', files: 'Delete service files', backups: 'Delete backups', checkout: 'Check out the commit', recover: 'Put the previous version back', dns: 'DNS records',
    restore_test: 'Restore it in a place of its own and open it', fetch_backup: 'Get it from the Monitor', record: 'Remove from ATS', reload: 'Reload systemd', validate: 'Validate config', write: 'Write config file',
    sign_in: 'Start the sign-in', prepare: 'Update package lists', install: 'Install packages', enable: 'Start the service', access: 'Grant the service user access'
};
const DEPLOY_STEPS = ['clone', 'deps', 'compile', 'build', 'unit', 'cloudflare', 'start', 'health'];
// `files` is a step of deleting a service and of creating a tunnel: the job decides what it means.
const stepLabel = (id, op) => (id === 'files' && /^tunnels\./.test(op || '') && (op === 'tunnels.delete' ? 'Delete tunnel files' : 'Write tunnel files')) || (id === 'files' && op === 'databases.setup' && 'Create the data folder') || (id === 'start' && op === 'databases.setup' && 'Start PostgreSQL') || (id === 'swap' && (op === 'services.action' || op === 'services.build' ? 'Put the new version in place' : 'Put it in place')) || STEP_LABELS[id] || id.charAt(0).toUpperCase() + id.slice(1).replace(/[_-]/g, ' ');
const OP_LABELS = {
    'services.deploy': 'Deploying', 'services.redeploy': 'Redeploying', 'services.build': 'Building', 'services.delete': 'Deleting', 'services.action': 'Updating',
    'backups.create': 'Backing up', 'backups.restore': 'Restoring', 'webhook.test': 'Testing webhook', 'webhook.deliver': 'Deploying a push', 'deployments.rollback': 'Rolling back', 'backups.verify': 'Testing a backup of', 'backups.fetch': 'Getting a backup of', 'databases.backup.test': 'Testing a backup', 'databases.backup.fetch': 'Getting a backup of',
    'cloudflare.config.set': 'Saving Cloudflare config', 'cloudflare.config.restore': 'Restoring Cloudflare config', 'system.install': 'Installing',
    'tunnels.create': 'Creating tunnel', 'tunnels.setup': 'Setting up the tunnel', 'tunnels.delete': 'Deleting tunnel',
    'tunnels.server': 'Moving the server link to', 'tunnels.routes.move': 'Moving routes from',
    'store.install': 'Installing', 'store.update': 'Updating', 'private.set': 'Changing the sign-in of', 'preview.create': 'Making a test copy of', 'preview.update': 'Updating a test copy of', 'preview.delete': 'Deleting a test copy of', 'preview.extend': 'Keeping a test copy of',
    'background.save': 'Saving a job of', 'background.delete': 'Deleting a job of', 'background.action': 'Changing a job of',
    'services.config.set': 'Saving the settings of', 'webhook.set': 'Changing the webhook of', 'services.logs.clear': 'Clearing the logs of', 'operations.set': 'Saving the rules of', 'settings.set': 'Saving settings on',
    'ats.update.server': 'Updating', 'cloudflare.restart': 'Restarting', 'cloudflare.sync': 'Putting the routes in', 'tunnels.action': 'Changing tunnel', 'backups.delete': 'Deleting backup',
    'docker.pull': 'Pulling', 'docker.run': 'Creating container', 'docker.rm': 'Removing container', 'docker.rmi': 'Removing image', 'docker.volume': 'Removing volume', 'docker.network': 'Removing network',
    'docker.start': 'Starting container', 'docker.stop': 'Stopping container', 'docker.restart': 'Restarting container',
    'databases.setup': 'Setting up', 'databases.engine': 'Starting', 'databases.host': 'Changing the databases\' address to', 'databases.public': 'Changing outside access for',
    'databases.link': 'Linking', 'databases.unlink': 'Unlinking', 'databases.backup': 'Backing up', 'databases.restore': 'Restoring', 'databases.revive': 'Bringing back', 'databases.rewind': 'Rewinding', 'databases.rewind.set': 'Setting the rewind history of the', 'linux.updates.check': 'Looking for', 'linux.updates.install': 'Installing', 'linux.updates.restart': 'Restarting sites after', 'docker.tidy': 'Clearing', 'docker.tidy.set': 'Setting when to clear old data of', 'soon.set': 'Setting the "Back soon" page of',
    'databases.delete': 'Deleting database', 'databases.where.set': 'Saving where data lives for'
};
const JOB_NOUN = { 'store.install': 'Install', 'store.update': 'Update', 'private.set': 'Change of the sign-in', 'preview.create': 'Test copy', 'preview.update': 'Update of a test copy', 'preview.delete': 'Delete of a test copy', 'preview.extend': 'Change of a test copy', 'background.save': 'Change of a job', 'background.delete': 'Delete of a job', 'background.action': 'Change of a job', 'ats.update.server': 'Update', 'docker.pull': 'Pull', 'services.deploy': 'Deploy', 'services.redeploy': 'Redeploy', 'services.build': 'Build', 'services.delete': 'Delete', 'services.action': 'Update', 'backups.create': 'Backup', 'backups.restore': 'Restore', 'webhook.test': 'Webhook test', 'webhook.deliver': 'Push deploy', 'deployments.rollback': 'Rollback', 'backups.verify': 'Test restore', 'backups.fetch': 'Backup hand-over', 'databases.backup.test': 'Test restore', 'databases.backup.fetch': 'Backup hand-over',
    'system.install': 'Install', 'cloudflare.config.set': 'Config save', 'cloudflare.config.restore': 'Config restore',
    'tunnels.create': 'Tunnel creation', 'tunnels.setup': 'Tunnel setup', 'tunnels.delete': 'Tunnel delete',
    'tunnels.action': 'Tunnel start, stop or restart', 'tunnels.server': 'Server link move', 'tunnels.routes.move': 'Route move',
    'databases.setup': 'Setup', 'databases.engine': 'Start', 'databases.host': 'Change of address', 'databases.public': 'Change of outside access', 'databases.link': 'Link', 'databases.unlink': 'Unlink',
    'databases.backup': 'Backup', 'databases.restore': 'Restore', 'databases.revive': 'Restore', 'databases.rewind': 'Rewind', 'databases.rewind.set': 'Change of the rewind history', 'linux.updates.check': 'Look', 'linux.updates.install': 'Installation', 'linux.updates.restart': 'Restart', 'docker.tidy': 'Clearing', 'docker.tidy.set': 'Setting', 'soon.set': 'Change of the "Back soon" page', 'databases.delete': 'Delete', 'databases.where.set': 'Change of data location' };
const jobLabel = j => j.label || OP_LABELS[j.op] || j.op;

function trackJob(id, op, name, label) {
    let j = mg.jobs.get(id);
    if (j) { if (label) j.label = label; return j; }
    j = { id, op, name, label, status: 'running', phase: 'running', note: '', lines: [], steps: [], next: 0, result: null, subs: new Set(), timer: null, started: null, finished: null, done: false };
    mg.jobs.set(id, j);
    pollJob(j);
    renderJobStrip();
    return j;
}

async function pollJob(j) {
    const r = await GET('/jobs/' + j.id + '?since=' + j.next);
    if (j.status !== 'running') return;                 // answered while a cancel asked as well
    if (r.ok) {
        const d = r.data, open = UNFINISHED.includes(d.status);
        j.lines.push(...d.lines); j.next = d.next; if (d.steps.length || d.connected !== false) j.steps = d.steps;
        j.status = open ? 'running' : d.status === 'done' ? 'done' : 'failed'; j.end = d.status; j.note = d.note || '';
        j.phase = d.status === 'running' && d.connected === false ? 'lost' : d.status;
        j.result = d.result; j.started = d.started; j.finished = d.finished; j.op = d.op; j.name = d.name;
    } else if (r.code === 'notfound') {
        j.status = 'failed'; j.result = { ok: false, code: 'notfound', error: 'The job record is gone (it may have been cleaned up).' };
    }
    j.subs.forEach(fn => fn(j));
    renderJobStrip();
    if (j.status === 'running') j.timer = setTimeout(() => pollJob(j), r.ok && (j.phase === 'running' || j.phase === 'queued') ? 1000 : 2500);
    else onJobDone(j);
}

function onJobDone(j) {
    if (j.done) return;
    j.done = true;
    const ok = j.status === 'done';
    const noun = JOB_NOUN[j.op] || 'Operation';
    if (!j.quiet && !(ok && j.op.startsWith('background.'))) toast(ok ? `${noun} of ${j.op === 'system.install' && DEP_INFO[j.name] ? DEP_INFO[j.name][0] : j.name} finished` : j.end === 'cancelled' ? `${noun} of ${j.name} was cancelled` : `${noun} of ${j.name} failed: ${(j.result && j.result.error) || 'see the log'}`, !ok);
    renderJobStrip();
    fetchManage(true);
    afterJob(j);
    setTimeout(() => { if (j.status !== 'running') { mg.jobs.delete(j.id); mg.history.unshift({ id: j.id, op: j.op, name: j.name, status: j.status, started: j.started, finished: j.finished }); } }, 60000);
}

function jobStepsHtml(j, deploy) {
    let list = j.steps.slice();
    if (deploy) {
        const seen = new Set(list.map(s => s.id));
        const base = DEPLOY_STEPS.filter(id => !seen.has(id) && !['deps', 'compile'].includes(id) && !(id === 'build' && seen.has('deps'))).map(id => ({ id, state: 'pending' }));
        list = list.concat(base);
        list.sort((a, b) => (DEPLOY_STEPS.indexOf(a.id) + 99 * (DEPLOY_STEPS.indexOf(a.id) < 0)) - (DEPLOY_STEPS.indexOf(b.id) + 99 * (DEPLOY_STEPS.indexOf(b.id) < 0)));
    }
    if (!list.length) return `<li class="pending"><span class="mg-mk" aria-hidden="true"></span>${j.status === 'running' ? 'Waiting for the first step...' : 'No steps reported'}</li>`;
    return list.map(s => {
        const st = s.state === 'start' ? 'run' : s.state;
        const word = { run: 'running', done: 'done', fail: 'failed', pending: 'pending' }[st];
        return `<li class="${st}"><span class="mg-mk" aria-hidden="true"></span><span class="mg-sl">${esc(stepLabel(s.id, j.op))}</span><span class="mg-sw">${word}</span></li>`;
    }).join('');
}

function jobLogHtml(j) {
    const lines = j.lines.filter(l => l.t === 'log');
    if (!lines.length) return '<span class="mg-muted">Waiting for output...</span>';
    return lines.map(l => `<div class="${l.lvl === 'error' ? 'l-err' : l.lvl === 'warn' ? 'l-warn' : ''}">${esc(l.m)}</div>`).join('');
}

// compact inline job progress (backups tab, webhook tab)
function jobBoxHtml(j) {
    const running = j.status === 'running';
    const last = j.lines.filter(l => l.t === 'log').slice(-4);
    return `<div class="mg-jobbox ${running ? 'run' : j.status === 'done' ? 'ok' : 'bad'}">
        <div class="mg-jb-h"><span>${running ? '<span class="mg-spin" aria-hidden="true"></span>' : ''}<b>${esc(jobLabel(j))}</b> ${esc(j.name)}</span>
        <span class="mg-st ${running ? 'warn' : j.status === 'done' ? 'ok' : 'bad'}">${running ? 'Running' : j.status === 'done' ? 'Done' : 'Failed'}</span></div>
        <ol class="mg-steps mg-steps-h">${jobStepsHtml(j, false)}</ol>
        ${last.length ? `<pre class="mg-joblog mg-joblog-sm">${last.map(l => esc(l.m)).join('\n')}</pre>` : ''}
        ${!running && j.result && !j.result.ok ? `<p class="mg-form-err" role="alert">${esc(j.result.error)}</p>` : ''}
        <div class="mg-jb-f"><button class="term-btn" data-act="job-view" data-job="${esc(j.id)}">Full log</button></div>
    </div>`;
}

// What a test restore came to, in one sentence. Older ATS only checked the archive and says restore_tested: false.
const TEST_WORDS = { passed: 'It came back', incomplete: 'It came back, but something is missing', failed: 'It did not come back', untested: 'It could not be tested' };
const testWords = t => `${TEST_WORDS[t.state] || t.state}: ${t.message}${/[.!]$/.test(t.message) ? '' : '.'}`;
function resultSummary(j) {
    const d = (j.result && j.result.data) || {};
    switch (j.op) {
        case 'services.action': return d.message || 'Completed';
        case 'backups.create': return `${d.filename || 'Backup'} (${fmtBytes(d.size_bytes)}, ${d.location || 'local'})`;
        case 'backups.verify': case 'databases.backup.test': return d.message ? testWords(d) : 'The backup passed.';
        case 'backups.restore': return 'Backup restored and the service started again.';
        case 'webhook.test': return `${d.message || (d.ok ? 'Accepted' : 'Rejected')}${d.status ? ' (HTTP ' + d.status + ')' : ''}`;
        case 'services.delete': return 'Service deleted.';
        case 'preview.delete': return 'The test copy and its data are deleted. The live site was not touched.';
        case 'preview.update': return d.updated === false ? 'It already runs the newest version of its branch.' : 'The test copy runs the newest version of its branch.';
        case 'services.build': return d.restarted ? 'Built, and the service runs the new build.' : 'Built. The service is stopped; it uses the new build when you start it.';
        case 'system.install': return d.already ? `${d.name} was already installed.` : `${d.name} ${d.version ? '(' + d.version + ') ' : ''}was installed.`;
        case 'cloudflare.config.set': return d.restarted ? 'Saved, and cloudflared restarted with the new config.' : 'Saved. cloudflared was not restarted.';
        case 'cloudflare.config.restore': return d.restarted ? 'The earlier version was restored, and cloudflared restarted with it.' : 'The earlier version was restored. cloudflared was not restarted.';
        case 'tunnels.create': case 'tunnels.setup': return `Tunnel ${d.name || ''} is ${d.active ? 'running' : 'set up but not running'}${d.default ? ' and is the default for new services' : ''}.` + ((d.warnings || []).length ? ' ' + d.warnings.join(' ') : '');
        case 'tunnels.delete': return `Tunnel ${d.name || ''} deleted.` + ((d.warnings || []).length ? ' ' + d.warnings.join(' ') : '');
        case 'tunnels.action': return `The tunnel is ${d.active ? 'running' : 'stopped'}.`;
        case 'tunnels.server': case 'tunnels.routes.move': return [(d.moved || []).length ? `Moved: ${d.moved.join(', ')}.` : 'Nothing was moved.',
            (d.kept || []).length ? `Left where they were: ${d.kept.join(', ')}.` : ''].concat(d.warnings || []).filter(Boolean).join(' ');
        default: return 'Completed';
    }
}

// ── job dialog (any job; deploy gets the result card with URL + webhook secret) ──
const J = { job: null, sub: null, opts: {}, reveal: false };

function openJob(job, opts = {}) {
    if (J.job && J.sub) J.job.subs.delete(J.sub);
    J.job = job; J.opts = opts; J.reveal = false;
    const d = $('mgJob');
    d.innerHTML = `<div class="dk-dhead"><h2 id="mgJobTitle"></h2><span class="mg-st" id="mgJobSt"></span><button class="term-btn" data-close id="mgJobClose">Close</button></div>
        <div class="mg-jbody">
            <p class="mg-muted mg-jnote" id="mgJobNote"></p>
            <ol class="mg-steps" id="mgJobSteps" aria-label="Progress"></ol>
            <div class="mg-logbar"><span>Log</span><button class="mg-link" data-act="job-copylog">Copy log</button></div>
            <div class="mg-joblog" id="mgJobLog" tabindex="0" role="log" aria-label="Job output"></div>
            <div id="mgJobResult"></div>
        </div>`;
    J.sub = () => paintJob();
    job.subs.add(J.sub);
    paintJob(true);
    openDlg(d);
}

const isDeployOp = j => j.op === 'services.deploy' || j.op === 'services.redeploy';

function paintJob(first) {
    const j = J.job, d = $('mgJob');
    if (!j || !d.open && !first) return;
    const running = j.status === 'running';
    $('mgJobTitle').textContent = `${jobLabel(j)} ${j.name}`;
    const st = $('mgJobSt');
    st.className = 'mg-st ' + (running ? 'warn' : j.status === 'done' ? 'ok' : 'bad');
    st.textContent = running ? ({ queued: 'Queued', waiting: 'Waiting', confirm: 'Your yes', lost: 'Not connected' }[j.phase] || 'Running') : j.status === 'done' ? 'Done' : j.end === 'cancelled' ? 'Cancelled' : j.end === 'expired' ? 'Expired' : 'Failed';
    $('mgJobNote').innerHTML = !running ? '' : j.phase === 'running' ? 'This keeps running on the server if you close this window or the connection is lost.'
        : `${esc(j.note || (j.phase === 'queued' ? 'Another job for the same thing is running. This one starts after it.' : 'The server is not connected.'))} ${phaseButtons(j)}`;
    $('mgJobSteps').innerHTML = jobStepsHtml(j, isDeployOp(j));
    const log = $('mgJobLog');
    const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
    log.innerHTML = jobLogHtml(j);
    if (atEnd || first) log.scrollTop = log.scrollHeight;
    const had = $('mgJobResult').firstChild;
    $('mgJobResult').innerHTML = running ? '' : jobResultHtml(j);
    if (!running && !had) $('mgJobResult').scrollIntoView({ block: 'nearest' });
}

function jobResultHtml(j) {
    if (j.status !== 'done') {
        const r = j.result || {};
        return `<div class="mg-final bad" role="alert"><h3>${esc(jobLabel(j).replace(/ing$/, 'ing'))} failed</h3><p>${esc(r.error || 'The operation did not finish.')}</p>${/Install Node\.js for newer apps/.test(r.error || '') ? `<div class="mg-btnrow">${nodeInstallHtml()}</div>` : ''}
            <div class="mg-final-act">${J.opts.retry ? '<button class="dk-primary mg-lg" data-act="job-retry">Edit and retry</button>' : ''}<button class="term-btn mg-lg" data-close>Close</button></div></div>`;
    }
    const d = (j.result && j.result.data) || {};
    if (isDeployOp(j) && d.url && !d.webhook) {
        return `<div class="mg-final ok"><h3>${j.op === 'services.deploy' ? 'Deployed' : 'Redeployed'}</h3>
            <dl class="mg-dl mg-dl-wide">
                <dt>URL</dt><dd><a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.url)}</a></dd>
                <dt>Port</dt><dd>${esc(d.port)} <span class="mg-muted">${esc(RT[d.runtime] || d.runtime)}</span></dd>
            </dl>
            <p class="mg-muted">${j.op === 'services.deploy' ? 'The Monitor now adds the push webhook to the repository. The Git and webhook tab shows whether that worked.' : 'Pushes keep reaching it through the Monitor. Check the Git and webhook tab if the repository changed.'}</p>
            <div class="mg-final-act"><button class="dk-primary mg-lg" data-act="job-open" data-name="${esc(d.name || j.name)}">Open service</button><button class="term-btn mg-lg" data-close>Close</button></div></div>`;
    }
    if (isDeployOp(j) && d.webhook) {
        const mask = '&bull;'.repeat(20);
        return `<div class="mg-final ok"><h3>${j.op === 'services.deploy' ? 'Deployed' : 'Redeployed'}</h3>
            <dl class="mg-dl mg-dl-wide">
                <dt>URL</dt><dd><a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.url)}</a></dd>
                <dt>Port</dt><dd>${esc(d.port)} <span class="mg-muted">${esc(RT[d.runtime] || d.runtime)}</span></dd>
                <dt>Webhook URL</dt><dd class="mg-copyrow"><code>${esc(d.webhook.url)}</code><button class="term-btn" data-act="job-copy" data-v="url">Copy</button></dd>
                <dt>Webhook secret</dt><dd class="mg-copyrow"><code id="mgJobSecret">${J.reveal ? esc(d.webhook.secret) : mask}</code>
                    <button class="term-btn" data-act="job-reveal">${J.reveal ? 'Hide' : 'Reveal'}</button><button class="term-btn" data-act="job-copy" data-v="secret">Copy</button></dd>
            </dl>
            <p class="mg-muted">Add the webhook in GitHub under Settings, Webhooks: content type <code>application/json</code>, this secret, push events only. The secret is also available later on the service's Git and webhook tab.</p>
            <div class="mg-final-act"><button class="dk-primary mg-lg" data-act="job-open" data-name="${esc(d.name || j.name)}">Open service</button><button class="term-btn mg-lg" data-close>Close</button></div></div>`;
    }
    if (j.op === 'preview.create' && d.url) {
        return `<div class="mg-final ok"><h3>The test copy is ready</h3>
            <dl class="mg-dl mg-dl-wide"><dt>Address</dt><dd><a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.url)}</a></dd><dt>Deletes itself</dt><dd>${esc(fmtDate(new Date(d.expires * 1000).toISOString()))}</dd></dl>
            <p class="mg-muted">Anyone with the address can open it. A new address can take a minute to work everywhere.</p>
            <div class="mg-final-act"><a class="dk-primary mg-lg" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">Open it</a><button class="term-btn mg-lg" data-close>Close</button></div></div>`;
    }
    const notes = Array.isArray(d.warnings) ? d.warnings : [];
    return `<div class="mg-final ${notes.length ? 'warn' : 'ok'}"><h3>${notes.length ? 'Finished with notes' : 'Finished'}</h3><p>${esc(resultSummary(j))}</p>
        ${d.next ? `<p>${esc(d.next)}</p>` : ''}
        ${notes.length ? `<ul class="mg-final-notes">${notes.map(w => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}
        <div class="mg-final-act"><button class="term-btn mg-lg" data-close>Close</button></div></div>`;
}

$('mgJob').addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b || !J.job) return;
    const j = J.job, d = (j.result && j.result.data) || {};
    switch (b.dataset.act) {
        case 'job-cancel': case 'job-confirm': b.disabled = true; answerJob(j.id, b.dataset.act); break;
        case 'job-copylog': copyText(j.lines.filter(l => l.t === 'log').map(l => l.m).join('\n'), 'Log'); break;
        case 'job-reveal': J.reveal = !J.reveal; $('mgJobResult').innerHTML = jobResultHtml(j); break;
        case 'job-copy': copyText(b.dataset.v === 'secret' ? d.webhook.secret : d.webhook.url, b.dataset.v === 'secret' ? 'Secret' : 'Webhook URL'); break;
        case 'job-open': closeDlg($('mgJob')); closeDlg($('mgDeploy')); openPanel(b.dataset.name); break;
        case 'job-retry': closeDlg($('mgJob')); if (J.opts.retry) J.opts.retry(); break;
    }
});
$('mgJob').addEventListener('close', () => { if (J.job && J.sub) J.job.subs.delete(J.sub); J.sub = null; });

// ═══════════════════════════════════════════════════════════
//   SHARED FORM COMPONENTS
// ═══════════════════════════════════════════════════════════
function fieldErr(input, msg) {
    const f = input.closest('.mg-f, .mg-res, fieldset') || input.parentElement;
    let p = qs(':scope > .mg-ferr', f);
    if (!msg) { if (p) p.hidden = true; input.classList.remove('invalid'); input.removeAttribute('aria-invalid'); return; }
    if (!p) { p = document.createElement('p'); p.className = 'mg-ferr'; p.setAttribute('role', 'alert'); f.appendChild(p); }
    p.textContent = msg; p.hidden = false;
    input.classList.add('invalid'); input.setAttribute('aria-invalid', 'true');
}

// -- domain picker: saved domain + subdomain, or typed manually --
function splitDomain(full, doms) {
    const f = (full || '').toLowerCase();
    let best = null;
    doms.forEach(d => { if ((f === d || f.endsWith('.' + d)) && (!best || d.length > best.length)) best = d; });
    return best ? { base: best, sub: f === best ? '' : f.slice(0, f.length - best.length - 1) } : { base: '', sub: f };
}

function domainFieldHtml(ns, current) {
    const doms = (mg.settings && mg.settings.domains) || [];
    const main = mg.settings && mg.settings.main_domain;
    const sp = splitDomain(current, doms);
    const mode = doms.length && (sp.base || !current) ? 'saved' : 'manual';
    return `<fieldset class="mg-fs" id="${ns}-dom">
        <legend>Domain</legend>
        ${doms.length ? `<div class="mg-seg" role="radiogroup" aria-label="How to enter the domain">
            <label><input type="radio" name="${ns}-mode" value="saved"${mode === 'saved' ? ' checked' : ''}><span>Saved domain</span></label>
            <label><input type="radio" name="${ns}-mode" value="manual"${mode === 'manual' ? ' checked' : ''}><span>Enter manually</span></label></div>` : ''}
        <div class="mg-dom-saved"${mode === 'saved' ? '' : ' hidden'}>
            <input class="filter-input" id="${ns}-sub" aria-label="Subdomain" placeholder="subdomain, blank for the root" value="${esc(sp.sub)}" autocapitalize="off" autocomplete="off" spellcheck="false">
            <span class="mg-dot-sep" aria-hidden="true">.</span>
            <select class="filter-input" id="${ns}-base" aria-label="Saved domain">${doms.map(d => `<option${(sp.base ? d === sp.base : d === main) ? ' selected' : ''}>${esc(d)}</option>`).join('')}</select>
        </div>
        <div class="mg-dom-manual"${mode === 'manual' ? '' : ' hidden'}>
            <input class="filter-input" id="${ns}-manual" aria-label="Full domain" placeholder="app.example.com" value="${mode === 'manual' ? esc(current || '') : ''}" autocapitalize="off" autocomplete="off" spellcheck="false">
        </div>
        ${doms.length ? '' : '<p class="mg-hint">No saved domains yet. Add some in Settings to pick them from a list.</p>'}
        <p class="mg-dom-prev" id="${ns}-prev" aria-live="polite"></p>
    </fieldset>`;
}

function readDomain(root, ns) {
    const mode = qs(`input[name="${ns}-mode"]:checked`, root);
    if (mode && mode.value === 'saved') {
        const sub = qs('#' + ns + '-sub', root).value.trim().toLowerCase().replace(/^\.+|\.+$/g, '');
        const base = qs('#' + ns + '-base', root).value;
        return sub ? sub + '.' + base : base;
    }
    return (qs('#' + ns + '-manual', root).value || '').trim().toLowerCase();
}

// state: empty | bad | checking | ok | taken | unknown
function bindDomain(root, ns, current, onChange) {
    const fs = qs('#' + ns + '-dom', root), prev = qs('#' + ns + '-prev', root);
    const dp = { state: 'empty', value: '', msg: '' };
    let timer = null, waiters = [];
    const paint = (state, html) => {
        dp.state = state; prev.innerHTML = html; onChange && onChange(dp);
        if (state !== 'checking') { waiters.forEach(r => r()); waiters = []; }
    };
    dp.settled = () => dp.state !== 'checking' ? Promise.resolve() : new Promise(r => waiters.push(r));
    const update = () => {
        const v = dp.value = readDomain(root, ns);
        clearTimeout(timer);
        if (!v) return paint('empty', '<span class="mg-muted">Pick or type a domain.</span>');
        if (!HOST_RE.test(v)) return paint('bad', `<span class="mg-bad">Not a valid hostname:</span> <code>${esc(v)}</code>`);
        if (v === (current || '').toLowerCase()) return paint('ok', `<code>https://${esc(v)}</code> <span class="mg-muted">current domain</span>`);
        paint('checking', `<code>https://${esc(v)}</code> <span class="mg-muted">checking...</span>`);
        timer = setTimeout(async () => {
            const r = await GET('/domains/check?domain=' + encodeURIComponent(v));
            if (!qs('#' + ns + '-dom', root) || readDomain(root, ns) !== v) return;           // the dialog went on, or something else was typed
            const url = `<code>https://${esc(v)}</code>`;
            if (!r.ok) paint('unknown', `${url} <span class="mg-muted">could not be checked (${esc(r.error)}); ats will validate it</span>`);
            else if (!r.data.valid) paint('bad', `<span class="mg-bad">Not a valid hostname:</span> <code>${esc(v)}</code>`);
            else if (r.data.taken_by) paint('taken', `${url} <span class="mg-bad">already used by ${esc(r.data.taken_by)}</span>`);
            // ATS refuses a hostname the tunnel already sends to another app (it would take that site over), so say so here.
            else if (r.data.in_cloudflare) paint('routed', `${url} <span class="mg-bad">already routed by the Cloudflare tunnel to another app.</span> <span class="mg-muted">Remove that route first, or pick another name.</span>`);
            else paint('ok', `${url} <span class="mg-ok">available</span>`);
        }, 350);
    };
    fs.addEventListener('input', update);
    fs.addEventListener('change', e => {
        if (e.target.name === ns + '-mode') {
            const saved = e.target.value === 'saved';
            qs('.mg-dom-saved', fs).hidden = !saved;
            qs('.mg-dom-manual', fs).hidden = saved;
            // carry the current value across when switching modes
            if (!saved) { const m = qs('#' + ns + '-manual', fs); if (!m.value) m.value = dp.value; }
        }
        update();
    });
    update();
    dp.refresh = update;
    return dp;
}

// -- environment variable editor (values masked unless revealed) --
const envRow = (k, v, reveal) => `<div class="mg-env-row" role="group" aria-label="Environment variable">
    <input class="filter-input mg-env-k" aria-label="Name" placeholder="KEY" value="${esc(k)}" autocapitalize="off" autocomplete="off" spellcheck="false">
    <input class="filter-input mg-env-v" type="${reveal ? 'text' : 'password'}" aria-label="Value" placeholder="value" value="${esc(v)}" autocomplete="new-password" data-1p-ignore data-lpignore="true" spellcheck="false">
    <button type="button" class="term-btn mg-env-rm" data-env-rm aria-label="Remove variable">Remove</button></div>`;

function envEditorHtml(ns, env) {
    return `<div class="mg-env" id="${ns}-env">
        <div class="mg-env-bar"><span class="mg-muted" data-env-n></span><label class="toggle-label"><input type="checkbox" data-env-reveal><span>Show values</span></label></div>
        <div class="mg-env-rows">${Object.entries(env || {}).map(([k, v]) => envRow(k, v, false)).join('')}</div>
        <p class="mg-env-empty mg-muted" data-env-empty>No variables set.</p>
        <p class="mg-form-err" role="alert" data-env-err hidden></p>
        <button type="button" class="term-btn" data-env-add>Add variable</button></div>`;
}

function readEnv(root, ns) {
    const box = qs('#' + ns + '-env', root), env = {}, errors = [], seen = new Set();
    qsa('.mg-env-row', box).forEach(row => {
        const kI = qs('.mg-env-k', row), vI = qs('.mg-env-v', row);
        const k = kI.value.trim(), v = vI.value;
        let err = '';
        if (!k && !v) { kI.classList.remove('invalid'); return; }
        if (!ENVKEY_RE.test(k)) err = k ? `"${k}" is not a valid name (letters, digits, underscore; cannot start with a digit)` : 'A value needs a name';
        else if (k.length > 128) err = `"${k.slice(0, 20)}…" is longer than 128 characters`;
        else if (seen.has(k)) err = `"${k}" is listed twice`;
        else if (v.length > 4096) err = `The value of ${k} is longer than 4096 characters`;
        kI.classList.toggle('invalid', !!err);
        if (err) errors.push(err); else { env[k] = v; seen.add(k); }
    });
    // Say what is wrong, not only outline the field: the first problem, and how many more.
    const slot = box && qs('[data-env-err]', box);
    if (slot) { slot.hidden = !errors.length; slot.textContent = errors.length ? errors[0] + (errors.length > 1 ? ` (and ${errors.length - 1} more)` : '') : ''; }
    return { env, errors };
}

function bindEnv(root, ns, onChange) {
    const box = qs('#' + ns + '-env', root), rows = qs('.mg-env-rows', box);
    const sync = () => {
        const n = qsa('.mg-env-row', box).length;
        qs('[data-env-n]', box).textContent = n + (n === 1 ? ' variable' : ' variables');
        qs('[data-env-empty]', box).hidden = n > 0;
        onChange && onChange();
    };
    box.addEventListener('click', e => {
        if (e.target.closest('[data-env-add]')) {
            rows.insertAdjacentHTML('beforeend', envRow('', '', qs('[data-env-reveal]', box).checked));
            qs('.mg-env-row:last-child .mg-env-k', rows).focus();
            sync();
        } else if (e.target.closest('[data-env-rm]')) {
            e.target.closest('.mg-env-row').remove(); sync();
        }
    });
    box.addEventListener('change', e => {
        if (e.target.matches('[data-env-reveal]')) qsa('.mg-env-v', box).forEach(i => { i.type = e.target.checked ? 'text' : 'password'; });
    });
    box.addEventListener('input', () => onChange && onChange());
    sync();
}

// -- resource field: slider + number, default shown beside the field, reset control --
const RES = {
    workers:       { label: 'Workers',    unit: 'workers', log: false, step: 1 },
    max_memory_mb: { label: 'Max memory', unit: 'MB',      log: true,  step: 64 },
    cpu_quota:     { label: 'CPU quota',  unit: '%',       log: true,  step: 5 }
};
// sliders map 0..N onto the allowed range (log scale for memory and CPU so the default is not squeezed to the left edge)
const slMax = (key, [lo, hi]) => RES[key].log ? 100 : hi - lo;
const toT = (key, v, lim) => (RES[key].log ? Math.log(clamp(v, lim[0], lim[1]) / lim[0]) / Math.log(lim[1] / lim[0]) : (clamp(v, lim[0], lim[1]) - lim[0]) / (lim[1] - lim[0])) * slMax(key, lim);
const fromT = (key, t, [lo, hi]) => {
    const f = t / slMax(key, [lo, hi]);
    const v = RES[key].log ? lo * Math.pow(hi / lo, f) : lo + f * (hi - lo);
    const st = RES[key].step;
    return clamp(st > 1 ? Math.max(lo, Math.round(v / st) * st) : Math.round(v), lo, hi);
};
const tickLeft = p => `calc(${p.toFixed(2)}% + ${(7 - p * 0.14).toFixed(2)}px)`;

function resFieldHtml(ns, key, value, def, lim, hint) {
    const r = RES[key], id = `${ns}-${key}`;
    return `<div class="mg-res" data-key="${key}">
        <div class="mg-res-top">
            <label for="${id}">${r.label}</label>
            <span class="mg-def">default <b>${def}${r.unit === '%' ? '%' : ' ' + (r.unit === 'workers' ? '' : r.unit)}</b></span>
            <button type="button" class="mg-reset" data-reset="${key}" aria-label="Reset ${r.label.toLowerCase()} to default (${def}${r.unit === '%' ? '%' : r.unit === 'workers' ? '' : ' ' + r.unit})">Reset to default</button>
        </div>
        <div class="mg-res-ctl">
            <div class="mg-slider"><input type="range" min="0" max="${slMax(key, lim)}" step="1" value="${Math.round(toT(key, value, lim))}" aria-label="${r.label} slider" data-slider="${key}">
                <i class="mg-tick" style="left:${tickLeft(toT(key, def, lim) / slMax(key, lim) * 100)}" title="default ${def}" aria-hidden="true"></i></div>
            <div class="mg-num"><input class="filter-input" id="${id}" type="number" inputmode="numeric" min="${lim[0]}" max="${lim[1]}" step="1" value="${value}" data-num="${key}"><span class="mg-unit">${r.unit}</span></div>
        </div>
        <p class="mg-hint">${hint || ''}<span class="mg-range">allowed ${lim[0]} to ${lim[1]}</span></p>
    </div>`;
}

function readRes(root, ns, key, lim) {
    const inp = qs(`#${ns}-${key}`, root), raw = inp.value.trim();
    const v = /^\d+$/.test(raw) ? parseInt(raw, 10) : NaN;
    let err = '';
    if (isNaN(v)) err = `${RES[key].label} must be a whole number`;
    else if (v < lim[0] || v > lim[1]) err = `${RES[key].label} must be between ${lim[0]} and ${lim[1]}`;
    fieldErr(inp, err);
    return { value: v, err };
}

function bindRes(root, ns, defs, lims, onChange) {
    qsa('.mg-res', root).forEach(box => {
        const key = box.dataset.key, num = qs('[data-num]', box), sl = qs('[data-slider]', box), rs = qs('[data-reset]', box);
        const refresh = () => {
            const v = parseInt(num.value, 10);
            rs.disabled = v === defs[key];
            rs.setAttribute('aria-disabled', String(v === defs[key]));
            if (!isNaN(v)) sl.value = Math.round(toT(key, v, lims[key]));
        };
        num.addEventListener('input', () => { refresh(); onChange && onChange(); });
        sl.addEventListener('input', () => { num.value = fromT(key, +sl.value, lims[key]); refresh(); onChange && onChange(); });
        rs.addEventListener('click', () => { num.value = defs[key]; refresh(); fieldErr(num, ''); onChange && onChange(); num.focus(); });
        refresh();
    });
}

// ═══════════════════════════════════════════════════════════
//   SERVICE PANEL (drawer on desktop, full-screen sheet on phone)
// ═══════════════════════════════════════════════════════════
const TABS = [['overview', 'Overview'], ['config', 'Configuration'], ['logs', 'Logs'], ['visits', 'Visits'], ['jobs', 'Jobs'], ['tests', 'Test copies'], ['private', 'Sign-in'], ['backups', 'Backups'], ['hook', 'Git &amp; Webhook'], ['operations', 'Deploys &amp; health']];
const TAB_ALIAS = { resources: 'config' };      // Resources is a section of Configuration now
const P = { name: null, gen: 0, tab: 'overview', d: null, busy: null, inited: new Set(), dirty: {}, timers: {}, logs: null, bk: null, hook: null, dp: null };
let panelReturn = null;
// The groups they are shown in, and their order. A tab that is not named here comes last, in the last group.
const TAB_GROUPS = [['Status', ['overview', 'logs', 'visits']], ['Set up', ['config', 'hook', 'private', 'jobs']], ['Versions', ['operations', 'backups', 'tests']]];
const TAB_ORDER = TAB_GROUPS.flatMap(([, keys]) => keys), TAB_MAIN = ['overview', 'logs', 'config'];      // TAB_MAIN stay in sight on a phone
TABS.sort((a, b) => (TAB_ORDER.indexOf(a[0]) + 1 || 99) - (TAB_ORDER.indexOf(b[0]) + 1 || 99));
const tabsHtml = current => TABS.map(([k, l]) => {
    const group = TAB_GROUPS.find(([, keys]) => keys[0] === k);
    return (group ? `<span class="mg-ptab-group" aria-hidden="true">${group[0]}</span>` : '') +
        `<button role="tab" class="mg-ptab" id="mgt-${k}" data-tab="${k}"${TAB_MAIN.includes(k) ? ` data-main="${TAB_MAIN.indexOf(k) + 1}"` : ''} aria-controls="mgp-${k}" aria-selected="${k === current}" tabindex="${k === current ? 0 : -1}">${l}</button>`;
}).join('');
const panelOpen = () => !!P.name && $('mgPanel').open;
const curSvc = () => {
    const s = mg.all.find(x => x.name === P.name) || {};
    return Object.assign({ can: s.can }, P.d || {}, s.status ? { status: s.status, healthy: s.healthy, pid: s.pid } : {}, { name: P.name });
};
const svcJob = () => [...mg.jobs.values()].find(j => j.name === P.name && j.status === 'running');

async function openPanel(name, tab = 'overview') {
    tab = TAB_ALIAS[tab] || (TABS.some(([k]) => k === tab) ? tab : 'overview');
    panelReturn = { name, tab, fromList: !!document.activeElement?.closest('.mg-row') };
    clearPanelTimers();
    P.gen++; P.name = name; P.tab = tab; P.d = null; P.busy = null; P.inited = new Set(); P.dirty = {};
    P.logs = { source: 'stdout', lines: 300, grep: '', follow: false, data: null, busy: false, first: true };
    P.bk = null; P.hook = null; P.res = null;
    const dlg = $('mgPanel');
    dlg.innerHTML = `<header class="mg-ph">
            <div class="mg-ph-top">
                <button class="mg-back" data-close aria-label="Close service panel"><svg class="mg-ico-back" viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12.5 4 6.5 10l6 6"/></svg><svg class="mg-ico-x" viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m5 5 10 10M15 5 5 15"/></svg></button>
                <div class="mg-ph-title"><h2 id="mgPanelTitle">${esc(name)}</h2><div class="mg-ph-sub" id="mgPhSub"></div></div>
                <span id="mgPhSt"></span>
                <div class="mg-acts" id="mgActs" role="group" aria-label="Service actions"></div>
            </div>
            <div id="mgOpNote"></div>
            <div id="mgPushWait" aria-live="polite"></div>
        </header>
        <div class="mg-ptabs-box tabs-fold"><div class="mg-ptabs" id="mgPTabs" role="tablist" aria-label="Service sections">${tabsHtml(tab)}</div><button type="button" class="mg-ptab tabs-more" aria-expanded="false" aria-controls="mgPTabs">More</button></div>
        <div class="mg-pbody" id="mgPBody">${TABS.map(([k]) =>
            `<section class="mg-pane" id="mgp-${k}" role="tabpanel" aria-labelledby="mgt-${k}" tabindex="0"${k === tab ? '' : ' hidden'}><div class="mg-pane-skel">${skelRows(5)}</div></section>`).join('')}</div>`;
    renderPanelHead();
    openDlg(dlg);
    showPushWait();
    await loadDetail();
}

// A push of this service that waits for its checks at GitHub, or is held (pushes.js). Looked at again while the panel is open.
async function showPushWait() {
    const gen = P.gen, name = P.name, pushes = window.atsPushes;
    if (!pushes || (window.ATS_ME && !window.ATS_ME.admin)) return;
    const row = (await pushes.waiting()).find(w => w.service === name && (!window.atsTarget || w.server_id === window.atsTarget.id));
    const box = $('mgPushWait');
    if (gen !== P.gen || !box) return;
    const mark = row ? [row.delivery, row.state === 'held', row.text].join() : '';
    if (box.dataset.mark !== mark) {
        box.dataset.mark = mark;
        box.replaceChildren(...(row ? [pushes.waitingBox(row, showPushWait, toast)] : []));
        if (!row && P.d) loadDetail();                      // it went live: its new version is what this panel has to show
    }
    P.timers.push = setTimeout(showPushWait, row && !row.held ? 10000 : 30000);
}

async function loadDetail() {
    const gen = P.gen, name = P.name;
    const r = await GET(svcPath(name));
    if (gen !== P.gen) return null;
    if (!r.ok) {
        if (!P.d) TABS.forEach(([k]) => { $('mgp-' + k).innerHTML = errBlock(r, 'panel-retry'); });
        else toast('Could not refresh ' + name + ': ' + r.error, true);
        return null;
    }
    P.d = r.data;
    renderPanelHead();
    // rebuild panes whose forms are pristine; overview always refreshes
    ['config', 'resources'].forEach(k => { if (!P.dirty[k]) P.inited.delete(k); });
    P.inited.delete('overview');
    showTab(P.tab, true);
    return r.data;
}

function renderPanelHead() {
    if (!panelOpen()) return;
    const s = curSvc(), run = isRunning(s), busy = P.busy, job = svcJob(), off = !!busy || !!job;
    window.atsAccess?.limit($('mgPanel'), s.can);
    const dom = s.domain ? `<a href="https://${esc(s.domain)}" target="_blank" rel="noopener noreferrer">${esc(s.domain)}</a>` : '<span class="mg-muted">no domain</span>';
    $('mgPhSub').innerHTML = `${dom}<span class="mg-sep" aria-hidden="true">/</span>${rtBadge(s.runtime)}${s.branch ? `<span class="mg-sep" aria-hidden="true">/</span><span class="mg-mono">${esc(s.branch)}</span>` : ''}`;
    $('mgPhSt').innerHTML = s.status ? stHtml(s) : '';
    const label = (k, idle, doing) => busy === k ? doing : idle;
    const btn = (k, cls, text, dis, why) => `<button class="${cls} mg-lg" data-pa="${k}"${dis ? ' disabled' : ''}${dis && why ? ` title="${esc(why)}"` : ''}>${text}</button>`;
    const why = job ? 'An operation is running' : '';
    // Only the actions that make sense now: a running service can be stopped or restarted, a stopped one started.
    const app = /^ats-app:/.test(s.repo_url || '');
    $('mgActs').innerHTML =
        (run ? btn('restart', 'dk-primary', label('restart', 'Restart', 'Restarting...'), off, why) + btn('stop', 'term-btn', label('stop', 'Stop', 'Stopping...'), off, why)
             : btn('start', 'dk-primary', label('start', 'Start', 'Starting...'), off, why)) +
        (app ? (window.ATS_ME && !window.ATS_ME.admin ? '' : btn('app-update', 'term-btn', 'Update app', off, why || 'Make a backup and get the newest version')) :
        btn('update', 'term-btn', 'Pull &amp; restart', off, why || 'Pull the latest code of the tracked branch and restart')) +
        `<details class="mg-more${app ? ' mg-more-app' : ''}"><summary class="term-btn mg-lg" aria-label="More actions">More</summary><div class="mg-more-menu" role="menu">
            ${app ? '' : `<button class="mg-more-item" role="menuitem" data-pa="redeploy"${off ? ' disabled' : ''}>Change source…</button>`}
            <button class="mg-more-item danger" role="menuitem" data-pa="delete"${off ? ' disabled' : ''}>Delete service…</button></div></details>`;
    $('mgOpNote').innerHTML = job ? `<div class="mg-opnote"><span class="mg-spin" aria-hidden="true"></span><span><b>${esc(jobLabel(job))}</b> is running for this service.</span><button class="mg-link" data-pa="viewjob">View log</button></div>` : '';
}

function onListRefreshed() { if (panelOpen() && !$('mgPanel').querySelector('.mg-more[open]')) renderPanelHead(); }
document.addEventListener('click', e => { document.querySelectorAll('.mg-more[open]').forEach(m => { if (!m.contains(e.target)) m.removeAttribute('open'); }); });

function afterJob(j) {
    if (j.op === 'system.install') { mg.depsAt = 0; mg.tunnels = null; loadDeps().then(() => { if (D.insp) { D.insp = null; if ($('dd-insp')) inspectRepo(); } if ($('mgSettings').open && S.tab === 'cf') loadCloudflare(); }); }
    if (j.op.startsWith('tunnels.') && $('mgSettings').open && S.tab === 'cf') {
        if (['tunnels.server', 'tunnels.routes.move'].includes(j.op) && j.result && j.result.ok && j.result.data.undo) S.undo = { op: j.op, args: j.result.data.undo };
        loadCloudflare();
    } else if (j.op === 'cloudflare.config.set' && $('mgSettings').open && S.tab === 'cf') loadCloudflare();
    if (j.op.startsWith('tunnels.')) mg.tunnels = null;
    if (j.op === 'services.delete' && j.status === 'done') fetchManage(true);
    if (j.op === 'services.deploy' && j.status === 'done' && D.v && D.v.name === j.name) D.v = null;
    if (panelOpen() && P.name === j.name) {
        if (j.op === 'services.delete' && j.status === 'done') { closeDlg($('mgPanel')); return; }
        loadDetail();
        if (['backups.create', 'backups.restore', 'backups.verify', 'backups.fetch'].includes(j.op)) loadBackups();
        if (j.op === 'webhook.test') loadHook();
        if (P.tab === 'logs') loadLogs();
        if (P.tab === 'operations' && !P.dirty.operations) loadOperations();
        renderPanelHead();
    }
}

// tabs
function showTab(tab, rerender) {
    const changed = P.tab !== tab;
    P.tab = tab;
    qsa('.mg-ptab[data-tab]', $('mgPanel')).forEach(b => { const on = b.dataset.tab === tab; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    qsa('.mg-pane', $('mgPanel')).forEach(p => { p.hidden = p.id !== 'mgp-' + tab; });
    if (changed) $('mgPanel').querySelector('.mg-pbody').scrollTop = 0;
    stopLive(); stopFollow();
    if (!P.d) return;
    const pane = PANES[tab];
    if (!P.inited.has(tab)) { P.inited.add(tab); pane.init(); }
    if (pane.show) pane.show();
}

$('mgPanel').addEventListener('click', e => {
    const t = e.target.closest('.mg-ptab[data-tab]');
    if (t) { showTab(t.dataset.tab); return; }
    const a = e.target.closest('[data-pa]');
    if (a) { a.closest('details')?.removeAttribute('open'); panelAction(a.dataset.pa); return; }
    const r = e.target.closest('[data-act="panel-retry"]');
    if (r) loadDetail();
});
$('mgPanel').addEventListener('keydown', e => {
    const t = e.target.closest('.mg-ptab[data-tab]');
    if (!t || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const tabs = qsa('.mg-ptab[data-tab]', $('mgPanel')).filter(b => b.offsetParent), i = tabs.indexOf(t);
    const n = e.key === 'Home' ? tabs[0] : e.key === 'End' ? tabs[tabs.length - 1] : tabs[(i + (['ArrowRight', 'ArrowDown'].includes(e.key) ? 1 : -1) + tabs.length) % tabs.length];
    n.focus(); showTab(n.dataset.tab);
});

async function requestClosePanel() {
    const dirty = Object.keys(P.dirty).filter(k => P.dirty[k]);
    if (dirty.length) {
        const r = await confirmDlg({ title: 'Discard unsaved changes?', body: '<p>The ' + dirty.map(k => ({config: 'Configuration', resources: 'Resources', operations: 'Deploys & health'}[k] || k)).join(' and ') + ' form has changes that were not saved.</p>', confirm: 'Discard changes', danger: true, cancel: 'Keep editing' });
        if (!r) return;
        P.dirty = {};
    }
    closeDlg($('mgPanel'));
}
$('mgPanel').addEventListener('cancel', e => { if (Object.values(P.dirty).some(Boolean)) { e.preventDefault(); requestClosePanel(); } });
$('mgPanel').addEventListener('close', () => { clearPanelTimers(); P.gen++; P.name = null;
    if (panelReturn?.fromList) {
        const row = qsa('.mg-row').find(r => r.dataset.name === panelReturn.name);
        const target = panelReturn.tab === 'overview' ? row?.querySelector('[data-open]') : row?.querySelector(`[data-service-tab="${panelReturn.tab}"]`);
        (target || $('mgSearch')).focus({ preventScroll: true });
    }
});
// the back/close button should honour unsaved changes too
$('mgPanel').addEventListener('click', e => {
    if (e.target.closest('.mg-back')) { e.stopImmediatePropagation(); requestClosePanel(); }
}, true);

function clearPanelTimers() { Object.keys(P.timers).forEach(k => { clearTimeout(P.timers[k]); clearInterval(P.timers[k]); }); P.timers = {}; }
const stopLive = () => { clearTimeout(P.timers.live); };
const stopFollow = () => { clearInterval(P.timers.follow); };

// ── header actions ──
async function panelAction(act) {
    const name = P.name, s = curSvc();
    switch (act) {
        case 'viewjob': { const j = svcJob(); if (j) openJob(j); return; }
        case 'start': return runSync('start', 'Started');
        case 'stop':
            if (await confirmDlg({ title: 'Stop ' + name + '?', body: `<p><b>${esc(name)}</b> will stop answering requests until you start it again.</p>`, confirm: 'Stop service', danger: true })) runSync('stop', 'Stopped');
            return;
        case 'restart':
            if (await confirmDlg({ title: 'Restart ' + name + '?', body: `<p>Restarting drops in-flight requests on <b>${esc(name)}</b> for a few seconds.</p>`, confirm: 'Restart service', danger: true })) runSync('restart', 'Restarted');
            return;
        case 'update': {
            const docker = ['docker', 'compose'].includes(s.runtime);
            const how = s.runtime === 'compose' ? 'pull the latest code, build the images while the app keeps running, and restart its containers' : docker ? 'pull the latest code, rebuild the Docker image and restart the container' : s.build_command && s.runtime !== 'python' ? 'get the latest code and build it while the current version keeps running, then switch to the new one' : 'pull the latest code, reinstall dependencies if they changed and restart the service';
            // confirmDlg escapes its labels itself: plain text here ('&amp;' showed up literally on the button).
            const answer = await confirmDlg({ title: 'Pull and restart ' + name + '?', body: `<p>This will ${how}. The service is briefly unavailable while it restarts.</p>`, confirm: 'Pull & restart',
                checks: [{ id: 'fresh', label: s.runtime === 'compose' ? 'Also build and fetch every image anew (no build cache)' : docker ? 'Also rebuild the image from scratch (no build cache)' : s.build_command ? 'Also build again when there is no new code' : 'Also reinstall dependencies, even if they did not change' }] });
            if (!answer) return;
            const fresh = !!answer.checks.fresh;
            adoptJob(await POST(svcPath(name, '/action'), { action: fresh ? 'reinstall_deps' : 'update' }), fresh ? 'Reinstalling' : 'Updating', true);
            return;
        }
        case 'redeploy': return openRedeploy();
        case 'app-update': return window.atsStore.update(P.name, P.name);
        case 'delete': return openDelete();
    }
}

async function runSync(action, past) {
    const name = P.name;
    P.busy = action; renderPanelHead();
    const r = await POST(svcPath(name, '/action'), { action });
    P.busy = null;
    if (r.ok) toast(`${name}: ${past.toLowerCase()}${r.data && r.data.message && !/ok$/.test(r.data.message) ? ' (' + r.data.message + ')' : ''}`);
    else toast(`Could not ${action} ${name}: ${r.error}`, true);
    await fetchManage(true);
    if (panelOpen() && P.name === name) { await loadDetail(); renderPanelHead(); }
}

function adoptJob(r, label, open) {
    if (r.ok) {
        const j = trackJob(r.data.job_id, r.data.op, r.data.name, label);
        renderPanelHead();
        if (open) openJob(j);
        return j;
    }
    toast(r.error, true);
    if (r.code === 'busy' && r.job_id) { const j = trackJob(r.job_id, '', P.name || ''); renderPanelHead(); if (open) openJob(j); return j; }
    return null;
}

async function openRedeploy() {
    const name = P.name, s = curSvc();
    const res = await confirmDlg({
        title: 'Change the source of ' + name, confirm: 'Deploy from this source',
        body: `<p>This clones the repository again, rebuilds and restarts <b>${esc(name)}</b>. Use it to switch repository or branch, or to rebuild from scratch. The old code is kept until the new one passes its health check.</p>
               ${/\*\*\*/.test(s.repo_url || '') ? '<p class="mg-note warn">The stored repository URL contains a token that is hidden here. Enter the full URL again.</p>' : ''}`,
        fields: [{ id: 'repo_url', label: 'Repository URL', value: s.repo_url || '', inputmode: 'url' }, { id: 'branch', label: 'Branch', value: s.branch || '' }],
        validate: v => !/^(https:\/\/|git@)\S+$/.test(v.repo_url) ? 'Repository URL must start with https:// or git@' :
            /\*\*\*/.test(v.repo_url) ? 'The URL still contains the hidden token placeholder (***). Enter the full URL.' :
            !BRANCH_RE.test(v.branch) || v.branch.includes('..') ? 'Branch name is not valid' : ''
    });
    if (!res) return;
    adoptJob(await POST(svcPath(name, '/redeploy'), { repo_url: res.values.repo_url, branch: res.values.branch }), 'Redeploying', true);
}

async function openDelete() {
    const name = P.name, s = curSvc();
    const res = await confirmDlg({
        title: 'Delete ' + name, confirm: 'Delete service', danger: true, type: name,
        body: `<p>This stops <b>${esc(name)}</b>, removes its systemd unit, Cloudflare route${s.runtime === 'docker' ? ', container and image' : s.runtime === 'compose' ? ', containers and images' : ''}. It cannot be undone.</p>`,
        checks: [{ id: 'delete_files', label: 'Delete the service files' + (s.path ? ' in ' + s.path : ''), checked: true },
                 { id: 'delete_backups', label: 'Also delete its backups', checked: false },
                 { id: 'backup_first', label: 'Create a backup before deleting', checked: false }]
    });
    if (!res) return;
    const r = await DEL(svcPath(name), Object.assign({ confirm: name }, res.checks));
    if (!r.ok) { adoptJob(r, 'Deleting', true); return; }
    if (r.status === 202) { adoptJob(r, 'Deleting', true); return; }
    toast(`Deleted ${name}`);
    closeDlg($('mgPanel'));
    fetchManage(true);
}

// ═══════════════════════════════════════════════════════════
//   PANES
// ═══════════════════════════════════════════════════════════
const PANES = {};
// Python: what gunicorn loads. Older ATS versions always use app:app and do not send the field.
const ENTRY_RE = /^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*:[A-Za-z_]\w*(\(\))?$/;
const ENTRY_ERR = 'Use file:object, like app:app, wsgi:application or main:create_app()';
const ENTRY_HINT = 'The file and object gunicorn loads: <code>app:app</code> is <code>app</code> in <code>app.py</code>. A factory is written <code>main:create_app()</code>.';
const ESTIMATE_RESTART = new Set(['domain', 'port', 'workers', 'max_memory_mb', 'cpu_quota', 'container_port', 'env', 'entrypoint']);

// What a Compose app is made of, and what ATS changed in it.
function composeHtml(d) {
    const c = d.compose;
    if (d.runtime !== 'compose') return '';
    if (!c) return '<div class="sec-label">Containers</div><p class="mg-muted">Nothing was built yet.</p>';
    const word = s => s.health === 'unhealthy' ? ['bad', 'unhealthy'] : s.state === 'running' ? ['ok', s.health === 'starting' ? 'starting' : 'running'] : s.state === 'paused' ? ['warn', 'paused for a backup']
        : s.state === 'exited' && s.once && /\(0\)/.test(s.status) ? ['ok', 'finished'] : s.state === 'restarting' ? ['bad', 'starts again and again'] : s.state === 'missing' ? ['warn', 'not running'] : [isRunning(curSvc()) ? 'bad' : 'warn', s.state];
    const data = c.volumes.map(v => `<code>${esc(v)}</code>`).concat(c.folders.map(f => `<code>${esc(f.replace(/^folders\//, './'))}</code>`));
    return `<div class="sec-label">Containers</div>
        <ul class="cmp-list">${c.services.map(s => `<li><b>${esc(s.name)}</b>${s.web ? ' <span class="cmp-web">answers visitors</span>' : ''}<span class="cmp-state">${flag(...word(s))}</span><span class="mg-muted cmp-img">${s.built ? 'built from the repository' : esc(s.image)}</span></li>`).join('')}</ul>
        ${dl([['Compose file', `<code>${esc(c.file || d.compose_file || '—')}</code>`], ['Its data', data.length ? data.join(' ') + ' <span class="mg-muted">in every backup</span>' : '<span class="mg-muted">none: the Compose file has no volumes</span>']])}
        ${c.notes.length ? `<details class="mg-details"><summary>What ATS runs differently (${c.notes.length})</summary><ul class="cmp-notes">${c.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul></details>` : ''}`;
}
const dl = rows => `<dl class="mg-dl">${rows.filter(Boolean).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>`;
const flag = (cls, text) => `<span class="mg-flag ${cls}">${text}</span>`;

// ── Overview ───────────────────────────────────────────────
function liveCellsHtml(r, d) {
    const run = isRunning(curSvc());
    // A value the server did not send shows as "—" with no bar, never "NaN MB" or a full bar from width:NaN%.
    const cell = (l, v, pct, sub) => `<div><span class="dk-st-l">${l}</span><span class="mg-live-v">${v}</span>${pct == null || !Number.isFinite(pct) ? '' : `<span class="dk-bar"><i class="${pct > 90 ? 'crit' : pct > 75 ? 'warn' : ''}" style="width:${clamp(pct, 0, 100)}%"></i></span>`}<span class="mg-live-s">${sub || '&nbsp;'}</span></div>`;
    if (!r || !run) {
        const dash = '<span class="mg-muted">&mdash;</span>';
        return cell('CPU', dash, null, run ? 'reading...' : 'not running') + cell('Memory', dash, null, 'limit ' + fmtMem(d.max_memory_mb)) + cell('Processes', dash, null, '') + cell('Uptime', dash, null, '');
    }
    const quota = (r.limits && r.limits.cpu_quota) || d.cpu_quota || 100;
    const known = v => v != null && v !== '' && Number.isFinite(+v);
    const memLimit = r.mem_limit_mb || d.max_memory_mb;
    return cell('CPU', known(r.cpu_pct) ? r.cpu_pct + '%' : '—', known(r.cpu_pct) ? r.cpu_pct / quota * 100 : null, 'of ' + quota + '% quota') +
        cell('Memory', known(r.mem_mb) ? fmtMem(Math.round(r.mem_mb)) : '—', known(r.mem_mb) && known(memLimit) ? r.mem_mb / memLimit * 100 : null, known(memLimit) ? 'of ' + fmtMem(memLimit) : 'no limit set') +
        cell('Processes', num(r.pids), null, (r.limits && r.limits.workers ? r.limits.workers + ' workers' : '')) +
        cell('Uptime', fmtUptime(r.uptime_s), null, 'since last start');
}

PANES.overview = {
    init() {
        const d = P.d, g = d.git || {}, cf = d.cloudflare || {}, ld = d.last_deploy;
        const gitFlags = [g.dirty ? flag('warn', 'uncommitted changes') : '', g.behind ? flag('warn', g.behind + ' behind origin') : '', g.ahead ? flag('warn', g.ahead + ' ahead') : '',
            !g.dirty && !g.behind && !g.ahead ? flag('ok', 'clean, up to date') : ''].join(' ');
        const cfHtml = !d.cloudflare ? '<span class="mg-muted">unknown</span>' : !cf.route_present ? flag('bad', 'no route') + ' <span class="mg-muted">Fix it in Settings → This server → Tunnels…, then sync routes.</span>' : cf.correct ? flag('ok', 'route present and correct') : flag('warn', 'route present but points elsewhere');
        $('mgp-overview').innerHTML = `
            <div class="mg-stats" id="mgLive">${liveCellsHtml(null, d)}</div>
            <div class="mg-trends" id="mgTrends" aria-live="polite"></div>
            <div class="mg-cols">
                <section>
                    <div class="sec-label">Last deploy</div>
                    <div id="mgLastDeploy">${ld ? dl([['Result', flag(ld.status === 'success' ? 'ok' : ld.status === 'failed' ? 'bad' : 'warn', esc(ld.status))], ['When', esc(fmtDate(ld.timestamp)) + ' <span class="mg-muted">' + esc(fmtAgo(ld.timestamp)) + '</span>'], ['Duration', esc(fmtDur(ld.duration_seconds) || '—')]]) : '<p class="mg-muted">This service has not been deployed through ats yet.</p>'}</div>
                    <div class="sec-label">Recent operations</div>
                    <div id="mgOps"></div>
                </section>
                <section>
                    <div class="sec-label">Service</div>
                    ${dl([['Runtime', esc(RT[d.runtime] || d.runtime)],
                        ['Port', num(d.port) + (d.docker ? ' &rarr; container ' + num(d.docker.container_port) : d.compose ? ` &rarr; <code>${esc(d.compose.web)}</code> ` + num(d.compose.port) : '')], ['Path', `<code>${esc(d.path)}</code>`],
                        d.build_command ? ['Build', `<code>${esc(d.build_command)}</code>`] : null, d.start_command ? ['Start', `<code>${esc(d.start_command)}</code>`] : null,
                        d.runtime === 'static' ? ['Serves', d.static_dir && d.static_dir !== '.' ? `the folder <code>${esc(d.static_dir)}</code>` : 'the repository as it is'] : null, d.app_server === 'asgi' ? ['Server', 'ASGI (uvicorn workers)'] : null,
                        ['Resources', [d.workers != null && d.runtime !== 'compose' ? `${d.workers} workers` : '', d.max_memory_mb != null ? fmtMem(d.max_memory_mb) : '', d.cpu_quota != null ? `${d.cpu_quota}% CPU` : ''].filter(Boolean).join(', ') + (d.runtime === 'compose' ? ' for each container' : '') || '—'], ['Updates', d.auto_update ? 'automatic on push' : 'manual only'],
                        d.docker ? ['Container', `<code>${esc(d.docker.container)}</code> from <code>${esc(d.docker.image)}</code>`] : null,
                        ['Created', esc(fmtDate(d.created_at))]])}
                </section>
                <section>
                    <div class="sec-label">Source</div>
                    ${dl([['Repository', `<code>${esc(repoShort(d.repo_url))}</code>`], ['Branch', `<code>${esc(d.branch)}</code>`],
                        ['Commit', g.commit ? `<code>${esc(g.commit)}</code> ${esc(g.subject || '')}` : '—'], ['Working tree', gitFlags]])}
                    <div class="sec-label">Cloudflare</div>
                    ${dl([['Route', cfHtml]])}
                </section>
            </div>
            ${composeHtml(d)}
            <div class="sec-label">Systemd unit</div>
            <details class="mg-details"><summary>${['docker', 'compose'].includes(d.runtime) ? `Show unit file (wraps the container${d.runtime === 'compose' ? 's' : ''})` : 'Show unit file'}</summary><pre class="mg-pre" tabindex="0">${esc(d.unit_file || 'No unit file reported.')}</pre></details>
            <div class="sec-label">${d.runtime === 'docker' ? 'Container status' : 'Service status'}<button class="mg-link mg-sl-btn" data-act="ov-status">Refresh</button></div>
            <pre class="mg-pre" id="mgStatusText" tabindex="0">Loading...</pre>`;
        PANES.overview.ops();
        PANES.overview.status();
        loadTrends();
    },
    show() { PANES.overview.live(); },
    ops() {
        const rows = [...mg.jobs.values(), ...mg.history].filter((j, i, a) => j.name === P.name && a.findIndex(x => x.id === j.id) === i)
            .sort((a, b) => String(b.started).localeCompare(String(a.started))).slice(0, 6);
        $('mgOps').innerHTML = rows.length
            ? `<table class="mg-mini"><thead><tr><th scope="col">Operation</th><th scope="col">Result</th><th scope="col">Started</th></tr></thead><tbody>${rows.map(j =>
                `<tr><td>${esc(OP_LABELS[j.op] || j.label || j.op || 'Operation')}</td><td>${flag(j.status === 'done' ? 'ok' : j.status === 'failed' ? 'bad' : 'warn', j.status === 'done' ? 'done' : j.status)}</td><td class="mg-muted">${esc(fmtAgo(j.started))}</td></tr>`).join('')}</tbody></table>`
            : '<p class="mg-muted">Nothing has been run from the monitor in the last 24 hours.</p>';
    },
    async status() {
        const gen = P.gen;
        const r = await GET(svcPath(P.name, '/status'));
        if (gen !== P.gen || !$('mgStatusText')) return;
        $('mgStatusText').textContent = r.ok ? (r.data.text || '(empty)') : 'Could not read status: ' + r.error;
    },
    live() {
        const gen = P.gen, name = P.name;
        stopLive();
        const tick = async () => {
            if (gen !== P.gen || P.tab !== 'overview' || !panelOpen()) return;
            if (!document.hidden) {
                const r = await GET(svcPath(name, '/resources'));
                if (gen !== P.gen || P.tab !== 'overview') return;
                const box = $('mgLive');
                if (box && P.d) box.innerHTML = r.ok ? liveCellsHtml(r.data, P.d) : liveCellsHtml(null, P.d);
            }
            P.timers.live = setTimeout(tick, 3000);
        };
        tick();
    }
};
$('mgPanel').addEventListener('click', e => { if (e.target.closest('[data-act="ov-status"]')) PANES.overview.status(); });

// ── change summaries ───────────────────────────────────────
function diffHtml(changes) {
    return `<div class="mg-diff">${changes.map(c => c.rows
        ? `<div class="mg-diff-g"><span class="k">${esc(c.label)}</span>${c.rows.map(r => `<div class="mg-diff-r ${r.t}"><b aria-hidden="true">${r.t === 'add' ? '+' : r.t === 'del' ? '-' : '~'}</b><code>${esc(r.text)}</code><span class="sr-only">${r.t === 'add' ? 'added' : r.t === 'del' ? 'removed' : 'changed'}</span></div>`).join('')}</div>`
        : `<div class="mg-diff-g"><span class="k">${esc(c.label)}</span><div class="mg-diff-r del"><b aria-hidden="true">-</b><code>${esc(c.from)}</code><span class="sr-only">was</span></div><div class="mg-diff-r add"><b aria-hidden="true">+</b><code>${esc(c.to)}</code><span class="sr-only">now</span></div></div>`).join('')}</div>`;
}
const restartNote = changes => {
    const need = changes.some(c => ESTIMATE_RESTART.has(c.key));
    return need ? '<p class="mg-note warn">Expected: the service restarts to apply this and is briefly unavailable. ats makes the final call.</p>'
                : '<p class="mg-note">Expected: no restart. The change applies at the next update or deploy.</p>';
};

async function savePatch(patch, changes, formKey, errSlotId) {
    const name = P.name;
    const ok = await confirmDlg({ title: 'Review changes to ' + name, confirm: 'Save changes', body: diffHtml(changes) + restartNote(changes) });
    if (!ok) return false;
    const slot = $(errSlotId); if (slot) slot.innerHTML = '';
    const r = await PATCH(svcPath(name), patch);
    if (!r.ok) {
        if (slot) slot.innerHTML = `<div class="mg-note bad" role="alert"><b>Not saved.</b> ${esc(r.error)}</div>`;
        toast('Not saved: ' + r.error, true);
        return false;
    }
    const restarted = r.data.restarted != null ? r.data.restarted : /restarted\W+true/i.test(r.data.message || '');
    const notes = Array.isArray(r.data.warnings) ? r.data.warnings : [];
    toast(`Saved ${name}. ${restarted ? 'The service was restarted.' : 'No restart was needed.'}${notes.length ? ' ' + notes.join(' ') : ''}`, notes.length > 0);
    P.dirty[formKey] = false;
    P.d = r.data;
    ['config', 'resources', 'overview'].forEach(k => { if (!P.dirty[k]) P.inited.delete(k); });
    renderPanelHead();
    showTab(P.tab, true);
    fetchManage(true);
    return true;
}

// CPU and memory over the last hours, from the per-minute samples the ATS collector keeps (the old Stats page showed these).
async function loadTrends() {
    const name = P.name, gen = P.gen, box = $('mgTrends');
    if (!box) return;
    const r = await GET(svcPath(name) + '/operations');
    if (gen !== P.gen || !$('mgTrends')) return;
    const samples = r.ok && Array.isArray(r.data.samples) ? r.data.samples : [];
    const series = key => samples.map(x => x[key]).filter(v => Number.isFinite(v));
    const cpu = series('cpu_percent'), mem = series('memory_mb');
    if (!cpu.length && !mem.length) {
        box.innerHTML = `<p class="mg-muted">${r.ok ? 'No CPU or memory history yet: the ATS collector samples every minute once the daemon runs.' : 'History unavailable: ' + esc(r.error)}</p>`;
        return;
    }
    const span = samples.length > 1 ? fmtUptime(samples[samples.length - 1].at - samples[0].at) : '';
    const spark = typeof vwSpark === 'function' ? vwSpark : () => '';
    const card = (label, values, unit, hot) => {
        if (!values.length) return '';
        const last = values[values.length - 1], peak = Math.max(...values), avg = values.reduce((a, b) => a + b, 0) / values.length;
        const fmt = v => unit === '%' ? (Math.round(v * 10) / 10) + '%' : Math.round(v) + ' MB';
        return `<div class="vw-spark mg-trend${hot ? ' hot' : ''}"><span class="vw-spark-l">${label}${span ? ' · last ' + esc(span) : ''}</span>
            <span class="vw-spark-v">${fmt(last)}<small>avg ${fmt(avg)} · peak ${fmt(peak)}</small></span>${spark(values, unit === '%' ? { max: Math.max(10, peak) * 1.1, min: 0 } : { min: null })}</div>`;
    };
    box.innerHTML = card('CPU', cpu, '%', cpu.length && cpu[cpu.length - 1] >= 80) + card('Memory', mem, 'MB');
}

// ── Configuration ──────────────────────────────────────────
PANES.config = {
    init() {
        const d = P.d, host = $('mgp-config'), dock = d.runtime === 'docker';
        // Configuration holds two independent forms: connection and source settings, then resource limits.
        host.innerHTML = '<div id="mgp-config-main"></div><section class="mg-config-res" id="mgp-build" aria-labelledby="mgBuildTitle" hidden></section><section class="mg-config-res" aria-labelledby="mgResTitle"><h3 class="mg-config-res-h" id="mgResTitle">Resources</h3><div id="mgp-resources"></div></section>';
        const el = $('mgp-config-main');
        const redacted = /\*\*\*/.test(d.repo_url || '');
        el.innerHTML = `<form class="mg-form" id="mgCfg" novalidate autocomplete="off">
            <div class="mg-config-fields">
            <div id="mgCfgErr"></div>
            <section class="mg-config-section" aria-labelledby="cf-connection-title">
            <h3 id="cf-connection-title">Connection</h3>
            ${domainFieldHtml('cf', d.domain)}
            <div id="cf-tunnel-box">${tunnelFieldHtml('cf')}</div>
            <div class="mg-f"><label for="cf-port">Port</label>
                <div class="mg-inline"><input class="filter-input" id="cf-port" type="number" inputmode="numeric" min="1" max="65535" value="${num(d.port)}"><button type="button" class="term-btn" id="cf-suggest">Suggest a free port</button></div>
                <p class="mg-hint">Cloudflare forwards traffic to this local port.</p></div>
            </section>
            <section class="mg-config-section" aria-labelledby="cf-source-title">
            <h3 id="cf-source-title">Source</h3>
            <div class="mg-f"><label for="cf-repo">Repository URL</label><input class="filter-input" id="cf-repo" value="${esc(d.repo_url)}" spellcheck="false" autocapitalize="off" inputmode="url">
                <p class="mg-hint">${redacted ? 'The stored URL contains a token, so it is shown redacted. Leave it as it is to keep it, or paste a full URL to replace it.' : 'https:// or git@ URL.'}</p></div>
            <div class="mg-f"><label for="cf-branch">Branch</label><input class="filter-input" id="cf-branch" value="${esc(d.branch)}" spellcheck="false" autocapitalize="off">
                <p class="mg-hint">Webhook pushes and "Pull &amp; restart" follow this branch.</p></div>
            <div class="mg-f"><label for="cf-runtime">Runtime</label><input class="filter-input" id="cf-runtime" value="${esc(RT[d.runtime] || d.runtime)}" disabled>
                <p class="mg-hint">Fixed after deploy. To change runtime, use Redeploy and create the service again.</p></div>
            ${d.runtime === 'python' && d.entrypoint !== undefined ? `<div class="mg-f"><label for="cf-entry">App entry point</label><input class="filter-input" id="cf-entry" value="${esc(d.entrypoint || 'app:app')}" spellcheck="false" autocapitalize="off">
                <p class="mg-hint">${ENTRY_HINT}</p></div>` : ''}
            ${dock ? `<div class="mg-f"><label for="cf-cport">Container port</label><input class="filter-input" id="cf-cport" type="number" inputmode="numeric" min="1" max="65535" value="${num(d.container_port != null ? d.container_port : d.docker && d.docker.container_port)}">
                <p class="mg-hint">The port the app listens on inside the container. Published on 127.0.0.1:${num(d.port)}.</p></div>` : ''}
            </section>
            <section class="mg-config-section" aria-labelledby="cf-environment-title">
            <h3 id="cf-environment-title">Environment</h3>
            <div class="mg-f"><span class="mg-lbl" id="cf-env-l">Environment variables</span>${envEditorHtml('cf', d.env)}
                <p class="mg-hint">Values stay hidden until you choose to show them.</p></div>
            </section>
            </div>
            <div class="mg-formbar"><span class="mg-fstate" id="cf-state" aria-live="polite">No changes</span>
                <button type="button" class="term-btn mg-lg" id="cf-discard" disabled>Discard</button><button type="submit" class="dk-primary mg-lg" id="cf-save" disabled>Review and save</button></div>
        </form>`;
        const form = $('mgCfg');
        const upd = () => PANES.config.update();
        P.dp = bindDomain(form, 'cf', d.domain, upd);
        if (d.tunnel !== undefined) fillTunnelField('cf', d.tunnel && d.tunnel.id, upd, true); else $('cf-tunnel-box').innerHTML = '';
        bindEnv(form, 'cf', upd);
        form.addEventListener('input', upd);
        $('cf-suggest').addEventListener('click', async () => {
            const r = await GET('/ports/suggest');
            if (r.ok) { $('cf-port').value = r.data.port; upd(); toast('Port ' + r.data.port + ' is free'); } else toast(r.error, true);
        });
        $('cf-discard').addEventListener('click', () => { P.dirty.config = false; P.inited.delete('config'); showTab('config'); });
        form.addEventListener('submit', e => { e.preventDefault(); PANES.config.save(); });
        upd();
        initBuildForm();
        PANES.resources.init();
    },
    collect() {
        const d = P.d, f = $('mgCfg'), patch = {}, changes = [], errors = [];
        const dom = readDomain(f, 'cf');
        if (dom && dom !== d.domain) {
            if (!HOST_RE.test(dom) || P.dp.state === 'bad') errors.push('Domain is not a valid hostname');
            else if (P.dp.state === 'taken') errors.push('Domain is already used by another service');
            else if (P.dp.state === 'routed') errors.push('Domain is already routed by the Cloudflare tunnel to another app');
            else { patch.domain = dom; changes.push({ key: 'domain', label: 'Domain', from: d.domain, to: dom }); }
        } else if (!dom) errors.push('Domain is required');
        const tn = $('cf-tunnel');
        if (tn && tn.value && tn.value !== (d.tunnel && d.tunnel.id)) {
            patch.tunnel = tn.value;
            changes.push({ key: 'tunnel', label: 'Tunnel', from: (d.tunnel && d.tunnel.name) || 'default', to: tunnelName(tn.value) });
        }
        const portI = $('cf-port'), pv = portI.value.trim(); let perr = '';
        if (!/^\d+$/.test(pv) || +pv < 1 || +pv > 65535) perr = 'Port must be between 1 and 65535';
        fieldErr(portI, perr);
        if (perr) errors.push(perr); else if (+pv !== d.port) { patch.port = +pv; changes.push({ key: 'port', label: 'Port', from: String(d.port), to: pv }); }
        const repoI = $('cf-repo'), rv = repoI.value.trim(); let rerr = '';
        if (rv !== d.repo_url) {
            if (!/^(https:\/\/|git@)\S+$/.test(rv)) rerr = 'Repository URL must start with https:// or git@';
            else if (/\*\*\*/.test(rv)) rerr = 'The URL still has the hidden token placeholder (***). Paste the full URL or leave the field unchanged.';
        }
        fieldErr(repoI, rerr);
        if (rerr) errors.push(rerr); else if (rv !== d.repo_url) { patch.repo_url = rv; changes.push({ key: 'repo_url', label: 'Repository', from: repoShort(d.repo_url), to: repoShort(rv) }); }
        const brI = $('cf-branch'), bv = brI.value.trim(); let berr = '';
        if (!BRANCH_RE.test(bv) || bv.includes('..')) berr = 'Branch name is not valid';
        fieldErr(brI, berr);
        if (berr) errors.push(berr); else if (bv !== d.branch) { patch.branch = bv; changes.push({ key: 'branch', label: 'Branch', from: d.branch, to: bv }); }
        const en = $('cf-entry');
        if (en) {
            const ev = en.value.trim() || 'app:app', orig = d.entrypoint || 'app:app', eerr = ENTRY_RE.test(ev) ? '' : ENTRY_ERR;
            fieldErr(en, eerr);
            if (eerr) errors.push(eerr); else if (ev !== orig) { patch.entrypoint = ev; changes.push({ key: 'entrypoint', label: 'App entry point', from: orig, to: ev }); }
        }
        const cp = $('cf-cport');
        if (cp) {
            const cv = cp.value.trim(), orig = d.container_port != null ? d.container_port : d.docker && d.docker.container_port;
            const cerr = !/^\d+$/.test(cv) || +cv < 1 || +cv > 65535 ? 'Container port must be between 1 and 65535' : '';
            fieldErr(cp, cerr);
            if (cerr) errors.push(cerr); else if (+cv !== orig) { patch.container_port = +cv; changes.push({ key: 'container_port', label: 'Container port', from: String(orig), to: cv }); }
        }
        const { env, errors: ee } = readEnv(f, 'cf');
        errors.push(...ee);
        if (!ee.length) {
            const rows = [];
            Object.keys(env).forEach(k => { if (!(k in (d.env || {}))) rows.push({ t: 'add', text: k }); else if (env[k] !== d.env[k]) rows.push({ t: 'chg', text: k + ' (value changed)' }); });
            Object.keys(d.env || {}).forEach(k => { if (!(k in env)) rows.push({ t: 'del', text: k }); });
            if (rows.length) { patch.env = env; changes.push({ key: 'env', label: 'Environment variables', rows }); }
        }
        return { patch, changes, errors };
    },
    update() {
        if (!$('mgCfg')) return;
        const c = PANES.config.collect(), n = c.changes.length;
        P.dirty.config = n > 0;
        $('cf-state').textContent = c.errors.length ? c.errors.length + (c.errors.length === 1 ? ' problem to fix' : ' problems to fix') : n ? n + (n === 1 ? ' unsaved change' : ' unsaved changes') : 'No changes';
        $('cf-state').classList.toggle('bad', c.errors.length > 0);
        $('cf-save').disabled = !n || c.errors.length > 0 || ['checking'].includes(P.dp.state);
        $('cf-discard').disabled = !n && !c.errors.length;
    },
    async save() {
        const c = PANES.config.collect();
        if (c.errors.length || !c.changes.length) return;
        const btn = $('cf-save'); btn.disabled = true; btn.textContent = 'Saving...';
        const ok = await savePatch(c.patch, c.changes, 'config', 'mgCfgErr');
        if (!ok && $('cf-save')) { $('cf-save').textContent = 'Review and save'; PANES.config.update(); }
    }
};

// ── How it is built and started ────────────────────────────
// The same fields in the deploy dialog and in Configuration. An ATS that does not know them says so by leaving them out of its answers.
// Compose has no worker processes of ATS: its containers start what the file says.
const limitKeys = runtime => runtime === 'compose' ? ['max_memory_mb', 'cpu_quota'] : ['workers', 'max_memory_mb', 'cpu_quota'];
const BUILD_FIELDS = { python: ['app_server', 'build_command'], node: ['build_command', 'start_command'], static: ['build_command', 'static_dir'], compose: ['compose_service', 'container_port', 'compose_file'] };
// `found`: what ATS read in the Compose file, {file, files, web, port, services}.
function buildFieldsHtml(prefix, runtime, v, found) {
    const c = found || {}, names = (c.services || []).map(s => s.name);
    const field = {
        compose_service: () => `<div class="mg-f"><label for="${prefix}-compose_service">Part that answers visitors <span class="mg-opt">optional</span></label><input class="filter-input" id="${prefix}-compose_service" value="${esc(v.compose_service || '')}" placeholder="${esc(c.web || 'web')}" maxlength="63" spellcheck="false" autocapitalize="off" autocomplete="off"${names.length ? ` list="${prefix}-parts"` : ''}>
            ${names.length ? `<datalist id="${prefix}-parts">${names.map(n => `<option value="${esc(n)}"></option>`).join('')}</datalist>` : ''}
            <p class="mg-hint">${names.length ? `The Compose file has ${names.map(n => `<code>${esc(n)}</code>`).join(', ')}. ` : 'A service of the Compose file. '}${c.web ? `Left empty, it is <code>${esc(c.web)}</code>.` : 'Left empty, ATS takes the one that publishes a port.'} Only this part can be reached from outside.</p></div>`,
        container_port: () => `<div class="mg-f"><label for="${prefix}-container_port">Port inside its container <span class="mg-opt">optional</span></label><input class="filter-input" id="${prefix}-container_port" type="number" inputmode="numeric" min="1" max="65535" value="${esc(v.container_port || '')}" placeholder="${esc(c.port || '')}">
            <p class="mg-hint">Left empty, ATS reads it from the Compose file.</p></div>`,
        compose_file: () => `<div class="mg-f"><label for="${prefix}-compose_file">Compose file <span class="mg-opt">optional</span></label><input class="filter-input" id="${prefix}-compose_file" value="${esc(v.compose_file || '')}" placeholder="${esc(c.file || 'compose.yaml')}" maxlength="200" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">Only when it has another name than usual, such as <code>deploy/compose.prod.yml</code>.</p></div>`,
        app_server: () => `<div class="mg-f"><label for="${prefix}-app_server">Kind of app</label><select class="filter-input" id="${prefix}-app_server"><option value="">WSGI: Flask, Django, Bottle</option><option value="asgi"${v.app_server === 'asgi' ? ' selected' : ''}>ASGI: FastAPI, Starlette, Quart</option></select>
            <p class="mg-hint">ATS installs the server this kind needs. An app that uses WebSockets and keeps people in memory should have one worker.</p></div>`,
        build_command: () => `<div class="mg-f"><label for="${prefix}-build_command">Build command <span class="mg-opt">optional</span></label><input class="filter-input" id="${prefix}-build_command" value="${esc(v.build_command || '')}" placeholder="${runtime === 'python' ? 'python manage.py collectstatic --noinput' : 'npm run build'}" maxlength="500" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">${runtime === 'python' ? 'Runs after the packages are installed, before the start.' : 'Leave empty when there is nothing to build.'} One command, without <code>&amp;&amp;</code>.</p></div>`,
        start_command: () => `<div class="mg-f"><label for="${prefix}-start_command">Start command <span class="mg-opt">optional</span></label><input class="filter-input" id="${prefix}-start_command" value="${esc(v.start_command || '')}" placeholder="npm start" maxlength="500" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">The app must listen on the port in the <code>PORT</code> variable.</p></div>`,
        static_dir: () => `<div class="mg-f"><label for="${prefix}-static_dir">Folder with the finished files</label><input class="filter-input" id="${prefix}-static_dir" value="${esc(v.static_dir || '')}" placeholder="dist" maxlength="200" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">Inside the repository. It holds the <code>index.html</code>. A dot (<code>.</code>) is the repository itself.</p></div>`
    };
    return (BUILD_FIELDS[runtime] || []).map(k => field[k]()).join('');
}
// {values, ok}: what the fields say, null for an empty one.
function readBuildFields(prefix, runtime, root) {
    const values = {}; let ok = true;
    (BUILD_FIELDS[runtime] || []).forEach(k => {
        const el = qs(`#${prefix}-${k}`, root); if (!el) return;
        const v = el.value.trim();
        values[k] = k === 'container_port' && /^\d+$/.test(v) ? +v : v || null;
        const err = k === 'container_port' ? (v && (!/^\d+$/.test(v) || +v < 1 || +v > 65535) ? 'The port must be between 1 and 65535' : '')
            : k === 'compose_file' ? (v && (!/\.ya?ml$/.test(v) || /^\//.test(v) || v.split('/').includes('..')) ? 'A .yml or .yaml file inside the repository' : '')
            : k.endsWith('_command') && /&&|\|\||[;|<>]/.test(v.replace(/"[^"]*"|'[^']*'/g, '')) ? 'One command only. Put several steps in a script in the repository, or in package.json, and name that.'
            : k === 'static_dir' && (/^\//.test(v) || v.split('/').includes('..')) ? 'A folder inside the repository, such as dist' : '';
        if (el.tagName === 'INPUT') fieldErr(el, err);
        if (err) ok = false;
    });
    return { values, ok };
}
const nodeInstallHtml = () => `<button type="button" class="term-btn" data-act="dep-install" data-dep="nodejs-lts">Install Node.js for newer apps</button>`;
function nodeLine(d) {
    const own = (mg.deps || {})['nodejs-lts'], sys = (mg.deps || {}).node;
    if (!own || !['node', 'static'].includes(d.runtime) || (d.runtime === 'static' && !d.build_command)) return '';
    const text = d.node ? `Built and run with Node.js ${esc((own.version || '').replace(/^v/, '') || d.node)}, which ATS installed.` : `Uses this server's Node.js${sys && sys.ok ? ' ' + esc(sys.version.replace(/^v/, '')) : ', which is missing'}.`;
    return `<p class="mg-hint">${text}${own.installable ? ' An app that needs a newer one can have it; the server\'s own stays as it is.' : ''}</p>${own.installable ? `<div class="mg-btnrow">${nodeInstallHtml()}</div>` : ''}`;
}
function initBuildForm() {
    const d = P.d, box = $('mgp-build');
    if (!BUILD_FIELDS[d.runtime] || !('build_command' in d)) { box.hidden = true; box.innerHTML = ''; return; }
    box.hidden = false;
    box.innerHTML = `<h3 class="mg-config-res-h" id="mgBuildTitle">Build and start</h3><form class="mg-form" id="mgBuild" novalidate autocomplete="off">
        ${buildFieldsHtml('cb', d.runtime, d, d.compose)}
        ${nodeLine(d)}
        <p class="mg-hint">${d.runtime === 'python' ? 'Saving installs what is needed and restarts the service.' : 'The new build is made while the site keeps running. If it fails, the running version stays.'}</p>
        <div class="mg-formbar"><span class="mg-fstate" id="cb-state" aria-live="polite"></span><button type="submit" class="dk-primary mg-lg" id="cb-save">Build now</button></div></form>`;
    const form = $('mgBuild');
    const changed = values => Object.keys(values).filter(k => (values[k] || null) !== ((k === 'static_dir' ? d.static_dir || '.' : d[k]) || null));
    const upd = () => {
        const r = readBuildFields('cb', d.runtime, form), n = changed(r.values).length;
        $('cb-state').textContent = !r.ok ? 'Something to fix' : n ? n + (n === 1 ? ' unsaved change' : ' unsaved changes') : 'No changes';
        $('cb-state').classList.toggle('bad', !r.ok);
        $('cb-save').textContent = n ? 'Save and build' : 'Build now';
        $('cb-save').disabled = !r.ok;
    };
    form.addEventListener('input', upd);
    form.addEventListener('submit', async e => {
        e.preventDefault();
        const r = readBuildFields('cb', d.runtime, form); if (!r.ok) return;
        const names = { build_command: 'Build command', start_command: 'Start command', static_dir: 'Folder with the finished files', app_server: 'Kind of app', compose_file: 'Compose file', compose_service: 'Part that answers visitors', container_port: 'Port inside its container' };
        const rows = changed(r.values).map(k => ({ key: k, label: names[k], from: d[k] || '—', to: r.values[k] || '—' }));
        const run = isRunning(curSvc());
        if (!await confirmDlg({ title: (rows.length ? 'Save and build ' : 'Build ') + P.name + '?', confirm: rows.length ? 'Save and build' : 'Build now',
            body: (rows.length ? diffHtml(rows) : '') + `<p>${run ? 'The service restarts once the build is done. If the build fails, or the app does not answer, the version that runs now stays.' : 'The service is stopped and stays stopped.'}</p>` })) return;
        adoptJob(await POST(svcPath(P.name, '/build'), r.values), 'Building', true);
    });
    upd();
}

// ── Resources ──────────────────────────────────────────────
PANES.resources = {
    init() {
        const d = P.d, lim = Object.assign({}, DEFAULT_LIMITS, d.limits || {}), def = Object.assign({ workers: 4, max_memory_mb: 512, cpu_quota: 50 }, d.defaults || {});
        P.lim = lim; P.def = def;
        const hint = {
            workers: d.runtime === 'python' ? 'Gunicorn worker processes. More workers use more memory.' : 'Used by the Python runtime. Stored for other runtimes but not applied.',
            max_memory_mb: d.runtime === 'compose' ? 'For each container of the app. Over the limit that container is killed and started again.' : d.runtime === 'docker' ? 'Passed to the container as --memory. Over the limit the container is killed.' : 'Systemd MemoryMax for the service. Over the limit the process is killed.',
            cpu_quota: d.runtime === 'compose' ? '100% is one core. For each container of the app.' : d.runtime === 'docker' ? '100% is one core. Passed to the container as --cpus.' : '100% is one core. Systemd CPUQuota for the service.'
        };
        $('mgp-resources').innerHTML = `<form class="mg-form" id="mgRes" novalidate autocomplete="off">
            <div id="mgResErr"></div>
            <p class="mg-lead">Limits for <b>${esc(d.name)}</b>. The default beside each field is what new deployments start with; change the defaults in Settings.</p>
            <div class="mg-resbox">${limitKeys(d.runtime).map(k => resFieldHtml('rs', k, d[k], def[k], lim[k], hint[k] + ' ')).join('')}</div>
            <div class="mg-formbar"><span class="mg-fstate" id="rs-state" aria-live="polite">No changes</span>
                <button type="button" class="term-btn mg-lg" id="rs-all">Reset all to defaults</button>
                <button type="submit" class="dk-primary mg-lg" id="rs-save" disabled>Review and save</button></div></form>`;
        const f = $('mgRes');
        bindRes(f, 'rs', def, lim, () => PANES.resources.update());
        $('rs-all').addEventListener('click', () => {
            limitKeys(P.d.runtime).forEach(k => { const b = qs(`[data-reset="${k}"]`, f); if (!b.disabled) b.click(); });
            $('rs-all').focus();
        });
        f.addEventListener('submit', e => { e.preventDefault(); PANES.resources.save(); });
        PANES.resources.update();
    },
    collect() {
        const d = P.d, f = $('mgRes'), patch = {}, changes = [], errors = [];
        limitKeys(P.d.runtime).forEach(k => {
            const r = readRes(f, 'rs', k, P.lim[k]);
            if (r.err) errors.push(r.err);
            else if (r.value !== d[k]) {
                patch[k] = r.value;
                const u = RES[k].unit === '%' ? '%' : RES[k].unit === 'MB' ? ' MB' : '';
                changes.push({ key: k, label: RES[k].label, from: d[k] + u, to: r.value + u });
            }
        });
        return { patch, changes, errors };
    },
    update() {
        if (!$('mgRes')) return;
        const c = PANES.resources.collect(), n = c.changes.length;
        P.dirty.resources = n > 0;
        $('rs-state').textContent = c.errors.length ? c.errors.length + (c.errors.length === 1 ? ' problem to fix' : ' problems to fix') : n ? n + (n === 1 ? ' unsaved change' : ' unsaved changes') : 'No changes';
        $('rs-state').classList.toggle('bad', c.errors.length > 0);
        $('rs-save').disabled = !n || c.errors.length > 0;
        const allDef = limitKeys(P.d.runtime).every(k => parseInt($('rs-' + k).value, 10) === P.def[k]);
        $('rs-all').disabled = allDef;
    },
    async save() {
        const c = PANES.resources.collect();
        if (c.errors.length || !c.changes.length) return;
        const btn = $('rs-save'); btn.disabled = true; btn.textContent = 'Saving...';
        const ok = await savePatch(c.patch, c.changes, 'resources', 'mgResErr');
        if (!ok && $('rs-save')) { $('rs-save').textContent = 'Review and save'; PANES.resources.update(); }
    }
};

// ── Logs ───────────────────────────────────────────────────
const LOG_SOURCES = ['stdout', 'stderr', 'access', 'error', 'journal'];
const logCls = l => /\b(ERROR|CRITICAL|FATAL|Traceback|Exception)\b/.test(l) ? 'log-error' : /\bWARN(ING)?\b/i.test(l) ? 'log-warning' : /\bDEBUG\b/.test(l) ? 'log-debug' : '';

PANES.logs = {
    init() {
        const L = P.logs;
        $('mgp-logs').innerHTML = `<div class="mg-logs">
            <div class="mg-logtools">
                <div class="mg-srcs" id="mgSrcs" role="group" aria-label="Log source">${(LOG_SOURCES.includes(L.source) ? LOG_SOURCES : [...LOG_SOURCES, L.source]).map(s => `<button class="dk-chip${s === L.source ? ' active' : ''}" data-src="${s}" aria-pressed="${s === L.source}">${esc(s.replace('job:', ''))}<b></b></button>`).join('')}</div>
                <div class="mg-logrow">
                    <label class="mg-sel"><span class="sr-only">Lines</span><select class="filter-input" id="mgLogLines" aria-label="Number of lines">${[100, 300, 1000, 5000].map(n => `<option${n === L.lines ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
                    <input class="filter-input mg-logfilter" id="mgLogGrep" type="search" placeholder="Filter lines (case-insensitive)" aria-label="Filter log lines" autocomplete="off" value="${esc(L.grep)}">
                    <label class="toggle-label"><input type="checkbox" id="mgLogFollow"><span>Follow</span></label>
                    <button class="term-btn" id="mgLogRefresh">Refresh</button>
                    <button class="term-btn" id="mgLogDl">Download</button>
                    <button class="term-btn" id="mgLogClear">Clear</button>
                </div>
            </div>
            <div class="log-viewer mg-logview" id="mgLogView" tabindex="0" role="region" aria-label="Log output"><div class="mg-skel-pad">${skelRows(6)}</div></div>
            <div class="mg-logfoot" id="mgLogFoot"></div></div>`;
        const el = $('mgp-logs');
        el.addEventListener('click', e => {
            const s = e.target.closest('[data-src]');
            if (s && !s.disabled) { P.logs.source = s.dataset.src; P.logs.first = true; qsa('[data-src]', el).forEach(b => { b.classList.toggle('active', b === s); b.setAttribute('aria-pressed', String(b === s)); }); loadLogs(); }
        });
        $('mgLogLines').addEventListener('change', e => { P.logs.lines = +e.target.value; P.logs.first = true; loadLogs(); });
        let t; $('mgLogGrep').addEventListener('input', e => { clearTimeout(t); t = setTimeout(() => { P.logs.grep = e.target.value.trim(); P.logs.first = true; loadLogs(); }, 400); });
        $('mgLogFollow').addEventListener('change', e => { P.logs.follow = e.target.checked; PANES.logs.show(); });
        $('mgLogRefresh').addEventListener('click', () => { P.logs.first = true; loadLogs(true); });
        $('mgLogDl').addEventListener('click', () => {
            const L2 = P.logs; if (!L2.data) return;
            atsSaveFile(`${P.name}-${L2.source.replace(':', '-')}.log`, 'text/plain', L2.data.lines.join('\n') + '\n');
        });
        $('mgLogClear').addEventListener('click', async () => {
            const src = P.logs.source;
            const ok = await confirmDlg({ title: `Clear ${src.replace('job:', '')} log?`, body: `<p>The file for <b>${esc(P.name)}</b> is truncated, not deleted. Lines already written are lost.</p>`, confirm: 'Clear log', danger: true });
            if (!ok) return;
            const r = await POST(svcPath(P.name, '/logs/clear'), { source: src });
            toast(r.ok ? `Cleared ${src.replace('job:', '')} log` : r.error, !r.ok);
            if (r.ok) loadLogs();
        });
        loadLogs();
    },
    show() {
        stopFollow();
        if (P.logs.follow && P.tab === 'logs') P.timers.follow = setInterval(() => { if (!document.hidden) loadLogs(); }, 3000);
    }
};

// Workers and scheduled tasks (background.js)
PANES.jobs = {
    init() { window.atsBackground.open($('mgp-jobs'), P.name); },
    show() { window.atsBackground.follow(() => panelOpen() && P.tab === 'jobs'); }
};
// Visits and errors over time, as Cloudflare counted them (visits.js)
PANES.visits = {
    init() { window.atsVisits.open($('mgp-visits'), P.name); },
    show() {}
};
// Test copies of a branch or pull request (previews.js)
PANES.tests = {
    init() { window.atsPreviews.open($('mgp-tests'), P.name); },
    show() { window.atsPreviews.follow(() => panelOpen() && P.tab === 'tests'); }
};
// Who may open the site (private.js)
PANES.private = {
    init() { window.atsPrivate.open($('mgp-private'), P.name); },
    show() {}
};
window.mgShowLog = source => {                              // the log of a job, in the Logs tab
    Object.assign(P.logs, { source, first: true, chosen: true, grep: '' });
    P.inited.delete('logs');
    showTab('logs');
};

const LOG_LABEL = { stdout: 'stdout', stderr: 'stderr', access: 'access', error: 'error', journal: 'journal' };

async function loadLogs(manual) {
    const L = P.logs, gen = P.gen, name = P.name;
    if (!L) return;
    const want = `${L.source}|${L.lines}|${L.grep}`;
    const fresh = L.first || want !== L.shown;           // another log, length or filter: the lines on screen belong to something else
    // Follow re-reads every 3 s: one at a time is enough. A click (another source, Refresh) always goes through, so it is never
    // swallowed while an older read is still on its way, and only the newest answer is drawn.
    if (L.busy && !fresh && !manual) return;
    const mine = L.seq = (L.seq || 0) + 1;
    L.busy = true;
    const before = $('mgLogView'), foot = $('mgLogFoot'), refresh = $('mgLogRefresh');
    clearTimeout(L.slow);
    if (before && fresh) {
        before.innerHTML = loadingBlock(`Loading the ${esc(LOG_LABEL[L.source] || L.source.replace('job:', ''))} log${L.grep ? ' (filtered)' : ''}…`);
        before.setAttribute('aria-busy', 'true');
        L.slow = loadingSlowLater(before);
        if (foot) foot.textContent = '';
    } else if (before && manual) {
        before.classList.add('is-refreshing');
        if (foot) foot.textContent = 'Refreshing…';
    }
    if (refresh && (fresh || manual)) { refresh.disabled = true; refresh.textContent = 'Loading…'; }
    const q = `?source=${L.source}&lines=${L.lines}` + (L.grep ? '&grep=' + encodeURIComponent(L.grep) : '');
    const r = await GET(svcPath(name, '/logs') + q);
    if (mine !== L.seq) return;                            // a newer read owns the view now
    L.busy = false;
    clearTimeout(L.slow);
    if (gen !== P.gen || !$('mgLogView')) return;
    const view2 = $('mgLogView');
    view2.classList.remove('is-refreshing');
    view2.removeAttribute('aria-busy');
    if ($('mgLogRefresh')) { $('mgLogRefresh').disabled = false; $('mgLogRefresh').textContent = 'Refresh'; }
    if (!r.ok) { view2.innerHTML = `<div class="mg-pad">${errBlock(r, 'logs-retry')}</div>`; $('mgLogFoot').textContent = ''; L.shown = null; return; }
    L.shown = want;
    const view = view2;
    L.data = r.data;
    for (const s of r.data.sources || []) if (s.id.startsWith('job:') && !qs(`[data-src="${s.id}"]`, $('mgSrcs'))) {      // a job's own log
        $('mgSrcs').insertAdjacentHTML('beforeend', `<button class="dk-chip" data-src="${esc(s.id)}" aria-pressed="false">${esc(s.label)}<b></b></button>`);
    }
    qsa('[data-src]', $('mgSrcs')).forEach(b => {
        const have = r.data.sources || [], s = have.find(x => x.id === b.dataset.src);
        const gone = have.length > 0 && (!s || !s.exists);
        b.disabled = gone;
        b.title = gone ? 'This log is not available for this service' : '';
        qs('b', b).textContent = s ? (s.exists ? fmtBytes(s.size_bytes) : 'n/a') : have.length ? 'n/a' : '';
    });
    const lines = r.data.lines || [];
    // The tab opens on the log that has something in it: an app that logs through gunicorn leaves stdout empty, and that read as "no logs".
    if (!lines.length && !L.grep && !L.chosen) {
        const other = (r.data.sources || []).find(x => x.exists && x.size_bytes > 0 && x.id !== 'access' && !x.id.startsWith('job:') && x.id !== L.source);
        L.chosen = true;
        const button = other && qs(`[data-src="${other.id}"]`, $('mgSrcs'));
        if (button) { button.click(); return; }
    }
    L.chosen = true;
    const atEnd = view.scrollHeight - view.scrollTop - view.clientHeight < 60;
    view.innerHTML = lines.length
        ? lines.map(l => `<div class="log-line ${logCls(l)}">${esc(l)}</div>`).join('')
        : `<div class="log-empty">${L.grep ? 'No lines match the filter.' : 'This log is empty.'}</div>`;
    if (L.first || atEnd || L.follow) view.scrollTop = view.scrollHeight;
    L.first = false;
    $('mgLogFoot').textContent = `${lines.length} lines shown${L.grep ? ' (filtered)' : ''} · file size ${fmtBytes(r.data.size_bytes)} · updated ${new Date().toLocaleTimeString('en-GB')}`;
    if (before && fresh) qs('.dk-chip.active', $('mgSrcs'))?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    $('mgLogClear').disabled = L.source === 'journal';
    $('mgLogClear').title = L.source === 'journal' ? 'The journal is managed by systemd and cannot be cleared here' : '';
}
$('mgPanel').addEventListener('click', e => { if (e.target.closest('[data-act="logs-retry"]')) loadLogs(true); });

// Keep the latest inline result visible through service refreshes. Each slot
// owns one subscription, tied to the current panel, so an old job cannot paint
// another service's panel after navigation.
const inlineJobs = new Map();
function paintInlineJob(id, job, render) {
    const old = inlineJobs.get(id);
    if (old) old.job.subs.delete(old.paint);
    inlineJobs.delete(id);
    const box = $(id);
    if (!box) return;
    if (!job) { box.innerHTML = ''; return; }
    const gen = P.gen, name = P.name;
    const paint = current => {
        if ($(id) !== box || P.gen !== gen || P.name !== name) {
            current.subs.delete(paint); return;
        }
        box.innerHTML = render(current);
        if (current.status !== 'running') current.subs.delete(paint);
    };
    inlineJobs.set(id, { job, paint });
    if (job.status === 'running') job.subs.add(paint);
    paint(job);
}

// ── Backups ────────────────────────────────────────────────
const locBadge = l => `<span class="mg-loc ${l === 'gdrive' ? 'gd' : ''}">${l === 'gdrive' ? 'Google Drive' : 'On this server'}</span>`;
const rcloneOk = () => !!(mg.deps && mg.deps.rclone && mg.deps.rclone.ok);

PANES.backups = {
    init() {
        $('mgp-backups').innerHTML = `
            <div class="mg-bkbar">
                <button class="dk-primary mg-lg" id="bkLocal">Create backup</button>
                <button class="term-btn mg-lg" id="bkDrive"${rcloneOk() ? '' : ' disabled'} title="${rcloneOk() ? '' : esc((mg.deps && mg.deps.rclone && mg.deps.rclone.hint) || 'rclone is not available')}">Create and upload to Google Drive</button>
                <span class="mg-muted mg-bkhint">${rcloneOk() ? '' : 'Drive uploads need rclone, install it under Settings, This server.'}</span>
            </div>
            <div id="mgBkTest" class="mg-muted" aria-live="polite"></div>
            <div id="mgBkJob"></div>
            <div id="mgBkList" aria-live="polite"><div class="mg-pane-skel">${skelRows(4)}</div></div>`;
        const start = async gd => {
            const r = await POST('/backups', { name: P.name, gdrive: gd });
            adoptJob(r, 'Backing up', false);
            PANES.backups.job();
        };
        $('bkLocal').addEventListener('click', () => start(false));
        $('bkDrive').addEventListener('click', () => start(true));
        $('mgBkList').addEventListener('click', e => {
            const b = e.target.closest('[data-bk]');
            if (b) PANES.backups.act(b.dataset.bk, +b.dataset.i);
            if (e.target.closest('[data-act="bk-retry"]')) loadBackups();
        });
        loadBackups();
        PANES.backups.job();
    },
    show() { PANES.backups.job(); },
    job() {
        const j = [...mg.jobs.values()].reverse().find(x => x.name === P.name && ['backups.create', 'backups.restore', 'backups.verify'].includes(x.op));
        paintInlineJob('mgBkJob', j, x => jobBoxHtml(x) + (x.op === 'backups.verify' && x.status === 'done' ? `<p class="mg-note ${x.result?.data?.state && x.result.data.state !== 'passed' ? 'bad' : 'ok'}" role="status">${esc(resultSummary(x))}</p>` : ''));
    },
    async act(kind, i) {
        const b = P.bk && P.bk[i]; if (!b) return;
        if (kind === 'restore') {
            const ok = await confirmDlg({ title: 'Restore this backup?', danger: true, confirm: 'Restore backup',
                body: `<p>This stops <b>${esc(P.name)}</b>, replaces its files with the contents of <code>${esc(b.filename)}</code> (${esc(fmtDate(b.timestamp))}, ${fmtBytes(b.size_bytes)}) and starts it again. Files changed since then are lost.</p>` });
            if (!ok) return;
            adoptJob(await POST('/backups/restore', { name: P.name, filename: b.filename, source: b.location }), 'Restoring', false);
            PANES.backups.job();
        } else if (kind === 'test') {
            adoptJob(await POST('/backups/verify', { name: P.name, id: b.id }), 'Testing a backup of', false);
            PANES.backups.job();
        } else if (kind === 'delete') {
            const ok = await confirmDlg({ title: 'Delete this backup?', danger: true, confirm: 'Delete backup',
                body: `<p><code>${esc(b.filename)}</code> will be permanently removed from ${b.location === 'gdrive' ? 'Google Drive' : 'local storage'}.</p>` });
            if (!ok) return;
            const r = await DEL('/backups', b.id != null ? { id: b.id } : { filename: b.filename, source: b.location });
            toast(r.ok ? 'Backup deleted' : r.error, !r.ok);
            loadBackups(); loadDetail();
        }
    }
};

async function loadBackups() {
    const gen = P.gen, name = P.name;
    const r = await GET('/backups?name=' + encodeURIComponent(name));
    if (gen !== P.gen || !$('mgBkList')) return;
    if (!r.ok) { $('mgBkList').innerHTML = errBlock(r, 'bk-retry'); return; }
    const rows = P.bk = (r.data.backups || []).slice().sort((a, b) => String(b.timestamp).localeCompare(String(a.timestamp)));
    $('mgBkList').innerHTML = rows.length
        ? `<div class="mg-tablewrap"><table class="mg-mini mg-bktable"><thead><tr><th scope="col">Backup</th><th scope="col">Where</th><th scope="col">Size</th><th scope="col">Created</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows.map((b, i) =>
            `<tr><td data-label="Backup"><code>${esc(b.filename)}</code>${b.encrypted ? ' ' + flag('ok', 'encrypted') : ''}</td><td data-label="Where">${locBadge(b.location)}</td><td data-label="Size">${fmtBytes(b.size_bytes)}</td>
             <td data-label="Created" title="${esc(fmtDate(b.timestamp))}">${esc(fmtAgo(b.timestamp))}</td>
             <td class="mg-bkact">${b.id != null ? `<button class="term-btn" data-bk="test" data-i="${i}" aria-label="Test ${esc(b.filename)}">Test</button>` : ''}<button class="term-btn" data-bk="restore" data-i="${i}" aria-label="Restore ${esc(b.filename)}">Restore</button><button class="term-btn mg-del" data-bk="delete" data-i="${i}" aria-label="Delete ${esc(b.filename)}">Delete</button></td></tr>`).join('')}</tbody></table></div>`
        : emptyBlock('No backups yet', 'Create a local backup, or upload one to Google Drive when rclone is set up.');
    const t = await GET('/backups/tests?name=' + encodeURIComponent(name));       // an older ATS does not know this
    if (gen !== P.gen || !$('mgBkTest')) return;
    const last = t.ok && t.data.tests[0], lines = last ? [last.local, last.gdrive].filter(Boolean) : [];
    $('mgBkTest').innerHTML = !t.ok ? '' : lines.length ? lines.map(x => `<p class="mg-note ${x.state === 'passed' ? 'ok' : 'bad'}"><b>${x.location === 'gdrive' ? 'Last test of the Google Drive copy' : 'Last test restore'}</b>, ${esc(fmtAgo(x.at))}. ${esc(testWords(x))}</p>`).join('')
        : rows.length ? '<p class="mg-hint">No backup of this service has been test-restored yet. ATS does it by itself, or press Test.</p>' : '';
}

// ── Git & Webhook ──────────────────────────────────────────
const RESULT_CLS = { accepted: 'ok', updated: 'ok', dispatched: 'ok', rejected_signature: 'bad', failed: 'bad', busy: 'warn', skipped: 'warn', interrupted: 'warn', ignored: '', ignored_branch: '', ignored_event: '' };

PANES.hook = {
    init() {
        $('mgp-hook').innerHTML = `<div id="mgHook"><div class="mg-pane-skel">${skelRows(5)}</div></div>`;
        $('mgHook').addEventListener('click', e => PANES.hook.click(e));
        $('mgHook').addEventListener('change', e => { if (e.target.id === 'hkAuto') PANES.hook.setAuto(e.target.checked, e.target); });
        loadHook();
    },
    show() { PANES.hook.job(); },
    job() {
        const j = [...mg.jobs.values()].reverse().find(x => x.name === P.name && x.op === 'webhook.test');
        paintInlineJob('hkJob', j, jj => jobBoxHtml(jj) + (jj.status === 'done' ? `<p class="mg-note ${jj.result.data && jj.result.data.ok ? '' : 'bad'}">${esc(resultSummary(jj))}</p>` : ''));
    },
    async click(e) {
        const b = e.target.closest('[data-hk]'); if (!b) return;
        const h = P.hook, s = h && h.service, name = P.name;
        switch (b.dataset.hk) {
            case 'reveal': P.hookReveal = !P.hookReveal; renderHook(); $('mgHook').querySelector('[data-hk=reveal]')?.focus({ preventScroll: true }); break;
            case 'copy-url': copyText(s.url, 'Webhook URL'); break;
            case 'copy-central-url': copyText(P.hookCentral.payload_url, 'Webhook URL'); break;
            case 'copy-central-secret': copyText(P.hookCentral.secret, 'Secret'); break;
            case 'connect': b.disabled = true; b.textContent = 'Connecting…'; await connectHook(false); break;
            case 'rotate-central': {
                const ok = await confirmDlg({ title: 'Rotate the webhook secret?', danger: true, confirm: 'Rotate secret',
                    body: '<p>The old secret stops working immediately. The Monitor then changes it on the repository as well. If it cannot, it says so and you change it there by hand.</p>' });
                if (ok && await changeCentralHook('rotate')) await connectHook(true);
                break;
            }
            case 'add-hook': {
                const host = hookHost();
                const ok = await confirmDlg({ title: `Set the webhook on ${host}?`, confirm: 'Set webhook',
                    body: `<p>The Monitor adds its push webhook to <b>${esc(repoShort(hookRepo()))}</b>, or puts the one that is there right. Pushes to <code>${esc(s.branch)}</code> then reach <b>${esc(name)}</b>.</p>` });
                if (!ok) break;
                b.disabled = true; b.textContent = 'Setting…';
                await connectHook(true);
                break;
            }
            case 'copy-map': copyText(`sudo python3 app.py server map --from-service ${P.name}`, 'Command'); break;
            case 'copy-secret': copyText(s.secret, 'Secret'); break;
            case 'rotate': {
                const ok = await confirmDlg({ title: 'Rotate the webhook secret?', danger: true, confirm: 'Rotate secret',
                    body: '<p>The old secret stops working immediately. Update the secret in the GitHub webhook settings, or deliveries will be rejected with 401 until you do.</p>' });
                if (!ok) break;
                const r = await POST(svcPath(name, '/webhook'), { rotate_secret: true });
                if (r.ok) { P.hook = r.data; P.hookReveal = true; renderHook(); toast('Secret rotated. Copy the new one into GitHub.'); loadDetail(); } else toast(r.error, true);
                break;
            }
            case 'test': {
                const r = await POST(svcPath(name, '/webhook/test'), {});
                adoptJob(r, 'Testing webhook', false);
                PANES.hook.job();
                break;
            }
            case 'pull': {
                const ok = await confirmDlg({ title: 'Pull and update now?', confirm: 'Pull now', body: `<p>Fetches the latest commit of <b>${esc(s.branch)}</b>, rebuilds if needed and restarts <b>${esc(name)}</b>. Same path a webhook delivery uses.</p>` });
                if (ok) adoptJob(await POST(svcPath(name, '/action'), { action: 'update' }), 'Updating', true);
                break;
            }
            case 'retry': loadHook(); break;
        }
    },
    async setAuto(on, input) {
        input.disabled = true;
        const r = await POST(svcPath(P.name, '/webhook'), { auto_update: on });
        if (r.ok) { P.hook = r.data; toast(on ? 'Auto-update turned on' : 'Auto-update turned off'); loadDetail(); } else toast(r.error, true);
        renderHook();
    }
};

async function loadHook() {
    const gen = P.gen;
    const r = await GET(svcPath(P.name, '/webhook'));
    if (gen !== P.gen || !$('mgHook')) return;
    if (!r.ok) { $('mgHook').innerHTML = errBlock(r, 'hk-retry'); $('mgHook').querySelector('[data-act="hk-retry"]')?.addEventListener('click', loadHook); return; }
    P.hook = r.data;
    P.hookCentral = null;
    if (r.data.listener && r.data.listener.centralized) {
        // The Monitor receives this service's pushes, and keeps its address and secret: ask it.
        P.hookCentral = await centralHook();
        if (gen !== P.gen || !$('mgHook')) return;
    }
    renderHook();
}

async function centralHook() {
    const sid = window.atsTarget && window.atsTarget.id;
    try {
        const reply = await fetch(`/api/servers/${encodeURIComponent(sid)}/webhook/${encodeURIComponent(P.name)}`, { credentials: 'same-origin' });
        const body = await reply.json().catch(() => null);
        return reply.ok && body && body.data ? Object.assign({ known: true }, body.data) : { known: false, error: (body && body.error) || 'HTTP ' + reply.status };
    } catch { return { known: false, error: 'The monitor did not respond' }; }
}

const hookRepo = () => String(P.d.repo_url || '').replace(/^(https?:\/\/)[^/@]*@/, '$1');
const hookHost = () => repoShort(hookRepo()).split('/')[0];
// Route the repository's pushes to this service and set the webhook on it with the connected account. Where the Monitor has no
// access to the repository, the address and the secret are shown instead, to be added there by hand.
async function connectHook(only) {
    const name = P.name, gen = P.gen, branch = P.hook.service.branch;
    try {
        const reply = await fetch('/api/git/webhook', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'ats-monitor' },
            body: JSON.stringify({ repository: hookRepo(), server_id: window.atsTarget && window.atsTarget.id, service: name, branch }) });
        const body = await reply.json().catch(() => null);
        if (!reply.ok || !body || !body.ok) throw new Error((body && body.error) || 'HTTP ' + reply.status);
        toast(`Webhook ${body.data.created ? 'added' : 'set'} on ${hookHost()}`);
    } catch (error) {
        if (gen !== P.gen) return;
        toast('The Monitor could not set it on the repository: ' + error.message, true);
        P.hookReveal = true;
        if (!only) { await changeCentralHook('connect', true); return; }
    }
    if (gen === P.gen) loadHook();
}

async function changeCentralHook(action, byHand) {
    const sid = window.atsTarget && window.atsTarget.id;
    try {
        const r = await window.atsServers.change(`/api/servers/${encodeURIComponent(sid)}/webhook/${encodeURIComponent(P.name)}`, { action });
        P.hookCentral = Object.assign({ known: true }, r.data);
        P.hookReveal = true;
        renderHook();
        if (!byHand) toast(action === 'connect' ? 'Connected.' : 'Secret rotated.');
        return true;
    } catch (error) { toast(error.message || 'Could not change the webhook', true); return false; }
}

function renderHook() {
    const h = P.hook, el = $('mgHook'); if (!h || !el) return;
    const s = h.service, l = h.listener || {}, d = P.d, g = d.git || {};
    if (!s) { el.innerHTML = emptyBlock('No webhook for this service', 'ats did not return webhook details for it.'); return; }
    const mask = '&bull;'.repeat(24);
    const ev = s.last_events || [];
    const central = l.centralized ? (P.hookCentral || { known: false }) : null;
    // The Monitor receives the deliveries of a service on a joined server, checks the signature and hands them to that server.
    const branchOff = central && central.mapped && central.branch && central.branch !== s.branch;
    const centralHtml = !central ? '' : !central.known ? `<div class="mg-hook-warn" role="note"><b>Could not read this service's webhook from the Monitor.</b> ${esc(central.error || '')}</div>` : `
            <dl class="mg-dl mg-dl-wide">
                ${central.payload_url ? `<dt>Payload URL</dt><dd class="mg-copyrow"><code>${esc(central.payload_url)}</code><button class="term-btn" data-hk="copy-central-url" aria-label="Copy webhook URL">Copy</button></dd>` : ''}
                <dt>Secret</dt>${central.mapped
                    ? `<dd class="mg-copyrow"><code id="hkSecret">${P.hookReveal ? esc(central.secret) : mask}</code>
                    <span class="mg-secret-actions"><button class="term-btn" data-hk="reveal" aria-controls="hkSecret" aria-label="${P.hookReveal ? 'Hide' : 'Reveal'} webhook secret" aria-pressed="${!!P.hookReveal}">${P.hookReveal ? 'Hide' : 'Reveal'}</button><button class="term-btn" data-hk="copy-central-secret" aria-label="Copy webhook secret">Copy</button><button class="term-btn mg-del" data-hk="rotate-central">Rotate secret</button></span></dd>`
                    : `<dd><span class="mg-muted">Made when you connect this service.</span></dd>`}
                <dt>Pushes</dt><dd>${central.mapped ? flag('ok', 'connected') + ` <span class="mg-muted">${esc(central.repository)} · branch ${esc(central.branch)}</span>` : flag('bad', 'not connected: pushes are refused')}${branchOff ? ' ' + flag('warn', `this service deploys ${esc(s.branch)}`) : ''}</dd>
                <dt>Delivered by</dt><dd><span class="mg-muted">the Monitor, over this server's own connection to it</span></dd>
            </dl>
            ${!central.mapped ? `<div class="mg-hook-warn mg-hook-connect" role="note"><span><b>Not connected yet.</b> The Monitor adds the webhook to the repository, and pushes to <code>${esc(s.branch)}</code> then update this service.</span><button class="term-btn srv-primary" data-hk="connect">Connect webhook</button></div>` : ''}
            ${central.mapped && central.payload_url ? `<div class="mg-btnrow"><button class="term-btn" data-hk="add-hook">Set it on the repository</button></div>` : ''}`;
    const localHtml = central ? '' : `
            <dl class="mg-dl mg-dl-wide">
                <dt>Payload URL</dt><dd class="mg-copyrow"><code>${esc(s.url)}</code><button class="term-btn" data-hk="copy-url" aria-label="Copy webhook URL">Copy</button></dd>
                <dt>Secret</dt>${s.secret_in_sync === false
                    ? `<dd class="mg-copyrow"><span class="mg-muted" id="hkSecret">This service's webhook mapping has its own secret, shown once when the mapping was created. To see a secret here, rotate it: that creates a new one for both, then update GitHub.</span>
                    <span class="mg-secret-actions"><button class="term-btn mg-del" data-hk="rotate">Rotate secret</button></span></dd>`
                    : `<dd class="mg-copyrow"><code id="hkSecret">${P.hookReveal ? esc(s.secret) : mask}</code>
                    <span class="mg-secret-actions"><button class="term-btn" data-hk="reveal" aria-controls="hkSecret" aria-label="${P.hookReveal ? 'Hide' : 'Reveal'} webhook secret" aria-pressed="${!!P.hookReveal}">${P.hookReveal ? 'Hide' : 'Reveal'}</button><button class="term-btn" data-hk="copy-secret" aria-label="Copy webhook secret">Copy</button><button class="term-btn mg-del" data-hk="rotate">Rotate secret</button></span></dd>`}
                ${s.mapped === undefined || s.mapped === null ? '' : `<dt>Central receiver</dt><dd>${s.mapped ? flag('ok', 'mapped') + ` <span class="mg-muted">${esc(s.mapped_repository || '')}</span>` : flag('bad', 'not mapped: deliveries are rejected')}</dd>`}
                <dt>Listener</dt><dd>${flag(l.active ? 'ok' : 'bad', l.active ? 'active' : 'not running')} <span class="mg-muted">${esc(l.bind || '')}:${esc(l.port || '')}</span>${l.route_present === false ? ' ' + flag('warn', 'no Cloudflare route') : ''}</dd>
            </dl>
            ${s.mapped === false ? `<div class="mg-hook-warn" role="note"><b>Not connected to the webhook receiver yet.</b> GitHub deliveries for this service are rejected until it is mapped. Either open <b>Settings → Servers</b>, find this server's card and use <b>Add a webhook mapping</b> (it creates a new secret, shown once), or, to keep the secret above so an existing GitHub webhook needs no change, run on this server:
                <span class="mg-copyrow"><code>sudo python3 app.py server map --from-service ${esc(P.name)}</code><button class="term-btn" data-hk="copy-map" aria-label="Copy the map command">Copy</button></span></div>` : ''}`;
    el.innerHTML = `
        <section class="mg-hook-sec">
            <h3 class="mg-hook-title">Webhook connection</h3>${centralHtml}${localHtml}
            <label class="mg-switch"><input type="checkbox" id="hkAuto" role="switch"${s.auto_update ? ' checked' : ''}><span class="mg-track" aria-hidden="true"></span><span>Automatic updates</span></label>
            <p class="mg-hint">Pushes to <code>${esc(s.branch)}</code> ${s.auto_update ? 'rebuild and restart this service.' : 'are verified and recorded without updating this service.'}</p>
        </section>
        <section class="mg-hook-sec">
            <h3 class="mg-hook-title">Git source</h3>
            <dl class="mg-dl mg-dl-wide">${[['Repository', `<span class="mg-hook-repo">${esc(d.repo_url || '—')}</span>`], ['Branch', `<code>${esc(g.branch || s.branch)}</code>`], ['Commit', g.commit ? `<code>${esc(g.commit)}</code> ${esc(g.subject || '')}` : '—'],
                ['State', [g.dirty ? flag('warn', 'uncommitted changes') : '', g.behind ? flag('warn', g.behind + ' behind origin') : flag('ok', 'up to date')].join(' ')]].map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>
            <div class="mg-btnrow"><button class="term-btn mg-lg" data-hk="test">Test webhook</button><button class="term-btn mg-lg" data-hk="pull">Pull now</button></div>
            <div id="hkJob"></div>
        </section>
        <section class="mg-hook-sec"><h3 class="mg-hook-title">Recent deliveries</h3>
        ${ev.length ? `<div class="mg-tablewrap"><table class="mg-mini mg-evtable"><thead><tr><th scope="col">When</th><th scope="col">Event</th><th scope="col">Ref</th><th scope="col">Commit</th><th scope="col">Result</th><th scope="col">Message</th></tr></thead><tbody>${ev.slice(0, 20).map(x =>
            `<tr><td data-label="When"><time datetime="${esc(String(x.timestamp || ''))}">${esc(fmtDate(x.timestamp))}</time> <span class="mg-muted">${esc(fmtAgo(x.timestamp))}</span></td><td data-label="Event">${esc(x.event)}</td><td data-label="Ref">${x.ref ? `<code>${esc(String(x.ref).replace('refs/heads/', ''))}</code>` : '—'}</td><td data-label="Commit">${x.commit ? `<code>${esc(String(x.commit).slice(0, 7))}</code>` : '—'}</td>
             <td data-label="Result">${flag(RESULT_CLS[x.result] != null ? RESULT_CLS[x.result] : '', esc(String(x.result).replace(/_/g, ' ')))}</td><td data-label="Message" class="mg-evmsg">${esc(x.message)}</td></tr>`).join('')}</tbody></table></div>`
            : emptyBlock('No deliveries yet', 'Once the Git host sends a push, or you press Test webhook, it shows up here.')}</section>
        <details class="mg-details mg-gh"><summary>${central ? 'Add the webhook by hand' : 'GitHub setup'}</summary>
            <ol>
                <li>In the repository, open <b>Settings</b>, then <b>Webhooks</b>, then <b>Add webhook</b>.</li>
                <li>Payload URL: <code>${esc(central ? (central.payload_url || 'your webhook address') : s.url)}</code></li>
                <li>Content type: <code>application/json</code> (the form-encoded default also works).</li>
                <li>${central && !central.mapped ? 'Secret: press Connect webhook above; it is shown there.' : 'Secret: the secret shown above.'}</li>
                <li>Events: choose <b>Just the push event</b>. Leave SSL verification enabled.</li>
                <li>Pushes to <code>${esc(s.branch)}</code> ${s.auto_update ? 'update this service' : 'are recorded only (auto-update is off)'}. Pushes to other branches are ignored.</li>
            </ol></details>`;
    PANES.hook.job();
}

// ═══════════════════════════════════════════════════════════
//   DEPLOY DIALOG (stepper) -> live job log
// ═══════════════════════════════════════════════════════════
const D_STEPS = ['Source', 'Runtime', 'Address', 'Resources', 'Review'];
const D = { step: 0, v: null, dp: null, err: '' };
const defaultsOf = () => Object.assign({ runtime: 'python', branch: 'main', workers: 4, max_memory_mb: 512, cpu_quota: 50, container_port: 8000 }, (mg.settings && mg.settings.defaults) || {});
const limitsOf = () => Object.assign({}, DEFAULT_LIMITS, (mg.settings && mg.settings.limits) || {});

function freshDeploy() {
    const df = defaultsOf();
    return { name: '', repo_url: '', branch: df.branch, runtime: df.runtime === 'docker' && !dockerUsable() ? 'python' : df.runtime, domain: '', port: '', container_port: df.container_port,
        workers: df.workers, max_memory_mb: df.max_memory_mb, cpu_quota: df.cpu_quota, env: {}, auto_update: true, github_repo: '', github_url: '' };
}

// Opening the dialog never waits silently. It opens at once; settings (needed for the defaults) are fetched if missing, and
// the installed-tools check (slow: it runs every tool's --version) only matters when the default runtime is Docker, so
// otherwise it finishes in the background and the Runtime step is redrawn when it lands. A second click while opening, or
// while the dialog is open, does nothing new. A failure is shown inside the dialog with Retry, not as a passing toast.
let deployOpening = false;
async function openDeploy(keep) {
    const d = $('mgDeploy');
    if (deployOpening || d.open && d.querySelector('#mgDeployForm')) { d.querySelector('input, select, button')?.focus(); return; }
    deployOpening = true;
    try {
        if (!mg.settings || !mg.deps && (defaultsOf().runtime === 'docker' || !mg.settings)) {
            d.innerHTML = `<div class="dk-dhead"><h2 id="mgDeployTitle">Deploy service</h2><button type="button" class="term-btn" data-close>Cancel</button></div>
                <div class="mg-dbody" aria-live="polite"><p class="mg-muted" role="status"><span class="mg-spin" aria-hidden="true"></span> Loading this server's deploy settings…</p></div>`;
            openDlg(d);
            const deps = mg.deps ? null : loadDeps();
            const r = mg.settings ? { ok: true } : await loadSettings();
            if (!d.open) return;                                  // cancelled while loading
            if (!r.ok) {
                d.querySelector('.mg-dbody').innerHTML = `<div class="mg-note bad" role="alert"><b>Could not load this server's settings.</b> ${esc(r.error || 'No answer')}</div>
                    <div class="dk-form-actions"><button type="button" class="dk-primary mg-lg" id="dRetry">Retry</button></div>`;
                $('dRetry').addEventListener('click', () => { deployOpening = false; openDeploy(keep); });
                return;
            }
            if (deps && defaultsOf().runtime === 'docker') await deps;      // the Docker default needs to know whether Docker works
            if (!d.open) return;
        }
        renderDeploy(keep);
    } finally { deployOpening = false; }
}

function renderDeploy(keep) {
    if (!keep || !D.v) { D.v = freshDeploy(); D.step = 0; }
    D.err = '';
    const d = $('mgDeploy');
    d.innerHTML = `<form id="mgDeployForm" novalidate autocomplete="off">
        <div class="dk-dhead"><h2 id="mgDeployTitle">Deploy service</h2><button type="button" class="term-btn" data-close>Cancel</button></div>
        <ol class="mg-stepper" id="mgStepper" aria-label="Deploy steps"></ol>
        <div class="mg-dbody" id="mgDStep"></div>
        <div class="dk-form-actions mg-dfoot"><button type="button" class="term-btn mg-lg" id="dBack">Back</button><span class="mg-grow"></span><button type="submit" class="dk-primary mg-lg" id="dNext">Next</button></div>
    </form>`;
    $('mgDeployForm').addEventListener('submit', e => { e.preventDefault(); deployNext(); });
    $('dBack').addEventListener('click', () => { if (D.step > 0) deployGo(D.step - 1); });
    $('mgStepper').addEventListener('click', e => { const b = e.target.closest('[data-go]'); if (b) deployGo(+b.dataset.go); });
    deployGo(D.step, true);
    openDlg(d);
    if (!mg.deps) loadDeps().then(() => { if (d.open && D.step === 1 && $('mgDStep')) deployGo(1, true); });
}

function deployGo(i, first) {
    if (!first) deployRead();
    D.step = i; D.err = '';
    $('mgStepper').innerHTML = D_STEPS.map((s, k) => `<li${k === i ? ' aria-current="step"' : ''} class="${k < i ? 'done' : k === i ? 'cur' : ''}">${k < i ? `<button type="button" data-go="${k}" aria-label="Back to step ${k + 1}, ${s}">` : '<span>'}<i>${k + 1}</i><span class="mg-sn">${s}</span>${k < i ? '</button>' : '</span>'}</li>`).join('');
    const body = $('mgDStep');
    body.innerHTML = [dSource, dRuntime, dAddress, dResources, dReview][i]();
    [bSource, bRuntime, bAddress, bResources, bReview][i](body);
    $('dBack').hidden = i === 0;
    $('dNext').textContent = i === 4 ? 'Deploy' : 'Next';
    $('dNext').disabled = false;
    const f = qs('[autofocus], input:not([type=radio]):not([disabled]), select', body) || qs('input[type=radio]:checked', body);
    if (f) f.focus();
    body.scrollTop = 0;
    const currentStep = qs('[aria-current="step"]', $('mgStepper'));
    if (currentStep) $('mgStepper').scrollLeft = Math.max(0, currentStep.offsetLeft - $('mgStepper').offsetLeft - 12);
}

// read the visible step's inputs back into D.v
function deployRead() {
    const b = $('mgDStep'), v = D.v; if (!b) return;
    const val = id => { const el = qs('#' + id, b); return el ? el.value.trim() : null; };
    switch (D.step) {
        case 0: v.name = val('dd-name'); v.repo_url = val('dd-repo'); v.branch = val('dd-branch'); break;
        case 1: { const r = qs('input[name="dd-rt"]:checked', b); if (r) v.runtime = r.value; const en = val('dd-entry'); if (en != null) v.entrypoint = en;
            if (buildOffered()) { v.build = readBuildFields('dd', v.runtime, b).values; v.build_for = v.runtime; } break; }
        case 2: { v.domain = readDomain(b, 'dd'); v.port = val('dd-port'); const cp = val('dd-cport'); if (cp != null) v.container_port = cp;
            const tn = val('dd-tunnel'); if (tn != null) v.tunnel = tn;
            if (v.tunnel === NEW_TUNNEL) v.new_tunnel = { name: val('dd-newtun-name') || '', account: val('dd-newtun-acct') || '' };
            const db = qs('input[name="dd-db"]:checked', b); if (db) v.database_mode = db.value; break; }
        case 3: ['workers', 'max_memory_mb', 'cpu_quota'].forEach(k => { const x = val('dd-' + k); if (x != null) { if (k === 'workers' && x !== String(v[k])) v.workers_picked = true; v[k] = x; } }); v.env = readEnv(b, 'dd').env; v.auto_update = qs('#dd-auto', b).checked; break;
    }
}

const defTag = v => `<span class="mg-def">default <b>${esc(v)}</b></span>`;

function dSource() {
    const v = D.v, df = defaultsOf();
    return `<div class="mg-form">
        <div class="mg-f"><label for="dd-name">Service name</label><input class="filter-input" id="dd-name" value="${esc(v.name)}" placeholder="my-api" maxlength="64" spellcheck="false" autocapitalize="off" autofocus>
            <p class="mg-hint">Letters, digits, dash and underscore. Used for the systemd unit and the folder. Cannot be changed later.</p></div>
        <div class="mg-f"><label for="dd-repo">Repository URL</label><div class="mg-inline"><input class="filter-input" id="dd-repo" value="${esc(v.repo_url)}" placeholder="https://github.com/owner/repo.git" spellcheck="false" autocapitalize="off" inputmode="url"><button type="button" class="term-btn" id="dd-gh">Choose from GitHub</button></div>
            <p class="mg-hint" id="dd-gh-note">${githubNote()}</p></div>
        <div class="mg-f"><div class="mg-lbl-row"><label for="dd-branch">Branch</label>${defTag(df.branch)}</div><input class="filter-input" id="dd-branch" list="dd-branch-list" value="${esc(v.branch)}" spellcheck="false" autocapitalize="off"><datalist id="dd-branch-list">${(v.github_branches || []).map(n => `<option value="${esc(n)}">`).join('')}</datalist>
            <p class="mg-hint">Pushes and updates follow this branch.</p></div></div>`;
}
function githubNote() {
    const v = D.v;
    return v.github_repo
        ? `Private repository <b>${esc(v.github_repo)}</b>: the server clones it through the GitHub CLI, so its service user must be logged in once: ${ghLogin()}. No token goes into the URL.`
        : `https:// or git@ only. A private github.com repository is cloned through the GitHub CLI on the server (log its service user in once: ${ghLogin()}); a URL with a token (<code>https://TOKEN@github.com/owner/repo.git</code>) still works and is redacted wherever it is shown.`;
}
const ghLogin = () => `<code>sudo -u ${esc((mg.settings && mg.settings.service_user) || '&lt;service user&gt;')} -H gh auth login</code>`;
function bSource(b) {
    const repo = qs('#dd-repo', b), refresh = () => { $('dd-gh-note').innerHTML = githubNote(); };
    // Editing the URL by hand drops the picked-private-repository link: the Monitor only vouches for exactly what was picked.
    repo.addEventListener('input', () => { if (D.v.github_repo && repo.value.trim() !== D.v.github_url) { D.v.github_repo = ''; D.v.github_url = ''; refresh(); } });
    $('dd-gh').addEventListener('click', async () => {
        const pick = await window.pickGithubRepo();
        if (!pick || !$('dd-repo')) return;
        const url = `https://github.com/${pick.full_name}.git`, v = D.v;
        $('dd-repo').value = url; v.repo_url = url;
        $('dd-branch').value = pick.default_branch; v.branch = pick.default_branch; v.github_branches = pick.branches || [];
        const list = $('dd-branch-list'); if (list) list.innerHTML = v.github_branches.map(n => `<option value="${esc(n)}">`).join('');
        v.github_repo = pick.private ? pick.full_name : ''; v.github_url = pick.private ? url : '';
        const name = $('dd-name');
        if (name && !name.value.trim()) { const guess = pick.full_name.split('/')[1].replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64); name.value = guess; v.name = guess; }
        refresh(); $('dd-repo').focus();
    });
}

function dockerReason() {
    const d = dockerState();
    if (!d) return 'Docker status is not known yet.';
    if (!d.installed) return 'Docker is not installed on this host.';
    return d.hint || 'The service user cannot reach the Docker socket. Add it to the docker group and restart ats.';
}
// Offered once this server's ATS says what it found in the code: an older ATS does not know the setting.
const entryOffered = () => D.v.runtime === 'python' && !!(D.insp && D.insp.data && 'entrypoint' in D.insp.data);
function dRuntime() {
    return `<div class="mg-form"><fieldset class="mg-fs"><legend>Runtime</legend><div class="mg-rtcards" role="radiogroup" aria-label="Runtime">${runtimeCards()}</div></fieldset>
        <div class="mg-f" id="dd-entry-box"${entryOffered() ? '' : ' hidden'}><label for="dd-entry">App entry point</label><input class="filter-input" id="dd-entry" value="${esc(D.v.entrypoint || '')}" placeholder="app:app" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">${ENTRY_HINT}</p></div>
        <div id="dd-build-box">${buildBox()}</div>
        <p class="mg-hint">The runtime cannot be changed after deploy. Python, Node and static sites never need Docker.</p>
        <p class="mg-hint" id="dd-insp" aria-live="polite">${inspectNote()}</p></div>`;
}
function runtimeCards() {
    const v = D.v, ok = dockerUsable(), oldAts = !!(D.insp && D.insp.data && !('app' in D.insp.data));
    const card = (id, title, desc, dis, why) => `<label class="mg-rtcard${dis ? ' off' : ''}"><input type="radio" name="dd-rt" value="${id}"${v.runtime === id ? ' checked' : ''}${dis ? ' disabled' : ''}${why ? ` aria-describedby="dd-rt-${id}-why"` : ''}>
        <span class="mg-rtc-t">${title}</span><span class="mg-rtc-d">${desc}</span>${why ? `<span class="mg-rtc-why" id="dd-rt-${id}-why">Unavailable: ${esc(why)}</span>` : ''}</label>`;
    return `${card('python', 'Python', 'Flask, Django, FastAPI and the like, in a virtualenv. Needs a requirements.txt.')}
        ${card('node', 'Node', 'A Node.js app, also one that is built first, such as Next.js, Nuxt or NestJS.')}
        ${card('static', 'Static site', 'Plain HTML, or a site that builds to files, such as Vite, Astro or React.', oldAts, oldAts ? 'the ATS on this server is too old. Update it first.' : '')}
        ${card('docker', 'Docker <span class="mg-opt">optional</span>', 'Builds the repository Dockerfile and runs it as a container, wrapped by systemd so start, stop and logs work the same.', !ok, ok ? '' : dockerReason())}
        ${card('compose', 'Docker Compose', 'Several containers from a Compose file, run as one service: the website with its workers and a database of its own.', !!composeReason(), composeReason())}`;
}
// Docker Compose: what this server lacks for it, or nothing. Known once ATS has looked at the code.
function composeReason() {
    const tool = (mg.deps || {})['docker-compose'], d = D.insp && D.insp.data;
    return d && !('compose' in d) ? 'the ATS on this server is too old. Update it first.' : !dockerUsable() ? dockerReason() : tool && !tool.ok ? 'Docker Compose is not installed on this server.' : '';
}
const composeFound = () => (D.insp && D.insp.data && D.insp.data.compose) || null;
function composeBox() {
    const c = composeFound(), tool = (mg.deps || {})['docker-compose'];
    const install = dockerUsable() && tool && !tool.ok && tool.installable ? `<div class="mg-btnrow"><button type="button" class="term-btn" data-act="dep-install" data-dep="docker-compose">Install Docker Compose</button></div>` : '';
    if (D.v.runtime !== 'compose') return c && c.web && composeReason() ? `<div class="mg-note warn" role="status"><b>This repository has a Compose file with its website in it.</b> To run it as it is meant, this server needs Docker Compose. Now: ${esc(composeReason())}${install}</div>` : '';
    return !D.insp || !D.insp.data ? '' : !c ? '<div class="mg-note warn" role="status">There is no Compose file in the repository\'s main folder. Give its name below.</div>' : c.problem ? `<div class="mg-note warn" role="status">${esc(c.problem)}.</div>` : '';
}
// The variables that the Compose file asks for come as empty rows, so that nobody has to look them up.
const deployEnv = () => { const c = composeFound(); return D.v.runtime === 'compose' && c ? Object.assign(Object.fromEntries((c.variables || []).map(k => [k, ''])), D.v.env) : D.v.env; };
const unsetEnv = () => { const c = composeFound(); return D.v.runtime === 'compose' && c ? (c.variables || []).filter(k => !D.v.env[k]) : []; };
// Filled in from what ATS found in the code; what is typed here wins.
const buildOffered = () => !!(BUILD_FIELDS[D.v.runtime] && D.insp && D.insp.data && 'app' in D.insp.data);
function buildFor(runtime) {
    const app = D.insp && D.insp.data && D.insp.data.app;
    return app && app.runtime === runtime ? { build_command: app.build_command, start_command: app.start_command, static_dir: app.static_dir, app_server: app.app_server } : runtime === 'static' ? { static_dir: '.' } : {};
}
// Said above the fields: without it the deploy would only fail later.
function nodeMissing() {
    const d = D.insp && D.insp.data;
    if (!d || !d.node_missing || !['node', 'static'].includes(D.v.runtime)) return '';
    const why = ((d.advice || []).find(x => /Node\.js/.test(x)) || '').split(' Install Node.js')[0];
    return `<div class="mg-note warn" role="status"><b>${esc(why || 'This server needs a newer Node.js for this app.')}</b> Install one for the apps that need it; services that run now keep theirs.
        <div class="mg-btnrow">${nodeInstallHtml()}</div></div>`;
}
const buildBox = () => composeBox() + (buildOffered() ? nodeMissing() + buildFieldsHtml('dd', D.v.runtime, D.v.build && D.v.build_for === D.v.runtime ? D.v.build : buildFor(D.v.runtime), composeFound()) : '');
function paintBuild() { const box = $('dd-build-box'); if (box) box.innerHTML = buildBox(); }
// Look at the repository once per repository and branch: runtime, ports and database, read on the server from a shallow clone.
function inspectRepo() {
    const v = D.v, key = v.repo_url + '#' + v.branch;
    if (!v.repo_url || (D.insp && D.insp.key === key)) return D.insp && D.insp.promise;
    const insp = D.insp = { key, data: null, error: '' };
    insp.promise = POST('/repo/inspect', { repo_url: v.repo_url, branch: v.branch, name: v.name }).then(async r => {
        if (!mg.deps) await loadDeps();                     // whether Docker works decides what can be chosen
        if (D.insp !== insp) return;
        if (r.ok) {
            insp.data = r.data;
            if (r.data.runtime && !v.runtime_picked && (r.data.runtime !== 'docker' || dockerUsable()) && (r.data.runtime !== 'compose' || !composeReason())) v.runtime = r.data.runtime;
            const cards = qs('.mg-rtcards', $('mgDStep') || document); if (cards) cards.innerHTML = runtimeCards();
            if (r.data.container_port && !v.container_port_picked) v.container_port = r.data.container_port;
            if (r.data.database_mode && !v.database_picked) v.database_mode = r.data.database_mode;
            v.build = null; paintBuild();
            if (r.data.app && r.data.app.workers && !v.workers_picked) v.workers = r.data.app.workers;
            if (r.data.entrypoint && !v.entrypoint_picked) { v.entrypoint = r.data.entrypoint; const en = $('dd-entry'); if (en) en.value = v.entrypoint; }
        } else insp.error = r.error || 'Could not look at the repository';
        const note = $('dd-insp'); if (note) note.innerHTML = inspectNote();
        const radio = qs(`input[name="dd-rt"][value="${v.runtime}"]`, $('mgDStep') || document); if (radio && !v.runtime_picked) radio.checked = true;
        const box = $('dd-entry-box'); if (box) box.hidden = !entryOffered();
    });
    return insp.promise;
}
function inspectNote() {
    const i = D.insp;
    if (!i) return '';
    if (i.error) return `<span class="mg-muted">Could not look at the code: ${esc(i.error)}</span>`;
    if (!i.data) return '<span class="mg-muted">Looking at the code…</span>';
    const d = i.data, bits = [];
    if (d.framework) bits.push(`Looks like <b>${esc(d.framework)}</b>.`);
    else if (d.runtime) bits.push(`Looks like a <b>${esc(RT[d.runtime] || d.runtime)}</b>${d.runtime === 'static' ? '' : ' app'}.`);
    if (d.app && d.app.note) bits.push(`<b>${esc(d.app.note)}</b>`);
    if (d.ports && d.ports.length) bits.push('Ports in the code: ' + d.ports.slice(0, 3).map(p => `<code>${esc(p.port)}</code> <span class="mg-muted">${esc(p.source)}</span>`).join(', ') + '.');
    if (d.entrypoint && D.v.runtime === 'python') bits.push(`Starts from <code>${esc(d.entrypoint)}</code> <span class="mg-muted">${esc(d.entrypoint_source || '')}</span>.`);
    if (d.entrypoint_warning && D.v.runtime === 'python') bits.push(`<b>${esc(d.entrypoint_warning)}</b>`);
    if (d.databases && d.databases.length) bits.push('Database: ' + d.databases.map(x => `${esc(x.engine)}${x.local === true ? ' on this server' : x.local === false ? ' on ' + esc(x.host || 'another host') : ''}`).join(', ') + '.');
    return bits.join(' ') || '<span class="mg-muted">Nothing found to suggest; the defaults apply.</span>';
}
function bRuntime(b) {
    qs('.mg-rtcards', b).addEventListener('change', e => { D.v.runtime_picked = true; D.v.runtime = e.target.value; D.v.build = null; paintBuild(); $('dd-entry-box').hidden = !entryOffered(); $('dd-insp').innerHTML = inspectNote(); });
    $('dd-entry').addEventListener('input', () => { D.v.entrypoint_picked = true; });
    inspectRepo();
}

function dAddress() {
    const v = D.v, dock = v.runtime === 'docker', df = defaultsOf();
    return `<div class="mg-form">
        ${domainFieldHtml('dd', v.domain)}
        <div id="dd-tunnel-box">${tunnelFieldHtml('dd')}</div>
        <div class="mg-f"><label for="dd-port">Port</label><div class="mg-inline"><input class="filter-input" id="dd-port" type="number" inputmode="numeric" min="1" max="65535" value="${esc(v.port)}" placeholder="auto"><button type="button" class="term-btn" id="dd-suggest">Suggest a free port</button></div>
            <p class="mg-hint">Local port on 127.0.0.1 that the Cloudflare route points to. Leave blank and ats picks the first free one from 8000.</p></div>
        ${dock ? `<div class="mg-f"><div class="mg-lbl-row"><label for="dd-cport">Container port</label>${defTag(df.container_port)}</div><input class="filter-input" id="dd-cport" type="number" inputmode="numeric" min="1" max="65535" value="${esc(v.container_port)}">
            <p class="mg-hint">The port your app listens on inside the container.</p></div>` : ''}
        ${v.runtime === 'compose' ? `<div class="mg-note"><b>Database and files</b> The volumes and data folders of the Compose file are kept in ${dataFolder()}, and ATS backs them up. While a backup is made, the app pauses for a few seconds.</div>` : `<fieldset class="mg-fs"><legend>Database</legend>
            <label class="mg-radio"><input type="radio" name="dd-db" value="local"${(v.database_mode || 'local') === 'local' ? ' checked' : ''}> On this server <span class="mg-muted">(files such as SQLite; backed up by ATS)</span></label>
            <label class="mg-radio"><input type="radio" name="dd-db" value="remote"${v.database_mode === 'remote' ? ' checked' : ''}> On another host <span class="mg-muted">(a database URL; not backed up by ATS)</span></label>
            <p class="mg-hint" id="dd-db-hint">${dbHint()}</p></fieldset>`}
    </div>`;
}
function dataFolder() {
    const folder = D.insp && D.insp.data && D.insp.data.database_dir;
    return folder ? `<code>${esc(folder)}</code>` : `<code>&lt;storage&gt;/database/${esc(D.v.name || '&lt;name&gt;')}</code>`;
}
function dbHint() {
    const v = D.v, d = D.insp && D.insp.data, where = dataFolder();
    const fixed = d && d.fixed_port_warning ? ' ' + esc(d.fixed_port_warning) : '';
    return ((v.database_mode || 'local') === 'local'
        ? `Keep the database files in ${where}. The app finds it in the <code>ATS_DATABASE_DIR</code> variable. It is the folder ATS backs up.`
        : 'ATS will not back up a database on another host. Back it up where it runs.') + fixed;
}
function bAddress(b) {
    D.dp = bindDomain(b, 'dd', '', () => {});
    fillTunnelField('dd', D.v.tunnel, id => { D.v.tunnel = id; });
    b.querySelectorAll('input[name="dd-db"]').forEach(r => r.addEventListener('change', () => { D.v.database_mode = r.value; D.v.database_picked = true; $('dd-db-hint').innerHTML = dbHint(); }));
    const cport = $('dd-cport'); if (cport) cport.addEventListener('input', () => { D.v.container_port_picked = true; });
    inspectRepo();
    $('dd-suggest').addEventListener('click', async () => {
        const r = await GET('/ports/suggest');
        if (r.ok) { $('dd-port').value = r.data.port; toast('Port ' + r.data.port + ' is free'); } else toast(r.error, true);
    });
    if (!D.v.port) GET('/ports/suggest').then(r => { const i = $('dd-port'); if (r.ok && i && !i.value) { i.value = r.data.port; D.v.port = String(r.data.port); } });
}

function dResources() {
    const v = D.v, df = defaultsOf(), lim = limitsOf();
    const hint = { workers: 'Gunicorn workers (Python runtime). ', max_memory_mb: 'Process or container is killed above this. ', cpu_quota: '100% is one core. ' }, many = v.runtime === 'compose', unset = unsetEnv();
    return `<div class="mg-form"><p class="mg-lead">Each field starts at the default from Settings. Change only what this service needs.${many ? ' The limits count for each container of the app.' : ''}</p>
        <div class="mg-resbox">${limitKeys(v.runtime).map(k => resFieldHtml('dd', k, +v[k], df[k], lim[k], hint[k])).join('')}</div>
        <div class="mg-f"><span class="mg-lbl">Environment variables ${unset.length ? '' : '<span class="mg-opt">optional</span>'}</span>${unset.length ? `<p class="mg-hint">The Compose file asks for ${unset.map(k => `<code>${esc(k)}</code>`).join(', ')}. Fill in what it needs, such as a password that you make up now.</p>` : ''}${envEditorHtml('dd', deployEnv())}</div>
        <label class="mg-switch"><input type="checkbox" id="dd-auto" role="switch"${v.auto_update ? ' checked' : ''}><span class="mg-track" aria-hidden="true"></span><span>Update automatically on every push to the branch</span></label>
    </div>`;
}
function bResources(b) {
    const df = defaultsOf(), lim = limitsOf();
    bindRes(b, 'dd', df, lim, () => {});
    bindEnv(b, 'dd');
}

function deployPayload() {
    const v = D.v, p = { name: v.name, repo_url: v.repo_url, branch: v.branch, runtime: v.runtime, domain: v.domain,
        workers: +v.workers, max_memory_mb: +v.max_memory_mb, cpu_quota: +v.cpu_quota, auto_update: !!v.auto_update };
    if (v.port) p.port = +v.port;
    if (v.runtime === 'docker') p.container_port = +v.container_port;
    if (entryOffered() && v.entrypoint) p.entrypoint = v.entrypoint;
    if (v.build && v.build_for === v.runtime && buildOffered()) Object.assign(p, v.build);        // empty ones too: they say that there is none
    p.database_mode = v.runtime === 'compose' ? 'local' : v.database_mode || 'local';
    if (v.tunnel === NEW_TUNNEL) p.new_tunnel = v.new_tunnel;
    else if (v.tunnel) p.tunnel = v.tunnel;
    const asked = new Set((composeFound() || {}).variables), env = Object.fromEntries(Object.entries(v.env).filter(([k, x]) => x || !asked.has(k)));      // an empty row that we put there is no answer
    if (Object.keys(env).length) p.env = env;
    if (v.github_repo && v.repo_url === v.github_url) p.github_repo = v.github_repo;      // the Monitor checks the account can see it
    return p;
}
function dReview() {
    const v = D.v, df = defaultsOf();
    const tag = (k) => +v[k] === +df[k] ? ' <span class="mg-muted">default</span>' : ' <span class="mg-muted">default ' + df[k] + '</span>';
    return `<div class="mg-form"><div id="dd-err" class="mg-form-err" role="alert" ${D.err ? '' : 'hidden'}>${esc(D.err)}</div>
        ${dl([['Name', `<b>${esc(v.name)}</b>`], ['Repository', `<code>${esc(repoShort(v.repo_url))}</code>${v.github_repo ? ' <span class="mg-muted">private, cloned through gh on the server</span>' : /@/.test(v.repo_url.replace(/^git@/, '')) ? ' <span class="mg-muted">token hidden</span>' : ''}`], ['Branch', `<code>${esc(v.branch)}</code>`],
            ['Runtime', esc(RT[v.runtime])], ...(v.build && buildOffered() ? [v.build.build_command ? ['Build', `<code>${esc(v.build.build_command)}</code>`] : null, v.build.start_command ? ['Start', `<code>${esc(v.build.start_command)}</code>`] : null,
                v.runtime === 'static' ? ['Serves', v.build.static_dir && v.build.static_dir !== '.' ? `<code>${esc(v.build.static_dir)}</code>` : 'the repository as it is'] : null, v.build.app_server === 'asgi' ? ['Kind of app', 'ASGI'] : null,
                v.runtime === 'compose' ? ['Visitors reach', (w => w ? `<code>${esc(w)}</code>` : 'the part that publishes a port')(v.build.compose_service || (composeFound() || {}).web) + (v.build.container_port ? ' on port ' + esc(v.build.container_port) : '')] : null,
                v.build.compose_file ? ['Compose file', `<code>${esc(v.build.compose_file)}</code>`] : null] : []), entryOffered() ? ['Entry point', `<code>${esc(v.entrypoint || 'app:app')}</code>`] : null, ['Address', `<a href="https://${esc(v.domain)}" target="_blank" rel="noopener noreferrer">https://${esc(v.domain)}</a>`],
            mg.tunnels && mg.tunnels.tunnels.length ? ['Tunnel', v.tunnel === NEW_TUNNEL ? `new tunnel <b>${esc(v.new_tunnel.name)}</b> <span class="mg-muted">made while deploying</span>` : esc(tunnelName(v.tunnel || mg.tunnels.default))] : null,
            ['Port', v.port ? esc(v.port) : '<span class="mg-muted">first free from 8000</span>'], v.runtime === 'docker' ? ['Container port', esc(v.container_port)] : null,
            v.runtime === 'compose' ? null : ['Workers', esc(v.workers) + tag('workers')], ['Max memory', fmtMem(+v.max_memory_mb) + tag('max_memory_mb')], ['CPU quota', esc(v.cpu_quota) + '%' + tag('cpu_quota')],
            ['Environment', Object.keys(v.env).length ? Object.keys(v.env).map(k => `<code>${esc(k)}</code>`).join(' ') + ' <span class="mg-muted">values hidden</span>' : '<span class="mg-muted">none</span>'],
            unsetEnv().length ? ['Still empty', `<span class="mg-bad">${unsetEnv().map(k => `<code>${esc(k)}</code>`).join(' ')}</span> <span class="mg-muted">the Compose file asks for it</span>`] : null,
            ['Database', v.runtime === 'compose' ? 'volumes on this server, backed up' : (v.database_mode || 'local') === 'local' ? 'on this server, backed up' : 'on another host, not backed up by ATS'],
            ['Auto-update', v.auto_update ? 'on' : 'off']])}
        <p class="mg-note">Deploy runs on the server and keeps going if you close this window. If a step fails, nothing half-deployed is left behind.</p></div>`;
}
function bReview() {}

function deployValidate(i) {
    const v = D.v, b = $('mgDStep'); let ok = true;
    const bad = (id, msg) => { const el = qs('#' + id, b); if (el) fieldErr(el, msg); if (msg) ok = false; return msg; };
    if (i === 0) {
        const taken = mg.all.some(s => s.name === v.name);
        bad('dd-name', !NAME_RE.test(v.name) ? 'Use letters, digits, dash or underscore (1 to 64 characters)' : taken ? 'A service with this name already exists' : '');
        bad('dd-repo', /^http:\/\//i.test(v.repo_url) ? 'Plain http:// is not accepted, use https://' : !/^(https:\/\/|git@)\S+$/.test(v.repo_url) ? 'Enter an https:// or git@ repository URL' : '');
        bad('dd-branch', !BRANCH_RE.test(v.branch) || v.branch.includes('..') ? 'Branch name is not valid' : '');
    } else if (i === 1) {
        if (entryOffered()) bad('dd-entry', v.entrypoint && !ENTRY_RE.test(v.entrypoint) ? ENTRY_ERR : '');
        if (buildOffered() && !readBuildFields('dd', v.runtime, b).ok) ok = false;
    } else if (i === 2) {
        const d = D.dp;
        const dom = qs('#dd-sub, #dd-manual', b), vis = qs('input[name="dd-mode"]:checked', b);
        const target = vis && vis.value === 'saved' ? qs('#dd-sub', b) : qs('#dd-manual', b);
        const msg = !v.domain ? 'Choose or type a domain' : !HOST_RE.test(v.domain) ? 'Not a valid hostname' : d && d.state === 'taken' ? 'This domain is already used by another service' : d && d.state === 'routed' ? 'This domain is already routed by the Cloudflare tunnel to another app' : d && d.state === 'checking' ? 'Still checking the domain, try again in a moment' : '';
        if (msg) { fieldErr(target, msg); ok = false; } else fieldErr(target, '');
        if (v.port) bad('dd-port', !/^\d+$/.test(v.port) || +v.port < 1 || +v.port > 65535 ? 'Port must be between 1 and 65535' : mg.all.some(s => String(s.port) === v.port) ? 'Another service already uses this port' : '');
        if (v.runtime === 'docker') bad('dd-cport', !/^\d+$/.test(String(v.container_port)) || +v.container_port < 1 || +v.container_port > 65535 ? 'Container port must be between 1 and 65535' : '');
        if (mg.tunnels && mg.tunnels.setup_needed) { ok = false; const box = $('dd-tunnel-box'); if (box) box.querySelector('.mg-note')?.classList.add('bad'); }
        if (v.tunnel === NEW_TUNNEL) {
            const nm = (v.new_tunnel || {}).name || '';
            bad('dd-newtun-name', !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(nm) ? 'Name the new tunnel: letters, digits, dots, dashes or underscores, up to 64'
                : mg.tunnels.tunnels.some(t => t.name.toLowerCase() === nm.toLowerCase()) ? 'This server already has a tunnel with that name; choose it above instead' : '');
        }
    } else if (i === 3) {
        const lim = limitsOf();
        limitKeys(v.runtime).forEach(k => { if (readRes(b, 'dd', k, lim[k]).err) ok = false; });
        if (readEnv(b, 'dd').errors.length) ok = false;
    }
    if (!ok) { const first = qs('.invalid', b); if (first) first.focus(); }
    return ok;
}

async function deployNext() {
    deployRead();
    if (D.step === 2 && D.dp) { const b = $('dNext'); b.disabled = true; await D.dp.settled(); b.disabled = false; deployRead(); }
    if (!deployValidate(D.step)) return;
    if (D.step < 4) { deployGo(D.step + 1, true); return; }
    const btn = $('dNext'); btn.disabled = true; btn.textContent = 'Starting...';
    const r = await POST('/services', deployPayload());
    if (!r.ok) {
        btn.disabled = false; btn.textContent = 'Deploy';
        D.err = r.error; const e = $('dd-err'); e.textContent = r.error; e.hidden = false; e.scrollIntoView({ block: 'nearest' });
        if (r.code === 'busy' && r.job_id) { trackJob(r.job_id, 'services.deploy', D.v.name, 'Deploying'); }
        return;
    }
    const j = trackJob(r.data.job_id, r.data.op, r.data.name, 'Deploying');
    closeDlg($('mgDeploy'));
    openJob(j, { retry: () => openDeploy(true) });
}
$('mgDeploy').addEventListener('close', () => { /* keep D.v so a failed deploy can be edited and retried */ });

// ═══════════════════════════════════════════════════════════
//   SETTINGS DIALOG + CLOUDFLARE PANEL
// ═══════════════════════════════════════════════════════════
const S = { tab: 'general', draft: null, orig: null, cf: null, cfBusy: false, cfNote: '', tun: null, cfTunnel: null, undo: null, allTunnels: '' };
const cloneSettings = s => JSON.parse(JSON.stringify({ storage_root: s.storage_root, domains: s.domains || [], main_domain: s.main_domain || null,
    defaults: s.defaults || {}, cloudflare_config: s.cloudflare_config || '', cloudflared_service: s.cloudflared_service || '' }));

async function openSettings(tab = 'general') {
    const d = $('mgSettings');
    S.tab = tab;
    // Name the server: this dialog edits ATS on the selected server, not the Monitor's own Settings page.
    const server = (document.querySelector('#activeServer option:checked')?.textContent || '').replace(/ · (Local|Global)$/, '') || 'this server';
    d.innerHTML = `<div class="dk-dhead"><h2 id="mgSettingsTitle">Settings for ${esc(server)}</h2><button class="term-btn" data-close>Close</button></div>
        <div class="vw-seg mg-stabs" role="tablist" aria-label="Settings sections">
            <button class="vw-seg-b" role="tab" id="mgst-general" data-st="general" aria-controls="mgs-general">General</button>
            <button class="vw-seg-b" role="tab" id="mgst-cf" data-st="cf" aria-controls="mgs-cf">Tunnels</button></div>
        <div class="mg-sbody">
            <section id="mgs-general" role="tabpanel" aria-labelledby="mgst-general" tabindex="0"><div class="mg-pane-skel">${skelRows(6)}</div></section>
            <section id="mgs-cf" role="tabpanel" aria-labelledby="mgst-cf" tabindex="0" hidden><div class="mg-pane-skel">${skelRows(4)}</div></section>
        </div>`;
    setSettingsTab(tab);
    openDlg(d);
    const r = await loadSettings();
    if (!$('mgs-general')) return;
    if (!r.ok) { $('mgs-general').innerHTML = errBlock(r, 'st-retry'); return; }
    S.orig = cloneSettings(mg.settings); S.draft = cloneSettings(mg.settings);
    renderGeneral();
}

// settings.js (General -> "Cloudflare settings") opens this dialog on a given tab; the function lives in this file's private scope.
window.openSettings = openSettings;
function setSettingsTab(tab) {
    S.tab = tab;
    qsa('[data-st]', $('mgSettings')).forEach(b => { const on = b.dataset.st === tab; b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    $('mgs-general').hidden = tab !== 'general';
    $('mgs-cf').hidden = tab !== 'cf';
    if (tab === 'cf') loadCloudflare();
}

$('mgSettings').addEventListener('keydown', e => {
    const t = e.target.closest('[data-st]');
    if (t && ['ArrowLeft', 'ArrowRight'].includes(e.key)) { e.preventDefault(); const o = qs(`[data-st="${t.dataset.st === 'general' ? 'cf' : 'general'}"]`, $('mgSettings')); o.focus(); setSettingsTab(o.dataset.st); }
});

function numField(id, key, label, val, lim, df) {
    return `<div class="mg-f mg-f-sm"><label for="${id}">${label}</label><div class="mg-num"><input class="filter-input" id="${id}" type="number" inputmode="numeric" min="${lim[0]}" max="${lim[1]}" value="${val}" data-def="${key}"><span class="mg-unit">${RES[key].unit}</span></div><p class="mg-hint">allowed ${lim[0]} to ${lim[1]}</p></div>`;
}

function renderGeneral() {
    const s = mg.settings, dr = S.draft, lim = limitsOf(), el = $('mgs-general');
    const ro = [['Service user', s.service_user], ['ATS home', s.ats_home], ['Webhook domain', s.webhook && s.webhook.domain], ['Webhook port', s.webhook && s.webhook.domain && s.webhook.port],
        ['Google Drive remote', s.gdrive && s.gdrive.remote], ['Drive retention', s.gdrive && s.gdrive.retention_days != null ? s.gdrive.retention_days + ' days' : null]].filter(r => r[1] != null);
    const keepFocus = document.activeElement && document.activeElement.id;
    el.innerHTML = `<form class="mg-form" id="mgSetForm" novalidate autocomplete="off">
        <div id="mgSetErr"></div>
        <div class="sec-label">Storage</div>
        <div class="mg-f"><label for="st-root">Storage root</label><input class="filter-input" id="st-root" value="${esc(dr.storage_root)}" spellcheck="false" autocapitalize="off">
            <p class="mg-hint">New services are cloned to <code>${dr.storage_root ? esc(dr.storage_root) : '&lt;storage root&gt;'}/api/&lt;name&gt;</code>. Services that already exist keep their current location.</p></div>
        <div class="sec-label">Saved domains</div>
        <p class="mg-hint mg-hint-top">Saved domains show up as a list when you deploy or edit a service, so you only type the subdomain.</p>
        <ul class="mg-domlist" id="stDomains">${dr.domains.length ? dr.domains.map((d, i) => `<li><span class="mg-domname">${esc(d)}</span>${dr.main_domain === d ? flag('ok', 'main') : `<button type="button" class="mg-link" data-dom="main" data-i="${i}" aria-label="Make ${esc(d)} the main domain">Set as main</button>`}
            <button type="button" class="term-btn mg-del" data-dom="rm" data-i="${i}" aria-label="Remove ${esc(d)}">Remove</button></li>`).join('') : '<li class="mg-muted">No saved domains. Add one below.</li>'}</ul>
        <div class="mg-inline mg-adddom"><input class="filter-input" id="st-newdom" placeholder="example.com" aria-label="New domain" spellcheck="false" autocapitalize="off" autocomplete="off"><button type="button" class="term-btn" id="st-adddom">Add domain</button></div>
        <div class="sec-label">Defaults for new services</div>
        <div class="mg-grid3">
            <div class="mg-f mg-f-sm"><label for="st-runtime">Runtime</label><select class="filter-input" id="st-runtime"><option value="python">Python</option><option value="node">Node</option><option value="static">Static site</option><option value="docker"${dockerUsable() ? '' : ' disabled'}>Docker${dockerUsable() ? '' : ' (unavailable)'}</option></select></div>
            <div class="mg-f mg-f-sm"><label for="st-branch">Branch</label><input class="filter-input" id="st-branch" value="${esc(dr.defaults.branch)}" spellcheck="false" autocapitalize="off"></div>
            ${numField('st-workers', 'workers', 'Workers', dr.defaults.workers, lim.workers)}
            ${numField('st-mem', 'max_memory_mb', 'Max memory', dr.defaults.max_memory_mb, lim.max_memory_mb)}
            ${numField('st-cpu', 'cpu_quota', 'CPU quota', dr.defaults.cpu_quota, lim.cpu_quota)}
            <div class="mg-f mg-f-sm"><label for="st-cport">Container port</label><div class="mg-num"><input class="filter-input" id="st-cport" type="number" inputmode="numeric" min="1" max="65535" value="${dr.defaults.container_port != null ? dr.defaults.container_port : ''}"></div><p class="mg-hint">Docker runtime only</p></div>
        </div>
        <div class="sec-label">Cloudflare</div>
        <div class="mg-grid2">
            <div class="mg-f"><label for="st-cfpath">Config file path</label><input class="filter-input" id="st-cfpath" value="${esc(dr.cloudflare_config)}" spellcheck="false" autocapitalize="off"></div>
            <div class="mg-f"><label for="st-cfsvc">systemd service name</label><input class="filter-input" id="st-cfsvc" value="${esc(dr.cloudflared_service)}" spellcheck="false" autocapitalize="off"></div>
        </div>
        <div class="sec-label">Fixed by ats</div>
        ${dl(ro.map(([k, v]) => [esc(k), `<code>${esc(v)}</code>`]))}
        <div class="mg-formbar"><span class="mg-fstate" id="st-state" aria-live="polite">No changes</span>
            <button type="button" class="term-btn mg-lg" id="st-revert" disabled>Revert</button><button type="submit" class="dk-primary mg-lg" id="st-save" disabled>Save settings</button></div>
    </form>`;
    $('st-runtime').value = dr.defaults.runtime || 'python';
    const f = $('mgSetForm');
    f.addEventListener('input', () => { settingsRead(); settingsState(); });
    f.addEventListener('change', () => { settingsRead(); settingsState(); });
    f.addEventListener('submit', e => { e.preventDefault(); settingsSave(); });
    $('st-revert').addEventListener('click', () => { S.draft = cloneSettings(S.orig); renderGeneral(); });
    $('st-adddom').addEventListener('click', addDomain);
    $('st-newdom').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); addDomain(); } });
    $('stDomains').addEventListener('click', e => {
        const b = e.target.closest('[data-dom]'); if (!b) return;
        settingsRead();
        const i = +b.dataset.i, d = S.draft.domains[i];
        if (b.dataset.dom === 'rm') {
            S.draft.domains.splice(i, 1);
            if (S.draft.main_domain === d) S.draft.main_domain = S.draft.domains[0] || null;
        } else S.draft.main_domain = d;
        renderGeneral();
        const nf = qs(`#stDomains [data-dom]`); (nf || $('st-newdom')).focus();
    });
    if (keepFocus && $(keepFocus) && keepFocus !== 'st-adddom') $(keepFocus).focus();
    settingsState();
}

function addDomain() {
    settingsRead();
    const inp = $('st-newdom'), v = inp.value.trim().toLowerCase();
    let err = '';
    if (!HOST_RE.test(v)) err = 'Enter a valid domain such as example.com';
    else if (S.draft.domains.includes(v)) err = 'This domain is already saved';
    else if (S.draft.domains.length >= 50) err = 'Too many saved domains';
    if (err) { fieldErr(inp, err); inp.focus(); return; }
    S.draft.domains.push(v);
    if (!S.draft.main_domain) S.draft.main_domain = v;
    renderGeneral();
    $('st-newdom').focus();
}

function settingsRead() {
    const dr = S.draft, g = id => { const e = $(id); return e ? e.value.trim() : null; };
    if (g('st-root') == null) return;
    dr.storage_root = g('st-root'); dr.cloudflare_config = g('st-cfpath'); dr.cloudflared_service = g('st-cfsvc');
    dr.defaults.runtime = $('st-runtime').value; dr.defaults.branch = g('st-branch');
    const n = id => { const v = g(id); return /^\d+$/.test(v) ? +v : v; };
    dr.defaults.workers = n('st-workers'); dr.defaults.max_memory_mb = n('st-mem'); dr.defaults.cpu_quota = n('st-cpu');
    const cp = g('st-cport'); dr.defaults.container_port = cp === '' ? null : n('st-cport');
}

function settingsDiff() {
    const a = S.orig, b = S.draft, patch = {}, errors = [], lim = limitsOf();
    const chk = (id, msg) => { const el = $(id); if (el) fieldErr(el, msg); if (msg) errors.push(msg); };
    chk('st-root', !/^\/[^\0\r\n]*$/.test(b.storage_root) || b.storage_root.split('/').includes('..') ? 'Storage root must be an absolute path without ".."' : '');
    chk('st-branch', !BRANCH_RE.test(b.defaults.branch || '') ? 'Branch name is not valid' : '');
    [['st-workers', 'workers'], ['st-mem', 'max_memory_mb'], ['st-cpu', 'cpu_quota']].forEach(([id, k]) => {
        const v = b.defaults[k];
        chk(id, !Number.isInteger(v) || v < lim[k][0] || v > lim[k][1] ? `${RES[k].label} must be between ${lim[k][0]} and ${lim[k][1]}` : '');
    });
    const cp = b.defaults.container_port;
    chk('st-cport', cp != null && (!Number.isInteger(cp) || cp < 1 || cp > 65535) ? 'Container port must be between 1 and 65535' : '');
    chk('st-cfpath', !/^\/[^\0\r\n]*$/.test(b.cloudflare_config) ? 'Enter an absolute path' : '');
    chk('st-cfsvc', !/^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$/.test(b.cloudflared_service) ? 'Enter a systemd unit name' : '');
    if (b.storage_root !== a.storage_root) patch.storage_root = b.storage_root;
    if (JSON.stringify(b.domains) !== JSON.stringify(a.domains)) patch.domains = b.domains;
    if (b.main_domain !== a.main_domain || patch.domains) { if (b.main_domain !== a.main_domain) patch.main_domain = b.main_domain; }
    const dd = {};
    Object.keys(b.defaults).forEach(k => { if (b.defaults[k] !== a.defaults[k] && !(b.defaults[k] == null && a.defaults[k] == null)) dd[k] = b.defaults[k]; });
    if (Object.keys(dd).length) patch.defaults = dd;
    if (b.cloudflare_config !== a.cloudflare_config) patch.cloudflare_config = b.cloudflare_config;
    if (b.cloudflared_service !== a.cloudflared_service) patch.cloudflared_service = b.cloudflared_service;
    if (patch.defaults && patch.defaults.container_port === null) delete patch.defaults.container_port;
    return { patch, errors };
}

function settingsState() {
    if (!$('mgSetForm')) return;
    const { patch, errors } = settingsDiff(), n = Object.keys(patch).length;
    $('st-state').textContent = errors.length ? errors.length + (errors.length === 1 ? ' problem to fix' : ' problems to fix') : n ? n + (n === 1 ? ' unsaved change' : ' unsaved changes') : 'No changes';
    $('st-state').classList.toggle('bad', errors.length > 0);
    $('st-save').disabled = !n || errors.length > 0;
    $('st-revert').disabled = !n && !errors.length;
}

async function settingsSave() {
    settingsRead();
    const { patch, errors } = settingsDiff();
    if (errors.length || !Object.keys(patch).length) return;
    const btn = $('st-save'); btn.disabled = true; btn.textContent = 'Saving...';
    const r = await PUT('/settings', patch);
    if (!r.ok) {
        $('mgSetErr').innerHTML = `<div class="mg-note bad" role="alert"><b>Not saved.</b> ${esc(r.error)}</div>`;
        btn.textContent = 'Save settings'; settingsState();
        toast('Settings not saved: ' + r.error, true);
        $('mgSetErr').scrollIntoView({ block: 'nearest' });
        return;
    }
    mg.settings = r.data;
    S.orig = cloneSettings(r.data); S.draft = cloneSettings(r.data);
    renderGeneral();
    $('mgSetErr').innerHTML = '';
    toast('Settings saved' + (patch.storage_root ? '. The new storage root applies to new deployments only.' : ''));
}

// ── Cloudflare ──
async function loadCloudflare() {
    const el = $('mgs-cf');
    if (!S.cf) el.innerHTML = `<div class="mg-pane-skel">${skelRows(4)}</div>`;
    // The tunnel list first: an older ATS has none (unsupported), and then this panel shows its one tunnel as before.
    const tl = await GET('/tunnels?status=1');
    if (!$('mgs-cf')) return;
    if (!tl.ok && tl.code !== 'unsupported') { $('mgs-cf').innerHTML = errBlock(tl, 'cf-retry'); return; }
    S.tun = tl.ok ? Object.assign({ tunnels: [], accounts: [] }, tl.data) : null;
    if (S.tun) mg.tunnels = S.tun;
    if (S.tun && !S.tun.cloudflared && !mg.deps) { await loadDeps(); if (!$('mgs-cf')) return; }      // is there an Install button to offer?
    if (S.tun && S.tun.setup_needed) { S.cf = null; $('mgs-cf').innerHTML = tunnelSetupHtml(); return; }
    if (S.tun && !S.tun.tunnels.some(t => t.id === S.cfTunnel)) S.cfTunnel = S.tun.default;
    const [r, dns] = await Promise.all([GET('/cloudflare' + tq()), GET('/cloudflare/dns')]);
    if (!$('mgs-cf')) return;
    if (!r.ok) { $('mgs-cf').innerHTML = errBlock(r, 'cf-retry'); return; }
    S.cf = Object.assign({ missing: [], orphans: [], routes: [] }, r.data);      // an older or partial answer must not crash the panel
    // An older ATS has no DNS support: the section then says so instead of pretending it is off.
    S.cfDns = dns.ok ? Object.assign({ configured: false, target: null, target_error: null }, dns.data) : { unsupported: true, error: dns.error };
    renderCloudflare();
    loadAllTunnels();
}

function renderCloudflare() {
    const c = S.cf, el = $('mgs-cf');
    if (!c) { if (S.tun && S.tun.setup_needed && el) el.innerHTML = tunnelSetupHtml(); return; }
    const current = S.tun && S.tun.tunnels.find(t => t.id === S.cfTunnel);
    const state = r => r.owner == null ? (r.hostname === '*' || /^http_status/.test(r.service) ? flag('', 'catch-all') : flag('warn', 'orphan')) : r.ok ? flag('ok', 'ok') : flag('bad', 'wrong target');
    const problems = c.missing.length + c.orphans.length + c.routes.filter(r => r.owner && !r.ok).length;
    el.innerHTML = `${S.tun ? tunnelsSectionHtml() + `<div class="sec-label">Routes of ${esc(current ? current.name : 'the default tunnel')}</div>` : ''}
        <div class="mg-cfhead">
            <dl class="mg-dl mg-dl-wide">
                <dt>Tunnel service</dt><dd><code>${esc(c.service)}</code> ${flag(c.active ? 'ok' : 'bad', c.active ? 'active' : 'not running')}</dd>
                <dt>Config file</dt><dd><code>${esc(c.config_path)}</code></dd>
                <dt>Routes</dt><dd>${problems ? flag('warn', problems + (problems === 1 ? ' needs attention' : ' need attention')) : flag('ok', 'all routes match the services')}</dd>
            </dl>
            <div class="mg-btnrow"><button class="dk-primary mg-lg" data-cf="sync"${S.cfBusy ? ' disabled' : ''}>Sync routes</button><button class="term-btn mg-lg" data-cf="edit"${S.cfBusy ? ' disabled' : ''}>Edit config file</button><button class="term-btn mg-lg" data-cf="restart"${S.cfBusy ? ' disabled' : ''}>Restart cloudflared</button><button class="term-btn mg-lg" data-cf="refresh"${S.cfBusy ? ' disabled' : ''}>Refresh</button></div>
            ${S.cfBusy ? '<p class="mg-note"><span class="mg-spin" aria-hidden="true"></span> Working...</p>' : ''}
            ${S.cfNote ? `<p class="mg-note" role="status">${S.cfNote}</p>` : ''}
        </div>
        ${c.missing.length ? `<div class="mg-note warn" role="status"><b>Missing routes:</b> ${c.missing.map(n => `<code>${esc(n)}</code>`).join(', ')}. Sync routes adds them.</div>` : ''}
        ${dnsSectionHtml()}
        <div class="sec-label">Routes</div>
        ${c.routes.length ? `<div class="mg-tablewrap"><table class="mg-mini mg-cftable"><thead><tr><th scope="col">Hostname</th><th scope="col">Points to</th><th scope="col">Service</th><th scope="col">State</th></tr></thead><tbody>${c.routes.map(r =>
            `<tr><td data-label="Hostname"><code>${esc(r.hostname)}</code></td><td data-label="Points to"><code>${esc(r.service)}</code></td><td data-label="Service">${r.owner ? esc(r.owner) : '<span class="mg-muted">none</span>'}</td><td data-label="State">${state(r)}</td></tr>`).join('')}</tbody></table></div>`
            : emptyBlock('No routes', 'The Cloudflare config has no ingress rules yet.')}`;
}

// ── Cloudflare tunnels (ats_tunnels.py on the server): pick one per service, manage them in Settings > Tunnels ──
async function loadTunnels(force) {
    if (mg.tunnels && !force) return { ok: true, data: mg.tunnels };
    const r = await GET('/tunnels');
    if (r.ok) mg.tunnels = Object.assign({ tunnels: [], accounts: [], default: null, setup_needed: false }, r.data);
    return r;
}
function tunnelName(id) {
    const t = mg.tunnels && mg.tunnels.tunnels.find(x => x.id === id || x.name === id);
    return t ? t.name : id || 'default';
}
const tunnelLabel = t => `${t.name}${t.default ? ' (default)' : ''}${t.account ? ' · ' + t.account.label : ''}${t.active ? '' : ' · not running'}`;
function tunnelFieldHtml(prefix) {
    return `<div class="mg-f"><label for="${prefix}-tunnel">Cloudflare tunnel</label><p class="mg-muted" id="${prefix}-tunnel-wait"><span class="mg-spin" aria-hidden="true"></span> Loading this server's tunnels…</p></div>`;
}
// Fills the field once the list is in. An older ATS has no tunnel list: the field then disappears and the server's one tunnel is used.
const NEW_TUNNEL = '+new';
async function fillTunnelField(prefix, current, onChange, existing) {
    const r = await loadTunnels(true), box = $(prefix + '-tunnel-box');
    if (!box) return;
    if (!r.ok) { box.innerHTML = r.code === 'unsupported' ? '' : `<p class="mg-muted">Tunnels could not be listed (${esc(r.error)}); the server's default tunnel is used.</p>`; return; }
    const T = mg.tunnels;
    if (T.setup_needed) {
        box.innerHTML = `<div class="mg-f"><span class="mg-lbl">Cloudflare tunnel</span><div class="mg-note warn" role="status"><b>This server has no Cloudflare tunnel yet.</b> A service needs one to be reachable at its address.
            <div class="mg-btnrow"><button type="button" class="dk-primary" data-act="open-tunnels">Set up a tunnel</button></div></div></div>`;
        return;
    }
    const chosen = current || T.default;
    const hint = () => {
        const t = T.tunnels.find(x => x.id === ($(prefix + '-tunnel') || {}).value);
        if (!t) return '';
        const acct = t.account && T.accounts.find(a => a.id === t.account.id);
        return acct ? `DNS records are made in the Cloudflare account <b>${esc(acct.label)}</b>${acct.zones.length ? ` (${acct.zones.slice(0, 4).map(esc).join(', ')}${acct.zones.length > 4 ? ', …' : ''})` : ''}. A domain from another account needs its own record.`
            : 'This tunnel has no Cloudflare account here, so ATS uses the DNS token from Settings (if one is saved) for its records.';
    };
    // While deploying, a tunnel can be made for this service alone (others can use it later too).
    const canNew = !existing && T.cloudflared && T.accounts.length;
    const nt = (D && D.v && D.v.new_tunnel) || {};
    box.innerHTML = `<div class="mg-f"><label for="${prefix}-tunnel">Cloudflare tunnel</label><select class="filter-input" id="${prefix}-tunnel">${T.tunnels.filter(t => !t.shared).map(t =>
        `<option value="${esc(t.id)}"${t.id === chosen ? ' selected' : ''}>${esc(tunnelLabel(t))}</option>`).join('')}${canNew ? `<option value="${NEW_TUNNEL}"${chosen === NEW_TUNNEL ? ' selected' : ''}>New tunnel for this service…</option>` : ''}</select>
        <p class="mg-hint" id="${prefix}-tunnel-hint">${hint()}</p>${existing ? '<p class="mg-hint">Moving a service changes only the tunnel that carries its address; the app is not restarted.</p>' : ''}
        ${canNew ? `<div id="${prefix}-newtun" ${chosen === NEW_TUNNEL ? '' : 'hidden'}><div class="mg-f"><label for="${prefix}-newtun-name">New tunnel's name</label><input class="filter-input" id="${prefix}-newtun-name" value="${esc(nt.name || '')}" spellcheck="false" autocapitalize="off"></div>
            <div class="mg-f"><label for="${prefix}-newtun-acct">Cloudflare account</label><select class="filter-input" id="${prefix}-newtun-acct">${T.accounts.map(a => `<option value="${esc(a.id)}"${a.id === nt.account ? ' selected' : ''}>${esc(a.label)}</option>`).join('')}</select>
            <p class="mg-hint">ATS makes the tunnel while deploying and deletes it again if the deploy fails. Other services can use it later.</p></div></div>` : ''}</div>`;
    const sel = $(prefix + '-tunnel');
    sel.addEventListener('change', () => { $(prefix + '-tunnel-hint').innerHTML = hint(); const n = $(prefix + '-newtun'); if (n) n.hidden = sel.value !== NEW_TUNNEL; if (onChange) onChange(sel.value); });
    if (onChange && !existing) onChange(sel.value);
}
document.addEventListener('click', e => {
    if (!e.target.closest('[data-act="open-tunnels"]')) return;
    if ($('mgDeploy').open) closeDlg($('mgDeploy'));
    openSettings('cf');
});

const tq = () => S.tun && S.cfTunnel ? '?tunnel=' + encodeURIComponent(S.cfTunnel) : '';
const tb = body => S.tun && S.cfTunnel ? Object.assign(body, { tunnel: S.cfTunnel }) : body;
const CF_TOKEN_HELP = `<p>Create a token at <a href="https://dash.cloudflare.com/profile/api-tokens" target="_blank" rel="noopener noreferrer">dash.cloudflare.com/profile/api-tokens</a> with
    <b>Account &gt; Cloudflare Tunnel &gt; Edit</b>, plus <b>Zone &gt; Zone &gt; Read</b> and <b>Zone &gt; DNS &gt; Edit</b> so DNS records are made for you.</p>
    <p>It is stored on this server only, in ATS's private config file, and is never shown again.</p>`;

// The button only where this server's ATS can install it; an older one gets the instructions.
function cloudflaredMissing(why) {
    const can = mg.deps && mg.deps.cloudflared && mg.deps.cloudflared.installable;
    return `<div class="mg-note warn"><b>cloudflared is not installed on this server</b>, ${why}. ${can ? '<div class="mg-btnrow"><button type="button" class="dk-primary" data-act="dep-install" data-dep="cloudflared">Install cloudflared</button></div>'
        : 'Install it from <a href="https://pkg.cloudflare.com" target="_blank" rel="noopener noreferrer">pkg.cloudflare.com</a>, then come back here.'}</div>`;
}

function tunnelsSectionHtml() {
    const T = S.tun, busy = S.cfBusy ? ' disabled' : '';
    const cloud = t => !t.cloud ? '' : t.cloud.error ? flag('warn', 'Cloudflare: unknown') : flag(t.cloud.status === 'healthy' ? 'ok' : t.cloud.status === 'degraded' ? 'warn' : t.cloud.status === 'deleted' ? 'bad' : '', 'Cloudflare: ' + t.cloud.status + (t.cloud.locations && t.cloud.locations.length ? ' · ' + t.cloud.locations.join(', ') : ''));
    const rows = T.tunnels.map(t => `<tr class="mg-tnrow${t.id === S.cfTunnel ? ' mg-sel' : ''}">
        <td data-label="Tunnel"><b>${esc(t.name)}</b> ${t.default ? flag('ok', 'default') : ''}<br><small class="mg-muted"><code>${esc(t.service)}</code>${t.created_by_ats ? '' : ' · added, not created by ATS'}</small></td>
        <td data-label="Account">${t.account ? esc(t.account.label) : `<span class="mg-muted">${t.account_missing ? 'account removed' : 'none'}</span>`}</td>
        <td data-label="State">${flag(t.active ? 'ok' : 'bad', t.active ? 'running' : 'not running')} ${cloud(t)}</td>
        <td data-label="Serves">${t.services.length} service${t.services.length === 1 ? '' : 's'} · ${t.routes.length} route${t.routes.length === 1 ? '' : 's'}${linkNote(t)}</td></tr>
        <tr class="mg-tnact${t.id === S.cfTunnel ? ' mg-sel' : ''}"><td colspan="4"><div class="mg-btnrow" role="group" aria-label="${esc(t.name)}">
            <button class="term-btn" data-tn="routes" data-id="${esc(t.id)}"${t.id === S.cfTunnel ? ' disabled' : ''}>Routes</button>
            <button class="term-btn" data-tn="${t.active ? 'stop' : 'start'}" data-id="${esc(t.id)}"${busy}>${t.active ? 'Stop' : 'Start'}</button>
            <button class="term-btn" data-tn="restart" data-id="${esc(t.id)}"${busy}>Restart</button>
            <button class="term-btn" data-tn="rename" data-id="${esc(t.id)}"${busy}>Rename</button>
            ${T.accounts.length && !t.created_by_ats ? `<button class="term-btn" data-tn="account" data-id="${esc(t.id)}"${busy}>${t.account ? 'Change account' : 'Set account'}</button>` : ''}
            ${t.default ? '' : `<button class="term-btn" data-tn="default" data-id="${esc(t.id)}"${busy}>Make default</button>`}
            ${!t.server_link || t.server_link.server_tunnel || t.shared ? '' : `<button class="term-btn" data-tn="server" data-id="${esc(t.id)}"${busy}>Use for the server link</button>`}
            ${t.routes.length && T.tunnels.length > 1 && !t.shared ? `<button class="term-btn" data-tn="move" data-id="${esc(t.id)}"${busy}>Move routes</button>` : ''}
            <button class="term-btn mg-del" data-tn="delete" data-id="${esc(t.id)}"${busy}>Delete</button></div></td></tr>`).join('');
    const accounts = T.accounts.map(a => `<li><span><b>${esc(a.label)}</b> <span class="mg-muted">${esc(a.account_name || '')} · token ${esc(a.token_hint)} · ${a.zones.length} domain${a.zones.length === 1 ? '' : 's'} · ${a.tunnels} tunnel${a.tunnels === 1 ? '' : 's'}</span></span>
        <span class="mg-btnrow"><button class="term-btn" data-ac="refresh" data-id="${esc(a.id)}"${busy}>Refresh</button><button class="term-btn" data-ac="token" data-id="${esc(a.id)}"${busy}>Replace token</button><button class="term-btn mg-del" data-ac="remove" data-id="${esc(a.id)}"${busy}>Remove</button></span></li>`).join('');
    const found = (T.found || []).map((f, i) => `<li><span><b>${esc(f.service || 'no systemd unit')}</b> <span class="mg-muted">${f.config ? '<code>' + esc(f.config) + '</code> · ' : ''}${f.active ? 'running' : 'not running'}${f.routes.length ? ' · ' + f.routes.map(esc).join(', ') : ''}</span></span>
        ${f.remote ? '<span class="mg-muted">Run with a token: managed in the Cloudflare dashboard</span>' : `<span class="mg-btnrow"><button class="term-btn" data-tn="found" data-id="${i}"${busy}>Add</button></span>`}</li>`).join('');
    const sl = T.tunnels.find(t => t.server_link && t.server_link.server_tunnel);
    const sharedLink = sl && T.tunnels.length > 1 && sl.default && sl.services.some(n => !/\(ATS\)$/.test(n));
    return `<div class="sec-label">Tunnels</div>
        <p class="mg-hint mg-hint-top">Each service is served by one tunnel; new services use the default one. Tunnels can come from different Cloudflare accounts.</p>
        ${S.undo ? `<div class="mg-note" role="status">${S.undo.op === 'tunnels.server' ? 'The server link was moved.' : 'Routes were moved.'} <button class="term-btn" data-tn="undo"${busy}>Move ${S.undo.op === 'tunnels.server' ? 'it' : 'them'} back</button></div>` : ''}
        ${sharedLink ? `<div class="mg-note warn" role="status">This server's own address shares the tunnel <b>${esc(sl.name)}</b> with your apps, so every deploy restarts it. Choose <b>Use for the server link</b> on another tunnel to keep them apart.</div>` : ''}
        <div class="mg-tablewrap"><table class="mg-mini mg-cftable"><thead><tr><th scope="col">Tunnel</th><th scope="col">Account</th><th scope="col">State</th><th scope="col">Serves</th></tr></thead><tbody>${rows}</tbody></table></div>
        <div class="mg-btnrow"><button class="dk-primary mg-lg" data-tn="new"${busy}${T.cloudflared ? '' : ' disabled'}>New tunnel</button><button class="term-btn mg-lg" data-tn="adopt"${busy}>Add an existing tunnel</button></div>
        ${T.cloudflared ? '' : cloudflaredMissing('so new tunnels cannot be created here yet')}
        ${found ? `<div class="sec-label">Other tunnels on this server</div><p class="mg-hint mg-hint-top">Found on the server but not in the list. Add one to see its routes and start, stop or restart it here; ATS changes nothing else in it.</p><ul class="mg-domlist">${found}</ul>` : ''}
        <div id="mg-alltun">${S.allTunnels || ''}</div>
        <div class="sec-label">Cloudflare accounts</div>
        ${T.accounts.length ? `<ul class="mg-domlist">${accounts}</ul>` : '<p class="mg-muted">No accounts yet. Add one to create tunnels; each account needs its own API token.</p>'}
        <div class="mg-btnrow"><button class="term-btn mg-lg" data-ac="add"${busy}>Add account</button></div>`;
}

function linkNote(t) {
    const l = t.server_link;
    if (!l) return '';
    const parts = [l.server_tunnel ? 'server link' : '', l.monitor.length ? 'the Monitor' : ''].filter(Boolean);
    return parts.length ? '<br>' + flag(l.monitor.length ? 'warn' : 'ok', parts.join(' · ')) : '';
}
// Every connected server's tunnels at a glance, read straight from each server; Manage switches to that server.
async function loadAllTunnels() {
    const others = window.atsServers && window.atsServers.others ? window.atsServers.others() : [];
    if (!others.length || !window.atsServers.get) { S.allTunnels = ''; return; }
    const rows = await Promise.all(others.map(async x => {
        const r = await window.atsServers.get(x.id, '/api/manage/tunnels').catch(() => ({ ok: false, error: 'not reachable' }));
        const list = r.ok ? (r.data.tunnels || []) : [];
        const what = !r.ok ? `<span class="mg-muted">${esc(r.error || 'not reachable')}</span>` : !list.length ? '<span class="mg-muted">no tunnel yet</span>'
            : list.map(t => `${esc(t.name)} ${flag(t.active ? 'ok' : 'bad', t.active ? 'running' : 'not running')}${t.server_link && t.server_link.server_tunnel ? ' ' + flag('', 'server link') : ''} <span class="mg-muted">${t.services.length} service${t.services.length === 1 ? '' : 's'}</span>`).join('<br>')
              + ((r.data.found || []).length ? `<br><span class="mg-muted">${r.data.found.length} more found, not added</span>` : '');
        return `<li><span><b>${esc(x.name)}</b><br>${what}</span><span class="mg-btnrow"><button class="term-btn" data-tn="goto" data-id="${esc(x.id)}">Manage</button></span></li>`;
    }));
    S.allTunnels = `<div class="sec-label">Tunnels on your other servers</div><ul class="mg-domlist">${rows.join('')}</ul>`;
    const box = $('mg-alltun'); if (box) box.innerHTML = S.allTunnels;
}
// Stopping, restarting or deleting: say what goes offline, and ask for a clear yes when it cuts this server's own link.
async function impactConfirm(t, act) {
    const r = await GET('/tunnels/' + encodeURIComponent(t.id) + '/impact');
    const d = r.ok ? r.data : null;
    const verb = act === 'stop' ? 'Stopping it takes these offline until it is started again' : act === 'restart' ? 'Restarting it drops these for a moment' : 'Deleting it takes these offline';
    const items = d ? d.services.map(s => `<li>${esc(s.name)} <span class="mg-muted">${esc(s.domain)}</span></li>`)
        .concat(d.other_routes.map(h => `<li>${esc(h)} <span class="mg-muted">route</span></li>`))
        .concat(d.server_address.map(h => `<li><b>${esc(h)}</b> <span class="mg-muted">this server's own address, the Monitor's second way in</span></li>`))
        .concat(d.monitor.map(h => `<li><b>${esc(h)}</b> <span class="mg-muted">the Monitor itself: every server loses its connection to it until the tunnel is back</span></li>`)) : [];
    const body = !d ? `<p>What it serves could not be read (${esc(r.error)}).</p>` : items.length ? `<p>${verb}:</p><ul>${items.join('')}</ul>` : '<p>Nothing is routed through it.</p>';
    const cuts = d && d.cuts_server_link;
    const res = await confirmDlg({ title: `${act === 'stop' ? 'Stop' : act === 'restart' ? 'Restart' : 'Delete'} ${t.name}?`, danger: true,
        confirm: act === 'stop' ? 'Stop' : act === 'restart' ? 'Restart' : 'Delete tunnel', type: act === 'delete' ? t.name : null,
        body: body + (cuts ? '<p class="mg-bad">This tunnel carries the server link. Move it to a tunnel of its own first (Use for the server link) unless you mean to cut it. The job still finishes on the server if the connection drops.</p>' : '')
            + (act === 'delete' ? (t.created_by_ats ? `<p>ATS stops it, removes its systemd unit, config and credentials, removes the DNS records that point at it${t.account ? ' and deletes it in Cloudflare' : ''}. It cannot be undone.</p>`
                : '<p>ATS did not create this tunnel, so it is only removed from this list. Its config file, systemd unit and Cloudflare tunnel stay as they are.</p>') : ''),
        checks: cuts ? [{ id: 'link', label: 'I understand this cuts the server link', checked: false }] : [],
        validate: cuts ? (v, c) => c && c.link ? '' : 'Tick the box to confirm' : null });
    if (!res) return null;
    if (cuts && !(res.checks && res.checks.link)) { toast('Nothing was changed: the box was not ticked.', true); return null; }
    return cuts ? { confirm_server_link: true } : {};
}

function tunnelSetupHtml() {
    const T = S.tun, busy = S.cfBusy ? ' disabled' : '';
    return `<div class="mg-state" role="region" aria-labelledby="mgTunSetup"><h3 id="mgTunSetup">Set up a Cloudflare tunnel</h3>
        <p>This server has no tunnel yet. ATS serves your services to the internet through one, so you don't open any ports.</p>
        ${S.cfNote ? `<p class="mg-note" role="status">${S.cfNote}</p>` : ''}
        ${T.accounts.length ? `<p>Cloudflare account${T.accounts.length === 1 ? '' : 's'} already added: <b>${T.accounts.map(a => esc(a.label)).join(', ')}</b>.</p>` : ''}
        ${T.cloudflared ? '' : cloudflaredMissing('and a tunnel needs it')}
        <div class="mg-btnrow"><button class="dk-primary mg-lg" data-tn="setup"${busy}${T.cloudflared ? '' : ' disabled'}>Create a tunnel</button><button class="term-btn mg-lg" data-tn="adopt"${busy}>Use one already on this server</button>${T.accounts.length ? `<button class="term-btn mg-lg" data-ac="add"${busy}>Add another account</button>` : ''}</div></div>`;
}

async function pickAccountForToken(token) {
    let r = await POST('/cloudflare/accounts/check', { token });
    if (!r.ok && (r.code === 'denied' || /give the account ID/.test(r.error || ''))) {       // an older ATS sends the words without the code
        // The token works but may not list its account: the ID says which one, and ATS then proves it.
        const res = await confirmDlg({ title: 'Which Cloudflare account?', confirm: 'Continue',
            body: '<p>This token does not say which account it belongs to. Paste the account ID: the 32 letters and digits after <code>dash.cloudflare.com/</code> in your browser\'s address bar when you open Cloudflare.</p>',
            fields: [{ id: 'id', label: 'Account ID' }], validate: v => /^[0-9a-f]{32}$/i.test(v.id) ? '' : 'An account ID is 32 letters (a to f) and digits' });
        if (!res) return null;
        r = await POST('/cloudflare/accounts/check', { token, account_id: res.values.id.toLowerCase() });
    }
    if (!r.ok) {        // the dialog is closed by now and a toast goes away: the reason stays on the page too
        toast(r.error, true); S.cfNote = `<span class="mg-bad">${esc(r.error)}</span>`; renderCloudflare();
        return null;
    }
    const list = r.data.accounts;
    if (list.length === 1) return list[0];
    const res = await confirmDlg({ title: 'Which Cloudflare account?', confirm: 'Use this account',
        body: `<p>This token can see ${list.length} accounts. Type the number of the one to use:</p><ol>${list.map(a => `<li>${esc(a.name)} <code>${esc(a.id)}</code></li>`).join('')}</ol>`,
        fields: [{ id: 'n', label: 'Account number', value: '1', inputmode: 'numeric' }],
        validate: v => /^\d+$/.test(v.n) && +v.n >= 1 && +v.n <= list.length ? '' : `Type a number from 1 to ${list.length}` });
    return res ? list[+res.values.n - 1] : null;
}
const TOKEN_OK = v => /^[A-Za-z0-9_-]{20,128}$/.test(v.token) ? '' : 'That does not look like a Cloudflare API token (20 to 128 letters, digits, - or _).';
const TUN_NAME_OK = v => /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(v.name) ? '' : 'Use letters, digits, dots, dashes or underscores (up to 64), starting with a letter or digit.';

async function tunnelAction(act, id) {
    const T = S.tun, t = T && T.tunnels.find(x => x.id === id);
    const server = document.querySelector('#activeServer option:checked')?.textContent || 'this server';
    const done = async (r, ok) => { S.cfBusy = false; S.cfNote = r.ok ? ok : `<span class="mg-bad">${esc(r.error)}</span>`; toast(r.ok ? ok : r.error, !r.ok); mg.tunnels = null; await loadCloudflare(); };
    if (act === 'routes') { S.cfTunnel = id; S.cfNote = ''; await loadCloudflare(); return; }
    if (act === 'goto') { const sel = $('activeServer'); if (sel) { sel.value = id; sel.dispatchEvent(new Event('change')); } return; }
    if (act === 'undo' && S.undo) {
        const u = S.undo; S.undo = null;
        if (u.op === 'tunnels.server') adoptJob(await POST('/tunnels/' + encodeURIComponent(u.args.id) + '/server', {}), 'Moving the server link back', true);
        else adoptJob(await POST('/tunnels/' + encodeURIComponent(u.args.from) + '/move', { to: u.args.to, hostnames: u.args.hostnames }), 'Moving routes back', true);
        return;
    }
    if (act === 'found') {
        const f = (T.found || [])[+id]; if (!f) return;
        const res = await confirmDlg({ title: 'Add this tunnel', confirm: 'Add tunnel', fields: [{ id: 'name', label: 'Name here', value: '' }],
            body: `<p><code>${esc(f.service)}</code> with <code>${esc(f.config)}</code>. ATS adds it to the list and does not change it; deleting it here later only removes it from the list.</p>`,
            validate: v => v.name && TUN_NAME_OK(v) });
        if (!res) return;
        S.cfBusy = true; renderCloudflare();
        const body = { config: f.config, service: f.service || 'cloudflared' };
        if (res.values.name) body.name = res.values.name;
        await done(await POST('/tunnels/adopt', body), 'Tunnel added.');
        return;
    }
    if (act === 'setup' && T.accounts.length) act = 'new';      // an account is already here (added first, or kept from a try that failed): no token again
    if (act === 'setup') {
        const res = await confirmDlg({ title: 'Create a Cloudflare tunnel', confirm: 'Create tunnel', body: CF_TOKEN_HELP + `<p>ATS creates the tunnel in your Cloudflare account and runs it on <b>${esc(server)}</b>.</p>`,
            fields: [{ id: 'token', label: 'Cloudflare API token', type: 'password' }, { id: 'name', label: 'Tunnel name', value: 'ats' }],
            validate: v => TOKEN_OK(v) || TUN_NAME_OK(v) });
        if (!res) return;
        const acct = await pickAccountForToken(res.values.token);
        if (!acct) return;
        adoptJob(await POST('/tunnels/setup', { token: res.values.token, account_id: acct.id, name: res.values.name, label: (acct.name || 'Cloudflare').slice(0, 60).trim() }), 'Setting up the tunnel', true);
        return;
    }
    if (act === 'new') {
        if (!T.accounts.length) { await accountAction('add'); if (!S.tun || !S.tun.accounts.length) return; }
        const accts = S.tun.accounts;
        const res = await confirmDlg({ title: 'New tunnel', confirm: 'Create tunnel',
            body: `<p>ATS creates the tunnel in Cloudflare and runs it on <b>${esc(server)}</b> as its own systemd service.</p>${accts.length > 1 ? `<p>Accounts: ${accts.map((a, i) => `${i + 1}. ${esc(a.label)}`).join(', ')}</p>` : `<p>Account: <b>${esc(accts[0].label)}</b></p>`}`,
            fields: [{ id: 'name', label: 'Tunnel name' }].concat(accts.length > 1 ? [{ id: 'n', label: 'Account number', value: '1', inputmode: 'numeric' }] : []),
            checks: T.tunnels.length ? [{ id: 'default', label: 'Use it for new services (make it the default)', checked: false }] : [],
            validate: v => TUN_NAME_OK(v) || (accts.length > 1 && !(/^\d+$/.test(v.n) && +v.n >= 1 && +v.n <= accts.length) ? `Type an account number from 1 to ${accts.length}` : '') });
        if (!res) return;
        const acct = accts.length > 1 ? accts[+res.values.n - 1] : accts[0];
        adoptJob(await POST('/tunnels', { name: res.values.name, account: acct.id, default: !!res.checks.default }), 'Creating tunnel', true);
        return;
    }
    if (act === 'adopt') {
        const res = await confirmDlg({ title: 'Add an existing tunnel', confirm: 'Add tunnel',
            body: '<p>For a tunnel that already runs on this server with its own config file. ATS adds it to the list and does not change it; deleting it here later only removes it from the list.</p>',
            fields: [{ id: 'config', label: 'Config file', value: '/etc/cloudflared/config.yml' }, { id: 'service', label: 'systemd unit', value: 'cloudflared' }, { id: 'name', label: 'Name here', value: T.tunnels.length ? '' : 'default' }],
            validate: v => !/^\/[^\0\r\n]*$/.test(v.config) ? 'Enter the config file\'s absolute path' : !/^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$/.test(v.service) ? 'Enter a systemd unit name' : v.name && TUN_NAME_OK(v) });
        if (!res) return;
        S.cfBusy = true; renderCloudflare();
        const body = { config: res.values.config, service: res.values.service };
        if (res.values.name) body.name = res.values.name;
        await done(await POST('/tunnels/adopt', body), 'Tunnel added.');
        return;
    }
    if (!t) return;
    if (act === 'rename') {
        const res = await confirmDlg({ title: 'Rename ' + t.name, confirm: 'Rename', fields: [{ id: 'name', label: 'New name', value: t.name }], validate: TUN_NAME_OK,
            body: t.account ? '<p>The tunnel is renamed in Cloudflare too.</p>' : '<p>The name changes here only.</p>' });
        if (!res || res.values.name === t.name) return;
        S.cfBusy = true; renderCloudflare();
        await done(await PATCH('/tunnels/' + encodeURIComponent(id), { name: res.values.name }), 'Tunnel renamed.');
    } else if (act === 'account') {
        const accts = T.accounts, now = accts.findIndex(a => t.account && a.id === t.account.id);
        const res = await confirmDlg({ title: `Which account does ${t.name} belong to?`, confirm: 'Set account',
            body: `<p>ATS checks that the tunnel is in that Cloudflare account. It then uses the account's token for the DNS records of this tunnel's services and shows its status in Cloudflare.</p><p>${accts.length > 1 ? 'Accounts: ' : 'Account: '}${accts.map((a, i) => accts.length > 1 ? `${i + 1}. ${esc(a.label)}` : `<b>${esc(a.label)}</b>`).join(', ')}</p>`,
            fields: accts.length > 1 ? [{ id: 'n', label: 'Account number', value: String(now < 0 ? 1 : now + 1), inputmode: 'numeric' }] : [],
            validate: v => accts.length > 1 && !(/^\d+$/.test(v.n) && +v.n >= 1 && +v.n <= accts.length) ? `Type an account number from 1 to ${accts.length}` : '' });
        if (!res) return;
        S.cfBusy = true; renderCloudflare();
        const r = await POST('/tunnels/' + encodeURIComponent(id) + '/account', { account: (accts.length > 1 ? accts[+res.values.n - 1] : accts[0]).id });
        await done(r, r.ok ? [`${t.name} now uses the account ${r.data.account ? r.data.account.label : ''}.`].concat(r.data.warnings || []).join(' ') : '');
    } else if (act === 'default') {
        if (!await confirmDlg({ title: `Make ${t.name} the default?`, confirm: 'Make default', body: '<p>New services use it unless you pick another. Services that exist stay on the tunnel they use now.</p>' })) return;
        S.cfBusy = true; renderCloudflare();
        await done(await POST('/tunnels/' + encodeURIComponent(id) + '/default', {}), `${t.name} is now the default tunnel.`);
    } else if (['start', 'stop', 'restart'].includes(act)) {
        const extra = act === 'start' ? {} : await impactConfirm(t, act);
        if (!extra) return;
        adoptJob(await POST('/tunnels/' + encodeURIComponent(id) + '/action', Object.assign({ action: act }, extra)), `${act === 'stop' ? 'Stopping' : act === 'restart' ? 'Restarting' : 'Starting'} ${t.name}`, true);
    } else if (act === 'delete') {
        const apps = t.services.filter(n => !/\(ATS\)$/.test(n));
        if (apps.length) { toast(`Move ${apps.join(', ')} to another tunnel first (Move routes, or service > Configuration > Cloudflare tunnel).`, true); return; }
        const extra = await impactConfirm(t, 'delete');
        if (!extra) return;
        adoptJob(await DEL('/tunnels/' + encodeURIComponent(id), Object.assign({ confirm: t.name }, extra)), 'Deleting tunnel', true);
    } else if (act === 'server') {
        const now = T.tunnels.find(x => x.server_link && x.server_link.server_tunnel);
        if (!await confirmDlg({ title: `Use ${t.name} for the server link?`, confirm: 'Move the server link',
            body: `<p>This server's own address${now && now.server_link.monitor.length ? ' and the Monitor\'s address' : ''} move${now ? ` from <b>${esc(now.name)}</b>` : ''} to <b>${esc(t.name)}</b>. Deploys and route changes of your apps then never restart it.</p>
                <p>Each route is added to ${esc(t.name)} first and its DNS record pointed there; the old route is removed only once the new one answers. A route whose DNS record ATS cannot change stays where it is, and you are told. You can move it back afterwards.</p>` })) return;
        adoptJob(await POST('/tunnels/' + encodeURIComponent(id) + '/server', {}), 'Moving the server link to ' + t.name, true);
    } else if (act === 'move') {
        const targets = T.tunnels.filter(x => x.id !== t.id && !x.shared), hosts = t.routes.map(r => r.hostname);
        if (!targets.length) { toast('Make another tunnel first.', true); return; }
        const res = await confirmDlg({ title: `Move routes from ${t.name}`, confirm: 'Move routes',
            body: `<p>Each route is added to the other tunnel first and its DNS record pointed there. It leaves ${esc(t.name)} only once Cloudflare answers for it through the new tunnel, so the site does not go offline. Routes whose DNS record ATS cannot change stay where they are. You can move them back afterwards.</p>
                <p>Tunnels: ${targets.map((x, i) => `${i + 1}. ${esc(x.name)}`).join(', ')}</p><p>Routes: ${hosts.map(esc).join(', ')}</p>`,
            fields: [{ id: 'n', label: 'Move to tunnel number', value: '1', inputmode: 'numeric' }, { id: 'hosts', label: 'Routes to move (separate with commas)', value: hosts.join(', ') }],
            validate: v => !(/^\d+$/.test(v.n) && +v.n >= 1 && +v.n <= targets.length) ? `Type a tunnel number from 1 to ${targets.length}`
                : !v.hosts.split(',').map(h => h.trim()).filter(Boolean).length ? 'Name at least one route'
                : v.hosts.split(',').map(h => h.trim().toLowerCase()).filter(Boolean).some(h => !hosts.includes(h)) ? 'Use only routes of this tunnel' : '' });
        if (!res) return;
        const list = res.values.hosts.split(',').map(h => h.trim().toLowerCase()).filter(Boolean);
        adoptJob(await POST('/tunnels/' + encodeURIComponent(id) + '/move', { to: targets[+res.values.n - 1].id, hostnames: list }), 'Moving routes from ' + t.name, true);
    }
}

async function accountAction(act, id) {
    const T = S.tun, a = T && T.accounts.find(x => x.id === id);
    const done = async (r, ok) => { S.cfBusy = false; const w = r.ok && r.data && r.data.warnings && r.data.warnings.length ? ' ' + r.data.warnings.map(esc).join(' ') : '';
        S.cfNote = r.ok ? esc(ok) + w : `<span class="mg-bad">${esc(r.error)}</span>`; toast(r.ok ? ok : r.error, !r.ok); mg.tunnels = null; await loadCloudflare(); };
    if (act === 'add') {
        const others = window.atsServers && window.atsServers.others ? window.atsServers.others() : [];
        const res = await confirmDlg({ title: 'Add a Cloudflare account', confirm: 'Add account',
            body: CF_TOKEN_HELP + (others.length ? '<p>Tick the other servers that should get this account too. Each one keeps its own copy.</p>' : ''),
            fields: [{ id: 'token', label: 'API token', type: 'password' }, { id: 'label', label: 'Label (optional)' }],
            checks: others.map(x => ({ id: x.id, label: 'Also add it to ' + x.name })), validate: TOKEN_OK });
        if (!res) return;
        const acct = await pickAccountForToken(res.values.token);
        if (!acct) return;
        S.cfBusy = true; renderCloudflare();
        const body = { token: res.values.token, account_id: acct.id };
        if (res.values.label) body.label = res.values.label;
        const first = await POST('/cloudflare/accounts', body);
        const failed = [];
        let added = 0;
        if (first.ok) {
            for (const x of others.filter(o => res.checks[o.id])) {
                const reply = await window.atsServers.on(x.id, API + '/cloudflare/accounts', body).catch(error => ({ ok: false, error: error.message }));
                if (reply.ok) added++; else failed.push(`${x.name}: ${reply.error}`);
            }
        }
        await done(first, `Cloudflare account added${added ? ` here and on ${added} other server${added === 1 ? '' : 's'}` : ''}.`);
        if (failed.length) { S.cfNote += ` <span class="mg-bad">Not added on ${failed.map(esc).join('; ')}</span>`; renderCloudflare(); toast('Not added on ' + failed.join('; '), true); }
        return;
    }
    if (!a) return;
    if (act === 'refresh') { S.cfBusy = true; renderCloudflare(); await done(await POST('/cloudflare/accounts/' + id + '/refresh', {}), 'Account checked.'); }
    else if (act === 'token') {
        const res = await confirmDlg({ title: 'Replace the token for ' + a.label, confirm: 'Save token', body: CF_TOKEN_HELP, fields: [{ id: 'token', label: 'New API token', type: 'password' }], validate: TOKEN_OK });
        if (!res) return;
        S.cfBusy = true; renderCloudflare();
        await done(await PATCH('/cloudflare/accounts/' + id, { token: res.values.token }), 'Token replaced.');
    } else if (act === 'remove') {
        if (!await confirmDlg({ title: `Remove ${a.label}?`, danger: true, confirm: 'Remove account',
            body: a.tunnels ? `<p>${a.tunnels} tunnel${a.tunnels === 1 ? ' uses' : 's use'} this account. They keep running, but ATS can no longer make DNS records for them, show their Cloudflare status or delete them in Cloudflare.</p>` : '<p>The token is deleted from this server.</p>' })) return;
        S.cfBusy = true; renderCloudflare();
        await done(await DEL('/cloudflare/accounts/' + id + (a.tunnels ? '?force=1' : '')), 'Account removed.');
    }
}

// ── Cloudflare DNS records (token kept on the ATS server; the Monitor only ever sees whether one is set) ──
const DNS_STATE = {
    ok: ['ok', 'ok'], missing: ['warn', 'missing'], unproxied: ['warn', 'not proxied'], conflict: ['bad', 'conflict'],
    unmanaged: ['', 'not managed'], error: ['bad', 'error']
};
function dnsSectionHtml() {
    const d = S.cfDns || {};
    const busy = S.cfBusy ? ' disabled' : '';
    let body;
    if (d.unsupported) {
        body = `<p class="mg-muted">This server's ATS is too old for automatic DNS records. Update ATS on it (<code>git pull</code> and restart) and reopen this page.</p>`;
    } else if (d.configured) {
        body = `<p>${flag('ok', 'automatic')} Deploying a service creates its DNS record${d.target ? ` (a proxied CNAME to <code>${esc(d.target)}</code>)` : ''} and deleting it removes the record.</p>
            ${d.target_error ? `<div class="mg-note bad" role="status">${esc(d.target_error)}</div>` : ''}
            <div class="mg-btnrow"><button class="term-btn mg-lg" data-cf="dns-check"${busy}>Check DNS</button><button class="term-btn mg-lg" data-cf="dns-set"${busy}>Replace token</button><button class="term-btn mg-lg" data-cf="dns-clear"${busy}>Remove token</button></div>`;
    } else {
        body = `<p class="mg-muted">Off. With a Cloudflare API token, ATS creates a service's DNS record when you deploy it and deletes it when you delete the service. Without one, you add DNS records yourself.</p>
            <div class="mg-btnrow"><button class="dk-primary mg-lg" data-cf="dns-set"${busy}>Add API token</button></div>`;
    }
    const rows = (S.cfDnsCheck || []);
    const table = rows.length ? `<div class="mg-tablewrap"><table class="mg-mini mg-cftable"><thead><tr><th scope="col">Service</th><th scope="col">Hostname</th><th scope="col">DNS</th><th scope="col">Detail</th></tr></thead><tbody>${rows.map(r => {
        const [kind, label] = DNS_STATE[r.state] || ['', r.state];
        return `<tr><td data-label="Service">${esc(r.name)}</td><td data-label="Hostname"><code>${esc(r.domain)}</code></td><td data-label="DNS">${flag(kind, label)}</td><td data-label="Detail">${esc(r.detail || '')}</td></tr>`;
    }).join('')}</tbody></table></div>` : '';
    return `<div class="sec-label">DNS records</div><div class="mg-cfdns">${body}${table}</div>`;
}
async function setDnsToken() {
    const res = await confirmDlg({ title: 'Cloudflare API token', confirm: 'Save token',
        body: `<p>Create a token at <a href="https://dash.cloudflare.com/profile/api-tokens" target="_blank" rel="noopener noreferrer">dash.cloudflare.com/profile/api-tokens</a> with <b>Zone &gt; Zone &gt; Read</b> and <b>Zone &gt; DNS &gt; Edit</b> for the zone(s) that hold your service domains.</p>
              <p>It is stored on this server only, in ATS's private config file, and is never shown again.</p>`,
        fields: [{ id: 'token', label: 'API token', type: 'password' }],
        validate: v => /^[A-Za-z0-9_-]{20,128}$/.test(v.token) ? '' : 'That does not look like a Cloudflare API token (20 to 128 letters, digits, - or _).' });
    if (!res) return;
    S.cfBusy = true; S.cfNote = ''; renderCloudflare();
    const r = await PUT('/cloudflare/dns', { token: res.values.token });
    S.cfBusy = false;
    if (r.ok) {
        S.cfDnsCheck = null;
        S.cfNote = `Token saved. ATS can see ${r.data.zones.length} zone${r.data.zones.length === 1 ? '' : 's'} (${r.data.zones.slice(0, 5).map(esc).join(', ')}${r.data.zones.length > 5 ? ', ...' : ''}). DNS edit access is confirmed the first time a record is created.`;
        toast('Cloudflare token saved');
    } else { toast('Token not saved: ' + r.error, true); S.cfNote = `<span class="mg-bad">Token not saved:</span> ${esc(r.error)}`; }
    await loadCloudflare();
}
async function clearDnsToken() {
    if (!await confirmDlg({ title: 'Remove the Cloudflare token?', danger: true, confirm: 'Remove token',
        body: '<p>ATS stops creating and removing DNS records. Records that already exist stay in Cloudflare; you will manage them yourself.</p>' })) return;
    const r = await DEL('/cloudflare/dns');
    S.cfDnsCheck = null; S.cfNote = r.ok ? 'Token removed. DNS records are no longer managed automatically.' : `<span class="mg-bad">Could not remove the token:</span> ${esc(r.error)}`;
    toast(r.ok ? 'Cloudflare token removed' : 'Could not remove the token: ' + r.error, !r.ok);
    await loadCloudflare();
}
async function checkDns() {
    S.cfBusy = true; S.cfNote = ''; renderCloudflare();
    const r = await POST('/cloudflare/dns/check', {});
    S.cfBusy = false;
    if (r.ok) {
        S.cfDnsCheck = r.data.domains;
        const bad = r.data.domains.filter(x => !['ok', 'unmanaged'].includes(x.state)).length;
        S.cfNote = r.data.domains.length ? (bad ? `${bad} of ${r.data.domains.length} need attention. Sync routes creates missing records.` : 'Every managed hostname has its DNS record.') : 'There are no services to check.';
    } else { S.cfNote = `<span class="mg-bad">DNS check failed:</span> ${esc(r.error)}`; toast('DNS check failed: ' + r.error, true); }
    renderCloudflare();
}

const DEP_INFO = {
    docker: ['Docker', 'This installs the <code>docker.io</code> package from your distribution, starts the Docker service and gives the ATS service user access to it.'],
    rclone: ['rclone', 'This installs the <code>rclone</code> package from your distribution. You still configure the Google Drive remote on that server with <code>rclone config</code>.'],
    git: ['git', 'This installs the <code>git</code> package from your distribution.'],
    node: ['Node.js', 'This installs the <code>nodejs</code> and <code>npm</code> packages from your distribution, for services with the Node runtime.'],
    'docker-compose': ['Docker Compose', 'This installs the package with Docker Compose that belongs to the Docker on that server. It runs apps that are made of several containers.'],
    'nodejs-lts': ['Node.js for newer apps', 'This downloads the current long-term version of Node.js from <code>nodejs.org</code>, checks it, and keeps it in a folder of ATS\'s own. Only services that need a newer Node.js than the server\'s own use it, from their next build.'],
    nftables: ['nftables', 'This installs the <code>nftables</code> package from your distribution. ATS uses it to show the "Back soon" page while a site is down. It adds no firewall rules.'],
    npm: ['npm', 'This installs the <code>nodejs</code> and <code>npm</code> packages from your distribution, for services with the Node runtime.'],
    cloudflared: ['cloudflared', 'This adds Cloudflare\'s own signed package repository (<code>pkg.cloudflare.com</code>) to the server and installs <code>cloudflared</code> from it, the program that runs your tunnels.']
};
async function installDependency(name) {
    const [label, what] = DEP_INFO[name] || [name, ''];
    const server = document.querySelector('#activeServer option:checked')?.textContent || 'this server';
    const ok = await confirmDlg({ title: `Install ${label} on ${server}?`, confirm: `Install ${label}`,
        body: `<p>${what}</p><p>It runs as root on <b>${esc(server)}</b>, needs internet access and can take a minute or two. ${['cloudflared', 'nodejs-lts'].includes(name) ? '' : 'Nothing is downloaded except the distribution\'s own packages.'}</p>` });
    if (!ok) return;
    adoptJob(await POST('/dependencies/install', { name }), 'Installing', true);
}
document.addEventListener('click', e => { const b = e.target.closest('[data-act="dep-install"]'); if (b) installDependency(b.dataset.dep); });
window.mgInstallDependency = installDependency;

async function openCfEditor() {
    const d = $('mgCfEdit');
    d.innerHTML = `<div class="dk-dhead"><h2 id="mgCfEditTitle">Edit Cloudflare config</h2><button class="term-btn" data-close>Close</button></div><div class="mg-cfe-body"><div class="mg-pane-skel">${skelRows(6)}</div></div>`;
    openDlg(d);
    const r = await GET('/cloudflare/config' + tq());
    if (!d.open) return;
    const body = qs('.mg-cfe-body', d);
    if (!r.ok) { body.innerHTML = errBlock(r, 'cfe-retry'); qs('[data-act="cfe-retry"]', body)?.addEventListener('click', openCfEditor); return; }
    const f = r.data;
    body.innerHTML = `<dl class="mg-dl mg-dl-wide"><dt>File</dt><dd><code>${esc(f.path)}</code>${f.exists ? '' : ' ' + flag('warn', 'does not exist yet')}</dd>
        <dt>Tunnel service</dt><dd><code>${esc(f.service)}</code> ${flag(f.active ? 'ok' : 'bad', f.active ? 'active' : 'not running')}</dd>
        <dt>Checked by</dt><dd>${f.validator ? 'cloudflared validates the file before it is saved' : flag('warn', 'cloudflared not found: only the structure is checked')}</dd></dl>
        <textarea id="mgCfText" class="mg-cfe-text" spellcheck="false" autocomplete="off" autocapitalize="off" aria-label="Cloudflare config file contents"></textarea>
        <p class="mg-hint">The previous file is kept as a timestamped backup next to it. If cloudflared will not start with your change, the previous file is put back automatically. Keep <code>tunnel</code> and <code>credentials-file</code>; the last rule must be a catch-all such as <code>service: http_status:404</code>.</p>
        <label class="mg-switch"><input type="checkbox" id="mgCfRestart" role="switch" checked><span class="mg-track" aria-hidden="true"></span><span>Restart cloudflared to apply the change</span></label>
        <details class="mg-cfe-restore" id="mgCfBackups"><summary>Restore an earlier version</summary><div id="mgCfBackupList" class="mg-muted" aria-live="polite">Loading backups…</div></details>
        <p id="mgCfeErr" class="mg-form-err" role="alert" hidden></p>
        <div class="mg-final-act"><button class="dk-primary mg-lg" id="mgCfSave" disabled>Save</button><button class="term-btn mg-lg" data-close>Cancel</button></div>`;
    const area = $('mgCfText'), save = $('mgCfSave');
    area.value = f.content;
    loadCfBackups(d, f, area);
    area.addEventListener('input', () => { save.disabled = area.value === f.content; });
    save.addEventListener('click', async () => {
        save.disabled = true; $('mgCfeErr').hidden = true;
        const restart = $('mgCfRestart').checked;
        const res = await PUT('/cloudflare/config', tb({ content: area.value, base_sha256: f.sha256, restart }));
        if (!res.ok) { $('mgCfeErr').textContent = res.error; $('mgCfeErr').hidden = false; save.disabled = false; return; }
        closeDlg(d);
        adoptJob(res, 'Saving Cloudflare config', true);
    });
}

// Every edit keeps a timestamped copy next to the config; this lists them and puts one back through the same validated, undoable path.
async function loadCfBackups(d, f, area) {
    const box = $('mgCfBackupList');
    const r = await GET('/cloudflare/backups' + tq());
    if (!d.open || !box) return;
    if (!r.ok) { box.innerHTML = `<span class="mg-bad">${esc(r.error)}</span>`; return; }
    const list = r.data.backups;
    if (!list.length) { box.textContent = 'No backups yet. One is kept automatically each time you save a change here.'; return; }
    box.innerHTML = `<ul class="mg-cfe-list">${list.map(b => {
        const hosts = b.hostnames.length ? b.hostnames.slice(0, 4).map(esc).join(', ') + (b.hostnames.length > 4 ? ` +${b.hostnames.length - 4} more` : '') : 'no hostnames';
        const same = b.sha256 === f.sha256;
        return `<li><div><b>${esc(new Date(b.at * 1000).toLocaleString())}</b>${same ? ' ' + flag('ok', 'same as current') : ''}<small>${hosts} · ${b.size} bytes</small></div><button class="term-btn" data-cf-restore="${esc(b.name)}" ${same ? 'disabled' : ''}>Restore</button></li>`;
    }).join('')}</ul>`;
    box.querySelectorAll('[data-cf-restore]').forEach(btn => btn.addEventListener('click', async () => {
        const unsaved = area.value !== f.content;
        const restart = $('mgCfRestart').checked;
        if (!await confirmDlg({ title: 'Restore this version?', confirm: 'Restore', danger: true,
            body: `<p>The file will be replaced by the copy from <b>${esc(btn.closest('li').querySelector('b').textContent)}</b>. It is checked like any edit, and the current file is backed up first so you can undo this.</p>${restart ? '<p>cloudflared will be restarted.</p>' : '<p>cloudflared will <b>not</b> be restarted.</p>'}${unsaved ? '<p class="mg-bad">Your unsaved edits in the editor will be lost.</p>' : ''}` })) return;
        btn.disabled = true;
        const res = await POST('/cloudflare/restore', tb({ name: btn.dataset.cfRestore, base_sha256: f.sha256, restart }));
        if (!res.ok) { $('mgCfeErr').textContent = res.error; $('mgCfeErr').hidden = false; btn.disabled = false; return; }
        closeDlg(d);
        adoptJob(res, 'Restoring Cloudflare config', true);
    }));
}

$('mgSettings').addEventListener('click', async e => {
    const st = e.target.closest('[data-st]');
    if (st) { setSettingsTab(st.dataset.st); return; }
    if (e.target.closest('[data-act="st-retry"]')) { openSettings(S.tab); return; }
    if (e.target.closest('[data-act="cf-retry"]')) { loadCloudflare(); return; }
    const tn = e.target.closest('[data-tn]'); if (tn) { tunnelAction(tn.dataset.tn, tn.dataset.id); return; }
    const ac = e.target.closest('[data-ac]'); if (ac) { accountAction(ac.dataset.ac, ac.dataset.id); return; }
    const b = e.target.closest('[data-cf]'); if (!b) return;
    const act = b.dataset.cf;
    if (act === 'refresh') { S.cfNote = ''; loadCloudflare(); return; }
    if (act === 'edit') { openCfEditor(); return; }
    if (act === 'dns-set') { setDnsToken(); return; }
    if (act === 'dns-clear') { clearDnsToken(); return; }
    if (act === 'dns-check') { checkDns(); return; }
    if (act === 'sync') {
        const c = S.cf;
        const res = await confirmDlg({ title: 'Sync Cloudflare routes?', confirm: 'Sync routes',
            body: `<p>ats adds missing routes and corrects wrong ones in <code>${esc(c.config_path)}</code>, then reloads <code>${esc(c.service)}</code>. The catch-all rule and routes ats does not own are not touched.</p>`,
            checks: c.orphans.length ? [{ id: 'remove_orphans', label: `Also remove ${c.orphans.length} orphan route${c.orphans.length === 1 ? '' : 's'}: ${c.orphans.join(', ')}`, checked: false }] : [] });
        if (!res) return;
        S.cfBusy = true; S.cfNote = ''; renderCloudflare();
        const r = await POST('/cloudflare/sync', tb(res.checks.remove_orphans ? { remove_orphans: true } : {}));
        S.cfBusy = false;
        if (r.ok) {
            const x = r.data, part = (l, a) => a && a.length ? `${l} ${a.length} (${a.map(esc).join(', ')})` : '';
            const dns = x.dns || {};
            const parts = [part('added', x.added), part('fixed', x.fixed), part('removed', x.removed), part('DNS created', dns.created), part('DNS fixed', dns.fixed)].filter(Boolean);
            const problems = (dns.problems || []).map(p => `<code>${esc(p.domain)}</code>: ${esc(p.error)}`);
            S.cfNote = 'Sync finished: ' + (parts.length ? parts.join('; ') : 'nothing needed changing') + '.' + (problems.length ? `<br><span class="mg-bad">DNS needs attention:</span><br>${problems.join('<br>')}` : '');
            toast('Cloudflare routes synced');
        } else { S.cfNote = ''; toast('Sync failed: ' + r.error, true); }
        await loadCloudflare();
        if (!r.ok && $('mgs-cf')) { S.cfNote = `<span class="mg-bad">Sync failed:</span> ${esc(r.error)}`; renderCloudflare(); }
        fetchManage(true);
    } else if (act === 'restart') {
        if (!await confirmDlg({ title: 'Restart cloudflared?', danger: true, confirm: 'Restart', body: `<p>Restarting <code>${esc(S.cf.service)}</code> briefly drops every public hostname served through the tunnel.</p>` })) return;
        S.cfBusy = true; S.cfNote = ''; renderCloudflare();
        const r = await POST('/cloudflare/restart', tb({}));
        S.cfBusy = false;
        S.cfNote = r.ok ? (r.data.active ? 'cloudflared restarted and is active.' : 'cloudflared restarted but is not active. Check its logs.') : `<span class="mg-bad">Restart failed:</span> ${esc(r.error)}`;
        toast(r.ok ? 'cloudflared restarted' : 'Restart failed: ' + r.error, !r.ok);
        await loadCloudflare();
    }
});

// Operations uses the existing service dialog, job transport and confirmation UI.
const opTime = n => n ? new Date(n * 1000).toLocaleString() : '—';
const opEmpty = text => `<p class="mg-muted">${esc(text)}</p>`;
function collectorHtml(c) {
    c = c || { at: null, stale: true, errors: [] };
    const never = !c.at;
    const title = never ? 'The collector has not run on this server yet' : c.stale ? 'The collector has stopped' : 'Collector is running';
    const text = never ? 'It runs inside the ATS daemon and samples health, CPU and memory every minute, and runs scheduled backups. Update ATS on this server and restart its daemon to start it.'
        : c.stale ? `Last cycle ${esc(opTime(c.at))}. Restart the ATS daemon on this server so health and resource samples and scheduled backups continue.`
        : `Last cycle ${esc(opTime(c.at))}. Health and resource observations are sampled every minute.`;
    return `<div class="mg-note ${c.stale || never ? 'bad' : ''}" role="status"><b>${title}</b><p>${text}</p>${(c.errors || []).map(x => `<p>${esc(x.name)}: ${esc(x.error)}</p>`).join('')}</div>`;
}
function alertsHtml(rows) {
    if (!rows.length) return opEmpty('No alerts recorded.');
    return rows.map(r => `<article class="mg-op-row"><div><b>${esc(r.name)} · ${esc(r.kind)}</b><span class="mg-st ${r.active ? 'bad' : 'ok'}">${r.active ? 'Active' : 'Resolved'}</span><p>${esc(r.message)}</p><small>${esc(opTime(r.last_seen))}</small></div>${r.acknowledged ? '<span class="mg-muted">Acknowledged</span>' : `<button class="term-btn" data-op-ack="${r.id}">Acknowledge</button>`}</article>`).join('');
}
function activityHtml(rows) {
    return rows.length ? `<div class="mg-activity-list" role="region" aria-label="Activity history" tabindex="0">${rows.map(r => `<article class="mg-op-row"><div><b>${esc(r.action.replaceAll('_', ' '))}</b><p>${esc(r.target)} · ${esc(r.user)}</p></div><time>${esc(fmtDate(r.timestamp))}</time></article>`).join('')}</div>` : opEmpty('No activity recorded.');
}
function resourceChart(rows, key, label, unit) {
    const values = rows.filter(r => Number.isFinite(r[key]));
    if (!values.length) return opEmpty(`${label}: no measurements available yet.`);
    const max = Math.max(...values.map(r => r[key]), 1), first = rows[0].at, span = Math.max(1, rows[rows.length - 1].at - first);
    const points = values.map(r => `${10 + (r.at - first) / span * 480},${100 - r[key] / max * 80}`).join(' ');
    return `<figure class="mg-op-chart"><figcaption>${esc(label)} · latest <b>${values[values.length - 1][key].toFixed(1)} ${unit}</b></figcaption><svg viewBox="0 0 500 115" role="img" aria-label="${esc(label)} history, maximum ${max.toFixed(1)} ${unit}"><path d="M10 20H490M10 60H490M10 100H490" class="mg-op-grid"/><polyline points="${points}" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="${points.split(' ').at(-1).split(',')[0]}" cy="${points.split(' ').at(-1).split(',')[1]}" r="3"/></svg><small>${esc(opTime(first))} → ${esc(opTime(rows.at(-1).at))} · ${values.length} samples</small></figure>`;
}
let operationsData = null, operationsGeneration = 0;
PANES.operations = {
    init() {
        $('mgp-operations').innerHTML = '<div id="mgOperationsService" aria-live="polite"></div>';
        loadOperations();
    }
};
// Whatever goes wrong while drawing this tab, it ends with a message and a Retry button, never "Loading operations…" forever.
function loadOperations() {
    return loadOperationsView().catch(() => {
        const box = $('mgOperationsService');
        if (box) box.innerHTML = '<div class="mg-note bad" role="alert">This tab could not be shown with the answer from this server. Updating ATS on it usually fixes this.</div><button class="term-btn" data-op-refresh>Retry</button>';
    });
}
async function loadOperationsView() {
    const gen = ++operationsGeneration, name = P.name;
    const box = $('mgOperationsService');
    if (!box) return;
    box.innerHTML = opEmpty('Loading operations…');
    const r = await GET(svcPath(name) + '/operations');
    if (gen !== operationsGeneration || P.name !== name || !panelOpen()) return;
    if (!r.ok) { box.innerHTML = `<div class="mg-note bad" role="alert">${esc(r.error)}</div><button class="term-btn" data-op-refresh>Retry</button>`; return; }
    // An older ATS (or a partial answer) may leave parts out: show what arrived instead of failing to render at all.
    const d = operationsData = Object.assign({ samples: [], deployments: [], alerts: [], activity: [], webhook_events: [], schedule: {}, current_commit: null,
        health: { observations: 0, failure_streak: 0, observed_availability_pct: null }, collector: null }, r.data || {});
    d.health = Object.assign({ observations: 0, failure_streak: 0, observed_availability_pct: null }, d.health || {});
    d.schedule = d.schedule || {};
    const c = Object.assign({ health_enabled: false, health_path: '/', expected_status: 200, timeout_seconds: 3, failure_threshold: 3,
        backup_enabled: false, interval_hours: 24, retain_count: 7 }, d.config || {});
    const checked = d.samples.filter(x => x.health_ok != null);
    const latest = checked.at(-1);
    const cfgNumber = (key, label, lo, hi) => `<label>${label}<input class="filter-input" type="number" inputmode="numeric" min="${lo}" max="${hi}" name="${key}" value="${c[key]}" required></label>`;
    box.innerHTML = `<div class="mg-op-toolbar"><h3>Operations</h3><button class="term-btn" data-op-refresh>Refresh</button></div>
      ${collectorHtml(d.collector)}
      <section class="mg-op-section"><h3>Alerts</h3>${alertsHtml(d.alerts)}</section>
      <section class="mg-op-section"><h3>Deployment history</h3><p class="mg-muted">Current commit <code>${esc(d.current_commit || 'Unavailable')}</code>. History begins with this ATS version. Rollback rebuilds and restarts code; database and environment values are preserved.</p>
      ${d.deployments.length ? d.deployments.map(x => `<article class="mg-op-row"><div><b>${esc(x.action)} · <code>${esc((x.commit_sha || x.before_sha || 'unknown').slice(0, 12))}</code></b><span class="mg-st ${x.status === 'success' ? 'ok' : x.status === 'failed' ? 'bad' : 'warn'}">${esc(x.status)}</span><p>${esc(opTime(x.started))} · ${esc(x.branch)}</p>${x.error ? `<p class="mg-bad">${esc(x.error)}</p>` : ''}</div>${x.rollback_available ? `<button class="term-btn" data-op-rollback="${x.id}">Roll back</button>` : ''}</article>`).join('') : opEmpty('No deployments recorded yet.')}</section>
      <section class="mg-op-section"><h3>Health checks</h3><div class="mg-op-stats"><div><span>Latest HTTP check</span><b>${latest ? latest.health_ok ? 'Passed' : 'Failed' : 'Not sampled'}</b></div><div><span>Response time</span><b>${Number.isFinite(latest?.latency_ms) ? latest.latency_ms + ' ms' : '—'}</b></div><div><span>Observed availability</span><b>${d.health.observed_availability_pct == null ? '—' : d.health.observed_availability_pct + '%'}</b></div><div><span>Consecutive failures</span><b>${d.health.failure_streak}</b></div></div><p class="mg-muted">Availability covers ${d.health.observations} retained observations, rather than continuous uptime. Checks request this service's local port without following redirects.</p>${latest?.error ? `<p class="mg-bad">${esc(latest.error)}</p>` : ''}</section>
      <form id="mgOperationsForm"><section class="mg-op-section"><h3>Health configuration</h3><label class="toggle-label"><input name="health_enabled" type="checkbox" ${c.health_enabled ? 'checked' : ''}> Enable HTTP checks</label><div class="mg-op-fields"><label>Local path<input class="filter-input" name="health_path" value="${esc(c.health_path)}" maxlength="512" required></label>${cfgNumber('expected_status','Expected HTTP status',100,599)}${cfgNumber('timeout_seconds','Timeout (seconds)',1,10)}${cfgNumber('failure_threshold','Failures before alert',1,20)}</div></section>
      <section class="mg-op-section"><h3>Scheduled backups</h3><p class="mg-muted">Backups of databases kept on this server. Retention applies only to backups made by this schedule after a new backup passes its check.</p>${c.nightly !== undefined ? `<label class="toggle-label"><input name="nightly" type="checkbox" ${c.nightly ? 'checked' : ''}> Backup every night at midnight</label><p class="mg-muted">On for every service until you turn it off or use the schedule below instead.</p>` : d.schedule.legacy_midnight ? '<p class="mg-note">The legacy midnight backup is still active. Saving these settings replaces it for this service, including when the schedule is disabled.</p>' : ''}<div class="mg-op-stats"><div><span>Next run</span><b>${esc(opTime(d.schedule.next_backup))}</b></div><div><span>Last backup</span><b>${esc(opTime(d.schedule.last_backup))}</b></div><div><span>Last check</span><b>${esc(opTime(d.schedule.verified_at))}</b></div></div>${d.schedule.last_error ? `<p class="mg-bad">${esc(d.schedule.last_error)}</p>` : ''}<p class="mg-muted">The newest backup is also restored in a place of its own, to see that it comes back. The results are on the Backups tab.</p><label class="toggle-label"><input name="backup_enabled" type="checkbox" ${c.backup_enabled ? 'checked' : ''}> ${c.nightly !== undefined ? 'Use my own schedule instead' : 'Enable scheduled backups'}</label><div class="mg-op-fields">${cfgNumber('interval_hours','Interval (hours)',1,720)}${cfgNumber('retain_count','Scheduled backups to retain',1,100)}</div></section><div class="mg-op-save"><span id="mgOpSaveStatus" role="status"></span><button class="term-btn" type="submit">Save settings</button></div></form>
      <section class="mg-op-section"><h3>Resource history</h3><p class="mg-muted">CPU uses one core = 100%. Missing systemd measurements remain unavailable.</p>${resourceChart(d.samples,'cpu_percent','CPU','%')}${resourceChart(d.samples,'memory_mb','Memory','MB')}
      <details><summary>Recent samples</summary><div class="mg-op-table"><table><thead><tr><th>Time</th><th>CPU</th><th>Memory</th><th>State</th></tr></thead><tbody>${d.samples.slice(-20).reverse().map(x => `<tr><td>${esc(opTime(x.at))}</td><td>${x.cpu_percent == null ? '—' : x.cpu_percent.toFixed(1) + '%'}</td><td>${x.memory_mb == null ? '—' : x.memory_mb.toFixed(1) + ' MB'}</td><td>${esc(x.status)}</td></tr>`).join('')}</tbody></table></div></details></section>
      <section class="mg-op-section"><h3>Webhook activity</h3><p class="mg-muted">Signed deliveries, branch decisions and deployment outcomes. Manual tests do not check a GitHub signature.</p>${d.webhook_events.length ? d.webhook_events.map(x => `<article class="mg-op-row"><div><b>${esc(x.event || 'unknown')} · ${esc(x.result)}</b><p>Signature: ${esc(x.signature || 'unknown')} · ${esc(x.ref || '—')}</p><p>${esc(x.message)}</p><small>${esc(fmtDate(x.timestamp))} (${esc(fmtAgo(x.timestamp))})${x.delivery ? ' · ' + esc(x.delivery) : ''}</small></div></article>`).join('') : opEmpty('No deliveries recorded.')}</section>
      <section class="mg-op-section"><h3>Activity history</h3>${activityHtml(d.activity)}</section>`;
    P.dirty.operations = false;
    const form = $('mgOperationsForm');
    form.addEventListener('input', e => {
        P.dirty.operations = true;
        if (!form.elements.nightly) return;                 // one or the other: the schedule replaces the nightly backup
        if (e.target.name === 'nightly' && e.target.checked) form.elements.backup_enabled.checked = false;
        if (e.target.name === 'backup_enabled' && e.target.checked) form.elements.nightly.checked = false;
    });
    form.addEventListener('submit', async e => {
        e.preventDefault(); const serviceName = P.name;
        const data = Object.fromEntries(new FormData(form));
        for (const k of ['health_enabled','backup_enabled']) data[k] = form.elements[k].checked;
        for (const k of ['expected_status','timeout_seconds','failure_threshold','interval_hours','retain_count']) data[k] = Number(data[k]);
        // Saving a health check says nothing about backups: only what changed there is sent, so the nightly backup stays.
        if (c.nightly !== undefined) data.nightly = form.elements.nightly.checked;
        for (const k of ['backup_enabled','interval_hours','retain_count']) if (data[k] === c[k]) delete data[k];
        const button = form.querySelector('button[type=submit]'); button.disabled = true;
        const result = await PUT(svcPath(serviceName) + '/operations', data);
        if (P.name !== serviceName || !panelOpen()) return;
        button.disabled = false;
        $('mgOpSaveStatus').textContent = result.ok ? 'Saved' : result.error;
        if (result.ok) { P.dirty.operations = false; toast('Operations settings saved'); loadOperations(); }
    });
}
document.addEventListener('click', async e => {
    const refresh = e.target.closest('[data-op-refresh]');
    if (refresh) {
        if (P.dirty.operations && !await confirmDlg({title:'Discard unsaved settings?',confirm:'Discard',body:'<p>Refreshing replaces the unsaved health and backup settings.</p>'})) return;
        loadOperations(); return;
    }
    const ack = e.target.closest('[data-op-ack]');
    if (ack) {
        ack.disabled = true; const r = await POST('/alerts/' + ack.dataset.opAck + '/ack', {});
        if (!r.ok) { ack.disabled = false; toast(r.error, true); return; }
        if (alertsBox && alertsBox.isConnected && !alertsBox.closest('[hidden]')) loadAlerts();
        else if (P.tab === 'operations' && !P.dirty.operations) loadOperations();
        else { ack.textContent = 'Acknowledged'; }
        return;
    }
    const rollback = e.target.closest('[data-op-rollback]');
    if (rollback) {
        const name = P.name, id = Number(rollback.dataset.opRollback);
        const row = operationsData?.deployments.find(x => x.id === id);
        if (!row || !await confirmDlg({title:'Roll back ' + name + '?',danger:true,confirm:'Roll back',type:name,body:`<p>Restore code to <code>${esc(row.commit_sha)}</code>, rebuild dependencies and restart this service. Database and environment values remain unchanged. Type <b>${esc(name)}</b> to confirm.</p>`})) return;
        adoptJob(await POST(svcPath(name) + '/rollback', {deployment_id:id,confirm:name}), 'Rolling back', true);
    }
});
// Activity → Alerts (it used to be the "Alerts & activity" dialog on this page). The activity history is the Audit trail tab.
let alertsBox = null;
async function loadAlerts(box, badgeOnly = false) {
    if (box) alertsBox = box;
    const r = await GET('/operations');
    if (!r.ok) { if (!badgeOnly && alertsBox) alertsBox.innerHTML = `<div class="mg-note bad" role="alert">${esc(r.error)}</div>`; return null; }
    // An older ATS (or a partial answer) may leave out either part: show what is there, never throw.
    const alerts = Array.isArray(r.data && r.data.alerts) ? r.data.alerts : [];
    const active = alerts.filter(x => x.active && !x.acknowledged).length;
    if (window.setActivityBadge) window.setActivityBadge(active);
    if (!badgeOnly && alertsBox) alertsBox.innerHTML = (r.data && r.data.collector ? collectorHtml(r.data.collector) : '') + '<h3 class="mg-alerts-h">Alerts</h3>' + alertsHtml(alerts);
    return r.data;
}
window.mgLoadAlerts = loadAlerts;
// The badge on Activity stays current wherever you are (it is cheap, and alerts are what you must not miss).
setInterval(() => { if (!document.hidden) loadAlerts(null, true); }, 30000);
setTimeout(() => { if (window.atsServerReady) window.atsServerReady.then(() => loadAlerts(null, true)).catch(() => {}); }, 1500);
})();
