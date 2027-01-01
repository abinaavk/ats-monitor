"""Error alerts: when a site counts as failing, when it stays silent, what the message says, and who sees what."""
import json
import time
import unittest
from unittest.mock import patch

import ats_mutes
import central_backups
import cloudflare_central as cloudflare
import error_alerts
import test_fleet_api
import visits

ZONE = 'a' * 32
NOW = 1798797600 + 20 * 60              # 2027-01-01 10:20 UTC
SHOP = 'shop.example.com'


def minutes(*rows):
    """{minute: [requests, failed, {status}]} from (minutes ago, requests, failed[, status])."""
    return {NOW - 60 - ago * 60: [n, bad, {str((more or [500])[0]): bad} if bad else {}] for ago, n, bad, *more in rows}


class JudgeTests(unittest.TestCase):
    def judge(self, *rows, share=0.2, failing=False):
        return error_alerts.judge(minutes(*rows), NOW, share, failing)

    def test_many_errors_in_a_quarter_of_an_hour(self):
        found = self.judge(*[(m, 10, 4) for m in range(1, 6)])
        self.assertEqual((found['failed'], found['requests'], found['span'], found['minutes']), (20, 50, error_alerts.RECENT, 5))

    def test_a_few_errors_among_many_good_answers_are_no_alarm(self):
        rows = [(m, 1000, 5) for m in range(1, 10)]
        self.assertIsNone(self.judge(*rows))
        self.assertIsNone(self.judge(*rows, share=0.05))
        self.assertTrue(self.judge(*[(m, 100, 6) for m in range(1, 10)], share=0.05))

    def test_a_restart_is_no_alarm_however_many_ran_into_it(self):
        self.assertIsNone(self.judge((1, 300, 300), (2, 300, 300)))

    def test_a_site_with_three_visitors_an_hour_is_noticed_too(self):
        self.assertEqual(self.judge((5, 1, 1), (25, 1, 1), (50, 1, 1))['span'], error_alerts.LONG)
        self.assertIsNone(self.judge((5, 1, 1), (50, 1, 1)))                                      # two are too few to say
        self.assertIsNone(self.judge((5, 3, 1), (25, 3, 1), (50, 3, 1)))                          # most of its pages work
        self.assertIsNone(self.judge((25, 1, 1), (40, 1, 1), (50, 1, 1)))                         # and it is over already

    def test_it_ends_when_errors_are_rare_and_not_at_the_edge(self):
        self.assertTrue(self.judge((1, 100, 15), failing=True))                                   # under the share, and still failing
        self.assertIsNone(self.judge((1, 100, 5), failing=True))
        self.assertTrue(self.judge((30, 10, 9), failing=True))                                    # nobody came since: still what is known
        self.assertIsNone(self.judge(failing=True))

    def test_a_sampled_count_never_says_more_failed_than_came(self):
        found = self.judge((1, 1, 4), (2, 0, 4), (3, 2, 4))
        self.assertLessEqual(found['failed'], found['requests'])


