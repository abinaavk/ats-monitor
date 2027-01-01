"""Backups for every server from the Monitor (central_backups.py).

The server side is a fake that answers like a server's /api/manage routes over the signed channel, and rclone is a small
script that copies into a local folder, so the Monitor's real code runs end to end without a network. Control mode is
chosen at import time, so each check runs in its own process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

FAKE_RCLONE = r'''#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
assert args[0] == '--config', args
args = args[2:]
store = Path(os.environ['FAKE_REMOTE_ROOT'])
def local(p):
    remote, _, rest = p.partition(':')
    return store / remote / rest
with open(store / 'calls.log', 'a') as f:
    f.write(' '.join(args) + '\n')
if args[0] == 'copyto' and ':' in args[1]:
    if not local(args[1]).is_file(): sys.exit('object not found')
    shutil.copy(local(args[1]), args[2])
elif args[0] == 'lsjson':
    top = local(args[-1])
    if not top.is_dir(): sys.exit('directory not found')
    print(json.dumps([{'Path': str(p.relative_to(top)), 'Size': p.stat().st_size} for p in sorted(top.rglob('*')) if p.is_file()]))
elif args[0] == 'copyto':
    dest = local(args[2]); dest.parent.mkdir(parents=True, exist_ok=True); shutil.copy(args[1], dest)
elif args[0] == 'lsf':
    folder = local(args[-1])
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        print(p.name)
elif args[0] == 'deletefile':
    local(args[1]).unlink()
else:
    sys.exit(3)
'''

SCRIPT = r'''
import base64, hashlib, json, os, secrets, sys
import cluster_support, central_backups
store = cluster_support.registry(cluster_support.Store)
store.configure_monitor('M')
sid = secrets.token_hex(16)
code, _ = store.make_join_code(10, None)
store.redeem_join(code, sid, 'web 1', secrets.token_hex(32), None)
store = central_backups._store()
FILES = {}
counter = [0]
DRIVE, deleted = [], []
calls = []

DUMPS, NAMES = {}, {'club': 'club_ab12', 'loose': 'loose_cd34'}
def zipped(data):
    import io, zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z: z.writestr('app.db', data)
    return out.getvalue()
ok = lambda data, status=200: {'status': status, 'body': {'ok': True, 'data': data}}

def databases(path, method, body):
    mode = os.environ.get('DATABASES')
    if not mode:                                             # a server whose Monitor is from before managed databases
        return {'status': 404, 'body': None}
    if mode == 'old ATS':
        return {'status': 422, 'body': {'ok': False, 'code': 'unsupported', 'error': 'Unsupported operation'}}
    if mode == 'broken':
        return {'status': 500, 'body': {'ok': False, 'code': 'failed', 'error': 'disk I/O error'}}
    if path == '/api/manage/databases':
        return ok({'databases': [{'name': n, 'pg': p, 'services': [{'name': 'shop'}] if p == 'club_ab12' else []} for n, p in NAMES.items()],
                   'services': [{'service': 'shop', 'own_backup': False}, {'service': 'notes', 'own_backup': True}]})
    if path.endswith('/backup') and method == 'POST':
        assert body['scheduled'] is True
        name = path.split('/')[-2]; counter[0] += 1
        # the newest name sorts first, as after a rename: only the time says which copy is old
        DUMPS[counter[0]] = ('%s_20261225_%06d_ab12.dump' % ('abc'[-(counter[0] % 3) - 1] + name, counter[0]), NAMES[name], b'PGDMP' + os.urandom(3 * 1024 * 1024), body['gdrive'])
        return ok({'job_id': 'job-dump-%d' % counter[0]}, 202)
    if path.startswith('/api/manage/databases/backups/part'):
        q = dict(x.split('=') for x in path.split('?')[1].split('&'))
        name, _, data, _ = DUMPS[int(q['id'])]; i = int(q['index'])
        return ok({'filename': name, 'index': i, 'parts': 2, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest() if i == 0 else None,
                   'data': base64.b64encode(data[i * 2097152:(i + 1) * 2097152]).decode()})
    if path.startswith('/api/manage/databases/backups?name='):
        return ok({'backups': [{'id': k, 'filename': v[0] + '.enc', 'location': 'gdrive', 'reason': 'scheduled'} for k, v in DUMPS.items() if v[3]]
                              + [{'id': 999, 'filename': 'aclub_20200101_000000_ab12.dump.enc', 'location': 'gdrive', 'reason': 'manual'}]})
    if path == '/api/manage/databases/backups' and method == 'DELETE':
        deleted.append(DUMPS[body['id']][0]); return ok({})
    raise AssertionError(path)

def opened(path):
    """What a person gets with the key and the one openssl command of the docs, without any Monitor."""
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as tmp:
        open(tmp + '/key', 'w').write(central_backups.backup_vault._keys(store)['current'])
        assert b'PK' != open(path, 'rb').read(2) and not open(path, 'rb').read(5) == b'PGDMP'
        subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-in', path, '-out', tmp + '/out', '-pass', 'file:' + tmp + '/key'], check=True, capture_output=True)
        return open(tmp + '/out', 'rb').read()

def fake_remote(server, payload, timeout=None):
    path, method, body = payload['path'], payload['method'], payload.get('body')
    calls.append((method, path.split('?')[0]))
    if path == '/api/manage/services':
        return {'status': 200, 'body': {'ok': True, 'data': {'services': [{'name': 'shop'}, {'name': 'blog', 'database_mode': 'remote'}, {'name': 'notes'}]}}}
    if path.startswith('/api/manage/databases'):
        return databases(path, method, body)
    if path == '/api/manage/backups' and method == 'POST':
        if body['name'] == 'notes' and os.environ.get('FAIL_NOTES'):
            return {'status': 200, 'body': {'ok': True, 'data': {'job_id': 'job-fail-0001'}}}
        counter[0] += 1
        name = '%s_20261225_%06d.zip' % (body['name'], counter[0])
        if body['gdrive']: DRIVE.append(name)
        FILES[name] = zipped(os.urandom(5 * 1024 * 1024 + 17))       # three parts
        return {'status': 202, 'body': {'ok': True, 'data': {'job_id': 'job-%s' % name.replace('.', '-')}}}
    if path.startswith('/api/manage/jobs/job-fail'):
        return {'status': 200, 'body': {'ok': True, 'data': {'status': 'failed', 'result': {'ok': False, 'code': 'failed', 'error': 'No database files were backed up'}}}}
    if path.startswith('/api/manage/jobs/job-dump-'):
        n = int(path.split('?')[0].rsplit('-', 1)[1])
        return ok({'status': 'done', 'result': {'ok': True, 'data': {'id': n, 'filename': DUMPS[n][0], 'size_bytes': len(DUMPS[n][2])}}})
    if path.startswith('/api/manage/jobs/'):
        name = path.split('/')[-1].split('?')[0][4:].rsplit('-', 1)[0] + '.zip'
        return {'status': 200, 'body': {'ok': True, 'data': {'status': 'done', 'result': {'ok': True, 'data': {'filename': name, 'size_bytes': len(FILES[name])}}}}}
    if path.startswith('/api/manage/backups?name='):
        rows = [{'id': i, 'filename': n, 'location': 'gdrive'} for i, n in enumerate(DRIVE)] + [{'id': 99, 'filename': 'shop_by_hand.zip', 'location': 'gdrive'}]
        return {'status': 200, 'body': {'ok': True, 'data': {'backups': rows}}}
    if path == '/api/manage/backups' and method == 'DELETE':
        deleted.append(DRIVE[body['id']])
        return {'status': 200, 'body': {'ok': True, 'data': {}}}
    if path.startswith('/api/manage/backups/part'):
        q = dict(x.split('=') for x in path.split('?')[1].split('&'))
        data, i = FILES[q['filename']], int(q['index'])
        piece = data[i * 2097152:(i + 1) * 2097152]
        if os.environ.get('CORRUPT') and i == 1:
            piece = bytes([piece[0] ^ 1]) + piece[1:]
        return {'status': 200, 'body': {'ok': True, 'data': {'filename': q['filename'], 'index': i, 'parts': 3, 'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest() if i == 0 else None, 'data': base64.b64encode(piece).decode()}}}
    raise AssertionError(path)

cluster_support.remote = fake_remote
central_backups._make_backup.__defaults__ = (lambda s: None, central_backups.time.monotonic)      # no real waiting between job polls
out = {}
if os.environ.get('VAULT'):
    exec(os.environ['VAULT'])
    sys.exit()
try:
    central_backups.set_plan(store, sid, '*', 'monitor', 24, 2)
except ValueError as e:
    out['needs_remote'] = str(e)
central_backups.set_remote(store, 'fake:ats-backups')
try:
    central_backups.set_remote(store, 'fake:../etc')
except ValueError:
    out['bad_remote'] = 'refused'
central_backups.set_plan(store, sid, '*', 'monitor', 24, 2)
plan = central_backups.plans(store)[0]
for _ in range(3):
    central_backups.run_plan(store, plan)
remote_root = os.environ['FAKE_REMOTE_ROOT']
folder = os.path.join(remote_root, 'fake', 'ats-backups', 'web-1')
out['kept'] = {svc: sorted(os.listdir(os.path.join(folder, svc))) for svc in sorted(os.listdir(folder))} if os.path.isdir(folder) else {}
base = os.path.join(folder, 'databases')
out['databases'] = {d: sorted(n[-24:-14] for n in os.listdir(os.path.join(base, d))) for d in sorted(os.listdir(base))} if os.path.isdir(base) else {}
out['same_dumps'] = all(opened(os.path.join(base, pg, n + '.enc')) == data for n, pg, data, _ in DUMPS.values() if os.path.exists(os.path.join(base, pg, n + '.enc')))
out['same_bytes'] = all(n.endswith('.enc') and opened(os.path.join(folder, 'shop', n)) == FILES[n[:-4]] for n in out['kept'].get('shop', []))
out['runs'] = sorted({(r['service'], r['state']) for r in central_backups.runs(store)})
out['last_error'] = central_backups.plans(store)[0]['last_error']
out['staging_left'] = os.listdir(os.environ['MONITOR_BACKUP_STAGING']) if os.path.isdir(os.environ['MONITOR_BACKUP_STAGING']) else []
out['server_mode_calls'] = None
central_backups.set_plan(store, sid, 'shop', 'server', 6, 3)
calls.clear()
central_backups.run_plan(store, [p for p in central_backups.plans(store) if p['service'] == 'shop'][0])
out['server_mode_calls'] = [c for c in calls if 'part' in c[1]]
central_backups.set_plan(store, sid, 'shop', 'server', 6, 1)
central_backups.run_plan(store, [p for p in central_backups.plans(store) if p['service'] == 'shop'][0])
out['server_mode'] = [DRIVE, deleted]
out['last_runs'] = [r['service'] for r in central_backups.runs(store, 1)]
print('RESULT ' + json.dumps(out))
'''


# The life of an upload after it was made: kept keys, the weekly check, and the way back to a server. The server side asks for the parts
# through the real /agent/v1/backup answer, as ats_offsite.py does.
VAULT = r'''
import shutil
vault = central_backups.backup_vault
root = os.path.join(os.environ['FAKE_REMOTE_ROOT'], 'fake', 'ats-backups')
central_backups.set_remote(store, 'fake:ats-backups')
out['nothing_yet'] = vault.uploads(store)
central_backups.set_plan(store, sid, '*', 'monitor', 24, 3)
plan = central_backups.plans(store)[0]
central_backups.run_plan(store, plan)
notes = [u for u in vault.uploads(store) if u['name'] == 'notes'][0]
plain = open(os.path.join(root, 'web-1/notes/notes_db_20200101_000000_123456.zip'), 'wb')       # from before uploads were encrypted
import io, zipfile
made = io.BytesIO()
with zipfile.ZipFile(made, 'w') as z: z.writestr('app.db', 'old but good')
plain.write(made.getvalue()); plain.close()
open(os.path.join(root, 'web-1/notes/readme.txt'), 'w').write('not ours')
out['listed'] = [(u['server'], u['kind'], u['name'], u['encrypted']) for u in vault.uploads(store)]

# ── the weekly check ──
import ats_notify
sent = []
ats_notify.send = lambda config, title, message, level='info', **k: sent.append((title, message))
due = vault.check_due(store)
out['due'] = len(due)
out['checked'] = [vault.check(store, p) for p in due]
out['due_again'], out['due_next_week'] = len(vault.check_due(store)), len(vault.check_due(store, central_backups.time.time() + 7 * 86400))
path = os.path.join(root, notes['path'])
good = open(path, 'rb').read()
open(path, 'wb').write(good[:-5000])
out['damaged'] = [vault.check(store, notes['path']), len(sent), vault.checks(store)['web-1/notes']['state']]
open(path, 'wb').write(good)
out['good_again'] = vault.check(store, notes['path'])

# ── back to a server ──
got = {}
def take(body, kind):
    me, index, parts, data = store.server(sid), 0, 1, b''
    other = dict(me, id='f' * 32)
    got['other_server'] = vault.part(store, other, {'kind': 'backup', 'ticket': body['ticket'], 'index': 0})['ok']
    while index < parts:
        answer = vault.part(store, me, {'kind': 'backup', 'ticket': body['ticket'], 'index': index})
        assert answer['ok'], answer
        parts = answer['parts']; index += 1
        data += base64.b64decode(answer['data'])
        if index == 1: got['sha'] = answer['sha256']
    assert hashlib.sha256(data).hexdigest() == got['sha']
    got.update(kind=kind, data=data, name=answer['filename'], past=vault.part(store, me, {'kind': 'backup', 'ticket': body['ticket'], 'index': parts})['ok'], ticket=body['ticket'])
before = fake_remote
def with_fetch(server, payload, timeout=None):
    if payload['path'] == '/api/manage/backups/fetch':
        take(payload['body'], 'service'); assert payload['body']['name'] == 'notes'
        return ok({'job_id': 'job-fetched-1'}, 202)
    if payload['path'] == '/api/manage/databases/backups/fetch':
        take(payload['body'], payload['body']['pg'])
        return ok({'job_id': 'job-fetched-1'}, 202)
    if payload['path'].startswith('/api/manage/jobs/job-fetched'):
        return ok({'status': 'done', 'result': {'ok': True, 'data': {'here': False}}})
    if payload['path'] == '/api/manage/backups/key':
        given = (payload['body'] or {}).get('key')
        return ok({'id': 'added'} if given else {'key': 'cd' * 32, 'id': vault.key_id('cd' * 32)})
    return before(server, payload, timeout)
cluster_support.remote = with_fetch
central_backups._wait_job.__defaults__ = (lambda s: None, central_backups.time.monotonic)
vault.give_back(store, notes['path'], sid, start=False)
assert vault.returns(store)[0]['state'] == 'done', vault.returns(store)[0]
out['back'] = [got['data'] == FILES[notes['filename'][:-4]], got['name'], got['other_server'], got['past'], vault.returns(store)[0]['state']]
out['ticket_ended'] = vault.part(store, store.server(sid), {'kind': 'backup', 'ticket': got['ticket'], 'index': 0})['ok']
old = [u for u in vault.uploads(store) if not u['encrypted']][0]
vault.give_back(store, old['path'], sid, start=False)
out['old_back'] = [got['data'] == made.getvalue(), vault.returns(store)[0]['state']]
club = [u for u in vault.uploads(store) if u['kind'] == 'database'][0]
vault.give_back(store, club['path'], sid, start=False)
out['dump_back'] = [got['kind'], got['data'] == [d for n, p, d, _ in DUMPS.values() if p == club['pg']][0], 'Bring back a backup' in vault.returns(store)[0]['message']]
refused = []
for bad in ('../x', 'web-1/notes/readme.txt', None, 'web-1/notes/other_20200101_000000.zip'):
    try: vault.give_back(store, bad, sid, start=False)
    except ValueError: refused.append(bad)
out['refused'] = len(refused)
out['staging'] = os.listdir(central_backups.STAGING)

# ── keys ──
keys = vault.show_keys(store)
out['keys'] = [(k['who'], k['key'] if k['of'] != 'monitor' else len(k['key'])) for k in keys]
out['not_told'] = keys[0]['key'] not in json.dumps([vault.about_keys(store), vault.returns(store), vault.uploads(store)])
vault.keys_saved(store, {k['of']: k['id'] for k in keys})
out['saved'] = vault.about_keys(store)['saved'] == {k['of']: k['id'] for k in keys}
out['server_key'] = vault.add_key(store, 'EF' * 32, sid)
# The Monitor's disk dies. A new one, set up with the same storage, is given the kept key.
with store.db() as db:
    for table in ('kv',): db.execute("DELETE FROM kv WHERE key='backup_keys'")
    db.execute('DELETE FROM backup_uploads')
try: vault.give_back(store, notes['path'], sid, start=False)
finally: out['new_monitor_without_key'] = vault.returns(store)[0]['message']
out['added'] = vault.add_key(store, keys[0]['key'])['used_for']
got.clear()
vault.give_back(store, notes['path'], sid, start=False)
out['new_monitor_with_key'] = got['data'] == FILES[notes['filename'][:-4]]
central_backups.run_plan(store, plan)
out['added_later'] = vault.add_key(store, '12' * 32)['used_for']
out['current_stays'] = vault.about_keys(store)['id'] == keys[0]['id']
print('RESULT ' + json.dumps(out))
'''


class CentralBackups(unittest.TestCase):
    def run_script(self, **extra):
        with tempfile.TemporaryDirectory() as tmp:
            rclone = Path(tmp) / 'rclone'
            rclone.write_text(FAKE_RCLONE)
            rclone.chmod(0o755)
            remote = Path(tmp) / 'remote'
            remote.mkdir()
            env = dict(os.environ, MONITOR_CONTROL_DB=str(Path(tmp) / 'c.sqlite3'), PYTHONPATH=str(ROOT), MONITOR_RCLONE=str(rclone),
                       MONITOR_RCLONE_CONFIG=str(Path(tmp) / 'rclone.conf'), MONITOR_BACKUP_STAGING=str(Path(tmp) / 'staging'),
                       FAKE_REMOTE_ROOT=str(remote), ATS_SECURITY_DB=str(Path(tmp) / 's.sqlite3'), **extra)
            env.pop('ATS_MODULE_DIR', None)
            done = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        line = next((l for l in done.stdout.splitlines() if l.startswith('RESULT ')), None)
        self.assertIsNotNone(line, done.stderr[-2000:])
        return json.loads(line[7:])

    def test_backups_are_copied_checked_uploaded_and_pruned(self):
        out = self.run_script()
        self.assertIn('rclone remote first', out['needs_remote'])
        self.assertEqual(out['bad_remote'], 'refused')
        # Three runs, keep two: the oldest copy of each service is gone; the remote-database service is never backed up.
        self.assertEqual(out['kept'], {'notes': ['notes_20261225_000004.zip.enc', 'notes_20261225_000006.zip.enc'],
                                       'shop': ['shop_20261225_000003.zip.enc', 'shop_20261225_000005.zip.enc']})
        self.assertTrue(out['same_bytes'])
        self.assertEqual(out['runs'], [['notes', 'done'], ['shop', 'done']])
        self.assertIsNone(out['last_error'])
        self.assertEqual(out['staging_left'], [])
        self.assertEqual(len(out['server_mode'][0]), 2)                # "keep 1": the older upload of this plan is removed, the one made by hand stays
        self.assertEqual(out['server_mode'][1], out['server_mode'][0][:1])
        self.assertEqual(out['server_mode_calls'], [])                 # the server uploads itself: nothing is copied here

    def test_managed_databases_are_backed_up_on_their_own_and_nothing_twice(self):
        out = self.run_script(DATABASES='yes')
        self.assertIsNone(out['last_error'])
        # shop keeps everything in the database "club": the database is backed up, and shop is not asked for a backup it has nothing for.
        self.assertEqual(out['runs'], [['databases/club', 'done'], ['databases/loose', 'done'], ['notes', 'done']])
        self.assertEqual(sorted(out['kept']), ['databases', 'notes'])
        self.assertEqual(sorted(out['databases']), ['club_ab12', 'loose_cd34'])          # by the name that a rename does not change
        self.assertTrue(out['same_dumps'])
        self.assertEqual(out['databases']['club_ab12'], ['225_000005', '225_000008'])    # keep 2: the two newest by time, not by name
        # shop's own plan follows its record: it backs up the database shop uses, on the server's Drive, and prunes only its own copies.
        self.assertEqual(out['last_runs'], ['databases/club'])
        self.assertEqual(len(out['server_mode'][1]), 1)
        self.assertEqual(out['staging_left'], [])

    def test_servers_without_managed_databases_work_as_before(self):
        for mode in ('', 'old ATS'):
            out = self.run_script(DATABASES=mode)
            self.assertIsNone(out['last_error'])
            self.assertEqual(sorted(out['kept']), ['notes', 'shop'])

    def test_databases_that_cannot_be_listed_do_not_stop_the_services(self):
        out = self.run_script(DATABASES='broken')
        self.assertIn('could not be listed (disk I/O error)', out['last_error'])
        self.assertEqual(sorted(out['kept']), ['notes', 'shop'])
        self.assertIn(['databases', 'failed'], out['runs'])

    def test_uploads_are_checked_come_back_and_survive_the_monitor(self):
        out = self.run_script(DATABASES='yes', VAULT=VAULT)
        self.assertEqual(out['nothing_yet'], [])
        self.assertEqual(sum(1 for u in out['listed'] if u[3]), 3)                # one service with files of its own and two databases
        self.assertEqual([u for u in out['listed'] if not u[3]], [['web-1', 'service', 'notes', False]])
        self.assertEqual((out['due'], out['checked'], out['due_again'], out['due_next_week']), (3, ['passed'] * 3, 0, 3))
        self.assertEqual((out['damaged'], out['good_again']), (['failed', 1, 'failed'], 'passed'))
        self.assertEqual([out['back'][0]] + out['back'][2:], [True, False, False, 'done'])
        self.assertTrue(out['back'][1].endswith('.zip'))
        self.assertEqual((out['ticket_ended'], out['old_back'], out['dump_back']), (False, [True, 'done'], ['club_ab12' if out['dump_back'][0] == 'club_ab12' else 'loose_cd34', True, True]))
        self.assertEqual((out['refused'], out['staging']), (4, []))
        self.assertEqual(out['keys'], [['This Monitor', 64], ['web 1', 'cd' * 32]])
        self.assertEqual((out['not_told'], out['saved'], out['server_key']), (True, True, {'id': 'added'}))
        self.assertIn('recovery keys opens it', out['new_monitor_without_key'])
        self.assertEqual((out['added'], out['new_monitor_with_key'], out['added_later'], out['current_stays']), ('everything', True, 'older copies', True))

    def test_a_corrupt_copy_is_not_uploaded(self):
        out = self.run_script(CORRUPT='1')
        self.assertEqual(out['kept'], {})
        self.assertIn('checksum', out['last_error'])
        self.assertEqual(out['staging_left'], [])

    def test_one_failing_service_does_not_stop_the_others(self):
        out = self.run_script(FAIL_NOTES='1')
        self.assertIn('notes: ', out['last_error'])
        self.assertIn('No database files were backed up', out['last_error'])      # the server's own reason
        self.assertEqual(sorted(out['kept']), ['shop'])
        self.assertIn(['notes', 'failed'], out['runs'])


if __name__ == '__main__':
    unittest.main()
