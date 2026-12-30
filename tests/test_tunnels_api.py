"""The Tunnels routes of manage_api.py: they validate their input and pass it to the ats CLI, and nothing else.

    python3 -m unittest tests.test_tunnels_api -v      (from the repo root)
"""
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_manage_api import Base, H  # noqa: E402

import activity  # noqa: E402
import manage_api  # noqa: E402

TOKEN = 'T' * 40
TUNNEL = '0123abcd-0000-4000-8000-000000000001'


class TunnelRoutes(Base):
    def sent(self, op):
        return [json.loads(c['stdin'] or '{}') for c in self.calls() if c['argv'][1] == op]

    def test_listing_and_reading_tunnels(self):
        self.assertEqual(self.c.get('/api/manage/tunnels').status_code, 200)
        self.assertEqual(self.c.get('/api/manage/tunnels?status=1').status_code, 200)
        self.assertEqual(self.sent('tunnels.list'), [{'status': False}, {'status': True}])
        self.assertEqual(self.c.get('/api/manage/tunnels/' + TUNNEL).status_code, 200)
        self.assertEqual(self.sent('tunnels.get'), [{'id': TUNNEL}])
        self.assertEqual(self.c.get('/api/manage/tunnels/bad%20id').status_code, 400)

    def test_creating_setting_up_and_deleting_run_as_jobs(self):
        r = self.c.post('/api/manage/tunnels', json={'name': 'edge', 'account': 'abcd1234', 'default': True}, headers=H)
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.wait_job(self.j(r)['data']['job_id'])['status'], 'done')
        self.assertEqual(self.sent('tunnels.create'), [{'name': 'edge', 'account': 'abcd1234', 'default': True}])
        r = self.c.post('/api/manage/tunnels/setup', json={'token': ' ' + TOKEN + ' ', 'name': 'home', 'account_id': 'a' * 32}, headers=H)
        self.assertEqual(r.status_code, 202)
        self.wait_job(self.j(r)['data']['job_id'])
        self.assertEqual(self.sent('tunnels.setup'), [{'name': 'home', 'token': TOKEN, 'account_id': 'a' * 32}])
        r = self.c.delete('/api/manage/tunnels/' + TUNNEL, json={'confirm': 'edge'}, headers=H)
        self.assertEqual(r.status_code, 202)
        self.wait_job(self.j(r)['data']['job_id'])
        self.assertEqual(self.sent('tunnels.delete'), [{'id': TUNNEL, 'confirm': 'edge'}])

    def test_the_other_tunnel_controls(self):
        u = '/api/manage/tunnels/' + TUNNEL
        self.assertEqual(self.c.patch(u, json={'name': 'renamed'}, headers=H).status_code, 200)
        self.assertEqual(self.c.post(u + '/default', json={}, headers=H).status_code, 200)
        for action in ('start', 'stop', 'restart'):
            self.assertEqual(self.c.post(u + '/action', json={'action': action}, headers=H).status_code, 200)
        self.assertEqual(self.c.post('/api/manage/tunnels/adopt', json={'config': '/etc/cloudflared/config.yml', 'service': 'cloudflared', 'name': 'home'}, headers=H).status_code, 200)
        self.assertEqual(self.sent('tunnels.rename'), [{'id': TUNNEL, 'name': 'renamed'}])
        self.assertEqual([x['action'] for x in self.sent('tunnels.action')], ['start', 'stop', 'restart'])
        self.assertEqual(self.sent('tunnels.adopt'), [{'config': '/etc/cloudflared/config.yml', 'service': 'cloudflared', 'name': 'home'}])

    def test_setting_the_account_of_a_tunnel(self):
        u = '/api/manage/tunnels/' + TUNNEL + '/account'
        for account in ('abcd1234', None):
            self.assertEqual(self.c.post(u, json={'account': account}, headers=H).status_code, 200)
        self.assertEqual(self.sent('tunnels.account'), [{'id': TUNNEL, 'account': 'abcd1234'}, {'id': TUNNEL, 'account': None}])
        self.assertEqual(self.c.post(u, json={}, headers=H).status_code, 400)
        self.assertEqual(activity.classify('POST', u, {})[0], 'tunnel_account_changed')

    def test_the_page_is_told_when_the_account_id_is_needed(self):
        # manage.js asks for the ID on code 'denied'; any code this module does not know used to arrive as 'failed'.
        line = json.dumps({'t': 'result', 'ok': False, 'code': 'denied', 'error': 'The token works but ...'})
        with patch.object(manage_api.subprocess, 'run', return_value=SimpleNamespace(stdout=line + '\n', stderr='', returncode=1)):
            r = self.c.post('/api/manage/cloudflare/accounts/check', json={'token': TOKEN}, headers=H)
        self.assertEqual((r.status_code, self.j(r)['code']), (422, 'denied'))
        self.assertEqual(manage_api._clean_result({'ok': False, 'code': 'denied', 'error': 'x'})['code'], 'denied')

    def test_bad_input_never_reaches_the_cli(self):
        u = '/api/manage/tunnels/' + TUNNEL
        bad = [('post', '/api/manage/tunnels', {'name': 'x y', 'account': 'abcd1234'}),
               ('post', '/api/manage/tunnels', {'name': 'ok', 'account': 'not-an-account'}),
               ('post', '/api/manage/tunnels', {'name': 'ok', 'account': 'abcd1234', 'extra': 1}),
               ('post', '/api/manage/tunnels/setup', {'token': 'short'}),
               ('post', '/api/manage/tunnels/adopt', {'config': 'relative.yml', 'service': 'cloudflared'}),
               ('post', '/api/manage/tunnels/adopt', {'config': '/etc/x.yml', 'service': 'a; reboot'}),
               ('patch', u, {'name': '../x'}), ('post', u + '/action', {'action': 'reload'}),
               ('delete', u, {'confirm': 'a b'}),
               ('post', '/api/manage/cloudflare/accounts', {'token': TOKEN, 'account_id': 'xyz'}),
               ('post', '/api/manage/cloudflare/accounts', {'token': TOKEN, 'label': '\x00'}),
               ('patch', '/api/manage/cloudflare/accounts/abcd1234', {}),
               ('delete', '/api/manage/cloudflare/accounts/ABCD', {})]
        for method, url, body in bad:
            self.assertEqual(getattr(self.c, method)(url, json=body, headers=H).status_code, 400, (method, url, body))
        self.assertEqual([c['argv'][1] for c in self.calls()], [])
        self.assertEqual(self.c.post('/api/manage/tunnels', json={'name': 'ok', 'account': 'abcd1234'}).status_code, 403)   # CSRF header

    def test_accounts_pass_the_token_on_stdin_only(self):
        self.assertEqual(self.c.post('/api/manage/cloudflare/accounts/check', json={'token': TOKEN}, headers=H).status_code, 200)
        self.assertEqual(self.c.post('/api/manage/cloudflare/accounts', json={'token': TOKEN, 'label': 'Home', 'account_id': 'b' * 32}, headers=H).status_code, 200)
        self.assertEqual(self.c.patch('/api/manage/cloudflare/accounts/abcd1234', json={'label': 'Work'}, headers=H).status_code, 200)
        self.assertEqual(self.c.post('/api/manage/cloudflare/accounts/abcd1234/refresh', json={}, headers=H).status_code, 200)
        self.assertEqual(self.c.delete('/api/manage/cloudflare/accounts/abcd1234?force=1', headers=H).status_code, 200)
        self.assertEqual(self.c.get('/api/manage/cloudflare/accounts').status_code, 200)
        for c in self.calls():
            self.assertNotIn(TOKEN, ' '.join(c['argv']))
        self.assertEqual(self.sent('cloudflare.accounts.add'), [{'token': TOKEN, 'label': 'Home', 'account_id': 'b' * 32}])
        self.assertEqual(self.sent('cloudflare.accounts.remove'), [{'id': 'abcd1234', 'force': True}])

    def test_deploy_patch_and_cloudflare_routes_carry_the_tunnel(self):
        r = self.c.post('/api/manage/services', json={'name': 'web', 'domain': 'web.example.com', 'repo_url': 'https://github.com/o/r.git', 'tunnel': TUNNEL}, headers=H)
        self.assertEqual(r.status_code, 202)
        self.wait_job(self.j(r)['data']['job_id'])
        self.assertEqual(self.sent('services.deploy')[0]['tunnel'], TUNNEL)
        self.assertEqual(self.c.patch('/api/manage/services/web', json={'tunnel': 'edge'}, headers=H).status_code, 200)
        self.assertEqual(self.sent('services.config.set')[0], {'name': 'web', 'tunnel': 'edge'})
        self.assertEqual(self.c.post('/api/manage/services', json={'name': 'w2', 'domain': 'w2.example.com', 'repo_url': 'https://github.com/o/r.git', 'tunnel': 'a b'}, headers=H).status_code, 400)
        self.c.get('/api/manage/cloudflare?tunnel=edge')
        self.c.get('/api/manage/cloudflare/config?tunnel=edge')
        self.c.get('/api/manage/cloudflare/backups?tunnel=edge')
        self.c.post('/api/manage/cloudflare/sync', json={'tunnel': 'edge'}, headers=H)
        self.c.post('/api/manage/cloudflare/restart', json={'tunnel': 'edge'}, headers=H)
        for op in ('cloudflare.status', 'cloudflare.config.get', 'cloudflare.config.backups', 'cloudflare.sync', 'cloudflare.restart'):
            self.assertEqual(self.sent(op), [{'tunnel': 'edge'}], op)
        self.c.get('/api/manage/cloudflare')
        self.assertEqual(self.sent('cloudflare.status')[-1], {})                 # no tunnel: the server's default one
        self.assertEqual(self.c.get('/api/manage/cloudflare?tunnel=a%20b').status_code, 400)

    def test_tunnel_changes_are_recorded_in_the_activity_log_without_the_token(self):
        self.assertEqual(activity.classify('POST', '/api/manage/tunnels', {'name': 'edge'}), ('tunnel_created', 'edge'))
        self.assertEqual(activity.classify('POST', '/api/manage/tunnels/setup', {'name': 'home', 'token': TOKEN}), ('tunnel_created', 'home'))
        self.assertEqual(activity.classify('DELETE', '/api/manage/tunnels/' + TUNNEL, {'confirm': 'edge'}), ('tunnel_deleted', 'edge'))
        self.assertEqual(activity.classify('POST', '/api/manage/cloudflare/accounts', {'token': TOKEN, 'label': 'Home'}), ('cloudflare_account_added', 'Home'))
        self.assertIsNone(activity.classify('POST', '/api/manage/cloudflare/accounts/check', {'token': TOKEN}))


if __name__ == '__main__':
    unittest.main()
