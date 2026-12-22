"""화면 자동 탐색.

앱에서 누를 수 있는 요소를 하나씩 눌러 보며 화면 지도(화면과, 무엇을 누르면 어디로 가는지)를
만든다. 모델 없이 규칙만으로 돈다. 지도에서 화면을 고르면 거기까지 가는 플로우를 만들어 준다.

정한 규칙:
  - 화면이 같은지는 '지문'으로 본다. 지문은 버튼·제목·id 있는 요소의 (종류, id나 라벨) 모음이고
    숫자는 #으로 바꾼다. 그래서 "항목 1 상세"와 "항목 2 상세"는 같은 화면으로 친다.
  - 이미 와 있는 화면에서 이어서 탐색한다. 다른 화면으로 가야 할 때만 앱을 다시 실행해
    기록해 둔 경로를 재생하고, 단계마다 도착한 화면이 기록과 같은지 확인한다.
  - 탭이나 입력은 한 번만 보낸다. 결과가 이상해도 다시 누르지 않는다.
  - 누르지 않는 것: 위험해 보이는 이름, 스위치, 입력칸, 꺼진 버튼, 하나로 가리킬 수 없는 요소,
    모달 뒤에 깔린 요소. 건너뛴 것은 이유와 함께 지도에 남긴다.
  - 스크롤은 하지 않는다. 처음 보이는 요소만 다룬다.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import flow as flowmod, selectors as sel
from .errors import Cancelled, SimapError

MAP_VERSION = 1
TAPPABLE = ("Button", "RadioButton", "Cell", "Link")
SWITCH, FIELD = "스위치는 누르지 않습니다", "입력칸은 누르지 않습니다"
NEVER_TAP = {"CheckBox": SWITCH, "Switch": SWITCH, "TextField": FIELD, "SecureTextField": FIELD,
             "TextArea": FIELD, "Slider": None}
# 지문에 넣는 종류. 본문 글자(StaticText)와 그림은 내용에 따라 바뀌므로 id가 있을 때만 넣는다
STRUCTURAL = (*TAPPABLE, "Heading", "CheckBox", "Switch", "TextField", "SecureTextField", "Sheet")
DENY = (
    "삭제", "지우", "제거", "결제", "구매", "주문", "송금", "이체", "로그아웃", "탈퇴", "전송", "보내기",
    "초기화", "재설정", "차단", "신고", "게시",
    "delete", "remove", "erase", "pay", "buy", "purchase", "order", "sign out", "log out", "logout",
    "send", "reset", "submit", "post", "block", "report",
)
LOADING_WORDS = ("불러오는 중", "로딩", "잠시만", "loading")
SYSTEM_DENY_LABELS = ("허용 안 함", "Don’t Allow", "Don't Allow")

WARNING = (
    "자동 탐색은 앱의 버튼을 실제로 누릅니다. 데이터, 서버, 권한 상태가 바뀔 수 있고 "
    "앱을 다시 실행해도 되돌아가지 않습니다.\n"
    "테스트 계정과, 초기화해도 되는 시뮬레이터에서 쓰세요. 위험해 보이는 이름의 버튼은 건너뛰지만 "
    "이름만으로 다 걸러지지는 않습니다.\n"
    "권한을 묻는 창이 뜨면 ‘허용 안 함’을 누릅니다.\n"
    "화면의 글자와 스크린샷이 지도 파일에 저장되고, 같은 앱의 이전 지도는 새 지도로 바뀝니다. "
    "지도는 누를 수 있었던 범위만 담고 앱 전체를 보장하지 않습니다."
)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


@dataclass
class Options:
    max_screens: int = 30
    max_depth: int = 5
    max_actions: int = 200  # 경로를 다시 밟는 탭도 센다
    max_minutes: float = 10.0
    deny: tuple[str, ...] = DENY
    settle: float = 0.5  # 화면이 멈췄는지 보려고 다시 읽는 간격
    settle_max: float = 8.0
    launch_settle: float = 1.5
    link_settle: float = 2.5  # 링크는 다른 앱을 여는 일이 많고, 그 앱이 뜨는 데 시간이 걸린다


def _norm(text: str | None) -> str:
    return re.sub(r"\d+", "#", text or "")


def _key(el) -> tuple[str, str] | None:
    """지문에 들어갈 (종류, 이름). 들어가지 않는 요소면 None."""
    if el.id:
        if el.type == "Group" and (len(el.id) > 40 or "?" in el.id):
            return None  # 창·웹뷰처럼 실행마다 바뀌는 긴 식별자
        if el.type in ("Image", "Slider"):
            return None
        return (el.type, "#" + _norm(el.id))
    if el.type in STRUCTURAL and el.label:
        return (el.type, _norm(el.label))
    return None


def fingerprint(screen) -> tuple[str, frozenset]:
    keys = frozenset(k for k in map(_key, screen.elements) if k)
    digest = hashlib.sha1(json.dumps(sorted(keys), ensure_ascii=False).encode()).hexdigest()[:12]
    return digest, keys


def is_loading(screen) -> bool:
    return any(w in (el.label or "").lower() for el in screen.elements for w in LOADING_WORDS)


def system_prompt(screen):
    """시스템 권한 팝업이면 '허용 안 함' 버튼을 돌려준다. 앱이 띄운 창과 헷갈리지 않게 식별자로 확인한다."""
    if not any(el.type == "Sheet" and (el.id or "").startswith("kTCCService") for el in screen.elements):
        return None
    for el in screen.elements:
        if el.type == "Button" and el.label in SYSTEM_DENY_LABELS:
            return el
    return None


def left_app(screen, home: str | None = None) -> bool:
    """다른 앱으로 넘어갔는지. 앞에 뜬 앱의 이름이 바뀌었거나, 상태 막대에 돌아가기 버튼이 생겼는지 본다."""
    if home and screen.app and screen.app != home:
        return True
    return any(el.type == "Button" and (el.id or "").startswith("breadcrumb") for el in screen.elements)


def active_elements(screen, base=None) -> list:
    """지금 누를 수 있는 층의 요소.

    알림창이나 시트가 떠도 뒤에 깔린 화면의 요소가 목록에 그대로 남는다. 알림창(Sheet)이 있으면
    그 뒤에 나오는 요소만, 직전 화면(base)을 거의 그대로 포함한 채 요소가 늘었으면 늘어난 것만 본다.
    """
    els = list(screen.elements)
    sheets = [i for i, el in enumerate(els) if el.type == "Sheet"]
    if sheets:
        box = els[sheets[-1]]

        def inside(el):
            cx, cy = el.center
            return box.x <= cx <= box.x + box.w and box.y <= cy <= box.y + box.h

        return [box] + [el for el in els[sheets[-1] + 1:] if inside(el)]
    if base is not None:
        before = set(base.elements)
        kept = [el for el in els if el in before]
        new = [el for el in els if el not in before]
        if new and before and len(kept) >= 0.8 * len(before):
            return new
    return els


def unsafe_reason(el, deny) -> str | None:
    """누르면 안 되는 요소면 이유를 돌려준다. 후보를 고를 때와 누르기 직전에 둘 다 본다."""
    if not el.enabled:
        return "꺼져 있는 버튼입니다"
    low = f"{el.label or ''} {el.id or ''}".lower()
    hit = next((w for w in deny if w.lower() in low), None)
    return f"위험할 수 있는 이름입니다 (‘{hit}’)" if hit else None


def candidates(screen, active: list, opts: Options) -> list[dict]:
    """이 화면에서 눌러 볼 동작과, 누르지 않기로 한 요소(이유 포함)."""
    out: list[dict] = []
    groups: dict[tuple, dict] = {}
    for el in active:
        name = el.label or el.id or el.type
        item = {"type": el.type, "label": name, "text": name}
        if el.type in NEVER_TAP:
            if NEVER_TAP[el.type] and (el.id or el.label):
                out.append({**item, "result": "skipped", "reason": NEVER_TAP[el.type]})
            continue
        if el.type not in TAPPABLE:
            continue
        cx, cy = el.center
        if not (0 <= cx <= screen.w and 0 <= cy <= screen.h):
            continue
        why = unsafe_reason(el, opts.deny)
        if why:
            out.append({**item, "result": "skipped", "reason": why})
            continue
        selector = sel.suggest(el, screen)
        kind = sel.stability(selector)
        if kind in ("order", "point"):
            why = ("같은 요소가 여럿이라 하나로 가리킬 수 없습니다" if kind == "order"
                   else "이름도 id도 없어 좌표로만 가리킬 수 있습니다")
            out.append({**item, "result": "skipped", "reason": why})
            continue
        # 이름에서 숫자만 다른 요소(목록의 행)는 하나만 눌러 본다
        group = (el.type, _norm(el.id or el.label))
        if group in groups and re.search(r"\d", el.id or el.label or ""):
            groups[group]["omitted"] = groups[group].get("omitted", 0) + 1
            continue
        if el.id == "BackButton":
            item["label"] = f"뒤로 ({el.label})" if el.label and el.label != "Back" else "뒤로"
        action = {**item, "selector": selector, "text": sel.describe(selector), "result": "pending"}
        if el.type == "RadioButton":
            action["tab"] = True
        elif el.type == "Link":
            action["link"] = True
        groups.setdefault(group, action)
        out.append(action)
    return out


def _title(active: list, screen) -> str | None:
    for el in active:
        if el.type == "Heading" and el.label:
            return el.label
    for el in active:
        if el.type == "Sheet" and el.label:
            return el.label
    if len(active) < len(screen.elements):  # 제목 없는 시트나 화면 안에서 새로 나타난 내용
        for el in active:
            if el.type == "StaticText" and el.label:
                return el.label[:30]
    for el in screen.elements:
        if el.type == "Heading" and el.label:
            return el.label
    return None


def _anchor(screen, active: list, source_keys: frozenset) -> dict | None:
    """이 화면에 왔음을 확인할 요소. 직전 화면에는 없고, 하나로 가리킬 수 있는 것을 고른다."""
    ranked = sorted(active, key=lambda el: (el.type != "Heading", el.type != "StaticText", not el.id))
    for el in ranked:
        key = _key(el)
        if not key or key in source_keys:
            continue
        if re.search(r"\d", el.id or el.label or "") and el.type != "Heading":
            continue  # 숫자가 든 이름은 갈 때마다 달라질 수 있다
        # 라벨만 쓰면 직전 화면의 다른 종류 요소와 겹칠 수 있어 종류를 같이 적는다
        selector = {"id": el.id} if el.id else {"label": el.label, "type": el.type}
        if sel.find_all(screen, selector) == [el]:
            return selector
    return None


@dataclass
class Node:
    id: str
    fingerprint: str
    title: str
    depth: int
    path: list[dict]
    actions: list[dict]
    anchor: dict | None = None
    overlay: bool = False
    shot: str | None = None
    elements: int = 0
    failures: int = 0
    keys: frozenset = field(default_factory=frozenset, repr=False)

    def to_doc(self) -> dict:
        doc = asdict(self)
        doc.pop("keys")
        return doc


class Explorer:
    def __init__(self, backend, udid: str, app: str, out_dir: Path, *, options: Options | None = None,
                 on_event: Callable[[dict], None] | None = None, stop: Callable[[], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] | None = None):
        self.backend, self.udid, self.app = backend, udid, app
        self.final = Path(out_dir)
        # 끝까지 간 뒤에 바꿔 놓는다. 도중에 실패해도 이전 지도가 남는다
        self.out = self.final.with_name(self.final.name + ".tmp")
        self.opts = options or Options()
        self.on_event = on_event or (lambda e: None)
        self.stop = stop or (lambda: False)
        self.clock, self.sleep = clock, sleep or _sleep
        self.nodes: dict[str, Node] = {}
        self.by_fp: dict[str, str] = {}
        self.actions_done = 0
        self.permissions: list[str] = []
        self.notes: list[str] = []
        self.seen_dest: dict[str, list[str]] = {}  # 셀렉터 → 지금까지 도착한 화면들
        self.started = time.time()
        self._t0 = clock()
        self._last_screen = None
        self.home_app: str | None = None

    # 화면 읽기 -----------------------------------------------------------

    def observe(self):
        """화면이 멈출 때까지 기다렸다가 읽는다. 시스템 권한 팝업은 거절하고 기록한다."""
        deadline = self.clock() + self.opts.settle_max
        prev = None
        denied = 0
        while True:
            if self.stop():
                raise Cancelled("중단 요청으로 멈췄습니다")
            screen = self.backend.screen(self.udid)
            deny = system_prompt(screen)
            if deny is not None:
                asked = next((el.label for el in screen.elements if el.type == "Sheet" and el.label), "권한 요청")
                self.permissions.append(asked)
                self.on_event({"kind": "permission", "text": asked})
                denied += 1
                if denied > 3:
                    raise SimapError("권한을 묻는 창이 거절해도 계속 떠서 멈췄습니다")
                self.backend.tap(self.udid, *deny.center)
                self.actions_done += 1
                self.sleep(1.0)
                prev = None
                continue
            fp = fingerprint(screen)[0]
            if (fp == prev and not is_loading(screen)) or self.clock() >= deadline:
                self._last_screen = screen
                return screen
            prev = fp
            self.sleep(self.opts.settle)

    def _budget_left(self) -> str | None:
        if self.actions_done >= self.opts.max_actions:
            return f"동작 {self.opts.max_actions}번 한도에 닿았습니다"
        if self.clock() - self._t0 >= self.opts.max_minutes * 60:
            return f"{self.opts.max_minutes:g}분 한도에 닿았습니다"
        return None

    def _tap(self, selector: dict) -> str | None:
        """한 번만 누른다. 누르지 않았으면 이유를 돌려준다.

        같은 id의 버튼이 '다음'에서 '삭제'로 바뀌는 앱이 있어, 누르기 직전의 화면으로 다시 확인한다.
        """
        screen = self._last_screen or self.backend.screen(self.udid)
        try:
            el = sel.resolve(screen, selector)
        except SimapError:
            return "누르려는 순간 요소가 화면에 없었습니다"
        why = unsafe_reason(el, self.opts.deny)
        if why:
            return f"누르기 직전에 다시 보니 {why}"
        self.backend.tap(self.udid, *el.center)
        self.actions_done += 1
        self.sleep(self.opts.settle)
        return None

    # 화면 등록 -----------------------------------------------------------

    def _register(self, screen, source: Node | None, edge: dict | None, base=None) -> Node | None:
        fp, keys = fingerprint(screen)
        if fp in self.by_fp:
            return self.nodes[self.by_fp[fp]]
        if len(self.nodes) >= self.opts.max_screens:
            return None
        active = active_elements(screen, base)
        node_id = f"S{len(self.nodes) + 1}"
        title = _title(active, screen) or f"화면 {len(self.nodes) + 1}"
        same = sum(1 for n in self.nodes.values() if n.title == title or n.title.startswith(f"{title} ("))
        if same:
            title = f"{title} ({same + 1})"
        depth = source.depth + 1 if source else 0
        node = Node(
            id=node_id, fingerprint=fp, title=title, depth=depth,
            path=(source.path + [edge]) if source and edge else [],
            actions=candidates(screen, active, self.opts),
            anchor=_anchor(screen, active, source.keys if source else frozenset()),
            overlay=len(active) < len(screen.elements), elements=len(screen.elements), keys=keys,
        )
        if depth >= self.opts.max_depth:
            for a in node.actions:
                if a["result"] == "pending":
                    a.update(result="skipped", reason=f"깊이 {self.opts.max_depth} 한도", limit=True)
        try:
            self.backend.screenshot(self.udid, str(self.out / f"{node_id}.png"))
            node.shot = f"{node_id}.png"
        except SimapError:
            pass
        if edge:
            edge["to"] = node_id
        self.nodes[node_id] = node
        self.by_fp[fp] = node_id
        self.on_event({"kind": "screen", "id": node_id, "title": title, "depth": depth,
                       "actions": sum(1 for a in node.actions if a["result"] == "pending")})
        return node

    # 이동 ----------------------------------------------------------------

    def _launch(self):
        self.backend.launch(self.udid, self.app)
        self.sleep(self.opts.launch_settle)
        return self.observe()

    def _goto(self, target: Node) -> Node | None:
        """앱을 다시 실행해 target까지 기록된 경로를 밟는다. 도착한 화면(다른 화면일 수도 있다)을 돌려준다."""
        screen = self._launch()
        here = self.nodes.get(self.by_fp.get(fingerprint(screen)[0], ""))
        root = self.nodes["S1"]
        if here is not root:
            self.notes.append("앱을 다시 실행했더니 처음과 다른 화면에서 시작했습니다. 앱이 이전 상태를 기억하는 것 같습니다")
            target.failures += 1
            return here
        for edge in target.path:
            if self.stop():
                raise Cancelled("중단 요청으로 멈췄습니다")
            if self._budget_left():
                return here
            if self._tap(edge["selector"]):
                target.failures += 1
                return here
            screen = self.observe()
            here = None if left_app(screen, self.home_app) else self.nodes.get(self.by_fp.get(fingerprint(screen)[0], ""))
            if here is None or here.id != edge["to"]:
                target.failures += 1
                self.notes.append(f"{target.title}({target.id})까지 가는 경로가 다시 밟을 때 달라졌습니다")
                return here
        return here

    def _next_target(self) -> Node | None:
        waiting = [n for n in self.nodes.values()
                   if n.failures < 2 and any(a["result"] == "pending" for a in n.actions)]
        return min(waiting, key=lambda n: (n.depth, int(n.id[1:]))) if waiting else None

    # 본체 ----------------------------------------------------------------

    def run(self) -> dict:
        shutil.rmtree(self.out, ignore_errors=True)
        self.out.mkdir(parents=True, exist_ok=True)
        reason = "눌러 보기로 한 것은 모두 눌러 봤습니다"
        try:
            screen = self._launch()
            self.home_app = screen.app
            if left_app(screen):
                raise SimapError("앱을 실행했지만 다른 앱 화면이 떠 있습니다")
            current = self._register(screen, None, None)
        except BaseException:
            shutil.rmtree(self.out, ignore_errors=True)  # 아무것도 못 봤으면 이전 지도를 그대로 둔다
            raise
        try:
            while True:
                if self.stop():
                    raise Cancelled("중단 요청으로 멈췄습니다")
                limit = self._budget_left()
                if limit:
                    reason = limit
                    break
                action = None
                if current is not None:
                    action = next((a for a in current.actions if a["result"] == "pending"), None)
                if action is None:
                    target = self._next_target()
                    if target is None:
                        break
                    current = self._goto(target)
                    if current is not target and target.failures >= 2:
                        for a in target.actions:
                            if a["result"] == "pending":
                                a.update(result="unreachable", reason="이 화면까지 다시 가지 못했습니다")
                    self._save(reason="탐색하는 중", partial=True)
                    continue
                current = self._try(current, action)
                self._save(reason="탐색하는 중", partial=True)
                if len(self.nodes) >= self.opts.max_screens and current is None:
                    reason = f"화면 {self.opts.max_screens}개 한도에 닿았습니다"
                    break
        except Cancelled:
            reason = "중단 요청으로 멈췄습니다"
        except KeyboardInterrupt:
            reason = "Ctrl-C로 멈췄습니다"
        except SimapError as e:
            reason = f"오류로 멈췄습니다: {e}"
        doc = self._save(reason=reason, partial=False)
        shutil.rmtree(self.final, ignore_errors=True)
        self.out.replace(self.final)
        return doc

    def _try(self, node: Node, action: dict) -> Node | None:
        """동작 하나를 눌러 보고, 도착한 화면을 돌려준다. 어디인지 모르게 됐으면 None."""
        key = json.dumps(action["selector"], sort_keys=True, ensure_ascii=False)
        dests = self.seen_dest.get(key, [])
        # 탭 막대의 탭은 어느 화면에서 눌러도 같은 곳으로 가는 편이라, 두 번 같은 곳에 갔으면 더 눌러 보지 않는다
        if action.get("tab") and len(dests) >= 2 and len(set(dests)) == 1 and dests[0] != "external":
            action.update(result="same" if dests[0] == node.id else dests[0], assumed=True)
            return node
        before = self._last_screen
        self.on_event({"kind": "tap", "screen": node.id, "text": action["text"], "label": action["label"]})
        why = self._tap(action["selector"])
        if why:
            action.update(result="skipped", reason=why)
            return node
        if action.get("link"):
            self.sleep(self.opts.link_settle)
        screen = self.observe()
        if left_app(screen, self.home_app):
            where = f" ({screen.app})" if screen.app and screen.app != self.home_app else ""
            action.update(result="external", reason=f"다른 앱으로 넘어갔습니다{where}")
            self.seen_dest.setdefault(key, []).append("external")
            return None
        edge = {"selector": action["selector"], "label": action["label"]}
        dest = self._register(screen, node, edge, base=before)
        if dest is None:
            action.update(result="skipped", reason=f"화면 {self.opts.max_screens}개 한도로 새 화면을 기록하지 않았습니다")
            return None
        edge["to"] = dest.id
        if dest is not node and node.depth + 1 < dest.depth:
            # 더 짧은 길을 찾았다. 경로를 바꾸고, 깊이 한도로 미뤄 둔 것을 다시 눌러 볼 대상으로 돌린다
            dest.depth, dest.path = node.depth + 1, node.path + [edge]
            if dest.depth < self.opts.max_depth:
                for a in dest.actions:
                    if a.pop("limit", None):
                        a.pop("reason", None)
                        a["result"] = "pending"
        action["result"] = "same" if dest is node else dest.id
        self.seen_dest.setdefault(key, []).append(dest.id)
        return dest

    def _save(self, *, reason: str, partial: bool) -> dict:
        screens = [n.to_doc() for n in self.nodes.values()]
        count = lambda r: sum(1 for n in self.nodes.values() for a in n.actions if a["result"] == r)  # noqa: E731
        doc = {
            "version": MAP_VERSION, "app": self.app, "device": self.udid, "partial": partial,
            "started": round(self.started, 1), "ended": round(time.time(), 1), "stop_reason": reason,
            "options": {"max_screens": self.opts.max_screens, "max_depth": self.opts.max_depth,
                        "max_actions": self.opts.max_actions, "max_minutes": self.opts.max_minutes},
            "stats": {"screens": len(screens), "taps": self.actions_done, "pending": count("pending"),
                      "skipped": count("skipped"), "external": count("external"),
                      "unreachable": count("unreachable"),
                      "omitted": sum(a.get("omitted", 0) for n in self.nodes.values() for a in n.actions)},
            "permissions": self.permissions, "notes": sorted(set(self.notes)), "screens": screens,
        }
        tmp = self.out / "map.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.out / "map.json")
        return doc


# 지도 읽기와 플로우 만들기 -----------------------------------------------

def maps_dir(ws) -> Path:
    return ws.runs_dir.parent / "maps"


def map_dir(ws, app: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", app or ""):
        raise SimapError("앱은 번들 ID로 적습니다. 예: com.example.app")
    return maps_dir(ws) / app


def list_maps(ws) -> list[dict]:
    out = []
    for path in sorted(maps_dir(ws).glob("*/map.json")):
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def load_map(ws, app: str | None = None) -> dict:
    if app is None:
        found = list_maps(ws)
        if not found:
            raise SimapError("화면 지도가 아직 없습니다. `simap explore --app 번들ID`로 먼저 탐색하세요")
        if len(found) > 1:
            names = ", ".join(m["app"] for m in found)
            raise SimapError(f"지도가 여러 개입니다. --app으로 고르세요: {names}")
        return found[0]
    path = map_dir(ws, app) / "map.json"
    if not path.exists():
        raise SimapError(f"{app}의 화면 지도가 없습니다. `simap explore --app {app}`로 먼저 탐색하세요")
    return json.loads(path.read_text(encoding="utf-8"))


def find_screen(doc: dict, ref: str) -> dict:
    """화면 번호(S3)나 제목으로 화면을 찾는다."""
    ref = ref.strip()
    for s in doc["screens"]:
        if s["id"].lower() == ref.lower() or s["title"] == ref:
            return s
    names = ", ".join(f"{s['id']} {s['title']}" for s in doc["screens"])
    raise SimapError(f"'{ref}' 화면이 지도에 없습니다. 있는 화면: {names}")


def flow_to(doc: dict, screen: dict, name: str) -> flowmod.Flow:
    """앱을 실행해 그 화면까지 가는 플로우. 단계마다 도착을 확인하는 대기를 넣는다."""
    by_id = {s["id"]: s for s in doc["screens"]}
    steps: list[dict] = [{"do": "launch"}]
    start = by_id["S1"].get("anchor")
    if start:
        steps.append({"do": "wait_visible", "target": start})
    for edge in screen["path"]:
        step = {"do": "tap", "target": edge["selector"]}
        if edge.get("label") and "label" not in edge["selector"]:
            step["note"] = edge["label"]
        steps.append(step)
        anchor = by_id[edge["to"]].get("anchor")
        if anchor:
            steps.append({"do": "wait_visible", "target": anchor})
    return flowmod.flow_from_dict(name, {"app": doc["app"], "steps": steps})


def path_text(doc: dict, screen: dict) -> str:
    if not screen["path"]:
        return "앱을 실행하면 바로"
    return " → ".join(edge["label"] for edge in screen["path"])
