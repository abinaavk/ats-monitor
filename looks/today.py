# Every page, every tab of a service and every part of Settings, with the made-up answers of tests/browser_layout.py (that of the newest branch, so that
# before and after show the same servers and sites).
import pathlib
src = pathlib.Path('tests/browser_layout.py').read_text().split('\ntry:\n    with sync_playwright')[0].replace("Path(__file__).parent", "Path('tests')")
src = src.replace("for pattern in ('https://fonts.googleapis.com/**', 'https://fonts.gstatic.com/**', 'https://cdn.jsdelivr.net/**'): ctx.route(pattern, lambda r: r.abort())", 'pass')
exec(compile(src, 'layout', 'exec'))
SHOTS = os.environ['SHOTS']
FACTS = '''() => { const r = e => e && e.getBoundingClientRect(); const first = s => { const b = r([...document.querySelectorAll(s)].find(e => e.offsetParent)); return b ? Math.round(b.top) : null; };
  const over = [...document.querySelectorAll('body *')].filter(e => e.offsetParent && r(e).right > innerWidth + 1 && !e.closest('.dk-chips,.vw-chips,.mg-tablewrap,.vw-tablewrap,pre,.xterm,.term-keys,.vw-tabs')).slice(0, 4).map(e => e.tagName + '.' + e.className);
  return {wide: document.documentElement.scrollWidth - innerWidth, high: document.documentElement.scrollHeight, row: first('#ov-services .vw-row, .mg-row'), over}; }'''
try:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=['--no-sandbox'])
        for w, h in ((1440, 900), (390, 844)):
            k = 'pc' if w > 500 else 'phone'
            ctx, page, errors = signed_in(b, w, h)
            def shot(name, full=False):
                page.screenshot(path=f'{SHOTS}/{name}-{k}.png', full_page=full); print(k, name, page.evaluate(FACTS), flush=True)
            start(page)
            for tab in ('overview', 'manage', 'ai', 'terminal', 'activity', 'databases', 'docker'):
                page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click(); scrollTo(0,0)"); page.wait_for_timeout(1200); shot('page-' + tab, True)
            page.evaluate("openPanel('shop')"); page.wait_for_timeout(900)
            for t in ('overview', 'logs', 'visits', 'config', 'operations', 'backups', 'hook', 'private', 'jobs', 'tests'):
                try: page.evaluate(f"document.querySelector('#mgPanel [data-tab={t}]').click()"); page.wait_for_timeout(500); shot('service-' + t)
                except Exception as e: print(t, str(e)[:80])
            for s, n in (('.mg-ptabs-box .tabs-more', 'service-tabs-open'), ('.mg-more > summary', 'service-more')):
                if k == 'phone' and page.locator('#mgPanel ' + s).count() and page.locator('#mgPanel ' + s).is_visible(): page.locator('#mgPanel ' + s).click(); page.wait_for_timeout(300); shot(n)
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
            for tab, s, n in (('manage', '[data-folds=mgFilters]', 'filters-services'), ('activity', '[data-folds=flFilters]', 'filters-activity'), ('activity', '#tab-activity .tabs-more', 'tabs-activity'), ('terminal', '#term-more-btn', 'terminal-more')):
                page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click(); scrollTo(0,0)"); page.wait_for_timeout(300)
                if page.locator(s).count() and page.locator(s).is_visible(): page.locator(s).click(); page.wait_for_timeout(300); shot(n)
            for s in OLD + ['alerts', 'backups']:
                page.evaluate(f"document.querySelector('.nav-link[data-tab=settings]').click(); document.querySelector('#st-nav-{s}').click(); scrollTo(0,0)"); page.wait_for_timeout(700); shot('settings-' + s, True)
            page.evaluate("localStorage.setItem('theme','light')"); start(page); page.wait_for_timeout(900); shot('light-overview'); page.evaluate("document.querySelector('.nav-link[data-tab=manage]').click()"); page.wait_for_timeout(900); shot('light-manage')
            print(k, 'script errors:', errors); ctx.close()
        for w, h in ((1100, 800), (1280, 800), (1920, 1080), (320, 700), (820, 1100)):
            ctx, page, errors = signed_in(b, w, h); k = str(w)
            start(page)
            for tab in ('overview', 'manage', 'activity', 'terminal', 'settings'):
                page.evaluate(f"document.querySelector('.nav-link[data-tab={tab}]').click(); scrollTo(0,0)"); page.wait_for_timeout(900); page.screenshot(path=f'{SHOTS}/w{w}-{tab}.png'); print(w, tab, page.evaluate(FACTS), flush=True)
            page.evaluate("openPanel('shop')"); page.wait_for_timeout(900); page.screenshot(path=f'{SHOTS}/w{w}-service.png'); print(w, 'errors', errors); ctx.close()
        b.close()
finally:
    server.shutdown(); fixture.doCleanups()
