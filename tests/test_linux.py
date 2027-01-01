"""The routes for Linux updates (manage_api.py): they check their input and pass it to the ats CLI as jobs.

    python3 -m unittest tests.test_linux -v      (from the repo root)
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import activity  # noqa: E402
import manage_api  # noqa: E402
import outbox  # noqa: E402

U = '/api/manage/linux/updates'


class Linux(Base):
    def test_what_reaches_ats_and_what_does_not(self):
        app = __import__('flask').Flask(__name__)
        app.register_blueprint(manage_api.bp)
        c = app.test_client()
        self.assertEqual(c.get(U).status_code, 200)
        for path, body in (('/install', {'what': 'everything'}), ('/install', {'packages': ['x']}), ('/check', {'what': 'all'}), ('/restart', {'names': ['shop']})):
            self.assertEqual(c.post(U + path, json=body, headers=H).status_code, 400, (path, body))
        self.assertEqual(c.post(U + '/reboot', json={}, headers=H).status_code, 404)
        self.assertEqual(c.post(U + '/install', json={}).status_code, 403)                     # without the page's own header
        reply = c.post(U + '/install', json={}, headers=H)
        self.assertEqual((reply.status_code, reply.json['data']['op']), (202, 'linux.updates.install'))
        end = time.time() + 10
        while time.time() < end and len(self.calls()) < 2:
            time.sleep(.1)
        self.assertEqual([x['argv'][1] for x in self.calls()], ['linux.updates.get', 'linux.updates.install'])

    def test_it_is_written_down_and_goes_on_without_the_connection(self):
        self.assertEqual(activity.classify('POST', U + '/install', {'what': 'all'})[0], 'linux_updates_installed')
        for what in ('check', 'install', 'restart'):
            self.assertTrue([op for m, p, _, op in outbox.OPS if m == 'POST' and p.fullmatch(f'{U}/{what}') and op.format(what) == 'linux.updates.' + what])


if __name__ == '__main__':
    unittest.main()
