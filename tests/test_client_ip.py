"""Failed sign-ins are counted per real visitor, not per tunnel connection (every tunnelled request comes from 127.0.0.1)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import security

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://monitor.example'


class ClientIpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {'ATS_ACCESS_PASSWORD': 'right-password'})
        env.start()
        self.addCleanup(env.stop)
        self.app = Flask(__name__, template_folder=str(ROOT / 'templates'), static_folder=str(ROOT / 'static'))
        self.app.config['ATS_SECURITY_DB'] = self.tmp.name + '/security.sqlite3'
        security.init_app(self.app, None)

    def sign_in(self, password, visitor=None, remote='127.0.0.1'):
        client = self.app.test_client()
        environ = {'REMOTE_ADDR': remote}
        client.get('/login', base_url=BASE, environ_base=environ)
        with client.session_transaction(base_url=BASE) as s:
            token = s['login_csrf']
        headers = {'Origin': BASE}
        if visitor:
            headers['CF-Connecting-IP'] = visitor
        return client.post('/login', base_url=BASE, data={'csrf_token': token, 'password': password}, headers=headers,
                           environ_base=environ).status_code

    def test_ten_wrong_passwords_from_one_visitor_do_not_lock_out_another(self):
        self.assertEqual([self.sign_in('wrong', '203.0.113.9') for _ in range(10)], [401] * 10)
        self.assertEqual(self.sign_in('right-password', '203.0.113.9'), 401)            # that visitor is limited
        self.assertEqual(self.sign_in('right-password', '198.51.100.7'), 302)           # everyone else still signs in

    def test_the_header_is_trusted_only_on_a_loopback_connection(self):
        with self.app.test_request_context('/', headers={'CF-Connecting-IP': '198.51.100.7'}, environ_base={'REMOTE_ADDR': '192.0.2.50'}):
            self.assertEqual(security.client_ip(), '192.0.2.50')                         # a direct client cannot pick its address
        with self.app.test_request_context('/', headers={'CF-Connecting-IP': '198.51.100.7'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}):
            self.assertEqual(security.client_ip(), '198.51.100.7')
        with self.app.test_request_context('/', headers={'CF-Connecting-IP': '2001:db8::1'}, environ_base={'REMOTE_ADDR': '::1'}):
            self.assertEqual(security.client_ip(), '2001:db8::1')

    def test_a_missing_or_garbled_header_falls_back_to_the_connection(self):
        for value in (None, '', 'not-an-ip', '1.2.3.4, 5.6.7.8', '<script>'):
            headers = {'CF-Connecting-IP': value} if value is not None else {}
            with self.app.test_request_context('/', headers=headers, environ_base={'REMOTE_ADDR': '127.0.0.1'}):
                self.assertEqual(security.client_ip(), '127.0.0.1', value)

    def test_devices_and_the_audit_record_the_visitors_address(self):
        self.sign_in('wrong', '203.0.113.9')
        import sqlite3
        with sqlite3.connect(self.app.config['ATS_SECURITY_DB']) as db:
            ips = [r[0] for r in db.execute("SELECT ip FROM security_audit WHERE action='authentication_failed'")]
        self.assertEqual(ips, ['203.0.113.9'])


if __name__ == '__main__':
    unittest.main()
