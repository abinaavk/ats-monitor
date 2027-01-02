"""After every change the page shows the new state by itself (static/js/fresh.js), and a new version of the Monitor shows without a hard refresh.

- every page, every part of Settings and every tab of a service asks for its own data again after a change, whoever made it
- an answer that was asked for before the change was done is not shown; a change that goes on as a job counts when the job is over
- what is half typed, and what is shown only once, stays
- a page that is open moves from one version of the Monitor to the next by itself, and only offers it while somebody types

    PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_fresh.py     (BROWSER_EXECUTABLE may select Chromium)
"""
import copy, os, re, shutil, subprocess, sys, tempfile, threading, time, traceback, urllib.request
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests
import made_up

ROOT = Path(__file__).resolve().parents[1]
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def soon(page, expression, label, seconds=6, arg=None):
    """True as soon as the page says so, with nobody touching it."""
    try: page.wait_for_function(expression, arg=arg, timeout=seconds * 1000); check(True, label)
    except Exception: check(False, label)


def sign_in(ctx, origin):
    for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
    assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
    page = ctx.new_page(); page.set_default_timeout(10000)
    return page


# ── every place asks again ─────────────────────────────────────────────────
NOT_ITS_OWN = re.compile(r'/api/(auth/|settings$|host$|manage/jobs|manage/dependencies|manage/operations|servers/[^/]+/health|versions|fleet$|mutes$|error-alerts$|pushes/waiting$|ai-access/pending$|keys/waiting$|settings/devices$)')
# These ask for nothing that a change could alter: a console, a form that is being filled in, a page about this browser.
STILL = {'terminal', 'deploy', 'store', 'find', 'settings', 'settings-appearance', 'tunnels', 'host-settings', 'login'}


