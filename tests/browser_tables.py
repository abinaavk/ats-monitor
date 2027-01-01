"""Looking at the tables of a database in a real browser at PC and phone size.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_tables.py     (BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps pictures)

The rows are real: ATS's own reader (ats_tables.py) answers from a SQLite file made here, also for the database that is PostgreSQL on a server.
Exit status: 0 all pass, 1 a check failed.
"""
import os, re, sqlite3, sys, tempfile, threading, time, types
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(os.path.join(os.path.dirname(__file__), '..', '..', 'ats'))))
import ats_datamap, ats_tables
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin, SHOTS, NOW = 'http://127.0.0.1:' + str(server.server_port), os.environ.get('SHOTS'), time.time()
results, sent, state = [], [], {}

home = os.path.realpath(tempfile.mkdtemp()); os.chmod(home, 0o755); folder = home + '/store'; os.mkdir(folder)
c = sqlite3.connect(folder + '/store.db')
c.executescript('''CREATE TABLE orders(id INTEGER PRIMARY KEY, customer TEXT, city TEXT, total REAL, note TEXT, receipt BLOB); CREATE TABLE empty_one(a, b); CREATE VIEW big_orders AS SELECT id, customer, total FROM orders WHERE total > 900;''')
c.executemany('INSERT INTO orders VALUES (?,?,?,?,?,?)', [(i, f'Customer {i:03}', ('Chennai', 'Madurai', None)[i % 3], i * 8.25, 'Leave it <b>at the door</b>. ' * 40 if i == 2 else '' if i == 3 else None, b'\0' * 2048 if i == 1 else None) for i in range(1, 131)])
c.commit(); c.close()
sqlite3.connect(folder + '/second.db').execute('CREATE TABLE settings(k TEXT PRIMARY KEY, v)').connection.commit()


class Problem(Exception):
    def __init__(self, text, code=''): super().__init__(text); self.code = code


