"""Query parameters of the Monitor's own read routes and where a direct run listens.

The Monitor's `app` module is a process-wide singleton (it opens its security database at import), so it is never imported into the
test process: a cached import would keep pointing at a deleted temporary directory and break unrelated tests. The route check runs
in a subprocess with its own temporary directory instead.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launch

SCRIPT = r'''
import json, os, sys
import app as host
sizes = {}
for n in sys.argv[1:]:
    with host.app.test_request_context('/api/audit?n=' + n):         # the route function itself; sign-in is covered by the security tests
        data = host.api_audit().get_json()
    sizes[n] = len(data['entries'] if isinstance(data, dict) and 'entries' in data else data)
print(json.dumps(sizes))
'''


class AuditCountTests(unittest.TestCase):
    def test_a_junk_count_never_crashes_the_audit_route_and_is_always_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = [json.dumps({'action': f'A{i}', 'target': 't', 'user': 'u', 'timestamp': '2026-01-01T00:00:00'}) for i in range(1500)]
            (Path(tmp) / 'audit.trace').write_text('\n'.join(lines) + '\n')
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            values = ['abc', '', '1e3', '99999999999999999999', '-5', '0', '-0', ' 7', '3', '1000', '5000']
            done = subprocess.run([sys.executable, '-c', SCRIPT, *values], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        sizes = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(sizes['3'], 3)
        self.assertTrue(all(1 <= v <= 1000 for v in sizes.values()), sizes)        # never empty by accident, never the whole 1500-line file
        self.assertEqual((sizes['abc'], sizes['0'], sizes['-5']), (200, 1, 1))


class DirectRunBindTests(unittest.TestCase):
    def test_running_app_py_directly_listens_on_localhost_unless_told_otherwise(self):
        self.assertEqual(launch.direct_bind({}), ('127.0.0.1', 9998))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '127.0.0.1:9998'}), ('127.0.0.1', 9998))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '10.0.0.5:8080'}), ('10.0.0.5', 8080))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '[::1]:9001'}), ('::1', 9001))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': ' 0.0.0.0:9000 '}), ('0.0.0.0', 9000))        # an explicit choice is honoured
        for broken in ('', 'nonsense', ':9000', 'host:', 'host:abc', 'host:0', 'host:70000', 'host:-1', ':'):
            self.assertEqual(launch.direct_bind({'MONITOR_BIND': broken}), ('127.0.0.1', 9998), broken)     # never "everywhere" by accident
        source = (ROOT / 'app.py').read_text()
        self.assertNotIn("host='0.0.0.0'", source)
        self.assertIn('direct_bind()', source)


if __name__ == '__main__':
    unittest.main()
