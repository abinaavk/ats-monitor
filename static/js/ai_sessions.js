'use strict';
/* AI Sessions tab: Claude Code, Codex and Antigravity (agy) sessions on the server picked in the Monitor's "Target server"
   switcher (servers.js; switching reloads the page). That server's ATS reads its own session files and token use and reports
   them; ATS can also start a session in tmux that keeps running until it is ended here.
   Loaded after main.js and views.js; uses api(), tabFailure(), stamp(), esc(), vwAgo(), vwStamp(), vwBytes(), vwHighlight(), vwSet()
   and main.js's window.atsOpenAiTerminal(). */

const ai = { data: null, tool: 'all', query: '', limit: 200, busy: false, open: null, starting: false, range: 7, pick: null, resuming: new Set(), bulk: null,
             metric: 'total', show: 'all', sort: 'new', selecting: false, selected: new Set(), menu: null, expanded: new Set(),
             drafts: {}, sending: new Set(), sent: {} };
const AI_TOOL = { claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' };
const AI_TOOLS = ['claude', 'codex', 'agy'];
const AI_RESUME = { claude: id => 'claude --resume ' + id, codex: id => 'codex resume ' + id, agy: id => 'agy --conversation ' + id };
const AI_STATUS = { running: ['ok', 'Running'], idle: ['warn', 'Waiting for you'], ended: ['', 'Ended'] };
const AI_DAY_ROWS = 10;          // rows shown per day in History until "Show more"
const AI_FLAT_ROWS = 30;         // rows shown when History is sorted by something other than time

try {
    const r = Number(localStorage.getItem('ats.aiRange')); ai.range = [1, 7, 30, 365].includes(r) ? r : 7;
    const m = localStorage.getItem('ats.aiMeasure'); ai.metric = ['cost', 'fresh', 'total'].includes(m) ? m : 'total';
    const o = localStorage.getItem('ats.aiSort'); ai.sort = ['new', 'cost', 'tokens', 'long'].includes(o) ? o : 'new';
} catch (_) { /* a convenience only */ }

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
        aiWatch(data);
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
// Money at API list prices (ATS estimates it per reply from each model's price); a subscription is billed differently.
function aiMoney(n) {
    n = Number(n) || 0;
    if (!n) return '$0';
    if (n < 0.01) return '<$0.01';
    return n < 100 ? '$' + n.toFixed(2) : '$' + Math.round(n).toLocaleString('en-US');
}
function aiFamily(m) { const k = String(m || ''); return ['fable', 'mythos', 'opus', 'sonnet', 'haiku'].find(f => k.includes(f)) || 'other'; }
function aiModelName(m) {
    const x = /claude-(fable|mythos|opus|sonnet|haiku)-(\d+)(?:-(\d+))?/.exec(String(m || ''));
    return x ? x[1][0].toUpperCase() + x[1].slice(1) + ' ' + x[2] + (x[3] ? '.' + x[3] : '') : (!m || m === 'unknown' ? 'Other' : String(m).slice(0, 30));
}
// The measure picked above the chart: estimated cost, new tokens (cache reads left out) or every token.
function aiVal(v) { return ai.metric === 'cost' ? Number(v.cost) || 0 : ai.metric === 'fresh' ? Number(v.fresh) || 0 : Number(v.total) || 0; }
function aiFmt(n) { return ai.metric === 'cost' ? aiMoney(n) : aiTok(Math.round(Number(n) || 0)); }
function aiUnit() { return ai.metric === 'cost' ? 'at API prices' : ai.metric === 'fresh' ? 'new tokens' : 'tokens'; }
function aiSessVal(s) { return ai.metric === 'cost' ? Number(s.cost) || 0 : ai.metric === 'fresh' ? Number(s.fresh) || 0 : aiTokTotal(s.tokens); }
function aiHomeFolder(cwd) { return /^\/(root|home\/[^/]+)\/?$/.test(cwd || ''); }
function aiLong(s) { const a = vwDate(s.started), b = vwDate(s.updated); return a && b ? b - a : 0; }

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

// The name a terminal opens a running session by: one ATS keeps, or 'pid-<pid>' for one in another tmux; null otherwise.
function aiOpenName(s) { return (s.managed && s.managed.name) || (s.status !== 'ended' && s.process && s.process.attach) || null; }
function aiLaunch() { return (aiServer() || {}).launch || {}; }
function aiCanSend(s) { return !!(aiLaunch().send && aiOpenName(s)); }
function aiCanAdopt(s) { return !!(aiLaunch().adopt && s.status !== 'ended' && !aiOpenName(s) && s.id && s.process && !s.process.headless && aiCanLaunch(s.tool)); }

const AI_VERBS = { Bash: 'Running', shell: 'Running', exec_command: 'Running', Read: 'Reading', Edit: 'Editing', MultiEdit: 'Editing',
    Write: 'Writing', apply_patch: 'Editing', Grep: 'Searching', Glob: 'Finding files', WebFetch: 'Reading the web', WebSearch: 'Searching the web',
    Task: 'Running a helper agent', Agent: 'Running a helper agent', TodoWrite: 'Updating its plan', NotebookEdit: 'Editing a notebook' };
function aiDoing(d) {
    if (!d) return '';
    if (d.tool === 'thinking') return '<i>Thinking…</i>';
    const verb = AI_VERBS[d.tool] || (String(d.tool).startsWith('mcp__') ? 'Using ' + String(d.tool).split('__')[1] : 'Using ' + d.tool);
    return `<b>${esc(verb)}</b>${d.detail ? ` <code>${esc(d.detail)}</code>` : ''}`;
}

function aiRow(s) {
    const [tone, label] = AI_STATUS[s.status] || AI_STATUS.ended;
    const q = ai.query, p = s.process, m = s.managed, open = s.status !== 'ended';
    const total = aiTokTotal(s.tokens), ctx = aiContext(s), mem = p && (p.tree_rss || p.rss);
    const when = open ? label : vwAgo(s.updated);
    // open: its memory, cost and how full its context is; finished: what it cost and used
    const sub = (open ? [mem ? vwBytes(mem) : '', total ? aiTok(total) + ' tokens' : '', ctx != null ? ctx + '% context' : '']
                      : [total ? aiTok(total) + ' tokens' : '', s.cost > 0 ? aiMoney(s.cost) : '', !total && !p && !m ? vwBytes(s.size) : ''])
        .filter(Boolean).join(' · ');
    const memTitle = p && p.tree_top && p.tree_top.length ? `Memory with its helpers: ${p.tree_top.map(t => `${t.name} ${vwBytes(t.rss)}`).join(', ')}` : '';
    const pick = ai.selecting && !open, picked = ai.selected.has(s.key), key = esc(s.key);
    const more = s.id && !pick ? `<button type="button" class="term-btn ai-more-btn" data-ai-menu="${key}" aria-expanded="${ai.menu === s.key}" aria-label="More for ${esc(s.title)}" title="Rename, hide, copy">⋯</button>` : '';
    const busy = ai.resuming.has(s.key);
    let acts = '';
    if (pick) acts = '';
    else if (m) acts = `<button type="button" class="term-btn term-btn-primary ai-act-open" data-ai-attach="${key}">Open</button>
            <button type="button" class="term-btn mg-del" data-ai-stop="${key}" aria-label="End this session">End</button>`;
    else if (open && aiOpenName(s)) acts = `<button type="button" class="term-btn term-btn-primary ai-act-open" data-ai-attach="${key}" title="Opens the tmux it already runs in">Open</button>`;
    else if (aiCanAdopt(s)) acts = `<button type="button" class="term-btn ai-act-adopt" data-ai-adopt="${key}" title="It runs in a terminal outside tmux: move it into a session ATS keeps">Move to ATS</button>`;
    else if (aiCanResume(s)) acts = `<button type="button" class="term-btn ai-act-resume" data-ai-go="${key}"${busy ? ' disabled' : ''} aria-label="Resume ${esc(s.title)}">${busy ? 'Starting…' : 'Resume'}</button>`;
    const folder = s.cwd && !aiHomeFolder(s.cwd) ? `<span class="ai-folder" title="${esc(s.cwd)}">${vwHighlight(s.project || s.cwd, q)}</span>` : '';
    const branch = s.branch && s.branch !== 'HEAD' && folder ? `<span class="ai-branch">${esc(s.branch)}</span>` : '';
    const line = open && s.status === 'running' && s.doing ? `<span class="ai-doing">${aiDoing(s.doing)}</span>`
        : `<span class="ai-last">${vwHighlight(aiLast(s), q) || '<i>No messages yet</i>'}</span>`;
    const sent = ai.sent[s.key] && Date.now() - ai.sent[s.key] < 8000;
    const reply = !pick && s.status === 'idle' && aiCanSend(s) ? `<form class="ai-reply" data-ai-reply="${key}">
            <textarea class="filter-input" name="text" rows="1" maxlength="8000" placeholder="${sent ? 'Sent ✓' : `Reply to ${esc(AI_TOOL[s.tool] || 'it')}…`}"
              aria-label="Reply to ${esc(s.title)}" enterkeyhint="send">${esc(ai.drafts[s.key] || '')}</textarea>
            <button type="submit" class="term-btn term-btn-primary"${ai.sending.has(s.key) ? ' disabled' : ''}>${ai.sending.has(s.key) ? 'Sending…' : 'Send'}</button>
          </form>` : '';
    const menu = ai.menu === s.key && !pick ? `<div class="ai-menu" role="group" aria-label="More for ${esc(s.title)}">
            <button type="button" class="term-btn" data-ai-rename="${key}">Rename</button>
            <button type="button" class="term-btn" data-ai-hide="${key}">${s.hidden ? 'Unhide' : 'Hide'}</button>
            ${s.id && AI_RESUME[s.tool] ? `<button type="button" class="term-btn" data-ai-copy="${key}">Copy resume command</button>` : ''}
          </div>` : '';
    return `<div class="ai-row${m ? ' managed' : ''}${open ? ' open' : ''}${s.interrupted ? ' cut' : ''}${pick ? ' picking' : ''}${picked ? ' picked' : ''}${reply ? ' replying' : ''}">
        <button type="button" class="ai-hit" ${pick ? `data-ai-pick="${key}" aria-pressed="${picked}"` : `data-ai-key="${key}"`}>
          ${pick ? `<span class="ai-check" aria-hidden="true"></span>` : `<span class="vw-dot ${tone}" aria-hidden="true"></span>`}
          <span class="ai-main">
            <span class="ai-title">${vwHighlight(s.title, q)}</span>
            <span class="ai-meta"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span>${s.interrupted ? '<span class="ai-cut-tag" title="It was working when the server restarted">cut off</span>' : ''}${m ? '<span class="ai-ats" title="Started from the Monitor; ATS keeps it running">kept alive</span>' : open && p && p.attach ? '<span class="ai-ats ext" title="Started elsewhere, inside tmux">own tmux</span>' : ''}${s.hidden ? '<span class="ai-ats">hidden</span>' : ''}${folder}${branch}<span class="sr-only">, ${esc(label)}</span></span>
            ${line}
          </span>
          <span class="ai-right"><span class="ai-when" title="${esc(open ? label : vwStamp(s.updated))}">${esc(when)}</span>${sub ? `<span class="ai-sub" title="${esc(memTitle)}">${esc(sub)}</span>` : ''}</span>
        </button>${acts || more ? `<span class="ai-acts">${acts}${more}</span>` : ''}
        ${reply}${menu}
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
    const sum = { total: 0, claude: 0, codex: 0, agy: 0, cost: 0, fresh: 0, models: {}, days: 0 };
    for (const [day, v] of Object.entries(hist)) {
        if (day < from || day > to) continue;
        for (const k of ['total', 'claude', 'codex', 'agy', 'cost', 'fresh']) sum[k] += Number(v[k]) || 0;
        for (const [m, x] of Object.entries(v.models || {})) {
            const t = sum.models[m] || (sum.models[m] = { cost: 0, fresh: 0 });
            t.cost += Number(x && x.cost) || 0; t.fresh += Number(x && x.fresh) || 0;
        }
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
        const sum = aiPeriodSum(hist, aiDayKey(d), aiDayKey(d));
        const label = n <= 7 ? d.toLocaleDateString('en-GB', { weekday: 'short' }).slice(0, 2) : String(d.getDate());
        bars.push(Object.assign(sum, { label, now: i === 0, tick: n <= 7 || i % 5 === 0,
            title: i === 0 ? 'Today' : i === 1 ? 'Yesterday' : d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) }));
    }
    return bars;
}

// The pieces of one bar or total by tool; whatever an older ATS could not split shows as "other".
// [label, value, css class] pieces of a bar or a period: by model for cost and new tokens, by tool for all tokens.
function aiParts(v) {
    if (ai.metric !== 'total') {
        const byName = {};
        for (const [m, x] of Object.entries(v.models || {})) {
            const n = ai.metric === 'cost' ? Number(x.cost) || 0 : Number(x.fresh) || 0;
            if (!n) continue;
            const name = aiModelName(m);
            (byName[name] || (byName[name] = { n: 0, f: aiFamily(m) })).n += n;
        }
        const parts = Object.entries(byName).sort((a, b) => b[1].n - a[1].n).map(([name, x]) => [name, x.n, 'f-' + x.f]);
        const rest = aiVal(v) - parts.reduce((n, p) => n + p[1], 0);
        if (rest > (ai.metric === 'cost' ? 0.005 : 0)) parts.push(['Other', rest, 'other']);
        return parts;
    }
    const parts = AI_TOOLS.filter(t => v[t]).map(t => [AI_TOOL[t], v[t], t]);
    const rest = (v.total || 0) - parts.reduce((n, p) => n + p[1], 0);
    if (rest > 0) parts.push(['Other', rest, 'other']);
    return parts;
}
function aiPartsText(v) {
    const parts = aiParts(v);
    if (parts.length < 2 && !(parts[0] && parts[0][2] !== 'other')) return '';
    return parts.map(([label, x, cls]) => `<span class="ai-sel-p"><i class="${cls}" aria-hidden="true"></i>${esc(label)} <b>${esc(aiFmt(x))}</b></span>`).join('');
}

function aiSel(bars) {
    const b = bars[ai.pick] || bars[bars.length - 1];
    if (!b) return '';
    return `<span class="ai-sel-t">${esc(b.title)}</span><b class="ai-sel-n">${esc(aiFmt(aiVal(b)))}</b>${aiPartsText(b) || `<span class="vw-muted">${esc(aiUnit())}</span>`}`;
}

function aiStat(name, value, sub) {
    return `<div class="ai-stat"><span class="ai-stat-l">${esc(name)}</span><b>${esc(value)}</b>${sub ? `<span class="vw-muted">${esc(sub)}</span>` : ''}</div>`;
}

// The sessions with the most tokens among those active in the period. A session's count is its whole life, so a long one started earlier counts in full.
function aiTop(from) {
    const list = ((ai.data && ai.data.sessions) || []).filter(s => {
        const d = vwDate(s.updated);
        return d && !s.hidden && aiDayKey(d) >= from && aiSessVal(s) > 0;         // a session you hid stays out of the top list too
    }).sort((a, b) => aiSessVal(b) - aiSessVal(a)).slice(0, 5);
    if (!list.length) return `<p class="vw-muted ai-top-none">No sessions with ${ai.metric === 'cost' ? 'a known cost' : 'token counts'} in this period.</p>`;
    const max = aiSessVal(list[0]) || 1;
    return list.map(s => {
        const n = aiSessVal(s);
        return `<button type="button" class="ai-top-row" data-ai-key="${esc(s.key)}">
            <span class="ai-top-t"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span><span class="ai-top-name">${esc(s.title || s.project || 'Untitled')}</span></span>
            <b>${esc(aiFmt(n))}</b>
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

    // the two money tiles: estimated cost when ATS prices it, else tokens (an older ATS, or only unpriced models)
    const day = aiPeriodSum(hist, today, today);
    const priced = month.cost > 0 || day.cost > 0;
    const monthName = now.toLocaleDateString('en-GB', { month: 'long' });
    vwSet('aiTokToday', esc(aiTok(day.total)));
    vwSet('aiTokTodaySub', esc(priced ? `tokens · ${aiMoney(day.cost)} at API prices` : 'tokens, cache included'));
    vwSet('aiTokMonth', esc(aiTok(month.total)));
    vwSet('aiTokMonthSub', esc(priced ? `tokens in ${monthName} · ${aiMoney(month.cost)}` : `tokens in ${monthName} so far`));

    vwSet('aiUsageSum', esc(aiFmt(aiVal(span))) + ` <small>${esc(aiUnit())}</small>`);
    vwSet('aiUsageWhen', esc(per.label));

    // change from the period before, when there is one to compare with
    const delta = document.getElementById('aiUsageDelta');
    if (delta) {
        const prev = per.prevFrom ? aiVal(aiPeriodSum(hist, per.prevFrom, per.prevTo)) : 0;
        const show = !!(per.prevFrom && prev && aiVal(span));
        delta.hidden = !show;
        if (show) {
            const pct = Math.round((aiVal(span) - prev) / prev * 100);
            delta.className = 'ai-delta ' + (pct > 0 ? 'up' : pct < 0 ? 'down' : '');
            delta.textContent = `${pct > 0 ? '+' : ''}${pct}% vs ${per.prevLabel}`;
            delta.title = `${aiFmt(prev)} ${per.prevLabel}`;
        }
    }

    // a few numbers that say more than the total alone
    const bars = aiBars(hist, range);
    const busiest = bars.reduce((a, b) => (aiVal(b) > (a ? aiVal(a) : 0) ? b : a), null);
    let stats = '';
    if (range === 1) {
        const y = aiVal(aiPeriodSum(hist, aiShift(-1), aiShift(-1)));
        const week = aiPeriodSum(hist, aiShift(-7), aiShift(-1));
        stats = aiStat('Yesterday', aiFmt(y)) + aiStat('Per day', aiFmt(aiVal(week) / 7), '7-day average')
              + aiStat('Sessions', String(((ai.data && ai.data.sessions) || []).filter(s => { const d = vwDate(s.updated); return d && aiDayKey(d) === today; }).length), 'active today');
    } else if (range === 365) {
        const months = bars.filter(b => b.total).length;
        stats = aiStat('Per month', aiFmt(months ? aiVal(span) / months : 0), months ? `average of ${months}` : '')
              + aiStat('Busiest month', busiest ? aiFmt(aiVal(busiest)) : '—', busiest ? busiest.title.replace(' so far', '') : '')
              + aiStat('Days used', String(span.days), 'in 12 months');
    } else {
        stats = aiStat('Per day', aiFmt(aiVal(span) / range), 'average')
              + aiStat('Busiest day', busiest ? aiFmt(aiVal(busiest)) : '—', busiest ? busiest.title : '')
              + aiStat('Days used', `${span.days} of ${range}`);
    }
    vwSet('aiStats', stats);

    // the chart: bars split by tool, tap or hover one to see it
    const max = Math.max(0, ...bars.map(aiVal));
    if (ai.pick == null || ai.pick >= bars.length) ai.pick = bars.length - 1;
    const chart = document.getElementById('aiChart');
    if (chart) {
        chart.style.setProperty('--ai-bars', bars.length);
        chart.classList.toggle('dense', bars.length > 14);
        chart.setAttribute('aria-label', `${ai.metric === 'cost' ? 'Estimated cost' : ai.metric === 'fresh' ? 'New tokens' : 'Tokens used'} ${range === 365 ? 'each month' : 'each day'}`);
    }
    vwSet('aiChart', bars.map((b, i) => {
        const v = aiVal(b);
        const h = max ? Math.max(v ? 3 : 0, v / max * 100) : 0;
        const segs = aiParts(b).map(([, x, cls]) => `<span class="${cls}" style="flex:${x}"></span>`).join('');
        return `<button type="button" class="ai-bar${b.now ? ' today' : ''}${i === ai.pick ? ' picked' : ''}" data-ai-bar="${i}"
              aria-pressed="${i === ai.pick}" aria-label="${esc(b.title)}: ${esc(aiFmt(v))} ${esc(aiUnit())}">
            <span class="ai-bar-c"><span class="ai-bar-s" style="height:${h.toFixed(1)}%">${segs}</span></span>
          </button>`;
    }).join(''));
    vwSet('aiChartAxis', bars.map((b, i) => `<span class="${b.now ? 'now' : ''}${i === ai.pick ? ' picked' : ''}">${b.tick ? esc(b.label) : ''}</span>`).join(''));
    const axis = document.getElementById('aiChartAxis');
    if (axis) axis.style.setProperty('--ai-bars', bars.length);
    vwSet('aiSel', aiSel(bars));

    // by model (cost, new tokens) or by tool (all tokens), for the whole period
    const tools = aiParts(span);
    const known = tools.reduce((n, p) => n + p[1], 0);
    const split = tools.some(p => p[2] !== 'other');
    const byH = document.getElementById('aiByH');
    if (byH) byH.textContent = ai.metric === 'total' ? 'By tool' : 'By model';
    const old = ai.metric === 'total' ? 'This ATS does not split tokens by tool.' : `This ATS does not report ${ai.metric === 'cost' ? 'cost' : 'new tokens'} by model.`;
    vwSet('aiByTool', tools.length && !split ? `<p class="vw-muted ai-top-none">${old} Update ATS on this server to see it.</p>`
        : !tools.length && ai.metric === 'cost' && span.total ? '<p class="vw-muted ai-top-none">No priced model used in this period (Codex and Antigravity models have no price here), or this ATS predates cost estimates.</p>'
        : tools.length ? tools.map(([label, x, cls]) => {
        const pct = known ? Math.round(x / known * 100) : 0;
        return `<div class="ai-tool-row"><span class="ai-tool ${cls}">${esc(label)}</span>
            <span class="ai-tool-m"><span class="${cls}" style="width:${Math.max(pct, 1)}%"></span></span>
            <b>${esc(aiFmt(x))}</b><span class="vw-muted">${pct || '<1'}%</span></div>`;
    }).join('') : '<p class="vw-muted ai-top-none">Nothing used in this period.</p>');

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
    document.getElementById('aiRunning')?.closest('.vw-kpi')?.classList.toggle('ok', running > 0);
    document.getElementById('aiIdle')?.closest('.vw-kpi')?.classList.toggle('warn', idle > 0);
    renderAiMem(server);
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
    const ended = shown.filter(s => s.status === 'ended');
    const hiddenN = ended.filter(s => s.hidden).length, cutN = ended.filter(s => s.interrupted && !s.hidden).length;
    if (ai.show === 'hidden' && !hiddenN) ai.show = 'all';
    if (ai.show === 'cut' && !cutN) ai.show = 'all';
    let history = ai.show === 'hidden' ? ended.filter(s => s.hidden) : ended.filter(s => !s.hidden && (ai.show !== 'cut' || s.interrupted));
    const filtered = ai.query || ai.tool !== 'all';
    vwSet('aiActiveCount', active.length ? esc(active.length + ' open') : '');
    // never redraw the open sessions under someone typing a reply: it would drop the keyboard on a phone
    if (!aiTyping()) {
        vwSet('aiActive', active.length ? active.map(aiRow).join('')
            : `<div class="vw-empty"><b>No session is open</b>${filtered ? 'Nothing open matches this filter.' : 'Press New session to start one here, or start claude, codex or agy on this server and it shows up here.'}</div>`);
    }
    const idleKept = sessions.filter(s => s.managed && s.status === 'idle');
    const endIdle = document.getElementById('aiEndIdle');
    if (endIdle) { endIdle.hidden = idleKept.length < 2; endIdle.textContent = `End ${idleKept.length} waiting`; }
    for (const [k, n] of [['cut', cutN], ['hidden', hiddenN]]) {
        const b = document.querySelector(`[data-ai-show="${k}"]`);
        if (b) { b.hidden = !n; b.innerHTML = `${k === 'cut' ? 'Cut off' : 'Hidden'} <b>${n}</b>`; }
    }
    document.querySelectorAll('[data-ai-show]').forEach(b => { const on = b.dataset.aiShow === ai.show; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); });
    const showSeg = document.getElementById('aiShow');
    if (showSeg) showSeg.hidden = !hiddenN && !cutN;
    const sortSel = document.getElementById('aiSort');
    if (sortSel && sortSel.value !== ai.sort) sortSel.value = ai.sort;
    const sorters = { cost: (a, b) => (Number(b.cost) || 0) - (Number(a.cost) || 0), tokens: (a, b) => aiTokTotal(b.tokens) - aiTokTotal(a.tokens),
                      long: (a, b) => aiLong(b) - aiLong(a) };
    if (sorters[ai.sort]) history = history.slice().sort(sorters[ai.sort]);
    renderAiBulk(history);

    const split = AI_TOOLS.filter(t => counts[t]).map(t => `${counts[t]} ${AI_TOOL[t]}`).join(', ');
    vwSet('aiHistCount', esc(`${history.length} ${ai.show === 'hidden' ? 'hidden' : ai.show === 'cut' ? 'cut off' : data.more ? 'most recent' : 'finished'}` + (split && !filtered && ai.show === 'all' ? ` · ${split} in all` : '')));
    if (!history.length) {
        const roots = ((server && server.roots) || []).length;
        const where = roots ? 'No finished session yet.' : 'No ~/.claude, ~/.codex or ~/.gemini/antigravity-cli folder was found on this server.';
        vwSet('aiHistory', `<div class="vw-list"><div class="vw-empty"><b>No history</b>${esc(filtered ? 'No finished session matches this filter.' : where)}</div></div>`);
    } else if (ai.sort !== 'new') {
        // sorted by cost, tokens or length: one list, the top ones first
        const all = ai.expanded.has('*'), list = all ? history : history.slice(0, AI_FLAT_ROWS);
        vwSet('aiHistory', `<div class="vw-list ai-list">${list.map(aiRow).join('')}</div>`
            + (history.length > list.length ? `<button type="button" class="term-btn ai-day-more" data-ai-expand="*">Show ${history.length - list.length} more</button>` : ''));
    } else {
        const groups = [];
        for (const s of history) {
            const day = aiDay(s);
            if (!groups.length || groups[groups.length - 1][0] !== day) groups.push([day, []]);
            groups[groups.length - 1][1].push(s);
        }
        vwSet('aiHistory', groups.map(([day, list]) => {
            const all = ai.expanded.has(day) || list.length <= AI_DAY_ROWS + 2, shownRows = all ? list : list.slice(0, AI_DAY_ROWS);
            const cost = list.reduce((n, s) => n + (Number(s.cost) || 0), 0), toks = list.reduce((n, s) => n + aiTokTotal(s.tokens), 0);
            return `<h3 class="ai-day">${esc(day)} <span>${list.length}</span>${toks ? `<span class="ai-day-cost"${cost >= 0.01 ? ` title="${esc(aiMoney(cost))} at API prices"` : ''}>${esc(aiTok(toks))} tokens</span>` : ''}</h3><div class="vw-list ai-list">${shownRows.map(aiRow).join('')}</div>`
                + (shownRows.length < list.length ? `<button type="button" class="term-btn ai-day-more" data-ai-expand="${esc(day)}">Show ${list.length - shownRows.length} more from ${esc(day.toLowerCase() === 'today' || day.toLowerCase() === 'yesterday' ? day.toLowerCase() : day)}</button>` : '');
        }).join(''));
    }
    const more = document.getElementById('aiMore');
    if (more) more.hidden = !data.more || ai.limit >= 1000;

    const rootRows = ((server && server.roots) || []).map(r =>
        `<li><span class="vw-mono">${esc(r.path)}</span> · ${esc(AI_TOOL[r.tool])} · ${esc(r.user || '?')} · ${esc(r.sessions)} session${r.sessions === 1 ? '' : 's'}</li>`);
    vwSet('aiRoots', rootRows.join('') || '<li>No Claude Code, Codex or Antigravity folder was found in any home folder on this server.</li>');
}

