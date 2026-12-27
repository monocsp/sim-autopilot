"""웹 브라우저 제어. Chrome을 원격 디버깅 포트로 띄우고 DevTools 프로토콜(CDP)로 화면을 읽고 누른다.

표준 라이브러리만 쓴다. 기기 ID는 `web:desktop`(1280×800)과 `web:mobile`(390×844)이고, 앱 자리에는 URL을 쓴다.
좌표는 보이는 영역(viewport)의 CSS px다.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .errors import SimapError
from .selectors import Element, Screen

HOME = Path.home() / ".simap" / "web"
PROFILES = {
    "web:desktop": {"name": "웹 브라우저 (데스크톱)", "w": 1280, "h": 800, "mobile": False},
    "web:mobile": {"name": "웹 브라우저 (모바일)", "w": 390, "h": 844, "mobile": True},
}
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
KEYS = {  # press 스텝의 이름 → (key, code, 가상 키코드, 글자)
    "enter": ("Enter", "Enter", 13, "\r"),
    "escape": ("Escape", "Escape", 27, ""),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "tab": ("Tab", "Tab", 9, ""),
}

# 화면의 요소를 simap의 요소 모양으로 뽑는다. 문서 순서대로, 화면 밖에 있어도 자리가 있으면 넣는다.
READ_JS = r"""
(() => {
  const out = [];
  const seen = new Set();
  const text = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 120);
  const shown = (el) => {
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none" && Number(st.opacity) > 0.01;
  };
  const kind = (el) => {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute("role") || "").toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "dialog" || role === "dialog" || role === "alertdialog") return "Sheet";
    if (role === "tab" || role === "radio" || (tag === "input" && type === "radio")) return "RadioButton";
    if (role === "switch") return "Switch";
    if (role === "checkbox" || (tag === "input" && type === "checkbox")) return "CheckBox";
    if (tag === "input" && type === "range") return "Slider";
    if (tag === "input" && type === "password") return "SecureTextField";
    if (tag === "input" && ["button", "submit", "reset", "image"].includes(type)) return "Button";
    if (tag === "input" && type !== "hidden") return "TextField";
    if (tag === "textarea" || el.isContentEditable) return "TextField";
    if (tag === "button" || role === "button" || tag === "summary" || tag === "select") return "Button";
    if (tag === "a" && el.hasAttribute("href")) return "Link";
    if (role === "link") return "Link";
    if (/^h[1-6]$/.test(tag) || role === "heading") return "Heading";
    if (tag === "img" || role === "img") return "Image";
    return null;
  };
  const labelOf = (el, k) => {
    const aria = el.getAttribute("aria-label");
    if (aria) return text(aria);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const t = text(by.split(/\s+/).map((i) => (document.getElementById(i) || {}).innerText || "").join(" "));
      if (t) return t;
    }
    if (["TextField", "SecureTextField", "CheckBox", "RadioButton", "Switch", "Slider"].includes(k) && el.labels && el.labels.length)
      return text(el.labels[0].innerText);
    if (k === "TextField" || k === "SecureTextField") return text(el.getAttribute("placeholder") || el.getAttribute("title"));
    if (k === "Sheet") {
      const h = el.querySelector("h1,h2,h3,[role=heading]");
      return text(h ? h.innerText : el.getAttribute("title"));
    }
    if (k === "Image") return text(el.getAttribute("alt") || el.getAttribute("title"));
    if (el.tagName === "INPUT") return text(el.value || el.getAttribute("title"));
    if (el.tagName === "SELECT") return text(el.getAttribute("title") || el.name);
    return text(el.innerText || el.getAttribute("title") || el.getAttribute("alt"));
  };
  const valueOf = (el, k) => {
    if (k === "RadioButton") return (el.checked || el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-checked") === "true") ? "1" : "0";
    if (k === "CheckBox" || k === "Switch") return (el.checked || el.getAttribute("aria-checked") === "true") ? "1" : "0";
    if (k === "TextField" || k === "Slider") return el.isContentEditable ? text(el.innerText) : String(el.value ?? "");
    if (k === "SecureTextField") return el.value ? "•".repeat(el.value.length) : "";
    if (el.tagName === "SELECT") return text((el.selectedOptions[0] || {}).innerText);
    const pressed = el.getAttribute("aria-pressed");
    if (pressed) return pressed === "true" ? "1" : "0";
    return null;
  };
  const push = (el, k, label, value) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || !shown(el)) return;
    const id = el.getAttribute("data-testid") || el.id || el.getAttribute("name") || null;
    if (!id && !label && (value === null || value === "")) return;
    const enabled = !(el.disabled || el.getAttribute("aria-disabled") === "true" || el.closest("[inert]"));
    out.push({type: k, id, label: label || null, value, x: r.x, y: r.y, w: r.width, h: r.height, enabled});
  };
  const inControl = (el) => el.closest("button,a[href],[role=button],[role=link],[role=tab],summary,h1,h2,h3,h4,h5,h6,[role=heading],select,label");
  const walk = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (seen.has(el)) continue;
      seen.add(el);
      const tag = el.tagName.toLowerCase();
      if (["script", "style", "noscript", "template", "option", "head", "meta", "link", "title"].includes(tag)) continue;
      const k = kind(el);
      if (k) {
        push(el, k, labelOf(el, k), valueOf(el, k));
      } else {
        // 글자만 있는 요소: 버튼·링크·제목 안의 글자는 그 요소가 이미 대표한다
        const own = text([...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.nodeValue).join(" "));
        if (own && !inControl(el)) push(el, "StaticText", own, null);
        else if (!own && (el.id || el.getAttribute("data-testid")) && !el.children.length) push(el, "Other", null, null);
      }
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
  return JSON.stringify({w: innerWidth, h: innerHeight, app: location.host || location.href, url: location.href,
                         title: document.title, ready: document.readyState, elements: out});
})()
"""


def find_chrome() -> str | None:
    env = os.environ.get("SIMAP_CHROME")
    if env:
        return env if Path(env).exists() else None
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(path).exists():
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def parse_web_tree(data: dict) -> Screen:
    """페이지에서 뽑아 온 요소 목록을 Screen으로 바꾼다."""
    elements, seen = [], set()
    for e in data.get("elements") or []:
        el = Element(
            type=str(e.get("type") or "Other"),
            id=e.get("id") or None,
            label=e.get("label") or None,
            value=None if e.get("value") is None else str(e.get("value")),
            x=round(float(e.get("x", 0)), 1), y=round(float(e.get("y", 0)), 1),
            w=round(float(e.get("w", 0)), 1), h=round(float(e.get("h", 0)), 1),
            enabled=bool(e.get("enabled", True)),
        )
        if el.w > 0 and el.h > 0 and el not in seen:
            seen.add(el)
            elements.append(el)
    return Screen(w=float(data.get("w") or 0), h=float(data.get("h") or 0), elements=tuple(elements),
                  app=data.get("app") or None)


def normalize_url(url: str) -> str:
    url = str(url).strip()
    if not url:
        raise SimapError("열 주소가 비어 있습니다")
    if "://" not in url and not url.startswith("about:"):
        local = url.startswith(("localhost", "127.0.0.1", "[::1]"))
        url = ("http://" if local else "https://") + url
    return url


class _Socket:
    """CDP용 최소 WebSocket 클라이언트. 글자 프레임만 주고받는다."""

    def __init__(self, url: str, timeout: float = 30):
        if not url.startswith("ws://"):
            raise SimapError(f"브라우저의 연결 주소가 이상합니다: {url}")
        host_port, _, path = url[5:].partition("/")
        host, _, port = host_port.partition(":")
        try:
            self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        except OSError as e:
            raise SimapError(f"브라우저에 연결하지 못했습니다: {e}") from e
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise SimapError("브라우저가 연결을 끊었습니다")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise SimapError("브라우저가 연결을 받아 주지 않았습니다. 다른 도구가 이 탭을 붙잡고 있을 수 있습니다")
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _send(self, text: str):
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else
                                bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise SimapError("브라우저가 연결을 끊었습니다")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv(self) -> str:
        parts = []
        while True:
            b1, b2 = self._read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x8:
                raise SimapError("브라우저가 연결을 닫았습니다")
            if op in (0x9, 0xA):  # ping, pong
                continue
            parts.append(data)
            if b1 & 0x80:
                return b"".join(parts).decode("utf-8", "replace")

    def call(self, method: str, **params) -> dict:
        self.next_id += 1
        mine = self.next_id
        self._send(json.dumps({"id": mine, "method": method, "params": params}))
        while True:
            try:
                msg = json.loads(self._recv())
            except socket.timeout as e:
                raise SimapError(f"브라우저가 제때 답하지 않았습니다 ({method}). 알림창이 떠 있으면 닫으세요") from e
            if msg.get("id") != mine:
                continue  # 다른 명령의 답이나 이벤트
            if "error" in msg:
                raise SimapError(f"브라우저 명령이 실패했습니다 ({method}): {msg['error'].get('message')}")
            return msg.get("result") or {}


class WebBackend:
    def __init__(self, chrome: str | None = None, home: Path | None = None):
        self._chrome = chrome or find_chrome()
        self._home = Path(home) if home else HOME

    # 브라우저 찾기와 켜기
    def _profile(self, udid: str) -> dict:
        if udid not in PROFILES:
            raise SimapError(f"'{udid}' 브라우저는 없습니다. 쓸 수 있는 것: {', '.join(PROFILES)}")
        return PROFILES[udid]

    def _state_file(self, udid: str) -> Path:
        return self._home / f"{udid.split(':', 1)[1]}.json"

    def _port(self, udid: str) -> int | None:
        """이 브라우저가 켜져 있으면 그 디버깅 포트."""
        try:
            port = int(json.loads(self._state_file(udid).read_text(encoding="utf-8"))["port"])
            self._http(port, "/json/version", timeout=2)
            return port
        except (OSError, ValueError, KeyError, TypeError, SimapError):
            return None

    @staticmethod
    def _http(port: int, path: str, timeout: float = 5, method: str = "GET"):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode() or "null")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise SimapError(f"브라우저가 답하지 않습니다: {e}") from e

    def devices(self) -> list[dict]:
        if not self._chrome:
            return []
        return [{"udid": udid, "name": p["name"], "os": f"Chrome {p['w']}×{p['h']}", "booted": self._port(udid) is not None}
                for udid, p in PROFILES.items()]

    def boot(self, udid: str) -> None:
        profile = self._profile(udid)
        if self._port(udid) is not None:
            return
        if not self._chrome:
            raise SimapError("Chrome을 찾을 수 없습니다. 설치하거나 SIMAP_CHROME에 실행 파일 경로를 지정하세요")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        data_dir = self._home / "profiles" / udid.split(":", 1)[1]
        data_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self._chrome, f"--remote-debugging-port={port}", f"--user-data-dir={data_dir}",
               "--no-first-run", "--no-default-browser-check", "--disable-search-engine-choice-screen",
               f"--window-size={profile['w']},{profile['h'] + (0 if os.environ.get('SIMAP_WEB_HEADLESS') else 88)}"]
        if os.environ.get("SIMAP_WEB_HEADLESS"):
            cmd.append("--headless=new")
        if profile["mobile"]:
            cmd.append(f"--user-agent={MOBILE_UA}")
        cmd.append("about:blank")
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            raise SimapError(f"브라우저를 켜지 못했습니다: {e}") from e
        self._state_file(udid).write_text(json.dumps({"port": port, "pid": proc.pid}), encoding="utf-8")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self._port(udid) is not None:
                return
            if proc.poll() is not None:
                break
            time.sleep(0.3)
        raise SimapError("브라우저가 30초 안에 켜지지 않았습니다")

    def shutdown(self, udid: str) -> bool:
        """simap이 켠 브라우저를 끈다. 켜져 있지 않았으면 False."""
        if self._port(udid) is None:
            return False
        page = self._page(udid)
        try:
            page.call("Browser.close")
        except SimapError:
            pass
        finally:
            page.close()
            self._state_file(udid).unlink(missing_ok=True)
        return True

    def _page(self, udid: str) -> _Socket:
        """이 브라우저의 맨 앞 탭에 붙는다. 붙을 때마다 화면 크기를 프로필에 맞춘다."""
        profile = self._profile(udid)
        port = self._port(udid)
        if port is None:
            raise SimapError(f"{profile['name']}가 켜져 있지 않습니다. `simap boot {udid}`로 켜세요")
        pages = [t for t in self._http(port, "/json/list") if t.get("type") == "page"]
        if not pages:
            pages = [self._http(port, "/json/new?about:blank", method="PUT")]
        sock = _Socket(pages[0]["webSocketDebuggerUrl"])
        try:
            sock.call("Emulation.setDeviceMetricsOverride", width=profile["w"], height=profile["h"],
                      deviceScaleFactor=0, mobile=profile["mobile"])
        except SimapError:
            sock.close()
            raise
        return sock

    def _eval(self, page: _Socket, expression: str):
        result = page.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            raise SimapError(f"페이지에서 스크립트가 실패했습니다: {(detail.get('exception') or {}).get('description') or detail.get('text')}")
        return (result.get("result") or {}).get("value")

    # 앱(= 주소)
    def install(self, udid: str, app_path: str) -> str:
        raise SimapError("브라우저에는 설치가 없습니다. 주소를 `launch`에 그대로 쓰세요")

    def apps(self, udid: str) -> list[dict]:
        page = self._page(udid)
        try:
            here = json.loads(self._eval(page, "JSON.stringify({url: location.href, title: document.title})"))
        finally:
            page.close()
        if here["url"].startswith("about:"):
            return []
        return [{"bundle": here["url"], "name": here["title"] or here["url"], "user": True}]

    def launch(self, udid: str, bundle: str) -> None:
        url = normalize_url(bundle)
        # 새 탭으로 열린 것이 남아 있으면 다음 실행이 다른 탭에서 시작한다. 맨 앞 탭 하나만 남긴다
        port = self._port(udid)
        if port is not None:
            for tab in [t for t in self._http(port, "/json/list") if t.get("type") == "page"][1:]:
                try:
                    self._http(port, f"/json/close/{tab['id']}")
                except SimapError:
                    pass
        page = self._page(udid)
        try:
            result = page.call("Page.navigate", url=url)
            if result.get("errorText"):
                raise SimapError(f"{url} 을(를) 열지 못했습니다: {result['errorText']}")
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if self._eval(page, "document.readyState") == "complete":
                    return
                time.sleep(0.1)
            raise SimapError(f"{url} 이(가) 30초 안에 다 열리지 않았습니다")
        finally:
            page.close()

    def terminate(self, udid: str, bundle: str) -> None:
        try:
            page = self._page(udid)
        except SimapError:
            return
        try:
            page.call("Page.navigate", url="about:blank")
        finally:
            page.close()

    # 화면
    def screen(self, udid: str) -> Screen:
        page = self._page(udid)
        try:
            return parse_web_tree(json.loads(self._eval(page, READ_JS)))
        finally:
            page.close()

    def screenshot(self, udid: str, path: str) -> None:
        page = self._page(udid)
        try:
            data = page.call("Page.captureScreenshot", format="png").get("data") or ""
        finally:
            page.close()
        try:
            Path(path).write_bytes(base64.b64decode(data))
        except (OSError, ValueError) as e:
            raise SimapError(f"스크린샷을 저장하지 못했습니다: {e}") from e

    # 입력
    def tap(self, udid: str, x: float, y: float, hold: float | None = None) -> None:
        page = self._page(udid)
        try:
            common = {"x": float(x), "y": float(y), "button": "left", "clickCount": 1}
            page.call("Input.dispatchMouseEvent", type="mouseMoved", x=float(x), y=float(y))
            page.call("Input.dispatchMouseEvent", type="mousePressed", **common)
            if hold:
                time.sleep(hold)
            page.call("Input.dispatchMouseEvent", type="mouseReleased", **common)
        finally:
            page.close()

    def swipe(self, udid: str, x1: float, y1: float, x2: float, y2: float, seconds: float) -> None:
        """손가락을 미는 것과 같은 방향으로 내용을 굴린다(위로 밀면 아래쪽 내용이 올라온다)."""
        page = self._page(udid)
        try:
            page.call("Input.dispatchMouseEvent", type="mouseWheel", x=float(x1), y=float(y1),
                      deltaX=float(x1 - x2), deltaY=float(y1 - y2))
            time.sleep(0.3)  # 부드럽게 굴러가는 페이지가 멈출 틈
        finally:
            page.close()

    def type(self, udid: str, text: str) -> None:
        page = self._page(udid)
        try:
            page.call("Input.insertText", text=text)
        finally:
            page.close()

    def press(self, udid: str, button: str) -> None:
        page = self._page(udid)
        try:
            if button in KEYS:
                key, code, vk, text = KEYS[button]
                common = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
                page.call("Input.dispatchKeyEvent", type="keyDown" if not text else "rawKeyDown", **common)
                if text:
                    page.call("Input.dispatchKeyEvent", type="char", text=text, **common)
                page.call("Input.dispatchKeyEvent", type="keyUp", **common)
            elif button == "back":
                self._eval(page, "history.back()")
                time.sleep(0.3)
            elif button == "reload":
                page.call("Page.reload")
                time.sleep(0.3)
            elif button == "home":
                self._eval(page, "scrollTo(0, 0)")
            else:
                raise SimapError(f"브라우저에서 누를 수 있는 것: {', '.join((*KEYS, 'back', 'reload', 'home'))}")
        finally:
            page.close()

    def input_locks(self, udid: str) -> list[Path]:
        return []

    def clear_input_locks(self, udid: str) -> int:
        return 0
