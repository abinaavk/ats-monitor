"""The "Back soon" page: its switch in Settings, and the page itself in front of a site that goes and comes back, in a real browser at PC and phone size.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_soon.py     (BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps pictures)
"""
import http.server, os, re, socket, sys, threading, time
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests
import ats_soon

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
SHOTS, results, sent, state = os.environ.get('SHOTS'), [], [], {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def answer(route):
    r = route.request; path = r.url.split('/api/manage')[1].split('?')[0]
    ok = lambda data: route.fulfill(json={'ok': True, 'data': data})
    if r.method != 'GET': sent.append((r.method, path, r.post_data_json))
    if path == '/soon' and not state['known']: return route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
    if path == '/soon':
        if r.method == 'PUT': state['soon'].update(r.post_data_json, down=[])
        return ok(state['soon'])
    if path == '/jobs': return ok({'jobs': []})
    if path == '/dependencies/install': return route.fulfill(status=409, json={'ok': False, 'code': 'busy', 'error': 'Busy'})      # what follows is not this test's
    return ok({})


class Site:
    """One address: the site while it is up, and ATS's page while it is not, as the kernel's rule arranges it."""
    def __init__(self):
        self.up, self.seen = False, []
        self.listener = socket.create_server(('127.0.0.1', 0)); self.origin = 'http://127.0.0.1:%d' % self.listener.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.listener.accept()
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        if not self.up: return ats_soon.answer(c)
        with c:
            head = c.recv(65536).split(b' ')[0]; body = b'<title>Shop</title><h1>The shop</h1>'
            c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % len(body) + (b'' if head == b'HEAD' else body))


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            sent.clear(); state.update(known=True, soon={'on': True, 'problem': None, 'install': None, 'down': ['shop', 'blog'], 'sites': 7})
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500, color_scheme='dark' if width < 500 else 'light')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/manage/'), answer)
            say = lambda ok, label: check(ok, f'{width}px: {label}')
            card = page.locator('#stSoon')

            def settings():
                page.goto('about:blank'); page.goto(origin + '/#settings/general'); page.locator('#stHostTools').wait_for(); page.wait_for_timeout(600)

            def shot(name):
                if SHOTS: page.wait_for_timeout(200); page.screenshot(path=f'{SHOTS}/soon-{name}-{width}.png', full_page=True)
                say(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'{name} fits the screen')

            settings()
            say(card.is_visible() and 'Visitors of shop and blog see it right now' in card.inner_text(), 'the card names the sites whose visitors see it')
            page.locator('#stSoon summary').click(); say('never hides an outage' in card.inner_text(), 'it says what it does not do')
            shot('settings')
            page.locator('#stSoon .mg-switch').click(); page.wait_for_timeout(300)
            say(sent == [('PUT', '/soon', {'on': False})] and not page.locator('#stSoonOn').is_checked() and 'right now' not in card.inner_text(), 'it can be turned off')
            state['soon'] = {'on': True, 'problem': 'nftables is not installed on this server', 'install': 'nftables', 'down': [], 'sites': 7}; settings()
            page.locator('#stSoon [data-act=dep-install]').click(); page.locator('#mgConfirm').get_by_role('button', name='Install nftables').click(); page.wait_for_timeout(300)
            say(sent[-1] == ('POST', '/dependencies/install', {'name': 'nftables'}), 'what is missing can be installed from there')
            state['known'] = False; settings()
            say(not card.is_visible(), 'with an older ATS the card is not there')
            say(not errors, f'no page errors {errors}')

            site = Site(); errors.clear()
            visitor = ctx.new_page(); visitor.set_default_timeout(10000); visitor.on('pageerror', lambda e: errors.append(str(e)))
            first = visitor.goto(site.origin + '/cart?x=1')
            say(first.status == 503 and visitor.title() == 'Back soon' and visitor.locator('h1').inner_text() == 'Back soon', 'a visitor sees the page, and it says that the site is down')
            if SHOTS: visitor.screenshot(path=f'{SHOTS}/soon-page-{width}.png')
            say(visitor.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'the page fits the screen')
            visitor.wait_for_timeout(3500); say(visitor.title() == 'Back soon', 'it stays while the site is down')
            site.up = True; visitor.get_by_role('heading', name='The shop').wait_for()
            say(visitor.url.endswith('/cart?x=1'), 'and opens the same address as soon as the site is back')
            say(not errors, f'no errors on the page {errors}')
            ctx.close()
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED')
sys.exit(0 if all(results) else 1)
