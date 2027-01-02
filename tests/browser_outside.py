"""The outside check's card in a real browser at PC and phone size: what is missing, turning on, its state, a test, a problem, turning off.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_outside.py
(BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps a picture of every screen)

Its answers come from the test (nothing is asked at Cloudflare). Exit status: 0 all pass, 1 a check failed."""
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
SHOTS, NOW, NEED = os.environ.get('SHOTS'), time.time(), ['Account > Workers Scripts > Edit', 'Account > D1 > Edit']
DENIED = "This Monitor's Cloudflare token may not do this yet."
results, sent, state = [], [], {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def answer(route):
    request = route.request; path = request.url.split('/api/outside-check')[1]; method = request.method
    if method != 'GET': sent.append((method, path, request.post_data_json if request.post_data else None))
    base = {'on': False, 'channels': ['ntfy', 'telegram'], 'cloudflare': True, 'need': NEED, 'choices': [5, 15, 30]}
    if state.get('deny') and method == 'POST': return route.fulfill(status=400, json={'ok': False, 'error': DENIED})
    if method == 'POST' and not path: state.update(on=True, state='starting')
    if method == 'DELETE': state.update(on=False)
    if path == '/test': state['testing'] = True
    if not state.get('on'): return route.fulfill(json={'ok': True, 'data': dict(base, **state.get('off', {}), note=None)})
    route.fulfill(json={'ok': True, 'data': dict(base, on=True, state=state['state'], after=(sent[-1][2] or {}).get('after', 5) if sent else 5, since=NOW, looked=NOW - 70, error=state.get('error'), testing=state.get('testing', False),
                        servers=[{'name': 'gaiaserver', 'sites': ['songs.example.com', 'a-very-long-name-for-a-site.example.com', 'drive.example.com']}, {'name': 'pi', 'sites': []}])})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            sent.clear(); state.clear(); state['off'] = {'channels': [], 'cloudflare': False}
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/outside-check'), answer)
            text = lambda: page.locator('#outsideCheck').inner_text()

            def shot(name):
                page.locator('#outsideCheck').scroll_into_view_if_needed(); page.wait_for_timeout(200)
                if SHOTS: page.locator('#outsideCheck').screenshot(path=f'{SHOTS}/{name}-{width}.png')
                wrong = page.evaluate("""() => { const d = document.querySelector('#outsideCheck'), right = innerWidth + 1; return document.documentElement.scrollWidth > right || [...d.querySelectorAll('*')].some(n => n.getBoundingClientRect().right > right)
                    || [...d.querySelectorAll('button, select')].some(n => n.getBoundingClientRect().height < (innerWidth > 900 ? 28 : 40)) || /\\b(undefined|NaN|null)\\b/.test(d.innerText); }""")
                check(not wrong, f'{width}px {name}: fits the screen and is big enough to press')

            page.goto(origin + '/#settings/alerts'); page.wait_for_selector('#outsideCheck .outside-steps'); shot('1-missing')
            check('Save an alert channel' in text() and 'Connect Cloudflare' in text() and page.locator('#outsideCheck').get_by_role('button', name='Turn on').is_disabled(), f'{width}px: says what is missing, and waits for it')
            state.pop('off'); state['deny'] = True; page.evaluate('atsOutside.load()'); page.wait_for_function("!document.querySelector('#outsideCheck .srv-primary').disabled")
            check(all(n in text() for n in NEED), f'{width}px: both permissions are named')
            page.select_option('#outsideCheck select', '15'); page.click('#outsideCheck .srv-primary'); page.wait_for_selector('.outside-error:visible'); shot('2-refused')
            check(DENIED in text(), f'{width}px: a refusal stays on the card')
            state.pop('deny'); page.click('#outsideCheck .srv-primary'); page.wait_for_selector('.outside-state.starting'); shot('3-starting')
            check(sent[-1] == ('POST', '', {'after': 15}), f'{width}px: turning on is sent')
            state['state'] = 'working'; page.evaluate('document.activeElement.blur(); atsOutside.load()'); page.wait_for_selector('.outside-state.working'); shot('4-working')
            check('ntfy and Telegram' in text() and 'pi has no site' in text(), f'{width}px: says where alerts go and what cannot be seen')
            page.get_by_role('button', name='Send a test').click(); page.wait_for_selector('text=Test is on its way'); check(sent[-1][:2] == ('POST', '/test'), f'{width}px: the test is asked for')
            state.update(state='problem', error='Cloudflare refused the token', testing=False); page.evaluate('document.activeElement.blur(); atsOutside.load()'); page.wait_for_selector('.outside-state.problem'); shot('5-problem')
            page.select_option('#outsideCheck select', '30'); page.wait_for_timeout(200); check(sent[-1] == ('PUT', '', {'after': 30}), f'{width}px: the time is changed')
            page.locator('#outsideCheck').get_by_role('button', name='Turn off').click(); page.wait_for_selector('#outsideCheck .outside-steps'); check(sent[-1][0] == 'DELETE', f'{width}px: it is turned off')
            check(not errors, f'{width}px: no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
