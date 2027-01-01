"""A push waits for its checks at GitHub (deploy_checks.py): what counts as a check that will run, every answer GitHub can give, and the
whole way of a push through the real worker with a pretend GitHub and a pretend server."""
import base64
import json
import unittest

import deploy_checks
import github_api
from test_pushes import run

A, B, C = 'a' * 40, 'b' * 40, 'c' * 40


class Triggers(unittest.TestCase):
    def test_what_a_workflow_runs_on(self):
        for text, branch, answer in (
                ('on: push', 'main', 'yes'), ('on: [push, pull_request]', 'main', 'yes'), ('on: pull_request', 'main', 'no'), ('on: [workflow_dispatch]', 'main', 'no'),
                ('"on":\n  push:\n  pull_request:\n', 'main', 'yes'), ('on:\n  - push\n  - pull_request\n', 'main', 'yes'), ('on:\n- pull_request\n', 'main', 'no'),
                ('name: x\non:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  a: 1\n', 'main', 'yes'), ('on:\n  push:\n    branches: [main]\n', 'dev', 'no'),
                ('on:\n  push:\n    branches:\n      - "release/**"\n      - main # the one\n', 'release/1/x', 'yes'), ('on:\n  push:\n    branches-ignore: [main]\n', 'main', 'no'),
                ('on:\n  push:\n    tags: ["v*"]\n', 'main', 'no'), ('on:\n  push:\n    branches: [main]\n    paths:\n      - "src/**"\n', 'main', 'maybe'),
                ('on:\n  schedule:\n    - cron: "0 0 * * *"\njobs:\n  push:\n    runs-on: x\n', 'main', 'no'), ('on: {push: {branches: [main]}}', 'main', 'maybe'),
                ('# on: push\nname: nothing\n', 'main', 'maybe'), ('on:\n  # a note\n  push:\n\n    branches:\n\n      - main\n', 'main', 'yes')):
            self.assertEqual(deploy_checks.triggers(text, branch), answer, text)

    def test_this_projects_own_checks_run_on_a_push(self):
        with open(__file__.rsplit('/', 2)[0] + '/.github/workflows/tests.yml') as stream:
            self.assertEqual(deploy_checks.triggers(stream.read(), 'main'), 'yes')


class Hub(deploy_checks.GitHub):
    """GitHub with these answers by the start of the path."""
    def __init__(self, **answers):
        super().__init__('o/r')
        self.answers, self.asked = answers, []

    def get(self, path, **params):
        self.asked.append(path)
        for name, start in (('annotations', '/check-runs/'), ('files', '/contents/.github/workflows/'), ('folder', '/contents/.github/workflows'), ('workflows', '/actions/workflows'), ('runs', '/actions/runs')):
            if path.startswith(start):
                found = self.answers.get(name)
                if found is None and name == 'folder':
                    raise github_api.GithubError('GitHub says that does not exist', 'notfound', 404)
                return {'content': base64.b64encode(found.encode()).decode()} if name == 'files' else found or {}
        if path.endswith('/check-runs'): return {'check_runs': self.answers.get('checks') or []}
        if path.endswith('/status'): return {'statuses': self.answers.get('statuses') or []}
        return {'commit': {'message': self.answers.get('message', 'work')}}


def check(name, conclusion=None, status='completed', ident=1):
    return {'id': ident, 'name': name, 'status': status if conclusion is None else 'completed', 'conclusion': conclusion, 'html_url': f'https://github.com/o/r/runs/{ident}'}


WORKFLOW = dict(folder=[{'name': 'tests.yml', 'path': '.github/workflows/tests.yml'}], files='on: push')


