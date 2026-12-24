"""selectors: 셀렉터 정규화, 요소 찾기(0개·여럿이면 실패), 셀렉터 추천."""

import random
import re

import pytest

from simap.errors import Ambiguous, NotFound, SimapError
from simap.selectors import (
    Element,
    Screen,
    describe,
    find_all,
    is_visible,
    normalize,
    resolve,
    resolve_point,
    stability,
    suggest,
)

HANGUL = re.compile("[가-힣]")


def el(label=None, id=None, type="Button", value=None, x=0.0, y=0.0, w=100.0, h=40.0):
    return Element(type=type, id=id, label=label, value=value, x=x, y=y, w=w, h=h)


def screen(*elements, w=400.0, h=800.0):
    return Screen(w=w, h=h, elements=tuple(elements))


def assert_korean_error(excinfo):
    assert HANGUL.search(str(excinfo.value)), f"한국어 오류가 아님: {excinfo.value}"


# ---------- normalize ----------


@pytest.mark.parametrize("text", ["더하기", "OK", "저장 후 닫기"])
def test_normalize_문자열은_라벨_셀렉터가_된다(text):
    assert normalize(text) == {"label": text}


@pytest.mark.parametrize(
    "sel",
    [
        {"id": "add"},
        {"label": "더하기"},
        {"label_contains": "더하"},
        {"value": "3"},
        {"type": "Button"},
        {"id": "add", "label": "더하기", "type": "Button"},
        {"label": "줄", "nth": 2},
        {"point": [0.5, 0.8]},
    ],
)
def test_normalize_올바른_조건_묶음은_그대로_통과한다(sel):
    assert normalize(sel) == sel


def test_normalize_point는_실수_목록으로_맞춘다():
    out = normalize({"point": (0, 1)})
    assert out == {"point": [0.0, 1.0]}
    assert all(isinstance(v, float) for v in out["point"])


def test_normalize는_입력을_바꾸지_않는다():
    sel = {"point": (0, 1)}
    normalize(sel)
    assert sel == {"point": (0, 1)}


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("", id="빈 문자열"),
        pytest.param("   ", id="공백뿐인 문자열"),
        pytest.param({}, id="빈 묶음"),
        pytest.param(None, id="None"),
        pytest.param(3, id="숫자"),
        pytest.param(["더하기"], id="목록"),
        pytest.param({"text": "더하기"}, id="알 수 없는 키"),
        pytest.param({"label": "더하기", "index": 1}, id="알 수 없는 키가 섞임"),
        pytest.param({"point": [0.5]}, id="point 값 하나"),
        pytest.param({"point": [0.1, 0.2, 0.3]}, id="point 값 셋"),
        pytest.param({"point": "0.5,0.5"}, id="point 문자열"),
        pytest.param({"point": [1.5, 0.5]}, id="point 1 초과"),
        pytest.param({"point": [0.5, -0.1]}, id="point 음수"),
        pytest.param({"point": ["0.5", "0.5"]}, id="point 안에 문자열"),
        pytest.param({"point": [200, 400]}, id="point를 포인트 단위로 적음"),
        pytest.param({"point": [0.5, 0.5], "label": "더하기"}, id="point와 다른 조건"),
        pytest.param({"point": [0.5, 0.5], "nth": 1}, id="point와 nth"),
        pytest.param({"nth": 2}, id="nth 단독"),
        pytest.param({"label": "줄", "nth": 0}, id="nth 0"),
        pytest.param({"label": "줄", "nth": -1}, id="nth 음수"),
        pytest.param({"label": "줄", "nth": 1.5}, id="nth 실수"),
        pytest.param({"label": "줄", "nth": "2"}, id="nth 문자열"),
    ],
)
def test_normalize_잘못된_셀렉터는_한국어_오류로_거부한다(bad):
    with pytest.raises(SimapError) as excinfo:
        normalize(bad)
    assert_korean_error(excinfo)


def test_normalize_알_수_없는_키_오류에_그_키_이름이_들어간다():
    with pytest.raises(SimapError, match="text"):
        normalize({"text": "더하기"})


@pytest.mark.parametrize("bad", [{"point": [True, False]}, {"label": "줄", "nth": True}])
def test_normalize_bool을_숫자_자리에_쓰면_거부한다(bad):
    with pytest.raises(SimapError):
        normalize(bad)


