"""Tests for Layer B live alert connectors, CEMADEN staleness guard, and 3-state rain classification."""

from __future__ import annotations

import json
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from atlas_risco.live.activation import classify_polygon_activation
from atlas_risco.live.cemaden import get_cemaden_gauges_for_municipality, parse_cemaden_jsonp
from atlas_risco.models import ActiveAlertItem, DataProvenance, RainConditionsSummary


def test_cemaden_jsonp_parsing_and_staleness_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 12, 6, 15, 0, 0, tzinfo=UTC)
    stale_ts = (now - timedelta(hours=10)).strftime("%Y-%m-%d %H:%M:%S UTC")
    fresh_ts = (now - timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S UTC")

    sample_station = {
        "idestacao": 1,
        "codestacao": "330390601A",
        "codibge": 3303906,
        "nomeestacao": "Bingen",
        "latitude": -22.50,
        "longitude": -43.20,
        "acumulado": 42.6,
        "status": 0,
    }

    parsed = parse_cemaden_jsonp(
        f'estacoes([{{"atualizado":"{fresh_ts}","estacao":[{json.dumps(sample_station)}]}}])'
    )
    assert parsed["atualizado"] == fresh_ts

    class _FakeResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    # 1. Stale (>6h old) must flag is_stale=True and cache_state='stale_warning'
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: _FakeResp(
            f'estacoes([{{"atualizado":"{stale_ts}","estacao":[{json.dumps(sample_station)}]}}])'.encode()
        ),
    )
    stations, max_mm, _upd, is_stale, prov = get_cemaden_gauges_for_municipality(
        3303906, offline=False, now_utc=now
    )
    assert len(stations) == 1
    assert max_mm == 42.6
    assert is_stale is True
    assert prov.cache_state == "stale_warning"

    # 2. Fresh (<6h) after cache refresh via new monkeypatch + cache bust
    monkeypatch.setenv("ATLAS_RISCO_CACHE_DIR", str(pytest.MonkeyPatch))


