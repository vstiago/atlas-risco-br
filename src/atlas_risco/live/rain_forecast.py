"""Open-Meteo quantitative hourly rainfall connector (past-72h + next-72h) using municipality centroids ONLY."""

from __future__ import annotations

from datetime import UTC, datetime

from atlas_risco.http_client import fetch_json
from atlas_risco.live.cache import fetch_with_ttl_cache
from atlas_risco.models import DataProvenance

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


def fetch_municipality_rain_forecast(
    code_muni: int,
    centroid_lat: float,
    centroid_lon: float,
    *,
    offline: bool = False,
    now_utc: datetime | None = None,
) -> tuple[dict[str, float] | None, DataProvenance]:
    """Fetch past-72h + next-72h precipitation strictly at municipality centroid (Zero-PII)."""
    url = (
        f"{OPEN_METEO_URL}?latitude={centroid_lat:.4f}&longitude={centroid_lon:.4f}"
        "&hourly=precipitation,precipitation_probability&past_days=3&forecast_days=3&timezone=UTC"
    )
    payload, cache_state = fetch_with_ttl_cache(
        f"open_meteo_{code_muni}",
        lambda: fetch_json(url, timeout=15.0, retries=2),
        ttl_seconds=1800,
        offline=offline,
    )
    now = now_utc or datetime.now(UTC)
    prov = DataProvenance(
        source_id="OPEN_METEO_RAIN",
        source_agency="Open-Meteo (ECMWF/GFS Quantitative Precipitation)",
        reference_date=now.isoformat(),
        snapshot_tag="live-feed",
        is_live_data=True,
        cache_state=cache_state,  # type: ignore[arg-type]
    )
    if not payload or "hourly" not in payload:
        return None, prov

    hourly = payload["hourly"]
    times: list[str] = hourly.get("time") or []
    precip: list[float | None] = hourly.get("precipitation") or []
    now_hour = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)

    past_24 = 0.0
    past_72 = 0.0
    next_3 = 0.0
    next_24 = 0.0
    next_72 = 0.0

    for t_str, p_val in zip(times, precip, strict=False):
        if p_val is None:
            continue
        try:
            dt = datetime.fromisoformat(t_str)
        except ValueError:
            continue
        delta_h = (dt - now_hour).total_seconds() / 3600.0
        mm = float(p_val)
        if -24.0 <= delta_h <= 0.0:
            past_24 += mm
        if -72.0 <= delta_h <= 0.0:
            past_72 += mm
        if 0.0 < delta_h <= 3.0:
            next_3 += mm
        if 0.0 < delta_h <= 24.0:
            next_24 += mm
        if 0.0 < delta_h <= 72.0:
            next_72 += mm

    return (
        {
            "past_24h_mm": round(past_24, 1),
            "past_72h_mm": round(past_72, 1),
            "next_3h_mm": round(next_3, 1),
            "next_24h_mm": round(next_24, 1),
            "next_72h_mm": round(next_72, 1),
        },
        prov,
    )
