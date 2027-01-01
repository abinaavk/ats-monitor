"""Accounts and permissions, end to end. Run by test_accounts.py, once per mode."""
import json
import re
import time
import unittest
from unittest.mock import patch

from access_base import A, B, MODE, PASSWORD, Case, accounts, host, security

import access

M = '/api/manage'


class SignIn(Case):
    def test_the_owner_needs_no_name_and_sees_no_name_field_until_there_is_someone_else(self):
        c = host.app.test_client()
        self.assertNotIn('name="username"', c.get('/login').get_data(as_text=True))
        self.person('maya')
        self.assertIn('name="username"', host.app.test_client().get('/login').get_data(as_text=True))
        self.assertEqual(self.sign_in('').get('/api/settings').json['profile']['role'], 'admin')
        self.assertEqual(self.sign_in('OWNER').get('/api/settings').json['profile']['owner'], True)

    def test_a_wrong_name_and_a_wrong_password_look_the_same_and_both_count(self):
        self.person('maya')
        a = self.sign_in('nobody', 'x', 401).get('/login'), self.sign_in('maya', 'x', 401).get('/login')
        self.assertEqual(*(re.sub(r'value="[^"]*"', '', r.get_data(as_text=True)) for r in a))
        for _ in range(8):
            self.sign_in('nobody', 'x', 401)
        self.sign_in('maya', 'maya-password', 401)              # ten wrong tries from this address: nobody gets in for a while

    def test_a_password_someone_else_chose_must_be_changed_first(self):
        made = self.change(self.owner, 'POST', '/api/accounts', {'username': 'maya', 'grants': [{'server': '*', 'kind': 'service', 'name': '*', 'perms': ['read']}]}).json
        self.assertGreaterEqual(len(made['password']), 12)
        c = self.sign_in('maya', made['password'])
        self.assertEqual(self.ask(c, 'GET', M + '/services').json['code'], 'choose_password')
        self.assertEqual(c.get('/').location, '/password')
        page = c.get('/password').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
        form = lambda **x: c.post('/password', data=dict({'csrf_token': token, 'password': 'my own password', 'again': 'my own password'}, **x)).status_code
        self.assertEqual(form(csrf_token='x'), 400)
        self.assertEqual(form(password='short', again='short'), 400)
        self.assertEqual(form(again='different'), 400)
        self.assertEqual(form(password=made['password'], again=made['password']), 400)
        self.assertEqual(form(), 302)
        self.assertEqual(self.ask(c, 'GET', M + '/services').status_code, 200)
        self.sign_in('maya', made['password'], 401)
        self.sign_in('maya', 'my own password')

    def test_two_people_on_one_browser_are_two_devices(self):
        self.person('maya')
        c = self.sign_in()
        first = c.get('/api/settings').json['current_device_id']
        c.get('/logout')
        c.get('/login')
        with c.session_transaction() as s:
            token = s['login_csrf']
        c.post('/login', data={'username': 'maya', 'password': 'maya-password', 'csrf_token': token})
        self.assertNotEqual(c.get('/api/settings').json['current_device_id'], first)
        self.assertEqual(c.get('/api/settings').json['profile']['username'], 'maya')

    def test_the_app_signs_in_by_name_and_an_old_app_is_the_owner(self):
        self.person('maya', (A, 'service', 'shop', 'read'))
        app = {'X-ATS-App': '1'}
        c = host.app.test_client()
        old = c.post('/api/app/login', json={'password': PASSWORD}, headers=app)
        self.assertEqual((old.status_code, c.get('/api/settings').json['profile']['owner']), (200, True))
        c = host.app.test_client()
        self.assertEqual(c.post('/api/app/login', json={'password': PASSWORD, 'username': 'maya'}, headers=app).status_code, 401)
        new = c.post('/api/app/login', json={'password': 'maya-password', 'username': 'maya', 'lock': 'password'}, headers=app).json
        self.assertEqual(c.get('/api/settings').json['profile']['username'], 'maya')
        self.assertEqual(self.ask(c, 'GET', '/api/docker/containers').status_code, 403)
        # the phone is known: the password alone is enough from now on, and it is Maya's, not the owner's
        c = host.app.test_client()
        self.assertEqual(c.post('/api/app/login', json={'password': PASSWORD, 'credential': new['credential']}, headers=app).status_code, 401)
        self.assertEqual(c.post('/api/app/login', json={'password': 'maya-password', 'credential': new['credential']}, headers=app).status_code, 200)
        self.assertEqual(c.get('/api/settings').json['profile']['username'], 'maya')

    def test_an_earlier_version_of_the_monitor_does_not_take_another_persons_cookies(self):
        maya = self.person('maya')
        raw = {k: maya.get_cookie(k).value for k in (security.SESSION_COOKIE, security.DEVICE_COOKIE)}
        with maya.session_transaction() as s:
            mark = s['auth_id']
        with host.app.app_context(), security.database() as db:
            digest = security.digest          # what earlier versions look for, with no idea of accounts
            self.assertIsNone(db.execute('SELECT 1 FROM auth_sessions WHERE token_hash IN (?,?)', (digest(raw[security.SESSION_COOKIE]), mark)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM devices WHERE credential_hash=?', (digest(raw[security.DEVICE_COOKIE]),)).fetchone())
            own = self.owner.get_cookie(security.SESSION_COOKIE).value
            self.assertIsNotNone(db.execute('SELECT 1 FROM auth_sessions WHERE token_hash=?', (digest(own),)).fetchone())      # the owner's still work there

    def test_the_command_line_gets_the_owner_back_in(self):
        import accounts_cli
        self.sign_in('', 'forgotten', 401)
        self.assertEqual(accounts_cli.main(['reset-password'], ask=lambda _: 'a brand new password'), 0)
        self.assertEqual(self.owner.get('/api/settings').status_code, 401)            # whoever was signed in is not any more
        self.sign_in('', 'a brand new password')
        self.person_password = None
        with host.app.app_context(), security.database() as db:
            accounts.set_password(db, 'owner', PASSWORD, False)


class Limits(Case):
    def setUp(self):
        super().setUp()
        self.maya = self.person('maya', (A, 'service', 'shop', 'read control'), (A, 'database', 'main', 'read'))

    def refused(self, client, method, path, body=None, server=A, status=403):
        before = len(self.calls('backups.list', 'databases.backups'))
        r = self.ask(client, method, path, body, server)
        self.assertEqual(r.status_code, status, (method, path, r.get_data(as_text=True)[:200]))
        self.assertEqual(len(self.calls('backups.list', 'databases.backups')), before, f'{method} {path} reached ATS')
        return r

    def test_every_route_is_closed_to_an_account_with_nothing(self):
        nobody = self.person('nobody')
        own = {'index', 'keepalive', 'auth_status', 'settings', 'devices', 'device_action', 'change_password', 'choose_password', 'logout', 'logout_others', 'app_lock',
               'static', 'login', 'pwa_worker', 'app_login', 'app_session'}
        tried = 0
        for rule in host.app.url_map.iter_rules():
            if rule.endpoint in own | access.PUBLIC or rule.endpoint.startswith(('api_keys.', 'oauth.', 'api_v1.', 'mcp.')):
                continue
            path = re.sub(r'<int:[^>]+>', '1', re.sub(r'<(?!int)[^>]+>', 'shop', rule.rule)).replace('/api/servers/shop', '/api/servers/' + A)
            for method in rule.methods - {'HEAD', 'OPTIONS'}:
                r = self.ask(nobody, method, path, {} if method != 'GET' else None)
                if r.status_code == 200:          # the lists that open for everyone, empty
                    self.assertIn(rule.endpoint, ('cluster.servers', 'fleet.overview', 'balance.overview', 'log.listing', 'visits.listing', 'error_alerts.show'))
                    for part in ('shop', 'blog', 'Alpha', 'Beta', 'example.com'):
                        self.assertNotIn(part, json.dumps([v for k, v in (r.json.get('data') or r.json).items() if k != 'entries']), (path, r.json))
                    continue
                self.assertIn(r.status_code, (403, 404, 409, 503), (method, path, r.get_data(as_text=True)[:200]))
                tried += 1
        self.assertGreater(tried, 120)
        self.assertEqual(self.calls(), [])

    def test_what_nobody_declared_is_for_administrators(self):
        for path in ('/api/docker/containers', '/api/logs', '/api/database', '/api/audit', '/api/ai-sessions', '/api/alerts', '/api/mutes', '/api/accounts', '/api/github/status',
                     '/api/git/hosts', '/api/cloudflare-dns', '/api/central-backups', '/api/registry-backup', '/api/ai-access', M + '/cloudflare', M + '/backups/part?filename=shop-1.zip',
                     M + '/databases/backups/part?id=1', M + '/cloudflare/accounts'):
            self.refused(self.maya, 'GET', path)
        self.refused(self.maya, 'PUT', M + '/settings', {'storage_root': '/'})
        self.refused(self.maya, 'POST', M + '/dependencies/install', {'name': 'docker'})
        self.refused(self.maya, 'GET', M + '/linux/updates')
        self.refused(self.maya, 'POST', M + '/linux/updates/install', {})
        self.refused(self.maya, 'GET', M + '/soon')
        self.refused(self.maya, 'GET', M + '/store/apps')
        self.refused(self.maya, 'POST', M + '/store/apps', {'app': 'memos', 'name': 'new', 'domain': 'new.example.com'})
        self.refused(self.maya, 'POST', M + '/store/installed/shop/update', {})
        self.refused(self.maya, 'PUT', M + '/store/installed/shop/folders', {'folders': {'MUSIC': '/mnt'}})
        self.refused(self.maya, 'PUT', M + '/soon', {'on': False})
        for method, path in (('GET', ''), ('PUT', ''), ('POST', '/clear')):
            self.refused(self.maya, method, M + '/docker/space' + path, {'on': False} if method == 'PUT' else None)

    def test_a_route_this_monitor_does_not_know_is_not_passed_on(self):
        self.refused(self.maya, 'GET', M + '/something/new', status=404)
        if MODE == 'control':
            from access_base import SENT
            before = len(SENT)
            self.refused(self.maya, 'POST', M + '/something/new', {}, status=404)
            self.assertEqual(len(SENT), before)

    def test_only_what_was_given_works(self):
        ok = lambda *a, **k: self.assertIn(self.ask(self.maya, *a, **k).status_code, (200, 202), a)
        ok('GET', M + '/services/shop')
        ok('GET', M + '/services/shop/logs')
        ok('POST', M + '/services/shop/action', {'action': 'restart'})
        ok('POST', M + '/backups', {'name': 'shop'})
        ok('GET', M + '/services/shop/background')
        ok('GET', M + '/services/shop/tests')
        ok('GET', M + '/services/shop/private')
        ok('POST', M + '/services/shop/background/queue/action', {'action': 'run'})
        for method, path, body in (
                ('GET', M + '/services/blog', None), ('GET', M + '/services/blog/logs', None), ('POST', M + '/services/blog/action', {'action': 'restart'}),
                ('POST', M + '/services/shop/action', {'action': 'update'}), ('POST', M + '/services/shop/redeploy', {'repo_url': 'https://github.com/a/b'}),
                ('GET', M + '/services/blog/private', None), ('PUT', M + '/services/shop/private', {'on': False}), ('GET', M + '/services/blog/tests', None), ('GET', M + '/services/blog/tests-plan', None), ('GET', M + '/services/blog/tests/x/logs', None), ('POST', M + '/services/shop/tests', {'branch': 'x'}),
                ('PATCH', M + '/services/shop/tests/x', {'days': 3}), ('POST', M + '/services/shop/tests/x/update', {}), ('DELETE', M + '/services/shop/tests/x', None),
                ('GET', M + '/services/blog/background', None), ('POST', M + '/services/blog/background/queue/action', {'action': 'run'}), ('DELETE', M + '/services/shop/background/queue', None),
                ('POST', M + '/services/shop/background', {'job': 'x', 'kind': 'worker', 'command': 'id'}), ('PATCH', M + '/services/shop/background/queue', {'command': 'id'}),
                ('POST', M + '/services/shop/rollback', {'confirm': 'shop', 'deployment_id': 1}), ('PATCH', M + '/services/shop', {'port': 9000}),
                ('DELETE', M + '/services/shop', {'confirm': 'shop'}), ('POST', M + '/services/shop/logs/clear', {'source': 'stdout'}),
                ('POST', M + '/services/shop/webhook', {'rotate_secret': True}), ('PUT', M + '/services/shop/operations', {'nightly': True}),
                ('POST', M + '/services', {'name': 'new', 'domain': 'new.example.com', 'repo_url': 'https://github.com/a/b'}),
                ('POST', M + '/backups', {'name': 'blog'}), ('POST', M + '/backups/restore', {'name': 'shop', 'filename': 'shop-1.zip', 'source': 'local'}),
                ('DELETE', M + '/backups', {'id': 1}), ('DELETE', M + '/backups', {'filename': 'shop-1.zip', 'source': 'local'}), ('DELETE', M + '/backups', {}),
                ('POST', M + '/databases/db', {'name': 'mine'}), ('PATCH', M + '/databases/db/main', {'name': 'other'}), ('DELETE', M + '/databases/db/main', {'confirm': 'main'}),
                ('POST', M + '/databases/db/main/secret', {'access': 'write', 'action': 'reset'}), ('POST', M + '/databases/db/main/backup', {}),
                ('POST', M + '/databases/db/main/links', {'service': 'shop'}), ('PUT', M + '/databases/db/main/public', {'on': True}),
                ('POST', M + '/databases/revive', {'name': 'copy', 'backup_id': 1}), ('PUT', M + '/databases/rewind', {'on': True}),
                ('POST', M + '/databases/db/main/rewind', {'at': 1e9, 'confirm': 'main'}), ('POST', M + '/databases/db/main/rewind', {'at': 1e9, 'into': 'copy'}), ('DELETE', M + '/databases/backups', {'id': 1}),
                ('PUT', M + '/databases/where/shop', {'kind': 'none'}), ('GET', M + '/ports/suggest', None), ('GET', M + '/domains/check?domain=a.example.com', None),
                ('POST', M + '/repo/inspect', {'repo_url': 'https://github.com/a/b'})):
            self.refused(self.maya, method, path, body)

    @unittest.skipUnless(MODE == 'control', 'needs two servers')
    def test_a_grant_on_one_server_is_worth_nothing_on_another(self):
        self.refused(self.maya, 'GET', M + '/services/shop', server=B)
        self.refused(self.maya, 'POST', M + '/services/shop/action', {'action': 'restart'}, server=B)
        self.refused(self.maya, 'GET', M + '/services', server=B)
        self.refused(self.maya, 'GET', '/api/host', server=B)
        self.refused(self.maya, 'GET', M + '/services/shop', server='c' * 32)
        self.refused(self.maya, 'GET', M + '/services/shop', server=None)
        self.assertEqual(self.maya.get(f'/api/servers/{B}/health').status_code, 403)
        self.assertEqual(self.maya.get(f'/api/servers/{A}/health').status_code, 200)
        self.assertEqual([s['name'] for s in self.maya.get('/api/servers').json['servers']], ['Alpha'])
        self.assertEqual([s['name'] for s in self.maya.get('/api/fleet').json['servers']], ['Alpha'])
        self.assertEqual(self.maya.get(f'/api/servers/{B}/webhook/shop').status_code, 403)
        self.assertEqual(self.maya.post(f'/api/servers/{A}/webhook/shop', json={'action': 'rotate'}).status_code, 403)
        everywhere = self.person('sam', ('*', 'service', 'shop', 'read'))
        self.assertEqual(self.ask(everywhere, 'GET', M + '/services/shop', server=B).status_code, 200)
        self.refused(everywhere, 'GET', M + '/services/blog', server=B)

    def test_lists_hold_only_what_they_may_see(self):
        names = lambda path, key, field='name': [x[field] for x in self.ask(self.maya, 'GET', path).json['data'][key]]
        self.assertEqual(names(M + '/services', 'services'), ['shop'])
        self.assertEqual(self.ask(self.maya, 'GET', M + '/services').json['data']['services'][0]['can'], ['read', 'control'])
        self.assertEqual(names(M + '/backups', 'backups', 'service_name'), ['shop'])
        self.assertEqual(names(M + '/databases', 'databases'), ['main'])
        db = self.ask(self.maya, 'GET', M + '/databases').json['data']
        self.assertEqual((db['databases'][0]['services'], db['databases'][0]['used_by']), ([{'name': 'shop'}], []))
        self.assertEqual([x['service'] for x in db['services']], ['shop'])
        self.assertNotIn('data', db['engine'])
        self.assertEqual(names(M + '/databases/backups', 'backups'), ['main'])
        ops = self.ask(self.maya, 'GET', M + '/operations').json['data']
        self.assertEqual(([a['name'] for a in ops['alerts']], [a['target'] for a in ops['activity']]), (['shop'], ['shop']))
        self.assertEqual(self.ask(self.maya, 'GET', M + '/settings').json['data'], {})
        self.assertEqual(self.ask(self.maya, 'GET', M + '/tunnels').json['data']['tunnels'], [])

    def test_values_that_are_secret_stay_hidden(self):
        for client, seen in ((self.maya, False), (self.person('sam', (A, 'service', 'shop', 'secrets')), True), (self.owner, True)):
            for path in (M + '/services/shop', M + '/services/shop/webhook'):
                text = self.ask(client, 'GET', path).get_data(as_text=True)
                for secret in ('top-secret-value', 'hook-secret', 'repo-password'):
                    if secret in ('hook-secret',) or path.endswith('shop'):
                        self.assertEqual(secret in text, seen, (path, secret))
        self.assertNotIn('repo-password', self.ask(self.maya, 'GET', M + '/services').get_data(as_text=True))
        env = self.ask(self.maya, 'GET', M + '/services/shop').json['data']['env']
        self.assertEqual(env, {'API_KEY': access.HIDDEN, 'MODE': access.HIDDEN, 'EMPTY': ''})

    def test_saving_a_form_with_hidden_values_keeps_the_real_ones(self):
        ed = self.person('ed', (A, 'service', 'shop', 'edit'))
        r = self.ask(ed, 'PATCH', M + '/services/shop', {'env': {'API_KEY': access.HIDDEN, 'MODE': 'test', 'NEW': '1'}})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertNotIn('top-secret', r.get_data(as_text=True))
        sent = next(c for c in self.calls() if c['op'] == 'services.config.set')
        self.assertEqual(sent['args']['env'], {'API_KEY': 'top-secret-value', 'MODE': 'test', 'NEW': '1'})
        self.assertEqual(self.ask(ed, 'PATCH', M + '/services/shop', {'env': {'WHAT': access.HIDDEN}}).status_code, 400)
        # changing which code runs is deploying, not editing
        self.assertEqual(self.ask(ed, 'PATCH', M + '/services/shop', {'branch': 'evil'}).status_code, 403)
        self.assertEqual(self.ask(ed, 'PATCH', M + '/services/shop', {'entrypoint': 'evil:app'}).status_code, 403)

    def test_tricks_with_names(self):
        for path in (M + '/services/shop%3Fx', M + '/services/blog%2F..%2Fshop', M + '/services/../services/blog', M + '/services/shop%23', M + '/services//blog', M + '/services/SHOP',
                     M + '/services/shop%00', M + '/services/%2e%2e/services/blog'):
            r = self.ask(self.maya, 'GET', path)
            self.assertIn(r.status_code, (403, 404, 308), path)
        for body in ({'name': ['shop']}, {'name': {'shop': 1}}, {'name': None}, {}, {'name': 'shop', 'name ': 'blog'}):
            r = self.ask(self.maya, 'POST', M + '/backups', body)
            self.assertIn(r.status_code, (400, 403), body)
        # the last of two equal names is what both the check and ATS see
        r = self.maya.post(M + '/backups', data='{"name": "shop", "name": "blog"}', headers={'X-Requested-With': 'ats-monitor', 'X-ATS-Target': A if MODE == 'control' else ''},
                           content_type='application/json')
        self.assertEqual(r.status_code, 403 if MODE == 'control' else r.status_code)
        r = self.maya.post(M + '/backups', data='{"name": "blog"}', headers=dict({'X-Requested-With': 'ats-monitor'}, **({'X-ATS-Target': A} if MODE == 'control' else {})), content_type='text/plain')
        self.assertEqual(r.status_code, 403)
        self.assertEqual([c for c in self.calls('backups.list')], [])

    def test_a_backup_belongs_to_the_service_it_is_of(self):
        dee = self.person('dee', (A, 'service', 'shop', 'delete'), (A, 'database', 'main', 'delete'))
        self.assertEqual(self.ask(dee, 'DELETE', M + '/backups', {'id': 1}).status_code, 200)
        self.assertEqual(self.ask(dee, 'DELETE', M + '/backups', {'filename': 'shop-1.zip', 'source': 'local'}).status_code, 200)
        self.refused(dee, 'DELETE', M + '/backups', {'id': 2})
        self.refused(dee, 'DELETE', M + '/backups', {'id': 99})
        self.refused(dee, 'DELETE', M + '/backups', {'filename': 'blog-1.zip', 'source': 'local'})
        self.refused(dee, 'DELETE', M + '/backups', {'id': 1, 'filename': 'blog-1.zip', 'source': 'local'})
        self.assertEqual(self.ask(dee, 'DELETE', M + '/databases/backups', {'id': 1}).status_code, 200)
        self.refused(dee, 'DELETE', M + '/databases/backups', {'id': 2})

    def test_databases(self):
        dan = self.person('dan', (A, 'database', '*', 'create edit control'), (A, 'service', 'shop', 'edit'))
        made = self.ask(dan, 'POST', M + '/databases/db', {'name': 'mine'})
        self.assertEqual((made.status_code, 'new-db-secret' in made.get_data(as_text=True)), (200, False))
        self.refused(dan, 'POST', M + '/databases/db/main/links', {'service': 'shop'})          # the app would get the password
        self.refused(dan, 'POST', M + '/databases/revive', {'name': 'copy', 'backup_id': 1})      # a copy shows all that is in it
        self.refused(dan, 'POST', M + '/databases/revive', {'name': 'copy', 'file': '/etc/passwd'})
        self.refused(dan, 'POST', M + '/databases/db/main/rewind', {'at': 1e9, 'into': 'mine'})      # so does this one
        self.refused(dan, 'PUT', M + '/databases/db/main/public', {'on': True})
        self.refused(dan, 'DELETE', M + '/databases/db/main', {'confirm': 'main'})
        one = self.person('one', (A, 'database', 'main', 'edit'))
        self.refused(one, 'PATCH', M + '/databases/db/main', {'name': 'notes2'})                 # to a name that is not theirs
        full = self.person('full', (A, 'database', 'main', 'edit secrets'), (A, 'service', 'shop', 'edit'))
        self.refused(full, 'POST', M + '/databases/db/main/rewind', {'at': 1e9, 'confirm': 'main'})     # it replaces what is there
        back = self.person('back', (A, 'database', 'main', 'delete'))
        self.assertEqual(self.ask(back, 'POST', M + '/databases/db/main/rewind', {'at': 1e9, 'confirm': 'main'}).status_code, 202)
        self.refused(back, 'PUT', M + '/databases/rewind', {'on': False})
        self.assertEqual(self.ask(full, 'POST', M + '/databases/db/main/links', {'service': 'shop'}).status_code, 202)
        self.refused(full, 'POST', M + '/databases/db/main/links', {'service': 'blog'})

    def test_only_who_was_allowed_to_sees_rows(self):
        everything_else = 'read control deploy edit create delete secrets'
        ed = self.person('ed', (A, 'database', '*', everything_else), (A, 'service', '*', everything_else))
        for body in ({'database': 'main'}, {'service': 'shop'}):
            self.refused(ed, 'POST', M + '/tables/list', body)
            self.refused(ed, 'POST', M + '/tables/rows', dict(body, table='people'))
        vi = self.person('vi', (A, 'database', 'main', 'data'), (A, 'service', 'shop', 'data'))
        for body in ({'database': 'main'}, {'service': 'shop'}):
            self.assertEqual(self.ask(vi, 'POST', M + '/tables/rows', dict(body, table='people')).status_code, 200)
        self.refused(vi, 'POST', M + '/tables/list', {'database': 'notes'})
        self.refused(vi, 'POST', M + '/tables/list', {'service': 'blog'})
        self.refused(vi, 'POST', M + '/tables/list', {'service': 'blog', 'database': 'main'})            # both: goes by the one they may not see
        self.refused(vi, 'POST', M + '/tables/list', {})
        self.assertEqual(self.ask(self.owner, 'POST', M + '/tables/list', {'database': 'main'}).status_code, 200)
        with host.app.app_context(), security.database() as db:
            seen = [(r['target'], r['outcome']) for r in db.execute("SELECT target, outcome FROM security_audit WHERE action='database_viewed' AND account_id=(SELECT id FROM accounts WHERE username='vi')")]
        self.assertEqual(sorted(x for x in seen if x[1] == 'ok'), [('main', 'ok'), ('shop', 'ok')])

    def test_making_a_service(self):
        new = {'name': 'new', 'domain': 'new.example.com', 'repo_url': 'https://github.com/a/b'}
        cy = self.person('cy', (A, 'service', 'new', 'create'))
        self.refused(cy, 'POST', M + '/services', dict(new, name='other'))
        self.refused(cy, 'POST', M + '/services', dict(new, storage_root='/root'))
        self.refused(cy, 'POST', M + '/services', {'name': 'new', 'domain': 'new.example.com', 'github_repo': 'owner/private'})
        self.assertEqual(self.ask(cy, 'POST', M + '/services', new).status_code, 202)
        self.assertEqual(self.ask(cy, 'GET', M + '/settings').json['data']['domains'], ['example.com'])
        self.assertNotIn('ats_home', self.ask(cy, 'GET', M + '/settings').json['data'])
        self.assertEqual(self.ask(cy, 'GET', M + '/tunnels').json['data']['tunnels'], [{'id': 't1', 'name': 'main', 'default': True}])

    def test_jobs_are_seen_by_those_who_see_what_they_are_about(self):
        job = self.ask(self.owner, 'POST', M + '/backups', {'name': 'blog'}).json['data']['job_id']
        mine = self.ask(self.maya, 'POST', M + '/backups', {'name': 'shop'}).json['data']['job_id']
        self.assertEqual(self.ask(self.maya, 'GET', f'{M}/jobs/{job}').status_code, 404)
        got = self.ask(self.maya, 'GET', f'{M}/jobs/{mine}')
        self.assertEqual((got.status_code, 'top-secret' in got.get_data(as_text=True)), (200, False))
        self.assertEqual([j['name'] for j in self.ask(self.maya, 'GET', M + '/jobs').json['data']['jobs']], ['shop'])

    def test_no_shell_for_anyone_but_administrators(self):
        def mark(client):
            with client.session_transaction() as s:
                return s['auth_id']
        boss = self.person('boss', role='admin')
        with host.app.app_context():
            self.assertTrue(security.socket_authorized(mark(self.owner)))
            self.assertTrue(security.socket_authorized(mark(boss)))
            everything = self.person('all', ('*', 'service', '*', ' '.join(access.GROUPS)), ('*', 'database', '*', ' '.join(access.GROUPS)))
            self.assertFalse(security.socket_authorized(mark(everything)))
            self.assertFalse(security.socket_authorized(mark(self.maya)))
            self.assertFalse(security.socket_authorized(mark(boss)[2:] + 'x'))
        sio = host.socketio.test_client(host.app, flask_test_client=self.maya, namespace='/terminal')
        self.assertFalse(sio.is_connected('/terminal'))
        shell = host.socketio.test_client(host.app, flask_test_client=self.maya, namespace='/docker-shell', query_string='?container=x')
        self.assertFalse(shell.is_connected('/docker-shell'))
        with host.app.app_context():            # no longer an administrator: the open shell ends at its next check
            was = mark(boss)
            self.change(self.owner, 'PATCH', '/api/accounts/' + boss.id, {'role': 'user'})
            self.assertFalse(security.socket_authorized(was))



class Terminals(Case):
    """A limited shell, for the accounts and servers an administrator chose, and never any other shell."""

    def setUp(self):
        super().setUp()
        import limited_terminal
        self.lt, self.asked, self.works = limited_terminal, [], True

        def ask(server, action, account):
            self.asked.append((server, action, account['name']))
            if not self.works:
                raise limited_terminal.Unavailable('no room can be closed here')
            return {'user': 'ats-shell-x', 'made': True}
        p = patch.object(limited_terminal, 'ask', ask)
        p.start()
        self.addCleanup(p.stop)

    def mark(self, client):
        with client.session_transaction() as s:
            return s['auth_id']

    def may(self, client, server):
        with host.app.app_context():
            return bool(security.limited_terminal_of(self.mark(client), server))

    def test_off_until_given_and_only_on_that_server(self):
        everything = self.person('all', ('*', 'service', '*', ' '.join(access.GROUPS)), ('*', 'database', '*', ' '.join(access.GROUPS)))
        self.assertFalse(self.may(everything, A))
        self.assertEqual(self.asked, [])
        maya = self.person('maya', (A, 'terminal', '*', 'open'))
        self.assertEqual(self.asked, [(A, 'allow', 'maya')])
        self.assertTrue(self.may(maya, A))
        for other in ('*', '', None, 'c' * 32) + ((B,) if B != A else ()):
            self.assertFalse(self.may(maya, other), other)
        with host.app.app_context():
            self.assertFalse(security.socket_authorized(self.mark(maya)))           # the ordinary terminal stays shut
        self.assertEqual(self.ask(maya, 'GET', M + '/services/shop').status_code, 403)
        self.assertEqual(self.ask(maya, 'GET', M + '/services').json['data']['services'], [])

    def test_not_for_every_server_at_once(self):
        for bad in ({'server': '*', 'kind': 'terminal', 'name': '*', 'perms': ['open']}, {'server': A, 'kind': 'terminal', 'name': 'root', 'perms': ['open']}):
            r = self.change(self.owner, 'POST', '/api/accounts', {'username': 'maya', 'grants': [bad]})
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.asked, [])

    def test_a_server_that_cannot_make_one_gives_none(self):
        self.works = False
        r = self.change(self.owner, 'POST', '/api/accounts', {'username': 'maya', 'grants': [{'server': A, 'kind': 'terminal', 'name': '*', 'perms': ['open']}, {'server': A, 'kind': 'service', 'name': 'shop', 'perms': ['read']}]})
        self.assertEqual(r.status_code, 201)
        self.assertEqual([g['kind'] for g in r.json['account']['grants']], ['service'])
        self.assertEqual((r.json['terminal'][0]['ok'], r.json['terminal'][0]['error']), (False, 'no room can be closed here'))

    def test_taken_away_with_the_grant_the_account_and_a_new_role(self):
        for change, still in (({'grants': []}, False), ({'disabled': True}, False), ({'role': 'admin'}, False), (None, False)):
            maya = self.person('maya', (A, 'terminal', '*', 'open'))
            self.asked.clear()
            r = self.change(self.owner, 'PATCH' if change else 'DELETE', '/api/accounts/' + maya.id, change or {})
            self.assertEqual(r.status_code, 200, r.json)
            self.assertEqual(self.asked, [(A, 'forbid', 'maya')], change)
            self.assertEqual(self.may(maya, A), still)
            if change:
                self.change(self.owner, 'DELETE', '/api/accounts/' + maya.id)

    def test_nothing_is_asked_of_a_server_by_a_change_that_is_refused(self):
        maya = self.person('maya')
        self.asked.clear()
        given = {'grants': [{'server': A, 'kind': 'terminal', 'name': '*', 'perms': ['open']}]}
        for more in ({'username': '!'}, {'new_password': 'x'}, {'role': 'root'}):
            self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, dict(given, **more)).status_code, 400)
        self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, given, 'wrong').status_code, 403)
        self.assertEqual(self.change(maya, 'PATCH', '/api/accounts/' + maya.id, given, maya.password).status_code, 403)
        self.assertEqual(self.asked, [])

    def test_a_key_never_has_it(self):
        with host.app.app_context():
            maya = self.person('maya', (A, 'terminal', '*', 'open'), api=True)
            with security.database() as db:
                account = accounts.get(db, maya.id)
            key = {'id': 'k', 'name': 'k', 'modes': {k: 'allow' for k in access.GROUPS}, 'scope': None}
            self.assertTrue(access.Who(account).terminal(A))
            self.assertFalse(access.Who(account, via='api', key=key).terminal(A))
            self.assertFalse(access.Who(account, via='api', key=key).on(A))

    def opened(self, client, query):
        """What a socket of this person leads to: the arguments for the shell, or None when it is refused."""
        import remote_terminal
        got = []

        def remote(socketio, sessions, sid, server, auth_id, **more):
            got.append(dict(more, server=server))

        def local(server, account):
            got.append({'server': server, 'target': 'limited', 'account': self.lt.account_of(account)})
            raise self.lt.Unavailable('only looking')
        with patch.object(remote_terminal, 'attach', remote), patch.object(self.lt, 'local_command', local), patch('pty.fork', side_effect=AssertionError('a shell on the server')):
            sio = host.socketio.test_client(host.app, flask_test_client=client, namespace='/terminal', query_string=query)
            if sio.is_connected('/terminal'):
                sio.disconnect('/terminal')
        return got[0] if got else None

    def test_asking_for_another_shell_gives_the_limited_one_or_none(self):
        maya = self.person('maya', (A, 'terminal', '*', 'open'))
        base = f'?server={A}' if MODE == 'control' else '?x=1'
        for more in ('', '&target=shell', '&target=ai&name=ai-claude-00000001', '&target=docker&container=x', '&account=owner', '&target=limited&account=owner'):
            got = self.opened(maya, base + more)
            self.assertEqual((got['server'], got['target'], got['account']), (A, 'limited', {'id': maya.id, 'name': 'maya'}), more)
            self.assertIsNone(got.get('name') or got.get('container'))
        if MODE == 'control':
            self.assertIsNone(self.opened(maya, f'?server={B}'))
            self.assertIsNone(self.opened(maya, ''))
        self.assertIsNone(self.opened(self.person('ben', ('*', 'service', '*', 'read')), base))
        shell = host.socketio.test_client(host.app, flask_test_client=maya, namespace='/docker-shell', query_string=base + '&container=x')
        self.assertFalse(shell.is_connected('/docker-shell'))

    def test_the_log_says_who_where_and_how_long_and_not_what(self):
        maya = self.person('maya', (A, 'terminal', '*', 'open'))
        self.opened(maya, f'?server={A}' if MODE == 'control' else '?x=1')
        rows = [r for r in self.log() if r['action'].startswith('terminal_')]
        self.assertEqual({r['action'] for r in rows}, {'terminal_opened', 'terminal_closed'})
        for r in rows:
            self.assertEqual(r['actor'], 'maya')
            self.assertIn('limited', r['detail'])


