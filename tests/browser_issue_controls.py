"""Overview status card: Minimise folds the list to its headline, Hide puts one known warning away, in a real browser.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_issue_controls.py     (BROWSER_EXECUTABLE may select Chromium)

A warning hidden while its figure moves stays hidden; the same issue turning into an error comes back. Hidden issues leave the
headline and the server card's count. Both choices survive a reload. Temporary fixtures only. Exit status: 0 all pass, 1 a failure.
"""
import copy, os, re, sys, threading
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []
OVERVIEW = {'services': [{'name': 'shop', 'status': 'online', 'port': 1, 'runtime': 'python', 'domain': 'x'}], 'cpu': 8.7, 'cores': 4, 'load': [0.5, 1, 1],
            'ram': {'pct': 40, 'used': 3, 'total': 7.65}, 'disks': [{'path': '/', 'pct': 80.2, 'used': 178, 'total': 222.6}],
            'mounts': [], 'smart': [], 'uptime': '1h 39m', 'db_exists': True, 'db_integrity': True, 'internet': True, 'dns': True, 'cloudflare': True}
state = {'overview': copy.deepcopy(OVERVIEW)}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 394, 'height': 859}, device_scale_factor=2, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))

        def fleet(route, request):
            data = route.fetch().json()
            for s in data['servers']:
                s['status'] = 'up'; s['metrics'] = dict({'ats': None, 'cpu': 2.1, 'memory': 40, 'disk': 80}, **({'failed': ['coturn.service']} if s['local'] else {}))
            data['watcher']['stale'] = False
            route.fulfill(json=data)
        page.route('**/api/fleet', fleet); page.route('**/api/overview*', lambda r: r.fulfill(json=state['overview']))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('.vw-srv.current'); page.wait_for_timeout(1500)
        title = lambda: page.locator('#ovStatusTitle').inner_text()
        card = lambda: page.locator('.vw-srv.current .vw-srv-f').inner_text().strip()
        check(title() == '2 warnings' and page.locator('#ovIssues li').count() == 2, f'starts with the disk and coturn warnings  {title()!r}')

        page.locator('#ovIssues li', has_text='coturn').locator('[data-mute]').click()
        check(title() == '1 warning' and '1 hidden' in page.locator('#ovStatusSub').inner_text(), f'Hide takes coturn out of the headline  {title()!r}')
        check(card() == '1 warning', f'the server card agrees  {card()!r}')
        check(page.locator('#ovIssues li', has_text='coturn').count() == 0 and page.locator('[data-unmute]').is_visible(), 'the list offers Show hidden')

        page.locator('#ovIssues li', has_text='Disk /').locator('[data-mute]').click()
        check(title() == 'Everything is healthy', f'with both hidden the card is healthy  {title()!r}')
        state['overview']['disks'][0]['pct'] = 84.6; page.wait_for_timeout(6500)
        check(title() == 'Everything is healthy', 'a hidden warning stays hidden while its figure moves (80% → 85%)')
        state['overview']['disks'][0]['pct'] = 93.1; page.wait_for_timeout(6500)
        check(title() == '1 problem needs attention', f'the same disk turning into an error comes back  {title()!r}')

        page.reload(); page.wait_for_selector('.vw-srv.current'); page.wait_for_timeout(1500)
        check(page.locator('#ovIssues li', has_text='coturn').count() == 0, 'what was hidden stays hidden after a reload')
        page.locator('[data-unmute]').click()
        check(page.locator('#ovIssues li', has_text='coturn').count() == 1, 'Show hidden brings everything back')

        page.locator('#ovMin').click()
        check(not page.locator('#ovIssues').is_visible() and title() == '2 problems need attention' and page.locator('#ovMin').inner_text() == 'Show 2',
              f"Minimise folds the list and keeps the headline  {page.locator('#ovMin').inner_text()!r}")
        page.reload(); page.wait_for_selector('.vw-srv.current'); page.wait_for_timeout(1500)
        check(not page.locator('#ovIssues').is_visible(), 'minimised stays minimised after a reload')
        page.locator('#ovMin').click()
        check(page.locator('#ovIssues').is_visible() and page.locator('#ovMin').inner_text() == 'Minimise', 'Show opens the list again')
        for width in (360, 1440):
            page.set_viewport_size({'width': width, 'height': 859})
            over = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            check(not over, f'no sideways scrolling at {width}px')
        if os.environ.get('SHOTS'):
            page.set_viewport_size({'width': 394, 'height': 859}); page.locator('#ovStatus').screenshot(path=os.path.join(os.environ['SHOTS'], 'issue-controls.png'))
        check(not errors, 'no uncaught errors' + (f'  {errors[:2]}' if errors else ''))
        ctx.close(); browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
