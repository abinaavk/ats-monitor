"""GitHub connection (device flow), the repository picker and private-repository deploys.

Everything talks to tests/fake_github.py on 127.0.0.1; real GitHub is never contacted. The Monitor app is a minimal Flask app with the
real security layer (sign-in, CSRF) so the routes are exercised exactly as they are behind the login.
"""
import json
import os
from pathlib import Path
import shlex
import socket
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from flask import Flask  # noqa: E402
import fake_github  # noqa: E402
import github_api  # noqa: E402
import manage_api  # noqa: E402
import security  # noqa: E402
import test_manage_api  # noqa: E402
import test_servers  # noqa: E402

H = {'X-Requested-With': 'ats-monitor'}
TOKEN, CLIENT = fake_github.TOKEN, fake_github.CLIENT_ID


class Clock:
    def __init__(self):
        self.offset = 0.0

    def __call__(self):
        return self._real() + self.offset

    _real = staticmethod(time.time)


class GithubBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.gh = fake_github.FakeGitHub()
        self.addCleanup(self.gh.close)
        self.clock = Clock()
        stub = self.root / 'ats_stub.py'
        stub.write_text(test_manage_api.STUB)
        self.record = self.root / 'record.jsonl'
        env = patch.dict(os.environ, {'ATS_COOKIE_SECURE': 'false', 'ATS_CLI': '%s %s' % (shlex.quote(sys.executable), shlex.quote(str(stub))),
                                      'ATS_MONITOR_JOBS_DIR': str(self.root / 'jobs'), 'STUB_RECORD': str(self.record), 'STUB_MODE': 'ok'})
        env.start()
        self.addCleanup(env.stop)
        for target, value in ((github_api, ('GITHUB', self.gh.url)), (github_api, ('GITHUB_API', self.gh.url))):
            p = patch.object(target, value[0], value[1])
            p.start()
            self.addCleanup(p.stop)
        c = patch.object(time, 'time', self.clock)
        c.start()
        self.addCleanup(c.stop)
        github_api._cache.clear()
        manage_api._procs.clear()
        self.app = Flask(__name__, template_folder=str(HERE.parent / 'templates'))
        self.app.config.update(TESTING=True, ATS_SECURITY_DB=str(self.root / 'security.sqlite3'))
        security.init_app(self.app, 'password')
        self.app.register_blueprint(github_api.bp)
        self.app.register_blueprint(manage_api.bp)
        self.c = self.app.test_client()
        self.c.get('/login')
        with self.c.session_transaction() as s:
            csrf = s['login_csrf']
        self.assertEqual(self.c.post('/login', data={'password': 'password', 'csrf_token': csrf}).status_code, 302)

    def tearDown(self):
        for process in list(manage_api._procs.values()):          # detached deploy jobs the test started: never leave one running
            try:
                process.wait(timeout=10)
            except Exception:
                process.kill()
        manage_api._procs.clear()

    # helpers
    def get(self, path, **kw):
        return self.c.get('/api/github' + path, **kw)

    def put(self, path, body, headers=H):
        return self.c.put('/api/github' + path, json=body, headers=headers)

    def post(self, path, body=None, headers=H):
        return self.c.post('/api/github' + path, json=body or {}, headers=headers)

    def data(self, response, status=200):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        return response.get_json()['data'] if status == 200 else response.get_json()

    def connect(self):
        self.data(self.put('/client', {'client_id': CLIENT}))
        self.data(self.post('/connect'))
        self.gh.poll_script[:] = ['token']
        self.clock.offset += 10
        self.assertEqual(self.data(self.post('/poll'))['status'], 'connected')

    def stored(self):
        with sqlite3.connect(self.root / 'security.sqlite3') as db:
            row = db.execute("SELECT value FROM security_meta WHERE key='github'").fetchone()
        return json.loads(row[0]) if row else {}

    def audit(self):
        with sqlite3.connect(self.root / 'security.sqlite3') as db:
            return [(a, d) for a, d in db.execute('SELECT action,detail FROM security_audit ORDER BY id')]

    def private_repo(self, name='octo-user/secret-app'):
        return self.gh.repo(name, private=True)


