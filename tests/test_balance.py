"""Load balancing from the Monitor (balance.py): the real module and its API against pretend servers that answer like
/api/manage/balance/* over the signed channel. Control mode is chosen at import time, so these run in one process of their own."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r'''
import json, os, re, secrets, sys, unittest
from unittest import mock
sys.path.insert(0, os.environ['MONITOR_ROOT'])
import app as host
import balance, cluster_support, ats_notify

A, B = 'a' * 40, 'b' * 40
SECRET = 'S' * 43 + '='
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
host.app.config['PROPAGATE_EXCEPTIONS'] = True
balance._finish.__defaults__ = (lambda s: None, balance.time.monotonic)
alerts = []
ats_notify.send = lambda config, title, text, level: alerts.append((title, text, level))


class Server:
    """What one server's ATS would answer."""
    def __init__(self, name, commit=None):
        self.name, self.commit, self.role, self.secret = name, commit, None, None
        self.services = {'demo'} if commit else set()
        self.healthy, self.open, self.paused, self.env, self.down, self.fail, self.calls = True, False, False, {'K': '1'}, False, {}, []
        self.scan = {'verdict': 'ready', 'reasons': []}
        self.peers = None
        code, _ = store.make_join_code(10, None)
        self.id = secrets.token_hex(16)
        store.redeem_join(code, self.id, name, secrets.token_hex(32), None)
        World.all[self.id] = self

    def ats(self, op, args):
        self.calls.append((op, args))
        if op in self.fail:
            raise balance.BalanceError(self.fail[op])
        if op == 'check':
            member = args.get('role') == 'member'
            return dict(self.scan, problems=['This server already has a service named demo.'] if member and 'demo' in self.services and not self.role else [], domain='demo.example.com')
        if op == 'start':
            self.role, self.open, self.secret = 'owner', True, World.secret
            return {'tunnel': 'T', 'domain': 'demo.example.com'}
        if op == 'credentials':
            return {'name': 'demo', 'domain': 'demo.example.com', 'tunnel': 'T', 'credentials': {'TunnelSecret': World.secret}}
        if op == 'join':
            self.role, self.secret = self.role or 'member', args['credentials']['TunnelSecret']
        if op == 'open':
            self.open = True
        if op == 'sync':
            self.commit = args['commit']
        if op in ('pause', 'resume'):
            self.paused = op == 'pause'
            return self.copy()
        if op == 'status':
            self.peers = args.get('peers', self.peers)
            return {'copies': [self.copy()] if self.role else []}
        if op == 'rekey':
            World.secret = self.secret = secrets.token_hex(22)[:43] + '='
        if op == 'leave':
            assert 'demo' not in self.services, 'the copy goes first'
            self.role = None
        if op == 'stop':
            self.role = None
        return {}

    def copy(self):
        there = 'demo' in self.services
        inside = there and self.open and self.healthy and not self.paused
        return {'name': 'demo', 'role': self.role, 'tunnel': 'T', 'deployed': there, 'domain': 'demo.example.com', 'commit': self.commit if there else None,
                'env': json.dumps(self.env), 'healthy': there and self.healthy, 'in_rotation': inside, 'paused': self.paused, 'watched': True,
                'reason': '' if inside else 'The site is not running here', 'seen': 'HTTP 200'}


class World:
    all, secret, wire = {}, SECRET, []


