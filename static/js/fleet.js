'use strict';
// Settings → Servers: one view of every server's health, version updates, and the per-server key rotation and webhook mapping
// tools. Also Settings → Alerts, and the registry backup in Settings → Backups. All text is set with textContent.
(() => {
    let api = null;
    const $ = id => document.getElementById(id);
    const el = (tag, className, text) => { const node = document.createElement(tag); if (className) node.className = className; if (text !== undefined) node.textContent = text; return node; };
    const btn = (text, className, handler) => { const node = el('button', 'term-btn ' + (className || ''), text); node.type = 'button'; node.addEventListener('click', handler); return node; };
    const clock = window.atsWhen.full;
    const ago = window.atsWhen.ago;
    const bytes = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
    const uptime = s => s == null ? '—' : s < 3600 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
    const heading = (id, title, hint) => { const wrap = el('div', 'fleet-head'); const h = el('h3', '', title); h.id = id; wrap.append(h); if (hint) wrap.append(el('p', 'srv-hint', hint)); return wrap; };
    const say = (text, bad) => api.show(text, bad);

    // ── overview ─────────────────────────────────────────────────────────────
    const STATUS = {up: ['Online', 'ok'], down: ['Unreachable', 'bad'], disabled: ['Disconnected', 'warn'], unknown: ['Waiting for first check', 'muted']};
    const meter = (label, value) => {
        const cell = el('div', 'fleet-meter');
        if (value == null) { cell.append(el('span', 'srv-muted', '—')); return cell; }
        const tone = value >= 90 ? 'bad' : value >= 75 ? 'warn' : 'ok';
        const bar = el('span', 'fleet-bar'); bar.dataset.tone = tone;
        bar.setAttribute('role', 'meter'); bar.setAttribute('aria-label', label); bar.setAttribute('aria-valuemin', '0'); bar.setAttribute('aria-valuemax', '100'); bar.setAttribute('aria-valuenow', String(Math.round(value)));
        const fill = el('i'); fill.style.width = Math.min(100, Math.max(2, value)) + '%'; bar.append(fill);
        cell.append(bar, el('b', '', (Math.round(value * 10) / 10) + '%')      /* one decimal, as on Overview */);
        return cell;
    };
    let fleet = null, live = null, timer = null;
    const working = new Map();                // servers that are being updated from this page, and what the row says meanwhile
    const opened = new Set();                 // servers whose "What … brings" is open, kept while the table is drawn again
    const partName = b => b.part === 'ats' ? 'ATS' : 'Monitor companion';
    const row = (server, live) => {
        const status = live?.status || server.status;
        const metrics = live?.metrics || server.metrics;
        const tr = el('tr'); tr.dataset.id = server.id;
        const name = el('td'); name.dataset.label = 'Server';
        name.append(el('b', '', server.name));
        const state = el('td'); state.dataset.label = 'Status';
        const [text, tone] = STATUS[status] || STATUS.unknown;
        const badge = el('span', 'srv-badge', text); badge.dataset.tone = tone; state.append(badge);
        const err = live?.error || server.error;
        if (status === 'down' && err) { const why = el('div', 'fleet-why', err); why.title = err; state.append(why); }
        const flags = el('div', 'fleet-flags');
        if (metrics?.failed?.length) {
            // Every program of the machine that systemd reports as failed, so it says which: Services counts only what ATS runs.
            const [one, ...rest] = metrics.failed, f = el('span', 'srv-badge', `Failed: ${one.replace(/\.service$/, '')}${rest.length ? ` and ${rest.length} more` : ''}`);
            f.dataset.tone = 'warn'; f.title = `Failed on the server itself: ${metrics.failed.join(', ')}. Services counts only the services that ATS runs.`; flags.append(f);
        }
        if (metrics?.missing?.length) { const f = el('span', 'srv-badge', `${metrics.missing.length} disk${metrics.missing.length === 1 ? '' : 's'} not mounted`); f.dataset.tone = 'bad'; f.title = metrics.missing.join(', '); flags.append(f); }
        if (metrics?.disk_health?.length) { const f = el('span', 'srv-badge', `${metrics.disk_health.length} disk health problem${metrics.disk_health.length === 1 ? '' : 's'}`); f.dataset.tone = 'bad'; f.title = metrics.disk_health.join('\n'); flags.append(f); }
        if (metrics?.alerts?.length) { const f = el('span', 'srv-badge', `${metrics.alerts.length} problem${metrics.alerts.length === 1 ? '' : 's'}`); f.dataset.tone = 'bad'; f.title = metrics.alerts.map(a => `${a.kind}: ${a.name} — ${a.message}`).join('\n'); flags.append(f); }
        if (flags.childElementCount) state.append(flags);
        const cells = [['CPU', metrics?.cpu], ['Memory', metrics?.memory], ['Disk', metrics?.disk]].map(([label, value]) => {
            const td = el('td'); td.dataset.label = label; td.append(meter(label + ' use of ' + server.name, value)); return td;
        });
        if (typeof metrics?.cpu_temp === 'number') cells[0].append(el('small', 'srv-muted', ` ${Math.round(metrics.cpu_temp)} °C`));
        const up = el('td', '', uptime(metrics?.uptime)); up.dataset.label = 'Uptime';
        const version = el('td'); version.dataset.label = 'Version';
        if (metrics?.ats) version.append(el('code', 'srv-mono', metrics.ats));
        else version.append(el('span', 'srv-muted', metrics?.legacy ? 'older ATS' : metrics ? 'unknown' : '—'));
        if (working.has(server.id)) { const now = el('span', 'srv-badge', working.get(server.id)); now.dataset.tone = 'muted'; version.append(' ', now); }
        else if (server.outdated) {
            // An unknown version or an old Monitor companion needs the update as much as a different ATS commit does.
            const next = metrics?.update_waiting?.ats, named = /^v\d/.test(next || '');       // a published version has a name worth reading; a commit has none
            const flag = el('span', 'srv-badge', named ? `${next} is out` : 'Update available'); flag.dataset.tone = 'warn'; flag.title = (server.outdated_reasons || []).join('\n'); version.append(' ', flag);
            if (server.outdated_reasons?.length && !(named && server.outdated_reasons.length === 1)) version.append(el('small', 'srv-muted fleet-why-update', (server.outdated_reasons || []).join(' · ')));
            if (server.updatable) version.append(' ', btn('Update', 'srv-mini srv-primary', () => update(server)));
        } else if (server.local && server.updatable) {
            // This server: ATS pulled by hand but never restarted still runs its old code. Update pulls and restarts.
            if (server.restart_needed) {
                const flag = el('span', 'srv-badge', 'Restart needed'); flag.dataset.tone = 'warn';
                flag.title = 'ATS on this server has newer code on disk than the copy that is running.'; version.append(' ', flag);
            }
            // Current: offer a check, not an "Update" that reads as if one were waiting.
            version.append(' ', btn(server.restart_needed ? 'Update' : 'Check for update', 'srv-mini' + (server.restart_needed ? ' srv-primary' : ''), () => update(server)));
        } else if (!server.local && metrics?.ats && !metrics?.update_blocked?.length) {
            if (server.version_known !== false) version.append(' ', el('span', 'srv-muted', '✔ current'));
            if (server.updatable) version.append(' ', btn('Check for update', 'srv-mini', () => update(server)));      // that server looks once an hour; this looks now
        }
        // That server's own background check (ATS) found it cannot fetch a part of its code: say so before anyone presses Update.
        // The row only flags it; which part and the fix are listed under the table, where a sentence has room.
        const blocked = metrics?.update_blocked || [];
        if (blocked.length) {
            const flag = el('span', 'srv-badge', 'Update blocked'); flag.dataset.tone = 'bad';
            flag.title = blocked.map(b => `${partName(b)}: ${b.error}`).join('\n');
            version.append(' ', flag);
        }
        tr.append(name, state, ...cells, up, version);
        return tr;
    };
    // Under a server, over the whole width: what the waiting version brings, one that was taken back by itself, and the way back.
    const below = (server, live) => {
        const metrics = live?.metrics || server.metrics, kept = metrics?.versions?.ats, next = metrics?.update_waiting?.ats, parts = [];
        if (kept?.undone) parts.push(el('p', 'fleet-undone', `${kept.undone} did not stay up here, so ${metrics.ats} was put back by itself. Your sites kept running.`));
        const news = server.outdated && next && window.atsVersions?.whatsNew('ats', metrics.ats, next);
        if (news) { news.open = opened.has(server.id); news.addEventListener('toggle', () => opened[news.open ? 'add' : 'delete'](server.id)); parts.push(news); }
        // After going back, the version before is the newer one: Update brings that.
        if (kept?.previous && server.updatable && !(next && window.atsVersions?.newer(kept.previous, metrics.ats))) parts.push(btn(`Go back to ${kept.previous}`, 'srv-mini fleet-back', () => update(server, kept.previous)));
        if (!parts.length) return [];
        const tr = el('tr', 'fleet-below'), td = el('td'); td.colSpan = 7; td.append(...parts); tr.append(td);
        return [tr];
    };
    const renderOverview = () => {
        const box = $('fleetOverview');
        box.replaceChildren();
        const head = heading('fleetTitle', 'Fleet overview', 'CPU, memory and the fullest disk on every server, checked every minute.');
        const refresh = btn('Check now', 'srv-mini', refreshNow); refresh.id = 'fleetRefresh';
        head.append(refresh);
        box.append(head);
        if (!fleet) { box.append(el('p', 'srv-muted', 'Loading…')); return; }
        const note = el('p', 'fleet-note');
        if (live) note.textContent = 'Live check ' + ago(live.at) + '. Saved history continues in the background.';
        else if (fleet.watcher.stale) { note.textContent = 'The background check has not reported lately, so these figures may be old. ' + (fleet.servers.some(s => s.local) ? 'Is the ATS daemon running on this server?' : 'Is the Monitor\'s "control" container running? Look with: docker compose ps.') + ' "Check now" asks every server right away.'; note.dataset.tone = 'warn'; }
        else note.textContent = 'Last background check ' + ago(fleet.watcher.last_run) + '.';
        box.append(note);
        const table = el('table', 'fleet-table');
        const thead = el('thead'); const hr = el('tr');
        for (const label of ['Server', 'Status', 'CPU', 'Memory', 'Disk', 'Uptime', 'ATS version']) hr.append(el('th', '', label));
        thead.append(hr); const tbody = el('tbody');
        for (const server of fleet.servers) tbody.append(row(server, live?.servers?.[server.id]), ...below(server, live?.servers?.[server.id]));
        table.append(thead, tbody);
        const scroller = el('div', 'fleet-scroll'); scroller.append(table); box.append(scroller);
        const outdated = fleet.servers.filter(s => s.outdated).length;
        if (outdated) box.append(el('p', 'fleet-note', `${outdated} server${outdated === 1 ? ' has' : 's have'} an update waiting${fleet.current.short ? ` (here: ATS ${fleet.current.short}, Monitor ${fleet.current.companion || 'unknown'})` : ''}.`));
        const blocked = fleet.servers.filter(s => s.metrics?.update_blocked?.length);
        if (blocked.length) {
            const n = el('p', 'fleet-note', `Update would fail on ${blocked.length === 1 ? '1 server' : blocked.length + ' servers'}: it cannot fetch part of its own code. "server doctor" there runs the same check.`); n.dataset.tone = 'warn';
            const list = el('ul', 'fleet-blocked');
            for (const s of blocked) for (const b of s.metrics.update_blocked) {
                const li = el('li'); li.append(el('strong', '', s.name), ` · ${partName(b)}: ${b.fix || b.error}`); list.append(li);
            }
            box.append(n, list);
        }
        if (fleet.events.length) {
            const events = el('details', 'srv-section'); events.append(el('summary', '', `Recent events (${fleet.events.length})`));
            const ul = el('ul', 'fleet-events');
            for (const event of fleet.events.slice(0, 12)) { const li = el('li'); li.dataset.kind = event.kind; li.append(el('time', '', clock(event.at)), el('span', '', event.message)); if (event.muted) li.append(el('small', 'srv-muted', ' muted: not sent')); ul.append(li); }
            events.append(ul); box.append(events);
        }
    };
    async function loadFleet() {
        try { fleet = await api.json('/api/fleet'); } catch (error) { fleet = null; $('fleetOverview').replaceChildren(heading('fleetTitle', 'Fleet overview'), el('p', 'fleet-note', error.message)); return; }
        if (live && fleet.watcher.last_run > live.at) live = null;               // the background check has looked since
        renderOverview();
    }
    async function refreshNow() {
        const button = $('fleetRefresh'); button.disabled = true; say('Asking every server…');
        try {
            const result = await api.change('/api/fleet/refresh', {});
            live = {servers: result.servers, at: Date.now() / 1000};
            await loadFleet();
            say('');
        } catch (error) { say(error.message, true); }
        finally { const again = $('fleetRefresh'); if (again) again.disabled = false; }
    }
    // After ATS and this Monitor restart, wait until the Monitor answers again, then reload so the page runs the new code.
    async function reconnect(name) {
        say(`${name}: ATS and this Monitor are restarting. This page reconnects by itself…`);
        const until = Date.now() + 120000;
        await new Promise(r => setTimeout(r, 5000));
        while (Date.now() < until) {
            try { const r = await fetch('/api/auth/status', {cache: 'no-store', credentials: 'same-origin'}); if (r.ok || r.status === 401) { location.reload(); return; } } catch (_) { /* still restarting */ }
            await new Promise(r => setTimeout(r, 2000));
        }
        say(`The Monitor has not answered for two minutes. On the server, run: sudo systemctl status ats monitor`, true);
    }
    // The update is a job of that server (docs/jobs.md): it goes on when the connection breaks, and waits for a server that is away.
    async function followUpdate(server, job) {
        for (;;) {
            if (job.status === 'waiting' || job.connected === false) say(`${server.name}: ${job.note || 'not connected. The update goes on there.'}`);
            await new Promise(r => setTimeout(r, 3000));
            const now = await api.json(`/api/manage/jobs/${job.job_id || job.id}`, {headers: {'X-ATS-Target': server.id}}).then(x => x.data, () => null);
            if (!now) continue;                                     // the Monitor itself is away for a moment
            job = {...now, job_id: job.job_id || job.id};
            if (job.status === 'done') return (job.result && job.result.data) || {};
            if (['failed', 'cancelled', 'expired'].includes(job.status)) throw Error((job.result && job.result.error) || 'The update did not finish');
        }
    }
    async function update(server, back) {
        const next = (live?.servers?.[server.id]?.metrics || server.metrics)?.update_waiting?.ats;
        const what = /^v\d/.test(next || '') ? next : 'the newest ATS';
        const question = back
            ? `Go back to ATS ${back} on ${server.name}? ATS restarts there (a few seconds). Your sites keep running. You can update again at any time.`
            : server.local
            ? `Update ATS and this Monitor on ${server.name}? It gets ${what} and the newest Monitor, checks they start, then restarts both (about 10 seconds; the page reconnects by itself). Nothing changes if the check fails.`
            : `Update ATS on ${server.name}? It gets ${what}, checks it, then restarts ATS there (a few seconds). Your sites keep running. If it does not stay up, the version before is put back by itself.`;
        if (!confirm(question)) return;
        working.set(server.id, back ? 'Going back…' : 'Updating…'); renderOverview();
        say(back ? `Going back on ${server.name}…` : `Updating ${server.name}…`);
        try {
            const reply = await api.change(`/api/servers/${server.id}/update`, back ? {back: true} : {targets: 'both'});
            const done = reply.pending ? await followUpdate(server, reply.result) : reply.result;
            if (!done) return;
            if (done.local) {
                const ats = done.ats || {};
                const own = done.monitor || {};
                if (own.error) alert(`This Monitor was not updated: ${own.error}`);
                if (done.restart) { say(`${server.name}: ATS ${ats.changed ? `${ats.before} → ${ats.after}` : 'already current'}${own.changed ? `, this Monitor ${own.before} → ${own.after}` : ''}.`); return reconnect(server.name); }
                say(`${server.name}: ATS${done.monitor && !own.error ? ' and this Monitor are' : ' is'} already current and running the latest code.`); return;
            }
            const parts = ['ats', 'companion'].filter(k => done[k]).map(k => done[k].changed ? `${k}: ${done[k].before} → ${done[k].after}` : `${k}: already current`);
            say(`${server.name} updated (${parts.join('; ')})${done.restart ? '. ATS is restarting there.' : '.'}`);
        } catch (error) { say(error.message, true); }
        finally { working.delete(server.id); live = null; loadFleet(); }               // the Monitor knows what the update did before the next check of that server
    }
    document.addEventListener('ats-versions', () => { if (fleet) renderOverview(); });       // the notes of a version may come after the table
    const poll = () => {
        clearTimeout(timer);
        const panel = $('st-servers');
        const open = $('tab-settings').classList.contains('active');
        if (open && panel && !panel.hidden && document.visibilityState === 'visible') {
            loadFleet();
        }
        if (open && !$('st-alerts').hidden && document.visibilityState === 'visible' && $('fleetMutes')) renderMutes($('fleetAlerts'));       // muted from the Overview, maybe on another device
        timer = setTimeout(poll, 30000);
    };
    // Opening Settings → Alerts shows what is muted now, not what was muted when the page loaded.
    document.addEventListener('click', event => { if (event.target.closest('[data-settings="alerts"]') && $('fleetMutes')) renderMutes($('fleetAlerts')); });

    // ── alerts ───────────────────────────────────────────────────────────────
    async function renderAlerts() {
        const box = $('fleetAlerts'), title = heading('alertsTitle', 'Where alerts go', 'Get a message when a server goes down, comes back, or its disk or memory runs out. Tokens stay on this Monitor and are never shown again.');
        if (!box.childElementCount) box.append(title);
        let data;
        // Emptied only once the answer is here: two of these at once each added a whole form, and every button was there twice.
        try { data = await api.json('/api/alerts'); } catch (error) { box.replaceChildren(title, el('p', 'fleet-note', error.message)); return; }
        const pages = await api.json('/api/error-alerts').then(r => r.data, () => null);          // only a Monitor in control mode reads Cloudflare's counts
        if (box.querySelector('.alert-form[data-edited]')) return;          // somebody is filling it in: what they typed stays
        box.replaceChildren(title);
        const config = data.config;
        const form = el('form', 'alert-form'); form.autocomplete = 'off';
        form.addEventListener('input', () => { form.dataset.edited = '1'; });
        const field = (label, name, value, type = 'text', extra = {}) => {
            const wrap = el('label', '', label); const input = el('input'); input.name = name; input.type = type; input.value = value || ''; input.autocomplete = 'off'; input.spellcheck = false;
            if (type === 'secret') atsSecret(input);
            Object.assign(input, extra); wrap.append(input); return wrap;
        };
        const channel = (key, title, fields) => {
            const set = el('fieldset', 'alert-channel'); const legend = el('legend');
            const on = el('input'); on.type = 'checkbox'; on.name = key + '.enabled'; on.checked = !!config.enabled[key];
            const toggle = el('label', 'alert-check'); toggle.append(on, el('span', '', title));
            legend.append(toggle); set.append(legend, ...fields);
            const test = btn('Send test', 'srv-mini', async () => {
                test.disabled = true; say('Sending a test alert…');
                try {
                    const saved = await save(); if (!saved) return;
                    const result = await api.change('/api/alerts/test', {channel: key});
                    const outcome = result.outcome[key];
                    say(outcome?.ok ? `Test alert sent through ${title}. Check your phone.` : `${title} failed: ${outcome?.error || 'no answer'}.`, !outcome?.ok);
                } catch (error) { say(error.message, true); } finally { test.disabled = false; }
            });
            set.append(test); return set;
        };
        const phone = el('fieldset', 'alert-channel alert-phone'); phone.append(el('legend', '', 'The Monitor app on your phone'));
        const phones = data.phones || [];
        if (phones.length) {
            const list = el('ul', 'alert-phones');
            for (const p of phones) {
                const late = !p.asked || Date.now() / 1000 - p.asked > (p.mode === 'now' ? 1200 : 7200), li = el('li');
                li.append(el('b', '', p.name.replace('Android app · ', '')), el('span', '', `${p.mode === 'now' ? 'right away' : 'every 15 minutes'} · ${p.asked ? 'asked ' + ago(p.asked) : 'has not asked yet'}`));
                if (late && p.asked) li.dataset.tone = 'warn';
                list.append(li);
            }
            phone.append(list);
        }
        phone.append(el('p', 'fleet-note', phones.length ? 'These phones ask this Monitor for news themselves. No other service is involved.' : 'In the app, open More, App settings and choose when this phone gets alerts. No other service or account is needed.'));
        const tryPhone = btn('Send test', 'srv-mini', async () => {
            tryPhone.disabled = true;
            try { await api.change('/api/alerts/test', {channel: 'phone'}); say(phones.some(p => p.mode !== 'now') ? 'Test alert is out. Phones that look every 15 minutes show it then.' : 'Test alert is out. It shows on your phone in a few seconds.'); }
            catch (error) { say(error.message, true); } finally { tryPhone.disabled = false; }
        });
        if (phones.length) phone.append(tryPhone);
        const channels = el('div', 'alert-channels');
        channels.append(phone,
            channel('ntfy', 'ntfy', [field('Topic address (https://ntfy.sh/your-topic)', 'ntfy.url', config.ntfy.url, 'url'), field('Access token (optional)', 'ntfy.token', config.ntfy.token, 'secret')]),
            channel('telegram', 'Telegram', [field('Bot token', 'telegram.token', config.telegram.token, 'secret'), field('Chat ID', 'telegram.chat_id', config.telegram.chat_id)]),
            channel('webhook', 'Webhook', [field('HTTPS address (receives JSON: title, message, level)', 'webhook.url', config.webhook.url, 'secret')]));
        form.append(channels);
        const rules = el('div', 'alert-rules');
        const limits = el('fieldset', 'alert-channel alert-limits'); limits.append(el('legend', '', 'When to alert'));
        limits.append(field('Down after this many failed checks (1 per minute)', 'thresholds.failures', config.thresholds.failures, 'number', {min: 1, max: 20}),
            field('Disk full at (%)', 'thresholds.disk', config.thresholds.disk, 'number', {min: 50, max: 99}),
            field('Memory full at (%)', 'thresholds.memory', config.thresholds.memory, 'number', {min: 50, max: 99}));
        if ('cpu_temp' in config.thresholds) limits.append(field('CPU hot at (°C)', 'thresholds.cpu_temp', config.thresholds.cpu_temp, 'number', {min: 50, max: 105}));
        rules.append(limits);
        const watch = el('fieldset', 'alert-channel alert-watch'); watch.append(el('legend', '', 'What to tell me about'));
        for (const [kind, label] of [['deployment', 'A deployment failed'], ['service', 'A service is down'], ['health', 'A health check keeps failing'], ['backup', 'A scheduled backup failed']]) {
            const wrap = el('label', 'alert-check'); const box = el('input'); box.type = 'checkbox'; box.dataset.kind = kind; box.checked = config.watch.kinds.includes(kind); wrap.append(box, el('span', '', label)); watch.append(wrap);
        }
        const units = el('label', 'alert-check'); const unitBox = el('input'); unitBox.type = 'checkbox'; unitBox.name = 'watch.failed_units'; unitBox.checked = config.watch.failed_units; units.append(unitBox, el('span', '', 'A systemd service has failed')); watch.append(units);
        if ('mounts' in config.watch) {     // an ATS that predates the disk check does not offer it
            const disks = el('label', 'alert-check'); const diskBox = el('input'); diskBox.type = 'checkbox'; diskBox.name = 'watch.mounts'; diskBox.checked = config.watch.mounts; disks.append(diskBox, el('span', '', 'A disk listed in /etc/fstab is not mounted')); watch.append(disks);
        }
        if ('smart' in config.watch) {      // an ATS that predates the SMART check does not offer it
            const smart = el('label', 'alert-check'); const smartBox = el('input'); smartBox.type = 'checkbox'; smartBox.name = 'watch.smart'; smartBox.checked = config.watch.smart; smart.append(smartBox, el('span', '', 'A disk reports SMART problems (bad sectors, failing, too hot)')); watch.append(smart);
        }
        if ('linux' in config.watch) {
            const linux = el('label', 'alert-check'); const linuxBox = el('input'); linuxBox.type = 'checkbox'; linuxBox.name = 'watch.linux'; linuxBox.checked = config.watch.linux; linux.append(linuxBox, el('span', '', 'Linux security updates have waited for three days')); watch.append(linux);
        }
        let pagesBox = null, pagesLevel = null;
        if (pages) {
            const wrap = el('label', 'alert-check'); pagesBox = el('input'); pagesBox.type = 'checkbox'; pagesBox.checked = pages.on; wrap.append(pagesBox, el('span', '', 'A site is up but its pages fail'));
            const level = el('label', '', 'Pages fail when'); pagesLevel = el('select');
            for (const [value, text] of [['few', '1 in 20 requests fails (strict)'], ['some', '1 in 5 requests fails'], ['many', 'half of the requests fail']]) { const o = el('option', '', text); o.value = value; pagesLevel.append(o); }
            pagesLevel.value = pages.level; pagesLevel.disabled = !pages.on; pagesBox.addEventListener('change', () => { pagesLevel.disabled = !pagesBox.checked; });
            level.append(pagesLevel); watch.append(wrap, level);
            if (!pages.connected) watch.append(el('p', 'fleet-note', 'This needs Cloudflare connected in Settings, Git & DNS, with the permission Zone > Analytics > Read.'));
            else if (pages.errors.length) { const note = el('p', 'fleet-note', 'Cloudflare did not give the numbers: ' + pages.errors[0]); note.dataset.tone = 'warn'; watch.append(note); }
        }
        watch.append(field('Ignore these units (names separated by spaces)', 'watch.ignore_units', config.watch.ignore_units.join(' ')));
        rules.append(watch); form.append(rules);
        const read = () => {
            const value = {ntfy: {}, telegram: {}, webhook: {}, enabled: {}, thresholds: {}, watch: {kinds: []}};
            for (const input of form.elements) {
                if (input.dataset.kind) { if (input.checked) value.watch.kinds.push(input.dataset.kind); continue; }
                if (!input.name) continue;
                if (input.name === 'watch.failed_units') { value.watch.failed_units = input.checked; continue; }
                if (input.name === 'watch.mounts') { value.watch.mounts = input.checked; continue; }
                if (input.name === 'watch.smart') { value.watch.smart = input.checked; continue; }
                if (input.name === 'watch.linux') { value.watch.linux = input.checked; continue; }
                if (input.name === 'watch.ignore_units') { value.watch.ignore_units = input.value; continue; }
                const [group, key] = input.name.split('.');
                if (key === 'enabled') value.enabled[group] = input.checked;
                else if (group === 'thresholds') value.thresholds[key] = Number(input.value);
                else value[group][key] = input.value;
            }
            return value;
        };
        async function save() {
            try {
                await api.change('/api/alerts', read(), 'PUT');
                if (pagesBox) await api.json('/api/error-alerts', {method: 'PUT', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'ats-monitor'}, body: JSON.stringify({on: pagesBox.checked, level: pagesLevel.value})});
                delete form.dataset.edited; return true;
            } catch (error) { say(error.message, true); return false; }
        }
        const submit = el('button', 'term-btn srv-primary', 'Save alert settings'); submit.type = 'submit';
        form.append(submit);
        form.addEventListener('submit', async event => { event.preventDefault(); submit.disabled = true; if (await save()) say('Alert settings saved.'); submit.disabled = false; });
        box.append(form);
        renderMutes(box);
        const last = data.last;
        if (last) {
            const bad = Object.entries(last.outcome).filter(([, v]) => !v.ok);
            box.append(el('p', 'fleet-note', `Last alert sent ${ago(last.at)}: ` + Object.entries(last.outcome).map(([k, v]) => `${k} ${v.ok ? '✔' : '✖ ' + v.error}`).join(', ')));
            if (bad.length) box.lastChild.dataset.tone = 'warn';
        }
    }

    // Issues muted from the Overview's ⋯ menu, on any device. While muted, the Overview leaves them out and no alert is sent.
    let mutesTurn = 0;
    async function renderMutes(box) {
        const mine = ++mutesTurn;
        let mutes;
        try { mutes = (await api.json('/api/mutes')).mutes || []; } catch { return; }      // an older ATS has no muted issues
        const section = el('fieldset', 'alert-channel fleet-mutes'); section.id = 'fleetMutes';
        section.append(el('legend', '', `Muted issues (${mutes.length})`));
        if (!mutes.length) {
            section.append(el('p', 'srv-muted', 'Nothing is muted. Use ⋯ beside a warning or error on the Overview to mute it for an hour, a day, or until it is fixed.'));
        } else {
            section.append(el('p', 'srv-muted', 'Muted on every device, and no alert is sent for them. One muted as a warning shows again, with its alert, if it becomes an error.'));
            let servers = fleet?.servers;
            if (!servers) { try { servers = (await api.json('/api/servers')).servers; } catch { servers = []; } }
            const names = Object.fromEntries((servers || []).map(server => [server.id, server.name]));
            const list = el('ul', 'fleet-mute-list');
            for (const mute of mutes) {
                const li = el('li');
                const what = el('span', 'fleet-mute-what');
                what.append(el('b', '', mute.label || mute.key), el('small', 'srv-muted', `${names[mute.server_id] || 'Unknown server'} · ` + (mute.until === 'fixed' ? 'until fixed' : 'until ' + clock(mute.until)) + (mute.tone === 'warn' ? ' · warning level only' : '')));
                const undo = btn('Unmute', 'srv-mini', async () => {
                    undo.disabled = true;
                    try { await api.change('/api/mutes', {server_id: mute.server_id, key: mute.key}, 'DELETE'); say('Unmuted.'); renderMutes(box); }
                    catch (error) { undo.disabled = false; say(error.message, true); }
                });
                li.append(what, undo); list.append(li);
            }
            section.append(list);
        }
        if (mine !== mutesTurn) return;                       // a later look has answered already
        (box.querySelector('#fleetMutes') || box.appendChild(el('span'))).replaceWith(section);
    }

    // ── registry backup ──────────────────────────────────────────────────────
    async function renderBackup() {
        const box = $('fleetBackup'), title = heading('backupTitle', 'Registry backup', 'The registry holds every server\'s identity and key. Without a copy, losing it means pairing every server again. One is made every day and seven are kept.');
        if (!box.childElementCount) box.append(title);
        let data;
        try { data = await api.json('/api/registry-backup'); } catch (error) { box.replaceChildren(title, el('p', 'fleet-note', error.message)); return; }
        box.replaceChildren(title);
        const newest = data.status.newest, last = data.status.last;
        const line = el('p', 'fleet-note');
        if (last?.error) { line.textContent = 'The last automatic backup failed: ' + last.error; line.dataset.tone = 'bad'; }
        else if (newest) line.textContent = `Newest backup ${ago(newest.at)} · ${bytes(newest.size)} · ${newest.encrypted ? 'encrypted' : 'not encrypted'} · ${data.status.count} kept in ${data.directory}`;
        else { line.textContent = 'No backup yet. The first is made within an hour of starting; or back up now.'; line.dataset.tone = 'warn'; }
        box.append(line);
        const form = el('form', 'backup-form'); form.autocomplete = 'off';
        const pass = atsSecret(el('input')); pass.minLength = 8; pass.placeholder = 'Passphrase to encrypt (optional, 8+ characters)'; pass.setAttribute('aria-label', 'Passphrase to encrypt the backup (optional)');
        const go = el('button', 'term-btn srv-primary', 'Back up now'); go.type = 'submit';
        form.append(pass, go);
        form.addEventListener('submit', async event => {
            event.preventDefault(); go.disabled = true; say('Backing up the registry…');
            try { const made = await api.change('/api/registry-backup', pass.value ? {passphrase: pass.value} : {}); pass.value = ''; say(`Backed up (${bytes(made.size)}, ${made.encrypted ? 'encrypted' : 'not encrypted'}).`); await renderBackup(); }
            catch (error) { say(error.message, true); } finally { go.disabled = false; }
        });
        box.append(form);
        const offsite = el('div', 'fleet-offsite');
        offsite.append(el('h4', '', 'Copies on other servers'));
        if (!data.destinations.length) offsite.append(el('p', 'fleet-note', 'Add a server first: copies are sent to your servers so a lost disk here does not lose the backups.'));
        else {
            if (data.offsite.length) { const ul = el('ul', 'fleet-events'); for (const r of data.offsite) { const li = el('li'); li.dataset.kind = r.ok ? 'recovered' : 'down'; li.append(el('time', '', clock(r.at)), el('span', '', r.ok ? `${r.server}: copy stored (encrypted)` : `${r.server}: failed — ${r.error}`)); ul.append(li); } offsite.append(ul); }
            else { const none = el('p', 'fleet-note', 'No copy has left this server yet.'); none.dataset.tone = 'warn'; offsite.append(none); }
            offsite.append(el('p', 'srv-hint', data.passphrase_configured ? 'The daily backup is encrypted and sent to ' + data.destinations.join(', ') + ' automatically.' : 'Copies are always encrypted. Enter a passphrase to send one now; set ATS_REGISTRY_BACKUP_PASSPHRASE_FILE on this server to do it every day without typing it.'));
            const sendForm = el('form', 'backup-form'); sendForm.autocomplete = 'off';
            const key = atsSecret(el('input')); key.placeholder = data.passphrase_configured ? 'Passphrase (optional, the configured one is used)' : 'Passphrase to encrypt the copy (8+ characters)'; key.setAttribute('aria-label', 'Passphrase to encrypt the copy');
            const send = el('button', 'term-btn', 'Send a copy now'); send.type = 'submit';
            sendForm.append(key, send);
            sendForm.addEventListener('submit', async event => {
                event.preventDefault(); send.disabled = true; say('Sending an encrypted copy…');
                try { const r = await api.change('/api/registry-backup/offsite', key.value ? {passphrase: key.value} : {}); key.value = ''; say(r.ok ? 'Encrypted copy stored on ' + r.results.map(x => x.server).join(', ') + '.' : 'Not every copy was stored: ' + r.results.filter(x => !x.ok).map(x => `${x.server}: ${x.error}`).join('; '), !r.ok); await renderBackup(); }
                catch (error) { say(error.message, true); } finally { send.disabled = false; }
            });
            offsite.append(sendForm);
        }
        box.append(offsite);
        const local = !data.restore || !data.restore.includes('start.py') && !data.restore.includes('monitor_cli');
        box.append(el('p', 'srv-hint', 'Backups stay where this Monitor runs (mode 0600) and are never sent to the browser. An unencrypted backup contains private keys: keep it out of shared storage. ' + (local
            ? 'To restore, run this on this server and restart ATS (to bring a copy back from another server first: sudo python3 app.py server backup-fetch --output FILE):'
            : 'To restore, run this where the Monitor runs, then restart it (to bring a copy back from another server first, put backup-fetch --name SERVER --output FILE in place of restore):')));
        const cmd = el('div', 'srv-cmd'); const code = el('code', '', data.restore || 'sudo python3 app.py server restore --input FILE');
        cmd.append(code, btn('Copy', 'srv-mini', () => api.copy(code.textContent, 'Command'))); box.append(cmd);
    }

    // ── per-server tools, added to each card ───────────────────────────────────
    const section = (title, ...content) => { const details = el('details', 'srv-section'); details.append(el('summary', '', title), ...content); return details; };
    const secretBox = (info, close) => {
        const box = el('div', 'fleet-secret'); box.setAttribute('role', 'alert'); box.dataset.keep = '';
        box.append(el('b', '', 'Add this webhook to the repository now. The secret is shown only once.'));
        const rows = [['Payload URL', info.payload_url || '(set a webhook host first)'], ['Content type', info.content_type], ['Secret', info.secret], ['Events', info.events]];
        const dl = el('dl', 'fleet-secret-rows');
        for (const [label, value] of rows) {
            const wrap = el('div'); wrap.append(el('dt', '', label));
            const dd = el('dd'); dd.append(el('code', 'srv-mono', value));
            if (label === 'Payload URL' || label === 'Secret') dd.append(btn('Copy', 'srv-mini', () => api.copy(value, label)));
            wrap.append(dd); dl.append(wrap);
        }
        box.append(dl, btn('I have saved it', 'srv-primary', close));
        return box;
    };
    const stepsList = steps => {
        const ul = el('ul', 'srv-test');
        for (const step of steps) {
            const li = el('li', step.ok ? 'ok' : 'bad'); li.append(el('b', '', (step.ok ? '✔ ' : '✖ ') + step.name), el('span', 'srv-muted', step.ms ? ` ${step.ms} ms` : ''));
            if (step.detail) li.append(el('div', 'srv-detail', step.detail)); ul.append(li);
        }
        return ul;
    };
    const decorate = card => {
        if (card.dataset.fleet) return; card.dataset.fleet = '1';
        const id = card.dataset.id, name = card.dataset.name;
        const tools = card.querySelector('.srv-sections') || card;
        // Existing mappings get a Test and a Delete button.
        for (const li of card.querySelectorAll('.srv-maps li[data-repository]')) {
            const repository = li.dataset.repository; li.classList.add('srv-map');
            const result = el('div', 'srv-map-result'); result.hidden = true;
            const test = btn('Test', 'srv-mini', async () => {
                test.disabled = true; result.hidden = false; result.replaceChildren(el('span', 'srv-muted', 'Sending a signed test event…'));
                try { const r = await api.change(`/api/mappings/${repository}/test`, {}); result.replaceChildren(stepsList(r.steps)); }
                catch (error) { result.replaceChildren(el('span', 'bad', '✖ ' + error.message)); } finally { test.disabled = false; }
            });
            const del = btn('Delete', 'srv-mini srv-bad', async () => {
                if (!confirm(`Delete the webhook mapping for ${repository}? GitHub pushes to it will be rejected until you map it again.`)) return;
                try { await api.change(`/api/mappings/${repository}`, {}, 'DELETE'); await api.reload(); say(`Mapping for ${repository} deleted.`); }
                catch (error) { say(error.message, true); }
            });
            li.append(' ', test, ' ', del, result);
        }
        const isLocal = card.dataset.local === '1';
        if (!isLocal && card.dataset.paired !== '1') return;
        const secretSlot = el('div');
        const form = el('form', 'server-edit'); form.autocomplete = 'off';
        const input = (label, key, placeholder, pattern) => { const wrap = el('label', '', label); const i = el('input'); i.name = key; i.placeholder = placeholder; i.required = key !== 'branch'; i.autocomplete = 'off'; i.spellcheck = false; if (pattern) i.pattern = pattern; wrap.append(i); return wrap; };
        const submit = el('button', 'term-btn srv-primary', 'Create mapping'); submit.type = 'submit';
        form.append(input('Repository', 'repository', 'owner/name', '[A-Za-z0-9_.\\-]+/[A-Za-z0-9_.\\-]+'), input('Service on this server', 'service', 'service name', '[A-Za-z0-9_\\-]+'), input('Branch', 'branch', 'main (default)'), submit);
        form.addEventListener('submit', async event => {
            event.preventDefault(); submit.disabled = true;
            try {
                const info = await api.change(`/api/servers/${id}/mappings`, {repository: form.elements.repository.value, service: form.elements.service.value, branch: form.elements.branch.value || 'main'});
                form.reset(); secretSlot.replaceChildren(secretBox(info, async () => { secretSlot.replaceChildren(); await api.reload(); }));
                say('Mapping created. Copy the secret into GitHub before leaving this page.');
            } catch (error) { say(error.message, true); } finally { submit.disabled = false; }
        });
        tools.prepend(section('Add a webhook mapping', el('p', 'srv-hint', isLocal
            ? 'Connect a GitHub repository to a service on this server. A new secret is created and shown once; paste it into the repository\'s GitHub webhook. (To keep a service\'s existing secret instead, run "server map --from-service NAME" on this server.)'
            : 'For a repository the Monitor has no access to: make the secret here and add the webhook there by hand. For any other, use the service\'s Git and webhook tab, which adds it for you.'), form, secretSlot));
        if (!isLocal && card.dataset.connected === '1') {
            const rotate = btn('Rotate key now…', '', async () => {
                if (!confirm(`Rotate the key for ${name}? A new key is created on that server over the signed channel, checked, and then saved here. The old key keeps working for 10 minutes. Nothing needs to be copied.`)) return;
                rotate.disabled = true; say('Rotating…');
                try { const r = await api.change(`/api/servers/${id}/rotate`, {}); say(`Key rotated and verified. The old key works for ${Math.round(r.grace_seconds / 60)} more minutes.`); await api.reload(); }
                catch (error) { say(error.message, true); } finally { rotate.disabled = false; }
            });
            tools.prepend(section('Rotate key', el('p', 'srv-hint', 'Replace this server\'s key without pasting anything. Do this on a schedule, or when someone who had access leaves.'), rotate));
        }
    };
    const watchCards = () => {
        const list = $('serverList');
        const run = () => list.querySelectorAll('.srv-card').forEach(decorate);
        new MutationObserver(run).observe(list, {childList: true});
        run();
    };

    const start = () => {
        api = window.atsServers; if (!api) return;
        if (window.ATS_ME && !window.ATS_ME.admin) return;         // this section is for administrators
        renderOverview(); renderAlerts(); renderBackup(); watchCards();
        document.addEventListener('ats-servers-refresh', () => {
            live = null; loadFleet(); renderBackup();
            if (!$('fleetAlerts').contains(document.activeElement)) renderAlerts();          // not under someone's hands
        });
        poll();
    };
    if (window.atsServers) start(); else document.addEventListener('ats-servers-ready', start, {once: true});
})();
