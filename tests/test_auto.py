"""좌표 자동화의 단계들: 좌표 찾기(locate), 코드 적기(pygen, scriptgen), 실행기(simrun), `simap auto` 명령."""

from __future__ import annotations

import ast
import json
import re
import sys
import time
from pathlib import Path

import pytest

from simap.errors import SimapError

from simap import auto_cli

from fakes import UDID
from simap import explore, flow as flowmod
from simap.auto import locate, pygen, scriptgen, simrun
from test_cli import backend, cli  # noqa: F401  (픽스처)
from test_cli_agent import out_json
from test_explore import FakeApp, el, explorer, page

AUTO = Path(locate.__file__).parent


def shop_app():
    """탭 없는 작은 앱: 홈 → 목록 → 상세, 위험 버튼, 같은 이름 둘, 번호만 다른 줄."""
    screens = {
        "home": page("홈", el("목록 보기", id="go-list"), el("전체 삭제", id="wipe"), el("적용"), el("적용"),
                     el("+", id="plus"), el("알림 받기", type="CheckBox")),
        "list": page("목록", el("Back", id="BackButton"), el("항목 1", id="row-1"), el("항목 2", id="row-2"),
                     el("항목 3", id="row-3")),
        "detail": page("상세", el("Back", id="BackButton"), el("담기", id="add")),
    }
    moves = {("home", "go-list"): "list", ("list", "BackButton"): "home", ("list", "row-1"): "detail",
             ("detail", "BackButton"): "list"}
    return FakeApp(screens, moves)


@pytest.fixture
def coords(tmp_path):
    return locate.build(explorer(shop_app(), tmp_path).run())


def screen_of(doc, title):
    return next(s for s in doc["screens"] if s["title"] == title)


def point(doc, title, name):
    return next(p for p in screen_of(doc, title)["points"] if p["name"] == name)


# 2단계가 남기는 것 ------------------------------------------------------------

def test_지도에_화면_크기가_들어간다(tmp_path):
    assert explorer(shop_app(), tmp_path).run()["size"] == [400, 800]


def test_같은_이름의_버튼도_자리마다_하나씩_지도에_남는다(tmp_path):
    home = next(s for s in explorer(shop_app(), tmp_path).run()["screens"] if s["title"] == "홈")
    same = [a for a in home["actions"] if a["label"] == "적용"]
    assert len(same) == 2 and same[0]["frame"] != same[1]["frame"]
    assert all(a["result"] == "skipped" for a in same), "하나로 가리킬 수 없어 누르지는 않는다"


def test_번호만_다른_줄은_누르지_않아도_자리를_적어_둔다(tmp_path):
    rows = next(s for s in explorer(shop_app(), tmp_path).run()["screens"] if s["title"] == "목록")
    assert [a["label"] for a in rows["actions"] if a["label"].startswith("항목")] == ["항목 1"]
    assert [(a["label"], a["like"]) for a in rows["alike"]] == [("항목 2", "항목 1"), ("항목 3", "항목 1")]
    assert all(a["selector"] and a["frame"] for a in rows["alike"])


def test_탭_막대_단추는_id가_뒤늦게_붙어도_같은_화면으로_본다():
    tab = lambda id: [el("홈", type="Heading"), el("설정", type="RadioButton", id=id, y=760)]
    from simap.selectors import Screen

    fp = lambda id: explore.fingerprint(Screen(w=400, h=800, elements=tuple(tab(id))))[0]
    assert fp(None) == fp("gearshape")


# 3단계 locate ----------------------------------------------------------------

def test_좌표는_요소의_가운데이고_화면_단위는_pt다(coords):
    p = point(coords, "홈", "목록_보기")
    assert (p["x"], p["y"]) == (150.0, 70.0) and p["frame"] == [0.0, 50.0, 300.0, 40.0]
    assert coords["size"] == [400.0, 800.0] and coords["app"] == "dev.fake.app"


def test_버튼마다_무엇인지와_어디로_가는지가_붙는다(coords):
    go = point(coords, "홈", "목록_보기")
    assert go["kind"] == "go" and go["to"] == screen_of(coords, "목록")["id"] and go["selector"] == {"id": "go-list"}
    danger = point(coords, "홈", "전체_삭제")
    assert danger["kind"] == "skip" and danger["danger"] is True
    assert point(coords, "목록", "항목_2")["kind"] == "alike"


def test_이름은_한글_그대로이고_겹치면_번호가_붙는다(coords):
    names = [p["name"] for p in screen_of(coords, "홈")["points"]]
    assert {"적용", "적용_2", "더하기", "알림_받기"} <= set(names), names
    assert len(names) == len(set(names)) and all(n.isidentifier() for n in names)


def test_ident는_쓸_수_없는_글자를_이름으로_바꾼다():
    assert locate.ident("맨 아래 버튼") == "맨_아래_버튼"
    assert locate.ident("7") == "_7" and locate.ident("class") == "class_" and locate.ident("tap") == "tap_"
    assert locate.ident("÷", "op-div") == "나누기" and locate.ident("⚙︎", "icon-settings") == "icon_settings"
    assert locate.ident("⚙︎") == ""


def test_옛_지도는_다시_만들라고_알린다(tmp_path):
    doc = explorer(shop_app(), tmp_path).run()
    doc.pop("size")
    with pytest.raises(locate.LocateError, match="다시 만드세요"):
        locate.build(doc)


def test_통계가_종류별_개수를_센다(coords):
    st = coords["stats"]
    assert st["screens"] == 3 and st["danger"] == 1 and st["alike"] == 2
    assert st["points"] == sum(len(s["points"]) for s in coords["screens"])


# 4·5단계 pygen ---------------------------------------------------------------

def test_coords_py는_값만_있는_모듈이다(coords):
    code = pygen.coords_py(coords)
    assert not [n for n in ast.walk(ast.parse(code)) if isinstance(n, (ast.Import, ast.ImportFrom))]
    ns: dict = {}
    exec(code, ns)
    assert ns["홈"].목록_보기 == (150, 70) and ns["APP"] == "dev.fake.app" and ns["SIZE"] == (400, 800)
    assert ns["PAGES"]["S1"] is ns["홈"]
    assert "위험할 수 있는 이름" in code and "‘항목 1’과(와) 비슷한 것" in code


