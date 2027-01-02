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
def there(): return b'com.abinaavk.atsmonitor' in b'\n'.join(l for l in adb('shell', 'dumpsys', 'activity', 'activities').stdout.splitlines() if b'ResumedActivity' in l)
for n_ in range(6):
    ok = there(); print('PASS' if ok else 'FAIL', 'the app is open', n_, adb('shell', 'pidof', 'com.abinaavk.atsmonitor').stdout, flush=True)
    if not ok: shot('gone'); break
    tap(('More', 'Close', 'Services', 'Overview', 'Terminal', 'Overview')[n_], seconds=8); time.sleep(5)
