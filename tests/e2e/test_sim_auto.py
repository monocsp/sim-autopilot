"""실제 시뮬레이터 + 버튼판 데모 앱으로 확인하는 좌표 자동화(simap auto) 시나리오.

버튼판 앱(demo/PadApp.swift)에는 계산기 격자, 48칸 버튼판, 60줄 목록, 같은 이름의 버튼 3개,
위험한 버튼이 있다. 시나리오 번호는 docs/test-scenarios.md와 같다.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from simhelp import ROOT, Cli, label_of

PAD_APP = ROOT / "demo" / "build" / "SimapPad.app"
PAD = "dev.simap.pad"


@pytest.fixture(scope="module")
def built(tmp_path_factory, backend, udid):
    """앱을 처음 상태로 설치해 1~5단계를 한 번 돌린다. 3분쯤 걸려서 시나리오들이 결과를 같이 쓴다."""
    if not PAD_APP.exists():
        pytest.skip("버튼판 데모 앱이 없습니다. ./demo/build.sh를 먼저 실행하세요")
    cli = Cli(tmp_path_factory.mktemp("auto"))
    subprocess.run(["xcrun", "simctl", "uninstall", udid, PAD], capture_output=True)  # 위험 버튼 횟수까지 지운다
    assert cli("install", str(PAD_APP)).returncode == 0
    r = cli("--json", "auto", "all", "--app", PAD, "--yes", "--max-minutes", "6", timeout=600)
    doc = json.loads(r.stdout)
    assert doc["ok"], doc
    yield cli, doc, cli.dir / "auto" / PAD
    subprocess.run(["xcrun", "simctl", "terminate", udid, PAD], capture_output=True)


def run_py(folder, code: str, timeout: float = 240) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True, timeout=timeout)


def coords_of(out) -> dict:
    return json.loads((out / "coords.json").read_text(encoding="utf-8"))


def test_A01_한_번에_돌리면_지도부터_화면별_코드까지_생긴다(built):
    cli, doc, out = built
    assert {p.name for p in out.iterdir()} >= {"launch.json", "coords.json", "coords.py", "pages.py", "simrun.py"}
    assert doc["complete"] is True
    status = json.loads(cli("--json", "auto", "status").stdout)
    assert [s["done"] for s in status["stages"]] == [True] * 5 + [False] * 3


def test_A02_버튼이_많은_화면의_좌표를_빠짐없이_찾는다(built):
    cli, doc, out = built
    screens = {s["title"]: s for s in coords_of(out)["screens"]}
    pad = {p["label"]: p for p in screens["버튼판"]["points"]}
    cells = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 7)]
    assert all(c in pad for c in cells), [c for c in cells if c not in pad]
    assert len({(pad[c]["x"], pad[c]["y"]) for c in cells}) == 48, "칸마다 좌표가 다르다"
    calc = {p["label"] for p in screens["계산기"]["points"]}
    assert set("0123456789") <= calc and {"÷", "×", "−", "+", "="} <= calc
    assert doc["stats"]["scrolled"] > 20, "긴 목록은 내려 가며 찾는다"
    assert doc["stats"]["points"] >= 150


def test_A03_같은_이름의_버튼은_자리마다_다른_이름과_좌표를_갖는다(built):
    cli, doc, out = built
    sheet = next(s for s in coords_of(out)["screens"] if s["title"] == "설정")
    same = [p for p in sheet["points"] if p["label"] == "적용"]
    assert [p["name"] for p in same] == ["적용", "적용_2", "적용_3"]
    assert len({p["y"] for p in same}) == 3


def test_A04_탐색은_위험한_버튼을_누르지_않고_표시해_둔다(built, backend, udid):
    cli, doc, out = built
    danger = [p for s in coords_of(out)["screens"] for p in s["points"] if p.get("danger")]
    assert [p["label"] for p in danger] == ["전체 삭제"]
    assert "전체_삭제 = Button(XY.설정.전체_삭제, danger=True" in (out / "pages.py").read_text(encoding="utf-8")
    backend.launch(udid, PAD)
    import time

    time.sleep(1.5)
    assert label_of(backend, udid, "danger-count") == "위험 버튼 눌림: 0"


def test_A05_화면별_코드로_화면을_오가며_좌표를_누른다(built, shoot):
    cli, doc, out = built
    r = run_py(out, """
