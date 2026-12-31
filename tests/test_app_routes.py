"""Query parameters of the Monitor's own read routes and where a direct run listens.

The Monitor's `app` module is a process-wide singleton (it opens its security database at import), so it is never imported into the
test process: a cached import would keep pointing at a deleted temporary directory and break unrelated tests. The route check runs
in a subprocess with its own temporary directory instead.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launch

SCRIPT = r'''
import json, os, sys
import app as host
sizes = {}
for n in sys.argv[1:]:
    with host.app.test_request_context('/api/audit?n=' + n):         # the route function itself; sign-in is covered by the security tests
        data = host.api_audit().get_json()
    sizes[n] = len(data['entries'] if isinstance(data, dict) and 'entries' in data else data)
print(json.dumps(sizes))
'''


class AuditCountTests(unittest.TestCase):
    def test_a_junk_count_never_crashes_the_audit_route_and_is_always_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = [json.dumps({'action': f'A{i}', 'target': 't', 'user': 'u', 'timestamp': '2026-01-01T00:00:00'}) for i in range(1500)]
            (Path(tmp) / 'audit.trace').write_text('\n'.join(lines) + '\n')
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            values = ['abc', '', '1e3', '99999999999999999999', '-5', '0', '-0', ' 7', '3', '1000', '5000']
            done = subprocess.run([sys.executable, '-c', SCRIPT, *values], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        sizes = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(sizes['3'], 3)
        self.assertTrue(all(1 <= v <= 1000 for v in sizes.values()), sizes)        # never empty by accident, never the whole 1500-line file
        self.assertEqual((sizes['abc'], sizes['0'], sizes['-5']), (200, 1, 1))


class DirectRunBindTests(unittest.TestCase):
    def test_running_app_py_directly_listens_on_localhost_unless_told_otherwise(self):
        self.assertEqual(launch.direct_bind({}), ('127.0.0.1', 9998))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '127.0.0.1:9998'}), ('127.0.0.1', 9998))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '10.0.0.5:8080'}), ('10.0.0.5', 8080))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': '[::1]:9001'}), ('::1', 9001))
        self.assertEqual(launch.direct_bind({'MONITOR_BIND': ' 0.0.0.0:9000 '}), ('0.0.0.0', 9000))        # an explicit choice is honoured
        for broken in ('', 'nonsense', ':9000', 'host:', 'host:abc', 'host:0', 'host:70000', 'host:-1', ':'):
            self.assertEqual(launch.direct_bind({'MONITOR_BIND': broken}), ('127.0.0.1', 9998), broken)     # never "everywhere" by accident
        source = (ROOT / 'app.py').read_text()
        self.assertNotIn("host='0.0.0.0'", source)
        self.assertIn('direct_bind()', source)


if __name__ == '__main__':
    unittest.main()

DATABASE_SCRIPT = r"""
import json, os, sqlite3
import app as host
db = sqlite3.connect(os.path.join(os.environ['ATS_HOME'], 'ats.db'))
db.execute('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, repo_url TEXT, webhook_secret TEXT, branch TEXT)')
db.execute("INSERT INTO services VALUES (1, 'web', 8001, 'https://ghp_SECRETTOKEN123@github.com/acme/web.git', ?, 'main')", ('a' * 64,))
db.execute("INSERT INTO services VALUES (2, 'api', 8002, 'https://github.com/acme/api.git', NULL, 'main')")
db.commit(); db.close()
host.DB_FILE = os.path.join(os.environ['ATS_HOME'], 'ats.db')
with host.app.test_request_context('/api/database?table=services'):
    print(json.dumps(host.api_database().get_json()))
