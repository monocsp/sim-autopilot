import shlex
import subprocess
from types import SimpleNamespace

import pytest
from simap import backend_android as m
from simap.errors import SimapError

XML = '''noise<hierarchy><node class="android.widget.FrameLayout" package="com.home" bounds="[0,0][1080,2400]"><node class="android.widget.TextView" text="Play Store" clickable="true" bounds="[67,1419][272,1690]"/><node class="android.widget.Switch" resource-id="p:id/toggle" checked="true" bounds="[0,0][30,30]"/><node class="android.widget.EditText" password="true" text="secret" enabled="false" bounds="[0,30][30,60]"/><node class="android.view.ViewGroup" clickable="true" bounds="[0,60][80,90]"><node class="android.widget.TextView" text="Row" bounds="[0,60][40,90]"/></node></node></hierarchy>UI hierchary dumped to /dev/tty'''

@pytest.fixture
def fake(monkeypatch):
    calls = []
    replies = {}
    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        result = replies.get(tuple(cmd), '')
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(returncode=0, stdout=result, stderr='')
    monkeypatch.setattr(m.subprocess, 'run', run)
    return m.AndroidBackend('/adb', '/emulator'), calls, replies


def test_parse():
    s = m.parse_android_tree(XML)
    assert (s.w, s.h, s.app) == (1080, 2400, 'com.home')
    assert [e.type for e in s.elements] == ['Button', 'Switch', 'SecureTextField', 'Cell']
    assert s.elements[0].center == (169.5, 1554.5)
    assert s.elements[1].id == 'toggle' and s.elements[1].value == '1'
    assert not s.elements[2].enabled
    assert s.elements[-1].label == 'Row'
    with pytest.raises(SimapError):
        m.parse_android_tree('could not get idle state')


def test_inputs(fake):
    b, calls, _ = fake
    b.tap('S', 1, 2)
    b.tap('S', 1, 2, hold=.5)
    b.type('S', "a %s'$;")
    b.press('S', 'back')
    commands = [shlex.split(c[0][-1]) for c in calls]
    assert commands[:2] == [['input', 'tap', '1', '2'], ['input', 'swipe', '1', '2', '1', '2', '500']]
    assert commands[2:-1] == [['input', 'text', ch] for ch in ['a', '%s', '%', 's', "'", '$', ';']]
    assert commands[-1] == ['input', 'keyevent', '4']
    for value in ['한글', 'é']:
        with pytest.raises(SimapError): b.type('S', value)
    with pytest.raises(SimapError): b.press('S', 'siri')
    assert b.input_locks('S') == [] and b.clear_input_locks('S') == 0


def test_devices(fake):
    b, _, r = fake
    r[('/adb', 'devices', '-l')] = 'List of devices attached\nemulator-5554 device model:Pixel\nbad offline\nother unauthorized\n'
    r[('/adb', '-s', 'emulator-5554', 'emu', 'avd', 'name')] = 'Pixel\nOK\n'
    r[('/adb', '-s', 'emulator-5554', 'shell', 'getprop ro.build.version.release')] = '15\n'
    r[('/emulator', '-list-avds')] = 'Pixel\nTablet\n'
    ds = b.devices()
    assert [d['udid'] for d in ds] == ['emulator-5554', 'avd:Tablet']
    assert ds[0]['os'] == 'Android 15'
    assert b._serial('avd:Pixel') == 'emulator-5554'
    b._adb = None
    assert b.devices() == []


def test_screen_and_png(fake, tmp_path):
    b, _, r = fake
    r[('/adb', '-s', 'S', 'exec-out', 'uiautomator', 'dump', '/dev/tty')] = XML
    assert b.screen('S').w == 1080
    key = ('/adb', '-s', 'S', 'exec-out', 'screencap', '-p')
    r[key] = b'\x89PNG\r\n\x1a\nbytes'
    path = tmp_path / 'shot.png'
    b.screenshot('S', path)
    assert path.read_bytes() == r[key]
    r[key] = b'bad'
    with pytest.raises(SimapError): b.screenshot('S', path)
    r[key] = subprocess.TimeoutExpired('adb', 30)
    with pytest.raises(SimapError): b.screenshot('S', path)


def test_apps_launch(fake):
    b, calls, r = fake
    r[('/adb', '-s', 'S', 'shell', 'pm list packages -3')] = 'package:p.app\n'
    r[('/adb', '-s', 'S', 'shell', 'cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')] = 'p.app/.Main\np.app/.Other\ns.app/.Main\n'
    assert b.apps('S') == [dict(bundle='p.app', name='p.app', user=True), dict(bundle='s.app', name='s.app', user=False)]
    r[('/adb', '-s', 'S', 'shell', 'cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER p.app')] = 'p.app/.Main'
    b.launch('S', 'p.app')
    assert calls[-1][0][-1] == 'am start -W -n p.app/.Main'