function aiTyping() {
    const el = document.activeElement;
    return !!(el && el.closest && el.closest('#aiActive .ai-reply'));
}

// How much memory the open sessions use (each with its MCP servers, shells and builds) against the server's.
function renderAiMem(server) {
    const box = document.getElementById('aiMem');
    if (!box) return;
    const m = server && server.ok && server.memory;
    if (!m || !m.total) { box.hidden = true; return; }
    const used = Math.max(0, m.total - m.available), mine = Math.min(Number(m.sessions) || 0, used), other = Math.max(0, used - mine);
    const swapUsed = m.swap_total ? Math.max(0, m.swap_total - m.swap_free) : 0;
    const low = m.available / m.total < 0.15, swapHigh = m.swap_total && swapUsed / m.swap_total > 0.75;
    const pct = x => (x / m.total * 100).toFixed(1);
    box.hidden = false;
    box.className = 'ai-mem' + (low ? ' bad' : swapHigh ? ' warn' : '');
    box.innerHTML = `<div class="ai-mem-top"><span><b>${esc(vwBytes(mine))}</b> used by AI sessions</span>
          <span class="vw-muted">${esc(vwBytes(used))} of ${esc(vwBytes(m.total))} in use${m.swap_total ? ` · swap ${esc(vwBytes(swapUsed))} of ${esc(vwBytes(m.swap_total))}` : ''}</span></div>
        <div class="ai-mem-bar" role="img" aria-label="AI sessions ${esc(vwBytes(mine))}, everything else ${esc(vwBytes(other))}, free ${esc(vwBytes(m.available))}">
          <span class="mine" style="width:${pct(mine)}%"></span><span class="rest" style="width:${pct(other)}%"></span></div>
        ${low ? '<p class="ai-mem-warn">Memory is nearly full. Another session or a big build could freeze the server: end a session you do not need first.</p>'
            : swapHigh ? `<p class="ai-mem-warn">Swap is ${Math.round(swapUsed / m.swap_total * 100)}% full, so the server is short of memory and may slow down. Ending a waiting session frees about ${esc(vwBytes(m.sessions && sessionsOpen() ? m.sessions / sessionsOpen() : 0))}.</p>` : ''}`;
}
function sessionsOpen() { return (((ai.data || {}).sessions) || []).filter(s => s.status !== 'ended' && s.process).length; }

