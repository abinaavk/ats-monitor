"""What the page tests share: a Monitor with one server, a real browser at PC and phone size, answers that the test gives, and its checks.

    PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_linux.py     (BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps pictures)
"""
import os, re, sys, threading
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

SIZES = ((1440, 900), (390, 844))


class Page:
    def __init__(self, browser, origin, width, height, results, name):
        self.width, self.results, self.name, self.origin, self.errors, self.sent = width, results, name, origin, [], []
        phone = width < 500
        self.ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=phone, has_touch=phone, color_scheme='dark' if phone else 'light')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): self.ctx.route(pattern, lambda r: r.abort())
        self.page = self.ctx.new_page(); self.page.set_default_timeout(10000); self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', self.ctx.request.get(origin + '/login').text())[1]
        assert self.ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok

    def check(self, ok, label):
        self.results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + f'{self.width}px: {label}', flush=True)

    def answer(self, pattern, reply):
        """`reply(method, path and query after /api, body)` gives the JSON, or (status, JSON). What changes something is written down in `sent`."""
        def handle(route):
            r = route.request; path, body = r.url.split('/api', 1)[1], r.post_data_json if r.post_data else None
            if r.method != 'GET': self.sent.append((r.method, path, body))
            value = reply(r.method, path, body)
            status, value = value if isinstance(value, tuple) else (200, value)
            route.fulfill(status=status, json=value)
        self.page.route(re.compile(pattern), handle)

    def open(self, where):
        self.page.goto('about:blank'); self.page.goto(self.origin + '/#' + where)

    def shot(self, what, selector=None):
        if os.environ.get('SHOTS'):
            self.page.wait_for_timeout(250); path = f"{os.environ['SHOTS']}/{self.name}-{what}-{self.width}.png"
            self.page.locator(selector).first.screenshot(path=path) if selector else self.page.screenshot(path=path, full_page=True)
        self.check(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'{what} fits the screen')


def run(name, test):
    fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
    _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
    os.environ['ATS_ACCESS_PASSWORD'] = 'password'
    import app as host
    server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
    results = []
    try:
        with sync_playwright() as p:
            options = {'headless': True, 'args': ['--no-sandbox']}
            if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
            browser = p.chromium.launch(**options)
            for width, height in SIZES:
                page = Page(browser, 'http://127.0.0.1:' + str(server.server_port), width, height, results, name)
                test(page)
                page.check(not page.errors, f'no page errors {page.errors}'); page.ctx.close()
            browser.close()
    finally:
        server.shutdown(); fixture.doCleanups()
    print('ALL PASS' if results and all(results) else f'{results.count(False)} FAILED')
    sys.exit(0 if results and all(results) else 1)
