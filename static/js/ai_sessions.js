'use strict';
/* AI Sessions tab: Claude Code, Codex and Antigravity (agy) sessions on every server this Monitor manages. Each server's ATS reads its own
   session files (and token use) and reports them; ATS can also start a session in tmux that keeps running until it is ended here.
   Loaded after main.js and views.js; uses api(), tabFailure(), stamp(), esc(), vwAgo(), vwStamp(), vwBytes(), vwHighlight(), vwSet()
   and main.js's window.atsOpenAiTerminal(). /api/ai-sessions is not a per-target route (servers.js leaves it alone). */

const ai = { data: null, server: 'all', tool: 'all', query: '', limit: 200, busy: false, open: null, starting: false };
const AI_TOOL = { claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' };
const AI_RESUME = { claude: id => 'claude --resume ' + id, codex: id => 'codex resume ' + id, agy: id => 'agy --conversation ' + id };
const AI_STATUS = { running: ['ok', 'Running'], idle: ['warn', 'Open, idle'], ended: ['', 'Ended'] };

try { ai.server = sessionStorage.getItem('ats.aiServer') || 'all'; } catch (_) { /* a convenience only */ }

async function aiPost(url, body) {
    try {
        const r = await fetch(url, {
            method: 'POST', body: JSON.stringify(body),
            headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'ats-monitor' },
        });
        if (r.status === 401) { window.atsToLogin(); return { ok: false, error: 'Your session has ended. Sign in again.' }; }
        const d = await r.json().catch(() => ({}));
        return r.ok ? Object.assign({ ok: true }, d) : { ok: false, error: d.error || `The Monitor answered ${r.status}` };
    } catch (_) {
        return { ok: false, error: 'Cannot reach the Monitor. Check your connection.' };
    }
}

async function fetchAiSessions(force) {
    if (ai.busy && !force) return;
    ai.busy = true;
    try {
        const data = await api('/api/ai-sessions?limit=' + ai.limit);
        if (!data) { tabFailure('ai', true); return; }
        tabFailure('ai', false);
        ai.data = data;
        if (ai.server !== 'all' && !(data.servers || []).some(s => s.id === ai.server)) ai.server = 'all';
        stamp();
        renderAiSessions();
    } finally {
        ai.busy = false;
    }
}

// ── numbers ────────────────────────────────────────────────
function aiTok(n) {
    n = Number(n) || 0;
    if (n < 1000) return String(n);
    for (const [size, unit] of [[1e9, 'B'], [1e6, 'M'], [1e3, 'k']]) {
        if (n >= size) { const v = n / size; return (v >= 100 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, '')) + unit; }
    }
    return String(n);
}
function aiTokTotal(t) {
    if (!t) return 0;
    return (Number(t.input) || 0) + (Number(t.output) || 0) + (Number(t.cache_read) || 0) + (Number(t.cache_write) || 0);
}
function aiContext(s) {
    if (!s.context || !s.window) return null;
    return Math.max(0, Math.min(100, Math.round(s.context / s.window * 100)));
}

// ── list ───────────────────────────────────────────────────
function aiServers() { return (ai.data && ai.data.servers) || []; }
function aiServer(id) { return aiServers().find(s => s.id === id); }
function aiMulti() { return aiServers().length > 1; }

function aiMatches(s) {
    if (ai.server !== 'all' && s.server_id !== ai.server) return false;
    if (ai.tool !== 'all' && s.tool !== ai.tool) return false;
    if (!ai.query) return true;
    const hay = [s.title, s.cwd, s.project, s.first_prompt, s.last && s.last.text, s.model, s.branch, s.user, s.id, s.server_name]
        .filter(Boolean).join(' ').toLowerCase();
    return ai.query.split(/\s+/).every(word => hay.includes(word));
}

function aiLast(s) {
    if (!s.last) return s.first_prompt || '';
    return (s.last.role === 'user' ? 'You: ' : '') + (s.last.text || '');
}

function aiCanLaunch(serverId, tool) {
    const l = (aiServer(serverId) || {}).launch;
    return !!(l && l.available && (!tool || (l.tools && l.tools[tool])));
}

