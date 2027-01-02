"""Deploy times are right in any browser time zone (ATS stores them as zoneless UTC: "2026-12-10 09:30:00").

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_times.py     (BROWSER_EXECUTABLE may select Chromium)

A fake ATS reports a deploy made two hours ago. In Asia/Kolkata (UTC+5:30) and America/New_York (UTC-5) the Services list must say
"2h ago", and the tooltip must show the same local clock time the browser itself would show for that moment.
Runs against a temporary ATS home only. Exit status: 0 all pass, 1 a case failed.
"""
import datetime, json, os, re, shlex, sqlite3, sys, tempfile, threading, zoneinfo
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-times-'))
deployed = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)
stamp = deployed.strftime('%Y-%m-%d %H:%M:%S')                    # exactly how SQLite CURRENT_TIMESTAMP writes it
ago = lambda **delta: (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**delta)).strftime('%Y-%m-%d %H:%M:%S')
clock = lambda t: f'{t.hour % 12 or 12}:{t.minute:02d} {"AM" if t.hour < 12 else "PM"}'


def spelled(moment, zone):
    t = moment.replace(tzinfo=moment.tzinfo or datetime.timezone.utc).astimezone(zoneinfo.ZoneInfo(zone)); now = datetime.datetime.now(zoneinfo.ZoneInfo(zone))
    return f'{t.day} {t:%b}{"" if t.year == now.year else " " + str(t.year)}, {clock(t)}'


others = [('aaa-old', ago(days=3)), ('zzz-fresh', ago(minutes=10)), ('mmm-never', None)]
fake = home / 'fake_ats.py'
fake.write_text(f'''import json, sys
op = sys.argv[sys.argv.index("--api") + 1]
svc = {{"name": "web", "port": 8001, "domain": "web.example.com", "runtime": "python", "status": "active", "healthy": True, "branch": "main",
        "repo_url": "https://github.com/o/web.git", "workers": 2, "max_memory_mb": 512, "cpu_quota": 50, "auto_update": True,
        "created_at": {stamp!r}, "last_deploy": {{"status": "success", "duration_seconds": 12.5, "timestamp": {stamp!r}}}}}
more = [dict(svc, name=n, port=8100 + i, domain=n + ".example.com", last_deploy={{"status": "success", "timestamp": t}} if t else None)
        for i, (n, t) in enumerate({others!r})]
data = {{"services.list": {{"services": [svc] + more}}, "services.get": svc, "settings.get": {{"defaults": {{}}, "domains": ["example.com"]}}}}.get(op, {{}})
print(json.dumps({{"t": "result", "ok": True, "data": data}}))
''')
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
# The audit trail and the ATS log as this (UTC) server writes them: an older ATS with no zone, a current one with its offset.
_now = datetime.datetime.now()
(home / 'audit.trace').write_text(json.dumps({'timestamp': (_now - datetime.timedelta(minutes=1)).isoformat(), 'action': 'RESTART', 'target': 'web', 'user': 'root', 'metadata': {}}) + '\n'
                                  + json.dumps({'timestamp': _now.astimezone().isoformat(timespec='seconds'), 'action': 'DEPLOY_SUCCESS', 'target': 'web', 'user': 'root', 'metadata': {}}) + '\n')
