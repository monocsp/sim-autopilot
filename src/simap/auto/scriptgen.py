"""7단계. 한 번 돌려 본 순서(trace)와 되풀이 조건을 파이썬 스크립트로 적는다.

입력은 문서 하나다.

    {"app": "...", "name": "...", "size": [w, h],
     "steps": [{"do": "tap", "target": {...}, "point": [x, y], "label": "..."}, ...],
     "loop": {"times": 50, "minutes": 10, "pause": 1, "keep_going": false,
              "until": {"do": "wait_visible", "target": {...}}}}

steps는 플로우의 스텝에, 실제로 누른 좌표(point)와 민 자리(swipe)를 더한 것이다.
"""

from __future__ import annotations

SEL_KEYS = ("id", "label", "label_contains", "type", "value", "nth")


class ScriptError(Exception):
    pass


def _num(v: float) -> str:
    return f"{v:g}"


def _sel(target: dict | None) -> str:
    target = target or {}
    return ", ".join(f"{k}={target[k]!r}" for k in SEL_KEYS if k in target)


def _join(*parts: str) -> str:
    return ", ".join(p for p in parts if p)


def _line(text) -> str:
    """주석과 설명에 넣을 글자. 줄바꿈이 코드 밖으로 새지 않게 한 줄로 만든다."""
    return " ".join(str(text).split())


def _kw(target: dict | None) -> list[str]:
    target = target or {}
    return [f"{k}={target[k]!r}" for k in SEL_KEYS if k in target]


def _call(step: dict, app: str | None, size, *, short: bool = False) -> str:
    """스텝 하나를 호출 한 줄로. short이면 기다리는 시간이 없는 스텝에 timeout=2를 준다(없으면 건너뛸 스텝)."""
    kind = step["do"]
    target = step.get("target") or {}
    timeout = [f"timeout={_num(step['timeout'])}"] if "timeout" in step else (["timeout=2"] if short else [])

    def call(name: str, *groups) -> str:
        return f"{name}({', '.join(a for g in groups for a in g)})"

    if kind == "launch":
        return call("launch", [repr(step["app"])] if step.get("app") and step["app"] != app else [])
    if kind == "terminate":
        return call("terminate", [repr(step["app"])] if step.get("app") else [])
    if kind in ("tap", "long_press"):
        hold = [f"seconds={_num(step['seconds'])}"] if kind == "long_press" else []
        if "point" in step:
            x, y = step["point"]
        elif "point" in target and size:
            x, y = target["point"][0] * size[0], target["point"][1] * size[1]
        elif step.get("optional") and kind == "tap" and _kw(target):
            return call("tap_on", timeout, _kw(target))  # 한 번 돌릴 때 없어서 좌표를 못 쟀다
        else:
            raise ScriptError(f"‘{_line(step.get('label') or kind)}’ 스텝의 좌표를 재지 못했습니다")
        return call(kind, [_num(x), _num(y)], hold, timeout if _kw(target) else [], _kw(target))
    if kind == "type":
        return call("type_text", [repr(step["text"])])
    if kind == "swipe":
        if "swipe" not in step:
            raise ScriptError("스와이프 스텝의 자리를 재지 못했습니다")
        return call("swipe", [_num(v) for v in step["swipe"]], [_num(step.get("seconds", 0.3))])
    if kind == "scroll_to":
        return call("scroll_to", [f"max={step['max']}"] if step.get("max") else [], _kw(target))
    if kind in ("wait_visible", "wait_gone"):
        return call(kind, timeout, _kw(target))
    if kind == "expect_text":
        want = f"equals={step['equals']!r}" if "equals" in step else f"contains={step['contains']!r}"
        return call("expect_text", [want], timeout, _kw(target))
    if kind == "sleep":
        return call("sleep", [_num(step["seconds"])])
    if kind == "press":
        return call("press_key", [repr(step["button"])])
    if kind == "screenshot":
        return call("shot", [repr(step.get("name") or "shot")])
    raise ScriptError(f"스크립트로 옮길 수 없는 동작: {kind}")


def _condition(cond: dict) -> str:
    sel = _sel(cond.get("target"))
    if not sel:
        raise ScriptError("끝나는 조건의 요소는 id나 label로 가리켜야 합니다")
    if cond["do"] == "wait_visible":
        return f"visible({sel})"
    if cond["do"] == "wait_gone":
        return f"not visible({sel})"
    if cond["do"] == "expect_text":
        want = f"equals={cond['equals']!r}" if "equals" in cond else f"contains={cond['contains']!r}"
        return f"text_is({want}, {sel})"  # expect_text처럼 label과 value를 다 본다
    raise ScriptError("끝나는 조건으로 쓸 수 없는 동작입니다")