@pytest.mark.parametrize("bad", [{"label": ""}, {"label": "  "}, {"id": ""}])
def test_normalize_묶음_형태의_빈_조건도_거부한다(bad):
    with pytest.raises(SimapError):
        normalize(bad)


# ---------- find_all / resolve ----------


def test_resolve_조건에_맞는_요소가_하나면_그_요소():
    plus, minus = el("더하기", y=0), el("빼기", y=50)
    assert resolve(screen(plus, minus), {"label": "빼기"}) is minus


@pytest.mark.parametrize(
    "sel, expected_label",
    [
        ({"id": "add"}, "더하기"),
        ({"label": "빼기"}, "빼기"),
        ({"label_contains": "초기"}, "초기화 하기"),
        ({"value": "3"}, "횟수"),
        ({"value": 3}, "횟수"),  # YAML에서 숫자로 적어도 글자로 비교한다
        ({"type": "StaticText"}, "횟수"),
        ({"type": "Button", "label_contains": "하기", "id": "reset"}, "초기화 하기"),
    ],
)
def test_resolve_조건_종류별로_찾는다(sel, expected_label):
    s = screen(
        el("더하기", id="add", y=0),
        el("빼기", id="sub", y=50),
        el("초기화 하기", id="reset", y=100),
        el("횟수", id="count", type="StaticText", value="3", y=150),
    )
    assert resolve(s, sel).label == expected_label


def test_resolve_여러_조건은_모두_만족해야_한다():
    s = screen(el("확인", type="Button"), el("확인", type="StaticText", y=50))
    assert resolve(s, {"label": "확인", "type": "StaticText"}).type == "StaticText"
    with pytest.raises(NotFound):
        resolve(s, {"label": "확인", "type": "Switch"})


def test_resolve_라벨은_부분이_아니라_전체가_같아야_한다():
    with pytest.raises(NotFound):
        resolve(screen(el("더하기 버튼")), {"label": "더하기"})


@pytest.mark.parametrize(
    "sel",
    [{"label": "없는 것"}, {"id": "missing"}, {"label_contains": "zzz"}, {"value": "9"}, {"type": "Slider"}],
)
def test_resolve_0개면_NotFound(sel):
    s = screen(el("더하기", id="add", value="1"))
    with pytest.raises(NotFound) as excinfo:
        resolve(s, sel)
    assert_korean_error(excinfo)


def test_resolve_빈_화면이면_NotFound():
    with pytest.raises(NotFound):
        resolve(screen(), {"label": "더하기"})


def test_resolve_NotFound_메시지에_찾던_대상이_들어간다():
    with pytest.raises(NotFound, match="더하기"):
        resolve(screen(el("빼기")), {"label": "더하기"})


@pytest.mark.parametrize("count", [2, 3, 6])
def test_resolve_여럿이면_첫_번째를_고르지_않고_Ambiguous(count):
    s = screen(*(el("삭제", y=50.0 * i) for i in range(count)))
    with pytest.raises(Ambiguous) as excinfo:
        resolve(s, {"label": "삭제"})
    assert_korean_error(excinfo)
    assert f"{count}개" in str(excinfo.value)


def test_resolve_Ambiguous_메시지에_후보가_들어_있다():
    s = screen(el("삭제", id="delete-first"), el("삭제", id="delete-second", y=50), el("취소", id="cancel", y=100))
    with pytest.raises(Ambiguous) as excinfo:
        resolve(s, {"label": "삭제"})
    message = str(excinfo.value)
    assert "delete-first" in message
    assert "delete-second" in message
    assert "cancel" not in message


def test_resolve_Ambiguous_후보가_구별되지_않으면_순번으로_보여_준다():
    s = screen(el("삭제"), el("삭제", y=50))
    with pytest.raises(Ambiguous) as excinfo:
        resolve(s, {"label": "삭제"})
    assert "1번째" in str(excinfo.value)
    assert "2번째" in str(excinfo.value)


def test_resolve_Ambiguous는_SimapError이고_NotFound와_구별된다():
    assert issubclass(Ambiguous, SimapError)
    assert issubclass(NotFound, SimapError)
    assert not issubclass(Ambiguous, NotFound)


