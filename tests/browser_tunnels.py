"""Tunnels, Cloudflare accounts, the app entry point and the backup choice, in a real browser at PC and phone size.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_tunnels.py
(BROWSER_EXECUTABLE may select Chromium; SHOTS=<folder> keeps a picture of every screen)

ATS's answers come from the test (no server and no Cloudflare account is contacted); the page, its dialogs and its requests are real.
Exit status: 0 all pass, 1 a check failed.
"""
import os, re, sys, threading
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
TOKEN, ACCOUNT = 'cfT0ken_' + 'x' * 32, 'a' * 32
SHOTS = os.environ.get('SHOTS')
results, sent, state = [], [], {}


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def tunnel(ident, name, account=None, default=False, active=True, services=()):
    return {'id': ident, 'name': name, 'default': default, 'active': active, 'service': 'cloudflared-' + name, 'created_by_ats': account is not None,
            'account': account, 'account_missing': False, 'services': list(services), 'routes': [{'hostname': s + '.example.com'} for s in services],
            'cloud': {'status': 'healthy', 'locations': ['maa01', 'bom02']} if account and active else {'status': 'down', 'locations': []}}


def tunnels():
    home, club = {'id': 'home', 'label': 'Home'}, {'id': 'club', 'label': 'Robotics club'}
    return {'cloudflared': state['cloudflared'], 'setup_needed': state['setup'], 'default': None if state['setup'] else 't1',
            'tunnels': [] if state['setup'] else [tunnel('t1', 'main-server', home, True, True, ('demo', 'notes')), tunnel('t2', 'club-tunnel', club, False, False), tunnel('t3', 'old-tunnel')],
            'accounts': [dict(home, account_name='Personal', token_hint='…ab12', zones=[], tunnels=0)] if state.get('kept') else [] if state['setup'] else [dict(home, account_name='Personal', token_hint='…ab12', zones=['example.com'], tunnels=1),
                                                    dict(club, account_name='Robotics Foundation Chennai', token_hint='…cd34', zones=['example.org', 'example.net'], tunnels=1)]}


SERVICE = {'name': 'demo', 'status': 'active', 'healthy': True, 'runtime': 'python', 'domain': 'demo.example.com', 'port': 8001, 'branch': 'main', 'workers': 2,
           'max_memory_mb': 512, 'cpu_quota': 50, 'env': {}, 'auto_update': True, 'path': '/srv/api/demo', 'repo_url': 'https://github.com/owner/demo.git',
           'tunnel': {'id': 't1', 'name': 'main-server'}, 'entrypoint': None, 'git': {'branch': 'main', 'commit': 'abc1234', 'subject': 'First'}}


