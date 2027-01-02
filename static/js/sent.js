'use strict';
// Activity → Alerts → "Sent to you": every alert this Monitor sent, newest first (phone_alerts.py, GET /api/alerts/sent). It is the list
// the Android app reads, and every alert that went to ntfy, Telegram or the webhook is on it too. "Open now" is the list of today's
// problems that was always there (manage.js). Administrators only; for anybody else the switch is not shown.
(() => {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    const LEVEL = { down: ['bad', 'Down'], warn: ['warn', 'Warning'], recovered: ['ok', 'Fixed'], info: ['muted', 'Information'] };
    const S = { rows: [], more: false, seq: 0, shown: false, busy: false };

    async function ask(query) {
        const r = await fetch('/api/alerts/sent' + query, { credentials: 'same-origin', headers: { 'X-Requested-With': 'ats-monitor' } });
        const body = await r.json().catch(() => ({}));
        if (!r.ok || !body.ok) throw new Error(body.error || `The Monitor answered HTTP ${r.status}`);
        return body;
    }

    function draw() {
        const list = $('alList'), level = $('alLevel').value;
        if (!S.rows.length) {
            list.innerHTML = `<div class="vw-events"><div class="vw-empty"><b>${level ? 'Nothing at this level' : 'No alerts sent yet'}</b>${level
                ? 'Choose another level, or all of them.' : 'When a server goes down, a backup fails or a site needs a look, the message you get is listed here as well.'}</div></div>`;
        } else {
            const groups = [];
            for (const a of S.rows) {
                const day = atsWhen.day(a.at);
                if (!groups.length || groups[groups.length - 1][0] !== day) groups.push([day, []]);
                groups[groups.length - 1][1].push(a);
            }
            list.innerHTML = groups.map(([day, items]) => `<div class="vw-day">${esc(day)}</div><div class="vw-events">${items.map(a => {
                const [tone, word] = LEVEL[a.level] || LEVEL.info;
                return `<div class="vw-ev al-ev"><span class="vw-ev-t" title="${esc(atsWhen.full(a.at))}">${esc(atsWhen.time(a.at))}</span>
                    <span class="vw-dot ${tone}" aria-hidden="true"></span><span class="vw-ev-a${tone === 'bad' ? ' bad' : ''}">${esc(a.title)}</span>
                    <span class="vw-ev-s">${esc(word)}</span><span class="vw-ev-d">${esc(a.message)}</span></div>`;
            }).join('')}</div>`).join('');
        }
        $('alMore').hidden = !S.more;
    }

    async function load(older) {
        const seq = ++S.seq, level = $('alLevel').value;
        const query = '?' + new URLSearchParams(Object.assign(level ? { level } : {}, older && S.rows.length ? { before: S.rows[S.rows.length - 1].id } : {}));
        if (!older) $('alList').innerHTML = '<div class="vw-row skel-card"><div class="skel skel-full"></div></div><div class="vw-row skel-card"><div class="skel skel-half"></div></div>';
        $('alMore').disabled = true;
        try {
            const body = await ask(query);
            if (seq !== S.seq) return;
            if (!body.data) {                          // this Monitor watches no servers, so it sends no alerts of its own
                $('alList').innerHTML = `<div class="mg-note">This Monitor does not watch your servers, so it sends no alerts itself. ${esc(body.why || '')}</div>`;
                $('alMore').hidden = true; $('alKeep').textContent = '';
                return;
            }
            S.rows = older ? S.rows.concat(body.data.alerts) : body.data.alerts;
            S.more = body.data.more;
            $('alKeep').textContent = `Kept ${body.data.kept_days} days, at most ${body.data.kept_rows}.`;
            draw();
        } catch (error) {
            if (seq !== S.seq) return;
            if (older) { $('alMore').disabled = false; window.mgKit?.toast?.(error.message, true); return; }
            $('alList').innerHTML = `<div class="mg-note bad" role="alert">${esc(error.message)} <button type="button" class="mg-link" id="alRetry">Try again</button></div>`;
        } finally {
            if (seq === S.seq) $('alMore').disabled = false;
        }
    }

    function choose(which) {
        const sent = which === 'sent';
        for (const b of $('alWhich').querySelectorAll('[data-al]')) { const on = b.dataset.al === which; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); }
        $('actAlerts').hidden = sent; $('actSent').hidden = !sent; $('alLevel').hidden = !sent;
        if (sent && !S.shown) { S.shown = true; load(false); }
        try { sessionStorage.setItem('ats.alertsWhich', which); } catch { /* a convenience only */ }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('alWhich')) return;
        $('alWhich').addEventListener('click', e => { const b = e.target.closest('[data-al]'); if (b) choose(b.dataset.al); });
        $('alLevel').addEventListener('change', () => load(false));
        $('alMore').addEventListener('click', () => load(true));
        $('actSent').addEventListener('click', e => { if (e.target.closest('#alRetry')) load(false); });
        let saved = null;
        try { saved = sessionStorage.getItem('ats.alertsWhich'); } catch { /* a convenience only */ }
        if (saved === 'sent' && !document.body.classList.contains('limited')) choose('sent');
    });
})();
