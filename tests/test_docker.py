"""The Monitor in a container: what docker/start.py does with its volume, what compose.yml promises, and what control mode no
longer does on the machine the Monitor itself runs on. tests/docker_move.py runs the real containers."""
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'docker')]
import security
import version

ROLES = '''CREATE TABLE node(id TEXT, name TEXT, role TEXT, domain TEXT, secret TEXT, webhook TEXT);'''

CONTROL = r'''
import json, os, secrets, time
from unittest.mock import patch
import app as host, cluster_support, fleet_api, security, asyncio
from control import hooks_runtime
import ats_cluster, ats_routing
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
ids = {}
for label in ('web-1', 'web-2'):
    ids[label] = secrets.token_hex(16)
    store.redeem_join(store.make_join_code(10, None)[0], ids[label], label, secrets.token_hex(32), None)
out = {}

# shells: never on the Monitor's own machine
started = []
def said(namespace, event, server):
    client = host.socketio.test_client(host.app, namespace=namespace, query_string='container=box' + (f'&server={server}' if server else ''))
    host.socketio.sleep(0.3)
    text = ''.join(str(m['args'][0] if isinstance(m['args'], list) else m['args']) for m in client.get_received(namespace) if m['name'] == event)
    if client.is_connected(namespace):
        client.disconnect(namespace)
    return text
with patch.object(security, 'socket_authorized', return_value=True), patch('pty.fork', side_effect=lambda: started.append(1) or (1, 0)):
    out['shells'] = [said(ns, event, server) for ns, event in (('/terminal', 'terminal_output'), ('/docker-shell', 'shell_output')) for server in (store.node()['id'], None)]
out['started'] = len(started)

# a page that needs a server, before one is chosen
with host.app.test_request_context('/api/overview'):
    from flask import g
    g.auth = {'device_id': 'd'}
    guard = next(f for f in host.app.before_request_funcs[None] if f.__name__ == 'selected_target')
    out['unchosen'] = guard()[0].get_json()['error']
    with patch.object(ats_cluster.Store, 'servers', return_value=[]):
        out['empty'] = guard()[0].get_json()['error']

# AI access: asked of the server, not of this machine
asked = []
def remote(server, payload, timeout=None):
    asked.append((server['name'], payload['action']))
    if server['name'] == 'web-2' and payload['action'] != 'pending':
        raise ats_cluster.TransportError('Global operation failed', 'adapter')
    if payload['action'] == 'pending':
        return {'pending': [{'id': 'a' * 12, 'op': 'services.deploy'}] if server['name'] == 'web-1' else []}
    if payload['action'] == 'decide':
        return {'request': {'service': 'shop', 'op': 'services.deploy', 'status': 'approved'}}
    policy = {'enabled': True, 'rules': {'delete': 'ask'}}
    return {'policy': policy, 'before': dict(policy, enabled=False), 'requests': []}
client = host.app.test_client()
with patch.object(fleet_api, 'remote', side_effect=remote), \
        patch.object(security, 'valid_session', return_value={'device_id': 'd'}), patch.object(fleet_api.servers_api, 'guard', return_value=None):
    def ask(method, path, body=None):
        with host.app.test_request_context(path, method=method, json=body):
            from flask import g
            g.auth = {'device_id': 'd'}
            endpoint, args = host.app.url_map.bind('x').match(path.split('?')[0], method=method)
            r = host.app.make_response(host.app.view_functions[endpoint](**args))
            return r.status_code, r.get_json()
    out['none'] = ask('GET', '/api/ai-access')
    out['get'] = ask('GET', '/api/ai-access?server=' + ids['web-1'])
    out['from_other'] = ask('GET', '/api/ai-access/pending')
    out['asked_again'] = len(asked); ask('GET', '/api/ai-access/pending'); out['asked_again'] = len(asked) - out['asked_again']
    out['set'] = ask('PUT', '/api/ai-access?server=' + ids['web-1'], {'enabled': True})
    out['decide'] = ask('POST', '/api/ai-access/requests/' + 'a' * 12 + '?server=' + ids['web-1'], {'approve': True})
    out['old'] = ask('GET', '/api/ai-access?server=' + ids['web-2'])
    out['fleet'] = ask('GET', '/api/fleet')[1]['current']

# a push for a server that was copied here and has not joined yet waits for it
sid = 'e' * 32
with store.db() as db:
    db.execute('INSERT INTO servers(id,name,connected,local) VALUES(?,?,1,0)', (sid, 'old-local'))
    db.execute("INSERT INTO seen(scope,nonce,created,state,result) VALUES('webhook','n1',?,'pending',?)", (time.time(), json.dumps(
        {'route': {'service': 'shop', 'server_id': sid, 'repository': 'me/shop', 'branch': 'main'}, 'payload': {'ref': 'refs/heads/main', 'after': 'a' * 40}, 'delivery': 'n1', 'fingerprint': 'f1'})))
waits, sent = [], []
async def sleep(seconds):
    waits.append(seconds)
    if len(waits) == 2:
        with store.db() as db:
            db.execute('UPDATE servers SET secret=? WHERE id=?', ('1' * 64, sid))
with patch.object(ats_routing, 'remote', side_effect=lambda server, payload: sent.append(server['name']) or {'status': 202, 'body': {'ok': True, 'data': {}}}):
    asyncio.run(ats_routing.process(hooks_runtime, store, 'n1', sleep=sleep))
out['waits'], out['sent'] = waits, sent
print('RESULT ' + json.dumps(out))
'''


class ControlModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, MONITOR_CONTROL_DB=folder + '/control.sqlite3', ATS_SECURITY_DB=folder + '/security.sqlite3', ATS_ACCESS_PASSWORD='pw',
                       PYTHONPATH=str(ROOT))
            done = subprocess.run([sys.executable, '-c', CONTROL], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        line = next((x for x in done.stdout.splitlines() if x.startswith('RESULT ')), None)
        if line is None:
            raise AssertionError(done.stderr[-3000:])
        cls.out = json.loads(line[7:])

    def test_no_shell_opens_beside_the_registry(self):
        self.assertEqual(self.out['started'], 0)
        for text in self.out['shells']:
            self.assertIn('Choose one of your servers', text)

    def test_a_monitor_without_servers_says_what_to_do(self):
        self.assertEqual((self.out['unchosen'], self.out['empty']),
                         ('Choose a server first.', 'No server has joined this Monitor yet. Add one in Settings, Servers.'))

    def test_ai_access_is_read_and_changed_on_the_chosen_server(self):
        self.assertEqual(self.out['none'][0], 503)
        self.assertIn('Choose a server', self.out['none'][1]['error'])
        self.assertEqual((self.out['get'][0], self.out['get'][1]['server'], self.out['get'][1]['elsewhere']), (200, 'web-1', []))
        self.assertEqual([(p['server_name'], p['op']) for p in self.out['from_other'][1]['pending']], [('web-1', 'services.deploy')])
        self.assertEqual(self.out['asked_again'], 0)                       # every open page asks; the servers are not asked each time
        self.assertEqual((self.out['set'][0], self.out['set'][1]['policy']['enabled'], self.out['decide'][0]), (200, True, 200))
        self.assertEqual((self.out['old'][0], self.out['old'][1]['error']), (503, 'Update ATS on web-2 to manage its AI access from here.'))

    def test_a_push_waits_for_a_server_that_has_not_joined_yet(self):
        self.assertEqual((self.out['waits'], self.out['sent']), ([30, 30], ['old-local']))


class TrustedProxyTests(unittest.TestCase):
    def ip(self, remote, visitor='203.0.113.9', setting=None):
        app = Flask(__name__)
        with patch.dict(os.environ, {} if setting is None else {'MONITOR_TRUSTED_PROXIES': setting}), \
                patch.object(security, 'default_gateway', return_value='172.20.0.1'), \
                app.test_request_context('/', headers={'CF-Connecting-IP': visitor}, environ_base={'REMOTE_ADDR': remote}):
            if setting is None:
                os.environ.pop('MONITOR_TRUSTED_PROXIES', None)
            return security.client_ip()

    def test_only_the_named_addresses_may_say_who_the_visitor_is(self):
        self.assertEqual(self.ip('172.20.0.1'), '172.20.0.1')                               # not set: loopback only, as before
        self.assertEqual(self.ip('172.20.0.1', setting='gateway'), '203.0.113.9')
        self.assertEqual(self.ip('172.20.0.7', setting='gateway'), '172.20.0.7')             # another container
        self.assertEqual(self.ip('172.20.0.7', setting='gateway, 172.20.0.0/29'), '203.0.113.9')
        self.assertEqual(self.ip('172.20.0.1', setting='everyone'), '172.20.0.1')            # a mistake trusts nobody
        self.assertEqual(self.ip('127.0.0.1', setting='gateway'), '203.0.113.9')

    def test_the_gateway_is_read_from_the_routing_table(self):
        with tempfile.NamedTemporaryFile('w') as table:
            table.write('Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n'
                        'eth0\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\neth0\t00000000\t010014AC\t0003\t0\t0\t0\t00000000\n')
            table.flush()
            self.assertEqual(security.default_gateway(table.name), '172.20.0.1')
        self.assertIsNone(security.default_gateway('/nonexistent'))


class StartTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.data = Path(holder.name) / 'data'
        self.data.mkdir()
        self.env = dict(os.environ, MONITOR_CONTROL_DB=str(self.data / 'control.sqlite3'), ATS_SECURITY_DB=str(self.data / 'security.sqlite3'),
                        MONITOR_RCLONE_CONFIG=str(self.data / 'rclone.conf'))
        self.env.pop('ATS_ACCESS_PASSWORD', None)

    def start(self, *args, stdin=b''):
        return subprocess.run([sys.executable, str(ROOT / 'docker' / 'start.py'), *args], env=self.env, input=stdin, capture_output=True, timeout=60)

    def archive(self, **files):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w') as tar:
            for name, content in files.items():
                info = tarfile.TarInfo(name.replace('__', '.').replace('_up_', '../'))
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
        return out.getvalue()

    def database(self, script):
        path = self.data.parent / 'made.sqlite3'
        path.unlink(missing_ok=True)
        db = sqlite3.connect(path)
        db.executescript(script)
        db.close()
        return path.read_bytes()

    def sign_in(self, password=True):
        return self.database('CREATE TABLE security_meta(key TEXT PRIMARY KEY,value TEXT);' + ("INSERT INTO security_meta VALUES('password_hash','x');" if password else ''))

    def test_a_new_monitor_does_not_start_without_a_password(self):
        done = self.start('web')
        self.assertEqual(done.returncode, 1)
        self.assertIn(b'monitor password', done.stderr)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_the_registry_of_an_ats_is_never_taken_for_the_monitors(self):
        (self.data / 'security.sqlite3').write_bytes(self.sign_in())
        (self.data / 'control.sqlite3').write_bytes(self.database(ROLES + "INSERT INTO node VALUES('a','b','local',NULL,'s','h');"))
        done = self.start('web')
        self.assertEqual(done.returncode, 1)
        self.assertIn(b'belongs to an ATS server', done.stderr)

    def test_import_refuses_what_it_does_not_expect_and_changes_nothing(self):
        for files, words in (({'_up_evil': b'x'}, b'does not belong'), ({'security__sqlite3': self.sign_in(False)}, b'no password'),
                             ({'security__sqlite3': self.sign_in(), 'control__sqlite3': self.database(ROLES + "INSERT INTO node VALUES('a','b','global',NULL,'s','h');")}, b'')):
            done = self.start('import', stdin=self.archive(**files))
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn(words, done.stderr)
            self.assertEqual(list(self.data.iterdir()), [], files.keys())

    def test_import_makes_private_files_and_stops_once_the_monitor_took_over(self):
        done = self.start('import', stdin=self.archive(security__sqlite3=self.sign_in(), rclone__conf=b'[drive]\n'))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(p.name for p in self.data.iterdir()), ['control.sqlite3', 'rclone.conf', 'security.sqlite3'])
        self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in self.data.iterdir()))
        self.assertEqual(self.start('moved').returncode, 0)
        done = self.start('import', stdin=self.archive(security__sqlite3=self.sign_in()))
        self.assertEqual(done.returncode, 1)
        self.assertIn(b'already taken over', done.stderr)

    def test_unknown_commands_are_refused(self):
        self.assertIn(b'unknown command', self.start('sh').stderr)


