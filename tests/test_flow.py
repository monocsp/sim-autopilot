"""flow: 스텝·조건의 짧은 형태 ↔ 안쪽 형태 변환, 검증, 플로우 파일 읽기."""

import copy
import re

import pytest
import yaml

from simap.errors import SimapError
from simap.flow import (
    KINDS,
    Flow,
    check_name,
    condition_label,
    dump_condition,
    dump_step,
    flow_from_dict,
    label,
    load_flow,
    parse_condition,
    parse_step,
)

HANGUL = re.compile("[가-힣]")


def assert_korean_error(excinfo):
    assert HANGUL.search(str(excinfo.value)), f"한국어 오류가 아님: {excinfo.value}"


# (짧은 형태, 기대하는 안쪽 형태). KINDS 12종을 모두 포함한다.
STEP_CASES = [
    ("launch", {"do": "launch"}),
    ({"launch": "com.example.demo"}, {"do": "launch", "app": "com.example.demo"}),
    ("terminate", {"do": "terminate"}),
    ({"terminate": "com.example.demo"}, {"do": "terminate", "app": "com.example.demo"}),
    ({"tap": "더하기"}, {"do": "tap", "target": {"label": "더하기"}}),
    ({"tap": {"id": "add"}}, {"do": "tap", "target": {"id": "add"}}),
    ({"tap": {"id": "add", "timeout": 5}}, {"do": "tap", "target": {"id": "add"}, "timeout": 5.0}),
    ({"tap": {"label": "삭제", "nth": 2}}, {"do": "tap", "target": {"label": "삭제", "nth": 2}}),
    ({"tap": {"point": [0.5, 0.8]}}, {"do": "tap", "target": {"point": [0.5, 0.8]}}),
    ({"long_press": "항목"}, {"do": "long_press", "target": {"label": "항목"}, "seconds": 1.0}),
    (
        {"long_press": {"id": "row", "seconds": 2, "timeout": 3}},
        {"do": "long_press", "target": {"id": "row"}, "seconds": 2.0, "timeout": 3.0},
    ),
    (
        {"long_press": {"point": [0.1, 0.2]}},
        {"do": "long_press", "target": {"point": [0.1, 0.2]}, "seconds": 1.0},
    ),
    ({"type": "안녕 hello"}, {"do": "type", "text": "안녕 hello"}),
    ({"type": 123}, {"do": "type", "text": "123"}),
    ({"swipe": "up"}, {"do": "swipe", "direction": "up", "seconds": 0.4}),
    ({"swipe": "left"}, {"do": "swipe", "direction": "left", "seconds": 0.4}),
    (
        {"swipe": {"direction": "down", "seconds": 1}},
        {"do": "swipe", "direction": "down", "seconds": 1.0},
    ),
    (
        {"swipe": {"from": [0.5, 0.9], "to": [0.5, 0.1]}},
        {"do": "swipe", "from": [0.5, 0.9], "to": [0.5, 0.1], "seconds": 0.4},
    ),
    (
        {"swipe": {"from": [0, 1], "to": [1, 0], "seconds": 2}},
        {"do": "swipe", "from": [0.0, 1.0], "to": [1.0, 0.0], "seconds": 2.0},
    ),
    ({"wait_visible": "완료"}, {"do": "wait_visible", "target": {"label": "완료"}}),
    (
        {"wait_visible": {"id": "done", "timeout": 30}},
        {"do": "wait_visible", "target": {"id": "done"}, "timeout": 30.0},
    ),
    ({"wait_gone": "로딩 중"}, {"do": "wait_gone", "target": {"label": "로딩 중"}}),
    (
        {"wait_gone": {"label_contains": "로딩", "timeout": 0.5}},
        {"do": "wait_gone", "target": {"label_contains": "로딩"}, "timeout": 0.5},
    ),
    (
        {"expect_text": {"id": "count", "equals": "3"}},
        {"do": "expect_text", "target": {"id": "count"}, "equals": "3"},
    ),
    (
        {"expect_text": {"id": "count", "equals": 3}},
        {"do": "expect_text", "target": {"id": "count"}, "equals": "3"},
    ),
    (
        {"expect_text": {"label": "상태", "contains": "성공", "timeout": 2}},
        {"do": "expect_text", "target": {"label": "상태"}, "contains": "성공", "timeout": 2.0},
    ),
    ({"sleep": 2}, {"do": "sleep", "seconds": 2.0}),
    ({"sleep": 0.25}, {"do": "sleep", "seconds": 0.25}),
    ({"press": "home"}, {"do": "press", "button": "home"}),
    ({"press": "lock"}, {"do": "press", "button": "lock"}),
    ("screenshot", {"do": "screenshot"}),
    ({"screenshot": "결과 화면"}, {"do": "screenshot", "name": "결과 화면"}),
    ({"scroll_to": "약관"}, {"do": "scroll_to", "target": {"label": "약관"}, "max": 10}),
]
STEP_IDS = [str(raw) for raw, _ in STEP_CASES]
STEPS = [inner for _, inner in STEP_CASES]


