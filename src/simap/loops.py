"""루프 등록부와 실행 기록.

- 플로우: 한 번 수행할 동작 (flows/이름.yaml)
- 루프: 어떤 플로우를 어느 기기에서 어떤 규칙으로 반복할지 (loops.yaml)
- 실행: 루프를 한 번 시작한 기록 (.simap/runs/실행ID/)

반복 규칙의 뜻
- times: 시도 횟수. 실패한 회차도 한 번으로 센다.
- until: 매 회차를 시작하기 전에 확인한다. 처음부터 참이면 0회로 끝난다.
- pause: 한 회차가 끝난 뒤 다음 회차를 시작하기까지 쉬는 시간.
- max_minutes: 이 시간이 지나면 새 회차를 시작하지 않는다.
- times와 max_minutes 중 하나는 반드시 있어야 한다. 끝이 없는 루프는 등록할 수 없다.
"""

from __future__ import annotations

import json
import re
import os
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

from . import flow as flowmod, schedule, selectors as sel
from .errors import Cancelled, Finished, SimapError, StepFailed
from .flow import Flow
from .runner import Runner

LOCKS_DIR = Path.home() / ".simap" / "locks"
ACTIVE = ("starting", "running", "stopping")
STATUS_KO = {
    "starting": "시작하는 중",
    "running": "실행 중",
    "stopping": "멈추는 중",
    "done": "완료",
    "failed": "실패",
    "stopped": "중단함",
    "exhausted": "조건 미충족",
    "crashed": "비정상 종료",
}


@dataclass
class Loop:
    name: str
    flow: str
    device: str | None = None
    times: int | None = None
    until: dict | None = None
    max_minutes: float | None = None
    pause: float = 0.0
    on_fail: str = "stop"
    schedule: dict | None = None

    def to_doc(self) -> dict:
        doc: dict = {"flow": self.flow}
        if self.device:
            doc["device"] = self.device
        if self.times is not None:
            doc["times"] = self.times
        if self.until:
            doc["until"] = flowmod.dump_condition(self.until)
        if self.max_minutes is not None:
            doc["max_minutes"] = self.max_minutes
        if self.pause:
            doc["pause"] = self.pause
        if self.on_fail != "stop":
            doc["on_fail"] = self.on_fail
        if self.schedule:
            doc["schedule"] = dict(self.schedule)
        return doc

    def to_dict(self) -> dict:
        return {
            "name": self.name, "flow": self.flow, "device": self.device, "times": self.times,
            "until": self.until, "max_minutes": self.max_minutes, "pause": self.pause,
            "on_fail": self.on_fail, "rule": self.rule_text(), "schedule": self.schedule,
        }

    def rule_text(self) -> str:
        parts = []
        if self.until:
            parts.append(flowmod.condition_label(self.until))
            if self.times is not None:
                parts.append(f"최대 {self.times}회")
        elif self.times is not None:
            parts.append(f"{self.times}회")
        else:
            parts.append("계속 반복")
        if self.max_minutes is not None:
            parts.append(f"최대 {self.max_minutes:g}분")
        if self.pause:
            parts.append(f"회차 사이 {self.pause:g}초 쉬기")
        parts.append("실패해도 계속" if self.on_fail == "continue" else "실패하면 멈춤")
        return " · ".join(parts)