// Select: pick finished sessions to resume or hide together.
function renderAiBulk(history) {
    const bar = document.getElementById('aiBulk'), btn = document.getElementById('aiSelect');
    if (btn) { btn.setAttribute('aria-pressed', String(ai.selecting)); btn.textContent = ai.selecting ? 'Cancel' : 'Select'; btn.hidden = !history.length && !ai.selecting; }
    for (const k of [...ai.selected]) if (!history.some(s => s.key === k)) ai.selected.delete(k);
    if (!bar) return;
    bar.hidden = !ai.selecting;
    document.body.classList.toggle('ai-selecting', ai.selecting);
    const picked = history.filter(s => ai.selected.has(s.key)), n = picked.length;
    const can = picked.filter(aiCanResume).length;
    document.getElementById('aiBulkN').textContent = n ? `${n} selected` : 'Tap sessions to select';
    const resume = document.getElementById('aiBulkResume'), hide = document.getElementById('aiBulkHide');
    resume.disabled = !can; resume.textContent = can > 1 ? `Resume ${can}` : 'Resume';
    hide.disabled = !n; hide.textContent = ai.show === 'hidden' ? 'Unhide' : 'Hide';
}

async function aiMeta(items) {
    const server = aiServer();
    if (!server || !items.length) return false;
    const r = await aiPost('/api/ai-sessions/meta', { server: server.id, items });
    if (!r.ok) { alert(r.error || 'That could not be saved.'); return false; }
    await fetchAiSessions(true);
    return true;
}

