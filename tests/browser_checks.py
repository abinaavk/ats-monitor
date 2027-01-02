"""Pushes that wait for their checks at GitHub, in a real browser at PC and phone size: the Pushes card, the Overview and a service's page.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_checks.py
(BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps a picture of every screen)

The pushes come from the test; the pages and their requests are real. Exit status: 0 all pass, 1 a check failed."""
import os, re, sys, threading, time
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
SHOTS, NOW = os.environ.get('SHOTS'), time.time()
results, sent, state = [], [], {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def waiting(held=True):
    return {'repository': 'owner/shop', 'delivery': 'd-1', 'created': NOW - 900, 'state': 'held' if held else 'pending', 'held': held, 'server_id': state['sid'], 'service': state['service'], 'commit': '3f2a1bc' + '0' * 33,
            'text': 'GitHub did not run the checks: The job was not started because your spending limit needs to be increased' if held else 'Waiting for the checks at GitHub (tests)',
            'url': 'https://github.com/owner/shop/runs/1', 'looked': NOW}


def pushes(route):
    request = route.request; path = request.url.split('/api/pushes')[1]; method = request.method
    if method != 'GET': sent.append((method, path, request.post_data_json))
    ok = lambda data: route.fulfill(json={'ok': True, 'data': data})
    now = waiting(state['held']) if state['waits'] else None
    if path == '/release': state['waits'] = False; return ok({'service': 'shop'})
    if path == '/waiting': return ok({'waiting': [now] if now else []})
    if path: return ok({})
    return ok({'address': origin + '/webhook', 'old_address': None, 'checks': state['mode'], 'github': state['github'], 'catch_up': {'on': True, 'looked_at': NOW, 'problems': [], 'found': []},
               'connected': [{'repository': 'owner/a-repository-with-a-long-name', 'server_id': 'x', 'server': 'home', 'service': 'blog', 'branch': 'main', 'checks': 'go', 'waiting': None, 'last': {'at': NOW - 8000, 'result': 'updated', 'message': ''}},
                             {'repository': 'owner/shop', 'server_id': state['sid'], 'server': 'home', 'service': state['service'], 'branch': 'main', 'checks': None, 'waiting': now, 'last': {'at': NOW - 900, 'result': 'held' if state['held'] else 'waiting', 'message': ''}}]})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            sent.clear(); state.clear(); state.update(waits=True, held=True, mode='wait', github=True, sid='', service='global-service')
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e))); page.on('dialog', lambda d: d.accept())
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/pushes'), pushes)
            text = lambda sel: page.locator(sel).inner_text()

            def shot(name, sel):
                page.locator(sel).first.scroll_into_view_if_needed(); page.wait_for_timeout(200)
                if SHOTS: page.locator(sel).first.screenshot(path=f'{SHOTS}/{name}-{width}.png')
                wrong = page.evaluate("""s => { const d = document.querySelector(s), right = innerWidth + 1; return document.documentElement.scrollWidth > right || [...d.querySelectorAll('*')].some(n => n.offsetParent && n.getBoundingClientRect().right > right)
                    || [...d.querySelectorAll('.push-wait button, select')].some(n => n.offsetParent && n.getBoundingClientRect().height < (innerWidth > 900 ? 28 : 40)) || /\\b(undefined|NaN|null)\\b/.test(d.innerText); }""", sel)
                check(not wrong, f'{width}px {name}: fits the screen and is big enough to press')

            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_function('window.atsTarget && window.atsTarget.id')
            state['sid'] = page.evaluate('window.atsTarget.id'); page.reload(); page.wait_for_selector('#activeServer:not([disabled])')
            page.wait_for_selector('#tab-overview :text-matches("^Warnings|not live")'); warn = page.get_by_role('tab', name='Warnings')
            if warn.count(): warn.click()
            page.wait_for_function("document.body.innerText.includes('the newest push is not live')"); check('global-service: the newest push is not live' in text('body'), f'{width}px: the Overview says that a push is not live')
            if SHOTS: page.screenshot(path=f'{SHOTS}/1-overview-{width}.png')

            page.goto(origin + '/#settings/integrations'); page.reload(); page.wait_for_selector('#intPushes .push-wait'); shot('2-pushes', '#intPushCard')
            card = text('#intPushes')
            check('spending limit' in card and 'See it at GitHub' in card and 'not live' in card, f'{width}px: the card says why it is held')
            page.select_option('#intPushes .push-all select', 'go'); page.wait_for_timeout(200)
            check(sent[-1] == ('PUT', '/checks', {'mode': 'go'}), f'{width}px: the choice for all is sent')
            page.locator('#intPushes .push-own').nth(1).select_option('off'); page.wait_for_timeout(200); page.locator('#intPushes .push-own').first.select_option(''); page.wait_for_timeout(200)
            check(sent[-2:] == [('PUT', '/checks', {'mode': 'off', 'repository': 'owner/shop'}), ('PUT', '/checks', {'mode': None, 'repository': 'owner/a-repository-with-a-long-name'})], f'{width}px: one repository can differ, and go back')
            state['github'] = False; page.evaluate('atsPushes.load()'); page.wait_for_function("document.querySelector('#intPushes').innerText.includes('GitHub is not connected')"); check(True, f'{width}px: says when it cannot see the checks')

            state['held'] = False; page.evaluate("openPanel('global-service')"); page.wait_for_selector('#mgPushWait .push-wait'); shot('3-on-its-way', '#mgPushWait')
            check('On its way' in text('#mgPushWait') and '(tests)' in text('#mgPushWait'), f'{width}px: the service says what it waits for')
            state['held'] = True; page.evaluate("openPanel('global-service')"); page.wait_for_selector('#mgPushWait .held'); shot('4-held', '#mgPushWait')
            if SHOTS: page.screenshot(path=f'{SHOTS}/5-service-{width}.png')
            page.click('#mgPushWait button'); page.wait_for_function("!document.querySelector('#mgPushWait .push-wait')", timeout=15000)
            check(sent[-1] == ('POST', '/release', {'repository': 'owner/shop'}), f'{width}px: Deploy anyway is sent, and the note goes when it is live')
            check(not errors, f'{width}px: no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
