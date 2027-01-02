"""Fleet overview, updates, rotation, pairing codes, webhook mappings, alerts, registry backups and the audit trail.

The Global here is a real TLS listener from ATS in this process, so these exercise the real signed channel. The
two things that would touch the machine running the tests (updating the ATS checkout, the pairing file) are patched.
"""
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import activity
import ats_notify
import ats_update
import fleet_api
import security
import servers_api
import test_servers


class FleetBase(unittest.TestCase):
    setUp_servers = test_servers.ServersTests.setUp

    def setUp(self):
        self.setUp_servers()
        pairing = patch('ats_server_cli.default_pairing_path', return_value=self.root / 'pairing' / 'pairing.json')
        pairing.start()
        self.addCleanup(pairing.stop)
        fleet_api._refresh['at'] = 0.0
        self.token = self.client.get('/api/settings').json['csrf_token']
        self.sid = self.node['id']

    def csrf(self):
        return {'X-CSRF-Token': self.token}

    def post(self, path, body=None, **kwargs):
        return self.client.post(path, json=body if body is not None else {}, headers=self.csrf(), **kwargs)

    def audit(self):
        return self.client.get('/api/settings/devices').json['audit']


class AccessTests(FleetBase):
    def test_every_route_needs_a_session_and_changes_need_the_anti_csrf_token(self):
        outsider = self.app.test_client()
        for method, path in (('get', '/api/fleet'), ('post', '/api/fleet/refresh'), ('get', '/api/alerts'), ('put', '/api/alerts'), ('post', '/api/alerts/test'),
                             ('get', '/api/registry-backup'), ('post', '/api/registry-backup'), ('post', '/api/registry-backup/offsite'), ('post', f'/api/servers/{self.sid}/update'),
                             ('post', f'/api/servers/{self.sid}/rotate'), ('post', '/api/servers/pair-code'), ('post', f'/api/servers/{self.sid}/mappings'),
                             ('delete', '/api/mappings/o/r'), ('post', '/api/mappings/o/r/test')):
            self.assertEqual(getattr(outsider, method)(path).status_code, 401, path)
            if method != 'get':
                self.assertEqual(getattr(self.client, method)(path, json={}).status_code, 403, path)        # signed in, but no token
        self.assertEqual(self.client.get('/api/fleet').status_code, 200)

    def test_a_global_registry_or_unconfigured_local_is_refused_politely(self):
        with patch.object(servers_api, 'registry', return_value=None), patch.object(fleet_api, 'registry', return_value=None):
            response = self.client.get('/api/fleet')
        self.assertEqual(response.status_code, 503)
        self.assertIn('server configure', response.json['error'])


