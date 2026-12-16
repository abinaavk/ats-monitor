"""Overview: the status card and the fleet cards agree, and the figures stay inside their card, in a real browser.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_overview_status.py     (BROWSER_EXECUTABLE may select Chromium)

Failed systemd units and ATS alerts come only from the fleet watcher, so the status card once said "Everything is healthy" beside
a server card that said "2 problems". Temporary fixtures only. Exit status: 0 all pass, 1 a check failed.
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
results = []
OVERVIEW = {'services': [{'name': 'shop', 'status': 'online', 'port': 1, 'runtime': 'python', 'domain': 'x'}], 'cpu': 8.7, 'cores': 4, 'load': [1.71, 1, 1],
            'cpu_temp': {'celsius': 39, 'high': 85}, 'ram': {'pct': 56.8, 'used': 4.35, 'total': 7.65}, 'disks': [{'path': '/', 'pct': 38.7, 'used': 86, 'total': 222.6}],
            'mounts': [], 'smart': [], 'uptime': '1h 39m', 'db_exists': True, 'db_integrity': True, 'internet': True, 'dns': True, 'cloudflare': True}
ALERT = {'name': 'shop', 'kind': 'backup', 'message': 'Scheduled backup failed'}
# name: (watcher findings, what the status card must say, what the server card must say, lines in the list)
CASES = {
    'nothing wrong': ({}, 'Everything is healthy', '', 0),
    'two failed units': ({'failed': ['apt-daily.service', 'snapd.service']}, '2 warnings', '2 warnings', 2),
    'a failed unit and an alert': ({'failed': ['snapd.service'], 'alerts': [ALERT]}, '1 error · 1 warning', '2 problems', 1),     # the Errors tab is open
    'old news about a service that runs again': ({'failed': ['shop.service'], 'alerts': [{'name': 'shop', 'kind': 'service', 'message': 'Service is failed'}]}, 'Everything is healthy', '', 0),
}

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for name, (found, title, label, lines) in CASES.items():
            ctx = browser.new_context(viewport={'width': 394, 'height': 859}, device_scale_factor=2, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
            def fleet(route, request, found=found):
                data = route.fetch().json()
                for s in data['servers']:
                    s['status'] = 'up'; s['metrics'] = dict({'ats': None, 'cpu': 2.1, 'cpu_temp': 45, 'memory': 100, 'disk': 100}, **(found if s['local'] else {}))
                data['watcher']['stale'] = False
                route.fulfill(json=data)
            page.route('**/api/fleet', fleet); page.route('**/api/overview*', lambda r: r.fulfill(json=OVERVIEW))
            login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('.vw-srv.current'); page.wait_for_timeout(1500)
            got = page.locator('#ovStatusTitle').inner_text(), page.locator('.vw-srv.current .vw-srv-f').inner_text().strip(), page.locator('#ovIssues li').count()
            check(got == (title, label, lines), f'{name}: both cards say the same  {got}')
            for width in (360, 394, 768, 1024, 1440):
                page.set_viewport_size({'width': width, 'height': 859})
                out = page.evaluate("[...document.querySelectorAll('.vw-srv')].flatMap(c=>[...c.querySelectorAll('.vw-srv-m > span')].filter(s=>s.getBoundingClientRect().right>c.getBoundingClientRect().right-8).map(s=>s.textContent))")
                check(not out, f'{name}: every figure is inside its card at {width}px' + (f'  {out}' if out else ''))
            page.set_viewport_size({'width': 394, 'height': 859})
            if os.environ.get('SHOTS'): page.screenshot(path=os.path.join(os.environ['SHOTS'], name.replace(' ', '-') + '.png'))
            if found.get('alerts') and lines:
                page.locator('#ovIssues button', has_text='Alerts').click()
                check(page.locator('#act-alerts').is_visible(), f'{name}: the Alerts button opens Activity → Alerts')
            check(not errors, f'{name}: no uncaught errors' + (f'  {errors[:2]}' if errors else ''))
            ctx.close()
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
