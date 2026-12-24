"""실제 시뮬레이터의 기본 앱(설정, 미리 알림, 지도, Safari)으로 확인하는 시나리오.

데모 앱은 테스트하기 좋게 만든 앱이라, 남이 만든 앱에서도 되는지는 따로 본다.
시나리오 번호는 docs/test-scenarios.md와 같다. 기기 언어가 한국어라고 가정한다.
"""

from __future__ import annotations

import http.server
import subprocess
import threading
import time

import pytest

SETTINGS = "com.apple.Preferences"
REMINDERS = "com.apple.reminders"
MAPS = "com.apple.Maps"
SAFARI = "com.apple.mobilesafari"


def tap_if_present(backend, udid, label: str, type_: str = "Button") -> bool:
    """처음 실행할 때만 뜨는 안내를 치운다. 플로우에는 조건 분기가 없어 준비 단계에서 한다."""
    screen = backend.screen(udid)
    for el in screen.elements:
        if el.label == label and el.type == type_:
            backend.tap(udid, el.x + el.w / 2, el.y + el.h / 2)
            time.sleep(1.5)
            return True
    return False


def clear_system_alerts(backend, udid) -> None:
    """시스템 권한 팝업은 어느 앱 위에나 뜨고 여러 개가 줄을 선다. 남아 있으면 다음 시나리오를 가린다."""
    for _ in range(6):
        if not tap_if_present(backend, udid, "허용 안 함"):
            return


@pytest.fixture(autouse=True)
def korean_device(backend, udid):
    for app in (MAPS, REMINDERS, SAFARI, SETTINGS):
        backend.terminate(udid, app)
    clear_system_alerts(backend, udid)
    backend.launch(udid, SETTINGS)
    time.sleep(2.5)
    if not any(el.label == "설정" for el in backend.screen(udid).elements):
        pytest.skip("기기 언어가 한국어일 때만 도는 시나리오입니다")


