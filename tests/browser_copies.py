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
        page.locator('#st-copies').screenshot(path=str(pictures / (name + '.png')))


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
        page = ctx.new_page(); page.set_default_timeout(30000); errors, asked = [], []
        page.on('pageerror', lambda e: errors.append(str(e)[:200]))
        page.on('dialog', lambda d: (asked.append(d.message), d.accept()))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin + '/#settings/copies'); page.locator('#lcAdd').wait_for(state='visible')
        again = lambda: (page.evaluate('atsCopies.load()'), page.wait_for_timeout(500))
        card = page.locator('#lcList article')
        check(page.locator('#lcList').inner_text() == 'No site has a live copy yet.', 'the page says that there is no live copy yet')
        page.locator('#lcFrom').select_option(label='gaiaserver'); page.locator('#lcService:enabled').wait_for()
        page.locator('#lcService').select_option('demo'); page.locator('#lcCheck .lb-check').wait_for()
        text = page.locator('#lcCheck').inner_text()
        check('Both servers are ready' in text and 'follows once a minute' in text and page.locator('#lcCheck img').count() == 0, 'both servers are asked, and what they say is shown as text')
        check(page.get_by_role('radio', name='Safe').is_checked() and page.get_by_role('radio', name='Fast').is_visible(), 'safe mode is chosen unless somebody changes it')
        auto = page.get_by_role('checkbox', name='Switch by itself')
        check(not auto.is_checked() and 'up to a minute of them can be missing' in page.locator('#lcAutoText').inner_text(), 'a site with files does not switch by itself unless somebody wants that, and it says why')
        shot(page, 'copy-1-choose')
        page.locator('#lcStart').click(); card.wait_for()
        check('takes the site away for some seconds' in asked[-1], 'the question before it starts says what happens')
        work(3); again()
        text = card.inner_text()
        check('In step' in text and 'PRIMARY' in text.upper() and 'SECONDARY' in text.upper() and 'Runs the site' in text, 'both servers are shown with their part')
        shot(page, 'copy-2-on')
        auto = card.first.get_by_role('checkbox', name='Switch by itself')
        auto.check(); page.wait_for_timeout(500)
        check('up to a minute' in asked[-1] and 'not heard this yet' in card.first.inner_text(), 'switching by itself asks when something can be missing, and says who has not heard it')
        work(2); again()
        check(home.set['auto'] and cloud.set['auto'] and 'not heard' not in card.first.inner_text(), 'both servers hear it')
        judge = page.locator('#lcList article').nth(1)
        check('Not covered' in judge.inner_text() and 'Account > D1 > Edit' in judge.inner_text(), 'the page says that nobody decides while the Monitor is off')
        was, copies_judge.boot = copies_judge.boot, lambda: 'boot of server-2'; again()
        check('This Monitor runs on server-2 itself' in judge.inner_text(), 'and warns when it runs on one of the servers')
        shot(page, 'copy-6-not-covered')
        copies_judge.boot = was
        cloudflare_central._call = d1 = D1(); d1.denied = True
        page.get_by_role('button', name='Turn on the backup').click(); page.wait_for_timeout(500)
        check('Add the permission Account > D1 > Edit' in page.locator('#stMessage').inner_text(), 'a missing permission is said by name, with where to add it')
        d1.denied = False; cloud.no_d1 = "Cloudflare refused the token. It needs Account > D1 > Edit"
        page.get_by_role('button', name='Turn on the backup').click(); page.wait_for_timeout(500); work(2); again()
        check('Covered' in judge.inner_text() and 'server-2: Cloudflare refused the token' in card.first.inner_text(), 'the backup is on, and the server that cannot use it is named')
        shot(page, 'copy-7-covered')
        page.get_by_role('button', name='Turn off the backup').click(); page.wait_for_timeout(500); work(2); copies._keep(monitor); again()
        check('Not covered' in judge.inner_text() and d1.db is None, 'it can be turned off, and nothing stays at Cloudflare')
        auto = card.first.get_by_role('checkbox', name='Switch by itself')
        auto.uncheck(); page.wait_for_timeout(500); work(2); again()
        check(not home.set['auto'] and card.count() == 1, 'and only a person decides again')
        page.get_by_label('How demo saves').select_option('fast'); page.wait_for_timeout(500)
        check(home.set['mode'] == 'fast' and 'last moment can be missing' in asked[-1], 'changing the mode says what it means')
        with page.expect_response(lambda r: r.request.method == 'POST'): page.get_by_role('button', name='Make server-2 the primary').click()
        work(2); again()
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
        small = page.evaluate("[...document.querySelectorAll('#lcList button, #lcList select, #lcList input:not([type=checkbox]), #lcList .lb-choice, #lcAdd button, #lcAdd select')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).map(b => b.textContent.slice(0, 30))")
        check(not small, f'every control is large enough to touch {small}')
        shot(page, 'copy-5-phone')
        page.get_by_role('button', name='Stop the live copy').click(); page.wait_for_timeout(300); work(); again()
        check(page.locator('#lcList').inner_text() == 'No site has a live copy yet.', 'and it can be stopped')
        # A Docker Compose app: whole copies, about a minute apart.
        home.about.update(compose=['demo'], databases=[], files=[], notes=['demo is a Docker Compose app.'])
        page.locator('#lcFrom').select_option(label='gaiaserver'); page.locator('#lcService:enabled').wait_for()
        page.locator('#lcService').select_option('demo'); page.locator('#lcCheck .lb-check').wait_for()
        auto = page.get_by_role('checkbox', name='Switch by itself')
        check(not auto.is_checked() and 'its own databases too, follows as a whole copy' in page.locator('#lcAutoText').inner_text() and page.locator('#lcMode').is_hidden(), 'a Compose app does not switch by itself unless somebody wants that, and it says why')
        page.locator('#lcStart').click(); card.wait_for(); work(3)
        home.set.update(port=None, still={'demo': {'at': time.time() - 30, 'pause': .4}}); cloud.set.update(port=None, still={'demo': {'at': time.time() - 30, 'pause': .4}}); work(); again()
        text = card.first.inner_text()
        check(re.search('From 3\\d seconds ago', text) and 'Less than a second' in text and 'In step' in text, 'it shows from when the last whole copy is, and how long the app stood still')
        shot(page, 'copy-8-compose-phone')
        home.down = True; work()
        with copies.change(monitor, copies.sets(monitor)[0]['id']) as s: s['seen'][home.id]['at'] -= 60
        again()
        check('what was saved after that is missing there' in card.first.inner_text(), 'who lets the second server take over reads what will be missing')
        check(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'nothing is wider than a phone here either')
        page.set_viewport_size({'width': 1280, 'height': 1000}); page.wait_for_timeout(300); shot(page, 'copy-9-compose-gone')
        check(not errors, f'no script errors {errors}')
        browser.close()
finally:
    server.shutdown()
print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if results and all(results) else 1)
