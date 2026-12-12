"""A garbled anti-CSRF token is refused with 403, never a 500 (hmac.compare_digest raises TypeError on non-ASCII str)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import security

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://localhost'


class SameSecretTests(unittest.TestCase):
    def test_compares_like_compare_digest_and_never_raises(self):
        self.assertTrue(security.same_secret('abc', 'abc'))
        self.assertFalse(security.same_secret('abd', 'abc'))
        self.assertFalse(security.same_secret('é', 'abc'))
        self.assertFalse(security.same_secret('\udcff', 'abc'))          # a lone surrogate
        self.assertFalse(security.same_secret(None, 'abc'))
        self.assertFalse(security.same_secret(['abc'], 'abc'))


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {'ATS_ACCESS_PASSWORD': 'private-test-password'})
        env.start()
        self.addCleanup(env.stop)
        self.app = Flask(__name__, template_folder=str(ROOT / 'templates'), static_folder=str(ROOT / 'static'))
        self.app.config.update(ATS_SECURITY_DB=self.tmp.name + '/security.sqlite3', PROPAGATE_EXCEPTIONS=False)
        security.init_app(self.app, None)
        self.client = self.app.test_client()

    def test_login_with_a_non_ascii_token_is_refused_not_a_server_error(self):
        self.client.get('/login', base_url=BASE)
        with self.client.session_transaction(base_url=BASE) as s:
            s['login_csrf'] = 'expected-token'
        r = self.client.post('/login', base_url=BASE, headers={'Origin': BASE},
                             data={'csrf_token': 'é', 'password': 'private-test-password'})
        self.assertEqual(r.status_code, 403)

    def test_a_change_with_a_non_ascii_header_token_is_refused_not_a_server_error(self):
        self.client.get('/login', base_url=BASE)
        with self.client.session_transaction(base_url=BASE) as s:
            token = s['login_csrf']
        r = self.client.post('/login', base_url=BASE, headers={'Origin': BASE},
                             data={'csrf_token': token, 'password': 'private-test-password'})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        r = self.client.patch('/api/settings', base_url=BASE, json={'password': 'private-test-password'},
                              headers={'Origin': BASE, 'X-CSRF-Token': 'é'.encode('utf-8').decode('latin-1')})
        self.assertEqual(r.status_code, 403)


if __name__ == '__main__':
    unittest.main()
