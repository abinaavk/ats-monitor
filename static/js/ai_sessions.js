'use strict';
/* AI Sessions tab: Claude Code, Codex and Antigravity (agy) sessions on the server picked in the Monitor's "Target server"
   switcher (servers.js; switching reloads the page). That server's ATS reads its own session files and token use and reports
   them; ATS can also start a session in tmux that keeps running until it is ended here.
   Loaded after main.js and views.js; uses api(), tabFailure(), stamp(), esc(), vwAgo(), vwStamp(), vwBytes(), vwHighlight(), vwSet()
   and main.js's window.atsOpenAiTerminal(). */

const ai = { data: null, tool: 'all', query: '', limit: 200, busy: false, open: null, starting: false, range: 14 };
const AI_TOOL = { claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' };
const AI_TOOLS = ['claude', 'codex', 'agy'];
const AI_RESUME = { claude: id => 'claude --resume ' + id, codex: id => 'codex resume ' + id, agy: id => 'agy --conversation ' + id };
const AI_STATUS = { running: ['ok', 'Running'], idle: ['warn', 'Open, idle'], ended: ['', 'Ended'] };

try { ai.range = [14, 30, 365].includes(Number(localStorage.getItem('ats.aiRange'))) ? Number(localStorage.getItem('ats.aiRange')) : 14; } catch (_) { /* a convenience only */ }

async function aiPost(url, body) {
    try {
        const r = await fetch(url, {
            method: 'POST', body: JSON.stringify(body),
            headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'ats-monitor' },
        });
        if (r.status === 401) { window.atsToLogin(); return { ok: false, error: 'Your sign-in has ended. Sign in again.' }; }
        const d = await r.json().catch(() => ({}));
        if (r.ok) return Object.assign({ ok: true }, d);
        return { ok: false, error: d.error || (r.status >= 500 ? `The Monitor could not reach ATS (HTTP ${r.status}). Try again in a moment.` : `The Monitor refused this (HTTP ${r.status}).`) };
    } catch (_) {
        return { ok: false, error: 'Cannot reach the Monitor. Check your connection.' };
    }
}

// The server this page is about: the one picked in the "Target server" switcher.
async function aiTarget() {
    try { await window.atsServerReady; } catch (_) { /* servers.js shows why */ }
    return window.atsTarget || null;
}

