"""Where things are, in a real browser at PC, tablet and phone size: every page, every part of Settings and every tab of a service opens from the menus and
from the list that finds everything, old links still lead somewhere sensible, and nobody is shown what is not theirs.

    PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_layout.py     (BROWSER_EXECUTABLE may select Chromium)
    SHOTS=<folder> keeps pictures, with made-up servers and sites; LAYOUT_PICTURES=1 takes only those (also of an older Monitor)
"""
import json, os, re, sys, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from test_servers import ServersTests

fixture = ServersTests(methodName='test_all_host_reads_use_real_global_http_with_zero_local_calls'); fixture.setUp()
os.environ['ATS_ACCESS_PASSWORD'] = 'password'
import app as host
import security
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
SHOTS, ONLY_PICTURES = os.environ.get('SHOTS'), os.environ.get('LAYOUT_PICTURES')
PRIMARY = fixture.local['id']
NAMES = {fixture.local['id']: 'home', fixture.node['id']: 'pi'}
NOW = time.time()
results = []

# ── made-up answers ──
SITES = ['bakery', 'blog', 'book-club', 'camera-wall', 'chess', 'docs', 'garden', 'gym-log', 'hello', 'invoices', 'kitchen', 'library', 'maps', 'movies', 'news', 'notes', 'orders', 'paste', 'photos', 'poll',
         'quiz', 'recipes', 'radio', 'shop', 'status', 'tasks', 'trips', 'weather']
KINDS = ['python', 'python', 'node', 'static', 'docker', 'python', 'compose']
ago = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')
SERVICES = [{'name': n, 'status': 'inactive' if n == 'radio' else 'active', 'healthy': n != 'radio', 'runtime': KINDS[i % len(KINDS)], 'port': 8000 + i, 'domain': f'{n}.example.com', 'repo_url': f'https://github.com/example/{n}.git',
             'branch': 'main', 'workers': 2, 'max_memory_mb': 512, 'cpu_quota': 100, 'auto_update': i % 3 != 0, 'last_deploy': {'status': 'success', 'timestamp': ago(5 + i * 9), 'duration_seconds': 21}, 'can': None} for i, n in enumerate(SITES)]
OVERVIEW = dict(json.loads((Path(__file__).parent / 'answers' / 'servers.json').read_text())['current']['body'], cpu=12.4, load=[0.8, 0.9, 0.7], uptime='12d 4h', ram={'pct': 46.2, 'total': 15.6, 'used': 7.2}, smart=[], cores=4, tunnels=[{'name': 'home', 'active': True}],
                disks=[{'path': '/', 'pct': 41.0, 'total': 238.0, 'used': 97.6}, {'path': '/srv', 'pct': 78.3, 'total': 916.0, 'used': 717.0}], online=len(SITES) - 1, total=len(SITES),
                services=[{'name': s['name'], 'domain': s['domain'], 'port': s['port'], 'runtime': s['runtime'], 'state': s['status'], 'status': 'online' if s['status'] == 'active' else 'offline'} for s in SERVICES])
HOST = {'main_domain': 'example.com', 'domains': ['example.com', 'example.org'], 'storage_root': '/srv/ats', 'service_user': 'ats', 'ats_home': '/opt/ats', 'cloudflare_config': '/etc/cloudflared/config.yml', 'cloudflared_service': 'cloudflared',
        'defaults': {'runtime': 'python', 'branch': 'main', 'workers': 2, 'max_memory_mb': 512, 'cpu_quota': 100, 'container_port': 8080}, 'gdrive': {'remote': 'gdrive:ats', 'retention_days': 14}}
TOOLS = {n: {'ok': True, 'version': v} for n, v in (('git', '2.43.0'), ('cloudflared', '2026.11.1'), ('node', '22.11.0'), ('rclone', '1.68.2'), ('docker-compose', '2.30.3'), ('docker', '27.3.1'))}


