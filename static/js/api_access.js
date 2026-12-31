'use strict';
// Settings → API and MCP: turning it on, keys, connected apps, and the requests of either that wait for a person. And the banner on
// every page while one waits.
(() => {
    const $ = id => document.getElementById(id);
    const { el, button, say, when, confirmWith, showOnce, place, where, serverList, groups } = window.atsPeople;
    const MODES = [['allow', 'Yes'], ['ask', 'Ask me each time'], ['off', 'No']];
    const change = (path, method, body) => window.atsServers.change(path, body, method);
    let data = null;

    async function load() {
        const body = $('apiBody');
        if (!body || !window.atsServers) return;
        body.setAttribute('aria-busy', 'true');
        try { [data] = await Promise.all([window.atsServers.json('/api/keys'), serverList()]); render(); }
        catch (error) { body.replaceChildren(el('p', 'st-muted', error.message)); }
        body.removeAttribute('aria-busy');
    }

    const code = text => { const row = el('div', 'acc-copy'), c = el('code', '', text); const b = button('Copy', 'term-btn', async () => { try { await navigator.clipboard.writeText(text); b.textContent = 'Copied'; setTimeout(() => { b.textContent = 'Copy'; }, 1500); } catch (_) { getSelection().selectAllChildren(c); } }); row.append(c, b); return row; };

    function render() {
        const parts = [], live = data.keys.filter(k => !k.revoked_at);
        $('stApiNav').textContent = !data.enabled ? 'Off' : live.length ? `On · ${live.length} connected` : 'On';
        const head = el('article', 'st-card'), row = el('div', 'ai-acc-row'), text = el('div');
        text.append(el('h3', '', data.enabled ? 'API and MCP access is on' : 'API and MCP access is off'),
            el('p', 'st-muted', data.enabled ? 'Keys and connected apps work, each within its own limits.' : data.admin ? 'Nothing outside a browser can use this Monitor until you turn it on.' : 'An administrator can turn it on.'));
        row.append(text);
        if (data.admin) row.append(button(data.enabled ? 'Turn off' : 'Turn on', data.enabled ? 'term-btn' : 'term-btn srv-primary', () => confirmWith({
            title: data.enabled ? 'Turn off API and MCP access?' : 'Turn on API and MCP access?', go: data.enabled ? 'Turn off' : 'Turn on', danger: data.enabled,
            text: data.enabled ? 'Every key and connected app stops working at once. They work again when you turn this on.' : 'Turning it on gives nobody anything yet. Each key and app is made and approved separately, with your password.',
            run: async password => { await change('/api/keys/enabled', 'PUT', { on: !data.enabled, password }); await load(); say(data.enabled ? 'API and MCP access is on.' : 'API and MCP access is off.'); } })));
        head.append(row); parts.push(head);

        if (data.waiting.length) {
            const card = el('article', 'st-card ai-acc-pending'); card.append(el('h3', '', `Waiting for you (${data.waiting.length})`));
            for (const w of data.waiting) card.append(request(w));
            parts.push(card);
        }
        if (data.enabled) {
            const claude = el('article', 'st-card'); claude.append(el('h3', '', 'Connect Claude or Codex'));
            const steps = el('ol', 'acc-steps');
            const first = el('li', '', 'In Claude, open Customize, then Connectors, and press Add custom connector.');
            const second = el('li', '', 'Paste this address and press Add:'); second.append(code(data.url + '/mcp'));
            const third = el('li', '', 'Press Connect. This Monitor opens: sign in, choose what Claude may do, and approve.');
            steps.append(first, second, third); claude.append(steps);
            const more = el('details', 'ai-acc-how'); more.append(el('summary', '', 'Claude Code, Codex, and other programs'));
            more.append(el('p', 'st-muted', 'Claude Code: run this, then type /mcp in it and approve in the browser.'), code(`claude mcp add --transport http ats-monitor ${data.url}/mcp`),
                el('p', 'st-muted', 'Codex: run these two. The second opens this Monitor in the browser to approve.'), code(`codex mcp add ats-monitor --url ${data.url}/mcp`), code('codex mcp login ats-monitor'),
                el('p', 'st-muted', 'Anything else can use the API with a key. This lists what the key may do; docs/api.md in the Monitor has the rest.'), code(`curl -H "Authorization: Bearer YOUR_KEY" ${data.url}/api/v1`),
                el('p', 'st-muted', 'If Cloudflare Access or a bot rule stands before this Monitor, let /mcp, /oauth and /.well-known through it: Claude\'s servers call them, not your browser.'));
            claude.append(more); parts.push(claude);
        }
        parts.push(neverCard());
        const list = el('article', 'st-card'), top = el('div', 'ai-acc-row'), words = el('div');
        words.append(el('h3', '', 'Keys and connected apps'), el('p', 'st-muted', 'Each acts for the person it belongs to and never has more access than they do. The terminal, Docker, tunnels, people and settings are out of reach for all of them.'));
        top.append(words);
        if (data.enabled && data.allowed) top.append(button('New key', 'term-btn srv-primary', () => editor(null)));
        list.append(top);
        if (!data.allowed) list.append(el('p', 'acc-warn', 'Your account may not make keys or connect apps. An administrator can allow it under People.'));
        if (!data.keys.length) list.append(el('p', 'st-muted', 'None yet.'));
        else { const ul = el('ul', 'acc-keys'); data.keys.forEach(k => ul.append(item(k))); list.append(ul); }
        parts.push(list);
        $('apiBody').replaceChildren(...parts);
    }

    // ── what no AI does ──
    function neverCard() {
        const card = el('article', 'st-card'), row = el('div', 'ai-acc-row'), words = el('div'), ul = el('ul', 'acc-never');
        words.append(el('h3', '', 'What AI never does'), el('p', 'st-muted', 'Whatever a key, an app or an approval allows. It holds for every key and connected app here, and for the AI sessions on every server.'));
        row.append(words); if (data.admin) row.append(button('Change', 'term-btn', editNever));
        for (const n of data.never) ul.append(el('li', '', n.text));
        card.append(row, data.never.length ? ul : el('p', 'acc-warn', 'Nothing is on the list, so only the limits of each key, app and server count.'));
        const how = el('details', 'ai-acc-how');
        how.append(el('summary', '', 'What this can and cannot stop'),
            el('p', 'st-muted', 'Every request that comes through this Monitor or ATS is checked against the list, and refused. The AI is also told whose account it works for, what it may do and what it never does, so that it says so instead of trying. That note only guides it; the check is what stops it.'),
            el('p', 'st-muted', 'An AI session you start on a server also has a shell there, as the AI sessions account. A command it types in that shell does not come through ATS, so what that account can read on the server, it can read. docs/ai-access.md in ATS says how to narrow that account. And whoever may put code on a service can write code that reads that service\'s own settings.'));
        card.append(how);
        return card;
    }
    async function editNever() {
        let now;
        try { now = await window.atsServers.json('/api/ai-limits'); } catch (error) { return say(error.message, true); }
        const box = el('div', 'acc-never-edit'), ticks = {}, state = list => list.map(s => `${s.name}: ${s.error || (s.same ? 'has this list' : 'has another list')}`);
        for (const { id, text } of now.choices) { const w = el('label', 'toggle-label'), c = el('input'); c.type = 'checkbox'; c.checked = now.never.includes(id); w.append(c, el('span', '', text)); box.append(w); ticks[id] = c; }
        const off = now.servers.filter(s => !s.same);
        confirmWith({ title: 'What AI never does', go: 'Save', text: ['Ticked things are refused for every key, connected app and AI session, also when you would approve them.', box,
                ...(off.length ? [`Not the same on every server. ${state(off).join('. ')}. Saving sends the list again.`] : [])],
            run: async password => {
                const r = await change('/api/ai-limits', 'PUT', { password, never: Object.keys(ticks).filter(id => ticks[id].checked) });
                const left = r.servers.filter(s => !s.same);
                await load(); say(left.length ? `Saved here. Not on ${state(left).join('; ')}. AI sessions there still follow their old list.` : 'Saved, here and on every server.', !!left.length);
            } });
    }

    const SHORT = { read: 'see', control: 'start and stop', deploy: 'update', edit: 'change settings', create: 'make new', delete: 'delete', secrets: 'see passwords' };
    const may = modes => Object.entries(MODES.reduce((o, [m]) => ({ ...o, [m]: groups(data.groups).map(([g]) => g).filter(g => (modes[g] || 'off') === m) }), {}))
        .filter(([m, list]) => m !== 'off' && list.length).map(([m, list]) => (m === 'ask' ? 'asks first: ' : 'may: ') + list.map(g => SHORT[g] || g).join(', ')).join(' · ') || 'may do nothing';

    function item(k) {
        const li = el('li', k.works ? '' : 'is-off'), info = el('div'), top = el('div', 'acc-key-top');
        top.append(el('b', '', k.name), el('span', 'st-badge', k.kind === 'oauth' ? 'Connected app' : `Key …${k.hint}`));
        if (k.account_id !== data.me) top.append(el('span', 'st-badge', k.account));
        if (k.revoked_at) top.append(el('span', 'st-badge', 'Revoked')); else if (k.expires_at && k.expires_at * 1000 < Date.now()) top.append(el('span', 'st-badge', 'Expired')); else if (!k.works) top.append(el('span', 'st-badge', 'Does not work now'));
        info.append(top, el('small', 'st-muted', may(k.modes)), el('small', 'st-muted', k.scope ? 'only ' + k.scope.map(where).join(', ') : 'everything the account has'),
            el('small', 'st-muted', [`last used ${when(k.last_used)}${k.last_ip ? ' from ' + k.last_ip : ''}`, k.expires_at ? 'until ' + when(k.expires_at) : 'no end date'].join(' · ')));
        li.append(info);
        if (!k.revoked_at) {
            const acts = el('div', 'st-actions');
            acts.append(button('Change', 'term-btn', () => editor(k)), button('Revoke', 'term-btn st-sensitive', () => confirmWith({ title: `Revoke ${k.name}?`, text: 'It stops working at once, for good. Whatever uses it needs a new one.', go: 'Revoke', danger: true, password: false,
                run: async () => { await change('/api/keys/' + k.id, 'DELETE', {}); await load(); say(`${k.name} is revoked.`); } })));
            li.append(acts);
        }
        return li;
    }

    function editor(k) {
        const d = el('dialog', 'dk-dialog mg-wide acc-dialog'), form = el('form', 'dk-form acc-edit');
        const heading = el('h2', '', k ? `Change ${k.name}` : 'New API key'); heading.id = 'accKeyTitle'; d.setAttribute('aria-labelledby', heading.id);
        const name = el('input', 'filter-input'); name.required = true; name.maxLength = 60; name.value = k?.name || ''; name.placeholder = 'What it is for'; name.autocomplete = 'off';
        const field = (label, input) => { const w = el('label', 'acc-field'); w.append(el('span', '', label), input); return w; };
        const modes = el('fieldset', 'acc-access'), picks = {}; modes.append(el('legend', '', 'What it may do'));
        for (const [group, label] of groups(data.groups)) {
            const line = el('label', 'cn-row'), pick = el('select', 'filter-input'); for (const [v, t] of MODES) pick.add(new Option(t, v)); pick.value = (k ? k.modes : data.defaults)[group] || 'off';
            line.append(el('span', '', label), pick); modes.append(line); picks[group] = pick;
        }
        modes.append(el('p', 'st-muted', '“Ask me each time” holds the request until you approve it here. “Yes” does it right away, so use it only for what may go wrong without you.'));
        const scope = el('fieldset', 'acc-access'); scope.append(el('legend', '', 'Where'));
        const every = el('input'), everyRow = el('label', 'toggle-label'), rows = el('div', 'acc-rows'), all = []; every.type = 'checkbox'; every.checked = !k?.scope; everyRow.append(every, el('span', '', 'Everywhere the account has access'));
        const add = g => { const row = el('div', 'acc-place'), at = place(g), entry = at; row.append(...at.nodes, button('Remove', 'term-btn', () => { all.splice(all.indexOf(entry), 1); row.remove(); })); rows.append(row); all.push(entry); };
        const more = button('Add a server, service or database', 'term-btn', () => add({ server: '*', kind: 'service', name: '*' }));
        const paint = () => { rows.hidden = more.hidden = every.checked; if (!every.checked && !all.length) add({ server: '*', kind: 'service', name: '*' }); };
        (k?.scope || []).forEach(add); every.addEventListener('change', paint); paint();
        scope.append(everyRow, rows, more);
        const days = el('select', 'filter-input'); for (const [v, t] of [[30, '30 days'], [90, '90 days'], [365, 'a year'], [0, 'no end']]) days.add(new Option(t, v)); days.value = '90';
        const pw = el('input', 'filter-input'); pw.type = 'password'; pw.required = true; pw.autocomplete = 'current-password';
        const error = el('p', 'acc-error'); error.setAttribute('role', 'alert');
        const ok = el('button', 'dk-primary', k ? 'Save' : 'Make the key'); ok.type = 'submit';
        const foot = el('div', 'dk-form-actions'); foot.append(button('Cancel', 'term-btn', () => d.close()), ok);
        form.append(heading, field('Name', name), modes, scope, ...(k ? [] : [field('Works for', days)]), field('Your password', pw), error, foot);
        form.addEventListener('submit', async event => {
            event.preventDefault(); ok.disabled = true; error.textContent = '';
            const body = { password: pw.value, name: name.value, modes: Object.fromEntries(Object.entries(picks).map(([g, p]) => [g, p.value])), scope: every.checked ? null : all.map(r => r.read()) };
            if (!k && days.value !== '0') body.days = Number(days.value);
            try {
                const r = await change('/api/keys' + (k ? '/' + k.id : ''), k ? 'PATCH' : 'POST', body);
                d.close(); await load(); say(k ? 'Saved.' : 'The key is made.');
                if (r.key) showOnce('Your new key', 'Copy it now: it is shown only this once, and only its fingerprint is kept here. Anyone who has it can do what it may do, so keep it like a password.', r.key);
            } catch (problem) { error.textContent = problem.message; }
            finally { ok.disabled = false; pw.value = ''; }
        });
        d.append(form); d.addEventListener('close', () => d.remove()); document.body.append(d); d.showModal(); name.focus();
    }

    const what = w => `${w.op}${w.target ? ' · ' + w.target : ''}`;
    function request(w) {
        const row = el('div', 'ai-acc-req'), info = el('div', 'ai-acc-req-what');
        info.append(el('b', '', what(w)), el('small', 'st-muted', [w.key, w.account, w.server, `until ${new Date(w.expires_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`].filter(Boolean).join(' · ')));
        if (w.summary) info.append(el('code', 'ai-acc-args', w.summary));
        const acts = el('div', 'st-actions'), decide = approve => async () => { for (const b of acts.children) b.disabled = true; try { await change('/api/keys/approvals/' + w.id, 'POST', { approve }); say(approve ? 'Approved. It happens when the app sends the request again.' : 'Denied.'); } catch (error) { say(error.message, true); } await Promise.all([load(), poll()]); };
        acts.append(button('Deny', 'term-btn st-sensitive', decide(false)), button('Approve', 'term-btn srv-primary', decide(true)));
        row.append(info, acts); return row;
    }

    async function poll() {
        const banner = $('keyAskBanner');
        if (!banner || !window.atsServers || document.hidden) return;
        let waiting = [];
        try { waiting = (await window.atsServers.json('/api/keys/waiting')).waiting || []; } catch { return; }
        banner.hidden = !waiting.length;
        if (!waiting.length) { banner.replaceChildren(); return; }
        const text = el('span', '', waiting.length === 1 ? `${waiting[0].key} asks to run ${what(waiting[0])}.` : `${waiting.length} requests from keys and apps are waiting for you (first: ${waiting[0].key}, ${what(waiting[0])}).`);
        banner.replaceChildren(text, button('Review', 'term-btn srv-primary', () => { document.querySelector('.nav-link[data-tab="settings"]')?.click(); $('st-nav-api')?.click(); window.scrollTo(0, 0); }));
        if (!$('st-api')?.hidden && data && data.waiting.length !== waiting.length) load();
    }
    const start = () => { poll(); setInterval(poll, 15000); document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); }); };
    if (window.atsServers) start(); else document.addEventListener('ats-servers-ready', start, { once: true });
    window.atsApi = { load };
})();
