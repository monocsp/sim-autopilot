"""backend.parse_tree: AXe describe-ui JSON → 평평한 Screen. 실행 파일은 부르지 않는다."""

import pytest

from simap.backend import parse_tree
from simap.selectors import Element, Screen


def node(type_, x=0, y=0, w=10, h=10, children=None, **ax):
    out = {"type": type_, "frame": {"x": x, "y": y, "width": w, "height": h}}
    if children is not None:
        out["children"] = children
    out.update(ax)
    return out


def app(*children, w=390, h=844):
    return node("Application", 0, 0, w, h, children=list(children), AXLabel="데모")


def test_빈_트리는_요소_없는_화면이_된다():
    screen = parse_tree([])
    assert isinstance(screen, Screen)
    assert screen.elements == ()


def test_Application의_frame이_화면_크기가_된다():
    screen = parse_tree([app(w=402, h=874)])
    assert (screen.w, screen.h) == (402.0, 874.0)


def test_Application_자체는_요소_목록에_들어가지_않는다():
    screen = parse_tree([app(node("Button", AXLabel="확인"))])
    assert [e.type for e in screen.elements] == ["Button"]


def test_중첩된_children을_문서_순서대로_평평하게_편다():
    tree = [
        app(
            node(
                "Group",
                AXLabel="바깥",
                children=[
                    node("Button", 0, 0, AXLabel="하나"),
                    node(
                        "Group",
                        children=[
                            node("Button", 0, 20, AXLabel="둘"),
                            node("Other", children=[node("StaticText", 0, 40, AXLabel="셋")]),
                        ],
                    ),
                ],
            ),
            node("Button", 0, 60, AXLabel="넷"),
        )
    ]
    screen = parse_tree(tree)
    assert [e.label for e in screen.elements] == ["바깥", "하나", "둘", "셋", "넷"]


def test_요소의_속성과_좌표를_그대로_옮긴다():
    screen = parse_tree(
        [app(node("Button", 12, 34.5, 100, 44, AXUniqueId="add", AXLabel="더하기", AXValue="켜짐"))]
    )
    assert screen.elements == (
        Element(type="Button", id="add", label="더하기", value="켜짐", x=12.0, y=34.5, w=100.0, h=44.0),
    )
    assert screen.elements[0].enabled is True


def test_enabled_false를_읽는다():
    screen = parse_tree([app(node("Button", AXLabel="보내기", enabled=False))])
    assert screen.elements[0].enabled is False


def test_id_label_value가_모두_없는_Group은_빠지고_자식은_남는다():
    screen = parse_tree([app(node("Group", children=[node("Button", AXLabel="안쪽")]))])
    assert [(e.type, e.label) for e in screen.elements] == [("Button", "안쪽")]


@pytest.mark.parametrize(
    "ax, field, expected",
    [
        ({"AXUniqueId": "box"}, "id", "box"),
        ({"AXLabel": "묶음"}, "label", "묶음"),
        ({"AXValue": "3"}, "value", "3"),
    ],
)
def test_식별_정보가_하나라도_있는_Group은_남는다(ax, field, expected):
    screen = parse_tree([app(node("Group", **ax))])
    assert len(screen.elements) == 1
    assert getattr(screen.elements[0], field) == expected


@pytest.mark.parametrize("ax", [{"AXUniqueId": ""}, {"AXLabel": ""}, {"AXUniqueId": None, "AXLabel": None}])
def test_빈_문자열이나_null_식별_정보는_없는_것으로_본다(ax):
    screen = parse_tree([app(node("Group", **ax), node("Button", AXLabel="x", **{}))])
    assert [e.label for e in screen.elements] == ["x"]


def test_빈_id와_label은_None이_된다():
    screen = parse_tree([app(node("Button", AXUniqueId="", AXLabel="확인"), node("Button", 0, 20, AXUniqueId="ok", AXLabel=""))])
    first, second = screen.elements
    assert (first.id, first.label) == (None, "확인")
    assert (second.id, second.label) == ("ok", None)


@pytest.mark.parametrize("w, h", [(0, 10), (10, 0), (0, 0)])
def test_크기가_0인_요소는_빠진다(w, h):
    screen = parse_tree([app(node("Button", 5, 5, w, h, AXLabel="안 보임"), node("Button", AXLabel="보임"))])
    assert [e.label for e in screen.elements] == ["보임"]


def test_frame이_없는_요소는_빠진다():
    screen = parse_tree([app({"type": "Button", "AXLabel": "틀 없음"}, node("Button", AXLabel="보임"))])
    assert [e.label for e in screen.elements] == ["보임"]


def test_완전히_같은_요소는_한_번만_들어간다():
    dup = dict(AXUniqueId="row", AXLabel="줄")
    screen = parse_tree(
        [app(node("Cell", 0, 0, **dup), node("Group", children=[node("Cell", 0, 0, **dup)]), node("Cell", 0, 0, **dup))]
    )
    assert len(screen.elements) == 1


@pytest.mark.parametrize(
    "other",
    [
        dict(x=1),  # 위치가 다름
        dict(AXLabel="다른 줄"),  # 라벨이 다름
        dict(type_="Button"),  # 종류가 다름
        dict(AXValue="1"),  # 값이 다름
    ],
)
def test_하나라도_다른_요소는_따로_들어간다(other):
    base = dict(type_="Cell", x=0, y=0, AXUniqueId="row", AXLabel="줄")
    screen = parse_tree([app(node(**base), node(**{**base, **other}))])
    assert len(screen.elements) == 2


@pytest.mark.parametrize("raw, expected", [(3, "3"), (0.5, "0.5"), ("7", "7"), (-2, "-2")])
def test_AXValue가_숫자여도_문자열이_된다(raw, expected):
    screen = parse_tree([app(node("StaticText", AXUniqueId="result", AXValue=raw))])
    assert screen.elements[0].value == expected
    assert isinstance(screen.elements[0].value, str)


def test_라벨이_있는_요소의_AXValue_0은_문자열_0이_된다():
    screen = parse_tree([app(node("StaticText", AXLabel="횟수", AXValue=0))])
    assert screen.elements[0].value == "0"


def test_AXValue가_없으면_value는_None():
    screen = parse_tree([app(node("Button", AXLabel="확인"), node("Button", 0, 20, AXLabel="취소", AXValue=None))])
    assert [e.value for e in screen.elements] == [None, None]


def test_AXValue가_숫자_0뿐인_요소도_남는다():
    screen = parse_tree([app(node("Slider", AXValue=0))])
    assert [e.value for e in screen.elements] == ["0"]


def test_type이_없는_노드는_Other가_된다():
    screen = parse_tree([app({"frame": {"x": 0, "y": 0, "width": 5, "height": 5}, "AXLabel": "이름 없음"})])
    assert screen.elements[0].type == "Other"


def test_루트가_여러_개면_모두_읽는다():
    screen = parse_tree([app(node("Button", AXLabel="앱")), node("Button", 0, 50, AXLabel="시스템 알림")])
    assert [e.label for e in screen.elements] == ["앱", "시스템 알림"]
    assert (screen.w, screen.h) == (390.0, 844.0)
