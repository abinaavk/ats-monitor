"""docker/move.py for real: an older Monitor in legacy mode beside an ATS registry, moved into containers and back.

Needs root, a running Docker and the image (docker build -t ats-monitor .), so it is not one of the unit tests:

    sudo python3 tests/docker_move.py

systemctl is tests/fake_systemctl.py; everything else is real.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = {}
exec(compile((ROOT / 'control' / 'ats_cluster.py').read_text(), 'control_ats_cluster', 'exec'), CLUSTER)
SHOP_KEY, HOOK_KEY, PASSWORD = 'b' * 64, 'c' * 64, 'the old password 7'


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class MoveTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        ignore = shutil.ignore_patterns('.git', 'tests', 'android', 'instance', '__pycache__', 'docs', '.env')
        self.old, self.new = self.root / 'old-monitor', self.root / 'new-monitor'
        for place in (self.old, self.new):
            shutil.copytree(ROOT, place, ignore=ignore)
        transport = self.root / 'ats'
        shutil.copytree(ROOT / 'control', transport, ignore=ignore)
        for name in ('units', 'state', 'bin', 'etc-ats'):
            (self.root / name).mkdir(mode=0o700)
        self.port, self.trial = free_port(), free_port()
        self.registry = self.root / 'etc-ats' / 'cluster.sqlite3'
        store = CLUSTER['Store'](self.registry)
        self.node = store.configure('local', 'gaiaserver', webhook='hooks.example.com')
        with store.db() as db:
            db.execute('INSERT INTO servers(id,name,domain,secret) VALUES(?,?,?,?)', ('d' * 32, 'shop-box', 'https://shop.example.com', SHOP_KEY))
            db.execute('INSERT INTO routes VALUES(?,?,?,?,?)', ('me/site', self.node['id'], 'site', 'main', HOOK_KEY))
        self.before = hashlib.sha256(self.registry.read_bytes()).hexdigest()
        # A compose project of its own, and no build: the image is already there and this machine may not reach the package index.
        compose = (self.new / 'compose.yml').read_text()
        self.project = 'move-test-' + self.root.name[-6:].lower().replace('_', 'x')
        (self.new / 'compose.yml').write_text(compose.replace('name: ats-monitor', 'name: ' + self.project))
        real = shutil.which('docker')
        for name, text in {'systemctl': f'#!/bin/sh\nexec {sys.executable} {ROOT}/tests/fake_systemctl.py "$@"\n',
                           'docker': f'#!/bin/sh\ncase " $* " in *" build "*) exit 0;; esac\nexec {real} "$@"\n'}.items():
            (self.root / 'bin' / name).write_text(text)
            os.chmod(self.root / 'bin' / name, 0o755)
        self.env = dict(os.environ, PATH=f"{self.root}/bin:{os.environ['PATH']}", FAKE_UNITS=str(self.root / 'units'), FAKE_STATE=str(self.root / 'state'),
                        MONITOR_MOVE_STATE=str(self.root / 'moved' / 'state.json'), MONITOR_MOVE_ETC_ATS=str(self.root / 'etc-ats'), MONITOR_MOVE_WAIT='60')
        for name in ('MONITOR_CONTROL_DB', 'ATS_CLUSTER_DB', 'PYTHONPATH'):
            self.env.pop(name, None)
        (self.root / 'units' / 'ats-monitor.service').write_text(f'''[Service]
WorkingDirectory={self.old}
Environment="ATS_ACCESS_PASSWORD={PASSWORD}" "ATS_CLUSTER_DB={self.registry}" "ATS_MODULE_DIR={transport}" "ATS_HOME={self.root}"
Environment="PATH={Path(sys.executable).parent}:/usr/bin:/bin"
ExecStart={sys.executable} -m gunicorn --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker --workers 1 --bind 127.0.0.1:{self.port} app:app
''')
        self.addCleanup(self.compose, 'down', '-v', '--remove-orphans')
        self.addCleanup(self.systemctl, 'disable', '--now', 'ats-monitor.service')
        self.systemctl('daemon-reload')
        self.systemctl('enable', '--now', 'ats-monitor.service')
        self.wait(self.port, 404)

    def systemctl(self, *args):
        return subprocess.run(['systemctl', *args], env=self.env, capture_output=True, text=True, timeout=30)

    def compose(self, *args):
        return subprocess.run(['docker', 'compose', '--project-directory', str(self.new), *args], env=self.env, capture_output=True, text=True, timeout=90)

    def join_status(self, port):
        """404: the old Monitor. 400: one that accepts servers. None: nothing there."""
        request = urllib.request.Request(f'http://127.0.0.1:{port}/agent/v1/join', b'{}', {'Content-Type': 'application/json'})
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5)
        except urllib.error.HTTPError as error:
            return error.code
        except OSError:
            return None

    def wait(self, port, status):
        for _ in range(100):
            if self.join_status(port) == status:
                return
            time.sleep(0.2)
        log = self.root / 'state' / 'ats-monitor.service.log'
        self.fail(f'port {port} answers {self.join_status(port)} instead of {status}\n' + (log.read_text()[-1500:] if log.exists() else 'never started'))

    def people(self):
        """Someone with access to one service of this machine's ATS, and a key of theirs. Returns the key."""
        done = subprocess.run([sys.executable, '-c', '''
import json, sys, time, accounts, api_keys, security, flask
app = flask.Flask('x', root_path='.')
security.init_app(app, None)
with app.app_context(), security.database() as db:
    db.execute("INSERT INTO accounts(id,username,name,password_hash,role,api,created_at) VALUES('m1','maya','Maya','x','user',1,?)", (time.time(),))
    accounts.set_grants(db, 'm1', accounts.valid_grants([{'server': sys.argv[1], 'kind': 'service', 'name': 'site', 'perms': ['control']}]))
    api_keys.set_enabled(db, True)
    security.audit(db, 'before_the_move')
    print(api_keys.make(db, 'm1', 'from the old one', api_keys.valid_modes({'read': 'allow'}))[1])
''', self.node['id']], cwd=self.old, env=dict(self.env, ATS_SECURITY_DB=str(self.old / 'instance' / 'security.sqlite3')), capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def allowed(self, key):
        """What the API says this key may do, asked of the Monitor on the usual port."""
        request = urllib.request.Request(f'http://127.0.0.1:{self.port}/api/v1', headers={'Authorization': 'Bearer ' + key})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as answer:
            said = json.load(answer)
        said['data']['whoami'].pop('monitor')          # the Monitor's own name: before the move it was that of the server it ran on
        return said

    def tool(self, *args, code=0):
        done = subprocess.run([sys.executable, str(self.new / 'docker' / 'move.py'), *args], env=self.env, capture_output=True, text=True, timeout=200, stdin=subprocess.DEVNULL)
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, code, output)
        for secret in (SHOP_KEY, HOOK_KEY, PASSWORD, self.node['secret']):
            self.assertNotIn(secret, output)
        return output

    def inside(self, script):
        done = self.compose('exec', '-T', 'monitor', 'python', '-c', script)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_try_switch_back_and_switch_again(self):
        self.assertIn('gaiaserver (this machine) and shop-box, with 1 push mappings that arrive at hooks.example.com', self.tool('look', '--port', str(self.trial)))
        self.tool('switch', '--yes', code=1)                                                      # not before it was tried
        key = self.people()
        before = self.allowed(key)
        self.assertTrue(before['ok'])
        self.tool('try', '--url', 'https://monitor.invalid', '--port', str(self.trial))
        self.assertEqual((self.join_status(self.port), self.join_status(self.trial)), (404, 400))  # side by side
        with sqlite3.connect(self.old / 'instance' / 'security.sqlite3') as db:                     # a change made after the copy
            db.execute("INSERT INTO security_meta VALUES('later','yes')")
        self.tool('switch', code=1)                                                               # nobody there to say yes
        self.assertEqual(self.join_status(self.port), 404)
        out = self.tool('switch', '--yes')
        self.assertIn('Copied 1 other servers, 1 push mappings', out)
        self.assertEqual((self.join_status(self.port), self.join_status(self.trial)), (400, None))
        self.assertEqual(self.inside("import sqlite3; print(sqlite3.connect('/data/security.sqlite3').execute(\"SELECT value FROM security_meta WHERE key='later'\").fetchone()[0])"), 'yes')
        self.assertEqual(self.inside('import os; print(os.getuid(), oct(os.stat("/data/control.sqlite3").st_mode & 0o777), os.path.exists("/var/run/docker.sock"))'), '10001 0o600 False')
        self.assertEqual(self.allowed(key), before)                                               # accounts, what they may use, and API keys
        self.assertEqual(self.inside("import sqlite3; d=sqlite3.connect('/data/security.sqlite3'); print(d.execute(\"SELECT count(*) FROM security_audit WHERE action='before_the_move'\").fetchone()[0], *d.execute('SELECT server_id,name FROM grants').fetchone())"),
                         f"1 {self.node['id']} site")
        people = self.compose('exec', '-T', 'monitor', 'python', 'accounts_cli.py', 'list')            # the way back in, as docs/accounts.md gives it
        self.assertRegex(people.stdout, r'owner +owner\s+maya +user')
        listed = self.compose('exec', '-T', 'monitor', 'python', '/app/docker/start.py', 'servers')
        servers = listed.stdout
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(servers, r'gaiaserver +' + self.node['id'] + ' +waiting to join')
        self.assertRegex(servers, r'shop-box +d{32} +paired')
        self.assertEqual(hashlib.sha256(self.registry.read_bytes()).hexdigest(), self.before)      # the ATS's own registry was only read

        self.compose('exec', '-T', 'monitor', 'python', '-c', "import sqlite3; d=sqlite3.connect('/data/security.sqlite3'); d.execute(\"INSERT INTO security_meta VALUES('new','kept')\"); d.commit()")
        self.tool('back', '--yes')
        self.assertEqual(self.join_status(self.port), 404)
        self.assertIn('already took over once', self.tool('try', '--url', 'https://monitor.invalid', '--port', str(self.trial), code=1))
        self.assertIn('Keeping the data', self.tool('switch', '--yes'))
        self.assertEqual(self.inside("import sqlite3; print(sqlite3.connect('/data/security.sqlite3').execute(\"SELECT value FROM security_meta WHERE key='new'\").fetchone()[0])"), 'kept')

        store = CLUSTER['Store'](self.registry)
        store.convert_to_global()
        self.assertIn('Going back after the ATS here has joined', self.tool('back', '--yes', code=1))
        self.assertEqual(self.join_status(self.port), 400)

    def test_a_new_monitor_that_does_not_work_puts_the_old_one_back(self):
        self.tool('try', '--url', 'https://monitor.invalid', '--port', str(self.trial))
        path = self.new / 'compose.yml'
        path.write_text(path.read_text().replace('command: [control]', 'command: [sleepy]'))
        self.env['MONITOR_MOVE_WAIT'] = '12'
        self.assertIn('Going back', self.tool('switch', '--yes', code=1))
        self.assertEqual(self.join_status(self.port), 404)
        self.assertIn('enabled', self.systemctl('show', 'ats-monitor.service', '--property=UnitFileState').stdout)

    def test_it_refuses_to_run_from_the_folder_of_the_old_one(self):
        done = subprocess.run([sys.executable, str(self.old / 'docker' / 'move.py'), 'look'], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertIn('Clone ats-monitor somewhere else', done.stderr)


if __name__ == '__main__':
    unittest.main()
