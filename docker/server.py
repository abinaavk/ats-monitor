#!/usr/bin/env python3
"""Look at, back up, update, join and restore a server that runs ATS, one short command at a time.

Run it on that server, from a checkout of ats-monitor that no service runs from (such as /opt/ats-monitor-docker):

    sudo python3 docker/server.py look                      what runs here; changes nothing
    sudo python3 docker/server.py backup                    one folder with everything needed to rebuild this server
    sudo python3 docker/server.py update                    the newest ATS
    sudo python3 docker/server.py join --url https://...    this server joins a Monitor that runs elsewhere
    sudo python3 docker/server.py restore settings          ATS, its settings, the tunnel and a Monitor outside Docker
    sudo python3 docker/server.py restore site NAME         one site's files
    sudo python3 docker/server.py restore monitor           the data of the Monitor in Docker
    sudo python3 docker/server.py restore machine           all of it, on a new system disk

It finds the folders and services by itself. What a restore replaces is moved to a folder in /root, never deleted. No key or password is
printed, and the backup can be read by your account alone. Standard library only. Run it over SSH: the Monitor's own terminal closes when
the Monitor stops.
"""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import contextlib
import glob
import gzip
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time

import move
from move import HERE, Stop, compose, confirm, fitted, public_url, run, say, shown

SETTINGS, DATA, DATABASES, FILES, MONITOR = 'ats-settings.tgz', 'sites-data.tgz', 'databases.tgz', 'sites-files.tgz', 'new-monitor.tgz'
WHAT = {SETTINGS: 'ATS, settings, tunnel', DATA: "The sites' data", DATABASES: 'All PostgreSQL databases', FILES: "The sites' files", MONITOR: 'The Monitor in Docker'}
REBUILT = ('venv', '.venv', 'node_modules', '__pycache__')               # made again from the site's own lists
SUMS = 'checksums.txt'
PIECE = 4 * 1024 * 1024
VOLUME = 'ats-monitor_data'
POSTGRES = 'ats-postgres'                                                # the service and the folder ATS gives its PostgreSQL
START = re.compile(r'argv\[\]=(\S*python\S*)(?:\s+-[A-Za-z]+)*\s+(\S+/app\.py)\s+--daemon')


# ── what it prints ──────────────────────────────────────────────────────────
# Plain marks: the Windows console shows a box for a tick.
def line(mark, name, value=''):
    working()
    width = (min(shutil.get_terminal_size().columns, 110) - 1 if sys.stdout.isatty() else 10 ** 6) - 40
    first, *more = textwrap.wrap(str(value), max(width, 20), break_long_words=False, break_on_hyphens=False) or ['']
    print('\n'.join([f'  {mark:<2} {name:<34} {first}'.rstrip(), *(' ' * 40 + x for x in more)]), flush=True)


def good(name, value=''):
    line('OK', name, value)


def bad(name, value=''):
    line('X', name, value)


def working(name=None, value=''):
    """What is being done now, on one line that the next one takes the place of. Nothing when nobody watches."""
    if sys.stdout.isatty():
        width = min(shutil.get_terminal_size().columns, 110) - 1
        print('\r\x1b[K' + (f'  .. {name:<34} {value}'.rstrip()[:width] if name else ''), end='', flush=True)


class Progress:
    """How far a long copy is: percent, size and about how long it still takes. At most once a second."""
    def __init__(self, name, total):
        self.name, self.total, self.began, self.shown, self.done = name, total, time.monotonic(), 0, 0

    def add(self, number):
        self.done += number
        now = time.monotonic()
        if now - self.shown < 1:
            return
        self.shown = now
        text = size(self.done)
        if self.total > self.done:
            text = f'{100 * self.done // self.total}%, {text} of {size(self.total)}'
            if now - self.began > 10:
                left = (now - self.began) * (self.total - self.done) / self.done
                text += f', about {max(1, round(left / 60))} min left' if left > 45 else ', almost done'
        working(self.name, text)


def many(number, thing):
    return f"{number} {thing}{'' if number == 1 else 's'}"


def size(number):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if number < 1024 or unit == 'GB':
            return f'{number:.0f} {unit}' if unit in ('B', 'KB') or number >= 10 else f'{number:.1f} {unit}'
        number /= 1024


