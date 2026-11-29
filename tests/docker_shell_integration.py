"""The container shell (`docker exec -it`) exactly as the real Monitor serves it: gunicorn + gevent + Socket.IO + a PTY.

Uses a stand-in `docker` script (it runs the requested shell locally), so no Docker is needed and nothing on the host is touched.
Needs psutil, requests, python-socketio[client] and websocket-client, plus an ATS checkout (ATS_MODULE_DIR, default ../ats).
Exit status: 0 all checks passed, 1 a check failed, 77 skipped because a dependency is missing.

    ATS_MODULE_DIR=../ats PYTHONPATH=. python3 tests/docker_shell_integration.py
"""
import os, re, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
try:
    import psutil, requests, socketio
except ImportError as missing:
    print(f'SKIPPED: {missing.name} is not installed'); sys.exit(77)
repo = str(Path(__file__).resolve().parents[1])
ats = os.environ.get('ATS_MODULE_DIR') or str(Path(repo).parent / 'ats')
if not (Path(ats) / 'ats_cluster.py').is_file():
    print(f'SKIPPED: no ATS checkout at {ats}; set ATS_MODULE_DIR'); sys.exit(77)
sys.path.insert(0, ats); import ats_cluster
tmp = tempfile.mkdtemp(prefix='ats-docker-shell-'); db = tmp + '/c.db'
store = ats_cluster.Store(db); lid = store.configure('local', 'Primary', webhook='hooks.example.com')['id']
fake = Path(tmp) / 'docker'
# `docker exec -it <container> sh -c <script>`  ->  run `sh -c <script>` right here
fake.write_text('#!/bin/sh\n[ "$1" = exec ] || exit 2\nshift 3\nexec "$@"\n'); fake.chmod(0o755)

def start(docker_bin):
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    log = open(tmp + f'/monitor-{port}.log', 'w')
    proc = subprocess.Popen([sys.executable, '-m', 'gunicorn', '--config', 'gunicorn.conf.py', '--graceful-timeout', '2', 'app:app'], cwd=repo, stdout=log, stderr=log,
        env=dict(os.environ, ATS_CLUSTER_DB=db, ATS_MODULE_DIR=ats, ATS_HOME=tmp + '/home', MONITOR_BIND=f'127.0.0.1:{port}', ATS_COOKIE_SECURE='false',
                 ATS_SECURITY_DB=tmp + f'/sec-{port}.db', ATS_ACCESS_PASSWORD='pw', GUNICORN_WORKER='gevent', DOCKER_BIN=docker_bin))
    url = f'http://127.0.0.1:{port}'
    for _ in range(200):
        try: requests.get(url + '/login', timeout=1); break
        except requests.RequestException: time.sleep(0.1)
    return proc, url

failures = []
def check(ok, msg):
    print(('PASS ' if ok else 'FAIL ') + msg, flush=True)
    if not ok: failures.append(msg)
def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return False
def monitor_processes(proc):
    """Everything below the gunicorn master that is itself a Monitor/gunicorn process (a stray fork of the server would show here)."""
    try: return [p for p in psutil.Process(proc.pid).children(recursive=True) if 'gunicorn' in ' '.join(p.cmdline())]
    except psutil.Error: return []
def descendants(proc, name):
    try: return [p for p in psutil.Process(proc.pid).children(recursive=True) if p.name() == name]
    except psutil.Error: return []
def session(url):
    http = requests.Session(); form = http.get(url + '/login').text
    http.post(url + '/login', data={'password': 'pw', 'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', form)[1]}); return http
def connect(url, query, transport='websocket'):
    out, exits = [], []
    c = socketio.Client(http_session=session(url))
    c.on('shell_output', lambda d: out.append(d), namespace='/docker-shell'); c.on('shell_exit', lambda d: exits.append(d), namespace='/docker-shell')
    c.connect(f'{url}/?{query}', namespaces=['/docker-shell'], transports=[transport]); return c, out, exits

