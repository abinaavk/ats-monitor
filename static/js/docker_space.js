'use strict';
// Docker tab, Images: what Docker takes on the chosen server, and clearing what the builds of ATS's own services left. Needs docker.js and manage.js.
(() => {
const { GET, PUT, POST, toast, trackJob, fmtBytes, fmtAgo } = window.mgKit;
const box = document.getElementById('dkSpace');
const ui = { data: null, job: null, asked: 0 };
const DAYS = [1, 3, 7, 14, 30, 90];
const WHY = { nightly: 'in the night', 'asked for': 'when you asked', 'the disk is nearly full': 'because the disk was nearly full' };
const target = () => document.getElementById('activeServer')?.value;
const days = n => n === 1 ? '1 day' : n + ' days';

function render() {
    const d = ui.data;
    if (!d || !d.available) { box.hidden = true; return; }
    const open = box.querySelector('details')?.open, clear = d.clear.bytes, last = d.last;
    const choices = [...new Set([...DAYS, d.days])].sort((a, b) => a - b);
    const row = (name, value, hint = '', cls = '') => `<div class="${cls}"><dt>${name}${hint ? `<span>${hint}</span>` : ''}</dt><dd>${value}</dd></div>`;
    box.innerHTML = `<header><div><h3 id="dkSpaceTitle">Disk space</h3><p class="${d.disk.percent >= d.full ? 'bad' : ''}">The disk is ${d.disk.percent}% full, ${fmtBytes(d.disk.total - d.disk.used)} is free.</p></div>
            <button class="dk-primary" type="button" id="dkClear"${!clear || ui.job ? ' disabled' : ''}>${ui.job ? 'Clearing…' : clear ? 'Clear ' + fmtBytes(clear) : 'Nothing to clear'}</button></header>
        <dl>${row(`Images <b>${d.images.count}</b>`, fmtBytes(d.images.bytes))}
            ${row("Build cache of ATS's services", fmtBytes(d.cache.ats))}
            ${row('Other build cache', fmtBytes(d.cache.other), 'From other programs, or from before ATS kept track. ATS leaves it alone.')}</dl>
        <div class="dk-space-auto"><label class="mg-switch"><input type="checkbox" id="dkAuto"${d.on ? ' checked' : ''}><span class="mg-track" aria-hidden="true"></span><span>Clear it every night</span></label>
            <label class="dk-space-days"${d.on ? '' : ' hidden'}>when not needed for <select class="filter-input" id="dkDays">${choices.map(n => `<option value="${n}"${n === d.days ? ' selected' : ''}>${days(n)}</option>`).join('')}</select></label></div>
        ${last ? `<p class="dk-space-last">Last cleared ${esc(fmtAgo(last.at))}, ${WHY[last.why] || ''}: ${last.bytes ? fmtBytes(last.bytes) + ' free again' : 'there was nothing to clear'}.</p>` : ''}
        <details${open ? ' open' : ''}><summary>What goes and what stays</summary>
            <p>Each time a Docker or Compose service is deployed, its old images and build cache stay on the disk. ATS writes down what its own builds add, and clears only that.</p>
            <p>It keeps what the present and the previous version of every service use, so an update or a rollback stays quick. It never touches volumes, containers, or anything that ATS did not make.</p>
            <p>When the disk is ${d.full}% full, ATS does not wait for the days.</p></details>`;
    box.hidden = false;
}

window.dkLoadSpace = async force => {
    if (window.ATS_ME && !window.ATS_ME.admin) return;             // for administrators only
    if (!force && Date.now() - ui.asked < 60000 && ui.server === target()) return;      // the tab refreshes every few seconds; counting takes Docker longer
    ui.asked = Date.now(); ui.server = target();
    const r = await GET('/docker/space');
    ui.data = r.ok ? r.data : null;                     // an older ATS does not know it
    render();
};

async function save(change) {
    const r = await PUT('/docker/space', change);
    if (r.ok && r.data && r.data.available !== undefined) ui.data = r.data;
    toast(r.ok ? (change.on === false ? 'ATS no longer clears it by itself' : 'Saved') : r.error, !r.ok);
    render();
}

async function clear() {
    ui.job = true; render();
    const r = await POST('/docker/space/clear');
    if (!r.ok) { ui.job = null; render(); toast(r.error, true); return; }
    const j = trackJob(r.data.job_id, r.data.op, 'old Docker data'); j.quiet = true;
    const watch = () => {
        if (j.status === 'running') return;
        j.subs.delete(watch); ui.job = null;
        const done = j.result && j.result.ok && j.result.data;
        if (done) { ui.data = done; toast(`${fmtBytes(done.cleared.bytes)} is free again`); window.fetchDocker?.(); }
        else toast((j.result && j.result.error) || 'It could not be cleared', true);
        render();
    };
    j.subs.add(watch); watch();
}

box.addEventListener('click', e => { if (e.target.closest('#dkClear')) clear(); });
box.addEventListener('change', e => {
    if (e.target.id === 'dkAuto') save({ on: e.target.checked });
    if (e.target.id === 'dkDays') save({ days: +e.target.value });
});
})();
