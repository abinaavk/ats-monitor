"""The real Monitor under gunicorn, started the way ATS started Python apps before (two sync workers) and the way it starts an
app that ships gunicorn.conf.py now. The first must say why the terminal cannot run; the second must be ready.
Run with requirements.txt installed: python tests/terminal_runtime_integration.py. Exit status 0 = pass."""
import os, re, socket, subprocess, sys, tempfile, time
from pathlib import Path
import requests

repo = Path(__file__).resolve().parents[1]
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def start(argv_tail):
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]; sock.close()
    home = tempfile.mkdtemp(prefix='term-runtime-')
    env = dict(os.environ, ATS_ACCESS_PASSWORD='password', ATS_HOME=home, ATS_COOKIE_SECURE='false', ATS_SECURITY_DB=home + '/s.sqlite3',
               ATS_CLUSTER_DB=home + '/c.sqlite3')
    argv = [sys.executable, '-m', 'gunicorn', '--bind', f'127.0.0.1:{port}'] + argv_tail + ['app:app']
    proc = subprocess.Popen(argv, cwd=str(repo), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(150):
        try: socket.create_connection(('127.0.0.1', port), .2).close(); break
        except OSError: time.sleep(.1)
    return proc, f'http://127.0.0.1:{port}'


def status(url):
    s = requests.Session()
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', s.get(url + '/login').text)[1]
    s.post(url + '/login', data={'password': 'password', 'csrf_token': csrf})
    return s.get(url + '/api/terminal/status').json()


for label, tail, expect_ok, words in (
        ('ATS before (2 sync workers)', ['--workers', '2', '--worker-class', 'sync'], False, 'sync workers'),
        ('ATS now (the app\'s gunicorn.conf.py)', ['--config', str(repo / 'gunicorn.conf.py')], True, '')):
    proc, url = start(tail)
    try:
        r = status(url)
        check(r.get('ok') is expect_ok and words in (r.get('reason') or ''), f'{label}: ready={r.get("ok")} {r.get("reason", "")[:80]!r}')
    finally:
        proc.terminate(); proc.wait(10)
print(f'\n{results.count(False)} CHECK(S) FAILED' if not all(results) else f'\nALL {len(results)} CHECKS PASSED')
sys.exit(0 if all(results) else 1)