procs = []
try:
    # 1. docker is not installed: a clear message, and NO stray copy of the Monitor left running
    proc, url = start('/nonexistent/docker'); procs.append(proc)
    baseline = len(monitor_processes(proc))
    try:
        c, out, exits = connect(url, f'server={lid}&container=abc123')
        wait(lambda: exits or any('docker' in x.lower() for x in out), 8)
        shown = ''.join(out)
        c.disconnect()
        check(bool(exits) or 'docker' in shown.lower(), f'a missing docker CLI is explained instead of hanging: {shown.strip()[:90]!r}')
    except socketio.exceptions.ConnectionError:
        check(True, 'a missing docker CLI refuses the connection')
    time.sleep(1.5)
    extra = monitor_processes(proc)
    check(len(extra) == baseline, f'no stray copy of the Monitor is left running after the failed exec ({len(extra)} Monitor processes, expected {baseline})')
    check(proc.poll() is None, 'the Monitor itself is still up')
    proc.terminate(); proc.wait(10); procs.remove(proc)

    # 2. a working shell through the stand-in docker
    proc, url = start(str(fake)); procs.append(proc)
    for transport in ('polling', 'websocket'):
        c, out, exits = connect(url, f'server={lid}&container=abc123', transport); text = lambda: ''.join(out)
        c.emit('shell_resize', {'rows': 29, 'cols': 91}, namespace='/docker-shell')
        c.emit('shell_input', {'input': 'echo box-$((6*7)); stty size\r'}, namespace='/docker-shell')
        check(wait(lambda: 'box-42' in text() and '29 91' in text()), f'{transport}: commands run and resize is honoured ({text()[-80:]!r})')
        c.emit('shell_input', {'input': 'exit\r'}, namespace='/docker-shell')
        check(wait(lambda: 'Session ended' in text() or exits), f'{transport}: exit ends the session'); c.disconnect()
    check(wait(lambda: not descendants(proc, 'bash') and not descendants(proc, 'sh')), 'finished sessions leave no shell behind')

    # 3. closing the tab ends the shell AND its background jobs
    def jobs(): return [p for p in psutil.process_iter(['cmdline']) if (p.info['cmdline'] or [])[:2] == ['sleep', '308']]
    c, out, exits = connect(url, f'server={lid}&container=abc123')
    c.emit('shell_input', {'input': 'sleep 308 &\recho jobs-up\r'}, namespace='/docker-shell')
    check(wait(lambda: 'jobs-up' in ''.join(out) and len(jobs()) == 1), 'a background job is running in the container shell')
    c.disconnect()
    check(wait(lambda: not jobs() and not descendants(proc, 'bash'), 15), f'closing the tab ends the shell and its background jobs ({len(jobs())} left)')
    for p in jobs(): p.kill()

    # 3b. a program that is not reading its input + a big paste must not freeze the Monitor (blocking writes used to stall it for everyone)
    def flooders(): return [p for p in psutil.process_iter(['cmdline']) if (p.info['cmdline'] or [])[:2] == ['sleep', '310']]
    def alive():
        try: return requests.get(url + '/login', timeout=4).status_code == 200
        except requests.RequestException: return False
    c, out, exits = connect(url, f'server={lid}&container=abc123')
    c.emit('shell_input', {'input': 'stty raw -echo; sleep 310\r'}, namespace='/docker-shell')
    wait(lambda: len(flooders()) == 1)
    for _ in range(6): c.emit('shell_input', {'input': 'x' * 200000}, namespace='/docker-shell')
    time.sleep(2.5)
    check(alive(), 'the Monitor still answers other requests while a container shell is flooded with input it is not reading')
    check(wait(lambda: 'input dropped' in ''.join(out), 10), 'the user is told that input was dropped')
    c.disconnect()
    check(wait(lambda: not flooders(), 15), 'closing that container shell still ends its program')
    for p in flooders(): p.kill()

    # 4. input is bounded and a hostile reference never reaches docker
    for bad in ('container=--privileged', 'container=a;rm -rf /', 'container=', 'container=' + 'x' * 400):
        try:
            c, out, exits = connect(url, f'server={lid}&{bad}'); time.sleep(0.5); refused = not c.connected; c.disconnect()
        except socketio.exceptions.ConnectionError:
            refused = True
        check(refused, f'a bad container reference is refused ({bad[:28]!r})')
    c, out, exits = connect(url, f'server={lid}&container=abc123')
    c.emit('shell_input', {'input': 'x' * 3_000_000}, namespace='/docker-shell'); c.emit('shell_input', 'not a dict', namespace='/docker-shell'); c.emit('shell_input', None, namespace='/docker-shell')
    c.emit('shell_resize', {'rows': 'a', 'cols': None}, namespace='/docker-shell'); c.emit('shell_resize', {'rows': 10**12, 'cols': -5}, namespace='/docker-shell')
    time.sleep(1)
    check(proc.poll() is None, 'oversized, malformed and hostile socket messages do not take the Monitor down')
    c.disconnect()
    try:
        socketio.Client().connect(f'{url}/?server={lid}&container=abc123', namespaces=['/docker-shell']); check(False, 'anonymous connection must be rejected')
    except socketio.exceptions.ConnectionError: check(True, 'anonymous connection is rejected')
finally:
    for p in procs:
        p.terminate()
        try: p.wait(10)
        except subprocess.TimeoutExpired: p.kill()
    shutil.rmtree(tmp, ignore_errors=True)
print('\nALL DOCKER SHELL CHECKS PASSED' if not failures else f'\n{len(failures)} FAILED')
sys.exit(1 if failures else 0)