"""


class DatabaseTabTests(unittest.TestCase):
    def test_the_database_tab_never_shows_a_webhook_secret_or_a_token_inside_a_repo_url(self):
        # ATS hides repository credentials everywhere it shows a URL; the raw table view used to print them in full.
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', DATABASE_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        body = done.stdout.strip().splitlines()[-1]
        data = json.loads(body)
        self.assertNotIn('ghp_SECRETTOKEN123', body)
        self.assertNotIn('a' * 64, body)
        rows = {row['name']: row for row in data['rows']}
        self.assertEqual(rows['web']['repo_url'], 'https://***@github.com/acme/web.git')       # still recognisable, credential hidden
        self.assertEqual(rows['api']['repo_url'], 'https://github.com/acme/api.git')           # nothing to hide: shown unchanged
        self.assertEqual((rows['web']['port'], rows['web']['branch']), (8001, 'main'))         # ordinary columns are untouched
        self.assertNotEqual(rows['web']['webhook_secret'], 'a' * 64)
        self.assertTrue(rows['web']['webhook_secret'])                                        # but you can still see that one is set
        self.assertIn(rows['api']['webhook_secret'], (None, ''))                              # and that one is not


STATS_SCRIPT = r"""
import json, os, sqlite3
import app as host
db = sqlite3.connect(os.path.join(os.environ['ATS_HOME'], 'ats.db'))
# The tables exactly as ATS creates them (ats/app.py DatabaseManager.init_db).
db.execute('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, workers INTEGER, created_at TEXT)')
db.execute('CREATE TABLE metrics_history (id INTEGER PRIMARY KEY AUTOINCREMENT, service_name TEXT, cpu_percent REAL, memory_mb REAL, requests_per_min INTEGER, timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP)')
db.execute("INSERT INTO services VALUES (1, 'web', 8001, 'web.example.com', 2, '2026-01-01')")
for cpu, mem in ((10.0, 100.0), (20.0, 110.0), (30.0, 128.0)):
    db.execute("INSERT INTO metrics_history(service_name,cpu_percent,memory_mb,requests_per_min,timestamp) VALUES ('web',?,?,0,'2026-01-01 00:00:00')", (cpu, mem))
db.execute("INSERT INTO metrics_history(service_name,cpu_percent,memory_mb,requests_per_min) VALUES ('web',NULL,NULL,0)")
db.commit(); db.close()
host.DB_FILE = os.path.join(os.environ['ATS_HOME'], 'ats.db')
with host.app.test_request_context('/api/stats'):
    print(json.dumps(host.api_stats().get_json()))
"""

OVERVIEW_SCRIPT = r"""
import json
import app as host
def closed(*args, **kwargs): raise OSError('no route to host')
host.socket.create_connection = closed
with host.app.test_request_context('/api/overview'):
    print(json.dumps(host.api_overview().get_json()))
"""


def _run(script, tmp, **extra):
    env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
               ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
    env.update(extra)
    return subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


class StatsTabTests(unittest.TestCase):
    def test_the_stats_tab_reads_the_metrics_columns_ats_actually_writes(self):
        # It used to ask for `cpu` and `ram_pct`, which ATS never had, so the query failed quietly and the trend was always empty.
        with tempfile.TemporaryDirectory() as tmp:
            done = _run(STATS_SCRIPT, tmp)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        web = json.loads(done.stdout.strip().splitlines()[-1])['services'][0]
        self.assertEqual(len(web['trend']), 4)
        self.assertTrue(all(isinstance(v, (int, float)) for v in web['trend']), web['trend'])      # a NULL sample is 0, never null in the UI
        self.assertEqual(web['trend'][-1], 0)


class OverviewTests(unittest.TestCase):
    def test_the_overview_answers_on_a_server_without_ping(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / 'bin'
            empty.mkdir()
            done = _run(OVERVIEW_SCRIPT, tmp, PATH=str(empty))
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        data = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertIs(data['internet'], False)
        self.assertIs(data['dns'], False)

OPS_SCRIPT = r"""
import json, os, sqlite3, time
import app as host
db = sqlite3.connect(os.path.join(os.environ['ATS_HOME'], 'ats.db'))
db.execute('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, workers INTEGER, created_at TEXT)')
db.execute('CREATE TABLE metrics_history (id INTEGER PRIMARY KEY AUTOINCREMENT, service_name TEXT, cpu_percent REAL, memory_mb REAL, requests_per_min INTEGER, timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP)')
db.execute('CREATE TABLE ops_samples (id INTEGER PRIMARY KEY, name TEXT, at REAL, status TEXT, health_ok INTEGER, latency_ms REAL, error TEXT, cpu_ns REAL, cpu_percent REAL, memory_mb REAL)')
db.execute("INSERT INTO services VALUES (1, 'web', 8001, 'web.example.com', 2, '2026-01-01')")
db.execute("INSERT INTO services VALUES (2, 'old', 8002, 'old.example.com', 2, '2026-01-01')")
db.execute("INSERT INTO metrics_history(service_name,cpu_percent,memory_mb,requests_per_min,timestamp) VALUES ('web',99,999,0,'2020-01-01 00:00:00')")
now = time.time()
for i, (cpu, mem) in enumerate(((10.0, 200.0), (20.0, 210.0), (30.0, 220.0))):
    db.execute("INSERT INTO ops_samples(name,at,status,cpu_percent,memory_mb) VALUES ('web',?,'active',?,?)", (now - 120 + i * 60, cpu, mem))