class Judging(unittest.TestCase):
    def judge(self, age=60, newer=False, waited=None, **answers):
        return deploy_checks.judge(Hub(**answers), 'main', A, age, newer, waited)

    def test_passed_running_and_failed(self):
        self.assertEqual(self.judge(checks=[check('a', 'success'), check('b', 'skipped'), check('c', 'neutral')]), ('pass', 'All 3 checks passed', None))
        self.assertEqual(self.judge(age=5, checks=[check('a', 'success')])[0], 'wait')                        # a second workflow may be about to show
        self.assertEqual(self.judge(checks=[check('a', 'success'), check('b', status='queued')]), ('wait', 'Waiting for the checks at GitHub (b)', 'https://github.com/o/r/runs/1'))
        self.assertEqual(self.judge(checks=[check('a', 'success')], runs={'workflow_runs': [{'name': 'slow', 'status': 'queued'}]})[:2], ('wait', 'Waiting for the checks at GitHub (slow)'))
        self.assertEqual(self.judge(checks=[check('a', 'failure'), check('b', status='in_progress')]), ('fail', 'The checks failed (a)', 'https://github.com/o/r/runs/1'))
        for bad in ('timed_out', 'action_required'):
            self.assertEqual(self.judge(checks=[check('a', bad)])[0], 'fail')

    def test_older_commit_statuses_count_too(self):
        self.assertEqual(self.judge(statuses=[{'context': 'ci', 'state': 'pending'}])[0], 'wait')
        self.assertEqual(self.judge(statuses=[{'context': 'ci', 'state': 'success'}])[0], 'pass')
        self.assertEqual(self.judge(statuses=[{'context': 'ci', 'state': 'error'}])[:2], ('fail', 'The checks failed (ci)'))

    def test_used_up_minutes_are_not_a_failed_check(self):
        note = [{'message': 'The job was not started because recent account payments have failed or your spending limit needs to be increased. Please check the settings'}]
        verdict, text, _ = self.judge(checks=[check('a', 'failure'), check('b', 'failure', ident=2)], annotations=note)
        self.assertEqual(verdict, 'stuck')
        self.assertIn('GitHub did not run the checks: The job was not started because', text)
        self.assertEqual(self.judge(checks=[check('a', 'failure')], annotations=[{'message': 'Process completed with exit code 1.'}])[0], 'fail')

    def test_a_repository_without_checks_is_not_held_up(self):
        self.assertEqual(self.judge(age=5)[0], 'wait')
        self.assertEqual(self.judge(age=25)[:2], ('none', 'This repository has no checks for pushes'))
        self.assertEqual(self.judge(age=25, folder=WORKFLOW['folder'], files='on: pull_request')[0], 'none')
        self.assertEqual(self.judge(age=25, workflows={'workflows': [{'path': '.github/workflows/tests.yml', 'state': 'disabled_manually'}]}, **WORKFLOW)[0], 'none')
        self.assertEqual(self.judge(age=25, message='docs [skip ci]', **WORKFLOW)[0], 'none')

    def test_checks_that_never_start_or_never_end(self):
        self.assertEqual(self.judge(age=300, **WORKFLOW)[0], 'wait')
        verdict, text, url = self.judge(age=601, **WORKFLOW)
        self.assertEqual((verdict, url), ('stuck', 'https://github.com/o/r/actions'))
        self.assertIn('did not start the checks within ten minutes', text)
        only_some = dict(WORKFLOW, files='on:\n  push:\n    paths: [src]\n')
        self.assertEqual([self.judge(age=a, **only_some)[0] for a in (60, 130)], ['wait', 'none'])
        self.assertEqual(self.judge(age=3700, checks=[check('a', status='queued')])[:2], ('stuck', 'The checks did not finish within an hour (a)'))
        self.assertEqual(self.judge(age=90000, waited=60, checks=[check('a', status='queued')])[0], 'wait')   # run again a day later

    def test_a_broken_workflow_file_and_a_cancelled_run(self):
        run_ = lambda c: {'workflow_runs': [{'name': 'tests', 'status': 'completed', 'conclusion': c, 'html_url': 'https://github.com/o/r/actions/runs/1'}]}
        self.assertEqual(self.judge(runs=run_('startup_failure'))[0], 'fail')
        self.assertEqual(self.judge(runs=run_('failure'))[0], 'stuck')
        self.assertEqual(self.judge(checks=[check('a', 'cancelled')])[0], 'fail')
        self.assertEqual(self.judge(checks=[check('a', 'cancelled')], newer=True)[0], 'old')

    def test_only_links_to_github_are_shown(self):
        self.assertIsNone(self.judge(checks=[dict(check('a', 'failure'), html_url='https://evil.example/x')])[2])