class OverviewTests(FleetBase):
    def test_an_update_settles_what_the_server_found_before_it(self):
        row = lambda: {s['id']: s for s in self.client.get('/api/fleet').json['servers']}[self.sid]
        was = lambda at, **more: self.primary.kv_set('fleet_state', {self.sid: {'status': 'up', 'last_ok': at, 'metrics': dict({'at': at, 'ats': 'aaaaaaa', 'companion': 'ccccccc', 'update_waiting': {'ats': 'bbbbbbb', 'companion': None}}, **more)}})
        part = lambda before, after, changed=True, **more: dict({'changed': changed, 'before': before, 'after': after, 'commits': ['One'] if changed else []}, **more)
        was(time.time() - 30)
        self.assertEqual(row()['outdated_reasons'], ['ATS aaaaaaa → bbbbbbb'])
        with patch.object(fleet_api, 'remote', return_value={'ats': part('aaaaaaa', 'ddddddd'), 'companion': part('ccccccc', 'ccccccc', False), 'restart': True}):
            self.assertEqual(self.post(f'/api/servers/{self.sid}/update').status_code, 200)
        self.assertEqual((row()['metrics']['ats'], row()['outdated']), ('ddddddd', False))                       # at once, before that server was looked at again
        was(time.time() + 1, ats='ddddddd')
        self.assertFalse(row()['outdated'])                                                                     # it repeats for up to an hour what it found before
        was(time.time() + 1, ats='aaaaaaa')
        self.assertTrue(row()['outdated'])                                                                      # the new version did not stay up and was put back
        kept = self.primary.kv_get('fleet_updated', {})
        self.primary.kv_set('fleet_updated', {sid: dict(one, at=one['at'] - fleet_api.LOOKS_AGAIN - 5) for sid, one in kept.items()})
        was(time.time(), ats='ddddddd', update_waiting={'ats': 'eeeeeee'})
        self.assertEqual(row()['outdated_reasons'], ['ATS ddddddd → eeeeeee'])                                  # by now it looked again

    def test_in_control_mode_the_end_of_the_job_settles_it(self):
        import outbox
        now, reply = time.time(), {'ok': True, 'data': {'ats': {'changed': True, 'before': 'aaaaaaa', 'after': 'bbbbbbb', 'commits': ['One']}}}
        with outbox.table(self.primary).db() as db:
            for name, state, at in (('one', 'done', now), ('two', 'sent', now + 1)):
                db.execute("INSERT INTO outbox(id,server_id,method,path,who,name,op,state,created,until,changed,reply) VALUES(?,?,'POST','/api/manage/ats/update','Administrator','ATS','ats.update.server',?,?,?,?,?)",
                           (name, self.sid, state, now, now + 600, at, json.dumps(reply) if state == 'done' else None))
        self.assertEqual(fleet_api.updated(self.primary), {})                                                   # beside ATS there are no such jobs
        with patch.object(fleet_api, 'CONTROL', True):
            self.assertEqual(fleet_api.updated(self.primary), {self.sid: (now, {'ats': 'bbbbbbb'}, ['ats'])})

    def test_going_back_and_a_newer_version_are_still_offered(self):
        done = lambda result, waiting, **runs: fleet_api.since_update(dict({'at': 10, 'update_waiting': waiting}, **runs), (5, *fleet_api._brought(result)))['update_waiting']
        back = {'ats': {'changed': True, 'before': 'bbbbbbb', 'after': 'aaaaaaa', 'commits': []}}
        self.assertEqual(done(back, {'ats': 'bbbbbbb'}, ats='aaaaaaa'), {'ats': 'bbbbbbb'})
        release = {'ats': {'changed': True, 'before': 'v1.1.0', 'after': 'v1.2.0', 'commits': [], 'release': True}}
        self.assertEqual(done(release, {'ats': 'v1.2.0'}, ats='v1.2.0'), {'ats': None})
        self.assertEqual(done(release, {'ats': 'v1.10.0'}, ats='v1.2.0'), {'ats': 'v1.10.0'})
        self.assertEqual(fleet_api.since_update(None, None), None)

    def test_overview_reports_state_age_and_which_servers_are_outdated(self):
        now = time.time()
        local = self.primary.node()['id']
        import ats_status
        mine = ats_status.repo_info(Path(ats_status.__file__).parent).get('short')
        # an old commit of this very ATS: only a Global really behind is outdated (a hash merely different is not)
        import subprocess
        oldest = subprocess.run(['git', '-C', str(Path(ats_status.__file__).parent), 'rev-list', '--max-parents=0', 'HEAD'],
                                capture_output=True, text=True).stdout.split()[0][:7]
        self.primary.kv_set('fleet_state', {
            self.sid: {'status': 'up', 'since': now - 50, 'last_ok': now, 'error': None, 'metrics': {'at': now, 'cpu': 5.0, 'memory': 40.0, 'disk': 55.0, 'ats': oldest, 'companion': 'def5678'}},
            local: {'status': 'up', 'metrics': {'at': now, 'cpu': 1.0, 'memory': 20.0, 'disk': 30.0, 'ats': mine}}})
        self.primary.kv_set('fleet_events', [{'at': now - 5, 'kind': 'down', 'name': 'X', 'message': 'X is unreachable'}])
        data = self.client.get('/api/fleet').json
        by_id = {s['id']: s for s in data['servers']}
        self.assertTrue(by_id[self.sid]['outdated'] and by_id[self.sid]['updatable'])
        self.assertFalse(by_id[local]['outdated'])
        self.assertTrue(by_id[local]['updatable'])          # this server updates itself from its own row (ats.update)
        self.assertFalse(data['watcher']['stale'])
        self.assertEqual(data['events'][0]['kind'], 'down')
        text = json.dumps(data)
        for private in (self.node['secret'], 'secret'):
            self.assertNotIn(private, text)

    def test_a_global_that_cannot_tell_its_version_or_runs_an_old_companion_is_offered_the_update(self):
        # server2 reported no ATS version (git refused a root-run checkout) and so never showed an Update button; an old
        # companion left its Deploys & health and resource figures empty without any hint.
        import ats_status
        now, mine = time.time(), ats_status.repo_info(Path(ats_status.__file__).parent).get('short')
        monitor = ats_status.repo_info(Path(fleet_api.__file__).resolve().parent).get('short')
        for metrics, expected in (({'ats': None, 'companion': monitor}, 'ATS there cannot tell its version'),
                                  ({'ats': mine, 'companion': 'adb4710'}, f'Monitor companion adb4710 → {monitor}'),
                                  ({'ats': mine, 'companion': monitor}, None)):
            with self.subTest(metrics=metrics):
                self.primary.kv_set('fleet_state', {self.sid: {'status': 'up', 'last_ok': now, 'metrics': dict(metrics, at=now)}})
                server = {s['id']: s for s in self.client.get('/api/fleet').json['servers']}[self.sid]
                if expected and mine and monitor:
                    self.assertTrue(server['outdated']); self.assertIn(expected, server['outdated_reasons'])
                elif mine and monitor:
                    self.assertFalse(server['outdated'])

    def test_in_control_mode_a_server_is_never_compared_with_the_monitors_own_code(self):
        now = time.time()
        for metrics, outdated, known in (({'ats': 'aaaaaaa', 'update_waiting': {'ats': 'bbbbbbb'}}, True, True), ({'ats': 'aaaaaaa', 'update_waiting': {'ats': None}}, False, True),
                                         ({'ats': 'aaaaaaa'}, False, False)):
            with self.subTest(metrics=metrics), patch.object(fleet_api, 'CONTROL', True):
                self.primary.kv_set('fleet_state', {self.sid: {'status': 'up', 'last_ok': now, 'metrics': dict(metrics, at=now)}})
                data = self.client.get('/api/fleet').json
                server = {s['id']: s for s in data['servers']}[self.sid]
                self.assertEqual((server['outdated'], server['version_known'], server['updatable']), (outdated, known, True))
                self.assertIsNone(data['current']['short'])

    def test_connecting_and_disconnecting_show_at_once(self):
        shown = lambda: {s['id']: s['status'] for s in self.client.get('/api/fleet').json['servers']}[self.sid]
        self.primary.kv_set('fleet_state', {self.sid: {'status': 'up', 'metrics': None}})
        self.primary.connection(self.sid, 'disconnect')
        self.assertEqual(shown(), 'disabled')                         # the watcher's last look, up to a minute old, still says up
        self.primary.connection(self.sid, 'reconnect')
        self.assertEqual(shown(), 'up')
        self.primary.kv_set('fleet_state', {self.sid: {'status': 'disabled', 'metrics': None}})
        self.assertEqual(shown(), 'unknown')

    def test_without_watcher_data_the_overview_says_so(self):
        data = self.client.get('/api/fleet').json
        self.assertTrue(data['watcher']['stale'])
        self.assertTrue(all(s['status'] == 'unknown' for s in data['servers']))

    def test_refresh_probes_the_real_global_over_the_signed_channel_and_is_rate_limited(self):
        data = self.post('/api/fleet/refresh').json
        remote = data['servers'][self.sid]
        self.assertEqual(remote['status'], 'up')
        self.assertTrue(0 <= remote['metrics']['cpu'] <= 100 and remote['metrics']['ats'])
        self.assertEqual(data['servers'][self.primary.node()['id']]['status'], 'up')
        self.assertIsNone(self.primary.kv_get('fleet_state'))                      # a refresh saves nothing
        again = self.post('/api/fleet/refresh')
        self.assertEqual(again.status_code, 429)
        self.assertIn('wait', again.json['error'])

    def test_refresh_shows_a_down_global_plainly(self):
        self.http.shutdown()
        self.http.server_close()
        data = self.post('/api/fleet/refresh').json['servers'][self.sid]
        self.assertEqual(data['status'], 'down')
        self.assertTrue(data['error'])


