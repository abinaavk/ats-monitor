'use strict';
/* AI Sessions tab: Claude Code, Codex and Antigravity (agy) sessions on the server picked in the Monitor's "Target server"
   switcher (servers.js; switching reloads the page). That server's ATS reads its own session files and token use and reports
   them; ATS can also start a session in tmux that keeps running until it is ended here.
   Loaded after main.js and views.js; uses api(), tabFailure(), stamp(), esc(), vwAgo(), vwStamp(), vwBytes(), vwHighlight(), vwSet()
   and main.js's window.atsOpenAiTerminal(). */

const ai = { data: null, tool: 'all', query: '', limit: 200, busy: false, open: null, starting: false, range: 7, pick: null, resuming: new Set(), bulk: null };
const AI_TOOL = { claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' };
const AI_TOOLS = ['claude', 'codex', 'agy'];
const AI_RESUME = { claude: id => 'claude --resume ' + id, codex: id => 'codex resume ' + id, agy: id => 'agy --conversation ' + id };
const AI_STATUS = { running: ['ok', 'Running'], idle: ['warn', 'Open, idle'], ended: ['', 'Ended'] };

try { const r = Number(localStorage.getItem('ats.aiRange')); ai.range = [1, 7, 30, 365].includes(r) ? r : 7; } catch (_) { /* a convenience only */ }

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

// A finished session with an id, on a server whose ATS can start that tool: one click starts it again in its folder.
function aiCanResume(s) { return !!(s.id && s.status === 'ended' && !s.managed && aiCanLaunch(s.tool)); }

function aiRow(s) {
    const [tone, label] = AI_STATUS[s.status] || AI_STATUS.ended;
    const q = ai.query, p = s.process, m = s.managed;
    const total = aiTokTotal(s.tokens), ctx = aiContext(s);
    const when = p || m ? label : vwAgo(s.updated);
    const sub = [total ? aiTok(total) + ' tokens' : '', ctx != null ? ctx + '% context' : '', !total && !p && !m ? vwBytes(s.size) : '']
        .filter(Boolean).join(' · ');
    const busy = ai.resuming.has(s.key);
    const actions = m ? `<span class="ai-acts">
            <button type="button" class="term-btn term-btn-primary ai-act-open" data-ai-attach="${esc(s.key)}">Open</button>
            <button type="button" class="term-btn mg-del" data-ai-stop="${esc(s.key)}" aria-label="End this session">End</button>
          </span>` : aiCanResume(s) ? `<span class="ai-acts">
            <button type="button" class="term-btn ai-act-resume" data-ai-go="${esc(s.key)}"${busy ? ' disabled' : ''} aria-label="Resume ${esc(s.title)}">${busy ? 'Starting…' : 'Resume'}</button>
          </span>` : '';
    return `<div class="ai-row${m ? ' managed' : ''}${s.interrupted ? ' cut' : ''}">
        <button type="button" class="ai-hit" data-ai-key="${esc(s.key)}">
          <span class="vw-dot ${tone}" aria-hidden="true"></span>
          <span class="ai-main">
            <span class="ai-title">${vwHighlight(s.title, q)}</span>
            <span class="ai-meta"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span>${s.interrupted ? '<span class="ai-cut-tag" title="It was working when the server restarted">cut off</span>' : ''}${m ? '<span class="ai-ats" title="Started from the Monitor; ATS keeps it running">kept alive</span>' : ''}<span class="ai-folder" title="${esc(s.cwd)}">${vwHighlight(s.project || s.cwd || 'unknown folder', q)}</span>${s.branch ? `<span class="ai-branch">${esc(s.branch)}</span>` : ''}<span class="sr-only">, ${esc(label)}</span></span>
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
    const today = aiDayKey(aiNow()), now = Number(t.today) || 0;
    if (now > ((out[today] || {}).total || 0)) out[today] = Object.assign({}, out[today], { day: today, total: now });
    return out;
}

function aiPeriodSum(hist, from, to) {
    const sum = { total: 0, claude: 0, codex: 0, agy: 0, days: 0 };
    for (const [day, v] of Object.entries(hist)) {
        if (day < from || day > to) continue;
        for (const k of ['total', 'claude', 'codex', 'agy']) sum[k] += Number(v[k]) || 0;
        if (Number(v.total)) sum.days++;
    }
    return sum;
}

function aiDateOf(key) { const [y, m, d] = key.split('-').map(Number); return new Date(y, m - 1, d || 1); }
function aiShift(days) { const n = aiNow(); return aiDayKey(new Date(n.getFullYear(), n.getMonth(), n.getDate() + days)); }

// The chosen period and the one just before it, as day keys.
function aiPeriod(range) {
    const now = aiNow(), to = aiDayKey(now);
    if (range === 365) return { from: aiDayKey(new Date(now.getFullYear(), now.getMonth() - 11, 1)), to, label: 'in the last 12 months' };
    if (range === 1) return { from: to, to, prevFrom: aiShift(-1), prevTo: aiShift(-1), label: 'today', prevLabel: 'yesterday' };
    return { from: aiShift(1 - range), to, prevFrom: aiShift(1 - 2 * range), prevTo: aiShift(-range),
             label: `in the last ${range} days`, prevLabel: `the ${range} days before` };
}

// One bar a day for 7 or 30 days, one a month for the year, and for Today the last 7 days with today picked.
function aiBars(hist, range) {
    const now = aiNow(), bars = [];
    if (range === 365) {
        for (let i = 11; i >= 0; i--) {
            const m = new Date(now.getFullYear(), now.getMonth() - i, 1);
            const key = aiDayKey(m).slice(0, 7);
            const sum = aiPeriodSum(hist, key + '-01', aiDayKey(new Date(m.getFullYear(), m.getMonth() + 1, 0)));
            bars.push(Object.assign(sum, { label: m.toLocaleDateString('en-GB', { month: 'narrow' }),
                title: m.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }) + (i === 0 ? ' so far' : ''), now: i === 0, tick: true }));
        }
        return bars;
    }
    const n = range === 1 ? 7 : range;
    for (let i = n - 1; i >= 0; i--) {
        const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
        const v = hist[aiDayKey(d)] || {};
        const sum = { total: Number(v.total) || 0, claude: Number(v.claude) || 0, codex: Number(v.codex) || 0, agy: Number(v.agy) || 0 };
        const label = n <= 7 ? d.toLocaleDateString('en-GB', { weekday: 'short' }).slice(0, 2) : String(d.getDate());
        bars.push(Object.assign(sum, { label, now: i === 0, tick: n <= 7 || i % 5 === 0,
            title: i === 0 ? 'Today' : i === 1 ? 'Yesterday' : d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) }));
    }
    return bars;
}

// The pieces of one bar or total by tool; whatever an older ATS could not split shows as "other".
function aiParts(v) {
    const parts = AI_TOOLS.filter(t => v[t]).map(t => [t, v[t]]);
    const rest = (v.total || 0) - parts.reduce((n, [, x]) => n + x, 0);
    if (rest > 0) parts.push(['other', rest]);
    return parts;
}
function aiPartsText(v) {
    const parts = aiParts(v);
    if (parts.length < 2 && !(parts[0] && parts[0][0] !== 'other')) return '';
    return parts.map(([t, x]) => `<span class="ai-sel-p"><i class="${t}" aria-hidden="true"></i>${esc(AI_TOOL[t] || 'Other')} <b>${esc(aiTok(x))}</b></span>`).join('');
}

function aiSel(bars) {
    const b = bars[ai.pick] || bars[bars.length - 1];
    if (!b) return '';
    return `<span class="ai-sel-t">${esc(b.title)}</span><b class="ai-sel-n">${esc(aiTok(b.total))}</b>${aiPartsText(b) || '<span class="vw-muted">tokens</span>'}`;
}

function aiStat(name, value, sub) {
    return `<div class="ai-stat"><span class="ai-stat-l">${esc(name)}</span><b>${esc(value)}</b>${sub ? `<span class="vw-muted">${esc(sub)}</span>` : ''}</div>`;
}

// The sessions with the most tokens among those active in the period. A session's count is its whole life, so a long one started earlier counts in full.
function aiTop(from) {
    const list = ((ai.data && ai.data.sessions) || []).filter(s => {
        const d = vwDate(s.updated);
        return d && aiDayKey(d) >= from && aiTokTotal(s.tokens) > 0;
    }).sort((a, b) => aiTokTotal(b.tokens) - aiTokTotal(a.tokens)).slice(0, 5);
    if (!list.length) return '<p class="vw-muted ai-top-none">No sessions with token counts in this period.</p>';
    const max = aiTokTotal(list[0].tokens) || 1;
    return list.map(s => {
        const n = aiTokTotal(s.tokens);
        return `<button type="button" class="ai-top-row" data-ai-key="${esc(s.key)}">
            <span class="ai-top-t"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span><span class="ai-top-name">${esc(s.title || s.project || 'Untitled')}</span></span>
            <b>${esc(aiTok(n))}</b>
            <span class="ai-top-m"><span class="${esc(s.tool)}" style="width:${Math.max(2, Math.round(n / max * 100))}%"></span></span>
            <span class="ai-top-s vw-muted">${esc([s.project || '', vwAgo(s.updated)].filter(Boolean).join(' · '))}</span>
          </button>`;
    }).join('');
}

function renderAiUsage() {
    const hist = aiHistory(), range = ai.range;
    const now = aiNow(), today = aiDayKey(now);
    const per = aiPeriod(range);
    const span = aiPeriodSum(hist, per.from, per.to);
    const month = aiPeriodSum(hist, today.slice(0, 8) + '01', today);

    vwSet('aiTokMonth', esc(aiTok(month.total)));
    vwSet('aiTokMonthSub', esc(now.toLocaleDateString('en-GB', { month: 'long' }) + ' so far'));

    vwSet('aiUsageSum', esc(aiTok(span.total)) + ' <small>tokens</small>');
    vwSet('aiUsageWhen', esc(per.label));

    // change from the period before, when there is one to compare with
    const delta = document.getElementById('aiUsageDelta');
    if (delta) {
        const prev = per.prevFrom ? aiPeriodSum(hist, per.prevFrom, per.prevTo).total : 0;
        const show = !!(per.prevFrom && prev && span.total);
        delta.hidden = !show;
        if (show) {
            const pct = Math.round((span.total - prev) / prev * 100);
            delta.className = 'ai-delta ' + (pct > 0 ? 'up' : pct < 0 ? 'down' : '');
            delta.textContent = `${pct > 0 ? '+' : ''}${pct}% vs ${per.prevLabel}`;
            delta.title = `${vwNum(prev)} tokens ${per.prevLabel}`;
        }
    }

    // a few numbers that say more than the total alone
    const bars = aiBars(hist, range);
    const busiest = bars.reduce((a, b) => (b.total > (a ? a.total : 0) ? b : a), null);
    let stats = '';
    if (range === 1) {
        const y = aiPeriodSum(hist, aiShift(-1), aiShift(-1)).total;
        const week = aiPeriodSum(hist, aiShift(-7), aiShift(-1));
        stats = aiStat('Yesterday', aiTok(y)) + aiStat('Per day', aiTok(Math.round(week.total / 7)), '7-day average')
              + aiStat('Sessions', String(((ai.data && ai.data.sessions) || []).filter(s => { const d = vwDate(s.updated); return d && aiDayKey(d) === today; }).length), 'active today');
    } else if (range === 365) {
        const months = bars.filter(b => b.total).length;
        stats = aiStat('Per month', aiTok(months ? Math.round(span.total / months) : 0), months ? `average of ${months}` : '')
              + aiStat('Busiest month', busiest ? aiTok(busiest.total) : '—', busiest ? busiest.title.replace(' so far', '') : '')
              + aiStat('Days used', String(span.days), 'in 12 months');
    } else {
        stats = aiStat('Per day', aiTok(Math.round(span.total / range)), 'average')
              + aiStat('Busiest day', busiest ? aiTok(busiest.total) : '—', busiest ? busiest.title : '')
              + aiStat('Days used', `${span.days} of ${range}`);
    }
    vwSet('aiStats', stats);

    // the chart: bars split by tool, tap or hover one to see it
    const max = Math.max(0, ...bars.map(b => b.total));
    if (ai.pick == null || ai.pick >= bars.length) ai.pick = bars.length - 1;
    const chart = document.getElementById('aiChart');
    if (chart) {
        chart.style.setProperty('--ai-bars', bars.length);
        chart.classList.toggle('dense', bars.length > 14);
        chart.setAttribute('aria-label', `Tokens used ${range === 365 ? 'each month' : 'each day'}`);
    }
    vwSet('aiChart', bars.map((b, i) => {
        const h = max ? Math.max(b.total ? 3 : 0, b.total / max * 100) : 0;
        const segs = aiParts(b).map(([t, x]) => `<span class="${t}" style="flex:${x}"></span>`).join('');
        return `<button type="button" class="ai-bar${b.now ? ' today' : ''}${i === ai.pick ? ' picked' : ''}" data-ai-bar="${i}"
              aria-pressed="${i === ai.pick}" aria-label="${esc(b.title)}: ${esc(vwNum(b.total))} tokens">
            <span class="ai-bar-c"><span class="ai-bar-s" style="height:${h.toFixed(1)}%">${segs}</span></span>
          </button>`;
    }).join(''));
    vwSet('aiChartAxis', bars.map((b, i) => `<span class="${b.now ? 'now' : ''}${i === ai.pick ? ' picked' : ''}">${b.tick ? esc(b.label) : ''}</span>`).join(''));
    const axis = document.getElementById('aiChartAxis');
    if (axis) axis.style.setProperty('--ai-bars', bars.length);
    vwSet('aiSel', aiSel(bars));

    // by tool, for the whole period
    const tools = aiParts(span);
    const known = tools.reduce((n, [, x]) => n + x, 0);
    const split = tools.some(([t]) => t !== 'other');
    vwSet('aiByTool', tools.length && !split ? '<p class="vw-muted ai-top-none">This ATS does not split tokens by tool. Update ATS on this server to see it.</p>'
        : tools.length ? tools.map(([t, x]) => {
        const pct = known ? Math.round(x / known * 100) : 0;
        return `<div class="ai-tool-row"><span class="ai-tool ${t}">${esc(AI_TOOL[t] || 'Other')}</span>
            <span class="ai-tool-m"><span class="${t}" style="width:${Math.max(pct, 1)}%"></span></span>
            <b>${esc(aiTok(x))}</b><span class="vw-muted">${pct || '<1'}%</span></div>`;
    }).join('') : '<p class="vw-muted ai-top-none">No tokens used in this period.</p>');

    vwSet('aiTopWhen', esc(range === 1 ? 'today' : range === 365 ? 'this year' : `last ${range} days`));
    vwSet('aiTop', aiTop(per.from));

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

function aiPickBar(i) {
    ai.pick = i;
    document.querySelectorAll('#aiChart .ai-bar').forEach((b, j) => { b.classList.toggle('picked', j === i); b.setAttribute('aria-pressed', String(j === i)); });
    document.querySelectorAll('#aiChartAxis span').forEach((s, j) => s.classList.toggle('picked', j === i));
    vwSet('aiSel', aiSel(aiBars(aiHistory(), ai.range)));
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

    renderAiCut(server, sessions);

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

// The sessions a restart cut off: ATS marks ended sessions last written in the hour before the server started. One
// that is resumed is written to again, so it drops out; Dismiss hides the banner for this restart on every device.
function aiCutList(sessions) { return sessions.filter(s => s.interrupted && s.status === 'ended' && s.id); }

function renderAiCut(server, sessions) {
    const box = document.getElementById('aiCut');
    if (!box) return;
    const list = server && server.ok && server.booted && !server.interrupted_dismissed ? aiCutList(sessions) : [];
    box.hidden = !list.length;
    if (!list.length) { box.innerHTML = ''; return; }
    const can = list.filter(aiCanResume), n = list.length;
    const names = list.slice(0, 3).map(s => `<li>${esc(s.title)}</li>`).join('') + (n > 3 ? `<li class="vw-muted">and ${n - 3} more</li>` : '');
    const bulk = ai.bulk ? `Resuming ${ai.bulk.done + 1} of ${ai.bulk.total}…` : can.length > 1 ? `Resume all ${can.length}` : 'Resume';
    box.innerHTML = `<div class="ai-cut-text">
          <b>${esc(server.name)} restarted ${esc(vwAgo(server.booted))}</b>
          <span>${n === 1 ? 'One session was' : `${n} sessions were`} working just before and got cut off.</span>
          <ul class="ai-cut-list">${names}</ul>
          ${!can.length ? `<span class="vw-muted">${esc(((server.launch || {}).reason) || 'Sessions cannot be started on this server from here.')}</span>` : ''}
        </div>
        <div class="ai-cut-acts">
          ${can.length ? `<button type="button" class="term-btn term-btn-primary" id="aiCutAll"${ai.bulk ? ' disabled' : ''}>${esc(bulk)}</button>` : ''}
          <button type="button" class="term-btn" id="aiCutHide"${ai.bulk ? ' disabled' : ''}>Dismiss</button>
        </div>`;
}

// Start a finished session again in a new ATS session (claude --resume / codex resume / agy --conversation) in its folder.
// open: show its terminal once it has started. Returns ATS's answer ({ok, name, error}).
async function aiResume(s, open) {
    if (ai.resuming.has(s.key)) return { ok: false, error: 'Already starting' };
    ai.resuming.add(s.key);
    if (open) renderAiSessions();
    const t = typeof term !== 'undefined' ? term : null;
    try {
        const r = await aiPost('/api/ai-sessions/start', { server: s.server_id, tool: s.tool, cwd: s.cwd || '', resume: s.id,
            rows: (t && t.rows) || 40, cols: (t && t.cols) || 120 });
        if (r.ok && open) aiAttach({ server_id: r.server_id || s.server_id, server_name: r.server_name || s.server_name, tool: r.tool || s.tool }, r.name);
        return r;
    } finally {
        ai.resuming.delete(s.key);
        if (open) renderAiSessions();
    }
}

// What resuming costs: the tool sends the whole conversation again with the first reply, so that reply reads about as
// many tokens as the session's context held at its last reply (the prompt cache has usually expired by then).
function aiResumeCost(list) {
    const known = list.filter(s => Number(s.context) > 0);
    const sum = known.reduce((n, s) => n + Number(s.context), 0);
    const rows = list.map(s => {
        const pct = aiContext(s);
        const size = Number(s.context) > 0 ? `${aiTok(s.context)} tokens${pct != null ? ` · ${pct}% full` : ''}` : 'size unknown';
        return `<li><span class="ai-rc-t" title="${esc(s.title)}">${esc(s.title)}</span><span class="ai-rc-n${pct != null && pct >= 85 ? ' bad' : ''}">${esc(size)}</span></li>`;
    }).join('');
    const full = list.filter(s => (aiContext(s) || 0) >= 85).length;
    return { sum, known: known.length, html: `<ul class="ai-rc">${rows}</ul>`
        + (full ? `<p>${full === 1 && list.length === 1 ? 'This conversation is' : `${full} of these are`} nearly full, so ${AI_TOOL[list[0].tool] || 'the tool'} may summarise (compact) ${full === 1 ? 'it' : 'them'} soon after resuming.</p>` : '') };
}

// Ask before resuming, with what it costs. Resolves true to go ahead.
async function aiConfirmResume(list) {
    const cost = aiResumeCost(list), one = list.length === 1;
    const amount = cost.sum ? `about <b>${esc(aiTok(cost.sum))} tokens</b>` : 'an unknown number of tokens';
    const partial = cost.sum && cost.known < list.length ? ` (${list.length - cost.known} of them could not be measured)` : '';
    const body = `<p>Resuming sends ${one ? 'the whole conversation' : 'each whole conversation'} again with the first reply: ${amount}${partial}${one ? '' : ' in all'}, before you type anything new.</p>`
        + cost.html
        + `<p>${one ? 'It starts' : 'They start one after another'} on <b>${esc(list[0].server_name || aiServerName())}</b>${one ? ' and its terminal opens' : ' and show up under Active now'}. Each open session also uses memory on the server.</p>`;
    const ask = window.confirmDlg || (o => Promise.resolve(confirm(o.title)));
    return !!(await ask({ title: one ? 'Resume this session?' : `Resume ${list.length} sessions?`, body,
        confirm: one ? `Resume${cost.sum ? ' · ' + aiTok(cost.sum) + ' tokens' : ''}` : `Resume all ${list.length}${cost.sum ? ' · ' + aiTok(cost.sum) + ' tokens' : ''}` }));
}

async function aiResumeOne(s) {
    if (ai.resuming.has(s.key) || !await aiConfirmResume([s])) return;
    const r = await aiResume(s, true);
    if (r.ok) { setTimeout(() => fetchAiSessions(true), 1500); return; }
    if (r.error === 'Already starting') return;
    // show why in the New session form, filled in, so it can be fixed (another folder, say) and tried again
    aiOpenNew({ tool: s.tool, cwd: s.cwd, resume: s.id });
    const err = document.getElementById('aiNewErr');
    if (err) { err.textContent = String(r.error).startsWith(AI_TOOL[s.tool]) ? r.error : `${AI_TOOL[s.tool]} did not resume. ${r.error}`; err.hidden = false; }
}

// Resume all: one after another (each start runs the tool, so not all at once), without opening each terminal; they appear
// under Active now. A failure is named at the end and the rest still start.
async function aiResumeAll() {
    if (ai.bulk) return;
    const server = aiServer();
    const list = aiCutList((ai.data && ai.data.sessions) || []).filter(aiCanResume);
    if (!list.length || !server) return;
    if (!await aiConfirmResume(list)) return;
    ai.bulk = { done: 0, total: list.length };
    const failed = [];
    try {
        for (const s of list) {
            renderAiSessions();
            const r = await aiResume(s, false);
            if (!r.ok) failed.push(`${s.title}: ${r.error}`);
            ai.bulk.done += 1;
        }
    } finally {
        ai.bulk = null;
    }
    await fetchAiSessions(true);
    if (failed.length) alert(`${failed.length} of ${list.length} did not start:\n\n${failed.join('\n')}`);
}

async function aiHideCut() {
    const server = aiServer();
    if (!server || !server.booted) return;
    server.interrupted_dismissed = true;          // hide it now; the server keeps it for every other device
    renderAiSessions();
    const r = await aiPost('/api/ai-sessions/interrupted/dismiss', { server: server.id, booted: server.booted });
    if (!r.ok) { server.interrupted_dismissed = false; renderAiSessions(); alert(r.error); }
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
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-go="${esc(s.key)}">Resume</button>`);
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
    // With nothing to start, the header's Cancel is the only way out: a second Cancel under the notice was a duplicate.
    const footer = go.closest('.dk-form-actions'); if (footer) footer.hidden = !l.available;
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
    ai.pick = null;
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
        const go = e.target.closest('[data-ai-go]');
        if (go) { const s = aiFind(go.dataset.aiGo); if (s) { document.getElementById('aiDialog')?.close(); aiResumeOne(s); } return true; }
        if (e.target.closest('#aiCutAll')) { aiResumeAll(); return true; }
        if (e.target.closest('#aiCutHide')) { aiHideCut(); return true; }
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
        const bar = e.target.closest('[data-ai-bar]');
        if (bar) { aiPickBar(Number(bar.dataset.aiBar)); return; }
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
    // on a PC, pointing at a bar shows it too
    document.getElementById('aiChart')?.addEventListener('mouseover', e => {
        const bar = e.target.closest('[data-ai-bar]');
        if (bar && window.matchMedia('(hover: hover)').matches && Number(bar.dataset.aiBar) !== ai.pick) aiPickBar(Number(bar.dataset.aiBar));
    });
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
