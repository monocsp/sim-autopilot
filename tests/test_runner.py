"""runner: 플로우 1회 실행. 요소는 기다리되 동작은 한 번만 보낸다."""

import json

import pytest

from fakes import CounterApp, FakeBackend, FAST, UDID, make_el
from simap.errors import Cancelled, SimapError, StepFailed
from simap.flow import Flow, parse_condition, parse_step
from simap.runner import Runner


class FakeTime:
    """실제로 쉬지 않는 시계. sleep을 부르면 시간만 흐른다."""

    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_runner(backend, *, poll=0.5, settle=0.0, launch_settle=0.0, **kw):
    """가짜 시계를 쓰는 Runner. (runner, 시계)를 돌려준다."""
    ft = FakeTime()
    runner = Runner(
        backend, UDID, poll=poll, settle=settle, launch_settle=launch_settle,
        clock=ft.clock, sleep=ft.sleep, **kw,
    )
    return runner, ft


def appear_on_query(backend, n: int, element) -> None:
    """n번째 화면 조회부터 요소가 보이게 한다."""
    def hook():
        if backend.screen_calls == n:
            backend.elements.append(element)
    backend.on_screen = hook


def steps(*raws) -> list[dict]:
    return [parse_step(r) for r in raws]


def count_calls(backend, name: str) -> list:
    """백엔드 메서드가 (실패한 것까지) 몇 번 불렸는지 센다."""
    attempts: list = []
    original = getattr(backend, name)

    def wrapper(*args, **kwargs):
        attempts.append(args)
        return original(*args, **kwargs)

    setattr(backend, name, wrapper)
    return attempts


ADD = make_el("더하기", id="add-button", x=150, y=380, w=100, h=34)  # 중심 (200, 397)


# ── tap ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "target",
    ["더하기", {"id": "add-button"}, {"label_contains": "하기"}, {"id": "add-button", "label": "더하기"}],
    ids=["라벨", "id", "라벨일부", "id+라벨"],
)
def test_tap은_셀렉터가_가리키는_요소의_중심을_한_번_누른다(target):
    backend = FakeBackend([ADD, make_el("초기화", id="reset-button", x=150, y=440, w=100, h=20)])
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"tap": target}))
    assert backend.taps() == [("tap", UDID, 200.0, 397.0, None)]


def test_tap_좌표_셀렉터는_화면_비율을_포인트로_바꿔_누른다():
    backend = FakeBackend([], w=400, h=800)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"tap": {"point": [0.5, 0.25]}}))
    assert backend.taps() == [("tap", UDID, 200.0, 200.0, None)]


def test_tap_nth로_같은_라벨_중_하나를_고를_수_있다():
    backend = CounterApp()
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"tap": {"label": "확인", "nth": 2}}))
    assert backend.taps() == [("tap", UDID, 215.0, 530.0, None)]


def test_long_press는_누르는_시간을_함께_보낸다():
    backend = FakeBackend([ADD])
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"long_press": {"id": "add-button", "seconds": 2}}))
    assert backend.taps() == [("tap", UDID, 200.0, 397.0, 2.0)]


def test_tap_뒤에는_settle만큼_쉰다():
    backend = FakeBackend([ADD])
    runner, ft = make_runner(backend, settle=0.3)
    runner.run_step(parse_step({"tap": "더하기"}))
    assert ft.now == pytest.approx(0.3)


def test_요소가_늦게_나타나면_기다렸다가_한_번_누른다():
    backend = FakeBackend([])
    appear_on_query(backend, 3, ADD)
    runner, ft = make_runner(backend, poll=0.5)
    runner.run_step(parse_step({"tap": "더하기"}), timeout=10)
    assert backend.screen_calls == 3
    assert backend.taps() == [("tap", UDID, 200.0, 397.0, None)]
    assert ft.now == pytest.approx(1.0)  # 조회 사이에 poll만큼 두 번 기다림


