"""루프 예약.

예약은 loops.yaml의 루프에 `schedule:`로 적고, 스케줄러(`simap ui` 안이나 `simap scheduler`)가
켜져 있는 동안 때가 되면 그 루프를 백그라운드로 시작한다. 시각은 이 컴퓨터의 현지 시각이다.

    schedule: {at: "2026-12-24 09:00"}   # 한 번
    schedule: {daily: "09:00"}           # 매일
    schedule: {every_minutes: 30}        # 30분마다

스케줄러가 꺼져 있어 놓친 예약은 나중에 몰아서 실행하지 않는다. 예약 시각에서 GRACE초 안에
스케줄러가 확인했을 때만 시작한다.
"""

from __future__ import annotations

import fcntl
import json
import threading
import time
from datetime import datetime, timedelta
from typing import Callable

from .errors import SimapError

GRACE = 300  # 예약 시각이 이만큼 지난 뒤에야 알게 되면 실행하지 않고 건너뛴다
AT_FORMAT = "%Y-%m-%d %H:%M"


def parse(raw) -> dict | None:
    """예약 설정을 확인해 정해진 형태로 돌려준다. 없으면 None."""
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, dict) or len(raw) != 1:
        raise SimapError("예약은 at, daily, every_minutes 중 하나로 적습니다")
    kind, value = next(iter(raw.items()))
    if kind == "at":
        if isinstance(value, datetime):
            value = value.strftime(AT_FORMAT)
        try:
            when = datetime.strptime(str(value).replace("T", " ")[:16], AT_FORMAT)
        except ValueError:
            raise SimapError("예약 시각은 '2026-12-24 09:00'처럼 날짜와 시각으로 적습니다") from None
        return {"at": when.strftime(AT_FORMAT)}
    if kind == "daily":
        return {"daily": _clock(value)}
    if kind == "every_minutes":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 10080:
            raise SimapError("반복 간격은 1분에서 10080분(7일) 사이로 적습니다")
        return {"every_minutes": int(value) if float(value).is_integer() else float(value)}
    raise SimapError("예약은 at, daily, every_minutes 중 하나로 적습니다")


def _clock(value) -> str:
    if isinstance(value, int) and not isinstance(value, bool):  # YAML은 09:00을 60진수 정수로 읽기도 한다
        value = f"{value // 60:02d}:{value % 60:02d}"
    try:
        t = datetime.strptime(str(value).strip(), "%H:%M")
    except ValueError:
        raise SimapError("매일 실행할 시각은 '09:00'처럼 24시간제로 적습니다") from None
    return t.strftime("%H:%M")


def text(spec: dict | None) -> str:
    if not spec:
        return ""
    if "at" in spec:
        return f"{spec['at']}에 한 번"
    if "daily" in spec:
        return f"매일 {spec['daily']}"
    return f"{spec['every_minutes']:g}분마다"


def at_from_arg(value: str, now: datetime | None = None) -> str:
    """명령줄의 --at 값. 날짜 없이 '09:00'만 주면 다음에 오는 그 시각으로 본다."""
    now = now or datetime.now()
    value = value.strip()
    if len(value) <= 5:
        clock = datetime.strptime(_clock(value), "%H:%M")
        when = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
        return when.strftime(AT_FORMAT)
    spec = parse({"at": value})
    if datetime.strptime(spec["at"], AT_FORMAT) <= now:
        raise SimapError(f"예약 시각 {spec['at']}은 이미 지났습니다")
    return spec["at"]


# 예약별 진행 상태 (.simap/schedule.json) ---------------------------------

def _state_path(ws):
    return ws.runs_dir.parent / "schedule.json"