def remote(server, payload, timeout=None):
    s = World.all[server['id']]
    path, method, body = payload['path'].split('?')[0], payload['method'], payload.get('body')
    World.wire.append((s.name, method, path))
    if s.down:
        raise cluster_support.TransportError('Timed out waiting for ' + s.name + ' to answer.', 'timeout')
    ok = lambda data, status=200: {'status': status, 'body': {'ok': True, 'data': data}}
    if path.startswith('/api/manage/balance/'):
        op = path.rsplit('/', 1)[1]
        try:
            data = s.ats(op, body or {})
        except balance.BalanceError as error:
            if op in balance.JOB_OPS:
                s.job = {'status': 'failed', 'result': {'ok': False, 'error': str(error)}}
                return ok({'job_id': 'job-000001'}, 202)
            return {'status': 409, 'body': {'ok': False, 'error': str(error)}}
        if op in balance.JOB_OPS:
            s.job = {'status': 'done', 'result': {'ok': True, 'data': data}}
            return ok({'job_id': 'job-000001'}, 202)
        return ok(data)
    if path.startswith('/api/manage/jobs/'):
        return ok(s.job)
    if path == '/api/manage/services' and method == 'GET':
        return ok({'services': [{'name': n, 'domain': n + '.example.com'} for n in sorted(s.services)]})
    if path == '/api/manage/services' and method == 'POST':
        s.calls.append(('deploy', body))
        s.job = {'status': 'done', 'result': {'ok': True, 'data': {}}}
        if 'deploy' in s.fail:
            s.job = {'status': 'failed', 'result': {'ok': False, 'error': s.fail['deploy']}}
        else:
            s.services.add(body['name']); s.commit, s.env = B, body['env']                  # a deploy takes the newest commit
        return ok({'job_id': 'job-000001'}, 202)
    if path == '/api/manage/services/demo' and method == 'GET':
        return ok({'name': 'demo', 'domain': 'demo.example.com', 'repo_url': 'https://***@github.com/o/r.git', 'branch': 'main', 'runtime': 'node', 'workers': 2,
                   'max_memory_mb': 256, 'cpu_quota': 50, 'container_port': 8000, 'entrypoint': None, 'port': 8000, 'env': s.env, 'database': {'mode': 'local'}})
    if path == '/api/manage/services/demo' and method == 'PATCH':
        s.calls.append(('patch', body)); s.env = body['env']
        return ok({})
    if path == '/api/manage/services/demo' and method == 'DELETE':
        s.calls.append(('delete', body)); s.services.discard('demo')
        s.job = {'status': 'done', 'result': {'ok': True, 'data': {}}}
        return ok({'job_id': 'job-000001'}, 202)
    raise AssertionError((method, path))


cluster_support.remote = remote
HEAD = {'X-Requested-With': 'ats-monitor', 'Origin': 'https://localhost', 'Sec-Fetch-Site': 'same-origin'}


