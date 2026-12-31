"""What the Monitor's container runs.

    web        the Monitor itself (the default)
    control    the background work: fleet watcher, alerts, GitHub deliveries, scheduled backups, load balancing
    check      the health check of the container it runs in
    password   set the sign-in password of a new Monitor, typed at a prompt
    import     fill /data from an older Monitor: docker/move.py on the host sends its files here
    rclone …   rclone with the Monitor's own settings file, for example: rclone config
    anything else goes to monitor_cli.py: servers, join-code, migrate …

Everything it keeps is in /data (one volume). Nothing here needs root, the Docker socket or anything of the host.
"""
import getpass
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
HEARTBEAT = os.environ.setdefault('MONITOR_HEARTBEAT', '/tmp/control-alive')
CLI = ('init', 'join-code', 'servers', 'migrate', 'backups', 'restore', 'backup-fetch')


def stop(message):
    print('ATS Monitor: ' + message, file=sys.stderr, flush=True)
    raise SystemExit(1)


def data_folder():
    folder = Path(os.environ['MONITOR_CONTROL_DB']).parent
    if not os.access(folder, os.R_OK | os.W_OK | os.X_OK):
        stop(f'{folder} is not writable for user {os.getuid()}. If you keep it in a folder of your own, run: sudo chown -R {os.getuid()}:{os.getgid()} THAT_FOLDER')
    return folder


def _one(path, query):
    """The first value of a read-only query, or None when the file or its tables are not there yet."""
    if not os.path.exists(path):
        return None
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=15)
        try:
            row = db.execute(query).fetchone()
        finally:
            db.close()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def role():
    return _one(os.environ['MONITOR_CONTROL_DB'], 'SELECT role FROM node')


def has_password(path=None):
    return bool(_one(path or os.environ['ATS_SECURITY_DB'], "SELECT 1 FROM security_meta WHERE key='password_hash'"))


def run(*argv):
    os.chdir(APP)
    os.execvp(argv[0], argv)


def cli(*arguments):
    run(sys.executable, str(APP / 'monitor_cli.py'), *arguments)


def web():
    data_folder()
    if not has_password() and not os.environ.get('ATS_ACCESS_PASSWORD'):
        stop('no sign-in password yet. Set one with: docker compose run --rm monitor password')
    kind = role()
    if kind is None:
        # Only a new volume: writing this record again would drop the webhook address kept in it.
        sys.path.insert(0, str(APP))
        import monitor_cli
        _, store = monitor_cli._store(os.environ['MONITOR_CONTROL_DB'])
        store.configure_monitor(os.environ.get('MONITOR_NAME') or 'Monitor')
    elif kind != 'monitor':
        stop('the registry in /data belongs to an ATS server, not to a Monitor. Copy servers in with docker/move.py')
    run('gunicorn', '-c', str(APP / 'gunicorn.conf.py'), 'app:app')


def control():
    data_folder()
    while role() != 'monitor':
        print('Waiting for the Monitor to prepare its registry', flush=True)
        time.sleep(3)
    cli('control')


def alive(path=None, limit=150):
    try:
        return time.time() - os.stat(path or HEARTBEAT).st_mtime < limit
    except OSError:
        return False


def check():
    """The web container answers its sign-in page; the control container's work loop has moved lately."""
    if os.environ.get('MONITOR_PART') == 'control':
        raise SystemExit(0 if alive() else 1)
    port = os.environ.get('MONITOR_BIND', '0.0.0.0:9998').rpartition(':')[2]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f'http://127.0.0.1:{port}/login', timeout=8) as answer:
            raise SystemExit(0 if answer.status == 200 else 1)
    except OSError as exc:
        stop('the sign-in page does not answer: ' + type(exc).__name__)