def load_state(ws) -> dict:
    try:
        data = json.loads(_state_path(ws).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(states: dict, name: str, spec: dict, now: datetime) -> dict:
    """예약이 새로 생겼거나 바뀌었으면 상태를 새로 시작한다. since 이전의 시각은 놓친 것으로도 치지 않는다."""
    st = states.get(name)
    if not st or st.get("spec") != spec:
        st = {"spec": spec, "since": now.timestamp(), "fired": None, "next": None, "note": None}
        if "every_minutes" in spec:
            st["next"] = now.timestamp() + spec["every_minutes"] * 60
        states[name] = st
    return st


def _due(spec: dict, st: dict, now: datetime) -> tuple[str, datetime] | None:
    """지금 실행할 차례면 (구분 키, 예약 시각)."""
    if "at" in spec:
        when = datetime.strptime(spec["at"], AT_FORMAT)
        key = spec["at"]
    elif "daily" in spec:
        clock = datetime.strptime(spec["daily"], "%H:%M")
        when = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
        key = when.strftime(AT_FORMAT)
    else:
        when = datetime.fromtimestamp(st["next"])
        key = f"{st['next']:.0f}"
    if st.get("fired") == key or now < when or when.timestamp() < st["since"] - 1:
        return None
    return key, when


def next_run(spec: dict | None, st: dict | None, now: datetime | None = None) -> float | None:
    """다음 실행 예정 시각(초). 더 실행할 일이 없으면 None."""
    if not spec:
        return None
    now = now or datetime.now()
    if st and st.get("spec") != spec:
        st = None
    if "at" in spec:
        when = datetime.strptime(spec["at"], AT_FORMAT)
        if (st and st.get("fired") == spec["at"]) or when < now - timedelta(seconds=GRACE):
            return None
        return when.timestamp()
    if "daily" in spec:
        clock = datetime.strptime(spec["daily"], "%H:%M")
        when = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
        if when <= now or (st and st.get("fired") == when.strftime(AT_FORMAT)):
            when += timedelta(days=1)
        return when.timestamp()
    if st and st.get("next"):
        return st["next"]
    return now.timestamp() + spec["every_minutes"] * 60


def tick(ws, backend, *, now: datetime | None = None, default_device: str | None = None,
         starter: Callable | None = None) -> list[dict]:
    """때가 된 예약을 실행한다. 한 일(시작, 건너뜀)의 목록을 돌려준다.

    스케줄러가 둘 떠 있어도 같은 예약이 두 번 시작되지 않도록 파일 잠금 안에서 확인하고 기록한다.
    """
    from . import loops as loopmod

    starter = starter or loopmod.start
    now = now or datetime.now()
    path = _state_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    done: list[dict] = []
    with open(path.parent / "schedule.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            loops = ws.loops()
        except SimapError:
            return done
        states = load_state(ws)
        before = json.dumps(states, sort_keys=True)
        for name in [n for n in states if n not in loops or not loops[n].schedule]:
            del states[name]
        for name, loop in loops.items():
            if not loop.schedule:
                continue
            st = _entry(states, name, loop.schedule, now)
            due = _due(loop.schedule, st, now)
            if not due:
                continue
            key, when = due
            st["fired"] = key
            if "every_minutes" in loop.schedule:
                st["next"] = now.timestamp() + loop.schedule["every_minutes"] * 60
            stamp = when.strftime("%m-%d %H:%M")
            if (now - when).total_seconds() > GRACE:
                st["note"] = f"{stamp} 예약은 그때 스케줄러가 꺼져 있어 건너뛰었습니다"
                done.append({"loop": name, "action": "missed", "note": st["note"]})
                continue
            try:
                run = starter(ws, backend, loop, background=True, default_device=default_device)
                st["note"] = f"{stamp} 예약대로 시작했습니다"
                done.append({"loop": name, "action": "started", "run_id": run.get("run_id"), "note": st["note"]})
            except SimapError as e:
                st["note"] = f"{stamp} 예약은 시작하지 못했습니다: {e}"
                done.append({"loop": name, "action": "skipped", "note": st["note"]})
        if json.dumps(states, sort_keys=True) != before:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(states, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)
    return done


def info(ws, loop, states: dict | None = None, now: datetime | None = None) -> dict:
    """화면과 명령줄에 보여 줄 예약 정보."""
    states = load_state(ws) if states is None else states
    st = states.get(loop.name)
    if st and st.get("spec") != loop.schedule:
        st = None
    return {
        "schedule": loop.schedule,
        "schedule_text": text(loop.schedule),
        "next_run": next_run(loop.schedule, st, now),
        "schedule_note": st.get("note") if st else None,
    }


def run_forever(ws, backend, stop: threading.Event, *, interval: float = 5.0,
                default_device: Callable[[], str | None] | None = None,
                on_action: Callable[[dict], None] | None = None) -> None:
    while not stop.is_set():
        try:
            for action in tick(ws, backend, default_device=default_device() if default_device else None):
                if on_action:
                    on_action(action)
        except Exception as e:  # 한 번의 오류로 스케줄러가 죽지 않게 한다
            if on_action:
                on_action({"loop": "", "action": "error", "note": f"스케줄러 오류: {type(e).__name__}: {e}"})
        stop.wait(interval)


def format_time(ts: float | None) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else "-"
