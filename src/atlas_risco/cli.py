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
@click.option(
    "--data-dir", type=click.Path(path_type=Path), default=None, help="Diretório do pacote GeoParquet."
)
@click.option(
    "--states-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Diretório dos pacotes estaduais (states/<UF>).",
)
@click.pass_context
def main(ctx: click.Context, data_dir: Path | None, states_dir: Path | None) -> None:
    ctx.ensure_object(dict)
    ctx.obj["engine"] = AtlasEngine(data_dir=data_dir, states_dir=states_dir)


@main.command("check")
@click.option("--lat", type=float, default=None, help="Latitude (WGS84 / SIRGAS 2000).")
@click.option("--lon", type=float, default=None, help="Longitude (WGS84 / SIRGAS 2000).")
@click.option(
    "--cep", type=str, default=None, help="CEP brasileiro de 8 dígitos (resolvido 100% offline)."
)
@click.option("--address", type=str, default=None, help="Endereço completo (requer extra [geocode]).")
@click.option(
    "--radius", type=int, default=500, show_default=True, help="Raio de proximidade em metros."
)
@click.option(
    "--live-alerts", is_flag=True, help="Consultar alertas vivos INMET/CEMADEN/INPE/chuva do município."
)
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
    click.echo(
        f"População Censo 2022: {res.censo_2022_population:,} | Domicílios: {res.censo_2022_households:,}"
    )
    click.echo(
        f"Pop. est. em alto risco (R3/R4/ZAS): {res.estimated_population_in_high_risk:,} "
        f"({res.estimated_households_in_high_risk:,} domicílios)"
    )
    click.echo(
        f"Polígonos mapeados: {res.hazard_polygon_count} {res.hazard_counts_by_category} | "
        f"Equipamentos em risco: {res.critical_facilities_inside_risk} | Barragens <=25 km: {res.dams_registered_in_muni_or_25km}"
    )
    click.echo(
        f"Histórico S2iD (1991–2026): {res.s2id_total_records} registros "
        f"({res.s2id_federal_recognitions} reconhecidos, {res.s2id_recent_events_since_2020} desde 2020"
        + (
            f", {res.dou_recognitions_current_year} via Portarias DOU)"
            if res.dou_recognitions_current_year
            else ")"
        )
    )
    if res.climate_projections:
        cp = res.climate_projections
        click.echo("Projeções Climáticas AdaptaBrasil MCTI (Presente -> 2030 / 2050 Pessimista):")
        for h in (cp.landslide, cp.flood_flash_flood, cp.water_stress_drought):
            if h is None:
                continue
            click.echo(
                f"  - {h.hazard_name}: {h.present_score} ({h.present_class or 'N/D'}) -> "
                f"2030={h.y2030_pessimistic} / 2050={h.y2050_pessimistic} ({h.y2050_pessimistic_class or 'N/D'}) "
                f"[tendência={h.trend_2050}]"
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
    """Lista registros e decretos federais (S2iD 1991–2025 + Portarias DOU recentes)."""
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
        dou_tag = f" | DOU: {r.portaria_dou}" if r.portaria_dou else ""
        click.echo(
            f"  - {r.event_date or r.year} [{r.status}] {r.tipologia} (COBRADE {r.cobrade_code})"
            f"{dou_tag} | óbitos={r.deaths}, desabrigados={r.homeless_desabrigados}, desalojados={r.displaced_desalojados}"
        )


@main.command("exposicao")
@click.argument("muni_query")
@click.option("--uf", type=str, default=None)
@click.option(
    "--facility-type", type=click.Choice(["hospital_upa", "ubs_health_clinic", "school"]), default=None
)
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
        click.echo(
            f"  - [{f.facility_type}/{f.highest_risk_tier}] {f.name} ({f.intersecting_hazard_categories})"
        )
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
    if res.installed_uf_packs:
        click.echo(f"\nPacotes estaduais instalados ({len(res.installed_uf_packs)}):")
        for p in res.installed_uf_packs:
            click.echo(
                f"  - UF={p['uf']} | {p.get('municipality_count', '?')} municípios | "
                f"{p.get('total_size_mb', '?')} MB | {p.get('hazard_rows', 0)} polígonos | {p['path']}"
            )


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
@click.option(
    "--out-dir", type=click.Path(path_type=Path), required=True, help="Diretório de saída estático."
)
@click.option("--refresh-live", is_flag=True, help="Embutir snapshot ao vivo de chuva e alertas.")
@click.option(
    "--web-pack-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Diretório contendo atlas_risco_br.pmtiles e Parquets DuckDB-Wasm.",
)
@click.option(
    "--vendor-gis-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Diretório com maplibre-gl.css, maplibre-gl.js e pmtiles.js verificados por SHA-256 para auto-hospedagem.",
)
@click.pass_context
def export_web_cmd(
    ctx: click.Context,
    out_dir: Path,
    refresh_live: bool,
    web_pack_dir: Path | None,
    vendor_gis_dir: Path | None,
) -> None:
    """Exporta site estático pronto para GitHub Pages / Cloudflare Pages."""
    from atlas_risco.web.exporter import export_static_site

    engine: AtlasEngine = ctx.obj["engine"]
    try:
        summary = export_static_site(
            engine,
            out_dir=out_dir,
            refresh_live=refresh_live,
            web_pack_dir=web_pack_dir,
            vendor_gis_dir=vendor_gis_dir,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(summary, ensure_ascii=False, indent=2))


@main.group("dados", help="Gerenciamento de pacotes GeoParquet estaduais (27 UFs) e snapshots.")
def dados_group() -> None:
    pass


@dados_group.command("listar")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def dados_listar_cmd(ctx: click.Context, as_json: bool) -> None:
    """Lista pacotes estaduais (states/<UF>) instalados localmente."""
    from atlas_risco.snapshots import list_installed_uf_packs

    engine: AtlasEngine = ctx.obj["engine"]
    roots = engine._state_roots()
    packs = list_installed_uf_packs(roots)
    if as_json:
        click.echo(
            json.dumps(
                {"state_roots": [str(r) for r in roots], "packs": packs}, ensure_ascii=False, indent=2
            )
        )
        return
    click.echo(f"Diretórios pesquisados: {', '.join(str(r) for r in roots)}")
    if not packs:
        click.echo(
            "Nenhum pacote estadual UF instalado. Use `risco dados baixar --uf <UF>` ou `risco dados compilar-uf --uf <UF>`."
        )
        return
    for p in packs:
        click.echo(
            f"  - {p['uf']} | munis={p.get('municipality_count')} | polígonos={p.get('hazard_rows')} "
            f"| {p.get('total_size_mb')} MB | {p['path']}"
        )


@dados_group.command("compilar-uf")
@click.option("--uf", required=True, help="Sigla da UF (ex.: SE, ES, RS, SP).")
@click.option(
    "--out-dir", type=click.Path(path_type=Path), default=None, help="Diretório raiz de estados."
)
@click.option("--cache-dir", type=click.Path(path_type=Path), default=Path("/tmp/atlas_risco_etl_cache"))
@click.option(
    "--package-zip", type=click.Path(path_type=Path), default=None, help="Empacotar zip uf-<UF>.zip."
)
@click.option(
    "--no-susceptibility",
    is_flag=True,
    help="Omitir cartas de suscetibilidade SGB (pacote mais compacto).",
)
@click.pass_context
def dados_compilar_uf_cmd(
    ctx: click.Context,
    uf: str,
    out_dir: Path | None,
    cache_dir: Path,
    package_zip: Path | None,
    no_susceptibility: bool,
) -> None:
    """Compila dados oficiais primários de uma UF completa para GeoParquet 1.1."""
    from atlas_risco.constants import resolve_states_dir
    from atlas_risco.etl.build_uf import build_uf
    from atlas_risco.snapshots import package_uf_zip

    engine: AtlasEngine = ctx.obj["engine"]
    target_out = out_dir or engine._explicit_states_dir or resolve_states_dir()
    try:
        manifest = build_uf(
            uf,
            target_out,
            cache_dir,
            include_susceptibility=not no_susceptibility,
        )
        if package_zip is not None:
            manifest["package_zip"] = package_uf_zip(target_out / uf.strip().upper(), package_zip)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(manifest, ensure_ascii=False, indent=2))