def test_요소가_늦게_나타나도_실제_시계로_기다렸다가_누른다():
    backend = FakeBackend([])
    appear_on_query(backend, 4, ADD)
    Runner(backend, UDID, **FAST).run_step(parse_step({"tap": "더하기"}), timeout=2)
    assert backend.screen_calls == 4
    assert len(backend.taps()) == 1


def test_제한_시간_안에_안_나타나면_실패하고_탭은_보내지_않는다():
    backend = FakeBackend([make_el("초기화", id="reset-button")])
    runner, ft = make_runner(backend, poll=0.5)
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"tap": "더하기"}), timeout=2)
    message = str(exc.value)
    assert "“더하기”" in message  # 어떤 요소인지
    assert "2초 기다림" in message  # 얼마나 기다렸는지
    assert backend.taps() == []
    assert 2.0 <= ft.now < 3.0  # 제한 시간만큼만 기다림
    assert backend.screen_calls >= 4


def test_스텝의_timeout이_플로우_기본값보다_우선한다():
    backend = FakeBackend([])
    runner, ft = make_runner(backend, poll=0.5)
    with pytest.raises(SimapError, match="1.5초 기다림"):
        runner.run_step(parse_step({"tap": {"label": "더하기", "timeout": 1.5}}), timeout=10)
    assert ft.now < 2.5
    assert backend.taps() == []


def test_제한_시간이_지난_뒤에_나타난_요소는_누르지_않는다():
    backend = FakeBackend([])
    appear_on_query(backend, 50, ADD)
    runner, _ = make_runner(backend, poll=0.5)
    with pytest.raises(SimapError):
        runner.run_step(parse_step({"tap": "더하기"}), timeout=2)
    assert backend.taps() == []


def test_같은_라벨이_둘이면_첫_번째를_누르지_않고_실패한다():
    backend = CounterApp()
    runner, _ = make_runner(backend)
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"tap": "확인"}), timeout=1)
    message = str(exc.value)
    assert "“확인”" in message
    assert "2개" in message
    assert "#confirm-left" in message and "#confirm-right" in message  # 좁힐 후보를 알려 준다
    assert backend.taps() == []


@pytest.mark.parametrize(
    "elements",
    [
        [make_el("더하기", id="other-button", x=150, y=380, w=100, h=34)],  # 라벨만 같은 요소
        [make_el("다른 것", id="add-button-2", x=150, y=380, w=100, h=34)],  # id가 비슷한 요소
        [make_el("add-button", id=None, x=150, y=380, w=100, h=34)],  # 라벨이 id 값과 같은 요소
    ],
    ids=["라벨만_같음", "id_비슷함", "라벨이_id값"],
)
def test_id_셀렉터가_실패해도_라벨이나_좌표로_넘어가지_않는다(elements):
    backend = FakeBackend(elements)
    runner, _ = make_runner(backend)
    with pytest.raises(SimapError, match="#add-button"):
        runner.run_step(parse_step({"tap": {"id": "add-button"}}), timeout=1)
    assert backend.taps() == []
    assert backend.calls == []  # 다른 동작으로도 넘어가지 않는다


def test_id와_라벨을_함께_적으면_둘_다_맞아야_한다():
    backend = FakeBackend([make_el("더하기", id="other-button"), make_el("빼기", id="add-button")])
    runner, _ = make_runner(backend)
    with pytest.raises(SimapError):
        runner.run_step(parse_step({"tap": {"id": "add-button", "label": "더하기"}}), timeout=1)
    assert backend.taps() == []


def test_화면_밖에_있는_요소는_누르지_않는다():
    backend = FakeBackend([make_el("더하기", x=150, y=900, w=100, h=40)], w=400, h=800)
    runner, _ = make_runner(backend)
    with pytest.raises(SimapError, match="화면 밖"):
        runner.run_step(parse_step({"tap": "더하기"}), timeout=1)
    assert backend.taps() == []


