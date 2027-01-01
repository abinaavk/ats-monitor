"""Remove server dialog (Settings → Servers → Danger zone) against temporary Local/Global fixtures only.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_remove_server.py [screenshot-dir]
BROWSER_EXECUTABLE may select an existing Chromium; no production services start.
"""
import os
import re
import secrets
import sys
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls')
fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
patch('ats_status.failed_units', return_value=[]).start()
sid = fixture.node['id']
fixture.primary.mapping('owner/repo', sid, 'global-service', 'main', secrets.token_hex(32))
import ats_mutes
ats_mutes.add(fixture.primary, sid, 'unit:demo.service', '1d')
try:
    os.environ['ATS_ACCESS_PASSWORD'] = 'password'
    import app as host
    server = make_server('127.0.0.1', 0, host.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = 'http://127.0.0.1:' + str(server.server_port)
    errors = []
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'):
            options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        context = browser.new_context(service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**', 'https://cdn.socket.io/**'):
            context.route(pattern, lambda route: route.abort())
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        login = context.request.get(origin + '/login')
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', login.text())[1]
        assert context.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin)
        page.wait_for_selector('#activeServer:not([disabled])')

        def open_dialog(width, height):
            page.set_viewport_size({'width': width, 'height': height})
            page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()")
            page.locator('[data-settings=servers]').evaluate('e => e.click()')
            card = page.locator('#serverList .srv-card[data-local="0"]')
            card.wait_for()
            card.locator('details.srv-more').evaluate('d => d.open = true'); card.locator('details.srv-danger').evaluate('d => d.open = true')
            card.locator('button', has_text='Remove server…').click()
            page.wait_for_selector('#srvRemoveConfirm:not([hidden])')

        # Phone and desktop: the impact list is right, the button waits for the exact name, nothing overflows.
        for width, height in [(390, 844), (1440, 1000)]:
            open_dialog(width, height)
            body = page.locator('#srvRemoveBody').inner_text()
            assert 'global-service (owner/repo)' in body and '1 muted issue' in body and 'keep running' in body, body
            assert page.locator('#srvRemoveTitle').inner_text() == 'Remove Global?'
            assert not page.locator('#srvRemoveForceRow').is_visible(), 'Remove anyway shows only after the Global could not revoke'
            go = page.locator('#srvRemoveGo')
            assert go.is_disabled()
            page.locator('#srvRemoveName').fill('global')
            assert go.is_disabled(), 'case must match'
            page.locator('#srvRemoveName').fill('Global')
            assert go.is_enabled()
            box = page.locator('#srvRemove').bounding_box()
            assert box['x'] >= 0 and box['x'] + box['width'] <= width + 1, (width, box)
            if shots:
                page.screenshot(path=str(shots / f'remove-{width}.png'))
            page.locator('#srvRemoveCancel').click()
            assert not page.locator('#srvRemove').evaluate('d => d.open')
        assert len(fixture.primary.servers()) == 2, 'cancel removes nothing'

        # Global unreachable: refused, nothing removed, "Remove anyway" offered and required.
        open_dialog(1440, 1000)
        with patch('ats_cluster.remote', side_effect=__import__('ats_cluster').TransportError('Cannot reach Global', 'timeout')):
            page.locator('#srvRemoveName').fill('Global')
            page.locator('#srvRemoveGo').click()
            page.wait_for_selector('#srvRemoveForceRow:not([hidden])')
            assert page.locator('#srvRemoveForceRow').is_visible()
            assert 'Nothing was removed' in page.locator('#srvRemoveError').inner_text()
            assert len(fixture.primary.servers()) == 2
            assert page.locator('#srvRemoveGo').is_disabled(), 'Remove anyway must be ticked'
            if shots:
                page.screenshot(path=str(shots / 'remove-offline.png'))
            page.locator('#srvRemoveCancel').click()

        # Reachable: the key is revoked on the Global and the card disappears.
        open_dialog(1440, 1000)
        page.locator('#srvRemoveName').fill('Global')
        page.locator('#srvRemoveGo').click()
        page.wait_for_function("document.querySelector('#serversMessage').textContent.includes('Global was removed')")
        assert page.locator('#serverList .srv-card[data-local="0"]').count() == 0
        assert fixture.global_store.node()['secret'] != fixture.node['secret'], 'the Global replaced its key'
        assert [s['id'] for s in fixture.primary.servers()] == [fixture.local['id']]
        if shots:
            page.screenshot(path=str(shots / 'removed.png'))
        assert not errors, errors
        browser.close()
    print('browser_remove_server: OK')
finally:
    fixture.doCleanups()
