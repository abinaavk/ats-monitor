'use strict';

// ── STATE ──────────────────────────────────────────────────
let prev          = {};
let activeTab     = 'overview';

// Terminal State
let term = null;
let fitAddon = null;
let socket = null;
let termInactivityTimer = null;
const TERM_TIMEOUT = 10 * 60 * 1000; // 10 minutes
// What the terminal shows: a fresh shell on the target server, or the view of an AI session that ATS keeps running in tmux
// ({kind:'ai', server, name, label}). Closing that view (or the page) only detaches; the session ends from AI Sessions.
let termMode = { kind: 'shell' };
let termSwitching = false;

function resetTermTimeout() {
    clearTimeout(termInactivityTimer);
    termInactivityTimer = setTimeout(() => {
        if (socket && socket.connected) {
            socket.disconnect();
            if (term) termShowOverlay(termMode.kind === 'ai' ? 'View closed' : 'Session timed out', termMode.kind === 'ai'
                ? 'Closed after 10 minutes without typing. The session keeps running; open it again to carry on.'
                : 'Closed after 10 minutes without typing. Start a new session to continue.');
        }
    }, TERM_TIMEOUT);
}

// ── CHANGE DETECTION ───────────────────────────────────────
function flash(el) {
    if (!el) return;
    el.classList.remove('changed');
    void el.offsetWidth;
    el.classList.add('changed');
}

function setVal(el, newVal, key) {
    if (!el) return;
    const str = String(newVal);
    if (prev[key] !== undefined && prev[key] !== str) flash(el);
    prev[key] = str;
    el.textContent = str;
}

function setText(id, val, key) {
    setVal(document.getElementById(id), val, key || id);
}


// ── THEME SWITCHER ────────────────────────────────────────
function setTheme(t) {
    document.documentElement.setAttribute('data-theme', t);
    localStorage.setItem('theme', t);
    document.querySelectorAll('.theme-opt').forEach(b => {
        b.classList.toggle('active', b.dataset.theme === t);
        b.setAttribute('aria-pressed', String(b.dataset.theme === t));
    });
    const nameEl = document.getElementById('theme-name');
    if (nameEl) nameEl.textContent = THEME_NAMES[t] || t;
    if (term) updateTermTheme();
}

const THEME_NAMES = { jetblack: 'Graphite', light: 'Paper', midnight: 'Ink', rose: 'Clay' };

// xterm palettes follow the active theme (dark themes share ANSI colours)
function termPalette() {
    const t = document.documentElement.getAttribute('data-theme');
    const css = getComputedStyle(document.documentElement);
    const v = n => css.getPropertyValue(n).trim();
    const isDark = ['jetblack', 'midnight'].includes(t);
    return {
        background: v('--term-bg'),
        foreground: v('--text-1'),
        cursor: v('--hl'),
        cursorAccent: v('--term-bg'),
        selectionBackground: isDark ? 'rgba(255,255,255,0.16)' : 'rgba(0,0,0,0.14)',
        black: isDark ? '#3a3a36' : '#1c1b18',
        red: isDark ? '#f0605a' : '#b3261e',
        green: isDark ? '#62c48a' : '#2b7a4b',
        yellow: isDark ? '#e6b23c' : '#9a6a06',
        blue: isDark ? '#6ea4ff' : '#285ea8',
        magenta: isDark ? '#c792ea' : '#7a4a9a',
        cyan: isDark ? '#5fcfcf' : '#1f7a7a',
        white: isDark ? '#d8d6cf' : '#55534b',
        brightBlack: isDark ? '#6b6a63' : '#85827a',
        brightRed: isDark ? '#ff7a74' : '#cc3b32',
        brightGreen: isDark ? '#7fdba3' : '#3a9460',
        brightYellow: isDark ? '#f3c75a' : '#b8820f',
        brightBlue: isDark ? '#8dbaff' : '#3b78cc',
        brightMagenta: isDark ? '#d8aaf5' : '#9460b5',
        brightCyan: isDark ? '#7fe0e0' : '#2a9494',
        brightWhite: isDark ? '#ffffff' : '#000000'
    };
}

function updateTermTheme() {
    term.options.theme = termPalette();
}
setTheme(localStorage.getItem('theme') || 'jetblack');

function setThemeMenu(open) {
    document.querySelector('.theme-dots')?.classList.toggle('open', open);
    document.getElementById('theme-btn')?.setAttribute('aria-expanded', String(open));
}

document.getElementById('theme-btn')?.addEventListener('click', e => {
    e.stopPropagation();
    setThemeMenu(!document.querySelector('.theme-dots')?.classList.contains('open'));
});