@pytest.fixture
def pages(coords, tmp_path, monkeypatch):
    """coords.py, pages.py, simrun.py를 폴더에 적고 불러온다."""
    (tmp_path / "gen").mkdir()
    (tmp_path / "gen" / "coords.py").write_text(pygen.coords_py(coords), encoding="utf-8")
    (tmp_path / "gen" / "pages.py").write_text(pygen.pages_py(coords), encoding="utf-8")
    (tmp_path / "gen" / "simrun.py").write_text((AUTO / "simrun.py").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "gen"))
    for name in ("coords", "pages", "simrun"):
        sys.modules.pop(name, None)
    import pages as mod

    yield mod
    for name in ("coords", "pages", "simrun"):
        sys.modules.pop(name, None)


def test_pages_py는_화면마다_클래스와_버튼을_만든다(pages):
    assert pages.홈.start is True and pages.홈.anchor and pages.목록.title == "목록"
    b = pages.홈.목록_보기
    assert b.point == (150, 70) and b.to == "목록" and b.sel == {"id": "go-list"} and repr(b) == "홈.목록_보기"
    assert pages.홈.전체_삭제.danger is True
    assert pages.홈.적용_2.sel == {"label": "적용", "type": "Button"}, "하나로 가리킬 수 없어도 그 자리에 있는지는 본다"
    assert pages.홈.전체_삭제.sel, "탐색이 누르지 않은 위험 버튼도 누르기 전에 확인할 조건을 가진다"
    assert pages.PAGES["S1"] is pages.홈


def test_pages_py는_다른_지도에서_만든_coords_py와_섞이면_불러와지지_않는다(coords, tmp_path, monkeypatch):
    (tmp_path / "mix").mkdir()
    (tmp_path / "mix" / "coords.py").write_text(pygen.coords_py(coords | {"stamp": "aaaaaaaaaaaa"}), encoding="utf-8")
    (tmp_path / "mix" / "pages.py").write_text(pygen.pages_py(coords), encoding="utf-8")
    (tmp_path / "mix" / "simrun.py").write_text((AUTO / "simrun.py").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "mix"))
    for name in ("coords", "pages", "simrun"):
        sys.modules.pop(name, None)
    with pytest.raises(ImportError, match="서로 다른 지도"):
        __import__("pages")
    for name in ("coords", "pages", "simrun"):
        sys.modules.pop(name, None)


class FakeSim:
    """simrun이 부르는 axe와 simctl을 흉내 낸다. FakeApp 하나를 화면으로 쓴다."""

    def __init__(self, app, sim):
        self.app, self.sim, self.sent = app, sim, []
        self.fail: str | None = None

    def __call__(self, cmd, *, timeout=60, stdin=None):
        if cmd[0] == "xcrun":
            if "launch" in cmd:
                self.app.launch(UDID, cmd[-1])
            return ""
        tool = cmd[1]
        self.sent.append(tool)
        if self.fail == tool:
            self.fail = None
            raise self.sim.SimError("시뮬레이터가 조작을 끝까지 받지 못했습니다")
        if tool == "describe-ui":
            kids = [{"type": e.type, "AXUniqueId": e.id, "AXLabel": e.label, "AXValue": e.value, "enabled": e.enabled,
                     "frame": {"x": e.x, "y": e.y, "width": e.w, "height": e.h}} for e in self.app.elements]
            return json.dumps([{"type": "Application", "frame": {"width": 400, "height": 800}, "children": kids}])
        if tool == "tap":
            x, y = float(cmd[cmd.index("-x") + 1]), float(cmd[cmd.index("-y") + 1])
            self.app.tap(UDID, x, y)
        return ""


@pytest.fixture
def sim(pages, monkeypatch):
    """가짜 화면에 붙인 실행기. (pages 모듈, 가짜 앱, 가짜 도구)"""
    run = pages.use.__globals__  # pages가 불러온 simrun 모듈의 전역
    import simrun as mod

    app = shop_app()
    fake = FakeSim(app, mod)
    monkeypatch.setattr(mod, "_run", fake)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    mod._cfg.update(platform="ios", udid=UDID, axe="axe", timeout=0.05, quiet=True)
    assert run["_cfg"] is mod._cfg
    return pages, app, fake


def test_tap은_그_자리에_그_요소가_있을_때_누른다(sim):
    pages, app, fake = sim
    assert pages.tap(150, 70, id="go-list") == (150, 70)
    assert app.at == "list"


def test_tap은_화면이_다르면_누르지_않고_실패한다(sim):
    pages, app, fake = sim
    with pytest.raises(pages.SimError, match="자리에 id='add' 요소가 없습니다"):
        pages.tap(150, 120, id="add")
    assert "tap" not in fake.sent and app.pressed == []


def test_tap은_자리가_바뀐_요소를_따라가고_strict면_실패한다(sim):
    pages, app, fake = sim
    assert pages.tap(350, 700, id="go-list") == (150.0, 70.0), "요소가 다른 자리에 있으면 그 자리를 누른다"
    assert app.at == "list"
    app.launch(UDID, "x")
    with pytest.raises(pages.SimError, match="바뀌었습니다"):
        pages.tap(350, 700, id="go-list", follow=False)


def test_조건_없는_tap은_좌표만_누른다(sim):
    pages, app, fake = sim
    pages.tap(150, 70)
    assert fake.sent == ["describe-ui", "describe-ui", "tap"] and app.at == "list", "화면 크기, 그리고 위험한 버튼의 자리인지"
    pages.tap(10, 700)
    assert fake.sent == ["describe-ui", "describe-ui", "tap", "describe-ui", "tap"], "누를 때마다 위험한 버튼의 자리인지 본다"


def test_press는_도착을_확인하고_지금_화면을_기억한다(sim):
    pages, app, fake = sim
    pages.launch()
    assert pages.press(pages.홈.목록_보기) is pages.목록 and pages.current() is pages.목록


