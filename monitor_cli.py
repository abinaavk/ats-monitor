"""Command line for a Monitor in control mode (global-only).

    MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3 python3 monitor_cli.py init --name "My Monitor"
    ... monitor_cli.py join-code [--minutes 30] [--name NAME]   a one-time code for "server join" on a new server
    ... monitor_cli.py servers                                   the paired servers and how each is connected
    ... monitor_cli.py migrate --from /etc/ats/cluster.sqlite3   copy the old primary Local's registry (servers,
                                                                 webhook mappings, mutes, alert settings); the old file
                                                                 is only read
    ... monitor_cli.py control                                   the background work: fleet watcher, alerts and
                                                                 daily registry backups (run as its own service)

    ... monitor_cli.py backups                                   the daily registry backups and the copies on other servers
    ... monitor_cli.py restore --input FILE                      put one back (a safety copy is made first); then restart
    ... monitor_cli.py backup-fetch --name SERVER --output FILE  bring an encrypted copy back from a server

Every command uses the registry named by MONITOR_CONTROL_DB (or --db).
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

SKIP_KV = {'monitor', 'converted_from_local'}


def _store(path):
    os.environ['MONITOR_CONTROL_DB'] = path
    os.environ['ATS_CLUSTER_DB'] = path
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'control'))
    import ats_cluster
    return ats_cluster, ats_cluster.Store(path)


def _last_pushes(results, routes):
    """{repository: {branch, commit}} of the newest push the old Local took for each mapping, from its records of the last 30 days.
    With it, a push that gets lost during the move is recognised as missed (control/ats_catchup.py)."""
    branches, out = {r['repository'].lower(): r['branch'] for r in routes}, {}
    for text in results:
        try:
            data = json.loads(text)
            repository, commit = data['route']['repository'].lower(), data['payload']['after']
            if data['payload']['ref'] == 'refs/heads/' + branches[repository] and isinstance(commit, str):
                out[repository] = {'branch': branches[repository], 'commit': commit}
        except (ValueError, TypeError, KeyError):
            continue
    return out


def migrate(store, source, merge=False):
    """Copy the old Local registry into this Monitor's registry. Returns counts. The source file is opened read-only."""
    node = store.node()
    if not node or node['role'] != 'monitor':
        raise ValueError('Run "init" first: this registry is not a Monitor registry')
    if not merge and store.servers():
        raise ValueError('This Monitor already has servers; add --merge to copy into it anyway')
    src = sqlite3.connect(f'file:{Path(source).resolve()}?mode=ro', uri=True)
    src.row_factory = sqlite3.Row
    try:
        old_node = src.execute('SELECT * FROM node').fetchone()
        if not old_node or old_node['role'] != 'local':
            raise ValueError('The source is not the registry of a primary Local ATS')
        servers = [dict(r) for r in src.execute('SELECT * FROM servers')]
        routes = [dict(r) for r in src.execute('SELECT * FROM routes')]
        kv = [dict(r) for r in src.execute('SELECT key,value FROM kv')] if src.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='kv'").fetchone() else []
        pushed = [r[0] for r in src.execute("SELECT result FROM seen WHERE scope='webhook' AND result IS NOT NULL ORDER BY created")] if src.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='seen'").fetchone() else []
    finally:
        src.close()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        for s in servers:
            if s['local']:
                # The old Local itself: it keeps its ID when converted, and joins with a code; until then it waits here
                # unpaired so its webhook mappings and mutes keep pointing at it.
                db.execute('INSERT INTO servers(id,name,domain,secret,connected,local) VALUES(?,?,NULL,NULL,1,0) '
                           'ON CONFLICT(id) DO NOTHING', (s['id'], s['name']))
            else:
                db.execute('INSERT INTO servers(id,name,domain,secret,connected,local,revision,revocation_pending) VALUES(?,?,?,?,?,0,?,?) '
                           'ON CONFLICT(id) DO UPDATE SET name=excluded.name,domain=excluded.domain,secret=excluded.secret,'
                           'connected=excluded.connected,revocation_pending=excluded.revocation_pending',
                           (s['id'], s['name'], s['domain'], s['secret'], s['connected'], s.get('revision') or 0, s.get('revocation_pending') or 0))
        for r in routes:
            db.execute('INSERT OR REPLACE INTO routes(repository,server_id,service,branch,secret) VALUES(?,?,?,?,?)',
                       (r['repository'], r['server_id'], r['service'], r['branch'], r['secret']))
        copied = 0
        for item in kv:
            if item['key'] in SKIP_KV:
                continue
            db.execute('INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (item['key'], item['value']))
            copied += 1
        db.execute('INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   ('push_heads', json.dumps(_last_pushes(pushed, routes))))
        if old_node['webhook']:
            db.execute('UPDATE node SET webhook=?', (old_node['webhook'],))          # its webhooks keep calling that address: docs/docker.md
        db.execute('INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   ('migrated_from', json.dumps({'path': str(source), 'local_id': old_node['id'], 'at': int(time.time())})))
    return {'servers': sum(1 for s in servers if not s['local']), 'local': old_node['name'], 'routes': len(routes), 'settings': copied}


async def heartbeat(path, interval=20):
    """Touch a file while this process's work loop moves, for a container's health check. Nothing without a path."""
    while path:
        try:
            Path(path).touch()
        except OSError:
            pass
        await asyncio.sleep(interval)


async def control(store):
    import ats_catchup
    import ats_fleet
    import ats_routing
    import hooks_runtime
    import balance
    import central_backups
    import copies
    import moves
    import deploy_checks
    import outside_check
    import visits
    import error_alerts
    hooks_runtime.checks = deploy_checks        # a push waits for its checks at GitHub
    await asyncio.gather(heartbeat(os.environ.get('MONITOR_HEARTBEAT')), ats_fleet.worker(store), ats_fleet.backup_worker(store), ats_routing.worker(hooks_runtime),
                         ats_catchup.worker(hooks_runtime), central_backups.worker(), balance.worker(), moves.worker(), copies.worker(), outside_check.worker(store), visits.worker(store), error_alerts.worker(store))


def registry_backups(store, args, parser):
    import getpass
    import ats_registry_backup as backups
    if args.action == 'backups':
        for item in backups.listing(store):
            print(f"{backups.directory(store) / item['name']}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(item['at']))}  {item['size']} bytes  {'encrypted' if item['encrypted'] else 'plain'}")
        for copy in backups.offsite_status(store).values():
            print(f"copy on {copy.get('server')}: " + (str(copy.get('name')) if copy.get('ok') else 'last attempt failed: ' + str(copy.get('error'))))
    elif args.action == 'backup-fetch':
        found = next((s for s in store.servers() if s['name'].lower() == (args.name or '').lower()), None)
        if not found or not args.output:
            parser.error('backup-fetch needs --name SERVER (see: servers) and --output FILE')
        got = backups.fetch_offsite(store, store.server(found['id']), None, args.output)
        print(f"Fetched {got['name']} to {got['path']}. It is still encrypted: put it back with  restore --input {got['path']}")
    else:
        if not args.input:
            parser.error('restore needs --input FILE (see: backups)')
        key = getpass.getpass('Passphrase of this backup: ') if Path(args.input).is_file() and backups.is_encrypted(args.input) else None
        about = backups.describe(args.input, key)
        print(f"Backup of {about['name']}, {len(about['servers'])} server(s), made {time.strftime('%Y-%m-%d %H:%M', time.localtime(about['at']))}.")
        if not args.yes and (not sys.stdin.isatty() or input('Replace this Monitor\'s registry with it? A safety copy is made first. [yes/NO] ') != 'yes'):
            raise ValueError('Nothing was changed. Run again with --yes to restore.')
        done = backups.restore(store, args.input, key, force=args.force)
        print(f"Restored. The registry from before is in {done['safety_copy']}. Restart the Monitor now.")


def main(argv=None):
    parser = argparse.ArgumentParser(description='ATS Monitor control commands (global-only mode)')
    parser.add_argument('action', choices=['init', 'join-code', 'servers', 'migrate', 'backups', 'restore', 'backup-fetch', 'control'])
    parser.add_argument('--input', help='restore: the backup file')
    parser.add_argument('--output', help='backup-fetch: where to write the copy')
    parser.add_argument('--yes', action='store_true', help='restore: do not ask')
    parser.add_argument('--force', action='store_true', help='restore: also a backup of another Monitor')
    parser.add_argument('--db', default=os.environ.get('MONITOR_CONTROL_DB'))
    parser.add_argument('--name')
    parser.add_argument('--minutes', type=int, default=30)
    parser.add_argument('--from', dest='source')
    parser.add_argument('--merge', action='store_true')
    parser.add_argument('--url', default=os.environ.get('MONITOR_PUBLIC_URL'), help='join-code: this Monitor\'s public HTTPS address')
    args = parser.parse_args(argv)
    if not args.db:
        parser.error('Set MONITOR_CONTROL_DB (or --db) to this Monitor\'s private registry file')
    cluster, store = _store(args.db)
    try:
        if args.action == 'init':
            node = store.configure_monitor(args.name or (store.node() or {}).get('name') or 'Monitor')
            print(f"Monitor registry ready: {node['name']} (ID {node['id']}) at {args.db}")
        elif args.action == 'join-code':
            code, expires = store.make_join_code(args.minutes, args.name)
            url = args.url or 'https://YOUR-MONITOR'
            print(f"Join code {code}, works once, until {time.strftime('%H:%M', time.localtime(expires))}. On the new server run:\n"
                  f"  sudo python3 app.py server join --monitor {url} --code {code}")
        elif args.action == 'servers':
            now = time.time()
            for s in store.servers():
                seen, _ = store.agent_seen(s['id'])
                how = 'outbound' if seen and now - seen < cluster.AGENT_FRESH else ('inbound ' + s['domain'] if s['domain'] else 'not connected')
                print(f"{s['name']:<24} {s['id']}  {'paired' if s['paired'] else 'waiting to join':<16} {how}")
        elif args.action == 'migrate':
            if not args.source:
                parser.error('migrate needs --from PATH (the old Local\'s cluster.sqlite3)')
            result = migrate(store, args.source, args.merge)
            print(f"Copied {result['servers']} servers, {result['routes']} webhook mappings and {result['settings']} settings. "
                  f"{result['local']} waits to join: convert it with \"server convert-to-global\" and join it with a code.")
        elif args.action in ('backups', 'restore', 'backup-fetch'):
            registry_backups(store, args, parser)
        else:
            asyncio.run(control(store))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print('Monitor command failed: ' + str(exc), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
