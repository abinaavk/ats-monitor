'use strict';
/* AI Sessions tab: Claude Code and Codex sessions on the Monitor's own server (read-only).
   Loaded after main.js and views.js; uses api(), tabFailure(), stamp(), esc(), vwAgo(), vwStamp(), vwBytes(), vwHighlight(), vwSet().
   /api/ai-sessions is not a per-target route (servers.js leaves it alone), so it always describes this Monitor's machine. */

const ai = { data: null, tool: 'all', query: '', limit: 200, busy: false, open: null };
const AI_TOOL = { claude: 'Claude Code', codex: 'Codex' };
const AI_STATUS = { running: ['ok', 'Running'], idle: ['warn', 'Open, idle'], ended: ['', 'Ended'] };

async function fetchAiSessions(force) {
    if (ai.busy && !force) return;
    ai.busy = true;
    try {
        const data = await api('/api/ai-sessions?limit=' + ai.limit);
        if (!data) { tabFailure('ai', true); return; }
        tabFailure('ai', false);
        ai.data = data;
        stamp();
        renderAiSessions();
    } finally {
        ai.busy = false;
    }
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
    const who = s.last.role === 'user' ? 'You: ' : '';
    const tools = s.last.tools && s.last.tools.length ? ' [' + s.last.tools.join(', ') + ']' : '';
    return who + (s.last.text || '') + tools;
}

