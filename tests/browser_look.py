"""One look on every page: opens every page, every part of Settings, every tab of a service and the dialogs, with 31 services on two servers (made_up.py), at the
width of a big screen, a laptop and a phone, and checks what static/css/rules.css promises:

- the same kind of thing has the same font, size and weight everywhere, and nothing uses a size that is not one of the few
- rows of a list have a line between them
- names and addresses are shown whole where there is room, and nothing is wider than the screen
- one way to write a time; no "undefined"; no password box that a browser fills in by itself

    PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_look.py     (BROWSER_EXECUTABLE may select Chromium)
    SHOTS=<folder> keeps a picture of every screen, WIDTHS=1366,390 takes only those, STATE=normal|control only that Monitor, THEME=light|midnight|rose another theme
"""
import json, os, re, sys, threading, time
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests
import made_up

SHOTS = os.environ.get('SHOTS')
SIZES = [s for s in ((1920, 1080), (1366, 768), (390, 844)) if str(s[0]) in os.environ.get('WIDTHS', '1920,1366,390').split(',')]
STATES = [s for s in ('normal', 'control') if s in os.environ.get('STATE', 'normal,control')]

# ── one kind, one look: whatever matches the selector has the same font, size and weight on every page (and the same height, where it says so) ──
KINDS = {'page title': '.content-title, .mg-ptitle h2', 'section title': '.st-panel > .st-head h2, .vw-h', 'card title': '.st-card h3, .mg-hook-title, .bg-top h3, .mg-op-section > h3', 'table head': 'th', 'table cell': 'td:not(:has(> code:only-child)):not(.mono)',
         'field label': '.mg-f > label, .mg-lbl', 'hint': '.mg-hint, .st-muted, .mg-muted', 'state': '.mg-st, .dk-badge', 'badge': '.st-badge, .srv-badge, .mg-rt, .vw-tag',
         'button': '.term-btn:not(.mg-link), .dk-primary', 'field': ('input:not(.mg-env-k, .mg-env-v, [type=search].fd-in):not([type=checkbox]):not([type=radio], [type=range]), select.filter-input', True), 'code field': ('.mg-env-k, .mg-env-v', True), 'tab of a service': ('.mg-ptab', True), 'choice': ('.vw-seg-b, .vw-chip, .dk-chip', True)}
ROWS = {'.mg-table': 'tbody tr', '.vw-table': 'tbody tr', '.mg-mini': 'tbody tr', '.data-table': 'tbody tr', '.fleet-table': 'tbody tr', '#ov-services': '.vw-row', '.vs-list': '.vs-row', '.mg-activity-list': '.mg-op-row', '.sr-apps': 'li'}      # a list, and its rows
MAY_CUT = '.ai-last, .ai-doing, .ai-title, .ai-top-name, .fl-more, .vw-log, .mg-evmsg, pre, .term-toolbar *, select, .xterm *, .sr-only, .fd-row small, .mg-commit'                                                             # a sentence or a log, not a name

