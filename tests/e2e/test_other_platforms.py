"""안드로이드 에뮬레이터와 웹 브라우저에서 도는 시나리오.

웹: Chrome이 있으면 돈다. 데모 페이지를 이 테스트가 직접 띄우고, 브라우저는 창 없이 켠다.
안드로이드: 켜진 에뮬레이터가 한 대 있고 `./demo/android/build.sh`로 만든 APK가 있어야 돈다.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from simap.backend_android import AndroidBackend
from simap.backend_web import WebBackend, find_chrome

ROOT = Path(__file__).resolve().parents[2]
APK = ROOT / "demo" / "build" / "SimapPad.apk"
PACKAGE = "dev.simap.pad"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run(workdir: Path, device: str, *args: str, timeout: float = 900) -> dict:
    """simap 명령을 돌려 stdout의 JSON 한 줄을 돌려준다."""
    env = dict(os.environ, SIMAP_DEVICE=device, SIMAP_WEB_HEADLESS="1")
    proc = subprocess.run([sys.executable, "-m", "simap", "--json", "--dir", str(workdir), *args],
                          capture_output=True, text=True, timeout=timeout, env=env)
    lines = proc.stdout.strip().splitlines()
    assert lines, proc.stderr
    return json.loads(lines[-1])


def text_of(workdir: Path, device: str, element_id: str) -> str:
    tree = run(workdir, device, "tree")
    return next(e["label"] for e in tree["elements"] if e.get("id") == element_id)


def automate(workdir: Path, device: str, app: str, ids: dict) -> None:
    """앱을 켜서 화면을 찾고, 순서를 스크립트로 바꿔 조건까지 되풀이한다. 위험 버튼은 한 번도 눌리지 않아야 한다."""
    done = run(workdir, device, "auto", "all", "--app", app, "--yes", "--max-minutes", "12")
    assert done["ok"] and done["complete"], done
    assert done["stats"]["screens"] == 4 and done["stats"]["untried"] == 0, done["stats"]
    run(workdir, device, "do", f"launch: {app}")
    assert text_of(workdir, device, ids["danger"]) == "위험 버튼 눌림: 0"

    flows = workdir / "flows"
    flows.mkdir(exist_ok=True)
    (flows / "score.yaml").write_text(
        f'app: "{app}"\nsteps:\n'
        f"  - tap: {{label: 계산기, type: {ids['tab']}}}\n  - tap: {{id: {ids['score']}}}\n"
        f"  - tap: {{label: 버튼판, type: {ids['tab']}}}\n  - tap: {{id: {ids['cell']}}}\n"
        f"  - tap: {{label: 계산기, type: {ids['tab']}}}\n  - wait_visible: {{id: {ids['label']}}}\n", encoding="utf-8")
    made = run(workdir, device, "auto", "script", "score", "--until-visible", "label=목표 달성", "--times", "15")
    assert made["ok"] and made["measured"], made
    ran = run(workdir, device, "auto", "run", "score")
    assert ran["ok"] and ran["status"] == "done" and ran["failed"] == 0, ran
    assert ran["iterations"] == 9  # 스크립트를 만들며 한 번 돌았으니, 10점까지 아홉 번
    assert "조건이 채워졌습니다" in ran["last"]
    assert text_of(workdir, device, ids["label"]) == "점수: 10"
    assert text_of(workdir, device, ids["danger"]) == "위험 버튼 눌림: 0"


@pytest.fixture
def web(tmp_path):
    if not find_chrome():
        pytest.skip("Chrome이 없습니다")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "demo" / "web")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    backend = WebBackend()
    was_on = any(d["udid"] == "web:desktop" and d["booted"] for d in backend.devices())
    booted = run(tmp_path, "web:desktop", "boot", "web:desktop")
    assert booted["ok"], booted
    yield f"127.0.0.1:{server.server_address[1]}"
    if not was_on:
        run(tmp_path, "web:desktop", "shutdown", "web:desktop")
    server.shutdown()


def test_W01_웹_버튼판을_찾아_조건까지_되풀이한다(web, tmp_path):
    automate(tmp_path, "web:desktop", f"{web}/pad/",
             {"tab": "RadioButton", "score": "score-button", "cell": "cell-C4", "label": "score-label", "danger": "danger-count"})


def test_W02_여러_페이지를_돌고_바깥_링크와_위험_버튼은_넘어가지_않는다(web, tmp_path):
    done = run(tmp_path, "web:desktop", "auto", "capture", "--app", f"{web}/maze/", "--yes", "--max-minutes", "8")
    assert done["ok"] and done["complete"], done
    assert done["stats"]["screens"] == 6 and done["stats"]["external"] == 1, done["stats"]
    doc = json.loads(next((tmp_path / ".simap" / "maps").glob("*/map.json")).read_text(encoding="utf-8"))
    results = {a["label"]: a["result"] for s in doc["screens"] for a in s["actions"]}
    assert results["계정 삭제"] == "skipped" and results["외부 사이트"] == "external"
    labels = [e.get("label") for e in run(tmp_path, "web:desktop", "tree")["elements"]]
    assert "홈으로" in labels  # 바깥 사이트에 남아 있지 않다


@pytest.fixture
def android(tmp_path):
    backend = AndroidBackend()
    try:
        booted = [d for d in backend.devices() if d["booted"]]
    except Exception:
        booted = []
    if len(booted) != 1:
        pytest.skip(f"켜진 안드로이드 기기가 정확히 1대여야 합니다 (지금 {len(booted)}대)")
    if not APK.exists():
        pytest.skip("데모 앱이 없습니다. ./demo/android/build.sh를 먼저 실행하세요")
    serial = booted[0]["udid"]
    # 권한을 거절한 기록까지 지우려고 데모 앱을 지웠다가 다시 깐다 (두 번 거절하면 권한 창이 더는 뜨지 않는다)
    subprocess.run(backend._cmd("-s", serial, "uninstall", PACKAGE), capture_output=True, timeout=60)
    assert run(tmp_path, serial, "install", str(APK))["ok"]
    return serial


def test_D01_안드로이드_버튼판을_찾아_조건까지_되풀이한다(android, tmp_path):
    automate(tmp_path, android, PACKAGE,
             {"tab": "Button", "score": "score_button", "cell": "cell_C4", "label": "score_label", "danger": "danger_count"})
    doc = json.loads((tmp_path / ".simap" / "maps" / PACKAGE / "map.json").read_text(encoding="utf-8"))
    assert doc["permissions"], "설정의 '알림 권한 요청'이 띄운 시스템 창을 거절하고 적어 둔다"
    tree = run(tmp_path, android, "tree")
    assert tree["screen"]["app"] == PACKAGE  # 권한 창에 머물러 있지 않다
