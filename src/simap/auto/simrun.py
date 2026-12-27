"""좌표로 iOS·Android·웹을 조작하는 독립 실행기.

simap이 만든 좌표 코드(coords.py, pages.py, 스크립트)가 이 파일 하나만 불러 쓴다. 파이썬 표준
라이브러리와 플랫폼별 도구(AXe/simctl, adb, Chrome CDP)로 돌고, simap 패키지는 필요 없다.

    from simrun import *
    launch("dev.simap.demo")
    tap(201, 340, id="add-button")      # 그 자리에 add-button이 올 때까지 기다렸다가 누른다
    tap(201, 340)                        # 확인 없이 좌표만 누른다
    loop(once, until=lambda: visible(id="goal"), times=50, minutes=10)

누르기는 한 번만 보낸다. 눌렀는지 모르는 상태에서 다시 누르지 않는다.
"""

from __future__ import annotations

import glob
import inspect
import json
import os
import shutil
import signal
import subprocess
import sys
import time

__all__ = [
    "SimError", "NotThere", "Finished", "use", "scroll_to", "text_is", "whereami", "launch", "terminate", "tap", "tap_on", "long_press", "swipe", "scroll_down", "scroll_up",
    "type_text", "press_key", "elements", "find", "visible", "read", "wait_visible", "wait_gone",
    "expect_text", "shot", "sleep", "loop", "Page", "Button", "press", "goto", "at", "current", "log",
]

DONE, FAILED, EXHAUSTED, STOPPED = 0, 1, 3, 130
SCROLL_FROM, SCROLL_TO, SCROLL_SECONDS = (0.5, 0.7), (0.5, 0.4), 1.0
KEYS = {"enter": 40, "escape": 41, "backspace": 42, "tab": 43}
BUTTONS = ("home", "lock", "side-button", "siri")


class SimError(Exception):
    """조작이나 확인이 실패했다."""


class NotThere(SimError):
    """기다리던 것이 화면에 없다(요소가 그 자리에 없음, 글자가 다름). 아무것도 누르지 않았다."""

    covered = False  # 있기는 한데 시트나 알림창에 덮여 있어서인지


class Finished(Exception):
    """되풀이를 여기서 끝낸다. loop()가 받아 완료(done=True)나 중단으로 끝낸다."""

    def __init__(self, why: str = "", done: bool = True):
        super().__init__(why)
        self.done = done


_cfg = {"app": None, "udid": None, "axe": None, "size": None, "timeout": 10.0, "settle": 0.3,
        "follow": True, "quiet": False, "shots": "shots", "tag": ""}


def use(*, app=None, udid=None, platform=None, size=None, timeout=None, settle=None, follow=None, quiet=None, shots=None):
    """기본값을 정한다. app은 launch()가 켤 앱, size는 좌표를 잰 화면 크기 (가로, 세로)."""
    given = {"app": app, "udid": udid, "platform": platform, "size": size, "timeout": timeout, "settle": settle,
             "follow": follow, "quiet": quiet, "shots": shots}
    _cfg.update({k: v for k, v in given.items() if v is not None})


def log(text: str) -> None:
    if not _cfg["quiet"]:
        print(text, flush=True)


# 도구 찾기 ------------------------------------------------------------------

def _axe() -> str:
    if _cfg["axe"]:
        return _cfg["axe"]
    found = os.environ.get("SIMAP_AXE")
    if not found:
        bundled = sorted(glob.glob(os.path.expanduser("~/.simap/tools/axe-*/axe")))
        found = bundled[-1] if bundled else shutil.which("axe")
    if not found or not os.path.exists(found):
        raise SimError("AXe를 찾을 수 없습니다. `simap setup`으로 설치하거나, simap이 없으면 AXe(github.com/cameroncooke/AXe)를 "
                       "받아 SIMAP_AXE에 실행 파일의 경로를 넣으세요")
    _cfg["axe"] = found
    return found


def _platform(app: str | None = None):
    explicit = _cfg.get("platform") or os.environ.get("SIMAP_PLATFORM")
    if explicit:
        if explicit not in ("ios", "android", "web"):
            raise SimError(f"모르는 플랫폼: {explicit}")
        return explicit
    device = _cfg.get("udid") or os.environ.get("SIMAP_UDID")
    if device:
        if device.startswith("web:"):
            return "web"
        try:
            uuid.UUID(device)
            return "ios"
        except ValueError:
            return "android"
    app = app or _cfg.get("app") or ""
    return "web" if "/" in app or ":" in app else "ios"


def _backend():
    return AndroidBackend() if _platform() == "android" else WebBackend()


def _udid() -> str:
    if _cfg["udid"]:
        return _cfg["udid"]
    found = os.environ.get("SIMAP_UDID")
    if not found and _platform() != "ios":
        if _platform() == "android":
            backend = AndroidBackend()
            booted = [c[0] for line in _run(backend._cmd("devices")).splitlines()
                      if len(c := line.split()) >= 2 and c[1] == "device"]
        else:
            backend = WebBackend()
            booted = [d for d in PROFILES if backend._port(d) is not None]
        if len(booted) != 1:
            raise SimError("켜진 기기가 없거나 여럿입니다. SIMAP_UDID나 use(udid=...)로 하나를 정하세요")
        found = booted[0]
    if not found:
        data = json.loads(_run(["xcrun", "simctl", "list", "devices", "booted", "-j"]))
        booted = [d["udid"] for items in data.get("devices", {}).values() for d in items if d.get("state") == "Booted"]
        if not booted:
            raise SimError("켜진 시뮬레이터가 없습니다")
        if len(booted) > 1:
            raise SimError("켜진 시뮬레이터가 여럿입니다. SIMAP_UDID나 use(udid=...)로 하나를 정하세요")
        found = booted[0]
    if found.startswith("avd:"):  # 이름으로 적은 에뮬레이터. 잠금과 조작이 같은 기기를 가리키게 시리얼로 바꾼다
        found = AndroidBackend()._serial(found)
    _cfg["udid"] = found
    return found


def _run(cmd: list, *, timeout: float = 60, stdin: str | None = None) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin)
    except subprocess.TimeoutExpired:
        raise SimError(f"명령이 {timeout:.0f}초 안에 끝나지 않았습니다: {os.path.basename(cmd[0])} {cmd[1]}") from None
    except FileNotFoundError:
        raise SimError(f"실행 파일을 찾을 수 없습니다: {cmd[0]}") from None
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        message = lines[-1] if lines else "명령이 실패했습니다"
        if "Input stopped" in message:
            message = "시뮬레이터가 조작을 끝까지 받지 못했습니다. 다시 보내지 않았습니다. 되풀이되면 시뮬레이터를 껐다 켜세요"
        elif "quarantined" in message:
            message = "시뮬레이터 입력이 잠겨 있습니다. 화면을 확인한 뒤 `simap doctor --unlock-input`으로 푸세요"
        raise SimError(message)
    return proc.stdout


# 화면 읽기 ------------------------------------------------------------------

def elements() -> list[dict]:
    """지금 화면의 요소. 각 항목: type, id, label, value, x, y, w, h, enabled."""
    if _platform() != "ios":
        screen = _backend().screen(_udid())
        _cfg["screen"] = (screen.w, screen.h)
        _cfg["layers"] = []
        _same_size()
        return [asdict(e) for e in screen.elements]
    try:
        data = json.loads(_run([_axe(), "describe-ui", "--udid", _udid()], timeout=30))
    except ValueError:
        raise SimError("화면을 읽지 못했습니다 (axe describe-ui의 출력이 JSON이 아님)") from None
    out, seen = [], set()
    layers = _layers(data)
    _cfg["layers"] = [box for _, box in layers]

    def walk(node, layer=None):
        for i, (top, _) in enumerate(layers):
            if node is top:
                layer = i
        frame = node.get("frame") or {}
        kind = node.get("type") or "Other"
        if kind == "Application":
            w, h = float(frame.get("width", 0)), float(frame.get("height", 0))
            if w and h:
                _cfg["screen"] = (w, h)
                _same_size()
        elif node.get("AXUniqueId") or node.get("AXLabel") or node.get("AXValue") not in (None, ""):
            el = {"type": kind, "id": node.get("AXUniqueId") or None, "label": node.get("AXLabel") or None,
                  "value": None if node.get("AXValue") is None else str(node.get("AXValue")),
                  "x": float(frame.get("x", 0)), "y": float(frame.get("y", 0)),
                  "w": float(frame.get("width", 0)), "h": float(frame.get("height", 0)),
                  "enabled": bool(node.get("enabled", True)), "layer": layer}
            key = tuple(el.values())
            if el["w"] > 0 and el["h"] > 0 and key not in seen:
                seen.add(key)
                out.append(el)
        for child in node.get("children") or []:
            walk(child, layer)

    for root in data if isinstance(data, list) else [data]:
        walk(root)
    return out


