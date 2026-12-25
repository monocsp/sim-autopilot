"""화면 요소와 셀렉터.

셀렉터는 요소 하나를 가리키는 조건 묶음이다. 실행할 때 조건에 맞는 요소가
정확히 하나여야 하고, 없거나 여럿이면 다른 방법으로 넘어가지 않고 실패한다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .errors import Ambiguous, NotFound, SimapError

SELECTOR_KEYS = ("id", "label", "label_contains", "value", "type", "nth", "point")


@dataclass(frozen=True)
class Element:
    type: str
    id: str | None
    label: str | None
    value: str | None
    x: float
    y: float
    w: float
    h: float
    enabled: bool = True

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Screen:
    w: float
    h: float
    elements: tuple[Element, ...]
    app: str | None = None  # 앞에 떠 있는 앱의 이름. 모르면 None


def normalize(sel) -> dict:
    """YAML에 적힌 셀렉터를 dict로 맞춘다. 문자열 하나는 라벨로 본다."""
    if isinstance(sel, str):
        if not sel.strip():
            raise SimapError("셀렉터가 비어 있습니다")
        return {"label": sel}
    if not isinstance(sel, dict) or not sel:
        raise SimapError(f"셀렉터는 문자열이나 조건 묶음이어야 합니다: {sel!r}")
    unknown = [k for k in sel if k not in SELECTOR_KEYS]
    if unknown:
        raise SimapError(
            f"알 수 없는 셀렉터 조건 {unknown}. 쓸 수 있는 조건: {', '.join(SELECTOR_KEYS)}"
        )
    out = dict(sel)
    for key in ("id", "label", "label_contains", "value", "type"):
        if key in out and (not isinstance(out[key], (str, int, float)) or isinstance(out[key], bool)
                           or not str(out[key]).strip()):
            raise SimapError(f"셀렉터의 {key} 값이 비어 있거나 글자가 아닙니다")
    if "point" in out:
        p = out["point"]
        if (
            not isinstance(p, (list, tuple))
            or len(p) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in p)
        ):
            raise SimapError("point는 화면 비율 [가로, 세로]로 적습니다. 예: [0.5, 0.8]")
        if len(out) > 1:
            raise SimapError("point는 다른 조건과 함께 쓸 수 없습니다")
        out["point"] = [float(p[0]), float(p[1])]
    if "nth" in out and (isinstance(out["nth"], bool) or not isinstance(out["nth"], int) or out["nth"] < 1):
        raise SimapError("nth는 1부터 시작하는 순번입니다")
    if "nth" in out and len(out) == 1:
        raise SimapError("nth만으로는 요소를 찾을 수 없습니다. id나 label을 함께 적으세요")
    return out


def describe(sel: dict) -> str:
    """셀렉터를 사람이 읽는 짧은 문구로 바꾼다."""
    if "point" in sel:
        return f"좌표 {sel['point'][0]:.2f}, {sel['point'][1]:.2f}"
    parts = []
    if "id" in sel:
        parts.append(f"#{sel['id']}")
    if "label" in sel:
        parts.append(f"“{sel['label']}”")
    if "label_contains" in sel:
        parts.append(f"“…{sel['label_contains']}…”")
    if "value" in sel:
        parts.append(f"값 {sel['value']}")
    if "type" in sel:
        parts.append(sel["type"])
    text = " ".join(parts)
    if "nth" in sel:
        text += f" {sel['nth']}번째"
    return text


def _matches(el: Element, sel: dict) -> bool:
    if "id" in sel and el.id != sel["id"]:
        return False
    if "label" in sel and el.label != sel["label"]:
        return False
    if "label_contains" in sel and sel["label_contains"] not in (el.label or ""):
        return False
    if "value" in sel and el.value != str(sel["value"]):
        return False
    if "type" in sel and el.type != sel["type"]:
        return False
    return True


def find_all(screen: Screen, sel: dict) -> list[Element]:
    if "point" in sel:
        return []
    return [el for el in screen.elements if _matches(el, sel)]


def resolve_point(screen: Screen, sel: dict) -> tuple[float, float]:
    """셀렉터가 가리키는 탭 위치(포인트 단위)를 돌려준다."""
    if "point" in sel:
        return (sel["point"][0] * screen.w, sel["point"][1] * screen.h)
    el = resolve(screen, sel)
    cx, cy = el.center
    if not (0 <= cx <= screen.w and 0 <= cy <= screen.h):
        raise NotFound(f"{describe(sel)} 요소가 화면 밖에 있습니다. 먼저 스와이프로 화면 안에 들여오세요")
    return (cx, cy)


def resolve(screen: Screen, sel: dict) -> Element:
    found = find_all(screen, sel)
    if "nth" in sel:
        if len(found) < sel["nth"]:
            raise NotFound(
                f"{describe(sel)} 요소가 없습니다 (조건에 맞는 요소 {len(found)}개)"
            )
        return found[sel["nth"] - 1]
    if not found:
        raise NotFound(f"{describe(sel)} 요소가 화면에 없습니다")
    if len(found) > 1:
        outer = _wrapper(found, screen)
        if outer is not None:
            return outer
        hints = ", ".join(describe(suggest(el, screen)) for el in found[:4])
        raise Ambiguous(
            f"{describe(sel)} 조건에 맞는 요소가 {len(found)}개입니다. "
            f"하나만 가리키도록 좁히세요. 후보: {hints}"
        )
    return found[0]


def _wrapper(found: list[Element], screen: Screen) -> Element | None:
    """조건에 맞는 것이 버튼과 그 안의 글자처럼 서로 겹쳐 있으면 한 요소로 보고 바깥 것을 돌려준다.

    SwiftUI의 버튼은 버튼과 안쪽 글자가 같은 라벨로 따로 잡힌다. 어느 쪽을 눌러도 같은 곳이 눌린다.
    화면을 크게 덮는 묶음은 가운데가 엉뚱한 곳일 수 있어 한 요소로 보지 않는다.
    """
    def inside(inner: Element, outer: Element) -> bool:
        return (inner.x >= outer.x - 1 and inner.y >= outer.y - 1
                and inner.x + inner.w <= outer.x + outer.w + 1 and inner.y + inner.h <= outer.y + outer.h + 1)

    for outer in found:
        if screen.h and outer.h > screen.h * 0.25:
            continue
        if all(el is outer or inside(el, outer) for el in found):
            return outer
    return None


def is_visible(screen: Screen, sel: dict) -> bool:
    if "point" in sel:
        raise SimapError("좌표 셀렉터로는 보임 여부를 확인할 수 없습니다")
    found = find_all(screen, sel)
    if "nth" in sel:
        found = found[sel["nth"] - 1 : sel["nth"]]
    return any(_on_screen(el, screen) for el in found)


def _on_screen(el: Element, screen: Screen) -> bool:
    """스크롤해서 화면 밖으로 밀려난 요소는 보이지 않는 것으로 본다."""
    if not screen.w or not screen.h:
        return True
    cx, cy = el.center
    return 0 <= cx <= screen.w and 0 <= cy <= screen.h


# 스크롤은 천천히 민다. 빨리 밀면 관성으로 그때그때 다른 만큼 움직인다 (1초에 화면의 30%면 거의 민 만큼만 간다)
SCROLL_FROM, SCROLL_TO, SCROLL_SECONDS = (0.5, 0.7), (0.5, 0.4), 1.0


def tab_bar_top(screen: Screen) -> float | None:
    """화면 아래 탭 막대의 윗변. 목록의 행이 그 밑에 깔려 있으면 눌러도 탭 막대가 눌린다."""
    tabs = [el.y for el in screen.elements if el.type == "RadioButton" and el.y > screen.h * 0.75]
    return min(tabs) if tabs else None


def tap_area(screen: Screen) -> tuple[float, float]:
    """스크롤해서 들여온 요소를 눌러도 되는 세로 범위. 위쪽 제목 막대와 아래쪽 탭 막대를 피한다."""
    bar = tab_bar_top(screen)
    bottom = screen.h * 0.88
    return screen.h * 0.13, min(bottom, bar) if bar is not None else bottom


def layout(screen: Screen) -> frozenset:
    """요소와 그 자리. 밀었는데 이 값이 그대로면 더 내려가지 않는 것이다."""
    return frozenset((el.type, el.id, el.label, round(el.x), round(el.y), round(el.w), round(el.h))
                     for el in screen.elements)


def suggest(el: Element, screen: Screen) -> dict:
    """요소 하나만 가리키는 가장 튼튼한 셀렉터를 고른다.

    id → 라벨 → 라벨+종류 → 순번 → 좌표 순으로 시도한다. 이 순서는 만들 때의
    추천일 뿐이고, 실행 중에 자동으로 다음 단계로 내려가지는 않는다.
    """
    candidates: list[dict] = []
    if el.type == "RadioButton" and el.label:
        # 탭 막대 단추의 id는 아이콘 이름이고 앱이 뜬 뒤 조금 있다가 붙는다. 이름과 종류로 가리킨다
        candidates.append({"label": el.label, "type": el.type})
    if el.id:
        candidates.append({"id": el.id})
    if el.label:
        candidates.append({"label": el.label})
        candidates.append({"label": el.label, "type": el.type})
    if el.id and el.label:
        candidates.append({"id": el.id, "label": el.label})
    for sel in candidates:
        if find_all(screen, sel) == [el]:
            return sel
    for sel in candidates[::-1]:
        found = find_all(screen, sel)
        if el in found:
            return {**sel, "nth": found.index(el) + 1}
    # 화면 밖이거나 화면 크기를 모를 때도 쓸 수 있는 좌표가 나오도록 0~1로 맞춘다
    cx, cy = el.center
    fx = min(1.0, max(0.0, cx / screen.w)) if screen.w else 0.5
    fy = min(1.0, max(0.0, cy / screen.h)) if screen.h else 0.5
    return {"point": [round(fx, 3), round(fy, 3)]}


def similar(elements: list[dict], target: dict, limit: int = 3) -> list[dict]:
    """못 찾은 셀렉터와 가장 비슷한 요소들. 실패한 뒤 무엇으로 고칠지 알려 주는 데 쓴다."""
    from difflib import SequenceMatcher

    wanted = [str(target[k]) for k in ("label", "label_contains", "id", "value") if target.get(k)]
    if not wanted:
        return []
    squeeze = lambda t: "".join(str(t).split()).lower()
    scored = []
    for el in elements:
        texts = [t for t in (el.get("label"), el.get("id"), el.get("value")) if t]
        if not texts:
            continue
        score = max(SequenceMatcher(None, squeeze(w), squeeze(t)).ratio() for w in wanted for t in texts)
        if score >= 0.6:
            scored.append((score, el))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for score, el in scored:
        pick = {"id": el["id"]} if el.get("id") else {"label": el["label"], "type": el["type"]} if el.get("label") else None
        key = str(pick)
        if not pick or key in seen:
            continue
        seen.add(key)
        out.append({"type": el.get("type"), "id": el.get("id"), "label": el.get("label"), "selector": pick})
        if len(out) >= limit:
            break
    return out


def stability(sel: dict) -> str:
    """셀렉터가 얼마나 덜 깨지는지: stable, label, order, point."""
    if "point" in sel:
        return "point"
    if "nth" in sel:
        return "order"
    if "id" in sel:
        return "stable"
    return "label"
