'use strict';
// Visits and errors of the sites over time, as Cloudflare counted them (visits.py): the "Visits" tab of a service and the list on the Overview.
(() => {
    const RANGES = [['day', '24 hours'], ['week', '7 days'], ['month', '30 days'], ['year', '12 months']], KEY = 'ats.visitsRange';
    const [VISITS, REQUESTS, REFUSED, FAILED] = [0, 1, 2, 3];
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const full = n => n.toLocaleString(), short = n => n < 10000 ? full(n) : new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(n);
    const sum = (bars, i) => bars.reduce((t, b) => t + b[i], 0);
    const plural = (n, one, many) => `${full(n)} ${n === 1 ? one : many}`;
    const share = (part, whole) => { const p = whole ? part / whole * 100 : 0; return p === 0 ? '0%' : p < 0.1 ? 'under 0.1%' : (p < 10 ? p.toFixed(1) : Math.round(p)) + '%'; };
    const range = () => { let r; try { r = localStorage.getItem(KEY); } catch { /* a convenience only */ } return RANGES.some(([k]) => k === r) ? r : 'week'; };
    const S = { name: null, box: null, seq: 0, listSeq: 0, timer: 0 };

    async function ask(path, options, base = '/api/visits') {
        const r = await fetch(base + path, Object.assign({ credentials: 'same-origin', headers: { 'X-Requested-With': 'ats-monitor' } }, options));
        const body = await r.json().catch(() => ({}));
        if (!r.ok || !body.ok) throw new Error(body.error || `The Monitor answered HTTP ${r.status}`);
        return body.data;
    }
    const query = () => `?range=${range()}&offset=${-new Date().getTimezoneOffset() * 60}`;

    const date = (at, options) => new Date(at * 1000).toLocaleString(undefined, options);
    function when(at, span, long) {
        if (span === 'day') return date(at, { hour: '2-digit', minute: '2-digit' });
        if (span === 'year') { const to = date(at + 6 * 86400, { day: 'numeric', month: 'short' }); return long ? `${date(at, { day: 'numeric', month: 'short' })} to ${to}` : date(at, { month: 'short', year: '2-digit' }); }
        return date(at, long ? { weekday: 'short', day: 'numeric', month: 'short' } : { day: 'numeric', month: 'short' });
    }
    /** The axis ends at a round number that the eye can halve. */
    function top(most) {
        if (most <= 4) return 4;
        const unit = 10 ** Math.floor(Math.log10(most));
        return [1, 2, 3, 4, 5, 6, 8, 10].map(x => x * unit).find(x => x >= most && x % 2 === 0) || 10 * unit;
    }

    function ranges(change) {
        const box = el('div', 'vw-seg vs-range'); box.setAttribute('role', 'group'); box.setAttribute('aria-label', 'Time range');
        for (const [key, label] of RANGES) {
            const b = el('button', 'vw-seg-b', label); b.type = 'button'; b.setAttribute('aria-pressed', String(key === range())); if (key === range()) b.classList.add('active');
            b.addEventListener('click', () => {
                try { localStorage.setItem(KEY, key); } catch { /* a convenience only */ }
                for (const other of box.children) { const on = other === b; other.classList.toggle('active', on); other.setAttribute('aria-pressed', String(on)); }
                change();
            });
            box.append(b);
        }
        return box;
    }

    // One series each: two measures this far apart never share an axis.
    function chart(title, data, bars, pick, tone, unit) {
        const fig = el('figure', 'vs-chart'), plot = el('div', 'vs-plot ' + tone), tip = el('div', 'vs-tip'), most = top(Math.max(...bars.map(pick)));
        fig.append(el('figcaption', '', title));
        for (const [share, text] of [[1, short(most)], [0.5, short(most / 2)], [0, '0']]) { const line = el('span', 'vs-grid', text); line.style.bottom = share * 100 + '%'; plot.append(line); }
        const row = el('div', 'vs-bars'), columns = bars.map((bar, i) => {
            const column = el('div', 'vs-col'), mark = el('i'); mark.style.height = pick(bar) ? `max(3px, ${pick(bar) / most * 100}%)` : '0'; column.append(mark);
            column.addEventListener('pointerenter', () => point(i)); column.addEventListener('pointerdown', () => point(i));
            row.append(column); return column;
        });
        row.tabIndex = 0; row.setAttribute('role', 'img');
        row.setAttribute('aria-label', `${title}: ${full(bars.reduce((t, b) => t + pick(b), 0))} in all. The numbers are in the table below; the arrow keys go through the bars.`);
        let at = -1;
        tip.hidden = true;
        function point(i) {
            columns[at]?.classList.remove('on'); at = i;
            if (i < 0) { tip.hidden = true; return; }
            columns[i].classList.add('on');
            tip.replaceChildren(el('b', '', unit(pick(bars[i]), bars[i])), el('span', '', when(data.starts[i], data.range, true)));
            tip.hidden = false;
            const x = columns[i].offsetLeft + columns[i].offsetWidth / 2, half = tip.offsetWidth / 2;
            tip.style.left = Math.min(Math.max(x, half), row.offsetWidth - half) + 'px';
        }
        row.addEventListener('pointerleave', () => point(-1)); row.addEventListener('blur', () => point(-1));
        row.addEventListener('keydown', e => {
            const to = { ArrowLeft: Math.max(0, (at < 0 ? bars.length : at) - 1), ArrowRight: Math.min(bars.length - 1, at + 1), Home: 0, End: bars.length - 1, Escape: -1 }[e.key];
            if (to == null || e.key === 'Escape' && at < 0) return;
            e.preventDefault(); e.stopPropagation(); point(to);
        });
        row.append(tip); plot.append(row);
        const axis = el('div', 'vs-axis'); for (const i of [0, Math.floor((bars.length - 1) / 2), bars.length - 1]) axis.append(el('span', '', when(data.starts[i], data.range)));
        fig.append(plot, axis);
        return fig;
    }

    function tile(label, value, sub, tone) {
        const t = el('div', 'vw-kpi' + (tone ? ' ' + tone : '')); t.append(el('span', 'vw-kpi-l', label), el('span', 'vw-kpi-v', short(value)), el('span', 'vw-kpi-s', sub)); t.children[1].title = full(value); return t;
    }

    /** What stands between the person and the numbers, or null. */
    function missing(source, host, shown) {
        const admin = window.ATS_ME?.admin !== false, box = el('div', 'vs-missing');
        const again = () => {
            const b = el('button', 'term-btn', 'Look again'); b.type = 'button';
            b.addEventListener('click', async () => { b.disabled = true; b.textContent = 'Asking Cloudflare…'; try { await ask('/check', { method: 'POST' }); } catch { /* the page says what is wrong */ } refresh(); });
            return b;
        };
        if (!source.connected) {
            box.append(el('p', '', admin ? `Cloudflare counts the visits. Connect it under Settings, Git, DNS & backups, with a token that also has the permission ${source.permission}.` : 'This Monitor is not connected to Cloudflare, which counts the visits.'));
            return box;
        }
        if (host && source.outside.includes(host)) { box.append(el('p', '', `${host} is in no domain that this Monitor's Cloudflare token covers, so its visits are not known here.`)); return box; }
        const error = host ? source.errors.find(e => host === e.zone || host.endsWith('.' + e.zone)) : source.errors[0];
        if (error?.kind === 'permission') {
            box.append(el('b', '', 'One permission is missing'));
            if (admin) {
                const steps = el('ol');
                for (const text of ['At Cloudflare, open My Profile, API Tokens, and edit the token of this Monitor.', `Add the permission ${source.permission}${source.errors.length > 1 ? '' : ` for ${error.zone}`}, and save. The token itself stays the same.`, 'Come back and press Look again.']) steps.append(el('li', '', text));
                box.append(steps, again());
            } else box.append(el('p', '', 'An administrator has to let this Monitor read the numbers at Cloudflare.'));
            return box;
        }
        // One round that failed says nothing while the numbers are recent: the next one fills them in.
        if (shown && source.at && Date.now() / 1000 - source.at < 7200) return null;
        if (error || source.error) { box.append(el('p', '', error?.text || source.error)); if (admin) box.append(again()); return box; }
        if (!source.at) { box.append(el('p', '', 'The first numbers are on their way. They go back up to 30 days and appear within ten minutes.')); if (admin) box.append(again()); return box; }
        return null;
    }

    function about(data) {
        const box = el('details', 'vs-about'); box.append(el('summary', '', 'What these numbers are'));
        for (const text of ['Cloudflare counts every request on its way to the site. Nothing is added to the site, and no name or address of a visitor is kept here.',
            'A visit is someone who comes from another site or types the address. It is not a number of different people, and search engines and bots are in it.',
            'Errors are answers of 500 and up: the site failed, or Cloudflare could not reach it. Refused are answers from 400 to 499, such as a page that does not exist.',
            'Who opens the site at home without going through Cloudflare is not counted. On a busy site Cloudflare estimates from a sample.']) box.append(el('p', '', text));
        if (data.since) box.append(el('p', '', `Counted since ${date(data.since, { day: 'numeric', month: 'long', year: 'numeric' })}. Last read ${date(data.source.at, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}.`));
        return box;
    }

    /** Its pages are failing right now (error_alerts.py). */
    function failingNow(f) {
        if (!f) return null;
        const box = el('div', 'vs-failing'); box.setAttribute('role', 'status');
        box.append(el('b', '', f.down ? 'This site is down' : 'Pages of this site are failing'), el('p', '', f.text));
        const mins = Math.max(1, Math.round(Date.now() / 60000 - f.since / 60));
        box.append(el('small', '', `Since ${date(f.since, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}${mins < 120 ? ` (${plural(mins, 'minute', 'minutes')})` : ''}. The Logs tab may show why.`));
        return box;
    }

    // ── the tab of a service ──────────────────────────────────────────────────
    function draw(data) {
        const box = S.box, site = data?.sites[0], parts = [];
        const head = el('div', 'vs-head'); head.append(el('h3', '', 'Visits'), ranges(load)); parts.push(head);
        const body = el('div', 'vs-body'); body.id = 'vsBody'; parts.push(body);
        box.replaceChildren(...parts);
        fill(body, data, site);
    }
    function fill(body, data, site) {
        body.classList.remove('busy');
        if (!data) { body.replaceChildren(el('p', 'mg-muted', 'Visits are shown by a Monitor in control mode.')); return; }
        const bars = site?.bars, why = missing(data.source, site?.host, bars?.some(b => b[REQUESTS]));
        if (!site) { body.replaceChildren(!data.source.connected && why || el('p', 'mg-muted', 'No numbers for this service. It has no address of its own yet, or it is a test copy. A new site shows up within the hour.')); return; }
        if (why && !bars.some(b => b[REQUESTS])) { body.replaceChildren(why); return; }
        const visits = sum(bars, VISITS), requests = sum(bars, REQUESTS), refused = sum(bars, REFUSED), failed = sum(bars, FAILED);
        const tiles = el('div', 'vw-kpis vs-tiles');
        tiles.append(tile('Visits', visits, 'people and bots'), tile('Requests', requests, 'pages, pictures, all'), tile('Errors', failed, share(failed, requests) + ' of requests', failed ? 'bad' : ''), tile('Refused', refused, share(refused, requests) + ' of requests'));
        const table = el('details', 'vs-table'); table.append(el('summary', '', 'Show as a table'));
        table.addEventListener('toggle', () => {
            if (!table.open || table.querySelector('table')) return;
            const wrap = el('div', 'mg-tablewrap'), t = el('table', 'mg-mini'), line = (cells, tag) => { const tr = el('tr'); for (const c of cells) tr.append(el(tag, '', c)); return tr; }, tb = el('tbody'), th = el('thead');
            th.append(line([data.range === 'day' ? 'Hour' : data.range === 'year' ? 'Week' : 'Day', 'Visits', 'Requests', 'Errors', 'Refused'], 'th'));
            for (let i = bars.length - 1; i >= 0; i--) tb.append(line([when(data.starts[i], data.range, true), full(bars[i][VISITS]), full(bars[i][REQUESTS]), full(bars[i][FAILED]), full(bars[i][REFUSED])], 'td'));
            t.append(th, tb); wrap.append(t); table.append(wrap);
        });
        body.replaceChildren(...[why, failingNow(S.failing), tiles, chart('Visits', data, bars, b => b[VISITS], 'plain', n => plural(n, 'visit', 'visits')),
            failed ? chart('Errors', data, bars, b => b[FAILED], 'bad', (n, b) => `${plural(n, 'error', 'errors')}, ${share(n, b[REQUESTS])}`) : el('p', 'vs-none', 'No errors in this time.'), table, about(data)].filter(Boolean));
    }
    async function load() {
        const seq = ++S.seq, body = S.box.querySelector('#vsBody'); body?.classList.add('busy');
        try {
            const server = await window.atsServerReady.catch(() => null), data = server ? await ask(`/${encodeURIComponent(server.id)}/${encodeURIComponent(S.name)}${query()}`) : null;
            const failing = server ? (await ask('', null, '/api/error-alerts').catch(() => null))?.failing.find(f => f.server === server.id && f.service === S.name) : null;
            if (seq !== S.seq || !S.box.isConnected) return;
            S.failing = failing;
            body ? fill(body, data, data?.sites[0]) : draw(data);
        } catch (error) { if (seq === S.seq && S.box.isConnected) (body || S.box).replaceChildren(el('p', 'mg-note bad', error.message)); body?.classList.remove('busy'); }
    }

    // ── the list on the Overview ──────────────────────────────────────────────
    const card = document.getElementById('ovVisits');
    let all = false;
    async function list() {
        if (!card) return;
        clearTimeout(S.timer); S.timer = setTimeout(list, 300000);
        if (document.hidden || !document.getElementById('tab-overview').classList.contains('active')) return;
        const seq = ++S.listSeq, rows = card.querySelector('.vs-rows'); rows?.classList.add('busy');
        let data, here = null;
        try { here = (await window.atsServerReady.catch(() => null))?.id; data = await ask(query()); } catch { rows?.classList.remove('busy'); return; }
        if (seq !== S.listSeq) return;
        if (!data?.source.connected || !data.sites.length && !data.source.errors.length) { card.hidden = true; return; }
        if (!card.childElementCount) { const head = el('div', 'vw-head vs-head'); head.append(el('h2', 'vw-h', 'Visits'), ranges(list)); card.append(head, el('div', 'vs-rows')); }
        const sites = new Map();                     // a site that runs on several servers is one site
        for (const s of data.sites) { const known = sites.get(s.host); if (!known) sites.set(s.host, Object.assign({ servers: [s.server] }, s)); else { known.servers.push(s.server); if (s.server === here) Object.assign(known, { service: s.service, server: s.server }); } }
        const many = new Set(data.sites.map(s => s.server)).size > 1, sorted = [...sites.values()].sort((a, b) => sum(b.bars, VISITS) - sum(a.bars, VISITS) || a.host.localeCompare(b.host));
        const out = [], why = missing(data.source, null, sorted.some(s => s.bars.some(b => b[REQUESTS]))); if (why) out.push(why);
        if (sorted.some(s => s.bars.some(b => b[REQUESTS]))) {
            const table = el('div', 'vs-list');
            for (const s of all ? sorted : sorted.slice(0, 6)) {
                const open = s.servers.includes(here), row = el(open ? 'button' : 'div', 'vs-row'), visits = sum(s.bars, VISITS), failed = sum(s.bars, FAILED), most = Math.max(1, ...s.bars.map(b => b[VISITS]));
                if (open) { row.type = 'button'; row.addEventListener('click', () => { document.querySelector('.nav-link[data-tab="manage"]')?.click(); window.openPanel(s.service, 'visits'); }); }
                const name = el('span', 'vs-name'); name.append(el('b', '', s.service), el('small', '', s.host + (many ? ` · ${s.servers.length > 1 ? s.servers.length + ' servers' : s.server_name}` : '')));
                const spark = el('span', 'vs-spark'); spark.setAttribute('aria-hidden', 'true'); for (const b of s.bars) { const i = el('i'); i.style.height = b[VISITS] ? `max(2px, ${b[VISITS] / most * 100}%)` : '0'; spark.append(i); }
                const errors = el('span', 'vs-num' + (failed ? ' bad' : '')); errors.append(el('b', '', short(failed)), el('small', '', failed === 1 ? 'error' : 'errors'));
                const number = el('span', 'vs-num'); number.append(el('b', '', short(visits)), el('small', '', visits === 1 ? 'visit' : 'visits'));
                row.append(name, spark, number, errors); table.append(row);
            }
            out.push(table);
            if (sorted.length > 6) { const more = el('button', 'mg-link', all ? 'Show fewer' : `Show all ${sorted.length} sites`); more.type = 'button'; more.addEventListener('click', () => { all = !all; list(); }); out.push(more); }
            out.push(about(data));
        } else if (!why) out.push(el('p', 'vw-muted', 'No visits in this time.'));
        const target = card.querySelector('.vs-rows'), wasOpen = target.querySelector('.vs-about')?.open;
        target.classList.remove('busy'); target.replaceChildren(...out); if (wasOpen && target.querySelector('.vs-about')) target.querySelector('.vs-about').open = true;
        card.hidden = false;
    }
    function refresh() { if (S.box?.isConnected && S.box.offsetParent) load(); list(); }

    window.atsVisits = { open(box, name) { S.box = box; S.name = name; load(); } };
    document.querySelectorAll('[data-tab="overview"]').forEach(b => b.addEventListener('click', () => setTimeout(list)));
    document.addEventListener('visibilitychange', () => { if (!document.hidden) list(); });
    list();
})();