def _layers(data) -> list:
    """앱 화면을 이루는 층들 [(노드, (x, y, w, h))]. 뒤에 나오는 층이 앞의 층 위에 뜬다.

    시트나 알림창은 밑의 화면과 나란한 묶음으로 뒤에 붙는다. 앱 밑에서 처음으로 갈라지는 이름 없는 묶음들을
    층으로 본다. 구조가 다르면 빈 목록을 돌려주고, 그때는 층으로는 덮임을 판단하지 않는다.
    """
    node = (data[0] if isinstance(data, list) and data else data) or {}
    for _ in range(12):
        kids = node.get("children") or []
        if len(kids) == 1:
            node = kids[0]
            continue
        plain = [k for k in kids if (k.get("type") or "Group") in ("Group", "Other", "Window")
                 and not k.get("AXLabel") and not k.get("AXUniqueId") and k.get("children")]
        if len(kids) < 2 or len(plain) != len([k for k in kids if k.get("children")]):
            return []
        out = []
        for k in plain:
            f = k.get("frame") or {}
            out.append((k, (float(f.get("x", 0)), float(f.get("y", 0)), float(f.get("width", 0)), float(f.get("height", 0)))))
        return out if len(out) >= 2 else []
    return []


def _same_size() -> None:
    want, (w, h) = _cfg["size"], _cfg["screen"]
    if want and (abs(want[0] - w) > 2 or abs(want[1] - h) > 2):
        raise SimError(f"화면 크기가 좌표를 잰 때와 다릅니다 (잰 크기 {want[0]:g}×{want[1]:g}, 지금 {w:g}×{h:g}). "
                       "같은 크기의 기기에서 돌리거나 좌표를 다시 재세요")


def _screen_size() -> tuple[float, float]:
    if "screen" not in _cfg:
        elements()
    if "screen" in _cfg:
        _same_size()
    return _cfg.get("screen") or _cfg["size"] or (402.0, 874.0)


SEL_KEYS = ("id", "label", "label_contains", "type", "value", "nth")


def _matches(el: dict, sel: dict) -> bool:
    for key in ("id", "label", "type"):
        if key in sel and el[key] != sel[key]:
            return False
    if "label_contains" in sel and sel["label_contains"] not in (el["label"] or ""):
        return False
    if "value" in sel and el["value"] != str(sel["value"]):
        return False
    return True


def find(els: list[dict] | None = None, **sel) -> list[dict]:
    """조건(id, label, label_contains, type, value)에 맞는 요소들. nth는 그 가운데 몇 번째."""
    unknown = [k for k in sel if k not in SEL_KEYS]
    if unknown:
        # 모르는 조건을 넘기면 아무 요소나 맞게 된다. 오타를 조용히 넘기지 않는다
        raise SimError(f"모르는 조건: {', '.join(unknown)} (쓸 수 있는 것: {', '.join(SEL_KEYS)})")
    nth = sel.pop("nth", None)
    found = [el for el in (elements() if els is None else els) if _matches(el, sel)]
    if nth is not None:
        return found[nth - 1:nth]
    return found


def _on_screen(el: dict) -> bool:
    """내려서 화면 밖으로 밀려난 요소는 보이지 않는 것으로 친다."""
    w, h = _screen_size()
    cx, cy = el["x"] + el["w"] / 2, el["y"] + el["h"] / 2
    return 0 <= cx <= w and 0 <= cy <= h


def visible(**sel) -> bool:
    """조건에 맞는 요소가 지금 화면 안에 있는지."""
    return any(_on_screen(el) for el in find(**sel))


def read(**sel) -> str | None:
    """요소의 글자(label, 없으면 value). 없으면 None."""
    found = find(**sel)
    if not found:
        return None
    return found[0]["label"] if found[0]["label"] is not None else found[0]["value"]


def _describe(sel: dict) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in sel.items()) or "(조건 없음)"


def _poll(check, timeout: float | None, what: str):
    """check()가 None이 아닌 값을 돌려줄 때까지 기다린다."""
    deadline = time.monotonic() + (_cfg["timeout"] if timeout is None else timeout)
    while True:
        got = check()
        if got is not None:
            return got
        if time.monotonic() >= deadline:
            raise SimError(what)
        time.sleep(0.4)


def wait_visible(timeout: float | None = None, **sel) -> dict:
    try:
        return _poll(lambda: next((el for el in find(**sel) if _on_screen(el)), None), timeout, "")
    except SimError:
        raise NotThere(f"{_describe(sel)} 요소가 나타나지 않았습니다") from None


def wait_gone(timeout: float | None = None, **sel) -> None:
    try:
        _poll(lambda: None if visible(**sel) else True, timeout, "")
    except SimError:
        raise NotThere(f"{_describe(sel)} 요소가 아직 화면에 있습니다") from None


def expect_text(equals: str | None = None, contains: str | None = None, timeout: float | None = None, **sel) -> str:
    """요소의 글자가 기대와 같아질 때까지 기다린다. 읽은 글자를 돌려준다."""
    last = {"shown": "요소가 없습니다"}

    def check():
        for el in find(**sel):
            texts = [t for t in (el["label"], el["value"]) if t is not None]
            if (equals is not None and equals in texts) or (contains is not None and any(contains in t for t in texts)):
                return texts[0] if texts else ""
            last["shown"] = "화면의 글자는 " + " / ".join(f"“{t}”" for t in texts)
        return None

    want = f"“{equals}”" if equals is not None else f"“{contains}” 포함"
    try:
        return _poll(check, timeout, "")
    except SimError:
        raise NotThere(f"{_describe(sel)}: {want}을(를) 기대했지만 {last['shown']}") from None


def text_is(equals: str | None = None, contains: str | None = None, **sel) -> bool:
    """요소의 글자(label이나 value)가 지금 기대와 같은지. 기다리지 않는다."""
    for el in find(**sel):
        texts = [t for t in (el["label"], el["value"]) if t is not None]
        if (equals is not None and equals in texts) or (contains is not None and any(contains in t for t in texts)):
            return True
    return False


# 조작 -----------------------------------------------------------------------

def launch(app: str | None = None, settle: float = 1.0) -> None:
    """앱을 껐다 켠다."""
    app = app or _cfg["app"]
    if not app:
        raise SimError("켤 앱을 모릅니다. launch('번들ID')나 use(app='번들ID')")
    if _platform(app) == "ios":
        _run(["xcrun", "simctl", "launch", "--terminate-running-process", _udid(), app])
    else:
        _backend().launch(_udid(), app)
    _state["page"], _state["scrolled"] = None, 0
    time.sleep(settle)


def terminate(app: str | None = None) -> None:
    if _platform() != "ios":
        _backend().terminate(_udid(), app or _cfg["app"])
        time.sleep(_cfg["settle"])
        return
    try:
        _run(["xcrun", "simctl", "terminate", _udid(), app or _cfg["app"]])
    except SimError:
        pass


def _send_tap(x: float, y: float, hold: float | None = None, what: str = "") -> None:
    if _platform() != "ios":
        _backend().tap(_udid(), x, y, hold)
        time.sleep(_cfg["settle"])
        return
    cmd = [_axe(), "tap", "-x", f"{x:.1f}", "-y", f"{y:.1f}", "--udid", _udid()]
    if hold:
        cmd += ["--hold", f"{hold:g}"]
    log(f"  누름 ({x:g}, {y:g})" + (f" {hold:g}초" if hold else "") + (f"  {what}" if what else ""))
    _run(cmd, timeout=30)
    time.sleep(_cfg["settle"])


def _inside(el: dict, x: float, y: float) -> bool:
    return el["x"] <= x <= el["x"] + el["w"] and el["y"] <= y <= el["y"] + el["h"]


def _center(el: dict) -> tuple[float, float]:
    return el["x"] + el["w"] / 2, el["y"] + el["h"] / 2


def _within(a: dict, b: dict) -> bool:
    return (a["x"] >= b["x"] - 1 and a["y"] >= b["y"] - 1
            and a["x"] + a["w"] <= b["x"] + b["w"] + 1 and a["y"] + a["h"] <= b["y"] + b["h"] + 1)


