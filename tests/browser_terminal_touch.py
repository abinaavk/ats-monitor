"""Terminal on a phone: a swipe scrolls what the program shows, also when the browser could pan something itself.

Claude Code and tmux turn on the mouse, so a swipe has to reach them as wheel codes (termTouchScroll). Without
`touch-action: none` on #terminal-container, Chrome takes the swipe as its own scroll after the first move and from then on
reports a frozen finger position: no wheel codes are sent and a phone only ever shows the last screenful of an AI session.

PYTHONPATH=<deps>:.:../ats:tests python3 tests/browser_terminal_touch.py     (BROWSER_EXECUTABLE may select Chromium)
Runs against a temporary ATS home only. Exit status: 0 all pass, 1 a case failed.
"""
import os, re, shlex, sqlite3, sys, tempfile, threading
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix='ats-term-touch-'))
sqlite3.connect(home / 'ats.db').executescript('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT, port INTEGER, domain TEXT, runtime TEXT);')
os.environ.update(ATS_HOME=str(home), ATS_SECURITY_DB=str(home / 'security.sqlite3'), ATS_COOKIE_SECURE='false', ATS_ACCESS_PASSWORD='password',
                  ATS_CLUSTER_DB=str(home / 'cluster.sqlite3'), ATS_MONITOR_JOBS_DIR=str(home / 'jobs'),
                  ATS_CLI=shlex.join([sys.executable, '-c', 'import sys; print(\'{"t":"result","ok":true,"data":{}}\')']))
sys.path.append(os.environ.get('ATS_MODULE_DIR', str(Path(__file__).resolve().parents[2] / 'ats')))
import ats_cluster
ats_cluster.Store(os.environ['ATS_CLUSTER_DB']).configure('local', 'term-touch-test', webhook='hooks.example.com')
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
import app as host
host.DB_FILE = str(home / 'ats.db')
server = make_server('127.0.0.1', 0, host.app, threaded=True); threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)
results = []

def check(ok, label):
    results.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + label, flush=True)

# What a session looks like from the browser: tmux in the alternate screen with SGR mouse reporting on.
MOUSE_ON = r"'\x1b[?1049h\x1b[?1000h\x1b[?1002h\x1b[?1006h' + 'claude output\r\n'.repeat(60)"
PLAIN = r"'\x1b[?1006l\x1b[?1002l\x1b[?1000l\x1b[?1049l' + 'shell line\r\n'.repeat(400)"

try:
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        if os.environ.get('BROWSER_EXECUTABLE'): options['executable_path'] = os.environ['BROWSER_EXECUTABLE']
        browser = p.chromium.launch(**options)
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block')
        for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**'): ctx.route(pattern, lambda r: r.abort())
        page = ctx.new_page(); errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', ctx.request.get(origin + '/login').text())[1]
        assert ctx.request.post(origin + '/login', form={'password': 'password', 'csrf_token': csrf}).ok
        page.goto(origin); page.wait_for_selector('#activeServer:not([disabled])')
        page.evaluate("document.querySelector('.nav-link[data-tab=terminal]').click()")
        page.wait_for_function('typeof term !== "undefined" && term !== null')
        # The test server has no socket: record what would be sent, hide the "disconnected" overlay, and give the browser
        # something it could pan, which is the condition under which phones lost every swipe.
        page.evaluate("""() => {
            window.sentInput = []; window.termSend = s => sentInput.push(s);
            for (const o of document.querySelectorAll('.term-overlay')) o.hidden = true;
            document.body.style.paddingBottom = '2000px';
        }""")
        check(page.evaluate("getComputedStyle(document.getElementById('terminal-container')).touchAction") == 'none',
              'the terminal keeps swipes from the browser (touch-action: none)')
        cdp = ctx.new_cdp_session(page)
        box = page.locator('#terminal-container').bounding_box()
        x, top, bottom = box['x'] + box['width'] / 2, box['y'] + box['height'] * 0.2, box['y'] + box['height'] * 0.8

        def swipe(y0, y1, steps=25):
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y0}]})
            for i in range(1, steps + 1):
                cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x, 'y': y0 + (y1 - y0) * i / steps}]})
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
            page.wait_for_timeout(300)

        page.evaluate(f'new Promise(r => term.write({MOUSE_ON}, r))')
        scroll_before = page.evaluate('scrollY')
        swipe(top, bottom)                                       # finger moves down: read further back
        sent = page.evaluate('sentInput.join("")')
        check(sent.count('\x1b[<64;') >= 10 and '\x1b[<65;' not in sent,
              f'AI session (mouse on): a downward swipe sends wheel-up codes ({sent.count(chr(27) + "[<64;")} sent)')
        page.evaluate('sentInput.length = 0')
        swipe(bottom, top)
        sent = page.evaluate('sentInput.join("")')
        check(sent.count('\x1b[<65;') >= 10 and '\x1b[<64;' not in sent,
              f'AI session (mouse on): an upward swipe sends wheel-down codes ({sent.count(chr(27) + "[<65;")} sent)')
        check(page.evaluate('scrollY') == scroll_before, 'the page itself does not scroll under the swipe')

        page.evaluate(f'new Promise(r => term.write({PLAIN}, r))')
        page.evaluate('sentInput.length = 0; term.scrollToBottom()')
        bottom_line = page.evaluate('term.buffer.active.viewportY')
        swipe(top, bottom)
        moved = bottom_line - page.evaluate('term.buffer.active.viewportY')
        check(moved >= 10 and not page.evaluate('sentInput.length'), f'plain shell (mouse off): the swipe moves xterm\'s own scrollback ({moved} lines)')
        check(not errors, f'no script error ({errors[:1]})')
        ctx.close()
        browser.close()
finally:
    server.shutdown()
print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