# ── 동작은 재시도하지 않는다 ─────────────────────────────────────────────────


def test_탭이_실패하면_스텝이_실패하고_다시_누르지_않는다():
    backend = CounterApp()
    attempts = count_calls(backend, "tap")
    backend.fail_next = {"tap": "탭을 보내지 못했습니다"}
    runner, _ = make_runner(backend)
    with pytest.raises(StepFailed) as exc:
        runner.run_flow(Flow("f", steps({"tap": "더하기"}), timeout=5))
    assert exc.value.cause == "탭을 보내지 못했습니다"
    assert len(attempts) == 1  # 실패한 한 번이 전부
    assert backend.taps() == []
    assert backend.count == 0
    assert backend.fail_next == {}


@pytest.mark.parametrize(
    "method,raw",
    [("type", {"type": "안녕"}), ("swipe", {"swipe": "up"}), ("launch", {"launch": "dev.a"})],
)
def test_다른_동작도_실패하면_재시도하지_않는다(method, raw):
    backend = FakeBackend([])
    attempts = count_calls(backend, method)
    backend.fail_next = {method: "보내지 못했습니다"}
    runner, _ = make_runner(backend)
    with pytest.raises(SimapError, match="보내지 못했습니다"):
        runner.run_step(parse_step(raw))
    assert len(attempts) == 1
    assert backend.calls == []


# ── swipe ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "direction,expected",
    [
        ("up", (200.0, 560.0, 200.0, 240.0)),  # 손가락이 아래에서 위로
        ("down", (200.0, 240.0, 200.0, 560.0)),
        ("left", (320.0, 400.0, 80.0, 400.0)),
        ("right", (80.0, 400.0, 320.0, 400.0)),
    ],
)
def test_swipe_방향이_화면_크기에_맞는_좌표로_바뀐다(direction, expected):
    backend = FakeBackend([], w=400, h=800)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"swipe": direction}))
    assert backend.calls == [("swipe", UDID, *expected, 0.4)]


def test_swipe_up은_손가락이_아래에서_위로_움직인다():
    backend = FakeBackend([], w=400, h=800)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"swipe": "up"}))
    _, _, x1, y1, x2, y2, _ = backend.calls[0]
    assert x1 == x2
    assert y1 > y2  # y는 아래로 갈수록 크다


def test_swipe_좌표는_화면_크기가_달라지면_함께_달라진다():
    backend = FakeBackend([], w=300, h=600)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"swipe": "left"}))
    assert backend.calls == [("swipe", UDID, 240.0, 300.0, 60.0, 300.0, 0.4)]


def test_swipe_from_to_비율이_포인트로_환산된다():
    backend = FakeBackend([], w=400, h=800)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"swipe": {"from": [0.1, 0.2], "to": [0.9, 0.5], "seconds": 1.5}}))
    assert backend.calls == [("swipe", UDID, 40.0, 160.0, 360.0, 400.0, 1.5)]


# ── type, press, launch, terminate, sleep ────────────────────────────────────


def test_type은_글자를_한_번_보낸다():
    backend = FakeBackend([])
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"type": "안녕하세요"}))
    assert backend.calls == [("type", UDID, "안녕하세요")]


def test_press는_버튼을_한_번_누른다():
    backend = FakeBackend([])
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"press": "home"}))
    assert backend.calls == [("press", UDID, "home")]


@pytest.mark.parametrize("kind", ["launch", "terminate"])
def test_launch와_terminate는_플로우의_app을_쓴다(kind):
    backend = FakeBackend([])
    runner, _ = make_runner(backend)
    runner.run_flow(Flow("f", steps(kind), app="dev.flow.app"))
    assert backend.calls == [(kind, UDID, "dev.flow.app")]