def _distinct(found: list[dict]) -> list[dict]:
    """버튼과 그 안의 글자처럼 서로 품고 있는 것은 바깥 하나로 센다."""
    return [a for a in found if not any(a is not b and _within(a, b) for b in found)]


COVERS = ("Button", "Link", "CheckBox", "RadioButton", "Switch", "TextField", "SecureTextField", "StaticText",
          "Heading", "Image", "Cell", "MenuItem")


def _covered(els: list[dict], el: dict, x: float, y: float) -> bool:
    """(x, y)에서 el 위에 다른 것이 덮여 있는지.

    시트나 알림창이 떠도 밑에 깔린 화면의 요소는 목록에 남는다. 두 가지로 본다.
    - el이 속한 층보다 뒤의 층(시트, 알림창)이 그 점을 덮고 있다. 시트의 빈 자리여도 덮인 것이다.
    - 목록에서 el보다 뒤에 나오는 요소가 그 점을 품고 el 안에 들어 있지 않다.
    """
    if _platform() == "android":
        return False  # UIAutomator에는 층 정보가 없어 목록 순서로 덮임을 판단하지 않는다.
    if _platform() == "web":
        return any(e["type"] == "Sheet" and _inside(e, x, y) for e in els[els.index(el) + 1:])
    boxes = _cfg.get("layers") or []
    if el.get("layer") is not None:
        for bx, by, bw, bh in boxes[el["layer"] + 1:]:
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return True
    w, h = _screen_size()
    after = False
    for other in els:
        if other is el:
            after = True
        elif after and _inside(other, x, y) and not _within(other, el):
            # 도구 막대 묶음이나 스크롤 막대처럼 화면을 넓게 감싸기만 하는 것은 덮는 것이 아니다
            if other["type"] in ("Sheet", "Alert") or (other["type"] in COVERS and other["w"] * other["h"] < w * h * 0.4):
                return True
    return False


def _crowded(els: list[dict], el: dict, x: float, y: float) -> bool:
    """(x, y)에 el보다 앞에 나오는 다른 요소가 겹쳐 있는지.

    내려서 제목 막대 밑으로 들어간 줄은 막대의 버튼에 가려진다. 막대의 버튼은 목록에서 앞에 나오므로
    뒤의 것이 덮는지만 봐서는 알 수 없다. el의 안쪽 글자나 그림은 el보다 뒤에 나오니 여기에 걸리지 않는다.
    """
    if _platform() != "ios":
        return False
    w, h = _screen_size()
    for other in els:
        if other is el:
            return False
        if _inside(other, x, y) and not _within(el, other) and other["type"] in COVERS \
                and other["w"] * other["h"] < w * h * 0.4:
            return True
    return False


def _tab_top(els: list[dict]) -> float | None:
    if _platform() != "ios":
        return None
    _, h = _screen_size()
    tabs = [el["y"] for el in els if el["type"] == "RadioButton" and el["y"] > h * 0.75]
    return min(tabs) if tabs else None


def _reachable(els: list[dict], found: list[dict], *, room: bool = False) -> list[dict]:
    """가운데가 화면 안에 있고 다른 것에 덮이거나 겹치지 않아, 잰 좌표가 아닌 자리여도 누를 수 있는 것만.

    room은 내려서 들여오는 중일 때: 화면 맨 아래 12%와 탭 막대 자리는 아직 덜 들어온 것으로 본다.
    """
    w, h = _screen_size()
    tabs = _tab_top(els)
    out = []
    for el in _distinct(found):
        cx, cy = _center(el)
        if not (0 <= cx <= w and 0 <= cy <= h) or _covered(els, el, cx, cy) or _crowded(els, el, cx, cy):
            continue
        if _platform() == "ios" and cy < h * 0.12 and el["y"] < h * 0.06:
            continue  # 위로 밀려 제목 막대 밑에 걸친 것. 잰 좌표가 아닌 자리로는 누르지 않는다
        if room and (cy > h * 0.88 or (tabs is not None and cy >= tabs)):
            continue
        out.append(el)
    return out


def _risky_at(x: float, y: float):
    """(x, y)가 위험할 수 있는 버튼의 자리면 그 Button. 적어 둔 좌표 근처이거나, 지금 화면에 보이는 그 요소의 안이다."""
    risky = [b for page in _pages().values() for b in page.buttons().values() if b.danger]
    if not risky:
        return None
    now = elements() if any(b.sel for b in risky) else []
    for b in risky:
        if True:
            if abs(b.point[0] - x) <= 22 and abs(b.point[1] - y) <= 22 and not b.swipes:
                return b
            if b.sel and any(_inside(el, x, y) for el in find(now, **dict(b.sel))):
                return b
    return None


def tap(x: float, y: float, *, timeout: float | None = None, hold: float | None = None,
        follow: bool | None = None, force: bool = False, **sel) -> tuple[float, float]:
    """좌표 (x, y)를 누른다. 실제로 누른 좌표를 돌려준다.

    조건(id=, label=, type=…)을 주면 그 요소가 그 자리에 있을 때까지 기다렸다가 누른다. 화면이 아직
    안 바뀌었거나 다른 화면이면 엉뚱한 곳을 누르지 않고 실패한다. 요소가 화면에는 있는데 자리가
    달라졌으면 follow=True(기본)일 때 새 자리를 누르고 알려 준다. follow=False이면 실패한다.
    """
    if not sel:
        _screen_size()  # 확인할 요소가 없어도, 좌표를 잰 화면 크기와 같은지는 본다
        risky = _risky_at(x, y)
        if risky is not None and not force:
            raise SimError(f"({x:g}, {y:g})은(는) 위험할 수 있는 버튼 {risky!r}의 자리라 누르지 않았습니다. "
                           f"정말 누르려면 press({risky!r}, force=True)")
        _send_tap(x, y, hold)
        return x, y
    follow = _cfg["follow"] if follow is None else follow
    deadline = time.monotonic() + (_cfg["timeout"] if timeout is None else timeout)
    elsewhere = None  # 조건에 맞는 요소가 다른 자리에 있을 때 그 가운데 좌표
    while True:
        now = elements()
        found = find(now, **dict(sel))
        here = [el for el in found if _inside(el, x, y)]
        if any(not _covered(now, el, x, y) for el in here):
            at_xy = (x, y)
            break
        hidden = bool(here)  # 그 자리에 있기는 한데 시트나 알림창에 덮여 있다
        spots = [_center(el) for el in _reachable(now, found)]
        # 화면이 바뀌는 도중일 수 있으니, 두 번 이어서 같은 자리에 있을 때만 자리가 바뀐 것으로 본다
        if len(spots) == 1 and elsewhere == spots[0]:
            if not follow:
                raise NotThere(f"{_describe(sel)} 요소의 자리가 ({x:g}, {y:g})에서 ({spots[0][0]:g}, {spots[0][1]:g})로 "
                               "바뀌었습니다. 좌표를 다시 재세요")
            log(f"  자리가 바뀜: {_describe(sel)} ({x:g}, {y:g}) → ({spots[0][0]:g}, {spots[0][1]:g})")
            at_xy = spots[0]
            break
        elsewhere = spots[0] if len(spots) == 1 else None
        if time.monotonic() >= deadline:
            if len(spots) > 1:
                raise NotThere(f"({x:g}, {y:g}) 자리에 {_describe(sel)} 요소가 없고, 다른 자리에는 {len(spots)}개가 있어 "
                               "어느 것인지 알 수 없습니다. 누르지 않았습니다")
            if hidden:
                err = NotThere(f"({x:g}, {y:g}) 자리의 {_describe(sel)} 요소가 다른 것(시트나 알림창)에 덮여 있습니다. "
                               "누르지 않았습니다")
                err.covered = True
                raise err
            raise NotThere(f"({x:g}, {y:g}) 자리에 {_describe(sel)} 요소가 없습니다. 화면이 다르거나 아직 뜨지 않았습니다")
        time.sleep(0.4)
    _send_tap(*at_xy, hold, _describe(sel))
    return at_xy


def tap_on(timeout: float | None = None, **sel) -> tuple[float, float]:
    """좌표 없이, 조건에 맞는 요소를 찾아 그 가운데를 누른다. 누른 좌표를 돌려준다."""
    def one():
        now = elements()
        hits = _reachable(now, find(now, **dict(sel)))
        return hits[0] if len(hits) == 1 else None

    try:
        el = _poll(one, timeout, "")
    except SimError:
        raise NotThere(f"{_describe(sel)} 요소가 화면에 없거나 하나로 정해지지 않습니다. 누르지 않았습니다") from None
    x, y = _center(el)
    _send_tap(x, y)
    return x, y


