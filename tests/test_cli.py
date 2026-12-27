"""명령줄(CLI) 테스트. 가짜 백엔드를 주입해 실제 시뮬레이터 없이 돈다."""

from __future__ import annotations

import functools
import io
import os
import re
import threading
import time
from collections import namedtuple

import pytest
import yaml

from fakes import CounterApp, FakeBackend, UDID, make_el
from simap import flow as flowmod, loops as loopmod
from simap.cli import _selector_arg, build_parser, main
from simap.errors import SimapError

FAST = {"poll": 0.01, "settle": 0.0, "launch_settle": 0.0}
TAP_ADD = {"do": "tap", "target": {"id": "add-button"}}
# 첫 회차는 통과하고(횟수 1), 두 번째 회차부터 2번 스텝에서 실패하는 플로우
FAIL_ON_SECOND = [TAP_ADD, {"do": "expect_text", "target": {"id": "count-label"}, "equals": "횟수: 1"}]

Result = namedtuple("Result", "code out err")


class Cli:
    def __init__(self, ws, backend, capsys):
        self.ws = ws
        self.backend = backend
        self.capsys = capsys

    def __call__(self, *argv: str) -> Result:
        self.capsys.readouterr()
        try:
            code = main(["--dir", str(self.ws.root), *argv])
        except SystemExit as e:  # argparse가 직접 끝내는 경우(--help, 잘못된 인자)
            code = e.code
        captured = self.capsys.readouterr()
        return Result(code, captured.out, captured.err)

    def flow(self, name="f", steps=(TAP_ADD,), **doc):
        self.ws.save_flow(flowmod.flow_from_dict(name, {"steps": list(steps), **doc}))

    def loop(self, name: str) -> loopmod.Loop:
        return self.ws.loops()[name]

    def loops_yaml(self) -> dict:
        return yaml.safe_load(self.ws.loops_file.read_text(encoding="utf-8"))


@pytest.fixture
def backend():
    return CounterApp()


@pytest.fixture
def cli(ws, backend, monkeypatch, capsys):
    monkeypatch.setattr("simap.cli.MultiBackend", lambda: backend)
    monkeypatch.setattr(loopmod, "execute_run", functools.partial(loopmod.execute_run, runner_options=FAST))
    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # 비대화형
    return Cli(ws, backend, capsys)


def row(out: str, first_cell: str) -> str:
    """표 출력에서 첫 칸이 first_cell인 줄."""
    lines = [l for l in out.splitlines() if l.split("  ")[0].strip() == first_cell]
    assert len(lines) == 1, f"{first_cell!r} 줄이 {len(lines)}개:\n{out}"
    return lines[0]


# 1. 도움말과 버전 -----------------------------------------------------------

def test_인자_없이_실행하면_도움말을_찍고_0(cli, backend):
    r = cli()
    assert r.code == 0
    assert r.out.startswith("usage: simap")
    assert "웹 브라우저에서 탭·스와이프를 스크립트로 반복 실행합니다." in " ".join(r.out.split())
    for command in ("setup", "ui", "run", "loop", "start", "stop", "status"):
        assert re.search(rf"^\s+{command}\s", r.out, re.M), command
    assert r.err == ""
    assert backend.calls == []


def test_version은_패키지_버전을_찍고_0(cli):
    from simap import __version__

    r = cli("--version")
    assert r.code == 0
    assert r.out.strip() == f"simap {__version__}"


@pytest.mark.parametrize("argv", [[], ["--help"], ["-h"]])
def test_도움말에_내부_명령_exec가_보이지_않는다(cli, argv):
    r = cli(*argv)
    assert r.code == 0
    assert "loop" in r.out
    assert "_exec" not in r.out


def test_내부_명령_exec는_숨겨져_있어도_파서에는_있다():
    args = build_parser().parse_args(["_exec", "20260101-000000-abcd"])
    assert args.run_id == "20260101-000000-abcd"


def test_loop만_치면_loop_도움말을_찍고_0(cli):
    r = cli("loop")
    assert r.code == 0
    assert r.out.startswith("usage: simap loop")
    for action in ("add", "list", "show", "edit", "copy", "rm", "start", "stop", "status"):
        assert re.search(rf"^\s+{action}\s", r.out, re.M), action


def test_모르는_명령은_종료_코드_2(cli):
    r = cli("fly")
    assert r.code == 2
    assert "fly" in r.err


# 2. loop add --------------------------------------------------------------

def test_loop_add는_loops_yaml에_저장하고_규칙_문구와_start_안내를_찍는다(cli, ws):
    cli.flow()
    r = cli("loop", "add", "이름", "--flow", "f", "--times", "3", "--pause", "1")
    assert r.code == 0
    assert cli.loops_yaml() == {"loops": {"이름": {"flow": "f", "times": 3, "pause": 1.0}}}
    assert "'이름' 루프를 등록했습니다: f · 3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤" in r.out
    assert "simap start 이름" in r.out
    assert r.err == ""
    assert ws.loops_file == ws.root / "loops.yaml"


def test_같은_이름으로_다시_loop_add하면_1과_오류이고_기존_루프는_그대로다(cli):
    cli.flow()
    assert cli("loop", "add", "이름", "--flow", "f", "--times", "3").code == 0
    r = cli("loop", "add", "이름", "--flow", "f", "--times", "9")
    assert r.code == 1
    assert r.err.startswith("오류: ")
    assert "'이름' 루프가 이미 있습니다" in r.err
    assert "등록했습니다" not in r.out
    assert cli.loop("이름").times == 3


def test_없는_플로우로_loop_add하면_1과_지금_있는_플로우_목록(cli, ws):
    cli.flow("f")
    cli.flow("g")
    r = cli("loop", "add", "이름", "--flow", "ghost", "--times", "3")
    assert r.code == 1
    assert "오류: 'ghost' 플로우가 없습니다. 지금 있는 플로우: f, g" in r.err
    assert ws.loops() == {}
    assert not ws.loops_file.exists()


