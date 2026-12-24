"""루프 예약: 설정 읽기, 때가 됐는지 판단, 놓친 예약, 중복 실행 방지."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fakes import CounterApp

from simap import flow as flowmod, loops as loopmod, schedule
from simap.errors import SimapError
from simap.loops import Loop
from simap.server import App

T0 = datetime(2026, 12, 24, 8, 0, 0)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


@pytest.fixture
def started(ws):
    """루프를 실제로 띄우지 않고 무엇을 시작하려 했는지만 모은다."""
    ws.save_flow(flowmod.flow_from_dict("f", {"steps": [{"tap": {"id": "add-button"}}]}))
    calls = []

    def starter(ws_, backend, loop, **kwargs):
        calls.append((loop.name, kwargs.get("default_device")))
        return {"run_id": f"run-{len(calls)}"}

    return calls, starter


def book(ws, name, spec):
    ws.save_loop(Loop(name=name, flow="f", times=1, schedule=schedule.parse(spec)))


# 설정 ------------------------------------------------------------------

@pytest.mark.parametrize("raw, parsed, text", [
    ({"at": "2026-12-24 09:00"}, {"at": "2026-12-24 09:00"}, "2026-12-24 09:00에 한 번"),
    ({"at": "2026-12-24T09:00:30"}, {"at": "2026-12-24 09:00"}, "2026-12-24 09:00에 한 번"),
    ({"daily": "9:05"}, {"daily": "09:05"}, "매일 09:05"),
    ({"daily": 545}, {"daily": "09:05"}, "매일 09:05"),
    ({"every_minutes": 30}, {"every_minutes": 30}, "30분마다"),
    ({"every_minutes": 1.5}, {"every_minutes": 1.5}, "1.5분마다"),
])
def test_예약_설정을_읽는다(raw, parsed, text):
    assert schedule.parse(raw) == parsed
    assert schedule.text(parsed) == text


@pytest.mark.parametrize("raw", [
    {"at": "내일"}, {"daily": "25:00"}, {"every_minutes": 0}, {"every_minutes": True},
    {"weekly": "mon"}, {"at": "2026-12-24 09:00", "daily": "09:00"}, "09:00",
])
def test_잘못된_예약_설정은_거부한다(raw):
    with pytest.raises(SimapError):
        schedule.parse(raw)


def test_예약은_loops_yaml에_저장되고_다시_읽힌다(ws, started):
    book(ws, "아침", {"daily": "09:00"})
    assert "schedule:" in ws.loops_file.read_text(encoding="utf-8")
    assert ws.get_loop("아침").schedule == {"daily": "09:00"}
    assert schedule.parse(None) is None and Loop(name="x", flow="f", times=1).to_doc().get("schedule") is None


def test_at_인자에_시각만_주면_다음에_오는_그_시각이다():
    assert schedule.at_from_arg("09:00", now=T0) == "2026-12-24 09:00"
    assert schedule.at_from_arg("07:30", now=T0) == "2026-12-25 07:30"
    with pytest.raises(SimapError, match="이미 지났습니다"):
        schedule.at_from_arg("2026-12-24 07:00", now=T0)


# 때가 되면 시작 --------------------------------------------------------

def test_한_번_예약은_그_시각에_한_번만_시작한다(ws, started):
    calls, starter = started
    book(ws, "한번", {"at": "2026-12-24 09:00"})
    assert schedule.tick(ws, None, now=at(0), starter=starter) == []
    assert schedule.tick(ws, None, now=at(59), starter=starter) == []
    done = schedule.tick(ws, None, now=at(60), starter=starter, default_device="DEV")
    assert [d["action"] for d in done] == ["started"] and calls == [("한번", "DEV")]
    assert schedule.tick(ws, None, now=at(61), starter=starter) == []
    assert schedule.tick(ws, None, now=at(60 * 30), starter=starter) == [], "다음 날에도 다시 돌지 않는다"
    info = schedule.info(ws, ws.get_loop("한번"), now=at(61))
    assert info["next_run"] is None and "예약대로 시작했습니다" in info["schedule_note"]


def test_매일_예약은_날마다_한_번_시작한다(ws, started):
    calls, starter = started
    book(ws, "매일", {"daily": "09:00"})
    schedule.tick(ws, None, now=at(0), starter=starter)
    for minutes in (60, 61, 120, 60 * 24 + 59, 60 * 25, 60 * 25 + 1):
        schedule.tick(ws, None, now=at(minutes), starter=starter)
    assert len(calls) == 2
    assert schedule.info(ws, ws.get_loop("매일"), now=at(60 * 25 + 1))["next_run"] == datetime(2026, 12, 26, 9, 0).timestamp()


def test_오늘_시각이_이미_지난_뒤에_건_매일_예약은_내일부터다(ws, started):
    calls, starter = started
    book(ws, "지남", {"daily": "07:00"})
    assert schedule.tick(ws, None, now=at(0), starter=starter) == []
    assert schedule.info(ws, ws.get_loop("지남"), now=at(0))["next_run"] == datetime(2026, 12, 25, 7, 0).timestamp()
    schedule.tick(ws, None, now=datetime(2026, 12, 25, 7, 0, 3), starter=starter)
    assert len(calls) == 1


def test_간격_예약은_처음_본_때부터_간격마다_시작한다(ws, started):
    calls, starter = started
    book(ws, "간격", {"every_minutes": 30})
    for minutes in (0, 10, 29.9, 30, 31, 59, 60.1, 61):
        schedule.tick(ws, None, now=at(minutes), starter=starter)
    assert len(calls) == 2, "0분에 예약을 알았으니 30분, 60분쯤에 한 번씩"


def test_스케줄러가_꺼져_있어_놓친_예약은_나중에_실행하지_않는다(ws, started):
    calls, starter = started
    book(ws, "놓침", {"at": "2026-12-24 09:00"})
    schedule.tick(ws, None, now=at(0), starter=starter)
    done = schedule.tick(ws, None, now=at(60 + 6), starter=starter)  # 6분 늦게 확인
    assert [d["action"] for d in done] == ["missed"] and calls == []
    assert "꺼져 있어 건너뛰었습니다" in schedule.info(ws, ws.get_loop("놓침"), now=at(70))["schedule_note"]
    assert schedule.tick(ws, None, now=at(70), starter=starter) == []


def test_조금_늦게_확인한_예약은_실행한다(ws, started):
    calls, starter = started
    book(ws, "지각", {"at": "2026-12-24 09:00"})
    schedule.tick(ws, None, now=at(0), starter=starter)
    schedule.tick(ws, None, now=at(60 + 4), starter=starter)
    assert len(calls) == 1


def test_시작하지_못한_차례는_이유를_남기고_다음_차례를_기다린다(ws, started):
    calls, _ = started
    book(ws, "바쁨", {"daily": "09:00"})

    def busy(*args, **kwargs):
        raise SimapError("iPhone에는 이미 실행 중인 것이 있습니다")

    schedule.tick(ws, None, now=at(0), starter=busy)
    done = schedule.tick(ws, None, now=at(60), starter=busy)
    assert done[0]["action"] == "skipped" and "이미 실행 중" in done[0]["note"]
    assert schedule.tick(ws, None, now=at(61), starter=busy) == [], "같은 차례를 계속 다시 시도하지 않는다"
    assert schedule.info(ws, ws.get_loop("바쁨"), now=at(61))["next_run"] == datetime(2026, 12, 25, 9, 0).timestamp()


def test_예약을_바꾸면_새_예약으로_다시_시작한다(ws, started):
    calls, starter = started
    book(ws, "변경", {"at": "2026-12-24 09:00"})
    schedule.tick(ws, None, now=at(60), starter=starter)  # 처음 본 순간이 곧 예약 시각
    book(ws, "변경", {"at": "2026-12-24 10:00"})
    schedule.tick(ws, None, now=at(61), starter=starter)
    schedule.tick(ws, None, now=at(120), starter=starter)
    assert [c[0] for c in calls] == ["변경", "변경"]


def test_예약을_없애거나_루프를_지우면_상태도_사라진다(ws, started):
    calls, starter = started
    book(ws, "삭제", {"every_minutes": 5})
    schedule.tick(ws, None, now=at(0), starter=starter)
    assert "삭제" in schedule.load_state(ws)
    ws.delete_loop("삭제")
    schedule.tick(ws, None, now=at(1), starter=starter)
    assert schedule.load_state(ws) == {}


def test_예약_없는_루프는_건드리지_않는다(ws, started):
    calls, starter = started
    ws.save_loop(Loop(name="수동", flow="f", times=1))
    assert schedule.tick(ws, None, now=at(0), starter=starter) == [] and calls == []


# 실제 시작과 API --------------------------------------------------------

def test_때가_되면_루프가_실제로_돈다(ws, monkeypatch):
    backend = CounterApp()
    ws.save_flow(flowmod.flow_from_dict("f", {"steps": [{"tap": {"id": "add-button"}}]}))
    book(ws, "진짜", {"at": "2026-12-24 09:00"})
    from fakes import FAST

    monkeypatch.setattr(loopmod, "spawn_run",
                        lambda ws_, run_id: loopmod.execute_run(ws_, run_id, backend, runner_options=FAST))
    schedule.tick(ws, backend, now=at(0))
    done = schedule.tick(ws, backend, now=at(60))
    assert done[0]["action"] == "started"
    assert backend.count == 1
    assert ws.latest_run("진짜")["status"] == "done"


def test_웹에서_예약을_저장하고_상태에서_다음_실행을_본다(ws):
    ws.save_flow(flowmod.flow_from_dict("f", {"steps": [{"tap": {"id": "add-button"}}]}))
    app = App(ws, CounterApp())
    app.put_loop("아침", {"create": True, "flow": "f", "times": 3, "schedule": {"daily": "09:00"}})
    item = next(l for l in app.state()["loops"] if l["name"] == "아침")
    assert item["schedule"] == {"daily": "09:00"} and item["schedule_text"] == "매일 09:00"
    assert item["next_run"] > 0
    assert app.state()["scheduler"] is False

    app.put_loop("아침", {"flow": "f", "times": 3, "schedule": None})
    assert ws.get_loop("아침").schedule is None, "예약을 비워 보내면 예약이 없어진다"
    with pytest.raises(SimapError, match="매일 실행할 시각"):
        app.put_loop("아침", {"flow": "f", "times": 3, "schedule": {"daily": "아침"}})
