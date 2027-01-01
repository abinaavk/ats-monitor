"""A service's Sign-in tab: making a site private, what is sent, who keeps their password, and a server whose ATS does not know it."""
import time
import browser_kit

NOW = time.time()
OFF = {'name': 'shop', 'domain': 'shop.example.com', 'on': False, 'people': [], 'open': [], 'since': None, 'problem': None, 'other_ways': [], 'can': True, 'sign_out': '/.ats-gate/out'}
ON = dict(OFF, on=True, people=['Asha', 'Ben'], open=['/api/webhook'], since=NOW - 86400)
SERVICE = {'name': 'shop', 'domain': 'shop.example.com', 'port': 8001, 'runtime': 'python', 'branch': 'main', 'status': 'active', 'healthy': True, 'repo_url': 'https://github.com/a/shop', 'workers': 2, 'max_memory_mb': 512, 'cpu_quota': 100, 'env': {},
           'cloudflare': {'route_present': True, 'correct': True}, 'git': {}, 'backups': {'count': 0, 'last': None}, 'database': {'mode': 'local', 'path': '/x'}, 'webhook': {}, 'defaults': {}, 'limits': {}, 'path': '/x', 'auto_update': True}


def test(t):
    state = {'data': OFF, 'known': True, 'fail': False, 'jobs': 0}

    def reply(method, path, body):
        path = path.removeprefix('/manage').split('?')[0]
        if path == '/services/shop/private' and method == 'PUT':
            if not state['fail']:
                state['data'] = dict(ON, people=[p['name'] for p in body['people']], open=body['open']) if body['on'] else dict(state['data'], on=False)
            state['jobs'] += 1
            return 202, {'ok': True, 'data': {'job_id': f"{state['jobs']:016x}", 'op': 'private.set', 'name': 'shop'}}
        if path == '/services/shop/private':
            return {'ok': True, 'data': state['data']} if state['known'] else (422, {'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
        if path == '/services':
            return {'ok': True, 'data': {'services': [SERVICE]}}
        if path == '/services/shop':
            return {'ok': True, 'data': SERVICE}
        if path.startswith('/jobs/'):
            result = {'ok': False, 'error': 'The sign-in did not start'} if state['fail'] else {'ok': True, 'data': state['data']}
            return {'ok': True, 'data': {'lines': [], 'next': 0, 'steps': [], 'status': 'failed' if state['fail'] else 'done', 'op': 'private.set', 'name': 'shop', 'started': NOW, 'finished': NOW, 'result': result}}
        return {'ok': True, 'data': {'jobs': []} if path.startswith('/jobs') else {}}
    t.answer(r'/api/manage/', reply)
    page = t.page
    tab = page.locator('#mgp-private')

    def service():
        t.open('manage'); page.wait_for_function('window.mgReady && window.mgReady()'); page.evaluate("openPanel('shop', 'private')"); tab.locator('.pr, .mg-note').first.wait_for()

    def saved():
        page.wait_for_function("!document.querySelector('#mgp-private .bg-acts .dk-primary[disabled]') && !/Saving/.test(document.querySelector('#mgp-private').textContent)")
        page.wait_for_timeout(200)

    def close():
        for _ in range(3):
            page.keyboard.press('Escape'); page.wait_for_timeout(150)
    service()
    t.check('Anyone can open this site' in tab.inner_text(), 'it says that the site is open')
    tab.get_by_role('button', name='Turn on the sign-in').click()
    t.check(t.sent == [], 'nobody on the list: nothing is sent')
    tab.get_by_label('Name').fill('Asha')
    tab.get_by_role('button', name='Make a password').click()
    word = tab.get_by_label('Password', exact=True).input_value()
    t.check(len(word) == 19 and word.count('-') == 3 and tab.get_by_role('button', name='Copy the password of Asha').is_visible(), 'a password is made and can be copied')
    tab.get_by_role('button', name='Add a person').click()
    tab.get_by_label('Name').nth(1).fill('Ben'); tab.get_by_label('Password', exact=True).nth(1).fill('another word')
    tab.get_by_label('Addresses that stay open').fill('/api/webhook\n\n')
    t.shot('new', '#mgPanel')
    tab.get_by_role('button', name='Turn on the sign-in').click(); saved()
    t.check(t.sent == [('PUT', '/manage/services/shop/private', {'on': True, 'people': [{'name': 'Asha', 'password': word}, {'name': 'Ben', 'password': 'another word'}], 'open': ['/api/webhook']})], f'what was typed is sent {[x[1] for x in t.sent]}')
    close(); service()
    text = tab.inner_text()
    t.check('This site is private' in text and word not in page.content() and 'shop.example.com/.ats-gate/out' in text, 'it is private, and no password is shown again')
    t.shot('on', '#mgPanel')
    tab.get_by_label('New password').nth(1).fill('a third word'); tab.get_by_role('button', name='Save').click(); saved()
    t.check(t.sent[-1][2]['people'] == [{'name': 'Asha'}, {'name': 'Ben', 'password': 'a third word'}], 'only the changed password is sent')
    close(); state['fail'] = True; service()
    tab.get_by_role('button', name='Remove Ben').click(); tab.get_by_role('button', name='Save').click(); saved()
    t.check(t.sent[-1][2]['people'] == [{'name': 'Asha'}] and tab.get_by_role('button', name='Save').is_enabled() and tab.get_by_label('Name').count() == 1, 'when it fails, what was changed is still there')
    close(); state.update(fail=False, data=dict(ON, problem='A tunnel leads past it.', other_ways=['old.example.com'])); service()
    t.check('leads past it' in tab.inner_text() and 'old.example.com leads to this site too' in tab.inner_text(), 'a way around the sign-in is said')
    tab.get_by_role('button', name='Turn off the sign-in').click(); page.locator('#mgConfirm').get_by_role('button', name='Turn off', exact=True).click(); saved()
    t.check(t.sent[-1][2] == {'on': False}, 'turning it off asks first')
    close(); state['known'] = False; service()
    t.check('too old' in tab.inner_text(), 'an older ATS is named as the reason')


browser_kit.run('private', test)
