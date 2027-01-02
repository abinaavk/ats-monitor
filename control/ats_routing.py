"""Webhook routing in the Monitor (global-only mode): explicit repository → server/service mappings only.

This began as ATS's ats_routing.py. Deliveries now arrive at the Monitor itself (push_api.py), and every destination is a paired
server. GitHub, Forgejo, Gitea and Gogs signatures are accepted (all HMAC-SHA256 over the raw body with the mapping's secret).
`take` checks and records a delivery synchronously; the Monitor's control service runs `worker`, which hands each accepted
delivery to its server.
"""
import asyncio
import hashlib
import hmac
import json
import re
import time
import urllib.parse
import ats_catchup
from ats_cluster import Store, TransportError, clone_repository, remote


RETAIN_SECONDS = 30 * 86400          # delivery records are kept this long for duplicate protection (GitHub redelivers within days)


class Ignored(Exception):
    """A correctly signed delivery that needs no action: another branch, a tag, a branch deletion, an event ATS does not use.

    It is answered with 200, not an error: GitHub shows every non-2xx reply as a failed delivery, so replying 400 to a perfectly
    normal push to a feature branch made a healthy webhook look broken.
    """
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def decode_payload(headers, body):
    """The JSON payload of a delivery, whichever of GitHub's two content types was chosen.

    GitHub's default is application/x-www-form-urlencoded (`payload=<urlencoded json>`); the signature is always over the raw body.
    """
    if headers.get('content-type', '').split(';')[0].strip().lower() == 'application/x-www-form-urlencoded':
        values = urllib.parse.parse_qs(body.decode('utf-8'), keep_blank_values=True, max_num_fields=10).get('payload') or []
        if len(values) != 1:
            raise ValueError('No payload field')
        return json.loads(values[0])
    return json.loads(body)


def _sender_repository(body, headers):
    """The repository a (possibly unauthenticated) delivery claims to come from, made safe for one log line."""
    try:
        name = decode_payload(headers, body)['repository']['full_name']
    except Exception:
        return 'an unreadable payload'
    return name if isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}', name) else 'an invalid repository name'


def clean_path(target):
    """The request path without a query string, fragment or trailing slash ('/webhook/' is how many people type it into GitHub)."""
    return urllib.parse.urlsplit(target).path.rstrip('/') or '/'


PROVIDERS = (('x-github-event', 'x-hub-signature-256', 'x-github-delivery', True),
             ('x-forgejo-event', 'x-forgejo-signature', 'x-forgejo-delivery', False),
             ('x-gitea-event', 'x-gitea-signature', 'x-gitea-delivery', False),
             ('x-gogs-event', 'x-gogs-signature', 'x-gogs-delivery', False))


def provider(headers):
    """(event header, signature header, delivery header, signature has a "sha256=" prefix) of the Git host that sent it."""
    for found in PROVIDERS:
        if headers.get(found[0]):
            return found
    return PROVIDERS[0]