def answer(route):
    request = route.request; path = re.sub(r'^https?://[^/]+/api/manage', '', request.url).split('?')[0]; body = request.post_data_json if request.post_data else None
    sent.append((request.method, path, body, request.headers.get('x-ats-target')))
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    if path == '/tunnels' and request.method == 'GET': return ok(tunnels())
    if path == '/cloudflare/accounts/check':
        if state['hidden_account'] and not body.get('account_id'): return route.fulfill(status=400, json={'ok': False, 'code': 'denied', 'error': 'The token works but does not show its account'})
        return ok({'accounts': [{'id': ACCOUNT, 'name': ''}]})
    if path == '/cloudflare/accounts': return ok({'id': 'new', 'label': 'New', 'warnings': []})
    if path == '/tunnels': return route.fulfill(status=202, json={'ok': True, 'data': {'job_id': 'j1', 'op': 'tunnels.create', 'name': body['name']}})
    if path == '/tunnels/t3/account': return ok(dict(tunnel('t3', 'old-tunnel', {'id': 'club', 'label': 'Robotics club'}), warnings=['No domain is visible.']))
    if path == '/dependencies':
        return ok({'dependencies': {'git': {'ok': True}, 'node': {'ok': False, 'installable': True}, 'rclone': {'ok': True}, 'docker_access': {'ok': False},
                                    'docker': {'ok': False, 'installable': True}, 'cloudflared': {'ok': state['cloudflared'], 'installable': True, 'hint': 'Install cloudflared'}},
                   'docker': {'available': False, 'access': False}})
    if path == '/dependencies/install': return route.fulfill(status=202, json={'ok': True, 'data': {'job_id': 'j1', 'op': 'system.install', 'name': body['name']}})
    if path == '/services' and request.method == 'GET': return ok({'services': [SERVICE]})
    if path == '/services': return route.fulfill(status=202, json={'ok': True, 'data': {'job_id': 'j1', 'op': 'services.deploy', 'name': body['name']}})
    if path == '/jobs/j1': return ok({'id': 'j1', 'status': 'running', 'lines': [], 'steps': [], 'next': 0, 'op': 'system.install', 'name': 'cloudflared'})
    if path == '/jobs': return ok({'jobs': []})
    if path == '/services/demo' and request.method == 'PATCH': return ok(dict(SERVICE, entrypoint=body.get('entrypoint'), restarted=True, warnings=['The old DNS record was left in place.']))
    if path == '/services/demo': return ok(SERVICE)
    if path == '/services/demo/operations' and request.method == 'PUT': return ok({})
    if path == '/services/demo/operations': return ok({'config': {'nightly': True}, 'schedule': {'legacy_midnight': True}, 'deployments': [], 'alerts': [], 'samples': []})
    if path == '/repo/inspect': return ok({'runtime': 'python', 'ports': [], 'databases': [], 'entrypoint': 'server.main:create_app()', 'entrypoint_source': 'server/main.py'})
    if path == '/settings': return ok({'defaults': {'runtime': 'python', 'branch': 'main'}, 'domains': ['example.com'], 'main_domain': 'example.com', 'storage_root': '/srv', 'service_user': 'svc'})
    if path == '/domains/check': return ok({'valid': True, 'available': True})
    if path == '/ports/suggest': return ok({'port': 8002})
    if path == '/cloudflare' : return ok({'service': 'cloudflared', 'active': True, 'config_path': '/etc/cloudflared/config.yml', 'missing': [], 'orphans': [],
                                          'routes': [{'hostname': 'demo.example.com', 'service': 'http://localhost:8001', 'owner': 'demo', 'ok': True}]})
    if path == '/cloudflare/dns': return ok({'configured': False})
    return ok({})


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height in ((1440, 900), (390, 844)):
            state.update(cloudflared=True, setup=False, hidden_account=False); sent.clear()
            ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=width < 500, has_touch=width < 500)
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.route(re.compile(r'/api/manage/'), answer)

            def shot(name):
                if SHOTS: page.wait_for_timeout(250); page.screenshot(path=f'{SHOTS}/{name}-{width}.png')
                sideways = page.evaluate("""() => { const d = [...document.querySelectorAll('dialog[open]')].pop(), W = innerWidth;
                    return document.documentElement.scrollWidth > W + 1 || (d && d.scrollWidth > d.clientWidth + 1) || /\\b(undefined|NaN)\\b/.test((d || document.body).innerText); }""")
                check(not sideways, f'{width}px {name}: fits the screen, nothing broken is shown')

            def last(method, path):
                return next((x for x in reversed(sent) if x[0] == method and x[1] == path), None)

            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_function('window.mgReady()')
            page.wait_for_timeout(500); shot('services')

            page.evaluate("openSettings('cf')"); page.wait_for_selector('[data-tn=new]'); shot('tunnels')
            page.evaluate("document.querySelector('[data-ac=add]').scrollIntoView()"); shot('tunnels-accounts')

            # A tunnel from before accounts existed gets its account; the one ATS created keeps its own.
            check(page.locator('[data-tn=account]').count() == 1, f'{width}px: only a tunnel ATS did not create offers Set account')
            page.click('[data-tn=account]'); page.wait_for_selector('[data-field=n]'); shot('tunnel-account')
            page.fill('[data-field=n]', '2'); page.click('#mgConfirmGo'); page.wait_for_timeout(500)
            check(last('POST', '/tunnels/t3/account')[2] == {'account': 'club'}, f'{width}px: the chosen account is sent')
            check('now uses the account Robotics club' in page.locator('#mgs-cf').inner_text(), f'{width}px: the result is shown')

            # An account on this server and on another one, with a token that does not name its account.
            state['hidden_account'] = True
            page.click('[data-ac=add]'); page.wait_for_selector('#mgConfirm[open]'); shot('add-account')
            here = page.evaluate('atsTarget.id'); boxes = page.locator('#mgConfirm [data-check]')
            check(boxes.count() == 1, f'{width}px: the other server is offered for the new account')
            page.fill('[data-field=token]', TOKEN); page.fill('[data-field=label]', 'Club')
            if boxes.count(): boxes.first.check()
            page.click('#mgConfirmGo'); page.wait_for_selector('[data-field=id]'); shot('account-id')
            page.fill('[data-field=id]', 'nope'); page.click('#mgConfirmGo')
            check(page.locator('#mgConfirmErr').is_visible(), f'{width}px: a wrong account ID is refused in the dialog')
            page.fill('[data-field=id]', ACCOUNT); page.click('#mgConfirmGo'); page.wait_for_timeout(700)
            added = [x for x in sent if x[:2] == ('POST', '/cloudflare/accounts')]
            check(len(added) == 2 and added[0][3] == here and added[1][3] not in (None, here) and all(x[2]['account_id'] == ACCOUNT and x[2]['token'] == TOKEN for x in added),
                  f'{width}px: the account is added on this server and on the ticked one')
            check('on 1 other server' in page.locator('#mgs-cf').inner_text(), f'{width}px: the result says where it was added')

            # A new server: no tunnel, no cloudflared. The button installs it.
            page.evaluate("document.querySelector('#mgSettings').close()"); state.update(setup=True, cloudflared=False)
            page.evaluate("mgLoadDeps()"); page.wait_for_timeout(300); page.evaluate("openSettings('cf')"); page.wait_for_selector('#mgTunSetup'); shot('first-tunnel')
            page.click('#mgs-cf [data-dep=cloudflared]'); page.wait_for_selector('#mgConfirm[open]'); shot('install-cloudflared')
            check('own signed package repository' in page.locator('#mgConfirm').inner_text(), f'{width}px: the install says where cloudflared comes from')
            page.click('#mgConfirmGo'); page.wait_for_timeout(400)
            check(last('POST', '/dependencies/install') and last('POST', '/dependencies/install')[2] == {'name': 'cloudflared'}, f'{width}px: cloudflared is installed from the Monitor')
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())"); state.update(cloudflared=True, kept=True)
            page.evaluate("openSettings('cf')"); page.wait_for_selector('#mgs-cf [data-ac=add]'); shot('first-tunnel-again')
            page.click('#mgs-cf [data-tn=setup]'); page.wait_for_selector('[data-field=name]')
            check(page.locator('[data-field=token]').count() == 0, f'{width}px: an account that is already there is used, without its token again')
            page.fill('[data-field=name]', 'home'); page.click('#mgConfirmGo'); page.wait_for_timeout(400)
            check(last('POST', '/tunnels')[2] == {'name': 'home', 'account': 'home', 'default': False}, f'{width}px: the first tunnel is made in that account')
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())"); state.update(setup=False, kept=False)

            # Deploy: the entry point found in the code is filled in and sent.
            page.click('#mgDeployBtn'); page.wait_for_selector('#dd-name'); page.fill('#dd-name', 'shop'); page.fill('#dd-repo', 'https://github.com/owner/shop.git'); shot('deploy-source')
            page.click('#dNext'); page.wait_for_function("document.querySelector('#dd-entry')?.value === 'server.main:create_app()'"); shot('deploy-runtime')
            page.fill('#dd-entry', 'not an entry'); page.click('#dNext')
            check(page.locator('#dd-entry').is_visible() and page.locator('#dd-entry.invalid').count() == 1, f'{width}px: a wrong entry point is refused')
            page.fill('#dd-entry', 'wsgi:application'); page.click('#dNext'); page.wait_for_selector('#dd-tunnel')
            page.locator('#dd-sub, #dd-manual').first.fill('shop'); page.select_option('#dd-tunnel', 't2'); page.wait_for_timeout(700); shot('deploy-address')
            page.click('#dNext'); page.wait_for_selector('#dd-auto'); page.click('#dNext'); page.wait_for_selector('#dd-err', state='attached'); shot('deploy-review')
            page.click('#dNext'); page.wait_for_timeout(500); deployed = last('POST', '/services')
            check(deployed and deployed[2].get('entrypoint') == 'wsgi:application' and deployed[2].get('tunnel') == 't2', f'{width}px: the deploy sends the entry point and the chosen tunnel')
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")

            # Configuration and backups of a service.
            page.evaluate("openPanel('demo', 'config')"); page.wait_for_selector('#cf-entry'); page.wait_for_timeout(300); shot('config')
            page.fill('#cf-entry', 'main:app'); page.click('#cf-save'); page.wait_for_selector('#mgConfirm[open]'); shot('config-review'); page.click('#mgConfirmGo'); page.wait_for_timeout(400)
            check(last('PATCH', '/services/demo')[2] == {'entrypoint': 'main:app'}, f'{width}px: only the entry point is saved')
            check('old DNS record' in page.locator('#mgToast').inner_text(), f'{width}px: a warning from ATS is shown after saving')
            page.evaluate("openPanel('demo', 'operations')"); page.wait_for_selector('#mgOperationsForm [name=nightly]'); page.locator('[name=nightly]').scroll_into_view_if_needed(); shot('backups')
            page.check('[name=health_enabled]'); page.click('#mgOperationsForm [type=submit]'); page.wait_for_timeout(400); saved = last('PUT', '/services/demo/operations')
            check(saved and saved[2]['nightly'] is True and 'backup_enabled' not in saved[2], f'{width}px: turning on a health check leaves the nightly backup on')
            page.wait_for_selector('#mgOperationsForm [name=nightly]'); page.check('[name=backup_enabled]')
            check(not page.is_checked('[name=nightly]'), f'{width}px: an own schedule takes the place of the nightly backup')
            check(not errors, f'{width}px: no page errors {errors}'); ctx.close()
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if all(results) else f'{results.count(False)} FAILED'); sys.exit(0 if all(results) else 1)
