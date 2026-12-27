"""실제 시뮬레이터 없이 도는 가짜 백엔드."""

from __future__ import annotations

from simap.errors import SimapError
from simap.selectors import Element, Screen

UDID = "FAKE-0001"


class FakeBackend:
    """AxeBackend와 같은 메서드를 가진 가짜. 부른 내역을 calls에 남긴다."""

    def __init__(self, elements=None, w: float = 400, h: float = 800):
        self.w, self.h = w, h
        self.elements: list[Element] = list(elements or [])
        self.calls: list[tuple] = []
        self.device_list = [
            {"udid": UDID, "name": "Fake Phone", "os": "iOS 27.0", "booted": True},
            {"udid": "FAKE-0002", "name": "Fake Phone 2", "os": "iOS 27.0", "booted": False},
        ]
        self.fail_next: dict[str, str] = {}  # 메서드 이름 → 다음 호출에서 낼 오류 문구
        self.screen_calls = 0
        self.app_name: str | None = None

    def _maybe_fail(self, name: str) -> None:
        if name in self.fail_next:
            raise SimapError(self.fail_next.pop(name))

    def element_at(self, x: float, y: float) -> Element | None:
        hits = [e for e in self.elements if e.x <= x <= e.x + e.w and e.y <= y <= e.y + e.h]
        return min(hits, key=lambda e: e.w * e.h) if hits else None

    # 테스트에서 덮어쓰는 훅
    def on_tap(self, element: Element | None, x: float, y: float) -> None:
        pass

    def on_screen(self) -> None:
        pass

    # AxeBackend와 같은 인터페이스
    def devices(self):
        return [dict(d) for d in self.device_list]

    def boot(self, udid):
        self.calls.append(("boot", udid))
        for d in self.device_list:
            if d["udid"] == udid:
                d["booted"] = True

    def shutdown(self, udid):
        self.calls.append(("shutdown", udid))
        for d in self.device_list:
            if d["udid"] == udid:
                d["booted"] = False

    def install(self, udid, app_path):
        self.calls.append(("install", udid, app_path))
        return "dev.fake.app"

    def apps(self, udid):
        return [{"bundle": "dev.fake.app", "name": "Fake", "user": True}]

    def launch(self, udid, bundle):
        self._maybe_fail("launch")
        self.calls.append(("launch", udid, bundle))

    def terminate(self, udid, bundle):
        self.calls.append(("terminate", udid, bundle))

    def screen(self, udid):
        self._maybe_fail("screen")
        self.screen_calls += 1
        self.on_screen()
        return Screen(w=self.w, h=self.h, elements=tuple(self.elements), app=self.app_name)

    def screenshot(self, udid, path):
        self._maybe_fail("screenshot")
        self.calls.append(("screenshot", udid, str(path)))
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")

    def tap(self, udid, x, y, hold=None):
        self._maybe_fail("tap")
        self.calls.append(("tap", udid, round(x, 1), round(y, 1), hold))
        self.on_tap(self.element_at(x, y), x, y)

    def swipe(self, udid, x1, y1, x2, y2, seconds):
        self._maybe_fail("swipe")
        self.calls.append(("swipe", udid, round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1), seconds))

    def type(self, udid, text):
        self._maybe_fail("type")
        self.calls.append(("type", udid, text))

    def press(self, udid, button):
        self.calls.append(("press", udid, button))

    def taps(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "tap"]


def make_el(label=None, *, id=None, value=None, type="Button", x=0.0, y=0.0, w=100.0, h=40.0) -> Element:
    return Element(type=type, id=id, label=label, value=value, x=x, y=y, w=w, h=h)


class CounterApp(FakeBackend):
    """데모 앱의 카운터 화면을 흉내 낸다.

    '더하기'를 누르면 횟수가 오르고, goal 이상이 되면 '목표 달성' 글자가 나타난다.
    같은 라벨의 '확인' 버튼이 두 개 있다.
    """

    def __init__(self, goal: int = 5):
        super().__init__()
        self.count = 0
        self.goal = goal
        self.break_after: int | None = None  # 이 횟수가 되면 더하기 버튼이 사라진다(실패 재현용)
        self._render()

    def _render(self) -> None:
        els = [make_el(f"횟수: {self.count}", id="count-label", type="StaticText", x=150, y=300, w=100, h=48)]
        if self.break_after is None or self.count < self.break_after:
            els.append(make_el("더하기", id="add-button", x=150, y=380, w=100, h=34))
        els.append(make_el("초기화", id="reset-button", x=150, y=440, w=100, h=20))
        els.append(make_el("확인", id="confirm-left", x=150, y=520, w=30, h=20))
        els.append(make_el("확인", id="confirm-right", x=200, y=520, w=30, h=20))
        if self.count >= self.goal:
            els.append(make_el("목표 달성", id="goal-label", type="StaticText", x=150, y=350, w=100, h=24))
        self.elements = els

    def on_tap(self, element, x, y):
        if element is None:
            return
        if element.id == "add-button":
            self.count += 1
        elif element.id == "reset-button":
            self.count = 0
        self._render()

    def launch(self, udid, bundle):
        super().launch(udid, bundle)
        self.count = 0
        self._render()


FAST = {"poll": 0.01, "settle": 0.0, "launch_settle": 0.0}  # Runner를 빠르게 돌리는 옵션
