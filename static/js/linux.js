'use strict';
// Settings, This server: the Linux updates that wait on it, security updates first (ATS's ats_patches.py). Needs manage.js.
(() => {
const { GET, POST, toast, trackJob, openJob, fmtAgo } = window.mgKit;
const box = document.getElementById('stLinux');
const ui = { data: null, job: null, turn: 0, server: null };
const target = () => document.getElementById('activeServer')?.value;
const list = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const DOING = { 'linux.updates.check': 'Looking…', 'linux.updates.install': 'Installing…', 'linux.updates.restart': 'Restarting…' };

function rows(packages) {
    return `<ul class="st-linux-list">${packages.map(p => `<li><b>${esc(p.name)}</b><span>${p.from ? `${esc(p.from)} → ${esc(p.to)}` : `new, ${esc(p.to)}`}</span></li>`).join('')}</ul>`;
}

function render() {
    const d = ui.data;
    if (!d) { box.hidden = true; return; }
    const open = new Set([...box.querySelectorAll('details[open]')].map(x => x.dataset.k));
    const fold = (k, title, body) => `<details data-k="${k}"${open.has(k) ? ' open' : ''}><summary>${title}</summary>${body}</details>`;
    if (!d.supported) {
        box.innerHTML = `<h3 id="stLinuxTitle">Linux updates</h3><p class="st-muted">${esc(d.problem || 'This server cannot be updated from here')}.</p>`;
        box.hidden = false; return;
    }
    const security = d.packages.filter(p => p.security), other = d.packages.filter(p => !p.security), busy = ui.job && DOING[ui.job.op];
    const head = d.problem ? `<p class="st-soon-bad" role="alert">${esc(d.problem)}.</p>`
        : security.length ? `<p class="st-soon-bad">${count(security.length, 'security update waits', 'security updates wait')}${d.since ? `, the first since ${esc(new Date(d.since * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }))}` : ''}.</p>`
        : `<p class="st-linux-ok">${d.marked === false ? (other.length ? `${count(other.length, 'update waits', 'updates wait')}.` : 'Everything is up to date.') : 'No security updates wait.'}</p>`;
    const notes = [];
    if (d.marked === false) notes.push('<p class="st-muted">This Linux does not say which updates are security updates, so all of them are listed together.</p>');
    if (d.restart) notes.push(`<p class="st-soon-now">The server has to restart to finish${d.restart.packages.length ? ` (${esc(list(d.restart.packages.slice(0, 3)))})` : ''}. ATS never does that by itself. When it suits you, run <code>sudo reboot</code> in the Terminal: every site on it is away for a minute or two.</p>`);
    if (d.stale?.length) notes.push(`<p>${esc(list(d.stale))} still ${d.stale.length === 1 ? 'runs' : 'run'} with files from before the update. <button type="button" class="mg-link" data-linux="restart"${busy ? ' disabled' : ''}>Restart ${d.stale.length === 1 ? 'it' : 'them'} now</button></p>`);
    if (d.held?.length) notes.push(`<p class="st-muted">Held back on this server, so ATS leaves ${d.held.length === 1 ? 'it' : 'them'} alone: ${esc(list(d.held.map(h => h.name)))}.</p>`);
    if (d.left?.length) notes.push(`<p class="st-muted">Left out by apt, because others would have to go or because they are handed out bit by bit: ${esc(list(d.left.slice(0, 6)))}${d.left.length > 6 ? ` and ${d.left.length - 6} more` : ''}.</p>`);
    if (d.lists_problem) notes.push(`<p class="st-muted">Not every package source answered. ${esc(d.lists_problem)}.</p>`);
    const last = d.last && (d.last.error ? `The last install failed ${esc(fmtAgo(d.last.at))}: ${esc(d.last.error)}` : `Last installed ${esc(fmtAgo(d.last.at))}: ${count(d.last.count, 'package', 'packages')}.`);
    box.innerHTML = `<h3 id="stLinuxTitle">Linux updates</h3>${head}${notes.join('')}
        <div class="mg-btnrow">
            ${security.length ? `<button type="button" class="dk-primary" data-linux="security"${busy ? ' disabled' : ''}>Install security updates</button>` : ''}
            ${other.length ? `<button type="button" class="term-btn" data-linux="all"${busy ? ' disabled' : ''}>${security.length ? 'Install all ' + d.packages.length : count(other.length, 'update: install it', 'updates: install them')}</button>` : ''}
            <button type="button" class="term-btn" data-linux="check"${busy ? ' disabled' : ''}>Look again</button>
            ${ui.job ? `<button type="button" class="mg-link" data-linux="job">${busy} Show</button>` : ''}</div>
        ${security.length ? fold('security', `Security updates <b>${security.length}</b>`, rows(security)) : ''}
        ${other.length ? fold('other', `Other updates <b>${other.length}</b>`, rows(other)) : ''}
        ${fold('about', 'What it does and does not do', `<p>apt installs them from the package sources this server already has. Your own changes to settings files stay, nothing is removed, and a held package is left alone.</p>
            <p>Programs in the update that run as a service restart while they are installed. You see which ones before you confirm.</p>
            <p>${d.by_itself ? 'This server also installs security updates by itself (unattended-upgrades), about once a day.' : 'This server does not install anything by itself.'}</p>`)}
        <p class="dk-space-last">Looked ${esc(fmtAgo(d.at))}.${last ? ' ' + last : ''}</p>`;
    box.hidden = false;
}

window.atsLinuxLoad = async () => {
    if (window.ATS_ME && !window.ATS_ME.admin) return;             // for administrators only
    const mine = ++ui.turn, server = target(), r = await GET('/linux/updates');
    if (mine !== ui.turn) return;
    if (server !== ui.server) { ui.server = server; ui.job = null; }
    ui.data = r.ok && r.data && typeof r.data.supported === 'boolean' ? r.data : null;       // an older ATS does not know it
    render();
};

function confirmText(what) {
    const d = ui.data, chosen = what === 'all' ? d.packages : d.packages.filter(p => p.security), touches = (what === 'all' ? d.touches : d.touches_security) || [];
    return `<p>${count(chosen.length, 'package is', 'packages are')} updated on <b>${esc(document.querySelector('#activeServer option:checked')?.textContent || 'this server')}</b>.</p>
        ${touches.length ? `<p><b>While it installs:</b></p><ul>${touches.map(t => `<li>${esc(t.name)}: ${esc(t.what)}</li>`).join('')}</ul><p>That includes apps ATS does not manage, if they use ${touches.length === 1 ? 'it' : 'them'}.</p>` : '<p>No running service restarts because of it.</p>'}
        ${chosen.some(p => p.name.startsWith('linux-image')) ? '<p>A new Linux kernel is among them. It is used from the next restart of the server, which you choose.</p>' : ''}`;
}

async function start(path, body, op) {
    const r = await POST('/linux/updates/' + path, body);
    if (!r.ok) { toast(r.error, true); return; }
    const j = trackJob(r.data.job_id, r.data.op, 'Linux updates', op); j.quiet = true; ui.job = j; render();
    const server = target(), watch = () => {
        if (j.status === 'running') return;
        j.subs.delete(watch);
        if (ui.job === j) ui.job = null;
        const done = j.result && j.result.ok && j.result.data;
        const here = done && server === target();
        if (here) { ui.data = done; ui.server = server; }
        toast(!done ? (j.result && j.result.error) || 'It did not finish' : done.installed ? (done.installed.length ? count(done.installed.length, 'package', 'packages') + ' updated' : 'There was nothing to install')
            : done.restarted ? 'Restarted ' + list(done.restarted) : 'Looked for updates', !done);
        if (here) render(); else window.atsLinuxLoad();
    };
    j.subs.add(watch); watch();
}

box.addEventListener('click', async e => {
    const what = e.target.closest('[data-linux]')?.dataset.linux;
    if (!what) return;
    if (what === 'job') openJob(ui.job.id);
    else if (what === 'check') start('check', {}, 'Looking for Linux updates on');
    else if (what === 'restart') { if (await confirmDlg({ title: 'Restart ' + list(ui.data.stale) + '?', body: '<p>One after the other. Each is away for a few seconds.</p>', confirm: 'Restart' })) start('restart', {}, 'Restarting sites after'); }
    else if (await confirmDlg({ title: what === 'all' ? 'Install all updates?' : 'Install the security updates?', body: confirmText(what), confirm: 'Install' })) start('install', { what }, 'Installing');
});
})();
