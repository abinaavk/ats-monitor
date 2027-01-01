'use strict';
// What the page shows to someone who may not do everything. This is only tidiness: every request is checked by the Monitor itself
// (access.py), so a button that shows by mistake is refused, not dangerous.
(() => {
    const me = window.ATS_ME || { admin: true, grants: [] };
    const GROUPS = ['read', 'control', 'deploy', 'edit', 'create', 'delete', 'secrets', 'data'];
    document.body.classList.toggle('limited', !me.admin);

    // In a service's or database's panel: a class "no-..." for each thing this person may not do with it (access.css hides the buttons).
    function limit(node, can) {
        if (!node) return;
        for (const group of GROUPS) node.classList.toggle('no-' + group, Array.isArray(can) && !can.includes(group));
        readOnly(node);
    }

    // Settings they may see but not change: the fields cannot be edited, and the page says so. Without this the form took changes that had no way
    // to be saved. The panes are drawn later and again, so they are looked at whenever something in the panel changes.
    const FORMS = '#mgp-config, #mgp-resources, #mgp-private, #mgOperationsForm';
    let watching = null;
    function readOnly(panel) {
        if (me.admin) return;
        for (const form of panel.querySelectorAll(FORMS)) {
            const locked = panel.classList.contains('no-edit');
            for (const field of form.querySelectorAll('input, select, textarea, button')) if (locked && !field.disabled) { field.disabled = true; field.dataset.locked = '1'; }
            if (locked && form.childElementCount && !form.querySelector(':scope > .acc-readonly')) {
                const note = document.createElement('p');
                note.className = 'mg-note acc-readonly';
                note.textContent = 'You can see these settings but not change them. An administrator can give you "Change settings" for this service.';
                form.prepend(note);
            }
        }
        const auto = panel.querySelector('#hkAuto');
        if (auto && panel.classList.contains('no-edit')) auto.disabled = true;
        if (!watching) { watching = new MutationObserver(() => readOnly(panel)); watching.observe(panel, { childList: true, subtree: true }); }
    }

    // May they make a new service / database on the server being viewed?
    function mayCreate(kind) {
        const server = window.atsTarget && window.atsTarget.id;
        return me.admin || (me.grants || []).some(g => g.kind === kind && g.perms.includes('create') && (g.server === '*' || !server || g.server === server));
    }
    // May they do this with this service / database on the server being viewed?
    function may(group, kind, name) {
        const server = window.atsTarget && window.atsTarget.id;
        return me.admin || (me.grants || []).some(g => g.kind === kind && g.perms.includes(group) && (g.name === '*' || g.name === name) && (g.server === '*' || !server || g.server === server));
    }
    function paint() {
        document.body.classList.toggle('no-new-service', !mayCreate('service'));
        document.body.classList.toggle('no-new-database', !mayCreate('database'));
    }
    paint();
    window.atsServerReady?.then(paint, () => {});

    // The one page of an administrator's menu that can be given to someone else: a terminal, limited and only on some servers.
    const terminals = (me.grants || []).filter(g => g.kind === 'terminal').map(g => g.server);
    if (!me.admin && terminals.length) document.querySelectorAll('[data-tab="terminal"][data-admin]').forEach(b => b.removeAttribute('data-admin'));

    if (!me.admin) {
        document.querySelectorAll('#stNavList .st-group').forEach(group => { if (!group.querySelector('[data-settings]:not([data-admin])')) group.querySelector('.st-group-title')?.setAttribute('hidden', ''); });      // a heading over nothing
        // Pages and settings that are for administrators are not on this person's menu, so a remembered or linked one opens the nearest that is.
        const hidden = name => !!document.querySelector(`.nav-link[data-tab="${name}"][data-admin]`);
        try {
            if (hidden(sessionStorage.getItem('ats.activeTab'))) sessionStorage.setItem('ats.activeTab', 'overview');
            sessionStorage.setItem('ats.activityPane', 'full');
            if (document.querySelector(`[data-settings="${CSS.escape(sessionStorage.getItem('ats.settingsSection') || 'general')}"][data-admin]`)) sessionStorage.setItem('ats.settingsSection', 'account');
        } catch (_) { /* a convenience only */ }
        const link = /^#settings\/([a-z]+)$/.exec(location.hash);
        if (link && document.querySelector(`[data-settings="${link[1]}"][data-admin]`)) history.replaceState(null, '', '#settings/account');
    }
    window.atsAccess = { me, limit, mayCreate, may, terminalOn: server => me.admin || terminals.includes(server) || !server && terminals.includes('this') };
})();