async function fetchAiSessions(force) {
    if (ai.busy && !force) return;
    ai.busy = true;
    try {
        // A Monitor without a server registry has no Target server; it is then simply this server ('local').
        const target = await aiTarget();
        const data = await api('/api/ai-sessions?server=' + encodeURIComponent(target ? target.id : 'local') + '&limit=' + ai.limit);
        if (!data) { tabFailure('ai', true); return; }
        tabFailure('ai', false);
        ai.data = data;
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
// "Today" as the server counts it: ATS keys token use by the server's own date, which differs from the browser's near
// midnight when the two are in different time zones. The last day the server sent is its today; noon avoids DST edges.
function aiNow() {
    const days = (((ai.data || {}).tokens || {}).days || []).map(d => d && d.day).filter(d => /^\d{4}-\d{2}-\d{2}$/.test(d || '')).sort();
    return days.length ? new Date(days[days.length - 1] + 'T12:00:00') : new Date();
}
function aiDayKey(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }

// ── the target server ──────────────────────────────────────
function aiServer() { return ((ai.data && ai.data.servers) || [])[0] || null; }
function aiServerName() {
    const s = aiServer(), t = window.atsTarget || {};
    return (s && s.name) || t.name || 'this server';
}

function aiMatches(s) {
    if (ai.tool !== 'all' && s.tool !== ai.tool) return false;
    if (!ai.query) return true;
    const hay = [s.title, s.cwd, s.project, s.first_prompt, s.last && s.last.text, s.model, s.branch, s.user, s.id]
        .filter(Boolean).join(' ').toLowerCase();
    return ai.query.split(/\s+/).every(word => hay.includes(word));
}

function aiLast(s) {
    if (!s.last) return s.first_prompt || '';
    return (s.last.role === 'user' ? 'You: ' : '') + (s.last.text || '');
}

function aiCanLaunch(tool) {
    const l = (aiServer() || {}).launch;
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
            <button type="button" class="term-btn term-btn-primary ai-act-open" data-ai-attach="${esc(s.key)}">Open</button>
            <button type="button" class="term-btn mg-del" data-ai-stop="${esc(s.key)}" aria-label="End this session">End</button>
          </span>` : '';
    return `<div class="ai-row${m ? ' managed' : ''}">
        <button type="button" class="ai-hit" data-ai-key="${esc(s.key)}">
          <span class="vw-dot ${tone}" aria-hidden="true"></span>
          <span class="ai-main">
            <span class="ai-title">${vwHighlight(s.title, q)}</span>
            <span class="ai-meta"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span>${m ? '<span class="ai-ats" title="Started from the Monitor; ATS keeps it running">kept alive</span>' : ''}<span class="ai-folder" title="${esc(s.cwd)}">${vwHighlight(s.project || s.cwd || 'unknown folder', q)}</span>${s.branch ? `<span class="ai-branch">${esc(s.branch)}</span>` : ''}<span class="sr-only">, ${esc(label)}</span></span>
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

// ── token use ──────────────────────────────────────────────
// {day: {total, claude, codex, agy}} for the past year, from ATS's daily history (an older ATS sends only 14 days of totals).
function aiHistory() {
    const t = (ai.data && ai.data.tokens) || {};
    const out = {};
    for (const d of ((t.history || {}).days) || []) if (d && d.day) out[d.day] = d;
    for (const d of t.days || []) if (d && d.day && !out[d.day]) out[d.day] = { day: d.day, total: Number(d.total) || 0 };
    return out;
}

function aiPeriodSum(hist, from, to) {
    const sum = { total: 0, claude: 0, codex: 0, agy: 0 };
    for (const [day, v] of Object.entries(hist)) {
        if (day < from || day > to) continue;
        for (const k of Object.keys(sum)) sum[k] += Number(v[k]) || 0;
    }
    return sum;
}

// The bars for the chosen period: one per day for 14 or 30 days, one per month for 12 months.
function aiBars(hist, range) {
    const now = aiNow(), bars = [];
    if (range === 365) {
        for (let i = 11; i >= 0; i--) {
            const m = new Date(now.getFullYear(), now.getMonth() - i, 1);
            const key = aiDayKey(m).slice(0, 7);
            const last = aiDayKey(new Date(m.getFullYear(), m.getMonth() + 1, 0));
            const v = aiPeriodSum(hist, key + '-01', last).total;
            bars.push({ v, label: m.toLocaleDateString('en-GB', { month: 'short' }).slice(0, 3),
                        title: m.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }), now: i === 0, tick: true });
        }
        return bars;
    }
    for (let i = range - 1; i >= 0; i--) {
        const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
        const v = Number((hist[aiDayKey(d)] || {}).total) || 0;
        const tick = range <= 14 || i % 5 === 0;
        bars.push({ v, label: String(d.getDate()), title: d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }),
                    now: i === 0, tick, first: range > 14 && d.getDate() <= 5 ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '' });
    }
    return bars;
}

