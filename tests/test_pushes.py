"""Pushes in control mode: received by the Monitor itself (push_api.py), and looked for when they never arrived (ats_catchup.py)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

START = r'''
import contextlib, hashlib, hmac, http.client, json, os, sys, time
from unittest.mock import patch
import app as host
import cluster_support, git_hosts, push_api, security
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('Test Monitor')
SID, SECRET = '1' * 32, '3' * 64
code, _ = store.make_join_code(10, 'web-1')
store.redeem_join(code, SID, 'web-1', '2' * 64)
store.mapping('owner/shop', SID, 'shop', 'main', SECRET)
c = host.app.test_client()
out = {}
def event(repo='owner/shop', ref='refs/heads/main', after='a' * 40):
    return json.dumps({'repository': {'full_name': repo}, 'ref': ref, 'after': after}).encode()
def push(body, delivery='d-1', path='/webhook', sig=None, kind='github', ip='140.82.112.1', drop=(), **more):
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    names = {'github': ('X-GitHub-Event', 'X-Hub-Signature-256', 'X-GitHub-Delivery', 'sha256='),
             'forgejo': ('X-Forgejo-Event', 'X-Forgejo-Signature', 'X-Forgejo-Delivery', ''),
             'gitea': ('X-Gitea-Event', 'X-Gitea-Signature', 'X-Gitea-Delivery', '')}[kind]
    headers = {names[0]: 'push', names[1]: sig or names[3] + digest, names[2]: delivery, 'Content-Type': 'application/json'}
    headers = {k: v for k, v in dict(headers, **more).items() if k not in drop}
    r = c.post(path, data=body, headers=headers, environ_base={'REMOTE_ADDR': ip})
    return [r.status_code, r.get_data(as_text=True).strip()]
def log():
    with host.app.app_context(), security.database() as db:
        return [dict(r) for r in db.execute("SELECT * FROM security_audit WHERE actor_kind='webhook' ORDER BY id")]
def waiting():
    with store.db() as db:
        return [r[0] for r in db.execute("SELECT nonce FROM seen WHERE scope='webhook' AND state='pending' ORDER BY rowid")]
H = {'X-Requested-With': 'ats-monitor'}
'''
END = "\nprint('RESULT ' + json.dumps(out))\n"


def run(code):
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, MONITOR_CONTROL_DB=folder + '/control.sqlite3', ATS_SECURITY_DB=folder + '/security.sqlite3', ATS_ACCESS_PASSWORD='pw',
                   MONITOR_PUBLIC_URL='https://monitor.example.com', PYTHONPATH=str(ROOT))
        env.pop('ATS_MODULE_DIR', None)
        done = subprocess.run([sys.executable, '-c', START + code + END], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    line = next((x for x in done.stdout.splitlines() if x.startswith('RESULT ')), None)
    if line is None:
        raise AssertionError(done.stderr[-3000:])
    return json.loads(line[7:])


class ReceivingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run(r'''
out['good'] = push(event())
out['same_delivery'] = push(event())
out['same_content'] = push(event(), 'd-2')
out['waiting'] = waiting()
out['log'] = log()
out['forgejo'] = push(event(after='b' * 40), 'f-1', kind='forgejo')
out['gitea'] = push(event(after='c' * 40), 'g-1', '/webhook/shop', kind='gitea')
out['old_path'] = push(event(after='d' * 40), 'h-1', '/hooks/shop/')
out['bad_signature'] = push(event(after='e' * 40), 'd-3', sig='sha256=' + 'f' * 64)
out['no_signature'] = push(event(after='e' * 40), 'd-3', drop=('X-Hub-Signature-256',))
out['other_branch'] = push(event(ref='refs/heads/dev'), 'd-4')
out['unmapped'] = push(event('owner/nope'), 'd-5')
out['other_service'] = push(event(after='9' * 40), 'd-6', '/webhook/blog')
out['no_event'] = push(event(), drop=('X-GitHub-Event',))
out['get'] = c.get('/webhook').status_code
out['big'] = push(b'x' * (push_api.MAX_BODY + 1), 'd-7', ip='10.0.0.9')[0]
out['chunked'] = push(event(), 'd-8', ip='10.0.0.9', **{'Transfer-Encoding': 'chunked'})[0]
out['stranger'] = [push(event('owner/nope'), f's-{i}', ip='203.0.113.7')[0] for i in range(125)]
out['stranger_log'] = sum(1 for x in log() if x['actor'] == 'Unknown sender' and x['status'] == 400)
out['someone_else'] = push(event(after='7' * 40), 'd-9')[0]
out['secret_in_log'] = SECRET in json.dumps(log())

# the second port answers the webhook path and nothing else
import threading
from werkzeug.serving import make_server
srv = make_server('127.0.0.1', 0, push_api.only_pushes(host.app), threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
def ask(method, path, body=None, headers={}):
    conn = http.client.HTTPConnection('127.0.0.1', srv.server_port, timeout=20)
    conn.request(method, path, body, headers); r = conn.getresponse(); return [r.status, r.read().decode().strip()]
body = event(after='6' * 40)
out['port'] = {'push': ask('POST', '/webhook', body, {'Content-Type': 'application/json', 'X-GitHub-Event': 'push', 'X-GitHub-Delivery': 'p-1',
                                                       'X-Hub-Signature-256': 'sha256=' + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()}),
               'health': ask('GET', '/health')}
out['port'].update({path: ask('GET', path)[0] for path in ('/', '/login', '/api/pushes', '/agent/v1/poll', '/webhook/../login', '/static/js/app.js')})
''')

    def test_a_signed_push_is_kept_for_its_server_once(self):
        self.assertEqual(self.out['good'], [202, 'Accepted'])
        for again in ('same_delivery', 'same_content'):
            self.assertEqual(self.out[again][0], 200)
            self.assertIn('Duplicate', self.out[again][1])
        self.assertEqual((len(self.out['waiting']), self.out['waiting'][0]), (2, 'd-1'))               # the delivery and its content

    def test_forgejo_gitea_and_the_old_paths_work(self):
        self.assertEqual([self.out[x][0] for x in ('forgejo', 'gitea', 'old_path')], [202, 202, 202])

    def test_what_is_not_a_valid_push_changes_nothing(self):
        self.assertEqual({x: self.out[x][0] for x in ('bad_signature', 'no_signature', 'other_branch', 'unmapped', 'other_service', 'no_event')},
                         {'bad_signature': 401, 'no_signature': 401, 'other_branch': 200, 'unmapped': 400, 'other_service': 400, 'no_event': 400})
        self.assertEqual((self.out['get'], self.out['big'], self.out['chunked']), (405, 413, 411))

    def test_one_address_cannot_flood_it_or_fill_the_log(self):
        self.assertEqual((self.out['stranger'][0], self.out['stranger'][-1]), (400, 429))
        self.assertLessEqual(self.out['stranger_log'], 8)
        self.assertEqual(self.out['someone_else'], 202)

    def test_deliveries_are_in_the_log_and_name_their_service(self):
        first = self.out['log'][0]
        self.assertEqual((first['action'], first['actor'], first['server'], first['target'], first['outcome'], first['job_id']),
                         ('push_received', 'owner/shop', 'web-1', 'shop', 'waiting', 'd-1'))
        self.assertIn('main aaaaaaa', first['detail'])
        self.assertFalse(self.out['secret_in_log'])

    def test_the_second_port_has_nothing_else_of_the_monitor(self):
        port = self.out['port']
        self.assertEqual((port.pop('push'), port.pop('health')), ([202, 'Accepted'], [200, 'ok']))
        self.assertEqual(set(port.values()), {404}, port)


class CatchUpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run(r'''
import ats_catchup, hooks_runtime
A, B, C, D = (x * 40 for x in 'abcd')
says = {'name': 'shop', 'branch': 'main', 'repository': 'owner/shop', 'head': A, 'deployed': A, 'known': True, 'auto_update': True}
asked = []
def call(server, payload):
    asked.append(payload['path'])
    if says.get('status'):
        return {'status': says['status'], 'body': {}}
    return {'status': 200, 'body': {'ok': True, 'data': {'services': [says]}}}
def look(waiting):
    return ats_catchup.look(hooks_runtime, store, waiting, call)
def round(**change):
    says.update(change); before = set(waiting()); first = look({}); second = look(first)
    return [first, sorted(set(waiting()) - before)]
out['up_to_date'] = round()
out['missed'] = round(head=B, known=False)
out['nonce'] = ats_catchup.nonce('owner/shop', 'main', B)
out['found'] = ats_catchup.state(store)['found'][0]['commit']
out['only_once'] = round()
out['late_webhook'] = push(event(after=B), 'late')
out['rolled_back'] = round(head=C, known=True)
out['turned_off'] = round(head=D, known=False, auto_update=False)
out['log'] = [x for x in log() if x['action'] == 'push_missed_found']
says.update(auto_update=True, head='e' * 40)
first = look({}); push(event(after='e' * 40), 'arrived'); before = set(waiting())
out['arrived_meanwhile'] = [first, look(first), set(waiting()) == before]
says.update(status=404); look({}); out['too_old'] = ats_catchup.state(store)['problems']; says.pop('status')
store.mapping('owner/new', SID, 'new', 'main', '4' * 64)
says.update(name='new', repository='owner/new', head=B, deployed=A)
out['behind_already'] = round()
out['behind_note'] = [p['problem'] for p in ats_catchup.state(store)['problems'] if p.get('service') == 'new']
out['later'] = round(head=C)
says.update(head='-x; rm', known=False); out['nonsense'] = round()
hooks_runtime.finished('arrived', 'failed', 'https://me:token@github.com/x failed')
out['ended'] = [[x['outcome'], x['error']] for x in log() if x['job_id'] == 'arrived']
''')

    def test_a_push_that_never_arrived_is_run_once(self):
        self.assertEqual(self.out['up_to_date'], [{}, []])
        self.assertEqual(self.out['missed'], [{'owner/shop': 'b' * 40}, [self.out['nonce']]])            # only when it is still missing the second time
        self.assertEqual(self.out['found'], 'b' * 40)
        self.assertEqual(self.out['only_once'], [{}, []])
        self.assertEqual(self.out['late_webhook'][0], 200)                                             # its webhook, after all: a duplicate
        self.assertEqual([(x['target'], x['via'], x['outcome']) for x in self.out['log']], [('shop', 'catch-up', 'waiting')])

    def test_a_rollback_and_a_service_without_updates_are_left_alone(self):
        self.assertEqual((self.out['rolled_back'], self.out['turned_off']), ([{}, []], [{}, []]))

    def test_a_push_whose_webhook_comes_in_time_is_not_run_twice(self):
        self.assertEqual(self.out['arrived_meanwhile'], [{'owner/shop': 'e' * 40}, {}, True])

    def test_the_first_look_at_a_service_deploys_nothing(self):
        self.assertEqual(self.out['behind_already'], [{}, []])
        self.assertIn('Press Update there', self.out['behind_note'][0])
        self.assertEqual(len(self.out['later'][1]), 1)

    def test_an_old_server_or_a_strange_answer_is_not_an_update(self):
        self.assertIn('too old', self.out['too_old'][0]['problem'])
        self.assertEqual(self.out['nonsense'], [{}, []])

    def test_the_end_of_a_delivery_is_written_on_its_entry(self):
        self.assertEqual(self.out['ended'], [['failed', 'https://***@github.com/x failed']])


class PagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run(r'''
out['stranger'] = [c.get('/api/pushes').status_code, c.post('/api/pushes/webhooks', json={}, headers=H).status_code]
hooks = {'owner/shop': 'old', 'owner/blog': 'missing'}
added = []
store.mapping('owner/blog', SID, 'blog', 'main', '5' * 64)
with store.db() as db:
    db.execute("UPDATE node SET webhook='hooks.example.com'")
def work():
    with host.app.test_request_context('/api/pushes'):
        out['overview'] = push_api.overview().get_json()['data']
    def ask(body):
        with host.app.test_request_context('/api/pushes/webhooks', method='POST', json=body, headers=H):
            r = push_api.webhooks(); return (r[0] if isinstance(r, tuple) else r).get_json()
    out['look'] = ask({}); out['added_by_looking'] = list(added)
    out['fix'] = ask({'fix': True}); out['added'] = added
    out['unknown'] = ask({'repository': 'owner/else'})['code']
def add(url, address, secret, also=()):
    added.append([url, address, secret, also]); return {'created': True}
def remote(server, payload):
    return {'status': 200, 'body': {'ok': True, 'data': {'repo_url': 'https://x:token@github.com/owner/' + payload['path'].rsplit('/', 1)[1]}}}
with patch.object(git_hosts, 'webhook_state', lambda url, found: hooks[url[19:]]), patch.object(git_hosts, 'add_webhook', add), \
        patch.object(cluster_support, 'remote', remote):
    work()
# a server says its own address in its polls; another one's is never taken over
code, _ = store.make_join_code(10, 'web-2'); store.redeem_join(code, '8' * 32, 'web-2', '7' * 64, 'https://web-2.example.com')
out['address'] = [store.agent_address(SID, x) for x in ('https://ats.example.com', 'https://web-2.example.com', 'http://no', 5)]
out['domain'] = store.server(SID)['domain']
store.agent_address(SID, None); out['removed'] = store.server(SID)['domain']
''')

    def test_only_an_admin_sees_or_changes_it(self):
        self.assertTrue(all(status in (302, 401, 403) for status in self.out['stranger']), self.out['stranger'])

    def test_the_page_names_the_address_the_old_one_and_every_repository(self):
        data = self.out['overview']
        self.assertEqual((data['address'], data['old_address']), ('https://monitor.example.com/webhook', 'https://hooks.example.com/webhook'))
        self.assertEqual([(x['repository'], x['service'], x['server']) for x in data['connected']], [('owner/blog', 'blog', 'web-1'), ('owner/shop', 'shop', 'web-1')])
        self.assertNotIn('secret', json.dumps(data))
        self.assertTrue(data['catch_up']['on'])

    def test_looking_changes_nothing_and_fixing_keeps_each_secret(self):
        self.assertEqual([x['state'] for x in self.out['look']['data']['webhooks']], ['missing', 'old'])
        self.assertEqual(self.out['added_by_looking'], [])
        self.assertEqual([(x['was'], x['state']) for x in self.out['fix']['data']['webhooks']], [('missing', 'right'), ('old', 'right')])
        self.assertEqual(self.out['added'][1], ['https://github.com/owner/shop', 'https://monitor.example.com/webhook', '3' * 64, ['https://hooks.example.com/webhook']])
        self.assertEqual(self.out['unknown'], 'notfound')

    def test_a_server_brings_its_own_address(self):
        self.assertEqual(self.out['address'], [True, False, False, False])
        self.assertEqual((self.out['domain'], self.out['removed']), ('https://ats.example.com', None))


if __name__ == '__main__':
    unittest.main()
