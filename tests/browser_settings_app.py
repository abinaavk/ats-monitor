"""Settings: Workspace lists This server before Servers; Settings → App installs the app or says it is installed.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_settings_app.py     (BROWSER_EXECUTABLE may select Chromium)

A headless browser never offers a real install, so the test fires the same beforeinstallprompt event the browser would.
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
FAKE_OFFER = """() => { const e = new Event('beforeinstallprompt', {cancelable: true});
    e.prompt = async () => {}; e.userChoice = Promise.resolve({outcome: 'accepted'}); window.dispatchEvent(e); }"""


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_timeout(1200)
        check(page.locator('#pwaInstall').count() == 0, 'no install banner on the Overview any more')
        page.locator('.nav-link[data-tab="settings"]').click()
        order = page.locator('.st-group').first.locator('[data-settings]').evaluate_all('b => b.map(x => x.dataset.settings)')
        check(order == ['servers', 'general', 'alerts', 'backups', 'integrations'], f'Your servers: Servers, This server, Alerts, Backups, Git & DNS  {order}')
        page.locator('#st-nav-appearance').evaluate('e => e.click()')
        check(page.locator('#st-appearance').is_visible() and page.locator('#pwaCard').get_attribute('data-state') == 'manual'
              and page.locator('#pwaSteps li').count() >= 2, 'without an offer from the browser, This device explains how to install')
        page.evaluate(FAKE_OFFER)
        check(page.locator('#pwaInstallButton').is_visible() and page.locator('#pwaInstalledBadge').is_hidden(), 'when the browser offers it, This device shows Install')
        if os.environ.get('SHOTS'): page.locator('#pwaCard').screenshot(path=os.path.join(os.environ['SHOTS'], 'app-available.png'))
        page.locator('#pwaInstallButton').click(); page.wait_for_timeout(300)
        check(page.locator('#pwaInstalledBadge').is_visible() and page.locator('#pwaInstallButton').is_hidden()
              and page.locator('#stAppNavState').inner_text() == 'Theme. The app is installed', 'after installing: ✓ Installed, here and in the menu')
        page.reload(); page.wait_for_timeout(1200)
        page.locator('.nav-link[data-tab="settings"]').click(); page.locator('#st-nav-appearance').evaluate('e => e.click()')
        check(page.locator('#pwaInstalledBadge').is_visible(), 'still Installed after a reload')
        if os.environ.get('SHOTS'): page.locator('#pwaCard').screenshot(path=os.path.join(os.environ['SHOTS'], 'app-installed.png'))
        page.evaluate(FAKE_OFFER)
        check(page.locator('#pwaInstallButton').is_visible() and page.locator('#pwaInstalledBadge').is_hidden(), 'a new offer (the app was removed) shows Install again')
        page.set_viewport_size({'width': 360, 'height': 800})
        check(not page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth'), 'no sideways scrolling at 360px')
        check(not errors, 'no uncaught errors' + (f'  {errors[:2]}' if errors else ''))
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