function aiRow(s) {
    const [tone, label] = AI_STATUS[s.status] || AI_STATUS.ended;
    const q = ai.query, p = s.process, m = s.managed;
    const total = aiTokTotal(s.tokens), ctx = aiContext(s);
    const when = p || m ? label : vwAgo(s.updated);
    const sub = [total ? aiTok(total) + ' tokens' : '', ctx != null ? ctx + '% context' : '', !total && !p && !m ? vwBytes(s.size) : '']
        .filter(Boolean).join(' · ');
    const actions = m ? `<span class="ai-acts">
            <button type="button" class="term-btn ai-act-open" data-ai-attach="${esc(s.key)}">Open</button>
            <button type="button" class="term-btn mg-del" data-ai-stop="${esc(s.key)}" aria-label="End this session">End</button>
          </span>` : '';
    return `<div class="ai-row${m ? ' managed' : ''}">
        <button type="button" class="ai-hit" data-ai-key="${esc(s.key)}">
          <span class="vw-dot ${tone}" aria-hidden="true"></span>
          <span class="ai-main">
            <span class="ai-title">${vwHighlight(s.title, q)}</span>
            <span class="ai-meta"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span>${aiMulti() ? `<span class="ai-srv${s.server_local ? '' : ' global'}">${esc(s.server_name)}</span>` : ''}${m ? '<span class="ai-ats" title="Started from the Monitor; ATS keeps it running">kept alive</span>' : ''}<span class="ai-folder" title="${esc(s.cwd)}">${vwHighlight(s.project || s.cwd || 'unknown folder', q)}</span>${s.branch ? `<span class="ai-branch">${esc(s.branch)}</span>` : ''}<span class="sr-only">, ${esc(label)}</span></span>
            <span class="ai-last">${vwHighlight(aiLast(s), q) || '<i>No messages yet</i>'}</span>
          </span>
          <span class="ai-right"><span class="ai-when" title="${esc(vwStamp(s.updated))}">${esc(when)}</span>${sub ? `<span class="ai-sub">${esc(sub)}</span>` : ''}</span>
        </button>${actions}
      </div>`;
}

