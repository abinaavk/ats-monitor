'use strict';
// Settings → Git & DNS (GitHub, Forgejo/Gitea hosts, the tunnel of the server, the repositories in use, the Monitor's Cloudflare DNS token and records) and
// Settings → AI access → Between servers (the Monitor's AI rules for each pair of servers).
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const GROUP_LABELS = {read: 'See', create: 'Create', edit: 'Edit', deploy: 'Deploy', control: 'Start/stop', delete: 'Delete'};

    async function call(path, method = 'GET', body) {
        const r = await fetch(path, {method, credentials: 'same-origin',
            headers: Object.assign({'X-Requested-With': 'ats-monitor'}, body ? {'Content-Type': 'application/json'} : {}),
            body: body ? JSON.stringify(body) : undefined});
        const data = await r.json().catch(() => ({}));
        if (r.status === 401) { window.atsToLogin?.(); throw new Error('Sign in again to continue.'); }
        if (!r.ok || data.ok === false) throw Object.assign(new Error(data.error || `Request failed (HTTP ${r.status})`), { code: data.code });
        return data.data;
    }

    // What is the same on every card: how it is, in its heading; what there is to know, as facts; a button that acts and reads again.
    const mark = (node, tone, text) => { if (node) { node.className = 'mg-st' + (tone ? ' ' + tone : ''); node.textContent = text; } return node; };
    const facts = rows => { const dl = el('dl', 'st-facts'); for (const [label, ...value] of rows) { const row = el('div'), dd = el('dd'); dd.append(...value); row.append(el('dt', '', label), dd); dl.append(row); } return dl; };
    const link = (text, href) => { const a = el('a', 'st-link', text); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; };
    const button = (text, work, cls = '') => { const b = el('button', 'term-btn' + (cls ? ' ' + cls : ''), text); b.type = 'button'; b.addEventListener('click', async () => { b.disabled = true; try { await work(); } finally { b.disabled = false; } }); return b; };
    /** A table of rows, each a list of cells: text, a node, or several of them. */
    function table(heads, rows, cls = '') {
        const wrap = el('div', 'mg-tablewrap'), t = el('table', 'mg-mini ' + cls), head = el('tr'), body = el('tbody');
        for (const h of heads) { const th = el('th', '', h); th.scope = 'col'; if (!h) th.append(el('span', 'sr-only', 'Actions')); head.append(th); }
        for (const cells of rows) { const tr = el('tr'); cells.forEach((c, i) => { const td = el('td'); td.dataset.label = heads[i]; td.append(...(Array.isArray(c) ? c : [c ?? ''])); tr.append(td); }); body.append(tr); }
        const top = el('thead'); top.append(head); t.append(top, body); wrap.append(t);
        return wrap;
    }

    // ── GitHub ───────────────────────────────────────────────────────────────
    async function loadGithub() {
        const card = $('intGithub'), hub = window.atsGithub;
        if (!card || !hub) return;
        const top = el('div', 'st-cardhead'), state = el('span'); top.append(el('h3', '', 'GitHub'), state);
        const r = await hub.call('GET', '/status');
        if (!r.ok) { mark(state, 'warn', 'Unknown'); card.replaceChildren(top, el('p', 'st-muted', r.error)); return; }
        const s = r.data;
        if (!s.connected) {
            mark(state, '', s.pending ? 'Waiting for your code' : 'Not connected');
            top.append(button('Connect GitHub', async () => { await hub.connect(); loadGithub(); }, 'srv-primary'));
            card.replaceChildren(top, el('p', 'st-muted', 'Connected, this Monitor lists your repositories when you deploy, sets the push webhooks on them, and waits for the checks of a push before it goes live. Public repositories deploy without it.'));
            return;
        }
        mark(state, 'ok', 'Connected');
        top.append(button('Disconnect', async () => { if (await hub.disconnect()) { say('GitHub disconnected.'); loadGithub(); } }));
        const list = el('div'); list.append(el('p', 'st-muted', 'Reading your repositories…'));
        const count = el('span', '', '…');
        card.replaceChildren(top, facts([['Signed in as', link('@' + s.login, 'https://github.com/' + encodeURIComponent(s.login))], ['Since', s.connected_at ? atsWhen.date(s.connected_at) : '—'], ['Repositories', count]]), list);
        const repos = await hub.call('GET', '/repos');
        if (!repos.ok) { count.textContent = '—'; list.replaceChildren(el('p', 'mg-note warn', repos.error)); return; }
        count.textContent = repos.data.total + (repos.data.truncated ? ' or more' : '');
        const rows = repos.data.repos.slice(0, 4);
        list.replaceChildren(...(rows.length ? [el('h4', '', 'Last pushed'), (() => { const ul = el('ul', 'st-list'); for (const x of rows) { const li = el('li', 'st-row'); li.append(link(x.full_name, 'https://github.com/' + x.full_name), el('span', 'st-muted', `${x.private ? 'Private' : 'Public'} · ${atsWhen.ago(x.pushed_at)}`)); ul.append(li); } return ul; })()] : []));
    }

    // ── Git hosts ────────────────────────────────────────────────────────────
    async function loadGit() {
        const box = $('intGitHosts');
        try {
            const data = await call('/api/git/hosts');
            mark($('intGitState'), data.hosts.length ? 'ok' : '', data.hosts.length ? 'Connected' : 'Not connected');
            if (!data.hosts.length) { box.replaceChildren(el('p', 'st-muted', 'For repositories on a Git host of your own. Connected, they are listed when you deploy and their webhooks are set for you.')); return; }
            box.replaceChildren(...data.hosts.map(h => {
                const part = el('div', 'int-host');
                part.append(facts([['Host', link(h.base_url.replace(/^https?:\/\//, ''), h.base_url)], ['Name', h.label], ['Signed in as', '@' + h.login]]),
                    button('Remove', async () => {
                        if (!confirm(`Remove ${h.base_url}? Its token is deleted from this Monitor. Webhooks already added stay on the repositories.`)) return;
                        try { await call('/api/git/hosts/' + h.id, 'DELETE'); say('Git host removed.'); } catch (e) { say(e.message, true); }
                        loadGit();
                    }));
                return part;
            }));
        } catch (e) { mark($('intGitState'), 'warn', 'Unknown'); box.replaceChildren(el('p', 'st-muted', e.message)); }
    }

    // ── the tunnel of the server at the top of the menu, and where pushes arrive ──
    async function loadTunnel() {
        const box = $('intTunnelBody'), server = await window.atsServerReady.catch(() => null);
        if (!box || !server) return;
        const [t, c, h] = await Promise.all(['/tunnels?status=1', '/cloudflare', '/settings'].map(p => window.atsServers.get(server.id, '/api/manage' + p).catch(e => ({ ok: false, error: e.message }))));
        if (!t.ok && !c.ok) { mark($('intTunnelState'), 'warn', 'Unknown'); box.replaceChildren(el('p', 'st-muted', t.error || c.error)); return; }
        const all = t.ok && t.data.tunnels || (c.ok && c.data.service ? [{ name: c.data.service, active: c.data.active }] : []), down = all.filter(x => !x.active), routes = c.ok ? c.data.routes || [] : [];
        const wrong = c.ok ? (c.data.missing || []).length + (c.data.orphans || []).length + routes.filter(r => r.owner && !r.ok).length : 0;
        mark($('intTunnelState'), !all.length ? '' : down.length ? 'bad' : 'ok', !all.length ? 'None' : down.length ? 'Not running' : 'Running');
        const rows = [['Server', server.name || 'This server']];
        rows.push([all.length === 1 ? 'Tunnel' : 'Tunnels', all.length ? all.map(x => x.name + (x.active ? '' : ' (not running)')).join(', ') : 'This server has none yet']);
        if (c.ok) rows.push(['Addresses', String(routes.filter(r => r.hostname !== '*' && !/^http_status/.test(r.service)).length)], ['Routes', wrong ? mark(el('span'), 'warn', wrong === 1 ? '1 needs attention' : `${wrong} need attention`) : mark(el('span'), 'ok', 'All match the services')]);
        const accounts = t.ok ? t.data.accounts || [] : [];
        if (accounts.length) rows.push(['Domains', accounts.flatMap(a => a.zones || []).join(', ') || '—']);
        const hook = h.ok && h.data.webhook;
        if (hook && hook.domain) rows.push(['Pushes arrive at', el('code', '', `https://${hook.domain}/webhook`)]);
        box.replaceChildren(facts(rows));
    }

    // ── the repositories that run somewhere ──────────────────────────────────
    const short = url => String(url || '').replace(/^https?:\/\/([^/@]*@)?/, '').replace(/\.git$/, '').replace(/^github\.com\//, '');
    async function loadUse() {
        const box = $('intUse');
        if (!box) return;
        let servers;
        try { servers = (await (await fetch('/api/servers', { credentials: 'same-origin' })).json()).servers.filter(s => s.local || s.paired && s.connected); } catch { servers = []; }
        const replies = await Promise.all(servers.map(s => window.atsServers.get(s.id, '/api/manage/services').catch(e => ({ ok: false, error: e.message }))));
        const rows = [], silent = [], here = window.atsTarget?.id;
        servers.forEach((s, i) => { if (!replies[i].ok) silent.push(s.name); else for (const x of replies[i].data.services || []) rows.push([s, x]); });
        rows.sort((a, b) => String(b[1].last_deploy?.timestamp || '').localeCompare(String(a[1].last_deploy?.timestamp || '')) || a[1].name.localeCompare(b[1].name));
        const many = new Set(rows.map(([s]) => s.id)).size > 1, auto = rows.filter(([, x]) => x.auto_update).length;
        $('intUseSum').textContent = rows.length ? `${new Set(rows.filter(([, x]) => x.repo_url && !/^ats-app:/.test(x.repo_url)).map(([, x]) => short(x.repo_url))).size} repositories, ${auto} of ${rows.length} services update on a push` : '';
        const deploy = d => !d ? el('span', 'st-muted', 'Never') : [mark(el('span'), d.status === 'success' ? 'ok' : d.status === 'failed' ? 'bad' : 'warn', atsWhen.ago(d.timestamp)), ...(d.status === 'failed' ? [' ', el('span', 'st-muted', 'failed')] : [])];
        box.replaceChildren(...(rows.length ? [table(['Repository', 'Service', ...(many ? ['Server'] : []), 'Last deploy', 'On a push', 'Webhook'], rows.map(([s, x]) => {
            const open = s.id === here ? el('button', 'mg-link', x.name) : el('span', '', x.name);
            if (s.id === here) { open.type = 'button'; open.addEventListener('click', () => vwOpenService(x.name, 'hook')); }
            const made = /^ats-app:/.test(x.repo_url || ''), url = String(x.repo_url || '').replace(/^(https?:\/\/)[^/@]*@/, '$1').replace(/\.git$/, '');
            return [made ? 'App store: ' + x.repo_url.slice(8) : [/^https:\/\//.test(url) ? link(short(x.repo_url), url) : short(x.repo_url) || '—', el('span', 'mg-sub', x.branch || 'main')], open, ...(many ? [s.name] : []), deploy(x.last_deploy),
                mark(el('span'), x.auto_update ? 'ok' : '', x.auto_update ? 'Updates itself' : 'Recorded only'), made ? '—' : mark(el('span'), x.webhook_configured === false ? 'warn' : 'ok', x.webhook_configured === false ? 'Not set' : 'Set')];
        }), 'int-use')] : [el('p', 'st-muted', 'No service yet. Deploy one from the Services page.')]), ...(silent.length ? [el('p', 'mg-note warn', `${silent.join(', ')} did not answer, so its repositories are missing here.`)] : []));
    }

    $('intGitForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        const button = event.target.querySelector('button[type=submit]');
        button.disabled = true;
        try {
            const h = await call('/api/git/hosts', 'POST', {kind: $('intGitKind').value, base_url: $('intGitUrl').value, token: $('intGitToken').value});
            say(`Connected to ${h.base_url} as ${h.login}.`);
            event.target.reset();
        } catch (e) { say(e.message, true); }
        finally { $('intGitToken').value = ''; button.disabled = false; loadGit(); }
    });

    // ── Cloudflare ───────────────────────────────────────────────────────────
    async function loadCf() {
        const box = $('intCf');
        let status;
        try { status = await call('/api/cloudflare-dns'); } catch (e) { box.replaceChildren(el('p', 'st-muted', e.message)); return; }
        mark($('intCfState'), status.connected ? 'ok' : '', status.connected ? 'Connected' : 'Not connected');
        if (!status.connected) {
            const form = el('form', 'st-inline');
            form.autocomplete = 'off';
            const label = el('label', '', 'API token'); label.htmlFor = 'intCfToken';
            const input = atsSecret(el('input', 'filter-input')); input.id = 'intCfToken'; input.required = true;
            const go = el('button', 'term-btn srv-primary', 'Connect'); go.type = 'submit';
            form.append(label, input, go);
            form.addEventListener('submit', async event => {
                event.preventDefault(); go.disabled = true;
                try { await call('/api/cloudflare-dns', 'PUT', {token: input.value}); say('Cloudflare connected.'); }
                catch (e) { say(e.message, true); }
                finally { input.value = ''; go.disabled = false; loadCf(); }
            });
            box.replaceChildren(el('p', 'st-muted', 'With a token limited to Zone · DNS · Edit and Zone · Zone · Read, the Monitor adds, changes and removes DNS records for services on any server. With Zone · Analytics · Read as well, it shows the visits and errors of every site.'), form);
            return;
        }
        const head = el('div', 'int-dnshead');
        const off = button('Disconnect', async () => {
            if (!confirm('Disconnect Cloudflare? The token is deleted from this Monitor. DNS records stay as they are.')) return;
            try { await call('/api/cloudflare-dns', 'DELETE'); say('Cloudflare disconnected.'); } catch (e) { say(e.message, true); }
            loadCf();
        });
        const zone = el('select', 'filter-input'); zone.setAttribute('aria-label', 'Domain');
        for (const z of status.zones) { const o = el('option', '', z.name); o.value = z.id; zone.append(o); }
        const chosen = box.querySelector('.int-dnshead select')?.value;                    // read again: the domain that was open stays open
        if (status.zones.some(z => z.id === chosen)) zone.value = chosen;
        const list = el('div', 'int-records'), total = el('span', 'st-muted');
        const add = el('form', 'int-add');
        add.innerHTML = '<select class="filter-input" aria-label="Type"><option>CNAME</option><option>A</option><option>AAAA</option><option>TXT</option></select>' +
            '<input class="filter-input" aria-label="Name" placeholder="app.example.com" required><input class="filter-input" aria-label="Content" placeholder="target" required>' +
            '<button class="term-btn" type="submit">Add record</button>';
        add.addEventListener('submit', async event => {
            event.preventDefault();
            const [type, name, content] = add.querySelectorAll('select, input'), go = add.querySelector('button');
            go.disabled = true;
            try { await call('/api/cloudflare-dns/records', 'POST', {type: type.value, name: name.value, content: content.value}); say('Record added.'); add.reset(); }
            catch (e) { say(e.message, true); }
            go.disabled = false;
            records();
        });
        async function records() {
            const asked = zone.value;
            list.replaceChildren(el('p', 'st-muted', 'Loading records…'));
            try {
                const data = await call(`/api/cloudflare-dns/zones/${asked}/records`);
                if (zone.value !== asked) return;                  // another domain was chosen meanwhile: these are not its records
                total.textContent = data.records.length === 1 ? '1 record' : `${data.records.length} records`;
                list.replaceChildren(data.records.length ? table(['Type', 'Name', 'Points to', 'Through Cloudflare', ''], data.records.map(r => [r.type, r.name, el('code', '', r.content), mark(el('span'), r.proxied ? 'ok' : '', r.proxied ? 'Yes' : 'DNS only'),
                    button('Delete', async () => {
                        if (!confirm(`Delete the ${r.type} record for ${r.name}? Visitors stop reaching whatever it points to.`)) return;
                        try { await call(`/api/cloudflare-dns/records/${r.id}?name=${encodeURIComponent(r.name)}`, 'DELETE'); say('Record deleted.'); }
                        catch (e) { say(e.message, true); }
                        records();
                    })]), 'int-dns') : el('p', 'st-muted', 'No A, AAAA, CNAME or TXT records.'));
            } catch (e) { list.replaceChildren(el('p', 'st-muted', e.message)); }
        }
        zone.addEventListener('change', records);
        head.append(zone, total, el('span', 'st-muted', status.connected_at ? 'Connected since ' + atsWhen.date(status.connected_at) : ''), off);
        box.replaceChildren(head, list, add);
        records();
    }

    // ── AI rules between servers ────────────────────────────────────────────
    async function loadAiRules() {
        const card = $('aiBetween'), box = $('aiBetweenBody');
        if (!card) return;
        let data;
        try { data = await call('/api/ai-rules'); } catch (_) { card.hidden = true; return; }     // not in control mode
        card.hidden = false;
        if (!data.pairs.length) { box.replaceChildren(el('p', 'st-muted', 'No servers have joined yet.')); return; }
        const rules = el('table', 'int-ai');
        const head = el('tr');
        head.append(el('th', '', 'AI on'), el('th', '', 'may act on'), ...data.groups.map(g => el('th', '', GROUP_LABELS[g] || g)));
        rules.append(head);
        for (const pair of data.pairs) {
            const tr = el('tr');
            tr.append(el('td', '', pair.source_name), el('td', '', pair.source === pair.target ? 'itself' : pair.target_name));
            for (const g of data.groups) {
                const td = el('td'), box2 = el('input');
                box2.type = 'checkbox'; box2.checked = pair.rules[g] === 'allow';
                box2.setAttribute('aria-label', `${GROUP_LABELS[g] || g}: AI on ${pair.source_name} on ${pair.target_name}`);
                box2.addEventListener('change', async () => {
                    box2.disabled = true;
                    try { await call('/api/ai-rules', 'PUT', {source: pair.source, target: pair.target, group: g, rule: box2.checked ? 'allow' : 'off'}); say('AI rule saved.'); }
                    catch (e) { box2.checked = !box2.checked; say(e.message, true); }
                    finally { box2.disabled = false; }
                });
                td.append(box2); tr.append(td);
            }
            rules.append(tr);
        }
        const recent = el('ul', 'st-list');
        for (const j of data.recent.slice(0, 10)) recent.append(el('li', '', `${j.source_name} → ${j.target_name}: ${j.op} · ${j.state}`));
        box.replaceChildren(rules, ...(data.recent.length ? [el('h4', '', 'Recent requests'), recent] : []));
    }

    // ── Backups for all servers ──────────────────────────────────────────────
    async function loadBackups() {
        const box = $('intBk');
        if (!box) return;
        let data;
        try { data = await call('/api/central-backups'); } catch (e) { box.replaceChildren(el('p', 'st-muted', e.message)); return; }          // without control mode backup_vault.js says so for the page
        const remoteForm = el('form');
        const rl = el('label', '', 'Monitor rclone remote and folder'); rl.htmlFor = 'intBkRemote';
        const ri = el('input', 'filter-input'); ri.id = 'intBkRemote'; ri.placeholder = 'gdrive:ats-backups'; ri.value = data.settings.remote || '';
        const rb = el('button', 'term-btn', 'Save'); rb.type = 'submit';
        const help = el('p', 'st-muted');
        help.append('Set the remote up once on the Monitor: ', el('code', '', data.rclone_setup));
        remoteForm.append(rl, ri, rb, help);
        remoteForm.addEventListener('submit', async event => {
            event.preventDefault();
            try { await call('/api/central-backups/settings', 'PUT', {remote: ri.value}); say('Backup remote saved.'); } catch (e) { say(e.message, true); }
            loadBackups();
        });
        const list = el('ul', 'st-list');
        for (const p of data.plans) {
            const li = el('li', 'st-row');
            const when = p.last_run ? atsWhen.full(p.last_run) : 'not yet';
            li.append(el('span', '', `${p.server_name || p.server_id} · ${p.service === '*' ? 'all services' : p.service} · every ${p.interval_hours} h · keep ${p.retain} · ${p.mode === 'monitor' ? 'through the Monitor' : 'by the server'} · last ${when}${p.last_error ? ' · failed: ' + p.last_error : ''}`));
            const run = el('button', 'term-btn st-mini', 'Run now'); run.type = 'button';
            run.addEventListener('click', async () => {
                try { await call('/api/central-backups/run', 'POST', {server_id: p.server_id, service: p.service}); say('Backup started.'); } catch (e) { say(e.message, true); }
            });
            const del = el('button', 'term-btn st-mini', 'Remove'); del.type = 'button';
            del.addEventListener('click', async () => {
                if (!confirm('Remove this backup schedule? Backups already made are kept.')) return;
                try { await call('/api/central-backups/plans', 'DELETE', {server_id: p.server_id, service: p.service}); say('Schedule removed.'); } catch (e) { say(e.message, true); }
                loadBackups();
            });
            li.append(run, del); list.append(li);
        }
        const add = el('form', 'int-bk-add');
        const server = el('select', 'filter-input'); server.setAttribute('aria-label', 'Server');
        for (const s of data.servers) { const o = el('option', '', s.name); o.value = s.id; server.append(o); }
        const service = el('select', 'filter-input');
        const sites = async () => {                       // the services there are on the chosen server, so that none has to be spelled out
            const at = server.value;
            service.replaceChildren(new Option('All services', '*'));
            try {
                const found = await call('/api/balance/services?server=' + encodeURIComponent(at));
                if (server.value === at) service.replaceChildren(new Option('All services', '*'), ...found.services.map(s => new Option(s.name, s.name)));
            } catch { /* the server does not answer now: all of its services can still be chosen */ }
        };
        server.addEventListener('change', sites);
        const mode = el('select', 'filter-input'); mode.setAttribute('aria-label', 'Who uploads');
        mode.innerHTML = '<option value="monitor">Through the Monitor</option><option value="server">By the server</option>';
        const hours = el('input', 'filter-input'); hours.type = 'number'; hours.min = 1; hours.max = 720; hours.value = 24; hours.setAttribute('aria-label', 'Every how many hours');
        const keep = el('input', 'filter-input'); keep.type = 'number'; keep.min = 1; keep.max = 100; keep.value = 7; keep.setAttribute('aria-label', 'Copies to keep');
        const go = el('button', 'term-btn srv-primary', 'Add schedule'); go.type = 'submit';
        const field = (text, input) => { const label = el('label', '', text); label.append(input); return label; };
        add.append(field('Server', server), field('Service', service), field('Copied', mode), field('Every (hours)', hours), field('Copies kept', keep), go);
        if (data.servers.length) sites();
        add.addEventListener('submit', async event => {
            event.preventDefault();
            try {
                await call('/api/central-backups/plans', 'PUT', {server_id: server.value, service: service.value, mode: mode.value,
                    interval_hours: +hours.value, retain: +keep.value});
                say('Backup schedule saved.');
            } catch (e) { say(e.message, true); }
            loadBackups();
        });
        const recent = el('ul', 'st-list');
        for (const r of data.runs.slice(0, 8)) recent.append(el('li', '', `${atsWhen.full(r.at)} · ${r.server_name || ''} ${r.service} · ${r.state}${r.message ? ' · ' + r.message : ''}`));
        box.replaceChildren(remoteForm, data.plans.length ? list : el('p', 'st-muted', 'No backup schedules yet.'),
            ...(data.servers.length ? [add] : [el('p', 'st-muted', 'No servers have joined yet.')]),
            ...(data.runs.length ? [el('h4', '', 'Recent backups'), recent] : []));
    }

    const load = () => { window.atsPushes?.load(); loadGithub(); loadGit(); loadTunnel(); loadUse(); loadCf(); };
    window.atsIntegrations = {load, loadAiRules, loadBackups: () => { loadBackups(); window.atsBackupVault?.load(); }};
})();