class ConnectionTests(GithubBase):
    def test_a_fresh_monitor_is_not_connected(self):
        self.assertEqual(self.data(self.get('/status')), {'client_id': None, 'connected': False, 'login': None, 'connected_at': None, 'pending': None})

    def test_the_client_id_is_validated_and_changing_it_drops_the_old_connection(self):
        for bad in (5, None, '', 'short', 'has space ' * 3, 'x' * 65, ['a' * 20], 'bad/slash/chars!!'):
            self.assertEqual(self.put('/client', {'client_id': bad}).status_code, 400, repr(bad))
        self.assertEqual(self.put('/client', {'client_id': CLIENT, 'secret': 'x'}).status_code, 400)
        self.connect()
        self.assertEqual(self.data(self.put('/client', {'client_id': CLIENT}))['connected'], True)             # same app: stays connected
        status = self.data(self.put('/client', {'client_id': 'Iv1.another000000002'}))
        self.assertEqual((status['client_id'], status['connected']), ('Iv1.another000000002', False))
        self.assertNotIn('token', self.stored())

    def test_connecting_needs_a_client_id_and_explains_the_two_common_setup_mistakes(self):
        self.assertIn('client ID first', self.data(self.post('/connect'), 400)['error'])
        self.data(self.put('/client', {'client_id': CLIENT}))
        self.gh.device_error = 'device_flow_disabled'
        self.assertIn('Enable Device Flow', self.data(self.post('/connect'), 400)['error'])
        self.gh.device_error = None
        self.gh.client_id = 'Iv1.somethingelse0000'
        self.assertIn('does not recognise that client ID', self.data(self.post('/connect'), 400)['error'])

    def test_the_sign_in_flow_end_to_end_and_the_token_never_leaves_the_server(self):
        self.data(self.put('/client', {'client_id': CLIENT}))
        started = self.data(self.post('/connect'))
        self.assertEqual((started['user_code'], started['verification_uri'], started['interval']), ('WXYZ-1234', 'https://github.com/login/device', 5))
        self.assertNotIn('device_code', json.dumps(started))
        self.assertEqual(self.data(self.get('/status'))['pending']['user_code'], 'WXYZ-1234')       # a reloaded page can resume
        bodies = []
        self.gh.poll_script[:] = ['pending', 'slow_down', 'token']
        self.assertEqual(self.data(self.post('/poll')), {'status': 'pending', 'interval': 5})         # too early (even the first poll): GitHub is not asked
        self.assertEqual(self.gh.calls('/login/oauth/access_token'), [])
        for expect in ('pending', 'pending', 'connected'):
            self.clock.offset += 31
            answer = self.data(self.post('/poll'))
            bodies.append(json.dumps(answer))
            self.assertEqual(answer['status'], expect)
        self.assertEqual(self.data(self.get('/status'))['login'], 'octo-user')
        self.assertEqual(self.data(self.post('/poll', headers=H), 400)['error'], 'No GitHub sign-in is in progress')
        everything = json.dumps([self.data(self.get('/status')), bodies, self.audit()])
        self.assertNotIn(TOKEN, everything)
        self.assertEqual(self.stored()['token'], TOKEN)
        self.assertEqual(os.stat(self.root / 'security.sqlite3').st_mode & 0o777, 0o600)
        self.assertIn(('github_connected', 'octo-user'), self.audit())
        self.assertTrue(all(call[2] is None for call in self.gh.calls('/login')))                       # the OAuth endpoints get no bearer token

    def test_slow_down_raises_the_interval_and_polling_early_never_reaches_github(self):
        self.data(self.put('/client', {'client_id': CLIENT}))
        self.data(self.post('/connect'))
        self.gh.poll_script[:] = ['slow_down']
        self.clock.offset += 6
        self.assertEqual(self.data(self.post('/poll'))['interval'], 10)
        seen = len(self.gh.calls('/login/oauth/access_token'))
        self.clock.offset += 7                                                                          # 7 s < the new 10 s interval
        self.assertEqual(self.data(self.post('/poll'))['status'], 'pending')
        self.assertEqual(len(self.gh.calls('/login/oauth/access_token')), seen)

    def test_expired_and_denied_sign_ins_end_cleanly(self):
        self.data(self.put('/client', {'client_id': CLIENT}))
        for script, expected in (('expired', 'expired'), ('denied', 'denied')):
            self.data(self.post('/connect'))
            self.gh.poll_script[:] = [script]
            self.clock.offset += 10
            self.assertEqual(self.data(self.post('/poll'))['status'], expected)
            self.assertIsNone(self.data(self.get('/status'))['pending'])
        self.gh.expires_in = 60
        self.data(self.post('/connect'))
        self.clock.offset += 120                                                                         # past expires_in
        self.assertEqual(self.data(self.post('/poll'))['status'], 'expired')
        self.assertFalse(self.data(self.get('/status'))['connected'])

    def test_a_link_that_is_not_on_github_is_never_shown(self):
        self.gh.verification_uri = 'https://evil.example/phish'
        self.data(self.put('/client', {'client_id': CLIENT}))
        self.assertEqual(self.data(self.post('/connect'))['verification_uri'], 'https://github.com/login/device')

    def test_disconnect_forgets_the_token_but_keeps_the_client_id(self):
        self.connect()
        status = self.data(self.c.delete('/api/github/connection', headers=H))
        self.assertEqual((status['connected'], status['client_id'], status['login']), (False, CLIENT, None))
        self.assertNotIn(TOKEN, json.dumps(self.stored()))
        self.assertIn(('github_disconnected', 'octo-user'), self.audit())
        self.assertEqual(self.data(self.get('/repos'), 409)['code'], 'not_connected')

    def test_an_unreachable_github_is_a_clear_error(self):
        self.data(self.put('/client', {'client_id': CLIENT}))
        with socket.socket() as probe:                                                                   # a port that was free a moment ago: nothing listens
            probe.bind(('127.0.0.1', 0))
            closed = probe.getsockname()[1]
        with patch.object(github_api, 'GITHUB', 'http://127.0.0.1:%d' % closed):
            error = self.data(self.post('/connect'), 502)
        self.assertEqual(error['code'], 'unreachable')
        self.assertIn('Cannot reach GitHub', error['error'])