document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && document.querySelector('.theme-dots.open')) {
        setThemeMenu(false);
        document.getElementById('theme-btn')?.focus();
    }
});

document.querySelectorAll('.theme-opt').forEach(btn => {
    btn.addEventListener('click', () => {
        setTheme(btn.dataset.theme);
        setThemeMenu(false);
    });
});

document.addEventListener('click', () => setThemeMenu(false));

// ── TABS ──────────────────────────────────────────────────
const TAB_META = {
    overview: ['Overview',  'Health of this server, its services and your fleet.'],
    manage:   ['Services',  'Deploy, configure and operate the services on this server.'],
    databases: ['Databases', 'Databases ATS makes, protects and backs up on this server, and where each service keeps its data.'],
    docker:   ['Docker',    'Containers, images, volumes and networks on this server.'],
    terminal: ['Terminal',  'Interactive shell on the server. Sessions end after 10 minutes idle.'],
    ai:       ['AI Sessions', 'Claude Code, Codex and Antigravity sessions on the target server: open now, token use by day, month and year, and history. Start one here and ATS keeps it running.'],
    activity: ['Activity',  'What happened: the audit trail, alerts, ATS logs and the raw tables.'],
    settings: ['Settings',  'Your servers, alerts, backups, accounts and this device.']
};
// Pages that were merged into others: an old bookmark or saved tab still lands in the right place.
const TAB_ALIASES = { metrics: 'overview', stats: 'manage', logs: 'activity', audit: 'activity', database: 'activity' };
window.atsTabAlias = name => TAB_ALIASES[name] || name;

function syncHeadHeight() {
    const h = document.querySelector('.site-header');
    if (h) document.documentElement.style.setProperty('--head-h', h.getBoundingClientRect().height + 'px');
}
window.addEventListener('resize', syncHeadHeight);
if (window.ResizeObserver) new ResizeObserver(syncHeadHeight).observe(document.querySelector('.site-header'));
syncHeadHeight();

// ── FRESHNESS ──────────────────────────────────────────────
// One control says how old the data on screen is, turns red when refreshing fails, and refreshes on click.
let lastStamp = 0, staleError = false;
function stamp() { lastStamp = Date.now(); staleError = false; paintFreshness(); }
function paintFreshness() {
    const button = document.getElementById('freshness'), text = document.getElementById('lastUpdated');
    if (!button || !text) return;
    const age = lastStamp ? Math.max(0, Math.round((Date.now() - lastStamp) / 1000)) : null;
    const words = age == null ? 'Loading…' : age < 5 ? 'Updated just now' : age < 60 ? `Updated ${age}s ago` : age < 3600 ? `Updated ${Math.round(age / 60)}m ago` : 'Updated over an hour ago';
    text.textContent = staleError ? (lastStamp ? `Refresh failed · ${words.toLowerCase()}` : 'Refresh failed') : words;
    button.classList.toggle('bad', staleError);
    button.classList.toggle('old', !staleError && age != null && age > 30);
}
setInterval(paintFreshness, 1000);
document.getElementById('freshness')?.addEventListener('click', () => { window.mgAskTools?.(); refreshActive(true); });
document.querySelectorAll('.nav-link').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.nav-link').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.tabcontent').forEach(s => s.classList.remove('active'));
        document.querySelectorAll('.nav-link').forEach(b => b.removeAttribute('aria-current'));
        btn.classList.add('active');
        btn.setAttribute('aria-current', 'page');
        activeTab = btn.dataset.tab;
        // Remember the page where it changes (not by watching clicks), so every way of reaching a tab is covered; switching the
        // target server reloads the page and puts the user back here.
        try { sessionStorage.setItem('ats.activeTab', activeTab); } catch (_) { /* a convenience only */ }
        // A #settings/... link must not outlive the Settings tab: left in the address bar it would pull the next reload back into Settings.
        if (activeTab !== 'settings' && /^#settings(\/|$)/.test(location.hash)) { try { history.replaceState(null, '', location.pathname + location.search); } catch (_) { /* optional */ } }
        const tabEl = document.getElementById('tab-' + activeTab);
        if (tabEl) tabEl.classList.add('active');
        const meta = TAB_META[activeTab];
        if (meta) {
            document.getElementById('pageTitle').textContent = meta[0];
            document.getElementById('pageSub').textContent = meta[1];
        }
        document.querySelector('.page-head').style.display = activeTab === 'terminal' ? 'none' : '';
        lastStamp = 0; staleError = false; paintFreshness();

        if (activeTab === 'terminal') {
            if (!termSwitching && (!socket || !socket.connected)) initTerminal();
            resetTermTimeout();
            if (term && fitAddon) setTimeout(() => { termFit(); term.focus(); }, 50);
        } else {
            refreshActive();
        }
    });
});

