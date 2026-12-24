"""Settings → AI access, and the approval banner every page shows while an AI request waits.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_ai_access.py     (SHOTS=<dir> saves screenshots)
"""
import os, re, sys, threading
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
import ats_ai_access as ai
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []
LEAN = ['--disable-gpu', '--in-process-gpu', '--no-zygote', '--renderer-process-limit=1', '--disable-site-isolation-trials',
        '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--num-raster-threads=1', '--mute-audio']


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def shot(page, name):
    if os.environ.get('SHOTS'): page.screenshot(path=os.path.join(os.environ['SHOTS'], name + '.png'), full_page=True)


store = fixture.primary
ai.save(store, {'enabled': True, 'rules': {'create': 'ask'}})
ai.record(store, 'services.get', {'name': 'charge-api'}, 'read', 'done', 'claude-code')
failed = ai.record(store, 'services.deploy', {'name': 'charge-api', 'domain': 'api.bharathevhub.com'}, 'create', 'failed', 'claude-code',
                   "Service start failed: 'charge-api' is not active afterwards")
ai.record(store, 'ats.update', {}, '', 'refused', 'claude-code', 'not available to AI sessions')
waiting = ai.record(store, 'services.deploy', {'name': 'charge-ocpp', 'domain': 'ocpp.bharathevhub.com', 'env': {'CHARGE_ROLE': 'gateway'}},
                    'create', 'pending', 'claude-code')
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox'] + LEAN}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_timeout(1500)
        banner = page.locator('#aiAskBanner')
        check(banner.is_visible() and 'services.deploy · charge-ocpp' in banner.inner_text(), 'the Overview shows the waiting request')
        shot(page, 'overview-banner')
        banner.locator('button').click(); page.wait_for_timeout(800)
        check(page.locator('#st-ai').is_visible(), 'Review opens Settings → AI access')
        check(page.locator('.ai-acc-pending .ai-acc-req').count() == 1, 'one request waits for the owner')
        check('gateway' not in page.locator('#st-ai').inner_text(), 'environment values never appear')
        check(page.locator('.ai-acc-history .ai-acc-req').count() == 3, 'the three earlier requests are listed')
        check('is not active afterwards' in page.locator('.ai-acc-history').inner_text(), 'a failure shows its reason')
        check(page.locator('#stAiNavState').inner_text() == 'On', 'the menu says On')
        shot(page, 'settings-desktop')
        page.locator('.ai-acc-pending button', has_text='Approve').click(); page.wait_for_timeout(1200)
        check(ai.status(store, waiting['id'])['status'] == 'approved', 'Approve approves it in ATS')
        check(page.locator('.ai-acc-pending').count() == 0, 'nothing waits any more')
        page.evaluate('window.atsAiAccess.poll()'); page.wait_for_timeout(600)
        check(banner.is_hidden(), 'the banner goes away')
        page.locator('.ai-acc-rule select').nth(5).select_option('off'); page.wait_for_timeout(800)
        check(ai.load(store)['rules']['delete'] == 'off', 'changing a rule saves it')
        page.locator('.ai-acc-head button').click(); page.wait_for_timeout(800)
        check(not ai.load(store)['enabled'] and page.locator('.ai-acc-rule select').first.is_disabled(), 'Turn off stops everything and locks the rules')
        page.locator('.ai-acc-head button').click(); page.wait_for_timeout(800)
        page.set_viewport_size({'width': 390, 'height': 844}); page.wait_for_timeout(400)
        check(not page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth'), 'no sideways scrolling at 390px')
        small = page.evaluate("""() => [...document.querySelectorAll('#st-ai button, #st-ai select')].filter(e => e.offsetParent && e.getBoundingClientRect().height < 36).map(e => e.textContent.trim().slice(0, 20))""")
        check(not small, f'tap targets at least 36px tall {small}')
        shot(page, 'settings-phone')
        page.evaluate("document.documentElement.dataset.theme = 'light'"); page.wait_for_timeout(200)
        shot(page, 'settings-phone-light')
        check(not errors, 'no uncaught errors' + (f'  {errors[:2]}' if errors else ''))
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
sys.exit(0 if results and all(results) else 1)
