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
import os, shutil, sys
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
if args[0] == 'copyto':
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

def fake_remote(server, payload, timeout=None):
    path, method, body = payload['path'], payload['method'], payload.get('body')
    calls.append((method, path.split('?')[0]))
    if path == '/api/manage/services':
        return {'status': 200, 'body': {'ok': True, 'data': {'services': [{'name': 'shop'}, {'name': 'blog', 'database_mode': 'remote'}, {'name': 'notes'}]}}}
    if path == '/api/manage/backups' and method == 'POST':
        if body['name'] == 'notes' and os.environ.get('FAIL_NOTES'):
            return {'status': 200, 'body': {'ok': True, 'data': {'job_id': 'job-fail-0001'}}}
        counter[0] += 1
        name = '%s_20261225_%06d.zip' % (body['name'], counter[0])
        if body['gdrive']: DRIVE.append(name)
        FILES[name] = os.urandom(5 * 1024 * 1024 + 17)       # three parts
        return {'status': 202, 'body': {'ok': True, 'data': {'job_id': 'job-%s' % name.replace('.', '-')}}}
    if path.startswith('/api/manage/jobs/job-fail'):
        return {'status': 200, 'body': {'ok': True, 'data': {'status': 'failed', 'result': {'ok': False, 'code': 'failed', 'error': 'No database files were backed up'}}}}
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
            piece = b'x' + piece[1:]
        return {'status': 200, 'body': {'ok': True, 'data': {'filename': q['filename'], 'index': i, 'parts': 3, 'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest() if i == 0 else None, 'data': base64.b64encode(piece).decode()}}}
    raise AssertionError(path)

cluster_support.remote = fake_remote
central_backups._make_backup.__defaults__ = (lambda s: None, central_backups.time.monotonic)      # no real waiting between job polls
out = {}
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
out['same_bytes'] = all(open(os.path.join(folder, 'shop', n), 'rb').read() == FILES[n] for n in out['kept'].get('shop', []))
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
        self.assertEqual(out['kept'], {'notes': ['notes_20261225_000004.zip', 'notes_20261225_000006.zip'],
                                       'shop': ['shop_20261225_000003.zip', 'shop_20261225_000005.zip']})
        self.assertTrue(out['same_bytes'])
        self.assertEqual(out['runs'], [['notes', 'done'], ['shop', 'done']])
        self.assertIsNone(out['last_error'])
        self.assertEqual(out['staging_left'], [])
        self.assertEqual(len(out['server_mode'][0]), 2)                # "keep 1": the older upload of this plan is removed, the one made by hand stays
        self.assertEqual(out['server_mode'][1], out['server_mode'][0][:1])
        self.assertEqual(out['server_mode_calls'], [])                 # the server uploads itself: nothing is copied here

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
