"""화면 탐색: 가짜 앱(화면과 이동 규칙을 표로 적은 것)으로 탐색기의 규칙을 확인한다."""

import json
import re

import pytest

from simap import explore
from simap.errors import SimapError
from simap.loops import Workspace
from simap.selectors import Element

from fakes import UDID, FakeBackend


def el(label=None, *, id=None, type="Button", y=0.0, enabled=True, x=0.0, w=300.0, h=40.0):
    return Element(type=type, id=id, label=label, value=None, x=x, y=y, w=w, h=h, enabled=enabled)


def page(title, *items):
    """제목 하나와 요소들. 요소는 위에서부터 50씩 띄워 놓는다."""
    out = [el(title, type="Heading", y=0)]
    for i, item in enumerate(items, 1):
        out.append(Element(**{**item.__dict__, "y": 50.0 * i}))
    return out


class FakeApp(FakeBackend):
    """screens: 이름 → 요소 목록, moves: (화면, 요소 id나 라벨) → 다음 화면."""

    def __init__(self, screens, moves, start="home"):
        super().__init__(w=400, h=800)
        self.pages, self.moves, self.start = screens, moves, start
        self.at = start
        self.app_name = "Fake"
        self.pressed: list[str] = []
        self.elements = list(screens[start])

    def launch(self, udid, bundle):
        super().launch(udid, bundle)
        self._go(self.start)

    def _go(self, name):
        self.at = name
        self.app_name = "Other" if name == "elsewhere" else "Fake"
        self.elements = list(self.pages[name])

    def on_tap(self, element, x, y):
        if element is None:
            return
        key = element.id or element.label
        self.pressed.append(key)
        dest = self.moves.get((self.at, key))
        if dest:
            self._go(dest)


def explorer(app, tmp_path, **opts):
    return explore.Explorer(app, UDID, "dev.fake.app", tmp_path / "map", options=explore.Options(**opts),
                            sleep=lambda s: None)


def simple_app():
    screens = {
        "home": page("홈", el("프로필", id="go-profile"), el("전체 삭제", id="wipe"), el("알림 받기", type="CheckBox"),
                     el("이름", type="TextField"), el("준비 중", id="soon", enabled=False),
                     el("자세히"), el("자세히")),
        "profile": page("프로필", el("Back", id="BackButton"), el("편집", id="go-edit")),
        "edit": page("편집", el("Back", id="BackButton")),
    }
    moves = {("home", "go-profile"): "profile", ("profile", "BackButton"): "home",
             ("profile", "go-edit"): "edit", ("edit", "BackButton"): "profile"}
    return FakeApp(screens, moves)


def by_title(doc):
    return {s["title"]: s for s in doc["screens"]}


def results(screen):
    return {a["label"]: a["result"] for a in screen["actions"]}


