"""The AI Sessions tab: every server's sessions through its ATS, starting and closing sessions, and the sign-in.

ai_sessions.py imports only Flask and the Monitor's own modules, so most checks mount its blueprint on a bare Flask app
with the server list, ATS's collector and the signed transport replaced. The sign-in check imports the whole app, which
is a singleton, so it runs in a subprocess.
"""
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_sessions
import manage_api
import remote_terminal
from cluster_support import TransportError

CLAUDE_ID = '1b6c7a52-3f0e-4c1e-9a55-0d2f6c1b9e01'
LOCAL = {'id': 'loc1', 'name': 'gaiaserver', 'local': True, 'connected': 1, 'secret': None}
GLOBAL = {'id': 'glo1', 'name': 'edge', 'local': False, 'connected': 1, 'secret': 'k'}
OLD = {'id': 'old1', 'name': 'old-box', 'local': False, 'connected': 1, 'secret': 'k'}
OFF = {'id': 'off1', 'name': 'offline', 'local': False, 'connected': 0, 'secret': 'k'}


def report(host, sessions, today, days, running=0, launch=True):
    return {'server': host, 'scanned_at': '2026-12-18T10:00:00Z', 'sessions': sessions,
            'counts': {'running': running, 'idle': 0, 'today': len(sessions), 'total': len(sessions),
                       'claude': len(sessions), 'codex': 0},
            'tokens': {'today': today, 'days': days, 'listed': {'input': 1, 'output': 2, 'cache_read': 3, 'cache_write': 4,
                                                                'reasoning': 0, 'total': today}},
            'roots': [], 'more': False, 'notes': [], 'process_scan': True,
            'launch': {'available': True, 'user': 'gaia', 'tools': {'claude': True, 'codex': False}} if launch else None}


def session(key, status, updated, title):
    return {'key': key, 'tool': 'claude', 'id': CLAUDE_ID, 'status': status, 'updated_ts': updated, 'title': title,
            'tokens': {'total': 10}}