def test_예시가_KINDS_13종을_모두_다룬다():
    assert len(KINDS) == 13
    assert {inner["do"] for inner in STEPS} == set(KINDS)


# ---------- parse_step / dump_step ----------


@pytest.mark.parametrize("raw, inner", STEP_CASES, ids=STEP_IDS)
def test_parse_step_짧은_형태를_안쪽_형태로_바꾼다(raw, inner):
    assert parse_step(copy.deepcopy(raw)) == inner


@pytest.mark.parametrize("raw, inner", STEP_CASES, ids=STEP_IDS)
def test_parse_step은_입력을_바꾸지_않는다(raw, inner):
    given = copy.deepcopy(raw)
    parse_step(given)
    assert given == raw


@pytest.mark.parametrize("inner", STEPS, ids=STEP_IDS)
def test_parse_step_안쪽_형태는_그대로_통과한다(inner):
    assert parse_step(copy.deepcopy(inner)) == inner


@pytest.mark.parametrize("raw, inner", STEP_CASES, ids=STEP_IDS)
def test_dump_step_왕복하면_같은_스텝(raw, inner):
    step = parse_step(copy.deepcopy(raw))
    dumped = dump_step(copy.deepcopy(step))
    assert not (isinstance(dumped, dict) and "do" in dumped), "짧은 형태로 되돌려야 한다"
    assert parse_step(dumped) == step


@pytest.mark.parametrize("inner", STEPS, ids=STEP_IDS)
def test_dump_step은_스텝을_바꾸지_않는다(inner):
    step = copy.deepcopy(inner)
    dump_step(step)
    assert step == inner


@pytest.mark.parametrize(
    "short",
    [
        "launch",
        "terminate",
        "screenshot",
        {"launch": "com.example.demo"},
        {"tap": "더하기"},
        {"long_press": "항목"},
        {"wait_visible": "완료"},
        {"wait_gone": "로딩 중"},
        {"type": "안녕"},
        {"swipe": "up"},
        {"sleep": 2.0},
        {"press": "home"},
        {"screenshot": "결과"},
        {"tap": {"id": "add"}},
        {"expect_text": {"id": "count", "equals": "3"}},
    ],
    ids=str,
)
def test_dump_step_가장_짧은_형태로_되돌린다(short):
    assert dump_step(parse_step(copy.deepcopy(short))) == short


@pytest.mark.parametrize("direction", ["up", "down", "left", "right"])
def test_parse_step_swipe_네_방향(direction):
    assert parse_step({"swipe": direction})["direction"] == direction


@pytest.mark.parametrize("button", ["home", "lock", "side-button", "siri"])
def test_parse_step_press_버튼(button):
    assert parse_step({"press": button}) == {"do": "press", "button": button}


