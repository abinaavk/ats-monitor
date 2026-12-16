'use strict';
/* Overview, Metrics, Logs, Audit, Database and Stats.
   Loaded before main.js; uses its api(), tabFailure(), stamp(), esc() and activeTab at call time.
   Everything here is prefixed vw so it never collides with manage.js or docker.js. */

// ── formatting ─────────────────────────────────────────────
function vwDate(value) {
    if (value == null || value === '') return null;
    const text = String(value);
    // SQLite CURRENT_TIMESTAMP is UTC without a zone ("2026-12-10 11:40:36"); an ISO time without a zone is local.
    const d = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$/.test(text) ? new Date(text.replace(' ', 'T') + 'Z') : new Date(text);
    return isNaN(d) ? null : d;
}
function vwAgo(value) {
    const d = vwDate(value);
    if (!d) return value ? String(value) : 'never';
    const s = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
    if (s < 45) return 'just now';
    if (s < 3600) return Math.round(s / 60) + 'm ago';
    if (s < 86400) return Math.round(s / 3600) + 'h ago';
    if (s < 86400 * 30) return Math.round(s / 86400) + 'd ago';
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function vwStamp(value) {
    const d = vwDate(value);
    return d ? d.toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : String(value ?? '');
}
function vwBytes(n) {
    if (n == null || n === '' || isNaN(n)) return '—';
    const units = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0, v = Number(n);
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return (i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)) + ' ' + units[i];
}
const vwNum = v => (v == null || isNaN(v) ? '—' : Number(v).toLocaleString('en-GB'));
const vwPct = v => (v == null || isNaN(v) ? '—' : (Math.round(Number(v) * 10) / 10) + '%');
const vwLevel = (pct, warn, bad) => (pct == null ? '' : pct >= bad ? 'bad' : pct >= warn ? 'warn' : 'ok');
function vwMeter(id, pct, warn, bad) {
    const el = document.getElementById(id);
    if (!el) return;
    el.style.width = Math.max(0, Math.min(100, Number(pct) || 0)) + '%';
    const lvl = vwLevel(pct, warn, bad);
    el.className = lvl === 'ok' ? '' : lvl;
}
function vwSet(id, html) { const el = document.getElementById(id); if (el && el.innerHTML !== html) el.innerHTML = html; }
function vwOpenService(name) {
    document.querySelector('.nav-link[data-tab="manage"]')?.click();
    if (typeof openPanel === 'function') openPanel(name);
}
function vwHighlight(text, needle) {
    const raw = String(text ?? '');
    if (!needle) return esc(raw);
    // Lower-case one character at a time and remember where each came from: a few characters ("İ") grow when
    // lower-cased, so an index into raw.toLowerCase() is not always the same index into raw.
    let lower = '';
    const from = [];
    for (let i = 0; i < raw.length;) {
        const ch = String.fromCodePoint(raw.codePointAt(i)), low = ch.toLowerCase();
        for (let k = 0; k < low.length; k++) from.push(i);
        lower += low;
        i += ch.length;
    }
    from.push(raw.length);
    const parts = [];
    let at = 0, done = 0, hit;
    while ((hit = lower.indexOf(needle, at)) !== -1) {
        at = hit + needle.length;
        const start = Math.max(from[hit], done), end = Math.max(from[at], from[hit] + 1);
        if (end <= start) continue;                      // inside a character already marked
        parts.push(esc(raw.slice(done, start)), '<mark>', esc(raw.slice(start, end)), '</mark>');
        done = end;
    }
    parts.push(esc(raw.slice(done)));
    return parts.join('');
}
function vwChips(container, items, active, onPick) {
    const el = document.getElementById(container);
    if (!el) return;
    const html = items.map(([key, label, count, tone]) =>
        `<button type="button" class="vw-chip ${tone || ''}" data-key="${esc(key)}" aria-pressed="${key === active}">${esc(label)}${count == null ? '' : ` <b>${vwNum(count)}</b>`}</button>`).join('');
    if (el.innerHTML !== html) el.innerHTML = html;
    el.onclick = e => { const b = e.target.closest('[data-key]'); if (b) onPick(b.dataset.key); };
}

// ═══════════════════════════════════════════════════════════
//   OVERVIEW + METRICS (one request feeds both)
// ═══════════════════════════════════════════════════════════
let vwKnownServices = new Set();          // names of this server's services, so other views can link to them
async function fetchOverview() {
    vwFleet();
    const d = await api('/api/overview');
    if (!d || typeof d !== 'object' || !Array.isArray(d.services)) {
        if (d) lastApiError = { status: 200, message: 'The server sent an unexpected answer.' };
        tabFailure('overview', true); return;
    }
    tabFailure('overview', false);
    vwKnownServices = new Set(d.services.map(x => x.name));
    vwOverview(d);
    vwMetrics(d);
    stamp();
}

// ── fleet strip: every server at a glance (the primary Local only; it holds the registry) ──
let vwFleetAt = 0, vwFleetData = [];
let vwFleetWatcherStale = false, vwLiveHost = null;    // vwLiveHost: this page's own reading of the server being viewed
let vwLast = null, vwOwn = null;                       // the last overview answer, and the viewed server's own problems in the status card
async function vwFleet(force = false) {
    const box = document.getElementById('ovFleet');
    if (!box || (!force && Date.now() - vwFleetAt < 30000)) return;
    vwFleetAt = Date.now();
    let data = null;
    try { const r = await fetch('/api/fleet'); data = r.ok ? await r.json() : null; } catch { data = null; }
    vwFleetData = data && Array.isArray(data.servers) ? data.servers : [];
    vwFleetWatcherStale = !!(data && data.watcher && data.watcher.stale);
    if (vwLast) vwStatusCard(vwLast, vwHistory(vwLast));       // the watcher's findings belong in the status card too
    vwPaintFleet();
}

function vwPaintFleet() {
    const box = document.getElementById('ovFleet'), servers = vwFleetData;
    if (!box) return;
    if (servers.length < 2) { box.hidden = true; box.innerHTML = ''; return; }        // a single server needs no fleet view
    const current = window.atsTarget && window.atsTarget.id;
    const tone = s => s.status === 'up' ? 'ok' : s.status === 'down' ? 'bad' : s.status === 'disabled' ? '' : 'warn';
    const word = s => ({ up: 'online', down: 'down', disabled: 'disconnected', unknown: 'not checked yet' })[s.status] || s.status;
    // Same format as the tiles below, so one number never appears two ways on the page.
    const metric = (label, v) => v == null ? '' : `<span><b>${esc(vwPct(v))}</b> ${label}</span>`;
    box.hidden = false;
    const html = servers.map(s => {
        // The server you are looking at shows this page's live reading (the tiles' numbers), not the watcher's minute-old snapshot.
        const m = Object.assign({}, s.metrics || {}, s.id === current && vwLiveHost ? vwLiveHost : {});
        // For that server the count is also the status card's, so the two can never disagree.
        const own = s.id === current ? vwOwn : null, alerts = own ? own.length : vwReported(m), onlyWarn = !!own && own.every(i => i.tone !== 'bad');
        const up = s.status === 'up' || (s.id === current && vwLiveHost);
        return `<button type="button" class="vw-srv${s.id === current ? ' current' : ''}" data-server="${esc(s.id)}" aria-pressed="${s.id === current}"
                title="${esc(s.id === current ? 'You are viewing this server' : 'Switch to ' + s.name)}${s.error ? ' · ' + esc(s.error) : ''}">
            <span class="vw-srv-h"><span class="vw-dot ${s.id === current && vwLiveHost ? 'ok' : tone(s)}" aria-hidden="true"></span><b>${esc(s.name)}</b><small>${s.local ? 'Local' : 'Global'}</small></span>
            <span class="vw-srv-m">${up ? metric('CPU', m.cpu) + (typeof m.cpu_temp === 'number' ? `<span><b>${esc(vwDeg(m.cpu_temp))}</b></span>` : '') + metric('mem', m.memory) + metric('disk', m.disk) : `<span>${esc(word(s))}</span>`}</span>
            <span class="vw-srv-f">${m.ats ? `<code>${esc(m.ats)}</code>` : ''}${s.outdated ? ' <span class="vw-srv-warn">update available</span>' : ''}${alerts ? ` <span class="${onlyWarn ? 'vw-srv-warn' : 'vw-srv-bad'}">${alerts} ${onlyWarn ? 'warning' : 'problem'}${alerts === 1 ? '' : 's'}</span>` : ''}</span>
        </button>`;
    }).join('') + (vwFleetWatcherStale ? '<p class="vw-muted vw-fleet-note">The fleet watcher has not run recently: restart ATS on this server to refresh these cards.</p>' : '');
    if (box.innerHTML !== html) box.innerHTML = html;
}
document.getElementById('ovFleet')?.addEventListener('click', e => {
    const b = e.target.closest('[data-server]');
    const select = document.getElementById('activeServer');
    if (!b || !select || select.disabled || b.dataset.server === select.value) return;
    select.value = b.dataset.server;
    select.dispatchEvent(new Event('change'));           // servers.js switches the target (and reloads the page there)
});

