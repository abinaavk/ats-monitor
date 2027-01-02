'use strict';
// Settings → Backups: whether the backups come back (test restores on every server), what the Monitor uploaded and the way
// back to a server, and the recovery keys. The server side is backup_vault.py here and ats_restore_test.py in ATS.
(() => {
    const $ = id => document.getElementById(id);
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const button = (text, run, cls = 'term-btn st-mini') => { const b = el('button', cls, text); b.type = 'button'; b.addEventListener('click', () => run(b)); return b; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const when = at => at ? atsWhen.full(at) : '';
    const size = n => n == null ? '' : n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : n >= 1e6 ? Math.round(n / 1e6) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB';
    const madeAt = text => { const m = /^(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)/.exec(text || ''); return m ? when(new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5]) / 1000) : ''; };
    const WORD = { passed: ['Came back', 'ok'], incomplete: ['Not complete', 'bad'], failed: ['Did not come back', 'bad'], untested: ['Could not be tested', 'warn'] };
    let servers = [], about = null, polling = 0;

    async function call(path, method = 'GET', body) {
        const r = await fetch('/api/central-backups' + path, { method, credentials: 'same-origin',
            headers: Object.assign({ 'X-Requested-With': 'ats-monitor' }, body ? { 'Content-Type': 'application/json' } : {}), body: body ? JSON.stringify(body) : undefined });
        const data = await r.json().catch(() => ({}));
        if (r.status === 401) { window.atsToLogin?.(); throw new Error('Sign in again to continue.'); }
        if (!r.ok || data.ok === false) throw Object.assign(new Error(data.error || `Request failed (HTTP ${r.status})`), { code: data.code });
        return data.data;
    }

    // ── what the server at the top of the menu has now ───────────────────────
    async function loadHere() {
        const box = $('bkHere'), server = await window.atsServerReady.catch(() => null);
        if (!box || !server) return;
        const [b, h, v] = await Promise.all(['/backups', '/settings', '/services'].map(p => window.atsServers.get(server.id, '/api/manage' + p).catch(e => ({ ok: false, error: e.message }))));
        $('bkHereName').textContent = server.name || 'this server';
        if (!b.ok) { $('bkHereSum').textContent = ''; box.replaceChildren(el('p', 'st-muted', b.error)); return; }
        const groups = new Map(), drive = h.ok && h.data.gdrive || {};
        for (const x of v.ok && v.data.services || []) groups.set(x.name, []);
        for (const x of b.data.backups || []) { const name = x.service || x.service_name || x.name; if (!name) continue; if (!groups.has(name)) groups.set(name, []); groups.get(name).push(x); }
        const at = x => atsWhen.read(x.timestamp) || 0, rows = [...groups].map(([name, all]) => { all.sort((p, q) => at(q) - at(p)); return { name, all, newest: all[0], sent: all.find(x => x.location === 'gdrive') }; })
            .sort((p, q) => !p.newest - !q.newest || (q.newest ? at(q.newest) : 0) - (p.newest ? at(p.newest) : 0) || p.name.localeCompare(q.name));
        const kept = rows.reduce((n, r) => n + r.all.length, 0), bytes = rows.reduce((n, r) => n + r.all.reduce((m, x) => m + (x.size_bytes || 0), 0), 0);
        $('bkHereSum').textContent = kept ? `${kept} kept, ${size(bytes)}` : '';
        if (!rows.length) { box.replaceChildren(el('p', 'st-muted', 'No service on this server yet.')); return; }
        const wrap = el('div', 'mg-tablewrap'), table = el('table', 'mg-mini'), top = el('thead'), head = el('tr'), body = el('tbody'), names = ['Service', 'Newest', 'Size', 'Kept here', 'On Google Drive'];
        for (const n of names) { const th = el('th', '', n); th.scope = 'col'; head.append(th); }
        for (const r of rows) {
            const tr = el('tr'), open = el('button', 'mg-link', r.name); open.type = 'button'; open.addEventListener('click', () => vwOpenService(r.name, 'backups'));
            const here = r.all.filter(x => x.location !== 'gdrive').length;
            for (const [i, c] of [open, r.newest ? el('span', '', when(r.newest.timestamp)) : el('span', 'mg-st warn', 'No backup'), r.newest ? size(r.newest.size_bytes) : '—', r.newest ? String(here) : '—', r.sent ? el('span', 'mg-st ok', when(r.sent.timestamp)) : el('span', 'st-muted', 'None')].entries()) { const td = el('td'); td.dataset.label = names[i]; td.append(c); tr.append(td); }
            body.append(tr);
        }
        top.append(head); table.append(top, body); wrap.append(table);
        box.replaceChildren(wrap, el('p', 'st-muted', drive.remote ? `Uploads of this server go to ${drive.remote} and stay ${drive.retention_days || '?'} days. Change that under This server, Edit host settings.` : 'This server uploads nothing by itself: no Google Drive is set under This server, Edit host settings.'));
    }

    // ── test restores, per server ────────────────────────────────────────────
    const rank = t => !t.newest ? 1 : !t.local ? 2 : ({ failed: 5, incomplete: 5, untested: 4 })[t.local.state] || ({ failed: 5, incomplete: 5, untested: 3 })[t.gdrive?.state] || 0;
    function testRow(t) {
        const li = el('li', 'bv-row'), head = el('div', 'bv-head');
        const bad = t.local && t.local.state !== 'passed' ? t.local : t.gdrive && t.gdrive.state !== 'passed' ? t.gdrive : t.local;
        const [word, tone] = !t.newest ? ['No backup', 'warn'] : bad ? WORD[bad.state] || [bad.state, 'warn'] : ['Not tested yet', 'warn'];
        head.append(el('b', '', t.name + (t.kind === 'database' ? ' (database)' : '')), el('span', 'mg-st ' + tone, word));
        li.append(head);
        if (bad) li.append(el('p', 'st-muted', `${bad.location === 'gdrive' ? 'The copy on Google Drive, ' : ''}${when(bad.at)}: ${bad.message}${/[.!]$/.test(bad.message) ? '' : '.'}`));
        else if (!t.newest) li.append(el('p', 'st-muted', 'Nothing has been backed up here yet.'));
        if (t.gdrive && bad !== t.gdrive) li.append(el('p', 'st-muted', `The copy on Google Drive came back on ${when(t.gdrive.at)}.`));
        return li;
    }
    async function loadTests() {
        const box = $('bvTests');
        if (!box) return;
        if (!servers.length) { box.replaceChildren(el('p', 'st-muted', 'No servers have joined yet.')); return; }
        box.replaceChildren(...servers.map(s => {
            const part = el('section', 'bv-server');
            part.append(el('h4', '', s.name), el('p', 'st-muted', 'Loading…'));
            (async () => {
                const r = await window.atsServers.get(s.id, '/api/manage/backups/tests').catch(() => ({ ok: false, error: 'It does not answer.' }));
                if (!r.ok) { part.lastChild.textContent = /HTTP 404|[Uu]nsupported|unknown operation/.test(r.error + (r.code || '')) ? 'Update ATS on this server to test its backups.' : 'It could not be asked: ' + r.error; return; }
                if (!r.data.settings) { part.lastChild.textContent = 'Update ATS on this server to test its backups.'; return; }          // one that is older answers something else
                s.key = r.data.key;
                const tests = r.data.tests.slice().sort((a, b) => rank(b) - rank(a)), good = tests.filter(t => !rank(t)).length;
                const top = el('div', 'bv-head'), often = el('select', 'filter-input');
                often.setAttribute('aria-label', 'How often backups are tested on ' + s.name);
                for (const [v, text] of [['day', 'Test every day'], ['week', 'Test every week'], ['off', 'Do not test']]) often.add(new Option(text, v, false, v === r.data.settings.every));
                often.addEventListener('change', async () => {
                    const done = await window.atsServers.on(s.id, '/api/manage/backups/tests', { every: often.value }, 'PUT');
                    say(done.ok ? `Saved for ${s.name}.` : done.error, !done.ok);
                    if (!done.ok) often.value = r.data.settings.every; else r.data.settings.every = often.value;
                });
                top.append(el('h4', '', s.name), often);
                const shown = tests.filter(t => rank(t)), rest = tests.filter(t => !rank(t));
                part.replaceChildren(top, el('p', 'bv-sum' + (shown.some(t => rank(t) >= 4) ? ' bad' : ''), !tests.length ? 'Nothing on this server has data to back up.' :
                    good === tests.length ? `All ${tests.length} came back in the last test.` : `${good} of ${tests.length} came back in the last test.`));
                if (shown.length) { const list = el('ul', 'bv-list'); list.append(...shown.map(testRow)); part.append(list); }
                if (rest.length) { const more = el('details'), list = el('ul', 'bv-list'); list.append(...rest.map(testRow)); more.append(el('summary', '', 'Show what came back'), list); part.append(more); }
                keysNote();
            })();
            return part;
        }));
    }

    // ── recovery keys ────────────────────────────────────────────────────────
    function unsaved() {
        if (!about) return [];
        const saved = about.keys.saved, out = about.settings.remote && saved.monitor !== about.keys.id ? ['the Monitor'] : [];
        return out.concat(servers.filter(s => s.key && saved[s.id] !== s.key).map(s => s.name));
    }
    function keysNote() {
        const box = $('bvKeysNote'), names = unsaved();
        if (!box) return;
        box.className = names.length ? 'mg-note warn' : 'st-muted';
        box.textContent = names.length ? `Not kept anywhere else yet: ${names.join(', ')}. If that machine's disk dies, nobody can open its uploaded backups without the key.`
            : 'You said that you keep these keys somewhere else. Get them again after you add a server.';
    }
    function keyText(keys) {
        return ['ATS recovery keys, ' + atsWhen.date(new Date()) + ' ' + new Date().getFullYear(), '', 'Keep this file somewhere that is not one of your servers, such as a password manager.',
            'Whoever has a key can open the backups made with it.', '', ...keys.filter(k => k.key).flatMap(k => [k.who + ':', k.key, '']),
            'Without a Monitor: put the key in a file called key.txt, then', 'openssl enc -d -aes-256-cbc -pbkdf2 -in BACKUP.enc -out BACKUP -pass file:key.txt', ''].join('\n');
    }
    async function showKeys(b) {
        const box = $('bvKeysBox');
        b.disabled = true;
        try {
            const { keys } = await call('/keys', 'POST', {}), text = keyText(keys), pre = el('pre', 'mg-pre bv-keys', text); pre.dataset.keep = '';
            const failed = keys.filter(k => k.error);
            const file = button('Save as a file', () => atsSaveFile('ats-recovery-keys.txt', 'text/plain', text), 'term-btn');
            const copy = button('Copy', async () => { try { await navigator.clipboard.writeText(text); say('Copied. Paste it into your password manager.'); } catch { say('Copying was not allowed. Select the text instead.', true); } }, 'term-btn');
            const kept = button('I have kept them', async () => {
                try { about.keys = await call('/keys/saved', 'POST', { keys: Object.fromEntries(keys.filter(k => k.key).map(k => [k.of, k.id])) }); box.replaceChildren(); keysNote(); say('Good. You can get them again any time.'); }
                catch (e) { say(e.message, true); }
            }, 'term-btn srv-primary');
            const row = el('div', 'st-actions'); row.append(copy, file, kept);
            box.replaceChildren(...(failed.length ? [el('p', 'mg-note warn', failed.map(k => `${k.who}: no key yet (${k.error})`).join('. '))] : []), pre, row);
        } catch (e) { say(e.message, true); }
        b.disabled = false;
    }
    function drawKeys() {
        const box = $('bvKeys');
        const form = el('form'), label = el('label', '', 'A key from before'), input = el('input', 'filter-input'), place = el('select', 'filter-input'), go = el('button', 'term-btn', 'Add key');
        label.htmlFor = input.id = 'bvKeyInput'; atsSecret(input); input.required = true; go.type = 'submit';
        const where = el('label', '', 'It opens uploads of'); place.id = where.htmlFor = 'bvKeyPlace';
        place.add(new Option('A Monitor I had before', '')); for (const s of servers) place.add(new Option(`A server that ${s.name} replaces`, s.id));
        form.append(el('p', 'st-muted', 'After a disk died: give the new Monitor or the new server the key that you kept, and it opens the older backups again.'), label, input, where, place, go);
        form.addEventListener('submit', async event => {
            event.preventDefault(); go.disabled = true;
            try { const done = await call('/keys/add', 'POST', { key: input.value, server_id: place.value }); form.reset(); say(done.used_for === 'everything' ? 'Added. New backups use this key too.' : 'Added. It opens the older backups.'); loadUploads(); }
            catch (e) { say(e.message, true); }
            input.value = ''; go.disabled = false;
        });
        const more = el('details'); more.append(el('summary', '', 'Add a key from before'), form);
        const note = el('p'); note.id = 'bvKeysNote'; const shown = el('div'); shown.id = 'bvKeysBox';
        box.replaceChildren(note, button('Show the keys', showKeys, 'term-btn'), shown, more);
        keysNote();
    }

    // ── uploads and the way back ─────────────────────────────────────────────
    function drawReturns(rows) {
        const box = $('bvReturns');
        if (!box) return;
        box.replaceChildren(...rows.slice(0, 4).map(r => {
            const line = el('div', 'bv-return ' + r.state);
            line.append(el('b', '', `${r.name || r.path}, ${madeAt(r.made)}`), el('p', 'st-muted', r.message));
            return line;
        }));
        clearTimeout(polling);
        if (rows.some(r => r.state === 'running') && !$('st-backups').hidden) polling = setTimeout(async () => { try { drawReturns((await call('')).returns); } catch { /* asked again when the page is opened */ } }, 2500);
    }
    async function loadUploads() {
        const box = $('bvUploads');
        if (!box || !about) return;
        if (!about.settings.remote) { box.replaceChildren(el('p', 'st-muted', 'The Monitor has no storage set yet. Set one under "Backups for all servers", and its uploads are listed here.')); return; }
        box.replaceChildren(el('p', 'st-muted', 'Reading the storage…'));
        let uploads;
        try { uploads = (await call('/uploads')).uploads; } catch (e) { box.replaceChildren(el('p', 'mg-note bad', e.message), button('Try again', loadUploads, 'term-btn')); return; }
        if (!uploads.length) { box.replaceChildren(el('p', 'st-muted', 'Nothing has been uploaded yet.')); return; }
        const groups = new Map();
        for (const u of uploads) { const key = u.path.slice(0, u.path.lastIndexOf('/')); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(u); }
        const pick = el('select', 'filter-input'), list = el('ul', 'bv-list'), label = el('label', '', 'Backups of');
        pick.id = label.htmlFor = 'bvWhat';
        for (const [key, rows] of [...groups].sort((a, b) => a[0].localeCompare(b[0]))) pick.add(new Option(`${rows[0].name}${rows[0].kind === 'database' ? ' (database)' : ''}, from ${rows[0].server}`, key));
        const draw = () => {
            const rows = groups.get(pick.value), checked = about.checks.find(c => c.folder === pick.value);
            list.replaceChildren(...(checked ? [el('li', 'st-muted', checked.state === 'passed' ? `The newest was fetched back and checked on ${when(checked.at)}.` : `The check on ${when(checked.at)} failed: ${checked.message}`)] : []), ...rows.map(u => {
                const li = el('li', 'bv-row'), head = el('div', 'bv-head'), to = el('select', 'filter-input');
                head.append(el('b', '', madeAt(u.made)), el('span', 'mg-st ' + (u.encrypted ? 'ok' : 'warn'), u.encrypted ? 'Encrypted' : 'Not encrypted'));
                to.setAttribute('aria-label', 'Server to give this backup to');
                for (const s of servers) to.add(new Option(s.name, s.id, false, s.name.replace(/[^A-Za-z0-9_.-]+/g, '-') === u.server));
                const give = button('Give it back', async b => {
                    b.disabled = true;
                    try { await call('/uploads/return', 'POST', { path: u.path, server_id: to.value }); say(`On its way to ${to.selectedOptions[0].text}. Nothing is restored until you press Restore there.`); drawReturns((await call('')).returns); }
                    catch (e) { say(e.message, true); }
                    b.disabled = false;
                }, 'term-btn');
                const row = el('div', 'bv-give'); row.append(el('span', 'st-muted', size(u.size)), ...(servers.length ? [to, give] : []));
                li.append(head, row);
                return li;
            }));
        };
        pick.addEventListener('change', draw);
        box.replaceChildren(label, pick, list); draw();
    }

    async function load() {
        if (!$('bvTests')) return;
        loadHere();
        try { about = await call(''); } catch (e) {
            // Without control mode there is no central storage and no key of the Monitor; what each server keeps and tests is still asked from it.
            const none = window.atsControl.missing(e);
            window.atsControl.show('backups', none, 'One schedule and one storage for all servers, uploads and recovery keys need', ['bkCentral']);
            if (!none) { for (const id of ['bvTests', 'bvKeys', 'bvUploads']) $(id).replaceChildren(el('p', 'st-muted', e.message)); return; }
            try { servers = (await (await fetch('/api/servers', { credentials: 'same-origin' })).json()).servers.filter(s => s.local || s.paired && s.connected); } catch { servers = []; }
            loadTests(); return;
        }
        servers = about.servers;
        drawKeys(); drawReturns(about.returns); loadTests(); loadUploads();
    }
    window.atsBackupVault = { load };
})();
