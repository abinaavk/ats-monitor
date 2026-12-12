"""A job runs in its own systemd scope, so restarting or updating the Monitor itself never kills the job doing it."""
import json
import os
import shlex
import sys
import unittest
from unittest import mock

import manage_api
import test_manage_api as base

REPORT = '''
import json, os, sys
sys.stdin.read()
print(json.dumps({"t": "result", "ok": True, "data": {"pid": os.getpid(), "cgroup": open("/proc/self/cgroup").read().strip()}}))
'''


class JobScopeTests(base.Base):
    def setUp(self):
        super().setUp()
        self.reporter = os.path.join(self.tmp, f'report-{self._testMethodName}.py')
        with open(self.reporter, 'w') as f:
            f.write(REPORT)
        os.environ['ATS_CLI'] = f'{shlex.quote(sys.executable)} {shlex.quote(self.reporter)}'
        manage_api._scope_tool = None
        self.addCleanup(setattr, manage_api, '_scope_tool', None)

    def run_job(self):
        jid = manage_api.start_job('services.action', 'svc', {'name': 'svc'})
        meta = manage_api._read_meta(jid)
        done = self.wait_job(jid)
        self.assertEqual(done['status'], 'done', done)
        return jid, meta, done['result']['data']

    def test_a_job_runs_outside_the_monitors_own_unit(self):
        if not manage_api._scope_prefix('probe'):
            self.skipTest('systemd scopes are not available here (no systemd, or not root)')
        jid, meta, seen = self.run_job()
        self.assertIn(f'/ats-job-{jid}.scope', seen['cgroup'])
        self.assertEqual(seen['pid'], meta['pid'])                     # still tracked by its own PID

    def test_without_systemd_the_job_starts_directly(self):
        with mock.patch.object(manage_api.shutil, 'which', return_value=None):
            self.assertEqual(manage_api._scope_prefix('x'), [])
            jid, meta, seen = self.run_job()
        self.assertNotIn(f'ats-job-{jid}', seen['cgroup'])
        self.assertEqual(seen['pid'], meta['pid'])

    def test_a_scope_that_cannot_be_created_falls_back(self):
        with mock.patch.object(manage_api.shutil, 'which', return_value='/usr/bin/systemd-run'), \
             mock.patch.object(manage_api.os.path, 'isdir', return_value=True), \
             mock.patch.object(manage_api.subprocess, 'run', return_value=mock.Mock(returncode=1)):   # e.g. a non-root Monitor
            self.assertEqual(manage_api._scope_prefix('x'), [])

    def test_it_can_be_turned_off(self):
        with mock.patch.dict(os.environ, {'ATS_JOB_SCOPE': '0'}):
            self.assertEqual(manage_api._scope_prefix('x'), [])


if __name__ == '__main__':
    unittest.main()
