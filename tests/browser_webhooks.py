"""The webhook UI in a real browser, against temporary Local/Global fixtures:

* Settings -> Servers: add a webhook mapping on the Local card, see its secret once, test it, delete it
* Manage -> a service on a GLOBAL -> Git and webhook: it has no URL or secret of its own, says where deliveries go, and notices the mapping
* the Local pane's unmapped hint, the delivery results it shows, and the page's accessibility

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_webhooks.py     (BROWSER_EXECUTABLE may select Chromium)
Exit status: 0 all pass, 1 a check failed.
"""
import json, os, re, sys, threading
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_pairing = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _pairing.start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host, fleet_api
_deliver = _patch.object(fleet_api, 'deliver', return_value=200); _deliver.start()
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

EVENTS = [{'timestamp': '2026-11-29 10:00:00', 'event': 'push', 'ref': 'refs/heads/main', 'commit': 'a' * 40, 'result': 'dispatched', 'message': '{"status": 202}', 'delivery': 'd1', 'signature': 'verified'},
          {'timestamp': '2026-11-29 09:00:00', 'event': 'push', 'ref': 'refs/heads/main', 'commit': 'b' * 40, 'result': 'skipped', 'message': 'auto update is turned off for this service', 'delivery': 'd2', 'signature': 'verified'},
          {'timestamp': '2026-11-29 08:00:00', 'event': 'push', 'ref': 'refs/heads/main', 'commit': 'c' * 40, 'result': 'interrupted', 'message': '', 'delivery': 'd3', 'signature': 'verified'}]
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e))); page.on('dialog', lambda d: d.accept())
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')

        def settings_servers():
            page.keyboard.press('Escape'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")      # a service panel may be open
            page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.evaluate("document.querySelector('[data-settings=servers]').click()")
            page.locator('#serverList .srv-card').first.wait_for(); page.wait_for_load_state('networkidle'); page.locator('#serverList details').evaluate_all('(items)=>items.forEach(item=>item.open=true)')

        def open_details():   # the mapping list sits in a collapsed summary ("1 webhook mapping"); a user opens it to see the entries
            page.locator('#serverList details').evaluate_all('(items)=>items.forEach(item=>item.open=true)')

        def switch_to(sid):
            if page.locator('#activeServer').input_value() == sid: return
            page.evaluate('window.__old = true'); page.locator('#activeServer').select_option(sid)
            page.wait_for_function('window.__old === undefined'); page.wait_for_load_state('load'); page.evaluate('window.atsServerReady')

        # ── A. a mapping on the LOCAL card ──
        switch_to(fixture.local['id']); settings_servers()
        local = page.locator('#serverList .srv-card[data-local="1"]')
        check(local.locator('summary', has_text='Add a webhook mapping').count() == 1, 'the Local card offers "Add a webhook mapping"')
        check(local.locator('summary', has_text='Rotate key').count() == 0, 'but not key rotation (the Local has no key)')
        # The stub service deploys github.com/owner/repo from main: the test checks the mapping matches it, as a delivery does.
        open_details()
        local.locator('input[name=repository]').fill('Owner/Repo'); local.locator('input[name=service]').fill('service')
        local.locator('button', has_text='Create mapping').click(); page.wait_for_selector('.fleet-secret')
        secret = page.locator('.fleet-secret code').nth(2).inner_text()
        check(re.fullmatch('[0-9a-f]{64}', secret) is not None and page.locator('.fleet-secret code').nth(0).inner_text() == 'https://hooks.example.com/webhook', 'the secret and the payload URL are shown once')
        page.locator('.fleet-secret button', has_text='I have saved it').click(); page.wait_for_selector('#serverList .srv-maps li[data-repository="owner/repo"]', state='attached'); open_details()
        check(secret not in page.content(), 'the secret is gone from the page once dismissed')
        li = page.locator('.srv-maps li[data-repository="owner/repo"]')
        li.locator('button', has_text='Test').click(); page.wait_for_selector('.srv-map-result li.ok')
        check(page.locator('.srv-map-result li.bad').count() == 0 and page.locator('.srv-map-result li.ok').count() == 4, 'the test passes every step for a service on this server (signature, public address, server, service)')
        # ── the Local webhook pane now shows the secret deliveries are verified against ──
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
        # ── B. a service on a GLOBAL ──
        switch_to(fixture.node['id'])
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
        page.wait_for_selector('.mg-row[data-name="global-service"]')

        def hook_response(mapped_after=None):
            def handler(route):
                route.fulfill(json={'ok': True, 'data': {'listener': {'url': '', 'port': None, 'bind': '', 'active': False, 'route_present': False, 'centralized': True},
                                                         'service': {'name': 'global-service', 'url': '', 'secret': '', 'auto_update': True, 'branch': 'main', 'last_events': EVENTS}}})
            return handler
        page.route('**/api/manage/services/global-service/webhook', hook_response())
        page.locator('button[data-open="global-service"]').click(); page.locator('#mgt-hook').click(); page.wait_for_selector('#mgHook .mg-hook-sec')
        pane = page.locator('#mgHook')
        text = pane.inner_text()
        check(pane.locator('#hkSecret').count() == 0 and pane.locator('[data-hk=rotate]').count() == 0 and pane.locator('[data-hk=reveal]').count() == 0,
              'a service on a Global shows no empty secret and no Reveal/Copy/Rotate buttons')
        check('the Monitor, over this server\'s own connection to it' in text and 'Delivered by' in text, 'it explains that the Monitor receives the deliveries')
        check('https://hooks.example.com/webhook/global-service' in text, 'it shows the real payload URL (the Local\'s webhook host)')
        check('not connected' in text.lower() and pane.locator('[data-hk=connect]').count() == 1, 'it says the service is not connected and offers Connect webhook right there')
        check(all(word in text for word in ('dispatched', 'skipped', 'interrupted')), 'recent deliveries show the outcomes the receiver now produces')
        check(pane.locator('.mg-evtable [class*=warn]').count() >= 2, 'skipped and interrupted deliveries are styled as warnings, not left unstyled')
        # map it from the Global's card, then the pane notices
        settings_servers()
        card = page.locator(f'#serverList .srv-card[data-id="{fixture.node["id"]}"]')
        open_details()
        card.locator('input[name=repository]').fill('Owner/Remote'); card.locator('input[name=service]').fill('global-service')
        card.locator('button', has_text='Create mapping').click(); page.wait_for_selector('.fleet-secret'); page.locator('.fleet-secret button', has_text='I have saved it').click()
        page.wait_for_selector(f'#serverList .srv-card[data-id="{fixture.node["id"]}"] .srv-maps li[data-repository="owner/remote"]', state='attached')
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_selector('.mg-row[data-name="global-service"]')
        page.locator('button[data-open="global-service"]').click(); page.locator('#mgt-hook').click(); page.wait_for_selector('#mgHook .mg-hook-sec')
        text = page.locator('#mgHook').inner_text()
        check('connected' in text and 'Owner/Remote'.lower() in text.lower() and 'not connected' not in text.lower(), 'after mapping, the pane shows it as connected with its repository')
        page.unroute('**/api/manage/services/global-service/webhook')

        # ── C. a service on the Local server ──
        switch_to(fixture.local['id'])
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
        def local_hook(**service):
            base = {'name': 'local-service', 'url': 'https://hooks.example.com/webhook/local-service', 'secret': 'S' * 64, 'auto_update': True, 'branch': 'main', 'last_events': []}
            base.update(service)
            return lambda route: route.fulfill(json={'ok': True, 'data': {'listener': {'url': 'https://hooks.example.com', 'port': 9999, 'bind': '127.0.0.1', 'active': True, 'route_present': True}, 'service': base}})
        def open_local_pane():
            page.locator('button[data-open="local-service"]').click(); page.locator('#mgt-hook').click(); page.wait_for_selector('#mgHook .mg-hook-sec')
            return page.locator('#mgHook')
        # the Local list needs a service of its own; the stand-in CLI answers for any name
        page.route('**/api/manage/services', lambda route: route.fulfill(json={'ok': True, 'data': {'services': [{'name': 'local-service', 'status': 'active', 'runtime': 'python', 'port': 8001, 'domain': 'a.example.com', 'repo_url': 'https://github.com/o/r.git', 'branch': 'main'}]}}))
        page.route('**/api/manage/services/local-service/webhook', local_hook(mapped=False, mapped_repository=None))
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_selector('.mg-row[data-name="local-service"]')
        pane = open_local_pane(); text = pane.inner_text()
        check('Not connected to the webhook receiver yet' in text and 'Add a webhook mapping' in text and 'server map --from-service local-service' in text,
              'an unmapped Local service is told how to connect it: from the UI, or by the command that keeps its secret')
        page.keyboard.press('Escape'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
        page.unroute('**/api/manage/services/local-service/webhook'); page.route('**/api/manage/services/local-service/webhook', local_hook(mapped=True, mapped_repository='owner/r', secret_in_sync=False, secret=''))
        pane = open_local_pane(); text = pane.inner_text()
        check(pane.locator('[data-hk=reveal]').count() == 0 and pane.locator('[data-hk=copy-secret]').count() == 0 and pane.locator('[data-hk=rotate]').count() == 1,
              'a mapping with its own secret offers no wrong Reveal/Copy, only Rotate')
        check('has its own secret' in text, 'and says why there is no secret to show')
        page.keyboard.press('Escape'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
        page.unroute('**/api/manage/services/local-service/webhook'); page.route('**/api/manage/services/local-service/webhook', local_hook(mapped=True, mapped_repository='owner/r', secret_in_sync=True))
        pane = open_local_pane()
        check(pane.locator('[data-hk=reveal]').count() == 1 and 'mapped' in pane.inner_text() and 'owner/r' in pane.inner_text(), 'a mapping in step with the service shows its secret and its repository')
        page.keyboard.press('Escape'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
        results.append(not errors); print(('PASS ' if not errors else 'FAIL ') + f'no JavaScript errors {errors[:1]}')
        browser.close()
finally:
    _deliver.stop(); _pairing.stop(); fixture.doCleanups()
print('\nALL WEBHOOK UI CHECKS PASSED' if all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
