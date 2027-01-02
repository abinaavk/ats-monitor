"""A Monitor that is in use, for the page tests and the pictures: two servers, 31 services with names and addresses as long as real ones are, and an
answer for every page, every part of Settings and every tab of a service. Nothing in here is real.

`control=False` is a Monitor that runs as a service on one of its servers, `control=True` one in control mode (docs/docker.md): the first has no balancing,
copies, moves, central backups, held pushes or outside check, and its server answers 409 for them as the real one does.
"""
import re, time
from datetime import datetime, timedelta, timezone

GB, DAY = 1024 ** 3, 86400
ago = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')
iso = lambda ts: time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))
hexes = lambda n, size=40: (format(0x9e3779b97f4a7c15 * (n + 3) ** 3, 'x') * 4)[:size]

NAMES = ['allotment-waiting-list', 'annual-report-2026', 'bakery-orders', 'bell-ringers-rota', 'book-club-archive', 'camera-wall', 'chess-ladder', 'community-hall-bookings', 'cycle-route-planner', 'docs', 'garden-sensor-dashboard',
         'gym-log', 'harvest-festival-programme', 'invoice-generator', 'kitchen-inventory', 'library-catalogue-search', 'link-shortener', 'maps-tileserver', 'neighbourhood-newsletter', 'notes', 'old-photographs-viewer', 'orders-staging',
         'parcel-tracker', 'poll', 'quiz-night-scoreboard', 'radio-archive', 'recipe-collection', 'shop', 'status-page', 'tool-lending-library', 'weather-station']
RUNTIMES = ['python', 'python', 'node', 'static', 'docker', 'python', 'compose', 'python', 'next']
BRANCHES = ['main', 'main', 'main', 'production', 'main', 'feature/accessible-checkout-form']
STOPPED, FAILED = {'radio-archive'}, {'orders-staging'}
DOMAINS = {'docs': 'documentation.example.com', 'poll': 'vote.example.org', 'annual-report-2026': 'annual-report-2026.preview.example.com', 'shop': 'shop.example.com'}
OWNERS = ['example', 'example', 'riverside-community-trust']


def service(i, name):
    runtime = RUNTIMES[i % len(RUNTIMES)]; down = name in STOPPED | FAILED
    return {'name': name, 'status': 'failed' if name in FAILED else 'inactive' if down else 'active', 'healthy': not down, 'runtime': runtime, 'port': 8000 + i, 'domain': DOMAINS.get(name, name + '.example.com'),
            'repo_url': f'https://github.com/{OWNERS[i % 3]}/{name}.git', 'branch': BRANCHES[i % len(BRANCHES)], 'workers': None if runtime in ('static', 'docker') else 2 + i % 3, 'max_memory_mb': 256 if runtime == 'static' else 512, 'cpu_quota': 100 if i % 4 else 200,
            'auto_update': i % 5 != 3, 'last_deploy': {'status': 'failed' if name in FAILED else 'success', 'timestamp': ago(3 + i * 17), 'duration_seconds': 14 + i * 3, 'commit': hexes(i, 7)}, 'webhook_configured': i % 7 != 4, 'can': None}


SERVICES = [service(i, n) for i, n in enumerate(NAMES)]
LIVE = [s for s in SERVICES if s['status'] == 'active']
OVERVIEW = {'cloudflare': True, 'dns': True, 'internet': True, 'cores': 4, 'cpu': 12.4, 'load': [0.8, 0.9, 0.7], 'cpu_temp': {'celsius': 52.0, 'high': 95.0}, 'uptime': '12d 4h', 'timestamp': '18:57:11', 'mounts': [], 'smart': [{'device': 'sda', 'model': 'Crucial BX500', 'healthy': True}],
            'ram': {'pct': 61.2, 'total': 15.6, 'used': 9.5}, 'swap': {'pct': 91.4, 'total': 4096, 'used': 3744}, 'tunnels': [{'name': 'home-tunnel', 'active': True}], 'db_exists': True, 'db_integrity': True, 'db_status': 'ok', 'db_path': '/srv/ats/home/ats.db',
            'db_stats': {'backups': 88, 'deployments': 412, 'metrics_history': 44600, 'services': len(SERVICES)}, 'disk_root': {'path': '/', 'pct': 41.0, 'total': 238.0, 'used': 97.6}, 'disk_storage': {'path': '/mnt/storage', 'pct': 78.3, 'total': 916.0, 'used': 717.0},
            'disks': [{'path': '/', 'pct': 41.0, 'total': 238.0, 'used': 97.6}, {'path': '/mnt/storage', 'pct': 78.3, 'total': 916.0, 'used': 717.0}, {'path': '/boot/efi', 'pct': 6.1, 'total': 0.5, 'used': 0.03}], 'online': len(LIVE), 'total': len(SERVICES),
            'services': [{'name': s['name'], 'domain': s['domain'], 'port': s['port'], 'runtime': s['runtime'], 'state': s['status'], 'status': 'online' if s['status'] == 'active' else 'offline'} for s in SERVICES]}
HOST = {'main_domain': 'example.com', 'domains': ['example.com', 'example.org'], 'storage_root': '/mnt/storage/ats', 'service_user': 'ats', 'ats_home': '/opt/ats', 'cloudflare_config': '/etc/cloudflared/config.yml', 'cloudflared_service': 'cloudflared',
        'defaults': {'runtime': 'python', 'branch': 'main', 'workers': 2, 'max_memory_mb': 512, 'cpu_quota': 100, 'container_port': 8080}, 'gdrive': {'remote': 'gdrive:ats', 'retention_days': 14}, 'webhook': {'domain': 'webhook.example.com', 'port': 5010}}
