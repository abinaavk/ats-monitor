'use strict';
// Settings → Git, DNS & backups → Pushes: where Git hosts send pushes, each connected repository with its last push, the webhooks on
// the repositories (looked at, or put right, when asked) and the search for pushes that never arrived. Only in control mode.
(() => {
    const $ = id => document.getElementById(id);
    const card = $('intPushCard'), box = $('intPushes');
    if (!card) return;
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const say = (text, error = false) => { const m = $('stMessage'); if (m) { m.textContent = text; m.classList.toggle('error', error); } };
    const when = at => new Date(at * 1000).toLocaleString();
    const STATES = { right: 'Webhook is right', old: 'Calls the old address', off: 'Webhook is turned off', missing: 'No webhook', unknown: 'Could not be checked' };
    const RESULTS = { updated: 'updated', dispatched: 'handed over', accepted: 'waiting', skipped: 'updates are off', failed: 'failed', busy: 'busy', ignored: 'nothing to do' };
    let checked = {};

    async function call(path, method = 'GET', body) {
        const r = await fetch(path, { method, credentials: 'same-origin', headers: Object.assign({ 'X-Requested-With': 'ats-monitor' }, body ? { 'Content-Type': 'application/json' } : {}),
            body: body ? JSON.stringify(body) : undefined });
        const data = await r.json().catch(() => ({}));
        if (r.status === 401) { window.atsToLogin?.(); throw new Error('Sign in again to continue.'); }
        if (!r.ok || data.ok === false) throw Object.assign(new Error(data.error || `Request failed (HTTP ${r.status})`), { code: data.code });
        return data.data;
    }
    function address(label, value) {
        const row = el('div', 'st-row'), text = el('span');
        text.append(label + ' ', el('code', '', value));
        const copy = el('button', 'term-btn st-mini', 'Copy');
        copy.type = 'button'; copy.setAttribute('aria-label', 'Copy ' + label.toLowerCase());
        copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(value); say('Address copied.'); } catch { say('Copying is not allowed here. Select the address instead.', true); } });
        row.append(text, copy);
        return row;
    }
    async function webhooks(fix, button) {
        const label = button.textContent;
        button.disabled = true; button.textContent = fix ? 'Setting…' : 'Checking…';
        try {
            const data = await call('/api/pushes/webhooks', 'POST', { fix });
            checked = Object.fromEntries(data.webhooks.map(w => [w.repository, w]));
            const wrong = data.webhooks.filter(w => w.state !== 'right').length;
            say(wrong ? `${wrong} of ${data.webhooks.length} webhooks need a look.` : 'Every webhook is right.', !!wrong);
        } catch (e) { say(e.message, true); }
        button.disabled = false; button.textContent = label;
        load();
    }
    function render(data) {
        const list = el('ul', 'st-list');
        for (const r of data.connected) {
            const li = el('li', 'st-row'), text = el('span'), hook = checked[r.repository];
            text.append(el('b', '', r.repository), ` ${r.branch} → ${r.service} on ${r.server}`, el('br'),
                el('span', 'st-muted', r.last ? `Last push ${when(r.last.at)}: ${RESULTS[r.last.result] || String(r.last.result).replace(/_/g, ' ')}${r.last.result === 'failed' ? ' · ' + r.last.message : ''}` : 'No push yet'));
            if (hook) text.append(el('br'), el('span', 'st-muted', STATES[hook.state] + (hook.error ? ': ' + hook.error : '')));
            li.append(text); list.append(li);
        }
        const bar = el('div', 'st-row');
        const check = el('button', 'term-btn', 'Check webhooks'); check.type = 'button';
        check.addEventListener('click', () => webhooks(false, check));
        const fix = el('button', 'term-btn srv-primary', 'Set them on the repositories'); fix.type = 'button';
        fix.addEventListener('click', () => {
            if (confirm('Set the push webhook on every repository listed here, with the connected Git accounts? A missing one is added, one that calls an old address is moved. Their secrets stay the same.')) webhooks(true, fix);
        });
        bar.append(check, fix);
        const late = el('label', 'mg-switch'), box2 = el('input'), track = el('span', 'mg-track');
        box2.type = 'checkbox'; box2.checked = data.catch_up.on; box2.setAttribute('role', 'switch'); track.setAttribute('aria-hidden', 'true');
        late.append(box2, track, el('span', '', 'Look for missed pushes'));
        box2.addEventListener('change', async () => {
            box2.disabled = true;
            try { await call('/api/pushes/settings', 'PUT', { catch_up: box2.checked }); say(box2.checked ? 'Missed pushes are looked for.' : 'Missed pushes are no longer looked for.'); }
            catch (e) { say(e.message, true); }
            load();
        });
        const c = data.catch_up, notes = el('ul', 'st-list');
        for (const f of c.found.slice(-5).reverse()) notes.append(el('li', '', `${when(f.at)} · ${f.repository} ${f.commit.slice(0, 7)} never arrived; ${f.service} was updated`));
        for (const p of c.problems) notes.append(el('li', '', `${p.server}${p.service ? ' · ' + p.service : ''}: ${p.problem}`));
        box.replaceChildren(address('Webhook address', data.address), ...(data.old_address ? [address('Also answers at', data.old_address)] : []),
            data.connected.length ? list : el('p', 'st-muted', 'No repository is connected yet. Deploy a site, or connect one in its Git and webhook tab.'),
            ...(data.connected.length ? [bar] : []), late,
            el('p', 'st-muted', 'Git hosts send a push once. After a start and every ten minutes the Monitor asks each server for the newest commit and updates what it missed.' + (c.on && c.looked_at ? ` Last look ${when(c.looked_at)}.` : '')),
            ...(notes.children.length ? [notes] : []));
    }
    async function load() {
        try { const data = await call('/api/pushes'); card.hidden = false; render(data); }
        catch (e) { if (e.code === 'unsupported') { card.hidden = true; return; } card.hidden = false; box.replaceChildren(el('p', 'st-muted', e.message)); }
    }
    window.atsPushes = { load };
})();