INVALID_STEPS = [
    # 알 수 없는 동작
    pytest.param({"click": "더하기"}, id="알 수 없는 동작"),
    pytest.param("click", id="알 수 없는 동작(문자열)"),
    pytest.param({"do": "click", "target": "더하기"}, id="알 수 없는 동작(안쪽 형태)"),
    pytest.param({"do": None}, id="do가 비어 있음"),
    # 스텝 모양
    pytest.param(None, id="None"),
    pytest.param(3, id="숫자"),
    pytest.param(["tap", "더하기"], id="목록"),
    pytest.param({}, id="빈 묶음"),
    pytest.param({"tap": "더하기", "sleep": 1}, id="한 스텝에 동작 둘"),
    # 대상 없는 동작
    pytest.param("tap", id="대상 없는 tap(문자열)"),
    pytest.param({"tap": None}, id="대상 없는 tap"),
    pytest.param({"tap": ""}, id="빈 라벨 tap"),
    pytest.param({"tap": {}}, id="빈 묶음 tap"),
    pytest.param({"tap": {"timeout": 5}}, id="옵션만 있는 tap"),
    pytest.param({"do": "tap"}, id="대상 없는 tap(안쪽 형태)"),
    pytest.param("long_press", id="대상 없는 long_press"),
    pytest.param("wait_visible", id="대상 없는 wait_visible"),
    pytest.param("wait_gone", id="대상 없는 wait_gone"),
    pytest.param({"expect_text": {"equals": "3"}}, id="대상 없는 expect_text"),
    pytest.param({"tap": {"nth": 2}}, id="nth 단독 대상"),
    pytest.param({"tap": {"text": "더하기"}}, id="알 수 없는 셀렉터 조건"),
    pytest.param({"tap": {"point": [2, 3]}}, id="잘못된 point"),
    # expect_text
    pytest.param({"expect_text": {"id": "count", "equals": "3", "contains": "3"}}, id="equals와 contains 동시"),
    pytest.param({"expect_text": {"id": "count"}}, id="equals도 contains도 없음"),
    pytest.param({"expect_text": "횟수"}, id="expect_text에 대상만"),
    pytest.param(
        {"do": "expect_text", "target": {"id": "c"}, "equals": "1", "contains": "1"},
        id="equals와 contains 동시(안쪽 형태)",
    ),
    pytest.param({"do": "expect_text", "target": {"id": "c"}}, id="둘 다 없음(안쪽 형태)"),
    # swipe
    pytest.param({"swipe": "diagonal"}, id="잘못된 swipe 방향"),
    pytest.param({"swipe": "UP"}, id="대문자 swipe 방향"),
    pytest.param({"swipe": {"direction": "sideways"}}, id="잘못된 swipe 방향(묶음)"),
    pytest.param("swipe", id="값 없는 swipe"),
    pytest.param({"swipe": 3}, id="숫자 swipe"),
    pytest.param({"swipe": {}}, id="빈 swipe"),
    pytest.param(
        {"swipe": {"direction": "up", "from": [0.5, 0.9], "to": [0.5, 0.1]}}, id="direction과 from/to 동시"
    ),
    pytest.param({"swipe": {"direction": "up", "from": [0.5, 0.9]}}, id="direction과 from 동시"),
    pytest.param({"swipe": {"direction": "up", "to": [0.5, 0.1]}}, id="direction과 to 동시"),
    pytest.param({"swipe": {"from": [0.5, 0.9]}}, id="to 없는 swipe"),
    pytest.param({"swipe": {"to": [0.5, 0.9]}}, id="from 없는 swipe"),
    pytest.param({"swipe": {"from": [0.5, 1.2], "to": [0.5, 0.1]}}, id="from이 화면 비율을 벗어남"),
    pytest.param({"swipe": {"from": [0.5, 0.9], "to": [-0.1, 0.1]}}, id="to가 화면 비율을 벗어남"),
    pytest.param({"swipe": {"from": [0.5], "to": [0.5, 0.1]}}, id="from 값 하나"),
    pytest.param({"swipe": {"from": "0.5,0.9", "to": [0.5, 0.1]}}, id="from이 문자열"),
    # 범위를 벗어난 숫자
    pytest.param({"sleep": -1}, id="sleep 음수"),
    pytest.param({"sleep": 3601}, id="sleep 1시간 초과"),
    pytest.param({"tap": {"id": "add", "timeout": -1}}, id="timeout 음수"),
    pytest.param({"tap": {"id": "add", "timeout": 601}}, id="timeout 600초 초과"),
    pytest.param({"long_press": {"id": "row", "seconds": 0}}, id="long_press 0초"),
    pytest.param({"long_press": {"id": "row", "seconds": 11}}, id="long_press 10초 초과"),
    pytest.param({"swipe": {"direction": "up", "seconds": 0}}, id="swipe 0초"),
    pytest.param({"swipe": {"direction": "up", "seconds": 11}}, id="swipe 10초 초과"),
    # 숫자가 아닌 값
    pytest.param("sleep", id="값 없는 sleep"),
    pytest.param({"sleep": "2"}, id="sleep 문자열"),
    pytest.param({"sleep": True}, id="sleep bool"),
    pytest.param({"tap": {"id": "add", "timeout": True}}, id="timeout bool"),
    pytest.param({"tap": {"id": "add", "timeout": "5"}}, id="timeout 문자열"),
    pytest.param({"long_press": {"id": "row", "seconds": True}}, id="long_press seconds bool"),
    pytest.param({"swipe": {"direction": "up", "seconds": True}}, id="swipe seconds bool"),
    pytest.param({"do": "sleep", "seconds": False}, id="sleep bool(안쪽 형태)"),
    # 좌표를 쓸 수 없는 동작
    pytest.param({"wait_visible": {"point": [0.5, 0.5]}}, id="wait_visible에 point"),
    pytest.param({"wait_gone": {"point": [0.5, 0.5]}}, id="wait_gone에 point"),
    pytest.param({"expect_text": {"point": [0.5, 0.5], "equals": "3"}}, id="expect_text에 point"),
    pytest.param({"do": "wait_visible", "target": {"point": [0.5, 0.5]}}, id="wait_visible에 point(안쪽 형태)"),
    # 허용되지 않은 항목
    pytest.param({"do": "tap", "target": "더하기", "retries": 3}, id="tap에 모르는 항목"),
    pytest.param({"do": "tap", "target": "더하기", "seconds": 1}, id="tap에 seconds"),
    pytest.param({"do": "tap", "target": "더하기", "equals": "1"}, id="tap에 equals"),
    pytest.param({"do": "launch", "timeout": 5}, id="launch에 timeout"),
    pytest.param({"do": "sleep", "seconds": 1, "target": "더하기"}, id="sleep에 target"),
    pytest.param({"do": "type", "text": "a", "target": "입력칸"}, id="type에 target"),
    pytest.param({"do": "press", "button": "home", "seconds": 1}, id="press에 seconds"),
    pytest.param({"do": "screenshot", "name": "a", "path": "/tmp/a.png"}, id="screenshot에 path"),
    pytest.param({"swipe": {"direction": "up", "speed": 2}}, id="swipe에 모르는 항목"),
    pytest.param({"do": "wait_visible", "target": "완료", "equals": "1"}, id="wait_visible에 equals"),
    # 그 밖의 값 검증
    pytest.param("type", id="글자 없는 type"),
    pytest.param({"type": ""}, id="빈 글자 type"),
    pytest.param({"type": ["a"]}, id="목록 type"),
    pytest.param({"launch": 123}, id="숫자 app"),
    pytest.param({"launch": ["com.example"]}, id="목록 app"),
    pytest.param("press", id="버튼 없는 press"),
    pytest.param({"press": "volume-up"}, id="모르는 버튼"),
    pytest.param({"press": ["home"]}, id="목록 버튼"),
    pytest.param({"screenshot": "../밖"}, id="스크린샷 이름에 경로"),
    pytest.param({"screenshot": "a/b"}, id="스크린샷 이름에 슬래시"),
]