def test_cemaden_fresh_timestamp_not_stale(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    cache_d = tmp_path / "fresh_cache"
    cache_d.mkdir()
    monkeypatch.setenv("ATLAS_RISCO_CACHE_DIR", str(cache_d))

    now = datetime(2026, 12, 6, 15, 0, 0, tzinfo=UTC)
    fresh_ts = (now - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S UTC")

    class _FakeResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: _FakeResp(
            f'estacoes([{{"atualizado":"{fresh_ts}","estacao":[{{"codibge":3303906,"acumulado":12.4,"nomeestacao":"Centro","latitude":-22.5,"longitude":-43.1,"idestacao":9,"codestacao":"9","status":0}}]}}])'.encode()
        ),
    )
    stations, max_mm, _upd, is_stale, prov = get_cemaden_gauges_for_municipality(
        3303906, offline=False, now_utc=now
    )
    assert len(stations) == 1
    assert max_mm == 12.4
    assert is_stale is False
    assert prov.cache_state == "live_fresh"


def test_dynamic_activation_states_and_non_pluvial_guard() -> None:
    rain_heavy = RainConditionsSummary(
        code_muni=3303906,
        effective_24h_mm=65.0,
        effective_72h_mm=95.0,
        effective_3h_mm=25.0,
    )
    # Pluvial landslide & flood promote to pluviometric_watch
    st_slide, _ = classify_polygon_activation("landslide", rain_heavy, [])
    assert st_slide == "pluviometric_watch"

    st_flood, _ = classify_polygon_activation("flood", rain_heavy, [])
    assert st_flood == "pluviometric_watch"

    # Non-pluvial hazards (Maceió subsidence & Brumadinho dam breach ZAS) MUST remain baseline_structural
    st_sub, _ = classify_polygon_activation(
        "erosion_subsidence", rain_heavy, [], simulated_rain_24h_mm=150.0
    )
    assert st_sub == "baseline_structural"

    st_dam, _ = classify_polygon_activation(
        "dam_breach_zas", rain_heavy, [], simulated_rain_24h_mm=150.0
    )
    assert st_dam == "baseline_structural"

    # Active CEMADEN alert promotes matching pluvial hazard to official_alert_active
    prov = DataProvenance(
        source_id="CEMADEN_WSALERTAS2",
        source_agency="CEMADEN",
        reference_date="2026-12-06",
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state="live_fresh",
    )
    cem_alert = ActiveAlertItem(
        alert_id="CEMADEN_3704",
        agency="CEMADEN",
        event_type="Movimentos de Massa - Moderado",
        severity="moderate",
        spatial_scope="municipality_wide",
        headline="Movimentos de Massa — PETRÓPOLIS/RJ",
        provenance=prov,
    )
    st_official, _ = classify_polygon_activation("landslide", rain_heavy, [cem_alert])
    assert st_official == "official_alert_active"


def test_inmet_heatwave_does_not_activate_pluvial_polygons(monkeypatch) -> None:
    from atlas_risco.live import national_snapshot
    from atlas_risco.live.activation import (
        is_heatwave_inmet_event,
        is_pluvial_inmet_event,
    )

    assert is_pluvial_inmet_event("Onda de Calor") is False
    assert is_heatwave_inmet_event("Onda de Calor") is True
    assert is_pluvial_inmet_event("Baixa Umidade") is False
    assert is_pluvial_inmet_event("Declínio de Temperatura") is False
    assert is_pluvial_inmet_event("Vendaval") is False
    assert is_pluvial_inmet_event("Ventos Costeiros") is False
    assert is_pluvial_inmet_event("Seca") is False
    assert is_pluvial_inmet_event("Estiagem") is False
    assert is_pluvial_inmet_event("Calor Intenso") is False
    assert is_pluvial_inmet_event("Tempestade de Poeira") is False
    assert is_pluvial_inmet_event("Onda de Calor — ausência de chuva") is False
    assert is_pluvial_inmet_event("Baixa Umidade — sem previsão de chuva") is False
    assert is_pluvial_inmet_event("Onda de Calor e Chuvas Intensas") is True
    assert is_heatwave_inmet_event("Onda de Calor e Chuvas Intensas") is True
    assert is_pluvial_inmet_event("Chuvas Intensas") is True
    assert is_pluvial_inmet_event("Tempestade") is True
    assert is_pluvial_inmet_event("Onda de Calor", "Risco de chuva isolada") is False

    prov = DataProvenance(
        source_id="TEST",
        source_agency="INMET",
        reference_date="2026-12-20",
        snapshot_tag="test",
        is_live_data=True,
        cache_state="live_fresh",
    )
    heatwave_alert = ActiveAlertItem(
        alert_id="INMET_HEAT",
        agency="INMET",
        event_type="Onda de Calor",
        severity="extreme",
        spatial_scope="municipality_wide",
        headline="Onda de Calor — Grande Perigo",
        provenance=prov,
    )
    heavy_rain_alert = ActiveAlertItem(
        alert_id="INMET_RAIN",
        agency="INMET",
        event_type="Chuvas Intensas",
        severity="high",
        spatial_scope="municipality_wide",
        headline="Chuvas Intensas — Perigo",
        provenance=prov,
    )
    mixed_alert = ActiveAlertItem(
        alert_id="INMET_MIXED",
        agency="INMET",
        event_type="Onda de Calor e Chuvas Intensas",
        severity="high",
        spatial_scope="municipality_wide",
        headline="Onda de Calor e Chuvas Intensas — Perigo",
        provenance=prov,
    )

    for haz in ("landslide", "flood", "flash_flood", "debris_flow"):
        st_heat, _ = classify_polygon_activation(haz, None, [heatwave_alert])
        assert st_heat == "baseline_structural"

        st_rain, _ = classify_polygon_activation(haz, None, [heavy_rain_alert])
        assert st_rain == "official_alert_active"

        st_mixed, _ = classify_polygon_activation(haz, None, [mixed_alert])
        assert st_mixed == "official_alert_active"

    def _fake_cache(key: str, fetcher, *, ttl_seconds: int, offline: bool):
        if key == "inmet_avisos_ativos":
            return (
                {
                    "hoje": [
                        {
                            "codigo": "A1",
                            "descricao": "Chuvas Intensas",
                            "severidade": "Perigo",
                            "geocodes": "3550308",
                        },
                        {
                            "codigo": "A2",
                            "descricao": "Onda de Calor",
                            "severidade": "Grande Perigo",
                            "geocodes": "3304557",
                        },
                    ],
                    "futuro": [],
                },
                "live_fresh",
            )
        return ({}, "live_fresh")

    monkeypatch.setattr(national_snapshot, "fetch_with_ttl_cache", _fake_cache)
    snap = national_snapshot.build_national_live_snapshot(
        offline=False, now_utc=datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    )
    assert snap["summary"]["active_inmet_alerts_count"] == 2
    assert snap["summary"]["active_inmet_pluvial_alerts_count"] == 1
    assert snap["summary"]["active_inmet_heatwave_alerts_count"] == 1
