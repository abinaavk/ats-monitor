"""The AI Sessions tab: Claude Code and Codex session files, running processes, and the two read-only routes.

ai_sessions.py imports only Flask, so most checks import it directly against a temporary home folder (AI_SESSIONS_HOMES)
with processes() replaced. The sign-in check imports the whole app, which is a singleton, so it runs in a subprocess.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_sessions

CLAUDE_ID = '1b6c7a52-3f0e-4c1e-9a55-0d2f6c1b9e01'
CODEX_ID = '0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b'
OLD_CODEX_ID = '5973b6c0-94b8-487b-a530-2aeb6098ae0e'


def jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(r) + '\n' for r in records))
    return path


def claude_records(cwd='/srv/gaia-songs'):
    base = {'cwd': cwd, 'gitBranch': 'main', 'version': '2.1.0', 'sessionId': CLAUDE_ID, 'isSidechain': False}
    return [
        dict(base, type='user', isMeta=True, timestamp='2026-12-18T09:00:00Z',
             message={'role': 'user', 'content': '<local-command-caveat>Caveat: ignore</local-command-caveat>'}),
        dict(base, type='user', timestamp='2026-12-18T09:00:01Z',
             message={'role': 'user', 'content': 'Fix the upload page so big songs work. My key is sk-ant-abcdefghijklmnopqrstuvwx'}),
        dict(base, type='assistant', timestamp='2026-12-18T09:00:05Z',
             message={'role': 'assistant', 'model': 'claude-test-model', 'content': [
                 {'type': 'thinking', 'thinking': 'private reasoning'},
                 {'type': 'text', 'text': 'Looking at the upload route.'},
                 {'type': 'tool_use', 'name': 'Read', 'input': {'file_path': '/srv/gaia-songs/app.py'}}]}),
        dict(base, type='user', timestamp='2026-12-18T09:00:06Z',
             message={'role': 'user', 'content': [{'type': 'tool_result', 'content': 'SECRET FILE CONTENTS'}]}),
        dict(base, type='user', timestamp='2026-12-18T09:00:07Z',
             message={'role': 'user', 'content': '<command-name>/model</command-name>\n<command-args>opus</command-args>'}),
        dict(base, type='assistant', timestamp='2026-12-18T09:01:00Z',
             message={'role': 'assistant', 'model': 'claude-test-model', 'content': [
                 {'type': 'text', 'text': 'Done: uploads now stream to disk. password=hunter22 was in the config.'}]}),
    ]


def codex_records(cwd='/srv/gaia-leaf'):
    return [
        {'timestamp': '2026-12-18T10:00:00Z', 'type': 'session_meta', 'payload': {
            'id': CODEX_ID, 'timestamp': '2026-12-18T10:00:00Z', 'cwd': cwd, 'cli_version': '0.50.0',
            'git': {'branch': 'mobile'}}},
        {'timestamp': '2026-12-18T10:00:00Z', 'type': 'response_item', 'payload': {
            'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': '<environment_context>cwd</environment_context>'}]}},
        {'timestamp': '2026-12-18T10:00:01Z', 'type': 'turn_context', 'payload': {'cwd': cwd, 'model': 'codex-test-model'}},
        {'timestamp': '2026-12-18T10:00:01Z', 'type': 'response_item', 'payload': {
            'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'Make the leaf page work on phones'}]}},
        {'timestamp': '2026-12-18T10:00:01Z', 'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'Make the leaf page work on phones'}},
        {'timestamp': '2026-12-18T10:00:03Z', 'type': 'response_item', 'payload': {
            'type': 'function_call', 'name': 'shell', 'arguments': '{"command":["ls"]}', 'call_id': 'c1'}},
        {'timestamp': '2026-12-18T10:00:04Z', 'type': 'response_item', 'payload': {
            'type': 'function_call_output', 'call_id': 'c1', 'output': 'SECRET OUTPUT'}},
        {'timestamp': '2026-12-18T10:00:09Z', 'type': 'response_item', 'payload': {
            'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'The layout now stacks on phones.'}]}},
        {'timestamp': '2026-12-18T10:00:09Z', 'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': 'The layout now stacks on phones.'}},
    ]


def old_codex_records():
    return [
        {'id': OLD_CODEX_ID, 'timestamp': '2025-05-01T08:00:00Z', 'instructions': None, 'git': {'branch': 'old'}},
        {'record_type': 'state'},
        {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'Old format question'}]},
        {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'Old format answer'}]},
    ]


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / 'home'
        claude_dir = self.home / '.claude' / 'projects' / '-srv-gaia-songs'
        self.claude_file = jsonl(claude_dir / f'{CLAUDE_ID}.jsonl', claude_records())
        jsonl(claude_dir / 'agent-1234abcd.jsonl', claude_records())          # a sub-agent transcript: not a session
        day = self.home / '.codex' / 'sessions' / '2026' / '12' / '18'
        self.codex_file = jsonl(day / f'rollout-2026-12-18T10-00-00-{CODEX_ID}.jsonl', codex_records())
        old = self.home / '.codex' / 'sessions' / '2025' / '05' / '01'
        self.old_file = jsonl(old / f'rollout-2025-05-01T08-00-00-{OLD_CODEX_ID}.jsonl', old_codex_records())
        stale = time.time() - 3 * 86400
        os.utime(self.old_file, (stale, stale))
        recent = time.time() - 600
        os.utime(self.claude_file, (recent, recent))
        os.utime(self.codex_file, (recent - 60, recent - 60))
        self.env = mock.patch.dict(os.environ, {'AI_SESSIONS_HOMES': str(self.home)})
        self.env.start()
        for name in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
            os.environ.pop(name, None)
        ai_sessions._cache.clear()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def by_tool(self, data):
        return {s['tool'] + (':old' if s['id'] == OLD_CODEX_ID else ''): s for s in data['sessions']}


class ListTests(Fixture):
    def test_both_tools_and_both_codex_formats_are_listed_with_their_details(self):
        with mock.patch.object(ai_sessions, 'processes', return_value=[]):
            data = ai_sessions.collect()
        self.assertEqual(data['counts']['total'], 3)                   # the agent-*.jsonl file is not counted
        self.assertEqual((data['counts']['claude'], data['counts']['codex']), (1, 2))
        s = self.by_tool(data)
        claude = s['claude']
        self.assertEqual((claude['id'], claude['cwd'], claude['project'], claude['branch']), (CLAUDE_ID, '/srv/gaia-songs', 'gaia-songs', 'main'))
        self.assertEqual(claude['model'], 'claude-test-model')
        self.assertTrue(claude['title'].startswith('Fix the upload page'))
        self.assertNotIn('sk-ant-abcdefghijklmnopqrstuvwx', json.dumps(data))         # keys are masked even in titles
        self.assertEqual(claude['last']['role'], 'assistant')
        self.assertIn('[hidden]', claude['last']['text'])
        self.assertNotIn('hunter22', claude['last']['text'])
        codex = s['codex']
        self.assertEqual((codex['id'], codex['cwd'], codex['branch'], codex['model']), (CODEX_ID, '/srv/gaia-leaf', 'mobile', 'codex-test-model'))
        self.assertEqual(codex['title'], 'Make the leaf page work on phones')         # not the environment context
        self.assertEqual(codex['last']['text'], 'The layout now stacks on phones.')
        old = s['codex:old']
        self.assertEqual((old['title'], old['last']['text'], old['branch']), ('Old format question', 'Old format answer', 'old'))
        self.assertTrue(all(x['status'] == 'ended' for x in data['sessions']))
        self.assertEqual([x['tool'] for x in data['roots']], ['claude', 'codex'])
        self.assertNotIn('SECRET', json.dumps(data))

    def test_a_running_process_is_matched_to_its_file_and_an_unmatched_one_is_still_shown(self):
        os.utime(self.claude_file, None)                                # written just now: working
        procs = [
            {'pid': 4242, 'kind': 'claude', 'user': 'gaia', 'cwd': '/srv/gaia-songs', 'started_ts': time.time() - 3600,
             'started': None, 'cpu': 3.0, 'rss': 1, 'tty': 'pts/1', 'args': 'claude', 'headless': False, 'resume_id': None,
             'open_files': [], 'config_dir': None, 'home': None},
            {'pid': 5151, 'kind': 'codex', 'user': 'gaia', 'cwd': '/srv/elsewhere', 'started_ts': time.time() - 10,
             'started': None, 'cpu': 0.0, 'rss': 1, 'tty': '', 'args': 'codex', 'headless': False, 'resume_id': None,
             'open_files': [], 'config_dir': None, 'home': None},
            {'pid': 6161, 'kind': 'codex', 'user': 'gaia', 'cwd': '/', 'started_ts': time.time() - 99999,
             'started': None, 'cpu': 0.0, 'rss': 1, 'tty': '', 'args': 'codex resume x', 'headless': False,
             'resume_id': OLD_CODEX_ID, 'open_files': [], 'config_dir': None, 'home': None},
        ]
        with mock.patch.object(ai_sessions, 'processes', return_value=procs):
            data = ai_sessions.collect()
        s = self.by_tool(data)
        self.assertEqual(s['claude']['status'], 'running')
        self.assertEqual(s['claude']['process']['pid'], 4242)
        self.assertEqual(s['codex:old']['status'], 'idle')              # found by the id on its command line
        self.assertEqual(s['codex:old']['process']['pid'], 6161)
        self.assertEqual(s['codex']['status'], 'ended')                 # its folder matches no live process
        fresh = [x for x in data['sessions'] if x.get('no_file')]
        self.assertEqual([x['process']['pid'] for x in fresh], [5151])
        self.assertEqual(data['sessions'][0]['tool'], 'claude')        # running first
        self.assertEqual((data['counts']['running'], data['counts']['idle']), (1, 2))

    def test_without_psutil_recent_writes_count_as_running(self):
        os.utime(self.codex_file, None)
        with mock.patch.object(ai_sessions, 'processes', return_value=None):
            data = ai_sessions.collect()
        self.assertEqual(self.by_tool(data)['codex']['status'], 'running')
        self.assertFalse(data['process_scan'])
        self.assertTrue(any('psutil' in n for n in data['notes']))

    def test_the_limit_is_honoured_and_reports_more(self):
        with mock.patch.object(ai_sessions, 'processes', return_value=[]):
            data = ai_sessions.collect(limit=1)
        self.assertEqual(len(data['sessions']), 1)
        self.assertTrue(data['more'])

    def test_an_empty_or_broken_file_does_not_break_the_list(self):
        broken = self.home / '.claude' / 'projects' / '-tmp' / 'deadbeef-0000-0000-0000-000000000000.jsonl'
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b'not json\n\x00\xff{"type": "user"\n')
        (broken.parent / 'feedface-0000-0000-0000-000000000000.jsonl').write_text('')
        with mock.patch.object(ai_sessions, 'processes', return_value=[]):
            data = ai_sessions.collect()
        self.assertEqual(data['counts']['total'], 5)
        self.assertIn('Untitled session', [s['title'] for s in data['sessions']])


class DetailRouteTests(Fixture):
    def setUp(self):
        super().setUp()
        app = Flask(__name__)
        app.register_blueprint(ai_sessions.bp)
        self.client = app.test_client()
        patcher = mock.patch.object(ai_sessions, 'processes', return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_opened_session_shows_text_and_tool_names_only(self):
        res = self.client.get(f'/api/ai-sessions/claude/{CLAUDE_ID}')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        texts = [m['text'] for m in data['messages']]
        self.assertEqual(texts[0][:12], 'Fix the uplo')
        self.assertIn('/model opus', texts)
        self.assertEqual(data['messages'][1]['tools'], ['Read'])
        body = json.dumps(data)
        for hidden in ('private reasoning', 'SECRET FILE CONTENTS', 'hunter22', 'sk-ant-abcdefghijklmnopqrstuvwx', 'Caveat'):
            self.assertNotIn(hidden, body)
        self.assertEqual(data['resume'], f'cd /srv/gaia-songs && claude --resume {CLAUDE_ID}')
        codex = self.client.get(f'/api/ai-sessions/codex/{CODEX_ID}').get_json()
        self.assertEqual([m['text'] for m in codex['messages'] if m['text']],
                         ['Make the leaf page work on phones', 'The layout now stacks on phones.'])   # each message once
        self.assertEqual(codex['resume'], f'cd /srv/gaia-leaf && codex resume {CODEX_ID}')
        self.assertNotIn('SECRET OUTPUT', json.dumps(codex))

    def test_unknown_tools_ids_and_paths_are_refused(self):
        for url in ('/api/ai-sessions/bash/' + CLAUDE_ID, '/api/ai-sessions/claude/..', '/api/ai-sessions/claude/a',
                    '/api/ai-sessions/claude/..%2F..%2Fetc%2Fpasswd', '/api/ai-sessions/claude/0000aaaa-gone',
                    f'/api/ai-sessions/codex/{CLAUDE_ID}'):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_the_list_route_bounds_its_limit(self):
        for value, expected in (('abc', ai_sessions.DEFAULT_LIMIT), ('0', 1), ('99999', ai_sessions.MAX_LIMIT), ('2', 2)):
            self.assertEqual(self.client.get('/api/ai-sessions?limit=' + value).get_json()['limit'], expected, value)


class HelperTests(unittest.TestCase):
    def test_processes_are_told_apart_by_their_command_line(self):
        c = ai_sessions.classify
        self.assertEqual(c('claude', ['claude', '--resume', CLAUDE_ID], ''), 'claude')
        self.assertEqual(c('node', ['node', '/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'], '/usr/bin/node'), 'claude')
        self.assertEqual(c('2.1.0', ['/home/gaia/.local/share/claude/versions/2.1.0'], '/home/gaia/.local/share/claude/versions/2.1.0'), 'claude')
        self.assertEqual(c('codex', ['codex', 'resume', CODEX_ID], ''), 'codex')
        self.assertEqual(c('node', ['node', '/usr/lib/node_modules/@openai/codex/bin/codex.js'], ''), 'codex')
        self.assertEqual(c('codex-x86_64-unknown-linux-musl', ['/x/codex-x86_64-unknown-linux-musl'], ''), 'codex')
        for name, argv in (('vim', ['vim', 'claude.md']), ('node', ['node', 'server.js']), ('python3', ['python3', 'codex.py']),
                           ('grep', ['grep', 'claude']), ('bash', ['bash', '-c', 'claude'])):
            self.assertIsNone(c(name, argv, ''), argv)
        self.assertEqual(ai_sessions._resume_id('claude', ['claude', '--resume', CLAUDE_ID]), CLAUDE_ID)
        self.assertEqual(ai_sessions._resume_id('claude', ['claude', f'--session-id={CLAUDE_ID}']), CLAUDE_ID)
        self.assertEqual(ai_sessions._resume_id('codex', ['codex', 'exec', 'resume', CODEX_ID]), CODEX_ID)
        self.assertIsNone(ai_sessions._resume_id('claude', ['claude', '--resume', '../../etc']))

    def test_secrets_are_masked(self):
        for secret in ('ghp_' + 'a' * 36, 'github_pat_' + 'b' * 30, 'xoxb-1234567890-abcdef', 'AKIA' + 'A' * 16,
                       'AIza' + 'c' * 35, 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturepart', 'sk-proj-' + 'd' * 24):
            self.assertNotIn(secret, ai_sessions.mask(f'use {secret} now'), secret)
        self.assertEqual(ai_sessions.mask('https://user:pass123@example.com/x'), 'https://***@example.com/x')
        self.assertEqual(ai_sessions.mask('DB_PASSWORD="s3cret value"'), 'DB_PASSWORD=[hidden]')
        self.assertEqual(ai_sessions.mask('Authorization: Bearer abcdefghijklmnop'), 'Authorization: Bearer [hidden]')
        self.assertIn('[private key hidden]', ai_sessions.mask('-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----'))
        self.assertEqual(ai_sessions.mask('the token budget is fine'), 'the token budget is fine')
        self.assertEqual(ai_sessions.claude_folder_name('/home/gaia/my.app'), '-home-gaia-my-app')
        self.assertEqual(ai_sessions.resume_command('claude', CLAUDE_ID, "/srv/it's here"), f"cd '/srv/it'\"'\"'s here' && claude --resume {CLAUDE_ID}")


SIGN_IN_SCRIPT = r'''
import json, app as host
client = host.app.test_client()
out = {}
for url in ('/api/ai-sessions', '/api/ai-sessions/claude/1b6c7a52-3f0e-4c1e-9a55-0d2f6c1b9e01'):
    res = client.get(url)
    out[url] = [res.status_code, res.get_data(as_text=True)]
print(json.dumps(out))
'''


class SignInTests(unittest.TestCase):
    def test_both_routes_need_the_monitor_sign_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            jsonl(home / '.claude' / 'projects' / '-srv' / f'{CLAUDE_ID}.jsonl', claude_records())
            env = dict(os.environ, ATS_HOME=tmp, ATS_SECURITY_DB=str(Path(tmp) / 'security.sqlite3'), ATS_COOKIE_SECURE='false',
                       ATS_ACCESS_PASSWORD='x', AI_SESSIONS_HOMES=str(home),
                       PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get('PYTHONPATH', '')])))
            done = subprocess.run([sys.executable, '-c', SIGN_IN_SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        results = json.loads(done.stdout.strip().splitlines()[-1])
        for url, (status, body) in results.items():
            self.assertEqual(status, 401, url)
            self.assertNotIn('Fix the upload', body)


if __name__ == '__main__':
    unittest.main()
