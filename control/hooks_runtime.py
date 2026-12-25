"""What ats_routing needs from its host, for the Monitor's control service (global-only mode).

In ATS these came from app.py. Here every destination is a paired server, so the Local-only parts (running a service's
update on this machine) refuse, and delivery records go to the Monitor's registry (table webhook_events).
"""
import logging
import re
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


def record_webhook_event(service, event, ref, commit, result, message, delivery=None, signature=None):
    store = ats_cluster.Store()
    with store.db() as db:
        cur = db.execute('INSERT INTO webhook_events(at,service,event,ref,commit_id,result,message,delivery) VALUES(?,?,?,?,?,?,?,?)',
                         (time.time(), service, event, ref, commit, result, str(message)[:500], delivery))
        db.execute('DELETE FROM webhook_events WHERE id <= (SELECT max(id) - 2000 FROM webhook_events)')
        return cur.lastrowid


def update_webhook_event(event_id, result, message=''):
    if event_id is None:
        return
    store = ats_cluster.Store()
    with store.db() as db:
        db.execute('UPDATE webhook_events SET result=?,message=? WHERE id=?', (result, str(message)[:500], event_id))
