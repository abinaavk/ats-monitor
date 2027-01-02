"""Sign-in for the Android app: same password as the web, a phone-held credential, its own lock, listed under Devices.

Runs in a subprocess because the Monitor's app module is a process-wide singleton (see test_app_routes)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r'''
import json
import app as host
c = host.app.test_client()
H = {'X-ATS-App': '1'}
out = {}
out['no_header'] = c.post('/api/app/login', json={'password': 'pw'}).status_code
out['wrong_password'] = c.post('/api/app/login', json={'password': 'nope'}, headers=H).status_code
r = c.post('/api/app/login', json={'password': 'pw', 'model': 'Pixel 9<script>', 'lock': 'fingerprint'}, headers=H)
first = r.get_json(); out['login'] = r.status_code
cred = first['credential']
out['has_session'] = bool(first['session']) and first['expires_at'] > 0
out['status_with_cookie'] = c.get('/api/auth/status').status_code
fresh = host.app.test_client()
r = fresh.post('/api/app/session', json={'credential': cred}, headers=H)
out['unlock'] = r.status_code
out['unlock_session'] = bool(r.get_json().get('session'))
out['unlock_status'] = fresh.get('/api/auth/status').status_code
out['bad_credential'] = host.app.test_client().post('/api/app/session', json={'credential': 'x' * 40}, headers=H).status_code
# the lock changes with the password; "password" mode refuses a credential-only unlock
out['lock_wrong_pw'] = fresh.post('/api/app/lock', json={'lock': 'password', 'password': 'nope'}, headers=H).status_code
out['lock_password'] = fresh.post('/api/app/lock', json={'lock': 'password', 'password': 'pw'}, headers=H).status_code
out['unlock_when_password_mode'] = host.app.test_client().post('/api/app/session', json={'credential': cred}, headers=H).status_code
# re-login with the stored credential reuses the same device
fresh = host.app.test_client()
again = fresh.post('/api/app/login', json={'password': 'pw', 'credential': cred}, headers=H).get_json()
out['same_device'] = again['device_id'] == first['device_id'] and 'credential' not in again
# Devices tab
settings = fresh.get('/api/settings').get_json()
devices = fresh.get('/api/settings/devices').get_json()['devices']
phone = next(d for d in devices if d['id'] == first['device_id'])
out['listed'] = [phone['kind'], phone['app_lock'], phone['name']]
origin = {'Origin': 'http://localhost', 'X-CSRF-Token': settings['csrf_token']}
out['trust_refused'] = fresh.post(f"/api/settings/devices/{phone['id']}/trust", json={'password': 'pw'}, headers=origin).status_code
out['revoke'] = fresh.post(f"/api/settings/devices/{phone['id']}/revoke", json={'password': 'pw'}, headers=origin).status_code
out['after_revoke'] = host.app.test_client().post('/api/app/login', json={'password': 'pw', 'credential': cred}, headers=H).get_json().get('device_id') != first['device_id']
# signing out of the app makes its stored key useless too
away = host.app.test_client()
left = away.post('/api/app/login', json={'password': 'pw', 'lock': 'fingerprint'}, headers=H).get_json()
away.post('/logout', headers={'Origin': 'http://localhost'})
out['unlock_after_sign_out'] = host.app.test_client().post('/api/app/session', json={'credential': left['credential']}, headers=H).status_code
# the same phone without its key (password instead of fingerprint) keeps its entry, with a new key
phone = host.app.test_client()
one = phone.post('/api/app/login', json={'password': 'pw', 'model': 'Pixel 9', 'lock': 'fingerprint'}, headers=H).get_json()
two = phone.post('/api/app/login', json={'password': 'pw', 'model': 'Pixel 9', 'lock': 'fingerprint', 'device_id': one['device_id']}, headers=H).get_json()
listed = [d['id'] for d in phone.get('/api/settings/devices').get_json()['devices'] if not d.get('revoked_at')]
other = phone.post('/api/app/login', json={'password': 'pw', 'model': 'Pixel 9', 'lock': 'fingerprint', 'device_id': 'x' * 24}, headers=H).get_json()
out['same_entry'] = [one['device_id'] == two['device_id'], one['credential'] == two['credential'], listed.count(one['device_id']), other['device_id'] == one['device_id'],
                   host.app.test_client().post('/api/app/session', json={'credential': one['credential']}, headers=H).status_code]
print('RESULT ' + json.dumps(out))
'''


class AppAuthTests(unittest.TestCase):
    def test_the_app_signs_in_unlocks_and_is_listed_as_an_app_not_a_trusted_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='pw', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        line = next((l for l in done.stdout.splitlines() if l.startswith('RESULT ')), None)
        self.assertIsNotNone(line, done.stderr[-1500:])
        out = json.loads(line[7:])
        self.assertEqual((out['no_header'], out['wrong_password'], out['login']), (400, 401, 200), out)
        self.assertTrue(out['has_session'])
        self.assertEqual(out['status_with_cookie'], 200)
        self.assertEqual((out['unlock'], out['unlock_status']), (200, 200), out)
        self.assertTrue(out['unlock_session'])
        self.assertEqual(out['bad_credential'], 401)
        self.assertEqual((out['lock_wrong_pw'], out['lock_password'], out['unlock_when_password_mode']), (403, 200, 403), out)
        self.assertTrue(out['same_device'])
        self.assertEqual(out['listed'][:2], ['app', 'password'])
        self.assertEqual(out['listed'][2], 'Android app · Pixel 9script')
        self.assertEqual(out['trust_refused'], 400)
        self.assertEqual(out['revoke'], 200)
        self.assertTrue(out['after_revoke'])
        self.assertEqual(out['unlock_after_sign_out'], 401)
        self.assertEqual(out['same_entry'], [True, False, 1, False, 401])


if __name__ == '__main__':
    unittest.main()
