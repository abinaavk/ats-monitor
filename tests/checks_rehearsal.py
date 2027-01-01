"""Pushes that wait for their checks, all the way: a signed push to the real Monitor, its real worker, a pretend GitHub, and the real ATS of
a server that pulls with real git. Not part of the ordinary tests: needs what tests/move_rehearsal.py needs.

ATS_MODULE_DIR=../ats python3 tests/checks_rehearsal.py
"""
import hashlib
import hmac
import http.server
import json
import threading
import unittest
import urllib.error
import urllib.request

import move_rehearsal
from move_rehearsal import machine

SECRET = '3' * 64
move_rehearsal.MONITOR = move_rehearsal.MONITOR.replace('asyncio.run(moves.worker(store))', '''
import os, ats_routing, deploy_checks, github_api, hooks_runtime
github_api.GITHUB_API = os.environ['PRETEND_GITHUB']
deploy_checks.SETTLE, deploy_checks.PAUSE_PUBLIC, deploy_checks.STARTS, deploy_checks.AGAIN = 2, 5, 8, 3
hooks_runtime.checks = deploy_checks
asyncio.run(ats_routing.worker(hooks_runtime))''')


class Checks(move_rehearsal.WithMonitor):
    def setUp(self):
        self.checks, self.workflow = {}, 'on: push'
        world = self

        class GitHub(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                path, answer = self.path.split('?')[0], {}
                if path.endswith('/check-runs'):
                    answer = {'check_runs': [{'id': 1, 'name': 'tests', 'status': 'completed' if c != 'running' else 'in_progress', 'conclusion': c if c != 'running' else None}
                                             for c in [world.checks.get(path.split('/')[-2])] if c]}
                elif path.endswith('/workflows') and 'contents' in path:
                    answer = [{'name': 't.yml', 'path': '.github/workflows/t.yml'}]
                elif path.endswith('t.yml'):
                    answer = {'content': __import__('base64').b64encode(world.workflow.encode()).decode()}
                raw = json.dumps(answer).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.more = {'PRETEND_GITHUB': f'http://127.0.0.1:{server.server_port}'}
        super().setUp()

    def push(self, version):
        sha = self.world.push(version)
        body = json.dumps({'repository': {'full_name': 'o/r'}, 'ref': 'refs/heads/main', 'after': sha}).encode()
        request = urllib.request.Request(self.url + '/webhook', body, {'Content-Type': 'application/json', 'X-GitHub-Event': 'push', 'X-GitHub-Delivery': f'd-{version}',
                                                                      'X-Hub-Signature-256': 'sha256=' + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as answer:
            self.assertEqual(answer.status, 202)
        return sha

    def version(self):
        status, value = self.world.visit()
        return value['version'] if status == 200 else None

    def waiting(self):
        return self.ask('GET', '/api/pushes/waiting')[1]['data']['waiting']

    def test_only_what_passed_goes_live(self):
        import ats_cluster
        self.home.api('services.deploy', dict(name='demo', domain='demo.example.com', repo_url=machine.REPO, runtime='node'))
        self.world.cf.add_record('example.com', 'CNAME', 'demo.example.com', next(t for t, _ in self.home.connectors()) + '.cfargotunnel.com', True)
        ats_cluster.Store(str(self.folder / 'registry.sqlite3')).mapping('o/r', self.home.id, 'demo', 'main', SECRET)
        self.until(lambda: self.version() == 1, 30, 'the site')

        # Running, then a newer push that is not checked yet: what passed goes live, and not the newer one.
        two = self.push(2)
        self.checks[two] = 'running'
        self.until(lambda: [w['text'] for w in self.waiting()] == ['Waiting for the checks at GitHub (tests)'], 30, 'the wait')
        three = self.push(3)
        self.checks[three] = 'running'
        self.checks[two] = 'success'
        self.until(lambda: self.version() == 2, 60, 'version 2')

        # It fails: held, and the site goes on. Run again and passed: live without anybody.
        self.checks[three] = 'failure'
        self.until(lambda: [w['held'] for w in self.waiting()] == [True], 60, 'the hold')
        self.assertEqual(self.version(), 2)
        self.checks[three] = 'success'
        self.until(lambda: self.version() == 3, 90, 'version 3')

        # GitHub starts nothing: held with the reason, and Deploy anyway puts it live.
        self.push(4)
        held = self.until(lambda: [w for w in self.waiting() if w['held']], 60, 'the second hold')
        self.assertIn('did not start the checks', held[0]['text'])
        self.assertEqual(self.version(), 3)
        self.assertEqual(self.ask('POST', '/api/pushes/release', {'repository': 'o/r'})[0], 200)
        self.until(lambda: self.version() == 4, 60, 'version 4')

        # A repository without checks for pushes does not wait.
        self.workflow = 'on: pull_request'
        self.push(5)
        self.until(lambda: self.version() == 5, 60, 'version 5')
        self.assertEqual(self.waiting(), [])


if __name__ == '__main__':
    unittest.main()