def long_press(x: float, y: float, seconds: float = 1.0, **sel) -> tuple[float, float]:
    return tap(x, y, hold=seconds, **sel)


def swipe(x1: float, y1: float, x2: float, y2: float, seconds: float = 0.3) -> None:
    if _platform() != "ios":
        _backend().swipe(_udid(), x1, y1, x2, y2, seconds)
        time.sleep(_cfg["settle"])
        return
    _screen_size()
    _run([_axe(), "swipe", "--start-x", f"{x1:.1f}", "--start-y", f"{y1:.1f}", "--end-x", f"{x2:.1f}",
          "--end-y", f"{y2:.1f}", "--duration", f"{seconds:g}", "--udid", _udid()], timeout=30 + seconds)
    time.sleep(_cfg["settle"])


def scroll_down(times: int = 1) -> None:
    """탐색과 같은 거리만큼 화면을 아래로 내린다."""
    w, h = _screen_size()
    for _ in range(times):
        swipe(SCROLL_FROM[0] * w, SCROLL_FROM[1] * h, SCROLL_TO[0] * w, SCROLL_TO[1] * h, SCROLL_SECONDS)
        _state["scrolled"] += 1


def scroll_up(times: int = 1) -> None:
    w, h = _screen_size()
    for _ in range(times):
        swipe(SCROLL_TO[0] * w, SCROLL_TO[1] * h, SCROLL_FROM[0] * w, SCROLL_FROM[1] * h, SCROLL_SECONDS)
        _state["scrolled"] = max(0, _state["scrolled"] - 1)


_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = ["ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅗㅏ", "ㅗㅐ", "ㅗㅣ", "ㅛ", "ㅜ", "ㅜㅓ", "ㅜㅔ", "ㅜㅣ",
         "ㅠ", "ㅡ", "ㅡㅣ", "ㅣ"]
