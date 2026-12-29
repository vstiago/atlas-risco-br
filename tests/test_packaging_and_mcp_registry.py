"""Tests for static UF manifest count, national-core bootstrap, PyPI sizing, and MCP Registry alignment."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import pytest

import atlas_risco
from atlas_risco.engine import AtlasEngine
from atlas_risco.snapshots import install_national_core_zip


def test_web_bootstrap_reads_uf_count_from_web_manifest(
    pilot_data_dir: Path, tmp_path: Path
) -> None:
    empty_states = tmp_path / "empty_states"
    empty_states.mkdir()
    web_dir = tmp_path / "web_national"
    web_dir.mkdir()
    (web_dir / "atlas_risco_br.pmtiles").write_bytes(b"PMTiles\x03")
    (web_dir / "web_manifest.json").write_text(
        json.dumps({"installed_uf_count": 27, "installed_ufs": ["SC", "RJ"]}),
        encoding="utf-8",
    )

    eng = AtlasEngine(data_dir=pilot_data_dir, states_dir=empty_states)
    boot = eng.get_web_bootstrap(web_pack_dir=web_dir, static_export=True, has_live_national=True)
    assert boot["has_pmtiles"] is True
    assert boot["installed_uf_count"] == 27


def test_national_core_zip_install_and_auto_bootstrap(
    pilot_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Build synthetic national-core.zip using real pilot national Parquets
    src_muni = pilot_data_dir / "municipalities_br.parquet"
    src_s2id = pilot_data_dir / "s2id_history_br.parquet"

    def _sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    manifest = {
        "snapshot_tag": "data-vtest",
        "files": {
            "municipalities_br.parquet": {"sha256": _sha(src_muni)},
            "s2id_history_br.parquet": {"sha256": _sha(src_s2id)},
            # Pilot-only file listed in manifest must not fail partial national-core verification
            "hazard_polygons_pilot.parquet": {"sha256": "0" * 64},
        },
    }
    zip_path = tmp_path / "national-core.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(src_muni, arcname="municipalities_br.parquet")
        zf.write(src_s2id, arcname="s2id_history_br.parquet")
        zf.writestr("manifest.json", json.dumps(manifest))

    # 1. Direct zip install succeeds and preserves integrity
    direct_dir = tmp_path / "direct_core"
    inst = install_national_core_zip(zip_path, direct_dir)
    assert inst["valid"] is True
    assert (direct_dir / "municipalities_br.parquet").is_file()
    assert (direct_dir / "s2id_history_br.parquet").is_file()

    # 2. Zip-slip protection
    evil_zip = tmp_path / "evil_core.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.parquet", b"bad")
    with pytest.raises(ValueError, match=r"(?i)path traversal|insegura"):
        install_national_core_zip(evil_zip, tmp_path / "evil_out")

    # 3. Auto-bootstrap runs once when online, writes zero bytes to stdout (MCP stdio safety), respects offline=True
    auto_dir = tmp_path / "auto_core"
    monkeypatch.setattr("atlas_risco.engine.resolve_data_dir", lambda _x=None: auto_dir)
    monkeypatch.delenv("ATLAS_RISCO_OFFLINE", raising=False)
    monkeypatch.delenv("ATLAS_RISCO_NO_AUTO_BOOTSTRAP", raising=False)

    calls: list[Path] = []

    def _fake_download(target_dir: Path, **_kw: Any) -> dict[str, Any]:
        calls.append(target_dir)
        return install_national_core_zip(zip_path, target_dir)

    monkeypatch.setattr("atlas_risco.engine.download_national_core", _fake_download)

    empty_states = tmp_path / "empty_states"
    empty_states.mkdir()
    monkeypatch.setenv("ATLAS_RISCO_STATES_DIR", str(empty_states))
    eng = AtlasEngine(states_dir=empty_states)
    assert eng._explicit_data_dir is False

    # Offline guard must prevent bootstrap download
    eng._ensure_base_data(offline=True)
    assert calls == []

    # First online resolution triggers bootstrap and keeps stdout completely clean
    capsys.readouterr()
    prof = eng.get_municipality_risk_profile(3303906)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "national-core.zip" in captured.err
    assert len(calls) == 1
    assert prof.code_muni == 3303906
    # Since pilot hazard polygons were not installed, pilot city should report municipal_only
    assert prof.coverage_source == "municipal_only"
    assert "risco dados baixar --uf RJ" in prof.coverage_caveat


def test_pypi_and_mcp_registry_manifests_aligned() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    srv = json.loads((root / "server.json").read_text(encoding="utf-8"))
    glama = json.loads((root / "glama.json").read_text(encoding="utf-8"))
    readme = (root / "README.md").read_text(encoding="utf-8")

    pkg_version = pyproject["project"]["version"]
    assert pkg_version == atlas_risco.__version__ == "0.2.1"
    assert len(pyproject["project"]["dependencies"]) == 5
    assert "ecobr-core>=0.1.0,<0.2" in pyproject["project"]["dependencies"]

    scripts = pyproject["project"]["scripts"]
    assert set(scripts.keys()) >= {"risco", "atlas-risco-mcp", "atlas-risco-br"}
    assert scripts["atlas-risco-br"] == "atlas_risco.mcp_server:main"

    assert srv["name"] == "io.github.vstiago/atlas-risco-br"
    assert srv["version"] == pkg_version
    assert srv["packages"][0]["registryType"] == "pypi"
    assert srv["packages"][0]["identifier"] == "atlas-risco-br"
    assert srv["packages"][0]["version"] == pkg_version
    assert len(srv["description"]) <= 100
    assert re.search(rf"mcp-name:\s*{re.escape(srv['name'])}(?:\s|-->|$)", readme)

    assert "vstiago" in glama["maintainers"]
    assert (root / "smithery.yaml").read_text(encoding="utf-8").strip()
    assert (root / "Dockerfile").read_text(encoding="utf-8").strip()

    release_wf = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "mypy" in release_wf
    assert "pypa/gh-action-pypi-publish" in release_wf
    assert "mcp-publisher login github-oidc" in release_wf
    assert "mcp-publisher publish" in release_wf
    assert not (root / ".github" / "workflows" / "publish-release.yml").exists()

    for expected in (
        "Claude Desktop",
        "Cursor",
        "Claude Code",
        "VS Code",
        "Ecossistema Aberto BR",
        "vstiago/direitos-br",
        "vstiago/atlas-risco-br",
        "vstiago/mei-br",
    ):
        assert expected in readme, f"Missing '{expected}' in README.md"