def route(store, target, headers, body):
    node = store.node()
    if not node or node['role'] not in ('local', 'monitor'):
        raise ValueError('Only the Monitor accepts webhooks')
    payload = decode_payload(headers, body)
    if not isinstance(payload, dict) or not isinstance(payload.get('repository'), dict):
        raise ValueError('Repository required')
    repository = payload['repository'].get('full_name')
    if not isinstance(repository, str):
        raise ValueError('Full repository identity required')
    with store.db() as db:
        # A legacy "owner/repo.git" row (renamed at start-up when possible) still matches.
        row = db.execute('SELECT * FROM routes WHERE repository IN (?,?) COLLATE NOCASE ORDER BY length(repository)',
                         (repository, repository + '.git')).fetchone()
    if not row:
        raise ValueError('No explicit mapping')
    row = dict(row)
    if clean_path(target) not in ('/webhook', '/webhook/'+row['service'], '/hooks', '/hooks/'+row['service']):
        raise ValueError('Destination does not match explicit mapping')
    event_header, signature_header, delivery_header, prefixed = provider(headers)
    sig = headers.get(signature_header, '')
    digest = hmac.new(row['secret'].encode(), body, hashlib.sha256).hexdigest()
    expected = 'sha256=' + digest if prefixed else digest
    if not re.fullmatch(('sha256=' if prefixed else '') + '[0-9a-f]{64}', sig) or not hmac.compare_digest(sig, expected):
        raise PermissionError('Invalid webhook signature')
    event = headers.get(event_header)
    if event == 'ping':
        return row, payload, None
    if event != 'push':
        if not event:
            raise ValueError('Event type required')
        raise Ignored('event type not used')
    if payload.get('deleted') is True:
        raise Ignored('branch deleted')
    if payload.get('ref') != 'refs/heads/'+row['branch']:
        raise Ignored('not the tracked branch')
    if not isinstance(payload.get('after'), str) or not re.fullmatch('[0-9a-f]{40,64}', payload.get('after', '')):
        raise ValueError('Invalid commit identity')
    delivery = headers.get(delivery_header, '')
    if not re.fullmatch('[A-Za-z0-9_.-]{1,100}', delivery):
        raise ValueError('Delivery identity required')
    server = store.server(row['server_id'])
    if not server['connected']:
        raise ConnectionError('Destination disconnected')
    # Atomic delivery AND content deduplication: changing a delivery header cannot replay a push.
    fingerprint = hashlib.sha256(body).hexdigest()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        caught_up = ats_catchup.nonce(repository, row['branch'], payload['after'])          # found missing a moment before it arrived
        if db.execute('SELECT 1 FROM seen WHERE scope=? AND nonce IN (?,?,?)', ('webhook', delivery, fingerprint, caught_up)).fetchone():
            return row, payload, False
        db.execute("DELETE FROM seen WHERE scope='webhook' AND created<?", (time.time()-RETAIN_SECONDS,))
        # Only what processing needs: the whole push payload can be 100 KB, and this table lives in the registry that is backed up and
        # copied off-host. The mapping's secret is not copied either.
        slim = {'ref': payload.get('ref'), 'after': payload.get('after'), 'repository': {'full_name': repository}}
        data = json.dumps(dict(route={k: v for k, v in row.items() if k != 'secret'}, payload=slim, delivery=delivery, fingerprint=fingerprint))
        for nonce in (delivery, fingerprint):
            db.execute('INSERT INTO seen VALUES(?,?,?,\'pending\',?)', ('webhook', nonce, time.time(), data))
    return row, payload, delivery


def failure_reason(a, exc):
    """Why a delivery failed, in words an operator can act on, without credentials.

    ATS validators and the signed transport write their own messages; anything else
    (git, filesystem, database) is shown as its type plus a redacted, bounded message.
    The retry advice stays: a failed delivery may have partly run.
    """
    text = a.redact_repo_url(str(exc))[:240] if str(exc) else ''
    own = isinstance(exc, (TransportError, ValueError))
    reason = text if own and text else (type(exc).__name__ + (': ' + text if text else ''))
    return reason + ' (inspect the destination before a manual retry)'


