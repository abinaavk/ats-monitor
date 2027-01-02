"""Which Globals the fleet table says need an Update: only one whose ATS or companion commit is older than this server's.

A Global that updated itself from GitHub can run a commit newer than this server's checkout; comparing hashes for
equality kept showing "Update available" for it after every Update (which then said "already current")."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleet_api


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=True, env=env).stdout.strip()


class UpdateRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name
        git(self.repo, 'init', '-q', '-b', 'main')
        self.commits = []
        for n in range(3):
            Path(self.repo, 'f').write_text(str(n))
            git(self.repo, 'add', 'f'); git(self.repo, 'commit', '-qm', f'c{n}')
            self.commits.append(git(self.repo, 'rev-parse', 'HEAD'))
        fleet_api._ancestry.clear()

    def reasons(self, ats, ours):
        mine = {'short': ours[:7], 'commit': ours}
        return fleet_api.update_reasons({'ats': ats[:7]}, mine, {}, self.repo, None)

    def test_an_older_global_needs_the_update(self):
        self.assertEqual(self.reasons(self.commits[0], self.commits[2]), [f'ATS {self.commits[0][:7]} → {self.commits[2][:7]}'])

    def test_the_same_or_a_newer_global_is_current(self):
        self.assertEqual(self.reasons(self.commits[2], self.commits[2]), [])
        self.assertEqual(self.reasons(self.commits[2], self.commits[1]), [])           # the Global is ahead of this checkout
        self.assertEqual(self.reasons('deadbeefcafe', self.commits[2]), [])            # a commit this checkout has never seen

    def test_a_global_behind_origin_main_counts_even_when_this_checkout_is_older_too(self):
        git(self.repo, 'update-ref', 'refs/remotes/origin/main', self.commits[2])
        git(self.repo, 'checkout', '-q', self.commits[1])
        self.assertEqual(len(self.reasons(self.commits[0], self.commits[1])), 1)
        self.assertEqual(fleet_api.behind(self.repo, self.commits[1][:7], self.commits[1]), False)

    def test_what_the_server_found_at_its_own_origin_decides(self):
        reasons = lambda metrics, mine={}: fleet_api.update_reasons(metrics, mine, {}, self.repo, None)
        self.assertEqual(reasons({'ats': 'aaaaaaa', 'update_waiting': {'ats': 'bbbbbbb'}}), ['ATS aaaaaaa → bbbbbbb'])       # no ATS beside this Monitor
        self.assertEqual(reasons({'ats': 'v1.0.0', 'update_waiting': {'ats': 'v1.1.0', 'companion': None}}), ['ATS v1.0.0 → v1.1.0'])
        self.assertEqual(reasons({'ats': 'aaaaaaa', 'companion': 'ccccccc', 'update_waiting': {'ats': None, 'companion': 'ddddddd'}}), ['Monitor companion ccccccc → ddddddd'])
        behind = {'ats': self.commits[0][:7], 'update_waiting': {'ats': None}}
        self.assertEqual(reasons(behind, {'short': self.commits[2][:7], 'commit': self.commits[2]}), [])                     # follows another branch

    def test_the_companion_that_comes_with_ats_is_not_compared_with_this_monitor(self):
        mine = {'short': self.commits[2][:7], 'commit': self.commits[2]}
        old = {'ats': 'aaaaaaa', 'companion': self.commits[0][:7]}
        self.assertEqual(len(fleet_api.update_reasons(old, {}, mine, None, self.repo)), 1)                                     # an ATS that does not say
        self.assertEqual(fleet_api.update_reasons(dict(old, update_waiting={'ats': None}), {}, mine, None, self.repo), [])     # Update would change nothing

    def test_unknown_and_legacy_versions_still_ask_for_the_update(self):
        self.assertEqual(fleet_api.update_reasons({}, {'short': 'abc1234'}, {}), ['ATS there cannot tell its version'])
        self.assertEqual(fleet_api.update_reasons({'legacy': True}, {'short': 'abc1234'}, {}), ['ATS there is too old to report its version'])

    def test_the_companion_follows_the_same_rule(self):
        monitor = {'short': self.commits[2][:7], 'commit': self.commits[2]}
        old = fleet_api.update_reasons({'ats': 'x' * 7, 'companion': self.commits[0][:7]}, {}, monitor, None, self.repo)
        self.assertEqual(old, [f'Monitor companion {self.commits[0][:7]} → {self.commits[2][:7]}'])
        same = fleet_api.update_reasons({'ats': 'x' * 7, 'companion': self.commits[2][:7]}, {}, monitor, None, self.repo)
        self.assertEqual(same, [])


if __name__ == '__main__':
    unittest.main()
