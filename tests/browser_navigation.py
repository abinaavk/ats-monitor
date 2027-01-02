"""Switching the target server reloads the page; the user must land back on the page they were on (tab and Settings section).

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_navigation.py     (BROWSER_EXECUTABLE may select Chromium)

Covers every tab and every Settings section at desktop and phone width, and the ways of reaching a section that are not a click on
its sidebar button (summary tiles, search, a #settings/... link), which used to be forgotten and sent the user to General.
Runs only against temporary Local/Global fixtures. Exit status: 0 all pass, 1 a case failed.
"""
import os, re, sys, threading, time
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_pairing = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _pairing.start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
STATE = "({tab: document.querySelector('.tabcontent.active')?.id, section: [...document.querySelectorAll('.st-panel')].find(p=>!p.hidden)?.id})"
TABS = ['overview', 'manage', 'docker', 'activity']
SECTIONS = ['general', 'alerts', 'backups', 'integrations', 'account', 'move', 'people', 'appearance', 'devices', 'servers']
results = []
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height, mobile in ((1440, 900, False), (390, 844, True)):
            kind = 'phone' if mobile else 'desktop'
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')

            def click(selector):   # a real click where the control is visible, a script click where the layout hides it (phone)
                target = page.locator(selector).first
                if target.is_visible(): target.click()
                else: page.evaluate('(s)=>document.querySelector(s).click()', selector)
                page.wait_for_timeout(300)

            def open_tab(tab):
                click(f'.nav-link[data-tab="{tab}"]'); page.wait_for_timeout(300)

            def switch():
                other = fixture.node['id'] if page.locator('#activeServer').input_value() == fixture.local['id'] else fixture.local['id']
                page.evaluate('window.__oldDocument = true')
                page.locator('#activeServer').select_option(other)
                page.wait_for_function('window.__oldDocument === undefined')          # the page has really been reloaded (a fresh document)
                page.wait_for_function('window.atsServerReady !== undefined')       # servers.js has run in the new document
                page.evaluate('window.atsServerReady')                                # and the app has finished starting and restoring the page
                page.wait_for_timeout(400)
                return page.evaluate(STATE)

            def expect(label, tab, section, got):
                ok = got['tab'] == tab and (section is None or got['section'] == section)
                results.append(ok); print(('PASS ' if ok else 'FAIL ') + f'{kind}: {label}' + ('' if ok else f'  (expected {tab} {section}, landed on {got["tab"]} {got["section"]})'), flush=True)

            for tab in TABS:
                open_tab(tab); expect(f'tab {tab} is kept', 'tab-' + tab, None, switch())
            for section in SECTIONS:
                open_tab('settings'); click(f'[data-settings={section}]'); expect(f'Settings → {section} is kept', 'tab-settings', 'st-' + section, switch())
            # the ways of reaching a section that are not a click on its sidebar button
            open_tab('settings'); click('[data-settings=account]'); click('#stBar [data-settings=devices]')
            expect('Devices reached through the bar on Your account is kept', 'tab-settings', 'st-devices', switch())
            click('[data-settings=general]'); open_tab('settings'); page.locator('#stSearch').fill('device'); page.locator('#stSearch').press('Enter'); page.wait_for_timeout(300)
            expect('Settings reached through search is kept', 'tab-settings', 'st-devices', switch())
            page.goto(origin + '/#settings/security'); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(1000)
            expect('an old link to #settings/security opens Devices and security, which it is part of now', 'tab-settings', 'st-devices', page.evaluate(STATE))
            click('[data-settings=general]'); click('[data-settings=devices]')
            expect('a section chosen after a deep link is kept', 'tab-settings', 'st-devices', switch())
            # leaving Settings must not leave a link behind that drags the next reload back into it
            open_tab('settings'); click('[data-settings=servers]'); open_tab('activity')
            expect('Activity after visiting Settings stays on Activity', 'tab-activity', None, switch())
            open_tab('docker'); expect('Docker after visiting Settings stays on Docker', 'tab-docker', None, switch())
            for _ in range(2): expect('switching back and forth keeps the page', 'tab-docker', None, switch())
            # a slow connection: main.js (which owns the tab buttons) arrives long after the server list does
            page.route('**/static/js/main.js', lambda route: (time.sleep(0.9), route.continue_()))
            open_tab('activity'); expect('a slow-loading main.js does not lose the page', 'tab-activity', None, switch())
            page.unroute('**/static/js/main.js')
            results.append(not errors); print(('PASS ' if not errors else 'FAIL ') + f'{kind}: no JavaScript errors {errors[:1]}')
            ctx.close()
        browser.close()
finally:
    _pairing.stop(); fixture.doCleanups()
print('\nALL NAVIGATION CHECKS PASSED' if all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
