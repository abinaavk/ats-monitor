'use strict';
// What only a Monitor in control mode can do (docs/docker.md). A Monitor that runs as a service on one of its servers says so once on a page, in the
// place of what it cannot show, with the way to turn it on. Its answers carry the code "unsupported".
(() => {
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const STEPS = [
        ['Update ATS on every server first, in Settings, Servers. Then connect to the server of this Monitor over SSH, not in its own terminal.'],
        ['Get the files and make a backup of that server. Copy the backup somewhere else.', () => 'sudo git clone https://github.com/abinaavk/ats-monitor /opt/ats-monitor-docker\ncd /opt/ats-monitor-docker\nsudo python3 docker/server.py backup'],
        ['Look whether it can work, and try it beside this one. Nothing changes yet.', address => `sudo python3 docker/move.py look --url ${address}\nsudo python3 docker/move.py try --url ${address}`],
        ['Switch to it. Your password, people, servers and keys move along, and your sites keep running.', () => 'sudo python3 docker/move.py switch'],
        ['Let the ATS on that server join, so that this Monitor manages it like the others.', () => 'sudo python3 docker/move.py join'],
        ['Until you remove the old one, this brings it back.', () => 'sudo python3 docker/move.py back']];

    function note(what) {
        const box = el('section', 'st-card needs-control'), how = el('details'), steps = el('ol', 'st-steps');
        box.setAttribute('aria-label', 'Needs control mode');
        how.append(el('summary', '', 'How to turn it on'), steps);
        for (const [text, command] of STEPS) {
            const li = el('li'); li.append(el('p', '', text));
            if (command) {
                const row = el('div', 'srv-cmd'), line = command(location.origin), copy = el('button', 'term-btn', 'Copy');
                copy.type = 'button'; copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(line); copy.textContent = 'Copied'; setTimeout(() => { copy.textContent = 'Copy'; }, 2000); } catch { getSelection().selectAllChildren(row.firstChild); } });
                row.append(el('code', '', line), copy); li.append(row);
            }
            steps.append(li);
        }
        box.append(el('h3', '', `${what} control mode`), el('p', '', 'This Monitor runs as a service on one of your servers. In control mode it runs in a container of its own and manages every server from there.'), how);
        return box;
    }
    /** Puts the note at the top of a section of Settings, or takes it away. `hides` is what cannot be used without control mode. */
    function show(section, needed, what, hides = []) {
        const panel = document.getElementById('st-' + section), old = panel.querySelector('.needs-control');
        for (const id of hides) document.getElementById(id).hidden = needed;
        panel.classList.toggle('without-control', needed);
        if (!needed) old?.remove(); else if (!old) panel.querySelector('.st-heading').after(note(what));
    }
    window.atsControl = { show, note, missing: error => error.code === 'unsupported' };
})();