function aiRow(s) {
    const [tone, label] = AI_STATUS[s.status] || AI_STATUS.ended;
    const p = s.process;
    const right = p
        ? `<span class="ai-when">${esc(label)}</span><span class="ai-sub">PID ${esc(p.pid)}${p.cpu ? ' · ' + esc(p.cpu) + '% CPU' : ''}</span>`
        : `<span class="ai-when" title="${esc(vwStamp(s.updated))}">${esc(vwAgo(s.updated))}</span><span class="ai-sub">${esc(vwBytes(s.size))}</span>`;
    const q = ai.query;
    return `<button type="button" class="vw-row ai-row" data-ai-key="${esc(s.key)}">
        <span class="vw-dot ${tone}" aria-hidden="true"></span>
        <span class="ai-main">
          <span class="ai-title">${vwHighlight(s.title, q)}</span>
          <span class="ai-meta"><span class="ai-tool ${esc(s.tool)}">${esc(AI_TOOL[s.tool] || s.tool)}</span><span class="ai-folder" title="${esc(s.cwd)}">${vwHighlight(s.project || s.cwd || 'unknown folder', q)}</span>${s.branch ? `<span class="ai-branch">${esc(s.branch)}</span>` : ''}${s.archived ? '<span class="ai-branch">archived</span>' : ''}<span class="sr-only">, ${esc(label)}</span></span>
          <span class="ai-last">${vwHighlight(aiLast(s), q) || '<i>No messages yet</i>'}</span>
        </span>
        <span class="ai-right">${right}</span>
        <span class="vw-go" aria-hidden="true">›</span>
      </button>`;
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

function renderAiSessions() {
    const data = ai.data;
    if (!data) return;
    const c = data.counts || {};
    vwSet('aiRunning', esc(c.running ?? 0));
    vwSet('aiIdle', esc(c.idle ?? 0));
    vwSet('aiToday', esc(c.today ?? 0));
    vwSet('aiTotal', esc(c.total ?? 0));
    vwSet('aiSplit', esc(`${c.claude ?? 0} Claude Code · ${c.codex ?? 0} Codex`));
    document.getElementById('aiRunning')?.closest('.vw-kpi')?.classList.toggle('ok', (c.running || 0) > 0);

    const notes = [...(data.notes || [])];
    const target = window.atsTarget;
    if (target && target.local === false) notes.unshift(`These are the sessions on ${data.server}, where the Monitor runs. The target server picker does not change this page.`);
    const note = document.getElementById('aiNote');
    if (note) { note.hidden = !notes.length; note.textContent = notes.join(' '); }

    const shown = (data.sessions || []).filter(aiMatches);
    const active = shown.filter(s => s.status !== 'ended');
    const history = shown.filter(s => s.status === 'ended');
    vwSet('aiActiveCount', active.length ? esc(active.length + ' open') : '');
    vwSet('aiActive', active.length ? active.map(aiRow).join('')
        : `<div class="vw-empty"><b>No session is running</b>${ai.query || ai.tool !== 'all' ? 'Nothing open matches this filter.' : 'Start claude or codex on this server and it shows up here.'}</div>`);

    vwSet('aiHistCount', esc(history.length + (data.more ? ' most recent' : '') + ' session' + (history.length === 1 ? '' : 's')));
    if (!history.length) {
        const where = (data.roots || []).length ? 'No finished session matches.' : 'No ~/.claude or ~/.codex folder was found on this server.';
        vwSet('aiHistory', `<div class="vw-list"><div class="vw-empty"><b>No history</b>${esc(ai.query || ai.tool !== 'all' ? 'No finished session matches this filter.' : where)}</div></div>`);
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

    vwSet('aiRoots', (data.roots || []).map(r =>
        `<li><span class="vw-mono">${esc(r.path)}</span> · ${esc(AI_TOOL[r.tool])} · ${esc(r.user || '?')} · ${esc(r.sessions)} session${r.sessions === 1 ? '' : 's'}</li>`).join('')
        || '<li>No Claude Code or Codex folder was found in any home folder on this server.</li>');
}

// ── one session ────────────────────────────────────────────
function aiFacts(s, detail) {
    const p = s.process;
    const rows = [
        ['Status', (AI_STATUS[s.status] || AI_STATUS.ended)[1]],
        ['Tool', AI_TOOL[s.tool] + (s.version ? ' ' + s.version : '')],
        ['Folder', s.cwd || '—'],
        ['Branch', s.branch],
        ['Model', s.model],
        ['User', s.user],
        ['Started', s.started ? vwStamp(s.started) : null],
        ['Last active', s.updated ? vwStamp(s.updated) + ' (' + vwAgo(s.updated) + ')' : null],
        ['Session ID', s.id],
        ['Transcript', detail && detail.path ? detail.path + ' · ' + vwBytes(s.size) : null],
    ];
    if (p) rows.push(['Process', `PID ${p.pid}${p.tty ? ' on ' + p.tty : ''}${p.headless ? ' · headless' : ''} · ${p.cpu}% CPU · ${vwBytes(p.rss)}`],
        ['Running since', p.started ? vwStamp(p.started) : null], ['Command', p.args]);
    return '<dl class="vw-dl ai-dl">' + rows.filter(([, v]) => v != null && v !== '')
        .map(([k, v]) => `<dt>${esc(k)}</dt><dd title="${esc(v)}">${esc(v)}</dd>`).join('') + '</dl>';
}

function aiMessages(detail) {
    if (!detail.messages || !detail.messages.length) return '<p class="vw-muted">No messages in this transcript yet.</p>';
    const who = detail.tool === 'codex' ? 'Codex' : 'Claude';
    return (detail.earlier ? '<p class="vw-muted ai-earlier">Earlier messages are not shown. Only the latest ones are loaded, as text.</p>' : '') +
        '<ol class="ai-msgs">' + detail.messages.map(m => `<li class="ai-msg ${m.role === 'user' ? 'you' : 'bot'}">
            <div class="ai-msg-h"><b>${m.role === 'user' ? 'You' : who}</b>${m.at ? `<time datetime="${esc(m.at)}">${esc(vwStamp(m.at))}</time>` : ''}</div>
            ${m.text ? `<div class="ai-msg-t">${esc(m.text)}</div>` : ''}
            ${m.tools && m.tools.length ? `<div class="ai-msg-tools">Used ${m.tools.map(t => `<span>${esc(t)}</span>`).join('')}</div>` : ''}
          </li>`).join('') + '</ol>';
}

async function openAiSession(key) {
    const s = (ai.data && ai.data.sessions || []).find(x => x.key === key);
    if (!s) return;
    ai.open = key;
    const dialog = document.getElementById('aiDialog'), body = document.getElementById('aiDialogBody');
    document.getElementById('aiDialogTitle').textContent = s.title;
    const resume = s.id ? `<div class="ai-resume"><code id="aiResume">${esc(s.tool === 'claude' ? 'claude --resume ' + s.id : 'codex resume ' + s.id)}</code><button class="term-btn" type="button" id="aiCopy">Copy</button></div>` : '';
    body.innerHTML = aiFacts(s) + resume + (s.id ? '<h3 class="vw-h ai-msgs-h">Latest messages</h3><div id="aiMsgs"><div class="skel skel-full"></div><div class="skel skel-half"></div></div>'
        : '<p class="vw-muted">This session has not written a transcript yet.</p>');
    if (!dialog.open) dialog.showModal();
    if (!s.id) return;
    const detail = await api(`/api/ai-sessions/${encodeURIComponent(s.tool)}/${encodeURIComponent(s.id)}`);
    if (ai.open !== key || !dialog.open) return;
    if (!detail) {
        document.getElementById('aiMsgs').innerHTML = `<p class="dk-form-err">${esc((lastApiError && lastApiError.message) || 'Could not load this session.')}</p>`;
        return;
    }
    body.innerHTML = aiFacts(Object.assign({}, detail, { status: s.status, process: s.process }), detail)
        + `<div class="ai-resume"><code id="aiResume">${esc(detail.resume)}</code><button class="term-btn" type="button" id="aiCopy">Copy</button></div>`
        + '<h3 class="vw-h ai-msgs-h">Latest messages</h3>' + aiMessages(detail);
    const list = body.querySelector('.ai-msgs');
    if (list) list.lastElementChild?.scrollIntoView({ block: 'end' });
}

(() => {
    const dialog = document.getElementById('aiDialog');
    if (!dialog) return;
    dialog.addEventListener('click', async e => {
        if (e.target === dialog || e.target.closest('[data-close]')) { dialog.close(); return; }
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
        const row = e.target.closest('[data-ai-key]');
        if (row) openAiSession(row.dataset.aiKey);
    });
    document.getElementById('aiFilter')?.addEventListener('input', e => { ai.query = e.target.value.trim().toLowerCase(); renderAiSessions(); });
    document.querySelectorAll('[data-ai-tool]').forEach(b => b.addEventListener('click', () => {
        ai.tool = b.dataset.aiTool;
        document.querySelectorAll('[data-ai-tool]').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-pressed', String(on)); });
        renderAiSessions();
    }));
    document.getElementById('aiMore')?.addEventListener('click', () => { ai.limit = Math.min(1000, ai.limit + 200); fetchAiSessions(true); });
    // A reload that lands on this tab (switching server, or a saved tab) has already run refreshActive before this file loaded.
    if (typeof activeTab !== 'undefined' && activeTab === 'ai') fetchAiSessions(true);
})();
