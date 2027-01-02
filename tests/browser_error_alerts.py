"""Error alerts: the red line on the Overview, the box in the Visits tab, and the settings."""
import time
import browser_kit

NOW = time.time()
SETTINGS = {'on': True, 'level': 'some', 'connected': True, 'errors': [], 'looked': NOW}


def test(t):
    page, state = t.page, {'failing': []}
    sid = t.ctx.request.get(t.origin + '/api/servers').json()['primary_id']
    shop = {'server': sid, 'server_name': 'pi', 'service': 'shop', 'host': 'shop.example.com', 'since': NOW - 12 * 60, 'failed': 28, 'requests': 70, 'span': 900, 'pages': [['/checkout', 500, 20]], 'down': False,
            'text': '28 of 70 requests failed in the last 15 minutes (40%). Most on /checkout (500).', 'key': 'errors:shop'}

    def reply(method, path, body):
        if method == 'PUT': state.update(body)
        return {'ok': True, 'data': dict(SETTINGS, **{k: v for k, v in state.items()})}
    t.answer(r'/api/error-alerts', reply)
    bars = [[9, 90, 1, 0]] * 6 + [[10, 70, 0, 28]]
    t.answer(r'/api/visits', lambda *_: {'ok': True, 'data': {'range': 'week', 'starts': [int(NOW) - (6 - i) * 86400 for i in range(7)], 'since': NOW - 9e5,
             'source': {'connected': True, 'at': NOW, 'started': True, 'permission': 'Zone > Analytics > Read', 'error': None, 'errors': [], 'outside': []}, 'sites': [{'server': sid, 'server_name': 'pi', 'service': 'shop', 'host': 'shop.example.com', 'bars': bars}]}})
    state['failing'] = [shop]
    t.open('overview'); page.wait_for_selector('#ovStatus:has-text("pages are failing")')
    t.check('28 of 70 requests failed' in page.locator('#ovStatus').inner_text(), 'the Overview says which site fails and how much')
    t.shot('overview', '#ovStatus')
    page.evaluate("window.openPanel('shop', 'visits')"); page.wait_for_selector('.vs-failing')
    t.check('Pages of this site are failing' in page.locator('.vs-failing').inner_text() and '12 minutes' in page.locator('.vs-failing').inner_text(), 'the Visits tab says so and since when')
    t.shot('visits', '.vs-failing')
    t.open('settings/alerts'); box = page.locator('.alert-watch'); box.wait_for(); page.wait_for_timeout(500)
    switch, level = box.get_by_label('A site is up but its pages fail'), box.get_by_label('Pages fail when')
    t.check(switch.is_checked() and level.input_value() == 'some', 'the switch and how strict it is are in the alert settings')
    level.select_option('few'); t.shot('settings', '.alert-watch')
    page.get_by_role('button', name='Save alert settings').click()
    page.get_by_text('Alert settings saved.').first.wait_for()          # two requests, one after the other: a busy machine takes its time
    t.check(t.sent == [('PUT', '/error-alerts', {'on': True, 'level': 'few'})], f'the choice is saved {t.sent}')
    switch.uncheck(); t.check(level.is_disabled(), 'off needs no level')


browser_kit.run('error-alerts', test)
