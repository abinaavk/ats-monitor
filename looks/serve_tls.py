"""The Monitor with the data of the tests, over https, for the app on a virtual phone."""
from gevent import monkey; monkey.patch_all()
import os, sys
from gevent.pywsgi import WSGIServer
from geventwebsocket.handler import WebSocketHandler
from unittest.mock import patch
from test_servers import ServersTests
fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_CLUSTER_DB'] = fixture.primary.path; os.environ['ATS_ACCESS_PASSWORD'] = 'password'; os.environ['ATS_COOKIE_SECURE'] = 'true'
import app as host
print('ready', flush=True)
WSGIServer(('0.0.0.0', 8443), host.app, handler_class=WebSocketHandler, certfile=sys.argv[1], keyfile=sys.argv[2]).serve_forever()
