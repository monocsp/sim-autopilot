"""스텝의 결과 처리: 안 되면 건너뛰기(optional)와 성공하면 루프 끝내기(on_success)."""

from __future__ import annotations

import pytest
from fakes import FAST, UDID, CounterApp

from simap import flow as flowmod, loops as loopmod
from simap.errors import Finished, SimapError, StepFailed
from simap.loops import Loop
from simap.runner import Runner

ADD = {"tap": {"id": "add-button"}}
GOAL_DONE = {"wait_visible": {"id": "goal-label", "optional": True, "on_success": "done", "timeout": 0.05}}


def make_flow(*steps, name="f"):
    return flowmod.flow_from_dict(name, {"steps": list(steps)})


def run_loop(ws, backend, loop, flow, on_event=None):
    ws.save_flow(flow)
    device = loopmod.resolve_device(backend, None)
    run_id = loopmod.create_run(ws, loop, flow, device)
    return loopmod.execute_run(ws, run_id, backend, on_event=on_event, runner_options=FAST)


# 플로우 파일 -----------------------------------------------------------

def test_결과_처리는_YAML로_적고_다시_읽어도_같다():
    raw = {"tap": {"id": "buy", "optional": True, "on_success": "done", "timeout": 3}}
    step = flowmod.parse_step(raw)
    assert step == {"do": "tap", "target": {"id": "buy"}, "optional": True, "on_success": "done", "timeout": 3.0}
    assert flowmod.parse_step(flowmod.dump_step(step)) == step


def test_기본값은_파일에_남기지_않는다():
    step = flowmod.parse_step({"do": "tap", "target": {"label": "확인"}, "optional": False, "on_success": "next"})
    assert step == {"do": "tap", "target": {"label": "확인"}}
    assert flowmod.dump_step(step) == {"tap": "확인"}


@pytest.mark.parametrize("step, text", [
    ({"tap": {"id": "buy", "optional": True}}, "누르기 #buy (안 되면 건너뜀)"),
    ({"tap": {"id": "buy", "on_success": "done"}}, "누르기 #buy (성공하면 루프 완료)"),
    ({"wait_visible": {"id": "err", "optional": True, "on_success": "stop"}},
     "나타날 때까지 대기 #err (안 되면 건너뜀, 성공하면 루프 중단)"),
])
def test_스텝_문구에_결과_처리가_보인다(step, text):
    assert flowmod.label(flowmod.parse_step(step)) == text


@pytest.mark.parametrize("raw, message", [
    ({"tap": {"id": "a", "optional": "yes"}}, "optional"),
    ({"tap": {"id": "a", "on_success": "finish"}}, "on_success"),
    ({"do": "sleep", "seconds": 1, "optional": True}, "쓸 수 없는 항목"),
    ({"do": "type", "text": "a", "on_success": "done"}, "쓸 수 없는 항목"),
])
def test_잘못_적은_결과_처리는_거부한다(raw, message):
    with pytest.raises(SimapError, match=message):
        flowmod.parse_step(raw)


# 한 번 실행 ------------------------------------------------------------

def test_건너뛸_수_있는_스텝은_요소가_없어도_다음_스텝으로_간다():
    backend, events = CounterApp(), []
    flow = make_flow({"tap": {"id": "no-such", "optional": True, "timeout": 0.05}}, ADD)
    Runner(backend, UDID, on_event=events.append, **FAST).run_flow(flow)
    assert backend.count == 1
    assert [e["kind"] for e in events] == ["step_start", "step_skip", "step_start", "step_ok"]
    assert "화면에 없습니다" in events[1]["reason"]


def test_요소가_여러_개라_못_고르는_스텝은_건너뛰지_않고_실패한다():
    backend = CounterApp()
    flow = make_flow({"tap": {"label": "확인", "optional": True, "timeout": 0.05}}, ADD)
    with pytest.raises(StepFailed, match="2개"):
        Runner(backend, UDID, **FAST).run_flow(flow)
    assert backend.count == 0


def test_건너뛸_수_있는_스텝은_따로_적지_않으면_2초만_기다린다():
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    backend = CounterApp()
    flow = make_flow({"tap": {"id": "no-such", "optional": True}})
    Runner(backend, UDID, clock=lambda: now[0], sleep=sleep, poll=0.1, settle=0, launch_settle=0).run_flow(flow)
    assert 2.0 <= now[0] < 2.5, "플로우의 기본 10초가 아니라 2초"


def test_끝내기_스텝이_성공하면_남은_스텝을_돌지_않는다():
    backend = CounterApp()
    flow = make_flow(ADD, {"tap": {"id": "add-button", "on_success": "done"}}, ADD, ADD)
    with pytest.raises(Finished) as e:
        Runner(backend, UDID, **FAST).run_flow(flow)
    assert backend.count == 2
    assert (e.value.index, e.value.mode) == (1, "done")


# 루프 ------------------------------------------------------------------

def test_끝내기_스텝이_성공한_회차에서_루프가_완료로_끝난다(ws):
    backend = CounterApp(goal=3)
    state = run_loop(ws, backend, Loop(name="될 때까지", flow="f", times=20), make_flow(ADD, GOAL_DONE))
    assert state["status"] == "done"
    assert (state["iteration"], state["ok"], state["failed"]) == (3, 3, 0)
    assert backend.count == 3, "성공한 뒤에는 더 누르지 않는다"
    assert state["finished_by"] == {"step": 2, "label": flowmod.label(flowmod.parse_step(GOAL_DONE)), "mode": "done"}
    assert "2번 스텝" in state["message"] and "완료" in state["message"]


def test_on_success가_stop이면_중단으로_끝난다(ws):
    backend = CounterApp(goal=2)
    watch = {"wait_visible": {"id": "goal-label", "optional": True, "on_success": "stop", "timeout": 0.05}}
    state = run_loop(ws, backend, Loop(name="감시", flow="f", times=20), make_flow(ADD, watch))
    assert state["status"] == "stopped" and state["iteration"] == 2
    assert "중단" in state["message"] and state["finished_by"]["mode"] == "stop"


def test_끝내기_스텝이_끝내_성공하지_못하면_조건_미충족으로_끝난다(ws):
    backend = CounterApp(goal=99)
    state = run_loop(ws, backend, Loop(name="안 됨", flow="f", times=3), make_flow(ADD, GOAL_DONE))
    assert state["status"] == "exhausted"
    assert state["message"] == "3회를 다 돌았지만 끝내기 스텝이 성공하지 못했습니다"
    assert (state["ok"], state["failed"]) == (3, 0), "건너뛴 회차는 실패로 세지 않는다"


def test_중단용_스텝만_있는_플로우는_다_돌면_완료다(ws):
    backend = CounterApp(goal=99)
    watch = {"wait_visible": {"id": "goal-label", "optional": True, "on_success": "stop", "timeout": 0.05}}
    state = run_loop(ws, backend, Loop(name="무사", flow="f", times=2), make_flow(ADD, watch))
    assert state["status"] == "done" and state["message"] == "2회를 모두 돌았습니다"


def test_건너뛴_스텝은_실행_기록에_남는다(ws):
    backend = CounterApp(goal=2)
    state = run_loop(ws, backend, Loop(name="기록", flow="f", times=5), make_flow(ADD, GOAL_DONE))
    kinds = [e["kind"] for e in ws.events(state["run_id"])]
    assert kinds.count("step_skip") == 1 and kinds.count("iter_ok") == 2