class PackagingTests(unittest.TestCase):
    def names(self, path):
        return {re.split(r'[<>=~ ]', line.strip())[0].lower() for line in (ROOT / path).read_text().splitlines() if line.strip() and not line.startswith('#')}

    def test_the_container_has_every_package_the_monitor_lists(self):
        self.assertEqual(self.names('requirements.txt') - self.names('docker/requirements.txt'), {'pyyaml'})

    def test_nothing_of_the_host_is_given_to_the_containers(self):
        import yaml
        services = yaml.safe_load((ROOT / 'compose.yml').read_text())['services']
        self.assertEqual(sorted(services), ['control', 'monitor'])
        for name, service in services.items():
            self.assertEqual((service['read_only'], service['cap_drop'], service['security_opt']), (True, ['ALL'], ['no-new-privileges:true']), name)
            self.assertFalse({'privileged', 'network_mode', 'pid', 'cap_add', 'devices', 'user'} & set(service), name)
            self.assertEqual(len(service['volumes']), 1, name)                   # its own data and nothing else
            self.assertTrue(service['volumes'][0].endswith(':/data'), name)
            for port in service.get('ports', []):
                self.assertTrue(port.startswith('127.0.0.1:'), port)
        self.assertRegex((ROOT / 'Dockerfile').read_text(), r'(?m)^USER monitor$')

    def test_the_version_is_read_without_git(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(version.version(folder), {})
            git = Path(folder) / '.git'
            (git / 'refs' / 'heads').mkdir(parents=True)
            (git / 'HEAD').write_text('ref: refs/heads/main\n')
            (git / 'packed-refs').write_text('# pack-refs\n' + 'b' * 40 + ' refs/heads/main\n')
            self.assertEqual(version.version(folder), {'commit': 'b' * 40, 'short': 'b' * 7, 'branch': 'main', 'version': None})
            (git / 'refs' / 'heads' / 'main').write_text('a' * 40 + '\n')
            self.assertEqual(version.version(folder)['short'], 'a' * 7)
            (git / 'HEAD').write_text('c' * 40)
            self.assertEqual(version.version(folder)['short'], 'c' * 7)



class RegistryBackTests(unittest.TestCase):
    """docker/move.py back: the folder of the ATS here is put back to what it was before it joined."""
    def setUp(self):
        import move
        self.move = move
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder, self.kept = Path(holder.name) / 'ats', Path(holder.name) / 'kept'
        for path, text in ((self.folder, 'joined'), (self.kept, 'primary')):
            (path / 'jobs').mkdir(parents=True)
            (path / 'cluster.sqlite3').write_text(text)
        (self.folder / 'jobs' / 'new').write_text('x')
        (self.folder / 'only-since').symlink_to('/nonexistent')
        self.broken = None
        real = move.run

        def run(*argv, **kwargs):
            if argv[0] == 'systemctl':
                return None
            if self.broken and self.broken(argv):
                raise move.Stop('cp failed: No space left on device')
            return real(*argv, **kwargs)
        patched = patch.object(move, 'run', run)
        patched.start()
        self.addCleanup(patched.stop)

    def put(self):
        # A mount, or a folder of an image's own layer, cannot be renamed: then ATS, the old and the new Monitor all stayed off.
        with patch('os.rename', side_effect=OSError(18, 'Invalid cross-device link')):
            return self.move.put_registry_back({'unit': 'ats'}, self.folder, self.kept)

    def names(self, folder):
        return sorted(p.name for p in folder.iterdir())

    def test_the_new_monitor_gets_the_servers_time_zone(self):
        import move
        with tempfile.TemporaryDirectory() as tmp:
            link, name = Path(tmp) / 'localtime', Path(tmp) / 'timezone'
            os.symlink('/usr/share/zoneinfo/Asia/Kolkata', link)
            self.assertIn(move.own_zone(link, name), ('Asia/Kolkata', 'Asia/Calcutta'))
            link.unlink()
            self.assertIsNone(move.own_zone(link, name))
            name.write_text('Europe/Berlin\n')
            self.assertEqual(move.own_zone(link, name), 'Europe/Berlin')
            name.write_text('x\nMONITOR_PORT=1')
            self.assertIsNone(move.own_zone(link, name))

    def test_the_folder_stays_and_what_was_in_it_is_kept_beside_it(self):
        inode = self.folder.stat().st_ino
        aside = self.put()
        self.assertEqual(((self.folder / 'cluster.sqlite3').read_text(), self.names(self.folder), self.names(self.folder / 'jobs')), ('primary', ['cluster.sqlite3', 'jobs'], []))
        self.assertEqual(((aside / 'cluster.sqlite3').read_text(), self.names(aside)), ('joined', ['cluster.sqlite3', 'jobs', 'only-since']))
        self.assertEqual(self.folder.stat().st_ino, inode)
        self.assertEqual(self.names(self.kept), ['cluster.sqlite3', 'jobs'])

    def test_a_full_disk_leaves_it_as_it_was(self):
        for broken in (lambda argv: '-joined-' in argv[-1], lambda argv: argv[2].startswith(str(self.kept))):
            self.broken = broken
            with self.assertRaises(self.move.Stop):
                self.put()
            self.assertEqual(((self.folder / 'cluster.sqlite3').read_text(), self.names(self.folder)), ('joined', ['cluster.sqlite3', 'jobs', 'only-since']))


if __name__ == '__main__':
    unittest.main()
