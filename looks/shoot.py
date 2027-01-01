# Pictures of the looks, and a check of each page: errors, sideways scroll, small targets, names, contrast.
import os, pathlib, threading, http.server, functools, json
from playwright.sync_api import sync_playwright
root = pathlib.Path(__file__).parent / 'site'; out = pathlib.Path(os.environ['OUT']); out.mkdir(parents=True, exist_ok=True)
h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root)); h.log_message = lambda *a: None
class Q(http.server.SimpleHTTPRequestHandler):
    def __init__(s, *a): super().__init__(*a, directory=str(root))
    def log_message(s, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Q); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = 'http://127.0.0.1:%d/' % srv.server_port
PAGES = [('1-overview', 'overview'), ('2-services', 'services'), ('3-service', 'service/shop'), ('4-alerts', 'settings/Alerts'), ('5-more', 'settings'), ('6-stopped', 'service/radio'), ('7-failed', 'service/trips')]
CHECK = '''() => {
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width && r.height && s.visibility !== 'hidden'; };
  const rgb = c => { const k = document.createElement('canvas').getContext('2d', {willReadFrequently: true}); k.fillStyle = c; k.fillRect(0,0,1,1); return [...k.getImageData(0,0,1,1).data]; };
  const lum = c => { const [r,g,b] = c.map(v => { v /= 255; return v <= .03928 ? v/12.92 : ((v+.055)/1.055)**2.4; }); return .2126*r+.7152*g+.0722*b; };
  const bg = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c[3] > 250) return c; } return [255,255,255,255]; };
  const low = new Set(), small = new Set(), none = new Set();
  const w = document.createTreeWalker(document.getElementById('app'), NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const e = w.currentNode.parentElement; if (!w.currentNode.data.trim() || !seen(e) || e.closest('.off,:disabled')) continue; const s = getComputedStyle(e), a = lum(rgb(s.color)), b = lum(bg(e)), c = (Math.max(a,b)+.05)/(Math.min(a,b)+.05), big = parseFloat(s.fontSize) >= 24; if (c < (big ? 3 : 4.5)) low.add(c.toFixed(2) + ' ' + e.className + '|' + e.parentElement.className + '|' + w.currentNode.data.trim().slice(0,20)); }
  const touch = innerWidth < 761;
  for (const e of document.querySelectorAll('#app :is(a,button,input)')) { if (!seen(e)) continue; const r = e.getBoundingClientRect(); if (!(e.textContent.trim() || e.getAttribute('aria-label') || e.labels?.length)) none.add(e.outerHTML.slice(0,80)); if (r.height < (touch ? 36 : 22) && !e.classList.contains('switch') && !e.classList.contains('name') && !e.closest('.who')) small.add(Math.round(r.height) + ' ' + e.className + '|' + e.textContent.trim().slice(0,20)); }
  const wide = document.documentElement.scrollWidth - innerWidth; let who = [];
  if (wide > 0) who = [...document.querySelectorAll('#app *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.tabs,.seg,.menu')).slice(0,4).map(e => e.tagName + '.' + e.className);
  return {wide, who, low: [...low].slice(0,8), small: [...small].slice(0,8), none: [...none]}; }'''