@pytest.mark.parametrize("kind", ["launch", "terminate"])
def test_launch와_terminate는_스텝의_app이_플로우의_app보다_우선한다(kind):
    backend = FakeBackend([])
    runner, _ = make_runner(backend)
    runner.run_flow(Flow("f", steps({kind: "dev.step.app"}), app="dev.flow.app"))
    assert backend.calls == [(kind, UDID, "dev.step.app")]


def test_launch_뒤에는_앱이_뜰_때까지_launch_settle만큼_쉰다():
    backend = FakeBackend([])
    runner, ft = make_runner(backend, launch_settle=1.0)
    runner.run_step(parse_step({"launch": "dev.a"}))
    assert ft.now == pytest.approx(1.0)


def test_sleep은_정한_시간만큼_쉬고_기기에는_아무것도_보내지_않는다():
    backend = FakeBackend([])
    runner, ft = make_runner(backend)
    runner.run_step(parse_step({"sleep": 3}))
    assert ft.now == pytest.approx(3.0)
    assert backend.calls == []
    assert backend.screen_calls == 0


def test_sleep은_실제로_그만큼_기다린다():
    import time

    started = time.monotonic()
    Runner(FakeBackend([]), UDID, **FAST).run_step(parse_step({"sleep": 0.1}))
    assert 0.1 <= time.monotonic() - started < 0.5


def test_알_수_없는_동작은_오류다():
    runner, _ = make_runner(FakeBackend([]))
    with pytest.raises(SimapError, match="알 수 없는 동작"):
        runner.run_step({"do": "fly"})


# ── wait_visible, wait_gone ──────────────────────────────────────────────────


def test_wait_visible은_요소가_나타날_때까지_기다리고_누르지_않는다():
    backend = FakeBackend([])
    appear_on_query(backend, 3, ADD)
    runner, _ = make_runner(backend)
    runner.run_step(parse_step({"wait_visible": {"id": "add-button"}}), timeout=10)
    assert backend.screen_calls == 3
    assert backend.calls == []


def test_wait_visible은_끝내_안_나타나면_실패한다():
    runner, _ = make_runner(FakeBackend([]))
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"wait_visible": "로딩 완료"}), timeout=3)
    assert "“로딩 완료”" in str(exc.value)
    assert "3초 기다림" in str(exc.value)


def test_wait_gone은_요소가_사라질_때까지_기다린다():
    spinner = make_el("불러오는 중", id="spinner")
    backend = FakeBackend([spinner])

    def hook():
        if backend.screen_calls == 3:
            backend.elements.remove(spinner)

    backend.on_screen = hook
    runner, ft = make_runner(backend, poll=0.5)
    runner.run_step(parse_step({"wait_gone": "불러오는 중"}), timeout=10)
    assert backend.screen_calls == 3
    assert ft.now == pytest.approx(1.0)


def test_wait_gone은_처음부터_없으면_바로_끝난다():
    backend = FakeBackend([])
    runner, ft = make_runner(backend)
    runner.run_step(parse_step({"wait_gone": "불러오는 중"}), timeout=10)
    assert backend.screen_calls == 1
    assert ft.now == 0


def test_wait_gone은_안_사라지면_실패한다():
    backend = FakeBackend([make_el("불러오는 중", id="spinner")])
    runner, ft = make_runner(backend)
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"wait_gone": "불러오는 중"}), timeout=2)
    assert "“불러오는 중”" in str(exc.value)
    assert "2초 기다림" in str(exc.value)
    assert ft.now >= 2.0


def test_wait_gone은_같은_라벨이_여럿_남아_있어도_사라진_것으로_보지_않는다():
    runner, _ = make_runner(CounterApp())
    with pytest.raises(SimapError):
        runner.run_step(parse_step({"wait_gone": "확인"}), timeout=1)


# ── expect_text ──────────────────────────────────────────────────────────────

NAME_FIELD = make_el("이름", id="name-field", value="홍길동", type="TextField")
VALUE_ONLY = make_el(None, id="amount", value="1,000원", type="StaticText")