async function aiRename(s) {
    const ask = window.confirmDlg;
    if (!ask) { const t = prompt('Name for this session', s.title); if (t !== null) aiMeta([{ tool: s.tool, id: s.id, title: t }]); return; }
    const r = await ask({ title: 'Rename session', confirm: 'Save', fields: [{ id: 'title', label: 'Name', value: s.title }],
        body: `<p>The name shows on every device. Leave it empty to use the session's own title${s.original_title ? ` (“${esc(s.original_title)}”)` : ''}.</p>` });
    if (r) aiMeta([{ tool: s.tool, id: s.id, title: r.values.title || '' }]);
}

async function aiEndWaiting() {
    const list = (((ai.data || {}).sessions) || []).filter(s => s.managed && s.status === 'idle');
    if (!list.length) return;
    const ask = window.confirmDlg || (o => Promise.resolve(confirm(o.title)));
    const ok = await ask({ title: `End ${list.length} waiting sessions?`, danger: true, confirm: `End ${list.length}`,
        body: `<p>These are open and waiting for a reply. Ending them frees their memory; each conversation stays in History and can be resumed.</p><ul class="ai-rc">${list.map(s => `<li><span class="ai-rc-t">${esc(s.title)}</span><span class="ai-rc-n">${esc(vwBytes((s.process || {}).tree_rss || (s.process || {}).rss || 0))}</span></li>`).join('')}</ul>` });
    if (!ok) return;
    const failed = [];
    for (const s of list) {
        const r = await aiPost('/api/ai-sessions/stop', { server: s.server_id, name: s.managed.name });
        if (!r.ok) failed.push(`${s.title}: ${r.error}`);
    }
    await fetchAiSessions(true);
    if (failed.length) alert(`${failed.length} could not be ended:\n\n${failed.join('\n')}`);
}

