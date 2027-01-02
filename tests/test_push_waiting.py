"""Control mode: a push waits for a server that is offline, survives a Monitor restart, and AI jobs never stay "running".

Control mode is chosen at import time, so the checks run in their own process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r'''
import asyncio, json, secrets, time
import cluster_support, ats_routing, ats_cluster
from control import hooks_runtime
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
sid = secrets.token_hex(16)
code, _ = store.make_join_code(10, None)
store.redeem_join(code, sid, 'pi', secrets.token_hex(32), None)
out = {}

def delivery(nonce, state='pending'):
    data = json.dumps({'route': {'service': 'shop', 'server_id': sid, 'repository': 'me/shop', 'branch': 'main'},
                       'payload': {'ref': 'refs/heads/main', 'after': 'a' * 40}, 'delivery': nonce, 'fingerprint': 'f-' + nonce})
    with store.db() as db:
        for n in (nonce, 'f-' + nonce):
            db.execute("INSERT INTO seen(scope,nonce,created,state,result) VALUES('webhook',?,?,?,?)", (n, time.time(), state, data))

def states():
    with store.db() as db:
        return {r['nonce']: r['state'] for r in db.execute("SELECT nonce,state FROM seen WHERE scope='webhook'")}

# 1. offline twice, then reachable; both the polling worker and the waiting task see it, it is handed over once
answers = [ats_cluster.TransportError('offline', 'unavailable')] * 2 + [{'status': 202, 'body': {'ok': True, 'data': {}}}]
sent = []
def remote(server, payload, timeout=None):
    sent.append(payload['delivery'])
    answer = answers.pop(0) if answers else {'status': 202, 'body': {'ok': True, 'data': {}}}
    if isinstance(answer, Exception):
        raise answer
    return answer
ats_routing.remote = remote
ats_routing.OFFLINE_INTERVAL = 0.2
ats_routing.OFFLINE and None

async def scenario():
    delivery('d1')
    worker = asyncio.create_task(ats_routing.worker(hooks_runtime, interval=0.05))
    await asyncio.sleep(1.2)
    out['offline'] = [sent.count('d1'), states()['d1']]
    worker.cancel()
    delivery('d2', 'running')                              # the Monitor stopped while handing this one over
    worker = asyncio.create_task(ats_routing.worker(hooks_runtime, interval=0.05))
    await asyncio.sleep(0.5)
    out['restart'] = [sent.count('d2'), states()['d2']]
    worker.cancel()
asyncio.run(scenario())
with store.db() as db:
    out['events'] = [[r['result'], r['delivery']] for r in db.execute('SELECT result,delivery FROM webhook_events ORDER BY id')]

# 2. the site moves to another server: a push that waited, one the old server refuses while they change places, and one whose job fails there
new = secrets.token_hex(16)
store.redeem_join(store.make_join_code(10, None)[0], new, 'gaia', secrets.token_hex(32), None)
def route(server):
    with store.db() as db:
        db.execute("INSERT INTO routes VALUES('me/shop',?,'shop','main',?) ON CONFLICT(repository) DO UPDATE SET server_id=excluded.server_id", (server, 'e' * 64))
def moving(on):
    with store.db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS service_moves(id TEXT PRIMARY KEY, data TEXT)')
        db.execute("INSERT OR REPLACE INTO service_moves VALUES('m',?)", (json.dumps({'state': 'moving' if on else 'moved', 'names': ['shop'], 'from': sid, 'to': new}),))
went = []
def remote(server, payload, timeout=None):
    went.append([server['name'], payload['delivery']])
    if server['id'] == sid:
        return {'status': 409, 'body': {'ok': False, 'error': 'shop was moved to gaia'}} if payload['delivery'].startswith('m2') else {'status': 202, 'body': {'ok': True, 'data': {'job_id': '0' * 16}}}
    return {'status': 202, 'body': {'ok': True, 'data': {'job_id': '1' * 16}}}
ats_routing.remote = remote
async def followed(server, job, **more):
    return ('failed', 'changing places right now') if job == '0' * 16 else ('updated', 'On gaia: updated')
ats_routing.follow_remote_job = followed
async def sleep(seconds):
    moving(False); route(new)                              # the move ends while the push waits
for nonce, now in (('m1', new), ('m2', sid), ('m3', sid)):
    route(now); moving(now == sid); delivery(nonce)
    asyncio.run(ats_routing.process(hooks_runtime, store, nonce, sleep=sleep))
route(sid); moving(False); delivery('m4')                  # a deploy that simply failed is not tried again
asyncio.run(ats_routing.process(hooks_runtime, store, 'm4', sleep=sleep))
out['went'], out['moved'] = went, {k: v for k, v in states().items() if k[0] == 'm'}
with store.db() as db:
    out['moved_events'] = [[r['result'], r['delivery']] for r in db.execute("SELECT result,delivery FROM webhook_events WHERE delivery LIKE 'm%' ORDER BY id")]

# 3. an AI job whose process ended
jid = store.ai_submit(sid, sid, 'services.list', {})
with store.db() as db:
    db.execute("UPDATE ai_jobs SET state='running' WHERE id=?", (jid,))
out['fresh'] = store.ai_job(jid)['state']
with store.db() as db:
    db.execute("UPDATE ai_jobs SET created=? WHERE id=?", (time.time() - ats_cluster.AI_RUN_SECONDS - 120, jid))
job = store.ai_job(jid)
out['old'] = [job['state'], 'restarted' in job['result']['error'], store.ai_jobs()[0]['state']]
print('RESULT ' + json.dumps(out))
'''


class PushWaiting(unittest.TestCase):
    def test_waiting_restart_and_ai_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'c.sqlite3'), PYTHONPATH=str(ROOT), ATS_SECURITY_DB=str(Path(tmp) / 's.sqlite3'))
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        line = next((x for x in done.stdout.splitlines() if x.startswith('RESULT ')), None)
        self.assertIsNotNone(line, done.stderr[-2000:])
        out = json.loads(line[7:])
        self.assertEqual(out['offline'], [3, 'dispatched'], out)
        self.assertEqual(out['restart'], [1, 'dispatched'], out)
        self.assertEqual(out['events'], [['dispatched', 'd1'], ['dispatched', 'd2']])            # one line each in the history
        self.assertEqual(out['went'], [['gaia', 'm1'], ['pi', 'm2'], ['gaia', 'm2-1'], ['pi', 'm3'], ['gaia', 'm3-1'], ['pi', 'm4']])
        self.assertEqual(out['moved'], {'m1': 'updated', 'm2': 'updated', 'm3': 'updated', 'm4': 'failed'})
        self.assertEqual(out['moved_events'], [['updated', 'm1'], ['updated', 'm2'], ['updated', 'm3'], ['failed', 'm4']])          # still one line each
        self.assertEqual((out['fresh'], out['old']), ('running', ['failed', True, 'failed']))


if __name__ == '__main__':
    unittest.main()
