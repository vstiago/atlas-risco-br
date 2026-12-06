"""Click CLI (`risco`) for atlas-risco-br."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from atlas_risco.engine import AtlasEngine
from atlas_risco.safety import format_cli_safety_banner


def _echo_json(model: Any) -> None:
    click.echo(json.dumps(model.model_dump(mode="json"), ensure_ascii=False, indent=2))


@click.group(help="atlas-risco-br: Motor local-first de risco climático e desastres no Brasil.")
@click.option("--data-dir", type=click.Path(path_type=Path), default=None, help="Diretório do pacote GeoParquet.")
@click.pass_context
def main(ctx: click.Context, data_dir: Path | None) -> None:
    ctx.ensure_object(dict)
    ctx.obj["engine"] = AtlasEngine(data_dir=data_dir)


@main.command("check")
@click.option("--lat", type=float, default=None, help="Latitude (WGS84 / SIRGAS 2000).")
@click.option("--lon", type=float, default=None, help="Longitude (WGS84 / SIRGAS 2000).")
@click.option("--cep", type=str, default=None, help="CEP brasileiro de 8 dígitos (resolvido 100% offline).")
@click.option("--address", type=str, default=None, help="Endereço completo (requer extra [geocode]).")
@click.option("--radius", type=int, default=500, show_default=True, help="Raio de proximidade em metros.")
@click.option("--live-alerts", is_flag=True, help="Consultar alertas vivos INMET/CEMADEN/INPE/chuva do município.")
@click.option("--offline", is_flag=True, help="Forçar modo offline (usar apenas cache local).")
@click.option("--json", "as_json", is_flag=True, help="Saída em JSON estruturado.")
@click.pass_context
def check_cmd(
    ctx: click.Context,
    lat: float | None,
    lon: float | None,
    cep: str | None,
    address: str | None,
    radius: int,
    live_alerts: bool,
    offline: bool,
    as_json: bool,
) -> None:
    """Verifica se coordenada, CEP ou endereço cruza área oficial de risco ou proximidade de barragem."""
    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = engine.check_location_risk(
            lat=lat,
            lon=lon,
            cep=cep,
            address=address,
            proximity_radius_m=radius,
            include_live_alerts=live_alerts,
            offline=offline,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc

    if as_json:
        _echo_json(res)
        return

    loc = res.resolved_location
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    click.echo(
        f"Local: {loc.name_muni}/{loc.uf} ({loc.code_muni}) | "
        f"({loc.lat:.5f}, {loc.lon:.5f}) | precisão={loc.precision}"
    )
    click.echo(f"Em área mapeada de alto risco: {'SIM' if res.in_mapped_high_risk_area else 'NÃO'}")
    if res.highest_structural_risk:
        click.echo(f"Maior grau estrutural encontrado: {res.highest_structural_risk}")
    click.echo(f"Nota de cobertura: {res.coverage_caveat}")
    if res.structural_hazards:
        click.echo(f"\nPolígonos/Corredores encontrados ({len(res.structural_hazards)}):")
        for h in res.structural_hazards[:10]:
            click.echo(
                f"  - [{h.risk_tier}] {h.hazard_category} ({h.match_relation}, {h.distance_m} m) "
                f"| {h.sector_locality or h.polygon_id} | estado={h.dynamic_state}"
            )
    if res.nearby_high_dpa_dams:
        click.echo(f"\nBarragens próximas em até 25 km ({len(res.nearby_high_dpa_dams)}):")
        for d in res.nearby_high_dpa_dams[:8]:
            click.echo(
                f"  - {d.name} ({d.distance_km} km) | CRI={d.risk_category_cri} | "
                f"DPA={d.potential_damage_dpa} | mancha_publica={d.has_public_breach_polygon}"
            )
    if res.rain_conditions:
        rc = res.rain_conditions
        click.echo(
            f"\nChuva municipal: CEMADEN max 24h={rc.cemaden_max_24h_mm} mm ({rc.cemaden_station_count} estações)"
            f" | Open-Meteo 72h ant={rc.open_meteo_past_72h_mm} mm | prox 24h={rc.open_meteo_next_24h_mm} mm"
        )
    if res.active_alerts is not None:
        click.echo(f"Alertas ativos no município: {len(res.active_alerts)}")
        for a in res.active_alerts:
            click.echo(f"  * [{a.agency}/{a.severity}] {a.headline}")


@main.command("municipio")
@click.argument("muni_query")
@click.option("--uf", type=str, default=None, help="Sigla da UF (ex.: RS, RJ, AL).")
@click.option("--json", "as_json", is_flag=True, help="Saída em JSON estruturado.")
@click.pass_context
def municipio_cmd(ctx: click.Context, muni_query: str, uf: str | None, as_json: bool) -> None:
    """Perfil estrutural de risco, cobertura e exposição do município."""
    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = engine.get_municipality_risk_profile(muni_query, uf=uf)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _echo_json(res)
        return
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    click.echo(f"{res.name_muni}/{res.uf} (IBGE {res.code_muni}) | Piloto v0.1={res.is_pilot}")
    click.echo(f"População Censo 2022: {res.censo_2022_population:,} | Domicílios: {res.censo_2022_households:,}")
    click.echo(
        f"Pop. est. em alto risco (R3/R4/ZAS): {res.estimated_population_in_high_risk:,} "
        f"({res.estimated_households_in_high_risk:,} domicílios)"
    )
    click.echo(
        f"Polígonos mapeados: {res.hazard_polygon_count} {res.hazard_counts_by_category} | "
        f"Equipamentos em risco: {res.critical_facilities_inside_risk} | Barragens <=25 km: {res.dams_registered_in_muni_or_25km}"
    )
    click.echo(
        f"Histórico S2iD (1991–2025): {res.s2id_total_records} registros "
        f"({res.s2id_federal_recognitions} reconhecidos, {res.s2id_recent_events_since_2020} desde 2020)"
    )
    click.echo(f"Cobertura: {res.coverage_caveat}")


@main.command("historico")
@click.argument("muni_query")
@click.option("--uf", type=str, default=None)
@click.option("--since", "since_year", type=int, default=None, help="Filtrar ano >= YYYY.")
@click.option("--cobrade", type=str, default=None, help="Prefixo COBRADE (ex.: 12100).")
@click.option("--only-recognized", is_flag=True, help="Apenas reconhecimentos federais SE/ECP.")
@click.option("--limit", type=int, default=25, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def historico_cmd(
    ctx: click.Context,
    muni_query: str,
    uf: str | None,
    since_year: int | None,
    cobrade: str | None,
    only_recognized: bool,
    limit: int,
    as_json: bool,
) -> None:
    """Lista registros e decretos federais (S2iD / Atlas Digital 1991–2025)."""
    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = engine.list_disaster_history(
            muni_query,
            uf=uf,
            since_year=since_year,
            cobrade=cobrade,
            only_recognized=only_recognized,
            limit=limit,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _echo_json(res)
        return
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    click.echo(
        f"{res.name_muni}/{res.uf}: {res.total_matching_records} registros "
        f"({res.federal_recognitions_count} reconhecimentos federais)"
    )
    for r in res.records:
        click.echo(
            f"  - {r.event_date or r.year} [{r.status}] {r.tipologia} (COBRADE {r.cobrade_code}) "
            f"| óbitos={r.deaths}, desabrigados={r.homeless_desabrigados}, desalojados={r.displaced_desalojados}"
        )


@main.command("exposicao")
@click.argument("muni_query")
@click.option("--uf", type=str, default=None)
@click.option("--facility-type", type=click.Choice(["hospital_upa", "ubs_health_clinic", "school"]), default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def exposicao_cmd(
    ctx: click.Context,
    muni_query: str,
    uf: str | None,
    facility_type: str | None,
    as_json: bool,
) -> None:
    """População exposta (Censo 2022) e escolas/hospitais/UBS em áreas de risco."""
    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = engine.get_critical_exposure(muni_query, uf=uf, facility_type=facility_type)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _echo_json(res)
        return
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    click.echo(
        f"{res.name_muni}/{res.uf} | Pop. total Censo 2022: {res.censo_2022_total_population:,} | "
        f"Exposta em alto risco: {res.estimated_population_in_high_risk_polygons:,} "
        f"({res.estimated_households_in_high_risk_polygons:,} domicílios)"
    )
    click.echo(f"Equipamentos DENTRO de área de risco ({len(res.facilities_inside_risk_areas)}):")
    for f in res.facilities_inside_risk_areas[:15]:
        click.echo(f"  - [{f.facility_type}/{f.highest_risk_tier}] {f.name} ({f.intersecting_hazard_categories})")
    click.echo(f"Equipamentos em buffer 250 m ({len(res.facilities_within_250m_buffer)}):")
    for f in res.facilities_within_250m_buffer[:10]:
        click.echo(f"  - [{f.facility_type}] {f.name} (dist={f.distance_to_nearest_r3_r4_m} m)")


@main.command("alertas")
@click.argument("muni_query")
@click.option("--uf", type=str, default=None)
@click.option("--offline", is_flag=True, help="Usar apenas cache local sem rede.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def alertas_cmd(
    ctx: click.Context,
    muni_query: str,
    uf: str | None,
    offline: bool,
    as_json: bool,
) -> None:
    """Alertas ativos INMET/CEMADEN/INPE + chuva medida (CEMADEN 24h) e prevista (Open-Meteo 72h)."""
    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = engine.get_active_alerts(muni_query=muni_query, uf=uf, offline=offline)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _echo_json(res)
        return
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    rc = res.rain_conditions
    click.echo(f"{res.name_muni}/{res.uf} (IBGE {res.code_muni}) | offline={res.offline_mode}")
    if rc:
        click.echo(
            f"Pluviômetros CEMADEN ({rc.cemaden_station_count}): max 24h={rc.cemaden_max_24h_mm} mm "
            f"(atualizado={rc.cemaden_updated_utc}, stale={rc.cemaden_is_stale})"
        )
        click.echo(
            f"Open-Meteo (centroide municipal): ant 24h={rc.open_meteo_past_24h_mm} mm, "
            f"72h={rc.open_meteo_past_72h_mm} mm | prev 24h={rc.open_meteo_next_24h_mm} mm, "
            f"72h={rc.open_meteo_next_72h_mm} mm"
        )
    click.echo(f"Focos INPE 24h: {res.inpe_fire_hotspots_24h} (risco máx={res.inpe_max_fire_risk})")
    click.echo(f"Alertas ativos ({len(res.active_alerts)}):")
    for a in res.active_alerts:
        click.echo(f"  * [{a.agency}/{a.severity}] {a.headline}")


@main.command("status")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def status_cmd(ctx: click.Context, as_json: bool) -> None:
    """Exibe versão do snapshot GeoParquet, arquivos locais e proveniência."""
    engine: AtlasEngine = ctx.obj["engine"]
    res = engine.get_dataset_status()
    if as_json:
        _echo_json(res)
        return
    click.echo(format_cli_safety_banner())
    click.echo("-" * 72)
    click.echo(f"Snapshot: {res.snapshot_tag} | Diretório: {res.data_dir}")
    click.echo(f"geocodebr instalado: {res.geocodebr_available}")
    for f in res.files:
        mb = round(f.size_bytes / 1_048_576, 2)
        click.echo(f"  - {f.filename:34s} | ok={f.exists} | {mb:.2f} MB | linhas={f.row_count}")


@main.command("mapa")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8765, type=int, show_default=True)
@click.pass_context
def mapa_cmd(ctx: click.Context, host: str, port: int) -> None:
    """Inicia o mapa interativo local no navegador (MapLibre GL JS + chuva ao vivo)."""
    from atlas_risco.web.server import run_server

    engine: AtlasEngine = ctx.obj["engine"]
    click.echo(format_cli_safety_banner())
    click.echo(f"Iniciando Atlas Risco BR Map Explorer em http://{host}:{port} ...")
    run_server(engine, host=host, port=port)


@main.command("export-web")
@click.option("--out-dir", type=click.Path(path_type=Path), required=True, help="Diretório de saída estático.")
@click.option("--refresh-live", is_flag=True, help="Embutir snapshot ao vivo de chuva e alertas.")
@click.pass_context
def export_web_cmd(ctx: click.Context, out_dir: Path, refresh_live: bool) -> None:
    """Exporta site estático pronto para GitHub Pages / Cloudflare Pages."""
    from atlas_risco.web.exporter import export_static_site

    engine: AtlasEngine = ctx.obj["engine"]
    summary = export_static_site(engine, out_dir=out_dir, refresh_live=refresh_live)
    click.echo(json.dumps(summary, ensure_ascii=False, indent=2))