// Move a session that runs in a plain terminal (no tmux, so its screen cannot be opened from here) into one ATS keeps.
async function aiAdopt(s) {
    const cost = aiResumeCost([s]);
    const ask = window.confirmDlg || (o => Promise.resolve(confirm(o.title)));
    const ok = await ask({ title: 'Move this session to ATS?', confirm: `Move${cost.sum ? ' · ' + aiTok(cost.sum) + ' tokens' : ''}`,
        body: `<p>It runs in a terminal outside tmux${s.process && s.process.tty ? ` (${esc(s.process.tty)})` : ''}, so its screen cannot be opened from here.
               Moving <b>ends it there</b> and continues the same conversation in a session ATS keeps, which you can open from any device.</p>
               <p>Resuming sends the whole conversation again with the first reply: about <b>${esc(aiTok(cost.sum))} tokens</b>.</p>${cost.html}
               <p class="vw-muted">If it is in the middle of something, wait until it is waiting for you.</p>` });
    if (!ok) return;
    const t = typeof term !== 'undefined' ? term : null;
    const r = await aiPost('/api/ai-sessions/adopt', { server: s.server_id, pid: s.process.pid, resume: s.id, tool: s.tool, cwd: s.cwd || '',
        rows: (t && t.rows) || 40, cols: (t && t.cols) || 120 });
    if (!r.ok) { alert(r.error || 'The session could not be moved.'); return; }
    aiAttach({ server_id: r.server_id || s.server_id, server_name: r.server_name || s.server_name, tool: r.tool || s.tool }, r.name);
    setTimeout(() => fetchAiSessions(true), 1500);
}

