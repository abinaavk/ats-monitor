"""The Monitor with the data of the tests, over https, for the app on a virtual phone."""
import os, sys, threading
from unittest.mock import patch
from werkzeug.serving import make_server
from test_servers import ServersTests
fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
patch('ats_server_cli.default_pairing_path', return_value=fixture.root / 'pairing' / 'pairing.json').start()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'; os.environ['ATS_COOKIE_SECURE'] = 'true'
import app as host
print('ready', flush=True)
make_server('0.0.0.0', 8443, host.app, threaded=True, ssl_context=(sys.argv[1], sys.argv[2])).serve_forever()
