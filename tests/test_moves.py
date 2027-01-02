"""Moving a site from the Monitor (moves.py): the real module and its API against pretend servers that answer like
/api/manage/move/* over the signed channel, and questions that a server signs. The whole thing with real servers: tests/move_rehearsal.py."""
import os
import unittest

from test_balance import run

SCRIPT = r'''
import json, os, re, secrets, sqlite3, sys, time, unittest, unittest.mock
sys.path.insert(0, os.environ['MONITOR_ROOT'])
import app as host
import balance, cluster_support, moves, ats_cluster, ats_notify

store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
host.app.config['PROPAGATE_EXCEPTIONS'] = True
balance._finish.__defaults__ = (lambda s: None, balance.time.monotonic)
alerts = []
ats_notify.send = lambda config, title, text, level: alerts.append((title, text, level))


class Server:
    """What one server's ATS would answer about moves."""
    all = {}

    def __init__(self, name):
        self.name, self.moves, self.calls, self.fail, self.down, self.job = name, {}, [], {}, False, None
        self.about = {'name': 'demo', 'names': ['demo'], 'databases': ['notes'], 'domain': 'demo.example.com', 'domains': ['demo.example.com'], 'size': 5, 'problems': [], 'notes': []}
        self.problems = []
        code, _ = store.make_join_code(10, None)
        self.id, self.key = secrets.token_hex(16), secrets.token_hex(32)
        store.redeem_join(code, self.id, name, self.key, None)
        store.agent_exchange(self.id, [], 1)                                                  # it has a connection of its own
        Server.all[self.id] = self

    def ats(self, op, args):
        self.calls.append((op, args))
        if op in self.fail:
            raise balance.BalanceError(self.fail[op])
        ident = args.get('id')
        if op == 'check': return self.about
        if op == 'room': return {'problems': self.problems}
        if op == 'offer': self.moves[ident] = {'id': ident, 'state': 'offered', 'side': 'from'}
        if op == 'take': self.moves[ident] = {'id': ident, 'state': 'taking', 'side': 'to', 'phase': 'copy'}
        if op == 'status': return {'moves': list(self.moves.values())}
        if op in ('read', 'ask'): return {'you asked': args}
        if op in ('cancel', 'settle'): self.moves.pop(ident, None)
        if op == 'finish': self.moves[ident]['state'] = 'deleted'
        if op == 'force': self.moves[ident].update(state='open', phase='done')
        return {}


def remote(server, payload, timeout=None):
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
    if op in moves.JOB_OPS:
        s.job = {'status': 'running' if op == 'take' else 'done', 'lines': [{'t': 'log', 'm': 'Copying'}], 'result': {'ok': True, 'data': data}}
        return ok({'job_id': 'job-000001'}, 202)
    return ok(data)


cluster_support.remote = remote
HEAD = {'X-Requested-With': 'ats-monitor', 'Origin': 'https://localhost', 'Sec-Fetch-Site': 'same-origin'}


class Tests(unittest.TestCase):
    def setUp(self):
        self.store = moves._store()
        with self.store.db() as db:
            for table in ('service_moves', 'servers', 'join_codes', 'join_attempts', 'routes'):
                db.execute('DELETE FROM ' + table)
        Server.all.clear(); alerts.clear()
        self.old, self.new, self.other = Server('old'), Server('new'), Server('other')
        self.web = host.app.test_client()
        page = self.web.get('/login', base_url='https://localhost').get_data(as_text=True)
        self.web.post('/login', data={'password': os.environ['ATS_ACCESS_PASSWORD'], 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}, base_url='https://localhost')

    def ask(self, method, path='', body=None, status=200, headers=HEAD):
        r = self.web.open('/api/moves' + path, method=method, json=body, headers=headers, base_url='https://localhost')
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:400])
        return r.get_json()

    def begin(self):
        ident = self.ask('POST', '', {'service': 'demo', 'from': self.old.id, 'to': self.new.id}, 202)['data']['id']
        self.work(ident)
        return ident

    def work(self, ident, times=1):
        for _ in range(times):
            moves.work_once(self.store, ident)
        listed = self.ask('GET')['data']['moves']
        return next((m for m in listed if m['id'] == ident), None)

    def arrived(self, ident, **more):
        self.new.moves[ident].update(dict({'state': 'open', 'phase': 'done', 'away': 7.2, 'notes': []}, **more))
        self.new.job = {'status': 'done', 'lines': [], 'result': {'ok': True, 'data': {}}}
        return self.work(ident)

    def ops(self, server):
        return [op for op, _ in server.calls if op not in ('status', 'check', 'room')]

    def test_the_old_server_is_told_first_then_the_new_one_does_the_work(self):
        ident = self.begin()
        self.assertEqual((self.ops(self.old), self.ops(self.new)), (['offer'], ['take']))
        offered, taken = self.old.calls[-1][1], self.new.calls[-1][1]
        self.assertEqual(offered, {'id': ident, 'names': ['demo'], 'to': {'id': self.new.id, 'name': 'new'}})
        self.assertEqual((taken['from'], taken['about']), ({'id': self.old.id, 'name': 'old'}, self.old.about))
        m = self.work(ident, 3)
        self.assertEqual((m['state'], m['lines'], [s['state'] for s in m['steps']]), ('moving', ['Copying'], ['done', 'done', 'now', 'later', 'later']))
        self.assertEqual(self.ops(self.new), ['take'])                                      # looked at, not started again

    def test_a_registry_that_was_busy_for_a_moment_does_not_stop_a_move_for_a_minute(self):
        ident = self.begin()
        before = moves.move(self.store, ident).get('looked')
        with unittest.mock.patch.dict(moves.WORK, moving=unittest.mock.Mock(side_effect=sqlite3.OperationalError('database is locked'))):
            moves.work_once(self.store, ident)
        after = moves.move(self.store, ident)
        self.assertEqual((after['state'], after.get('looked')), ('moving', before))

    def test_a_server_without_a_connection_of_its_own_is_told_to_join_first(self):
        # Added by address: it answers this Monitor, but what it asks the old server goes over a connection that only a joined one has.
        with self.store.db() as db:
            db.execute('DELETE FROM agent_seen WHERE server_id=?', (self.new.id,))
        told = self.ask('GET', f'/check?service=demo&from={self.old.id}&to={self.new.id}')['data']['problems']
        self.assertEqual(len(told), 1)
        self.assertIn('sudo python3 app.py server join --monitor https://localhost', told[0])
        self.assertIn('server join', self.ask('POST', '', {'service': 'demo', 'from': self.old.id, 'to': self.new.id}, 400)['error'])
        with self.store.db() as db:
            db.execute('INSERT INTO agent_seen VALUES(?,?,1)', (self.new.id, time.time() - 3600))
        self.assertIn('not connected to this Monitor right now', self.ask('GET', f'/check?service=demo&from={self.old.id}&to={self.new.id}')['data']['problems'][0])
        self.assertEqual(self.ask('GET', f'/check?service=demo&from={self.new.id}&to={self.old.id}')['data']['problems'], [])    # only the one that asks

    def test_what_the_monitor_keeps_for_a_site_goes_with_it(self):
        with self.store.db() as db:
            db.execute("INSERT INTO routes VALUES('o/r', ?, 'demo', 'main', ?)", (self.old.id, 'e' * 64))
            db.execute("INSERT INTO routes VALUES('o/x', ?, 'stays', 'main', ?)", (self.old.id, 'd' * 64))
        with sqlite3.connect(os.environ['ATS_SECURITY_DB']) as db:
            db.execute("INSERT OR IGNORE INTO accounts(id,username) VALUES('p','p')")
            for kind, name in (('service', 'demo'), ('database', 'notes'), ('service', 'stays')):
                db.execute("INSERT OR REPLACE INTO grants VALUES('p',?,?,?,'read')", (self.old.id, kind, name))
            limited = [{'server': self.old.id, 'kind': kind, 'name': name} for kind, name in (('service', 'demo'), ('service', 'stays'), ('database', 'demo'))]
            for ident, scope in (('k1', limited), ('k2', None)):
                db.execute("INSERT OR REPLACE INTO api_keys(id,account_id,name,key_hash,modes,scope) VALUES(?,'p','k',?,'{}',?)", (ident, ident, json.dumps(scope) if scope else None))
        import central_backups
        with central_backups._store().db() as db:
            db.execute("INSERT INTO backup_plans(server_id,service,mode,interval_hours,retain) VALUES(?,'demo','server',24,7)", (self.old.id,))
        ident = self.begin()
        self.work(ident)
        with self.store.db() as db:                                                         # not before the site is there
            self.assertEqual(db.execute("SELECT server_id FROM routes WHERE service='demo'").fetchone()[0], self.old.id)
        m = self.arrived(ident)
        self.assertEqual((m['state'], m['away']), ('moved', 7.2))
        with self.store.db() as db:
            self.assertEqual(dict(db.execute('SELECT service, server_id FROM routes').fetchall()), {'demo': self.new.id, 'stays': self.old.id})
            self.assertEqual(db.execute('SELECT server_id FROM backup_plans').fetchone()[0], self.new.id)
        with sqlite3.connect(os.environ['ATS_SECURITY_DB']) as db:
            self.assertEqual(dict(db.execute("SELECT name, server_id FROM grants WHERE account_id='p'")), {'demo': self.new.id, 'notes': self.new.id, 'stays': self.old.id})
            keys = dict(db.execute("SELECT id, scope FROM api_keys WHERE account_id='p'"))
        self.assertEqual([(x['server'], x['kind'], x['name']) for x in json.loads(keys['k1'])],
                         [(self.new.id, 'service', 'demo'), (self.old.id, 'service', 'stays'), (self.old.id, 'database', 'demo')])
        self.assertIsNone(keys['k2'])
        self.assertEqual(alerts[-1][0], 'A site was moved')

    def test_a_move_that_was_cut_off_is_started_again_with_the_same_id_a_few_times(self):
        ident = self.begin()
        for turn in range(moves.TRIES):
            self.new.moves[ident].update(state='failed', again=True, error='The move was interrupted')
            self.new.job = {'status': 'failed', 'lines': [], 'result': {'ok': False, 'error': 'died'}}
            self.assertEqual(self.work(ident)['state'], 'moving')
        self.assertEqual(self.ops(self.new), ['take'] * (moves.TRIES + 1))
        self.assertEqual({a['id'] for op, a in self.new.calls if op == 'take'}, {ident})
        self.new.moves[ident].update(state='failed', again=True, error='The move was interrupted')
        self.new.job = {'status': 'failed', 'lines': [], 'result': {}}
        self.assertEqual(self.work(ident)['state'], 'failed')
        self.assertEqual(alerts[-1][0], 'A site was not moved')

    def test_a_real_problem_waits_for_a_person_who_can_retry_or_cancel(self):
        ident = self.begin()
        self.new.moves[ident].update(state='failed', error='demo does not work on this server')
        self.new.job = {'status': 'failed', 'lines': [], 'result': {}}
        m = self.work(ident)
        self.assertEqual((m['state'], m['error']), ('failed', 'demo does not work on this server'))
        self.ask('POST', f'/{ident}/action', {'action': 'delete', 'confirm': 'demo'}, 400)
        self.ask('POST', f'/{ident}/action', {'action': 'retry'})
        self.work(ident)
        self.assertEqual(self.ops(self.new)[-1], 'take')
        self.new.moves[ident].update(state='failed', error='again'); self.new.job = {'status': 'failed', 'lines': [], 'result': {}}
        self.work(ident)
        self.ask('POST', f'/{ident}/action', {'action': 'cancel'})
        self.assertIsNone(self.work(ident))
        self.assertEqual((self.ops(self.new)[-1], self.ops(self.old)[-1]), ('cancel', 'cancel'))

    def test_a_server_that_is_away_changes_nothing_about_the_move(self):
        ident = self.begin()
        self.new.down = True
        m = self.work(ident)
        self.assertEqual(m['state'], 'moving')
        self.assertIn('Timed out', m['unseen'])
        self.new.down = False
        self.assertEqual(self.arrived(ident)['state'], 'moved')

    def test_the_old_copy_is_deleted_only_with_the_name_typed_and_only_after_the_move(self):
        ident = self.begin()
        self.ask('POST', f'/{ident}/action', {'action': 'delete', 'confirm': 'demo'}, 400)
        self.arrived(ident)
        self.ask('POST', f'/{ident}/action', {'action': 'delete', 'confirm': 'Demo'}, 400)
        self.assertNotIn('finish', self.ops(self.old))
        self.ask('POST', f'/{ident}/action', {'action': 'delete', 'confirm': 'demo'})
        self.old.down = True                                                                # not now: tried again until it is done
        self.assertEqual(self.work(ident)['state'], 'deleting')
        self.old.down = False
        self.assertIsNone(self.work(ident))
        self.assertEqual((self.ops(self.old)[-1], self.ops(self.new)[-1]), ('finish', 'settle'))

    def test_moving_back_replaces_the_first_move_once_it_is_done(self):
        ident = self.begin()
        self.arrived(ident)
        back = self.ask('POST', f'/{ident}/action', {'action': 'back'}, 202)['data']['id']
        self.assertEqual([m['id'] for m in self.ask('GET')['data']['moves']], [back])
        self.ask('POST', f'/{ident}/action', {'action': 'delete', 'confirm': 'demo'}, 400)          # the copy it goes back to
        self.work(back)
        self.old.moves[back].update(state='open', phase='done', notes=[]); self.old.job = {'status': 'done', 'lines': [], 'result': {}}
        self.assertEqual(self.work(back)['from']['name'], 'new')
        self.assertEqual([m['id'] for m in moves.moves(self.store)], [back])

    def test_giving_the_old_server_up_is_offered_only_while_the_new_one_waits_for_it(self):
        ident = self.begin()
        self.ask('POST', f'/{ident}/action', {'action': 'force', 'confirm': 'demo'}, 400)
        self.new.moves[ident].update(state='releasing', phase='last'); self.new.job = {'status': 'failed', 'lines': [], 'result': {}}
        self.work(ident)
        self.ask('POST', f'/{ident}/action', {'action': 'force', 'confirm': 'x'}, 400)
        self.ask('POST', f'/{ident}/action', {'action': 'force', 'confirm': 'demo'})
        self.assertEqual(self.work(ident, 2)['state'], 'moved')

    def test_problems_on_either_server_stop_it_before_anything_changes(self):
        self.old.about = dict(self.old.about, problems=['It is not running']); self.new.problems = ['No room']
        found = self.ask('GET', f'/check?from={self.old.id}&to={self.new.id}&service=demo')['data']
        self.assertEqual(found['problems'], ['old: It is not running', 'new: No room'])
        self.ask('POST', '', {'service': 'demo', 'from': self.old.id, 'to': self.new.id}, 400)
        self.ask('POST', '', {'service': 'demo', 'from': self.old.id, 'to': self.old.id}, 400)
        self.assertEqual((self.ops(self.old), self.ops(self.new)), ([], []))
        self.old.fail['check'] = 'Unsupported operation'
        self.assertIn('old: its ATS cannot move sites yet', self.ask('GET', f'/check?from={self.old.id}&to={self.new.id}&service=demo', status=502)['error'])

    # ── what one server may ask the other ──
    def question(self, server, ident, what='files', args=None, key=None, monitor=None):
        body = json.dumps({'kind': 'move', 'id': ident, 'what': what, 'args': args or {}, 'timeout': 30}).encode()
        headers = ats_cluster.signed_headers(key or server.key, server.id, body, path='/agent/v1/move')
        headers['X-ATS-Monitor'] = monitor or self.store.node()['id']
        return host.app.test_client().post('/agent/v1/move', data=body, headers=headers, base_url='https://localhost')

    def test_only_the_new_server_of_a_move_is_answered_and_it_cannot_say_who_it_is(self):
        ident = self.begin()
        r = self.question(self.new, ident, args={'area': 'data', 'name': 'demo', 'from': self.other.id, 'id': 'f' * 16, 'what': 'release'}).get_json()
        self.assertEqual(r['result']['data']['you asked'], {'area': 'data', 'name': 'demo', 'from': self.new.id, 'id': ident, 'what': 'files'})
        self.assertEqual(self.ops(self.old)[-1], 'read')
        self.question(self.new, ident, 'release')
        self.assertEqual(self.ops(self.old)[-1], 'ask')
        asked = len(self.old.calls)
        for server, which, what in ((self.other, ident, 'files'), (self.old, ident, 'files'), (self.new, 'a' * 16, 'files'), (self.new, ident, 'services.delete')):
            self.assertFalse(self.question(server, which, what).get_json()['result']['ok'])
        self.assertEqual(self.question(self.new, ident, key='0' * 64).status_code, 401)
        self.assertEqual(self.question(self.new, ident, monitor='0' * 32).status_code, 409)
        self.assertEqual(len(self.old.calls), asked)

    def test_no_answer_and_a_refusal_are_told_apart(self):
        ident = self.begin()
        self.old.fail['ask'] = 'This server did not wait any longer'
        self.assertEqual(self.question(self.new, ident, 'release').get_json()['result'], {'ok': False, 'code': 'conflict', 'error': 'This server did not wait any longer'})
        self.old.down = True
        self.assertEqual(self.question(self.new, ident, 'release').get_json()['result'], {'unreachable': True})

    def test_a_browser_never_gets_the_data(self):
        for path in ('/api/manage/move/read', '/api/manage/move/ask', '/api/manage/move/status'):
            r = self.web.post(path, json={'id': 'a' * 16}, headers=dict(HEAD, **{'X-ATS-Target': self.old.id}), base_url='https://localhost')
            self.assertEqual(r.status_code, 404)
        self.assertEqual(self.old.calls, [])
        self.assertIn(host.app.test_client().get('/api/moves', base_url='https://localhost').status_code, (401, 302))


unittest.main(argv=['moves'], verbosity=1)
'''


class MoveTests(unittest.TestCase):
    def test_control_mode(self):
        r = run(SCRIPT, MONITOR_CONTROL_DB='TMP/registry.sqlite3')
        self.assertEqual(r.returncode, 0, r.stderr[-16000:])


if __name__ == '__main__':
    unittest.main()
