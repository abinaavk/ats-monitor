"""The routes of the Sign-in tab (manage_api.py): they check their input and pass it to the ats CLI, and a password is written down nowhere.

    python3 -m unittest tests.test_private -v      (from the repo root)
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

U = '/api/manage/services/shop/private'


class Private(Base):
    def test_what_reaches_ats_and_what_does_not(self):
        app = __import__('flask').Flask(__name__)
        app.register_blueprint(manage_api.bp)
        c = app.test_client()
        self.assertEqual(c.get(U).status_code, 200)
        for body in ({}, {'on': 1}, {'on': True, 'x': 1}, {'on': True, 'people': 'Asha'}, {'on': True, 'people': [{'name': 'Asha', 'key': 'x'}]}, {'on': True, 'people': [{'name': 5}]}, {'on': True, 'people': [{}] * 51},
                     {'on': True, 'open': '/x'}, {'on': True, 'open': ['/x' * 200]}, {'on': True, 'open': [1]}):
            self.assertIn(c.put(U, json=body, headers=H).status_code, (400, 422), body)
        good = {'on': True, 'people': [{'name': 'Asha', 'password': 'correct horse'}], 'open': ['/api/webhook']}
        self.assertEqual(c.put(U, json=good).status_code, 403)                     # without the page's own header
        r = c.put(U, json=good, headers=H)
        self.assertEqual((r.status_code, r.get_json()['data']['op']), (202, 'private.set'))
        name = activity.classify('PUT', U, good)
        self.assertEqual(name[0], 'sign_in_changed')
        self.assertNotIn('correct horse', json.dumps(name))
        self.assertTrue([op for m, p, _, op in outbox.OPS if m == 'PUT' and p.fullmatch(U) and op == 'private.set'])


if __name__ == '__main__':
    unittest.main()
