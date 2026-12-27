"""시뮬레이터 제어. 입력과 화면 읽기는 AXe CLI, 기기와 앱 관리는 simctl을 쓴다."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from . import hangul
from .errors import SimapError
from .selectors import Element, Screen

AXE_VERSION = "2.3.0"
AXE_URL = (
    "https://github.com/cameroncooke/AXe/releases/download/"
    f"v{AXE_VERSION}/AXe-macOS-v{AXE_VERSION}-universal.tar.gz"
)
AXE_SHA256 = "30ce35792b98bf65374383ff68c764a55241402b4948f8bf660b156ddcb0357a"
TOOLS_DIR = Path.home() / ".simap" / "tools"

# 기기의 물리 버튼과, 키보드에서 글자가 아닌 키(HID 키코드). 둘 다 press 스텝으로 누른다
KEYS = {"enter": 40, "escape": 41, "backspace": 42, "tab": 43}
BUTTONS = ("home", "lock", "side-button", "siri", *KEYS)
# 플로우에 적을 수 있는 버튼 전부. 기기가 받는지는 그 기기의 백엔드가 누를 때 알린다
ALL_BUTTONS = (*BUTTONS, "back", "recent", "reload")


def find_axe() -> str | None:
    env = os.environ.get("SIMAP_AXE")
    if env:
        return env if Path(env).exists() else None
    bundled = TOOLS_DIR / f"axe-{AXE_VERSION}" / "axe"
    if bundled.exists():
        return str(bundled)
    return shutil.which("axe")


def install_axe(progress=print) -> str:
    """AXe를 ~/.simap/tools 아래에 내려받는다. 체크섬이 다르면 설치하지 않는다."""
    target = TOOLS_DIR / f"axe-{AXE_VERSION}"
    if (target / "axe").exists():
        return str(target / "axe")
    progress(f"AXe {AXE_VERSION} 내려받는 중 (약 25MB)…")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "axe.tar.gz"
        try:
            urllib.request.urlretrieve(AXE_URL, archive)
        except OSError as e:
            raise SimapError(f"AXe를 내려받지 못했습니다: {e}") from e
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != AXE_SHA256:
            raise SimapError("내려받은 AXe 파일의 체크섬이 달라 설치를 중단했습니다")
        staging = Path(tmp) / "out"
        staging.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(staging, filter="tar")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(target))
    progress(f"설치했습니다: {target}")
    return str(target / "axe")


def _run(cmd: list[str], *, timeout: float = 60, stdin: str | None = None) -> str:
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, input=stdin
        )
    except subprocess.TimeoutExpired as e:
        raise SimapError(f"명령이 {timeout:.0f}초 안에 끝나지 않았습니다: {cmd[0]} {cmd[1]}") from e
    except FileNotFoundError as e:
        raise SimapError(f"실행 파일을 찾을 수 없습니다: {cmd[0]}") from e
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip().splitlines()
        raise SimapError(explain(msg[-1]) if msg else f"{cmd[0]} 명령이 실패했습니다")
    return proc.stdout


INPUT_STOPPED = "시뮬레이터가 조작을 끝까지 받지 못했습니다"
INPUT_LOCKED = "시뮬레이터 입력이 잠겨 있습니다"


def explain(message: str) -> str:
    """AXe의 영어 오류 가운데 사용자가 직접 풀어야 하는 것은 할 일을 우리말로 알려 준다."""
    if "Device input is quarantined" in message:
        return (f"{INPUT_LOCKED}. 앞선 조작이 도중에 끊겨서, 손가락이 눌린 채 남았을 수 있어 안전하게 멈춘 상태입니다. "
                "시뮬레이터 화면이 멀쩡한지 본 뒤 잠금을 푸세요(웹 화면 위쪽의 ‘잠금 풀기’, 명령줄은 simap doctor --unlock-input).")
    if "Input stopped" in message:
        return (f"{INPUT_STOPPED}. 일부만 전달됐을 수 있어 다시 보내지 않았습니다. "
                "시뮬레이터를 오래 켜 두면 생기는 일입니다. 되풀이되면 시뮬레이터를 껐다 켜세요.")
    return message


def input_locks(udid: str) -> list[Path]:
    """AXe가 남긴 입력 잠금 기록 가운데 이 기기의 것."""
    found = []
    for path in Path(tempfile.gettempdir()).glob("axe-hid-*/*.quarantine.json"):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("simulatorUDID") == udid:
                found.append(path)
        except (OSError, ValueError):
            continue
    return found


def clear_input_locks(udid: str) -> int:
    """사람이 기기 화면을 확인한 뒤에만 부른다. 지운 개수를 돌려준다."""
    locks = input_locks(udid)
    for path in locks:
        path.unlink(missing_ok=True)
    return len(locks)


def parse_tree(data: list) -> Screen:
    """AXe describe-ui 결과를 평평한 요소 목록으로 바꾼다."""
    width = height = 0.0
    app = None
    elements: list[Element] = []
    seen = set()

    def walk(node: dict):
        nonlocal width, height, app
        frame = node.get("frame") or {}
        kind = node.get("type") or "Other"
        if kind == "Application":
            width = max(width, float(frame.get("width", 0)))
            height = max(height, float(frame.get("height", 0)))
            app = app or node.get("AXLabel") or None
        elif node.get("AXUniqueId") or node.get("AXLabel") or node.get("AXValue") not in (None, ""):
            el = Element(
                type=kind,
                id=node.get("AXUniqueId") or None,
                label=node.get("AXLabel") or None,
                value=None if node.get("AXValue") is None else str(node.get("AXValue")),
                x=float(frame.get("x", 0)),
                y=float(frame.get("y", 0)),
                w=float(frame.get("width", 0)),
                h=float(frame.get("height", 0)),
                enabled=bool(node.get("enabled", True)),
            )
            if el.w > 0 and el.h > 0 and el not in seen:
                seen.add(el)
                elements.append(el)
        for child in node.get("children") or []:
            walk(child)

    for root in data if isinstance(data, list) else [data]:
        walk(root)
    return Screen(w=width, h=height, elements=tuple(elements), app=app)


class AxeBackend:
    def __init__(self, axe: str | None = None):
        self._axe = axe or find_axe()

    def input_locks(self, udid: str) -> list[Path]:
        return input_locks(udid)

    def clear_input_locks(self, udid: str) -> int:
        return clear_input_locks(udid)

    @property
    def axe(self) -> str:
        if not self._axe:
            raise SimapError("AXe가 설치되어 있지 않습니다. `simap setup`을 먼저 실행하세요")
        return self._axe

    # 기기
    def devices(self) -> list[dict]:
        data = json.loads(_run(["xcrun", "simctl", "list", "devices", "available", "-j"]))
        out = []
        for runtime, items in data.get("devices", {}).items():
            os_name = runtime.rsplit(".", 1)[-1].replace("-", " ", 1).replace("-", ".")
            for d in items:
                out.append(
                    {
                        "udid": d["udid"],
                        "name": d["name"],
                        "os": os_name,
                        "booted": d.get("state") == "Booted",
                    }
                )
        return out

    def boot(self, udid: str) -> None:
        try:
            _run(["xcrun", "simctl", "boot", udid], timeout=120)
        except SimapError as e:
            if "current state: Booted" not in str(e):
                raise
        _run(["xcrun", "simctl", "bootstatus", udid], timeout=300)

    def shutdown(self, udid: str) -> None:
        try:
            _run(["xcrun", "simctl", "shutdown", udid], timeout=120)
        except SimapError as e:
            if "current state: Shutdown" not in str(e):
                raise

    # 앱
    def install(self, udid: str, app_path: str) -> str:
        path = Path(app_path).expanduser()
        if not path.exists():
            raise SimapError(f"앱 파일이 없습니다: {path}")
        _run(["xcrun", "simctl", "install", udid, str(path)], timeout=300)
        plist = path / "Info.plist"
        if plist.exists():
            import plistlib

            return plistlib.loads(plist.read_bytes()).get("CFBundleIdentifier", "")
        return ""

    def apps(self, udid: str) -> list[dict]:
        raw = _run(["xcrun", "simctl", "listapps", udid])
        data = json.loads(_run(["plutil", "-convert", "json", "-o", "-", "-"], stdin=raw))
        apps = [
            {"bundle": bundle, "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or bundle,
             "user": info.get("ApplicationType") == "User"}
            for bundle, info in data.items()
        ]
        return sorted(apps, key=lambda a: (not a["user"], a["name"]))

    def launch(self, udid: str, bundle: str) -> None:
        _run(["xcrun", "simctl", "launch", "--terminate-running-process", udid, bundle])

    def terminate(self, udid: str, bundle: str) -> None:
        try:
            _run(["xcrun", "simctl", "terminate", udid, bundle])
        except SimapError:
            pass  # 이미 꺼져 있으면 실패로 보지 않는다

    # 화면
    def screen(self, udid: str) -> Screen:
        return parse_tree(json.loads(_run([self.axe, "describe-ui", "--udid", udid], timeout=30)))

    def screenshot(self, udid: str, path: str) -> None:
        _run([self.axe, "screenshot", "--udid", udid, "--output", str(path)], timeout=30)

    # 입력
    def tap(self, udid: str, x: float, y: float, hold: float | None = None) -> None:
        cmd = [self.axe, "tap", "-x", f"{x:.1f}", "-y", f"{y:.1f}", "--udid", udid]
        if hold:
            cmd += ["--hold", f"{hold:g}"]
        _run(cmd, timeout=30)

    def swipe(self, udid: str, x1: float, y1: float, x2: float, y2: float, seconds: float) -> None:
        _run(
            [
                self.axe, "swipe",
                "--start-x", f"{x1:.1f}", "--start-y", f"{y1:.1f}",
                "--end-x", f"{x2:.1f}", "--end-y", f"{y2:.1f}",
                "--duration", f"{seconds:g}", "--udid", udid,
            ],
            timeout=30 + seconds,
        )

    def type(self, udid: str, text: str) -> None:
        keys = hangul.to_keystrokes(text)
        try:
            _run([self.axe, "type", "--stdin", "--udid", udid], stdin=keys, timeout=60)
        except SimapError as e:
            if "keyboard layout has no key" in str(e):
                if hangul.has_hangul(text):
                    raise SimapError(
                        "한글을 입력하려면 시뮬레이터 키보드가 한국어(두벌식)여야 합니다. "
                        "설정 > 일반 > 키보드에서 한국어를 추가하고 앱을 다시 실행하세요"
                    ) from e
                raise SimapError(f"현재 시뮬레이터 키보드로 입력할 수 없는 글자가 있습니다: {e}") from e
            raise

    def press(self, udid: str, button: str) -> None:
        if button not in BUTTONS:
            raise SimapError(f"누를 수 있는 버튼: {', '.join(BUTTONS)}")
        if button in KEYS:
            _run([self.axe, "key", str(KEYS[button]), "--udid", udid], timeout=30)
        else:
            _run([self.axe, "button", button, "--udid", udid], timeout=30)


IOS_UDID = re.compile(r"^[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")


def platform_of(udid: str) -> str:
    """기기 ID의 모양으로 플랫폼을 가린다. 시뮬레이터는 UUID, 브라우저는 web:으로 시작, 나머지는 adb 기기."""
    if str(udid).startswith("web:"):
        return "web"
    return "ios" if IOS_UDID.match(str(udid)) else "android"


class MultiBackend:
    """기기 ID를 보고 그 플랫폼의 백엔드로 넘긴다. 메서드는 AxeBackend와 같다.

    한 플랫폼의 도구가 없어도 다른 플랫폼은 쓸 수 있게, 기기 목록은 되는 쪽만 모은다.
    """

    def __init__(self, ios=None, android=None, web=None):
        self._made = {"ios": ios, "android": android, "web": web}

    def backend(self, platform: str):
        if self._made.get(platform) is None:
            if platform == "ios":
                self._made[platform] = AxeBackend()
            elif platform == "android":
                from .backend_android import AndroidBackend

                self._made[platform] = AndroidBackend()
            else:
                from .backend_web import WebBackend

                self._made[platform] = WebBackend()
        return self._made[platform]

    def of(self, udid: str):
        return self.backend(platform_of(udid))

    @property
    def axe(self) -> str:
        return self.backend("ios").axe

    def devices(self) -> list[dict]:
        out = []
        for platform in ("ios", "android", "web"):
            try:
                found = self.backend(platform).devices()
            except (SimapError, ImportError):
                continue  # 그 플랫폼의 도구가 없다
            out += [{**d, "platform": platform} for d in found]
        return out

    def input_locks(self, udid: str) -> list[Path]:
        return self.of(udid).input_locks(udid)

    def clear_input_locks(self, udid: str) -> int:
        return self.of(udid).clear_input_locks(udid)

    def boot(self, udid: str) -> None:
        self.of(udid).boot(udid)

    def shutdown(self, udid: str) -> None:
        self.of(udid).shutdown(udid)

    def install(self, udid: str, app_path: str) -> str:
        return self.of(udid).install(udid, app_path)

    def apps(self, udid: str) -> list[dict]:
        return self.of(udid).apps(udid)

    def launch(self, udid: str, bundle: str) -> None:
        self.of(udid).launch(udid, bundle)

    def terminate(self, udid: str, bundle: str) -> None:
        self.of(udid).terminate(udid, bundle)

    def screen(self, udid: str) -> Screen:
        return self.of(udid).screen(udid)

    def screenshot(self, udid: str, path: str) -> None:
        self.of(udid).screenshot(udid, path)

    def tap(self, udid: str, x: float, y: float, hold: float | None = None) -> None:
        self.of(udid).tap(udid, x, y, hold)

    def swipe(self, udid: str, x1: float, y1: float, x2: float, y2: float, seconds: float) -> None:
        self.of(udid).swipe(udid, x1, y1, x2, y2, seconds)

    def type(self, udid: str, text: str) -> None:
        self.of(udid).type(udid, text)

    def press(self, udid: str, button: str) -> None:
        self.of(udid).press(udid, button)