@pytest.mark.parametrize(
    "element,raw",
    [
        (NAME_FIELD, {"id": "name-field", "equals": "이름"}),  # 라벨과 같음
        (NAME_FIELD, {"id": "name-field", "equals": "홍길동"}),  # value와 같음
        (NAME_FIELD, {"id": "name-field", "contains": "이"}),  # 라벨에 포함
        (NAME_FIELD, {"id": "name-field", "contains": "길동"}),  # value에 포함
        (VALUE_ONLY, {"id": "amount", "equals": "1,000원"}),
        (VALUE_ONLY, {"id": "amount", "contains": "000"}),
    ],
    ids=["equals_라벨", "equals_value", "contains_라벨", "contains_value", "equals_value만", "contains_value만"],
)
def test_expect_text는_라벨과_value를_모두_본다(element, raw):
    backend = FakeBackend([element])
    runner, ft = make_runner(backend)
    runner.run_step(parse_step({"expect_text": raw}), timeout=5)
    assert backend.screen_calls == 1
    assert ft.now == 0


@pytest.mark.parametrize(
    "raw",
    [
        {"id": "name-field", "equals": "홍길"},  # equals는 일부만 같아서는 안 된다
        {"id": "name-field", "equals": "이름 홍길동"},
        {"id": "name-field", "contains": "김"},
    ],
    ids=["equals_일부", "equals_합친_글자", "contains_없음"],
)
def test_expect_text는_글자가_다르면_실패한다(raw):
    runner, _ = make_runner(FakeBackend([NAME_FIELD]))
    with pytest.raises(SimapError, match="1초 기다림"):
        runner.run_step(parse_step({"expect_text": raw}), timeout=1)


def test_expect_text는_글자가_늦게_바뀌면_기다린다():
    backend = CounterApp()

    def hook():
        if backend.screen_calls == 3:
            backend.count = 2
            backend._render()

    backend.on_screen = hook
    runner, ft = make_runner(backend, poll=0.5)
    runner.run_step(parse_step({"expect_text": {"id": "count-label", "equals": "횟수: 2"}}), timeout=10)
    assert backend.screen_calls == 3
    assert ft.now == pytest.approx(1.0)


def test_expect_text는_끝내_다르면_실패하고_화면의_실제_글자를_알려_준다():
    runner, _ = make_runner(CounterApp())
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"expect_text": {"id": "count-label", "equals": "횟수: 2"}}), timeout=2)
    message = str(exc.value)
    assert "횟수: 0" in message  # 화면에 실제로 있는 글자
    assert "2초 기다림" in message


def test_expect_text_실패_문구에_value만_있는_요소의_글자가_들어간다():
    runner, _ = make_runner(FakeBackend([VALUE_ONLY]))
    with pytest.raises(SimapError, match="1,000원"):
        runner.run_step(parse_step({"expect_text": {"id": "amount", "equals": "2,000원"}}), timeout=1)


def test_expect_text_실패_문구에_라벨과_value가_모두_있으면_value도_들어간다():
    runner, _ = make_runner(FakeBackend([NAME_FIELD]))
    with pytest.raises(SimapError) as exc:
        runner.run_step(parse_step({"expect_text": {"id": "name-field", "equals": "김철수"}}), timeout=1)
    assert "홍길동" in str(exc.value)


def test_expect_text는_요소가_없으면_어떤_요소인지_알려_주며_실패한다():
    runner, _ = make_runner(FakeBackend([]))
    with pytest.raises(SimapError, match="#count-label"):
        runner.run_step(parse_step({"expect_text": {"id": "count-label", "equals": "횟수: 2"}}), timeout=1)


# ── run_flow ─────────────────────────────────────────────────────────────────