class UpdateAndRotationTests(FleetBase):
    def test_update_goes_through_the_signed_channel_and_is_audited(self):
        done = {'ats': {'changed': True, 'before': 'aaaaaaa', 'after': 'bbbbbbb', 'commits': ['Fix'], 'detached': False}, 'restart': True}
        with patch.object(ats_update, 'update', return_value=done) as update:
            response = self.post(f'/api/servers/{self.sid}/update', {'targets': 'ats'})
        self.assertEqual((response.status_code, response.json['result']['restart']), (200, True))
        update.assert_called_once_with('ats', restart=True)
        self.assertIn('server updated', self.audit()[0]['action'].replace('_', ' '))
        self.assertIn('ats', self.audit()[0]['detail'])

    def test_update_refuses_bad_targets_and_old_globals(self):
        self.assertEqual(self.post(f'/api/servers/{self.sid}/update', {'targets': 'rm -rf'}).status_code, 400)
        with patch.object(ats_update, 'update', side_effect=ats_update.UpdateError('ats: the checkout has local changes; commit or discard them first')):
            response = self.post(f'/api/servers/{self.sid}/update')
        self.assertEqual(response.status_code, 400)
        self.assertIn('local changes', response.json['error'])

    def test_the_local_updates_through_its_cli_and_restarts_itself_and_ats(self):
        import manage_api
        local_id = self.primary.node()['id']
        done = {'ats': {'changed': True, 'before': 'aaaaaaa', 'after': 'bbbbbbb', 'commits': []}, 'restart': ['ats.service', 'monitor.service']}
        with patch.object(manage_api, 'ats_call', return_value=done) as call, patch.object(fleet_api, 'own_unit', return_value='monitor.service'):
            response = self.post(f'/api/servers/{local_id}/update')
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(call.call_args[0][:2], ('ats.update', {'also_restart': ['monitor.service']}))
        self.assertTrue(response.json['result']['local'])
        self.assertIs(response.json['result']['restart'], True)
        self.assertIn('restarting', self.audit()[0]['detail'])

    def test_the_local_says_when_it_is_current_or_too_old_for_the_button(self):
        import manage_api
        local_id = self.primary.node()['id']
        with patch.object(manage_api, 'ats_call', return_value={'ats': {'changed': False}, 'restart': []}):
            response = self.post(f'/api/servers/{local_id}/update')
        self.assertEqual((response.status_code, response.json['result']['restart']), (200, False))
        with patch.object(manage_api, 'ats_call', side_effect=manage_api.ApiError('unknown op ats.update')):
            response = self.post(f'/api/servers/{local_id}/update')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Update it once by hand', response.json['error'])
        with patch.object(manage_api, 'ats_call', side_effect=manage_api.ApiError('ats: the checkout has local changes; commit or discard them first', 'conflict')):
            response = self.post(f'/api/servers/{local_id}/update')
        self.assertIn('local changes', response.json['error'])

    def test_the_local_row_offers_update_and_says_when_a_restart_is_needed(self):
        with patch.object(ats_update, 'local_state', return_value={'unit': 'ats.service', 'stale': True}):
            rows = {s['local']: s for s in self.client.get('/api/fleet').json['servers']}
        self.assertTrue(rows[True]['updatable'])
        self.assertTrue(rows[True]['restart_needed'])
        self.assertFalse(rows[False]['restart_needed'])

    def test_rotation_swaps_the_key_on_both_sides_and_the_saved_one_still_works(self):
        old = self.node['secret']
        response = self.post(f'/api/servers/{self.sid}/rotate')
        self.assertEqual(response.status_code, 200, response.json)
        fresh = self.global_store.node()['secret']
        self.assertNotEqual(fresh, old)
        self.assertEqual(self.primary.server(self.sid)['secret'], fresh)
        self.assertTrue(self.client.get(f'/api/servers/{self.sid}/health').json['status'] == 'online')
        self.assertNotIn(fresh + old, json.dumps(response.json))
        self.assertNotIn(fresh, json.dumps(response.json))
        self.assertIn('key rotated', self.audit()[0]['action'].replace('_', ' '))

    def test_pairing_with_a_code_adds_the_server_without_a_key(self):
        other = test_servers.Store(self.root / 'fresh.db')
        other.configure('local', 'Fresh', webhook='fresh.example.com')
        code, _ = self.global_store.make_pair_code()
        with patch.object(servers_api, 'Store', return_value=other):
            response = self.post('/api/servers/pair-code', {'domain': self.origin, 'code': code, 'name': 'Via code'})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(other.server(self.sid)['name'], 'Via code')
        with patch.object(servers_api, 'Store', return_value=other):
            again = self.post('/api/servers/pair-code', {'domain': self.origin, 'code': code})
        self.assertEqual(again.status_code, 400)
        self.assertIn('wrong, already used or expired', again.json['error'])
        self.assertNotIn(self.node['secret'], again.get_data(as_text=True))


