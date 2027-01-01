"""Settings → Servers says when a server cannot fetch its own code, before anyone presses Update, in a real browser.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_update_blocked.py     (BROWSER_EXECUTABLE may select Chromium)

The Global's ATS reports update access (ats_update.check_access); the Local's fleet watcher keeps it as
metrics.update_blocked. Temporary fixtures only. Exit status: 0 all pass, 1 a check failed.
"""
import os, re, sys, threading
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results, SHOTS = [], os.environ.get('SHOTS')
FIX = ('root cannot read the origin repository. If its URL is right, make the checkout belong to the account that has a GitHub key '
       '(sudo chown -R <that account>: /opt/ats-monitor-server2), or give root read access (a read-only deploy key or token).')
BLOCKED = [{'part': 'companion', 'user': 'root', 'error': 'git ls-remote failed: and the repository exists.', 'fix': FIX}]
state = {'blocked': BLOCKED}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def fleet(route, request):
    data = route.fetch().json()
    for s in data['servers']:
        s['status'] = 'up'
        s['metrics'] = {'ats': data['current'].get('short') or 'abc1234', 'companion': data['current'].get('companion'),
                        'cpu': 2.1, 'memory': 40, 'disk': 41, 'uptime': 3600, 'update_blocked': [] if s['local'] else state['blocked']}
        s['outdated'], s['outdated_reasons'] = False, []
    data['watcher']['stale'] = False
    route.fulfill(json=data)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((394, 859), (1440, 1000)):
            ctx = browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=2, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
            page.route('**/api/fleet', fleet)
            login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_timeout(800)
            page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()")
            page.locator('[data-settings=servers]').evaluate('e => e.click()'); page.wait_for_selector('.fleet-table tbody tr'); page.wait_for_timeout(400)
            glob = page.locator('.fleet-table tbody tr').filter(has_not_text='This server').last
            version = glob.locator('td[data-label=Version]')
            text = version.inner_text()
            check(version.locator('.srv-badge', has_text='Update blocked').count() == 1, f'{width}px: the Global row says Update blocked')
            listed = page.locator('#fleetOverview .fleet-blocked li').all_inner_texts()
            check(len(listed) == 1 and 'Monitor companion: root cannot read the origin repository' in listed[0] and 'sudo chown -R' in listed[0],
                  f'{width}px: under the table, the server, the part and the fix are listed as text  {listed}')
            check('sudo chown' not in text and version.bounding_box()['height'] < 90, f'{width}px: the row itself stays compact')
            box, page_w = version.bounding_box(), page.evaluate('document.documentElement.clientWidth')
            check(box['x'] + box['width'] <= page_w + 1, f'{width}px: the Version cell is fully on screen')
            check('✔ current' not in text, f'{width}px: a blocked server is not called current')
            note = page.locator('#fleetOverview .fleet-note[data-tone=warn]', has_text='Update would fail on 1 server')
            check(note.count() == 1, f'{width}px: a note under the table explains it')
            scroll = page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
            check(scroll, f'{width}px: no sideways page scroll')
            check(not errors, f'{width}px: no page errors {errors}')
            if SHOTS: page.locator('#fleetOverview').screenshot(path=os.path.join(SHOTS, f'update-blocked-{width}.png'))
            ctx.close()
        # Once access is fixed, the row goes back to normal.
        state['blocked'] = []
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, service_workers='block'); page = ctx.new_page()
        page.route('**/api/fleet', fleet)
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_timeout(800)
        page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()")
        page.locator('[data-settings=servers]').evaluate('e => e.click()'); page.wait_for_selector('.fleet-table tbody tr'); page.wait_for_timeout(400)
        check(page.locator('.srv-badge', has_text='Update blocked').count() == 0 and page.locator('.fleet-blocked').count() == 0, 'fixed access: no badge, no note')
        browser.close()
finally:
    server.shutdown(); fixture.tearDown()
sys.exit(0 if results and all(results) else 1)
