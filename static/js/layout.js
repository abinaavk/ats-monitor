'use strict';
// Where things are: the phone's bottom bar, and the list that finds every page, setting and service (More on a phone, / or Ctrl+K on a
// computer). Everything in it is read from the menus of the page, in their order, so what an account does not have is not in it either.
(() => {
    const $ = id => document.getElementById(id);
    const all = (selector, root = document) => [...root.querySelectorAll(selector)];
    const limited = document.body.classList.contains('limited');
    const mine = button => !(limited && button.hasAttribute('data-admin'));
    const phone = matchMedia('(max-width:900px)');

    // ── the bar: five buttons at most, each wide enough for a thumb. The pages are in the order they are used, the rest is behind More ──
    const BAR = 5, more = $('tbMore');
    window.atsBar = () => {
        const pages = all('.tb-btn[data-tab]').filter(mine), fit = pages.length > BAR ? BAR - 1 : BAR;
        pages.forEach((button, i) => { button.hidden = i >= fit; });
        more.hidden = pages.length <= BAR;
        const behind = !pages.slice(0, fit).some(button => button.dataset.tab === activeTab);
        more.classList.toggle('active', behind);
        if (behind) more.setAttribute('aria-current', 'page'); else more.removeAttribute('aria-current');
    };
    window.atsBar();

    // ── what folds on a phone ──
    // Tabs: the ones used most and the open one stay in sight, "More" shows the rest. Filters: one button, which says how many are set.
    // A computer has room for all of them, so there the buttons are not shown (layout.css).
    const fold = (button, open) => button.setAttribute('aria-expanded', String(open));
    document.addEventListener('click', event => {
        const tabs = event.target.closest?.('.tabs-fold'), filters = event.target.closest?.('[data-folds]');
        if (tabs) {
            const button = tabs.querySelector('.tabs-more'), open = event.target === button && !tabs.classList.contains('open');
            tabs.classList.toggle('open', open); fold(button, open);
            if (open) (tabs.querySelector('[role=tab]:not([data-main]):not([hidden])') || button).focus({ preventScroll: true });
        }
        if (filters) { const open = filters.getAttribute('aria-expanded') !== 'true'; fold(filters, open); $(filters.dataset.folds).classList.toggle('open', open); }
        countFilters();
    });
    const changed = select => select.selectedIndex > Math.max(0, [...select.options].findIndex(o => o.defaultSelected));
    const countFilters = () => requestAnimationFrame(() => all('[data-folds]').forEach(button => {
        const n = all('select:not([data-not-a-filter])', $(button.dataset.folds)).filter(changed).length, mark = button.querySelector('b');
        mark.hidden = !n; mark.textContent = n || '';
    }));
    document.addEventListener('change', countFilters);
    const termMore = $('term-more-btn');
    termMore.addEventListener('click', () => { const open = termMore.getAttribute('aria-expanded') !== 'true'; fold(termMore, open); termMore.closest('.term-toolbar').classList.toggle('open', open); termFit(); });

    // In the Android app, its own two screens are in the list too. The app then needs no bar of its own under this one.
    const phoneApp = typeof window.ATSApp?.hasMenu === 'function' ? window.ATSApp : null;
    if (phoneApp) phoneApp.hasMenu();
    const APP_SCREENS = [['App settings', 'settings', 'Address, alerts on this phone, lock, sign out', 'notification fingerprint password'], ['Servers', 'servers', 'Which are online, at a glance', 'status']];

    // ── the places ──
    const press = selector => document.querySelector(selector)?.click();
    const openTab = tab => press(`.nav-link[data-tab="${tab}"]`);
    // Scrolls to a card as soon as it is there: most are drawn once their server has answered.
    function show(id, until = Date.now() + 4000) {
        const el = $(id);
        if (el && el.offsetParent && el.childElementCount) { setTimeout(() => el.scrollIntoView({ block: 'start', behavior: 'smooth' }), 250); return; }
        if (Date.now() < until) setTimeout(() => show(id, until), 150);
    }
    function openSection(name, id) {
        openTab('settings'); press(`#tab-settings [data-settings="${name}"]`);
        window.scrollTo(0, 0);
        if (id) show(id);
    }
    // What stands inside a section of Settings and has no line of its own in the list: [name, section, card, other words for it].
    const INSIDE = [
        ['Updates of ATS', 'servers', 'fleetOverview', 'update version install new'],
        ['Versions', 'servers', 'versionsBox', 'changelog what is new monitor version'],
        ['Linux updates', 'general', 'stLinux', 'security updates apt patches reboot'],
        ['"Back soon" page', 'general', 'stSoon', 'down offline maintenance error'],
        ['Host tools', 'general', 'stHostTools', 'install docker rclone node compose cloudflared git'],
        ['Outside check', 'alerts', 'outsideCheck', 'power internet cut silent cloudflare worker'],
        ['Pages that fail', 'alerts', 'fleetAlerts', 'error alerts 500 site up cloudflare'],
        ['Muted issues', 'alerts', 'fleetAlerts', 'mute unmute'],
        ['AI session alerts', 'alerts', 'aiNotifyCard', 'notification browser'],
        ['Backup schedules', 'backups', 'intBkCard', 'rclone google drive every'],
        ['Backup tests', 'backups', 'bvTestsCard', 'restore test come back'],
        ['Uploaded backups', 'backups', 'bvUploadsCard', 'give back remote'],
        ['Recovery keys', 'backups', 'bvKeysCard', 'encrypted key passphrase'],
        ['Registry backup', 'backups', 'fleetBackup', 'monitor itself servers list'],
        ['Pushes and webhooks', 'integrations', 'intPushCard', 'github push missed check webhook'],
        ['Cloudflare token and DNS records', 'integrations', 'intCfCard', 'zone record domain'],
        ['GitHub', 'integrations', 'intGithub', 'connect disconnect account repositories'],
        ['Forgejo and Gitea', 'integrations', 'intGitCard', 'git host token'],
        ['Repositories in use', 'integrations', 'intUseCard', 'branch auto update deploy'],
        ['Change your password', 'account', 'stPwForm', 'login'],
        ['How long a device stays signed in', 'devices', 'stPolicyStandard', 'security trusted standard session expire'],
        ['Install the app', 'appearance', 'pwaCard', 'pwa home screen desktop']
    ];
    function places() {
        const pages = all('.nav-links .nav-link').filter(mine).map(b => {
            const tab = b.dataset.tab, button = document.querySelector(`.tb-btn[data-tab="${tab}"]`);
            return { group: 'Pages', tab, title: b.firstChild.textContent.trim(), note: TAB_META[tab][1], icon: (button || $('hdrSettings')).querySelector('svg'), onBar: phone.matches && button && !button.hidden,
                badge: tab === 'activity' && !$('activityBadge').hidden ? $('activityBadge').textContent : '', go: () => openTab(tab) };
        });
        const may = window.atsAccess?.mayCreate || (() => true), start = [];
        const begin = (title, words, tab, id) => start.push({ group: 'Actions', title, words, go: () => { openTab(tab); $(id)?.click(); } });
        if (may('service')) begin('Deploy a service', 'new site app repository', 'manage', 'mgDeployBtn');
        if (!limited) begin('Install an app', 'app store jellyfin music films passwords', 'manage', 'mgStoreBtn');
        if (!limited) begin('New AI session', 'claude codex antigravity start', 'ai', 'aiNewBtn');
        if (may('database')) begin('New database', 'postgres mysql create', 'databases', 'dbNewBtn');
        if (!limited) start.push({ group: 'Actions', title: 'Add a server', words: 'join code pair', go: () => { openSection('servers'); setTimeout(() => $('addServerJump').click(), 300); } });
        if (phoneApp) start.push(...APP_SCREENS.map(([title, screen, note, words]) => ({ group: 'This app', title, note, words, go: () => phoneApp.open(screen) })));
        const titleOf = b => (b.querySelector('span') || b.firstChild).textContent.trim();
        const place = (b, group, note) => ({ group, settings: true, title: titleOf(b), note, words: b.dataset.keywords, go: () => openSection(b.dataset.settings) });
        // A page of the menu that several parts share gives each of them, under its own name.
        const settings = all('#stNavList .st-group').flatMap(g => { const group = g.querySelector('.st-group-title').textContent; return all('.term-btn', g).filter(mine).flatMap(b => b.dataset.page
            ? all(`#stBar [data-of="${b.dataset.page}"]`).filter(mine).map(part => place(part, group, titleOf(b))) : [place(b, group, b.querySelector('small').textContent)]); });
        const has = new Set(all('#tab-settings [data-settings]').filter(mine).map(b => b.dataset.settings));
        const inside = INSIDE.filter(([, section, card]) => has.has(section) && $(card)).map(([title, section, card, words]) => ({ group: 'Inside Settings', found: true, title, words, note: titleOf($('st-nav-' + section)), go: () => openSection(section, card) }));
        if (has.has('general')) inside.push({ group: 'Inside Settings', found: true, title: 'Cloudflare tunnels', words: 'tunnel route account', note: 'Git & DNS', go: () => { openSection('integrations'); window.openSettings?.('cf'); } },
            { group: 'Inside Settings', found: true, title: 'Host settings', words: 'domain storage defaults workers memory runtime', note: 'This server', go: () => { openSection('general'); window.openSettings?.(); } });
        const out = $('hdrSignOut');            // on a phone the bar at the top has no room for it
        if (!out.hidden) inside.push({ group: 'Inside Settings', found: true, title: 'Sign out', words: 'log out leave', note: 'Account', go: () => out.click() });
        const panes = all('#actTabs [data-act-pane]').filter(mine).map(b => ({ group: 'Inside a page', found: true, title: b.firstChild.textContent.trim(), note: 'Activity', go: () => { openTab('activity'); window.vwShowActPane(b.dataset.actPane); } }));
        if (pages.some(p => p.tab === 'docker')) panes.push(...all('.dk-tab').map(b => ({ group: 'Inside a page', found: true, title: b.firstChild.textContent.trim().toLowerCase().replace(/^./, c => c.toUpperCase()), note: 'Docker', go: () => { openTab('docker'); b.click(); } })));
        const services = [...vwKnownServices].sort((a, b) => a.localeCompare(b)).map(name => ({ group: 'Services', found: true, title: name, go: () => vwOpenService(name) }));
        return [...pages, ...start, ...services, ...settings, ...inside, ...panes];
    }

    // ── the list ──
    const box = $('finder'), input = $('fdInput'), list = $('fdList'), none = $('fdNone');
    let known = [];
    const words = text => text.toLowerCase().split(/\s+/).filter(Boolean);
    function matches(query) {
        const wanted = words(query), rank = p => { const t = p.title.toLowerCase(); return t.startsWith(wanted[0]) ? 0 : t.includes(wanted[0]) ? 1 : 2; };
        return known.filter(p => { const text = `${p.title} ${p.note || ''} ${p.words || ''}`.toLowerCase(); return wanted.every(w => text.includes(w)); })
            .map((p, i) => ({ p, i, r: rank(p) })).sort((a, b) => a.r - b.r || a.i - b.i).map(x => x.p).slice(0, 24);
    }
    function row(place) {
        const b = document.createElement('button'), text = document.createElement('span'), title = document.createElement('b');
        b.type = 'button'; b.className = place.icon && !input.value.trim() ? 'fd-tile' : 'fd-row';
        if (place.icon) b.append(place.icon.cloneNode(true));
        title.textContent = place.title; text.append(title);
        const note = input.value.trim() && !place.tab ? [place.note, place.settings ? 'Settings' : place.found ? '' : place.group].filter(Boolean).join(' · ') : place.icon && !input.value.trim() ? '' : place.note;
        if (note) { const small = document.createElement('small'); small.textContent = note; text.append(small); }
        b.append(text);
        if (place.badge) { const n = document.createElement('span'); n.className = 'nav-badge'; n.textContent = place.badge; b.append(n); }
        b.addEventListener('click', () => { box.close(); place.go(); });
        return b;
    }
    function draw() {
        const query = input.value.trim();
        let shown = query ? matches(query) : known.filter(p => !p.found && !p.onBar);
        // A thumb has few lines to look through: the pages that are not on the bar, what can be started, and the settings that are used most.
        if (!query && phone.matches) { const first = shown.find(p => p.settings)?.group; shown = shown.filter(p => !p.settings || p.group === first); }
        const groups = new Map();
        for (const p of shown) { const g = query ? '' : p.group; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(p); }
        list.replaceChildren(...[...groups].map(([name, rows]) => {
            const section = document.createElement('section'), lines = document.createElement('div');
            if (name) { const h = document.createElement('h2'); h.textContent = name; section.append(h); section.setAttribute('aria-label', name); }
            lines.className = !query && rows[0].icon ? 'fd-tiles' : !query && name === 'Actions' ? 'fd-starts' : 'fd-rows';
            lines.append(...rows.map(row)); section.append(lines);
            return section;
        }));
        list.scrollTop = 0;
        none.textContent = query ? (shown.length ? `${shown.length} found` : 'Nothing matches. Try another word.') : '';
        none.classList.toggle('sr-only', !query || shown.length > 0);
    }
    async function open() {
        if (box.open) return;
        known = places(); input.value = ''; draw();
        // On a phone the keyboard stays away until the box is tapped: most of the time the page is one tap from here.
        input.toggleAttribute('autofocus', !phone.matches); $('fdClose').toggleAttribute('autofocus', phone.matches);
        box.showModal();
        if (vwKnownServices.size) return;
        const d = await api('/api/overview');                       // opened before the Overview was: its list of services is not there yet
        if (d && Array.isArray(d.services)) { vwKnownServices = new Set(d.services.map(s => s.name)); known = places(); if (box.open && input.value.trim()) draw(); }
    }
    all('[data-find]').forEach(b => b.addEventListener('click', open));
    input.addEventListener('input', draw);
    $('fdClose').addEventListener('click', () => box.close());
    box.addEventListener('click', event => { if (event.target === box) box.close(); });
    box.addEventListener('keydown', event => {
        const rows = all('#fdList button'), at = rows.indexOf(document.activeElement);
        if (event.key === 'Enter' && document.activeElement === input) { event.preventDefault(); if (input.value.trim()) rows[0]?.click(); return; }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' || !rows.length) return;
        event.preventDefault();
        const next = at + (event.key === 'ArrowDown' ? 1 : -1);
        (next < 0 ? input : rows[Math.min(next, rows.length - 1)]).focus();
    });
    document.addEventListener('keydown', event => {
        const ctrlK = (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k';
        const slash = event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey;
        if (!ctrlK && !slash || document.querySelector('dialog[open]')) return;
        const where = event.target.closest ? event.target : document.body;
        if (where.closest('.xterm') || activeTab === 'terminal') return;                 // the shell uses both
        if (slash && (activeTab === 'settings' || where.closest('input, textarea, select, [contenteditable]'))) return;      // Settings searches its own list with /
        event.preventDefault(); open();
    });
})();