// ── PHONE TAB BAR ──────────────────────────────────────────
// Bottom bar mirrors the sidebar buttons; it just clicks the real .nav-link. Settings is in the top bar.
function syncTabbar() {
    document.querySelectorAll('.tb-btn[data-tab]').forEach(b => {
        const on = b.dataset.tab === activeTab;
        b.classList.toggle('active', on);
        if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    window.atsBar?.();                              // layout.js: which buttons fit, and whether the open page is behind More
    document.getElementById('hdrSettings')?.classList.toggle('active', activeTab === 'settings');
    document.body.dataset.tab = activeTab;
}
document.querySelectorAll('.nav-link').forEach(b => b.addEventListener('click', syncTabbar));
document.querySelectorAll('.tb-btn[data-tab]').forEach(b => b.addEventListener('click', () => {
    document.querySelector('.nav-link[data-tab="' + b.dataset.tab + '"]')?.click();
    window.scrollTo(0, 0);
}));
document.getElementById('hdrSettings')?.addEventListener('click', () => { document.querySelector('.nav-link[data-tab="settings"]')?.click(); window.scrollTo(0, 0); });
syncTabbar();

// Active alerts are shown on the Activity button wherever you are.
window.setActivityBadge = count => {
    for (const id of ['activityBadge', 'activityBadgeTb', 'moreBadge']) {
        const el = document.getElementById(id);
        if (!el) continue;
        el.hidden = !count; el.textContent = count > 99 ? '99+' : String(count || '');
        el.title = count ? count + ' active alert' + (count === 1 ? '' : 's') : '';
    }
    const inPane = document.getElementById('alertCount');
    if (inPane) inPane.textContent = count ? String(count) : '';
};

// The Overview and Activity pages are rendered by views.js.

// ── LOADING BAR ────────────────────────────────────────────
// Anything you start (a click, a key, picking a tab or a log) that takes more than a moment shows a thin moving bar at the
// top, so the page never looks stuck while the server is slow. Background refreshes (every few seconds) stay silent: they
// would make the bar flicker for nothing. It is a popover so it also shows above an open dialog (Docker logs, settings).
const atsLoading = (() => {
    const bar = document.createElement('div');
    bar.id = 'atsProgress'; bar.className = 'ats-progress';
    bar.setAttribute('role', 'progressbar'); bar.setAttribute('aria-label', 'Loading');
    const top = typeof bar.showPopover === 'function';
    if (top) bar.popover = 'manual'; else bar.hidden = true;
    document.body.appendChild(bar);
    let pending = 0, lastInput = 0, timer = null, shown = false;
    const show = () => {
        timer = null;
        if (!pending || shown) return;
        shown = true; document.body.classList.add('ats-busy');
        if (top) { try { bar.hidePopover(); bar.showPopover(); } catch (_) { /* already shown */ } } else bar.hidden = false;
    };
    const hide = () => {
        clearTimeout(timer); timer = null;
        if (!shown) return;
        shown = false; document.body.classList.remove('ats-busy');
        if (top) { try { bar.hidePopover(); } catch (_) { /* not shown */ } } else bar.hidden = true;
    };
    const start = () => { pending++; if (!timer && !shown) timer = setTimeout(show, 250); };
    const end = () => { pending = Math.max(0, pending - 1); if (!pending) hide(); };
    for (const type of ['pointerdown', 'click', 'keydown', 'change', 'submit']) addEventListener(type, () => { lastInput = Date.now(); }, true);
    const inner = window.fetch;
    window.fetch = function (input, options) {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const ours = url.startsWith('/') || url.startsWith(location.origin);
        if (!ours || Date.now() - lastInput > 1500) return inner.apply(this, arguments);
        start();
        return inner.apply(this, arguments).then(r => { end(); return r; }, e => { end(); throw e; });
    };
    // for work that is not one fetch (a reconnect, a page switch): atsLoading.track(promise)
    return { track(promise) { start(); return Promise.resolve(promise).finally(end); }, get busy() { return shown; } };
})();
window.atsLoading = atsLoading;

// The block a view shows while it fetches something new, with a calm note if the server takes long.
// loadingBlock('Loading the journal…') → HTML; call loadingSlow(el) after a few seconds to add the note.
function loadingBlock(text) {
    return `<div class="ats-loading-block" role="status" aria-live="polite"><span class="ats-spin" aria-hidden="true"></span><span>${esc(text)}</span>`
        + `<small class="ats-slow" hidden>This is taking longer than usual: the server is busy. It shows up here as soon as it arrives.</small></div>`;
}
function loadingSlowLater(container, ms = 6000) {
    return setTimeout(() => { const note = container && container.querySelector('.ats-loading-block .ats-slow'); if (note) note.hidden = false; }, ms);
}

// ── SAFE FETCH ─────────────────────────────────────────────
// Returns the parsed answer, or null on ANY failure. Why it failed is kept in lastApiError so the tab can say so
// (the backend's own explanation, such as "Selected server is unavailable", used to be thrown away).
let lastApiError = null;
async function api(url) {
    try {
        const r = await fetch(url);
        if (r.status === 401) { window.atsToLogin(); lastApiError = { status: 401, message: 'Your session has ended.' }; return null; }
        if (!r.ok) {
            let message = '';
            try { message = String((await r.json()).error || ''); } catch { /* not JSON */ }
            lastApiError = { status: r.status, message };
            return null;
        }
        const data = await r.json();
        lastApiError = null;
        return data;
    } catch (error) {
        // Changing the target server aborts requests on purpose: that is not an error to show.
        lastApiError = error && error.name === 'AbortError' ? { switching: true }
            : { status: 0, message: error instanceof SyntaxError ? 'The server sent an answer that could not be read.' : 'Cannot reach the Monitor. Check your connection.' };
        return null;
    }
}

// A visible, retryable error on a tab whose data could not be loaded (and its removal when it can).
function tabFailure(tab, failed) {
    const section = document.getElementById('tab-' + tab);
    if (!section) return;
    let box = section.querySelector(':scope > .tab-error');
    if (!failed) {
        if (box) box.remove();
        section.classList.remove('load-failed');
        return;
    }
    if (lastApiError && lastApiError.switching) return;
    staleError = true; paintFreshness();
    const error = lastApiError || {};
    const text = error.message || (error.status ? 'The server answered with an error (HTTP ' + error.status + ').' : 'The data could not be loaded.');
    if (!box) {
        box = document.createElement('div');
        box.className = 'tab-error';
        box.setAttribute('role', 'alert');
        const message = document.createElement('span');
        message.className = 'tab-error-text';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'term-btn';
        retry.textContent = 'Retry';
        retry.addEventListener('click', () => refreshActive(true));
        box.append(message, retry);
        section.prepend(box);
    }
    box.querySelector('.tab-error-text').textContent = 'Could not load this page. ' + text;
    section.classList.add('load-failed');       // hides the loading placeholders, which would otherwise stay forever
}

// ═══════════════════════════════════════════════════════════
//   REAL TERMINAL (XTERM.JS + PTY)
// ═══════════════════════════════════════════════════════════
const TERM_FONT_MIN = 10, TERM_FONT_MAX = 22;
let termFont = parseInt(localStorage.getItem('termFont'), 10) || (window.matchMedia('(max-width: 900px)').matches ? 12 : 14);
let termMods = { ctrl: false, alt: false };
let termToastTimer = null;
let termWasConnected = false;

function termSend(s) {
    if (socket && socket.connected) {
        socket.emit('terminal_input', {input: s});
        resetTermTimeout();
    }
}

function termToast(msg) {
    const el = document.getElementById('term-toast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(termToastTimer);
    termToastTimer = setTimeout(() => { el.hidden = true; }, 1800);
}

function termSetMod(name, on) {
    termMods[name] = on;
    document.querySelector(`.term-keys [data-mod="${name}"]`)?.setAttribute('aria-pressed', String(on));
}

// sticky Ctrl / Alt from the key bar apply to the next typed character
function termApplyMods(data) {
    if (!termMods.ctrl && !termMods.alt) return data;
    let out = data;
    if (termMods.ctrl && data.length === 1) {
        const c = data.toUpperCase().charCodeAt(0);
        if (c >= 64 && c <= 95) out = String.fromCharCode(c - 64);
        else if (data === ' ') out = '\x00';
    }
    if (termMods.alt) out = '\x1b' + out;
    termSetMod('ctrl', false);
    termSetMod('alt', false);
    return out;
}

function termKeySeq(name) {
    const appMode = term.modes && term.modes.applicationCursorKeysMode;
    const arrow = ch => '\x1b' + (appMode ? 'O' : '[') + ch;
    return {
        esc: '\x1b', tab: '\t',
        up: arrow('A'), down: arrow('B'), right: arrow('C'), left: arrow('D'),
        stab: '\x1b[Z', home: '\x1b[H', end: '\x1b[F', pgup: '\x1b[5~', pgdn: '\x1b[6~'
    }[name];
}

async function termCopy() {
    const text = term.getSelection();
    if (!text) { termToast('Select some text first'); return; }
    try {
        await navigator.clipboard.writeText(text);
    } catch (e) {
        // clipboard API needs a secure context; fall back to a hidden textarea
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } catch (_) {}
        ta.remove();
    }
    termToast('Copied');
    term.focus();
}

async function termPaste() {
    try {
        const text = await navigator.clipboard.readText();
        if (text) term.paste(text);
        term.focus();
    } catch (e) {
        term.focus();
        termToast('Browser blocked clipboard. Use Ctrl+Shift+V or long-press to paste');
    }
}

function termFit() {
    if (!fitAddon || !document.getElementById('tab-terminal').classList.contains('active')) return;
    try { fitAddon.fit(); } catch (_) {}
}

function termSetFont(px) {
    termFont = Math.max(TERM_FONT_MIN, Math.min(TERM_FONT_MAX, px));
    localStorage.setItem('termFont', termFont);
    if (term) { term.options.fontSize = termFont; termFit(); }
    document.getElementById('term-font-down').disabled = termFont <= TERM_FONT_MIN;
    document.getElementById('term-font-up').disabled = termFont >= TERM_FONT_MAX;
}

function termShowOverlay(title, sub) {
    document.getElementById('term-overlay-title').textContent = title;
    document.getElementById('term-overlay-sub').textContent = sub;
    document.getElementById('term-overlay').hidden = false;
}
function termHideOverlay() { document.getElementById('term-overlay').hidden = true; }

function termReconnect() {
    if (!term || !socket) { initTerminal(); return; }
    termPaintMode();
    termHideOverlay();
    term.reset();
    if (socket.connected) socket.disconnect();
    socket.connect();
    term.focus();
}

// keep the terminal above the on-screen keyboard on phones
function termSyncViewport() {
    const tab = document.getElementById('tab-terminal');
    const vv = window.visualViewport;
    if (!vv || !tab) return;
    const narrow = window.matchMedia('(max-width: 900px)').matches;
    const keyboard = narrow && vv.height < window.innerHeight - 120;
    tab.classList.toggle('kb-open', keyboard);
    if (keyboard) {
        tab.style.top = vv.offsetTop + 'px';
        tab.style.height = vv.height + 'px';
        tab.style.bottom = 'auto';
    } else {
        tab.style.top = tab.style.height = tab.style.bottom = '';
    }
    termFit();
}

// One socket per view: a fresh shell on the target server, or the view of one AI session (termMode).
function termCreateSocket() {
    if (socket) { socket.off(); if (socket.io) socket.io.off(); socket.disconnect(); }
    const ai = termMode.kind === 'ai';
    const query = ai ? { server: termMode.server, target: 'ai', name: termMode.name } : { server: window.atsTarget.id };
    socket = io('/terminal', { autoConnect: false, forceNew: true, query, reconnectionAttempts: 3 });

    // Always say which server this shell is on: a command typed into the wrong server is the costly mistake here.
    const paintTarget = user => {
        const el = document.getElementById('termTarget'), t = window.atsTarget || {};
        if (!el) return;
        if (ai) {
            el.classList.toggle('global', !termMode.local);
            el.innerHTML = `${esc(termMode.label || 'AI session')} on <b>${esc(termMode.serverName || 'server')}</b>${user ? ' as <b>' + esc(user) + '</b>' : ''}`;
            return;
        }
        const name = (document.querySelector('#activeServer option:checked')?.textContent || '').replace(/ · (Local|Global)$/, '') || 'this server';
        el.classList.toggle('global', !t.local);
        el.innerHTML = `Shell on <b>${esc(name)}</b>${user ? ' as <b>' + esc(user) + '</b>' : ''}`;
    };
    paintTarget('');
    socket.on('terminal_info', info => paintTarget(info && typeof info.user === 'string' ? info.user : ''));
    socket.on('connect', () => {
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = 'CONNECTED';
        statusEl.className = 'term-status connected';
        termHideOverlay();
        if (termWasConnected && !ai) term.write('\r\n\x1b[2m[reconnected: new shell session]\x1b[0m\r\n');
        termWasConnected = true;
        termFit();
        socket.emit('terminal_resize', {cols: term.cols, rows: term.rows});
        resetTermTimeout();
        if (activeTab === 'terminal') term.focus();
    });

    socket.on('connect_error', () => {
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = 'CONNECTION FAILED';
        statusEl.className = 'term-status';
        if (window.atsAccess && !window.atsAccess.terminalOn(window.atsTarget?.id || '')) return termShowOverlay('No terminal here', 'An administrator has not turned on a terminal for you on this server. Choose another server above.');
        termShowOverlay('Unable to connect', 'Check your connection and sign in again if your session expired. Then start a new session.');
    });

    socket.on('terminal_exit', () => {
        socket.disconnect();
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = ai ? 'VIEW CLOSED' : 'SESSION ENDED';
        statusEl.className = 'term-status';
        if (ai) termShowOverlay('View closed', 'The session ended, or it was closed from AI Sessions. If it is still running there, open it again.');
        else termShowOverlay('Session ended', 'Start a new session to open a fresh shell.');
    });

    socket.on('terminal_output', (data) => {
        term.write(String(data));
    });

    socket.io.on('reconnect_failed', () => {
        document.getElementById('term-status').textContent = 'CONNECTION FAILED';
        termShowOverlay('Unable to reconnect', 'The terminal connection could not be restored. Start a new session to retry. If this repeats, the server connection needs attention.');
    });

    socket.on('disconnect', (reason) => {
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = 'DISCONNECTED';
        statusEl.className = 'term-status';
        if (reason === 'io client disconnect') return;
        clearTimeout(termInactivityTimer);
        const reconnecting = socket.active;
        if (ai) termShowOverlay('Connection lost', 'The session keeps running on the server. Reattach to carry on where it is.');
        else termShowOverlay('Connection lost', reconnecting
            ? 'Trying to reconnect. A new connection starts a fresh shell, so unfinished commands are gone.'
            : 'The server closed the connection. Start a new session to reconnect.');
    });

}

// Paint the toolbar for the current view (shell or AI session).
function termPaintMode() {
    const ai = termMode.kind === 'ai';
    document.getElementById('tab-terminal')?.classList.toggle('ai-view', ai);
    const back = document.getElementById('term-ai-back'), stop = document.getElementById('term-ai-stop'), shell = document.getElementById('term-shell-btn');
    if (back) back.hidden = !ai;
    if (stop) stop.hidden = !ai;
    if (shell) shell.hidden = !ai;
    const re = document.getElementById('term-reconnect-btn');
    if (re) { re.textContent = ai ? 'Reattach' : 'Reconnect'; re.title = ai ? 'Attach to this session again' : 'Start a new shell session'; }
    const ob = document.getElementById('term-overlay-btn');
    if (ob) ob.textContent = ai ? 'Reattach' : 'Start new session';
    const hint = document.querySelector('#tab-terminal .term-hint');
    if (hint) { if (!hint.dataset.shell) hint.dataset.shell = hint.textContent; hint.textContent = ai ? 'tmux · kept running by ATS' : hint.dataset.shell; }
}

// Show a view in the terminal tab: {kind:'shell'} or {kind:'ai', server, serverName, local, name, label}.
function termSwitch(mode) {
    termMode = mode;
    termWasConnected = false;
    termPaintMode();
    if (term) {
        term.reset();
        termHideOverlay();
        termCreateSocket();
        socket.connect();
    }
    const nav = document.querySelector('.nav-link[data-tab="terminal"]');
    termSwitching = !!term;                                    // a live socket for the new view exists: the tab must not start another
    try { if (activeTab !== 'terminal' && nav) nav.click(); } finally { termSwitching = false; }
    if (!term) initTerminal();                                 // first use: builds the terminal and connects with termMode
    setTimeout(() => { termFit(); if (term) term.focus(); }, 50);
}
window.atsOpenAiTerminal = opts => termSwitch(Object.assign({ kind: 'ai' }, opts));
window.atsOpenShell = () => termSwitch({ kind: 'shell' });

// Phones: a vertical swipe scrolls. While the program has the mouse (tmux, Claude Code, Codex) it gets wheel events, which
// is what a mouse wheel would send; otherwise xterm's own scrollback moves.
function termTouchScroll(el) {
    let lastY = null, acc = 0, moved = false;
    el.addEventListener('touchstart', e => { if (e.touches.length === 1) { lastY = e.touches[0].clientY; acc = 0; moved = false; } }, { passive: true });
    el.addEventListener('touchmove', e => {
        if (lastY === null || e.touches.length !== 1 || !term) return;
        const y = e.touches[0].clientY, dy = lastY - y;
        lastY = y;
        const tracking = term.modes && term.modes.mouseTrackingMode && term.modes.mouseTrackingMode !== 'none';
        const cell = (term.options.fontSize || 14) * 1.25;
        acc += dy;
        if (Math.abs(acc) < cell) return;
        moved = true;
        const lines = Math.trunc(acc / cell);
        acc -= lines * cell;
        if (tracking) {
            const rect = el.getBoundingClientRect();
            const col = Math.max(1, Math.min(term.cols, Math.floor((e.touches[0].clientX - rect.left) / (rect.width / term.cols)) + 1));
            const row = Math.max(1, Math.min(term.rows, Math.floor((y - rect.top) / (rect.height / term.rows)) + 1));
            const btn = lines > 0 ? 65 : 64;            // content moves up when the finger goes up: wheel down
            termSend(`\x1b[<${btn};${col};${row}M`.repeat(Math.min(Math.abs(lines), 10)));
        } else {
            term.scrollLines(lines);
        }
        e.preventDefault();
    }, { passive: false });
    el.addEventListener('touchend', () => { lastY = null; }, { passive: true });
    // a swipe is not a tap: keep the soft keyboard from popping up after scrolling
    el.addEventListener('click', e => { if (moved) { e.preventDefault(); moved = false; } }, true);
}

function initTerminal() {
    if (!window.atsTarget) { termShowOverlay('Target unavailable', 'Wait for server connectivity or select an available server.'); return; }
    // The terminal libraries are served by this Monitor (static/vendor); if they did not load (an interrupted page load, an
    // extension blocking scripts) say so instead of failing with "Terminal is not defined".
    if (typeof Terminal === 'undefined' || typeof FitAddon === 'undefined' || typeof io === 'undefined') {
        termShowOverlay('Terminal unavailable', 'The terminal scripts did not load. Reload the page; if this keeps happening, check that nothing blocks /static/vendor/ scripts.');
        return;
    }
    if (term) {
        if (socket && !socket.connected) termReconnect();
        return;
    }

    term = new Terminal({
        cursorBlink: true,
        fontFamily: "'IBM Plex Mono', ui-monospace, Menlo, Consolas, monospace",
        fontSize: termFont,
        scrollback: 5000,
        allowProposedApi: true,
        macOptionIsMeta: true,
        theme: termPalette()
    });

    fitAddon = new FitAddon.FitAddon();
    term.loadAddon(fitAddon);
    term.open(document.getElementById('terminal-container'));
    termSetFont(termFont);

    if (document.fonts && document.fonts.load) {
        // re-measure cells once the web font is in (xterm ignores same-value assignments)
        document.fonts.load('13px "IBM Plex Mono"').then(() => {
            const f = term.options.fontFamily;
            term.options.fontFamily = 'monospace';
            term.options.fontFamily = f;
            termFit();
        });
    }
    setTimeout(termFit, 150);
    setTimeout(termFit, 500);

    termCreateSocket();

    term.onData(data => {
        termSend(termApplyMods(data));
    });

    // the pty size follows the visible grid, whatever caused the resize
    term.onResize(({cols, rows}) => {
        if (socket && socket.connected) socket.emit('terminal_resize', {cols, rows});
    });
    window.addEventListener('resize', termFit);
    if (window.visualViewport) {
        window.visualViewport.addEventListener('resize', termSyncViewport);
        window.visualViewport.addEventListener('scroll', termSyncViewport);
    }
    if (window.ResizeObserver) new ResizeObserver(termFit).observe(document.getElementById('terminal-container'));
    termTouchScroll(document.getElementById('terminal-container'));

    // Ctrl+C copies when text is selected (otherwise it is SIGINT); Ctrl+Shift+C always copies.
    // Ctrl+Shift+V is left to the browser's native paste event, which xterm handles.
    term.attachCustomKeyEventHandler((e) => {
        if (e.type !== 'keydown') return true;
        const mod = e.ctrlKey || e.metaKey;
        if (mod && e.shiftKey && e.code === 'KeyV') return false;
        if (mod && (e.shiftKey || e.metaKey || term.hasSelection()) && e.code === 'KeyC') {
            if (term.hasSelection()) { termCopy(); term.clearSelection(); }
            return false;
        }
        return true;
    });

    // Enter on the "session ended" overlay starts a new session
    document.addEventListener('keydown', (e) => {
        if (activeTab !== 'terminal' || e.key !== 'Enter') return;
        if (!document.getElementById('term-overlay').hidden) { e.preventDefault(); e.stopPropagation(); termReconnect(); }
    }, true);

    // toolbar
    document.getElementById('term-clear-btn').addEventListener('click', () => { term.clear(); term.focus(); });
    document.getElementById('term-reconnect-btn').addEventListener('click', termReconnect);
    document.getElementById('term-ai-back')?.addEventListener('click', () => document.querySelector('.nav-link[data-tab="ai"]')?.click());
    document.getElementById('term-shell-btn')?.addEventListener('click', () => window.atsOpenShell());
    document.getElementById('term-ai-stop')?.addEventListener('click', () => {
        if (termMode.kind === 'ai' && typeof aiStopSession === 'function') aiStopSession(termMode.server, termMode.name, termMode.label);
    });
    document.getElementById('term-overlay-btn').addEventListener('click', termReconnect);
    document.getElementById('term-copy-btn').addEventListener('click', termCopy);
    document.getElementById('term-paste-btn').addEventListener('click', termPaste);
    document.getElementById('term-font-down').addEventListener('click', () => { termSetFont(termFont - 1); term.focus(); });
    document.getElementById('term-font-up').addEventListener('click', () => { termSetFont(termFont + 1); term.focus(); });

    const tab = document.getElementById('tab-terminal');
    const keysBtn = document.getElementById('term-keys-btn');
    const fullBtn = document.getElementById('term-full-btn');
    const setKeys = (on) => {
        tab.classList.toggle('keys-on', on);
        keysBtn.setAttribute('aria-pressed', String(on));
        localStorage.setItem('termKeys', on ? '1' : '0');
        termFit();
    };
    // key bar defaults on for touch devices, off for desktops
    const stored = localStorage.getItem('termKeys');
    setKeys(stored === null ? window.matchMedia('(pointer: coarse)').matches : stored === '1');
    keysBtn.addEventListener('click', () => setKeys(!tab.classList.contains('keys-on')));
    fullBtn.addEventListener('click', () => {
        const on = !tab.classList.contains('full');
        tab.classList.toggle('full', on);
        fullBtn.setAttribute('aria-pressed', String(on));
        fullBtn.textContent = on ? 'Collapse' : 'Expand';
        termFit(); term.focus();
    });

    // key bar: pointerdown is cancelled so the soft keyboard stays open
    const keys = document.getElementById('term-keys');
    keys.addEventListener('pointerdown', (e) => { if (e.target.closest('button')) e.preventDefault(); });
    keys.addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.mod) {
            termSetMod(b.dataset.mod, !termMods[b.dataset.mod]);
        } else if (b.dataset.key) {
            termSend(termApplyMods(termKeySeq(b.dataset.key)));
        } else if (b.dataset.ctrl) {
            termSend(String.fromCharCode(b.dataset.ctrl.toUpperCase().charCodeAt(0) - 64));
        } else if (b.dataset.send) {
            termSend(termApplyMods(b.dataset.send));
        }
        term.focus();
    });

    termPaintMode();
    socket.connect();
}