from pages import *
launch(); at(계산기)
for b in (계산기._7, 계산기.곱하기, 계산기._7, 계산기.같다):
    press(b)
print("display", read(id="display"))
goto(설정)
press(설정.적용_2); press(설정.적용_3); press(설정.적용_3)
print("apply", read(id="apply-count"))
try:
    press(설정.전체_삭제)
except SimError as e:
    print("blocked", e)
goto(긴_목록)
deep = next(b for b in 긴_목록.buttons().values() if b.swipes >= 3 and b.sel)
press(deep)
print("total", read(id="list-total"))
goto(계산기)
print("danger", read(id="danger-count"))
""")
    assert r.returncode == 0, r.stdout + r.stderr
    lines = dict(line.split(" ", 1) for line in r.stdout.splitlines() if " " in line and not line.startswith(" "))
    assert lines["display"] == "49", "7 × 7을 좌표로 눌렀다"
    assert lines["apply"] == "적용 횟수: 0 / 1 / 2", "이름이 같은 세 버튼을 좌표로 구분해 눌렀다"
    assert "위험할 수 있는 버튼" in lines["blocked"]
    assert lines["total"] == "합계: 1", "여러 번 내려야 보이는 버튼을 눌렀다"
    assert lines["danger"] == "위험 버튼 눌림: 0"
    shoot("a05-pages")


SCORE_FLOW = """  - tap: {id: score-button}
  - tap: {label: 버튼판, type: RadioButton}
  - tap: {id: cell-C4}
  - expect_text: {id: last-pressed, equals: '마지막: C4'}
  - tap: {label: 긴 목록, type: RadioButton}
  - scroll_to: {id: row-30-plus}
  - tap: {id: row-30-plus}
  - screenshot: 목록
  - tap: {label: 계산기, type: RadioButton}
  - wait_visible: {id: score-label}
"""


def made_shot(out):
    """스크린샷 이름. 파일 시스템이 한글을 풀어 적을 수 있어 실제 이름에서 읽는다."""
    import unicodedata

    name = next(p.name for p in (out / "shots").iterdir() if p.name.startswith("1-"))
    assert unicodedata.normalize("NFC", name) == "1-목록.png"
    return name[2:]


def test_A06_플로우를_좌표_스크립트로_만들어_끝나는_조건까지_되풀이한다(built, backend, udid, shoot):
    cli, doc, out = built
    cli.flow("score", SCORE_FLOW, app=PAD)
    assert cli("do", f"launch: {PAD}").returncode == 0
    made = json.loads(cli("--json", "auto", "script", "score", "--until-visible", "id=goal-reached", "--times", "15").stdout)
    assert made["ok"] and made["points"] == 6, made
    code = (out / "score.py").read_text(encoding="utf-8")
    assert "tap(67, 92.2, id='score-button')" in code and "return visible(id='goal-reached')" in code
    r = cli("--json", "auto", "run", "score", timeout=400)
    ran = json.loads(r.stdout)
    assert ran["status"] == "done", ran
    assert "9회 가운데 성공 9" in ran["last"], "좌표를 잴 때 한 번 눌렀으니 아홉 번 더 돌면 10점이다"
    assert label_of(backend, udid, "score-label") == "점수: 10"
    assert sorted(p.name for p in (out / "shots").iterdir() if p.suffix == ".png") == [f"{n}-{name}" for n in range(1, 10)
                                                                                     for name in [made_shot(out)]]
    shoot("a06-goal")


def test_A07_스크립트는_simap_없이_혼자_돈다(built, backend, udid):
    cli, doc, out = built
    assert cli("do", f"launch: {PAD}").returncode == 0
    import os
    from pathlib import Path

    # simap이 깔리지 않은 시스템 파이썬으로 돌린다. 스크립트 옆의 simrun.py와 AXe만 쓴다
    python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
    for name in ("score.py", "simrun.py"):
        assert "simap" not in [w for line in (out / name).read_text(encoding="utf-8").splitlines()
                               if line.startswith(("import ", "from ")) for w in line.replace(".", " ").split()]
    r = subprocess.run([python, "score.py", "--times", "2"], cwd=out, capture_output=True, text=True, timeout=200,
                       env={"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"]})
    assert r.returncode == 3, r.stdout + r.stderr  # 두 번으로는 10점이 안 된다
    assert "2회를 다 돌았지만 조건이 채워지지 않았습니다" in r.stdout
    assert label_of(backend, udid, "score-label") == "점수: 2"


def test_A08_화면이_다르면_엉뚱한_곳을_누르지_않고_실패한다(built, backend, udid):
    cli, doc, out = built
    r = run_py(out, """