// Disks /etc/fstab expects that are not mounted: their data is unreachable and anything writing there fills the root disk.
const vwMissing = d => (Array.isArray(d.mounts) ? d.mounts : []).filter(m => m && !m.mounted);

// SMART health of each physical disk, as ATS reads it. null: smartmontools is missing; undefined: this ATS cannot tell.
const vwSmart = d => (Array.isArray(d.smart) ? d.smart : []).filter(x => x && typeof x === 'object');
const vwDiskName = x => `${x.model || 'disk'} (${x.device})`;

// The CPU temperature and its warning / alert levels: 10 °C under the chip's own "high" limit, then the limit itself (85 °C if it has none).
const vwTemp = d => (d.cpu_temp && typeof d.cpu_temp.celsius === 'number') ? d.cpu_temp : null;
const vwTempLimit = t => (typeof t.high === 'number' && t.high > 0 ? t.high : 85);
const vwTempLevel = t => t.celsius >= vwTempLimit(t) ? 'bad' : t.celsius >= vwTempLimit(t) - 10 ? 'warn' : 'ok';
const vwDeg = v => `${Math.round(v)} °C`;

function vwDisks(d) {
    const list = Array.isArray(d.disks) && d.disks.length ? d.disks : [d.disk_root, d.disk_storage].filter(Boolean);
    return list.filter(x => x && x.total > 0);
}

// A short history of CPU and memory, kept in this browser tab per server, so the tiles can show a trend.
const VW_HIST_POINTS = 60, VW_HIST_GAP = 9000;          // about 10 minutes at the 5 s refresh (one point per ~10 s)
function vwHistory(d) {
    const key = 'ats.hist.' + ((window.atsTarget && window.atsTarget.id) || 'local');
    let h;
    try { h = JSON.parse(sessionStorage.getItem(key) || 'null'); } catch { h = null; }
    if (!h || !Array.isArray(h.cpu)) h = { at: 0, cpu: [], ram: [] };
    if (Date.now() - h.at >= VW_HIST_GAP && d.cpu != null) {
        h.at = Date.now();
        h.cpu.push(Math.round(d.cpu * 10) / 10); h.ram.push(d.ram ? Math.round(d.ram.pct * 10) / 10 : null);
        h.cpu = h.cpu.slice(-VW_HIST_POINTS); h.ram = h.ram.slice(-VW_HIST_POINTS);
        try { sessionStorage.setItem(key, JSON.stringify(h)); } catch { /* a convenience only */ }
    }
    return h;
}
const vwRecent = (values, n = 3) => { const v = values.filter(x => x != null).slice(-n); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };

// How many things the fleet watcher found wrong on a server.
const vwReported = m => ['alerts', 'failed', 'missing', 'disk_health'].reduce((n, key) => n + ((m && m[key]) || []).length, 0);

// What the watcher found on the server being viewed that /api/overview cannot see: failed systemd units ATS does not manage, and
// unacknowledged ATS alerts. Anything this page reads live (services, disks, mounts) is left out, so nothing is listed twice.
function vwWatcherIssues(d, add) {
    const id = window.atsTarget && window.atsTarget.id, entry = (vwFleetData || []).find(x => x.id === id), m = entry && entry.metrics;
    if (!m) return;
    const managed = new Set(d.services.map(s => s.name));
    (m.failed || []).filter(unit => !managed.has(String(unit).replace(/\.service$/, '')))
        .forEach(unit => add('warn', `System service ${unit} has failed: run systemctl status ${unit} to see why`, { tab: 'terminal', label: 'Terminal' }));
    (m.alerts || []).filter(a => a && !(a.kind === 'service' && managed.has(a.name)) && !(a.kind === 'disk' && vwDisks(d).some(x => x.pct >= 75)))
        .forEach(a => add('bad', `${a.name === 'SYSTEM' ? 'This server' : a.name}: ${a.message || a.kind + ' problem'}`, { tab: 'activity', pane: 'alerts', label: 'Alerts' }));
    if (!Array.isArray(d.mounts)) (m.missing || []).forEach(path => add('bad', `Disk ${path} is not mounted`));
    if (d.smart === undefined) (m.disk_health || []).forEach(text => add('bad', `Disk ${text}`));
}

// Warnings and errors the reader chose to hide, kept in this browser. A key leaves the numbers out ("Disk / is #% full"), so a
// hidden warning stays hidden while its figure moves, and holds the tone and server, so it comes back when it turns into an
// error or appears on another server. Minimised: the card shows only its headline.
const VW_MUTED = 'ats.mutedIssues', VW_MIN = 'ats.ovIssuesMin';
const vwIssueKey = (tone, text) => `${(window.atsTarget && window.atsTarget.id) || 'local'}|${tone}|${String(text).replace(/\d+(\.\d+)?/g, '#')}`;
function vwMuted() {
    try { const v = JSON.parse(localStorage.getItem(VW_MUTED) || '[]'); return new Set(Array.isArray(v) ? v : []); } catch { return new Set(); }
}
function vwSaveMuted(set) { try { localStorage.setItem(VW_MUTED, JSON.stringify([...set].slice(-200))); } catch { /* a convenience only */ } }
function vwMinimised() { try { return localStorage.getItem(VW_MIN) === '1'; } catch { return false; } }

