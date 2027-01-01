"""Pull & restart can reinstall dependencies, its label is plain text, and this server's own Fleet row offers Update.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_update_buttons.py [screenshot-dir]   (BROWSER_EXECUTABLE may select Chromium)
"""
import json, os, re, sys, threading
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_status.failed_units', return_value=[]).start()
import ats_update
patch.object(ats_update, 'local_state', return_value={'unit': 'ats.service', 'stale': True}).start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def context(browser, target):
    ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block')
    for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'):
        ctx.route(pattern, lambda r: r.abort())
    ctx.add_init_script(f"localStorage.setItem('ats.activeServer', '{target}')")
    login = ctx.request.get(origin + '/login'); csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
    assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
    return ctx


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)

        # 1. A service's Pull & restart: plain "&" on the button, and the tick box asks for reinstall_deps.
        ctx = context(browser, fixture.node['id'])
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        sent = []
        def action(route):
            sent.append(json.loads(route.request.post_data or '{}'))
            route.fulfill(json={'ok': True, 'data': {'job_id': 'job1', 'op': 'services.action', 'name': 'global-service'}})
        page.route('**/api/manage/services/global-service/action', action)
        page.route('**/api/manage/jobs/job1**', lambda r: r.fulfill(json={'ok': True, 'data': {'id': 'job1', 'op': 'services.action', 'name': 'global-service', 'status': 'success',
            'lines': [], 'next': 0, 'steps': [], 'result': {'ok': True}, 'started': None, 'finished': None}}))
        page.goto(origin); page.wait_for_timeout(1500)
        page.locator('.nav-link[data-tab="manage"]').click(); page.wait_for_timeout(800)
        page.evaluate("window.openPanel('global-service', 'overview')")
        page.wait_for_selector('[data-pa="update"]', timeout=15000)
        check(page.locator('[data-pa="update"]').inner_text() == 'Pull & restart', 'panel button reads "Pull & restart"')
        page.locator('[data-pa="update"]').click()
        page.wait_for_selector('#mgConfirmGo')
        check(page.locator('#mgConfirmGo').inner_text() == 'Pull & restart', 'dialog button reads "Pull & restart", not "&amp;"')
        box = page.locator('#mgConfirm [data-check="fresh"]')
        check(box.count() == 1 and not box.is_checked(), 'reinstall tick box offered, off by default')
        check('reinstall dependencies' in page.locator('#mgConfirm').inner_text().lower(), 'tick box says what it does')
        if shots: page.screenshot(path=str(shots / 'pull-restart.png'))
        box.check(); page.locator('#mgConfirmGo').click(); page.wait_for_timeout(800)
        check(sent and sent[-1] == {'action': 'reinstall_deps'}, f'ticked: sends reinstall_deps ({sent})')
        page.keyboard.press('Escape'); page.wait_for_timeout(300)                # the finished job's log, if it opened
        page.evaluate("window.openPanel('global-service', 'overview')")
        page.wait_for_selector('[data-pa="update"]:not([disabled])', timeout=15000)
        page.locator('[data-pa="update"]').click(); page.wait_for_selector('#mgConfirmGo')
        page.locator('#mgConfirmGo').click(); page.wait_for_timeout(800)
        check(sent[-1] == {'action': 'update'}, f'not ticked: plain update ({sent[-1]})')
        check(not errors, f'no page errors {errors}')
        ctx.close()

        # 2. This server's own row: "Restart needed" and Update, which reconnects after the restart.
        local_id = fixture.primary.node()['id']
        ctx = context(browser, local_id)
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:160]))
        asked = []
        def update(route):
            asked.append(route.request.url)
            route.fulfill(json={'ok': True, 'result': {'local': True, 'restart': True, 'ats': {'changed': True, 'before': 'aaaaaaa', 'after': 'bbbbbbb'}}})
        page.route(f'**/api/servers/{local_id}/update', update)
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()")
        page.locator('[data-settings=servers]').evaluate('e => e.click()')
        page.wait_for_selector('text=Restart needed', timeout=15000)
        row = page.locator('tr', has=page.locator('text=Restart needed'))
        check(row.locator('button', has_text='Update').count() == 1, 'this server\'s row has Update next to "Restart needed"')
        if shots: page.screenshot(path=str(shots / 'local-update.png'))
        page.evaluate('window.__before = 1')
        page.once('dialog', lambda d: (check('this Monitor' in d.message, 'confirm says the Monitor restarts too'), d.accept()))
        row.locator('button', has_text='Update').click()
        page.wait_for_function('window.__before === undefined', timeout=30000)      # reloaded once the Monitor answered
        check(len(asked) == 1, 'one update request, then the page reconnected and reloaded')
        check(not errors, f'no page errors {errors}')
        browser.close()
finally:
    fixture.doCleanups()
print('ALL PASS' if results and all(results) else 'SOME FAILED')
sys.exit(0 if results and all(results) else 1)
