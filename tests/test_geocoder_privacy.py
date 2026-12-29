"""CEP uncertainty guardrails and strict LGPD Zero-PII network privacy tests."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

import duckdb
import pytest

from atlas_risco.engine import AtlasEngine


def test_cep_centroid_uncertainty_and_general_cep_refusal(
    engine: AtlasEngine, pilot_data_dir: Path
) -> None:
    con = duckdb.connect(":memory:")
    cep_pq = pilot_data_dir / "cep_centroids_pilot.parquet"

    street_row = con.execute(
        f"SELECT cep FROM read_parquet('{cep_pq}') WHERE code_muni = 3303906 AND NOT is_general_cep LIMIT 1"
    ).fetchone()
    assert street_row is not None
    res = engine.check_location_risk(cep=street_row[0], offline=True)
    assert res.resolved_location.precision == "cep_centroid"
    assert res.resolved_location.uncertainty_radius_m >= 150.0
    assert res.resolved_location.uncertainty_warning is not None

    gen_row = con.execute(
        f"SELECT cep FROM read_parquet('{cep_pq}') WHERE is_general_cep LIMIT 1"
    ).fetchone()
    assert gen_row is not None
    gen_res = engine.check_location_risk(cep=gen_row[0], offline=True)
    assert gen_res.resolved_location.precision == "general_municipality_cep"
    assert gen_res.in_mapped_high_risk_area is False
    assert gen_res.structural_hazards == []
    assert "CEP geral" in (gen_res.resolved_location.uncertainty_warning or "")


def test_zero_outbound_network_when_offline(
    engine: AtlasEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_if_called(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Offline mode attempted an outbound network request!")

    monkeypatch.setattr(urllib.request, "urlopen", fail_if_called)
    monkeypatch.setenv("ATLAS_RISCO_OFFLINE", "1")
    out = engine.check_location_risk(
        lat=-22.505123, lon=-43.178654, include_live_alerts=True, offline=True
    )
    assert out.resolved_location.code_muni == 3303906


def test_lgpd_zero_pii_outbound_urls_when_live_enabled(
    engine: AtlasEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify user-submitted coordinates NEVER appear in any outbound URL (only municipality centroid)."""
    monkeypatch.setenv("ATLAS_RISCO_OFFLINE", "0")
    requested_urls: list[str] = []

    class _FakeResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    def fake_urlopen(req: Any, *_args: Any, **_kwargs: Any) -> _FakeResp:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requested_urls.append(url)
        if "inmet" in url:
            return _FakeResp(json.dumps({"hoje": [], "futuro": []}).encode())
        if "wsAlertas2" in url:
            return _FakeResp(
                json.dumps({"atualizado": "06-12-2026 14:00:00 UTC", "alertas": []}).encode()
            )
        if "311_24" in url:
            return _FakeResp(b'estacoes([{"atualizado":"2026-12-06 14:00:00 UTC","estacao":[]}])')
        if "open-meteo" in url:
            return _FakeResp(json.dumps({"hourly": {"time": [], "precipitation": []}}).encode())
        if "queimadas" in url:
            return _FakeResp(b"id,lat,lon,data_hora_gmt,satelite,municipio_id,risco_fogo\n")
        return _FakeResp(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    # Deliberately distinctive user coordinates inside Petrópolis (not matching municipality centroid!)
    user_lat = -22.519876
    user_lon = -43.191234
    engine.check_location_risk(lat=user_lat, lon=user_lon, include_live_alerts=True, offline=False)

    assert len(requested_urls) >= 4
    for u in requested_urls:
        assert "-22.519" not in u, f"PII user latitude leaked in outbound URL: {u}"
        assert "-43.191" not in u, f"PII user longitude leaked in outbound URL: {u}"