def test_규칙_없이_비대화형으로_loop_add하면_1과_예시가_든_안내(cli, ws):
    cli.flow()
    r = cli("loop", "add", "이름", "--flow", "f")
    assert r.code == 1
    assert "오류: " in r.err
    assert "--times" in r.err and "--until-visible" in r.err and "--max-minutes" in r.err
    assert "예: simap loop add 새로고침 --flow refresh --times 20 --pause 2" in r.err
    assert ws.loops() == {}


@pytest.mark.parametrize("argv", [
    ["loop", "add"],
    ["loop", "add", "이름", "--times", "3"],
    ["loop", "add", "--flow", "f", "--times", "3"],
])
def test_이름이나_플로우가_빠진_비대화형_loop_add는_1(cli, ws, argv):
    cli.flow()
    r = cli(*argv)
    assert r.code == 1
    assert "예: simap loop add" in r.err
    assert ws.loops() == {}


@pytest.mark.parametrize("name", ["../x", "a/b", ".숨김"])
def test_loop_add는_이상한_이름을_거부한다(cli, ws, name):
    cli.flow()
    r = cli("loop", "add", name, "--flow", "f", "--times", "3")
    assert r.code == 1
    assert "루프 이름" in r.err
    assert ws.loops() == {}


class _TTY(io.StringIO):
    def isatty(self):
        return True


def test_대화형_loop_add는_빠진_항목을_물어서_등록한다(cli, monkeypatch):
    cli.flow()
    # 플로우 번호(기본 1) / 반복 방식 1 / 4번 / 쉬는 시간 2초 / 이름(기본)
    monkeypatch.setattr("sys.stdin", _TTY("\n1\n4\n2\n\n"))
    r = cli("loop", "add")
    assert r.code == 0
    loop = cli.loop("f-반복")
    assert (loop.flow, loop.times, loop.pause) == ("f", 4, 2.0)
    assert "어떤 플로우를 반복할까요?" in r.out
    assert "1. f" in r.out
    assert "'f-반복' 루프를 등록했습니다: f · 4회 · 회차 사이 2초 쉬기 · 실패하면 멈춤" in r.out


# 3. 규칙 옵션 --------------------------------------------------------------

def test_until_visible과_times가_루프에_반영된다(cli):
    cli.flow()
    r = cli("loop", "add", "목표", "--flow", "f", "--until-visible", "id=goal-label", "--times", "50")
    assert r.code == 0
    loop = cli.loop("목표")
    assert loop.until == {"do": "wait_visible", "target": {"id": "goal-label"}}
    assert loop.times == 50
    assert cli.loops_yaml()["loops"]["목표"] == {"flow": "f", "times": 50, "until": {"visible": {"id": "goal-label"}}}
    assert "#goal-label 보일 때까지 · 최대 50회 · 실패하면 멈춤" in r.out


def test_until_gone은_라벨_셀렉터의_사라짐_조건이_된다(cli):
    cli.flow()
    r = cli("loop", "add", "로딩", "--flow", "f", "--until-gone", "라벨", "--times", "5")
    assert r.code == 0
    assert cli.loop("로딩").until == {"do": "wait_gone", "target": {"label": "라벨"}}
    assert cli.loops_yaml()["loops"]["로딩"]["until"] == {"gone": "라벨"}
    assert "“라벨” 사라질 때까지 · 최대 5회" in r.out


def test_max_minutes만으로도_루프를_등록할_수_있다(cli):
    cli.flow()
    r = cli("loop", "add", "시간", "--flow", "f", "--max-minutes", "2.5")
    assert r.code == 0
    loop = cli.loop("시간")
    assert (loop.max_minutes, loop.times, loop.until) == (2.5, None, None)
    assert "계속 반복 · 최대 2.5분 · 실패하면 멈춤" in r.out


def test_keep_going은_on_fail_continue가_된다(cli):
    cli.flow()
    r = cli("loop", "add", "계속", "--flow", "f", "--times", "3", "--keep-going")
    assert r.code == 0
    assert cli.loop("계속").on_fail == "continue"
    assert "3회 · 실패해도 계속" in r.out


def test_keep_going이_없으면_첫_실패에_멈추는_것이_기본이다(cli):
    cli.flow()
    cli("loop", "add", "기본", "--flow", "f", "--times", "3")
    loop = cli.loop("기본")
    assert (loop.on_fail, loop.pause, loop.device, loop.until, loop.max_minutes) == ("stop", 0.0, None, None, None)


def test_until_max_minutes_pause_device를_함께_주면_모두_반영된다(cli):
    cli.flow()
    r = cli("loop", "add", "전부", "--flow", "f", "--until-visible", "label=확인,nth=2", "--max-minutes", "10",
            "--pause", "0.5", "--device", "Fake Phone", "--keep-going")
    assert r.code == 0
    loop = cli.loop("전부")
    assert loop.until == {"do": "wait_visible", "target": {"label": "확인", "nth": 2}}
    assert (loop.max_minutes, loop.pause, loop.device, loop.on_fail, loop.times) == (10.0, 0.5, "Fake Phone", "continue", None)


@pytest.mark.parametrize("option", ["--until-visible", "--until-gone"])
def test_until만_주고_times와_max_minutes가_없으면_거부한다(cli, ws, option):
    cli.flow()
    r = cli("loop", "add", "끝없음", "--flow", "f", option, "id=goal-label")
    assert r.code == 1
    assert "조건이 끝내 충족되지 않으면 루프가 끝나지 않습니다" in r.err
    assert "최대 횟수나 최대 실행 시간을 함께 정하세요" in r.err
    assert ws.loops() == {}