class Managing(Case):
    def test_only_administrators_manage_accounts_and_only_with_their_password(self):
        maya = self.person('maya', ('*', 'service', '*', ' '.join(access.GROUPS)))
        for method, path in (('GET', '/api/accounts'), ('POST', '/api/accounts'), ('PATCH', '/api/accounts/' + maya.id), ('DELETE', '/api/accounts/owner')):
            self.assertEqual(self.change(maya, method, path, {'role': 'admin'}, maya.password).status_code, 403)
        self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'role': 'admin'}, 'wrong').status_code, 403)
        self.assertEqual(self.owner.patch('/api/accounts/' + maya.id, json={'role': 'admin', 'password': PASSWORD}).status_code, 403)       # no CSRF token
        self.assertEqual(self.ask(maya, 'GET', '/api/docker/containers').status_code, 403)

    def test_taking_access_away_works_at_once(self):
        maya = self.person('maya', (A, 'service', 'shop', 'read'))
        self.assertEqual(self.ask(maya, 'GET', M + '/services/shop').status_code, 200)
        self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'grants': []}).status_code, 200)
        self.assertEqual(self.ask(maya, 'GET', M + '/services/shop').status_code, 403)
        self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'disabled': True})
        self.assertEqual(self.ask(maya, 'GET', M + '/services/shop').status_code, 401)
        self.sign_in('maya', maya.password, 403)
        self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'disabled': False})
        self.assertEqual(self.ask(maya, 'GET', M + '/services/shop').status_code, 401)            # turned on again: sign in again
        again = self.sign_in('maya', maya.password)
        self.assertEqual(self.change(self.owner, 'DELETE', '/api/accounts/' + maya.id).status_code, 200)
        self.assertEqual(self.ask(again, 'GET', M + '/services/shop').status_code, 401)
        self.sign_in('maya', maya.password, 401)

    def test_a_trusted_device_of_a_removed_account_does_not_come_back(self):
        maya = self.person('maya')
        did = maya.get('/api/settings').json['current_device_id']
        self.assertEqual(self.change(maya, 'POST', f'/api/settings/devices/{did}/trust', password=maya.password).status_code, 200)
        self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'new_password': 'another password'})
        self.assertEqual(maya.get('/api/settings').status_code, 401)

    def test_the_owner_cannot_be_locked_out(self):
        boss = self.person('boss', role='admin')
        for body in ({'disabled': True}, {'role': 'user'}, {'new_password': 'taken over now'}, {'grants': []}, {'username': 'x'}, {'name': 'x'}):
            r = self.change(boss, 'PATCH', '/api/accounts/owner', body, boss.password)
            self.assertEqual(r.status_code, 400, body)
        self.assertEqual(self.change(boss, 'DELETE', '/api/accounts/owner', password=boss.password).status_code, 400)
        self.assertEqual(self.change(boss, 'PATCH', '/api/accounts/' + boss.id, {'role': 'user'}, boss.password).status_code, 400)
        self.assertEqual(self.owner.get('/api/settings').status_code, 200)

    def test_own_devices_and_own_password_only(self):
        maya, sam = self.person('maya'), self.person('sam')
        theirs = sam.get('/api/settings').json['current_device_id']
        self.assertEqual({d['account'] for d in maya.get('/api/settings/devices').json['devices']}, {'maya'})
        self.assertNotIn('sam', maya.get('/api/settings/devices').get_data(as_text=True))
        self.assertEqual(self.change(maya, 'POST', f'/api/settings/devices/{theirs}/revoke', password=maya.password).status_code, 404)
        self.assertEqual(self.change(maya, 'POST', '/api/settings/password', {'new_password': 'a new password'}, PASSWORD).status_code, 403)     # the owner's is not hers
        self.assertEqual(self.change(maya, 'POST', '/api/settings/password', {'new_password': 'a new password'}, maya.password).status_code, 200)
        self.assertEqual((sam.get('/api/settings').status_code, self.owner.get('/api/settings').status_code), (200, 200))
        self.assertEqual(self.change(maya, 'POST', '/api/settings/logout-others', password='a new password').status_code, 200)
        self.assertEqual((sam.get('/api/settings').status_code, self.owner.get('/api/settings').status_code), (200, 200))
        self.assertGreaterEqual(len(self.owner.get('/api/settings/devices').json['devices']), 3)

    def test_grants_are_checked(self):
        maya = self.person('maya')
        for bad in ('x', [{}], [{'server': A, 'kind': 'docker', 'name': 'x', 'perms': ['read']}], [{'server': '../x', 'kind': 'service', 'name': 'x', 'perms': ['read']}],
                    [{'server': A, 'kind': 'service', 'name': 'a/b', 'perms': ['read']}], [{'server': A, 'kind': 'service', 'name': 'x', 'perms': ['root']}],
                    [{'server': A, 'kind': 'service', 'name': 'x', 'perms': []}], [{'server': A, 'kind': 'service', 'name': 'x', 'perms': ['read'], 'admin': 1}]):
            self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'grants': bad}).status_code, 400, bad)
        r = self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'grants': [{'server': A, 'kind': 'service', 'name': 'x', 'perms': ['deploy']}]})
        self.assertEqual(r.json['account']['grants'][0]['perms'], ['deploy', 'read'])
        self.assertEqual(self.change(self.owner, 'POST', '/api/accounts', {'username': 'MAYA'}).status_code, 400)


