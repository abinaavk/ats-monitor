"""Backups in a real browser at PC and phone size: test restores per server, uploads and the way back to a server, recovery keys, and the
Test button of one service.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_backups.py
(BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps a picture of every screen)

ATS's answers and the storage come from the test; the page, its dialogs and its requests are real.
Exit status: 0 all pass, 1 a check failed.
"""
import os, re, sys, threading, time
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
SHOTS, NOW, KEY = os.environ.get('SHOTS'), time.time(), 'Kq7' * 14
results, sent, state = [], [], {}
OLD, NEW = '20261210_023000', '20261231_023000'


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def tested(result, message, ago=3600 * 5, where='local'):
    return {'state': result, 'message': message, 'at': NOW - ago, 'location': where}


def thing(name, local, gdrive=None, kind='service', newest=True):
    return {'kind': kind, 'name': name, 'newest': {'id': 7, 'filename': f'{name}_{NEW}.zip', 'at': NOW - 3600 * 9} if newest else None, 'local': local, 'gdrive': gdrive}


TESTS = [thing('blog', tested('passed', '14 files and 2 databases with 1,204 rows came back')), thing('forum', tested('failed', 'data/forum.db does not open: database disk image is malformed')),
         thing('gallery', tested('passed', '9 files came back'), tested('incomplete', 'photos/new.jpg was there when the backup was made and is not in it', where='gdrive')),
         thing('status', None, newest=False), thing('notes', tested('passed', '3 tables with 120 rows came back'), kind='database')]


def fresh(ids):
    sent.clear(); state.clear()
    state.update(ids=ids, polls=0, returns=[], settings={'remote': 'drive', 'folder': 'ATS-Backups', 'hour': 2, 'server': {'enabled': False, 'retention': 7}, 'monitor': {'enabled': True, 'retention': 30}},
                 keys={'id': 'aa11', 'older': [], 'saved': {}}, checks=[{'folder': 'home/blog', 'at': NOW - 86400, 'state': 'passed', 'message': 'ok'}])


def central(route):
    request = route.request; path = request.url.split('/api/central-backups')[1].split('?')[0]; method = request.method
    body = request.post_data_json if request.post_data else None
    if method != 'GET': sent.append((method, path, body))
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    if path == '/uploads':
        up = lambda folder, name, stamp, enc, kind='service': {'path': f'{folder}/{name}_{stamp}.zip' + ('.enc' if enc else ''), 'server': folder.split('/')[0], 'name': name, 'kind': kind, 'made': stamp, 'size': 48_200_000, 'encrypted': enc}
        return ok({'uploads': [up('home/blog', 'blog', NEW, True), up('home/blog', 'blog', OLD, False), up('old-server/shop', 'shop', OLD, False)]})
    if path == '/uploads/return':
        state['returns'] = [{'path': body['path'], 'name': 'blog', 'made': NEW, 'state': 'running', 'message': 'Sending it: 24 of 48 MB'}]; return ok({'id': 1})
    if path == '/keys': return ok({'keys': [{'of': 'monitor', 'who': 'The Monitor', 'key': KEY, 'id': 'aa11'}, {'of': state['ids'][0], 'who': 'Home server', 'key': 'Zz9' * 14, 'id': 'bb22'}, {'of': state['ids'][1], 'who': 'Second server', 'error': 'it is offline'}]})
    if path == '/keys/saved': state['keys']['saved'] = body['keys']; return ok(state['keys'])
    if path == '/keys/add': return ok({'used_for': 'older'})
    if state['returns'] and state['returns'][0]['state'] == 'running':
        state['polls'] += 1
        if state['polls'] > 2: state['returns'][0].update(state='done', message='It is on Home server now. Open blog, Backups, and press Restore.')
    return ok({'settings': state['settings'], 'servers': [{'id': i, 'name': n} for i, n in zip(state['ids'], ('home', 'Second server'))], 'plans': [], 'rclone_config': '', 'rclone_setup': '', 'runs': [], 'keys': state['keys'], 'checks': state['checks'], 'returns': state['returns']})