def manage(path):
    if path == '/services': return {'services': SERVICES}
    if path == '/jobs': return {'jobs': []}
    if path == '/settings': return HOST
    if path == '/dependencies': return {'dependencies': dict(TOOLS, docker_access={'ok': True}), 'docker': {'available': True, 'access': True, 'version': '27.3.1'}}
    m = re.fullmatch(r'/services/([^/?]+)', path)
    if m:
        s = next((s for s in SERVICES if s['name'] == m[1]), None)
        return s and dict(s, path='/srv/ats/' + s['name'], created_at=ago(900), env={}, git={'commit': 'a1b2c3d', 'subject': 'Bigger buttons'}, cloudflare={'route_present': True, 'correct': True}, backups={'count': 3, 'last': ago(20)}, database={}, defaults=HOST['defaults'],
                          limits={'workers': [1, 16], 'max_memory_mb': [64, 8192], 'cpu_quota': [5, 400]}, unit='[Unit]\nDescription=' + s['name'])
    return None


def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)


def answers(page):
    def servers(route):
        data = route.fetch().json()
        for s in data.get('servers', []): s['name'] = NAMES.get(s['id'], s['name'])
        if route.request.url.endswith('/api/fleet'):
            for s in data['servers']:
                s.update(status='up', error=None, outdated=s['id'] != PRIMARY, metrics={'cpu': 12.4 if s['id'] == PRIMARY else 31.0, 'memory': 46.2 if s['id'] == PRIMARY else 58.4, 'disk': 78.3 if s['id'] == PRIMARY else 35.1, 'cpu_temp': 51, 'uptime': 1050000, 'ats': 'v1.0.0', 'failed': [], 'alerts': []})
            data['watcher'] = {'last_run': time.time() - 20, 'stale': False}
        route.fulfill(json=data)

    def managed(route):
        data = manage(route.request.url.split('/api/manage', 1)[1].split('?')[0]) if route.request.method == 'GET' else None
        route.fulfill(json={'ok': True, 'data': data}) if data else route.fulfill(status=422, json={'ok': False, 'code': 'unsupported', 'error': 'Not part of this test'})
    page.route(re.compile(r'/api/(servers|fleet)$'), lambda r: servers(r) if r.request.method == 'GET' else r.continue_())
    page.route('**/api/manage/**', managed)
    page.route(re.compile(r'/api/(overview|host)$'), lambda r: r.fulfill(json=OVERVIEW))
    page.route('**/api/stats', lambda r: r.fulfill(json={'global': {'total_deployments': 212, 'deployment_success_rate': 97, 'total_backups': 340}, 'services': [
        {'name': s['name'], 'live': True, 'sampled_at': ago(0), 'trend': [1, 2], 'current_metrics': {'cpu': 3 + i % 9, 'ram_mb': 60 + i * 11}} for i, s in enumerate(SERVICES)]}))


def signed_in(browser, width, height, username='', password='password'):
    phone = width < 500
    ctx = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block', is_mobile=phone, has_touch=phone, color_scheme='dark')
    for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
    assert ctx.request.post(origin + '/login', form={'username': username, 'password': password, 'csrf_token': csrf}).ok
    page = ctx.new_page(); page.set_default_timeout(10000); errors = []; page.on('pageerror', lambda e: errors.append(str(e)[:200])); answers(page)
    page.add_init_script(f"if (location.protocol === 'http:') localStorage.setItem('ats.activeServer', '{PRIMARY}')")
    return ctx, page, errors


def start(page, where=''):
    page.goto('about:blank'); page.goto(origin + '/' + where); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(900)


