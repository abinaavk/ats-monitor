'use strict';
// Settings, This server: the "Back soon" page that visitors get while a site is down. Needs manage.js.
(() => {
const { GET, PUT, toast } = window.mgKit;
const box = document.getElementById('stSoon');
const list = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1);
let data = null, turn = 0;

function render() {
    if (!data) { box.hidden = true; return; }
    const d = data, notes = [];
    if (d.on && d.problem) notes.push(`<p class="st-soon-bad" role="alert">${esc(d.problem)}. Visitors see Cloudflare's error page until then.</p>${d.install ? `<div class="mg-btnrow"><button type="button" class="term-btn" data-act="dep-install" data-dep="${esc(d.install)}">Install ${esc(d.install)}</button></div>` : ''}`);
    else if (d.on && d.down.length) notes.push(`<p class="st-soon-now">Visitors of ${esc(list(d.down))} see it right now.</p>`);
    else if (d.on && !d.sites) notes.push('<p class="st-muted">There is no site on this server yet.</p>');
    box.innerHTML = `<h3 id="stSoonTitle">"Back soon" page</h3>
        <p class="st-muted">While a site restarts or is down, its visitors see a short page that opens the site as soon as it is back, in place of Cloudflare's error.</p>
        <label class="mg-switch"><input type="checkbox" id="stSoonOn"${d.on ? ' checked' : ''}><span class="mg-track" aria-hidden="true"></span><span>Show it on this server</span></label>
        ${notes.join('')}
        <details><summary>What it does not do</summary>
            <p>It never hides an outage. The page answers with the code for "not available", so health checks, alerts and a second server that takes over still see that the site is down.</p>
            <p>It comes from this server. When the whole server or its internet is off, visitors see Cloudflare's own page.</p></details>`;
    box.hidden = false;
}

window.atsSoonLoad = async () => {
    if (window.ATS_ME && !window.ATS_ME.admin) return;             // this card is for administrators
    const mine = ++turn, r = await GET('/soon');
    if (mine !== turn) return;
    data = r.ok && r.data && typeof r.data.on === 'boolean' ? r.data : null;        // an older ATS does not know it
    render();
};

box.addEventListener('change', async e => {
    if (e.target.id !== 'stSoonOn') return;
    const on = e.target.checked;
    e.target.disabled = true; turn++;
    const r = await PUT('/soon', { on });
    if (r.ok && r.data && typeof r.data.on === 'boolean') data = r.data;
    toast(r.ok ? (on ? 'Visitors see the page when a site is down' : 'The page is off') : r.error, !r.ok);
    render();
    document.getElementById('stSoonOn')?.focus();
});
})();