TOOLS = {n: {'ok': bool(v), 'version': v} for n, v in (('git', '2.43.0'), ('cloudflared', '2026.11.1'), ('node', '22.11.0'), ('rclone', '1.68.2'), ('docker-compose', None), ('docker', '27.3.1'))}
STATS = {'global': {'total_deployments': 412, 'deployment_success_rate': 97, 'total_backups': 88}, 'services': [{'name': s['name'], 'live': s in LIVE, 'sampled_at': ago(0), 'trend': [1, 2], 'current_metrics': {'cpu': round(0.3 + i * 1.7 % 9, 1), 'ram_mb': 48 + i * 37 % 420}} for i, s in enumerate(SERVICES)]}
LIMITS = {'workers': [1, 16], 'max_memory_mb': [64, 8192], 'cpu_quota': [5, 400]}


def detail(s):
    i, n = SERVICES.index(s), s['name']
    return dict(s, path='/mnt/storage/ats/' + n, created_at=ago(900 + i * 40), env={'DATABASE_URL': 'postgres://…', 'SECRET_KEY': '…', 'MAIL_FROM': 'hello@example.com'}, git={'commit': hexes(i, 7), 'branch': s['branch'], 'subject': 'Make the buttons bigger on a phone', 'dirty': False, 'behind': 0, 'ahead': 0},
                cloudflare={'route_present': True, 'correct': True}, backups={'count': 3, 'last': ago(20)}, database={'mode': 'local', 'path': f'/mnt/storage/ats/{n}/data'}, defaults=HOST['defaults'], limits=LIMITS, start_command='gunicorn app:app', start_command_custom=None, build_command=None,
                webhook={'secret_set': True}, unit_file=f'[Unit]\nDescription={n}\nAfter=network.target\n\n[Service]\nExecStart=/mnt/storage/ats/{n}/.venv/bin/gunicorn app:app\nRestart=always')


def backups(name=None):
    rows = [{'id': n, 'service_name': s['name'], 'filename': f"{s['name']}_202612{31 - n % 3}_023000.zip", 'location': 'gdrive' if n % 3 == 2 else 'local', 'size_bytes': 4_200_000 * (n % 7 + 1), 'timestamp': ago(9 + 24 * (n % 3)), 'encrypted': n % 3 == 2}
            for n, s in enumerate([s for s in SERVICES for _ in range(3)], 1)]
    return [r for r in rows if not name or r['service_name'] == name]


def operations(name=None):
    now = time.time()
    samples = [{'at': now - 60 * m, 'cpu_percent': 3 + (m * 7) % 11, 'memory_mb': 180 + (m * 13) % 60, 'status': 'active', 'health_ok': True, 'latency_ms': 38 + m % 9} for m in range(90, 0, -1)]
    alert = {'id': 4, 'name': 'orders-staging', 'kind': 'service down', 'active': True, 'acknowledged': False, 'message': 'orders-staging has failed 3 health checks in a row: HTTP 502', 'last_seen': now - 1200}
    events = [{'event': 'push', 'result': 'updated', 'signature': 'valid', 'ref': 'refs/heads/main', 'commit': hexes(1), 'message': 'Service restarted', 'timestamp': ago(3)}]
    act = [{'action': a, 'target': t, 'user': 'Administrator', 'timestamp': ago(2 + i * 5)} for i, (a, t) in enumerate((('SERVICE_RESTART', 'shop'), ('BACKUP_CREATED', 'library-catalogue-search'), ('ENV_UPDATED', 'community-hall-bookings')))]
    return {'samples': samples, 'deployments': [{'id': n, 'action': 'update', 'commit_sha': hexes(n), 'before_sha': hexes(n + 1), 'status': 'failed' if n == 3 else 'success', 'started': now - 30000 * n, 'branch': 'main', 'error': 'npm run build ended with code 1' if n == 3 else None, 'can_rollback': n > 1} for n in range(1, 5)],
            'alerts': [alert] if name in (None, 'orders-staging') else [], 'activity': act, 'webhook_events': events, 'schedule': {}, 'current_commit': hexes(1, 12), 'collector': {'at': now - 30, 'stale': False, 'errors': []},
            'health': {'observations': 1440, 'failure_streak': 0, 'observed_availability_pct': 99.93}, 'config': {'health_enabled': True, 'health_path': '/health', 'expected_status': 200, 'timeout_seconds': 3, 'failure_threshold': 3, 'backup_enabled': False, 'interval_hours': 24, 'retain_count': 7, 'nightly': True}}


def log():
    now, rows = time.time(), []
    def row(op, actor, target, state='ok', via='web', ms=None, kind='person', **detail): rows.append({'id': 900 - len(rows), 'at': now - 40 - len(rows) * 95, 'op': op, 'actor': actor, 'actor_kind': kind, 'target': target, 'state': state, 'via': via, 'ms': ms, 'code': 'failed' if state == 'failed' else None,
                                                                                                   'error': 'npm run build ended with code 1' if state == 'failed' else None, 'detail': detail, 'repeats': 0})
    for k in range(4):
        for _ in range(4):
            row('TERMINAL_ENDED', 'Administrator', 'SYSTEM', 'event', 'terminal', kind='person', seconds=32, user='ats'); row('monitor.term.close', 'Monitor', 'SYSTEM', via='monitor', ms=2, kind='system')
        row('service.update', 'GitHub', NAMES[k * 3], via='webhook', ms=41200, kind='system', commit=hexes(k, 7), branch='main'); row('backup.create', 'ATS', NAMES[k * 5 + 1], via='schedule', ms=2300, kind='system', size=4_200_000)
        row('service.action', 'Administrator', 'library-catalogue-search', ms=812, action='restart'); row('service.update', 'GitHub', 'orders-staging', 'failed' if k == 1 else 'ok', 'webhook', 18800, 'system', commit=hexes(k + 9, 7), branch='main')
    return {'entries': rows, 'more': False, 'oldest': now - 30 * DAY, 'total': len(rows), 'settings': {'keep_days': 90, 'keep_rows': 100000}}


