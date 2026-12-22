"""Nothing looks stuck while the server is slow: a service's logs, the Activity logs and the loading bar.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_loading.py     (BROWSER_EXECUTABLE may select Chromium)

A fake ATS CLI answers a service's journal in 2.5 s and its log files at once, as a real server with a big, cold journal
does. Switching logs must show a loading message at once (never the previous log's lines), a click made while another log
is still loading must not be swallowed, a late answer for the previous log must not be drawn, and anything started by a
click that takes a moment shows the bar at the top. Runs against a temporary ATS home only. Exit status: 0 all pass.
"""
import json, os, re, shlex, sqlite3, sys, tempfile, threading, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-loading-'))
fake = home / 'fake_ats.py'
fake.write_text('''import json, sys, time
op = sys.argv[sys.argv.index("--api") + 1]
args = json.loads(sys.stdin.read() or "{}")
svc = {"name": "demo", "status": "online", "runtime": "python", "port": 8100, "domain": "demo.example.com", "repo_url": "https://github.com/x/demo",
       "branch": "main", "auto_deploy": True, "health": "ok", "memory_limit": None, "cpu_limit": None, "sources": []}
if op == "services.logs":
    src = args.get("source", "stdout")
    time.sleep(2.5 if src == "journal" else 0.2)
    data = {"source": src, "lines": [f"{src.upper()}_LINE {i}" for i in range(20)], "size_bytes": 2048,
            "sources": [{"id": k, "label": k.title(), "exists": True, "size_bytes": 1024} for k in ("stdout", "stderr", "access", "error")]
                       + [{"id": "journal", "label": "Journal", "exists": True, "size_bytes": 0}]}
elif op == "services.list":
    data = {"services": [svc]}
elif op == "services.get":
    data = dict(svc, env={}, history=[], backups=[])
elif op == "settings.get":
    data = {"defaults": {"runtime": "python", "branch": "main"}, "domains": ["example.com"], "main_domain": "example.com"}
else:
    data = {}
print(json.dumps({"t": "result", "ok": True, "data": data}))
''')
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
(home / 'ats.log').write_text(''.join(f'2026-12-10 10:{i:02d}:00 - ATS - INFO - ATS_MARKER {i}\n' for i in range(20)))
(home / 'security.log').write_text(''.join(f'2026-12-10 09:{i:02d}:00 - ATS - ERROR - SECURITY_MARKER {i}\n' for i in range(20)))
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'), ATS_CLI=shlex.join([sys.executable, str(fake)]))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'loading-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE, host.LOG_FILE, host.SEC_FILE = str(home / 'ats.db'), str(home / 'ats.log'), str(home / 'security.log')
SLOW = {'logs': 0.0}
inner = host.app.wsgi_app
def delayed(environ, start_response):
    if SLOW['logs'] and environ.get('PATH_INFO') == '/api/logs':
        time.sleep(SLOW['logs'])
    return inner(environ, start_response)
