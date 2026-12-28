"""Stateless MCP v2 server (mcp>=2.3.0) exposing 6 strictly read-only disaster risk tools."""

from __future__ import annotations

from typing import Any

from ecobr_core.mcp import READ_ONLY_ANNOTATIONS, run_stdio_server
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from atlas_risco.engine import AtlasEngine

LIVE_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

mcp = MCPServer("atlas-risco-br")
_ENGINE: AtlasEngine | None = None


def get_engine() -> AtlasEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = AtlasEngine()
    return _ENGINE


@mcp.tool(annotations=LIVE_READ_ONLY_ANNOTATIONS)
def check_location_risk(
    lat: float | None = None,
    lon: float | None = None,
    cep: str | None = None,
    address: str | None = None,
    proximity_radius_m: int = 500,
    include_live_alerts: bool = False,
) -> dict[str, Any]:
    """Check offline structural disaster hazard polygons (landslide, flood, subsidence, dam-breach ZAS) and nearby SNISB dams for coordinates, CEP, or local address."""
    out = get_engine().check_location_risk(
        lat=lat,
        lon=lon,
        cep=cep,
        address=address,
        proximity_radius_m=proximity_radius_m,
        include_live_alerts=include_live_alerts,
    )
    return out.model_dump(mode="json")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def get_municipality_risk_profile(
    muni_query: str,
    uf: str | None = None,
) -> dict[str, Any]:
    """Get a municipality's structural risk profile, mapping coverage caveats, Censo 2022 exposed population, critical facilities count, and S2iD disaster summary."""
    out = get_engine().get_municipality_risk_profile(muni_query, uf=uf)
    return out.model_dump(mode="json")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def list_disaster_history(
    muni_query: str,
    uf: str | None = None,
    since_year: int | None = None,
    cobrade: str | None = None,
    only_recognized: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """List official historical disaster records and federal Situação de Emergência / Calamidade Pública decrees (MIDR/S2iD Atlas Digital 1991–2025) for a Brazilian municipality."""
    out = get_engine().list_disaster_history(
        muni_query,
        uf=uf,
        since_year=since_year,
        cobrade=cobrade,
        only_recognized=only_recognized,
        limit=limit,
    )
    return out.model_dump(mode="json")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def get_critical_exposure(
    muni_query: str,
    uf: str | None = None,
    facility_type: str | None = None,
    include_250m_buffer: bool = True,
) -> dict[str, Any]:
    """Return Censo 2022 deduplicated population/households and CNES hospitals/UBS + INEP schools inside or within 250m of high-risk sectors in a municipality."""
    out = get_engine().get_critical_exposure(
        muni_query,
        uf=uf,
        facility_type=facility_type,
        include_250m_buffer=include_250m_buffer,
    )
    return out.model_dump(mode="json")


@mcp.tool(annotations=LIVE_READ_ONLY_ANNOTATIONS)
def get_active_alerts(
    muni_query: str,
    uf: str | None = None,
    offline: bool = False,
) -> dict[str, Any]:
    """Fetch live (with offline cache fallback) INMET weather warnings, CEMADEN geo/hydro alerts + 24h rain gauges, INPE fire hotspots, and Open-Meteo quantitative 72h rainfall for a municipality."""
    out = get_engine().get_active_alerts(muni_query=muni_query, uf=uf, offline=offline)
    return out.model_dump(mode="json")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def get_dataset_status() -> dict[str, Any]:
    """Inspect installed GeoParquet 1.1 packs, snapshot version/checksums, pilot municipalities, live cache status, and optional geocodebr availability."""
    return get_engine().get_dataset_status().model_dump(mode="json")


def main() -> None:
    run_stdio_server(mcp)


if __name__ == "__main__":
    main()
