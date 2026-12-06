"""Shared pytest fixtures for atlas-risco-br offline test suite."""

from __future__ import annotations

from pathlib import Path

import pytest

from atlas_risco.engine import AtlasEngine


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cache_dir = tmp_path / "live_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ATLAS_RISCO_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("ATLAS_RISCO_OFFLINE", "1")


@pytest.fixture(scope="session")
def pilot_data_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "pilot"


@pytest.fixture(scope="session")
def engine(pilot_data_dir: Path) -> AtlasEngine:
    return AtlasEngine(data_dir=pilot_data_dir)