ats = types.SimpleNamespace(ATS_HOME=home, SERVICE_USER='nobody', ServiceOpError=Problem, db=types.SimpleNamespace(query=lambda q, v, **_: {'name': v[0]}))
_patch.object(ats_tables.runtime, 'paths', lambda a, s: (home, folder)).start(); _patch.object(ats_datamap, 'records', lambda a: {}).start()


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def answer(route):
    r = route.request; path = r.url.split('/api/manage')[1].split('?')[0]; body = r.post_data_json if r.post_data else None
    ok = lambda data: route.fulfill(json={'ok': True, 'data': data})
    if path.startswith('/tables/'):
        sent.append((path, body))
        if state.get('old'): return route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
        ask = dict(body)
        if ask.pop('database', None): ask.update(service='store', file='store.db')
        try: data = ats_tables.run(ats, path[1:].replace('/', '.'), ask)
        except Problem as error: return route.fulfill(status=409, json={'ok': False, 'code': error.code, 'error': str(error)})
        if 'database' in body: data.pop('files', None); data.pop('file', None)
        return ok(data)
    if path == '/databases':
        return ok({'engine': {'ready': True, 'running': True, 'version': '16.4', 'port': 5433, 'host': None, 'gateway': True, 'drive': False}, 'databases': [
            {'id': 'club', 'name': 'club', 'pg': 'club_ab12', 'created': NOW - 86400, 'public': False, 'web': None, 'limits': {'seconds': 10, 'rows': 1000}, 'secrets': {'write': None, 'read': None}, 'services': [], 'used_by': [], 'size': 8e6, 'last_backup': None}],
            'services': [{'service': n, 'kind': k, 'label': "Files in ATS's database folder", 'engine': e, 'files': f, 'server': None, 'database': None, 'confirmed': True, 'evidence': None, 'found': None, 'move': None, 'own_backup': True, 'last_backup': None, 'note': None}
                         for n, k, e, f in (('store', 'folder', 'sqlite', ['store.db', 'second.db']), ('status', 'none', None, []))]})
    return ok({'jobs': [], 'tests': [], 'backups': []})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            state.clear(); sent.clear()
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/manage/'), answer)
            say = lambda ok, label: check(ok, f'{width}px: {label}')
            text = lambda sel='#dbTables': page.locator(sel).inner_text()
            ready = lambda: page.wait_for_selector('#dbTables .tb-scroll[aria-busy=false]')
            cells = lambda column: page.eval_on_selector_all(f'#dbTables tbody tr td:nth-child({column})', 'x => x.map(y => y.textContent)')

            def shot(name):
                if SHOTS: page.wait_for_timeout(300); page.screenshot(path=f'{SHOTS}/tables-{name}-{width}.png')
                say(page.evaluate("""() => { const d = document.getElementById('dbTables'), t = d.open ? d : document.body; return document.documentElement.scrollWidth <= innerWidth + 1 && d.scrollWidth <= d.clientWidth + 1
                    && d.getBoundingClientRect().bottom <= innerHeight + 1 && !/\\b(undefined|NaN|null)\\b/.test(t.innerText); }"""), f'{name} fits the screen, nothing broken is shown')

            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])'); page.evaluate("document.querySelector('.nav-link[data-tab=databases]').click()")
            page.wait_for_selector('[data-look=store]'); say(page.locator('[data-look]').count() == 1, 'only what has tables offers them')
            page.click('[data-db=club]'); page.click('[data-do=tables]'); ready()
            say(cells(1)[:2] == ['empty'] or 'This table is empty' in text(), 'the first table is open at once'); page.select_option('#tbTable', '1'); ready()
            say('Rows 1 to 50 of 130' in text() and len(cells(1)) == 50 and cells(3)[2] == 'Chennai', 'a page of rows, and how many there are')
            say('2.0 KB of data' in cells(6)[0] and '<b>at the door</b>' in cells(5)[1] and page.locator('#dbTables td b').count() == 0, 'binary data is named, and text is only text')
            shot('page')
            page.click('#tbNext'); ready(); page.click('#tbNext'); ready()
            say('Rows 101 to 130 of 130' in text() and page.locator('#tbNext').is_disabled() and cells(1)[-1] == '130', 'the last page ends there')
            page.click('#dbTables [data-sort=total]'); ready(); page.click('#dbTables [data-sort=total]'); ready()
            say(cells(1)[0] == '130' and 'Rows 1 to 50' in text() and page.locator('th[aria-sort=descending]').count() == 1, 'sorting starts at the first page')
            page.select_option('#tbColumn', 'customer'); page.fill('#tbValue', 'CUSTOMER 12'); page.keyboard.press('Enter'); ready()
            say(cells(2) == [f'Customer {i}' for i in range(129, 119, -1)], 'searching finds what contains it')
            page.select_option('#tbColumn', 'city'); page.select_option('#tbHow', 'empty'); page.click('#tbFind [type=submit]'); ready()
            say(len(cells(1)) == 43 and not page.locator('#tbValue').is_visible(), 'and what is empty'); shot('search')
            page.select_option('#tbColumn', ''); ready(); say('of 130' in text(), 'all rows are back'); page.click('#dbTables [data-sort=total]'); ready()
            page.click('#dbTables tbody tr:nth-child(2) td:first-child'); page.wait_for_selector('.tb-one'); page.wait_for_function("document.querySelector('.tb-one').innerText.split('at the door').length > 40")
            say('Row 2' in text() and '…' not in text(), 'one row shows its whole values'); shot('row')
            page.click('#tbAll'); page.wait_for_selector('.tb-table'); say(page.evaluate("document.activeElement.dataset.row") == '1', 'back at the same row')
            say(all(set(b) <= {'database', 'table', 'offset', 'limit', 'sort', 'descending', 'column', 'find', 'value', 'whole'} for a, b in sent), 'only questions are sent')
            page.click('#dbTables [data-close]'); page.wait_for_function("!document.querySelector('#dbTables').innerHTML"); say(True, 'nothing stays in the page'); page.click('#dbPanel [data-close]')
            page.click('[data-look=store]'); ready(); say(page.input_value('#tbFile') in ('second.db', 'store.db'), 'a service with two files'); page.select_option('#tbFile', 'second.db'); page.wait_for_function("/settings/.test(document.querySelector('#tbTable')?.innerText)")
            say(sent[-1][1].get('file') == 'second.db', 'asks for the file that was chosen'); page.click('#dbTables [data-close]')
            state['old'] = True; page.click('[data-look=store]'); page.wait_for_selector('#dbTables [role=alert]'); say('too old' in text(), 'an older ATS says so')
            page.keyboard.press('Escape'); say(not page.locator('#dbTables').is_visible(), 'Escape closes it'); say(not errors, f'no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
