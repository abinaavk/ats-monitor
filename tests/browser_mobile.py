"""Phone layout guard (end of system.css): every tab, Settings section and the service panel at 360 and 390 px.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_mobile.py      (BROWSER_EXECUTABLE may select Chromium)

Fails on: a page that scrolls sideways, visible text under 12 px, a control under 44 px (the skip link, visible only
when focused, and tab-strip items that are 44 px tall are allowed), or "NaN"/"undefined" shown to the reader.
"""
import os, re, sys, threading
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
patch('ats_status.failed_units', return_value=['demo.service']).start()
import ats_update; patch.object(ats_update, 'local_state', return_value={'unit': 'ats.service', 'stale': True}).start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)

MEASURE = r'''() => {
  const W = innerWidth, bad = [];
  const name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.classList.length ? '.' + [...e.classList].slice(0, 2).join('.') : '');
  const shown = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const root = document.querySelector('dialog[open]') || document.body;
  if (document.documentElement.scrollWidth > W + 1) bad.push('page scrolls sideways: ' + document.documentElement.scrollWidth + 'px');
  for (const e of root.querySelectorAll('*')) {
    if (!shown(e) || e.closest('svg, .xterm, canvas, .sr-only, .skip')) continue;
    const text = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (text && parseFloat(getComputedStyle(e).fontSize) < 12) bad.push('text under 12px: ' + name(e) + ' "' + e.textContent.trim().slice(0, 30) + '"');
    if (text && /\bNaN\b|\bundefined\b/.test([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' '))) bad.push('shows NaN/undefined: ' + name(e));
    const r = e.getBoundingClientRect();
    if (e.matches('button, a[href], select, summary, input:not([type=hidden]):not([type=checkbox]):not([type=radio])') && !e.disabled && r.width && (r.height < 44 || r.width < 44))
      bad.push('control under 44px: ' + name(e) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height) + ' "' + (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 20) + '"');
  }
  return bad;
}'''

problems = []
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width in (360, 390):
            for target, screens in ((fixture.node['id'], ['overview', 'manage', 'docker', 'activity', 'panel']),
                                    (fixture.primary.node()['id'], ['settings', 'settings:general', 'settings:servers', 'settings:alerts', 'settings:backups', 'settings:account', 'settings:security',
                                                                     'settings:devices', 'settings:appearance', 'settings:app'])):
                ctx = browser.new_context(viewport={'width': width, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block')
                for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
                ctx.add_init_script(f"localStorage.setItem('ats.activeServer', '{target}')")
                login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
                assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
                page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
                page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(1000)
                for screen in screens:
                    tab, _, section = screen.partition(':')
                    if tab == 'panel':
                        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_timeout(800)
                        page.evaluate("window.openPanel('global-service', 'overview')"); page.wait_for_selector('[data-pa="update"]')
                    else:
                        page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click()"); page.wait_for_timeout(1200)
                        if section: page.locator(f'[data-settings={section}]').first.evaluate('e => e.click()'); page.wait_for_timeout(1500 if section == 'servers' else 500)
                    for issue in page.evaluate(MEASURE):
                        problems.append(f'{screen}@{width}: {issue}')
                problems.extend(f'page error @{width}: {e}' for e in errors)
                ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
for line in dict.fromkeys(problems):
    print('FAIL', line)
print('ALL PASS' if not problems else f'{len(set(problems))} problems')
sys.exit(1 if problems else 0)
