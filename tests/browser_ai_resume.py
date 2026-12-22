"""AI Sessions: Resume on every finished session, and the banner for sessions a server restart cut off.

A finished row has a Resume button that starts the session again (claude --resume <id>) in its folder and opens its
terminal. When ATS reports sessions that were working just before the server started, a banner names them with
Resume all (one after another, terminals not opened) and Dismiss (kept on the server for that restart).
Every resume first asks, showing how many tokens each conversation re-sends with its first reply (its context size).

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_ai_resume.py     (BROWSER_EXECUTABLE may select Chromium)
Runs against a temporary ATS home only; /api/ai-sessions is answered by the test. SHOTS=<dir> saves screenshots.
Exit status: 0 all pass, 1 a case failed.
"""
import json, os, re, shlex, sqlite3, sys, tempfile, threading, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-ai-resume-'))
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'),
                  ATS_CLI=shlex.join([sys.executable, '-c', 'import sys; print(\'{"t":"result","ok":true,"data":{}}\')']))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'ai-resume-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE = str(home / 'ats.db')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
shots = os.environ.get('SHOTS')
results = []


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def stamp(ts):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))


NOW = time.time()
BOOT = int(NOW - 300)


def session(n, title, updated, status='ended', cut=False, **extra):
    s = {'key': f'loc:claude:{n}', 'tool': 'claude', 'id': f'0000000{n}-aaaa-4bbb-8ccc-dddddddddddd', 'status': status,
         'title': title, 'project': 'gaia', 'cwd': '/home/gaia', 'updated': stamp(updated), 'updated_ts': updated,
         'started': stamp(updated - 600), 'tokens': {'input': 10, 'output': 20, 'cache_read': 3000, 'cache_write': 100},
         'last': {'role': 'assistant', 'text': 'Working on it'}, 'server_id': 'loc', 'server_name': 'gaiaserver', 'server_local': True,
         'context': 20000 * n, 'window': 200000}
    if cut:
        s['interrupted'] = True
    s.update(extra)
    return s


def listing(dismissed=False):
    sessions = [session(1, 'Open one', NOW - 10, status='idle', managed={'name': 'ai-claude-0123abcd', 'attached': 0}),
                session(2, 'Folio and Cadence Android APKs', BOOT - 400, cut=True),
                session(3, 'ATS monitor mobile terminal scrolling', BOOT - 600, cut=True),
                session(4, 'Gaia Leaf offline APK', BOOT - 900, cut=True),
                session(5, 'Admin page user song stats', BOOT - 2400, cut=True),
                session(6, 'Finished yesterday', NOW - 90000)]
    for s in sessions:
        if s['id'] in state['resumed']:
            s.pop('interrupted', None); s['updated_ts'] = NOW; s['updated'] = stamp(NOW)
    return {'servers': [{'id': 'loc', 'name': 'gaiaserver', 'local': True, 'ok': True, 'host': 'gaiaserver', 'counts': {'idle': 1},
                         'tokens': {'today': 0, 'days': []}, 'notes': [], 'roots': [], 'more': False, 'process_scan': True,
                         'launch': {'available': True, 'user': 'gaia', 'tools': {'claude': True, 'codex': True, 'agy': False}},
                         'booted': stamp(BOOT), 'interrupted': 4, 'interrupted_dismissed': state['dismissed']}],
            'sessions': sessions, 'counts': {'running': 0, 'idle': 1, 'today': 5, 'total': 6, 'claude': 6, 'codex': 0, 'agy': 0},
            'limit': 200, 'more': False, 'multi': False, 'scanned_at': stamp(NOW),
            'tokens': {'today': 0, 'days': [], 'listed': {}, 'history': {'days': [], 'partial': [], 'capped': []}}}


state = {'started': [], 'dismissed': False, 'resumed': set(), 'dismiss_body': None}


