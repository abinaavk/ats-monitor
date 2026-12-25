"""Forgejo/Gitea hosts, repository addresses, automatic webhooks and deploy keys (git_hosts.py), and Cloudflare DNS from
the Monitor (cloudflare_central.py).

The HTTP layer of both modules is replaced by a fake that answers like the real APIs and records every request, so the
real request-building code runs but nothing leaves the machine."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from flask import Flask  # noqa: E402
import cloudflare_central  # noqa: E402
import git_hosts  # noqa: E402
import github_api  # noqa: E402
import security  # noqa: E402

H = {'X-Requested-With': 'ats-monitor'}
GT_TOKEN = 'gitea_token_0123456789abcdef'
CF_TOKEN = 'cf_token_0123456789abcdefABCD'
ZONE = 'a' * 32


class Response(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(json.dumps(body).encode() if body is not None else b'')
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeAPI:
    """handler(method, url, headers, body) -> (status, json)."""

    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def open(self, req, timeout=None):
        body = json.loads(req.data) if req.data else None
        headers = {k.lower(): v for k, v in req.header_items()}
        self.calls.append((req.get_method(), req.full_url, headers, body))
        status, out = self.handler(req.get_method(), req.full_url, headers, body)
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, 'error', {}, io.BytesIO(json.dumps(out).encode()))
        return Response(status, out)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {'ATS_COOKIE_SECURE': 'false'})
        env.start()
        self.addCleanup(env.stop)
        self.app = Flask(__name__, template_folder=str(HERE.parent / 'templates'))
        self.app.config.update(TESTING=True, ATS_SECURITY_DB=str(Path(self.tmp.name) / 'security.sqlite3'))
        security.init_app(self.app, 'password')
        self.app.register_blueprint(git_hosts.bp)
        self.app.register_blueprint(cloudflare_central.bp)
        self.c = self.app.test_client()
        self.c.get('/login')
        with self.c.session_transaction() as s:
            csrf = s['login_csrf']
        self.c.post('/login', data={'password': 'password', 'csrf_token': csrf})

    def fake(self, module, handler):
        api = FakeAPI(handler)
        p = patch.object(module, '_opener', api)
        p.start()
        self.addCleanup(p.stop)
        return api

    def ctx(self):
        return self.app.app_context()


class ParseTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(git_hosts, '_load', lambda: [{'id': 'abcdef012345', 'kind': 'forgejo', 'base_url': 'https://git.example.com'}])
        p.start()
        self.addCleanup(p.stop)

    def test_every_form_of_an_address(self):
        for url in ('https://github.com/me/shop', 'https://github.com/me/shop.git', 'git@github.com:me/shop.git',
                    'ssh://git@github.com/me/shop.git', 'git@github.com:me/shop', 'https://github.com/me/shop/'):
            r = git_hosts.parse(url)
            self.assertEqual((r['full_name'], r['provider'], r['https'], r['ssh']),
                             ('me/shop', 'github', 'https://github.com/me/shop.git', 'git@github.com:me/shop.git'), url)

    def test_a_connected_forgejo_is_recognised(self):
        r = git_hosts.parse('git@git.example.com:team/app.git')
        self.assertEqual((r['provider'], r['web']), ('abcdef012345', 'https://git.example.com/team/app'))
        self.assertEqual(git_hosts.parse('https://gitlab.example.org/a/b')['provider'], 'other')

    def test_ssh_with_a_port_and_subgroups(self):
        r = git_hosts.parse('ssh://git@git.example.com:2222/group/sub/app.git')
        self.assertEqual((r['full_name'], r['port'], r['ssh']), ('group/sub/app', 2222, 'ssh://git@git.example.com:2222/group/sub/app.git'))

    def test_unsafe_or_wrong_addresses_are_refused(self):
        for url in ('http://github.com/me/shop', 'https://user:pass@github.com/me/shop', 'https://github.com/me/shop?x=1',
                    'https://github.com/me', 'github.com/me/shop', '-oProxyCommand=x:me/shop', 'git@github.com:../etc/passwd',
                    'file:///etc/passwd', 'https://github.com/me/shop #x', ''):
            with self.assertRaises(git_hosts.GitError, msg=url):
                git_hosts.parse(url)


class GitHostTests(Base):
    def gitea(self, method, url, headers, body):
        if headers.get('authorization') != 'token ' + GT_TOKEN:
            return 401, {'message': 'unauthorized'}
        if url == 'https://git.example.com/api/v1/user':
            return 200, {'login': 'abi'}
        if url.startswith('https://git.example.com/api/v1/user/repos'):
            return 200, [{'full_name': 'abi/shop', 'private': True, 'default_branch': 'main', 'clone_url': 'https://git.example.com/abi/shop.git'}]
        if url.endswith('/repos/abi/shop/hooks') and method == 'GET':
            return 200, self.hooks
        if url.endswith('/repos/abi/shop/hooks') and method == 'POST':
            self.hooks.append(dict(body, id=7))
            return 201, {'id': 7}
        if '/repos/abi/shop/hooks/' in url and method == 'PATCH':
            return 200, {'id': 7}
        if url.endswith('/repos/abi/shop/keys') and method == 'GET':
            return 200, self.keys
        if url.endswith('/repos/abi/shop/keys') and method == 'POST':
            self.keys.append(dict(body, id=3))
            return 201, {'id': 3}
        return 404, {'message': 'not found'}

    def setUp(self):
        super().setUp()
        self.hooks, self.keys = [], []
        self.api = self.fake(git_hosts, self.gitea)

    def add(self):
        r = self.c.post('/api/git/hosts', headers=H, json={'kind': 'forgejo', 'base_url': 'https://git.example.com/', 'token': GT_TOKEN})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()['data']

    def test_connect_list_and_remove_without_ever_returning_the_token(self):
        host = self.add()
        self.assertEqual((host['login'], host['base_url'], host['label']), ('abi', 'https://git.example.com', 'Forgejo'))
        listing = self.c.get('/api/git/hosts').get_data(as_text=True)
        self.assertNotIn(GT_TOKEN, listing)
        repos = self.c.get('/api/git/hosts/%s/repos' % host['id']).get_json()['data']
        self.assertEqual(repos['repos'][0]['full_name'], 'abi/shop')
        self.assertNotIn(GT_TOKEN, json.dumps(repos))
        self.assertEqual(self.c.post('/api/git/hosts', headers=H, json={'kind': 'forgejo', 'base_url': 'https://git.example.com',
                                                                       'token': GT_TOKEN}).status_code, 409)
        self.assertEqual(self.c.delete('/api/git/hosts/' + host['id'], headers=H).status_code, 200)
        self.assertEqual(self.c.get('/api/git/hosts').get_json()['data']['hosts'], [])

    def test_a_bad_token_or_address_is_refused(self):
        r = self.c.post('/api/git/hosts', headers=H, json={'kind': 'gitea', 'base_url': 'https://git.example.com', 'token': 'x' * 30})
        self.assertEqual((r.status_code, r.get_json()['code']), (409, 'not_connected'))
        for url in ('http://git.example.com', 'https://u:p@git.example.com', 'https://git.example.com?x', 'ftp://x'):
            r = self.c.post('/api/git/hosts', headers=H, json={'kind': 'gitea', 'base_url': url, 'token': GT_TOKEN})
            self.assertEqual(r.status_code, 400, url)
        self.assertEqual(self.c.post('/api/git/hosts', json={'kind': 'gitea'}).status_code, 403)       # no CSRF header

    def test_webhooks_are_added_once_and_updated_after(self):
        self.add()
        with self.ctx():
            first = git_hosts.add_webhook('git@git.example.com:abi/shop.git', 'https://webhook.example.com/webhook', 'f' * 64)
            again = git_hosts.add_webhook('https://git.example.com/abi/shop', 'https://webhook.example.com/webhook', 'e' * 64)
        self.assertTrue(first['created'])
        self.assertTrue(again['updated'])
        self.assertEqual(len(self.hooks), 1)
        posted = next(c for c in self.api.calls if c[0] == 'POST' and c[1].endswith('/hooks'))
        self.assertEqual(posted[3]['config'], {'url': 'https://webhook.example.com/webhook', 'content_type': 'json', 'secret': 'f' * 64})
        self.assertEqual(posted[3]['events'], ['push'])
        patched = next(c for c in self.api.calls if c[0] == 'PATCH')
        self.assertEqual(patched[3]['config']['secret'], 'e' * 64)

    def test_webhook_needs_https_and_a_connected_host(self):
        self.add()
        with self.ctx():
            with self.assertRaises(git_hosts.GitError):
                git_hosts.add_webhook('git@git.example.com:abi/shop.git', 'http://webhook.example.com/webhook', 'f' * 64)
            with self.assertRaises(git_hosts.GitError) as e:
                git_hosts.add_webhook('git@other.example.com:abi/shop.git', 'https://webhook.example.com/webhook', 'f' * 64)
        self.assertEqual(e.exception.code, 'not_connected')

    def test_deploy_keys_are_read_only_and_not_duplicated(self):
        self.add()
        key = 'ssh-ed25519 ' + 'A' * 68 + ' ats@web-1'
        with self.ctx():
            first = git_hosts.add_deploy_key('git@git.example.com:abi/shop.git', 'ATS web-1', key)
            again = git_hosts.add_deploy_key('git@git.example.com:abi/shop.git', 'ATS web-1', key)
            with self.assertRaises(git_hosts.GitError):
                git_hosts.add_deploy_key('git@git.example.com:abi/shop.git', 'x', '-----BEGIN OPENSSH PRIVATE KEY-----')
        self.assertTrue(first['created'])
        self.assertTrue(again['exists'])
        self.assertEqual(len(self.keys), 1)
        self.assertIs(self.keys[0]['read_only'], True)

    def test_github_webhooks_use_the_github_connection(self):
        calls = []

        def github(method, url, headers, body):
            calls.append((method, url, headers.get('authorization'), body))
            if method == 'GET':
                return 200, []
            return 201, {'id': 99}
        self.fake(git_hosts, github)
        with self.ctx(), patch.object(github_api, '_token', lambda: 'gho_' + 'x' * 36):
            out = git_hosts.add_webhook('git@github.com:abi/shop.git', 'https://webhook.example.com/webhook', 'a' * 64)
        self.assertEqual(out['id'], 99)
        self.assertEqual(calls[1][1], github_api.GITHUB_API + '/repos/abi/shop/hooks')
        self.assertEqual(calls[1][2], 'Bearer gho_' + 'x' * 36)
        self.assertEqual(calls[1][3]['config']['insecure_ssl'], '0')


class CloudflareTests(Base):
    def cloudflare(self, method, url, headers, body):
        if headers.get('authorization') != 'Bearer ' + CF_TOKEN:
            return 403, {'success': False, 'errors': [{'code': 10000, 'message': 'Authentication error'}]}
        path = url.split('/client/v4', 1)[1].split('?')[0]
        if path == '/user/tokens/verify':
            return 200, {'success': True, 'result': {'status': 'active'}}
        if path == '/zones':
            return 200, {'success': True, 'result': [{'id': ZONE, 'name': 'example.com'}], 'result_info': {'total_pages': 1}}
        if path == '/zones/%s/dns_records' % ZONE and method == 'GET':
            query = url.split('?', 1)[1] if '?' in url else ''
            found = [r for r in self.records if 'name=' + r['name'] in query or 'name=' not in query]
            return 200, {'success': True, 'result': found, 'result_info': {'total_pages': 1}}
        if path == '/zones/%s/dns_records' % ZONE and method == 'POST':
            rec = dict(body, id='%032x' % (len(self.records) + 1))
            self.records.append(rec)
            return 200, {'success': True, 'result': rec}
        if path.startswith('/zones/%s/dns_records/' % ZONE):
            rid = path.rsplit('/', 1)[1]
            if method == 'DELETE':
                self.records = [r for r in self.records if r['id'] != rid]
            else:
                for r in self.records:
                    if r['id'] == rid:
                        r.update(body)
            return 200, {'success': True, 'result': {'id': rid}}
        return 404, {'success': False, 'errors': [{'code': 7003, 'message': 'not found'}]}

    def setUp(self):
        super().setUp()
        self.records = []
        self.api = self.fake(cloudflare_central, self.cloudflare)

    def connect(self):
        r = self.c.put('/api/cloudflare-dns', headers=H, json={'token': CF_TOKEN})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()['data']

    def test_connect_shows_zones_and_never_the_token(self):
        data = self.connect()
        self.assertEqual(data['zones'], [{'id': ZONE, 'name': 'example.com'}])
        self.assertNotIn(CF_TOKEN, self.c.get('/api/cloudflare-dns').get_data(as_text=True))
        bad = self.c.put('/api/cloudflare-dns', headers=H, json={'token': 'y' * 30})
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(self.c.delete('/api/cloudflare-dns', headers=H).get_json()['data']['connected'], False)

    def test_add_edit_and_remove_records(self):
        self.connect()
        r = self.c.post('/api/cloudflare-dns/records', headers=H, json={'type': 'A', 'name': 'shop.example.com', 'content': '203.0.113.7'})
        self.assertEqual(r.status_code, 200, r.get_json())
        rid = r.get_json()['data']['id']
        self.assertTrue(self.records[0]['proxied'])
        r = self.c.patch('/api/cloudflare-dns/records/' + rid, headers=H, json={'type': 'A', 'name': 'shop.example.com', 'content': '203.0.113.8', 'proxied': False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.records[0]['content'], self.records[0]['proxied']), ('203.0.113.8', False))
        listed = self.c.get('/api/cloudflare-dns/zones/%s/records' % ZONE).get_json()['data']['records']
        self.assertEqual(listed[0]['name'], 'shop.example.com')
        self.assertEqual(self.c.delete('/api/cloudflare-dns/records/%s?name=shop.example.com' % rid, headers=H).status_code, 200)
        self.assertEqual(self.records, [])

    def test_bad_records_and_foreign_zones_are_refused(self):
        self.connect()
        for rec in ({'type': 'A', 'name': 'x.example.com', 'content': '::1'}, {'type': 'MX', 'name': 'x.example.com', 'content': 'mail'},
                    {'type': 'CNAME', 'name': 'x..example.com', 'content': 'a.example.com'},
                    {'type': 'A', 'name': 'shop.other.org', 'content': '203.0.113.7'}):
            r = self.c.post('/api/cloudflare-dns/records', headers=H, json=rec)
            self.assertIn(r.status_code, (400, 404), rec)
        self.assertEqual(self.c.get('/api/cloudflare-dns/zones/%s/records' % ('b' * 32)).status_code, 400)

    def test_tunnel_records(self):
        self.connect()
        tunnel = '6ff42ae2-765d-4adf-8112-31c55c1551ef'
        with self.ctx():
            first = cloudflare_central.point_to_tunnel('notes.example.com', tunnel)
            again = cloudflare_central.point_to_tunnel('notes.example.com', tunnel)
            moved = cloudflare_central.point_to_tunnel('notes.example.com', '1' * 8 + tunnel[8:])
            self.assertEqual(cloudflare_central.remove_tunnel_record('notes.example.com', tunnel), {'unchanged': True, 'name': 'notes.example.com'})
            cloudflare_central.create('A', 'old.example.com', '203.0.113.9')
            with self.assertRaises(cloudflare_central.CloudflareError) as e:
                cloudflare_central.point_to_tunnel('old.example.com', tunnel)
            cloudflare_central.remove_tunnel_record('notes.example.com', '1' * 8 + tunnel[8:])
        self.assertTrue(first['created'])
        self.assertTrue(again['unchanged'])
        self.assertTrue(moved['updated'])
        self.assertEqual(e.exception.code, 'conflict')
        self.assertEqual([r['name'] for r in self.records], ['old.example.com'])

    def test_token_never_leaves_in_errors(self):
        def broken(*a):
            raise urllib.error.URLError('refused ' + CF_TOKEN)
        api = self.fake(cloudflare_central, lambda *a: (200, {}))
        api.open = lambda req, timeout=None: broken()
        with self.ctx():
            with self.assertRaises(cloudflare_central.CloudflareError) as e:
                cloudflare_central.connect(CF_TOKEN)
        self.assertNotIn(CF_TOKEN, str(e.exception))


if __name__ == '__main__':
    unittest.main()


class ConnectServiceTests(unittest.TestCase):
    """POST /api/git/webhook: routes a repository to a service and adds the webhook (control mode, so a subprocess)."""

    def test_route_and_webhook_keep_their_secret_and_refuse_a_second_server(self):
        import subprocess
        code = r'''
import json, secrets, sys
from unittest.mock import patch
import cluster_support, git_hosts
s = cluster_support.registry(cluster_support.Store)
s.configure_monitor('M')
a, b = secrets.token_hex(16), secrets.token_hex(16)
for sid, name in ((a, 'one'), (b, 'two')):
    c, _ = s.make_join_code(10, None)
    s.redeem_join(c, sid, name, secrets.token_hex(32), None)
out = {}
try:
    git_hosts.connect_service('git@github.com:abi/shop.git', a, 'shop', 'main')
except git_hosts.GitError as e:
    out['no_receiver'] = e.code
c, _ = s.make_join_code(10, None)
s.redeem_receiver(c, secrets.token_hex(16), 'hooks', secrets.token_hex(32), 'webhook.example.com')
seen = []
with patch.object(git_hosts, 'add_webhook', lambda repo, hook, secret: seen.append((repo, hook, secret)) or {'created': True}):
    first = git_hosts.connect_service('git@github.com:abi/shop.git', a, 'shop', 'main')
    again = git_hosts.connect_service('https://github.com/abi/shop', a, 'shop', 'dev')
    try:
        git_hosts.connect_service('https://github.com/abi/shop', b, 'shop', 'main')
    except git_hosts.GitError as e:
        out['second_server'] = e.code
with s.db() as db:
    row = dict(db.execute("SELECT * FROM routes WHERE repository='abi/shop'").fetchone())
out.update(hook=first['hook'], same_secret=seen[0][2] == seen[1][2] == row['secret'], branch=row['branch'], calls=len(seen))
print(json.dumps(out))
'''
        root = HERE.parent
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'c.sqlite3'), PYTHONPATH=str(root))
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', code], cwd=root, env=env, capture_output=True, text=True, timeout=60)
        self.assertTrue(done.stdout.strip(), done.stderr[-1500:])
        out = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {'no_receiver': 'not_ready', 'hook': 'https://webhook.example.com/webhook', 'same_secret': True,
                               'branch': 'dev', 'calls': 2, 'second_server': 'conflict'})
