"""AI Sessions, everyday use: cost and memory at a glance, what each session is doing, replying without the terminal,
opening a session that runs in another tmux, moving one out of a plain terminal, and tidying History (sort, hidden,
show more, rename, select several). Desktop and phone.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_ai_usable.py     (BROWSER_EXECUTABLE may select Chromium)
Runs against a temporary ATS home only; /api/ai-sessions is answered by the test. SHOTS=<dir> saves screenshots.
Exit status: 0 all pass, 1 a case failed.
"""
import json, os, re, shlex, sqlite3, sys, tempfile, threading, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-ai-usable-'))
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'),
                  ATS_CLI=shlex.join([sys.executable, '-c', 'import sys; print(\'{"t":"result","ok":true,"data":{}}\')']))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'ai-usable-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE = str(home / 'ats.db')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
shots = os.environ.get('SHOTS')
results = []
GB = 1024 ** 3


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def stamp(ts):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))


NOW = time.time()
TODAY = time.strftime('%Y-%m-%d', time.localtime(NOW))


def session(n, title, status='ended', updated=None, cost=0.5, **extra):
    updated = updated or NOW - 60 * n
    s = {'key': f'loc:claude:{n}', 'tool': 'claude', 'id': f'{n:08d}-aaaa-4bbb-8ccc-dddddddddddd', 'status': status, 'title': title,
         'project': 'gaia', 'cwd': '/home/gaia', 'branch': 'HEAD', 'user': 'gaia', 'updated': stamp(updated), 'updated_ts': updated,
         'started': stamp(updated - 600 * (n % 7 + 1)), 'tokens': {'input': 10, 'output': 20, 'cache_read': 3000 * n, 'cache_write': 100},
         'cost': cost, 'fresh': 130, 'context': 20000, 'window': 200000, 'last': {'role': 'assistant', 'text': f'Answer {n}'},
         'server_id': 'loc', 'server_name': 'gaiaserver', 'server_local': True}
    s.update(extra)
    return s


def proc(pid, mb, attach=None):
    return {'pid': pid, 'user': 'gaia', 'cwd': '/home/gaia', 'cpu': 3.0, 'rss': 300 * 1024 * 1024, 'tty': 'pts/4', 'args': 'claude',
            'headless': False, 'tree_rss': mb * 1024 * 1024, 'tree_top': [{'name': 'node mojulo', 'rss': 190 * 1024 * 1024}], 'attach': attach}


def listing():
    sessions = [
        session(1, 'Cadence APK build', 'running', NOW - 5, cost=9.04, managed={'name': 'ai-claude-0000000a', 'attached': 0},
                process=proc(101, 720), doing={'tool': 'Bash', 'detail': './gradlew assembleDebug', 'at': stamp(NOW)}),
        session(2, 'Server freeze check', 'idle', NOW - 30, cost=6.43, managed={'name': 'ai-claude-0000000b', 'attached': 0}, process=proc(102, 700)),
        session(3, 'Own tmux session', 'idle', NOW - 40, process=proc(555, 650, attach='pid-555')),
        session(4, 'Plain terminal session', 'idle', NOW - 50, process=proc(777, 600)),
        session(5, 'Second waiting one', 'idle', NOW - 55, managed={'name': 'ai-claude-0000000c', 'attached': 0}, process=proc(103, 500)),
    ]
    for n in range(10, 24):                          # 14 finished today: more than one day shows at first
        sessions.append(session(n, f'Today job {n}', cost=0.1 * n, updated=NOW - 120 * n))
    sessions.append(session(30, 'Very expensive one', cost=55.5, updated=NOW - 3000))
    sessions.append(session(31, 'Hidden noise', cost=0.01, updated=NOW - 3100, hidden=True))
    for s in sessions:
        s.update(state['meta'].get(s['id'], {}))
    return {'servers': [{'id': 'loc', 'name': 'gaiaserver', 'local': True, 'ok': True, 'host': 'gaiaserver', 'counts': {},
                         'tokens': {}, 'notes': [], 'roots': [], 'more': False, 'process_scan': True,
                         'launch': {'available': True, 'user': 'gaia', 'tools': {'claude': True, 'codex': True, 'agy': False},
                                    'send': True, 'adopt': True, 'attach_external': True},
                         'memory': {'total': 8 * GB, 'available': 3 * GB, 'swap_total': 4 * GB, 'swap_free': int(0.6 * GB), 'sessions': int(2.9 * GB)},
                         'booted': None, 'interrupted': 0, 'interrupted_dismissed': False}],
            'sessions': sessions, 'counts': {'running': 1, 'idle': 4, 'today': 20, 'total': 21, 'claude': 21, 'codex': 0, 'agy': 0},
            'limit': 200, 'more': False, 'multi': False, 'scanned_at': stamp(NOW),
            'tokens': {'today': 90_000_000, 'days': [{'day': TODAY, 'total': 90_000_000}], 'listed': {},
                       'history': {'days': [{'day': TODAY, 'total': 90_000_000, 'claude': 90_000_000, 'codex': 0, 'agy': 0,
                                             'fresh': 2_200_000, 'cost': 42.37, 'models': {'claude-opus-5-5': {'fresh': 2_000_000, 'cost': 40.0},
                                                                                           'claude-sonnet-5-5': {'fresh': 200_000, 'cost': 2.37}}}],
                                   'partial': [], 'capped': []}}}