async function aiSend(form) {
    const key = form.dataset.aiReply, s = aiFind(key), box = form.elements.text;
    const text = (box.value || '').trim();
    if (!s || !text || ai.sending.has(key)) return;
    ai.sending.add(key);
    form.querySelector('button').disabled = true; form.querySelector('button').textContent = 'Sending…';
    const r = await aiPost('/api/ai-sessions/send', { server: s.server_id, name: aiOpenName(s), text });
    ai.sending.delete(key);
    if (!r.ok) {
        form.querySelector('button').disabled = false; form.querySelector('button').textContent = 'Send';
        alert(r.error || 'The reply could not be sent.');
        return;
    }
    delete ai.drafts[key];
    ai.sent[key] = Date.now();
    box.value = ''; box.blur();
    renderAiSessions();
    setTimeout(() => fetchAiSessions(true), 1200);
}

// ── alerts on this device: a session that stops working (done, or waiting for you) while you are not looking ──
const aiAlert = { on: false, seen: null, pending: {}, timer: null };
try { aiAlert.on = localStorage.getItem('ats.aiNotify') === '1' && 'Notification' in window && Notification.permission === 'granted'; } catch (_) { /* optional */ }

function aiWatch(data) {
    if (!aiAlert.on || !data) return;
    const now = {};
    for (const s of data.sessions || []) if (s.status !== 'ended' || (aiAlert.seen && aiAlert.seen[s.key])) now[s.key] = s;
    if (aiAlert.seen) {
        for (const [key, before] of Object.entries(aiAlert.seen)) {
            const cur = now[key], status = cur ? cur.status : 'ended';
            if (before.status === 'running' && status !== 'running') aiAlert.pending[key] = { s: cur || before, status, at: Date.now() };
            else if (status === 'running') delete aiAlert.pending[key];
        }
        // say it once it held for a second look: a session between two steps can look idle for a moment
        for (const [key, p] of Object.entries(aiAlert.pending)) {
            const cur = now[key], status = cur ? cur.status : 'ended';
            if (status === 'running') { delete aiAlert.pending[key]; continue; }
            if (Date.now() - p.at < 4000) continue;
            delete aiAlert.pending[key];
            if (!document.hidden && typeof activeTab !== 'undefined' && activeTab === 'ai') continue;
            const s = cur || p.s, last = s.last && s.last.text ? s.last.text : '';
            aiNotify(status === 'idle' ? `${s.title} is waiting for you` : `${s.title} ended`, last, key);
        }
    }
    // a copy of what matters, not the session objects themselves (a later answer must not change what was seen)
    aiAlert.seen = Object.fromEntries(Object.entries(now).filter(([, s]) => s.status !== 'ended')
        .map(([k, s]) => [k, { key: k, status: s.status, title: s.title, last: s.last ? { text: s.last.text } : null }]));
}

