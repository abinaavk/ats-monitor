#!/usr/bin/env python3
"""Move an ATS Monitor that runs here as a systemd service into Docker, and back.

Run it on the machine the Monitor runs on, from a new checkout of ats-monitor (not the folder of the running one):

    sudo python3 docker/move.py look    --url https://monitor.example.com    what is here, and what would happen
    sudo python3 docker/move.py try     --url https://monitor.example.com    build it and start a copy beside the old one
    sudo python3 docker/move.py switch                                       stop the old one, the new one takes its port
    sudo python3 docker/move.py join                                         the ATS here joins, and the Monitor receives the pushes
    sudo python3 docker/move.py back                                         undo both: everything as it was

"switch" copies the data again, so nothing done in the meantime is lost, starts the new Monitor on the port the old one had
(the tunnel needs no change) and checks it. If a check fails it goes back by itself. The old Monitor is stopped and kept: its
service, folder and data stay as they are. "join" keeps a copy of /etc/ats, and puts it back by itself when something fails.
Until then the ATS here goes on receiving and deploying pushes as before. No key or code is printed.

Standard library only. Needs Docker with Compose v2. Run it over SSH: the Monitor's own terminal closes when the Monitor stops.
"""
import argparse
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get('MONITOR_MOVE_STATE', '/var/lib/ats-monitor-move/state.json'))
ETC_ATS = Path(os.environ.get('MONITOR_MOVE_ETC_ATS', '/etc/ats'))          # changed only by the tests
WAIT = float(os.environ.get('MONITOR_MOVE_WAIT', '90'))
UNIT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,200}\.service')
HOOKS = int(os.environ.get('MONITOR_MOVE_HOOKS', '9999'))                    # where an ATS receives pushes; changed only by the tests
CODE = re.compile(r'\b[A-Z0-9]{4}(?:-[A-Z0-9]{4}){2}\b')
AGENT = {'Content-Type': 'application/json', 'User-Agent': 'ATS-Cluster/1 (+https://github.com/abinaavk/ats)'}


class Stop(Exception):
    """A reason to stop, written for the operator."""


def fitted(text):
    """Long lines broken between words at the width of the terminal, and set in as far as they started. Left alone when it is not one."""
    if not sys.stdout.isatty():
        return text
    width, lines = min(shutil.get_terminal_size().columns, 110) - 1, []
    for line in str(text).split('\n'):
        column = re.match(r'\s*(?:(?:try|switch|join|back)\s+)?', line)[0]
        lines.append(line if len(line) <= width or line.lstrip().startswith(('scp ', 'ssh ', 'sudo ')) else
                     textwrap.fill(line.strip(), width, initial_indent=line[:len(line) - len(line.lstrip())], subsequent_indent=' ' * len(column),
                                   break_long_words=False, break_on_hyphens=False))
    return '\n'.join(lines)


def say(text=''):
    print(fitted(text), flush=True)


