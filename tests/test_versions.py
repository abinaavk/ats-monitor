"""Published versions in the Monitor: the list from GitHub, what this Monitor runs, going back on a server, and the installer's command."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error

import test_fleet_api
import fleet_api
import versions

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'docker'))
import version as image_version  # noqa: E402

RELEASES = [{'tag_name': 'v1.0.0', 'published_at': '2027-01-02T10:00:00Z', 'body': 'Words.\n\n- First `thing`\n- [Second](https://x.example)\n'},
            {'tag_name': 'v1.10.0', 'published_at': '2027-03-02T10:00:00Z', 'body': '- Newest'}, {'tag_name': 'v1.2.0', 'body': None},
            {'tag_name': 'v2.0.0', 'draft': True, 'body': '- no'}, {'tag_name': 'v1.11.0', 'prerelease': True}, {'tag_name': 'nightly'}]


class VersionsTests(test_fleet_api.FleetBase):
    def setUp(self):
        super().setUp()
        if 'versions' not in self.app.blueprints:
            self.app._got_first_request = False
            self.app.register_blueprint(versions.bp)
        self.asked, self.compare, self.fail = [], 'behind', None

        def ask(path):
            self.asked.append(path)
            if self.fail:
                raise self.fail
            return {'status': self.compare} if '/compare/' in path else RELEASES if path.startswith('ats') else []
        self.start(patch.object(versions, '_ask', ask))
        self.mine = {'version': None, 'short': 'abcdef0', 'commit': 'abcdef0' + '1' * 33, 'docker': True}
        self.start(patch.object(versions, 'here', lambda: dict(self.mine)))

    def start(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self):
        return self.client.get('/api/versions').json

    def test_only_published_versions_are_listed_newest_first_and_as_plain_text(self):
        versions.refresh(self.primary)
        data = self.get()
        self.assertEqual([v['version'] for v in data['ats']], ['v1.10.0', 'v1.2.0', 'v1.0.0'])
        self.assertEqual(data['ats'][2], {'version': 'v1.0.0', 'at': '2027-01-02', 'changes': ['First thing', 'Second']})

    def test_a_page_never_waits_for_github_and_asks_once_an_hour(self):
        self.primary.kv_set('releases', {'at': time.time(), 'ats': [], 'monitor': []})
        self.get(), self.get()
        self.assertEqual(self.asked, [])

    def test_what_waits_for_this_monitor(self):
        for mine, compare, waiting in (({'version': 'v1.0.0'}, None, 'v1.10.0'), ({'version': 'v1.10.0'}, None, None), ({}, 'behind', 'v1.10.0'), ({}, 'ahead', None), ({}, 'diverged', 'v1.10.0')):
            with self.subTest(mine=mine, compare=compare):
                self.mine.update({'version': None}, **mine)
                self.compare = compare
                versions.refresh(self.primary)
                self.assertEqual(self.get()['here']['waiting'], waiting)

    def test_when_github_does_not_answer_the_list_stays_and_the_page_says_so(self):
        versions.refresh(self.primary)
        self.fail = urllib.error.HTTPError('u', 403, 'rate limit', {}, io.BytesIO())
        versions.refresh(self.primary)
        data = self.get()
        self.assertEqual((len(data['ats']), data['error']), (3, 'GitHub answered HTTP 403'))
        self.fail = urllib.error.URLError('no')
        versions.refresh(self.primary)
        self.assertIn('did not answer', self.get()['error'])

    def test_a_server_goes_back_only_when_it_said_it_can(self):
        path = f'/api/servers/{self.sid}/update'
        with patch.object(fleet_api, 'remote', return_value={'ats': {'changed': True, 'before': 'v1.1.0', 'after': 'v1.0.0'}}) as remote:
            reply = self.post(path, {'back': True})
            self.assertEqual(reply.status_code, 400)
            self.assertIn('no earlier version', reply.json['error'])
            remote.assert_not_called()
            self.primary.kv_set('fleet_state', {self.sid: {'metrics': {'ats': 'v1.1.0', 'versions': {'ats': {'previous': 'v1.0.0'}}}}})
            self.assertEqual(self.post(path, {'back': True}).status_code, 200)
            self.assertEqual(remote.call_args.args[1], {'kind': 'update', 'targets': 'ats', 'restart': True, 'back': True})
            self.assertEqual(self.post(path, {'back': 'yes'}).status_code, 400)
            self.post(path)
            self.assertNotIn('back', remote.call_args.args[1])

    def test_everyone_signed_out_or_without_the_token_is_refused(self):
        self.assertEqual(self.app.test_client().get('/api/versions').status_code, 401)
        self.assertEqual(self.client.post('/api/versions/check', json={}).status_code, 403)


class ImageVersion(unittest.TestCase):
    """docker/version.py reads .git by itself: loose and packed tags, plain and annotated."""

    def test_a_tagged_commit_has_its_version(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                return subprocess.run(['git', '-C', folder, '-c', 'user.name=t', '-c', 'user.email=t@e', *args], capture_output=True, text=True, check=True).stdout.strip()
            git('init', '-q', '-b', 'main')
            for n, tag in enumerate((('v1.0.0',), ('-a', 'v1.1.0', '-m', 'x'), ('v1.2.0',))):
                (Path(folder) / 'f').write_text(str(n))
                git('add', '.')
                git('commit', '-qm', str(n))
                git('tag', *tag)
            self.assertEqual(image_version.version(folder)['version'], 'v1.2.0')
            git('pack-refs', '--all')
            self.assertEqual(image_version.version(folder)['version'], 'v1.2.0')
            git('checkout', '-q', 'v1.1.0')
            self.assertEqual(image_version.version(folder)['version'], 'v1.1.0')
            git('commit', '-q', '--allow-empty', '-m', 'later')
            self.assertIsNone(image_version.version(folder)['version'])
            json.dumps(image_version.version(folder))


if __name__ == '__main__':
    unittest.main()
