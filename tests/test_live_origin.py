"""The live connections (terminal, a shell in a container) behind the tunnel: the browser is on https, the request arrives as plain http."""
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('ATS_ACCESS_PASSWORD', 'test-monitor-password')
os.environ.setdefault('ATS_SECURITY_DB', os.path.join(tempfile.mkdtemp(), 'security.sqlite3'))
import app as monitor


class LiveOriginTests(unittest.TestCase):
    def ask(self, origin, secure=True, path='/socket.io/', **headers):
        """The status of a first request and of a message, each as the browser sends it."""
        with patch.dict(monitor.app.config, SESSION_COOKIE_SECURE=secure):
            client = monitor.app.test_client(use_cookies=False)
            kinds = dict({'Host': 'monitor.example.com', 'CF-Connecting-IP': '203.0.113.9'}, **({'Origin': origin} if origin else {}), **headers)
            answer = client.get(path + '?EIO=4&transport=polling', headers=kinds)
            return answer.status_code, 'not an accepted origin' in answer.get_data(as_text=True).lower()

    def test_the_public_https_address_may_open_one(self):
        self.assertEqual(self.ask('https://monitor.example.com'), (200, False))
        self.assertEqual(self.ask(None), (200, False))                             # a first request of the same page has no Origin

    def test_no_other_page_may(self):
        for origin in ('https://evil.example.net', 'https://site.example.com', 'http://monitor.example.com', 'https://monitor.example.com:8443', 'null'):
            self.assertEqual(self.ask(origin), (400, True), origin)

    def test_a_header_of_the_request_changes_nothing(self):
        forged = {'X-Forwarded-Host': 'evil.example.net', 'X-Forwarded-Proto': 'https'}
        self.assertEqual(self.ask('https://evil.example.net', **forged), (400, True))

    def test_a_monitor_without_https_keeps_its_own_address(self):
        self.assertEqual(self.ask('http://monitor.example.com', secure=False), (200, False))
        self.assertEqual(self.ask('https://monitor.example.com', secure=False), (400, True))


if __name__ == '__main__':
    unittest.main()