class Base(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.register_blueprint(ai_sessions.bp)
        self.client = self.app.test_client()
        self.records = []
        patches = [mock.patch.object(ai_sessions, 'offload', side_effect=lambda f, *a, **k: f(*a, **k)),
                   mock.patch.object(ai_sessions.security, 'record', side_effect=lambda *a: self.records.append(a)),
                   mock.patch.object(ai_sessions.security, 'same_origin', return_value=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def servers(self, *items):
        p = mock.patch.object(ai_sessions, 'servers', return_value=list(items))
        p.start()
        self.addCleanup(p.stop)

    def local_module(self, data=None, detail=None):
        module = types.SimpleNamespace(collect=mock.Mock(return_value=data), session=mock.Mock(return_value=detail))
        p = mock.patch.object(ai_sessions, 'collector', return_value=module)
        p.start()
        self.addCleanup(p.stop)
        return module


class ListTests(Base):
    def test_every_servers_sessions_are_merged_with_their_server_and_token_use(self):
        self.servers(LOCAL, GLOBAL, OLD, OFF)
        local = self.local_module(report('gaiaserver', [session('claude:a', 'ended', 100, 'Local old'),
                                                        session('claude:b', 'running', 50, 'Local running')], 500,
                                         [{'day': '2026-12-17', 'total': 200}, {'day': '2026-12-18', 'total': 500}], running=1))
        calls = []

        def fake_remote(server, payload, timeout=None):
            calls.append((server['id'], payload, timeout))
            if server['id'] == 'old1':
                raise TransportError('Global operation failed', 'protocol')
            return report('edge-host', [session('claude:c', 'idle', 300, 'Edge idle')], 250,
                          [{'day': '2026-12-18', 'total': 250}], launch=False)
        with mock.patch('cluster_support.remote', side_effect=fake_remote):
            res = self.client.get('/api/ai-sessions?limit=20')
        data = res.get_json()
        self.assertEqual(res.status_code, 200)
        local.collect.assert_called_once_with(20)
        self.assertEqual(sorted(calls, key=lambda c: c[0]), [(sid, {'kind': 'ai.sessions', 'limit': 20}, ai_sessions.LIST_TIMEOUT)
                                                             for sid in ('glo1', 'old1')])   # nothing sent to a disconnected one
        self.assertEqual([s['title'] for s in data['sessions']], ['Local running', 'Edge idle', 'Local old'])
        first = data['sessions'][0]
        self.assertEqual((first['server_id'], first['server_name'], first['server_local'], first['key']),
                         ('loc1', 'gaiaserver', True, 'loc1:claude:b'))
        self.assertEqual(data['tokens']['today'], 750)
        self.assertEqual(data['tokens']['days'], [{'day': '2026-12-17', 'total': 200}, {'day': '2026-12-18', 'total': 750}])
        self.assertEqual(data['tokens']['listed']['cache_write'], 8)
        self.assertEqual((data['counts']['running'], data['counts']['total']), (1, 3))
        rows = {s['id']: s for s in data['servers']}
        self.assertTrue(rows['loc1']['ok'] and rows['glo1']['ok'])
        self.assertTrue(rows['loc1']['launch']['available'])
        self.assertFalse(rows['glo1']['launch']['available'])                       # an ATS without starting
        self.assertIn('Update ATS', rows['glo1']['launch']['reason'])
        self.assertFalse(rows['old1']['ok'])
        self.assertIn('too old', rows['old1']['error'])
        self.assertIn('reconnect', rows['off1']['error'])
        self.assertTrue(data['multi'])

    def test_one_server_can_be_chosen_and_a_lone_monitor_still_works(self):
        self.servers({'id': 'local', 'name': 'box', 'local': True, 'connected': True, 'secret': None})
        self.local_module(report('box', [session('claude:a', 'ended', 1, 'Only')], 5, []))
        data = self.client.get('/api/ai-sessions?server=local').get_json()
        self.assertEqual([s['title'] for s in data['sessions']], ['Only'])
        self.assertFalse(data['multi'])
        self.assertEqual(self.client.get('/api/ai-sessions?server=primary-id').status_code, 200)   # the page's target id
        self.servers(LOCAL, GLOBAL)
        self.assertEqual(self.client.get('/api/ai-sessions?server=nope').status_code, 404)

    def test_the_page_asks_for_its_target_and_gets_a_year_of_token_use_by_tool(self):
        self.servers(LOCAL, GLOBAL, OLD)
        data = report('gaiaserver', [], 500, [{'day': '2026-12-18', 'total': 500}])
        data['tokens']['history'] = {'span': 366, 'capped': False, 'days': {
            '2026-01-05': {'total': 70, 'claude': 70}, '2026-12-18': {'total': 500, 'claude': 300, 'codex': 150, 'agy': 50,
            'fresh': 120, 'cost': 1.25, 'models': {'claude-opus-5-5': {'fresh': 120, 'cost': 1.25}}},
            'bad': {'total': 9}, '2026-12-17': 'x'}}
        self.local_module(data)
        old = report('old-box', [], 40, [{'day': '2026-12-17', 'total': 40}])
        with mock.patch('cluster_support.remote', return_value=old) as remote:
            local = self.client.get('/api/ai-sessions?server=loc1').get_json()
            older = self.client.get('/api/ai-sessions?server=old1').get_json()
        self.assertEqual([s['id'] for s in local['servers']], ['loc1'])           # only the target is read
        self.assertEqual(remote.call_count, 1)
        self.assertEqual(local['tokens']['history'], {'partial': [], 'capped': [], 'days': [
            {'day': '2026-01-05', 'total': 70, 'claude': 70, 'codex': 0, 'agy': 0, 'fresh': 0, 'cost': 0},
            {'day': '2026-12-18', 'total': 500, 'claude': 300, 'codex': 150, 'agy': 50, 'fresh': 120, 'cost': 1.25,
             'models': {'claude-opus-5-5': {'fresh': 120, 'cost': 1.25}}}]})
        # an ATS from before the yearly history: its 14 days still count, and the page is told the rest is missing
        self.assertEqual(older['tokens']['history'], {'partial': ['old-box'], 'capped': [], 'days': [
            {'day': '2026-12-17', 'total': 40, 'claude': 0, 'codex': 0, 'agy': 0}]})

    def test_an_ats_without_the_collector_is_named_not_fatal(self):
        self.servers(LOCAL)
        with mock.patch.object(ai_sessions, 'collector', return_value=None):
            data = self.client.get('/api/ai-sessions').get_json()
        self.assertEqual(data['sessions'], [])
        self.assertIn('too old', data['servers'][0]['error'])

    def test_with_no_registry_the_monitor_is_its_only_server(self):
        with mock.patch('cluster_support.registry', return_value=None):
            listed = ai_sessions.servers()
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]['local'])


class InterruptedTests(Base):
    """Sessions cut off by a restart: ATS marks them, the page offers Resume all, and a dismissal is kept per restart."""
    def setUp(self):
        super().setUp()
        import sqlite3
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app.config['ATS_SECURITY_DB'] = os.path.join(tmp.name, 'sec.db')
        with sqlite3.connect(self.app.config['ATS_SECURITY_DB']) as db:
            db.execute('CREATE TABLE security_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.servers(LOCAL, GLOBAL)
        data = report('gaiaserver', [dict(session('claude:a', 'ended', 1, 'Cut off'), interrupted=True)], 5, [])
        data.update(booted='2026-12-22T03:11:28Z', interrupted=1)
        self.local_module(data)

    def listed(self):
        return self.client.get('/api/ai-sessions?server=loc1').get_json()

    def test_the_start_time_and_count_reach_the_page_and_a_dismissal_sticks_to_that_restart(self):
        row = self.listed()['servers'][0]
        self.assertEqual((row['booted'], row['interrupted'], row['interrupted_dismissed']), ('2026-12-22T03:11:28Z', 1, False))
        self.assertTrue(self.listed()['sessions'][0]['interrupted'])
        res = self.client.post('/api/ai-sessions/interrupted/dismiss', json={'server': 'loc1', 'booted': '2026-12-22T03:11:28Z'},
                               headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(self.listed()['servers'][0]['interrupted_dismissed'])
        # the next restart has another start time, so its banner shows again
        self.local_module(dict(report('gaiaserver', [], 5, []), booted='2026-12-23T01:00:00Z', interrupted=2))
        self.assertFalse(self.listed()['servers'][0]['interrupted_dismissed'])

    def test_dismissing_needs_the_monitors_own_page_and_a_real_restart(self):
        url = '/api/ai-sessions/interrupted/dismiss'
        self.assertEqual(self.client.post(url, json={'server': 'loc1', 'booted': '2026-12-22T03:11:28Z'}).status_code, 403)
        self.assertEqual(self.client.post(url, json={'server': 'loc1', 'booted': 'yesterday'}, headers=HEADERS).status_code, 400)
        self.assertEqual(self.client.post(url, json={'server': 'nope', 'booted': '2026-12-22T03:11:28Z'}, headers=HEADERS).status_code, 404)

    def test_an_older_ats_without_start_times_shows_no_banner(self):
        self.local_module(report('gaiaserver', [], 5, []))
        row = self.listed()['servers'][0]
        self.assertEqual((row['booted'], row['interrupted'], row['interrupted_dismissed']), (None, 0, False))


class UsableTests(Base):
    """Replies, moving a session into ATS, opening one in another tmux, and names and hidden flags kept in the Monitor."""
    def setUp(self):
        super().setUp()
        import sqlite3
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app.config['ATS_SECURITY_DB'] = os.path.join(tmp.name, 'sec.db')
        with sqlite3.connect(self.app.config['ATS_SECURITY_DB']) as db:
            db.execute('CREATE TABLE security_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.servers(LOCAL, GLOBAL)

    def test_a_reply_goes_to_atss_cli_here_and_over_the_signed_channel_to_a_global(self):
        with mock.patch.object(manage_api, 'ats_call', return_value={'sent': True}) as call:
            res = self.client.post('/api/ai-sessions/send', json={'server': 'loc1', 'name': 'pid-4242', 'text': 'go on'}, headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        call.assert_called_once_with('ai.send', {'name': 'pid-4242', 'text': 'go on'}, timeout=30)
        self.assertEqual(self.records[-1][0], 'ai_session_replied')
        with mock.patch('cluster_support.remote', return_value={'sent': True}) as remote:
            self.client.post('/api/ai-sessions/send', json={'server': 'glo1', 'name': 'ai-claude-0123abcd', 'text': 'yes'}, headers=HEADERS)
        self.assertEqual(remote.call_args[0][1], {'kind': 'ai.send', 'name': 'ai-claude-0123abcd', 'text': 'yes'})
        with mock.patch.object(manage_api, 'ats_call') as call:
            for body in ({'server': 'loc1', 'name': 'rm -rf', 'text': 'x'}, {'server': 'loc1', 'name': 'pid-1', 'text': '  '},
                         {'server': 'loc1', 'name': 'pid-1', 'text': 'x' * 8001}):
                self.assertEqual(self.client.post('/api/ai-sessions/send', json=body, headers=HEADERS).status_code, 400)
            self.assertEqual(self.client.post('/api/ai-sessions/send', json={'server': 'loc1', 'name': 'pid-1', 'text': 'x'}).status_code, 403)
            call.assert_not_called()

    def test_moving_a_session_into_ats_passes_its_pid_and_id(self):
        with mock.patch.object(manage_api, 'ats_call', return_value={'name': 'ai-claude-0123abcd', 'tool': 'claude', 'adopted': 777}) as call:
            res = self.client.post('/api/ai-sessions/adopt', json={'server': 'loc1', 'pid': 777, 'resume': CLAUDE_ID, 'tool': 'claude',
                                                                  'cwd': '/srv/app', 'rows': 40, 'cols': 120}, headers=HEADERS)
        self.assertEqual(res.get_json()['name'], 'ai-claude-0123abcd')
        call.assert_called_once_with('ai.adopt', {'pid': 777, 'resume': CLAUDE_ID, 'tool': 'claude', 'cwd': '/srv/app', 'rows': 40, 'cols': 120}, timeout=30)
        self.assertEqual(self.records[-1][0], 'ai_session_adopted')
        with mock.patch.object(manage_api, 'ats_call') as call:
            for body in ({'server': 'loc1', 'pid': True, 'resume': CLAUDE_ID, 'tool': 'claude'},
                         {'server': 'loc1', 'pid': 7, 'resume': 'bad id', 'tool': 'claude'},
                         {'server': 'loc1', 'pid': 7, 'resume': CLAUDE_ID, 'tool': 'vim'}):
                self.assertEqual(self.client.post('/api/ai-sessions/adopt', json=body, headers=HEADERS).status_code, 400)
            call.assert_not_called()

    def test_names_and_hidden_flags_are_kept_and_shown_on_the_list(self):
        self.local_module(report('gaiaserver', [session('claude:a', 'ended', 1, '/clear')], 5, []))
        res = self.client.post('/api/ai-sessions/meta', json={'server': 'loc1', 'items': [
            {'tool': 'claude', 'id': CLAUDE_ID, 'title': '  Songs   admin stats ', 'hidden': True}]}, headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        s = self.client.get('/api/ai-sessions?server=loc1').get_json()['sessions'][0]
        self.assertEqual((s['title'], s['original_title'], s['hidden']), ('Songs admin stats', '/clear', True))
        self.client.post('/api/ai-sessions/meta', json={'server': 'loc1', 'items': [{'tool': 'claude', 'id': CLAUDE_ID, 'title': '', 'hidden': False}]},
                         headers=HEADERS)
        s = self.client.get('/api/ai-sessions?server=loc1').get_json()['sessions'][0]
        self.assertEqual((s['title'], s.get('hidden')), ('/clear', None))
        for body in ({'server': 'loc1', 'items': []}, {'server': 'loc1', 'items': [{'tool': 'vim', 'id': CLAUDE_ID}]},
                     {'server': 'loc1', 'items': [{'tool': 'claude', 'id': CLAUDE_ID, 'title': 5}]}):
            self.assertEqual(self.client.post('/api/ai-sessions/meta', json=body, headers=HEADERS).status_code, 400)

    def test_this_servers_terminal_opens_a_session_in_another_tmux_by_pid(self):
        entry = types.SimpleNamespace(pw_uid=os.geteuid(), pw_name='me')
        module = types.SimpleNamespace(attach=mock.Mock(return_value=(entry, ['tmux', 'attach'], {})), LaunchError=ValueError)
        with mock.patch.object(ai_sessions, 'launcher', return_value=module):
            self.assertEqual(ai_sessions.attach_local('pid-4242')[0], ['tmux', 'attach'])
            with self.assertRaises(ValueError):
                ai_sessions.attach_local('pid-4242; rm')


class DetailTests(Base):
    def test_a_session_opens_from_the_server_it_is_on(self):
        self.servers(LOCAL, GLOBAL)
        local = self.local_module(detail={'id': CLAUDE_ID, 'messages': [{'role': 'user', 'text': 'hi'}]})
        res = self.client.get(f'/api/ai-sessions/claude/{CLAUDE_ID}?server=loc1')
        self.assertEqual(res.get_json()['server_name'], 'gaiaserver')
        local.session.assert_called_once_with('claude', CLAUDE_ID)
        with mock.patch('cluster_support.remote', return_value={'id': CLAUDE_ID, 'messages': []}) as remote:
            res = self.client.get(f'/api/ai-sessions/claude/{CLAUDE_ID}?server=glo1')
        self.assertEqual(res.get_json()['server_id'], 'glo1')
        self.assertEqual(remote.call_args[0][1], {'kind': 'ai.session', 'tool': 'claude', 'id': CLAUDE_ID})
        with mock.patch('cluster_support.remote', return_value={'missing': True}):
            self.assertEqual(self.client.get(f'/api/ai-sessions/claude/{CLAUDE_ID}?server=glo1').status_code, 404)
        with mock.patch('cluster_support.remote', side_effect=TransportError('Global operation failed', 'protocol')):
            res = self.client.get(f'/api/ai-sessions/claude/{CLAUDE_ID}?server=glo1')
        self.assertEqual(res.status_code, 502)
        self.assertIn('too old', res.get_json()['error'])

    def test_bad_tools_ids_and_servers_are_refused(self):
        self.servers(LOCAL)
        self.local_module()
        for url in ('/api/ai-sessions/bash/' + CLAUDE_ID, '/api/ai-sessions/claude/..', '/api/ai-sessions/claude/a',
                    f'/api/ai-sessions/claude/{CLAUDE_ID}?server=zzz'):
            self.assertEqual(self.client.get(url).status_code, 404, url)


HEADERS = {'X-Requested-With': 'ats-monitor'}


class ControlTests(Base):
    def test_starting_on_this_server_goes_through_atss_cli(self):
        self.servers(LOCAL, GLOBAL)
        with mock.patch.object(manage_api, 'ats_call', return_value={'name': 'ai-claude-0123abcd', 'tool': 'claude'}) as call:
            res = self.client.post('/api/ai-sessions/start', json={'server': 'loc1', 'tool': 'claude', 'cwd': '/srv/app',
                                                                  'rows': 40, 'cols': 120}, headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['server_id'], 'loc1')
        call.assert_called_once_with('ai.start', {'tool': 'claude', 'cwd': '/srv/app', 'resume': None, 'rows': 40, 'cols': 120},
                                     timeout=30)
        self.assertEqual(self.records[-1][0], 'ai_session_started')

    def test_starting_and_closing_on_a_global_use_the_signed_channel(self):
        self.servers(LOCAL, GLOBAL)
        with mock.patch('cluster_support.remote', return_value={'name': 'ai-codex-0123abcd'}) as remote:
            self.client.post('/api/ai-sessions/start', json={'server': 'glo1', 'tool': 'codex', 'resume': CLAUDE_ID}, headers=HEADERS)
            self.client.post('/api/ai-sessions/stop', json={'server': 'glo1', 'name': 'ai-codex-0123abcd'}, headers=HEADERS)
        self.assertEqual(remote.call_args_list[0][0][1], {'tool': 'codex', 'cwd': None, 'resume': CLAUDE_ID, 'kind': 'ai.start'})
        self.assertEqual(remote.call_args_list[1][0][1], {'name': 'ai-codex-0123abcd', 'kind': 'ai.stop'})
        self.assertEqual([r[0] for r in self.records], ['ai_session_started', 'ai_session_closed'])

    def test_antigravity_starts_and_attaches_like_the_others(self):
        self.servers(LOCAL, GLOBAL)
        with mock.patch('cluster_support.remote', return_value={'name': 'ai-agy-0123abcd'}) as remote:
            res = self.client.post('/api/ai-sessions/start', json={'server': 'glo1', 'tool': 'agy', 'cwd': '/srv/app'}, headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(remote.call_args[0][1], {'tool': 'agy', 'cwd': '/srv/app', 'resume': None, 'kind': 'ai.start'})
        self.assertEqual(ai_sessions._NAME.match('ai-agy-0123abcd').group(1), 'agy')

    def test_requests_from_elsewhere_and_bad_input_never_reach_ats(self):
        self.servers(LOCAL)
        with mock.patch.object(manage_api, 'ats_call') as call:
            self.assertEqual(self.client.post('/api/ai-sessions/start', json={'tool': 'claude'}).status_code, 403)
            with mock.patch.object(ai_sessions.security, 'same_origin', return_value=False):
                self.assertEqual(self.client.post('/api/ai-sessions/start', json={'tool': 'claude'}, headers=HEADERS).status_code, 403)
            for body in ({'tool': 'bash'}, {'tool': 'claude', 'cwd': 'relative'}, {'tool': 'claude', 'resume': '$(x)'}):
                self.assertEqual(self.client.post('/api/ai-sessions/start', json=body, headers=HEADERS).status_code, 400, body)
            for name in ('ai-claude-xyz', '../x', None):
                self.assertEqual(self.client.post('/api/ai-sessions/stop', json={'name': name}, headers=HEADERS).status_code, 400)
            self.assertEqual(self.client.post('/api/ai-sessions/stop', json={'name': 'ai-claude-0123abcd'}).status_code, 403)
        call.assert_not_called()

    def test_atss_reason_is_shown_when_it_refuses(self):
        self.servers(LOCAL, OLD)
        with mock.patch.object(manage_api, 'ats_call', side_effect=manage_api.ApiError('tmux is not installed on this server')):
            res = self.client.post('/api/ai-sessions/start', json={'tool': 'claude'}, headers=HEADERS)
        self.assertEqual((res.status_code, res.get_json()['error']), (502, 'tmux is not installed on this server'))
        with mock.patch.object(manage_api, 'ats_call', side_effect=manage_api.ApiError('Unsupported operation', 'unsupported')):
            res = self.client.post('/api/ai-sessions/start', json={'tool': 'claude'}, headers=HEADERS)
        self.assertIn('too old', res.get_json()['error'])
        with mock.patch('cluster_support.remote', side_effect=TransportError('Global operation failed', 'protocol')):
            res = self.client.post('/api/ai-sessions/start', json={'server': 'old1', 'tool': 'claude'}, headers=HEADERS)
        self.assertIn('too old', res.get_json()['error'])
        self.assertEqual(self.records[-1][0], 'ai_session_start_failed')


class AttachTests(unittest.TestCase):
    def test_a_global_terminal_asks_for_the_ai_session_by_name(self):
        payloads = []

        def call(server, payload, timeout=None):
            payloads.append(payload)
            if payload['kind'] == 'term.open':
                return {'sid': 'a' * 32, 'user': 'gaia'}
            return {'data': '', 'next': 0, 'exited': True}
        out, done, spawned = [], [], []
        relay = remote_terminal.Relay(GLOBAL, out.append, lambda: done.append(1), lambda: True, target='ai',
                                      name='ai-claude-0123abcd', spawn=spawned.append, sleep=lambda s: None, call=call,
                                      run=lambda f, *a, **k: f(*a, **k))
        relay.start(30, 100)
        spawned[0]()                                         # the reader; the writer loop is not needed here
        self.assertEqual(payloads[0], {'kind': 'term.open', 'rows': 30, 'cols': 100, 'target': 'ai', 'name': 'ai-claude-0123abcd'})
        self.assertIn('Session view closed', ''.join(out))

    def test_this_servers_terminal_attaches_only_to_a_known_name(self):
        entry = pwd.getpwuid(os.geteuid())
        module = types.SimpleNamespace(LaunchError=ValueError,
                                       attach=mock.Mock(return_value=(entry, ['tmux', 'attach-session'], {'HOME': '/'})))
        with mock.patch.object(ai_sessions, 'launcher', return_value=module):
            self.assertEqual(ai_sessions.attach_local('ai-claude-0123abcd')[0], ['tmux', 'attach-session'])
            for bad in ('x', '../y', None, 'ai-bash-0123abcd'):
                with self.assertRaises(ValueError):
                    ai_sessions.attach_local(bad)
        with mock.patch.object(ai_sessions, 'launcher', return_value=None):
            with self.assertRaisesRegex(ValueError, 'too old'):
                ai_sessions.attach_local('ai-claude-0123abcd')


SIGN_IN_SCRIPT = r'''
import json, app as host
client = host.app.test_client()
out = {}
for method, url in (('get', '/api/ai-sessions'), ('get', '/api/ai-sessions/claude/1b6c7a52-3f0e-4c1e-9a55-0d2f6c1b9e01'),
                    ('post', '/api/ai-sessions/start'), ('post', '/api/ai-sessions/stop')):
    res = getattr(client, method)(url, json={'tool': 'claude'}, headers={'X-Requested-With': 'ats-monitor'})
    out[url] = [res.status_code, res.get_data(as_text=True)]
print(json.dumps(out))
'''


class SignInTests(unittest.TestCase):
    def test_every_route_needs_the_monitor_sign_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x',
                       PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', SIGN_IN_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        results = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(len(results), 4)
        for url, (status, body) in results.items():
            self.assertEqual(status, 401, url)


if __name__ == '__main__':
    unittest.main()