def test_B01_설정_앱에서_일반_정보로_들어가_iOS_버전을_확인하고_돌아오기를_반복한다(cli, backend, udid, shoot):
    version = next(d for d in backend.devices() if d["udid"] == udid)["os"].split()[-1]
    cli.flow(
        "about",
        "- launch\n"
        "- tap: {id: com.apple.settings.general}\n"
        "- tap: {id: com.apple.settings.general.about}\n"
        f"- wait_visible: {{label: '{version}', type: StaticText}}\n"
        "- screenshot: about\n"
        "- tap: {id: BackButton}\n"
        "- tap: {id: BackButton}\n"
        "- wait_visible: {id: com.apple.settings.general}\n",
        app=SETTINGS,
    )
    r = cli("run", "about", "--times", "2", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    run = cli.latest_run()
    assert run["ok"] == 2 and run["failed"] == 0
    shots = sorted(run["dir"].glob("shot-*about.png"))
    assert len(shots) == 2
    (shoot("b01-settings-about").parent / "b01-settings-about.png").write_bytes(shots[0].read_bytes())


def test_B02_화면_밖_항목이_보일_때까지_설정_목록을_스와이프한다(cli, backend, udid, shoot):
    target = "com.apple.settings.privacyAndSecurity"
    assert not any(el.id == target for el in backend.screen(udid).elements), "처음에는 화면 밖이어야 한다"
    cli.flow("scroll", "- swipe: up\n", app=None)
    r = cli("run", "scroll", "--until-visible", f"id={target}", "--times", "8", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "조건 충족" in r.stdout
    run = cli.latest_run()
    assert 1 <= run["ok"] < 8
    assert any(el.id == target for el in backend.screen(udid).elements)
    shoot("b02-settings-scrolled")


def test_B03_미리_알림_앱에_한글로_항목을_추가한다(cli, backend, udid, shoot):
    backend.terminate(udid, REMINDERS)
    backend.launch(udid, REMINDERS)
    time.sleep(3)
    for label in ("허용 안 함", "계속", "지금 안 함"):  # 처음 실행 때의 권한 요청과 안내
        tap_if_present(backend, udid, label)
    title = f"우유 사기 {time.strftime('%H%M%S')}"
    cli.flow(
        "remind",
        "- tap: 새로운 미리 알림\n"
        f"- type: {title}\n"
        "- tap: 완료\n"
        f"- wait_visible: {{label_contains: '{title}'}}\n",
        app=None,
    )
    r = cli("run", "remind", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert any(title in (el.label or "") for el in backend.screen(udid).elements)
    shoot("b03-reminders-korean")


def test_B04_지도_앱의_위치_권한_팝업을_닫는다(cli, backend, udid, shoot):
    """권한 팝업은 몇 개가 이어서 뜰지 모른다. '허용 안 함'이 사라질 때까지 누르는 루프로 닫는다."""
    subprocess.run(["xcrun", "simctl", "privacy", udid, "reset", "location", MAPS], check=True)
    cli.flow("open-maps", "- launch\n- wait_visible: 허용 안 함\n", app=MAPS)
    r = cli("run", "open-maps", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    shoot("b04-maps-prompt")
    cli.flow("deny", "- tap: 허용 안 함\n- sleep: 1.5\n", app=None)
    r = cli("run", "deny", "--until-gone", "허용 안 함", "--times", "5", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "조건 충족" in r.stdout
    assert cli.latest_run()["ok"] >= 1
    assert not any(el.label == "허용 안 함" for el in backend.screen(udid).elements)
    shoot("b04-maps-after")
    backend.terminate(udid, MAPS)


PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>simap 확인 페이지</title><h1>simap 확인 페이지</h1>
<button style="position:fixed;left:0;top:40%;width:100%;height:20%;font-size:24px"
 onclick="fetch('/hit');this.textContent='눌린 횟수 '+(++c)">웹 버튼</button><script>let c=0</script></html>"""


@pytest.fixture
def local_page():
    seen = {"page": 0, "hit": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            key = "hit" if self.path.startswith("/hit") else "page" if self.path == "/" else None
            if key:
                seen[key] += 1
            body = PAGE.encode() if key == "page" else b""
            self.send_response(200 if key else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], seen
    server.shutdown()


def test_B05_Safari_주소창에_입력하고_엔터로_연_뒤_웹_버튼을_좌표로_누른다(cli, backend, udid, shoot, local_page):
    """웹 페이지 안의 요소는 접근성 목록에 나오지 않아 좌표로 누른다. 눌렸는지는 서버가 받은 요청으로 확인한다."""
    port, seen = local_page
    backend.terminate(udid, SAFARI)
    cli.flow(
        "web",
        "- launch\n"
        "- tap: {label: 주소, type: TextField}\n"
        f"- type: 127.0.0.1:{port}\n"
        "- press: enter\n"
        "- wait_visible: {id: ReloadButton}\n"
        "- sleep: 1.5\n"
        "- tap: {point: [0.5, 0.5]}\n"
        "- tap: {point: [0.5, 0.5]}\n"
        "- sleep: 1\n",
        app=SAFARI,
    )
    r = cli("run", "web", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "엔터 키 누르기" in r.stdout
    assert seen["page"] >= 1, "주소를 입력하고 엔터를 눌러 페이지가 열려야 한다"
    assert seen["hit"] == 2, "웹 버튼이 두 번 눌려야 한다"
    assert not any("웹 버튼" in (el.label or "") for el in backend.screen(udid).elements), \
        "웹 요소가 목록에 나오기 시작했다면 이 시나리오와 README의 한계 설명을 고칠 것"
    shoot("b05-safari-web")


def test_B06_설정_목록을_내리다가_항목이_나오면_눌러_들어가고_루프를_끝낸다(cli, backend, udid, shoot):
    """보일 때까지 스와이프(B02)와 달리, 찾으면 누르는 동작까지 한 플로우에서 하고 그 성공으로 끝낸다."""
    cli.flow(
        "find",
        "- tap: {id: com.apple.settings.privacyAndSecurity, optional: true, on_success: done, timeout: 1}\n"
        "- swipe: up\n",
        app=None,
    )
    r = cli("run", "find", "--times", "8", "-v")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "건너뜀" in r.stdout and "성공으로 완료" in r.stdout
    run = cli.latest_run()
    assert run["status"] == "done" and 1 < run["iteration"] < 8
    time.sleep(1)
    labels = [el.label for el in backend.screen(udid).elements]
    assert "개인정보 보호 및 보안" in labels and "일반" not in labels, "그 항목 화면으로 들어가 있어야 한다"
    shoot("b06-found-and-entered")