function vwIssues(d, h) {
    const issues = [], add = (tone, text, action) => issues.push({ tone, text, action, key: vwIssueKey(tone, text) });
    d.services.filter(s => s.status !== 'online').forEach(s => add('bad', `${s.name} is not running`, { svc: s.name, label: 'Open' }));
    const cpu = vwRecent(h.cpu) ?? d.cpu, ram = vwRecent(h.ram) ?? (d.ram && d.ram.pct);
    if (cpu != null && cpu >= 70) add(cpu >= 90 ? 'bad' : 'warn', `CPU has averaged ${vwPct(cpu)} over the last readings`);
    if (ram != null && ram >= 75) add(ram >= 90 ? 'bad' : 'warn', `Memory is ${vwPct(ram)} used${d.ram ? ` (${d.ram.used} of ${d.ram.total} GB)` : ''}`);
    if (d.load) {
        const per = d.load[0] / (d.cores || 1);
        if (per >= 1) add(per >= 2 ? 'bad' : 'warn', `Load is ${d.load[0]} on ${d.cores || 1} cores (${per.toFixed(1)} per core)`);
    }
    const temp = vwTemp(d);
    if (temp && vwTempLevel(temp) !== 'ok') add(vwTempLevel(temp), `CPU is at ${vwDeg(temp.celsius)} (its limit is ${vwDeg(vwTempLimit(temp))}): check its fan, dust and airflow`);
    if (d.swap && d.swap.total > 0 && d.swap.pct >= 60) add(d.swap.pct >= 80 ? 'bad' : 'warn', `Swap is ${vwPct(d.swap.pct)} used`);
    vwSmart(d).forEach(x => (Array.isArray(x.problems) ? x.problems : []).forEach(p => add(p.level === 'bad' ? 'bad' : 'warn',
        `Disk ${vwDiskName(x)} ${p.text}${p.level === 'bad' ? ': back up what is on it and plan to replace it' : ''}`)));
    if (d.smart === null) add('warn', 'Disk health is not watched, so a failing disk gives no warning: install smartmontools (sudo apt install smartmontools)');
    vwMissing(d).forEach(m => add('bad', `Disk ${m.path}${m.source ? ` (${m.source})` : ''} is not mounted: /etc/fstab expects it. Check it is attached, then run sudo mount -a`));
    vwDisks(d).forEach(x => { if (x.pct >= 75) add(x.pct >= 90 ? 'bad' : 'warn', `Disk ${x.path} is ${vwPct(x.pct)} full (${Math.round((x.total - x.used) * 10) / 10} GB free)`); });
    if (d.internet === false) add('bad', 'This server cannot reach the internet');
    if (d.dns === false) add('bad', 'DNS lookups are failing on this server');
    if (d.cloudflare === false) add('warn', 'The Cloudflare tunnel service is not running: sites routed through it are unreachable', { tab: 'settings', label: 'Settings' });
    if (d.db_exists && !d.db_integrity) add('bad', 'The ATS database failed its integrity check: ' + (d.db_status || 'unknown problem'));
    vwWatcherIssues(d, add);
    const muted = vwMuted();
    vwOwn = issues.filter(i => !muted.has(i.key));       // up to here: this server (less what the reader hid). Below: the others
    const current = window.atsTarget && window.atsTarget.id;
    (vwFleetData || []).filter(x => !x.local && x.id !== current).forEach(x => {
        if (x.status === 'down') add('bad', `Server ${x.name} is unreachable`, { server: x.id, label: 'Details', tab: 'settings' });
        else if (x.status === 'up') {
            const n = vwReported(x.metrics);
            if (n) add('warn', `Server ${x.name} reports ${n} problem${n === 1 ? '' : 's'}`, { server: x.id, label: 'Switch' });
        }
    });
    return issues.sort((a, b) => (a.tone === 'bad' ? 0 : 1) - (b.tone === 'bad' ? 0 : 1));
}

// status card: one headline, then every problem with the place to fix it (less the ones the reader hid; minimised: headline only)
function vwStatusCard(d, h) {
    const total = d.services.length, online = d.services.filter(s => s.status === 'online').length;
    const all = vwIssues(d, h), muted = vwMuted(), issues = all.filter(i => !muted.has(i.key)), hidden = all.length - issues.length;
    const bad = issues.filter(i => i.tone === 'bad').length, warn = issues.length - bad;
    const card = document.getElementById('ovStatus');
    if (card) {
        const min = vwMinimised();
        card.className = 'ov-status ' + (bad ? 'bad' : warn ? 'warn' : 'ok') + (min ? ' min' : '');
        document.getElementById('ovStatusTitle').textContent = bad ? `${issues.length} problem${issues.length === 1 ? ' needs' : 's need'} attention`
            : warn ? `${warn} warning${warn === 1 ? '' : 's'}` : 'Everything is healthy';
        document.getElementById('ovStatusSub').textContent = (total
            ? `${online} of ${total} service${total === 1 ? '' : 's'} running · uptime ${d.uptime || 'unknown'}` : `No services deployed yet · uptime ${d.uptime || 'unknown'}`)
            + (hidden ? ` · ${hidden} hidden` : '');
        const toggle = document.getElementById('ovMin');
        if (toggle) {
            toggle.hidden = !all.length;
            toggle.textContent = min ? (issues.length ? `Show ${issues.length}` : 'Show') : 'Minimise';
            toggle.setAttribute('aria-expanded', String(!min));
        }
        vwSet('ovIssues', issues.map((i, n) => `<li class="${i.tone}"><span class="vw-dot ${i.tone}" aria-hidden="true"></span><span>${esc(i.text)}</span><span class="ov-issue-acts">${i.action
            ? `<button type="button" class="term-btn" data-issue="${n}">${esc(i.action.label)}</button>` : ''}<button type="button" class="term-btn ov-hide" data-mute="${n}" title="Hide this until it changes or gets worse" aria-label="Hide: ${esc(i.text)}">Hide</button></span></li>`).join('')
            + (hidden ? `<li class="ov-hidden"><span></span><span class="vw-muted">${hidden} hidden warning${hidden === 1 ? '' : 's'} or error${hidden === 1 ? '' : 's'}</span><span class="ov-issue-acts"><button type="button" class="term-btn" data-unmute="1">Show hidden</button></span></li>` : ''));
        card.dataset.issues = JSON.stringify(issues.map(i => i.action || null));
        card.dataset.keys = JSON.stringify(issues.map(i => i.key));
    }
}

// Hide one issue, bring the hidden ones back, or minimise the card; then redraw from the last answer at once.
function vwRedrawStatus() { if (vwLast) { vwStatusCard(vwLast, vwHistory(vwLast)); vwPaintFleet(); } }
document.getElementById('ovMin')?.addEventListener('click', () => {
    try { localStorage.setItem(VW_MIN, vwMinimised() ? '0' : '1'); } catch { /* a convenience only */ }
    vwRedrawStatus();
});
document.getElementById('ovIssues')?.addEventListener('click', e => {
    const hide = e.target.closest('[data-mute]'), show = e.target.closest('[data-unmute]');
    if (!hide && !show) return;
    e.stopImmediatePropagation();
    const muted = vwMuted();
    if (hide) {
        let keys = [];
        try { keys = JSON.parse(document.getElementById('ovStatus').dataset.keys || '[]'); } catch { keys = []; }
        const key = keys[Number(hide.dataset.mute)];
        if (key) muted.add(key);
    } else {
        const server = `${(window.atsTarget && window.atsTarget.id) || 'local'}|`;
        [...muted].filter(k => k.startsWith(server)).forEach(k => muted.delete(k));
    }
    vwSaveMuted(muted);
    vwRedrawStatus();
});