def test_run_flow는_스텝마다_시작과_성공_이벤트를_순서대로_낸다():
    backend = CounterApp()
    events = []
    runner, _ = make_runner(backend, settle=0.5, on_event=events.append)
    flow = Flow("f", steps({"tap": "더하기"}, {"expect_text": {"id": "count-label", "equals": "횟수: 1"}}))
    runner.run_flow(flow)
    assert events == [
        {"kind": "step_start", "index": 0, "total": 2, "label": "누르기 “더하기”"},
        {"kind": "step_ok", "index": 0, "label": "누르기 “더하기”", "seconds": 0.5,
         "point": events[1].get("point")},  # 누른 좌표를 함께 남긴다 (좌표 스크립트를 만들 때 쓴다)
        {"kind": "step_start", "index": 1, "total": 2, "label": "글자 확인 #count-label = “횟수: 1”"},
        {"kind": "step_ok", "index": 1, "label": "글자 확인 #count-label = “횟수: 1”", "seconds": 0.0,
         "read": "횟수: 1"},  # 확인 스텝은 화면에서 읽은 글자를 함께 남긴다
    ]
    assert backend.count == 1
    assert isinstance(events[1]["point"], list) and len(events[1]["point"]) == 2


def test_run_flow는_실패한_스텝에서_StepFailed를_내고_이후_스텝은_실행하지_않는다():
    backend = CounterApp()
    events = []
    runner, _ = make_runner(backend, on_event=events.append)
    flow = Flow(
        "f",
        steps({"tap": "더하기"}, {"tap": "없는 버튼"}, {"tap": "더하기"}, {"type": "끝"}),
        timeout=2,
    )
    with pytest.raises(StepFailed) as exc:
        runner.run_flow(flow)
    err = exc.value
    assert err.index == 1
    assert err.label == "누르기 “없는 버튼”"
    assert "“없는 버튼”" in err.cause and "2초 기다림" in err.cause
    assert "2번 스텝" in str(err)

    assert [(e["kind"], e["index"]) for e in events] == [
        ("step_start", 0), ("step_ok", 0), ("step_start", 1), ("step_fail", 1),
    ]
    assert events[-1] == {"kind": "step_fail", "index": 1, "label": "누르기 “없는 버튼”", "error": err.cause}
    assert len(backend.taps()) == 1  # 실패 뒤의 탭과 입력은 나가지 않는다
    assert backend.count == 1
    assert not [c for c in backend.calls if c[0] == "type"]


def test_run_flow는_플로우의_timeout을_스텝_기본값으로_쓴다():
    runner, ft = make_runner(FakeBackend([]), poll=0.5)
    with pytest.raises(StepFailed) as exc:
        runner.run_flow(Flow("f", steps({"wait_visible": "없음"}), timeout=4))
    assert "4초 기다림" in exc.value.cause
    assert 4.0 <= ft.now < 5.0


def test_run_flow는_스텝이_없으면_아무_일도_하지_않는다():
    backend = FakeBackend([])
    events = []
    runner, _ = make_runner(backend, on_event=events.append)
    runner.run_flow(Flow("f", []))
    assert events == [] and backend.calls == []


# ── 중단 ─────────────────────────────────────────────────────────────────────


def stop_after_calls(n: int, mode: str = "now"):
    """n번 물어본 뒤부터 mode를 돌려주는 stop 함수."""
    asked = {"n": 0}

    def stop():
        asked["n"] += 1
        return mode if asked["n"] > n else None

    return stop


def test_stop이_now면_요소를_기다리는_중에도_Cancelled로_멈춘다():
    backend = FakeBackend([])
    runner, ft = make_runner(backend, poll=0.5, stop=stop_after_calls(6))
    with pytest.raises(Cancelled):
        runner.run_step(parse_step({"wait_visible": "없음"}), timeout=600)
    assert ft.now < 5  # 제한 시간 600초를 다 기다리지 않는다