class TheLog(Case):
    def test_who_did_what_and_how_it_ended(self):
        maya = self.person('maya', (A, 'service', 'shop', 'read control'))
        self.ask(maya, 'POST', M + '/services/shop/action', {'action': 'restart'})
        self.ask(maya, 'POST', M + '/services/blog/action', {'action': 'restart'})
        self.ask(maya, 'POST', M + '/services/blog/action', {'action': 'restart'})
        good, bad = self.log(target='shop')[0], self.log(outcome='denied')
        self.assertEqual((good['action'], good['actor'], good['actor_kind'], good['via'], good['outcome'], good['status'], good['target']),
                         ('service_restart', 'maya', 'person', 'web', 'ok', 200, 'shop'))
        self.assertIsInstance(good['ms'], int)
        if MODE == 'control':
            self.assertEqual((good['server'], good['server_id']), ('Alpha', A))
        self.assertEqual([(e['action'], e['target']) for e in bad], [('service_restart', 'blog')])       # the same refusal is written once a minute
        self.assertIn('Your account may not', bad[0]['error'])
        self.assertEqual([e['actor'] for e in self.log(search='restart shop')], ['maya'])
        self.assertEqual(self.log(search='100%'), [])
        self.assertTrue(self.log(action='account_created'))

    def test_nothing_goes_by_unnamed_and_no_content_is_written(self):
        self.ask(self.owner, 'POST', M + '/services/shop/logs/clear', {'source': 'stdout'})
        self.ask(self.owner, 'PATCH', M + '/services/shop', {'env': {'KEY': 'env-value-in-the-request'}})
        self.ask(self.owner, 'PUT', M + '/cloudflare/dns', {'token': 'cloudflare-token-in-the-request'})
        actions = {e['action'] for e in self.log()}
        self.assertTrue({'manage_service_logs_clear', 'service_edited', 'dns_token_saved'} <= actions, actions)
        text = json.dumps(self.log())
        for secret in ('env-value', 'cloudflare-token', PASSWORD):
            self.assertNotIn(secret, text)

    def test_ats_is_told_who_asked(self):
        maya = self.person('maya', (A, 'service', 'shop', 'control'))
        self.ask(maya, 'POST', M + '/services/shop/action', {'action': 'restart'})
        self.ask(maya, 'POST', M + '/backups', {'name': 'shop'})
        for op in ('services.action', 'backups.create'):
            call = next(c for c in self.calls() if c['op'] == op)
            self.assertEqual(call['args']['_actor'], {'kind': 'person', 'name': 'maya', 'via': 'web'})
        r = self.ask(maya, 'POST', M + '/services/shop/action', {'action': 'restart', '_actor': {'kind': 'system', 'name': 'x', 'via': ''}})
        self.assertEqual(r.status_code, 400)

    def test_everyone_sees_their_own_and_what_happened_to_their_services(self):
        maya = self.person('maya', (A, 'service', 'shop', 'read control'))
        self.ask(maya, 'POST', M + '/services/shop/action', {'action': 'stop'})
        self.ask(self.owner, 'POST', M + '/services/shop/action', {'action': 'start'})
        self.assertEqual({e['actor'] for e in maya.get('/api/log').json['data']['entries']}, {'maya'})
        self.assertEqual(maya.get('/api/log?account=owner').json['data']['entries'], [])
        entries = self.ask(maya, 'GET', M + '/log').json['data']['entries']
        self.assertEqual([(e['op'], e['target']) for e in entries], [('services.action', 'shop'), ('services.get', 'shop')])
        self.assertEqual(entries[1]['steps'], [{'op': 'DEPLOY_START', 'target': 'shop'}])
        self.assertEqual(len(self.ask(self.owner, 'GET', M + '/log').json['data']['entries']), 6)
        for method, path, body in (('PUT', '/api/log/settings', {'keep_days': 1}), ('POST', '/api/log/clear', {'days': 0}), ('POST', M + '/log/clear', {'days': 0}), ('PUT', M + '/log/settings', {'keep_days': 1})):
            self.assertEqual(self.ask(maya, method, path, body).status_code, 403)

    def test_clearing_the_log_is_in_the_log(self):
        self.assertEqual(self.change(self.owner, 'POST', '/api/log/clear', {'days': 0}, 'wrong').status_code, 403)
        self.assertEqual(self.change(self.owner, 'POST', '/api/log/clear', {'days': 0}).status_code, 200)
        self.assertEqual([e['action'] for e in self.log()], ['log_cleared'])
        self.assertEqual(self.change(self.owner, 'PUT', '/api/log/settings', {'keep_days': 30}, None).json['data']['keep_days'], 30)
        self.assertEqual(self.change(self.owner, 'PUT', '/api/log/settings', {'keep_days': 0}, None).status_code, 400)
        self.change(self.owner, 'PUT', '/api/log/settings', {'keep_days': 365}, None)

    def test_pages_and_filters(self):
        for _ in range(3):
            self.ask(self.owner, 'POST', M + '/services/shop/action', {'action': 'restart'})
        first = self.owner.get('/api/log?limit=2&action=service_restart').json['data']
        self.assertEqual((len(first['entries']), first['more']), (2, True))
        rest = self.owner.get(f"/api/log?limit=2&action=service_restart&before={first['entries'][-1]['id']}").json['data']
        self.assertEqual((len(rest['entries']), rest['more']), (1, False))
        for bad in ('limit=0', 'limit=x', 'before=x', 'since=x', 'outcome=x'):
            self.assertEqual(self.owner.get('/api/log?' + bad).status_code, 400, bad)
        self.assertEqual(self.log(since=time.time() + 60), [])