_JONG = ["", "ㄱ", "ㄲ", "ㄱㅅ", "ㄴ", "ㄴㅈ", "ㄴㅎ", "ㄷ", "ㄹ", "ㄹㄱ", "ㄹㅁ", "ㄹㅂ", "ㄹㅅ", "ㄹㅌ", "ㄹㅍ", "ㄹㅎ", "ㅁ",
         "ㅂ", "ㅂㅅ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]


def _keystrokes(text: str) -> str:
    """한글 음절을 두벌식 낱자 순서로 푼다. 시뮬레이터는 낱자를 차례로 받아 조합한다."""
    out = []
    for ch in text:
        code = ord(ch) - 0xAC00
        out.append(_CHO[code // 588] + _JUNG[(code % 588) // 28] + _JONG[code % 28] if 0 <= code < 11172 else ch)
    return "".join(out)


def type_text(text: str) -> None:
    if _platform() != "ios":
        _backend().type(_udid(), text)
        time.sleep(_cfg["settle"])
        return
    """커서가 있는 입력칸에 글자를 넣는다. 한글은 시뮬레이터 키보드에 한국어(두벌식)가 있어야 한다."""
    _run([_axe(), "type", "--stdin", "--udid", _udid()], stdin=_keystrokes(text), timeout=60)
    time.sleep(_cfg["settle"])


def press_key(name: str) -> None:
    if _platform() != "ios":
        _backend().press(_udid(), name)
        time.sleep(_cfg["settle"])
        return
    """home, lock, enter, backspace, escape, tab."""
    if name in KEYS:
        _run([_axe(), "key", str(KEYS[name]), "--udid", _udid()], timeout=30)
    elif name in BUTTONS:
        _run([_axe(), "button", name, "--udid", _udid()], timeout=30)
    else:
        raise SimError(f"누를 수 있는 것: {', '.join((*BUTTONS, *KEYS))}")
    time.sleep(_cfg["settle"])


def shot(name: str = "shot") -> str:
    """스크린샷을 shots 폴더에 남기고 경로를 돌려준다."""
    os.makedirs(_cfg["shots"], exist_ok=True)
    path = os.path.join(_cfg["shots"], f"{_cfg['tag']}{name}.png")
    if _platform() != "ios":
        _backend().screenshot(_udid(), path)
        return path
    _run([_axe(), "screenshot", "--udid", _udid(), "--output", path], timeout=30)
    return path


def sleep(seconds: float) -> None:
    time.sleep(seconds)


# 화면(페이지)과 이동 ---------------------------------------------------------

_state = {"page": None, "scrolled": 0}


class Button:
    """화면의 한 자리. point는 (x, y), swipes는 맨 위에서 몇 번 내린 자리의 좌표인지.

    to는 누르면 가는 화면(Page 클래스의 이름), sel은 그 자리에 있어야 할 요소의 조건이다.
    danger=True인 버튼은 press(..., force=True)로만 눌린다. assumed=True는 가는 화면을 눌러 보지 않고
    비슷한 화면에서 미루어 적은 것이라, goto가 길을 찾을 때는 쓰지 않는다.
    """

    def __init__(self, point, *, to=None, swipes=0, danger=False, assumed=False, note="", **sel):
        self.point, self.to, self.swipes, self.danger, self.note, self.sel = tuple(point), to, swipes, danger, note, sel
        self.assumed = assumed  # 가는 화면을 눌러 보지 않고 비슷한 화면에서 미루어 적었다
        self.name, self.page = "", None

    def __set_name__(self, owner, name):
        self.name, self.page = name, owner

    def __repr__(self):
        return f"{self.page.__name__ if self.page else '?'}.{self.name}"


class Page:
    """한 화면. id는 지도의 화면 번호, anchor는 이 화면에 왔음을 알려 주는 요소의 조건."""

    id = ""
    title = ""
    anchor: dict | None = None
    start = False

    @classmethod
    def buttons(cls) -> dict:
        return {k: v for k, v in vars(cls).items() if isinstance(v, Button)}

    @classmethod
    def here(cls) -> bool:
        return bool(cls.anchor) and visible(**cls.anchor)


def _pages() -> dict:
    found, todo = {}, list(Page.__subclasses__())
    while todo:
        cls = todo.pop()
        found[cls.__name__] = cls
        todo.extend(cls.__subclasses__())
    return found


def current():
    """지금 있는 화면(Page 클래스). 기억하는 것이 없으면 화면을 읽어 알아본다. 알 수 없으면 None."""
    return _state["page"] or whereami()


def whereami():
    """화면을 읽어 지금 어느 화면인지 알아본다. 하나로 정해지면 그 Page를 기억하고 돌려준다. 아니면 None."""
    hits = []
    for page in _pages().values():
        if not page.anchor:
            continue
        try:
            at(page, 0)
            hits.append(page)
        except NotThere:
            pass
    _state["page"] = hits[0] if len(hits) == 1 else None
    _state["maybe"] = hits if len(hits) > 1 else []  # 표시가 같은 화면이 여럿이라 하나로 못 정했다
    return _state["page"]


def at(page, timeout: float | None = None) -> None:
    """page 화면에 왔는지 확인하고, 지금 화면으로 기억한다.

    그 화면의 표시(anchor)가 화면 안에 있고 다른 것에 덮여 있지 않아야 한다. 시트나 알림창이 아닌 화면은
    알림창이 떠 있으면 그 화면에 있는 것으로 치지 않는다.
    """
    why = {"text": ""}

    def there():
        now = elements()
        if not getattr(page, "overlay", False) and any(el["type"] in ("Sheet", "Alert") for el in now):
            why["text"] = "알림창이 떠 있음"
            return None
        if not page.anchor:
            return True
        found = [el for el in find(now, **dict(page.anchor)) if _on_screen(el)]
        if not found:
            why["text"] = f"{_describe(page.anchor)} 요소가 없음"
            return None
        if all(_covered(now, el, *_center(el)) for el in found):
            why["text"] = f"{_describe(page.anchor)} 요소가 다른 것에 덮여 있음"
            return None
        top = len(_cfg.get("layers") or []) - 1
        if not getattr(page, "overlay", False) and all((el.get("layer") is not None and el["layer"] < top) for el in found):
            why["text"] = "그 위에 시트나 알림창이 떠 있음"
            return None
        return True

    try:
        _poll(there, timeout, "")
    except SimError:
        raise NotThere(f"‘{page.title}’ 화면이 아닙니다 ({why['text']})") from None
    if _state["page"] is not page:
        _state["scrolled"] = 0
    _state["page"] = page


def press(button: Button, *, force: bool = False, timeout: float | None = None):
    """버튼을 누르고, 가는 화면이 정해져 있으면 도착을 확인한다. 도착한 화면을 돌려준다.

    누르기 전에 매번 그 버튼의 화면에 있는지 확인한다. 기억하고 있는 화면을 믿지 않는다.
    """
    if button.danger and not force:
        raise SimError(f"{button!r}은(는) 위험할 수 있는 버튼이라 누르지 않았습니다. 정말 누르려면 press(..., force=True)")
    if button.page is not None:
        at(button.page, timeout)
        if not button.page.anchor and not button.sel:
            log(f"  확인 없이 누름: {button!r} (화면도 요소도 확인할 것이 없습니다)")
    log(f"  {button!r}")
    need = button.swipes - _state["scrolled"]
    if need > 0:
        scroll_down(need)
    elif need < 0:
        scroll_up(-need)
    try:
        tap(*button.point, timeout=2.0 if button.sel else timeout, **button.sel)
    except NotThere as e:
        # 아무것도 누르지 않은 경우만 다시 찾는다. 누르기를 보내다 난 오류는 그대로 올린다.
        # 덮여 있을 때는 찾으려고 화면을 밀지 않는다(위에 뜬 시트가 밀린다)
        if e.covered or not (button.sel and _cfg["follow"]):
            raise
        _seek(button)  # 내린 거리가 기억과 달랐다. 맨 위부터 내려가며 찾아 누른다
    if button.to:
        target = _pages().get(button.to)
        if target is None:
            raise SimError(f"{button!r}이(가) 가는 화면 {button.to}이(가) 정의돼 있지 않습니다")
        at(target, timeout)
        return target
    return _state["page"]


def scroll_to(max: int = 10, **sel) -> dict:
    """조건에 맞는 요소가 누를 수 있는 자리에 올 때까지 아래로 내린다(끝까지 가도 없으면 위로도 찾는다). 그 요소를 돌려준다.

    조건에 맞는 것이 화면에 둘 이상이면 어느 것인지 알 수 없어 실패한다(nth로 정할 수 있다).
    """
    def pick(now, at_end=False):
        hits = _reachable(now, find(now, **dict(sel)), room=not at_end)
        if len(hits) > 1:
            raise NotThere(f"{_describe(sel)} 조건에 맞는 요소가 화면에 {len(hits)}개입니다. 하나로 좁히세요")
        return hits[0] if hits else None

    key = lambda els: [(e["id"], e["label"], round(e["y"])) for e in els]  # noqa: E731
    now = elements()
    for n in range(max + 1):
        el = pick(now)
        if el is not None:
            return el
        if n == max:
            raise NotThere(f"{max}번 내렸지만 {_describe(sel)} 요소가 보이지 않습니다. 끝까지 내리지 못해 위쪽은 "
                           "찾아보지 않았습니다. 위에 있을 수 있으면 scroll_up() 뒤에 다시 찾으세요")
        before = key(now)
        scroll_down(1)
        now = elements()
        if before == key(now):
            el = pick(now, at_end=True)  # 끝까지 내려왔다. 탭 막대 위에 보이면 그것으로 충분하다
            if el is not None:
                return el
            break
    for _ in range(max):  # 이미 지나쳐 내려와 있었을 수 있다. 위로 올라가며 한 번 더 찾는다
        before = key(now)
        scroll_up(1)
        now = elements()
        el = pick(now)
        if el is not None:
            return el
        if before == key(now):
            break
    raise NotThere(f"끝까지 내리고 다시 올려 봤지만 {_describe(sel)} 요소가 없습니다")


def _seek(button: Button) -> None:
    key = lambda els: [(e["id"], e["label"], round(e["y"])) for e in els]  # noqa: E731
    before = key(elements())
    for _ in range(12):  # 지금 얼마나 내려와 있는지 모른다. 맨 위로 올린 뒤 찾는다
        scroll_up(1)
        now = key(elements())
        if now == before:
            break
        before = now
    _state["scrolled"] = 0
    x, y = _center(scroll_to(**button.sel))
    log(f"  찾아서 누름: {button!r} ({x:g}, {y:g})")
    _send_tap(x, y)


def _route(src, dst, assumed: bool = False) -> list[Button] | None:
    pages = _pages()
    seen, queue = {src}, [(src, [])]
    while queue:
        page, path = queue.pop(0)
        if page is dst:
            return path
        for b in page.buttons().values():
            nxt = pages.get(b.to) if b.to else None
            if nxt is not None and nxt not in seen and not b.danger and (assumed or not b.assumed):
                seen.add(nxt)
                queue.append((nxt, path + [b]))
    return None


def goto(page, *, relaunch: bool | None = None, assumed: bool = False):
    """page 화면까지 간다. 지금 화면에서 길이 있으면 그 길로, 없으면 앱을 다시 켜서 처음 화면부터 간다.

    탐색이 실제로 눌러 본 길만 쓴다. assumed=True이면 비슷한 화면에서 미루어 적은 길도 쓴다
    (도착은 그래도 확인한다).
    """
    here = _state["page"]
    if here is None and not relaunch:
        here = whereami()  # 새로 돌린 스크립트여도, 앱이 이미 어느 화면에 있으면 거기서 이어 간다
        if here is None:  # 표시가 같은 화면이 여럿이면, 그 가운데 길이 있는 화면에 있는 것으로 본다
            if page in _state.get("maybe", []):
                _state["page"] = page
                return page
            here = _state["page"] = next((m for m in _state.get("maybe", [])
                                          if _route(m, page, assumed) is not None), None)
    if here is not None and not relaunch:
        try:
            at(here, 2.0)  # 기억하는 화면에 정말 있는지 본다. 사람이 만졌거나 tap()으로 옮겨 갔을 수 있다
        except NotThere:
            here = _state["page"] = None
    path = _route(here, page, assumed) if here is not None and not relaunch else None
    if path is None:
        if relaunch is False:
            where = f"지금 화면(‘{here.title}’)에서" if here is not None else "지금 화면이 어디인지 알 수 없어"
            raise SimError(f"{where} ‘{page.title}’까지 가는 길을 찾지 못했습니다. relaunch=False를 빼면 앱을 다시 켜서 "
                           "처음 화면부터 갑니다" + ("" if assumed else ". 미루어 적은 길까지 쓰려면 assumed=True"))
        start = next((p for p in _pages().values() if p.start), None)
        if start is None:
            raise SimError("처음 화면(start = True)이 정의돼 있지 않습니다")
        path = _route(start, page, assumed)
        if path is None:
            raise SimError(f"‘{page.title}’까지 가는 길이 지도에 없습니다" + ("" if assumed else
                           ". 미루어 적은 길까지 쓰려면 goto(화면, assumed=True)"))
        log(f"  지금 화면에서 ‘{page.title}’까지 가는 길을 몰라 앱을 다시 켭니다")
        launch()
        at(start)
    for b in path:
        press(b)
    return page


# 되풀이 ---------------------------------------------------------------------

def _device_lock() -> str | None:
    """한 기기에서 실행 하나만 돌게 잡는다(simap과 같은 잠금 파일). 잡았으면 그 파일의 경로.

    simap auto run이 돌린 것이면 simap이 이미 잡고 있으니 다시 잡지 않는다.
    """
    folder = os.path.join(os.path.expanduser("~"), ".simap", "locks")
    path = os.path.join(folder, f"{re.sub(r'[^A-Za-z0-9_.-]', '_', _udid())}.lock")
    for _ in range(2):
        try:
            os.makedirs(folder, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(path, encoding="utf-8") as f:
                    info = json.load(f)
                pid = int(info.get("pid") or 0)
            except (OSError, ValueError, TypeError):
                info, pid = {}, 0
            if pid == os.getppid():
                return None
            alive = False
            if pid:
                try:
                    os.kill(pid, 0)
                    alive = True
                except ProcessLookupError:
                    pass
                except PermissionError:
                    alive = True
            if alive:
                raise SimError(f"이 기기에는 이미 실행 중인 것이 있습니다: '{info.get('owner', '다른 실행')}' (pid {pid}). "
                               f"끝나기를 기다리거나 먼저 멈추세요(직접 돌린 스크립트는 kill -INT {pid})")
            try:
                os.unlink(path)  # 죽은 프로세스가 남긴 잠금
            except OSError:
                pass
            continue
        except OSError:
            return None  # 잠금을 둘 곳이 없으면 잠금 없이 돈다
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "owner": f"{os.path.basename(sys.argv[0]) or '스크립트'} (직접 실행)"}, f)
        return path
    return None


def _pid_file() -> str | None:
    """직접 돌린 스크립트도 simap auto stop이 찾을 수 있게 pid를 적어 둔다. 이미 있으면(simap이 돌렸으면) 두지 않는다."""
    script = os.path.abspath(sys.argv[0] or "")
    if not script.endswith(".py") or not os.path.isfile(script):
        return None
    folder = os.path.join(os.path.dirname(script), "runs")
    path = os.path.join(folder, "." + os.path.basename(script)[:-3] + ".pid")
    try:
        os.makedirs(folder, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            with open(path, encoding="utf-8") as f:
                os.kill(int(f.read()), 0)
            return None  # 살아 있는 다른 실행(또는 우리를 돌린 simap)이 적은 것
        except (OSError, ValueError):
            pass
        try:
            fd = os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY)
        except OSError:
            return None
    except OSError:
        return None
    with os.fdopen(fd, "w") as f:
        f.write(str(os.getpid()))
    return path


def loop(once, *, until=None, times: int | None = None, minutes: float | None = None, pause: float = 0.0,
         keep_going: bool = False, before=None, goal: bool = False) -> int:
    """once()를 끝나는 조건까지 되풀이한다. 종료 코드를 돌려준다(0 완료, 1 실패, 3 조건을 못 채움, 130 중단).

    simap의 루프와 같은 규칙이다.
    until: 회차를 시작하기 전마다 불러, 참이면 완료로 끝낸다(예: lambda: visible(id="goal")).
           처음부터 참이면 한 번도 돌지 않는다.
    times / minutes: 횟수와 시간 한도. until도 goal도 없으면 한도를 채운 것이 완료다(실패한 회차가 있으면 실패).
           until이나 goal이 있으면 한도에 닿은 것은 조건을 못 채운 것(3)이다.
    goal: once()가 raise Finished(...)로 끝내는 것이 목표일 때 True.
    keep_going: 회차가 실패해도 다음 회차로 넘어간다.
    """
    if until is None and times is None and minutes is None:
        raise SimError("끝나는 조건이 없습니다. until, times, minutes 가운데 하나는 주세요")
    started = time.monotonic()
    stamp = time.strftime("%m%d-%H%M%S")  # 실패 화면의 이름에 붙인다. 다음 실행이 덮어쓰지 않게
    ok = failed = n = 0
    held = {"on": False}

    def interrupt(signum, frame):
        if not held["on"]:  # 멈춤 신호가 겹쳐 와도 마무리(끝 줄 적기)는 한 번만 끊긴다
            held["on"] = True
            raise KeyboardInterrupt

    try:
        old = signal.signal(signal.SIGINT, interrupt)
        old_term = signal.signal(signal.SIGTERM, interrupt)  # kill로 멈춰도 끝 줄을 남긴다
    except ValueError:  # 주 스레드가 아니다
        old = old_term = None
    pid_file = _pid_file()
    lock = None
    try:
        takes_n = any(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
                      for p in inspect.signature(once).parameters.values())
    except (TypeError, ValueError):
        takes_n = False
    unmet = "조건이 채워지지 않았습니다" if until else "끝내기 스텝이 성공하지 못했습니다"

    def finish(code: int, why: str) -> int:
        spent = time.monotonic() - started
        log(f"끝: {why} · {n}회 가운데 성공 {ok}, 실패 {failed} · {spent:.0f}초")
        return code

    def limit(reached: str, but: str) -> int:
        if until or goal:
            return finish(EXHAUSTED, f"{but} {unmet}")
        return finish(FAILED if failed else DONE, reached)

    try:
        lock = _device_lock()
        if before:
            before()
        rested = 0
        while True:
            if until is not None:
                try:
                    if until():
                        return finish(DONE, "조건이 채워졌습니다")
                except SimError as e:
                    log(f"조건을 확인하지 못했습니다: {e}")
                    if not keep_going:
                        return finish(FAILED, "조건을 확인하지 못해 멈췄습니다")
            if times is not None and n >= times:
                return limit(f"{times}회를 마쳤습니다", f"{times}회를 다 돌았지만")
            if minutes is not None and time.monotonic() - started >= minutes * 60:
                return limit(f"{minutes:g}분 한도까지 돌았습니다", f"{minutes:g}분이 지났지만")
            if pause and rested < n:
                rested = n
                time.sleep(pause)
                continue  # 쉰 뒤에는 끝나는 조건을 처음부터 다시 본다
            n += 1
            _cfg["tag"] = f"{n}-"
            t0 = time.monotonic()
            try:
                once(n) if takes_n else once()
                ok += 1
                log(f"{n}회차 성공 ({time.monotonic() - t0:.1f}초)")
            except Finished as e:
                ok += 1
                return finish(DONE if e.done else STOPPED, str(e) or "스크립트가 끝냈습니다")
            except SimError as e:
                failed += 1
                log(f"{n}회차 실패: {e}")
                try:
                    log(f"  실패한 화면: {shot('fail-' + stamp)}")
                except SimError:
                    pass
                if not keep_going:
                    return finish(FAILED, "실패해서 멈췄습니다")
    except KeyboardInterrupt:
        return finish(STOPPED, "중단했습니다")
    except SimError as e:
        log(f"시작하지 못했습니다: {e}")
        return FAILED
    finally:
        _cfg["tag"] = ""
        if lock:
            try:
                os.unlink(lock)
            except OSError:
                pass
        if pid_file:
            try:
                os.unlink(pid_file)
            except OSError:
                pass
        if old is not None:
            signal.signal(signal.SIGINT, old)
            signal.signal(signal.SIGTERM, old_term)


if __name__ == "__main__":
    print(__doc__)
    sys.exit(0)

# 독립 실행용 사본. 파서와 CDP 동작은 backend_android/backend_web와 동등성 검사한다.
import re
import shlex
import uuid
import base64
import socket
import struct
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import dataclass, asdict, replace

@dataclass(frozen=True)
class Element:
    type: str
    id: str | None
    label: str | None
    value: str | None
    x: float
    y: float
    w: float
    h: float
    enabled: bool = True

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Screen:
    w: float
    h: float
    elements: tuple[Element, ...]
    app: str | None = None  # 앞에 떠 있는 앱의 이름. 모르면 None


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
        raise SimError(f'Android 화면 XML을 읽지 못했습니다: {e}') from e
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

    def _cmd(self, *args):
        if not self._adb:
            raise SimError('adb를 찾을 수 없습니다. SIMAP_ADB를 지정하세요')
        return [self._adb, *args]

    def _serial(self, udid):
        if not udid.startswith('avd:'):
            return udid
        for d in self.devices():
            if d['booted'] and d['name'] == udid[4:]:
                return d['udid']
        raise SimError(f'켜진 AVD가 없습니다: {udid}')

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
            name = self._shell(serial, 'getprop', 'ro.product.model').strip()
            if serial.startswith('emulator-'):
                try:
                    name = _run(self._cmd('-s', serial, 'emu', 'avd', 'name')).splitlines()[0]
                except SimError:
                    name = self._shell(serial, 'getprop', 'ro.boot.qemu.avd_name').strip() or name
            version = self._shell(serial, 'getprop', 'ro.build.version.release').strip()
            out.append(dict(udid=serial, name=name, os=f'Android {version}', booted=True, platform='android'))
        if self._emulator:
            for name in _run([self._emulator, '-list-avds']).splitlines():
                if name and not any(d['name'] == name for d in out):
                    out.append(dict(udid='avd:' + name, name=name, os='Android', booted=False, platform='android'))
        return out




    def launch(self, udid, bundle):
        self.terminate(udid, bundle)
        raw = self._shell(udid, 'cmd', 'package', 'resolve-activity', '--brief', '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER', bundle)
        component = next((s.strip() for s in raw.splitlines() if re.fullmatch(r'[\w.]+/[\w.$]+', s.strip())), None)
        if not component:
            raise SimError(f'실행할 LAUNCHER가 없습니다: {bundle}')
        result = self._shell(udid, 'am', 'start', '-W', '-n', component)
        if 'Error:' in result or 'Exception' in result:
            raise SimError(f'앱 실행 실패: {result.strip()}')

    def terminate(self, udid, bundle):
        self._shell(udid, 'am', 'force-stop', bundle)

    def screen(self, udid):
        serial = self._serial(udid)
        for attempt in range(3):
            try:
                try:
                    raw = _run(self._cmd('-s', serial, 'exec-out', 'uiautomator', 'dump', '/dev/tty'))
                    screen = parse_android_tree(raw)
                except SimError:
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
            except SimError:
                if attempt == 2:
                    raise
                time.sleep(.25)

    def screenshot(self, udid, path):
        try:
            proc = subprocess.run(self._cmd('-s', self._serial(udid), 'exec-out', 'screencap', '-p'), capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SimError(f'Android 스크린샷 명령 실패: {e}') from e
        if proc.returncode or not proc.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
            raise SimError('Android 스크린샷을 PNG로 받지 못했습니다')
        try:
            Path(path).write_bytes(proc.stdout)
        except OSError as e:
            raise SimError(f'스크린샷 저장 실패: {e}') from e

    def tap(self, udid, x, y, hold=None):
        if hold:
            self.swipe(udid, x, y, x, y, hold)
        else:
            self._shell(udid, 'input', 'tap', round(x), round(y))

    def swipe(self, udid, x1, y1, x2, y2, seconds):
        self._shell(udid, 'input', 'swipe', round(x1), round(y1), round(x2), round(y2), round(seconds * 1000))

    def type(self, udid, text):
        if not text.isascii():
            raise SimError('Android 비ASCII 입력은 아직 지원하지 않습니다')
        # 한 글자씩 보내면 input text의 %s 치환이 리터럴 "%s"를 훼손하지 않는다.
        for char in text:
            if char in '\n\t':
                self.press(udid, 'enter' if char == '\n' else 'tab')
            elif ord(char) < 32 or ord(char) == 127:
                raise SimError('지원하지 않는 ASCII 제어 문자입니다')
            else:
                self._shell(udid, 'input', 'text', '%s' if char == ' ' else char)

    def press(self, udid, button):
        keys = dict(home=3, back=4, recent=187, lock=26, enter=66, escape=111, backspace=67, tab=61)
        if button not in keys:
            raise SimError(f'Android에서 지원하지 않는 버튼입니다: {button}')
        self._shell(udid, 'input', 'keyevent', keys[button])



HOME = Path.home() / ".simap" / "web"
PROFILES = {
    "web:desktop": {"name": "웹 브라우저 (데스크톱)", "w": 1280, "h": 800, "mobile": False},
    "web:mobile": {"name": "웹 브라우저 (모바일)", "w": 390, "h": 844, "mobile": True},
}
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
WEB_KEYS = {  # press 스텝의 이름 → (key, code, 가상 키코드, 글자)
    "enter": ("Enter", "Enter", 13, "\r"),
    "escape": ("Escape", "Escape", 27, ""),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "tab": ("Tab", "Tab", 9, ""),
}

# 화면의 요소를 simap의 요소 모양으로 뽑는다. 문서 순서대로, 화면 밖에 있어도 자리가 있으면 넣는다.
READ_JS = r"""
(() => {
  const out = [];
  const seen = new Set();
  const text = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 120);
  const shown = (el) => {
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none" && Number(st.opacity) > 0.01;
  };
  const kind = (el) => {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute("role") || "").toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "dialog" || role === "dialog" || role === "alertdialog") return "Sheet";
    if (role === "tab" || role === "radio" || (tag === "input" && type === "radio")) return "RadioButton";
    if (role === "switch") return "Switch";
    if (role === "checkbox" || (tag === "input" && type === "checkbox")) return "CheckBox";
    if (tag === "input" && type === "range") return "Slider";
    if (tag === "input" && type === "password") return "SecureTextField";
    if (tag === "input" && ["button", "submit", "reset", "image"].includes(type)) return "Button";
    if (tag === "input" && type !== "hidden") return "TextField";
    if (tag === "textarea" || el.isContentEditable) return "TextField";
    if (tag === "button" || role === "button" || tag === "summary" || tag === "select") return "Button";
    if (tag === "a" && el.hasAttribute("href")) return "Link";
    if (role === "link") return "Link";
    if (/^h[1-6]$/.test(tag) || role === "heading") return "Heading";
    if (tag === "img" || role === "img") return "Image";
    return null;
  };
  const labelOf = (el, k) => {
    const aria = el.getAttribute("aria-label");
    if (aria) return text(aria);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const t = text(by.split(/\s+/).map((i) => (document.getElementById(i) || {}).innerText || "").join(" "));
      if (t) return t;
    }
    if (["TextField", "SecureTextField", "CheckBox", "RadioButton", "Switch", "Slider"].includes(k) && el.labels && el.labels.length)
      return text(el.labels[0].innerText);
    if (k === "TextField" || k === "SecureTextField") return text(el.getAttribute("placeholder") || el.getAttribute("title"));
    if (k === "Sheet") {
      const h = el.querySelector("h1,h2,h3,[role=heading]");
      return text(h ? h.innerText : el.getAttribute("title"));
    }
    if (k === "Image") return text(el.getAttribute("alt") || el.getAttribute("title"));
    if (el.tagName === "INPUT") return text(el.value || el.getAttribute("title"));
    if (el.tagName === "SELECT") return text(el.getAttribute("title") || el.name);
    return text(el.innerText || el.getAttribute("title") || el.getAttribute("alt"));
  };
  const valueOf = (el, k) => {
    if (k === "RadioButton") return (el.checked || el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-checked") === "true") ? "1" : "0";
    if (k === "CheckBox" || k === "Switch") return (el.checked || el.getAttribute("aria-checked") === "true") ? "1" : "0";
    if (k === "TextField" || k === "Slider") return el.isContentEditable ? text(el.innerText) : String(el.value ?? "");
    if (k === "SecureTextField") return el.value ? "•".repeat(el.value.length) : "";
    if (el.tagName === "SELECT") return text((el.selectedOptions[0] || {}).innerText);
    const pressed = el.getAttribute("aria-pressed");
    if (pressed) return pressed === "true" ? "1" : "0";
    return null;
  };
  const push = (el, k, label, value) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || !shown(el)) return;
    const id = el.getAttribute("data-testid") || el.id || el.getAttribute("name") || null;
    if (!id && !label && (value === null || value === "")) return;
    const enabled = !(el.disabled || el.getAttribute("aria-disabled") === "true" || el.closest("[inert]"));
    out.push({type: k, id, label: label || null, value, x: r.x, y: r.y, w: r.width, h: r.height, enabled});
  };
  const inControl = (el) => el.closest("button,a[href],[role=button],[role=link],[role=tab],summary,h1,h2,h3,h4,h5,h6,[role=heading],select,label");
  const walk = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (seen.has(el)) continue;
      seen.add(el);
      const tag = el.tagName.toLowerCase();
      if (["script", "style", "noscript", "template", "option", "head", "meta", "link", "title"].includes(tag)) continue;
      const k = kind(el);
      if (k) {
        push(el, k, labelOf(el, k), valueOf(el, k));
      } else {
        // 글자만 있는 요소: 버튼·링크·제목 안의 글자는 그 요소가 이미 대표한다
        const own = text([...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.nodeValue).join(" "));
        if (own && !inControl(el)) push(el, "StaticText", own, null);
        else if (!own && (el.id || el.getAttribute("data-testid")) && !el.children.length) push(el, "Other", null, null);
      }
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
  return JSON.stringify({w: innerWidth, h: innerHeight, app: location.host || location.href, url: location.href,
                         title: document.title, ready: document.readyState, elements: out});
})()
"""


def find_chrome() -> str | None:
    env = os.environ.get("SIMAP_CHROME")
    if env:
        return env if Path(env).exists() else None
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(path).exists():
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def parse_web_tree(data: dict) -> Screen:
    """페이지에서 뽑아 온 요소 목록을 Screen으로 바꾼다."""
    elements, seen = [], set()
    for e in data.get("elements") or []:
        el = Element(
            type=str(e.get("type") or "Other"),
            id=e.get("id") or None,
            label=e.get("label") or None,
            value=None if e.get("value") is None else str(e.get("value")),
            x=round(float(e.get("x", 0)), 1), y=round(float(e.get("y", 0)), 1),
            w=round(float(e.get("w", 0)), 1), h=round(float(e.get("h", 0)), 1),
            enabled=bool(e.get("enabled", True)),
        )
        if el.w > 0 and el.h > 0 and el not in seen:
            seen.add(el)
            elements.append(el)
    return Screen(w=float(data.get("w") or 0), h=float(data.get("h") or 0), elements=tuple(elements),
                  app=data.get("app") or None)


def normalize_url(url: str) -> str:
    url = str(url).strip()
    if not url:
        raise SimError("열 주소가 비어 있습니다")
    if "://" not in url and not url.startswith("about:"):
        local = url.startswith(("localhost", "127.0.0.1", "[::1]"))
        url = ("http://" if local else "https://") + url
    return url


class _Socket:
    """CDP용 최소 WebSocket 클라이언트. 글자 프레임만 주고받는다."""

    def __init__(self, url: str, timeout: float = 30):
        if not url.startswith("ws://"):
            raise SimError(f"브라우저의 연결 주소가 이상합니다: {url}")
        host_port, _, path = url[5:].partition("/")
        host, _, port = host_port.partition(":")
        try:
            self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        except OSError as e:
            raise SimError(f"브라우저에 연결하지 못했습니다: {e}") from e
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise SimError("브라우저가 연결을 끊었습니다")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise SimError("브라우저가 연결을 받아 주지 않았습니다. 다른 도구가 이 탭을 붙잡고 있을 수 있습니다")
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _send(self, text: str):
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else
                                bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise SimError("브라우저가 연결을 끊었습니다")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv(self) -> str:
        parts = []
        while True:
            b1, b2 = self._read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x8:
                raise SimError("브라우저가 연결을 닫았습니다")
            if op in (0x9, 0xA):  # ping, pong
                continue
            parts.append(data)
            if b1 & 0x80:
                return b"".join(parts).decode("utf-8", "replace")

    def call(self, method: str, **params) -> dict:
        self.next_id += 1
        mine = self.next_id
        self._send(json.dumps({"id": mine, "method": method, "params": params}))
        while True:
            try:
                msg = json.loads(self._recv())
            except socket.timeout as e:
                raise SimError(f"브라우저가 제때 답하지 않았습니다 ({method}). 알림창이 떠 있으면 닫으세요") from e
            if msg.get("id") != mine:
                continue  # 다른 명령의 답이나 이벤트
            if "error" in msg:
                raise SimError(f"브라우저 명령이 실패했습니다 ({method}): {msg['error'].get('message')}")
            return msg.get("result") or {}


class WebBackend:
    def __init__(self, chrome: str | None = None, home: Path | None = None):
        self._chrome = chrome or find_chrome()
        self._home = Path(home) if home else HOME

    # 브라우저 찾기와 켜기
    def _profile(self, udid: str) -> dict:
        if udid not in PROFILES:
            raise SimError(f"'{udid}' 브라우저는 없습니다. 쓸 수 있는 것: {', '.join(PROFILES)}")
        return PROFILES[udid]

    def _state_file(self, udid: str) -> Path:
        return self._home / f"{udid.split(':', 1)[1]}.json"

    def _port(self, udid: str) -> int | None:
        """이 브라우저가 켜져 있으면 그 디버깅 포트."""
        try:
            port = int(json.loads(self._state_file(udid).read_text(encoding="utf-8"))["port"])
            self._http(port, "/json/version", timeout=2)
            return port
        except (OSError, ValueError, KeyError, TypeError, SimError):
            return None

    @staticmethod
    def _http(port: int, path: str, timeout: float = 5, method: str = "GET"):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode() or "null")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise SimError(f"브라우저가 답하지 않습니다: {e}") from e

    def devices(self) -> list[dict]:
        if not self._chrome:
            return []
        return [{"udid": udid, "name": p["name"], "os": f"Chrome {p['w']}×{p['h']}", "booted": self._port(udid) is not None}
                for udid, p in PROFILES.items()]



    def _page(self, udid: str) -> _Socket:
        """이 브라우저의 맨 앞 탭에 붙는다. 붙을 때마다 화면 크기를 프로필에 맞춘다."""
        profile = self._profile(udid)
        port = self._port(udid)
        if port is None:
            raise SimError(f"{profile['name']}가 켜져 있지 않습니다. `simap boot {udid}`로 켜세요")
        pages = [t for t in self._http(port, "/json/list") if t.get("type") == "page"]
        if not pages:
            pages = [self._http(port, "/json/new?about:blank", method="PUT")]
        sock = _Socket(pages[0]["webSocketDebuggerUrl"])
        try:
            sock.call("Emulation.setDeviceMetricsOverride", width=profile["w"], height=profile["h"],
                      deviceScaleFactor=0, mobile=profile["mobile"])
        except SimError:
            sock.close()
            raise
        return sock

    def _eval(self, page: _Socket, expression: str):
        result = page.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            raise SimError(f"페이지에서 스크립트가 실패했습니다: {(detail.get('exception') or {}).get('description') or detail.get('text')}")
        return (result.get("result") or {}).get("value")

    # 앱(= 주소)


    def launch(self, udid: str, bundle: str) -> None:
        url = normalize_url(bundle)
        # 새 탭으로 열린 것이 남아 있으면 다음 실행이 다른 탭에서 시작한다. 맨 앞 탭 하나만 남긴다
        port = self._port(udid)
        if port is not None:
            for tab in [t for t in self._http(port, "/json/list") if t.get("type") == "page"][1:]:
                try:
                    self._http(port, f"/json/close/{tab['id']}")
                except SimError:
                    pass
        page = self._page(udid)
        try:
            result = page.call("Page.navigate", url=url)
            if result.get("errorText"):
                raise SimError(f"{url} 을(를) 열지 못했습니다: {result['errorText']}")
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if self._eval(page, "document.readyState") == "complete":
                    return
                time.sleep(0.1)
            raise SimError(f"{url} 이(가) 30초 안에 다 열리지 않았습니다")
        finally:
            page.close()

    def terminate(self, udid: str, bundle: str) -> None:
        try:
            page = self._page(udid)
        except SimError:
            return
        try:
            page.call("Page.navigate", url="about:blank")
        finally:
            page.close()

    # 화면
    def screen(self, udid: str) -> Screen:
        page = self._page(udid)
        try:
            return parse_web_tree(json.loads(self._eval(page, READ_JS)))
        finally:
            page.close()

    def screenshot(self, udid: str, path: str) -> None:
        page = self._page(udid)
        try:
            data = page.call("Page.captureScreenshot", format="png").get("data") or ""
        finally:
            page.close()
        try:
            Path(path).write_bytes(base64.b64decode(data))
        except (OSError, ValueError) as e:
            raise SimError(f"스크린샷을 저장하지 못했습니다: {e}") from e

    # 입력
    def tap(self, udid: str, x: float, y: float, hold: float | None = None) -> None:
        page = self._page(udid)
        try:
            common = {"x": float(x), "y": float(y), "button": "left", "clickCount": 1}
            page.call("Input.dispatchMouseEvent", type="mouseMoved", x=float(x), y=float(y))
            page.call("Input.dispatchMouseEvent", type="mousePressed", **common)
            if hold:
                time.sleep(hold)
            page.call("Input.dispatchMouseEvent", type="mouseReleased", **common)
        finally:
            page.close()

    def swipe(self, udid: str, x1: float, y1: float, x2: float, y2: float, seconds: float) -> None:
        """손가락을 미는 것과 같은 방향으로 내용을 굴린다(위로 밀면 아래쪽 내용이 올라온다)."""
        page = self._page(udid)
        try:
            page.call("Input.dispatchMouseEvent", type="mouseWheel", x=float(x1), y=float(y1),
                      deltaX=float(x1 - x2), deltaY=float(y1 - y2))
            time.sleep(0.3)  # 부드럽게 굴러가는 페이지가 멈출 틈
        finally:
            page.close()

    def type(self, udid: str, text: str) -> None:
        page = self._page(udid)
        try:
            page.call("Input.insertText", text=text)
        finally:
            page.close()

    def press(self, udid: str, button: str) -> None:
        page = self._page(udid)
        try:
            if button in WEB_KEYS:
                key, code, vk, text = WEB_KEYS[button]
                common = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
                page.call("Input.dispatchKeyEvent", type="keyDown" if not text else "rawKeyDown", **common)
                if text:
                    page.call("Input.dispatchKeyEvent", type="char", text=text, **common)
                page.call("Input.dispatchKeyEvent", type="keyUp", **common)
            elif button == "back":
                self._eval(page, "history.back()")
                time.sleep(0.3)
            elif button == "reload":
                page.call("Page.reload")
                time.sleep(0.3)
            elif button == "home":
                self._eval(page, "scrollTo(0, 0)")
            else:
                raise SimError(f"브라우저에서 누를 수 있는 것: {', '.join((*WEB_KEYS, 'back', 'reload', 'home'))}")
        finally:
            page.close()
