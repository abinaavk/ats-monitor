"""Settings → Load balancing → Live copies in a real browser, against the pretend servers of test_copies.py.

PYTHONPATH=<deps>:.:../ats:tests ATS_MODULE_DIR=../ats python3 tests/browser_copies.py [folder for pictures]
(BROWSER_EXECUTABLE may select Chromium)
"""
import logging, os, re, sys, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_balance import ROOT
from test_copies import SCRIPT

tmp = tempfile.TemporaryDirectory()
os.environ.update(MONITOR_ROOT=str(ROOT), MONITOR_CONTROL_DB=tmp.name + '/registry.sqlite3', ATS_SECURITY_DB=tmp.name + '/security.sqlite3',
                  ATS_ACCESS_PASSWORD='password', ATS_MONITOR_JOBS_DIR=tmp.name + '/jobs')
exec(SCRIPT.split('\nclass Tests(')[0])
pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None
results = []
logging.getLogger('werkzeug').setLevel(logging.ERROR)


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def shot(page, name):
    if pictures:
        page.locator('#st-balance').screenshot(path=str(pictures / (name + '.png')))


monitor = copies._store(); moves._store()
home, cloud = Server('gaiaserver'), Server('server-2')
home.about['notes'] = ['demo keeps data in SQLite or files. That part follows once a minute.', '<img src=x onerror=alert(1)>']
_remote = cluster_support.remote


def with_services(server, payload, timeout=None, collect=None):
    if payload['path'] == '/api/manage/services':
        return {'status': 200, 'body': {'ok': True, 'data': {'services': [{'name': 'demo', 'domain': 'demo.example.com'}] if server['id'] == home.id else []}}}
    return _remote(server, payload, timeout)


cluster_support.remote = with_services
monitor.kv_set('copies_worker', time.time()); monitor.kv_set('balance_worker', time.time())
host.app.config['SESSION_COOKIE_SECURE'] = False
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)


def work(times=1):
    for _ in range(times):
        for s in copies.sets(monitor):
            if s['state'] in copies.WORK:
                copies.work_once(monitor, s['id'])


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); page.set_default_timeout(8000); errors, asked = [], []
        page.on('pageerror', lambda e: errors.append(str(e)[:200]))
        page.on('dialog', lambda d: (asked.append(d.message), d.accept()))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin + '/#settings/balance'); page.locator('#lcAdd').wait_for(state='visible')
        again = lambda: (page.evaluate('atsCopies.load()'), page.wait_for_timeout(500))
        card = page.locator('#lcList article')
        check(page.locator('#lcList').inner_text() == 'No site has a live copy yet.', 'the page says that there is no live copy yet')
        page.locator('#lcFrom').select_option(label='gaiaserver'); page.locator('#lcService:enabled').wait_for()
        page.locator('#lcService').select_option('demo'); page.locator('#lcCheck .lb-check').wait_for()
        text = page.locator('#lcCheck').inner_text()
        check('Both servers are ready' in text and 'follows once a minute' in text and page.locator('#lcCheck img').count() == 0, 'both servers are asked, and what they say is shown as text')
        check(page.get_by_role('radio', name='Safe').is_checked() and page.get_by_role('radio', name='Fast').is_visible(), 'safe mode is chosen unless somebody changes it')
        shot(page, 'copy-1-choose')
        page.locator('#lcStart').click(); card.wait_for()
        check('takes the site away for some seconds' in asked[-1], 'the question before it starts says what happens')
        work(3); again()
        text = card.inner_text()
        check('In step' in text and 'PRIMARY' in text.upper() and 'SECONDARY' in text.upper() and 'Runs the site' in text, 'both servers are shown with their part')
        shot(page, 'copy-2-on')
        page.get_by_label('How demo saves').select_option('fast'); page.wait_for_timeout(500)
        check(home.set['mode'] == 'fast' and 'last moment can be missing' in asked[-1], 'changing the mode says what it means')
        page.get_by_role('button', name='Make server-2 the primary').click(); page.wait_for_timeout(300); work(2); again()
        check(cloud.set['role'] == 'primary' and page.get_by_role('button', name='Make gaiaserver the primary').is_visible(), 'the two change places')
        home.set['in_step'] = False; cloud.set['in_step'] = False; work(); again()
        check(page.get_by_role('button', name='Make gaiaserver the primary').is_disabled() and 'catching up' in card.inner_text(), 'nobody can change places while the copy is catching up')
        check(page.get_by_role('button', name='Let gaiaserver take over').count() == 0, 'taking over is not offered while the primary answers')
        cloud.down = True; work()
        with copies.change(monitor, copies.sets(monitor)[0]['id']) as s: s['seen'][cloud.id]['at'] -= 60
        again()
        take = page.get_by_role('button', name='Let gaiaserver take over')
        check(take.is_disabled() and 'If it only restarted, wait' in card.inner_text(), 'when the primary is gone, taking over needs the name typed')
        shot(page, 'copy-3-gone')
        page.get_by_label('Type demo to confirm').fill('demo'); take.click(); page.wait_for_timeout(300); work(2)
        cloud.down = False; cloud.set.update(role='secondary', epoch=9, files_at=time.time(), kept={'at': time.time(), 'paths': []}); home.set['epoch'] = 9
        work(2); again()
        check('What it held then is kept there' in card.inner_text(), 'the old data of the server that came back is mentioned')
        shot(page, 'copy-4-back')
        page.set_viewport_size({'width': 390, 'height': 844}); page.wait_for_timeout(300)
        check(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'nothing is wider than a phone')
        small = page.evaluate("[...document.querySelectorAll('#lcList button, #lcList select, #lcList input, #lcAdd button, #lcAdd select')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).map(b => b.textContent.slice(0, 30))")
        check(not small, f'every control is large enough to touch {small}')
        shot(page, 'copy-5-phone')
        page.get_by_role('button', name='Stop the live copy').click(); page.wait_for_timeout(300); work(); again()
        check(page.locator('#lcList').inner_text() == 'No site has a live copy yet.', 'and it can be stopped')
        check(not errors, f'no script errors {errors}')
        browser.close()
finally:
    server.shutdown()
print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if results and all(results) else 1)