def test_press는_위험한_버튼을_force_없이는_누르지_않는다(sim):
    pages, app, fake = sim
    pages.launch()
    with pytest.raises(pages.SimError, match="위험할 수 있는 버튼"):
        pages.press(pages.홈.전체_삭제)
    assert app.pressed == []
    pages.press(pages.홈.전체_삭제, force=True)
    assert app.pressed == ["wipe"]


def test_goto는_길을_찾아_가고_길이_없으면_앱을_다시_켠다(sim):
    pages, app, fake = sim
    pages.goto(pages.상세)
    assert app.at == "detail" and app.pressed == ["go-list", "row-1"]
    assert not any(c[0] == "launch" for c in app.calls), "앱이 이미 처음 화면에 있으면 다시 켜지 않고 거기서 간다"
    pages.goto(pages.홈)  # 뒤로 버튼으로 돌아가는 길이 지도에 있다
    assert app.at == "home" and app.pressed[2:] == ["BackButton", "BackButton"]


def test_goto는_지금_화면을_알아볼_수_없으면_앱을_다시_켠다(sim):
    pages, app, fake = sim
    app.elements = [el("모르는 화면", type="Heading")]
    assert pages.whereami() is None
    pages.goto(pages.목록)
    assert app.at == "list" and ("launch", UDID, "dev.fake.app") in app.calls
    with pytest.raises(pages.SimError, match="relaunch=False를 빼면"):
        app.elements = [el("모르는 화면", type="Heading")]
        pages.goto(pages.홈, relaunch=False)


def test_확인_없는_tap도_위험한_버튼의_자리는_누르지_않는다(sim):
    pages, app, fake = sim
    x, y = pages.홈.전체_삭제.point
    with pytest.raises(pages.SimError, match="force=True"):
        pages.tap(x, y)
    assert "tap" not in fake.sent and "wipe" not in app.pressed
    pages.tap(x, y, force=True)
    assert app.pressed == ["wipe"]


def test_같은_이름의_버튼은_좌표로_골라_누른다(sim):
    pages, app, fake = sim
    pages.launch()
    pages.press(pages.홈.적용_2)
    x, y = app.taps()[-1][2:4]
    assert (x, y) == pages.홈.적용_2.point and y != pages.홈.적용.point[1]


def test_press는_누르다_끊기면_다시_찾아_누르지_않는다(sim):
    pages, app, fake = sim
    pages.launch()
    deep = pages.Button((150, 70), swipes=1, id="go-list")  # 내려야 보이는 버튼: 못 찾으면 찾아 누르는 길이 있다
    sys.modules["simrun"]._state["scrolled"] = 1
    fake.fail = "tap"
    with pytest.raises(pages.SimError, match="끝까지 받지 못했습니다"):
        pages.press(deep)
    assert fake.sent.count("tap") == 1, "보낸 누르기가 실패하면 한 번 더 보내지 않는다"


def test_화면_밖에_있는_요소는_따라가_누르지_않는다(sim):
    pages, app, fake = sim
    app.elements = [el("목록 보기", id="go-list", y=-60), *app.elements[:1]]
    with pytest.raises(pages.NotThere):
        pages.tap(150, 400, id="go-list")
    assert "tap" not in fake.sent


def test_같은_요소가_다른_자리에_여럿이면_따라가지_않는다(sim):
    pages, app, fake = sim
    with pytest.raises(pages.NotThere, match="어느 것인지 알 수 없습니다"):
        pages.tap(350, 700, label="적용")
    assert "tap" not in fake.sent


def test_press는_기억과_달리_다른_화면에_있으면_누르지_않는다(sim):
    pages, app, fake = sim
    pages.launch()
    pages.at(pages.홈)
    pages.tap(150, 70)  # 기억은 홈인데 좌표만 눌러 목록으로 가 버렸다
    assert app.at == "list"
    with pytest.raises(pages.NotThere, match="‘홈’ 화면이 아닙니다"):
        pages.press(pages.홈.적용_2)
    assert app.pressed == ["go-list"]


def test_goto는_기억하는_화면에_정말_있는지_보고_아니면_처음부터_간다(sim):
    pages, app, fake = sim
    pages.goto(pages.목록)
    app.launch(UDID, "x")  # 사람이 앱을 처음으로 돌려놓았다
    app.calls.clear()
    pages.goto(pages.목록)
    assert app.at == "list" and ("launch", UDID, "dev.fake.app") in app.calls


def test_goto는_미루어_적은_길을_기본으로는_쓰지_않는다(sim):
    pages, app, fake = sim
    pages.홈.목록_보기.assumed = True
    try:
        with pytest.raises(pages.SimError, match="assumed=True"):
            pages.goto(pages.목록)
        assert app.pressed == []
        pages.goto(pages.목록, assumed=True)
        assert app.at == "list"
    finally:
        pages.홈.목록_보기.assumed = False


def test_text_is는_label과_value를_다_본다(sim):
    pages, app, fake = sim
    from simap.selectors import Element

    app.elements = [Element(type="StaticText", id="qty", label="수량", value="5", x=0, y=100, w=100, h=40, enabled=True)]
    assert pages.text_is(equals="5", id="qty") and pages.text_is(contains="수", id="qty")
    assert not pages.text_is(equals="6", id="qty")


def test_loop는_조건이_참이_되면_완료로_끝난다(sim):
    pages, app, fake = sim
    n = []
    assert pages.loop(lambda: n.append(1), until=lambda: len(n) >= 3, times=10) == 0
    assert len(n) == 3


def test_loop는_횟수를_다_돌고도_조건이_안_되면_3을_돌려준다(sim):
    pages, app, fake = sim
    assert pages.loop(lambda: None, until=lambda: False, times=2) == 3
    assert pages.loop(lambda: None, times=2) == 0, "조건 없이 횟수만 있으면 다 돌면 완료"


def test_loop는_실패하면_멈추고_keep_going이면_이어_간다(sim):
    pages, app, fake = sim
    seen = []

    def once(n):
        seen.append(n)
        if n == 2:
            raise pages.SimError("없음")

    assert pages.loop(once, times=4) == 1 and seen == [1, 2]
    seen.clear()
    assert pages.loop(once, times=4, keep_going=True) == 1 and seen == [1, 2, 3, 4]