@pytest.mark.parametrize("argv, fragment", [
    (["--times", "0"], "반복 횟수는 1에서 100000 사이의 정수"),
    (["--times", "3", "--pause", "-1"], "회차 사이 쉬는 시간"),
    (["--max-minutes", "0"], "최대 실행 시간"),
    (["--times", "3", "--until-visible", "color=red"], "알 수 없는 셀렉터 조건"),
])
def test_규칙_값이_잘못되면_1과_오류이고_저장하지_않는다(cli, ws, argv, fragment):
    cli.flow()
    r = cli("loop", "add", "이름", "--flow", "f", *argv)
    assert r.code == 1
    assert fragment in r.err
    assert ws.loops() == {}


# 4. loop list / show / edit / copy / rm -----------------------------------

@pytest.mark.parametrize("argv", [["loop", "list"], ["ls"], ["status"], ["loop", "status"]])
def test_루프가_없을_때_목록은_등록_방법을_안내한다(cli, argv):
    r = cli(*argv)
    assert r.code == 0
    assert r.out.strip() == "등록된 루프가 없습니다. `simap loop add`로 등록하세요"


@pytest.mark.parametrize("argv", [["loop", "list"], ["ls"]])
def test_루프_목록은_이름_플로우_규칙_상태를_보여_준다(cli, argv):
    cli.flow("f")
    cli.flow("새로고침")
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--pause", "1")
    cli("loop", "add", "저녁 루프", "--flow", "새로고침", "--until-visible", "id=goal-label", "--times", "50")
    r = cli(*argv)
    assert r.code == 0
    lines = r.out.splitlines()
    assert lines[0].split() == ["루프", "플로우", "규칙", "상태"]
    assert set(lines[1]) == {"-", " "}
    assert len(lines) == 4
    a = row(r.out, "아침")
    assert re.split(r"\s{2,}", a) == ["아침", "f", "3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤", "실행한 적 없음"]
    b = row(r.out, "저녁 루프")
    assert re.split(r"\s{2,}", b) == ["저녁 루프", "새로고침", "#goal-label 보일 때까지 · 최대 50회 · 실패하면 멈춤", "실행한 적 없음"]


def test_루프_목록의_상태는_마지막_실행_결과와_진행을_보여_준다(cli):
    cli.flow("f")
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    cli("loop", "add", "성공", "--flow", "f", "--times", "3")
    cli("loop", "add", "실패", "--flow", "bad", "--times", "5")
    assert cli("start", "실패").code == 1  # 1회차 성공, 2회차 실패
    assert cli("start", "성공").code == 0
    out = cli("loop", "list").out
    assert re.search(r"완료 3/3회 · \d+초 전$", row(out, "성공"))
    assert re.search(r"실패 2/5회 \(실패 1\) · \d+초 전$", row(out, "실패"))


def test_loop_show는_설정을_보여_준다(cli):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--pause", "1", "--device", "Fake Phone")
    r = cli("loop", "show", "아침")
    assert r.code == 0
    assert r.out.splitlines() == [
        "아침",
        "  플로우: f",
        "  기기: Fake Phone",
        "  규칙: 3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤",
        "  반복 횟수: 3",
        "  종료 조건: 없음",
        "  최대 실행 시간: 정하지 않음",
        "  회차 사이 쉬기: 1초",
        "  회차가 실패하면: 멈춤",
        "  예약: 없음",
    ]


def test_loop_show는_기기를_안_정했으면_켜져_있는_기기라고_하고_최근_실행과_실패를_보여_준다(cli):
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    cli("loop", "add", "실패", "--flow", "bad", "--times", "5")
    cli("start", "실패")
    r = cli("loop", "show", "실패")
    assert r.code == 0
    assert "  기기: 켜져 있는 기기" in r.out
    assert "  최근 실행" in r.out
    assert re.search(r"^\s+\d\d-\d\d \d\d:\d\d  실패  2/5회 \(실패 1\)  2번 스텝", r.out, re.M)
    assert "2회차 2번 스텝 '글자 확인 #count-label = “횟수: 1”': 화면의 글자는 “횟수: 2”입니다" in r.out


def test_loop_edit는_준_옵션만_바꾸고_나머지는_유지한다(cli):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--pause", "1", "--keep-going",
        "--until-visible", "id=goal-label", "--device", "Fake Phone")
    before = cli.loop("아침")
    r = cli("loop", "edit", "아침", "--times", "50")
    assert r.code == 0
    after = cli.loop("아침")
    assert after.times == 50
    assert after == loopmod.Loop(**{**before.__dict__, "times": 50})
    assert (after.pause, after.on_fail, after.device) == (1.0, "continue", "Fake Phone")
    assert after.until == {"do": "wait_visible", "target": {"id": "goal-label"}}
    assert "'아침' 루프를 고쳤습니다: f · #goal-label 보일 때까지 · 최대 50회 · 회차 사이 1초 쉬기 · 실패해도 계속" in r.out


def test_loop_edit로_플로우_쉬는_시간_실패_정책_조건을_바꾼다(cli):
    cli.flow("f")
    cli.flow("g")
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--pause", "1", "--keep-going",
        "--until-visible", "id=goal-label")
    assert cli("loop", "edit", "아침", "--flow", "g").code == 0
    assert cli.loop("아침").flow == "g"
    assert cli("loop", "edit", "아침", "--pause", "0").code == 0
    assert cli.loop("아침").pause == 0.0
    assert cli("loop", "edit", "아침", "--stop-on-fail").code == 0
    assert cli.loop("아침").on_fail == "stop"
    assert cli("loop", "edit", "아침", "--until-gone", "로딩").code == 0
    assert cli.loop("아침").until == {"do": "wait_gone", "target": {"label": "로딩"}}
    assert cli("loop", "edit", "아침", "--no-until").code == 0
    loop = cli.loop("아침")
    assert (loop.until, loop.times, loop.flow) == (None, 3, "g")


