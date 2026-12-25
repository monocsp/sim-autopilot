"""에이전트가 쓰는 명령줄: --json, do, flow add/check, guide."""

from __future__ import annotations

import io
import json

import pytest

from test_cli import TAP_ADD, backend, cli  # noqa: F401  (픽스처)

FLOW_YAML = "app: dev.simap.demo\nsteps:\n  - launch\n  - tap: {id: add-button}\n"


def out_json(result) -> dict:
    lines = result.out.strip().splitlines()
    assert len(lines) == 1, f"stdout은 JSON 한 줄이어야 한다:\n{result.out}"
    return json.loads(lines[0])


def test_json을_붙이면_stdout은_JSON_한_줄뿐이다(cli):
    r = cli("--json", "devices")
    doc = out_json(r)
    assert r.code == 0 and doc["ok"] is True and doc["exit"] == 0
    assert doc["devices"] and "udid" in doc["devices"][0]
    assert r.err == "", "표는 내지 않는다"


def test_json은_명령_뒤에_붙여도_된다(cli):
    assert out_json(cli("devices", "--json"))["ok"] is True


def test_json_없이는_출력이_전과_같다(cli):
    r = cli("devices")
    assert "UDID" in r.out and not r.out.lstrip().startswith("{")


def test_실패하면_ok가_false이고_error에_이유가_있다(cli):
    r = cli("--json", "flow", "show", "없는플로우")
    doc = out_json(r)
    assert r.code == 1 and doc == {"ok": False, "exit": 1, "error": doc["error"]}
    assert "없는플로우" in doc["error"]


def test_인자가_틀리면_JSON으로도_종료_코드_2를_알린다(cli):
    r = cli("--json", "없는명령")
    doc = out_json(r)
    assert r.code == 2 and doc["ok"] is False and doc["exit"] == 2


def test_tree는_요소마다_번호와_셀렉터를_준다(cli):
    doc = out_json(cli("--json", "tree"))
    add = next(e for e in doc["elements"] if e["id"] == "add-button")
    assert add["selector"] == {"id": "add-button"} and len(add["frame"]) == 4
    assert doc["screen"]["w"] > 0


def test_tree의_shot은_스크린샷을_저장하고_경로를_알린다(cli, tmp_path):
    shot = tmp_path / "a" / "now.png"
    doc = out_json(cli("--json", "tree", "--shot", str(shot)))
    assert doc["screenshot"] == str(shot.resolve())


def test_do는_스텝_하나를_바로_실행한다(cli, backend):
    before = backend.count
    doc = out_json(cli("--json", "do", "tap: {id: add-button}"))
    assert doc["ok"] and doc["step"] == {"tap": {"id": "add-button"}}
    assert backend.count == before + 1


def test_do는_JSON_문법도_받는다(cli, backend):
    before = backend.count
    assert out_json(cli("--json", "do", '{"tap": {"id": "add-button"}}'))["ok"]
    assert backend.count == before + 1


def test_do가_요소를_못_찾으면_1이고_다시_누르지_않는다(cli, backend):
    before = backend.count
    r = cli("--json", "do", "tap: 없는버튼", "--timeout", "0.05")
    assert r.code == 1 and "없는버튼" in out_json(r)["error"]
    assert backend.count == before


@pytest.mark.parametrize("step, word", [("jump: 1", "알 수 없는 동작"), ("launch", "어떤 앱"), ("screenshot: a", "tree --shot")])
def test_do는_틀린_스텝을_기기를_건드리기_전에_거절한다(cli, step, word):
    r = cli("--json", "do", step)
    assert r.code == 1 and word in out_json(r)["error"]


def test_do가_끝나면_기기_잠금이_풀려_있다(cli):
    assert out_json(cli("--json", "do", "tap: {id: add-button}"))["ok"]
    assert out_json(cli("--json", "do", "tap: {id: add-button}"))["ok"]


def test_flow_check는_저장하지_않고_문법만_본다(cli, ws, tmp_path):
    path = tmp_path / "더하기.yaml"
    path.write_text(FLOW_YAML, encoding="utf-8")
    doc = out_json(cli("--json", "flow", "check", str(path)))
    assert doc["ok"] and doc["flow"]["name"] == "더하기" and len(doc["labels"]) == 2
    assert ws.flow_names() == []