# ── what is here ────────────────────────────────────────────────────────────
def user():
    """The account that typed sudo: the backup is theirs."""
    name = os.environ.get('SUDO_USER') or 'root'
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return pwd.getpwuid(0)


def find_ats():
    """The ATS of this server, running or not."""
    found = []
    for entry in run('systemctl', 'list-unit-files', '--type=service', '--no-legend', '--plain', '--no-pager').stdout.splitlines():
        unit = (entry.split() or [''])[0]
        if not move.UNIT.fullmatch(unit) or '@.' in unit:
            continue
        info = shown(unit, 'ExecStart', 'Environment', 'MainPID', 'ActiveState')
        start = START.search(info['ExecStart'])
        if start:
            env = move.environment(info)
            found.append({'unit': unit, 'python': start[1], 'app': start[2], 'folder': str(Path(start[2]).parent), 'active': info['ActiveState'] == 'active',
                          'env': {k: v for k, v in env.items() if k.startswith('ATS_')}})
    running = [f for f in found if f['active']] or found
    if len(running) != 1:
        raise Stop('ATS was not found on this server' if not running else 'More than one service runs ATS here: ' + ', '.join(f['unit'] for f in running))
    return running[0]


def storage(ats):
    path = Path(ats['env'].get('ATS_CONFIG_FILE') or move.ETC_ATS / 'config.yml')
    with contextlib.suppress(OSError):
        match = re.search(r'^default_storage:\s*["\']?([^"\'#\n]+)', path.read_text(), re.M)
        if match:
            return match[1].strip().rstrip('/')
    raise Stop(f'{path} does not say where the sites are stored')


def site_folders(ats, disk):
    """The folders that hold the sites' own folders, on every disk ATS uses."""
    roots = {disk}
    with contextlib.suppress(sqlite3.Error):
        with contextlib.closing(sqlite3.connect(f"file:{Path(ats['folder']) / 'ats.db'}?mode=ro", uri=True, timeout=20)) as db:
            roots |= {r[0].rstrip('/') for r in db.execute('SELECT DISTINCT storage_path FROM services') if r[0]}
    return sorted({p for p in (r if r.endswith('/api') else r + '/api' for r in roots) if os.path.isdir(p)})


def old_monitor():
    """The Monitor that runs as a service, or None."""
    found = [u for u in move.candidates() if Path(shown(u, 'WorkingDirectory')['WorkingDirectory'].lstrip('-!')).resolve() != HERE]
    if not found:
        return None
    unit = (recalled := move.recall().get('unit')) in found and recalled or next((u for u in found if shown(u, 'ActiveState')['ActiveState'] == 'active'), found[0])
    info = shown(unit, 'WorkingDirectory', 'ActiveState')
    return {'unit': unit, 'folder': info['WorkingDirectory'].lstrip('-!'), 'active': info['ActiveState'] == 'active'}


def in_docker():
    """{container: how it is} of the Monitor in Docker; empty when there is none, or only a copy to try (which has no background part)."""
    if not shutil.which('docker'):
        return {}
    found = {}
    for name in ('monitor', 'control'):
        ident = compose('ps', '-a', '-q', name, check=False).stdout.strip()
        if ident:
            found[name] = run('docker', 'inspect', '-f', '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}', ident.split()[0], check=False).stdout.strip()
    return found if 'control' in found else {}


def version(folder):
    done = run('git', '-c', f'safe.directory={folder}', '-C', str(folder), 'log', '-1', '--format=%h, %cs', check=False)
    return done.stdout.strip() or 'unknown version'


def edits(folder):
    """Files of the checkout that were changed here, and how many commits GitHub does not have."""
    git = ('git', '-c', f'safe.directory={folder}', '-C', str(folder))
    changed = [x[3:] for x in run(*git, 'status', '--porcelain', '--untracked-files=no', check=False).stdout.splitlines()]
    ahead = run(*git, 'rev-list', '--count', '@{upstream}..HEAD', check=False).stdout.strip()
    return changed, int(ahead) if ahead.isdigit() else 0