class Tests(unittest.TestCase):
    def setUp(self):
        s = balance._store()
        with s.db() as db:
            db.execute('DELETE FROM balance_groups'); db.execute('DELETE FROM servers'); db.execute('DELETE FROM join_codes'); db.execute('DELETE FROM join_attempts')
        World.all.clear(); World.wire.clear(); alerts.clear(); World.secret = SECRET
        self.store = s
        self.a, self.b, self.c = Server('alpha', A), Server('beta'), Server('gamma')
        self.web = host.app.test_client()
        page = self.web.get('/login', base_url='https://localhost').get_data(as_text=True)
        r = self.web.post('/login', data={'password': os.environ['ATS_ACCESS_PASSWORD'], 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}, base_url='https://localhost')
        self.assertIn(r.status_code, (200, 302, 303))

    def ask(self, method, path='', body=None, headers=HEAD, status=None):
        r = self.web.open('/api/balance' + path, method=method, json=body, headers=headers, base_url='https://localhost')
        if status:
            self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:400])
        return r.get_json()

    def begin(self, *copies, **extra):
        made = self.ask('POST', '', dict(service='demo', main=self.a.id, copies=[s.id for s in copies], **extra), status=202)['data']
        return made['id']

    def work(self, ident, times=1):
        for _ in range(times):
            balance.work_once(self.store, ident)
        return {s['name']: s for s in self.ask('GET')['data']['groups'][0]['servers']}

    def ops(self, server):
        return [op for op, _ in server.calls if op != 'status']

    def test_setting_up_copies_the_settings_and_the_exact_version_then_opens(self):
        ident = self.begin(self.b)
        servers = self.work(ident)
        self.assertEqual(self.ops(self.b), ['check', 'join', 'deploy', 'sync', 'open'])
        sent = dict(self.b.calls)['deploy']
        self.assertEqual((sent['repo_url'], sent['tunnel'], sent['auto_update'], sent['env'], sent['workers']), ('https://github.com/o/r.git', 'T', False, {'K': '1'}, 2))
        self.assertNotIn('port', sent)                                       # the copy's server picks a free one
        self.assertEqual(self.b.commit, A)
        self.assertEqual([(s['words'], s['commit'], s['in_rotation']) for s in servers.values()], [('Healthy', 'aaaaaaa', True)] * 2)
        self.work(ident)
        self.assertEqual((self.a.peers, self.b.peers), ({'demo': 1}, {'demo': 1}))

    def test_the_tunnel_secret_is_never_stored_logged_or_sent_to_a_browser(self):
        ident = self.begin(self.b)
        self.work(ident, 2)
        with self.store.db() as db:
            stored = ' '.join(r['data'] for r in db.execute('SELECT data FROM balance_groups'))
        for text in (stored, json.dumps(self.ask('GET')), json.dumps(self.ask('GET', '/check?server=%s&service=demo' % self.a.id))):
            self.assertNotIn(World.secret, text)
        before = len(World.wire)
        for headers in (dict(HEAD, **{'X-ATS-Target': self.a.id}), HEAD):
            r = self.web.post('/api/manage/balance/credentials', json={'name': 'demo'}, headers=headers, base_url='https://localhost')
            self.assertEqual(r.status_code, 404)
        self.assertEqual(len(World.wire), before)                            # it was not passed on to the server either

    def test_a_site_with_local_data_needs_a_clear_yes(self):
        self.a.scan = {'verdict': 'data', 'reasons': [{'kind': 'sqlite', 'level': 'data', 'text': 'It keeps its database in a file on this server', 'source': 'db.py:3'}]}
        found = self.ask('GET', '/check?server=%s&service=demo' % self.a.id)['data']
        self.assertEqual((found['verdict'], found['reasons'][0]['source']), ('data', 'db.py:3'))
        for extra in ({}, {'accept_data': 'yes'}):
            self.assertIn('stores data', self.ask('POST', '', dict(service='demo', main=self.a.id, copies=[self.b.id], **extra), status=400)['error'])
        self.begin(self.b, accept_data=True)
        self.assertEqual(self.ask('GET')['data']['groups'][0]['check']['verdict'], 'data')          # the warning stays on the site

    def test_what_cannot_be_balanced_is_refused_before_anything_changes(self):
        for body in ({'copies': []}, {'copies': [self.a.id]}, {'copies': [self.b.id, self.b.id]}, {'copies': ['x' * 32]}, {'service': '../x'}, {'more': 1}):
            self.ask('POST', '', dict({'service': 'demo', 'main': self.a.id, 'copies': [self.b.id]}, **body), status=400)
        self.begin(self.b)
        self.assertIn('already load balanced', self.ask('POST', '', {'service': 'demo', 'main': self.a.id, 'copies': [self.c.id]}, status=400)['error'])
        self.ask('POST', '', {'service': 'demo', 'main': self.a.id, 'copies': [self.c.id]}, headers={}, status=403)

    def test_a_new_version_reaches_the_copies_after_the_main_server_and_each_is_tried_once(self):
        ident = self.begin(self.b, self.c)
        self.work(ident)
        self.a.commit, self.a.healthy = B, False
        self.work(ident)
        self.assertEqual((self.b.commit, self.c.commit), (A, A))             # not while the main server fails on it
        self.a.healthy = True
        self.b.fail['sync'] = 'Update failed deployment health checks; previous code restored'
        servers = self.work(ident, 3)
        self.assertEqual((self.b.commit, self.c.commit), (A, B))
        self.assertEqual(self.ops(self.b).count('sync'), 2)                  # the one at set-up and one try of this commit
        self.assertIn('health checks', servers['beta']['error'])
        self.assertEqual(servers['beta']['words'], 'Different version')
        self.b.fail.clear()
        self.ask('POST', f'/{ident}/action', {'action': 'retry'}, status=200)
        self.assertEqual(self.work(ident)['beta']['words'], 'Healthy')
        self.a.commit = A                                                    # a rollback on the main server is followed too
        self.work(ident)
        self.assertEqual((self.b.commit, self.c.commit), (A, A))

    def test_changed_settings_are_shown_and_copied_when_asked(self):
        ident = self.begin(self.b)
        self.work(ident)
        self.a.env = {'K': '2'}
        self.assertFalse(self.work(ident)['beta']['same_settings'])
        self.assertEqual(self.b.env, {'K': '1'})
        self.ask('POST', f'/{ident}/action', {'action': 'sync'}, status=200)
        self.assertTrue(self.work(ident)['beta']['same_settings'])
        self.assertEqual(self.b.env, {'K': '2'})

    def test_a_failing_copy_and_a_silent_server_are_reported_once(self):
        ident = self.begin(self.b)
        self.work(ident)
        self.b.healthy = False
        self.assertEqual(self.work(ident, 3)['beta']['words'], 'Out of rotation')
        self.b.healthy = True
        self.work(ident)
        self.assertEqual([(t, level) for t, _, level in alerts], [('A copy stopped taking visitors', 'down'), ('A copy takes visitors again', 'recovered')])
        alerts.clear()
        self.b.down = True
        servers = self.work(ident, 5)
        self.assertEqual((servers['beta']['words'], servers['beta']['in_rotation']), ('No answer', False))
        self.assertEqual(self.a.peers, {'demo': 0})                          # so the other server knows it may be alone
        self.b.down = False
        self.work(ident)
        self.assertEqual([t for t, _, _ in alerts], ['No answer about a load-balanced copy', 'Server answers again'])

    def test_a_copy_that_cannot_be_set_up_says_why_and_can_be_tried_again(self):
        ident = self.begin(self.b, self.c)
        self.b.fail['deploy'] = 'Service failed health checks'
        servers = self.work(ident)
        self.assertIn('failed health checks', servers['beta']['error'])
        self.assertEqual((servers['beta']['setup'], servers['gamma']['setup']), ('failed', 'on'))         # the others go on
        self.b.fail.clear()
        self.ask('POST', f'/{ident}/action', {'action': 'retry'}, status=200)
        self.assertEqual(self.work(ident)['beta']['words'], 'Healthy')

    def test_the_last_server_cannot_be_taken_out(self):
        ident = self.begin(self.b)
        self.work(ident, 2)
        self.assertTrue(self.ask('POST', f'/{ident}/action', {'action': 'pause', 'server': self.b.id}, status=200)['data']['servers'][1]['paused'])
        self.assertIn('take the site down', self.ask('POST', f'/{ident}/action', {'action': 'pause', 'server': self.a.id}, status=400)['error'])
        self.ask('POST', f'/{ident}/action', {'action': 'resume', 'server': self.b.id}, status=200)
        self.assertEqual(alerts, [])

    def test_removing_a_server_deletes_its_copy_and_changes_the_secret_for_the_rest(self):
        ident = self.begin(self.b, self.c)
        self.work(ident)
        self.c.scan = {'verdict': 'data', 'reasons': [{'kind': 'folder', 'level': 'data', 'text': '', 'source': '2 files'}]}
        old = World.secret
        self.ask('DELETE', f'/{ident}/servers/{self.c.id}', {}, status=202)
        self.assertEqual(set(self.work(ident)), {'alpha', 'beta'})
        self.assertEqual(self.ops(self.c)[-4:], ['pause', 'check', 'delete', 'leave'])
        self.assertEqual(dict(self.c.calls)['delete'], {'confirm': 'demo', 'backup_first': True})
        self.assertNotEqual(World.secret, old)
        self.assertEqual((self.a.secret, self.b.secret, self.c.secret), (World.secret, World.secret, old))
        self.ask('DELETE', f'/{ident}/servers/{self.a.id}', {}, status=400)

    def test_a_server_that_is_gone_can_be_forgotten_and_is_locked_out(self):
        ident = self.begin(self.b)
        self.work(ident)
        self.b.down, old = True, World.secret
        self.ask('DELETE', f'/{ident}/servers/{self.b.id}', {}, status=202)
        self.assertEqual(self.work(ident)['beta']['setup'], 'failed_removal')
        self.assertEqual(World.secret, old)
        self.ask('DELETE', f'/{ident}/servers/{self.b.id}', {'forget': True}, status=202)
        self.assertEqual(set(self.work(ident)), {'alpha'})
        self.assertNotEqual(World.secret, old)

    def test_a_copy_that_was_away_gets_the_new_secret_when_it_is_back(self):
        ident = self.begin(self.b, self.c)
        self.work(ident)
        self.b.down = True
        self.ask('DELETE', f'/{ident}/servers/{self.c.id}', {}, status=202)
        self.work(ident)
        self.b.down = False
        with balance.change(self.store, ident) as g:
            self.assertGreater(g['hold'], balance.time.time())               # a minute's wait, not a retry every few seconds
            self.assertFalse(balance.pending(g))
            g['hold'] = 0
        self.work(ident)
        self.assertEqual(self.b.secret, World.secret)

    def test_stopping_leaves_the_site_on_its_main_server_alone(self):
        ident = self.begin(self.b, self.c)
        self.work(ident)
        self.ask('DELETE', '/' + ident, status=202)
        self.assertEqual([(s['main'], s['words']) for s in self.ask('GET')['data']['groups'][0]['servers']],
                         [(True, 'Serves the site alone'), (False, 'Being removed'), (False, 'Being removed')])
        balance.work_once(self.store, ident)
        self.assertEqual(self.ask('GET')['data']['groups'], [])
        self.assertEqual((self.a.services, self.b.services, self.c.services, self.a.role), ({'demo'}, set(), set(), None))
        self.assertEqual(self.ops(self.a)[-2:], ['rekey', 'stop'])

    def test_stopping_before_anything_was_made_only_forgets_it(self):
        self.a.fail['start'] = 'No Cloudflare account'
        ident = self.begin(self.b)
        self.assertEqual(self.work(ident)['alpha']['setup'], 'failed')
        self.assertEqual(self.ops(self.b), [])
        self.ask('DELETE', '/' + ident, status=202)
        balance.work_once(self.store, ident)
        self.assertEqual(self.ask('GET')['data']['groups'], [])

    def test_a_server_with_an_older_ats_is_named_with_what_to_do(self):
        self.a.fail['check'] = 'Unsupported operation'
        answer = self.ask('GET', '/check?server=%s&service=demo' % self.a.id, status=502)
        self.assertIn('alpha: its ATS does not know load balancing yet. Update that server first', answer['error'])


