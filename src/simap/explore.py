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
  - 화면에서 누를 것을 다 눌러 본 뒤에 한 번씩 아래로 내려 새로 보이는 요소를 찾는다. 위로는 올리지
    않는다. 내려야 보이는 요소는 지도에 scroll로 표시하고, 플로우에는 scroll_to 스텝을 넣는다.
  - 내린 화면은 지문이 달라진다. 내려 본 화면에서 본 요소만으로 이루어진 화면이면 같은 화면으로 친다.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import flow as flowmod, selectors as sel
from .errors import Ambiguous, Cancelled, NotFound, SimapError
from .runner import scroll_to

MAP_VERSION = 1
TWIN_MIN = 5  # 모양이 같은 화면으로 묶으려면 누를 수 있는 것이 이만큼은 같아야 한다
TAPPABLE = ("Button", "RadioButton", "Cell", "Link")
SWITCH, FIELD = "스위치는 누르지 않습니다", "입력칸은 누르지 않습니다"
NEVER_TAP = {"CheckBox": SWITCH, "Switch": SWITCH, "TextField": FIELD, "SecureTextField": FIELD,
             "TextArea": FIELD, "Slider": None}
# 지문에 넣는 종류. 본문 글자(StaticText)와 그림은 내용에 따라 바뀌므로 id가 있을 때만 넣는다
STRUCTURAL = (*TAPPABLE, "Heading", "CheckBox", "Switch", "TextField", "SecureTextField", "Sheet")
DENY = (
    "삭제", "지우", "제거", "결제", "구매", "주문", "송금", "이체", "로그아웃", "탈퇴", "전송", "보내기",
    "초기화", "재설정", "차단", "신고", "게시", "비우",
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


class _OutOfBudget(SimapError):
    """누르기·내리기 횟수나 시간 한도에 닿았다. 요소를 못 찾은 것과 구별해 탐색 전체를 끝낸다."""


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


@dataclass
class Options:
    max_screens: int = 30
    max_depth: int = 5
    max_actions: int = 200  # 경로를 다시 밟는 탭도 센다
    max_minutes: float = 10.0
    max_scrolls: int = 8  # 화면 하나에서 아래로 내리는 횟수. 0이면 내리지 않는다
    deny: tuple[str, ...] = DENY
    settle: float = 0.5  # 화면이 멈췄는지 보려고 다시 읽는 간격
    settle_max: float = 8.0
    launch_settle: float = 1.5
    link_settle: float = 2.5  # 링크는 다른 앱을 여는 일이 많고, 그 앱이 뜨는 데 시간이 걸린다


def _norm(text: str | None) -> str:
    return re.sub(r"\d+", "#", text or "")


def _key(el) -> tuple[str, str] | None:
    """지문에 들어갈 (종류, 이름). 들어가지 않는 요소면 None."""
    if el.type == "RadioButton" and el.label:
        return (el.type, _norm(el.label))  # 탭 막대 단추의 id(아이콘 이름)는 앱이 뜨고 조금 뒤에야 붙는다
    if el.id:
        if el.type == "Group" and (len(el.id) > 40 or "?" in el.id):
            return None  # 창·웹뷰처럼 실행마다 바뀌는 긴 식별자
        if el.type in ("Image", "Slider"):
            return None
        return (el.type, "#" + _norm(el.id))
    if el.type in STRUCTURAL and el.label:
        return (el.type, _norm(el.label))
    return None


def _spot(el) -> tuple:
    """sel.layout이 요소 하나를 적는 모양."""
    return (el.type, el.id, el.label, round(el.x), round(el.y), round(el.w), round(el.h))


def placed(screen) -> frozenset:
    """지문에 드는 요소와 그 세로 자리. 내려 둔 화면으로 돌아왔는지 볼 때 쓴다(본문 글자가 바뀌어도 같다)."""
    return frozenset((k, round(el.y)) for el in screen.elements if (k := _key(el)))


def fingerprint(screen) -> tuple[str, frozenset]:
    keys = frozenset(k for k in map(_key, screen.elements) if k)
    digest = hashlib.sha1(json.dumps(sorted(keys), ensure_ascii=False).encode()).hexdigest()[:12]
    return digest, keys


def is_loading(screen) -> bool:
    return any(w in (el.label or "").lower() for el in screen.elements for w in LOADING_WORDS)


def system_prompt(screen):
    """시스템 권한 팝업이면 '허용 안 함' 버튼을 돌려준다. 앱이 띄운 창과 헷갈리지 않게 식별자로 확인한다."""
    if (screen.app or "").endswith(".permissioncontroller"):  # 안드로이드: 권한 창은 시스템의 다른 패키지가 띄운다
        deny = [el for el in screen.elements if el.type == "Button" and (el.id or "").startswith("permission_deny")]
        return deny[0] if deny else None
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


def active_elements(screen, base=None, under=None) -> list:
    """지금 누를 수 있는 층의 요소.

    알림창이나 시트가 떠도 뒤에 깔린 화면의 요소가 목록에 그대로 남는다. 알림창(Sheet)이 있으면
    그 뒤에 나오는 요소만, 직전 화면(base)을 거의 그대로 포함한 채 요소가 늘었으면 늘어난 것만 본다.
    under는 직전 화면이 시트였을 때 그 밑에 깔려 있던 요소다. 시트 안에서 다음 화면으로 넘어가도
    밑의 화면은 그대로 남으니, 그것들이 아직 있으면 뺀 나머지만 본다.
    """
    els = list(screen.elements)
    if under:
        now = set(els)
        if sum(1 for el in under if el in now) >= 0.8 * len(under):
            rest = [el for el in els if el not in under]
            if rest and not any(el.type == "Sheet" for el in rest):
                return rest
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


def fits_on_screen(screen) -> bool:
    """내용이 화면 아래쪽까지 차 있지 않으면 내려 볼 것이 없다고 본다. 내려 보는 한 번을 아낀다."""
    bar = sel.tab_bar_top(screen)
    limit = (bar if bar is not None else screen.h) - screen.h * 0.12
    content = [el for el in screen.elements
               if el.type not in ("Application", "Window", "Group", "RadioButton", "Other") and el.h < screen.h * 0.5]
    return bool(content) and max(el.y + el.h for el in content) < limit


def unsafe_reason(el, deny) -> str | None:
    """누르면 안 되는 요소면 이유를 돌려준다. 후보를 고를 때와 누르기 직전에 둘 다 본다."""
    if not el.enabled:
        return "꺼져 있는 버튼입니다"
    low = f"{el.label or ''} {el.id or ''}".lower()
    hit = next((w for w in deny if w.lower() in low), None)
    return f"위험할 수 있는 이름입니다 (‘{hit}’)" if hit else None


def candidates(screen, active: list, opts: Options, *, groups: dict | None = None, seen: set | None = None,
               area: tuple[float, float] | None = None) -> list[dict]:
    """이 화면에서 눌러 볼 동작과, 누르지 않기로 한 요소(이유 포함).

    내린 화면을 볼 때는 groups와 seen을 이어 받아 이미 다룬 요소를 다시 넣지 않고, area(세로 범위)
    안에 들어온 요소만 받는다. 범위 밖 요소는 다음에 내렸을 때 받는다.
    """
    out: list[dict] = []
    groups = {} if groups is None else groups
    seen = set() if seen is None else seen
    bar = sel.tab_bar_top(screen)
    before = set(seen)  # 앞서 본 화면(내리기 전)에서 이미 받은 요소
    for el in active:
        name = el.label or el.id or el.type
        item = {"type": el.type, "label": name, "text": name}
        if el.type not in NEVER_TAP and el.type not in TAPPABLE:
            continue
        # 탭 막대 단추의 id는 뒤늦게 붙으므로 같은 단추인지 볼 때는 뺀다
        raw = (el.type, None if el.type == "RadioButton" and el.label else el.id, el.label)
        if raw in before:
            continue
        cx, cy = el.center
        if not (0 <= cx <= screen.w and 0 <= cy <= screen.h):
            continue
        if area is not None and not area[0] <= cy <= area[1]:
            continue
        if bar is not None and cy >= bar and el.type != "RadioButton":
            continue  # 탭 막대 밑에 깔린 행. 내리면 올라온다
        seen.add(raw)
        if screen.w and screen.h:  # 스크린샷 위에 요소 자리를 그릴 때 쓴다 (화면 비율)
            item["frame"] = [round(el.x / screen.w, 4), round(el.y / screen.h, 4),
                             round(el.w / screen.w, 4), round(el.h / screen.h, 4)]
        if area is not None:
            item["scroll"] = True
        if not el.enabled:
            item["disabled"] = True
        if el.type in NEVER_TAP:
            if NEVER_TAP[el.type] and (el.id or el.label):
                out.append({**item, "result": "skipped", "reason": NEVER_TAP[el.type]})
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
            # 눌러 보지는 않지만 자리는 적어 둔다 (좌표 코드에 쓴다)
            out.append({**item, "selector": selector, "result": "alike", "like": groups[group]["label"]})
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
    if len(active) == len(screen.elements):  # 제목 없는 탭 화면은 고른 탭의 이름으로 부른다
        for el in screen.elements:
            if el.type == "RadioButton" and el.label and el.value == "1" and el.y > screen.h * 0.75:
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
    swipes: int = 0  # 아래로 내린 횟수
    scroll_done: bool = False
    scroll_limit: bool = False  # 한도 때문에 더 아래는 보지 않았다
    shots: list[str] = field(default_factory=list)  # 내린 뒤의 스크린샷
    alike: list[dict] = field(default_factory=list)  # 번호만 다른 비슷한 요소. 눌러 보지 않고 자리만 적는다
    like: str | None = None  # 제목만 다르고 모양이 같은 화면(상품 상세 같은 것)의 번호. 이 화면의 버튼은 눌러 보지 않는다
    keys: frozenset = field(default_factory=frozenset, repr=False)
    top: frozenset = field(default_factory=frozenset, repr=False)  # 내리기 전의 요소 배치
    frontier: frozenset = field(default_factory=frozenset, repr=False)  # 마지막으로 내려 본 자리의 배치
    place: frozenset = field(default_factory=frozenset, repr=False)  # 이 화면을 떠날 때의 자리 (placed)
    groups: dict = field(default_factory=dict, repr=False)
    seen: set = field(default_factory=set, repr=False)
    under: frozenset = field(default_factory=frozenset, repr=False)  # 시트일 때 그 밑에 깔린 요소

    def to_doc(self) -> dict:
        hidden = ("keys", "top", "frontier", "place", "groups", "seen", "scroll_done", "under")
        return {f: (list(v) if isinstance(v, list) else v) for f, v in self.__dict__.items() if f not in hidden}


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
        self.actions_done = 0  # 탭과 스와이프를 합친 수
        self.swipes_done = 0
        self.broken_swipes = 0
        self.permissions: list[str] = []
        self.notes: list[str] = []
        self.seen_dest: dict[str, list[str]] = {}  # 셀렉터 → 지금까지 도착한 화면들
        self.by_shape: dict[frozenset, str] = {}  # 제목을 뺀 화면의 모양 → 처음 본 화면
        self.started = time.time()
        self._t0 = clock()
        self._last_screen = None
        self.home_app: str | None = None
        self.size: list[float] | None = None  # 화면 크기(pt). 좌표를 만들 때 쓴다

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
                asked = next((el.label for el in screen.elements
                              if (el.type == "Sheet" or el.id == "permission_message") and el.label), "권한 요청")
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
                if screen.w and screen.h:
                    self.size = [screen.w, screen.h]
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
        self._check_budget()
        self.backend.tap(self.udid, *el.center)
        self.actions_done += 1
        self.sleep(self.opts.settle)
        return None

    def _check_budget(self) -> None:
        limit = self._budget_left()
        if limit:
            raise _OutOfBudget(limit)

    def _swipe(self, screen=None) -> bool:
        self._check_budget()
        screen = screen or self._last_screen
        (fx, fy), (tx, ty) = sel.SCROLL_FROM, sel.SCROLL_TO
        try:
            self.backend.swipe(self.udid, fx * screen.w, fy * screen.h, tx * screen.w, ty * screen.h,
                               sel.SCROLL_SECONDS)
        except SimapError:
            # 스크롤은 누르기가 아니다. 다시 밀지 않고, 부른 쪽이 화면을 읽어 움직였는지 보고 이어 간다
            self.broken_swipes += 1
            if self.broken_swipes > 5:
                raise
            self.notes.append("내리는 도중 입력이 끊긴 적이 있습니다. 다시 밀지 않고 화면을 읽어 이어 갔습니다")
            self.actions_done += 1
            self.sleep(self.opts.settle)
            return False
        self.actions_done += 1
        self.swipes_done += 1
        self.sleep(self.opts.settle)
        return True

    def _scroll_to(self, selector: dict, node: Node | None = None) -> bool:
        """요소가 누를 수 있는 자리에 올 때까지 내린다. 플로우의 scroll_to 스텝과 같은 규칙이다.

        node를 주면 더 엄격하게 본다. 화면 위쪽에 걸친 요소는 처음 자리 그대로일 때만(움직이지 않는
        막대의 버튼) 받는다. 제목 막대 밑으로 올라간 행을 누르면 막대가 눌린다.
        """
        try:
            el, screen, _ = scroll_to(selector, read=self.observe, swipe=self._swipe,
                                      max_swipes=self.opts.max_scrolls + 1)
        except (NotFound, Ambiguous):
            return False
        return node is None or el.center[1] >= sel.tap_area(screen)[0] or _spot(el) in node.top

    def _lookup(self, screen, source: Node | None = None, selector: dict | None = None) -> Node | None:
        """이미 아는 화면이면 그 화면.

        내려 둔 화면은 지문이 처음과 다르다. 지문만으로 '본 요소의 일부만 있으면 같은 화면'이라고 하면
        요소가 적은 다른 화면까지 합쳐지므로, 두 경우에만 같은 화면으로 친다.
          - 떠날 때와 요소의 자리가 똑같다 (뒤로 가기나 탭으로 돌아왔다)
          - 방금 그 화면에서 눌렀는데, 누른 요소가 그대로 있고 본 적 있는 요소만 보인다 (화면이 안 바뀌었다)
        """
        fp, keys = fingerprint(screen)
        if fp in self.by_fp:
            return self.nodes[self.by_fp[fp]]
        if not keys:
            return None
        here = placed(screen)
        for node in self.nodes.values():
            if node.swipes and node.place == here:
                return node
        if source is not None and source.swipes and selector and keys <= source.keys:
            try:
                sel.resolve(screen, selector)
                return source
            except SimapError:
                pass
        return None

    # 화면 등록 -----------------------------------------------------------

    def _register(self, screen, source: Node | None, edge: dict | None, base=None) -> Node | None:
        fp, keys = fingerprint(screen)
        known = self._lookup(screen, source, edge["selector"] if edge else None)
        if known is not None:
            return known
        if len(self.nodes) >= self.opts.max_screens:
            return None
        active = active_elements(screen, base, under=source.under if source else None)
        node_id = f"S{len(self.nodes) + 1}"
        title = _title(active, screen) or f"화면 {len(self.nodes) + 1}"
        same = sum(1 for n in self.nodes.values() if n.title == title or n.title.startswith(f"{title} ("))
        if same:
            title = f"{title} ({same + 1})"
        depth = source.depth + 1 if source else 0
        node = Node(
            id=node_id, fingerprint=fp, title=title, depth=depth,
            path=(source.path + [edge]) if source and edge else [],
            actions=[],
            anchor=_anchor(screen, active, source.keys if source else frozenset()),
            overlay=len(active) < len(screen.elements), elements=len(screen.elements), keys=keys,
        )
        if node.overlay:
            node.under = frozenset(screen.elements) - frozenset(active)
        found = candidates(screen, active, self.opts, groups=node.groups, seen=node.seen)
        node.actions = [a for a in found if a["result"] != "alike"]
        node.alike = [a for a in found if a["result"] == "alike"]
        node.top = node.frontier = sel.layout(screen)
        # 알림창과 시트는 내리지 않는다. 시트는 밀면 크기가 바뀌거나 닫힐 수 있다
        node.scroll_done = (node.overlay or self.opts.max_scrolls <= 0 or depth >= self.opts.max_depth
                            or fits_on_screen(screen))
        if depth >= self.opts.max_depth:
            for a in node.actions:
                if a["result"] == "pending":
                    a.update(result="skipped", reason=f"깊이 {self.opts.max_depth} 한도", limit=True)
        # 제목만 다르고 모양이 같은 화면(상품마다 있는 상세 화면 같은 것)은 처음 본 하나만 눌러 본다
        # 모양은 누를 수 있는 것들로 본다. 상품 이름이나 값 같은 글자는 화면마다 달라도 된다
        shape = frozenset((a["type"], (a.get("selector") or {}).get("id") or a.get("label"))
                          for a in found if not a.get("tab"))
        twin = self.by_shape.setdefault(shape, node_id) if len(shape) >= TWIN_MIN else node_id
        if twin != node_id and source is not None:
            node.like = twin
            node.scroll_done = True
            for a in node.actions:
                if a["result"] != "pending" or a.get("tab"):
                    continue
                if a.get("selector") == {"id": "BackButton"}:
                    a.update(result=source.id, assumed=True)
                else:
                    a["result"] = "alike"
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
        here = self._lookup(screen)
        root = self.nodes["S1"]
        if here is not root:
            # 다른 앱에서 돌아오는 길이면 앱이 앞에 뜨기까지 더 걸린다. 누르지 않고 한 번만 더 읽어 본다
            self.sleep(self.opts.launch_settle * 2)
            here = self._lookup(self.observe())
        if here is not root:
            self.notes.append("앱을 다시 실행했더니 처음과 다른 화면에서 시작했습니다. 앱이 이전 상태를 기억하는 것 같습니다")
            target.failures += 1
            return here
        for edge in target.path:
            if self.stop():
                raise Cancelled("중단 요청으로 멈췄습니다")
            if self._budget_left():
                return here
            if (edge.get("scroll") and not self._scroll_to(edge["selector"])) or self._tap(edge["selector"]):
                target.failures += 1
                return here
            screen = self.observe()
            here = None if left_app(screen, self.home_app) else self._lookup(screen)
            if here is None or here.id != edge["to"]:
                target.failures += 1
                self.notes.append(f"{target.title}({target.id})까지 가는 경로가 다시 밟을 때 달라졌습니다")
                return here
        return here

    def _next_target(self) -> Node | None:
        waiting = [n for n in self.nodes.values()
                   if n.failures < 2 and (not n.scroll_done or any(a["result"] == "pending" for a in n.actions))]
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
                pending = [a for a in current.actions if a["result"] == "pending"] if current is not None else []
                action = pending[0] if pending else None
                # 마지막 하나를 누르면 이 화면을 떠나기 쉽다. 떠나기 전에, 와 있는 김에 내려 본다
                if current is not None and not current.scroll_done and current.failures < 2 and (
                        not pending or (len(pending) == 1 and sel.layout(self._last_screen) == current.frontier)):
                    current = self._scan(current)
                    self._save(reason="탐색하는 중", partial=True)
                    continue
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
        except _OutOfBudget as e:
            reason = str(e)
        except Cancelled:
            reason = "중단 요청으로 멈췄습니다"
        except KeyboardInterrupt:
            reason = "Ctrl-C로 멈췄습니다"
        except SimapError as e:
            reason = f"오류로 멈췄습니다: {e}"
            # 도중에 끊긴 탐색이 먼저 만든 더 나은 지도를 지우지 않게 한다
            try:
                before = len(json.loads((self.final / "map.json").read_text(encoding="utf-8"))["screens"])
            except (OSError, ValueError, KeyError):
                before = 0
            if before > len(self.nodes):
                shutil.rmtree(self.out, ignore_errors=True)
                raise SimapError(f"{e} 화면 {len(self.nodes)}개까지만 보고 멈춰서, 먼저 만든 지도(화면 {before}개)를 그대로 두었습니다.") from e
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
        if node.swipes:
            here = self._reach(node, action)
            if here is not node:
                action.update(result="unreachable", reason="내려야 보이는 요소인데 다시 찾지 못했습니다"
                              if action.get("scroll") else "이 화면까지 다시 가지 못했습니다")
                return here
        before = self._last_screen
        node.place = placed(before)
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
        if action.get("scroll"):
            edge["scroll"] = True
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
                dest.scroll_done = dest.overlay or self.opts.max_scrolls <= 0
        action["result"] = "same" if dest is node else dest.id
        self.seen_dest.setdefault(key, []).append(dest.id)
        return dest

    # 스크롤 --------------------------------------------------------------

    def _in_reach(self, node: Node, action: dict) -> bool:
        """지금 화면에서 이 동작의 요소를 바로 누를 수 있는지."""
        screen = self._last_screen
        try:
            el = sel.resolve(screen, action["selector"])
        except SimapError:
            return False
        if _spot(el) in node.top:
            return True  # 내리기 전과 같은 자리: 아직 안 내렸거나, 내려도 움직이지 않는 막대의 버튼이다
        top, bottom = sel.tap_area(screen)
        return top <= el.center[1] <= bottom

    def _reach(self, node: Node, action: dict) -> Node | None:
        """내려 본 화면에서 동작의 요소가 눌리는 자리에 오게 한다. 있는 화면을 돌려준다(node가 아니면 실패)."""
        if self._in_reach(node, action):
            return node
        if action.get("scroll") and self._scroll_to(action["selector"], node):
            return node
        # 위로는 올리지 않으므로 앱을 다시 실행해 처음 자리에서 다시 찾는다
        here = self._goto(node)
        if here is not node:
            return here
        if self._in_reach(node, action):
            return node
        if action.get("scroll") and self._scroll_to(action["selector"], node):
            return node
        return None

    def _scan(self, node: Node) -> Node | None:
        """한 번 더 내려 새로 보이는 요소를 동작에 더한다. 있는 화면을 돌려준다."""
        screen = self._last_screen
        here = sel.layout(screen)
        if here != node.frontier:
            if here != node.top:
                at = self._goto(node)
                if at is not node:
                    if node.failures >= 2:
                        node.scroll_done = True
                    return at
            for _ in range(node.swipes):
                self._swipe()
            screen = self.observe()
        sent = self._swipe(screen)
        after = self.observe()
        if left_app(after, self.home_app):
            node.scroll_done = True
            return None
        active = active_elements(after)
        moved = sel.layout(after) != sel.layout(screen)
        if not sent and not moved:
            return node  # 끊겨서 안 움직인 것이다. 끝에 닿았다고 보지 않고 다음 차례에 다시 내려 본다
        if moved:
            node.swipes += 1
            area = sel.tap_area(after)
        else:
            node.scroll_done = True  # 더 내려가지 않는다. 범위 밖이라 미뤄 둔 것까지 받는다
            area = (sel.tap_area(after)[0], after.h) if node.swipes else None
            if area is None:
                return node
        found = candidates(after, active, self.opts, groups=node.groups, seen=node.seen, area=area)
        node.actions.extend(a for a in found if a["result"] != "alike")
        node.alike.extend(a for a in found if a["result"] == "alike")
        node.keys = node.keys | fingerprint(after)[1]
        node.frontier = sel.layout(after)
        node.place = placed(after)
        if found:
            name = f"{node.id}-{node.swipes + (0 if moved else 1)}.png"
            try:
                self.backend.screenshot(self.udid, str(self.out / name))
                node.shots.append(name)
                for a in found:
                    a["shot"] = name
            except SimapError:
                pass
        for a in found:
            a["swipes"] = node.swipes  # 맨 위에서 몇 번 내린 자리의 좌표인지
        if moved and node.swipes >= self.opts.max_scrolls:
            node.scroll_done = node.scroll_limit = True
        self.on_event({"kind": "scroll", "id": node.id, "title": node.title, "swipes": node.swipes,
                       "actions": sum(1 for a in found if a["result"] == "pending")})
        return node

    def _twin_actions(self, node: Node) -> list[dict]:
        """모양이 같은 화면의 버튼은 처음 본 화면에서 눌러 본 결과를 미루어 적는다."""
        tpl = self.nodes[node.like]
        key = lambda a: json.dumps(a.get("selector"), sort_keys=True, ensure_ascii=False)  # noqa: E731
        why = f"‘{tpl.title}’ 화면과 같은 모양이라 눌러 보지 않았습니다"
        why_not_yet = (f"‘{tpl.title}’ 화면과 같은 모양인데, 그 화면에서도 아직 눌러 보지 못했습니다 "
                       "(탐색이 한도에 닿아 도중에 끝남. 한도를 늘려 다시 탐색하거나 ‘플로우 만들기’에서 직접 누르며 만드세요)")

        def borrowed(a: dict, t: dict | None) -> dict:
            r = t["result"] if t else None
            if r in self.nodes or r in ("same", "external"):
                return {**a, "result": r, "assumed": True}
            if r == "skipped":
                return {**a, "result": "skipped", "reason": t.get("reason", why)}
            if t is not None and r == "pending":
                # 처음 본 화면에서도 아직 못 눌러 봤다. 지도가 한도에 닿아 도중에 끝난 것이다
                return {**a, "result": "skipped", "reason": why_not_yet, "limit": True}
            return {**a, "result": "skipped", "reason": why}

        theirs = {key(a): a for a in tpl.actions if a.get("selector")}
        out = [borrowed(a, theirs.get(key(a))) if a["result"] == "alike" else a for a in node.actions]
        mine = {key(a) for a in node.actions if a.get("selector")}
        # 내려야 보이는 버튼은 이 화면에서 내려 보지 않았으니 자리도 처음 본 화면의 것을 빌린다
        out += [borrowed(t, t) | {"assumed": True} for t in tpl.actions
                if t.get("scroll") and t.get("selector") and key(t) not in mine]
        return out

    def _save(self, *, reason: str, partial: bool) -> dict:
        screens = [n.to_doc() | ({"actions": self._twin_actions(n)} if n.like else {}) for n in self.nodes.values()]
        count = lambda r: sum(1 for n in self.nodes.values() for a in n.actions if a["result"] == r)  # noqa: E731
        doc = {
            "version": MAP_VERSION, "app": self.app, "device": self.udid, "partial": partial,
            "size": self.size,
            "started": round(self.started, 1), "ended": round(time.time(), 1), "stop_reason": reason,
            "options": {"max_screens": self.opts.max_screens, "max_depth": self.opts.max_depth,
                        "max_actions": self.opts.max_actions, "max_minutes": self.opts.max_minutes,
                        "max_scrolls": self.opts.max_scrolls},
            "stats": {"screens": len(screens), "taps": self.actions_done - self.swipes_done,
                      "scrolls": self.swipes_done, "pending": count("pending"),
                      "skipped": count("skipped"), "external": count("external"),
                      "unreachable": count("unreachable"),
                      "omitted": sum(a.get("omitted", 0) for n in self.nodes.values() for a in n.actions),
                      "twins": sum(1 for n in self.nodes.values() if n.like)},
            "permissions": self.permissions, "notes": sorted(set(self.notes)), "screens": screens,
        }
        tmp = self.out / "map.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.out / "map.json")
        return doc


# 지도 읽기와 플로우 만들기 -----------------------------------------------

def maps_dir(ws) -> Path:
    return ws.runs_dir.parent / "maps"


def app_key(app: str) -> str:
    """앱을 폴더 이름으로 쓸 수 있는 글자로 바꾼다. 번들 ID는 그대로, 웹 주소는 프로토콜을 떼고 나머지를 _로 잇는다.

    `a/b`와 `a_b`처럼 글자를 바꾸면 같아지는 주소가 한 폴더를 쓰지 않게, 주소로 만든 짧은 해시를 뒤에 붙인다.
    프로토콜, 맨 끝의 /, # 뒤는 같은 앱으로 본다.
    """
    app = (app or "").strip()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", app):
        return app
    if "/" in app or ":" in app:  # 웹 주소
        whole = re.sub(r"^[a-z]+://", "", app).split("#", 1)[0].rstrip("/")
        key = re.sub(r"[^A-Za-z0-9.-]+", "_", whole.split("?", 1)[0]).strip("_.")
        if key:
            return f"{key[:60]}-{hashlib.sha1(whole.encode()).hexdigest()[:8]}"
    raise SimapError("앱은 번들 ID나 웹 주소로 적습니다. 예: com.example.app, example.com/page")


def map_dir(ws, app: str) -> Path:
    return maps_dir(ws) / app_key(app)


def list_maps(ws) -> list[dict]:
    out, apps = [], set()
    # 탐색하는 중인 지도(.tmp)는 그 앱의 지도가 아직 없을 때만 보여 준다
    for path in sorted(maps_dir(ws).glob("*/map.json"), key=lambda p: (p.parent.name.endswith(".tmp"), p.parent.name)):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if doc.get("app") in apps:
            continue
        apps.add(doc.get("app"))
        out.append(doc)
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
        if edge.get("scroll"):
            steps.append({**step, "do": "scroll_to"})
        steps.append(step)
        anchor = by_id[edge["to"]].get("anchor")
        if anchor:
            steps.append({"do": "wait_visible", "target": anchor})
    return flowmod.flow_from_dict(name, {"app": doc["app"], "steps": steps})


ROUTE_STEPS = ("sleep", "screenshot", "swipe")  # 순서에 끼워 넣을 수 있는, 화면을 옮기지 않는 스텝


def flow_from_route(doc: dict, blocks: list, name: str) -> tuple[flowmod.Flow, list[str]]:
    """지도에서 고른 버튼을 순서대로 누르는 플로우. 순서가 지도와 안 맞는 곳은 경고로 돌려준다.

    blocks의 항목은 `{"screen": "S1", "action": 3}`(그 화면의 3번 동작을 누름)이나
    `{"step": {...}}`(쉬기, 스크린샷, 스와이프)이다.
    """
    if not isinstance(blocks, list) or not blocks:
        raise SimapError("순서에 블록이 하나 이상 있어야 합니다")
    if len(blocks) > 200:
        raise SimapError("블록은 200개까지 넣을 수 있습니다")
    by_id = {s["id"]: s for s in doc["screens"]}
    steps: list[dict] = [{"do": "launch"}]
    if by_id["S1"].get("anchor"):
        steps.append({"do": "wait_visible", "target": by_id["S1"]["anchor"]})
    here: str | None = "S1"
    warnings: list[str] = []
    for n, block in enumerate(blocks, 1):
        if not isinstance(block, dict):
            raise SimapError(f"{n}번 블록을 읽을 수 없습니다")
        if "step" in block:
            step = flowmod.parse_step(block["step"])
            if step["do"] not in ROUTE_STEPS:
                raise SimapError(f"{n}번 블록: 여기에는 쉬기, 스크린샷, 스와이프만 넣을 수 있습니다")
            steps.append(step)
            continue
        screen = by_id.get(block.get("screen"))
        index = block.get("action")
        if screen is None or isinstance(index, bool) or not isinstance(index, int) \
                or not 0 <= index < len(screen["actions"]):
            raise SimapError(f"{n}번 블록이 가리키는 버튼이 지도에 없습니다. 지도를 다시 만들었다면 순서를 새로 짜세요")
        action = screen["actions"][index]
        # 탐색이 누르지 않기로 한 것은 여기서도 넣지 않는다. 누르기 직전에 위험한 이름으로 바뀐 버튼은 셀렉터가 남아 있다
        if "selector" not in action or action["result"] in ("skipped", "unreachable", "pending"):
            why = action.get("reason") or "탐색 때 눌러 보지 않은 요소입니다"
            raise SimapError(f"{n}번 블록 ‘{action['label']}’은(는) 순서에 넣을 수 없습니다: {why}")
        if here != screen["id"]:
            was = f"{here} {by_id[here]['title']}" if here else "지도에 없는 곳"
            warnings.append(f"{n}번 ‘{action['label']}’은(는) {screen['id']} {screen['title']} 화면의 버튼인데, "
                            f"앞 블록까지 하면 {was}에 있습니다")
        step = {"do": "tap", "target": action["selector"]}
        if "label" not in action["selector"]:
            step["note"] = action["label"]
        if action.get("scroll"):
            steps.append({**step, "do": "scroll_to"})
        steps.append(step)
        result = action["result"]
        if result in by_id:
            here = result
            if by_id[result].get("anchor") and result != screen["id"]:
                steps.append({"do": "wait_visible", "target": by_id[result]["anchor"]})
        elif result == "same":
            here = screen["id"]
        else:
            here = None  # 다른 앱으로 나갔거나, 탐색 때 눌러 보지 못한 버튼
    return flowmod.flow_from_dict(name, {"app": doc["app"], "steps": steps}), warnings


def path_text(doc: dict, screen: dict) -> str:
    if not screen["path"]:
        return "앱을 실행하면 바로"
    return " → ".join(("(내려서) " if edge.get("scroll") else "") + edge["label"] for edge in screen["path"])
