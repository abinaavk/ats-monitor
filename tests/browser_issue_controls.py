"""Overview status card: Errors / Warnings / Muted tabs, a fold chevron, and ⋯ on each row to mute it, in a real browser.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_issue_controls.py     (BROWSER_EXECUTABLE may select Chromium)

Mutes are kept on the Local, so a second browser sees them too, and Settings → Alerts lists them with Unmute. A muted
warning that turns into an error shows again. Temporary fixtures only. Exit status: 0 all pass, 1 a check failed.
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
SHOTS = os.environ.get('SHOTS')


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def device(browser):
    ctx = browser.new_context(viewport={'width': 394, 'height': 859}, device_scale_factor=2, service_workers='block')
    for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
    page = ctx.new_page(); page.errors = []; page.on('pageerror', lambda e: page.errors.append(str(e)[:160]))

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
    return ctx, page


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx, page = device(browser)
        title = lambda: page.locator('#ovStatusTitle').inner_text()
        tabs = lambda pg=page: [t.inner_text().replace('\n', ' ') for t in pg.locator('#ovTabs [role=tab]').all()]
        rows = lambda pg=page: [r.locator('.ov-issue-t').inner_text() for r in pg.locator('#ovIssues > li').all()]
        selected = lambda: page.locator('#ovTabs [aria-selected=true]').inner_text().replace('\n', ' ')

        check(title() == '2 warnings' and tabs() == [] and len(rows()) == 2, f'two warnings are simply listed, no tabs for one kind  {title()!r} {tabs()}')
        if SHOTS: page.locator('#ovStatus').screenshot(path=os.path.join(SHOTS, 'issues-1-start.png'))
        coturn = page.locator('#ovIssues > li', has_text='coturn')
        coturn.locator('.ov-more').click()
        check(coturn.locator('.ov-issue-menu').is_visible() and coturn.locator('.ov-more').get_attribute('aria-expanded') == 'true', '⋯ unfolds the mute choices under that row only')
        if SHOTS: page.locator('#ovStatus').screenshot(path=os.path.join(SHOTS, 'issues-2-menu.png'))
        page.wait_for_timeout(5500)
        check(page.locator('#ovIssues .ov-issue-menu').count() == 1, 'the open choices survive the 5-second refresh')
        coturn.locator('[data-for=fixed]').click(); page.wait_for_timeout(500)
        check(title() == '1 warning' and tabs() == ['Warnings 1', 'Muted 1'] and '1 muted' in page.locator('#ovStatusSub').inner_text(), f'Until fixed moves it to Muted  {title()!r} {tabs()}')
        check(page.locator('.vw-srv.current .vw-srv-f').inner_text().strip() == '1 warning', 'the server card counts only what is not muted')
        page.locator('#ovTabs [data-tab=muted]').click()
        check(rows() == ['System service coturn.service has failed: run systemctl status coturn.service to see why\nMuted until fixed'], f'the Muted tab says until when  {rows()}')

        mutes = ctx.request.get(origin + '/api/mutes').json()['mutes']
        check([(m['key'], m['until']) for m in mutes] == [('unit:coturn.service', 'fixed')], f'the mute is saved on the server  {mutes}')
        ctx2, other = device(browser)
        check(tabs(other) == ['Warnings 1', 'Muted 1'] and not any('coturn' in r for r in rows(other)), 'another device sees it muted too')
        ctx2.close()

        page.locator('#ovTabs [data-tab=warn]').click()
        disk = page.locator('#ovIssues > li', has_text='Disk /'); disk.locator('.ov-more').click(); disk.locator('[data-for="1d"]').click(); page.wait_for_timeout(500)
        check(title() == 'Everything is healthy' and '2 muted' in page.locator('#ovStatusSub').inner_text() and len(rows()) == 2, f'with both muted the card is healthy and lists them as muted  {title()!r}')
        state['overview']['disks'][0]['pct'] = 84.6; page.wait_for_timeout(6500)
        check(title() == 'Everything is healthy', 'a muted warning stays muted while its figure moves (80% → 85%)')
        state['overview']['disks'][0]['pct'] = 93.1; page.wait_for_timeout(6500)
        check(title() == '1 error' and selected() == 'Errors 1', f'the same disk turning into an error comes back, in Errors  {title()!r}')
        if SHOTS: page.locator('#ovStatus').screenshot(path=os.path.join(SHOTS, 'issues-3-error.png'))

        page.locator('#ovTabs [data-tab=muted]').click()
        m = page.locator('#ovIssues > li', has_text='coturn'); m.locator('.ov-more').click(); m.locator('[data-unmute]').click(); page.wait_for_timeout(500)
        check(tabs() == ['Errors 1', 'Warnings 1'], f'Unmute brings it back  {tabs()}')

        page.locator('#ovFold').click()
        check(not page.locator('#ovTabs').is_visible() and not page.locator('#ovIssues').is_visible() and title() == '1 error · 1 warning'
              and page.locator('#ovFold').get_attribute('aria-expanded') == 'false', 'the chevron folds the card to its headline')
        page.wait_for_timeout(400)
        if SHOTS: page.locator('#ovStatus').screenshot(path=os.path.join(SHOTS, 'issues-4-folded.png'))
        page.reload(); page.wait_for_selector('.vw-srv.current'); page.wait_for_timeout(1500)
        check(not page.locator('#ovIssues').is_visible(), 'folded stays folded after a reload')
        page.locator('#ovFold').click()
        check(page.locator('#ovIssues').is_visible(), 'the chevron opens it again')

        page.locator('#ovTabs [data-tab=warn]').focus(); page.keyboard.press('ArrowLeft')
        check(selected() == 'Errors 1', 'arrow keys move between tabs')

        page.locator('#ovTabs [data-tab=warn]').click()
        row = page.locator('#ovIssues > li', has_text='coturn'); row.locator('.ov-more').click(); row.locator('[data-for="1h"]').click(); page.wait_for_timeout(800)
        keys = sorted(m['key'] for m in ctx.request.get(origin + '/api/mutes').json()['mutes'])
        check(keys == ['disk:/', 'unit:coturn.service'], f'1 hour is saved too, beside the disk muted as a warning  {keys}')
        page.set_viewport_size({'width': 1280, 'height': 900})
        page.locator('.nav-link[data-tab="settings"]').click(); page.locator('[data-settings="alerts"]').evaluate('e => e.click()')
        page.locator('#fleetMutes', has_text='(2)').wait_for(timeout=10000)          # it reads the list again when the section opens
        text = page.locator('#fleetMutes').inner_text()
        check('Muted issues (2)' in text and 'coturn' in text and 'Local' in text and 'Unknown server' not in text and 'warning level only' in text,
              f'Settings → Alerts lists both, with the server and level  {text!r}')
        if SHOTS: page.locator('#fleetMutes').screenshot(path=os.path.join(SHOTS, 'issues-5-settings.png'))
        for _ in range(2):
            page.locator('#fleetMutes button', has_text='Unmute').first.click(); page.wait_for_timeout(800)
        check(page.locator('#fleetMutes li').count() == 0 and ctx.request.get(origin + '/api/mutes').json()['mutes'] == [], 'Unmute there removes it everywhere')

        page.locator('.nav-link[data-tab="overview"]').click(); page.wait_for_timeout(800)
        for width in (360, 768, 1440):
            page.set_viewport_size({'width': width, 'height': 859})
            over = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            check(not over, f'no sideways scrolling at {width}px')
        check(not page.errors, 'no uncaught errors' + (f'  {page.errors[:2]}' if page.errors else ''))
        ctx.close(); browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
