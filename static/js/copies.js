'use strict';
// Settings → Load balancing → Live copies: a site with its database on a primary and a secondary server, how close the second is, and changing places.
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const list = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
    const bytes = n => n >= 1024 ** 3 ? (n / 1024 ** 3).toFixed(1) + ' GB' : n >= 1024 ** 2 ? Math.round(n / 1024 ** 2) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
    const ago = at => { const s = Math.max(0, Math.round(Date.now() / 1000 - at)); return s < 90 ? `${s} seconds ago` : s < 5400 ? `${Math.round(s / 60)} minutes ago` : atsWhen.full(at); };
    const MODES = {
        safe: ['Safe', 'A save counts only once both servers have it, so a server that dies takes nothing with it. Saving is a little slower, and waits a few seconds when the second server drops out.'],
        fast: ['Fast', 'Saving does not wait for the second server. What was saved in the last moment can be missing there if the primary dies.'],
    };
    // What the second server may lack when it takes over by itself, in words; empty when that is nothing.
    const risk = (files, mode, databases, compose = []) => [
        mode === 'fast' && databases.length ? 'In fast mode, what was saved in the last moment can be missing.' : '',
        files.length ? `Files and SQLite of ${list(files)} follow about once a minute, so up to a minute of them can be missing.` : '',
        compose.length ? `Everything ${list(compose)} keeps, its own databases too, follows as a whole copy about once a minute. What was saved since the last one can be missing.` : ''].filter(Boolean).join(' ');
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
    const act = (s, action, more = {}) => call(`copies/${s.id}/action`, 'POST', Object.assign({action}, more));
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
    // Something that cannot be undone: the button works once the site's name is typed beside it.
    function typed(s, text, work) {
        const row = el('div', 'lb-actions mv-typed'), input = el('input', 'filter-input'), id = `lc-${s.id}-${text.length}`;
        const label = el('label', '', `Type ${s.service} to confirm`); label.htmlFor = id;
        input.id = id; input.autocomplete = 'off'; input.spellcheck = false;
        const go = button(text, () => work(input.value.trim()), 'st-sensitive');
        go.disabled = true;
        input.addEventListener('input', () => { go.disabled = input.value.trim() !== s.service; });
        row.append(label, input, go);
        return row;
    }

    function serverRow(s, x, main) {
        const row = el('li', 'lb-server'), head = el('div', 'lb-line'), name = el('span', 'lb-name');
        const bad = !x.answers || x.waiting;
        const dot = el('span', 'lb-dot lb-' + (bad ? 'bad' : main || s.condition === 'ok' ? 'ok' : 'warn')); dot.setAttribute('aria-hidden', 'true');
        name.append(dot, el('strong', '', x.name), el('span', 'st-badge', main ? 'Primary' : 'Secondary'));
        head.append(name, el('span', 'lb-facts', !x.answers ? 'Does not answer the Monitor' : x.waiting ? 'Waiting' : main ? 'Runs the site' : s.condition === 'ok' ? 'In step' : 'Following'));
        row.append(head);
        const more = el('dl', 'lb-more');
        const fact = (label, value, cls) => { const d = el('div'); d.append(el('dt', '', label), el('dd', cls, value)); more.append(d); };
        if (main && x.still?.pause != null && x.answers) fact('Stood still for the last copy', x.still.pause < 1 ? 'Less than a second' : `${Math.round(x.still.pause)} seconds`);
        if (main && s.databases.length && x.answers) fact('Still to be copied', s.primary.behind == null ? 'Unknown' : s.primary.behind < 1024 ? 'Nothing' : bytes(s.primary.behind));
        if (!main && x.answers) {
            if (x.still) fact('Whole copy of the app', 'From ' + ago(x.still.at));
            if (x.files_at) fact('Files and settings', 'Copied ' + ago(x.files_at));
            if (x.way) fact('Connected', x.way === 'tunnel' ? 'Through Cloudflare' : 'Directly');
        }
        if (more.children.length) row.append(more);
        if (x.error && s.state === 'on') row.append(el('p', 'lb-problem', x.error));
        if (x.waiting) {
            row.append(el('p', 'lb-problem', `${x.name} was away and does not run the site until it knows that ${s.secondary.name} did not take over meanwhile. It asks that server and this Monitor by itself.`),
                typed(s, 'Run it here anyway', async name => { await act(s, 'alone', {confirm: name}); say(`Starting ${s.service} on ${x.name}.`); }));
        }
        if (x.kept) {
            row.append(el('p', '', `${x.name} was the primary when ${main ? s.secondary.name : s.primary.name} took over. What it held then is kept there, set aside (${atsWhen.full(x.kept)}).`),
                typed(s, 'Delete what was set aside', async name => { await act(s, 'aside', {confirm: name, server: x.id}); say('Deleted.'); }));
        }
        return row;
    }

    // Whether the second server takes over without anybody asking.
    function auto(s) {
        const box = el('div', 'lc-auto'), label = el('label', 'lb-choice'), input = el('input'), text = el('span'), lack = risk(s.files, s.mode, s.databases, s.compose);
        input.type = 'checkbox'; input.checked = s.auto;
        text.append(el('strong', '', 'Switch by itself'), ' ', el('small', '', `When ${s.primary.name} cannot be reached for about 15 seconds, ${s.secondary.name} takes over. The site is away for about half a minute then.` + (lack ? ' ' + lack : '')));
        label.append(input, text); box.append(label);
        input.addEventListener('change', async () => {
            const on = input.checked;
            if (on && lack && !confirm(`Let ${s.secondary.name} take over ${s.service} by itself? ${lack}`)) { input.checked = false; return; }
            input.disabled = true;
            try { await act(s, 'auto', {on}); say(on ? `${s.secondary.name} takes over by itself from now on.` : `${s.secondary.name} takes over only when you say so.`); }
            catch (e) { input.checked = !on; say(e.message, true); }
            finally { input.disabled = false; input.blur(); drawn = ''; refresh(); }
        });
        const waits = s.pending.map(id => id === s.primary.id ? s.primary.name : s.secondary.name);
        if (waits.length) box.append(el('p', 'st-muted', `${list(waits)} ${waits.length > 1 ? 'have' : 'has'} not heard this yet.`));
        for (const x of s.troubles) box.append(el('p', 'lb-problem', `${x.server}: ${x.text}`));
        return box;
    }

    // Who decides, and who does when this Monitor is off.
    function judgeCard(j, sets) {
        const mine = sets.filter(s => s.auto);
        if (!mine.length && !j.on) return [];
        const box = el('article', 'st-card lb-card'), head = el('div', 'lb-line');
        head.append(el('h3', '', 'When this Monitor is off'), el('span', 'st-badge' + (j.on && j.holds && !j.leaving ? ' trusted' : ''), j.leaving ? 'Being turned off' : !j.on ? 'Not covered' : j.holds ? 'Covered' : 'No contact'));
        box.append(head);
        if (j.beside.length) box.append(el('p', 'lb-problem', `This Monitor runs on ${list(j.beside)} itself. When that machine goes off, the one that decides goes with it. Run the Monitor on a machine of its own` + (j.on ? ', or leave this backup on.' : ', or turn on the backup below.')));
        box.append(el('p', '', 'This Monitor decides when a second server takes over, so that the two never run a site at the same time.'));
        if (j.on) {
            box.append(el('p', '', j.leaving ? 'It ends as soon as both servers have heard it.' : 'While this Monitor is off or cannot be reached, a small record in your Cloudflare account decides by the same rules.'));
            if (j.error) box.append(el('p', 'lb-problem', `Cloudflare: ${j.error}`));
            else if (!j.holds) box.append(el('p', 'lb-problem', 'This Monitor has not reached the record for a while.'));
        } else {
            box.append(el('p', '', 'While it is off, the two servers keep each other going, but nobody takes over. And if the second server cannot be reached at the same time, the primary stops the site too, because it cannot know whether the other one runs it.'),
                el('p', '', `As a backup, a small record in your Cloudflare account can decide meanwhile. It fits in Cloudflare's free plan. The Cloudflare tokens of this Monitor and of both servers need the permission ${j.need} for it.`));
        }
        const row = el('div', 'lb-actions');
        row.append(j.on && !j.leaving
            ? button('Turn off the backup', async () => { if (confirm('Turn off the backup at Cloudflare? Nobody takes over while this Monitor is off then.')) { await call('copies/backup', 'POST', {on: false}); say('Turning off the backup.'); } }, 'st-sensitive')
            : button('Turn on the backup', async () => { await call('copies/backup', 'POST', {on: true}); say('The backup is on.'); }));
        box.append(row);
        return [box];
    }

    const HEAD = {making: 'Being set up', failed: 'Not set up', switching: 'Changing places', taking: 'Taking over', stopping: 'Stopping'};
    function card(s) {
        const box = el('article', 'st-card lb-card'), head = el('div', 'lb-line');
        head.append(el('h3', '', s.service), el('span', 'st-badge' + (s.state === 'on' && s.condition === 'ok' ? ' trusted' : ''), HEAD[s.state] || s.words || 'On'));
        box.append(head, el('p', 'st-muted', (s.domain || '') + (s.databases.length ? `${s.domain ? ' · ' : ''}database${s.databases.length > 1 ? 's' : ''} ${list(s.databases)}` : '') +
            (s.names.length > 1 ? ` · together with ${list(s.names.filter(n => n !== s.service))}` : '')));
        if (s.state === 'making' || s.state === 'failed') {
            box.append(el('p', '', `${s.primary.name} runs the site. ${s.secondary.name} gets the live copy.`));
            if (s.lines.length) {
                const d = el('details', 'lb-log'); d.dataset.id = s.id + 'lines';
                d.append(el('summary', '', 'What the server is doing'), el('pre', 'mv-lines', s.lines.join('\n'))); box.append(d);
            }
        } else {
            const rows = el('ul', 'lb-servers');
            rows.append(serverRow(s, s.primary, true), serverRow(s, s.secondary, false));
            box.append(rows);
        }
        if (s.state === 'on') box.append(auto(s));
        if (s.unseen) box.append(el('p', 'lb-problem', `No answer right now: ${s.unseen}`));
        if (s.error) box.append(el('p', 'lb-problem', s.error));
        const actions = el('div', 'lb-actions');
        if (s.state === 'on') {
            const swap = button(`Make ${s.secondary.name} the primary`, async () => {
                if (!confirm(`Let ${s.secondary.name} run ${s.service} and ${s.primary.name} follow it? The site is away for a few seconds. Nothing is lost: the last changes are copied first.`)) return;
                await act(s, 'switch'); say(`${s.secondary.name} is becoming the primary.`);
            });
            swap.disabled = s.condition !== 'ok';
            if (!s.gone) actions.append(swap);
            if (s.databases.length) {
                const pick = el('select', 'filter-input'); pick.setAttribute('aria-label', `How ${s.service} saves`);
                pick.append(...Object.entries(MODES).map(([k, v]) => new Option(v[0] + ' mode', k))); pick.value = s.mode;
                pick.addEventListener('change', async () => {
                    const [name, text] = MODES[pick.value];
                    if (confirm(`${name} mode for ${s.service}? ${text}`)) { try { await act(s, 'mode', {mode: pick.value}); say(`${name} mode.`); } catch (e) { say(e.message, true); } }
                    pick.blur(); drawn = ''; refresh();
                });
                actions.append(pick);
            }
        }
        if (s.state === 'failed') actions.append(button('Try again', async () => { await act(s, 'retry'); say('Trying again. What was copied already is kept.'); }));
        if (s.state === 'failed' || s.state === 'on') {
            actions.append(button(s.state === 'on' ? 'Stop the live copy' : 'Give up', async () => {
                if (!confirm(`Delete the copy of ${s.service} on ${s.secondary.name}? ${s.primary.name} goes on running the site alone.` + (s.unanswered && s.state === 'on' ? ` ${s.secondary.name} does not answer now: its copy is deleted when it is back.` : ''))) return;
                await act(s, 'stop', {without: s.unanswered}); say('Stopping the live copy.');
            }, 'st-sensitive'));
        }
        if (actions.children.length) box.append(actions);
        if (s.gone) {
            box.append(el('p', 'mv-end', `${s.primary.name} does not answer. ` + (s.auto ? `${s.secondary.name} takes over by itself if the copy was in step. If that has not happened after a minute, it was not.` : 'If it only restarted, wait: it goes on by itself.') + ` If it is broken, ${s.secondary.name} can take over with everything that reached it` +
                (s.databases.length && s.mode === 'safe' ? '. In safe mode that is every save to the database while the two were in step.' : '.') + (s.files.length ? ' Files and SQLite can miss up to the last minute.' : '') + (s.compose.length && s.secondary.still ? ` Its last whole copy is from ${ago(s.secondary.still.at)}: what was saved after that is missing there.` : '')),
                typed(s, `Let ${s.secondary.name} take over`, async name => { await act(s, 'takeover', {confirm: name}); say(`${s.secondary.name} is taking over ${s.service}.`); }));
        }
        if (s.log.length) {
            const d = el('details', 'lb-log'); d.dataset.id = s.id;
            d.append(el('summary', '', 'Recent activity'));
            const l = el('ul');
            for (const x of s.log) l.append(el('li', x.level === 'warn' ? 'lb-warn' : '', `${atsWhen.full(x.at)} · ${x.text}`));
            d.append(l); box.append(d);
        }
        return box;
    }

    async function refresh() {
        const box = $('lcList');
        if (!box) return;
        let data;
        try { data = await call('copies'); }
        catch (e) { drawn = ''; $('lcAdd').hidden = true; const none = window.atsControl.missing(e); window.atsControl.show('copies', none, 'Keeping a live copy on a second server needs', ['lcList']); if (none) { clearInterval(timer); timer = null; } else box.replaceChildren(el('p', 'st-muted', e.message)); return; }
        const known = JSON.stringify(servers);
        servers = data.servers;
        $('lcAdd').hidden = servers.length < 2;
        if (JSON.stringify(servers) !== known) fillServers();
        const now = JSON.stringify([data.sets, data.judge]);
        if (now === drawn || (box.contains(document.activeElement) && document.activeElement.matches('select,input:not([type=checkbox])'))) return;       // never take away what is being typed
        drawn = now;
        const open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.id));
        const focus = [...box.querySelectorAll('button,summary')].indexOf(document.activeElement);
        box.replaceChildren(...(data.sets.length ? [...data.sets.map(card), ...judgeCard(data.judge, data.sets)]
            : [el('p', 'st-muted', servers.length < 2 ? 'A live copy needs at least two servers that have joined this Monitor. Add one in Settings → Servers.' : 'No site has a live copy yet.')]));
        box.querySelectorAll('details').forEach(d => { d.open = open.has(d.dataset.id); });
        if (focus >= 0) box.querySelectorAll('button,summary')[focus]?.focus();
    }

    // ── choosing a site ──────────────────────────────────────────────────────
    function fill(select, first, options, keep) {
        select.replaceChildren(new Option(first, ''), ...options);
        select.value = options.some(o => o.value === keep) ? keep : '';
    }
    function fillServers() {
        const keep = $('lcFrom').value;
        fill($('lcFrom'), 'Choose a server', servers.map(s => new Option(s.name, s.id)), keep);
        if ($('lcFrom').value !== keep) pickedServer();
    }
    function reset(all) {
        checked = null; $('lcCheck').replaceChildren(); $('lcStart').disabled = true; $('lcMode').hidden = $('lcAutoRow').hidden = true;
        if (all) { fill($('lcTo'), 'Choose a site first', []); $('lcTo').disabled = true; }
    }
    async function pickedServer() {
        const mine = ++turn, from = $('lcFrom').value, sites = $('lcService');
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
        if (!$('lcService').value) return;
        const others = servers.filter(s => s.id !== $('lcFrom').value);
        fill($('lcTo'), 'Choose a server', others.map(s => new Option(s.name, s.id)));
        $('lcTo').disabled = false;
        if (others.length === 1) { $('lcTo').value = others[0].id; pickedTarget(); }
    }
    async function pickedTarget() {
        const mine = ++turn, from = $('lcFrom').value, to = $('lcTo').value, service = $('lcService').value;
        reset();
        if (!to) return;
        $('lcCheck').replaceChildren(el('p', 'st-muted', 'Asking both servers whether this can be done…'));
        let found;
        try { found = await call(`copies/check?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&service=${encodeURIComponent(service)}`); }
        catch (e) { if (mine === turn) $('lcCheck').replaceChildren(el('p', 'lb-problem', e.message)); return; }
        if (mine !== turn) return;
        const box = el('div', 'lb-check lb-' + (found.problems.length ? 'data' : found.notes.length ? 'care' : 'ready'));
        box.setAttribute('role', found.problems.length ? 'alert' : 'note');
        box.append(el('strong', '', found.problems.length ? 'This has to be fixed first.' : 'Both servers are ready.'));
        const lines = found.problems.length ? found.problems : found.notes;
        if (lines.length) { const l = el('ul'); lines.forEach(x => l.append(el('li', '', x))); box.append(l); }
        $('lcCheck').replaceChildren(box);
        checked = found;
        $('lcMode').hidden = Boolean(found.problems.length || !found.databases.length);
        $('lcStart').disabled = $('lcAutoRow').hidden = Boolean(found.problems.length);
        $('lcAuto').checked = !risk(found.files, 'safe', found.databases, found.compose);
        describe();
    }
    const chosen = () => document.querySelector('input[name="lcModeOf"]:checked')?.value || 'safe';
    function describe() {
        $('lcAutoText').textContent = 'When the primary cannot be reached for about 15 seconds, the secondary takes over without anybody asking. ' + (checked ? risk(checked.files, chosen(), checked.databases, checked.compose) : '');
    }
    document.querySelectorAll('input[name="lcModeOf"]').forEach(x => x.addEventListener('change', describe));
    $('lcFrom')?.addEventListener('change', pickedServer);
    $('lcService')?.addEventListener('change', pickedSite);
    $('lcTo')?.addEventListener('change', pickedTarget);
    $('lcForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        if (!checked) return;
        const service = $('lcService').value, to = $('lcTo').selectedOptions[0].textContent, from = $('lcFrom').selectedOptions[0].textContent;
        const mode = chosen();
        if (!confirm(`Keep a live copy of ${list(checked.names)} on ${to}?\n\n${from} goes on running it.` + (checked.databases.length ? ' Its database is moved into a PostgreSQL of its own first, which takes the site away for some seconds.' : ''))) return;
        $('lcStart').disabled = true;
        try {
            await call('copies', 'POST', {service, from: $('lcFrom').value, to: $('lcTo').value, mode, auto: $('lcAuto').checked});
            say(`Setting up a live copy of ${service} on ${to}.`);
            $('lcFrom').value = ''; pickedServer();
        } catch (e) { say(e.message, true); $('lcStart').disabled = false; }
        drawn = ''; refresh();
    });

    function load() {
        refresh();
        clearInterval(timer);
        timer = setInterval(() => {
            if ($('st-copies').hidden || !$('tab-settings').classList.contains('active')) { clearInterval(timer); timer = null; return; }
            if (!document.hidden) refresh();
        }, 4000);
    }
    window.atsCopies = {load};
    if ($('lcForm')) { fillServers(); pickedServer(); }          // the lists say what to choose first, never nothing
    if (!$('st-copies').hidden && $('tab-settings').classList.contains('active')) load();
})();