state = {'posts': [], 'meta': {}}


def handle(route):
    req, url = route.request, route.request.url
    if req.method == 'GET' and re.search(r'/api/ai-sessions\?', url):
        return route.fulfill(status=200, content_type='application/json', body=json.dumps(listing()))
    if req.method == 'POST':
        body = json.loads(req.post_data or '{}')
        path = url.split('/api/ai-sessions/')[-1]
        state['posts'].append((path, body))
        if path == 'meta':
            for item in body['items']:
                m = state['meta'].setdefault(item['id'], {})
                if item.get('title'):
                    m['title'] = item['title']
                if 'hidden' in item:
                    m['hidden'] = bool(item['hidden'])
            return route.fulfill(status=200, content_type='application/json', body='{"saved": 1}')
        reply = {'send': {'sent': True}, 'stop': {'stopped': True},
                 'adopt': {'name': 'ai-claude-0000000f', 'tool': 'claude', 'server_id': 'loc', 'server_name': 'gaiaserver', 'adopted': 777},
                 'start': {'name': 'ai-claude-00000010', 'tool': 'claude', 'server_id': 'loc', 'server_name': 'gaiaserver'}}.get(path, {})
        return route.fulfill(status=200, content_type='application/json', body=json.dumps(reply))
    return route.continue_()