@pytest.mark.parametrize("raw", INVALID_STEPS)
def test_parse_step_잘못된_스텝은_한국어_오류로_거부한다(raw):
    with pytest.raises(SimapError) as excinfo:
        parse_step(raw)
    assert_korean_error(excinfo)


def test_parse_step_알_수_없는_동작_오류에_동작_이름이_들어간다():
    with pytest.raises(SimapError, match="click"):
        parse_step({"click": "더하기"})


def test_parse_step_허용되지_않은_항목_오류에_항목_이름이_들어간다():
    with pytest.raises(SimapError, match="retries"):
        parse_step({"do": "tap", "target": "더하기", "retries": 3})


@pytest.mark.parametrize(
    "raw",
    [{"sleep": 0}, {"sleep": 3600}, {"tap": {"id": "a", "timeout": 0}}, {"tap": {"id": "a", "timeout": 600}},
     {"long_press": {"id": "a", "seconds": 0.1}}, {"long_press": {"id": "a", "seconds": 10}},
     {"swipe": {"direction": "up", "seconds": 0.05}}, {"swipe": {"direction": "up", "seconds": 10}}],
    ids=str,
)
def test_parse_step_범위의_경계값은_받는다(raw):
    parse_step(raw)


def test_parse_step_swipe_좌표에_bool을_주면_거부한다():
    with pytest.raises(SimapError):
        parse_step({"swipe": {"from": [True, False], "to": [0.5, 0.5]}})


def test_parse_step_type에_bool을_주면_거부한다():
    with pytest.raises(SimapError):
        parse_step({"type": True})


def test_parse_step_swipe_값_안의_do는_허용되지_않은_항목으로_거부한다():
    with pytest.raises(SimapError):
        parse_step({"swipe": {"do": "sleep", "seconds": 5}})