def test_옵션_없는_loop_edit는_안내를_찍고_1이며_아무것도_바꾸지_않는다(cli, ws):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    text = ws.loops_file.read_text(encoding="utf-8")
    r = cli("loop", "edit", "아침")
    assert r.code == 1
    assert "바꿀 항목을 옵션으로 주세요. 예: simap loop edit 이름 --times 50" in r.out
    assert "고쳤습니다" not in r.out
    assert ws.loops_file.read_text(encoding="utf-8") == text


def test_loop_edit가_규칙을_깨뜨리면_거부하고_원래_설정을_지킨다(cli):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    assert cli("loop", "edit", "아침", "--flow", "ghost").code == 1
    assert cli("loop", "edit", "아침", "--times", "0").code == 1
    loop = cli.loop("아침")
    assert (loop.flow, loop.times) == ("f", 3)


def test_loop_copy는_같은_설정의_새_루프를_만든다(cli):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--pause", "1", "--keep-going")
    r = cli("loop", "copy", "아침", "저녁")
    assert r.code == 0
    assert "'아침' 루프를 복제해 '저녁' 루프를 만들었습니다" in r.out
    src, new = cli.loop("아침"), cli.loop("저녁")
    assert new == loopmod.Loop(**{**src.__dict__, "name": "저녁"})


def test_loop_copy는_이름이_겹치거나_잘못되면_1(cli, ws):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    r = cli("loop", "copy", "아침", "아침")
    assert r.code == 1
    assert "'아침' 루프가 이미 있습니다" in r.err
    r = cli("loop", "copy", "아침", "../x")
    assert r.code == 1
    assert "루프 이름" in r.err
    assert list(ws.loops()) == ["아침"]


def test_loop_rm은_루프를_지운다(cli, ws):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    cli("loop", "add", "저녁", "--flow", "f", "--times", "3")
    r = cli("loop", "rm", "아침")
    assert r.code == 0
    assert "'아침' 루프를 지웠습니다" in r.out
    assert list(ws.loops()) == ["저녁"]
    again = cli("loop", "rm", "아침")
    assert again.code == 1
    assert "'아침' 루프가 없습니다" in again.err


# 5. start -----------------------------------------------------------------

def test_start는_포그라운드로_돌고_회차별_줄과_완료_요약을_찍고_0(cli, backend):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    r = cli("start", "카운터")
    assert r.code == 0
    lines = r.out.splitlines()
    assert lines[0] == "▶ 시작: f · 3회 · 실패하면 멈춤"
    for n, line in zip((1, 2, 3), lines[1:4]):
        assert re.fullmatch(rf"  {n}/3회차  ✓ \d+(\.\d+)?초", line), line
    assert lines[4] == "■ 완료: 3회를 모두 돌았습니다"
    assert lines[5] == "  3회 실행 · 성공 3 · 실패 0"
    assert len(lines) == 6
    assert r.err == ""
    assert backend.count == 3
    assert len(backend.taps()) == 3


def test_start_v는_스텝마다_한_줄씩_찍는다(cli):
    cli.flow("f", [TAP_ADD, {"do": "tap", "target": {"label": "초기화"}}])
    cli("loop", "add", "카운터", "--flow", "f", "--times", "2")
    r = cli("start", "카운터", "-v")
    assert r.code == 0
    assert len(re.findall(r"^      ✓ 누르기 #add-button \(\d+(\.\d+)?초\)$", r.out, re.M)) == 2
    assert len(re.findall(r"^      ✓ 누르기 “초기화” \(\d+(\.\d+)?초\)$", r.out, re.M)) == 2
    assert len(re.findall(r"^    ✓ 회차 완료 \(\d+(\.\d+)?초\)$", r.out, re.M)) == 2


def test_until_조건이_충족되면_start가_0으로_끝난다(cli, backend):
    cli.flow()
    cli("loop", "add", "목표", "--flow", "f", "--until-visible", "id=goal-label", "--times", "50")
    r = cli("start", "목표")
    assert r.code == 0
    assert "  5/50회차" in r.out
    assert "6/50회차" not in r.out
    assert "■ 완료: 조건 충족: #goal-label 보일 때까지" in r.out
    assert "  5회 실행 · 성공 5 · 실패 0" in r.out
    assert backend.count == 5


def test_횟수를_다_돌아도_조건이_안_되면_조건_미충족이고_1(cli, backend):
    cli.flow()
    cli("loop", "add", "목표", "--flow", "f", "--until-visible", "id=goal-label", "--times", "2")
    r = cli("start", "목표")
    assert r.code == 1
    assert "✗ 조건 미충족: 2회를 다 돌았지만 조건이 충족되지 않았습니다" in r.out
    assert backend.count == 2


def test_실패하는_루프는_1이고_실패한_스텝_번호_라벨_오류를_찍는다(cli, ws, backend):
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    cli("loop", "add", "실패", "--flow", "bad", "--times", "5")
    r = cli("start", "실패")
    assert r.code == 1
    assert re.search(r"^  1/5회차  ✓ ", r.out, re.M)
    assert "  2/5회차  ✗ 2번 스텝 '글자 확인 #count-label = “횟수: 1”' 실패" in r.out
    assert "      화면의 글자는 “횟수: 2”입니다 (0.03초 기다림)" in r.out
    assert "      스크린샷: fail-0002.png" in r.out
    assert "✗ 실패: 2번 스텝 '글자 확인 #count-label = “횟수: 1”' 실패: 화면의 글자는 “횟수: 2”입니다" in r.out
    assert "  2회 실행 · 성공 1 · 실패 1" in r.out
    assert "3/5회차" not in r.out  # 첫 실패에 멈춘다
    run = ws.latest_run("실패")
    assert f"  기록: {ws.run_dir(run['run_id'])}" in r.out
    assert (ws.run_dir(run["run_id"]) / "fail-0002.png").is_file()
    assert backend.count == 2


