"""The route for the "Back soon" page (manage_api.py): it checks its input and passes it to the ats CLI.

    python3 -m unittest tests.test_soon -v      (from the repo root)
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

U = '/api/manage/soon'


class Soon(Base):
    def test_what_reaches_ats_and_what_does_not(self):
        app = __import__('flask').Flask(__name__)
        app.register_blueprint(manage_api.bp)
        c = app.test_client()
        self.assertEqual(c.get(U).status_code, 200)
        self.assertEqual(c.put(U, json={'on': False}, headers=H).status_code, 200)
        for body in ({}, {'on': 1}, {'on': 'no'}, {'on': True, 'text': 'x'}):
            self.assertIn(c.put(U, json=body, headers=H).status_code, (400, 422), body)
        self.assertEqual(c.put(U, json={'on': True}).status_code, 403)                     # without the page's own header
        self.assertEqual([(x['argv'][1], json.loads(x['stdin'] or '{}')) for x in self.calls()], [('soon.get', {}), ('soon.set', {'on': False})])
        self.assertEqual(activity.classify('PUT', U, {'on': False})[0], 'back_soon_page_set')
        self.assertTrue([op for m, p, _, op in outbox.OPS if m == 'PUT' and p.fullmatch(U) and op == 'soon.set'])


if __name__ == '__main__':
    unittest.main()