with sync_playwright() as p:
    b = p.chromium.launch(channel='chrome')
    for look in [os.environ['LOOK']]:
        for w, hh, kind in ((1440, 900, 'pc'), (390, 844, 'phone'), (1024, 768, 'tablet'), (800, 900, 'tall'), (320, 640, 'small')):
            for theme in ('light', 'dark'):
                if kind in ('tablet', 'tall', 'small') and theme == 'dark': continue
                c = b.new_context(viewport={'width': w, 'height': hh}, device_scale_factor=2 if kind == 'phone' else 1, is_mobile=w < 500, has_touch=w < 500); g = c.new_page(); g.on('pageerror', lambda e: print('ERROR', look, str(e)[:300])); g.on('console', lambda m: print('CONSOLE', m.text[:200]) if m.type == 'error' and 'favicon' not in m.text and '404' not in m.text else None)
                for name, where in PAGES:
                    if name == '5-more' and w > 500: continue
                    g.goto('about:blank'); g.goto(f'{base}?shot&look={look}&theme={theme}#/{where}'); g.evaluate('document.fonts.ready'); g.wait_for_timeout(330)
                    r = g.evaluate(CHECK); r = {k: v for k, v in r.items() if v and not (k == 'wide' and v <= 0)}
                    if r: print(look, kind, theme, name, json.dumps(r, ensure_ascii=False))
                    g.screenshot(path=str(out / f'{look}-{name}-{kind}-{theme}.png'), full_page=False)
                    if name in ('1-overview', '4-alerts') and kind in ('pc', 'phone'): g.screenshot(path=str(out / f'{look}-{name}-{kind}-{theme}-full.png'), full_page=True)
                if kind in ('pc', 'phone'):
                    g.goto('about:blank'); g.goto(f'{base}?shot&look={look}&theme={theme}#/overview'); g.wait_for_timeout(300)
                    if look == 'rack': g.click('[data-act="peek:shop"]'); g.wait_for_timeout(350); g.screenshot(path=str(out / f'{look}-8-pulled-{kind}-{theme}.png')); g.keyboard.press('Escape')
                    g.keyboard.press('/'); g.wait_for_timeout(300); g.screenshot(path=str(out / f'{look}-9-find-{kind}-{theme}.png')); g.keyboard.press('Escape')
                    g.evaluate("document.querySelector('[data-act=\"start:radio\"]').click()"); g.wait_for_timeout(1900); ok = g.evaluate("document.querySelector('h1').textContent"); print(look, kind, 'after Start:', ok) if 'up' not in ok else None
                c.close()
        # Every link and button of the preview, with the strip on, as a person would press them.
        for w, hh in ((1440, 900), (390, 844)):
            c = b.new_context(viewport={'width': w, 'height': hh}, device_scale_factor=2 if w < 500 else 1, is_mobile=w < 500, has_touch=w < 500); g = c.new_page(); g.on('pageerror', lambda e: print('ERROR', look, str(e)[:300])); g.goto(f'{base}?look={look}&theme=light'); g.wait_for_timeout(300)
            g.screenshot(path=str(out / f'{look}-strip-{w}.png')); h1 = lambda: g.evaluate("(document.querySelector('main h1') || document.querySelector('header h1, .l-phead span, .r-ptop > span')).textContent.trim()"); way = []
            g.locator('a[href="#/services"]:visible').first.click(); g.wait_for_timeout(120); way.append(h1())
            g.fill('#q', 'sho'); g.wait_for_timeout(120); way.append(g.locator('a[data-row]').count()); g.locator('a[href="#/service/shop"]:visible').first.click(); g.wait_for_timeout(120); way.append(h1())
            g.locator('a[role=tab]', has_text='Logs').click(); g.wait_for_timeout(120); way.append(g.locator('.log li').count())
            g.locator('[data-act="open:m:shop"]').first.click(); g.wait_for_timeout(120); g.locator('.menu [data-act="stop:shop"]').click(); g.wait_for_timeout(200); g.locator('#ask button[value=yes]').click(); g.wait_for_timeout(1400); way.append(g.locator('.state.bad').count() > 0)
            g.locator('a[href="#/settings"]:visible').first.click(); g.wait_for_timeout(120); g.locator('a[href="#/settings/Alerts"]:visible').first.click(); g.wait_for_timeout(120); g.locator('[data-act="toggle:to.ntfy"]').click(); g.wait_for_timeout(120); way.append(g.locator('.savebar').count()); g.locator('[data-act=save]').click(); g.wait_for_timeout(150); way.append(g.locator('.savebar').count())
            g.locator('[data-act^="theme:"]').click(); g.locator('[data-act="look:rack"]').click(); g.wait_for_timeout(200); way.append(g.evaluate("document.documentElement.dataset.look + ' ' + document.documentElement.dataset.theme"))
            if look == 'line' and w > 500: g.locator('[data-act="look:line"]').click(); g.locator('a[href="#/overview"]:visible').first.click(); g.wait_for_timeout(200); g.mouse.move(700, 500); g.wait_for_timeout(100); way.append(g.evaluate("document.querySelector('.cursor b').textContent")); g.screenshot(path=str(out / 'line-cursor.png'))
            print('WAY', look, w, way); c.close()
    b.close()
print('done')
