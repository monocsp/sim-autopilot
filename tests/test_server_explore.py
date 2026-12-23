"""웹 화면의 화면 탐색 API."""

import threading
import time

import pytest

from simap import explore
from simap.server import make_server

from test_explore import simple_app
from test_server import Client, free_port


@pytest.fixture
def client(ws, monkeypatch):
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    app = simple_app()
    server = make_server(ws, app, port=free_port())
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    c = Client(server.server_address[1])
    c.app = app
    yield c
    server.shutdown()
    server.server_close()
    thread.join(3)


def wait_done(client):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        data = client.get("/api/maps").json
        if data["exploring"] and not data["exploring"]["running"]:
            return data
        time.sleep(0.02)
    raise AssertionError("탐색이 끝나지 않았습니다")


def test_확인_없이는_탐색을_시작하지_않는다(client):
    r = client.post("/api/explore", {"app": "dev.fake.app"})
    assert r.status == 400 and "실제로 누릅니다" in r.error
    assert client.app.taps() == []
    assert client.get("/api/maps").json["exploring"] is None


def test_탐색을_시작하면_지도가_생기고_진행_상황이_보인다(client):
    first = client.get("/api/maps").json
    assert first["maps"] == [] and "실제로 누릅니다" in first["warning"]
    assert client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True}).status == 200
    data = wait_done(client)
    assert data["exploring"]["screens"] == 3 and data["exploring"]["error"] is None
    doc = data["maps"][0]
    assert doc["app"] == "dev.fake.app" and {s["title"] for s in doc["screens"]} == {"홈", "프로필", "편집"}
    assert "wipe" not in client.app.pressed
    shot = client.get("/api/maps/dev.fake.app/S1.png")
    assert shot.status == 200 and shot.ctype == "image/png"
    assert client.get("/api/state").json["busy"] is None, "끝나면 기기 잠금을 푼다"


def test_지도에서_플로우를_저장한다(client, ws):
    client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True})
    wait_done(client)
    r = client.post("/api/maps/dev.fake.app/flow", {"screen": "편집", "name": "편집까지"})
    assert r.status == 200 and r.json["name"] == "편집까지" and len(r.json["steps"]) == 6
    assert ws.load_flow("편집까지").app == "dev.fake.app"
    again = client.post("/api/maps/dev.fake.app/flow", {"screen": "편집", "name": "편집까지"})
    assert again.status == 400 and "이미 있습니다" in again.error
    assert client.post("/api/maps/dev.fake.app/flow", {"screen": "없음", "name": "x"}).status == 400


@pytest.mark.parametrize("body, word", [
    ({"app": "../밖"}, "번들 ID"), ({"app": "dev.fake.app", "max_screens": 0}, "max_screens"),
    ({"app": "dev.fake.app", "max_minutes": "10"}, "max_minutes"), ({"app": "dev.fake.app", "max_depth": True}, "max_depth"),
])
def test_잘못된_요청은_누르기_전에_거절한다(client, body, word):
    r = client.post("/api/explore", {**body, "confirmed": True})
    assert r.status == 400 and word in r.error
    assert client.app.taps() == []


@pytest.mark.parametrize("path", ["/api/maps/dev.fake.app/map.json", "/api/maps/dev.fake.app/.hidden.png",
                                  "/api/maps/..%2F..%2Fetc/S1.png", "/api/maps/dev.fake.app/none.png"])
def test_지도_폴더의_그림만_내준다(client, path):
    assert client.get(path).status == 400


def test_한도를_넘기고_멈추기를_요청할_수_있다(client):
    assert client.post("/api/explore/stop").status == 400
    client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True, "max_actions": 1})
    data = wait_done(client)
    stats = data["maps"][0]["stats"]
    assert stats["taps"] + stats["scrolls"] == 1 and "한도" in data["maps"][0]["stop_reason"]


def test_탐색_중에는_기기가_잠기고_두_번째_탐색은_거절한다(client, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(explore, "_sleep", lambda s: gate.wait(2))
    client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True})
    try:
        assert "화면 탐색" in client.get("/api/state").json["busy"]
        r = client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True})
        assert r.status == 400 and "이미" in r.error
        assert client.post("/api/explore/stop").status == 200
    finally:
        gate.set()
    data = wait_done(client)
    # 첫 화면을 보기도 전에 멈췄으므로 지도는 만들지 않고 이유만 남긴다
    assert data["maps"] == [] and "중단" in data["exploring"]["error"]
    assert client.get("/api/state").json["busy"] is None


def test_고른_버튼_순서를_미리_보고_플로우로_저장한다(client, ws):
    client.post("/api/explore", {"app": "dev.fake.app", "confirmed": True})
    doc = wait_done(client)["maps"][0]
    home = next(s for s in doc["screens"] if s["title"] == "홈")
    blocks = [{"screen": home["id"], "action": next(i for i, a in enumerate(home["actions"]) if a["label"] == "프로필")},
              {"step": {"do": "sleep", "seconds": 1}}]
    preview = client.post("/api/maps/dev.fake.app/route", {"blocks": blocks}).json
    assert preview["saved"] is False and preview["warnings"] == [] and "1초 쉬기" in preview["steps"]
    assert "내 순서" not in ws.flow_names()
    r = client.post("/api/maps/dev.fake.app/route", {"blocks": blocks, "name": "내 순서", "save": True})
    assert r.status == 200 and r.json["saved"] is True and "내 순서" in ws.flow_names()
    again = client.post("/api/maps/dev.fake.app/route", {"blocks": blocks, "name": "내 순서", "save": True})
    assert again.status == 400 and "이미 있습니다" in again.error
    bad = client.post("/api/maps/dev.fake.app/route", {"blocks": [{"screen": "S1", "action": 99}]})
    assert bad.status == 400 and "지도에 없습니다" in bad.error
