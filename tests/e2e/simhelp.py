"""E2E 테스트가 함께 쓰는 상수와 도우미."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO_APP = ROOT / "demo" / "build" / "SimapDemo.app"
BUNDLE = "dev.simap.demo"
ROUTE_APP = ROOT / "demo" / "build" / "SimapRoutes.app"
ROUTE_BUNDLE = "dev.simap.routes"
SHOTS = Path(os.environ.get("SIMAP_E2E_SHOTS") or ROOT / "docs" / "report" / "img")


class Cli:
    """작업 폴더를 고정해 simap 명령을 실행한다."""

    def __init__(self, workdir: Path):
        self.dir = workdir

    def __call__(self, *args: str, timeout: float = 180) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "simap", "--dir", str(self.dir), *args],
            capture_output=True, text=True, timeout=timeout,
        )

    def flow(self, name: str, steps_yaml: str, app: str | None = BUNDLE) -> None:
        d = self.dir / "flows"
        d.mkdir(parents=True, exist_ok=True)
        head = f"app: {app}\n" if app else ""
        (d / f"{name}.yaml").write_text(head + "steps:\n" + steps_yaml, encoding="utf-8")

    def latest_run(self, loop: str | None = None) -> dict:
        runs = sorted((self.dir / ".simap" / "runs").iterdir(), reverse=True)
        for r in runs:
            state = json.loads((r / "state.json").read_text(encoding="utf-8"))
            if loop is None or state.get("loop") == loop:
                state["dir"] = r
                return state
        raise AssertionError("실행 기록이 없습니다")


def label_of(backend, udid, element_id: str) -> str | None:
    for el in backend.screen(udid).elements:
        if el.id == element_id:
            return el.label if el.label is not None else el.value
    return None