def role(ats):
    with contextlib.suppress(OSError, ValueError, Stop):
        done = run(ats['python'], ats['app'], 'server', 'show', check=False, timeout=60, cwd=ats['folder'], env=dict(os.environ, **ats['env']))
        match = {k: re.search(rf'"{k}": "([^"]*)"', done.stdout) for k in ('role', 'name')}
        if match['role']:
            return match['role'][1], match['name'][1] if match['name'] else socket.gethostname()
    return 'unknown', socket.gethostname()


def backups():
    """Backup folders in the home of this account, newest last."""
    home = user().pw_dir
    return sorted((p for p in glob.glob(f'{glob.escape(home)}/*-backup-20*') if os.path.isfile(f'{p}/{SETTINGS}') and os.path.isfile(f'{p}/{SUMS}')), key=os.path.getmtime)


def look(args):
    ats = find_ats()
    kind, name = role(ats)
    disk = storage(ats)
    say(f'This server is {name}\n')
    (good if ats['active'] else bad)('ATS', f"{ats['unit'].removesuffix('.service')}, {'running' if ats['active'] else 'stopped'}, {version(ats['folder'])}")
    good('ATS folder', ats['folder'])
    good('Role', {'local': 'Local', 'global': 'Global'}.get(kind, kind))
    changed, ahead = edits(ats['folder'])
    if changed or ahead:
        line('!', 'Changed here', ', '.join(changed[:5]) if changed else f'{ahead} commits that are not on GitHub')
    old, new = old_monitor(), in_docker()
    if old:
        line('OK' if old['active'] or new else 'X', 'Monitor outside Docker', f"{old['unit'].removesuffix('.service')}, {'running' if old['active'] else 'stopped'}, {version(old['folder'])}")
    if new:
        for part, state in new.items():
            (good if state == 'healthy' else bad)(f'Docker Monitor, {part}', state)
        url = move.settings().get('MONITOR_PUBLIC_URL')
        if url:
            reach = move.public_join(url)
            (good if reach == 400 else bad)('Monitor address', f"{url} {'works' if reach == 400 else 'does not answer as it should'}")
    elif not old:
        line('-', 'Monitor', 'none on this server')
    else:
        line('-', 'Docker Monitor', 'not yet')
    docker = shutil.which('docker') and not run('docker', 'compose', 'version', check=False).returncode
    (good if docker else bad)('Docker with Compose', 'ready' if docker else 'missing')
    for path in sorted({'/', disk}, key=len):
        free = shutil.disk_usage(path).free
        (good if free > 5 * 1024 ** 3 else bad)(f'Free on {path}', size(free))
    good('Sites in', ', '.join(site_folders(ats, disk)) or 'none')
    newest = backups()
    line('OK' if newest else '-', 'Newest backup', newest[-1] if newest else 'none yet')


