"""loops: 루프 등록부, 실행 기록, 반복 규칙, 기기 잠금."""

import json
import os
import re
import subprocess
import sys
import time

import pytest
import yaml

from fakes import CounterApp, FakeBackend, FAST, UDID
from simap import loops as loopmod
from simap.errors import SimapError
from simap.flow import Flow, parse_condition, parse_step
from simap.loops import (
    Loop,
    Workspace,
    create_run,
    execute_run,
    loop_from_doc,
    request_stop,
    resolve_device,
    start,
)

HANGUL = re.compile("[가-힣]")
GOAL = {"visible": "목표 달성"}


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────


def make_flow(*raws, name="counter", timeout=0.05, app=None) -> Flow:
    """기본은 '더하기'를 한 번 누르는 플로우. 실패 테스트가 빨리 끝나도록 timeout이 짧다."""
    raws = raws or ({"tap": "더하기"},)
    return Flow(name, [parse_step(r) for r in raws], app=app, timeout=timeout)


def make_loop(name="반복", flow="counter", **kw) -> Loop:
    if "until" in kw and kw["until"] is not None:
        kw["until"] = parse_condition(kw["until"])
    return Loop(name=name, flow=flow, **kw)


def prepare(ws, backend, loop, flow=None) -> str:
    """start가 하는 준비(기기 고르기, 실행 기록 만들기)까지만 한다."""
    return create_run(ws, loop, flow or make_flow(), resolve_device(backend, loop.device))


def run(ws, backend, loop, flow=None, on_event=None):
    """포그라운드로 끝까지 돌린다. (끝난 상태, 이벤트 목록, run_id)"""
    run_id = prepare(ws, backend, loop, flow)
    events = []

    def collect(event):
        events.append(event)
        if on_event:
            on_event(event, run_id)

    state = execute_run(ws, run_id, backend, on_event=collect, runner_options=FAST)
    return state, events, run_id


def kinds(events) -> list[str]:
    return [e["kind"] for e in events]