function vwOverview(d) {
    const total = d.services.length, online = d.services.filter(s => s.status === 'online').length, down = total - online;
    const h = vwHistory(d);
    vwLast = d;
    vwStatusCard(d, h);
    // tiles
    const kpi = (id, cls) => document.getElementById(id)?.closest('.vw-kpi')?.setAttribute('class', 'vw-kpi ' + (cls || ''));
    vwSet('ov-online', `${online}<small>/${total}</small>`);
    vwSet('ov-total', esc(total === 0 ? 'none deployed' : down ? down + ' not running' : 'all running'));
    kpi('ov-online', total === 0 ? '' : down ? 'bad' : 'ok');
    vwSet('ovSvcStrip', d.services.slice().sort((a, b) => String(a.name).localeCompare(b.name))
        .map(s => `<i class="${s.status === 'online' ? 'ok' : 'bad'}" title="${esc(s.name)}"></i>`).join(''));
    const cores = d.cores || 1;
    vwSet('ov-cpu', d.cpu == null ? 'N/A' : esc(vwPct(d.cpu)));
    vwSet('ov-load', esc((d.load ? `load ${d.load[0]} · ${cores} core${cores === 1 ? '' : 's'}` : '') + (vwTemp(d) ? ` · ${vwDeg(vwTemp(d).celsius)}` : '')));
    kpi('ov-cpu', (vwRecent(h.cpu) ?? 0) >= 90 ? 'bad' : '');
    const spark = (id, values) => { const v = values.filter(x => x != null); vwSet(id, v.length >= 2 ? vwSpark(v, { max: 100, min: 0 }) + `<small>last ${Math.max(1, Math.round(v.length * VW_HIST_GAP / 60000))} min</small>` : '<small>trend appears after a minute</small>'); };
    spark('ovCpuSpark', h.cpu);
    if (d.ram) {
        vwSet('ov-ram-val', esc(vwPct(d.ram.pct)));
        vwSet('ov-ram-detail', esc(`${d.ram.used} of ${d.ram.total} GB`));
        kpi('ov-ram-val', vwLevel(d.ram.pct, 75, 90) === 'bad' ? 'bad' : '');
        spark('ovRamSpark', h.ram);
    } else { vwSet('ov-ram-val', 'N/A'); vwSet('ov-ram-detail', 'psutil is not installed'); vwSet('ovRamSpark', ''); }
    const disks = vwDisks(d), worst = disks.slice().sort((a, b) => b.pct - a.pct)[0];
    vwLiveHost = { cpu: d.cpu, memory: d.ram ? d.ram.pct : null, disk: worst ? worst.pct : null, cpu_temp: vwTemp(d) ? vwTemp(d).celsius : null };
    vwPaintFleet();
    if (worst) {
        vwSet('ov-disk-val', esc(vwPct(worst.pct)));
        vwSet('ov-disk-detail', esc(`${worst.path} · ${Math.round((worst.total - worst.used) * 10) / 10} GB free`));
        vwMeter('ov-disk-bar', worst.pct, 75, 90); kpi('ov-disk-val', vwLevel(worst.pct, 75, 90) === 'ok' ? '' : vwLevel(worst.pct, 75, 90));
    } else { vwSet('ov-disk-val', 'N/A'); vwSet('ov-disk-detail', ''); }
    // services: problems first
    const rows = d.services.slice().sort((a, b) => (a.status === 'online') - (b.status === 'online') || String(a.name).localeCompare(b.name));
    vwSet('ov-services', rows.length ? rows.map(s => {
        const on = s.status === 'online';
        return `<div class="vw-row" role="button" tabindex="0" data-svc="${esc(s.name)}" aria-label="Manage ${esc(s.name)} (${on ? 'running' : 'not running'})">
            <span class="vw-dot ${on ? 'ok' : 'bad'}" aria-hidden="true"></span>
            <span class="vw-name">${esc(s.name)}${on ? '' : '<small>not running</small>'}</span>
            <span class="vw-domain">${s.domain ? `<a href="https://${esc(s.domain)}" target="_blank" rel="noopener noreferrer">${esc(s.domain)}</a>` : '—'}</span>
            <span class="vw-tag">${esc(s.runtime || 'python')}</span>
            <span class="vw-port">:${esc(s.port)}</span>
            <span class="vw-go" aria-hidden="true">›</span></div>`;
    }).join('') : '<div class="vw-empty"><b>No services yet</b>Deploy one from the Services page.</div>');
    vwRail(d);                 // the same figures feed the "This server" panel shown on every page
}

document.getElementById('ovIssues')?.addEventListener('click', e => {
    const b = e.target.closest('[data-issue]');
    if (!b) return;
    let actions = [];
    try { actions = JSON.parse(document.getElementById('ovStatus').dataset.issues || '[]'); } catch { actions = []; }
    const a = actions[Number(b.dataset.issue)];
    if (!a) return;
    if (a.svc) { vwOpenService(a.svc); return; }
    if (a.server && a.label === 'Switch') {
        const select = document.getElementById('activeServer');
        if (select && !select.disabled) { select.value = a.server; select.dispatchEvent(new Event('change')); }
        return;
    }
    if (a.tab) {
        document.querySelector(`.nav-link[data-tab="${a.tab}"]`)?.click();
        if (a.server) document.querySelector('[data-settings="servers"]')?.click();
        if (a.pane) vwShowActPane(a.pane);
    }
});
document.getElementById('ovAllServices')?.addEventListener('click', () => document.querySelector('.nav-link[data-tab="manage"]')?.click());
try { if (localStorage.getItem('ats.ovChecksOpen') === '1') document.getElementById('ovChecks').open = true; } catch { /* a convenience only */ }
document.getElementById('ovChecks')?.addEventListener('toggle', e => { try { localStorage.setItem('ats.ovChecksOpen', e.target.open ? '1' : '0'); } catch { /* a convenience only */ } });

document.getElementById('mtGroups')?.addEventListener('click', e => { const b = e.target.closest('[data-svc]'); if (b) vwOpenService(b.dataset.svc); });
document.getElementById('ov-services')?.addEventListener('click', e => {
    if (e.target.closest('a')) return;                              // the domain link opens the site itself
    const row = e.target.closest('[data-svc]');
    if (row) vwOpenService(row.dataset.svc);
});
document.getElementById('ov-services')?.addEventListener('keydown', e => {
    const row = e.target.closest('[data-svc]');
    if (row && (e.key === 'Enter' || e.key === ' ') && e.target === row) { e.preventDefault(); vwOpenService(row.dataset.svc); }
});

