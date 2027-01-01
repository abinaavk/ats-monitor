"""The outside check: the real module and its API, and the real program for Cloudflare (run by Node), around one pretend Cloudflare with a
real SQLite database. What the program fetches (sites, alert channels) is answered here."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from test_balance import ROOT, run

SCRIPT = r'''
import email, http.server, json, os, re, secrets, sqlite3, subprocess, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.environ['MONITOR_ROOT'])
import app as host
import backup_vault, central_backups, cloudflare_central, cluster_support, outside_check, ats_notify

store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
host.app.config['PROPAGATE_EXCEPTIONS'] = True
ACCOUNT, DATABASE, TOPIC, BOT = 'a' * 32, '12345678-1234-1234-1234-123456789012', 'https://ntfy.example/secret-topic', '12345678:' + 'T' * 35
ZONES = {'result': [{'id': 'b' * 32, 'name': 'example.com', 'account': {'id': ACCOUNT}}]}
sent_here = []                                            # alerts the Monitor itself sends
ats_notify.send = lambda config, title, text, level='info': sent_here.append((title, text, level))
HEAD = {'X-Requested-With': 'ats-monitor', 'Origin': 'https://localhost', 'Sec-Fetch-Site': 'same-origin'}
NODE = """
import { pathToFileURL } from 'node:url';
const at = process.env.AT, real = globalThis.fetch;
const ask = async body => (await real(at, { method: 'POST', body: JSON.stringify(body) })).json();
globalThis.fetch = async (url, options = {}) => {
  const a = await ask({ url: String(url), method: options.method || 'GET', headers: options.headers, body: options.body });
  if (a.fail) throw new TypeError('fetch failed');
  return new Response(a.body || null, { status: a.status, headers: a.headers || {} });
};
const statement = (sql, params = []) => ({ bind: (...p) => statement(sql, p), first: async () => (await ask({ sql, params }))[0] || null, run: async () => ({ results: await ask({ sql, params }) }) });
const worker = (await import(pathToFileURL(process.env.WORKER).href)).default;
await worker.scheduled({}, { DB: { prepare: statement }, CHANNELS: process.env.CHANNELS });
"""


class Cloudflare:
    """D1 and Workers as this needs them, and the internet as the program sees it."""
    def __init__(self):
        self.db, self.script, self.channels, self.cron, self.denied, self.out, self.calls = None, None, None, None, None, False, []
        self.down, self.messages, self.broken = set(), [], set()
        self.lock = threading.Lock()
        world = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                raw = json.dumps(world.sql(asked['sql'], asked['params']) if 'sql' in asked else world.visit(asked)).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def sql(self, sql, params):
        with self.lock:
            cursor = self.db.execute(sql, params)
            return [dict(zip([c[0] for c in cursor.description or []], row)) for row in cursor.fetchall()]

    def visit(self, asked):
        for name, start in (('ntfy', 'https://ntfy.example/'), ('telegram', 'https://api.telegram.org/'), ('webhook', 'https://hooks.example/')):
            if asked['url'].startswith(start):
                if name in self.broken: return {'status': 500}
                self.messages.append((name, asked['headers'].get('Title') or json.loads(asked['body']).get('title') or json.loads(asked['body']).get('text'), asked['body'], asked))
                return {'status': 200}
        domain = asked['url'].split('/')[2]
        if domain in self.down: return {'status': 530}
        if domain.startswith('private'): return {'status': 302, 'headers': {'Location': 'https://team.cloudflareaccess.com/x'}}
        return {'status': 502 if domain.startswith('broken') else 200}

    def call(self, method, path, token=None, body=None, params=None, raw=None):
        self.calls.append((method, path))
        if self.out: raise cloudflare_central.CloudflareError('Cannot reach Cloudflare', 'unreachable', 502)
        if self.denied and self.denied in path: raise cloudflare_central.CloudflareError('Cloudflare refused the token: Authentication error', 'denied', 403)
        if path == '/zones': return ZONES
        assert path.startswith('/accounts/' + ACCOUNT), path
        path = path[len('/accounts/' + ACCOUNT):]
        if path == '/d1/database':
            if method == 'GET': return {'result': []}
            self.db = sqlite3.connect(':memory:', isolation_level=None, check_same_thread=False)
            return {'result': {'uuid': DATABASE, 'name': body['name']}}
        if path == f'/d1/database/{DATABASE}/query': return {'result': [{'success': True, 'results': self.sql(body['sql'], body['params'])}]}
        if path == f'/d1/database/{DATABASE}' and method == 'DELETE': self.db = None; return {'result': None}
        name = '/workers/scripts/ats-outside-' + store.node()['id'][:8]
        if path == name and method == 'PUT':
            parts = {p.get_param('name', header='content-disposition'): p for p in email.message_from_bytes(b'Content-Type: ' + raw[0].encode() + b'\r\n\r\n' + raw[1]).get_payload()}
            about = json.loads(parts['metadata'].get_payload(decode=True))
            assert about['main_module'] == 'worker.js' and parts['worker.js'].get_content_type() == 'application/javascript+module', about
            bound = {b['name']: b for b in about['bindings']}
            assert (bound['DB']['type'], bound['DB']['id'], bound['CHANNELS']['type']) == ('d1', DATABASE, 'secret_text'), bound
            self.script, self.channels = parts['worker.js'].get_payload(decode=True), bound['CHANNELS']['text']
            return {'result': {}}
        if path == name + '/schedules': self.cron = body; return {'result': {}}
        if path == name and method == 'DELETE': self.script = self.cron = None; return {'result': None}
        raise AssertionError((method, path))

    def minute(self):
        """Cloudflare starts the program."""
        with tempfile.TemporaryDirectory() as tmp:
            open(tmp + '/worker.mjs', 'wb').write(self.script); open(tmp + '/run.mjs', 'w').write(NODE)
            env = {k: v for k, v in os.environ.items() if 'proxy' not in k.lower()}
            done = subprocess.run(['node', tmp + '/run.mjs'], env=dict(env, AT=f'http://127.0.0.1:{self.server.server_port}', WORKER=tmp + '/worker.mjs', CHANNELS=self.channels), capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        new, self.messages = self.messages, []
        return [(m[0], m[1]) for m in new], new

    def silent(self, minutes):
        """The Monitor was last heard this long ago (and everything that came after that moment moves along)."""
        self.sql('UPDATE state SET beat = beat - ?', [minutes * 60.0])


class Tests(unittest.TestCase):
    def setUp(self):
        central_backups._store()
        with store.db() as db:
            db.execute("DELETE FROM kv WHERE key LIKE 'outside_check%'")
            for table in ('servers', 'join_codes', 'join_attempts'): db.execute('DELETE FROM ' + table)
        sent_here.clear()
        self.cf = Cloudflare()
        cloudflare_central._call = self.cf.call
        cloudflare_central.status = lambda: {'connected': True}
        ats_notify.save(store, {'ntfy': {'url': TOPIC, 'token': 'tk_secret'}, 'enabled': {'ntfy': True}})
        self.home, self.pi = self.join('home', ['shop.example.com', 'blog.example.com']), self.join('pi', ['broken.example.com'])
        self.polling = threading.Event(); self.away = set()
        connected = threading.Thread(target=self.servers, args=(self.polling, {self.home, self.pi}), daemon=True); connected.start()
        self.addCleanup(connected.join); self.addCleanup(self.polling.set)                       # cleanups run last one first
        outside_check._tells = lambda domain: not domain.startswith('dead')
        self.web = host.app.test_client()
        page = self.web.get('/login', base_url='https://localhost').get_data(as_text=True)
        self.web.post('/login', data={'password': os.environ['ATS_ACCESS_PASSWORD'], 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', page)[1]}, base_url='https://localhost')

    domains = {}

    def servers(self, done, mine):
        """The connected servers: they fetch what the Monitor asks over its real, signed connection, and answer."""
        while not done.is_set():
            for sid in mine - self.away:
                replies = []
                for asked in store.agent_take(sid):
                    path = json.loads(asked['body'])['path']
                    data = {'services': [{'name': d.strip('*.').split('.')[0], 'domain': d} for d in self.domains[sid]]} if path == '/api/manage/services' else {'key': sid * 2}
                    replies.append({'id': asked['id'], 'status': 200, 'reply': {'ok': True, 'server_id': sid, 'data': {'status': 200, 'body': {'ok': True, 'data': data}}}})
                store.agent_exchange(sid, replies, 1)
            done.wait(0.05)

    def join(self, name, domains):
        code, _ = store.make_join_code(10, None)
        ident = secrets.token_hex(16)
        store.redeem_join(code, ident, name, secrets.token_hex(32), None)
        self.domains[ident] = domains
        return ident

    def ask(self, method, path='', body=None, status=200):
        r = self.web.open('/api/outside-check' + path, method=method, json=body, headers=HEAD, base_url='https://localhost')
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:400])
        return r.get_json().get('data') or r.get_json()

    def titles(self):
        return [t for _, t in self.cf.minute()[0]]

    def test_everything_goes_dark_and_comes_back(self):
        on = self.ask('POST', body={'after': 5})
        self.assertEqual((on['state'], self.cf.cron), ('starting', [{'cron': '* * * * *'}]))
        self.assertEqual(self.titles(), [])
        outside_check.beat(store)
        self.assertEqual(self.ask('GET')['state'], 'working')
        self.cf.silent(4); self.assertEqual(self.titles(), [])                    # a restart or an update of the Monitor is no alarm
        outside_check.beat(store)
        self.cf.down = {'shop.example.com', 'blog.example.com', 'broken.example.com'}
        self.cf.silent(6)
        (names, full) = self.cf.minute()
        self.assertEqual(names, [('ntfy', 'Everything is offline: the Monitor, home and pi')])
        self.assertIn('for 6 minutes', full[0][2]); self.assertIn('home and pi do not answer either', full[0][2])
        self.assertEqual((full[0][3]['headers']['Authorization'], full[0][3]['headers']['Priority'], full[0][3]['url']), ('Bearer tk_secret', 'high', TOPIC))
        self.assertEqual(self.titles() + self.titles(), [])                       # said once
        self.cf.silent(30); self.cf.sql('UPDATE state SET since = beat', [])      # half an hour later
        self.cf.down = set(); outside_check.beat(store)
        (names, full) = self.cf.minute()
        self.assertEqual(names, [('ntfy', 'The Monitor is back')]); self.assertIn('37 minutes', full[0][2].replace('36 minutes', '37 minutes'))
        self.assertEqual(self.titles(), [])
        self.cf.silent(6); self.assertEqual(len(self.titles()), 1)                # and the next time again

    def test_only_the_monitor_first_and_the_servers_later(self):
        self.ask('POST', body={'after': 5})
        self.cf.silent(6)
        (names, full) = self.cf.minute()
        self.assertEqual(names, [('ntfy', 'The Monitor is offline')]); self.assertIn('home and pi still answer.', full[0][2])
        self.assertEqual(self.titles(), [])
        self.cf.down = {'shop.example.com'}; self.assertEqual(self.titles(), [])  # one site is not the server
        self.cf.down = {'shop.example.com', 'blog.example.com', 'broken.example.com'}
        self.assertEqual(self.titles(), ['Everything is offline: the Monitor, home and pi']); self.assertEqual(self.titles(), [])

    def test_a_site_behind_a_sign_in_says_nothing_and_is_named_so(self):
        self.domains[self.pi] = ['private.example.com']
        self.ask('POST', body={'after': 5})
        self.cf.down = {'shop.example.com', 'blog.example.com'}; self.cf.silent(6)
        (names, full) = self.cf.minute()
        self.assertEqual(names[0][1], 'Everything is offline: the Monitor and home'); self.assertIn('pi cannot be checked from outside', full[0][2])

    def test_an_alert_that_did_not_arrive_is_sent_again(self):
        self.ask('POST', body={'after': 5})
        self.cf.silent(6); self.cf.broken = {'ntfy'}
        self.assertEqual(self.titles(), [])
        self.assertEqual(self.cf.sql('SELECT state, problem FROM state', []), [{'state': 'ok', 'problem': 'ntfy: HTTP 500'}])
        self.cf.broken = set(); self.assertEqual(self.titles(), ['The Monitor is offline'])

    def test_all_channels_and_a_changed_one_reaches_cloudflare(self):
        self.ask('POST', body={'after': 15})
        before = len(self.cf.calls); outside_check.beat(store); self.assertEqual(len(self.cf.calls) - before, 1)      # one request a minute
        ats_notify.save(store, {'telegram': {'token': BOT, 'chat_id': '42'}, 'webhook': {'url': 'https://hooks.example/x'}, 'enabled': {'telegram': True, 'webhook': True}})
        outside_check.beat(store)
        self.assertEqual(set(json.loads(self.cf.channels)), {'enabled', 'telegram', 'webhook'})                     # nothing of a channel that is off
        self.cf.silent(6); self.assertEqual(self.titles(), [])                                                      # 15 minutes were chosen
        self.cf.silent(10)
        names, full = self.cf.minute()
        self.assertEqual(sorted(n for n, _ in names), ['telegram', 'webhook'])
        self.assertEqual(next(json.loads(m[2]) for m in full if m[0] == 'webhook')['level'], 'down')
        self.ask('PUT', body={'after': 30}); self.assertEqual(json.loads(self.cf.sql('SELECT facts FROM state', [])[0]['facts'])['after'], 30)

    def test_the_test_message_comes_from_cloudflare(self):
        self.ask('POST', body={'after': 5})
        self.ask('POST', '/test'); outside_check.beat(store)
        self.assertTrue(self.ask('GET')['testing'])
        self.assertEqual(self.titles(), ['Test of the outside check']); self.assertEqual(self.titles(), [])
        outside_check.beat(store); self.assertFalse(self.ask('GET')['testing'])

    def test_what_is_missing_is_said_in_words_and_nothing_half_done_stays(self):
        ats_notify.save(store, {})
        self.assertIn('Turn on an alert channel first', self.ask('POST', body={'after': 5}, status=400)['error'])
        ats_notify.save(store, {'ntfy': {'url': TOPIC}, 'enabled': {'ntfy': True}})
        self.cf.denied = '/workers/scripts'
        error = self.ask('POST', body={'after': 5}, status=400)['error']
        self.assertIn('Account > Workers Scripts > Edit', error); self.assertIn('Account > D1 > Edit', error)
        self.assertIsNone(self.cf.db); self.assertFalse(self.ask('GET')['on'])
        self.assertIn('Choose 5', self.ask('POST', body={'after': 7}, status=400)['error'])

    def test_the_monitor_says_so_when_the_outside_check_itself_fails(self):
        self.ask('POST', body={'after': 5}); self.cf.minute(); outside_check.beat(store)
        self.cf.out = True
        for _ in range(5): outside_check.beat(store)
        self.assertEqual([t for t, _, _ in sent_here], ['The outside check does not work']); self.assertEqual(self.ask('GET')['state'], 'problem')
        self.cf.out = False; outside_check.beat(store); self.assertEqual(self.ask('GET')['state'], 'working')
        v = outside_check.get(store); store.kv_set(outside_check.KEY, dict(v, on=v['on'] - 3600)); self.cf.sql('UPDATE state SET looked = looked - 3600', [])
        outside_check.beat(store); self.assertIn('has not run for a while', sent_here[-1][1])

    def test_turning_it_off_leaves_nothing_at_cloudflare(self):
        self.ask('POST', body={'after': 5})
        self.assertIsNone(self.ask('DELETE')['note']); self.assertEqual((self.cf.db, self.cf.script), (None, None))
        calls = len(self.cf.calls); outside_check.beat(store); self.assertEqual(len(self.cf.calls), calls)
        self.ask('POST', body={'after': 5}); self.cf.denied = '/accounts/'
        self.assertIn('did not delete it', self.ask('DELETE')['note']); self.assertFalse(self.ask('GET')['on'])

    def test_sites_are_those_that_answer_and_a_server_that_is_away_keeps_its_own(self):
        self.domains[self.home] = ['dead.example.com', '*.example.com', 'a.example.com', 'b.example.com', 'c.example.com', 'd.example.com']
        found = {s['name']: s['sites'] for s in outside_check.find_sites(store)}
        self.assertEqual(found, {'home': ['https://a.example.com/', 'https://b.example.com/', 'https://c.example.com/'], 'pi': ['https://broken.example.com/']})
        self.away = {self.home, self.pi}
        time.sleep(0.3)
        with store.db() as db: db.execute('UPDATE agent_seen SET at=0')
        self.assertEqual({s['name']: s['sites'] for s in outside_check.find_sites(store)}, found)

    def test_the_recovery_keys_of_connected_servers_are_shown(self):
        keys = {k['of']: k.get('key') or k.get('error') for k in backup_vault.show_keys(store)}
        self.assertEqual((keys[self.home], keys[self.pi]), (self.home * 2, self.pi * 2))

    def test_secrets_stay_out_of_the_page_and_out_of_the_database(self):
        self.ask('POST', body={'after': 5})
        self.assertNotIn('secret', json.dumps(self.ask('GET'))); self.assertNotIn('secret', json.dumps(self.cf.sql('SELECT * FROM state', [])))
        self.assertNotIn(b'secret-topic', self.cf.script)


unittest.main(argv=['x'], verbosity=0)
'''


@unittest.skipUnless(shutil.which('node'), 'needs Node to run the program for Cloudflare')
class OutsideCheck(unittest.TestCase):
    def test_all(self):
        r = run(SCRIPT, MONITOR_CONTROL_DB='TMP/registry.sqlite3')
        self.assertEqual(r.returncode, 0, r.stderr[-16000:])


class ControlService(unittest.TestCase):
    def test_the_real_service_says_here_i_am_with_the_sign_in_kept_for_it(self):
        """`monitor_cli.py control` has no web app around it, and still has to find the Cloudflare token. The judge of live copies too."""
        asked = []

        class Cloudflare(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                asked.append((self.headers['Authorization'], body['sql']))
                raw = json.dumps({'success': True, 'result': [{'success': True, 'results': [{'ago': 30.0, 'problem': None, 'test': None, 'tested': None, 'until': 1}]}]}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Cloudflare)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict({k: v for k, v in os.environ.items() if not k.startswith(('ATS_', 'MONITOR_')) and 'proxy' not in k.lower()}, PYTHONPATH=str(ROOT), MONITOR_CONTROL_DB=tmp + '/registry.sqlite3',
                       ATS_SECURITY_DB=tmp + '/security.sqlite3', ATS_ACCESS_PASSWORD='test-password')
            place = {'account': 'a' * 32, 'database': '12345678-1234-1234-1234-123456789012', 'name': 'x', 'after': 5, 'on': time.time()}
            subprocess.run([sys.executable, '-c', f'''
import app as host, cloudflare_central, cluster_support, outside_check
store = cluster_support.registry(cluster_support.Store); store.configure_monitor('M')
with host.app.app_context(): cloudflare_central._save({{'token': 'T' * 40}})
store.kv_set('outside_check', dict({place!r}, print=outside_check._print(outside_check._channels(store)))); store.kv_set('copies_backup', {place!r})'''], env=env, cwd=ROOT, check=True, capture_output=True, timeout=60)
            service = subprocess.Popen([sys.executable, '-c', f'''
import sys, cloudflare_central, monitor_cli
cloudflare_central.API = 'http://127.0.0.1:{server.server_port}'
sys.argv = ['monitor_cli.py', 'control']; monitor_cli.main()'''], env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                wanted = lambda: [any(word in sql for _, sql in asked) for word in ('UPDATE state SET beat', 'UPDATE judge SET until')]
                end = time.monotonic() + 30
                while time.monotonic() < end and not all(wanted()):
                    time.sleep(.2)
            finally:
                service.kill()
                said = service.communicate()[0]
        self.assertEqual(wanted(), [True, True], said[-2000:])
        self.assertEqual({who for who, _ in asked}, {'Bearer ' + 'T' * 40})


if __name__ == '__main__':
    unittest.main()
