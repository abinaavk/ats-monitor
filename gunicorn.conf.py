"""Socket.IO sessions and PTYs belong to one process. See docs/terminal-server.md."""
import os

bind = os.environ.get('MONITOR_BIND', '127.0.0.1:9998')
workers = 1
worker_class = 'geventwebsocket.gunicorn.workers.GeventWebSocketWorker'
timeout = 120
accesslog = '-'
errorlog = '-'

# A second port for webhooks made for an earlier receiver (its tunnel route stays as it is): only the webhook path answers there.
hooks_bind = os.environ.get('MONITOR_HOOKS_BIND', '')


def post_worker_init(worker):
    import phone_alerts
    phone_alerts.WORKER = worker           # a Monitor that stops answers the phones it holds a question for
    if os.environ.get('MONITOR_CONTROL_DB'):
        import gevent
        import app
        import outbox
        worker.jobs = gevent.spawn(outbox.work, app.app)          # changes for servers that were not connected (docs/jobs.md)
    if hooks_bind and os.environ.get('MONITOR_CONTROL_DB'):
        import push_api
        worker.push_server = push_api.listen(worker.wsgi, hooks_bind)
        worker.log.info('Pushes sent to the old webhook address are taken on %s', hooks_bind)
