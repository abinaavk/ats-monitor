"""A site moved between two servers by the real Monitor: its page's API, its control service, its signed channel, and the real ATS of
each server with real PostgreSQL (the servers of ATS's tests/machine.py). Not part of the ordinary tests: needs root, PostgreSQL's
server programs and an ATS checkout with ats_move.py.

ATS_MODULE_DIR=../ats python3 tests/move_rehearsal.py
"""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
ATS_DIR = Path(os.environ.get('ATS_MODULE_DIR') or ROOT.parent / 'ats').resolve()
os.environ['ATS_AGENT_ALLOW_HTTP'] = '1'
sys.path[:0] = [str(ATS_DIR / 'tests'), str(ATS_DIR)]
import machine  # noqa: E402

MONITOR = '''
import asyncio, json, logging, threading
from werkzeug.serving import make_server
import app as host, cluster_support, moves
logging.getLogger('werkzeug').setLevel(logging.ERROR)
host.app.config['SESSION_COOKIE_SECURE'] = False
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('Rehearsal')
server = make_server('127.0.0.1', 0, host.app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
print(json.dumps([f'http://127.0.0.1:{server.server_port}', [store.make_join_code(10, None)[0] for _ in range(2)]]), flush=True)
asyncio.run(moves.worker(store))
'''


class WithMonitor(unittest.TestCase):
    more = {}                                                 # further settings of the Monitor

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = dict(os.environ, PYTHONPATH=str(ROOT), ATS_MODULE_DIR=str(ATS_DIR), MONITOR_CONTROL_DB=folder.name + '/registry.sqlite3', ATS_SECURITY_DB=folder.name + '/security.sqlite3',
                   ATS_ACCESS_PASSWORD='password', ATS_MONITOR_JOBS_DIR=folder.name + '/jobs', NO_PROXY='*', no_proxy='*', MONITOR_AGENT_HOLD='5',
                   **{k: v.replace('FOLDER', folder.name) for k, v in getattr(self, 'more', {}).items()})
        self.folder = Path(folder.name)
        self.monitor = subprocess.Popen([sys.executable, '-c', MONITOR], env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=open(folder.name + '/monitor.log', 'w'), text=True)
        self.addCleanup(self.monitor.kill)
        line = self.monitor.stdout.readline()
        self.assertTrue(line, (self.folder / 'monitor.log').read_text()[-2000:])
        self.url, codes = json.loads(line)
        self.world = machine.World(self, monitor=(self.url, codes))
        self.web = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        page = self.web.open(self.url + '/login').read().decode()
        self.web.open(self.url + '/login', urllib.parse.urlencode({'password': 'password', 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}).encode())
        self.home, self.cloud = self.world.machine('home'), self.world.machine('cloud')

    def ask(self, method, path='', body=None, target=None):
        headers = {'X-Requested-With': 'ats-monitor', 'Origin': self.url, 'Sec-Fetch-Site': 'same-origin', 'Content-Type': 'application/json'}
        if target:
            headers['X-ATS-Target'] = target.id
        request = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, headers, method=method)
        try:
            with self.web.open(request, timeout=90) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b'{}')

    def until(self, check, seconds, what):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = check()
            if value:
                return value
            time.sleep(.5)
        self.fail(f"{what} did not happen in {seconds} seconds\n{json.dumps(self.state())[:3000]}\n" + (self.folder / 'monitor.log').read_text()[-3000:])


    def state(self):
        return None


class Rehearsal(WithMonitor):
    def state(self):
        listed = self.ask('GET', '/api/moves')[1]['data']['moves']
        return listed[0] if listed else None

    def test_there_and_back_and_the_old_copy_deleted(self):
        for server in (self.home, self.cloud):
            server.api('databases.setup')
        self.home.api('services.deploy', dict(name='demo', domain='demo.example.com', repo_url=machine.REPO, runtime='node', env={'SECRET': 'only-here'}))
        self.home.api('databases.create', {'name': 'notes'})
        self.home.api('databases.link', {'name': 'notes', 'service': 'demo'})
        writer = machine.Writer(self.world)
        status, found = self.ask('GET', f'/api/moves/check?from={self.home.id}&to={self.cloud.id}&service=demo')
        self.assertEqual((status, found['data']['problems']), (200, []), found)
        self.assertEqual(self.ask('POST', '/api/moves', {'service': 'demo', 'from': self.home.id, 'to': self.cloud.id})[0], 202)
        seen = set()

        def done(state='moved'):
            m = self.state()
            seen.update(m['lines'] if m else [])
            self.assertNotEqual(m and m['state'], 'failed', m)
            return m if (m or {}).get('state') == state else None
        moved = self.until(done, 240, 'the move')
        self.assertEqual([m.name for m, _ in self.world.serving()], ['cloud'])
        print(f"\n  there: away {moved['away']} s as measured by ATS, {max(writer.gaps or [0]):.1f} s for a visitor")
        self.assertEqual(moved['notes'], [])
        writer.gaps.clear()

        # What a browser may not ask for, whoever is signed in.
        for op in ('read', 'ask', 'status'):
            self.assertEqual(self.ask('POST', '/api/manage/move/' + op, {'id': moved['id']}, self.home)[0], 404)

        self.assertEqual(self.ask('POST', f"/api/moves/{moved['id']}/action", {'action': 'back'})[0], 202)
        back = self.until(lambda: (lambda m: m if m and m['state'] == 'moved' and m['id'] != moved['id'] else None)(self.state()), 240, 'the move back')
        writer.end()
        self.assertEqual([m.name for m, _ in self.world.serving()], ['home'])
        print(f"  back: away {back['away']} s as measured by ATS, {max(writer.gaps or [0]):.1f} s for a visitor; {len(writer.saved)} writes, none lost")
        self.assertEqual(writer.two, 0)
        status, value = self.world.visit()
        for place in ('lite', 'big', 'files'):
            self.assertEqual(sorted(set(writer.saved) - set(value[place])), [], place)

        self.assertEqual(self.ask('POST', f"/api/moves/{back['id']}/action", {'action': 'delete', 'confirm': 'x'})[0], 400)
        self.assertEqual(self.ask('POST', f"/api/moves/{back['id']}/action", {'action': 'delete', 'confirm': 'demo'})[0], 200)
        self.until(lambda: self.state() is None, 120, 'the delete')
        self.assertEqual(self.cloud.api('services.list')['services'], [])
        self.assertEqual(self.cloud.api('databases.list')['databases'], [])
        self.assertEqual([m.name for m, _ in self.world.serving()], ['home'])
        stored = b''.join(p.read_bytes() for p in self.folder.rglob('*') if p.is_file())
        self.assertNotIn(b'only-here', stored)                                # the site's settings passed through, and nothing of them stayed


if __name__ == '__main__':
    unittest.main()