WAY = r'''
import asyncio
import ats_notify, ats_routing, deploy_checks, github_api, hooks_runtime, outbox
hooks_runtime.checks = deploy_checks
A, B, C, D, E = (x * 40 for x in 'abcde')
sent, alerts, now = [], [], [0.0]
ats_notify.send = lambda config, title, text, level: alerts.append([title, text])
push_api.repository_url = lambda store, row: 'https://github.com/' + row['repository'] + '.git'
verdicts = {}
class Hub:
    def __init__(self, repository, token=None): self.repository = repository
deploy_checks.GitHub = Hub
asked = []
def judge(hub, branch, commit, age, newer=False, waited=None):
    asked.append(commit)
    answer = verdicts[commit]
    if isinstance(answer, list): answer = answer.pop(0) if len(answer) > 1 else answer[0]
    if isinstance(answer, Exception): raise answer
    return answer
deploy_checks.judge = judge
def remote(server, payload, **_):
    if payload['method'] == 'POST':
        sent.append([payload['commit'], payload.get('exact')])
        return {'status': 202, 'body': {'ok': True, 'data': {'job_id': 'f' * 16}}}
    return {'status': 200, 'body': {'ok': True, 'data': {'status': 'done', 'result': {'ok': True, 'data': {'message': 'Service restarted with new code'}}}}}
ats_routing.remote = remote
ats_routing.follow_remote_job.__globals__['FOLLOW_INTERVAL'] = 0
async def sleep(seconds): now[0] += seconds; await asyncio.sleep(0)
def work(delivery):
    asyncio.run(ats_routing.process(hooks_runtime, store, delivery, sleep=sleep, clock=lambda: now[0]))
def state(delivery):
    with store.db() as db:
        row = db.execute("SELECT state FROM seen WHERE scope='webhook' AND nonce=?", (delivery,)).fetchone()
        events = [tuple(r) for r in db.execute('SELECT result,message FROM webhook_events WHERE delivery=? ORDER BY id', (delivery,))]
    return [row[0], events]
WAIT, PASS = ('wait', 'Waiting for the checks at GitHub (tests)', None), ('pass', 'The check passed', None)
FAIL, STUCK = ('fail', 'The checks failed (tests)', 'https://github.com/owner/shop/runs/1'), ('stuck', 'GitHub did not run the checks: no minutes', None)
H2 = dict(H, Origin='https://localhost', **{'Sec-Fetch-Site': 'same-origin'})
W = dict(base_url='https://localhost')
c.post('/login', data={'password': 'pw', 'csrf_token': __import__('re').search(r'name="csrf_token" value="([^"]+)"', c.get('/login', **W).get_data(as_text=True))[1]}, **W)
'''


