"""What makes the pages quick, and that it never changes an answer: a program that is ready (warm.py), files the browser keeps and
compressed answers (delivery.py), and one question to systemd for all services."""
import gzip
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask, Response, jsonify, render_template, render_template_string

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import delivery
import warm

HEADLESS = """import json, os, sys
def main(script):
    import helper
    args = json.load(sys.stdin)
    if args.get('die'): os._exit(3)
    if args.get('wait'):
        import time; time.sleep(args['wait'])
    print(json.dumps({'op': sys.argv[2], 'args': args, 'pid': os.getpid(), 'value': helper.VALUE, 'count': len(helper.SEEN)}))
    helper.SEEN.append(1)
    return 0
"""


class WarmTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        (self.root / 'tmp').mkdir()
        (self.root / 'ats').mkdir()
        (self.root / 'ats' / 'app.py').write_text('')
        (self.root / 'ats' / 'ats_headless.py').write_text(HEADLESS)
        (self.root / 'ats' / 'helper.py').write_text("VALUE = 'old'\nSEEN = []\n")
        self.command = [sys.executable, str(self.root / 'ats' / 'app.py')]
        for patched in (patch.dict(os.environ, {'TMPDIR': str(self.root / 'tmp'), 'ATS_TEST': '1'}), patch.object(tempfile, 'tempdir', str(self.root / 'tmp')), patch.dict(warm._started, clear=True)):
            patched.start()
            self.addCleanup(patched.stop)
        os.environ.pop('ATS_MONITOR_WARM', None)
        self.addCleanup(self.end)

    def end(self):
        for line in subprocess.run(['pgrep', '-f', f'warm.py ats {self.root}'], capture_output=True, text=True).stdout.split():
            os.kill(int(line), signal.SIGKILL)

    def ask(self, timeout=10, **args):
        said = warm.ask('ats', self.command, {'op': 'x.list', 'input': json.dumps(args)}, timeout)
        return said and json.loads(json.loads(said)['out'])

    def started(self, **args):
        warm.ready('ats', self.command)
        for _ in range(200):
            said = self.ask(**args)
            if said:
                return said
            time.sleep(0.05)
        self.fail('it never answered')

    def test_it_answers_like_the_program_and_remembers_nothing(self):
        self.assertIsNone(self.ask())                                         # none is ready yet: the caller starts the program itself
        first, second = self.started(a=1), self.ask(a='ü' * 100000)
        self.assertEqual((first['op'], first['args'], second['args']), ('x.list', {'a': 1}, {'a': 'ü' * 100000}))
        self.assertNotEqual(first['pid'], second['pid'])
        self.assertEqual((first['count'], second['count']), (0, 0))

    def test_no_answer_is_never_taken_for_one(self):
        self.started()
        self.assertIsNone(self.ask(die=True))
        self.assertIsNotNone(self.ask())                                      # one that broke does not take the rest with it
        with self.assertRaises(TimeoutError):
            self.ask(timeout=0.3, wait=3)

    def test_changed_code_is_loaded_again(self):
        self.assertEqual(self.started()['value'], 'old')
        (self.root / 'ats' / 'helper.py').write_text("VALUE = 'newer'\nSEEN = []\n")
        self.assertIsNone(self.ask())                                         # it ends instead of answering with the old code
        self.assertEqual(self.started()['value'], 'newer')

    def test_other_settings_are_another_program(self):
        self.started()
        with patch.dict(os.environ, {'ATS_CONFIG_FILE': '/elsewhere.yml'}):
            self.assertIsNone(self.ask())

    def test_only_one_stays_and_its_socket_is_private(self):
        self.started()
        for _ in range(3):
            warm._started.clear()
            warm.ready('ats', self.command)
        time.sleep(0.6)
        self.assertEqual(len(subprocess.run(['pgrep', '-f', f'warm.py ats {self.root}'], capture_output=True, text=True).stdout.split()), 1)
        folder = Path(warm._folder(False))
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual({p.stat().st_mode & 0o777 for p in folder.iterdir() if p.is_socket()}, {0o600})
        folder.chmod(0o777)                                                   # a folder others can write to is not used
        self.assertIsNone(self.ask())

    def test_it_ends_when_what_it_belongs_to_is_gone(self):
        (self.root / 'home').mkdir()
        with patch.dict(os.environ, {'ATS_HOME': str(self.root / 'home')}):
            self.started()
            (self.root / 'home').rmdir()
            for _ in range(80):
                if not subprocess.run(['pgrep', '-f', f'warm.py ats {self.root}'], capture_output=True).stdout:
                    return
                time.sleep(0.1)
        self.fail('it still runs')

    def test_it_can_be_switched_off_and_leaves_other_commands_alone(self):
        self.assertEqual(warm._parts(['sudo', '-n', 'python3', '/x/app.py']), (True, ['python3', '/x/app.py']))
        for command in (['ats'], ['python3', 'app.py'], ['ssh', 'host', 'python3', '/x/app.py']):
            self.assertIsNone(warm._parts(command)[1])
        with patch.dict(os.environ, {'ATS_MONITOR_WARM': '0'}):
            warm.ready('ats', self.command)
            self.assertIsNone(self.ask())
        self.assertFalse((self.root / 'tmp' / f'ats-ready-{os.geteuid()}').exists())


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.static = Path(holder.name)
        (self.static / 'js').mkdir()
        (self.static / 'js' / 'a.js').write_text('let a = 1;' * 300)
        (self.static / 'icon.png').write_bytes(bytes(range(256)) * 20)
        app = Flask(__name__, static_folder=str(self.static), static_url_path='/static')
        delivery.init_app(app)
        app.add_url_rule('/', 'page', lambda: render_template_string('<script src="/static/js/a.js"></script><img src="/static/icon.png"><a href="/static/none.js">/static/js/a.js</a>'))
        app.add_url_rule('/api/many', 'many', lambda: jsonify(list(range(2000))))
        app.add_url_rule('/api/few', 'few', lambda: jsonify(1))
        app.add_url_rule('/agent/v1/x', 'agent', lambda: jsonify(list(range(2000))))
        app.add_url_rule('/api/stream', 'stream', lambda: Response((str(i) for i in range(3)), mimetype='text/plain'))
        self.http = app.test_client()
        self.packed = {'Accept-Encoding': 'gzip'}

    def address(self):
        return self.http.get('/').get_data(as_text=True).split('src="')[1].split('"')[0]

    def test_a_file_is_kept_until_it_changes(self):
        first = self.address()
        self.assertRegex(first, r'^/static/js/a\.js\?v=[0-9a-f]{12}$')
        self.assertEqual(self.http.get(first).headers['Cache-Control'], 'public, max-age=31536000, immutable')
        for asked in ('/static/js/a.js', '/static/js/a.js?v=000000000000'):    # an address without the right mark is asked about each time
            self.assertNotIn('immutable', self.http.get(asked).headers['Cache-Control'])
        (self.static / 'js' / 'a.js').write_text('let b = 2;' * 400)
        second = self.address()
        self.assertNotEqual(first, second)
        self.assertEqual(gzip.decompress(self.http.get(second, headers=self.packed).data), b'let b = 2;' * 400)
        self.assertNotIn('immutable', self.http.get(first).headers['Cache-Control'])

    def test_only_what_exists_gets_a_mark(self):
        page = self.http.get('/').get_data(as_text=True)
        self.assertIn('href="/static/none.js"', page)
        self.assertIn('>/static/js/a.js<', page)
        self.assertEqual(self.http.get('/static/../test_speed.py').status_code, 404)

    def test_answers_are_compressed_for_who_reads_that(self):
        for path in ('/api/many', '/static/js/a.js'):
            plain, packed = self.http.get(path, headers={'Accept-Encoding': 'identity'}), self.http.get(path, headers=self.packed)
            self.assertEqual((plain.headers.get('Content-Encoding'), packed.headers.get('Content-Encoding')), (None, 'gzip'))
            self.assertEqual(gzip.decompress(packed.data), plain.data)
            self.assertLess(len(packed.data), len(plain.data) / 2)
            self.assertEqual(int(packed.headers['Content-Length']), len(packed.data))
            self.assertIn('Accept-Encoding', plain.headers['Vary'])
        again = self.http.get('/static/js/a.js', headers={**self.packed, 'If-None-Match': packed.headers['ETag']})
        self.assertEqual((again.status_code, again.data), (304, b''))
        for path in ('/api/few', '/agent/v1/x', '/api/stream', '/static/icon.png'):
            self.assertNotIn('Content-Encoding', self.http.get(path, headers=self.packed).headers, path)

    def test_every_script_and_style_of_the_page_gets_one(self):
        app = Flask(__name__, static_folder=str(ROOT / 'static'))
        text = (ROOT / 'templates' / 'index.html').read_text()
        named = delivery.NAMED.sub(lambda m: m[1] + '?v=' + (delivery.mark(app, m[1].removeprefix('/static/')) or self.fail(m[1])), text)
        self.assertNotRegex(named, r'(src|href)="/static/[^"?]+\.(js|css)"')