function vwMetrics(d) {
    const groups = [];
    const level = (v, warn, bad) => vwLevel(v, warn, bad) || 'info';
    groups.push(['Services', d.services.map(s => [s.status === 'online' ? 'ok' : 'bad', s.name, s.status === 'online' ? 'running' : 'not running', s.domain || '', s.name])]);
    const res = [];
    if (d.cpu != null) res.push([level(d.cpu, 70, 90), 'CPU', vwPct(d.cpu), 'warning from 70%, failing from 90%']);
    if (d.ram) res.push([level(d.ram.pct, 75, 90), 'Memory', `${vwPct(d.ram.pct)} · ${d.ram.used} of ${d.ram.total} GB`, 'warning from 75%, failing from 90%']);
    if (d.load) {
        const per = d.load[0] / (d.cores || 1);
        res.push([per >= 2 ? 'bad' : per >= 1 ? 'warn' : 'ok', 'Load', `${d.load[0]} on ${d.cores || 1} cores`, 'per core: warning from 1, failing from 2']);
    }
    const cpuTemp = vwTemp(d);
    if (cpuTemp) res.push([vwTempLevel(cpuTemp) === 'ok' ? 'ok' : vwTempLevel(cpuTemp), 'CPU temperature',
        vwDeg(cpuTemp.celsius) + (cpuTemp.cores && cpuTemp.cores.length ? ` · cores ${cpuTemp.cores.map(c => Math.round(c)).join(', ')}` : ''),
        `warning from ${vwDeg(vwTempLimit(cpuTemp) - 10)}, failing from ${vwDeg(vwTempLimit(cpuTemp))}${typeof cpuTemp.critical === 'number' ? ` · critical ${vwDeg(cpuTemp.critical)}` : ''}`]);
    if (d.swap && d.swap.total > 0) res.push([level(d.swap.pct, 60, 80), 'Swap', vwPct(d.swap.pct), 'warning from 60%, failing from 80%']);
    groups.push(['Resources', res]);
    groups.push(['Storage', vwMissing(d).map(m => ['bad', m.path, 'not mounted', `${m.source || m.fstype} in /etc/fstab`])
        .concat(vwDisks(d).map(x => [level(x.pct, 75, 90), x.path, `${vwPct(x.pct)} · ${Math.round((x.total - x.used) * 10) / 10} GB free`, 'warning from 75%, failing from 90%']))
        .concat(d.smart === null ? [['warn', 'Disk health', 'not watched', 'install smartmontools']] : vwSmart(d).map(x => {
            const problems = Array.isArray(x.problems) ? x.problems : [];
            const facts = [x.temperature != null ? `${x.temperature} °C` : '', x.power_on_hours != null ? `${vwNum(x.power_on_hours)} h on` : ''].filter(Boolean).join(' · ');
            const state = x.available === false ? (x.reason || 'no SMART data') : problems.length ? problems.map(p => p.text).join('; ') : 'healthy';
            return [problems.some(p => p.level === 'bad') ? 'bad' : problems.length ? 'warn' : 'ok', `Health ${x.device}`, `${state}${facts ? ' · ' + facts : ''}`, `${x.model || ''} · SMART`];
        }))]);
    groups.push(['Network', [[d.internet ? 'ok' : 'bad', 'Internet', d.internet ? 'reachable' : 'unreachable', 'ping 1.1.1.1'],
        [d.dns ? 'ok' : 'bad', 'DNS', d.dns ? 'resolving' : 'failing', 'ping github.com'],
        [d.cloudflare ? 'ok' : 'warn', 'Cloudflare tunnel', d.cloudflare ? 'running' : 'not running', 'cloudflared service']]]);
    const dbRows = [[d.db_integrity ? 'ok' : d.db_exists ? 'bad' : 'warn', 'ATS database', d.db_exists ? (d.db_integrity ? 'integrity ok' : d.db_status || 'check failed') : 'not found', d.db_path || '']];
    Object.entries(d.db_stats || {}).forEach(([t, c]) => dbRows.push(['info', t.replace(/_/g, ' '), vwNum(c) + ' rows', '']));
    groups.push(['Database', dbRows]);

    const all = groups.flatMap(([, rows]) => rows).filter(r => r[0] !== 'info');
    const n = { ok: all.filter(r => r[0] === 'ok').length, warn: all.filter(r => r[0] === 'warn').length, bad: all.filter(r => r[0] === 'bad').length };
    vwSet('ovChecksSum', esc(n.bad || n.warn ? [n.bad ? n.bad + ' failing' : '', n.warn ? n.warn + ' warning' + (n.warn === 1 ? '' : 's') : '', n.ok + ' passing'].filter(Boolean).join(' · ') : `all ${all.length} passing`));
    const sumEl = document.getElementById('ovChecksSum');
    if (sumEl) sumEl.className = 'vw-muted ' + (n.bad ? 'bad' : n.warn ? 'warn' : 'ok');
    const word = { ok: 'PASS', warn: 'WARN', bad: 'FAIL', info: 'INFO' };
    vwSet('mtGroups', groups.filter(([, rows]) => rows.length).map(([name, rows]) => {
        const bad = rows.filter(r => r[0] === 'bad').length, warn = rows.filter(r => r[0] === 'warn').length;
        return `<section class="vw-panel"><div class="vw-group-h"><h2 class="vw-h">${esc(name)}</h2>
            <span class="vw-muted">${bad ? bad + ' failing' : warn ? warn + ' warning' + (warn === 1 ? '' : 's') : 'all good'}</span></div>
            ${rows.map(([st, label, detail, why, svc]) => `<div class="vw-check"><span class="vw-badge ${st === 'info' ? '' : st}">${word[st]}</span>
                <span class="vw-check-l" title="${esc(label)}">${svc ? `<button type="button" class="vw-namebtn vw-inline" data-svc="${esc(svc)}">${esc(label)}</button>` : esc(label)}${why && st !== 'ok' && st !== 'info' ? `<small>${esc(why)}</small>` : ''}</span>
                <span class="vw-check-d">${esc(detail)}</span></div>`).join('')}</section>`;
    }).join(''));
}

// ═══════════════════════════════════════════════════════════
//   LOGS
// ═══════════════════════════════════════════════════════════
const vwLog = { type: 'ats', lines: [], level: 'all', filter: '', paused: false, follow: true, sig: '', seq: 0, inflight: null };
const VW_LOG_LINE = /^(\d{4}-\d{2}-\d{2}[ T](\d{2}:\d{2}:\d{2}))(?:[,.]\d+)?\s*[|-]\s*(?:[A-Za-z][\w.]*\s*[|-]\s*)?(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\s*[|-]\s?(.*)$/;

function vwParseLog(line, type, zonedStamp) {
    if (type === 'metrics') return { raw: true, level: line.startsWith('#') ? 'comment' : 'info', text: line };
    const m = VW_LOG_LINE.exec(line);
    if (m) {
        const lvl = m[3] === 'ERROR' || m[3] === 'CRITICAL' ? 'error' : m[3].startsWith('WARN') ? 'warn' : 'info';
        // The server writes its own local time; with the zoned time it also sends, show the reader's local time instead.
        const at = zonedStamp ? new Date(zonedStamp) : null, ok = at && !isNaN(at);
        return { stamp: ok ? at.toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }) + ' (server: ' + m[1] + ')' : m[1],
                 time: ok ? at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : m[2],
                 label: m[3] === 'WARNING' ? 'WARN' : m[3], level: lvl, text: m[4] };
    }
    const lvl = /\b(error|failed|traceback|exception|critical)\b/i.test(line) ? 'error' : /\bwarn(ing)?\b/i.test(line) ? 'warn' : 'info';
    return { raw: true, level: lvl, text: line };
}

async function fetchLogs(force = false) {
    if (vwLog.paused && !force && vwLog.lines.length) return;
    // The ATS log and the security log share one viewer. A request already on its way for this log is enough, and a reply
    // is drawn only if it is the newest request and still for the log on screen: a late ATS log reply arriving after the user
    // switched to the security log (or the other way round) used to replace what was shown.
    const type = vwLog.type;
    if (vwLog.inflight === type) return;
    const mine = ++vwLog.seq;
    vwLog.inflight = type;
    let d;
    try { d = await api('/api/logs?type=' + encodeURIComponent(type) + '&n=400'); }
    finally { if (vwLog.seq === mine) vwLog.inflight = null; }
    if (mine !== vwLog.seq || type !== vwLog.type) return;
    if (!d) { tabFailure('activity', true); return; }
    tabFailure('activity', false);
    const stamps = Array.isArray(d.stamps) ? d.stamps : [];          // an older Global sends none: its own clock is shown then
    vwLog.lines = (Array.isArray(d.lines) ? d.lines : []).map((l, i) => vwParseLog(String(l), type, stamps[i]));
    renderLogs();
    stamp();
}

function vwVisibleLogs() {
    const needle = vwLog.filter;
    return vwLog.lines.filter(l => (vwLog.level === 'all' || l.level === vwLog.level) && (!needle || (l.stamp + ' ' + l.label + ' ' + l.text).toLowerCase().includes(needle)));
}

function renderLogs() {
    const viewer = document.getElementById('logViewer');
    if (!viewer) return;
    const counts = { error: vwLog.lines.filter(l => l.level === 'error').length, warn: vwLog.lines.filter(l => l.level === 'warn').length };
    if (vwLog.type === 'metrics') document.getElementById('logLevels').innerHTML = '';
    else vwChips('logLevels', [['all', 'All', vwLog.lines.length], ['error', 'Errors', counts.error, 'bad'], ['warn', 'Warnings', counts.warn, 'warn']],
        vwLog.level, key => { vwLog.level = key; renderLogs(); });
    const shown = vwVisibleLogs();
    const file = { ats: 'ats.log', security: 'security.log', metrics: 'metrics.prom' }[vwLog.type];
    document.getElementById('logLineCount').textContent = (shown.length === vwLog.lines.length ? `${vwNum(shown.length)} lines` : `${vwNum(shown.length)} of ${vwNum(vwLog.lines.length)} lines`)
        + ` · newest 400 of ${file}` + (vwLog.paused ? ' · paused' : '');
    const html = shown.length ? shown.map(l => l.raw
        ? `<div class="vw-ll raw ${l.level}"><span class="vw-ll-m">${vwHighlight(l.text, vwLog.filter)}</span></div>`
        : `<div class="vw-ll ${l.level}"><span class="vw-ll-t" title="${esc(l.stamp)}">${esc(l.time)}</span><span class="vw-ll-l">${esc(l.label)}</span><span class="vw-ll-m">${vwHighlight(l.text, vwLog.filter)}</span></div>`).join('')
        : `<div class="vw-empty"><b>${vwLog.lines.length ? 'No lines match' : 'Nothing logged yet'}</b>${vwLog.lines.length ? 'Change the filter or the level.' : file + ' is empty or missing on this server.'}</div>`;
    if (html === vwLog.sig) return;
    const atEnd = viewer.scrollHeight - viewer.clientHeight <= viewer.scrollTop + 60;
    vwLog.sig = html;
    viewer.innerHTML = html;
    if (vwLog.follow && (atEnd || !viewer.dataset.seen)) viewer.scrollTop = viewer.scrollHeight;
    viewer.dataset.seen = '1';
}