def password():
    data_folder()
    if has_password():
        stop('this Monitor already has a password. Change it in Settings, Security')
    first = getpass.getpass('New password for this Monitor: ')
    if len(first) < 10:
        stop('use at least 10 characters')
    if getpass.getpass('Again: ') != first:
        stop('the two did not match; nothing was saved')
    os.environ['ATS_ACCESS_PASSWORD'] = first
    sys.path.insert(0, str(APP))
    import flask
    import security
    security.init_app(flask.Flask('password', root_path=str(APP)), None)
    print('Password saved. Start the Monitor with: docker compose up -d')


PARTS = ('security.sqlite3', 'cluster.sqlite3', 'control.sqlite3', 'rclone.conf')
MOVED = '.moved.json'                          # written once this Monitor has taken over: from then on /data is the one that counts


def bring_in(stream=None):
    """Read an archive of an older Monitor's files from standard input and make /data from them: its sign-ins, tokens and settings
    as they are, and its servers. A primary Local's registry (cluster.sqlite3) is migrated; one that already belonged to a Monitor
    (control.sqlite3) is taken as it is. Everything is prepared beside the old content and put in place at the end."""
    folder = data_folder()
    if (folder / MOVED).exists():
        stop('this Monitor has already taken over; its own data was kept')
    places = [os.environ[name] for name in ('ATS_SECURITY_DB', 'MONITOR_CONTROL_DB', 'MONITOR_RCLONE_CONFIG')]      # monitor_cli changes one below
    os.umask(0o077)
    room = Path(tempfile.mkdtemp(prefix='.import-', dir=folder))
    try:
        with tarfile.open(fileobj=stream or sys.stdin.buffer, mode='r|') as archive:
            for member in archive:
                if member.name not in PARTS or not member.isfile():
                    stop('the archive holds something that does not belong there')
                with archive.extractfile(member) as source, open(room / member.name, 'xb') as target:
                    shutil.copyfileobj(source, target)
        sign_ins, old, own = (room / name for name in PARTS[:3])
        if not has_password(sign_ins):
            stop('the sign-in data of the old Monitor holds no password')
        result = {'servers': 0, 'routes': 0, 'settings': 0, 'local': None}
        sys.path.insert(0, str(APP))
        import monitor_cli
        _, store = monitor_cli._store(str(own))
        if store.node() is None:
            store.configure_monitor(os.environ.get('MONITOR_NAME') or 'Monitor')
            if old.exists():
                result = monitor_cli.migrate(store, old)
        elif store.node()['role'] != 'monitor':
            stop('control.sqlite3 is not the registry of a Monitor')
        old.unlink(missing_ok=True)
        for path in (sign_ins, own):
            db = sqlite3.connect(path)
            try:
                if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    stop(path.name + ' is damaged')
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                db.execute('PRAGMA journal_mode=DELETE')
            finally:
                db.close()
        for name, place in zip((sign_ins, own, room / 'rclone.conf'), places):
            if name.exists():
                for leftover in ('-wal', '-shm', '-journal'):
                    Path(place + leftover).unlink(missing_ok=True)
                os.replace(name, place)
        print(json.dumps(result))
    finally:
        shutil.rmtree(room, ignore_errors=True)


def moved():
    """Remember that this Monitor has taken over, so that nothing copies an older one over it again."""
    (data_folder() / MOVED).write_text(json.dumps({'at': int(time.time())}))


def main(argv):
    action, rest = (argv[0], argv[1:]) if argv else ('web', [])
    simple = {'web': web, 'control': control, 'check': check, 'password': password, 'import': bring_in, 'moved': moved}
    if action in simple and not rest:
        simple[action]()
    elif action == 'rclone':
        data_folder()
        run('rclone', '--config', os.environ['MONITOR_RCLONE_CONFIG'], *rest)
    elif action in CLI:
        data_folder()
        cli(action, *rest)
    else:
        stop('unknown command. Use web, control, check, password, rclone, ' + ', '.join(CLI))


if __name__ == '__main__':
    main(sys.argv[1:])