def test_요소가_사라져_실패하면_어떤_요소가_없는지_알려_준다(cli, backend):
    backend.break_after = 2
    cli.flow("f", [TAP_ADD], timeout=0.03)
    cli("loop", "add", "카운터", "--flow", "f", "--times", "5")
    r = cli("start", "카운터")
    assert r.code == 1
    assert "  3/5회차  ✗ 1번 스텝 '누르기 #add-button' 실패" in r.out
    assert "#add-button 요소가 화면에 없습니다" in r.out
    assert "  3회 실행 · 성공 2 · 실패 1" in r.out


def test_keep_going_루프는_실패해도_끝까지_돌지만_종료_코드는_1(cli, backend):
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    cli("loop", "add", "계속", "--flow", "bad", "--times", "3", "--keep-going")
    r = cli("start", "계속")
    assert "  3회 실행 · 성공 1 · 실패 2" in r.out
    assert "3/3회차" in r.out
    assert backend.count == 3
    assert r.code == 1


def test_loop_start와_최상위_start는_같은_동작이다(cli, backend):
    parser = build_parser()
    top = parser.parse_args(["start", "카운터", "-v", "-b"])
    sub = parser.parse_args(["loop", "start", "카운터", "-v", "-b"])
    assert top.fn is sub.fn
    assert (top.name, top.verbose, top.background) == (sub.name, sub.verbose, sub.background) == ("카운터", True, True)

    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "2")
    a = cli("start", "카운터")
    b = cli("loop", "start", "카운터")
    seconds = re.compile(r"\d+(\.\d+)?초")
    assert a.code == b.code == 0
    assert seconds.sub("N초", a.out) == seconds.sub("N초", b.out)
    assert "■ 완료: 2회를 모두 돌았습니다" in b.out
    assert backend.count == 4


@pytest.mark.parametrize("command", ["stop", "status"])
def test_loop_stop_status도_최상위_명령과_같은_함수다(command):
    parser = build_parser()
    assert parser.parse_args([command, "x"]).fn is parser.parse_args(["loop", command, "x"]).fn


def test_기기에서_다른_실행이_도는_중이면_start는_1이고_아무것도_하지_않는다(cli, ws, backend):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "2")
    lock = loopmod.DeviceLock(UDID, "먼저 온 루프")
    lock.acquire()
    try:
        r = cli("start", "카운터")
    finally:
        lock.release()
    assert r.code == 1
    assert "오류: Fake Phone에는 이미 실행 중인 것이 있습니다: '먼저 온 루프'" in r.err
    assert backend.taps() == []
    assert ws.runs() == []


def test_켜진_기기가_없으면_start는_1과_안내(cli, backend):
    backend.device_list[0]["booted"] = False
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "2")
    r = cli("start", "카운터")
    assert r.code == 1
    assert "켜져 있는 기기가 없습니다" in r.err
    assert backend.taps() == []


def test_스텝이_없는_플로우는_start가_1(cli):
    cli.flow("빈것", [])
    cli("loop", "add", "카운터", "--flow", "빈것", "--times", "2")
    r = cli("start", "카운터")
    assert r.code == 1
    assert "오류: '빈것' 플로우에 스텝이 없습니다" in r.err


@pytest.fixture
def spawned(ws, backend, monkeypatch):
    """spawn_run을 스레드에서 execute_run을 부르는 가짜로 바꾼다."""
    threads: list[threading.Thread] = []
    real_execute = loopmod.execute_run

    def fake_spawn(ws_, run_id):
        t = threading.Thread(target=real_execute, args=(ws_, run_id, backend),
                             kwargs={"runner_options": FAST}, daemon=True)
        threads.append(t)
        t.start()
        return os.getpid()

    monkeypatch.setattr(loopmod, "spawn_run", fake_spawn)
    yield threads
    if ws.runs_dir.exists():
        for d in ws.runs_dir.iterdir():
            (d / "stop").write_text("now", encoding="utf-8")
    for t in threads:
        t.join(3)


