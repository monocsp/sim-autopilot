"""hangul.to_keystrokes / has_hangul: 완성형 한글을 두벌식 낱자 순서로 푸는 동작."""

import pytest

from simap.hangul import has_hangul, to_keystrokes


@pytest.mark.parametrize(
    "text, expected",
    [
        # 받침 없는 글자
        ("가", "ㄱㅏ"),
        ("나", "ㄴㅏ"),
        ("히", "ㅎㅣ"),
        ("애", "ㅇㅐ"),
        ("예", "ㅇㅖ"),
        # 받침 있는 글자
        ("한", "ㅎㅏㄴ"),
        ("글", "ㄱㅡㄹ"),
        ("힣", "ㅎㅣㅎ"),
        # 겹받침은 낱자 두 개로 풀린다
        ("값", "ㄱㅏㅂㅅ"),
        ("닭", "ㄷㅏㄹㄱ"),
        ("앉", "ㅇㅏㄴㅈ"),
        ("많", "ㅁㅏㄴㅎ"),
        ("삶", "ㅅㅏㄹㅁ"),
        ("넓", "ㄴㅓㄹㅂ"),
        ("핥", "ㅎㅏㄹㅌ"),
        ("읊", "ㅇㅡㄹㅍ"),
        ("잃", "ㅇㅣㄹㅎ"),
        ("몫", "ㅁㅗㄱㅅ"),
        ("곬", "ㄱㅗㄹㅅ"),
        # 겹모음은 누르는 순서대로 풀린다
        ("과", "ㄱㅗㅏ"),
        ("왜", "ㅇㅗㅐ"),
        ("외", "ㅇㅗㅣ"),
        ("워", "ㅇㅜㅓ"),
        ("웨", "ㅇㅜㅔ"),
        ("위", "ㅇㅜㅣ"),
        ("의", "ㅇㅡㅣ"),
        # 쌍자음은 낱자 하나(shift 키)로 남는다
        ("까", "ㄲㅏ"),
        ("꽝", "ㄲㅗㅏㅇ"),
        ("있", "ㅇㅣㅆ"),
        ("밖", "ㅂㅏㄲ"),
        ("짜", "ㅉㅏ"),
        ("빵", "ㅃㅏㅇ"),
        ("똑", "ㄸㅗㄱ"),
    ],
)
def test_음절_하나를_두벌식_낱자로_푼다(text, expected):
    assert to_keystrokes(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("한글", "ㅎㅏㄴㄱㅡㄹ"),
        ("안녕하세요", "ㅇㅏㄴㄴㅕㅇㅎㅏㅅㅔㅇㅛ"),
        ("값 3개", "ㄱㅏㅂㅅ 3ㄱㅐ"),
        ("abc한글123", "abcㅎㅏㄴㄱㅡㄹ123"),
        ("Hello, 세계!", "Hello, ㅅㅔㄱㅖ!"),
    ],
)
def test_여러_글자와_한글_ASCII_혼합(text, expected):
    assert to_keystrokes(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "hello", "1234", " \t\n", "!@#$%", "ㄱㅏ", "ㅎ", "日本語", "😀", "é"],
)
def test_한글_음절이_아닌_문자는_그대로_둔다(text):
    assert to_keystrokes(text) == text


def test_모든_완성형_음절이_2개에서_5개_낱자로_풀린다():
    jamo = set(map(chr, range(0x3131, 0x3164)))
    for code in range(0xAC00, 0xD7A4):
        keys = to_keystrokes(chr(code))
        assert 2 <= len(keys) <= 5, chr(code)
        assert set(keys) <= jamo, chr(code)


def test_두벌식_자판에_없는_겹낱자는_결과에_나오지_않는다():
    # ㅘ, ㄳ 같은 겹낱자는 자판에 키가 없으므로 결과에 나오면 안 된다.
    not_on_keyboard = set("ㄳㄵㄶㄺㄻㄼㄽㄾㄿㅀㅄㅘㅙㅚㅝㅞㅟㅢ")
    produced = set()
    for code in range(0xAC00, 0xD7A4):
        produced |= set(to_keystrokes(chr(code)))
    assert not (produced & not_on_keyboard)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("한글", True),
        ("abc가", True),
        ("ㄱ", True),
        ("ㅣ", True),
        ("힣", True),
        ("", False),
        ("abc 123", False),
        ("日本語", False),
    ],
)
def test_has_hangul(text, expected):
    assert has_hangul(text) is expected
