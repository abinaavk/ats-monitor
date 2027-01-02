// GitHub: the repository picker of the deploy dialog, and the sign-in, which Settings, Git & DNS starts too.
// The sign-in is GitHub's OAuth device flow and the token is kept on the Monitor (github_api.py): this file only ever sees
// whether you are connected, your login, and repository names. It never receives, stores or sends a token.
(() => {
    const $ = id => document.getElementById(id);
    const dlg = () => $('ghPicker');
    const S = { status: null, query: '', list: null, timer: null, token: 0 };

    async function call(method, path, body) {
        try {
            const r = await fetch('/api/github' + path, {
                method, headers: Object.assign({ 'X-Requested-With': 'ats-monitor' }, body ? { 'Content-Type': 'application/json' } : {}),
                body: body ? JSON.stringify(body) : undefined
            });
            if (r.status === 401) { window.atsToLogin(); return { ok: false, error: 'Your session has ended.' }; }
            const d = await r.json().catch(() => null);
            if (!d || d.ok !== true) return { ok: false, error: (d && d.error) || ('HTTP ' + r.status), code: d && d.code };
            return { ok: true, data: d.data };
        } catch { return { ok: false, error: 'The monitor did not respond (network error)', code: 'network' }; }
    }

    const head = (title, extra = '') => `<div class="dk-dhead"><h2 id="ghPickerTitle">${esc(title)}</h2>${extra}<button type="button" class="term-btn" data-close>Close</button></div>`;
    // `autofocus` is ignored for content added after a dialog has opened, so put the keyboard where the user will type.
    const render = html => { dlg().innerHTML = html; const first = dlg().querySelector('[autofocus]'); if (first) first.focus(); };
    const note = (text, bad) => `<p class="mg-form-err gh-note" role="${bad ? 'alert' : 'status'}"${text ? '' : ' hidden'}>${esc(text || '')}</p>`;

    // ── states ──
    function setupView(message) {
        render(`${head('Connect GitHub')}
            <div class="mg-cbody gh-body">
                <p>To list your repositories, Monitor signs in to GitHub with an <b>OAuth app</b> that you own. It is a one-time setup:</p>
                <ol class="gh-steps">
                    <li>Open <a href="https://github.com/settings/developers" target="_blank" rel="noopener noreferrer">github.com/settings/developers</a> and choose <b>New OAuth App</b>.</li>
                    <li>Give it any name. The homepage and callback URL can be this Monitor's address; the device flow does not use them.</li>
                    <li>Tick <b>Enable Device Flow</b>, register the app and copy its <b>Client ID</b> (no secret is needed).</li>
                </ol>
                <div class="mg-f"><label for="gh-client">Client ID</label><input class="filter-input" id="gh-client" value="${esc((S.status && S.status.client_id) || '')}" spellcheck="false" autocapitalize="off" autocomplete="off" autofocus></div>
                <div class="mg-note warn" role="note"><b>What you are granting.</b> GitHub only offers one scope that can read private repositories, <code>repo</code>, and it also allows changes to them. The sign-in is kept on this Monitor, never shown in the browser, and used only to list your repositories and check the one you pick. Servers clone private repositories themselves through the GitHub CLI (<code>gh auth login</code> as their service user), so this token never leaves the Monitor. You can disconnect here and revoke it at <a href="https://github.com/settings/applications" target="_blank" rel="noopener noreferrer">github.com/settings/applications</a>.</div>
                ${note(message, true)}
            </div>
            <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" data-close>Cancel</button><button type="button" class="dk-primary mg-lg" id="gh-save">Save and continue</button></div>`);
        $('gh-save').addEventListener('click', async () => {
            const b = $('gh-save'); b.disabled = true;
            const r = await call('PUT', '/client', { client_id: $('gh-client').value.trim() });
            if (!r.ok) { b.disabled = false; setupView(r.error); return; }
            S.status = r.data; beginSignIn();
        });
    }

    function codeView(pending, message, bad) {
        render(`${head('Connect GitHub')}
            <div class="mg-cbody gh-body">
                <p>Open <a href="${esc(pending.verification_uri)}" target="_blank" rel="noopener noreferrer">${esc(pending.verification_uri.replace(/^https:\/\//, ''))}</a> and enter this code:</p>
                <p class="gh-code" aria-label="Code ${esc(pending.user_code.split('').join(' '))}">${esc(pending.user_code)}</p>
                <p class="mg-muted"><span class="mg-spin" aria-hidden="true"></span> Waiting for you to approve it on GitHub. This page continues by itself.</p>
                ${note(message, bad)}
            </div>
            <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" id="gh-change">Change client ID</button><button type="button" class="term-btn mg-lg" data-close>Cancel</button></div>`);
        $('gh-change').addEventListener('click', () => { S.token++; setupView(''); });
    }

    async function beginSignIn() {
        const mine = ++S.token;
        let pending = S.status && S.status.pending;
        if (!pending) {
            render(`${head('Connect GitHub')}<div class="mg-cbody gh-body"><p class="mg-muted"><span class="mg-spin" aria-hidden="true"></span> Asking GitHub for a code...</p></div>`);
            const r = await call('POST', '/connect');
            if (mine !== S.token) return;
            if (!r.ok) { setupView(r.error); return; }
            pending = r.data;
        }
        codeView(pending);
        let interval = pending.interval || 5;
        while (mine === S.token && dlg().open) {
            await new Promise(res => { S.timer = setTimeout(res, interval * 1000 + 300); });
            if (mine !== S.token || !dlg().open) return;
            const r = await call('POST', '/poll');
            if (mine !== S.token) return;
            if (!r.ok) { codeView(pending, r.error, true); if (r.code === 'validation' || r.code === 'network') return; continue; }
            if (r.data.status === 'connected') { S.status = (await call('GET', '/status')).data || S.status; listView(); return; }
            if (r.data.status === 'expired' || r.data.status === 'denied') {
                S.status = (await call('GET', '/status')).data || S.status;
                setupView(r.data.status === 'denied' ? 'GitHub sign-in was denied. Try again if that was a mistake.' : 'The code expired before it was approved. Try again.'); return;
            }
            interval = r.data.interval || interval;
        }
    }

    async function disconnect() {
        if (!await window.confirmDlg({ title: 'Disconnect GitHub?', danger: true, confirm: 'Disconnect',
            body: '<p>The saved sign-in is deleted from this Monitor. Services already deployed keep working.</p><p>To revoke it on GitHub as well, remove the app at <a href="https://github.com/settings/applications" target="_blank" rel="noopener noreferrer">github.com/settings/applications</a>.</p>' })) return null;
        const r = await call('DELETE', '/connection'); S.status = r.data || S.status; S.query = '';
        return r;
    }

    async function listView() {
        if (S.signInOnly) { finish(null); return; }                 // Settings wanted the account, not a repository
        S.token++;
        render(`${head('Choose a repository', `<span class="gh-who">@${esc(S.status.login || '')}</span>`)}
            <div class="mg-cbody gh-body">
                <div class="mg-f"><label for="gh-search">Search your repositories</label><input class="filter-input" id="gh-search" type="search" value="${esc(S.query)}" placeholder="name or description" spellcheck="false" autocapitalize="off" autocomplete="off" autofocus></div>
                <div id="gh-results" aria-live="polite"><p class="mg-muted"><span class="mg-spin" aria-hidden="true"></span> Loading your repositories...</p></div>
            </div>
            <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" id="gh-disconnect">Disconnect GitHub</button><button type="button" class="term-btn mg-lg" data-close>Cancel</button></div>`);
        $('gh-disconnect').addEventListener('click', async () => {
            const r = await disconnect(); if (!r) return;
            S.token++; setupView(r.ok ? '' : r.error);
        });
        let debounce = null;
        const load = async () => {
            const run = ++S.token; const target = $('gh-results');
            const r = await call('GET', '/repos?q=' + encodeURIComponent(S.query));
            if (run !== S.token || !$('gh-results')) return;
            if (!r.ok) {
                if (r.code === 'not_connected') { S.status = (await call('GET', '/status')).data || S.status; setupView(r.error); return; }
                target.innerHTML = `<p class="mg-form-err" role="alert">${esc(r.error)}</p><button type="button" class="term-btn" id="gh-retry">Retry</button>`;
                $('gh-retry').addEventListener('click', load); return;
            }
            const { repos, total, truncated } = r.data;
            target.innerHTML = repos.length
                ? `<ul class="gh-list" aria-label="Repositories">${repos.map((x, i) => `<li><button type="button" class="gh-repo" data-i="${i}" aria-label="${esc(x.full_name)}${x.private ? ', private' : ''}">
                        <span class="gh-name">${esc(x.full_name)}</span>
                        ${x.private ? '<span class="mg-flag warn">private</span>' : ''}${x.fork ? '<span class="mg-flag">fork</span>' : ''}${x.archived ? '<span class="mg-flag">archived</span>' : ''}
                        ${x.description ? `<span class="gh-desc">${esc(x.description)}</span>` : ''}
                        <span class="gh-meta">${[x.language, x.pushed_at ? 'updated ' + atsWhen.ago(x.pushed_at) : '', 'branch ' + x.default_branch].filter(Boolean).map(esc).join(' · ')}</span></button></li>`).join('')}</ul>
                   ${total > repos.length ? `<p class="mg-hint">Showing ${repos.length} of ${total}. Type in the search box to narrow it down.</p>` : ''}
                   ${truncated ? '<p class="mg-hint">Only your 1000 most recently pushed repositories are searched.</p>' : ''}`
                : `<p class="mg-muted">${S.query ? 'No repository matches that search.' : 'This GitHub account has no repositories it can list.'}</p>`;
            S.list = repos;
        };
        $('gh-search').addEventListener('input', e => { S.query = e.target.value; clearTimeout(debounce); debounce = setTimeout(load, 250); });
        load();
    }

    // One delegated listener for the lifetime of the page (the list is re-rendered many times).
    dlg().addEventListener('click', async e => {
        const b = e.target.closest('.gh-repo'); if (!b || !S.list || b.disabled) return;
        const repo = S.list[+b.dataset.i]; if (!repo) return;
        b.disabled = true;
        const br = await call('GET', '/branches?repo=' + encodeURIComponent(repo.full_name));
        if (!br.ok && br.code === 'not_connected') {      // the sign-in died since the list was loaded: say so instead of silently continuing
            S.status = (await call('GET', '/status')).data || S.status; S.token++; setupView(br.error); return;
        }
        finish(Object.assign({}, repo, { branches: br.ok ? br.data.branches : [] }));
    });

    // ── public entry point ──
    let resolve = null;
    function finish(choice) { const r = resolve; resolve = null; S.token++; if (dlg().open) dlg().close(); if (r) r(choice); }

    async function open(signInOnly) {
        const d = dlg();
        S.list = null; S.query = ''; S.signInOnly = signInOnly;
        render(`${head('GitHub')}<div class="mg-cbody gh-body"><p class="mg-muted"><span class="mg-spin" aria-hidden="true"></span> Checking GitHub...</p></div>`);
        const done = new Promise(res => { resolve = res; });
        d.addEventListener('close', () => { S.token++; clearTimeout(S.timer); if (resolve) { const r = resolve; resolve = null; r(null); } }, { once: true });
        if (!d.open) d.showModal();
        const r = await call('GET', '/status');
        if (!r.ok) { render(`${head('GitHub')}<div class="mg-cbody gh-body"><p class="mg-form-err" role="alert">${esc(r.error)}</p></div>`); return done; }
        S.status = r.data;
        if (S.status.connected) listView();
        else if (S.status.pending) beginSignIn();
        else if (S.status.client_id) beginSignIn();
        else setupView('');
        return done;
    }
    window.pickGithubRepo = () => open(false);
    window.atsGithub = { call, connect: () => open(true), disconnect: async () => { const r = await disconnect(); return !!(r && r.ok); } };
})();
