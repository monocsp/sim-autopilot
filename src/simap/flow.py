"""플로우 파일: 한 번 수행할 동작의 목록.

YAML에는 짧은 형태로 적고(`- tap: 더하기`), 안에서는 `{"do": "tap", "target": {...}}`
형태로 다룬다. 웹 화면도 이 안쪽 형태를 주고받는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .errors import SimapError
from .selectors import SELECTOR_KEYS, describe, normalize

DIRECTIONS = {
    "up": ((0.5, 0.7), (0.5, 0.3)),
    "down": ((0.5, 0.3), (0.5, 0.7)),
    "left": ((0.8, 0.5), (0.2, 0.5)),
    "right": ((0.2, 0.5), (0.8, 0.5)),
}
DIRECTION_KO = {"up": "위로", "down": "아래로", "left": "왼쪽으로", "right": "오른쪽으로"}
KINDS = (
    "launch", "terminate", "tap", "long_press", "type", "swipe",
    "wait_visible", "wait_gone", "expect_text", "sleep", "press", "screenshot", "scroll_to",
)
TARGET_KINDS = ("tap", "long_press", "wait_visible", "wait_gone", "expect_text", "scroll_to")
SCROLL_MAX = 10  # scroll_to가 따로 적지 않으면 미는 횟수
# 요소를 가리키는 스텝에 붙이는 결과 처리.
#   optional: true      요소가 없으면(조건이 안 맞으면) 회차를 실패시키지 않고 이 스텝을 건너뛴다
#   on_success: done    이 스텝이 성공하면 남은 스텝과 회차를 돌지 않고 루프를 완료로 끝낸다
#   on_success: stop    성공하면 루프를 중단으로 끝낸다
OUTCOME_KEYS = ("optional", "on_success")
ON_SUCCESS = ("done", "stop")
OPTIONAL_TIMEOUT = 2.0  # 건너뛸 수 있는 스텝은 따로 적지 않으면 이만큼만 기다린다
NAME_RE = re.compile(r"^[\w가-힣][\w가-힣 .\-]{0,59}$")


def check_name(name: str, what: str = "이름") -> str:
    name = (name or "").strip()
    if not NAME_RE.match(name) or name.endswith("."):
        raise SimapError(f"{what}은 한글·영문·숫자·공백·-·_만 쓸 수 있고 60자까지입니다: {name!r}")
    return name


def _split_target(value, extra_keys: tuple[str, ...]) -> tuple[dict, dict]:
    """`{id: x, timeout: 5}`에서 셀렉터 부분과 옵션 부분을 나눈다."""
    if isinstance(value, dict):
        opts = {k: value[k] for k in extra_keys if k in value}
        sel = {k: v for k, v in value.items() if k not in extra_keys}
        return normalize(sel), opts
    return normalize(value), {}


def _number(value, what: str, low: float = 0, high: float = 3600) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SimapError(f"{what}은 숫자여야 합니다: {value!r}")
    if not low <= value <= high:
        raise SimapError(f"{what}은 {low:g}에서 {high:g} 사이여야 합니다: {value!r}")
    return float(value)


def _fraction_pair(value, what: str) -> list[float]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 2
        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in value)
    ):
        raise SimapError(f"{what}은 화면 비율 [가로, 세로]로 적습니다. 예: [0.5, 0.7]")
    return [float(value[0]), float(value[1])]


def parse_step(raw) -> dict:
    if isinstance(raw, str):
        raw = {raw: None}
    if isinstance(raw, dict) and "do" in raw:
        return _validate(dict(raw))
    if not isinstance(raw, dict) or len(raw) != 1:
        raise SimapError(f"스텝은 `동작: 값` 한 쌍으로 적습니다: {raw!r}")
    kind, value = next(iter(raw.items()))
    if kind not in KINDS:
        raise SimapError(f"알 수 없는 동작 '{kind}'. 쓸 수 있는 동작: {', '.join(KINDS)}")
    step: dict = {"do": kind}
    if kind in ("launch", "terminate"):
        if value:
            step["app"] = value
    elif kind in ("tap", "wait_visible", "wait_gone"):
        step["target"], opts = _split_target(value, ("timeout", "note", *OUTCOME_KEYS))
        step.update(opts)
    elif kind == "long_press":
        step["target"], opts = _split_target(value, ("timeout", "note", *OUTCOME_KEYS, "seconds"))
        step.update(opts)
    elif kind == "expect_text":
        step["target"], opts = _split_target(value, ("timeout", "note", *OUTCOME_KEYS, "equals", "contains"))
        step.update(opts)
    elif kind == "scroll_to":
        step["target"], opts = _split_target(value, ("note", *OUTCOME_KEYS, "max"))
        step.update(opts)
    elif kind == "type":
        step["text"] = value
    elif kind == "swipe":
        if isinstance(value, str):
            step["direction"] = value
        elif isinstance(value, dict):
            if "do" in value:
                raise SimapError("swipe에 쓸 수 없는 항목: do")
            step.update(value)
        else:
            raise SimapError("swipe는 방향(up/down/left/right)이나 from·to로 적습니다")
    elif kind == "sleep":
        step["seconds"] = value
    elif kind == "press":
        step["button"] = value
    elif kind == "screenshot":
        if value:
            step["name"] = value
    return _validate(step)


def _validate(step: dict) -> dict:
    kind = step.get("do")
    if kind not in KINDS:
        raise SimapError(f"알 수 없는 동작 '{kind}'")
    allowed = {"do"}
    if kind in TARGET_KINDS:
        if "target" not in step:
            raise SimapError(f"{kind}에는 대상 요소가 필요합니다")
        step["target"] = normalize(step["target"])
        allowed |= {"target", "timeout", "note", *OUTCOME_KEYS}
        if "optional" in step:
            if not isinstance(step["optional"], bool):
                raise SimapError("optional은 true나 false로 적습니다")
            if not step["optional"]:
                del step["optional"]
        if "on_success" in step:
            if step["on_success"] in (None, "", "next"):
                del step["on_success"]
            elif step["on_success"] not in ON_SUCCESS:
                raise SimapError("on_success는 done(루프 완료)이나 stop(루프 중단)으로 적습니다")
        if "timeout" in step:
            step["timeout"] = _number(step["timeout"], "timeout", 0, 600)
        if "note" in step:  # 사람이 읽을 요소 이름. 실행에는 쓰지 않는다
            note = str(step["note"]).strip()[:60] if isinstance(step["note"], (str, int, float)) else ""
            if note:
                step["note"] = note
            else:
                del step["note"]
        if kind != "tap" and kind != "long_press" and "point" in step["target"]:
            raise SimapError(f"{kind}는 좌표가 아니라 요소를 가리켜야 합니다")
    if kind in ("launch", "terminate"):
        allowed |= {"app"}
        if "app" in step and not isinstance(step["app"], str):
            raise SimapError("app은 번들 ID 문자열이어야 합니다")
    elif kind == "long_press":
        allowed |= {"seconds"}
        step["seconds"] = _number(step.get("seconds", 1.0), "seconds", 0.1, 10)
    elif kind == "scroll_to":
        allowed |= {"max"}
        step["max"] = int(_number(step.get("max", SCROLL_MAX), "max", 1, 50))
    elif kind == "expect_text":
        allowed |= {"equals", "contains"}
        if ("equals" in step) == ("contains" in step):
            raise SimapError("expect_text에는 equals와 contains 중 하나만 적습니다")
        key = "equals" if "equals" in step else "contains"
        step[key] = str(step[key])
    elif kind == "type":
        allowed |= {"text"}
        if isinstance(step.get("text"), bool) or not isinstance(step.get("text"), (str, int, float)) or step["text"] == "":
            raise SimapError("type에는 입력할 글자가 필요합니다")
        step["text"] = str(step["text"])
    elif kind == "swipe":
        allowed |= {"direction", "from", "to", "seconds"}
        if "direction" in step:
            if step["direction"] not in DIRECTIONS:
                raise SimapError("swipe 방향은 up, down, left, right 중 하나입니다")
            if "from" in step or "to" in step:
                raise SimapError("swipe에는 direction과 from·to 중 한쪽만 적습니다")
        else:
            if "from" not in step or "to" not in step:
                raise SimapError("swipe에는 direction이나 from·to가 필요합니다")
            step["from"] = _fraction_pair(step["from"], "from")
            step["to"] = _fraction_pair(step["to"], "to")
        step["seconds"] = _number(step.get("seconds", 0.4), "seconds", 0.05, 10)
    elif kind == "sleep":
        allowed |= {"seconds"}
        step["seconds"] = _number(step.get("seconds"), "sleep 시간", 0, 3600)
    elif kind == "press":
        allowed |= {"button"}
        from .backend import ALL_BUTTONS as BUTTONS

        if step.get("button") not in BUTTONS:
            raise SimapError(f"press에 쓸 수 있는 버튼: {', '.join(BUTTONS)}")
    elif kind == "screenshot":
        allowed |= {"name"}
        if "name" in step:
            step["name"] = check_name(str(step["name"]), "스크린샷 이름")
    unknown = [k for k in step if k not in allowed]
    if unknown:
        raise SimapError(f"{kind}에 쓸 수 없는 항목: {', '.join(unknown)}")
    return step


def dump_step(step: dict):
    """안쪽 형태를 YAML에 적을 짧은 형태로 되돌린다."""
    kind = step["do"]
    rest = {k: v for k, v in step.items() if k != "do"}
    if kind in ("launch", "terminate"):
        return {kind: rest["app"]} if rest.get("app") else kind
    if kind in TARGET_KINDS:
        target = rest.pop("target")
        if kind == "long_press" and rest.get("seconds") == 1.0:
            rest.pop("seconds")
        if kind == "scroll_to" and rest.get("max") == SCROLL_MAX:
            rest.pop("max")
        if not rest and list(target) == ["label"]:
            return {kind: target["label"]}
        return {kind: {**target, **rest}}
    if kind == "type":
        return {kind: rest["text"]}
    if kind == "swipe":
        if rest.get("seconds") == 0.4:
            rest.pop("seconds")
        if list(rest) == ["direction"]:
            return {kind: rest["direction"]}
        return {kind: rest}
    if kind == "sleep":
        return {kind: rest["seconds"]}
    if kind == "press":
        return {kind: rest["button"]}
    if kind == "screenshot":
        return {kind: rest["name"]} if rest.get("name") else kind
    raise SimapError(f"알 수 없는 동작 '{kind}'")


def _target_text(step: dict) -> str:
    """대상 요소의 문구. id만으로는 무엇인지 알기 어려우니 note가 있으면 앞에 붙인다."""
    text = describe(step["target"])
    return f"‘{step['note']}’ {text}" if step.get("note") else text


def outcome_text(step: dict) -> str:
    parts = []
    if step.get("optional"):
        parts.append("안 되면 건너뜀")
    if step.get("on_success"):
        parts.append("성공하면 루프 완료" if step["on_success"] == "done" else "성공하면 루프 중단")
    return f" ({', '.join(parts)})" if parts else ""


def has_goal(flow) -> bool:
    """성공하면 루프를 완료로 끝내는 스텝이 있는 플로우인지."""
    return any(s.get("on_success") == "done" for s in flow.steps)


def label(step: dict) -> str:
    return _label(step) + outcome_text(step)


def _label(step: dict) -> str:
    """스텝을 사람이 읽는 한 줄로 바꾼다."""
    kind = step["do"]
    if kind == "launch":
        return f"앱 실행 {step.get('app', '')}".strip()
    if kind == "terminate":
        return f"앱 종료 {step.get('app', '')}".strip()
    if kind == "tap":
        return f"누르기 {_target_text(step)}"
    if kind == "long_press":
        return f"{step['seconds']:g}초 길게 누르기 {_target_text(step)}"
    if kind == "type":
        return "입력 “{}”".format(step["text"].replace("\n", "⏎"))
    if kind == "swipe":
        if "direction" in step:
            return f"{DIRECTION_KO[step['direction']]} 스와이프"
        f, t = step["from"], step["to"]
        return f"스와이프 ({f[0]:.2f}, {f[1]:.2f}) → ({t[0]:.2f}, {t[1]:.2f})"
    if kind == "scroll_to":
        return f"보일 때까지 아래로 스크롤 {_target_text(step)}"
    if kind == "wait_visible":
        return f"나타날 때까지 대기 {_target_text(step)}"
    if kind == "wait_gone":
        return f"사라질 때까지 대기 {_target_text(step)}"
    if kind == "expect_text":
        if "equals" in step:
            return f"글자 확인 {describe(step['target'])} = “{step['equals']}”"
        return f"글자 확인 {describe(step['target'])}에 “{step['contains']}” 포함"
    if kind == "sleep":
        return f"{step['seconds']:g}초 쉬기"
    if kind == "press":
        names = {"home": "홈 버튼", "lock": "잠금 버튼", "side-button": "측면 버튼", "siri": "Siri 버튼",
                 "enter": "엔터 키", "escape": "Esc 키", "backspace": "지우기 키", "tab": "탭 키",
                 "back": "뒤로 버튼", "recent": "최근 앱 버튼", "reload": "새로 고침"}
        return f"{names.get(step['button'], step['button'])} 누르기"
    if kind == "screenshot":
        return f"스크린샷 {step.get('name', '')}".strip()
    return kind


def parse_condition(raw) -> dict:
    """루프의 종료 조건. `{visible: 셀렉터}`, `{gone: 셀렉터}`, `{text: 셀렉터, equals|contains: 글자}`."""
    if not isinstance(raw, dict):
        raise SimapError("조건은 visible, gone, text 중 하나로 적습니다")
    if "do" in raw:
        step = _validate(dict(raw))
        if step["do"] not in ("wait_visible", "wait_gone", "expect_text"):
            raise SimapError("조건으로 쓸 수 없는 동작입니다")
        step.pop("timeout", None)
        return step
    keys = [k for k in ("visible", "gone", "text") if k in raw]
    if len(keys) != 1:
        raise SimapError("조건은 visible, gone, text 중 하나만 적습니다")
    key = keys[0]
    if key == "text":
        step = {"do": "expect_text", "target": raw["text"]}
        for k in ("equals", "contains"):
            if k in raw:
                step[k] = raw[k]
        extra = set(raw) - {"text", "equals", "contains"}
    else:
        step = {"do": "wait_visible" if key == "visible" else "wait_gone", "target": raw[key]}
        extra = set(raw) - {key}
    if extra:
        raise SimapError(f"조건에 쓸 수 없는 항목: {', '.join(sorted(extra))}")
    return _validate(step)


def dump_condition(step: dict) -> dict:
    target = step["target"]
    target = target["label"] if list(target) == ["label"] else target
    if step["do"] == "wait_visible":
        return {"visible": target}
    if step["do"] == "wait_gone":
        return {"gone": target}
    key = "equals" if "equals" in step else "contains"
    return {"text": target, key: step[key]}


def condition_label(step: dict) -> str:
    if step["do"] == "wait_visible":
        return f"{describe(step['target'])} 보일 때까지"
    if step["do"] == "wait_gone":
        return f"{describe(step['target'])} 사라질 때까지"
    if "equals" in step:
        return f"{describe(step['target'])} 글자가 “{step['equals']}”일 때까지"
    return f"{describe(step['target'])} 글자에 “{step['contains']}” 포함될 때까지"


@dataclass
class Flow:
    name: str
    steps: list[dict] = field(default_factory=list)
    app: str | None = None
    timeout: float = 10.0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "app": self.app,
            "timeout": self.timeout,
            "steps": self.steps,
            "labels": [label(s) for s in self.steps],
        }

    def to_yaml(self) -> str:
        doc: dict = {}
        if self.app:
            doc["app"] = self.app
        if self.timeout != 10.0:
            doc["timeout"] = self.timeout
        doc["steps"] = [dump_step(s) for s in self.steps]
        return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, default_flow_style=None)


def flow_from_dict(name: str, doc) -> Flow:
    if not isinstance(doc, dict):
        raise SimapError("플로우 파일의 최상위는 app, timeout, steps 항목이어야 합니다")
    unknown = set(doc) - {"name", "app", "timeout", "steps", "labels"}
    if unknown:
        raise SimapError(f"플로우에 쓸 수 없는 항목: {', '.join(sorted(unknown))}")
    raw_steps = doc.get("steps") or []
    if not isinstance(raw_steps, list):
        raise SimapError("steps는 목록이어야 합니다")
    steps = []
    for i, raw in enumerate(raw_steps):
        try:
            steps.append(parse_step(raw))
        except SimapError as e:
            raise SimapError(f"{i + 1}번 스텝: {e}") from e
    app = doc.get("app")
    if app is not None and not isinstance(app, str):
        raise SimapError("app은 번들 ID 문자열이어야 합니다")
    timeout = _number(doc.get("timeout", 10.0), "timeout", 0, 600)
    flow = Flow(name=name, steps=steps, app=app or None, timeout=timeout)
    for i, step in enumerate(steps):
        if step["do"] in ("launch", "terminate") and not step.get("app") and not flow.app:
            raise SimapError(
                f"{i + 1}번 스텝: 어떤 앱인지 알 수 없습니다. 파일 맨 위에 `app: 번들ID`를 적으세요"
            )
    return flow


def load_flow(path: Path) -> Flow:
    path = Path(path)
    if not path.is_file():
        raise SimapError(f"플로우 파일이 없습니다: {path}")
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SimapError(f"{path.name}을 YAML로 읽을 수 없습니다: {e}") from e
    try:
        return flow_from_dict(path.stem, doc)
    except SimapError as e:
        raise SimapError(f"{path.name}: {e}") from e


__all__ = [
    "Flow", "SELECTOR_KEYS", "check_name", "condition_label", "dump_condition", "dump_step",
    "flow_from_dict", "label", "load_flow", "parse_condition", "parse_step",
]