def test_install(fake, tmp_path):
    b, calls, r = fake
    apk = tmp_path / 'app.apk'
    apk.write_bytes(b'apk')
    r[('/adb', '-s', 'S', 'shell', 'pm list packages -f')] = 'package:/data/app/base.apk=p.app\n'
    assert b.install('S', str(apk)) == 'p.app'
    assert calls[0][0] == ['/adb', '-s', 'S', 'install', '-r', str(apk)]
    assert calls[-1][0][-1].startswith('rm -f /data/local/tmp/simap-')


def test_boot(fake, monkeypatch):
    b, _, r = fake
    monkeypatch.setattr(b, 'devices', lambda: [dict(booted=True, name='Pixel', udid='S')])
    r[('/adb', '-s', 'S', 'shell', 'getprop sys.boot_completed')] = '1'
    b.boot('avd:Pixel')
    ticks = iter([0, 181])
    monkeypatch.setattr(m.time, 'monotonic', lambda: next(ticks))
    with pytest.raises(SimapError, match='180초'):
        b.boot('avd:Pixel')


def test_screen_fallback(fake, monkeypatch):
    b, calls, _ = fake
    def shell(serial, *args):
        if args[0] == 'cat': return XML
        return ''
    monkeypatch.setattr(b, '_shell', shell)
    assert b.screen('S').app == 'com.home'


# 기기 ID로 플랫폼 가르기 -----------------------------------------------------

def test_기기_ID의_모양으로_플랫폼을_가린다():
    from simap.backend import platform_of

    assert platform_of("B4B22C9E-8B6B-4CEF-BE17-A2CFC477EAEE") == "ios"
    assert platform_of("emulator-5554") == "android"
    assert platform_of("avd:simap_phone") == "android"
    assert platform_of("R58M12ABCDE") == "android"
    assert platform_of("web:desktop") == "web"


def test_MultiBackend는_기기의_플랫폼_백엔드로_넘기고_목록은_되는_쪽만_모은다():
    from simap.backend import MultiBackend
    from simap.errors import SimapError

    class One:
        def __init__(self, found=None, broken=False):
            self.found, self.broken, self.calls = found or [], broken, []

        def devices(self):
            if self.broken:
                raise SimapError("도구가 없습니다")
            return self.found

        def tap(self, udid, x, y, hold=None):
            self.calls.append(("tap", udid, x, y))

    ios = One(broken=True)
    android = One([{"udid": "emulator-5554", "name": "폰", "os": "Android 15", "booted": True}])
    multi = MultiBackend(ios=ios, android=android, web=One())
    assert multi.devices() == [{"udid": "emulator-5554", "name": "폰", "os": "Android 15", "booted": True,
                                "platform": "android"}], "시뮬레이터 도구가 없어도 안드로이드는 쓴다"
    multi.tap("emulator-5554", 10, 20)
    multi.tap("B4B22C9E-8B6B-4CEF-BE17-A2CFC477EAEE", 1, 2)
    assert android.calls == [("tap", "emulator-5554", 10, 20)]
    assert ios.calls == [("tap", "B4B22C9E-8B6B-4CEF-BE17-A2CFC477EAEE", 1, 2)]


def test_대화상자가_떠도_화면_크기는_기기의_크기다(fake):
    b, _, r = fake
    dialog = ('<hierarchy rotation="0"><node class="android.widget.FrameLayout" package="p" bounds="[42,640][1038,1917]">'
              '<node class="android.widget.Button" text="닫기" clickable="true" bounds="[42,1717][1038,1833]"/></node></hierarchy>')
    r[('/adb', '-s', 'S', 'exec-out', 'uiautomator', 'dump', '/dev/tty')] = dialog
    r[('/adb', '-s', 'S', 'shell', 'wm size')] = 'Physical size: 1080x2400\n'
    screen = b.screen('S')
    assert (screen.w, screen.h) == (1080, 2400)
    assert screen.elements[-1].center == (540.0, 1775.0)
    r[('/adb', '-s', 'S', 'exec-out', 'uiautomator', 'dump', '/dev/tty')] = dialog.replace('rotation="0"', 'rotation="1"')
    assert (b.screen('S').w, b.screen('S').h) == (2400, 1080)  # 가로로 돌린 화면


def test_서명이_다른_앱이_깔려_있으면_지우라고_알린다(fake, tmp_path):
    b, _, r = fake
    apk = tmp_path / 'a.apk'
    apk.write_bytes(b'x')
    r[('/adb', '-s', 'S', 'install', '-r', str(apk))] = SimapError(
        'adb: failed to install a.apk: Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]')
    with pytest.raises(SimapError, match='서명이 다른'):
        b.install('S', str(apk))
