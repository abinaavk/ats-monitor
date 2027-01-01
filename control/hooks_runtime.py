"""What ats_routing needs from its host, for the Monitor's control service (global-only mode).

In ATS these came from app.py. Here every destination is a paired server, so the Local-only parts (running a service's
update on this machine) refuse, and delivery records go to the Monitor's registry (table webhook_events).
"""
import logging
import os
import re
import sqlite3
import time

import ats_cluster

logger = logging.getLogger('monitor.webhooks')
_WEBHOOK_TASKS = set()
_TOKEN = re.compile(r'(https?://)[^/@\s]+@')


def redact_repo_url(text):
    return _TOKEN.sub(r'\1***@', str(text))


def _logger_log(*_args, **_kwargs):
    pass


def get_service_by_name(_name):
    raise ValueError('The Monitor runs no services itself; every mapping must point at a paired server')


def service_git_update(*_args, **_kwargs):
    raise ValueError('The Monitor runs no services itself')


def record_webhook_event(service, event, ref, commit, result, message, delivery=None, signature=None, server_id=None):
    store = ats_cluster.Store()
    with store.db() as db:
        cur = db.execute('INSERT INTO webhook_events(at,service,event,ref,commit_id,result,message,delivery,server_id) VALUES(?,?,?,?,?,?,?,?,?)',
                         (time.time(), service, event, ref, commit, result, str(message)[:500], delivery, server_id))
        db.execute('DELETE FROM webhook_events WHERE id <= (SELECT max(id) - 2000 FROM webhook_events)')
        return cur.lastrowid


def update_webhook_event(event_id, result, message=''):
    if event_id is None:
        return
    store = ats_cluster.Store()
    with store.db() as db:
        db.execute('UPDATE webhook_events SET result=?,message=? WHERE id=?', (result, str(message)[:500], event_id))


def event_of(delivery):
    """The entry of a delivery that waits for its checks or is held, so that it goes on in the same one."""
    with ats_cluster.Store().db() as db:
        row = db.execute("SELECT id FROM webhook_events WHERE delivery=? AND result IN ('waiting','held') ORDER BY id DESC LIMIT 1", (delivery,)).fetchone()
    return row['id'] if row else None


# ── the Monitor's log (Activity → Full log), which push_api.py writes a delivery to when it arrives ──
FAILED = {'failed', 'busy', 'held'}


def _log(work):
    """The log is in the web part's database. A push must never fail because it could not be written there."""
    path = os.environ.get('ATS_SECURITY_DB')
    if not path or not os.path.isfile(path):
        return
    try:
        db = sqlite3.connect(path, timeout=15)
        try:
            with db:
                work(db)
        finally:
            db.close()
    except sqlite3.Error as exc:
        logger.warning('The log could not be written: %s', exc)


def finished(delivery, result, message):
    """How a delivery ended, on the entry of its arrival."""
    if result in ('accepted', 'dispatched', 'waiting'):
        return
    failed = result in FAILED
    _log(lambda db: db.execute("UPDATE security_audit SET outcome=?,error=? WHERE job_id=? AND actor_kind='webhook'",
                               ('failed' if failed else 'ok', redact_repo_url(message)[:300] if failed else None, delivery)))


def note(action, mapping, delivery, detail):
    """An entry for something the control service found by itself."""
    def work(db):
        store = ats_cluster.Store()
        db.execute('INSERT INTO security_audit(at,action,detail,actor_kind,actor,via,server_id,server,target,outcome,job_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (time.time(), action, detail[:300], 'webhook', mapping['repository'], 'catch-up', mapping['server_id'],
                    store.server(mapping['server_id'])['name'], mapping['service'], 'waiting', delivery))
    _log(work)