def run(*argv, check=True, timeout=120, stdin=None, show_output=False, **kwargs):
    try:
        done = subprocess.run(argv, input=stdin, stdin=subprocess.DEVNULL if stdin is None else None, timeout=timeout,
                              stdout=None if show_output else subprocess.PIPE, stderr=None if show_output else subprocess.PIPE, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop(f'{argv[0]} could not be run: {type(exc).__name__}') from None
    out, err = ((x or b'').decode('utf-8', 'replace') for x in (done.stdout, done.stderr))
    if check and done.returncode:
        raise Stop(f"{' '.join(map(str, argv[:3]))} failed: " + ((err or out).strip().splitlines() or ['see above'])[-1][:300])
    return subprocess.CompletedProcess(argv, done.returncode, out, err)


# ── the old Monitor ─────────────────────────────────────────────────────────
def shown(unit, *names):
    found = {}
    for line in run('systemctl', 'show', unit, *(f'--property={n}' for n in names)).stdout.splitlines():
        name, _, value = line.partition('=')
        found[name] = value
    return {n: found.get(n, '') for n in names}


def is_monitor(folder):
    return bool(folder) and all((Path(folder) / name).is_file() for name in ('app.py', 'cluster_support.py', 'servers_api.py'))


def candidates():
    names = set()
    for listing in (('list-unit-files', '--type=service'), ('list-units', '--type=service', '--all')):
        for line in run('systemctl', *listing, '--no-legend', '--plain', '--no-pager').stdout.splitlines():
            word = line.split()[0] if line.split() else ''
            if UNIT.fullmatch(word) and '@.' not in word:
                names.add(word)
    found = []
    for unit in sorted(names):
        info = shown(unit, 'WorkingDirectory', 'ExecStart')
        if is_monitor(info['WorkingDirectory'].lstrip('-!')) and not re.search(r'monitor_cli\.py|remote_host\.py', info['ExecStart']):
            found.append(unit)
    return found


def environment(info):
    """The Monitor's settings as its process has them, else as its unit lists them."""
    with contextlib.suppress(OSError):
        if info['MainPID'] not in ('', '0'):
            raw = Path(f"/proc/{info['MainPID']}/environ").read_bytes().split(b'\0')
            return dict(x.decode('utf-8', 'replace').split('=', 1) for x in raw if b'=' in x)
    return dict(x.split('=', 1) for x in shlex.split(info['Environment']) if '=' in x)


def port_of(command, env):
    match = re.search(r'(?:^|\s)(?:--bind[= ]|-b ?)(\S+)', command)
    port = (match[1] if match else env.get('MONITOR_BIND') or '127.0.0.1:9998').rpartition(':')[2]
    if not port.isdigit():
        raise Stop('The old Monitor does not listen on a port this script understands; nothing was changed')
    return int(port)


def find(unit=None):
    if unit:
        unit = unit if unit.endswith('.service') else unit + '.service'
        if not UNIT.fullmatch(unit):
            raise Stop('That is not a service name')
    else:
        found = candidates()
        if not found:
            raise Stop('No ATS Monitor service was found on this machine. If it is here, name it with --unit NAME. '
                       'For a new Monitor there is nothing to move: see "A new Monitor" in docs/docker.md.')
        if len(found) > 1:
            raise Stop('More than one Monitor was found: ' + ', '.join(found) + '. Say which one with --unit NAME.')
        unit = found[0]
    info = shown(unit, 'WorkingDirectory', 'ExecStart', 'Environment', 'MainPID', 'ActiveState', 'UnitFileState')
    folder = info['WorkingDirectory'].lstrip('-!')
    if not is_monitor(folder):
        raise Stop(f'{unit} does not run an ATS Monitor')
    env = environment(info)
    m = {'unit': unit, 'folder': folder, 'port': port_of(info['ExecStart'], env), 'active': info['ActiveState'] == 'active',
         'enabled': info['UnitFileState'] == 'enabled',
         'security': env.get('ATS_SECURITY_DB') or str(Path(folder) / 'instance' / 'security.sqlite3'),
         'control': env.get('MONITOR_CONTROL_DB'), 'registry': env.get('ATS_CLUSTER_DB') or str(ETC_ATS / 'cluster.sqlite3'),
         'rclone': env.get('MONITOR_RCLONE_CONFIG')}
    if HERE == Path(folder).resolve() or Path(folder).resolve() in HERE.parents:
        raise Stop(f'This is the folder of the running Monitor ({folder}), which goes away when you remove that service from ATS. '
                   'Clone ats-monitor somewhere else, for example /opt/ats-monitor-docker, and run this there.')
    if not Path(m['security']).is_file():
        raise Stop(f"The old Monitor's sign-in data was not found at {m['security']}; nothing was changed")
    return m


def registry(m):
    """Names and counts of what the old Monitor manages. Opened read-only, nothing secret is read."""
    path = Path(m['control'] or m['registry'])
    empty = {'role': None, 'servers': [], 'routes': 0, 'webhook': None, 'name': None}
    if not path.is_file() or not path.stat().st_size:
        return empty
    try:
        db = sqlite3.connect(f'file:{path.resolve()}?mode=ro', uri=True, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            node = db.execute('SELECT * FROM node').fetchone()
            if not node:
                return empty
            return {'role': node['role'], 'name': node['name'], 'webhook': node['webhook'] if 'webhook' in node.keys() else None,
                    'servers': [r['name'] for r in db.execute('SELECT name FROM servers WHERE local=0 ORDER BY name')],
                    'routes': db.execute('SELECT count(*) FROM routes').fetchone()[0]}
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise Stop(f'{path} could not be read ({exc}); nothing was changed') from None


def archive(m, old):
    """The old Monitor's files as a tar in memory. Databases go through SQLite's own backup, so a running Monitor cannot tear them."""
    wanted = {'security.sqlite3': m['security']}
    if m['control']:
        wanted['control.sqlite3'] = m['control']
    elif old['role'] == 'local':
        wanted['cluster.sqlite3'] = m['registry']
    out = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix='monitor-move-') as folder, tarfile.open(fileobj=out, mode='w') as tar:
        for name, path in wanted.items():
            target = Path(folder) / name
            source, copy = sqlite3.connect(f'file:{Path(path).resolve()}?mode=ro', uri=True, timeout=30), sqlite3.connect(target)
            try:
                source.backup(copy)
            finally:
                copy.close()
                source.close()
            tar.add(target, name)
        if m['rclone'] and Path(m['rclone']).is_file():
            tar.add(m['rclone'], 'rclone.conf')
    return out.getvalue()


# ── the new one ─────────────────────────────────────────────────────────────
def settings():
    """What .env holds now, comments left out."""
    try:
        lines = (HERE / '.env').read_text().splitlines()
    except FileNotFoundError:
        return {}
    return dict(line.split('=', 1) for line in lines if re.match(r'[A-Za-z_][A-Za-z0-9_]*=', line))


def own_zone(link='/etc/localtime', name='/etc/timezone'):
    """This server's time zone, such as Asia/Kolkata, or None. Without it a container writes every time in UTC."""
    found = os.path.realpath(link).partition('/zoneinfo/')[2].removeprefix('posix/')
    if not found:
        try:
            found = Path(name).read_text().strip()
        except OSError:
            found = ''
    return found if re.fullmatch(r'[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*', found) else None


def setting(**values):
    """Set lines of .env and leave the others as they are."""
    path = HERE / '.env'
    lines = path.read_text().splitlines() if path.is_file() else []
    for key, value in values.items():
        line = f'{key}={value}'
        at = next((i for i, text in enumerate(lines) if text.startswith(key + '=')), None)
        if at is None:
            lines.append(line)
        else:
            lines[at] = line
    fresh = path.with_name('.env.new')
    fresh.write_text('\n'.join(lines) + '\n')
    owner = HERE.stat()                                  # so "docker compose" still reads it without sudo
    os.chown(fresh, owner.st_uid, owner.st_gid)
    os.replace(fresh, path)


def compose(*argv, **kwargs):
    return run('docker', 'compose', '--project-directory', str(HERE), *argv, cwd=str(HERE), **kwargs)


def needs_docker():
    if not shutil.which('docker'):
        raise Stop('Docker is not installed on this machine')
    if run('docker', 'compose', 'version', check=False).returncode:
        raise Stop('Docker Compose v2 is missing (Debian and Ubuntu: docker-compose-v2, or docker-compose-plugin from Docker)')
    if run('docker', 'info', check=False).returncode:
        raise Stop('Docker does not answer. Is it running, and are you root?')


def status_of(host, port, method, path, body=None, tls=False, timeout=12):
    """The HTTP status, or None when nothing answers. For the public address: only an answer in the Monitor's own form counts."""
    conn = (http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context()) if tls
            else http.client.HTTPConnection(host, port, timeout=timeout))
    try:
        conn.request(method, path, body, AGENT)
        reply = conn.getresponse()
        text = reply.read(65536)
        if tls:
            try:
                if not isinstance(json.loads(text), dict):
                    return None
            except ValueError:
                return None
        return reply.status
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def new_problem(port, control=True):
    """Wait until the new Monitor works on this machine. Returns None, or what is wrong."""
    deadline, problem = time.monotonic() + WAIT, 'it did not start'
    wanted = ['monitor'] + (['control'] if control else [])
    while time.monotonic() < deadline:
        if status_of('127.0.0.1', port, 'GET', '/login') != 200:
            problem = f'no sign-in page on port {port}'
        elif status_of('127.0.0.1', port, 'POST', '/agent/v1/join', '{}') != 400:
            problem = 'it does not accept servers'
        else:
            problem = None
            for name in wanted:
                ident = compose('ps', '-q', name).stdout.strip()
                health = run('docker', 'inspect', '-f', '{{.State.Health.Status}}', ident, check=False).stdout.strip() if ident else 'missing'
                if health != 'healthy':
                    problem = f'its {name} container is {health or "not running"}'
                    break
            if not problem:
                return None
        time.sleep(2)
    return problem


