"""The routes for Docker's disk space (manage_api.py): they check their input and pass it to the ats CLI.

    python3 -m unittest tests.test_docker_space -v      (from the repo root)
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import activity  # noqa: E402
import manage_api  # noqa: E402
import outbox  # noqa: E402

U = '/api/manage/docker/space'


class DockerSpace(Base):
    def setUp(self):
        super().setUp()
        self.app = __import__('flask').Flask(__name__)
        self.app.register_blueprint(manage_api.bp)
        self.c = self.app.test_client()

    def asked(self):
        return [(c['argv'][1], json.loads(c['stdin'] or '{}')) for c in self.calls()]

    def test_what_reaches_ats(self):
        self.assertEqual(self.c.get(U).status_code, 200)
        self.assertEqual(self.c.put(U, json={'on': False}, headers=H).status_code, 200)
        self.assertEqual(self.c.put(U, json={'on': True, 'days': 30}, headers=H).status_code, 200)
        r = self.c.post(U + '/clear', json={}, headers=H)
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.wait_job(self.j(r)['data']['job_id'])['status'], 'done')
        self.assertEqual(self.asked(), [('docker.space.get', {}), ('docker.tidy.set', {'on': False}), ('docker.tidy.set', {'on': True, 'days': 30}), ('docker.tidy', {})])

    def test_bad_input_never_reaches_it(self):
        for body in ({}, {'on': 1}, {'days': 0}, {'days': 91}, {'days': 'x'}, {'all': True}):
            self.assertIn(self.c.put(U, json=body, headers=H).status_code, (400, 422), body)
        self.assertIn(self.c.post(U + '/clear', json={'volumes': True}, headers=H).status_code, (400, 422))
        self.assertEqual(self.c.post(U + '/clear', json={}).status_code, 403)             # without the page's own header
        self.assertEqual(self.asked(), [])

    def test_it_is_written_down(self):
        self.assertEqual(activity.classify('POST', U + '/clear', {})[0], 'docker_space_cleared')
        self.assertEqual(activity.classify('PUT', U, {'on': False})[0], 'docker_space_set')
        self.assertTrue([op for m, p, _, op in outbox.OPS if m == 'POST' and p.fullmatch(U + '/clear') and op == 'docker.tidy'])


if __name__ == '__main__':
    unittest.main()
