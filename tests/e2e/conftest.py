"""실제 시뮬레이터로 도는 E2E 테스트의 공용 준비.

기본 테스트 실행에서는 건너뛴다. 돌리려면:
    ./demo/build.sh
    SIMAP_E2E=1 uv run pytest tests/e2e -v
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from simap.backend import AxeBackend, find_axe

from simhelp import BUNDLE, DEMO_APP, SHOTS, Cli


def pytest_collection_modifyitems(config, items):
    if os.environ.get("SIMAP_E2E") == "1":
        return
    skip = pytest.mark.skip(reason="실제 시뮬레이터가 필요합니다. SIMAP_E2E=1로 실행하세요")
    for item in items:
        if "e2e" in Path(str(item.fspath)).parts:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def backend():
    if not find_axe():
        pytest.skip("AXe가 없습니다. `simap setup`을 먼저 실행하세요")
    return AxeBackend()


@pytest.fixture(scope="session")
def udid(backend):
    booted = [d for d in backend.devices() if d["booted"]]
    if len(booted) != 1:
        pytest.skip(f"켜진 시뮬레이터가 정확히 1대여야 합니다 (지금 {len(booted)}대)")
    if not DEMO_APP.exists():
        pytest.skip("데모 앱이 없습니다. ./demo/build.sh를 먼저 실행하세요")
    return booted[0]["udid"]


@pytest.fixture
def cli(tmp_path, udid):
    yield Cli(tmp_path)
    # 테스트가 도중에 실패해도 백그라운드 실행이 남아 다음 시나리오의 기기를 붙잡지 않게 한다
    import json
    import time

    runs = tmp_path / ".simap" / "runs"
    left = []
    for state_file in runs.glob("*/state.json") if runs.exists() else []:
        if json.loads(state_file.read_text(encoding="utf-8")).get("status") in ("starting", "running", "stopping"):
            (state_file.parent / "stop").write_text("now", encoding="utf-8")
            left.append(state_file)
    end = time.monotonic() + 15
    while left and time.monotonic() < end:
        left = [f for f in left if json.loads(f.read_text(encoding="utf-8")).get("status") in ("starting", "running", "stopping")]
        time.sleep(0.3)


@pytest.fixture
def fresh_app(backend, udid):
    """데모 앱을 새로 띄워 횟수 0인 카운터 화면에서 시작한다."""
    backend.launch(udid, BUNDLE)
    import time

    time.sleep(1.5)
    return udid


@pytest.fixture(scope="session")
def shoot(backend, udid):
    """보고서에 넣을 시뮬레이터 화면을 저장한다."""
    SHOTS.mkdir(parents=True, exist_ok=True)

    def take(name: str) -> Path:
        path = SHOTS / f"{name}.png"
        backend.screenshot(udid, str(path))
        return path

    return take
