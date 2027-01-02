"""The Cloudflare DNS section of Settings -> Cloudflare, in a real browser. The Cloudflare endpoints are answered by the test (the
real Cloudflare API and any real ATS are never contacted); the page, its dialogs and its requests are real.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_cloudflare_dns.py     (BROWSER_EXECUTABLE may select Chromium)

Checks: the off state and the token dialog (masked, validated before anything is sent), what is sent (the token only in the PUT
body, with the anti-CSRF header, never stored in the page or browser storage), a rejected token, the Check DNS table, the sync
summary, removing the token, an older ATS without DNS support, and the layout at phone width. Exit status: 0 all pass, 1 a check failed.
"""
import json, os, re, sys, threading
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_pairing = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _pairing.start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
TOKEN = 'cfT0ken_' + 'x' * 32
TARGET = '11111111-2222-3333-4444-555555555555.cfargotunnel.com'
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

state = {'configured': False, 'unsupported': False, 'reject': False}
sent = []        # (method, path, body, X-Requested-With)

def answer(route):
    request = route.request; path = re.sub(r'^https?://[^/]+', '', request.url).split('?')[0]
    body = request.post_data_json if request.post_data else None
    sent.append((request.method, path, body, request.headers.get('x-requested-with')))
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    if path == '/api/manage/cloudflare' and request.method == 'GET':
        return ok({'service': 'cloudflared', 'active': True, 'config_path': '/etc/cloudflared/config.yml', 'missing': [], 'orphans': [],
                   'routes': [{'hostname': 'app.example.com', 'service': 'http://localhost:8001', 'owner': 'app', 'ok': True}], 'dns': {'configured': state['configured']}})
    if path == '/api/manage/cloudflare/dns' and request.method == 'GET':
        if state['unsupported']: return route.fulfill(status=400, json={'ok': False, 'error': 'Unsupported operation', 'code': 'unsupported'})
        return ok({'configured': state['configured'], 'target': TARGET if state['configured'] else None, 'target_error': None})
    if path == '/api/manage/cloudflare/dns' and request.method == 'PUT':
        if state['reject']: return route.fulfill(status=400, json={'ok': False, 'error': 'Cloudflare rejected the API token. It needs Zone > Zone > Read and Zone > DNS > Edit for the domain\'s zone.', 'code': 'validation'})
        state['configured'] = True; return ok({'configured': True, 'zones': ['example.com', 'example.org'], 'edit_checked': False})
    if path == '/api/manage/cloudflare/dns' and request.method == 'DELETE':
        state['configured'] = False; return ok({'configured': False})
    if path == '/api/manage/cloudflare/dns/check':
        return ok({'configured': True, 'domains': [{'name': 'app', 'domain': 'app.example.com', 'state': 'ok', 'detail': ''},
                                                   {'name': 'blog', 'domain': 'blog.example.com', 'state': 'missing', 'detail': 'No DNS record yet'},
                                                   {'name': 'shop', 'domain': 'shop.example.com', 'state': 'conflict', 'detail': 'Has a A record pointing at 192.0.2.1'},
                                                   {'name': 'away', 'domain': 'away.example.org', 'state': 'unmanaged', 'detail': 'No Cloudflare zone for this domain is visible to the token'}]})
    if path == '/api/manage/cloudflare/sync':
        return ok({'added': [], 'fixed': [], 'removed': [], 'dns': {'created': ['blog.example.com'], 'fixed': [], 'problems': [{'domain': 'shop.example.com', 'error': 'shop.example.com already has a A record pointing at 192.0.2.1. ATS will not overwrite it.'}]}})
    return route.continue_()

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.route(re.compile(r'/api/manage/cloudflare(/|$|\?)'), answer)
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')

        def open_panel():
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.evaluate("window.fetchManage(true)"); page.wait_for_timeout(600)
            page.evaluate("window.openSettings('cf')"); page.wait_for_selector('#mgs-cf .mg-cfdns', timeout=15000)

        def dns_text(): return page.locator('#mgs-cf .mg-cfdns').inner_text()

        # ── off ──
        open_panel()
        check('Off.' in dns_text() and page.locator('#mgs-cf [data-cf=dns-set]', has_text='Add API token').count() == 1, 'with no token the section says it is off and offers "Add API token"')
        check(page.locator('#mgs-cf [data-cf=dns-check]').count() == 0 and page.locator('#mgs-cf [data-cf=dns-clear]').count() == 0, 'and offers neither Check DNS nor Remove token')

        # ── the dialog ──
        page.locator('#mgs-cf [data-cf=dns-set]').click(); page.wait_for_selector('#mgConfirm[open]')
        field = page.locator('#mgConfirm input[data-field=token]')
        check('secret' in field.get_attribute('class') and field.evaluate("n => getComputedStyle(n).webkitTextSecurity") == 'disc', 'the token field is masked, and no browser fills a saved password into it')
        check('Zone' in page.locator('#mgConfirm').inner_text() and 'DNS' in page.locator('#mgConfirm').inner_text(), 'the dialog says which permissions the token needs')
        before = len(sent)
        field.fill('short'); page.locator('#mgConfirmGo').click()
        check(page.locator('#mgConfirmErr').is_visible() and 'does not look like' in page.locator('#mgConfirmErr').inner_text(), 'a token of the wrong shape is refused in the dialog')
        check(len(sent) == before, 'and nothing is sent')

        # ── a token Cloudflare rejects ──
        state['reject'] = True
        field.fill(TOKEN); page.locator('#mgConfirmGo').click(); page.wait_for_function("!document.querySelector('#mgConfirm[open]')")
        page.wait_for_function("document.querySelector('#mgs-cf')?.innerText.includes('rejected')", timeout=10000)
        check('Off.' in dns_text(), 'a rejected token leaves the section off')
        check('Cloudflare rejected the API token' in page.locator('#mgs-cf').inner_text(), 'and shows Cloudflare\'s reason')
        state['reject'] = False

        # ── a good token ──
        page.locator('#mgs-cf [data-cf=dns-set]').click(); page.wait_for_selector('#mgConfirm[open]')
        page.locator('#mgConfirm input[data-field=token]').fill('  ' + TOKEN + '  '); page.locator('#mgConfirmGo').click()
        page.wait_for_selector('#mgs-cf [data-cf=dns-check]', timeout=10000)
        puts = [s for s in sent if s[0] == 'PUT' and s[1] == '/api/manage/cloudflare/dns']
        check([s[2] for s in puts] == [{'token': TOKEN}, {'token': TOKEN}], 'the token is sent in the PUT body, trimmed')
        check(all(s[3] == 'ats-monitor' for s in puts), 'with the anti-CSRF header')
        check('automatic' in dns_text() and TARGET in dns_text(), 'once saved the section shows it is automatic and where records point')
        check('2 zones' in page.locator('#mgs-cf').inner_text(), 'and how many zones the token can see')
        storage = page.evaluate("JSON.stringify([localStorage, sessionStorage])")
        check(TOKEN not in page.content() and TOKEN not in storage and TOKEN not in page.locator('body').inner_text(), 'the token is nowhere in the page or in browser storage after saving')
        check(not any(TOKEN in (s[1] or '') for s in sent), 'and never in a URL')

        # ── Check DNS ──
        page.locator('#mgs-cf [data-cf=dns-check]').click(); page.wait_for_selector('#mgs-cf .mg-cfdns table', timeout=10000)
        rows = page.locator('#mgs-cf .mg-cfdns tbody tr'); texts = [rows.nth(i).inner_text() for i in range(rows.count())]
        check(len(texts) == 4 and 'ok' in texts[0] and 'missing' in texts[1] and 'conflict' in texts[2] and 'not managed' in texts[3], 'Check DNS lists every service with its state')
        check('A record pointing at 192.0.2.1' in texts[2], 'a conflict says what is in the way')
        check('2 of 4 need attention' in page.locator('#mgs-cf').inner_text() or '2 of 4' in page.locator('#mgs-cf').inner_text(), 'and how many need attention (not-managed does not count)')

        # ── sync ──
        page.locator('#mgs-cf [data-cf=sync]').click(); page.wait_for_selector('#mgConfirm[open]'); page.locator('#mgConfirmGo').click()
        page.wait_for_function("document.querySelector('#mgs-cf')?.innerText.includes('DNS created')", timeout=10000)
        note = page.locator('#mgs-cf').inner_text()
        check('DNS created 1 (blog.example.com)' in note and 'shop.example.com' in note and 'will not overwrite' in note, 'the sync summary reports created records and the record it would not overwrite')

        # ── remove ──
        page.locator('#mgs-cf [data-cf=dns-clear]').click(); page.wait_for_selector('#mgConfirm[open]')
        check('already exist stay in Cloudflare' in page.locator('#mgConfirm').inner_text(), 'removing the token warns that existing records stay')
        page.locator('#mgConfirmGo').click(); page.wait_for_function("document.querySelector('#mgs-cf .mg-cfdns')?.innerText.includes('Off.')", timeout=10000)
        check(any(s[0] == 'DELETE' and s[1] == '/api/manage/cloudflare/dns' and s[3] == 'ats-monitor' for s in sent) and 'Off.' in dns_text(), 'Remove token sends the request and the section is off again')

        # ── older ATS ──
        state['unsupported'] = True; open_panel()
        check('too old' in dns_text() and page.locator('#mgs-cf [data-cf=dns-set]').count() == 0, 'a server whose ATS predates DNS support says so instead of offering a button that cannot work')
        state['unsupported'] = False

        # ── phone width ──
        open_panel(); page.set_viewport_size({'width': 390, 'height': 800}); page.wait_for_timeout(300)
        page.locator('#mgs-cf [data-cf=dns-set]').scroll_into_view_if_needed()
        check(page.evaluate("(() => { const d = document.querySelector('#mgSettings'); return d.scrollWidth <= d.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth; })()"), 'at phone width nothing overflows horizontally')
        check(not errors, 'no uncaught JavaScript errors ' + str(errors[:1]))
        browser.close()
finally:
    _pairing.stop(); fixture.doCleanups()
print('\nALL CLOUDFLARE DNS UI CHECKS PASSED' if all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
