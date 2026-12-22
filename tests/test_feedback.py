"""UX 검토에서 나온 지적을 반영하며 추가한 동작의 테스트."""

from __future__ import annotations

import json
import threading

import pytest
from fakes import FAST, UDID, CounterApp

from simap import flow as flowmod, loops as loopmod
from simap.errors import SimapError
from simap.loops import Loop
from simap.server import App


def save_flow(ws, name="더하기", steps=None):
    flow = flowmod.flow_from_dict(name, {"steps": steps or [{"tap": {"id": "add-button"}}]})
    ws.save_flow(flow)
    return flow


def run_sync(ws, backend, loop, on_event=None):
    flow = ws.load_flow(loop.flow)
    device = loopmod.resolve_device(backend, loop.device)
    run_id = loopmod.create_run(ws, loop, flow, device)
    loopmod.execute_run(ws, run_id, backend, on_event=on_event, runner_options=FAST)
    return run_id


# 기기를 정하지 않은 루프는 화면에서 고른 기기에서 돈다 ------------------

def test_기기를_정하지_않은_루프는_켜진_기기가_여럿이면_기본_기기에서_시작한다(ws, monkeypatch):
    backend = CounterApp()
    backend.device_list[1]["booted"] = True  # 두 대가 켜져 있다
    save_flow(ws)
    loop = Loop(name="둘", flow="더하기", times=1)
    started = {}
    monkeypatch.setattr(loopmod, "spawn_run", lambda ws_, run_id: started.setdefault("id", run_id))

    with pytest.raises(SimapError, match="여러 대"):
        loopmod.start(ws, backend, loop, background=True)

    state = loopmod.start(ws, backend, loop, background=True, default_device="FAKE-0002")
    assert state["device"]["udid"] == "FAKE-0002"


def test_루프에_정한_기기가_기본_기기보다_우선한다(ws, monkeypatch):
    backend = CounterApp()
    backend.device_list[1]["booted"] = True
    save_flow(ws)
    monkeypatch.setattr(loopmod, "spawn_run", lambda ws_, run_id: None)
    loop = Loop(name="고정", flow="더하기", times=1, device=UDID)
    state = loopmod.start(ws, backend, loop, background=True, default_device="FAKE-0002")
    assert state["device"]["udid"] == UDID


# 중단 요청의 종류와 쉬는 중 상태가 보인다 --------------------------------

def test_도는_실행의_상태에_어떤_중단을_요청했는지_나온다(ws):
    backend = CounterApp()
    save_flow(ws)
    seen = {}

    def on_event(e):
        if e["kind"] == "iter_start" and e["iteration"] == 2:
            run_id = sorted(p.name for p in ws.runs_dir.iterdir())[-1]
            seen["before"] = ws.read_run(run_id)["stop_requested"]
            loopmod.request_stop(ws, run_id, "after")
            seen["after"] = ws.read_run(run_id)["stop_requested"]

    run_id = run_sync(ws, backend, Loop(name="멈춤", flow="더하기", times=50), on_event)
    assert seen == {"before": None, "after": "after"}
    done = ws.read_run(run_id)
    assert done["status"] == "stopped" and done["stop_requested"] is None


def test_회차_사이에_쉬는_동안에는_쉬는_중으로_표시된다(ws):
    backend = CounterApp()
    save_flow(ws)
    resting = []

    def on_event(e):
        run_id = sorted(p.name for p in ws.runs_dir.iterdir())[-1]
        if e["kind"] in ("pause", "iter_start"):
            state = json.loads((ws.run_dir(run_id) / "state.json").read_text(encoding="utf-8"))
            resting.append((e["kind"], state["resting"]))

    run_id = run_sync(ws, backend, Loop(name="쉼", flow="더하기", times=2, pause=0.01), on_event)
    assert resting == [("iter_start", False), ("pause", True), ("iter_start", False)]
    assert ws.read_run(run_id)["resting"] is False


def test_실행_상태에_조건_여부와_최대_시간이_들어_있다(ws):
    backend = CounterApp()
    save_flow(ws)
    loop = loopmod.loop_from_doc("조건", {"flow": "더하기", "times": 9, "max_minutes": 3,
                                        "until": {"visible": {"id": "goal-label"}}})
    state = ws.read_run(run_sync(ws, backend, loop))
    assert state["until"] is True and state["max_minutes"] == 3.0 and state["times"] == 9


# 조건으로 쓸 요소를 고를 때 돕는 API ------------------------------------

def test_match는_셀렉터가_지금_화면에서_몇_개와_맞는지_알려_준다(ws):
    app = App(ws, CounterApp())
    assert app.match({"selector": {"id": "add-button"}}) == {"count": 1, "visible": True, "text": "#add-button"}
    assert app.match({"selector": {"label": "확인"}})["count"] == 2
    none = app.match({"selector": {"id": "goal-label"}})
    assert none["count"] == 0 and none["visible"] is False


def test_match는_좌표와_잘못된_셀렉터를_거부한다(ws):
    app = App(ws, CounterApp())
    with pytest.raises(SimapError, match="좌표"):
        app.match({"selector": {"point": [0.5, 0.5]}})
    with pytest.raises(SimapError):
        app.match({"selector": {"color": "red"}})


def test_flow_targets는_저장된_플로우에서_쓴_요소를_겹치지_않게_모은다(ws):
    save_flow(ws, "가", [{"tap": {"id": "add-button"}}, {"wait_visible": {"id": "goal-label"}},
                         {"tap": {"point": [0.5, 0.5]}}, {"swipe": "up"}])
    save_flow(ws, "나", [{"tap": {"id": "add-button"}}, {"tap": "닫기"}])
    targets = App(ws, CounterApp()).flow_targets()
    assert [(t["text"], t["flow"]) for t in targets] == [
        ("#add-button", "가"), ("#goal-label", "가"), ("“닫기”", "나"),
    ]


def test_웹에서_시작한_루프는_화면에서_고른_기기를_쓴다(ws, monkeypatch):
    backend = CounterApp()
    backend.device_list[1]["booted"] = True
    save_flow(ws)
    ws.save_loop(Loop(name="웹", flow="더하기", times=1))
    done = threading.Event()

    def fake_spawn(ws_, run_id):
        loopmod.execute_run(ws_, run_id, backend, runner_options=FAST)
        done.set()

    monkeypatch.setattr(loopmod, "spawn_run", fake_spawn)
    app = App(ws, backend)
    app.select_device({"udid": "FAKE-0002"})
    state = app.start_loop("웹")
    assert done.is_set()
    assert state["device"]["udid"] == "FAKE-0002" and state["status"] == "done"