# ── backup ──────────────────────────────────────────────────────────────────
def pack(target, paths, without=(), base='/', progress=None):
    """A .tgz of these paths, packed on all processors but one. Returns its checksum. tar says 1 for "a file changed as we read it": the
    sites are running. Every piece is a gzip file of its own; tar and gzip read them one after another as a single one."""
    names, digest = Path(f'{target}.list'), hashlib.sha256()
    names.write_bytes(b''.join(os.path.relpath(p, base).encode() + b'\0' for p in paths))
    threads = max(1, (os.cpu_count() or 2) - 1)
    try:
        with tempfile.TemporaryFile() as said, open(target, 'wb') as out, ThreadPoolExecutor(threads) as pool:
            tar = subprocess.Popen(['nice', '-n', '10', 'tar', '-cf', '-', *(f'--exclude={x}' for x in without), '-C', base, '--null', '-T', str(names)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=said)
            waiting = deque()

            def write():
                packed = waiting.popleft().result()
                digest.update(packed)
                out.write(packed)
            try:
                while piece := tar.stdout.read(PIECE):
                    waiting.append(pool.submit(gzip.compress, piece, 1, mtime=0))
                    if progress:
                        progress.add(len(piece))
                    if len(waiting) > threads * 2:                       # no more in memory than what is being packed
                        write()
                while waiting:
                    write()
            except BaseException:
                tar.kill()
                raise
            finally:
                tar.stdout.close()
                code = tar.wait()
            said.seek(0)
            problem = (said.read().decode('utf-8', 'replace').strip().splitlines() or ['no details'])[-1][:200]
            out.flush()
            os.fsync(out.fileno())
    finally:
        names.unlink()
    if code not in (0, 1):
        raise Stop(f'{target.name} could not be written: {problem}')
    return digest.hexdigest()


def checksum(path, progress=None):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for piece in iter(lambda: source.read(1 << 20), b''):
            digest.update(piece)
            if progress:
                progress.add(len(piece))
    return digest.hexdigest()


def wait_active(*units, seconds=60):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if all(shown(u, 'ActiveState')['ActiveState'] == 'active' for u in units):
            return True
        time.sleep(1)
    return False


@contextlib.contextmanager
def stopped(*units):
    """These are stopped inside, and running again afterwards whatever happens."""
    try:
        for unit in units:
            run('systemctl', 'stop', unit, timeout=180)
        yield
    finally:
        for unit in units:
            run('systemctl', 'start', unit, check=False, timeout=180)
    if not wait_active(*units):
        raise Stop('Not running again after a minute: ' + ', '.join(u for u in units if shown(u, 'ActiveState')['ActiveState'] != 'active') + '. Look at: systemctl status ' + units[0])


def api(ats, op, args=None):
    done = run(ats['python'], ats['app'], '--api', op, check=False, timeout=3600, cwd=ats['folder'], stdin=json.dumps(args or {}).encode(), env=dict(os.environ, **ats['env']))
    for text in reversed(done.stdout.splitlines()):
        with contextlib.suppress(ValueError):
            value = json.loads(text)
            if isinstance(value, dict) and 'ok' in value:
                if not value['ok']:
                    raise Stop(str(value.get('error') or op)[:200])
                return value.get('data') or {}
    raise Stop(f'ATS did not answer ({op})')


def settings_paths(ats, old):
    wanted = [str(move.ETC_ATS), '/etc/cloudflared', '/etc/systemd/system', ats['folder'], old and old['folder'], '/root/.cloudflared', '/root/.config/rclone',
              *glob.glob('/home/*/.cloudflared'), *glob.glob('/home/*/.config/rclone'), str(HERE / '.env'), str(move.STATE.parent)]
    return [p for p in wanted if p and os.path.exists(p)]


def backup(args):
    ats, old, new = find_ats(), old_monitor(), in_docker()
    disk, me = storage(ats), user()
    _, name = role(ats)
    units = [ats['unit']] + ([old['unit']] if old and old['active'] else [])
    if any(move.inside(u) for u in units):
        raise Stop("This is the Monitor's own terminal, which closes when the Monitor stops. Run this over SSH instead.")
    sites = site_folders(ats, disk)
    skip = (*REBUILT, '.git', 'logs')
    need = 0
    if sites:
        need = int((run('du', '-sbc', *(f'--exclude={x}' for x in skip), *sites, check=False, timeout=1800).stdout.split('\n')[-2:] or ['0'])[0].split()[0])
    free = shutil.disk_usage(me.pw_dir).free
    folder = Path(me.pw_dir) / f"{re.sub(r'[^A-Za-z0-9_-]', '-', name)}-backup-{time.strftime('%Y-%m-%d-%H%M')}"
    say(f"Backup of {name}\n\n  Into:        {folder}\n  Site files:  {size(need)}\n  Free there:  {size(free)}")
    if need * 1.1 + 2 * 1024 ** 3 > free and not args.without_files:
        raise Stop('That may not fit. Make room, or leave the site files out with: sudo python3 docker/server.py backup --without-files')
    confirm(f"Your sites keep running. ATS{' and the Monitor' if len(units) > 1 or new else ''} will stop for about a minute.{' The site files take the longest.' if need > 5e9 else ''}", args.yes)
    say()
    began, problems, made = time.time() - 2, [], {}
    folder.mkdir(mode=0o700)

    def part(title, work):
        """One file of the backup. What goes wrong in one does not take the others away."""
        working(title)
        try:
            good(title, work() or '')
        except (Stop, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
            bad(title, str(exc))
            problems.append(title)

    def written(name):
        return size((folder / name).stat().st_size)

    def data():
        done = run(ats['python'], ats['app'], '--backup-all', check=False, timeout=6 * 3600, cwd=ats['folder'], env=dict(os.environ, **ats['env']))
        text = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', done.stdout)
        (folder / 'sites-data.log').write_text(text)
        if 'backup complete' not in text and 'No services' not in text:
            raise Stop('ATS did not finish it; see sites-data.log in the folder')
        problems_there = [x.strip()[1:].strip() for x in text.splitlines() if x.strip().startswith('✗') and 'path missing' not in x]      # a site without data has no folder
        if problems_there:
            raise Stop('; '.join(problems_there)[:300])
        return many(text.count('✓') - text.count('backup complete'), 'site')

    def databases():
        try:
            found = api(ats, 'databases.list').get('databases') or []
        except Stop as exc:
            if 'Unsupported operation' not in str(exc):
                raise
            found = []                                                     # an ATS from before it ran any
        for database in found:
            api(ats, 'databases.backup', {'name': database['name']})
        return many(len(found), 'database') if found else 'none here'

    def site_data():
        found = [os.path.join(root, f) for root, _, files in os.walk(f'{disk}/backups') for f in files
                if f == '.backup_key' or os.path.getmtime(os.path.join(root, f)) >= began]
        copies = [p for p in found if not p.endswith('.backup_key')]
        if not copies:
            return 'no site keeps any'
        made[DATA] = pack(folder / DATA, found, progress=Progress(WHAT[DATA], sum(map(os.path.getsize, found))))
        return f"{written(DATA)}, {many(len(copies), 'file')}"

    def settings():
        with stopped(*units):
            made[SETTINGS] = pack(folder / SETTINGS, settings_paths(ats, old), REBUILT)
        return written(SETTINGS)

    def whole_postgres():
        with stopped(POSTGRES + '.service'):
            made[DATABASES] = pack(folder / DATABASES, [f'{disk}/{POSTGRES}'])
        return written(DATABASES)

    def files():
        made[FILES] = pack(folder / FILES, sites, skip, progress=Progress(WHAT[FILES], need))
        return written(FILES)

    def monitor():
        compose('stop', timeout=180)
        try:
            with open(folder / MONITOR, 'wb') as target:
                done = subprocess.run(['docker', 'run', '--rm', '--user', '0', '--entrypoint', 'tar', '-v', f'{VOLUME}:/data:ro', 'ats-monitor', '-C', '/data', '-cz', '.'],
                                      stdout=target, stderr=subprocess.PIPE, timeout=1800)
            if done.returncode:
                raise Stop(done.stderr.decode('utf-8', 'replace').strip()[-200:])
        finally:
            compose('start', check=False, timeout=180)
        problem = move.new_problem(int(move.settings().get('MONITOR_PORT') or 9998))
        if problem:
            raise Stop(f'copied, but the Monitor does not run again: {problem}')
        return written(MONITOR)

    part("ATS copies the sites' data", data)
    part('ATS copies the databases', databases)
    part(WHAT[DATA], site_data)
    part(WHAT[SETTINGS] + (', old Monitor' if old else ''), settings)
    if os.path.isdir(f'{disk}/{POSTGRES}') and shown(POSTGRES + '.service', 'ActiveState')['ActiveState'] == 'active':
        part(WHAT[DATABASES], whole_postgres)
    if sites and not args.without_files:
        part(WHAT[FILES], files)
    if new:
        part(WHAT[MONITOR], monitor)

    def checked():
        files = sorted(folder.glob('*.tgz'))
        sums, progress = [], Progress('Every file reads back', sum(p.stat().st_size for p in files))
        for path in files:
            digest = checksum(path, progress)                              # from the disk, against what was sent there
            if path.name not in made:
                run('tar', '-tzf', str(path), timeout=3600)
            elif digest != made[path.name]:
                raise Stop(f'{path.name} is not what was written. Is the disk all right?')
            sums.append(f'{digest}  {path.name}\n')
        (folder / SUMS).write_text(''.join(sums))
        return many(len(sums), 'file')
    part('Every file reads back', checked)
    for path in (folder, *folder.iterdir()):
        os.chown(path, me.pw_uid, me.pw_gid)
        path.chmod(0o700 if path == folder else 0o600)
    if problems:
        raise Stop('NOT complete: ' + ', '.join(problems) + '. Put that right and run it again before you go on.')
    addresses = run('hostname', '-I', check=False).stdout.split()
    say(f"""
Backup complete: {size(sum(p.stat().st_size for p in folder.iterdir()))} in {folder}

Now copy it off this server. Run this on your own computer, not here:

  scp -r {me.pw_name}@{addresses[0] if addresses else 'THIS-SERVER'}:{folder.name} .

Keep it private: it holds the secrets of your sites, ATS and the tunnel.""")


# ── update and join ─────────────────────────────────────────────────────────
def update(args):
    ats = find_ats()
    folder, before = ats['folder'], version(ats['folder'])
    owner = pwd.getpwuid(os.stat(folder).st_uid)
    git = ('sudo', '-n', '-u', owner.pw_name, 'git', '-C', folder)
    changed, ahead = edits(folder)
    if ahead:
        raise Stop(f'The ATS here has {ahead} commits that are not on GitHub. Nothing was changed.')
    say(f"ATS in {folder}\n")
    if changed:
        if not args.set_edits_aside:
            raise Stop('These files of ATS were changed on this server: ' + ', '.join(changed) + '\nAn update would not keep that. To save the change in a file and go on:\n\n'
                       '  sudo python3 docker/server.py update --set-edits-aside')
        me = user()
        kept = Path(me.pw_dir) / f"ats-edit-{time.strftime('%Y-%m-%d-%H%M%S')}.patch"
        text = run(*git, 'diff', 'HEAD').stdout
        kept.write_text(text)
        kept.chmod(0o600)
        os.chown(kept, me.pw_uid, me.pw_gid)
        if not text.strip():
            raise Stop('The change could not be saved. Nothing was changed.')
        run(*git, 'checkout', 'HEAD', '--', '.')
        good('Your change is kept in', str(kept))
    done = run(*git, 'pull', '--ff-only', check=False, timeout=600)
    if done.returncode:
        raise Stop('GitHub did not give the new version: ' + (done.stderr.strip().splitlines() or ['no details'])[-1][:300] + '\nATS runs as before.')
    run('systemctl', 'restart', ats['unit'], timeout=180)
    time.sleep(5)
    if not wait_active(ats['unit']):
        raise Stop(f"{ats['unit']} does not run. Look at: journalctl -u {ats['unit']} -n 30")
    good('Before', before)
    good('Now', version(folder))
    good(ats['unit'].removesuffix('.service'), 'running')


def join(args):
    ats, url = find_ats(), public_url(args.url)
    kind, name = role(ats)
    if kind == 'local':
        raise Stop('The ATS here is the primary Local. Where the Monitor runs on this server, that is: sudo python3 docker/move.py join')
    say(f'{name} joins {url}\n')
    done = subprocess.run([ats['python'], ats['app'], 'server', 'join', '--monitor', url], cwd=ats['folder'], env=dict(os.environ, **ats['env']))
    if done.returncode:
        raise Stop('It did not join. Nothing was changed.')
    run('systemctl', 'restart', ats['unit'], timeout=180)
    time.sleep(5)
    if not wait_active(ats['unit']):
        raise Stop(f"{ats['unit']} does not run. Look at: journalctl -u {ats['unit']} -n 30")
    good(ats['unit'].removesuffix('.service'), 'restarted and running')


# ── restore ─────────────────────────────────────────────────────────────────
def chosen(args, *needed):
    """The backup to use: the one named, else the newest. Its files are checked against their checksums first."""
    found = Path(args.backup).resolve() if args.backup else Path(backups()[-1]) if backups() else None
    if not found or not found.is_dir():
        raise Stop('No backup folder was found in your home folder. Copy it there, or name it with --backup FOLDER.')
    sums = dict(reversed(x.split(None, 1)) for x in (found / SUMS).read_text().splitlines()) if (found / SUMS).is_file() else {}
    for name in needed:
        path = found / name
        if not path.is_file():
            raise Stop(f'{found} has no {name} ({WHAT[name]}). Nothing was changed.')
        if sums.get(name) not in (None, checksum(path, Progress('Checking the backup', path.stat().st_size))):
            raise Stop(f'{path} is damaged: its checksum differs. Nothing was changed.')
    working()
    say(f'From the backup {found.name}')
    return found


def unpack(path, *members):
    run('tar', '-xzf', str(path), '-C', '/', *members, timeout=6 * 3600)


def aside():
    folder = Path('/root') / f"before-restore-{time.strftime('%Y-%m-%d-%H%M%S')}"
    folder.mkdir(mode=0o700)
    return folder


def restore_settings(args):
    ats, old, new = find_ats(), old_monitor(), in_docker()
    found = chosen(args, SETTINGS)
    units = [ats['unit']] + ([old['unit']] if old and not new else [])
    if any(move.inside(u) for u in units):
        raise Stop("This is the Monitor's own terminal, which closes when the Monitor stops. Run this over SSH instead.")
    confirm('ATS, its settings and the tunnel go back to that backup. Your sites keep running, and cannot be reached for some seconds.', args.yes)
    kept = aside()
    for unit in units:
        run('systemctl', 'stop', unit, check=False, timeout=180)
    try:
        shutil.move(str(move.ETC_ATS), kept / 'etc-ats')
        for path in Path(ats['folder']).iterdir():
            if path.is_file() and re.search(r'\.(db|sqlite3)', path.name):
                shutil.move(str(path), kept / path.name)
        if old and not new and os.path.isdir(f"{old['folder']}/instance"):
            shutil.move(f"{old['folder']}/instance", kept / 'monitor-instance')
        unpack(found / SETTINGS)
    finally:
        run('systemctl', 'daemon-reload', check=False)
        run('systemctl', 'restart', 'cloudflared', check=False)
        for unit in units:
            run('systemctl', 'start', unit, check=False, timeout=180)
    time.sleep(5)
    say()
    for unit in [*units, *(['cloudflared.service'] if shown('cloudflared.service', 'ExecStart')['ExecStart'] else [])]:
        (good if wait_active(unit) else bad)(unit.removesuffix('.service'), shown(unit, 'ActiveState')['ActiveState'])
    good('What was there before', str(kept))


def restore_site(args):
    name = args.name or ''
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', name):
        raise Stop('Name the site, for example: sudo python3 docker/server.py restore site my-site')
    ats = find_ats()
    folders = site_folders(ats, storage(ats))
    found = chosen(args, FILES)
    listing = run('tar', '-tzf', str(found / FILES), timeout=3600).stdout.splitlines()
    member = next((m for m in (f"{f.lstrip('/')}/{name}" for f in folders or [storage(ats) + '/api']) if any(x == m or x.startswith(m + '/') for x in listing)), None)
    if not member:
        raise Stop(f'{name} is not in that backup. Nothing was changed.')
    confirm(f'The files of {name} go back to that backup.', args.yes)
    unit, here = name + '.service', Path('/') / member
    run('systemctl', 'stop', unit, check=False, timeout=180)
    say()
    if here.exists():
        kept = aside()
        shutil.move(str(here), kept / name)
        good('What was there before', str(kept / name))
    unpack(found / FILES, member)
    good('Restored', str(here))
    say(f'\nNow open {name} in the Monitor, press Change source…, then Deploy from this source. That builds it again and starts it.')


def load_monitor(found):
    with open(found / MONITOR, 'rb') as source:
        done = subprocess.run(['docker', 'run', '--rm', '-i', '--user', '0', '--entrypoint', 'sh', '-v', f'{VOLUME}:/data', 'ats-monitor', '-c',
                               'find /data -mindepth 1 -delete; tar -xzf - -C /data'], stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
    if done.returncode:
        raise Stop("The Monitor's data could not be put back: " + done.stderr.decode('utf-8', 'replace').strip()[-200:])


def restore_monitor(args):
    move.needs_docker()
    found = chosen(args, MONITOR)
    confirm('The Monitor in Docker goes back to that backup. It is away for about half a minute.', args.yes)
    compose('stop', check=False, timeout=180)
    kept = aside()
    with open(kept / MONITOR, 'wb') as target:
        subprocess.run(['docker', 'run', '--rm', '--user', '0', '--entrypoint', 'tar', '-v', f'{VOLUME}:/data:ro', 'ats-monitor', '-C', '/data', '-cz', '.'], stdout=target, stderr=subprocess.DEVNULL, timeout=1800)
    try:
        load_monitor(found)
    finally:
        compose('up', '-d', check=False, timeout=300)
    problem = move.new_problem(int(move.settings().get('MONITOR_PORT') or 9998))
    if problem:
        raise Stop(f'The Monitor does not run: {problem}. What was there before is in {kept}')
    say()
    good('Docker Monitor', 'healthy')
    good('What was there before', str(kept))


def restore_machine(args):
    """After a new system disk: everything of the backup, then the services, then the Monitor in Docker."""
    try:
        there = find_ats()
    except Stop:
        there = None
    if there:
        raise Stop(f"ATS is already on this server, in {there['folder']}. For its settings alone: sudo python3 docker/server.py restore settings")
    move.needs_docker()
    found = chosen(args, SETTINGS)
    confirm('Put everything of that backup on this server?', args.yes)
    say()
    for name in (SETTINGS, DATA, DATABASES, FILES):
        if (found / name).is_file():
            unpack(found / name)
            good(WHAT[name], 'put back')
    run('systemctl', 'daemon-reload')
    ats = find_ats()
    disk = storage(ats)
    for root in site_folders(ats, disk):                                  # what the backup leaves out, and the sites need to start
        for site in Path(root).iterdir():
            if site.is_dir():
                owner = site.stat()
                for needed in (site / 'logs', Path(root).parent / 'database' / site.name):
                    if not needed.exists():
                        needed.mkdir(parents=True)
                        os.chown(needed, owner.st_uid, owner.st_gid)
    units = [*([POSTGRES + '.service'] if os.path.isdir(f'{disk}/{POSTGRES}') else []), 'cloudflared.service', ats['unit']]
    for unit in units:
        run('systemctl', 'enable', '--now', unit, check=False, timeout=180)
    time.sleep(5)
    for unit in units:
        (good if wait_active(unit) else bad)(unit.removesuffix('.service'), shown(unit, 'ActiveState')['ActiveState'])
    if (found / MONITOR).is_file():
        say('\nBuilding the Monitor (some minutes)')
        compose('build', timeout=3600, show_output=True)
        compose('create', timeout=600)
        load_monitor(found)
        compose('up', '-d', timeout=300)
        problem = move.new_problem(int(move.settings().get('MONITOR_PORT') or 9998))
        (bad if problem else good)('Docker Monitor', problem or 'healthy')
    say('\nNow open each site in the Monitor, press Change source…, then Deploy from this source, and restore its newest backup under Backups.')


def restore(args):
    what = {'settings': restore_settings, 'site': restore_site, 'monitor': restore_monitor, 'machine': restore_machine}.get(args.what)
    if not what:
        raise Stop('Say what to restore: settings, site NAME, monitor or machine')
    what(args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split('\n', 2)[2])
    parser.add_argument('action', choices=['look', 'backup', 'update', 'join', 'restore'])
    parser.add_argument('what', nargs='?', help='restore: settings, site, monitor or machine')
    parser.add_argument('name', nargs='?', help='restore site: its name')
    parser.add_argument('--url', help='join: the https address of the Monitor')
    parser.add_argument('--backup', help='restore: the backup folder, when it is not the newest one in your home folder')
    parser.add_argument('--without-files', action='store_true', help="backup: leave out the sites' own files")
    parser.add_argument('--set-edits-aside', action='store_true', help='update: save changes made to the files of ATS here in a file, and go on')
    parser.add_argument('--yes', action='store_true', help='do not ask')
    args = parser.parse_args(argv)
    try:
        if os.geteuid() != 0:
            raise Stop('Run it as root: sudo python3 docker/server.py ' + args.action)
        {'look': look, 'backup': backup, 'update': update, 'join': join, 'restore': restore}[args.action](args)
    except KeyboardInterrupt:
        working()
        print('\nStopped. ATS and the Monitor run as before; what was copied until now is not a complete backup.' if args.action == 'backup' else '\nStopped.', file=sys.stderr)
        raise SystemExit(130) from None
    except (Stop, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        working()
        print(fitted(f'\n{exc}'), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
