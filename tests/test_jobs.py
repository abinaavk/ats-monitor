"""Jobs that finish although the connection is lost (docs/jobs.md): a real Monitor and a real ATS agent in processes of their own, with a
connection between them that the tests can cut. Only the ATS command line is a stand-in, which notes every operation it carries out."""
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
ATS_DIR = Path(os.environ.get('ATS_MODULE_DIR') or ROOT.parent / 'ats')

MONITOR = r'''
import json, logging, sys, threading
logging.getLogger('werkzeug').setLevel(logging.ERROR)
from werkzeug.serving import make_server
import app as host
import access, cluster_support, outbox, security
outbox.COLLECT, outbox.ANSWER = 1.5, 8
store = cluster_support.registry(cluster_support.Store)
if not store.node():
    store.configure_monitor('Test Monitor')
code, _ = store.make_join_code(10, None)
server = make_server('127.0.0.1', int(sys.argv[1]), host.app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
threading.Thread(target=outbox.work, args=(host.app,), daemon=True).start()
lock = threading.Lock()
def say(value):
    with lock:
        print(json.dumps(value), flush=True)
def answer(ask):
    with host.app.app_context(), security.database() as db:
        account = access.accounts.active(db, ask.get('account') or access.accounts.OWNER)
    environ = {'ats.principal': access.Who(account), 'REMOTE_ADDR': '127.0.0.1'}
    headers = {'X-Requested-With': 'ats-monitor', 'X-ATS-Target': store.servers()[0]['id'], 'X-CSRF-Token': security.digest('csrf:')}
    if ask.get('job'):
        headers['X-ATS-Job'] = ask['job']
    r = host.app.test_client().open(ask['path'], method=ask['method'], json=ask.get('body'), headers=headers, environ_overrides=environ)
    say({'n': ask['n'], 'status': r.status_code, 'body': r.get_json(silent=True)})
say({'code': code})
for line in sys.stdin:
    threading.Thread(target=answer, args=(json.loads(line),), daemon=True).start()
'''

AGENT = r'''
import os, sys
os.environ['ATS_AGENT_ALLOW_HTTP'] = '1'
os.environ['ATS_GITHUB_CLI'] = 'off'
sys.path.insert(0, os.environ['ATS_DIR'])
import ats_agent, ats_cluster
store = ats_cluster.Store(os.environ['ATS_CLUSTER_DB'])
if sys.argv[2:]:
    ats_agent.join(store, sys.argv[1], sys.argv[2], name='box')
ats_agent.Agent(store, hold=1).run()
'''

CLI = r'''
import json, os, sys, time
op, args = sys.argv[-1], json.load(sys.stdin)
home = os.environ['FAKE_HOME']
def say(**value):
    print(json.dumps(value), flush=True)
def note(what):
    with open(home + '/done.log', 'a') as f:
        f.write(json.dumps([op, args.get('name'), what]) + '\n')
note('start')
say(t='step', id='work', state='start')
slow = home + '/slow'
end = time.time() + (float(open(slow).read()) if os.path.exists(slow) and op not in ('services.list',) else 0)
while time.time() < end:
    time.sleep(0.05)
say(t='step', id='work', state='done')
note('end')
if op == 'services.list':
    say(t='result', ok=True, data={'services': []})
elif op == 'databases.create':
    say(t='result', ok=True, data={'name': args.get('name'), 'password': 'shown-once'})
else:
    say(t='result', ok=True, data={'did': op, 'message': 'ok'})
'''

SOURCE = {'repo_url': 'https://github.com/someone/shop'}


