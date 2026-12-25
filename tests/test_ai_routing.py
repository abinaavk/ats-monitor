"""AI access through the Monitor: an AI request on a server goes ATS → Monitor → target ATS, the Monitor's rule for the
pair of servers is checked, and the target's own AI access rules still apply.

Runs a real Monitor (control mode) and a real ATS agent from the sibling ATS checkout in separate processes. The ATS's
operation runner is replaced by a stub that echoes, so nothing is deployed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ATS_DIR = Path(os.environ.get('ATS_MODULE_DIR') or ROOT.parent / 'ats')
sys.path.insert(0, str(ROOT))

MONITOR = r'''
import json, os, subprocess, sys, threading, time
from pathlib import Path
from werkzeug.serving import make_server
import app as host
import cluster_support
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('Test Monitor')
code, _ = store.make_join_code(10, None)
server = make_server('127.0.0.1', 0, host.app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f'http://127.0.0.1:{server.server_port}'
work = Path(sys.argv[3])
agent = subprocess.Popen([sys.executable, sys.argv[1], url, code], env=dict(os.environ, ATS_CLUSTER_DB=sys.argv[2], WORK=str(work)),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out = {}
try:
    deadline = time.time() + 60
    while time.time() < deadline and not (work / 'first.json').exists():
        time.sleep(0.1)
    sid = store.servers()[0]['id']
    store.set_ai_rule(sid, sid, 'read', 'off')
    (work / 'rule-set').write_text('1')
    while time.time() < deadline and not (work / 'second.json').exists():
        time.sleep(0.1)
    out['jobs'] = [(j['op'], j['state']) for j in store.ai_jobs()]
    out['rules'] = store.ai_rules()['pairs'][0]['rules']
finally:
    agent.terminate()
    try:
        _, err = agent.communicate(timeout=10)
    except Exception:
        err = ''
    out['agent_err'] = err[-600:]
print('RESULT ' + json.dumps(out))
'''

AGENT = r'''
import asyncio, json, os, sys, threading, time
from pathlib import Path
os.environ['ATS_AGENT_ALLOW_HTTP'] = '1'
os.environ['ATS_GITHUB_CLI'] = 'off'
sys.path.insert(0, os.environ['ATS_DIR'])
import ats_agent, ats_cluster, ats_ai_access
work = Path(os.environ['WORK'])
store = ats_cluster.Store(os.environ['ATS_CLUSTER_DB'])
ats_agent.join(store, sys.argv[1], sys.argv[2], name='build-box')
ats_ai_access.save(store, {'enabled': True, 'rules': {'delete': 'off'}})
ran = []

async def runner(op, args, emit):
    ran.append(op)
    await emit({'t': 'log', 'm': 'running ' + op})
    return {'t': 'result', 'ok': True, 'data': {'op': op, 'args': args}}

loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()
server = ats_ai_access.Server(store, runner, {0})
ats_ai_access.REMOTE.update(server=server, loop=loop)
agent = ats_agent.Agent(store, hold=2)
threading.Thread(target=agent.run, daemon=True).start()
for _ in range(200):
    if getattr(agent, 'last_ok', None):
        break
    time.sleep(0.05)
first = {
    'list': ats_agent.ai_request(store, 'services.list', {}, None, 'tester'),
    'delete': ats_agent.ai_request(store, 'services.delete', {'name': 'shop'}, None, 'tester'),
    'unknown_op': ats_agent.ai_request(store, 'ats.update', {}, None, 'tester'),
    'other_server': ats_agent.ai_request(store, 'services.list', {}, 'nowhere', 'tester'),
    'ran': list(ran),
}
(work / 'first.json').write_text(json.dumps(first))
while not (work / 'rule-set').exists():
    time.sleep(0.1)
second = {'list': ats_agent.ai_request(store, 'services.list', {}, 'build-box', 'tester'), 'ran': list(ran)}
(work / 'second.json').write_text(json.dumps(second))
time.sleep(30)
'''


@unittest.skipUnless((ATS_DIR / 'ats_agent.py').is_file() and 'ai_request' in (ATS_DIR / 'ats_agent.py').read_text(),
                     'needs a sibling ATS checkout with AI routing (ats_agent.ai_request)')
class AiThroughTheMonitor(unittest.TestCase):
    def test_requests_follow_the_monitor_rules_and_the_targets_own_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'agent.py'
            script.write_text(AGENT)
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'control.sqlite3'), ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'),
                       ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='x', ATS_HOME=tmp, MONITOR_AGENT_HOLD='2', ATS_DIR=str(ATS_DIR),
                       PYTHONPATH=str(ROOT))
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', MONITOR, str(script), str(Path(tmp) / 'ats.sqlite3'), tmp],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
            line = next((l for l in done.stdout.splitlines() if l.startswith('RESULT ')), None)
            self.assertIsNotNone(line, done.stderr[-2000:])
            out = json.loads(line[7:])
            first = json.loads((Path(tmp) / 'first.json').read_text())
            second = json.loads((Path(tmp) / 'second.json').read_text())
        # Allowed by the Monitor (same server) and by the server's own rules: it runs, with the progress log.
        self.assertTrue(first['list']['ok'], first)
        self.assertEqual(first['list']['data']['op'], 'services.list')
        self.assertIn('running services.list', first['list']['log'])
        # The server's own rule turns delete off: the Monitor passes it on, the target refuses it.
        self.assertFalse(first['delete']['ok'])
        self.assertEqual(first['delete']['code'], 'denied')
        # Not an AI operation at all: refused at the Monitor.
        self.assertEqual(first['unknown_op']['code'], 'denied')
        # An unknown target server.
        self.assertFalse(first['other_server']['ok'])
        self.assertEqual(first['ran'], ['services.list'])
        # After the Monitor turns "read" off for this server, nothing runs.
        self.assertFalse(second['list']['ok'])
        self.assertIn('does not let AI', second['list']['error'])
        self.assertEqual(second['ran'], ['services.list'])
        self.assertEqual(out['rules']['read'], 'off')
        self.assertIn(('services.list', 'done'), [tuple(j) for j in out['jobs']])


class AiRulesDefaults(unittest.TestCase):
    def test_same_server_is_allowed_and_other_servers_are_off_until_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'c.sqlite3'), PYTHONPATH=str(ROOT))
            env.pop('ATS_MODULE_DIR', None)
            code = r'''
import json, secrets
import cluster_support
s = cluster_support.registry(cluster_support.Store)
s.configure_monitor('M')
a, b = secrets.token_hex(16), secrets.token_hex(16)
for sid, name in ((a, 'one'), (b, 'two')):
    c, _ = s.make_join_code(10, None)
    s.redeem_join(c, sid, name, secrets.token_hex(32), None)
out = {'self': s.ai_rule(a, a, 'deploy'), 'cross': s.ai_rule(a, b, 'read')}
try:
    s.ai_submit(a, b, 'services.list', {})
    out['submit'] = 'accepted'
except PermissionError as e:
    out['submit'] = 'refused'
s.set_ai_rule(a, b, 'read', 'allow')
out['after'] = s.ai_rule(a, b, 'read')
out['reverse'] = s.ai_rule(b, a, 'read')
out['job'] = bool(s.ai_submit(a, b, 'services.list', {}))
try:
    s.set_ai_rule(a, b, 'everything', 'allow'); out['bad'] = 'accepted'
except ValueError:
    out['bad'] = 'refused'
out['pairs'] = len(s.ai_rules()['pairs'])
print(json.dumps(out))
'''
            done = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        out = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else self.fail(done.stderr[-1500:])
        self.assertEqual(out, {'self': 'allow', 'cross': 'off', 'submit': 'refused', 'after': 'allow', 'reverse': 'off',
                               'job': True, 'bad': 'refused', 'pairs': 4})


if __name__ == '__main__':
    unittest.main()