def loop_from_doc(name: str, doc) -> Loop:
    name = flowmod.check_name(name, "루프 이름")
    if not isinstance(doc, dict):
        raise SimapError(f"루프 '{name}'의 설정을 읽을 수 없습니다")
    unknown = set(doc) - {
        "name", "flow", "device", "times", "until", "max_minutes", "pause", "on_fail", "rule", "schedule",
    }
    if unknown:
        raise SimapError(f"루프에 쓸 수 없는 항목: {', '.join(sorted(unknown))}")
    if not doc.get("flow") or not isinstance(doc["flow"], str):
        raise SimapError("어떤 플로우를 반복할지 정하세요")
    times = doc.get("times")
    if times is not None and (isinstance(times, bool) or not isinstance(times, int) or not 1 <= times <= 100000):
        raise SimapError("반복 횟수는 1에서 100000 사이의 정수여야 합니다")
    max_minutes = doc.get("max_minutes")
    if max_minutes is not None:
        if isinstance(max_minutes, bool) or not isinstance(max_minutes, (int, float)) or not 0 < max_minutes <= 10080:
            raise SimapError("최대 실행 시간은 0보다 크고 10080분(7일) 이하여야 합니다")
        max_minutes = float(max_minutes)
    pause = doc.get("pause") or 0
    if isinstance(pause, bool) or not isinstance(pause, (int, float)) or not 0 <= pause <= 86400:
        raise SimapError("회차 사이 쉬는 시간은 0에서 86400초 사이여야 합니다")
    on_fail = doc.get("on_fail") or "stop"
    if on_fail not in ("stop", "continue"):
        raise SimapError("on_fail은 stop이나 continue여야 합니다")
    until = flowmod.parse_condition(doc["until"]) if doc.get("until") else None
    if times is None and max_minutes is None:
        if until:
            raise SimapError(
                "조건이 끝내 충족되지 않으면 루프가 끝나지 않습니다. 최대 횟수나 최대 실행 시간을 함께 정하세요"
            )
        raise SimapError("반복 횟수, 종료 조건, 최대 실행 시간 중 하나는 정해야 합니다")
    device = doc.get("device") or None
    if device is not None and not isinstance(device, str):
        raise SimapError("device는 기기 이름이나 UDID 문자열이어야 합니다")
    return Loop(
        name=name, flow=doc["flow"], device=device, times=times, until=until,
        max_minutes=max_minutes, pause=float(pause), on_fail=on_fail,
        schedule=schedule.parse(doc.get("schedule")),
    )