def manage(route):
    request = route.request; path = re.sub(r'^https?://[^/]+/api/manage', '', request.url).split('?')[0]; target = request.headers.get('x-ats-target')
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    if request.method == 'PUT' and path == '/backups/tests': sent.append(('PUT', path, request.post_data_json, target)); return ok(request.post_data_json)
    if path == '/backups/tests':
        if target == state['ids'][1]: return route.fulfill(status=404, json={'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
        name = re.search('name=([a-z]+)', request.url)
        return ok({'settings': {'every': 'day'}, 'key': 'bb22', 'tests': [t for t in TESTS if not name or t['name'] == name[1]]})
    return ok({}) if request.method != 'GET' else route.continue_()


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500, accept_downloads=True)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            ids = [s['id'] for s in ctx.request.get(origin + '/api/servers').json()['servers']]; ids = (ids + ['f' * 32])[:2]; fresh(ids)
            page.route(re.compile(r'/api/central-backups'), central); page.route(re.compile(r'/api/manage/'), manage)
            text = lambda sel: page.locator(sel).inner_text()

            def shot(name, sel):
                page.locator(sel).scroll_into_view_if_needed(); page.wait_for_timeout(250)
                if SHOTS: page.locator(sel).screenshot(path=f'{SHOTS}/{name}-{width}.png')
                wrong = page.evaluate("""s => { const d = document.querySelector(s), right = innerWidth + 1; return document.documentElement.scrollWidth > right
                    || [...d.querySelectorAll('*')].some(n => n.offsetParent && n.getBoundingClientRect().right > right) || /\\b(undefined|NaN|null|Invalid)\\b/.test(d.innerText); }""", sel)
                check(not wrong, f'{width}px {name}: fits the screen, nothing broken is shown')
                small = page.evaluate("s => [...document.querySelectorAll(s + ' button, ' + s + ' select, ' + s + ' summary, ' + s + ' a')].filter(n => n.offsetParent && n.getBoundingClientRect().height < 40).map(n => n.textContent.slice(0, 20))", sel)
                check(width > 500 or not small, f'{width}px {name}: everything to press is big enough {small}')

            page.goto(origin + '/#settings/backups'); page.wait_for_selector('#bvTests .bv-list'); page.wait_for_selector('#bvWhat')
            tests = text('#bvTests'); shot('1-tests', '#bvTestsCard')
            check('2 of 5 came back' in tests, f'{width}px: says how many came back')
            check(tests.index('forum') < tests.index('status') and 'does not open' in tests and 'photos/new.jpg' in tests, f'{width}px: what failed comes first, with the reason')
            check('Update ATS on this server' in tests, f'{width}px: an older ATS is named, not an error')
            page.select_option('#bvTests select', 'week'); page.wait_for_function("document.querySelector('#stMessage').textContent.startsWith('Saved for')")
            check(sent[-1] == ('PUT', '/backups/tests', {'every': 'week'}, ids[0]), f'{width}px: how often is sent to that server')

            check('the Monitor' in text('#bvKeysNote') and 'home' in text('#bvKeysNote'), f'{width}px: keys that are kept nowhere else are named')
            page.click('#bvKeys > button'); page.wait_for_selector('#bvKeysBox pre'); shot('2-keys', '#bvKeysCard')
            check(KEY in text('#bvKeysBox') and 'Second server: no key yet' in text('#bvKeysBox'), f'{width}px: the keys are shown, and the server that did not answer')
            with page.expect_download() as got: page.click('#bvKeysBox button:has-text("Save as a file")')
            check(KEY in open(got.value.path()).read() and got.value.suggested_filename == 'ats-recovery-keys.txt', f'{width}px: the keys are saved as a file')
            page.evaluate("window.ATSApp = { saveFile: (name, type, text) => { window.savedByApp = [name, text]; } }"); page.click('#bvKeysBox button:has-text("Save as a file")')
            by_app = page.evaluate('() => { const saved = window.savedByApp; delete window.ATSApp; return saved; }')
            check(by_app[0] == 'ats-recovery-keys.txt' and KEY in by_app[1], f'{width}px: inside the Android app the app saves the file')
            page.click('#bvKeysBox .srv-primary'); page.wait_for_function("!document.querySelector('#bvKeysBox pre')")
            check(sent[-1] == ('POST', '/keys/saved', {'keys': {'monitor': 'aa11', ids[0]: 'bb22'}}) and KEY not in page.content() and 'You said that you keep' in text('#bvKeysNote'), f'{width}px: kept is remembered, and the keys leave the page')
            page.click('#bvKeys summary'); page.fill('#bvKeyInput', 'Old' * 14); page.select_option('#bvKeyPlace', ids[0]); shot('3-older-key', '#bvKeysCard'); page.click('#bvKeys form button')
            page.wait_for_function("document.querySelector('#stMessage').textContent.startsWith('Added')")
            check(sent[-1] == ('POST', '/keys/add', {'key': 'Old' * 14, 'server_id': ids[0]}) and page.input_value('#bvKeyInput') == '', f'{width}px: a key from before is added and leaves the field')

            page.wait_for_selector('#bvUploads .bv-row'); shot('4-uploads', '#bvUploadsCard'); uploads = text('#bvUploads')
            check('Not encrypted' in uploads and 'fetched back and checked' in uploads and '48 MB' in uploads, f'{width}px: an older upload says it is not encrypted')
            check(page.input_value('#bvUploads .bv-give select') == ids[0], f'{width}px: the server it came from is chosen')
            page.locator('#bvUploads .bv-give button').first.click(); page.wait_for_selector('.bv-return.running')
            check(sent[-1] == ('POST', '/uploads/return', {'path': f'home/blog/blog_{NEW}.zip.enc', 'server_id': ids[0]}), f'{width}px: the way back is sent')
            shot('5-on-its-way', '#bvUploadsCard'); page.wait_for_selector('.bv-return.done', timeout=12000)
            check('press Restore' in text('#bvReturns'), f'{width}px: says when it arrived and what to do')
            page.select_option('#bvWhat', 'old-server/shop'); check('shop' in text('#bvUploads') and page.locator('#bvUploads .bv-row').count() == 1, f'{width}px: a server that is gone still has its uploads')
            state['settings']['remote'] = None; page.evaluate('atsBackupVault.load()'); page.wait_for_function("document.querySelector('#bvUploads').innerText.includes('no storage set')")
            check('the Monitor' not in text('#bvKeysNote'), f'{width}px: with no storage set there is no key of the Monitor to keep')
            check(not errors, f'{width}px: no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