class ErrorAlertTests(test_fleet_api.FleetBase):
    def setUp(self):
        super().setUp()
        if 'error_alerts' not in self.app.blueprints:
            self.app._got_first_request = False
            self.app.register_blueprint(error_alerts.bp)
        self.rows, self.pages, self.asked, self.told, self.fail = {}, [], [], [], None
        self.services = [{'name': 'shop', 'domain': SHOP, 'healthy': True, 'last_deploy': {'timestamp': time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(NOW - 60 - 9 * 60)), 'status': 'success'}},
                         {'name': 'blog', 'domain': 'blog.example.com', 'healthy': True}]
        for patcher in (patch.object(cloudflare, '_call', self.cloudflare), patch.object(cloudflare, 'status', lambda: {'connected': True, 'zones': []}),
                        patch.object(cloudflare, '_zones', lambda: [{'id': ZONE, 'name': 'example.com'}]),
                        patch.object(central_backups, '_services', lambda server: self.services if server['secret'] else []), patch.object(central_backups, '_store', lambda: self.primary)):
            patcher.start()
            self.addCleanup(patcher.stop)
        visits.find_sites(self.primary)

    def cloudflare(self, method, path, body=None, **kw):
        self.assertEqual((method, path), ('POST', '/graphql'))
        if self.fail:
            return {'data': None, 'errors': [{'message': self.fail}]}
        self.asked.append(body)
        if 'query Pages' in body['query']:
            groups = {'httpRequestsAdaptiveGroups': [{'count': n, 'dimensions': {'clientRequestPath': p, 'edgeResponseStatus': s}} for p, s, n in self.pages]}
        else:
            groups = {'all': [], 'failed': []}
            for host, found in self.rows.items():
                for at, (n, bad, statuses) in found.items():
                    at = visits.iso(at)
                    groups['all'].append({'count': n, 'dimensions': {'datetimeMinute': at, 'clientRequestHTTPHost': host.upper()}})
                    groups['failed'] += [{'count': b, 'dimensions': {'datetimeMinute': at, 'clientRequestHTTPHost': host, 'edgeResponseStatus': int(s)}} for s, b in statuses.items()]
        return {'data': {'viewer': {'zones': [groups]}}, 'errors': None}

    def look(self, now=NOW):
        error_alerts.look(self.primary, now, tell=lambda store, *what: self.told.append(what))
        return (self.primary.kv_get(error_alerts.STATE) or {}).get('sites') or {}

    def failing(self, **kw):
        self.rows = {SHOP: minutes(*[(m, 10, 4) for m in range(1, 8)]), 'blog.example.com': minutes((1, 50, 0))}

    def page(self, client=None):
        return (client or self.client).get('/api/error-alerts').json['data']

    def test_one_message_when_it_starts_and_one_when_it_is_over(self):
        self.failing()
        self.pages = [['/checkout', 500, 20], ['/api/cart', 502, 8]]
        self.look()
        self.look(NOW + 30)
        self.assertEqual(len(self.told), 1)
        title, text, level = self.told[0]
        self.assertEqual((title, level), ('shop: pages are failing', 'warn'))
        self.assertEqual(text, 'shop.example.com: 28 of 70 requests failed in the last 15 minutes (40%). Most on /checkout (500), /api/cart (502). It began 2 minutes after the last update.')
        self.assertEqual([f['service'] for f in self.page()['failing']], ['shop'])
        self.rows = {SHOP: minutes(*[(m, 10, 0) for m in range(1, 15)])}
        self.look(NOW + 60)
        self.assertEqual([t[0] for t in self.told[1:]], ['shop: its pages work again'])
        self.assertEqual(self.page()['failing'], [])

    def test_it_asks_for_numbers_only_and_for_pages_only_of_a_site_that_fails(self):
        self.look()
        self.assertEqual(len(self.asked), 1)
        for word in ('clientIP', 'userAgent', 'clientCountry', 'Referer', 'clientRequestPath', 'Query'):
            self.assertNotIn(word, self.asked[0]['query'])
        self.failing()
        self.look()
        self.assertEqual(self.asked[-1]['variables']['filter']['clientRequestHTTPHost'], SHOP)

    def test_keys_and_addresses_in_a_path_are_left_out(self):
        self.failing()
        self.pages = [['/reset/eyJhbGciOiJIUzI1NiJ9abcdef', 500, 9], ['/u/someone@example.com/edit', 500, 5], ['/f/0123456789abcdef?x=1', 500, 2]]
        self.look()
        text = self.told[0][1]
        self.assertIn('/reset/… (500), /u/…/edit (500), /f/… (500)', text)

    def test_a_site_that_is_down_has_its_own_alert(self):
        self.failing()
        self.services[0]['healthy'] = False
        sites = self.look()
        self.assertEqual((self.told, sites[SHOP]['down']), ([], True))
        self.services[0]['healthy'] = True
        self.look()
        self.assertEqual(len(self.told), 1)                                                        # it runs again and still fails

    def test_a_server_that_is_down_or_does_not_answer_is_not_told_twice(self):
        self.failing()
        self.primary.kv_set('fleet_state', {s['server']: {'status': 'down'} for s in self.primary.kv_get(visits.SITES)['sites']})
        self.look()
        self.primary.kv_set('fleet_state', {})
        with patch.object(central_backups, '_services', side_effect=central_backups.BackupError('no answer')):
            self.look()
        self.assertEqual(self.told, [])

    def test_a_muted_site_is_silent_until_its_mute_ends(self):
        self.failing()
        server = self.primary.kv_get(visits.SITES)['sites'][0]['server']
        ats_mutes.add(self.primary, server, error_alerts.key('shop'), '1h', tone='bad', now=NOW)
        self.look()
        self.assertEqual(self.told, [])
        self.assertEqual(len(self.page()['failing']), 1)                                           # shown, and marked as muted there
        ats_mutes.remove(self.primary, server, error_alerts.key('shop'))
        self.look()
        self.assertEqual(len(self.told), 1)

    def test_an_until_fixed_mute_ends_with_the_errors(self):
        self.failing()
        self.look()
        server = self.primary.kv_get(visits.SITES)['sites'][0]['server']
        ats_mutes.add(self.primary, server, error_alerts.key('shop'), 'fixed', tone='bad', now=NOW)
        self.look(NOW + 700)
        self.assertEqual(len(ats_mutes.load(self.primary, NOW + 700)), 1)
        self.rows = {}
        self.look(NOW + 800)
        self.look(NOW + 1500)
        self.assertEqual(ats_mutes.load(self.primary, NOW + 1500), [])

    def test_an_answer_that_does_not_come_changes_nothing_and_is_said_after_hours(self):
        self.failing()
        self.look()
        self.fail = 'not authorized for that account'
        self.assertIn(SHOP, self.look(NOW + 120))
        self.assertIn('Zone > Analytics > Read', self.page()['errors'][0])
        self.look(NOW + 7 * 3600)
        self.look(NOW + 8 * 3600)
        self.assertEqual([t[0] for t in self.told], ['shop: pages are failing', 'Failing pages are not being watched'])

    def test_off_asks_nothing(self):
        self.failing()
        self.look()
        reply = self.client.put('/api/error-alerts', json={'on': False}, headers={'X-Requested-With': 'ats-monitor'})
        self.assertEqual((reply.status_code, reply.json['data']['on']), (200, False))
        self.asked = []
        self.look()
        self.assertEqual((self.asked, self.page()['failing']), ([], []))

    def test_settings_are_checked_and_need_the_page(self):
        headers = {'X-Requested-With': 'ats-monitor'}
        for body in ({}, {'on': 1}, {'on': True, 'level': 'all'}, {'on': True, 'x': 1}, []):
            self.assertEqual(self.client.put('/api/error-alerts', json=body, headers=headers).status_code, 400, body)
        self.assertEqual(self.client.put('/api/error-alerts', json={'on': True}).status_code, 403)
        self.assertEqual(self.client.put('/api/error-alerts', json={'on': True, 'level': 'few'}, headers=headers).json['data']['level'], 'few')
        self.assertEqual(self.app.test_client().get('/api/error-alerts').status_code, 401)

    def test_others_see_only_the_sites_they_may_look_at(self):
        class Who:
            def allows(self, group, kind, name, server): return name == 'blog'
        kept = error_alerts._keep(Who(), None, {'ok': True, 'data': {'errors': ['x'], 'failing': [{'service': 'shop', 'server': 's'}, {'service': 'blog', 'server': 's'}]}})
        self.assertEqual((kept['data']['errors'], [f['service'] for f in kept['data']['failing']]), ([], ['blog']))


if __name__ == '__main__':
    unittest.main()