def test_dump_step_공백_라벨도_왕복한다_또는_처음부터_거부한다():
    try:
        step = parse_step({"tap": {"label": " "}})
    except SimapError:
        return
    assert parse_step(dump_step(step)) == step


# ---------- label ----------


@pytest.mark.parametrize("inner", STEPS, ids=STEP_IDS)
def test_label_모든_동작에_비어_있지_않은_한국어_문구(inner):
    text = label(inner)
    assert text.strip() == text
    assert HANGUL.search(text)


@pytest.mark.parametrize(
    "raw, fragments",
    [
        ({"launch": "com.example.demo"}, ["com.example.demo"]),
        ({"terminate": "com.example.demo"}, ["com.example.demo"]),
        ({"tap": "더하기"}, ["더하기"]),
        ({"tap": {"id": "add"}}, ["add"]),
        ({"long_press": {"id": "row", "seconds": 2}}, ["row", "2초"]),
        ({"type": "안녕"}, ["안녕"]),
        ({"swipe": {"from": [0.5, 0.9], "to": [0.5, 0.1]}}, ["0.90", "0.10"]),
        ({"wait_visible": "완료"}, ["완료"]),
        ({"wait_gone": "로딩 중"}, ["로딩 중"]),
        ({"expect_text": {"id": "count", "equals": "3"}}, ["count", "3"]),
        ({"expect_text": {"id": "status", "contains": "성공"}}, ["status", "성공"]),
        ({"sleep": 1.5}, ["1.5초"]),
        ({"press": "home"}, ["홈 버튼"]),
        ({"press": "enter"}, ["엔터 키"]),
        ({"type": "a\nb"}, ["a⏎b"]),
        ({"screenshot": "결과 화면"}, ["결과 화면"]),
    ],
    ids=str,
)
def test_label에_스텝의_내용이_들어간다(raw, fragments):
    text = label(parse_step(raw))
    for fragment in fragments:
        assert fragment in text


def test_label_서로_다른_동작은_서로_다른_문구():
    texts = [
        label(parse_step(raw))
        for raw in (
            [{"swipe": d} for d in ("up", "down", "left", "right")]
            + [{"tap": "x"}, {"long_press": "x"}, {"wait_visible": "x"}, {"wait_gone": "x"}]
            + [{"expect_text": {"label": "x", "equals": "1"}}, {"expect_text": {"label": "x", "contains": "1"}}]
            + ["launch", "terminate", "screenshot", {"type": "x"}, {"sleep": 1}, {"press": "home"}]
        )
    ]
    assert len(set(texts)) == len(texts)


# ---------- parse_condition / dump_condition / condition_label ----------

CONDITION_CASES = [
    ({"visible": "완료"}, {"do": "wait_visible", "target": {"label": "완료"}}),
    ({"visible": {"id": "done"}}, {"do": "wait_visible", "target": {"id": "done"}}),
    ({"gone": "로딩 중"}, {"do": "wait_gone", "target": {"label": "로딩 중"}}),
    ({"gone": {"label": "줄", "nth": 3}}, {"do": "wait_gone", "target": {"label": "줄", "nth": 3}}),
    (
        {"text": {"id": "count"}, "equals": "10"},
        {"do": "expect_text", "target": {"id": "count"}, "equals": "10"},
    ),
    ({"text": "상태", "contains": "성공"}, {"do": "expect_text", "target": {"label": "상태"}, "contains": "성공"}),
    ({"text": {"id": "count"}, "equals": 10}, {"do": "expect_text", "target": {"id": "count"}, "equals": "10"}),
]
CONDITION_IDS = [str(raw) for raw, _ in CONDITION_CASES]


@pytest.mark.parametrize("raw, inner", CONDITION_CASES, ids=CONDITION_IDS)
def test_parse_condition_세_형태를_안쪽_형태로_바꾼다(raw, inner):
    given = copy.deepcopy(raw)
    assert parse_condition(given) == inner
    assert given == raw


@pytest.mark.parametrize("raw, inner", CONDITION_CASES, ids=CONDITION_IDS)
def test_dump_condition_왕복하면_같은_조건(raw, inner):
    dumped = dump_condition(copy.deepcopy(inner))
    assert "do" not in dumped
    assert parse_condition(dumped) == inner


