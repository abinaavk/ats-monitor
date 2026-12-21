"""Under gunicorn's gevent worker, a subprocess can only be started from the event loop, never from a gevent threadpool
thread ("child watchers are only available on the default loop"). Updating this server and AI sessions here both start
one (the ATS CLI, tmux). This runs the real code paths in a child Python that is monkey-patched like the Monitor."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

CHILD = r'''
from gevent import monkey; monkey.patch_all()
import json, os, subprocess, sys, types
sys.path.insert(0, os.environ['MONITOR_ROOT'])
from flask import Flask
import ai_sessions, fleet_api, manage_api

out = {}
app = Flask(__name__)
app.config['ATS_SECURITY_DB'] = os.environ['SECURITY_DB']

# 1. The hazard itself: a subprocess from a threadpool thread fails, so this child reproduces the Monitor's conditions.
try:
    fleet_api.offload(subprocess.run, ['true'])
    out['threadpool_subprocess'] = 'ok'
except TypeError as exc:
    out['threadpool_subprocess'] = 'TypeError'

# 2. Update on this server: the ATS CLI is started and gets its arguments.
with app.test_request_context('/'):
    response = fleet_api.update_local({'name': 'Local'})
    out['update'] = response.get_json()

# 3. AI sessions: tmux (launch state) on the event loop, the list itself in a worker thread with that state passed in.
fake = types.ModuleType('ats_ai_sessions')
def launch_state():
    subprocess.run(['true'], check=True)            # like tmux list-panes
    return ({'available': True, 'tools': {'claude': True}}, [])
def collect(limit, launch=None):
    assert launch is not None, 'collect must get the launch state, not start tmux in a worker thread'
    return {'sessions': [], 'counts': {}, 'tokens': {}, 'launch': launch[0]}
fake.launch_state, fake.collect = launch_state, collect
sys.modules['ats_ai_sessions'] = fake
ai_sessions.collector = lambda: fake
ai_sessions.servers = lambda: [{'id': 'local', 'name': 'Local', 'local': True, 'connected': True, 'secret': None}]
with app.test_request_context('/api/ai-sessions'):
    body = ai_sessions.api_ai_sessions().get_json()
    out['ai_launch'] = body['servers'][0].get('launch')

# 4. Starting an AI session here runs the ATS CLI the same way.
out['ai_start'] = ai_sessions._control('ai.start', {'tool': 'claude'}, {'local': True})
print(json.dumps(out))
'''

STUB = r'''import json, sys
args = json.load(sys.stdin)
print(json.dumps({'t': 'result', 'ok': True, 'data': {'op': sys.argv[-1], 'args': args,
      'ats': {'changed': True, 'before': 'aaaaaaa', 'after': 'bbbbbbb'}, 'restart': ['ats.service']}}))
'''


class GeventSubprocessTests(unittest.TestCase):
    def test_local_update_and_ai_sessions_start_their_subprocesses_on_the_event_loop(self):
        try:
            import gevent  # noqa: F401
        except ImportError:
            self.skipTest('gevent is not installed here')
        with tempfile.TemporaryDirectory() as temp:
            stub = Path(temp) / 'cli.py'; stub.write_text(STUB)
            env = dict(os.environ, MONITOR_ROOT=str(ROOT), SECURITY_DB=str(Path(temp) / 'security.db'),
                       ATS_CLI=f'{sys.executable} {stub}', ATS_MODULE_DIR=os.environ.get('ATS_MODULE_DIR', str(ROOT.parent / 'ats')))
            result = subprocess.run([sys.executable, '-c', CHILD], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(out['threadpool_subprocess'], 'TypeError')          # the hazard is real in this child
        self.assertTrue(out['update']['ok'], out)
        self.assertEqual(out['update']['result']['op'], 'ats.update')
        self.assertIn('also_restart', out['update']['result']['args'])          # the arguments arrived (they were lost before)
        self.assertTrue(out['ai_launch']['available'], out)
        self.assertEqual(out['ai_start']['op'], 'ai.start')


if __name__ == '__main__':
    unittest.main()
