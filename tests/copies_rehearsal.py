"""A live copy between two servers, run by the real Monitor (its page's API, its control service, its signed channel) with the real ATS of
each server and real PostgreSQL. Not part of the ordinary tests: needs what tests/move_rehearsal.py needs.

ATS_MODULE_DIR=../ats python3 tests/copies_rehearsal.py [test name]
"""
import signal
import sys
import time
import unittest

import move_rehearsal
from move_rehearsal import machine

move_rehearsal.MONITOR = move_rehearsal.MONITOR.replace('cluster_support, moves', 'cluster_support, copies, moves').replace('asyncio.run(moves.worker(store))', '''
import cloudflare_central, os                                 # the pretend Cloudflare of the two servers
real = cloudflare_central._call
def pretend(*args, **more):
    cloudflare_central.API = open(os.path.dirname(os.environ['MONITOR_CONTROL_DB']) + '/cloudflare').read()
    return real(*args, **more)
cloudflare_central._call, cloudflare_central._load = pretend, lambda: {'token': 'T' * 40}
asyncio.run(copies.worker(store))''')


class Copies(unittest.TestCase):
    setUp, ask, until = (getattr(move_rehearsal.Rehearsal, x) for x in ('setUp', 'ask', 'until'))

    def state(self):
        listed = self.ask('GET', '/api/copies')[1]['data']['sets']
        return listed[0] if listed else None

    def act(self, action, status=200, **more):
        got, body = self.ask('POST', f"/api/copies/{self.ident}/action", dict(more, action=action))
        self.assertEqual(got, status, body)

    def is_(self, condition, primary, seconds=90):
        def good():
            s = self.state()
            self.assertNotEqual(s['state'], 'failed', s)
            return s if (s['state'], s['condition'], s['primary']['name']) == ('on', condition, primary.name) else None
        return self.until(good, seconds, f'{condition} on {primary.name}')

    def begin(self):
        (self.folder / 'cloudflare').write_text(self.world.cf.url)
        for server in (self.home, self.cloud):
            server.api('databases.setup')
        self.home.api('services.deploy', dict(name='demo', domain='demo.example.com', repo_url=machine.REPO, runtime='node', env={'SECRET': 'only-here'}))
        self.home.api('databases.create', {'name': 'notes'})
        self.home.api('databases.link', {'name': 'notes', 'service': 'demo'})
        where = f'from={self.home.id}&to={self.cloud.id}&service=demo'
        status, found = self.ask('GET', '/api/copies/check?' + where)
        self.assertEqual((status, found['data']['problems'], found['data']['databases']), (200, [], ['notes']), found)
        status, made = self.ask('POST', '/api/copies', {'service': 'demo', 'from': self.home.id, 'to': self.cloud.id, 'mode': 'safe'})
        self.assertEqual(status, 202, made)
        self.ident = made['data']['id']
        self.is_('ok', self.home, 150)

    def saved(self, writer, places=('lite', 'big', 'files')):
        value = self.world.visit()[1]
        return {p: sorted(set(writer.saved) - set(value[p])) for p in places}

    def test_a_copy_changes_places_and_is_stopped(self):
        self.begin()
        writer = machine.Writer(self.world)
        self.act('switch')
        s = self.is_('ok', self.cloud)
        print(f"\n  changed places, away {s['away']} s")
        self.assertEqual([m.name for m, _ in self.world.serving()], ['cloud'])
        writer.end()
        self.assertEqual((writer.two, self.saved(writer)), (0, {'lite': [], 'big': [], 'files': []}))
        self.act('mode', mode='fast')
        self.assertEqual(self.ask('POST', '/api/manage/copy/status', {}, self.home)[0], 404)
        self.act('stop')
        self.until(lambda: self.state() is None, 60, 'the end of the copy')
        self.assertEqual(self.home.api('services.list')['services'], [])
        self.assertEqual(self.world.visit()[0], 200)
        stored = b''.join(p.read_bytes() for p in self.folder.rglob('*') if p.is_file())
        self.assertNotIn(b'only-here', stored)

    def test_the_primary_dies_a_person_lets_the_other_take_over_and_it_comes_back(self):
        self.begin()
        writer = machine.Writer(self.world)
        time.sleep(2)
        self.home.power_off()
        self.until(lambda: self.state()['gone'], 150, 'the Monitor seeing that the primary is gone')
        self.act('takeover', 400, confirm='wrong')
        self.act('takeover', confirm='demo')
        self.until(lambda: self.state()['primary']['name'] == 'cloud' and self.state()['state'] == 'on', 60, 'the takeover')
        self.assertEqual(self.world.visit()[0], 200)
        self.home.boot()
        s = self.is_('ok', self.cloud, 120)
        self.assertTrue(s['secondary']['kept'])
        writer.end()
        self.assertEqual((writer.two, self.saved(writer, ('big',))), (0, {'big': []}))
        self.assertFalse(self.home.running('demo'))

    def auto(self):
        self.begin()
        self.act('auto', on=True)
        self.until(lambda: self.state()['auto'] and not self.state()['pending'], 60, 'both servers hearing it')
        self.known()

    def known(self):
        import json
        import sqlite3

        def told():
            with sqlite3.connect(self.folder / 'registry.sqlite3') as db:
                return ((json.loads(db.execute('SELECT data FROM service_copies').fetchone()[0]).get('judge')) or {}).get('in_step')
        self.until(told, 60, 'the judge hearing that the copy is in step')

    def cut(self, what, seconds=60):
        writer, hammer, began = machine.Writer(self.world), machine.Hammer(self.home), time.monotonic()
        time.sleep(3)
        began = time.monotonic()
        what()
        self.until(lambda: self.world.visit()[0] == 200 and [m.name for m, _ in self.world.serving()] == ['cloud'], seconds, 'the takeover')
        took, lost = time.monotonic() - began, hammer.lost(self.cloud)
        print(f"\n  back after {took:.0f} s, {hammer.count} writes confirmed by PostgreSQL, {lost} missing")
        self.assertEqual(lost, 0)
        return writer

    def test_the_second_server_takes_over_by_itself(self):
        self.auto()
        writer = self.cut(self.home.power_off)
        self.home.boot()
        self.is_('ok', self.cloud, 120)
        writer.end()
        self.assertEqual((writer.two, self.saved(writer, ('big',))), (0, {'big': []}))
        self.assertTrue(any('took over by itself' in x['text'] for x in self.state()['log']))

    def test_the_monitor_and_the_primary_go_together_and_cloudflare_decides(self):
        self.auto()
        self.world.cf.no_d1.add(machine.token('cloud'))
        self.assertEqual(self.ask('POST', '/api/copies/backup', {'on': True})[0], 200)
        trouble = self.until(lambda: self.state()['troubles'], 60, 'the missing permission being said')
        self.assertEqual((trouble[0]['server'], 'Account > D1 > Edit' in trouble[0]['text']), ('cloud', True))
        self.world.cf.no_d1.clear()
        self.until(lambda: not self.state()['troubles'], 120, 'the permission being there')
        self.known()

        def both():
            self.pause()
            self.home.power_off()
        writer = self.cut(both, 90)
        self.resume()                                         # the Monitor is back, and learns what was decided without it
        self.home.boot()
        self.is_('ok', self.cloud, 120)
        writer.end()
        self.assertEqual((writer.two, self.saved(writer, ('big',))), (0, {'big': []}))
        self.known()                                          # and decides again itself
        self.home.power_off()
        self.assertTrue(self.ask('GET', '/api/copies')[1]['data']['judge']['holds'])
        self.assertEqual(self.ask('POST', '/api/copies/backup', {'on': False})[0], 200)

    def pause(self):
        self.monitor.send_signal(signal.SIGSTOP)

    def resume(self):
        self.monitor.send_signal(signal.SIGCONT)


if __name__ == '__main__':
    unittest.main(argv=sys.argv[:1] + ['Copies.' + x for x in sys.argv[1:]])
