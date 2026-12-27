"""웹 브라우저 조작기: 요소 바꾸기, 주소 다듬기, CDP 연결, 명령. 실제 브라우저는 쓰지 않는다."""

import base64
import hashlib
import json
import socket
import struct
import threading

import pytest

from simap import backend_web as web
from simap.errors import SimapError


def test_페이지에서_뽑은_요소를_Screen으로_바꾼다():
    screen = web.parse_web_tree({"w": 1280, "h": 800, "app": "127.0.0.1:8799", "elements": [
        {"type": "Button", "id": "score-button", "label": "점수 올리기", "value": None, "x": 332.04, "y": 12, "w": 616, "h": 44, "enabled": True},
        {"type": "Button", "id": "score-button", "label": "점수 올리기", "value": None, "x": 332.04, "y": 12, "w": 616, "h": 44, "enabled": True},
        {"type": "CheckBox", "id": None, "label": "진동", "value": "0", "x": 1, "y": 2, "w": 3, "h": 4, "enabled": False},
        {"type": "StaticText", "id": None, "label": "안 보임", "value": None, "x": 0, "y": 0, "w": 0, "h": 10},
    ]})
    assert (screen.w, screen.h, screen.app) == (1280, 800, "127.0.0.1:8799")
    assert [(e.type, e.id, e.label, e.value, e.enabled) for e in screen.elements] == [
        ("Button", "score-button", "점수 올리기", None, True), ("CheckBox", None, "진동", "0", False)], "같은 것과 크기 없는 것은 뺀다"
    assert screen.elements[0].x == 332.0


@pytest.mark.parametrize("given, want", [
    ("example.com/a", "https://example.com/a"), ("127.0.0.1:8799/pad/", "http://127.0.0.1:8799/pad/"),
    ("localhost:3000", "http://localhost:3000"), ("http://a.test", "http://a.test"), ("about:blank", "about:blank"),
])
def test_주소에_프로토콜이_없으면_붙인다(given, want):
    assert web.normalize_url(given) == want


def test_빈_주소는_오류다():
    with pytest.raises(SimapError, match="비어"):
        web.normalize_url("  ")


def test_Chrome이_없으면_기기_목록은_비고_켜기는_할_일을_알린다(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "find_chrome", lambda: None)
    backend = web.WebBackend(home=tmp_path)
    assert backend.devices() == []
    with pytest.raises(SimapError, match="SIMAP_CHROME"):
        backend.boot("web:desktop")
    with pytest.raises(SimapError, match="web:desktop, web:mobile"):
        backend.boot("web:tv")


class FakePage:
    def __init__(self, values=None):
        self.calls, self.values, self.closed = [], values or {}, False

    def call(self, method, **params):
        self.calls.append((method, params))
        if method == "Runtime.evaluate":
            return {"result": {"value": self.values.get(params["expression"], self.values.get("*"))}}
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(b"\x89PNG").decode()}
        return {}

    def close(self):
        self.closed = True


@pytest.fixture
def backend(tmp_path, monkeypatch):
    b = web.WebBackend(chrome="/fake/chrome", home=tmp_path)
    b.page = FakePage()
    monkeypatch.setattr(b, "_page", lambda udid: b.page)
    monkeypatch.setattr(web.time, "sleep", lambda s: None)
    return b


def test_누르기는_마우스를_옮기고_누르고_뗀다(backend):
    backend.tap("web:desktop", 10, 20.5)
    assert [(m, p.get("type"), p.get("x"), p.get("y")) for m, p in backend.page.calls] == [
        ("Input.dispatchMouseEvent", "mouseMoved", 10.0, 20.5), ("Input.dispatchMouseEvent", "mousePressed", 10.0, 20.5),
        ("Input.dispatchMouseEvent", "mouseReleased", 10.0, 20.5)]
    assert backend.page.closed, "붙었던 탭은 놓는다"


def test_위로_밀면_아래쪽_내용이_올라오게_굴린다(backend):
    backend.swipe("web:desktop", 100, 600, 100, 200, 0.3)
    (method, params), = backend.page.calls
    assert (method, params["type"], params["deltaY"], params["deltaX"]) == ("Input.dispatchMouseEvent", "mouseWheel", 400.0, 0.0)