@pytest.mark.parametrize("nth", [1, 2, 3])
def test_resolve_nth를_명시하면_그_순번을_고른다(nth):
    rows = [el("삭제", y=50.0 * i) for i in range(3)]
    s = screen(el("제목"), *rows)
    assert resolve(s, {"label": "삭제", "nth": nth}) is rows[nth - 1]


def test_resolve_nth_1은_하나뿐일_때도_된다():
    only = el("삭제")
    assert resolve(screen(only), {"label": "삭제", "nth": 1}) is only


@pytest.mark.parametrize("have, nth", [(0, 1), (2, 3), (1, 5)])
def test_resolve_nth보다_개수가_모자라면_NotFound(have, nth):
    s = screen(el("제목"), *(el("삭제", y=50.0 * i) for i in range(have)))
    with pytest.raises(NotFound) as excinfo:
        resolve(s, {"label": "삭제", "nth": nth})
    assert_korean_error(excinfo)
    assert f"{have}개" in str(excinfo.value)


def test_find_all은_화면_순서대로_모두_돌려준다():
    a, b, c = el("삭제", y=0), el("취소", y=50), el("삭제", y=100)
    assert find_all(screen(a, b, c), {"label": "삭제"}) == [a, c]
    assert find_all(screen(a, b, c), {"label": "없음"}) == []


# ---------- resolve_point ----------


@pytest.mark.parametrize(
    "point, size, expected",
    [
        ([0.5, 0.8], (400, 800), (200, 640)),
        ([0.0, 0.0], (400, 800), (0, 0)),
        ([1.0, 1.0], (390, 844), (390, 844)),
        ([0.25, 0.5], (390, 844), (97.5, 422)),
    ],
)
def test_resolve_point_point_셀렉터는_화면_비율을_포인트로_환산한다(point, size, expected):
    s = screen(w=size[0], h=size[1])
    assert resolve_point(s, {"point": point}) == pytest.approx(expected)


def test_resolve_point_요소는_중심을_돌려준다():
    s = screen(el("더하기", x=20, y=100, w=100, h=40))
    assert resolve_point(s, {"label": "더하기"}) == pytest.approx((70, 120))


def test_Element_center():
    assert el(x=10, y=20, w=30, h=40).center == (25, 40)


@pytest.mark.parametrize(
    "x, y",
    [
        pytest.param(0, 900, id="아래로 벗어남"),
        pytest.param(0, -200, id="위로 벗어남"),
        pytest.param(450, 100, id="오른쪽으로 벗어남"),
        pytest.param(-300, 100, id="왼쪽으로 벗어남"),
    ],
)
def test_resolve_point_요소_중심이_화면_밖이면_NotFound(x, y):
    s = screen(el("더하기", x=x, y=y, w=100, h=40))
    with pytest.raises(NotFound) as excinfo:
        resolve_point(s, {"label": "더하기"})
    assert_korean_error(excinfo)


def test_resolve_point_일부만_걸쳐도_중심이_안이면_된다():
    s = screen(el("더하기", x=-40, y=780, w=100, h=40))
    assert resolve_point(s, {"label": "더하기"}) == pytest.approx((10, 800))


def test_resolve_point도_여럿이면_Ambiguous_없으면_NotFound():
    s = screen(el("삭제"), el("삭제", y=50))
    with pytest.raises(Ambiguous):
        resolve_point(s, {"label": "삭제"})
    with pytest.raises(NotFound):
        resolve_point(s, {"label": "없음"})


# ---------- suggest ----------


def test_suggest_고유한_id가_있으면_id():
    target = el("더하기", id="add")
    s = screen(target, el("빼기", id="sub", y=50))
    assert suggest(target, s) == {"id": "add"}


def test_suggest_라벨이_고유해도_id가_있으면_id가_먼저():
    target = el("더하기", id="add")
    assert suggest(target, screen(target)) == {"id": "add"}


def test_suggest_id가_없으면_고유한_라벨():
    target = el("더하기")
    s = screen(target, el("빼기", y=50))
    assert suggest(target, s) == {"label": "더하기"}


