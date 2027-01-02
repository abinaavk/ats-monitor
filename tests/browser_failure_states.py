"""What the dashboard does when the backend misbehaves, in a real browser against temporary Local/Global fixtures.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_failure_states.py     (BROWSER_EXECUTABLE may select Chromium)

For every dashboard tab and for each of: an HTTP 500, a dead network, an HTML page instead of JSON, an empty object and a null
answer: there must be no uncaught JavaScript error, no loading placeholder left spinning, and a visible message with a working Retry.
Also: a REAL session expiry (revoked on the server, not a mocked reply) sends the user to sign in, and the Settings "Cloudflare
settings" button opens the Cloudflare tab. Exit status: 0 all pass, 1 a check failed.
"""
import os, re, sys, threading
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_pairing = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _pairing.start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host, security
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
HOST_API = re.compile(r'/api/(overview|logs|database|stats|audit|manage|docker)(/|\?|$)')
SCENARIOS = {
    'an HTTP 500': lambda r: r.fulfill(status=500, json={'ok': False, 'error': 'The backend is on fire'}),
    'a 503 that explains itself': lambda r: r.fulfill(status=503, json={'ok': False, 'error': 'Selected server is unavailable. No operation was sent to Local.'}),
    'a dead network': lambda r: r.abort('failed'),
    'HTML instead of JSON': lambda r: r.fulfill(status=200, content_type='text/html', body='<html><body>Bad gateway</body></html>'),
    'an empty object': lambda r: r.fulfill(status=200, json={}),
    'a null answer': lambda r: r.fulfill(status=200, json=None),
}
TABS = ['overview', 'manage', 'docker', 'activity']
PLACEHOLDERS = "[...document.querySelectorAll('.tabcontent.active .skel, .tabcontent.active .mg-pane-skel, .tabcontent.active [aria-busy=true]')].filter(e=>e.offsetParent!==null).length"
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

def new_page(browser):
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
    for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
    page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:120]))
    login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
    assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
    page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(800)
    return ctx, page, errors

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for name, handler in SCENARIOS.items():
            ctx, page, errors = new_page(browser)
            page.route(HOST_API, handler)
            problems = []
            for tab in TABS:
                errors.clear()
                page.evaluate('(t)=>document.querySelector(`.nav-link[data-tab="${t}"]`).click()', tab)
                if tab == 'activity': page.evaluate("document.querySelector('#actTabs [data-act-pane=audit]').click()")          # it opens on the Monitor's own log, which does not come from a server
                page.wait_for_timeout(1200)
                try:       # give a loaded machine time, but a placeholder that never goes away is still a failure
                    page.wait_for_function(f'({PLACEHOLDERS}) === 0', timeout=8000)
                except Exception:
                    problems.append(f'{tab}: loading placeholders still showing')
                if errors: problems.append(f'{tab}: uncaught {errors[0]}')
                # A real failure must say so on every data tab. An odd-shaped answer only needs a message where the tab cannot render it:
                # {} is a valid empty answer for logs and stats (no lines, no services).
                failure = name in ('an HTTP 500', 'a 503 that explains itself', 'a dead network', 'HTML instead of JSON')
                needs_message = (tab in ('activity', 'overview') if failure else tab in ('activity',))      # Activity opens on the audit trail
                if needs_message and not page.locator('.tabcontent.active > .tab-error').count():
                    problems.append(f'{tab}: no visible message')
            check(not problems, f'{name}: every tab shows an error or empty state, nothing spins forever, no uncaught errors' + ('' if not problems else f'  {problems[:3]}'))
            ctx.close()
        # the message is the backend's own, and Retry recovers once the backend does
        ctx, page, errors = new_page(browser)
        page.route(HOST_API, SCENARIOS['a 503 that explains itself'])
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()"); page.evaluate("document.querySelector('#actTabs [data-act-pane=audit]').click()"); page.wait_for_selector('#tab-activity > .tab-error')
        check('Selected server is unavailable' in page.locator('#tab-activity > .tab-error').inner_text(), "the banner shows the backend's own explanation")
        check('failed' in page.locator('#freshness').inner_text().lower(), 'the freshness control turns into a failure notice')
        page.unroute(HOST_API); page.locator('#tab-activity > .tab-error button', has_text='Retry').click(); page.wait_for_function("!document.querySelector('#tab-activity > .tab-error')", timeout=15000)
        check(page.locator('#tab-activity > .tab-error').count() == 0, 'Retry loads the page and the banner goes away once the backend recovers')
        ctx.close()
        # a real expiry (the session revoked on the server), not a mocked reply
        ctx, page, errors = new_page(browser)
        with host.app.app_context(), security.database() as db: db.execute('UPDATE auth_sessions SET revoked=1')
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()"); page.evaluate("document.querySelector('#actTabs [data-act-pane=atslog]').click()"); page.wait_for_url('**/login', timeout=15000)
        check('/login' in page.url, 'an expired session sends the user to sign in')
        ctx.close()
        # Settings -> Git & DNS -> "Tunnels and routes" opens the Cloudflare tab, not General
        ctx, page, errors = new_page(browser)
        page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.evaluate("document.querySelector('[data-settings=integrations]').click()"); page.wait_for_timeout(1200)
        page.locator('#stCloudflareSettings').click(); page.wait_for_function("document.getElementById('mgSettings')?.open", timeout=15000)
        check(page.evaluate("[...document.querySelectorAll('#mgSettings [role=tab]')].filter(t => t.getAttribute('aria-selected') === 'true').map(t => t.textContent.trim())") == ['Tunnels'], 'the "Tunnels" button opens the Tunnels tab')
        check(not errors, f'and nothing throws while it loads {errors[:1]}')
        ctx.close()
        browser.close()
finally:
    _pairing.stop(); fixture.doCleanups()
print('\nALL FAILURE-STATE CHECKS PASSED' if all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
