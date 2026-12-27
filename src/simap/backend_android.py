"""adb 기반 Android 백엔드. 좌표는 기기의 px 그대로 사용한다."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

from .backend import _run
from .errors import SimapError
from .selectors import Element, Screen


def _find(name, env, relative):
    return os.environ.get(env) or shutil.which(name) or (str(p) if (p := Path.home() / 'Library/Android/sdk' / relative).is_file() else None)


def _bounds(node):
    nums = re.fullmatch(r'\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]', node.get('bounds', ''))
    if not nums:
        return (0, 0, 0, 0)
    x, y, right, bottom = map(int, nums.groups())
    return x, y, right - x, bottom - y


def parse_android_tree(xml_text: str) -> Screen:
    start, end = xml_text.find('<hierarchy'), xml_text.rfind('</hierarchy>')
    try:
        if start < 0 or end < 0:
            raise ValueError('hierarchy 없음')
        root = ET.fromstring(xml_text[start:end + len('</hierarchy>')])
    except (ET.ParseError, ValueError) as e:
        raise SimapError(f'Android 화면 XML을 읽지 못했습니다: {e}') from e
    nodes = list(root.iter('node'))
    elements, suppressed = [], set()
    mapping = {'EditText': 'TextField', 'Button': 'Button', 'ImageButton': 'Button',
               'Switch': 'Switch', 'ToggleButton': 'Switch', 'CheckBox': 'CheckBox',
               'RadioButton': 'RadioButton', 'SeekBar': 'Slider', 'TextView': 'StaticText', 'ImageView': 'Image'}
    for node in nodes:
        if node in suppressed:
            continue
        a = node.attrib
        kind = mapping.get(a.get('class', '').rsplit('.', 1)[-1], 'Other')
        if a.get('password') == 'true':
            kind = 'SecureTextField'
        label = a.get('text') or a.get('content-desc') or None
        if a.get('clickable') == 'true' and kind in ('Other', 'StaticText', 'Image'):
            kind = 'Button' if kind != 'Other' else 'Cell'
            if not label:
                # 독립 조작/식별자가 없는 글자만 부모에 합쳐 같은 탭 대상의 중복을 없앤다.
                children = [c for c in node.iter('node') if c is not node and c.get('text') and not c.get('resource-id') and c.get('clickable') != 'true' and c.get('class', '').endswith('TextView')]
                label = ' '.join(c.get('text') for c in children) or None
                suppressed.update(children)
        value = a.get('text', '') if kind in ('TextField', 'SecureTextField') else None
        if kind in ('Switch', 'CheckBox', 'RadioButton'):
            value = '1' if a.get('checked') == 'true' else '0'
        ident = a.get('resource-id', '').split(':id/')[-1] or None
        x, y, w, h = _bounds(node)
        if w > 0 and h > 0 and (ident or label or value is not None):
            elements.append(Element(kind, ident, label, value, x, y, w, h, a.get('enabled', 'true') == 'true'))
    _, _, w, h = _bounds(nodes[0]) if nodes else (0, 0, 0, 0)
    return Screen(w, h, tuple(elements), next((n.get('package') for n in nodes if n.get('package')), None))


class AndroidBackend:
    def __init__(self, adb=None, emulator=None):
        self._adb = adb or _find('adb', 'SIMAP_ADB', 'platform-tools/adb')
        self._emulator = emulator or _find('emulator', 'SIMAP_EMULATOR', 'emulator/emulator')
        self._known, self._avds = {}, None

    def _cmd(self, *args):
        if not self._adb:
            raise SimapError('adb를 찾을 수 없습니다. SIMAP_ADB를 지정하세요')
        return [self._adb, *args]

    def _serial(self, udid):
        if not udid.startswith('avd:'):
            return udid
        for d in self.devices():
            if d['booted'] and d['name'] == udid[4:]:
                return d['udid']
        raise SimapError(f'켜진 AVD가 없습니다: {udid}')

    def _shell(self, udid, *args):
        return _run(self._cmd('-s', self._serial(udid), 'shell', shlex.join(map(str, args))))

    def devices(self):
        if not self._adb:
            return []
        out = []
        for line in _run(self._cmd('devices', '-l')).splitlines():
            cols = line.split()
            if len(cols) < 2 or cols[1] != 'device':
                continue
            serial = cols[0]
            # 목록을 자주 물어도 느려지지 않게 이름과 버전은 잠깐 기억한다. 같은 시리얼로 다른 기기가 켜질 수 있어 오래 두지 않는다
            if serial not in self._known or time.monotonic() - self._known[serial][2] > 15:
                name = self._shell(serial, 'getprop', 'ro.product.model').strip()
                if serial.startswith('emulator-'):
                    try:
                        name = _run(self._cmd('-s', serial, 'emu', 'avd', 'name')).splitlines()[0]
                    except SimapError:
                        name = self._shell(serial, 'getprop', 'ro.boot.qemu.avd_name').strip() or name
                self._known[serial] = (name, self._shell(serial, 'getprop', 'ro.build.version.release').strip(), time.monotonic())
            name, version, _ = self._known[serial]
            out.append(dict(udid=serial, name=name, os=f'Android {version}', booted=True, platform='android'))
        self._known = {k: v for k, v in self._known.items() if any(d['udid'] == k for d in out)}
        if self._emulator:
            if self._avds is None or time.monotonic() - self._avds[0] > 30:
                self._avds = (time.monotonic(), _run([self._emulator, '-list-avds']).splitlines())
            for name in self._avds[1]:
                if name and not any(d['name'] == name for d in out):
                    out.append(dict(udid='avd:' + name, name=name, os='Android', booted=False, platform='android'))
        return out

    def boot(self, udid):
        if not udid.startswith('avd:'):
            self._shell(udid, 'true')
            return
        if not any(d['booted'] and d['name'] == udid[4:] for d in self.devices()):
            if not self._emulator:
                raise SimapError('emulator 실행 파일을 찾을 수 없습니다')
            try:
                subprocess.Popen([self._emulator, '-avd', udid[4:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError as e:
                raise SimapError(f'에뮬레이터를 실행하지 못했습니다: {e}') from e
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                if self._shell(udid, 'getprop', 'sys.boot_completed').strip() == '1':
                    return
            except SimapError:
                pass
            time.sleep(1)
        raise SimapError('Android 부팅이 180초 안에 끝나지 않았습니다')

    def shutdown(self, udid):
        serial = self._serial(udid)
        if not serial.startswith('emulator-'):
            raise SimapError('에뮬레이터만 끌 수 있습니다. 케이블로 이은 기기는 직접 끄세요')
        _run(self._cmd('-s', serial, 'emu', 'kill'))
        self._known.pop(serial, None)

    def apps(self, udid):
        users = set(self._shell(udid, 'pm', 'list', 'packages', '-3').replace('package:', '').split())
        raw = self._shell(udid, 'cmd', 'package', 'query-activities', '--brief', '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER')
        packages = set(re.findall(r'^\s*([\w.]+)/[\w.$]+\s*$', raw, re.M))
        return sorted((dict(bundle=p, name=p, user=p in users) for p in packages), key=lambda d: (not d['user'], d['name']))

    def install(self, udid, app_path):
        path = Path(app_path).expanduser()
        if not path.is_file():
            raise SimapError(f'APK 파일이 없습니다: {path}')
        serial = self._serial(udid)
        remote = '/data/local/tmp/simap-' + uuid.uuid4().hex + '.apk'
        try:
            _run(self._cmd('-s', serial, 'install', '-r', str(path)), timeout=300)
        except SimapError as e:
            if 'INSTALL_FAILED_UPDATE_INCOMPATIBLE' in str(e):
                raise SimapError('서명이 다른 같은 앱이 이미 깔려 있어 덮어쓸 수 없습니다. 깔린 앱을 지운 뒤 다시 설치하세요 '
                                 '(adb uninstall 패키지이름. 앱의 데이터도 지워집니다)') from e
            raise
        # 설치된 APK 경로와 파일 내용을 비교해 재설치도 정확히 식별한다(추가 SDK 도구 불필요).
        _run(self._cmd('-s', serial, 'push', str(path), remote))
        try:
            for line in self._shell(serial, 'pm', 'list', 'packages', '-f').splitlines():
                if line.startswith('package:') and '=' in line:
                    apk, package = line[8:].rsplit('=', 1)
                    try:
                        self._shell(serial, 'cmp', '-s', remote, apk)
                        return package
                    except SimapError:
                        continue
            raise SimapError('설치는 끝났지만 APK의 패키지 이름을 찾지 못했습니다')
        finally:
            self._shell(serial, 'rm', '-f', remote)

    def launch(self, udid, bundle):
        self.terminate(udid, bundle)
        raw = self._shell(udid, 'cmd', 'package', 'resolve-activity', '--brief', '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER', bundle)
        component = next((s.strip() for s in raw.splitlines() if re.fullmatch(r'[\w.]+/[\w.$]+', s.strip())), None)
        if not component:
            raise SimapError(f'실행할 LAUNCHER가 없습니다: {bundle}')
        result = self._shell(udid, 'am', 'start', '-W', '-n', component)
        if 'Error:' in result or 'Exception' in result:
            raise SimapError(f'앱 실행 실패: {result.strip()}')

    def terminate(self, udid, bundle):
        self._shell(udid, 'am', 'force-stop', bundle)

    def screen(self, udid):
        serial = self._serial(udid)
        for attempt in range(3):
            try:
                try:
                    raw = _run(self._cmd('-s', serial, 'exec-out', 'uiautomator', 'dump', '/dev/tty'))
                    screen = parse_android_tree(raw)
                except SimapError:
                    remote = '/sdcard/simap-' + uuid.uuid4().hex + '.xml'
                    try:
                        self._shell(serial, 'uiautomator', 'dump', remote)
                        raw = self._shell(serial, 'cat', remote)
                        screen = parse_android_tree(raw)
                    finally:
                        self._shell(serial, 'rm', '-f', remote)
                # 대화상자가 떠 있으면 맨 위 노드가 그 창 크기라, 화면 크기는 기기에 묻는다
                sizes = re.findall(r'(\d+)x(\d+)', self._shell(serial, 'wm', 'size'))
                if sizes:  # 해상도를 바꿔 둔 기기는 마지막 줄(Override size)이 지금 크기다
                    w, h = int(sizes[-1][0]), int(sizes[-1][1])
                    if re.search(r'<hierarchy[^>]*rotation="[13]"', raw):
                        w, h = h, w
                    screen = replace(screen, w=w, h=h)
                return screen
            except SimapError:
                if attempt == 2:
                    raise
                time.sleep(.25)

    def screenshot(self, udid, path):
        try:
            proc = subprocess.run(self._cmd('-s', self._serial(udid), 'exec-out', 'screencap', '-p'), capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SimapError(f'Android 스크린샷 명령 실패: {e}') from e
        if proc.returncode or not proc.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
            raise SimapError('Android 스크린샷을 PNG로 받지 못했습니다')
        try:
            Path(path).write_bytes(proc.stdout)
        except OSError as e:
            raise SimapError(f'스크린샷 저장 실패: {e}') from e

    def tap(self, udid, x, y, hold=None):
        if hold:
            self.swipe(udid, x, y, x, y, hold)
        else:
            self._shell(udid, 'input', 'tap', round(x), round(y))

    def swipe(self, udid, x1, y1, x2, y2, seconds):
        self._shell(udid, 'input', 'swipe', round(x1), round(y1), round(x2), round(y2), round(seconds * 1000))

    def type(self, udid, text):
        if not text.isascii():
            raise SimapError('Android 비ASCII 입력은 아직 지원하지 않습니다')
        # 한 글자씩 보내면 input text의 %s 치환이 리터럴 "%s"를 훼손하지 않는다.
        for char in text:
            if char in '\n\t':
                self.press(udid, 'enter' if char == '\n' else 'tab')
            elif ord(char) < 32 or ord(char) == 127:
                raise SimapError('지원하지 않는 ASCII 제어 문자입니다')
            else:
                self._shell(udid, 'input', 'text', '%s' if char == ' ' else char)

    def press(self, udid, button):
        keys = dict(home=3, back=4, recent=187, lock=26, enter=66, escape=111, backspace=67, tab=61)
        if button not in keys:
            raise SimapError(f'Android에서 지원하지 않는 버튼입니다: {button}')
        self._shell(udid, 'input', 'keyevent', keys[button])

    def input_locks(self, udid):
        return []

    def clear_input_locks(self, udid):
        return 0
