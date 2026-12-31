"""Live copies from the Monitor (copies.py): the real module and its API against pretend servers that answer like /api/manage/copy/*
over the signed channel. The whole thing with real servers: tests/copies_rehearsal.py."""
import unittest

from test_balance import run

SCRIPT = r'''
import json, os, re, secrets, sys, time, unittest
sys.path.insert(0, os.environ['MONITOR_ROOT'])
import app as host
import agent_api, balance, cluster_support, copies, moves, ats_cluster, ats_notify

store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
host.app.config['PROPAGATE_EXCEPTIONS'] = True
balance._finish.__defaults__ = (lambda s: None, balance.time.monotonic)
copies.time.sleep = lambda s: None
alerts = []
ats_notify.send = lambda config, title, text, level: alerts.append((title, text, level))


class Server:
    """What one server's ATS would answer about live copies."""
    all = {}

    def __init__(self, name):
        self.name, self.set, self.calls, self.fail, self.down, self.job, self.reach, self.host = name, None, [], {}, False, None, True, None
        self.about = {'name': 'demo', 'names': ['demo'], 'databases': ['notes'], 'files': ['demo'], 'domain': 'demo.example.com', 'domains': ['demo.example.com'], 'size': 5, 'problems': [], 'notes': []}
        self.problems, self.told = [], {}
        code, _ = store.make_join_code(10, None)
        self.id, self.key = secrets.token_hex(16), secrets.token_hex(32)
        store.redeem_join(code, self.id, name, self.key, None)
        Server.all[self.id] = self

    def other(self):
        return next(s for s in Server.all.values() if s is not self and (s.set or {}).get('id') == self.set['id'])

    def ats(self, op, args):
        self.calls.append((op, args))
        if op in self.fail:
            raise balance.BalanceError(self.fail[op])
        ident = args.get('id')
        if op == 'check': return self.about
        if op == 'room': return {'problems': self.problems}
        if op == 'link': return {'cert': 'cert of ' + self.name, 'addresses': ['10.0.0.1:7843'], 'host': self.host}
        if op == 'peer': self.told[args['peer']['id']] = args
        if op == 'reach':
            far = Server.all[args['peer']]
            ok = far.reach or bool(self.told[far.id].get('host'))
            return {'ok': ok, 'way': '10.0.0.1:7843' if far.reach else 'tunnel', 'ms': 9} if ok else {'ok': False, 'error': 'no answer'}
        if op == 'host': return {'host': 'link-' + self.name + '.example.com'}
        if op == 'offer': self.set = {'id': ident, 'role': 'primary', 'epoch': 1, 'state': 'on', 'in_step': True, 'port': 1, 'mode': args['mode']}
        if op == 'create': self.set = {'id': ident, 'role': 'secondary', 'epoch': 1, 'state': 'on', 'files_at': time.time(), 'port': 1}
        if op == 'status': return {'sets': [self.set] if self.set else []}
        if op in ('switch', 'takeover'):
            if op == 'switch': self.other().set.update(role='secondary', epoch=self.set['epoch'] + 1, files_at=time.time())
            self.set.update(role='primary', epoch=self.set['epoch'] + 1, in_step=True)
            return {'away': 1.5}
        if op == 'mode': self.set['mode'] = args['mode']
        if op == 'stop': self.set = None
        return {}


def remote(server, payload, timeout=None, collect=None):
    s = Server.all[server['id']]
    if s.down:
        raise cluster_support.TransportError('Timed out waiting for ' + s.name + ' to answer.', 'timeout')
    path, body = payload['path'].split('?')[0], payload.get('body') or {}
    ok = lambda data, status=200: {'status': status, 'body': {'ok': True, 'data': data}}
    if path.startswith('/api/manage/jobs/'):
        return ok(s.job)
    op = path.rsplit('/', 1)[1]
    try:
        data = s.ats(op, body)
    except balance.BalanceError as error:
        return {'status': 409, 'body': {'ok': False, 'error': str(error), 'code': 'conflict'}}
    if op in copies.JOB_OPS:
        s.job = {'status': 'done', 'lines': [{'t': 'log', 'm': 'Copying'}], 'result': {'ok': True, 'data': data}}
        return ok({'job_id': 'job-000001'}, 202)
    return ok(data)


cluster_support.remote = remote
HEAD = {'X-Requested-With': 'ats-monitor', 'Origin': 'https://localhost', 'Sec-Fetch-Site': 'same-origin'}


class Tests(unittest.TestCase):
    def setUp(self):
        self.store = copies._store()
        moves._store()
        with self.store.db() as db:
            for table in ('service_copies', 'service_moves', 'routes', 'servers', 'join_codes', 'join_attempts'):
                db.execute('DELETE FROM ' + table)
        Server.all.clear(); alerts.clear()
        self.home, self.cloud, self.third = Server('home'), Server('cloud'), Server('third')
        self.web = host.app.test_client()
        page = self.web.get('/login', base_url='https://localhost').get_data(as_text=True)
        self.web.post('/login', data={'password': os.environ['ATS_ACCESS_PASSWORD'], 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}, base_url='https://localhost')

    def ask(self, method, path='', body=None, status=200):
        r = self.web.open('/api/copies' + path, method=method, json=body, headers=HEAD, base_url='https://localhost')
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:400])
        return r.get_json()

    def view(self):
        return next(iter(self.ask('GET')['data']['sets']), None)

    def work(self, times=1):
        for _ in range(times):
            for s in copies.sets(self.store):
                if s['state'] in copies.WORK:
                    copies.work_once(self.store, s['id'])
        return self.view()

    def begin(self, **more):
        self.ident = self.ask('POST', '', dict({'service': 'demo', 'from': self.home.id, 'to': self.cloud.id}, **more), 202)['data']['id']
        return self.work(3)

    def act(self, action, status=200, **more):
        return self.ask('POST', f'/{self.ident}/action', dict(more, action=action), status)

    def ops(self, server):
        return [op for op, _ in server.calls if op not in ('status', 'check', 'room')]

    def test_the_servers_are_introduced_and_the_copy_is_made(self):
        s = self.begin()
        self.assertEqual((s['state'], s['condition'], s['primary']['name'], s['secondary']['name'], s['mode']), ('on', 'ok', 'home', 'cloud', 'safe'))
        self.assertEqual((self.ops(self.home), self.ops(self.cloud)), (['link', 'peer', 'reach', 'offer'], ['link', 'peer', 'reach', 'create']))
        self.assertEqual((self.home.told[self.cloud.id]['cert'], self.cloud.told[self.home.id]['cert']), ('cert of cloud', 'cert of home'))
        self.ask('POST', '', {'service': 'demo', 'from': self.home.id, 'to': self.third.id}, 400)            # one copy per site

    def test_a_server_that_cannot_be_reached_directly_gets_a_tunnel_address(self):
        self.home.reach = False
        self.assertEqual(self.begin()['state'], 'on')
        self.assertEqual(self.cloud.told[self.home.id]['host'], 'link-home.example.com')
        self.assertIsNone(self.home.told[self.cloud.id]['host'])

    def test_a_failure_says_why_and_can_be_tried_again_or_given_up(self):
        self.cloud.fail['create'] = 'There is no room'
        s = self.begin()
        self.assertEqual((s['state'], s['error']), ('failed', 'cloud: There is no room'))
        self.cloud.fail.clear()
        self.act('retry')
        self.assertEqual(self.work(3)['state'], 'on')

    def test_changing_places_takes_along_what_the_monitor_keeps(self):
        self.begin()
        with self.store.db() as db:
            db.execute("INSERT INTO routes VALUES('o/r', ?, 'demo', 'main', ?)", (self.home.id, 'e' * 64))
        self.act('switch')
        s = self.work(2)
        self.assertEqual((s['state'], s['primary']['name'], s['condition'], s['away']), ('on', 'cloud', 'ok', 1.5))
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT server_id FROM routes').fetchone()[0], self.cloud.id)
        self.assertEqual(copies.find(self.store, self.ident)['epoch'], 2)
        self.cloud.fail['switch'] = self.home.fail['switch'] = 'The database here does not follow'
        self.act('switch')
        s = self.work()
        self.assertEqual((s['state'], s['primary']['name'], s['error']), ('on', 'cloud', 'home: The database here does not follow'))

    def test_a_change_the_servers_finished_without_the_monitor_is_seen(self):
        self.begin()
        self.cloud.ats('switch', {})
        self.assertEqual(self.work()['primary']['name'], 'cloud')

    def who(self, server):
        raw = json.dumps({'kind': 'move', 'id': self.ident, 'what': 'copy.who', 'args': {}, 'timeout': 10}).encode()
        headers = ats_cluster.signed_headers(server.key, server.id, raw, path=agent_api.MOVE_PATH)
        headers['X-ATS-Monitor'] = store.node()['id']
        return host.app.test_client().post(agent_api.MOVE_PATH, data=raw, headers=dict(headers, **{'Content-Type': 'application/json'}), base_url='https://localhost').get_json()['result']

    def test_a_takeover_is_written_down_before_it_happens(self):
        self.begin()
        self.assertEqual(self.who(self.home)['data'], {'primary': self.home.id, 'epoch': 1})
        self.assertFalse(self.who(self.third)['ok'])
        self.home.down = True
        self.work()
        with copies.change(self.store, self.ident) as s:
            s['seen'][self.home.id]['at'] -= 60
        self.assertTrue(self.view()['gone'])
        self.act('takeover', 400, confirm='x')
        seen = []
        ats = self.cloud.ats
        self.cloud.ats = lambda op, args: (seen.append((op, self.who(self.home)['data'])), ats(op, args))[1]
        self.act('takeover', confirm='demo')
        s = self.work()
        self.assertEqual((s['state'], s['primary']['name']), ('on', 'cloud'))
        self.assertIn(('takeover', {'primary': self.cloud.id, 'epoch': 2}), seen)

    def test_a_refused_takeover_changes_nothing(self):
        self.begin()
        self.cloud.fail['takeover'] = 'home answers, so it is not gone'
        self.act('takeover', confirm='demo')
        s = self.work()
        self.assertEqual((s['state'], s['primary']['name'], s['error']), ('on', 'home', 'cloud: home answers, so it is not gone'))
        self.assertEqual(self.who(self.home)['data'], {'primary': self.home.id, 'epoch': 1})

    def test_somebody_is_told_when_a_copy_stays_out_of_step(self):
        self.begin(); alerts.clear()
        self.home.set['in_step'] = False
        self.work()
        self.assertEqual(alerts, [])
        with copies.change(self.store, self.ident) as s:
            s['trouble']['since'] -= 600
        self.work(2)
        self.assertEqual([a[0] for a in alerts], ['A live copy needs a look'])
        self.home.set['in_step'] = True
        self.work()
        self.assertEqual(alerts[-1][0], 'A live copy is in step again')

    def test_stopping_with_and_without_the_second_server(self):
        self.begin()
        self.cloud.down = True
        self.work()
        self.act('stop')
        self.assertIn('does not answer', self.work()['error'])
        self.act('stop', without=True)
        self.work()
        self.assertIsNone(self.view())
        self.assertIsNone(self.home.set)
        self.assertIsNotNone(self.cloud.set)
        self.cloud.down = False
        self.work()
        self.assertIsNone(self.cloud.set)
        self.assertEqual(copies.sets(self.store), [])

    def test_the_mode_can_change_and_a_browser_gets_no_further(self):
        self.begin()
        self.act('mode', mode='fast')
        self.assertEqual((self.home.set['mode'], self.view()['mode']), ('fast', 'fast'))
        self.act('mode', 400, mode='x')
        for path in ('/api/manage/copy/status', '/api/manage/copy/link'):
            self.assertEqual(self.web.post(path, json={}, headers=dict(HEAD, **{'X-ATS-Target': self.home.id}), base_url='https://localhost').status_code, 404)
        self.assertIn(host.app.test_client().get('/api/copies', base_url='https://localhost').status_code, (401, 302))


unittest.main(argv=['copies'], verbosity=1)
'''


class CopyTests(unittest.TestCase):
    def test_control_mode(self):
        r = run(SCRIPT, MONITOR_CONTROL_DB='TMP/registry.sqlite3')
        self.assertEqual(r.returncode, 0, r.stderr[-16000:])


if __name__ == '__main__':
    unittest.main()