class MappingTests(FleetBase):
    def create(self, **extra):
        return self.post(f'/api/servers/{self.sid}/mappings', dict({'repository': 'Owner/Site', 'service': 'service', 'branch': 'main'}, **extra))

    def test_a_mapping_is_created_with_a_secret_shown_once_and_listed_without_it(self):
        response = self.create()
        self.assertEqual(response.status_code, 200, response.json)
        secret = response.json['secret']
        self.assertRegex(secret, '^[0-9a-f]{64}$')
        self.assertEqual((response.json['repository'], response.json['payload_url']), ('owner/site', 'https://hooks.example.com/webhook'))
        listing = self.client.get('/api/servers').get_data(as_text=True)
        self.assertIn('owner/site', listing)
        self.assertNotIn(secret, listing)
        self.assertEqual(self.primary_route('owner/site')['secret'], secret)
        again = self.create()
        self.assertEqual(again.status_code, 400)                                  # never silently replaced
        self.assertIn('already', again.json['error'])
        self.assertNotIn(secret, again.get_data(as_text=True))
        self.assertEqual(self.primary_route('owner/site')['secret'], secret)
        self.assertIn('already', self.create(repository='Third/Repo').json['error'])    # one mapping per service per server
        detail = next(a for a in self.audit() if a['action'] == 'webhook_mapping_created')
        self.assertIn('owner/site', detail['detail'])
        self.assertIn('failed (HTTP 400)', self.audit()[0]['detail'])                   # the refused attempts are in the log too
        self.assertNotIn(secret, json.dumps(self.audit()))

    def primary_route(self, repository):
        with self.primary.db() as db:
            return dict(db.execute('SELECT * FROM routes WHERE repository=?', (repository,)).fetchone())

    def test_bad_input_is_rejected_before_anything_is_stored(self):
        for body in ({'repository': 'no-slash'}, {'repository': 'a/b/c'}, {'repository': 5}, {'service': '../x'}, {'service': ''},
                     {'branch': '../../x'}, {'branch': '-rf'}, {'repository': 'o/r;x'}):
            self.assertEqual(self.create(**body).status_code, 400, body)
        self.assertEqual(self.post('/api/servers/' + 'a' * 32 + '/mappings', {'repository': 'o/r', 'service': 's'}).status_code, 400)
        with self.primary.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM routes').fetchone()[0], 0)

    def test_deleting_a_mapping_removes_only_that_one(self):
        self.create()
        self.post(f'/api/servers/{self.sid}/mappings', {'repository': 'other/repo', 'service': 'second'})
        response = self.client.delete('/api/mappings/Owner/Site', headers=self.csrf())
        self.assertEqual(response.status_code, 200, response.json)
        with self.primary.db() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT repository FROM routes')], ['other/repo'])
        self.assertEqual(self.client.delete('/api/mappings/Owner/Site', headers=self.csrf()).status_code, 400)

    def test_the_test_delivery_checks_signature_public_address_server_and_service_without_deploying(self):
        self.create(repository='Owner/Repo')                                     # the stub service deploys github.com/owner/repo from main
        with patch.object(fleet_api, 'deliver', return_value=200):
            data = self.post('/api/mappings/owner/repo/test').json
        self.assertTrue(data['ok'], data)
        self.assertEqual([s['name'] for s in data['steps']], ['Mapping and signature', 'Public webhook address', 'Destination server reachable', 'Service exists and matches the mapping'])
        operations = (self.root / 'operations.jsonl').read_text() if (self.root / 'operations.jsonl').exists() else ''
        self.assertNotIn('services.action', operations)                           # a ping never starts a deploy
        self.assertEqual(self.primary_seen_count(), 0)                            # and leaves no delivery record behind

    def test_a_mapping_for_a_service_on_the_local_server_can_be_created_and_tested(self):
        local = self.primary.node()['id']
        created = self.post(f'/api/servers/{local}/mappings', {'repository': 'Owner/Repo', 'service': 'service'})
        self.assertEqual(created.status_code, 200, created.json)
        self.assertRegex(created.json['secret'], '^[0-9a-f]{64}$')
        with patch.object(fleet_api, 'deliver', return_value=200):
            data = self.post('/api/mappings/owner/repo/test').json
        self.assertTrue(data['ok'], data)
        steps = {s['name']: s for s in data['steps']}
        self.assertIn('this server itself', steps['Destination server reachable']['detail'])
        self.assertTrue(steps['Service exists and matches the mapping']['ok'])

    def test_a_local_mapping_to_a_service_that_does_not_exist_says_so(self):
        import manage_api
        local = self.primary.node()['id']
        self.post(f'/api/servers/{local}/mappings', {'repository': 'Owner/Ghost', 'service': 'ghost'})
        with patch.object(fleet_api, 'deliver', return_value=200), patch.object(manage_api, 'ats_call', side_effect=manage_api.ApiError('not found', 'notfound')):
            steps = {s['name']: s for s in self.post('/api/mappings/owner/ghost/test').json['steps']}
        self.assertFalse(steps['Service exists and matches the mapping']['ok'])
        self.assertIn('no service named', steps['Service exists and matches the mapping']['detail'])

    def test_a_mapping_whose_repository_or_branch_differs_from_the_service_fails_the_test(self):
        # The destination refuses such deliveries; the test used to pass them as long as the service existed.
        self.create()                                                             # owner/site, but the service deploys owner/repo
        with patch.object(fleet_api, 'deliver', return_value=200):
            data = self.post('/api/mappings/owner/site/test').json
        steps = {s['name']: s for s in data['steps']}
        self.assertFalse(data['ok'])
        self.assertIn('deploys owner/repo, not owner/site', steps['Service exists and matches the mapping']['detail'])
        self.assertEqual(self.client.delete('/api/mappings/owner/site', headers=self.csrf()).status_code, 200)
        self.assertEqual(self.post(f'/api/servers/{self.sid}/mappings', {'repository': 'Owner/Repo', 'service': 'service', 'branch': 'release'}).status_code, 200)
        with patch.object(fleet_api, 'deliver', return_value=200):
            steps = {s['name']: s for s in self.post('/api/mappings/owner/repo/test').json['steps']}
        self.assertIn('tracks branch release', steps['Service exists and matches the mapping']['detail'])

    def primary_seen_count(self):
        with self.primary.db() as db:
            return db.execute("SELECT count(*) FROM seen WHERE scope='webhook'").fetchone()[0]

    def test_each_failure_is_named(self):
        self.create()
        with patch.object(fleet_api, 'deliver', return_value=502):
            steps = {s['name']: s for s in self.post('/api/mappings/owner/site/test').json['steps']}
        self.assertFalse(steps['Public webhook address']['ok'])
        self.assertIn('HTTP 502', steps['Public webhook address']['detail'])
        self.assertTrue(steps['Destination server reachable']['ok'])
        self.post(f'/api/servers/{self.sid}/mappings', {'repository': 'o/gone', 'service': 'gone'})
        self.primary.connection(self.sid, 'disconnect')
        with patch.object(fleet_api, 'deliver', return_value=200):
            steps = {s['name']: s for s in self.post('/api/mappings/o/gone/test').json['steps']}
        self.assertIn('disconnected', steps['Destination server reachable']['detail'])
        self.assertNotIn('Service exists and matches the mapping', steps)
        self.assertEqual(self.post('/api/mappings/no/such/test').status_code, 400)


