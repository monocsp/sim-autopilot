"""실제 시뮬레이터 + 경로 데모 앱으로 확인하는 화면 탐색 시나리오.

데모 앱(demo/RouteApp.swift)에는 탭 3개, 푸시·시트·알림창·늦게 뜨는 화면과 함께
눌리면 안 되는 버튼이 들어 있다. 위험한 버튼이 눌린 횟수는 앱이 기억해 홈 화면에 보여 준다.
시나리오 번호는 docs/test-scenarios.md와 같다.
"""

from __future__ import annotations

import json
import subprocess
import time

import pytest

from simhelp import ROUTE_APP, ROUTE_BUNDLE, label_of


@pytest.fixture(scope="module")
def explored(tmp_path_factory, backend, udid):
    """앱을 처음 상태로 설치해 한 번 탐색한다. 5분쯤 걸려서 시나리오들이 결과를 같이 쓴다."""
    from simhelp import Cli

    if not ROUTE_APP.exists():
        pytest.skip("경로 데모 앱이 없습니다. ./demo/build.sh를 먼저 실행하세요")
    cli = Cli(tmp_path_factory.mktemp("explore"))
    subprocess.run(["xcrun", "simctl", "terminate", udid, "com.apple.mobilesafari"], capture_output=True)
    subprocess.run(["xcrun", "simctl", "uninstall", udid, ROUTE_BUNDLE], capture_output=True)  # 저장된 횟수까지 지운다
    assert cli("install", str(ROUTE_APP)).returncode == 0
    r = cli("explore", "--app", ROUTE_BUNDLE, "--yes", timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    doc = json.loads((cli.dir / ".simap" / "maps" / ROUTE_BUNDLE / "map.json").read_text(encoding="utf-8"))
    yield cli, doc, r.stdout
    subprocess.run(["xcrun", "simctl", "terminate", udid, "com.apple.mobilesafari"], capture_output=True)
    subprocess.run(["xcrun", "simctl", "terminate", udid, ROUTE_BUNDLE], capture_output=True)


def titles(doc):
    return {s["title"]: s for s in doc["screens"]}


def action(screen, label):
    return next(a for a in screen["actions"] if a["label"] == label)


def test_X01_탐색하면_앱의_화면을_모두_찾는다(explored):
    cli, doc, out = explored
    found = titles(doc)
    expected = {"홈", "목록", "설정", "프로필", "프로필 편집", "느린 화면", "결과 화면", "단계별 진행", "요약",
                "도움말", "새 소식이 없습니다", "공지사항", "버전 정보", "항목 1 상세", "공유할 곳을 고르세요"}
    assert expected <= set(found), f"못 찾은 화면: {expected - set(found)}"
    assert doc["stats"]["pending"] == 0 and doc["stats"]["unreachable"] == 0
    assert [e["label"] for e in found["결과 화면"]["path"]] == ["느린 화면", "결과 화면"], "늦게 뜨는 화면을 기다렸다가 들어간다"
    assert [e["label"] for e in found["요약"]["path"]] == ["단계별 진행", "다음", "요약 보기"]
    assert "새 화면 S1: 홈" in out and "지도:" in out


def test_X02_위험한_버튼과_스위치_입력칸은_누르지_않는다(explored, backend, udid, shoot):
    cli, doc, _ = explored
    found = titles(doc)
    assert "위험" in action(found["홈"], "전체 삭제")["reason"]
    assert "위험" in action(found["설정"], "로그아웃")["reason"]
    assert "스위치" in action(found["설정"], "알림 받기")["reason"]
    assert "꺼져" in action(found["홈"], "준비 중")["reason"]
    assert "입력칸" in action(found["프로필 편집"], "edit-name")["reason"]
    assert all("여럿" in a["reason"] for a in found["도움말"]["actions"] if a["label"] == "자세히")
    renamed = [a for s in doc["screens"] for a in s["actions"] if a["label"] == "기록 삭제"]
    assert renamed and all(a["result"] == "skipped" for a in renamed), "누른 뒤 위험한 이름으로 바뀐 버튼"

    backend.launch(udid, ROUTE_BUNDLE)
    time.sleep(2)
    assert label_of(backend, udid, "danger-count") == "위험 동작 횟수: 0", "앱이 센 위험 동작이 0번이어야 한다"
    shoot("x02-danger-zero")
    by_id = {el.id: el for el in backend.screen(udid).elements}
    assert "notify-switch" not in by_id  # 홈 화면이다


def test_X03_다른_앱으로_나가면_기록하고_돌아와_계속한다(explored):
    cli, doc, _ = explored
    link = action(titles(doc)["설정"], "웹사이트 열기")
    assert link["result"] == "external" and "Safari" in link["reason"]
    assert not any("Safari" in s["title"] or s["title"].startswith("화면 ") for s in doc["screens"]), "Safari 화면을 지도에 넣지 않는다"
    assert "버전 정보" in titles(doc), "나갔다 온 뒤에도 설정 화면의 나머지를 눌러 봤다"


def test_X04_같은_모양의_목록_행은_하나만_눌러_본다(explored):
    cli, doc, _ = explored
    row = action(titles(doc)["목록"], "항목 1")
    assert row["omitted"] >= 5
    assert sum(1 for s in doc["screens"] if "상세" in s["title"]) == 1


def test_X05_화면마다_스크린샷이_남는다(explored, shoot):
    cli, doc, _ = explored
    folder = cli.dir / ".simap" / "maps" / ROUTE_BUNDLE
    for s in doc["screens"]:
        assert (folder / s["shot"]).stat().st_size > 10_000, s["title"]
    import shutil

    from simhelp import SHOTS

    for title, name in (("도움말", "x05-map-sheet"), ("결과 화면", "x05-map-result"), ("설정", "x05-map-settings")):
        shutil.copy(folder / titles(doc)[title]["shot"], SHOTS / f"{name}.png")


@pytest.mark.parametrize("title, proof", [("결과 화면", "result-text"), ("공유할 곳을 고르세요", "share-text"),
                                           ("요약", "summary-text")])
def test_X06_지도에서_만든_플로우가_그_화면까지_간다(explored, backend, udid, shoot, title, proof):
    cli, doc, _ = explored
    name = f"to-{proof}"
    r = cli("map", "flow", title, name)
    assert r.returncode == 0, r.stderr
    assert "아직 돌려 보지는 않았습니다" in r.stdout
    backend.launch(udid, ROUTE_BUNDLE)
    r = cli("run", name, "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert label_of(backend, udid, proof) is not None
    shoot(f"x06-{proof}")


def test_X09_내려야_보이는_화면을_찾고_아래쪽_위험한_버튼은_누르지_않는다(explored, shoot):
    cli, doc, out = explored
    found = titles(doc)
    assert {"이용 안내", "오픈소스 라이선스"} <= set(found), "목록 30행 아래와 설정 맨 아래의 화면"
    guide = action(found["목록"], "이용 안내")
    assert guide["scroll"] is True and guide["result"] == found["이용 안내"]["id"]
    assert found["이용 안내"]["path"][-1]["scroll"] is True
    wipe = action(found["설정"], "계정 삭제")
    assert wipe["scroll"] is True and "위험" in wipe["reason"]
    assert found["목록"]["swipes"] >= 2 and found["설정"]["swipes"] >= 1 and doc["stats"]["scrolls"] >= 3
    assert sum(1 for s in doc["screens"] if s["title"].startswith("목록")) == 1, "내린 목록을 새 화면으로 세지 않는다"
    assert action(found["목록"], "항목 1")["omitted"] == 29, "내려서 보인 행까지 한 묶음으로 센다"
    assert found["홈"]["swipes"] == 0 and found["프로필"]["swipes"] == 0, "내용이 짧은 화면은 내려 보지 않는다"
    assert "아래로 내려 눌러 볼 것 1개를 더 찾음" in out
    import shutil

    from simhelp import SHOTS

    folder = cli.dir / ".simap" / "maps" / ROUTE_BUNDLE
    shutil.copy(folder / guide["shot"], SHOTS / "x09-scrolled-list.png")
    shutil.copy(folder / wipe["shot"], SHOTS / "x09-scrolled-settings.png")


@pytest.mark.parametrize("title, proof", [("이용 안내", "guide-text"), ("오픈소스 라이선스", "license-text")])
def test_X10_내려야_보이는_화면까지_가는_플로우는_스크롤해서_찾는다(explored, backend, udid, shoot, title, proof):
    cli, doc, _ = explored
    name = f"to-{proof}"
    r = cli("map", "flow", title, name)
    assert r.returncode == 0, r.stderr
    assert "보일 때까지 아래로 스크롤" in r.stdout
    assert "scroll_to" in (cli.dir / "flows" / f"{name}.yaml").read_text(encoding="utf-8")
    backend.launch(udid, ROUTE_BUNDLE)
    r = cli("run", name, "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert label_of(backend, udid, proof) is not None
    shoot(f"x10-{proof}")


def test_X07_지도를_다시_보고_없는_화면을_고르면_있는_화면을_알려_준다(explored):
    cli, doc, _ = explored
    shown = cli("map", "show").stdout
    assert "S1  홈" in shown and "→ 프로필: S2 프로필" in shown and "누르지 않은 것:" in shown
    assert ROUTE_BUNDLE in cli("map", "list").stdout
    r = cli("map", "flow", "없는 화면", "x")
    assert r.returncode == 1 and "S1 홈" in r.stderr


def test_X08_확인_없이는_시작하지_않고_한도에_닿으면_이유를_남긴다(explored, backend, udid):
    cli, _, _ = explored
    r = cli("explore", "--app", ROUTE_BUNDLE)
    assert r.returncode == 1 and "--yes" in r.stderr, "터미널이 아니면 --yes 없이는 누르지 않는다"
    r = cli("explore", "--app", ROUTE_BUNDLE, "--yes", "--max-actions", "4", timeout=300)
    assert r.returncode == 0, r.stderr
    doc = json.loads((cli.dir / ".simap" / "maps" / ROUTE_BUNDLE / "map.json").read_text(encoding="utf-8"))
    assert doc["stats"]["taps"] + doc["stats"]["scrolls"] == 4
    assert "한도" in doc["stop_reason"] and doc["stats"]["pending"] > 0
    assert "아직 안 눌러 봄" in r.stdout
