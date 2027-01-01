'use strict';

// The "Test copies" tab of a service: a branch or pull request that runs at an address of its own, to try a change before it goes live.
// Talks to /api/manage/services/NAME/tests (manage_api.py). manage.js opens the tab and gives the requests, jobs and formats (window.mgKit).
(() => {

const { GET, POST, PATCH, DEL, toast, errBlock, skelRows, fmtAgo, fmtDate, fmtBytes, openDlg, closeDlg, trackJob, openJob, envEditorHtml, readEnv, bindEnv } = window.mgKit;
const $ = id => document.getElementById(id);
const LOOK_MS = 5000;
const V = { name: null, box: null, data: null, html: null, seq: 0, timer: null, busy: null, visible: null, log: null };
const path = (rest = '') => '/services/' + encodeURIComponent(V.name) + '/tests' + rest;
const one = copy => path('/' + encodeURIComponent(copy));
const iso = seconds => new Date(seconds * 1000).toISOString();
const OLD = '<p class="mg-note warn">The ATS on this server is too old for test copies. Update ATS on it (Settings, Updates), then open this tab again.</p>';
const tooOld = r => r.code === 'unsupported' || r.status === 404 && r.code !== 'notfound';

// ── the list ────────────────────────────────────────────────
const button = (act, text, more = '') => `<button type="button" class="term-btn${more}" data-pv="${act}" data-need="deploy"${V.busy ? ' disabled' : ''}>${text}</button>`;
function left(c) {
    const h = (c.expires - Date.now() / 1000) / 3600;
    return h <= 0 ? 'It is being deleted.' : h < 1 ? 'Deleted within the hour.' : h < 36 ? `Deleted in ${Math.round(h)} hours.` : `Deleted in ${Math.round(h / 24)} days, on ${fmtDate(iso(c.expires))}.`;
}
function copyHtml(c) {
    const making = c.state !== 'ready';
    const state = making ? ['warn', 'Being made'] : c.running ? ['ok', 'Running'] : ['bad', 'Not running'];
    const facts = [
        making ? '' : `${c.commit ? `Version ${c.commit}${c.subject ? ': ' + c.subject : ''}. ` : ''}It follows ${c.pull ? 'the pull request' : 'the branch'}.`,
        `${c.data === 'copy' ? 'Made with a copy of the live data' : 'Started without data'} ${fmtAgo(iso(c.created))}. ${left(c)}`,
        c.left_out.length ? `It runs without ${c.left_out.join(', ')}.` : ''];
    return `<article class="bg-job" data-copy="${esc(c.name)}">
        <div class="bg-head"><h4>${c.pull ? 'Pull request ' + esc(c.pull) : esc(c.ref)}</h4><span class="mg-st ${state[0]}">${state[1]}</span></div>
        ${c.url && !making ? `<a class="pv-url" href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${esc(c.url.replace('https://', ''))}</a>` : ''}
        ${c.problem ? `<p class="bg-fact bad">${esc(c.problem)}</p>` : ''}
        ${facts.filter(Boolean).map(t => `<p class="bg-fact">${esc(t)}</p>`).join('')}
        <div class="bg-acts">${making ? '' : button('update', 'Update now') + button('keep', 'Keep longer') + `<button type="button" class="term-btn" data-pv="log" aria-expanded="${V.log?.copy === c.name}">${V.log?.copy === c.name ? 'Hide log' : 'Log'}</button>`}${making ? '' : button('delete', 'Delete', ' danger')}</div>
        ${V.log?.copy === c.name ? `<pre class="pv-log" tabindex="0" aria-label="Log">${esc(V.log.text)}</pre>` : ''}</article>`;
}

function draw() {
    const d = V.data, box = V.box;
    if (!d || !box?.isConnected) return;
    const full = d.copies.length >= d.most;
    const html = d.copy_of ? `<p class="mg-note">This is a test copy of ${esc(d.copy_of)}. Open ${esc(d.copy_of)} to look after its copies.</p>`
        : `<section class="bg-part"><div class="bg-top"><h3>Test copies</h3><button type="button" class="term-btn" data-pv-add data-need="deploy"${full ? ` disabled title="${d.most} at a time is the most"` : ''}>Make a test copy</button></div>
            <p class="mg-lead">Try a branch or pull request at an address of its own before it goes live. It gets its own data, so nothing you do there reaches the live site, and it deletes itself.</p>
            ${d.copies.map(copyHtml).join('') || '<p class="mg-muted">No test copies.</p>'}</section>`;
    if (html === V.html && box.querySelector('.pv')) return;            // nothing changed: leave focus and selection alone
    const held = document.activeElement?.closest?.('.pv [data-pv]'), at = held && [held.closest('.bg-job').dataset.copy, held.dataset.pv];
    const log = box.querySelector('.pv-log'), low = log && log.scrollTop;
    V.html = html;
    box.innerHTML = `<div class="pv">${html}</div>`;
    if (low != null && box.querySelector('.pv-log')) box.querySelector('.pv-log').scrollTop = low;
    if (at) [...box.querySelectorAll('[data-pv]')].find(b => b.closest('.bg-job').dataset.copy === at[0] && b.dataset.pv === at[1])?.focus();
}

async function load(quiet) {
    const seq = ++V.seq, r = await GET(path());
    if (seq !== V.seq || !V.box?.isConnected) return;
    if (!r.ok) {
        if (quiet && V.data) return;                       // one missed look is no reason to take the page away
        V.html = null;
        V.box.innerHTML = tooOld(r) ? OLD : errBlock(r, 'pv-retry');
        return;
    }
    V.data = r.data;
    draw();
}
function open(box, name) {
    Object.assign(V, { box, name, data: null, html: null, busy: null, log: null });
    box.innerHTML = skelRows(4);
    if (!box.dataset.bound) { box.dataset.bound = '1'; box.addEventListener('click', clicked); }
    load();
}
function follow(visible) {
    V.visible = visible;
    clearInterval(V.timer);
    V.timer = setInterval(() => {
        if (!V.box?.isConnected || !V.visible()) { clearInterval(V.timer); V.timer = null; return; }
        if (!document.hidden && !V.busy) load(true);
    }, LOOK_MS);
}

async function clicked(e) {
    if (e.target.closest('[data-act="pv-retry"]')) { load(); return; }
    const add = e.target.closest('[data-pv-add]');
    if (add) { form(add); return; }
    const b = e.target.closest('[data-pv]');
    if (!b || V.busy) return;
    const c = V.data.copies.find(x => x.name === b.closest('.bg-job').dataset.copy), act = b.dataset.pv, name = V.name;
    const title = c.pull ? 'pull request ' + c.pull : c.ref;
    if (act === 'log') {
        if (V.log?.copy === c.name) { V.log = null; draw(); return; }
        V.log = { copy: c.name, text: 'Reading the log…' }; draw();
        const r = await GET(one(c.name) + '/logs?source=journal&lines=200');
        if (V.log?.copy !== c.name) return;
        V.log.text = r.ok ? (r.data.lines || []).join('\n').trim() || 'The log is empty.' : r.error;
        draw();
        const box = V.box.querySelector('.pv-log');
        if (box) box.scrollTop = box.scrollHeight;
        return;
    }
    if (act === 'delete' && !await window.confirmDlg({ title: 'Delete this test copy?', body: `<p>The copy of ${esc(title)} and everything entered in it is deleted. The live site stays as it is.</p>`, confirm: 'Delete', danger: true })) return;
    V.busy = act; draw();
    const r = act === 'keep' ? await PATCH(one(c.name), { days: 7 }) : act === 'update' ? await POST(one(c.name) + '/update') : await DEL(one(c.name));
    if (V.name !== name) return;
    V.busy = null; V.html = null; draw();
    if (!r.ok) { toast(r.error, true); load(true); return; }
    if (act === 'keep') toast(`Kept until ${fmtDate(iso(r.data.expires))}`);
    else started(r);
    load(true);
}
function started(r) {
    const j = trackJob(r.data.job_id, r.data.op, r.data.name);
    openJob(j);
    const name = V.name, over = () => { if (j.status !== 'running') { j.subs.delete(over); if (V.name === name) load(true); } };
    j.subs.add(over);
}

// ── a new one ───────────────────────────────────────────────
async function form(from) {
    const name = V.name, label = from.textContent;
    from.disabled = true; from.textContent = 'Looking…';
    const r = await GET(path('-plan'));
    from.disabled = false; from.textContent = label;
    if (V.name !== name || !V.visible?.()) return;
    if (!r.ok) { toast(r.error, true); return; }
    const p = r.data, d = $('pvForm'), blocked = p.problems.length > 0;
    const taken = p.variables.filter(v => v.action === 'same'), other = p.variables.filter(v => v.action !== 'same');
    const list = p.branches.length && p.branches.length < 200;
    d.innerHTML = `<form autocomplete="off" novalidate>
        <div class="dk-dhead"><h2 id="pvFormTitle">Make a test copy</h2></div>
        <div class="mg-cbody">
            ${p.problems.map(t => `<p class="mg-note bad" role="alert">${esc(t)}</p>`).join('')}
            ${blocked ? '' : `
            <fieldset class="mg-fs"><legend>What to try</legend>
                <label class="mg-radio"><input type="radio" name="pvKind" value="branch"${p.branches.length ? ' checked' : ''}><span>A branch</span></label>
                <label class="mg-radio"><input type="radio" name="pvKind" value="pull"${p.branches.length ? '' : ' checked'}><span>A pull request</span></label></fieldset>
            <div class="mg-f" data-for="branch"><label for="pvBranch">Branch</label>${list ? `<select class="filter-input" id="pvBranch">${p.branches.map(b => `<option>${esc(b)}</option>`).join('')}</select>`
                : `<input class="filter-input" id="pvBranch" maxlength="100" spellcheck="false" autocapitalize="off" list="pvBranches"><datalist id="pvBranches">${p.branches.map(b => `<option value="${esc(b)}">`).join('')}</datalist>
                ${p.branches.length ? '' : `<p class="mg-hint">The repository has no branch besides ${esc(p.branch)} at the moment.</p>`}`}</div>
            <div class="mg-f" data-for="pull"><label for="pvPull">Number of the pull request</label><input class="filter-input" id="pvPull" type="number" inputmode="numeric" min="1">
                <p class="mg-hint">Its code runs on your server with the variables below, so only try one from somebody you trust.</p></div>
            <fieldset class="mg-fs"><legend>Data</legend>
                <label class="mg-radio"><input type="radio" name="pvData" value="copy" checked><span>A copy of the live data${p.size ? ` (${esc(fmtBytes(p.size))})` : ''}</span></label>
                <label class="mg-radio"><input type="radio" name="pvData" value="empty"><span>Start empty</span></label>
                ${p.notes.map(t => `<p class="mg-hint">${esc(t)}</p>`).join('')}</fieldset>
            <div class="mg-f"><label for="pvDays">Delete it after</label><select class="filter-input" id="pvDays">${[[1, '1 day'], [3, '3 days'], [7, '7 days'], [14, '14 days'], [30, '30 days']].map(([n, t]) => `<option value="${n}"${n === p.days ? ' selected' : ''}>${t}</option>`).join('')}</select></div>
            <details class="mg-details"${other.some(v => v.action === 'left') ? ' open' : ''}><summary>Variables</summary><div class="pv-body">
                <p class="mg-hint">It uses the keys of the live site for everything that is ticked, so an email it sends or a payment it takes is real. Untick those, or give test keys below.</p>
                ${p.variables.length ? `<ul class="pv-vars">${other.map(v => `<li><code>${esc(v.name)}</code> ${v.action === 'left' ? 'is left out: it ' + esc(v.why) : 'is changed: it ' + esc(v.why)}.</li>`).join('')}
                    ${taken.map(v => `<li><label class="toggle-label"><input type="checkbox" data-pv-var="${esc(v.name)}" checked><span><code>${esc(v.name)}</code></span></label></li>`).join('')}</ul>` : '<p class="mg-muted">The live site has no variables.</p>'}
                <div class="mg-f"><span class="mg-lbl">Different for this copy</span>${envEditorHtml('pv', {})}</div></div></details>
            <p class="mg-hint">It gets an address that starts with <code>${esc(p.name)}-test</code>, under ${esc(p.zone)}. Anyone who has the address can open it.</p>`}
            <p class="mg-form-err" id="pvErr" role="alert" hidden></p>
        </div>
        <div class="dk-form-actions"><button type="button" class="term-btn mg-lg" data-close>${blocked ? 'Close' : 'Cancel'}</button>${blocked ? '' : '<button type="submit" class="dk-primary mg-lg" id="pvSave">Make it</button>'}</div></form>`;
    openDlg(d);
    if (blocked) return;
    const el = d.querySelector('form'), picked = group => d.querySelector(`input[name="${group}"]:checked`).value;
    const fail = text => { $('pvErr').textContent = text; $('pvErr').hidden = !text; if (text) $('pvErr').scrollIntoView({ block: 'nearest' }); };
    const show = () => { for (const part of d.querySelectorAll('[data-for]')) part.hidden = part.dataset.for !== picked('pvKind'); };
    show();
    bindEnv(d, 'pv');
    el.addEventListener('input', () => { fail(''); show(); });
    el.addEventListener('submit', async e => {
        e.preventDefault();
        const body = { data: picked('pvData'), days: +$('pvDays').value };
        if (picked('pvKind') === 'pull') {
            body.pull = Number($('pvPull').value);
            if (!Number.isInteger(body.pull) || body.pull < 1) { fail('Give the number of the pull request.'); $('pvPull').focus(); return; }
        } else {
            body.branch = $('pvBranch').value.trim();
            if (!body.branch) { fail('Say which branch to try.'); $('pvBranch').focus(); return; }
        }
        const { env, errors } = readEnv(d, 'pv');
        if (errors.length) { d.querySelector('details').open = true; return; }
        if (Object.keys(env).length) body.env = env;
        const without = [...d.querySelectorAll('[data-pv-var]:not(:checked)')].map(x => x.dataset.pvVar).filter(k => !(k in env));
        if (without.length) body.without = without;
        const save = $('pvSave');
        save.disabled = true; save.textContent = 'Starting…';
        const made = await POST(path(), body);
        if (!made.ok) { save.disabled = false; save.textContent = 'Make it'; fail(made.code === 'busy' ? 'Another test copy of this service is being made. Try again when that is done.' : made.error); return; }
        closeDlg(d);
        if (V.name === name) started(made);
    });
}

window.atsPreviews = { open, follow };
})();