SYSTEMCTL = """#!/usr/bin/env python3
import os, sys
open(os.environ['ASKED'], 'a').write('x')
names = sys.argv[3:]
if 'broken' in names and len(names) > 1: sys.exit(1)
print('\\n'.join({'web': 'active', 'broken': ''}.get(n, 'inactive') for n in names)); sys.exit(0 if 'web' in names else 3)
"""
STATES = """import json, app
print(json.dumps([app.systemd_states(iter(x)) for x in (['web', 'off', 'web'], [], ['web', 'broken', 'off'])]))
first = app._cpu_since_last_process(); import time; start = time.time(); again = app._cpu_since_last_process()
print(json.dumps([0 <= first <= 100, again == first, time.time() - start < 0.2]))
"""


class VersionTests(unittest.TestCase):
    def test_every_answer_names_the_version_of_the_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            for folder, name in (('templates', 'index.html'), ('static', 'a.js')):
                (Path(tmp) / folder).mkdir()
                (Path(tmp) / folder / name).write_text('{{ monitor_version }}')

            def answers():
                app = Flask('pages', root_path=tmp)
                delivery.init_app(app)
                app.add_url_rule('/', 'page', lambda: render_template('index.html'))
                app.add_url_rule('/api/x', 'x', lambda: (jsonify(ok=False), 503))
                page, answer, file = (app.test_client().get(path) for path in ('/', '/api/x', '/static/a.js'))
                self.assertEqual(page.text, page.headers['X-Monitor-Version'])
                self.assertNotIn('X-Monitor-Version', file.headers)                     # a file is kept by the browser, and would name an old one
                file.close()
                return answer.headers['X-Monitor-Version']
            first = answers()
            self.assertEqual(first, answers())                                          # a restart alone is no new version
            (Path(tmp) / 'static' / 'a.js').write_text('let b;')
            self.assertNotEqual(first, answers())


class HostTests(unittest.TestCase):
    def test_all_services_in_one_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'systemctl').write_text(SYSTEMCTL)
            os.chmod(f'{tmp}/systemctl', 0o755)
            env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", ASKED=f'{tmp}/asked', ATS_SECURITY_DB=f'{tmp}/security.sqlite3', ATS_ACCESS_PASSWORD='password',
                       ATS_MONITOR_JOBS_DIR=f'{tmp}/jobs', ATS_HOME=tmp, ATS_MONITOR_HEADLESS='1')
            done = subprocess.run([sys.executable, '-c', STATES], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            states, cpu = map(json.loads, done.stdout.splitlines()[-2:])
            self.assertEqual(states, [{'web': 'active', 'off': 'inactive'}, {}, {'web': 'active', 'broken': '', 'off': 'inactive'}])
            self.assertEqual(Path(f'{tmp}/asked').read_text(), 'x' * 5)            # one for the first two, then one, and one for each when it refuses
            self.assertEqual(cpu, [True, True, True])


if __name__ == '__main__':
    unittest.main()
