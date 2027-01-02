"""The live connections (terminal, a shell in a container) behind the tunnel: the browser is on https, the request arrives as plain http."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
# The whole app, in a process of its own: it keeps its sign-in database for as long as the process lives.
ASK = """
import json, sys
import app
client = app.app.test_client(use_cookies=False)
for headers in json.loads(sys.argv[1]):
    answer = client.get('/socket.io/?EIO=4&transport=polling', headers=dict({'Host': 'monitor.example.com', 'CF-Connecting-IP': '203.0.113.9'}, **headers))
    print('ANSWER', answer.status_code, 'not an accepted origin' in answer.get_data(as_text=True).lower())
"""
OPEN, REFUSED = '200 False', '400 True'


class LiveOriginTests(unittest.TestCase):
    def ask(self, *requests, secure=True):
        """What the first request of a live connection gets, with each of these headers."""
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_ACCESS_PASSWORD='x', ATS_HOME=tmp, ATS_SECURITY_DB=tmp + '/security.sqlite3', ATS_COOKIE_SECURE=str(secure).lower(),
                       PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', ASK, json.dumps(requests)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        return [line.removeprefix('ANSWER ') for line in done.stdout.splitlines() if line.startswith('ANSWER ')]

    def test_only_the_public_https_address_may_open_one(self):
        others = ('https://evil.example.net', 'https://site.example.com', 'http://monitor.example.com', 'https://monitor.example.com:8443', 'null')
        forged = {'Origin': 'https://evil.example.net', 'X-Forwarded-Host': 'evil.example.net', 'X-Forwarded-Proto': 'https'}
        answers = self.ask({'Origin': 'https://monitor.example.com'}, {}, *({'Origin': o} for o in others), forged)      # {}: the first request of a page has no Origin
        self.assertEqual(answers, [OPEN, OPEN] + [REFUSED] * (len(others) + 1))

    def test_a_monitor_without_https_keeps_its_own_address(self):
        self.assertEqual(self.ask({'Origin': 'http://monitor.example.com'}, {'Origin': 'https://monitor.example.com'}, secure=False), [OPEN, REFUSED])


if __name__ == '__main__':
    unittest.main()