async function aiNotify(title, body, tag) {
    const opts = { body: String(body || '').slice(0, 180), tag: 'ai-' + tag, icon: '/static/icons/icon-192.png', badge: '/static/icons/icon-192.png', data: { tab: 'ai' } };
    try {
        const reg = navigator.serviceWorker && await navigator.serviceWorker.getRegistration();
        if (reg && reg.showNotification) return reg.showNotification(title, opts);
        new Notification(title, opts);
    } catch (_) { /* the browser refused: nothing else to do */ }
}

// while the Monitor is open on another tab or in the background, look every 30 s (the AI tab itself refreshes every 5 s)
function aiAlertLoop() {
    clearInterval(aiAlert.timer);
    if (!aiAlert.on) return;
    aiAlert.timer = setInterval(async () => {
        if (typeof activeTab !== 'undefined' && activeTab === 'ai' && !document.hidden) return;
        const target = await aiTarget();
        try {
            const r = await fetch('/api/ai-sessions?server=' + encodeURIComponent(target ? target.id : 'local') + '&limit=40', { headers: { 'X-Requested-With': 'ats-monitor' } });
            if (r.ok) aiWatch(await r.json());
        } catch (_) { /* offline for a moment */ }
    }, 30000);
}

function aiAlertPaint() {
    const btn = document.getElementById('aiNotifyBtn'), state = document.getElementById('aiNotifyState');
    if (!btn) return;
    const supported = 'Notification' in window;
    const denied = supported && Notification.permission === 'denied';
    btn.disabled = !supported || denied;
    btn.textContent = aiAlert.on ? 'Turn off' : 'Turn on';
    btn.setAttribute('aria-pressed', String(aiAlert.on));
    if (state) state.textContent = !supported ? 'This browser cannot show notifications. On an iPhone, install the app first (Settings, App), then turn this on there.'
        : denied ? 'Notifications are blocked for this site in the browser settings. Allow them there, then come back.'
        : aiAlert.on ? 'On for this device: you get a notification when an AI session finishes its work or waits for your reply, while the Monitor is open here (also in the background).'
        : 'Get a notification on this device when an AI session finishes its work or waits for your reply, while the Monitor is open here (also in the background).';
}

async function aiAlertToggle() {
    if (aiAlert.on) { aiAlert.on = false; }
    else {
        if (!('Notification' in window)) return aiAlertPaint();
        const granted = Notification.permission === 'granted' || (await Notification.requestPermission()) === 'granted';
        aiAlert.on = granted;
        aiAlert.seen = null;
    }
    try { localStorage.setItem('ats.aiNotify', aiAlert.on ? '1' : '0'); } catch (_) { /* optional */ }
    aiAlertPaint();
    aiAlertLoop();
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
    return aiResumeMany(aiCutList((ai.data && ai.data.sessions) || []).filter(aiCanResume));
}

