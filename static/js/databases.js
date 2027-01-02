'use strict';

// Databases page: the databases ATS manages on the target server, and where each of its services keeps its data.
// Talks to /api/manage/databases (databases_api.py). Requests, jobs, messages and formats come from manage.js (window.mgKit).
(() => {

const { GET, POST, PUT, PATCH, DEL, toast, copyText, trackJob, openJob, jobLabel, errBlock, emptyBlock, skelRows, fmtBytes, fmtAgo, fmtDate, openDlg, closeDlg, phaseText, phaseButtons, answerJob, testWords, UNFINISHED } = window.mgKit;
const $ = id => document.getElementById(id);
const qs = (sel, root) => root.querySelector(sel);
const qsa = (sel, root) => [...root.querySelectorAll(sel)];
const BASE = '/databases';
const dbPath = (name, rest = '') => BASE + '/db/' + encodeURIComponent(name) + rest;
const POLL_MS = 15000;
const NAME_RE = /^[a-z][a-z0-9_-]{0,39}$/;
const NAME_HELP = 'Lowercase letters, digits, dashes and underscores, starting with a letter.';
const flag = (cls, text) => `<span class="mg-flag ${cls}">${esc(text)}</span>`;
const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

const db = { data: null, err: null, loading: false, last: 0, sig: '', jobs: new Set(), open: null, backups: null, backupsErr: null };
const find = name => db.data && db.data.databases.find(d => d.name === name);

// ── jobs: started here, followed by manage.js ───────────────
function renderJobs() {
    const box = $('dbJobs');
    db.jobs.forEach(j => { if (j.status !== 'running') db.jobs.delete(j); });
    box.hidden = !db.jobs.size;
    box.innerHTML = [...db.jobs].map(j => `<div class="mg-job-pill"><span class="mg-spin" aria-hidden="true"></span><span><b>${esc(jobLabel(j))}</b> ${esc(j.name)}${phaseText(j) ? ' <span class="mg-muted">· ' + esc(phaseText(j)) + '</span>' : ''}</span>${phaseButtons(j)}
        <button class="term-btn" data-job="${esc(j.id)}">View</button></div>`).join('');
}

// Waits for an answer, or for the job it started. Resolves {ok, error, data}. The page is read again either way.
async function settle(request) {
    const r = await request;
    if (!r.ok || !r.data || !r.data.job_id) { if (r.ok) refresh(); return r; }
    const j = trackJob(r.data.job_id, r.data.op, r.data.name);
    db.jobs.add(j); renderJobs();
    let phase = j.phase;
    return new Promise(resolve => {
        const watch = () => {
            if (j.status === 'running') {
                if (j.phase !== phase) { phase = j.phase; renderJobs(); }
                if (['waiting', 'confirm'].includes(phase)) resolve({ ok: false, code: 'waiting', error: j.note || 'The server is not connected. This is done when it is back.' });
                return;
            }
            j.subs.delete(watch); renderJobs(); refresh();
            resolve(j.status === 'done' ? { ok: true, data: (j.result && j.result.data) || {} } : { ok: false, error: (j.result && j.result.error) || 'It failed; see the log.' });
        };
        j.subs.add(watch); watch();
    });
}

// ── one dialog for every form: it stays open until the work is done, and says what went wrong ──
// run(values) resolves to an error text, or to nothing when done.
let formToken = 0;
function form({ title, body, go, danger = false, type = null, run, ready }) {
    const d = $('dbForm'), token = ++formToken;
    if (d.open) d.close();
    d.innerHTML = `<form autocomplete="off" novalidate><div class="dk-dhead"><h2 id="dbFormTitle">${esc(title)}</h2></div>
        <div class="mg-cbody">${body}
            ${type ? `<div class="mg-f"><label for="dbType">Type <b class="mg-mono">${esc(type)}</b> to confirm</label><input class="filter-input" id="dbType" autocapitalize="off" spellcheck="false"></div>` : ''}
            <p class="mg-form-err" role="alert" hidden></p><p class="mg-hint db-wait" role="status" hidden><span class="mg-spin" aria-hidden="true"></span> Working. You can close this; it carries on and shows on the page.</p></div>
        <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" data-close>${go ? 'Cancel' : 'Close'}</button>
            ${go ? `<button type="submit" class="${danger ? 'dk-danger' : 'dk-primary'} mg-lg"${type ? ' disabled' : ''}>${esc(go)}</button>` : ''}</div></form>`;
    const submit = qs('[type=submit]', d), err = qs('.mg-form-err', d), wait = qs('.db-wait', d), typed = qs('#dbType', d);
    if (typed) typed.addEventListener('input', () => { submit.disabled = typed.value.trim() !== type; });
    qs('form', d).addEventListener('submit', async e => {
        e.preventDefault();
        if (!submit || submit.disabled) return;
        const values = Object.fromEntries(qsa('[data-f]', d).map(c => [c.dataset.f, c.type === 'checkbox' ? c.checked : c.value.trim()]));
        submit.disabled = true; err.hidden = true; wait.hidden = false;
        let problem;
        try { problem = await run(values); } catch (error) { problem = 'Something went wrong in this page: ' + error.message; }
        if (token !== formToken || !d.open) { if (problem) toast(problem, true); return; }      // closed meanwhile, or another form took its place
        wait.hidden = true; submit.disabled = false;
        if (problem) { err.textContent = problem; err.hidden = false; err.scrollIntoView({ block: 'nearest' }); } else closeDlg(d);
    });
    if (ready) ready(d);
    openDlg(d);
    const first = typed || qs('.mg-cbody [data-f]:not([type=checkbox])', d);
    if (first && window.innerWidth > 900) first.focus();
}
// Nothing typed or shown in it, a secret above all, stays in the page. (The event can arrive after the next form has opened.)
$('dbForm').addEventListener('close', () => { if (!$('dbForm').open) $('dbForm').innerHTML = ''; });
const field = (id, label, attrs = '', hint = '') => `<div class="mg-f"><label for="dbf-${id}">${label}</label><input class="filter-input" id="dbf-${id}" data-f="${id}" autocapitalize="off" autocomplete="off" spellcheck="false" ${attrs}>${hint ? `<span class="mg-hint">${hint}</span>` : ''}</div>`;
const select = (id, label, options, value, hint = '') => `<div class="mg-f"><label for="dbf-${id}">${label}</label><select class="filter-input" id="dbf-${id}" data-f="${id}">${options.map(([v, l]) => `<option value="${esc(v)}"${v === value ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>${hint ? `<span class="mg-hint">${hint}</span>` : ''}</div>`;
const check = (id, label, on = false) => `<label class="toggle-label mg-ccheck"><input type="checkbox" data-f="${id}"${on ? ' checked' : ''}><span>${label}</span></label>`;
const say = text => `<div class="mg-cmsg">${text}</div>`;
const copyRow = (label, value) => `<div class="mg-f"><span class="mg-lbl">${label}</span><div class="db-copy"><code>${esc(value)}</code><button type="button" class="term-btn" data-copyval="${esc(value)}" data-what="${esc(label)}">Copy</button></div></div>`;

// The only time a secret is on screen. It is in this dialog's text and nowhere else, and goes with it.
function showSecret(name, shown, access) {
    form({ title: `The ${access === 'read' ? 'read-only ' : ''}secret of ${name}`, body: say('<p><b>Copy it now.</b> ATS keeps only a fingerprint of it, so it cannot be shown again. If it is lost, make a new one.</p>')
        + copyRow('Secret', shown.secret) + copyRow('Address for an app on this server', shown.url)
        + (shown.web ? copyRow('Web address, once outside access is on', shown.web) : '')
        + '<p class="mg-hint">Keep it out of code, repositories and chats. A service on this server does not need it: link the service instead, and ATS gives it a secret of its own.</p>' });
}

// ── page ────────────────────────────────────────────────────
async function fetchDatabases(force) {
    if (db.loading && force) { db.again = true; return; }
    if (db.loading || (document.hidden && !force) || (!force && db.data && Date.now() - db.last < POLL_MS)) return;
    db.loading = true; db.again = false;
    if (!db.data) render();
    const [r, jobs] = await Promise.all([GET(BASE), db.data ? null : GET('/jobs')]);
    db.loading = false; db.last = Date.now();
    if (jobs && jobs.ok) (jobs.data.jobs || []).filter(j => UNFINISHED.includes(j.status) && j.op.startsWith('databases.')).forEach(j => settle(Promise.resolve({ ok: true, data: { job_id: j.id, op: j.op, name: j.name } })));
    if (r.ok) { db.data = r.data; db.err = null; stamp(); } else db.err = r;
    if (db.again) setTimeout(() => fetchDatabases(true));
    const sig = JSON.stringify([db.data, db.err && db.err.error]);
    if (sig === db.sig && !force) return;
    const changed = sig !== db.sig;
    db.sig = sig; render();
    if (changed && db.open) { if (find(db.open)) renderPanel(); else closeDlg($('dbPanel')); }
}
const refresh = () => { db.last = 0; if (db.loading) setTimeout(refresh, 300); else fetchDatabases(true); };
window.fetchDatabases = fetchDatabases;

const usersOf = d => [...d.services.map(s => s.name), ...d.used_by.map(o => `${o.service} on ${o.server}`)];

function card(d) {
    const users = usersOf(d);
    return `<button class="db-card" data-db="${esc(d.name)}" aria-label="Open the database ${esc(d.name)}">
        <span class="db-card-h"><b>${esc(d.name)}</b>${d.public ? flag('warn', 'open to the internet') : flag('', 'this server only')}</span>
        <span class="db-card-u">${users.length ? 'Used by ' + esc(users.join(', ')) : 'Not used by a service yet'}</span>
        <span class="db-card-m"><span>${d.size == null ? 'Size unknown' : fmtBytes(d.size)}</span><span>${d.last_backup ? 'Backed up ' + esc(fmtAgo(d.last_backup)) : 'No backup yet'}</span></span></button>`;
}

function whereLine(s) {
    if (s.kind === 'external') return [s.server && 'On ' + s.server, s.database && 'database ' + s.database].filter(Boolean).join(', ') || s.label;
    if (s.kind === 'managed') return `The database ${s.database || ''} above`;
    if (s.kind === 'server') return s.database ? `Another database on this server: ${s.database}` : s.label;
    if ((s.kind === 'folder' || s.kind === 'code') && s.files.length) return `${s.label}: ${s.files.slice(0, 3).join(', ')}${s.files.length > 3 ? ` and ${s.files.length - 3} more` : ''}`;
    return s.label;
}
const MOVE = { code: 'Opens its database file in its code, so moving it to a database here needs a code change.', ready: 'Reads its database address from a setting, so it may only need a link.' };
function whereRow(s) {
    const backed = s.kind === 'managed' || s.own_backup;
    return `<li class="db-where"><div class="db-where-h"><b>${esc(s.service)}</b>${s.confirmed ? flag('ok', s.kind === 'managed' ? 'linked' : 'confirmed by you') : flag('', 'found by ATS')}</div>
        <div class="db-where-b"><p>${esc(whereLine(s))}</p>
        <p class="mg-muted">${s.kind === 'none' ? 'Nothing to back up.' : backed ? `Backed up by ATS${s.kind === 'managed' ? ' with the database' + (s.own_backup ? ', and its own files separately' : '') : s.last_backup ? ', last ' + esc(fmtAgo(s.last_backup)) : ', not run yet'}.` : '<span class="mg-warn">Not backed up by ATS.</span>'}${s.confirmed || !s.evidence ? '' : ' ' + esc(s.evidence) + '.'}</p>
        ${['folder', 'code'].includes(s.kind) && MOVE[s.move] ? `<p class="mg-muted">${MOVE[s.move]}</p>` : ''}${s.note ? `<p class="mg-warn">${esc(s.note)}</p>` : ''}
        ${s.found ? `<p class="mg-warn">ATS now sees something else: ${esc(KIND_LABEL[s.found.kind] || s.found.kind)}. ${esc(s.found.evidence || '')}</p>` : ''}</div>
        <div class="db-where-do">${(s.kind === 'folder' || s.kind === 'code') && (s.files.length || s.engine === 'other') && (!window.atsAccess || window.atsAccess.may('data', 'service', s.service)) ? `<button class="term-btn" data-look="${esc(s.service)}" aria-label="Look at the tables of ${esc(s.service)}">Look at its tables</button>` : ''}
        ${!window.atsAccess || window.atsAccess.may('edit', 'service', s.service) ? `<button class="term-btn" data-where="${esc(s.service)}" aria-label="Correct where ${esc(s.service)} keeps its data">${s.confirmed ? 'Change' : 'Confirm or correct'}</button>` : ''}</div></li>`;
}

function summary() {
    const e = db.data && db.data.engine;
    $('dbHeadActions').hidden = !(e && e.ready);
    if (!e || !e.ready) { $('dbSummary').innerHTML = ''; return; }
    const all = db.data.databases, item = (l, v, tone = '') => `<div class="mg-sum ${tone}"><dt>${l}</dt><dd>${v}</dd></div>`;
    $('dbSummary').innerHTML = item('Databases', all.length) + item('Open to the internet', all.filter(d => d.public).length, all.some(d => d.public) ? 'warn' : '')
        + item('Size', fmtBytes(all.reduce((n, d) => n + (d.size || 0), 0)));
    qsa('button', $('dbHeadActions')).forEach(b => { b.disabled = !e.running; });
}

function engineHtml(e) {
    if (!e.ready) {
        return `<div class="mg-state"><h3>No databases on this server yet</h3>
            <p>ATS can run PostgreSQL here and look after databases in it. Each one gets its own user and secret, cannot see the others, and is backed up every night.</p>
            <p>Nothing changes for your services until you link one, and nothing is reachable from the internet until you turn that on for a database.</p>
            <div class="mg-state-act"><button class="dk-primary mg-lg" data-act="setup"${e.installed || e.can_install ? '' : ' disabled'}>Set up databases</button></div>
            ${e.installed || e.can_install ? '' : '<p class="mg-warn">PostgreSQL is not installed, and ATS cannot install packages on this system. Install the PostgreSQL server first.</p>'}</div>`;
    }
    const open = db.data.databases.some(d => d.public);
    return (e.running ? '' : `<div class="mg-note bad" role="alert"><b>PostgreSQL is not running.</b> ${esc(e.error || '')} <button class="mg-link" data-act="start">Start it</button></div>`)
        + (open && !e.gateway ? '<div class="mg-note bad" role="alert">The part that answers from outside is not running, so apps elsewhere cannot reach the open databases. <button class="mg-link" data-act="restart">Restart</button></div>' : '')
        + (e.rewind && e.rewind.problem ? `<div class="mg-note bad" role="alert"><b>The rewind history has stopped growing:</b> ${esc(e.rewind.problem)}. <button class="mg-link" data-act="rewind">Change</button></div>` : '')
        + `<dl class="db-engine"><div><dt>Server</dt><dd>${e.running ? `PostgreSQL ${esc(e.version || '')}, port ${esc(e.port)}, for this server only` : 'Stopped'}</dd></div>
        <div><dt>Address from outside</dt><dd>${e.host ? `<span class="mg-mono">${esc(e.host)}</span>${open ? '' : ' <span class="mg-muted">(off, no database is open)</span>'}` : '<span class="mg-muted">Not chosen</span>'} <button class="mg-link" data-act="address">${e.host ? 'Change' : 'Choose'}</button></dd></div>
        <div><dt>Copy off this server</dt><dd>${e.drive ? 'Every night to Google Drive, encrypted' : '<span class="mg-warn">None. Backups are on this server\'s own disk only.</span>'}</dd></div>
        ${e.rewind && e.rewind.used != null ? `<div><dt>Rewind to any minute</dt><dd>${e.rewind.on ? `${e.rewind.windows.length ? 'Back to ' + esc(fmtDate(e.rewind.windows[0].from)) : 'On'}, ${fmtBytes(e.rewind.used)} of ${e.rewind.gigabytes} GB used` : '<span class="mg-muted">Off</span>'} <button class="mg-link" data-act="rewind"${e.running ? '' : ' disabled'}>${e.rewind.on ? 'Change' : 'Turn on'}</button></dd></div>` : ''}</dl>`;
}

function render() {
    const body = $('dbBody');
    summary();
    if (!db.data) { body.innerHTML = db.err ? (db.err.code === 'unsupported' || db.err.status === 404 ? '<div class="mg-state"><h3>This server\'s ATS is too old for this page</h3><p>Update ATS on it in Settings → Servers, then open this page again.</p></div>' : errBlock(db.err, 'retry')) : `<div class="mg-skel-pad" aria-busy="true">${skelRows(6)}</div>`; return; }
    const { engine, databases, services } = db.data;
    const guessed = services.filter(s => !s.confirmed).length;
    body.innerHTML = (db.err ? `<div class="mg-note bad" role="alert">Last refresh failed: ${esc(db.err.error)}. Showing what was there before. <button class="mg-link" data-act="retry">Retry</button></div>` : '')
        + engineHtml(engine)
        + (!engine.ready ? '' : databases.length ? `<div class="db-cards">${databases.map(card).join('')}</div>` : emptyBlock('No databases yet', 'Make one, then link the service that will use it.', '<button class="dk-primary mg-lg" data-act="new">New database</button>'))
        + (services.length ? `<div class="sec-label">Where each service keeps its data</div>
            <p class="mg-hint mg-hint-top">Backups, restores and deletes go by this list. ${guessed ? `ATS worked out ${plural(guessed, 'entry', 'entries')} by looking at the service's files and settings; correct any that are wrong.` : ''} Changing an entry never moves data.</p>
            <ul class="db-wheres">${services.map(whereRow).join('')}</ul>` : '');
}

// ── page actions ────────────────────────────────────────────
function setupForm() {
    const e = db.data.engine;
    form({ title: 'Set up databases', go: 'Set up', body: say(`<p>${e.installed ? 'PostgreSQL is installed here already. ATS makes a separate server of its own beside it and does not touch any database you have.' : "ATS installs PostgreSQL from this system's own package source, then makes a server of its own with it."}</p><p>It listens on this server only. Outside access stays off.</p>`)
        + field('storage', 'Folder for the data <span class="mg-opt">optional</span>', 'placeholder="ATS\'s storage folder"', 'Pick a folder on another disk if this one is small or an SD card.'),
    run: async v => {
        const r = await settle(POST(BASE + '/setup', v.storage ? { storage: v.storage } : {}));
        if (r.ok) toast('Databases are set up'); return r.ok ? '' : r.error;
    } });
}
function newForm() {
    form({ title: 'New database', go: 'Create', body: field('name', 'Name', 'maxlength="40" placeholder="notes"', NAME_HELP + ' It is also the path from outside, like /notes.'),
        run: async v => {
            if (!NAME_RE.test(v.name)) return NAME_HELP;
            const r = await settle(POST(BASE + '/db', { name: v.name }));
            if (!r.ok) return r.error;
            const shown = r.data.shown_once; delete r.data.shown_once;
            setTimeout(() => { openPanel(v.name); showSecret(v.name, shown, 'write'); }, 0);
        } });
}
async function addressForm() {
    const e = db.data.engine, t = await GET('/tunnels'), tunnels = t.ok ? t.data.tunnels || [] : [];
    form({ title: 'Address for databases', go: 'Save', body: say('<p>One address for all databases on this server. Each one has its own path under it, such as <span class="mg-mono">/notes</span>.</p>')
        + field('domain', 'Address', `value="${esc(e.host || e.suggested_host || '')}"`, 'It must not be used by a site. Nothing answers there until you turn on outside access for a database.')
        + (tunnels.length > 1 ? select('tunnel', 'Cloudflare tunnel', tunnels.map(x => [x.id, x.name + (x.default ? ' (default)' : '')]), e.tunnel || (tunnels.find(x => x.default) || {}).id) : '')
        + (e.host && db.data.databases.some(d => d.public) ? '<p class="mg-warn">Apps that use the old address stop working until you give them the new one.</p>' : ''),
    run: async v => {
        const r = await settle(PUT(BASE + '/address', v.tunnel ? { domain: v.domain, tunnel: v.tunnel } : { domain: v.domain }));
        if (!r.ok) return r.error;
        toast((r.data.warnings || []).length ? r.data.warnings.join(' ') : 'Address saved', !!(r.data.warnings || []).length);
    } });
}

function rewindSetForm() {
    const r = db.data.engine.rewind;
    form({ title: 'Rewind to any minute', go: r.on ? 'Save' : 'Turn on', body: say(r.on ? `<p>ATS keeps every change of the databases on this server. It uses ${fmtBytes(r.used)} now, and ${fmtBytes(r.free)} is free on that disk.</p>`
            : `<p>ATS keeps every change of the databases on this server, so that you can put one back to how it was at any minute, such as just before a mistake. Nothing restarts.</p><p>It works from the moment you turn it on. ${fmtBytes(r.free)} is free on that disk.</p>`)
        + field('days', 'Go back up to this many days', `type="number" inputmode="numeric" min="${r.limits.days[0]}" max="${r.limits.days[1]}" value="${r.days}"`)
        + field('gigabytes', 'Use at most this many GB', `type="number" inputmode="numeric" min="${r.limits.gigabytes[0]}" max="${r.limits.gigabytes[1]}" value="${r.gigabytes}"`, 'When it is full, the oldest days go first. When the disk itself gets full, the history gives way to the databases.')
        + '<p class="mg-hint">The history is on the same disk as the databases. It does not replace a copy somewhere else.</p>'
        + (r.on ? check('off', 'Turn it off and delete the history') : ''),
    run: async v => {
        const n = { days: +v.days, gigabytes: +v.gigabytes };
        if (!v.off) for (const [key, label] of [['days', 'Days'], ['gigabytes', 'GB']]) if (!Number.isInteger(n[key]) || n[key] < r.limits[key][0] || n[key] > r.limits[key][1]) return `${label} must be a whole number from ${r.limits[key][0]} to ${r.limits[key][1]}.`;
        const done = await settle(PUT(BASE + '/rewind', v.off ? { on: false } : { on: true, ...n }));
        if (!done.ok) return done.error;
        toast(v.off ? 'Rewind is off' : r.on ? 'Saved' : 'Rewind is on. From now on you can go back to any minute.');
    } });
}

// The browser's own date and time fields, in the time of whoever looks at them.
const localTime = s => { const t = new Date(s * 1000); return new Date(t - t.getTimezoneOffset() * 60000).toISOString().slice(0, 19); };
const inParts = w => w.map(x => `from <b>${esc(fmtDate(x.from))}</b> to <b>${x.live ? 'now' : esc(fmtDate(x.until))}</b>`).join(', and ');
function rewindForm(d) {
    const w = d.rewind || [], now = Date.now() / 1000;
    if (!db.data.engine.rewind.on) { if (!document.body.classList.contains('limited')) rewindSetForm(); else toast('Rewind is off on this server. An administrator can turn it on.', true); return; }
    if (!w.length) { toast('There is no history of this database yet. Try again in a minute.', true); return; }
    const last = w[w.length - 1], start = Math.max(last.from, (last.live ? now : last.until) - 600);
    form({ title: `Rewind ${d.name}`, go: 'Rewind', body: say(`<p>Choose a moment ${inParts(w)}. Everything that was saved by then comes back, and nothing after it.</p>`)
        + field('at', 'Back to', `type="datetime-local" step="1" value="${localTime(Math.ceil(start))}" min="${localTime(Math.ceil(w[0].from))}" max="${localTime(Math.floor(last.live ? now : last.until))}"`, `In your own time zone (${esc(Intl.DateTimeFormat().resolvedOptions().timeZone || 'this device')}).`)
        + select('how', 'Bring it back', [['new', 'As a new database'], ['place', 'In place of this one']], 'new')
        + `<div data-for="new">${field('into', 'Name for the new database', `maxlength="40" value="${esc(d.name.slice(0, 33) + '-before')}"`, `${esc(d.name)} stays exactly as it is, so you can look first.`)}</div>`
        + `<div data-for="place"><p class="mg-warn">Everything written to ${esc(d.name)} since that moment is replaced. ATS backs up the present state first, so you can undo this. Services that use it lose their connection for a moment.</p>${field('confirm', `Type <b class="mg-mono">${esc(d.name)}</b> to confirm`)}</div>`,
    ready: x => {
        const paint = () => qsa('[data-for]', x).forEach(y => { y.hidden = y.dataset.for !== $('dbf-how').value; });
        $('dbf-how').addEventListener('change', paint); paint();
    },
    run: async v => {
        const at = new Date(v.at).getTime() / 1000;
        if (!v.at || isNaN(at)) return 'Choose the day and the time.';
        if (!w.some(x => at >= x.from && at <= (x.live ? Date.now() / 1000 : x.until))) return 'There is no history of that moment. Choose one in the time shown above.';
        if (v.how === 'new' && !NAME_RE.test(v.into)) return NAME_HELP;
        if (v.how === 'place' && v.confirm !== d.name) return `Type ${d.name} to confirm.`;
        const r = await settle(POST(dbPath(d.name, '/rewind'), v.how === 'new' ? { at, into: v.into } : { at, confirm: d.name }));
        if (!r.ok) return r.error;
        if (v.how === 'new') { toast(`${v.into} is ${d.name} as it was then. Make a secret for it, or link a service.`); setTimeout(() => openPanel(v.into), 0); }
        else { toast(`${d.name} is as it was then`); loadBackups(); }
    } });
}

const KIND_LABEL = { folder: "files in ATS's database folder", code: "files in the app's own folder", managed: 'a database ATS manages', server: 'another database on this server', external: 'a database on another server', none: 'no data' };
const ENGINES = [['', 'Not sure'], ['sqlite', 'SQLite'], ['postgres', 'PostgreSQL'], ['mysql', 'MySQL or MariaDB'], ['mongodb', 'MongoDB'], ['redis', 'Redis'], ['other', 'Something else']];
function whereForm(name) {
    const s = db.data.services.find(x => x.service === name);
    if (!s) return;
    if (s.kind === 'managed') { openPanel(s.database); return; }
    form({ title: `Where ${name} keeps its data`, go: 'Save', body: say('<p>This only records it, so backups, restores and deletes do the right thing. No data is moved.</p>')
        + select('kind', 'Its data is in', [['folder', "Files in ATS's database folder"], ['code', "Files in the app's own folder"], ['server', 'Another database on this server'], ['external', 'A database on another server'], ['none', 'Nowhere, it keeps no data']], s.kind)
        + `<div data-for="server external">${select('engine', 'Kind of database', ENGINES, s.engine || '')}</div>`
        + `<div data-for="external">${field('server', 'Which server or host', `value="${esc(s.server || '')}" placeholder="home server, or db.example.com"`)}</div>`
        + `<div data-for="server external">${field('database', 'Name of the database <span class="mg-opt">optional</span>', `value="${esc(s.database || '')}"`)}</div>`
        + `<div data-for="server external"><details class="db-more"><summary>Also give the app a new connection address</summary>${field('url', 'Connection address', 'placeholder="postgresql://user:password@host/database"', 'Saved in the service\'s settings, then the service restarts. If it does not start, the old settings come back.')}${field('variable', 'Setting it is saved as', 'value="DATABASE_URL"')}</details></div>`
        + '<p class="mg-hint" data-for="server external none">ATS will not back this service\'s database up, because it does not run it. Uploads and other files in its database folder still are.</p>'
        + '<p class="mg-hint">To move a service to a database on this page, open that database and link the service.</p>',
    ready: d => {
        const paint = () => { const kind = $('dbf-kind').value; qsa('[data-for]', d).forEach(x => { x.hidden = !x.dataset.for.split(' ').includes(kind); }); };
        $('dbf-kind').addEventListener('change', paint); paint();
    },
    run: async v => {
        const body = { kind: v.kind }, far = v.kind === 'server' || v.kind === 'external';
        if (far && v.engine) body.engine = v.engine;
        if (v.kind === 'external') { if (!v.server) return 'Say which server or host the database is on.'; body.server = v.server; }
        if (far && v.database) body.database = v.database;
        if (far && v.url) { body.url = v.url; if (v.variable) body.variable = v.variable; }
        const r = await settle(PUT(BASE + '/where/' + encodeURIComponent(name), body));
        if (r.ok) toast('Saved'); return r.ok ? '' : r.error;
    } });
}

const LOCATION = { local: 'on this server', gdrive: 'on Google Drive' };
async function reviveForm(id) {
    const load = async drive => { const r = await GET(BASE + '/backups' + (drive ? '?drive=1' : '')); return r; };
    const r = await load(false), rows = r.ok ? r.data.backups : [];
    const options = list => [...list.map(b => [String(b.id), `${b.name}${b.exists ? '' : ' (deleted)'} · ${fmtDate(b.created)} · ${LOCATION[b.location]}`]), ['file', 'A backup file on this server']];
    form({ title: 'Bring back a backup', go: 'Bring back', body: say('<p>The backup becomes a new database beside the ones you have. Use it for a deleted database, or one from another server.</p>')
        + select('backup', 'Backup', options(rows), id ? String(id) : undefined) + (db.data.engine.drive ? '<button type="button" class="term-btn db-self" data-drive>Look on Google Drive too</button>' : '')
        + `<div data-file>${field('file', 'Path of the file', 'placeholder="/home/you/notes.dump"', 'Made by ATS, or by pg_dump with --format=custom.')}</div>`
        + field('name', 'Name for the new database', 'maxlength="40"', NAME_HELP),
    ready: d => {
        const pick = $('dbf-backup'), paint = () => { qs('[data-file]', d).hidden = pick.value !== 'file'; };
        pick.addEventListener('change', paint); paint();
        const look = qs('[data-drive]', d);
        if (look) look.addEventListener('click', async () => {
            look.disabled = true; look.textContent = 'Looking…';
            const more = await load(true);
            look.textContent = more.ok ? 'Drive is included' : 'Look on Google Drive too'; look.disabled = more.ok;
            if (!more.ok) { toast(more.error, true); return; }
            pick.innerHTML = options(more.data.backups).map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join(''); paint();
        });
    },
    run: async v => {
        if (!NAME_RE.test(v.name)) return NAME_HELP;
        if (v.backup === 'file' && !v.file) return 'Give the path of the backup file.';
        const done = await settle(POST(BASE + '/revive', v.backup === 'file' ? { name: v.name, file: v.file } : { name: v.name, backup_id: +v.backup }));
        if (!done.ok) return done.error;
        toast(`${v.name} is back. Make a secret for it, or link a service.`);
        setTimeout(() => openPanel(v.name), 0);
    } });
}

$('tab-databases').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.db) openPanel(b.dataset.db);
    else if (b.dataset.where) whereForm(b.dataset.where);
    else if (b.dataset.look) window.openTables({ service: b.dataset.look });
    else if (b.dataset.act === 'job-cancel' || b.dataset.act === 'job-confirm') { b.disabled = true; answerJob(b.dataset.job, b.dataset.act); }
    else if (b.dataset.job) { const j = [...db.jobs].find(x => x.id === b.dataset.job); if (j) openJob(j); }
    else if (b.dataset.act === 'retry') { db.err = null; refresh(); }
    else if (b.dataset.act === 'setup') setupForm();
    else if (b.dataset.act === 'new') newForm();
    else if (b.dataset.act === 'address') addressForm();
    else if (b.dataset.act === 'rewind') rewindSetForm();
    else if (b.dataset.act === 'start' || b.dataset.act === 'restart') { b.disabled = true; settle(POST(BASE + '/engine', { action: b.dataset.act })).then(r => { if (!r.ok) toast(r.error, true); }); }
});
$('dbNewBtn').addEventListener('click', newForm);
$('dbReviveBtn').addEventListener('click', () => reviveForm());

// ── one database ────────────────────────────────────────────
function openPanel(name) {
    db.open = name; db.backups = null; db.tests = null; db.backupsErr = null;
    const d = $('dbPanel');
    d.innerHTML = `<header class="mg-ph"><div class="mg-ph-top">
            <button class="mg-back" data-close aria-label="Close"><svg class="mg-ico-back" viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12.5 4 6.5 10l6 6"/></svg><svg class="mg-ico-x" viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m5 5 10 10M15 5 5 15"/></svg></button>
            <div class="mg-ph-title"><h2 id="dbPanelTitle">${esc(name)}</h2><div class="mg-ph-sub" id="dbPanelSub"></div></div></div></header><div class="mg-pbody" id="dbPanelBody"></div>`;
    renderPanel(); openDlg(d); loadBackups();
}
$('dbPanel').addEventListener('close', () => { db.open = null; });
$('dbPanel').addEventListener('click', e => { if (e.target === $('dbPanel')) closeDlg($('dbPanel')); });

async function loadBackups() {
    const name = db.open;
    const [r, t] = await Promise.all([GET(BASE + '/backups?name=' + encodeURIComponent(name)), GET('/backups/tests')]);       // an older ATS does not know the second
    if (db.open !== name) return;
    if (r.ok) { db.backups = r.data.backups; db.backupsErr = null; } else db.backupsErr = r.error;
    db.tests = t.ok && t.data.tests.find(x => x.kind === 'database' && x.name === name) || null;
    const box = $('dbBackups'); if (box) box.innerHTML = backupsHtml();
}
function backupsHtml() {
    if (db.backupsErr) return `<p class="mg-form-err" role="alert">${esc(db.backupsErr)}</p>`;
    if (!db.backups) return skelRows(3);
    if (!db.backups.length) return '<p class="mg-muted">None yet. ATS makes one every night, and one before each restore and delete.</p>';
    const WHY = { manual: 'made by hand', nightly: 'nightly', scheduled: "on the Monitor's schedule", 'before restore': 'before a restore', 'before rewind': 'before a rewind', 'before delete': 'before a delete', 'from the Monitor': 'from the Monitor' };
    const tested = db.tests ? [db.tests.local, db.tests.gdrive].filter(Boolean).map(x => `<p class="mg-note ${x.state === 'passed' ? 'ok' : 'bad'}"><b>${x.location === 'gdrive' ? 'Last test of the Google Drive copy' : 'Last test restore'}</b>, ${esc(fmtAgo(x.at))}. ${esc(testWords(x))}</p>`).join('') : '';
    return tested + `<ul class="mg-domlist db-backups">${db.backups.map(b => `<li><span><b>${esc(fmtDate(b.created))}</b> <span class="mg-muted">${fmtBytes(b.size)}, ${esc(WHY[b.reason] || b.reason)}, ${LOCATION[b.location]}</span></span>
        <span class="mg-btnrow"><button class="term-btn" data-btest="${b.id}">Test</button><button class="term-btn" data-restore="${b.id}">Restore</button><button class="term-btn mg-del" data-bdel="${b.id}">Delete</button></span></li>`).join('')}</ul>`;
}

const block = (label, code) => `<div class="db-code"><div class="mg-logbar"><span>${label}</span><button class="mg-link" data-copycode>Copy</button></div><pre class="mg-pre">${esc(code)}</pre></div>`;
function howTo(d) {
    const web = d.web || `https://${db.data.engine.suggested_host}/${d.name}`;
    return `<details class="db-more"><summary>How an app connects</summary>
        <p class="mg-hint">On this server, link the service. ATS puts the address in its settings, and the app reads it:</p>
        ${block('Python, on this server', `# requirements.txt: psycopg[binary]\nimport os, psycopg\n\nwith psycopg.connect(os.environ["DATABASE_URL"]) as db:\n    rows = db.execute("SELECT title FROM notes WHERE id = %s", (1,)).fetchall()`)}
        <p class="mg-hint">From anywhere else, over HTTPS, once outside access is on. The secret goes in the header, never in the address:</p>
        ${block('Any language, from outside', `curl ${web} \\\n  -H "Authorization: Bearer $DATABASE_SECRET" \\\n  -H "Content-Type: application/json" \\\n  -d '{"sql": "SELECT title FROM notes WHERE id = $1", "params": [1]}'`)}
        <p class="mg-hint">Send <span class="mg-mono">{"transaction": [{"sql": …}, …]}</span> to run several statements together, all or none.</p>
        <p class="mg-hint"><b>An app that uses SQLite now</b> needs small changes: connect with psycopg in place of sqlite3, write %s in place of ?, and copy the old data over once. The full steps are in ATS's docs/databases.md.</p></details>`;
}

function renderPanel() {
    const d = find(db.open), body = $('dbPanelBody');
    if (!d) { if (body && db.data) body.innerHTML = skelRows(4); return; }
    window.atsAccess?.limit($('dbPanel'), d.can);
    const top = body.scrollTop, opened = qsa('details', body).map(x => x.open);
    $('dbPanelSub').innerHTML = `${d.public ? flag('warn', 'open to the internet') : flag('', 'this server only')}<span class="mg-sep">·</span><span>${d.size == null ? 'size unknown' : fmtBytes(d.size)}</span><span class="mg-sep">·</span><span>made ${esc(fmtAgo(d.created))}</span>`;
    const secret = (access, label, what) => { const s = d.secrets[access]; return `<li><span><b>${label}</b> <span class="mg-muted">${s ? `ends in ${esc(s.hint)}, made ${esc(fmtAgo(s.created))}` : what}</span></span>
        <span class="mg-btnrow"><button class="term-btn" data-secret="${access}">${s ? 'Replace' : 'Make one'}</button>${s && access === 'read' ? '<button class="term-btn mg-del" data-secret-off="read">Remove</button>' : ''}</span></li>`; };
    body.innerHTML = `<div class="db-look"><button class="term-btn mg-lg" data-do="tables"${db.data.engine.running === false ? ' disabled' : ''}>Look at its tables</button></div>
        <div class="sec-label">Services that use it</div>
        ${d.services.length || d.used_by.length ? `<ul class="mg-domlist">${d.services.map(s => `<li><span><b>${esc(s.name)}</b> <span class="mg-muted">${s.access === 'read' ? 'can only read' : 'can read and write'}, address in ${esc(s.variable)}${s.web ? ', over the web address' : ''}</span></span><button class="term-btn" data-unlink="${esc(s.name)}">Unlink</button></li>`).join('')}
            ${d.used_by.map((o, i) => `<li><span><b>${esc(o.service)}</b> <span class="mg-muted">on ${esc(o.server)}, added by you</span></span><button class="term-btn" data-other-off="${i}">Remove</button></li>`).join('')}</ul>` : '<p class="mg-muted">None yet.</p>'}
        <div class="mg-btnrow"><button class="dk-primary mg-lg" data-do="link">Link a service</button><button class="term-btn mg-lg" data-do="other">Add one on another server</button></div>
        ${howTo(d)}
        <div class="sec-label">Outside access</div>
        <p class="mg-lead">${d.public ? `Open at <span class="mg-mono">${esc(d.web)}</span>. Only someone with a secret gets an answer.` : 'Off. Only apps on this server can reach it.'}</p>
        <p class="mg-hint">Each request may take ${plural(d.limits.seconds, 'second')} and return ${plural(d.limits.rows, 'row')}. <button class="mg-link" data-do="limits">Change limits</button></p>
        <div class="mg-btnrow"><button class="${d.public ? 'term-btn' : 'dk-primary'} mg-lg" data-do="public">${d.public ? 'Turn off' : 'Turn on outside access'}</button></div>
        <div class="sec-label">Secrets</div>
        <ul class="mg-domlist">${secret('write', 'Read and write', 'none yet')}${secret('read', 'Read only', 'none')}</ul>
        <p class="mg-hint">A secret is shown once, when it is made. Replacing one stops the old one at once. Linked services have their own and are not affected.</p>
        <div class="sec-label">Backups</div>
        <div id="dbBackups">${backupsHtml()}</div>
        <div class="mg-btnrow"><button class="term-btn mg-lg" data-do="backup">Back up now</button>${db.data.engine.rewind ? '<button class="term-btn mg-lg" data-do="rewind">Rewind to a minute</button>' : ''}</div>
        ${d.rewind && d.rewind.length ? `<p class="mg-hint">You can rewind it to any moment ${inParts(d.rewind)}.</p>` : ''}
        <div class="sec-label">Name and delete</div>
        <div class="mg-btnrow"><button class="term-btn mg-lg" data-do="rename">Rename</button><button class="term-btn mg-lg mg-del" data-do="delete">Delete database</button></div>`;
    qsa('details', body).forEach((x, i) => { x.open = !!opened[i]; });
    body.scrollTop = top;
}

const DO = {
    tables: d => window.openTables({ database: d.name }),
    rewind: rewindForm,
    link: d => {
        const linked = new Set(d.services.map(s => s.name)), free = db.data.services.filter(s => !linked.has(s.service));
        if (!free.length) { toast('Every service on this server is linked already'); return; }
        form({ title: `Link a service to ${d.name}`, go: 'Link and restart it', body: say('<p>ATS makes a secret for the service, puts the address in its settings and restarts it. If it does not start, the old settings come back.</p>')
            + select('service', 'Service', free.map(s => [s.service, s.service]))
            + '<p class="mg-warn" data-note hidden></p>'
            + select('access', 'It can', [['write', 'Read and write'], ['read', 'Only read']], 'write')
            + field('variable', 'Setting the address is saved as', 'value="DATABASE_URL"', 'The name the app\'s code reads.')
            + check('replace', 'Replace that setting if the service already has it'),
        ready: x => {
            const paint = () => { const s = free.find(y => y.service === $('dbf-service').value), note = qs('[data-note]', x), text = s && ['folder', 'code'].includes(s.kind) && s.move === 'code' ? `${s.service} opens its database file in its code. A link alone does not move it: its code must change to use the address.` : ''; note.hidden = !text; note.textContent = text; };
            $('dbf-service').addEventListener('change', paint); paint();
        },
        run: async v => {
            const r = await settle(POST(dbPath(d.name, '/links'), { service: v.service, access: v.access, variable: v.variable || 'DATABASE_URL', replace: v.replace }));
            if (r.ok) toast(`${v.service} is linked`); return r.ok ? '' : r.error;
        } });
    },
    other: d => form({ title: 'A service on another server', go: 'Add', body: say(`<p>Note it here so ${esc(d.name)} is never deleted while that service needs it. It connects over the web address with a secret.</p>`) + field('service', 'Service') + field('server', 'Server'),
        run: async v => {
            if (!v.service || !v.server) return 'Give both the service and its server.';
            const r = await settle(PUT(dbPath(d.name, '/used-by'), { others: [...d.used_by, { server: v.server, service: v.service }] })); return r.ok ? '' : r.error;
        } }),
    limits: d => form({ title: 'Limits for requests from outside', go: 'Save', body: field('seconds', 'Seconds one request may take', `type="number" min="1" max="60" value="${d.limits.seconds}"`) + field('rows', 'Rows it may return', `type="number" min="1" max="10000" value="${d.limits.rows}"`),
        run: async v => { const r = await settle(PUT(dbPath(d.name, '/limits'), { seconds: +v.seconds, rows: +v.rows })); return r.ok ? '' : r.error; } }),
    public: d => {
        if (!d.public && !db.data.engine.host) { toast('Choose the address first'); addressForm(); return; }
        const using = d.used_by.length ? `<p class="mg-warn">${esc(d.used_by.map(o => `${o.service} on ${o.server}`).join(', '))} will lose the database.</p>` : '';
        form({ title: d.public ? `Close ${d.name} to the outside?` : `Open ${d.name} to the internet?`, go: d.public ? 'Turn off' : 'Turn on', danger: !d.public,
            body: say(d.public ? `<p>Its web address stops answering at once. Apps on this server are not affected.</p>${using}` : `<p>Anyone on the internet will be able to try <span class="mg-mono">${esc(d.web)}</span>. Without a secret they get nothing, and ten wrong tries lock their address out for ten minutes.</p><p>Whoever has a secret can read ${d.secrets.write ? 'and change ' : ''}everything in ${esc(d.name)}. Traffic passes through Cloudflare, which can see it.</p>`),
            run: async () => {
                const r = await settle(PUT(dbPath(d.name, '/public'), { on: !d.public }));
                if (!r.ok) return r.error;
                const w = r.data.warnings || []; toast(w.length ? w.join(' ') : d.public ? 'Outside access is off' : 'Outside access is on', !!w.length);
            } });
    },
    backup: d => form({ title: `Back up ${d.name}`, go: 'Back up now', body: say('<p>The database stays in use while the backup is made. Backups you make yourself are kept until you delete them.</p>') + (db.data.engine.drive ? check('gdrive', 'Also put an encrypted copy on Google Drive', true) : ''),
        run: async v => { const r = await settle(POST(dbPath(d.name, '/backup'), { gdrive: !!v.gdrive })); if (r.ok) loadBackups(); return r.ok ? '' : r.error; } }),
    rename: d => form({ title: `Rename ${d.name}`, go: 'Rename', body: field('name', 'New name', `maxlength="40" value="${esc(d.name)}"`, NAME_HELP) + '<p class="mg-hint">Linked services on this server keep working. The path from outside changes with the name.</p>',
        run: async v => {
            if (!NAME_RE.test(v.name)) return NAME_HELP;
            const r = await settle(PATCH(dbPath(d.name), { name: v.name })); if (!r.ok) return r.error;
            closeDlg($('dbPanel')); toast(`Renamed to ${v.name}`);
        } }),
    delete: d => {
        const users = usersOf(d);
        if (users.length) { toast(`${users.join(', ')} still ${users.length === 1 ? 'uses' : 'use'} ${d.name}. Unlink ${users.length === 1 ? 'it' : 'them'} first.`, true); return; }
        if (d.public) { toast('Turn outside access off first.', true); return; }
        form({ title: `Delete ${d.name}?`, go: 'Delete', danger: true, type: d.name, body: say('<p>ATS makes a last backup, and deletes nothing if that fails. The backup stays, and can be brought back from this page.</p>'),
            run: async () => { const r = await settle(DEL(dbPath(d.name), { confirm: d.name })); if (!r.ok) return r.error; closeDlg($('dbPanel')); toast(`${d.name} is deleted. Its last backup is kept.`); } });
    }
};

$('dbPanel').addEventListener('click', e => {
    const b = e.target.closest('button'), d = find(db.open);
    if (!b || !d) return;
    const set = b.dataset;
    if (set.do) DO[set.do](d);
    else if ('copycode' in set) copyText(qs('pre', b.closest('.db-code')).textContent, 'Example');
    else if (set.unlink) form({ title: `Unlink ${set.unlink}?`, go: 'Unlink and restart it', danger: true, body: say(`<p>${esc(set.unlink)} loses its access to ${esc(d.name)}: ATS takes the address out of its settings and restarts it. The data stays.</p>`),
        run: async () => { const r = await settle(DEL(dbPath(d.name, '/links/' + encodeURIComponent(set.unlink)))); return r.ok ? '' : r.error; } });
    else if (set.otherOff) settle(PUT(dbPath(d.name, '/used-by'), { others: d.used_by.filter((_, i) => i !== +set.otherOff) })).then(r => { if (!r.ok) toast(r.error, true); });
    else if (set.secret) {
        const make = async () => {
            const r = await settle(POST(dbPath(d.name, '/secret'), { access: set.secret, action: 'reset' }));
            if (!r.ok) return r.error;
            const shown = r.data.shown_once; delete r.data.shown_once; setTimeout(() => showSecret(d.name, shown, set.secret), 0);
        };
        if (d.secrets[set.secret]) form({ title: 'Replace this secret?', go: 'Replace', danger: true, body: say('<p>The one in use now stops working at once, and whoever is connected with it is cut off.</p>'), run: make });
        else { b.disabled = true; make().then(problem => { b.disabled = false; if (problem) toast(problem, true); }); }
    }
    else if (set.secretOff) form({ title: 'Remove the read-only secret?', go: 'Remove', danger: true, body: say('<p>Whoever uses it loses access at once.</p>'), run: async () => { const r = await settle(POST(dbPath(d.name, '/secret'), { access: 'read', action: 'remove' })); return r.ok ? '' : r.error; } });
    else if (set.restore) {
        const b2 = db.backups.find(x => x.id === +set.restore);
        form({ title: `Restore ${d.name}?`, go: 'Restore', danger: true, type: d.name, body: say(`<p>${esc(d.name)} goes back to how it was on <b>${esc(fmtDate(b2.created))}</b>. Everything written since is replaced.</p><p>ATS backs up the present state first, so you can undo this. Services that use it lose their connection for a moment.</p>`),
            run: async () => { const r = await settle(POST(dbPath(d.name, '/restore'), { backup_id: b2.id, confirm: d.name })); if (!r.ok) return r.error; toast(`${d.name} is restored`); loadBackups(); } });
    }
    else if (set.btest) {
        b.disabled = true;
        settle(POST(BASE + '/backups/test', { id: +set.btest })).then(r => { b.disabled = false; toast(r.ok ? testWords(r.data) : r.error, !r.ok || r.data.state !== 'passed'); loadBackups(); });
    }
    else if (set.bdel) {
        const b2 = db.backups.find(x => x.id === +set.bdel);
        form({ title: 'Delete this backup?', go: 'Delete', danger: true, body: say(`<p>The backup of ${esc(d.name)} from <b>${esc(fmtDate(b2.created))}</b>, ${LOCATION[b2.location]}, is deleted for good.</p>`),
            run: async () => { const r = await settle(DEL(BASE + '/backups', { id: b2.id })); if (!r.ok) return r.error; loadBackups(); } });
    }
});
$('dbForm').addEventListener('click', e => { const b = e.target.closest('[data-copyval]'); if (b) copyText(b.dataset.copyval, b.dataset.what); });

if (activeTab === 'databases') fetchDatabases(true);       // the page was open before a reload, ahead of this file
})();