def pictures(browser):
    for width, height in ((1440, 900), (390, 844)):
        ctx, page, _ = signed_in(browser, width, height)

        def shot(name, full=False):
            page.wait_for_timeout(700); page.screenshot(path=f'{SHOTS}/{name}-{"pc" if width > 500 else "phone"}.png', full_page=full)
        start(page); page.wait_for_selector('#ov-services .vw-row'); shot('1-overview')
        page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_selector('.mg-row'); shot('2-services')
        page.evaluate("openPanel('shop')"); page.wait_for_selector('#mgLive'); page.evaluate("document.querySelector('.mg-ptabs').scrollIntoView()"); shot('3-service'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
        if page.locator('#finder').count():
            page.locator('[data-find]:visible').click(); shot('4-find-anything')
            page.fill('#fdInput', 'key'); shot('5-find-a-word'); page.locator('#fdClose').click()
        page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.evaluate('scrollTo(0, 0)'); shot('6-settings')
        for n, section in enumerate(('servers', 'alerts', 'backups', 'integrations', 'general'), 7):
            if page.locator(f'#st-nav-{section}').count():
                page.evaluate(f"document.querySelector('.nav-link[data-tab=settings]').click(); document.querySelector('#st-nav-{section}').click(); scrollTo(0, 0)"); page.wait_for_timeout(900); shot(f'{n}-settings-{section}', True)
        ctx.close()


OLD = {n: n for n in ('general', 'servers', 'balance', 'move', 'integrations', 'account', 'devices', 'ai', 'people', 'api', 'appearance')} | {'security': 'devices', 'app': 'appearance'}          # every link there ever was, and the part it opens
NOW_IN = {'fleetAlerts': 'alerts', 'outsideCheck': 'alerts', 'aiNotifyCard': 'alerts', 'intBk': 'backups', 'bvTests': 'backups', 'bvUploads': 'backups', 'bvKeys': 'backups', 'fleetBackup': 'backups', 'intPushes': 'integrations', 'intGitForm': 'integrations',
          'intCf': 'integrations', 'fleetOverview': 'servers', 'serverList': 'servers', 'versionsBox': 'servers', 'joinForm': 'servers', 'pairCode': 'servers', 'stSoon': 'general', 'stHostTools': 'general', 'stHostOverview': 'general', 'lbForm': 'balance', 'lcForm': 'copies',
          'mvForm': 'move', 'stPwForm': 'account', 'stDevices': 'devices', 'pwaCard': 'appearance', 'stAudit': 'devices', 'intGithub': 'integrations', 'intUse': 'integrations', 'intTunnel': 'integrations', 'bkHere': 'backups', 'themeDropdown': 'appearance'}
TAB = "document.querySelector('.tabcontent.active').id.slice(4)"
SECTION = "[...document.querySelectorAll('.st-panel')].filter(p => p.offsetParent).map(p => p.id.slice(3)).join()"


def everything(browser, width, height):
    ctx, page, errors = signed_in(browser, width, height)
    small, phone, say = width <= 1200, width <= 900, lambda ok, label: check(ok, f'{width}px: {label}')
    fits = lambda: page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    start(page)
    # the pages, each from what is on the screen
    pages = page.evaluate("[...document.querySelectorAll('.nav-links .nav-link')].map(b => b.dataset.tab)")
    say(pages == ['overview', 'manage', 'ai', 'terminal', 'activity', 'databases', 'docker', 'settings'], f'the pages, in their order {pages}')
    heads = page.locator('.nav-group').all_text_contents(); say(heads == ['Main', 'Manage'], f'in two groups {heads}')
    wrong = []
    for tab in pages:
        if not phone: page.locator(f'.nav-link[data-tab={tab}]').click()
        elif page.locator(f'.tb-btn[data-tab={tab}]').count() and page.locator(f'.tb-btn[data-tab={tab}]').is_visible(): page.locator(f'.tb-btn[data-tab={tab}]').click()
        else: page.locator('#tbMore').click(); page.locator('#finder .fd-tile', has_text=page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').firstChild.textContent")).click()
        page.wait_for_timeout(250)
        if page.evaluate(TAB) != tab or not fits(): wrong.append(tab)
        if phone and not page.locator('.tabbar .active:visible').count() == 1: wrong.append(tab + ' is not marked')
    say(not wrong, f'every page opens from the menu and fits the screen {wrong}')
    if phone: say(page.locator('.tabbar .tb-btn:visible').count() == 5, 'five buttons at the bottom')

    # each figure once, and what is opened for on the first screen
    page.evaluate("document.querySelector('.nav-link[data-tab=overview]').click(); scrollTo(0, 0)"); page.wait_for_timeout(700)
    first = page.evaluate("document.querySelector('#ov-services .vw-row').getBoundingClientRect().top"); room = page.evaluate("document.querySelector('.tabbar').offsetParent === null && getComputedStyle(document.querySelector('.tabbar')).display === 'none' ? innerHeight : document.querySelector('.tabbar').getBoundingClientRect().top")
    say(first < room, f'the first service is on the first screen of the Overview ({first:.0f} of {room:.0f})')
    say(page.evaluate("document.getElementById('ovDisks').innerText").count('%') == len(OVERVIEW['disks']) and page.locator('#ovNet li').count() == 3, 'the Overview has every disk, and Internet, DNS and the tunnel')
    if phone:
        say(page.evaluate("document.querySelector('.site-header').getBoundingClientRect().height") <= 64, 'one row at the top')
        for tab, button, inside in (('manage', '[data-folds=mgFilters]', '#mgRuntime'), ('activity', '[data-folds=flFilters]', '#flWho')):
            page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click()"); page.wait_for_timeout(300)
            closed = page.locator(inside).is_visible(); page.locator(button).click(); opened = page.locator(inside).is_visible()
            page.locator(inside).select_option(index=1); page.wait_for_timeout(100); count = page.locator(button).inner_text().split(); page.locator(inside).select_option(index=0); page.locator(button).click()
            say(not closed and opened and count[-1] == '1' and not page.locator(inside).is_visible(), f'the filters of {tab} fold, and say how many are set {count}')
        page.locator('#tab-activity .tabs-more').click(); page.locator('#actTabs [data-act-pane=tables]').click(); page.wait_for_timeout(200)
        say(page.locator('#act-tables').is_visible() and page.locator('#actTabs [data-act-pane=tables]').is_visible() and not page.locator('#actTabs [data-act-pane=seclog]').is_visible(), 'a tab behind More opens, and stays in sight')
        page.evaluate("document.querySelector('.nav-link[data-tab=terminal]').click()"); page.wait_for_timeout(400)
        row = page.evaluate("document.querySelector('.term-toolbar').getBoundingClientRect().height"); page.locator('#term-more-btn').click()
        say(row <= 64 and page.locator('#term-font-up').is_visible() and page.locator('#term-reconnect-btn').is_visible(), f'the terminal has one row of buttons, the rest behind the last one ({row:.0f}px)')
        page.locator('#term-more-btn').click()

    # Settings: every section from its list, and back
    wrong = []
    sections = page.evaluate("[...document.querySelectorAll('#tab-settings [data-settings]')].map(b => b.dataset.settings)")
    say(sorted(sections) == sorted({*OLD.values(), 'alerts', 'backups', 'copies'}), 'every section there is, each once')
    page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()")
    for name in sections:
        part = page.locator(f'#st-nav-{name}').get_attribute('data-of')          # one of several on a page: that page first, then the bar on it
        if part: page.locator(f'#st-page-{part}').click()
        page.locator(f'#st-nav-{name}').click(); page.wait_for_timeout(200)
        if page.evaluate(SECTION) != name or not fits() or not page.url.endswith('#settings/' + name): wrong.append(name)
        if small:
            page.locator('#stBack').click(); page.wait_for_timeout(150)
            if page.evaluate(SECTION) or not page.locator('#stNavList').is_visible(): wrong.append(name + ', back')
        elif not page.locator('#stNavList').is_visible(): wrong.append(name + ', the list')
    say(not wrong, f'every section opens from the list{" and All settings returns" if small else ""} {wrong}')
    if small:
        page.locator('#st-nav-alerts').click(); page.go_back(); page.wait_for_timeout(300)
        say(page.locator('#stNavList').is_visible() and page.evaluate(TAB) == 'settings', "the phone's own Back returns to the list")
        page.locator('#st-nav-alerts').click(); page.reload(); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(900)
        say(page.evaluate(SECTION) == 'alerts', 'a section stays open when the page is loaded again'); page.locator('#stBack').click(); page.wait_for_timeout(300)
        say(page.locator('#stNavList').is_visible(), 'and its way back still works')
        page.reload(); page.wait_for_selector('#activeServer:not([disabled])'); page.wait_for_timeout(900)
        say(page.evaluate(TAB) == 'settings' and page.locator('#stNavList').is_visible() and not page.evaluate(SECTION), 'the list stays a list, too')

    # nothing is gone, nothing is there twice, and everything is where the list says
    lost = {i: page.evaluate("i => [...document.querySelectorAll('[id=\"' + i + '\"]')].map(e => e.closest('.st-panel')?.id).join()", i) for i, s in NOW_IN.items()}
    lost = {i: got for i, got in lost.items() if got != 'st-' + NOW_IN[i]}
    say(not lost, f'every part of Settings is there once, in its section {lost}')
    say(page.evaluate("new Set([...document.querySelectorAll('[id]')].map(e => e.id)).size === document.querySelectorAll('[id]').length"), 'no id is used twice')
    wrong = []
    for name, now in OLD.items():
        start(page, '#settings/' + name)
        if page.evaluate(SECTION) != now: wrong.append((name, page.evaluate(SECTION)))
    say(not wrong, f'every old link opens its section {wrong}')
    # parts that belong together are one page with a bar to switch between them
    for first, others in (('move', ['balance', 'copies']), ('people', ['ai', 'api']), ('account', ['devices'])):
        start(page, '#settings/' + first)
        bar = page.evaluate("[...document.querySelectorAll('#stBar [data-settings]')].filter(b => b.offsetParent).map(b => b.dataset.settings)")
        for other in others: page.locator(f'#stBar [data-settings={other}]').click(); page.wait_for_timeout(150); bar.append(page.evaluate(SECTION))
        say(bar == [first, *others, *others] and page.locator('#stBar [aria-pressed=true], #stBar .active').count() == 1, f'{first} shares its page with {others} {bar}')
    start(page, '#settings/alerts'); page.fill('#fleetAlerts [name="thresholds.disk"]', '88'); page.evaluate("document.querySelector('#st-nav-alerts').click()"); page.wait_for_timeout(700)
    say(page.input_value('#fleetAlerts [name="thresholds.disk"]') == '88', 'what is being typed on Alerts stays when the page is read again')
    page.locator('#fleetAlerts button[type=submit]').click(); page.wait_for_function("document.querySelector('#stMessage').textContent.includes('Alert settings')")
    say(page.locator('#stMessage').is_visible(), 'what an action on Alerts came to is seen there')

    # find anything
    start(page); page.evaluate("document.querySelector('.nav-link[data-tab=overview]').click()")          # on Settings, / is for its own list
    if phone: page.locator('#tbMore').click()
    else: page.keyboard.press('/')
    say(page.locator('#finder').is_visible() and (page.evaluate("document.activeElement.id") == 'fdInput') == (not phone), 'the list opens, and on a phone without the keyboard')
    page.keyboard.press('Escape'); say(not page.locator('#finder').is_visible(), 'and closes')
    if not phone:
        page.locator('.nav-link[data-tab=manage]').click(); page.locator('#mgSearch').click(); page.keyboard.type('a/b')
        say(page.input_value('#mgSearch') == 'a/b' and not page.locator('#finder').is_visible(), 'a / typed into a box stays there')
        page.keyboard.press('Control+k'); say(page.locator('#finder').is_visible(), 'Ctrl+K opens it from anywhere'); page.keyboard.press('Escape')
    find = lambda: (page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())"), page.locator('[data-find]:visible').click())

    def go(words):
        find(); page.fill('#fdInput', words); page.keyboard.press('Enter'); page.wait_for_timeout(700)
    inside = page.evaluate("fetch('/static/js/layout.js').then(r => r.text()).then(t => t.match(/INSIDE = \\[([\\s\\S]*?)\\n    \\];/)[1])")
    wrong = []
    for title, section, card in re.findall(r"\['(.+?)', '(\w+)', '(\w+)'", inside):
        if not page.locator('#' + card).count(): continue
        go(title)
        if page.evaluate(SECTION) != section or page.evaluate("i => document.getElementById(i).closest('.st-panel').id", card) != 'st-' + section: wrong.append(title)
    say(not wrong, f'everything inside Settings is found by its name {wrong}')
    for words, tab, more in (('recovery', 'settings', lambda: page.evaluate(SECTION) == 'backups'), ('raw tables', 'activity', lambda: page.locator('#act-tables').is_visible()), ('volumes', 'docker', lambda: page.locator('#dk-volumes').is_visible()),
                             ('photos', 'manage', lambda: page.locator('#mgPanelTitle').inner_text() == 'photos'), ('deploy a', 'manage', lambda: page.locator('#mgDeploy').is_visible()), ('new ai', 'ai', lambda: page.locator('#aiNewDialog').is_visible())):
        go(words); say(page.evaluate(TAB) == tab and more(), f'"{words}" leads there')
    find(); page.fill('#fdInput', 'zzzz'); say('Nothing matches' in page.locator('#finder').inner_text(), 'and says when there is nothing'); page.keyboard.press('Escape')
    find(); heads = page.locator('#finder section h2').all_text_contents(); say('Actions' in heads, f'what can be started is under Actions {heads}'); page.keyboard.press('Escape')
    heads = page.locator('#stNavList .st-group-title').all_text_contents()
    say(heads == ['Your servers', 'People and devices'], f'the groups of the settings {heads}')

    # a service
    start(page); page.evaluate("openPanel('shop')"); page.wait_for_selector('#mgLive')
    tabs = page.evaluate("[...document.querySelectorAll('#mgPTabs .mg-ptab')].map(b => b.dataset.tab)")
    say(tabs == ['overview', 'logs', 'visits', 'config', 'hook', 'private', 'jobs', 'operations', 'backups', 'tests'], f'the tabs of a service, in their groups {tabs}')
    heads = page.locator('#mgPTabs .mg-ptab-group').all_text_contents(); say(heads == ['Status', 'Set up', 'Versions'], f'named by what is in them {heads}')
    wrong = []
    for t in tabs:
        if not page.locator(f'#mgt-{t}').is_visible(): page.locator('#mgPanel .tabs-more').click()
        page.locator(f'#mgt-{t}').click(); page.wait_for_timeout(120)
        if phone and (page.locator('#mgPTabs .mg-ptab:visible').count() > 3 or not page.locator(f'#mgt-{t}').is_visible()): wrong.append(t + ', the row of tabs')
        if not page.locator(f'#mgp-{t}').is_visible(): wrong.append(t)
    say(not wrong, f'and each opens {wrong}')
    for w in ((width, 320) if phone else (width,)):          # the smallest phone too
        page.set_viewport_size({'width': w, 'height': height}); page.wait_for_timeout(150)
        acts = page.evaluate("[...document.querySelectorAll('#mgActs > *')].map(b => { const r = b.getBoundingClientRect(); return [Math.round(r.top), r.left >= 0 && r.right <= innerWidth && b.scrollWidth <= b.clientWidth + 1]; })")
        say(len({top for top, _ in acts}) == 1 and all(ok for _, ok in acts), f'its buttons are one row at {w}, none cut {acts}')
    page.set_viewport_size({'width': width, 'height': height})
    page.locator('#mgActs .mg-more > summary').click(); say(page.locator('#mgActs [data-pa=redeploy]').is_visible() and page.locator('#mgActs [data-pa=delete]').is_visible(), 'changing its source and deleting it are behind More')
    say(not errors, f'no script errors {errors}'); ctx.close()


def in_the_app(browser):
    """The Android app: its two screens are in the list, and the page tells it so. An app that is older than this hears nothing."""
    ctx, page, errors = signed_in(browser, 390, 844)
    page.add_init_script("window.said = []; window.ATSApp = { saveFile() {}, hasMenu() { said.push('menu'); }, open(screen) { said.push(screen); } }")
    start(page); page.locator('#tbMore').click()
    for title, screen in (('App settings', 'settings'), ('Servers', 'servers')):
        if not page.locator('#finder').is_visible(): page.locator('#tbMore').click()
        page.locator('#finder section[aria-label="This app"] .fd-row', has_text=title).click(); check(page.evaluate('said').pop() == screen, f'in the app: {title} opens from More')
    check(page.evaluate('said')[0] == 'menu' and not errors, f'and the page says that it has them {errors}'); ctx.close()
    ctx, page, errors = signed_in(browser, 390, 844)
    page.add_init_script("window.ATSApp = { saveFile() {} }"); start(page); page.locator('#tbMore').click()
    check(not page.locator('#finder section[aria-label="This app"]').count() and not errors, f'an older app keeps its own bar {errors}'); ctx.close()


def someone_else(browser):
    """An account that may see and restart one service: no more of it is in the new menus than in the old ones."""
    ctx, page, _ = signed_in(browser, 1440, 900)
    csrf = ctx.request.get(origin + '/api/settings').json()['csrf_token']
    made = ctx.request.post(origin + '/api/accounts', headers={'X-CSRF-Token': csrf, 'Origin': origin}, data={'password': 'password', 'username': 'maya', 'role': 'user', 'new_password': 'maya-password',
                            'grants': [{'server': '*', 'kind': 'service', 'name': 'shop', 'perms': ['read', 'control']}]})
    assert made.ok, made.text(); ctx.close()
    with host.app.app_context(), security.database() as db: db.execute('UPDATE accounts SET must_change=0')
    for width, height in ((1440, 900), (390, 844)):
        ctx, page, errors = signed_in(browser, width, height, 'maya', 'maya-password')
        phone, say = width < 500, lambda ok, label: check(ok, f'{width}px, a limited account: {label}')
        refused = []; page.on('response', lambda r: refused.append(r.url.split(origin)[-1]) if r.status == 403 else None)
        start(page)
        shown = page.evaluate("s => [...document.querySelectorAll(s)].filter(b => b.offsetParent).map(b => b.dataset.tab)", '.tabbar .tb-btn' if phone else '.nav-links .nav-link')
        say(shown == ['overview', 'manage', 'activity', 'databases'] + ([] if phone else ['settings']), f'its pages and no others {shown}')
        page.evaluate("document.querySelector('.nav-link[data-tab=settings]').click()"); page.wait_for_timeout(500)
        mine = page.evaluate("[...document.querySelectorAll('#stNavList .term-btn')].filter(b => b.offsetParent).map(b => b.firstElementChild.textContent)")
        say(mine == ['Access', 'Your account', 'This device'], f'its settings and no others {mine}')
        say(page.evaluate("[...document.querySelectorAll('#stNavList .st-group')].filter(g => g.offsetParent).every(g => [...g.querySelectorAll('.term-btn')].some(b => b.offsetParent))"), 'no empty group')
        say(page.evaluate(SECTION) == ('' if phone else 'account'), 'it starts at its own account, not at a page that is not for it')
        for name in ('servers', 'alerts', 'backups', 'people'):
            start(page, '#settings/' + name)
            say(page.evaluate(SECTION) in ('', 'account'), f'a link to {name} does not open it')
        known = page.evaluate("(() => { document.querySelector('[data-find]').click(); const i = document.getElementById('fdInput'), seen = new Set(); for (const c of 'abcdefghijklmnopqrstuvwxyz') { i.value = c; i.dispatchEvent(new Event('input')); document.querySelectorAll('#fdList button').forEach(b => seen.add(b.querySelector('b').textContent)); } return [...seen].sort(); })()")
        bad = [k for k in known if k in ('Docker', 'Terminal', 'AI Sessions', 'Servers', 'This server', 'Alerts', 'Backups', 'Git & DNS', 'People', 'AI access', 'Move a site', 'Load balancing', 'Recovery keys', 'Raw tables', 'Audit trail', 'New AI session', 'Deploy a service', 'New database', 'Add a server', 'Containers', 'Cloudflare tunnels')]
        say('Overview' in known and bad in ([], ['Alerts']), f'and the list that finds everything holds only those {known}')          # Alerts: the tab of Activity, which everyone has
        say(not refused, f'the pages ask for nothing that is refused {refused}'); say(not errors, f'no script errors {errors}'); ctx.close()


try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        if SHOTS: pictures(browser)
        if not ONLY_PICTURES:
            for size in ((1440, 900), (1024, 768), (390, 844)): everything(browser, *size)
            someone_else(browser); in_the_app(browser)
        browser.close()
finally:
    server.shutdown(); fixture.doCleanups()
if not ONLY_PICTURES:
    print('ALL PASSED' if results and all(results) else f'{results.count(False)} CHECK(S) FAILED')
    sys.exit(0 if results and all(results) else 1)