class AccessControlTests(GithubBase):
    def test_every_route_refuses_anonymous_requests_and_never_calls_github(self):
        anon = self.app.test_client()
        for method, path in (('get', '/status'), ('put', '/client'), ('post', '/connect'), ('post', '/poll'), ('delete', '/connection'), ('get', '/repos'), ('get', '/branches?repo=a/b')):
            r = getattr(anon, method)('/api/github' + path, headers=H) if method == 'get' else getattr(anon, method)('/api/github' + path, json={}, headers=H)
            self.assertIn(r.status_code, (302, 401), path)
        self.assertEqual(self.gh.requests, [])

    def test_every_change_needs_the_csrf_header(self):
        self.connect()
        before = len(self.gh.requests)
        for method, path, body in (('put', '/client', {'client_id': CLIENT}), ('post', '/connect', {}), ('post', '/poll', {}), ('delete', '/connection', None)):
            for headers in ({}, {'X-Requested-With': 'XMLHttpRequest'}):
                r = getattr(self.c, method)('/api/github' + path, json=body, headers=headers)
                self.assertEqual(r.status_code, 403, (method, path))
        self.assertEqual(len(self.gh.requests), before)
        self.assertTrue(self.data(self.get('/status'))['connected'])                                     # nothing was disconnected

    def test_a_cross_site_request_is_refused_even_with_the_header(self):
        r = self.c.delete('/api/github/connection', headers=dict(H, **{'Sec-Fetch-Site': 'cross-site'}))
        self.assertEqual(r.status_code, 403)

    def test_junk_input_is_rejected(self):
        self.connect()
        self.assertEqual(self.get('/repos?q=a&evil=1').status_code, 400)
        self.assertEqual(self.get('/branches?repo=a/b&x=1').status_code, 400)
        self.assertEqual(self.post('/connect', {'x': 1}).status_code, 400)
        self.assertEqual(self.c.put('/api/github/client', data='[1,2]', headers=H).status_code, 400)
        self.assertEqual(self.c.put('/api/github/client', data=json.dumps({'client_id': 'a' * 20, 'pad': 'x' * 5000}), headers=H).status_code, 413)