def databases():
    now = time.time()
    def one(name, size, services, public=False, used=()): return {'id': name, 'name': name, 'pg': name.replace('-', '_') + '_ab12', 'created': now - DAY * 90, 'public': public, 'web': 'https://database.example.com/' + name, 'limits': {'seconds': 10, 'rows': 1000}, 'size': size, 'last_backup': now - 3600 * 9,
        'secrets': {'write': {'hint': 'x9Kd', 'created': now - DAY * 20}, 'read': None}, 'services': [{'name': s, 'access': 'write', 'variable': 'DATABASE_URL', 'web': False} for s in services], 'used_by': list(used)}
    def svc(s, kind, label, **more): return dict({'service': s, 'kind': kind, 'label': label, 'engine': 'sqlite', 'files': [], 'server': None, 'database': None, 'confirmed': False, 'evidence': None, 'found': None, 'move': None, 'checked': now, 'folder': '/mnt/storage/ats/database/' + s, 'own_backup': True, 'last_backup': ago(20), 'note': None}, **more)
    named = [('library-catalogue', 'library-catalogue-search'), ('community-hall-bookings', 'community-hall-bookings'), ('shop-orders', 'shop'), ('newsletter-subscribers', 'neighbourhood-newsletter')]
    return {'engine': {'ready': True, 'running': True, 'version': '16.4', 'error': None, 'installed': True, 'can_install': True, 'port': 5433, 'data': '/mnt/storage/ats-postgres/16', 'host': 'database.example.com', 'tunnel': None, 'suggested_host': 'database.example.com', 'gateway': True, 'drive': True,
                       'rewind': {'on': False, 'days': 7, 'gigabytes': 10, 'limits': {'days': [1, 30], 'gigabytes': [1, 1000]}, 'used': 0, 'free': 92 * GB, 'windows': [], 'problem': None}},
            'databases': [one(d, 8_400_000 * (i + 1) ** 2, [s], i == 1, [{'server': 'Raspberry Pi in the shed', 'service': 'weather-station'}] if i == 1 else ()) for i, (d, s) in enumerate(named)],
            'services': [svc(s, 'managed', 'A database ATS manages', database=d, confirmed=True, engine='postgres') for d, s in named] + [svc('recipe-collection', 'code', "Files in the app's own folder", files=['instance/recipes.db'], evidence='recipes.db is in the app folder and changes', move='code'),
                         svc('notes', 'folder', "Files in ATS's database folder", files=['notes.db'], evidence='notes.db is in its database folder', move='ready'), svc('status-page', 'none', 'Keeps no data', evidence='No database file or address was found')]}


def tunnels(): return {'tunnels': [{'id': 't1', 'name': 'home-tunnel', 'default': True, 'active': True, 'service': 'cloudflared', 'config_path': '/etc/cloudflared/config.yml', 'services': [s['name'] for s in SERVICES], 'hostnames': len(SERVICES), 'account': {'id': 'a1', 'label': 'example.com'}, 'shared': False, 'managed': True, 'connections': 4, 'routes': [s['domain'] for s in SERVICES], 'created_by_ats': True}],
                       'accounts': [{'id': 'a1', 'label': 'example.com', 'zones': ['example.com', 'example.org'], 'tunnels': 1}], 'default': 't1', 'setup_needed': False, 'cloudflared': True}


CLOUDFLARE = {'service': 'cloudflared', 'active': True, 'config_path': '/etc/cloudflared/config.yml', 'missing': [], 'orphans': ['old-blog.example.com'], 'routes': [{'hostname': s['domain'], 'service': f"http://localhost:{s['port']}", 'owner': s['name'], 'ok': True} for s in SERVICES] +
              [{'hostname': 'webhook.example.com', 'service': 'http://localhost:5010', 'owner': None, 'ok': True}, {'hostname': '*', 'service': 'http_status:404', 'owner': None, 'ok': True}]}
PACKAGES = [{'name': 'libssl3t64', 'from': '3.0.13-0ubuntu3.4', 'to': '3.0.13-0ubuntu3.6', 'security': True}, {'name': 'linux-image-6.8.0-52-generic', 'from': None, 'to': '6.8.0-52.53', 'security': True}, {'name': 'docker-ce', 'from': '5:27.3.1-1~ubuntu.24.04~noble', 'to': '5:27.4.0-1~ubuntu.24.04~noble', 'security': False}]
APPS = [('navidrome', 'Navidrome', 'Films and music'), ('linkding', 'linkding', 'Notes and reading'), ('memos', 'Memos', 'Notes and reading'), ('it-tools', 'IT Tools', 'Tools'), ('jellyfin', 'Jellyfin', 'Films and music'), ('vaultwarden', 'Vaultwarden', 'Passwords and files')]


