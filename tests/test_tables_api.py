"""The routes that show the rows of a database (tables_api.py): they check the question and pass it to the ats CLI, and nothing else.

    python3 -m unittest tests.test_tables_api -v      (from the repo root)
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import access  # noqa: E402
import activity  # noqa: E402
import manage_api  # noqa: E402
import operations  # noqa: E402
import outbox  # noqa: E402
import tables_api  # noqa: E402

U = '/api/manage/tables'


class Tables(Base):
    def setUp(self):
        super().setUp()
        self.app = __import__('flask').Flask(__name__)
        self.app.register_blueprint(manage_api.bp)
        self.app.register_blueprint(tables_api.bp)
        self.c = self.app.test_client()

    def asked(self):
        return [(c['argv'][1], json.loads(c['stdin'] or '{}')) for c in self.calls()]

    def test_the_question_reaches_ats(self):
        for path, body, args in (('/list', {'database': 'club'}, None), ('/list', {'service': 'store', 'file': 'data/store.db'}, None), ('/rows', {'database': 'club', 'table': 'Odd "name'}, None),
                                 ('/rows', {'database': 'club', 'schema': 'shop', 'table': 'people', 'offset': 50, 'limit': 50, 'sort': 'born', 'descending': True, 'column': 'name', 'find': 'has', 'value': "O'Hara; --"}, None),
                                 ('/rows', {'service': 'store', 'table': 't', 'column': 'a', 'find': 'empty', 'value': ''}, {'service': 'store', 'table': 't', 'column': 'a', 'find': 'empty'}),
                                 ('/rows', {'database': 'club', 'table': 't', 'offset': 3, 'whole': True}, None)):
            r = self.c.post(U + path, json=body, headers=H)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertEqual(r.headers['Cache-Control'], 'no-store')
            self.assertEqual(self.asked()[-1], ('tables' + path.replace('/', '.'), args or body))

    def test_bad_questions_never_reach_it(self):
        for path, body in (('/list', {}), ('/list', {'database': 'club', 'service': 'store'}), ('/list', {'database': 'Club; DROP'}), ('/list', {'service': '../x'}), ('/list', {'database': 'club', 'table': 'x'}),
                           ('/rows', {'database': 'club'}), ('/rows', {'database': 'club', 'table': 5}), ('/rows', {'database': 'club', 'table': 'x', 'sql': 'SELECT 1'}), ('/rows', {'database': 'club', 'table': 'x', 'limit': 201}),
                           ('/rows', {'database': 'club', 'table': 'x', 'find': 'has'}), ('/rows', {'database': 'club', 'table': 'x', 'column': 'a', 'find': 'like'}), ('/rows', {'database': 'club', 'table': 'x', 'descending': 'yes'})):
            self.assertEqual(self.c.post(U + path, json=body, headers=H).status_code, 400, body)
        self.assertEqual(self.c.post(U + '/list', json={'database': 'club'}).status_code, 403)
        self.assertEqual(self.c.get(U + '/list?database=club').status_code, 405)
        self.assertEqual(self.asked(), [])

    def test_it_never_waits_on_disk_and_is_written_down(self):
        for path in ('/list', '/rows'):
            self.assertTrue(outbox.LOOKS.fullmatch(U + path))                           # a job's answer is kept on disk for a day, and this one is somebody's data
            self.assertEqual(activity.classify('POST', U + path, {'database': 'club', 'value': 'secret'}), ('database_viewed', 'club'))
            self.assertEqual(activity.classify('POST', U + path, {'service': 'store'}), ('database_viewed', 'store'))

    def test_no_key_app_or_ai_has_it(self):
        self.assertIn('data', access.GROUPS)
        self.assertNotIn('data', access.KEY_GROUPS)
        self.assertFalse([op.name for op in operations.OPS if 'table' in op.name])


if __name__ == '__main__':
    unittest.main()
