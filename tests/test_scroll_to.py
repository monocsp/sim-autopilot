"""scroll_to 스텝: 요소가 누를 수 있는 자리에 올 때까지 아래로 내린다."""

import pytest

from simap import flow as flowmod
from simap.errors import SimapError, StepFailed
from simap.runner import Runner

from fakes import UDID
from test_explore import TallApp, el


def app_with(*extra):
    text = [el(f"글 {n}", type="StaticText", y=200.0 + 100 * n) for n in range(13)]  # 빈 구간이 없게 채운다
    home = [el("목록", type="Heading"), el("위", id="top", y=100), *text, el("아래", id="low", y=1500), *extra]
    return TallApp({"home": home}, {})


def run(app, *steps):
    flow = flowmod.flow_from_dict("f", {"steps": list(steps)})
    Runner(app, UDID, sleep=lambda s: None, settle=0).run_flow(flow)


def swipes(app):
    return [c for c in app.calls if c[0] == "swipe"]


def test_short_and_long_forms_round_trip():
    flow = flowmod.flow_from_dict("f", {"steps": [{"scroll_to": "아래"}, {"scroll_to": {"id": "low", "max": 3}}]})
    assert flow.steps[0] == {"do": "scroll_to", "target": {"label": "아래"}, "max": 10}
    assert flow.steps[1]["max"] == 3
    assert flowmod.dump_step(flow.steps[0]) == {"scroll_to": "아래"}
    assert flowmod.dump_step(flow.steps[1]) == {"scroll_to": {"id": "low", "max": 3}}
    assert flowmod.label(flow.steps[0]) == "보일 때까지 아래로 스크롤 “아래”"
    with pytest.raises(SimapError, match="max"):
        flowmod.parse_step({"scroll_to": {"id": "low", "max": 0}})
    with pytest.raises(SimapError, match="좌표"):
        flowmod.parse_step({"scroll_to": {"point": [0.5, 0.5]}})


def test_scrolls_slowly_until_the_element_can_be_tapped_then_the_tap_lands_on_it():
    app = app_with()
    run(app, {"scroll_to": {"id": "low"}}, {"tap": {"id": "low"}})
    assert app.pressed == ["low"]
    assert swipes(app) and all(c[2:] == (200.0, 560.0, 200.0, 320.0, 1.0) for c in swipes(app))


def test_does_not_scroll_when_already_in_reach():
    app = app_with()
    run(app, {"scroll_to": {"id": "top"}})
    assert swipes(app) == []


def test_reaching_the_bottom_without_the_element_fails_with_a_reason():
    with pytest.raises(StepFailed, match="끝까지 내렸지만"):
        run(app_with(), {"scroll_to": {"id": "nowhere"}})


def test_stops_after_max_swipes():
    app = app_with(*[el(f"더 {n}", type="StaticText", y=1600.0 + 100 * n) for n in range(30)])
    with pytest.raises(StepFailed, match="2번 내렸지만"):
        run(app, {"scroll_to": {"id": "nowhere", "max": 2}})
    assert len(swipes(app)) == 2


def test_element_already_scrolled_past_is_an_error_not_an_upward_scroll():
    app = app_with()
    with pytest.raises(StepFailed, match="위로 지나갔습니다"):
        run(app, {"swipe": "up"}, {"scroll_to": "글 1"})


def test_optional_scroll_to_is_skipped_when_the_element_never_shows():
    app = app_with()
    run(app, {"scroll_to": {"id": "nowhere", "optional": True}}, {"scroll_to": {"id": "low"}}, {"tap": {"id": "low"}})
    assert app.pressed == ["low"]


def test_last_row_that_cannot_rise_into_the_middle_is_accepted_at_the_bottom():
    app = app_with(el("맨 끝", id="last", y=1740))
    run(app, {"scroll_to": {"id": "last"}}, {"tap": {"id": "last"}})
    assert app.pressed == ["last"]


def test_button_in_the_title_bar_is_in_reach_without_scrolling():
    app = app_with(el("닫기", id="close", y=40))
    run(app, {"scroll_to": {"id": "close"}}, {"tap": {"id": "close"}})
    assert swipes(app) == [] and app.pressed == ["close"]


def test_an_interrupted_swipe_is_not_repeated_blindly_but_the_screen_is_read_again():
    app = app_with()
    app.fail_next["swipe"] = "Error: Input stopped. Some input may have been sent; it was not repeated."
    run(app, {"scroll_to": {"id": "low"}}, {"tap": {"id": "low"}})
    assert app.pressed == ["low"]


def test_a_second_interrupted_swipe_fails_the_step():
    app = app_with()
    real = app.swipe

    def always_broken(*args):
        app.fail_next["swipe"] = "Error: Input stopped."
        real(*args)

    app.swipe = always_broken
    with pytest.raises(StepFailed, match="Input stopped"):
        run(app, {"scroll_to": {"id": "low"}})
