"""Alerts on phones: what goes on the list, who may read it with which key, and when a phone stops getting them."""
import importlib.util
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

import accounts
import ats_notify
import phone_alerts
import security
import test_fleet_api

APP = {'X-ATS-App': '1'}
# The Monitor's own copy: on the path of these tests is the one of ATS, which has no phones.
spec = importlib.util.spec_from_file_location('control_fleet', Path(__file__).resolve().parents[1] / 'control' / 'ats_fleet.py')
ats_fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ats_fleet)


class PhoneAlertsTests(test_fleet_api.FleetBase):
    def setUp(self):
        super().setUp()
        if 'phone_alerts' not in self.app.blueprints:
            self.app._got_first_request = False
            self.app.register_blueprint(phone_alerts.bp)
        for patcher in (patch.object(phone_alerts, 'LOOK', 0.05), patch.object(phone_alerts, 'HOLD', 0.4), patch.object(phone_alerts, 'WORKER', None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.phone = self.app.test_client()
        self.signed = self.sign_in(self.phone)

    def sign_in(self, client, **who):
        answer = client.post('/api/app/login', json=dict({'password': self.password(), 'model': 'Pixel 9', 'lock': 'fingerprint'}, **who), headers=APP)
        self.assertEqual(answer.status_code, 200, answer.json)
        return answer.json

    def password(self):
        return 'password'

    def turn(self, mode='now', client=None):
        return (client or self.phone).post('/api/app/alerts', json={'mode': mode}, headers=APP)

    def ask(self, key, after=None, wait=False):
        """As the phone asks while the app is closed: no cookies, only its key."""
        query = {k: v for k, v in (('after', after), ('wait', '1' if wait else None)) if v is not None}
        return self.app.test_client().get('/api/app/alerts/new', query_string=query, headers={phone_alerts.HEADER: key} if key else {})

    def test_a_phone_gets_what_happens_after_it_turned_alerts_on_and_each_thing_once(self):
        phone_alerts.keep(self.primary, 'Old', 'before')
        on = self.turn().json
        self.assertEqual(self.ask(on['key'], on['last']).json['alerts'], [])
        phone_alerts.keep(self.primary, 'One', 'first', 'down')
        phone_alerts.keep(self.primary, 'Two', 'second', 'error')
        got = self.ask(on['key'], on['last']).json
        self.assertEqual([(a['title'], a['message'], a['level']) for a in got['alerts']], [('One', 'first', 'down'), ('Two', 'second', 'down')])
        self.assertEqual(self.ask(on['key'], got['last']).json['alerts'], [])

    def test_a_held_question_is_answered_when_something_happens_and_when_the_monitor_stops(self):
        on = self.turn().json
        threading.Timer(0.1, phone_alerts.keep, (self.primary, 'Now', 'x')).start()
        with patch.object(phone_alerts, 'HOLD', 10):
            began = time.monotonic()
            self.assertEqual(self.ask(on['key'], on['last'], wait=True).json['alerts'][0]['title'], 'Now')
            with patch.object(phone_alerts, 'WORKER', type('W', (), {'alive': False})):
                self.assertEqual(self.ask(on['key'], on['last'] + 1, wait=True).json['alerts'], [])
            self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.ask(on['key'], on['last'] + 1, wait=True).json['alerts'], [])          # nothing happened: an empty answer after HOLD

    def test_a_long_absence_gives_the_newest_and_says_how_many_more(self):
        on = self.turn().json
        for n in range(30):
            phone_alerts.keep(self.primary, f'n{n}', 'x')
        got = self.ask(on['key'], on['last']).json
        self.assertEqual((len(got['alerts']), got['more'], got['alerts'][-1]['title']), (20, 10, 'n29'))

    def test_a_list_that_started_again_does_not_leave_the_phone_deaf(self):
        on = self.turn().json
        phone_alerts.keep(self.primary, 'a', 'x')
        got = self.ask(on['key'], 9999, wait=True).json
        self.assertEqual((got['alerts'], got['last']), ([], phone_alerts.last(self.primary)))

    def test_the_list_stays_short_and_its_numbers_never_come_back(self):
        with patch.object(phone_alerts, 'KEEP_ROWS', 5):
            for n in range(12):
                phone_alerts.keep(self.primary, str(n), 'x')
        phone_alerts.keep(self.primary, 'later', 'x', now=time.time() + 31 * 86400)
        with self.primary.db() as db:
            self.assertEqual([r['title'] for r in db.execute('SELECT title FROM phone_alerts')], ['later'])
        self.assertEqual(phone_alerts.last(self.primary), 13)

    def test_the_key_reads_alerts_and_nothing_else_and_only_its_hash_is_stored(self):
        on = self.turn().json
        for path in ('/api/fleet', '/api/alerts', '/api/settings'):
            self.assertEqual(self.app.test_client().get(path, headers={phone_alerts.HEADER: on['key'], 'Cookie': f"ats_device={on['key']}; ats_session={on['key']}"}).status_code, 401, path)
        for key in (None, '', 'x' * 43, self.signed['credential'], self.signed['session']):
            self.assertEqual(self.ask(key, 0).status_code, 401)
        with self.app.app_context(), security.database() as db:
            self.assertNotIn(on['key'], str([tuple(r) for r in db.execute('SELECT * FROM devices')]))

    def test_it_stops_when_turned_off_changed_signed_out_logged_out_or_revoked(self):
        first = self.turn().json['key']
        second = self.turn('quarter').json['key']
        self.assertEqual((self.ask(first, 0).status_code, self.ask(second, 0).status_code), (401, 200))
        self.assertIsNone(self.turn('off').json['key'])
        self.assertEqual(self.ask(second, 0).status_code, 401)
        for action in ('logout', 'revoke'):
            with self.subTest(action):
                client = self.app.test_client()
                device = self.sign_in(client)['device_id']
                key = self.turn(client=client).json['key']
                self.assertEqual(self.ask(key, 0).status_code, 200)
                self.assertEqual(self.post(f'/api/settings/devices/{device}/{action}', {'password': self.password()}).status_code, 200)
                self.assertEqual(self.ask(key, 0).status_code, 401)
        key = self.turn().json['key']
        self.phone.post('/logout', headers={'Origin': 'http://localhost'})
        self.assertEqual(self.ask(key, 0).status_code, 401)

    def test_only_the_app_turns_it_on_and_only_an_administrator(self):
        self.assertEqual(self.phone.post('/api/app/alerts', json={'mode': 'now'}).status_code, 400)          # a form on another site has no such header
        self.assertEqual(self.turn('hourly').status_code, 400)
        self.assertEqual(self.app.test_client().post('/api/app/alerts', json={'mode': 'now'}, headers=APP).status_code, 401)
        self.assertEqual(self.turn(client=self.client).status_code, 400)                                       # a browser
        key = self.turn().json['key']
        account = {'id': accounts.OWNER, 'admin': False, 'must_change': False}
        with patch.object(accounts, 'active', return_value=account):
            self.assertEqual(self.ask(key, 0).status_code, 401)

    def test_the_pages_show_the_phone_and_send_it_a_test(self):
        on = self.turn('quarter').json
        phone = self.client.get('/api/alerts').json['phones'][0]
        self.assertEqual((phone['name'], phone['mode'], phone['asked']), ('Android app · Pixel 9', 'quarter', None))
        self.assertEqual(self.post('/api/alerts/test', {'channel': 'phone'}).status_code, 200)
        self.assertEqual(self.ask(on['key'], on['last']).json['alerts'][0]['title'], 'ATS test alert')
        self.assertIsNotNone(self.client.get('/api/alerts').json['phones'][0]['asked'])
        device = next(d for d in self.client.get('/api/settings/devices').json['devices'] if d['id'] == self.signed['device_id'])
        self.assertEqual(device['alerts'], 'quarter')
        self.assertNotIn('alert_hash', device)

    def test_the_fleet_watcher_puts_what_it_announces_on_the_list_without_any_channel(self):
        gone, back = (lambda server: (False, None, 'no answer')), (lambda server: (True, None, None))
        sent = []
        for check in (gone, gone, gone, back):
            ats_fleet.cycle(self.primary, probe=check, send=lambda *a, **k: sent.append(a), local=lambda: None)
        with self.primary.db() as db:
            rows = [(r['level'], r['title']) for r in db.execute('SELECT level,title FROM phone_alerts ORDER BY id')]
        name = self.primary.server(self.sid)['name']
        self.assertEqual((rows, sent), ([('down', f'{name} does not answer'), ('recovered', f'{name}: sorted out')], []))

    def test_many_changes_at_once_are_not_a_phone_full_of_notifications(self):
        phone_alerts.changes(self.primary, [('warn', f's{n}', 'x') for n in range(12)])
        with self.primary.db() as db:
            titles = [r['title'] for r in db.execute('SELECT title FROM phone_alerts ORDER BY id')]
        self.assertEqual((len(titles), titles[-1]), (9, '4 more changes'))

    def test_tell_reaches_phones_even_when_a_channel_fails(self):
        with patch.object(ats_notify, 'send', side_effect=OSError('no')):
            with self.assertRaises(OSError):
                phone_alerts.tell(self.primary, 'Backup failed', 'x', 'warn')
        self.assertEqual(phone_alerts.last(self.primary), 1)


if __name__ == '__main__':
    unittest.main()

    def test_the_monitor_shows_what_was_sent_newest_first_a_page_at_a_time(self):
        for n in range(60):
            phone_alerts.keep(self.primary, f'Alert {n}', f'message {n}', 'down' if n % 3 == 0 else 'warn')
        first = self.client.get('/api/alerts/sent').json['data']
        self.assertEqual([a['title'] for a in first['alerts'][:2]], ['Alert 59', 'Alert 58'])
        self.assertEqual((len(first['alerts']), first['more'], first['kept_days']), (50, True, phone_alerts.KEEP_DAYS))
        rest = self.client.get('/api/alerts/sent', query_string={'before': first['alerts'][-1]['id']}).json['data']
        self.assertEqual(([a['title'] for a in rest['alerts']][-1], len(rest['alerts']), rest['more']), ('Alert 0', 10, False))
        down = self.client.get('/api/alerts/sent', query_string={'level': 'down'}).json['data']['alerts']
        self.assertEqual({a['level'] for a in down}, {'down'})
        self.assertEqual(len(down), 20)
        self.assertEqual(self.client.get('/api/alerts/sent', query_string={'level': 'loud'}).status_code, 400)

    def test_only_an_administrator_reads_what_was_sent(self):
        import access
        self.assertEqual(access.rule('phone_alerts.sent', 'GET'), access.ADMIN)
        self.assertNotIn('phone_alerts.sent', access.PUBLIC)
