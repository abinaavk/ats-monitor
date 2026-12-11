"""zoned()/log_stamp(): times the server wrote in ITS local time get ITS offset; SQLite's UTC times are left alone.
Each case runs in a child process with the server's time zone set (TZ), so a non-UTC server is really exercised."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = r'''
import json, os, sys, tempfile
os.environ.setdefault("ATS_ACCESS_PASSWORD", "x"); os.environ.setdefault("ATS_COOKIE_SECURE", "false")
d = tempfile.mkdtemp(); os.environ.update(ATS_SECURITY_DB=d + "/s.sqlite3", ATS_CLUSTER_DB=d + "/c.sqlite3", ATS_HOME=d)
import app
print(json.dumps({
    "naive": app.zoned("2026-12-11T15:58:00"),
    "naive_fraction": app.zoned("2026-12-11T15:58:00.123456"),
    "sqlite": app.zoned("2026-12-11 15:58:00"),
    "aware": app.zoned("2026-12-11T15:58:00+00:00"),
    "other": app.zoned(42),
    "log": app.log_stamp("2026-12-11 15:58:00 - ATS - INFO - started"),
    "log_ms": app.log_stamp("2026-12-11 15:58:00,250 - ATS - ERROR - failed"),
    "not_log": app.log_stamp("Traceback (most recent call last):"),
}))
'''


def run(tz):
    env = dict(os.environ, TZ=tz, PYTHONPATH=os.pathsep.join([str(ROOT), os.environ.get('ATS_MODULE_DIR', str(ROOT.parent / 'ats')), os.environ.get('PYTHONPATH', '')]))
    out = subprocess.run([sys.executable, '-c', CODE], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


class ZonedTimesTests(unittest.TestCase):
    def test_a_server_in_india(self):
        r = run('Asia/Kolkata')
        self.assertEqual(r['naive'], '2026-12-11T15:58:00+05:30')
        self.assertEqual(r['naive_fraction'], '2026-12-11T15:58:00+05:30')
        self.assertEqual(r['log'], '2026-12-11T15:58:00+05:30')
        self.assertEqual(r['log_ms'], '2026-12-11T15:58:00+05:30')

    def test_a_server_in_new_york_in_winter(self):
        r = run('America/New_York')
        self.assertEqual(r['naive'], '2026-12-11T15:58:00-05:00')
        self.assertEqual(r['log'], '2026-12-11T15:58:00-05:00')

    def test_utc_times_and_other_values_are_left_alone(self):
        r = run('Asia/Kolkata')
        self.assertEqual(r['sqlite'], '2026-12-11 15:58:00')           # SQLite CURRENT_TIMESTAMP is UTC: the browser reads it as UTC
        self.assertEqual(r['aware'], '2026-12-11T15:58:00+00:00')
        self.assertEqual(r['other'], 42)
        self.assertIsNone(r['not_log'])


if __name__ == '__main__':
    unittest.main()