def test_글자는_그대로_넣는다(backend):
    backend.type("web:desktop", "한글 abc 🙂")
    assert backend.page.calls == [("Input.insertText", {"text": "한글 abc 🙂"})]


def test_엔터는_글자_이벤트까지_보내고_모르는_버튼은_오류다(backend):
    backend.press("web:desktop", "enter")
    assert [p["type"] for _, p in backend.page.calls] == ["rawKeyDown", "char", "keyUp"]
    backend.page.calls.clear()
    backend.press("web:desktop", "back")
    assert backend.page.calls[0][1]["expression"] == "history.back()"
    with pytest.raises(SimapError, match="브라우저에서 누를 수 있는 것"):
        backend.press("web:desktop", "siri")


def test_주소를_열고_다_열릴_때까지_기다린다(backend):
    backend.page.values = {"document.readyState": "complete"}
    backend.launch("web:desktop", "127.0.0.1:8799/pad/")
    assert backend.page.calls[0] == ("Page.navigate", {"url": "http://127.0.0.1:8799/pad/"})


def test_화면_읽기와_스크린샷(backend, tmp_path):
    backend.page.values = {"*": json.dumps({"w": 390, "h": 844, "app": "a.test", "elements": [
        {"type": "Link", "id": None, "label": "홈", "value": None, "x": 1, "y": 1, "w": 10, "h": 10, "enabled": True}]})}
    screen = backend.screen("web:mobile")
    assert screen.w == 390 and screen.elements[0].type == "Link"
    backend.screenshot("web:mobile", str(tmp_path / "a.png"))
    assert (tmp_path / "a.png").read_bytes() == b"\x89PNG"


def test_설치는_없다고_알린다(backend):
    with pytest.raises(SimapError, match="주소"):
        backend.install("web:desktop", "a.apk")


# WebSocket ------------------------------------------------------------------

def serve_once(replies):
    """한 번 붙는 가짜 CDP 서버. 받은 명령마다 replies(명령) 이 돌려주는 메시지들을 차례로 보낸다."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    got = []

    def frame(text):
        data = text.encode()
        n = len(data)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                else bytes([127]) + struct.pack(">Q", n))
        return head + data

    def run():
        conn, _ = server.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            head += conn.recv(4096)
        key = [l.split(b": ", 1)[1] for l in head.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0]
        accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        buf = b""
        try:
            while True:
                while len(buf) < 2:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                n, off = buf[1] & 0x7F, 2
                if n == 126:
                    n, off = struct.unpack(">H", buf[2:4])[0], 4
                while len(buf) < off + 4 + n:
                    buf += conn.recv(65536)
                mask, data = buf[off:off + 4], buf[off + 4:off + 4 + n]
                buf = buf[off + 4 + n:]
                msg = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
                got.append(msg)
                for reply in replies(msg):
                    conn.sendall(frame(json.dumps(reply)))
        finally:
            conn.close()
            server.close()

    threading.Thread(target=run, daemon=True).start()
    return f"ws://127.0.0.1:{server.getsockname()[1]}/devtools/page/1", got


def test_CDP_명령을_보내고_제_답만_고른다():
    big = "가" * 70000  # 긴 답은 길이가 8바이트로 온다
    url, got = serve_once(lambda m: [{"method": "Page.frameNavigated", "params": {}}, {"id": m["id"], "result": {"echo": m["method"], "big": big}}])
    sock = web._Socket(url, timeout=5)
    try:
        assert sock.call("Page.navigate", url="http://a.test")["echo"] == "Page.navigate"
        assert sock.call("Runtime.evaluate", expression="1")["big"] == big
    finally:
        sock.close()
    assert [(m["id"], m["method"]) for m in got] == [(1, "Page.navigate"), (2, "Runtime.evaluate")]


def test_CDP_오류는_우리말_오류로_올린다():
    url, _ = serve_once(lambda m: [{"id": m["id"], "error": {"message": "Cannot navigate to invalid URL"}}])
    sock = web._Socket(url, timeout=5)
    try:
        with pytest.raises(SimapError, match="브라우저 명령이 실패했습니다.*Cannot navigate"):
            sock.call("Page.navigate", url="x")
    finally:
        sock.close()