(home / 'ats.log').write_text(_now.strftime('%Y-%m-%d %H:%M:%S') + ' - ATS - INFO - LOG_MARKER service started\n')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'), ATS_CLI=shlex.join([sys.executable, str(fake)]))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'times-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE, host.AUDIT_FILE, host.LOG_FILE = str(home / 'ats.db'), str(home / 'audit.trace'), str(home / 'ats.log')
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
        for zone in ('Asia/Kolkata', 'America/New_York', 'UTC'):
            ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block', timezone_id=zone)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.wait_for_selector('.mg-row .mg-dep', timeout=8000)
            cell = page.locator('.mg-row[data-name="web"] .mg-dep')
            check(cell.inner_text().strip() == '2h ago', f'{zone}: Last deploy says "2h ago" (shows "{cell.inner_text().strip()}")')
            # The tooltip's clock time is that moment on the reader's own clock, in the one way the Monitor writes a time.
            expected = spelled(deployed, zone)
            check(expected in (cell.get_attribute('title') or '').replace('\xa0', ' '), f'{zone}: the tooltip shows {expected} ({cell.get_attribute("title")})')
            page.evaluate("openPanel('web')"); page.wait_for_selector('#mgLastDeploy', timeout=8000)
            panel = page.locator('#mgPanel').inner_text().replace('\xa0', ' ')
            check('2h ago' in page.locator('#mgLastDeploy').inner_text(), f'{zone}: the service panel agrees')
            check(expected in panel, f'{zone}: and its Created date shows the same local time')
            check(not errors, f'{zone}: no uncaught JavaScript errors {errors}')
            ctx.close()
        # Activity in India: the audit trail (old and new format) and the ATS log show the reader's own clock.
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block', timezone_id='Asia/Kolkata')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page()
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=activity]').click()")
        page.evaluate("document.querySelector('#actTabs [data-act-pane=audit]').click()")
        page.wait_for_selector('#auditList .vw-ev-t', timeout=8000)
        local = lambda minutes: clock(datetime.datetime.now(zoneinfo.ZoneInfo('Asia/Kolkata')) - datetime.timedelta(minutes=minutes))
        shown = page.evaluate("[...document.querySelectorAll('#auditList .vw-ev-t')].map(e => e.innerText.trim().replace(/\\u00a0/g, ' '))")
        check(shown and shown[0] in (local(0), local(1)), f'Asia/Kolkata: a new audit entry shows the local time {local(0)} ({shown})')
        check(len(shown) > 1 and shown[1] in (local(1), local(2)), f'Asia/Kolkata: an older entry without a zone shows the local time too ({shown})')
        page.evaluate("document.querySelector('#actTabs [data-act-pane=atslog]').click()")
        page.wait_for_function("document.getElementById('logViewer').innerText.includes('LOG_MARKER')", timeout=8000)
        logtime = page.locator('#logViewer .vw-ll-t').first.inner_text().strip().replace('\xa0', ' ')          # with its seconds, which the other lists leave out
        check(re.sub(r'^(\d+:\d+):\d+', r'\1', logtime) in (local(0), local(1)), f'Asia/Kolkata: an ATS log line shows the local time ({logtime})')
        title = page.locator('#logViewer .vw-ll-t').first.get_attribute('title') or ''
        check('(server:' in title, f'Asia/Kolkata: and its tooltip keeps the server\'s own time ({title})')
        ctx.close()
        # Default order on the Services page: newest deploy first, never deployed last (desktop table and phone cards).
        for width, height in ((1440, 900), (390, 844)):
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', timezone_id='Asia/Kolkata')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page()
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.wait_for_selector('.mg-row', timeout=8000)
            order = page.evaluate("[...document.querySelectorAll('.mg-row')].map(r => r.dataset.name)")
            check(order == ['zzz-fresh', 'web', 'aaa-old', 'mmm-never'], f'{width}px: services are listed newest deploy first, never deployed last ({order})')
            if width < 900:
                check(page.locator('#mgSortSel').input_value() == 'dep', f'{width}px: the phone sort menu says latest deploy')
            else:
                check(page.locator('th.c-dep').get_attribute('aria-sort') == 'descending', f'{width}px: the Last deploy header shows the sort (descending)')
                page.evaluate("document.querySelector('[data-sort=name]').click()"); page.wait_for_timeout(200)
                page.evaluate("document.querySelector('[data-sort=dep]').click()"); page.wait_for_timeout(200)
                order = page.evaluate("[...document.querySelectorAll('.mg-row')].map(r => r.dataset.name)")
                check(order[0] == 'zzz-fresh', f'{width}px: clicking Last deploy again starts newest first ({order})')
            ctx.close()
        browser.close()
finally:
    server.shutdown()
print(f'\n{results.count(False)} CHECK(S) FAILED' if not all(results) else f'\nALL {len(results)} CHECKS PASSED')
sys.exit(0 if all(results) else 1)