def handle(route):
    req = route.request
    url = req.url
    if req.method == 'GET' and re.search(r'/api/ai-sessions\?', url):
        return route.fulfill(status=200, content_type='application/json', body=json.dumps(listing()))
    if req.method == 'POST' and url.endswith('/api/ai-sessions/start'):
        body = json.loads(req.post_data or '{}')
        state['started'].append(body)
        state['resumed'].add(body.get('resume'))
        n = len(state['started'])
        return route.fulfill(status=200, content_type='application/json',
                             body=json.dumps({'name': f'ai-claude-0000000{n}', 'tool': 'claude', 'server_id': 'loc', 'server_name': 'gaiaserver'}))
    if req.method == 'POST' and url.endswith('/api/ai-sessions/interrupted/dismiss'):
        state['dismiss_body'] = json.loads(req.post_data or '{}')
        state['dismissed'] = True
        return route.fulfill(status=200, content_type='application/json', body='{"dismissed": true}')
    return route.continue_()


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height, mobile in ((1280, 900, False), (390, 844, True)):
            state.update(started=[], dismissed=False, resumed=set(), dismiss_body=None)
            ctx = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=mobile, has_touch=mobile, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/api/ai-sessions**', handle)
            # record which terminal would open instead of opening it; set before main.js so a reload keeps it
            page.add_init_script("window.__attached = []; Object.defineProperty(window, 'atsOpenAiTerminal', "
                                 "{ configurable: true, get: () => o => window.__attached.push(o), set: () => {} });")
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=ai]').click()")
            page.wait_for_selector('#aiCut:not([hidden])', timeout=15000)
            w = f'{width}px:'
            cut = page.locator('#aiCut')
            check('gaiaserver restarted' in cut.inner_text() and '4 sessions were' in cut.inner_text(), f'{w} the banner names the restart and how many were cut off')
            check(cut.locator('.ai-cut-list li').count() == 4 and 'and 1 more' in cut.inner_text(), f'{w} it lists three titles and "and 1 more"')
            check(page.locator('#aiCutAll').inner_text().strip() == 'Resume all 4', f'{w} Resume all counts the sessions it can start')
            check(page.locator('#aiHistory .ai-act-resume').count() == 5, f'{w} every finished session has a Resume button')
            check(page.locator('#aiActive .ai-act-resume').count() == 0, f'{w} an open session has Open/End, not Resume')
            check(page.locator('#aiHistory .ai-cut-tag').count() == 4, f'{w} the cut-off sessions are tagged in History')
            overflow = page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth')
            check(not overflow, f'{w} nothing overflows the page width')
            if mobile:
                sizes = page.evaluate("[...document.querySelectorAll('#aiCut .term-btn, #aiHistory .ai-act-resume')].map(b => b.getBoundingClientRect().height)")
                check(min(sizes) >= 38, f'{w} the buttons are big enough to tap ({min(sizes):.0f}px)')
            if shots:
                page.screenshot(path=os.path.join(shots, f'ai-resume-{width}.png'), full_page=False)
                page.locator('#aiHistory').scroll_into_view_if_needed()
                page.locator('#aiHistory').screenshot(path=os.path.join(shots, f'ai-history-{width}.png'))

            # one row: starts at once in its folder and opens the terminal
            row = page.locator('#aiHistory .ai-row', has_text='Finished yesterday')
            row.locator('.ai-act-resume').click()
            page.wait_for_selector('#mgConfirm[open]')
            msg = page.locator('#mgConfirm').inner_text()
            check('120k tokens' in msg and '60% full' in msg and 'Finished yesterday' in msg,
                  f'{w} Resume first shows what the conversation re-sends (120k tokens, 60% full)')
            check('120k' in page.locator('#mgConfirmGo').inner_text(), f'{w} the confirm button names the token cost')
            page.locator('#mgConfirm [data-close]').click()
            page.wait_for_timeout(400)
            check(not state['started'], f'{w} Cancel starts nothing')
            row.locator('.ai-act-resume').click()
            page.wait_for_selector('#mgConfirm[open]')
            page.locator('#mgConfirmGo').click()
            page.wait_for_function('window.__attached.length === 1', timeout=10000)
            first = state['started'][0]
            check(first['resume'] == '00000006-aaaa-4bbb-8ccc-dddddddddddd' and first['cwd'] == '/home/gaia' and first['tool'] == 'claude' and first['server'] == 'loc',
                  f'{w} Resume starts that session id in its folder on its server')
            check(page.evaluate('window.__attached[0].name') == 'ai-claude-00000001', f'{w} and opens the new terminal')
            check(not page.locator('#aiNewDialog').evaluate('d => d.open'), f'{w} without going through the New session form')

            # Resume all: asks once, starts the rest one after another, opens no terminal, and the banner goes away
            page.locator('#aiCutAll').click()
            page.wait_for_selector('#mgConfirm[open]')
            msg = page.locator('#mgConfirm').inner_text()
            check('280k tokens' in msg and msg.count('tokens ·') == 4, f'{w} Resume all lists each session and the total (280k tokens)')
            if shots:
                page.locator('#mgConfirm').screenshot(path=os.path.join(shots, f'ai-confirm-{width}.png'))
            page.locator('#mgConfirmGo').click()
            page.wait_for_function("document.getElementById('aiCut').hidden", timeout=15000)
            resumed = [b['resume'][:8] for b in state['started'][1:]]
            check(resumed == ['00000002', '00000003', '00000004', '00000005'], f'{w} Resume all starts each cut-off session in order')
            check(page.evaluate('window.__attached.length') == 1, f'{w} Resume all opens no terminals')

            # Dismiss: sent with this restart's start time
            state.update(resumed=set())
            page.evaluate('fetchAiSessions(true)')
            page.wait_for_selector('#aiCut:not([hidden])', timeout=10000)
            page.locator('#aiCutHide').click()
            page.wait_for_function("document.getElementById('aiCut').hidden", timeout=5000)
            page.wait_for_timeout(300)
            check(state['dismiss_body'] == {'server': 'loc', 'booted': stamp(BOOT)}, f'{w} Dismiss is saved on the server for this restart')
            page.evaluate('fetchAiSessions(true)'); page.wait_for_timeout(600)
            check(page.locator('#aiCut').is_hidden(), f'{w} and stays hidden after a reload of the list')

            # the session dialog's button resumes the same way
            page.locator('#aiHistory .ai-row', has_text='Gaia Leaf').locator('.ai-hit').click()
            page.wait_for_selector('#aiDialog[open] [data-ai-go]')
            check(page.locator('#aiDialog [data-ai-go]').inner_text().strip() == 'Resume', f'{w} the session dialog says Resume')
            before = len(state['started'])
            page.locator('#aiDialog [data-ai-go]').click()
            page.wait_for_selector('#mgConfirm[open]')
            check('80k tokens' in page.locator('#mgConfirm').inner_text(), f'{w} the dialog Resume asks with its cost too')
            page.locator('#mgConfirmGo').click()
            page.wait_for_function(f'window.__attached.length === 2', timeout=10000)
            check(len(state['started']) == before + 1 and not page.locator('#aiDialog').evaluate('d => d.open'), f'{w} and starts it straight away')
            check(not errors, f'{w} no page errors' + (f': {errors}' if errors else ''))
            ctx.close()
        browser.close()
finally:
    server.shutdown()

print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
