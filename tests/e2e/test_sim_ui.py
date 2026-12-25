"""실제 시뮬레이터 + 웹 화면 시나리오. 브라우저(Chrome)를 Playwright로 조작한다.

시나리오 번호는 docs/test-scenarios.md와 같다. 한 브라우저 세션에서 차례로 진행한다.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time

import pytest
from simhelp import BUNDLE, SHOTS, label_of

playwright = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def workdir(tmp_path_factory):
    return tmp_path_factory.mktemp("ui")


@pytest.fixture(scope="module")
def page(workdir, backend, udid):
    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "simap", "--dir", str(workdir), "ui", "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    backend.launch(udid, BUNDLE)
    time.sleep(1.5)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        pg = browser.new_page(viewport={"width": 1280, "height": 940})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())
        pg.base = f"http://127.0.0.1:{port}/"
        pg.goto(f"http://127.0.0.1:{port}/")
        pg.wait_for_selector("#shot:not([hidden])", timeout=20000)
        yield pg
        browser.close()
    server.terminate()
    server.wait(timeout=10)


def shot(pg, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(SHOTS / f"{name}.png"))


def pick(pg, aria_name: str) -> None:
    """화면 위의 요소를 눌러 동작 고르기 창을 연다."""
    click_center(pg, pg.get_by_role("button", name=aria_name, exact=True))
    pg.wait_for_selector("#popover:not([hidden])")


def click_center(pg, locator) -> None:
    """사람이 누르듯 요소 한가운데를 마우스로 누른다(겹친 요소가 있어도 그 자리를 누른다)."""
    locator.wait_for(timeout=10000)
    pg.wait_for_function("!S.acting")  # 앞 동작을 보내는 동안에는 화면이 다음 조작을 받지 않는다
    box = locator.bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def act(pg, action: str) -> None:
    pg.locator("#popover .actions button", has_text=action).first.click()


def steps(pg) -> list[str]:
    return pg.locator("#steps .text").all_inner_texts()


def wait_count(backend, udid, expected: str, timeout: float = 15) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if label_of(backend, udid, "count-label") == expected:
            return
        time.sleep(0.3)
    raise AssertionError(f"횟수가 {expected}가 되지 않았습니다 (지금 {label_of(backend, udid, 'count-label')})")


def test_U01_화면의_요소를_누르면_동작을_고르고_스텝이_쌓인다(page, backend, udid):
    shot(page, "u01-start")
    pick(page, "버튼 더하기")
    assert "#add-button" in page.locator("#popover").inner_text()
    shot(page, "u01-popover")
    act(page, "누르기")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 1")
    assert steps(page) == ["누르기 ‘더하기’ #add-button"], "id만으로는 알기 어려워 화면의 이름을 함께 적는다"
    wait_count(backend, udid, "횟수: 1")
    shot(page, "u01-step-added")


def test_U02_같은_라벨의_두_버튼은_서로_다른_셀렉터로_구분된다(page):
    texts = []
    for i in range(2):
        click_center(page, page.get_by_role("button", name="버튼 확인", exact=True).nth(i))
        page.wait_for_selector("#popover:not([hidden])")
        texts.append(page.locator("#popover p.muted").inner_text())
        page.keyboard.press("Escape")
        page.wait_for_selector("#popover", state="hidden")
    assert sorted(texts) == ["#confirm-left", "#confirm-right"]


def test_U03_기록을_끄면_조작만_하고_스텝은_늘지_않는다(page, backend, udid):
    page.locator("label", has_text="조작만").click()
    assert page.locator("#rec-note").is_visible(), "기록하지 않는 상태라는 것이 계속 보인다"
    pick(page, "버튼 더하기")
    act(page, "누르기")
    wait_count(backend, udid, "횟수: 2")
    assert len(steps(page)) == 1
    shot(page, "u03-not-recording")
    page.locator("label", has_text="스텝으로 기록").click()


def test_U04_글자_확인_스텝을_추가하고_처음부터_실행해_본다(page, backend, udid):
    page.select_option("#flow-app", BUNDLE)
    # 앱 실행은 나중에 더해도 맨 앞에 들어간다
    assert page.locator("#flow-nolaunch").is_visible(), "앱 실행 없이 시작하면 어디서 시작하는지 알려 준다"
    page.click("#add-launch")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 2")
    assert steps(page)[0].startswith("앱 실행")
    assert page.locator("#flow-nolaunch").is_hidden()
    wait_count(backend, udid, "횟수: 0")
    pick(page, "버튼 더하기")
    act(page, "누르기")
    wait_count(backend, udid, "횟수: 1")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 3")
    pick(page, "글자 횟수: 1")
    act(page, "인지 확인")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 4")
    # 순서: 앱 실행, 탭, 탭, 글자 확인(횟수: 1) → 두 번 탭하면 2가 되므로 일부러 실패를 만든다
    assert steps(page)[3] == "글자 확인 #count-label = “횟수: 1”"
    page.click("#run-flow")
    page.wait_for_selector("#flow-result.fail", timeout=40000)
    assert "4번 스텝" in page.locator("#flow-result").inner_text()
    assert "횟수: 2" in page.locator("#flow-result").inner_text(), "실제 화면의 글자를 알려 줘야 한다"
    assert page.locator("#steps li.fail").count() == 1
    shot(page, "u04-run-failed")

    # 두 번째 탭 스텝을 지우면 통과한다
    page.get_by_role("button", name="3번 스텝 삭제").click()
    assert len(steps(page)) == 3
    page.click("#run-flow")
    page.wait_for_selector("#flow-result.ok", timeout=40000)
    assert page.locator("#steps li.ok").count() == 3
    shot(page, "u04-run-ok")


def test_U05_지운_스텝은_되돌릴_수_있다(page):
    before = steps(page)
    page.get_by_role("button", name="3번 스텝 삭제").click()
    assert len(steps(page)) == 2
    page.locator("#toast button", has_text="되돌리기").click()
    assert steps(page) == before


def test_U06_저장하면_파일이_생기고_바로_반복_등록으로_이어진다(page, workdir):
    page.click("#save-flow")
    assert "이름" in page.locator("#flow-name-error").inner_text(), "이름 없이 저장하면 이름 칸 아래에 알려 준다"
    assert page.input_value("#flow-name") == "더하기", "이름을 안 적었으면 첫 동작의 이름으로 지어 준다"
    assert not (workdir / "flows").exists() or not list((workdir / "flows").glob("*.yaml")), "지어 준 이름은 확인받기 전에는 저장하지 않는다"
    page.fill("#flow-name", "카운터 올리기")
    assert page.locator("#flow-name-error").is_hidden(), "고치기 시작하면 오류는 사라진다"
    assert page.locator("#loop-flow").inner_text() == "저장하고 반복(루프) 등록…"
    page.click("#save-flow")
    page.locator("#flow-result.ok", has_text="저장했습니다").wait_for()
    assert ".yaml" not in page.locator("#flow-result").inner_text(), "파일 이름 같은 개발 용어는 보이지 않는다"
    saved = (workdir / "flows" / "카운터 올리기.yaml").read_text(encoding="utf-8")
    assert "id: add-button" in saved and "expect_text" in saved
    assert page.locator("#loop-flow").inner_text() == "이 플로우로 반복(루프) 등록…"
    shot(page, "u06-saved")

    page.click("#loop-flow")
    page.wait_for_selector("#loop-dialog[open]")
    assert page.input_value("#lf-flow") == "카운터 올리기"
    assert page.input_value("#lf-name") == "카운터 올리기 10회", "이름은 규칙에서 자동으로 채워진다"
    page.fill("#lf-times", "3")
    assert page.input_value("#lf-name") == "카운터 올리기 3회"
    assert "총 3회 시도합니다" in page.locator("#lf-summary").inner_text()
    shot(page, "u06-loop-form")


def test_U07_저장하고_시작하면_진행이_보이고_끝나면_완료로_바뀐다(page, backend, udid):
    page.click("#lf-save-start")
    page.wait_for_selector(".card .pill.running, .card .pill.starting", timeout=10000)
    shot(page, "u07-running")
    page.wait_for_selector(".card .pill.done", timeout=60000)
    card = page.locator(".card").inner_text()
    assert "카운터 올리기 3회" in card and "3/3회" in card
    shot(page, "u07-done")
    assert "iPhone" in card and "iOS" in card, "어느 기기에서 도는지 카드에 이름으로 나온다"
    page.get_by_role("button", name="로그 보기").click()
    page.wait_for_selector(".log")
    log = page.locator(".log").inner_text()
    assert "3회차 성공" in log and "#add-button" in log
    shot(page, "u07-log")
    page.get_by_role("button", name="로그 닫기").click()


def test_U08_끝없는_루프는_폼에서_막고_이유를_알려_준다(page):
    page.click("#new-loop")
    page.wait_for_selector("#loop-dialog[open]")
    page.locator("label", has_text="조건이 될 때까지").click()
    page.click("#lf-save")
    assert "요소" in page.locator("#lf-error").inner_text(), "조건 요소를 안 골랐다고 알려 준다"
    page.select_option("#lf-until-el", "__manual")
    page.fill("#lf-until-text", "목표 달성")
    page.fill("#lf-until-max", "")
    page.click("#lf-save")
    page.wait_for_selector("#lf-error:not([hidden])")
    assert "최대 횟수를 적거나" in page.locator("#lf-error").inner_text()
    assert page.evaluate("document.activeElement.id") == "lf-until-max", "고칠 칸으로 포커스를 옮긴다"
    assert page.locator("#loop-dialog[open]").count() == 1, "오류가 나면 폼은 열린 채로 남는다"
    shot(page, "u08-endless-blocked")
    page.click("#lf-cancel")


def test_U09_조건_루프를_등록해_돌리면_조건이_되는_회차에서_멈춘다(page, backend, udid, workdir):
    # 플로우: 더하기 한 번. 명령줄로 만든 파일도 화면에 바로 나타난다.
    (workdir / "flows" / "한 번 더하기.yaml").write_text("steps:\n- tap: {id: add-button}\n", encoding="utf-8")
    backend.launch(udid, BUNDLE)
    time.sleep(1.5)
    page.wait_for_timeout(1800)
    page.click("#new-loop")
    page.wait_for_selector("#loop-dialog[open]")
    page.select_option("#lf-flow", "한 번 더하기")
    page.locator("label", has_text="조건이 될 때까지").click()
    page.select_option("#lf-until-el", "__manual")
    page.fill("#lf-until-text", "목표 달성")
    page.fill("#lf-until-max", "20")
    page.wait_for_selector("#lf-match:not([hidden])")
    assert "지금 화면에는 없습니다" in page.locator("#lf-match").inner_text()
    assert "“목표 달성” 요소가 보일 때까지" in page.locator("#lf-summary").inner_text()
    shot(page, "u09-until-form")
    page.click("#lf-save-start")
    card = page.locator(".card", has_text="한 번 더하기")
    card.locator(".pill.done").wait_for(timeout=90000)
    text = card.inner_text()
    assert "5회 시도 (최대 20회)" in text and "조건 충족" in text
    assert card.locator(".bar").count() == 0, "몇 번 만에 끝날지 모르는 루프에는 진행 막대를 그리지 않는다"
    wait_count(backend, udid, "횟수: 5")
    shot(page, "u09-until-done")


def test_U10_도는_루프를_화면에서_바로_멈춘다(page, backend, udid):
    card = page.locator(".card", has_text="카운터 올리기 3회")
    card.get_by_role("button", name="수정").click()
    page.wait_for_selector("#loop-dialog[open]")
    page.fill("#lf-times", "200")
    page.fill("#lf-name", "오래 도는 루프")
    page.click("#lf-save-start")
    card = page.locator(".card", has_text="오래 도는 루프")
    card.locator(".pill.running").wait_for(timeout=15000)
    assert page.locator(".card", has_text="카운터 올리기 3회").count() == 0, "이름을 바꾸면 예전 이름은 사라진다"
    page.wait_for_timeout(4000)
    assert "실행 중입니다" in page.locator("#banner").inner_text()
    shot(page, "u10-running-banner")
    started = time.monotonic()
    card.get_by_role("button", name="지금 멈추기").click()
    card.locator(".pill.stopped").wait_for(timeout=15000)
    assert time.monotonic() - started < 15
    assert "/200회" in card.inner_text()
    shot(page, "u10-stopped")


def test_U11_루프를_복제하고_지운다(page):
    page.locator(".card", has_text="오래 도는 루프").get_by_role("button", name="복제").click()
    page.wait_for_selector("#loop-dialog[open]")
    assert page.input_value("#lf-name") == "오래 도는 루프 사본" and page.input_value("#lf-times") == "200"
    page.fill("#lf-name", "복제본")
    page.click("#lf-save")
    page.locator(".card", has_text="복제본").wait_for(timeout=10000)
    page.locator(".card", has_text="복제본").get_by_role("button", name="삭제").click()
    page.wait_for_selector("#confirm-dialog[open]")
    assert "‘복제본’ 루프를 삭제할까요?" in page.locator("#confirm-dialog").inner_text()
    shot(page, "u11-confirm")
    page.click("#confirm-ok")
    page.locator(".card", has_text="복제본").wait_for(state="detached", timeout=10000)
    assert page.locator(".card").count() == 2


def test_U12_화면을_끌면_스와이프_스텝이_되고_글자를_입력할_수_있다(page, backend, udid):
    backend.launch(udid, BUNDLE)
    time.sleep(1.5)
    page.click("#nav-build")
    page.select_option("#flow-pick", "")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 0")
    page.wait_for_timeout(2000)
    pick(page, "탭 목록")
    act(page, "누르기")
    page.get_by_role("button", name="글자 항목 1", exact=True).wait_for(timeout=10000)
    box = page.locator("#phone").bounding_box()
    x = box["x"] + box["width"] / 2
    page.mouse.move(x, box["y"] + box["height"] * 0.7)
    page.mouse.down()
    page.mouse.move(x, box["y"] + box["height"] * 0.5, steps=5)
    page.mouse.move(x, box["y"] + box["height"] * 0.3, steps=5)
    page.mouse.up()
    page.wait_for_function("document.querySelectorAll('#steps li').length === 2", timeout=15000)
    assert steps(page)[1].startswith("스와이프 (0.50, 0.70) → (0.50, 0.30)")
    page.get_by_role("button", name="글자 항목 1", exact=True).wait_for(state="detached", timeout=10000)
    shot(page, "u12-swipe")

    pick(page, "탭 입력")
    act(page, "누르기")
    pick(page, "입력칸 이름")
    act(page, "누르기")
    page.wait_for_timeout(1200)
    page.fill("#type-text", "홍길동 Kim")
    page.click("#type-form button")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 5", timeout=15000)
    assert steps(page)[4] == "입력 “홍길동 Kim”"
    field = [e for e in backend.screen(udid).elements if e.id == "name-field"][0]
    assert field.value == "홍길동 Kim"
    shot(page, "u12-typed")


def test_U13_스텝을_눌러_내용을_고친다(page):
    page.locator("#steps .text").nth(4).click()
    editor = page.locator("#steps .editor")
    assert editor.locator("input").first.input_value() == "홍길동 Kim"
    editor.locator("input").first.fill("김철수")
    shot(page, "u13-step-editor")
    editor.get_by_role("button", name="적용").click()
    page.locator("#steps .text", has_text="입력 “김철수”").wait_for()
    assert steps(page)[4] == "입력 “김철수”"
    # 요소도 고칠 수 있고, 잘못 적으면 무엇이 틀렸는지 알려 준다
    page.locator("#steps .text").nth(0).click()
    target = page.locator("#steps .editor input").first
    target.fill("color=red")
    page.locator("#steps .editor").get_by_role("button", name="적용").click()
    page.locator("#steps .text", has_text="color=red").wait_for()
    assert steps(page)[0] == "누르기 “color=red”", "모르는 조건은 라벨 글자로 본다"
    page.locator("#steps .text").nth(0).click()
    page.locator("#steps .editor input").first.fill("nth=0")
    page.locator("#steps .editor").get_by_role("button", name="적용").click()
    page.locator("#steps .editor .error").wait_for()
    page.locator("#steps .editor").get_by_role("button", name="취소").click()


def test_U14_명령줄로_정한_기기와_최대_시간은_웹에서_수정해도_남는다(page, workdir, udid):
    r = subprocess.run(
        [sys.executable, "-m", "simap", "--dir", str(workdir), "loop", "add", "기기 고정", "--flow", "한 번 더하기",
         "--times", "4", "--max-minutes", "7", "--device", udid],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    page.click("#nav-loops")
    card = page.locator(".card", has_text="기기 고정")
    card.wait_for(timeout=10000)
    assert "iPhone" in card.inner_text(), "루프가 쓸 기기가 카드에 나온다"
    card.get_by_role("button", name="수정").click()
    page.wait_for_selector("#loop-dialog[open]")
    assert page.locator("#lf-more").get_attribute("open") is not None, "숨은 설정이 있으면 펼쳐서 보여 준다"
    assert page.input_value("#lf-limit") == "7" and page.input_value("#lf-device") == udid
    page.fill("#lf-pause", "2")
    assert "7분이 지나면" in page.locator("#lf-summary").inner_text()
    shot(page, "u14-edit-keeps-settings")
    page.click("#lf-save")
    page.wait_for_selector("#loop-dialog", state="hidden")
    saved = (workdir / "loops.yaml").read_text(encoding="utf-8")
    entry = saved[saved.index("기기 고정"):]
    assert "times: 4" in entry and "max_minutes: 7" in entry and udid in entry and "pause: 2" in entry


def test_U15_저장하고_시작에서_시작만_실패하면_저장됐다고_알려_준다(page, backend, udid):
    long = page.locator(".card", has_text="오래 도는 루프")
    long.get_by_role("button", name="다시 시작").click()
    long.locator(".pill.running").wait_for(timeout=15000)
    page.click("#new-loop")
    page.wait_for_selector("#loop-dialog[open]")
    page.select_option("#lf-flow", "한 번 더하기")
    page.fill("#lf-name", "나중에 돌릴 루프")
    page.click("#lf-save-start")
    page.wait_for_selector("#toast.bad")
    text = page.locator("#toast").inner_text()
    assert "저장했지만 시작하지 못했습니다" in text and "오래 도는 루프" in text
    assert page.locator(".card", has_text="나중에 돌릴 루프").count() == 1
    shot(page, "u15-saved-not-started")
    page.wait_for_timeout(4000)
    assert page.locator("#toast.bad").is_visible(), "오류 알림은 닫을 때까지 남는다"
    page.locator("#toast button", has_text="닫기").click()

    long.get_by_role("button", name="이번 회차 후 멈추기").click()
    long.get_by_text("이번 회차가 끝나면 멈춥니다").wait_for(timeout=5000)
    long.locator(".pill.stopped").wait_for(timeout=20000)


def test_U16_실패한_루프에서_바로_그_스텝을_고치러_간다(page, backend, udid, workdir):
    (workdir / "flows" / "깨진 플로우.yaml").write_text(
        "steps:\n- tap: {id: add-button}\n- tap: {id: no-such-button, timeout: 1}\n", encoding="utf-8")
    page.wait_for_timeout(1800)
    page.click("#new-loop")
    page.wait_for_selector("#loop-dialog[open]")
    page.select_option("#lf-flow", "깨진 플로우")
    page.fill("#lf-times", "2")
    page.click("#lf-save-start")
    card = page.locator(".card", has_text="깨진 플로우")
    card.locator(".pill.failed").wait_for(timeout=30000)
    assert "1회차 2번 스텝" in card.locator(".failure").inner_text()
    assert card.get_by_role("link", name="그때의 화면 요소 목록").count() == 1
    shot(page, "u16-failed-card")
    card.get_by_role("button", name="플로우 열어 고치기").click()
    page.wait_for_selector("#confirm-dialog[open]")  # U13에서 고친 스텝을 저장하지 않았다
    assert "저장하지 않은" in page.locator("#confirm-dialog").inner_text()
    page.click("#confirm-ok")
    page.wait_for_selector("#view-build:not([hidden])")
    assert page.input_value("#flow-name") == "깨진 플로우"
    assert page.locator("#steps li.fail").count() == 1
    target = page.locator("#steps .editor input").first
    assert target.input_value() == "#no-such-button", "실패한 스텝이 고칠 수 있게 열려 있다"
    shot(page, "u16-fix-step")
    target.fill("id=add-button")
    page.locator("#steps .editor").get_by_role("button", name="적용").click()
    page.locator("#steps .editor").wait_for(state="detached")
    page.click("#run-flow")
    page.wait_for_selector("#flow-result.ok", timeout=40000)


def test_U17_키보드만으로_요소를_고르고_주소로_화면을_기억한다(page, backend, udid):
    page.wait_for_function("!S.testRun && !S.acting")
    page.wait_for_timeout(2000)
    page.locator("#overlay .el[tabindex='0']").focus()
    for _ in range(40):
        if page.evaluate("document.activeElement.getAttribute('aria-label')") == "버튼 더하기":
            break
        page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "버튼 더하기"
    page.keyboard.press("Enter")
    page.wait_for_selector("#popover:not([hidden])")
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "버튼 더하기", "닫으면 고르던 요소로 돌아온다"

    page.click("#nav-loops")
    assert page.url.endswith("#loops")
    page.goto(page.base + "#loops")
    page.reload()
    page.wait_for_selector("#view-loops:not([hidden]) .card", timeout=10000)


def test_U18_스텝이_성공하면_루프를_끝내도록_정한다(page, workdir):
    page.click("#nav-build")
    page.wait_for_selector("#view-build:not([hidden])")
    if page.locator("#confirm-dialog[open]").count():
        page.click("#confirm-ok")
    page.select_option("#flow-pick", "한 번 더하기")
    if page.locator("#confirm-dialog[open]").count():
        page.click("#confirm-ok")
    page.locator("#steps .text", has_text="#add-button").wait_for()
    page.locator("#steps .text").first.click()
    editor = page.locator("#steps .editor")
    editor.locator("select").nth(0).select_option("skip")
    editor.locator("select").nth(1).select_option("done")
    shot(page, "u18-step-outcome")
    editor.get_by_role("button", name="적용").click()
    page.locator("#steps .text", has_text="성공하면 루프 완료").wait_for()
    assert steps(page)[0] == "누르기 #add-button (안 되면 건너뜀, 성공하면 루프 완료)"
    page.fill("#flow-name", "더하고 끝내기")
    page.click("#save-flow")
    page.locator("#flow-result.ok", has_text="저장했습니다").wait_for()
    saved = (workdir / "flows" / "더하고 끝내기.yaml").read_text(encoding="utf-8")
    assert "optional: true" in saved and "on_success: done" in saved
    page.click("#run-flow")
    page.locator("#flow-result.ok", has_text="1번 스텝이 성공해 여기서 끝났습니다").wait_for(timeout=40000)


def test_U19_루프를_예약하면_그_시각에_화면을_띄운_서버가_시작한다(page, backend, udid):
    import datetime

    page.click("#nav-loops")
    card = page.locator(".card", has_text="나중에 돌릴 루프")
    card.get_by_role("button", name="수정").click()
    page.wait_for_selector("#loop-dialog[open]")
    page.fill("#lf-times", "2")
    page.select_option("#lf-sched", "at")
    assert page.locator("#lf-sched-note").is_visible(), "예약이 언제 실행되지 않는지 알려 준다"
    assert page.locator("#lf-save").inner_text() == "예약 저장"
    page.fill("#lf-sched-at", "2020-01-01T09:00")
    page.click("#lf-save")
    assert "이미 지났습니다" in page.locator("#lf-error").inner_text()
    when = datetime.datetime.now().replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    if (when - datetime.datetime.now()).total_seconds() < 15:
        when += datetime.timedelta(minutes=1)
    page.fill("#lf-sched-at", when.strftime("%Y-%m-%dT%H:%M"))
    assert "자동으로 시작합니다" in page.locator("#lf-summary").inner_text()
    shot(page, "u19-schedule-form")
    page.click("#lf-save")
    page.wait_for_selector("#loop-dialog", state="hidden")
    booked = card.locator(".booked")
    booked.wait_for(timeout=10000)
    assert f"다음 실행 오늘 {when.strftime('%H:%M')}" in booked.inner_text() or "내일" in booked.inner_text()
    assert "꺼져 있어" not in booked.inner_text()
    assert card.locator(".pill", has_text="실행한 적 없음").count() == 1, "예약 시각 전에는 돌지 않는다"
    shot(page, "u19-scheduled-card")
    card.locator(".pill.done").wait_for(timeout=150000)
    text = card.inner_text()
    assert "2/2회 실행" in text and "예약대로 시작했습니다" in text and "더 실행할 예약이 없습니다" in text
    shot(page, "u19-scheduled-done")


def test_U21_화면_지도에서_탐색하고_플로우를_만들어_돌린다(page, workdir, backend, udid):
    import subprocess

    from simhelp import ROUTE_APP, ROUTE_BUNDLE

    if not ROUTE_APP.exists():
        pytest.skip("경로 데모 앱이 없습니다. ./demo/build.sh를 먼저 실행하세요")
    subprocess.run(["xcrun", "simctl", "uninstall", udid, ROUTE_BUNDLE], capture_output=True)
    subprocess.run(["xcrun", "simctl", "install", udid, str(ROUTE_APP)], check=True, capture_output=True)
    page.click("#nav-map")
    page.wait_for_selector(f"#map-app option[value='{ROUTE_BUNDLE}']", state="attached")
    assert "앱을 고르고" in page.locator("#map-summary").inner_text()
    page.select_option("#map-app", ROUTE_BUNDLE)
    page.click("#map-go")
    dialog = page.locator("#confirm-dialog")
    assert "실제로 누릅니다" in dialog.inner_text() and "허용 안 함" in dialog.inner_text()
    shot(page, "u21-explore-confirm")
    page.click("#confirm-cancel")
    page.wait_for_timeout(500)
    assert page.locator("#map-progress").is_hidden(), "취소하면 시작하지 않는다"

    page.click("#map-go")
    page.click("#confirm-ok")
    page.wait_for_selector("#map-progress:not([hidden])")
    page.wait_for_function("document.querySelector('#map-progress-text').textContent.includes('화면 3개')", timeout=60000)
    assert "화면 탐색" in page.locator("#banner-text").inner_text(), "탐색 중에는 기기가 쓰이는 중이라고 알린다"
    shot(page, "u21-exploring")
    page.wait_for_selector("#map-progress", state="hidden", timeout=600000)
    page.wait_for_selector(".map-card")
    cards = page.locator(".map-card")
    assert cards.count() >= 15
    summary = page.locator("#map-summary").inner_text()
    assert "눌러 보기로 한 것은 모두 눌러 봤습니다" in summary and "건너뜀" in summary
    home = page.locator(".map-card:has(h3:text-is('S1 홈'))")
    assert "전체 삭제: 위험할 수 있는 이름입니다" in home.inner_text()
    assert page.locator(".map-card img").first.evaluate("img => img.complete && img.naturalWidth > 0")
    assert "undefined" not in page.locator("#toast").inner_text()
    lines = [line.strip() for line in page.locator("#map-summary").inner_text().splitlines()]
    assert not {"0", "false", "null", "undefined"} & set(lines), "요약에 값이 글자로 새어 나오지 않는다"
    assert any(line.startswith("누르지 않은 것") for line in lines)
    shot(page, "u21-map")

    card = page.locator(".map-card:has(h3:has-text('결과 화면'))")
    card.locator("input").fill("지도-결과")
    card.get_by_role("button", name="여기까지 가는 플로우 저장").click()
    page.wait_for_function("document.querySelector('#toast').textContent.includes('지도-결과')")
    assert (workdir / "flows" / "지도-결과.yaml").exists()
    card.get_by_role("button", name="여기까지 가는 플로우 저장").click()
    page.wait_for_function("document.querySelector('#toast').textContent.includes('이미 있습니다')")
    page.locator("#toast button").click()

    r = subprocess.run([sys.executable, "-m", "simap", "--dir", str(workdir), "run", "지도-결과"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert label_of(backend, udid, "result-text") is not None
    backend.launch(udid, ROUTE_BUNDLE)
    time.sleep(2)
    assert label_of(backend, udid, "danger-count") == "위험 동작 횟수: 0"
    subprocess.run(["xcrun", "simctl", "terminate", udid, "com.apple.mobilesafari"], capture_output=True)
    page.click("#nav-build")


def test_U23_지도에서_버튼을_골라_순서를_짜고_흐름도로_본다(page, workdir, backend, udid):
    from simhelp import ROUTE_BUNDLE

    page.click("#nav-map")
    page.wait_for_selector(".map-card")
    assert "내림" in page.locator("#map-summary").inner_text(), "탐색이 아래로 내려 본 횟수를 보여 준다"
    assert "(내려야 보임)" in page.locator(".map-card:has(h3:text-is('S7 목록'))").inner_text()
    page.locator("#map-mode label", has_text="흐름도와 순서 짜기").click()
    page.wait_for_selector("#map-diagram svg .dg-node")
    assert page.locator("#map-diagram .dg-node").count() >= 17
    assert "S1 홈" in page.locator("#route-here").inner_text()
    assert page.locator("#route-shot").evaluate("img => img.complete && img.naturalWidth > 0")
    off = page.locator("#route-spots .spot[title^='전체 삭제']")
    assert off.is_disabled() and "위험" in off.get_attribute("title"), "위험한 버튼은 고를 수 없게 흐리게 표시한다"
    shot(page, "u23-route-start")

    # 스크린샷 위의 버튼을 마우스로 누르면 순서에 들어가고 그 화면으로 넘어간다
    page.locator("#route-spots .spot[title^='목록 →']").click()
    page.wait_for_function("document.querySelector('#route-here').textContent.includes('목록')")
    assert page.locator("#route-shot-tabs button").count() >= 2, "내린 화면의 스크린샷을 골라 볼 수 있다"
    page.locator("#route-picks button", has_text="이용 안내").click()
    page.wait_for_function("document.querySelector('#route-here').textContent.includes('이용 안내')")
    page.locator("#route-picks button", has_text="뒤로").click()
    page.locator("[data-route-add=screenshot]").click()
    blocks = page.locator("#route-blocks li[draggable]")
    assert blocks.count() == 4
    assert "내려서 누르기" in blocks.nth(1).inner_text() and "→ S" in blocks.nth(1).inner_text()
    page.wait_for_function("document.querySelector('#route-preview summary').textContent.includes('스텝 10개')")
    page.locator("#route-preview summary").click()
    assert "보일 때까지 아래로 스크롤" in page.locator("#route-steps").inner_text()
    assert page.locator("#map-diagram .dg-edge.on").count() >= 2 and page.locator("#map-diagram .dg-node.here").count() == 1
    assert page.locator("#route-warn").inner_text().strip() == ""
    shot(page, "u23-route-built")

    # 블록을 끌어 순서를 바꾸면, 지도와 안 맞는 곳을 바로 알려 준다
    blocks.nth(0).drag_to(blocks.nth(1))
    page.wait_for_selector("#route-blocks li.broken")
    page.wait_for_function("document.querySelector('#route-warn').textContent.includes('맞지 않는 곳')")
    assert "화면의 버튼인데" in page.locator("#route-blocks li.broken").first.inner_text()
    shot(page, "u23-route-broken")
    # 되돌리기: 단추로도, 키보드로도
    assert page.locator("#route-undo").is_enabled()
    page.click("#route-undo")
    page.wait_for_function("!document.querySelector('#route-blocks li.broken')")
    # 블록 사이의 틈에 놓아도 옮겨진다
    first, second = blocks.nth(0).bounding_box(), blocks.nth(1).bounding_box()
    third = blocks.nth(2).bounding_box()
    page.mouse.move(first["x"] + 200, first["y"] + first["height"] / 2)
    page.mouse.down()
    page.mouse.move(second["x"] + 200, second["y"] + second["height"] / 2, steps=6)
    page.mouse.move(second["x"] + 200, (second["y"] + second["height"] + third["y"]) / 2, steps=6)
    page.mouse.up()
    page.wait_for_selector("#route-blocks li.broken")
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("ControlOrMeta+z")
    page.wait_for_function("!document.querySelector('#route-blocks li.broken')")
    page.wait_for_function("document.querySelector('#route-warn').textContent.trim() === ''")

    page.click("#route-save")
    page.wait_for_selector("#route-name-hint:not([hidden])")
    assert page.input_value("#route-name") == "이용 안내 다녀오기", "이름을 안 적으면 가장 깊이 들어간 화면으로 지어 준다"
    assert not (workdir / "flows" / (page.input_value("#route-name") + ".yaml")).exists()
    page.fill("#route-name", "지도-순서")
    page.keyboard.press("Enter")
    page.wait_for_selector("#route-result:not([hidden])")
    assert "scroll_to" in (workdir / "flows" / "지도-순서.yaml").read_text(encoding="utf-8")
    page.locator("#route-result button").click()
    page.wait_for_function("document.querySelector('#flow-name').value === '지도-순서'")
    assert len(steps(page)) == 10
    page.click("#run-flow")
    page.locator("#flow-result.ok", has_text="끝까지 실행됐습니다 (스텝 10개)").wait_for(timeout=90000)
    by_id = {el.id: el for el in backend.screen(udid).elements}
    assert "go-notice" not in by_id and "go-guide" in by_id, "이용 안내에 들어갔다가 내려 둔 목록으로 돌아와 있다"
    shot(page, "u23-route-run")

    # 흐름도에서 화면을 누르면 거기까지 가는 길이 순서에 담긴다
    page.click("#nav-map")
    page.wait_for_selector("#map-diagram svg .dg-node")
    page.wait_for_function("document.querySelectorAll('#route-blocks li[draggable]').length === 4", timeout=5000)  # 짜던 순서가 남아 있다
    page.locator("#map-diagram .dg-node", has_text="결과 화면").click()
    page.wait_for_function("document.querySelectorAll('#route-blocks li[draggable]').length === 2")
    assert "되돌리기" in page.locator("#toast").inner_text(), "앞서 짠 순서를 살릴 수 있다고 알려 준다"
    assert "결과 화면" in page.locator("#route-here").inner_text()
    page.check("#map-all-edges")
    assert page.locator("#map-diagram .dg-edge.extra").count() > 5
    shot(page, "u23-diagram")
    page.click("#nav-build")
    backend.launch(udid, ROUTE_BUNDLE)
    time.sleep(1.5)
    assert label_of(backend, udid, "danger-count") == "위험 동작 횟수: 0"


def test_U24_플로우를_블록으로_보고_끌어서_순서를_바꾼다(page):
    assert page.input_value("#flow-name") == "지도-순서"
    before = steps(page)
    page.locator("label", has_text="블록").first.click()
    page.wait_for_selector("#flow-blocks li[draggable]")
    blocks = page.locator("#flow-blocks li[draggable]")
    assert blocks.count() == len(before) and page.locator("#steps").is_hidden()
    text = page.locator("#flow-blocks").inner_text()
    assert "시작" in text and "끝" in text and "스크롤" in text and "기다림" in text and "기록" in text
    shot(page, "u24-flow-blocks")
    last = blocks.count() - 1
    assert "스크린샷" in blocks.nth(last).inner_text()
    blocks.nth(last).drag_to(blocks.nth(0))
    page.wait_for_function("document.querySelector('#flow-blocks li[draggable]').textContent.includes('스크린샷')")
    assert page.inner_text("#save-flow") == "저장", "순서를 바꾸면 저장할 것이 생긴다"
    page.locator("#flow-blocks").get_by_role("button", name="1번 블록 아래로").click()
    assert "스크린샷" in page.locator("#flow-blocks li[draggable]").nth(1).inner_text()
    page.locator("#flow-blocks li[draggable]").nth(2).locator("button.text").click()
    page.wait_for_selector("#steps .editor")
    assert page.locator("#flow-blocks").is_hidden(), "블록을 누르면 목록으로 돌아가 그 스텝을 고친다"
    after = steps(page)
    assert sorted(after) == sorted(before) and after != before and "스크린샷" in after[1]
    page.click("#add-scroll")
    page.wait_for_selector("#steps .editor input[id$='-max']")
    assert "보일 때까지 아래로 스크롤" in steps(page)[3], "스텝을 열어 둔 채로 더하면 그 스텝 바로 아래에 들어간다"


def test_U25_용어_풀이와_빠른_기록_그리고_저장본과_같아지면_변경_표시가_꺼진다(page, backend, udid):
    backend.launch(udid, BUNDLE)
    time.sleep(1.5)
    page.click("#nav-build")
    if page.locator("#words").is_hidden():
        page.click("#words-open")
    words = page.locator("#words").inner_text()
    assert all(w in words for w in ("스텝", "플로우", "루프", "화면 지도"))
    shot(page, "u25-words")
    page.click("#words-close")
    assert page.locator("#words").is_hidden()

    page.select_option("#flow-pick", "")
    page.wait_for_timeout(300)
    if page.locator("#confirm-dialog[open]").count():  # 앞 시나리오에서 저장하지 않은 변경
        page.click("#confirm-ok")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 0")
    page.select_option("#flow-app", BUNDLE)
    page.wait_for_timeout(2000)
    # 바깥을 누르면 동작 고르기 창이 닫힌다
    pick(page, "버튼 더하기")
    page.locator("h1").click()
    page.wait_for_selector("#popover", state="hidden")
    assert steps(page) == []
    # 빠른 기록: 누르는 즉시 눌리고 스텝이 쌓인다
    before = label_of(backend, udid, "count-label")
    page.check("#quick")
    click_center(page, page.get_by_role("button", name="버튼 더하기", exact=True))
    page.wait_for_function("document.querySelectorAll('#steps li').length === 1")
    assert page.locator("#popover").is_hidden(), "동작을 묻지 않는다"
    click_center(page, page.get_by_role("button", name="버튼 더하기", exact=True))
    page.wait_for_function("document.querySelectorAll('#steps li').length === 2")
    n = int(before.split(": ")[1])
    wait_count(backend, udid, f"횟수: {n + 2}")
    assert all(t.startswith("누르기") for t in steps(page))
    shot(page, "u25-quick")
    page.uncheck("#quick")
    # 화면에서 고른 요소로 '보일 때까지 스크롤' 스텝을 만든다 (기기는 움직이지 않는다)
    pick(page, "버튼 초기화")
    act(page, "보일 때까지 아래로 스크롤")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 3")
    assert "보일 때까지 아래로 스크롤" in steps(page)[2]
    wait_count(backend, udid, f"횟수: {n + 2}")
    # 열어 둔 스텝 아래에 쉬기를 넣는다
    page.locator("#steps .text").nth(0).click()
    page.wait_for_selector("#steps .editor")
    page.click("#add-sleep")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 4")
    assert "쉬기" in steps(page)[1], steps(page)
    # 스텝의 ＋를 누르고 더하면 그 스텝 아래에 들어간다
    page.get_by_role("button", name="3번 스텝 아래에 넣기").click()
    assert "3번 아래에 넣기" in page.inner_text("#insert-at")
    page.click("#add-shot")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 5")
    assert "스크린샷" in steps(page)[3] and page.locator("#insert-at").is_hidden(), steps(page)

    page.fill("#flow-name", "빠른 기록")
    page.click("#save-flow")
    page.wait_for_function("document.querySelector('#save-flow').textContent === '저장됨'")
    # 스텝을 지웠다가 되돌리면 저장본과 같아지므로 '저장 안 된 변경' 표시가 꺼진다
    page.get_by_role("button", name="1번 스텝 삭제").click()
    page.wait_for_selector("#flow-dirty:not([hidden])")
    page.click("#flow-undo")
    page.wait_for_function("document.querySelectorAll('#steps li').length === 5")
    assert page.locator("#flow-dirty").is_hidden() and page.inner_text("#save-flow") == "저장됨"


def test_U26_찍은_스크린샷과_비슷한_요소_후보와_지운_루프의_기록을_화면에서_본다(page, backend, udid, workdir):
    (workdir / "flows").mkdir(exist_ok=True)
    (workdir / "flows" / "찍기.yaml").write_text(
        f"app: {BUNDLE}\nsteps:\n- launch\n- tap: {{id: add-button}}\n- wait_visible: {{id: count-label}}\n"
        "- screenshot: 더한 뒤\n", encoding="utf-8")
    (workdir / "flows" / "오타.yaml").write_text(
        f"app: {BUNDLE}\nsteps:\n- launch\n- tap: {{label: 더 하기, timeout: 1}}\n", encoding="utf-8")
    page.wait_for_timeout(1800)
    page.click("#nav-loops")
    for flow, name in (("찍기", "찍는 루프"), ("오타", "오타 루프")):
        page.click("#new-loop")
        page.wait_for_selector("#loop-dialog[open]")
        page.select_option("#lf-flow", flow)
        page.fill("#lf-times", "2" if flow == "찍기" else "1")
        page.fill("#lf-name", name)
        page.click("#lf-save-start")
        page.locator(".card", has_text=name).locator(".pill.done, .pill.failed").wait_for(timeout=40000)
    card = page.locator(".card", has_text="찍는 루프")
    card.get_by_role("button", name="찍은 스크린샷 2장").click()
    card.locator(".shots-row img").first.wait_for()
    page.wait_for_function("[...document.querySelectorAll('.shots-row img')].every((i) => i.complete && i.naturalWidth > 100)")
    assert card.locator(".shots-row img").count() == 2
    assert card.locator(".shots-row figcaption").all_inner_texts() == ["1회차 · 더한 뒤", "2회차 · 더한 뒤"]
    card.locator(".shot-thumb").nth(1).click()
    card.locator("img.failshot").wait_for()  # 누르면 그 자리에서 크게 보인다
    shot(page, "u26-shots")
    # 실패한 루프: 그때 화면에 있던 비슷한 요소를 단추로 내놓는다
    bad = page.locator(".card", has_text="오타 루프")
    bad.get_by_role("button", name="플로우 열어 고치기").click()
    if page.locator("#confirm-dialog[open]").count():
        page.click("#confirm-ok")
    page.wait_for_selector("#view-build:not([hidden])")
    result = page.locator("#flow-result")
    assert "비슷한 것이 있었습니다" in result.inner_text()
    shot(page, "u26-similar")
    result.get_by_role("button", name="“더하기”", exact=False).click()
    page.wait_for_function("document.querySelector('#steps').textContent.includes('add-button')")
    # 루프를 지워도 마지막 실행은 화면에 남는다
    page.click("#nav-loops")
    card.get_by_role("button", name="삭제").click()
    page.wait_for_selector("#confirm-dialog[open]")
    assert "지운 루프의 지난 실행" in page.locator("#confirm-dialog").inner_text()
    page.click("#confirm-ok")
    gone = page.locator(".orphans")
    gone.wait_for(timeout=10000)
    page.wait_for_function("document.querySelector('.orphans').textContent.includes('찍는 루프')", timeout=10000)
    assert "찍는 루프" in gone.inner_text() and "성공 2" in gone.inner_text()
    mine = gone.locator("li", has_text="찍는 루프")  # 앞 시나리오에서 지운 루프도 함께 나온다
    mine.get_by_role("button", name="찍은 스크린샷 2장").click()
    mine.locator(".shots-row img").first.wait_for()
    mine.get_by_role("button", name="로그 보기").click()
    mine.locator(".log", has_text="끝:").wait_for(timeout=10000)
    assert "2회차 성공" in mine.locator(".log").inner_text(), "지운 루프의 로그도 끝까지 볼 수 있다"
    shot(page, "u26-orphans")


def test_U27_지도를_다시_만들어도_짜던_순서를_옮겨_온다(page):
    page.click("#nav-map")
    page.wait_for_selector("#map-mode:not([hidden])")  # 앞 시나리오가 흐름도 보기로 두었으면 카드는 숨어 있다
    page.locator("#map-mode label", has_text="흐름도와 순서 짜기").click()
    page.wait_for_selector("#map-diagram svg .dg-node")
    if page.locator("#route-clear").is_enabled():
        page.click("#route-clear")
    page.locator("#route-spots .spot[title^='목록 →']").click()
    page.wait_for_function("document.querySelector('#route-here').textContent.includes('목록')")
    page.locator("#route-picks button", has_text="이용 안내").click()
    page.locator("[data-route-add=sleep]").click()
    page.wait_for_function("document.querySelectorAll('#route-blocks li[draggable]').length === 3")
    before = page.locator("#route-blocks li[draggable]").all_inner_texts()
    # 지도를 다시 만든 것처럼: 화면 번호가 밀리고 지도의 시작 시각이 달라진다
    page.evaluate("""() => {
      const doc = M.doc, last = doc.screens.length + 1;
      const rename = (id) => (id === "S1" ? id : /^S\\d+$/.test(id) ? "S" + (last + 2 - Number(id.slice(1))) : id);
      for (const s of doc.screens) {
        s.id = rename(s.id);
        for (const a of s.actions) a.result = rename(a.result);
        for (const e of s.path) e.to = rename(e.to);
      }
      doc.started = doc.started + 1;
      renderMap(doc);
    }""")
    page.wait_for_function("document.querySelector('#toast').textContent.includes('옮겨 왔습니다')")
    after = page.locator("#route-blocks li[draggable]")
    assert after.count() == 3 and page.locator("#route-blocks li.broken").count() == 0
    assert "이용 안내" in after.nth(1).inner_text() and "이용 안내" in before[1]
    assert page.locator("#route-warn").inner_text().strip() == ""
    shot(page, "u27-draft-moved")
    page.reload()  # 손댄 지도를 버리고 서버의 지도로 돌아간다
    page.wait_for_selector("#map-mode:not([hidden])", timeout=20000)


def test_U22_진행_중에_자바스크립트_오류가_없었다(page):
    assert page.errors == []