@dados_group.command("instalar-zip")
@click.argument("zip_path", type=click.Path(path_type=Path, exists=True))
@click.option("--states-dir", type=click.Path(path_type=Path), default=None)
@click.pass_context
def dados_instalar_zip_cmd(ctx: click.Context, zip_path: Path, states_dir: Path | None) -> None:
    """Extrai e valida SHA-256 de um arquivo uf-<UF>.zip localmente."""
    from atlas_risco.constants import resolve_states_dir
    from atlas_risco.snapshots import install_uf_zip

    engine: AtlasEngine = ctx.obj["engine"]
    target_states = states_dir or engine._explicit_states_dir or resolve_states_dir()
    try:
        res = install_uf_zip(zip_path, target_states)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(res, ensure_ascii=False, indent=2))


@dados_group.command("baixar")
@click.option(
    "--uf", type=str, default=None, help="Sigla da UF a baixar do GitHub Releases (ou ALL para todas)."
)
@click.option(
    "--nacional",
    is_flag=True,
    help="Baixar/atualizar núcleo nacional (5.573 municípios + S2iD/DOU + AdaptaBrasil).",
)
@click.option("--todas-ufs", is_flag=True, help="Baixar pacotes vetoriais de todas as 27 UFs.")
@click.option("--tag", type=str, default="latest", show_default=True)
@click.option("--repo", type=str, default="vstiago/atlas-risco-br", show_default=True)
@click.pass_context
def dados_baixar_cmd(
    ctx: click.Context,
    uf: str | None,
    nacional: bool,
    todas_ufs: bool,
    tag: str,
    repo: str,
) -> None:
    """Baixa pacotes GeoParquet pré-compilados (uf-<UF>.zip ou nacional) do GitHub Releases."""
    from atlas_risco.constants import ALL_UFS, resolve_states_dir
    from atlas_risco.snapshots import download_national_core, download_uf_pack

    engine: AtlasEngine = ctx.obj["engine"]
    target_states = engine._explicit_states_dir or resolve_states_dir()
    if not uf and not nacional and not todas_ufs:
        raise click.ClickException("Informe --uf <SIGLA>, --nacional ou --todas-ufs.")

    payload: dict[str, Any] = {"downloaded": []}
    if nacional:
        try:
            payload["national_core"] = download_national_core(engine.data_dir, repo=repo, tag=tag)
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc

    ufs_to_pull: list[str] = []
    if todas_ufs or (uf and uf.strip().upper() == "ALL"):
        ufs_to_pull = list(ALL_UFS)
    elif uf:
        ufs_to_pull = [uf.strip().upper()]

    for target_uf in ufs_to_pull:
        try:
            payload["downloaded"].append(download_uf_pack(target_uf, target_states, repo=repo, tag=tag))
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@dados_group.command("verificar")
@click.option("--uf", type=str, default=None, help="Sigla da UF específica (opcional).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def dados_verificar_cmd(ctx: click.Context, uf: str | None, as_json: bool) -> None:
    """Verifica integridade SHA-256 dos pacotes estaduais instalados."""
    from atlas_risco.snapshots import list_installed_uf_packs, verify_uf_pack

    engine: AtlasEngine = ctx.obj["engine"]
    roots = engine._state_roots()
    if uf:
        uf_dir = engine._find_uf_dir(uf)
        if uf_dir is None:
            raise click.ClickException(f"Pacote UF '{uf.upper()}' não encontrado em {roots}.")
        reports = [verify_uf_pack(uf_dir)]
    else:
        packs = list_installed_uf_packs(roots)
        reports = [verify_uf_pack(Path(str(p["path"]))) for p in packs]

    if as_json:
        click.echo(json.dumps({"verified": reports}, ensure_ascii=False, indent=2))
        return
    if not reports:
        click.echo("Nenhum pacote estadual encontrado para verificar.")
        return
    for r in reports:
        click.echo(f"UF={r['uf']} | valid={r['valid']} | snapshot={r.get('snapshot_tag')} | {r['path']}")
        if not r["valid"]:
            raise click.ClickException(f"Falha na verificação SHA-256 para UF={r['uf']}.")


@dados_group.command("atualizar-adaptabrasil")
@click.option(
    "--cache-dir",
    type=click.Path(path_type=Path),
    default=Path("/tmp/atlas_risco_etl_cache"),
    show_default=True,
)
@click.option("--overwrite", is_flag=True, help="Ignorar cache JSON e baixar novamente da API MCTI.")
@click.pass_context
def dados_atualizar_adaptabrasil_cmd(ctx: click.Context, cache_dir: Path, overwrite: bool) -> None:
    """Enriquece municipalities_br.parquet com projeções 2030/2050 do AdaptaBrasil MCTI."""
    from atlas_risco.etl.adaptabrasil import enrich_municipalities_with_adaptabrasil

    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = enrich_municipalities_with_adaptabrasil(engine._muni_pq(), cache_dir, overwrite=overwrite)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(res, ensure_ascii=False, indent=2))


