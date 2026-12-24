"""실제 시뮬레이터 + 데모 앱으로 확인하는 시나리오 (명령줄).

시나리오 번호는 docs/test-scenarios.md와 같다.
"""

from __future__ import annotations

import time

from simhelp import BUNDLE, DEMO_APP, label_of

ADD_ONCE = "- tap: {id: add-button}\n"


def test_S01_앱을_설치하고_실행하면_화면_요소가_읽힌다(cli, backend, udid, shoot):
    r = cli("install", str(DEMO_APP), "--launch")
    assert r.returncode == 0, r.stderr
    assert BUNDLE in r.stdout
    time.sleep(2)
    tree = cli("tree")
    assert "#add-button" in tree.stdout and "더하기" in tree.stdout
    shoot("s01-installed")


def test_S02_탭_스텝을_순서대로_실행하고_결과_글자를_확인한다(cli, backend, fresh_app, shoot):
    cli.flow("three", "- launch\n" + ADD_ONCE * 3 + "- expect_text: {id: count-label, equals: '횟수: 3'}\n")
    r = cli("run", "three", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "완료" in r.stdout
    assert label_of(backend, fresh_app, "count-label") == "횟수: 3"
    shoot("s02-tap-three")


def test_S03_스와이프로_목록을_넘기면_첫_항목이_화면에서_사라진다(cli, backend, fresh_app, shoot):
    cli.flow(
        "scroll",
        "- launch\n- tap: 목록\n- wait_visible: {id: row-1}\n- swipe: up\n- swipe: up\n- wait_gone: {id: row-1}\n",
    )
    shoot("s03-before")
    r = cli("run", "scroll", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "위로 스와이프" in r.stdout
    shoot("s03-after-swipe")


def test_S04_한글과_영문을_입력하고_저장된_글자를_확인한다(cli, backend, fresh_app, shoot):
    cli.flow(
        "typing",
        "- launch\n- tap: 입력\n- tap: {id: name-field}\n- type: 홍길동 Test 7\n- tap: {id: save-button}\n"
        "- expect_text: {id: saved-label, equals: '저장됨: 홍길동 Test 7'}\n",
    )
    r = cli("run", "typing", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    shoot("s04-typed")


def test_S05_팝업이_뜨면_닫고_사라진_것을_확인한다(cli, backend, fresh_app, shoot):
    cli.flow(
        "popup",
        "- launch\n- tap: {id: alert-button}\n- wait_visible: 닫기\n- screenshot: popup\n- tap: 닫기\n- wait_gone: 닫기\n",
    )
    r = cli("run", "popup", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    run = cli.latest_run()
    assert list(run["dir"].glob("shot-*popup.png")), "screenshot 스텝이 파일을 남겨야 한다"


def test_S06_같은_라벨이_둘이면_아무것도_누르지_않고_실패한다(cli, backend, fresh_app):
    cli.flow("ambiguous", "- tap: {label: 확인, timeout: 2}\n", app=None)
    r = cli("run", "ambiguous")
    assert r.returncode == 1
    assert "2개" in r.stdout and "#confirm-left" in r.stdout
    assert label_of(backend, fresh_app, "count-label") == "횟수: 0", "어느 확인 버튼도 눌리면 안 된다"


def test_S07_실패하면_스텝과_이유를_알려_주고_화면을_남긴다(cli, backend, fresh_app, shoot):
    cli.flow("missing", ADD_ONCE + "- tap: {id: no-such-button, timeout: 1.5}\n" + ADD_ONCE, app=None)
    r = cli("run", "missing")
    assert r.returncode == 1
    assert "2번 스텝" in r.stdout and "no-such-button" in r.stdout
    run = cli.latest_run()
    assert run["status"] == "failed"
    assert (run["dir"] / run["failures"][0]["screenshot"]).stat().st_size > 1000
    assert label_of(backend, fresh_app, "count-label") == "횟수: 1", "실패한 뒤의 스텝은 실행되면 안 된다"


def test_S08_횟수_루프를_한_줄로_등록하고_정확히_그만큼_돈다(cli, backend, fresh_app, shoot):
    cli.flow("add", ADD_ONCE, app=None)
    r = cli("loop", "add", "네번", "--flow", "add", "--times", "4")
    assert r.returncode == 0 and "4회" in r.stdout and "simap start 네번" in r.stdout
    r = cli("start", "네번")
    assert r.returncode == 0, r.stdout + r.stderr
    assert label_of(backend, fresh_app, "count-label") == "횟수: 4"
    listing = cli("ls").stdout
    assert "네번" in listing and "완료 4/4회" in listing
    shoot("s08-loop-times")


def test_S09_조건_루프는_요소가_보이면_멈춘다(cli, backend, fresh_app, shoot):
    cli.flow("add", ADD_ONCE, app=None)
    r = cli("loop", "add", "목표까지", "--flow", "add", "--until-visible", "id=goal-label", "--times", "20")
    assert r.returncode == 0, r.stderr
    r = cli("start", "목표까지")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "조건 충족" in r.stdout
    assert cli.latest_run("목표까지")["iteration"] == 5, "목표 달성 문구는 5회째에 나타난다"
    assert label_of(backend, fresh_app, "count-label") == "횟수: 5"
    shoot("s09-loop-until")

    # 조건이 이미 참이면 한 번도 돌지 않는다
    r = cli("start", "목표까지")
    assert r.returncode == 0
    assert cli.latest_run("목표까지")["iteration"] == 0
    assert label_of(backend, fresh_app, "count-label") == "횟수: 5"


def test_S10_조건이_끝내_안_되면_최대_횟수에서_멈추고_실패로_알린다(cli, backend, fresh_app):
    cli.flow("add", ADD_ONCE, app=None)
    cli("loop", "add", "모자람", "--flow", "add", "--until-visible", "id=goal-label", "--times", "2")
    r = cli("start", "모자람")
    assert r.returncode == 1
    assert "조건이 충족되지 않았습니다" in r.stdout
    assert cli.latest_run("모자람")["status"] == "exhausted"


def test_S11_끝없는_루프는_등록되지_않는다(cli, fresh_app):
    cli.flow("add", ADD_ONCE, app=None)
    r = cli("loop", "add", "무한", "--flow", "add", "--until-visible", "id=goal-label")
    assert r.returncode == 1
    assert "최대 횟수나 최대 실행 시간" in r.stderr
    assert "등록된 루프가 없습니다" in cli("ls").stdout


def test_S12_백그라운드_루프의_상태를_보고_같은_기기_중복_실행을_막고_멈춘다(cli, backend, fresh_app, shoot):
    cli.flow("add", ADD_ONCE, app=None)
    cli("loop", "add", "오래", "--flow", "add", "--times", "500", "--pause", "0.5")
    cli("loop", "add", "다른것", "--flow", "add", "--times", "1")
    r = cli("start", "오래", "-b")
    assert r.returncode == 0, r.stderr
    time.sleep(5)
    status = cli("status", "오래").stdout
    assert "실행 중" in status
    shoot("s12-running")

    second = cli("start", "다른것")
    assert second.returncode == 1
    assert "이미 실행 중인 것이 있습니다: '오래'" in second.stderr

    started = time.monotonic()
    stop = cli("stop", "오래", "--now")
    assert stop.returncode == 0 and "멈췄습니다" in stop.stdout
    assert time.monotonic() - started < 10, "지금 멈추기는 10초 안에 끝나야 한다"
    run = cli.latest_run("오래")
    assert run["status"] == "stopped" and 1 <= run["iteration"] < 500
    before = label_of(backend, fresh_app, "count-label")
    time.sleep(2.5)
    assert label_of(backend, fresh_app, "count-label") == before, "멈춘 뒤에는 탭이 더 들어가면 안 된다"

    # 잠금이 풀려 다른 루프를 시작할 수 있다
    assert cli("start", "다른것").returncode == 0


def test_S13_이번_회차_후_멈추기는_돌던_회차를_끝낸_뒤_멈춘다(cli, backend, fresh_app):
    cli.flow("slow", ADD_ONCE + "- sleep: 2\n" + ADD_ONCE, app=None)
    cli("loop", "add", "느림", "--flow", "slow", "--times", "50")
    cli("start", "느림", "-b")
    time.sleep(3)
    stop = cli("stop", "느림", "--wait", "30")
    assert stop.returncode == 0, stop.stdout
    run = cli.latest_run("느림")
    assert run["status"] == "stopped"
    assert run["ok"] == run["iteration"], "멈춘 회차도 끝까지 돌아 성공으로 남아야 한다"
    count = int(label_of(backend, fresh_app, "count-label").split(": ")[1])
    assert count == run["iteration"] * 2, "회차 도중에 끊기지 않았다면 횟수는 회차의 두 배다"


def test_S14_실패해도_계속하는_루프는_실패를_세면서_끝까지_돈다(cli, backend, fresh_app):
    cli.flow("flaky", ADD_ONCE + "- wait_gone: {id: goal-label, timeout: 0.5}\n", app=None)
    cli("loop", "add", "계속", "--flow", "flaky", "--times", "7", "--keep-going")
    r = cli("start", "계속")
    run = cli.latest_run("계속")
    assert run["iteration"] == 7 and run["ok"] == 4 and run["failed"] == 3
    assert r.returncode == 1, "실패한 회차가 있으면 종료 코드로도 알려야 한다"
    assert "실패 3" in r.stdout


def test_S15_루프를_고치고_복제하고_지운다(cli, fresh_app):
    cli.flow("add", ADD_ONCE, app=None)
    cli("loop", "add", "원본", "--flow", "add", "--times", "3", "--pause", "1")
    edit = cli("loop", "edit", "원본", "--times", "9")
    assert edit.returncode == 0 and "9회" in edit.stdout and "1초 쉬기" in edit.stdout
    assert cli("loop", "copy", "원본", "사본").returncode == 0
    listing = cli("ls").stdout
    assert "원본" in listing and "사본" in listing
    assert cli("loop", "rm", "원본").returncode == 0
    listing = cli("ls").stdout
    assert "사본" in listing and "원본" not in listing


def test_S16_끝내기_스텝이_성공한_회차에서_루프가_완료된다(cli, backend, fresh_app, shoot):
    """매 회차 더하기를 누르고, '목표 달성'이 보이면 그 자리에서 완료한다. 안 보이는 회차는 건너뛴다."""
    cli.flow(
        "goal",
        ADD_ONCE + "- wait_visible: {id: goal-label, optional: true, on_success: done, timeout: 1}\n",
        app=None,
    )
    r = cli("run", "goal", "--times", "20", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "건너뜀" in r.stdout
    assert "■ 완료: 2번 스텝" in r.stdout and "성공으로 완료" in r.stdout
    run = cli.latest_run()
    assert run["status"] == "done" and run["iteration"] == 5 and run["failed"] == 0
    assert label_of(backend, fresh_app, "count-label") == "횟수: 5"
    shoot("s16-finished-by-step")


def test_S17_끝내기_스텝이_끝내_성공하지_못하면_종료_코드로_알린다(cli, backend, fresh_app):
    cli.flow(
        "goal",
        ADD_ONCE + "- wait_visible: {id: goal-label, optional: true, on_success: done, timeout: 1}\n",
        app=None,
    )
    r = cli("run", "goal", "--times", "2")
    assert r.returncode == 1
    assert "끝내기 스텝이 성공하지 못했습니다" in r.stdout
    assert label_of(backend, fresh_app, "count-label") == "횟수: 2"

    # 성공하면 '중단'하는 스텝: 오류 화면 감시처럼 쓰는 경우
    cli.flow(
        "watch",
        ADD_ONCE + "- wait_visible: {id: goal-label, optional: true, on_success: stop, timeout: 1}\n",
        app=None,
    )
    r = cli("run", "watch", "--times", "20")
    assert r.returncode == 130
    assert "■ 중단: 2번 스텝" in r.stdout
    assert label_of(backend, fresh_app, "count-label") == "횟수: 5"


def test_S18_예약한_시각에_스케줄러가_루프를_시작한다(cli, backend, fresh_app, shoot):
    import datetime
    import subprocess
    import sys

    cli.flow("add", ADD_ONCE, app=None)
    when = datetime.datetime.now().replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    if (when - datetime.datetime.now()).total_seconds() < 15:
        when += datetime.timedelta(minutes=1)
    r = cli("loop", "add", "예약 루프", "--flow", "add", "--times", "2", "--at", when.strftime("%Y-%m-%d %H:%M"))
    assert r.returncode == 0, r.stderr
    assert "예약:" in r.stdout and "simap scheduler" in r.stdout
    assert "예약" in cli("ls").stdout.splitlines()[0]

    scheduler = subprocess.Popen(
        [sys.executable, "-u", "-m", "simap", "--dir", str(cli.dir), "scheduler", "--interval", "1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        time.sleep(3)
        assert label_of(backend, fresh_app, "count-label") == "횟수: 0", "예약 시각 전에는 돌지 않는다"
        deadline = time.monotonic() + 150
        state = None
        while time.monotonic() < deadline:
            try:
                state = cli.latest_run("예약 루프")
                if state["status"] == "done":
                    break
            except (AssertionError, FileNotFoundError):
                pass
            time.sleep(1)
        assert state and state["status"] == "done", "예약 시각에 시작해 끝까지 돌아야 한다"
        assert abs(state["started"] - when.timestamp()) < 20, "예약 시각에 맞춰 시작한다"
        assert label_of(backend, fresh_app, "count-label") == "횟수: 2"
        time.sleep(3)
        assert label_of(backend, fresh_app, "count-label") == "횟수: 2", "한 번 예약은 다시 돌지 않는다"
    finally:
        scheduler.terminate()
        out = scheduler.communicate(timeout=10)[0]
    assert "예약 루프: " in out and "예약대로 시작했습니다" in out
    show = cli("loop", "show", "예약 루프").stdout
    assert "예약대로 시작했습니다" in show
    shoot("s18-scheduled-run")


def test_S19_에이전트가_JSON만으로_화면을_읽고_눌러_보고_플로우를_저장해_돌린다(cli, backend, fresh_app, shoot, tmp_path):
    import json

    def j(*argv):
        r = cli("--json", *argv)
        lines = r.stdout.strip().splitlines()
        assert len(lines) == 1, f"stdout은 JSON 한 줄이어야 한다: {r.stdout!r}"
        return r.returncode, json.loads(lines[0])

    code, doc = j("do", f"launch: {BUNDLE}", "--tree")
    assert code == 0 and doc["ok"], doc
    add = next(e for e in doc["elements"] if e["id"] == "add-button")
    assert add["selector"] == {"id": "add-button"} and add["on_screen"]

    code, doc = j("do", json.dumps({"tap": add["selector"]}), "--tree")
    assert code == 0
    assert next(e for e in doc["elements"] if e["id"] == "count-label")["label"] == "횟수: 1"

    code, doc = j("do", "tap: 없는버튼", "--timeout", "1")
    assert code == 1 and doc["ok"] is False and "없는버튼" in doc["error"]
    assert label_of(backend, fresh_app, "count-label") == "횟수: 1", "실패한 조작은 아무것도 누르지 않는다"

    path = tmp_path / "agent.yaml"
    path.write_text(f"app: {BUNDLE}\nsteps:\n- launch\n" + ADD_ONCE * 2, encoding="utf-8")
    code, doc = j("flow", "check", str(path))
    assert code == 0 and any("확인이 없습니다" in n for n in doc["notes"])
    path.write_text(path.read_text(encoding="utf-8") + "- expect_text: {id: count-label, equals: '횟수: 2'}\n", encoding="utf-8")
    code, doc = j("flow", "add", str(path), "--name", "에이전트")
    assert code == 0 and doc["notes"] == []

    code, doc = j("run", "에이전트", "--times", "2")
    assert code == 0 and doc["run"]["status"] == "done" and doc["run"]["ok"] == 2 and doc["run"]["failures"] == []
    shot = tmp_path / "now.png"
    code, doc = j("tree", "--shot", str(shot))
    assert code == 0 and shot.stat().st_size > 10_000
    shoot("s19-agent-json")
