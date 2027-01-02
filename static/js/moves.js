'use strict';
// Settings → Move a site: choose a site and the server it goes to, follow the move, then delete the old copy or move back.
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const list = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
    const size = n => n >= 1024 ** 3 ? (n / 1024 ** 3).toFixed(1) + ' GB' : Math.max(1, Math.round(n / 1024 ** 2)) + ' MB';
    let servers = [], timer = null, checked = null, turn = 0, drawn = '';

    async function call(path, method = 'GET', body) {
        const r = await fetch('/api/' + path, {method, credentials: 'same-origin',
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
            try { await work(); drawn = ''; } catch (e) { say(e.message, true); }
            finally { b.disabled = false; refresh(); }
        });
        return b;
    };
    const act = (m, action, confirm) => call(`moves/${m.id}/action`, 'POST', Object.assign({action}, confirm === undefined ? {} : {confirm}));

    // Something that cannot be undone: the button works once the site's name is typed beside it.
    function typed(m, text, work) {
        const row = el('div', 'lb-actions mv-typed'), input = el('input', 'filter-input'), id = `mv-${m.id}-${text.length}`;
        const label = el('label', '', `Type ${m.service} to confirm`); label.htmlFor = id;
        input.id = id; input.autocomplete = 'off'; input.spellcheck = false;
        const go = button(text, () => work(input.value.trim()), 'st-sensitive');
        go.disabled = true;
        input.addEventListener('input', () => { go.disabled = input.value.trim() !== m.service; });
        row.append(label, input, go);
        return row;
    }

    const HEAD = {moving: 'Moving', failed: 'Not moved', moved: 'Moved', deleting: 'Deleting the old copy', cancelling: 'Cancelling', forcing: 'Taking over'};
    function card(m) {
        const box = el('article', 'st-card lb-card');
        const head = el('div', 'lb-line');
        head.append(el('h3', '', m.service), el('span', 'st-badge' + (m.state === 'moved' ? ' trusted' : ''), HEAD[m.state] || m.state));
        box.append(head, el('p', 'st-muted', `From ${m.from.name} to ${m.to.name}` + (m.databases.length ? `, with the database${m.databases.length > 1 ? 's' : ''} ${list(m.databases)}` : '') +
            (m.names.length > 1 ? `. ${list(m.names.filter(n => n !== m.service))} move${m.names.length > 2 ? '' : 's'} too` : '')));
        if (m.state === 'moving') {
            const steps = el('ol', 'mv-steps');
            for (const s of m.steps) {
                const li = el('li', 'mv-' + s.state, s.text);
                if (s.state === 'now') li.setAttribute('aria-current', 'step');
                li.append(el('span', 'sr-only', s.state === 'done' ? ' (done)' : s.state === 'now' ? ' (now)' : ''));
                steps.append(li);
            }
            box.append(steps);
            if (m.lines.length) {
                const d = el('details', 'lb-log'); d.dataset.id = m.id + 'lines';
                d.append(el('summary', '', 'What the server is doing')); d.append(el('pre', 'mv-lines', m.lines.join('\n'))); box.append(d);
            }
            box.append(el('p', 'st-muted', 'You can close this page. The move goes on by itself.'));
            if (m.waiting) {
                box.append(el('p', 'lb-problem', `${m.from.name} stopped the site and then went away before it could confirm that ${m.to.name} may take over. When it is back, this goes on by itself.`),
                    el('p', '', `Only if ${m.from.name} is broken for good: ${m.to.name} has everything that was saved and can open the site without it.`),
                    typed(m, `Open it on ${m.to.name}`, async name => { await act(m, 'force', name); say(`Opening ${m.service} on ${m.to.name}.`); }));
            }
        }
        if (m.unseen) box.append(el('p', 'lb-problem', `No answer right now: ${m.unseen} The move goes on without this Monitor.`));
        if (m.error) box.append(el('p', 'lb-problem', m.error));
        if (m.state === 'failed') {
            box.append(el('p', '', `The site runs on ${m.from.name} as before.`));
            const actions = el('div', 'lb-actions');
            actions.append(button('Try again', async () => { await act(m, 'retry'); say('Trying again. What was copied already is kept.'); }),
                button('Cancel the move', async () => {
                    if (!confirm(`Cancel moving ${m.service}? What was copied to ${m.to.name} so far is deleted there.`)) return;
                    await act(m, 'cancel'); say('Cancelling the move.');
                }));
            box.append(actions);
        }
        if (m.state === 'moved') {
            box.append(el('p', '', `The site runs on ${m.to.name}` + (m.away ? `. It was away for ${Math.round(m.away)} seconds` : '') + `. The copy on ${m.from.name} is switched off and kept as a way back.`));
            for (const n of m.notes) box.append(el('p', 'lb-problem', n));
            const actions = el('div', 'lb-actions');
            if (m.notes.length) actions.append(button('Try again', async () => { await act(m, 'retry'); say('Trying the rest again.'); }));
            actions.append(button(`Move back to ${m.from.name}`, async () => {
                if (!confirm(`Move ${m.service} back to ${m.from.name}? Everything saved since the move goes back with it. The site is away for a short time, as before.`)) return;
                await act(m, 'back'); say(`Moving ${m.service} back to ${m.from.name}.`);
            }));
            box.append(actions, el('p', 'mv-end', `Everything works? Then delete the copy on ${m.from.name}. A last backup of its data stays there. After that there is no way back except another move.`),
                typed(m, 'Delete the old copy', async name => { await act(m, 'delete', name); say(`Deleting the old copy on ${m.from.name}.`); }));
        }
        if (m.log.length) {
            const d = el('details', 'lb-log'); d.dataset.id = m.id;
            d.append(el('summary', '', 'Recent activity'));
            const l = el('ul');
            for (const x of m.log) l.append(el('li', x.level === 'warn' ? 'lb-warn' : '', `${atsWhen.full(x.at)} · ${x.text}`));
            d.append(l); box.append(d);
        }
        return box;
    }

    async function refresh() {
        const box = $('mvList');
        if (!box) return;
        let data;
        try { data = await call('moves'); }
        catch (e) { drawn = ''; $('mvAdd').hidden = true; const none = window.atsControl.missing(e); window.atsControl.show('move', none, 'Moving a site to another server needs', ['mvList']); if (none) { clearInterval(timer); timer = null; } else box.replaceChildren(el('p', 'st-muted', e.message)); return; }
        const known = JSON.stringify(servers);
        servers = data.servers;
        $('mvIdle').hidden = data.working;
        $('mvAdd').hidden = servers.length < 2;
        if (JSON.stringify(servers) !== known) fillServers();
        const now = JSON.stringify(data.moves);
        if (now === drawn || (box.contains(document.activeElement) && document.activeElement.tagName === 'INPUT')) return;       // never take away what is being typed
        drawn = now;
        const open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.id));
        const focus = [...box.querySelectorAll('button,summary')].indexOf(document.activeElement);
        box.replaceChildren(...(data.moves.length ? data.moves.map(card)
            : [el('p', 'st-muted', servers.length < 2 ? 'Moving a site needs at least two servers that have joined this Monitor. Add one in Settings → Servers.' : 'Nothing is being moved.')]));
        box.querySelectorAll('details').forEach(d => { d.open = open.has(d.dataset.id); });
        if (focus >= 0) box.querySelectorAll('button,summary')[focus]?.focus();
    }

    // ── choosing a site ──────────────────────────────────────────────────────
    function fill(select, first, options, keep) {
        select.replaceChildren(new Option(first, ''), ...options);
        select.value = options.some(o => o.value === keep) ? keep : '';
    }
    function fillServers() {
        const keep = $('mvFrom').value;
        fill($('mvFrom'), 'Choose a server', servers.map(s => new Option(s.name, s.id)), keep);
        if ($('mvFrom').value !== keep) pickedServer();
    }
    function reset(all) {
        checked = null; $('mvCheck').replaceChildren(); $('mvStart').disabled = true;
        if (all) { fill($('mvTo'), 'Choose a site first', []); $('mvTo').disabled = true; }
    }
    async function pickedServer() {
        const mine = ++turn, from = $('mvFrom').value, sites = $('mvService');
        reset(true); sites.disabled = true;
        fill(sites, from ? 'Loading its sites…' : 'Choose a server first', []);
        if (!from) return;
        try {
            const data = await call('balance/services?server=' + encodeURIComponent(from));
            if (mine !== turn) return;
            fill(sites, data.services.length ? 'Choose a site' : 'No sites on this server', data.services.map(s => new Option(s.domain ? `${s.name} (${s.domain})` : s.name, s.name)));
            sites.disabled = !data.services.length;
        } catch (e) { if (mine === turn) fill(sites, e.message, []); }
    }
    function pickedSite() {
        turn++; reset(true);
        if (!$('mvService').value) return;
        const others = servers.filter(s => s.id !== $('mvFrom').value);
        fill($('mvTo'), 'Choose a server', others.map(s => new Option(s.name, s.id)));
        $('mvTo').disabled = false;
        if (others.length === 1) { $('mvTo').value = others[0].id; pickedTarget(); }
    }
    async function pickedTarget() {
        const mine = ++turn, from = $('mvFrom').value, to = $('mvTo').value, service = $('mvService').value;
        reset();
        if (!to) return;
        $('mvCheck').replaceChildren(el('p', 'st-muted', 'Asking both servers whether this can be done…'));
        let found;
        try { found = await call(`moves/check?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&service=${encodeURIComponent(service)}`); }
        catch (e) { if (mine === turn) $('mvCheck').replaceChildren(el('p', 'lb-problem', e.message)); return; }
        if (mine !== turn) return;
        const box = el('div', 'lb-check lb-' + (found.problems.length ? 'data' : found.notes.length ? 'care' : 'ready'));
        box.setAttribute('role', found.problems.length ? 'alert' : 'note');
        box.append(el('strong', '', found.problems.length ? 'This has to be fixed first.' : 'Both servers are ready.'));
        const lines = found.problems.length ? found.problems : found.notes;
        if (!found.problems.length) box.append(el('p', '', `${list(found.names)}${found.databases.length ? ` and the database${found.databases.length > 1 ? 's' : ''} ${list(found.databases)}` : ''}: ${size(found.size)}.`));
        if (lines.length) { const l = el('ul'); lines.forEach(x => l.append(el('li', '', x))); box.append(l); }
        $('mvCheck').replaceChildren(box);
        checked = found;
        $('mvStart').disabled = Boolean(found.problems.length);
    }
    $('mvFrom')?.addEventListener('change', pickedServer);
    $('mvService')?.addEventListener('change', pickedSite);
    $('mvTo')?.addEventListener('change', pickedTarget);
    $('mvForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        if (!checked) return;
        const service = $('mvService').value, to = $('mvTo').selectedOptions[0].textContent, from = $('mvFrom').selectedOptions[0].textContent;
        if (!confirm(`Move ${list(checked.names)} from ${from} to ${to}?\n\nMost is copied while the site runs. Then it is away for a short time, usually less than a minute, while the last changes are copied. Nothing is deleted on ${from} until you say so.`)) return;
        $('mvStart').disabled = true;
        try {
            await call('moves', 'POST', {service, from: $('mvFrom').value, to: $('mvTo').value});
            say(`Moving ${service} to ${to}. This page shows how far it is.`);
            $('mvFrom').value = ''; pickedServer();
        } catch (e) { say(e.message, true); $('mvStart').disabled = false; }
        drawn = ''; refresh();
    });

    function load() {
        refresh();
        clearInterval(timer);
        timer = setInterval(() => {
            if ($('st-move').hidden || !$('tab-settings').classList.contains('active')) { clearInterval(timer); timer = null; return; }
            if (!document.hidden) refresh();
        }, 4000);
    }
    if ($('mvForm')) { fillServers(); pickedServer(); }          // the lists say what to choose first, never nothing
    window.atsMoves = {load};
    if (!$('st-move').hidden && $('tab-settings').classList.contains('active')) load();
})();
