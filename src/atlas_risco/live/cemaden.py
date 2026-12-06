"""CEMADEN live active alerts (wsAlertas2) & 24h rain gauges (311_24.json) with staleness guard."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from atlas_risco.http_client import fetch_bytes, fetch_json
from atlas_risco.live.cache import fetch_with_ttl_cache
from atlas_risco.models import ActiveAlertItem, DataProvenance

CEMADEN_ALERTAS_URL = "https://painelalertas.cemaden.gov.br/wsAlertas2"
CEMADEN_PLUVIO_24H_URL = "https://resources.cemaden.gov.br/dados/311_24.json"
STALE_THRESHOLD_SECONDS = 6 * 3600


def parse_cemaden_jsonp(raw_text: str) -> dict[str, Any]:
    """Strip estacoes([...]) JSONP wrapper and return normalized dict."""
    stripped = raw_text.strip()
    m = re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*\((.*)\)\s*;?\s*$", stripped, re.DOTALL)
    inner = m.group(1) if m else stripped
    parsed = json.loads(inner)
    if isinstance(parsed, list) and parsed:
        return dict(parsed[0])
    if isinstance(parsed, dict):
        return parsed
    return {}


def parse_cemaden_timestamp(ts_str: str | None) -> datetime | None:
    if not ts_str:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(ts_str.strip(), fmt)
            return dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _map_cemaden_level(nivel: str) -> str:
    n = (nivel or "").strip().lower()
    if "muito" in n:
        return "very_high"
    if "alto" in n:
        return "high"
    return "moderate"


def get_cemaden_alerts_for_municipality(
    code_muni: int,
    *,
    offline: bool = False,
) -> tuple[list[ActiveAlertItem], DataProvenance]:
    payload, cache_state = fetch_with_ttl_cache(
        "cemaden_wsalertas2",
        lambda: fetch_json(CEMADEN_ALERTAS_URL, timeout=15.0, retries=2),
        ttl_seconds=300,
        offline=offline,
    )
    updated_raw = (payload or {}).get("atualizado") or datetime.now(UTC).isoformat()
    prov = DataProvenance(
        source_id="CEMADEN_WSALERTAS2",
        source_agency="CEMADEN / MCTI (Painel de Alertas)",
        reference_date=str(updated_raw),
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state=cache_state,  # type: ignore[arg-type]
    )
    if not payload:
        return [], prov

    out: list[ActiveAlertItem] = []
    for a in payload.get("alertas") or []:
        if int(a.get("status") or 0) != 1:
            continue
        if int(a.get("codibge") or 0) != int(code_muni):
            continue
        out.append(
            ActiveAlertItem(
                alert_id=f"CEMADEN_{a.get('cod_alerta')}",
                agency="CEMADEN",
                event_type=str(a.get("evento") or "Alerta CEMADEN"),
                severity=_map_cemaden_level(str(a.get("nivel") or "")),  # type: ignore[arg-type]
                spatial_scope="municipality_wide",
                onset_utc=str(a.get("datahoracriacao") or ""),
                expires_utc=None,
                headline=f"{a.get('evento')} — {a.get('municipio')}/{a.get('uf')}",
                instructions=(
                    "Monitoramento ativo pelo CEMADEN. Acompanhe orientações da Defesa Civil local (199)."
                ),
                provenance=prov,
            )
        )
    return out, prov


def _fetch_pluvio_24h() -> dict[str, Any]:
    raw = fetch_bytes(CEMADEN_PLUVIO_24H_URL, timeout=20.0, retries=2)
    return parse_cemaden_jsonp(raw.decode("utf-8", errors="replace"))


def get_cemaden_gauges_for_municipality(
    code_muni: int,
    *,
    offline: bool = False,
    now_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], float | None, str | None, bool, DataProvenance]:
    """Return (stations_list, max_24h_mm, updated_utc, is_stale, provenance)."""
    payload, cache_state = fetch_with_ttl_cache(
        "cemaden_pluvio_311_24",
        _fetch_pluvio_24h,
        ttl_seconds=600,
        offline=offline,
    )
    now = now_utc or datetime.now(UTC)
    updated_str = (payload or {}).get("atualizado")
    updated_dt = parse_cemaden_timestamp(updated_str)
    is_stale = False
    if updated_dt is not None:
        age_s = (now - updated_dt).total_seconds()
        is_stale = age_s > STALE_THRESHOLD_SECONDS

    effective_cache_state = "stale_warning" if (payload and is_stale) else cache_state
    prov = DataProvenance(
        source_id="CEMADEN_PLUVIO_24H",
        source_agency="CEMADEN / MCTI (Pluviômetros 24h)",
        reference_date=str(updated_str or now.isoformat()),
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state=effective_cache_state,  # type: ignore[arg-type]
    )
    if not payload:
        return [], None, None, False, prov

    stations: list[dict[str, Any]] = []
    vals: list[float] = []
    for st in payload.get("estacao") or []:
        if int(st.get("codibge") or 0) != int(code_muni):
            continue
        acc = st.get("acumulado")
        acc_val = float(acc) if acc is not None else None
        if acc_val is not None:
            vals.append(acc_val)
        stations.append(
            {
                "idestacao": st.get("idestacao"),
                "codestacao": st.get("codestacao"),
                "nome": st.get("nomeestacao"),
                "lat": st.get("latitude"),
                "lon": st.get("longitude"),
                "acumulado_24h_mm": acc_val,
                "status": st.get("status"),
            }
        )

    max_mm = round(max(vals), 2) if vals else None
    return stations, max_mm, updated_str, is_stale, prov