async def receive(a, target, headers, body):
    store = Store()
    try:
        mapping, payload, delivery = route(store, target, headers, body)
    except PermissionError:
        a.logger.warning("Webhook delivery rejected (401) for %s: its signature does not match the mapping's secret "
                         "(the GitHub webhook secret and the central mapping secret differ)", _sender_repository(body, headers))
        return 401, 'Unauthorized'
    except Ignored as ignored:
        a.logger.info('Webhook delivery ignored: %s', ignored.reason)
        return 200, 'Ignored: ' + ignored.reason
    except (ValueError, TypeError) as exc:
        # The reply stays generic (the sender is not authenticated yet), but the operator must be able to see WHY GitHub got a
        # 400: an unmapped repository, a payload URL whose path does not match the mapping, a malformed payload.
        a.logger.warning('Webhook delivery rejected (400) for %s at %s: %s', _sender_repository(body, headers),
                         clean_path(target)[:80], str(exc)[:160] or type(exc).__name__)
        return 400, 'Invalid or unmapped delivery'
    except ConnectionError:
        a.logger.warning('Webhook delivery for %s refused (503): the mapped server is disconnected', _sender_repository(body, headers))
        return 503, 'Mapped server disconnected'
    if delivery is None:
        return 200, 'OK'
    if delivery is False:
        return 200, 'Duplicate delivery; inspect recorded status before retrying'
    # The delivery is durable before acknowledgement. The daemon worker owns execution.
    task = asyncio.create_task(process(a, store, delivery))
    a._WEBHOOK_TASKS.add(task)
    task.add_done_callback(a._WEBHOOK_TASKS.discard)
    return 202, 'Accepted'


class Skipped(Exception):
    """A delivery that was valid but deliberately not acted on (the operator turned auto update off)."""


FOLLOW_INTERVAL = 4                  # seconds between checks of a Global's update job
FOLLOW_LIMIT = 45 * 60               # an update (install + build) that runs longer is left to the Global's own history


def _remote_error(result):
    body = result.get('body') if isinstance(result.get('body'), dict) else {}
    text = body.get('error') if isinstance(body.get('error'), str) else ''
    return text[:240]


async def follow_remote_job(server, job_id, call=None, sleep=None, clock=time.monotonic):
    """Wait for a Global's update job and return (result, message) for the Local's delivery record.

    The Local only knew "dispatched" before, so a deploy that failed on the Global looked like a success here."""
    call = call or (lambda payload: asyncio.to_thread(remote, server, payload))
    sleep = sleep or asyncio.sleep
    deadline, failures = clock() + FOLLOW_LIMIT, 0
    while clock() < deadline:
        await sleep(FOLLOW_INTERVAL)
        try:
            # The largest offset the job route accepts: status only, no log lines.
            reply = await call({'kind': 'http', 'method': 'GET', 'path': '/api/manage/jobs/' + job_id + '?since=999999999'})
        except (TransportError, ValueError, OSError):
            reply = None
        if isinstance(reply, dict) and reply.get('status') == 404:
            return 'dispatched', 'Forwarded to ' + server['name'] + '; its job record is gone (check its webhook history)'
        body = reply.get('body') if isinstance(reply, dict) and isinstance(reply.get('body'), dict) else {}
        data = body.get('data') if isinstance(body.get('data'), dict) else {}
        status, outcome = data.get('status'), data.get('result') or {}
        if not isinstance(reply, dict) or reply.get('status') != 200 or status not in ('running', 'done', 'failed'):
            # Unreachable, or an answer that is not a job status: never wait on it for the whole limit.
            failures += 1
            if failures >= 5:
                return 'dispatched', 'Forwarded to ' + server['name'] + '; its result could not be read (check its webhook history)'
            continue
        failures = 0
        if status == 'running':
            continue
        if status == 'done':
            info = outcome.get('data') or {}
            if info.get('skipped'):
                return 'skipped', 'On ' + server['name'] + ': ' + str(info.get('message') or 'auto update is off')[:200]
            return 'updated', 'On ' + server['name'] + ': ' + str(info.get('message') or 'updated')[:200]
        if status == 'failed':
            return ('busy' if outcome.get('code') == 'busy' else 'failed'), 'On ' + server['name'] + ': ' + str(outcome.get('error') or 'the update failed')[:220]
    return 'dispatched', 'Forwarded to ' + server['name'] + '; still running after 45 minutes (check its webhook history)'


