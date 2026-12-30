"""The whole Monitor, for tests of who may do what: the real app and its real routes, in front of a made-up ATS.

ACCESS_MODE=this      one server, no registry (a new installation)
ACCESS_MODE=control   the Monitor in control mode with two servers. Requests to them go through the real adapter each server runs
                      (remote_host.py), only without the network in between.

app.py can be imported once per process, so each suite runs in a process of its own: see run_suite()."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = 'owner-password'


def run_suite(test, module, mode):
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if k not in ('MONITOR_CONTROL_DB', 'ATS_CLUSTER_DB')}
        env.update(ACCESS_MODE=mode, ACCESS_TMP=tmp, ATS_SECURITY_DB=tmp + '/security.sqlite3', ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD=PASSWORD, ATS_HOME=tmp,
                   ATS_FAKE_LOG=tmp + '/calls', ATS_CLI=f"{sys.executable} {ROOT / 'tests' / 'access_env' / 'app.py'}", ATS_MONITOR_JOBS_DIR=tmp + '/jobs', ATS_JOB_SCOPE='0',
                   PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / 'tests'), os.environ.get('PYTHONPATH', '')]))
        if mode == 'control':
            env['MONITOR_CONTROL_DB'] = tmp + '/control.sqlite3'
        else:
            env['ATS_CLUSTER_DB'] = tmp + '/none.sqlite3'
            env['ATS_MODULE_DIR'] = os.environ.get('ATS_MODULE_DIR') or str(ROOT.parent / 'ats')
        done = subprocess.run([sys.executable, '-W', 'ignore', '-m', 'unittest', module], cwd=ROOT, env=env, capture_output=True, text=True, timeout=280)
    test.assertEqual(done.returncode, 0, done.stderr[-int(os.environ.get("SUITE_TAIL", 6000)):])
    test.assertNotIn('Ran 0 tests', done.stderr)


MODE, A, B = os.environ.get('ACCESS_MODE'), None, None
if MODE:
    import app as host
    import accounts
    import cluster_support
    import security
    host.app.config['TESTING'] = True
    LOG = Path(os.environ['ATS_FAKE_LOG'])
    if MODE == 'control':
        store = cluster_support.registry()
        store.configure_monitor('Test Monitor')
        A, B = 'a' * 32, 'b' * 32
        with store.db() as db:
            for sid, name in ((A, 'Alpha'), (B, 'Beta')):
                db.execute('INSERT INTO servers(id,name,domain,secret,connected,local) VALUES(?,?,?,?,1,0)', (sid, name, f'https://{name.lower()}.example.com', sid[0] * 64))
        SENT = []

        def over_the_wire(server, payload, **_):
            """What the signed channel does, with the other server's adapter in this process."""
            import remote_host
            payload = json.loads(json.dumps(payload))
            SENT.append((server['id'], payload))
            if payload['kind'] == 'health':
                return {'status': 'online', 'management_ready': True}
            os.environ['ATS_FAKE_SERVER'] = server['id']
            try:
                return remote_host.dispatch(payload)
            finally:
                os.environ['ATS_FAKE_SERVER'] = 'this'
        cluster_support._remote = over_the_wire
    else:
        A = B = 'this'


class Case(unittest.TestCase):
    """One owner and helpers to make limited accounts. `target` is the server requests go to."""

    def setUp(self):
        shutil.rmtree(os.environ['ATS_MONITOR_JOBS_DIR'], ignore_errors=True)
        host._cache.clear()
        with host.app.app_context(), security.database() as db:
            for table in ('grants', 'auth_sessions', 'devices', 'login_attempts', 'security_audit', 'api_keys', 'api_approvals'):
                db.execute(f'DELETE FROM {table}')
            db.execute("DELETE FROM accounts WHERE id!='owner'")
        import api_keys
        api_keys.rate.seen.clear()
        LOG.write_text('')
        self.owner = self.sign_in()

    # ── people ──
    def sign_in(self, username='', password=PASSWORD, expect=302):
        c = host.app.test_client()
        c.get('/login')
        with c.session_transaction() as s:
            token = s['login_csrf']
        r = c.post('/login', data={'username': username, 'password': password, 'csrf_token': token})
        self.assertEqual(r.status_code, expect, r.get_data(as_text=True)[-300:])
        return c

    def change(self, client, method, path, body=None, password=PASSWORD):
        token = client.get('/api/settings').json['csrf_token']
        return client.open(path, method=method, json=dict(body or {}, **({'password': password} if password else {})), headers={'X-CSRF-Token': token})

    def person(self, username, *grants, role='user', api=False):
        """A signed-in account with these grants, each (server, kind, name, 'perm perm')."""
        r = self.change(self.owner, 'POST', '/api/accounts', {'username': username, 'role': role, 'api': api, 'new_password': 'first-password',
                                                              'grants': [{'server': s, 'kind': k, 'name': n, 'perms': p.split()} for s, k, n, p in grants]})
        self.assertEqual(r.status_code, 201, r.json)
        with host.app.app_context(), security.database() as db:
            accounts.set_password(db, r.json['account']['id'], username + '-password', must_change=False)
        c = self.sign_in(username, username + '-password')
        c.id, c.password = r.json['account']['id'], username + '-password'
        return c

    # ── requests ──
    def ask(self, client, method, path, body=None, server=A, **headers):
        head = {'X-Requested-With': 'ats-monitor'}
        if MODE == 'control' and server:
            head['X-ATS-Target'] = server
        r = client.open(path, method=method, json=body if method != 'GET' else None, headers=dict(head, **headers))
        self.settle()
        return r

    def settle(self):
        """Jobs run beside the Monitor: wait for the ones this test started, so nothing arrives in the next one."""
        for started in list(host.manage_api._procs.values()):
            started.wait(20)

    def calls(self, *ignored):
        return [json.loads(line) for line in LOG.read_text().splitlines() if json.loads(line)['op'] not in ignored]

    def log(self, **query):
        return self.owner.get('/api/log', query_string=query).json['data']['entries']