def test_stop이_now면_sleep_중에도_Cancelled로_멈춘다():
    runner, ft = make_runner(FakeBackend([]), stop=stop_after_calls(3))
    with pytest.raises(Cancelled):
        runner.run_step(parse_step({"sleep": 600}))
    assert ft.now < 2


def test_stop이_now면_탭을_보내기_전에_멈춘다():
    backend = CounterApp()
    runner, _ = make_runner(backend, stop=lambda: "now")
    with pytest.raises(Cancelled):
        runner.run_step(parse_step({"tap": "더하기"}))
    assert backend.taps() == []


def test_run_flow에서_now_중단은_StepFailed가_아니라_Cancelled이고_step_fail_이벤트가_없다():
    backend = CounterApp()
    events = []
    stop_flag = {"mode": None}

    def on_event(event):
        events.append(event)
        if event["kind"] == "step_ok" and event["index"] == 0:
            stop_flag["mode"] = "now"

    runner, _ = make_runner(backend, on_event=on_event, stop=lambda: stop_flag["mode"])
    with pytest.raises(Cancelled) as exc:
        runner.run_flow(Flow("f", steps({"tap": "더하기"}, {"tap": "더하기"}, {"tap": "더하기"})))
    assert not isinstance(exc.value, StepFailed)
    assert [e["kind"] for e in events] == ["step_start", "step_ok"]
    assert backend.count == 1


def test_stop이_after면_플로우_도중에는_영향이_없다():
    backend = CounterApp()
    events = []
    runner, _ = make_runner(backend, on_event=events.append, stop=lambda: "after", settle=0.3)
    flow = Flow(
        "f",
        steps({"tap": "더하기"}, {"sleep": 1}, {"wait_visible": "초기화"}, {"tap": "더하기"}),
    )
    runner.run_flow(flow)
    assert backend.count == 2
    assert [e["kind"] for e in events].count("step_ok") == 4


def test_pause는_any_stop일_때만_after_요청으로_깨어난다():
    runner, ft = make_runner(FakeBackend([]), stop=lambda: "after")
    runner.pause(1.0)  # 플로우 안의 대기: after는 무시
    assert ft.now == pytest.approx(1.0)
    with pytest.raises(Cancelled):
        runner.pause(60.0, any_stop=True)  # 회차 사이 대기: after에도 깨어남
    assert ft.now == pytest.approx(1.0)


# ── check ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "condition,expected",
    [
        ({"visible": "더하기"}, True),
        ({"visible": {"id": "goal-label"}}, False),
        ({"visible": "확인"}, True),  # 여럿이어도 보이는 것이다
        ({"gone": "목표 달성"}, True),
        ({"gone": {"id": "add-button"}}, False),
        ({"text": {"id": "count-label"}, "equals": "횟수: 0"}, True),
        ({"text": {"id": "count-label"}, "equals": "횟수: 5"}, False),
        ({"text": {"id": "count-label"}, "contains": "횟수"}, True),
        ({"text": {"id": "count-label"}, "contains": "달성"}, False),
        ({"text": {"id": "goal-label"}, "contains": "달성"}, False),  # 요소가 없으면 거짓
    ],
    ids=[
        "visible_참", "visible_거짓", "visible_여럿", "gone_참", "gone_거짓",
        "equals_참", "equals_거짓", "contains_참", "contains_거짓", "text_요소없음",
    ],
)
def test_check는_조건을_기다리지_않고_판정한다(condition, expected):
    backend = CounterApp()
    runner, ft = make_runner(backend)
    assert runner.check(parse_condition(condition)) is expected
    assert backend.screen_calls == 1  # 한 번만 보고
    assert ft.sleeps == []  # 쉬지 않고
    assert backend.calls == []  # 기기에 아무것도 보내지 않는다


def test_check는_value의_글자도_본다():
    runner, _ = make_runner(FakeBackend([NAME_FIELD]))
    assert runner.check(parse_condition({"text": {"id": "name-field"}, "equals": "홍길동"})) is True