_TASKS = set()
RETRY_LIMIT = 3600                   # how long a push waits for a busy service or a server that cannot be reached
BUSY_INTERVAL, OFFLINE_INTERVAL = 10, 30
_ACTIVE = set()
OFFLINE = {'unavailable', 'refused', 'dns', 'network', 'timeout'}        # the destination runs a delivery once, however often it arrives


def retry_after(exc):
    """Seconds until a delivery that failed with `exc` is worth another try, or None when trying again cannot help."""
    if type(exc).__name__ == 'ServiceBusyError':
        return BUSY_INTERVAL
    if isinstance(exc, TransportError) and getattr(exc, 'code', '') in OFFLINE:
        return OFFLINE_INTERVAL
    return None


def _route(store, mapping):
    """The mapping a delivery came in with, on the server the service runs on by now: a push that waited while its site was moved (or
    its live copy took over) went to the old server, which refused it, and the new one never heard of it."""
    with store.db() as db:
        row = db.execute('SELECT server_id FROM routes WHERE repository=? COLLATE NOCASE AND service=? AND branch=?', (mapping['repository'], mapping['service'], mapping['branch'])).fetchone()
    return dict(mapping, server_id=row['server_id']) if row else mapping


def _changing(store, mapping):
    """Whether the service is changing servers right now (moves.py, copies.py)."""
    with store.db() as db:
        tables = {r['name'] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, states in (('service_moves', ('moving', 'forcing')), ('service_copies', ('switching', 'taking'))):
            for row in db.execute('SELECT data FROM ' + table).fetchall() if table in tables else ():
                one = json.loads(row['data'])
                if one.get('state') in states and mapping['service'] in (one.get('names') or []) and \
                        mapping['server_id'] in (one.get('from'), one.get('to'), one.get('primary'), one.get('secondary')):
                    return True
    return False


async def _elsewhere(store, mapping, sleep):
    """After a delivery that did not go live: wait for the end of a move, and say whether the push is worth another try because of it."""
    moved = False
    while await asyncio.to_thread(_changing, store, mapping):
        moved = True
        await sleep(BUSY_INTERVAL)
    return moved or (await asyncio.to_thread(_route, store, mapping))['server_id'] != mapping['server_id']


async def process(a, store, delivery, sleep=None, clock=time.monotonic):
    """Run one accepted delivery. A push that arrives while its service is being updated, or while its server is offline for a
    moment, waits and is run then: dropping it left the site on the previous code until somebody pushed again."""
    if delivery in _ACTIVE:
        return                       # `recover` and the polling worker may both find a waiting delivery; one of them runs it
    _ACTIVE.add(delivery)
    try:
        await _process(a, store, delivery, sleep or asyncio.sleep, clock)
    finally:
        _ACTIVE.discard(delivery)


async def _process(a, store, delivery, sleep, clock, again=0, event=None):
    give_up = clock() + RETRY_LIMIT
    while True:
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM seen WHERE scope=\'webhook\' AND nonce=? AND state=\'pending\'', (delivery,)).fetchone()
            if not row:
                return
            db.execute('UPDATE seen SET state=\'running\' WHERE scope=\'webhook\' AND nonce=?', (delivery,))
        data = json.loads(row['result']); mapping = _route(store, data['route'])
        ref, commit = (data.get('payload') or {}).get('ref'), (data.get('payload') or {}).get('after')
        job_id = server = None
        exact, note, checks = False, None, getattr(a, 'checks', None)
        try:
            server = store.server(mapping['server_id'])
            if checks and not server['local']:
                # A push goes live when its checks at GitHub passed (deploy_checks.py). "go": someone pressed Deploy anyway.
                before = data.get('checks') or {}
                if event is None and before:
                    event = a.event_of(delivery)
                answer = {'do': 'send', 'exact': True, 'text': f"Deployed anyway by {data['go']}"} if data.get('go') else await asyncio.to_thread(
                    checks.ask, store, mapping, commit, row['created'], checks.newer(store, mapping['repository'], delivery, row['created']), before.get('since'))
                if answer['do'] in ('wait', 'hold'):
                    hold = answer['do'] == 'hold'
                    told = before.get('told') or hold
                    data['checks'] = dict(before, text=answer['text'], url=answer.get('url'), at=time.time(), told=told)
                    state = 'held' if hold else 'waiting'
                    if event is None:
                        event = a.record_webhook_event(mapping['service'], 'push', ref, commit, state, answer['text'], delivery=delivery, signature='verified', server_id=mapping['server_id'])
                    else:
                        a.update_webhook_event(event, state, answer['text'])
                    with store.db() as db:                     # not over somebody's "Deploy anyway" of this very moment
                        db.execute("UPDATE seen SET state=?,result=? WHERE scope='webhook' AND nonce=? AND state='running'", ('held' if hold else 'pending', json.dumps(data), delivery))
                    a.finished(delivery, state, answer['text'])
                    if hold:
                        if not before.get('told'):
                            await asyncio.to_thread(checks.alert, store, mapping, commit, answer['text'], server['name'])
                        return
                    for _ in range(max(1, int(answer['pause'] // 5))):        # in steps, so that "Deploy anyway" is seen soon
                        await sleep(5)
                        with store.db() as db:
                            now = db.execute("SELECT state,result FROM seen WHERE scope='webhook' AND nonce=?", (delivery,)).fetchone()
                        if not now or now['state'] != 'pending' or json.loads(now['result']).get('go'):
                            break
                    give_up = clock() + RETRY_LIMIT             # an hour for a server that is away counts from when the push could go on
                    continue
                if answer['do'] == 'drop':
                    raise Skipped(answer['text'])
                exact, note = answer['exact'], answer['text']
            if server['local']:
                service = a.get_service_by_name(mapping['service'])
                try:
                    actual = clone_repository((service or {}).get('repo_url') or '')
                except ValueError:
                    actual = None
                if not service or service['branch'] != mapping['branch'] or (actual or '').lower() != mapping['repository'].lower():
                    raise ValueError('Local service/branch no longer matches mapping')
                if not service.get('auto_update', 1):
                    raise Skipped('auto update is turned off for this service')
                await asyncio.to_thread(a.service_git_update, mapping['service'], service, a._logger_log)
                result = {'updated': True}
            elif server['connected'] and not server['secret']:
                # Moved here from the old Local and not joined yet: its pushes wait for it, like those of a server that is offline.
                raise TransportError(server['name'] + ' has not joined this Monitor yet', 'unavailable')
            else:
                result = await asyncio.to_thread(remote, server, {'kind': 'http', 'method': 'POST',
                    'path': '/api/manage/services/'+mapping['service']+'/action',
                    'body': {'action': 'update'}, 'delivery': f'{delivery}-{again}' if again else delivery,        # a server runs each one once
                    'actor': {'kind': 'webhook', 'name': 'Push to ' + mapping['repository'], 'via': 'webhook'},
                    'repository': mapping['repository'], 'branch': mapping['branch'],
                    'ref': ref, 'commit': commit, **({'exact': True} if exact else {})})
                if result.get('status', 500) >= 400:
                    reason = _remote_error(result)
                    raise ValueError(server['name'] + ' refused the update' + (': ' + reason if reason else f" (HTTP {result.get('status')})"))
                body = result.get('body') if isinstance(result.get('body'), dict) else {}
                job_id = (body.get('data') or {}).get('job_id') if isinstance(body.get('data'), dict) else None
                result = {'dispatched': True, 'job_id': job_id}
            status = 'updated' if server['local'] else 'dispatched'
        except Skipped as skipped:
            status, result = 'skipped', {'skipped': str(skipped)}
        except Exception as exc:
            wait = retry_after(exc)
            if wait and clock() < give_up:
                if event is None:
                    where = 'its server is reachable again' if wait == OFFLINE_INTERVAL else 'the update already running has finished'
                    event = a.record_webhook_event(mapping['service'], 'push', ref, commit, 'accepted', 'Waiting until ' + where,
                                                   delivery=delivery, signature='verified', server_id=mapping['server_id'])
                with store.db() as db:                     # pending again: a restart while waiting picks it up too
                    db.execute("UPDATE seen SET state='pending' WHERE scope='webhook' AND nonce=? AND state='running'", (delivery,))
                await sleep(wait)
                continue
            status = 'busy' if type(exc).__name__ == 'ServiceBusyError' else 'failed'
            # Do not blindly retry an operation whose result may be ambiguous.
            result = {'error': failure_reason(a, exc)}
            a.logger.warning('Webhook delivery %s for %s failed: %s', delivery, mapping.get('service'), result['error'])
        break
    nonces = [delivery] + ([data['fingerprint']] if data.get('fingerprint') else [])        # the delivery row and its content-fingerprint twin
    with store.db() as db:
        db.execute('UPDATE seen SET state=?,result=? WHERE scope=\'webhook\' AND nonce IN (%s)' % ','.join('?' * len(nonces)), (status, json.dumps(result), *nonces))
    if checks and status not in ('skipped',):
        for gone in await asyncio.to_thread(checks.over, store, mapping['repository'], delivery, row['created']):
            a.update_webhook_event(a.event_of(gone), 'skipped', 'A newer push went live')
            a.finished(gone, 'skipped', 'A newer push went live')
    message = ('Forwarded to ' + server['name'] + '; waiting for its update to finish') if status == 'dispatched' and job_id else json.dumps(result)[:500]
    if event is None:
        event = a.record_webhook_event(mapping['service'], 'push', ref, commit, status, message, delivery=delivery, signature='verified', server_id=mapping['server_id'])
    else:
        a.update_webhook_event(event, status, message)

    async def send_on():
        if again >= 3 or not await _elsewhere(store, mapping, sleep):
            return False
        a.update_webhook_event(event, 'waiting', f"{mapping['service']} changed servers meanwhile. Sending the push on")
        with store.db() as db:
            db.execute("UPDATE seen SET state='pending',result=? WHERE scope='webhook' AND nonce=?", (json.dumps(data), delivery))
        return True
    if status == 'failed' and server and not server['local'] and await send_on():
        return await _process(a, store, delivery, sleep, clock, again + 1, event)
    a.finished(delivery, status, message)
    if status == 'dispatched' and job_id and isinstance(job_id, str) and re.fullmatch('[0-9a-f]{16}', job_id):
        final, text = await follow_remote_job(server, job_id)
        if final in ('failed', 'busy') and await send_on():
            return await _process(a, store, delivery, sleep, clock, again + 1, event)
        text = f'{text} · {note}' if note else text
        a.update_webhook_event(event, final, text)
        a.finished(delivery, final, text)
        with store.db() as db:
            db.execute('UPDATE seen SET state=? WHERE scope=\'webhook\' AND nonce IN (%s)' % ','.join('?' * len(nonces)), (final, *nonces))


async def recover(a):
    """Run deliveries that were accepted but not started before a restart. Each runs as its own task: a delivery that
    waits for a Global's update must never hold up the daemon (and its webhook listener) while it starts."""
    store = Store()
    # A delivery that was being handed over when the Monitor stopped is handed over again: every destination is a paired server,
    # and it runs a delivery once however often it arrives (remote_host.deliver).
    with store.db() as db:
        db.execute('UPDATE seen SET state=\'pending\' WHERE scope=\'webhook\' AND state=\'running\'')
        rows = db.execute('SELECT nonce,result FROM seen WHERE scope=\'webhook\' AND state=\'pending\'').fetchall()

    async def one(nonce):
        try:
            await process(a, store, nonce)
        except Exception as exc:
            # One unreadable or failing delivery must not affect the others. It is marked failed so an operator can see and retry it.
            a.logger.warning('Webhook delivery %s could not be recovered: %s', str(nonce)[:40], type(exc).__name__)
            with store.db() as db:
                db.execute("UPDATE seen SET state='failed', result=? WHERE scope='webhook' AND nonce=?",
                           (json.dumps({'error': 'could not be recovered after a restart: ' + type(exc).__name__}), nonce))

    tasks = getattr(a, '_WEBHOOK_TASKS', None)
    if tasks is None:
        tasks = _TASKS                              # asyncio itself keeps only a weak reference to a running task
    for row in rows:
        try:
            data = json.loads(row['result'])
            if row['nonce'] != data['delivery']:
                continue                       # the content-fingerprint twin of a delivery, not a delivery of its own
        except (ValueError, TypeError, KeyError) as exc:
            a.logger.warning('Webhook delivery %s could not be recovered: %s', str(row['nonce'])[:40], type(exc).__name__)
            with store.db() as db:
                db.execute("UPDATE seen SET state='failed', result=? WHERE scope='webhook' AND nonce=?",
                           (json.dumps({'error': 'could not be recovered after a restart: ' + type(exc).__name__}), row['nonce']))
            continue
        task = asyncio.create_task(one(row['nonce']))
        tasks.add(task)
        task.add_done_callback(tasks.discard)


def take(a, store, target, headers, body):
    """Check and record one delivery. Never raises for a bad one. An accepted push is durable before this returns; the control
    service's `worker` runs it. Returns the HTTP status and short message for the Git host, and for the log the mapping, commit and
    delivery (None until the signature has proved who sent it) and whether it is worth an entry."""
    out = {'status': 400, 'message': 'Invalid or unmapped delivery', 'mapping': None, 'commit': None, 'delivery': None, 'noted': True}
    try:
        mapping, payload, delivery = route(store, target, headers, body)
    except PermissionError:
        a.logger.warning("Webhook delivery rejected (401) for %s: its signature does not match the mapping's secret", _sender_repository(body, headers))
        return dict(out, status=401, message='Unauthorized')
    except Ignored as ignored:
        return dict(out, status=200, message='Ignored: ' + ignored.reason, noted=False)
    except (ValueError, TypeError) as exc:
        a.logger.warning('Webhook delivery rejected (400) for %s at %s: %s', _sender_repository(body, headers),
                         clean_path(target)[:80], str(exc)[:160] or type(exc).__name__)
        return out
    except ConnectionError:
        return dict(out, status=503, message='Mapped server disconnected')
    out.update(status=200, mapping={k: v for k, v in mapping.items() if k != 'secret'}, commit=payload.get('after'))
    if delivery is None:
        return dict(out, message='OK')
    if delivery is False:
        return dict(out, message='Duplicate delivery; inspect recorded status before retrying')
    return dict(out, status=202, message='Accepted', delivery=delivery)


async def worker(a, interval=2):
    """The Monitor's control service: start each accepted delivery (and any left pending by a restart)."""
    await recover(a)
    running, looked = set(), 0.0
    while True:
        await asyncio.sleep(interval)
        store = Store()
        if getattr(a, 'checks', None) and time.monotonic() - looked > 30:
            looked = time.monotonic()
            try:
                await asyncio.to_thread(a.checks.look_again, store)
            except Exception as exc:
                a.logger.warning('Held pushes could not be looked at: %s', type(exc).__name__)
        with store.db() as db:
            rows = db.execute("SELECT nonce,result FROM seen WHERE scope='webhook' AND state='pending'").fetchall()
        for row in rows:
            try:
                if row['nonce'] != json.loads(row['result'])['delivery'] or row['nonce'] in running:
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            running.add(row['nonce'])
            task = asyncio.create_task(process(a, store, row['nonce']))
            _TASKS.add(task)
            task.add_done_callback(lambda t, n=row['nonce']: (running.discard(n), _TASKS.discard(t)))