@pytest.mark.parametrize(
    "short",
    [
        {"visible": "완료"},
        {"gone": {"id": "spinner"}},
        {"text": {"id": "count"}, "equals": "10"},
        {"text": "상태", "contains": "성공"},
    ],
    ids=str,
)
def test_dump_condition_짧은_형태로_되돌린다(short):
    assert dump_condition(parse_condition(copy.deepcopy(short))) == short


@pytest.mark.parametrize("raw, inner", CONDITION_CASES, ids=CONDITION_IDS)
def test_parse_condition_안쪽_형태도_받는다(raw, inner):
    assert parse_condition(copy.deepcopy(inner)) == inner


def test_parse_condition_안쪽_형태의_timeout은_버린다():
    assert parse_condition({"do": "wait_visible", "target": "완료", "timeout": 5}) == {
        "do": "wait_visible",
        "target": {"label": "완료"},
    }


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(None, id="None"),
        pytest.param("완료", id="문자열"),
        pytest.param(["visible", "완료"], id="목록"),
        pytest.param({}, id="빈 묶음"),
        pytest.param({"exists": "완료"}, id="모르는 조건"),
        pytest.param({"visible": "완료", "gone": "로딩"}, id="visible과 gone 동시"),
        pytest.param({"visible": "완료", "text": "상태", "equals": "1"}, id="visible과 text 동시"),
        pytest.param({"visible": "완료", "timeout": 5}, id="visible에 timeout"),
        pytest.param({"visible": "완료", "equals": "1"}, id="visible에 equals"),
        pytest.param({"gone": "로딩", "contains": "1"}, id="gone에 contains"),
        pytest.param({"visible": ""}, id="빈 셀렉터"),
        pytest.param({"visible": None}, id="셀렉터 없음"),
        pytest.param({"visible": {"point": [0.5, 0.5]}}, id="visible에 point"),
        pytest.param({"gone": {"point": [0.5, 0.5]}}, id="gone에 point"),
        pytest.param({"text": {"point": [0.5, 0.5]}, "equals": "1"}, id="text에 point"),
        pytest.param({"text": "상태"}, id="text에 equals도 contains도 없음"),
        pytest.param({"text": "상태", "equals": "1", "contains": "1"}, id="text에 equals와 contains 동시"),
        pytest.param({"text": "상태", "equals": "1", "timeout": 3}, id="text에 timeout"),
        pytest.param({"do": "tap", "target": "더하기"}, id="조건이 아닌 동작 tap"),
        pytest.param({"do": "sleep", "seconds": 1}, id="조건이 아닌 동작 sleep"),
        pytest.param({"do": "wait_visible"}, id="대상 없는 안쪽 형태"),
    ],
)
def test_parse_condition_잘못된_조건은_한국어_오류로_거부한다(bad):
    with pytest.raises(SimapError) as excinfo:
        parse_condition(bad)
    assert_korean_error(excinfo)


@pytest.mark.parametrize("raw, inner", CONDITION_CASES, ids=CONDITION_IDS)
def test_condition_label_비어_있지_않은_한국어_문구(raw, inner):
    text = condition_label(inner)
    assert text.strip() == text
    assert HANGUL.search(text)


@pytest.mark.parametrize(
    "raw, fragments",
    [
        ({"visible": "완료"}, ["완료"]),
        ({"gone": {"id": "spinner"}}, ["spinner"]),
        ({"text": {"id": "count"}, "equals": "10"}, ["count", "10"]),
        ({"text": "상태", "contains": "성공"}, ["상태", "성공"]),
    ],
    ids=str,
)
def test_condition_label에_조건_내용이_들어간다(raw, fragments):
    text = condition_label(parse_condition(raw))
    for fragment in fragments:
        assert fragment in text


def test_condition_label_네_가지_조건의_문구가_서로_다르다():
    texts = {
        condition_label(parse_condition(raw))
        for raw in (
            {"visible": "x"},
            {"gone": "x"},
            {"text": "x", "equals": "1"},
            {"text": "x", "contains": "1"},
        )
    }
    assert len(texts) == 4


# ---------- check_name ----------


@pytest.mark.parametrize(
    "name",
    ["로그인", "로그인 흐름 1", "login-flow_2", "장바구니 담기-v2", "a", "1번", "v1.2", "가" * 60],
)
def test_check_name_한글_영문_숫자_이름을_받는다(name):
    assert check_name(name) == name


