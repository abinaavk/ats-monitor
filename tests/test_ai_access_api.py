"""Settings → AI access: the owner's rules for AI sessions (ats-ai), the approval queue and the banner's poll."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_fleet_api


class AiAccessTests(test_fleet_api.FleetBase):
    def put(self, body):
        return self.client.put('/api/ai-access', json=body, headers=self.csrf())

    def test_routes_need_a_session_and_changes_need_the_token(self):
        outsider = self.app.test_client()
        for method, path in (('get', '/api/ai-access'), ('get', '/api/ai-access/pending'), ('put', '/api/ai-access'),
                             ('post', '/api/ai-access/requests/0123456789ab')):
            self.assertEqual(getattr(outsider, method)(path).status_code, 401, path)
            if method != 'get':
                self.assertEqual(getattr(self.client, method)(path, json={}).status_code, 403, path)

    def test_off_by_default_then_rules_round_trip_and_are_audited(self):
        data = self.client.get('/api/ai-access').json
        self.assertFalse(data['policy']['enabled'])
        self.assertEqual([g['id'] for g in data['groups']], ['read', 'create', 'edit', 'deploy', 'control', 'delete'])
        self.assertIn('services.deploy', data['groups'][1]['operations'])
        r = self.put({'enabled': True, 'rules': {'delete': 'off'}})
        self.assertEqual(r.status_code, 200, r.json)
        policy = self.client.get('/api/ai-access').json['policy']
        self.assertEqual((policy['enabled'], policy['rules']['delete'], policy['rules']['create']), (True, 'off', 'allow'))
        entry = next(a for a in self.audit() if a['action'] == 'ai_access_changed')
        self.assertIn('turned on', entry['detail'])
        self.assertIn('delete ask → off', entry['detail'])

    def test_bad_rules_are_400(self):
        for bad in ({'enabled': 'yes'}, {'rules': {'create': 'maybe'}}, {'rules': {'root': 'allow'}}, {'rules': {'secrets': 'ask'}}):
            self.assertEqual(self.put(bad).status_code, 400, bad)

    def test_a_pending_request_shows_in_the_poll_and_can_be_approved_once(self):
        import ats_ai_access as ai
        entry = ai.record(self.primary, 'services.deploy', {'name': 'shop', 'env': {'KEY': 'secret-value'}}, 'create', 'pending', 'claude-code')
        pending = self.client.get('/api/ai-access/pending').json['pending']
        self.assertEqual([p['id'] for p in pending], [entry['id']])
        self.assertNotIn('secret-value', str(pending))
        r = self.post(f"/api/ai-access/requests/{entry['id']}", {'approve': True})
        self.assertEqual((r.status_code, r.json['request']['status']), (200, 'approved'))
        self.assertEqual(self.client.get('/api/ai-access/pending').json['pending'], [])
        self.assertEqual(self.post(f"/api/ai-access/requests/{entry['id']}", {'approve': False}).status_code, 400)   # already decided
        self.assertTrue(any(a['action'] == 'ai_request_approved' and 'shop' in (a['detail'] or '') for a in self.audit()))

    def test_bad_decisions_are_400(self):
        self.assertEqual(self.post('/api/ai-access/requests/0123456789ab', {'approve': True}).status_code, 400)      # unknown
        self.assertEqual(self.post('/api/ai-access/requests/0123456789ab', {'approve': 'yes'}).status_code, 400)
        self.assertEqual(self.post('/api/ai-access/requests/NOT-AN-ID', {'approve': True}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
