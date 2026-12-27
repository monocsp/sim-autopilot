"""`simap auto`: 앱 하나를 좌표 코드로 자동화하는 여덟 단계를 명령으로 잇는다.

단계의 일은 simap.auto의 모듈들이 한다. 여기는 파일을 읽어 넘기고 결과를 적는 일만 한다.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import flow as flowmod, loops as loopmod
from .auto import STAGES, locate, pygen, scriptgen
from .backend import platform_of
from .errors import Finished, SimapError, StepFailed

RUNTIME = Path(__file__).parent / "auto" / "simrun.py"
EXIT_TEXT = {0: ("done", "완료"), 1: ("failed", "실패"), 3: ("exhausted", "조건을 채우지 못함"), 130: ("stopped", "중단")}


def auto_root(ws) -> Path:
    return ws.root / "auto"


def workdir(ws, app: str) -> Path:
    from . import explore

    try:
        return auto_root(ws) / explore.app_key(app)
    except SimapError:
        raise SimapError(f"번들 ID가 이상합니다: {app!r}") from None


def pick_app(ws, app: str | None) -> str:
    """--app을 생략하면 작업 폴더에 있는 앱이 하나일 때 그것을 쓴다."""
    if app:
        return app
    from . import explore

    known = {m["app"] for m in explore.list_maps(ws)}
    keys = {explore.app_key(a) for a in known}
    for p in auto_root(ws).glob("*"):  # 지도 없이 폴더만 있는 앱. 웹 주소는 폴더 이름과 달라 안에 적힌 것을 읽는다
        if p.is_dir() and p.name not in keys:
            name = p.name
            for doc in ("coords.json", "launch.json"):
                try:
                    name = json.loads((p / doc).read_text(encoding="utf-8"))["app"]
                    break
                except (OSError, ValueError, KeyError):
                    continue
            known.add(name)
    if len(known) == 1:
        return known.pop()
    if not known:
        raise SimapError("어느 앱인지 모릅니다. --app 번들ID를 붙이세요 (번들 ID는 `simap apps`)")
    raise SimapError(f"앱이 여럿입니다. --app으로 하나를 고르세요: {', '.join(sorted(known))}")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return path


def _read_json(path: Path, how: str) -> dict:
    if not path.exists():
        raise SimapError(f"{path.name} 파일이 없습니다. 먼저 `{how}`")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise SimapError(f"{path} 파일을 읽을 수 없습니다: {e}") from e


def copy_runtime(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(RUNTIME, out / "simrun.py"))


# 1단계 ----------------------------------------------------------------------

def stage_launch(ws, backend, app: str, device_spec: str | None) -> dict:
    device = loopmod.resolve_device(backend, device_spec)
    if platform_of(device["udid"]) != "web" and app not in {a["bundle"] for a in backend.apps(device["udid"])}:
        raise SimapError(f"{device['name']}에 {app} 앱이 없습니다. `simap apps`로 번들 ID를 확인하거나 `simap install 경로.app`")
    lock = loopmod.DeviceLock(device["udid"], f"{app} 켜기")
    lock.acquire()
    try:
        backend.launch(device["udid"], app)
        screen, prev = None, None
        end = time.monotonic() + 8
        while time.monotonic() < end:  # 화면이 두 번 이어서 같게 읽힐 때까지
            time.sleep(0.7)
            screen = backend.screen(device["udid"])
            now = (screen.app, screen.elements)
            if now == prev and screen.elements:
                break
            prev = now
    finally:
        lock.release()
    doc = {"app": app, "device": device, "size": [screen.w, screen.h], "front": screen.app,
           "elements": len(screen.elements), "at": round(time.time(), 1)}
    path = _write(workdir(ws, app) / "launch.json", json.dumps(doc, ensure_ascii=False, indent=1))
    return doc | {"path": str(path)}


# 3·4·5단계 ------------------------------------------------------------------

def stage_locate(ws, app: str) -> tuple[dict, Path]:
    from . import explore

    try:
        source = explore.load_map(ws, app)
        launch = workdir(ws, app) / "launch.json"
        if not source.get("device") and launch.exists():
            source = dict(source, device=json.loads(launch.read_text()).get("device"))
        doc = locate.build(source)
    except locate.LocateError as e:
        raise SimapError(str(e)) from e
    doc["map"] = str(explore.map_dir(ws, app) / "map.json")
    return doc, _write(workdir(ws, app) / "coords.json", json.dumps(doc, ensure_ascii=False, indent=1))


def _coords(ws, app: str) -> dict:
    return _read_json(workdir(ws, app) / "coords.json", f"simap auto locate --app {app}")


def stage_coords(ws, app: str) -> Path:
    try:
        return _write(workdir(ws, app) / "coords.py", pygen.coords_py(_coords(ws, app)))
    except pygen.GenError as e:
        raise SimapError(str(e)) from e


def stage_pages(ws, app: str) -> list[Path]:
    out = workdir(ws, app)
    doc = _coords(ws, app)
    coords_py = out / "coords.py"
    if not coords_py.exists():
        raise SimapError(f"coords.py 파일이 없습니다. 먼저 `simap auto coords --app {app}`")
    if f"STAMP = {doc.get('stamp')!r}" not in coords_py.read_text(encoding="utf-8"):
        raise SimapError(f"coords.py가 지금의 coords.json에서 만든 것이 아닙니다. 먼저 `simap auto coords --app {app}`")
    try:
        return [_write(out / "pages.py", pygen.pages_py(doc)), copy_runtime(out)]
    except pygen.GenError as e:
        raise SimapError(str(e)) from e


# 7단계 ----------------------------------------------------------------------

def measure(backend, udid: str, flow, on_step=None) -> tuple[list[dict], list[float]]:
    """플로우를 한 번 돌려, 스텝마다 실제로 누른 좌표를 잰다."""
    from .runner import Runner

    done: dict[int, dict] = {}

    def on_event(event):
        if event["kind"] == "step_ok":
            done[event["index"]] = {k: event[k] for k in ("point", "swipe", "swipes") if k in event}
            if on_step:
                on_step(event)
        elif event["kind"] == "step_skip":
            done[event["index"]] = {"skipped": True}

    ended = None
    try:
        Runner(backend, udid, on_event=on_event).run_flow(flow)
    except Finished as e:
        ended = e.index
    except StepFailed as e:
        raise SimapError(f"좌표를 재려고 한 번 돌렸는데 실패했습니다. {e}. 플로우를 고친 뒤 다시 하세요 "
                         f"(simap run {flow.name}으로 먼저 확인)") from e
    screen = backend.screen(udid)
    steps = []
    for i, step in enumerate(flow.steps):
        got = done.get(i)
        item = dict(step) | {"label": flowmod.label(step)}
        if got is None or got.get("skipped"):
            needs = step["do"] in ("tap", "long_press", "swipe") and "point" not in (step.get("target") or {})
            if needs and not step.get("optional"):
                raise SimapError(f"한 번 돌린 실행이 {ended + 1}번 스텝에서 끝나, 그 뒤 {i + 1}번 스텝의 좌표를 재지 못했습니다. "
                                 "끝내기 스텝(on_success)이 처음부터 성공하지 않는 화면에서 다시 하세요")
        else:
            item |= {k: v for k, v in got.items() if k in ("point", "swipe")}
        steps.append(item)
    return steps, [screen.w, screen.h]


def stage_script(ws, backend, args) -> dict:
    from .cli import _loop_from_args

    flow = ws.load_flow(args.flow)
    if args.loop:
        loops = ws.loops()
        if args.loop not in loops:
            raise SimapError(f"'{args.loop}' 루프가 없습니다. 있는 루프: {', '.join(loops) or '없음'}")
        loop = loops[args.loop]
        if loop.flow != flow.name:
            raise SimapError(f"'{args.loop}' 루프는 {loop.flow} 플로우를 돌립니다 ({flow.name}이 아님)")
    else:
        if args.times is None and args.max_minutes is None and not args.until_visible and not args.until_gone:
            if not any(s.get("on_success") for s in flow.steps):
                raise SimapError("끝나는 조건이 없습니다. --times, --max-minutes, --until-visible, --until-gone 가운데 "
                                 "하나는 주세요 (또는 --loop 루프이름)")
            args.max_minutes = 10.0  # 끝내기 스텝이 있는 플로우. 끝없이 돌지 않게 시간 한도를 둔다
        loop = _loop_from_args(args, "스크립트", flow.name)
    return make_script(ws, backend, flow, loop, name=args.name, device_spec=args.device, reuse=args.reuse, on_step=lambda e: print(
        f"  {e['index'] + 1:>2}. {e['label']}" + (f"  → ({e['point'][0]:g}, {e['point'][1]:g})" if "point" in e else ""),
        file=sys.stderr, flush=True))


def make_script(ws, backend, flow, loop, *, name: str | None = None, device_spec: str | None = None, on_step=None,
                reuse: bool = False) -> dict:
    """플로우를 한 번 돌려 좌표를 재고, loop의 되풀이 조건과 함께 스크립트로 적는다."""
    if not flow.app:
        raise SimapError("플로우에 app이 없습니다. 맨 위에 `app: 번들ID`를 적으세요")
    rule = {"times": loop.times, "minutes": loop.max_minutes, "pause": loop.pause,
            "keep_going": loop.on_fail == "continue", "until": loop.until}
    if rule["times"] is None and rule["minutes"] is None and not rule["until"]:
        raise SimapError("끝나는 조건이 없습니다. 횟수, 시간, 화면 조건 가운데 하나는 정하세요")
    name = flowmod.check_name(name or flow.name, "스크립트 이름")
    if name in ("coords", "pages", "simrun") or name in sys.stdlib_module_names:
        raise SimapError(f"'{name}'은(는) 스크립트 이름으로 쓸 수 없습니다 (같은 이름의 파이썬 모듈을 가립니다). "
                         "--name으로 다른 이름을 주세요")
    out = workdir(ws, flow.app)
    target = out / f"{name}.py"
    if reuse:
        # 지난번에 잰 좌표로 조건만 바꿔 다시 적는다. 기기를 건드리지 않는다
        trace = out / f"{name}.trace.json"
        if not trace.exists():
            trace = out / f"{flow.name}.trace.json"  # --name으로 새 이름을 줬으면 플로우 이름으로 잰 것을 쓴다
        old = _read_json(trace, f"simap auto script {flow.name} (--reuse 없이)")
        want = [{k: v for k, v in s.items()} for s in flow.steps]
        had = [{k: v for k, v in s.items() if k not in ("label", "point", "swipe")} for s in old.get("steps", [])]
        if want != had:
            raise SimapError("플로우가 좌표를 잰 뒤에 바뀌었습니다. --reuse 없이 다시 재세요")
        steps, size = old["steps"], old["size"]
    else:
        device = loopmod.resolve_device(backend, device_spec or loop.device)
        lock = loopmod.DeviceLock(device["udid"], f"{flow.name} 좌표 재기")
        lock.acquire()
        try:
            steps, size = measure(backend, device["udid"], flow, on_step=on_step)
        finally:
            lock.release()
    doc = {"version": 1, "unit": "pt", "app": flow.app, "name": name, "flow": flow.name, "size": size,
           "platform": old.get("platform", "ios") if reuse else platform_of(device["udid"]),
           "timeout": flow.timeout, "measured": round(time.time(), 1), "steps": steps, "loop": rule}
    try:
        code = scriptgen.script_py(doc)
    except scriptgen.ScriptError as e:
        raise SimapError(str(e)) from e
    _write(out / f"{name}.trace.json", json.dumps(doc, ensure_ascii=False, indent=1))
    _write(target, code)
    copy_runtime(out)
    points = sum(1 for s in steps if "point" in s)
    return {"script": str(target), "trace": str(out / f"{name}.trace.json"), "app": flow.app, "name": name,
            "steps": len(steps), "points": points, "loop": rule, "size": size, "measured": not reuse}


# 8단계 ----------------------------------------------------------------------

def find_script(ws, name: str, app: str | None) -> Path:
    direct = Path(name).expanduser()
    if direct.suffix == ".py" and direct.is_file():
        return direct.resolve()
    hits = [p for p in auto_root(ws).glob(f"*/{name}.py") if not app or p.parent.name == app]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        have = sorted(p.name[:-len(".trace.json")] for p in auto_root(ws).glob("*/*.trace.json"))
        raise SimapError(f"'{name}' 스크립트가 없습니다. 있는 스크립트: {', '.join(have) or '없음'} "
                         "(만들기: simap auto script 플로우이름 --times N)")
    raise SimapError(f"'{name}' 스크립트가 여러 앱에 있습니다. --app으로 고르세요: {', '.join(p.parent.name for p in hits)}")


def _device_for(backend, folder: Path) -> dict:
    """스크립트를 돌릴 기기. 켜진 기기가 여럿이면 이 앱을 켰던 기기, 그다음 이 앱과 같은 종류의 기기 하나를 고른다."""
    booted = [d for d in backend.devices() if d["booted"]]
    if len(booted) > 1 and not os.environ.get("SIMAP_DEVICE"):  # 사용자가 정해 둔 기본 기기가 먼저다
        udid = platform = None
        try:
            udid = (json.loads((folder / "launch.json").read_text(encoding="utf-8")).get("device") or {}).get("udid")
        except (OSError, ValueError):
            pass
        try:
            platform = json.loads((folder / "coords.json").read_text(encoding="utf-8")).get("platform")
        except (OSError, ValueError):
            pass
        same = [d for d in booted if d["udid"] == udid] or [d for d in booted if d.get("platform", "ios") == platform]
        if len(same) == 1:
            return same[0]
    return loopmod.resolve_device(backend, None)


def stage_run(ws, script: Path, extra: list[str], *, backend=None, on_line=None, stop=None,
              lock_udid: str | None = None) -> dict:
    """스크립트를 돌려 줄마다 기록한다. 기기를 알면 다른 실행과 겹치지 않게 잡는다."""
    lock = None
    given = [a.split("=", 1)[1] if "=" in a else (extra[i + 1] if i + 1 < len(extra) else "")
             for i, a in enumerate(extra) if a == "--udid" or a.startswith("--udid=")]
    if given:
        lock_udid = given[-1]  # 기기를 직접 정해도 그 기기를 잡는다
        if lock_udid.startswith("avd:") and backend is not None:
            # 이름으로 적은 에뮬레이터는 시리얼로 바꿔, 같은 기기를 다른 이름으로 두 번 잡지 않게 한다
            lock_udid = loopmod.resolve_device(backend, lock_udid[4:])["udid"]
            extra = [*extra, "--udid", lock_udid]
    elif backend is not None:
        lock_udid = _device_for(backend, script.parent)["udid"]
        extra = ["--udid", lock_udid, *extra]
    if lock_udid:
        lock = loopmod.DeviceLock(lock_udid, f"{script.stem} 스크립트")
        lock.acquire()
    runs = script.parent / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    log = runs / f"{script.stem}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    pid_file = runs / f".{script.stem}.pid"
    started = time.time()
    lines: list[str] = []
    try:
        with log.open("w", encoding="utf-8") as f:
            proc = subprocess.Popen([sys.executable, "-u", script.name, *extra], cwd=script.parent,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env=dict(os.environ, **({"SIMAP_UDID": lock_udid, "SIMAP_PLATFORM": platform_of(lock_udid)} if lock_udid else {})))
            if stop is not None:
                stop["proc"] = proc
            pid_file.write_text(str(proc.pid), encoding="utf-8")

            def drain():
                for line in proc.stdout:
                    f.write(line)
                    f.flush()
                    lines.append(line.rstrip("\n"))
                    if on_line:
                        on_line(lines[-1])

            try:
                drain()
                code = proc.wait()
            except KeyboardInterrupt:
                # 스크립트는 멈춤 신호가 겹쳐 와도 한 번만 받으니 바로 보낸다. 끝 줄까지 마저 읽는다
                proc.send_signal(signal.SIGINT)
                drain()
                code = proc.wait()
    finally:
        pid_file.unlink(missing_ok=True)
        if lock is not None:
            lock.release()
    if code == -2:
        code = 130
    status, text = EXIT_TEXT.get(code, ("failed", f"종료 코드 {code}"))
    counts = next((m for m in (re.search(r"(\d+)회 가운데 성공 (\d+), 실패 (\d+)", x) for x in reversed(lines)) if m), None)
    n, good, bad = (int(v) for v in counts.groups()) if counts else (None, None, None)
    return {"script": str(script), "name": script.stem, "log": str(log), "exit_code": code, "status": status,
            "iterations": n, "passed": good, "failed": bad,
            "status_text": text, "seconds": round(time.time() - started, 1),
            "last": next((x for x in reversed(lines) if x.strip()), ""), "tail": lines[-15:],
            "shots": str(script.parent / "shots")}


def busy() -> list[str]:
    """지금 기기를 잡고 있는 실행들의 이름(탐색, 루프, 스크립트)."""
    out = []
    for p in loopmod.LOCKS_DIR.glob("*.lock"):
        try:
            info = json.loads(p.read_text(encoding="utf-8"))
            os.kill(int(info["pid"]), 0)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out.append(str(info.get("owner") or "다른 실행"))
    return out


def running(ws, app: str | None = None) -> list[dict]:
    """지금 돌고 있는 스크립트들 [{name, app, pid}]."""
    out = []
    for p in auto_root(ws).glob("*/runs/.*.pid"):
        try:
            pid = int(p.read_text(encoding="utf-8"))
            os.kill(pid, 0)
        except (OSError, ValueError):
            continue
        if not app or p.parent.parent.name == app:
            out.append({"name": p.name[1:-len(".pid")], "app": p.parent.parent.name, "pid": pid})
    return out


def stop_script(ws, name: str | None, app: str | None) -> list[dict]:
    """도는 스크립트에 멈춤 신호를 보낸다. 지금 하던 누르기까지만 하고 끝 줄을 남기고 멈춘다."""
    found = [r for r in running(ws, app) if not name or r["name"] == name]
    if not found:
        raise SimapError("돌고 있는 스크립트가 없습니다" if not name else f"'{name}' 스크립트는 돌고 있지 않습니다")
    for r in found:
        os.kill(r["pid"], signal.SIGINT)
    return found


# 상태 -----------------------------------------------------------------------

def status(ws, app: str) -> dict:
    from . import explore

    out = workdir(ws, app)
    map_file = explore.map_dir(ws, app) / "map.json"
    scripts = sorted(p.stem for p in out.glob("*.py") if (out / f"{p.stem}.trace.json").exists())
    flows = []
    for name in ws.flow_names():
        try:
            if ws.load_flow(name).app == app:
                flows.append(name)
        except SimapError:
            continue
    runs = sorted((out / "runs").glob("*.log")) if (out / "runs").exists() else []
    have = {
        "launch": (out / "launch.json").exists() or map_file.exists(), "capture": map_file.exists(),
        "locate": (out / "coords.json").exists(), "coords": (out / "coords.py").exists(),
        "pages": (out / "pages.py").exists(), "automate": bool(flows), "script": bool(scripts), "run": bool(runs),
    }
    stale = []
    if have["capture"] and have["locate"] and map_file.stat().st_mtime > (out / "coords.json").stat().st_mtime:
        stale.append("locate")
    if have["locate"] and have["coords"] and (out / "coords.json").stat().st_mtime > (out / "coords.py").stat().st_mtime:
        stale.append("coords")
    if have["locate"] and have["pages"] and (out / "coords.json").stat().st_mtime > (out / "pages.py").stat().st_mtime:
        stale.append("pages")
    hints = {
        "launch": f"simap auto launch --app {app}", "capture": f"simap auto capture --app {app} --yes",
        "locate": f"simap auto locate --app {app}", "coords": f"simap auto coords --app {app}",
        "pages": f"simap auto pages --app {app}",
        "automate": f"simap ui (화면에서 순서 짜기) 또는 simap map flow 화면 이름 --app {app}",
        "script": "simap auto script 플로우이름 --times N", "run": "simap auto run 스크립트이름",
    }
    stages = [{"n": i, "stage": key, "title": title, "done": have[key], "stale": key in stale, "how": hints[key]}
              for i, (key, title, _) in enumerate(STAGES, 1)]
    # 켜기 기록은 뒤 단계가 읽지 않는다. 지도가 이미 있으면 다시 켜라고 하지 않는다
    todo = next((s for s in stages if (not s["done"] or s["stale"]) and not (s["stage"] == "launch" and have["capture"])), None)
    return {"app": app, "dir": str(out), "stages": stages, "next": todo["how"] if todo else None,
            "flows": flows, "scripts": scripts, "running": running(ws, app), "busy": busy(),
            "runs": [str(p) for p in runs[-5:]]}


# 명령 -----------------------------------------------------------------------

def cmd_auto(args, ws, backend):
    from .cli import _progress_out, _result, cmd_explore

    action = args.action
    if action == "launch":
        doc = stage_launch(ws, backend, args.app, args.device)
        _result(**doc)
        print(f"{doc['device']['name']}에서 {args.app}을(를) 켰습니다. 화면 {doc['size'][0]:g} × {doc['size'][1]:g} pt, "
              f"요소 {doc['elements']}개")
        return 0
    if action == "capture":
        from . import explore

        map_file = explore.map_dir(ws, args.app) / "map.json"
        before = map_file.stat().st_mtime_ns if map_file.exists() else None
        code = cmd_explore(args, ws, backend)
        return code
    if action == "script":
        info = stage_script(ws, backend, args)
        _result(**info)
        print(f"만들었습니다: {info['script']} (스텝 {info['steps']}개, 좌표 {info['points']}개)")
        print(f"돌리기: simap auto run {info['name']}   또는   python3 {info['script']}")
        return 0
    if action == "run":
        show = None if _progress_out() is not sys.stdout else (lambda line: print(line, flush=True))
        info = stage_run(ws, find_script(ws, args.name, args.app), args.extra or [], backend=backend, on_line=show)
        _result(**info)
        print(f"{info['status_text']} · 기록: {info['log']}")
        return info["exit_code"] if info["exit_code"] in (0, 3, 130) else 1
    if action == "stop":
        stopped = stop_script(ws, args.name, args.app)
        _result(stopped=stopped)
        print("멈추라고 했습니다: " + ", ".join(r["name"] for r in stopped))
        return 0

    app = pick_app(ws, args.app)
    if action == "status":
        info = status(ws, app)
        _result(**info)
        print(f"{app} · {info['dir']}")
        for s in info["stages"]:
            mark = "다시" if s["stale"] else ("완료" if s["done"] else "아직")
            print(f"  {s['n']}. {s['title']:<8} {mark}" + ("" if s["done"] and not s["stale"] else f"   → {s['how']}"))
        if info["scripts"]:
            print(f"스크립트: {', '.join(info['scripts'])}")
        if info["busy"]:
            print(f"지금 기기를 쓰는 중: {', '.join(info['busy'])} (끝난 뒤에 다음 단계를 돌리세요)")
        return 0
    if action == "locate":
        doc, path = stage_locate(ws, app)
        _result(app=app, coords=str(path), size=doc["size"], complete=doc["complete"], stats=doc["stats"],
                screens=[{"id": s["id"], "name": s["name"], "title": s["title"], "points": len(s["points"])}
                         for s in doc["screens"]])
        st = doc["stats"]
        print(f"좌표를 찾았습니다: 화면 {st['screens']}개, 좌표 {st['points']}개 (내려야 보이는 것 {st['scrolled']}개, "
              f"위험해서 누르지 않은 것 {st['danger']}개)")
        if not doc["complete"]:
            print("지도가 도중에 끝난 것이라 빠진 화면이 있을 수 있습니다 (simap map show --brief)")
        print(path)
        return 0
    if action == "coords":
        path = stage_coords(ws, app)
        _result(app=app, coords_py=str(path))
        print(f"만들었습니다: {path}")
        return 0
    if action == "pages":
        pages, runtime = stage_pages(ws, app)
        _result(app=app, pages_py=str(pages), runtime=str(runtime))
        print(f"만들었습니다: {pages}, {runtime}")
        print("쓰는 법: 그 폴더에서 `from pages import *`")
        return 0
    if action == "all":
        from . import explore

        stage_launch(ws, backend, app, args.device)
        map_file = explore.map_dir(ws, app) / "map.json"
        before = map_file.stat().st_mtime_ns if map_file.exists() else None
        cmd_explore(args, ws, backend)
        if (map_file.stat().st_mtime_ns if map_file.exists() else None) == before:
            raise SimapError("화면을 찍지 않아서 여기서 멈춥니다. 좌표 코드는 만들지 않았습니다")
        doc, path = stage_locate(ws, app)
        coords = stage_coords(ws, app)
        pages, runtime = stage_pages(ws, app)
        _result(app=app, dir=str(workdir(ws, app)), coords=str(path), coords_py=str(coords), pages_py=str(pages),
                runtime=str(runtime), stats=doc["stats"], complete=doc["complete"])
        print(f"\n좌표 코드를 만들었습니다: {workdir(ws, app)}")
        print(f"  화면 {doc['stats']['screens']}개, 좌표 {doc['stats']['points']}개 → coords.py, pages.py")
        print("다음: simap ui에서 순서를 짜고, simap auto script 플로우이름 --times N")
        return 0
    raise SimapError(f"알 수 없는 동작: {action}")


def add_parser(add, add_explore_options, add_rule_options):
    sp = add("auto", cmd_auto, "앱을 좌표 코드로 자동화: 켜기 → 화면 찍기 → 좌표 → 코드 → 스크립트 → 되풀이")
    sp.epilog = ("6단계(순서 짜기)는 명령이 따로 없습니다. simap ui의 화면에서 누르며 만들거나, 플로우 파일을 써서 "
                 "simap flow add로 저장합니다.")
    sub = sp.add_subparsers(dest="action", metavar="단계", required=True)

    def stage(name, text, app_required=False):
        p = sub.add_parser(name, help=text, description=text)
        if app_required:
            p.add_argument("--app", required=True, metavar="번들ID")
        else:
            p.add_argument("--app", metavar="번들ID", help="작업 폴더에 앱이 하나뿐이면 생략")
        return p

    stage("launch", "1. 앱을 켠다 → launch.json", app_required=True).add_argument("--device", metavar="기기")
    add_explore_options(stage("capture", "2. 앱을 돌아다니며 화면을 찍는다 → 화면 지도 (버튼을 실제로 누름)", app_required=True))
    stage("locate", "3. 찍은 화면에서 버튼의 자리와 좌표를 찾는다 → coords.json")
    stage("coords", "4. 좌표를 파이썬 값으로 적는다 → coords.py")
    stage("pages", "5. 화면별 버튼과 화면 사이의 길을 코드로 적는다 → pages.py")
    p = stage("script", "7. 플로우를 한 번 돌려 좌표를 재고, 되풀이 조건과 함께 파이썬 스크립트로 적는다 → 이름.py")
    p.add_argument("flow", metavar="플로우이름")
    p.add_argument("--loop", metavar="루프이름", help="이 루프의 되풀이 조건을 그대로 쓴다")
    p.add_argument("--name", metavar="이름", help="스크립트 이름 (기본: 플로우 이름)")
    p.add_argument("--reuse", action="store_true", help="다시 돌리지 않고 지난번에 잰 좌표(이름.trace.json)로 조건만 바꿔 다시 적음")
    add_rule_options(p, schedulable=False)
    p = stage("run", "8. 스크립트를 끝나는 조건까지 돌린다")
    p.add_argument("name", metavar="스크립트", help="스크립트 이름이나 .py 경로")
    p.add_argument("extra", nargs="*", metavar="옵션", help="스크립트에 넘길 옵션 (-- 뒤에. 예: -- --times 3)")
    p = stage("stop", "돌고 있는 스크립트를 멈춘다")
    p.add_argument("name", nargs="?", metavar="스크립트", help="생략하면 돌고 있는 것 모두")
    stage("status", "어느 단계까지 했는지와 다음 할 일")
    add_explore_options(stage("all", "1~5단계를 차례로 (버튼을 실제로 누름)", app_required=True))