class Workspace:
    """플로우와 루프, 실행 기록이 놓이는 폴더."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.environ.get("SIMAP_DIR") or Path.cwd()).resolve()
        self.flows_dir = self.root / "flows"
        self.loops_file = self.root / "loops.yaml"
        self.runs_dir = self.root / ".simap" / "runs"

    # 플로우
    def flow_path(self, name: str) -> Path:
        """이름은 flows 폴더 안의 파일만 가리킨다. 경로로 해석하지 않는다."""
        return self.flows_dir / f"{flowmod.check_name(name, '플로우 이름')}.yaml"

    def load_flow(self, name: str) -> Flow:
        path = self.flow_path(name)
        if not path.exists():
            have = ", ".join(self.flow_names()) or "없음"
            raise SimapError(f"'{name}' 플로우가 없습니다. 지금 있는 플로우: {have}")
        return flowmod.load_flow(path)

    def flow_names(self) -> list[str]:
        if not self.flows_dir.exists():
            return []
        return sorted(p.stem for p in self.flows_dir.glob("*.yaml"))

    def save_flow(self, flow: Flow) -> Path:
        path = self.flows_dir / f"{flowmod.check_name(flow.name, '플로우 이름')}.yaml"
        self.flows_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, flow.to_yaml())
        return path

    def delete_flow(self, name: str) -> None:
        users = [l.name for l in self.loops().values() if l.flow == name]
        if users:
            raise SimapError(f"'{name}' 플로우를 쓰는 루프가 있어 지울 수 없습니다: {', '.join(users)}")
        path = self.flows_dir / f"{flowmod.check_name(name, '플로우 이름')}.yaml"
        if not path.exists():
            raise SimapError(f"'{name}' 플로우가 없습니다")
        path.unlink()

    # 루프
    def loops(self) -> dict[str, Loop]:
        if not self.loops_file.exists():
            return {}
        try:
            doc = yaml.safe_load(self.loops_file.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            raise SimapError(f"loops.yaml을 읽을 수 없습니다: {e}") from e
        items = doc.get("loops") or {} if isinstance(doc, dict) else None
        if not isinstance(items, dict):
            raise SimapError("loops.yaml의 loops 항목은 `이름: 설정` 묶음이어야 합니다")
        out = {}
        for name, body in items.items():
            try:
                out[str(name)] = loop_from_doc(str(name), body)
            except SimapError as e:
                raise SimapError(f"loops.yaml의 '{name}': {e}") from e
        return out

    def get_loop(self, name: str) -> Loop:
        loops = self.loops()
        if name not in loops:
            have = ", ".join(loops) or "없음"
            raise SimapError(f"'{name}' 루프가 없습니다. 등록된 루프: {have}")
        return loops[name]

    def save_loop(self, loop: Loop, *, replace: bool = True) -> None:
        loops = self.loops()
        if loop.name in loops and not replace:
            raise SimapError(f"'{loop.name}' 루프가 이미 있습니다. 다른 이름을 쓰거나, 있는 루프를 고치려면 ‘수정’(명령줄은 loop edit)을 쓰세요")
        self.load_flow(loop.flow)  # 없는 플로우를 가리키는 루프는 저장하지 않는다
        loops[loop.name] = loop
        self._write_loops(loops)

    def delete_loop(self, name: str) -> None:
        loops = self.loops()
        if name not in loops:
            raise SimapError(f"'{name}' 루프가 없습니다")
        run = self.latest_run(name)
        if run and run["status"] in ACTIVE:
            raise SimapError(f"'{name}' 루프가 실행 중입니다. 먼저 멈추세요")
        del loops[name]
        self._write_loops(loops)

    def _write_loops(self, loops: dict[str, Loop]) -> None:
        doc = {"loops": {name: loop.to_doc() for name, loop in loops.items()}}
        text = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, default_flow_style=None)
        _atomic_write(self.loops_file, text)

    # 실행 기록
    def run_dir(self, run_id: str) -> Path:
        if not run_id or "/" in run_id or run_id.startswith("."):
            raise SimapError("실행 ID가 올바르지 않습니다")
        return self.runs_dir / run_id

    def read_run(self, run_id: str) -> dict:
        path = self.run_dir(run_id) / "state.json"
        if not path.exists():
            raise SimapError(f"실행 기록이 없습니다: {run_id}")
        state = json.loads(path.read_text(encoding="utf-8"))
        pid = state.get("pid")
        if state["status"] == "starting" and (path.parent / "pid").exists():
            pid = (path.parent / "pid").read_text(encoding="utf-8").strip()
        if state["status"] in ACTIVE and not _alive(pid):
            state["status"] = "crashed"
            state["message"] = "실행하던 프로세스가 예기치 않게 끝났습니다"
        state["status_text"] = STATUS_KO.get(state["status"], state["status"])
        state["stop_requested"] = None
        if state["status"] in ACTIVE:
            try:
                state["stop_requested"] = (path.parent / "stop").read_text(encoding="utf-8").strip() or None
            except OSError:
                pass
        state["shots"] = sorted(p.name for p in path.parent.glob("shot-*.png"))[-12:]
        return state

    def orphan_runs(self, limit: int = 5) -> list[dict]:
        """지워진 루프의 마지막 실행들. 루프를 지워도 기록은 남아 있다."""
        if not self.runs_dir.exists():
            return []
        try:
            known = set(self.loops())
        except SimapError:
            return []
        out, seen = [], set()
        for d in sorted(self.runs_dir.iterdir(), reverse=True)[:300]:
            if not (d / "state.json").exists():
                continue
            state = self.read_run(d.name)
            name = state.get("loop")
            if not name or name in known or name in seen:
                continue
            seen.add(name)
            out.append(state)
            if len(out) >= limit:
                break
        return out

    def runs(self, loop: str | None = None, limit: int = 20) -> list[dict]:
        if not self.runs_dir.exists():
            return []
        out = []
        for d in sorted(self.runs_dir.iterdir(), reverse=True):
            if not (d / "state.json").exists():
                continue
            state = self.read_run(d.name)
            if loop is None or state.get("loop") == loop:
                out.append(state)
                if len(out) >= limit:
                    break
        return out

    def latest_run(self, loop: str) -> dict | None:
        found = self.runs(loop, limit=1)
        return found[0] if found else None

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        path = self.run_dir(run_id) / "events.jsonl"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[after:]]


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _alive(pid) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def resolve_device(backend, spec: str | None) -> dict:
    """기기 이름이나 UDID를 실제 기기로 바꾼다. 비워 두면 켜져 있는 기기 하나를 고른다."""
    devices = backend.devices()
    booted = [d for d in devices if d["booted"]]
    spec = spec or os.environ.get("SIMAP_DEVICE")  # 여러 대를 켜 두고 쓸 때 기본 기기를 정해 두는 길
    if not spec:
        if len(booted) == 1:
            return booted[0]
        if not booted:
            raise SimapError("켜져 있는 기기가 없습니다. `simap devices`로 목록을 보고 `--device`로 고르세요")
        names = ", ".join(f"{d['name']} ({d['os']})" for d in booted)
        raise SimapError(f"켜져 있는 기기가 여러 대입니다. `--device`나 환경 변수 SIMAP_DEVICE로 하나를 고르세요: {names}")
    matches = [d for d in devices if d["udid"] == spec] or [d for d in devices if d["name"] == spec]
    if not matches:
        raise SimapError(f"'{spec}' 기기가 없습니다. `simap devices`로 목록을 확인하세요")
    if len(matches) > 1:
        on = [d for d in matches if d["booted"]]
        if len(on) == 1:
            return on[0]
        raise SimapError(
            f"'{spec}' 이름의 기기가 {len(matches)}대입니다. UDID로 지정하세요: "
            + ", ".join(f"{d['udid']} ({d['os']})" for d in matches)
        )
    return matches[0]


class DeviceLock:
    """한 기기에서 실행 하나만 돌도록 막는다."""

    def __init__(self, udid: str, owner: str):
        self.path = LOCKS_DIR / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', udid)}.lock"
        self.owner = owner

    def holder(self) -> dict | None:
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return info if _alive(info.get("pid")) else None

    def acquire(self) -> None:
        LOCKS_DIR.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                holder = self.holder()
                if holder:
                    raise SimapError(
                        f"이 기기에는 이미 실행 중인 것이 있습니다: '{holder.get('owner', '다른 실행')}'. "
                        "끝나기를 기다리거나 먼저 멈추세요"
                    )
                self.path.unlink(missing_ok=True)  # 죽은 프로세스가 남긴 잠금
                continue
            with os.fdopen(fd, "w") as f:
                json.dump({"pid": os.getpid(), "owner": self.owner}, f)
            return
        raise SimapError("기기 잠금을 얻지 못했습니다. 잠시 뒤 다시 시도하세요")

    def release(self) -> None:
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            if info.get("pid") == os.getpid():
                self.path.unlink()
        except (OSError, ValueError):
            pass


def create_run(ws: Workspace, loop: Loop, flow: Flow, device: dict) -> str:
    """실행 기록 폴더를 만들고 실행 당시의 루프·플로우를 그대로 남긴다."""
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    d = ws.run_dir(run_id)
    d.mkdir(parents=True)
    snapshot = {
        "loop": loop.to_doc() | {"name": loop.name},
        "flow": {"name": flow.name, "app": flow.app, "timeout": flow.timeout, "steps": flow.steps},
        "device": device,
    }
    (d / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "flow.yaml").write_text(flow.to_yaml(), encoding="utf-8")
    state = {
        "run_id": run_id, "loop": loop.name or None, "flow": flow.name, "rule": loop.rule_text(),
        "device": device, "status": "starting", "pid": os.getpid(),
        "started": time.time(), "ended": None,
        "iteration": 0, "times": loop.times, "ok": 0, "failed": 0,
        "step_index": None, "step_total": len(flow.steps), "step_label": None,
        "resting": False, "max_minutes": loop.max_minutes, "until": bool(loop.until),
        "message": None, "failures": [],
    }
    _write_state(d, state)
    return run_id


def _write_state(d: Path, state: dict) -> None:
    _atomic_write(d / "state.json", json.dumps(state, ensure_ascii=False, indent=1))


def spawn_run(ws: Workspace, run_id: str) -> int:
    """실행을 별도 프로세스로 띄운다. 터미널이나 웹 화면을 닫아도 계속 돈다."""
    d = ws.run_dir(run_id)
    log = open(d / "output.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "simap", "--dir", str(ws.root), "_exec", run_id],
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
    )
    # state.json은 이제부터 자식 프로세스가 쓴다. 겹쳐 쓰지 않도록 PID는 따로 남긴다.
    (d / "pid").write_text(str(proc.pid), encoding="utf-8")
    return proc.pid


def request_stop(ws: Workspace, run_id: str, mode: str = "after") -> dict:
    """mode: after(이번 회차가 끝나면) 또는 now(지금 바로)."""
    if mode not in ("after", "now"):
        raise SimapError("멈추는 방식은 after나 now입니다")
    state = ws.read_run(run_id)
    if state["status"] not in ACTIVE:
        raise SimapError(f"이미 끝난 실행입니다 ({state['status_text']})")
    (ws.run_dir(run_id) / "stop").write_text(mode, encoding="utf-8")
    return state


def wait_finished(ws: Workspace, run_id: str, timeout: float = 30.0) -> dict:
    end = time.monotonic() + timeout
    while True:
        state = ws.read_run(run_id)
        if state["status"] not in ACTIVE or time.monotonic() >= end:
            return state
        time.sleep(0.2)


def execute_run(
    ws: Workspace,
    run_id: str,
    backend,
    *,
    on_event: Callable[[dict], None] | None = None,
    runner_options: dict | None = None,
) -> dict:
    """실행 기록에 남긴 루프와 플로우대로 반복한다. 끝난 상태를 돌려준다."""
    d = ws.run_dir(run_id)
    snapshot = json.loads((d / "snapshot.json").read_text(encoding="utf-8"))
    loop_doc = dict(snapshot["loop"])
    loop_name = loop_doc.pop("name", "")
    loop = loop_from_doc(loop_name or "바로 실행", loop_doc)
    flow = flowmod.flow_from_dict(snapshot["flow"]["name"], snapshot["flow"])
    device = snapshot["device"]
    state = json.loads((d / "state.json").read_text(encoding="utf-8"))
    state["pid"] = os.getpid()
    events_file = open(d / "events.jsonl", "a", encoding="utf-8")

    def stop_mode() -> str | None:
        try:
            return (d / "stop").read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def emit(event: dict) -> None:
        event = {"t": round(time.time(), 2), **event}
        events_file.write(json.dumps(event, ensure_ascii=False) + "\n")
        events_file.flush()
        kind = event["kind"]
        if kind == "step_start":
            state.update(step_index=event["index"], step_label=event["label"])
        if kind in ("pause", "iter_start"):
            state["resting"] = kind == "pause"
        if stop_mode() and state["status"] == "running":
            state["status"] = "stopping"
        _write_state(d, state)
        if on_event:
            on_event(event)

    runner = Runner(backend, device["udid"], on_event=emit, stop=stop_mode, **(runner_options or {}))
    lock = DeviceLock(device["udid"], loop_name or f"{flow.name} 바로 실행")
    status, message = "done", None
    try:
        lock.acquire()
        if not device.get("booted"):
            emit({"kind": "info", "text": f"{device['name']} 시뮬레이터를 켜는 중"})
            backend.boot(device["udid"])
        state["status"] = "running"
        emit({"kind": "run_start", "loop": loop_name, "flow": flow.name, "rule": loop.rule_text()})
        deadline = time.monotonic() + loop.max_minutes * 60 if loop.max_minutes else None
        rested = 0  # 몇 번째 회차 뒤까지 쉬었는지
        # 끝내기 스텝이 있는 플로우는 그 스텝이 성공해야 목표를 이룬 것이다
        goal = flowmod.has_goal(flow)
        unmet = "조건이 충족되지 않았습니다" if loop.until else "끝내기 스텝이 성공하지 못했습니다"
        while True:
            if stop_mode():
                status, message = "stopped", "요청에 따라 멈췄습니다"
                break
            if loop.until and runner.check(loop.until):
                message = f"조건 충족: {flowmod.condition_label(loop.until)}"
                break
            if loop.times is not None and state["iteration"] >= loop.times:
                if loop.until or goal:
                    status = "exhausted"
                    message = f"{loop.times}회를 다 돌았지만 {unmet}"
                else:
                    message = f"{loop.times}회를 모두 돌았습니다"
                break
            if deadline and time.monotonic() >= deadline:
                if loop.until or goal:
                    status = "exhausted"
                    message = f"{loop.max_minutes:g}분이 지났지만 {unmet}"
                else:
                    message = f"최대 실행 시간 {loop.max_minutes:g}분이 지났습니다"
                break
            if loop.pause and rested < state["iteration"]:
                # 다음 회차가 실제로 있을 때만 쉬고, 쉰 뒤에는 끝낼 조건을 처음부터 다시 확인한다
                rested = state["iteration"]
                emit({"kind": "pause", "seconds": loop.pause})
                wait = loop.pause
                if deadline:
                    wait = max(0.0, min(wait, deadline - time.monotonic()))
                try:
                    runner.pause(wait, any_stop=True)
                except Cancelled:
                    pass
                continue
            state["iteration"] += 1
            n = state["iteration"]
            emit({"kind": "iter_start", "iteration": n, "times": loop.times})
            started = time.monotonic()
            try:
                runner.run_flow(flow, shots_dir=d, tag=f"{n:04d}-")
                state["ok"] += 1
                emit({"kind": "iter_ok", "iteration": n, "seconds": round(time.monotonic() - started, 2)})
            except Finished as e:
                state["ok"] += 1
                emit({"kind": "iter_ok", "iteration": n, "seconds": round(time.monotonic() - started, 2)})
                status = "done" if e.mode == "done" else "stopped"
                message = str(e)
                state["finished_by"] = {"step": e.index + 1, "label": e.label, "mode": e.mode}
                break
            except StepFailed as e:
                state["failed"] += 1
                saved = runner.capture(d / f"fail-{n:04d}")
                failure = {"iteration": n, "step": e.index + 1, "label": e.label, "error": e.cause, **saved}
                target = flow.steps[e.index].get("target")
                if target:
                    failure["target"] = target
                    try:
                        shown = json.loads((d / saved["elements"]).read_text(encoding="utf-8"))
                        failure["candidates"] = sel.similar(shown, target)
                    except (KeyError, OSError, ValueError):
                        pass
                state["failures"] = (state["failures"] + [failure])[-50:]
                emit({"kind": "iter_fail", **failure})
                if loop.on_fail == "stop":
                    status, message = "failed", str(e)
                    break
    except Cancelled:
        status, message = "stopped", "요청에 따라 바로 멈췄습니다"
    except SimapError as e:
        status, message = "failed", str(e)
    except Exception as e:  # 기록을 남기지 못한 채 '실행 중'으로 남는 일을 막는다
        status, message = "failed", f"예상하지 못한 오류: {type(e).__name__}: {e}"
    finally:
        lock.release()
        state.update(status=status, message=message, ended=time.time(), step_index=None, step_label=None,
                     resting=False)
        emit({"kind": "run_end", "status": status, "message": message,
              "iteration": state["iteration"], "ok": state["ok"], "failed": state["failed"]})
        events_file.close()
    return ws.read_run(run_id)


def start(
    ws: Workspace,
    backend,
    loop: Loop,
    *,
    flow: Flow | None = None,
    background: bool = False,
    on_event: Callable[[dict], None] | None = None,
    default_device: str | None = None,
) -> dict:
    """루프를 시작한다. 같은 기기에서 이미 도는 실행이 있으면 시작하지 않는다.

    루프에 기기가 정해져 있지 않으면 default_device(웹 화면에서 고른 기기)를 쓴다.
    """
    flow = flow or ws.load_flow(loop.flow)
    if not flow.steps:
        raise SimapError(f"'{flow.name}' 플로우에 스텝이 없습니다")
    device = resolve_device(backend, loop.device or default_device)
    holder = DeviceLock(device["udid"], "").holder()
    if holder:
        raise SimapError(
            f"{device['name']}에는 이미 실행 중인 것이 있습니다: '{holder.get('owner', '다른 실행')}'. "
            "끝나기를 기다리거나 먼저 멈추세요"
        )
    run_id = create_run(ws, loop, flow, device)
    if background:
        spawn_run(ws, run_id)
        return ws.read_run(run_id)
    return execute_run(ws, run_id, backend, on_event=on_event)