def test_suggest_같은_라벨이_둘이고_id가_다르면_id():
    first, second = el("삭제", id="delete-1"), el("삭제", id="delete-2", y=50)
    s = screen(first, second)
    assert suggest(first, s) == {"id": "delete-1"}
    assert suggest(second, s) == {"id": "delete-2"}


def test_suggest_id가_겹치고_라벨이_고유하면_라벨():
    first, second = el("첫째", id="cell"), el("둘째", id="cell", y=50)
    assert suggest(second, screen(first, second)) == {"label": "둘째"}


def test_suggest_라벨이_겹쳐도_종류가_다르면_순번_없이_가리킨다():
    button, text = el("확인", type="Button"), el("확인", type="StaticText", y=50)
    s = screen(button, text)
    sel = suggest(text, s)
    assert "nth" not in sel and "point" not in sel
    assert resolve(s, sel) is text


@pytest.mark.parametrize("which", [0, 1, 2])
def test_suggest_id도_라벨도_겹치면_nth(which):
    rows = [el("삭제", id="delete", y=50.0 * i) for i in range(3)]
    s = screen(*rows)
    sel = suggest(rows[which], s)
    assert sel["nth"] == which + 1
    assert resolve(s, sel) is rows[which]


def test_suggest_id_없이_라벨만_겹쳐도_nth():
    rows = [el("삭제", y=50.0 * i) for i in range(2)]
    s = screen(*rows)
    sel = suggest(rows[1], s)
    assert sel["nth"] == 2
    assert resolve(s, sel) is rows[1]


def test_suggest_식별_정보가_없으면_point():
    target = el(None, value="42", x=100, y=200, w=200, h=400)
    s = screen(el("더하기"), target)
    assert suggest(target, s) == {"point": [0.5, 0.5]}


def test_suggest_point는_resolve_point로_요소_중심이_된다():
    target = el(None, x=33, y=77, w=51, h=29)
    s = screen(target, w=390, h=844)
    sel = suggest(target, s)
    assert resolve_point(s, normalize(sel)) == pytest.approx(target.center, abs=0.5)


def _random_screen(rng: random.Random) -> Screen:
    """id·라벨·종류가 자주 겹치는 화면. 프레임은 서로 다르고 모두 화면 안에 있다."""
    ids = [None, None, "a", "b", "c"]
    labels = [None, None, "가", "나", "다"]
    types = ["Button", "StaticText", "Cell"]
    count = rng.randint(1, 9)
    return Screen(
        w=400.0,
        h=800.0,
        elements=tuple(
            Element(
                type=rng.choice(types),
                id=rng.choice(ids),
                label=rng.choice(labels),
                value=rng.choice([None, "1"]),
                x=float(rng.randint(0, 300)),
                y=70.0 * i,
                w=float(rng.randint(10, 90)),
                h=40.0,
            )
            for i in range(count)
        ),
    )


@pytest.mark.parametrize("seed", range(300))
def test_suggest_결과로_resolve하면_항상_원래_요소가_나온다(seed):
    s = _random_screen(random.Random(seed))
    for target in s.elements:
        sel = suggest(target, s)
        assert normalize(sel) == sel, "추천한 셀렉터는 그대로 플로우에 적을 수 있어야 한다"
        if "point" in sel:
            # 좌표는 마지막 수단: 식별 정보가 전혀 없을 때만
            assert target.id is None and target.label is None
            assert resolve_point(s, sel) == pytest.approx(target.center, abs=0.5)
        else:
            assert resolve(s, sel) is target
            assert resolve_point(s, sel) == target.center


@pytest.mark.parametrize("seed", range(300))
def test_suggest_우선순위는_id_라벨_순번_좌표(seed):
    s = _random_screen(random.Random(seed))
    for target in s.elements:
        sel = suggest(target, s)
        same_id = [e for e in s.elements if target.id and e.id == target.id]
        same_label = [e for e in s.elements if target.label and e.label == target.label]
        if len(same_id) == 1:
            assert sel == {"id": target.id}
        elif len(same_label) == 1:
            assert sel == {"label": target.label}
        elif target.id or target.label:
            # id도 라벨도 혼자서는 못 가리면 좌표로 내려가지 않고 조건을 더하거나 순번을 붙인다
            assert "point" not in sel
        else:
            assert list(sel) == ["point"]


