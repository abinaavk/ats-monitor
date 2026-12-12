"""Request validators match the whole value: re.match with "$" also accepted a value ending in a newline."""
import unittest

import docker_api
import manage_api


class TrailingNewlineTests(unittest.TestCase):
    def test_manage_validators_refuse_a_trailing_newline(self):
        for check, good in ((manage_api._name, 'web'), (manage_api._branch, 'main')):
            self.assertEqual(check(good), good)
            with self.assertRaises(manage_api.ApiError, msg=check.__name__):
                check(good + '\n')
        for rx, good in ((manage_api.UNIT_RE, 'cloudflared'), (manage_api.JOB_ID_RE, '0123456789abcdef'),
                         (manage_api.FILENAME_RE, 'web-20261212.zip'), (manage_api.ENV_KEY_RE, 'TOKEN')):
            self.assertTrue(rx.fullmatch(good))
            self.assertIsNone(rx.fullmatch(good + '\n'))

    def test_docker_validators_refuse_a_trailing_newline(self):
        for rx, good in ((docker_api.REF_RE, 'nginx:latest'), (docker_api.NAME_RE, 'web'), (docker_api.PORT_RE, '8080:80'),
                         (docker_api.ENV_RE, 'A=b'), (docker_api.VOL_RE, '/data:/data:ro')):
            self.assertTrue(rx.fullmatch(good))
            self.assertIsNone(rx.fullmatch(good + '\n'))


if __name__ == '__main__':
    unittest.main()
