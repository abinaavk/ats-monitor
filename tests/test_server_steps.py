"""docker/server.py: the backup, the update and the restores of a server that runs ATS, with real files, tar and git and a stand-in for
systemctl; and docker/move.py back once the old Monitor is gone. tests/docker_move.py runs the move with real containers."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'docker')]
import move
import server

ATS = """import json, pathlib, sys
if sys.argv[1] == '--backup-all':
    kept = pathlib.Path(@DISK@) / 'backups' / 'shop'; kept.mkdir(parents=True, exist_ok=True); (kept / 'shop.zip').write_text('data')
    print('\u2713 Backup created: shop'); print('\u2717 Database path missing: /x'); print('\u2713 System-wide backup complete for 2 services.')
elif sys.argv[1] == '--api':
    print(json.dumps({'ok': False, 'error': 'Unsupported operation'}))
elif sys.argv[1] == 'server':
    print(json.dumps({'role': 'local', 'name': 'my server'}))
"""


class Steps(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.home, self.disk, self.ats, self.etc = (self.root / x for x in ('home', 'disk', 'ats', 'etc-ats'))
        for folder in (self.home, self.disk / 'api' / 'shop' / 'node_modules', self.ats, self.etc):
            folder.mkdir(parents=True)
        (self.disk / 'api' / 'shop' / '.env').write_text('KEY=1')
        (self.disk / 'api' / 'shop' / 'node_modules' / 'big').write_text('x')
        (self.ats / 'app.py').write_text(ATS.replace('@DISK@', repr(str(self.disk))))
        (self.etc / 'config.yml').write_text(f'default_storage: "{self.disk}"\n')
        with contextlib.closing(sqlite3.connect(self.ats / 'ats.db')) as db:
            db.execute('CREATE TABLE services(name, storage_path)'); db.execute('INSERT INTO services VALUES(?,?)', ('shop', str(self.disk))); db.commit()
        self.unit = {'unit': 'ats.service', 'python': sys.executable, 'app': str(self.ats / 'app.py'), 'folder': str(self.ats), 'active': True, 'env': {}}
        self.calls, self.running = [], True
        real = move.run

        def run(*argv, **kwargs):
            if argv[0] == 'systemctl':
                self.calls.append(argv[1:3])
                return subprocess.CompletedProcess(argv, 0, '', '')
            if argv[0] == 'sudo':
                argv = argv[4:]                                               # as the owner, who runs the tests
            return real(*argv, **kwargs)
        me = argparse.Namespace(pw_name='me', pw_dir=str(self.home), pw_uid=os.getuid(), pw_gid=os.getgid())
        for target, name, value in ((server, 'run', run), (move, 'run', run), (move, 'ETC_ATS', self.etc), (move, 'STATE', self.root / 'moved' / 'state.json'),
                                    (server, 'find_ats', lambda: self.unit), (server, 'old_monitor', lambda: None), (server, 'in_docker', dict), (server, 'user', lambda: me),
                                    (server, 'settings_paths', lambda ats, old: [str(self.etc), ats['folder']]), (server.time, 'sleep', lambda seconds: None),
                                    (server, 'wait_active', lambda *units, **k: self.running), (server, 'aside', self.aside),
                                    (server, 'shown', lambda unit, *names: dict.fromkeys(names, ''))):
            patched = patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def aside(self):
        folder = self.root / 'before'
        folder.mkdir(exist_ok=True)
        return folder

    def step(self, action, stops=False, **given):
        args = argparse.Namespace(**{'yes': True, 'backup': None, 'what': None, 'name': None, 'url': None, 'without_files': False, 'set_edits_aside': False, **given})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            if stops:
                with self.assertRaises(move.Stop) as stopped:
                    getattr(server, action)(args)
                return out.getvalue() + str(stopped.exception)
            getattr(server, action)(args)
        return out.getvalue()

    def kept(self):
        return Path(server.backups()[-1])

    def test_a_backup_holds_what_is_needed_and_is_private(self):
        said = self.step('backup')
        folder = self.kept()
        self.assertIn('Backup complete', said)
        self.assertRegex(said, r'scp -r me@\S+:my-server-backup-\S+ \.')
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['ats-settings.tgz', 'checksums.txt', 'sites-data.log', 'sites-data.tgz', 'sites-files.tgz'])
        self.assertEqual({oct(p.stat().st_mode & 0o777) for p in folder.iterdir()} | {oct(folder.stat().st_mode & 0o777)}, {'0o600', '0o700'})
        names = subprocess.run(['tar', '-tzf', str(folder / 'sites-files.tgz')], capture_output=True, text=True).stdout
        self.assertIn('/shop/.env', names)
        self.assertNotIn('node_modules', names)
        self.assertEqual([c for c in self.calls if c[0] in ('stop', 'start')], [('stop', 'ats.service'), ('start', 'ats.service')])
        self.assertIn('none here', said)                                      # an ATS from before it ran databases

    def test_one_part_that_fails_is_named_and_the_rest_is_still_made(self):
        real = server.pack
        with patch.object(server, 'pack', lambda target, *a, **k: (_ for _ in ()).throw(move.Stop('No space left on device')) if target.name == server.SETTINGS else real(target, *a, **k)):
            said = self.step('backup', stops=True)
        self.assertIn('No space left on device', said)
        self.assertIn('NOT complete: ATS, settings, tunnel', said)
        self.assertEqual(self.calls[-1][0], 'start')                           # ATS runs again although its part failed
        self.assertTrue(next(self.home.glob('*-backup-*/sites-files.tgz')).is_file())

    def test_a_large_copy_is_packed_in_pieces_that_read_as_one(self):
        big = self.disk / 'api' / 'shop' / 'big.bin'
        big.write_bytes(os.urandom(300_000) + b'x' * 700_000)
        with patch.object(server, 'PIECE', 65536):
            self.step('backup')
        folder = self.kept()
        out = subprocess.run(['tar', '-xzOf', str(folder / server.FILES), str(big).lstrip('/')], capture_output=True)
        self.assertEqual((out.returncode, out.stdout == big.read_bytes()), (0, True))
        self.assertEqual(subprocess.run(['sha256sum', '-c', '--quiet', 'checksums.txt'], cwd=folder, capture_output=True).returncode, 0)

    def test_a_disk_that_gives_back_something_else_is_noticed(self):
        real = server.pack

        def worn(target, *argv, **given):
            digest = real(target, *argv, **given)
            if target.name == server.FILES:
                with open(target, 'r+b') as stream:
                    stream.seek(20); stream.write(b'?')
            return digest
        with patch.object(server, 'pack', worn):
            self.assertIn('sites-files.tgz is not what was written', self.step('backup', stops=True))

    def test_a_backup_that_was_stopped_is_not_used(self):
        with patch.object(server, 'checksum', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.step('backup')
        self.assertEqual(server.backups(), [])
        self.assertIn('No backup folder', self.step('restore', stops=True, what='settings'))

    def test_it_says_how_far_it_is(self):
        shown, clock = [], iter([0, 2, 2.5, 100, 190])
        with patch.object(server, 'working', lambda name, text: shown.append(text)), patch.object(server.time, 'monotonic', lambda: next(clock)):
            progress = server.Progress('Files', 20 * 1024 ** 3)
            for number in (1, 1, 8, 9):
                progress.add(number * 1024 ** 3)
        self.assertEqual(shown, ['5%, 1.0 GB of 20 GB', '50%, 10 GB of 20 GB, about 2 min left', '95%, 19 GB of 20 GB, almost done'])

    def test_every_mark_can_be_shown_by_any_console(self):
        for args in (['look'], ['backup']):
            self.assertTrue(self.step(*args).isascii())

    def test_ats_that_does_not_come_back_is_said(self):
        self.running = False
        self.assertIn('Not running again', self.step('backup', stops=True))

    def test_restore_settings_and_keep_what_was_there(self):
        self.step('backup')
        (self.etc / 'config.yml').write_text('broken')
        (self.ats / 'ats.db').write_text('broken')
        self.step('restore', what='settings')
        self.assertIn('default_storage', (self.etc / 'config.yml').read_text())
        self.assertEqual(((self.root / 'before' / 'etc-ats' / 'config.yml').read_text(), (self.root / 'before' / 'ats.db').read_text()), ('broken', 'broken'))
        with contextlib.closing(sqlite3.connect(self.ats / 'ats.db')) as db:
            self.assertEqual(db.execute('SELECT name FROM services').fetchall(), [('shop',)])

    def test_restore_one_site(self):
        self.step('backup')
        site = self.disk / 'api' / 'shop'
        (site / '.env').write_text('KEY=wrong')
        self.step('restore', what='site', name='shop')
        self.assertEqual((site / '.env').read_text(), 'KEY=1')
        self.assertEqual((self.root / 'before' / 'shop' / '.env').read_text(), 'KEY=wrong')
        for name in ('other', 'sho', '../shop', '-x y'):
            self.step('restore', stops=True, what='site', name=name)
        self.assertEqual((site / '.env').read_text(), 'KEY=1')

    def test_a_damaged_backup_changes_nothing(self):
        self.step('backup')
        with open(self.kept() / server.SETTINGS, 'ab') as target:
            target.write(b'x')
        self.assertIn('damaged', self.step('restore', stops=True, what='settings'))
        self.assertFalse((self.root / 'before').exists())
        with patch.object(move, 'needs_docker'):
            self.assertIn('has no new-monitor.tgz', self.step('restore', stops=True, what='monitor'))

    def test_a_machine_that_has_ats_is_not_overwritten(self):
        self.step('backup')
        self.assertIn('already on this server', self.step('restore', stops=True, what='machine'))

    def test_update_keeps_an_edit_or_changes_nothing(self):
        def git(*argv, at=self.ats):
            subprocess.run(['git', '-c', 'user.name=x', '-c', 'user.email=x@example.com', '-C', str(at), *argv], check=True, capture_output=True)
        origin, other = self.root / 'origin.git', self.root / 'other'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
        git('init', '-q', '-b', 'main'); git('add', 'app.py'); git('commit', '-qm', 'one'); git('remote', 'add', 'origin', str(origin)); git('push', '-qu', 'origin', 'main')
        subprocess.run(['git', 'clone', '-q', str(origin), str(other)], check=True)
        (other / 'new.py').write_text('x'); git('add', '.', at=other); git('commit', '-qm', 'two', at=other); git('push', '-q', at=other)
        with open(self.ats / 'app.py', 'a') as target:
            target.write('# mine\n')
        self.assertIn('--set-edits-aside', self.step('update', stops=True))
        self.assertIn('# mine', (self.ats / 'app.py').read_text())
        self.step('update', set_edits_aside=True)
        self.assertNotIn('# mine', (self.ats / 'app.py').read_text())
        self.assertTrue((self.ats / 'new.py').is_file())
        self.assertIn('+# mine', next(self.home.glob('ats-edit-*.patch')).read_text())
        git('commit', '--allow-empty', '-qm', 'only here')
        self.assertIn('not on GitHub', self.step('update', stops=True))

    def test_lines_fit_the_terminal_and_commands_stay_whole(self):
        command = '  scp -r me@192.168.1.20:' + 'x' * 80 + ' .'
        text = 'back    ' + 'word ' * 40 + '\n\n' + command
        with patch.object(move.sys, 'stdout', argparse.Namespace(isatty=lambda: True)), patch.object(move.shutil, 'get_terminal_size', lambda: os.terminal_size((60, 20))):
            lines = move.fitted(text).split('\n')
        self.assertEqual(lines[-1], command)
        self.assertTrue(all(len(x) < 60 for x in lines[:-1]))
        self.assertTrue(lines[1].startswith('        word'))

    def test_back_stops_when_the_old_monitor_was_deleted(self):
        move.STATE.parent.mkdir()
        move.STATE.write_text(json.dumps({'unit': 'monitor.service', 'port': 9998, 'switched': 1, 'joined': 1}))
        done = []
        with patch.object(move, 'shown', lambda unit, *names: {'WorkingDirectory': str(self.root / 'deleted')}), patch.object(move, 'compose', lambda *a, **k: done.append(a)):
            with self.assertRaisesRegex(move.Stop, 'nothing to go back to'):
                move.back(argparse.Namespace(yes=True))
        self.assertEqual((done, self.calls), ([], []))


if __name__ == '__main__':
    unittest.main()