def wait_status(ws, name, predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while True:
        run = ws.latest_run(name)
        if run and predicate(run):
            return run
        assert time.monotonic() < end, f"기대한 상태가 되지 않음: {run}"
        time.sleep(0.01)


def test_start_b는_백그라운드로_시작하고_status와_stop_방법을_안내한다(cli, ws, spawned, backend):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    r = cli("start", "카운터", "-b")
    assert r.code == 0
    assert "'카운터' 루프를 백그라운드에서 시작했습니다 (Fake Phone)" in r.out
    assert "simap status 카운터" in r.out and "simap stop 카운터" in r.out
    assert "회차" not in r.out  # 진행 상황은 찍지 않는다
    run = wait_status(ws, "카운터", lambda s: s["status"] not in loopmod.ACTIVE)
    assert (run["status"], run["iteration"]) == ("done", 3)
    assert backend.count == 3


# 6. run -------------------------------------------------------------------

def test_run_times_2는_루프_등록_없이_2회_실행한다(cli, ws, backend):
    cli.flow()
    r = cli("run", "f", "--times", "2")
    assert r.code == 0
    assert r.out.splitlines()[0] == "▶ 시작: f · 2회 · 실패하면 멈춤"
    assert "  2/2회차" in r.out
    assert "■ 완료: 2회를 모두 돌았습니다" in r.out
    assert "  2회 실행 · 성공 2 · 실패 0" in r.out
    assert backend.count == 2
    assert ws.loops() == {}
    assert not ws.loops_file.exists()
    assert ws.runs()[0]["loop"] is None


def test_run은_옵션이_없으면_1회_실행한다(cli, ws, backend):
    cli.flow()
    r = cli("run", "f")
    assert r.code == 0
    assert "▶ 시작: f · 1회 · 실패하면 멈춤" in r.out
    assert "  1회 실행 · 성공 1 · 실패 0" in r.out
    assert backend.count == 1
    assert ws.loops() == {}


def test_run_save_as는_실행하면서_루프로도_저장한다(cli, ws, backend):
    cli.flow()
    r = cli("run", "f", "--times", "2", "--pause", "0.01", "--save-as", "저장")
    assert r.code == 0
    assert "'저장' 루프로 저장했습니다" in r.out
    assert "simap start 저장" in r.out
    loop = cli.loop("저장")
    assert (loop.flow, loop.times, loop.pause, loop.on_fail) == ("f", 2, 0.01, "stop")
    assert backend.count == 2
    assert ws.latest_run("저장")["status"] == "done"
    # 저장한 루프는 그대로 다시 시작할 수 있다
    assert cli("start", "저장").code == 0
    assert backend.count == 4


def test_run_save_as는_이름이_겹치면_1이고_실행하지_않는다(cli, backend):
    cli.flow()
    cli("loop", "add", "저장", "--flow", "f", "--times", "9")
    r = cli("run", "f", "--times", "2", "--save-as", "저장")
    assert r.code == 1
    assert "'저장' 루프가 이미 있습니다" in r.err
    assert cli.loop("저장").times == 9
    assert backend.taps() == []


def test_run에_until_옵션을_쓸_수_있다(cli, backend):
    cli.flow()
    r = cli("run", "f", "--until-visible", "id=goal-label", "--times", "50")
    assert r.code == 0
    assert "■ 완료: 조건 충족: #goal-label 보일 때까지" in r.out
    assert backend.count == 5


def test_run이_실패하면_1과_실패한_스텝(cli):
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    r = cli("run", "bad", "--times", "3")
    assert r.code == 1
    assert "✗ 2번 스텝 '글자 확인 #count-label = “횟수: 1”' 실패" in r.out


def test_run에_없는_플로우를_주면_1과_플로우_목록(cli, backend):
    cli.flow()
    r = cli("run", "ghost")
    assert r.code == 1
    assert "오류: 'ghost' 플로우가 없습니다. 지금 있는 플로우: f" in r.err
    assert backend.calls == []


def test_run은_YAML_파일_경로도_받는다(cli, tmp_path, backend):
    path = tmp_path / "elsewhere.yaml"
    path.write_text("steps:\n- tap: {id: add-button}\n- tap: 더하기\n", encoding="utf-8")
    r = cli("run", str(path))
    assert r.code == 0
    assert "▶ 시작: elsewhere · 1회 · 실패하면 멈춤" in r.out
    assert backend.count == 2


# 7. status / stop / 없는 루프 -----------------------------------------------

def test_status는_실행한_적_없는_루프를_그렇게_알려_준다(cli):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    r = cli("status", "카운터")
    assert r.code == 0
    assert r.out.strip() == "'카운터' 루프는 아직 실행한 적이 없습니다"


def test_status는_마지막_실행의_결과와_진행과_기기를_보여_준다(cli):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    cli("start", "카운터")
    r = cli("status", "카운터")
    assert r.code == 0
    assert r.out.splitlines() == ["카운터: 완료 · 3/3회 · Fake Phone", "  3회를 모두 돌았습니다"]


def test_status는_실패한_실행의_실패_내역과_기록_위치를_보여_준다(cli, ws):
    cli.flow("bad", FAIL_ON_SECOND, timeout=0.03)
    cli("loop", "add", "실패", "--flow", "bad", "--times", "5")
    cli("start", "실패")
    r = cli("loop", "status", "실패")
    assert r.code == 0
    assert r.out.splitlines()[0] == "실패: 실패 · 2/5회 (실패 1) · Fake Phone"
    assert "  ✗ 2회차 2번 스텝 '글자 확인 #count-label = “횟수: 1”': 화면의 글자는 “횟수: 2”입니다" in r.out
    assert f"  기록: {ws.run_dir(ws.latest_run('실패')['run_id'])}" in r.out


def test_이름_없는_status는_루프_목록이다(cli):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    assert cli("status").out == cli("loop", "list").out
    assert "카운터" in cli("status").out


@pytest.mark.parametrize("argv", [["stop", "카운터"], ["loop", "stop", "카운터"], ["stop", "카운터", "--now"]])
def test_stop은_실행_중이_아니면_그렇게_안내하고_0(cli, argv):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "3")
    r = cli(*argv)
    assert r.code == 0
    assert r.out.strip() == "'카운터' 루프는 지금 실행 중이 아닙니다"


def test_stop은_이미_끝난_실행에도_실행_중이_아니라고_안내한다(cli):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "1")
    cli("start", "카운터")
    r = cli("stop", "카운터")
    assert r.code == 0
    assert r.out.strip() == "'카운터' 루프는 지금 실행 중이 아닙니다"


def test_stop_now는_도는_루프를_바로_멈춘다(cli, ws, spawned, backend):
    cli.flow("f", [TAP_ADD, {"do": "sleep", "seconds": 30}])
    cli("loop", "add", "카운터", "--flow", "f", "--times", "5")
    assert cli("start", "카운터", "-b").code == 0
    wait_status(ws, "카운터", lambda s: s["status"] == "running" and s["step_label"] == "30초 쉬기")
    status = cli("status", "카운터")
    assert status.out.splitlines()[0] == "카운터: 실행 중 · 1/5회 · Fake Phone"
    assert "  지금: 2/2 30초 쉬기" in status.out
    assert re.search(r"실행 중 1/5회$", row(cli("ls").out, "카운터"))
    assert cli("loop", "rm", "카운터").code == 1  # 도는 루프는 지울 수 없다
    r = cli("stop", "카운터", "--now")
    assert r.code == 0
    assert "지금 멈추는 중…" in r.out
    assert "멈췄습니다: 1/5회" in r.out
    assert ws.latest_run("카운터")["status"] == "stopped"
    assert cli("status", "카운터").out.splitlines()[0] == "카운터: 중단함 · 1/5회 · Fake Phone"
    assert backend.count == 1