def public_join(url):
    """What servers get at the public address: 400 from a Monitor that accepts servers, 404 from the old one, None from anything else."""
    u = urlsplit(url)
    return status_of(u.hostname, u.port or 443, 'POST', '/agent/v1/join', '{}', tls=True)


def fill(m, old):
    """Copy the old Monitor's data into the new one's volume. The new Monitor must not be running."""
    done = compose('run', '--rm', '-T', '--no-deps', 'monitor', 'import', stdin=archive(m, old), timeout=300)
    result = json.loads(done.stdout.strip().splitlines()[-1])
    if old['role'] == 'local':
        say(f"  Copied {result['servers']} other servers, {result['routes']} push mappings and {result['settings']} settings, with your sign-in and tokens.")
    else:
        say('  Copied your sign-in, tokens and settings.')


def remember(**values):
    state = recall()
    state.update(values)
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1))


def recall():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


# ── commands ────────────────────────────────────────────────────────────────
def public_url(value):
    u = urlsplit((value or '').strip().rstrip('/'))
    if u.scheme != 'https' or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}', u.hostname or '') or u.path or u.query or u.fragment or u.username:
        raise Stop('Pass the address you open the Monitor at, for example --url https://monitor.example.com')
    return 'https://' + u.hostname.lower() + (f':{u.port}' if u.port and u.port != 443 else '')