def manage(path, query):
    """GET /api/manage/…"""
    now = time.time()
    if path == '/services': return {'services': SERVICES}
    if path == '/jobs': return {'jobs': []}
    if path == '/settings': return HOST
    if path == '/dependencies': return {'dependencies': dict(TOOLS, docker_access={'ok': True}), 'docker': {'available': True, 'access': True, 'version': '27.3.1'}}
    if path == '/operations': return operations()
    if path == '/log': return log()
    if path == '/databases': return databases()
    if path.startswith('/databases/backups'): return {'backups': [{'id': n, 'name': d['name'], 'filename': f"{d['name']}_2026123{n % 2}_023000_ab12.dump", 'location': 'local', 'size': 412_000 * n, 'reason': 'nightly', 'created': now - DAY * (n % 2) - 32400, 'database_id': d['name'], 'exists': True} for n, d in enumerate(databases()['databases'] * 2, 1)]}
    if path == '/tunnels': return tunnels()
    if path == '/cloudflare': return CLOUDFLARE
    if path == '/cloudflare/dns': return {'configured': True, 'target': hexes(1, 32) + '.cfargotunnel.com', 'target_error': None}
    if path == '/linux/updates': return {'supported': True, 'at': now - 600, 'problem': None, 'packages': PACKAGES, 'held': [], 'left': [], 'marked': True, 'by_itself': False, 'since': now - 4 * DAY, 'touches': [{'name': 'Docker', 'what': 'all 7 running containers stop and start again'}], 'touches_security': [], 'restart': None, 'stale': [], 'last': None}
    if path == '/soon': return {'on': True, 'problem': None, 'install': None, 'down': ['orders-staging'], 'sites': len(SERVICES)}
    if path == '/docker/space': return {'on': True, 'days': 7, 'limits': [1, 90], 'full': 85, 'available': True, 'services': 6, 'last': {'at': now - 32400, 'bytes': int(3.1 * GB), 'images': 2, 'cache': 31, 'why': 'nightly'}, 'disk': {'total': 234 * GB, 'used': 166 * GB, 'percent': 71}, 'images': {'count': 23, 'bytes': int(18.2 * GB)},
                                        'cache': {'bytes': int(14.1 * GB), 'ats': int(9.6 * GB), 'other': int(4.5 * GB)}, 'clear': {'bytes': int(6.4 * GB), 'images': 3, 'cache': 40, 'cache_bytes': 5 * GB}}
    if path == '/store/apps': return {'apps': [{'id': i, 'name': n, 'kind': k, 'what': f'What {n} is for, in one sentence that runs on for a while.', 'site': 'https://example.com', 'memory': 512, 'download': 91, 'first': 'admin', 'then': [], 'apps': '', 'folders': [], 'open': [], 'fits': True, 'installed': []} for i, n, k in APPS], 'problem': None, 'install': None}
    name = (re.search(r'name=([\w.-]+)', query) or [None, None])[1]
    if path == '/backups': return {'backups': backups(name)}
    if path == '/backups/tests':
        said = lambda ok, where='local': {'state': 'passed' if ok else 'failed', 'message': '14 files and 2 databases with 1,204 rows came back' if ok else 'data/orders.db does not open: database disk image is malformed', 'at': now - 18000, 'location': where}
        return {'settings': {'every': 'day'}, 'key': 'bb22', 'tests': [{'kind': 'service', 'name': s['name'], 'newest': {'id': 7, 'filename': s['name'] + '_20261231_023000.zip', 'at': now - 32400}, 'local': said(s['name'] != 'orders-staging'), 'gdrive': said(True, 'gdrive') if i % 3 else None} for i, s in enumerate(SERVICES) if not name or s['name'] == name]}
    m = re.fullmatch(r'/services/([^/?]+)(/.*)?', path); s = m and next((s for s in SERVICES if s['name'] == m[1]), None)
    if not s: return None
    part, i = m[2] or '', SERVICES.index(s)
    if not part: return detail(s)
    if part == '/status': return {'text': f"● {s['name']}.service - {s['name']}\n     Loaded: loaded (/etc/systemd/system/{s['name']}.service; enabled)\n     Active: active (running) since Thu 2026-12-31 02:11:04 UTC; 2 days ago\n   Main PID: {2100 + i} (gunicorn)\n      Tasks: 5 (limit: 18912)\n     Memory: 184.2M"}
    if part == '/resources': return {'cpu_pct': 3.4, 'mem_mb': 184.2, 'mem_limit_mb': s['max_memory_mb'], 'uptime_s': 183000, 'pids': 5, 'limits': {'cpu_quota': s['cpu_quota'], 'workers': s['workers']}}
    if part == '/operations': return operations(s['name'])
    if part == '/logs': return {'lines': [f'2027-01-02 18:{m:02d}:11 +0530 [{2100 + i}] [INFO] "GET /catalogue/search?q=rivers+and+canals&page={m} HTTP/1.1" 200 4821 "-" "Mozilla/5.0"' for m in range(59)], 'sources': [{'id': 'journal', 'label': 'Service', 'exists': True, 'size_bytes': 48211}, {'id': 'stdout', 'label': 'Output', 'exists': True, 'size_bytes': 91044},
                                          {'id': 'stderr', 'label': 'Errors', 'exists': True, 'size_bytes': 1290}, {'id': 'access', 'label': 'Access', 'exists': True, 'size_bytes': 2_400_000}], 'source': 'journal', 'truncated': False}
    if part == '/webhook': return {'service': {'branch': s['branch'], 'auto_update': s['auto_update'], 'url': 'https://webhook.example.com/webhook', 'secret': hexes(5), 'secret_in_sync': True, 'mapped': True, 'mapped_repository': f"{OWNERS[i % 3]}/{s['name']}", 'last_events': [{'timestamp': ago(3 + 30 * n), 'event': 'push', 'ref': 'refs/heads/' + s['branch'],
                                               'commit': hexes(n), 'result': 'failed' if n == 2 else 'updated', 'message': 'npm run build ended with code 1' if n == 2 else 'Updated and restarted in 21 s'} for n in range(6)]}, 'listener': {'active': True, 'bind': '127.0.0.1', 'port': 5010, 'route_present': False}}
    if part == '/private': return {'name': s['name'], 'domain': s['domain'], 'on': True, 'people': ['Asha', 'Ben'], 'open': ['/api/webhook'], 'since': now - 9 * DAY, 'problem': None, 'other_ways': [], 'can': True, 'sign_out': '/.ats-gate/out'}
    if part == '/background':
        job = lambda name, kind, command, **more: dict({'name': name, 'kind': kind, 'command': command, 'enabled': True, 'state': 'running' if kind == 'worker' else 'waiting', 'code': None, 'restarts': 0, 'memory_mb': 61, 'schedule': '30 2 * * *', 'timezone': 'Asia/Calcutta', 'next_run': now + 27000, 'runs': []}, **more)
        runs = [{'status': 'failed' if n == 2 else 'ok', 'started': now - DAY * n - 9000, 'finished': now - DAY * n - 8900, 'code': 1 if n == 2 else 0, 'note': '', 'how': 'schedule'} for n in range(1, 5)]
        return {'jobs': [job('mail-queue', 'worker', 'python worker.py --queue mail --concurrency 2'), job('send-reminders', 'task', 'python manage.py send_reminders --before 24h', runs=runs)], 'limit': 10, 'runtime': s['runtime'], 'active': True, 'elsewhere': None}
    if part == '/tests': return {'copies': [{'name': s['name'] + '-test-accessible-checkout', 'ref': 'feature/accessible-checkout-form', 'pull': None, 'state': 'ready', 'running': True, 'commit': hexes(8, 7), 'subject': 'Labels for every field of the checkout', 'data': 'copy', 'created': now - 9000, 'expires': now + 5 * DAY, 'left_out': ['mail-queue'], 'problem': None,
                                            'url': f"https://{s['name']}-accessible-checkout-form.example.com"}], 'most': 3, 'copy_of': None}
    return {}


