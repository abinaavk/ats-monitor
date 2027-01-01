'use strict';
// Settings → Servers → Outside check: Cloudflare says so when this Monitor and the servers are all silent (outside_check.py).
(() => {
    const box = document.getElementById('outsideCheck');
    if (!box) return;
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const button = (text, cls, run) => { const b = el('button', 'term-btn ' + cls, text); b.type = 'button'; b.addEventListener('click', () => run(b)); return b; };
    const say = (text, bad) => window.atsServers.show(text, bad);
    const names = list => list.length < 2 ? list.join('') : list.slice(0, -1).join(', ') + ' and ' + list.at(-1);
    const ago = at => { const m = Math.round((Date.now() / 1000 - at) / 60); return m < 2 ? 'a minute ago' : m < 120 ? `${m} minutes ago` : m < 2880 ? `${Math.round(m / 60)} hours ago` : `${Math.round(m / 1440)} days ago`; };
    let timer = 0;

    async function call(method = 'GET', path = '', body) {
        const r = await fetch('/api/outside-check' + path, { method, credentials: 'same-origin', headers: Object.assign({ 'X-Requested-With': 'ats-monitor' }, body ? { 'Content-Type': 'application/json' } : {}), body: body ? JSON.stringify(body) : undefined });
        const data = await r.json().catch(() => ({}));
        if (!r.ok || !data.ok) throw Object.assign(new Error(data.error || `Request failed (HTTP ${r.status})`), { status: r.status });
        return data.data;
    }
    const doing = (b, run) => (async () => { b.disabled = true; try { await run(); } catch (error) { say(error.message, true); const p = box.querySelector('.outside-error'); if (p) { p.textContent = error.message; p.hidden = false; } } b.disabled = false; })();

    function choice(data, change) {
        const label = el('label', 'outside-after', 'Alert me after'), select = el('select', 'filter-input');
        for (const n of data.choices) select.add(new Option(`${n} minutes of silence`, n, false, n === (data.after || data.choices[0])));
        if (change) select.addEventListener('change', () => doing(select, async () => { draw(await call('PUT', '', { after: +select.value })); say('Saved.'); }));
        label.append(select);
        return { label, select };
    }
    function draw(data) {
        const head = el('div', 'fleet-head'), title = el('h3', '', 'Outside check'); title.id = 'outsideTitle';
        head.append(title, el('p', 'srv-hint', 'When the power or the internet goes at home, this Monitor cannot tell you. A small free program in your own Cloudflare account can: it alerts you when the Monitor and the servers go silent, and again when they are back.'));
        const parts = [head], error = el('p', 'fleet-note outside-error'); error.dataset.tone = 'bad'; error.hidden = true; error.setAttribute('role', 'alert');
        if (!data.on) {
            const missing = [!data.channels.length && 'Save an alert channel under Alerts, just above.', !data.cloudflare && 'Connect Cloudflare under Git, DNS & backups.'].filter(Boolean);
            const list = el('ol', 'outside-steps');
            for (const text of [...missing, `At Cloudflare, open My Profile, API Tokens, the token of this Monitor, Edit. Add the permissions ${data.need.join(' and ')}, and save. The token itself stays the same.`, 'Come back here and press Turn on. Then send a test.']) list.append(el('li', '', text));
            const { label, select } = choice(data);
            const on = button('Turn on', 'srv-primary', b => doing(b, async () => { b.textContent = 'Turning it on…'; try { draw(await call('POST', '', { after: +select.value })); say('The outside check is on. Cloudflare starts it within 15 minutes.'); } finally { b.textContent = 'Turn on'; } }));
            on.disabled = missing.length > 0;
            const row = el('div', 'st-actions'); row.append(label, on); parts.push(list, row, error);
        } else {
            const status = el('p', 'outside-state ' + data.state), bare = data.servers.filter(s => !s.sites.length).map(s => s.name);
            status.textContent = data.state === 'starting' ? 'Cloudflare is getting it ready. It starts within 15 minutes.' : data.state === 'problem' ? 'It does not work now.' : `It works. Cloudflare last looked ${ago(data.looked)}.`;
            parts.push(status);
            if (data.error) { error.textContent = data.error; error.hidden = false; }
            parts.push(error, el('p', 'fleet-note', `Alerts go to ${names(data.channels.map(c => ({ telegram: 'Telegram', webhook: 'your webhook' })[c] || c)) || 'no channel: save one under Alerts'}. To see whether a server is still there, it tries: ${data.servers.filter(s => s.sites.length).map(s => `${s.name} (${s.sites.join(', ')})`).join('; ') || 'nothing yet'}.`));
            if (bare.length) parts.push(el('p', 'fleet-note', `${names(bare)} ${bare.length > 1 ? 'have' : 'has'} no site that answers from outside, so a message says only that the Monitor is silent there.`));
            const test = button(data.testing ? 'Test is on its way' : 'Send a test', '', b => doing(b, async () => { draw(await call('POST', '/test')); say('Cloudflare sends it within a minute or two.'); }));
            test.disabled = data.testing;
            const off = button('Turn off', '', b => doing(b, async () => { const now = await call('DELETE'); draw(now); say(now.note || 'The outside check is off, and gone from your Cloudflare account.', !!now.note); }));
            const row = el('div', 'st-actions'); row.append(choice(data, true).label, test, off); parts.push(row);
        }
        box.hidden = false; box.replaceChildren(...parts);
    }
    async function load() {
        clearTimeout(timer);
        if (window.ATS_ME && !window.ATS_ME.admin) return;       // this card is for administrators
        const open = () => !document.getElementById('st-servers').hidden && document.visibilityState === 'visible';
        try { if (!box.contains(document.activeElement) || !box.childElementCount) { const data = await call(); if (!data) { box.hidden = true; return; } draw(data); } }
        catch (error) { if (error.status === 409 || error.status === 404 || error.status === 403) { box.hidden = true; return; } if (!box.childElementCount) { box.hidden = false; box.replaceChildren(el('p', 'fleet-note', error.message)); } }
        timer = setTimeout(function again() { if (open()) load(); else timer = setTimeout(again, 15000); }, 20000);
    }
    window.atsOutside = { load };
    document.addEventListener('ats-servers-refresh', load);
    document.addEventListener('click', event => { if (event.target.closest('[data-settings="servers"]')) load(); });
    if (window.atsServers) load(); else document.addEventListener('ats-servers-ready', load, { once: true });
})();