def test_loop는_조건이_처음부터_참이면_한_번도_돌지_않는다(sim):
    pages, n = sim[0], []
    assert pages.loop(lambda: n.append(1), until=lambda: True, times=5) == 0 and n == []


def test_loop는_시간_한도만_있으면_한도까지_돈_것이_완료다(sim, monkeypatch):
    pages = sim[0]
    import simrun as mod

    clock = iter(range(0, 10000, 20))
    monkeypatch.setattr(mod.time, "monotonic", lambda: next(clock))
    assert pages.loop(lambda: None, minutes=1) == 0
    assert pages.loop(lambda: None, minutes=1, until=lambda: False) == 3


def test_loop는_끝내기가_목표인데_한_번도_못_끝내면_3을_돌려준다(sim):
    pages = sim[0]
    assert pages.loop(lambda: None, times=2, goal=True) == 3


def test_loop는_partial과_메서드도_받는다(sim):
    import functools

    pages, seen = sim[0], []

    class Job:
        def run(self):
            seen.append("m")

    assert pages.loop(functools.partial(seen.append, "p"), times=1) == 0
    assert pages.loop(Job().run, times=1) == 0 and seen == ["p", "m"]


def test_모르는_조건은_아무거나_맞는_대신_오류다(sim):
    pages, app, fake = sim
    with pytest.raises(pages.SimError, match="모르는 조건: lable"):
        pages.tap(150, 70, lable="목록 보기")
    with pytest.raises(pages.SimError, match="모르는 조건"):
        pages.visible(text="x")
    assert "tap" not in fake.sent


def layered(sim_mod, under, over, box):
    """밑의 화면(under) 위에 시트(over)가 box 자리에 떠 있는 접근성 트리."""
    def node(e):
        return {"type": e.type, "AXUniqueId": e.id, "AXLabel": e.label, "AXValue": e.value, "enabled": e.enabled,
                "frame": {"x": e.x, "y": e.y, "width": e.w, "height": e.h}}

    def group(frame, kids):
        return {"type": "Group", "frame": dict(zip(("x", "y", "width", "height"), frame)), "children": kids}

    root = group((0, 0, 400, 800), [group((0, 0, 400, 800), []), group((0, 0, 400, 800), [node(e) for e in under]),
                                    group(box, [node(e) for e in over])])
    return json.dumps([{"type": "Application", "frame": root["frame"], "children": [root]}])


def test_시트가_덮은_자리는_빈_곳이어도_밑의_요소를_누르지_않는다(sim, monkeypatch):
    pages, app, fake = sim
    import simrun as mod

    pages.launch()
    tree = layered(mod, app.elements, [el("닫기", id="close", y=700)], (0, 60, 400, 740))
    monkeypatch.setattr(mod, "_run", lambda cmd, **kw: tree if cmd[1] == "describe-ui" else fake(cmd, **kw))
    with pytest.raises(pages.NotThere, match="덮여 있습니다"):
        pages.tap(150, 120, id="wipe")  # 시트의 빈 자리 밑에 있는 버튼
    with pytest.raises(pages.NotThere, match="시트나 알림창이 떠 있음"):
        pages.press(pages.홈.목록_보기)
    assert "tap" not in fake.sent and "swipe" not in fake.sent, "덮여 있을 때는 찾으려고 화면을 밀지도 않는다"
    assert pages.tap(150, 720, id="close") == (150, 720), "시트 안의 것은 누른다"


def test_다른_버튼과_겹친_자리로는_따라가_누르지_않는다(sim):
    pages, app, fake = sim
    # 내려서 제목 막대 밑으로 들어간 줄: 막대의 버튼(내보내기)이 목록의 앞쪽에 있어도 그 자리를 가린다
    app.elements = [el("내보내기", id="export", x=150, y=70, w=100, h=34), el("줄 20 더하기", id="row-20", y=60, w=380, h=52)]
    with pytest.raises(pages.NotThere):
        pages.tap(300, 600, id="row-20")
    assert "tap" not in fake.sent


def test_scroll_to는_지나쳐_내려와_있으면_위로도_찾는다(sim, monkeypatch):
    pages, app, fake = sim
    import simrun as mod

    pos = {"y": 3}  # 화면 위로 세 번만큼 지나가 있다
    monkeypatch.setattr(mod, "elements", lambda: [
        {"type": "Button", "id": "row", "label": "줄", "value": None, "x": 0, "y": 300 - 400 * pos["y"], "w": 300, "h": 40,
         "enabled": True, "layer": None},
        {"type": "StaticText", "id": "end", "label": f"자리 {pos['y']}", "value": None, "x": 0, "y": 500, "w": 10, "h": 10,
         "enabled": True, "layer": None}])
    monkeypatch.setattr(mod, "scroll_down", lambda n=1: pos.update(y=min(4, pos["y"] + 1)))
    monkeypatch.setattr(mod, "scroll_up", lambda n=1: pos.update(y=max(0, pos["y"] - 1)))
    mod._cfg["screen"] = (400, 800)
    assert pages.scroll_to(id="row")["y"] == 300


def test_시트에_덮인_요소는_그_자리에_있어도_누르지_않는다(sim):
    pages, app, fake = sim
    pages.launch()
    cover = el("정말 삭제", id="confirm-delete", y=40)  # 목록 보기(y 40~100) 위에 뜬 시트의 버튼
    app.elements = [*app.elements, cover]
    with pytest.raises(pages.NotThere, match="덮여 있습니다"):
        pages.tap(150, 70, id="go-list")
    assert "tap" not in fake.sent
    with pytest.raises(pages.NotThere):
        pages.tap_on(id="go-list")
    assert pages.tap(150, 70, id="confirm-delete") == (150, 70), "위에 있는 것은 누른다"


def test_알림창이_떠_있으면_밑의_화면에_있는_것으로_치지_않는다(sim):
    pages, app, fake = sim
    pages.launch()
    pages.at(pages.홈)
    from simap.selectors import Element

    app.elements = [*app.elements, Element(type="Sheet", id=None, label="알림", value=None, x=50, y=300, w=300, h=200, enabled=True)]
    with pytest.raises(pages.NotThere, match="알림창이 떠 있음"):
        pages.press(pages.홈.목록_보기)
    assert "tap" not in fake.sent


