"""terminal_runtime(): the Monitor says why the terminal cannot run instead of failing with "400 Invalid session"."""
import os
import sys
import types
import unittest
from unittest import mock

import ptyutil as app          # the check lives in ptyutil, so this test never imports (and configures) the whole Monitor

MOD = types.ModuleType('stub')


class TerminalRuntimeTests(unittest.TestCase):
    def modules(self, *names):
        return mock.patch.dict(sys.modules, {name: MOD for name in names})

    def test_the_development_server_is_fine(self):
        with mock.patch.dict(sys.modules):
            for name in [m for m in sys.modules if m.startswith('gunicorn.workers')]:
                del sys.modules[name]
            self.assertEqual(app.terminal_runtime(), (True, ''))

    def test_sync_workers_are_refused_with_the_way_out(self):
        with self.modules('gunicorn.workers.base', 'gunicorn.workers.sync'), mock.patch.dict(sys.modules, {'gunicorn.workers.ggevent': None}):
            sys.modules.pop('gunicorn.workers.ggevent')
            ok, reason = app.terminal_runtime()
        self.assertFalse(ok)
        self.assertIn('sync workers', reason)
        self.assertIn('gunicorn --config gunicorn.conf.py', reason)

    def test_several_gevent_workers_are_refused(self):
        with self.modules('gunicorn.workers.base', 'gunicorn.workers.ggevent'), \
             mock.patch('psutil.Process', return_value=mock.Mock(children=lambda: [1, 2])):
            ok, reason = app.terminal_runtime()
        self.assertFalse(ok)
        self.assertIn('2 gunicorn workers', reason)

    def test_one_gevent_websocket_worker_is_right(self):
        with self.modules('gunicorn.workers.base', 'gunicorn.workers.ggevent', 'geventwebsocket.gunicorn.workers'), \
             mock.patch('psutil.Process', return_value=mock.Mock(children=lambda: [1])):
            self.assertEqual(app.terminal_runtime(), (True, ''))


if __name__ == '__main__':
    unittest.main()
