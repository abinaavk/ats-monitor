"""The GitHub repository picker in a real browser: the real Monitor and the real github_api run against tests/fake_github.py (real GitHub
is never contacted); only the host settings the deploy dialog needs and the final deploy request are answered by the test.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_github_picker.py     (BROWSER_EXECUTABLE may select Chromium)

Checks: first-time setup (what is being granted is stated plainly), the device-flow code screen and its automatic continuation, the
repository list with search and badges, filling the deploy form from a pick (URL, branch, name, branch suggestions), that a private pick
sends only "owner/name" (never a token) and that editing the URL by hand drops it, disconnecting, a revoked token, keyboard use, and the
layout at phone width. Exit status: 0 all pass, 1 a check failed.
"""
import json, os, re, sys, threading
from unittest.mock import patch as _patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests
import fake_github

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
_pairing = _patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json'); _pairing.start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host, github_api
gh = fake_github.FakeGitHub()
gh.repo('octo-user/web-shop', private=True, default_branch='trunk', description='The storefront', language='TypeScript')
gh.repo('octo-user/blog', description='Personal blog', language='Python')
gh.repo('octo-user/forked-lib', fork=True)
gh.repo('some-org/old-thing', archived=True, private=True)
gh.branches['octo-user/web-shop'] = ['trunk', 'develop', 'release/2.0']
_patches = [_patch.object(github_api, 'GITHUB', gh.url), _patch.object(github_api, 'GITHUB_API', gh.url)]
for p_ in _patches: p_.start()
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
TOKEN = fake_github.TOKEN
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

