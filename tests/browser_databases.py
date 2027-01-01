"""The Databases page in a real browser at PC and phone size: set-up, a new database and its secret, links, outside access, backups,
restore, delete, and correcting where a service keeps its data.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_databases.py
(BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps a picture of every screen)

ATS's answers come from the test (no server is contacted); the page, its dialogs and its requests are real.
Exit status: 0 all pass, 1 a check failed.
"""
import copy, os, re, sys, threading, time
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
SHOTS, SECRET, NOW = os.environ.get('SHOTS'), 'dbw_' + 'Zq7' * 14, time.time()
results, sent, jobs, state = [], [], {}, {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def database(name, public=False, services=(), used_by=(), size=8_400_000, read=False, write=True, last=3600 * 9):
    return {'id': name, 'name': name, 'pg': name + '_ab12', 'created': NOW - 86400 * 20, 'public': public, 'web': 'https://database.example.com/' + name, 'limits': {'seconds': 10, 'rows': 1000},
            'secrets': {'write': {'hint': 'x9Kd', 'created': NOW - 86400 * 20} if write else None, 'read': {'hint': 'p2Qa', 'created': NOW - 86400 * 3} if read else None},
            'services': [{'name': s, 'access': 'write', 'variable': 'DATABASE_URL', 'web': False} for s in services], 'used_by': list(used_by), 'size': size, 'last_backup': NOW - last if last else None}


def service(name, kind, move=None, **more):
    labels = {'folder': "Files in ATS's database folder", 'code': "Files in the app's own folder", 'managed': 'A database ATS manages', 'external': 'On another server', 'none': 'Keeps no data', 'server': 'Another database on this server'}
    return dict({'service': name, 'kind': kind, 'label': labels[kind], 'engine': 'sqlite', 'files': [], 'server': None, 'database': None, 'confirmed': False, 'evidence': None, 'found': None, 'move': move,
                 'checked': NOW, 'folder': '/srv/database/' + name, 'own_backup': kind in ('folder', 'code'), 'last_backup': '2026-12-29 18:30:00', 'note': None}, **more)


def fresh(ready=True):
    state.clear()
    state.update(engine={'ready': ready, 'running': ready, 'version': '16.4' if ready else None, 'error': None, 'installed': False, 'can_install': True, 'port': 5433 if ready else None, 'data': '/srv/ats-postgres/16',
                         'host': 'database.example.com' if ready else None, 'tunnel': None, 'suggested_host': 'database.example.com', 'gateway': True, 'drive': False,
                         'rewind': {'on': False, 'days': 7, 'gigabytes': 10, 'limits': {'days': [1, 30], 'gigabytes': [1, 1000]}, 'used': 0, 'free': 92 * 1024 ** 3, 'windows': [], 'problem': None}},
                 databases=[database('club', True, ['forum'], [{'server': 'Second server', 'service': 'stats'}], 52_000_000, True), database('notes', services=['blog'])] if ready else [],
                 services=[service('forum', 'managed', database='club', confirmed=True, engine='postgres'), service('blog', 'managed', database='notes', confirmed=True, engine='postgres'),
                           service('gallery', 'code', 'code', files=['instance/gallery.db'], evidence='gallery.db is in the app folder and changes'),
                           service('store', 'folder', 'ready', files=['store.db'], evidence='store.db is in its database folder'), service('status', 'none', evidence='No database file or address was found')] if ready else
                          [service('gallery', 'code', 'code', files=['instance/gallery.db'], evidence='gallery.db is in the app folder and changes')],
                 backups=[{'id': 4, 'name': 'notes', 'filename': 'notes_20261229_183000_ab12.dump', 'location': 'local', 'size': 412_000, 'reason': 'nightly', 'created': NOW - 3600 * 9, 'database_id': 'notes', 'exists': True},
                          {'id': 3, 'name': 'notes', 'filename': 'notes_20261228_101500_ab12.dump', 'location': 'local', 'size': 398_000, 'reason': 'manual', 'created': NOW - 86400 * 2, 'database_id': 'notes', 'exists': True},
                          {'id': 1, 'name': 'old-shop', 'filename': 'old-shop_20261201_090000_ab12.dump', 'location': 'local', 'size': 90_000, 'reason': 'before delete', 'created': NOW - 86400 * 29, 'database_id': None, 'exists': False}])


def answer(route):
    request = route.request; path = re.sub(r'^https?://[^/]+/api/manage', '', request.url).split('?')[0]; method = request.method
    body = request.post_data_json if request.post_data else None
    if method != 'GET': sent.append((method, path, body))
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    def job(op, name, data=None, error=None, then=None):
        ident = 'j%d' % (len(jobs) + 1)
        jobs[ident] = {'id': ident, 'op': op, 'name': name, 'polls': 0, 'then': then, 'result': {'ok': False, 'code': 'conflict', 'error': error} if error else {'ok': True, 'data': data or {}}}
        route.fulfill(status=202, json={'ok': True, 'data': {'job_id': ident, 'op': op, 'name': name}})
    if path.startswith('/jobs/'):
        j = jobs[path[6:]]; j['polls'] += 1; over = j['polls'] > 1
        if over and j['then']: j['then'](); j['then'] = None
        return ok({'id': j['id'], 'op': j['op'], 'name': j['name'], 'status': 'running' if not over else 'done' if j['result']['ok'] else 'failed', 'lines': [], 'steps': [], 'next': 0, 'result': j['result'] if over else None})
    if path == '/jobs': return ok({'jobs': []})
    if path == '/tunnels': return ok({'tunnels': [{'id': 't1', 'name': 'home', 'default': True}, {'id': 't2', 'name': 'club', 'default': False}]})
    if path == '/backups/tests':
        return ok({'settings': {'every': 'day'}, 'key': None, 'tests': [{'kind': 'database', 'name': 'notes', 'newest': {'id': 4, 'filename': 'x', 'at': NOW}, 'gdrive': None,
                   'local': {'state': 'passed', 'message': '3 tables with 120 rows came back', 'at': NOW - 7200, 'location': 'local'}}]})
    if not path.startswith('/databases'): return ok({})
    path = path[10:]; found = lambda n: next(d for d in state['databases'] if d['name'] == n)
    if path == '': return route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'}) if state.get('old') else ok({k: copy.deepcopy(state[k]) for k in ('engine', 'databases', 'services')})
    if path == '/setup': return job('databases.setup', 'databases', then=lambda: fresh() or state.update(databases=[]))
    if path == '/engine': return job('databases.engine', 'databases', then=lambda: state['engine'].update(running=True, error=None))
    if path == '/address': return job('databases.host', body['domain'], {'warnings': []}, then=lambda: state['engine'].update(host=body['domain']))
    if path == '/rewind':
        def rewind():
            windows = [{'from': NOW - 86400 * 3, 'until': NOW - 86400 * 2, 'live': False}, {'from': NOW - 3600 * 20, 'until': NOW, 'live': True}] if body['on'] else []
            state['engine']['rewind'].update(body, used=int(1.3 * 1024 ** 3) if body['on'] else 0, windows=windows)
            for d in state['databases']: d['rewind'] = windows
        return job('databases.rewind.set', 'databases', then=rewind)
    if path == '/backups' and method == 'GET':
        name = re.search(r'name=([a-z0-9_-]+)', request.url)
        return ok({'backups': [b for b in state['backups'] if not name or b['database_id'] == name[1]]})
    if path == '/backups/test': return job('databases.backup.test', 'notes', {'state': 'passed', 'message': '3 tables with 118 rows came back', 'restore_tested': True})
    if path == '/revive': return job('databases.revive', body['name'], then=lambda: state['databases'].append(database(body['name'], write=False, last=None)))
    if path.startswith('/where/'):
        row = next(s for s in state['services'] if s['service'] == path[7:])
        row.update(kind=body['kind'], server=body.get('server'), database=body.get('database'), confirmed=True, own_backup=False, label='On another server', evidence='You said so')
        return ok(row)
    if path == '/db':
        if any(d['name'] == body['name'] for d in state['databases']): return route.fulfill(status=409, json={'ok': False, 'code': 'conflict', 'error': 'There is already a database named ' + body['name']})
        state['databases'].append(database(body['name'], size=7_600_000, last=None))
        return ok(dict(found(body['name']), shown_once={'secret': SECRET, 'url': f'postgresql://{body["name"]}_ab12_rw:{SECRET}@127.0.0.1:5433/{body["name"]}_ab12', 'web': 'https://database.example.com/' + body['name']}))
    name, _, rest = path[4:].partition('/')
    if rest == 'secret':
        found(name)['secrets'][body['access']] = {'hint': 'zZz1', 'created': NOW} if body['action'] == 'reset' else None
        return ok(dict(found(name), **({'shown_once': {'secret': SECRET, 'url': 'postgresql://x', 'web': None}} if body['action'] == 'reset' else {})))
    if rest == 'links':
        if body['service'] == 'store' and not body['replace']: return job('databases.link', name, error='store already has DATABASE_URL. Linking would replace it, so the app would stop using the database it uses now.')
        return job('databases.link', name, then=lambda: found(name)['services'].append({'name': body['service'], 'access': body['access'], 'variable': body['variable'], 'web': False}))
    if rest == 'public': return job('databases.public', name, {'warnings': []}, then=lambda: found(name).update(public=body['on']))
    if rest == 'limits': found(name)['limits'] = body; return ok({})
    if rest == 'used-by': found(name)['used_by'] = body['others']; return ok({})
    if rest == 'rewind': return job('databases.rewind', name, then=lambda: body.get('into') and state['databases'].append(database(body['into'], write=False, last=None)))
    if rest in ('backup', 'restore'): return job('databases.' + rest, name)
    if method == 'DELETE' and not rest: return job('databases.delete', name, then=lambda: state['databases'].remove(found(name)))
    return ok({})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            fresh(False); sent.clear()
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/manage/'), answer)

            def shot(name):
                if SHOTS: page.wait_for_timeout(300); page.screenshot(path=f'{SHOTS}/{name}-{width}.png')
                sideways = page.evaluate("""() => { const d = [...document.querySelectorAll('dialog[open]')].pop(), W = innerWidth;
                    return document.documentElement.scrollWidth > W + 1 || (d && d.scrollWidth > d.clientWidth + 1) || /\\b(undefined|NaN|null)\\b/.test((d || document.querySelector('main') || document.body).innerText); }""")
                check(not sideways, f'{width}px {name}: fits the screen, nothing broken is shown')

            last = lambda: sent[-1] if sent else None
            submit = lambda: page.click('#dbForm [type=submit]')
            closed = lambda: page.wait_for_function("!document.querySelector('#dbForm').open", timeout=15000)
            text = lambda sel: page.locator(sel).inner_text()

            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            if width < 900:
                page.click('#tbMore'); page.locator('#finder .fd-tile', has_text='Databases').click()
                check('active' in page.locator('#tbMore').get_attribute('class'), f'{width}px: Databases is under More in the bottom bar')
            else: page.click('.nav-link[data-tab=databases]')
            page.wait_for_selector('[data-act=setup]'); shot('1-not-set-up')

            page.click('[data-act=setup]'); page.wait_for_selector('#dbForm[open]'); shot('2-set-up')
            submit(); closed(); check(sent[-1] == ('POST', '/databases/setup', {}), f'{width}px: set-up is sent')
            page.wait_for_selector('[data-act=new]')

            # A new database: its secret is shown once, and is gone from the page after that.
            page.click('[data-act=new]'); page.fill('#dbf-name', 'My Notes'); submit(); page.wait_for_timeout(200)
            check(page.locator('#dbForm .mg-form-err').is_visible() and len(sent) == 1, f'{width}px: a wrong name is refused before it is sent')
            page.fill('#dbf-name', 'diary'); submit(); page.wait_for_selector('#dbForm [data-copyval]'); shot('3-secret-once')
            check(SECRET in text('#dbForm') and 'cannot be shown again' in text('#dbForm'), f'{width}px: the secret is shown, and that it is the only time')
            page.click('#dbForm [data-close]'); page.wait_for_timeout(200)
            check(SECRET not in page.content(), f'{width}px: the secret is nowhere in the page after closing')
            check('ends in' in text('#dbPanelBody'), f'{width}px: the new database is open')

            fresh(); page.evaluate("document.querySelector('#dbPanel').close(); fetchDatabases(true)"); page.wait_for_selector('[data-db=notes]'); page.wait_for_timeout(300); shot('4-page')
            check('gallery' in text('.db-wheres') and 'needs a code change' in text('.db-wheres'), f'{width}px: a service that opens SQLite itself is named as needing a code change')
            page.locator('.db-wheres').scroll_into_view_if_needed(); shot('5-where')

            # Correcting where a service keeps its data.
            page.click('[data-where=status]'); page.select_option('#dbf-kind', 'external'); submit(); page.wait_for_timeout(150)
            check('Say which server' in text('#dbForm .mg-form-err'), f'{width}px: another server needs its name')
            page.fill('#dbf-server', 'Home server'); page.select_option('#dbf-engine', 'mysql'); shot('6-correct'); submit(); closed()
            check(last() == ('PUT', '/databases/where/status', {'kind': 'external', 'engine': 'mysql', 'server': 'Home server'}), f'{width}px: the correction is sent')
            page.wait_for_function("document.querySelector('.db-wheres').innerText.includes('On Home server')"); check('confirmed by you' in text('.db-wheres'), f'{width}px: the correction shows')

            # Links.
            page.click('[data-db=notes]'); page.wait_for_selector('#dbBackups li'); shot('7-database')
            page.locator('#dbPanel summary').first.click(); page.locator('.db-code').first.scroll_into_view_if_needed(); shot('8-how-to-connect')
            page.click('[data-do=link]'); page.select_option('#dbf-service', 'gallery')
            check('its code must change' in text('#dbForm'), f'{width}px: linking says when a link alone is not enough'); shot('9-link')
            page.select_option('#dbf-service', 'store'); submit(); page.wait_for_selector('#dbForm .mg-form-err:visible', timeout=15000)
            check('already has DATABASE_URL' in text('#dbForm'), f'{width}px: a setting in use is not replaced silently, and the dialog says so')
            page.check('[data-f=replace]'); submit(); closed()
            check(last() == ('POST', '/databases/db/notes/links', {'service': 'store', 'access': 'write', 'variable': 'DATABASE_URL', 'replace': True}), f'{width}px: the link is sent')
            page.wait_for_function("document.querySelector('#dbPanelBody').innerText.includes('store')")

            # Outside access is a decision, and says what it means.
            page.click('[data-do=public]'); shot('10-outside')
            check('Anyone on the internet' in text('#dbForm'), f'{width}px: turning on outside access says what it does')
            submit(); closed(); check(last() == ('PUT', '/databases/db/notes/public', {'on': True}), f'{width}px: outside access is sent')
            page.wait_for_function("document.querySelector('#dbPanelBody').innerText.includes('Open at')")

            # Backups: what the last test restore said, and testing one now.
            page.wait_for_function("document.querySelector('#dbBackups').innerText.includes('3 tables with 120 rows')"); page.click('[data-btest="3"]')
            check(last() == ('POST', '/databases/backups/test', {'id': 3}), f'{width}px: testing a backup is sent')
            page.wait_for_function("document.querySelector('#mgToast').innerText.includes('118 rows came back')", timeout=15000); page.wait_for_timeout(300)

            # A restore wants the name typed.
            page.locator('[data-restore="3"]').scroll_into_view_if_needed(); shot('11-backups'); page.click('[data-restore="3"]')
            check(page.locator('#dbForm [type=submit]').is_disabled(), f'{width}px: a restore waits for the typed name')
            page.fill('#dbType', 'notes'); shot('12-restore'); submit(); closed()
            check(last() == ('POST', '/databases/db/notes/restore', {'backup_id': 3, 'confirm': 'notes'}), f'{width}px: the restore is sent')

            # Rewind: off until it is turned on, then to any moment there is a history of, beside the current database or in its place.
            page.click('#dbPanel [data-close]'); page.wait_for_timeout(200); page.click('[data-act=rewind]'); shot('12a-rewind-on')
            page.fill('#dbf-days', '40'); submit(); page.wait_for_timeout(150); check('from 1 to 30' in text('#dbForm .mg-form-err'), f'{width}px: too many days are refused')
            page.fill('#dbf-days', '5'); submit(); closed(); check(last() == ('PUT', '/databases/rewind', {'on': True, 'days': 5, 'gigabytes': 10}), f'{width}px: turning rewind on is sent')
            page.wait_for_function("document.querySelector('#dbBody').innerText.includes('1.3 GB of 10 GB used')"); shot('12b-page-with-rewind')
            page.click('[data-db=notes]'); page.wait_for_selector('#dbBackups li'); page.locator('[data-do=rewind]').scroll_into_view_if_needed(); page.click('[data-do=rewind]'); shot('12c-rewind')
            at = page.input_value('#dbf-at'); page.fill('#dbf-at', page.evaluate("s => { const t = new Date((s - 36 * 3600) * 1000); return new Date(t - t.getTimezoneOffset() * 60000).toISOString().slice(0, 19); }", NOW))
            submit(); page.wait_for_timeout(150); check('no history of that moment' in text('#dbForm .mg-form-err'), f'{width}px: a moment in the hole is refused')
            page.fill('#dbf-at', at); submit(); closed()
            check(last()[1] == '/databases/db/notes/rewind' and last()[2]['into'] == 'notes-before' and abs(last()[2]['at'] - (time.time() - 600)) < 120, f'{width}px: it goes to a new database, at the moment in the field')
            page.wait_for_function("document.querySelector('#dbPanelTitle').textContent === 'notes-before'")
            page.click('#dbPanel [data-close]'); page.wait_for_timeout(200); page.click('[data-db=notes]'); page.wait_for_selector('#dbBackups li'); page.click('[data-do=rewind]'); page.select_option('#dbf-how', 'place'); shot('12d-rewind-in-place')
            submit(); page.wait_for_timeout(150); check('Type notes' in text('#dbForm .mg-form-err'), f'{width}px: in place wants the name typed')
            page.fill('#dbf-confirm', 'notes'); submit(); closed(); check(last()[2].get('confirm') == 'notes' and 'into' not in last()[2], f'{width}px: in place is sent')
            page.wait_for_timeout(300)

            # A database in use, or open, cannot be deleted from here; a free one can, by typing its name.
            count = len(sent); page.click('[data-do=delete]'); page.wait_for_timeout(200)
            check(len(sent) == count and not page.locator('#dbForm').is_visible() and 'Unlink' in text('#mgToast'), f'{width}px: a database that is used is not deleted')
            page.click('#dbPanel [data-close]'); page.click('#dbReviveBtn'); page.wait_for_selector('#dbf-backup'); page.select_option('#dbf-backup', '1'); page.fill('#dbf-name', 'old-shop'); shot('13-bring-back')
            submit(); closed(); check(last() == ('POST', '/databases/revive', {'name': 'old-shop', 'backup_id': 1}), f'{width}px: a deleted database is brought back')
            page.wait_for_function("document.querySelector('#dbPanelTitle').textContent === 'old-shop' && document.querySelector('#dbPanelBody').innerText.includes('Make one')")
            page.click('[data-do=delete]'); page.fill('#dbType', 'old-shop'); submit(); closed()
            check(last() == ('DELETE', '/databases/db/old-shop', {'confirm': 'old-shop'}), f'{width}px: a free database is deleted after typing its name')
            page.wait_for_function("!document.querySelector('[data-db=old-shop]')")

            # PostgreSQL stopped, and a server whose ATS is older.
            state['engine'].update(running=False, error='PostgreSQL did not answer.'); page.evaluate('fetchDatabases(true)'); page.wait_for_selector('[data-act=start]'); shot('14-stopped')
            check(page.locator('#dbNewBtn').is_disabled(), f'{width}px: nothing can be made while PostgreSQL is stopped')
            page.click('[data-act=start]'); page.wait_for_function("!document.querySelector('[data-act=start]')", timeout=15000)
            state['old'] = True; page.reload(); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_function("document.querySelector('#dbBody').innerText.includes('too old')", timeout=15000)
            check(page.locator('#tab-databases.active').count() == 1, f'{width}px: the page is still open after a reload, and says ATS is too old')
            check(not errors, f'{width}px: no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
