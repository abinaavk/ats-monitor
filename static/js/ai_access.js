'use strict';
// Settings → AI access: what AI sessions may do with this server's services (ats-ai), the requests waiting for the
// owner, and the history. Also the banner every page shows while a request waits for approval.
(() => {
    const $ = id => document.getElementById(id);
    const RULES = [['allow', 'Allow'], ['ask', 'Ask me'], ['off', 'Off']];
    const STATUS = {pending: 'Waiting for you', approved: 'Approved', running: 'Running', done: 'Done', failed: 'Failed',
                    denied: 'Denied', expired: 'Expired', refused: 'Not allowed'};
    const TONE = {done: 'ok', approved: 'ok', running: 'ok', failed: 'bad', denied: 'bad', refused: 'bad', expired: 'warn', pending: 'warn'};
    let data = null, busy = false;

    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const ago = t => {
        const s = Math.max(0, Math.round(Date.now() / 1000 - t));
        return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : new Date(t * 1000).toLocaleString();
    };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const servers = () => window.atsServers;
    const what = r => `${r.op}${r.service ? ' · ' + r.service : ''}${r.server_name ? ' on ' + r.server_name : ''}`;
    // With a Monitor of its own, every server keeps its own rules: ask for the selected one, or the one a request came from.
    const at = (path, server) => { const id = server || window.atsTarget?.id; return id ? `${path}?server=${encodeURIComponent(id)}` : path; };

    async function load() {
        const body = $('aiAccessBody');
        if (!body || !servers()) return;
        body.setAttribute('aria-busy', 'true');
        try { await window.atsServerReady; } catch { /* the message below says what is wrong */ }
        try { data = await servers().json(at('/api/ai-access')); }
        catch (error) { body.replaceChildren(el('p', 'st-muted', error.message)); body.removeAttribute('aria-busy'); return; }
        render();
        body.removeAttribute('aria-busy');
    }

    async function save(change) {
        if (busy) return;
        busy = true;
        try { const r = await servers().change(at('/api/ai-access'), change, 'PUT'); data.policy = r.policy; say('AI access saved.'); }
        catch (error) { say(error.message, true); }
        finally { busy = false; render(); }
    }

    async function decide(id, approve, server) {
        try { await servers().change(at(`/api/ai-access/requests/${id}`, server), {approve}); say(approve ? 'Approved: the AI session continues now.' : 'Denied.'); }
        catch (error) { say(error.message, true); }
        await Promise.all([load(), poll()]);
    }

    function render() {
        const body = $('aiAccessBody'), p = data.policy;
        const nav = $('stAiNavState'); if (nav) nav.textContent = p.enabled ? 'On' : 'Off';
        const parts = [];

        // On / off, and whether the daemon is listening.
        const head = el('article', 'st-card ai-acc-head');
        const row = el('div', 'ai-acc-row');
        const text = el('div');
        text.append(el('h3', '', p.enabled ? 'AI sessions can manage services' : 'AI access is off'),
            el('p', 'st-muted', p.enabled ? 'Each kind of action below follows its rule. Turn this off to stop every AI request at once.'
                : 'AI sessions get "AI access is off" for every request until you turn this on.'));
        const toggle = el('button', 'term-btn ' + (p.enabled ? '' : 'srv-primary'), p.enabled ? 'Turn off' : 'Turn on');
        toggle.type = 'button'; toggle.setAttribute('aria-pressed', String(p.enabled));
        toggle.addEventListener('click', () => save({enabled: !p.enabled}));
        row.append(text, toggle); head.append(row);
        if (!data.socket) {
            const warn = el('p', 'ai-acc-warn', 'The ATS daemon is not listening for AI sessions yet. Update ATS on this server (git pull, then restart ATS), and make sure ai_user is set in /etc/ats/config.yml.');
            head.append(warn);
        }
        parts.push(head);

        // Requests waiting for the owner.
        const waiting = [...data.requests.filter(r => r.status === 'pending'), ...(data.elsewhere || [])];
        if (waiting.length) {
            const card = el('article', 'st-card ai-acc-pending');
            card.append(el('h3', '', `Waiting for you (${waiting.length})`));
            for (const r of waiting) card.append(requestRow(r, true));
            parts.push(card);
        }

        // One rule per kind of action.
        const rules = el('article', 'st-card');
        rules.append(el('h3', '', 'What AI sessions may do'));
        const list = el('div', 'ai-acc-rules');
        for (const g of data.groups) {
            const line = el('div', 'ai-acc-rule');
            const label = el('div');
            label.append(el('b', '', g.label), el('small', 'st-muted', g.operations.join(', ')));
            const pick = el('select', 'filter-input'); pick.setAttribute('aria-label', g.label);
            for (const [value, name] of RULES) pick.add(new Option(name, value, false, p.rules[g.id] === value));
            pick.disabled = !p.enabled;
            pick.addEventListener('change', () => save({rules: {[g.id]: pick.value}}));
            line.append(label, pick); list.append(line);
        }
        const secret = el('div', 'ai-acc-rule');
        const slabel = el('div');
        slabel.append(el('b', '', 'Show secret values'), el('small', 'st-muted', 'Environment variable values and webhook secrets in what AI sessions read. Off: they see the names only, and can still set values.'));
        const spick = el('select', 'filter-input'); spick.setAttribute('aria-label', 'Show secret values');
        for (const [value, name] of [['off', 'Off'], ['allow', 'Allow']]) spick.add(new Option(name, value, false, p.rules.secrets === value));
        spick.disabled = !p.enabled;
        spick.addEventListener('change', () => save({rules: {secrets: spick.value}}));
        secret.append(slabel, spick); list.append(secret);
        rules.append(list);
        const never = Array.isArray(p.never) ? p.never.map(id => String((data.never || {})[id] || id).toLowerCase()) : null;
        rules.append(el('p', 'acc-warn', never === null ? 'ATS on this server is too old for the list of things AI never does. Update ATS there.'
            : never.length ? `Never, whatever is chosen above: ${never.join('; ')}. Change that list under API and MCP.` : 'Nothing is on the list of things AI never does. You can add to it under API and MCP.'));
        rules.append(el('p', 'st-muted', 'Every session is told this when it starts, with whose account it runs for. That note only guides it. These rules stop what goes through ATS; they do not stop a command typed in the session\'s own shell.'));
        rules.append(el('p', 'st-muted', `"Ask me" shows the request here and on every Monitor page, and sends your alert channels a note. The AI session waits up to ${Math.round(data.ask_timeout / 60)} minutes.`));
        parts.push(rules);

        // History: eight rows, then the list scrolls inside its card.
        const hist = el('article', 'st-card');
        hist.append(el('h3', '', 'Recent AI requests'));
        const done = data.requests.filter(r => r.status !== 'pending');
        if (!done.length) hist.append(el('p', 'st-muted', 'None yet. An AI session runs "ats-ai ai.policy" to see what it may do, then "ats-ai services.list".'));
        else {
            const ul = el('ul', 'ai-acc-history');
            for (const r of done) ul.append(requestRow(r, false));
            hist.append(ul);
        }
        parts.push(hist);

        const how = el('details', 'st-card ai-acc-how');
        how.append(el('summary', '', 'How AI sessions use this'));
        const pre = el('pre', 'ai-acc-code');
        pre.textContent = 'ats-ai ai.policy\nats-ai services.list\nats-ai services.logs \'{"name": "shop", "source": "error", "lines": 80}\'\n' +
            'ats-ai services.deploy \'{"name": "shop", "repo_url": "git@github.com:me/shop.git", "domain": "shop.example.com"}\'\n' +
            'ats-ai services.env.set \'{"name": "shop", "set": {"DEBUG": "0"}}\'\nats-ai services.action \'{"name": "shop", "action": "restart"}\'';
        how.append(el('p', 'st-muted', 'The command is installed for the AI sessions account at /usr/local/bin/ats-ai. Only that account (and root) can reach ATS through it.'), pre);
        parts.push(how);

        body.replaceChildren(...parts);
    }

    function requestRow(r, actions) {
        const li = el(actions ? 'div' : 'li', 'ai-acc-req');
        const info = el('div', 'ai-acc-req-what');
        const top = el('div');
        top.append(el('b', '', what(r)));
        const badge = el('span', 'st-badge ai-acc-status', STATUS[r.status] || r.status); badge.dataset.tone = TONE[r.status] || '';
        top.append(badge);
        info.append(top);
        info.append(el('small', 'st-muted', [ago(r.created), r.who, r.group].filter(Boolean).join(' · ')));
        if (r.args && r.args !== '{}') info.append(el('code', 'ai-acc-args', r.args));
        if (r.error) info.append(el('small', 'ai-acc-err', r.error));
        li.append(info);
        if (actions) {
            const box = el('div', 'st-actions');
            const deny = el('button', 'term-btn st-sensitive', 'Deny'); deny.type = 'button';
            const ok = el('button', 'term-btn srv-primary', 'Approve'); ok.type = 'button';
            deny.addEventListener('click', () => { deny.disabled = ok.disabled = true; decide(r.id, false, r.server); });
            ok.addEventListener('click', () => { deny.disabled = ok.disabled = true; decide(r.id, true, r.server); });
            box.append(deny, ok); li.append(box);
        }
        return li;
    }

    // The banner on every page while a request waits.
    async function poll() {
        const banner = $('aiAskBanner');
        if (!banner || !servers() || document.hidden) return;
        let pending = [];
        try { pending = (await servers().json('/api/ai-access/pending')).pending || []; } catch { return; }
        if (!pending.length) { banner.hidden = true; banner.replaceChildren(); return; }
        const first = pending[0];
        const text = el('span', '', pending.length === 1 ? `An AI session asks to run ${what(first)}.` : `${pending.length} AI requests are waiting for you (first: ${what(first)}).`);
        const review = el('button', 'term-btn srv-primary', 'Review'); review.type = 'button';
        review.addEventListener('click', () => {
            document.querySelector('.nav-link[data-tab="settings"]')?.click();
            $('st-nav-ai')?.click();
            window.scrollTo(0, 0);
        });
        banner.replaceChildren(text, review);
        banner.hidden = false;
        if (!$('st-ai')?.hidden && data && data.requests.filter(r => r.status === 'pending').length + (data.elsewhere || []).length !== pending.length) load();
    }

    $('aiAccessRefresh')?.addEventListener('click', load);
    const start = () => { poll(); setInterval(poll, 15000); document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); }); };
    if (window.atsServers) start(); else document.addEventListener('ats-servers-ready', start, {once: true});
    window.atsAiAccess = {load, poll};
})();