class AlertTests(FleetBase):
    CONFIG = {'ntfy': {'url': 'https://ntfy.example.com/alerts', 'token': 'tk_secretvalue'}, 'enabled': {'ntfy': True}, 'thresholds': {'failures': 2, 'disk': 85, 'memory': 90}}

    def put(self, config):
        return self.client.put('/api/alerts', json=config, headers=self.csrf())

    def test_settings_round_trip_with_secrets_masked_and_kept(self):
        saved = self.put(self.CONFIG)
        self.assertEqual(saved.status_code, 200, saved.json)
        shown = self.client.get('/api/alerts').json['config']
        self.assertEqual(shown['ntfy']['token'], ats_notify.MASK)
        self.assertNotIn('tk_secretvalue', self.client.get('/api/alerts').get_data(as_text=True))
        shown['thresholds']['disk'] = 80
        self.assertEqual(self.put(shown).status_code, 200)
        self.assertEqual(ats_notify.load(self.primary)['ntfy']['token'], 'tk_secretvalue')
        self.assertEqual(ats_notify.load(self.primary)['thresholds']['disk'], 80)
        self.assertIn('alerts changed', self.audit()[0]['action'].replace('_', ' '))

    def test_unsafe_settings_are_refused_with_the_reason(self):
        for config, word in (({'webhook': {'url': 'http://x.example.com'}}, 'https'), ({'enabled': {'telegram': True}}, 'Telegram'), ({'thresholds': {'disk': 5}}, 'disk')):
            response = self.put(config)
            self.assertEqual(response.status_code, 400)
            self.assertIn(word, response.json['error'])

    def test_a_test_alert_reports_per_channel_and_never_echoes_secrets(self):
        self.put(self.CONFIG)
        seen = []

        def opener(request, timeout):
            seen.append(request.full_url)
            raise ats_notify.NotifyError('HTTP 403')
        with patch.object(ats_notify, 'urlopen', opener):
            response = self.post('/api/alerts/test', {'channel': 'ntfy'})
        self.assertEqual(response.json['outcome']['ntfy'], {'ok': False, 'error': 'HTTP 403'})
        self.assertEqual(seen, ['https://ntfy.example.com/alerts'])
        self.assertNotIn('tk_secretvalue', response.get_data(as_text=True))
        self.assertEqual(self.post('/api/alerts/test', {'channel': 'sms'}).status_code, 400)
        self.assertIn('Save the telegram settings first', self.post('/api/alerts/test', {'channel': 'telegram'}).json['error'])