FACTS = """([kinds, rows, mayCut]) => {
    const seen = n => n.checkVisibility({checkOpacity: false, checkVisibilityCSS: true}) && n.getBoundingClientRect().width > 1;
    const style = (n, high) => { const c = getComputedStyle(n); return [c.fontFamily.split(',')[0].replace(/"/g, ''), c.fontSize, c.fontWeight, ...(high ? [Math.round(n.getBoundingClientRect().height) + 'px high'] : [])].join(' '); };
    const top = [...document.querySelectorAll('dialog[open]')].pop() || document.body, all = s => [...top.querySelectorAll(s)].filter(seen), name = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (typeof n.className === 'string' && n.className ? '.' + n.className.trim().split(/\\s+/).join('.') : '');
    const out = {kinds: {}, looks: {}, cut: [], noline: [], wide: document.documentElement.scrollWidth - innerWidth, over: []};
    for (const [kind, spec] of Object.entries(kinds)) {
        const [selector, high] = Array.isArray(spec) ? spec : [spec, false];
        for (const n of all(selector)) { if (kind === 'table cell' && !n.textContent.trim()) continue; const s = style(n, high); (out.kinds[kind] ||= {})[s] ||= name(n) + ' "' + n.textContent.trim().slice(0, 30) + '"'; }
    }
    const walk = document.createTreeWalker(top, NodeFilter.SHOW_TEXT);
    for (let t; (t = walk.nextNode());) { const n = t.parentElement; if (!t.data.trim() || !seen(n) || n.closest('.xterm, svg, script, style')) continue; out.looks[style(n)] ||= name(n) + ' "' + t.data.trim().slice(0, 30) + '"'; }
    for (const n of all('*')) { const c = getComputedStyle(n); if ((c.textOverflow === 'ellipsis' || c.webkitLineClamp !== 'none') && n.scrollWidth > n.clientWidth + 1 && !n.matches(mayCut) && !n.closest(mayCut)) out.cut.push(name(n) + ' "' + n.textContent.trim().slice(0, 60) + '"'); }
    for (const [list, row] of Object.entries(rows)) for (const box of all(list)) {
        const lines = [...box.querySelectorAll(row)].filter(seen); let y = null;
        lines.forEach((r, i) => { const edge = (n, side) => parseFloat(getComputedStyle(n)['border' + side + 'Width']) > 0 && !/, 0\\)|transparent/.test(getComputedStyle(n)['border' + side + 'Color']), has = (n, side) => edge(n, side) || [...n.children].some(c => edge(c, side));
            const at = r.getBoundingClientRect(), before = lines[i - 1]; if (before && at.top > before.getBoundingClientRect().top + 4 && !has(r, 'Top') && !has(before, 'Bottom') && !out.noline.includes(list)) out.noline.push(list); });
    }
    out.high = [...new Set(all('.term-btn:not(.mg-link), .dk-primary').filter(n => !n.closest('.st-nav, .fd, .tabbar')).map(n => Math.round(n.getBoundingClientRect().height)))];
    const right = innerWidth + 1;
    out.over = all('*').filter(n => n.getBoundingClientRect().right > right && n.closest('[id]') && !n.closest('.dk-chips, .vw-chips, .vw-tabs, .mg-tablewrap, .vw-tablewrap, .table-scroll, pre, .xterm, .term-keys, .fl-scroll, .fleet-scroll, .mg-logrow, .vw-seg, .mg-srcs')).slice(0, 4).map(name);
    out.words = [...new Set((top.innerText.match(/.{0,30}\\b(undefined|NaN|\\[object Object\\]|Invalid Date)\\b/g) || []))];
    const text = [...top.querySelectorAll('td, time, p, small, span, dd, b')].filter(n => seen(n) && !n.childElementCount && !n.closest('pre, code, .xterm, .vw-log, #tab-docker')).map(n => n.textContent.trim());
    out.times = text.filter(t => /\\d\\d?:\\d\\d(:\\d\\d)?\\s?(am|pm)\\b|\\d{4}-\\d\\d-\\d\\d|\\b\\d+ ?(min|mins|minutes|hours?|days?) ago\\b|\\b\\d\\d?\\/\\d\\d?\\/\\d{2,4}\\b/.test(t)).slice(0, 4);
    out.fills = [...top.querySelectorAll('input')].filter(n => seen(n) && !n.closest('#stPwForm, #loginForm') && (n.type === 'password' && !/^(new-password|one-time-code)$/.test(n.autocomplete))).map(name);
    return out; }"""

