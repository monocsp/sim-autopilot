"""로컬 웹 서버(JSON API) 테스트. 실제 시뮬레이터·브라우저·별도 프로세스 없이 돈다."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

import pytest

from fakes import CounterApp, FakeBackend, UDID, make_el
from simap import flow as flowmod, loops as loopmod
from simap.server import make_server

FAST = {"poll": 0.01, "settle": 0.0, "launch_settle": 0.0}
TAP_ADD = {"do": "tap", "target": {"id": "add-button"}}
ENDLESS_MESSAGE = "조건이 끝내 충족되지 않으면 루프가 끝나지 않습니다. 최대 횟수나 최대 실행 시간을 함께 정하세요"


class Reply:
    def __init__(self, status: int, headers, body: bytes):
        self.status = status
        self.headers = headers
        self.body = body

    @property
    def ctype(self) -> str:
        return self.headers.get("Content-Type", "")

    @property
    def json(self):
        return json.loads(self.body)

    @property
    def error(self) -> str:
        return self.json["error"]


class Client:
    """urllib로 서버에 요청한다. 기본으로 X-Simap 헤더를 붙인다."""

    def __init__(self, port: int):
        self.port = port
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method, path, body=None, *, raw=None, headers=None, simap=True) -> Reply:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        if simap:
            req.add_header("X-Simap", "1")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with self.opener.open(req, timeout=5) as r:
                return Reply(r.status, r.headers, r.read())
        except urllib.error.HTTPError as e:
            return Reply(e.code, e.headers, e.read())

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, {} if body is None and "raw" not in kw else body, **kw)

    def put(self, path, body, **kw):
        return self.request("PUT", path, body, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)

    def state(self) -> dict:
        return self.get("/api/state").json

    def wait_run(self, run_id: str, until=lambda s: s["status"] not in loopmod.ACTIVE, timeout=5.0) -> dict:
        end = time.monotonic() + timeout
        while True:
            detail = self.get(f"/api/runs/{run_id}").json
            if until(detail["state"]):
                return detail
            assert time.monotonic() < end, f"실행이 기대한 상태가 되지 않음: {detail['state']}"
            time.sleep(0.01)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def backend():
    return CounterApp()


@pytest.fixture
def spawned(ws, backend, monkeypatch):
    """spawn_run을 별도 프로세스 대신 스레드에서 execute_run을 부르는 가짜로 바꾼다."""
    threads: list[threading.Thread] = []

    def fake_spawn(ws_, run_id):
        t = threading.Thread(
            target=loopmod.execute_run, args=(ws_, run_id, backend),
            kwargs={"runner_options": FAST}, daemon=True,
        )
        threads.append(t)
        t.start()
        return os.getpid()

    monkeypatch.setattr(loopmod, "spawn_run", fake_spawn)
    yield threads
    if ws.runs_dir.exists():  # 아직 도는 실행이 있으면 바로 멈춘다
        for d in ws.runs_dir.iterdir():
            if d.is_dir():
                (d / "stop").write_text("now", encoding="utf-8")
    for t in threads:
        t.join(3)


@pytest.fixture
def client(ws, backend, spawned):
    server = make_server(ws, backend, port=free_port())
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield Client(server.server_address[1])
    server.shutdown()
    server.server_close()
    thread.join(3)


def save_flow(ws, name="f", steps=(TAP_ADD,), **doc):
    ws.save_flow(flowmod.flow_from_dict(name, {"steps": list(steps), **doc}))


def save_loop(ws, name="반복", **doc):
    ws.save_loop(loopmod.loop_from_doc(name, {"flow": "f", "times": 3, **doc}))


def outside_files(ws) -> set:
    """작업 폴더 바깥(임시 폴더 안)에 생긴 파일들."""
    base = ws.root.parent
    return {p for p in base.rglob("*") if p.is_file() and ws.root not in p.parents}


# 1. 보안 -----------------------------------------------------------------

@pytest.mark.parametrize("host", ["evil.example", "evil.example:{port}", "127.0.0.1", "127.0.0.1:{other}", "localhost"])
def test_Host_헤더가_로컬_주소와_포트가_아니면_403(client, host):
    r = client.get("/api/state", headers={"Host": host.format(port=client.port, other=client.port + 1)})
    assert r.status == 403
    assert r.error == "허용되지 않은 주소입니다"


def test_Host_헤더가_다르면_첫_화면도_403(client):
    assert client.get("/", headers={"Host": "evil.example"}).status == 403


@pytest.mark.parametrize("host", ["127.0.0.1:{port}", "localhost:{port}"])
def test_Host_헤더가_127_0_0_1이나_localhost와_포트면_허용(client, host):
    assert client.get("/api/state", headers={"Host": host.format(port=client.port)}).status == 200


def test_X_Simap_헤더_없는_POST_act는_403이고_시뮬레이터를_건드리지_않는다(client, backend):
    r = client.post("/api/act", {"step": TAP_ADD}, simap=False)
    assert r.status == 403
    assert r.error == "허용되지 않은 요청입니다"
    assert backend.calls == []
    assert backend.screen_calls == 0


def test_X_Simap_헤더_값이_1이_아니면_403(client, backend):
    r = client.post("/api/act", {"step": TAP_ADD}, simap=False, headers={"X-Simap": "0"})
    assert r.status == 403
    assert backend.calls == []


def test_X_Simap_헤더_없는_PUT_DELETE_POST는_모두_403이고_아무것도_바뀌지_않는다(client, ws):
    save_flow(ws)
    save_loop(ws)
    assert client.put(f"/api/flows/{quote('새것')}", {"steps": [TAP_ADD]}, simap=False).status == 403
    assert client.put(f"/api/loops/{quote('새루프')}", {"flow": "f", "times": 1}, simap=False).status == 403
    assert client.delete("/api/flows/f", simap=False).status == 403
    assert client.delete(f"/api/loops/{quote('반복')}", simap=False).status == 403
    assert client.post(f"/api/loops/{quote('반복')}/start", simap=False).status == 403
    assert client.post("/api/flows/f/run", simap=False).status == 403
    assert ws.flow_names() == ["f"]
    assert list(ws.loops()) == ["반복"]
    assert ws.runs() == []


def test_GET은_X_Simap_헤더_없이도_된다(client):
    assert client.get("/api/state", simap=False).status == 200


@pytest.fixture
def failed_run(client, ws) -> str:
    """실패해서 스크린샷(fail-0001.png)이 남은 실행의 ID."""
    save_flow(ws, "깨짐", [{"do": "tap", "target": {"id": "missing"}}], timeout=0.03)
    save_loop(ws, "깨진루프", flow="깨짐", times=2)
    run_id = client.post(f"/api/loops/{quote('깨진루프')}/start").json["run_id"]
    detail = client.wait_run(run_id)
    assert detail["state"]["status"] == "failed"
    return run_id


def test_실행_기록의_png_파일은_image_png로_내려준다(client, failed_run):
    state = client.get(f"/api/runs/{failed_run}").json["state"]
    assert state["failures"][0]["screenshot"] == "fail-0001.png"
    r = client.get(f"/api/runs/{failed_run}/file/fail-0001.png")
    assert r.status == 200
    assert r.ctype == "image/png"
    assert r.body.startswith(b"\x89PNG")


def test_실패한_순간의_화면_요소_목록은_볼_수_있다(client, failed_run, ws):
    r = client.get(f"/api/runs/{failed_run}/file/fail-0001.json")
    assert r.status == 200
    assert r.ctype.startswith("application/json")
    assert any(el["id"] == "count-label" for el in r.json)


@pytest.mark.parametrize("fname", ["state.json", "snapshot.json", "events.jsonl", "flow.yaml"])
def test_실행_기록에서_스크린샷과_실패_요소_목록_말고는_거부한다(client, failed_run, ws, fname):
    assert (ws.run_dir(failed_run) / fname).exists()
    r = client.get(f"/api/runs/{failed_run}/file/{fname}")
    assert r.status == 400
    assert r.error == "볼 수 없는 파일입니다"


def test_실행_기록_파일_이름으로_경로를_탈출할_수_없다(client, failed_run, ws):
    secret = ws.runs_dir / "secret.png"  # 실행 폴더 바로 바깥
    secret.write_bytes(b"\x89PNG-secret")
    for fname in ("..%2Fsecret.png", "..%2Fstate.json", "sub%2F..%2F..%2Fsecret.png", "%2E%2E%2Fsecret.png"):
        r = client.get(f"/api/runs/{failed_run}/file/{fname}")
        assert r.status == 400, fname
        assert b"secret" not in r.body


def test_실행_ID로_경로를_탈출할_수_없다(client, failed_run, ws):
    (ws.root / "top.png").write_bytes(b"\x89PNG-secret")
    (ws.runs_dir.parent / "mid.png").write_bytes(b"\x89PNG-secret")
    for path in ("/api/runs/%2E%2E/file/mid.png", "/api/runs/..%2F../file/top.png", "/api/runs/..%2F..%2Fflows"):
        r = client.get(path)
        assert r.status == 400, path
        assert b"secret" not in r.body


def test_실행_기록에_없는_png는_400(client, failed_run):
    r = client.get(f"/api/runs/{failed_run}/file/nope.png")
    assert r.status == 400
    assert r.error == "파일이 없습니다"


@pytest.mark.parametrize("name", ["../x", "..", "a/b", "/abs", ".hidden", "x" * 61])
def test_플로우_이름이_잘못되면_400이고_작업_폴더_밖에_파일이_생기지_않는다(client, ws, name):
    before = outside_files(ws)
    r = client.put(f"/api/flows/{quote(name, safe='')}", {"steps": [TAP_ADD]})
    assert r.status == 400
    assert "플로우 이름" in r.error
    assert outside_files(ws) == before
    assert ws.flow_names() == []
    assert client.post(f"/api/flows/{quote(name, safe='')}/run", {"steps": [TAP_ADD]}).status == 400
    assert outside_files(ws) == before


@pytest.mark.parametrize("name", ["../x", "..", "a/b", ".hidden"])
def test_루프_이름이_잘못되면_400이고_작업_폴더_밖에_파일이_생기지_않는다(client, ws, name):
    save_flow(ws)
    save_loop(ws, "원본")
    before = outside_files(ws)
    r = client.put(f"/api/loops/{quote(name, safe='')}", {"create": True, "flow": "f", "times": 2})
    assert r.status == 400
    assert "루프 이름" in r.error
    r = client.post(f"/api/loops/{quote('원본')}/copy", {"new_name": name})
    assert r.status == 400
    assert "루프 이름" in r.error
    assert outside_files(ws) == before
    assert list(ws.loops()) == ["원본"]


def test_GET_DELETE로_작업_폴더_밖의_플로우를_가리킬_수_없다(client, ws):
    outer = ws.root.parent / "x.yaml"
    outer.write_text("steps:\n- tap: 비밀\n", encoding="utf-8")
    assert client.get("/api/flows/..%2Fx").status == 400
    assert client.delete("/api/flows/..%2Fx").status == 400
    assert outer.exists()


def test_API로_작업_폴더_밖의_yaml_파일을_읽을_수_없다(client, ws):
    outer = ws.root.parent / "outer.yaml"
    outer.write_text("steps:\n- tap: 비밀버튼\n", encoding="utf-8")
    r = client.get(f"/api/flows/{quote(str(outer), safe='')}")
    assert r.status == 400
    assert "비밀버튼" not in r.body.decode()


def test_API로_작업_폴더_밖의_yaml을_가리키는_루프를_만들_수_없다(client, ws):
    outer = ws.root.parent / "outer.yaml"
    outer.write_text("steps:\n- tap: 비밀버튼\n", encoding="utf-8")
    r = client.put("/api/loops/escape", {"create": True, "flow": str(outer), "times": 1})
    assert r.status == 400
    assert ws.loops() == {}


# 2. 첫 화면과 state --------------------------------------------------------

def test_첫_화면은_HTML이다(client):
    r = client.get("/")
    assert r.status == 200
    assert r.ctype.startswith("text/html")
    assert b"<html" in r.body.lower()


def test_state는_workspace_devices_device_flows_loops를_준다(client, ws):
    save_flow(ws, "f", [TAP_ADD, {"do": "sleep", "seconds": 1}], app="dev.fake.app")
    save_loop(ws, "반복", times=3, pause=1)
    r = client.get("/api/state")
    assert r.status == 200
    assert r.ctype.startswith("application/json")
    s = r.json
    assert s["workspace"] == str(ws.root)
    assert [d["udid"] for d in s["devices"]] == [UDID, "FAKE-0002"]  # 켜진 기기가 먼저
    assert s["devices"][0] == {"udid": UDID, "name": "Fake Phone", "os": "iOS 27.0", "booted": True}
    assert s["device"] == UDID
    assert s["busy"] is None
    assert s["flows"] == [{"name": "f", "steps": 2, "app": "dev.fake.app"}]
    assert len(s["loops"]) == 1
    loop = s["loops"][0]
    assert (loop["name"], loop["flow"], loop["times"], loop["pause"]) == ("반복", "f", 3, 1.0)
    assert loop["rule"] == "3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤"
    assert loop["run"] is None
    assert s["loops_error"] is None


def test_빈_작업_폴더의_state는_빈_목록이다(client):
    s = client.state()
    assert s["flows"] == []
    assert s["loops"] == []


def test_켜진_기기가_하나면_자동으로_선택된다(client):
    assert client.state()["device"] == UDID


def test_켜진_기기가_둘이면_자동_선택하지_않는다(client, backend):
    backend.device_list[1]["booted"] = True
    assert client.state()["device"] is None


def test_켜진_기기가_없으면_device는_null이다(client, backend):
    backend.device_list[0]["booted"] = False
    assert client.state()["device"] is None


def test_POST_device로_꺼진_기기를_고르면_켜고_선택한다(client, backend):
    backend.device_list[0]["booted"] = False
    r = client.post("/api/device", {"udid": "FAKE-0002"})
    assert r.status == 200
    assert r.json == {"device": "FAKE-0002"}
    assert ("boot", "FAKE-0002") in backend.calls
    assert client.state()["device"] == "FAKE-0002"


def test_깨진_플로우_파일은_state에서_error로_표시되고_나머지는_정상이다(client, ws):
    save_flow(ws)
    (ws.flows_dir / "bad.yaml").write_text("steps:\n- fly: 1\n", encoding="utf-8")
    flows = {f["name"]: f for f in client.state()["flows"]}
    assert flows["f"] == {"name": "f", "steps": 1, "app": None}
    assert "알 수 없는 동작" in flows["bad"]["error"]


def test_screen_png와_apps_조회(client):
    r = client.get("/api/screen.png")
    assert r.status == 200
    assert r.ctype == "image/png"
    assert r.body.startswith(b"\x89PNG")
    assert client.get("/api/apps").json == {"apps": [{"bundle": "dev.fake.app", "name": "Fake", "user": True}]}


def test_POST_install은_백엔드에_설치를_맡기고_번들_ID를_준다(client, backend):
    r = client.post("/api/install", {"path": " /tmp/Demo.app "})
    assert r.json == {"bundle": "dev.fake.app"}
    assert backend.calls == [("install", UDID, "/tmp/Demo.app")]


# 3. 요소 ------------------------------------------------------------------

def test_elements는_요소마다_추천_셀렉터와_문구와_안정성을_붙인다(client):
    r = client.get("/api/elements")
    assert r.status == 200
    data = r.json
    assert (data["w"], data["h"]) == (400, 800)
    by_id = {e["id"]: e for e in data["elements"]}
    assert set(by_id) == {"count-label", "add-button", "reset-button", "confirm-left", "confirm-right"}
    add = by_id["add-button"]
    assert add["selector"] == {"id": "add-button"}
    assert add["selector_text"] == "#add-button"
    assert add["stability"] == "stable"
    assert (add["label"], add["type"], add["x"], add["y"], add["w"], add["h"]) == ("더하기", "Button", 150, 380, 100, 34)
    for e in data["elements"]:
        assert e["selector"] and e["selector_text"] and e["stability"]


def test_elements에서_두_확인_버튼은_서로_다른_셀렉터를_받는다(client):
    els = [e for e in client.get("/api/elements").json["elements"] if e["label"] == "확인"]
    assert len(els) == 2
    assert els[0]["selector"] == {"id": "confirm-left"}
    assert els[1]["selector"] == {"id": "confirm-right"}
    assert els[0]["selector_text"] != els[1]["selector_text"]


class TestIdNoneElements:
    @pytest.fixture
    def backend(self):
        return FakeBackend([
            make_el("확인", x=10, y=10),
            make_el("확인", x=10, y=100),
            make_el("하나뿐", x=10, y=200),
            make_el(None, type="Image", x=10, y=300),
            make_el("화면 밖", id="off", x=10, y=2000),
        ])

    def test_id가_없는_같은_라벨_요소는_순번으로_구분하고_안정성은_order다(self, client):
        els = client.get("/api/elements").json["elements"]
        assert [e["selector"] for e in els[:2]] == [
            {"label": "확인", "type": "Button", "nth": 1},
            {"label": "확인", "type": "Button", "nth": 2},
        ]
        assert [e["stability"] for e in els[:2]] == ["order", "order"]
        assert els[0]["selector_text"] == "“확인” Button 1번째"

    def test_라벨만으로_하나인_요소는_label_아무것도_없으면_point(self, client):
        els = client.get("/api/elements").json["elements"]
        assert (els[2]["selector"], els[2]["stability"]) == ({"label": "하나뿐"}, "label")
        assert els[3]["stability"] == "point"
        assert els[3]["selector"] == {"point": [0.15, 0.4]}

    def test_화면_밖_요소는_목록에서_빠진다(self, client):
        els = client.get("/api/elements").json["elements"]
        assert len(els) == 4
        assert "off" not in [e["id"] for e in els]


# 4. act -------------------------------------------------------------------

def test_act_tap은_백엔드에_탭_1회를_보내고_정규화된_step과_한국어_label을_준다(client, backend):
    r = client.post("/api/act", {"step": TAP_ADD})
    assert r.status == 200
    assert r.json == {"step": TAP_ADD, "label": "누르기 #add-button", "stability": "stable"}
    assert backend.taps() == [("tap", UDID, 200.0, 397.0, None)]
    assert backend.count == 1


def test_act_dry면_백엔드를_건드리지_않고_짧은_형태도_정규화한다(client, backend):
    r = client.post("/api/act", {"step": {"tap": "더하기"}, "dry": True})
    assert r.status == 200
    assert r.json == {"step": {"do": "tap", "target": {"label": "더하기"}}, "label": "누르기 “더하기”", "stability": "label"}
    assert backend.calls == []
    assert backend.screen_calls == 0
    assert backend.count == 0


@pytest.mark.parametrize("step, fragment", [
    ({"do": "fly"}, "알 수 없는 동작 'fly'"),
    ({"do": "tap"}, "tap에는 대상 요소가 필요합니다"),
    ({"do": "tap", "target": {"color": "red"}}, "알 수 없는 셀렉터 조건"),
    ({"do": "swipe", "direction": "diagonal"}, "swipe 방향은 up, down, left, right 중 하나입니다"),
    (None, "스텝은"),
])
def test_act_잘못된_스텝은_400과_한국어_error(client, backend, step, fragment):
    r = client.post("/api/act", {"step": step})
    assert r.status == 400
    assert fragment in r.error
    assert backend.calls == []


def test_act_모호한_셀렉터는_400이고_탭하지_않는다(client, backend):
    r = client.post("/api/act", {"step": {"do": "tap", "target": {"label": "확인"}}, "timeout": 0})
    assert r.status == 400
    assert "“확인” 조건에 맞는 요소가 2개입니다" in r.error
    assert "#confirm-left" in r.error and "#confirm-right" in r.error  # 후보를 알려 준다
    assert backend.taps() == []


def test_act_없는_요소는_400이고_탭하지_않는다(client, backend):
    r = client.post("/api/act", {"step": {"do": "tap", "target": {"id": "nope"}}, "timeout": 0})
    assert r.status == 400
    assert "#nope 요소가 화면에 없습니다" in r.error
    assert backend.taps() == []


def test_act_앱을_모르는_launch는_400이고_실행하지_않는다(client, backend):
    r = client.post("/api/act", {"step": {"do": "launch"}})
    assert r.status == 400
    assert r.error == "먼저 오른쪽에서 앱을 고르세요"
    assert backend.calls == []


def test_act_기기에서_루프가_도는_중이면_거부한다(client, backend):
    lock = loopmod.DeviceLock(UDID, "밤샘 루프")
    lock.acquire()
    try:
        r = client.post("/api/act", {"step": TAP_ADD})
        assert r.status == 400
        assert "'밤샘 루프' 실행이 끝나거나 멈출 때까지" in r.error
        assert backend.taps() == []
        assert client.state()["busy"] == "밤샘 루프"
        assert client.get("/api/elements").json["busy"] == "밤샘 루프"
        # 미리 보기(dry)는 기기를 건드리지 않으므로 된다
        assert client.post("/api/act", {"step": TAP_ADD, "dry": True}).status == 200
    finally:
        lock.release()
    assert client.state()["busy"] is None


# 5. 플로우 CRUD -----------------------------------------------------------

def test_플로우를_PUT으로_저장하면_yaml이_생기고_GET으로_같은_steps와_labels를_받는다(client, ws):
    steps = [TAP_ADD, {"do": "sleep", "seconds": 1.0}, {"do": "swipe", "direction": "up", "seconds": 0.4}]
    r = client.put("/api/flows/counter", {"steps": steps, "app": "dev.fake.app"})
    assert r.status == 200
    assert (ws.root / "flows" / "counter.yaml").is_file()
    got = client.get("/api/flows/counter")
    assert got.status == 200
    assert got.json == {
        "name": "counter", "app": "dev.fake.app", "timeout": 10.0, "steps": steps,
        "labels": ["누르기 #add-button", "1초 쉬기", "위로 스와이프"],
    }
    assert r.json == got.json
    assert client.state()["flows"] == [{"name": "counter", "steps": 3, "app": "dev.fake.app"}]


def test_플로우_PUT은_create가_없으면_덮어쓴다(client):
    client.put("/api/flows/f", {"steps": [TAP_ADD]})
    r = client.put("/api/flows/f", {"steps": [TAP_ADD, TAP_ADD]})
    assert r.status == 200
    assert client.get("/api/flows/f").json["steps"] == [TAP_ADD, TAP_ADD]


def test_플로우_create_true는_이름이_겹치면_거부하고_기존_내용을_지킨다(client):
    assert client.put("/api/flows/f", {"steps": [TAP_ADD], "create": True}).status == 200
    r = client.put("/api/flows/f", {"steps": [TAP_ADD, TAP_ADD], "create": True})
    assert r.status == 400
    assert "'f' 플로우가 이미 있습니다" in r.error
    assert client.get("/api/flows/f").json["steps"] == [TAP_ADD]


def test_한글_플로우_이름은_URL_인코딩으로_저장하고_읽고_지운다(client, ws):
    path = f"/api/flows/{quote('새로 고침')}"
    assert client.put(path, {"steps": [{"tap": "더하기"}]}).status == 200
    assert (ws.flows_dir / "새로 고침.yaml").is_file()
    got = client.get(path).json
    assert got["name"] == "새로 고침"
    assert got["steps"] == [{"do": "tap", "target": {"label": "더하기"}}]
    assert got["labels"] == ["누르기 “더하기”"]
    assert client.delete(path).status == 200
    assert not (ws.flows_dir / "새로 고침.yaml").exists()


def test_플로우_DELETE는_파일을_지우고_없는_플로우는_400(client, ws):
    client.put("/api/flows/f", {"steps": [TAP_ADD]})
    r = client.delete("/api/flows/f")
    assert r.status == 200
    assert r.json == {"ok": True}
    assert not (ws.flows_dir / "f.yaml").exists()
    assert client.state()["flows"] == []
    again = client.delete("/api/flows/f")
    assert again.status == 400
    assert "'f' 플로우가 없습니다" in again.error
    assert client.get("/api/flows/f").status == 400


def test_루프가_쓰는_플로우는_삭제를_거부한다(client, ws):
    save_flow(ws)
    save_loop(ws, "야간")
    r = client.delete("/api/flows/f")
    assert r.status == 400
    assert "'f' 플로우를 쓰는 루프가 있어 지울 수 없습니다" in r.error
    assert "야간" in r.error
    assert (ws.flows_dir / "f.yaml").exists()


def test_플로우_PUT의_잘못된_스텝은_몇_번째인지_알려_주고_저장하지_않는다(client, ws):
    r = client.put("/api/flows/f", {"steps": [TAP_ADD, {"do": "fly"}]})
    assert r.status == 400
    assert r.error.startswith("2번 스텝: ")
    assert "알 수 없는 동작 'fly'" in r.error
    assert ws.flow_names() == []


# 6. 루프 CRUD -------------------------------------------------------------

LOOP = f"/api/loops/{quote('반복')}"


def loops_by_name(client) -> dict:
    return {l["name"]: l for l in client.state()["loops"]}


def test_루프를_PUT_create로_만들면_state에_rule_문구와_함께_나타난다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f", "times": 3, "pause": 1})
    assert r.status == 200
    assert r.json["rule"] == "3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤"
    loop = loops_by_name(client)["반복"]
    assert loop == {
        "name": "반복", "flow": "f", "device": None, "times": 3, "until": None, "max_minutes": None,
        "pause": 1.0, "on_fail": "stop", "rule": "3회 · 회차 사이 1초 쉬기 · 실패하면 멈춤", "run": None,
        "schedule": None, "schedule_text": "", "next_run": None, "schedule_note": None,
    }
    assert ws.loops_file.is_file()


def test_루프_create_true는_이름이_겹치면_거부한다(client, ws):
    save_flow(ws)
    assert client.put(LOOP, {"create": True, "flow": "f", "times": 3}).status == 200
    r = client.put(LOOP, {"create": True, "flow": "f", "times": 9})
    assert r.status == 400
    assert "'반복' 루프가 이미 있습니다" in r.error
    assert loops_by_name(client)["반복"]["times"] == 3


def test_until만_있는_끝없는_루프는_거부하고_이유를_한국어로_알려_준다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f", "until": {"visible": {"id": "goal-label"}}})
    assert r.status == 400
    assert r.error == ENDLESS_MESSAGE
    assert client.state()["loops"] == []
    assert not ws.loops_file.exists()


def test_규칙이_하나도_없는_루프는_거부한다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f"})
    assert r.status == 400
    assert r.error == "반복 횟수, 종료 조건, 최대 실행 시간 중 하나는 정해야 합니다"
    assert client.state()["loops"] == []


def test_until과_최대_횟수가_있는_루프는_조건_문구가_붙는다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f", "until": {"visible": {"id": "goal-label"}},
                          "times": 50, "on_fail": "continue"})
    assert r.status == 200
    loop = loops_by_name(client)["반복"]
    assert loop["until"] == {"do": "wait_visible", "target": {"id": "goal-label"}}
    assert loop["until_text"] == "#goal-label 보일 때까지"
    assert loop["rule"] == "#goal-label 보일 때까지 · 최대 50회 · 실패해도 계속"


def test_max_minutes만_있는_루프는_허용된다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f", "max_minutes": 5})
    assert r.status == 200
    assert r.json["rule"] == "계속 반복 · 최대 5분 · 실패하면 멈춤"


def test_없는_플로우를_가리키는_루프는_거부한다(client, ws):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "ghost", "times": 3})
    assert r.status == 400
    assert "'ghost' 플로우가 없습니다" in r.error
    assert "지금 있는 플로우: f" in r.error
    assert client.state()["loops"] == []


@pytest.mark.parametrize("patch, fragment", [
    ({"times": 0}, "반복 횟수는 1에서 100000 사이의 정수"),
    ({"times": "3"}, "반복 횟수는 1에서 100000 사이의 정수"),
    ({"pause": -1}, "회차 사이 쉬는 시간"),
    ({"on_fail": "retry"}, "on_fail은 stop이나 continue"),
    ({"max_minutes": 0}, "최대 실행 시간"),
])
def test_루프_설정값이_잘못되면_400(client, ws, patch, fragment):
    save_flow(ws)
    r = client.put(LOOP, {"create": True, "flow": "f", "times": 3, **patch})
    assert r.status == 400
    assert fragment in r.error
    assert client.state()["loops"] == []


def test_루프_수정은_create_없는_PUT이다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=3)
    r = client.put(LOOP, {"flow": "f", "times": 7, "pause": 2, "on_fail": "continue"})
    assert r.status == 200
    loop = loops_by_name(client)["반복"]
    assert (loop["times"], loop["pause"], loop["on_fail"]) == (7, 2.0, "continue")
    assert loop["rule"] == "7회 · 회차 사이 2초 쉬기 · 실패해도 계속"
    assert len(client.state()["loops"]) == 1


def test_루프_이름_바꾸기는_rename_from으로_옛_이름을_없앤다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=3)
    save_loop(ws, "다른것", times=1)
    r = client.put(f"/api/loops/{quote('새 이름')}", {"rename_from": "반복", "flow": "f", "times": 4})
    assert r.status == 200
    assert r.json["name"] == "새 이름"
    loops = loops_by_name(client)
    assert set(loops) == {"새 이름", "다른것"}
    assert loops["새 이름"]["times"] == 4


def test_이미_있는_이름으로는_루프_이름을_바꿀_수_없다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=3)
    save_loop(ws, "다른것", times=1)
    r = client.put(f"/api/loops/{quote('다른것')}", {"rename_from": "반복", "flow": "f", "times": 4})
    assert r.status == 400
    assert "'다른것' 루프가 이미 있습니다" in r.error
    loops = loops_by_name(client)
    assert set(loops) == {"반복", "다른것"}
    assert (loops["반복"]["times"], loops["다른것"]["times"]) == (3, 1)


def test_rename_from이_같은_이름이면_그냥_수정이다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=3)
    r = client.put(LOOP, {"rename_from": "반복", "flow": "f", "times": 5})
    assert r.status == 200
    assert {n: l["times"] for n, l in loops_by_name(client).items()} == {"반복": 5}


def test_없는_루프의_이름을_바꾸려다_실패하면_아무것도_생기지_않는다(client, ws):
    save_flow(ws)
    r = client.put("/api/loops/new", {"rename_from": "ghost", "flow": "f", "times": 4})
    assert r.status == 400
    assert client.state()["loops"] == []


def test_루프_복제는_같은_설정의_새_루프를_만든다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=3, pause=1, until={"gone": "로딩"}, on_fail="continue")
    r = client.post(f"{LOOP}/copy", {"new_name": "반복 사본"})
    assert r.status == 200
    assert r.json["name"] == "반복 사본"
    loops = loops_by_name(client)
    assert set(loops) == {"반복", "반복 사본"}
    strip = lambda l: {k: v for k, v in l.items() if k != "name"}
    assert strip(loops["반복 사본"]) == strip(loops["반복"])


def test_루프_복제는_이름이_겹치거나_원본이_없으면_거부한다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복")
    r = client.post(f"{LOOP}/copy", {"new_name": "반복"})
    assert r.status == 400
    assert "'반복' 루프가 이미 있습니다" in r.error
    r = client.post("/api/loops/ghost/copy", {"new_name": "x"})
    assert r.status == 400
    assert "'ghost' 루프가 없습니다" in r.error
    assert client.post(f"{LOOP}/copy", {}).status == 400  # 새 이름 없음
    assert set(loops_by_name(client)) == {"반복"}


def test_루프_삭제(client, ws):
    save_flow(ws)
    save_loop(ws, "반복")
    r = client.delete(LOOP)
    assert r.status == 200
    assert r.json == {"ok": True}
    assert client.state()["loops"] == []
    again = client.delete(LOOP)
    assert again.status == 400
    assert "'반복' 루프가 없습니다" in again.error


# 7. 루프 시작과 실행 조회 ---------------------------------------------------

def test_루프를_시작하면_끝까지_돌고_run_start부터_run_end까지_이벤트가_남는다(client, ws, backend):
    save_flow(ws)
    save_loop(ws, "반복", times=3)
    r = client.post(f"{LOOP}/start")
    assert r.status == 200
    started = r.json
    assert started["loop"] == "반복"
    assert started["flow"] == "f"
    assert started["status"] in loopmod.ACTIVE
    assert started["device"]["udid"] == UDID
    detail = client.wait_run(started["run_id"])
    state, events = detail["state"], detail["events"]
    assert state["status"] == "done"
    assert state["status_text"] == "완료"
    assert (state["iteration"], state["ok"], state["failed"], state["times"]) == (3, 3, 0, 3)
    assert state["message"] == "3회를 모두 돌았습니다"
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "run_start"
    assert kinds[-1] == "run_end"
    assert kinds == ["run_start"] + ["iter_start", "step_start", "step_ok", "iter_ok"] * 3 + ["run_end"]
    assert events[0]["rule"] == "3회 · 실패하면 멈춤"
    assert events[-1]["status"] == "done"
    assert backend.count == 3
    assert len(backend.taps()) == 3


def test_after_쿼리로_이벤트를_이어_받는다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=2)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    full = client.wait_run(run_id)["events"]
    assert len(full) == 10
    assert client.get(f"/api/runs/{run_id}?after=0").json["events"] == full
    tail = client.get(f"/api/runs/{run_id}?after=4").json
    assert tail["events"] == full[4:]
    assert tail["state"]["status"] == "done"
    assert client.get(f"/api/runs/{run_id}?after={len(full)}").json["events"] == []


def test_state의_루프에_최근_실행이_붙는다(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=2)
    save_loop(ws, "안돌린것", times=1)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id)
    loops = loops_by_name(client)
    run = loops["반복"]["run"]
    assert run["run_id"] == run_id
    assert (run["status"], run["status_text"], run["iteration"], run["ok"]) == ("done", "완료", 2, 2)
    assert loops["안돌린것"]["run"] is None
    runs = client.get(f"{LOOP}/runs").json["runs"]
    assert [r["run_id"] for r in runs] == [run_id]


def test_until_조건이_충족되면_루프가_끝난다(client, ws, backend):
    save_flow(ws)
    save_loop(ws, "반복", times=50, until={"visible": {"id": "goal-label"}})
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    state = client.wait_run(run_id)["state"]
    assert state["status"] == "done"
    assert state["iteration"] == 5  # CounterApp의 목표는 5
    assert state["message"] == "조건 충족: #goal-label 보일 때까지"
    assert backend.count == 5


def test_실패한_루프는_failed이고_실패_내역이_남는다(client, failed_run):
    state = client.get(f"/api/runs/{failed_run}").json["state"]
    assert state["status_text"] == "실패"
    assert (state["iteration"], state["ok"], state["failed"]) == (1, 0, 1)
    failure = state["failures"][0]
    assert (failure["iteration"], failure["step"], failure["label"]) == (1, 1, "누르기 #missing")
    assert "#missing 요소가 화면에 없습니다" in failure["error"]


def test_없는_루프는_시작할_수_없다(client):
    r = client.post("/api/loops/ghost/start")
    assert r.status == 400
    assert "'ghost' 루프가 없습니다" in r.error


def test_기기가_이미_쓰이는_중이면_루프를_시작하지_않는다(client, ws, backend):
    save_flow(ws)
    save_loop(ws, "반복")
    lock = loopmod.DeviceLock(UDID, "먼저 온 루프")
    lock.acquire()
    try:
        r = client.post(f"{LOOP}/start")
    finally:
        lock.release()
    assert r.status == 400
    assert "Fake Phone에는 이미 실행 중인 것이 있습니다: '먼저 온 루프'" in r.error
    assert ws.runs() == []
    assert backend.taps() == []


def test_스텝이_없는_플로우의_루프는_시작하지_않는다(client, ws):
    save_flow(ws, "f", [])
    save_loop(ws, "반복")
    r = client.post(f"{LOOP}/start")
    assert r.status == 400
    assert r.error == "'f' 플로우에 스텝이 없습니다"


# 8. 플로우 1회 실행 --------------------------------------------------------

def test_저장하지_않은_steps를_실어_보내면_그_steps로_1회_실행된다(client, ws, backend):
    save_flow(ws, "f", [TAP_ADD])  # 저장된 것은 탭 1번
    r = client.post("/api/flows/f/run", {"steps": [TAP_ADD, TAP_ADD, {"do": "tap", "target": {"label": "더하기"}}]})
    assert r.status == 200
    assert r.json["loop"] is None
    assert r.json["times"] == 1
    detail = client.wait_run(r.json["run_id"])
    assert detail["state"]["status"] == "done"
    assert (detail["state"]["iteration"], detail["state"]["step_total"]) == (1, 3)
    assert backend.count == 3
    assert [e["label"] for e in detail["events"] if e["kind"] == "step_ok"] == ["누르기 #add-button"] * 2 + ["누르기 “더하기”"]
    assert ws.load_flow("f").steps == [TAP_ADD]  # 저장된 플로우는 그대로


def test_아직_저장한_적_없는_이름의_플로우도_steps를_보내면_실행된다(client, ws, backend):
    r = client.post(f"/api/flows/{quote('새것')}/run", {"steps": [TAP_ADD, TAP_ADD]})
    assert r.status == 200
    assert client.wait_run(r.json["run_id"])["state"]["status"] == "done"
    assert backend.count == 2
    assert ws.flow_names() == []


def test_steps_없이_run하면_저장된_플로우를_1회_실행한다(client, ws, backend):
    save_flow(ws, "f", [TAP_ADD, TAP_ADD])
    r = client.post("/api/flows/f/run")
    assert r.status == 200
    state = client.wait_run(r.json["run_id"])["state"]
    assert (state["status"], state["iteration"]) == ("done", 1)
    assert backend.count == 2


def test_run의_steps가_잘못되면_400이고_실행하지_않는다(client, ws, backend):
    r = client.post("/api/flows/f/run", {"steps": [{"do": "fly"}]})
    assert r.status == 400
    assert "1번 스텝" in r.error
    assert ws.runs() == []
    assert client.post("/api/flows/ghost/run").status == 400
    assert client.post("/api/flows/f/run", {"steps": []}).status == 400
    assert backend.calls == []


# 9. 멈추기 -----------------------------------------------------------------

def test_도는_실행을_now로_멈추면_결국_stopped가_된다(client, ws, backend):
    save_flow(ws, "f", [TAP_ADD, {"do": "sleep", "seconds": 30}])
    save_loop(ws, "반복", times=5)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id, until=lambda s: s["status"] == "running" and s["step_label"] == "30초 쉬기")
    r = client.post(f"/api/runs/{run_id}/stop", {"mode": "now"})
    assert r.status == 200
    assert r.json["run_id"] == run_id
    detail = client.wait_run(run_id)
    assert detail["state"]["status"] == "stopped"
    assert detail["state"]["status_text"] == "중단함"
    assert detail["state"]["iteration"] == 1
    assert detail["events"][-1]["kind"] == "run_end"
    assert detail["events"][-1]["status"] == "stopped"
    assert backend.count == 1
    assert client.state()["busy"] is None  # 기기 잠금이 풀렸다


def test_mode를_안_주면_이번_회차가_끝난_뒤_멈춘다(client, ws, backend):
    save_flow(ws)
    save_loop(ws, "반복", times=5, pause=30)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id, until=lambda s: s["ok"] == 1)
    assert client.post(f"/api/runs/{run_id}/stop").status == 200
    state = client.wait_run(run_id)["state"]
    assert state["status"] == "stopped"
    assert (state["iteration"], state["ok"]) == (1, 1)
    assert backend.count == 1


def test_끝난_실행을_멈추려_하면_400(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=1)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id)
    r = client.post(f"/api/runs/{run_id}/stop", {"mode": "now"})
    assert r.status == 400
    assert r.error == "이미 끝난 실행입니다 (완료)"
    assert client.get(f"/api/runs/{run_id}").json["state"]["status"] == "done"


def test_멈추는_방식이_after나_now가_아니면_400(client, ws):
    save_flow(ws, "f", [{"do": "sleep", "seconds": 30}])
    save_loop(ws, "반복", times=1)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id, until=lambda s: s["status"] == "running")
    r = client.post(f"/api/runs/{run_id}/stop", {"mode": "later"})
    assert r.status == 400
    assert r.error == "멈추는 방식은 after나 now입니다"
    assert client.get(f"/api/runs/{run_id}").json["state"]["status"] == "running"


def test_실행_중인_루프는_지울_수_없다(client, ws):
    save_flow(ws, "f", [{"do": "sleep", "seconds": 30}])
    save_loop(ws, "반복", times=1)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id, until=lambda s: s["status"] == "running")
    r = client.delete(LOOP)
    assert r.status == 400
    assert r.error == "'반복' 루프가 실행 중입니다. 먼저 멈추세요"
    assert set(loops_by_name(client)) == {"반복"}


def test_없는_실행은_조회도_멈추기도_400(client):
    r = client.get("/api/runs/20260101-000000-abcd")
    assert r.status == 400
    assert "실행 기록이 없습니다" in r.error
    assert client.post("/api/runs/20260101-000000-abcd/stop", {"mode": "now"}).status == 400


# 10. 없는 주소와 깨진 본문 ---------------------------------------------------

@pytest.mark.parametrize("method, path, status", [
    ("GET", "/nope", 404),
    ("GET", "/static/app.js", 404),
    ("POST", "/", 404),
    ("GET", "/api", 400),
    ("GET", "/api/nope", 400),
    ("POST", "/api/state", 400),
    ("GET", "/api/act", 400),
    ("GET", "/api/flows", 400),
    ("POST", "/api/flows/f/nope", 400),
    ("GET", "/api/loops/x/nope", 400),
    ("DELETE", "/api/runs/x", 400),
])
def test_없는_주소는_400이나_404와_error를_준다(client, method, path, status):
    r = client.request(method, path, {} if method != "GET" else None)
    assert r.status == status
    assert r.error == "없는 주소입니다"


@pytest.mark.parametrize("raw", [b"{oops", b"[1, 2]", b'"text"', b"\xff\xfe"])
def test_깨진_JSON_본문은_400(client, backend, raw):
    r = client.post("/api/act", raw=raw)
    assert r.status == 400
    assert r.error == "요청을 읽을 수 없습니다"
    assert backend.calls == []


def test_깨진_JSON으로는_플로우와_루프가_저장되지_않는다(client, ws):
    save_flow(ws)
    assert client.request("PUT", "/api/flows/g", raw=b"{").status == 400
    assert client.request("PUT", "/api/loops/g", raw=b"{").status == 400
    assert ws.flow_names() == ["f"]
    assert ws.loops() == {}


def test_오류가_나도_서버는_계속_응답한다(client):
    assert client.post("/api/act", raw=b"{oops").status == 400
    assert client.get("/api/state").status == 200


# 찾은 버그(위의 xfail 3개 외) ------------------------------------------------

def test_yaml로_끝나는_이름으로_저장한_플로우도_다시_읽을_수_있다(client):
    assert client.put("/api/flows/a.yaml", {"steps": [TAP_ADD]}).status == 200
    r = client.get("/api/flows/a.yaml")
    assert r.status == 200
    assert r.json["steps"] == [TAP_ADD]


def test_after_쿼리가_숫자가_아니면_400(client, ws):
    save_flow(ws)
    save_loop(ws, "반복", times=1)
    run_id = client.post(f"{LOOP}/start").json["run_id"]
    client.wait_run(run_id)
    assert client.get(f"/api/runs/{run_id}?after=abc").status == 400


def test_브라우저의_앱_목록에는_열린_주소와_플로우에_적힌_주소가_한_번씩_나온다(tmp_path):
    from simap.loops import Workspace
    from simap.server import App

    class Web:
        def devices(self):
            return [{"udid": "web:desktop", "name": "웹", "os": "Chrome", "booted": True, "platform": "web"}]

        def apps(self, udid):
            return [{"bundle": "http://127.0.0.1:8799/pad/", "name": "버튼판", "user": True}]

    ws = Workspace(tmp_path)
    ws.flows_dir.mkdir(parents=True, exist_ok=True)
    (ws.flows_dir / "a.yaml").write_text('app: "127.0.0.1:8799/pad"\nsteps:\n  - sleep: 1\n', encoding="utf-8")
    (ws.flows_dir / "b.yaml").write_text('app: "example.com/x"\nsteps:\n  - sleep: 1\n', encoding="utf-8")
    (ws.flows_dir / "c.yaml").write_text("app: com.example.app\nsteps:\n  - sleep: 1\n", encoding="utf-8")
    assert [a["bundle"] for a in App(ws, Web()).apps()] == ["http://127.0.0.1:8799/pad/", "example.com/x"]