@dados_group.command("atualizar-dou")
@click.option(
    "--cache-dir",
    type=click.Path(path_type=Path),
    default=Path("/tmp/atlas_risco_etl_cache"),
    show_default=True,
)
@click.option("--max-pages", type=int, default=10, show_default=True)
@click.option("--year", "target_year", type=int, default=None, help="Ano alvo (padrão: ano atual).")
@click.option("--overwrite", is_flag=True, help="Ignorar cache local de boletins MIDR/DOU.")
@click.pass_context
def dados_atualizar_dou_cmd(
    ctx: click.Context,
    cache_dir: Path,
    max_pages: int,
    target_year: int | None,
    overwrite: bool,
) -> None:
    """Captura portarias federais SEDEC/MIDR do ano corrente e atualiza s2id_history_br.parquet."""
    from atlas_risco.etl.dou_portarias import merge_dou_into_s2id_parquet

    engine: AtlasEngine = ctx.obj["engine"]
    try:
        res = merge_dou_into_s2id_parquet(
            engine._s2id_pq(),
            engine._muni_pq(),
            cache_dir,
            max_pages=max_pages,
            target_year=target_year,
            overwrite=overwrite,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(res, ensure_ascii=False, indent=2))


@dados_group.command("compilar-web-nacional")
@click.option(
    "--out-dir",
    type=click.Path(path_type=Path),
    default=Path("data/web_national"),
    show_default=True,
    help="Diretório de saída para PMTiles e Parquets DuckDB-Wasm.",
)
@click.option(
    "--package-zip",
    type=click.Path(path_type=Path),
    default=None,
    help="Empacotar web-pmtiles-wasm-pack.zip.",
)
@click.option("--max-zoom", type=int, default=12, show_default=True)
@click.option("--simplify-tol", type=float, default=0.0001, show_default=True)
@click.option(
    "--snapshot-tag", type=str, default=None, help="Tag opcional do snapshot (padrão: manifest local)."
)
@click.pass_context
def dados_compilar_web_nacional_cmd(
    ctx: click.Context,
    out_dir: Path,
    package_zip: Path | None,
    max_zoom: int,
    simplify_tol: float,
    snapshot_tag: str | None,
) -> None:
    """Compila pirâmide vetorial PMTiles e Parquets escalares DuckDB-Wasm para o Brasil inteiro."""
    from atlas_risco.etl.build_pmtiles import build_national_web_pack

    engine: AtlasEngine = ctx.obj["engine"]
    try:
        manifest = build_national_web_pack(
            engine.data_dir,
            engine._explicit_states_dir,
            out_dir,
            package_zip=package_zip,
            snapshot_tag=snapshot_tag or engine.snapshot_tag,
            max_zoom=max_zoom,
            simplify_tol=simplify_tol,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(manifest, ensure_ascii=False, indent=2))
