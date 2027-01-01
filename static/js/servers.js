// One way to the sign-in page: several requests can see an expired session at the same moment, and a second
// navigation started while the first is under way aborts it. Only the first one navigates.
window.atsToLogin = window.atsToLogin || (() => { if (!window.atsLeaving) { window.atsLeaving = true; window.location.assign('/login'); } });
'use strict';
// One immutable target per page lifetime. Switching reloads the document, which
// destroys old views, promises, dialogs, sockets, polling and subscriptions.
(() => {
    const originalFetch = window.fetch.bind(window);
    const controller = new AbortController();
    const selectedKey = 'ats.activeServer';
    let switching = false;
    let control = false;               // a Monitor in control mode: changes are jobs with an id (docs/jobs.md)
    // The sticky "Target server" bar is taller on some screens; everything that sticks or scrolls below it follows its real height.
    const bar = document.querySelector('.server-control');
    if (bar && window.ResizeObserver) new ResizeObserver(() => document.documentElement.style.setProperty('--srv-bar-h', Math.ceil(bar.getBoundingClientRect().height) + 'px')).observe(bar);
    const selector = document.getElementById('activeServer');
    const status = document.getElementById('activeServerStatus');
    const setStatus = (text, state = 'pending') => {
        status.textContent = text;
        status.dataset.state = state;
    };
    const message = document.getElementById('serversMessage');
    const hostRoutes = path => ['/api/overview','/api/host','/api/logs','/api/database','/api/stats','/api/audit'].includes(path) || path.startsWith('/api/manage/') || path.startsWith('/api/docker/');
    // Said where it is seen: on the Servers page, or over the page for what moved to Alerts and Backups.
    const show = (text, bad=false) => {
        const line = document.getElementById('st-servers')?.hidden ? document.getElementById('stMessage') : message;
        line.textContent=text; line.classList.toggle('error',bad);
    };
    const json = async (path, options={}) => {
        const response = await originalFetch(path, {credentials:'same-origin',...options});
        if (response.status===401) {window.atsToLogin();throw Error('Sign in again');}
        const data=await response.json();
        if(!response.ok) throw Error(data.error||'Server unavailable');
        return data;
    };
    // A pairing file holds the Global's ID, name, address and passkey. Pasting it fills the form
    // and the textarea is emptied at once, so the key is never left sitting in the page.
    const parsePairing = text => {
        try {
            const value = JSON.parse(text);
            if (value && typeof value === 'object' && ['id','domain','secret'].every(key => typeof value[key] === 'string')) return value;
        } catch (error) { /* not a pairing file yet */ }
        return null;
    };
    const watchPaste = (area, apply) => area.addEventListener('input', () => {
        const value = parsePairing(area.value);
        if (!value) return;
        apply(value);
        area.value = '';
        show('Pairing details filled in. Review them, then submit.');
    });
    const el = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const clock = at => new Date(at).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
    const activeId = () => { try { return localStorage.getItem(selectedKey); } catch (error) { return null; } };
    const BADGES = {local:['Primary','ok'],checking:['Checking…','muted'],online:['Online','ok'],attention:['Needs attention','warn'],
        offline:['Unreachable','bad'],disconnected:['Disconnected','warn'],revoked:['Access revoked','bad'],pending:['Revocation unconfirmed','bad']};
    const results = new Map(), openMore = new Set();
    const stateOf = server => server.local ? 'local' : server.revocation_pending ? 'pending' : !server.paired ? 'revoked'
        : !server.connected ? 'disconnected' : (results.get(server.id)?.state || 'checking');
    const PROBLEMS = {
        pending: 'This server never confirmed the revocation, so its old key may still work. Update its ID and passkey with a fresh pairing file from that server.',
        revoked: 'Access was revoked and no key is saved. Pair this server again with a fresh pairing file.',
        disconnected: 'You disconnected this server. Nothing is sent to it until you reconnect.',
        attention: 'Reachable, but it cannot be managed yet. Update ATS on that server: it brings what is missing'
    };
    const JOINED_PROBLEMS = {
        pending: 'This server never confirmed that it dropped its key. Try Revoke access again while its ATS is running, or remove the server.',
        revoked: 'Access was revoked and no key is saved. Make a new join code for it below; its repositories are kept.'
    };
    const summarize = servers => {
        const remote = servers.filter(server => !server.local);
        const states = remote.map(stateOf);
        const online = states.filter(state => state === 'online').length + (servers.length - remote.length);
        const trouble = states.filter(state => !['online', 'checking'].includes(state)).length;
        const parts = [`${servers.length} ${servers.length === 1 ? 'server' : 'servers'}`];
        if (servers.length) parts.push(`${online} online`);
        if (trouble) parts.push(`${trouble} need${trouble === 1 ? 's' : ''} attention`);
        document.getElementById('serversSummary').textContent = parts.join(' · ');
        const glance = document.getElementById('glanceServers');
        if (glance) glance.textContent = servers.length ? `${online} of ${servers.length} online` : 'No servers yet';
    };
    const copy = async (text, label) => {
        try { await navigator.clipboard.writeText(text); show(`${label} copied.`); return true; }
        catch (error) { show(`Copy ${label.toLowerCase()} manually: ${text}`); return false; }
    };
    let monitorMode = false;                 // control mode: servers join with a code and connect out; there is no address or pairing file to type
    const focusPairing = prefill => {
        if (monitorMode) {
            const join = document.getElementById('joinForm');
            if (prefill) join.elements.joinName.value = prefill.name || '';
            join.elements.joinName.focus({preventScroll:true});
            join.scrollIntoView({behavior:'smooth', block:'center'});
            return;
        }
        const form = document.getElementById('pairServer');
        if (prefill) {
            document.getElementById('pairingFile').open = true;
            form.elements.serverName.value = prefill.name || '';
            form.elements.serverDomain.value = prefill.domain || '';
            form.elements.serverId.value = prefill.id || '';
        }
        const target = prefill ? document.getElementById('pairPaste') : document.querySelector('#pairCode input');
        target.focus({preventScroll:true});
        target.scrollIntoView({behavior:'smooth', block:'center'});
    };
    const fact = (label, ...content) => {
        const wrap = el('div'); wrap.append(el('dt', '', label)); const value = el('dd'); value.append(...content); wrap.append(value);
        return [wrap, value];
    };
    // Nearly every page shows what ATS on a server answers. While none has joined, say that once instead of an error on each page.
    function noServers() {
        document.body.classList.add('no-servers');
        const box=document.getElementById('noServers');if(!box)return;
        box.hidden=false;
        document.getElementById('noServersAdd').addEventListener('click',()=>{
            document.querySelector('.nav-link[data-tab="settings"]')?.click();
            document.querySelector('[data-settings="servers"]')?.click();
            document.getElementById('addServer')?.scrollIntoView({block:'start'});
        });
        watchForJoin();
    }
    // A server that joins shows up by itself: the page asks for the list while one is expected.
    let joining=null;
    function watchForJoin(until=Infinity) {
        clearInterval(joining);
        const before=new Set(known.map(server=>server.id));
        joining=setInterval(async()=>{
            if(Date.now()>until){clearInterval(joining);return;}
            if(document.hidden)return;
            let data;try{data=await json('/api/servers');}catch(error){return;}
            const fresh=data.servers.filter(server=>!before.has(server.id)&&server.connected);
            if(!fresh.length)return;
            clearInterval(joining);
            if(!window.atsTarget?.id){location.reload();return;}
            await load().catch(()=>{});document.getElementById('joinResult').hidden=true;
            show(`${fresh.map(server=>server.name).join(', ')} has joined.`);
        },5000);
    }
    const refresh=()=>{
        load(false).catch(error=>show(error.message,true));
        document.dispatchEvent(new Event('ats-servers-refresh'));};
    document.addEventListener('ats-servers-ready',()=>{window.atsServers.refresh=refresh;},{once:true});       // for the page's refresh button (settings.js)
    const button = (text, className, handler) => {
        const node = el('button', 'term-btn ' + (className || ''), text); node.type = 'button';
        node.addEventListener('click', handler); return node;
    };
    const render = data => {
        const list = document.getElementById('serverList');
        list.replaceChildren();
        monitorMode = data.mode === 'monitor';
        for (const server of data.servers) {
            const joined = monitorMode && (server.connection === 'outbound' || !server.domain);
            const card = el('article', 'srv-card st-device');
            Object.assign(card.dataset, {id: server.id, local: server.local ? '1' : '0', paired: server.paired ? '1' : '0', connected: server.connected ? '1' : '0', name: server.name});
            const head = el('header', 'srv-head');
            const dot = el('span', 'srv-dot'); dot.setAttribute('aria-hidden', 'true');
            const titles = el('div', 'srv-title');
            titles.append(el('h3', '', server.name), el('span', 'srv-role', server.local ? 'Runs this Monitor' : server.connection === 'outbound' ? 'Connects out' : server.connection === 'waiting' ? 'Waiting to connect' : 'Server'));
            const chip = el('span', 'srv-chip', 'Active'); chip.hidden = server.id !== (activeId() || data.primary_id);
            const badge = el('span', 'srv-badge'); badge.setAttribute('role', 'status');
            head.append(dot, titles, chip, badge);
            const problem = el('p', 'srv-problem'); problem.hidden = true;
            const facts = el('dl', 'srv-facts');
            // Same five fields in the same order on every card; a field that does not apply says so instead of vanishing.
            const reach = server.domain || (server.connection === 'outbound' ? 'Connected out to this Monitor' : !server.paired ? 'Waiting to join with a code' : 'Waiting for its ATS to connect');
            const addr = el('span', 'srv-mono srv-addr', server.local ? (data.webhook || 'not set') : reach);
            addr.title = server.local ? (data.webhook ? 'https://' + data.webhook : 'No webhook host is configured') : reach;
            const [addressRow] = fact(server.local ? 'Webhook receiver' : 'Address', addr);
            const idCode = el('code', 'srv-mono srv-id', server.id.slice(0, 8) + '…');
            idCode.title = server.id;
            const idCopy = button('Copy', 'srv-mini srv-copy', async () => {
                if (!await copy(server.id, 'Server ID')) return;
                idCopy.textContent = 'Copied';
                clearTimeout(idCopy._reset);
                idCopy._reset = setTimeout(() => { idCopy.textContent = 'Copy'; }, 1500);
            });
            idCopy.setAttribute('aria-label', 'Copy the full server ID');
            const [idRow, idValue] = fact('Server ID', idCode, idCopy);
            idValue.classList.add('srv-idrow');
            const [adapterRow, adapterValue] = fact('Management', server.local ? 'Runs here' : '—');
            const [lastRow, lastValue] = fact('Last check', server.local ? 'Not needed · this server' : '—');
            const mapped = server.mappings || [];
            const [mapRow, mapValue] = fact('Updated by pushes');
            if (mapped.length) {
                const ul = el('ul', 'srv-maps');
                ul.tabIndex = 0; ul.setAttribute('aria-label', 'Repositories that update ' + server.name);
                for (const item of mapped) {
                    const li = el('li'); li.dataset.repository = item.repository;
                    li.append(el('span', 'srv-mono srv-map-name', `${item.repository} → ${item.service} @ ${item.branch}`));
                    ul.append(li);
                }
                const details = el('details', 'srv-mappings');
                details.append(el('summary', '', `${mapped.length} ${mapped.length === 1 ? 'repository' : 'repositories'}`), ul);
                mapValue.append(details);
            } else mapValue.append(el('span', 'srv-muted', server.local ? 'None mapped. Use “Add a webhook mapping” below, or run: server map --from-service NAME' : 'No repository yet. A service\'s Git and webhook tab connects it.'));
            for (const row of [addressRow, idRow, mapRow]) row.classList.add('srv-span');
            facts.append(addressRow, idRow, adapterRow, lastRow, mapRow);
            const apply = (state, detail, ms) => {
                const [label, tone] = BADGES[state];
                badge.textContent = label; badge.dataset.tone = tone; card.dataset.state = state;
                const text = detail || (joined && JOINED_PROBLEMS[state]) || PROBLEMS[state] || '';
                problem.textContent = text; problem.hidden = !text; problem.dataset.tone = tone;
                if (state === 'online' || state === 'attention') adapterValue.textContent = state === 'online' ? 'Adapter ready' : 'Adapter missing';
                else if (state === 'offline') adapterValue.textContent = 'Unknown';
                if (ms !== undefined) lastValue.textContent = `${clock(Date.now())} · ${ms} ms`;
                summarize(data.servers);
            };
            const actions = el('div', 'srv-actions');
            const testBox = el('ul', 'srv-test'); testBox.hidden = true; testBox.setAttribute('role', 'status');
            const state = stateOf(server);
            if (server.local || (server.paired && server.connected)) {
                if (server.id === (activeId() || data.primary_id)) {
                    const current = button('Managing now', '', () => {}); current.disabled = true;
                    actions.append(current);
                } else {
                    actions.append(button('Manage this server', 'srv-primary', () => {
                        try { localStorage.setItem(selectedKey, server.id); } catch (error) { /* selection is a convenience */ }
                        location.reload();
                    }));
                }
            }
            if (server.local || (server.paired && server.connected)) {
                const test = button('Test connection', '', async () => {
                    test.disabled = true; testBox.hidden = false; testBox.replaceChildren(el('li', 'srv-muted', 'Testing…'));
                    try {
                        const result = await json(`/api/servers/${server.id}/test`);
                        testBox.replaceChildren(...result.steps.map(step => {
                            const li = el('li', step.ok ? 'ok' : 'bad');
                            li.append(el('b', '', (step.ok ? '✔ ' : '✖ ') + step.name), el('span', 'srv-muted', step.ms ? ` ${step.ms} ms` : ''));
                            if (step.detail) li.append(el('div', 'srv-detail', step.detail));
                            return li;
                        }));
                    } catch (error) { testBox.replaceChildren(el('li', 'bad', '✖ ' + error.message)); }
                    finally { test.disabled = false; }
                });
                actions.append(test);
            }
            if (!server.local && server.paired && !server.connected && !server.revocation_pending)
                actions.append(button('Reconnect', 'srv-primary', () => connectionAction(server, 'reconnect')));
            if (!server.local && (!server.paired || server.revocation_pending))
                actions.append(button(joined ? 'Join again' : 'Pair again', 'srv-primary', () => focusPairing(server)));
            const foot = el('div', 'srv-foot');
            card.append(head, problem, facts, foot);
            foot.append(testBox);
            const more = el('div', 'srv-sections');

            if (!server.local && server.paired) {
                const details = el('details', 'srv-section');
                details.append(el('summary', '', joined ? 'Rename' : 'Edit name and address'));
                const form = el('form', 'server-edit');
                const label = el('label', '', 'Server name');
                const name = el('input'); name.value = server.name; name.required = true; name.maxLength = 64; label.append(name);
                const endpoint = el('label', '', 'HTTPS API origin');
                const domain = el('input'); domain.value = server.domain || ''; domain.required = !joined; domain.type = 'url'; endpoint.append(domain);
                const save = el('button', 'term-btn srv-primary', joined ? 'Save' : 'Save and verify'); save.type = 'submit';
                form.append(label, ...(joined ? [] : [endpoint]), save); details.append(form); more.append(details);
                form.addEventListener('submit', async event => {
                    event.preventDefault(); save.disabled = true; show(joined ? 'Saving…' : 'Checking the address before saving…');
                    try {
                        await change(`/api/servers/${server.id}`, {name:name.value, domain:joined ? '' : domain.value}, 'PATCH');
                        await load(); show(joined ? 'Name saved.' : 'Server settings saved and verified.');
                        if (window.atsTarget?.id === server.id) location.reload();
                    } catch (error) { show(error.message, true); } finally { save.disabled = false; }
                });
            }
            if (!server.local && !joined) {
                const details = el('details', 'srv-section');
                details.append(el('summary', '', 'Update ID and passkey'));
                details.append(el('p', 'srv-hint', 'Paste the current pairing file from this server (files/pairing.json). The new credentials are verified before anything is saved. Connection state and webhook mappings are preserved.'));
                const form = el('form', 'server-edit cred-form'); form.autocomplete = 'off';
                const fields = {};
                const paste = el('label', 'paste', 'Pairing file contents (optional, fills the fields)');
                const area = el('textarea'); area.rows = 3; area.spellcheck = false; area.autocomplete = 'off'; paste.append(area); form.append(paste);
                for (const [key, text, value, type, pattern] of [
                    ['name', 'Server name', server.name, 'text', ''],
                    ['domain', 'HTTPS API origin', server.domain, 'url', ''],
                    ['id', 'Server ID', server.id, 'text', '[0-9a-f]{32}'],
                    ['secret', 'New private passkey', '', 'password', '[0-9a-f]{64}']]) {
                    const field = el('label', '', text);
                    const input = el('input'); input.type = type; input.value = value; input.required = true; input.autocomplete = 'off';
                    if (pattern) input.pattern = pattern;
                    if (key === 'name') input.maxLength = 64;
                    fields[key] = input; field.append(input); form.append(field);
                }
                watchPaste(area, value => {
                    if (typeof value.name === 'string' && value.name) fields.name.value = value.name;
                    fields.domain.value = value.domain; fields.id.value = value.id; fields.secret.value = value.secret;
                });
                const save = el('button', 'term-btn srv-primary', 'Verify and replace credentials'); save.type = 'submit'; form.append(save);
                form.addEventListener('submit', async event => {
                    event.preventDefault();
                    if (fields.id.value !== server.id && !confirm(`Replace the identity of ${server.name} and move its webhook mappings to the verified new ID? Old jobs will retain the old ID.`)) return;
                    save.disabled = true; show('Verifying new credentials…');
                    const body = Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value]));
                    fields.secret.value = '';
                    try {
                        await change(`/api/servers/${server.id}/credentials`, body);
                        if (window.atsTarget?.id === server.id) { try { localStorage.setItem(selectedKey, body.id); } catch (error) { /* convenience only */ } location.reload(); return; }
                        await load(); show('Credentials verified and updated. Connection state preserved.');
                    } catch (error) { show(error.message, true); } finally { body.secret = ''; fields.secret.value = ''; save.disabled = false; }
                });
                details.append(form); more.append(details);
            }
            if (!server.local) {
                const details = el('details', 'srv-section srv-danger');
                details.append(el('summary', '', 'Danger zone'));
                if (server.paired) details.append(el('p', 'srv-hint', 'Revoking invalidates this server\'s key on the server itself, then removes the saved copy here. ' + (joined ? 'It needs a new join code to come back.' : 'You will need a fresh pairing file to use it again.')));
                details.append(el('p', 'srv-hint', 'Removing forgets this server here: its key is revoked on it first, and its webhook mappings and muted issues are deleted. Services on it keep running.'));
                const row = el('div', 'srv-danger-actions');
                if (server.paired) row.append(button('Revoke access…', 'srv-bad', () => connectionAction(server, 'revoke')));
                row.append(button('Remove server…', 'srv-bad', () => openRemove(server)));
                details.append(row);
                more.append(details);
            }
            if (server.local) more.append(el('span', 'srv-muted srv-note', 'This server\'s name is set in the ATS command line (server configure).'));
            if (!server.local && server.paired && server.connected) more.append(button('Disconnect', 'srv-mini', () => connectionAction(server, 'disconnect')));
            // Two buttons per card for every day; what is needed now and then is behind one, the same on each card.
            const rest = el('details', 'srv-more');
            rest.append(el('summary', 'term-btn', 'More'), more);
            rest.open = openMore.has(server.id);
            rest.addEventListener('toggle', () => openMore[rest.open ? 'add' : 'delete'](server.id));
            foot.append(rest, actions);
            list.append(card);
            apply(state, '');
            if (!server.local && server.paired && server.connected) {
                const look = () => {
                const started = performance.now();
                return json(`/api/servers/${server.id}/health`).then(result => {
                    const ms = Math.round(performance.now() - started);
                    results.set(server.id, {state: result.management_ready === false ? 'attention' : 'online'});
                    apply(results.get(server.id).state, '', ms);
                }).catch(error => {
                    results.set(server.id, {state: 'offline'});
                    apply('offline', error.message && error.message !== 'Server unavailable' ? error.message : 'Cannot reach this server. Check its ATS service and connection.', Math.round(performance.now() - started));
                });
                };
                looks.push(look); look();
            }
        }
        if (!data.servers.some(item => !item.local)) {
            const empty = el('div', 'srv-empty');
            empty.append(el('h3', '', 'No servers yet'), el('p', '', 'Make a join code below and run the command on a server to manage it from this dashboard.'),
                button('Add your first server', 'srv-primary', () => focusPairing()));
            list.append(empty);
        }
        summarize(data.servers);
    };
    // Remove a Global: shows what goes with it, asks for its name typed exactly, and offers "Remove anyway" only after the
    // Global could not revoke its key (offline, tunnel down). Nothing is removed until the typed name matches.
    const removeDialog = document.getElementById('srvRemove');
    let removing = null;
    async function openRemove(server) {
        if (!removeDialog) return;
        removing = {server, force: false};
        const $ = id => document.getElementById(id);
        $('srvRemoveTitle').textContent = `Remove ${server.name}?`;
        $('srvRemoveBody').replaceChildren(el('p', '', 'Reading what this server has here…'));
        $('srvRemoveConfirm').hidden = true; $('srvRemoveForceRow').hidden = true; $('srvRemoveForce').checked = false;
        $('srvRemoveError').hidden = true; $('srvRemoveName').value = ''; $('srvRemoveExpect').textContent = server.name;
        $('srvRemoveGo').textContent = `Remove ${server.name}`; $('srvRemoveGo').disabled = true;
        removeDialog.showModal();
        let impact;
        try { impact = await json(`/api/servers/${server.id}/removal`); }
        catch (error) { if (removing?.server === server) { $('srvRemoveBody').replaceChildren(el('p', '', error.message)); } return; }
        if (removing?.server !== server) return;
        const list = el('ul');
        list.append(el('li', '', impact.paired ? `Its key is revoked on ${impact.name}, so this Monitor can no longer reach it.`
            : `It has no saved key here (access was already revoked), so nothing is sent to it.`));
        const routes = impact.routes || [];
        list.append(el('li', '', routes.length ? `${routes.length} webhook mapping${routes.length === 1 ? '' : 's'} deleted: ${routes.map(r => r.service + ' (' + r.repository + ')').join(', ')}. Pushes to ${routes.length === 1 ? 'that repository' : 'those repositories'} stop deploying.`
            : 'No webhook mappings point at it.'));
        if (impact.mutes) list.append(el('li', '', `${impact.mutes} muted issue${impact.mutes === 1 ? '' : 's'} deleted.`));
        $('srvRemoveBody').replaceChildren(el('p', '', `This removes ${impact.name} from this Monitor:`), list,
            el('p', '', `Services on ${impact.name} keep running. To manage it again, ${monitorMode ? 'make a join code for it' : 'pair it with a fresh pairing file'}.`));
        $('srvRemoveConfirm').hidden = false;
        if (!window.matchMedia('(pointer: coarse)').matches) $('srvRemoveName').focus();
    }
    if (removeDialog) {
        const $ = id => document.getElementById(id);
        const sync = () => { $('srvRemoveGo').disabled = !removing || $('srvRemoveName').value !== removing.server.name
            || (!$('srvRemoveForceRow').hidden && !$('srvRemoveForce').checked); };
        $('srvRemoveName').addEventListener('input', sync);
        $('srvRemoveForce').addEventListener('change', sync);
        $('srvRemoveCancel').addEventListener('click', () => removeDialog.close());
        removeDialog.addEventListener('click', event => { if (event.target === removeDialog) removeDialog.close(); });
        removeDialog.addEventListener('close', () => { removing = null; });
        $('srvRemoveForm').addEventListener('submit', async event => {
            event.preventDefault();
            if (!removing || $('srvRemoveName').value !== removing.server.name) return;
            const {server} = removing, go = $('srvRemoveGo'), err = $('srvRemoveError');
            const force = !$('srvRemoveForceRow').hidden && $('srvRemoveForce').checked;
            go.disabled = true; go.textContent = force ? 'Removing…' : `Revoking its key on ${server.name}…`; err.hidden = true;
            try {
                const settings = await json('/api/settings');
                const response = await originalFetch(`/api/servers/${server.id}/remove`, {method: 'POST', credentials: 'same-origin',
                    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': settings.csrf_token}, body: JSON.stringify({name: $('srvRemoveName').value, force})});
                if (response.status === 401) { window.atsToLogin(); return; }
                const data = await response.json().catch(() => ({}));
                if (!response.ok) {
                    err.textContent = data.error || `The server could not be removed (HTTP ${response.status}).`; err.hidden = false;
                    if (data.force_offered) $('srvRemoveForceRow').hidden = false;
                    return;
                }
                removeDialog.close();
                const note = data.revoked === false ? ` Its key is still valid on ${data.name}; rotate it there.` : '';
                if (window.atsTarget?.id === server.id || activeId() === server.id) {
                    try { localStorage.removeItem(selectedKey); } catch (error) { /* convenience only */ }
                    location.reload(); return;
                }
                await load(); show(`${data.name} was removed.` + note, data.revoked === false);
            } catch (error) {
                err.textContent = error.message || 'Cannot reach the Monitor.'; err.hidden = false;
            } finally {
                if (removing?.server === server) { go.textContent = `Remove ${server.name}`; sync(); }
            }
        });
    }
    async function connectionAction(server, action) {
        if (action === 'revoke' && !confirm(`Revoke ${server.name}? You will need a new join code or pairing file to connect it again.`)) return;
        if (action === 'disconnect' && !confirm(`Disconnect ${server.name}? Its sites keep running, but pushes, backups and changes from here wait until you reconnect it.`)) return;
        show(action === 'disconnect' ? 'Disconnecting…' : action === 'revoke' ? 'Revoking access…' : 'Checking the connection…');
        try {
            await change(`/api/servers/${server.id}/${action}`, {}); await load(); show('Connection updated.');
            if (window.atsTarget?.id === server.id) location.reload();
        } catch (error) { await load().catch(() => {}); show(error.message, true); }
    }
    let drawn=null,looks=[];
    async function load(fresh=true) {
        const data=await json('/api/servers');known=data.servers;control=data.mode==='monitor';
        // The same servers as before: ask each how it is, but leave the cards, and what is open or half typed in them, alone.
        const now=JSON.stringify(data,(key,value)=>key==='last_seen'?undefined:value);
        if(now!==drawn||fresh){drawn=now;looks=[];render(data);}else looks.forEach(look=>look());
        const joinBox=document.getElementById('joinBox');
        if(joinBox)joinBox.hidden=data.mode!=='monitor';
        document.querySelectorAll('.srv-legacy').forEach(node=>{node.hidden=data.mode==='monitor';});
        if(window.atsTarget) {
            const id=window.atsTarget.id;
            selector.replaceChildren(...data.servers.map(server=>new Option(server.name,server.id)));
            if(!data.servers.some(server=>server.id===id))selector.add(new Option(id?'Selected server unavailable':'No servers yet',id));
            selector.value=id;
            selector.title=selector.selectedOptions[0]?.textContent || '';
        }
        return data;
    }
    // The same request on another server than the selected one (adding a Cloudflare account to several at once).
    let known=[];
    const others=()=>known.filter(x=>x.id!==window.atsTarget?.id&&(x.connected||x.local)).map(x=>({id:x.id,name:x.name}));
    async function on(id,path,body,method='POST') {
        const reply=await originalFetch(path,{method,headers:{'Content-Type':'application/json','X-Requested-With':'ats-monitor','X-ATS-Target':id},body:JSON.stringify(body)});
        const data=await reply.json().catch(()=>null);
        if(data?.data?.pending)return {ok:false,code:'waiting',error:data.data.note||'It is still being done.'};
        return data&&typeof data.ok==='boolean'?data:{ok:false,error:'HTTP '+reply.status};
    }
    // A read from another server than the selected one (Tunnels lists every server's tunnels).
    async function get(id,path) {
        const reply=await originalFetch(path,{headers:{'X-Requested-With':'ats-monitor','X-ATS-Target':id},credentials:'same-origin'});
        const data=await reply.json().catch(()=>null);
        return data&&typeof data.ok==='boolean'?data:{ok:false,error:'HTTP '+reply.status};
    }
    const jobId=()=>[...crypto.getRandomValues(new Uint8Array(8))].map(x=>x.toString(16).padStart(2,'0')).join('');
    // A change is sent again when the connection to the Monitor breaks. It has an id that is never carried out twice, so this is safe
    // also when the first one arrived and only its answer was lost.
    const LOST=[502,504,520,521,522,523,524,530];             // said by Cloudflare or a proxy in between, not by the Monitor
    async function sendUntilHeard(request,options) {
        const again=[1,2,3,5,5,10,10,15,15,30];
        for(let turn=0;;turn++) {
            const last=turn===again.length;
            try {
                const response=await originalFetch(last?request:request.clone(),options);
                if(!LOST.includes(response.status)||last||(response.headers.get('Content-Type')||'').includes('json'))return response;
            } catch(error) {if(last||options.signal?.aborted)throw error;}
            setStatus('Reconnecting','attention');
            await new Promise(resolve=>setTimeout(resolve,again[turn]*1000));
            if(options.signal?.aborted)throw new DOMException('Stopped','AbortError');
        }
    }
    async function change(path,body,method='POST') {
        const settings=await json('/api/settings');
        return json(path,{method,headers:{'Content-Type':'application/json','X-CSRF-Token':settings.csrf_token},body:JSON.stringify(body)});
    }
    window.atsServerReady=(async()=>{
        try {
            const data=await load();
            let id=localStorage.getItem(selectedKey);
            if(id==='null'||id==='undefined')id=null;                // stored by an earlier version while no server had joined
            if(!id){id=data.primary_id||'';if(id)localStorage.setItem(selectedKey,id);else localStorage.removeItem(selectedKey);}
            selector.replaceChildren(...data.servers.map(server=>new Option(server.name,server.id)));
            let selected=data.servers.find(s=>s.id===id);
            if(!selected&&data.servers.length) {
                // The one this browser last looked at was removed, or joined again as another. Show a server there is, and say so.
                selected=data.servers.find(s=>s.id===data.primary_id)||data.servers[0];id=selected.id;
                try{localStorage.setItem(selectedKey,id);}catch(error){/* a convenience only */}
                show(`The server this browser showed last is no longer here. Showing ${selected.name}.`);
            }
            if(!selected){id='';selector.add(new Option('No servers yet',id));selected={id,local:0,connected:0};noServers();}
            selector.value=id;selector.title=selector.selectedOptions[0]?.textContent || '';selector.disabled=false;window.atsTarget=Object.freeze(selected);
            setStatus(selected.connected?'Checking':id?'Disconnected':'Add a server', selected.connected?'pending':'attention');
            if(id)json(`/api/servers/${id}/health`).then(result=>{setStatus(result.management_ready===false?'API online · Adapter missing':'Online', result.management_ready===false?'attention':'online');}).catch(()=>{setStatus('Offline', 'offline');});
            // Preserve navigation across target changes, never service panels or job dialogs.
            // servers.js loads BEFORE main.js, docker.js, manage.js and settings.js, so on a cold cache or a slow connection the server list
            // can arrive before their click handlers exist. Clicking the saved tab then does nothing and the user lands on the default page.
            // Wait until every script has run; "ready" therefore also means "the page has been restored".
            await new Promise(resolve=>document.readyState==='loading'?document.addEventListener('DOMContentLoaded',resolve,{once:true}):resolve());
            // A #settings/... link in the address bar is restored by settings.js itself and must not be overridden here.
            if(!/^#settings\//.test(location.hash)){     // '#settings' alone is the list, which the saved tab opens
                let tab=null,section=null;
                try{tab=sessionStorage.getItem('ats.activeTab');section=sessionStorage.getItem('ats.settingsSection');}catch(error){/* a convenience only */}
                // Pages merged into others (Metrics, Stats, Logs, Audit, Database) restore to where their content lives now.
                const pane={logs:'atslog',audit:'audit',database:'tables'}[tab];
                if(pane){try{sessionStorage.setItem('ats.activityPane',pane);}catch(error){/* a convenience only */}}
                if(tab&&window.atsTabAlias)tab=window.atsTabAlias(tab);
                if(tab)document.querySelector(`.nav-link[data-tab="${CSS.escape(tab)}"]`)?.click();
                if(pane&&window.vwShowActPane)window.vwShowActPane(pane);
                if(tab==='settings'&&section)document.querySelector(`[data-settings="${CSS.escape(section)}"]`)?.click();
            }
            return selected;
        }catch(error){
            selector.replaceChildren(new Option('Servers unavailable', ''));
            selector.disabled=true;selector.title='Servers unavailable';
            setStatus('Unavailable', 'offline');show(error.message,true);throw error;
        }
    })();
    // Avoid an unhandled rejection while every target request remains fail-closed.
    window.atsServerReady.catch(()=>{});
    window.fetch=async function(input,options={}) {
        const url=new URL(input instanceof Request?input.url:input,location.href);
        if(url.origin!==location.origin||!hostRoutes(url.pathname))return originalFetch(input,options);
        const server=await window.atsServerReady;
        if(switching)throw new DOMException('Server changed','AbortError');
        const request=new Request(input,options);
        const headers=new Headers(request.headers);headers.set('X-ATS-Target',server.id);
        const combined=new AbortController();
        const abort=()=>combined.abort();
        for(const signal of [request.signal,controller.signal]) {
            if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
        }
        let response;
        const isJob=control&&request.method!=='GET'&&!headers.has('X-ATS-Job');
        if(isJob)headers.set('X-ATS-Job',jobId());
        try {response=await (isJob?sendUntilHeard:originalFetch)(request,{headers,signal:combined.signal});}
        finally {request.signal.removeEventListener('abort',abort);controller.signal.removeEventListener('abort',abort);}
        if(switching)throw new DOMException('Server changed','AbortError');
        // 503 is the Monitor saying that it could not get an answer. "adapter": the server answered and one part of it could not, so it is not offline.
        if(response.status===503){const why=await response.clone().json().catch(()=>null);if(why?.code!=='adapter')setStatus('Offline', 'offline');}
        else if(response.ok)setStatus('Online', 'online');
        return response;
    };
    selector.addEventListener('change',()=>{
        switching=true;controller.abort();
        document.querySelectorAll('dialog[open]').forEach(dialog=>dialog.close());
        document.querySelectorAll('.tabcontent').forEach(section=>{section.inert=true;section.style.visibility='hidden';});
        status.textContent='Connecting';localStorage.setItem(selectedKey,selector.value);
        location.reload();
    });
    watchPaste(document.getElementById('pairPaste'),value=>{
        const form=document.getElementById('pairServer');
        if(typeof value.name==='string'&&value.name)form.elements.serverName.value=value.name;
        form.elements.serverDomain.value=value.domain;form.elements.serverId.value=value.id;
        document.getElementById('serverSecret').value=value.secret;
    });
    document.getElementById('pairServer').addEventListener('submit',async event=>{
        event.preventDefault();const form=event.currentTarget;const button=form.querySelector('button[type="submit"]');button.disabled=true;
        const secret=document.getElementById('serverSecret');
        try {await change('/api/servers',{id:form.elements.serverId.value,name:form.elements.serverName.value,domain:form.elements.serverDomain.value,secret:secret.value});form.reset();await load();show('Paired and verified. Reload to refresh the selector.');}
        catch(error){show(error.message,true);}finally{secret.value='';button.disabled=false;}
    });
    document.getElementById('addServerJump').addEventListener('click',()=>focusPairing());
    document.addEventListener('click',event=>{const target=event.target.closest('[data-copy]');if(target)copy(target.dataset.copy,'Command');});
    document.getElementById('joinForm')?.addEventListener('submit',async event=>{
        event.preventDefault();
        const form=event.currentTarget,submit=form.querySelector('button[type="submit"]');submit.disabled=true;
        try {
            const made=await change('/api/servers/join-code',{name:form.elements.joinName.value,minutes:Number(form.elements.joinMinutes.value)});
            for(const [name,command] of [['joinCommand',made.command],['joinInstall',made.installer]]) {
                document.getElementById(name).textContent=command||'';
                document.getElementById(name).nextElementSibling.dataset.copy=command||'';
            }
            document.getElementById('joinExpires').textContent='Code '+made.code+' works once, until '+new Date(made.expires*1000).toLocaleString()+'.';
            document.getElementById('joinResult').hidden=false;
            show('Join code ready. Run one of the commands on the new server; it appears here by itself once its ATS connects.');
            watchForJoin(made.expires*1000);
        } catch (error) { show(error.message, true); } finally { submit.disabled=false; }
    });
    document.getElementById('pairCode').addEventListener('submit',async event=>{
        event.preventDefault();const form=event.currentTarget;const submit=form.querySelector('button[type="submit"]');submit.disabled=true;show('Pairing with the one-time code…');
        try {await change('/api/servers/pair-code',{domain:form.elements.codeDomain.value,code:form.elements.codeValue.value,name:form.elements.codeName.value});form.reset();await load();show('Paired and verified. No key was copied by hand.');}
        catch(error){show(error.message,true);}finally{form.elements.codeValue.value='';submit.disabled=false;}
    });
    // The fleet panel (fleet.js) reuses these so it shares one session, CSRF and message line.
    window.atsServers={others,on,get,jobId,json,change,show,el,button,copy,reload:load};
    document.dispatchEvent(new Event('ats-servers-ready'));
})();
