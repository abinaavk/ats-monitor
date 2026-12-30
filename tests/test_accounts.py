"""Accounts, permissions and the log, on the whole Monitor, in both ways it can be set up (see access_base.py)."""
import unittest

from access_base import run_suite


class AccountTests(unittest.TestCase):
    def test_on_one_server(self):
        run_suite(self, 'accounts_suite', 'this')

    def test_in_control_mode_with_two_servers(self):
        run_suite(self, 'accounts_suite', 'control')


if __name__ == '__main__':
    unittest.main()
