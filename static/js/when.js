'use strict';
// Every time and date on every page is written here, so that all of them read the same: "2 Jan, 6:57 PM". tests/test_look.py
// fails when another script formats one itself. It takes what the servers send: seconds or milliseconds since 1970, a time with its
// zone, or SQLite's "2026-12-10 11:40:36", which is UTC without saying so.
window.atsWhen = (() => {
    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'], two = n => String(n).padStart(2, '0');

    // The moment it means, or null.
    function read(value) {
        if (value == null || value === '') return null;
        if (value instanceof Date) return isNaN(value) ? null : value;
        const text = String(value).trim();
        const d = typeof value === 'number' || /^\d{9,}(\.\d+)?$/.test(text) ? new Date(+value < 1e11 ? value * 1000 : +value)
            : new Date(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(text) ? text.replace(' ', 'T') + 'Z' : text);
        return isNaN(d) ? null : d;
    }
    const say = write => value => { const d = read(value); return d ? write(d) : value ? String(value) : '—'; };
    const thisYear = d => d.getFullYear() === new Date().getFullYear();
    // 6:57 PM. The space in it does not break, so that it never stands on two lines.
    const time = say(d => `${d.getHours() % 12 || 12}:${two(d.getMinutes())}\u00a0${d.getHours() < 12 ? 'AM' : 'PM'}`);
    const seconds = say(d => `${d.getHours() % 12 || 12}:${two(d.getMinutes())}:${two(d.getSeconds())}\u00a0${d.getHours() < 12 ? 'AM' : 'PM'}`);
    const date = say(d => `${d.getDate()} ${MONTHS[d.getMonth()]}${thisYear(d) ? '' : ' ' + d.getFullYear()}`);          // 2 Jan, and its year when it is another one
    const full = say(d => `${date(d)}, ${time(d)}`);                                                            // 2 Jan, 6:57 PM
    const month = say(d => `${LONG[d.getMonth()]}${thisYear(d) ? '' : ' ' + d.getFullYear()}`);
    const weekday = say(d => DAYS[d.getDay()]);
    // The heading over what happened on one day.
    const day = say(d => {
        const from = new Date(), that = new Date(d); from.setHours(0, 0, 0, 0); that.setHours(0, 0, 0, 0);
        const gone = Math.round((from - that) / 86400000);
        return gone === 0 ? 'Today' : gone === 1 ? 'Yesterday' : `${DAYS[d.getDay()]}, ${date(d)}`;
    });
    function ago(value) {
        const d = read(value);
        if (!d) return value ? String(value) : 'never';
        const s = Math.max(0, Math.round((Date.now() - d) / 1000));
        return s < 45 ? 'just now' : s < 3600 ? Math.max(1, Math.round(s / 60)) + 'm ago' : s < 86400 ? Math.round(s / 3600) + 'h ago' : s < 86400 * 30 ? Math.round(s / 86400) + 'd ago' : date(d);
    }
    return { read, time, seconds, date, full, month, weekday, day, ago, short: d => MONTHS[d.getMonth()] };
})();
