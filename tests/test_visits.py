"""Visits: what is asked of Cloudflare, how the answers are added up and kept, and what the page gets for whom."""
import json
import time
import unittest
from unittest.mock import patch

import access
import central_backups
import cloudflare_central as cloudflare
import test_fleet_api
import visits

ZONE, OTHER = 'a' * 32, 'b' * 32
NOW = 1798797600 + 20 * 60              # 2027-01-01 10:20 UTC
HOUR, DAY = 3600, 86400


class VisitsTests(test_fleet_api.FleetBase):
    def setUp(self):
        super().setUp()
        if 'visits' not in self.app.blueprints:
            self.app._got_first_request = False
            self.app.register_blueprint(visits.bp)
        self.asked, self.rows, self.fail = [], [], {}
        self.span, self.back = 30 * DAY, 31 * DAY
        self.services = [{'name': 'shop', 'domain': 'shop.example.com'}, {'name': 'blog', 'domain': 'Blog.Example.com/'}, {'name': 'wild', 'domain': '*.example.com'},
                         {'name': 'away', 'domain': 'site.elsewhere.org'}, {'name': 'none', 'domain': None}]
        for patcher in (patch.object(cloudflare, '_call', self.cloudflare), patch.object(cloudflare, 'status', lambda: {'connected': True, 'zones': []}),
                        patch.object(cloudflare, '_zones', lambda: [{'id': ZONE, 'name': 'example.com'}, {'id': OTHER, 'name': 'other.net'}]),
                        patch.object(central_backups, '_services', lambda server: self.services if server['secret'] else []), patch.object(central_backups, '_store', lambda: self.primary)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def cloudflare(self, method, path, body=None, **kw):
        """Cloudflare's GraphQL API: it answers from self.rows [(host, hour, status, requests, visits)]."""
        self.assertEqual((method, path), ('POST', '/graphql'))
        variables = body['variables']
        if variables['zoneTag'] in self.fail:
            error = self.fail[variables['zoneTag']]
            if isinstance(error, Exception):
                raise error
            return {'data': None, 'errors': [{'message': error, 'extensions': {'code': 'authz'} if 'authorized' in error else {}}]}
        if 'settings' in body['query']:
            return {'data': {'viewer': {'zones': [{'settings': {'httpRequestsAdaptiveGroups': {'enabled': True, 'maxDuration': self.span, 'notOlderThan': self.back}}}]}}, 'errors': None}
        f = variables['filter']
        self.asked.append(f)
        rows = [r for r in self.rows if r[0].lower() in f['clientRequestHTTPHost_in'] and f['datetime_geq'] <= visits.iso(r[1]) < f['datetime_lt']]
        return {'data': {'viewer': {'zones': [{'httpRequestsAdaptiveGroups': [
            {'count': n, 'sum': {'visits': v}, 'dimensions': {'datetimeHour': visits.iso(at), 'clientRequestHTTPHost': host, 'edgeResponseStatus': status}}
            for host, at, status, n, v in rows[:visits.ROWS]]}]}}, 'errors': None}

    def round(self, now=NOW):
        visits.find_sites(self.primary)
        visits.read(self.primary, now)

    def hours(self, host='shop.example.com'):
        with visits.book(self.primary) as db:
            return [tuple(r)[1:] for r in db.execute('SELECT * FROM hours WHERE host=? ORDER BY at', (host,))]

    def page(self, client=None, path='', **query):
        with patch.object(visits, 'clock', lambda: NOW):
            return (client or self.client).get('/api/visits' + path, query_string=query)

    def test_it_asks_for_sums_of_the_sites_only_and_nothing_about_a_visitor(self):
        self.round()
        self.assertEqual({h for f in self.asked for h in f['clientRequestHTTPHost_in']}, {'shop.example.com', 'blog.example.com'})
        for word in ('clientIP', 'userAgent', 'clientRequestPath', 'clientCountry', 'Referer'):
            self.assertNotIn(word, visits.QUERY + json.dumps(self.asked))
        self.assertEqual(self.page().json['data']['source']['outside'], ['site.elsewhere.org'])

    def test_requests_are_sorted_into_visits_refused_and_failed(self):
        at = NOW - NOW % HOUR
        self.rows = [('Shop.Example.com', at, 200, 50, 9), ('shop.example.com', at, 404, 3, 1), ('shop.example.com', at, 503, 2, 0), ('shop.example.com', at, 530, 4, 0), ('shop.example.com', at, 301, 5, 0)]
        self.round()
        self.assertEqual(self.hours(), [(at, 10, 64, 3, 6)])

    def test_the_first_look_goes_back_a_month_and_the_next_ones_read_the_last_hours_again(self):
        self.round()
        self.assertEqual(self.asked[0]['datetime_geq'], visits.iso(NOW - NOW % HOUR + HOUR - 30 * DAY))
        self.assertEqual(self.asked[-1]['datetime_lt'], visits.iso(NOW))
        for first, second in zip(self.asked, self.asked[1:]):
            self.assertEqual(first['datetime_lt'], second['datetime_geq'])
        late = NOW - NOW % HOUR - HOUR
        self.rows, self.asked = [('shop.example.com', late, 200, 7, 2)], []
        self.round(NOW + 600)
        self.assertEqual([f['datetime_geq'] for f in self.asked], [visits.iso(late - 2 * HOUR)])
        self.rows = [('shop.example.com', late, 200, 8, 3)]
        self.round(NOW + 1200)
        self.assertEqual(self.hours(), [(late, 3, 8, 0, 0)])                                   # the same hour, not added twice

    def test_after_a_week_without_the_monitor_nothing_is_missing(self):
        self.round()
        gap = [NOW - NOW % HOUR + d * DAY for d in range(1, 8)]
        self.rows = [('shop.example.com', at, 200, 5, 1) for at in gap]
        self.round(NOW + 8 * DAY)
        self.assertEqual([h[0] for h in self.hours()], gap)

    def test_a_site_added_later_gets_its_past_without_reading_the_others_again(self):
        self.round()
        self.services.append({'name': 'new', 'domain': 'new.example.com'})
        self.asked = []
        self.round(NOW + 600)
        whole = [f for f in self.asked if f['datetime_geq'] < visits.iso(NOW - DAY)]
        self.assertEqual({tuple(f['clientRequestHTTPHost_in']) for f in whole}, {('new.example.com',)})

    def test_it_keeps_to_what_the_plan_allows(self):
        self.span, self.back = DAY, 7 * DAY
        self.round()
        self.assertGreater(self.asked[0]['datetime_geq'], visits.iso(NOW - 7 * DAY))
        self.assertEqual(len(self.asked), 7)

    def test_an_answer_that_is_full_is_asked_again_in_halves(self):
        at = NOW - NOW % HOUR
        self.rows = [('shop.example.com', at - h * HOUR, s, 1, 1) for h in range(6, 0, -1) for s in (200, 404)]
        with patch.object(visits, 'ROWS', 5):
            self.round()
        self.assertEqual(sum(h[2] for h in self.hours()), 12)

    def test_a_missing_permission_is_named_and_keeps_what_was_read(self):
        self.rows = [('shop.example.com', NOW - NOW % HOUR, 200, 1, 1)]
        self.round()
        self.fail[ZONE] = "zone 'x' is not authorized for that account"
        self.round(NOW + 600)
        source = self.page().json['data']['source']
        self.assertEqual((source['errors'][0]['kind'], source['errors'][0]['zone'], source['at']), ('permission', 'example.com', NOW))
        self.assertEqual(len(self.hours()), 1)
        self.fail[ZONE] = cloudflare.CloudflareError('refused', 'denied', 403)
        self.round(NOW + 1200)
        self.assertEqual(self.page().json['data']['source']['errors'][0]['kind'], 'permission')
        self.fail[ZONE] = 'limit reached'
        self.round(NOW + 1800)
        self.assertEqual(self.page().json['data']['source']['errors'][0]['kind'], 'failed')

    def test_days_stay_after_their_hours_went(self):
        old = NOW - NOW % DAY - 20 * DAY + 5 * HOUR
        self.rows = [('shop.example.com', old, 200, 5, 1), ('shop.example.com', old + HOUR, 500, 6, 1)]
        self.round()
        visits.tidy(self.primary, NOW + 20 * DAY)
        self.assertEqual(self.hours(), [])
        with visits.book(self.primary) as db:
            self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM days')], [('shop.example.com', old - 5 * HOUR, 2, 11, 0, 6)])
            visits.tidy(self.primary, NOW + 500 * DAY)
        with visits.book(self.primary) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM days').fetchone()[0], 0)

    def test_bars_follow_the_clock_of_the_person_who_looks(self):
        midnight_india = NOW - NOW % DAY - 5 * HOUR                      # 19:00 UTC: the first whole hour of Jan 1 in India
        self.rows = [('shop.example.com', midnight_india - HOUR, 200, 1, 1), ('shop.example.com', midnight_india, 200, 1, 2), ('shop.example.com', NOW - NOW % HOUR, 200, 1, 4)]
        self.round()
        for offset, last_two in ((19800, [1, 6]), (0, [3, 4])):
            data = self.page(range='week', offset=offset).json['data']
            shop = next(s for s in data['sites'] if s['service'] == 'shop')
            self.assertEqual(([b[0] for b in shop['bars'][-2:]], len(data['starts'])), (last_two, 7))
        for span, count in (('day', 24), ('month', 30), ('year', 53)):
            data = self.page(range=span, offset=19800).json['data']
            shop = next(s for s in data['sites'] if s['service'] == 'shop')
            self.assertEqual((len(data['starts']), sum(b[0] for b in shop['bars'])), (count, 7), span)
            self.assertLessEqual(data['starts'][-1], NOW)
        self.assertEqual(self.page(range='decade').status_code, 400)

    def test_everyone_sees_only_their_own_sites(self):
        self.round()
        everything = {'starts': [], 'sites': [{'service': 'shop', 'server': 's1'}, {'service': 'blog', 'server': 's1'}], 'source': {'errors': [{'zone': 'example.com'}], 'outside': ['x'], 'error': None}}
        account = {'id': 'm', 'name': 'Maya', 'admin': False}
        who = access.Who(account, grants=[{'server': 's1', 'kind': 'service', 'name': 'shop', 'perms': ['read']}])
        kept = visits._keep(who, None, {'ok': True, 'data': everything})['data']
        self.assertEqual(([s['service'] for s in kept['sites']], kept['source']['outside'], kept['source']['errors']), (['shop'], [], []))
        self.assertEqual(self.app.test_client().get('/api/visits').status_code, 401)

    def test_one_service_and_a_monitor_without_cloudflare(self):
        self.round()
        self.assertEqual([s['host'] for s in self.page(path=f'/{self.sid}/blog').json['data']['sites']], ['blog.example.com'])
        with patch.object(cloudflare, 'status', lambda: {'connected': False}):
            visits.read(self.primary, NOW)
            self.assertFalse(self.page().json['data']['source']['connected'])
        with patch.object(central_backups, '_store', lambda: None):
            self.assertIsNone(self.page().json['data'])

    def test_a_server_that_is_away_keeps_its_sites(self):
        visits.find_sites(self.primary)
        with patch.object(central_backups, '_services', side_effect=central_backups.BackupError('away')):
            self.assertEqual({s['service'] for s in visits.find_sites(self.primary)}, {'shop', 'blog', 'away'})

    def test_the_real_call_reads_graphql_answers(self):
        class Reply:
            status = 200
            def read(self, n): return json.dumps({'data': {'viewer': {'zones': []}}, 'errors': None}).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
        patch.stopall()
        with patch.object(cloudflare, '_opener', type('O', (), {'open': lambda self, req, timeout: Reply()})()), patch.object(cloudflare, '_token', lambda: 'x' * 40):
            self.assertIn('data', cloudflare._call('POST', '/graphql', body={}))


if __name__ == '__main__':
    unittest.main()