from pages import *
use(timeout=2)
launch(); at(계산기)
try:
    tap(*버튼판.A1.point, **버튼판.A1.sel)   # 계산기 화면에서 버튼판의 칸을 누르려 한다
except SimError as e:
    print("refused", e)
print("display", read(id="display"))
""")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "요소가 없습니다" in r.stdout and "display 0" in r.stdout, r.stdout


def test_A09_웹_화면에서_좌표를_보고_스크립트를_만들어_돌린다(built, backend, udid):
    """좌표 코드 탭: 단계 표시, 좌표 표, 코드 보기, 스크립트 만들기와 돌리기."""
    import socket
    import time

    from simhelp import SHOTS

    sync_api = pytest.importorskip("playwright.sync_api")
    cli, doc, out = built
    cli.flow("twice", "  - tap: {id: score-button}\n  - wait_visible: {id: score-label}\n", app=PAD)
    assert cli("do", f"launch: {PAD}").returncode == 0
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "simap", "--dir", str(cli.dir), "ui", "--no-open", "--port", str(port)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    SHOTS.mkdir(parents=True, exist_ok=True)
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            pg = browser.new_page(viewport={"width": 1280, "height": 1000})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            for _ in range(40):  # 서버가 뜰 때까지
                try:
                    pg.goto(f"http://127.0.0.1:{port}/#auto")
                    break
                except Exception:
                    time.sleep(0.25)
            pg.wait_for_selector("#auto-stages li.done")
            assert pg.locator("#auto-stages li.done").count() >= 5
            pg.get_by_role("button", name="좌표 코드 다시 만들기").click()
            pg.get_by_text("좌표 코드를 만들었습니다").wait_for()
            pg.select_option("#auto-screen", label=next(
                t for t in pg.locator("#auto-screen option").all_inner_texts() if "버튼판" in t))
            row = pg.locator("#auto-table tr[data-name='C4']")
            assert "(233, 272.3)" in row.inner_text()
            row.hover()
            assert pg.locator("#auto-spots .spot.hover").count() == 1, "표의 줄에 올리면 그림에서 그 자리가 드러난다"
            pg.screenshot(path=str(SHOTS / "a09-coords.png"))
            pg.get_by_role("button", name="pages.py 보기").click()
            pg.locator("#auto-file[open]").wait_for()
            assert "class 버튼판(Page):" in pg.locator("#auto-file-text").inner_text()
            pg.screenshot(path=str(SHOTS / "a09-pages-code.png"))
            pg.locator("#auto-file-close").click()
            # 끝나는 조건 없이는 만들지 않는다
            pg.select_option("#auto-flow", "twice")
            pg.get_by_role("button", name="스크립트 만들기").click()
            assert "끝나는 조건이 없습니다" in pg.locator("#auto-make-error").inner_text()
            pg.fill("#auto-times", "2")
            pg.get_by_role("button", name="스크립트 만들기").click()
            card = pg.locator("#auto-script-twice")
            card.wait_for(timeout=30000)
            card.get_by_role("button", name="코드 보기").click()
            pg.locator("#auto-file[open]").wait_for()
            assert "tap(67, 92.2, id='score-button')" in pg.locator("#auto-file-text").inner_text()
            pg.locator("#auto-file-close").click()
            card.get_by_role("button", name="돌리기").click()
            card.locator("p.small", has_text="2회를 마쳤습니다").wait_for(timeout=60000)
            pg.screenshot(path=str(SHOTS / "a09-script-run.png"))
            assert errors == []
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    assert label_of(backend, udid, "score-label") == "점수: 3", "좌표를 잴 때 한 번, 스크립트가 두 번 눌렀다"
