'use strict';
// Settings → Git & DNS (Forgejo/Gitea hosts, the Monitor's Cloudflare DNS token and records) and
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
        if (!r.ok || data.ok === false) throw new Error(data.error || `Request failed (HTTP ${r.status})`);
        return data.data;
    }

    // ── Git hosts ────────────────────────────────────────────────────────────
    async function loadGit() {
        const box = $('intGitHosts');
        try {
            const data = await call('/api/git/hosts');
            if (!data.hosts.length) { box.replaceChildren(el('p', 'st-muted', 'No Forgejo or Gitea host connected.')); return; }
            const list = el('ul', 'st-list');
            for (const h of data.hosts) {
                const li = el('li', 'st-row');
                li.append(el('span', '', `${h.label} · ${h.base_url} · signed in as ${h.login}`));
                const remove = el('button', 'term-btn st-mini', 'Remove');
                remove.type = 'button';
                remove.addEventListener('click', async () => {
                    if (!confirm(`Remove ${h.base_url}? Its token is deleted from this Monitor. Webhooks already added stay on the repositories.`)) return;
                    try { await call('/api/git/hosts/' + h.id, 'DELETE'); say('Git host removed.'); } catch (e) { say(e.message, true); }
                    loadGit();
                });
                li.append(remove); list.append(li);
            }
            box.replaceChildren(list);
        } catch (e) { box.replaceChildren(el('p', 'st-muted', e.message)); }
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
        if (!status.connected) {
            const form = el('form');
            form.autocomplete = 'off';
            const label = el('label', '', 'API token'); label.htmlFor = 'intCfToken';
            const input = el('input', 'filter-input'); input.id = 'intCfToken'; input.type = 'password'; input.required = true; input.autocomplete = 'off';
            const go = el('button', 'term-btn srv-primary', 'Connect'); go.type = 'submit';
            form.append(label, input, go);
            form.addEventListener('submit', async event => {
                event.preventDefault(); go.disabled = true;
                try { await call('/api/cloudflare-dns', 'PUT', {token: input.value}); say('Cloudflare connected.'); }
                catch (e) { say(e.message, true); }
                finally { input.value = ''; go.disabled = false; loadCf(); }
            });
            box.replaceChildren(el('p', 'st-muted', 'Not connected.'), form);
            return;
        }
        const head = el('div', 'st-row');
        head.append(el('span', '', `Connected · ${status.zones.map(z => z.name).join(', ')}`));
        const off = el('button', 'term-btn st-mini', 'Disconnect'); off.type = 'button';
        off.addEventListener('click', async () => {
            if (!confirm('Disconnect Cloudflare? The token is deleted from this Monitor. DNS records stay as they are.')) return;
            try { await call('/api/cloudflare-dns', 'DELETE'); say('Cloudflare disconnected.'); } catch (e) { say(e.message, true); }
            loadCf();
        });
        head.append(off);
        const zone = el('select', 'filter-input'); zone.setAttribute('aria-label', 'Zone');
        for (const z of status.zones) { const o = el('option', '', z.name); o.value = z.id; zone.append(o); }
        const table = el('div', 'int-records');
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
            table.replaceChildren(el('p', 'st-muted', 'Loading records…'));
            try {
                const data = await call(`/api/cloudflare-dns/zones/${asked}/records`);
                if (zone.value !== asked) return;                  // another domain was chosen meanwhile: these are not its records
                const list = el('ul', 'st-list');
                for (const r of data.records) {
                    const li = el('li', 'st-row');
                    li.append(el('span', '', `${r.type} ${r.name} → ${r.content}${r.proxied ? ' (proxied)' : ''}`));
                    const del = el('button', 'term-btn st-mini', 'Delete'); del.type = 'button';
                    del.addEventListener('click', async () => {
                        if (!confirm(`Delete the ${r.type} record for ${r.name}? Visitors stop reaching whatever it points to.`)) return;
                        try { await call(`/api/cloudflare-dns/records/${r.id}?name=${encodeURIComponent(r.name)}`, 'DELETE'); say('Record deleted.'); }
                        catch (e) { say(e.message, true); }
                        records();
                    });
                    li.append(del); list.append(li);
                }
                table.replaceChildren(data.records.length ? list : el('p', 'st-muted', 'No A, AAAA, CNAME or TXT records.'));
            } catch (e) { table.replaceChildren(el('p', 'st-muted', e.message)); }
        }
        zone.addEventListener('change', records);
        box.replaceChildren(head, zone, table, add);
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
        const table = el('table', 'int-ai');
        const head = el('tr');
        head.append(el('th', '', 'AI on'), el('th', '', 'may act on'), ...data.groups.map(g => el('th', '', GROUP_LABELS[g] || g)));
        table.append(head);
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
            table.append(tr);
        }
        const recent = el('ul', 'st-list');
        for (const j of data.recent.slice(0, 10)) recent.append(el('li', '', `${j.source_name} → ${j.target_name}: ${j.op} · ${j.state}`));
        box.replaceChildren(table, ...(data.recent.length ? [el('h4', '', 'Recent requests'), recent] : []));
    }

    // ── Backups for all servers ──────────────────────────────────────────────
    async function loadBackups() {
        const box = $('intBk');
        if (!box) return;
        let data;
        try { data = await call('/api/central-backups'); } catch (e) { box.replaceChildren(el('p', 'st-muted', e.message)); return; }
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
            const when = p.last_run ? new Date(p.last_run * 1000).toLocaleString() : 'not yet';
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
        for (const r of data.runs.slice(0, 8)) recent.append(el('li', '', `${new Date(r.at * 1000).toLocaleString()} · ${r.server_name || ''} ${r.service} · ${r.state}${r.message ? ' · ' + r.message : ''}`));
        box.replaceChildren(remoteForm, data.plans.length ? list : el('p', 'st-muted', 'No backup schedules yet.'),
            ...(data.servers.length ? [add] : [el('p', 'st-muted', 'No servers have joined yet.')]),
            ...(data.runs.length ? [el('h4', '', 'Recent backups'), recent] : []));
    }

    const load = () => { window.atsPushes?.load(); loadGit(); loadCf(); };
    window.atsIntegrations = {load, loadAiRules, loadBackups: () => { loadBackups(); window.atsBackupVault?.load(); }};
})();
