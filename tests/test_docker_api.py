"""The Docker REST API against a stand-in `docker` that records every call: what reaches docker, and what never does."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import Flask

import docker_api

H = {'X-Requested-With': 'ats-monitor'}

FAKE = r'''#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_LOG"
case "$1" in
  version) echo '{"Client":{"Version":"27.0"},"Server":{"Version":"26.1"}}';;
  ps)
    case "$*" in
      *"{{.Image}}"*) printf 'nginx:latest\nredis\n';;
      *"{{.Mounts}}"*) printf 'data,/host/path\n';;
      *) printf '%s\n' '{"ID":"abc123def4567","Names":"web","Image":"nginx:latest","Command":"\"nginx\"","CreatedAt":"now","Status":"Up","State":"running","Ports":"80/tcp","Labels":"com.docker.compose.project=shop,com.docker.compose.service=web"}' 'not json' '' '{"ID":"ffff00001111","Names":"a-db","Image":"redis","Labels":""}';;
    esac;;
  stats) echo '{"ID":"abc123def4567","CPUPerc":"1.5%","MemPerc":"2%","MemUsage":"10MiB / 1GiB","NetIO":"1kB / 2kB","BlockIO":"0B / 0B","PIDs":"4"}';;
  logs) echo 'line one'; echo 'line two' >&2;;
  inspect) echo '[{"Id":"abc123","Name":"/web"}]';;
  images) echo '{"ID":"sha256:0123456789abcdef","Repository":"nginx","Tag":"latest","Size":"50MB","CreatedSince":"2 days ago"}';;
  volume) case "$2" in ls) echo '{"Name":"data","Driver":"local","Scope":"local"}';; esac;;
  network) case "$2" in ls) printf '%s\n' '{"ID":"n1n1n1n1n1n1n1","Name":"bridge","Driver":"bridge","Scope":"local"}' '{"ID":"n2n2n2n2n2n2n2","Name":"mine","Driver":"bridge","Scope":"local"}';; esac;;
  run) echo "0123456789abcdef";;
  rm|rmi|pull|start|stop|restart|pause|unpause) [ "$FAKE_FAIL" = 1 ] && { echo "Error: boom" >&2; exit 1; };;
esac
exit 0
'''


class DockerApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'calls.log'
        self.fake = Path(self.tmp.name) / 'docker'
        self.fake.write_text(FAKE)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IEXEC)
        for patcher in (mock.patch.object(docker_api, 'DOCKER_BIN', str(self.fake)), mock.patch.dict(os.environ, {'FAKE_LOG': str(self.log)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        app = Flask(__name__)
        app.register_blueprint(docker_api.bp)
        self.client = app.test_client()

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    # ── reads ──
    def test_reads_are_parsed_and_junk_lines_are_ignored(self):
        data = self.client.get('/api/docker/containers').json['containers']
        self.assertEqual([c['name'] for c in data], ['web', 'a-db'])                       # compose projects first, loose containers after
        by = {c['name']: c for c in data}
        self.assertEqual((by['web']['id'], by['web']['project'], by['web']['service'], by['web']['command']), ('abc123def456', 'shop', 'web', 'nginx'))
        self.assertEqual(len(data), 2)                                                  # 'not json' and the blank line are skipped
        self.assertEqual(self.client.get('/api/docker/stats').json['stats']['abc123def456']['cpu'], '1.5%')
        images = self.client.get('/api/docker/images').json['images']
        self.assertEqual((images[0]['id'], images[0]['in_use']), ('0123456789ab', True))
        self.assertEqual(self.client.get('/api/docker/volumes').json['volumes'][0]['in_use'], True)               # 'data' appears in a container's mounts
        nets = {n['name']: n['builtin'] for n in self.client.get('/api/docker/networks').json['networks']}
        self.assertEqual(nets, {'bridge': True, 'mine': False})
        status = self.client.get('/api/docker/status').json
        self.assertEqual((status['available'], status['server'], status['client']), (True, '26.1', '27.0'))

    def test_logs_clamp_the_tail_and_keep_stderr(self):
        for given, expected in (('50', '50'), ('999999', '5000'), ('0', '1'), ('-5', '1'), ('abc', '300'), ('', '300'), ('1e3', '300')):
            self.log.write_text('')
            response = self.client.get(f'/api/docker/containers/abc123/logs?tail={given}')
            self.assertEqual(response.status_code, 200, given)
            self.assertIn(f'logs --tail {expected} --timestamps abc123', self.calls()[0], given)
        self.assertEqual(response.json['lines'], ['line one', '', 'line two'])
        self.assertEqual(self.client.get('/api/docker/containers/abc123/inspect').json['data']['Name'], '/web')

    # ── what may reach docker ──
    def test_a_hostile_reference_never_reaches_docker(self):
        before = len(self.calls())
        for bad in ('--privileged', '-f', 'a;rm -rf /', 'a b', 'a$(id)', '..', 'x' * 300, '%2Dfoo', 'a`id`', 'a|b', '\\x00'):
            for method, path in (('get', '/api/docker/containers/{}/logs'), ('get', '/api/docker/containers/{}/inspect'),
                                 ('post', '/api/docker/containers/{}/restart'), ('delete', '/api/docker/containers/{}'),
                                 ('delete', '/api/docker/images/{}'), ('delete', '/api/docker/volumes/{}'), ('delete', '/api/docker/networks/{}')):
                response = getattr(self.client, method)(path.format(bad), headers=H)
                self.assertIn(response.status_code, (308, 400, 404), (bad, path))                   # 308: Flask redirects paths holding a slash
        self.assertEqual(len(self.calls()), before, 'docker must never be started for an invalid reference')

    def test_actions_run_exactly_the_expected_docker_command(self):
        for action in ('start', 'stop', 'restart', 'pause', 'unpause'):
            self.assertEqual(self.client.post(f'/api/docker/containers/web/{action}', headers=H).status_code, 200)
        self.assertEqual(self.calls(), ['start web', 'stop web', 'restart web', 'pause web', 'unpause web'])
        self.assertEqual(self.client.post('/api/docker/containers/web/exec', headers=H).status_code, 404)           # only the listed actions exist
        self.assertEqual(self.client.delete('/api/docker/containers/web?force=1', headers=H).status_code, 200)
        self.assertEqual(self.client.delete('/api/docker/containers/web', headers=H).status_code, 200)
        self.assertEqual(self.calls()[-2:], ['rm -f web', 'rm web'])

    def test_a_failing_docker_is_reported_with_its_own_words(self):
        with mock.patch.dict(os.environ, {'FAKE_FAIL': '1'}):
            response = self.client.post('/api/docker/containers/web/stop', headers=H)
        self.assertEqual((response.status_code, response.json['error']), (502, 'Error: boom'))

    def test_a_missing_docker_cli_is_a_clear_message(self):
        with mock.patch.object(docker_api, 'DOCKER_BIN', '/nonexistent/docker'):
            self.assertEqual(self.client.get('/api/docker/status').json, {'available': False, 'error': 'docker CLI not found on this host'})
            response = self.client.get('/api/docker/containers')
        self.assertEqual((response.status_code, response.json['error']), (502, 'docker CLI not found on this host'))

    def test_writes_need_the_anti_csrf_header_and_reads_do_not(self):
        for method, path in (('post', '/api/docker/containers/web/stop'), ('delete', '/api/docker/containers/web'), ('post', '/api/docker/containers'),
                             ('post', '/api/docker/images/pull'), ('delete', '/api/docker/images/abc')):
            self.assertEqual(getattr(self.client, method)(path).status_code, 403, path)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.client.get('/api/docker/containers').status_code, 200)

    # ── creating a container ──
    def test_create_builds_exactly_the_requested_command_with_the_image_last(self):
        body = {'image': 'nginx:1.27', 'name': 'web2', 'restart': 'unless-stopped', 'ports': ['8080:80', '127.0.0.1:9000:90/tcp', ' '],
                'env': ['A=1', 'B=two words'], 'volumes': ['data:/var/lib/data', '/srv/site:/usr/share/nginx/html:ro']}
        response = self.client.post('/api/docker/containers', json=body, headers=H)
        self.assertEqual((response.status_code, response.json['id']), (200, '0123456789ab'))
        self.assertEqual(self.calls()[-1], 'run -d --name web2 --restart unless-stopped -p 8080:80 -p 127.0.0.1:9000:90/tcp -e A=1 -e B=two words '
                                           '-v data:/var/lib/data -v /srv/site:/usr/share/nginx/html:ro nginx:1.27')

    def test_every_invalid_field_is_a_400_and_never_runs_docker(self):
        before = len(self.calls())
        bad_bodies = [{'image': '--privileged'}, {'image': 'a b'}, {'image': 5}, {'image': ['x']}, {}, {'image': 'nginx', 'name': '-x'}, {'image': 'nginx', 'name': 'a/b'},
                      {'image': 'nginx', 'name': 5}, {'image': 'nginx', 'name': ['a']}, {'image': 'nginx', 'restart': 'sometimes'}, {'image': 'nginx', 'restart': ['no']},
                      {'image': 'nginx', 'restart': {'a': 1}}, {'image': 'nginx', 'ports': ['80;80']}, {'image': 'nginx', 'ports': '80:80'}, {'image': 'nginx', 'ports': ['99999999:1']},
                      {'image': 'nginx', 'env': ['1BAD=x']}, {'image': 'nginx', 'env': ['A=x\nB=y']}, {'image': 'nginx', 'env': ['NOEQUALS']},
                      {'image': 'nginx', 'volumes': ['rel:/x:rw;ro']}, {'image': 'nginx', 'volumes': ['/a:b']}, {'image': 'nginx', 'volumes': ['a:/b:zz']},
                      {'image': 'nginx', 'ports': ['80:80'] * 51}, {'image': 'nginx', 'env': 5}, {'image': 'nginx', 'volumes': {'a': 1}}]
        for body in bad_bodies:
            response = self.client.post('/api/docker/containers', json=body, headers=H)
            self.assertEqual(response.status_code, 400, body)
            self.assertTrue(response.json['error'], body)
        for raw in ([], 5, 'text', None, [1, 2]):                                        # JSON that is not an object at all
            self.assertEqual(self.client.post('/api/docker/containers', json=raw, headers=H).status_code, 400, raw)
        self.assertEqual(self.client.post('/api/docker/containers', data='{broken', content_type='application/json', headers=H).status_code, 400)
        self.assertEqual(len(self.calls()), before)

    def test_pull_validates_its_body_too(self):
        for raw in ([], 5, 'x', {'image': '--x'}, {'image': 5}, {}):
            self.assertEqual(self.client.post('/api/docker/images/pull', json=raw, headers=H).status_code, 400, raw)
        self.assertEqual(self.client.post('/api/docker/images/pull', json={'image': 'redis:7'}, headers=H).status_code, 200)
        self.assertEqual(self.calls(), ['pull redis:7'])


if __name__ == '__main__':
    unittest.main()