host.app.wsgi_app = delayed
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
shots = os.environ.get('SHOTS')
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1280, 900), (390, 844)):
            SLOW['logs'] = 0.0
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            w = f'{width}px:'

            # ── a service's logs ──
            page.locator('.nav-link[data-tab=manage]:visible, .tabbar [data-tab=manage]:visible').first.click()
            page.wait_for_selector('.mg-name[data-open="demo"]', timeout=15000)
            page.locator('.mg-name[data-open="demo"]').click()
            page.wait_for_selector('#mgt-logs', timeout=10000)
            page.locator('#mgt-logs').click()
            page.wait_for_selector('#mgLogView .log-line', timeout=10000)
            check('STDOUT_LINE' in page.locator('#mgLogView').inner_text(), f'{w} the stdout log opens')

            page.locator('#mgSrcs [data-src="journal"]').click()
            page.wait_for_timeout(150)
            view = page.locator('#mgLogView').inner_text()
            check('Loading the journal log' in view and 'STDOUT_LINE' not in view, f'{w} switching shows "Loading the journal log…" at once, not the old lines')
            bar = page.evaluate("document.body.classList.contains('ats-busy')")
            page.wait_for_timeout(300)
            check(page.evaluate("document.body.classList.contains('ats-busy')"), f'{w} the bar at the top shows while it loads')
            if shots:
                page.screenshot(path=os.path.join(shots, f'loading-journal-{width}.png'))
            # an impatient click on another log while the journal is still on its way
            page.locator('#mgSrcs [data-src="stderr"]').click()
            page.wait_for_selector('#mgLogView .log-line', timeout=5000)
            check('STDERR_LINE' in page.locator('#mgLogView').inner_text(), f'{w} a click made while another log loads is not swallowed')
            page.wait_for_timeout(2800)                                  # the journal answer arrives late
            text = page.locator('#mgLogView').inner_text()
            check('STDERR_LINE' in text and 'JOURNAL_LINE' not in text, f'{w} the late journal answer is not drawn over stderr')
            check(page.locator('#mgSrcs [data-src="stderr"]').get_attribute('aria-pressed') == 'true', f'{w} and stderr stays the picked log')
            check(not page.evaluate("document.body.classList.contains('ats-busy')"), f'{w} the bar goes away when everything arrived')
            page.locator('#mgSrcs [data-src="journal"]').click()
            page.wait_for_timeout(300)
            check(page.locator('#mgLogRefresh').is_disabled() and page.locator('#mgLogRefresh').inner_text() == 'Loading…', f'{w} Refresh says Loading… meanwhile')
            page.wait_for_selector('#mgLogView .log-line', timeout=6000)
            check('JOURNAL_LINE' in page.locator('#mgLogView').inner_text() and page.locator('#mgLogRefresh').inner_text() == 'Refresh', f'{w} the journal arrives and Refresh is back')
            page.keyboard.press('Escape')
            page.wait_for_timeout(300)

            # ── Activity: ATS log and security log ──
            SLOW['logs'] = 2.0
            page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()")
            page.evaluate("document.querySelector('[data-act-pane=seclog]').click()")
            page.wait_for_timeout(300)
            viewer = page.locator('#logViewer').inner_text()
            check('Loading the security log' in viewer, f'{w} the security log says it is loading')
            page.wait_for_selector('#logViewer .vw-ll', timeout=6000)
            check('SECURITY_MARKER' in page.locator('#logViewer').inner_text(), f'{w} then shows it')
            page.evaluate("document.querySelector('[data-act-pane=atslog]').click()")
            page.wait_for_timeout(300)
            viewer = page.locator('#logViewer').inner_text()
            check('Loading the ATS log' in viewer and 'SECURITY_MARKER' not in viewer, f'{w} switching to the ATS log never leaves the security log on screen')
            page.wait_for_selector('#logViewer .vw-ll', timeout=6000)
            check('ATS_MARKER' in page.locator('#logViewer').inner_text(), f'{w} then shows the ATS log')
            SLOW['logs'] = 7.0
            page.evaluate("document.querySelector('[data-act-pane=seclog]').click()")
            page.wait_for_timeout(6500)
            check(page.locator('#logViewer .ats-slow').is_visible(), f'{w} a very slow answer adds a calm "taking longer than usual" note')
            SLOW['logs'] = 0.0
            page.wait_for_selector('#logViewer .vw-ll', timeout=6000)

            # background refreshes never flash the bar
            page.wait_for_timeout(6000)
            flashes = page.evaluate("""() => new Promise(done => { let n = 0; const o = new MutationObserver(() => { if (document.body.classList.contains('ats-busy')) n++; });
                o.observe(document.body, { attributes: true, attributeFilter: ['class'] }); setTimeout(() => { o.disconnect(); done(n); }, 11000); })""")
            check(flashes == 0, f'{w} the automatic refreshes every few seconds do not show the bar (showed {flashes}x)')
            check(not errors, f'{w} no page errors' + (f': {errors}' if errors else ''))
            ctx.close()
        browser.close()
finally:
    server.shutdown()

print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