function renderAiUsage() {
    const hist = aiHistory();
    const now = aiNow(), today = aiDayKey(now);
    const monthStart = today.slice(0, 8) + '01', yearStart = today.slice(0, 5) + '01-01';
    const back = n => aiDayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - n + 1));
    const rangeFrom = ai.range === 365 ? aiDayKey(new Date(now.getFullYear(), now.getMonth() - 11, 1)) : back(ai.range);
    const span = aiPeriodSum(hist, rangeFrom, today);
    const month = aiPeriodSum(hist, monthStart, today), year = aiPeriodSum(hist, yearStart, today);
    const todayUse = Number(((ai.data || {}).tokens || {}).today) || aiPeriodSum(hist, today, today).total;

    vwSet('aiTokMonth', esc(aiTok(month.total)));
    vwSet('aiTokMonthSub', esc(now.toLocaleDateString('en-GB', { month: 'long' }) + ' so far'));

    vwSet('aiUsageSum', esc(aiTok(span.total)) + ' <small>tokens</small>');
    vwSet('aiUsageWhen', esc(ai.range === 365 ? 'in the last 12 months' : `in the last ${ai.range} days`));
    const bars = aiBars(hist, ai.range);
    const max = Math.max(0, ...bars.map(b => b.v));
    const chart = document.getElementById('aiChart');
    if (chart) {
        chart.style.setProperty('--ai-bars', bars.length);
        chart.classList.toggle('dense', bars.length > 14);
        chart.setAttribute('aria-label', `Tokens used ${ai.range === 365 ? 'each month' : 'each day'}, ${aiTok(span.total)} in all`);
    }
    vwSet('aiChart', bars.map(b => {
        const h = max ? Math.max(b.v ? 3 : 0, Math.round(b.v / max * 100)) : 0;
        return `<div class="ai-bar${b.now ? ' today' : ''}" title="${esc(b.title)}: ${esc(vwNum(b.v))} tokens">
            <span class="ai-bar-v">${b.v ? esc(aiTok(b.v)) : ''}</span>
            <span class="ai-bar-c"><span style="height:${h}%"></span></span>
          </div>`;
    }).join(''));
    vwSet('aiChartAxis', bars.map(b => `<span${b.now ? ' class="now"' : ''}>${b.tick ? esc(b.first || b.label) : ''}</span>`).join(''));
    const axis = document.getElementById('aiChartAxis');
    if (axis) axis.style.setProperty('--ai-bars', bars.length);

    const period = (name, value, sub) => `<div class="ai-period"><span class="ai-period-l">${esc(name)}</span><b>${esc(aiTok(value))}</b>${sub ? `<span class="vw-muted">${esc(sub)}</span>` : ''}</div>`;
    vwSet('aiPeriods', period('Today', todayUse) + period('This month', month.total) + period('This year', year.total, String(now.getFullYear())));

    const tools = AI_TOOLS.filter(t => span[t]);
    const known = tools.reduce((n, t) => n + span[t], 0);
    vwSet('aiByTool', tools.length ? tools.map(t => {
        const pct = known ? Math.round(span[t] / known * 100) : 0;
        return `<div class="ai-tool-row"><span class="ai-tool ${t}">${esc(AI_TOOL[t])}</span>
            <span class="ai-tool-m"><span class="${t}" style="width:${Math.max(pct, 1)}%"></span></span>
            <b>${esc(aiTok(span[t]))}</b><span class="vw-muted">${pct || '<1'}%</span></div>`;
    }).join('') : '');

    const listed = Object.assign({ input: 0, output: 0, cache_read: 0, cache_write: 0, reasoning: 0 }, ((ai.data || {}).tokens || {}).listed);
    vwSet('aiTokSplit', aiSplit(listed));
    const history = ((ai.data || {}).tokens || {}).history || {};
    const partial = history.partial || [], capped = history.capped || [];
    const note = document.getElementById('aiUsageNote');
    if (note) {
        const said = [];
        if (partial.length) said.push(`ATS on ${partial.join(', ')} reports only its last 14 days. Update ATS there for the month and year.`);
        if (capped.length) said.push(`${capped.join(', ')} has more session files this year than ATS reads, so its month and year are lower than the real use.`);
        note.hidden = !said.length;
        note.textContent = said.join(' ');
    }
}

function aiSplit(t) {
    const parts = [['Input', t.input, 'in'], ['Output', t.output, 'out'], ['Cache read', t.cache_read, 'cr'], ['Cache write', t.cache_write, 'cw']];
    if (t.reasoning) parts.push(['Reasoning', t.reasoning, 'rs']);
    return parts.map(([name, v, cls]) => `<span class="ai-split-i ${cls}"><i aria-hidden="true"></i>${esc(name)} <b>${esc(aiTok(v))}</b></span>`).join('');
}