class RepositoryTests(GithubBase):
    def test_repos_need_a_connection(self):
        self.assertEqual(self.data(self.get('/repos'), 409)['code'], 'not_connected')
        self.assertEqual(self.gh.requests, [])

    def test_lists_repositories_with_only_what_the_picker_needs(self):
        self.gh.repo('octo-user/api', private=False, description='the API', default_branch='trunk')
        self.private_repo()
        self.gh.repo('octo-user/old', archived=True)
        self.gh.repo('octo-user/broken', disabled=True)
        self.connect()
        result = self.data(self.get('/repos'))
        self.assertEqual([r['full_name'] for r in result['repos']], ['octo-user/api', 'octo-user/secret-app', 'octo-user/old'])
        api, secret, old = result['repos']
        self.assertEqual((api['default_branch'], api['private'], secret['private'], old['archived']), ('trunk', False, True, True))
        self.assertEqual((result['total'], result['truncated'], result['login']), (3, False, 'octo-user'))
        self.assertNotIn(TOKEN, json.dumps(result))
        self.assertTrue(all(set(r) == {'full_name', 'private', 'default_branch', 'description', 'pushed_at', 'language', 'fork', 'archived'} for r in result['repos']))

    def test_search_pagination_cap_and_cache(self):
        for i in range(250):
            self.gh.repo('octo-user/repo-%03d' % i, description='machine learning' if i % 50 == 0 else '')
        self.connect()
        first = self.data(self.get('/repos'))
        self.assertEqual((len(first['repos']), first['total']), (100, 250))                              # capped for the page, total is honest
        pages = len(self.gh.calls('/user/repos'))
        self.assertEqual(pages, 3)
        self.assertEqual(self.data(self.get('/repos?q=REPO-24'))['total'], 10)                           # case-insensitive, on name
        self.assertEqual(self.data(self.get('/repos?q=machine'))['total'], 5)                            # and on description
        self.assertEqual(len(self.gh.calls('/user/repos')), pages)                                       # served from the cache

    def test_more_than_the_page_cap_is_reported_as_truncated(self):
        self.gh.repos = [dict(full_name='o/r%d' % i, private=False, default_branch='main', description='', pushed_at=None, language=None, fork=False, archived=False, disabled=False) for i in range(1005)]
        self.connect()
        result = self.data(self.get('/repos'))
        self.assertTrue(result['truncated'])
        self.assertEqual(len(self.gh.calls('/user/repos')), github_api.MAX_PAGES)

    def test_a_revoked_token_is_forgotten_and_the_user_is_told_to_reconnect(self):
        self.gh.repo('octo-user/api')
        self.connect()
        self.gh.revoked = True
        error = self.data(self.get('/repos'), 409)
        self.assertEqual(error['code'], 'not_connected')
        self.assertIn('Connect again', error['error'])
        self.assertFalse(self.data(self.get('/status'))['connected'])
        self.assertNotIn('token', self.stored())

    def test_branches_are_listed_for_a_valid_repository_only(self):
        self.gh.repo('octo-user/api', default_branch='main')
        self.gh.branches['octo-user/api'] = ['main', 'develop', 'release/1.0']
        self.connect()
        self.assertEqual(self.data(self.get('/branches?repo=octo-user/api')), {'branches': ['main', 'develop', 'release/1.0']})
        before = len(self.gh.requests)
        for bad in ('', '../etc/passwd', 'a/b/c', 'a b/c', '/x', 'x/', 'a/b?x=1', 'a/b#frag', 'a/..%2f..'):
            self.assertEqual(self.get('/branches', query_string={'repo': bad}).status_code, 400, repr(bad))
        self.assertEqual(len(self.gh.requests), before)                                                  # nothing malformed ever reaches GitHub
        self.assertEqual(self.data(self.get('/branches?repo=octo-user/missing'), 404)['code'], 'notfound')

    def test_a_redirect_is_never_followed_so_the_token_cannot_be_forwarded(self):
        self.gh.repo('octo-user/api')
        self.connect()
        self.gh.api_redirect = '/repos/octo-user/api'
        error = self.data(self.get('/branches?repo=octo-user/api'), 404)
        self.assertIn('moved or been renamed', error['error'])
        self.assertEqual([c for c in self.gh.requests if c[1].startswith('/stolen')], [])