def test_화면_밖으로_밀려난_요소는_보이는_것으로_치지_않는다(sim):
    pages, app, fake = sim
    app.elements = [el("목표", id="goal", y=2000)]
    assert pages.visible(id="goal") is False
    with pytest.raises(pages.NotThere):
        pages.wait_visible(id="goal")


def test_화면_크기가_좌표를_잰_때와_다르면_멈춘다(sim):
    pages, app, fake = sim
    import simrun as mod

    mod._cfg["size"] = (320, 568)
    try:
        with pytest.raises(pages.SimError, match="화면 크기가 좌표를 잰 때와 다릅니다"):
            pages.tap(150, 70)
        assert "tap" not in fake.sent
    finally:
        mod._cfg["size"] = (400, 800)


def test_loop는_끝나는_조건이_없으면_시작하지_않는다(sim):
    with pytest.raises(sim[0].SimError, match="끝나는 조건"):
        sim[0].loop(lambda: None)


def test_Finished를_던지면_그_자리에서_완료로_끝난다(sim):
    pages = sim[0]

    def once():
        raise pages.Finished("목표")

    assert pages.loop(once, times=9) == 0


def test_끊긴_누르기는_다시_보내지_않는다(sim):
    pages, app, fake = sim
    fake.fail = "tap"
    with pytest.raises(pages.SimError, match="끝까지 받지 못했습니다"):
        pages.tap(150, 70, id="go-list")
    assert fake.sent.count("tap") == 1


def test_expect_text와_read는_화면의_글자를_본다(sim):
    pages = sim[0]
    assert pages.read(id="go-list") == "목록 보기"
    assert pages.expect_text(contains="목록", id="go-list") == "목록 보기"
    with pytest.raises(pages.SimError, match="화면의 글자는 “목록 보기”"):
        pages.expect_text(equals="없음", id="go-list")


# 7단계 scriptgen -------------------------------------------------------------

TRACE = {
    "version": 1, "app": "dev.fake.app", "name": "담기", "size": [400, 800],
    "steps": [
        {"do": "launch", "label": "앱 실행"},
        {"do": "tap", "target": {"id": "go-list"}, "point": [150, 70], "label": "누르기 #go-list"},
        {"do": "scroll_to", "target": {"label": "항목 9"}, "max": 10, "label": "스크롤"},
        {"do": "tap", "target": {"point": [0.5, 0.5]}, "label": "누르기 (0.5, 0.5)"},
        {"do": "type", "text": "홍길동"},
        {"do": "swipe", "direction": "up", "seconds": 0.3, "swipe": [200, 560, 200, 240], "label": "위로"},
        {"do": "expect_text", "target": {"id": "count"}, "equals": "1", "timeout": 3},
        {"do": "tap", "target": {"label": "확인, 계속"}, "optional": True, "label": "닫기\n둘째 줄"},
        {"do": "tap", "target": {"id": "skip"}, "point": [10, 20], "optional": True, "label": "건너뛰기"},
        {"do": "wait_visible", "target": {"label": "완료"}, "optional": True, "on_success": "done", "label": "완료"},
        {"do": "screenshot", "name": "끝"},
    ],
    "loop": {"times": 20, "minutes": 5, "pause": 1.5, "keep_going": True,
             "until": {"do": "wait_visible", "target": {"id": "goal"}}},
}


def test_script_py는_좌표와_되풀이_조건을_적는다():
    code = scriptgen.script_py(TRACE)
    compile(code, "s.py", "exec")
    for line in ("    launch()", "    tap(150, 70, id='go-list')", "    scroll_to(max=10, label='항목 9')",
                 "    tap(200, 400)", "    type_text('홍길동')", "    swipe(200, 560, 200, 240, 0.3)",
                 "    expect_text(equals='1', timeout=3, id='count')", "    shot('끝')",
                 "    return visible(id='goal')", "default=20, help='횟수 한도 (기본 %(default)s)'", "default=5, help='시간 한도(분) (기본 %(default)s)'",
                 "default=1.5,", "default=True, help='실패해도"):
        assert line in code, line
    assert "        tap_on(timeout=2, label='확인, 계속')" in code, "좌표를 못 잰 선택 스텝은 요소를 찾아 누른다"
    assert "        tap(10, 20, timeout=2, id='skip')" in code, "쉼표가 든 라벨이 있어도 인자가 섞이지 않는다"
    assert "        raise Finished('완료', done=True)" in code
    assert "    except NotThere:" in code and "except SimError" not in code, "누르다 난 오류는 건너뛰지 않는다"


def test_끝나는_조건이_없는_스크립트는_만들지_않는다():
    with pytest.raises(scriptgen.ScriptError, match="끝나는 조건"):
        scriptgen.script_py(TRACE | {"loop": {}})


def test_좌표를_못_잰_누르기는_스크립트로_옮기지_않는다():
    bad = TRACE | {"steps": [{"do": "tap", "target": {"id": "x"}, "label": "누르기 #x"}]}
    with pytest.raises(scriptgen.ScriptError, match="좌표를 재지 못했습니다"):
        scriptgen.script_py(bad)


@pytest.mark.parametrize("cond, text", [
    ({"do": "wait_gone", "target": {"label": "로딩"}}, "return not visible(label='로딩')"),
    ({"do": "expect_text", "target": {"id": "n"}, "equals": "5"}, "return text_is(equals='5', id='n')"),
    ({"do": "expect_text", "target": {"id": "n"}, "contains": "완료"}, "return text_is(contains='완료', id='n')"),
])
def test_끝나는_조건의_종류(cond, text):
    assert text in scriptgen.script_py(TRACE | {"loop": {"until": cond}})


def test_버전을_모르는_문서는_읽지_않는다(coords):
    with pytest.raises(scriptgen.ScriptError, match="버전"):
        scriptgen.script_py(TRACE | {"version": 9})
    with pytest.raises(pygen.GenError, match="버전"):
        pygen.coords_py(coords | {"version": 9})


