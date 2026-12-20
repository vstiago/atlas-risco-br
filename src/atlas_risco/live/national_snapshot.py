"""National 15-minute CEMADEN alerts/gauges + INMET CAP warning snapshot (WBS 10.4)."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from atlas_risco.http_client import fetch_json
from atlas_risco.live.activation import is_heatwave_inmet_event, is_pluvial_inmet_event
from atlas_risco.live.cache import fetch_with_ttl_cache
from atlas_risco.live.cemaden import (
    CEMADEN_ALERTAS_URL,
    STALE_THRESHOLD_SECONDS,
    _fetch_pluvio_24h,
    _map_cemaden_level,
    parse_cemaden_timestamp,
)
from atlas_risco.live.inmet import INMET_ATIVOS_URL, _map_inmet_severity
from atlas_risco.models import DataProvenance


def build_national_live_snapshot(
    *,
    offline: bool = False,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Assemble lightweight national CEMADEN + INMET snapshot in 3 national HTTP calls."""
    now = now_utc or datetime.now(UTC)

    cem_alert_payload, cem_alert_state = fetch_with_ttl_cache(
        "cemaden_wsalertas2",
        lambda: fetch_json(CEMADEN_ALERTAS_URL, timeout=15.0, retries=2),
        ttl_seconds=300,
        offline=offline,
    )
    pluv_payload, pluv_state = fetch_with_ttl_cache(
        "cemaden_pluvio_311_24",
        _fetch_pluvio_24h,
        ttl_seconds=600,
        offline=offline,
    )
    inmet_payload, inmet_state = fetch_with_ttl_cache(
        "inmet_avisos_ativos",
        lambda: fetch_json(INMET_ATIVOS_URL, timeout=15.0, retries=2),
        ttl_seconds=900,
        offline=offline,
    )

    cem_updated = (pluv_payload or {}).get("atualizado")
    cem_updated_dt = parse_cemaden_timestamp(cem_updated)
    cem_is_stale = bool(
        cem_updated_dt is not None
        and (now - cem_updated_dt).total_seconds() > STALE_THRESHOLD_SECONDS
    )
    eff_pluv_state = "stale_warning" if (pluv_payload and cem_is_stale) else pluv_state

    prov_cem_alerts = DataProvenance(
        source_id="CEMADEN_WSALERTAS2",
        source_agency="CEMADEN / MCTI (Painel Nacional de Alertas)",
        reference_date=str((cem_alert_payload or {}).get("atualizado") or now.isoformat()),
        snapshot_tag="live-national",
        is_live_data=True,
        cache_state=cem_alert_state,  # type: ignore[arg-type]
    )
    prov_cem_pluv = DataProvenance(
        source_id="CEMADEN_PLUVIO_24H",
        source_agency="CEMADEN / MCTI (Pluviômetros 24h Nacional)",
        reference_date=str(cem_updated or now.isoformat()),
        snapshot_tag="live-national",
        is_live_data=True,
        cache_state=eff_pluv_state,  # type: ignore[arg-type]
    )
    prov_inmet = DataProvenance(
        source_id="INMET_AVISOS_ATIVOS",
        source_agency="Instituto Nacional de Meteorologia (INMET)",
        reference_date=now.isoformat(),
        snapshot_tag="live-national",
        is_live_data=True,
        cache_state=inmet_state,  # type: ignore[arg-type]
    )

    cemaden_alerts_by_muni: dict[str, list[dict[str, Any]]] = defaultdict(list)
    munis_with_alerts: set[str] = set()
    active_cem_count = 0
    for al in (cem_alert_payload or {}).get("alertas") or []:
        if int(al.get("status") or 0) != 1:
            continue
        raw_cm = al.get("codibge")
        try:
            cm_str = str(int(raw_cm))
        except (TypeError, ValueError):
            continue
        active_cem_count += 1
        munis_with_alerts.add(cm_str)
        cemaden_alerts_by_muni[cm_str].append(
            {
                "alert_id": f"CEMADEN_{al.get('cod_alerta')}",
                "agency": "CEMADEN",
                "event_type": str(al.get("evento") or "Alerta CEMADEN"),
                "severity": _map_cemaden_level(str(al.get("nivel") or "")),
                "spatial_scope": "municipality_wide",
                "onset_utc": str(al.get("datahoracriacao") or ""),
                "expires_utc": None,
                "headline": f"{al.get('evento')} — {al.get('municipio')}/{al.get('uf')}",
                "instructions": (
                    "Monitoramento ativo pelo CEMADEN. "
                    "Acompanhe orientações da Defesa Civil local (199)."
                ),
            }
        )

    muni_rain_max_24h: dict[str, dict[str, Any]] = {}
    gauge_features: list[dict[str, Any]] = []
    over_30 = 0
    over_50 = 0
    for st in (pluv_payload or {}).get("estacao") or []:
        lat = st.get("latitude")
        lon = st.get("longitude")
        if lat is None or lon is None:
            continue
        try:
            f_lon = float(lon)
            f_lat = float(lat)
        except (TypeError, ValueError):
            continue
        raw_cm = st.get("codibge")
        gauge_cm: str | None = None
        if raw_cm is not None:
            try:
                gauge_cm = str(int(raw_cm))
            except (TypeError, ValueError):
                gauge_cm = None
        acc = st.get("acumulado")
        acc_val = round(float(acc), 2) if acc is not None else None
        if acc_val is not None:
            if acc_val >= 30.0:
                over_30 += 1
            if acc_val >= 50.0:
                over_50 += 1
        if gauge_cm is not None:
            cur = muni_rain_max_24h.get(gauge_cm)
            if cur is None:
                muni_rain_max_24h[gauge_cm] = {
                    "max_24h_mm": acc_val if acc_val is not None else 0.0,
                    "station_count": 1,
                }
            else:
                cur["station_count"] += 1
                if acc_val is not None and acc_val > cur["max_24h_mm"]:
                    cur["max_24h_mm"] = acc_val
        gauge_features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [f_lon, f_lat]},
                "properties": {
                    "idestacao": st.get("idestacao"),
                    "codestacao": st.get("codestacao"),
                    "codibge": int(gauge_cm) if gauge_cm is not None else None,
                    "nome": st.get("nomeestacao"),
                    "acumulado_24h_mm": acc_val,
                    "status": st.get("status"),
                },
            }
        )

    inmet_alerts_by_id: dict[str, dict[str, Any]] = {}
    inmet_alert_ids_by_muni: dict[str, list[str]] = defaultdict(list)
    inmet_features: list[dict[str, Any]] = []
    raw_inmet: list[dict[str, Any]] = []
    for bucket in ("hoje", "futuro"):
        raw_inmet.extend((inmet_payload or {}).get(bucket) or [])

    for idx, item in enumerate(raw_inmet):
        aid = f"INMET_{item.get('codigo') or item.get('id_aviso') or item.get('id') or idx}"
        sev = _map_inmet_severity(str(item.get("severidade") or ""))
        if aid not in inmet_alerts_by_id:
            inmet_alerts_by_id[aid] = {
                "alert_id": aid,
                "agency": "INMET",
                "event_type": str(item.get("descricao") or "Aviso Meteorológico"),
                "severity": sev,
                "spatial_scope": "municipality_wide",
                "onset_utc": str(item.get("data_inicio") or item.get("inicio") or ""),
                "expires_utc": str(item.get("data_fim") or item.get("fim") or ""),
                "headline": (
                    f"{item.get('descricao', 'Aviso INMET')} — {item.get('severidade', '')}"
                ).strip(),
                "instructions": str(item.get("instrucoes") or item.get("riscos") or "")[:320],
            }
        for gc in str(item.get("geocodes") or "").split(","):
            cm_gc = gc.strip()
            if cm_gc and aid not in inmet_alert_ids_by_muni[cm_gc]:
                inmet_alert_ids_by_muni[cm_gc].append(aid)
                munis_with_alerts.add(cm_gc)

        poly_raw = item.get("poligono")
        poly_geom = None
        if isinstance(poly_raw, str) and poly_raw.strip().startswith("{"):
            try:
                poly_geom = json.loads(poly_raw)
            except Exception:
                poly_geom = None
        elif isinstance(poly_raw, dict):
            poly_geom = poly_raw
        if poly_geom is not None:
            inmet_features.append(
                {
                    "type": "Feature",
                    "geometry": poly_geom,
                    "properties": {
                        "alert_id": aid,
                        "agency": "INMET",
                        "event_type": item.get("descricao") or "Aviso Meteorológico",
                        "severity": sev,
                        "severidade_pt": item.get("severidade"),
                        "inicio": item.get("inicio"),
                        "fim": item.get("fim"),
                    },
                }
            )

    inmet_pluvial_count = sum(
        1
        for al in inmet_alerts_by_id.values()
        if is_pluvial_inmet_event(str(al.get("event_type") or ""), str(al.get("headline") or ""))
    )
    inmet_heatwave_count = sum(
        1
        for al in inmet_alerts_by_id.values()
        if is_heatwave_inmet_event(str(al.get("event_type") or ""), str(al.get("headline") or ""))
    )

    return {
        "generated_at_utc": now.isoformat(),
        "offline_mode": offline,
        "cemaden_updated_utc": cem_updated,
        "cemaden_is_stale": cem_is_stale,
        "summary": {
            "active_cemaden_alerts_count": active_cem_count,
            "active_inmet_alerts_count": len(inmet_alerts_by_id),
            "active_inmet_pluvial_alerts_count": inmet_pluvial_count,
            "active_inmet_heatwave_alerts_count": inmet_heatwave_count,
            "reporting_gauges_count": len(gauge_features),
            "gauges_over_30mm_count": over_30,
            "gauges_over_50mm_count": over_50,
            "municipalities_with_alerts_count": len(munis_with_alerts),
        },
        "cemaden_alerts_by_muni": dict(cemaden_alerts_by_muni),
        "inmet_alerts_by_id": inmet_alerts_by_id,
        "inmet_alert_ids_by_muni": dict(inmet_alert_ids_by_muni),
        "muni_rain_max_24h": muni_rain_max_24h,
        "gauges_geojson": {"type": "FeatureCollection", "features": gauge_features},
        "inmet_geojson": {"type": "FeatureCollection", "features": inmet_features},
        "provenance": [
            prov_inmet.model_dump(mode="json"),
            prov_cem_alerts.model_dump(mode="json"),
            prov_cem_pluv.model_dump(mode="json"),
        ],
    }
