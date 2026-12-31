"""Global-only mode: the Monitor owns the registry and every ATS reaches it by an outbound, signed long-poll.

The end-to-end test runs a real Monitor (control mode, Werkzeug server) and a real ATS agent from the sibling ATS checkout in
separate processes, because both have a module named ats_cluster (the Monitor's control/ copy and ATS's own)."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ATS_DIR = Path(os.environ.get('ATS_MODULE_DIR') or ROOT.parent / 'ats')

MONITOR = r'''
import json, os, subprocess, sys, threading, time
from werkzeug.serving import make_server
import app as host
import cluster_support, servers_api
from flask import g
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('Test Monitor')
code, _ = store.make_join_code(10, None)
server = make_server('127.0.0.1', 0, host.app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f'http://127.0.0.1:{server.server_port}'
agent = subprocess.Popen([sys.executable, sys.argv[1], url, code], env=dict(os.environ, ATS_CLUSTER_DB=sys.argv[2]),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out = {}
try:
    deadline = time.time() + 30
    while time.time() < deadline:
        listed = store.servers()
        if listed and listed[0]['paired'] and store.agent_seen(listed[0]['id'])[0]:
            break
        time.sleep(0.1)
    sid = store.servers()[0]['id']
    out['server'] = store.server(sid)['name']
    started = time.time()
    health = cluster_support.remote(store.server(sid), {'kind': 'health'})
    out['health_ms'] = int((time.time() - started) * 1000)
    out['health_id'] = health['server_id'] == sid
    out['health_monitor'] = health.get('monitor')
    out['monitor_id'] = store.node()['id']
    with host.app.test_request_context('/api/servers'):
        g.auth = {'device_id': 'test'}
        listed = servers_api.servers().get_json()
    out['mode'] = listed['mode']; out['connection'] = listed['servers'][0]['connection']; out['primary'] = listed['primary_id'] == sid
    try:
        cluster_support.remote(dict(store.server(sid), secret='0' * 64), {'kind': 'health'})
        out['wrong_key'] = 'accepted'
    except Exception as exc:
        out['wrong_key'] = type(exc).__name__ + ': ' + str(exc)[:120]
finally:
    agent.terminate()
    try:
        _, err = agent.communicate(timeout=10)
    except Exception:
        err = ''
    out['agent_err'] = err[-400:]
print('RESULT ' + json.dumps(out))
'''

AGENT = r'''
import os, sys, threading, time
os.environ['ATS_AGENT_ALLOW_HTTP'] = '1'
os.environ['ATS_GITHUB_CLI'] = 'off'
sys.path.insert(0, os.environ['ATS_DIR'])
import ats_agent, ats_cluster
store = ats_cluster.Store(os.environ['ATS_CLUSTER_DB'])
ats_agent.join(store, sys.argv[1], sys.argv[2], name='build-box')
agent = ats_agent.Agent(store, hold=2)
agent.run()
'''


@unittest.skipUnless((ATS_DIR / 'ats_agent.py').is_file(), 'needs a sibling ATS checkout with ats_agent.py')
class GlobalOnlyEndToEnd(unittest.TestCase):
    def test_an_ats_joins_with_a_code_and_is_managed_through_its_outbound_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent_script = Path(tmp) / 'agent.py'
            agent_script.write_text(AGENT)
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'control.sqlite3'), ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'),
                       ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='x', ATS_HOME=tmp, MONITOR_AGENT_HOLD='2', ATS_DIR=str(ATS_DIR),
                       PYTHONPATH=str(ROOT))
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', MONITOR, str(agent_script), str(Path(tmp) / 'ats-cluster.sqlite3')],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        line = next((l for l in done.stdout.splitlines() if l.startswith('RESULT ')), None)
        self.assertIsNotNone(line, done.stderr[-1500:])
        out = json.loads(line[7:])
        self.assertEqual(out['server'], 'build-box', out)
        self.assertTrue(out['health_id'], out)
        self.assertEqual(out['health_monitor'], {'id': out['monitor_id'], 'name': 'Test Monitor'})
        self.assertEqual((out['mode'], out['connection'], out['primary']), ('monitor', 'outbound', True))
        self.assertIn('rejected', out['wrong_key'])                   # signed with the wrong key: refused by the ATS, not run
        self.assertLess(out['health_ms'], 3000, out)

    def test_a_joined_server_can_be_renamed_rekeyed_disconnected_and_revoked_from_its_card(self):
        # The buttons on a server's card, against a real ATS. It has no address, so every one of them has to work through its own polls.
        with tempfile.TemporaryDirectory() as tmp:
            agent_script = Path(tmp) / 'agent.py'
            agent_script.write_text(AGENT)
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'control.sqlite3'), ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'),
                       ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='x', ATS_HOME=tmp, MONITOR_AGENT_HOLD='2', ATS_DIR=str(ATS_DIR), PYTHONPATH=str(ROOT))
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', CARD, str(agent_script), str(Path(tmp) / 'ats-cluster.sqlite3')],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        line = next((l for l in done.stdout.splitlines() if l.startswith('RESULT ')), None)
        self.assertIsNotNone(line, done.stderr[-1500:])
        out = json.loads(line[7:])
        self.assertEqual(out['renamed'], 'shop-server', out)
        # Neither ATS nor the Monitor has a release on GitHub, so the installer has to be told to take the code from the repository.
        self.assertIn('/install.sh | sudo bash -s -- ats --from-git --monitor https://monitor.example.com --code ' + out['join']['code'], out['join']['installer'])
        self.assertIn('server join --monitor https://monitor.example.com --code ' + out['join']['code'], out['join']['command'])
        if out['protocol'] >= 2:
            self.assertEqual((out['rotate'], out['new_key'], out['after_rotate']), ('done', True, True), out)
        else:                                              # an ATS that would lose its connection by it is left alone
            self.assertIn('too old', out['rotate'], out)
            self.assertTrue(out['after_rotate'], out)
        self.assertIn('disconnected', out['while_disconnected'], out)
        self.assertTrue(out['reconnected'], out)
        self.assertEqual((out['revoked'], out['paired']), ('done', False), out)
        self.assertNotIn('Traceback', out['agent_err'], out)


CARD = MONITOR.split("    sid = store.servers()[0]['id']")[0] + r'''
    sid = store.servers()[0]['id']
    def ask():
        return cluster_support.remote(store.server(sid), {'kind': 'health'})['server_id'] == sid
    def tried(work, *args):
        try:
            work(*args); return 'done'
        except ValueError as exc:
            return str(exc)
    out['protocol'] = store.agent_seen(sid)[1] or 1
    servers_api.guard = lambda: None                         # signed in, for this one call
    with host.app.test_request_context('/api/servers/join-code', method='POST', json={}, base_url='https://monitor.example.com'):
        out['join'] = servers_api.join_code().get_json()
    store.update_server(sid, 'shop-server', '')
    out['renamed'] = store.server(sid)['name']
    before = store.server(sid)['secret']
    out['rotate'] = tried(store.rotate_global, sid)
    out['new_key'] = store.server(sid)['secret'] != before
    out['after_rotate'] = ask()
    store.connection(sid, 'disconnect')
    out['while_disconnected'] = tried(ask)
    time.sleep(3)                                            # longer than one poll: the server has to keep calling
    out['reconnect'] = tried(store.connection, sid, 'reconnect')
    out['reconnected'] = bool(store.server(sid)['connected']) and ask()
    out['revoked'] = tried(store.connection, sid, 'revoke')
    out['paired'] = store.server(sid)['secret'] is not None
''' + MONITOR[MONITOR.index("finally:\n    agent.terminate()"):]


class ControlRegistryTests(unittest.TestCase):
    """The control registry in this process (no app import)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        code = (ROOT / 'control' / 'ats_cluster.py').read_text()
        self.mod = {}
        exec(compile(code, 'control_ats_cluster', 'exec'), self.mod)
        self.store = self.mod['Store'](Path(self.tmp.name) / 'control.sqlite3')
        self.node = self.store.configure_monitor('Monitor')

    def join(self, code, sid='1' * 32, name='alpha', secret='2' * 64):
        return self.store.redeem_join(code, sid, name, secret)

    def test_a_join_code_works_once_and_expired_or_wrong_codes_are_refused(self):
        code, _ = self.store.make_join_code(10)
        self.assertEqual(self.join(code)['name'], 'alpha')
        with self.assertRaises(PermissionError):
            self.join(code, sid='3' * 32, secret='4' * 64)
        with self.assertRaises(PermissionError):
            self.join('AAAA-BBBB-CCCC', sid='3' * 32, secret='4' * 64)

    def test_a_named_code_names_the_server_and_names_stay_unique(self):
        code, _ = self.store.make_join_code(10, 'web-1')
        self.assertEqual(self.join(code)['name'], 'web-1')
        other, _ = self.store.make_join_code(10)
        with self.assertRaisesRegex(ValueError, 'already has a server named'):
            self.join(other, sid='3' * 32, name='WEB-1', secret='4' * 64)

    def test_rejoining_with_the_same_id_replaces_the_key_and_keeps_mappings(self):
        code, _ = self.store.make_join_code(10)
        self.join(code)
        self.store.mapping('owner/repo', '1' * 32, 'shop', 'main', '5' * 64)
        again, _ = self.store.make_join_code(10)
        self.join(again, secret='6' * 64)
        self.assertEqual(self.store.server('1' * 32)['secret'], '6' * 64)
        with self.store.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM routes').fetchone()[0], 1)

    def test_a_poll_must_be_signed_with_the_saved_key_and_is_accepted_once(self):
        code, _ = self.store.make_join_code(10)
        self.join(code)
        body = b'{"results":[]}'
        headers = self.mod['signed_headers']('2' * 64, '1' * 32, body, path='/agent/v1/poll')
        self.assertEqual(self.store.agent_authenticate('/agent/v1/poll', body, headers)[1]['id'], '1' * 32)
        with self.assertRaises(PermissionError):
            self.store.agent_authenticate('/agent/v1/poll', body, headers)            # replay
        forged = self.mod['signed_headers']('9' * 64, '1' * 32, body, path='/agent/v1/poll')
        with self.assertRaises(PermissionError):
            self.store.agent_authenticate('/agent/v1/poll', body, forged)
        other_path = self.mod['signed_headers']('2' * 64, '1' * 32, body, path='/v1/request')
        with self.assertRaises(PermissionError):
            self.store.agent_authenticate('/agent/v1/poll', body, other_path)

    def test_queued_requests_are_handed_out_once_and_replies_only_count_from_their_server(self):
        code, _ = self.store.make_join_code(10)
        self.join(code)
        with self.store.db() as db:
            db.execute("INSERT INTO agent_queue(id,server_id,body,headers,created) VALUES('r1',?,?,?,0)", ('1' * 32, '{}', '{}'))
        self.assertEqual([r['id'] for r in self.store.agent_take('1' * 32)], ['r1'])
        self.assertEqual(self.store.agent_take('1' * 32), [])
        self.store.agent_exchange('3' * 32, [{'id': 'r1', 'status': 200, 'reply': {'ok': True}}])   # another server
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT state FROM agent_queue WHERE id='r1'").fetchone()[0], 'sent')
        self.store.agent_exchange('1' * 32, [{'id': 'r1', 'status': 200, 'reply': {'ok': True}}])
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT state FROM agent_queue WHERE id='r1'").fetchone()[0], 'done')

    @unittest.skipUnless((ATS_DIR / 'ats_cluster.py').is_file(), 'needs a sibling ATS checkout')
    def test_request_signing_is_identical_to_ats(self):
        theirs = {}
        exec(compile((ATS_DIR / 'ats_cluster.py').read_text(), 'ats_ats_cluster', 'exec'), theirs)
        args = ('s' * 64, 'a' * 32, b'{"kind":"health"}', 'POST', '/v1/request', 1700000000, 'n' * 48)
        self.assertEqual(self.mod['signed_headers'](*args), theirs['signed_headers'](*args))


