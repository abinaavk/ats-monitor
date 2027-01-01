"""The Databases routes (databases_api.py): they check their input and pass it to the ats CLI, and nothing else.

    python3 -m unittest tests.test_databases_api -v      (from the repo root)
"""
import glob
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import activity  # noqa: E402
import databases_api  # noqa: E402
import manage_api  # noqa: E402

U = '/api/manage/databases'
ADDRESS = 'postgresql://app:pa55-word@db.example.com/shop'


class DatabaseRoutes(Base):
    def setUp(self):
        super().setUp()
        self.app = __import__('flask').Flask(__name__)
        self.app.register_blueprint(manage_api.bp)
        self.app.register_blueprint(databases_api.bp)
        self.c = self.app.test_client()

    def sent(self, op):
        return [json.loads(c['stdin'] or '{}') for c in self.calls() if c['argv'][1] == op]

    def send(self, method, path, body, status):
        r = getattr(self.c, method)(U + path, json=body, headers=H)
        self.assertEqual(r.status_code, status, r.get_data(as_text=True))
        if status == 202:
            self.assertEqual(self.wait_job(self.j(r)['data']['job_id'])['status'], 'done')
        return r

    def test_each_action_reaches_its_operation_with_what_was_asked(self):
        for method, path, body, status, op, args in (
                ('post', '/setup', {}, 202, 'setup', {}),
                ('post', '/setup', {'storage': '/mnt/ssd'}, 202, 'setup', {'storage': '/mnt/ssd'}),
                ('post', '/engine', {'action': 'restart'}, 202, 'engine', {'action': 'restart'}),
                ('put', '/address', {'domain': 'Database.Example.com', 'tunnel': 't1'}, 202, 'host', {'domain': 'database.example.com', 'tunnel': 't1'}),
                ('post', '/db', {'name': 'notes'}, 200, 'create', {'name': 'notes'}),
                ('patch', '/db/notes', {'name': 'club-notes'}, 200, 'rename', {'name': 'notes', 'new_name': 'club-notes'}),
                ('post', '/db/notes/secret', {'access': 'read', 'action': 'reset'}, 200, 'secret', {'name': 'notes', 'access': 'read', 'action': 'reset'}),
                ('put', '/db/notes/limits', {'seconds': 5, 'rows': 200}, 200, 'limits', {'name': 'notes', 'seconds': 5, 'rows': 200}),
                ('put', '/db/notes/public', {'on': True}, 202, 'public', {'name': 'notes', 'on': True}),
                ('post', '/db/notes/links', {'service': 'shop', 'variable': 'DB_URL', 'replace': True}, 202, 'link', {'name': 'notes', 'service': 'shop', 'access': 'write', 'variable': 'DB_URL', 'replace': True}),
                ('delete', '/db/notes/links/shop', None, 202, 'unlink', {'name': 'notes', 'service': 'shop'}),
                ('put', '/db/notes/used-by', {'others': [{'server': 'Second server', 'service': 'blog'}]}, 200, 'used_by', {'name': 'notes', 'others': [{'server': 'Second server', 'service': 'blog'}]}),
                ('post', '/db/notes/backup', {'gdrive': True}, 202, 'backup', {'name': 'notes', 'gdrive': True, 'scheduled': False}),
                ('post', '/db/notes/restore', {'backup_id': 7, 'confirm': 'notes'}, 202, 'restore', {'name': 'notes', 'backup_id': 7, 'confirm': 'notes'}),
                ('post', '/revive', {'name': 'old', 'backup_id': 7}, 202, 'revive', {'name': 'old', 'backup_id': 7}),
                ('post', '/revive', {'name': 'old', 'file': '/home/me/x.dump'}, 202, 'revive', {'name': 'old', 'file': '/home/me/x.dump'}),
                ('put', '/rewind', {'on': True, 'days': 3, 'gigabytes': 20}, 202, 'rewind.set', {'on': True, 'days': 3, 'gigabytes': 20}),
                ('put', '/rewind', {'on': False}, 202, 'rewind.set', {'on': False}),
                ('post', '/db/notes/rewind', {'at': 1798790400.5, 'into': 'notes-before'}, 202, 'rewind', {'name': 'notes', 'at': 1798790400.5, 'into': 'notes-before'}),
                ('post', '/db/notes/rewind', {'at': 1798790400, 'confirm': 'notes'}, 202, 'rewind', {'name': 'notes', 'at': 1798790400, 'confirm': 'notes'}),
                ('delete', '/backups', {'id': 7}, 200, 'backup.delete', {'id': 7}),
                ('delete', '/db/notes', {'confirm': 'notes'}, 202, 'delete', {'name': 'notes', 'confirm': 'notes'}),
                ('put', '/where/shop', {'kind': 'external', 'server': 'home', 'engine': 'postgres'}, 200, 'where.set', {'service': 'shop', 'kind': 'external', 'engine': 'postgres', 'server': 'home'})):
            with self.subTest(method=method, path=path):
                self.send(method, path, body, status)
                self.assertEqual(self.sent('databases.' + op)[-1], args)

    def test_reading(self):
        for path, op, args in (('', 'list', {'refresh': False}), ('?refresh=1', 'list', {'refresh': True}), ('/backups', 'backups', {'drive': False}),
                               ('/backups?name=notes&drive=1', 'backups', {'name': 'notes', 'drive': True}), ('/backups/part?id=3&index=2', 'backup.read', {'id': 3, 'index': 2}),
                               ('/where/shop', 'where', {'service': 'shop'})):
            self.assertEqual(self.c.get(U + path).status_code, 200, path)
            self.assertEqual(self.sent('databases.' + op)[-1], args)

    def test_bad_input_never_reaches_the_cli(self):
        for method, path, body in (
                ('post', '/db', {'name': 'Notes'}), ('post', '/db', {'name': 'a; drop'}), ('post', '/db', {'name': 'x' * 41}), ('post', '/db', {'name': 5}), ('post', '/db', {'name': 'ok', 'owner': 'me'}),
                ('patch', '/db/notes', {}), ('patch', '/db/NOTES', {'name': 'ok'}), ('post', '/setup', {'storage': 'relative'}), ('post', '/setup', {'storage': '/srv/../etc'}),
                ('post', '/engine', {'action': 'stop'}), ('put', '/address', {'domain': 'not a host'}), ('post', '/db/notes/secret', {'access': 'all', 'action': 'reset'}),
                ('post', '/db/notes/secret', {'access': 'write'}), ('put', '/db/notes/limits', {'seconds': 0, 'rows': 10}), ('put', '/db/notes/limits', {'seconds': 5, 'rows': 10001}),
                ('put', '/db/notes/public', {'on': 'yes'}), ('post', '/db/notes/links', {'service': '../x'}), ('post', '/db/notes/links', {'service': 'shop', 'variable': 'A B'}),
                ('put', '/db/notes/used-by', {'others': 'shop'}), ('put', '/db/notes/used-by', {'others': [{'server': 'a'}]}), ('post', '/db/notes/backup', {'gdrive': 1}),
                ('post', '/db/notes/restore', {'backup_id': 7}), ('post', '/revive', {'name': 'old'}), ('post', '/revive', {'name': 'old', 'backup_id': 1, 'file': '/x'}),
                ('put', '/rewind', {}), ('put', '/rewind', {'on': True, 'days': 31}), ('put', '/rewind', {'on': True, 'gigabytes': 'x'}), ('put', '/rewind', {'on': 1}),
                ('post', '/db/notes/rewind', {'at': 1e9}), ('post', '/db/notes/rewind', {'at': '14:30', 'into': 'x'}), ('post', '/db/notes/rewind', {'at': True, 'into': 'x'}),
                ('post', '/db/notes/rewind', {'at': 1e9, 'into': 'x', 'confirm': 'notes'}), ('post', '/db/notes/rewind', {'at': 1e9, 'into': 'X Y'}),
                ('delete', '/backups', {'id': 'x'}), ('delete', '/db/notes', {}), ('put', '/where/shop', {'kind': 'managed'}), ('put', '/where/shop', {'kind': 'external', 'url': 'not an address'}),
                ('put', '/where/shop', {'kind': 'external', 'server': '<b>'})):
            with self.subTest(path=path, body=body):
                r = getattr(self.c, method)(U + path, json=body, headers=H)
                self.assertEqual((r.status_code, self.j(r)['code']), (400, 'validation'))
        self.assertEqual(self.calls(), [])

    def test_changes_need_the_pages_own_header(self):
        self.assertEqual(self.c.post(U + '/db', json={'name': 'notes'}).status_code, 403)
        self.assertEqual(self.c.delete(U + '/db/notes', json={'confirm': 'notes'}).status_code, 403)
        self.assertEqual(self.calls(), [])

    def test_operations_that_answer_with_a_secret_never_run_as_jobs(self):
        self.send('post', '/db', {'name': 'notes'}, 200)
        self.send('post', '/db/notes/secret', {'access': 'write', 'action': 'reset'}, 200)
        self.assertEqual(os.listdir(manage_api.jobs_dir()), [])

    def test_a_connection_address_is_not_left_on_disk(self):
        self.send('put', '/where/shop', {'kind': 'external', 'server': 'home', 'url': ADDRESS, 'variable': 'DB_URL'}, 202)
        self.assertEqual(self.sent('databases.where.set')[-1]['url'], ADDRESS)
        for path in glob.glob(os.path.join(manage_api.jobs_dir(), '*', '*')):
            if not path.endswith('log.ndjson') and not path.endswith('meta.json'):       # the stub answers with its arguments; ATS does not
                with open(path) as stream:
                    self.assertNotIn('pa55-word', stream.read(), path)

    def test_the_activity_page_names_the_database_and_never_a_secret(self):
        self.assertEqual(activity.classify('POST', U + '/db', {'name': 'notes'}), ('database_created', 'notes'))
        self.assertEqual(activity.classify('DELETE', U + '/db/notes', {'confirm': 'notes'}), ('database_deleted', 'notes'))
        self.assertEqual(activity.classify('POST', U + '/db/notes/secret', {'access': 'write', 'action': 'reset'}), ('database_secret_changed', 'notes'))
        self.assertEqual(activity.classify('POST', U + '/db/notes/rewind', {'at': 1e9, 'confirm': 'notes'}), ('database_rewound', 'notes'))
        self.assertEqual(activity.classify('PUT', U + '/where/shop', {'kind': 'external', 'url': ADDRESS}), ('service_data_location_set', 'shop'))


if __name__ == '__main__':
    unittest.main()
