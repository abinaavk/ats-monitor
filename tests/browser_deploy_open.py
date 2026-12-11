"""Deploy service and Edit host settings work every time, also when ATS answers slowly or fails.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_deploy_open.py     (BROWSER_EXECUTABLE may select Chromium)

A fake ATS CLI answers slowly (services 2 s, settings 1.5 s, the installed-tools check 4 s), as a real server can. The button must
be clickable at once, the dialog must open at once (with a loading message), the form must not wait for the tools check,
a double click must not ask ATS twice, and a settings failure must be explained in the dialog with a working Retry.
Runs against a temporary ATS home only. Exit status: 0 all pass, 1 a case failed.
"""
import json, os, re, shlex, sqlite3, sys, tempfile, threading, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-deploy-open-'))
calls = home / 'calls.log'
fail_flag = home / 'settings-fail'
fake = home / 'fake_ats.py'
fake.write_text(f'''import json, sys, time
op = sys.argv[sys.argv.index("--api") + 1]
open({str(calls)!r}, "a").write(op + "\\n")
delay = {{"services.list": 2, "settings.get": 1.5, "system.dependencies": 4}}.get(op, 0)
time.sleep(delay)
import os
if op == "settings.get" and os.path.exists({str(fail_flag)!r}):
    print(json.dumps({{"t": "result", "ok": False, "code": "failed", "error": "ATS took too long to answer"}})); sys.exit(1)
data = {{"services.list": {{"services": []}},
        "settings.get": {{"defaults": {{"runtime": "python", "branch": "main"}}, "domains": ["example.com"], "main_domain": "example.com",
                          "storage_root": "/opt", "service_user": "svc"}},
        "system.dependencies": {{"git": {{"ok": True}}, "docker": {{"ok": False, "hint": "Install docker"}}, "docker_access": {{"ok": False}}}}}}.get(op, {{}})
print(json.dumps({{"t": "result", "ok": True, "data": data}}))
''')
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'), ATS_CLI=shlex.join([sys.executable, str(fake)]))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'deploy-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE = str(home / 'ats.db')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

def count(op):
    return calls.read_text().splitlines().count(op) if calls.exists() else 0

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            calls.write_text(''); fail_flag.unlink(missing_ok=True)
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.wait_for_timeout(300)
            button = page.locator('#mgDeployBtn')
            check(button.is_enabled(), f'{width}px: the button is clickable while the service list is still loading')

            started = time.monotonic()
            button.click(); button.click(force=True)                                              # an impatient double click
            page.wait_for_selector('#mgDeploy[open]', timeout=1500)
            opened = time.monotonic() - started
            check(opened < 1.0, f'{width}px: the dialog opens at once ({opened:.2f}s)')
            page.wait_for_selector('#mgDeployForm', timeout=6000)
            ready = time.monotonic() - started
            check(ready < 3.5, f'{width}px: the form is ready without waiting for the 4 s tools check ({ready:.2f}s)')
            page.wait_for_timeout(500)
            check(count('settings.get') == 1, f'{width}px: settings were asked for once (asked {count("settings.get")})')
            page.wait_for_timeout(4500)
            check(count('system.dependencies') == 1, f'{width}px: the tools check ran once (ran {count("system.dependencies")})')
            check(page.locator('#mgDeployForm').count() == 1 and page.locator('#mgDeploy[open]').count() == 1, f'{width}px: one dialog, still open')
            page.keyboard.press('Escape'); page.wait_for_timeout(300)

            # Settings → This server → Edit host settings: same rule, while the service list is (re)loading slowly.
            page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.wait_for_timeout(300)
            page.evaluate("document.querySelector('[data-settings=general]').click()"); page.wait_for_timeout(300)
            page.evaluate("window.fetchManage && window.fetchManage(true)")                       # a slow list load is under way
            started = time.monotonic()
            page.evaluate("document.getElementById('stHostSettings').click()")
            page.wait_for_selector('#mgSettings[open]', timeout=1500)
            check(time.monotonic() - started < 1.0, f'{width}px: Edit host settings opens at once while the list is loading')
            check('did not answer' not in page.locator('body').inner_text(), f'{width}px: and does not claim that ATS did not answer')
            page.wait_for_selector('#st-root, #mgs-general [role=alert]', timeout=6000)
            check(page.locator('#st-root').count() == 1, f'{width}px: the host settings form fills in')
            page.keyboard.press('Escape'); page.wait_for_timeout(300)
            ctx.close()

            # Settings fail: the dialog says so and Retry works.
            calls.write_text(''); fail_flag.write_text('1')
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.wait_for_timeout(2500)                                                           # the prefetch has failed by now
            page.locator('#mgDeployBtn').click()
            page.wait_for_selector('#mgDeploy [role=alert]', timeout=6000)
            check('ATS took too long' in page.locator('#mgDeploy [role=alert]').inner_text(), f'{width}px: a settings failure is explained in the dialog')
            fail_flag.unlink()
            page.locator('#dRetry').click()
            page.wait_for_selector('#mgDeployForm', timeout=6000)
            check(page.locator('#dd-repo').count() == 1, f'{width}px: Retry loads the form once ATS answers')
            check(not errors, f'{width}px: no uncaught JavaScript errors {errors}')
            ctx.close()
        browser.close()
finally:
    server.shutdown()
print(f'\n{results.count(False)} CHECK(S) FAILED' if not all(results) else f'\nALL {len(results)} CHECKS PASSED')
sys.exit(0 if all(results) else 1)