results, said, kinds, looks = [], [], {}, {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def settled(page, ms=450): page.wait_for_timeout(ms)


def screens(page, control):
    """(name, how to get there), for every place there is."""
    js = page.evaluate
    shut = lambda: js("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    def tab(name): shut(); js(f"document.querySelector('.nav-link[data-tab={name}]').click(); scrollTo(0, 0)")
    yield 'overview', lambda: tab('overview')
    yield 'services', lambda: tab('manage')
    for t in js("[...document.querySelectorAll('#mgPTabs .mg-ptab')].map(b => b.dataset.tab)") or ('overview', 'logs', 'visits', 'config', 'hook', 'private', 'jobs', 'operations', 'backups', 'tests'):
        yield 'service-' + t, lambda t=t: (shut(), js("([n, t]) => openPanel(n, t)", ['community-hall-bookings', t]), settled(page, 500))
    yield 'deploy', lambda: (tab('manage'), js("document.getElementById('mgDeployBtn').click()"))
    yield 'store', lambda: (tab('manage'), js("document.getElementById('mgStoreBtn').click()"))
    yield 'ai', lambda: tab('ai')
    yield 'terminal', lambda: tab('terminal')
    for p in js("[...document.querySelectorAll('#actTabs [data-act-pane]')].map(b => b.dataset.actPane)"): yield 'activity-' + p, lambda p=p: (tab('activity'), js('p => vwShowActPane(p)', p))
    yield 'databases', lambda: tab('databases')
    for n, title in enumerate(js("[...document.querySelectorAll('.dk-tab')].map(b => b.firstChild.textContent.trim())")): yield 'docker-' + title.lower().replace(' ', '-'), lambda n=n: (tab('docker'), js('n => document.querySelectorAll(".dk-tab")[n].click()', n))
    yield 'settings', lambda: (tab('settings'), js("document.getElementById('stBack')?.click()"))
    for s in js("[...new Set([...document.querySelectorAll('#tab-settings [data-settings]')].map(b => b.dataset.settings))]"): yield 'settings-' + s, lambda s=s: (shut(), js("s => { location.hash = '#settings/' + s; }", s), settled(page, 900))
    yield 'tunnels', lambda: (tab('settings'), js("window.openSettings?.('cf')"))
    yield 'host-settings', lambda: (tab('settings'), js("window.openSettings?.()"))
    yield 'find', lambda: (tab('overview'), js("document.querySelector('[data-find]').click()"))


def look(browser, origin, ids, width, height, state):
    phone, control = width < 500, state == 'control'
    ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=phone, has_touch=phone, color_scheme='dark', reduced_motion='reduce')
    if not os.environ.get('REAL_FONTS'):
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
    first = ctx.new_page(); first.goto(origin + '/login'); first.wait_for_timeout(600)
    if SHOTS: first.screenshot(path=f'{SHOTS}/login-{state}-{width}.png')
    first.close()
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
    assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
    page = ctx.new_page(); page.set_default_timeout(10000); errors, unanswered = [], set(); page.on('pageerror', lambda e: errors.append((str(e) + ' ' + (e.stack or ''))[:500]))
    made_up.answers(page, ids, control, unanswered)
    page.add_init_script(f"if (location.protocol === 'http:') {{ localStorage.setItem('ats.activeServer', '{ids[0]}'); localStorage.setItem('theme', '{os.environ.get('THEME', 'jetblack')}'); }}")
    page.goto(origin + '/'); page.wait_for_selector('#activeServer:not([disabled])'); settled(page, 1200)
    where = f'{width}px, {state}'
    for name, go in list(screens(page, control)):
        try: go(); settled(page)
        except Exception as e: check(False, f'{where}: {name} opens ({str(e).splitlines()[0]})'); continue
        try: page.wait_for_function("![...document.querySelectorAll('#mgPanel[open] .mg-pbody .skel, #mgPanel[open] .mg-pbody [class*=skel]')].some(n => n.checkVisibility())", timeout=6000)
        except Exception: check(False, f'{where}: {name} is still loading')
        facts = page.evaluate(FACTS, [KINDS, ROWS, MAY_CUT])
        for kind, found in facts['kinds'].items():
            for s, who in found.items(): kinds.setdefault((width, kind), {}).setdefault(s, f'{name}: {who}')
        for s, who in facts['looks'].items(): looks.setdefault((width, s), f'{name}: {who}')
        bad = {k: facts[k] for k in ('noline', 'over', 'words', 'times', 'fills') if facts[k]}
        wrong = [h for h in facts['high'] if h not in ((44,) if phone else (30, 36))]          # a button is as high as a button, in a row as high as the row allows
        if wrong: bad['height of a button'] = wrong
        if facts['wide'] > 0: bad['wider than the screen by'] = facts['wide']
        if facts['cut'] and not phone: bad['cut'] = sorted(set(facts['cut']))[:6]
        check(not bad, f'{where}: {name} {json.dumps(bad) if bad else ""}')
        if SHOTS:
            if page.evaluate("document.querySelector('dialog[open]:not(#mgPanel)')") or name == 'terminal': page.screenshot(path=f'{SHOTS}/{name}-{state}-{width}.png')
            else: page.screenshot(path=f'{SHOTS}/{name}-{state}-{width}.png', full_page=not name.startswith('service-'))
    check(not errors, f'{where}: no script errors {errors}')
    if unanswered: print('  asked and not made up:', sorted(unanswered))
    ctx.close()


fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for state in STATES:
            for size in SIZES: look(browser, 'http://127.0.0.1:' + str(server.server_port), [fixture.local['id'], fixture.node['id']], *size, state)
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
for (width, kind), found in sorted(kinds.items()): check(len(found) == 1, f'{width}px: every {kind} looks the same ' + ('' if len(found) == 1 else json.dumps(found)))
for width in sorted({w for w, _ in looks}):
    mine = {s: who for (w, s), who in looks.items() if w == width}; sizes = {s.rsplit(' ', 2)[1] for s in mine} - {'0px'}          # 0: the word beside a dot, which only a screen reader says
    check(len(sizes) <= 7, f'{width}px: few sizes of text in all {sorted(sizes, key=lambda s: float(s[:-2]))}'); print('  ', json.dumps(mine))
print('ALL PASSED' if all(results) else f'{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
