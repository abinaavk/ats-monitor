import re, subprocess, sys, time
import xml.etree.ElementTree as ET
OUT = sys.argv[1]; n = 0; failed = 0
adb = lambda *a, **k: subprocess.run(['timeout', '25', 'adb', *a], capture_output=True, **k)
def nodes():
    if b'device' not in adb('get-state').stdout: print('FAIL the virtual phone is gone', flush=True); sys.exit(1)
    for _ in range(5):
        adb('shell', 'uiautomator', 'dump', '/sdcard/u.xml'); raw = adb('shell', 'cat', '/sdcard/u.xml').stdout.decode('utf-8', 'replace')
        try: return [x.attrib for x in ET.fromstring(raw[raw.index('<?xml'):]).iter('node')]
        except Exception: time.sleep(2)
    return []
def shot(name):
    global n; n += 1
    open(f'{OUT}/{n:02d}-{name}.png', 'wb').write(adb('exec-out', 'screencap', '-p').stdout)
def words(): return [x['text'] or x['content-desc'] for x in nodes() if x['text'] or x['content-desc']]
def tap(what, kind=None, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        for x in nodes():
            if (kind and x['class'].endswith(kind) and (not what or re.search(what, x['text'] + x['content-desc']))) or not kind and re.fullmatch(what, x['text'] or x['content-desc']):
                a, b, c, d = map(int, re.findall(r'\d+', x['bounds'])); adb('shell', 'input', 'tap', str((a + c) // 2), str((b + d) // 2)); return True
        time.sleep(2)
    return False
def version(): print('web view', re.findall(r'versionName=(\S+)', adb('shell', 'dumpsys', 'package', 'com.google.android.webview').stdout.decode())[:2], flush=True)
import atexit
atexit.register(lambda: open(f'{OUT}/logcat-all.txt', 'wb').write(adb('logcat', '-d').stdout[-400000:]))
def see(what, label, seconds=60):
    global failed; end = time.time() + seconds; said = []
    while time.time() < end:
        said = words()
        if any(re.search(what, w) for w in said): print('PASS', label); return True
        time.sleep(2)
    failed += 1; print('FAIL', label, said[:60]); return False
version(); adb('logcat', '-c'); adb('shell', 'am', 'start', '-W', '-n', 'com.abinaavk.atsmonitor/.MainActivity')
see("Enter your Monitor's address", 'the app starts and asks for the address'); shot('address')
tap('', 'EditText'); time.sleep(1); adb('shell', 'input', 'text', '10.0.2.2:8443'); adb('shell', 'input', 'keyevent', '111'); tap('Connect')
see('Monitor password', 'it finds the Monitor over https'); shot('sign-in')
fields = [x for x in nodes() if x['class'].endswith('EditText')]
a, b, c, d = map(int, re.findall(r'\d+', fields[-1]['bounds'])); adb('shell', 'input', 'tap', str((a + c) // 2), str((b + d) // 2)); time.sleep(1)
adb('shell', 'input', 'text', 'password'); adb('shell', 'input', 'keyevent', '111'); time.sleep(1); tap('Sign in', 'nothing', 1)
both = [x for x in nodes() if x['text'] == 'Sign in']; a, b, c, d = map(int, re.findall(r'\d+', both[-1]['bounds'])); adb('shell', 'input', 'tap', str((a + c) // 2), str((b + d) // 2))
see('^Overview$', 'signed in: the Monitor shows', 120); time.sleep(8); shot('monitor')
said = words(); print(said[:80])
bars = said.count('More'); print('PASS' if bars == 1 else 'FAIL', f'one bar at the bottom ({bars} x More)'); failed += bars != 1
tap('More')
for wait in (1, 4, 8): time.sleep(wait); shot(f'more-{wait}')
see('App settings', 'More has the settings of the app')
for x in nodes():
    if re.search('App settings|^Pages$|Find a page|^Close$|^Activity$', x['text'] or x['content-desc']): print('   at', x['bounds'], x['class'], (x['text'] or x['content-desc'])[:40])
tap('App settings.*'); time.sleep(3); shot('app-settings')
see(r'ATS Monitor 1\.2\.1', 'the app says its version', 15)
adb('shell', 'input', 'keyevent', '4'); time.sleep(3); tap('^Close$', seconds=6); time.sleep(1)
tap('Services'); time.sleep(5); shot('services'); print(words()[:50])
tap('Terminal'); time.sleep(6); adb('shell', 'input', 'text', 'echo%sit-works'); adb('shell', 'input', 'keyevent', '66'); time.sleep(2); shot('terminal')
tap('Settings'); time.sleep(5); shot('settings')
tap('Services'); time.sleep(4); print('tapped', tap('Open global-service')); time.sleep(5); shot('service'); tap('Settings|Configuration|Config', seconds=6); time.sleep(3); shot('service-tab')
log = adb('logcat', '-d').stdout.decode('utf-8', 'replace'); open(f'{OUT}/logcat.txt', 'w').write('\n'.join(l for l in log.splitlines() if re.search('atsmonitor|AndroidRuntime|chromium', l))[-60000:])
crash = 'FATAL EXCEPTION' in log and 'com.abinaavk.atsmonitor' in log[log.index('FATAL EXCEPTION'):][:400]
print('FAIL it crashed' if crash else 'PASS no crash'); sys.exit(bool(failed or crash))