def posts(kind):
    return [b for p, b in state['posts'] if p == kind]


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        for width, height, mobile in ((1280, 900, False), (390, 844, True)):
            state.update(posts=[], meta={})
            ctx = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=mobile, has_touch=mobile, service_workers='block')
            for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
            page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/api/ai-sessions**', handle)
            page.add_init_script("window.__attached = []; Object.defineProperty(window, 'atsOpenAiTerminal', "
                                 "{ configurable: true, get: () => o => window.__attached.push(o), set: () => {} });"
                                 "try { localStorage.removeItem('ats.aiMeasure'); localStorage.setItem('ats.aiMetric', 'cost'); localStorage.removeItem('ats.aiSort'); } catch (_) {}")
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
            assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
            page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
            page.evaluate("document.querySelector('.nav-link[data-tab=ai]').click()")
            page.wait_for_selector('#aiActive .ai-row', timeout=15000)
            w = f'{width}px:'
            text = lambda sel: page.locator(sel).inner_text()

            # ── at a glance ──
            check(text('#aiTokToday').strip() == '90M' and '$42.37 at API prices' in text('#aiTokTodaySub'), f'{w} Today shows all tokens first, the cost under it')
            raw = lambda sel: page.locator(sel).text_content()
            check('Hidden noise' not in raw('#aiTop'), f'{w} a hidden session stays out of Top sessions')
            check(raw('#aiUsageSum').startswith('90M') and raw('#aiByH') == 'By tool', f'{w} usage shows all tokens by tool by default (an old saved "Cost" choice is ignored)')
            check(page.locator('#aiMetric .vw-seg-b').first.get_attribute('data-ai-metric') == 'total', f'{w} All tokens is the first choice')
            page.locator('[data-ai-metric="cost"]').click()
            check(raw('#aiUsageSum').startswith('$42.37') and raw('#aiByH') == 'By model', f'{w} Cost still shows dollars by model')
            check('Opus 5.5' in raw('#aiByTool') and 'Sonnet 5.5' in raw('#aiByTool'), f'{w} models are named, not ids')
            page.locator('[data-ai-metric="total"]').click()
            mem = page.locator('#aiMem')
            check(mem.is_visible() and '2.9 GB' in mem.inner_text() and 'Swap is 85% full' in mem.inner_text(), f'{w} memory card shows AI use and warns about swap')

            # ── open sessions ──
            row1 = page.locator('#aiActive .ai-row', has_text='Cadence APK build')
            check('Running ./gradlew assembleDebug' in row1.inner_text() and '720 MB' in row1.inner_text(), f'{w} a running session says what it is doing and its memory')
            check(page.locator('#aiActive .ai-row', has_text='Server freeze check').locator('.ai-reply').count() == 1, f'{w} a waiting kept session has a reply box')
            check(page.locator('#aiActive .ai-row', has_text='Own tmux session').locator('.ai-reply').count() == 1, f'{w} a waiting session in its own tmux can be answered too')
            plain = page.locator('#aiActive .ai-row', has_text='Plain terminal session')
            check(plain.locator('.ai-reply').count() == 0 and plain.locator('[data-ai-adopt]').count() == 1, f'{w} a plain-terminal session offers Move to ATS, no reply')
            check(page.locator('#aiActive .ai-folder').count() == 0 and page.locator('#aiActive .ai-branch').count() == 0, f'{w} the home folder and HEAD are not repeated on every row')
            if shots:
                page.screenshot(path=os.path.join(shots, f'usable-top-{width}.png'))

            # a reply survives refreshes while typing, then goes to the right session
            box = page.locator('#aiActive .ai-row', has_text='Server freeze check').locator('textarea')
            box.click(); box.type('Yes, build it with the inline reply')
            page.evaluate('fetchAiSessions(true)'); page.wait_for_timeout(700); page.evaluate('fetchAiSessions(true)'); page.wait_for_timeout(700)
            check(page.evaluate("document.activeElement && document.activeElement.value") == 'Yes, build it with the inline reply', f'{w} typing is not lost when the list refreshes')
            page.locator('#aiActive .ai-row', has_text='Server freeze check').locator('.ai-reply button').click()
            page.wait_for_function("document.querySelector('#aiActive .ai-row.replying textarea') !== null", timeout=5000)
            page.wait_for_timeout(300)
            check(posts('send')[-1:] == [{'server': 'loc', 'name': 'ai-claude-0000000b', 'text': 'Yes, build it with the inline reply'}], f'{w} Send types the reply into that session')
            other = page.locator('#aiActive .ai-row', has_text='Own tmux session').locator('textarea')
            other.fill('carry on')
            if not mobile:
                other.press('Enter')
            else:
                page.locator('#aiActive .ai-row', has_text='Own tmux session').locator('.ai-reply button').click()
            page.wait_for_timeout(500)
            check(posts('send')[-1]['name'] == 'pid-555', f'{w} a session in another tmux is answered by its pid')

            # open the one in its own tmux; move the plain-terminal one
            page.locator('#aiActive .ai-row', has_text='Own tmux session').locator('[data-ai-attach]').click()
            page.wait_for_function('window.__attached.length === 1')
            check(page.evaluate('window.__attached[0].name') == 'pid-555', f'{w} Open attaches to the tmux it already runs in')
            page.evaluate("document.querySelector('.nav-link[data-tab=ai]').click()"); page.wait_for_selector('#aiActive .ai-row')
            plain = page.locator('#aiActive .ai-row', has_text='Plain terminal session')
            plain.locator('[data-ai-adopt]').click()
            page.wait_for_selector('#mgConfirm[open]')
            check('ends it there' in text('#mgConfirm') and '20k tokens' in text('#mgConfirm'), f'{w} Move to ATS says it ends the original and what resuming costs')
            page.locator('#mgConfirmGo').click()
            page.wait_for_function('window.__attached.length === 2', timeout=8000)
            check(posts('adopt')[-1]['pid'] == 777 and page.evaluate('window.__attached[1].name') == 'ai-claude-0000000f', f'{w} and moves it, then opens the new session')
            page.evaluate("document.querySelector('.nav-link[data-tab=ai]').click()"); page.wait_for_selector('#aiActive .ai-row')

            # End waiting (two kept sessions are waiting)
            page.locator('#aiEndIdle').click()
            page.wait_for_selector('#mgConfirm[open]')
            page.locator('#mgConfirmGo').click()
            page.wait_for_timeout(800)
            check(sorted(b['name'] for b in posts('stop')) == ['ai-claude-0000000b', 'ai-claude-0000000c'], f'{w} End waiting ends both waiting kept sessions')

            # ── History ──
            today_rows = page.locator('#aiHistory .ai-list').first.locator('.ai-row')
            check(today_rows.count() == 10 and page.locator('[data-ai-expand]').count() >= 1, f'{w} a busy day shows 10 rows and "Show more"')
            day_total = page.locator('#aiHistory h3.ai-day .ai-day-cost').first
            check(day_total.text_content().endswith(' tokens') and (day_total.get_attribute('title') or '').startswith('$'), f'{w} each day shows its tokens, the cost on hover')
            page.locator('[data-ai-expand]').first.click()
            check(page.locator('#aiHistory .ai-list').first.locator('.ai-row').count() >= 14, f'{w} "Show more" shows the rest of the day')
            check(page.locator('#aiHistory .ai-row', has_text='Hidden noise').count() == 0 and ' '.join(text('[data-ai-show="hidden"]').split()) == 'Hidden 1', f'{w} hidden sessions are left out and counted')
            page.select_option('#aiSort', 'cost')
            check('Very expensive one' in page.locator('#aiHistory .ai-row').first.inner_text(), f'{w} Most expensive puts the costliest first')
            page.select_option('#aiSort', 'new')

            # ⋯ → Rename, Hide
            row = page.locator('#aiHistory .ai-row', has_text='Today job 10')
            row.locator('[data-ai-menu]').click()
            row.locator('[data-ai-rename]').click()
            page.wait_for_selector('#mgConfirm[open]')
            page.locator('#mgConfirm input[data-field="title"]').fill('Songs admin stats')
            page.locator('#mgConfirmGo').click()
            page.wait_for_selector('#aiHistory .ai-row:has-text("Songs admin stats")', timeout=5000)
            check(posts('meta')[-1]['items'] == [{'tool': 'claude', 'id': '00000010-aaaa-4bbb-8ccc-dddddddddddd', 'title': 'Songs admin stats'}], f'{w} Rename saves the name on the server')
            row = page.locator('#aiHistory .ai-row', has_text='Songs admin stats')
            row.locator('[data-ai-menu]').click(); row.locator('[data-ai-hide]').click()
            page.wait_for_function("!document.querySelector('#aiHistory').innerText.includes('Songs admin stats')", timeout=5000)
            check(posts('meta')[-1]['items'][0]['hidden'] is True and ' '.join(text('[data-ai-show="hidden"]').split()) == 'Hidden 2', f'{w} Hide moves it to Hidden')

            # Select several → Resume
            page.locator('#aiSelect').click()
            check(page.locator('#aiBulk').is_visible(), f'{w} Select shows the bar for selected sessions')
            page.locator('#aiHistory .ai-row', has_text='Today job 11').locator('.ai-hit').click()
            page.locator('#aiHistory .ai-row', has_text='Today job 12').locator('.ai-hit').click()
            check(text('#aiBulkN') == '2 selected' and text('#aiBulkResume') == 'Resume 2', f'{w} two picked, Resume 2')
            if shots:
                page.screenshot(path=os.path.join(shots, f'usable-select-{width}.png'))
            before = len(posts('start'))
            page.locator('#aiBulkResume').click()
            page.wait_for_selector('#mgConfirm[open]'); page.locator('#mgConfirmGo').click()
            page.wait_for_function(f"document.getElementById('aiBulk').hidden", timeout=8000)
            page.wait_for_timeout(500)
            check(len(posts('start')) == before + 2, f'{w} both selected sessions are resumed')

            # alerts: a session that stops working while you look elsewhere
            page.evaluate("""() => { window.__notes = []; aiNotify = (t, b) => window.__notes.push(t); aiAlert.on = true; aiAlert.seen = null; }""")
            page.evaluate("document.querySelector('.nav-link[data-tab=overview]').click()")
            page.evaluate("""() => {
                const d = JSON.parse(JSON.stringify(ai.data)); aiWatch(d);
                const s = d.sessions.find(x => x.title === 'Cadence APK build'); s.status = 'idle'; aiWatch(d);
                for (const k in aiAlert.pending) aiAlert.pending[k].at -= 5000; aiWatch(d);
            }""")
            check(page.evaluate('window.__notes') == ['Cadence APK build is waiting for you'], f'{w} an alert says a session is waiting for you')
            check(page.locator('#aiNotifyBtn').count() == 1, f'{w} alerts are turned on in Settings → Alerts')

            overflow = page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth')
            check(not overflow, f'{w} nothing overflows the page width')
            if mobile:
                page.evaluate("document.querySelector('.nav-link[data-tab=ai]').click()"); page.wait_for_selector('#aiActive .ai-row')
                small = page.evaluate("""[...document.querySelectorAll('#tab-ai .ai-reply button, #tab-ai .ai-acts .term-btn, #aiShow .vw-seg-b, #aiSelect, #aiSort select, #aiMetric .vw-seg-b')]
                    .filter(b => b.offsetParent).map(b => [b.textContent.trim(), Math.round(b.getBoundingClientRect().height)]).filter(([, h]) => h < 36)""")
                check(not small, f'{w} every new control is big enough to tap' + (f': {small}' if small else ''))
                if shots:
                    page.locator('#aiActive').screenshot(path=os.path.join(shots, f'usable-active-{width}.png'))
                    page.locator('.ai-history-block').screenshot(path=os.path.join(shots, f'usable-history-{width}.png'))
            check(not errors, f'{w} no page errors' + (f': {errors}' if errors else ''))
            ctx.close()
        browser.close()
finally:
    server.shutdown()

print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