def test_check_name_앞뒤_공백은_떼어_낸다():
    assert check_name("  로그인  ") == "로그인"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("", id="빈 이름"),
        pytest.param("   ", id="공백뿐"),
        pytest.param(None, id="None"),
        pytest.param("a/b", id="슬래시"),
        pytest.param("/etc/passwd", id="절대 경로"),
        pytest.param("..", id="점 둘"),
        pytest.param("../밖", id="상위 폴더"),
        pytest.param("안/../밖", id="중간에 상위 폴더"),
        pytest.param("a\\b", id="역슬래시"),
        pytest.param(".숨김", id="점으로 시작"),
        pytest.param("끝.", id="점으로 끝남"),
        pytest.param("줄\n바꿈", id="줄바꿈"),
        pytest.param("a:b", id="콜론"),
        pytest.param("가" * 61, id="61자"),
    ],
)
def test_check_name_경로나_빈_이름은_한국어_오류로_거부한다(bad):
    with pytest.raises(SimapError) as excinfo:
        check_name(bad)
    assert_korean_error(excinfo)


def test_check_name_오류에_무엇의_이름인지_들어간다():
    with pytest.raises(SimapError, match="스크린샷 이름"):
        check_name("a/b", "스크린샷 이름")


# ---------- flow_from_dict / Flow ----------

ALL_KINDS_DOC = {"app": "com.example.demo", "timeout": 20, "steps": [raw for raw, _ in STEP_CASES]}


def test_flow_from_dict_기본값():
    flow = flow_from_dict("빈 플로우", {})
    assert (flow.name, flow.steps, flow.app, flow.timeout) == ("빈 플로우", [], None, 10.0)


def test_flow_from_dict_스텝과_설정을_읽는다():
    flow = flow_from_dict("전체", copy.deepcopy(ALL_KINDS_DOC))
    assert flow.name == "전체"
    assert flow.app == "com.example.demo"
    assert flow.timeout == 20.0
    assert flow.steps == STEPS


@pytest.mark.parametrize("position", [1, 2, 4])
def test_flow_from_dict_오류_메시지에_몇_번_스텝인지_들어간다(position):
    steps = [{"tap": "더하기"}] * 4
    steps[position - 1] = {"click": "더하기"}
    with pytest.raises(SimapError) as excinfo:
        flow_from_dict("f", {"steps": steps})
    message = str(excinfo.value)
    assert f"{position}번 스텝" in message
    assert "click" in message
    for other in {1, 2, 3, 4} - {position}:
        assert f"{other}번 스텝" not in message


@pytest.mark.parametrize("kind", ["launch", "terminate"])
def test_flow_from_dict_app이_없는데_launch나_terminate를_쓰면_거부(kind):
    with pytest.raises(SimapError) as excinfo:
        flow_from_dict("f", {"steps": [{"tap": "더하기"}, kind]})
    assert "2번 스텝" in str(excinfo.value)
    assert "app" in str(excinfo.value)


@pytest.mark.parametrize(
    "doc",
    [
        {"app": "com.example.demo", "steps": ["launch", "terminate"]},
        {"steps": [{"launch": "com.example.demo"}, {"terminate": "com.example.demo"}]},
    ],
    ids=["파일에 app", "스텝에 app"],
)
def test_flow_from_dict_app을_알_수_있으면_launch를_받는다(doc):
    assert [s["do"] for s in flow_from_dict("f", doc).steps] == ["launch", "terminate"]


@pytest.mark.parametrize(
    "doc",
    [
        pytest.param(None, id="None"),
        pytest.param([{"tap": "더하기"}], id="최상위가 목록"),
        pytest.param("steps", id="최상위가 문자열"),
        pytest.param({"steps": [], "device": "iPhone"}, id="모르는 항목"),
        pytest.param({"steps": {"tap": "더하기"}}, id="steps가 묶음"),
        pytest.param({"steps": "tap"}, id="steps가 문자열"),
        pytest.param({"app": 123, "steps": []}, id="app이 숫자"),
        pytest.param({"timeout": "10", "steps": []}, id="timeout 문자열"),
        pytest.param({"timeout": True, "steps": []}, id="timeout bool"),
        pytest.param({"timeout": -1, "steps": []}, id="timeout 음수"),
        pytest.param({"timeout": 601, "steps": []}, id="timeout 600초 초과"),
    ],
)
def test_flow_from_dict_잘못된_문서는_한국어_오류로_거부한다(doc):
    with pytest.raises(SimapError) as excinfo:
        flow_from_dict("f", doc)
    assert_korean_error(excinfo)


