"""Accessibility and error audit of every tab and Settings section, in a real browser, on temporary Local/Global fixtures.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_accessibility.py     (BROWSER_EXECUTABLE may select Chromium)

Fails on: JavaScript errors, failed or 4xx/5xx requests, horizontal overflow, buttons/links without an accessible name,
form controls without a label, images without alt, text below WCAG AA contrast (4.5:1, 3:1 for large text) in all four
themes, and touch targets under 32px on a phone. Nothing outside the fixtures is contacted.
"""
import json, os, re, sys, threading, time, collections
from pathlib import Path
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_p1 = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _p1.start()
_p2 = _patch('ats_status.failed_units', return_value=['demo.service']); _p2.start()
report = collections.defaultdict(set)
try:
    os.environ['ATS_ACCESS_PASSWORD'] = 'password'
    import app as host
    server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = 'http://127.0.0.1:' + str(server.server_port)
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        context = browser.new_context(service_workers='block')
        context.route('https://fonts.googleapis.com/**', lambda r: r.abort()); context.route('https://fonts.gstatic.com/**', lambda r: r.abort())
        context.route('https://cdn.jsdelivr.net/**', lambda r: r.abort()); context.route('https://cdn.socket.io/**', lambda r: r.abort())
        # This Monitor has no control service, so these two answer 409 and their cards say what they need.
        NO_CONTROL = ('/api/central-backups', '/api/pushes', '/api/moves', '/api/balance', '/api/copies')
        page = context.new_page(); where = {'now': 'login'}
        page.on('console', lambda m: report['console'].add((where['now'], m.type, m.text[:160])) if m.type in ('error', 'warning') and not (m.location or {}).get('url', '').endswith(NO_CONTROL) else None)
        page.on('pageerror', lambda e: report['pageerror'].add((where['now'], str(e)[:200])))
        page.on('response', lambda r: report['http'].add((where['now'], r.status, r.url.split(origin)[-1][:80])) if r.status >= 400 and r.url.startswith(origin) and not r.url.endswith(NO_CONTROL) else None)
        page.on('requestfailed', lambda r: report['reqfailed'].add((where['now'], r.url[:80], str(r.failure)[:50])) if r.url.startswith(origin) else None)
        login = context.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert context.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        AUDIT_JS = r'''() => {
          const out = {noname: [], nolabel: [], contrast: [], small: [], overflow: document.documentElement.scrollWidth > innerWidth, imgs: [], emptyheading: []};
          const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && e.offsetParent !== null; };
          const sel = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
          const name = e => (e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') && [...e.getAttribute('aria-labelledby').split(' ')].map(i => (document.getElementById(i) || {}).textContent || '').join(' ') || e.textContent || e.getAttribute('title') || e.value || '').trim();
          for (const e of document.querySelectorAll('button, a[href], [role=button], [role=tab], [role=menuitem]')) if (vis(e) && !name(e) && !e.querySelector('img[alt]')) out.noname.push(sel(e));
          for (const e of document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea')) {
            if (!vis(e)) continue;
            const labelled = e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.getAttribute('title') || (e.id && document.querySelector('label[for="' + e.id + '"]')) || e.closest('label');
            if (!labelled) out.nolabel.push(sel(e));
          }
          for (const e of document.querySelectorAll('input[type=checkbox], input[type=radio]')) if (vis(e) && !(e.getAttribute('aria-label') || (e.id && document.querySelector('label[for="' + e.id + '"]')) || e.closest('label') || e.getAttribute('aria-labelledby'))) out.nolabel.push(sel(e));
          for (const e of document.querySelectorAll('img')) if (vis(e) && !e.hasAttribute('alt')) out.imgs.push(sel(e));
          const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
          const parse = s => { const m = s.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(',').map(x => parseFloat(x)); return {c: p.slice(0, 3), a: p.length > 3 ? p[3] : 1}; };
          const bgOf = e => { let layers = []; for (let n = e; n; n = n.parentElement) { const b = parse(getComputedStyle(n).backgroundColor); if (b && b.a > 0) { layers.push(b); if (b.a >= 1) break; } } let base = [255, 255, 255]; for (const l of layers.reverse()) base = base.map((v, i) => v * (1 - l.a) + l.c[i] * l.a); return base; };
          const seen = new Set();
          for (const e of document.querySelectorAll('body *')) {
            if (!vis(e)) continue;
            const own = [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim().length > 1).length; if (!own) continue;
            const cs = getComputedStyle(e); const fg = parse(cs.color); if (!fg) continue;
            const bg = bgOf(e); const f = fg.c.map((v, i) => v * fg.a + bg[i] * (1 - fg.a));
            const L1 = lum(f), L2 = lum(bg); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
            const size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight) >= 700; const large = size >= 24 || (size >= 18.66 && bold);
            if (ratio < (large ? 3 : 4.5) && !e.disabled && !e.closest('[disabled],[aria-disabled=true]')) { const k = sel(e); if (!seen.has(k)) { seen.add(k); out.contrast.push([k, Math.round(ratio * 100) / 100, size]); } }
          }
          if (innerWidth <= 800) for (const e of document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=tab]')) {
            if (!vis(e)) continue; const r = e.getBoundingClientRect(); if (e.type === 'checkbox' || e.type === 'radio') continue;
            if (r.height < 32 || r.width < 32) out.small.push([sel(e), Math.round(r.width), Math.round(r.height)]);
          }
          return out;
        }'''
        def audit(label):
            where['now'] = label
            r = page.evaluate(AUDIT_JS)
            for k in ('noname', 'nolabel', 'imgs'):
                for item in r[k]: report[k].add((label.split('|')[0], item))
            for item in r['contrast']: report['contrast'].add((label.split('|')[1], tuple(item)))
            for item in r['small']: report['small'].add((label.split('|')[0], tuple(item)))
            if r['overflow']: report['overflow'].add(label)
        TABS = ['overview', 'manage', 'docker', 'activity', 'settings']
        SECTIONS = ['general', 'alerts', 'backups', 'integrations', 'account', 'move', 'people', 'appearance', 'devices', 'servers']
        for width, height, theme in [(390, 844, 'jetblack'), (390, 844, 'light'), (1440, 900, 'jetblack'), (1440, 900, 'light'), (1440, 900, 'midnight'), (1440, 900, 'rose')]:
            page.set_viewport_size({'width': width, 'height': height}); page.evaluate('(t)=>setTheme(t)', theme)
            for tab in TABS:
                where['now'] = f'{tab}|{theme}'
                page.evaluate('(t)=>document.querySelector(`.nav-link[data-tab="${t}"]`)?.click()', tab); page.wait_for_timeout(900)
                if tab == 'settings':
                    for section in SECTIONS:
                        page.locator(f'[data-settings={section}]').evaluate('e => e.click()'); page.wait_for_timeout(250)
                        if section == 'servers':
                            try: page.locator('#fleetRefresh').click(); page.wait_for_timeout(900)
                            except Exception: pass
                        audit(f'settings:{section}@{width}|{theme}')
                elif tab == 'activity':
                    for pane in ('audit', 'alerts', 'atslog', 'seclog', 'tables'):
                        page.evaluate('(p)=>document.querySelector(`#actTabs [data-act-pane="${p}"]`).click()', pane); page.wait_for_timeout(700)
                        audit(f'activity:{pane}@{width}|{theme}')
                else:
                    audit(f'{tab}@{width}|{theme}')
        browser.close()
finally:
    _p2.stop(); _p1.stop(); fixture.doCleanups()
# The page is loaded with its CDN and service worker blocked on purpose; those two console lines are the test setup, not bugs.
IGNORED = ('net::ERR_FAILED', 'Service Worker registration blocked')
console = {x for x in report['console'] if not any(i in x[2] for i in IGNORED)}
contrast = {}
for theme, (selector, ratio, size) in report['contrast']: contrast.setdefault(selector, []).append((theme, ratio))
problems = {'JavaScript errors': report['pageerror'], 'console errors': console, 'HTTP errors': report['http'], 'failed requests': report['reqfailed'],
            'horizontal overflow': report['overflow'], 'controls without a name': report['noname'], 'inputs without a label': report['nolabel'],
            'images without alt': report['imgs'], 'low-contrast text': {(k, tuple(v)) for k, v in contrast.items()}, 'small touch targets': report['small']}
failed = False
for title, items in problems.items():
    print(f"{'FAIL' if items else 'PASS'}  {title}: {len(items)}")
    for item in sorted(items, key=str)[:15]: print('       ', item)
    failed = failed or bool(items)
sys.exit(1 if failed else 0)
