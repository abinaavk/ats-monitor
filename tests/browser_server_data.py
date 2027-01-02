"""What servers answer and what the pages make of it, in a real browser: PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_server_data.py

answers/servers.json holds the answers of two real ATS servers, a current one and one from before tunnels were listed, taken through a
Monitor they had joined. Only addresses and folders are changed. Exit status: 0 all pass, 1 a check failed.
"""
import copy, json, os, re, sys, threading, time
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
REAL = json.loads((Path(__file__).parent / 'answers' / 'servers.json').read_text())
CURRENT = REAL['current']['body']
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def with_(**changes):
    return dict(copy.deepcopy(CURRENT), disks=[], smart=[], **changes)


def two(first, second):
    return with_(tunnels=[{'name': 'home', 'active': first}, {'name': 'shops', 'active': second}], cloudflare=first and second)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        errors = []

        def new_page(width=1440):
            ctx = browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page = ctx.new_page(); page.on('pageerror', lambda e: errors.append(str(e)[:160]))
            return ctx, page

        # ── the Overview ──
        def overview(answer):
            ctx, page = new_page()
            page.route('**/api/overview*', lambda r: r.fulfill(json=answer))
            page.goto(origin); page.wait_for_selector('#ov-services .vw-row, #ov-services .vw-empty'); page.wait_for_timeout(700)
            for tab in ('warn', 'bad'):
                if page.locator(f'#ovStatus [data-tab-key="{tab}"]').count(): page.locator(f'#ovStatus [data-tab-key="{tab}"]').click()
            said = page.evaluate("['ovStatusTitle', 'ovStatusSub', 'ovIssues'].map(i => document.getElementById(i).innerText).join(' ')") + ' ' + (page.evaluate("JSON.stringify(vwIssues(vwLast, vwHistory(vwLast)).map(i => [i.tone, i.text]))"))
            page.evaluate("document.getElementById('ovChecks').open = true")
            checks, rail, services = page.locator('#mtGroups').inner_text(), page.locator('#ovNet').inner_text(), page.locator('#ov-services').inner_text()
            ctx.close()
            return said, checks, rail, services
        said, checks, rail, services = overview(with_())
        check('unnel' not in said and 'Tunnel' in rail and 'running' in checks, 'a running tunnel whose service is not called "cloudflared" is not reported as down')
        check('"warn","blog is stopped"' in said and 'blog is not running' not in said, 'a site that was stopped is a warning that says "stopped", not an error')
        check('stopped' in services, 'and its row says so')
        failed = with_(); failed['services'][0]['state'] = 'failed'
        said, _, _, services = overview(failed)
        check('"bad","blog is not running"' in said and 'failed' in services, 'a site that failed is an error')
        said, checks, rail, _ = overview(with_(tunnels=[], cloudflare=None))
        check('unnel' not in said and 'No tunnel' in rail and 'none on this server' in checks, 'a server without a tunnel has nothing broken')
        said, checks, _, _ = overview(two(True, False))
        check('Cloudflare tunnel shops is not running' in said and 'shops not running' in checks, 'of two tunnels, the one that is down is named')
        said, checks, _, _ = overview(two(True, True))
        check('unnel' not in said and 'all 2 running' in checks, 'two running tunnels are fine')
        said, checks, _, _ = overview(dict(REAL['old']['body'], cloudflare=True))
        check('unnel' not in said and 'running' in checks, 'an older ATS, which only says yes or no, is still understood')

        # ── the full log: an answer that comes late belongs to the list that was left ──
        ctx, page = new_page()
        def monitor_log(route): time.sleep(1.2); route.continue_()
        page.route('**/api/log?*', monitor_log)
        page.route('**/api/manage/log?*', lambda r: r.fulfill(json=REAL['log']['body']))
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()"); page.locator('#flSource [data-source=server]').click()
        page.wait_for_timeout(2500)
        rows = page.locator('#flList .vw-ev-a').all_inner_texts()
        check(len(rows) == len(REAL['log']['body']['data']['entries']) and all(r.strip() for r in rows), f'switching to the server\'s log shows its entries, each with its name  {rows[:2]}')
        ctx.close()

        # ── Settings ──
        for width in (1440, 390):
            ctx, page = new_page(width)
            page.goto(origin + '/#settings/alerts'); page.wait_for_selector('#fleetAlerts .alert-form'); page.wait_for_selector('#fleetBackup .backup-form', state='attached')
            page.evaluate("for (let i = 0; i < 3; i++) window.atsServers.refresh()"); page.wait_for_timeout(1500)
            check(page.locator('#fleetAlerts .alert-form').count() == 1 and page.locator('#fleetBackup .backup-form').count() <= 2 and page.locator('#fleetBackup h3').count() == 1,
                  f'{width}: reading the page again while it is still loading does not add its forms a second time')
            seen = {}
            for section in page.locator('#stNavList [data-settings]').evaluate_all('a => a.map(b => b.dataset.settings)'):
                page.locator(f'#stNavList [data-settings={section}]').evaluate('e => e.click()'); page.wait_for_timeout(250)
                refresh = page.locator('.st-panel:not([hidden]) button:visible').filter(has_text=re.compile('^Refresh$')).count()
                if refresh: seen[section] = refresh
            check(not seen, f'{width}: one refresh button for the page, none in the sections  {seen}')
            check(page.locator('#freshness').is_visible(), f'{width}: and it is there')
            page.locator('#stNavList [data-settings=account]').evaluate('e => e.click()'); page.wait_for_timeout(250)          # where a phone has it
            outs = page.locator('a:visible').filter(has_text=re.compile('^Sign out$')).count()
            check(outs == 1, f'{width}: one way to sign out at a time ({outs})')
            hidden = page.evaluate("[...document.querySelectorAll('[hidden]')].filter(e => getComputedStyle(e).display !== 'none').map(e => e.id || e.className)")
            check(not hidden, f'{width}: nothing hidden is shown  {hidden}')
            ctx.close()
        # ── every page and every part of Settings within reach, and what an action came to in view ──
        for width, height in ((360, 740), (1440, 900)):
            ctx, page = new_page(); page.set_viewport_size({'width': width, 'height': height})
            page.route('**/api/overview*', lambda r: r.fulfill(json=with_()))
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            bar = '.tabbar .tb-btn' if width < 900 else '.nav-links .nav-link'
            shown = page.evaluate("s => [...document.querySelectorAll(s)].filter(b => b.offsetParent && b.getBoundingClientRect().right <= innerWidth + 1).map(b => b.dataset.tab)", bar)
            pages = page.evaluate("[...document.querySelectorAll('.nav-links .nav-link')].map(b => b.dataset.tab)")
            if width < 900:
                page.locator('#tbMore').click(); tiles = [t.split('\n')[0] for t in page.locator('#finder .fd-tile').all_inner_texts()]; page.locator('#fdClose').click()
                shown += [t.lower() for t in tiles]
            missing = [t for t in pages if t not in shown]
            check(not missing, f'{width}px: every page has a button on the screen or under More  {missing}')
            page.evaluate("document.querySelector('.nav-link[data-tab=terminal]').click()"); page.wait_for_timeout(500)
            on_top = "(() => { const s = document.querySelector('#activeServer'), r = s.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === s; })()"
            check(page.evaluate(on_top), f'{width}px: the terminal leaves the server picker free, so another server can be chosen')
            page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.wait_for_timeout(500)
            empty = page.evaluate("[...document.querySelectorAll('#tab-settings select')].filter(s => s.closest('#st-balance, #st-move') && !s.options.length).map(s => s.id)")
            check(not empty, f'{width}px: a list with nothing to choose yet says what to choose first  {empty}')
            page.locator('#st-nav-app').evaluate('e => e.click()'); page.evaluate('scrollTo(0, 0)')
            if width > 900:
                cut = page.evaluate("[...document.querySelectorAll('.st-nav [data-settings]')].filter(b => b.getBoundingClientRect().bottom > innerHeight).map(b => b.dataset.settings)")
                check(not cut, f'{width}px: the whole list of settings fits on the screen  {cut}')
            page.locator('#st-nav-people').evaluate('e => e.click()'); page.locator('#st-people button', has_text='Add a person').click(); page.wait_for_selector('.acc-dialog')
            beside = page.evaluate("[...document.querySelectorAll('.acc-dialog label > input:is([type=checkbox],[type=radio])')].filter(i => i.offsetParent).every(i => i.getBoundingClientRect().right <= i.nextElementSibling.getBoundingClientRect().left)")
            check(beside, f'{width}px: a box to tick stands beside its words')
            page.keyboard.press('Escape'); page.evaluate("scrollTo(0, document.body.scrollHeight); document.querySelector('#stMessage').textContent = 'Saved.'"); page.wait_for_timeout(100)
            check(page.evaluate("(() => { const r = document.querySelector('#stMessage').getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight; })()"), f'{width}px: what an action in Settings came to is on the screen, wherever the page is scrolled to')
            page.locator('#stMessage').click(); check(page.locator('#stMessage').is_hidden(), f'{width}px: and goes away when it is pressed')
            ctx.close()
        # ── someone who may see and restart a service, and nothing more ──
        import security, accounts
        from werkzeug.security import generate_password_hash
        ctx, page = new_page()
        csrf = ctx.request.get(origin + '/api/settings').json()['csrf_token']
        made = ctx.request.post(origin + '/api/accounts', headers={'X-CSRF-Token': csrf, 'Origin': origin}, data={'password': 'password', 'username': 'maya', 'role': 'user', 'new_password': 'maya-password',
            'grants': [{'server': '*', 'kind': 'service', 'name': 'web', 'perms': ['read', 'control']}]})
        assert made.ok, made.text()
        ctx.close()
        with host.app.app_context(), security.database() as db: db.execute('UPDATE accounts SET must_change=0')
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
        assert ctx.request.post(origin + '/login', form={'username': 'maya', 'password': 'maya-password', 'csrf_token': csrf}).ok
        page = ctx.new_page(); page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        refused = []; page.on('response', lambda r: refused.append(r.url.split(origin)[-1]) if r.status == 403 else None)
        web = {'name': 'web', 'status': 'active', 'runtime': 'python', 'port': 8001, 'domain': 'web.example.com', 'repo_url': 'https://github.com/o/r.git', 'branch': 'main', 'workers': 2, 'max_memory_mb': 512, 'cpu_quota': 50,
               'env': {}, 'git': {}, 'cloudflare': {}, 'backups': {'count': 0, 'last': None}, 'database': {}, 'defaults': {}, 'limits': {}}
        page.route('**/api/manage/services', lambda r: r.fulfill(json={'ok': True, 'data': {'services': [dict(web, can=['read', 'control'])]}}))
        page.route('**/api/manage/services/web', lambda r: r.fulfill(json={'ok': True, 'data': web}))
        page.route('**/api/overview*', lambda r: r.fulfill(json=with_()))
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(1500)
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_selector('.mg-row[data-name=web]')
        page.evaluate("openPanel('web', 'config')"); page.wait_for_selector('#mgp-config .acc-readonly')
        open_fields = page.locator('#mgp-config').locator('input:enabled, select:enabled, textarea:enabled').count()
        check(open_fields == 0 and page.locator('#cf-save').is_hidden(), f'settings that cannot be saved cannot be typed into either ({open_fields} open)')
        check(page.locator('#mgActs [data-pa=restart]').is_visible() and page.locator('#mgActs [data-pa=stop]').is_visible(), 'what is allowed is there')
        page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close()); document.querySelector('.nav-link[data-tab=settings]').click()"); page.wait_for_timeout(800)
        titles = page.locator('#stNavList .st-group-title:visible').all_inner_texts()
        check('YOUR SERVERS' not in [t.upper() for t in titles], f'no heading over an empty group of settings  {titles}')
        check(not refused, f'the page asks for nothing that it will be refused  {refused}')
        ctx.close()
        check(not errors, f'no script errors  {errors}')
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
print('\nALL PASSED' if results and all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if results and all(results) else 1)