def test_suggest_화면_밖_요소에도_쓸_수_있는_셀렉터를_준다():
    target = el(None, value="42", x=0, y=2000)
    s = screen(target)
    normalize(suggest(target, s))


def test_suggest_화면_크기를_모를_때_식별_정보_없는_요소에서_죽지_않는다():
    target = el(None, value="42")
    suggest(target, screen(target, w=0.0, h=0.0))


# ---------- is_visible ----------


@pytest.mark.parametrize(
    "sel, expected",
    [
        ({"label": "더하기"}, True),
        ({"id": "add"}, True),
        ({"label": "없음"}, False),
        ({"label": "삭제"}, True),  # 여럿이어도 보이는 것이다
        ({"label": "삭제", "nth": 2}, True),
        ({"label": "삭제", "nth": 3}, False),
        ({"label": "없음", "nth": 1}, False),
    ],
)
def test_is_visible(sel, expected):
    s = screen(el("더하기", id="add"), el("삭제", y=50), el("삭제", y=100))
    assert is_visible(s, sel) is expected


def test_is_visible_point_셀렉터는_거부한다():
    with pytest.raises(SimapError) as excinfo:
        is_visible(screen(el("더하기")), {"point": [0.5, 0.5]})
    assert_korean_error(excinfo)


# ---------- stability ----------


@pytest.mark.parametrize(
    "sel, expected",
    [
        ({"id": "add"}, "stable"),
        ({"id": "add", "label": "더하기"}, "stable"),
        ({"label": "더하기"}, "label"),
        ({"label_contains": "더하"}, "label"),
        ({"label": "더하기", "type": "Button"}, "label"),
        ({"label": "삭제", "nth": 2}, "order"),
        ({"id": "delete", "nth": 2}, "order"),  # 순번이 붙으면 id가 있어도 순서에 의존한다
        ({"point": [0.5, 0.5]}, "point"),
    ],
)
def test_stability(sel, expected):
    assert stability(sel) == expected


# ---------- describe ----------


@pytest.mark.parametrize(
    "sel, fragments",
    [
        ({"id": "add"}, ["add"]),
        ({"label": "더하기"}, ["더하기"]),
        ({"label_contains": "더하"}, ["더하"]),
        ({"value": "3"}, ["3"]),
        ({"type": "Button"}, ["Button"]),
        ({"id": "add", "label": "더하기", "type": "Button"}, ["add", "더하기", "Button"]),
        ({"label": "삭제", "nth": 2}, ["삭제", "2번째"]),
        ({"point": [0.5, 0.8]}, ["좌표", "0.50", "0.80"]),
    ],
)
def test_describe에_조건_내용이_모두_들어간다(sel, fragments):
    text = describe(sel)
    assert text.strip() == text and text
    for fragment in fragments:
        assert fragment in text


def test_describe_서로_다른_셀렉터는_서로_다른_문구():
    sels = [
        {"id": "x"},
        {"label": "x"},
        {"label_contains": "x"},
        {"value": "x"},
        {"type": "x"},
        {"label": "x", "nth": 1},
        {"label": "x", "nth": 2},
    ]
    assert len({describe(s) for s in sels}) == len(sels)


def test_resolve_버튼과_그_안의_같은_글자는_한_요소로_본다():
    button = el("느린 화면", id="go-slow", x=20, y=300, w=360, h=44)
    text = el("느린 화면", type="StaticText", x=36, y=311, w=80, h=22)
    assert resolve(screen(text, button), {"label": "느린 화면"}) is button


def test_resolve_떨어져_있는_같은_글자는_여전히_모호하다():
    a = el("삭제", x=20, y=100, w=100, h=40)
    b = el("삭제", x=20, y=300, w=100, h=40)
    with pytest.raises(Ambiguous):
        resolve(screen(a, b), {"label": "삭제"})


def test_resolve_화면을_크게_덮는_묶음은_한_요소로_보지_않는다():
    group = el("홈", type="Group", x=0, y=0, w=400, h=800)
    title = el("홈", type="Heading", x=20, y=100, w=60, h=40)
    with pytest.raises(Ambiguous):
        resolve(screen(group, title), {"label": "홈"})