def places(page):
    js = page.evaluate
    shut = lambda: js("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    tab = lambda name: (shut(), js(f"document.querySelector('.nav-link[data-tab={name}]:not(.active)')?.click()"))
    for name in ('overview', 'manage', 'ai', 'databases', 'docker'): yield name, lambda name=name: tab(name)
    for t in ('overview', 'config', 'hook', 'backups'): yield 'service-' + t, lambda t=t: (shut(), js("([n, t]) => openPanel(n, t)", ['community-hall-bookings', t]))
    for p in js("[...document.querySelectorAll('#actTabs [data-act-pane]')].map(b => b.dataset.actPane)"): yield 'activity-' + p, lambda p=p: (tab('activity'), js('p => vwShowActPane(p)', p))
    for s in js("[...new Set([...document.querySelectorAll('#tab-settings [data-settings]')].map(b => b.dataset.settings))]"): yield 'settings-' + s, lambda s=s: (shut(), js("s => { location.hash = '#settings/' + s; }", s))


def every_place(browser, origin, ids, control):
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block'); page = sign_in(ctx, origin); errors, asked = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    made_up.answers(page, ids, control)
    page.route('**/api/made-up-change', lambda r: r.fulfill(json={'ok': True, 'data': {}}))
    page.on('request', lambda r: asked.append(r.url.split(origin)[1].split('?')[0]) if r.method == 'GET' and '/api/' in r.url else None)
    page.goto(origin + '/'); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(4500)
    state = 'control mode' if control else 'beside ATS'
    for name, go in list(places(page)):
        asked.clear(); go(); page.wait_for_timeout(700)
        own = {p for p in asked if not NOT_ITS_OWN.search(p)}
        if name in STILL or not own: continue
        page.wait_for_timeout(300); asked.clear()
        page.evaluate("fetch('/api/made-up-change', { method: 'PUT' })"); page.wait_for_timeout(1100)
        missing = own - set(asked)
        # A tab of a service has the service itself in it; the rest of what was asked for belongs to the list behind it.
        if name.startswith('service-'): missing = {p for p in missing if p.endswith('/services/community-hall-bookings')}
        page.wait_for_timeout(3600)                           # the second look after a change belongs to this page, not to the next
        check(not missing, f'{state}: {name} is read again after a change {sorted(missing) if missing else ""}')
    check(not errors, f'{state}: no script errors {errors}')
    ctx.close()


# ── one change after the other, pressed like a person does ─────────────────
def pressed(browser, origin, ids):
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block'); page = sign_in(ctx, origin); errors = []
    page.on('pageerror', lambda e: errors.append(str(e))); page.on('dialog', lambda d: d.accept())
    made_up.answers(page, ids, True); page.route('**/api/made-up-change', lambda r: r.fulfill(json={'ok': True, 'data': {}}))
    ok = lambda route, data, status=200: route.fulfill(status=status, json={'ok': True, 'data': data})
    state = {'services': copy.deepcopy(made_up.SERVICES), 'backups': made_up.backups('community-hall-bookings'), 'records': copy.deepcopy(made_up.RECORDS), 'host': copy.deepcopy(made_up.HOST), 'slow': 0, 'job': None}
    target = next(s for s in state['services'] if s['name'] == 'community-hall-bookings')

    def services(route):
        r = route.request
        if r.method == 'GET' and r.url.endswith('/services'):
            said = copy.deepcopy(state['services']); wait, state['slow'] = state['slow'], 0       # what was true when it was asked, however late it arrives
            state.setdefault('held', []).append((route, said)) if wait else ok(route, {'services': said})
        elif r.method == 'GET': ok(route, dict(made_up.detail(next(s for s in made_up.SERVICES if s['name'] == target['name'])), status=target['status'])) if r.url.endswith('/' + target['name']) else route.fallback()
        elif r.url.endswith('/action'): target['status'] = {'stop': 'inactive', 'start': 'active', 'restart': 'active'}[r.post_data_json['action']]; ok(route, {'message': 'ok'})
        else: route.fallback()
    page.route(re.compile(r'/api/manage/services'), services)
    page.goto(origin + '/'); page.wait_for_selector('#activeServer:not([disabled])')
    page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_selector('.mg-row')
    row = "document.querySelector('.mg-row[data-name=community-hall-bookings]').innerText"

    # The list is being read when Stop is pressed: that answer says "Running" and arrives afterwards.
    page.evaluate("openPanel('community-hall-bookings')"); page.wait_for_selector('#mgActs [data-pa=stop]')
    state['slow'] = 1; page.evaluate('void fetchManage(true)'); page.wait_for_timeout(200)
    page.click('#mgActs [data-pa=stop]'); page.get_by_role('button', name='Stop service').click()
    page.wait_for_timeout(500)
    for route, said in state.pop('held', []): ok(route, {'services': said})
    soon(page, f"/Stopped/.test({row})", 'a service that was stopped says so in the list, though the list was being read at that moment')
    soon(page, "/Stopped/.test(document.querySelector('#mgPhSt').innerText) && !!document.querySelector('#mgActs [data-pa=start]')", 'and on its own page')

    # A backup is a job: the list of backups has it when the job is over.
    def jobs(route):
        if '/jobs/' not in route.request.url: return ok(route, {'jobs': []})
        over = time.time() - state['job'] > 1.5
        if over and not state.get('made'): state['made'] = True; state['backups'].insert(0, dict(state['backups'][0], id=99, filename='made_just_now.zip', timestamp=made_up.ago(0)))
        ok(route, {'id': 'a' * 16, 'op': 'backups.create', 'name': target['name'], 'status': 'done' if over else 'running', 'lines': [], 'next': 0, 'steps': [], 'started': None, 'finished': None, 'note': '',
                   'result': {'ok': True, 'data': {'filename': 'made_just_now.zip', 'size_bytes': 5, 'location': 'local'}} if over else None})
    def backups(route):
        if route.request.method == 'POST': state['job'] = time.time(); return ok(route, {'pending': True, 'job_id': 'a' * 16, 'op': 'backups.create', 'name': target['name']}, 202)
        if route.request.method == 'DELETE': state['backups'] = [b for b in state['backups'] if b['id'] != route.request.post_data_json['id']]; return ok(route, {})
        ok(route, {'backups': state['backups']}) if re.search(r'/backups\?name=', route.request.url) else route.fallback()
    page.route(re.compile(r'/api/manage/jobs'), jobs); page.route(re.compile(r'/api/manage/backups'), backups)
    page.click('#mgt-backups'); page.wait_for_selector('#mgBkList td'); page.click('#bkLocal')
    soon(page, "/made_just_now/.test(document.querySelector('#mgBkList').innerText)", 'a backup is in the list when its job is over', 10)
    page.click('[data-bk=delete] >> nth=0'); page.locator('.mg-confirm[open] button', has_text='Delete backup').click()
    soon(page, "!/made_just_now/.test(document.querySelector('#mgBkList').innerText)", 'and gone when it was deleted')
    page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")

    # Settings of the server are changed in a dialog; the page behind it shows them. An older server answers with a job that nothing on this page follows.
    def settings(route):
        if route.request.method == 'PUT': state['host']['service_user'] = 'somebody-else'
        ok(route, state['host'])
    page.route(re.compile(r'/api/manage/settings'), settings)
    page.evaluate("location.hash = '#settings/general'"); page.wait_for_function("document.querySelector('#stHostOverview').innerText.includes('Service user')")
    page.evaluate("fetch('/api/manage/settings', { method: 'PUT', headers: { 'X-Requested-With': 'ats-monitor' }, body: '{}' })")
    soon(page, "document.querySelector('#stHostOverview').innerText.includes('somebody-else')", 'what was changed in the settings of the server is on the page behind them')

    # DNS: a record that is removed. And what somebody types into the form beside it stays.
    def records(route):
        if route.request.method == 'DELETE': state['records'] = state['records'][1:]; return ok(route, {})
        ok(route, {'records': state['records']}) if '/zones/' in route.request.url else route.fallback()
    page.route(re.compile(r'/api/cloudflare-dns/(zones|records)'), records)
    page.evaluate("location.hash = '#settings/integrations'"); page.wait_for_selector('.int-dns tbody tr')
    first = page.locator('.int-dns tbody tr').first.locator('td').nth(1).inner_text()
    page.locator('.int-dns tbody tr').first.get_by_role('button', name='Delete').click()
    soon(page, "name => document.querySelector('.int-dns tbody tr td:nth-child(2)').innerText !== name", 'a DNS record that was deleted is gone from the list', arg=first)
    page.select_option('.int-dnshead select', index=1); page.evaluate("fetch('/api/made-up-change', { method: 'PUT' })"); page.wait_for_timeout(1200)
    check(page.evaluate("document.querySelector('.int-dnshead select').selectedIndex") == 1, 'the domain that was chosen stays chosen')
    page.evaluate("document.querySelector('#intGitUrl').closest('details')?.setAttribute('open', '')")
    page.locator('#intGitUrl').fill('https://git.half-typed.example'); page.evaluate("fetch('/api/made-up-change', { method: 'PUT' })"); page.wait_for_timeout(1200)
    check(page.locator('#intGitUrl').input_value() == 'https://git.half-typed.example', 'what is half typed stays when something else changes')

    # Shown once: it stays until it was copied.
    page.evaluate("location.hash = '#settings/servers'"); page.wait_for_selector('#serverList .srv-card')
    page.locator('#serverList details').evaluate_all('all => all.forEach(d => d.open = true)')
    card = page.locator('#serverList .srv-card[data-local="0"]'); card.locator('input[name=repository]').fill('owner/fresh'); card.locator('input[name=service]').fill('shop'); card.locator('button', has_text='Create mapping').click()
    page.wait_for_selector('.fleet-secret'); page.wait_for_timeout(1500)
    check(page.locator('.fleet-secret').count() == 1, 'a secret that is shown only once stays on the page after the change that made it')
    page.locator('.fleet-secret button', has_text='I have saved it').click()
    soon(page, "!!document.querySelector('#serverList li[data-repository=\"owner/fresh\"]')", 'then the new mapping is in the list')
    check(not errors, f'no script errors {errors}'); ctx.close()


# ── an update of a server ──────────────────────────────────────────────────
def updating(browser, origin, fixture):
    """The server says that a version is waiting, which it found before the update. Pressing Update settles it at once."""
    import fleet_api
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block'); page = sign_in(ctx, origin); page.on('dialog', lambda d: d.accept())
    sid, now = fixture.node['id'], time.time()
    fixture.primary.kv_set('fleet_state', {sid: {'status': 'up', 'last_ok': now, 'metrics': {'at': now - 20, 'ats': 'bbbbbbb', 'companion': 'aaaaaaa', 'update_waiting': {'ats': None, 'companion': 'ccccccc'}}}})
    page.goto(origin + '/#settings/servers'); line = f"document.querySelector('#fleetOverview tr[data-id=\"{sid}\"]').innerText"
    page.wait_for_function(f"/aaaaaaa → ccccccc/.test({line})")
    answer = {'ats': {'changed': False, 'before': 'bbbbbbb', 'after': 'bbbbbbb', 'commits': []}, 'companion': {'changed': True, 'before': 'aaaaaaa', 'after': 'ddddddd', 'commits': ['Newer']}, 'restart': False}
    with patch.object(fleet_api, 'remote', return_value=answer):
        page.locator(f'#fleetOverview tr[data-id="{sid}"] button', has_text='Update').click()
        soon(page, f"!/Updat(e available|ing…)/.test({line}) && !/→/.test({line})", 'a server that was updated no longer offers the update')
    fixture.primary.kv_set('fleet_state', {sid: {'status': 'up', 'last_ok': now, 'metrics': {'at': time.time() + 5, 'ats': 'bbbbbbb', 'companion': 'ddddddd', 'update_waiting': {'ats': None, 'companion': 'ccccccc'}}}})
    page.reload(); page.wait_for_function(f"!!document.querySelector('#fleetOverview tr[data-id=\"{sid}\"]')")
    check('→' not in page.evaluate(line), 'nor after a reload, while that server still repeats what it found before')
    ctx.close()


# ── from one version of the Monitor to the next ────────────────────────────
NEXT = '''import sys
from pathlib import Path
from unittest.mock import patch
from werkzeug.serving import make_server
from cluster_support import Store
import servers_api
root = Path(sys.argv[2])                                                     # the data of the test, as in test_servers.py
patch.object(servers_api, 'Store', return_value=Store(root / 'primary.db')).start()
patch('ats_server_cli.default_pairing_path', return_value=root / 'pairing' / 'pairing.json').start()
import app
print('ready', flush=True)
make_server('127.0.0.1', int(sys.argv[1]), app.app, threaded=True).serve_forever()
'''


def next_version(number, port, data):
    """The same Monitor as its next version: one script and one page changed. It takes over the port and the data, as an update does."""
    folder = Path(tempfile.mkdtemp(prefix='next-version-'))
    for entry in ROOT.iterdir():
        if entry.name in ('.git', 'android', 'tests', '__pycache__', 'venv', 'looks'): continue
        (shutil.copytree if entry.is_dir() else shutil.copy)(entry, folder / entry.name)
    for name in ('templates/index.html', 'static/js/main.js'):
        text = (folder / name).read_text(); assert 'Health of this server' in text
        (folder / name).write_text(text.replace('Health of this server', f'Version {number} of this page'))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(folder), *(str(Path(p).resolve()) for p in os.environ.get('PYTHONPATH', '').split(os.pathsep) if p and Path(p).resolve() not in (ROOT, ROOT / 'tests'))]))
    process = subprocess.Popen([sys.executable, '-c', NEXT, str(port), str(data)], cwd=folder, env=env, stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline().strip() == 'ready'
    for _ in range(100):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/login', timeout=2).read(); break
        except OSError: time.sleep(0.1)
    return process, folder


def versions(browser, server, origin, data):
    port, left = server.server_port, []
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True); page = sign_in(ctx, origin); typing = ctx.new_page()          # with the service worker, as in the app
    page.goto(origin + '/'); page.wait_for_selector('#activeServer:not([disabled])')
    check('Health of this server' in page.locator('#pageSub').text_content(), 'the version that runs first')
    page.reload(); page.wait_for_selector('#activeServer:not([disabled])')                # its files are kept by the browser now
    typing.goto(origin + '/#settings/account'); typing.wait_for_selector('#stDisplayName'); typing.locator('#stDisplayName').fill('Half typed')
    process = None
    try:
        server.shutdown(); server.server_close()
        process, folder = next_version(2, port, data); left.append(folder)
        page.bring_to_front()
        soon(page, "/Version 2/.test(document.querySelector('#pageSub')?.textContent || '')", 'a page that is open moves to the new version by itself', 40)
        typing.bring_to_front()
        soon(typing, "document.querySelector('#newVersion')?.checkVisibility()", 'a page where somebody types offers it', 40)
        check(typing.locator('#stDisplayName').input_value() == 'Half typed', 'and keeps what was typed')
        with typing.expect_navigation(): typing.click('#newVersionLoad')
        typing.wait_for_selector('#activeServer:not([disabled])'); typing.evaluate("document.querySelector('.nav-link[data-tab=overview]').click()")          # the script of the new version writes this line
        soon(typing, "/Version 2/.test(document.querySelector('#pageSub')?.textContent || '') && !document.querySelector('#newVersion').checkVisibility()", 'pressing it loads the new version')
        process.terminate(); process.wait(20); process, folder = next_version(3, port, data); left.append(folder)
        fresh = ctx.new_page(); fresh.goto(origin + '/')
        soon(fresh, "/Version 3/.test(document.querySelector('#pageSub')?.textContent || '')", 'and the one after that shows on the next ordinary load')
    finally:
        if process: process.terminate(); process.wait(20)
        for folder in left: shutil.rmtree(folder, ignore_errors=True)
        ctx.close()


fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin, ids = 'http://127.0.0.1:' + str(server.server_port), [fixture.local['id'], fixture.node['id']]
try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for step in (lambda: every_place(browser, origin, ids, True), lambda: pressed(browser, origin, ids), lambda: updating(browser, origin, fixture), lambda: versions(browser, server, origin, fixture.root)):
            try: step()
            except Exception as error: check(False, f'stopped: {str(error).splitlines()[0][:300]} (line {[f.lineno for f in traceback.extract_tb(error.__traceback__) if f.filename == __file__][-1]})')
        browser.close()
finally:
    with __import__('contextlib').suppress(Exception): server.shutdown()
    fixture.doCleanups()
print('ALL PASSED' if all(results) else f'{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
