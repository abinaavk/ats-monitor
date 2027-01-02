// The service worker, and Settings → This device: install ATS Monitor on this device, or see that it is installed.
(() => {
    'use strict';
    if ('serviceWorker' in navigator && window.isSecureContext) {
        navigator.serviceWorker.register('/sw.js', {updateViaCache: 'none'}).catch(() => {});
    }
    const $ = id => document.getElementById(id);
    const card = $('pwaCard');
    if (!card) return;
    const KEY = 'ats.appInstalled';
    const standalone = () => matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: window-controls-overlay)').matches || navigator.standalone === true;
    const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const remembered = () => { try { return localStorage.getItem(KEY) === '1'; } catch { return false; } };
    const remember = on => { try { on ? localStorage.setItem(KEY, '1') : localStorage.removeItem(KEY); } catch { /* a convenience only */ } };
    let prompt = null;

    function render() {
        const steps = $('pwaSteps'), button = $('pwaInstallButton');
        let state, status, list = [];
        if (standalone()) { state = 'installed'; status = 'You are using the installed app.'; }
        else if (prompt) { state = 'available'; status = 'Not installed on this device yet.'; }
        else if (remembered()) { state = 'installed'; status = 'Installed from this browser. Open it from your home screen, dock or app list.'; }
        else if (ios) {
            state = 'manual'; status = 'Safari installs it from the Share menu:';
            list = ['Tap the Share button (the square with an arrow).', 'Choose Add to Home Screen.', 'Tap Add.'];
        } else if (!window.isSecureContext) { state = 'unavailable'; status = 'Installing needs the HTTPS address of this Monitor.'; }
        else {
            state = 'manual'; status = 'This browser offers no install button right now. If ATS Monitor is not installed yet:';
            list = ['Chrome or Edge: the install icon at the right of the address bar, or menu → Install ATS Monitor (or Apps → Install).',
                    'Android: menu ⋮ → Install app (or Add to Home screen).', 'Firefox on a computer cannot install web apps; use Chrome, Edge or Safari.'];
        }
        card.dataset.state = state;
        $('pwaStatus').textContent = status;
        $('pwaInstalledBadge').hidden = state !== 'installed';
        button.hidden = state !== 'available';
        steps.replaceChildren(...list.map(text => { const li = document.createElement('li'); li.textContent = text; return li; }));
        steps.hidden = !list.length;
        const nav = $('stAppNavState');
        if (nav) nav.textContent = state === 'installed' ? 'Theme. The app is installed' : 'Theme, and the app';
    }

    addEventListener('beforeinstallprompt', event => {
        event.preventDefault();          // no browser banner: installing is offered in Settings → This device
        prompt = event;
        remember(false);                 // the browser only offers this when the app is not installed
        render();
    });
    addEventListener('appinstalled', () => { prompt = null; remember(true); render(); });
    $('pwaInstallButton').addEventListener('click', async () => {
        const pending = prompt;
        if (!pending) return;
        $('pwaInstallButton').disabled = true;
        try {
            await pending.prompt();
            const choice = await pending.userChoice;
            if (choice && choice.outcome === 'accepted') { prompt = null; remember(true); }
        } catch { /* the browser refused to show it */ }
        $('pwaInstallButton').disabled = false;
        render();
    });
    matchMedia('(display-mode: standalone)').addEventListener?.('change', render);
    try { sessionStorage.removeItem('pwa-dismissed'); } catch { /* the old banner's choice */ }
    render();
})();
