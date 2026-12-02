"""An in-memory GitHub (device flow + the few REST endpoints the Monitor uses) on 127.0.0.1 for tests. Real GitHub is never contacted.

The test scripts the outcome of each access-token poll, controls the repository list, can revoke the token, and reads back the request
log to prove what was (and was not) sent and with which Authorization header.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

CLIENT_ID = 'Iv1.testclientid0001'
TOKEN = 'gho_' + 'A' * 36


class FakeGitHub:
    def __init__(self):
        self.client_id = CLIENT_ID
        self.token = TOKEN
        self.login = 'octo-user'
        self.device_error = None             # e.g. 'device_flow_disabled'
        self.verification_uri = 'https://github.com/login/device'
        self.interval = 5
        self.expires_in = 900
        self.poll_script = []                # items: 'pending' | 'slow_down' | 'expired' | 'denied' | 'token' | ('error', code)
        self.repos = []                      # full API-shaped repo dicts
        self.branches = {}                   # 'owner/name' -> [branch names]
        self.page_size = 100
        self.revoked = False
        self.api_redirect = None             # path prefix that answers 301
        self.requests = []                   # (method, path, authorization, form)
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body, headers=None):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                length = int(self.headers.get('Content-Length') or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()} if length else {}
                with outer._lock:
                    outer.requests.append((method, self.path, self.headers.get('Authorization'), form))
                    status, body, headers = outer.dispatch(method, self.path, form, self.headers.get('Authorization'))
                self._send(status, body, headers)

            do_GET = lambda self: self._handle('GET')
            do_POST = lambda self: self._handle('POST')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = 'http://127.0.0.1:%d' % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def repo(self, full_name, private=False, default_branch='main', **extra):
        item = dict(full_name=full_name, name=full_name.split('/')[1], private=private, default_branch=default_branch,
                    description='', pushed_at='2026-12-01T00:00:00Z', language='Python', fork=False, archived=False, disabled=False)
        item.update(extra)
        self.repos.append(item)
        return item

    def calls(self, prefix=None):
        return [r for r in self.requests if prefix is None or urlsplit(r[1]).path.startswith(prefix)]

    # ── protocol ────────────────────────────────────────────────────────────
    def dispatch(self, method, target, form, authorization):
        parts = urlsplit(target)
        path = parts.path
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if path == '/login/device/code' and method == 'POST':
            if form.get('client_id') != self.client_id:
                return 200, {'error': 'incorrect_client_credentials', 'error_description': 'The client_id is incorrect'}, None
            if self.device_error:
                return 200, {'error': self.device_error}, None
            return 200, {'device_code': 'DEVICE-' + 'd' * 30, 'user_code': 'WXYZ-1234', 'verification_uri': self.verification_uri,
                         'expires_in': self.expires_in, 'interval': self.interval}, None
        if path == '/login/oauth/access_token' and method == 'POST':
            if form.get('client_id') != self.client_id or not str(form.get('device_code', '')).startswith('DEVICE-'):
                return 200, {'error': 'incorrect_device_code'}, None
            step = self.poll_script.pop(0) if self.poll_script else 'pending'
            if step == 'token':
                return 200, {'access_token': self.token, 'token_type': 'bearer', 'scope': 'repo'}, None
            if isinstance(step, tuple):
                return 200, {'error': step[1], 'error_description': 'scripted'}, None
            if step == 'slow_down':
                return 200, {'error': 'slow_down', 'interval': self.interval + 5}, None
            return 200, {'error': {'pending': 'authorization_pending', 'expired': 'expired_token', 'denied': 'access_denied'}[step]}, None
        # everything below is the REST API and needs the token
        if authorization != 'Bearer ' + self.token or self.revoked:
            return 401, {'message': 'Bad credentials'}, None
        if self.api_redirect and path.startswith(self.api_redirect):
            return 301, {'message': 'Moved Permanently'}, {'Location': self.url + '/stolen' + path}
        if path == '/user':
            return 200, {'login': self.login}, None
        if path == '/user/repos':
            page, size = int(query.get('page', 1)), min(int(query.get('per_page', 30)), self.page_size)
            return 200, self.repos[(page - 1) * size:page * size], None
        match = re.fullmatch(r'/repos/([^/]+/[^/]+)(/branches)?', path)
        if match:
            full_name, branches = match.groups()
            repo = next((r for r in self.repos if r['full_name'] == full_name), None)
            if repo is None:
                return 404, {'message': 'Not Found'}, None
            if branches:
                return 200, [{'name': n} for n in self.branches.get(full_name, [repo['default_branch']])], None
            return 200, repo, None
        return 404, {'message': 'Not Found'}, None
