'use strict';
// Activity → Full log: everything done through this Monitor, and everything ATS did on the server being viewed, with search, filters,
// export and clean-up. Limited accounts see their own actions in the first and their services in the second.
(() => {
    const $ = id => document.getElementById(id);
    if (!$('act-full')) return;
    const admin = !window.ATS_ME || window.ATS_ME.admin;
    const S = { source: 'monitor', entries: [], more: false, next: null, asked: 0, busy: 0, at: 0, settings: null, total: null, error: '' };
    const KINDS = { person: 'People', key: 'Keys and apps', ai: 'AI sessions', webhook: 'Git pushes', schedule: 'Schedule', terminal: 'Command line', system: 'System' };
    const OUTCOMES = { ok: 'Done', failed: 'Failed', denied: 'Refused', waiting: 'Waiting for approval', running: 'Running', event: 'Noted' };
    const TONES = { ok: 'ok', failed: 'bad', denied: 'warn', waiting: 'warn' };
    const words = text => { const t = String(text || '').replace(/[._]+/g, ' ').trim(); return (t.charAt(0).toUpperCase() + (t === t.toUpperCase() ? t.slice(1).toLowerCase() : t.slice(1))).replace(/\b(api|mcp|ats|ai)\b/gi, x => x.toUpperCase()); };
    const took = ms => ms == null ? '' : ms < 1000 ? ms + ' ms' : ms < 60000 ? (ms / 1000).toFixed(1) + ' s' : Math.floor(ms / 60000) + ' min ' + Math.round(ms % 60000 / 1000) + ' s';

    function query(limit, before) {
        const q = new URLSearchParams({ limit });
        if ($('flSearch').value.trim()) q.set('search', $('flSearch').value.trim());
        if ($('flWho').value) q.set('actor_kind', $('flWho').value);
        if ($('flState').value) q.set(S.source === 'monitor' ? 'outcome' : 'state', $('flState').value);
        const days = Number($('flSince').value);
        if (days) q.set('since', Math.floor(Date.now() / 1000 - days * 86400));
        if (before) q.set('before', before);
        return (S.source === 'monitor' ? '/api/log?' : '/api/manage/log?') + q;
    }
    async function ask(url) {
        const r = await fetch(url, { credentials: 'same-origin' });
        if (r.status === 401) { window.atsToLogin(); throw new Error('Sign in again.'); }
        const d = await r.json().catch(() => null);
        if (r.ok && d?.ok && Array.isArray(d.data?.entries)) return d.data;
        // An ATS from before it kept this log does not know the question.
        throw new Error(S.source === 'server' && (r.status === 404 || r.status === 422 || /unsupported|unknown|not found/i.test(d?.error || '')) ? 'ATS on this server does not keep this log yet. Update ATS there (Settings → Servers), and it starts from then on.' : d?.error || 'The log could not be read.');
    }
    // One shape for both logs.
    const row = e => S.source === 'monitor'
        ? { id: e.id, at: e.at, what: words(e.action), raw: e.action, on: e.target, where: e.server, who: e.actor || (e.actor_kind ? '' : e.device ? 'Administrator' : ''), kind: e.actor_kind || 'person', via: e.via, state: e.outcome, ms: e.ms, error: e.error,
            more: [['Details', e.detail], ['From', [e.device, e.ip].filter(Boolean).join(' · ')], ['Answer', e.status && 'HTTP ' + e.status], ['Job', e.job_id]], steps: [] }
        : { id: e.id, at: e.at, what: words(e.op), raw: e.op, on: e.target === 'SYSTEM' ? '' : e.target, where: '', who: e.actor, kind: e.actor_kind, via: e.via, state: e.state, ms: e.ms, error: e.error,
            more: [['Details', Object.entries(e.detail || {}).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(', ') : v}`).join(' · ')], ['Repeated', e.repeats ? `${e.repeats} more times` : '']], steps: e.steps || [] };

    async function load(more = false) {
        // The newest question wins: an answer that arrives after the source or a filter changed belongs to a list that is gone.
        const mine = S.busy = ++S.asked; $('act-full').setAttribute('aria-busy', 'true'); $('flMore').disabled = true;
        try {
            const d = await ask(query(100, more ? S.next : null));
            if (mine !== S.asked) return;
            const got = d.entries.map(row);
            S.entries = more ? S.entries.concat(got) : got;
            Object.assign(S, { more: !!d.more, next: d.next ?? d.entries[d.entries.length - 1]?.id, settings: d.settings, total: d.total, oldest: d.oldest, error: '', at: Date.now() });
            if (!$('act-full').hidden) { window.tabFailure?.('activity', false); window.stamp?.(); }       // another list's failure is not this one's to clear
        } catch (error) { if (mine !== S.asked) return; S.error = error.message; if (!more) S.entries = []; }
        S.busy = 0; $('act-full').removeAttribute('aria-busy'); $('flMore').disabled = false;
        render();
    }

    function render() {
        const list = $('flList');
        $('flCount').textContent = S.error ? '' : `${S.entries.length}${S.more ? '+' : ''} shown${S.total != null ? ` of ${S.total.toLocaleString()} kept` : ''}`;
        $('flMore').hidden = !S.more;
        $('flKeep').textContent = S.settings ? `Kept for ${S.settings.keep_days} days` : '';
        if (S.error) { list.innerHTML = `<div class="vw-events"><div class="vw-empty"><b>Nothing to show</b>${esc(S.error)}</div></div>`; return; }
        if (!S.entries.length) { list.innerHTML = `<div class="vw-events"><div class="vw-empty"><b>Nothing here</b>${$('flSearch').value.trim() || $('flWho').value || $('flState').value || Number($('flSince').value) ? 'Change the search or the filters.' : 'What happens from now on appears here.'}</div></div>`; return; }
        let day = '';
        list.innerHTML = folded(S.entries).map(group => {
            const e = group[0], at = new Date(e.at * 1000), name = atsWhen.day(at), head = name === day ? '' : `${day ? '</div>' : ''}<div class="vw-day">${esc(name)}</div><div class="vw-events">`;
            day = name;
            const what = [...new Set(group.map(x => x.what))].reverse(), about = e.error || e.more[0][1] || e.via || '';
            return `${head}<details class="fl-ev"><summary class="vw-ev"><span class="vw-ev-t" title="${esc(atsWhen.full(at))}">${esc(atsWhen.time(at))}</span><span class="vw-dot ${TONES[e.state] || ''}" aria-hidden="true"></span>
                <span class="vw-ev-a ${e.state === 'failed' ? 'bad' : ''}">${esc(what.map((w, i) => i ? w.charAt(0).toLowerCase() + w.slice(1) : w).join(', '))}${group.length > 1 ? ` <span class="vw-muted">· ${group.length} entries</span>` : ''}${e.state && !['ok', 'event'].includes(e.state) ? ` <span class="vw-muted">· ${esc((OUTCOMES[e.state] || e.state).toLowerCase())}</span>` : ''}</span>
                <span class="vw-ev-s">${esc([e.on, e.where].filter(Boolean).join(' · '))}</span><span class="vw-ev-m">${esc(about)}</span><span class="vw-ev-d">${esc([e.who, group.length === 1 ? took(e.ms) : ''].filter(Boolean).join(' · '))}</span></summary>
                ${group.map(x => facts(x, group.length > 1)).join('')}</details>`;
        }).join('') + '</div>';
    }
    // The same thing done again and again is one line: the terminal opened and closed six times, one service restarted four times.
    function folded(entries) {
        const out = [], same = e => [atsWhen.day(new Date(e.at * 1000)), /^terminal/i.test(e.raw) ? 'terminal' : e.raw, e.on, e.where, e.who, e.state].join('\n');
        for (const e of entries) { const last = out[out.length - 1]; if (last && same(last[0]) === same(e)) last.push(e); else out.push([e]); }
        return out;
    }
    const facts = (e, many) => `<dl class="fl-more">${[['When', many && atsWhen.full(new Date(e.at * 1000))], ['Who', `${e.who || 'Unknown'} (${(KINDS[e.kind] || e.kind || '').toLowerCase()}${e.via ? ', ' + e.via : ''})`], ['On', [e.on, e.where].filter(Boolean).join(' · ')], ['Result', [OUTCOMES[e.state] || e.state, took(e.ms)].filter(Boolean).join(', ')], ['Why', e.error], ...e.more, ['Name in the log', e.raw]]
        .filter(([, v]) => v).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}${e.steps.length ? `<div class="fl-steps"><dt>Steps</dt><dd><ol>${e.steps.map(s => `<li>${esc(words(s.op))} <span class="vw-muted">${esc(Object.entries(s.detail || {}).slice(0, 4).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`).join(' · '))}</span></li>`).join('')}</ol></dd></div>` : ''}</dl>`;

    // ── export: what the filters show, all pages of it ──
    async function collect() {
        const out = []; let before = null;
        for (let page = 0; page < 50; page++) {
            const d = await ask(query(1000, before));
            out.push(...d.entries.map(row));
            if (!d.more) break;
            before = d.next ?? d.entries[d.entries.length - 1]?.id;
        }
        return out;
    }
    const save = window.atsSaveFile;
    // A cell that starts like a formula would be run by a spreadsheet.
    const cell = v => { let t = String(v ?? ''); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return /[",\n\r]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t; };
    async function exportAs(kind) {
        const b = $('flExport'); b.disabled = true;
        try {
            const rows = await collect(), name = `ats-${S.source === 'monitor' ? 'monitor' : 'server'}-log-${new Date().toISOString().slice(0, 10)}`;
            if (kind === 'json') save(name + '.json', 'application/json', JSON.stringify(rows.map(({ more, ...e }) => ({ ...e, at: new Date(e.at * 1000).toISOString(), ...Object.fromEntries(more.filter(([, v]) => v).map(([k, v]) => [k.toLowerCase(), v])) })), null, 1));
            else save(name + '.csv', 'text/csv', ['time,what,on,server,who,kind,via,result,milliseconds,error,details', ...rows.map(e => [new Date(e.at * 1000).toISOString(), e.raw, e.on, e.where, e.who, e.kind, e.via, e.state, e.ms, e.error, e.more[0][1]].map(cell).join(','))].join('\n'));
        } catch (error) { S.error = error.message; render(); }
        b.disabled = false; b.value = '';
    }

    // ── keeping and cleaning up (administrators) ──
    function keep() {
        const { confirmWith, el } = window.atsPeople, monitor = S.source === 'monitor';
        const days = el('input', 'filter-input'), rows = el('input', 'filter-input'), wrap = (t, i) => { const w = el('label', 'acc-field'); w.append(el('span', '', t), i); return w; };
        for (const [i, v, lo, hi] of [[days, S.settings.keep_days, 1, 3650], [rows, S.settings.keep_rows, 1000, 1000000]]) { i.type = 'number'; i.min = lo; i.max = hi; i.required = true; i.value = v; }
        confirmWith({ title: monitor ? 'How long the Monitor keeps its log' : 'How long ATS keeps its log on this server', go: 'Save', password: false, text: [wrap('Days', days), wrap('At most this many entries', rows)],
            run: async () => { await change(monitor ? '/api/log/settings' : '/api/manage/log/settings', 'PUT', { keep_days: Number(days.value), keep_rows: Number(rows.value) }); load(); } });
    }
    function clear() {
        const { confirmWith, el } = window.atsPeople, monitor = S.source === 'monitor';
        const days = el('select', 'filter-input'); for (const [v, t] of [[90, 'older than 90 days'], [30, 'older than 30 days'], [7, 'older than a week'], [0, 'all of them']]) days.add(new Option(t, v));
        const w = el('label', 'acc-field'); w.append(el('span', '', 'Entries to remove'), days);
        confirmWith({ title: monitor ? 'Clean up the Monitor\'s log?' : 'Clean up ATS\'s log on this server?', go: 'Remove them', danger: true, password: monitor, text: [w, 'They are gone for good. That you cleaned up is written in the log. Export first if you may need them.'],
            run: async password => { await change(monitor ? '/api/log/clear' : '/api/manage/log/clear', 'POST', monitor ? { days: Number(days.value), password } : { days: Number(days.value) }); load(); } });
    }
    async function change(path, method, body) {
        if (!path.startsWith('/api/manage/')) return window.atsServers.change(path, body, method);
        const r = await fetch(path, { method, headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'ats-monitor' }, body: JSON.stringify(body) });     // servers.js adds the server
        const d = await r.json().catch(() => null);
        if (!r.ok || !d?.ok) throw new Error(d?.error || 'HTTP ' + r.status);
        return d;
    }

    function source(name) {
        S.source = name;
        document.querySelectorAll('#flSource [data-source]').forEach(b => { const on = b.dataset.source === name; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); });
        const state = $('flState').value, options = name === 'monitor' ? ['ok', 'failed', 'denied', 'waiting'] : ['ok', 'failed', 'denied', 'running'];
        $('flState').replaceChildren(new Option('Any result', ''), ...options.map(o => new Option(OUTCOMES[o], o))); $('flState').value = options.includes(state) ? state : '';
        const kinds = name === 'monitor' ? ['person', 'key'] : Object.keys(KINDS), who = $('flWho').value;
        $('flWho').replaceChildren(new Option('Anyone', ''), ...kinds.map(k => new Option(KINDS[k], k))); $('flWho').value = kinds.includes(who) ? who : '';
        $('flNote').textContent = name === 'monitor' ? (admin ? 'Everything people, API keys and connected apps did or tried through this Monitor, on any server.' : 'What you, your keys and your apps did or tried.')
            : (admin ? 'Everything ATS did on the server you are viewing, whoever asked, and what it does by itself.' : 'What happened to your services on the server you are viewing, whoever did it.');
        Object.assign(S, { entries: [], more: false, total: null, settings: null, error: '' });
        $('flMore').hidden = true; $('flCount').textContent = $('flKeep').textContent = '';
        $('flList').innerHTML = '<div class="vw-events"><div class="vw-empty">Loading…</div></div>';
        load();
    }

    let timer = null;
    $('flSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => load(), 300); });
    for (const id of ['flWho', 'flState', 'flSince']) $(id).addEventListener('change', () => load());
    $('flSource').addEventListener('click', e => { const b = e.target.closest('[data-source]'); if (b) source(b.dataset.source); });
    $('flMore').addEventListener('click', () => load(true));
    $('flExport').addEventListener('change', e => { if (e.target.value) exportAs(e.target.value); });
    $('flKeepBtn').addEventListener('click', () => S.settings && keep());
    $('flClear').addEventListener('click', clear);
    let ready = false;
    // Refreshing would close what someone is reading, so an open entry or a longer list is left alone.
    window.atsFullLog = force => { if (!ready) { ready = true; source('monitor'); return; } if (force || (!S.busy && !document.querySelector('#flList details[open]') && S.entries.length <= 100)) load(); };
})();
