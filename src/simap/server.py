"""로컬 웹 화면의 서버. 이 컴퓨터(127.0.0.1)에서만 접속할 수 있다."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import webbrowser
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import auto_cli, explore, flow as flowmod, loops as loopmod, schedule, selectors as sel
from .errors import SimapError
from .loops import ACTIVE, Loop, Workspace
from .runner import Runner


class App:
    def __init__(self, ws: Workspace, backend):
        self.ws = ws
        self.backend = backend
        self.udid: str | None = None
        self.input_lock = threading.Lock()  # 시뮬레이터 조작은 한 번에 하나씩
        self.scheduler_on = False
        self._scheduler_stop = threading.Event()
        self.exploring: dict | None = None  # 진행 중이거나 방금 끝난 화면 탐색
        self.auto_job: dict | None = None  # 진행 중이거나 방금 끝난 좌표 스크립트 실행

    def start_scheduler(self, interval: float = 5.0) -> None:
        """예약된 루프를 이 서버가 켜져 있는 동안 때맞춰 시작한다."""
        if self.scheduler_on:
            return
        self.scheduler_on = True
        threading.Thread(
            target=schedule.run_forever, args=(self.ws, self.backend, self._scheduler_stop),
            kwargs={"interval": interval, "default_device": lambda: self.udid}, daemon=True,
        ).start()

    def stop_scheduler(self) -> None:
        self._scheduler_stop.set()
        self.scheduler_on = False

    # 기기
    def device(self) -> dict:
        devices = self.backend.devices()
        if self.udid:
            for d in devices:
                if d["udid"] == self.udid and d["booted"]:
                    return d
            self.udid = None
        device = loopmod.resolve_device(self.backend, None)
        self.udid = device["udid"]
        return device

    def apps(self) -> list[dict]:
        """고를 수 있는 앱. 브라우저는 설치된 앱이 없으니, 지금 열린 주소와 플로우·지도에 적힌 주소를 준다."""
        device = self.device()
        found = [a for a in self.backend.apps(device["udid"]) if a["user"]]
        if device.get("platform") == "web":
            def key(url):  # 프로토콜이나 맨 끝의 /만 다른 주소는 같은 것으로 본다
                try:
                    return explore.app_key(url)
                except SimapError:
                    return url

            known = {key(a["bundle"]) for a in found}
            urls = [m.get("app") for m in explore.list_maps(self.ws)]
            for name in self.ws.flow_names():
                try:
                    urls.append(self.ws.load_flow(name).app)
                except SimapError:
                    continue
            for url in urls:
                if url and ("/" in url or ":" in url) and key(url) not in known:
                    known.add(key(url))
                    found.append({"bundle": url, "name": url, "user": True})
        return found

    def busy_with(self, udid: str) -> str | None:
        holder = loopmod.DeviceLock(udid, "").holder()
        return holder.get("owner") if holder else None

    # 조회
    def state(self) -> dict:
        devices = self.backend.devices()
        booted = [d for d in devices if d["booted"]]
        if self.udid not in [d["udid"] for d in booted]:
            want = os.environ.get("SIMAP_DEVICE")  # 여러 대가 켜져 있을 때 처음 보여 줄 기기
            first = [d for d in booted if want in (d["udid"], d["name"])] if want else []
            self.udid = booted[0]["udid"] if len(booted) == 1 else first[0]["udid"] if len(first) == 1 else None
        flows = []
        for name in self.ws.flow_names():
            try:
                f = self.ws.load_flow(name)
                flows.append({"name": name, "steps": len(f.steps), "app": f.app})
            except SimapError as e:
                flows.append({"name": name, "error": str(e)})
        loops, loops_error = [], None
        sched_states = schedule.load_state(self.ws)
        try:
            for loop in self.ws.loops().values():
                item = loop.to_dict()
                if loop.until:
                    item["until_text"] = flowmod.condition_label(loop.until)
                item["run"] = self.ws.latest_run(loop.name)
                item.update(schedule.info(self.ws, loop, sched_states))
                loops.append(item)
        except SimapError as e:
            loops_error = str(e)
        return {
            "workspace": str(self.ws.root),
            "devices": sorted(devices, key=lambda d: (not d["booted"], d["os"], d["name"])),
            "device": self.udid,
            "busy": self.busy_with(self.udid) if self.udid else None,
            "flows": flows,
            "loops": loops,
            "loops_error": loops_error,
            "orphan_runs": self.ws.orphan_runs(),
            "scheduler": self.scheduler_on,
            "input_locked": bool(self.udid and self._input_locks(self.udid)),
        }

    def _input_locks(self, udid: str) -> list:
        find = getattr(self.backend, "input_locks", None)
        return find(udid) if find else []

    def unlock_input(self, body: dict) -> dict:
        """AXe가 건 입력 잠금을 푼다. 사람이 기기 화면을 확인했다고 한 요청만 받는다."""
        if body.get("checked") is not True:
            raise SimapError("시뮬레이터 화면이 멀쩡한지 확인한 뒤 풀어 주세요")
        udid = self.device()["udid"]
        clear = getattr(self.backend, "clear_input_locks", None)
        return {"cleared": clear(udid) if clear else 0}

    def elements(self) -> dict:
        device = self.device()
        screen = self.backend.screen(device["udid"])
        items = []
        for el in screen.elements:
            cx, cy = el.center
            if not (0 <= cx <= screen.w and 0 <= cy <= screen.h):
                continue
            s = sel.suggest(el, screen)
            items.append({**el.to_dict(), "selector": s, "selector_text": sel.describe(s),
                          "stability": sel.stability(s)})
        return {"w": screen.w, "h": screen.h, "elements": items, "busy": self.busy_with(device["udid"])}

    def screenshot(self) -> bytes:
        device = self.device()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.png"
            self.backend.screenshot(device["udid"], str(path))
            return path.read_bytes()

    # 조작
    def act(self, body: dict) -> dict:
        step = flowmod.parse_step(body.get("step"))
        result = {"step": step, "label": flowmod.label(step)}
        if step["do"] in flowmod.TARGET_KINDS:
            result["stability"] = sel.stability(step["target"])
        if body.get("dry"):
            return result
        device = self.device()
        owner = self.busy_with(device["udid"])
        if owner:
            raise SimapError(f"'{owner}' 실행이 끝나거나 멈출 때까지는 조작할 수 없습니다")
        app = body.get("app") or None
        if step["do"] in ("launch", "terminate") and not step.get("app") and not app:
            raise SimapError("먼저 오른쪽에서 앱을 고르세요")
        with self.input_lock:
            Runner(self.backend, device["udid"]).run_step(
                step, app=app, timeout=float(body.get("timeout", 5))
            )
        return result

    def select_device(self, body: dict) -> dict:
        device = loopmod.resolve_device(self.backend, body.get("udid"))
        if not device["booted"]:
            self.backend.boot(device["udid"])
        self.udid = device["udid"]
        return {"device": self.udid}

    def install(self, body: dict) -> dict:
        device = self.device()
        bundle = self.backend.install(device["udid"], str(body.get("path", "")).strip())
        return {"bundle": bundle}

    # 플로우
    def get_flow(self, name: str) -> dict:
        return self.ws.load_flow(name).to_dict()

    def _flow_from_body(self, name: str, body: dict) -> flowmod.Flow:
        return flowmod.flow_from_dict(
            flowmod.check_name(name, "플로우 이름"),
            {"app": body.get("app") or None, "steps": body.get("steps") or [],
             "timeout": body.get("timeout", 10)},
        )

    def put_flow(self, name: str, body: dict) -> dict:
        flow = self._flow_from_body(name, body)
        if body.get("create") and name in self.ws.flow_names():
            raise SimapError(f"'{name}' 플로우가 이미 있습니다. 다른 이름을 쓰세요")
        self.ws.save_flow(flow)
        return flow.to_dict()

    def run_flow_once(self, name: str, body: dict) -> dict:
        """저장하지 않은 스텝도 그대로 1회 실행해 볼 수 있다."""
        flow = self._flow_from_body(name, body) if "steps" in body else self.ws.load_flow(name)
        loop = Loop(name="", flow=flow.name, device=self.device()["udid"], times=int(body.get("times") or 1))
        return loopmod.start(self.ws, self.backend, loop, flow=flow, background=True)

    # 루프
    def put_loop(self, name: str, body: dict) -> dict:
        doc = {k: body[k] for k in ("flow", "device", "times", "until", "max_minutes", "pause", "on_fail", "schedule")
               if body.get(k) not in (None, "")}
        loop = loopmod.loop_from_doc(name, doc)
        old_name = body.get("rename_from")
        if old_name and old_name != name:
            self.ws.get_loop(old_name)
            if name in self.ws.loops():
                raise SimapError(f"'{name}' 루프가 이미 있습니다")
            self.ws.save_loop(loop, replace=False)
            self.ws.delete_loop(old_name)
        else:
            self.ws.save_loop(loop, replace=not body.get("create"))
        return loop.to_dict()

    def copy_loop(self, name: str, body: dict) -> dict:
        src = self.ws.get_loop(name)
        new = replace(src, name=flowmod.check_name(body.get("new_name", ""), "루프 이름"))
        self.ws.save_loop(new, replace=False)
        return new.to_dict()

    def start_loop(self, name: str) -> dict:
        # 기기를 정하지 않은 루프는 화면 위에서 고른 기기에서 돈다
        return loopmod.start(self.ws, self.backend, self.ws.get_loop(name), background=True,
                             default_device=self.udid)

    def match(self, body: dict) -> dict:
        """셀렉터가 지금 화면에서 몇 개와 맞는지. 루프 조건을 정할 때 미리 보여 준다."""
        selector = sel.normalize(body.get("selector"))
        if "point" in selector:
            raise SimapError("좌표로는 조건을 만들 수 없습니다")
        screen = self.backend.screen(self.device()["udid"])
        return {"count": len(sel.find_all(screen, selector)), "visible": sel.is_visible(screen, selector),
                "text": sel.describe(selector)}

    def flow_targets(self) -> list[dict]:
        """저장된 플로우들에서 쓴 요소. 지금 화면에 없는 요소를 조건으로 고를 때 쓴다."""
        seen, out = set(), []
        for name in self.ws.flow_names():
            try:
                flow = self.ws.load_flow(name)
            except SimapError:
                continue
            for step in flow.steps:
                target = step.get("target")
                if not target or "point" in target:
                    continue
                key = json.dumps(target, sort_keys=True, ensure_ascii=False)
                if key not in seen:
                    seen.add(key)
                    out.append({"selector": target, "text": sel.describe(target), "flow": name})
        return out

    # 화면 탐색
    def maps(self) -> dict:
        job = self.exploring
        progress = {k: job[k] for k in ("app", "running", "screens", "taps", "last", "error", "started", "max_minutes")} if job else None
        return {"maps": explore.list_maps(self.ws), "exploring": progress, "warning": explore.WARNING}

    def start_explore(self, body: dict) -> dict:
        """확인을 받은 요청만 시작한다. 탐색은 버튼을 실제로 누른다."""
        if body.get("confirmed") is not True:
            raise SimapError("탐색은 앱의 버튼을 실제로 누릅니다. 경고를 확인한 뒤 시작하세요")
        if self.exploring and self.exploring["running"]:
            raise SimapError(f"이미 {self.exploring['app']}을(를) 탐색하고 있습니다")
        app_id = str(body.get("app") or "")
        out = explore.map_dir(self.ws, app_id)
        udid = self.device()["udid"]
        defaults = explore.Options()
        limits = {}
        for key, low, high in (("max_screens", 1, 200), ("max_depth", 1, 20), ("max_actions", 1, 2000),
                               ("max_minutes", 0.1, 120), ("max_scrolls", 0, 50)):
            value = body.get(key, getattr(defaults, key))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise SimapError(f"{key}는 {low}~{high} 사이의 숫자여야 합니다")
            limits[key] = value if key == "max_minutes" else int(value)
        lock = loopmod.DeviceLock(udid, f"{app_id} 화면 탐색")
        lock.acquire()
        stop = threading.Event()
        job = {"app": app_id, "running": True, "screens": 0, "taps": 0, "last": "앱을 실행하는 중", "error": None,
               "stop": stop, "started": time.time(), "max_minutes": limits["max_minutes"]}

        def on_event(event):
            if event["kind"] == "screen":
                job["screens"] += 1
                job["last"] = f"새 화면: {event['title']}"
            elif event["kind"] == "tap":
                job["taps"] += 1
                job["last"] = f"{event['screen']}에서 누름: {event['label']}"
            elif event["kind"] == "scroll":
                job["last"] = f"{event['id']} {event['title']}: 아래로 내려 보는 중"
            elif event["kind"] == "permission":
                job["last"] = f"권한 요청을 거절함: {event['text']}"

        def work():
            try:
                explore.Explorer(self.backend, udid, app_id, out, options=explore.Options(**limits),
                                 on_event=on_event, stop=stop.is_set).run()
            except Exception as e:  # 스레드가 조용히 죽지 않고 화면에 이유가 보이도록
                job["error"] = str(e) or type(e).__name__
            finally:
                lock.release()
                job["running"] = False

        self.exploring = job
        threading.Thread(target=work, daemon=True, name="simap-explore").start()
        return {"ok": True}

    def stop_explore(self) -> dict:
        if not (self.exploring and self.exploring["running"]):
            raise SimapError("진행 중인 탐색이 없습니다")
        self.exploring["stop"].set()
        self.exploring["last"] = "멈추는 중"
        return {"ok": True}

    def map_file(self, app_id: str, fname: str) -> tuple[bytes, str]:
        if "/" in fname or fname.startswith(".") or not fname.endswith(".png"):
            raise SimapError("볼 수 없는 파일입니다")
        path = explore.map_dir(self.ws, app_id) / fname
        if not path.exists():  # 탐색하는 중에는 아직 임시 폴더에 있다
            path = path.parent.with_name(path.parent.name + ".tmp") / fname
        if not path.exists():
            raise SimapError("파일이 없습니다")
        return (path.read_bytes(), "image/png")

    def map_flow(self, app_id: str, body: dict) -> dict:
        name = flowmod.check_name(str(body.get("name") or ""), "플로우 이름")
        if name in self.ws.flow_names() and not body.get("overwrite"):
            raise SimapError(f"'{name}' 플로우가 이미 있습니다. 다른 이름을 쓰세요")
        doc = explore.load_map(self.ws, app_id)
        flow = explore.flow_to(doc, explore.find_screen(doc, str(body.get("screen") or "")), name)
        self.ws.save_flow(flow)
        return {"name": name, "steps": [flowmod.label(step) for step in flow.steps]}

    def map_route(self, app_id: str, body: dict) -> dict:
        """지도에서 고른 버튼 순서를 플로우로 만든다. save가 없으면 만들어 보기만 한다."""
        doc = explore.load_map(self.ws, app_id)
        name = flowmod.check_name(str(body.get("name") or ""), "플로우 이름") if body.get("save") else "미리 보기"
        flow, warnings = explore.flow_from_route(doc, body.get("blocks"), name)
        out = {"name": name, "steps": [flowmod.label(step) for step in flow.steps], "warnings": warnings,
               "saved": False}
        if body.get("save"):
            if name in self.ws.flow_names() and not body.get("overwrite"):
                raise SimapError(f"'{name}' 플로우가 이미 있습니다. 다른 이름을 쓰세요")
            self.ws.save_flow(flow)
            out["saved"] = True
        return out

    # 좌표 코드 (simap auto)
    def auto_apps(self) -> list[str]:
        known = {m["app"] for m in explore.list_maps(self.ws)}
        root = auto_cli.auto_root(self.ws)
        return sorted(known | {p.name for p in root.glob("*") if p.is_dir()})

    def auto_state(self, app_id: str | None) -> dict:
        apps = self.auto_apps()
        job = self.auto_job
        run = {k: job[k] for k in ("app", "name", "running", "lines", "result", "error")} if job else None
        if not app_id:
            app_id = (job or {}).get("app") if job and job["running"] else (apps[0] if apps else None)
        if not app_id:
            return {"apps": apps, "app": None, "run": run}
        info = auto_cli.status(self.ws, app_id)
        out = auto_cli.workdir(self.ws, app_id)
        coords = None
        if (out / "coords.json").exists():
            doc = json.loads((out / "coords.json").read_text(encoding="utf-8"))
            coords = {"size": doc["size"], "stats": doc["stats"], "complete": doc["complete"], "screens": doc["screens"]}
        scripts = []
        for name in info["scripts"]:
            trace = out / f"{name}.trace.json"
            rule = json.loads(trace.read_text(encoding="utf-8")).get("loop") if trace.exists() else None
            if rule and rule.get("until"):
                rule["until_text"] = flowmod.condition_label(rule["until"])
            logs = sorted((out / "runs").glob(f"{name}-*.log")) if (out / "runs").exists() else []
            last = [x for x in logs[-1].read_text(encoding="utf-8").splitlines() if x.strip()][-1:] if logs else []
            scripts.append({"name": name, "loop": rule, "last": last[0] if last else None, "runs": len(logs)})
        return {"apps": apps, "app": app_id, "run": run, "coords": coords, "script_list": scripts, **info}

    def auto_code(self, body: dict) -> dict:
        """3~5단계를 한 번에. 기기를 건드리지 않는다."""
        app_id = str(body.get("app") or "")
        doc, _ = auto_cli.stage_locate(self.ws, app_id)
        auto_cli.stage_coords(self.ws, app_id)
        auto_cli.stage_pages(self.ws, app_id)
        return {"ok": True, "stats": doc["stats"]}

    def auto_file(self, app_id: str, fname: str) -> tuple[bytes, str]:
        if "/" in fname or fname.startswith(".") or not fname.endswith((".py", ".log")):
            raise SimapError("볼 수 없는 파일입니다")
        out = auto_cli.workdir(self.ws, app_id)
        path = out / "runs" / fname if fname.endswith(".log") else out / fname
        if not path.exists():
            raise SimapError("파일이 없습니다")
        return (path.read_bytes(), "text/plain; charset=utf-8")

    def auto_script(self, body: dict) -> dict:
        """플로우를 한 번 돌려 좌표를 재고 스크립트를 만든다."""
        flow = self.ws.load_flow(str(body.get("flow") or ""))
        doc: dict = {"flow": flow.name}
        for key, low, high in (("times", 1, 100000), ("max_minutes", 0.1, 1440), ("pause", 0, 3600)):
            value = body.get(key)
            if value in (None, ""):
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise SimapError(f"{key}는 {low}~{high} 사이의 숫자여야 합니다")
            doc[key] = int(value) if key == "times" else value
        if body.get("until"):
            doc["until"] = body["until"]
        if body.get("keep_going"):
            doc["on_fail"] = "continue"
        if "times" not in doc and "max_minutes" not in doc and "until" not in doc:
            raise SimapError("끝나는 조건이 없습니다. 횟수, 시간, 화면 조건 가운데 하나는 정하세요")
        loop = loopmod.loop_from_doc("스크립트", doc)
        return auto_cli.make_script(self.ws, self.backend, flow, loop, name=str(body.get("name") or "") or None,
                                    device_spec=self.device()["udid"])

    def auto_run(self, body: dict) -> dict:
        if self.auto_job and self.auto_job["running"]:
            raise SimapError(f"이미 {self.auto_job['name']} 스크립트가 돌고 있습니다")
        app_id = str(body.get("app") or "")
        script = auto_cli.find_script(self.ws, str(body.get("name") or ""), app_id)
        udid = self.device()["udid"]
        holder = self.busy_with(udid)
        if holder:
            raise SimapError(f"기기가 다른 실행에 쓰이고 있습니다: {holder}")
        job = {"app": app_id, "name": script.stem, "running": True, "lines": [], "result": None, "error": None, "stop": {}}

        def work():
            try:
                job["result"] = auto_cli.stage_run(self.ws, script, ["--udid", udid], on_line=job["lines"].append,
                                                   stop=job["stop"], lock_udid=udid)
            except Exception as e:  # 스레드가 조용히 죽지 않고 화면에 이유가 보이도록
                job["error"] = str(e) or type(e).__name__
            finally:
                job["running"] = False

        self.auto_job = job
        threading.Thread(target=work, daemon=True, name="simap-auto-run").start()
        return {"ok": True}

    def auto_stop(self) -> dict:
        job = self.auto_job
        if not (job and job["running"] and job["stop"].get("proc")):
            raise SimapError("돌고 있는 스크립트가 없습니다")
        job["stop"]["proc"].send_signal(2)
        return {"ok": True}

    def stop_run(self, run_id: str, body: dict) -> dict:
        loopmod.request_stop(self.ws, run_id, body.get("mode", "after"))
        return self.ws.read_run(run_id)

    def run_detail(self, run_id: str, after: int) -> dict:
        return {"state": self.ws.read_run(run_id), "events": self.ws.events(run_id, after)}


def make_handler(app: App, port: int):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    index = resources.files("simap").joinpath("web/index.html")

    class Handler(BaseHTTPRequestHandler):
        server_version = "simap"

        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, code: int = 200) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 2_000_000:
                raise SimapError("요청이 너무 큽니다")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw or b"{}")
            except ValueError as e:
                raise SimapError("요청을 읽을 수 없습니다") from e
            if not isinstance(data, dict):
                raise SimapError("요청을 읽을 수 없습니다")
            return data

        def _route(self, method: str) -> None:
            # 다른 사이트가 이 서버로 요청을 보내 시뮬레이터를 조작하지 못하게 한다
            if self.headers.get("Host") not in hosts:
                return self._json({"error": "허용되지 않은 주소입니다"}, 403)
            if method != "GET" and self.headers.get("X-Simap") != "1":
                return self._json({"error": "허용되지 않은 요청입니다"}, 403)
            url = urlparse(self.path)
            parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
            query = parse_qs(url.query)
            try:
                if method == "GET" and not parts:
                    return self._send(200, index.read_bytes(), "text/html; charset=utf-8")
                if parts == ["favicon.ico"]:
                    return self._send(204, b"", "image/x-icon")
                if not parts or parts[0] != "api":
                    return self._json({"error": "없는 주소입니다"}, 404)
                result = self._api(method, parts[1:], query)
                if isinstance(result, tuple):
                    return self._send(200, result[0], result[1])
                return self._json(result if result is not None else {"ok": True})
            except SimapError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # 서버가 죽지 않고 화면에 오류를 보여 주도록
                return self._json({"error": f"예상하지 못한 오류: {type(e).__name__}: {e}"}, 500)

        def _api(self, method: str, p: list[str], query: dict):
            m = (method, *p[:1])
            if m == ("GET", "state"):
                return app.state()
            if m == ("GET", "elements"):
                return app.elements()
            if m == ("GET", "screen.png"):
                return (app.screenshot(), "image/png")
            if m == ("GET", "apps"):
                return {"apps": app.apps()}
            if m == ("POST", "act"):
                return app.act(self._body())
            if m == ("POST", "match"):
                return app.match(self._body())
            if m == ("GET", "targets"):
                return {"targets": app.flow_targets()}
            if m == ("POST", "device"):
                return app.select_device(self._body())
            if (method, *p) == ("POST", "input", "unlock"):
                return app.unlock_input(self._body())
            if m == ("POST", "install"):
                return app.install(self._body())
            if m == ("GET", "maps") and len(p) == 1:
                return app.maps()
            if m == ("GET", "maps") and len(p) == 3:
                return app.map_file(p[1], p[2])
            if m == ("POST", "maps") and len(p) == 3 and p[2] == "flow":
                return app.map_flow(p[1], self._body())
            if m == ("POST", "maps") and len(p) == 3 and p[2] == "route":
                return app.map_route(p[1], self._body())
            if (method, *p) == ("POST", "explore"):
                return app.start_explore(self._body())
            if (method, *p) == ("POST", "explore", "stop"):
                return app.stop_explore()
            if p[:1] == ["auto"]:
                if method == "GET" and len(p) == 1:
                    return app.auto_state(query.get("app", [None])[0])
                if method == "GET" and len(p) == 4 and p[1] == "file":
                    return app.auto_file(p[2], p[3])
                if method == "POST" and p[1:] == ["code"]:
                    return app.auto_code(self._body())
                if method == "POST" and p[1:] == ["script"]:
                    return app.auto_script(self._body())
                if method == "POST" and p[1:] == ["run"]:
                    return app.auto_run(self._body())
                if method == "POST" and p[1:] == ["run", "stop"]:
                    return app.auto_stop()
            if p[:1] == ["flows"] and len(p) >= 2:
                name = p[1]
                if method == "GET" and len(p) == 2:
                    return app.get_flow(name)
                if method == "PUT" and len(p) == 2:
                    return app.put_flow(name, self._body())
                if method == "DELETE" and len(p) == 2:
                    return app.ws.delete_flow(name)
                if method == "POST" and p[2:] == ["run"]:
                    return app.run_flow_once(name, self._body())
            if p[:1] == ["loops"] and len(p) >= 2:
                name = p[1]
                if method == "PUT" and len(p) == 2:
                    return app.put_loop(name, self._body())
                if method == "DELETE" and len(p) == 2:
                    return app.ws.delete_loop(name)
                if method == "POST" and p[2:] == ["copy"]:
                    return app.copy_loop(name, self._body())
                if method == "POST" and p[2:] == ["start"]:
                    return app.start_loop(name)
                if method == "GET" and p[2:] == ["runs"]:
                    return {"runs": app.ws.runs(name, limit=10)}
            if p[:1] == ["runs"] and len(p) >= 2:
                run_id = p[1]
                if method == "GET" and len(p) == 2:
                    after = query.get("after", ["0"])[0]
                    if not after.isdigit():
                        raise SimapError("after는 0 이상의 정수여야 합니다")
                    return app.run_detail(run_id, int(after))
                if method == "POST" and p[2:] == ["stop"]:
                    return app.stop_run(run_id, self._body())
                if method == "GET" and len(p) == 4 and p[2] == "file":
                    fname = p[3]
                    kinds = {".png": "image/png", ".json": "application/json; charset=utf-8"}
                    suffix = "." + fname.rsplit(".", 1)[-1]
                    if "/" in fname or fname.startswith(".") or suffix not in kinds:
                        raise SimapError("볼 수 없는 파일입니다")
                    if suffix == ".json" and not fname.startswith("fail-"):
                        raise SimapError("볼 수 없는 파일입니다")
                    path = app.ws.run_dir(run_id) / fname
                    if not path.exists():
                        raise SimapError("파일이 없습니다")
                    return (path.read_bytes(), kinds[suffix])
            raise SimapError("없는 주소입니다")

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

        def do_DELETE(self):
            self._route("DELETE")

    return Handler


def make_server(ws: Workspace, backend, port: int = 8765, *, scheduler: bool = False) -> ThreadingHTTPServer:
    app = App(ws, backend)
    if scheduler:
        app.start_scheduler()
    last_error = None
    for candidate in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), make_handler(app, candidate))
            server.daemon_threads = True
            return server
        except OSError as e:
            last_error = e
    raise SimapError(f"{port}번부터 20개 포트가 모두 사용 중입니다: {last_error}")


def serve(ws: Workspace, backend, *, port: int = 8765, open_browser: bool = True) -> int:
    server = make_server(ws, backend, port, scheduler=True)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"simap 화면: {url}")
    print(f"작업 폴더: {ws.root}")
    print("끝내려면 Ctrl-C. 백그라운드로 시작한 루프는 이 화면을 닫아도 계속 돕니다.")
    print("예약한 루프는 이 서버가 켜져 있는 동안 때맞춰 시작됩니다.")
    if open_browser:
        threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
        active = [r for r in ws.runs(limit=20) if r["status"] in ACTIVE]
        if active:
            names = ", ".join(r["loop"] or r["flow"] for r in active)
            print(f"아직 도는 실행: {names}. 멈추려면 `simap stop 이름`")
    finally:
        server.server_close()
    return 0