def test_줄바꿈이_든_제목과_라벨이_코드를_깨지_않는다(coords):
    doc = json.loads(json.dumps(coords))
    doc["screens"][0]["title"] = "홈\n둘째 줄"
    doc["screens"][0]["points"][0]["label"] = "목록\n보기"
    compile(pygen.coords_py(doc), "coords.py", "exec")
    compile(pygen.pages_py(doc), "pages.py", "exec")


def test_만든_이름은_실행기의_이름과_겹치지_않는다():
    import ast

    tree = ast.parse((AUTO / "simrun.py").read_text(encoding="utf-8"))
    exported = next(ast.literal_eval(n.value) for n in tree.body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__all__")
    assert set(exported) <= locate.RESERVED
    for name in ("STAMP", "XY", "NotThere", "tap_on"):
        assert locate.ident(name) == name + "_"
    assert locate.ident("ｉｆ") == "if_" and locate.ident("ｆｏｏ") == "foo", "전각 글자는 파이썬이 같은 이름으로 본다"


STAGE_DOCS = ("launch", "capture", "locate", "coords", "pages", "automate", "script", "loop")
SKILLS = AUTO.parents[2] / "skills"
AGENTS = AUTO.parents[2] / "agents"


def stage_text(name):
    return (SKILLS / f"simap-{name}" / "SKILL.md").read_text(encoding="utf-8") + (AGENTS / f"simap-{name}.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", STAGE_DOCS)
def test_단계_문서는_다른_단계와_순서를_말하지_않는다(name):
    text = stage_text(name)
    assert not re.search(r"\d\s*단계|다음 단계|앞 단계|단계별|여덟", text), "몇 번째인지, 앞뒤에 무엇이 있는지 적지 않는다"
    for other in STAGE_DOCS:
        if other != name:
            assert f"simap-{other}" not in text and f"auto {other}" not in text, f"{other}의 일을 알지 못해야 한다"
    assert not re.search(r"simap-auto(?!mate)", text), "순서를 적은 문서를 가리키지 않는다"


@pytest.mark.parametrize("name", STAGE_DOCS[:5])
def test_사전_작업_문서는_나중에_무엇에_쓰이는지_말하지_않는다(name):
    text = stage_text(name)
    for word in ("자동화", "스크립트", "되풀이", "루프", "플로우", "loop(", "회차"):
        assert word not in text, f"‘{word}’: 켜기부터 화면별 코드까지는 쓰임새를 몰라야 한다"


def test_단계_명령은_다음에_돌릴_명령을_알려_주지_않는다(auto):
    auto("auto", "all", "--app", "dev.fake.app", "--yes")
    for action in ("launch", "locate", "coords", "pages"):
        r = auto("auto", action, "--app", "dev.fake.app")
        assert r.code == 0 and "다음:" not in r.out and "simap auto" not in r.out, action
    assert "next" in out_json(auto("--json", "auto", "status")), "순서는 status만 안다"


# 단계 사이의 의존 -------------------------------------------------------------

@pytest.mark.parametrize("name", ["locate", "pygen", "scriptgen", "simrun"])
def test_단계_모듈은_표준_라이브러리만_쓴다(name):
    tree = ast.parse((AUTO / f"{name}.py").read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{name}.py가 simap의 다른 모듈을 불러온다"
            mods.add(node.module.split(".")[0])
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)


# simap auto 명령 --------------------------------------------------------------

@pytest.fixture
def auto(cli, monkeypatch):
    """가짜 앱을 붙인 명령줄."""
    app = shop_app()
    monkeypatch.setattr("simap.cli.MultiBackend", lambda: app)
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    monkeypatch.setattr("simap.auto_cli.time.sleep", lambda s: None)
    cli.app = app
    return cli


def test_auto_launch는_앱을_켜고_화면_크기를_적는다(auto):
    doc = out_json(auto("--json", "auto", "launch", "--app", "dev.fake.app"))
    assert doc["size"] == [400, 800] and doc["elements"] > 0
    assert json.loads(Path(doc["path"]).read_text())["app"] == "dev.fake.app"


def test_auto_launch는_없는_앱이면_알린다(auto):
    doc = out_json(auto("--json", "auto", "launch", "--app", "dev.nope"))
    assert doc["ok"] is False and "simap apps" in doc["error"]


def test_auto_all은_지도부터_화면별_코드까지_만든다(auto):
    doc = out_json(auto("--json", "auto", "all", "--app", "dev.fake.app", "--yes"))
    assert doc["ok"] is True and doc["stats"]["screens"] == 3
    out = Path(doc["dir"])
    assert {p.name for p in out.iterdir()} >= {"launch.json", "coords.json", "coords.py", "pages.py", "simrun.py"}
    compile((out / "pages.py").read_text(encoding="utf-8"), "pages.py", "exec")
    assert auto.app.pressed.count("wipe") == 0, "위험한 버튼은 누르지 않는다"


def test_단계는_앞_단계의_파일이_없으면_무엇을_먼저_할지_알린다(auto):
    doc = out_json(auto("--json", "auto", "coords", "--app", "dev.fake.app"))
    assert doc["ok"] is False and "simap auto locate" in doc["error"]
    doc = out_json(auto("--json", "auto", "locate", "--app", "dev.fake.app"))
    assert doc["ok"] is False and "지도" in doc["error"]


def test_auto_status는_어디까지_했는지와_다음_할_일을_알린다(auto):
    auto("auto", "all", "--app", "dev.fake.app", "--yes")
    doc = out_json(auto("--json", "auto", "status"))
    done = {s["stage"]: s["done"] for s in doc["stages"]}
    assert done == {"launch": True, "capture": True, "locate": True, "coords": True, "pages": True,
                    "automate": False, "script": False, "run": False}
    assert "simap ui" in doc["next"]


def save_flow(auto, name="담기", extra=()):
    steps = [{"do": "launch"}, {"do": "tap", "target": {"id": "go-list"}}, {"do": "tap", "target": {"id": "row-1"}},
             {"do": "wait_visible", "target": {"id": "add"}}, *extra]
    auto.ws.save_flow(flowmod.flow_from_dict(name, {"app": "dev.fake.app", "steps": steps}))


def test_auto_script는_한_번_돌려_잰_좌표로_스크립트를_만든다(auto, monkeypatch):
    monkeypatch.setattr("simap.runner.time.sleep", lambda s: None)
    save_flow(auto)
    doc = out_json(auto("--json", "auto", "script", "담기", "--times", "5", "--until-visible", "id=add"))
    assert doc["ok"] is True and doc["points"] == 2 and doc["loop"]["times"] == 5
    code = Path(doc["script"]).read_text(encoding="utf-8")
    assert "tap(150, 70, id='go-list')" in code and "tap(150, 120, id='row-1')" in code
    assert "return visible(id='add')" in code and (Path(doc["script"]).parent / "simrun.py").exists()
    assert auto.app.at == "detail", "좌표를 재려고 실제로 한 번 돌린다"


def test_auto_script의_reuse는_기기를_건드리지_않고_조건만_바꾼다(auto, monkeypatch):
    monkeypatch.setattr("simap.runner.time.sleep", lambda s: None)
    save_flow(auto)
    assert out_json(auto("--json", "auto", "script", "담기", "--times", "5"))["ok"] is True
    auto.app.pressed.clear()
    doc = out_json(auto("--json", "auto", "script", "담기", "--times", "9", "--reuse"))
    assert doc["ok"] is True and doc["measured"] is False and auto.app.pressed == []
    assert "default=9, help='횟수 한도 (기본 %(default)s)'" in Path(doc["script"]).read_text(encoding="utf-8")
    save_flow(auto, extra=[{"do": "sleep", "seconds": 1}])
    assert "바뀌었습니다" in out_json(auto("--json", "auto", "script", "담기", "--times", "9", "--reuse"))["error"]


def test_auto_pages는_coords_py가_옛것이면_먼저_다시_만들라고_한다(auto):
    auto("auto", "all", "--app", "dev.fake.app", "--yes")
    out = auto.ws.root / "auto" / "dev.fake.app"
    (out / "coords.py").write_text((out / "coords.py").read_text(encoding="utf-8").replace("STAMP = '", "STAMP = 'x"), encoding="utf-8")
    doc = out_json(auto("--json", "auto", "pages"))
    assert doc["ok"] is False and "simap auto coords" in doc["error"]


def test_auto_run은_기기를_직접_정해도_그_기기를_잡는다(auto):
    from simap import loops as loopmod

    out = auto.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "잠금.py").write_text("print('끝')\n", encoding="utf-8")
    lock = loopmod.DeviceLock("OTHER-1", "다른 실행")
    lock.acquire()
    try:
        doc = out_json(auto("--json", "auto", "run", "잠금", "--", "--udid", "OTHER-1"))
        assert doc["ok"] is False and "다른 실행" in doc["error"]
    finally:
        lock.release()