function aiDay(s) {
    const d = vwDate(s.updated);
    if (!d) return 'Earlier';
    const start = new Date(); start.setHours(0, 0, 0, 0);
    const days = Math.floor((start - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
    if (days <= 0) return 'Today';
    if (days === 1) return 'Yesterday';
    if (days < 7) return d.toLocaleDateString('en-GB', { weekday: 'long' });
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

// The servers that count for the figures on top: all of them, or the one picked.
function aiScope() {
    const all = aiServers().filter(s => s.ok);
    return ai.server === 'all' ? all : all.filter(s => s.id === ai.server);
}

function aiSum(list, pick) { return list.reduce((n, s) => n + (Number(pick(s)) || 0), 0); }

function renderAiChips() {
    const list = aiServers();
    const wrap = document.getElementById('aiServerWrap');
    if (wrap) wrap.hidden = list.length < 2;
    if (list.length < 2) return;
    const count = id => (ai.data.sessions || []).filter(s => (id === 'all' || s.server_id === id) && s.status !== 'ended').length;
    const chip = (id, name, extra) => `<button type="button" class="vw-chip ai-chip${extra || ''}" data-ai-server="${esc(id)}" aria-pressed="${ai.server === id}">${esc(name)}${count(id) ? ` <b>${count(id)}</b>` : ''}</button>`;
    vwSet('aiServers', chip('all', 'All servers') + list.map(s => chip(s.id, s.name, s.ok ? '' : ' bad')).join(''));
}

function renderAiUsage() {
    const scope = aiScope();
    const box = document.getElementById('aiUsage');
    const days = {};
    for (const s of scope) for (const d of (s.tokens && s.tokens.days) || []) days[d.day] = (days[d.day] || 0) + (Number(d.total) || 0);
    const keys = Object.keys(days).sort().slice(-14);
    const max = Math.max(0, ...keys.map(k => days[k]));
    if (box) box.hidden = !keys.length;
    if (!keys.length) return;
    vwSet('aiUsageSum', esc(aiTok(keys.reduce((n, k) => n + days[k], 0)) + ' tokens'));
    const today = keys[keys.length - 1];
    vwSet('aiChart', keys.map(k => {
        const v = days[k], h = max ? Math.max(v ? 4 : 0, Math.round(v / max * 100)) : 0;
        const d = new Date(k + 'T00:00:00');
        const label = isNaN(d) ? k : d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
        return `<div class="ai-bar${k === today ? ' today' : ''}" title="${esc(label)}: ${esc(vwNum(v))} tokens">
            <span class="ai-bar-v">${v ? esc(aiTok(v)) : ''}</span>
            <span class="ai-bar-c"><span style="height:${h}%"></span></span>
            <span class="ai-bar-l">${esc(isNaN(d) ? k.slice(8) : String(d.getDate()))}</span>
          </div>`;
    }).join(''));
    const listed = { input: 0, output: 0, cache_read: 0, cache_write: 0, reasoning: 0 };
    for (const s of scope) for (const k of Object.keys(listed)) listed[k] += Number(((s.tokens || {}).listed || {})[k]) || 0;
    vwSet('aiTokSplit', '<span class="ai-split-l">Listed sessions</span>' + aiSplit(listed));
}

function aiSplit(t) {
    const parts = [['Input', t.input, 'in'], ['Output', t.output, 'out'], ['Cache read', t.cache_read, 'cr'], ['Cache write', t.cache_write, 'cw']];
    if (t.reasoning) parts.push(['Reasoning', t.reasoning, 'rs']);
    return parts.map(([name, v, cls]) => `<span class="ai-split-i ${cls}"><i aria-hidden="true"></i>${esc(name)} <b>${esc(aiTok(v))}</b></span>`).join('');
}

function renderAiSessions() {
    const data = ai.data;
    if (!data) return;
    renderAiChips();
    const scope = aiScope();
    const counts = k => aiSum(scope, s => (s.counts || {})[k]);
    const inScope = (data.sessions || []).filter(s => ai.server === 'all' || s.server_id === ai.server);
    const running = inScope.filter(s => s.status === 'running').length, idle = inScope.filter(s => s.status === 'idle').length;
    vwSet('aiRunning', esc(running));
    vwSet('aiIdle', esc(idle));
    const kept = inScope.filter(s => s.managed).length;
    vwSet('aiRunningSub', esc(kept ? `${kept} kept alive by ATS` : 'working right now'));
    vwSet('aiTokToday', esc(aiTok(aiSum(scope, s => (s.tokens || {}).today))));
    vwSet('aiTokSub', esc(aiMulti() && ai.server === 'all' ? `across ${scope.length} server${scope.length === 1 ? '' : 's'}` : 'input, output and cache'));
    vwSet('aiTotal', esc(counts('total')));
    vwSet('aiSplit', esc(`${counts('claude')} Claude Code · ${counts('codex')} Codex` + (counts('agy') ? ` · ${counts('agy')} Antigravity` : '')));
    document.getElementById('aiRunning')?.closest('.vw-kpi')?.classList.toggle('ok', running > 0);
    renderAiUsage();

    // notes and per-server problems
    const notes = [], issues = [];
    for (const s of aiServers()) {
        if (ai.server !== 'all' && s.id !== ai.server) continue;
        if (!s.ok) issues.push(`<li><b>${esc(s.name)}</b> ${esc(s.error || 'did not answer')}</li>`);
        else for (const n of s.notes || []) notes.push(aiMulti() ? `${s.name}: ${n}` : n);
    }
    const note = document.getElementById('aiNote');
    if (note) { note.hidden = !notes.length; note.textContent = notes.join(' '); }
    const box = document.getElementById('aiIssues');
    if (box) { box.hidden = !issues.length; box.innerHTML = issues.length ? `<ul>${issues.join('')}</ul>` : ''; }
    const newBtn = document.getElementById('aiNewBtn');
    if (newBtn) {
        const any = aiServers().some(s => s.launch && s.launch.available);
        newBtn.disabled = !any;
        newBtn.title = any ? 'Start Claude Code, Codex or Antigravity on a server' : 'No server can start sessions yet: update ATS there and install tmux';
    }

    const shown = (data.sessions || []).filter(aiMatches);
    const active = shown.filter(s => s.status !== 'ended');
    const history = shown.filter(s => s.status === 'ended');
    const filtered = ai.query || ai.tool !== 'all';
    vwSet('aiActiveCount', active.length ? esc(active.length + ' open') : '');
    vwSet('aiActive', active.length ? active.map(aiRow).join('')
        : `<div class="vw-empty"><b>No session is running</b>${filtered ? 'Nothing open matches this filter.' : 'Press New session, or start claude, codex or agy on a server, and it shows up here.'}</div>`);

    vwSet('aiHistCount', esc(history.length + (data.more ? ' most recent' : '') + ' session' + (history.length === 1 ? '' : 's')));
    if (!history.length) {
        const roots = scope.reduce((n, s) => n + (s.roots || []).length, 0);
        const where = roots ? 'No finished session matches.' : 'No ~/.claude, ~/.codex or ~/.gemini/antigravity-cli folder was found.';
        vwSet('aiHistory', `<div class="vw-list"><div class="vw-empty"><b>No history</b>${esc(filtered ? 'No finished session matches this filter.' : where)}</div></div>`);
    } else {
        const groups = [];
        for (const s of history) {
            const day = aiDay(s);
            if (!groups.length || groups[groups.length - 1][0] !== day) groups.push([day, []]);
            groups[groups.length - 1][1].push(s);
        }
        vwSet('aiHistory', groups.map(([day, list]) =>
            `<h3 class="ai-day">${esc(day)} <span>${list.length}</span></h3><div class="vw-list ai-list">${list.map(aiRow).join('')}</div>`).join(''));
    }
    const more = document.getElementById('aiMore');
    if (more) more.hidden = !data.more || ai.limit >= 1000;

    const rootRows = [];
    for (const s of scope) for (const r of s.roots || [])
        rootRows.push(`<li>${aiMulti() ? esc(s.name) + ' · ' : ''}<span class="vw-mono">${esc(r.path)}</span> · ${esc(AI_TOOL[r.tool])} · ${esc(r.user || '?')} · ${esc(r.sessions)} session${r.sessions === 1 ? '' : 's'}</li>`);
    vwSet('aiRoots', rootRows.join('') || '<li>No Claude Code, Codex or Antigravity folder was found in any home folder.</li>');
}

// ── one session ────────────────────────────────────────────
function aiFacts(s, detail) {
    const p = s.process;
    const rows = [
        ['Status', (AI_STATUS[s.status] || AI_STATUS.ended)[1] + (s.managed ? ', kept alive by ATS' : '')],
        ['Server', aiMulti() ? s.server_name : null],
        ['Tool', (AI_TOOL[s.tool] || s.tool) + (s.version ? ' ' + s.version : '')],
        ['Folder', s.cwd || '—'],
        ['Branch', s.branch],
        ['Model', s.model],
        ['User', s.user],
        ['Started', s.started ? vwStamp(s.started) : null],
        ['Last active', s.updated ? vwStamp(s.updated) + ' (' + vwAgo(s.updated) + ')' : null],
        ['Session ID', s.id],
        ['Transcript', detail && detail.path ? detail.path + ' · ' + vwBytes(s.size) : null],
    ];
    if (p) rows.push(['Process', `PID ${p.pid}${p.tty ? ' on ' + p.tty : ''}${p.headless ? ' · headless' : ''} · ${p.cpu}% CPU · ${vwBytes(p.rss)}`]);
    return '<dl class="vw-dl ai-dl">' + rows.filter(([, v]) => v != null && v !== '')
        .map(([k, v]) => `<dt>${esc(k)}</dt><dd title="${esc(v)}">${esc(v)}</dd>`).join('') + '</dl>';
}

function aiTokens(s) {
    const t = s.tokens || {};
    const total = aiTokTotal(t);
    if (!total) return '';
    const ctx = aiContext(s);
    const parts = [['Input', t.input, 'in'], ['Output', t.output, 'out'], ['Cache read', t.cache_read, 'cr'], ['Cache write', t.cache_write, 'cw']];
    const bar = parts.filter(([, v]) => v).map(([n, v, c]) => `<span class="${c}" style="flex:${Number(v)}" title="${esc(n)}: ${esc(vwNum(v))}"></span>`).join('');
    const models = Object.keys(s.models || {});
    const level = ctx >= 85 ? 'bad' : ctx >= 65 ? 'warn' : '';
    return `<section class="ai-tok" aria-label="Token use">
        <div class="ai-tok-top"><div><span class="ai-tok-n">${esc(aiTok(total))}</span> <span class="vw-muted">tokens${s.replies ? ` over ${esc(s.replies)} repl${s.replies === 1 ? 'y' : 'ies'}` : ''}</span></div>
          ${ctx != null ? `<div class="ai-ctx" title="${esc(vwNum(s.context))} of ${esc(vwNum(s.window))} tokens"><span class="vw-muted">Context</span> <b>${ctx}%</b><span class="ai-ctx-m"><span class="${level}" style="width:${ctx}%"></span></span></div>` : ''}
        </div>
        <div class="ai-tok-bar">${bar}</div>
        <div class="ai-split">${aiSplit(t)}</div>
        ${models.length > 1 ? `<p class="vw-muted ai-models">Models: ${models.map(esc).join(', ')}</p>` : ''}
      </section>`;
}

// Newest first, so the latest reply is the first thing on screen.
function aiMessages(detail) {
    const list = (detail.messages || []).filter(m => m.text && m.text.trim());
    if (!list.length) return '<p class="vw-muted">No messages in this transcript yet.</p>';
    const who = { codex: 'Codex', agy: 'Antigravity' }[detail.tool] || 'Claude';
    return '<ol class="ai-msgs">' + list.slice().reverse().map(m => `<li class="ai-msg ${m.role === 'user' ? 'you' : 'bot'}">
            <div class="ai-msg-h"><b>${m.role === 'user' ? 'You' : who}</b>${m.at ? `<time datetime="${esc(m.at)}" title="${esc(vwStamp(m.at))}">${esc(vwAgo(m.at))}</time>` : ''}</div>
            <div class="ai-msg-t">${esc(m.text)}</div>
          </li>`).join('') + '</ol>'
        + (detail.earlier ? '<p class="vw-muted ai-earlier">Older messages are not shown; only the latest ones are loaded.</p>' : '');
}

function aiActions(s, resume) {
    const btns = [];
    if (s.managed) {
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-attach="${esc(s.key)}">Open terminal</button>`);
        btns.push(`<button class="term-btn mg-del" type="button" data-ai-stop="${esc(s.key)}">End session</button>`);
    } else if (s.id && s.status === 'ended' && aiCanLaunch(s.server_id, s.tool)) {
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-resume="${esc(s.key)}">Continue in a new session</button>`);
    }
    const cmd = resume ? `<div class="ai-resume"><code id="aiResume">${esc(resume)}</code><button class="term-btn" type="button" id="aiCopy">Copy</button></div>` : '';
    return (btns.length ? `<div class="ai-dacts">${btns.join('')}</div>` : '') + cmd;
}

function aiDetailBody(s, detail, resume) {
    const msgs = !s.id ? '<p class="vw-muted">This session has not written a transcript yet.</p>'
        : '<h3 class="vw-h ai-msgs-h">Messages, newest first</h3>' + (detail ? aiMessages(detail)
            : '<div id="aiMsgs"><div class="skel skel-full"></div><div class="skel skel-half"></div></div>');
    return aiActions(s, resume) + aiTokens(s) + msgs
        + '<details class="ai-facts"><summary class="vw-muted">Details</summary>' + aiFacts(s, detail) + '</details>';
}

async function openAiSession(key) {
    const s = aiFind(key);
    if (!s) return;
    ai.open = key;
    const dialog = document.getElementById('aiDialog'), body = document.getElementById('aiDialogBody');
    document.getElementById('aiDialogTitle').textContent = s.title;
    const resume = s.id && AI_RESUME[s.tool] ? AI_RESUME[s.tool](s.id) : '';
    body.innerHTML = aiDetailBody(s, null, resume);
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    if (!s.id) return;
    const detail = await api(`/api/ai-sessions/${encodeURIComponent(s.tool)}/${encodeURIComponent(s.id)}?server=${encodeURIComponent(s.server_id || 'local')}`);
    if (ai.open !== key || !dialog.open) return;
    if (!detail) {
        const msgs = document.getElementById('aiMsgs');
        if (msgs) msgs.innerHTML = `<p class="dk-form-err">${esc((lastApiError && lastApiError.message) || 'Could not load this session.')}</p>`;
        return;
    }
    const merged = Object.assign({}, s, detail, { status: s.status, process: s.process, managed: s.managed, key: s.key,
        server_id: s.server_id, server_name: s.server_name, tokens: detail.tokens || s.tokens });
    body.innerHTML = aiDetailBody(merged, detail, detail.resume || resume);
    body.scrollTop = 0;
}

// ── start, open and end ────────────────────────────────────
function aiFind(key) { return ((ai.data && ai.data.sessions) || []).find(x => x.key === key); }

function aiAttach(s, name) {
    const server = aiServer(s.server_id) || {};
    document.getElementById('aiDialog')?.close();
    document.getElementById('aiNewDialog')?.close();
    window.atsOpenAiTerminal({ server: s.server_id, serverName: s.server_name || server.name, local: !!(s.server_local ?? server.local),
        name: name || (s.managed && s.managed.name), label: AI_TOOL[s.tool] || 'AI session' });
}

async function aiStopSession(serverId, name, label) {
    const server = aiServer(serverId);
    const where = server && aiMulti() ? ` on ${server.name}` : '';
    if (!confirm(`End this ${label || 'session'}${where}? Whatever it is doing stops. The conversation stays in History and can be continued later.`)) return false;
    const r = await aiPost('/api/ai-sessions/stop', { server: serverId, name });
    if (!r.ok) { alert(r.error || 'The session could not be ended.'); return false; }
    document.getElementById('aiDialog')?.close();
    if (typeof termMode !== 'undefined' && termMode.kind === 'ai' && termMode.name === name) {
        document.querySelector('.nav-link[data-tab="ai"]')?.click();
    }
    setTimeout(() => fetchAiSessions(true), 600);
    return true;
}

function aiNewFill(opts) {
    const form = document.getElementById('aiNewForm');
    const sel = document.getElementById('aiNewServer');
    const list = aiServers();
    sel.innerHTML = list.map(s => {
        const ok = s.launch && s.launch.available;
        return `<option value="${esc(s.id)}"${ok ? '' : ' disabled'}>${esc(s.name)}${s.local ? ' · Local' : ''}${ok ? '' : ' (cannot start)'}</option>`;
    }).join('');
    const firstOk = list.find(s => s.launch && s.launch.available);
    const wanted = opts.server || (ai.server !== 'all' ? ai.server : null);
    sel.value = wanted && aiCanLaunch(wanted) ? wanted : (firstOk ? firstOk.id : '');
    sel.closest('label').hidden = list.length < 2;
    form.elements.cwd.value = opts.cwd || '';
    form.elements.resume.value = opts.resume || '';
    if (opts.tool) { const t = form.querySelector(`input[name="tool"][value="${opts.tool}"]`); if (t) t.checked = true; }
    aiNewSync();
}

function aiNewSync() {
    const form = document.getElementById('aiNewForm');
    const id = document.getElementById('aiNewServer').value;
    const l = (aiServer(id) || {}).launch || {};
    const chosen = form.querySelector('input[name="tool"]:checked');
    for (const input of form.querySelectorAll('input[name="tool"]')) {
        const ok = !!(l.tools && l.tools[input.value]);
        input.disabled = !ok;
        input.closest('.ai-pick').title = ok ? '' : `${AI_TOOL[input.value]} was not found for ${l.user || 'the session user'} on this server`;
    }
    if (chosen && chosen.disabled) { const other = form.querySelector('input[name="tool"]:not(:disabled)'); if (other) other.checked = true; }
    // recent folders on that server
    const cwds = [...new Set(((ai.data && ai.data.sessions) || []).filter(s => s.server_id === id && s.cwd).map(s => s.cwd))].slice(0, 20);
    vwSet('aiNewCwds', cwds.map(c => `<option value="${esc(c)}"></option>`).join(''));
    form.elements.cwd.placeholder = l.home || '/home/you/project';
    document.getElementById('aiNewInfo').textContent = l.available
        ? `Runs as ${l.user || 'the session user'}${l.persistent ? ', outside the Monitor and ATS, so it keeps running until you end it here.' : '. ATS keeps it running in tmux until you end it here.'}`
        : (l.reason || 'This server cannot start sessions.');
    document.getElementById('aiNewGo').disabled = !l.available || !form.querySelector('input[name="tool"]:checked:not(:disabled)');
}

function aiOpenNew(opts = {}) {
    const dialog = document.getElementById('aiNewDialog');
    if (!dialog || !ai.data) return;
    document.getElementById('aiNewErr').hidden = true;
    aiNewFill(opts);
    document.getElementById('aiDialog')?.close();
    dialog.showModal();
    if (!window.matchMedia('(pointer: coarse)').matches) document.getElementById('aiNewCwd').focus();
}

async function aiStart(e) {
    e.preventDefault();
    if (ai.starting) return;
    const form = e.target, err = document.getElementById('aiNewErr'), go = document.getElementById('aiNewGo');
    const server = document.getElementById('aiNewServer').value;
    const tool = (form.querySelector('input[name="tool"]:checked') || {}).value;
    const cwd = form.elements.cwd.value.trim(), resume = form.elements.resume.value.trim();
    err.hidden = true;
    if (cwd && !cwd.startsWith('/')) { err.textContent = 'The folder must be an absolute path, like /home/you/project.'; err.hidden = false; return; }
    ai.starting = true; go.disabled = true; go.textContent = 'Starting…';
    // size the session like the terminal it opens in, so the first screen is drawn right
    const t = typeof term !== 'undefined' ? term : null;
    try {
        const r = await aiPost('/api/ai-sessions/start', { server, tool, cwd, resume, rows: (t && t.rows) || 40, cols: (t && t.cols) || 120 });
        if (!r.ok) { err.textContent = r.error; err.hidden = false; return; }
        aiAttach({ server_id: r.server_id || server, server_name: r.server_name, tool: r.tool || tool }, r.name);
        setTimeout(() => fetchAiSessions(true), 1500);
    } finally {
        ai.starting = false; go.textContent = 'Start and open'; go.disabled = false;
    }
}

(() => {
    const dialog = document.getElementById('aiDialog');
    if (!dialog) return;
    const onAction = e => {
        const attach = e.target.closest('[data-ai-attach]');
        if (attach) { const s = aiFind(attach.dataset.aiAttach); if (s) aiAttach(s); return true; }
        const stop = e.target.closest('[data-ai-stop]');
        if (stop) { const s = aiFind(stop.dataset.aiStop); if (s && s.managed) aiStopSession(s.server_id, s.managed.name, AI_TOOL[s.tool]); return true; }
        const resume = e.target.closest('[data-ai-resume]');
        if (resume) { const s = aiFind(resume.dataset.aiResume); if (s) aiOpenNew({ server: s.server_id, tool: s.tool, cwd: s.cwd, resume: s.id }); return true; }
        return false;
    };
    dialog.addEventListener('click', async e => {
        if (e.target === dialog || e.target.closest('[data-close]')) { dialog.close(); return; }
        if (onAction(e)) return;
        const copy = e.target.closest('#aiCopy');
        if (copy) {
            const text = document.getElementById('aiResume')?.textContent || '';
            try { await navigator.clipboard.writeText(text); copy.textContent = 'Copied'; }
            catch { copy.textContent = 'Select and copy'; }
            setTimeout(() => { copy.textContent = 'Copy'; }, 1600);
        }
    });
    dialog.addEventListener('close', () => { ai.open = null; });
    document.getElementById('tab-ai')?.addEventListener('click', e => {
        if (onAction(e)) return;
        const row = e.target.closest('[data-ai-key]');
        if (row) { openAiSession(row.dataset.aiKey); return; }
        const chip = e.target.closest('[data-ai-server]');
        if (chip) {
            ai.server = chip.dataset.aiServer;
            try { sessionStorage.setItem('ats.aiServer', ai.server); } catch (_) { /* optional */ }
            renderAiSessions();
        }
    });
    document.getElementById('aiFilter')?.addEventListener('input', e => { ai.query = e.target.value.trim().toLowerCase(); renderAiSessions(); });
    document.querySelectorAll('[data-ai-tool]').forEach(b => b.addEventListener('click', () => {
        ai.tool = b.dataset.aiTool;
        document.querySelectorAll('[data-ai-tool]').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-pressed', String(on)); });
        renderAiSessions();
    }));
    document.getElementById('aiMore')?.addEventListener('click', () => { ai.limit = Math.min(1000, ai.limit + 200); fetchAiSessions(true); });
    document.getElementById('aiNewBtn')?.addEventListener('click', () => aiOpenNew());
    const nd = document.getElementById('aiNewDialog');
    nd?.addEventListener('click', e => { if (e.target === nd || e.target.closest('[data-close]')) nd.close(); });
    document.getElementById('aiNewServer')?.addEventListener('change', aiNewSync);
    document.getElementById('aiNewTools')?.addEventListener('change', aiNewSync);
    document.getElementById('aiNewForm')?.addEventListener('submit', aiStart);
    // A reload that lands on this tab (switching server, or a saved tab) has already run refreshActive before this file loaded.
    if (typeof activeTab !== 'undefined' && activeTab === 'ai') fetchAiSessions(true);
})();