def confirm(question, yes):
    if yes:
        return
    if not sys.stdin.isatty():
        raise Stop('Run it in a terminal so it can ask you, or add --yes. Nothing was changed.')
    if input(fitted(f'\n{question}') + '\nType yes to go on: ').strip().lower() != 'yes':
        raise Stop('Nothing was changed.')


def look(args, explain=True):
    m = find(args.unit)
    old = registry(m)
    say(f"The Monitor here is {m['unit']}, {'running' if m['active'] else 'NOT running'} on port {m['port']}, in {m['folder']}.")
    if old['role'] == 'local':
        say(f"It manages {old['name']} (this machine)" + (' and ' + ', '.join(old['servers']) if old['servers'] else '') +
            f", with {old['routes']} push mappings" + (f" that arrive at {old['webhook']}" if old['webhook'] else '') + '.')
    elif old['role'] == 'monitor':
        say(f"It already runs in control mode with {len(old['servers'])} servers; they come along as they are.")
    if not explain:
        return m, old
    say(f"""
try     builds the new Monitor in {HERE}, copies the data and starts it on port {args.port}, beside the old one. The old one keeps running and keeps the public address. Changes you make in the copy are not kept.
switch  stops {m['unit']}, copies the data again and starts the new Monitor on port {m['port']}. Expect under a minute without a Monitor.
join    makes the ATS on this machine a server of the new Monitor, which then receives the pushes too. Your apps keep running.
back    undoes join and switch: {m['unit']} runs again, as before.""")
    if old['role'] == 'local':
        say(f"\nAfter the switch {old['name']} is out of the Monitor's reach until its ATS joins too. Its apps keep running and pushes keep "
            'deploying, because its ATS goes on receiving them until you do that step. docs/docker.md has the steps in order.')
    return m, old


def build():
    say('Building the new Monitor (a few minutes the first time)')
    compose('build', 'monitor', timeout=1800, show_output=True)


def attempt(args):
    needs_docker()
    m, old = look(args, explain=False)
    url = public_url(args.url or settings().get('MONITOR_PUBLIC_URL'))
    if recall().get('switched'):
        raise Stop('The new Monitor already took over once; its own data is the one that counts now. Use switch or back.')
    if args.port == m['port']:
        raise Stop('--port must differ from the port of the running Monitor')
    say()
    zone = None if settings().get('TZ') else own_zone()
    setting(MONITOR_PUBLIC_URL=url, MONITOR_PORT=args.port, **({'TZ': zone} if zone else {}))
    build()
    compose('down', check=False)
    fill(m, old)
    # The web part only: the background part would send every alert a second time.
    compose('up', '-d', 'monitor', timeout=300)
    problem = new_problem(args.port, control=False)
    if problem:
        say(compose('logs', '--no-log-prefix', '--tail', '15', 'monitor', check=False).stdout)
        raise Stop(f'The copy does not work: {problem}. The old Monitor was not touched. Remove the copy with: docker compose down')
    say(f"""
The copy works. The old Monitor still serves {url}.
To look at the copy, run this on your own computer and open http://localhost:{args.port} there (same password):

  ssh -L {args.port}:127.0.0.1:{args.port} YOU@THIS-SERVER

Then:

  sudo python3 docker/move.py switch""")


