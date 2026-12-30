"""Device credentials, isolation, persistence and authorization regression tests."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from flask import Flask, jsonify, session
import security


class BootstrapTests(unittest.TestCase):
    def test_fresh_install_requires_password_and_preserves_existing_account(self):
        from contextlib import closing
        import sqlite3
        from werkzeug.security import check_password_hash

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            path = tmp + '/security.sqlite3'

            def make_app():
                app = Flask(__name__)
                app.config['ATS_SECURITY_DB'] = path
                security.init_app(app, None)
                return app

            for value in [None, '']:
                if value is not None:
                    os.environ['ATS_ACCESS_PASSWORD'] = value
                with self.assertRaisesRegex(RuntimeError, 'ATS_ACCESS_PASSWORD'):
                    make_app()

            os.environ['ATS_ACCESS_PASSWORD'] = 'private-test-password'
            make_app()
            with closing(sqlite3.connect(path)) as db:
                original = db.execute("SELECT value FROM security_meta WHERE key='password_hash'").fetchone()[0]
            self.assertTrue(check_password_hash(original, 'private-test-password'))

            for value in [None, '', 'different-test-password']:
                os.environ.pop('ATS_ACCESS_PASSWORD', None)
                if value is not None:
                    os.environ['ATS_ACCESS_PASSWORD'] = value
                make_app()
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT value FROM security_meta WHERE key='password_hash'").fetchone()[0], original)


class HeadlessBootstrapTests(unittest.TestCase):
    def test_the_headless_global_adapter_starts_without_a_password_but_the_browser_monitor_still_needs_one(self):
        # The Global adapter (remote_host.py) imports app.py and never serves a login. Requiring ATS_ACCESS_PASSWORD there made every
        # request to a freshly set up Global fail with "adapter-error: RuntimeError".
        from contextlib import closing
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'ATS_MONITOR_HEADLESS': '1'}, clear=True):
            path = tmp + '/security.sqlite3'
            app = Flask(__name__)
            app.config['ATS_SECURITY_DB'] = path
            security.init_app(app, None)
            with closing(sqlite3.connect(path)) as db:
                self.assertIsNone(db.execute("SELECT value FROM security_meta WHERE key='password_hash'").fetchone())
            os.environ.pop('ATS_MONITOR_HEADLESS')
            browser = Flask(__name__)
            browser.config['ATS_SECURITY_DB'] = path
            with self.assertRaisesRegex(RuntimeError, 'ATS_ACCESS_PASSWORD'):
                security.init_app(browser, None)


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=self.tmp.name+'/security.sqlite3'
        self.env=patch.dict(os.environ,{'ATS_COOKIE_SECURE':'false'})
        self.env.start()
        self.app=self.make_app()
        self.a=self.app.test_client();self.b=self.app.test_client()

    def tearDown(self):
        self.env.stop();self.tmp.cleanup()

    def make_app(self):
        app=Flask(__name__,template_folder=str(Path(__file__).resolve().parents[1]/'templates'))
        app.config.update(TESTING=True,ATS_SECURITY_DB=self.path)
        security.init_app(app,'test-password')
        app.add_url_rule('/',view_func=lambda:jsonify(ok=True))
        return app

    def login(self,c):
        c.get('/login')
        with c.session_transaction() as s:csrf=s['login_csrf']
        r=c.post('/login',data={'password':'test-password','csrf_token':csrf})
        self.assertEqual(r.status_code,302)
        return c.get('/api/settings').json['current_device_id']

    def change(self,c,path,body=None):
        csrf=c.get('/api/settings').json['csrf_token']
        return c.post(path,json={'password':'test-password',**(body or {})},headers={'X-CSRF-Token':csrf})

    def trust(self,c,did):
        return self.change(c,'/api/settings/devices/'+did+'/trust')

    def test_unauthorized_endpoints_and_forged_legacy_cookie(self):
        for endpoint in ['/','/api/settings','/api/settings/devices','/api/auth/status']:
            self.assertIn(self.a.get(endpoint).status_code,(302,401))
        with self.a.session_transaction() as s:s['authenticated']=True
        self.assertEqual(self.a.get('/api/settings').status_code,401)

    def test_login_csrf_and_password(self):
        self.assertEqual(self.a.post('/login',data={'password':'test-password'}).status_code,403)
        self.a.get('/login')
        with self.a.session_transaction() as s:csrf=s['login_csrf']
        self.assertEqual(self.a.post('/login',data={'password':'wrong','csrf_token':csrf}).status_code,401)
        self.assertEqual(self.a.post('/login',data={'password':'test-password','csrf_token':csrf},headers={'Origin':'https://attacker.example'}).status_code,403)
        self.login(self.a)

    def form_token(self, response):
        import re
        return re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))[1]

    def test_open_login_tabs_keep_first_form_valid(self):
        first = self.form_token(self.a.get('/login'))
        second = self.form_token(self.a.get('/login'))
        self.assertEqual(first, second)
        response = self.a.post('/login', data={'password': 'test-password', 'csrf_token': first})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.a.get('/api/auth/status').status_code, 200)

    def test_lost_cookie_error_form_can_retry_without_reload(self):
        old = self.form_token(self.a.get('/login'))
        self.a.delete_cookie('session')
        response = self.a.post('/login', data={'password': 'test-password', 'csrf_token': old})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.a.get('/api/auth/status').status_code, 401)
        fresh = self.form_token(response)
        self.assertNotEqual(old, fresh)
        response = self.a.post('/login', data={'password': 'test-password', 'csrf_token': fresh})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.a.get('/api/auth/status').status_code, 200)

    def test_rejected_origin_and_token_never_authenticate(self):
        old = self.form_token(self.a.get('/login'))
        for headers, token in [({'Origin': 'https://attacker.example'}, old), ({}, 'forged')]:
            response = self.a.post('/login', data={'password': 'test-password', 'csrf_token': token}, headers=headers)
            self.assertEqual(response.status_code, 403)
            self.assertEqual(self.a.get('/api/auth/status').status_code, 401)
            self.assertNotEqual(self.form_token(response), token)
        fresh = self.form_token(response)
        self.assertEqual(self.a.post('/login', data={'password': 'test-password', 'csrf_token': fresh}).status_code, 302)

    def test_metadata_and_unavailable_fields(self):
        self.login(self.a)
        d=self.a.get('/api/settings/devices').json['devices'][0]
        self.assertTrue(d['current']);self.assertIsNone(d['mac']);self.assertIsNone(d['location'])
        self.assertEqual(d['active_sessions'],1);self.assertIsNone(d['trusted_until'])

    def test_absolute_expiry_not_extended_by_keepalive(self):
        self.login(self.a)
        expires=self.a.get('/api/auth/status').json['expires_at']
        with patch('security.time.time',return_value=expires-1):
            self.assertEqual(self.a.post('/api/session-keepalive').json['expires_at'],expires)
        with patch('security.time.time',return_value=expires+1):
            self.assertEqual(self.a.get('/api/auth/status').status_code,401)

    def test_csrf_and_password_required_for_mutation(self):
        did=self.login(self.a);path='/api/settings/devices/'+did+'/trust'
        self.assertEqual(self.a.post(path,json={'password':'test-password'}).status_code,403)
        csrf=self.a.get('/api/settings').json['csrf_token']
        self.assertEqual(self.a.post(path,json={'password':'bad'},headers={'X-CSRF-Token':csrf}).status_code,403)
        self.assertEqual(self.a.post(path,json={'password':'test-password'},headers={'X-CSRF-Token':csrf,'Origin':'http://evil.test'}).status_code,403)
        self.assertFalse(self.a.get('/api/auth/status').json['trusted'])

    def test_trust_isolated_and_persistent_reauthentication(self):
        first=self.login(self.a);self.login(self.b)
        self.assertEqual(self.trust(self.a,first).status_code,200)
        self.assertTrue(self.a.get('/api/auth/status').json['trusted'])
        self.assertFalse(self.b.get('/api/auth/status').json['trusted'])
        self.a.delete_cookie(security.SESSION_COOKIE)
        self.a.delete_cookie('session')
        self.assertEqual(self.a.get('/login').status_code,302)
        self.assertTrue(self.a.get('/api/auth/status').json['trusted'])

    def test_trust_absolute_expiry(self):
        did=self.login(self.a);self.trust(self.a,did)
        expires=self.a.get('/api/auth/status').json['expires_at']
        with patch('security.time.time',return_value=expires+1):
            self.assertEqual(self.a.get('/api/settings').status_code,401)

    def test_sign_in_clears_out_long_ended_sessions_and_the_oldest_activity(self):
        import sqlite3,time
        self.login(self.a);now=time.time()
        with sqlite3.connect(self.path) as db:
            old=db.execute('SELECT * FROM auth_sessions').fetchone();columns=[x[1] for x in db.execute('PRAGMA table_info(auth_sessions)')]
            for number,ended in ((1,now-31*86400),(2,now-86400)):
                row=dict(zip(columns,old));row.update(token_hash='old'+str(number),expires_at=ended);row.pop('id',None)
                db.execute(f"INSERT INTO auth_sessions({','.join(row)}) VALUES({','.join('?'*len(row))})",list(row.values()))
            fields=[x[1] for x in db.execute('PRAGMA table_info(security_audit)')];entry=dict(zip(fields,db.execute('SELECT * FROM security_audit').fetchone()));entry.pop('id')
            db.execute("INSERT INTO security_meta VALUES('log_keep_rows','20000')")      # Activity > Full log > how long it is kept
            db.executemany(f"INSERT INTO security_audit({','.join(entry)}) VALUES({','.join('?'*len(entry))})",[list(entry.values())]*20050)
        self.login(self.b)
        with sqlite3.connect(self.path) as db:
            self.assertEqual({x[0] for x in db.execute("SELECT token_hash FROM auth_sessions WHERE token_hash LIKE 'old%'")},{'old2'})
            self.assertLessEqual(db.execute('SELECT count(*) FROM security_audit').fetchone()[0],20005)
        self.assertEqual(self.a.get('/api/settings').status_code,200)

    def test_revocation_rejects_old_complete_cookie_set(self):
        did=self.login(self.a);self.trust(self.a,did);self.login(self.b)
        stolen={key:self.a.get_cookie(key).value for key in (security.SESSION_COOKIE,security.DEVICE_COOKIE,'session')}
        self.assertEqual(self.change(self.b,'/api/settings/devices/'+did+'/revoke').status_code,200)
        replay=self.app.test_client()
        for key,value in stolen.items():replay.set_cookie(key,value)
        self.assertEqual(replay.get('/api/settings').status_code,401)
        self.assertEqual(self.b.get('/api/settings').status_code,200)
        self.assertNotEqual(self.login(replay),did)

    def test_untrust_forces_standard_login(self):
        did=self.login(self.a);self.trust(self.a,did)
        r=self.change(self.a,'/api/settings/devices/'+did+'/untrust')
        self.assertTrue(r.json['reauthenticate']);self.assertEqual(self.a.get('/api/settings').status_code,401)
        self.assertEqual(self.login(self.a),did)
        self.assertFalse(self.a.get('/api/auth/status').json['trusted'])

    def test_logout_all_others_removes_trust(self):
        self.login(self.a);did=self.login(self.b);self.trust(self.b,did)
        self.assertEqual(self.change(self.a,'/api/settings/logout-others').status_code,200)
        self.assertEqual(self.b.get('/api/settings').status_code,401)
        self.assertEqual(self.a.get('/api/settings').status_code,200)

    def test_password_change_needs_current_password_and_signs_other_devices_out(self):
        self.login(self.a);did=self.login(self.b);self.trust(self.b,did)
        new='a-much-better-passphrase'
        csrf=self.a.get('/api/settings').json['csrf_token']
        headers={'X-CSRF-Token':csrf}
        # CSRF, same origin and the current password are all required.
        self.assertEqual(self.a.post('/api/settings/password',json={'password':'test-password','new_password':new}).status_code,403)
        self.assertEqual(self.a.post('/api/settings/password',json={'password':'wrong','new_password':new},headers=headers).status_code,403)
        self.assertEqual(self.a.post('/api/settings/password',json={'password':'test-password','new_password':new},headers={**headers,'Origin':'http://evil.test'}).status_code,403)
        # Empty, unchanged or malformed passwords are refused.
        for bad in ('',123,None,'test-password','x'*1025):
            self.assertEqual(self.a.post('/api/settings/password',json={'password':'test-password','new_password':bad},headers=headers).status_code,400,bad)
        self.assertEqual(self.a.post('/api/settings/password',json={'password':'test-password','new_password':new},headers=headers).status_code,200)
        self.assertEqual(self.a.get('/api/settings').status_code,200)       # this device stays signed in
        self.assertEqual(self.b.get('/api/settings').status_code,401)       # others, even trusted, must sign in again
        # The old password no longer works; the new one does. Nothing sensitive is stored in the audit log.
        fresh=self.app.test_client();fresh.get('/login')
        with fresh.session_transaction() as s:token=s['login_csrf']
        self.assertEqual(fresh.post('/login',data={'password':'test-password','csrf_token':token}).status_code,401)
        with fresh.session_transaction() as s:token=s['login_csrf']
        self.assertEqual(fresh.post('/login',data={'password':new,'csrf_token':token}).status_code,302)
        actions=[e['action'] for e in self.a.get('/api/settings/devices').json['audit']]
        self.assertIn('password_changed',actions)
        self.assertNotIn(new,str(self.a.get('/api/settings/devices').json))

    def test_password_changes_accept_nonempty_lengths_and_preserve_exact_value(self):
        self.login(self.a)
        current='test-password'
        for new in ('a', 'ninechars', 'tenletters', '🔐', ' spaced ', 'x'*1024):
            with self.subTest(length=len(new)):
                csrf=self.a.get('/api/settings').json['csrf_token']
                response=self.a.post('/api/settings/password',
                    json={'password':current,'new_password':new},headers={'X-CSRF-Token':csrf})
                self.assertEqual(response.status_code,200)
                # A fresh app verifies that the exact password persists across restarts.
                fresh=self.make_app().test_client()
                token=self.form_token(fresh.get('/login'))
                self.assertEqual(fresh.post('/login',data={'password':new,'csrf_token':token}).status_code,302)
                # The short password also authorizes subsequent confirmed changes.
                current=new

    def test_sibling_apps_on_the_same_domain_are_refused_like_other_sites(self):
        # Every app ATS deploys is a sibling subdomain: the browser calls its requests 'same-site', and Lax cookies reach the Monitor.
        self.login(self.a)
        csrf=self.a.get('/api/settings').json['csrf_token']
        for site in ('cross-site','same-site'):
            self.assertEqual(self.a.post('/api/session-keepalive',headers={'Sec-Fetch-Site':site}).status_code,403,site)
            r=self.a.post('/api/settings/logout-others',json={'password':'test-password'},headers={'X-CSRF-Token':csrf,'Sec-Fetch-Site':site})
            self.assertEqual(r.status_code,403,site)
            self.assertEqual(self.a.get('/logout',headers={'Sec-Fetch-Site':site}).status_code,403,site)
        # The Monitor's own pages (same-origin) and the user's own navigation (none) still work.
        self.assertEqual(self.a.post('/api/session-keepalive',headers={'Sec-Fetch-Site':'same-origin'}).status_code,200)
        self.assertEqual(self.a.post('/api/session-keepalive',headers={'Sec-Fetch-Site':'none'}).status_code,200)
        self.assertEqual(self.a.get('/logout',headers={'Sec-Fetch-Site':'same-origin'}).status_code,302)

    def test_logout_cannot_silently_reauthenticate(self):
        did=self.login(self.a);self.trust(self.a,did)
        self.a.delete_cookie(security.SESSION_COOKIE)
        self.assertEqual(self.a.get('/logout').status_code,302)
        self.assertEqual(self.a.get('/api/settings').status_code,401)

    def test_device_and_session_survive_restart(self):
        did=self.login(self.a);self.trust(self.a,did)
        cookies={key:self.a.get_cookie(key).value for key in (security.SESSION_COOKIE,security.DEVICE_COOKIE,'session')}
        app=self.make_app();client=app.test_client()
        for key,value in cookies.items():client.set_cookie(key,value)
        self.assertEqual(client.get('/api/settings').json['current_device_id'],did)
        self.assertTrue(client.get('/api/auth/status').json['trusted'])

    def test_hashes_permissions_no_secrets_in_api_or_audit(self):
        self.login(self.a)
        raw=self.a.get_cookie(security.DEVICE_COOKIE).value
        token=self.a.get_cookie(security.SESSION_COOKIE).value
        self.assertEqual(os.stat(self.path).st_mode & 0o777,0o600)
        with self.app.app_context(),security.database() as db:
            dump='\n'.join(db.iterdump())
        for secret in (raw,token,'test-password'):
            self.assertNotIn(secret,dump)
            self.assertNotIn(secret,self.a.get('/api/settings/devices').text)
        self.assertEqual(self.a.get('/api/settings').headers['Cache-Control'],'no-store')

    def test_malformed_unknown_and_rate_limit(self):
        did=self.login(self.a);csrf=self.a.get('/api/settings').json['csrf_token']
        path='/api/settings/devices/'+did+'/trust'
        self.assertEqual(self.a.post(path,json=[],headers={'X-CSRF-Token':csrf}).status_code,400)
        self.assertEqual(self.change(self.a,'/api/settings/devices/missing/trust').status_code,404)
        for _ in range(10):self.assertEqual(self.change(self.a,path,{'password':'bad'}).status_code,403)
        self.assertEqual(self.trust(self.a,did).status_code,403)

    def test_login_rotates_and_invalidates_previous_session(self):
        self.login(self.a);old=self.a.get_cookie(security.SESSION_COOKIE).value
        self.a.delete_cookie(security.SESSION_COOKIE)
        self.a.delete_cookie('session')
        self.login(self.a)
        with self.app.app_context():self.assertIsNone(security.valid_session(old))

    def test_socket_registry_rejects_expiry_and_revocation(self):
        did=self.login(self.a)
        with self.a.session_transaction() as s:auth=s['auth_id']
        with self.app.app_context():self.assertTrue(security.socket_authorized(auth))
        self.login(self.b);self.change(self.b,'/api/settings/devices/'+did+'/logout')
        with self.app.app_context():self.assertFalse(security.socket_authorized(auth))

    def test_session_alone_or_device_alone_cannot_authenticate_standard(self):
        self.login(self.a)
        for name in (security.SESSION_COOKIE,security.DEVICE_COOKIE):
            replay=self.app.test_client();replay.set_cookie(name,self.a.get_cookie(name).value)
            self.assertEqual(replay.get('/api/settings').status_code,401)

    def test_profile_update_requires_authorization(self):
        self.login(self.a);csrf=self.a.get('/api/settings').json['csrf_token']
        self.assertEqual(self.a.patch('/api/settings',json={'display_name':'Admin','password':'test-password'},headers={'X-CSRF-Token':csrf}).status_code,200)
        self.assertEqual(self.a.get('/api/settings').json['profile']['display_name'],'Admin')
        self.assertEqual(self.a.patch('/api/settings',json={'display_name':'','password':'test-password'},headers={'X-CSRF-Token':csrf}).status_code,400)

    def test_concurrent_device_trust_is_isolated(self):
        from concurrent.futures import ThreadPoolExecutor
        first=self.login(self.a);second=self.login(self.b)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda pair:self.trust(*pair),[(self.a,first),(self.b,second)]))
        self.assertEqual([result.status_code for result in results],[200,200])
        self.assertTrue(self.a.get('/api/auth/status').json['trusted'])
        self.assertTrue(self.b.get('/api/auth/status').json['trusted'])
        self.change(self.a,'/api/settings/devices/'+second+'/untrust')
        self.assertTrue(self.a.get('/api/auth/status').json['trusted'])
        self.assertEqual(self.b.get('/api/settings').status_code,401)

    def test_production_cookie_flags(self):
        with patch.dict(os.environ,{'ATS_COOKIE_SECURE':'true'}):app=self.make_app()
        c=app.test_client();c.get('/login',base_url='https://localhost')
        with c.session_transaction() as s:csrf=s['login_csrf']
        response=c.post('/login',base_url='https://localhost',data={'password':'test-password','csrf_token':csrf})
        cookies=response.headers.getlist('Set-Cookie')
        self.assertEqual(len(cookies),3)
        for cookie in cookies:
            for flag in ('Secure','HttpOnly','SameSite=Lax','Path=/'):self.assertIn(flag,cookie)

if __name__=='__main__':unittest.main()