def test_auto_script는_파이썬_모듈을_가리는_이름을_받지_않는다(auto):
    save_flow(auto)
    doc = out_json(auto("--json", "auto", "script", "담기", "--times", "2", "--name", "json"))
    assert doc["ok"] is False and "모듈을 가립니다" in doc["error"] and auto.app.pressed == []


def test_auto_script는_끝나는_조건이_없으면_만들지_않는다(auto):
    save_flow(auto)
    doc = out_json(auto("--json", "auto", "script", "담기"))
    assert doc["ok"] is False and "--times" in doc["error"]
    assert auto.app.pressed == [], "돌려 보기 전에 알린다"


def test_auto_script는_플로우가_실패하면_이유를_알린다(auto, monkeypatch):
    monkeypatch.setattr("simap.runner.time.sleep", lambda s: None)
    save_flow(auto, extra=[{"do": "tap", "target": {"id": "none"}, "timeout": 0.05}])
    doc = out_json(auto("--json", "auto", "script", "담기", "--times", "2"))
    assert doc["ok"] is False and "5번 스텝" in doc["error"]


def test_auto_run은_스크립트의_종료_코드를_상태로_옮긴다(auto):
    out = auto.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "조건.py").write_text("import sys\nprint('1회차 성공')\nprint('끝: 한도')\nsys.exit(3)\n", encoding="utf-8")
    r = auto("--json", "auto", "run", "조건")
    doc = out_json(r)
    assert r.code == 3 and doc["status"] == "exhausted" and doc["last"] == "끝: 한도"
    assert Path(doc["log"]).read_text(encoding="utf-8").startswith("1회차 성공")
    (out / "완료.py").write_text("print('끝')\n", encoding="utf-8")
    assert out_json(auto("--json", "auto", "run", "완료"))["status"] == "done"


def test_auto_run은_없는_스크립트면_있는_것을_알린다(auto):
    out = auto.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "하나.py").write_text("", encoding="utf-8")
    (out / "하나.trace.json").write_text("{}", encoding="utf-8")
    (out / "메모.py").write_text("", encoding="utf-8")
    error = out_json(auto("--json", "auto", "run", "둘"))["error"]
    assert "하나" in error and "메모" not in error, "simap이 만든 스크립트만 알린다"


def test_auto_run은_돈_회차_수를_돌려준다(auto):
    out = auto.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "셋.py").write_text("print('끝: 3회를 마쳤습니다 · 3회 가운데 성공 2, 실패 1 · 4초')\n", encoding="utf-8")
    doc = out_json(auto("--json", "auto", "run", "셋"))
    assert (doc["iterations"], doc["passed"], doc["failed"]) == (3, 2, 1)


