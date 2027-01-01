"""Everything of a site is lost with its server, and comes back from what the Monitor uploaded: the real Monitor with its pages' API and
signed channel, and the real ATS of two servers with real PostgreSQL (the servers of ATS's tests/machine.py). Only the storage is a
folder, behind a stand-in for rclone. Not part of the ordinary tests: needs root, PostgreSQL's server programs and an ATS checkout.

ATS_MODULE_DIR=../ats python3 tests/backups_rehearsal.py
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

import move_rehearsal
from move_rehearsal import machine
from test_central_backups import FAKE_RCLONE


class Backups(move_rehearsal.WithMonitor):
    def setUp(self):
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.storage = Path(tools.name) / 'storage'
        self.storage.mkdir()
        rclone = Path(tools.name) / 'rclone'
        rclone.write_text(FAKE_RCLONE)
        rclone.chmod(0o755)
        self.more = {'MONITOR_RCLONE': str(rclone), 'FAKE_REMOTE_ROOT': str(self.storage), 'MONITOR_BACKUP_STAGING': 'FOLDER/staging'}
        super().setUp()

    def job(self, server, method, path, body, seconds=120):
        status, answer = self.ask(method, path, body, server)
        self.assertEqual(status, 202, answer)
        ident = answer['data']['job_id']

        def over():
            job = self.ask('GET', f'/api/manage/jobs/{ident}', target=server)[1].get('data') or {}
            return job if job.get('status') in ('done', 'failed') else None
        job = self.until(over, seconds, path)
        self.assertEqual(job['status'], 'done', job)
        return job['result']['data']

    def central(self, method, path='', body=None, expect=200):
        status, answer = self.ask(method, '/api/central-backups' + path, body)
        self.assertEqual(status, expect, answer)
        return answer['data']

    def deploy(self, server):
        server.api('services.deploy', dict(name='demo', domain='demo.example.com', repo_url=machine.REPO, runtime='node', env={'SECRET': 'only-here'}))
        self.world.cf.records.clear()                         # these tunnels have no account, so the record is the owner's to make
        self.world.cf.add_record('example.com', 'CNAME', 'demo.example.com', next(t for t, _ in server.connectors()) + '.cfargotunnel.com', True)

    def test_a_server_dies_and_its_site_comes_back_on_another_one(self):
        for server in (self.home, self.cloud):
            server.api('databases.setup')
        self.deploy(self.home)
        self.home.api('databases.create', {'name': 'notes'})
        self.home.api('databases.link', {'name': 'notes', 'service': 'demo'})
        self.until(lambda: self.world.visit()[0] == 200, 30, 'the site')
        writer = machine.Writer(self.world)
        time.sleep(3)
        writer.end()
        saved = writer.saved
        self.assertGreater(len(saved), 5)

        # A plan through the Monitor: what arrives in the storage is encrypted and can be listed.
        self.central('PUT', '/settings', {'remote': 'box:ats'})
        self.central('PUT', '/plans', {'server_id': self.home.id, 'service': '*', 'mode': 'monitor', 'interval_hours': 24, 'retain': 5})
        self.central('POST', '/run', {'server_id': self.home.id, 'service': '*'}, 202)
        uploads = self.until(lambda: (lambda u: u if len(u) == 2 else None)(self.central('GET', '/uploads')['uploads']), 120, 'the uploads')
        stored = [p for p in self.storage.rglob('*.enc')]
        self.assertEqual(len(stored), 2)
        self.assertTrue(all(u['encrypted'] for u in uploads), uploads)
        for path in stored:
            self.assertTrue(path.read_bytes().startswith(b'Salted__'))

        # The server tests its own: everything that was saved comes back in the test, while the site runs on.
        for backup in self.ask('GET', '/api/manage/backups?name=demo', target=self.home)[1]['data']['backups']:
            tested = self.job(self.home, 'POST', '/api/manage/backups/verify', {'name': 'demo', 'id': backup['id']})
            self.assertEqual(tested['state'], 'passed', tested)
            self.assertIn(f'{len(saved)} rows', tested['message'])
        dump = self.ask('GET', '/api/manage/databases/backups?name=notes', target=self.home)[1]['data']['backups'][0]
        tested = self.job(self.home, 'POST', '/api/manage/databases/backups/test', {'id': dump['id']})
        self.assertEqual(tested['state'], 'passed', tested)
        self.assertIn(f'{len(saved)} rows', tested['message'])
        self.assertEqual(self.world.visit()[0], 200)

        # By hand, with nothing but the recovery key and openssl.
        keys = {k['of']: k for k in self.central('POST', '/keys', {})['keys']}
        self.assertEqual(set(keys), {'monitor', self.home.id, self.cloud.id})
        (self.folder / 'key.txt').write_text(keys['monitor']['key'])
        zipped = next(p for p in stored if p.name.endswith('.zip.enc'))
        subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-in', zipped, '-out', self.folder / 'by-hand.zip', '-pass', f"file:{self.folder / 'key.txt'}"], check=True)
        self.assertEqual((self.folder / 'by-hand.zip').read_bytes()[:2], b'PK')

        # The first server is gone for good. The other one gets an empty site, then both backups, and has everything again.
        self.home.power_off()
        self.deploy(self.cloud)
        for upload in uploads:
            self.central('POST', '/uploads/return', {'path': upload['path'], 'server_id': self.cloud.id}, 202)

        def arrived():
            rows = self.central('GET')['returns']
            self.assertNotIn('failed', [r['state'] for r in rows], rows)
            return len(rows) == 2 and all(r['state'] == 'done' for r in rows)
        self.until(arrived, 120, 'the way back')
        backup = self.ask('GET', '/api/manage/backups?name=demo', target=self.cloud)[1]['data']['backups'][0]
        self.job(self.cloud, 'POST', '/api/manage/backups/restore', {'name': 'demo', 'filename': backup['filename'], 'source': 'local'})
        dump = self.ask('GET', '/api/manage/databases/backups', target=self.cloud)[1]['data']['backups'][0]
        self.job(self.cloud, 'POST', '/api/manage/databases/revive', {'name': 'notes', 'backup_id': dump['id']})
        self.cloud.api('databases.link', {'name': 'notes', 'service': 'demo'})

        def back():
            status, value = self.world.visit()
            return value if status == 200 and value.get('big') is not None else None
        value = self.until(back, 30, 'the site')
        for place in ('lite', 'big', 'files'):
            self.assertEqual(sorted(value[place]), sorted(saved), place)
        print(f'\n  {len(saved)} writes, all back in SQLite, PostgreSQL and the folder')
        log = b''.join(p.read_bytes() for p in self.folder.rglob('*') if p.is_file() and p.name not in ('key.txt',) and 'registry' not in p.name)
        for key in (k for k in keys.values() if k.get('key')):
            self.assertNotIn(key['key'].encode(), log)                        # no key in a job, a log or the record of who did what


if __name__ == '__main__':
    unittest.main()