class RegistryBackupTests(FleetBase):
    def test_a_backup_can_be_made_listed_and_never_downloaded(self):
        self.assertEqual(self.client.get('/api/registry-backup').json['items'], [])
        made = self.post('/api/registry-backup')
        self.assertEqual(made.status_code, 200, made.json)
        self.assertFalse(made.json['encrypted'])
        listing = self.client.get('/api/registry-backup').json
        self.assertEqual(len(listing['items']), 1)
        self.assertEqual(listing['status']['last']['error'], None)
        path = Path(listing['directory']) / listing['items'][0]['name']
        self.assertEqual(oct(path.stat().st_mode & 0o777), '0o600')
        self.assertNotIn(self.node['secret'], json.dumps(listing))
        self.assertEqual(self.client.get('/api/registry-backup/' + path.name).status_code, 404)
        self.assertIn('registry backup created', self.audit()[0]['action'].replace('_', ' '))

    def test_an_encrypted_backup_needs_a_real_passphrase(self):
        self.assertEqual(self.post('/api/registry-backup', {'passphrase': 'short'}).status_code, 400)
        if os.system('openssl version >/dev/null 2>&1') == 0:
            made = self.post('/api/registry-backup', {'passphrase': 'a long enough passphrase'})
            self.assertTrue(made.json['encrypted'], made.json)
            self.assertNotIn('passphrase', made.get_data(as_text=True).lower().replace('"encrypted"', ''))


