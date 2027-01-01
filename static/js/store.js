'use strict';

// The App store: known apps installed with one tap, as ordinary services. It opens from the button on the Services page and talks to
// /api/manage/store (manage_api.py). manage.js gives the requests, jobs, formats and the address field (window.mgKit).
(() => {

const { GET, POST, PUT, toast, errBlock, skelRows, openDlg, closeDlg, trackJob, openJob, copyText, domainFieldHtml, bindDomain, loadSettings } = window.mgKit;
const $ = id => document.getElementById(id);
const dlg = $('atsStore');
const S = { data: null, app: null, dp: null, busy: false, find: '', turn: 0 };
const KINDS = ['Films and music', 'Private and safe', 'Notes and reading', 'Tools', 'For your server'];
const size = mb => mb >= 1000 ? (mb / 1000).toFixed(1).replace('.0', '') + ' GB' : mb + ' MB';
const head = (title, back) => `<div class="dk-dhead"><h2 id="atsStoreTitle">${esc(title)}</h2>${back ? '<button type="button" class="term-btn" data-sr="back">All apps</button>' : ''}<button type="button" class="term-btn" data-close>Close</button></div>`;
const initial = app => `<span class="sr-mark" aria-hidden="true">${esc(app.name[0])}</span>`;

// ── all apps ────────────────────────────────────────────────
function list() {
    const d = S.data, have = d.apps.flatMap(a => a.installed.map(s => ({ app: a, s })));
    dlg.innerHTML = `${head('App store')}<div class="mg-dbody sr-body">
        ${d.problem ? `<p class="mg-note warn">${esc(d.problem)}</p>` : ''}
        ${have.length ? `<section><h3>On this server</h3><ul class="sr-have">${have.map(({ app, s }) => `<li data-app="${esc(app.id)}" data-name="${esc(s.name)}">
            <div><button type="button" class="mg-link" data-sr="panel">${esc(s.name)}</button><span class="mg-muted"> ${esc(app.name)}${s.private ? ', with a sign-in' : ''}</span>
                <a href="https://${esc(s.domain)}" target="_blank" rel="noopener noreferrer">${esc(s.domain)}</a></div>
            ${app.folders.length ? `<button type="button" class="term-btn" data-sr="folders" aria-label="Change the folder of ${esc(s.name)}">Change folder</button>` : ''}
            <button type="button" class="term-btn" data-sr="update" aria-label="Update ${esc(s.name)}">Update</button></li>`).join('')}</ul></section>` : ''}
        <input class="filter-input" id="srFind" type="search" placeholder="Find an app" aria-label="Find an app" value="${esc(S.find)}">
        <div id="srApps"></div></div>`;
    shown();
}
function shown() {
    const find = S.find.trim().toLowerCase(), fits = a => !find || [a.name, a.kind, a.what].join(' ').toLowerCase().includes(find);
    const groups = KINDS.map(k => [k, S.data.apps.filter(a => a.kind === k && fits(a))]).filter(([, apps]) => apps.length);
    $('srApps').innerHTML = groups.map(([kind, apps]) => `<section><h3>${esc(kind)}</h3><ul class="sr-apps">${apps.map(a => `<li>${initial(a)}
        <div><h4>${esc(a.name)}</h4><p>${esc(a.what)}</p></div>
        <button type="button" class="term-btn" data-sr="choose" data-app="${esc(a.id)}"${a.fits && !S.data.problem ? '' : ' disabled'} aria-label="Install ${esc(a.name)}">${a.fits ? 'Install' : 'Not for this processor'}</button></li>`).join('')}</ul></section>`).join('')
        || '<p class="mg-muted">No app matches. Any other app with a Compose file can be deployed with Deploy service.</p>';
}

// ── installing one ──────────────────────────────────────────
function free(id) {
    const taken = new Set(S.data.apps.flatMap(a => a.installed.map(s => s.name)));
    for (let n = 1; ; n++) if (!taken.has(n === 1 ? id : id + '-' + n)) return n === 1 ? id : id + '-' + n;
}
function form(app) {
    S.app = app;
    const name = free(app.id), base = S.settings?.main_domain || S.settings?.domains?.[0], safe = app.first === 'admin' || app.first === 'open';
    dlg.innerHTML = `<form id="srForm" novalidate autocomplete="off">${head('Install ' + app.name, true)}<div class="mg-dbody sr-body mg-form">
        <p class="mg-lead">${esc(app.what)} <a href="${esc(app.site)}" target="_blank" rel="noopener noreferrer">About ${esc(app.name)}</a></p>
        <p class="mg-hint">It downloads about ${size(app.download)} and may use up to ${size(app.memory)} of memory.</p>
        <div class="mg-f"><label for="srName">Name of the service</label><input class="filter-input" id="srName" value="${esc(name)}" maxlength="64" spellcheck="false" autocapitalize="off"></div>
        ${domainFieldHtml('sr', base ? name + '.' + base : '')}
        ${app.folders.map(f => `<div class="mg-f"><label for="srF-${esc(f.key)}">${esc(f.label)}</label><input class="filter-input" id="srF-${esc(f.key)}" data-folder="${esc(f.key)}" placeholder="/mnt/media" spellcheck="false" autocapitalize="off"><p class="mg-hint">A folder that is on this server already. ${esc(f.hint)}</p></div>`).join('')}
        <fieldset class="mg-fs"><legend>Who can open it</legend>
            <label class="mg-radio"><input type="radio" name="srWho" value="private"${safe ? ' checked' : ''}><span>Only people who sign in first</span></label>
            <label class="mg-radio"><input type="radio" name="srWho" value="all"${safe ? '' : ' checked'}><span>Anyone who knows the address</span></label>
            <p class="mg-hint" id="srWhy"></p></fieldset>
        <div class="pr-row sr-person" id="srPerson"><div class="mg-f"><label for="srWho-name">Your name</label><input class="filter-input" id="srWho-name" maxlength="40" spellcheck="false" autocapitalize="off"></div>
            <div class="mg-f"><label for="srWho-word">Password</label><input class="filter-input" id="srWho-word" maxlength="200" spellcheck="false" autocapitalize="off"></div></div>
        <p class="mg-bad" id="srBad" role="alert" hidden></p></div>
        <div class="dk-form-actions mg-dfoot"><span class="mg-grow"></span><button type="submit" class="dk-primary mg-lg" id="srGo">Install</button></div></form>`;
    S.dp = bindDomain(dlg, 'sr', '', () => {});
    who();
    $('srName').focus();
}
function who() {
    const on = dlg.querySelector('[name=srWho]:checked').value === 'private', a = S.app;
    $('srPerson').hidden = !on;
    $('srWhy').textContent = on ? (a.apps || 'You can change this later in the Sign-in tab of the service.')
        : a.first === 'admin' ? `Whoever opens ${a.name} first makes its administrator account. Open it as soon as it is installed.`
        : a.first === 'open' ? `Anyone can make an account until you turn that off.`
        : a.first === 'made' ? `${a.name} has a login of its own. ATS makes the password and shows it at the end.` : `${a.name} has no login of its own.`;
}
function bad(text, field) {
    $('srBad').textContent = text; $('srBad').hidden = !text;
    if (text && field) field.focus();
}
async function submit() {
    if (S.busy) return;
    const a = S.app, name = $('srName').value.trim(), on = dlg.querySelector('[name=srWho]:checked').value === 'private';
    const body = { app: a.id, name, domain: S.dp.value };
    if (!/^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$/.test(name)) return bad('A name has letters, digits, - and _', $('srName'));
    if (!S.dp.value || ['bad', 'taken', 'routed'].includes(S.dp.state)) return bad('Choose an address that is free', dlg.querySelector('#sr-dom input:not([type=radio])'));
    for (const f of dlg.querySelectorAll('[data-folder]')) {
        if (!f.value.trim().startsWith('/')) return bad('Give the whole path of the folder, such as /mnt/media', f);
        (body.folders ||= {})[f.dataset.folder] = f.value.trim();
    }
    if (on) {
        const who = $('srWho-name').value.trim(), word = $('srWho-word').value;
        if (!who) return bad('Give the name you sign in with', $('srWho-name'));
        if (word.length < 8) return bad('The password needs at least 8 letters', $('srWho-word'));
        body.private = { people: [{ name: who, password: word }] };
    }
    bad(''); S.busy = true; $('srGo').disabled = true; $('srGo').textContent = 'Installing…';
    const r = await POST('/store/apps', body);
    S.busy = false;
    if (!r.ok) { if ($('srGo')) { $('srGo').disabled = false; $('srGo').textContent = 'Install'; bad(r.error); } return; }
    closeDlg(dlg);
    follow(r, j => done(a, j.result.data));
}
function follow(r, then) {
    const j = trackJob(r.data.job_id, r.data.op, r.data.name);
    openJob(j);
    const over = () => { if (j.status === 'running') return; j.subs.delete(over); if (j.status === 'done' && j.result?.data) setTimeout(() => then(j)); };      // after what every finished job does
    j.subs.add(over); over();
}

// ── installed ───────────────────────────────────────────────
async function done(app, made) {
    let word = '';
    if (made.login) { const r = await GET('/services/' + encodeURIComponent(made.name)); word = r.ok && r.data.env?.[made.login.variable] || ''; }
    for (const d of document.querySelectorAll('dialog[open]')) closeDlg(d);
    dlg.innerHTML = `${head(app.name + ' is installed')}<div class="mg-dbody sr-body">
        <p class="sr-open"><a class="dk-primary mg-lg" href="${esc(made.url)}" target="_blank" rel="noopener noreferrer">Open ${esc(app.name)}</a> <span class="mg-muted">${esc(made.url.replace('https://', ''))}</span></p>
        ${made.login ? `<dl class="mg-dl"><dt>Name</dt><dd><code>${esc(made.login.name)}</code></dd><dt>Password</dt><dd><code>${esc(word)}</code> ${word ? '<button type="button" class="term-btn" data-sr="copy">Copy</button>' : ''}</dd></dl><p class="mg-hint">You find the password again under Configuration, Environment variables.</p>` : ''}
        ${made.then.length ? `<h3>What to do first</h3><ol class="sr-then">${(made.private ? ['Sign in with the name and password you just chose.'] : []).concat(made.then).map(t => `<li>${esc(t)}</li>`).join('')}</ol>` : ''}
        ${made.private && made.apps ? `<p class="mg-note">${esc(made.apps)}</p>` : ''}
        <p><button type="button" class="term-btn" data-sr="panel" data-name="${esc(made.name)}">Look after it</button></p></div>`;
    S.word = word;
    openDlg(dlg);
}

// ── what runs already ───────────────────────────────────────
async function update(name, title) {
    if (!await window.confirmDlg({ title: `Update ${title}?`, body: '<p>ATS makes a backup first, then gets the newest version. The app is away for some seconds.</p>', confirm: 'Update' })) return;
    const r = await POST('/store/installed/' + encodeURIComponent(name) + '/update');
    if (!r.ok) { toast(r.error, true); return; }
    if (dlg.open) closeDlg(dlg);
    follow(r, j => toast(j.result.data.newer ? `${title} runs its newest version` : `${title} was the newest version already`));
}
async function folders(app, s) {
    const f = app.folders[0];
    const res = await window.confirmDlg({ title: `Folder of ${s.name}`, body: `<p>${esc(f.hint)} ${esc(app.name)} restarts.</p>`, confirm: 'Change', fields: [{ id: f.key, label: f.label, value: s.folders[f.key] || '' }],
        validate: v => v[f.key].trim().startsWith('/') ? '' : 'Give the whole path of the folder, such as /mnt/media' });
    if (!res) return;
    const r = await PUT('/store/installed/' + encodeURIComponent(s.name) + '/folders', { folders: { [f.key]: res.values[f.key].trim() } });
    if (!r.ok) { toast(r.error, true); return; }
    toast('Folder changed'); load();
}

async function load() {
    const turn = ++S.turn, [r, settings] = await Promise.all([GET('/store/apps'), loadSettings()]);
    if (turn !== S.turn || !dlg.open) return;
    S.settings = settings.ok ? settings.data : null;
    if (r.ok) { S.data = r.data; list(); return; }
    const old = r.code === 'unsupported' || r.status === 404;
    dlg.innerHTML = head('App store') + `<div class="mg-dbody">${old ? '<p class="mg-note warn">The ATS on this server is too old for the App store. Update ATS on it (Settings, Updates), then open this again.</p>' : errBlock(r, 'sr-retry')}</div>`;
}
function open() {
    S.find = '';
    dlg.innerHTML = head('App store') + `<div class="mg-dbody">${skelRows(5)}</div>`;
    openDlg(dlg);
    load();
}
dlg.addEventListener('click', e => {
    if (e.target.closest('[data-act="sr-retry"]')) { load(); return; }
    const b = e.target.closest('[data-sr]');
    if (!b) return;
    const row = b.closest('[data-name]'), app = S.data?.apps.find(a => a.id === (b.dataset.app || row?.dataset.app)), what = b.dataset.sr;
    if (what === 'choose') form(app);
    else if (what === 'back') list();
    else if (what === 'copy') copyText(S.word, 'Password');
    else if (what === 'update') update(row.dataset.name, app.name);
    else if (what === 'folders') folders(app, app.installed.find(s => s.name === row.dataset.name));
    else if (what === 'panel') { closeDlg(dlg); window.openPanel(row.dataset.name); }
});
dlg.addEventListener('input', e => { if (e.target.id === 'srFind') { S.find = e.target.value; shown(); } if (e.target.name === 'srWho') who(); });
dlg.addEventListener('submit', e => { e.preventDefault(); submit(); });
document.querySelectorAll('[data-open-store]').forEach(b => b.addEventListener('click', open));
window.atsStore = { open, update };

})();