class OnItsWay(unittest.TestCase):
    def test_a_push_waits_and_then_goes_with_exactly_its_commit(self):
        out = run(WAY + r'''
verdicts[A] = [WAIT, WAIT, PASS]
push(event(after=A)); work('d-1')
out.update(sent=sent, state=state('d-1'), alerts=alerts, looks=len(asked))
''')
        self.assertEqual((out['sent'], out['looks'], out['alerts']), ([[A, True]], 3, []))
        self.assertEqual(out['state'][0], 'updated')
        self.assertEqual(len(out['state'][1]), 1)                            # one entry, from waiting to live

    def test_a_failed_check_holds_it_says_so_once_and_a_later_pass_sends_it(self):
        out = run(WAY + r'''
verdicts[A] = FAIL
push(event(after=A)); work('d-1')
out['held'] = [state('d-1'), list(sent), list(alerts)]
page = c.get('/api/pushes', **W).get_json()['data']['connected'][0]
out['page'] = {k: page['waiting'][k] for k in ('held', 'text', 'url', 'commit')}
out['log'] = [x['outcome'] for x in log()]
deploy_checks.look_again(store); out['too_soon'] = state('d-1')[0]
deploy_checks.look_again(store, time.time() + 400); out['again'] = state('d-1')[0]
work('d-1'); out['still'] = [state('d-1')[0], len(alerts)]
import ats_catchup
out['not_missed'] = ats_catchup._arrived(store, 'owner/shop', A)
verdicts[A] = PASS
deploy_checks.look_again(store, time.time() + 800); work('d-1')
out['live'] = [state('d-1'), sent, len(alerts)]
''')
        self.assertEqual(out['held'][0], ['held', [['held', 'The checks failed (tests)']]])
        self.assertEqual(out['held'][1], [])
        self.assertEqual(out['held'][2][0][0], 'shop: a push is not live')
        self.assertIn('web-1 keeps running the version before aaaaaaa', out['held'][2][0][1])
        self.assertEqual(out['page'], {'held': True, 'text': 'The checks failed (tests)', 'url': 'https://github.com/owner/shop/runs/1', 'commit': A})
        self.assertEqual(out['log'], ['failed'])
        self.assertEqual((out['too_soon'], out['again'], out['still']), ('held', 'pending', ['held', 1]))
        self.assertTrue(out['not_missed'])
        self.assertEqual((out['live'][0][0], out['live'][1], out['live'][2]), ('updated', [[A, True]], 1))
        self.assertEqual(len(out['live'][0][1]), 1)

    def test_deploy_anyway_sends_a_held_push(self):
        out = run(WAY + r'''
verdicts[A] = STUCK
push(event(after=A)); work('d-1')
out['stranger'] = host.app.test_client().post('/api/pushes/release', json={'repository': 'owner/shop'}, headers=H2, **W).status_code
out['no_header'] = c.post('/api/pushes/release', json={'repository': 'owner/shop'}, **W).status_code
out['ok'] = c.post('/api/pushes/release', json={'repository': 'Owner/Shop'}, headers=H2, **W).status_code
work('d-1')
out.update(state=state('d-1'), sent=sent, looks=len(asked))
out['twice'] = c.post('/api/pushes/release', json={'repository': 'owner/shop'}, headers=H2, **W).status_code
''')
        self.assertIn(out['stranger'], (302, 401))
        self.assertEqual((out['no_header'], out['ok'], out['twice']), (403, 200, 404))
        self.assertEqual((out['state'][0], out['sent'], out['looks']), ('updated', [[A, True]], 1))
        self.assertIn('Deployed anyway by', out['state'][1][0][1])

    def test_what_github_cannot_run_goes_on_when_the_owner_chose_so(self):
        out = run(WAY + r'''
out['set'] = [c.put('/api/pushes/checks', json=j, headers=H2, **W).status_code for j in ({'mode': 'go', 'repository': 'owner/shop'}, {'mode': 'never'}, {'mode': 'off', 'x': 1})]
verdicts.update({A: STUCK, B: FAIL})
push(event(after=A)); work('d-1'); push(event(after=B), 'd-2'); work('d-2')
out['go'] = [state('d-1'), state('d-2')[0], list(sent)]
c.put('/api/pushes/checks', json={'mode': 'off', 'repository': 'owner/shop'}, headers=H2, **W)
before = len(asked); push(event(after=C), 'd-3'); work('d-3')
out['off'] = [state('d-3')[0], sent[-1], len(asked) - before]
c.put('/api/pushes/checks', json={'mode': None, 'repository': 'owner/shop'}, headers=H2, **W)
out['page'] = [c.get('/api/pushes', **W).get_json()['data'][k] for k in ('checks', 'github')] + [c.get('/api/pushes', **W).get_json()['data']['connected'][0]['checks']]
''')
        self.assertEqual(out['set'], [200, 400, 400])
        self.assertEqual((out['go'][0][0], out['go'][1], out['go'][2]), ('updated', 'held', [[A, True]]))
        self.assertIn('as you chose', out['go'][0][1][0][1])
        self.assertEqual(out['off'], ['updated', [C, None], 0])
        self.assertEqual(out['page'], ['wait', False, None])

    def test_a_newer_push_that_goes_live_ends_the_held_one_before_it(self):
        out = run(WAY + r'''
verdicts.update({A: FAIL, B: PASS})
push(event(after=A)); work('d-1')
time.sleep(.02); push(event(after=B), 'd-2'); work('d-2')
out.update(old=state('d-1'), new=state('d-2')[0], sent=sent, waiting=c.get('/api/pushes/waiting', **W).get_json()['data']['waiting'])
''')
        self.assertEqual(out['old'], ['skipped', [['skipped', 'A newer push went live']]])
        self.assertEqual((out['new'], out['sent'], out['waiting']), ('updated', [[B, True]], []))

    def test_github_that_cannot_be_asked(self):
        out = run(WAY + r'''
E1, E2 = github_api.GithubError('Cannot reach GitHub (timeout)', 'unreachable', 502), github_api.GithubError('not yours', 'notfound', 404)
verdicts.update({A: [E1, E1, PASS], B: E2})
push(event(after=A)); work('d-1'); push(event(after=B), 'd-2'); work('d-2')
out.update(a=state('d-1')[0], b=state('d-2'), sent=list(sent))
push_api.repository_url = lambda store, row: 'https://git.example.org/' + row['repository'] + '.git'
deploy_checks._github.clear(); before = len(asked)
push(event(after=C), 'd-3'); work('d-3'); out['elsewhere'] = [state('d-3')[0], len(asked) - before, sent[-1]]
''')
        self.assertEqual((out['a'], out['b'][0], out['sent']), ('updated', 'updated', [[A, True], [B, None]]))
        self.assertIn('Did not wait for checks: GitHub is not connected', out['b'][1][0][1])
        self.assertEqual(out['elsewhere'], ['updated', 0, [C, None]])        # Forgejo and Gitea as before

    def test_a_restart_while_it_waits_loses_nothing(self):
        out = run(WAY + r'''
verdicts[A] = [WAIT, PASS]
push(event(after=A))
async def killed(seconds): raise KeyboardInterrupt
try: asyncio.run(ats_routing.process(hooks_runtime, store, 'd-1', sleep=killed))
except KeyboardInterrupt: pass
ats_routing._ACTIVE.clear(); out['between'] = state('d-1')
async def again():
    await ats_routing.recover(hooks_runtime)
    for _ in range(400):
        await asyncio.sleep(.01)
        if state('d-1')[0] == 'updated': break
asyncio.run(again()); out['after'] = state('d-1'); out['sent'] = sent
''')
        self.assertEqual(out['between'], ['pending', [['waiting', 'Waiting for the checks at GitHub (tests)']]])
        self.assertEqual((out['after'][0], len(out['after'][1]), out['sent']), ('updated', 1, [[A, True]]))


if __name__ == '__main__':
    unittest.main()
