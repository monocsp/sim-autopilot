"""플로우 한 번을 실행한다.

요소를 찾는 일은 제한 시간 안에서 되풀이하지만, 탭이나 입력 같은 동작 자체는
한 번만 보낸다. 동작이 먹혔는지 모르는 상태에서 다시 누르면 결제나 등록처럼
두 번 눌리면 안 되는 버튼이 두 번 눌릴 수 있기 때문이다.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable

from . import selectors as sel
from .errors import Ambiguous, Cancelled, Finished, NotFound, SimapError, StepFailed, TimedOut
from .flow import DIRECTIONS, OPTIONAL_TIMEOUT, Flow, label


class _NotYet(SimapError):
    pass


class Runner:
    def __init__(
        self,
        backend,
        udid: str,
        *,
        on_event: Callable[[dict], None] | None = None,
        stop: Callable[[], str | None] | None = None,
        poll: float = 0.4,
        settle: float = 0.3,
        launch_settle: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.backend = backend
        self.udid = udid
        self.on_event = on_event or (lambda e: None)
        self.stop = stop or (lambda: None)
        self.poll = poll
        self.settle = settle
        self.launch_settle = launch_settle
        self.clock = clock
        self._sleep = sleep
        self.last_read = None  # 방금 통과한 expect_text가 화면에서 읽은 글자
        self.last_done: dict = {}  # 방금 한 조작의 실제 값: 누른 좌표(point), 민 자리(swipe), 내린 횟수(swipes)

    # 중단을 바로 알아채도록 긴 대기를 잘게 나눈다
    def pause(self, seconds: float, *, any_stop: bool = False) -> None:
        end = self.clock() + seconds
        while True:
            mode = self.stop()
            if mode == "now" or (any_stop and mode):
                raise Cancelled("중단 요청으로 멈췄습니다")
            left = end - self.clock()
            if left <= 0:
                return
            self._sleep(min(left, 0.2))

    def _wait(self, fn, timeout: float):
        deadline = self.clock() + timeout
        while True:
            if self.stop() == "now":
                raise Cancelled("중단 요청으로 멈췄습니다")
            try:
                return fn(self.backend.screen(self.udid))
            except (NotFound, Ambiguous, _NotYet) as e:
                last = e
            if self.clock() >= deadline:
                raise TimedOut(f"{last} ({timeout:g}초 기다림)", missing=not isinstance(last, Ambiguous))
            self.pause(self.poll)

    def check(self, condition: dict) -> bool:
        """조건이 지금 참인지 기다리지 않고 확인한다."""
        screen = self.backend.screen(self.udid)
        kind = condition["do"]
        if kind == "wait_visible":
            return sel.is_visible(screen, condition["target"])
        if kind == "wait_gone":
            return not sel.is_visible(screen, condition["target"])
        if kind == "expect_text":
            if not sel.is_visible(screen, condition["target"]):
                return False
            return _text_matches(sel.resolve(screen, condition["target"]), condition)
        raise SimapError(f"조건으로 쓸 수 없는 동작: {kind}")

    def run_step(self, step: dict, *, app: str | None = None, timeout: float = 10.0) -> None:
        kind = step["do"]
        wait = step.get("timeout", timeout)
        b, udid = self.backend, self.udid

        if kind == "launch":
            b.launch(udid, step.get("app") or app)
            self.pause(self.launch_settle)
        elif kind == "terminate":
            b.terminate(udid, step.get("app") or app)
        elif kind in ("tap", "long_press"):
            x, y = self._wait(lambda s: sel.resolve_point(s, step["target"]), wait)
            b.tap(udid, x, y, hold=step.get("seconds") if kind == "long_press" else None)
            self.last_done = {"point": [round(x, 1), round(y, 1)]}
            self.pause(self.settle)
        elif kind == "type":
            b.type(udid, step["text"])
            self.pause(self.settle)
        elif kind == "swipe":
            screen = b.screen(udid)
            start, end = (
                DIRECTIONS[step["direction"]] if "direction" in step else (step["from"], step["to"])
            )
            b.swipe(
                udid,
                start[0] * screen.w, start[1] * screen.h,
                end[0] * screen.w, end[1] * screen.h,
                step["seconds"],
            )
            self.last_done = {"swipe": [round(start[0] * screen.w, 1), round(start[1] * screen.h, 1),
                                        round(end[0] * screen.w, 1), round(end[1] * screen.h, 1)]}
            self.pause(self.settle)
        elif kind == "scroll_to":
            broken = []

            def swipe(screen):
                # 미는 도중에 입력이 끊겼다는 오류가 가끔 난다. 스크롤은 누르기와 달리 매번 화면을 다시 읽고
                # 다음을 정하므로, 같은 스와이프를 되풀이하지 않고 읽은 화면에서 이어 간다. 두 번째부터는 실패다
                try:
                    b.swipe(udid, *_scaled(sel.SCROLL_FROM, screen), *_scaled(sel.SCROLL_TO, screen),
                            sel.SCROLL_SECONDS)
                except Cancelled:
                    raise
                except SimapError:
                    broken.append(1)
                    if len(broken) > 1:
                        raise
                    self.pause(self.settle)
                    return False
                self.pause(self.settle)
                return True
            try:
                self.last_done = {"swipes": scroll_to(step["target"], read=lambda: b.screen(udid), swipe=swipe,
                                                      max_swipes=step["max"])[2]}
            except NotFound as e:
                raise TimedOut(str(e), missing=True) from e
        elif kind == "wait_visible":
            self._wait(lambda s: sel.resolve_point(s, step["target"]), wait)
        elif kind == "wait_gone":
            def gone(screen):
                if sel.is_visible(screen, step["target"]):
                    raise _NotYet(f"{sel.describe(step['target'])} 요소가 아직 화면에 있습니다")
            self._wait(gone, wait)
        elif kind == "expect_text":
            def text_ok(screen):
                el = sel.resolve(screen, step["target"])
                if not _text_matches(el, step):
                    shown = " / ".join(f"“{t}”" for t in (el.label, el.value) if t is not None)
                    raise _NotYet(f"화면의 글자는 {shown}입니다")
                self.last_read = el.label if el.label is not None else el.value
            self._wait(text_ok, wait)
        elif kind == "sleep":
            self.pause(step["seconds"])
        elif kind == "press":
            b.press(udid, step["button"])
            self.pause(self.settle)
        elif kind == "screenshot":
            pass  # 저장 위치는 실행 기록을 아는 쪽에서 정한다 (run_flow의 shots_dir)
        else:
            raise SimapError(f"알 수 없는 동작: {kind}")

    def run_flow(self, flow: Flow, *, shots_dir: Path | None = None, tag: str = "") -> None:
        total = len(flow.steps)
        for i, step in enumerate(flow.steps):
            if self.stop() == "now":
                raise Cancelled("중단 요청으로 멈췄습니다")
            text = label(step)
            self.last_read = None
            self.last_done = {}
            self.on_event({"kind": "step_start", "index": i, "total": total, "label": text})
            started = self.clock()
            try:
                if step["do"] == "screenshot" and shots_dir is not None:
                    name = step.get("name") or f"step{i + 1}"
                    self.backend.screenshot(self.udid, str(shots_dir / f"shot-{tag}{name}.png"))
                else:
                    # 건너뛸 수 있는 스텝이 매 회차 오래 기다리지 않게 한다
                    timeout = min(flow.timeout, OPTIONAL_TIMEOUT) if step.get("optional") else flow.timeout
                    self.run_step(step, app=flow.app, timeout=timeout)
            except Cancelled:
                raise
            except SimapError as e:
                # 요소가 여러 개라 못 고른 경우는 설정이 틀린 것이므로 건너뛰지 않고 실패로 둔다
                if step.get("optional") and isinstance(e, TimedOut) and e.missing:
                    self.on_event({"kind": "step_skip", "index": i, "label": text, "reason": str(e)})
                    continue
                self.on_event({"kind": "step_fail", "index": i, "label": text, "error": str(e)})
                raise StepFailed(i, text, str(e)) from e
            self.on_event(
                {"kind": "step_ok", "index": i, "label": text,
                 "seconds": round(self.clock() - started, 2)}
                | ({"read": self.last_read} if self.last_read is not None else {}) | self.last_done
            )
            if step.get("on_success"):
                raise Finished(i, text, step["on_success"])

    def capture(self, prefix: Path) -> dict:
        """실패 조사용으로 스크린샷과 화면 요소 목록을 남긴다. 실패해도 예외를 던지지 않는다."""
        saved = {}
        try:
            self.backend.screenshot(self.udid, f"{prefix}.png")
            saved["screenshot"] = Path(f"{prefix}.png").name
        except SimapError:
            pass
        try:
            screen = self.backend.screen(self.udid)
            Path(f"{prefix}.json").write_text(
                json.dumps([e.to_dict() for e in screen.elements], ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            saved["elements"] = Path(f"{prefix}.json").name
        except SimapError:
            pass
        return saved


def _scaled(point, screen) -> tuple[float, float]:
    return point[0] * screen.w, point[1] * screen.h


def scroll_to(target: dict, *, read, swipe, max_swipes: int):
    """target이 누를 수 있는 자리에 올 때까지 화면을 아래로 내린다. (요소, 화면, 민 횟수)를 돌려준다.

    위로는 올리지 않는다. 화면이 더 내려가지 않으면 그 자리에서 보이는 것으로 충분하다고 본다.
    조건에 맞는 요소가 여럿이면 Ambiguous가 그대로 나간다.
    """
    what = sel.describe(target)
    screen = read()
    for done in range(max_swipes + 1):
        try:
            el = sel.resolve(screen, target)
        except NotFound:
            el = None
        top, bottom = sel.tap_area(screen)
        if el is not None:
            cy = el.center[1]
            if top <= cy <= bottom:
                return el, screen, done
            if el.y < 0:
                raise NotFound(f"{what} 요소가 이미 위로 지나갔습니다. 이 스텝은 아래로만 내립니다")
            if cy < top:
                return el, screen, done  # 화면 위쪽에 온전히 보인다. 제목 막대의 버튼처럼 움직이지 않는 요소다
        if done == max_swipes:
            break
        sent = swipe(screen)  # False면 미는 도중 끊겼다. 안 움직였어도 끝에 닿았다고 보지 않는다
        after = read()
        if sent is not False and sel.layout(after) == sel.layout(screen):
            # 더 내려가지 않는다. 멈춘 화면에서 다시 찾아, 탭 막대에 가리지 않았으면 그 자리로 충분하다
            try:
                el = sel.resolve(after, target)
            except NotFound:
                el = None
            bar = sel.tab_bar_top(after)
            if el is not None and 0 <= el.center[1] <= after.h and (bar is None or el.center[1] < bar):
                return el, after, done + 1
            raise NotFound(f"끝까지 내렸지만 {what} 요소가 없습니다")
        screen = after
    raise NotFound(f"{max_swipes}번 내렸지만 {what} 요소가 보이지 않습니다. max를 늘려 보세요")


def _text_matches(el, step: dict) -> bool:
    texts = [t for t in (el.label, el.value) if t is not None]
    if "equals" in step:
        return step["equals"] in texts
    return any(step["contains"] in t for t in texts)
