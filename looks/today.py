# Every page and every part of Settings as it is today, with the made-up answers of tests/browser_layout.py.
import pathlib
src = pathlib.Path('tests/browser_layout.py').read_text().split('\ntry:\n    with sync_playwright')[0].replace("Path(__file__).parent", "Path('tests')")
src = src.replace("for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())", 'pass')
exec(compile(src, 'layout', 'exec'))
SHOTS = os.environ['SHOTS']
try:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=['--no-sandbox'])
        for w, h in ((1440, 900), (390, 844)):
            k = 'pc' if w > 500 else 'phone'
            c = b.new_context(viewport={'width': w, 'height': h}); g = c.new_page(); g.goto(origin + '/login'); g.wait_for_timeout(500); g.screenshot(path=f'{SHOTS}/login-{k}.png'); c.close()
            ctx, page, _ = signed_in(b, w, h)
            start(page)
            for tab in ('overview', 'manage', 'ai', 'terminal', 'activity', 'databases', 'docker'):
                page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click(); scrollTo(0,0)"); page.wait_for_timeout(1200); page.screenshot(path=f'{SHOTS}/page-{tab}-{k}.png', full_page=True)
            page.evaluate("openPanel('shop')"); page.wait_for_timeout(900)
            for t in ('overview', 'logs', 'visits', 'config', 'deploys', 'backups', 'hook', 'private', 'jobs', 'tests'):
                try: page.evaluate(f"document.querySelector('#mgPanel [data-tab={t}]').click()"); page.wait_for_timeout(500); page.screenshot(path=f'{SHOTS}/service-{t}-{k}.png')
                except Exception as e: print(t, str(e)[:80])
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
            page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click(); document.getElementById('mgDeployBtn').click()"); page.wait_for_timeout(900); page.screenshot(path=f'{SHOTS}/deploy-{k}.png'); page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
            for s in OLD + ['alerts', 'backups']:
                page.evaluate(f"document.querySelector('.nav-link[data-tab=settings]').click(); document.querySelector('#st-nav-{s}').click(); scrollTo(0,0)"); page.wait_for_timeout(700); page.screenshot(path=f'{SHOTS}/settings-{s}-{k}.png', full_page=True)
            page.evaluate("localStorage.setItem('theme','light')"); start(page); page.screenshot(path=f'{SHOTS}/light-overview-{k}.png'); ctx.close()
        b.close()
finally:
    server.shutdown(); fixture.doCleanups()
