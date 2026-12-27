"""simap 명령줄."""

from __future__ import annotations

import argparse
import json
import re
import signal
import sys
import time
from dataclasses import replace

from . import __version__, flow as flowmod, loops as loopmod, schedule, selectors as sel
from .backend import AXE_VERSION, AxeBackend, MultiBackend, find_axe, install_axe
from .errors import SimapError
from .loops import ACTIVE, Loop, Workspace


# --json일 때 명령이 채우는 결과. 사람이 읽는 글은 stderr로 가고 stdout에는 이 한 줄만 나간다
_RESULT: dict = {}
_JSON = {"on": False}


def _progress_out():
    """진행 상황을 찍을 곳. --json일 때는 stdout을 비워 두어야 하므로 stderr로 보낸다."""
    return sys.stderr if _JSON["on"] else sys.stdout


def _result(**data) -> None:
    _RESULT.update(data)


def _run_summary(ws, state: dict) -> dict:
    keys = ("run_id", "loop", "flow", "status", "status_text", "message", "iteration", "times", "ok", "failed",
            "step_index", "step_total", "step_label", "started", "ended", "failures")
    out = {k: state.get(k) for k in keys if k in state}
    run_dir = ws.run_dir(state["run_id"])
    out["run_dir"] = str(run_dir)
    out["screenshots"] = sorted(str(p) for p in run_dir.glob("shot-*.png"))
    # 마지막 회차의 스텝별 기록
    steps: list[dict] = []
    for e in ws.events(state["run_id"]):
        if e["kind"] == "iter_start":
            steps = []
        elif e["kind"] in ("step_ok", "step_fail", "step_skip"):
            steps.append({"step": e["index"] + 1, "label": e["label"], "result": e["kind"][5:]}
                         | {k: e[k] for k in ("seconds", "read", "error", "reason") if k in e})
    out["last_steps"] = steps
    out["failures"] = [f | {k + "_path": str(run_dir / f[k]) for k in ("screenshot", "elements") if f.get(k)}
                       for f in out.get("failures") or []]
    return out


def _loop_doc(loop: Loop) -> dict:
    return {"name": loop.name, "rule": loop.rule_text()} | loop.to_doc()


def _flow_notes(f) -> list[str]:
    """문법은 맞지만 잘못 돌기 쉬운 곳. 저장을 막지는 않는다."""
    notes = []
    kinds = [step["do"] for step in f.steps]
    if kinds[0] != "launch":
        notes.append("1번 스텝이 앱 실행(launch)이 아닙니다. 실행할 때의 화면에서 시작합니다")
    checks = ("expect_text", "wait_visible", "wait_gone")
    acts = [i for i, k in enumerate(kinds) if k in ("tap", "long_press", "type", "swipe", "press", "scroll_to")]
    if acts and not any(k in checks for k in kinds[acts[-1] + 1:]):
        notes.append(f"마지막 조작({acts[-1] + 1}번 스텝) 뒤에 확인이 없습니다. 조작은 보내기만 하므로 "
                     "expect_text나 wait_visible로 끝내야 실제로 됐는지 알 수 있습니다")
    for i, k in enumerate(kinds):
        if k == "screenshot" and i and kinds[i - 1] in ("tap", "long_press", "launch", "swipe", "press"):
            notes.append(f"{i + 1}번 스텝: 조작 바로 뒤의 스크린샷은 화면이 바뀌는 도중에 찍힐 수 있습니다. "
                         "앞에 wait_visible을 두세요")
    return notes


def _element_rows(screen) -> list[dict]:
    rows = []
    for i, el in enumerate(screen.elements, 1):
        cx, cy = el.center
        rows.append({"n": i, "type": el.type, "id": el.id, "label": el.label, "value": el.value,
                     "enabled": el.enabled, "frame": [round(v, 1) for v in (el.x, el.y, el.w, el.h)],
                     "on_screen": 0 <= cx <= screen.w and 0 <= cy <= screen.h,
                     "selector": sel.suggest(el, screen)})
    return rows


def _selector_arg(text: str) -> dict:
    """명령줄 셀렉터. `더하기`는 라벨, `id=add-button`이나 `label=확인,type=Button`은 조건 묶음."""
    if "=" not in text:
        return sel.normalize(text)
    out: dict = {}
    for part in text.split(","):
        key, _, value = part.partition("=")
        key = key.strip()
        out[key] = int(value) if key == "nth" and value.strip().isdigit() else value.strip()
    try:
        return sel.normalize(out)
    except SimapError as e:
        raise SimapError(f"{e}. 라벨 자체에 =가 들어 있다면 `label={text}`처럼 적으세요") from e


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}초"
    if seconds < 3600:
        return f"{seconds // 60}분 {seconds % 60}초"
    return f"{seconds // 3600}시간 {seconds % 3600 // 60}분"


def _width(text: str) -> int:
    return sum(2 if ord(ch) > 0x1100 else 1 for ch in text)


def _table(rows: list[list[str]], header: list[str]) -> None:
    widths = [max(_width(str(r[i])) for r in [header] + rows) for i in range(len(header))]
    for n, row in enumerate([header] + rows):
        line = "  ".join(str(c) + " " * (w - _width(str(c))) for c, w in zip(row, widths))
        print(line.rstrip())
        if n == 0:
            print("  ".join("-" * w for w in widths))


def _progress(state: dict) -> str:
    done = state["iteration"]
    total = f"/{state['times']}" if state.get("times") else ""
    text = f"{done}{total}회"
    if state["failed"]:
        text += f" (실패 {state['failed']})"
    return text