class MigrateTests(unittest.TestCase):
    def test_the_old_local_registry_is_copied_and_the_local_waits_to_join_with_its_id(self):
        sys.path.insert(0, str(ROOT))
        import monitor_cli
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'old.sqlite3'
            import sqlite3
            db = sqlite3.connect(src)
            db.executescript('''
              CREATE TABLE node(id TEXT PRIMARY KEY, role TEXT NOT NULL, name TEXT NOT NULL, domain TEXT, secret TEXT, webhook TEXT);
              CREATE TABLE servers(id TEXT PRIMARY KEY, name TEXT NOT NULL, domain TEXT UNIQUE, secret TEXT, connected INTEGER NOT NULL DEFAULT 1,
                local INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0, revocation_pending INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE routes(repository TEXT PRIMARY KEY, server_id TEXT NOT NULL, service TEXT NOT NULL, branch TEXT NOT NULL, secret TEXT NOT NULL);
              CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);''')
            lid, gid = 'a' * 32, 'b' * 32
            db.execute("INSERT INTO node VALUES(?, 'local', 'server1', NULL, ?, 'hooks.example.com')", (lid, 'c' * 64))
            db.execute("INSERT INTO servers(id,name,local) VALUES(?, 'server1', 1)", (lid,))
            db.execute("INSERT INTO servers(id,name,domain,secret,local) VALUES(?, 'server2', 'https://s2.example.com', ?, 0)", (gid, 'd' * 64))
            db.execute("INSERT INTO routes VALUES('owner/songs', ?, 'songs', 'main', ?)", (lid, 'e' * 64))
            db.execute("INSERT INTO kv VALUES('alerts', '{\"ntfy\": 1}')")
            db.commit(); db.close()
            before = src.read_bytes()
            path = str(Path(tmp) / 'control.sqlite3')
            env_before = dict(os.environ)
            saved = sys.modules.pop('ats_cluster', None)
            try:
                _, store = monitor_cli._store(path)
                store.configure_monitor('Monitor')
                result = monitor_cli.migrate(store, src)
                self.assertEqual((result['servers'], result['routes'], result['local']), (1, 1, 'server1'))
                self.assertEqual(store.server(gid)['secret'], 'd' * 64)
                waiting = store.server(lid)
                self.assertEqual((waiting['local'], waiting['secret']), (0, None))
                self.assertEqual(store.kv_get('alerts'), {'ntfy': 1})
                with self.assertRaisesRegex(ValueError, 'already has servers'):
                    monitor_cli.migrate(store, src)
                self.assertEqual(src.read_bytes(), before)           # only read
            finally:
                os.environ.clear(); os.environ.update(env_before)
                sys.path.remove(str(ROOT / 'control')) if str(ROOT / 'control') in sys.path else None
                sys.modules.pop('ats_cluster', None)
                if saved is not None:
                    sys.modules['ats_cluster'] = saved


if __name__ == '__main__':
    unittest.main()
