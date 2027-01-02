'use strict';
// After every change the page shows the new state by itself. Every request goes through here, so no page has to think of it:
//   1. An answer that was asked for before a change was done is never shown. It is asked for again.
//   2. The open page is read again after a change, and once more when what was started had time to start. The other pages are read anew
//      when they are opened.
//   3. A change that goes on as a job of a server (docs/jobs.md) counts when that job is over.
//   4. A page of an earlier version of the Monitor loads itself again, or offers it while something is open or half typed.
(() => {
    const ask = window.fetch.bind(window), SOON = 250, LATER = 4000;
    // Sent with POST, and change nothing that a page shows.
    const ONLY_LOOKS = /^\/api\/(manage\/(tables\/|repo\/inspect$|cloudflare\/accounts\/check$|cloudflare\/dns\/check$)|github\/(connect|poll)$|fleet\/refresh$|ai-sessions\/send$|alerts\/test$|mappings\/.+\/test$)/;
    const ASIDE = /^\/api\/(auth\/|settings$|host$|manage\/jobs|ai-access\/pending$|keys\/waiting$|manage\/operations$|servers\/[^/]+\/health$)/;       // asked for all the time, whatever the page
    let done = 0, asked = 0, soon = 0, later = 0;
    const read = {}, followed = new Set();

    function changed() {
        done++; asked = 0;
        clearTimeout(soon); clearTimeout(later);
        soon = setTimeout(show, SOON); later = setTimeout(() => show(true), LATER);
    }
    let missed = false;
    const show = again => {
        missed = document.hidden;
        if (missed) return;
        hold(document.activeElement);
        document.dispatchEvent(new CustomEvent('ats-changed', { detail: { again: again === true, asked } }));
    };
    // Whoever works with the keyboard goes on where they were: when the part of Settings they are in is drawn anew, its twin gets the focus.
    const called = el => el.id || el.getAttribute('aria-label') || el.name || el.textContent.trim();
    function hold(el) {
        const part = el?.closest?.('#tab-settings section, #tab-settings .st-panel');
        if (!part || !called(el)) return;
        const name = called(el), tag = el.tagName, watch = new MutationObserver(() => {
            if (el.isConnected) return;
            if (document.activeElement && document.activeElement !== document.body) { watch.disconnect(); return; }
            const twin = [...part.querySelectorAll(tag)].find(x => called(x) === name && x.offsetParent);
            if (twin) { watch.disconnect(); twin.focus({ preventScroll: true }); }
        });
        watch.observe(part, { childList: true, subtree: true });
        setTimeout(() => watch.disconnect(), 5000);
    }
    document.addEventListener('visibilitychange', () => { if (missed) show(); });
    // What somebody typed and did not send yet, or has to copy because it is shown only once (data-keep): nothing draws over it.
    const edited = new Set();
    document.addEventListener('input', event => { if (event.target.matches('input:not([type=checkbox], [type=radio], [type=range]), textarea')) edited.add(event.target); }, true);
    document.addEventListener('submit', event => { for (const field of edited) if (event.target.contains(field)) edited.delete(field); }, true);
    const typed = (inside = document) => [...inside.querySelectorAll('[data-keep]')].some(box => box.offsetParent) || [...edited].some(field => field.isConnected ? field.value && field.offsetParent && inside.contains(field) : !edited.delete(field));

    // A page calls read(name) when it starts to ask for everything it shows, and due(name) to hear whether something changed since.
    window.atsFresh = { changed, typed, read: name => { read[name] = done; }, due: name => (read[name] || 0) < done };

    const json = async response => (response.headers.get('Content-Type') || '').includes('json') ? response.clone().json().catch(() => null) : null;
    async function follow(id, target) {
        if (!id || followed.has(id)) return;
        followed.add(id);
        for (let pause = 1500; ; pause = Math.min(pause * 1.3, 10000)) {
            await new Promise(resolve => setTimeout(resolve, pause));
            if (window.mgKit?.follows(id)) return;                            // manage.js looks at it already, and says when it is over
            const reply = await ask('/api/manage/jobs/' + encodeURIComponent(id), { credentials: 'same-origin', headers: target ? { 'X-ATS-Target': target } : {} }).catch(() => null);
            const job = reply && (await json(reply));
            if (reply && reply.status < 500 && !(job?.ok && window.mgKit?.UNFINISHED.includes(job.data.status))) { changed(); return; }
        }
    }

    window.fetch = async (input, options = {}) => {
        const request = input instanceof Request ? input : null, url = new URL(request ? request.url : input, location.href);
        if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) return ask(input, options);
        if ((options.method || request?.method || 'GET').toUpperCase() === 'GET') {
            if (!ASIDE.test(url.pathname)) asked++;
            for (let turn = 0; ; turn++) {
                const before = done, reply = await ask(request ? request.clone() : input, options);
                if (before === done || turn === 2) { version(reply); return reply; }
                reply.body?.cancel().catch(() => {});
            }
        }
        const reply = await ask(input, options);
        if (!ONLY_LOOKS.test(url.pathname) && (reply.ok || reply.status >= 500)) {
            const said = await json(reply), job = said?.data?.pending ? said.data : said?.pending ? said.result : null;
            if (job) follow(job.job_id, /^\/api\/servers\/([^/]+)\//.exec(url.pathname)?.[1] || new Headers(options.headers || request?.headers).get('X-ATS-Target'));
            changed();
        }
        return reply;
    };

    // ── a newer version of the Monitor ───────────────────────────────────────
    const mine = document.documentElement.dataset.version, bar = document.getElementById('newVersion');
    const inUse = () => !!document.querySelector('dialog[open]') || document.body.dataset.tab === 'terminal' || typed();
    function version(reply) {
        const theirs = reply.headers.get('X-Monitor-Version');
        if (!mine || !theirs || theirs === mine || !bar.hidden) return;
        let tried = null;
        try { tried = sessionStorage.getItem('ats.version'); sessionStorage.setItem('ats.version', theirs); } catch { /* then it only offers */ tried = theirs; }
        if (tried !== theirs && !inUse()) { location.reload(); return; }      // once for each version, so that it can never go round
        bar.hidden = false;
    }
    document.getElementById('newVersionLoad').addEventListener('click', () => location.reload());
})();