class Pages(Case):
    def me(self, client):
        page = client.get('/').get_data(as_text=True)
        return page, json.loads(re.search(r'window\.ATS_ME = (.*);</script>', page)[1])

    def test_the_page_knows_whose_it_is(self):
        page, me = self.me(self.owner)
        self.assertTrue(me['admin'])
        self.assertNotIn('<body class="limited"', page)
        page, me = self.me(self.person('maya', (A, 'service', 'shop', 'read control')))
        self.assertIn('<body class="limited"', page)
        self.assertEqual((me['admin'], me['username'], me['grants']), (False, 'maya', [{'server': A, 'kind': 'service', 'name': 'shop', 'perms': ['control', 'read']}]))
        for button in ('data-tab="terminal"', 'data-tab="docker"', 'data-tab="ai"', 'data-settings="people"', 'data-settings="servers"', 'data-act-pane="tables"'):
            self.assertIn('data-admin ' + button if button.startswith(('data-tab', 'data-settings')) else button + ' data-admin', page)

    def test_a_name_cannot_put_code_in_the_page(self):
        maya = self.person('maya')
        name = '</script><script>alert(1)</script>'
        self.assertEqual(self.change(self.owner, 'PATCH', '/api/accounts/' + maya.id, {'name': name}).status_code, 200)
        page, me = self.me(maya)
        self.assertEqual(me['name'], name)
        self.assertNotIn('<script>alert(1)', page)

    def test_every_script_and_style_on_the_page_exists(self):
        page, _ = self.me(self.owner)
        for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
            with self.owner.get(path) as r:
                self.assertEqual(r.status_code, 200, path)


class Rules(unittest.TestCase):
    def test_a_new_endpoint_is_for_administrators_until_someone_says_otherwise(self):
        self.assertEqual(access.rule('something.brand_new', 'GET'), access.ADMIN)
        with self.assertRaises(ValueError):
            access.declare('something.brand_new', access.SERVER)

    def test_every_declared_endpoint_exists(self):
        known = {r.endpoint for r in host.app.url_map.iter_rules()}
        self.assertEqual({e for e, _ in access.POLICY} - known, set())

    def test_hide(self):
        self.assertEqual(access.hide({'a': [{'env': {'K': 'v', 'E': ''}}], 'cf_token': 'x', 'webhook_secret': '', 'url': 'postgres://u:p@h/d', 'shown_once': {'x': 1}, 'rotate_secret': True}),
                         {'a': [{'env': {'K': access.HIDDEN, 'E': ''}}], 'cf_token': access.HIDDEN, 'webhook_secret': '', 'url': 'postgres://***@h/d', 'shown_once': access.HIDDEN, 'rotate_secret': True})


if __name__ == '__main__':
    unittest.main()
