"""A stand-in for `sudo python3 <ats>/app.py --api <op>`: answers like ATS with made-up services and databases, and writes down
every call, so a test can say "nothing reached ATS". The server it plays is in ATS_FAKE_SERVER."""
import json
import os
import sys

op, args = sys.argv[2], json.loads(sys.stdin.read() or '{}')
with open(os.environ['ATS_FAKE_LOG'], 'a') as f:
    f.write(json.dumps({'server': os.environ.get('ATS_FAKE_SERVER', 'this'), 'op': op, 'args': args}) + '\n')

ENV = {'API_KEY': 'top-secret-value', 'MODE': 'live', 'EMPTY': ''}
SERVICES = ('shop', 'blog')
DATABASES = ('main', 'notes')


def svc(name):
    return {'name': name, 'domain': name + '.example.com', 'port': 8000, 'status': 'active', 'runtime': 'python', 'branch': 'main',
            'repo_url': f'https://bot:repo-password@github.com/me/{name}'}


def answer():
    if op == 'services.list':
        return {'services': [svc(n) for n in SERVICES]}
    if op == 'services.get':
        return dict(svc(args['name']), env=ENV, unit_file='Environment=API_KEY=top-secret-value', webhook={'url': 'https://hooks', 'secret': 'hook-secret'})
    if op == 'webhook.get':
        return {'listener': {}, 'service': {'secret': 'hook-secret', 'url': 'https://hooks'}}
    if op == 'backups.list':
        return {'backups': [{'id': i, 'service_name': n, 'filename': n + '-1.zip'} for i, n in enumerate(SERVICES, 1)]}
    if op == 'databases.list':
        return {'engine': {'ready': True, 'data': '/var/lib/x', 'port': 5432},
                'databases': [{'name': n, 'secrets': {'write': {'hint': 'ab'}}, 'services': [{'name': 'shop'}, {'name': 'blog'}], 'used_by': [{'server': 'x', 'service': 'y'}]} for n in DATABASES],
                'services': [{'service': n, 'kind': 'folder'} for n in SERVICES]}
    if op == 'databases.backups':
        return {'backups': [{'id': i, 'name': n} for i, n in enumerate(DATABASES, 1)]}
    if op == 'databases.create':
        return {'name': args['name'], 'shown_once': {'secret': 'new-db-secret', 'url': 'postgresql://u:new-db-secret@h/x'}}
    if op == 'operations.get':
        return {'collector': {'at': 1}, 'alerts': [{'name': n, 'message': 'x'} for n in (*SERVICES, 'SYSTEM')], 'activity': [{'target': n} for n in (*SERVICES, 'SYSTEM')], 'samples': []}
    if op == 'settings.get':
        return {'domains': ['example.com'], 'main_domain': 'example.com', 'defaults': {}, 'limits': {}, 'storage_root': '/srv', 'gdrive': {'remote': 'r'}, 'ats_home': '/ats'}
    if op == 'tunnels.list':
        return {'tunnels': [{'id': 't1', 'name': 'main', 'default': True, 'config': '/etc/x'}], 'default': 't1', 'accounts': [{'id': 'a', 'label': 'mine'}]}
    if op == 'log.list':
        rows = [('services.action', 'shop', []), ('services.action', 'blog', []), ('databases.backup', 'main', []), ('tunnels.create', 'shop', []), ('settings.set', 'SYSTEM', []),
                ('services.get', 'shop', [{'op': 'DEPLOY_START', 'target': 'shop'}, {'op': 'TUNNEL_CREATED', 'target': 'shop'}, {'op': 'DEPLOY_START', 'target': 'blog'}])]
        return {'entries': [{'id': 100 - i, 'op': o, 'target': t, 'state': 'ok', 'steps': s} for i, (o, t, s) in enumerate(rows)], 'more': False, 'total': 6, 'oldest': 1, 'settings': {'keep_days': 90}}
    return {'done': op, 'env': ENV}


print(json.dumps({'t': 'result', 'ok': True, 'data': answer()}))