DONE = [('terminal_opened', 'Home server'), ('terminal_closed', 'Home server · open for 12 min 4 s'), ('service.restart', ''), ('service.config', 'branch: main to production'), ('service.update', 'commit 4d41166'), ('backup.create', 'library-catalogue-search_20270102_023000.zip'),
        ('password_login', ''), ('service.webhook', 'push to main'), ('alerts.settings', 'ntfy turned on')]


def monitor_log(at=None):
    """Activity, Full log: what people, keys and apps did through the Monitor."""
    now = time.time(); rows = []
    for n in range(60):
        action, detail = DONE[n % 2] if n < 12 or 30 < n < 38 else DONE[2 + n % 7]; on = NAMES[n % 31] if action.startswith(('service', 'backup')) else ''; failed = n in (17, 26)
        rows.append({'id': 900 - n, 'at': now - 900 * n * (1 + n / 12), 'action': action, 'detail': detail, 'target': on, 'server': 'Home server' if on else '', 'actor': ('Asha', 'Ben')[n % 7 == 3], 'actor_kind': 'key' if n % 9 == 8 else 'person', 'device': 'Firefox on Linux', 'via': 'api' if n % 9 == 8 else '',
                     'outcome': 'failed' if failed else 'ok', 'ms': 41 + n * 37, 'error': 'The service did not answer on its port within 30 seconds' if failed else '', 'ip': '192.0.2.14', 'status': 500 if failed else 200, 'job_id': ''})
    return {'entries': rows, 'more': True, 'next': 840, 'total': 4210, 'oldest': now - 200 * DAY, 'settings': {'keep_days': 365, 'keep_rows': 100000}}


def audit():
    kinds = [('UPDATE', {'commit': '4d41166', 'duration': '21 s'}), ('BACKUP_CREATED', {'file': 'nightly', 'size': '48 MB'}), ('WEBHOOK_UPDATE', {'branch': 'main'}), ('CONFIG_UPDATE', {'changed': ['branch', 'port']}), ('DEPLOY_FAILED', {'error': 'npm run build ended with code 1'}), ('RESTART', {}), ('SETTINGS_UPDATE', {'changed': 'domains'})]
    return {'entries': [{'timestamp': ago(1 + n * 2.3), 'action': kinds[n % 7][0], 'target': 'SYSTEM' if n % 7 == 6 else NAMES[n % 31], 'user': 'ats', 'metadata': kinds[n % 7][1], 'details': ''} for n in range(48)]}


def server_log(kind):
    lines = [f"2027-01-02 {h:02d}:{m:02d}:09,113 {'ERROR' if (h * m) % 41 == 40 else 'WARNING' if (h + m) % 17 == 0 else 'INFO'} {NAMES[(h * 7 + m) % 31]}: {'health check answered 200 in 41 ms' if m % 2 else 'update from main finished, 3 workers restarted'}" for h in range(4, 9) for m in range(0, 60, 2)]
    return {'type': kind, 'lines': lines}


def raw_table(name):
    cols = {'deployments': ['id', 'service_name', 'status', 'timestamp', 'duration_seconds', 'commit_sha', 'error_message'], 'backups': ['id', 'service_name', 'filename', 'location', 'size_bytes', 'timestamp']}.get(name, ['id', 'name', 'domain', 'port', 'runtime', 'branch', 'workers', 'created_at'])
    made = lambda i, c: {'id': 500 - i, 'service_name': NAMES[i % 31], 'name': NAMES[i % 31], 'status': 'failed' if i == 4 else 'success', 'timestamp': ago(3 + i * 5), 'created_at': ago(900 + i), 'duration_seconds': 14.2 + i, 'commit_sha': hexes(i, 7), 'error_message': 'npm run build ended with code 1' if i == 4 else None,
                         'filename': NAMES[i % 31] + '_20270102_023000.zip', 'location': 'local', 'size_bytes': 4_100_000 * (i + 1), 'domain': SERVICES[i % 31]['domain'], 'port': 8000 + i, 'runtime': 'python', 'branch': 'main', 'workers': 3}[c]
    return {'table': name, 'columns': cols, 'rows': [{c: made(i, c) for c in cols} for i in range(31)], 'total': 412, 'counts': {'deployments': 412, 'services': 31, 'backups': 88}}


