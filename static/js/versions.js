'use strict';
// Settings → Servers → Versions: what this Monitor runs, what is out for it and for ATS, and what changed in each (versions.py).
(() => {
    const box = document.getElementById('versionsBox');
    if (!box) return;
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const number = v => /^v\d+\.\d+\.\d+$/.test(v || '') ? v.slice(1).split('.').reduce((sum, part) => sum * 10000 + +part, 0) : 0;
    const day = text => { const at = new Date(text + 'T12:00:00'); return Number.isNaN(+at) ? '' : at.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' }); };
    let data = null;

    function changes(list) {
        const ul = el('ul', 'version-changes');
        for (const text of list) ul.append(el('li', '', text));
        return ul;
    }
    // The versions after `from` up to `to`, newest first: what an update from one to the other brings.
    function between(part, from, to) {
        return ((data && data[part]) || []).filter(v => number(v.version) <= number(to) && (number(from) ? number(v.version) > number(from) : v.version === to));
    }
    function whatsNew(part, from, to, open) {
        const rows = between(part, from, to).filter(v => v.changes.length);
        if (!rows.length) return null;
        const more = el('details', 'version-more'); more.open = !!open;
        more.append(el('summary', '', `What ${to} brings`));
        for (const v of rows) { if (rows.length > 1) more.append(el('h5', '', v.version)); more.append(changes(v.changes)); }
        return more;
    }
    function history(list, runs) {
        const more = el('details', 'version-more version-all'); more.append(el('summary', '', `All versions (${list.length})`));
        for (const v of list) {
            const head = el('h5', '', v.version); if (v.at) head.append(el('small', '', ' ' + day(v.at))); if (v.version === runs) head.append(el('small', '', ' runs here'));
            more.append(head, v.changes.length ? changes(v.changes) : el('p', 'srv-muted', 'No notes.'));
        }
        return more;
    }
    function command(text) {
        const row = el('div', 'version-command'), code = el('code', '', text), copy = el('button', 'term-btn srv-mini', 'Copy'); copy.type = 'button';
        copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(text); copy.textContent = 'Copied'; } catch (_) { getSelection().selectAllChildren(code); copy.textContent = 'Selected'; } setTimeout(() => { copy.textContent = 'Copy'; }, 2000); });
        row.append(code, copy); return row;
    }
    function draw() {
        const head = el('div', 'fleet-head'), title = el('h3', '', 'Versions'); title.id = 'versionsTitle';
        head.append(title, el('p', 'srv-hint', 'An update installs the newest finished version, never work that is still being made.'));
        const parts = [head], here = data.here, grid = el('div', 'version-grid');

        const mon = el('div', 'version-card'), ats = el('div', 'version-card');
        mon.append(el('h4', '', 'This Monitor'), el('p', 'version-now', here.version || here.short || 'Unknown'));
        if (here.waiting) {
            const flag = el('span', 'srv-badge', `${here.waiting} is out`); flag.dataset.tone = 'warn'; mon.querySelector('.version-now').append(' ', flag);
            const news = whatsNew('monitor', here.version, here.waiting, true); if (news) mon.append(news);
            if (here.docker) mon.append(el('p', 'fleet-note', 'To install it, run this on the machine the Monitor runs on, in the folder you cloned it to. It is away for under a minute, and your sites keep running.'), command('sudo python3 docker/update.py'));
            else mon.append(el('p', 'fleet-note', data.control ? 'Update its folder with git and restart its two services.' : 'Update on this server installs it together with ATS.'));
        } else mon.append(el('p', 'fleet-note', !data.monitor.length ? 'No numbered version is out yet. Until the first one, it follows the newest merged code.' : here.version === data.monitor[0].version ? 'This is the newest one.' : here.ahead ? `It holds everything of ${data.monitor[0].version}, and newer work. It waits for the next version.` : `The newest one is ${data.monitor[0].version}.`));
        if (here.docker && here.version && !here.waiting) { const back = el('details', 'version-more'); back.append(el('summary', '', 'Go back to the version before'), el('p', 'fleet-note', 'Run this in the same folder. Your servers, sign-in and settings are kept.'), command('sudo python3 docker/update.py --back')); mon.append(back); }
        if (data.monitor.length) mon.append(history(data.monitor, here.version));

        ats.append(el('h4', '', 'ATS, on your servers'), el('p', 'version-now', data.ats.length ? data.ats[0].version : 'No version yet'));
        ats.append(el('p', 'fleet-note', data.ats.length ? 'The newest one. Update beside a server, above, installs it there.' : 'No numbered version is out yet. Until the first one, Update installs the newest merged code, as before.'));
        if (data.ats.length) ats.append(history(data.ats));
        grid.append(mon, ats); parts.push(grid);

        const foot = el('p', 'fleet-note version-foot', data.error ? `The list could not be read just now. ${data.error}.` : data.checked ? `Looked at GitHub at ${new Date(data.checked * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}.` : 'Looking at GitHub for the first time.');
        if (data.error) foot.dataset.tone = 'warn';
        const look = el('button', 'term-btn srv-mini', 'Look again'); look.type = 'button';
        look.addEventListener('click', async () => { look.disabled = true; try { await window.atsServers.change('/api/versions/check', {}); await load(); } catch (error) { window.atsServers.show(error.message, true); } look.disabled = false; });
        foot.append(' ', look); parts.push(foot);
        box.hidden = false; box.replaceChildren(...parts);
    }
    async function load() {
        if (window.ATS_ME && !window.ATS_ME.admin) return;
        try { data = await window.atsServers.json('/api/versions'); } catch (error) { box.hidden = true; return; }
        draw(); document.dispatchEvent(new Event('ats-versions'));
        if (!data.checked && !data.error) setTimeout(load, 5000);
    }
    window.atsVersions = { whatsNew, load, newer: (a, b) => number(a) > number(b) && number(b) > 0 };
    document.addEventListener('click', event => { if (event.target.closest('[data-settings="servers"]')) load(); });
    if (window.atsServers) load(); else document.addEventListener('ats-servers-ready', load, { once: true });
})();