class Printer:
    """실행 중 일어나는 일을 한 줄씩 찍는다."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose

    def __call__(self, e: dict) -> None:
        kind = e["kind"]
        if kind == "run_start":
            print(f"▶ 시작: {e['flow']} · {e['rule']}")
        elif kind == "info":
            print(f"  {e['text']}")
        elif kind == "iter_start":
            total = f"/{e['times']}" if e.get("times") else ""
            print(f"  {e['iteration']}{total}회차", end="" if not self.verbose else "\n", flush=True)
        elif kind == "step_ok" and self.verbose:
            print(f"      ✓ {e['label']} ({e['seconds']}초)")
        elif kind == "step_fail" and self.verbose:
            print(f"      ✗ {e['label']}")
        elif kind == "step_skip" and self.verbose:
            print(f"      - {e['label']}: 건너뜀")
        elif kind == "iter_ok":
            print(f"  ✓ {e['seconds']}초" if not self.verbose else f"    ✓ 회차 완료 ({e['seconds']}초)")
        elif kind == "iter_fail":
            print(f"  ✗ {e['step']}번 스텝 '{e['label']}' 실패")
            print(f"      {e['error']}")
            if e.get("screenshot"):
                print(f"      스크린샷: {e['screenshot']}")
        elif kind == "run_end":
            mark = {"done": "■ 완료", "failed": "✗ 실패", "stopped": "■ 중단", "exhausted": "✗ 조건 미충족"}
            print(f"{mark.get(e['status'], e['status'])}: {e['message']}")
            print(f"  {e['iteration']}회 실행 · 성공 {e['ok']} · 실패 {e['failed']}")


def _run_foreground(ws: Workspace, backend, loop: Loop, flow=None, verbose=False) -> int:
    flow = flow or ws.load_flow(loop.flow)
    device = loopmod.resolve_device(backend, loop.device)
    holder = loopmod.DeviceLock(device["udid"], "").holder()
    if holder:
        raise SimapError(
            f"{device['name']}에는 이미 실행 중인 것이 있습니다: '{holder.get('owner', '다른 실행')}'. "
            f"끝나기를 기다리거나 `simap stop {holder.get('owner', '루프이름')}` 명령으로 먼저 멈추세요"
        )
    if not flow.steps:
        raise SimapError(f"'{flow.name}' 플로우에 스텝이 없습니다")
    run_id = loopmod.create_run(ws, loop, flow, device)
    stop_file = ws.run_dir(run_id) / "stop"
    presses = {"n": 0}

    def on_sigint(signum, frame):
        presses["n"] += 1
        if presses["n"] == 1 and signum == signal.SIGINT:
            stop_file.write_text("after", encoding="utf-8")
            print("\n  이번 회차가 끝나면 멈춥니다. 지금 바로 멈추려면 Ctrl-C를 한 번 더 누르세요.")
        else:
            stop_file.write_text("now", encoding="utf-8")
            print("\n  지금 멈추는 중…")

    old_int = signal.signal(signal.SIGINT, on_sigint)
    old_term = signal.signal(signal.SIGTERM, on_sigint)
    try:
        state = loopmod.execute_run(ws, run_id, backend, on_event=Printer(verbose))
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
    _result(run=_run_summary(ws, state))
    if state["failures"]:
        print(f"  기록: {ws.run_dir(run_id)}")
    if state["status"] == "done":
        return 1 if state["failed"] else 0  # 계속 돌았어도 실패한 회차가 있으면 종료 코드로 알린다
    return 130 if state["status"] == "stopped" else 1


def _loop_from_args(args, name: str, flow: str, base: Loop | None = None) -> Loop:
    doc = base.to_doc() if base else {}
    doc["flow"] = flow
    if getattr(args, "device", None):
        doc["device"] = args.device
    if getattr(args, "times", None) is not None:
        doc["times"] = args.times
    until = None
    if getattr(args, "until_visible", None) and getattr(args, "until_gone", None):
        raise SimapError("--until-visible과 --until-gone은 하나만 쓸 수 있습니다")
    if getattr(args, "until_visible", None):
        until = {"visible": _selector_arg(args.until_visible)}
    elif getattr(args, "until_gone", None):
        until = {"gone": _selector_arg(args.until_gone)}
    if until:
        doc["until"] = until
    if getattr(args, "no_until", False):
        doc.pop("until", None)
    if getattr(args, "max_minutes", None) is not None:
        doc["max_minutes"] = args.max_minutes
    if getattr(args, "pause", None) is not None:
        doc["pause"] = args.pause
    if getattr(args, "keep_going", False):
        doc["on_fail"] = "continue"
    if getattr(args, "stop_on_fail", False):
        doc["on_fail"] = "stop"
    given = [k for k in ("at", "daily", "every_minutes") if getattr(args, k, None) is not None]
    if len(given) > 1:
        raise SimapError("--at, --daily, --every-minutes는 하나만 쓸 수 있습니다")
    if given:
        value = getattr(args, given[0])
        doc["schedule"] = {given[0]: schedule.at_from_arg(value) if given[0] == "at" else value}
    if getattr(args, "no_schedule", False):
        doc.pop("schedule", None)
    return loopmod.loop_from_doc(name, doc)


def _ask(prompt: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{hint}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def _ask_number(prompt: str, default: str, *, whole: bool = False, low: float = 0) -> float | int:
    """숫자가 아니거나 범위를 벗어나면 그 질문만 다시 묻는다."""
    while True:
        answer = _ask(prompt, default)
        try:
            value = int(answer) if whole else float(answer)
        except ValueError:
            value = None
        if value is not None and value >= low:
            return value
        kind = "정수" if whole else "숫자"
        print(f"  {low:g} 이상의 {kind}를 입력하세요")


def _ask_choice(prompt: str, options: list[str], default: int = 1) -> int:
    for i, text in enumerate(options, 1):
        print(f"  {i}. {text}")
    while True:
        answer = _ask(prompt, str(default))
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer)
        print(f"  1에서 {len(options)} 사이의 번호를 입력하세요")


def _ask_loop(ws: Workspace, args) -> Loop:
    """빠진 항목만 물어서 루프를 만든다."""
    flows = ws.flow_names()
    if not flows:
        raise SimapError("플로우가 아직 없습니다. `simap ui`나 `simap record 이름`으로 먼저 만드세요")
    flow = args.flow
    if not flow:
        print("어떤 플로우를 반복할까요?")
        flow = flows[_ask_choice("번호", flows) - 1]
    ws.load_flow(flow)
    has_rule = args.times is not None or args.until_visible or args.until_gone or args.max_minutes is not None
    if not has_rule:
        print("어떻게 반복할까요?")
        mode = _ask_choice("번호", [
            "정한 횟수만큼",
            "화면에 어떤 요소가 보일 때까지",
            "화면에서 어떤 요소가 사라질 때까지",
            "정한 시간 동안 계속",
        ])
        if mode in (2, 3):
            what = "보이면" if mode == 2 else "사라지면"
            while True:
                element = _ask(f"{what} 멈출 요소 (라벨, 또는 id=값)")
                if element:
                    break
                print("  요소의 라벨이나 id=값을 입력하세요")
            setattr(args, "until_visible" if mode == 2 else "until_gone", element)
            args.times = _ask_number("최대 몇 번까지 시도할까요", "50", whole=True, low=1)
        elif mode == 4:
            args.max_minutes = _ask_number("몇 분 동안", "10", low=0.1)
        else:
            args.times = _ask_number("몇 번", "10", whole=True, low=1)
        if args.pause is None:
            args.pause = _ask_number("한 회차가 끝나면 몇 초 쉴까요", "0")
        if not args.keep_going:
            print("회차가 실패하면 어떻게 할까요?")
            args.keep_going = _ask_choice("번호", ["루프를 멈춤", "기록만 남기고 다음 회차로 넘어감"]) == 2
    while True:
        name = args.name or _ask("루프 이름", f"{flow}-반복")
        try:
            loop = _loop_from_args(args, name, flow)
        except SimapError as e:
            if args.name:
                raise
            print(f"  {e}")
            continue
        if name in ws.loops() and not args.name:
            print(f"  '{name}' 루프가 이미 있습니다. 다른 이름을 입력하세요")
            continue
        return loop


# 명령

def cmd_setup(args, ws, backend):
    path = find_axe() or install_axe()
    print(f"AXe 준비됨: {path}")
    return cmd_doctor(args, ws, AxeBackend(path))


def cmd_doctor(args, ws, backend):
    ok = True
    axe = find_axe()
    booted, locked = [], []
    print(f"{'✓' if axe else '✗'} AXe {AXE_VERSION if axe else '없음. `simap setup`으로 설치하세요'}")
    ok &= bool(axe)
    try:
        devices = backend.devices()
        booted = [d for d in devices if d["booted"]]
        sims = [d for d in devices if d.get("platform", "ios") == "ios"]
        print(f"✓ 시뮬레이터 {len(sims)}대 (켜진 기기 {sum(d['booted'] for d in sims)}대)")
        others = [d for d in devices if d.get("platform", "ios") != "ios"]
        if others:
            print(f"✓ 안드로이드·웹 기기 {len(others)}대 (켜진 기기 {sum(d['booted'] for d in others)}대)")
        for d in booted:
            print(f"    {d['name']} · {d['os']} · {d['udid']}")
        if not booted:
            print("    켜진 기기가 없습니다. `simap boot \"기기 이름\"`으로 켜세요")
        for d in booted:
            locks = getattr(backend, "input_locks", lambda udid: [])(d["udid"])
            if locks and getattr(args, "unlock_input", False):
                backend.clear_input_locks(d["udid"])
                print(f"✓ {d['name']}의 입력 잠금을 풀었습니다")
            elif locks:
                ok = False
                locked.append(d["udid"])
                print(f"✗ {d['name']}의 입력이 잠겨 있습니다. 앞선 조작이 도중에 끊겨 안전하게 멈춘 상태입니다.")
                print("    시뮬레이터 화면이 멀쩡한지 본 뒤 `simap doctor --unlock-input`으로 푸세요. 되풀이되면 시뮬레이터를 껐다 켜세요")
    except SimapError as e:
        print(f"✗ simctl을 쓸 수 없습니다: {e}")
        ok = False
    if axe and ok and booted:
        try:
            screen = backend.screen(booted[0]["udid"])
            print(f"✓ 화면 읽기 ({booted[0]['name']}에서 요소 {len(screen.elements)}개)")
        except SimapError as e:
            print(f"✗ 화면을 읽지 못했습니다: {e}")
            ok = False
    print(f"작업 폴더: {ws.root}")
    _result(axe=bool(axe), booted=booted, input_locked=locked, workspace=str(ws.root))
    return 0 if ok else 1


def cmd_devices(args, ws, backend):
    devices = [d for d in backend.devices() if d["booted"] or not getattr(args, "booted", False)]
    _result(devices=devices)
    rows = [["●" if d["booted"] else "", d["name"], d["os"], d["udid"]] for d in devices]
    if any(d.get("platform", "ios") != "ios" for d in devices):  # 시뮬레이터만 있으면 전과 같게 보인다
        rows = [[*r[:3], d.get("platform", "ios"), r[3]] for r, d in zip(rows, devices)]
        rows.sort(key=lambda r: (r[0] == "", r[3], r[2], r[1]))
        _table(rows, ["켜짐", "이름", "OS", "종류", "ID"])
        return 0
    rows.sort(key=lambda r: (r[0] == "", r[2], r[1]))
    _table(rows, ["켜짐", "이름", "OS", "UDID"])
    return 0


def cmd_boot(args, ws, backend):
    device = loopmod.resolve_device(backend, args.device)
    backend.boot(device["udid"])
    print(f"{device['name']} ({device['os']}) 켜짐")
    _result(device=device)
    return 0


def cmd_shutdown(args, ws, backend):
    device = loopmod.resolve_device(backend, args.device)
    if not device["booted"]:
        print(f"{device['name']} ({device['os']}) 이미 꺼져 있음")
    else:
        holder = loopmod.DeviceLock(device["udid"], "").holder()
        if holder:
            raise SimapError(f"이 기기에서 '{holder.get('owner')}'이(가) 실행 중입니다. 먼저 멈추세요")
        backend.shutdown(device["udid"])
        print(f"{device['name']} ({device['os']}) 꺼짐")
    _result(device={**device, "booted": False})
    return 0


def cmd_install(args, ws, backend):
    device = loopmod.resolve_device(backend, args.device)
    bundle = backend.install(device["udid"], args.app)
    print(f"{device['name']}에 설치했습니다" + (f": {bundle}" if bundle else ""))
    _result(device=device, bundle=bundle or None)
    if args.launch and bundle:
        backend.launch(device["udid"], bundle)
        print("앱을 실행했습니다")
    return 0


def cmd_apps(args, ws, backend):
    device = loopmod.resolve_device(backend, args.device)
    apps = [a for a in backend.apps(device["udid"]) if a["user"] or args.all]
    _result(device=device, apps=apps)
    _table([[a["name"], a["bundle"]] for a in apps], ["앱", "번들 ID"])
    return 0


def cmd_tree(args, ws, backend):
    device = loopmod.resolve_device(backend, args.device)
    screen = backend.screen(device["udid"])
    elements = _element_rows(screen)
    _result(device=device, screen={"w": screen.w, "h": screen.h, "app": screen.app}, elements=elements)
    if getattr(args, "shot", None):
        from pathlib import Path

        shot = Path(args.shot).expanduser().resolve()
        shot.parent.mkdir(parents=True, exist_ok=True)
        backend.screenshot(device["udid"], str(shot))
        _result(screenshot=str(shot))
    _table([[str(e["n"]), e["type"], e["label"] or e["value"] or "", sel.describe(e["selector"])] for e in elements],
           ["번호", "종류", "글자", "셀렉터"])
    if getattr(args, "shot", None):
        print(f"스크린샷: {shot}")
    return 0


def cmd_do(args, ws, backend):
    """스텝 하나를 지금 화면에서 바로 실행한다. 플로우 파일에 적는 것과 같은 문법이다."""
    import yaml

    from .runner import Runner

    try:
        raw = yaml.safe_load(args.step)
    except yaml.YAMLError as e:
        raise SimapError(f"스텝을 읽을 수 없습니다: {e}. 예: simap do 'tap: {{label: 더하기}}'") from e
    step = flowmod.parse_step(raw)
    if step["do"] == "screenshot":
        raise SimapError("스크린샷은 `simap tree --shot 파일.png`로 찍으세요")
    if step["do"] in ("launch", "terminate") and not step.get("app") and not args.app:
        raise SimapError("어떤 앱인지 알 수 없습니다. `launch: 번들ID`로 적거나 --app을 붙이세요")
    device = loopmod.resolve_device(backend, args.device)
    lock = loopmod.DeviceLock(device["udid"], "simap do")
    lock.acquire()
    try:
        fresh = step["do"] == "launch" and args.tree
        before = backend.screen(device["udid"]) if fresh else None
        Runner(backend, device["udid"]).run_step(step, app=args.app, timeout=args.timeout)
        if args.tree:
            screen = backend.screen(device["udid"])
            if fresh:
                # 앱이 뜨는 데 시간이 걸린다. 앞에 있던 화면을 새 앱의 화면인 것처럼 돌려주지 않게 바뀔 때까지 기다린다
                # 바뀌는 도중의 화면도 걸러야 하므로, 처음과 다르면서 두 번 연달아 같게 읽힐 때까지 본다
                key = lambda sc: (sc.app, sc.elements)
                end = time.monotonic() + 6
                while time.monotonic() < end:
                    time.sleep(0.5)
                    again = backend.screen(device["udid"])
                    settled = key(again) == key(screen) and key(again) != key(before)
                    screen = again
                    if settled:
                        break
                if key(screen) == key(before):
                    _result(stale=True)
            _result(screen={"w": screen.w, "h": screen.h, "app": screen.app}, elements=_element_rows(screen))
    finally:
        lock.release()
    print(f"✓ {flowmod.label(step)}")
    _result(device=device, step=flowmod.dump_step(step), label=flowmod.label(step))
    return 0


def cmd_guide(args, ws, backend):
    from pathlib import Path

    text = (Path(__file__).parent / "agent_guide.md").read_text(encoding="utf-8")
    if args.topic == "flow":
        # 플로우를 쓰는 데 필요한 절만. 맡은 일 하나만 아는 에이전트에게 다른 기능을 보여 주지 않는다
        head, *parts = re.split(r"(?m)^(?=## )", text)
        keep = ("## 규칙", "## 2.", "## 3.", "## 4.", "## 막혔을 때")
        text = head + "".join(p for p in parts if p.startswith(keep))
        text = text.replace(" `auto run`은 한도까지 돌고도 조건을 못 채우면 3.", "")
        text = "".join(line for line in text.splitlines(keepends=True) if "simap loop add" not in line)
    print(text, end="")
    return 0


def cmd_record(args, ws, backend):
    """터미널에서 요소를 번호로 골라 플로우를 만든다. 고른 동작은 바로 실행된다."""
    from .runner import Runner

    name = flowmod.check_name(args.name, "플로우 이름")
    if name in ws.flow_names() and not args.force:
        raise SimapError(f"'{name}' 플로우가 이미 있습니다. 덮어쓰려면 --force를 붙이세요")
    device = loopmod.resolve_device(backend, args.device)
    runner = Runner(backend, device["udid"])
    flow = flowmod.Flow(name=name, app=args.app)
    if args.app:
        step = flowmod.parse_step("launch")
        runner.run_step(step, app=args.app)
        flow.steps.append(step)
    print("번호=탭 · l 번호=길게 누르기 · w 번호=나타날 때까지 대기 · t 글자=입력")
    print("u/d/←/→ 또는 up/down/left/right=스와이프 · z=마지막 스텝 지우기 · s=저장하고 끝 · q=버리고 끝")
    while True:
        screen = backend.screen(device["udid"])
        shown = [el for el in screen.elements if 0 <= el.center[1] <= screen.h]
        print()
        for i, el in enumerate(shown, 1):
            print(f"  {i:>3}. [{el.type}] {el.label or el.value or ''}  {sel.describe(sel.suggest(el, screen))}")
        cmd = _ask(f"스텝 {len(flow.steps) + 1}")
        if not cmd:
            continue
        head, _, rest = cmd.partition(" ")
        try:
            if head == "s":
                break
            if head == "q":
                print("저장하지 않고 끝냈습니다")
                return 0
            if head == "z":
                if flow.steps:
                    print(f"지움: {flowmod.label(flow.steps.pop())}")
                continue
            swipes = {"u": "up", "d": "down", "←": "left", "→": "right",
                      "up": "up", "down": "down", "left": "left", "right": "right"}
            if head in swipes:
                step = flowmod.parse_step({"swipe": swipes[head]})
            elif head == "t":
                step = flowmod.parse_step({"type": rest})
            else:
                number = rest if head in ("l", "w") else head
                if not number.isdigit() or not 1 <= int(number) <= len(shown):
                    print("목록에 있는 번호를 입력하세요")
                    continue
                target = sel.suggest(shown[int(number) - 1], screen)
                kind = {"l": "long_press", "w": "wait_visible"}.get(head, "tap")
                step = flowmod.parse_step({"do": kind, "target": target})
            runner.run_step(step, app=flow.app)
            flow.steps.append(step)
            print(f"추가: {flowmod.label(step)}")
        except SimapError as e:
            print(f"안 됐습니다: {e}")
    if not flow.steps:
        print("스텝이 없어 저장하지 않았습니다")
        return 0
    path = ws.save_flow(flow)
    print(f"저장했습니다: {path} (스텝 {len(flow.steps)}개)")
    print(f"반복하려면: simap loop add --flow {name}")
    return 0


def cmd_flow(args, ws, backend):
    if args.action in ("add", "check"):
        import yaml
        from pathlib import Path

        if args.file == "-":
            try:
                doc = yaml.safe_load(sys.stdin.read()) or {}
            except yaml.YAMLError as e:
                raise SimapError(f"입력을 YAML로 읽을 수 없습니다: {e}") from e
            if not args.name:
                raise SimapError("표준 입력으로 줄 때는 --name으로 플로우 이름을 정하세요")
            f = flowmod.flow_from_dict(flowmod.check_name(args.name, "플로우 이름"), doc)
        else:
            f = flowmod.load_flow(Path(args.file).expanduser())
            if args.name:
                f = replace(f, name=flowmod.check_name(args.name, "플로우 이름"))
        if not f.steps:
            raise SimapError("스텝이 하나도 없습니다")
        labels = [flowmod.label(step) for step in f.steps]
        notes = _flow_notes(f)
        if args.action == "check":
            print(f"문법이 맞습니다: {f.name} (스텝 {len(f.steps)}개). 아직 돌려 보지는 않았습니다")
        else:
            if f.name in ws.flow_names() and not args.force:
                raise SimapError(f"'{f.name}' 플로우가 이미 있습니다. 덮어쓰려면 --force를 붙이세요")
            path = ws.save_flow(f)
            print(f"저장했습니다: {path} (스텝 {len(f.steps)}개). 돌려 보려면: simap run {f.name}")
            _result(path=str(path))
        for i, text in enumerate(labels, 1):
            print(f"  {i:>2}. {text}")
        for note in notes:
            print(f"참고: {note}")
        _result(flow=f.to_dict() | {"name": f.name}, labels=labels, notes=notes)
        return 0
    if args.action == "list":
        rows, found = [], []
        for name in ws.flow_names():
            try:
                f = ws.load_flow(name)
                rows.append([name, str(len(f.steps)), f.app or ""])
                found.append({"name": name, "steps": len(f.steps), "app": f.app})
            except SimapError as e:
                rows.append([name, "오류", str(e)])
                found.append({"name": name, "error": str(e)})
        _result(flows=found)
        if not rows:
            print("플로우가 없습니다. `simap ui`나 `simap record 이름`으로 만드세요")
            return 0
        _table(rows, ["플로우", "스텝", "앱"])
    elif args.action == "show":
        f = ws.load_flow(args.name)
        _result(flow=f.to_dict() | {"name": f.name}, labels=[flowmod.label(step) for step in f.steps],
                path=str(ws.flow_path(f.name)), yaml=f.to_yaml())
        print(f"{f.name}" + (f" · {f.app}" if f.app else ""))
        for i, step in enumerate(f.steps, 1):
            print(f"  {i:>2}. {flowmod.label(step)}")
    elif args.action == "rm":
        ws.delete_flow(args.name)
        print(f"'{args.name}' 플로우를 지웠습니다")
    return 0


def cmd_run(args, ws, backend):
    from pathlib import Path

    external = args.flow.endswith((".yaml", ".yml")) and Path(args.flow).expanduser().is_file()
    flow = flowmod.load_flow(Path(args.flow).expanduser()) if external else ws.load_flow(args.flow)
    if args.times is None and not args.until_visible and not args.until_gone and args.max_minutes is None:
        args.times = 1
    if external and args.save_as:
        raise SimapError(
            f"루프는 작업 폴더의 flows 폴더에 있는 플로우만 가리킬 수 있습니다. "
            f"먼저 {args.flow} 파일을 {ws.flows_dir}에 넣으세요"
        )
    loop = _loop_from_args(args, args.save_as or "바로 실행", flow.name)
    if args.save_as:
        ws.save_loop(loop, replace=False)
        print(f"'{loop.name}' 루프로 저장했습니다. 다음부터는 `simap start {loop.name}`")
    else:
        loop = replace(loop, name="")
    return _run_foreground(ws, backend, loop, flow=flow, verbose=args.verbose)


def cmd_loop_add(args, ws, backend):
    if args.name and args.flow and (
        args.times is not None or args.until_visible or args.until_gone or args.max_minutes is not None
    ):
        loop = _loop_from_args(args, args.name, args.flow)
    elif sys.stdin.isatty():
        loop = _ask_loop(ws, args)
    else:
        raise SimapError(
            "이름, --flow, 반복 규칙이 필요합니다. 규칙은 --times나 --max-minutes 중 하나가 꼭 있어야 하고, "
            "--until-visible·--until-gone은 거기에 덧붙이는 종료 조건입니다.\n"
            "예: simap loop add 새로고침 --flow refresh --times 20 --pause 2\n"
            "예: simap loop add 완료까지 --flow refresh --until-visible 완료 --times 50"
        )
    ws.save_loop(loop, replace=False)
    _result(loop=_loop_doc(loop))
    print(f"'{loop.name}' 루프를 등록했습니다: {loop.flow} · {loop.rule_text()}")
    if loop.schedule:
        _print_schedule_hint(loop)
    else:
        print(f"시작: simap start {loop.name}")
    return 0


def _print_schedule_hint(loop: Loop) -> None:
    when = schedule.format_time(schedule.next_run(loop.schedule, None))
    print(f"예약: {schedule.text(loop.schedule)} (다음 실행 {when})")
    print("예약은 `simap ui`나 `simap scheduler`가 켜져 있는 동안에만 실행됩니다")


def cmd_loop_list(args, ws, backend):
    loops = ws.loops()
    _result(loops=[])
    if not loops:
        print("등록된 루프가 없습니다. `simap loop add`로 등록하세요")
        return 0
    rows = []
    states = schedule.load_state(ws)
    for loop in loops.values():
        run = ws.latest_run(loop.name)
        _RESULT["loops"].append({"name": loop.name, "flow": loop.flow, "rule": loop.rule_text(),
                                 "run": _run_summary(ws, run) if run else None})
        if not run:
            status = "실행한 적 없음"
        elif run["status"] in ACTIVE:
            status = f"{run['status_text']} {_progress(run)}"
        else:
            ago = _duration(time.time() - (run["ended"] or run["started"]))
            status = f"{run['status_text']} {_progress(run)} · {ago} 전"
        sched = schedule.info(ws, loop, states)
        booked = f"{sched['schedule_text']} (다음 {schedule.format_time(sched['next_run'])})" if loop.schedule else "-"
        rows.append([loop.name, loop.flow, loop.rule_text(), booked, status])
    if any(r[3] != "-" for r in rows):
        _table(rows, ["루프", "플로우", "규칙", "예약", "상태"])
    else:
        _table([r[:3] + r[4:] for r in rows], ["루프", "플로우", "규칙", "상태"])
    return 0


def cmd_loop_show(args, ws, backend):
    loop = ws.get_loop(args.name)
    _result(loop=_loop_doc(loop), runs=[_run_summary(ws, r) for r in ws.runs(loop.name, limit=5)])
    print(f"{loop.name}")
    print(f"  플로우: {loop.flow}")
    print(f"  기기: {loop.device or '켜져 있는 기기'}")
    print(f"  규칙: {loop.rule_text()}")
    print(f"  반복 횟수: {loop.times if loop.times is not None else '정하지 않음'}")
    print(f"  종료 조건: {flowmod.condition_label(loop.until) if loop.until else '없음'}")
    print(f"  최대 실행 시간: {f'{loop.max_minutes:g}분' if loop.max_minutes is not None else '정하지 않음'}")
    print(f"  회차 사이 쉬기: {loop.pause:g}초")
    print(f"  회차가 실패하면: {'다음 회차로 넘어감' if loop.on_fail == 'continue' else '멈춤'}")
    if loop.schedule:
        sched = schedule.info(ws, loop)
        print(f"  예약: {sched['schedule_text']} (다음 실행 {schedule.format_time(sched['next_run'])})")
        if sched["schedule_note"]:
            print(f"        {sched['schedule_note']}")
    else:
        print("  예약: 없음")
    runs = ws.runs(loop.name, limit=5)
    if runs:
        print("  최근 실행")
        for r in runs:
            when = time.strftime("%m-%d %H:%M", time.localtime(r["started"]))
            print(f"    {when}  {r['status_text']}  {_progress(r)}  {r.get('message') or ''}")
            for f in r["failures"][-3:]:
                print(f"        {f['iteration']}회차 {f['step']}번 스텝 '{f['label']}': {f['error']}")
    return 0


def cmd_loop_edit(args, ws, backend):
    old = ws.get_loop(args.name)
    loop = _loop_from_args(args, old.name, args.flow or old.flow, base=old)
    if loop == old:
        changed = any(getattr(args, k, None) not in (None, False) for k in (
            "flow", "times", "until_visible", "until_gone", "max_minutes", "pause", "keep_going",
            "device", "no_until", "stop_on_fail"))
        if changed:
            print(f"이미 그 값입니다. 바뀐 것이 없습니다: {old.rule_text()}")
            return 0
        print("바꿀 항목을 옵션으로 주세요. 예: simap loop edit 이름 --times 50")
        return 1
    ws.save_loop(loop)
    _result(loop=_loop_doc(loop))
    print(f"'{loop.name}' 루프를 고쳤습니다: {loop.flow} · {loop.rule_text()}")
    run = ws.latest_run(loop.name)
    if run and run["status"] in ACTIVE:
        print("지금 도는 실행은 예전 설정으로 끝까지 돕니다. 바뀐 설정은 다음 실행부터 적용됩니다.")
    return 0


def cmd_loop_copy(args, ws, backend):
    src = ws.get_loop(args.name)
    ws.save_loop(replace(src, name=flowmod.check_name(args.new_name, "루프 이름")), replace=False)
    _result(loop=_loop_doc(ws.get_loop(args.new_name)))
    print(f"'{args.name}' 루프를 복제해 '{args.new_name}' 루프를 만들었습니다")
    return 0


def cmd_loop_rm(args, ws, backend):
    ws.delete_loop(args.name)
    _result(removed=args.name)
    print(f"'{args.name}' 루프를 지웠습니다")
    return 0


def cmd_loop_start(args, ws, backend):
    loop = ws.get_loop(args.name)
    if args.background:
        state = loopmod.start(ws, backend, loop, background=True)
        _result(background=True, run=_run_summary(ws, state))
        print(f"'{loop.name}' 루프를 백그라운드에서 시작했습니다 ({state['device']['name']})")
        print(f"상태: simap status {loop.name} · 멈추기: simap stop {loop.name}")
        return 0
    return _run_foreground(ws, backend, loop, verbose=args.verbose)


def cmd_loop_stop(args, ws, backend):
    run = ws.latest_run(args.name) if args.name in ws.loops() else None
    if run is None:
        ws.get_loop(args.name)
    if run is None or run["status"] not in ACTIVE:
        print(f"'{args.name}' 루프는 지금 실행 중이 아닙니다")
        return 0
    mode = "now" if args.now else "after"
    loopmod.request_stop(ws, run["run_id"], mode)
    print("지금 멈추는 중…" if args.now else "이번 회차가 끝나면 멈춥니다. 기다리는 중… (바로 멈추려면 --now)")
    state = loopmod.wait_finished(ws, run["run_id"], timeout=args.wait)
    _result(run=_run_summary(ws, state))
    if state["status"] in ACTIVE:
        print(f"아직 멈추지 않았습니다 ({state['step_label'] or '회차 진행 중'}). `simap stop {args.name} --now`로 바로 멈출 수 있습니다")
        return 1
    print(f"멈췄습니다: {_progress(state)}")
    return 0


def cmd_loop_status(args, ws, backend):
    if not args.name:
        return cmd_loop_list(args, ws, backend)
    ws.get_loop(args.name)
    run = ws.latest_run(args.name)
    if run and run["status"] in ACTIVE and getattr(args, "wait", None):
        run = loopmod.wait_finished(ws, run["run_id"], timeout=args.wait)
    _result(loop=args.name, run=_run_summary(ws, run) if run else None)
    if not run:
        print(f"'{args.name}' 루프는 아직 실행한 적이 없습니다")
        return 0
    print(f"{args.name}: {run['status_text']} · {_progress(run)} · {run['device']['name']}")
    if run["status"] in ACTIVE and run.get("step_label"):
        print(f"  지금: {run['step_index'] + 1}/{run['step_total']} {run['step_label']}")
    if run.get("message"):
        print(f"  {run['message']}")
    for f in run["failures"][-5:]:
        print(f"  ✗ {f['iteration']}회차 {f['step']}번 스텝 '{f['label']}': {f['error']}")
    if run["failures"]:
        print(f"  기록: {ws.run_dir(run['run_id'])}")
    return 0


def _map_brief(doc: dict) -> dict:
    """지도에서 에이전트가 먼저 볼 것: 화면 목록, 누르지 않은 것, 누르면 무언가 바뀌었을 수 있는 것."""
    from . import explore

    kinds = (("위험", "danger"), ("스위치", "switch"), ("입력칸", "textfield"), ("꺼져", "disabled"), ("여럿", "ambiguous"), ("같은 모양", "twin"))
    skipped, external, pending = [], [], []
    for s in doc["screens"]:
        for a in s["actions"]:
            item = {"screen": s["id"], "title": s["title"], "label": a["label"]}
            if a["result"] == "skipped":
                reason = a.get("reason") or ""
                word = re.search(r"\(‘(.+?)’\)", reason)
                skipped.append(item | {"reason": reason, "kind": next((k for w, k in kinds if w in reason), "other")}
                               | ({"word": word.group(1)} if word else {}))
            elif a["result"] == "external":
                external.append(item)
            elif a["result"] == "pending":
                pending.append(item)
    return {
        "stats": doc["stats"], "stop_reason": doc["stop_reason"],
        "complete": not doc.get("partial") and not pending,
        "screens": [{"id": s["id"], "title": s["title"], "path": explore.path_text(doc, s),
                     "actions": len(s["actions"])} for s in doc["screens"]],
        "skipped": skipped, "external": external, "pending": pending,
    }


def _print_map(doc: dict, titles: list | None = None) -> None:
    from . import explore

    stats = doc["stats"]
    scrolls = f" · 내리기 {stats['scrolls']}번" if stats.get("scrolls") else ""
    print(f"{doc['app']} · 화면 {stats['screens']}개 · 탭 {stats['taps']}번{scrolls} · {doc['stop_reason']}")
    left = [f"{text} {stats.get(key, 0)}개" for key, text in (
        ("skipped", "건너뜀"), ("external", "다른 앱으로 나감"), ("unreachable", "다시 가지 못함"),
        ("pending", "아직 안 눌러 봄"), ("omitted", "비슷해서 생략")) if stats.get(key)]
    if left:
        print("누르지 않은 것: " + " · ".join(left))
    for s in doc["screens"]:
        print(f"\n{s['id']}  {s['title']}  ← {explore.path_text(doc, s)}")
        if s.get("swipes"):
            cut = " (한도에 닿아 더 아래는 보지 않음)" if s.get("scroll_limit") else ""
            print(f"   아래로 {s['swipes']}번 내려 봄{cut}")
        for a in s["actions"]:
            more = f" 외 비슷한 {a['omitted']}개" if a.get("omitted") else ""
            if a.get("scroll"):
                more += " (내려야 보임)"
            if a["result"] in ("skipped", "unreachable", "external"):
                mark, what = "-", a["reason"]
            elif a["result"] == "same":
                mark, what = "·", "같은 화면으로 보임 (화면 안의 값은 바뀌었을 수 있음)"
            elif a["result"] == "pending":
                mark, what = "?", "아직 눌러 보지 않음"
            else:
                title = next(x["title"] for x in (titles or doc["screens"]) if x["id"] == a["result"])
                mark, what = "→", f"{a['result']} {title}" + (" (추정)" if a.get("assumed") else "")
            print(f"   {mark} {a['label']}{more}: {what}")
    if doc["permissions"]:
        print("\n거절한 권한 요청: " + ", ".join(doc["permissions"]))
    for note in doc["notes"]:
        print(f"참고: {note}")


def cmd_explore(args, ws, backend):
    """앱의 버튼을 눌러 보며 화면 지도를 만든다."""
    from . import explore

    device = loopmod.resolve_device(backend, args.device)
    out = explore.map_dir(ws, args.app)
    print(explore.WARNING)
    if not args.yes:
        if not sys.stdin.isatty():
            raise SimapError("탐색은 앱의 버튼을 실제로 누릅니다. 확인 없이 시작하려면 --yes를 붙이세요")
        if _ask(f"{device['name']}에서 {args.app}을(를) 탐색할까요? (y/N)").lower() not in ("y", "yes", "ㅛ"):
            print("시작하지 않았습니다")
            return 0
    opts = explore.Options(max_screens=args.max_screens, max_depth=args.max_depth,
                           max_actions=args.max_actions, max_minutes=args.max_minutes,
                           max_scrolls=args.max_scrolls,
                           deny=explore.DENY + tuple(w.strip() for w in args.skip or [] if w.strip()))
    err = _progress_out()

    def show(event):
        if event["kind"] == "screen":
            print(f"  새 화면 {event['id']}: {event['title']} (눌러 볼 것 {event['actions']}개)", flush=True, file=err)
        elif event["kind"] == "permission":
            print(f"  권한 요청을 거절했습니다: {event['text']}", flush=True, file=err)
        elif event["kind"] == "scroll":
            if event["actions"] or args.verbose:
                print(f"  {event['id']} {event['title']}: 아래로 내려 눌러 볼 것 {event['actions']}개를 더 찾음", flush=True, file=err)
        elif args.verbose and event["kind"] == "tap":
            print(f"    {event['screen']}에서 누름: {event['label']}", flush=True, file=err)

    lock = loopmod.DeviceLock(device["udid"], f"{args.app} 화면 탐색")
    lock.acquire()
    try:
        doc = explore.Explorer(backend, device["udid"], args.app, out, options=opts, on_event=show).run()
    finally:
        lock.release()
    print()
    _print_map(doc)
    _result(app=args.app, map=str(out / "map.json"), **_map_brief(doc))
    print(f"\n지도: {out / 'map.json'}")
    print(f"어떤 화면까지 가는 플로우를 만들려면: simap map flow 화면번호 플로우이름 --app {args.app}")
    return 0


def cmd_map(args, ws, backend):
    from . import explore

    if args.action == "list":
        found = explore.list_maps(ws)
        _result(maps=[{"app": m["app"], "stats": m["stats"], "stop_reason": m["stop_reason"]} for m in found])
        if not found:
            print("화면 지도가 없습니다. `simap explore --app 번들ID`로 만드세요")
            return 0
        _table([[m["app"], str(m["stats"]["screens"]), m["stop_reason"]] for m in found], ["앱", "화면", "끝난 이유"])
        return 0
    doc = explore.load_map(ws, args.app)
    if args.action == "show":
        if args.screen:
            one = explore.find_screen(doc, args.screen)
            _result(app=doc["app"], screen=one | {"path_text": explore.path_text(doc, one)})
            _print_map(doc | {"screens": [one], "notes": [], "permissions": []}, titles=doc["screens"])
        elif args.brief:
            _result(app=doc["app"], **_map_brief(doc))
            _print_map(doc)
        else:
            _print_map(doc)
            _result(map=doc, **_map_brief(doc))
        return 0
    name = flowmod.check_name(args.name, "플로우 이름")
    if name in ws.flow_names() and not args.force:
        raise SimapError(f"'{name}' 플로우가 이미 있습니다. 덮어쓰려면 --force를 붙이세요")
    screen = explore.find_screen(doc, args.screen)
    flow = explore.flow_to(doc, screen, name)
    path = ws.save_flow(flow)
    _result(path=str(path), flow=flow.to_dict() | {"name": flow.name}, screen={"id": screen["id"], "title": screen["title"]})
    _result(notes=_flow_notes(flow))
    print(f"저장했습니다: {path} ({screen['id']} {screen['title']}까지, 스텝 {len(flow.steps)}개)")
    print("탐색 때 지나간 길을 옮긴 것이고, 아직 돌려 보지는 않았습니다.")
    for i, step in enumerate(flow.steps, 1):
        print(f"  {i:>2}. {flowmod.label(step)}")
    print(f"돌려 보려면: simap run {name}")
    return 0


def cmd_scheduler(args, ws, backend):
    """예약된 루프를 때가 되면 시작한다. Ctrl-C로 끝낸다."""
    import threading

    booked = [loop for loop in ws.loops().values() if loop.schedule]
    print(f"스케줄러를 켰습니다. 작업 폴더: {ws.root}")
    if not booked:
        print("예약된 루프가 아직 없습니다. `simap loop edit 이름 --daily 09:00`처럼 예약하세요")
    states = schedule.load_state(ws)
    for loop in booked:
        sched = schedule.info(ws, loop, states)
        print(f"  {loop.name}: {sched['schedule_text']} (다음 실행 {schedule.format_time(sched['next_run'])})")
    print("끝내려면 Ctrl-C. 끄면 예약은 실행되지 않습니다. 이미 시작된 루프는 계속 돕니다.")
    stop = threading.Event()

    def report(action: dict) -> None:
        stamp = time.strftime("%H:%M:%S")
        print(f"{stamp}  {action['loop']}: {action['note']}" if action["loop"] else f"{stamp}  {action['note']}", flush=True)

    try:
        schedule.run_forever(ws, backend, stop, interval=args.interval, on_action=report)
    except KeyboardInterrupt:
        print()
    return 0


def cmd_ui(args, ws, backend):
    from .server import serve

    return serve(ws, backend, port=args.port, open_browser=not args.no_open)


def cmd_exec(args, ws, backend):
    def on_term(signum, frame):
        (ws.run_dir(args.run_id) / "stop").write_text("now", encoding="utf-8")

    signal.signal(signal.SIGTERM, on_term)
    state = loopmod.execute_run(ws, args.run_id, backend, on_event=Printer(verbose=True))
    return 0 if state["status"] == "done" and not state["failed"] else 1


def _add_explore_options(sp):
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--max-screens", type=int, default=30, metavar="개", help="기록할 화면 수 한도 (기본 30)")
    sp.add_argument("--max-depth", type=int, default=5, metavar="단계", help="처음 화면에서 몇 번 눌러 들어갈지 (기본 5)")
    sp.add_argument("--max-actions", type=int, default=200, metavar="번",
                    help="누르기와 내리기를 합친 횟수 한도 (기본 200)")
    sp.add_argument("--max-scrolls", type=int, default=8, metavar="번",
                    help="화면 하나에서 아래로 내리는 횟수 한도 (기본 8, 0이면 내리지 않음)")
    sp.add_argument("--max-minutes", type=float, default=10, metavar="분", help="시간 한도 (기본 10분)")
    sp.add_argument("--skip", action="append", metavar="글자",
                    help="이름에 이 글자가 든 버튼도 누르지 않음 (여러 번 줄 수 있음. 예: --skip 저장 --skip 공유)")
    sp.add_argument("--yes", action="store_true", help="확인을 묻지 않고 시작")
    sp.add_argument("-v", "--verbose", action="store_true", help="누르는 것마다 한 줄씩 표시")


def _add_rule_options(p, *, editing: bool = False, schedulable: bool = True):
    p.add_argument("--times", type=int, metavar="N", help="N번 반복 (실패한 회차도 한 번으로 셈)")
    p.add_argument("--until-visible", metavar="요소", help="이 요소가 보이면 끝. 라벨 또는 id=값")
    p.add_argument("--until-gone", metavar="요소", help="이 요소가 사라지면 끝")
    p.add_argument("--max-minutes", type=float, metavar="분", help="이 시간이 지나면 새 회차를 시작하지 않음")
    p.add_argument("--pause", type=float, metavar="초", help="한 회차가 끝난 뒤 쉬는 시간")
    p.add_argument("--keep-going", action="store_true", help="회차가 실패해도 다음 회차로 넘어감 (기본: 첫 실패에 멈춤)")
    p.add_argument("--device", metavar="기기", help="기기 이름이나 ID. 예: UDID, emulator-5554, web:desktop (기본: 켜져 있는 기기, 여럿이면 SIMAP_DEVICE)")
    if schedulable:
        p.add_argument("--at", metavar="시각", help="예약: 한 번. '09:00'(다음에 오는 그 시각)이나 '2026-12-24 09:00'")
        p.add_argument("--daily", metavar="시:분", help="예약: 매일 이 시각")
        p.add_argument("--every-minutes", type=float, metavar="분", help="예약: 이 간격마다")
    if editing:
        p.add_argument("--no-schedule", action="store_true", help="예약을 없앰")
        p.add_argument("--no-until", action="store_true", help="종료 조건을 없앰")
        p.add_argument("--stop-on-fail", action="store_true", help="첫 실패에 멈추도록 되돌림")


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("add_help", False)
        super().__init__(*args, **kwargs)
        self._positionals.title = "인자"
        self._optionals.title = "옵션"
        self.add_argument("-h", "--help", action="help", help="이 도움말 보기")

    def error(self, message):
        message = re.sub(r",? ?'?_exec'?", "", message).replace("명령: ", "")
        message = message.replace("invalid choice:", "없는 명령").replace("choose from", "쓸 수 있는 명령:")
        message = message.replace("the following arguments are required:", "필요한 인자가 빠졌습니다:")
        message = message.replace("unrecognized arguments:", "알 수 없는 인자:")
        message = message.replace("expected one argument", "값이 필요합니다").replace("argument ", "")
        self.exit(2, f"오류: {message}\n도움말: {self.prog} --help\n")


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="simap",
        description="iOS 시뮬레이터, 안드로이드 에뮬레이터, 웹 브라우저에서 탭·스와이프를 스크립트로 반복 실행합니다.",
        epilog="처음이라면: simap setup → simap ui\n에이전트가 쓴다면: simap guide (어느 명령에나 --json을 붙이면 결과가 JSON 한 줄로 나옵니다)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"simap {__version__}")
    p.add_argument("--dir", metavar="폴더", help="플로우와 루프를 둘 작업 폴더 (기본: 현재 폴더)")
    sub = p.add_subparsers(dest="cmd", metavar="명령")

    def add(name, fn, help_text, **kw):
        sp = sub.add_parser(name, help=help_text, description=help_text, **kw)
        sp.set_defaults(fn=fn)
        return sp

    add("setup", cmd_setup, "필요한 도구(AXe)를 설치하고 환경을 확인")
    add("doctor", cmd_doctor, "환경 확인").add_argument(
        "--unlock-input", action="store_true", help="조작이 끊겨 잠긴 시뮬레이터 입력을 다시 허용 (화면을 확인한 뒤에)")
    add("scheduler", cmd_scheduler, "예약된 루프를 때가 되면 시작 (켜 두는 동안만)").add_argument(
        "--interval", type=float, default=5.0, metavar="초", help="예약을 확인하는 간격 (기본 5초)")
    add("ui", cmd_ui, "웹 화면 열기: 화면에서 요소를 골라 플로우를 만들고 루프를 관리").add_argument(
        "--port", type=int, default=8765
    )
    sub.choices["ui"].add_argument("--no-open", action="store_true", help="브라우저를 자동으로 열지 않음")
    add("devices", cmd_devices, "기기 목록 (시뮬레이터, 에뮬레이터, 브라우저)").add_argument("--booted", action="store_true", help="켜진 기기만")
    add("boot", cmd_boot, "기기 켜기 (에뮬레이터는 avd:이름, 브라우저는 web:desktop)").add_argument("device", metavar="기기")
    add("shutdown", cmd_shutdown, "기기 끄기 (브라우저는 simap이 연 창을 닫음)").add_argument("device", metavar="기기")
    sp = add("install", cmd_install, "기기에 앱 설치 (.app, 안드로이드는 .apk)")
    sp.add_argument("app", metavar="앱경로")
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--launch", action="store_true", help="설치한 뒤 바로 실행")
    sp = add("apps", cmd_apps, "설치된 앱과 번들 ID")
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--all", action="store_true", help="기본 앱도 표시")
    sp = add("tree", cmd_tree, "지금 화면의 요소와 추천 셀렉터")
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--shot", metavar="파일", help="화면 스크린샷도 이 PNG 파일로 저장")
    sp = add("do", cmd_do, "스텝 하나를 지금 바로 실행 (예: simap do 'tap: {label: 더하기}')")
    sp.add_argument("step", metavar="스텝", help="플로우 파일의 스텝 한 줄과 같은 문법 (YAML이나 JSON)")
    sp.add_argument("--app", metavar="번들ID", help="launch·terminate가 가리킬 앱")
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--timeout", type=float, default=10.0, metavar="초", help="요소를 기다리는 시간 (기본 10초)")
    sp.add_argument("--tree", action="store_true", help="실행한 뒤의 화면 요소도 함께 알려 줌 (--json과 함께)")
    sp = add("guide", cmd_guide, "에이전트(다른 프로그램)가 simap을 쓰는 법")
    sp.add_argument("topic", nargs="?", choices=["flow"], help="flow: 화면 읽기와 플로우 쓰기만")
    sp = add("record", cmd_record, "터미널에서 요소를 번호로 골라 플로우 만들기")
    sp.add_argument("name", metavar="플로우이름")
    sp.add_argument("--app", metavar="번들ID", help="맨 처음에 실행할 앱")
    sp.add_argument("--device", metavar="기기")
    sp.add_argument("--force", action="store_true", help="같은 이름의 플로우를 덮어씀")

    sp = add("explore", cmd_explore, "앱의 버튼을 눌러 보며 화면 지도 만들기 (버튼을 실제로 누름)")
    sp.add_argument("--app", metavar="번들ID", required=True, help="탐색할 앱")
    _add_explore_options(sp)

    from .auto_cli import add_parser as add_auto

    add_auto(add, _add_explore_options, _add_rule_options)

    sp = add("map", cmd_map, "화면 지도 보기, 화면까지 가는 플로우 만들기")
    msub = sp.add_subparsers(dest="action", metavar="동작", required=True)
    msub.add_parser("list", help="지도 목록")
    mp = msub.add_parser("show", help="화면과, 무엇을 누르면 어디로 가는지 보기")
    mp.add_argument("--app", metavar="번들ID", help="지도가 하나뿐이면 생략")
    mp.add_argument("--screen", metavar="화면", help="이 화면 하나만 (화면 번호 S3이나 제목)")
    mp.add_argument("--brief", action="store_true", help="화면 목록과 누르지 않은 것만 (--json과 함께)")
    mp = msub.add_parser("flow", help="고른 화면까지 가는 플로우를 저장")
    mp.add_argument("screen", metavar="화면", help="화면 번호(S3)나 제목")
    mp.add_argument("name", metavar="플로우이름")
    mp.add_argument("--app", metavar="번들ID", help="지도가 하나뿐이면 생략")
    mp.add_argument("--force", action="store_true", help="같은 이름의 플로우를 덮어씀")

    sp = add("flow", cmd_flow, "플로우 보기·지우기")
    fsub = sp.add_subparsers(dest="action", metavar="동작", required=True)
    fsub.add_parser("list", help="플로우 목록")
    fsub.add_parser("show", help="스텝 보기").add_argument("name", metavar="플로우이름")
    fsub.add_parser("rm", help="지우기").add_argument("name", metavar="플로우이름")
    for action, text in (("add", "YAML 파일을 검사해 작업 폴더에 플로우로 저장"), ("check", "YAML 파일의 문법만 검사 (기기를 건드리지 않음)")):
        fp = fsub.add_parser(action, help=text, description=text)
        fp.add_argument("file", metavar="파일", help="YAML 파일 경로. -는 표준 입력")
        fp.add_argument("--name", metavar="플로우이름", help="저장할 이름 (기본: 파일 이름)")
        if action == "add":
            fp.add_argument("--force", action="store_true", help="같은 이름의 플로우를 덮어씀")

    sp = add("run", cmd_run, "플로우를 바로 실행 (기본 1회)")
    sp.add_argument("flow", metavar="플로우", help="플로우 이름이나 YAML 파일 경로")
    _add_rule_options(sp, schedulable=False)
    sp.add_argument("--save-as", metavar="루프이름", help="이 설정을 루프로 등록해 두기")
    sp.add_argument("-v", "--verbose", action="store_true", help="스텝마다 한 줄씩 표시")

    lp = add("loop", lambda a, w, b: (lp.print_help(), 0)[1], "루프 등록·수정·실행·중단")
    lsub = lp.add_subparsers(dest="action", metavar="동작")

    def ladd(name, fn, help_text):
        sp = lsub.add_parser(name, help=help_text, description=help_text)
        sp.set_defaults(fn=fn)
        return sp

    sp = ladd("add", cmd_loop_add, "루프 등록 (옵션 없이 실행하면 하나씩 물어봄)")
    sp.add_argument("name", nargs="?", metavar="루프이름")
    sp.add_argument("--flow", metavar="플로우")
    _add_rule_options(sp)
    ladd("list", cmd_loop_list, "루프와 최근 실행 상태")
    ladd("show", cmd_loop_show, "루프 설정과 최근 실행 기록").add_argument("name", metavar="루프이름")
    sp = ladd("edit", cmd_loop_edit, "루프 설정 고치기 (준 옵션만 바뀜)")
    sp.add_argument("name", metavar="루프이름")
    sp.add_argument("--flow", metavar="플로우", help="반복할 플로우")
    _add_rule_options(sp, editing=True)
    sp = ladd("copy", cmd_loop_copy, "루프 복제")
    sp.add_argument("name", metavar="루프이름")
    sp.add_argument("new_name", metavar="새이름")
    ladd("rm", cmd_loop_rm, "루프 지우기").add_argument("name", metavar="루프이름")

    for parent, prefix in ((lsub, ""), (sub, "")):
        sp = parent.add_parser("start", help="루프 시작", description="루프 시작. Ctrl-C 한 번은 이번 회차 뒤에, 두 번은 바로 멈춤")
        sp.set_defaults(fn=cmd_loop_start)
        sp.add_argument("name", metavar="루프이름")
        sp.add_argument("-b", "--background", action="store_true", help="터미널을 닫아도 계속 돌도록 백그라운드로 실행")
        sp.add_argument("-v", "--verbose", action="store_true", help="스텝마다 한 줄씩 표시")
        sp = parent.add_parser("stop", help="루프 멈추기", description="루프 멈추기 (기본: 이번 회차가 끝난 뒤)")
        sp.set_defaults(fn=cmd_loop_stop)
        sp.add_argument("name", metavar="루프이름")
        sp.add_argument("--now", action="store_true", help="회차 도중이라도 바로 멈춤")
        sp.add_argument("--wait", type=float, default=60, metavar="초", help="멈출 때까지 기다릴 최대 시간")
        sp = parent.add_parser("status", help="실행 상태", description="실행 상태")
        sp.set_defaults(fn=cmd_loop_status)
        sp.add_argument("name", nargs="?", metavar="루프이름")
        sp.add_argument("--wait", type=float, metavar="초", help="실행 중이면 끝날 때까지 이 시간만큼 기다렸다가 알려 줌")
    sub.add_parser("ls", help="루프와 최근 실행 상태").set_defaults(fn=cmd_loop_list)

    sp = sub.add_parser("_exec")
    sp.set_defaults(fn=cmd_exec)
    sp.add_argument("run_id")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    if not as_json:
        return _main(argv)
    # stdout에는 결과 JSON 한 줄만 쓴다. 사람이 읽는 표와 진행 글은 내지 않고, 오류만 stderr에 남긴다
    import io

    argv = [a for a in argv if a != "--json"]
    _RESULT.clear()
    _JSON["on"] = True
    out, sys.stdout = sys.stdout, io.StringIO()
    error = None
    try:
        code = _main(argv, errors := [])
        error = errors[0] if errors else None
    except SystemExit as e:  # 인자 오류와 --help
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 2)
        error = "인자가 잘못됐습니다. stderr의 안내를 보세요" if code else None
    finally:
        sys.stdout = out
        _JSON["on"] = False
    doc = {"ok": code == 0, "exit": code} | ({"error": error} if error else {}) | _RESULT
    print(json.dumps(doc, ensure_ascii=False, default=str))
    return code


def _main(argv: list[str], errors: list | None = None) -> int:
    parser = build_parser()
    # 숨긴 내부 명령이 도움말에 나오지 않게 한다
    for action in parser._subparsers._group_actions:
        action._choices_actions = [a for a in action._choices_actions if a.dest != "_exec"]
        action.metavar = "명령"
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        parser.print_help()
        return 0
    try:
        ws = Workspace(args.dir)
        return int(args.fn(args, ws, MultiBackend()) or 0)
    except SimapError as e:
        print(f"오류: {e}", file=sys.stderr)
        if errors is not None:
            errors.append(str(e))
        return 1
    except KeyboardInterrupt:
        print("\n취소했습니다", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