def visits():
    now = int(time.time()); starts = [now - (6 - i) * DAY for i in range(7)]
    bars = lambda i: [[(i * 31 + d * 17) % 190 + 6, (i * 131 + d * 77) % 1900 + 60, (d * i) % 13, 3 if i == 21 and d > 4 else 0] for d in range(7)]
    return {'range': 'week', 'starts': starts, 'since': now - 90 * DAY, 'source': {'connected': True, 'permission': 'Zone > Analytics > Read', 'errors': [], 'error': None, 'outside': [], 'at': now - 500},
            'sites': [{'host': s['domain'], 'service': s['name'], 'server': 'HOME', 'server_name': 'Home server', 'bars': bars(i)} for i, s in enumerate(SERVICES)]}


def ai():
    now = time.time(); day = lambda back: time.strftime('%Y-%m-%d', time.localtime(now - back * DAY))
    titles = ['Bigger buttons for the community hall bookings', 'Why does the newsletter job end after a minute', 'Move the library search to PostgreSQL', 'Read the parcel tracker logs', 'Accessible checkout form', 'Plan the harvest festival programme page']
    def session(n, status):
        t = titles[n % len(titles)]; at = now - 60 - n * 5400
        return {'key': f'loc:claude:{n}', 'tool': ('claude', 'claude', 'codex')[n % 3], 'id': f'{n:08d}-aaaa-4bbb-8ccc-dddddddddddd', 'status': status, 'title': t, 'project': NAMES[n % 31], 'cwd': '/mnt/storage/ats/' + NAMES[n % 31], 'branch': 'main', 'user': 'ats', 'updated': iso(at), 'updated_ts': at, 'started': iso(at - 3000), 'size': 90000,
                'tokens': {'input': 900, 'output': 20000, 'cache_read': 800000 * (n + 1), 'cache_write': 90000}, 'cost': 0.7 * (n + 1), 'fresh': 110000, 'context': 90000, 'window': 200000, 'last': {'role': 'assistant', 'text': 'The form now has a label for every field, and the tests pass.'}, 'server_id': 'loc', 'server_name': 'Home server', 'server_local': True,
                **({'managed': {'name': f'ai-claude-{n:08d}', 'attached': 0}, 'process': {'pid': 900 + n, 'user': 'ats', 'cwd': '/', 'cpu': 3.0, 'rss': 300 << 20, 'tty': 'pts/4', 'args': 'claude', 'headless': False, 'tree_rss': 700 << 20, 'tree_top': [], 'attach': None}} if status != 'ended' else {}), **({'doing': {'tool': 'Bash', 'detail': 'python -m pytest tests -q', 'at': iso(now)}} if status == 'running' else {})}
    days = [{'day': day(b), 'total': 60_000_000 + b % 5 * 9_000_000, 'claude': 50_000_000, 'codex': 10_000_000, 'agy': 0, 'fresh': 2_200_000, 'cost': 31.4, 'models': {}} for b in range(30)]
    return {'servers': [{'id': 'loc', 'name': 'Home server', 'local': True, 'ok': True, 'host': 'home', 'counts': {}, 'tokens': {}, 'notes': [], 'roots': [], 'more': False, 'process_scan': True, 'launch': {'available': True, 'user': 'ats', 'tools': {'claude': True, 'codex': True, 'agy': False}, 'send': True, 'adopt': True, 'attach_external': True},
                         'memory': {'total': 16 * GB, 'available': 6 * GB, 'swap_total': 4 * GB, 'swap_free': int(0.3 * GB), 'sessions': int(2.1 * GB)}, 'booted': None, 'interrupted': 0, 'interrupted_dismissed': False}],
            'sessions': [session(n, 'running' if n == 0 else 'idle' if n < 3 else 'ended') for n in range(18)], 'counts': {'running': 1, 'idle': 2, 'today': 9, 'total': 18, 'claude': 12, 'codex': 6, 'agy': 0}, 'limit': 200, 'more': False, 'multi': False, 'scanned_at': iso(now),
            'tokens': {'today': days[0]['total'], 'days': [], 'listed': {}, 'history': {'days': days, 'partial': [], 'capped': []}}}


def docker(path):
    box = [s for s in SERVICES if s['runtime'] in ('docker', 'compose')]
    if path == '/status': return {'available': True, 'server': '27.3.1', 'client': '27.3.1'}
    if path == '/containers': return {'containers': [{'id': hexes(i, 12), 'name': 'ats-' + s['name'], 'project': s['name'] if s['runtime'] == 'compose' else '', 'service': 'web', 'state': 'running' if s in LIVE else 'exited', 'image': f"ats-{s['name']}:latest", 'command': 'docker-entrypoint.sh node server.js', 'created': '5 days ago', 'status': 'Up 5 days (healthy)', 'ports': f"127.0.0.1:{s['port']}->8080/tcp"} for i, s in enumerate(box)]}
    if path == '/stats': return {'stats': {hexes(i, 12): {'cpu': f'{i}.4%', 'mem_pct': f'{6 + i * 5}.1%', 'net': '1.2MB / 880kB', 'pids': '11'} for i in range(len(box))}}
    if path == '/images': return {'images': [{'id': hexes(i, 12), 'repo': 'ats-' + s['name'], 'tag': 'latest', 'size': '412MB', 'created': '5 days ago', 'in_use': i % 4 != 3} for i, s in enumerate(box)]}
    if path == '/volumes': return {'volumes': [{'name': s['name'] + '_data', 'driver': 'local', 'scope': 'local', 'in_use': i != 2} for i, s in enumerate(box)]}
    if path == '/networks': return {'networks': [{'id': hexes(i, 12), 'name': n, 'driver': 'bridge', 'scope': 'local', 'builtin': i < 3} for i, n in enumerate(('bridge', 'host', 'none', box[1]['name'] + '_default'))]}
    return {}