def script_py(doc: dict) -> str:
    if doc.get("version") not in (1,):
        raise ScriptError(f"trace 문서의 버전({doc.get('version')})을 읽을 수 없습니다. 좌표를 다시 재세요")
    app, size, loop = doc.get("app"), doc.get("size"), doc.get("loop") or {}
    platform = f", platform={doc['platform']!r}" if doc.get("platform") in ("android", "web") else ""
    until = loop.get("until")
    if not until and loop.get("times") is None and loop.get("minutes") is None:
        raise ScriptError("끝나는 조건이 없습니다. 횟수(--times), 시간(--max-minutes), 화면 조건(--until-visible 등) 가운데 하나는 주세요")
    body = []
    for step in doc["steps"]:
        call = _call(step, app, size, short=bool(step.get("optional")))
        note = _line(step.get("label") or "")
        bare = step["do"] in ("tap", "long_press", "swipe") and not _sel(step.get("target"))
        comment = f"  # {note}" if note and bare else ""
        if step.get("optional"):
            body += ["    try:", f"        {call}{comment}"]
            if step.get("on_success"):
                body.append(f"        raise Finished({note!r}, done={step['on_success'] == 'done'})")
            body += ["    except NotThere:", "        pass  # 없으면 건너뛴다"]
            continue
        body.append(f"    {call}{comment}")
        if step.get("on_success"):
            body.append(f"    raise Finished({note!r}, done={step['on_success'] == 'done'})")
    if not body:
        raise ScriptError("옮길 스텝이 없습니다")

    def default(key, fallback="None"):
        return fallback if loop.get(key) is None else repr(loop[key])

    out = [
        "#!/usr/bin/env python3",
        f'"""{_line(doc.get("name") or "자동화")}: simap이 한 번 돌려 본 순서를 좌표로 옮긴 스크립트 (simap auto script).',
        "",
        f"앱 {app} · 화면 크기 {_num(size[0])} × {_num(size[1])} pt" if size else f"앱 {app}",
        "돌리기: python3 이 파일.py            (옵션은 --help)",
        "좌표 옆의 id=, label=은 그 자리에 있어야 할 요소다. 화면이 다르면 누르지 않고 실패한다.",
        '"""',
        "",
        "import argparse",
        "import sys",
        "",
        "from simrun import *  # noqa: F401,F403",
        "from simrun import Finished, NotThere, SimError, loop, use  # noqa: F401",
        "",
        f"APP = {app!r}",
        f"SIZE = {tuple(size)!r}" if size else "SIZE = None",
        "",
        "",
        "def once():",
        '    """한 회차."""',
        *body,
        "",
        "",
    ]
    if until:
        out += ["def done():", f'    """끝나는 조건. 회차가 끝날 때마다 본다."""', f"    return {_condition(until)}", "", ""]
    timeout = f", timeout={_num(doc['timeout'])}" if doc.get("timeout") else ""
    goal = ", goal=True" if any(s.get("on_success") for s in doc["steps"]) else ""
    out += [
        "def main():",
        "    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])",
        f"    p.add_argument('--times', type=int, default={default('times')}, help='횟수 한도 (기본 %(default)s)')",
        f"    p.add_argument('--minutes', type=float, default={default('minutes')}, help='시간 한도(분) (기본 %(default)s)')",
        f"    p.add_argument('--pause', type=float, default={default('pause', '0.0')}, help='회차 사이에 쉬는 시간(초)')",
        f"    p.add_argument('--keep-going', action='store_true', default={bool(loop.get('keep_going'))}, help='실패해도 다음 회차로')",
        "    p.add_argument('--udid', help='시뮬레이터 UDID (켜진 기기가 하나면 생략)')",
        "    p.add_argument('--strict', action='store_true', help='요소의 자리가 좌표와 다르면 따라가지 않고 실패')",
        "    a = p.parse_args()",
        "    if a.times is not None and a.times < 1:",
        "        p.error('--times는 1 이상이어야 합니다')",
        "    if a.minutes is not None and a.minutes <= 0:",
        "        p.error('--minutes는 0보다 커야 합니다')",
        f"    use(app=APP, size=SIZE, udid=a.udid, follow=not a.strict{timeout}{platform})",
        f"    return loop(once, until={'done' if until else 'None'}, times=a.times, minutes=a.minutes, pause=a.pause,",
        f"                keep_going=a.keep_going{goal})",
        "",
        "",
        'if __name__ == "__main__":',
        "    sys.exit(main())",
        "",
    ]
    return "\n".join(out)