def test_finds_every_screen_and_records_where_each_tap_goes(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    screens = by_title(doc)
    assert set(screens) == {"홈", "프로필", "편집"}
    assert results(screens["홈"])["프로필"] == screens["프로필"]["id"]
    assert results(screens["프로필"])["뒤로"] == screens["홈"]["id"]
    assert [e["label"] for e in screens["편집"]["path"]] == ["프로필", "편집"]
    assert doc["stats"]["pending"] == 0 and doc["partial"] is False


def test_never_presses_dangerous_switch_field_disabled_or_ambiguous(tmp_path):
    app = simple_app()
    doc = explorer(app, tmp_path).run()
    assert not {"wipe", "알림 받기", "이름", "soon", "자세히"} & set(app.pressed)
    reasons = {a["label"]: a.get("reason", "") for a in by_title(doc)["홈"]["actions"]}
    assert "위험" in reasons["전체 삭제"] and "스위치" in reasons["알림 받기"]
    assert "입력칸" in reasons["이름"] and "꺼져" in reasons["준비 중"] and "여럿" in reasons["자세히"]


@pytest.mark.parametrize("label", ["Delete account", "결제하기", "로그아웃", "Sign Out", "메시지 보내기"])
def test_deny_list_matches_inside_labels_in_both_languages(label):
    assert explore.unsafe_reason(el(label), explore.DENY)


def test_deny_list_also_reads_the_identifier():
    assert explore.unsafe_reason(el("확인", id="confirm-delete"), explore.DENY)
    assert explore.unsafe_reason(el("확인", id="confirm"), explore.DENY) is None


def test_rows_that_differ_only_by_number_are_sampled_once(tmp_path):
    rows = [el(f"항목 {n}", id=f"item-{n}") for n in range(1, 9)]
    screens = {"home": page("목록", *rows), "detail": page("상세", el("Back", id="BackButton"))}
    moves = {("home", f"item-{n}"): "detail" for n in range(1, 9)} | {("detail", "BackButton"): "home"}
    app = FakeApp(screens, moves)
    doc = explorer(app, tmp_path).run()
    assert [k for k in app.pressed if k.startswith("item-")] == ["item-1"]
    assert by_title(doc)["목록"]["actions"][0]["omitted"] == 7 and doc["stats"]["omitted"] == 7


def test_screens_that_differ_only_by_number_are_the_same_screen():
    a = FakeBackend(page("항목 1 상세", el("공유", id="share")), w=400, h=800).screen(UDID)
    b = FakeBackend(page("항목 27 상세", el("공유", id="share")), w=400, h=800).screen(UDID)
    c = FakeBackend(page("항목 1 상세", el("공유", id="share"), el("편집", id="edit")), w=400, h=800).screen(UDID)
    assert explore.fingerprint(a)[0] == explore.fingerprint(b)[0] != explore.fingerprint(c)[0]


def test_body_text_changes_do_not_make_a_new_screen():
    a = FakeBackend(page("홈", el("횟수: 1", type="StaticText")), w=400, h=800).screen(UDID)
    b = FakeBackend(page("홈", el("전혀 다른 글", type="StaticText")), w=400, h=800).screen(UDID)
    assert explore.fingerprint(a)[0] == explore.fingerprint(b)[0]


def test_leaving_the_app_is_recorded_and_exploration_continues(tmp_path):
    screens = {"home": page("홈", el("웹사이트", id="site", type="Link"), el("정보", id="go-about")),
               "elsewhere": page("Safari", el("결제", id="pay")),
               "about": page("정보", el("Back", id="BackButton"))}
    moves = {("home", "site"): "elsewhere", ("home", "go-about"): "about", ("about", "BackButton"): "home"}
    app = FakeApp(screens, moves)
    doc = explorer(app, tmp_path).run()
    assert set(by_title(doc)) == {"홈", "정보"}
    link = by_title(doc)["홈"]["actions"][0]
    assert link["result"] == "external" and "Other" in link["reason"]
    assert "pay" not in app.pressed


def test_tap_is_rechecked_right_before_pressing(tmp_path):
    """같은 id의 버튼이 위험한 이름으로 바뀌어 있으면 경로를 다시 밟다가도 누르지 않는다."""
    app = simple_app()
    ex = explorer(app, tmp_path)
    ex._last_screen = app.screen(UDID)
    assert ex._tap({"id": "go-profile"}) is None
    app._go("home")
    app.elements = page("홈", el("계정 삭제", id="go-profile"))
    ex._last_screen = app.screen(UDID)
    before = len(app.taps())
    assert "위험" in ex._tap({"id": "go-profile"})
    assert len(app.taps()) == before


def test_alert_hides_everything_behind_it():
    back = page("홈", el("전체 보기", id="all"))
    sheet = [el("정말요?", type="Sheet", x=50, y=300, w=300, h=200), el("확인", x=60, y=440, w=280, h=40)]
    late = [el("뒤에 있는 버튼", id="behind", x=0, y=700)]
    screen = FakeBackend(back + sheet + late, w=400, h=800).screen(UDID)
    active = explore.active_elements(screen)
    assert [e.label for e in active] == ["정말요?", "확인"]


def test_sheet_without_alert_role_is_found_by_comparing_with_the_screen_before():
    base = FakeBackend(page("홈", *[el(f"버튼{c}", id=c) for c in "abcd"]), w=400, h=800).screen(UDID)
    over = FakeBackend(list(base.elements) + [el("닫기", id="close", y=400)], w=400, h=800).screen(UDID)
    assert [e.id for e in explore.active_elements(over, base)] == ["close"]
    assert len(explore.active_elements(over)) == len(over.elements)


def test_depth_limit_marks_the_rest_as_skipped(tmp_path):
    doc = explorer(simple_app(), tmp_path, max_depth=1).run()
    assert set(by_title(doc)) == {"홈", "프로필"}
    edit = next(a for a in by_title(doc)["프로필"]["actions"] if a["label"] == "편집")
    assert edit["result"] == "skipped" and "깊이" in edit["reason"]


def test_shorter_path_found_later_reopens_a_screen_cut_by_the_depth_limit(tmp_path):
    screens = {"home": page("홈", el("긴 길", id="long"), el("지름길", id="short")),
               "mid": page("중간", el("다음", id="next")),
               "deep": page("깊은 곳", el("더 안쪽", id="inner")),
               "inner": page("안쪽")}
    moves = {("home", "long"): "mid", ("mid", "next"): "deep", ("home", "short"): "deep", ("deep", "inner"): "inner"}
    doc = explorer(FakeApp(screens, moves), tmp_path, max_depth=2).run()
    deep = by_title(doc)["깊은 곳"]
    assert deep["depth"] == 1 and [e["label"] for e in deep["path"]] == ["지름길"]
    assert "안쪽" in by_title(doc)


def test_screen_and_action_limits_stop_with_a_reason(tmp_path):
    doc = explorer(simple_app(), tmp_path, max_screens=2).run()
    assert doc["stats"]["screens"] == 2
    doc = explorer(simple_app(), tmp_path, max_actions=1).run()
    assert doc["stats"]["taps"] + doc["stats"]["scrolls"] == 1
    assert "한도" in doc["stop_reason"] and doc["stats"]["pending"] > 0


def test_time_limit(tmp_path):
    now = [0.0]

    def clock():
        now[0] += 20
        return now[0]

    ex = explore.Explorer(simple_app(), UDID, "dev.fake.app", tmp_path / "map", clock=clock, sleep=lambda s: None,
                          options=explore.Options(max_minutes=1))
    assert "1분 한도" in ex.run()["stop_reason"]


def test_stop_request_keeps_what_was_found(tmp_path):
    app = simple_app()
    doc = explore.Explorer(app, UDID, "dev.fake.app", tmp_path / "map", sleep=lambda s: None,
                           stop=lambda: len(app.pressed) >= 1).run()
    assert "중단" in doc["stop_reason"] and doc["stats"]["screens"] >= 1
    assert json.loads((tmp_path / "map" / "map.json").read_text())["stop_reason"] == doc["stop_reason"]


def permission_prompt():
    return [el("“Fake”이(가) 위치를 사용하도록 허용하겠습니까?", id="kTCCServiceLocation", type="Sheet", y=300, h=200),
            el("허용", y=320), el("허용 안 함", y=380)]


def test_system_permission_prompt_is_denied_and_recorded(tmp_path):
    app = simple_app()
    app.pages["ask"] = app.pages["profile"] + permission_prompt()
    app.moves[("home", "go-profile")] = "ask"
    app.moves[("ask", "허용 안 함")] = "profile"
    doc = explorer(app, tmp_path).run()
    assert "허용" not in app.pressed and "허용 안 함" in app.pressed
    assert doc["permissions"] and "위치" in doc["permissions"][0]
    assert "프로필" in by_title(doc)


def test_permission_prompt_that_keeps_coming_back_stops_the_run(tmp_path):
    app = simple_app()
    app.pages["ask"] = app.pages["profile"] + permission_prompt()
    app.moves[("home", "go-profile")] = "ask"
    doc = explorer(app, tmp_path).run()
    assert "권한" in doc["stop_reason"]
    assert app.pressed.count("허용 안 함") == 3


def test_app_alert_with_dont_allow_label_is_not_treated_as_a_system_prompt():
    mine = [el("계속할까요?", type="Sheet", y=300, h=200), el("허용 안 함", y=380)]
    assert explore.system_prompt(FakeBackend(mine, w=400, h=800).screen(UDID)) is None


def test_path_that_changes_on_replay_is_reported_not_retried_forever(tmp_path):
    """두 번째부터는 다른 화면으로 가는 버튼: 그 뒤 화면의 남은 버튼은 '다시 가지 못함'으로 남긴다."""
    screens = {"home": page("홈", el("열기", id="open")),
               "a": page("가", el("하나", id="one"), el("둘", id="two")),
               "b": page("나"), "one": page("하나 화면"), "two": page("둘 화면")}
    app = FakeApp(screens, {("a", "one"): "one", ("a", "two"): "two"})
    visits = []

    def on_tap(element, x, y):
        if app.at == "home" and element and element.id == "open":
            visits.append(1)
            app._go("a" if len(visits) == 1 else "b")
        else:
            FakeApp.on_tap(app, element, x, y)

    app.on_tap = on_tap
    doc = explorer(app, tmp_path).run()
    assert doc["stats"]["unreachable"] == 1 and doc["stats"]["pending"] == 0
    assert any("달라졌습니다" in n for n in doc["notes"])


def test_failed_launch_keeps_the_previous_map(tmp_path):
    explorer(simple_app(), tmp_path).run()
    before = (tmp_path / "map" / "map.json").read_text()
    app = simple_app()
    app.fail_next["launch"] = "앱이 없습니다"
    with pytest.raises(SimapError):
        explorer(app, tmp_path).run()
    assert (tmp_path / "map" / "map.json").read_text() == before
    assert (tmp_path / "map" / "S1.png").exists()


def test_tabs_are_assumed_after_going_to_the_same_place_twice(tmp_path):
    tabs = [el("홈", id="tab-home", type="RadioButton", y=700), el("설정", id="tab-set", type="RadioButton", y=750)]
    screens = {"home": page("홈", el("가", id="a"), el("나", id="b")) + tabs,
               "a": page("가 화면") + tabs, "b": page("나 화면") + tabs, "set": page("설정") + tabs}
    moves = {("home", "a"): "a", ("home", "b"): "b"}
    for name in screens:
        moves[(name, "tab-home")] = "home"
        moves[(name, "tab-set")] = "set"
    app = FakeApp(screens, moves)
    doc = explorer(app, tmp_path).run()
    assumed = [a for s in doc["screens"] for a in s["actions"] if a.get("assumed")]
    assert assumed and app.pressed.count("tab-set") == 2
    assert all(a["result"] == by_title(doc)["설정"]["id"] for a in assumed if a["label"] == "설정")


# 스크롤 ------------------------------------------------------------------

class TallApp(FakeApp):
    """세로로 긴 화면을 흉내 낸다. 제목·탭·뒤로 버튼은 제자리에 있고 나머지는 밀면 올라간다.

    화면 밖 요소는 목록에서 빠진다(실제 목록도 보이는 행만 만든다). 화면마다 내린 위치를 기억한다.
    """

    def __init__(self, screens, moves, start="home"):
        self.offsets: dict[str, float] = {}
        super().__init__(screens, moves, start)
        self._render()

    @staticmethod
    def fixed(e):
        return e.type in ("Heading", "RadioButton") or e.id == "BackButton"

    def _render(self):
        off = self.offsets.get(self.at, 0.0)
        out = []
        for e in self.pages[self.at]:
            if self.fixed(e):
                out.append(e)
            elif -60 < e.y - off < self.h + 60:
                out.append(Element(**{**e.__dict__, "y": e.y - off}))
        self.elements = out

    def _go(self, name):
        super()._go(name)
        self._render()

    def launch(self, udid, bundle):
        self.offsets = {}
        super().launch(udid, bundle)

    def swipe(self, udid, x1, y1, x2, y2, seconds):
        super().swipe(udid, x1, y1, x2, y2, seconds)
        bottom = max(e.y + e.h for e in self.pages[self.at])
        limit = max(0.0, bottom - self.h)
        self.offsets[self.at] = min(limit, max(0.0, self.offsets.get(self.at, 0.0) + (y1 - y2)))
        self._render()


def tall_app(extra=()):
    rows = [el(f"항목 {n}", id=f"item-{n}", y=50.0 * n) for n in range(1, 31)]
    home = [el("목록", type="Heading"), *rows, el("약관 보기", id="go-terms", y=1600), *extra]
    screens = {"home": home, "detail": page("상세", el("Back", id="BackButton")),
               "terms": page("약관", el("Back", id="BackButton"))}
    moves = {("home", f"item-{n}"): "detail" for n in range(1, 31)}
    moves |= {("home", "go-terms"): "terms", ("detail", "BackButton"): "home", ("terms", "BackButton"): "home"}
    return TallApp(screens, moves)


def test_scrolling_finds_what_is_below_the_first_screen(tmp_path):
    app = tall_app()
    doc = explorer(app, tmp_path).run()
    screens = by_title(doc)
    assert set(screens) == {"목록", "상세", "약관"}  # 내린 목록을 새 화면으로 세지 않는다
    terms = next(a for a in screens["목록"]["actions"] if a["label"] == "약관 보기")
    assert terms["scroll"] is True and terms["result"] == screens["약관"]["id"]
    assert screens["약관"]["path"] == [{"selector": {"id": "go-terms"}, "label": "약관 보기", "scroll": True,
                                       "to": screens["약관"]["id"]}]
    assert [k for k in app.pressed if k.startswith("item-")] == ["item-1"]
    assert screens["목록"]["actions"][0]["omitted"] == 29
    assert doc["stats"]["scrolls"] >= screens["목록"]["swipes"] > 0 and screens["목록"]["shots"]
    assert doc["stats"]["pending"] == 0 and doc["stats"]["unreachable"] == 0


def test_flow_to_a_screen_below_the_fold_scrolls_to_the_button_first(tmp_path):
    from simap.runner import Runner

    app = tall_app()
    doc = explorer(app, tmp_path).run()
    flow = explore.flow_to(doc, by_title(doc)["약관"], "약관까지")
    assert [s["do"] for s in flow.steps] == ["launch", "wait_visible", "scroll_to", "tap", "wait_visible"]
    assert "scroll_to" in flow.to_yaml()
    app.pressed.clear()
    Runner(app, UDID, sleep=lambda s: None, launch_settle=0, settle=0).run_flow(flow)
    assert app.at == "terms" and app.pressed == ["go-terms"]


def test_dangerous_button_below_the_fold_is_listed_but_not_pressed(tmp_path):
    app = tall_app(extra=[el("계정 삭제", id="wipe", y=1700), el("알림", type="Switch", y=1750)])
    doc = explorer(app, tmp_path).run()
    reasons = {a["label"]: a.get("reason", "") for a in by_title(doc)["목록"]["actions"]}
    assert "위험" in reasons["계정 삭제"] and "스위치" in reasons["알림"] and "wipe" not in app.pressed


def test_scrolling_can_be_turned_off_and_is_capped_per_screen(tmp_path):
    doc = explorer(tall_app(), tmp_path, max_scrolls=0).run()
    assert set(by_title(doc)) == {"목록", "상세"} and doc["stats"]["scrolls"] == 0
    doc = explorer(tall_app(), tmp_path, max_scrolls=2).run()
    lst = by_title(doc)["목록"]
    assert lst["swipes"] == 2 and lst["scroll_limit"] is True and "약관" not in by_title(doc)


def test_rows_under_the_tab_bar_wait_until_they_scroll_into_reach(tmp_path):
    tabs = [el("홈", id="tab-home", type="RadioButton", y=720, h=80)]
    home = [el("홈", type="Heading"), el("위", id="a", y=100), el("깔린 버튼", id="b", y=740), *tabs]
    home.append(el("끝", type="StaticText", y=1000))
    app = TallApp({"home": home, "a": page("가 화면", el("Back", id="BackButton")),
                   "b": page("나 화면", el("Back", id="BackButton"))},
                  {("home", "a"): "a", ("home", "b"): "b", ("a", "BackButton"): "home", ("b", "BackButton"): "home"})
    doc = explorer(app, tmp_path).run()
    assert "나 화면" in by_title(doc)
    assert next(a for a in by_title(doc)["홈"]["actions"] if a["label"] == "깔린 버튼")["scroll"] is True


# 지도에서 플로우 만들기 -------------------------------------------------

def test_flow_to_a_screen_taps_the_path_and_waits_for_each_arrival(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    flow = explore.flow_to(doc, by_title(doc)["편집"], "편집까지")
    assert flow.app == "dev.fake.app"
    assert [(s["do"], s.get("target")) for s in flow.steps] == [
        ("launch", None),
        ("wait_visible", {"label": "홈", "type": "Heading"}),
        ("tap", {"id": "go-profile"}),
        ("wait_visible", {"label": "프로필", "type": "Heading"}),
        ("tap", {"id": "go-edit"}),
        ("wait_visible", {"label": "편집", "type": "Heading"}),
    ]
    assert "go-profile" in flow.to_yaml()


def test_find_screen_by_number_or_title(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    assert explore.find_screen(doc, "s2")["title"] == explore.find_screen(doc, "프로필")["title"] == "프로필"
    with pytest.raises(SimapError, match="S1 홈"):
        explore.find_screen(doc, "없는 화면")


def test_maps_are_kept_per_app_and_listed(tmp_path):
    ws = Workspace(tmp_path)
    explore.Explorer(simple_app(), UDID, "dev.fake.app", explore.map_dir(ws, "dev.fake.app"), sleep=lambda s: None).run()
    assert [m["app"] for m in explore.list_maps(ws)] == ["dev.fake.app"]
    assert explore.load_map(ws)["app"] == explore.load_map(ws, "dev.fake.app")["app"]
    with pytest.raises(SimapError, match="simap explore"):
        explore.load_map(ws, "dev.other")
    with pytest.raises(SimapError):
        explore.map_dir(ws, "../밖")


# 지도에서 고른 버튼 순서로 플로우 만들기 ---------------------------------

def index_of(screen, label):
    return next(i for i, a in enumerate(screen["actions"]) if a["label"] == label)


def test_route_taps_the_picked_buttons_in_order_and_waits_for_each_screen(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    s = by_title(doc)
    blocks = [{"screen": s["홈"]["id"], "action": index_of(s["홈"], "프로필")},
              {"step": {"do": "screenshot", "name": "프로필"}},
              {"screen": s["프로필"]["id"], "action": index_of(s["프로필"], "뒤로")},
              {"screen": s["홈"]["id"], "action": index_of(s["홈"], "프로필")}]
    flow, warnings = explore.flow_from_route(doc, blocks, "왕복")
    assert warnings == []
    assert [x["do"] for x in flow.steps] == ["launch", "wait_visible", "tap", "wait_visible", "screenshot",
                                             "tap", "wait_visible", "tap", "wait_visible"]
    assert flow.steps[5]["target"] == {"id": "BackButton"} and flow.steps[2]["note"] == "프로필"
    assert all("frame" in a for a in s["홈"]["actions"]), "스크린샷 위에 그릴 자리를 지도에 남긴다"


def test_route_out_of_order_is_built_but_warned(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    s = by_title(doc)
    flow, warnings = explore.flow_from_route(
        doc, [{"screen": s["프로필"]["id"], "action": index_of(s["프로필"], "편집")}], "끊긴 순서")
    assert len(warnings) == 1 and "프로필 화면의 버튼인데" in warnings[0] and "S1 홈" in warnings[0]
    assert flow.steps[2]["do"] == "tap"


def test_route_refuses_buttons_that_were_never_pressed_and_other_step_kinds(tmp_path):
    doc = explorer(simple_app(), tmp_path).run()
    home = by_title(doc)["홈"]
    with pytest.raises(SimapError, match="위험"):
        explore.flow_from_route(doc, [{"screen": "S1", "action": index_of(home, "전체 삭제")}], "x")
    with pytest.raises(SimapError, match="지도에 없습니다"):
        explore.flow_from_route(doc, [{"screen": "S1", "action": 99}], "x")
    with pytest.raises(SimapError, match="쉬기, 스크린샷, 스와이프만"):
        explore.flow_from_route(doc, [{"step": {"do": "type", "text": "a"}}], "x")
    with pytest.raises(SimapError, match="하나 이상"):
        explore.flow_from_route(doc, [], "x")


def test_route_adds_scroll_to_for_a_button_below_the_fold(tmp_path):
    doc = explorer(tall_app(), tmp_path).run()
    lst = by_title(doc)["목록"]
    flow, _ = explore.flow_from_route(doc, [{"screen": lst["id"], "action": index_of(lst, "약관 보기")}], "약관")
    assert [x["do"] for x in flow.steps] == ["launch", "wait_visible", "scroll_to", "tap", "wait_visible"]


def test_route_refuses_a_button_that_turned_dangerous_right_before_the_tap(tmp_path):
    """후보일 때는 '다음'이었다가 누르기 직전에 '기록 삭제'가 된 버튼: 셀렉터는 지도에 남지만 순서에는 못 넣는다."""
    doc = explorer(simple_app(), tmp_path).run()
    home = by_title(doc)["홈"]
    i = index_of(home, "프로필")
    home["actions"][i].update(result="skipped", reason="누르기 직전에 다시 보니 위험할 수 있는 이름입니다 (‘삭제’)")
    with pytest.raises(SimapError, match="순서에 넣을 수 없습니다.*위험"):
        explore.flow_from_route(doc, [{"screen": home["id"], "action": i}], "x")


def test_a_screen_made_only_of_elements_seen_while_scrolling_is_still_a_new_screen(tmp_path):
    """내려 본 화면의 요소 일부만 가진 다른 화면을 같은 화면으로 합치지 않는다."""
    rows = [el(f"글 {n}", type="StaticText", y=100.0 * n) for n in range(1, 16)]
    home = [el("제목", id="title", type="Heading"), el("닫기", id="close", y=60), el("위", id="top", y=150),
            el("열기", id="open", y=1700), *rows]
    inner = [el("안쪽", id="title", type="Heading"), el("닫기", id="close", y=60)]
    app = TallApp({"home": home, "inner": inner}, {("home", "open"): "inner", ("inner", "close"): "home"})
    doc = explorer(app, tmp_path).run()
    assert len(doc["screens"]) == 2
    opened = next(a for s in doc["screens"] for a in s["actions"] if a["label"] == "열기")
    assert opened["result"] == "S2" and doc["stats"]["unreachable"] == 0


def test_budget_is_checked_before_every_swipe_and_tap(tmp_path):
    for limit in range(1, 12):
        app = tall_app()
        doc = explorer(app, tmp_path, max_actions=limit).run()
        assert len(app.taps()) + len([c for c in app.calls if c[0] == "swipe"]) <= limit
        assert doc["stats"]["taps"] + doc["stats"]["scrolls"] <= limit


def test_an_interrupted_scroll_is_noted_and_exploration_goes_on(tmp_path):
    app = tall_app()
    real, count = app.swipe, []

    def flaky(*args):
        count.append(1)
        if len(count) == 2:
            app.fail_next["swipe"] = "Error: Input stopped."
        real(*args)

    app.swipe = flaky
    doc = explorer(app, tmp_path).run()
    assert "약관" in by_title(doc) and doc["stats"]["pending"] == 0
    assert any("입력이 끊긴" in n for n in doc["notes"]) and "오류" not in doc["stop_reason"]


def test_extra_deny_words_keep_named_buttons_unpressed(tmp_path):
    app = simple_app()
    doc = explorer(app, tmp_path, deny=explore.DENY + ("프로필",)).run()
    assert "go-profile" not in app.pressed
    assert "위험" in {a["label"]: a.get("reason", "") for a in by_title(doc)["홈"]["actions"]}["프로필"]
    assert set(by_title(doc)) == {"홈"}


def test_시트_안에서_넘어간_화면은_밑에_깔린_화면의_버튼을_자기_것으로_적지_않는다(tmp_path):
    home = page("홈", el("공지 열기", id="open-notice"), el("지도", id="go-map"))
    sheet = [el("공지", type="Heading", y=300), el("닫기", id="close", y=350), el("자세히", id="more", y=400)]
    detail = [el("Back", id="BackButton", y=300), el("공지 상세", type="Heading", y=350), el("확인", id="ok", y=400)]
    screens = {"home": home, "sheet": home + sheet, "detail": home + detail, "map": page("지도", el("Back", id="BackButton"))}
    moves = {("home", "open-notice"): "sheet", ("sheet", "close"): "home", ("sheet", "more"): "detail",
             ("detail", "BackButton"): "sheet", ("home", "go-map"): "map", ("map", "BackButton"): "home"}
    doc = explorer(FakeApp(screens, moves), tmp_path).run()
    found = by_title(doc)
    assert "공지 상세" in found, list(found)
    labels = [a["label"] for a in found["공지 상세"]["actions"]]
    assert "확인" in labels and "지도" not in labels and "공지 열기" not in labels
    assert found["공지 상세"]["overlay"] is True


def detail(name):
    return page(name, el("Back", id="BackButton"), el("담기", id="add"), el("찜하기", id="like"), el("후기 보기", id="reviews"),
                el("수량 늘리기", id="qty-plus"), el("수량 줄이기", id="qty-minus"))


def catalog_app():
    """상품 셋의 상세 화면이 제목만 다르고 모양이 같다."""
    screens = {
        "home": page("상점", el("사과"), el("배"), el("감")),
        "사과": detail("사과"), "배": detail("배"), "감": detail("감"),
        "reviews": page("후기", el("Back", id="BackButton"), el("도움돼요", id="helpful")),
    }
    moves = {("home", k): k for k in ("사과", "배", "감")}
    moves |= {(k, "BackButton"): "home" for k in ("사과", "배", "감")}
    moves |= {(k, "reviews"): "reviews" for k in ("사과", "배", "감")}
    moves[("reviews", "BackButton")] = "사과"
    return FakeApp(screens, moves)


def test_제목만_다르고_모양이_같은_화면은_하나만_눌러_본다(tmp_path):
    app = catalog_app()
    doc = explorer(app, tmp_path).run()
    found = by_title(doc)
    assert {"사과", "배", "감", "후기"} <= set(found), "화면 자체는 모두 지도에 있다"
    assert found["배"]["like"] == found["사과"]["id"] and found["감"]["like"] == found["사과"]["id"]
    assert app.pressed.count("add") == 1 and app.pressed.count("like") == 1, "버튼은 처음 본 화면에서만 눌러 본다"
    assert [k for k in app.pressed if k in ("배", "감")] == ["배", "감"], "모양이 같은 화면에는 한 번씩만 들어가 본다"
    assert doc["stats"]["twins"] == 2 and doc["partial"] is False


def test_모양이_같은_화면의_버튼은_처음_본_화면의_결과를_미루어_적는다(tmp_path):
    found = by_title(explorer(catalog_app(), tmp_path).run())
    pear = {a["label"]: a for a in found["배"]["actions"]}
    assert pear["후기 보기"]["result"] == found["후기"]["id"] and pear["후기 보기"]["assumed"] is True
    assert pear["담기"]["result"] == "same" and pear["담기"]["assumed"] is True
    assert pear["뒤로"]["result"] == found["상점"]["id"], "뒤로는 이 화면에 온 곳으로 돌아간다"
    assert all(a["result"] not in ("alike", "pending") for a in found["배"]["actions"])
    assert all(a.get("frame") for a in found["배"]["actions"]), "자리는 이 화면에서 읽은 것이다"


def test_앱을_폴더_이름으로_바꾼다():
    from simap.explore import app_key

    assert app_key("com.example.app") == "com.example.app"  # 번들 ID와 패키지 이름은 그대로
    web = app_key("127.0.0.1:8799/pad/")
    assert re.fullmatch(r"127\.0\.0\.1_8799_pad-[0-9a-f]{8}", web)
    # 프로토콜, 맨 끝의 /, # 뒤는 같은 앱
    assert app_key("http://127.0.0.1:8799/pad") == app_key("https://127.0.0.1:8799/pad/#top") == web
    # 글자를 바꾸면 같아지는 주소, 쿼리만 다른 주소, 길어서 잘리는 주소는 서로 다른 폴더
    assert app_key("example.com/a/b") != app_key("example.com/a_b")
    assert app_key("example.com/a?x=1") != app_key("example.com/a?x=2")
    assert app_key("example.com/" + "a" * 90 + "1") != app_key("example.com/" + "a" * 90 + "2")
    for bad in ("", "..", "../..", "://", "a b"):
        with pytest.raises(SimapError):
            app_key(bad)
    for odd in ("../../etc/passwd", "x/../../y", "a:b/..", "/"):
        try:
            key = app_key(odd)
        except SimapError:
            continue
        assert "/" not in key and key not in (".", "..") and not key.startswith(".")


def test_안드로이드의_권한_창은_패키지와_버튼_id로_알아본다():
    from simap.backend import Element, Screen

    def screen(app, *els):
        return Screen(1080, 2400, tuple(els), app)

    message = Element("StaticText", "permission_message", "Allow 앱 to send you notifications?", None, 0, 0, 10, 10, True)
    allow = Element("Button", "permission_allow_button", "Allow", None, 0, 20, 10, 10, True)
    deny = Element("Button", "permission_deny_button", "Don’t allow", None, 0, 40, 10, 10, True)
    assert explore.system_prompt(screen("com.google.android.permissioncontroller", message, allow, deny)) == deny
    assert explore.system_prompt(screen("com.android.permissioncontroller", allow, deny)) == deny
    # 앱이 같은 id의 버튼을 가졌어도 시스템 창이 아니면 건드리지 않는다
    assert explore.system_prompt(screen("dev.simap.pad", message, allow, deny)) is None
    assert explore.system_prompt(screen("com.google.android.permissioncontroller", allow)) is None
