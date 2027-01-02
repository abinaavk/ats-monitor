"""Terminal tab: the libraries come from this Monitor (no CDN); if they still fail to load, the tab says so instead of
throwing "Terminal is not defined".

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_terminal_libs.py     (BROWSER_EXECUTABLE may select Chromium)
Runs against a temporary ATS home only. Exit status: 0 all pass, 1 a case failed.
"""
import os, re, shlex, sqlite3, sys, tempfile, threading
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-term-libs-'))
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'),
                  ATS_CLI=shlex.join([sys.executable, '-c', 'import sys; print(\'{"t":"result","ok":true,"data":{}}\')']))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'term-libs-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE = str(home / 'ats.db')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for blocked in (False, True):
            ctx = browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block')
            external = []
            ctx.route('**/*', lambda route: (external.append(route.request.url), route.abort()) if not route.request.url.startswith(origin)
                      and 'fonts.g' not in route.request.url else route.continue_())
            if blocked:
                ctx.route(origin + '/static/vendor/xterm.js*', lambda route: route.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=terminal]').click()"); page.wait_for_timeout(1200)
            if blocked:
                title = page.locator('#term-overlay-title').inner_text()
                check(title == 'Terminal unavailable' and page.locator('#term-overlay').is_visible(), f'blocked libraries: the tab says so ({title!r})')
                check(not errors, f'blocked libraries: no script error ({errors[:1]})')
            else:
                check(page.evaluate("typeof Terminal === 'function' && typeof io === 'function' && typeof FitAddon === 'object'"),
                      'the terminal libraries load from this Monitor')
                check(not [u for u in external if 'jsdelivr' in u or 'socket.io' in u], f'nothing is fetched from a CDN ({external[:2]})')
                check(not errors, f'no script error ({errors[:1]})')
            ctx.close()
        browser.close()
finally:
    server.shutdown()
print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