def test_Flow_to_yaml을_다시_읽으면_같은_플로우():
    flow = flow_from_dict("전체", copy.deepcopy(ALL_KINDS_DOC))
    again = flow_from_dict("전체", yaml.safe_load(flow.to_yaml()))
    assert again.steps == flow.steps
    assert again == flow


def test_Flow_to_yaml은_짧은_형태와_한글을_그대로_적는다():
    text = flow_from_dict("f", {"app": "com.example.demo", "steps": [{"tap": "더하기"}, "launch"]}).to_yaml()
    assert "더하기" in text
    assert yaml.safe_load(text) == {"app": "com.example.demo", "steps": [{"tap": "더하기"}, "launch"]}


def test_Flow_to_yaml_숫자처럼_보이는_글자도_글자로_남는다():
    flow = flow_from_dict("f", {"steps": [{"type": "123"}, {"type": "yes"}, {"tap": "1"}]})
    assert flow_from_dict("f", yaml.safe_load(flow.to_yaml())).steps == flow.steps


def test_Flow_to_dict는_다시_읽을_수_있고_스텝마다_라벨이_있다():
    flow = flow_from_dict("전체", copy.deepcopy(ALL_KINDS_DOC))
    doc = flow.to_dict()
    assert doc["name"] == "전체"
    assert doc["labels"] == [label(s) for s in flow.steps]
    assert flow_from_dict("전체", copy.deepcopy(doc)) == flow


# ---------- load_flow ----------


def test_load_flow_파일_이름이_플로우_이름이_된다(tmp_path):
    path = tmp_path / "로그인.yaml"
    path.write_text("app: com.example.demo\nsteps:\n  - launch\n  - tap: 더하기\n  - sleep: 1\n", encoding="utf-8")
    flow = load_flow(path)
    assert flow.name == "로그인"
    assert flow.app == "com.example.demo"
    assert flow.steps == [
        {"do": "launch"},
        {"do": "tap", "target": {"label": "더하기"}},
        {"do": "sleep", "seconds": 1.0},
    ]


def test_load_flow_문자열_경로도_받는다(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("steps:\n  - tap: 더하기\n", encoding="utf-8")
    assert load_flow(str(path)).steps == [{"do": "tap", "target": {"label": "더하기"}}]


def test_load_flow_to_yaml로_쓴_파일을_다시_읽는다(tmp_path):
    flow = flow_from_dict("전체", copy.deepcopy(ALL_KINDS_DOC))
    path = tmp_path / "전체.yaml"
    path.write_text(flow.to_yaml(), encoding="utf-8")
    assert load_flow(path) == flow


def test_load_flow_빈_파일은_스텝_없는_플로우(tmp_path):
    path = tmp_path / "빈.yaml"
    path.write_text("", encoding="utf-8")
    assert load_flow(path).steps == []


def test_load_flow_없는_파일(tmp_path):
    with pytest.raises(SimapError) as excinfo:
        load_flow(tmp_path / "없음.yaml")
    assert_korean_error(excinfo)
    assert "없음.yaml" in str(excinfo.value)


@pytest.mark.parametrize(
    "text",
    ["steps: [tap: 더하기", "steps:\n  - tap: 더하기\n -  sleep: 1\n", "app: \"닫지 않은 따옴표\n", "a: b: c"],
)
def test_load_flow_깨진_YAML(tmp_path, text):
    path = tmp_path / "깨짐.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SimapError) as excinfo:
        load_flow(path)
    assert_korean_error(excinfo)
    assert "깨짐.yaml" in str(excinfo.value)


def test_load_flow_스텝_오류에_파일_이름과_스텝_번호가_들어간다(tmp_path):
    path = tmp_path / "오타.yaml"
    path.write_text("steps:\n  - tap: 더하기\n  - swipe: sideways\n", encoding="utf-8")
    with pytest.raises(SimapError) as excinfo:
        load_flow(path)
    assert "오타.yaml" in str(excinfo.value)
    assert "2번 스텝" in str(excinfo.value)


def test_Flow_기본값():
    flow = Flow(name="f")
    assert (flow.steps, flow.app, flow.timeout) == ([], None, 10.0)


def test_안드로이드와_웹의_버튼도_우리말_이름으로_보인다():
    from simap.flow import label as step_label

    assert step_label({"do": "press", "button": "back"}) == "뒤로 버튼 누르기"
    assert step_label({"do": "press", "button": "reload"}) == "새로 고침 누르기"
