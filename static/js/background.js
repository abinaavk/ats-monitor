'use strict';

// The "Jobs" tab of a service: workers (programs that always run beside the site) and scheduled tasks (commands at set times).
// Talks to /api/manage/services/NAME/background (manage_api.py). manage.js opens the tab and gives the requests, messages and formats (window.mgKit).
(() => {

const { GET, POST, PATCH, DEL, toast, errBlock, skelRows, fmtAgo, fmtDate, openDlg, closeDlg } = window.mgKit;
const $ = id => document.getElementById(id);
const NAME_RE = /^[a-z0-9][a-z0-9-]{0,30}$/;
const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const LOOK_MS = 5000;
const B = { name: null, box: null, data: null, seq: 0, timer: null, openLog: null, runs: new Set(), busy: null, visible: null };
const path = (rest = '') => '/services/' + encodeURIComponent(B.name) + '/background' + rest;
const iso = seconds => new Date(seconds * 1000).toISOString();
const two = n => String(n).padStart(2, '0');

// ── schedules ───────────────────────────────────────────────
// The common ones have a form of their own. Any other is shown and edited as the five cron fields it is.
function read(text) {
    const f = String(text || '').trim().split(/\s+/), n = v => /^\d+$/.test(v);
    if (f.length !== 5) return { every: 'custom' };
    const [m, h, d, mo, w] = f;
    const rest = d === '*' && mo === '*' && w === '*';
    let x;
    if (rest && h === '*' && (m === '*' || (x = /^\*\/(\d+)$/.exec(m)))) return { every: 'minutes', step: m === '*' ? 1 : +x[1] };
    if (rest && h === '*' && n(m)) return { every: 'hour', minute: +m };
    if (!n(m) || !n(h) || mo !== '*') return { every: 'custom' };
    const time = two(+h) + ':' + two(+m);
    if (rest) return { every: 'day', time };
    if (d === '*' && w === '1-5') return { every: 'week', time, days: [1, 2, 3, 4, 5] };
    if (d === '*' && /^\d(,\d)*$/.test(w)) return { every: 'week', time, days: w.split(',').map(v => +v % 7) };
    if (w === '*' && n(d)) return { every: 'month', time, day: +d };
    return { every: 'custom' };
}
function write(v) {
    const [h, m] = (v.time || '0:0').split(':').map(Number);
    return { minutes: () => v.step === 1 ? '* * * * *' : `*/${v.step} * * * *`, hour: () => `${v.minute} * * * *`, day: () => `${m} ${h} * * *`,
        week: () => `${m} ${h} * * ${v.days.join() === '1,2,3,4,5' ? '1-5' : v.days.join()}`, month: () => `${m} ${h} ${v.day} * *` }[v.every]();
}
const clock = time => new Date(`2000-01-01T${time}`).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
function say(text) {
    const v = read(text);
    if (v.every === 'minutes') return v.step === 1 ? 'Every minute' : `Every ${v.step} minutes`;
    if (v.every === 'hour') return `Every hour at ${v.minute} past`;
    if (v.every === 'day') return `Every day at ${clock(v.time)}`;
    if (v.every === 'week') return (v.days.join() === '1,2,3,4,5' ? 'Monday to Friday' : v.days.length === 7 ? 'Every day' : 'Every ' + v.days.map(d => DAYS[d]).join(', ').replace(/, ([^,]*)$/, ' and $1')) + ` at ${clock(v.time)}`;
    if (v.every === 'month') return `On day ${v.day} of every month at ${clock(v.time)}`;
    return 'Schedule ' + text;
}
// Browsers call some zones by an older name than servers do (Asia/Calcutta).
const mine = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const offset = zone => { try { return new Intl.DateTimeFormat('en', { timeZone: zone, timeZoneName: 'longOffset' }).formatToParts(new Date()).find(p => p.type === 'timeZoneName').value; } catch { return zone; } };
const sameZone = zone => zone === mine || (() => { try { return new Intl.DateTimeFormat('en', { timeZone: zone }).resolvedOptions().timeZone === mine; } catch { return false; } })();

// ── the list ────────────────────────────────────────────────
const badge = (cls, text) => `<span class="mg-st ${cls}">${esc(text)}</span>`;
const button = (act, text, need, more = '') => `<button type="button" class="term-btn${more ? ' ' + more : ''}" data-bg="${act}" data-need="${need}"${B.busy ? ' disabled' : ''}>${text}</button>`;
const RUN = { ok: ['ok', 'Finished'], failed: ['bad', 'Failed'], running: ['warn', 'Running'], cancelled: ['', 'Cancelled'], interrupted: ['bad', 'Interrupted'], missed: ['warn', 'Missed'], skipped: ['warn', 'Skipped'] };
const took = r => { const s = Math.max(0, Math.round((r.finished || Date.now() / 1000) - r.started)); return s < 60 ? s + ' s' : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`; };
const ended = r => (r.code ? `Exit code ${r.code}. ` : '') + (r.note ? r.note.replace(/\.?$/, '.') : '');

function jobHtml(j) {
    const worker = j.kind === 'worker';
    const state = worker ? { running: ['ok', 'Running'], stopped: ['', 'Stopped'], failing: ['bad', 'Failing'] }[j.state] : { running: ['warn', 'Running now'], waiting: ['ok', 'On'], paused: ['', 'Paused'] }[j.state];
    const last = !worker && j.runs.find(r => r.status !== 'running');
    const facts = worker
        ? [j.state === 'failing' ? 'It ends by itself' + (j.code ? ` with exit code ${j.code}` : '') + '. ATS starts it again every few seconds. Its log says why.' : '',
            j.state === 'stopped' ? (j.enabled ? 'It starts with the service.' : 'Stopped by hand. It stays off until you start it.') : '',
            j.state === 'running' ? (j.memory_mb != null ? `${j.memory_mb} MB of memory. ` : '') + (j.restarts ? `Restarted ${j.restarts === 1 ? 'once' : j.restarts + ' times'} by itself.` : '') : '']
        : [`${say(j.schedule)}${sameZone(j.timezone) ? '' : ` (${j.timezone})`}.` + (j.enabled && j.next_run ? ` Next: ${fmtDate(iso(j.next_run))}.` : ''),
            last ? `Last: ${RUN[last.status][1].toLowerCase()} ${fmtAgo(iso(last.started))}. ${ended(last)}` : 'It has not run yet.'];
    const acts = worker
        ? (j.state === 'stopped' && !j.enabled ? button('start', 'Start', 'control') : button('restart', 'Restart', 'control') + button('stop', 'Stop', 'control'))
        : (j.state === 'running' ? button('cancel', 'Cancel this run', 'control') : button('run', 'Run now', 'control')) + (j.enabled ? button('pause', 'Pause', 'control') : button('resume', 'Resume', 'control'));
    const runs = worker || !j.runs.length ? '' : `<details class="mg-details bg-runs"${B.runs.has(j.name) ? ' open' : ''}><summary>Last runs</summary><ul>${j.runs.map(r =>
        `<li>${badge(...RUN[r.status])}<span>${esc(fmtDate(iso(r.started)))}${['missed', 'skipped'].includes(r.status) ? '' : ', ' + took(r)}${r.how === 'hand' ? ', by hand' : ''}${ended(r) ? '. ' + esc(ended(r)) : ''}</span></li>`).join('')}</ul></details>`;
    return `<article class="bg-job" data-job="${esc(j.name)}">
        <div class="bg-head"><h4>${esc(j.name)}</h4>${badge(...state)}</div>
        <code class="bg-cmd">${esc(j.command)}</code>
        ${facts.filter(Boolean).map((t, i) => `<p class="bg-fact${(worker && j.state === 'failing') || (i === 1 && last && ['failed', 'interrupted'].includes(last.status)) ? ' bad' : ''}">${esc(t)}</p>`).join('')}
        <div class="bg-acts">${acts}<button type="button" class="term-btn" data-bg="log">Log</button>${button('edit', 'Edit', 'deploy')}${button('delete', 'Delete', 'deploy', 'danger')}</div>
        ${runs}</article>`;
}

function draw() {
    const d = B.data, box = B.box;
    if (!d || !box.isConnected) return;
    const some = kind => d.jobs.filter(j => j.kind === kind), full = d.jobs.length >= d.limit;
    const none = d.runtime === 'static';
    const add = (kind, text) => none || d.elsewhere ? '' : `<button type="button" class="term-btn" data-bg-add="${kind}" data-need="deploy"${full ? ' disabled title="This service has as many jobs as ATS allows"' : ''}>${text}</button>`;
    const html = `${d.elsewhere ? `<p class="mg-note warn">${esc(d.elsewhere)}</p>` : ''}
        ${none ? '<p class="mg-note">A static site has no program of its own, so it has no jobs. Give them to a Python or Node service.</p>' : ''}
        ${!none && !d.active && !d.elsewhere && d.jobs.length ? '<p class="mg-note warn">The service is stopped, so none of these run. They go on when you start it.</p>' : ''}
        <section class="bg-part"><div class="bg-top"><h3>Workers</h3>${add('worker', 'Add worker')}</div>
            <p class="mg-lead">Programs that always run beside the site, such as a queue worker or a bot. They start, stop and restart with it.</p>
            ${some('worker').map(jobHtml).join('') || (none ? '' : '<p class="mg-muted">No workers.</p>')}</section>
        <section class="bg-part"><div class="bg-top"><h3>Scheduled tasks</h3>${add('task', 'Add task')}</div>
            <p class="mg-lead">Commands that run at set times, such as a nightly cleanup. They run in the folder of the site, with its environment.</p>
            ${some('task').map(jobHtml).join('') || (none ? '' : '<p class="mg-muted">No scheduled tasks.</p>')}</section>`;
    if (html === B.html && box.firstElementChild?.classList.contains('bg')) return;            // nothing changed: leave focus and selection alone
    const held = document.activeElement?.closest?.('.bg-job [data-bg], [data-bg-add]'), at = held && [held.closest('.bg-job')?.dataset.job, held.dataset.bg, held.dataset.bgAdd];
    B.html = html;
    box.innerHTML = `<div class="bg">${html}</div>`;
    if (at) [...box.querySelectorAll('[data-bg], [data-bg-add]')].find(b => b.closest('.bg-job')?.dataset.job === at[0] && b.dataset.bg === at[1] && b.dataset.bgAdd === at[2])?.focus();
}

async function load(quiet) {
    const seq = ++B.seq;
    const r = await GET(path());
    if (seq !== B.seq || !B.box?.isConnected) return;
    if (!r.ok) {
        if (quiet && B.data) return;                       // one missed look is no reason to take the page away
        B.html = null;
        B.box.innerHTML = r.code === 'unsupported' || r.status === 404 && r.code !== 'notfound'
            ? '<p class="mg-note warn">The ATS on this server is too old for workers and scheduled tasks. Update ATS on it (Settings, Updates), then open this tab again.</p>' : errBlock(r, 'bg-retry');
        return;
    }
    B.data = r.data;
    draw();
}

function open(box, name) {
    Object.assign(B, { box, name, data: null, html: null, busy: null, runs: new Set() });
    box.innerHTML = skelRows(5);
    if (!box.dataset.bound) { box.dataset.bound = '1'; box.addEventListener('click', clicked); box.addEventListener('toggle', e => {
        const job = e.target.closest?.('.bg-job')?.dataset.job;
        if (job) B.runs[e.target.open ? 'add' : 'delete'](job);
    }, true); }
    load();
}
function follow(visible) {
    B.visible = visible;
    clearInterval(B.timer);
    B.timer = setInterval(() => {
        if (!B.box?.isConnected || !B.visible()) { clearInterval(B.timer); B.timer = null; return; }
        if (!document.hidden && !B.busy) load(true);
    }, LOOK_MS);
}

const DONE = { start: 'started', stop: 'stopped', restart: 'restarted', run: 'started', cancel: 'cancelled', pause: 'paused', resume: 'on again' };
async function clicked(e) {
    if (e.target.closest('[data-act="bg-retry"]')) { load(); return; }
    const add = e.target.closest('[data-bg-add]');
    if (add) { form(add.dataset.bgAdd); return; }
    const b = e.target.closest('[data-bg]');
    if (!b || B.busy) return;
    const job = B.data.jobs.find(j => j.name === b.closest('.bg-job').dataset.job), act = b.dataset.bg;
    if (act === 'log') { window.mgShowLog('job:' + job.name); return; }
    if (act === 'edit') { form(job.kind, job); return; }
    if (act === 'delete') {
        const ok = await window.confirmDlg({ title: `Delete ${job.name}?`, body: `<p>${job.kind === 'worker' ? 'The worker is stopped' : 'The task no longer runs'}, and its log${job.kind === 'task' ? ' and history are' : ' is'} deleted. The files of the site stay.</p>`, confirm: 'Delete', danger: true });
        if (!ok) return;
    }
    B.busy = act;
    B.html = null; draw();
    const name = B.name, rest = '/' + encodeURIComponent(job.name);
    const r = act === 'delete' ? await DEL(path(rest)) : await POST(path(rest + '/action'), { action: act });
    if (B.name !== name) return;
    B.busy = null;
    finish(r, `${job.name} ${act === 'delete' ? 'deleted' : DONE[act]}`);
}
function finish(r, said) {
    B.html = null;
    B.seq++;                                               // an older look must not paint over this
    if (r.ok && r.data.jobs) B.data = Object.assign({}, B.data, r.data);
    draw();
    const warning = r.ok && (r.data.warnings || [])[0];
    toast(r.ok ? (warning ? warning.split('\n')[0] : said) : r.error, !r.ok || !!warning);
    if (!r.ok) load(true);
}

// ── add and edit ────────────────────────────────────────────
function form(kind, job) {
    const d = $('bgForm'), worker = kind === 'worker', v = job ? read(job.schedule) : { every: 'day', time: '03:00' };
    const zones = (() => { try { return Intl.supportedValuesOf('timeZone'); } catch { return []; } })();
    const zone = job ? job.timezone : mine;
    const pick = (list, on) => list.map(([k, l]) => `<option value="${k}"${String(k) === String(on) ? ' selected' : ''}>${l}</option>`).join('');
    const steps = [1, 2, 5, 10, 15, 20, 30];
    if (v.step && !steps.includes(v.step)) steps.push(v.step);
    const example = B.data.runtime === 'node' ? (worker ? 'node worker.js' : 'npm run cleanup') : B.data.runtime === 'docker' ? (worker ? 'python worker.py' : 'python cleanup.py') : worker ? 'python worker.py' : 'python manage.py cleanup';
    d.innerHTML = `<form autocomplete="off" novalidate>
        <div class="dk-dhead"><h2 id="bgFormTitle">${job ? 'Edit ' + esc(job.name) : worker ? 'Add a worker' : 'Add a scheduled task'}</h2></div>
        <div class="mg-cbody">
            ${job ? '' : `<div class="mg-f"><label for="bgName">Name</label><input class="filter-input" id="bgName" maxlength="31" spellcheck="false" autocapitalize="off" placeholder="${worker ? 'queue' : 'cleanup'}" autofocus><p class="mg-hint">Small letters, digits and dashes.</p></div>`}
            <div class="mg-f"><label for="bgCommand">Command</label><input class="filter-input" id="bgCommand" maxlength="500" spellcheck="false" autocapitalize="off" value="${esc(job ? job.command : '')}" placeholder="${example}">
                <p class="mg-hint">Runs in the site's folder, with its environment${B.data.runtime === 'docker' ? ', in a container of its own from the same image' : ''}. One command, without <code>&amp;&amp;</code>.</p></div>
            ${worker ? '' : `<div class="mg-f"><label for="bgEvery">When</label><select class="filter-input" id="bgEvery">${pick([['minutes', 'Every few minutes'], ['hour', 'Every hour'], ['day', 'Every day'], ['week', 'On some days of the week'], ['month', 'Every month'], ['custom', 'Custom (cron)']], v.every)}</select></div>
            <div class="bg-when">
                <div class="mg-f" data-for="minutes"><label for="bgStep">Every</label><select class="filter-input" id="bgStep">${pick(steps.sort((a, b) => a - b).map(n => [n, n === 1 ? 'minute' : n + ' minutes']), v.step || 15)}</select></div>
                <div class="mg-f" data-for="hour"><label for="bgMinute">Minutes past the hour</label><input class="filter-input" id="bgMinute" type="number" inputmode="numeric" min="0" max="59" value="${v.minute ?? 0}"></div>
                <fieldset class="mg-fs bg-days" data-for="week"><legend>Days</legend><div>${[1, 2, 3, 4, 5, 6, 0].map(n => `<label><input type="checkbox" value="${n}"${(v.days || [1]).includes(n) ? ' checked' : ''}><span>${DAYS[n].slice(0, 3)}</span></label>`).join('')}</div></fieldset>
                <div class="mg-f" data-for="month"><label for="bgDay">Day of the month</label><input class="filter-input" id="bgDay" type="number" inputmode="numeric" min="1" max="31" value="${v.day || 1}"></div>
                <div class="mg-f" data-for="day week month"><label for="bgTime">Time</label><input class="filter-input" id="bgTime" type="time" value="${v.time || '03:00'}"></div>
                <div class="mg-f" data-for="custom"><label for="bgCron">Minute, hour, day, month, weekday</label><input class="filter-input" id="bgCron" maxlength="100" spellcheck="false" value="${esc(job ? job.schedule : '0 3 * * *')}"></div>
            </div>
            <div class="mg-f"><label for="bgZone">Time zone</label><input class="filter-input" id="bgZone" list="bgZones" maxlength="64" spellcheck="false" value="${esc(zone)}"><datalist id="bgZones">${zones.map(z => `<option value="${esc(z)}">`).join('')}</datalist></div>
            <p class="bg-next" id="bgNext" aria-live="polite"></p>
            <div class="mg-f"><label for="bgLimit">Stop it after (minutes)</label><input class="filter-input" id="bgLimit" type="number" inputmode="numeric" min="1" max="1440" value="${job ? job.timeout_minutes : 60}"></div>
            <label class="toggle-label"><input type="checkbox" id="bgCatch"${job && job.catch_up ? ' checked' : ''}><span>If the server was off at that time, run it when it is back</span></label>`}
            <p class="mg-form-err" id="bgErr" role="alert" hidden></p>
        </div>
        <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" data-close>Cancel</button><button type="submit" class="dk-primary mg-lg" id="bgSave">${job ? 'Save' : 'Add'}</button></div></form>`;
    const el = d.querySelector('form'), fail = text => { $('bgErr').textContent = text; $('bgErr').hidden = !text; if (text) $('bgErr').scrollIntoView({ block: 'nearest' }); };
    const schedule = () => {
        const every = $('bgEvery').value;
        if (every === 'custom') return $('bgCron').value.trim();
        const days = [...d.querySelectorAll('.bg-days input:checked')].map(x => +x.value).sort();
        if (every === 'week' && !days.length) throw new Error('Choose at least one day.');
        if (['day', 'week', 'month'].includes(every) && !$('bgTime').value) throw new Error('Choose a time.');
        const number = (id, lo, hi, what) => { const n = Number($(id).value); if (!Number.isInteger(n) || n < lo || n > hi || !$(id).value) throw new Error(`${what} must be between ${lo} and ${hi}.`); return n; };
        return write({ every, days, time: $('bgTime').value, step: +$('bgStep').value, minute: every === 'hour' ? number('bgMinute', 0, 59, 'The minutes') : 0, day: every === 'month' ? number('bgDay', 1, 31, 'The day') : 1 });
    };
    let look, seen = 0;
    const next = () => {
        if (worker) return;
        for (const part of d.querySelectorAll('[data-for]')) part.hidden = !part.dataset.for.split(' ').includes($('bgEvery').value);
        clearTimeout(look);
        const at = ++seen;
        if (!$('bgNext').textContent) $('bgNext').textContent = 'Working out the next times…';
        look = setTimeout(async () => {
            let text;
            try { text = schedule(); } catch (error) { $('bgNext').textContent = error.message; return; }
            const r = await GET(`${path()}-times?schedule=${encodeURIComponent(text)}&timezone=${encodeURIComponent($('bgZone').value.trim())}`);
            if (at !== seen || !$('bgNext')) return;
            const away = !sameZone($('bgZone').value.trim()) && r.ok && offset($('bgZone').value.trim()) !== offset(mine);
            $('bgNext').textContent = r.ok ? `Next: ${r.data.next.slice(0, 3).map(t => fmtDate(iso(t))).join(' · ')}${away ? ' in your own time' : ''}` : r.error;
        }, 300);
    };
    el.addEventListener('input', () => { fail(''); next(); });
    el.addEventListener('submit', async e => {
        e.preventDefault();
        const body = { command: $('bgCommand').value.trim() };
        if (!job) {
            body.job = $('bgName').value.trim(); body.kind = kind;
            if (!NAME_RE.test(body.job)) { fail('Name it with small letters, digits and dashes, starting with a letter or digit.'); $('bgName').focus(); return; }
        }
        if (!body.command) { fail('Say which command to run.'); $('bgCommand').focus(); return; }
        if (!worker) {
            try { body.schedule = schedule(); } catch (error) { fail(error.message); return; }
            body.timezone = $('bgZone').value.trim() || 'UTC'; body.catch_up = $('bgCatch').checked;
            body.timeout_minutes = Number($('bgLimit').value);
            if (!Number.isInteger(body.timeout_minutes) || body.timeout_minutes < 1 || body.timeout_minutes > 1440) { fail('The limit must be between 1 and 1440 minutes.'); $('bgLimit').focus(); return; }
        }
        const save = $('bgSave'), name = B.name, text = save.textContent;
        save.disabled = true; save.textContent = worker ? 'Starting…' : 'Saving…';
        const r = job ? await PATCH(path('/' + encodeURIComponent(job.name)), body) : await POST(path(), body);
        if (B.name !== name) { closeDlg(d); return; }
        if (!r.ok) { save.disabled = false; save.textContent = text; fail(r.error); return; }
        closeDlg(d);
        finish(r, job ? `${job.name} saved` : `${body.job} added`);
    });
    openDlg(d);
    next();
}

window.atsBackground = { open, follow };
})();
