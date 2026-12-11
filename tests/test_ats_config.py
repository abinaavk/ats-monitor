"""ats_config: the Monitor reads ATS's own settings instead of assuming a user, a folder or a disk."""
import os
import tempfile
import unittest
from unittest import mock

import ats_config


class AtsConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.cfg = os.path.join(self.tmp.name, 'config.yml')
        env = {k: v for k, v in os.environ.items() if k not in ('ATS_HOME', 'ATS_SERVICE_USER', 'ATS_DEFAULT_STORAGE', 'BACKUP_DIR', 'ATS_INSTANCE')}
        env['ATS_CONFIG_FILE'] = self.cfg
        p = mock.patch.dict(os.environ, env, clear=True); p.start(); self.addCleanup(p.stop)
        ats_config._cache.update(path=None)

    def write(self, text):
        with open(self.cfg, 'w') as f:
            f.write(text)
        ats_config._cache.update(path=None)

    def test_values_come_from_the_settings_file(self):
        self.write('service_user: alice\nats_home: /srv/ats-data\ndefault_storage: "/data"\n')
        self.assertEqual((ats_config.service_user(), ats_config.ats_home(), ats_config.storage_root(), ats_config.backup_dir()),
                         ('alice', '/srv/ats-data', '/data', '/data/backups'))

    def test_environment_wins_over_the_file(self):
        self.write('ats_home: /srv/ats-data\ndefault_storage: /data\n')
        with mock.patch.dict(os.environ, {'ATS_HOME': '/env/home', 'BACKUP_DIR': '/env/backups'}):
            self.assertEqual((ats_config.ats_home(), ats_config.backup_dir()), ('/env/home', '/env/backups'))

    def test_home_is_derived_from_the_service_user(self):
        self.write('service_user: bob\n')
        self.assertEqual(ats_config.ats_home(), '/home/bob/ats')

    def test_flat_reader_works_without_pyyaml(self):
        with mock.patch.dict('sys.modules', {'yaml': None}):
            data = ats_config._parse("service_user: 'carol'  # comment\n# skipped\nnested:\n  child: x\ndefault_storage: /data\n")
        self.assertEqual(data['service_user'], 'carol')
        self.assertEqual(data['default_storage'], '/data')
        self.assertNotIn('child', data)

    def test_unreadable_settings_find_the_real_ats_db(self):
        # The settings file is root-only; a Monitor running as the service user finds the folder that holds ats.db.
        own = os.path.join(self.tmp.name, 'home'); os.makedirs(os.path.join(own, 'ats'))
        open(os.path.join(own, 'ats', 'ats.db'), 'w').close()
        with mock.patch('pwd.getpwuid', return_value=mock.Mock(pw_dir=own)):
            self.assertEqual(ats_config.ats_home(), os.path.join(own, 'ats'))
        with mock.patch('pwd.getpwuid', return_value=mock.Mock(pw_dir='/nowhere')), \
             mock.patch('glob.glob', side_effect=lambda pattern: ['/home/x/ats.db', '/home/y/ats/ats.db'] if pattern.endswith('ats.db') else []):
            self.assertIsNone(ats_config.ats_home())          # two candidates: never guess

    def test_a_missing_file_gives_generic_defaults_only(self):
        self.assertEqual(ats_config.settings(), {})
        self.assertEqual(ats_config.storage_root(), '/opt')

    def test_server_name_falls_back_to_the_hostname(self):
        ats_config._name.update(value=None)
        with mock.patch.dict('sys.modules', {'ats_cluster': None}), mock.patch('socket.gethostname', return_value='box.example.net'):
            self.assertEqual(ats_config.server_name(), 'box')


if __name__ == '__main__':
    unittest.main()
