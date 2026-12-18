"""Fixes from the full code review that have no better home: audit targets, job locks and the AI year's completeness."""
import unittest

import activity
import ai_sessions


class AuditTargetTests(unittest.TestCase):
    def test_a_deleted_backup_is_named_by_its_file_or_id(self):
        self.assertEqual(activity.classify('DELETE', '/api/manage/backups', {'filename': 'site-2026.tar.gz', 'source': 'local'}),
                         ('service_backup_deleted', 'site-2026.tar.gz'))
        self.assertEqual(activity.classify('DELETE', '/api/manage/backups', {'id': 42}), ('service_backup_deleted', '42'))
        self.assertEqual(activity.classify('DELETE', '/api/manage/backups', {'id': True}), ('service_backup_deleted', None))

    def test_single_field_rules_still_work(self):
        self.assertEqual(activity.classify('POST', '/api/manage/backups', {'name': 'shop'}), ('service_backup_created', 'shop'))


class YearCompletenessTests(unittest.TestCase):
    def test_full_capped_and_short_years_are_told_apart(self):
        day = {'2026-12-01': {'total': 5, 'claude': 5}}
        self.assertEqual(ai_sessions._add_history({}, {'history': {'days': day}}), 'full')
        self.assertEqual(ai_sessions._add_history({}, {'history': {'days': day, 'capped': True}}), 'capped')
        self.assertEqual(ai_sessions._add_history({}, {'days': [{'day': '2026-12-01', 'total': 5}]}), 'short')
        self.assertEqual(ai_sessions._add_history({}, {}), 'short')            # an ATS that sends no token use at all


if __name__ == '__main__':
    unittest.main()