def inside(unit):
    with contextlib.suppress(OSError):
        return f'/{unit}' in Path('/proc/self/cgroup').read_text()
    return False


def switch(args):
    needs_docker()
    m = find(args.unit)
    old = registry(m)
    state = recall()
    url = settings().get('MONITOR_PUBLIC_URL')
    if not url or run('docker', 'image', 'inspect', 'ats-monitor', check=False).returncode:
        raise Stop('Run "try" first: it builds the new Monitor and shows that it works')
    if inside(m['unit']):
        raise Stop("This is the Monitor's own terminal, which closes when the Monitor stops. Run this over SSH instead.")
    if not m['active'] and new_problem_now(m['port']) is None:
        raise Stop('The new Monitor already runs in place of the old one')
    again = bool(state.get('switched'))
    confirm(f"Stop {m['unit']} and put the new Monitor on port {m['port']}?", args.yes)
    remember(unit=m['unit'], port=m['port'], enabled=m['enabled'])
    compose('down', check=False)
    say(f"Stopping {m['unit']}")
    run('systemctl', 'disable', '--now', m['unit'])
    try:
        if again:
            say('  Keeping the data the new Monitor already has.')
        else:
            fill(m, old)
        setting(MONITOR_PORT=m['port'])
        compose('up', '-d', timeout=300)
        problem = new_problem(m['port'])
        if problem:
            say(compose('logs', '--no-log-prefix', '--tail', '15', check=False).stdout)
            raise Stop(f'The new Monitor does not work: {problem}')
    except (Stop, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        say(f'{exc or type(exc).__name__}. Going back.')
        go_back(recall())
        raise Stop('The old Monitor runs again. Nothing else was changed.') from None
    compose('exec', '-T', 'monitor', 'python', '/app/docker/start.py', 'moved')
    remember(switched=int(time.time()))
    reach = public_join(url)
    say(f'\nThe new Monitor runs on port {m["port"]}. ' + (f'{url} reaches it, and servers can join.' if reach == 400 else
        f'But {url}/agent/v1/join did not answer as it should from here. If you can open {url} in a browser, something in front of it '
        '(a Cloudflare Access page or bot protection) has to let /agent/v1/ through before a server can join.'))
    say(f"{m['unit']} is stopped and kept. Do not remove it in ATS yet: docs/docker.md says when.\n\nBack to it:\n\n  sudo python3 docker/move.py back")


def new_problem_now(port):
    return None if status_of('127.0.0.1', port, 'POST', '/agent/v1/join', '{}', timeout=4) == 400 else 'not running'


def go_back(state):
    compose('down', check=False)
    if state.get('enabled'):
        run('systemctl', 'enable', state['unit'], check=False)
    run('systemctl', 'start', state['unit'])
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if status_of('127.0.0.1', state['port'], 'GET', '/login') == 200:
            return
        time.sleep(1)
    raise Stop(f"{state['unit']} was started but shows no sign-in page. Look at: journalctl -u {state['unit']} -n 50")


def back(args):
    state = recall()
    if not state.get('unit'):
        raise Stop('Nothing was switched on this machine')
    if not is_monitor(shown(state['unit'], 'WorkingDirectory')['WorkingDirectory'].lstrip('-!')):
        raise Stop(f"{state['unit']} was removed from this machine, so there is nothing to go back to. Nothing was changed: the new Monitor runs on. "
                   'To bring the old one back, restore a backup that holds it.')
    joined = state.get('joined')
    if not joined and registry({'control': None, 'registry': str(Path(find(state['unit'])['registry']))})['role'] == 'global':
        raise Stop('The ATS here was converted by hand, so the old Monitor would find no servers. Put the copy of /etc/ats from before that back first.')
    confirm(f"Stop the new Monitor and start {state['unit']} again? " + ("The ATS here becomes the primary Local again and receives the pushes. " if joined else '') +
            'Servers that joined since wait until you switch again.', args.yes)
    if joined:
        with contextlib.suppress(Stop):
            ats(state['ats'], 'address', '--remove')                          # what joining gave it, in the tunnel too
        compose('down', check=False)                                          # its port for pushes goes back to ATS
        try:
            aside = put_registry_back(state['ats'], Path(state['registry']), Path(state['kept']))
        except (Stop, OSError) as exc:                                        # the disk is full, for one: everything runs as it did
            compose('up', '-d', check=False, timeout=300)
            run('systemctl', 'start', state['ats']['unit'], check=False)
            raise Stop(f'{exc}. Nothing was changed: the new Monitor and the ATS here run as before.') from None
        setting(MONITOR_HOOKS_PORT=0)
        run('systemctl', 'start', state['ats']['unit'])
        remember(joined=None)
        say(f"The ATS here is the primary Local again. What it had as a joined server is kept in {aside}.")
    go_back(state)
    say(f"{state['unit']} runs again. The new Monitor's data is kept for the next switch.")


# ── the ATS on this machine joins ───────────────────────────────────────────
def find_ats(path):
    """The service that runs the ATS whose registry is `path`."""
    found = []
    for line in run('systemctl', 'list-units', '--type=service', '--state=active', '--plain', '--no-legend', '--no-pager', check=False).stdout.splitlines():
        unit = (line.split() or [''])[0]
        if not unit.endswith('.service'):
            continue
        info = shown(unit, 'ExecStart', 'Environment', 'WorkingDirectory', 'MainPID')
        start = re.search(r'argv\[\]=(\S*python\S*)(?:\s+-[A-Za-z]+)*\s+(\S+/app\.py)\s+--daemon', info['ExecStart'])
        if not start:
            continue
        env = environment(info)
        if Path(env.get('ATS_CLUSTER_DB') or ETC_ATS / 'cluster.sqlite3').resolve() == path.resolve():
            found.append({'unit': unit, 'python': start[1], 'app': start[2], 'folder': str(Path(start[2]).parent),
                          'env': {k: v for k, v in env.items() if k.startswith('ATS_')}})
    if len(found) != 1:
        raise Stop('The service that runs ATS here was not found' if not found else 'More than one service runs ATS here: ' + ', '.join(f['unit'] for f in found))
    return found[0]


def ats(found, *argv, hide=''):
    done = run(found['python'], found['app'], 'server', *argv, check=False, timeout=90, cwd=found['folder'],
               env=dict(os.environ, **found['env']))
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip() or 'no details').splitlines()[-1]
        raise Stop(f'ATS could not {argv[0]}: ' + (said.replace(hide, 'the code') if hide else said)[-300:])
    return done.stdout