function vwSetLogType(type) {
    document.querySelectorAll('#logFiles [data-logtype]').forEach(b => { const on = b.dataset.logtype === type; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); });
    document.getElementById('logFiles').hidden = type === 'security';
    if (vwLog.type === type && vwLog.lines.length) return;
    vwLog.type = type; vwLog.level = 'all'; vwLog.sig = ''; vwLog.lines = []; vwLog.inflight = null; vwLog.seq++;
    delete document.getElementById('logViewer').dataset.seen;
    if (typeof activeTab !== 'undefined' && activeTab === 'activity') fetchLogs(true);
}
document.querySelectorAll('#logFiles [data-logtype]').forEach(btn => btn.addEventListener('click', () => vwSetLogType(btn.dataset.logtype)));
document.getElementById('logFilter')?.addEventListener('input', e => { vwLog.filter = e.target.value.trim().toLowerCase(); renderLogs(); });
document.getElementById('logAutoScroll')?.addEventListener('change', e => { vwLog.follow = e.target.checked; if (vwLog.follow) { const v = document.getElementById('logViewer'); v.scrollTop = v.scrollHeight; } });
document.getElementById('logWrap')?.addEventListener('change', e => document.getElementById('logViewer').classList.toggle('nowrap', !e.target.checked));
document.getElementById('logPause')?.addEventListener('click', e => {
    vwLog.paused = !vwLog.paused;
    e.currentTarget.setAttribute('aria-pressed', String(vwLog.paused));
    e.currentTarget.textContent = vwLog.paused ? 'Resume' : 'Pause';
    if (vwLog.paused) renderLogs(); else fetchLogs(true);
});
function vwLogText() { return vwVisibleLogs().map(l => l.raw ? l.text : `${l.stamp} ${l.label} ${l.text}`).join('\n'); }
document.getElementById('logCopy')?.addEventListener('click', async e => {
    const button = e.currentTarget;
    try { await navigator.clipboard.writeText(vwLogText()); button.textContent = 'Copied'; }
    catch { button.textContent = 'Copy failed'; }
    setTimeout(() => { button.textContent = 'Copy'; }, 1500);
});
document.getElementById('logDownload')?.addEventListener('click', () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([vwLogText() + '\n'], { type: 'text/plain' }));
    link.download = `${(window.atsTarget && window.atsTarget.name) || 'server'}-${vwLog.type}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.log`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

// ═══════════════════════════════════════════════════════════
//   AUDIT
// ═══════════════════════════════════════════════════════════
const vwAudit = { entries: [], kind: 'all', filter: '' };
const VW_ACTIONS = {
    DEPLOY_START: 'Deploy started', DEPLOY_SUCCESS: 'Deployed', DEPLOY_FAILED: 'Deploy failed', REDEPLOY: 'Redeployed',
    UPDATE: 'Updated', UPDATE_STARTED: 'Update started', UPDATE_FAILED: 'Update failed', WEBHOOK_UPDATE: 'Webhook update',
    ROLLBACK: 'Rolled back', ROLLBACK_FAILED: 'Rollback failed', RESTART: 'Restarted', START: 'Started', STOP: 'Stopped',
    CONFIG_UPDATE: 'Configuration changed', CONFIG_PORT: 'Port changed', CONFIG_DOMAIN: 'Domain changed', SETTINGS_UPDATE: 'Settings changed',
    SERVICE_DELETE: 'Service deleted', BACKUP_CREATED: 'Backup created', BACKUP_UPLOAD: 'Backup uploaded', BACKUP_DELETE: 'Backup deleted',
    BACKUP_VERIFIED: 'Backup verified', RESTORE_SUCCESS: 'Backup restored', RESTORE_FAILED: 'Restore failed', CLOUDFLARE_SYNC: 'Tunnel routes synced',
    CLOUDFLARE_RESTART: 'Tunnel restarted', CLOUDFLARE_CONFIG_EDIT: 'Tunnel config edited', LOGS_CLEAR: 'Logs cleared', LOG: 'Log entry'
};
const VW_KINDS = [['all', 'All'], ['fail', 'Failures', 'bad'], ['deploy', 'Deploys'], ['update', 'Updates'], ['backup', 'Backups'], ['config', 'Config'], ['delete', 'Deletes']];