REPOS = {'login': 'example', 'total': 34, 'truncated': False, 'repos': [{'full_name': f"{OWNERS[i % 3]}/{s['name']}", 'private': i % 2 == 0, 'default_branch': 'main', 'description': 'What this repository is for, in a few words', 'pushed_at': iso(time.time() - 7200 * (i + 1)), 'language': ('Python', 'JavaScript', 'HTML')[i % 3]} for i, s in enumerate(SERVICES)]}
ZONES = [{'id': 'z1', 'name': 'example.com'}, {'id': 'z2', 'name': 'example.org'}]
RECORDS = [{'id': f'r{i}', 'type': 'CNAME', 'name': s['domain'], 'content': hexes(1, 8) + '-0000-4000-8000-000000000000.cfargotunnel.com', 'proxied': True, 'ttl': 1, 'priority': None} for i, s in enumerate(SERVICES) if s['domain'].endswith('example.com')] + [{'id': 'm1', 'type': 'MX', 'name': 'example.com', 'content': 'mail.example.com', 'proxied': False, 'ttl': 3600, 'priority': 10},
           {'id': 't1', 'type': 'TXT', 'name': 'example.com', 'content': 'v=spf1 include:_spf.example.net ~all', 'proxied': False, 'ttl': 3600, 'priority': None}]
ONLY_CONTROL = ('/api/balance', '/api/copies', '/api/moves', '/api/central-backups', '/api/pushes', '/api/outside-check', '/api/ai-rules')


def control_mode(path, ids):
    """What a Monitor in control mode answers, and no other."""
    now = time.time(); servers = [{'id': i, 'name': n} for i, n in zip(ids, SERVERS)]; words = [{'at': now - 9000, 'level': 'info', 'text': 'The copy on Raspberry Pi in the shed takes visitors'}]
    if path.endswith('/services'): return {'services': [{'name': s['name'], 'domain': s['domain']} for s in SERVICES]}
    if path == '/api/balance': return {'working': True, 'servers': servers, 'groups': [{'id': 'g1', 'service': 'status-page', 'domain': 'status-page.example.com', 'state': 'on', 'serving': 2, 'check': {'verdict': 'ready', 'reasons': []}, 'log': words, 'servers': [
        dict(s, state='ok', main=k == 0, setup='on', healthy=True, checked=None, commit=hexes(1, 7), same_version=True, same_settings=True, watched=True, in_rotation=True, reason=None, error=None, paused=False, words='Takes visitors') for k, s in enumerate(servers)]}]}
    if path == '/api/moves': return {'working': True, 'servers': servers, 'moves': [{'id': 'm1', 'service': 'gym-log', 'names': ['gym-log'], 'from': servers[0], 'to': servers[1], 'state': 'moved', 'databases': [], 'steps': [], 'lines': [], 'waiting': False, 'unseen': None, 'error': None, 'away': 21, 'notes': [], 'log': words}]}
    if path == '/api/copies': return {'working': True, 'servers': servers, 'judge': {'on': False, 'holds': False, 'leaving': False, 'beside': [], 'can': True, 'need': 'Workers Scripts: Edit'}, 'sets': [{'id': 's1', 'service': 'shop', 'names': ['shop'], 'domain': 'shop.example.com', 'state': 'on', 'condition': 'ok', 'mode': 'follow', 'auto': True, 'files': True, 'compose': False, 'databases': ['shop-orders'], 'pending': [], 'troubles': [], 'log': words, 'error': None, 'notes': [], 'steps': [], 'lines': [],
        'primary': dict(servers[0], answers=True, waiting=False, still={'pause': 0.4, 'at': now - 9000}, behind=0, kept=None, error=None, files_at=None, way=None), 'secondary': dict(servers[1], answers=True, waiting=False, still={'pause': 0.4, 'at': now - 9000}, files_at=now - 40, way='tunnel', kept=None, error=None)}]}
    if path.startswith('/api/central-backups'):
        up = lambda s, made: {'path': f"home/{s}/{s}_{made}.zip.enc", 'server': 'home', 'name': s, 'kind': 'service', 'made': made, 'size': 48_200_000, 'encrypted': True}
        if path.endswith('/uploads'): return {'uploads': [up(s, f'202612{d}_023000') for s in ('shop', 'library-catalogue-search') for d in (31, 30, 29)]}
        if path.endswith('/keys'): return {'keys': [{'of': 'monitor', 'who': 'The Monitor', 'key': 'Kq7' * 14, 'id': 'aa11'}] + [{'of': s['id'], 'who': s['name'], 'key': 'Zz9' * 14, 'id': 'bb22'} for s in servers]}
        plan = lambda k, s, runs: {'id': k, 'server_id': servers[0]['id'], 'server_name': servers[0]['name'], 'service': s, 'mode': 'monitor', 'retain': 7, 'kind': 'service', 'enabled': True, 'interval_hours': 24, 'location': 'gdrive', 'retention': 7, 'next_run': now + 20000, 'last_run': now - 60000, 'state': runs, 'message': ''}
        return {'settings': {'remote': 'gdrive', 'folder': 'ATS-Backups', 'hour': 2, 'server': {'enabled': True, 'retention': 7}, 'monitor': {'enabled': True, 'retention': 30}}, 'servers': servers, 'plans': [plan('p1', 'shop', 'success'), plan('p2', 'library-catalogue-search', 'success')], 'rclone_config': '/config/rclone.conf', 'rclone_setup': 'rclone --config /config/rclone.conf config', 'rclone_setup': '',
                'runs': [{'id': n, 'server_name': servers[0]['name'], 'service': 'shop', 'state': 'success', 'at': now - DAY * n, 'started': now - DAY * n, 'finished': now - DAY * n + 40, 'message': '48 MB'} for n in range(1, 4)], 'keys': {'id': 'aa11', 'older': [], 'saved': {}}, 'checks': [{'folder': 'home/shop', 'at': now - DAY, 'state': 'passed', 'message': 'ok'}], 'returns': []}
    if path == '/api/pushes/waiting': return {'waiting': []}
    if path.startswith('/api/pushes'): return {'address': 'https://webhook.example.com/webhook', 'old_address': None, 'checks': 'wait', 'github': True, 'catch_up': {'on': True, 'looked_at': now, 'problems': [], 'found': []}, 'connected': [
        {'repository': f"{OWNERS[i % 3]}/{s['name']}", 'server_id': ids[0], 'server': SERVERS[0], 'service': s['name'], 'branch': s['branch'], 'checks': None, 'waiting': None, 'last': {'at': now - 9000 * (i + 1), 'result': 'updated', 'message': ''}} for i, s in enumerate(SERVICES) if s['auto_update']]}
    if path == '/api/outside-check': return {'on': True, 'channels': ['ntfy', 'telegram'], 'cloudflare': True, 'need': [], 'choices': [5, 15, 30], 'state': 'ok', 'after': 5, 'since': now - 9 * DAY, 'looked': now - 70, 'error': None, 'testing': False, 'servers': [{'name': SERVERS[0], 'sites': [s['domain'] for s in LIVE[:5]]}, {'name': SERVERS[1], 'sites': []}]}
    if path == '/api/ai-rules': return {'groups': ['read', 'run', 'deploy'], 'pairs': [{'source': a['id'], 'source_name': a['name'], 'target': b['id'], 'target_name': b['name'], 'rules': {'read': 'allow', 'run': 'allow' if a is b else 'off', 'deploy': 'off'}} for a in servers for b in servers], 'recent': []}
    return {}