class Wire:
    """A TCP connection in between that can be cut and mended."""

    def __init__(self, port):
        self.to, self.cut, self.pairs = port, False, []
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                near, _ = self.listener.accept()
            except OSError:
                return
            if self.cut:
                near.close()
                continue
            try:
                far = socket.create_connection(('127.0.0.1', self.to), 5)
            except OSError:
                near.close()
                continue
            self.pairs.append((near, far))
            for a, b in ((near, far), (far, near)):
                threading.Thread(target=self.pump, args=(a, b), daemon=True).start()

    @staticmethod
    def pump(a, b):
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def off(self):
        self.cut = True
        for pair in self.pairs:
            for s in pair:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        self.pairs.clear()

    def on(self):
        self.cut = False

    def off_and_noticed(self):
        self.off()
        time.sleep(2.5)                      # the Monitor holds a poll open for a second, also when nobody is at its other end


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@unittest.skipUnless((ATS_DIR / 'ats_turn.py').is_file(), 'needs a sibling ATS checkout that knows jobs')
class Jobs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for name, text in (('monitor.py', MONITOR), ('agent.py', AGENT), ('cli.py', CLI)):
            (self.home / name).write_text(text)
        base = dict(os.environ, ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='x', ATS_HOME=tmp.name, PYTHONPATH=str(ROOT))
        for name in ('ATS_MODULE_DIR', 'ATS_CLUSTER_DB', 'ATS_MONITOR_HEADLESS'):
            base.pop(name, None)
        self.monitor_env = dict(base, MONITOR_CONTROL_DB=str(self.home / 'control.sqlite3'), ATS_SECURITY_DB=str(self.home / 'monitor.sqlite3'), MONITOR_AGENT_HOLD='1')
        self.agent_env = dict(base, ATS_DIR=str(ATS_DIR), ATS_CLUSTER_DB=str(self.home / 'ats.sqlite3'), ATS_MONITOR_ADAPTER=str(ROOT / 'remote_host.py'), ATS_SECURITY_DB=str(self.home / 'server.sqlite3'),
                              ATS_MODULE_DIR=str(ATS_DIR), ATS_MONITOR_JOBS_DIR=str(self.home / 'jobs'), ATS_CLI=f'{sys.executable} {self.home}/cli.py', FAKE_HOME=tmp.name)
        self.port, self.n, self.answers = free_port(), 0, {}
        self.monitor = self.agent = None
        self.addCleanup(self.end)
        code = self.start_monitor()
        self.wire = Wire(self.port)
        self.addCleanup(self.wire.listener.close)
        self.start_agent(f'http://127.0.0.1:{self.wire.port}', code)
        self.until(lambda: self.registry('SELECT 1 FROM agent_seen'), 'the ATS never joined')
        self.until(lambda: self.ask('GET', '/api/manage/services')[0] == 200, 'the ATS never answered')

    def end(self):
        for p in (self.agent, self.monitor):
            if p:
                p.kill()
                p.wait()
                for stream in (p.stdin, p.stdout):
                    if stream:
                        stream.close()

    # ── the two sides ──
    def start_monitor(self):
        with open(self.home / 'monitor.err', 'a') as err:
            self.monitor = subprocess.Popen([sys.executable, str(self.home / 'monitor.py'), str(self.port)], cwd=ROOT, env=self.monitor_env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
        while True:
            line = self.monitor.stdout.readline()
            self.assertTrue(line, (self.home / 'monitor.err').read_text()[-2000:])
            if line.startswith('{"code"'):
                break
        threading.Thread(target=self.listen, args=(self.monitor.stdout,), daemon=True).start()
        return json.loads(line)['code']

    def listen(self, stream):
        try:
            for line in stream:
                if line.startswith('{"n"'):
                    value = json.loads(line)
                    self.answers[value['n']] = value
        except ValueError:
            pass                                    # closed

    def stop_monitor(self):
        self.monitor.kill()
        self.monitor.wait()

    def start_agent(self, *join):
        with open(self.home / 'agent.err', 'a') as err:
            self.agent = subprocess.Popen([sys.executable, str(self.home / 'agent.py'), *(join or ('again',))], cwd=self.home, env=self.agent_env, stderr=err)

    # ── asking ──
    def send(self, method, path, body=None, job=None, account=None):
        self.n += 1
        self.monitor.stdin.write(json.dumps({'n': self.n, 'method': method, 'path': path, 'body': body, 'job': job, 'account': account}) + '\n')
        self.monitor.stdin.flush()
        return self.n

    def heard(self, n, seconds=60):
        self.until(lambda: n in self.answers, 'no answer', seconds)
        return self.answers[n]['status'], self.answers[n]['body']

    def ask(self, *args, **more):
        return self.heard(self.send(*args, **more))

    def until(self, what, message, seconds=60):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = what()
            if value:
                return value
            time.sleep(0.1)
        self.fail(f"{message}\n{(self.home / 'monitor.err').read_text()[-1500:]}\n{(self.home / 'agent.err').read_text()[-1500:]}")

    def job(self, ident):
        status, body = self.ask('GET', f'/api/manage/jobs/{ident}')
        return body['data'] if status == 200 else {'status': status}

    def finished(self, ident, state='done', seconds=60):
        def look():
            now = self.job(ident)
            return now if now['status'] in ('done', 'failed', 'cancelled', 'expired') else None
        found = self.until(look, f'job {ident} never ended', seconds)
        self.assertEqual(found['status'], state, found)
        return found

    def slow(self, seconds):
        (self.home / 'slow').write_text(str(seconds))

    def did(self, op, what='end'):
        log = self.home / 'done.log'
        return [x[1] for x in map(json.loads, log.read_text().splitlines()) if x[0] == op and x[2] == what] if log.exists() else []

    def registry(self, sql, *args):
        with sqlite3.connect(self.home / 'control.sqlite3', timeout=20) as db:
            return db.execute(sql, args).fetchall()

    JOB = '00000000000000a{}'.format

    # ── the connection ──
    def test_an_answer_that_is_lost_is_fetched_later_and_the_work_is_done_once(self):
        self.slow(4)
        n = self.send('PATCH', '/api/manage/services/shop', {'workers': 2}, self.JOB(1))
        self.until(lambda: self.did('services.config.set', 'start'), 'never began')
        self.wire.off()
        self.until(lambda: self.did('services.config.set'), 'the work did not go on without the connection')
        self.wire.on()
        status, body = self.heard(n, 90)
        self.assertIn(status, (200, 202), body)
        self.assertEqual(self.finished(self.JOB(1))['result']['data']['did'], 'services.config.set')
        self.assertEqual(self.did('services.config.set', 'start'), ['shop'])

    def test_a_change_for_a_server_that_is_away_waits_and_is_done_when_it_is_back(self):
        self.wire.off_and_noticed()
        status, body = self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(2))
        self.assertEqual((status, body['data']['status'], body['data']['pending'], body['data']['job_id']), (202, 'waiting', True, self.JOB(2)), body)
        self.assertIn('not connected', body['data']['note'])
        again = self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(2))                    # the browser asks once more
        self.assertEqual((again[0], again[1]['data']['status']), (202, 'waiting'))
        listed = self.ask('GET', '/api/manage/jobs')[1]['data']
        self.assertEqual([(j['id'], j['status']) for j in listed['jobs']], [(self.JOB(2), 'waiting')])
        self.assertEqual(self.did('services.redeploy', 'start'), [])
        self.wire.on()
        self.finished(self.JOB(2))
        self.assertEqual(self.did('services.redeploy', 'start'), ['shop'])

    def test_cut_at_any_moment_everything_is_done_exactly_once(self):
        moments = (0, 0.05, 0.2, 0.6)
        for i, moment in enumerate(moments):
            sent = [self.send('PATCH', f'/api/manage/services/s{i}-{k}', {'workers': 2}, f'{i:08x}{k:08x}') for k in range(3)]
            time.sleep(moment)
            self.wire.off()
            sent.append(self.send('PATCH', f'/api/manage/services/s{i}-3', {'workers': 2}, f'{i:08x}{3:08x}'))
            time.sleep(0.5)
            self.wire.on()
            for n in sent:
                self.assertIn(self.heard(n)[0], (200, 202))
        for i in range(len(moments)):
            for k in range(4):
                self.finished(f'{i:08x}{k:08x}')
        names = sorted(f's{i}-{k}' for i in range(len(moments)) for k in range(4))
        self.assertEqual(sorted(self.did('services.config.set', 'start')), names)
        self.assertEqual(sorted(self.did('services.config.set')), names)

    def test_the_monitor_is_killed_while_it_waits_for_an_answer(self):
        self.slow(3)
        self.send('POST', '/api/manage/services/shop/action', {'action': 'restart'}, self.JOB(3))
        self.until(lambda: self.did('services.action', 'start'), 'never began')
        self.stop_monitor()
        self.start_monitor()
        self.assertEqual(self.finished(self.JOB(3))['result']['data']['did'], 'services.action')
        self.assertEqual(self.did('services.action', 'start'), ['shop'])

    def test_what_waits_is_still_there_after_a_restart_of_the_monitor(self):
        self.wire.off_and_noticed()
        self.assertEqual(self.ask('PATCH', '/api/manage/services/shop', {'workers': 3}, self.JOB(4))[1]['data']['status'], 'waiting')
        self.stop_monitor()
        self.start_monitor()
        self.assertEqual(self.job(self.JOB(4))['status'], 'waiting')
        self.wire.on()
        self.finished(self.JOB(4))
        self.assertEqual(self.did('services.config.set'), ['shop'])

    def test_ats_goes_away_during_the_work(self):
        self.slow(4)
        self.send('POST', '/api/manage/services', {'name': 'shop', 'repo_url': 'https://github.com/a/b', 'domain': 'shop.example.com', 'runtime': 'python'}, self.JOB(5))
        self.until(lambda: self.did('services.deploy', 'start'), 'never began')
        self.agent.kill()                                     # as when ATS restarts: the job has a process of its own
        self.agent.wait()
        self.until(lambda: self.did('services.deploy'), 'the work ended with ATS')
        self.start_agent()
        self.finished(self.JOB(5))
        self.assertEqual(self.did('services.deploy', 'start'), ['shop'])

    def test_a_job_whose_process_is_killed_says_what_was_done(self):
        self.slow(60)
        n = self.send('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(6))
        self.heard(n)
        self.until(lambda: self.did('services.redeploy', 'start'), 'never began')
        meta = json.loads((self.home / 'jobs' / self.JOB(6) / 'meta.json').read_text())
        os.kill(meta['pid'], signal.SIGKILL)
        found = self.finished(self.JOB(6), 'failed')
        self.assertEqual(found['result']['code'], 'interrupted')
        self.assertIn('Not finished: work', found['result']['error'])

    def test_the_update_button_waits_for_a_server_that_is_away(self):
        sid = self.registry('SELECT id FROM servers')[0][0]
        self.wire.off_and_noticed()
        status, body = self.ask('POST', f'/api/servers/{sid}/update', {'targets': 'both'}, self.JOB(1))
        self.assertEqual((status, body['pending'], body['result']['status']), (200, True, 'waiting'), body)
        self.wire.on()
        self.finished(self.JOB(1))
        self.assertEqual(self.did('ats.update.server'), [None])
        status, body = self.ask('POST', f'/api/servers/{sid}/update', {'targets': 'both'}, self.JOB(2))
        self.assertEqual((status, body['pending'], body['result']['did']), (200, False, 'ats.update.server'), body)

    # ── once, and in turn ──
    def test_the_same_job_sent_at_the_same_moment_runs_once(self):
        self.slow(1)
        sent = [self.send('PATCH', '/api/manage/services/shop', {'workers': 2}, self.JOB(7)) for _ in range(5)]
        for n in sent:
            self.assertIn(self.heard(n)[0], (200, 202))
        self.finished(self.JOB(7))
        self.assertEqual(self.did('services.config.set', 'start'), ['shop'])
        self.assertEqual(self.ask('PATCH', '/api/manage/services/shop', {'workers': 2}, self.JOB(7))[1]['data']['did'], 'services.config.set')
        self.assertEqual(self.did('services.config.set', 'start'), ['shop'])
        self.assertEqual(self.ask('PATCH', '/api/manage/services/other', {'workers': 2}, self.JOB(7))[0], 409)

    def test_two_jobs_for_one_service_take_turns_and_the_second_can_be_taken_back(self):
        self.slow(5)
        self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(1))
        self.ask('POST', '/api/manage/backups', {'name': 'shop'}, self.JOB(2))
        self.until(lambda: self.did('services.redeploy', 'start'), 'never began')
        self.assertEqual(self.job(self.JOB(2))['status'], 'queued')
        self.ask('POST', '/api/manage/backups/restore', {'name': 'shop', 'filename': 'shop_20270101_000000.zip', 'source': 'local'}, self.JOB(3))
        self.ask('POST', '/api/manage/services/blog/redeploy', SOURCE, self.JOB(4))                           # another service does not wait
        self.until(lambda: 'blog' in self.did('services.redeploy', 'start'), 'waited for another service')
        self.assertEqual(self.ask('DELETE', f'/api/manage/jobs/{self.JOB(3)}')[0], 200)
        self.assertEqual(self.finished(self.JOB(3), 'failed')['result']['code'], 'cancelled')
        self.finished(self.JOB(2))
        log = [(x[0], x[2]) for x in map(json.loads, (self.home / 'done.log').read_text().splitlines()) if x[1] == 'shop']
        self.assertEqual(log, [('services.redeploy', 'start'), ('services.redeploy', 'end'), ('backups.create', 'start'), ('backups.create', 'end')])
        self.assertEqual(self.did('backups.restore', 'start'), [])
        self.assertEqual(self.ask('DELETE', f'/api/manage/jobs/{self.JOB(2)}')[0], 409)

    def test_looking_something_up_is_not_a_job(self):
        status, body = self.ask('POST', '/api/manage/repo/inspect', SOURCE, self.JOB(1))
        self.assertEqual((status, body['data']['did']), (200, 'repo.inspect'), body)
        self.assertEqual(self.registry('SELECT count(*) FROM outbox') if self.registry("SELECT 1 FROM sqlite_master WHERE name='outbox'") else [(0,)], [(0,)])
        self.assertEqual(list((self.home / 'jobs').glob('0*')), [])

    # ── what waited ──
    def test_a_waiting_job_can_be_cancelled(self):
        self.wire.off_and_noticed()
        self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(1))
        self.assertEqual(self.ask('DELETE', f'/api/manage/jobs/{self.JOB(1)}')[0], 200)
        self.assertEqual(self.job(self.JOB(1))['status'], 'cancelled')
        self.wire.on()
        self.until(lambda: self.ask('GET', '/api/manage/services')[0] == 200, 'never came back')
        time.sleep(4)
        self.assertEqual(self.did('services.redeploy', 'start'), [])

    def test_an_old_job_that_deletes_asks_again_and_others_do_not(self):
        self.wire.off_and_noticed()
        self.ask('DELETE', '/api/manage/services/shop', {'confirm': 'shop'}, self.JOB(1))
        self.ask('PATCH', '/api/manage/services/shop', {'workers': 2}, self.JOB(2))
        self.registry('UPDATE outbox SET created=created-1200')
        self.wire.on()
        self.finished(self.JOB(2))
        found = self.until(lambda: (lambda j: j if j['status'] == 'confirm' else None)(self.job(self.JOB(1))), 'did not ask')
        self.assertIn('Do it now?', found['note'])
        time.sleep(3)
        self.assertEqual(self.did('services.delete', 'start'), [])
        self.assertEqual(self.ask('POST', f'/api/manage/jobs/{self.JOB(1)}/confirm', {})[0], 200)
        self.finished(self.JOB(1))
        self.assertEqual(self.did('services.delete', 'start'), ['shop'])

    def test_a_new_change_does_not_overtake_one_that_waits(self):
        self.wire.off_and_noticed()
        self.ask('PATCH', '/api/manage/services/first', {'workers': 2}, self.JOB(1))
        self.wire.on()
        self.ask('PATCH', '/api/manage/services/second', {'workers': 4}, self.JOB(2))
        self.finished(self.JOB(2))
        self.assertEqual(self.did('services.config.set', 'start'), ['first', 'second'])

    def test_a_job_that_waited_too_long_is_not_done(self):
        self.wire.off_and_noticed()
        self.ask('PATCH', '/api/manage/services/shop', {'workers': 2}, self.JOB(1))
        self.registry('UPDATE outbox SET until=1')
        self.finished(self.JOB(1), 'expired')
        self.wire.on()
        self.until(lambda: self.ask('GET', '/api/manage/services')[0] == 200, 'never came back')
        self.assertEqual(self.did('services.config.set', 'start'), [])

    def test_whoever_lost_their_access_meanwhile_has_nothing_done(self):
        with sqlite3.connect(self.home / 'monitor.sqlite3', timeout=20) as db:
            db.execute("INSERT INTO accounts(id,username,role,created_at) VALUES('maya','maya','user',1)")
            db.execute("INSERT INTO grants(account_id,server_id,kind,name,perms) VALUES('maya','*','service','shop','[\"read\",\"deploy\"]')")
        self.assertEqual(self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(1), 'maya')[0], 202)
        self.finished(self.JOB(1))
        self.wire.off_and_noticed()
        self.assertEqual(self.ask('POST', '/api/manage/services/shop/redeploy', SOURCE, self.JOB(2), 'maya')[1]['data']['status'], 'waiting')
        with sqlite3.connect(self.home / 'monitor.sqlite3', timeout=20) as db:
            db.execute("DELETE FROM grants WHERE account_id='maya'")
        self.wire.on()
        self.assertIn('Not done', self.finished(self.JOB(2), 'failed')['result']['error'])
        self.assertEqual(self.did('services.redeploy', 'start'), ['shop'])

    def test_a_password_that_is_shown_once_is_kept_nowhere(self):
        status, body = self.ask('POST', '/api/manage/databases/db', {'name': 'main'}, self.JOB(1))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['data']['password'], 'shown-once')
        self.assertEqual(self.job(self.JOB(1))['result']['data'], {'shown_once': True})
        for path in [self.home / 'control.sqlite3', *(self.home / 'jobs').rglob('*')]:
            if path.is_file():
                self.assertNotIn(b'shown-once', path.read_bytes(), path)


if __name__ == '__main__':
    unittest.main()
