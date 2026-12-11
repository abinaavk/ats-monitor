"""Activity: the ATS log and the security log share one viewer; a late reply for one must never land in the other.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_logs.py     (BROWSER_EXECUTABLE may select Chromium)

A reply is slowed down in the page, the user switches to the other log while it is in flight, and the viewer must keep
showing only the log that is selected (with that log's file name). Switching also sends one request, not two.
Runs against a temporary ATS home only. Exit status: 0 all pass, 1 a case failed.
"""
import os, re, shlex, sqlite3, sys, tempfile, threading
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-logs-'))
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
(home / 'ats.log').write_text(''.join(f'2026-12-10 10:{i:02d}:00 - ATS - INFO - ATS_MARKER health check passed {i}\n' for i in range(30)))
(home / 'security.log').write_text(''.join(f'2026-12-10 09:{i:02d}:00 - ATS - ERROR - SECURITY_MARKER webhook rejected {i}\n' for i in range(30)))
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'),
                  ATS_CLI=shlex.join([sys.executable, '-c', 'import sys; print(\'{"t":"result","ok":true,"data":{}}\')']))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'logs-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE, host.LOG_FILE, host.SEC_FILE = str(home / 'ats.db'), str(home / 'ats.log'), str(home / 'security.log')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

# Slow down every /api/logs reply for one log type, on top of whatever fetch the app installed.
SLOW = """(type) => { window.__slowType = type; window.__logCalls = [];
  if (window.__slowInstalled) return; window.__slowInstalled = true;
  const real = window.fetch;
  window.fetch = async (input, options) => { const url = String(input instanceof Request ? input.url : input);
    if (url.includes('/api/logs')) window.__logCalls.push(url);
    const r = await real(input, options);
    if (url.includes('/api/logs?type=' + window.__slowType)) await new Promise(ok => setTimeout(ok, 1500));
    return r; }; }"""

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()")
        pane = lambda name: page.evaluate(f"document.querySelector('#actTabs [data-act-pane={name}]').click()")
        viewer = lambda: page.locator('#logViewer').inner_text()
        count = lambda: page.locator('#logLineCount').inner_text()

        pane('atslog'); page.wait_for_function("document.getElementById('logViewer').innerText.includes('ATS_MARKER')")
        check('ATS_MARKER' in viewer() and 'ats.log' in count(), 'the ATS log shows ats.log')

        # A slow ATS log refresh is in flight when the user opens the security log.
        page.evaluate(SLOW, 'ats')
        page.evaluate('refreshActivity(true)')
        pane('seclog'); page.wait_for_timeout(2500)
        check('SECURITY_MARKER' in viewer() and 'ATS_MARKER' not in viewer(), 'a late ATS log reply does not replace the security log')
        check('security.log' in count(), 'and the line count still names security.log')

        # And the other way round.
        page.reload(); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()")
        pane('seclog'); page.wait_for_function("document.getElementById('logViewer').innerText.includes('SECURITY_MARKER')")
        page.evaluate(SLOW, 'security')
        page.evaluate('refreshActivity(true)')
        pane('atslog'); page.wait_for_timeout(2500)
        check('ATS_MARKER' in viewer() and 'SECURITY_MARKER' not in viewer(), 'a late security log reply does not replace the ATS log')
        check('ats.log' in count(), 'and the line count still names ats.log')

        # One switch, one request.
        page.evaluate(SLOW, 'none')
        pane('seclog'); page.wait_for_timeout(800)
        calls = page.evaluate('window.__logCalls.filter(u => u.includes("type=security")).length')
        check(calls == 1, f'switching to the security log sends one request (sent {calls})')
        check(not errors, f'no uncaught JavaScript errors {errors}')
        browser.close()
finally:
    server.shutdown()
print(f'\n{results.count(False)} CHECK(S) FAILED' if not all(results) else f'\nALL {len(results)} CHECKS PASSED')
sys.exit(0 if all(results) else 1)
