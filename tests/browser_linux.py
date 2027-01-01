"""Settings, This server, Linux updates: what waits, what an install asks and sends, what is left to do afterwards, and servers it is not for."""
import time
import browser_kit
import ats_notify

NOW = time.time()
PACKAGES = [{'name': 'libssl3t64', 'from': '3.0.13-0ubuntu3.4', 'to': '3.0.13-0ubuntu3.6', 'security': True}, {'name': 'linux-image-6.8.0-52-generic', 'from': None, 'to': '6.8.0-52.53', 'security': True},
            {'name': 'docker-ce', 'from': '5:27.3.1-1~ubuntu.24.04~noble', 'to': '5:27.4.0-1~ubuntu.24.04~noble', 'security': False}]
WAITS = {'supported': True, 'at': NOW - 600, 'problem': None, 'packages': PACKAGES, 'held': [{'name': 'postgresql-16', 'from': '1', 'to': '2'}], 'left': ['ubuntu-drivers-common'], 'marked': True, 'by_itself': False, 'since': NOW - 4 * 86400,
         'touches': [{'name': 'Docker', 'what': 'all 7 running containers stop and start again'}], 'touches_security': [], 'restart': None, 'stale': [], 'last': None}
DONE = dict(WAITS, packages=PACKAGES[2:], since=None, restart={'packages': ['linux-image-6.8.0-52-generic'], 'since': NOW}, stale=['shop', 'blog'], last={'at': NOW, 'what': 'security', 'count': 2, 'error': None})


def test(t):
    state = {'data': WAITS, 'known': True, 'jobs': 0}

    def reply(method, path, body):
        path = path.removeprefix('/manage')
        if path == '/linux/updates':
            return {'ok': True, 'data': state['data']} if state['known'] else (422, {'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'})
        if path.startswith('/linux/updates/'):
            state['op'] = 'linux.updates.' + path.split('/')[-1]
            state['jobs'] += 1
            return 202, {'ok': True, 'data': {'job_id': f"{state['jobs']:016x}", 'op': state['op']}}
        if path.startswith('/jobs/'):
            state['data'] = dict(DONE, stale=[]) if state['op'].endswith('restart') else DONE
            result = dict(state['data'], **({'restarted': ['shop', 'blog']} if state['op'].endswith('restart') else {'installed': PACKAGES[:2]}))
            return {'ok': True, 'data': {'lines': [], 'next': 0, 'steps': [], 'status': 'done', 'op': state['op'], 'name': 'Linux updates', 'started': NOW, 'finished': NOW, 'result': {'ok': True, 'data': result}}}
        return {'ok': True, 'data': {'jobs': []} if path.startswith('/jobs') else {}}
    t.answer(r'/api/manage/', reply)
    page, card = t.page, t.page.locator('#stLinux')

    def settings():
        t.open('settings/general'); page.locator('#stHostTools').wait_for(); page.wait_for_timeout(600)
    settings()
    text = card.inner_text()
    t.check('2 security updates wait, the first since' in text and 'postgresql-16' in text and 'Install all 3' in text, 'what waits, what is held, and both ways to install')
    card.locator('details[data-k=security] summary').click()
    t.check('3.0.13-0ubuntu3.4 → 3.0.13-0ubuntu3.6' in card.inner_text(), 'each package with its versions')
    t.shot('waiting', '#stLinux')
    card.get_by_role('button', name='Install all 3').click()
    dialog = page.locator('#mgConfirm')
    t.check('all 7 running containers stop' in dialog.inner_text() and 'apps ATS does not manage' in dialog.inner_text(), 'what stops is said before it starts')
    t.shot('confirm')
    dialog.get_by_role('button', name='Cancel').click(); t.check(t.sent == [], 'cancel sends nothing')
    card.get_by_role('button', name='Install security updates').click()
    t.check('No running service restarts' in dialog.inner_text() and 'new Linux kernel' in dialog.inner_text(), 'the security updates have their own list')
    dialog.get_by_role('button', name='Install', exact=True).click(); card.get_by_text('No security updates wait').wait_for()
    t.check(t.sent == [('POST', '/manage/linux/updates/install', {'what': 'security'})], f'only the security updates are asked for {t.sent}')
    text = card.inner_text()
    t.check('No security updates wait' in text and 'sudo reboot' in text and 'shop and blog still run' in text and '2 packages' in text, 'and what is left to do afterwards')
    t.shot('done', '#stLinux')
    card.get_by_role('button', name='Restart them now').click(); dialog.get_by_role('button', name='Restart', exact=True).click(); card.get_by_text('still run with files').wait_for(state='detached')
    t.check(t.sent[-1][1].endswith('/restart') and 'still run' not in card.inner_text(), 'the sites are restarted')
    state['data'] = {'supported': False, 'problem': 'This server updates its system as a whole, from its own settings page', 'packages': [], 'held': [], 'left': [], 'at': NOW}; settings()
    t.check('as a whole' in card.inner_text() and not card.locator('button').count(), 'a server that is not for it says why')
    page.route('**/api/fleet', lambda r: (lambda d: r.fulfill(json=dict(d, servers=[dict(s, metrics=dict(s.get('metrics') or {}, linux={'security': 2})) for s in d['servers']])))(r.fetch().json()))
    t.open('overview')                                              # the line may be behind the errors, or folded
    page.wait_for_function("() => { const look = () => [...document.querySelectorAll('#ovIssues button')].find(b => b.textContent === 'Look'); if (!look()) document.querySelector('#ovTabs [data-tab=warn]')?.click(); look()?.click(); return document.querySelector('#tab-settings').classList.contains('active'); }")
    t.check(page.locator('#st-general').is_visible(), 'the line on the Overview leads to this card'); page.unroute('**/api/fleet')
    state['known'] = False; settings()
    t.check(not card.is_visible(), 'with an older ATS the card is not there')
    t.open('settings/alerts'); box = page.locator('.alert-watch'); box.wait_for(); page.wait_for_timeout(500)
    if 'linux' in ats_notify.DEFAULT['watch']:                     # the ATS beside this Monitor knows the alert
        t.check(box.get_by_label('Linux security updates have waited').is_checked(), 'its alert has a switch')


browser_kit.run('linux', test)