def test_stop은_기본으로_이번_회차가_끝난_뒤_멈춘다(cli, ws, spawned, backend):
    cli.flow()
    cli("loop", "add", "카운터", "--flow", "f", "--times", "5", "--pause", "30")
    cli("start", "카운터", "-b")
    wait_status(ws, "카운터", lambda s: s["ok"] == 1)
    r = cli("stop", "카운터")
    assert r.code == 0
    assert "이번 회차가 끝나면 멈춥니다" in r.out
    assert "--now" in r.out
    assert "멈췄습니다: 1/5회" in r.out
    assert backend.count == 1


@pytest.mark.parametrize("argv", [
    ["start", "ghost"], ["loop", "start", "ghost"], ["stop", "ghost"], ["status", "ghost"],
    ["loop", "show", "ghost"], ["loop", "edit", "ghost", "--times", "2"], ["loop", "copy", "ghost", "새것"],
])
def test_없는_루프_이름은_1과_등록된_루프_목록을_알려_준다(cli, argv, backend):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    cli("loop", "add", "저녁", "--flow", "f", "--times", "3")
    r = cli(*argv)
    assert r.code == 1
    assert r.err.strip() == "오류: 'ghost' 루프가 없습니다. 등록된 루프: 아침, 저녁"
    assert backend.taps() == []


def test_루프가_하나도_없을_때_없는_루프_오류는_없음이라고_알려_준다(cli):
    r = cli("start", "ghost")
    assert r.code == 1
    assert r.err.strip() == "오류: 'ghost' 루프가 없습니다. 등록된 루프: 없음"


# 8. flow / devices / tree / install ---------------------------------------

def test_flow_list는_플로우가_없으면_만드는_방법을_안내한다(cli):
    r = cli("flow", "list")
    assert r.code == 0
    assert r.out.strip() == "플로우가 없습니다. `simap ui`나 `simap record 이름`으로 만드세요"


def test_flow_list는_이름_스텝_수_앱을_보여_준다(cli, ws):
    cli.flow("counter", [{"do": "launch"}, TAP_ADD, TAP_ADD], app="dev.fake.app")
    cli.flow("새로고침", [{"do": "swipe", "direction": "down", "seconds": 0.4}])
    (ws.flows_dir / "깨짐.yaml").write_text("steps:\n- fly: 1\n", encoding="utf-8")
    r = cli("flow", "list")
    assert r.code == 0
    assert r.out.splitlines()[0].split() == ["플로우", "스텝", "앱"]
    assert re.split(r"\s{2,}", row(r.out, "counter")) == ["counter", "3", "dev.fake.app"]
    assert re.split(r"\s{2,}", row(r.out, "새로고침")) == ["새로고침", "1"]
    broken = row(r.out, "깨짐")
    assert "오류" in broken and "알 수 없는 동작 'fly'" in broken


def test_flow_show는_스텝을_번호와_한국어_라벨로_보여_준다(cli):
    cli.flow("counter", [{"do": "launch"}, TAP_ADD, {"do": "tap", "target": {"label": "더하기"}},
                         {"do": "expect_text", "target": {"id": "count-label"}, "equals": "횟수: 2"}],
             app="dev.fake.app")
    r = cli("flow", "show", "counter")
    assert r.code == 0
    assert r.out.splitlines() == [
        "counter · dev.fake.app",
        "   1. 앱 실행",
        "   2. 누르기 #add-button",
        "   3. 누르기 “더하기”",
        "   4. 글자 확인 #count-label = “횟수: 2”",
    ]


def test_flow_show에_없는_플로우는_1(cli):
    cli.flow()
    r = cli("flow", "show", "ghost")
    assert r.code == 1
    assert "오류: 'ghost' 플로우가 없습니다. 지금 있는 플로우: f" in r.err


def test_flow_rm은_파일을_지운다(cli, ws):
    cli.flow("f")
    cli.flow("g")
    r = cli("flow", "rm", "f")
    assert r.code == 0
    assert "'f' 플로우를 지웠습니다" in r.out
    assert ws.flow_names() == ["g"]
    again = cli("flow", "rm", "f")
    assert again.code == 1
    assert "'f' 플로우가 없습니다" in again.err


def test_flow_rm은_루프가_쓰는_플로우를_지우지_않는다(cli, ws):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3")
    r = cli("flow", "rm", "f")
    assert r.code == 1
    assert "오류: 'f' 플로우를 쓰는 루프가 있어 지울 수 없습니다: 아침" in r.err
    assert ws.flow_names() == ["f"]


def test_flow는_동작_없이_쓸_수_없다(cli):
    assert cli("flow").code == 2


def test_devices는_켜진_기기를_먼저_표시와_함께_보여_준다(cli):
    r = cli("devices")
    assert r.code == 0
    lines = r.out.splitlines()
    assert lines[0].split() == ["켜짐", "이름", "OS", "UDID"]
    assert re.split(r"\s{2,}", lines[2]) == ["●", "Fake Phone", "iOS 27.0", UDID]
    assert re.split(r"\s{2,}", lines[3].strip()) == ["Fake Phone 2", "iOS 27.0", "FAKE-0002"]
    assert "●" not in lines[3]
    assert len(lines) == 4


def test_tree는_화면의_요소와_추천_셀렉터를_보여_준다(cli):
    r = cli("tree")
    assert r.code == 0
    lines = r.out.splitlines()
    assert lines[0].split() == ["번호", "종류", "글자", "셀렉터"]
    cells = [re.split(r"\s{2,}", l) for l in lines[2:]]
    assert cells == [
        ["1", "StaticText", "횟수: 0", "#count-label"],
        ["2", "Button", "더하기", "#add-button"],
        ["3", "Button", "초기화", "#reset-button"],
        ["4", "Button", "확인", "#confirm-left"],
        ["5", "Button", "확인", "#confirm-right"],
    ]


