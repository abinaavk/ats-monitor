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

function resetTermTimeout() {
    clearTimeout(termInactivityTimer);
    termInactivityTimer = setTimeout(() => {
        if (socket && socket.connected) {
            socket.disconnect();
            if (term) termShowOverlay('Session timed out', 'Closed after 10 minutes without typing. Start a new session to continue.');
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

// ── CLOCK ──────────────────────────────────────────────────
function updateClock() {
    const el = document.getElementById('clock');
    if (el) el.textContent = new Date().toLocaleTimeString('en-GB');
}
setInterval(updateClock, 1000);
updateClock();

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
        cursor: v('--accent'),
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
    overview: ['Overview',  'Live state of every service on this host.'],
    manage:   ['Manage',    'Deploy, configure and operate the services on this host.'],
    metrics:  ['Metrics',   'Pass / warn / fail checks across disk, network, services and the database.'],
    logs:     ['Logs',      'Tail of the ATS, security and Prometheus logs.'],
    audit:    ['Audit',     'Who did what, and when.'],
    database: ['Database',  'Read-only view of the monitor tables.'],
    stats:    ['Stats',     'Per-service performance, deployments and backups.'],
    docker:   ['Docker',    'Containers, images, volumes and networks on this host.'],
    settings: ['Settings', 'Application preferences, account and device security.'],
    terminal: ['Terminal',  'Interactive shell on the server. Sessions end after 10 minutes idle.']
};

function syncHeadHeight() {
    const h = document.querySelector('.site-header');
    if (h) document.documentElement.style.setProperty('--head-h', h.getBoundingClientRect().height + 'px');
}
window.addEventListener('resize', syncHeadHeight);
if (window.ResizeObserver) new ResizeObserver(syncHeadHeight).observe(document.querySelector('.site-header'));
syncHeadHeight();

function stamp() {
    const el = document.getElementById('lastUpdated');
    if (el) el.textContent = new Date().toLocaleTimeString('en-GB');
}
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
        if (activeTab !== 'settings' && /^#settings\//.test(location.hash)) { try { history.replaceState(null, '', location.pathname + location.search); } catch (_) { /* optional */ } }
        const tabEl = document.getElementById('tab-' + activeTab);
        if (tabEl) tabEl.classList.add('active');
        const meta = TAB_META[activeTab];
        if (meta) {
            document.getElementById('pageTitle').textContent = meta[0];
            document.getElementById('pageSub').textContent = meta[1];
        }
        document.querySelector('.page-head').style.display = activeTab === 'terminal' ? 'none' : '';

        if (activeTab === 'terminal') {
            if (!socket || !socket.connected) initTerminal();
            resetTermTimeout();
            if (term && fitAddon) setTimeout(() => { termFit(); term.focus(); }, 50);
        } else {
            refreshActive();
        }
    });
});

// ── PHONE TAB BAR ──────────────────────────────────────────
// Bottom bar mirrors the sidebar buttons; it just clicks the real .nav-link.
const MORE_TABS = ['logs', 'metrics', 'audit', 'database', 'stats', 'settings'];
function setMoreSheet(open) {
    const sheet = document.getElementById('moreSheet'), back = document.getElementById('moreBackdrop'), btn = document.getElementById('tbMore');
    if (!sheet) return;
    sheet.hidden = back.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
}
function syncTabbar() {
    document.querySelectorAll('.tb-btn[data-tab]').forEach(b => {
        const on = b.dataset.tab === activeTab;
        b.classList.toggle('active', on);
        if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    document.getElementById('tbMore')?.classList.toggle('active', MORE_TABS.includes(activeTab));
    document.querySelectorAll('.ms-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === activeTab));
    document.body.dataset.tab = activeTab;
}
document.querySelectorAll('.nav-link').forEach(b => b.addEventListener('click', syncTabbar));
document.querySelectorAll('.tb-btn[data-tab], .ms-btn').forEach(b => b.addEventListener('click', () => {
    setMoreSheet(false);
    document.querySelector('.nav-link[data-tab="' + b.dataset.tab + '"]')?.click();
    window.scrollTo(0, 0);
}));
document.getElementById('tbMore')?.addEventListener('click', () => setMoreSheet(document.getElementById('moreSheet').hidden));
document.getElementById('moreBackdrop')?.addEventListener('click', () => setMoreSheet(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape') setMoreSheet(false); });
syncTabbar();

// The Overview, Metrics, Logs, Audit, Database and Stats tabs are rendered by views.js.

// ── SAFE FETCH ─────────────────────────────────────────────
// Returns the parsed answer, or null on ANY failure. Why it failed is kept in lastApiError so the tab can say so
// (the backend's own explanation, such as "Selected server is unavailable", used to be thrown away).
let lastApiError = null;
async function api(url) {
    try {
        const r = await fetch(url);
        if (r.status === 401) { window.location.assign('/login'); lastApiError = { status: 401, message: 'Your session has ended.' }; return null; }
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
        retry.addEventListener('click', refreshActive);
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
        home: '\x1b[H', end: '\x1b[F', pgup: '\x1b[5~', pgdn: '\x1b[6~'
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

function initTerminal() {
    if (!window.atsTarget) { termShowOverlay('Target unavailable', 'Wait for server connectivity or select an available server.'); return; }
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

    socket = io('/terminal', { autoConnect: false, forceNew: true, query: {server: window.atsTarget.id}, reconnectionAttempts: 3 });

    socket.on('connect', () => {
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = 'CONNECTED';
        statusEl.className = 'term-status connected';
        termHideOverlay();
        if (termWasConnected) term.write('\r\n\x1b[2m[reconnected: new shell session]\x1b[0m\r\n');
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
        termShowOverlay('Unable to connect', 'Check your connection and sign in again if your session expired. Then start a new session.');
    });

    socket.on('terminal_exit', () => {
        socket.disconnect();
        const statusEl = document.getElementById('term-status');
        statusEl.textContent = 'SESSION ENDED';
        statusEl.className = 'term-status';
        termShowOverlay('Session ended', 'Start a new session to open a fresh shell.');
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
        termShowOverlay('Connection lost', reconnecting
            ? 'Trying to reconnect. A new connection starts a fresh shell, so unfinished commands are gone.'
            : 'The server closed the connection. Start a new session to reconnect.');
    });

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

    socket.connect();
}

// ═══════════════════════════════════════════════════════════
//   POLLING
// ═══════════════════════════════════════════════════════════
function refreshActive() {
    if (activeTab === 'overview' || activeTab === 'metrics') fetchOverview();
    if (activeTab === 'logs') fetchLogs();
    if (activeTab === 'audit') fetchAudit();
    if (activeTab === 'database') fetchDatabase();
    if (activeTab === 'stats') fetchStats();
    if (activeTab === 'docker' && typeof fetchDocker === 'function') fetchDocker();
    if (activeTab === 'manage' && typeof fetchManage === 'function') fetchManage();
    if (activeTab === 'settings' && typeof fetchSettings === 'function') fetchSettings();
}

setInterval(refreshActive, 5000);
refreshActive();

function esc(str) {
    if (str == null) return '';
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Authentication expiry is enforced by the server for HTTP and socket sessions.
// Settings checks the current server policy; trusted devices have no browser idle logout.
