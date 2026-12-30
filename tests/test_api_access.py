"""API keys, approvals, the MCP server and connecting an app, on the whole Monitor, in both ways it can be set up."""
import unittest

from access_base import run_suite


class ApiAccessTests(unittest.TestCase):
    def test_on_one_server(self):
        run_suite(self, 'api_suite', 'this')

    def test_in_control_mode_with_two_servers(self):
        run_suite(self, 'api_suite', 'control')


if __name__ == '__main__':
    unittest.main()
