"""INPE BDQueimadas daily active fire hotspots connector (focos_diario_br_YYYYMMDD.csv)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from atlas_risco.http_client import fetch_bytes
from atlas_risco.live.cache import fetch_with_ttl_cache
from atlas_risco.models import ActiveAlertItem, DataProvenance

INPE_DAILY_BASE = "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/diario/Brasil"


def _fetch_latest_inpe_csv() -> dict[str, Any]:
    now = datetime.now(UTC)
    for delta_days in (0, 1):
        day = (now - timedelta(days=delta_days)).strftime("%Y%m%d")
        url = f"{INPE_DAILY_BASE}/focos_diario_br_{day}.csv"
        try:
            raw = fetch_bytes(url, timeout=20.0, retries=2).decode("utf-8", errors="replace")
            rows: list[dict[str, Any]] = []
            reader = csv.DictReader(io.StringIO(raw))
            for r in reader:
                mid = r.get("municipio_id")
                if not mid:
                    continue
                rf_raw = r.get("risco_fogo")
                try:
                    rf = float(rf_raw) if rf_raw not in (None, "", "-999", "-999.0") else None
                except ValueError:
                    rf = None
                rows.append(
                    {
                        "municipio_id": int(mid),
                        "lat": float(r["lat"]),
                        "lon": float(r["lon"]),
                        "data_hora_gmt": r.get("data_hora_gmt"),
                        "satelite": r.get("satelite"),
                        "risco_fogo": rf,
                    }
                )
            return {"date_utc": day, "rows": rows}
        except Exception:
            continue
    raise RuntimeError("No recent INPE daily hotspots CSV reachable.")


def get_inpe_hotspots_for_municipality(
    code_muni: int,
    *,
    offline: bool = False,
) -> tuple[int, float | None, list[ActiveAlertItem], DataProvenance]:
    payload, cache_state = fetch_with_ttl_cache(
        "inpe_focos_diario",
        _fetch_latest_inpe_csv,
        ttl_seconds=1800,
        offline=offline,
    )
    day_str = (payload or {}).get("date_utc") or datetime.now(UTC).strftime("%Y%m%d")
    prov = DataProvenance(
        source_id="INPE_BDQUEIMADAS_DIARIO",
        source_agency="INPE (Programa Queimadas)",
        reference_date=day_str,
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state=cache_state,  # type: ignore[arg-type]
    )
    if not payload:
        return 0, None, [], prov

    matching = [r for r in (payload.get("rows") or []) if int(r["municipio_id"]) == int(code_muni)]
    count = len(matching)
    risks = [float(r["risco_fogo"]) for r in matching if r.get("risco_fogo") is not None]
    max_risk = round(max(risks), 2) if risks else None

    alerts: list[ActiveAlertItem] = []
    if count >= 3 or (max_risk is not None and max_risk >= 0.8):
        alerts.append(
            ActiveAlertItem(
                alert_id=f"INPE_FOCO_{code_muni}_{day_str}",
                agency="INPE_QUEIMADAS",
                event_type="Focos de Calor / Incêndio (24h)",
                severity="high" if count >= 10 else "moderate",
                spatial_scope="municipality_wide",
                onset_utc=day_str,
                expires_utc=None,
                headline=f"{count} foco(s) de calor detectado(s) por satélite ({day_str})",
                instructions="Em caso de incêndio em vegetação, acione o Corpo de Bombeiros (193).",
                provenance=prov,
            )
        )
    return count, max_risk, alerts, prov