def test_check는_화면이_바뀌면_결과도_바뀐다():
    backend = CounterApp(goal=1)
    runner, _ = make_runner(backend)
    condition = parse_condition({"visible": "목표 달성"})
    assert runner.check(condition) is False
    runner.run_step(parse_step({"tap": "더하기"}))
    assert runner.check(condition) is True


def test_check는_조건이_아닌_동작을_거부한다():
    runner, _ = make_runner(CounterApp())
    with pytest.raises(SimapError, match="조건으로 쓸 수 없는"):
        runner.check(parse_step({"tap": "더하기"}))


# ── capture, screenshot ──────────────────────────────────────────────────────


def test_capture는_스크린샷과_요소_JSON을_저장한다(tmp_path):
    backend = CounterApp()
    runner, _ = make_runner(backend)
    saved = runner.capture(tmp_path / "fail-0001")
    assert saved == {"screenshot": "fail-0001.png", "elements": "fail-0001.json"}
    assert (tmp_path / "fail-0001.png").read_bytes().startswith(b"\x89PNG")
    elements = json.loads((tmp_path / "fail-0001.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in elements] == [e.id for e in backend.elements]
    assert elements[0]["label"] == "횟수: 0"
    assert {"type", "id", "label", "value", "x", "y", "w", "h"} <= set(elements[0])


def test_capture는_스크린샷이_실패해도_예외_없이_요소만_저장한다(tmp_path):
    backend = CounterApp()
    backend.fail_next = {"screenshot": "화면을 찍지 못했습니다"}
    runner, _ = make_runner(backend)
    saved = runner.capture(tmp_path / "fail-0001")
    assert saved == {"elements": "fail-0001.json"}
    assert not (tmp_path / "fail-0001.png").exists()
    assert len(json.loads((tmp_path / "fail-0001.json").read_text(encoding="utf-8"))) == len(backend.elements)


def test_capture는_화면_조회가_실패해도_예외_없이_스크린샷만_저장한다(tmp_path):
    backend = CounterApp()
    backend.fail_next = {"screen": "화면을 읽지 못했습니다"}
    runner, _ = make_runner(backend)
    assert runner.capture(tmp_path / "fail-0001") == {"screenshot": "fail-0001.png"}
    assert not (tmp_path / "fail-0001.json").exists()


def test_screenshot_스텝은_shots_dir가_있으면_이름대로_파일로_저장된다(tmp_path):
    backend = CounterApp()
    events = []
    runner, _ = make_runner(backend, on_event=events.append)
    flow = Flow("f", steps({"screenshot": "결과"}, "screenshot"))
    runner.run_flow(flow, shots_dir=tmp_path, tag="0003-")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["shot-0003-step2.png", "shot-0003-결과.png"]
    assert (tmp_path / "shot-0003-결과.png").read_bytes().startswith(b"\x89PNG")
    assert [e["kind"] for e in events] == ["step_start", "step_ok", "step_start", "step_ok"]


def test_screenshot_스텝은_shots_dir가_없으면_파일을_만들지_않는다(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    backend = CounterApp()
    runner, _ = make_runner(backend)
    runner.run_flow(Flow("f", steps({"screenshot": "결과"})))
    assert backend.calls == []
    assert list(tmp_path.iterdir()) == []


def test_screenshot_스텝이_실패하면_스텝_실패로_처리된다(tmp_path):
    backend = CounterApp()
    backend.fail_next = {"screenshot": "화면을 찍지 못했습니다"}
    runner, _ = make_runner(backend)
    with pytest.raises(StepFailed) as exc:
        runner.run_flow(Flow("f", steps("screenshot", {"tap": "더하기"})), shots_dir=tmp_path)
    assert exc.value.index == 0
    assert exc.value.cause == "화면을 찍지 못했습니다"
    assert backend.taps() == []