class PrivateDeployTests(GithubBase):
    def deployed(self, wait=15):
        deadline = time.time() + wait
        while time.time() < deadline:
            if self.record.exists():
                lines = [json.loads(x) for x in self.record.read_text().splitlines() if x.strip()]
                hit = [json.loads(c['stdin']) for c in lines if c['argv'][1] in ('services.deploy', 'services.redeploy')]
                if hit:
                    return hit
            time.sleep(0.1)
        return []

    def deploy_body(self, **extra):
        return dict({'name': 'web', 'domain': 'web.example.com', 'runtime': 'node'}, **extra)

    def test_a_private_repository_is_sent_without_any_token_and_the_hint_never_reaches_ats(self):
        self.private_repo()
        self.connect()
        r = self.c.post('/api/manage/services', json=self.deploy_body(repo_url='https://github.com/octo-user/secret-app.git', github_repo='octo-user/secret-app'), headers=H)
        self.assertEqual(r.status_code, 202, r.get_data(as_text=True))
        (sent,) = self.deployed()
        self.assertEqual(sent['repo_url'], 'https://github.com/octo-user/secret-app.git')      # gh on the server does the cloning
        self.assertNotIn(TOKEN, json.dumps(sent))
        self.assertNotIn('github_repo', sent)
        self.assertNotIn(TOKEN, r.get_data(as_text=True))                                                # the browser never learns the token

    def test_a_public_repository_never_gets_a_token(self):
        self.gh.repo('octo-user/open')
        self.connect()
        r = self.c.post('/api/manage/services', json=self.deploy_body(repo_url='https://github.com/octo-user/open', github_repo='octo-user/open'), headers=H)
        self.assertEqual(r.status_code, 202)
        (sent,) = self.deployed()
        self.assertEqual(sent['repo_url'], 'https://github.com/octo-user/open.git')
        self.assertNotIn(TOKEN, json.dumps(sent))

    def test_redeploy_resolves_the_hint_too(self):
        self.private_repo()
        self.connect()
        r = self.c.post('/api/manage/services/web/redeploy', json={'repo_url': 'https://github.com/octo-user/secret-app.git', 'github_repo': 'octo-user/secret-app', 'branch': 'main'}, headers=H)
        self.assertEqual(r.status_code, 202, r.get_data(as_text=True))
        (sent,) = self.deployed()
        self.assertEqual((sent['repo_url'], sent['branch']), ('https://github.com/octo-user/secret-app.git', 'main'))

    def test_the_hint_cannot_be_used_to_attach_the_token_to_another_repository_or_host(self):
        self.private_repo()
        self.gh.repo('octo-user/other')
        self.connect()
        for url, hint in (('https://github.com/octo-user/other.git', 'octo-user/secret-app'),               # token for A, URL of B
                          ('https://evil.example/octo-user/secret-app.git', 'octo-user/secret-app'),         # right repo, wrong host
                          ('http://github.com/octo-user/secret-app.git', 'octo-user/secret-app'),            # plain http
                          ('https://github.com.evil.example/octo-user/secret-app.git', 'octo-user/secret-app'),
                          ('https://other@github.com/octo-user/secret-app.git', 'octo-user/secret-app'),     # someone else's credentials in the URL
                          ('git@github.com:octo-user/secret-app.git', 'octo-user/secret-app'),
                          ('https://github.com/octo-user/secret-app.git', '../../etc'), ('https://github.com/octo-user/secret-app.git', None)):
            r = self.c.post('/api/manage/services', json=self.deploy_body(repo_url=url, github_repo=hint), headers=H)
            self.assertEqual(r.status_code, 400, (url, hint, r.get_data(as_text=True)))
        self.assertEqual(self.deployed(wait=1), [])                                                       # nothing was ever sent to ATS

    def test_an_unreadable_or_unconnected_repository_stops_the_deploy_with_a_reason(self):
        self.private_repo()
        body = self.deploy_body(repo_url='https://github.com/octo-user/secret-app.git', github_repo='octo-user/secret-app')
        r = self.c.post('/api/manage/services', json=body, headers=H)
        self.assertEqual(r.status_code, 409)                                                              # not connected yet
        self.assertIn('not connected', r.get_json()['error'])
        self.connect()
        missing = self.deploy_body(repo_url='https://github.com/octo-user/ghost.git', github_repo='octo-user/ghost')
        r = self.c.post('/api/manage/services', json=missing, headers=H)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.deployed(wait=1), [])

    def test_a_deploy_without_the_hint_is_untouched_and_never_calls_github(self):
        r = self.c.post('/api/manage/services', json=self.deploy_body(repo_url='https://TOKEN123@github.com/o/r.git'), headers=H)
        self.assertEqual(r.status_code, 202)
        (sent,) = self.deployed()
        self.assertEqual(sent['repo_url'], 'https://TOKEN123@github.com/o/r.git')
        self.assertEqual(self.gh.requests, [])

    def test_apply_to_body_only_touches_the_hint(self):
        self.private_repo()
        self.connect()
        with self.app.app_context():
            plain = {'repo_url': 'x', 'branch': 'main'}
            self.assertIs(github_api.apply_to_body(plain), plain)
            body = {'repo_url': 'https://github.com/octo-user/secret-app.git', 'github_repo': 'octo-user/secret-app', 'branch': 'dev', 'env': {'A': '1'}}
            out = github_api.apply_to_body(body)
        self.assertEqual(out, {'repo_url': 'https://github.com/octo-user/secret-app.git', 'branch': 'dev', 'env': {'A': '1'}})
        self.assertIn('github_repo', body)                                                                # the caller's dict is not modified


