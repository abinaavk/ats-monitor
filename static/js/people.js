'use strict';
// Settings → People: who can sign in, and which servers and services each of them may use. And the question for your password that
// People, API and MCP, and the full log share.
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const button = (text, cls, click) => { const b = el('button', cls || 'term-btn', text); b.type = 'button'; b.addEventListener('click', click); return b; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const when = t => t ? new Date(t * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : 'never';

    // ── a dialog that asks for the password and then does one thing ──
    // confirmWith({title, text, danger, go, password: false, run: async password => {...}}): run throws to keep the dialog open.
    function confirmWith({ title, text, go = 'Confirm', danger = false, password = true, run }) {
        const d = el('dialog', 'dk-dialog dk-dialog-sm acc-dialog');
        const form = el('form', 'dk-form');
        form.method = 'dialog';
        const heading = el('h2', '', title);
        heading.id = 'accConfirmTitle';
        d.setAttribute('aria-labelledby', heading.id);
        const input = el('input', 'filter-input');
        input.type = 'password'; input.autocomplete = 'current-password'; input.required = password; input.id = 'accConfirmPw';
        const label = el('label', '', 'Your password'); label.htmlFor = input.id;
        const error = el('p', 'acc-error'); error.setAttribute('role', 'alert');
        const cancel = button('Cancel', 'term-btn', () => d.close());
        const ok = el('button', danger ? 'dk-danger' : 'dk-primary', go); ok.type = 'submit';
        const foot = el('div', 'dk-form-actions'); foot.append(cancel, ok);
        const words = el('div', 'acc-words');
        for (const line of [].concat(text || [])) words.append(line instanceof Node ? line : el('p', '', line));
        form.append(heading, words, ...(password ? [label, input] : []), error, foot);
        form.addEventListener('submit', async event => {
            event.preventDefault();
            ok.disabled = true; error.textContent = '';
            try { await run(input.value); d.close(); }
            catch (problem) { error.textContent = problem.message; input.select(); }
            finally { ok.disabled = false; }
        });
        d.append(form);
        const back = document.activeElement;
        d.addEventListener('close', () => { input.value = ''; d.remove(); back?.focus?.(); });
        document.body.append(d);
        d.showModal();
        (password ? input : ok).focus();
    }
    // Something shown once: a password or a key.
    function showOnce(title, text, value) {
        const d = el('dialog', 'dk-dialog dk-dialog-sm acc-dialog');
        const code = el('code', 'acc-secret', value);
        const copy = button('Copy', 'term-btn', async () => { try { await navigator.clipboard.writeText(value); copy.textContent = 'Copied'; } catch (_) { getSelection().selectAllChildren(code); } });
        const foot = el('div', 'dk-form-actions'); foot.append(copy, button('I have it', 'dk-primary', () => d.close()));
        const box = el('div', 'dk-form'); box.append(el('h2', '', title), el('p', '', text), code, foot);
        d.append(box);
        d.addEventListener('close', () => d.remove());
        document.body.append(d); d.showModal();
    }

    // The groups in the order that makes sense to read (JSON arrives sorted by name).
    const ORDER = ['read', 'control', 'deploy', 'edit', 'create', 'delete', 'secrets', 'data'];
    const groups = all => ORDER.filter(k => k in all).map(k => [k, all[k]]);

    // ── choosing servers and services ──
    let servers = null;
    const known = {};
    async function serverList() {
        if (!servers) { try { servers = (await window.atsServers.json('/api/servers')).servers.map(s => ({ id: s.id, name: s.name })); } catch (_) { servers = [{ id: 'this', name: 'This server' }]; } }
        return servers;
    }
    const serverName = id => id === '*' ? 'every server' : (servers || []).find(s => s.id === id)?.name || 'a removed server';
    // Names to suggest. When a server does not answer, the name can still be typed.
    async function names(server, kind) {
        const key = server + kind;
        if (!known[key]) {
            const headers = server === 'this' || server === '*' ? {} : { 'X-ATS-Target': server };
            known[key] = window.atsServers.json(kind === 'service' ? '/api/manage/services' : '/api/manage/databases', { headers }).then(r => (r.data?.[kind === 'service' ? 'services' : 'databases'] || []).map(x => x.name)).catch(() => []);
        }
        return known[key];
    }
    // The row of three fields that says where something counts; read() gives {server, kind, name}.
    function place(value, changed = () => {}) {
        const server = el('select', 'filter-input'), kind = el('select', 'filter-input'), name = el('input', 'filter-input'), list = el('datalist');
        server.setAttribute('aria-label', 'Server'); kind.setAttribute('aria-label', 'Services or databases'); name.setAttribute('aria-label', 'Name, or empty for all');
        server.add(new Option('Every server', '*'));
        for (const s of servers) server.add(new Option(s.name, s.id));
        if (value.server !== '*' && !servers.some(s => s.id === value.server)) server.add(new Option('A removed server', value.server));
        kind.add(new Option('Services', 'service')); kind.add(new Option('Databases', 'database'));
        server.value = value.server; kind.value = value.kind; name.value = value.name === '*' ? '' : value.name;
        name.placeholder = 'All of them'; name.maxLength = 64; name.spellcheck = false; name.autocapitalize = 'none';
        list.id = 'names' + Math.random().toString(36).slice(2); name.setAttribute('list', list.id);
        const suggest = async () => {
            const from = server.value === '*' ? servers.map(s => s.id) : [server.value];
            const found = new Set((await Promise.all(from.map(id => names(id, kind.value)))).flat());
            list.replaceChildren(...[...found].sort().map(n => new Option(n)));
        };
        for (const field of [server, kind]) field.addEventListener('change', () => { suggest(); changed(); });
        name.addEventListener('input', changed);
        suggest();
        return { nodes: [server, kind, name, list], read: () => ({ server: server.value, kind: kind.value, name: name.value.trim() || '*' }) };
    }
    const where = g => g.kind === 'terminal' ? `a limited terminal on ${serverName(g.server)}` : `${g.name === '*' ? (g.kind === 'service' ? 'all services' : 'all databases') : (g.kind === 'database' ? 'database ' : '') + g.name} on ${serverName(g.server)}`;

    const PRESETS = [['see', 'See only', ['read']], ['run', 'See, start, stop, back up', ['read', 'control']], ['deploy', 'Run and update', ['read', 'control', 'deploy']],
                     ['all', 'Everything', ['read', 'control', 'deploy', 'edit', 'create', 'delete', 'secrets', 'data']]];
    const OWN_CODE = 'Whoever may deploy, edit or make a service runs their own program on that server, under the same Linux account as its other services. Give those only to someone you would trust with that whole server.';

    let data = null;
    async function load() {
        const body = $('peopleBody');
        if (!body || !window.atsServers) return;
        body.setAttribute('aria-busy', 'true');
        try { [data] = await Promise.all([window.atsServers.json('/api/accounts'), serverList()]); render(); }
        catch (error) { body.replaceChildren(el('p', 'st-muted', error.message)); }
        body.removeAttribute('aria-busy');
    }

    function render() {
        const body = $('peopleBody');
        $('stPeopleNav').textContent = data.accounts.length === 1 ? 'Only you' : `${data.accounts.length} people`;
        body.replaceChildren(...data.accounts.map(card));
    }

    function card(a) {
        const box = el('article', 'st-card acc-card' + (a.disabled ? ' is-off' : ''));
        const head = el('div', 'acc-head'), title = el('div');
        title.append(el('h3', '', a.name), el('small', 'st-muted', `${a.owner ? 'Signs in with the password alone, or as ' : ''}${a.username} · last sign-in ${when(a.last_login)} · ${a.devices} device${a.devices === 1 ? '' : 's'}${a.keys ? ` · ${a.keys} key${a.keys === 1 ? '' : 's'}` : ''}`));
        const badges = el('div', 'st-badges');
        badges.append(el('span', 'st-badge' + (a.admin ? ' current' : ''), a.owner ? 'Owner' : a.admin ? 'Administrator' : 'Limited'));
        if (a.id === data.me) badges.append(el('span', 'st-badge', 'You'));
        if (a.disabled) badges.append(el('span', 'st-badge', 'Turned off'));
        if (a.must_change) badges.append(el('span', 'st-badge', 'Has not signed in yet'));
        if (a.api && !a.admin) badges.append(el('span', 'st-badge', 'API and MCP'));
        head.append(title, badges);
        box.append(head);
        if (a.admin) box.append(el('p', 'acc-can', 'Everything on every server, and these settings.'));
        else if (!a.grants.length) box.append(el('p', 'acc-can', 'Nothing yet: they can sign in, and see an empty Monitor.'));
        else {
            const ul = el('ul', 'acc-grants');
            for (const g of a.grants) {
                const li = el('li'), preset = PRESETS.find(p => p[2].length === g.perms.length && p[2].every(x => g.perms.includes(x)));
                li.append(el('b', '', where(g)), el('span', '', g.kind === 'terminal' ? 'a shell of their own that sees nothing of the server' : preset ? preset[1] : ORDER.filter(p => g.perms.includes(p)).map(p => data.groups[p].split(/[:,]/)[0].toLowerCase()).join(', ')));
                ul.append(li);
            }
            box.append(ul);
        }
        if (!a.owner) {
            const acts = el('div', 'st-actions');
            acts.append(button('Edit', 'term-btn', () => edit(a)), button('New password', 'term-btn', () => newPassword(a)));
            if (a.id !== data.me) acts.append(button(a.disabled ? 'Turn on' : 'Turn off', 'term-btn', () => toggle(a)), button('Delete', 'term-btn st-sensitive', () => remove(a)));
            box.append(acts);
        }
        return box;
    }

    const send = (path, method, body) => window.atsServers.change(path, body, method);
    async function after(text) { await load(); say(text); }

    function toggle(a) {
        confirmWith({ title: `Turn ${a.disabled ? 'on' : 'off'} ${a.name}?`, danger: !a.disabled, go: a.disabled ? 'Turn on' : 'Turn off',
            text: a.disabled ? 'They can sign in again with the same password and access. Their old API keys stay revoked.' : 'They are signed out everywhere at once, and their API keys and connected apps stop working. You can turn the account on again later.',
            run: async password => { await send('/api/accounts/' + a.id, 'PATCH', { password, disabled: !a.disabled }); after(a.disabled ? `${a.name} can sign in again.` : `${a.name} is turned off.`); } });
    }
    function remove(a) {
        confirmWith({ title: `Delete ${a.name}?`, danger: true, go: 'Delete', text: 'The account, its access, its API keys and connected apps are gone for good. What they did stays in the log. Services they made keep running.',
            run: async password => { await send('/api/accounts/' + a.id, 'DELETE', { password }); after(`${a.name} is deleted.`); } });
    }
    function newPassword(a) {
        const made = [...crypto.getRandomValues(new Uint8Array(12))].map(x => 'abcdefghjkmnpqrstuvwxyz23456789'[x % 31]).join('').replace(/(.{4})(?=.)/g, '$1-');
        confirmWith({ title: `New password for ${a.name}?`, go: 'Make one', text: 'The Monitor makes one and shows it to you once. They are signed out everywhere, and choose their own at the next sign-in.',
            run: async password => { await send('/api/accounts/' + a.id, 'PATCH', { password, new_password: made }); await after(`${a.name} has a new password.`); showOnce(`Password for ${a.name}`, `Give it to them privately. They sign in as ${a.username} and then choose their own.`, made); } });
    }

    // ── the editor, for a new person and for one there is ──
    function edit(a) {
        const d = el('dialog', 'dk-dialog mg-wide acc-dialog'), form = el('form', 'dk-form acc-edit');
        const heading = el('h2', '', a ? `Edit ${a.name}` : 'Add a person'); heading.id = 'accEditTitle'; d.setAttribute('aria-labelledby', heading.id);
        const field = (label, input, hint) => { const w = el('label', 'acc-field'); w.append(el('span', '', label), input); if (hint) w.append(el('small', 'st-muted', hint)); return w; };
        const user = el('input', 'filter-input'), name = el('input', 'filter-input');
        user.value = a?.username || ''; user.required = true; user.maxLength = 32; user.pattern = '[A-Za-z0-9][A-Za-z0-9._\\-]*'; user.autocapitalize = 'none'; user.spellcheck = false; user.autocomplete = 'off';
        name.value = a?.name || ''; name.maxLength = 80; name.autocomplete = 'off';
        const two = el('div', 'acc-two'); two.append(field('Username', user, 'What they sign in with'), field('Name', name, 'What the log and this page show'));

        const roles = el('fieldset', 'acc-roles'); roles.append(el('legend', '', 'Role'));
        const role = {};
        for (const [value, label, hint] of [['user', 'Limited', 'Only what you choose below'], ['admin', 'Administrator', 'Everything, also the terminal, Docker, servers and people']]) {
            const w = el('label', 'acc-role'), input = el('input'); input.type = 'radio'; input.name = 'role'; input.value = value; input.checked = (a?.role || 'user') === value;
            const words = el('span'); words.append(el('b', '', label), el('small', 'st-muted', hint)); w.append(input, words); roles.append(w); role[value] = input;
            input.addEventListener('change', () => { access.hidden = role.admin.checked; });
        }
        const access = el('fieldset', 'acc-access'); access.append(el('legend', '', 'What they may use')); access.hidden = role.admin.checked;
        const rows = el('div', 'acc-rows'), warn = el('p', 'acc-warn', OWN_CODE), all = [];
        const risky = () => { warn.hidden = !all.some(r => r.perms().some(p => ['deploy', 'edit', 'create'].includes(p))); };
        const add = g => {
            const row = el('div', 'acc-row'), top = el('div', 'acc-place'), at = place(g, risky), preset = el('select', 'filter-input'), boxes = el('div', 'acc-perms'), ticks = {};
            preset.setAttribute('aria-label', 'What they may do');
            for (const [value, label] of PRESETS) preset.add(new Option(label, value));
            preset.add(new Option('Choose…', 'own'));
            for (const [key, label] of groups(data.groups)) {
                const w = el('label', 'toggle-label'), c = el('input'); c.type = 'checkbox'; c.checked = g.perms.includes(key); c.disabled = key === 'read'; w.append(c, el('span', '', label)); boxes.append(w); ticks[key] = c;
                c.addEventListener('change', () => { preset.value = match(); risky(); });
            }
            const perms = () => Object.keys(ticks).filter(k => ticks[k].checked);
            const match = () => PRESETS.find(p => p[2].length === perms().length && p[2].every(x => ticks[x].checked))?.[0] || 'own';
            preset.value = match(); boxes.hidden = preset.value !== 'own';
            preset.addEventListener('change', () => { const p = PRESETS.find(x => x[0] === preset.value); if (p) for (const k in ticks) ticks[k].checked = p[2].includes(k); boxes.hidden = !!p; risky(); });
            const gone = button('Remove', 'term-btn', () => { all.splice(all.indexOf(entry), 1); row.remove(); risky(); });
            top.append(...at.nodes, preset, gone); row.append(top, boxes); rows.append(row);
            const entry = { read: () => ({ ...at.read(), perms: perms() }), perms };
            all.push(entry); risky();
        };
        const TERMINAL = 'terminal';
        (a ? a.grants.filter(g => g.kind !== TERMINAL) : [{ server: servers.length === 1 ? servers[0].id : '*', kind: 'service', name: '*', perms: ['read'] }]).forEach(add);
        access.append(rows, button('Add a server, service or database', 'term-btn', () => add({ server: servers[0]?.id || '*', kind: 'service', name: '*', perms: ['read'] })), warn);

        const api = el('input'); api.type = 'checkbox'; api.checked = !!a?.api;
        const apiRow = el('label', 'toggle-label acc-api'); apiRow.append(api, el('span', '', 'May make API keys and connect apps such as Claude, never with more access than this account'));
        access.append(apiRow);
        // A terminal is given one server at a time. ATS on that server makes the Linux user when this is saved, so say so first.
        const shells = el('fieldset', 'acc-access'), shell = {}, had = new Set((a?.grants || []).filter(g => g.kind === TERMINAL).map(g => g.server));
        shells.append(el('legend', '', 'Terminal'), el('p', 'st-muted', 'Off unless you turn it on, for each server. They get a shell of their own: an ordinary Linux user without sudo, in a closed room with the server\'s programs and one folder of their own. It cannot see services, their settings, databases, other people\'s files or ATS, and cannot reach this server\'s own ports or the local network. The full terminal stays with administrators.'));
        const known = [...servers, ...[...had].filter(id => !servers.some(s => s.id === id)).map(id => ({ id, name: 'A removed server' }))];
        const makes = el('p', 'acc-warn');
        const tell = () => { const fresh = known.filter(s => shell[s.id].checked && !had.has(s.id)); makes.hidden = !fresh.length; makes.textContent = `Saving makes a Linux user on ${fresh.map(s => s.name).join(', ')}, named ats-shell-…, with a folder in /var/lib/ats-shell. A server that cannot close such a room says so, and then gives no terminal.`; };
        for (const s of known) { const w = el('label', 'toggle-label'), c = el('input'); c.type = 'checkbox'; c.checked = had.has(s.id); c.addEventListener('change', tell); w.append(c, el('span', '', s.name)); shells.append(w); shell[s.id] = c; }
        shells.append(makes); tell(); shells.hidden = role.admin.checked;
        for (const input of Object.values(role)) input.addEventListener('change', () => { shells.hidden = role.admin.checked; });
        const pw = el('input', 'filter-input'); pw.type = 'password'; pw.required = true; pw.autocomplete = 'current-password';
        const error = el('p', 'acc-error'); error.setAttribute('role', 'alert');
        const ok = el('button', 'dk-primary', a ? 'Save' : 'Add'); ok.type = 'submit';
        const foot = el('div', 'dk-form-actions'); foot.append(button('Cancel', 'term-btn', () => d.close()), ok);
        form.append(heading, two, roles, access, shells, field('Your password', pw), error, foot);
        form.addEventListener('submit', async event => {
            event.preventDefault(); ok.disabled = true; error.textContent = '';
            const admin = role.admin.checked, body = { password: pw.value, username: user.value.trim(), role: admin ? 'admin' : 'user', grants: admin ? [] : [...all.map(r => r.read()), ...known.filter(s => shell[s.id].checked).map(s => ({ server: s.id, kind: TERMINAL, name: '*', perms: ['open'] }))], api: api.checked };
            if (name.value.trim()) body.name = name.value.trim();
            if (a?.id === data.me) delete body.role;
            try {
                const r = await send('/api/accounts' + (a ? '/' + a.id : ''), a ? 'PATCH' : 'POST', body);
                d.close();
                await after(a ? `${r.account.name} is saved. It counts from their next click.` : `${r.account.name} is added.`);
                const failed = (r.terminal || []).filter(t => !t.ok);
                if (failed.length) say(`${r.account.name} is saved, but without a terminal on ${failed.map(t => `${serverName(t.server)}: ${t.error}`).join('; ')}`, true);
                if (r.password) showOnce(`Password for ${r.account.name}`, `Give it to them privately. They sign in as ${r.account.username} and then choose their own.`, r.password);
            } catch (problem) { error.textContent = problem.message; }
            finally { ok.disabled = false; pw.value = ''; }
        });
        d.append(form);
        d.addEventListener('close', () => d.remove());
        document.body.append(d); d.showModal(); user.focus();
    }

    $('peopleAdd')?.addEventListener('click', async () => { if (!data) await load(); if (data) edit(null); });
    window.atsPeople = { load, groups, confirmWith, showOnce, place, where, serverList, el, button, say, when, OWN_CODE };
})();
