'use strict';
// Settings → Load balancing: choose a site and the servers that run it, then each copy's health, version and place in rotation.
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
    let servers = [], timer = null, checked = null, turn = 0, drawn = '';

    async function call(path, method = 'GET', body) {
        const r = await fetch('/api/balance' + path, {method, credentials: 'same-origin',
            headers: Object.assign({'X-Requested-With': 'ats-monitor'}, body ? {'Content-Type': 'application/json'} : {}),
            body: body ? JSON.stringify(body) : undefined});
        const data = await r.json().catch(() => ({}));
        if (r.status === 401) { window.atsToLogin?.(); throw new Error('Sign in again to continue.'); }
        if (!r.ok || data.ok === false) throw Object.assign(new Error(data.error || `Request failed (HTTP ${r.status})`), { code: data.code });
        return data.data;
    }
    const button = (text, work, cls = '') => {
        const b = el('button', 'term-btn lb-btn' + (cls ? ' ' + cls : ''), text);
        b.type = 'button';
        b.addEventListener('click', async () => {
            b.disabled = true;
            try { await work(); } catch (e) { say(e.message, true); }
            finally { b.disabled = false; refresh(); }
        });
        return b;
    };

    // ── what a site keeps on its server ──────────────────────────────────────
    function verdict(check, chosen) {
        const box = el('div', 'lb-check lb-' + check.verdict);
        box.setAttribute('role', check.verdict === 'data' ? 'alert' : 'note');
        box.append(el('strong', '', {ready: 'Nothing found that ties this site to one server.',
            care: 'This site can run on several servers, with a catch.',
            data: 'This site stores data on its own server.'}[check.verdict]));
        if (check.verdict === 'data') {
            box.append(el('p', '', chosen ? 'Each server has its own separate data. What someone saves on one copy is missing on the others.'
                : 'Each copy would start empty and keep its own separate data. What someone saves on one copy would be missing on the others, and seem to disappear when they are sent to another server. Move the data to a shared database first.'));
        }
        if (check.reasons.length) {
            const list = el('ul');
            for (const r of check.reasons) {
                const li = el('li', '', r.text + ' ');
                if (r.source) li.append(el('code', '', r.source));
                list.append(li);
            }
            box.append(list);
        }
        return box;
    }

    // ── sites already balanced ───────────────────────────────────────────────
    function serverRow(g, s) {
        const row = el('li', 'lb-server');
        const head = el('div', 'lb-line');
        const name = el('span', 'lb-name');
        const dot = el('span', 'lb-dot lb-' + s.state); dot.setAttribute('aria-hidden', 'true');
        name.append(dot, el('strong', '', s.name));
        if (s.main) name.append(el('span', 'st-badge', 'Main server'));
        const facts = el('span', 'lb-facts', s.words);
        head.append(name, facts);
        const more = el('dl', 'lb-more');
        const fact = (label, value, cls) => { const d = el('div'); d.append(el('dt', '', label), el('dd', cls, value)); more.append(d); };
        const asked = s.healthy != null;                       // until its first answer nothing is known, and nothing is wrong
        if (s.setup === 'on' && asked) {
            fact('Health', s.healthy ? 'Healthy' : `Failing${s.checked ? ` (${s.checked})` : ''}`, s.healthy ? '' : 'lb-warn');
            fact('Version', s.commit ? s.commit + (s.main || s.same_version ? '' : ' (not the main server\'s)') : 'Unknown', s.same_version === false ? 'lb-warn' : '');
            fact('Visitors', s.in_rotation ? 'Takes visitors' : 'None sent here', s.in_rotation ? '' : 'lb-warn');
        }
        row.append(head);
        if (more.children.length) row.append(more);
        const lines = [];
        if (!s.in_rotation && s.reason) lines.push(s.reason + '.');
        if (s.error) lines.push(s.error);
        if (s.setup === 'on' && !s.main && s.same_settings === false) lines.push('Its environment variables differ from the main server\'s. Update copies now brings them over.');
        if (s.setup === 'on' && asked && !s.watched) lines.push('ATS on this server is not checking the site, so a failing copy would not be taken out. Restart ATS there.');
        for (const text of lines) row.append(el('p', 'lb-problem', text));
        const actions = el('div', 'lb-actions');
        if (s.setup === 'on' && g.state !== 'stopping') {
            actions.append(s.paused ? button('Put back', async () => { await call(`/${g.id}/action`, 'POST', {action: 'resume', server: s.id}); say(`${s.name} is back once its checks pass.`); })
                : button('Take out', async () => {
                    if (!confirm(`Stop sending visitors of ${g.service} to ${s.name}? The site keeps running there, and the other servers take its visitors until you put it back.`)) return;
                    await call(`/${g.id}/action`, 'POST', {action: 'pause', server: s.id}); say(`${s.name} no longer takes visitors of ${g.service}.`);
                }));
        }
        if (!s.main && s.setup !== 'removing' && g.state !== 'stopping') {
            const forget = s.setup === 'failed_removal';
            actions.append(button(forget ? 'Forget this server' : 'Remove copy', async () => {
                if (!confirm(forget ? `Remove ${s.name} from this list although its copy could not be deleted? The tunnel's secret is changed, so that copy gets no more visitors, but its files stay on ${s.name}.`
                    : `Remove ${g.service} from ${s.name}? The copy and its files are deleted there. If its database folder holds files, they are backed up on ${s.name} first. The other servers are not touched.`)) return;
                await call(`/${g.id}/servers/${s.id}`, 'DELETE', {forget}); say(`Removing the copy on ${s.name}.`);
            }, 'st-sensitive'));
        }
        if (actions.children.length) row.append(actions);
        return row;
    }

    function card(g) {
        const box = el('article', 'st-card lb-card');
        const head = el('div', 'lb-line');
        const title = el('h3', '', g.service);
        const working = g.servers.filter(s => s.setup !== 'failed').length;
        const count = el('span', 'st-badge' + (g.serving === working ? ' trusted' : ''), g.state === 'stopping' ? 'Stopping' : g.servers.every(s => s.healthy == null) ? 'Being set up' : `${g.serving} of ${plural(g.servers.length, 'server')} take visitors`);
        head.append(title, count);
        box.append(head);
        if (g.domain) box.append(el('p', 'st-muted', g.domain));
        if (g.check && g.check.verdict === 'data') box.append(verdict(g.check, true));
        const list = el('ul', 'lb-servers');
        for (const s of g.servers) list.append(serverRow(g, s));
        box.append(list);
        if (g.state !== 'stopping') {
            const actions = el('div', 'lb-actions');
            const free = servers.filter(s => !g.servers.some(x => x.id === s.id));
            if (free.length) {
                const pick = el('select', 'filter-input'); pick.setAttribute('aria-label', `Add a server to ${g.service}`);
                pick.append(new Option('Add a server…', ''), ...free.map(s => new Option(s.name, s.id)));
                pick.addEventListener('change', async () => {
                    const s = free.find(x => x.id === pick.value);
                    if (!s) return;
                    if (confirm(`Put a copy of ${g.service} on ${s.name}?` + (g.check && g.check.verdict === 'data' ? ' It starts with its own empty data.' : ''))) {
                        try { await call(`/${g.id}/servers`, 'POST', {server: s.id}); say(`Setting up ${g.service} on ${s.name}.`); } catch (e) { say(e.message, true); }
                    }
                    pick.value = ''; pick.blur(); drawn = ''; refresh();
                });
                actions.append(pick);
            }
            if (g.servers.some(s => s.setup.startsWith('failed') || s.error)) actions.append(button('Try again', async () => { await call(`/${g.id}/action`, 'POST', {action: 'retry'}); say('Trying again.'); }));
            if (g.servers.some(s => !s.main && s.setup === 'on')) actions.append(button('Update copies now', async () => { await call(`/${g.id}/action`, 'POST', {action: 'sync'}); say('Bringing the copies to the main server\'s version and settings.'); }));
            const main = g.servers.find(s => s.main);
            actions.append(button('Stop load balancing', async () => {
                if (!confirm(`Stop load balancing ${g.service}? The copies and their files are deleted from the other servers, and ${main.name} serves the site alone. The site stays up.`)) return;
                await call('/' + g.id, 'DELETE'); say(`Stopping load balancing for ${g.service}.`);
            }, 'st-sensitive'));
            box.append(actions);
        }
        if (g.log.length) {
            const d = el('details', 'lb-log'); d.dataset.id = g.id;
            d.append(el('summary', '', 'Recent activity'));
            const l = el('ul');
            for (const x of g.log) l.append(el('li', x.level === 'warn' ? 'lb-warn' : '', `${atsWhen.full(x.at)} · ${x.server ? x.server + ': ' : ''}${x.text}`));
            d.append(l); box.append(d);
        }
        return box;
    }

    async function refresh() {
        const box = $('lbGroups');
        if (!box) return;
        let data;
        try { data = await call(''); }
        catch (e) { drawn = ''; $('lbAdd').hidden = true; const none = window.atsControl.missing(e); window.atsControl.show('balance', none, 'Running a site on several servers needs', ['lbGroups']); if (none) { clearInterval(timer); timer = null; } else box.replaceChildren(el('p', 'st-muted', e.message)); return; }
        const known = JSON.stringify(servers);
        servers = data.servers;
        $('lbIdle').hidden = data.working;
        $('lbAdd').hidden = servers.length < 2;
        if (JSON.stringify(servers) !== known) fillServers();
        const now = JSON.stringify([data.groups, servers]);
        if (now === drawn || (box.contains(document.activeElement) && document.activeElement.tagName === 'SELECT')) return;      // never close an open list
        drawn = now;
        const open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.id));
        const focus = [...box.querySelectorAll('button,summary')].indexOf(document.activeElement);
        box.replaceChildren(...(data.groups.length ? data.groups.map(card)
            : [el('p', 'st-muted', servers.length < 2 ? 'Load balancing needs at least two servers that have joined this Monitor. Add one in Settings → Servers.' : 'No site runs on several servers yet.')]));
        box.querySelectorAll('details').forEach(d => { d.open = open.has(d.dataset.id); });
        if (focus >= 0) box.querySelectorAll('button,summary')[focus]?.focus();
    }

    // ── choosing a site ──────────────────────────────────────────────────────
    function fillServers() {
        const keep = $('lbMain').value;
        $('lbMain').replaceChildren(new Option('Choose a server', ''), ...servers.map(s => new Option(s.name, s.id)));
        $('lbMain').value = servers.some(s => s.id === keep) ? keep : '';
        if ($('lbMain').value !== keep) pickedServer();
    }
    function ready() {
        const accept = $('lbAccept');
        const some = $('lbCopies').querySelector('input:checked');
        $('lbStart').disabled = !(checked && !checked.problems.length && some && (checked.verdict !== 'data' || accept?.checked));
    }
    function reset() {
        checked = null;
        $('lbCheck').replaceChildren();
        const legend = $('lbCopies').querySelector('legend');
        $('lbCopies').replaceChildren(legend, el('p', 'st-muted', 'Choose a site first.'));
        $('lbCopies').disabled = true;
        ready();
    }
    async function pickedServer() {
        const mine = ++turn, main = $('lbMain').value, list = $('lbService');
        reset();
        list.disabled = true;
        list.replaceChildren(new Option(main ? 'Loading its sites…' : 'Choose a server first', ''));
        if (!main) return;
        try {
            const data = await call('/services?server=' + encodeURIComponent(main));
            if (mine !== turn) return;
            list.replaceChildren(new Option(data.services.length ? 'Choose a site' : 'No sites on this server', ''),
                ...data.services.map(s => new Option(s.domain ? `${s.name} (${s.domain})` : s.name, s.name)));
            list.disabled = !data.services.length;
        } catch (e) { if (mine === turn) list.replaceChildren(new Option(e.message, '')); }
    }
    async function pickedSite() {
        const mine = ++turn, main = $('lbMain').value, service = $('lbService').value;
        reset();
        if (!service) return;
        $('lbCheck').replaceChildren(el('p', 'st-muted', 'Reading the site\'s code for anything it keeps on the server…'));
        let found;
        try { found = await call(`/check?server=${encodeURIComponent(main)}&service=${encodeURIComponent(service)}`); }
        catch (e) { if (mine === turn) $('lbCheck').replaceChildren(el('p', 'lb-problem', e.message)); return; }
        if (mine !== turn) return;
        checked = found;
        const parts = [verdict(found, false)];
        if (found.verdict === 'data') {
            const label = el('label', 'lb-choice lb-accept'), box = el('input');
            box.type = 'checkbox'; box.id = 'lbAccept'; box.addEventListener('change', ready);
            label.append(box, el('span', '', 'I understand that each server will have different data, and want copies anyway'));
            parts[0].append(label);
        }
        for (const p of found.problems) parts.push(el('p', 'lb-problem', p));
        $('lbCheck').replaceChildren(...parts);
        const legend = $('lbCopies').querySelector('legend');
        $('lbCopies').replaceChildren(legend, ...servers.filter(s => s.id !== main).map(s => {
            const label = el('label', 'lb-choice'), box = el('input');
            box.type = 'checkbox'; box.value = s.id; box.addEventListener('change', ready);
            label.append(box, el('span', '', s.name));
            return label;
        }));
        $('lbCopies').disabled = Boolean(found.problems.length);
        ready();
    }
    $('lbMain')?.addEventListener('change', pickedServer);
    $('lbService')?.addEventListener('change', pickedSite);
    $('lbForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        const service = $('lbService').value, copies = [...$('lbCopies').querySelectorAll('input:checked')];
        const names = copies.map(c => c.parentElement.textContent).join(' and ');
        const main = $('lbMain').selectedOptions[0].textContent;
        if (!confirm(`Run ${service} on ${main} and ${names}?\n\nA new Cloudflare tunnel is made for this site and its DNS record is moved to it. Other sites on ${main}'s tunnel may pause for a few seconds.`)) return;
        $('lbStart').disabled = true;
        try {
            await call('', 'POST', {service, main: $('lbMain').value, copies: copies.map(c => c.value), accept_data: Boolean($('lbAccept')?.checked)});
            say(`Setting up ${service}. This page shows how far it is.`);
            $('lbMain').value = ''; pickedServer();
        } catch (e) { say(e.message, true); ready(); }
        refresh();
    });
    if ($('lbForm')) { fillServers(); pickedServer(); }          // the lists say "Choose a server" before there is an answer, never nothing

    function load() {
        drawn = ''; refresh();
        clearInterval(timer);
        timer = setInterval(() => {
            if ($('st-balance').hidden || !$('tab-settings').classList.contains('active')) { clearInterval(timer); timer = null; return; }
            if (!document.hidden) refresh();
        }, 5000);
    }
    window.atsBalance = {load};
    if (!$('st-balance').hidden && $('tab-settings').classList.contains('active')) load();        // opened straight on this section, before this file had run
})();
