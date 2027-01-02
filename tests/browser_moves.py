"""Settings → Move a site in a real browser, against the pretend servers of test_moves.py.

PYTHONPATH=<deps>:.:../ats:tests ATS_MODULE_DIR=../ats python3 tests/browser_moves.py [folder for pictures]
(BROWSER_EXECUTABLE may select Chromium)
"""
import logging, os, re, sys, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_balance import ROOT
from test_moves import SCRIPT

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
        page.locator('#st-move').screenshot(path=str(pictures / (name + '.png')))


monitor = moves._store()
old, new = Server('gaiaserver'), Server('server-2')
old.about['notes'] = ['The database notes is open to the outside. Its web address changes, because each server has an address of its own; its secrets stay the same.', '<img src=x onerror=alert(1)>']
old.services = [{'name': 'demo', 'domain': 'demo.example.com'}]
_remote = cluster_support.remote


def with_services(server, payload, timeout=None):
    if payload['path'] == '/api/manage/services':
        return {'status': 200, 'body': {'ok': True, 'data': {'services': getattr(Server.all[server['id']], 'services', [])}}}
    return _remote(server, payload, timeout)


cluster_support.remote = with_services
monitor.kv_set('moves_worker', time.time())
host.app.config['SESSION_COOKIE_SECURE'] = False
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)


def work(times=1):
    for _ in range(times):
        for m in moves.moves(monitor):
            if m['state'] in moves.WORK:
                moves.work_once(monitor, m['id'])


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); page.set_default_timeout(30000); errors, asked = [], []
        page.on('pageerror', lambda e: errors.append(str(e)[:200]))
        page.on('dialog', lambda d: (asked.append(d.message), d.accept()))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin + '/#settings/move'); page.locator('#mvAdd').wait_for(state='visible')
        again = lambda: (page.locator('#freshness').click(), page.wait_for_timeout(500))
        check(page.locator('#mvList').inner_text() == 'Nothing is being moved.', 'a direct link opens the section, and it says that nothing is being moved')
        check(page.locator('#mvStart').is_disabled() and page.locator('#mvTo').is_disabled(), 'nothing can be started before a site and a server are chosen')

        page.locator('#mvFrom').select_option(label='gaiaserver'); page.locator('#mvService:enabled').wait_for()
        page.locator('#mvService').select_option('demo'); page.locator('.lb-check').wait_for()
        text = page.locator('#mvCheck').inner_text()
        check('Both servers are ready' in text and 'the database notes' in text, 'the only other server is chosen by itself, both are asked, and it says what goes along')
        check('<img' in text and page.locator('#mvCheck img').count() == 0, 'text from a server is shown as text')
        shot(page, 'move-1-choose')
        page.locator('#mvStart').click(); page.locator('#mvList article').wait_for()
        check('Nothing is deleted on gaiaserver until you say so' in asked[-1], 'the question before it starts says what happens')
        work(2); again()
        text = page.locator('#mvList article').inner_text()
        check('You can close this page' in text and page.locator('[aria-current=step]').inner_text().startswith('Copying while the site runs'), 'it shows the step it is at')
        shot(page, 'move-2-moving')

        ident = moves.moves(monitor)[0]['id']
        new.moves[ident].update(state='releasing', phase='last'); new.job = {'status': 'failed', 'lines': [], 'result': {}}
        work()
        with moves.change(monitor, ident) as m: m['started'] = 1
        again()
        force = page.get_by_role('button', name='Open it on server-2')
        check(force.is_visible() and force.is_disabled(), 'giving up the old server needs the name typed')
        shot(page, 'move-3-waiting')

        new.moves[ident].update(state='failed', error='demo does not work on this server')
        work(); again()
        check('The site runs on gaiaserver as before' in page.locator('#mvList article').inner_text() and page.get_by_role('button', name='Cancel the move').is_visible(), 'a failed move says where the site runs, with Try again and Cancel')
        shot(page, 'move-4-failed')
        page.get_by_role('button', name='Try again').click(); page.wait_for_timeout(300); work()
        new.moves[ident].update(state='open', phase='done', away=11.3, notes=[]); new.job = {'status': 'done', 'lines': [], 'result': {}}
        work(); again()
        text = page.locator('#mvList article').inner_text()
        check('It was away for 11 seconds' in text and 'switched off and kept as a way back' in text, 'afterwards it says how long the site was away and that there is a way back')
        delete = page.get_by_role('button', name='Delete the old copy')
        check(delete.is_disabled(), 'the old copy cannot be deleted before the name is typed')
        field = page.get_by_label('Type demo to confirm')
        field.fill('dem'); check(delete.is_disabled(), 'not with a part of it either')
        field.fill('demo'); page.wait_for_timeout(5000)
        check(field.input_value() == 'demo' and delete.is_enabled(), 'what is typed stays while the page refreshes itself')
        shot(page, 'move-5-moved')
        page.set_viewport_size({'width': 390, 'height': 844}); page.wait_for_timeout(300)
        check(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'nothing is wider than a phone')
        small = page.evaluate("[...document.querySelectorAll('#st-move button, #st-move select, #st-move input')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).map(b => b.textContent.slice(0, 30))")
        check(not small, f'every control is large enough to touch {small}')
        shot(page, 'move-6-phone')
        delete.click(); page.wait_for_timeout(300); work(); again()
        check(page.locator('#mvList').inner_text() == 'Nothing is being moved.', 'and once it is deleted the move is gone from the list')
        check(not errors, f'no script errors {errors}')
        browser.close()
finally:
    server.shutdown()
print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if results and all(results) else 1)
