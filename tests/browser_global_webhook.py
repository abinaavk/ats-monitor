"""A service on a Global: its Git & Webhook tab shows the URL and secret like a Local service's, and connects in one click.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_global_webhook.py     (BROWSER_EXECUTABLE may select Chromium)

Also checks that delivery times are shown as the reader's own date and time (they are stored in UTC).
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
HOOK = {'service': {'branch': 'main', 'auto_update': True, 'last_events': [
            {'timestamp': '2026-12-16 17:12:07', 'event': 'push', 'ref': 'refs/heads/main', 'commit': 'a' * 40, 'result': 'updated', 'message': 'Service restarted'}]},
        'listener': {'centralized': True}}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block', timezone_id='Asia/Kolkata', locale='en-GB')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        ctx.add_init_script(f"localStorage.setItem('ats.activeServer', '{fixture.node['id']}')")
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        page.route('**/api/manage/services/global-service/webhook', lambda r: r.fulfill(json={'ok': True, 'data': HOOK}))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_timeout(1500)
        page.locator('.nav-link[data-tab="manage"]').click(); page.wait_for_timeout(800)
        page.evaluate("window.openPanel('global-service', 'hook')")
        page.wait_for_selector('[data-hk="connect"]', timeout=15000)
        hook = page.locator('#mgHook')
        check('not connected' in hook.inner_text() and 'https://hooks.example.com/webhook/global-service' in hook.inner_text(),
              'before connecting: the payload URL and "not connected", in the tab itself')
        if os.environ.get('SHOTS'): hook.screenshot(path=os.path.join(os.environ['SHOTS'], 'global-hook-before.png'))
        page.locator('[data-hk="connect"]').click()
        page.wait_for_selector('[data-hk="rotate-central"]', timeout=15000)
        secret = page.locator('#hkSecret').inner_text()
        check(re.fullmatch('[0-9a-f]{64}', secret) is not None and 'connected' in hook.inner_text() and 'owner/repo' in hook.inner_text(),
              'Connect creates the secret and shows it at once, with the repository it read from the Global')
        page.locator('[data-hk="reveal"]').click()
        check('•' in page.locator('#hkSecret').inner_text(), 'Reveal / Hide works like a Local service')
        when = page.locator('td[data-label="When"]').first.inner_text()
        check('16 Dec' in when and '10:42 PM' in when.replace('\xa0', ' '), f'the delivery at 17:12 UTC shows as 22:42 in India  {when!r}')
        if os.environ.get('SHOTS'): hook.screenshot(path=os.path.join(os.environ['SHOTS'], 'global-hook-after.png'))
        page.on('dialog', lambda d: d.accept())
        page.locator('[data-hk="rotate-central"]').click(); page.locator('.mg-dlg-confirm, dialog[open] button:has-text("Rotate secret")').last.click()
        page.wait_for_timeout(1200); page.locator('[data-hk="reveal"]').click()
        check(page.locator('#hkSecret').inner_text() != secret, 'Rotate secret gives a new one')
        check(not errors, 'no uncaught errors' + (f'  {errors[:2]}' if errors else ''))
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
