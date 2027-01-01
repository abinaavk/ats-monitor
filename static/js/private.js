'use strict';

// The "Sign-in" tab of a service: who may open the site. ATS puts the sign-in in front of it, so the site's own code stays as it is.
// Talks to /api/manage/services/NAME/private (manage_api.py). manage.js opens the tab and gives the requests, jobs and formats (window.mgKit).
(() => {

const { GET, PUT, toast, errBlock, skelRows, fmtDate, copyText, trackJob, openJob } = window.mgKit;
const V = { name: null, box: null, data: null, rows: [], open: '', seq: 0, busy: false, dirty: false };
const path = () => '/services/' + encodeURIComponent(V.name) + '/private';
const OLD = '<p class="mg-note warn">The ATS on this server is too old for this. Update ATS on it (Settings, Updates), then open this tab again.</p>';
const LETTERS = 'abcdefghjkmnpqrstuvwxyz23456789';              // none that look alike: it may be typed from a note

function password() {
    const some = crypto.getRandomValues(new Uint32Array(16));
    return [...some].map((n, i) => (i && i % 4 === 0 ? '-' : '') + LETTERS[n % LETTERS.length]).join('');
}
function person(p, i) {
    const who = p.name || `person ${i + 1}`;
    return `<li class="pr-row" data-i="${i}">
        <div class="mg-f"><label for="prName${i}">Name</label><input class="filter-input" id="prName${i}" data-k="name" maxlength="40" spellcheck="false" autocapitalize="off" autocomplete="off" value="${esc(p.name)}"></div>
        <div class="mg-f"><label for="prWord${i}">${p.known ? 'New password' : 'Password'}</label><div class="pr-word"><input class="filter-input" id="prWord${i}" data-k="password" maxlength="200" spellcheck="false" autocapitalize="off" autocomplete="off" value="${esc(p.password)}"${p.known ? ' placeholder="Stays as it is"' : ''}>
            ${p.password ? `<button type="button" class="term-btn" data-pr="copy" aria-label="Copy the password of ${esc(who)}">Copy</button>` : `<button type="button" class="term-btn" data-pr="make" aria-label="Make a password for ${esc(who)}">Make one</button>`}</div></div>
        <button type="button" class="term-btn pr-out" data-pr="remove" aria-label="Remove ${esc(who)}">Remove</button></li>`;
}
function draw() {
    const d = V.data, on = d.on;
    V.box.innerHTML = `<form class="pr" autocomplete="off" novalidate>
        <div class="bg-top"><h3>${on ? 'This site is private' : 'Anyone can open this site'}</h3><span class="mg-st ${on ? 'ok' : ''}">${on ? 'Sign-in on' : 'Sign-in off'}</span></div>
        <p class="mg-lead">${on ? `Visitors of ${esc(d.domain)} sign in first${d.since ? `, since ${esc(fmtDate(new Date(d.since * 1000).toISOString()))}` : ''}.`
            : `Turn on a sign-in and only the people you name can open ${esc(d.domain)}. The site itself does not change.`}</p>
        ${d.problem ? `<p class="mg-note bad" role="alert">${esc(d.problem)}</p>` : ''}
        ${d.other_ways?.length ? `<p class="mg-note bad">${esc(d.other_ways.join(', '))} ${d.other_ways.length === 1 ? 'leads' : 'lead'} to this site too, without a sign-in. Remove ${d.other_ways.length === 1 ? 'that route' : 'those routes'} in the tunnel's settings.</p>` : ''}
        ${!on && !d.can ? '<p class="mg-note warn">No tunnel on this server leads to this site, so a sign-in could not be put in front of it. Correct its route first.</p>' : ''}
        <fieldset class="mg-fs" data-need="edit"><legend>Who may sign in</legend>
            <ul class="pr-list">${V.rows.map(person).join('')}</ul>
            <button type="button" class="term-btn" data-pr="add">Add a person</button>
            <p class="mg-hint">The password is shown only now. ATS keeps nothing it could be read from, so copy it before you save. A new password signs that person out everywhere.</p></fieldset>
        <div class="mg-f pr-open" data-need="edit"><label for="prOpen">Addresses that stay open</label>
            <textarea class="filter-input" id="prOpen" rows="3" spellcheck="false" autocapitalize="off" placeholder="/api/webhook">${esc(V.open)}</textarea>
            <p class="mg-hint">One on each line, without the site's name. Other services and phone apps cannot sign in here, so open only the part they use, and only when it asks for a key or password of its own.</p></div>
        <div class="bg-acts" data-need="edit">
            <button type="submit" class="dk-primary"${V.busy || !on && !d.can ? ' disabled' : ''}>${V.busy ? 'Saving…' : on ? 'Save' : 'Turn on the sign-in'}</button>
            ${on ? `<button type="button" class="term-btn danger" data-pr="off"${V.busy ? ' disabled' : ''}>Turn off the sign-in</button>` : ''}</div>
        ${on ? `<p class="mg-hint">To sign out on a device, open <code>https://${esc(d.domain)}${esc(d.sign_out)}</code> there. Pages that Cloudflare stored while the site was open can stay reachable for some hours. Clear its cache in Cloudflare if that matters.</p>` : ''}
    </form>`;
}
function fill(d) {
    Object.assign(V, { data: d, dirty: false, open: d.open.join('\n'), rows: d.people.map(name => ({ name, was: name, password: '', known: true })) });
    if (!V.rows.length) V.rows.push({ name: '', password: '', known: false });
    draw();
}
async function load() {
    const seq = ++V.seq, r = await GET(path());
    if (seq !== V.seq || !V.box?.isConnected) return;
    if (r.ok) fill(r.data);
    else V.box.innerHTML = r.code === 'unsupported' || r.status === 404 && r.code !== 'notfound' ? OLD : errBlock(r, 'pr-retry');
}
function open(box, name) {
    Object.assign(V, { box, name, data: null, rows: [], busy: false, dirty: false });
    box.innerHTML = skelRows(4);
    if (!box.dataset.bound) {
        box.dataset.bound = '1';
        box.addEventListener('click', clicked);
        box.addEventListener('input', typed);
        box.addEventListener('submit', e => { e.preventDefault(); save(); });
    }
    load();
}
function typed(e) {
    const row = e.target.closest('.pr-row');
    V.dirty = true;
    if (!row) { V.open = e.target.value; return; }
    const p = V.rows[row.dataset.i], k = e.target.dataset.k;
    p[k] = e.target.value;
    if (k === 'name' && p.was) p.known = p.name.trim().toLowerCase() === p.was.toLowerCase();      // another name is another person
    const b = row.querySelector('[data-pr="make"], [data-pr="copy"]'), want = p.password ? 'copy' : 'make';
    if (b.dataset.pr !== want) { b.dataset.pr = want; b.textContent = want === 'copy' ? 'Copy' : 'Make one'; b.setAttribute('aria-label', `${want === 'copy' ? 'Copy the password of' : 'Make a password for'} ${p.name || 'this person'}`); }
}
async function clicked(e) {
    if (e.target.closest('[data-act="pr-retry"]')) { load(); return; }
    const b = e.target.closest('[data-pr]');
    if (!b || V.busy) return;
    const act = b.dataset.pr, i = +(b.closest('.pr-row')?.dataset.i ?? -1);
    if (act === 'copy') { copyText(V.rows[i].password, 'Password'); return; }
    if (act === 'off') {
        if (await window.confirmDlg({ title: 'Turn off the sign-in?', body: `<p>Anyone who knows the address can open ${esc(V.data.domain)} again. The people on the list are kept for next time.</p>`, confirm: 'Turn off', danger: true })) send({ on: false });
        return;
    }
    V.dirty = true;
    if (act === 'add') V.rows.push({ name: '', password: '', known: false });
    if (act === 'make') V.rows[i].password = password();
    if (act === 'remove') V.rows.splice(i, 1);
    draw();
    const next = act === 'add' ? `#prName${V.rows.length - 1}` : act === 'make' ? `#prWord${i}` : V.rows.length ? `#prName${Math.min(i, V.rows.length - 1)}` : '[data-pr="add"]';
    V.box.querySelector(next)?.focus();
}
function save() {
    const people = V.rows.filter(p => p.name.trim() || p.password);
    const bad = people.find(p => !p.name.trim()) ? 'Give each person a name' : !people.length ? 'Add somebody who may sign in' : people.find(p => !p.known && !p.password) ? `Give ${people.find(p => !p.known && !p.password).name.trim()} a password` : people.find(p => p.password && p.password.length < 8) ? 'A password has at least 8 letters' : '';
    if (bad) { toast(bad, true); return; }
    send({ on: true, people: people.map(p => ({ name: p.name.trim(), ...(p.password ? { password: p.password } : {}) })), open: V.open.split('\n').map(x => x.trim()).filter(Boolean) });
}
async function send(body) {
    const name = V.name;
    V.busy = true; draw();
    const r = await PUT(path(), body);
    if (V.name !== name || !V.box?.isConnected) return;
    if (!r.ok) { V.busy = false; draw(); toast(r.error, true); return; }
    const j = trackJob(r.data.job_id, r.data.op, r.data.name);
    openJob(j);
    const over = () => {
        if (j.status === 'running') return;
        j.subs.delete(over);
        if (V.name !== name) return;
        V.busy = false;
        if (j.status === 'done') load(); else draw();          // what was typed stays when it did not work
    };
    j.subs.add(over);
}
window.atsPrivate = { open };

})();