def test_flow_check는_틀린_스텝의_번호를_알린다(cli, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("steps:\n  - tap: 더하기\n  - jump: 1\n", encoding="utf-8")
    r = cli("--json", "flow", "check", str(path))
    assert r.code == 1 and "2번 스텝" in out_json(r)["error"]


def test_flow_add는_저장하고_run으로_돌릴_수_있다(cli, ws, backend, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text(FLOW_YAML, encoding="utf-8")
    doc = out_json(cli("--json", "flow", "add", str(path), "--name", "더하기"))
    assert doc["ok"] and ws.flow_names() == ["더하기"] and doc["path"].endswith("더하기.yaml")
    run = out_json(cli("--json", "run", "더하기", "--times", "2"))
    assert run["ok"] and run["run"]["status"] == "done" and run["run"]["ok"] == 2 and run["run"]["failures"] == []


def test_flow_add는_같은_이름을_force_없이_덮어쓰지_않는다(cli, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text(FLOW_YAML, encoding="utf-8")
    assert cli("flow", "add", str(path)).code == 0
    r = cli("--json", "flow", "add", str(path))
    assert r.code == 1 and "--force" in out_json(r)["error"]
    assert cli("flow", "add", str(path), "--force").code == 0


def test_flow_add는_표준_입력도_받는다(cli, ws, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(FLOW_YAML))
    assert out_json(cli("--json", "flow", "add", "-", "--name", "입력"))["ok"]
    assert ws.flow_names() == ["입력"]


def test_launch가_맨_앞이_아니면_참고로_알린다(cli, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("steps:\n  - tap: {id: add-button}\n", encoding="utf-8")
    notes = out_json(cli("--json", "flow", "check", str(path)))["notes"]
    assert "launch" in notes[0] and "확인이 없습니다" in notes[1]


def test_확인으로_끝나는_플로우에는_참고가_없다(cli, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text(FLOW_YAML + "  - expect_text: {id: count-label, contains: 횟수}\n", encoding="utf-8")
    assert out_json(cli("--json", "flow", "check", str(path)))["notes"] == []


def test_조작_바로_뒤의_스크린샷을_알린다(cli, tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text(FLOW_YAML + "  - screenshot: 끝\n", encoding="utf-8")
    assert any("스크린샷" in n for n in out_json(cli("--json", "flow", "check", str(path)))["notes"])


def test_do의_tree는_실행한_뒤의_화면을_함께_준다(cli):
    doc = out_json(cli("--json", "do", "tap: {id: add-button}", "--tree"))
    label = next(e for e in doc["elements"] if e["id"] == "count-label")
    assert "1" in (label["label"] or label["value"]) and label["on_screen"] is True


def test_루프_명령도_무엇을_했는지_JSON으로_준다(cli):
    cli.flow("f")
    doc = out_json(cli("--json", "loop", "add", "L", "--flow", "f", "--times", "3"))
    assert doc["loop"]["name"] == "L" and doc["loop"]["flow"] == "f" and doc["loop"]["times"] == 3
    assert out_json(cli("--json", "loop", "show", "L"))["runs"] == []
    assert out_json(cli("--json", "loop", "rm", "L"))["removed"] == "L"


def test_devices의_booted는_켜진_기기만_준다(cli):
    assert all(d["booted"] for d in out_json(cli("--json", "devices", "--booted"))["devices"])


def test_run이_실패하면_어느_스텝인지와_기록_폴더를_준다(cli):
    cli.flow("f", [TAP_ADD, {"do": "expect_text", "target": {"id": "count-label"}, "equals": "횟수: 99", "timeout": 0.05}])
    r = cli("--json", "run", "f")
    run = out_json(r)["run"]
    assert r.code == 1 and run["status"] == "failed"
    assert run["failures"][0]["step"] == 2 and "횟수" in run["failures"][0]["error"]
    assert run["run_dir"]


def test_status와_ls는_루프의_마지막_실행을_준다(cli):
    cli.flow("f")
    assert cli("loop", "add", "L", "--flow", "f", "--times", "1").code == 0
    assert out_json(cli("--json", "ls"))["loops"][0]["run"] is None
    assert cli("start", "L").code == 0
    assert out_json(cli("--json", "status", "L"))["run"]["status"] == "done"
    assert out_json(cli("--json", "ls"))["loops"][0]["run"]["ok"] == 1


def test_guide_flow는_플로우를_쓰는_데_필요한_절만_찍는다(cli):
    out = cli("guide", "flow").out
    assert "## 4. 플로우 쓰기" in out and "## 2. 화면 읽기" in out and "## 규칙" in out
    for hidden in ("simap auto", "auto run", "## 5.", "## 6.", "## 7.", "loop add"):
        assert hidden not in out, hidden


def test_guide는_안내를_찍는다(cli):
    r = cli("guide")
    assert r.code == 0 and "--json" in r.out and "flow add" in r.out


def test_status의_wait는_끝난_실행을_바로_돌려준다(cli):
    cli.flow("f")
    assert cli("loop", "add", "L", "--flow", "f", "--times", "1").code == 0
    assert cli("start", "L").code == 0
    assert out_json(cli("--json", "status", "L", "--wait", "5"))["run"]["status"] == "done"


def test_실패_기록의_파일은_절대_경로로도_준다(cli):
    cli.flow("f", [{"do": "tap", "target": {"label": "없는버튼"}, "timeout": 0.05}])
    failure = out_json(cli("--json", "run", "f"))["run"]["failures"][0]
    assert failure["elements_path"].startswith("/") and failure["elements_path"].endswith(failure["elements"])


def test_실패하면_비슷한_요소를_후보로_준다(cli):
    cli.flow("f", [{"do": "tap", "target": {"label": "더 하기"}, "timeout": 0.05}])
    failure = out_json(cli("--json", "run", "f"))["run"]["failures"][0]
    assert failure["target"] == {"label": "더 하기"}
    assert failure["candidates"][0]["selector"] == {"id": "add-button"}


def test_전혀_다른_이름에는_후보를_내지_않는다(cli):
    cli.flow("f", [{"do": "tap", "target": {"label": "zzzzqqqq"}, "timeout": 0.05}])
    assert out_json(cli("--json", "run", "f"))["run"]["failures"][0]["candidates"] == []


def test_run은_마지막_회차의_스텝별_기록과_읽은_값을_준다(cli):
    cli.flow("f", [TAP_ADD, {"do": "expect_text", "target": {"id": "count-label"}, "contains": "횟수"}])
    steps = out_json(cli("--json", "run", "f", "--times", "2"))["run"]["last_steps"]
    assert [s["result"] for s in steps] == ["ok", "ok"] and steps[0]["step"] == 1
    assert steps[1]["read"].startswith("횟수: ") and "seconds" in steps[1]


def test_실패한_스텝은_기록에_이유와_함께_남는다(cli):
    cli.flow("f", [TAP_ADD, {"do": "tap", "target": {"label": "없는버튼"}, "timeout": 0.05}])
    steps = out_json(cli("--json", "run", "f"))["run"]["last_steps"]
    assert steps[1]["result"] == "fail" and "없는버튼" in steps[1]["error"]


@pytest.fixture
def mapped(cli, ws):
    """탐색을 마친 지도가 있는 작업 폴더."""
    from simap import explore
    from test_explore import simple_app
    from fakes import UDID

    explore.Explorer(simple_app(), UDID, "dev.fake.app", explore.map_dir(ws, "dev.fake.app"),
                     options=explore.Options(), sleep=lambda s: None).run()
    return cli


def test_map_show의_brief는_화면_목록과_누르지_않은_것을_준다(mapped):
    doc = out_json(mapped("--json", "map", "show", "--brief"))
    assert [s["title"] for s in doc["screens"]] == ["홈", "프로필", "편집"] and doc["complete"] is True
    assert doc["screens"][2]["path"] == "프로필 → 편집"
    wipe = next(s for s in doc["skipped"] if s["label"] == "전체 삭제")
    assert "위험" in wipe["reason"] and wipe["screen"] == "S1"
    assert wipe["kind"] == "danger" and wipe["word"] == "삭제" and doc["pending"] == []
    assert {s["label"]: s["kind"] for s in doc["skipped"]}["알림 받기"] == "switch"
    assert "map" not in doc, "brief에는 지도 전체를 싣지 않는다"


def test_map_show의_screen은_화면_하나만_준다(mapped):
    doc = out_json(mapped("--json", "map", "show", "--screen", "프로필"))
    assert doc["screen"]["title"] == "프로필" and doc["screen"]["path_text"] == "프로필"
    assert {a["label"] for a in doc["screen"]["actions"]} == {"뒤로", "편집"}
    r = mapped("--json", "map", "show", "--screen", "없는화면")
    assert r.code == 1 and "없는화면" in out_json(r)["error"]


def test_map_show는_전체_지도에도_요약을_붙인다(mapped):
    doc = out_json(mapped("--json", "map", "show"))
    assert len(doc["map"]["screens"]) == 3 and len(doc["screens"]) == 3


def test_json이_아니면_map_show의_screen은_그_화면만_찍는다(mapped):
    r = mapped("map", "show", "--screen", "S2")
    assert r.code == 0 and "프로필" in r.out and "S3  편집" not in r.out


def test_한도에_걸려_못_눌러_본_것이_있으면_complete가_아니다(cli, ws):
    from simap import explore
    from test_explore import simple_app
    from fakes import UDID

    explore.Explorer(simple_app(), UDID, "dev.fake.app", explore.map_dir(ws, "dev.fake.app"),
                     options=explore.Options(max_actions=1), sleep=lambda s: None).run()
    doc = out_json(cli("--json", "map", "show", "--brief"))
    assert doc["complete"] is False and (doc["pending"] or doc["stats"]["pending"] or "한도" in doc["stop_reason"])


def test_flow_show는_YAML_원문을_준다(cli):
    import yaml

    cli.flow("f")
    doc = out_json(cli("--json", "flow", "show", "f"))
    assert yaml.safe_load(doc["yaml"])["steps"] == [{"tap": {"id": "add-button"}}]


def test_do_launch의_tree는_화면이_그대로면_stale을_붙인다(cli, monkeypatch):
    monkeypatch.setattr("simap.cli.time.sleep", lambda s: None)
    ticks = iter(range(0, 1000, 2))
    monkeypatch.setattr("simap.cli.time.monotonic", lambda: next(ticks))
    doc = out_json(cli("--json", "do", "launch: dev.simap.demo", "--tree"))
    assert doc["ok"] and doc["stale"] is True and doc["elements"]