SERVERS = ('Home server', 'Raspberry Pi in the shed')


def github(path): return {'/status': {'client_id': 'Ov23example', 'connected': True, 'login': 'example', 'connected_at': ago(24 * 40), 'pending': None}, '/repos': REPOS}.get(path)


def answers(page, ids, control=False, unanswered=None):
    """Gives `page` the answers above. What the Monitor itself knows (sign-in, its own settings, accounts, the list of servers) is asked from the real one,
    with the servers' names changed. `unanswered` collects what nothing here answers."""
    names = dict(zip(ids, SERVERS))

    def fleet(data):
        now = time.time()
        for s in data.get('servers', []):
            home = s['id'] == ids[0]; s['name'] = names.get(s['id'], s['name'])
            s.update(status='up', error=None, outdated=not home, checked_at=now - 20, metrics={'cpu': 12.4 if home else 31.0, 'memory': 61.2 if home else 58.4, 'disk': 78.3 if home else 35.1, 'cpu_temp': 52 if home else 61, 'uptime': 1050000, 'ats': 'v1.0.0' if home else 'v0.9.8', 'failed': ['logrotate.service'] if home else ['apt-daily-upgrade.service'], 'alerts': []})
        return dict(data, watcher={'last_run': now - 20, 'stale': False})

    def handle(route):
        r = route.request; rest = r.url.split('/api/', 1)[1]; path, _, query = rest.partition('?'); path = '/api/' + path
        ok = lambda data: route.fulfill(json={'ok': True, 'data': data})
        if path.startswith(ONLY_CONTROL):
            return ok(control_mode(path, ids)) if control else route.fulfill(status=409, json={'ok': False, 'code': 'unsupported', 'error': 'This needs a Monitor in control mode'})
        if r.method != 'GET': return route.continue_()
        if path == '/api/fleet': return route.fulfill(json=fleet(route.fetch().json()))
        if path == '/api/servers':
            data = route.fetch().json()
            for s in data['servers']: s['name'] = names.get(s['id'], s['name'])
            return route.fulfill(json=data)
        if path in ('/api/overview', '/api/host'): return route.fulfill(json=OVERVIEW)
        if path == '/api/stats': return route.fulfill(json=STATS)
        asked = lambda key, other='': (re.search(key + r'=([\w.-]+)', query) or [None, other])[1]
        if path == '/api/log': return ok(monitor_log())
        if path == '/api/audit': return route.fulfill(json=audit())
        if path == '/api/logs': return route.fulfill(json=server_log(asked('type', 'ats')))
        if path == '/api/database': return route.fulfill(json=raw_table(asked('table', 'deployments')))
        if path == '/api/ai-sessions': return route.fulfill(json=ai())
        if path == '/api/error-alerts': return ok(None if not control else {'on': True, 'failing': [], 'settings': {}})
        if path.startswith('/api/visits'):
            data = visits(); data['sites'] = [dict(s, server=ids[0]) for s in data['sites']]; name = path.rsplit('/', 1)[-1]
            return ok(None if not control else data if name == 'visits' else dict(data, sites=[s for s in data['sites'] if s['service'] == name]))
        if path.startswith('/api/docker'): return route.fulfill(json=docker(path.removeprefix('/api/docker')))
        if path.startswith('/api/github'): return ok(github(path.removeprefix('/api/github')))
        if path == '/api/git/hosts': return ok({'hosts': [{'id': 'h1', 'label': 'Village Forgejo', 'base_url': 'https://git.example.org', 'login': 'example'}]})
        if path == '/api/cloudflare-dns': return ok({'connected': True, 'connected_at': ago(24 * 30), 'zones': ZONES})
        if path.startswith('/api/cloudflare-dns/zones/'): return ok({'records': RECORDS if '/z1/' in path else []})
        if path.startswith('/api/manage/'):
            data = manage(path.removeprefix('/api/manage'), query)
            if path == '/api/manage/services' and r.headers.get('x-ats-target') == ids[1]: data = {'services': [dict(s, domain=s['domain'].replace('example.com', 'pi.example.com')) for s in SERVICES if s['name'] in ('weather-station', 'status-page', 'gym-log')]}
            if data is None:
                if unanswered is not None: unanswered.add(path)
                return route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Not part of this test'})
            return ok(data)
        if unanswered is not None: unanswered.add(path + ' (asked from the real one)')
        return route.continue_()
    page.route(re.compile(r'/api/'), handle)
