"""The routes of the App store (manage_api.py): they check their input and pass it to the ats CLI.

    python3 -m unittest tests.test_store -v      (from the repo root)
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import activity  # noqa: E402
import manage_api  # noqa: E402
import outbox  # noqa: E402

U = '/api/manage/store/'


class Store(Base):
    def test_what_reaches_ats_and_what_does_not(self):
        app = __import__('flask').Flask(__name__)
        app.register_blueprint(manage_api.bp)
        c = app.test_client()
        self.assertEqual(c.get(U + 'apps').status_code, 200)
        good = {'app': 'jellyfin', 'name': 'films', 'domain': 'films.example.com', 'folders': {'MEDIA': '/mnt/media'}, 'private': {'people': [{'name': 'Asha', 'password': 'correct horse'}]}}
        for change in ({'app': '../x'}, {'app': None}, {'name': 'a b'}, {'domain': 'x'}, {'folders': {'x': '/mnt'}}, {'folders': {'MEDIA': 5}}, {'folders': ['/mnt']}, {'private': True}, {'private': {'people': [{'x': 1}]}}, {'env': {}}):
            self.assertIn(c.post(U + 'apps', json=dict(good, **change), headers=H).status_code, (400, 422), change)
        self.assertEqual(c.post(U + 'apps', json=good).status_code, 403)                     # without the page's own header
        r = c.post(U + 'apps', json=good, headers=H)
        self.assertEqual((r.status_code, r.get_json()['data']['op'], r.get_json()['data']['name']), (202, 'store.install', 'films'))
        r = c.post(U + 'installed/music/update', headers=H)
        self.assertEqual((r.status_code, r.get_json()['data']['op']), (202, 'store.update'))
        self.assertIn(c.put(U + 'installed/films/folders', json={}, headers=H).status_code, (400, 422))
        self.assertEqual(c.put(U + 'installed/films/folders', json={'folders': {'MEDIA': '/mnt/new'}}, headers=H).status_code, 200)
        for method, path, op, said in (('POST', 'apps', 'store.install', 'app_installed'), ('POST', 'installed/films/update', 'store.update', 'app_updated'), ('PUT', 'installed/films/folders', 'store.folders', 'app_folder_changed')):
            self.assertEqual(activity.classify(method, U + path, good)[0], said)
            self.assertTrue([1 for m, p, _, o in outbox.OPS if m == method and p.fullmatch(U + path) and o == op], op)


if __name__ == '__main__':
    unittest.main()