function vwAuditKind(action) {
    const a = String(action || '').toUpperCase();
    return {
        fail: /FAIL|ERROR|REJECT/.test(a),
        deploy: /DEPLOY/.test(a), update: /UPDATE(?!_CONFIG)|WEBHOOK|ROLLBACK|RESTART|^START|^STOP/.test(a) && !/^CONFIG|SETTINGS/.test(a),
        backup: /BACKUP|RESTORE/.test(a), config: /CONFIG|SETTINGS|CLOUDFLARE|LOGS_CLEAR|DEPENDENCY|OPERATIONS/.test(a), delete: /DELETE|REMOVE/.test(a)
    };
}
function vwActionLabel(action) {
    const a = String(action || 'event');
    return VW_ACTIONS[a] || a.toLowerCase().replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
}
function vwAuditDetail(e) {
    const meta = e.metadata && typeof e.metadata === 'object' ? e.metadata : null;
    if (meta) {
        const parts = Object.entries(meta).slice(0, 3).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(', ') : v && typeof v === 'object' ? JSON.stringify(v) : v}`);
        if (parts.length) return parts.join(' · ').slice(0, 200);
    }
    return e.details && e.details !== 'Plain entry' ? String(e.details) : '';
}

async function fetchAudit() {
    const d = await api('/api/audit?n=500');
    if (!d || !Array.isArray(d.entries)) {
        if (d) lastApiError = { status: 200, message: 'The server sent an unexpected answer.' };
        tabFailure('activity', true); return;
    }
    tabFailure('activity', false);
    vwAudit.entries = d.entries.filter(e => e && typeof e === 'object').map(e => ({ ...e, kinds: vwAuditKind(e.action) }));
    renderAudit();
    stamp();
}

function renderAudit() {
    const list = document.getElementById('auditList');
    if (!list) return;
    const all = vwAudit.entries;
    vwChips('auditKinds', VW_KINDS.map(([k, label, tone]) => [k, label, k === 'all' ? all.length : all.filter(e => e.kinds[k]).length, tone]),
        vwAudit.kind, key => { vwAudit.kind = key; renderAudit(); });
    const needle = vwAudit.filter;
    const shown = all.filter(e => (vwAudit.kind === 'all' || e.kinds[vwAudit.kind]) &&
        (!needle || [e.action, vwActionLabel(e.action), e.target, e.user, vwAuditDetail(e)].join(' ').toLowerCase().includes(needle)));
    document.getElementById('auditCount').textContent = shown.length === all.length ? `${vwNum(all.length)} entries` : `${vwNum(shown.length)} of ${vwNum(all.length)} entries`;
    if (!shown.length) {
        list.innerHTML = `<div class="vw-events"><div class="vw-empty"><b>${all.length ? 'Nothing matches' : 'No audit records yet'}</b>${all.length ? 'Change the search or the filter.' : 'Deploys, updates, backups and configuration changes appear here.'}</div></div>`;
        return;
    }
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const dayName = d => {
        if (!d) return 'Undated';
        const day = new Date(d); day.setHours(0, 0, 0, 0);
        const diff = Math.round((today - day) / 86400000);
        return diff === 0 ? 'Today' : diff === 1 ? 'Yesterday' : d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: day.getFullYear() === today.getFullYear() ? undefined : 'numeric' });
    };
    const groups = [];
    shown.slice(0, 300).forEach(e => {
        const when = vwDate(e.timestamp), name = dayName(when);
        if (!groups.length || groups[groups.length - 1][0] !== name) groups.push([name, []]);
        groups[groups.length - 1][1].push([e, when]);
    });
    list.innerHTML = groups.map(([name, items]) => `<div class="vw-day">${esc(name)}</div><div class="vw-events">${items.map(([e, when]) => {
        const tone = e.kinds.fail ? 'bad' : e.kinds.delete ? 'warn' : /SUCCESS|^UPDATE$|^DEPLOYED|RESTORE_SUCCESS|VERIFIED|CREATED/.test(String(e.action)) ? 'ok' : '';
        const detail = vwAuditDetail(e);
        return `<div class="vw-ev"><span class="vw-ev-t" title="${esc(e.timestamp || '')}">${when ? esc(when.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })) : '—'}</span>
            <span class="vw-dot ${tone}" aria-hidden="true"></span><span class="vw-ev-a ${tone === 'bad' ? 'bad' : ''}" title="${esc(e.action)}">${vwHighlight(vwActionLabel(e.action), needle)}</span>
            <span class="vw-ev-s">${vwKnownServices.has(e.target) ? `<button type="button" class="vw-namebtn vw-inline vw-mono" data-svc="${esc(e.target)}" title="Open ${esc(e.target)}">${vwHighlight(e.target, needle)}</button>` : vwHighlight(e.target || 'system', needle)}${e.user ? ` <span class="vw-muted">· ${vwHighlight(e.user, needle)}</span>` : ''}</span>
            <span class="vw-ev-d" title="${esc(detail)}">${vwHighlight(detail, needle)}</span></div>`;
    }).join('')}</div>`).join('') + (shown.length > 300 ? `<p class="vw-muted" style="margin-top:.75rem">Showing the newest 300. Search to find older entries.</p>` : '');
}
document.getElementById('auditFilter')?.addEventListener('input', e => { vwAudit.filter = e.target.value.trim().toLowerCase(); renderAudit(); });
document.getElementById('auditList')?.addEventListener('click', e => { const b = e.target.closest('[data-svc]'); if (b) vwOpenService(b.dataset.svc); });

// ═══════════════════════════════════════════════════════════
//   DATABASE
// ═══════════════════════════════════════════════════════════
const vwDb = { table: 'services', filter: '', data: null };

function vwCell(column, value) {
    const c = column.toLowerCase();
    if (value == null || value === '') return ['—', 'nil', ''];
    if (value === '********') return ['set (hidden)', 'secret', ''];
    if (/(^|_)(timestamp|at|time|check)$|_at$|^created|^updated/.test(c) && vwDate(value)) return [vwStamp(value), '', String(value)];
    if (c === 'size_bytes') return [vwBytes(value), 'num', vwNum(value) + ' bytes'];
    if (c === 'duration_seconds') return [(Math.round(value * 10) / 10) + ' s', 'num', ''];
    if (c === 'cpu_percent' || c === 'cpu_quota') return [vwPct(value), 'num', ''];
    if (c === 'memory_mb' || c === 'max_memory_mb') return [vwNum(Math.round(value)) + ' MB', 'num', ''];
    if (c === 'status' || c === 'result') {
        const tone = /^(success|active|updated|ok)$/i.test(value) ? 'ok' : /fail|error/i.test(value) ? 'bad' : '';
        return [`<span class="mg-flag ${tone}">${esc(value)}</span>`, 'html', ''];
    }
    if (typeof value === 'number') return [/(^|_)(id|port|pid)$/.test(c) ? String(value) : vwNum(value), 'num', ''];
    return [String(value), '', String(value)];
}

async function fetchDatabase() {
    const d = await api('/api/database?table=' + encodeURIComponent(vwDb.table));
    if (!d || !Array.isArray(d.rows) || !Array.isArray(d.columns)) {
        if (d) lastApiError = { status: 200, message: 'The server sent an unexpected answer.' };
        tabFailure('activity', true); return;
    }
    tabFailure('activity', false);
    vwDb.data = d;
    Object.entries(d.counts || {}).forEach(([t, n]) => { const b = document.querySelector(`#dbTabs [data-count="${t}"]`); if (b) b.textContent = vwNum(n); });
    renderDatabase();
    stamp();
}

function renderDatabase() {
    const d = vwDb.data, head = document.getElementById('dbTableHead'), body = document.getElementById('dbTableBody');
    if (!d || !head || !body) return;
    const needle = vwDb.filter;
    const rows = needle ? d.rows.filter(r => d.columns.some(c => String(r[c] ?? '').toLowerCase().includes(needle))) : d.rows;
    const total = d.total ?? d.rows.length;
    document.getElementById('dbTableInfo').textContent = !d.rows.length ? 'This table is empty.'
        : (needle ? `${vwNum(rows.length)} matching rows of the newest ${vwNum(d.rows.length)}` : total > d.rows.length ? `Newest ${vwNum(d.rows.length)} of ${vwNum(total)} rows` : `${vwNum(total)} row${total === 1 ? '' : 's'}`)
        + ' · read-only · secrets and repository credentials are hidden';
    const headHtml = '<tr>' + d.columns.map(c => `<th scope="col">${esc(c.replace(/_/g, ' '))}</th>`).join('') + '</tr>';
    if (head.innerHTML !== headHtml) head.innerHTML = headHtml;
    body.innerHTML = rows.length ? rows.map(r => '<tr>' + d.columns.map(c => {
        const [text, cls, title] = vwCell(c, r[c]);
        return `<td class="${cls === 'html' ? '' : cls}"${title ? ` title="${esc(title)}"` : ''}>${cls === 'html' ? text : vwHighlight(text, needle)}</td>`;
    }).join('') + '</tr>').join('')
        : `<tr><td colspan="${Math.max(1, d.columns.length)}" class="nil">${d.rows.length ? 'No rows match the filter.' : 'No rows yet.'}</td></tr>`;
}

document.querySelectorAll('[data-dbtable]').forEach(btn => btn.addEventListener('click', () => {
    vwDb.table = btn.dataset.dbtable; vwDb.data = null;
    document.querySelectorAll('#dbTabs [data-dbtable]').forEach(b => { const on = b.dataset.dbtable === vwDb.table; b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on)); });
    fetchDatabase();
}));
document.getElementById('dbFilter')?.addEventListener('input', e => { vwDb.filter = e.target.value.trim().toLowerCase(); renderDatabase(); });

// ═══════════════════════════════════════════════════════════
//   SPARKLINES (service panel trends)
// ═══════════════════════════════════════════════════════════
function vwSpark(values, { max = null, min = 0 } = {}) {
    const v = values.map(Number).filter(x => !isNaN(x));
    if (v.length < 2) return '';
    const hi = max != null ? max : Math.max(...v), lo = min != null ? min : Math.min(...v), span = hi - lo || 1;
    const pts = v.map((x, i) => [(i / (v.length - 1)) * 100, 30 - ((x - lo) / span) * 28]);
    const line = pts.map(p => p[0].toFixed(2) + ',' + p[1].toFixed(2)).join(' ');
    return `<svg viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true"><polygon class="area" points="0,32 ${line} 100,32"/><polyline class="line" points="${line}"/></svg>`;
}