class GlobalForwardTests(test_servers.ServersTests):
    """A deploy to a GLOBAL server: this Monitor checks the repository first and forwards the plain URL (no token ever leaves it)."""

    def setUp(self):
        super().setUp()
        self.gh = fake_github.FakeGitHub()
        self.addCleanup(self.gh.close)
        for name, value in (('GITHUB', self.gh.url), ('GITHUB_API', self.gh.url)):
            p = patch.object(github_api, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.gh.repo('octo-user/secret-app', private=True)
        with self.app.app_context(), security.database() as db:
            db.execute('INSERT INTO security_meta(key,value) VALUES(?,?)', ('github', json.dumps({'client_id': CLIENT, 'token': TOKEN, 'login': 'octo-user'})))
        self.body = {'name': 'web', 'domain': 'web.example.com', 'runtime': 'node', 'repo_url': 'https://github.com/octo-user/secret-app.git',
                     'github_repo': 'octo-user/secret-app'}

    def test_the_global_receives_the_plain_url_and_never_the_hint_or_the_token(self):
        r = self.client.post('/api/manage/services', json=self.body, headers=self.remote_headers)
        self.assertEqual(r.status_code, 202, r.get_data(as_text=True))
        text = self.recorded('services.deploy')
        record = [json.loads(x) for x in text.splitlines() if '"services.deploy"' in x][0]
        self.assertEqual(record['args']['repo_url'], 'https://github.com/octo-user/secret-app.git')
        self.assertNotIn(TOKEN, json.dumps(record))
        self.assertNotIn('github_repo', record['args'])
        self.assertNotIn(TOKEN, r.get_data(as_text=True))

    def test_if_the_token_cannot_see_the_repository_nothing_is_forwarded(self):
        self.gh.revoked = True
        r = self.client.post('/api/manage/services', json=self.body, headers=self.remote_headers)
        self.assertEqual(r.status_code, 409, r.get_data(as_text=True))
        self.assertFalse((self.root / 'operations.jsonl').exists() and 'services.deploy' in (self.root / 'operations.jsonl').read_text())

    def test_the_hint_is_also_resolved_for_a_redeploy_and_ignored_on_other_routes(self):
        r = self.client.post('/api/manage/services/web/redeploy', json={'repo_url': self.body['repo_url'], 'github_repo': 'octo-user/secret-app'}, headers=self.remote_headers)
        self.assertEqual(r.status_code, 202, r.get_data(as_text=True))
        record = [json.loads(x) for x in self.recorded('services.redeploy').splitlines() if '"services.redeploy"' in x][0]
        self.assertEqual(record['args']['repo_url'], 'https://github.com/octo-user/secret-app.git')
        self.assertNotIn(TOKEN, json.dumps(record))
        before = len(self.gh.requests)
        self.client.post('/api/manage/services/web/action', json={'action': 'update', 'github_repo': 'octo-user/secret-app'}, headers=self.remote_headers)
        self.assertEqual(len(self.gh.requests), before)                                                   # only deploy/redeploy use the hint


# The inherited ServersTests belong to test_servers; do not run them a second time under this class.
for _name in [n for n in dir(test_servers.ServersTests) if n.startswith('test_')]:
    setattr(GlobalForwardTests, _name, None) if _name not in vars(GlobalForwardTests) else None

if __name__ == '__main__':
    unittest.main()
