"""Endpoints the ATS on each server calls (global-only mode).

    POST /agent/v1/join   a server presents a one-time join code (made in Settings → Servers) with its ID, name and key,
                          or, already paired with this Monitor, a request signed with that key. Answers with this
                          Monitor's ID and name so the server knows which Monitor controls it.
    POST /agent/v1/poll   a signed long-poll: carries the server's replies and collects the requests queued for it.

Neither endpoint uses the browser sign-in: a join is authorized by its code, a poll by the server's key (same signature,
120-second window and one-use nonce as every other signed request). They exist only in control mode
(MONITOR_CONTROL_DB set), so a legacy Monitor answers 404 as before.
"""
import json
import os
import time

from flask import Blueprint, jsonify, request

import cluster_support

bp = Blueprint('agent', __name__)

JOIN_PATH = '/agent/v1/join'
POLL_PATH = '/agent/v1/poll'
WEBHOOK_PATH = '/agent/v1/webhook'
HOLD = float(os.environ.get('MONITOR_AGENT_HOLD', '25'))
MAX_POLL_BODY = 5 * 1024 * 1024


def _store():
    if not cluster_support.CONTROL:
        return None, None
    store = cluster_support.registry(cluster_support.Store)
    node = store.node()
    return (store, node) if node and node.get('role') == 'monitor' else (store, None)


def _headers():
    return {k: request.headers.get(k, '') for k in ('X-ATS-Server', 'X-ATS-Time', 'X-ATS-Nonce', 'X-ATS-Signature')}


@bp.post(JOIN_PATH)
def join():
    store, node = _store()
    if not node:
        return jsonify(ok=False, error='This Monitor does not accept servers'), 404
    raw = request.get_data(cache=False)
    if len(raw) > 16384:
        return jsonify(ok=False), 413
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get('kind') != 'join':
        return jsonify(ok=False), 400
    try:
        if data.get('role') == 'webhook':
            store.redeem_receiver(str(data.get('code') or '')[:64], data.get('id'), data.get('name'), data.get('secret'), data.get('public_host'))
        elif data.get('code'):
            store.redeem_join(str(data['code'])[:64], data.get('id'), data.get('name'), data.get('secret'), data.get('domain'))
        else:
            # Re-joining by key: a server this Monitor already knows (paired the old way, or migrated) switches to the
            # outbound connection without a code. The request must be signed with the key saved here for that ID.
            _, server = store.agent_authenticate(JOIN_PATH, raw, _headers())
            if data.get('id') != server['id']:
                raise PermissionError('Unauthorized')
    except cluster_support.RateLimited:
        return jsonify(ok=False, error='Too many attempts'), 429
    except PermissionError:
        return jsonify(ok=False, error='Invalid or expired join code'), 403
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)[:300]), 409
    import security
    security.record('webhook_receiver_joined' if data.get('role') == 'webhook' else 'server_joined', str(data.get('name') or '')[:64])
    return jsonify(ok=True, monitor={'id': node['id'], 'name': node['name']})


@bp.post(POLL_PATH)
def poll():
    store, node = _store()
    if not node:
        return jsonify(ok=False), 404
    length = request.content_length
    if length is None or not 0 < length <= MAX_POLL_BODY:
        return jsonify(ok=False), 413
    request.max_content_length = MAX_POLL_BODY
    raw = request.get_data(cache=False)
    try:
        _, server = store.agent_authenticate(POLL_PATH, raw, _headers())
    except PermissionError:
        return jsonify(ok=False, error='unauthorized', server_time=int(time.time())), 401
    if request.headers.get('X-ATS-Monitor') != node['id']:
        return jsonify(ok=False, error='This server joined a different Monitor'), 409
    try:
        data = json.loads(raw)
    except ValueError:
        return jsonify(ok=False), 400
    if not isinstance(data, dict):
        return jsonify(ok=False), 400
    store.agent_exchange(server['id'], data.get('results'), data.get('protocol'))
    deadline = time.time() + (HOLD if data.get('wait') else 0)
    pause = 0.05
    while True:
        requests = store.agent_take(server['id'])
        if requests or time.time() >= deadline:
            break
        time.sleep(pause)                  # gevent-patched in the Monitor: other requests keep running
        pause = min(pause * 1.3, 0.25)
    return jsonify(ok=True, monitor_id=node['id'], requests=requests)


class _Runtime:
    """ats_routing's host interface for a synchronous accept (logging only)."""
    import logging as _logging
    logger = _logging.getLogger('monitor.webhooks')


@bp.post(WEBHOOK_PATH)
def webhook():
    """A delivery from an ats-webhook receiver. The Monitor checks the Git host's signature against the mapping's secret,
    records it, and answers with the status the Git host should see. The control service hands it to its server."""
    store, node = _store()
    if not node:
        return jsonify(ok=False), 404
    length = request.content_length
    if length is None or not 0 < length <= 2 * 1024 * 1024:
        return jsonify(ok=False), 413
    request.max_content_length = 2 * 1024 * 1024
    raw = request.get_data(cache=False)
    try:
        store.receiver_authenticate(WEBHOOK_PATH, raw, _headers())
    except PermissionError:
        return jsonify(ok=False, error='unauthorized', server_time=int(time.time())), 401
    if request.headers.get('X-ATS-Monitor') != node['id']:
        return jsonify(ok=False, error='This receiver joined a different Monitor'), 409
    try:
        data = json.loads(raw)
        import base64
        body = base64.b64decode(data['body'], validate=True)
        headers = {str(k).lower(): str(v) for k, v in data['headers'].items()}
        path = str(data['path'])
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify(ok=False), 400
    import ats_routing
    status, message = ats_routing.accept(_Runtime, store, path, headers, body)
    return jsonify(ok=True, monitor_id=node['id'], status=status, message=message)