class TestTreeWithoutIds:
    @pytest.fixture
    def backend(self):
        return FakeBackend([make_el("확인", x=10, y=10), make_el("확인", x=10, y=100), make_el("하나뿐", x=10, y=200)])

    def test_tree는_id가_없는_같은_라벨_요소를_순번_셀렉터로_구분한다(self, cli):
        out = cli("tree").out
        assert "“확인” Button 1번째" in out
        assert "“확인” Button 2번째" in out
        assert re.split(r"\s{2,}", row(out, "3")) == ["3", "Button", "하나뿐", "“하나뿐”"]


def test_tree에_없는_기기를_주면_1(cli):
    r = cli("tree", "--device", "없는 폰")
    assert r.code == 1
    assert "오류: '없는 폰' 기기가 없습니다" in r.err


def test_install은_백엔드에_설치를_맡기고_번들_ID를_알려_준다(cli, backend):
    r = cli("install", "/tmp/Demo.app")
    assert r.code == 0
    assert backend.calls == [("install", UDID, "/tmp/Demo.app")]
    assert r.out.strip() == "Fake Phone에 설치했습니다: dev.fake.app"


def test_install_launch는_설치한_앱을_바로_실행한다(cli, backend):
    r = cli("install", "/tmp/Demo.app", "--launch")
    assert r.code == 0
    assert backend.calls == [("install", UDID, "/tmp/Demo.app"), ("launch", UDID, "dev.fake.app")]
    assert "앱을 실행했습니다" in r.out


def test_install_device로_기기를_고른다(cli, backend):
    r = cli("install", "/tmp/Demo.app", "--device", "FAKE-0002")
    assert r.code == 0
    assert backend.calls == [("install", "FAKE-0002", "/tmp/Demo.app")]
    assert "Fake Phone 2에 설치했습니다" in r.out


def test_apps와_boot(cli, backend):
    r = cli("apps")
    assert r.code == 0
    assert re.split(r"\s{2,}", row(r.out, "Fake")) == ["Fake", "dev.fake.app"]
    r = cli("boot", "Fake Phone 2")
    assert r.code == 0
    assert ("boot", "FAKE-0002") in backend.calls
    assert r.out.strip() == "Fake Phone 2 (iOS 27.0) 켜짐"
    r = cli("shutdown", "Fake Phone 2")
    assert r.code == 0 and r.out.strip() == "Fake Phone 2 (iOS 27.0) 꺼짐"
    assert ("shutdown", "FAKE-0002") in backend.calls
    r = cli("shutdown", "Fake Phone 2")
    assert r.code == 0 and "이미 꺼져 있음" in r.out
    assert backend.calls.count(("shutdown", "FAKE-0002")) == 1


# 9. _selector_arg ---------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("더하기", {"label": "더하기"}),
    ("목표 달성", {"label": "목표 달성"}),
    ("id=add-button", {"id": "add-button"}),
    ("label=확인,nth=2", {"label": "확인", "nth": 2}),
    ("label=확인,type=Button", {"label": "확인", "type": "Button"}),
    ("id = add-button , label = 더하기", {"id": "add-button", "label": "더하기"}),
])
def test_selector_arg는_명령줄_셀렉터를_조건_묶음으로_바꾼다(text, expected):
    assert _selector_arg(text) == expected


def test_selector_arg의_nth는_정수다():
    nth = _selector_arg("label=확인,nth=2")["nth"]
    assert nth == 2 and type(nth) is int


@pytest.mark.parametrize("text", ["color=red", "nth=2", "id=", "label=확인,nth=0", "label=확인,nth=둘", " "])
def test_selector_arg는_쓸_수_없는_셀렉터를_거부한다(text):
    with pytest.raises(SimapError):
        _selector_arg(text)


# 예약 ------------------------------------------------------------------

def test_loop_add에_예약을_붙이면_다음_실행과_스케줄러_안내가_나온다(cli):
    cli.flow()
    r = cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--daily", "09:00")
    assert r.code == 0
    assert "예약: 매일 09:00 (다음 실행" in r.out
    assert "`simap ui`나 `simap scheduler`가 켜져 있는 동안에만" in r.out
    assert "시작: simap start" not in r.out
    show = cli("loop", "show", "아침").out
    assert "  예약: 매일 09:00 (다음 실행" in show
    assert "예약" in cli("ls").out.splitlines()[0]


def test_loop_edit로_예약을_바꾸고_없앤다(cli):
    cli.flow()
    cli("loop", "add", "아침", "--flow", "f", "--times", "3", "--daily", "09:00")
    assert "30분마다" in cli("loop", "edit", "아침", "--every-minutes", "30").out + cli("loop", "show", "아침").out
    assert cli("loop", "edit", "아침", "--no-schedule").code == 0
    assert "  예약: 없음" in cli("loop", "show", "아침").out
    assert "예약" not in cli("ls").out.splitlines()[0], "예약이 하나도 없으면 예약 열을 그리지 않는다"


def test_예약_옵션은_하나만_쓸_수_있고_지난_시각은_거부한다(cli):
    cli.flow()
    r = cli("loop", "add", "둘", "--flow", "f", "--times", "1", "--daily", "09:00", "--every-minutes", "5")
    assert r.code == 1 and "하나만" in r.err
    r = cli("loop", "add", "과거", "--flow", "f", "--times", "1", "--at", "2020-01-01 09:00")
    assert r.code == 1 and "이미 지났습니다" in r.err
    r = cli("run", "f", "--daily", "09:00")
    assert r.code == 2, "바로 실행에는 예약 옵션이 없다"
