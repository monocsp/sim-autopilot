"""3단계. 화면 지도(map.json)에서 버튼의 자리를 읽어 좌표 문서(coords.json)를 만든다.

입력은 2단계가 남긴 문서 하나다. 기기를 건드리지 않는다. 이름(파이썬 식별자)도 여기서 한 번만 정해
뒤 단계들이 같은 이름을 쓴다.
"""

from __future__ import annotations

import hashlib
import json
import keyword
import re
import unicodedata

VERSION = 1
DANGER_HINT = "위험"


class LocateError(Exception):
    pass


# 글자가 아닌 라벨에 붙일 이름
SYMBOLS = {"+": "더하기", "＋": "더하기", "-": "빼기", "−": "빼기", "－": "빼기", "×": "곱하기", "*": "곱하기",
           "÷": "나누기", "/": "나누기", "=": "같다", "%": "퍼센트", "±": "부호", "⌫": "지우기", "<": "이전",
           ">": "다음", "?": "물음표", "!": "느낌표", "…": "더보기", "✕": "닫기", "×": "곱하기", "♥": "하트", "★": "별"}


def ident(text: str | None, fallback: str = "") -> str:
    """글자를 파이썬 이름으로 바꾼다. 한글은 그대로 쓴다. 쓸 글자가 없으면 fallback."""
    for raw in (text, SYMBOLS.get((text or "").strip()), fallback):
        s = re.sub(r"\W+", "_", unicodedata.normalize("NFKC", raw or "")).strip("_")
        if not s:
            continue
        if s[0].isdigit():
            s = "_" + s
        if keyword.iskeyword(s) or s in RESERVED:
            s += "_"
        if s.isidentifier():
            return s
    return ""


# Page 클래스가 이미 쓰는 이름. 버튼 이름이 이것과 겹치면 뒤에 _를 붙인다
RESERVED = {"id", "title", "anchor", "start", "buttons", "here", "ID", "TITLE", "APP", "SIZE", "PAGES",
            "Page", "Button", "SimError", "Finished", "use", "launch", "terminate", "tap", "long_press", "swipe",
            "scroll_down", "scroll_up", "scroll_to", "type_text", "press_key", "elements", "find", "visible", "read",
            "wait_visible", "wait_gone", "expect_text", "shot", "sleep", "loop", "press", "goto", "at", "current", "log",
            "NotThere", "tap_on", "text_is", "whereami", "XY", "STAMP", "coords", "pages", "simrun", "overlay", "depth"}


def _unique(name: str, used: set) -> str:
    base, n = name, 1
    while name in used:
        n += 1
        name = f"{base}_{n}"
    used.add(name)
    return name


def _kind(action: dict, screen_ids: set) -> str:
    result = action.get("result")
    if result in screen_ids:
        return "go"
    return {"same": "stay", "skipped": "skip", "external": "external", "pending": "untried",
            "unreachable": "unreachable"}.get(result, "untried")


def build(doc: dict) -> dict:
    """map.json 문서 → coords.json 문서."""
    size = doc.get("size")
    if not size or not size[0] or not size[1]:
        raise LocateError("지도에 화면 크기가 없습니다. 이 버전의 simap으로 지도를 다시 만드세요 (simap auto capture)")
    w, h = float(size[0]), float(size[1])
    screen_ids = {s["id"] for s in doc["screens"]}
    used_pages: set = set()
    screens, missing = [], 0
    for s in doc["screens"]:
        page = _unique(ident(s.get("title"), s["id"]) or s["id"], used_pages)
        used: set = set()
        points = []
        alike = [dict(a, result="alike") for a in s.get("alike") or []]
        # 화면에서 보이는 순서(위에서 아래, 왼쪽에서 오른쪽)로 적는다. 같은 이름의 번호도 이 순서로 붙는다
        entries = sorted(enumerate([*s["actions"], *alike]), key=lambda e: (
            int(e[1].get("swipes") or 0), round((e[1].get("frame") or [0, 0])[1], 3), (e[1].get("frame") or [0, 0])[0]))
        for index, a in entries:
            frame = a.get("frame")
            if not frame:
                missing += 1
                continue
            x, y, fw, fh = frame[0] * w, frame[1] * h, frame[2] * w, frame[3] * h
            selector = a.get("selector") or {}
            reason = a.get("reason") or ""
            point = {
                "name": _unique(ident(a.get("label"), selector.get("id") or f"{a['type']}_{index + 1}")
                                or f"{a['type']}_{index + 1}", used),
                "label": a.get("label"), "type": a["type"],
                "x": round(x + fw / 2, 1), "y": round(y + fh / 2, 1),
                "frame": [round(x, 1), round(y, 1), round(fw, 1), round(fh, 1)],
                "swipes": int(a.get("swipes") or 0),
                "kind": "alike" if a.get("result") == "alike" else _kind(a, screen_ids),
            }
            if index < len(s["actions"]):
                point["action"] = index
            if a.get("like"):
                point["like"] = a["like"]
            if point["kind"] == "go":
                point["to"] = a["result"]
            if selector and "point" not in selector:
                point["selector"] = selector
            elif a.get("label"):
                # 하나로 가리키는 셀렉터는 없어도, 누르기 전에 그 자리에 이것이 있는지는 볼 수 있다
                point["check"] = {"label": a["label"], "type": a["type"]}
            if reason:
                point["reason"] = reason
            if DANGER_HINT in reason:
                point["danger"] = True
            if a.get("disabled") or "꺼져" in reason:
                point["disabled"] = True
            if a.get("tab"):
                point["tab"] = True
            if a.get("assumed"):
                point["assumed"] = True
            if a.get("shot"):
                point["shot"] = a["shot"]
            points.append(point)
        screens.append({
            "id": s["id"], "name": page, "title": s.get("title") or s["id"], "shot": s.get("shot"),
            "anchor": s.get("anchor"), "overlay": bool(s.get("overlay")),
            "path": [{"from": e.get("from"), "to": e.get("to"), "label": e.get("label")} for e in s.get("path", [])],
            "points": points,
        })
    if not any(s["points"] for s in screens):
        raise LocateError("지도에 요소의 자리가 없습니다. 이 버전의 simap으로 지도를 다시 만드세요 (simap auto capture)")
    count = lambda kind: sum(1 for s in screens for p in s["points"] if p["kind"] == kind)  # noqa: E731
    stamp = hashlib.sha1(json.dumps([doc["app"], w, h, screens], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    return {
        "platform": platform_of(doc), "version": VERSION, "stamp": stamp, "unit": "pt", "app": doc["app"], "size": [w, h], "complete": not doc.get("partial") and not count("untried"),
        "stats": {"screens": len(screens), "points": sum(len(s["points"]) for s in screens),
                  "go": count("go"), "stay": count("stay"), "skip": count("skip"), "untried": count("untried"),
                  "alike": count("alike"),
                  "scrolled": sum(1 for s in screens for p in s["points"] if p["swipes"]),
                  "danger": sum(1 for s in screens for p in s["points"] if p.get("danger")),
                  "no_frame": missing},
        "screens": screens,
    }


def platform_of(doc):
    device = doc.get("device") or {}
    if isinstance(device, str):
        device = {"udid": device}
    explicit = doc.get("platform") or device.get("platform")
    if explicit:
        return explicit
    udid = device.get("udid") or doc.get("udid")
    if udid:
        return "web" if udid.startswith("web:") else "ios" if re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", udid) else "android"
    return "web" if any(c in (doc.get("app") or "") for c in "/:") else "ios"
