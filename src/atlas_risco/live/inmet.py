"""INMET severe-weather active CAP alerts fetcher (apiprevmet3.inmet.gov.br/avisos/ativos)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from atlas_risco.http_client import fetch_json
from atlas_risco.live.cache import fetch_with_ttl_cache
from atlas_risco.models import ActiveAlertItem, DataProvenance

INMET_ATIVOS_URL = "https://apiprevmet3.inmet.gov.br/avisos/ativos"


def _map_inmet_severity(sev_text: str) -> str:
    s = (sev_text or "").strip().lower()
    if "grande perigo" in s or "extreme" in s:
        return "extreme"
    if "perigo" in s and "potencial" not in s:
        return "high"
    return "moderate"


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def _point_in_geojson_geom(lon: float, lat: float, geom: dict[str, Any]) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        return bool(coords) and _point_in_ring(lon, lat, coords[0])
    if gtype == "MultiPolygon":
        return any(bool(poly) and _point_in_ring(lon, lat, poly[0]) for poly in coords)
    return False


def get_inmet_alerts_for_municipality(
    code_muni: int,
    *,
    point_lat: float | None = None,
    point_lon: float | None = None,
    offline: bool = False,
) -> tuple[list[ActiveAlertItem], list[dict[str, Any]], DataProvenance]:
    """Return (matching_alerts, raw_polygons_geojson, provenance)."""
    payload, cache_state = fetch_with_ttl_cache(
        "inmet_avisos_ativos",
        lambda: fetch_json(INMET_ATIVOS_URL, timeout=15.0, retries=2),
        ttl_seconds=900,
        offline=offline,
    )
    now_iso = datetime.now(UTC).isoformat()
    prov = DataProvenance(
        source_id="INMET_AVISOS_ATIVOS",
        source_agency="Instituto Nacional de Meteorologia (INMET)",
        reference_date=now_iso,
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state=cache_state,  # type: ignore[arg-type]
    )
    if not payload:
        return [], [], prov

    target_code = str(code_muni)
    alerts: list[ActiveAlertItem] = []
    polygons: list[dict[str, Any]] = []

    raw_items: list[dict[str, Any]] = []
    for bucket in ("hoje", "futuro"):
        raw_items.extend(payload.get(bucket) or [])

    for item in raw_items:
        geocodes_str = str(item.get("geocodes") or "")
        geocodes_set = {g.strip() for g in geocodes_str.split(",") if g.strip()}
        poly_raw = item.get("poligono")
        poly_geom = None
        if isinstance(poly_raw, str) and poly_raw.strip().startswith("{"):
            try:
                poly_geom = json.loads(poly_raw)
            except Exception:
                poly_geom = None
        elif isinstance(poly_raw, dict):
            poly_geom = poly_raw

        point_hits = (
            point_lat is not None
            and point_lon is not None
            and poly_geom is not None
            and _point_in_geojson_geom(point_lon, point_lat, poly_geom)
        )
        muni_hits = target_code in geocodes_set

        if poly_geom is not None and (muni_hits or point_hits):
            polygons.append(
                {
                    "type": "Feature",
                    "geometry": poly_geom,
                    "properties": {
                        "alert_id": str(item.get("codigo") or item.get("id_aviso")),
                        "agency": "INMET",
                        "event_type": item.get("descricao") or "Aviso Meteorológico",
                        "severity": _map_inmet_severity(str(item.get("severidade") or "")),
                        "severidade_pt": item.get("severidade"),
                        "inicio": item.get("inicio"),
                        "fim": item.get("fim"),
                        "riscos": item.get("riscos"),
                    },
                }
            )

        if not muni_hits and not point_hits:
            continue

        sev = _map_inmet_severity(str(item.get("severidade") or ""))
        alerts.append(
            ActiveAlertItem(
                alert_id=f"INMET_{item.get('id_aviso') or item.get('id')}",
                agency="INMET",
                event_type=str(item.get("descricao") or "Aviso Meteorológico"),
                severity=sev,  # type: ignore[arg-type]
                spatial_scope="alert_polygon_intersects_point" if point_hits else "municipality_wide",
                onset_utc=str(item.get("data_inicio") or item.get("inicio") or ""),
                expires_utc=str(item.get("data_fim") or item.get("fim") or ""),
                headline=f"{item.get('descricao', 'Aviso INMET')} — {item.get('severidade', '')}".strip(),
                instructions=str(item.get("instrucoes") or item.get("riscos") or "")[:400],
                provenance=prov,
            )
        )

    return alerts, polygons, prov