unittest.main(argv=['balance'], verbosity=1)
'''


def run(script, **env):
    with tempfile.TemporaryDirectory() as tmp:
        base = {k: v for k, v in os.environ.items() if not k.startswith(('ATS_', 'MONITOR_')) or k == 'ATS_MODULE_DIR'}
        return subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=120, cwd=tmp, env=dict(
            base, MONITOR_ROOT=str(ROOT), PYTHONPATH=str(ROOT), ATS_SECURITY_DB=tmp + '/security.sqlite3', ATS_ACCESS_PASSWORD='test-password',
            ATS_MONITOR_JOBS_DIR=tmp + '/jobs', **{k: v.replace('TMP', tmp) for k, v in env.items()}))


class BalanceTests(unittest.TestCase):
    def test_control_mode(self):
        r = run(SCRIPT, MONITOR_CONTROL_DB='TMP/registry.sqlite3')
        self.assertEqual(r.returncode, 0, r.stderr[-16000:])

    def test_without_control_mode_it_says_what_is_missing(self):
        r = run("""
import os, re, sys
import app as host
c = host.app.test_client()
page = c.get('/login', base_url='https://localhost').get_data(as_text=True)
c.post('/login', data={'password': 'test-password', 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}, base_url='https://localhost')
r = c.get('/api/balance', base_url='https://localhost')
print('RESULT', r.status_code, r.get_json()['error'])
r = c.post('/api/manage/balance/credentials', json={'name': 'demo'}, headers={'X-Requested-With': 'ats-monitor'}, base_url='https://localhost')
print('REMOTE', r.status_code)
""")
        self.assertIn('RESULT 409 Load balancing needs the Monitor in control mode', r.stdout, r.stderr[-3000:])
        self.assertIn('REMOTE 404', r.stdout)


if __name__ == '__main__':
    unittest.main()