async function aiResumeMany(list) {
    if (ai.bulk) return;
    const server = aiServer();
    if (!list.length || !server) return;
    if (!await aiConfirmResume(list)) return;
    ai.selecting = false; ai.selected.clear();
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
    } else if (aiOpenName(s)) {
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-attach="${esc(s.key)}">Open terminal</button>`);
    } else if (aiCanAdopt(s)) {
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-adopt="${esc(s.key)}">Move to ATS</button>`);
    } else if (s.id && s.status === 'ended' && aiCanLaunch(s.tool)) {
        btns.push(`<button class="term-btn term-btn-primary" type="button" data-ai-go="${esc(s.key)}">Resume</button>`);
    }
    if (s.id) {
        btns.push(`<button class="term-btn" type="button" data-ai-rename="${esc(s.key)}">Rename</button>`);
        btns.push(`<button class="term-btn" type="button" data-ai-hide="${esc(s.key)}">${s.hidden ? 'Unhide' : 'Hide'}</button>`);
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
        name: name || aiOpenName(s), label: AI_TOOL[s.tool] || 'AI session' });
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
        const adopt = e.target.closest('[data-ai-adopt]');
        if (adopt) { const s = aiFind(adopt.dataset.aiAdopt); if (s) { document.getElementById('aiDialog')?.close(); aiAdopt(s); } return true; }
        const menu = e.target.closest('[data-ai-menu]');
        if (menu) { ai.menu = ai.menu === menu.dataset.aiMenu ? null : menu.dataset.aiMenu; renderAiSessions(); return true; }
        const rename = e.target.closest('[data-ai-rename]');
        if (rename) { const s = aiFind(rename.dataset.aiRename); ai.menu = null; document.getElementById('aiDialog')?.close(); if (s) aiRename(s); return true; }
        const hide = e.target.closest('[data-ai-hide]');
        if (hide) { const s = aiFind(hide.dataset.aiHide); ai.menu = null; document.getElementById('aiDialog')?.close(); if (s) aiMeta([{ tool: s.tool, id: s.id, hidden: !s.hidden }]); return true; }
        const copy = e.target.closest('[data-ai-copy]');
        if (copy) {
            const s = aiFind(copy.dataset.aiCopy);
            const text = s && AI_RESUME[s.tool] ? (s.cwd ? `cd ${s.cwd} && ` : '') + AI_RESUME[s.tool](s.id) : '';
            navigator.clipboard?.writeText(text).then(() => { copy.textContent = 'Copied'; }, () => { copy.textContent = text; });
            return true;
        }
        const pick = e.target.closest('[data-ai-pick]');
        if (pick) { const k = pick.dataset.aiPick; if (ai.selected.has(k)) ai.selected.delete(k); else ai.selected.add(k); renderAiSessions(); return true; }
        const expand = e.target.closest('[data-ai-expand]');
        if (expand) { ai.expanded.add(expand.dataset.aiExpand); renderAiSessions(); return true; }
        if (e.target.closest('#aiEndIdle')) { aiEndWaiting(); return true; }
        if (e.target.closest('#aiSelect')) { ai.selecting = !ai.selecting; ai.selected.clear(); ai.menu = null; renderAiSessions(); return true; }
        if (e.target.closest('.ai-reply')) return true;          // typing a reply never opens the session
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
    const paintMetric = () => document.querySelectorAll('[data-ai-metric]').forEach(x => { const on = x.dataset.aiMetric === ai.metric; x.classList.toggle('active', on); x.setAttribute('aria-pressed', String(on)); });
    paintMetric();
    document.querySelectorAll('[data-ai-metric]').forEach(b => b.addEventListener('click', () => {
        ai.metric = b.dataset.aiMetric; ai.pick = null;
        try { localStorage.setItem('ats.aiMeasure', ai.metric); } catch (_) { /* optional */ }
        paintMetric();
        if (ai.data) renderAiUsage();
    }));
    document.querySelectorAll('[data-ai-show]').forEach(b => b.addEventListener('click', () => { ai.show = b.dataset.aiShow; ai.selected.clear(); renderAiSessions(); }));
    document.getElementById('aiSort')?.addEventListener('change', e => {
        ai.sort = e.target.value; ai.expanded.delete('*');
        try { localStorage.setItem('ats.aiSort', ai.sort); } catch (_) { /* optional */ }
        renderAiSessions();
    });
    // the bulk bar
    document.getElementById('aiBulkDone')?.addEventListener('click', () => { ai.selecting = false; ai.selected.clear(); renderAiSessions(); });
    document.getElementById('aiBulkResume')?.addEventListener('click', () => {
        aiResumeMany((((ai.data || {}).sessions) || []).filter(s => ai.selected.has(s.key) && aiCanResume(s)));
    });
    document.getElementById('aiBulkHide')?.addEventListener('click', async () => {
        const list = (((ai.data || {}).sessions) || []).filter(s => ai.selected.has(s.key) && s.id);
        if (await aiMeta(list.map(s => ({ tool: s.tool, id: s.id, hidden: ai.show !== 'hidden' })))) { ai.selecting = false; ai.selected.clear(); renderAiSessions(); }
    });
    // replies: drafts survive a refresh; Enter sends on a computer, Shift+Enter (or Enter on a phone) adds a line
    const tab = document.getElementById('tab-ai');
    tab?.addEventListener('input', e => {
        const form = e.target.closest('.ai-reply');
        if (!form) return;
        ai.drafts[form.dataset.aiReply] = e.target.value;
        e.target.style.height = 'auto'; e.target.style.height = Math.min(e.target.scrollHeight, 180) + 'px';
    });
    tab?.addEventListener('keydown', e => {
        const form = e.target.closest('.ai-reply');
        if (form && e.key === 'Enter' && !e.shiftKey && !e.isComposing && !window.matchMedia('(pointer: coarse)').matches) { e.preventDefault(); aiSend(form); }
    });
    tab?.addEventListener('submit', e => { const form = e.target.closest('.ai-reply'); if (form) { e.preventDefault(); aiSend(form); } });
    tab?.addEventListener('focusout', e => { if (e.target.closest('.ai-reply')) setTimeout(() => { if (!aiTyping() && ai.data) renderAiSessions(); }, 200); });
    document.getElementById('aiBulk')?.addEventListener('click', e => e.stopPropagation());
    // alerts (Settings → Alerts)
    document.getElementById('aiNotifyBtn')?.addEventListener('click', aiAlertToggle);
    aiAlertPaint();
    aiAlertLoop();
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
