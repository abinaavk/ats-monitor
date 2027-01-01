"""The App store: the list, installing an app that reads a folder behind a sign-in, one that makes its own password, and what runs already."""
import time
import browser_kit

NOW = time.time()


def app(ident, name, kind, **more):
    return dict({'id': ident, 'name': name, 'kind': kind, 'what': f'What {name} is for.', 'site': 'https://example.com', 'memory': 512, 'download': 91, 'first': 'admin', 'then': ['Open it and make the administrator account.'],
                 'apps': 'Its phone apps cannot pass the sign-in.', 'folders': [], 'open': [], 'fits': True, 'installed': []}, **more)


MUSIC = {'key': 'MUSIC', 'label': 'Folder with your music', 'hint': 'It reads the folder and never changes it.', 'inside': '/music'}
APPS = [app('navidrome', 'Navidrome', 'Films and music', folders=[MUSIC]), app('linkding', 'linkding', 'Notes and reading', first='made', apps=''), app('memos', 'Memos', 'Notes and reading', fits=False),
        app('it-tools', 'IT Tools', 'Tools', first='none', then=[], apps='')]


def test(t):
    state = {'apps': APPS, 'known': True, 'problem': None, 'jobs': 0, 'made': None}

    def reply(method, path, body):
        path = path.removeprefix('/manage').split('?')[0]
        if path == '/store/apps' and method == 'GET':
            return {'ok': True, 'data': {'apps': state['apps'], 'problem': state['problem'], 'install': None}} if state['known'] else (422, {'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
        if path.startswith('/store/') and method == 'POST':
            state['jobs'] += 1
            if path == '/store/apps':
                state['made'] = {'name': body['name'], 'url': 'https://' + body['domain'], 'port': 8001, 'app': body['app'], 'title': body['app'], 'then': ['Open it and make the administrator account.'], 'apps': 'Its phone apps cannot pass the sign-in.',
                                 'private': 'private' in body, 'login': {'name': 'admin', 'variable': 'WORD'} if body['app'] == 'linkding' else None}
                state['op'] = 'store.install'
            else:
                state.update(made={'newer': True, 'name': 'music'}, op='store.update')
            return 202, {'ok': True, 'data': {'job_id': f"{state['jobs']:016x}", 'op': state['op'], 'name': state['made']['name']}}
        if path == '/settings':
            return {'ok': True, 'data': {'domains': ['example.com'], 'main_domain': 'example.com', 'defaults': {}}}
        if path == '/domains/check':
            return {'ok': True, 'data': {'valid': True, 'taken_by': None, 'in_cloudflare': False}}
        if path == '/services/linkding':
            return {'ok': True, 'data': {'name': 'linkding', 'env': {'WORD': 'abc123-def456'}}}
        if path.startswith('/jobs/'):
            return {'ok': True, 'data': {'lines': [], 'next': 0, 'steps': [], 'status': 'done', 'op': state['op'], 'name': state['made']['name'], 'started': NOW, 'finished': NOW, 'result': {'ok': True, 'data': state['made']}}}
        return {'ok': True, 'data': {'jobs': []} if path.startswith('/jobs') else {'services': []} if path == '/services' else {'folders': {}}}
    t.answer(r'/api/manage/', reply)
    page, store = t.page, t.page.locator('#atsStore')

    def start():
        t.open('overview'); page.wait_for_timeout(600); page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.get_by_role('button', name='App store').click(); store.locator('.sr-apps, .mg-note').first.wait_for()
    start()
    t.check(store.locator('.sr-apps li').count() == 4 and store.get_by_role('button', name='Install Memos').is_disabled(), 'every app is there, and one for another processor cannot be installed')
    t.shot('apps', '#atsStore')
    store.get_by_label('Find an app').fill('bookmark'); t.check('No app matches' in store.inner_text(), 'looking for one that is not there')
    store.get_by_label('Find an app').fill('navi'); store.get_by_role('button', name='Install Navidrome').click()
    t.check(store.get_by_label('Name of the service').input_value() == 'navidrome' and 'navidrome' == store.get_by_label('Subdomain').input_value(), 'name and address are filled in')
    store.get_by_text('available').wait_for()
    store.get_by_role('button', name='Install', exact=True).click(); t.check('whole path' in store.locator('#srBad').inner_text() and not t.sent, 'the folder is asked for')
    store.get_by_label('Folder with your music').fill('/mnt/music')
    store.get_by_role('button', name='Install', exact=True).click(); t.check('name you sign in with' in store.locator('#srBad').inner_text(), 'and who signs in, as the first visitor would make the administrator')
    store.get_by_label('Your name').fill('Asha'); store.get_by_label('Password').fill('correct horse')
    t.shot('form', '#atsStore')
    store.get_by_role('button', name='Install', exact=True).click(); store.get_by_text('Navidrome is installed').wait_for()
    t.check(t.sent == [('POST', '/manage/store/apps', {'app': 'navidrome', 'name': 'navidrome', 'domain': 'navidrome.example.com', 'folders': {'MUSIC': '/mnt/music'}, 'private': {'people': [{'name': 'Asha', 'password': 'correct horse'}]}})], f'that is what is sent {t.sent}')
    t.check('you just chose' in store.inner_text() and 'phone apps cannot pass' in store.inner_text() and store.get_by_role('link', name='Open Navidrome').get_attribute('href') == 'https://navidrome.example.com', 'and what to do first')
    t.shot('installed', '#atsStore')
    start(); store.get_by_role('button', name='Install linkding').click(); store.get_by_text('available').wait_for()
    t.check(store.get_by_label('Anyone who knows the address').is_checked() and not store.get_by_label('Your name').is_visible(), 'an app with a login of its own needs no sign-in in front')
    store.get_by_role('button', name='Install', exact=True).click(); store.get_by_text('linkding is installed').wait_for()
    t.check('abc123-def456' in store.inner_text() and 'private' not in t.sent[-1][2], 'the password ATS made is shown')
    state['apps'] = [dict(APPS[0], installed=[{'name': 'music', 'domain': 'music.example.com', 'private': True, 'folders': {'MUSIC': '/mnt/music'}}])] + APPS[1:]
    start(); t.check('with a sign-in' in store.locator('.sr-have').inner_text(), 'what runs already comes first')
    t.shot('have', '#atsStore')
    store.get_by_role('button', name='Change the folder of music').click(); dialog = page.locator('#mgConfirm'); dialog.get_by_label('Folder with your music').fill('/mnt/new'); dialog.get_by_role('button', name='Change', exact=True).click(); page.get_by_text('Folder changed').wait_for()
    t.check(t.sent[-1] == ('PUT', '/manage/store/installed/music/folders', {'folders': {'MUSIC': '/mnt/new'}}), 'its folder can be changed')
    store.get_by_role('button', name='Update music').click(); dialog.get_by_role('button', name='Update', exact=True).click(); page.get_by_text('runs its newest version').wait_for()
    t.check(t.sent[-1][1] == '/manage/store/installed/music/update', 'and it is updated after a question')
    state['problem'] = 'Docker is not installed on this server.'; start()
    t.check('Docker is not installed' in store.inner_text() and store.get_by_role('button', name='Install IT Tools').is_disabled(), 'without Docker it says so')
    state['known'] = False; start(); t.check('too old' in store.inner_text(), 'an older ATS is named as the reason')


browser_kit.run('store', test)
