"""웹 화면의 좌표 코드 API."""

import threading
import time
from urllib.parse import quote

import pytest

from simap import explore, flow as flowmod
from simap.server import make_server

from test_auto import shop_app
from test_server import Client, free_port


@pytest.fixture
def client(ws, monkeypatch):
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    monkeypatch.setattr("simap.runner.time.sleep", lambda s: None)
    app = shop_app()
    explore.Explorer(app, "FAKE-0001", "dev.fake.app", explore.map_dir(ws, "dev.fake.app"), sleep=lambda s: None).run()
    app.pressed.clear()
    server = make_server(ws, app, port=free_port())
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    c = Client(server.server_address[1])
    c.app, c.ws = app, ws
    yield c
    server.shutdown()
    server.server_close()
    thread.join(3)


def save_flow(ws, name="담기"):
    steps = [{"do": "launch"}, {"do": "tap", "target": {"id": "go-list"}}, {"do": "wait_visible", "target": {"id": "row-1"}}]
    ws.save_flow(flowmod.flow_from_dict(name, {"app": "dev.fake.app", "steps": steps}))


def test_지도만_있으면_다음에_할_일이_좌표_찾기다(client):
    data = client.get("/api/auto").json
    assert data["apps"] == ["dev.fake.app"] and data["app"] == "dev.fake.app" and data["coords"] is None
    done = {s["stage"]: s["done"] for s in data["stages"]}
    assert done["capture"] is True and done["locate"] is False


def test_좌표_코드를_만들면_화면별_좌표와_파일이_생긴다(client):
    assert client.post("/api/auto/code", {"app": "dev.fake.app"}).status == 200
    data = client.get("/api/auto?app=dev.fake.app").json
    assert [s["done"] for s in data["stages"][:5]] == [True] * 5, "지도가 있으면 앱 켜기는 이미 한 것이다"
    home = data["coords"]["screens"][0]
    assert home["title"] == "홈" and any(p["name"] == "목록_보기" and p["x"] == 150 for p in home["points"])
    code = client.get("/api/auto/file/dev.fake.app/pages.py")
    assert code.status == 200 and "class 홈(Page):" in code.body.decode()
    assert client.app.pressed == [], "기기를 건드리지 않는다"


def test_볼_수_있는_파일은_만든_코드와_기록뿐이다(client):
    client.post("/api/auto/code", {"app": "dev.fake.app"})
    for name in ("coords.json", "..%2Floops.yaml", ".hidden.py"):
        assert client.get(f"/api/auto/file/dev.fake.app/{name}").status == 400
    assert client.get("/api/auto/file/..%2F..%2Fx/coords.py").status == 400


def test_스크립트는_끝나는_조건이_있어야_만든다(client):
    save_flow(client.ws)
    r = client.post("/api/auto/script", {"flow": "담기"})
    assert r.status == 400 and "끝나는 조건" in r.error and client.app.pressed == []
    r = client.post("/api/auto/script", {"flow": "담기", "times": 3, "until": {"visible": {"id": "row-1"}}})
    assert r.status == 200 and r.json["points"] == 1 and r.json["loop"]["times"] == 3
    listed = client.get("/api/auto?app=dev.fake.app").json["script_list"]
    assert listed[0]["name"] == "담기" and "#row-1" in listed[0]["loop"]["until_text"]
    assert "tap(150, 70, id='go-list')" in client.get("/api/auto/file/dev.fake.app/" + quote("담기.py")).body.decode()


def test_스크립트를_돌리면_기록이_쌓이고_끝나면_결과가_남는다(client):
    out = client.ws.root / "auto" / "dev.fake.app"
    out.mkdir(parents=True)
    (out / "빠른것.py").write_text("print('1회차 성공')\nprint('끝: 1회를 마쳤습니다')\n", encoding="utf-8")
    assert client.post("/api/auto/run", {"app": "dev.fake.app", "name": "빠른것"}).status == 200
    end = time.monotonic() + 10
    while time.monotonic() < end:
        run = client.get("/api/auto?app=dev.fake.app").json["run"]
        if not run["running"]:
            break
        time.sleep(0.05)
    assert run["error"] is None and run["result"]["status"] == "done" and run["lines"][-1] == "끝: 1회를 마쳤습니다"
    assert client.get("/api/state").json["busy"] is None, "끝나면 기기 잠금을 푼다"
    assert client.post("/api/auto/run/stop", {}).status == 400


def test_없는_스크립트는_돌리지_않는다(client):
    r = client.post("/api/auto/run", {"app": "dev.fake.app", "name": "없음"})
    assert r.status == 400 and "스크립트가 없습니다" in r.error
