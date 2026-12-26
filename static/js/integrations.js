'use strict';
// Settings → Git & Cloudflare (Forgejo/Gitea hosts, the Monitor's Cloudflare DNS token and records) and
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
            const [type, name, content] = add.querySelectorAll('select, input');
            try { await call('/api/cloudflare-dns/records', 'POST', {type: type.value, name: name.value, content: content.value}); say('Record added.'); add.reset(); }
            catch (e) { say(e.message, true); }
            records();
        });
        async function records() {
            table.replaceChildren(el('p', 'st-muted', 'Loading records…'));
            try {
                const data = await call(`/api/cloudflare-dns/zones/${zone.value}/records`);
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

    const load = () => { loadGit(); loadCf(); };
    $('intRefresh')?.addEventListener('click', load);
    window.atsIntegrations = {load, loadAiRules};
})();
