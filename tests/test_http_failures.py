"""A remote end that answers with something cut short or not HTTP at all is a clear error, never a 500."""
import http.client
import os
import socket
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault('ATS_MODULE_DIR', str(__import__('pathlib').Path(__file__).resolve().parents[2] / 'ats'))

import fleet_api
import github_api


def not_http_server(test):
    server = socket.socket()
    server.bind(('127.0.0.1', 0))
    server.listen(4)
    test.addCleanup(server.close)

    def serve():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            with client:
                client.recv(65536)
                client.sendall(b'not http at all\r\n\r\n')
    threading.Thread(target=serve, daemon=True).start()
    return f'http://127.0.0.1:{server.getsockname()[1]}/'


class GithubClientTests(unittest.TestCase):
    def test_a_reply_cut_short_or_not_http_is_cannot_reach_github(self):
        for failure in (http.client.IncompleteRead(b'[{"full'), http.client.BadStatusLine('garbage')):
            with patch.object(github_api._opener, 'open', side_effect=failure), self.assertRaises(github_api.GithubError) as caught:
                github_api._http('GET', 'https://api.github.com/user', token='gho_secret')
            self.assertEqual(caught.exception.code, 'unreachable')
            self.assertNotIn('gho_secret', str(caught.exception))


class TestDeliveryTests(unittest.TestCase):
    def test_a_webhook_host_that_does_not_answer_http_is_explained(self):
        url = not_http_server(self)
        with self.assertRaises(ValueError) as caught:
            fleet_api.deliver(url, {'Content-Type': 'application/json'}, b'{}', timeout=5)
        self.assertIn('did not answer with HTTP', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