function renderAiSessions() {
    const data = ai.data;
    if (!data) return;
    const server = aiServer();
    const sessions = data.sessions || [];
    const running = sessions.filter(s => s.status === 'running').length, idle = sessions.filter(s => s.status === 'idle').length;
    vwSet('aiRunning', esc(running));
    vwSet('aiIdle', esc(idle));
    const kept = sessions.filter(s => s.managed).length;
    vwSet('aiRunningSub', esc(kept ? `${kept} kept alive by ATS` : 'working right now'));
    vwSet('aiTokToday', esc(aiTok((data.tokens || {}).today)));
    document.getElementById('aiRunning')?.closest('.vw-kpi')?.classList.toggle('ok', running > 0);
    renderAiUsage();

    // the target server's notes, or why it could not be read
    const note = document.getElementById('aiNote'), box = document.getElementById('aiIssues');
    const notes = server && server.ok ? (server.notes || []) : [];
    if (note) { note.hidden = !notes.length; note.textContent = notes.join(' '); }
    if (box) {
        const bad = server && !server.ok;
        box.hidden = !bad;
        box.innerHTML = bad ? `<b>${esc(server.name)} did not answer.</b> <span>${esc(server.error || 'No answer from its ATS.')}</span>
            <span class="vw-muted">Pick another server in Target server above, or fix this one and reload.</span>` : '';
    }

    const counts = (server && server.counts) || {};
    const shown = sessions.filter(aiMatches);
    const active = shown.filter(s => s.status !== 'ended');
    const history = shown.filter(s => s.status === 'ended');
    const filtered = ai.query || ai.tool !== 'all';
    vwSet('aiActiveCount', active.length ? esc(active.length + ' open') : '');
    vwSet('aiActive', active.length ? active.map(aiRow).join('')
        : `<div class="vw-empty"><b>No session is open</b>${filtered ? 'Nothing open matches this filter.' : 'Press New session to start one here, or start claude, codex or agy on this server and it shows up here.'}</div>`);

    const split = AI_TOOLS.filter(t => counts[t]).map(t => `${counts[t]} ${AI_TOOL[t]}`).join(', ');
    vwSet('aiHistCount', esc(`${history.length} ${data.more ? 'most recent' : 'finished'}` + (split && !filtered ? ` · ${split} in all` : '')));
    if (!history.length) {
        const roots = ((server && server.roots) || []).length;
        const where = roots ? 'No finished session yet.' : 'No ~/.claude, ~/.codex or ~/.gemini/antigravity-cli folder was found on this server.';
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

    const rootRows = ((server && server.roots) || []).map(r =>
        `<li><span class="vw-mono">${esc(r.path)}</span> · ${esc(AI_TOOL[r.tool])} · ${esc(r.user || '?')} · ${esc(r.sessions)} session${r.sessions === 1 ? '' : 's'}</li>`);
    vwSet('aiRoots', rootRows.join('') || '<li>No Claude Code, Codex or Antigravity folder was found in any home folder on this server.</li>');
}

// ── one session ────────────────────────────────────────────
function aiFacts(s, detail) {
    const p = s.process;
    const rows = [
        ['Status', (AI_STATUS[s.status] || AI_STATUS.ended)[1] + (s.managed ? ', kept alive by ATS' : '')],
        ['Server', s.server_name || aiServerName()],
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
    } else if (s.id && s.status === 'ended' && aiCanLaunch(s.tool)) {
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
    const server = aiServer() || {};
    document.getElementById('aiDialog')?.close();
    document.getElementById('aiNewDialog')?.close();
    window.atsOpenAiTerminal({ server: s.server_id, serverName: s.server_name || server.name, local: !!(s.server_local ?? server.local),
        name: name || (s.managed && s.managed.name), label: AI_TOOL[s.tool] || 'AI session' });
}

async function aiStopSession(serverId, name, label) {
    const where = ` on ${aiServerName()}`;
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

// What to do so this server can start sessions, from the reason its ATS gave.
function aiFixSteps(l) {
    const r = (l.reason || '').toLowerCase(), steps = [];
    if (/update ats|too old/.test(r)) steps.push('Update ATS on this server (Fleet panel → Update), then reload this page.');
    if (/tmux/.test(r)) steps.push('Install tmux on this server: <code>sudo apt install tmux</code>');
    // 'would run as root' needs ai_user; 'not running as root' (below) needs ATS itself to run as root, not ai_user.
    if (/would run as root|no account|does not exist|ai_user/.test(r)) steps.push('Add <code>ai_user: &lt;your login&gt;</code> to <code>/etc/ats/config.yml</code>, using the login that has Claude Code, Codex or Antigravity installed and signed in, then reload.');
    if (/none of claude|not installed for|was found/.test(r)) steps.push(`Install claude, codex or agy for ${esc(l.user || 'that login')} and sign in once in a terminal, or give its full path as <code>ai_claude_bin</code> in <code>/etc/ats/config.yml</code>.`);
    if (/turned off/.test(r)) steps.push('Remove <code>ai_launch: false</code> from <code>/etc/ats/config.yml</code> (or ATS_AI_LAUNCH=off from its service).');
    if (/not running as root/.test(r)) steps.push('Run ATS as root (its systemd service), so it can start sessions as the AI login.');
    return steps;
}

function aiNewFill(opts) {
    const form = document.getElementById('aiNewForm');
    form.elements.cwd.value = opts.cwd || '';
    form.elements.resume.value = opts.resume || '';
    if (opts.tool) { const t = form.querySelector(`input[name="tool"][value="${opts.tool}"]`); if (t) t.checked = true; }
    aiNewSync();
}

function aiNewSync() {
    const form = document.getElementById('aiNewForm');
    const server = aiServer() || {};
    const l = server.launch || (!ai.data ? { available: false, reason: 'Still reading this server. Try again in a moment.' } : server.ok === false
        ? { available: false, reason: `${server.name || 'This server'} did not answer: ${server.error || 'no answer from its ATS'}` }
        : { available: false, reason: 'Update ATS on this server to start sessions from here.' });
    const chosen = form.querySelector('input[name="tool"]:checked');
    for (const input of form.querySelectorAll('input[name="tool"]')) {
        const ok = !!(l.available && l.tools && l.tools[input.value]);
        input.disabled = !ok;
        const note = input.closest('.ai-pick').querySelector('small');
        if (note) note.textContent = l.available && !ok ? 'not installed' : '';
        input.closest('.ai-pick').title = ok || !l.available ? '' : `${AI_TOOL[input.value]} was not found for ${l.user || 'the session user'} on this server`;
    }
    if (chosen && chosen.disabled) { const other = form.querySelector('input[name="tool"]:not(:disabled)'); if (other) other.checked = true; }
    const cwds = [...new Set(((ai.data && ai.data.sessions) || []).filter(s => s.cwd).map(s => s.cwd))].slice(0, 20);
    vwSet('aiNewCwds', cwds.map(c => `<option value="${esc(c)}"></option>`).join(''));
    form.elements.cwd.placeholder = l.home || '/home/you/project';
    vwSet('aiNewWhere', `On <b>${esc(aiServerName())}</b>` + (l.available
        ? ` as <b>${esc(l.user || 'the session user')}</b>. ${l.persistent ? 'It runs outside the Monitor and ATS, so it keeps going until you end it here.' : 'ATS keeps it running in tmux until you end it here.'}`
        : '. Change the server in Target server at the top.'));
    const block = document.getElementById('aiNewBlock');
    if (block) {
        block.hidden = !!l.available;
        const steps = aiFixSteps(l);
        block.innerHTML = l.available ? '' : `<b>Sessions can't be started here yet.</b><p>${esc(l.reason || 'This server cannot start sessions.')}</p>`
            + (steps.length ? `<ol>${steps.map(x => `<li>${x}</li>`).join('')}</ol>` : '');
    }
    const tools = document.getElementById('aiNewTools'); if (tools) tools.hidden = !l.available;
    for (const name of ['cwd', 'resume']) { const el = form.elements[name]; if (el) el.closest('label').hidden = !l.available; }
    const go = document.getElementById('aiNewGo');
    go.hidden = !l.available;
    go.disabled = !l.available || !form.querySelector('input[name="tool"]:checked:not(:disabled)');
}

function aiOpenNew(opts = {}) {
    const dialog = document.getElementById('aiNewDialog');
    if (!dialog) return;
    document.getElementById('aiNewErr').hidden = true;
    aiNewFill(opts);
    document.getElementById('aiDialog')?.close();
    dialog.showModal();
    if (aiCanLaunch() && !window.matchMedia('(pointer: coarse)').matches) document.getElementById('aiNewCwd').focus();
}

async function aiStart(e) {
    e.preventDefault();
    if (ai.starting) return;
    const form = e.target, err = document.getElementById('aiNewErr'), go = document.getElementById('aiNewGo');
    const server = (aiServer() || {}).id || (window.atsTarget || {}).id;
    const tool = (form.querySelector('input[name="tool"]:checked') || {}).value;
    const cwd = form.elements.cwd.value.trim(), resume = form.elements.resume.value.trim();
    err.hidden = true;
    if (!tool) { err.textContent = 'Pick Claude Code, Codex or Antigravity.'; err.hidden = false; return; }
    if (cwd && !cwd.startsWith('/')) { err.textContent = 'The folder must be an absolute path, like /home/you/project.'; err.hidden = false; return; }
    ai.starting = true; go.disabled = true; go.textContent = 'Starting…';
    // size the session like the terminal it opens in, so the first screen is drawn right
    const t = typeof term !== 'undefined' ? term : null;
    try {
        const r = await aiPost('/api/ai-sessions/start', { server, tool, cwd, resume, rows: (t && t.rows) || 40, cols: (t && t.cols) || 120 });
        if (!r.ok) { err.textContent = String(r.error).startsWith(AI_TOOL[tool]) ? r.error : `${AI_TOOL[tool]} did not start. ${r.error}`; err.hidden = false; return; }
        aiAttach({ server_id: r.server_id || server, server_name: r.server_name, tool: r.tool || tool }, r.name);
        setTimeout(() => fetchAiSessions(true), 1500);
    } finally {
        ai.starting = false; go.textContent = 'Start and open'; go.disabled = false;
    }
}

function aiSetRange(range) {
    ai.range = range;
    try { localStorage.setItem('ats.aiRange', String(range)); } catch (_) { /* optional */ }
    document.querySelectorAll('[data-ai-range]').forEach(x => { const on = Number(x.dataset.aiRange) === range; x.classList.toggle('active', on); x.setAttribute('aria-pressed', String(on)); });
    if (ai.data) renderAiUsage();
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
        if (resume) { const s = aiFind(resume.dataset.aiResume); if (s) aiOpenNew({ tool: s.tool, cwd: s.cwd, resume: s.id }); return true; }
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
        if (row) openAiSession(row.dataset.aiKey);
    });
    document.getElementById('aiFilter')?.addEventListener('input', e => { ai.query = e.target.value.trim().toLowerCase(); renderAiSessions(); });
    document.querySelectorAll('[data-ai-tool]').forEach(b => b.addEventListener('click', () => {
        ai.tool = b.dataset.aiTool;
        document.querySelectorAll('[data-ai-tool]').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-pressed', String(on)); });
        renderAiSessions();
    }));
    document.querySelectorAll('[data-ai-range]').forEach(b => b.addEventListener('click', () => aiSetRange(Number(b.dataset.aiRange))));
    aiSetRange(ai.range);
    document.getElementById('aiMore')?.addEventListener('click', () => { ai.limit = Math.min(1000, ai.limit + 200); fetchAiSessions(true); });
    document.getElementById('aiNewBtn')?.addEventListener('click', () => aiOpenNew());
    const nd = document.getElementById('aiNewDialog');
    nd?.addEventListener('click', e => { if (e.target === nd || e.target.closest('[data-close]')) nd.close(); });
    document.getElementById('aiNewTools')?.addEventListener('change', aiNewSync);
    document.getElementById('aiNewForm')?.addEventListener('submit', aiStart);
    // A reload that lands on this tab (switching server, or a saved tab) has already run refreshActive before this file loaded.
    if (typeof activeTab !== 'undefined' && activeTab === 'ai') fetchAiSessions(true);
})();