db.execute("INSERT INTO ops_samples(name,at,status,cpu_percent,memory_mb) VALUES ('old',?,'active',50,500)", (now - 3 * 3600,))
db.commit(); db.close()
host.DB_FILE = os.path.join(os.environ['ATS_HOME'], 'ats.db')
with host.app.test_request_context('/api/stats'):
    print(json.dumps(host.api_stats().get_json()))
"""


class OneSourceForServiceUsageTests(unittest.TestCase):
    def test_the_services_list_shows_the_collectors_systemd_samples_like_the_service_panel(self):
        # The list used an old metrics_history row (or a process-name guess) while the panel used the collector: two numbers.
        with tempfile.TemporaryDirectory() as tmp:
            done = _run(OPS_SCRIPT, tmp)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        services = {s['name']: s for s in json.loads(done.stdout.strip().splitlines()[-1])['services']}
        web = services['web']
        self.assertEqual((web['current_metrics']['cpu'], web['current_metrics']['ram_mb']), (30.0, 220.0))
        self.assertEqual(web['trend'], [10.0, 20.0, 30.0])
        self.assertTrue(web['sampled_at'])
        self.assertEqual(services['old']['trend'], [])                # a 3-hour-old sample is not shown as current
        self.assertFalse(services['old']['live'])


MOUNTS_SCRIPT = r'''
import json, sys, types
import app as host
host._network_checks = lambda: (True, True)              # no pings in a unit test
fake = types.ModuleType('ats_status')
fake.expected_mounts = lambda: [{'path': '/mnt/data', 'source': 'UUID=1', 'fstype': 'ext4', 'mounted': False}]
sys.modules['ats_status'] = fake
present = host.host_snapshot()['mounts']
del fake.expected_mounts                                 # an ATS that predates the check
older = host.host_mounts()
fake.expected_mounts = lambda: 1 / 0                     # a broken one never breaks the page
broken = host.host_mounts()
print(json.dumps([present, older, broken]))
'''


class HostMountsTests(unittest.TestCase):
    def test_the_host_snapshot_carries_atss_disk_presence_and_survives_without_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', MOUNTS_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        present, older, broken = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(present, [{'path': '/mnt/data', 'source': 'UUID=1', 'fstype': 'ext4', 'mounted': False}])
        self.assertEqual(older, [])
        self.assertEqual(broken, [])


SMART_SCRIPT = r'''
import json, sys, types
import app as host
host._network_checks = lambda: (True, True)
fake = types.ModuleType('ats_status')
fake.expected_mounts = lambda: []
sys.modules['ats_status'] = fake
older = 'smart' in host.host_snapshot()                  # an ATS without the check: the page shows nothing
fake.smart_health = lambda: None
missing = host.host_snapshot()['smart']                  # smartmontools not installed
fake.smart_health = lambda: [{'device': '/dev/sda', 'problems': [{'key': 'reallocated', 'level': 'bad', 'value': 2, 'text': '2 reallocated sectors'}]}]
disks = host.host_snapshot()['smart']
fake.smart_health = lambda: 1 / 0
broken = 'smart' in host.host_snapshot()
print(json.dumps([older, missing, disks, broken]))
'''


class HostSmartTests(unittest.TestCase):
    def test_the_host_snapshot_carries_smart_health_only_when_ats_can_read_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', SMART_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        older, missing, disks, broken = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertFalse(older)
        self.assertIsNone(missing)
        self.assertEqual(disks[0]['problems'][0]['text'], '2 reallocated sectors')
        self.assertFalse(broken)


CPU_TEMP_SCRIPT = r'''
import json, sys, types
import app as host
host._network_checks = lambda: (True, True)
fake = types.ModuleType('ats_status')
fake.expected_mounts = lambda: []
sys.modules['ats_status'] = fake
older = host.host_snapshot()['cpu_temp']                 # an ATS that cannot read it
fake.cpu_temperature = lambda: {'celsius': 39.0, 'high': 85.0, 'critical': 105.0, 'sensor': 'coretemp', 'cores': [39.0, 34.0]}
reading = host.host_snapshot()['cpu_temp']
fake.cpu_temperature = lambda: 1 / 0
broken = host.host_snapshot()['cpu_temp']
print(json.dumps([older, reading, broken]))
'''


class HostCpuTempTests(unittest.TestCase):
    def test_the_host_snapshot_carries_the_cpu_temperature_from_ats(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', CPU_TEMP_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        older, reading, broken = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertIsNone(older)
        self.assertEqual(reading['celsius'], 39.0)
        self.assertIsNone(broken)
