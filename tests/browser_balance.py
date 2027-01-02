"""Settings → Load balancing in a real browser, against the pretend servers of test_balance.py.

PYTHONPATH=<deps>:.:../ats:tests ATS_MODULE_DIR=../ats python3 tests/browser_balance.py [folder for pictures]
(BROWSER_EXECUTABLE may select Chromium)
"""
import logging, os, re, sys, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_balance import ROOT, SCRIPT

tmp = tempfile.TemporaryDirectory()
os.environ.update(MONITOR_ROOT=str(ROOT), MONITOR_CONTROL_DB=tmp.name + '/registry.sqlite3', ATS_SECURITY_DB=tmp.name + '/security.sqlite3',
                  ATS_ACCESS_PASSWORD='password', ATS_MONITOR_JOBS_DIR=tmp.name + '/jobs')
exec(SCRIPT.split('\nclass Tests(')[0])                      # the fake servers, and the Monitor in control mode
pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None
results = []
logging.getLogger('werkzeug').setLevel(logging.ERROR)


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def shot(page, name):
    if pictures:
        page.locator('#st-balance').screenshot(path=str(pictures / (name + '.png')))


monitor = balance._store()
alpha, beta, gamma = Server('gaiaserver', A), Server('server-2'), Server('server-3')
monitor.kv_set('balance_worker', balance.time.time())
alpha.scan = {'verdict': 'data', 'reasons': [{'kind': 'sqlite', 'level': 'data', 'text': 'It keeps its database in a file on this server.', 'source': 'db.py:3'},
                                             {'kind': 'upload', 'level': 'data', 'text': '<img src=x onerror=alert(1)>', 'source': 'app.py:88'}]}
host.app.config['SESSION_COOKIE_SECURE'] = False            # this test is served over plain http
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)


def work():
    for g in balance.groups(monitor):
        balance.work_once(monitor, g['id'])


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); page.set_default_timeout(8000); errors, asked = [], []
        page.on('pageerror', lambda e: errors.append(str(e)[:200]))
        page.on('dialog', lambda d: (asked.append(d.message), d.accept()))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin + '/#settings/balance'); page.wait_for_timeout(1200)
        if not page.locator('#st-balance').is_visible():
            page.locator('.nav-link[data-tab="settings"]').click(); page.locator('#st-nav-balance').evaluate('e => e.click()')
        page.locator('#lbAdd').wait_for(state='visible')
        check('No site runs on several servers yet' in page.locator('#lbGroups').inner_text(), 'an empty list says so')
        check(page.locator('#lbStart').is_disabled(), 'nothing can start before a site is chosen')
        page.select_option('#lbMain', alpha.id)
        page.wait_for_function("document.querySelectorAll('#lbService option').length > 1 && !document.querySelector('#lbService').disabled")
        page.select_option('#lbService', 'demo'); page.locator('.lb-check').wait_for()
        warning = page.locator('#lbCheck').inner_text()
        check('stores data on its own server' in warning and 'db.py:3' in warning, 'local data is a clear warning with where it was found')
        check('<img src=x' in warning and page.locator('#lbCheck img').count() == 0, 'text from a site is shown as text, never as HTML')
        page.locator('#lbCopies label', has_text='server-2').click()
        check(page.locator('#lbStart').is_disabled(), 'a site with local data cannot start on the servers alone')
        page.locator('.lb-accept').click()
        check(page.locator('#lbStart').is_enabled(), 'it can once the warning is accepted')
        shot(page, '1-choose')
        page.locator('#lbStart').click(); page.locator('.lb-card').wait_for()
        check('gaiaserver and server-2' in asked[-1], 'starting names the servers it is about to change')
        work(); work(); page.locator('#freshness').click(); page.wait_for_timeout(500)
        rows = page.locator('.lb-server')
        check(rows.count() == 2 and all('Healthy' in t and 'aaaaaaa' in t and 'Takes visitors' in t for t in rows.all_inner_texts()), 'each copy shows its health, version and whether it takes visitors')
        check(page.locator('.lb-card .lb-check.lb-data').count() == 1, 'the data warning stays on the site')
        beta.healthy, beta.commit = False, B
        beta.fail['sync'] = 'Update failed deployment health checks; previous code restored'
        for _ in range(3): work()
        page.locator('#freshness').click(); page.wait_for_timeout(500)
        text = rows.nth(1).inner_text()
        check('Failing' in text and 'None sent here' in text and 'bbbbbbb' in text, 'a failing copy with another version shows both')
        shot(page, '2-failing')
        page.locator('.lb-card select').select_option(gamma.id); page.wait_for_timeout(500); work(); page.locator('#freshness').click(); page.wait_for_timeout(500)
        check(rows.count() == 3, 'another server can be added')
        beta.healthy, beta.commit = True, A; beta.fail.clear(); work()
        page.locator('#freshness').click(); page.wait_for_timeout(500)
        rows.nth(1).get_by_role('button', name='Take out').click()
        try: rows.nth(1).get_by_role('button', name='Put back').wait_for(timeout=10000)
        except Exception: pass                      # the check below says it
        check(beta.paused and rows.nth(1).get_by_role('button', name='Put back').count() == 1, 'a server can be taken out and put back')
        page.set_viewport_size({'width': 390, 'height': 844}); page.wait_for_timeout(300)
        check(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'nothing is cut off on a phone')
        small = page.evaluate("[...document.querySelectorAll('#st-balance button, #st-balance select')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).map(b => b.textContent.slice(0, 20))")
        check(not small, f'every control is big enough to tap  {small}')
        shot(page, '3-phone')
        page.get_by_role('button', name='Stop load balancing').click(); page.wait_for_timeout(300); work()
        page.locator('#freshness').click(); page.wait_for_timeout(500)
        check(page.locator('.lb-card').count() == 0 and alpha.role is None, 'stopping leaves the site on its main server')
        check(not errors, f'no script errors  {errors}')
        browser.close()
finally:
    server.shutdown(); tmp.cleanup()
sys.exit(0 if results and all(results) else 1)
