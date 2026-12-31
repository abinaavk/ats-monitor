#!/usr/bin/env python3
"""A stand-in for systemctl that really starts the services: it reads the unit files and drop-ins in FAKE_UNITS, runs their
ExecStart as their User with their Environment, and answers the "show" properties docker/move.py asks for. It knows only
what the tests need, and it enforces no sandboxing: ProtectSystem and the rest are not tested by it."""
import json
import os
from pathlib import Path
import pwd
import shlex
import signal
import subprocess
import sys
import time

UNITS, STATE = Path(os.environ['FAKE_UNITS']), Path(os.environ['FAKE_STATE'])


def files(unit):
    return [p for p in [UNITS / unit, *sorted((UNITS / (unit + '.d')).glob('*.conf'))] if p.is_file()]


def parse(unit):
    values, env = {}, {}
    for path in files(unit):
        for line in path.read_text().replace('\\\n', ' ').splitlines():
            if '=' not in line or line.startswith(('#', ';')):
                continue
            key, value = line.split('=', 1)
            if key == 'Environment':
                env.update(x.split('=', 1) for x in shlex.split(value.replace('%%', '%')))
            else:
                values[key] = value.strip()
    return values, env


def loaded():
    """systemd runs what it last read: a changed unit file counts only after daemon-reload."""
    path = STATE / 'loaded.json'
    return json.loads(path.read_text()) if path.is_file() else {}


def reload():
    (STATE / 'loaded.json').write_text(json.dumps({p.name: parse(p.name) for p in UNITS.glob('*.service')}))


def pid(unit):
    path = STATE / (unit + '.pid')
    if not path.is_file():
        return 0
    number = int(path.read_text())
    try:
        if Path(f'/proc/{number}/stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z':
            return number
    except OSError:
        pass
    return 0


def stop(unit):
    number = pid(unit)
    if number:
        os.killpg(number, signal.SIGTERM)
        for _ in range(100):
            if not pid(unit):
                break
            time.sleep(0.05)
        else:
            os.killpg(number, signal.SIGKILL)
    (STATE / (unit + '.pid')).unlink(missing_ok=True)


def start(unit):
    if unit not in loaded():
        sys.exit(f'Unit {unit} not found.')
    values, env = loaded()[unit]
    user = pwd.getpwnam(values.get('User') or 'root')
    extra = {} if user.pw_uid == os.geteuid() else dict(user=user.pw_uid, group=user.pw_gid, extra_groups=[])
    log = open(STATE / (unit + '.log'), 'ab')
    child = subprocess.Popen(shlex.split(values['ExecStart']), cwd=values['WorkingDirectory'], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             start_new_session=True, env={'PATH': os.environ['PATH'], 'HOME': '/nonexistent', **env}, **extra)
    (STATE / (unit + '.pid')).write_text(str(child.pid))


args = [a for a in sys.argv[1:] if not a.startswith('--')]
options = [a for a in sys.argv[1:] if a.startswith('--')]
action, units = args[0], args[1:]
if action in ('list-unit-files', 'list-units'):
    print('\n'.join(f'{p.name} enabled' for p in UNITS.glob('*.service') if '--state=active' not in options or pid(p.name)))
elif action == 'daemon-reload':
    reload()
elif action in ('start', 'restart'):
    for unit in units:
        stop(unit)
        start(unit)
elif action == 'stop':
    for unit in units:
        stop(unit)
elif action in ('enable', 'disable'):
    for unit in units:
        mark = STATE / (unit + '.enabled')
        mark.touch() if action == 'enable' else mark.unlink(missing_ok=True)
        if '--now' in options:
            stop(unit)
            if action == 'enable':
                start(unit)
elif action == 'show':
    unit = units[0]
    values, env = loaded().get(unit, ({}, {}))
    argv = values.get('ExecStart', '')
    known = {'ActiveState': 'active' if pid(unit) else 'inactive', 'MainPID': str(pid(unit)), 'NRestarts': '0', 'DynamicUser': 'no',
             'ProtectSystem': values.get('ProtectSystem', 'no'), 'User': values.get('User', ''), 'Group': values.get('Group', ''),
             'WorkingDirectory': values.get('WorkingDirectory', ''), 'EnvironmentFiles': '',
             'Environment': ' '.join(shlex.quote(f'{k}={v}') for k, v in env.items()),
             'UnitFileState': 'enabled' if (STATE / (unit + '.enabled')).exists() else 'disabled',
             'FragmentPath': str(UNITS / unit) if (UNITS / unit).is_file() else '', 'DropInPaths': ' '.join(map(str, files(unit)[1:])),
             'ExecStart': f"{{ path={argv.split()[0]} ; argv[]={' '.join(argv.split())} ; ignore_errors=no ; start_time=[n/a] ; pid=0 }}" if argv else ''}
    for name in (o.split('=', 1)[1] for o in options if o.startswith('--property=')):
        print(f'{name}={known[name]}')
else:
    sys.exit('fake systemctl: ' + action)
