"""Docker tab, Images: how much space Docker takes and clearing what old builds left, in a real browser at PC and phone size.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_docker_space.py     (BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps pictures)

Docker's and ATS's answers come from the test; the page and its requests are real. Exit status: 0 all pass, 1 a check failed.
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
SHOTS, GB, results, sent, state, jobs = os.environ.get('SHOTS'), 1024 ** 3, [], [], {}, {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def fresh():
    state.clear(); jobs.clear(); sent.clear()
    state.update(known=True, space={'on': True, 'days': 7, 'limits': [1, 90], 'full': 85, 'available': True, 'services': 6, 'last': {'at': time.time() - 3600 * 9, 'bytes': int(3.1 * GB), 'images': 2, 'cache': 31, 'why': 'nightly'},
                                    'disk': {'total': 234 * GB, 'used': 166 * GB, 'percent': 71}, 'images': {'count': 23, 'bytes': int(18.2 * GB)},
                                    'cache': {'bytes': int(14.1 * GB), 'ats': int(9.6 * GB), 'other': int(4.5 * GB)}, 'clear': {'bytes': int(6.4 * GB), 'images': 3, 'cache': 40, 'cache_bytes': int(5 * GB)}})


def docker(route):
    path = route.request.url.split('/api/docker')[1].split('?')[0]
    if path == '/status': return route.fulfill(json={'available': True, 'server': '29.1', 'client': '29.1'})
    if path == '/images': return route.fulfill(json={'images': [{'id': 'aa11bb22cc33', 'repo': 'ats-shop', 'tag': 'latest', 'size': '412MB', 'created': '2 hours ago', 'in_use': True}]})
    return route.fulfill(json={'containers': [], 'stats': {}, 'volumes': [], 'networks': []})


def answer(route):
    r = route.request; path = r.url.split('/api/manage')[1].split('?')[0]; body = r.post_data_json if r.post_data else None
    ok = lambda data, status=200: route.fulfill(status=status, json={'ok': True, 'data': data})
    if r.method != 'GET': sent.append((r.method, path, body))
    if path == '/jobs': return ok({'jobs': []})
    if path.startswith('/jobs/'):
        jobs[path[6:]] = polls = jobs[path[6:]] + 1
        row = {'id': path[6:], 'op': 'docker.tidy', 'name': 'docker', 'status': 'running', 'lines': [], 'steps': [], 'next': 0, 'result': None}
        if polls > 1:
            freed = state['space']['clear']['bytes']
            state['space'].update(clear={'bytes': 0, 'images': 0, 'cache': 0, 'cache_bytes': 0}, last={'at': time.time(), 'bytes': freed, 'images': 3, 'cache': 40, 'why': 'asked for'})
            state['space']['cache']['ats'] = int(4.6 * GB); state['space']['disk'].update(used=160 * GB, percent=68)
            row.update(status='done', result={'ok': True, 'data': dict(copy.deepcopy(state['space']), cleared=state['space']['last'])})
        return ok(row)
    if path == '/docker/space' and not state['known']: return route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
    if path == '/docker/space/clear': jobs['j1'] = 0; return ok({'job_id': 'j1', 'op': 'docker.tidy', 'name': 'docker'}, 202)
    if path == '/docker/space':
        if r.method == 'PUT': state['space'].update(body)
        return ok(state['space'])
    return ok({})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            fresh()
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/manage/'), answer); page.route(re.compile(r'/api/docker/'), docker)
            say = lambda ok, label: check(ok, f'{width}px: {label}')
            text = lambda: page.locator('#dkSpace').inner_text()

            def shot(name):
                if SHOTS: page.wait_for_timeout(300); page.screenshot(path=f'{SHOTS}/space-{name}-{width}.png', full_page=True)
                say(page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1 && !/\\b(undefined|NaN|null)\\b/.test(document.getElementById('dkSpace').innerText)"), f'{name} fits the screen, nothing broken is shown')

            def images():
                page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
                page.evaluate("document.querySelector('.nav-link[data-tab=docker]').click()"); page.click('.dk-tab[data-dk=images]')
                page.wait_for_function("document.getElementById('dkc-images').textContent === '1'")

            images(); page.wait_for_selector('#dkSpace:not([hidden])')
            say('71% full' in text() and '18.2' in text() and '9.6' in text() and '4.5' in text() and '9h ago' in text(), 'it shows the disk, the images, both kinds of cache and the last time')
            say('Clear 6.4 GB' in text(), 'the button says how much can go')
            page.click('#dkSpace summary'); say('never touches volumes' in text(), 'it says what stays')
            shot('before')
            page.click('#dkClear'); page.wait_for_function("/Nothing to clear/.test(document.getElementById('dkClear').textContent)")
            say(sent[-1] == ('POST', '/docker/space/clear', {}) and page.locator('#dkClear').is_disabled(), 'clearing is asked for once, and then there is nothing left')
            say('when you asked' in text() and '68% full' in text(), 'the new numbers are shown')
            page.select_option('#dkDays', '30'); page.wait_for_timeout(300)
            say(sent[-1] == ('PUT', '/docker/space', {'days': 30}) and page.input_value('#dkDays') == '30', 'the days are saved')
            page.locator('.dk-space-auto .mg-switch').click(); page.wait_for_timeout(300)
            say(sent[-1] == ('PUT', '/docker/space', {'on': False}) and not page.locator('.dk-space-days').is_visible(), 'it can be turned off')
            shot('off')
            state['known'] = False; images(); page.wait_for_timeout(500)
            say(not page.locator('#dkSpace').is_visible() and 'ats-shop' in page.locator('#dkImages').inner_text(), 'with an older ATS the box is not there and the images are')
            say(not errors, f'no page errors {errors}')
            ctx.close()
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED')
sys.exit(0 if all(results) else 1)
