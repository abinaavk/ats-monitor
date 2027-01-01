'use strict';
// Look at the tables of a database: the ones ATS manages, and the SQLite files of its services. Nothing can be changed from here.
// Opened from the Databases page with openTables({ database }) or openTables({ service }). Needs manage.js.
(() => {
const { POST, toast, copyText, skelRows, fmtBytes, openDlg, closeDlg } = window.mgKit;
const d = document.getElementById('dbTables'), $ = id => document.getElementById(id);
const LIMIT = 50, COUNT = new Intl.NumberFormat();
const FINDS = [['has', 'contains'], ['is', 'is exactly'], ['empty', 'is empty'], ['filled', 'is not empty']];
let t = null, asked = 0;

const fresh = () => ({ offset: 0, sort: null, descending: false, column: null, find: null, value: '', page: null, row: null, whole: null, err: null, busy: true });
const title = x => (x.schema && x.schema !== 'public' ? x.schema + '.' : '') + x.name;
const about = x => x.kind === 'view' ? 'view' : x.rows == null ? '' : `about ${COUNT.format(x.rows)} row${x.rows === 1 ? '' : 's'}`;

window.openTables = async what => {
    t = { what: { ...what }, name: what.database || what.service, list: null, err: null, at: null, ...fresh() };
    render(); openDlg(d);
    await list();
};
d.addEventListener('close', () => { t = null; asked++; d.innerHTML = ''; });          // nobody's data stays in the page

async function list() {
    const mine = ++asked;
    const r = await POST('/tables/list', t.what);
    if (mine !== asked || !t) return;
    if (!r.ok) { t.err = r.code === 'unsupported' ? 'ATS on this server is too old for this. Update it in Settings → Servers.' : r.error; t.busy = false; render(); return; }
    t.list = r.data; t.err = null;
    if (r.data.file) t.what.file = r.data.file;
    const first = t.list.tables[0];
    if (first) choose(0); else { t.busy = false; render(); }
}
function choose(index) { t.at = index; Object.assign(t, fresh()); load(); }

const question = () => {
    const x = t.list.tables[t.at], ask = { ...t.what, table: x.name };
    if (x.schema) ask.schema = x.schema;
    if (t.sort) { ask.sort = t.sort; ask.descending = t.descending; }
    if (t.find) { ask.column = t.column; ask.find = t.find; if (t.value && ['has', 'is'].includes(t.find)) ask.value = t.value; }
    return ask;
};
async function load() {
    const mine = ++asked;
    t.busy = true; t.row = null; t.whole = null; render();
    const r = await POST('/tables/rows', { ...question(), offset: t.offset, limit: LIMIT });
    if (mine !== asked || !t) return;
    t.busy = false; t.err = r.ok ? null : r.error;
    if (r.ok) t.page = r.data;
    render();
    const box = d.querySelector('.tb-scroll'); if (box) box.scrollTop = 0;
}

// One row with its whole values.
async function openRow(index) {
    const mine = ++asked;
    t.row = index; t.whole = t.page.rows[index]; render();
    if (!t.whole.some(c => c && c.length !== undefined && c.text !== undefined)) return;             // nothing was cut
    const r = await POST('/tables/rows', { ...question(), offset: t.offset + index, limit: 1, whole: true });
    if (mine !== asked || !t || t.row !== index) return;
    if (r.ok && r.data.rows[0]) { t.whole = r.data.rows[0]; render(); } else if (!r.ok) toast(r.error, true);
}

function cell(c) {
    if (c === null) return '<span class="tb-none">empty</span>';
    if (c.bytes !== undefined) return `<span class="tb-none">${fmtBytes(c.bytes)} of data</span>`;
    const text = c.text !== undefined ? c.text + '…' : c;
    return text === '' ? '<span class="tb-none">empty text</span>' : esc(text);
}

function head() {
    const many = t.list && t.list.files && t.list.files.length > 1, x = t.list && t.list.tables[t.at], columns = (t.page && t.page.columns) || [];
    const options = (rows, now) => rows.map(([v, l]) => `<option value="${esc(v)}"${String(v) === String(now) ? ' selected' : ''}>${esc(l)}</option>`).join('');
    return `<header class="tb-head"><div><h2 id="dbTablesTitle">${t.row === null ? 'Tables of ' + esc(t.name) : 'One row of ' + esc(title(x))}</h2><p>You can look, but not change anything. ATS writes down who looked at what.</p></div>
            <button class="term-btn" type="button" data-close>Close</button></header>
        ${!t.list || t.row !== null || !t.list.tables.length ? '' : `<div class="tb-bar">
            ${many ? `<label><span>File</span><select class="filter-input" id="tbFile">${options(t.list.files.map(f => [f, f]), t.what.file)}</select></label>` : ''}
            <label><span>Table</span><select class="filter-input" id="tbTable">${options(t.list.tables.map((y, i) => [i, title(y) + (about(y) ? ` (${about(y)})` : '')]), t.at)}</select></label>
            <form id="tbFind" autocomplete="off"><label><span>Show rows where</span><select class="filter-input" id="tbColumn"><option value="">All rows</option>${options(columns.map(c => [c.name, c.name]), t.column || '')}</select></label>
                <span class="tb-cond" ${t.column ? '' : 'hidden'}><select class="filter-input" id="tbHow" aria-label="Condition">${options(FINDS, t.find || 'has')}</select>
                <input class="filter-input" id="tbValue" type="search" aria-label="Value" value="${esc(t.value)}" spellcheck="false" autocapitalize="off"${['empty', 'filled'].includes(t.find) ? ' hidden' : ''}>
                <button class="term-btn" type="submit">Search</button></span></form></div>`}`;
}

function table() {
    const p = t.page;
    if (!p.rows.length) return `<div class="mg-state"><h3>${t.find ? 'No row fits' : t.offset ? 'No more rows' : 'This table is empty'}</h3><p>${t.find ? 'Try another word, or another column.' : t.offset ? 'Rows may have been removed meanwhile.' : 'It has columns, but no rows yet.'}</p></div>`;
    return `<table class="tb-table"><thead><tr>${p.columns.map(c => `<th aria-sort="${t.sort === c.name ? (t.descending ? 'descending' : 'ascending') : 'none'}"><button type="button" data-sort="${esc(c.name)}"${c.binary ? ' disabled' : ''}>${esc(c.name)}${c.key ? '<i title="Part of the key">key</i>' : ''}<small>${esc(c.type || 'any')}</small></button></th>`).join('')}</tr></thead>
        <tbody>${p.rows.map((r, i) => `<tr data-row="${i}" tabindex="0" aria-label="Open row ${t.offset + i + 1}">${r.map(c => `<td>${cell(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function foot() {
    const p = t.page, from = t.offset + 1, to = t.offset + p.rows.length;
    const of = p.total == null ? '' : ` of ${p.exact ? '' : 'about '}${COUNT.format(p.total)}`;
    return `<footer class="tb-foot"><span>${p.rows.length ? `Rows ${COUNT.format(from)} to ${COUNT.format(to)}${of}` : ''}${p.ordered || !p.more ? '' : ', in no fixed order'}</span>
        <span class="tb-pages"><button class="term-btn" type="button" id="tbBack"${t.offset ? '' : ' disabled'}>Back</button><button class="term-btn" type="button" id="tbNext"${p.more ? '' : ' disabled'}>Next</button></span></footer>`;
}

function one() {
    return `<div class="tb-scroll tb-one"><dl>${t.page.columns.map((c, i) => { const v = t.whole[i], text = v && v.text !== undefined ? v.text : v;
        return `<div><dt>${esc(c.name)}<small>${esc(c.type || 'any')}</small></dt><dd><div class="tb-value">${v && v.text !== undefined ? esc(v.text) + `<span class="tb-none"> … ${COUNT.format(v.length)} characters in all</span>` : cell(v)}</div>${typeof text === 'string' && text ? `<button class="mg-link" type="button" data-copy="${i}">Copy</button>` : ''}</dd></div>`; }).join('')}</dl></div>
        <footer class="tb-foot"><span>Row ${COUNT.format(t.offset + t.row + 1)}</span><span class="tb-pages"><button class="term-btn" type="button" id="tbAll">Back to the table</button></span></footer>`;
}

function render() {
    if (!t) return;
    const focus = document.activeElement && d.contains(document.activeElement) ? document.activeElement.id : null;
    const bad = t.err ? `<p class="mg-form-err" role="alert">${esc(t.err)}</p>` : '';
    d.innerHTML = head() + (t.row !== null ? one()
        : !t.list ? `<div class="tb-scroll">${bad || skelRows(6)}</div>`
        : !t.list.tables.length ? '<div class="mg-state"><h3>No tables yet</h3><p>The app has not made any.</p></div>'
        : `<div class="tb-scroll${t.busy ? ' busy' : ''}" aria-busy="${t.busy}">${bad}${t.page ? table() : t.err ? '' : skelRows(8)}</div>${t.page ? foot() : ''}`);
    if (focus && $(focus)) $(focus).focus();
}

d.addEventListener('click', e => {
    const b = e.target.closest('button'), row = e.target.closest('[data-row]');
    if (e.target === d || b && 'close' in b.dataset) { closeDlg(d); return; }
    if (b && b.dataset.sort !== undefined) {
        if (t.sort !== b.dataset.sort) { t.sort = b.dataset.sort; t.descending = false; } else if (!t.descending) t.descending = true; else { t.sort = null; t.descending = false; }
        t.offset = 0; load();
    } else if (b && b.id === 'tbBack') { t.offset = Math.max(0, t.offset - LIMIT); load(); }
    else if (b && b.id === 'tbNext') { t.offset += LIMIT; load(); }
    else if (b && b.id === 'tbAll') { const was = t.row; t.row = null; t.whole = null; render(); d.querySelector(`[data-row="${was}"]`)?.focus(); }
    else if (b && b.dataset.copy !== undefined) { const v = t.whole[+b.dataset.copy]; copyText(v.text !== undefined ? v.text : v); }
    else if (row && !t.busy && !String(getSelection())) openRow(+row.dataset.row);
});
d.addEventListener('keydown', e => { const row = e.target.closest && e.target.closest('[data-row]'); if (row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openRow(+row.dataset.row); } });
d.addEventListener('change', e => {
    if (e.target.id === 'tbTable') choose(+e.target.value);
    else if (e.target.id === 'tbFile') { t.what.file = e.target.value; Object.assign(t, fresh(), { list: null, at: null }); render(); list(); }
    else if (e.target.id === 'tbColumn') {
        const had = t.find; t.column = e.target.value || null;
        if (!t.column) { t.find = null; t.value = ''; }
        d.querySelector('.tb-cond').hidden = !t.column;
        if (!t.column && had) { t.offset = 0; load(); } else if (t.column) $('tbValue').focus();
    } else if (e.target.id === 'tbHow') $('tbValue').hidden = ['empty', 'filled'].includes(e.target.value);
});
d.addEventListener('submit', e => {
    e.preventDefault();
    if (!$('tbColumn').value) return;
    Object.assign(t, { column: $('tbColumn').value, find: $('tbHow').value, value: $('tbValue').value, offset: 0 });
    load();
});
})();
