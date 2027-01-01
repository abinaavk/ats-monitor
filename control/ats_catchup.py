"""Pushes that never arrived. A Git host sends a push once and does not try again by itself (GitHub says so in its docs), so a push
made while the Monitor, its tunnel or its machine was off would be lost until the next one.

Every few minutes, and right after a start, each server is asked for the newest commit on the branches its services follow
(ATS runs `git ls-remote` with the access it deploys with, so this works for GitHub, Forgejo, Gitea and any other Git host). A
commit that is not deployed there, that the server has never seen, and that is still the newest a minute later is a missed push:
it is written down as a delivery and takes the normal way.

What is left alone: a service whose automatic updates are off, one that was rolled back on purpose (its server has seen the newer
commit), and, the first time a service is looked at, one that was behind already: nobody asked for that update now.
"""
import asyncio
import hashlib
import json
import re
import time

from ats_cluster import Store, TransportError, remote

EVERY, CONFIRM, FIRST = 600, 60, 20
CHUNK = 10                               # services asked for in one request to a server
SWITCH, SEEN, STATUS = 'push_catch_up', 'push_heads', 'push_catch_up_status'
COMMIT = re.compile('[0-9a-f]{40,64}')


def turn(store, on):
    store.kv_set(SWITCH, bool(on))


def state(store):
    found = store.kv_get(STATUS) or {}
    return {'on': store.kv_get(SWITCH, True) is not False, 'looked_at': found.get('at'), 'problems': found.get('problems') or [],
            'found': found.get('found') or []}


def nonce(repository, branch, commit):
    """The name of the delivery for a commit found this way. ats_routing knows it too: when the real one still comes, it is a double."""
    return 'catch-' + hashlib.sha256(json.dumps([repository.lower(), branch, commit]).encode()).hexdigest()[:40]


def _heads(server, names, call):
    """{service: what its server says}, or an error in words for this server."""
    out = {}
    for at in range(0, len(names), CHUNK):
        reply = call(server, {'kind': 'http', 'method': 'GET', 'path': '/api/manage/pushes/heads?names=' + ','.join(names[at:at + CHUNK])})
        body = reply.get('body') if isinstance(reply.get('body'), dict) else {}
        if reply.get('status') != 200:
            raise ValueError('its ATS is too old to say which pushes were missed; update it' if reply.get('status') in (400, 404, 405, 501)
                             else str(body.get('error') or f"HTTP {reply.get('status')}")[:200])
        for item in (body.get('data') or {}).get('services') or []:
            if isinstance(item, dict) and item.get('name') in names:
                out[item['name']] = item
    return out


def _behind(server, route, head):
    return {'server': server['name'], 'service': route['service'],
            'problem': f"{route['repository']} has a newer commit ({head[:7]}) from before this Monitor watched it. Press Update there if you want it."}


def _arrived(store, repository, commit):
    """True while a delivery with this commit is waiting, running or held here."""
    with store.db() as db:
        rows = db.execute("SELECT result FROM seen WHERE scope='webhook' AND state IN ('pending','running','held')").fetchall()
    for row in rows:
        try:
            data = json.loads(row['result'])
            if data['payload']['after'] == commit and data['route']['repository'].lower() == repository.lower():
                return True
        except (ValueError, TypeError, KeyError):
            continue
    return False


def _write_down(a, store, route, commit):
    """A delivery like any other, for the worker in ats_routing."""
    ident = nonce(route['repository'], route['branch'], commit)
    ref = 'refs/heads/' + route['branch']
    data = json.dumps({'route': {k: v for k, v in route.items() if k != 'secret'}, 'delivery': ident,
                       'payload': {'ref': ref, 'after': commit, 'repository': {'full_name': route['repository']}}})
    with store.db() as db:
        new = db.execute("INSERT OR IGNORE INTO seen(scope,nonce,created,state,result) VALUES('webhook',?,?,'pending',?)", (ident, time.time(), data)).rowcount
    if new:
        a.note('push_missed_found', route, ident, f"{route['repository']} {route['branch']} {commit[:7]} · its webhook never arrived; updating now")
    return bool(new)


def look(a, store, waiting, call=remote):
    """One round over every server. `waiting` holds what looked missed last time: {repository: commit}. Returns the new one."""
    with store.db() as db:
        routes = [dict(r) for r in db.execute('SELECT * FROM routes')]
    seen = store.kv_get(SEEN) or {}
    before = json.dumps(seen, sort_keys=True)
    problems, candidates, status = [], {}, store.kv_get(STATUS) or {}
    found = [f for f in status.get('found') or [] if time.time() - f['at'] < 7 * 86400][-20:]
    for sid in sorted({r['server_id'] for r in routes}):
        mine = [r for r in routes if r['server_id'] == sid]
        try:
            server = store.server(sid)
            if server['local'] or not server['connected'] or not server['secret']:
                continue
            answers = _heads(server, sorted({r['service'] for r in mine}), call)
        except (TransportError, ValueError, OSError) as exc:
            problems.append({'server': next((s['name'] for s in store.servers() if s['id'] == sid), sid), 'problem': str(exc)[:200]})
            continue
        for route in mine:
            info, key = answers.get(route['service']), route['repository'].lower()
            head = (info or {}).get('head')
            if not isinstance(head, str) or not COMMIT.fullmatch(head) or info.get('branch') != route['branch'] \
                    or str(info.get('repository') or '').lower() != key:
                if info and info.get('error'):
                    problems.append({'server': server['name'], 'service': route['service'], 'problem': str(info['error'])[:200]})
                continue
            last = seen.get(key) or {}
            undone = head != info.get('deployed') and not info.get('known')
            if last.get('branch') == route['branch'] and last.get('commit') == head:
                if last.get('behind') and undone:
                    problems.append(_behind(server, route, head))
                continue
            first = last.get('branch') != route['branch']
            if not undone or first or not info.get('auto_update', True):
                seen[key] = {'branch': route['branch'], 'commit': head}
                if first and undone and info.get('auto_update', True):
                    seen[key]['behind'] = True
                    problems.append(_behind(server, route, head))
                continue
            if _arrived(store, key, head):
                continue
            if waiting.get(key) != head:
                candidates[key] = head                     # its webhook may be on its way: look once more before calling it missed
                continue
            seen[key] = {'branch': route['branch'], 'commit': head}
            if _write_down(a, store, route, head):
                found.append({'at': time.time(), 'repository': key, 'service': route['service'], 'commit': head})
    if json.dumps(seen, sort_keys=True) != before:
        store.kv_set(SEEN, {k: v for k, v in seen.items() if any(r['repository'].lower() == k for r in routes)})
    store.kv_set(STATUS, {'at': time.time(), 'problems': problems[:20], 'found': found})
    return candidates


async def worker(a, store=None):
    store = store or Store()
    waiting, pause = {}, FIRST
    while True:
        await asyncio.sleep(pause)
        pause = EVERY
        try:
            if store.kv_get(SWITCH, True) is False:
                waiting = {}
                continue
            waiting = await asyncio.to_thread(look, a, store, waiting)
            if waiting:
                pause = CONFIRM
        except Exception as exc:
            a.logger.warning('Looking for missed pushes failed: %s', type(exc).__name__)