deploy_bodies = []
def host_stub(route):
    request = route.request; path = re.sub(r'^https?://[^/]+', '', request.url).split('?')[0]
    ok = lambda data: route.fulfill(status=200, json={'ok': True, 'data': data})
    if path == '/api/manage/settings':
        return ok({'defaults': {'runtime': 'python', 'branch': 'main', 'workers': 4, 'max_memory_mb': 512, 'cpu_quota': 50, 'container_port': 8000}, 'domains': ['example.com'], 'main_domain': 'example.com', 'limits': {}})
    if path == '/api/manage/dependencies':
        return ok({'dependencies': {'git': {'ok': True, 'version': '2.43'}, 'docker': {'ok': False}, 'docker_access': {'ok': False}}, 'docker': {'available': False, 'access': False}})
    if path == '/api/manage/services' and request.method == 'GET':
        return ok({'services': []})
    if path == '/api/manage/domains/check':
        return ok({'valid': True, 'taken_by': None, 'in_cloudflare': False})
    if path == '/api/manage/ports/suggest':
        return ok({'port': 8123})
    if path == '/api/manage/services' and request.method == 'POST':
        deploy_bodies.append(request.post_data_json)
        return route.fulfill(status=400, json={'ok': False, 'error': 'test stop: the deploy request was captured'})
    return route.continue_()

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: (errors.append(str(e)), print('PAGE ERROR', str(e)[:200], (getattr(e, 'stack', '') or '')[:600].replace(chr(10), ' | '), flush=True)))
        login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.route(re.compile(r'/api/manage/(settings|dependencies|services|domains/check|ports/suggest)(\?|$)'), host_stub)
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')

        def open_deploy():
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()")
            page.evaluate("window.fetchManage(true)"); page.wait_for_selector('#mgDeployBtn:not([disabled])', timeout=15000)
            page.locator('#mgDeployBtn').click(); page.wait_for_selector('#dd-gh', timeout=15000)

        def deploy_request():
            """Click through the real wizard to the final Deploy and return the request body that left the page."""
            before = len(deploy_bodies)
            page.locator('#dNext').click(); page.wait_for_selector('input[name=dd-rt]')                      # source -> runtime
            page.locator('#dNext').click(); page.wait_for_selector('#dd-sub')                                # runtime -> address
            page.locator('#dd-sub').fill('shop'); page.wait_for_function("document.querySelector('#dd-prev')?.textContent.length > 0", timeout=10000)
            page.locator('#dNext').click(); page.wait_for_selector('#dd-workers, [id^=dd-workers]')           # address -> resources
            page.locator('#dNext').click(); page.wait_for_function("document.querySelector('#mgDStep')?.innerText.includes('Auto-update')", timeout=10000)   # -> review
            review = page.locator('#mgDStep').inner_text()
            page.locator('#dNext').click()
            page.wait_for_function("document.querySelector('#dd-err') && !document.querySelector('#dd-err').hidden", timeout=10000)
            assert len(deploy_bodies) == before + 1, 'the deploy request was not sent'
            return deploy_bodies[-1], review

        def picker(): return page.locator('#ghPicker')

        # ── first-time setup ──
        open_deploy()
        check(page.locator('#dd-gh', has_text='Choose from GitHub').count() == 1, 'the deploy dialog offers "Choose from GitHub" next to the repository URL')
        page.locator('#dd-gh').click(); page.wait_for_selector('#ghPicker[open] #gh-client')
        text = picker().inner_text()
        check('Enable Device Flow' in text and 'Client ID' in text and 'github.com/settings/developers' in text, 'first use explains how to register the OAuth app')
        check('<code>repo</code>' in picker().inner_html() and 'allows changes to them' in text, 'and states plainly what the sign-in can do (read AND change repositories)')
        check('never shown in the browser' in text, 'and that it is never shown in the browser')
        page.locator('#gh-client').fill('bad id!'); page.locator('#gh-save').click()
        page.wait_for_selector('#ghPicker .gh-note:not([hidden])')
        check('does not look like' in picker().locator('.gh-note').inner_text(), 'a malformed client ID is refused with a reason')

        # ── device flow ──
        page.locator('#gh-client').fill(fake_github.CLIENT_ID); page.locator('#gh-save').click()
        page.wait_for_selector('#ghPicker .gh-code')
        check(picker().locator('.gh-code').inner_text() == 'WXYZ-1234', 'the one-time code is shown')
        check(picker().locator('a[href="https://github.com/login/device"]').count() == 1, 'with a link to github.com/login/device')
        check(not any(TOKEN in (c[1] or '') for c in gh.requests), 'nothing sensitive was sent to GitHub while waiting')
        gh.poll_script[:] = ['pending', 'token']
        page.wait_for_selector('#ghPicker .gh-list', timeout=40000)
        check('@octo-user' in picker().inner_text(), 'once approved the page continues by itself and shows who you are')
        names = picker().locator('.gh-name').all_inner_texts()
        check(names == ['octo-user/web-shop', 'octo-user/blog', 'octo-user/forked-lib', 'some-org/old-thing'], 'every repository is listed')
        check(picker().locator('.gh-repo', has_text='octo-user/web-shop').locator('.mg-flag', has_text='private').count() == 1, 'private repositories carry a badge')
        check(picker().locator('.gh-repo', has_text='forked-lib').locator('.mg-flag', has_text='fork').count() == 1 and picker().locator('.gh-repo', has_text='old-thing').locator('.mg-flag', has_text='archived').count() == 1, 'forks and archived repositories are marked')

        # ── search ──
        picker().locator('#gh-search').fill('SHOP'); page.wait_for_function("document.querySelectorAll('#ghPicker .gh-repo').length === 1", timeout=10000)
        check(picker().locator('.gh-name').inner_text() == 'octo-user/web-shop', 'search narrows the list (case-insensitive)')
        picker().locator('#gh-search').fill('zzzz-nothing'); page.wait_for_selector('#ghPicker .gh-list', state='detached', timeout=10000)
        check('No repository matches' in picker().inner_text(), 'an empty search says so')
        picker().locator('#gh-search').fill('shop'); page.wait_for_selector('#ghPicker .gh-repo')

        # ── pick a private repository ──
        picker().locator('.gh-repo').click(); page.wait_for_function("!document.querySelector('#ghPicker[open]')", timeout=10000)
        check(page.locator('#dd-repo').input_value() == 'https://github.com/octo-user/web-shop.git', 'picking fills the repository URL (plain, no token)')
        check(page.locator('#dd-branch').input_value() == 'trunk', "and the repository's default branch")
        check(page.locator('#dd-name').input_value() == 'web-shop', 'and a service name, because it was empty')
        check(page.locator('#dd-branch-list option').evaluate_all('(o) => o.map(x => x.value)') == ['trunk', 'develop', 'release/2.0'], 'and offers the other branches as suggestions')
        check('Private repository' in page.locator('#dd-gh-note').inner_text() and 'gh auth login' in page.locator('#dd-gh-note').inner_text(), 'the form says this private repository is cloned through gh, with the login command')
        check(TOKEN not in page.content() + page.evaluate("JSON.stringify([localStorage, sessionStorage])"), 'the token is nowhere in the page or in browser storage')
        sent, review = deploy_request()
        check(sent.get('github_repo') == 'octo-user/web-shop' and sent['repo_url'] == 'https://github.com/octo-user/web-shop.git', 'the deploy request carries only "owner/name", with the plain URL')
        check(TOKEN not in json.dumps(sent) and 'github.com/octo-user/web-shop' in review and 'cloned through gh on the server' in review, 'it contains no token, and the review step says gh on the server clones it')
        check(any(c[1].startswith('/repos/octo-user/web-shop/branches') and c[2] == 'Bearer ' + TOKEN for c in gh.requests), 'the branch suggestions came from the Monitor (which holds the token), not from the browser')

        # ── editing the URL by hand drops the link ──
        open_deploy(); page.locator('#dd-gh').click(); page.wait_for_selector('#ghPicker[open] .gh-repo'); picker().locator('.gh-repo', has_text='web-shop').click()
        page.wait_for_function("!document.querySelector('#ghPicker[open]')")
        page.locator('#dd-repo').fill('https://github.com/octo-user/web-shop-2.git')
        check('Private repository' not in page.locator('#dd-gh-note').inner_text(), 'typing a different URL removes the private-repository note')
        sent, _ = deploy_request()
        check('github_repo' not in sent and sent['repo_url'] == 'https://github.com/octo-user/web-shop-2.git', 'and the request no longer carries the link (a token is only attached to exactly what was picked)')

        # ── a public pick needs no token ──
        open_deploy(); page.locator('#dd-name').fill('my-own-name')
        page.locator('#dd-gh').click(); page.wait_for_selector('#ghPicker[open] .gh-repo'); picker().locator('.gh-repo', has_text='octo-user/blog').click()
        page.wait_for_function("!document.querySelector('#ghPicker[open]')")
        check(page.locator('#dd-name').input_value() == 'my-own-name', 'a service name you already typed is not overwritten')
        sent, _ = deploy_request()
        check('github_repo' not in sent and sent['repo_url'] == 'https://github.com/octo-user/blog.git', 'a public repository is sent as a plain URL, with no link to the account')

        # ── keyboard ──
        open_deploy(); page.locator('#dd-gh').focus(); page.keyboard.press('Enter'); page.wait_for_selector('#ghPicker[open] #gh-search')
        check(page.evaluate("document.activeElement.id") == 'gh-search', 'the picker opens with the search box focused')
        page.keyboard.press('Escape'); page.wait_for_function("!document.querySelector('#ghPicker[open]')")
        check(page.locator('#mgDeploy').evaluate("d => d.open"), 'Escape closes only the picker; the deploy dialog stays open')

        # ── phone width ──
        page.set_viewport_size({'width': 390, 'height': 800}); page.locator('#dd-gh').click(); page.wait_for_selector('#ghPicker[open] .gh-repo')
        check(page.evaluate("(() => { const d = document.querySelector('#ghPicker'); return d.scrollWidth <= d.clientWidth + 1; })()"), 'at phone width the list does not overflow horizontally')
        check(picker().locator('.gh-repo').first.bounding_box()['height'] >= 44, 'and each repository is a comfortable touch target')
        page.keyboard.press('Escape'); page.set_viewport_size({'width': 1440, 'height': 1000})

        # ── disconnect ──
        page.locator('#dd-gh').click(); page.wait_for_selector('#ghPicker[open] #gh-disconnect'); picker().locator('#gh-disconnect').click(); page.wait_for_selector('#mgConfirm[open]')
        check('revoke' in page.locator('#mgConfirm').inner_text().lower(), 'disconnecting explains how to revoke the app on GitHub too')
        page.locator('#mgConfirmGo').click(); page.wait_for_selector('#ghPicker #gh-client')
        status = page.evaluate("fetch('/api/github/status').then(r => r.json())")
        check(status['data']['connected'] is False and status['data']['client_id'] == fake_github.CLIENT_ID, 'disconnect forgets the sign-in but keeps the client ID')
        check(TOKEN not in json.dumps(status), 'and the status never contains a token')

        # ── a revoked token ──
        gh.poll_script[:] = ['token']; page.locator('#gh-save').click(); page.wait_for_selector('#ghPicker .gh-code'); page.wait_for_selector('#ghPicker .gh-list', timeout=40000)
        gh.revoked = True
        picker().locator('.gh-repo').first.click(); page.wait_for_selector('#ghPicker #gh-client', timeout=10000)
        check('Connect again' in picker().inner_text(), 'a token GitHub no longer accepts sends you back to connect again, with the reason')
        gh.revoked = False
        check(not errors, 'no uncaught JavaScript errors ' + str(errors[:1]))
        browser.close()
finally:
    for p_ in _patches: p_.stop()
    gh.close(); _pairing.stop(); fixture.doCleanups()
print('\nALL GITHUB PICKER CHECKS PASSED' if all(results) else f'\n{results.count(False)} CHECK(S) FAILED')
sys.exit(0 if all(results) else 1)