// ═══════════════════════════════════════════════════════════
//   POLLING
// ═══════════════════════════════════════════════════════════
// Every 5 seconds, but never while the browser tab is hidden (each Overview refresh runs checks on the server), and
// slow-changing views (the audit trail, alerts, raw tables) only every 30 seconds unless asked.
function refreshActive(force = false) {
    if (document.hidden && force !== true) return;
    const changed = window.atsFresh.due(activeTab), auto = force !== true;            // something changed since this page was read: read it now, however new it is
    force = force === true || changed;
    if (force) window.atsFresh.read(activeTab);
    if (activeTab === 'overview') fetchOverview(force);
    else if (activeTab !== 'terminal' && typeof askServer === 'function') askServer(force);
    if (activeTab === 'activity') refreshActivity(force);
    if (activeTab === 'docker' && typeof fetchDocker === 'function') fetchDocker();
    if (activeTab === 'manage' && typeof fetchManage === 'function') fetchManage(force);
    if (activeTab === 'databases' && typeof fetchDatabases === 'function') fetchDatabases(force);
    if (activeTab === 'settings' && typeof fetchSettings === 'function') fetchSettings(force, auto);
    if (activeTab === 'ai' && typeof fetchAiSessions === 'function') fetchAiSessions(force);
}

setInterval(refreshActive, 5000);
// fresh.js: a change is done. A part of Settings that read its own list again by itself is not drawn twice, so what it says there stays.
document.addEventListener('ats-changed', ({ detail }) => {
    if (activeTab === 'settings') { if (detail.asked.has(window.settingsList())) window.atsFresh.read('settings'); if (!detail.again) refreshActive(); }
    else if (activeTab !== 'terminal') refreshActive(detail.again || undefined);
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshActive(); });
refreshActive();

function esc(str) {
    if (str == null) return '';
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Authentication expiry is enforced by the server for HTTP and socket sessions.
// Settings checks the current server policy; trusted devices have no browser idle logout.