def test_auto_stop은_도는_스크립트를_멈추고_끝_줄을_남긴다(auto):
    import threading

    out = auto.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "simrun.py").write_text((AUTO / "simrun.py").read_text(encoding="utf-8"), encoding="utf-8")
    (out / "긴것.py").write_text(
        "import sys, time\nimport simrun\nsimrun._cfg.update(udid='STOP-TEST-1', quiet=False)\n"
        "simrun._device_lock = lambda: None\n"
        "sys.exit(simrun.loop(lambda: time.sleep(0.1), minutes=1))\n", encoding="utf-8")
    got = {}
    t = threading.Thread(target=lambda: got.update(auto_cli.stage_run(auto.ws, out / "긴것.py", [])))
    t.start()
    wait = threading.Event().wait  # 이 픽스처는 time.sleep을 막아 둔다
    for _ in range(100):
        if auto_cli.running(auto.ws):
            break
        wait(0.05)
    wait(1.0)
    assert out_json(auto("--json", "auto", "stop"))["stopped"][0]["name"] == "긴것"
    t.join(10)
    assert got["status"] == "stopped" and "중단했습니다" in got["last"] and got["iterations"] >= 1
    assert auto_cli.running(auto.ws) == []
    assert "돌고 있는 스크립트가 없습니다" in out_json(auto("--json", "auto", "stop"))["error"]


def test_조건_없는_tap은_위험한_버튼의_근처와_지금_보이는_자리도_누르지_않는다(sim, monkeypatch):
    """적어 둔 좌표와 소수점만 달라도, 버튼이 옮겨 가 있어도 위험한 버튼은 force 없이 눌리지 않는다."""
    import simrun
    risky = simrun.Button((201, 793.8), danger=True, id="wipe")
    risky.name = "전체_삭제"
    page = type("P", (), {"title": "설정", "anchor": {}, "start": False, "buttons": classmethod(lambda c: {"전체_삭제": risky})})
    risky.page = page
    monkeypatch.setattr(simrun, "_pages", lambda: {"S": page})
    monkeypatch.setattr(simrun, "_screen_size", lambda: (402, 874))
    sent = []
    monkeypatch.setattr(simrun, "_send_tap", lambda x, y, hold=None, what="": sent.append((x, y)))
    monkeypatch.setattr(simrun, "elements", lambda: [{"type": "Button", "id": "wipe", "label": "전체 삭제", "x": 100, "y": 300, "w": 200, "h": 44,
                                "enabled": True, "value": ""}])
    for x, y in ((201, 794), (201, 793.833), (150, 320)):
        with pytest.raises(simrun.SimError, match="위험할 수 있는"):
            simrun.tap(x, y)
    assert sent == []
    simrun.tap(30, 30)
    simrun.tap(150, 320, force=True)
    assert sent == [(30, 30), (150, 320)]


def test_standalone_platform_parsers_and_inputs(monkeypatch):
    from dataclasses import asdict
    from simap.auto import simrun as r
    from simap.backend_android import parse_android_tree
    from simap.backend_web import parse_web_tree, READ_JS
    xml = '<hierarchy><node bounds="[0,0][400,800]" class="android.widget.Button" resource-id="app:id/go_now" text="Go" enabled="true"/></hierarchy>'
    data = dict(w=400, h=800, elements=[dict(type='Button', id='go_now', label='Go', x=0, y=0, w=400, h=800)])
    assert [asdict(e) for e in r.parse_android_tree(xml).elements] == [asdict(e) for e in parse_android_tree(xml).elements]
    assert [asdict(e) for e in r.parse_web_tree(data).elements] == [asdict(e) for e in parse_web_tree(data).elements]
    assert r.READ_JS == READ_JS
    monkeypatch.setattr(r, '_cfg', dict(r._cfg, platform='android', udid='emulator-5554', size=None, settle=0, quiet=True))
    calls = []
    monkeypatch.setenv('SIMAP_ADB', 'adb')
    monkeypatch.setattr(r, '_run', lambda cmd, **kw: calls.append(cmd) or xml)
    assert r.visible(id='go_now')
    r.press(r.Button((200, 400), id='go_now'))
    assert calls[-1] == ['adb', '-s', 'emulator-5554', 'shell', 'input tap 200 400']
    r.use(platform='web', udid='web:desktop')
    class PageSocket:
        def call(self, method, **params):
            calls.append((method, params))
        def close(self):
            pass
    monkeypatch.setattr(r.WebBackend, '_page', lambda *args: PageSocket())
    calls.clear()
    r._send_tap(20, 30)
    assert [p['type'] for m, p in calls] == ['mouseMoved', 'mousePressed', 'mouseReleased']
    calls.clear()
    r.swipe(20, 300, 20, 100)
    assert calls[0][1]['deltaY'] == 200


def test_platform_codegen_and_names():
    from simap.auto import locate, scriptgen
    assert locate.ident('go_now') == 'go_now'
    assert locate.ident('http://localhost:8799/pad/').isidentifier()
    base = dict(version=1, app='dev.simap.pad', size=[400, 800], steps=[dict(do='launch')], loop=dict(times=1))
    ios = scriptgen.script_py(base)
    assert ios == scriptgen.script_py(dict(base, platform='ios'))
    for platform in ('android', 'web'):
        code = scriptgen.script_py(dict(base, platform=platform))
        assert f'platform={platform!r}' in code
        compile(code, '<generated>', 'exec')


def test_스크립트를_돌릴_기기는_정해_둔_것_켰던_것_같은_종류_순으로_고른다(tmp_path, monkeypatch):
    from simap import auto_cli

    class Three:
        def devices(self):
            return [{"udid": "IOS", "name": "폰", "os": "iOS", "booted": True, "platform": "ios"},
                    {"udid": "emulator-5554", "name": "픽셀", "os": "Android", "booted": True, "platform": "android"},
                    {"udid": "web:desktop", "name": "웹", "os": "Chrome", "booted": True, "platform": "web"}]

    monkeypatch.delenv("SIMAP_DEVICE", raising=False)
    with pytest.raises(SimapError):
        auto_cli._device_for(Three(), tmp_path)  # 아는 것이 없으면 고르라고 한다
    (tmp_path / "coords.json").write_text(json.dumps({"platform": "web"}), encoding="utf-8")
    assert auto_cli._device_for(Three(), tmp_path)["udid"] == "web:desktop"
    (tmp_path / "launch.json").write_text(json.dumps({"device": {"udid": "emulator-5554"}}), encoding="utf-8")
    assert auto_cli._device_for(Three(), tmp_path)["udid"] == "emulator-5554"
    monkeypatch.setenv("SIMAP_DEVICE", "IOS")
    assert auto_cli._device_for(Three(), tmp_path)["udid"] == "IOS"