class OffsiteBackupApiTests(FleetBase):
    def test_a_copy_is_sent_to_the_global_encrypted_and_reported(self):
        status = self.client.get('/api/registry-backup').json
        self.assertEqual((status['offsite'], status['destinations'], status['passphrase_configured']), ([], ['Global'], False))
        sent = self.post('/api/registry-backup/offsite', {'passphrase': 'a long enough passphrase'})
        self.assertEqual(sent.status_code, 200, sent.json)
        self.assertEqual([(r['server'], r['ok']) for r in sent.json['results']], [('Global', True)])
        stored = list((Path(self.global_store.path).parent / 'offsite-backups').glob('registry-*.sqlite3.enc'))
        self.assertEqual(len(stored), 1)
        self.assertNotIn(self.node['secret'].encode(), stored[0].read_bytes())
        again = self.client.get('/api/registry-backup').json
        self.assertEqual([(r['server'], r['ok']) for r in again['offsite']], [('Global', True)])
        self.assertNotIn(self.node['secret'], json.dumps(again))
        self.assertIn('sent offsite', self.audit()[0]['action'].replace('_', ' '))

    def test_it_will_not_send_without_a_passphrase_or_with_a_weak_one(self):
        refused = self.post('/api/registry-backup/offsite', {})
        self.assertEqual(refused.status_code, 400)
        self.assertIn('always encrypted', refused.json['error'])
        self.assertEqual(self.post('/api/registry-backup/offsite', {'passphrase': 'short'}).status_code, 400)
        self.assertEqual(self.post('/api/registry-backup/offsite', {'passphrase': 12345678}).status_code, 400)
        self.assertFalse((Path(self.global_store.path).parent / 'offsite-backups').exists())

    def test_a_down_global_is_reported_per_server_not_as_a_crash(self):
        self.http.shutdown()
        self.http.server_close()
        response = self.post('/api/registry-backup/offsite', {'passphrase': 'a long enough passphrase'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json['ok'])
        self.assertTrue(response.json['results'][0]['error'])

    def test_the_overview_carries_failed_units_and_collector_alerts(self):
        now = time.time()
        self.primary.kv_set('fleet_state', {self.sid: {'status': 'up', 'metrics': {'at': now, 'failed': ['atopacct.service'],
            'alerts': [{'name': 'site', 'kind': 'deployment', 'message': 'Deployment failed'}], 'cpu': 1.0, 'memory': 2.0, 'disk': 3.0, 'ats': 'abc1234'}}})
        server = [s for s in self.client.get('/api/fleet').json['servers'] if s['id'] == self.sid][0]
        self.assertEqual(server['metrics']['failed'], ['atopacct.service'])
        self.assertEqual(server['metrics']['alerts'][0]['kind'], 'deployment')

    def test_watch_settings_round_trip_through_the_alerts_api(self):
        saved = self.client.put('/api/alerts', json={'watch': {'kinds': ['deployment'], 'failed_units': True, 'ignore_units': 'atopacct.service morphic.service'}}, headers=self.csrf())
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertEqual(self.client.get('/api/alerts').json['config']['watch'],
                         {'kinds': ['deployment'], 'failed_units': True, 'mounts': True, 'smart': True, 'ignore_units': ['atopacct.service', 'morphic.service'],
                          **({'linux': True} if 'linux' in ats_notify.DEFAULT['watch'] else {})})       # since Linux updates: this runs against ATS's main between the two merges
        bad = self.client.put('/api/alerts', json={'watch': {'ignore_units': 'rm -rf /'}}, headers=self.csrf())
        self.assertEqual(bad.status_code, 400)


class MalformedInputTests(FleetBase):
    """Whatever a client sends, the answer is a clean 4xx with a message; nothing crashes or leaks a traceback."""
    def test_non_object_bodies_and_wrong_types_are_400_not_500(self):
        sid = self.sid
        cases = [('put', '/api/alerts', {'ntfy': True}), ('put', '/api/alerts', {'telegram': 'x'}), ('put', '/api/alerts', {'webhook': [1]}),
                 ('put', '/api/alerts', {'enabled': 5}), ('put', '/api/alerts', {'thresholds': 'x'}), ('put', '/api/alerts', {'watch': 3}),
                 ('post', '/api/alerts/test', {'channel': ['ntfy']}), ('post', '/api/alerts/test', {'channel': {'a': 1}}),
                 ('post', '/api/alerts/test', 5), ('post', '/api/registry-backup', 5), ('post', '/api/registry-backup', ['x']),
                 ('post', '/api/registry-backup/offsite', 5), ('post', f'/api/servers/{sid}/update', 5), ('post', f'/api/servers/{sid}/update', 'text'),
                 ('post', '/api/servers/pair-code', 5), ('post', f'/api/servers/{sid}/mappings', [1])]
        for method, path, payload in cases:
            response = getattr(self.client, method)(path, json=payload, headers=self.csrf())
            self.assertEqual(response.status_code, 400, (method, path, payload, response.get_data(as_text=True)[:150]))
            self.assertTrue(response.json['error'], (path, payload))
            self.assertNotIn('Traceback', response.get_data(as_text=True))

    def test_an_absent_body_is_still_fine_where_a_body_is_optional(self):
        for path in ('/api/registry-backup', f'/api/servers/{self.sid}/update'):
            with patch.object(ats_update, 'update', return_value={'restart': False}):
                self.assertEqual(self.client.post(path, headers=self.csrf()).status_code, 200, path)


class AuditTrailTests(FleetBase):
    def test_remote_actions_record_device_server_and_target_but_never_content(self):
        names = [e['detail'] for e in self.audit() if e['detail']]
        self.assertEqual(names, [])
        self.client.post('/api/manage/services/service/action', json={'action': 'restart'}, headers=self.remote_headers)
        self.client.post('/api/manage/cloudflare/restart', json={}, headers=self.remote_headers)
        response = self.client.post('/api/manage/dependencies/install', json={'name': 'docker'}, headers=self.remote_headers)
        self.client.put('/api/manage/settings', json={'storage_root': '/tmp/global-storage'}, headers=self.remote_headers)
        self.client.post('/api/manage/cloudflare/restore', json={'name': 'c.yml.bak-20240101-101010', 'base_sha256': 'a' * 64}, headers=self.remote_headers)
        entries = {e['action']: e for e in self.audit()}
        self.assertEqual(entries['service_restart']['detail'], 'Global · service')
        self.assertEqual(entries['tunnel_restarted']['detail'], 'Global')
        self.assertEqual(entries['package_installed']['detail'], 'Global · docker')
        self.assertIn('server_settings_changed', entries)
        self.assertEqual(entries['tunnel_config_restored']['detail'], 'Global · c.yml.bak-20240101-101010')
        self.assertTrue(all(e['device_name'] for e in entries.values()))
        self.assertNotIn('/tmp/global-storage', json.dumps(self.audit()))             # request bodies are never recorded

    def test_reads_failures_to_authenticate_and_unrelated_posts_are_not_recorded(self):
        self.client.get('/api/manage/services', headers=self.remote_headers)
        self.app.test_client().post('/api/manage/services/service/action', json={'action': 'restart'}, headers=self.remote_headers)
        self.client.post('/api/manage/services/service/action', json={'action': 'format-disk'}, headers=self.remote_headers)
        self.client.post('/api/manage/services/service/logs/clear', json={}, headers=self.remote_headers)
        self.assertEqual([e for e in self.audit() if e['action'].startswith(('service_', 'tunnel_'))], [])

    def test_failed_attempts_say_so(self):
        self.client.post('/api/manage/dependencies/install', json={'name': 'curl'}, headers=self.remote_headers)
        entry = [e for e in self.audit() if e['action'] == 'package_installed'][0]
        self.assertIn('failed (HTTP 400)', entry['detail'])

    def test_actions_on_this_server_name_it_and_the_terminal_helper_finds_the_device(self):
        self.client.post('/api/manage/services/service/action', json={'action': 'stop'}, headers={'X-ATS-Target': self.primary.node()['id'], 'X-Requested-With': 'ats-monitor'})
        self.assertIn('Local (this server)', [e for e in self.audit() if e['action'] == 'service_stop'][0]['detail'])
        with self.app.test_request_context('/'):
            with security.database() as db:
                token_hash = db.execute('SELECT token_hash FROM auth_sessions').fetchone()[0]
            security.record_for_session(token_hash, 'terminal_opened', activity.describe('Global'))
            security.record_for_session('nonexistent', 'terminal_opened', 'orphan')
        rows = [e for e in self.audit() if e['action'] == 'terminal_opened']
        self.assertEqual({e['detail'] for e in rows}, {'Global', 'orphan'})
        self.assertTrue([e for e in rows if e['detail'] == 'Global'][0]['device_name'])

    def test_odd_bodies_never_turn_a_response_into_a_500_through_the_audit_hook(self):
        for body in ({'action': ['restart']}, {'action': {'a': 1}}, {'action': 5}, {'action': None}, {'action': True}, [], 5, 'text'):
            response = self.client.post('/api/manage/services/service/action', json=body, headers=self.remote_headers)
            self.assertLess(response.status_code, 500, body)
        self.assertEqual([e for e in self.audit() if e['action'].startswith('service_')], [])
        self.assertIsNone(activity.classify('POST', '/api/manage/services/service/action', {'action': ['restart']}))
        with patch.object(activity, 'classify', side_effect=RuntimeError('boom')):
            response = self.client.post('/api/manage/services/service/action', json={'action': 'restart'}, headers=self.remote_headers)
        self.assertEqual(response.status_code, 200)                                       # the action itself still went through

    def test_describe_and_classify_are_strict(self):
        self.assertEqual(activity.describe('Box', 'svc', 502), 'Box · svc · failed (HTTP 502)')
        self.assertIsNone(activity.classify('POST', '/api/manage/services/../x/action', {'action': 'restart'}))
        self.assertEqual(activity.classify('POST', '/api/manage/dependencies/install', {'name': 'x;rm -rf /'}), ('package_installed', None))
        self.assertIsNone(activity.classify('GET', '/api/manage/services', None))


if __name__ == '__main__':
    unittest.main()
