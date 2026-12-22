"""테스트 공용 픽스처."""

from __future__ import annotations

import pytest
from fakes import FAST, UDID, CounterApp, FakeBackend, make_el  # noqa: F401

from simap import loops as loopmod


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """임시 작업 폴더. 기기 잠금 파일도 임시 폴더에 두어 실제 ~/.simap을 건드리지 않는다."""
    monkeypatch.setattr(loopmod, "LOCKS_DIR", tmp_path / "locks")
    return loopmod.Workspace(tmp_path / "work")


@pytest.fixture
def counter():
    return CounterApp()