// ═══════════════════════════════════════════════════════════
//   ACTIVITY (audit trail · alerts · ATS log · security log · raw tables)
// ═══════════════════════════════════════════════════════════
const vwAct = { pane: 'audit', at: {} };
const VW_SLOW = 30000;          // the audit trail, alerts and tables change slowly: refresh them every 30 s, logs every 5 s

function vwShowActPane(pane) {
    vwAct.pane = pane;
    try { sessionStorage.setItem('ats.activityPane', pane); } catch (_) { /* a convenience only */ }
    document.querySelectorAll('#actTabs [data-act-pane]').forEach(b => { const on = b.dataset.actPane === pane; b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    const panel = { audit: 'act-audit', alerts: 'act-alerts', atslog: 'act-logs', seclog: 'act-logs', tables: 'act-tables' }[pane];
    document.querySelectorAll('#tab-activity > .vw-pane').forEach(p => { p.hidden = p.id !== panel; });
    if (pane === 'atslog') vwSetLogType(vwLog.type === 'metrics' ? 'metrics' : 'ats');
    if (pane === 'seclog') vwSetLogType('security');
    if (typeof activeTab !== 'undefined' && activeTab === 'activity') refreshActivity(true);      // a log already being fetched is not fetched twice
}

function refreshActivity(force = false) {
    const pane = vwAct.pane, due = force || Date.now() - (vwAct.at[pane] || 0) >= VW_SLOW;
    if (pane === 'atslog' || pane === 'seclog') { fetchLogs(force); return; }
    if (!due) return;
    vwAct.at[pane] = Date.now();
    if (pane === 'audit') fetchAudit();
    if (pane === 'tables') fetchDatabase();
    if (pane === 'alerts') {
        const box = document.getElementById('actAlerts');
        if (window.mgLoadAlerts) window.mgLoadAlerts(box).then(d => { if (d) { tabFailure('activity', false); stamp(); } });
    }
}

document.getElementById('actTabs')?.addEventListener('click', e => { const b = e.target.closest('[data-act-pane]'); if (b) vwShowActPane(b.dataset.actPane); });
document.getElementById('actTabs')?.addEventListener('keydown', e => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    const tabs = [...document.querySelectorAll('#actTabs [data-act-pane]')], i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    e.preventDefault();
    const next = e.key === 'Home' ? tabs[0] : e.key === 'End' ? tabs[tabs.length - 1] : tabs[(i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
    next.focus(); vwShowActPane(next.dataset.actPane);
});
try {
    const saved = sessionStorage.getItem('ats.activityPane');
    if (saved && saved !== 'audit' && document.querySelector(`#actTabs [data-act-pane="${saved}"]`)) {
        vwAct.pane = saved;
        document.addEventListener('DOMContentLoaded', () => { if (vwAct.pane === saved) vwShowActPane(saved); }, { once: true });
    }
} catch (_) { /* a convenience only */ }
window.vwShowActPane = vwShowActPane;

// ═══════════════════════════════════════════════════════════
//   "THIS SERVER" PANEL (every page; Overview feeds it its own data)
// ═══════════════════════════════════════════════════════════
const vwRailState = { at: 0, busy: false };
async function refreshRail(force = false) {
    if (vwRailState.busy || (!force && Date.now() - vwRailState.at < 15000)) return;
    vwRailState.busy = true;
    try {
        let r = await fetch('/api/host');
        if (!r.ok && r.status !== 401) r = await fetch('/api/overview');      // an older Monitor on a Global has no /api/host (refused as 400/404/502)
        if (r.ok) vwRail(await r.json());
    } catch { /* the page's own error banner covers an unreachable server */ }
    finally { vwRailState.busy = false; }
}

function vwRail(d) {
    if (!d || typeof d !== 'object') return;
    vwRailState.at = Date.now();
    const name = (document.querySelector('#activeServer option:checked')?.textContent || '').replace(/ · (Local|Global)$/, '');
    const mono = v => `<span class="num">${esc(v)}</span>`;
    const disks = vwDisks(d), worst = disks.slice().sort((a, b) => b.pct - a.pct)[0];
    const per = d.load ? d.load[0] / (d.cores || 1) : null;
    vwSet('railName', esc(name));
    const facts = [
        ['Uptime', mono(d.uptime || 'N/A')],
        ['Load', d.load ? mono(d.load.join(' · ')) + `<small>${esc(per.toFixed(2))} per core · ${esc(d.cores || 1)} cores</small>` : mono('N/A')],
        ['CPU', d.cpu == null ? mono('N/A') : mono(vwPct(d.cpu))],
        ...(vwTemp(d) ? [['CPU temp', `<span class="num ${vwTempLevel(vwTemp(d)) === 'ok' ? '' : 'vw-srv-' + (vwTempLevel(vwTemp(d)) === 'bad' ? 'bad' : 'warn')}">${esc(vwDeg(vwTemp(d).celsius))}</span><small>limit ${esc(vwDeg(vwTempLimit(vwTemp(d))))}</small>`]] : []),
        ['Memory', d.ram ? mono(vwPct(d.ram.pct)) + `<small>${esc(d.ram.used)} of ${esc(d.ram.total)} GB</small>` : mono('N/A')],
        ['Swap', !d.swap ? mono('N/A') : d.swap.total > 0 ? mono(vwPct(d.swap.pct)) + `<small>of ${esc(vwNum(d.swap.total))} MB</small>` : '<span class="vw-muted">none</span>'],
    ];
    vwSet('railFacts', facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join(''));
    const gone = vwMissing(d).map(m => `<div class="vw-disk"><div class="vw-disk-top"><span title="${esc(m.path)}">${esc(m.path)}</span><span class="vw-srv-bad">not mounted</span></div>
        <small>${esc(m.source || m.fstype)}</small></div>`).join('');
    vwSet('railDisks', gone + (disks.length ? disks.map(x => {
        const lvl = vwLevel(x.pct, 75, 90);
        return `<div class="vw-disk"><div class="vw-disk-top"><span title="${esc(x.path)}">${esc(x.path)}</span><span class="num">${esc(vwPct(x.pct))}</span></div>
            <span class="vw-meter"><i class="${lvl === 'ok' ? '' : lvl}" style="width:${Math.min(100, x.pct)}%"></i></span>
            <small><span class="num">${esc(x.used)}</span> of <span class="num">${esc(x.total)}</span> GB</small></div>`;
    }).join('') : gone ? '' : '<span class="vw-muted">Not available.</span>'));
    const net = (ok, label, soft) => `<li class="${ok ? 'ok' : soft ? 'warn' : 'bad'}" title="${esc(label)}: ${ok ? 'working' : 'failing'}"><span class="vw-dot ${ok ? 'ok' : soft ? 'warn' : 'bad'}" aria-hidden="true"></span>${esc(label)}</li>`;
    vwSet('railNet', net(d.internet, 'Internet') + net(d.dns, 'DNS') + net(d.cloudflare, 'Tunnel', true));
    // the one-line summary of the collapsed bar (narrow screens)
    const bad = d.internet === false || d.dns === false || (worst && worst.pct >= 90) || (d.ram && d.ram.pct >= 90);
    vwSet('railSum', `<span class="vw-dot ${bad ? 'bad' : 'ok'}" aria-hidden="true"></span><b>${esc(name || 'This server')}</b>
        <span>up ${mono(d.uptime || '?')}</span><span>load ${mono(d.load ? d.load[0] : '?')}</span><span>CPU ${mono(d.cpu == null ? '?' : vwPct(d.cpu))}</span>
        <span>mem ${mono(d.ram ? vwPct(d.ram.pct) : '?')}</span>${worst ? `<span>disk ${mono(vwPct(worst.pct))}</span>` : ''}`);
}

document.getElementById('railToggle')?.addEventListener('click', e => {
    const open = e.currentTarget.getAttribute('aria-expanded') !== 'true';
    e.currentTarget.setAttribute('aria-expanded', String(open));
    document.getElementById('serverRail').classList.toggle('open', open);
});