def dead_pid() -> int:
    """이미 끝난 프로세스의 PID."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def lock_path():
    return loopmod.LOCKS_DIR / f"{UDID}.lock"


def set_state(ws, run_id, **changes) -> None:
    path = ws.run_dir(run_id) / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state.update(changes)
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


# ── loop_from_doc ────────────────────────────────────────────────────────────


def test_loop_from_doc_기본값():
    loop = loop_from_doc("매일", {"flow": "counter", "times": 3})
    assert loop == Loop(
        name="매일", flow="counter", device=None, times=3, until=None,
        max_minutes=None, pause=0.0, on_fail="stop",
    )


def test_loop_from_doc_모든_항목을_읽는다():
    loop = loop_from_doc(
        "매일",
        {"flow": "counter", "device": "Fake Phone", "times": 10, "until": GOAL,
         "max_minutes": 5, "pause": 2, "on_fail": "continue"},
    )
    assert loop.device == "Fake Phone"
    assert loop.times == 10
    assert loop.until == {"do": "wait_visible", "target": {"label": "목표 달성"}}
    assert loop.max_minutes == 5.0
    assert loop.pause == 2.0
    assert loop.on_fail == "continue"


@pytest.mark.parametrize("times", [1, 100000])
def test_loop_from_doc_times_경계값은_받는다(times):
    assert loop_from_doc("a", {"flow": "f", "times": times}).times == times


@pytest.mark.parametrize("max_minutes", [0.0005, 1, 10080])
def test_loop_from_doc_max_minutes_경계값은_받는다(max_minutes):
    assert loop_from_doc("a", {"flow": "f", "max_minutes": max_minutes}).max_minutes == max_minutes


@pytest.mark.parametrize("pause", [0, 0.5, 86400])
def test_loop_from_doc_pause_경계값은_받는다(pause):
    assert loop_from_doc("a", {"flow": "f", "times": 1, "pause": pause}).pause == pause


@pytest.mark.parametrize(
    "doc,message",
    [
        ({"times": 3}, "어떤 플로우"),
        ({"flow": "", "times": 3}, "어떤 플로우"),
        ({"flow": 3, "times": 3}, "어떤 플로우"),
        ({"flow": "f", "times": 0}, "반복 횟수"),
        ({"flow": "f", "times": -1}, "반복 횟수"),
        ({"flow": "f", "times": 100001}, "반복 횟수"),
        ({"flow": "f", "times": 2.5}, "반복 횟수"),
        ({"flow": "f", "times": "3"}, "반복 횟수"),
        ({"flow": "f", "times": True}, "반복 횟수"),
        ({"flow": "f", "max_minutes": 0}, "최대 실행 시간"),
        ({"flow": "f", "max_minutes": -1}, "최대 실행 시간"),
        ({"flow": "f", "max_minutes": 10081}, "최대 실행 시간"),
        ({"flow": "f", "max_minutes": "5"}, "최대 실행 시간"),
        ({"flow": "f", "max_minutes": True}, "최대 실행 시간"),
        ({"flow": "f", "max_minutes": float("nan")}, "최대 실행 시간"),
        ({"flow": "f", "times": 3, "pause": -1}, "쉬는 시간"),
        ({"flow": "f", "times": 3, "pause": 86401}, "쉬는 시간"),
        ({"flow": "f", "times": 3, "pause": "2"}, "쉬는 시간"),
        ({"flow": "f", "times": 3, "pause": True}, "쉬는 시간"),
        ({"flow": "f", "times": 3, "on_fail": "retry"}, "on_fail"),
        ({"flow": "f", "times": 3, "on_fail": True}, "on_fail"),
        ({"flow": "f", "times": 3, "until": {"tapped": "x"}}, "조건"),
        ({"flow": "f", "times": 3, "until": "목표 달성"}, "조건"),
        ({"flow": "f", "times": 3, "device": 3}, "device"),
        ({"flow": "f", "times": 3, "forever": True}, "forever"),
        ({"flow": "f", "times": 3, "time": 3, "paus": 1}, "paus, time"),
        ("counter", "설정"),
        (None, "설정"),
        (["flow", "f"], "설정"),
    ],
    ids=lambda v: None if isinstance(v, str) and HANGUL.search(v) else repr(v)[:50],
)
def test_loop_from_doc_잘못된_설정은_한국어_오류로_거부한다(doc, message):
    with pytest.raises(SimapError) as exc:
        loop_from_doc("a", doc)
    assert message in str(exc.value)
    assert HANGUL.search(str(exc.value))


def test_loop_from_doc_until만_있고_times와_max_minutes가_없으면_거부한다():
    with pytest.raises(SimapError) as exc:
        loop_from_doc("a", {"flow": "f", "until": GOAL})
    assert "끝나지 않습니다" in str(exc.value)
    assert "최대 횟수" in str(exc.value) and "최대 실행 시간" in str(exc.value)


@pytest.mark.parametrize("extra", [{"times": 5}, {"max_minutes": 1}], ids=["times", "max_minutes"])
def test_loop_from_doc_until은_끝을_정하는_규칙과_함께면_받는다(extra):
    assert loop_from_doc("a", {"flow": "f", "until": GOAL, **extra}).until is not None


@pytest.mark.parametrize(
    "doc",
    [{"flow": "f"}, {"flow": "f", "pause": 3}, {"flow": "f", "on_fail": "continue"}, {"flow": "f", "times": None}],
    ids=["flow만", "pause만", "on_fail만", "times_null"],
)
def test_loop_from_doc_끝을_정하는_규칙이_하나도_없으면_거부한다(doc):
    with pytest.raises(SimapError, match="반복 횟수, 종료 조건, 최대 실행 시간 중 하나"):
        loop_from_doc("a", doc)


@pytest.mark.parametrize("name", ["a/b", "..", "../evil", "/etc/passwd", ".hidden", "", "   ", "a\\b", "끝.", "x" * 61])
def test_loop_from_doc_경로로_쓰일_수_있는_이름은_거부한다(name):
    with pytest.raises(SimapError, match="루프 이름"):
        loop_from_doc(name, {"flow": "f", "times": 1})


LOOP_DOCS = [
    {"flow": "counter", "times": 3},
    {"flow": "counter", "times": 100, "until": {"visible": "목표 달성"}},
    {"flow": "counter", "max_minutes": 2.5, "until": {"gone": {"id": "add-button"}}},
    {"flow": "counter", "times": 5, "until": {"text": {"id": "count-label"}, "equals": "횟수: 5"}},
    {"flow": "counter", "times": 5, "until": {"text": "횟수", "contains": "5"}},
    {"flow": "counter", "device": "Fake Phone", "times": 2, "max_minutes": 10.0, "pause": 1.5, "on_fail": "continue"},
]


@pytest.mark.parametrize("doc", LOOP_DOCS, ids=lambda d: ",".join(k for k in d if k != "flow"))
def test_to_doc과_loop_from_doc은_왕복해도_같다(doc):
    loop = loop_from_doc("왕복", doc)
    assert loop.to_doc() == doc
    assert loop_from_doc("왕복", loop.to_doc()) == loop


def test_to_doc은_YAML을_거쳐도_같은_루프로_돌아온다():
    loop = loop_from_doc("왕복", LOOP_DOCS[-1] | {"until": {"text": {"id": "count-label"}, "equals": "횟수: 5"}})
    text = yaml.safe_dump(loop.to_doc(), allow_unicode=True)
    assert loop_from_doc("왕복", yaml.safe_load(text)) == loop


def test_to_dict를_다시_읽어도_같은_루프다():
    loop = loop_from_doc("왕복", LOOP_DOCS[1])
    assert loop_from_doc("왕복", loop.to_dict()) == loop
    assert loop.to_dict()["rule"] == loop.rule_text()


@pytest.mark.parametrize(
    "doc,expected",
    [
        ({"times": 3}, "3회 · 실패하면 멈춤"),
        ({"times": 3, "on_fail": "continue"}, "3회 · 실패해도 계속"),
        ({"times": 3, "pause": 2}, "3회 · 회차 사이 2초 쉬기 · 실패하면 멈춤"),
        ({"times": 3, "pause": 0.5}, "3회 · 회차 사이 0.5초 쉬기 · 실패하면 멈춤"),
        ({"max_minutes": 5}, "계속 반복 · 최대 5분 · 실패하면 멈춤"),
        ({"times": 3, "max_minutes": 1.5}, "3회 · 최대 1.5분 · 실패하면 멈춤"),
        ({"until": GOAL, "times": 10}, "“목표 달성” 보일 때까지 · 최대 10회 · 실패하면 멈춤"),
        ({"until": {"gone": {"id": "spinner"}}, "max_minutes": 5}, "#spinner 사라질 때까지 · 최대 5분 · 실패하면 멈춤"),
        (
            {"until": {"text": {"id": "count-label"}, "equals": "횟수: 5"}, "times": 10, "max_minutes": 5,
             "pause": 1, "on_fail": "continue"},
            "#count-label 글자가 “횟수: 5”일 때까지 · 최대 10회 · 최대 5분 · 회차 사이 1초 쉬기 · 실패해도 계속",
        ),
        (
            {"until": {"text": "횟수", "contains": "5"}, "times": 10},
            "“횟수” 글자에 “5” 포함될 때까지 · 최대 10회 · 실패하면 멈춤",
        ),
    ],
    ids=["times", "continue", "pause", "pause_소수", "max_minutes", "times+max", "until+times", "until+max",
         "전부", "contains"],
)
def test_rule_text는_규칙_조합을_한국어_문구로_보여_준다(doc, expected):
    assert loop_from_doc("a", {"flow": "f", **doc}).rule_text() == expected


# ── Workspace: 플로우 ────────────────────────────────────────────────────────


def test_플로우를_저장하고_다시_불러온다(ws):
    flow = make_flow("launch", {"tap": {"id": "add-button"}}, {"swipe": "up"}, app="dev.simap.demo", timeout=3)
    path = ws.save_flow(flow)
    assert path == ws.root / "flows" / "counter.yaml"
    loaded = ws.load_flow("counter")
    assert loaded == flow


def test_플로우_목록은_이름순이다(ws):
    assert ws.flow_names() == []
    for name in ("나", "가", "b"):
        ws.save_flow(make_flow(name=name))
    assert ws.flow_names() == ["b", "가", "나"]


def test_없는_플로우를_불러오면_지금_있는_플로우를_알려_준다(ws):
    ws.save_flow(make_flow(name="로그인"))
    with pytest.raises(SimapError) as exc:
        ws.load_flow("없는것")
    assert "'없는것' 플로우가 없습니다" in str(exc.value)
    assert "로그인" in str(exc.value)


def test_플로우를_삭제한다(ws):
    ws.save_flow(make_flow())
    ws.delete_flow("counter")
    assert ws.flow_names() == []
    assert not (ws.root / "flows" / "counter.yaml").exists()


def test_없는_플로우는_삭제할_수_없다(ws):
    with pytest.raises(SimapError, match="'없는것' 플로우가 없습니다"):
        ws.delete_flow("없는것")


def test_루프가_쓰는_플로우는_삭제를_거부한다(ws):
    ws.save_flow(make_flow())
    ws.save_loop(make_loop("아침", times=1))
    ws.save_loop(make_loop("저녁", times=1))
    with pytest.raises(SimapError) as exc:
        ws.delete_flow("counter")
    assert "아침" in str(exc.value) and "저녁" in str(exc.value)
    assert ws.flow_names() == ["counter"]

    ws.delete_loop("아침")
    ws.delete_loop("저녁")
    ws.delete_flow("counter")  # 쓰는 루프가 없어지면 지울 수 있다
    assert ws.flow_names() == []


@pytest.mark.parametrize("name", ["../evil", "a/b", "..", "/tmp/evil", ".hidden", ""])
def test_플로우_이름에_경로가_들어가면_저장_불러오기_삭제를_모두_거부한다(ws, tmp_path, name):
    with pytest.raises(SimapError, match="플로우 이름"):
        ws.save_flow(make_flow(name=name))
    with pytest.raises(SimapError, match="플로우 이름"):
        ws.load_flow(name)
    with pytest.raises(SimapError, match="플로우 이름"):
        ws.delete_flow(name)
    assert not list(tmp_path.rglob("*.yaml"))  # 작업 폴더 밖에도 안에도 아무것도 생기지 않았다


def test_삭제는_작업_폴더_밖의_파일을_건드리지_않는다(ws, tmp_path):
    outside = tmp_path / "evil.yaml"
    outside.write_text("steps: []", encoding="utf-8")
    with pytest.raises(SimapError):
        ws.delete_flow("../evil")
    with pytest.raises(SimapError):
        ws.delete_flow("../../evil")
    assert outside.exists()


# ── Workspace: 루프 ──────────────────────────────────────────────────────────


def test_루프를_저장하고_조회한다(ws):
    ws.save_flow(make_flow())
    loop = make_loop("아침", times=10, until=GOAL, pause=1.5, on_fail="continue", device="Fake Phone")
    ws.save_loop(loop)
    assert ws.get_loop("아침") == loop
    assert ws.loops() == {"아침": loop}
    doc = yaml.safe_load(ws.loops_file.read_text(encoding="utf-8"))
    assert doc == {"loops": {"아침": loop.to_doc()}}


def test_등록된_루프가_없으면_빈_목록이다(ws):
    assert ws.loops() == {}


def test_없는_플로우를_가리키는_루프는_저장을_거부한다(ws):
    with pytest.raises(SimapError, match="'counter' 플로우가 없습니다"):
        ws.save_loop(make_loop("아침", times=1))
    assert ws.loops() == {}


def test_replace_False에서는_같은_이름의_루프를_거부한다(ws):
    ws.save_flow(make_flow())
    ws.save_loop(make_loop("아침", times=1), replace=False)
    with pytest.raises(SimapError, match="'아침' 루프가 이미 있습니다"):
        ws.save_loop(make_loop("아침", times=9), replace=False)
    assert ws.get_loop("아침").times == 1


def test_replace_기본값에서는_같은_이름의_루프를_덮어쓴다(ws):
    ws.save_flow(make_flow())
    ws.save_loop(make_loop("아침", times=1))
    ws.save_loop(make_loop("저녁", times=2))
    ws.save_loop(make_loop("아침", times=9))
    assert ws.get_loop("아침").times == 9
    assert list(ws.loops()) == ["아침", "저녁"]


def test_없는_루프를_조회하면_등록된_루프를_알려_준다(ws):
    ws.save_flow(make_flow())
    ws.save_loop(make_loop("아침", times=1))
    with pytest.raises(SimapError) as exc:
        ws.get_loop("점심")
    assert "'점심' 루프가 없습니다" in str(exc.value)
    assert "아침" in str(exc.value)


def test_루프를_삭제한다(ws):
    ws.save_flow(make_flow())
    ws.save_loop(make_loop("아침", times=1))
    ws.save_loop(make_loop("저녁", times=1))
    ws.delete_loop("아침")
    assert list(ws.loops()) == ["저녁"]


def test_없는_루프는_삭제할_수_없다(ws):
    with pytest.raises(SimapError, match="'점심' 루프가 없습니다"):
        ws.delete_loop("점심")


def test_실행_중인_루프는_삭제를_거부한다(ws):
    backend = CounterApp()
    ws.save_flow(make_flow())
    loop = make_loop("아침", times=1)
    ws.save_loop(loop)
    run_id = prepare(ws, backend, loop)  # 이 프로세스의 PID로 '시작하는 중' 상태가 된다
    with pytest.raises(SimapError, match="'아침' 루프가 실행 중입니다"):
        ws.delete_loop("아침")
    assert "아침" in ws.loops()

    execute_run(ws, run_id, backend, runner_options=FAST)
    ws.delete_loop("아침")  # 끝난 뒤에는 지울 수 있다
    assert ws.loops() == {}


@pytest.mark.parametrize(
    "text",
    ["loops: [", "loops:\n  a: {flow: f, times: 1\n", "loops: [a, b]", "loops: {아침: 3}",
     "loops: {아침: {flow: f}}", "loops: {아침: {flow: f, times: 0}}", "loops: {a/b: {flow: f, times: 1}}"],
    ids=["YAML_깨짐", "괄호_안_닫힘", "loops가_목록", "설정이_숫자", "규칙_없음", "times_범위", "이름에_슬래시"],
)
def test_loops_yaml이_깨졌으면_한국어_오류를_낸다(ws, text):
    ws.root.mkdir(parents=True)
    ws.loops_file.write_text(text, encoding="utf-8")
    with pytest.raises(SimapError) as exc:
        ws.loops()
    assert "loops.yaml" in str(exc.value)
    assert HANGUL.search(str(exc.value))


def test_loops_yaml의_어느_루프가_잘못됐는지_알려_준다(ws):
    ws.root.mkdir(parents=True)
    ws.loops_file.write_text("loops:\n  아침: {flow: f, times: 1}\n  저녁: {flow: f, times: 0}\n", encoding="utf-8")
    with pytest.raises(SimapError, match="'저녁'.*반복 횟수"):
        ws.loops()


@pytest.mark.parametrize("text", ["- 아침\n- 저녁\n", "그냥 글자"], ids=["최상위가_목록", "최상위가_글자"])
def test_loops_yaml의_최상위가_묶음이_아니어도_한국어_오류를_낸다(ws, text):
    ws.root.mkdir(parents=True)
    ws.loops_file.write_text(text, encoding="utf-8")
    with pytest.raises(SimapError, match="loops.yaml"):
        ws.loops()


def test_빈_loops_yaml은_루프가_없는_것으로_본다(ws):
    ws.root.mkdir(parents=True)
    ws.loops_file.write_text("", encoding="utf-8")
    assert ws.loops() == {}


# ── Workspace: 실행 기록 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("run_id", ["", "../x", "..", "a/b", ".hidden", "/etc", "../../etc/passwd"])
def test_run_dir는_잘못된_run_id를_거부한다(ws, run_id):
    with pytest.raises(SimapError, match="실행 ID가 올바르지 않습니다"):
        ws.run_dir(run_id)
    with pytest.raises(SimapError):
        ws.read_run(run_id)
    with pytest.raises(SimapError):
        ws.events(run_id)


def test_run_dir는_작업_폴더의_실행_기록_폴더_안을_가리킨다(ws):
    assert ws.run_dir("20261222-101010-abcd") == ws.root / ".simap" / "runs" / "20261222-101010-abcd"


def test_없는_실행_기록을_읽으면_오류다(ws):
    with pytest.raises(SimapError, match="실행 기록이 없습니다"):
        ws.read_run("20260101-000000-ffff")
    assert ws.events("20260101-000000-ffff") == []


def test_runs와_latest_run은_루프별로_최근_실행부터_돌려준다(ws):
    assert ws.runs() == []
    assert ws.latest_run("아침") is None
    backend = CounterApp()
    flow = make_flow({"wait_visible": "더하기"})
    _, _, first = run(ws, backend, make_loop("아침", times=1), flow)
    _, _, other = run(ws, backend, make_loop("저녁", times=1), flow)
    assert {r["run_id"] for r in ws.runs()} == {first, other}
    assert [r["run_id"] for r in ws.runs("아침")] == [first]
    assert ws.latest_run("저녁")["run_id"] == other
    assert len(ws.runs(limit=1)) == 1


# ── resolve_device ───────────────────────────────────────────────────────────


def devices_backend(*devices) -> FakeBackend:
    backend = FakeBackend()
    backend.device_list = [
        {"udid": udid, "name": name, "os": "iOS 27.0", "booted": booted} for udid, name, booted in devices
    ]
    return backend


def test_기기_지정이_없고_켜진_기기가_1대면_그_기기를_고른다():
    backend = devices_backend(("A", "Phone A", False), ("B", "Phone B", True), ("C", "Phone C", False))
    assert resolve_device(backend, None)["udid"] == "B"
    assert resolve_device(backend, "")["udid"] == "B"


def test_기기_지정이_없고_켜진_기기가_없으면_오류다():
    backend = devices_backend(("A", "Phone A", False), ("B", "Phone B", False))
    with pytest.raises(SimapError, match="켜져 있는 기기가 없습니다"):
        resolve_device(backend, None)


def test_기기_지정이_없고_켜진_기기가_여러_대면_후보를_알려_주며_오류다():
    backend = devices_backend(("A", "Phone A", True), ("B", "Phone B", True), ("C", "Phone C", False))
    with pytest.raises(SimapError) as exc:
        resolve_device(backend, None)
    message = str(exc.value)
    assert "여러 대" in message
    assert "Phone A" in message and "Phone B" in message and "Phone C" not in message


@pytest.mark.parametrize("spec,udid", [("Phone C", "C"), ("C", "C"), ("Phone A", "A"), ("A", "A")])
def test_이름이나_UDID로_기기를_지정한다(spec, udid):
    backend = devices_backend(("A", "Phone A", True), ("B", "Phone B", True), ("C", "Phone C", False))
    device = resolve_device(backend, spec)
    assert device["udid"] == udid
    assert device["booted"] is (udid != "C")  # 꺼진 기기도 지정하면 고를 수 있다


def test_없는_기기를_지정하면_오류다():
    backend = devices_backend(("A", "Phone A", True))
    with pytest.raises(SimapError, match="'Phone Z' 기기가 없습니다"):
        resolve_device(backend, "Phone Z")


def test_같은_이름이_여러_대면_켜진_것을_고른다():
    backend = devices_backend(("A", "Phone", False), ("B", "Phone", True), ("C", "Phone", False))
    assert resolve_device(backend, "Phone")["udid"] == "B"


@pytest.mark.parametrize("booted", [(False, False), (True, True)], ids=["모두_꺼짐", "둘_다_켜짐"])
def test_같은_이름이_여러_대인데_켜진_것으로_하나를_못_고르면_UDID를_알려_주며_오류다(booted):
    backend = devices_backend(("A", "Phone", booted[0]), ("B", "Phone", booted[1]))
    with pytest.raises(SimapError) as exc:
        resolve_device(backend, "Phone")
    message = str(exc.value)
    assert "2대" in message and "UDID" in message
    assert "A" in message and "B" in message


def test_같은_이름이_여러_대여도_UDID로_지정하면_그_기기다():
    backend = devices_backend(("A", "Phone", True), ("B", "Phone", True))
    assert resolve_device(backend, "B")["udid"] == "B"


# ── 반복 규칙: times ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("times", [1, 3, 7])
def test_times가_N이면_정확히_N회_시도하고_done으로_끝난다(ws, times):
    backend = CounterApp(goal=999)
    state, events, _ = run(ws, backend, make_loop(times=times))
    assert state["status"] == "done"
    assert state["status_text"] == "완료"
    assert state["iteration"] == times
    assert (state["ok"], state["failed"]) == (times, 0)
    assert backend.count == times
    assert len(backend.taps()) == times
    assert kinds(events).count("iter_start") == times


def test_start는_작업_폴더의_플로우를_읽어_포그라운드로_끝까지_돌린다(ws):
    backend = CounterApp()
    ws.save_flow(make_flow({"wait_visible": "더하기"}, {"expect_text": {"id": "count-label", "contains": "횟수"}}))
    loop = make_loop("확인만", times=3)
    ws.save_loop(loop)
    events = []
    state = start(ws, backend, loop, on_event=events.append)
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 3, 0)
    assert state["loop"] == "확인만" and state["flow"] == "counter"
    assert state["device"]["udid"] == UDID
    assert kinds(events)[0] == "run_start" and kinds(events)[-1] == "run_end"
    assert ws.latest_run("확인만")["run_id"] == state["run_id"]


def test_start는_넘겨준_플로우로_실제_탭을_보낸다(ws):
    backend = CounterApp()
    state = start(ws, backend, make_loop(times=1), flow=make_flow())
    assert state["status"] == "done"
    assert backend.count == 1


def test_start는_스텝이_없는_플로우를_거부한다(ws):
    with pytest.raises(SimapError, match="스텝이 없습니다"):
        start(ws, CounterApp(), make_loop(times=1), flow=Flow("빈것", []))
    assert ws.runs() == []


def test_start는_없는_플로우를_가리키면_실행_기록을_만들지_않고_거부한다(ws):
    with pytest.raises(SimapError, match="'counter' 플로우가 없습니다"):
        start(ws, CounterApp(), make_loop(times=1))
    assert ws.runs() == []


def test_꺼진_기기를_지정하면_먼저_켠_뒤_실행한다(ws):
    backend = CounterApp()
    state, events, _ = run(ws, backend, make_loop(times=1, device="Fake Phone 2"))
    assert state["status"] == "done"
    assert backend.calls[0] == ("boot", "FAKE-0002")
    assert backend.taps()[0][1] == "FAKE-0002"
    assert kinds(events)[:2] == ["info", "run_start"]


# ── 반복 규칙: until ─────────────────────────────────────────────────────────


def test_until이_처음부터_참이면_0회로_끝나고_탭은_보내지_않는다(ws):
    backend = CounterApp(goal=0)  # 시작부터 '목표 달성'이 보인다
    state, events, _ = run(ws, backend, make_loop(times=10, until=GOAL))
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (0, 0, 0)
    assert backend.taps() == []
    assert backend.calls == []
    assert kinds(events) == ["run_start", "run_end"]
    assert "조건 충족" in state["message"]


def test_until과_times가_함께면_조건이_된_회차에서_멈춘다(ws):
    backend = CounterApp(goal=5)
    state, _, _ = run(ws, backend, make_loop(times=20, until=GOAL))
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (5, 5, 0)
    assert backend.count == 5
    assert "조건 충족" in state["message"]


def test_until이_마지막_회차에서_충족되면_exhausted가_아니라_done이다(ws):
    backend = CounterApp(goal=5)
    state, _, _ = run(ws, backend, make_loop(times=5, until=GOAL))
    assert state["status"] == "done"
    assert state["iteration"] == 5


def test_times를_다_써도_조건이_안_되면_exhausted다(ws):
    backend = CounterApp(goal=5)
    state, events, _ = run(ws, backend, make_loop(times=3, until=GOAL))
    assert state["status"] == "exhausted"
    assert state["status_text"] == "조건 미충족"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 3, 0)
    assert backend.count == 3
    assert "3회" in state["message"] and "충족되지 않았습니다" in state["message"]
    assert events[-1]["status"] == "exhausted"


@pytest.mark.parametrize(
    "until,expected",
    [
        ({"text": {"id": "count-label"}, "equals": "횟수: 3"}, 3),
        ({"text": {"id": "count-label"}, "contains": "4"}, 4),
        ({"gone": {"id": "add-button"}}, 2),  # break_after=2: 두 번 누르면 버튼이 사라진다
    ],
    ids=["text_equals", "text_contains", "gone"],
)
def test_until은_text와_gone_조건으로도_멈춘다(ws, until, expected):
    backend = CounterApp(goal=999)
    backend.break_after = 2 if "gone" in until else None
    state, _, _ = run(ws, backend, make_loop(times=10, until=until))
    assert state["status"] == "done"
    assert state["iteration"] == expected
    assert backend.count == expected


# ── 반복 규칙: on_fail ───────────────────────────────────────────────────────


def test_on_fail_stop이면_실패한_회차에서_멈추고_failed다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 2  # 3회차에 더하기 버튼이 없다
    flow = make_flow({"wait_visible": {"id": "count-label"}}, {"tap": "더하기"}, {"wait_visible": "초기화"})
    state, events, run_id = run(ws, backend, make_loop(times=10, on_fail="stop"), flow)

    assert state["status"] == "failed"
    assert state["status_text"] == "실패"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 2, 1)
    assert kinds(events).count("iter_start") == 3  # 4회차는 시작하지 않는다

    assert len(state["failures"]) == 1
    failure = state["failures"][0]
    assert failure["iteration"] == 3
    assert failure["step"] == 2  # 사람이 읽는 1부터의 번호
    assert failure["label"] == "누르기 “더하기”"
    assert "“더하기”" in failure["error"] and "0.05초 기다림" in failure["error"]
    assert "2번 스텝" in state["message"] and "누르기 “더하기”" in state["message"]

    d = ws.run_dir(run_id)
    assert failure["screenshot"] == "fail-0003.png"
    assert failure["elements"] == "fail-0003.json"
    assert (d / "fail-0003.png").read_bytes().startswith(b"\x89PNG")
    labels = [e["label"] for e in json.loads((d / "fail-0003.json").read_text(encoding="utf-8"))]
    assert "횟수: 2" in labels and "더하기" not in labels  # 실패 당시의 화면
    assert sorted(p.name for p in d.glob("fail-*")) == ["fail-0003.json", "fail-0003.png"]

    assert [e for e in events if e["kind"] == "iter_fail"] == [
        {"t": events[-2]["t"], "kind": "iter_fail", **failure}
    ]
    assert events[-1]["kind"] == "run_end" and events[-1]["status"] == "failed"


def test_on_fail_기본값은_stop이다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 1
    state, _, _ = run(ws, backend, make_loop(times=5))
    assert state["status"] == "failed"
    assert (state["iteration"], state["ok"], state["failed"]) == (2, 1, 1)


def test_on_fail_continue면_실패해도_다음_회차로_가고_실패도_시도_횟수에_들어간다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 2
    state, events, run_id = run(ws, backend, make_loop(times=5, on_fail="continue"))

    assert state["status"] == "done"
    assert state["iteration"] == 5
    assert (state["ok"], state["failed"]) == (2, 3)
    assert state["ok"] + state["failed"] == state["iteration"] == state["times"]
    assert backend.count == 2
    assert [f["iteration"] for f in state["failures"]] == [3, 4, 5]
    assert {f["step"] for f in state["failures"]} == {1}
    assert [e["kind"] for e in events if e["kind"].startswith("iter_")] == [
        "iter_start", "iter_ok", "iter_start", "iter_ok",
        "iter_start", "iter_fail", "iter_start", "iter_fail", "iter_start", "iter_fail",
    ]
    names = sorted(p.name for p in ws.run_dir(run_id).glob("fail-*.png"))
    assert names == ["fail-0003.png", "fail-0004.png", "fail-0005.png"]


def test_on_fail_continue에서_실패한_뒤에_다시_성공할_수_있다(ws):
    backend = CounterApp(goal=999)
    backend.fail_next = {"tap": "탭을 보내지 못했습니다"}  # 1회차의 탭만 실패
    state, _, _ = run(ws, backend, make_loop(times=3, on_fail="continue"))
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 2, 1)
    assert state["failures"][0]["error"] == "탭을 보내지 못했습니다"
    assert backend.count == 2  # 실패한 탭은 다시 보내지 않았다


def test_until과_on_fail_continue에서_실패로_times를_다_쓰면_exhausted다(ws):
    backend = CounterApp(goal=5)
    backend.break_after = 1
    state, _, _ = run(ws, backend, make_loop(times=3, until=GOAL, on_fail="continue"))
    assert state["status"] == "exhausted"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 1, 2)


def test_실행_중_예상하지_못한_오류가_나도_failed로_기록하고_잠금을_푼다(ws):
    backend = CounterApp()

    def boom(*args, **kwargs):
        raise RuntimeError("쾅")

    backend.tap = boom
    state, events, _ = run(ws, backend, make_loop(times=3))
    assert state["status"] == "failed"
    assert "RuntimeError" in state["message"] and "쾅" in state["message"]
    assert events[-1]["kind"] == "run_end"
    assert not lock_path().exists()


# ── 반복 규칙: pause ─────────────────────────────────────────────────────────


def test_pause는_회차가_끝난_뒤에만_들어가고_마지막_회차_뒤에는_쉬지_않는다(ws):
    backend = CounterApp(goal=999)
    started = time.monotonic()
    state, events, _ = run(ws, backend, make_loop(times=3, pause=0.05))
    elapsed = time.monotonic() - started

    assert state["status"] == "done"
    assert [k for k in kinds(events) if k in ("iter_start", "iter_ok", "pause")] == [
        "iter_start", "iter_ok", "pause",
        "iter_start", "iter_ok", "pause",
        "iter_start", "iter_ok",
    ]
    assert [e["seconds"] for e in events if e["kind"] == "pause"] == [0.05, 0.05]
    assert kinds(events)[-2:] == ["iter_ok", "run_end"]  # 마지막 회차 뒤에는 쉬지 않는다
    assert elapsed >= 0.1  # 실제로 두 번 쉬었다


def test_pause가_없으면_pause_이벤트가_없다(ws):
    _, events, _ = run(ws, CounterApp(goal=999), make_loop(times=3))
    assert "pause" not in kinds(events)


def test_times가_1이면_pause가_있어도_쉬지_않는다(ws):
    _, events, _ = run(ws, CounterApp(goal=999), make_loop(times=1, pause=30))
    assert "pause" not in kinds(events)


def test_on_fail_continue에서는_실패한_회차_뒤에도_쉰다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 1
    _, events, _ = run(ws, backend, make_loop(times=3, pause=0.01, on_fail="continue"))
    assert [k for k in kinds(events) if k.startswith("iter_") or k == "pause"] == [
        "iter_start", "iter_ok", "pause",
        "iter_start", "iter_fail", "pause",
        "iter_start", "iter_fail",
    ]


def test_on_fail_stop으로_멈출_때는_쉬지_않는다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 1
    state, events, _ = run(ws, backend, make_loop(times=5, pause=0.01))
    assert state["status"] == "failed"
    assert kinds(events).count("pause") == 1  # 1회차 뒤 한 번뿐, 실패한 2회차 뒤에는 없다
    assert kinds(events)[-2:] == ["iter_fail", "run_end"]


def test_until이_충족된_마지막_회차_뒤에는_쉬지_않는다(ws):
    backend = CounterApp(goal=2)
    state, events, _ = run(ws, backend, make_loop(times=10, until=GOAL, pause=0.01))
    assert state["iteration"] == 2
    assert kinds(events).count("pause") == 1  # 1회차와 2회차 사이 한 번


def test_until이_있어도_times를_다_쓴_마지막_회차_뒤에는_쉬지_않는다(ws):
    backend = CounterApp(goal=999)
    state, events, _ = run(ws, backend, make_loop(times=3, until=GOAL, pause=0.01))
    assert state["status"] == "exhausted"
    assert kinds(events).count("pause") == 2


# ── 반복 규칙: max_minutes ───────────────────────────────────────────────────

SLOW_FLOW = ({"tap": "더하기"}, {"sleep": 0.15})  # 한 회차가 0.15초 넘게 걸린다
SHORT = 0.002  # 분 = 0.12초


def test_max_minutes가_지나면_새_회차를_시작하지_않는다(ws):
    backend = CounterApp(goal=999)
    state, events, _ = run(ws, backend, make_loop(max_minutes=SHORT), make_flow(*SLOW_FLOW))
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (1, 1, 0)  # 진행 중이던 회차는 끝까지 한다
    assert backend.count == 1
    assert kinds(events).count("iter_start") == 1
    assert "최대 실행 시간" in state["message"]


def test_max_minutes_안에서는_여러_회차를_돈다(ws):
    backend = CounterApp(goal=999)
    state, _, _ = run(ws, backend, make_loop(max_minutes=0.0005), make_flow({"tap": "더하기"}, {"sleep": 0.01}))
    assert state["status"] == "done"
    assert 2 <= state["iteration"] <= 4  # 0.03초 동안 0.01초짜리 회차
    assert state["ok"] == state["iteration"] == backend.count


def test_times와_max_minutes가_함께면_먼저_닿는_쪽에서_끝난다(ws):
    backend = CounterApp(goal=999)
    state, _, _ = run(ws, backend, make_loop(times=50, max_minutes=SHORT), make_flow(*SLOW_FLOW))
    assert state["status"] == "done"
    assert state["iteration"] == 1

    state, _, _ = run(ws, backend, make_loop(times=2, max_minutes=5))
    assert state["iteration"] == 2
    assert "2회" in state["message"]


def test_until과_max_minutes에서_시간이_지나도_조건이_안_되면_exhausted다(ws):
    backend = CounterApp(goal=999)
    state, _, _ = run(ws, backend, make_loop(until=GOAL, max_minutes=SHORT), make_flow(*SLOW_FLOW))
    assert state["status"] == "exhausted"
    assert state["iteration"] == 1
    assert "충족되지 않았습니다" in state["message"]


def test_회차_사이_pause는_max_minutes를_넘겨서_쉬지_않는다(ws):
    backend = CounterApp(goal=999)
    started = time.monotonic()
    state, events, _ = run(ws, backend, make_loop(max_minutes=SHORT, pause=30))
    assert time.monotonic() - started < 2  # pause 30초를 다 쉬지 않는다
    assert state["status"] == "done"
    assert state["iteration"] == 1
    assert kinds(events).count("pause") == 1


# ── 중단 ─────────────────────────────────────────────────────────────────────

THREE_TAPS = ({"tap": "더하기"}, {"tap": "더하기"}, {"tap": "더하기"})


def test_after_중단은_진행_중인_회차를_끝내고_멈춘다(ws):
    backend = CounterApp(goal=999)

    def on_event(event, run_id):
        if event["kind"] == "iter_start" and event["iteration"] == 2:
            (ws.run_dir(run_id) / "stop").write_text("after", encoding="utf-8")

    state, events, _ = run(ws, backend, make_loop(times=10), make_flow(*THREE_TAPS), on_event)
    assert state["status"] == "stopped"
    assert state["status_text"] == "중단함"
    assert (state["iteration"], state["ok"], state["failed"]) == (2, 2, 0)
    assert backend.count == 6  # 2회차의 세 탭을 모두 마쳤다
    assert kinds(events)[-2:] == ["iter_ok", "run_end"]
    assert events[-1]["status"] == "stopped"


def test_now_중단은_회차_도중에_멈춘다(ws):
    backend = CounterApp(goal=999)

    def on_event(event, run_id):
        if event["kind"] == "step_start" and event["index"] == 1 and state_of(ws, run_id)["iteration"] == 2:
            (ws.run_dir(run_id) / "stop").write_text("now", encoding="utf-8")

    state, events, _ = run(ws, backend, make_loop(times=10), make_flow(*THREE_TAPS), on_event)
    assert state["status"] == "stopped"
    assert state["iteration"] == 2
    assert (state["ok"], state["failed"]) == (1, 0)  # 끊긴 회차는 성공도 실패도 아니다
    assert backend.count == 4  # 2회차는 첫 탭까지만
    assert kinds(events)[-2:] == ["step_start", "run_end"]
    assert "바로" in state["message"]
    assert state["failures"] == []


def state_of(ws, run_id) -> dict:
    return json.loads((ws.run_dir(run_id) / "state.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "mode,count,next_status",
    [
        ("after", 6, "stopping"),  # 2회차를 마저 도는 동안은 '멈추는 중'
        ("now", 3, "stopped"),  # 2회차의 첫 스텝도 시작하지 않고 끝난다
    ],
)
def test_request_stop으로_실행_중인_루프를_멈춘다(ws, mode, count, next_status):
    backend = CounterApp(goal=999)
    seen = {}

    def on_event(event, run_id):
        if event["kind"] == "iter_start" and event["iteration"] == 2:
            seen["before"] = request_stop(ws, run_id, mode)["status"]
        elif "before" in seen and "during" not in seen:
            seen["during"] = ws.read_run(run_id)["status"]

    state, _, run_id = run(ws, backend, make_loop(times=10), make_flow(*THREE_TAPS), on_event)
    assert (ws.run_dir(run_id) / "stop").read_text(encoding="utf-8") == mode
    assert seen == {"before": "running", "during": next_status}
    assert state["status"] == "stopped"
    assert backend.count == count


def test_실행_전에_들어온_중단_요청은_한_회차도_돌지_않고_멈춘다(ws):
    backend = CounterApp()
    run_id = prepare(ws, backend, make_loop(times=5))
    request_stop(ws, run_id, "after")  # '시작하는 중'인 실행에도 요청할 수 있다
    state = execute_run(ws, run_id, backend, runner_options=FAST)
    assert state["status"] == "stopped"
    assert state["iteration"] == 0
    assert backend.taps() == []


def test_회차_사이에_쉬는_중에_after_중단이_오면_다_쉬지_않고_멈춘다(ws):
    backend = CounterApp(goal=999)

    def on_event(event, run_id):
        if event["kind"] == "pause":
            request_stop(ws, run_id, "after")

    started = time.monotonic()
    state, _, _ = run(ws, backend, make_loop(times=10, pause=30), on_event=on_event)
    assert time.monotonic() - started < 2
    assert state["status"] == "stopped"
    assert (state["iteration"], state["ok"]) == (1, 1)


# ── 실행 당시 스냅샷 ─────────────────────────────────────────────────────────


def test_create_run_뒤에_플로우와_루프를_고쳐도_그_실행은_예전_정의로_돈다(ws):
    backend = CounterApp(goal=999)
    ws.save_flow(make_flow({"tap": "더하기"}))
    loop = make_loop("아침", times=2)
    ws.save_loop(loop)
    run_id = prepare(ws, backend, ws.get_loop("아침"), ws.load_flow("counter"))

    # 실행을 만든 뒤에 플로우 파일과 loops.yaml을 고친다
    ws.save_flow(make_flow({"tap": "더하기"}, {"tap": "더하기"}, {"tap": "더하기"}, {"tap": "초기화"}))
    ws.save_loop(make_loop("아침", times=7, on_fail="continue"))

    state = execute_run(ws, run_id, backend, runner_options=FAST)
    assert state["status"] == "done"
    assert (state["iteration"], state["times"]) == (2, 2)  # 예전 루프: 2회
    assert backend.count == 2  # 예전 플로우: 회차마다 더하기 1번
    assert len(backend.taps()) == 2
    assert state["rule"] == "2회 · 실패하면 멈춤"

    assert ws.get_loop("아침").times == 7  # 등록부에는 새 정의가 그대로 있다
    assert len(ws.load_flow("counter").steps) == 4


def test_create_run_뒤에_플로우와_루프를_지워도_그_실행은_돈다(ws):
    backend = CounterApp(goal=999)
    ws.save_flow(make_flow())
    run_id = prepare(ws, backend, make_loop("바로", times=2), ws.load_flow("counter"))
    (ws.flows_dir / "counter.yaml").unlink()
    state = execute_run(ws, run_id, backend, runner_options=FAST)
    assert state["status"] == "done"
    assert backend.count == 2


def test_create_run은_실행_폴더에_당시의_루프와_플로우를_남긴다(ws):
    backend = CounterApp()
    flow = make_flow("launch", {"tap": {"id": "add-button"}}, app="dev.simap.demo", timeout=3)
    loop = make_loop("아침", times=4, until=GOAL, pause=1)
    run_id = prepare(ws, backend, loop, flow)
    d = ws.run_dir(run_id)

    snapshot = json.loads((d / "snapshot.json").read_text(encoding="utf-8"))
    assert snapshot["loop"] == loop.to_doc() | {"name": "아침"}
    assert snapshot["flow"] == {"name": "counter", "app": "dev.simap.demo", "timeout": 3, "steps": flow.steps}
    assert snapshot["device"]["udid"] == UDID
    assert yaml.safe_load((d / "flow.yaml").read_text(encoding="utf-8")) == yaml.safe_load(flow.to_yaml())

    state = ws.read_run(run_id)
    assert state["status"] == "starting"
    assert state["status_text"] == "시작하는 중"
    assert (state["iteration"], state["ok"], state["failed"], state["times"]) == (0, 0, 0, 4)
    assert state["step_total"] == 2
    assert state["rule"] == loop.rule_text()
    assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", run_id)


# ── 이벤트와 상태 기록 ───────────────────────────────────────────────────────


def test_events_jsonl에_run_start부터_run_end까지_순서대로_남는다(ws):
    backend = CounterApp(goal=999)
    loop = make_loop("아침", times=2)
    state, events, run_id = run(ws, backend, loop)

    lines = (ws.run_dir(run_id) / "events.jsonl").read_text(encoding="utf-8").splitlines()
    on_disk = [json.loads(line) for line in lines]
    assert on_disk == events == ws.events(run_id)
    assert kinds(on_disk) == [
        "run_start",
        "iter_start", "step_start", "step_ok", "iter_ok",
        "iter_start", "step_start", "step_ok", "iter_ok",
        "run_end",
    ]
    assert [e["t"] for e in on_disk] == sorted(e["t"] for e in on_disk)

    def body(event):
        return {k: v for k, v in event.items() if k not in ("t", "seconds")}

    assert body(on_disk[0]) == {"kind": "run_start", "loop": "아침", "flow": "counter", "rule": loop.rule_text()}
    assert body(on_disk[1]) == {"kind": "iter_start", "iteration": 1, "times": 2}
    assert body(on_disk[2]) == {"kind": "step_start", "index": 0, "total": 1, "label": "누르기 “더하기”"}
    assert body(on_disk[4]) == {"kind": "iter_ok", "iteration": 1}
    assert body(on_disk[5]) == {"kind": "iter_start", "iteration": 2, "times": 2}
    assert body(on_disk[-1]) == {
        "kind": "run_end", "status": "done", "message": "2회를 모두 돌았습니다",
        "iteration": 2, "ok": 2, "failed": 0,
    }
    assert ws.events(run_id, after=8) == on_disk[8:]


def test_state_json의_iteration_ok_failed가_실행_결과와_맞다(ws):
    backend = CounterApp(goal=999)
    backend.break_after = 3
    returned, _, run_id = run(ws, backend, make_loop(times=5, on_fail="continue"))
    state = state_of(ws, run_id)
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (5, 3, 2)
    assert state["times"] == 5
    assert state["run_id"] == run_id
    assert state["pid"] == os.getpid()
    assert state["started"] <= state["ended"]
    assert state["step_index"] is None and state["step_label"] is None
    assert len(state["failures"]) == 2
    assert {k: returned[k] for k in state} == state


def test_실행_도중의_state_json은_진행_상황을_보여_준다(ws):
    backend = CounterApp(goal=999)
    seen = []

    def on_event(event, run_id):
        if event["kind"] == "step_start":
            s = state_of(ws, run_id)
            seen.append((s["status"], s["iteration"], s["ok"], s["step_index"], s["step_label"]))

    run(ws, backend, make_loop(times=2), make_flow({"tap": "더하기"}, {"tap": "초기화"}), on_event)
    assert seen == [
        ("running", 1, 0, 0, "누르기 “더하기”"),
        ("running", 1, 0, 1, "누르기 “초기화”"),
        ("running", 2, 1, 0, "누르기 “더하기”"),
        ("running", 2, 1, 1, "누르기 “초기화”"),
    ]


def test_screenshot_스텝의_파일은_회차_번호를_달고_실행_폴더에_남는다(ws):
    backend = CounterApp(goal=999)
    flow = make_flow({"tap": "더하기"}, {"screenshot": "결과"})
    _, _, run_id = run(ws, backend, make_loop(times=2), flow)
    assert sorted(p.name for p in ws.run_dir(run_id).glob("shot-*")) == ["shot-0001-결과.png", "shot-0002-결과.png"]


# ── 기기 잠금 ────────────────────────────────────────────────────────────────


def test_같은_기기에서_실행이_도는_동안_두_번째_start는_거부된다(ws):
    backend = CounterApp(goal=999)
    second = {}

    def on_event(event, run_id):
        if event["kind"] == "iter_start" and event["iteration"] == 1:
            second["lock_exists"] = lock_path().exists()
            try:
                start(ws, backend, make_loop("둘째 루프", times=1), flow=make_flow())
            except SimapError as e:
                second["error"] = str(e)

    state, _, first_id = run(ws, backend, make_loop("첫째 루프", times=2), on_event=on_event)
    assert second["lock_exists"] is True
    assert "error" in second, "두 번째 start가 거부되지 않았다"
    assert "첫째 루프" in second["error"]  # 먼저 도는 루프 이름
    assert "이미" in second["error"] and "실행 중" in second["error"]
    assert "Fake Phone" in second["error"]
    assert [r["run_id"] for r in ws.runs()] == [first_id]  # 거부된 실행은 기록도 만들지 않는다

    assert state["status"] == "done"  # 먼저 돌던 실행은 방해받지 않는다
    assert backend.count == 2


def test_다른_기기의_실행은_잠금에_걸리지_않는다(ws):
    backend = CounterApp(goal=999)
    result = {}

    def on_event(event, run_id):
        if event["kind"] == "iter_start":
            other = make_loop("둘째 루프", times=1, device="Fake Phone 2")
            result["state"] = start(ws, backend, other, flow=make_flow({"wait_visible": "더하기"}))

    state, _, _ = run(ws, backend, make_loop("첫째 루프", times=1), on_event=on_event)
    assert result["state"]["status"] == "done"
    assert state["status"] == "done"


@pytest.mark.parametrize(
    "content",
    [None, "깨진 내용", "{}"],
    ids=["죽은_PID", "깨진_파일", "PID_없음"],
)
def test_죽은_프로세스가_남긴_잠금_파일은_무시하고_시작한다(ws, content):
    if content is None:
        content = json.dumps({"pid": dead_pid(), "owner": "죽은 루프"}, ensure_ascii=False)
    loopmod.LOCKS_DIR.mkdir(parents=True)
    lock_path().write_text(content, encoding="utf-8")

    backend = CounterApp()
    state = start(ws, backend, make_loop(times=2), flow=make_flow({"wait_visible": "더하기"}))
    assert state["status"] == "done"
    assert state["iteration"] == 2
    assert not lock_path().exists()


def test_살아_있는_프로세스의_잠금_파일이_있으면_start가_거부된다(ws):
    loopmod.LOCKS_DIR.mkdir(parents=True)
    lock_path().write_text(json.dumps({"pid": os.getppid(), "owner": "남의 루프"}, ensure_ascii=False), encoding="utf-8")
    backend = CounterApp()
    with pytest.raises(SimapError, match="'남의 루프'"):
        start(ws, backend, make_loop(times=1), flow=make_flow())
    assert backend.calls == []
    assert ws.runs() == []
    assert lock_path().exists()  # 남의 잠금은 건드리지 않는다


def test_start의_확인을_지나친_실행도_잠금을_못_얻으면_failed로_끝나고_남의_잠금을_풀지_않는다(ws):
    backend = CounterApp()
    run_id = prepare(ws, backend, make_loop("늦은 루프", times=3))
    loopmod.LOCKS_DIR.mkdir(parents=True)
    lock_path().write_text(json.dumps({"pid": os.getppid(), "owner": "남의 루프"}, ensure_ascii=False), encoding="utf-8")

    state = execute_run(ws, run_id, backend, runner_options=FAST)
    assert state["status"] == "failed"
    assert "남의 루프" in state["message"]
    assert state["iteration"] == 0
    assert backend.taps() == []
    assert json.loads(lock_path().read_text(encoding="utf-8"))["owner"] == "남의 루프"


def outcome_done(ws, backend):
    return run(ws, backend, make_loop(times=2))


def outcome_exhausted(ws, backend):
    return run(ws, backend, make_loop(times=1, until=GOAL))


def outcome_failed(ws, backend):
    backend.break_after = 1
    return run(ws, backend, make_loop(times=2))


def outcome_stopped_after(ws, backend):
    return run(ws, backend, make_loop(times=5),
               on_event=lambda e, rid: e["kind"] == "iter_start" and request_stop(ws, rid, "after"))


def outcome_stopped_now(ws, backend):
    return run(ws, backend, make_loop(times=5),
               on_event=lambda e, rid: e["kind"] == "step_start" and request_stop(ws, rid, "now"))


@pytest.mark.parametrize(
    "outcome,status",
    [
        (outcome_done, "done"),
        (outcome_exhausted, "exhausted"),
        (outcome_failed, "failed"),
        (outcome_stopped_after, "stopped"),
        (outcome_stopped_now, "stopped"),
    ],
    ids=["성공", "조건_미충족", "실패", "중단_after", "중단_now"],
)
def test_실행이_끝나면_어떻게_끝났든_잠금이_풀린다(ws, outcome, status):
    backend = CounterApp(goal=999)
    held = []

    state, _, _ = outcome(ws, backend)
    assert state["status"] == status
    assert not lock_path().exists()

    # 같은 기기에서 바로 다음 실행을 시작할 수 있다
    backend.break_after = None
    again = start(
        ws, backend, make_loop("다음", times=1), flow=make_flow({"wait_visible": {"id": "count-label"}}),
        on_event=lambda e: held.append(lock_path().exists()),
    )
    assert again["status"] == "done"
    assert held[0] is True  # 도는 동안에는 잠겨 있고
    assert not lock_path().exists()  # 끝나면 풀린다


def test_실행_중에는_잠금_파일에_이_프로세스의_PID와_루프_이름이_적힌다(ws):
    seen = {}

    def on_event(event, run_id):
        if event["kind"] == "iter_start":
            seen.update(json.loads(lock_path().read_text(encoding="utf-8")))

    run(ws, CounterApp(), make_loop("아침", times=1), on_event=on_event)
    assert seen == {"pid": os.getpid(), "owner": "아침"}


# ── read_run, request_stop ───────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["starting", "running", "stopping"])
def test_read_run은_실행_중인데_PID가_죽어_있으면_crashed로_보여_준다(ws, status):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    set_state(ws, run_id, status=status, pid=dead_pid())
    state = ws.read_run(run_id)
    assert state["status"] == "crashed"
    assert state["status_text"] == "비정상 종료"
    assert "예기치 않게" in state["message"]
    assert state_of(ws, run_id)["status"] == status  # 파일은 고치지 않고 보여 주기만 한다


@pytest.mark.parametrize(
    "status,text", [("starting", "시작하는 중"), ("running", "실행 중"), ("stopping", "멈추는 중")]
)
def test_read_run은_PID가_살아_있으면_상태를_그대로_보여_준다(ws, status, text):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    set_state(ws, run_id, status=status, pid=os.getpid())
    state = ws.read_run(run_id)
    assert (state["status"], state["status_text"]) == (status, text)


@pytest.mark.parametrize("status", ["done", "failed", "stopped", "exhausted"])
def test_read_run은_끝난_실행을_PID가_죽어_있어도_crashed로_바꾸지_않는다(ws, status):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    set_state(ws, run_id, status=status, pid=dead_pid())
    assert ws.read_run(run_id)["status"] == status


def test_read_run은_시작하는_중이면_pid_파일의_프로세스가_살아_있는지_본다(ws):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    pid_file = ws.run_dir(run_id) / "pid"

    pid_file.write_text(str(dead_pid()), encoding="utf-8")  # 띄운 자식이 죽었다
    assert ws.read_run(run_id)["status"] == "crashed"

    set_state(ws, run_id, pid=dead_pid())  # 띄운 쪽은 끝났지만 자식은 살아 있다
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    assert ws.read_run(run_id)["status"] == "starting"


def test_crashed가_된_루프는_삭제할_수_있다(ws):
    ws.save_flow(make_flow())
    loop = make_loop("아침", times=5)
    ws.save_loop(loop)
    run_id = prepare(ws, CounterApp(), loop)
    set_state(ws, run_id, status="running", pid=dead_pid())
    ws.delete_loop("아침")
    assert ws.loops() == {}


@pytest.mark.parametrize("mode", ["after", "now"])
def test_request_stop은_끝난_실행에는_거부한다(ws, mode):
    state, _, run_id = run(ws, CounterApp(), make_loop(times=1))
    assert state["status"] == "done"
    with pytest.raises(SimapError) as exc:
        request_stop(ws, run_id, mode)
    assert "이미 끝난 실행" in str(exc.value) and "완료" in str(exc.value)
    assert not (ws.run_dir(run_id) / "stop").exists()


def test_request_stop은_crashed인_실행에는_거부한다(ws):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    set_state(ws, run_id, status="running", pid=dead_pid())
    with pytest.raises(SimapError, match="비정상 종료"):
        request_stop(ws, run_id)
    assert not (ws.run_dir(run_id) / "stop").exists()


@pytest.mark.parametrize("mode", ["", "later", "NOW", "stop", None])
def test_request_stop은_잘못된_mode를_거부한다(ws, mode):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    with pytest.raises(SimapError, match="after나 now"):
        request_stop(ws, run_id, mode)
    assert not (ws.run_dir(run_id) / "stop").exists()


def test_request_stop은_없는_실행에는_거부한다(ws):
    with pytest.raises(SimapError, match="실행 기록이 없습니다"):
        request_stop(ws, "20260101-000000-ffff")


def test_request_stop의_기본_mode는_after다(ws):
    run_id = prepare(ws, CounterApp(), make_loop(times=5))
    request_stop(ws, run_id)
    assert (ws.run_dir(run_id) / "stop").read_text(encoding="utf-8") == "after"


def test_Workspace는_SIMAP_DIR_환경변수의_폴더를_쓴다(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMAP_DIR", str(tmp_path / "env"))
    assert Workspace().root == (tmp_path / "env").resolve()
    assert Workspace(tmp_path / "arg").root == (tmp_path / "arg").resolve()


def test_여러_대가_켜져_있으면_SIMAP_DEVICE가_기본_기기다(monkeypatch):
    from simap.loops import resolve_device

    class Two:
        def devices(self):
            return [{"udid": "A", "name": "폰", "os": "iOS 1", "booted": True},
                    {"udid": "web:desktop", "name": "웹", "os": "Chrome", "booted": True}]

    monkeypatch.delenv("SIMAP_DEVICE", raising=False)
    with pytest.raises(SimapError, match="SIMAP_DEVICE"):
        resolve_device(Two(), None)
    monkeypatch.setenv("SIMAP_DEVICE", "web:desktop")
    assert resolve_device(Two(), None)["udid"] == "web:desktop"
    assert resolve_device(Two(), "A")["udid"] == "A"  # 직접 적은 것이 먼저