def hooks_port(port):
    """Open the old receiver's port on the new Monitor (0 closes it) and wait until both work again."""
    setting(MONITOR_HOOKS_PORT=port)
    compose('up', '-d', timeout=300)
    problem = new_problem(int(settings()['MONITOR_PORT']))
    if not problem and port and status_of('127.0.0.1', port, 'GET', '/webhook') != 405:
        problem = f'pushes are not taken on port {port}'
    if problem:
        raise Stop(f'The new Monitor does not work: {problem}')


def put_registry_back(found, folder, kept):
    """The ATS here is again what it was before it joined. What it is now is copied aside first; the folder itself stays, since it can
    be a mount or a folder of an image's own layer, which cannot be renamed."""
    run('systemctl', 'stop', found['unit'], check=False)
    aside = folder.with_name(folder.name + '-joined-' + time.strftime('%Y%m%d-%H%M%S'))
    run('cp', '-a', str(folder), str(aside))

    def fill(source):
        for entry in folder.iterdir():
            shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
        run('cp', '-a', f'{source}/.', str(folder))
    try:
        fill(kept)
    except (Stop, OSError):
        fill(aside)
        raise
    return aside


def join(args):
    needs_docker()
    state = recall()
    if not state.get('switched'):
        raise Stop('Do the switch first')
    if state.get('joined'):
        raise Stop('The ATS here has joined already')
    url = public_url(settings().get('MONITOR_PUBLIC_URL'))
    path = Path(find(state['unit'])['registry'])
    old = registry({'control': None, 'registry': str(path)})
    if old['role'] != 'local':
        raise Stop('The ATS here is not a primary Local. Join it as any other server: Settings, Servers, Add a server.')
    found = find_ats(path)
    if not (Path(found['folder']) / 'companion' / 'SOURCE.json').is_file():
        raise Stop(f"Update ATS first: git pull in {found['folder']}, then sudo systemctl restart {found['unit']}. Nothing was changed.")
    if run(found['python'], '-c', 'import flask', check=False).returncode:
        raise Stop(f"The Python that runs ATS ({found['python']}) has no flask, which it needs to be managed. "
                   'Install it (Debian and Ubuntu: sudo apt install python3-flask python3-psutil). Nothing was changed.')
    if public_join(url) != 400:
        raise Stop(f'{url} does not accept servers from here. Something in front of it (a Cloudflare Access page or bot protection) has to let /agent/v1/ through. Nothing was changed.')
    say(f"{old['name']} joins {url}. Its ATS stops for a moment; the apps keep running.")
    if old['webhook']:
        say(f"From then on the Monitor takes the pushes sent to {old['webhook']}, on the port ATS had ({HOOKS}). The tunnel, the webhooks and their secrets stay as they are.")
    confirm('Go on?', args.yes)
    kept = STATE.parent / 'etc-ats-before-joining'
    if kept.exists():
        os.rename(kept, kept.with_name(kept.name + '-' + time.strftime('%Y%m%d-%H%M%S')))
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    run('systemctl', 'stop', found['unit'])
    changed = False
    try:
        run('cp', '-a', str(path.parent), str(kept))                          # the way back; keys are in it, and STATE's folder is private
        changed = True
        ats(found, 'convert-to-global', '--yes')
        hooks_port(HOOKS)
        code = CODE.search(compose('exec', '-T', 'monitor', 'python', '/app/docker/start.py', 'join-code', '--minutes', '10').stdout)
        if not code:
            raise Stop('The Monitor made no join code')
        ats(found, 'join', '--monitor', url, '--code', code[0], '--no-address', hide=code[0])
        run('systemctl', 'start', found['unit'])
        deadline = time.monotonic() + WAIT
        while not re.search(r'\spaired\s+outbound', next((line for line in compose('exec', '-T', 'monitor', 'python', '/app/docker/start.py', 'servers').stdout.splitlines()
                                                          if line.startswith(old['name'])), '')):
            if time.monotonic() > deadline:
                raise Stop('its ATS did not connect to the Monitor')
            time.sleep(2)
    except (Stop, OSError, ValueError, KeyError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        say(f'{exc or type(exc).__name__}. Going back.')
        if changed:
            try:
                put_registry_back(found, path.parent, kept)
            except (Stop, OSError) as worse:
                raise Stop(f'{worse}. {path.parent} could not be put back by itself. Its copy is {kept}: put that in its place, then run sudo systemctl start {found["unit"]}') from None
        with contextlib.suppress(Stop):
            hooks_port(0)
        run('systemctl', 'start', found['unit'])
        raise Stop(f"The ATS here is the primary Local again and receives the pushes. The new Monitor runs.") from None
    remember(joined=int(time.time()), ats=found, registry=str(path.parent), kept=str(kept))
    with contextlib.suppress(Stop):                                           # an address of its own, once nothing can go back any more
        said = ats(found, 'address', '--first').splitlines()
        say('\n' + '\n'.join(x for x in said if not re.match(r'\d{4}-\d\d-\d\d .*\|', x)).strip())       # its answer, without its log
    say(f"""
{old['name']} has joined, and the Monitor receives the pushes.
Push a small change to one site and see it arrive in Activity, Full log.

Back to before:

  sudo python3 docker/move.py back""")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split('\n', 2)[2])
    parser.add_argument('action', choices=['look', 'try', 'switch', 'join', 'back'])
    parser.add_argument('--url', help='the public https address of the Monitor')
    parser.add_argument('--unit', help='the service of the old Monitor, when it is not found by itself')
    parser.add_argument('--port', type=int, default=9990, help='try: a free port for the copy (default 9990)')
    parser.add_argument('--yes', action='store_true', help='do not ask')
    args = parser.parse_args(argv)
    try:
        if os.geteuid() != 0:
            raise Stop('Run it as root: sudo python3 docker/move.py ' + args.action)
        {'look': look, 'try': attempt, 'switch': switch, 'join': join, 'back': back}[args.action](args)
    except (Stop, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        print(fitted(f'\n{exc}'), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
