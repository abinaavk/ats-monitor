'use strict';
(() => {
const $ = id => document.getElementById(id);
let settings = null, devices = [], loadedAt = 0, pending = null, busy = false, returnFocus = null;
const when = value => value ? atsWhen.full(value) : 'Unavailable';
const trusted = device => device.trusted_until && device.trusted_until > Date.now()/1000 && !device.revoked_at;
let session = null;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
function sessionText() {
    if (!session) return 'Session details are unavailable right now.';
    if (session.trusted) return `Trusted device: this browser stays signed in until ${atsWhen.full(session.expires_at)}.`;
    const minutes = Math.max(0, Math.round((session.expires_at*1000 - Date.now())/60000));
    return `Standard session: you will be signed out in ${plural(minutes, 'minute')}. Active use does not extend it.`;
}
function showSession() {
    $('stSecSession').textContent = sessionText();
    $('stPolicyTrusted').classList.toggle('is-current', !!session?.trusted);
    $('stPolicyStandard').classList.toggle('is-current', !!session && !session.trusted);
}
const narrow = matchMedia('(max-width: 900px)');
// one place at a time: beside the pages, or in Settings, Account on a trusted device and on a phone, whose top bar has no room for it
function showSignOut() {
    if (typeof session?.trusted !== 'boolean') return;
    $('hdrSignOut').hidden = session.trusted; $('stSignOut').hidden = !session.trusted && !narrow.matches;
}
narrow.addEventListener('change', showSignOut);
async function refreshSession() {
    try { const response = await fetch('/api/auth/status',{credentials:'same-origin'}); if (response.status===401) { window.atsToLogin(); return; }
          if (!response.ok) return;
          session = await response.json(); } catch (_) { /* keep the last known state */ }
    showSignOut();
    showSession();
}
function message(text, error=false) { $('stMessage').textContent=text; $('stMessage').classList.toggle('error',error); }
async function api(path, options={}) {
    const response = await fetch(path,{credentials:'same-origin',...options});
    const result = await response.json().catch(()=>({error:'Invalid server response'}));
    if (response.status===401) { window.atsToLogin(); throw new Error('Sign in again to continue.'); }
    if (!response.ok) throw new Error(result.error || 'Unable to save. Try again.');
    return result;
}
// Every part of Settings writes to this line (say() in each file). It goes away by itself, an error later, or when it is pressed.
let clearing = null;
new MutationObserver(() => {
    clearTimeout(clearing);
    if ($('stMessage').textContent) clearing = setTimeout(() => message(''), $('stMessage').classList.contains('error') ? 20000 : 8000);
}).observe($('stMessage'), { childList: true, characterData: true, subtree: true });
$('stMessage').addEventListener('click', () => message(''));
// Up to 1200px wide (phones, tablets, small windows) Settings is a list first, and a section opens over it with a way back. Wider, both are side by side.
const small = matchMedia('(max-width:1200px)'), layout = $('stLayout'), LIST = '#settings';
function remember(name) { try { name ? sessionStorage.setItem('ats.settingsSection', name) : sessionStorage.removeItem('ats.settingsSection'); } catch(_) { /* a convenience only */ } }
function showList() {
    layout.dataset.view = 'list';
    if (!small.matches) return;
    message(''); remember(null);
    try { history.replaceState(null, '', LIST); } catch(_) { /* a convenience only */ }
}
// Some parts share a page of the menu, with a bar on top that goes from one to the next (#stBar). What was a page of its own still opens by its old link.
const MOVED = { security: 'devices', app: 'appearance' };
const limited = document.body.classList.contains('limited'), mine = button => !(limited && button.hasAttribute('data-admin'));
const members = page => [...document.querySelectorAll(`#stBar [data-of="${page}"]`)].filter(mine);
const lastOf = {};                                         // the part of a page that was open last opens again
function showBar(name) {
    const here = document.querySelector(`#stBar [data-settings="${name}"]`), page = here?.dataset.of, parts = page ? members(page) : [];
    $('stBar').hidden = parts.length < 2;
    document.querySelectorAll('#stBar [data-settings]').forEach(button => { button.hidden = !parts.includes(button); });
    document.querySelectorAll('#stNavList [data-page]').forEach(button => {
        const on = button.dataset.page === page;
        button.classList.toggle('active', on);
        if (on) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
    });
    if (page) lastOf[page] = name;
}
const openPage = page => { const parts = members(page), last = parts.find(b => b.dataset.settings === lastOf[page]) || parts[0]; if (last) section(last.dataset.settings); };
function section(name, again = false) {          // again: the page was loaded anew at this section, which its history has already
    name = MOVED[name] || name;
    const fromList = !again && small.matches && layout.dataset.view === 'list' && location.hash === LIST, overList = fromList || again || !!history.state?.list;
    layout.dataset.view = 'section';
    document.querySelectorAll('[data-settings]').forEach(button=>{
        const on=button.dataset.settings===name;
        button.classList.toggle('active',on);
        if(on) button.setAttribute('aria-current','page'); else button.removeAttribute('aria-current');
        $('st-'+button.dataset.settings).hidden=!on;
        if(on && button.closest('.st-nav')) { const nav=button.closest('.st-nav'), away=button.offsetTop+button.offsetHeight-nav.clientHeight; if(nav.scrollHeight>nav.clientHeight) nav.scrollTop=Math.max(0,away+12); }     // a list longer than the screen shows the one that is open
    });
    showBar(name);
    message('');
    try { history[fromList ? 'pushState' : 'replaceState'](overList ? { list: true } : null, '', '#settings/'+name); } catch(_) { /* a convenience only */ }     // the phone's Back goes back to the list
    remember(name);     // every way of reaching a section passes through here
    fill(name);
}
// What a section shows, read again: when it is opened, and by the one refresh button at the top of the page.
function fill(name) {
    if(name==='devices') loadDevices();
    if(name==='general') loadHost();
    if(name==='servers' || name==='alerts') window.atsServers?.refresh?.();
    if(name==='backups') { window.atsIntegrations?.loadBackups(); window.atsServers?.refresh?.(); }
    if(name==='account' || name==='devices') refreshSession();
    if(name==='ai') { window.atsAiAccess?.load(); window.atsIntegrations?.loadAiRules(); }
    if(name==='people') window.atsPeople?.load();
    if(name==='move') window.atsMoves?.load();
    if(name==='api') window.atsApi?.load();
    if(name==='integrations') window.atsIntegrations?.load();
    if(name==='balance') window.atsBalance?.load();
    if(name==='copies') window.atsCopies?.load();
}
const current = () => document.querySelector('#tab-settings [data-settings].active')?.dataset.settings || 'servers';
// The answer a section is drawn from. One with several lists has none here.
const LISTS = { general: '/api/manage/settings', servers: '/api/servers', alerts: '/api/servers', account: '/api/settings/devices', devices: '/api/settings/devices', people: '/api/accounts',
    ai: '/api/ai-access', api: '/api/keys', move: '/api/moves', balance: '/api/balance', copies: '/api/copies' };
window.settingsList = () => LISTS[current()];
let hostLoadedAt = 0;
window.fetchSettings = async function(force=false, auto=false) {       // auto: nobody pressed the button, so what is half typed stays
    // This server's figures are read when they are first shown, not at page load.
    if(force) { if(!auto || !window.atsFresh.typed($('st-'+current()))) fill(current()); }
    else if(!$('st-general').hidden && Date.now()-hostLoadedAt>60000) loadHost();
    refreshSession();
    if(!devices.length && !$('stDevices').getAttribute('aria-busy')) loadDevices();
    if(!force && settings && Date.now()-loadedAt<30000) { if (typeof stamp === 'function') stamp(); return; }
    try {
        settings=await api('/api/settings'); loadedAt=Date.now();
        if (typeof stamp === 'function') stamp();
        if(document.activeElement!==$('stDisplayName')) $('stDisplayName').value=settings.profile.display_name;
        $('stAvatar').textContent=(settings.profile.display_name||'A').trim().charAt(0).toUpperCase()||'A';
    } catch(error) { message(error.message,true); }
};
async function loadDevices() {
    $('stDevices').setAttribute('aria-busy','true');
    if(!devices.length) $('stDevices').textContent='Loading registered devices…';
    try {
        const result=await api('/api/settings/devices'); devices=result.devices;
        const live = devices.filter(device=>!device.revoked_at);
        const trustedCount = live.filter(trusted).length, activeCount = live.filter(device=>device.active_sessions).length;
        $('glanceDevices').textContent = `Password, ${plural(live.length,'device')}`;
        $('stSecStats').innerHTML = [['Devices',live.length],['Trusted',trustedCount],['Signed in',activeCount],['Other devices',live.filter(device=>!device.current).length]]
            .map(([label,value])=>`<div class="st-stat"><b>${value}</b><span>${label}</span></div>`).join('');
        $('stDevices').innerHTML=devices.length ? devices.map(device=>`<article class="st-device ${device.current?'is-current':''}"><header class="st-dhead"><h3>${esc(device.name)}</h3><div class="st-badges">${device.current?'<span class="st-badge current">This device</span>':''}<span class="st-badge ${trusted(device)?'trusted':''}">${device.revoked_at?'Revoked':device.kind==='app'?('Android app · '+({fingerprint:'unlocks with fingerprint',password:'unlocks with password',off:'lock off'}[device.app_lock]||'locked')):trusted(device)?'Trusted':'Standard security'}</span><span class="st-badge">${device.active_sessions?'Signed in':'Signed out'}</span></div></header><dl class="st-facts">${window.ATS_ME?.admin&&device.account?`<div><dt>Belongs to</dt><dd>${esc(device.account)}</dd></div>`:''}<div><dt>Device</dt><dd>${esc(device.device_type)} · ${esc(device.browser)}</dd></div><div><dt>Network address</dt><dd>${esc(device.ip)}</dd></div><div><dt>Last active</dt><dd>${esc(when(device.last_active))}</dd></div>${device.alerts&&!device.revoked_at?`<div><dt>Alerts</dt><dd>${device.alerts==='now'?'Right away':'Every 15 minutes'}</dd></div>`:''}</dl><div class="st-actions"><button class="term-btn" data-device="${esc(device.id)}" data-device-action="details">Details</button>${device.revoked_at?'':`${device.kind==='app'?'':`<button class="term-btn" data-device="${esc(device.id)}" data-device-action="${trusted(device)?'untrust':'trust'}">${trusted(device)?'Remove trust':'Trust device'}</button>`}<button class="term-btn" data-device="${esc(device.id)}" data-device-action="logout">Log out device</button><button class="term-btn st-sensitive" data-device="${esc(device.id)}" data-device-action="revoke">Revoke access</button>`}</div></article>`).join('') : '<p>No registered devices.</p>';
        $('stAudit').innerHTML=result.audit.map(entry=>`<li>${esc(entry.action.charAt(0).toUpperCase()+entry.action.slice(1).replaceAll('_',' '))}${entry.detail?` <span class="st-audit-detail">${esc(entry.detail)}</span>`:''}<time>${esc(when(entry.at))} · ${entry.device_name?esc(entry.device_name)+' · ':''}${esc(entry.ip)}</time></li>`).join('') || '<li>No security activity yet.</li>';
    } catch(error) {
        if(!devices.length) $('stDevices').textContent='Devices could not be loaded. Use the refresh button at the top to try again.';
        message(error.message,true);
    } finally { $('stDevices').setAttribute('aria-busy','false'); }
}
function details(device) {
    const opener=document.activeElement;
    $('stDetails').addEventListener('close',()=>opener?.focus(),{once:true});
    const values={ 'Device name':device.name,'Hostname':'Unavailable from remote browser','Operating system':device.os,'Browser':device.browser,'Type':device.device_type,'Observed IP':device.ip,'MAC address':'Unavailable from remote browser','Location':device.location||'Unavailable','First login':when(device.first_login),'Last active':when(device.last_active),'Authentication':device.active_sessions?'Authenticated':'Signed out','Active sessions':device.active_sessions,'Security mode':device.revoked_at?'Revoked':trusted(device)?'Trusted':'Standard','Trust expires':device.trusted_until?when(device.trusted_until):'Not trusted','Current device':device.current?'Yes':'No'};
    $('stDetailsBody').innerHTML=Object.entries(values).map(([key,value])=>`<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`).join('');
    $('stDetails').showModal();
}
function confirmChange(title,text,path,body={}) {
    returnFocus=document.activeElement; pending={path,body};
    $('stConfirmTitle').textContent=title; $('stConfirmText').textContent=text;
    $('stConfirmError').textContent=''; $('stPassword').value=''; $('stConfirmSubmit').disabled=false;
    $('stConfirm').showModal(); $('stPassword').focus();
}
function closeConfirm() { if(busy) return; $('stPassword').value=''; pending=null; $('stConfirm').close(); }
$('stConfirm').addEventListener('close',()=>{ $('stPassword').value=''; returnFocus?.focus(); });
$('stConfirm').addEventListener('cancel',event=>{ if(busy)event.preventDefault();else pending=null; });
$('stConfirmForm').addEventListener('submit',async event=>{
    event.preventDefault(); if(busy || !pending)return;
    busy=true; $('stConfirmSubmit').disabled=true;
    try {
        // Reload the CSRF token in case trusted authentication renewed this session.
        settings=await api('/api/settings');
        const result=await api(pending.path,{method:pending.path==='/api/settings'?'PATCH':'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':settings.csrf_token},body:JSON.stringify({...pending.body,password:$('stPassword').value})});
        $('stPassword').value=''; pending=null; $('stConfirm').close();
        if(result.reauthenticate) { window.atsToLogin();return; }
        message('Changes saved.'); await window.fetchSettings(true); await loadDevices();
    } catch(error) { $('stConfirmError').textContent=error.message; }
    finally {busy=false; $('stConfirmSubmit').disabled=false;}
});
$('stCancel').addEventListener('click',closeConfirm);
$('stDetailsClose').addEventListener('click',()=>$('stDetails').close());
document.querySelectorAll('[data-settings]').forEach(button=>button.addEventListener('click',()=>section(button.dataset.settings)));
document.querySelectorAll('#stNavList [data-page]').forEach(button=>button.addEventListener('click',()=>openPage(button.dataset.page)));
$('stBack').addEventListener('click',()=>{ if(history.state?.list) history.back(); else { showList(); window.scrollTo(0,0); } });
document.querySelector('.nav-link[data-tab="settings"]').addEventListener('click',()=>{
    // An account that is not an administrator's starts at its own page: the first of the list is not for it.
    if(limited && document.querySelector('#tab-settings [data-settings].active[data-admin]')) section('account');
    showList();
});
$('stLogoutOthers').addEventListener('click',()=>confirmChange('Log out all other devices','All other devices will need to enter the password again. Their trusted access will be removed. This device stays signed in.','/api/settings/logout-others'));
$('stProfile').addEventListener('submit',event=>{event.preventDefault();confirmChange('Save your name','It is shown in the log and to administrators.','/api/settings',{display_name:$('stDisplayName').value});});
$('stDevices').addEventListener('click',event=>{
    const button=event.target.closest('[data-device-action]');if(!button)return;
    const device=devices.find(item=>item.id===button.dataset.device);if(!device)return;
    const action=button.dataset.deviceAction;if(action==='details'){details(device);return;}
    const labels={trust:['Trust this device','Allow this registered browser to stay authenticated for 30 days. Only trust a browser you own and control.'],untrust:['Remove device trust','Remove persistent authentication and end active sessions. This device will use the standard 10-minute mode after password login.'],logout:['Log out device','End active sessions and remove persistent authentication. This browser can sign in again with the password.'],revoke:['Revoke device access','Invalidate this registration, all active sessions and trusted credentials. Password login will be required to register again.']};
    confirmChange(labels[action][0],device.name+': '+labels[action][1]+(device.current?' You will be signed out if access is removed.':''),'/api/settings/devices/'+encodeURIComponent(device.id)+'/'+action);
});
// The host settings dialog (manage.js) needs ATS on the selected server to answer first.
async function openHostSettings(tab) {
    // Opens at once: the dialog shows its own loading state, and a slow or failed ATS answer inside it with Retry.
    // (It used to reload the whole service list first, silently, and said "ATS did not answer" when that list was
    // merely still loading.)
    if (typeof window.openSettings === 'function') window.openSettings(tab);
    else message('Host settings are still loading; try again in a moment.', true);
}
$('stHostSettings').addEventListener('click',()=>openHostSettings());
const field = (label, value) => `<div><dt>${esc(label)}</dt><dd>${value}</dd></div>`;
const code = value => (value === undefined || value === null || value === '') ? '<span class="st-muted">—</span>' : `<code>${esc(value)}</code>`;
async function loadHost() {
    hostLoadedAt = Date.now();
    if (window.mgLoadDeps) window.mgLoadDeps();              // the Host tools card
    window.atsSoonLoad?.(); window.atsLinuxLoad?.();
    const box = $('stHostOverview'); box.setAttribute('aria-busy','true');
    const selected = document.querySelector('#activeServer option:checked')?.textContent;
    $('stHostTarget').innerHTML = selected ? `Storage, domains, defaults and host tools of <strong>${esc(selected)}</strong>. Choose another server at the top of the menu.` : '';
    try {
        const reply = await api('/api/manage/settings'); const d = reply.data || reply;
        const defaults = d.defaults || {};
        $('glanceHost').textContent = d.main_domain || 'Storage, domains, tools';
        const card = (title, rows) => `<article class="st-card"><h3>${esc(title)}</h3><dl class="st-facts">${rows.join('')}</dl></article>`;
        box.innerHTML = [
            card('Where sites live', [field('Main domain', code(d.main_domain)), field('Saved domains', (d.domains||[]).map(code).join(' ') || '—'),
                field('Storage root', code(d.storage_root)), field('Service user', code(d.service_user)), field('ATS home', code(d.ats_home))]),
            card('Defaults for new services', [field('Runtime', esc(defaults.runtime ?? '—')), field('Branch', code(defaults.branch)),
                field('Workers', esc(defaults.workers ?? '—')), field('Memory', esc(defaults.max_memory_mb ? defaults.max_memory_mb+' MB' : '—')),
                field('CPU quota', esc(defaults.cpu_quota ? defaults.cpu_quota+' %' : '—')), field('Container port', esc(defaults.container_port ?? '—'))])
        ].join('');
    } catch (error) {
        box.innerHTML = `<article class="st-card st-error"><h3>Host settings unavailable</h3><p>${esc(error.message)}</p><button class="term-btn" id="stHostRetry" type="button">Try again</button></article>`;
        $('stHostRetry').addEventListener('click', loadHost);
    } finally { box.setAttribute('aria-busy','false'); }
}
$('stCloudflareSettings').addEventListener('click', ()=>openHostSettings('cf'));
const strength = value => { let score = Math.min(value.length, 20) / 20 * 55; for (const re of [/[a-z]/,/[A-Z]/,/\d/,/[^A-Za-z0-9]/]) if (re.test(value)) score += 11; return Math.min(100, Math.round(score)); };
$('stNewPw').addEventListener('input',()=>{
    const value = $('stNewPw').value, score = value ? strength(value) : 0;
    $('stPwBar').style.width = score+'%'; $('stPwBar').dataset.level = score < 45 ? 'weak' : score < 75 ? 'fair' : 'strong';
    $('stPwHint').textContent = !value ? (window.ATS_ME?.id === 'owner' ? '' : 'At least 10 characters. ') + 'Longer passwords are stronger.' : window.ATS_ME?.id !== 'owner' && value.length < 10 ? `At least 10 characters: ${10 - value.length} more.` : score < 75 ? 'Longer or mixed characters can make this password stronger.' : 'Strong.';
});
$('stPwToggle').addEventListener('click',()=>{
    const show = $('stNewPw').type === 'password';
    for (const id of ['stNewPw','stNewPw2']) $(id).type = show ? 'text' : 'password';
    $('stPwToggle').textContent = show ? 'Hide' : 'Show'; $('stPwToggle').setAttribute('aria-pressed', String(show));
});
$('stPwForm').addEventListener('submit',event=>{
    event.preventDefault();
    const value = $('stNewPw').value;
    if (!value) { message('Enter a new password.',true); return; }
    if (value !== $('stNewPw2').value) { message('The two new passwords do not match.',true); return; }
    confirmChange('Change your password','Enter your current password to confirm. Every other device will be signed out; this one stays signed in.','/api/settings/password',{new_password:value});
    $('stNewPw').value=''; $('stNewPw2').value=''; $('stNewPw').dispatchEvent(new Event('input'));
});
// ── finding things: search, "/" shortcut and deep links ──
function filterSections() {
    const query = $('stSearch').value.trim().toLowerCase(), words = query.split(/\s+/).filter(Boolean);
    let shown = 0;
    document.querySelectorAll('#stNavList .st-group').forEach(group => {
        let any = false;
        group.querySelectorAll('[data-settings], [data-page]').forEach(button => {
            const inside = button.dataset.page ? members(button.dataset.page).map(b => b.textContent + ' ' + b.dataset.keywords).join(' ') : button.dataset.keywords || '';
            const haystack = (button.textContent + ' ' + inside).toLowerCase();
            const match = words.every(word => haystack.includes(word));
            button.hidden = !match; any = any || match; shown += match ? 1 : 0;
        });
        group.hidden = !any;
    });
    $('stNoMatch').hidden = shown > 0;
}
// Opens what a word was typed for: on a shared page the part that has it.
function find(button) {
    const words = $('stSearch').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const part = button.dataset.page && members(button.dataset.page).find(b => words.every(w => (b.textContent + ' ' + b.dataset.keywords).toLowerCase().includes(w)));
    if (part) section(part.dataset.settings); else if (button.dataset.page) openPage(button.dataset.page); else section(button.dataset.settings);
}
$('stSearch').addEventListener('input', filterSections);
$('stSearch').addEventListener('keydown', event => {
    if (event.key === 'Enter') { const first = [...document.querySelectorAll('#stNavList .term-btn:not([hidden])')].filter(mine)[0]; if (first) { find(first); first.focus(); } }
    if (event.key === 'Escape') { $('stSearch').value = ''; filterSections(); $('stSearch').blur(); }
});
document.addEventListener('keydown', event => {
    if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || !$('tab-settings').classList.contains('active')) return;
    const typing = event.target.closest && event.target.closest('input, textarea, select, [contenteditable]');
    if (typing) return;
    event.preventDefault(); $('stSearch').focus();
});
function restoreSection() { // Deep links also work when only the URL fragment changes.
    const match = /^#settings\/([a-z]+)$/.exec(location.hash);
    if (location.hash === LIST) { document.querySelector('.nav-link[data-tab="settings"]')?.click(); return; }
    if (match && !document.querySelector(`[data-settings="${MOVED[match[1]] || match[1]}"]`)) return;
    if (match) { const again = !!history.state?.list; document.querySelector('.nav-link[data-tab="settings"]')?.click(); section(match[1], again); }
}
window.addEventListener('hashchange', restoreSection);
restoreSection();
// Opened straight at a section: the scripts after this one fill some of them, so fill it once they are there.
if (location.hash.startsWith(LIST + '/')) document.addEventListener('DOMContentLoaded', () => fill(current()));
// Display expiry according to server policy. Never extend Standard sessions here.
async function checkAuthentication() {
    try {const response=await fetch('/api/auth/status',{credentials:'same-origin'});if(response.status===401)window.atsToLogin();}
    catch(_) { /* Leave connection errors visible through the normal dashboard. */ }
}
setInterval(()=>{checkAuthentication();refreshSession();},30000);
})();
