"""Tests for WBS 10.1-10.4: national PMTiles compiler, Range/CORS streaming, DuckDB-Wasm SQL, and live national snapshot."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import pytest
from click.testing import CliRunner


def _create_wbs10_workspace(base_dir: Path) -> tuple[Path, Path]:
    """Create a minimal deterministic national + UF GeoParquet 1.1 test workspace."""
    data_dir = base_dir / "pilot"
    states_dir = base_dir / "states"
    sc_dir = states_dir / "SC"
    data_dir.mkdir(parents=True, exist_ok=True)
    sc_dir.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")

    con.execute(
        f"""
        COPY (
            SELECT
                3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
                TRUE AS is_pilot, TRUE AS has_sgb_mapping, TRUE AS has_bater_mapping,
                278881 AS censo_2022_population, 105000 AS censo_2022_households,
                72000 AS est_pop_high_risk, 26000 AS est_dom_high_risk,
                -43.178 AS centroid_lon, -22.505 AS centroid_lat,
                {{'xmin': -43.25, 'ymin': -22.60, 'xmax': -43.05, 'ymax': -22.40}} AS bbox,
                0.71 AS adapta_landslide_present, 'Alto' AS adapta_landslide_present_class,
                0.76 AS adapta_landslide_2030_opt, 0.82 AS adapta_landslide_2030_pess,
                0.80 AS adapta_landslide_2050_opt, 'Muito Alto' AS adapta_landslide_2050_opt_class,
                0.88 AS adapta_landslide_2050_pess, 'Muito Alto' AS adapta_landslide_2050_pess_class,
                0.65 AS adapta_flood_present, 'Alto' AS adapta_flood_present_class,
                0.66 AS adapta_flood_2030_opt, 0.67 AS adapta_flood_2030_pess,
                0.66 AS adapta_flood_2050_opt, 'Alto' AS adapta_flood_2050_opt_class,
                0.67 AS adapta_flood_2050_pess, 'Alto' AS adapta_flood_2050_pess_class,
                0.35 AS adapta_drought_present, 'Médio' AS adapta_drought_present_class,
                0.31 AS adapta_drought_2030_opt, 0.30 AS adapta_drought_2030_pess,
                0.29 AS adapta_drought_2050_opt, 'Baixo' AS adapta_drought_2050_opt_class,
                0.27 AS adapta_drought_2050_pess, 'Baixo' AS adapta_drought_2050_pess_class,
                ST_GeomFromText('POLYGON((-43.25 -22.60, -43.05 -22.60, -43.05 -22.40, -43.25 -22.40, -43.25 -22.60))') AS geom
            UNION ALL
            SELECT
                4202404, 'Blumenau', 'SC',
                FALSE, TRUE, TRUE,
                0, 0, 0, 0,
                -49.066, -26.919,
                {{'xmin': -49.20, 'ymin': -27.05, 'xmax': -48.95, 'ymax': -26.80}},
                0.62, 'Alto', 0.65, 0.70, 0.68, 'Alto', 0.75, 'Alto',
                0.81, 'Muito Alto', 0.85, 0.90, 0.86, 'Muito Alto', 0.93, 'Muito Alto',
                0.22, 'Baixo', 0.24, 0.28, 0.25, 'Baixo', 0.31, 'Baixo',
                ST_GeomFromText('POLYGON((-49.20 -27.05, -48.95 -27.05, -48.95 -26.80, -49.20 -26.80, -49.20 -27.05))')
            UNION ALL
            SELECT 4314902, 'Porto Alegre', 'RS', TRUE, TRUE, TRUE, 1332845, 520000, 120000, 42000, -51.2177, -30.0346,
                {{'xmin': -51.30, 'ymin': -30.25, 'xmax': -51.05, 'ymax': -29.95}},
                0.30, 'Baixo', 0.32, 0.34, 0.33, 'Baixo', 0.36, 'Baixo', 0.70, 'Alto', 0.72, 0.75, 0.73, 'Alto', 0.78, 'Alto', 0.25, 'Baixo', 0.26, 0.28, 0.27, 'Baixo', 0.30, 'Baixo',
                ST_GeomFromText('POLYGON((-51.30 -30.25, -51.05 -30.25, -51.05 -29.95, -51.30 -29.95, -51.30 -30.25))')
            UNION ALL
            SELECT 3550704, 'São Sebastião', 'SP', TRUE, TRUE, TRUE, 81595, 29000, 19000, 6200, -45.4097, -23.7964,
                {{'xmin': -45.65, 'ymin': -23.85, 'xmax': -45.30, 'ymax': -23.65}},
                0.75, 'Alto', 0.78, 0.82, 0.79, 'Alto', 0.85, 'Muito Alto', 0.65, 'Alto', 0.68, 0.72, 0.69, 'Alto', 0.75, 'Alto', 0.30, 'Baixo', 0.32, 0.35, 0.33, 'Baixo', 0.37, 'Médio',
                ST_GeomFromText('POLYGON((-45.65 -23.85, -45.30 -23.85, -45.30 -23.65, -45.65 -23.65, -45.65 -23.85))')
            UNION ALL
            SELECT 2611606, 'Recife', 'PE', TRUE, TRUE, TRUE, 1488920, 560000, 210000, 74000, -34.8770, -8.0476,
                {{'xmin': -34.98, 'ymin': -8.15, 'xmax': -34.82, 'ymax': -7.95}},
                0.68, 'Alto', 0.70, 0.73, 0.71, 'Alto', 0.76, 'Alto', 0.78, 'Alto', 0.80, 0.84, 0.81, 'Muito Alto', 0.87, 'Muito Alto', 0.50, 'Médio', 0.53, 0.58, 0.55, 'Médio', 0.62, 'Alto',
                ST_GeomFromText('POLYGON((-34.98 -8.15, -34.82 -8.15, -34.82 -7.95, -34.98 -7.95, -34.98 -8.15))')
            UNION ALL
            SELECT 2704302, 'Maceió', 'AL', TRUE, TRUE, TRUE, 957916, 350000, 145000, 51000, -35.7350, -9.6658,
                {{'xmin': -35.85, 'ymin': -9.76, 'xmax': -35.65, 'ymax': -9.55}},
                0.60, 'Médio', 0.62, 0.66, 0.63, 'Alto', 0.69, 'Alto', 0.64, 'Alto', 0.66, 0.70, 0.67, 'Alto', 0.74, 'Alto', 0.45, 'Médio', 0.48, 0.52, 0.49, 'Médio', 0.55, 'Médio',
                ST_GeomFromText('POLYGON((-35.85 -9.76, -35.65 -9.76, -35.65 -9.55, -35.85 -9.55, -35.85 -9.76))')
            UNION ALL
            SELECT 3109006, 'Brumadinho', 'MG', TRUE, TRUE, TRUE, 38915, 14000, 6200, 2100, -44.1997, -20.1436,
                {{'xmin': -44.30, 'ymin': -20.25, 'xmax': -44.05, 'ymax': -20.00}},
                0.45, 'Médio', 0.47, 0.51, 0.48, 'Médio', 0.54, 'Médio', 0.52, 'Médio', 0.54, 0.58, 0.55, 'Médio', 0.61, 'Alto', 0.42, 'Médio', 0.45, 0.49, 0.46, 'Médio', 0.52, 'Médio',
                ST_GeomFromText('POLYGON((-44.30 -20.25, -44.05 -20.25, -44.05 -20.00, -44.30 -20.00, -44.30 -20.25))')
        ) TO '{data_dir / "municipalities_br.parquet"}' (FORMAT PARQUET)
        """
    )

    con.execute(
        f"""
        COPY (
            SELECT
                'DOU_2026_1' AS protocol_s2id, 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
                DATE '2026-03-10' AS event_date, DATE '2026-03-14' AS register_date,
                2026 AS year, '13214' AS cobrade_code, 'Chuvas Intensas' AS tipologia,
                'Meteorológico' AS disaster_group, 'Reconhecido' AS status,
                0 AS deaths, 0 AS injured, 12 AS homeless_desabrigados, 40 AS displaced_desalojados,
                'DOU_PORTARIA_MIDR' AS record_source, 'Portaria nº 890/2026' AS portaria_dou,
                'https://www.gov.br/mdr/Portaria890.pdf' AS dou_url
            UNION ALL
            SELECT
                'SC-S2ID-2023', 4202404, 'Blumenau', 'SC',
                DATE '2023-10-08', DATE '2023-10-15', 2023,
                '12100', 'Inundações', 'Hidrológico', 'Reconhecido',
                2, 5, 180, 420,
                'S2ID_ATLAS_DIGITAL', NULL::VARCHAR, NULL::VARCHAR
        ) TO '{data_dir / "s2id_history_br.parquet"}' (FORMAT PARQUET)
        """
    )

    # Pilot RJ polygons/facilities/dams/CEPs
    con.execute(
        f"""
        COPY (
            SELECT
                'RJ_PET_R4_01' AS polygon_id, 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
                'SGB_RISCO_GEOLOGICO' AS source_id, 'SGB/CPRM' AS source_agency, '2023-05-01' AS survey_date,
                'landslide' AS hazard_category, '11321' AS cobrade_code, 'R4_very_high' AS risk_tier,
                'Morro da Oficina' AS sector_locality, 450 AS surveyed_people_exposed, 400 AS bater2010_people,
                510 AS censo2022_est_pop_exposed, 170 AS censo2022_est_dom_exposed,
                'Remoção preventiva' AS recommended_interventions,
                {{'xmin': -43.185, 'ymin': -22.515, 'xmax': -43.170, 'ymax': -22.495}} AS bbox,
                ST_GeomFromText('POLYGON((-43.185 -22.515, -43.170 -22.515, -43.170 -22.495, -43.185 -22.495, -43.185 -22.515))') AS geom
        ) TO '{data_dir / "hazard_polygons_pilot.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                'CNES_1' AS facility_id, 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
                'hospital_upa' AS facility_type, 'UPA Centro' AS name,
                -43.178 AS lon, -22.505 AS lat,
                ['landslide']::VARCHAR[] AS intersecting_hazard_categories,
                'R4_very_high' AS highest_risk_tier, TRUE AS in_high_risk_polygon,
                0.0 AS distance_to_nearest_r3_r4_m,
                {{'xmin': -43.178, 'ymin': -22.505, 'xmax': -43.178, 'ymax': -22.505}} AS bbox,
                ST_Point(-43.178, -22.505) AS geom
        ) TO '{data_dir / "critical_facilities_pilot.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                'SNISB_1' AS dam_id, 3303906 AS code_muni, 'RJ' AS uf, 'Barragem Teste RJ' AS name,
                'Abastecimento' AS purpose, 'Alta' AS risk_category_cri, 'Alto' AS potential_damage_dpa,
                FALSE AS has_public_breach_polygon, 'ANA_SNISB' AS source_id, 'ANA' AS source_agency,
                -43.190 AS lon, -22.520 AS lat,
                {{'xmin': -43.190, 'ymin': -22.520, 'xmax': -43.190, 'ymax': -22.520}} AS bbox,
                ST_Point(-43.190, -22.520) AS geom
        ) TO '{data_dir / "dams_pilot.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                '25685000' AS cep, 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
                -43.178 AS lon, -22.505 AS lat, 120.0 AS spread_radius_m,
                32 AS address_count, FALSE AS is_general_cep, '88a8' AS h3_r7
        ) TO '{data_dir / "cep_centroids_pilot.parquet"}' (FORMAT PARQUET)
        """
    )

    # SC UF pack with both susceptible_high (must be filtered out) and R4_very_high (kept)
    con.execute(
        f"""
        COPY (
            SELECT
                'SC_BLU_R4_01' AS polygon_id, 4202404 AS code_muni, 'Blumenau' AS name_muni, 'SC' AS uf,
                'SGB_RISCO_GEOLOGICO' AS source_id, 'SGB/CPRM' AS source_agency, '2024-02-01' AS survey_date,
                'flood' AS hazard_category, '12100' AS cobrade_code, 'R4_very_high' AS risk_tier,
                'Vale do Itajaí' AS sector_locality, 920 AS surveyed_people_exposed, 800 AS bater2010_people,
                1050 AS censo2022_est_pop_exposed, 350 AS censo2022_est_dom_exposed,
                'Drenagem' AS recommended_interventions,
                {{'xmin': -49.075, 'ymin': -26.925, 'xmax': -49.055, 'ymax': -26.910}} AS bbox,
                ST_GeomFromText('POLYGON((-49.075 -26.925, -49.055 -26.925, -49.055 -26.910, -49.075 -26.910, -49.075 -26.925))') AS geom
            UNION ALL
            SELECT
                'SC_SUSC_01', 4202404, 'Blumenau', 'SC',
                'SGB_SUSCETIBILIDADE', 'SGB/CPRM', '2020-01-01',
                'landslide', '11321', 'susceptible_high',
                'Área Suscetível Geral', 0, 0, 0, 0, 'Plano Diretor',
                {{'xmin': -49.15, 'ymin': -27.00, 'xmax': -49.10, 'ymax': -26.95}},
                ST_GeomFromText('POLYGON((-49.15 -27.00, -49.10 -27.00, -49.10 -26.95, -49.15 -26.95, -49.15 -27.00))')
        ) TO '{sc_dir / "hazard_polygons_SC.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                'INEP_42' AS facility_id, 4202404 AS code_muni, 'Blumenau' AS name_muni, 'SC' AS uf,
                'school' AS facility_type, 'EEB Blumenau Centro' AS name,
                -49.066 AS lon, -26.919 AS lat,
                ['flood']::VARCHAR[] AS intersecting_hazard_categories,
                'R4_very_high' AS highest_risk_tier, TRUE AS in_high_risk_polygon,
                0.0 AS distance_to_nearest_r3_r4_m,
                {{'xmin': -49.066, 'ymin': -26.919, 'xmax': -49.066, 'ymax': -26.919}} AS bbox,
                ST_Point(-49.066, -26.919) AS geom
        ) TO '{sc_dir / "critical_facilities_SC.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                'SNISB_42' AS dam_id, 4202404 AS code_muni, 'SC' AS uf, 'Barragem Itajaí' AS name,
                'Contenção de Cheias' AS purpose, 'Média' AS risk_category_cri, 'Alto' AS potential_damage_dpa,
                TRUE AS has_public_breach_polygon, 'ANA_SNISB' AS source_id, 'ANA' AS source_agency,
                -49.090 AS lon, -26.930 AS lat,
                {{'xmin': -49.090, 'ymin': -26.930, 'xmax': -49.090, 'ymax': -26.930}} AS bbox,
                ST_Point(-49.090, -26.930) AS geom
        ) TO '{sc_dir / "dams_SC.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                '89010000' AS cep, 4202404 AS code_muni, 'Blumenau' AS name_muni, 'SC' AS uf,
                -49.066 AS lon, -26.919 AS lat, 100.0 AS spread_radius_m,
                50 AS address_count, FALSE AS is_general_cep, '6gjz' AS h3_r7
        ) TO '{sc_dir / "cep_centroids_SC.parquet"}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT
                4202404 AS code_muni, 'Blumenau' AS name_muni, 'SC' AS uf,
                TRUE AS has_sgb_mapping, TRUE AS has_bater_mapping,
                361261 AS censo_2022_population, 134000 AS censo_2022_households,
                48200 AS est_pop_high_risk, 16500 AS est_dom_high_risk
        ) TO '{sc_dir / "muni_stats_SC.parquet"}' (FORMAT PARQUET)
        """
    )
    (sc_dir / "manifest.json").write_text(
        json.dumps({"uf": "SC", "snapshot_tag": "test-v2", "municipality_count": 1}),
        encoding="utf-8",
    )
    (data_dir / "manifest.json").write_text(
        json.dumps({"built_at_utc": "2026-12-06T20:00:00Z", "snapshot_tag": "test-v2"}),
        encoding="utf-8",
    )
    return data_dir, states_dir


def _install_tippecanoe_fallback_if_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    if shutil.which("tippecanoe") and shutil.which("tile-join"):
        return

    from atlas_risco.etl import build_pmtiles

    real_which = shutil.which
    monkeypatch.setattr(
        build_pmtiles.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"tippecanoe", "tile-join"} else real_which(name),
    )

    def _fake_run(args: list[str]) -> None:
        out_idx = args.index("-o") + 1
        Path(args[out_idx]).write_bytes(b"PMTiles\x03" + b"\x00" * 120)

    monkeypatch.setattr(build_pmtiles, "_run_tippecanoe", _fake_run)


def test_build_national_web_pack_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from atlas_risco.cli import main
    from atlas_risco.etl.build_pmtiles import WEB_PARQUET_FILES, build_national_web_pack

    _install_tippecanoe_fallback_if_missing(monkeypatch)
    data_dir, states_dir = _create_wbs10_workspace(tmp_path)
    out_dir = tmp_path / "web_national"
    zip_path = tmp_path / "web-pmtiles-wasm-pack.zip"

    manifest = build_national_web_pack(
        data_dir,
        states_dir,
        out_dir,
        package_zip=zip_path,
        max_zoom=12,
    )
    assert manifest["installed_ufs"] == ["SC"]
    assert manifest["installed_uf_count"] == 1

    pmtiles_path = out_dir / "atlas_risco_br.pmtiles"
    assert pmtiles_path.exists()
    assert pmtiles_path.read_bytes()[:8] == b"PMTiles\x03"

    # Verify all 6 Parquet outputs exist, are non-empty, and contain ZERO GEOMETRY columns
    con = duckdb.connect(":memory:")
    for fname in WEB_PARQUET_FILES:
        pq = out_dir / fname
        assert pq.exists(), f"Missing {fname}"
        desc: list[tuple[Any, ...]] = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{pq}')"
        ).fetchall()
        assert all("GEOMETRY" not in str(r[1]).upper() for r in desc), f"{fname} has GEOMETRY col"
        cnt = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{pq}')").fetchone() or (0,))[0])
        assert cnt > 0, f"{fname} unexpectedly empty"

    # Confirm susceptible_high was excluded from hazards_mapped_br while R4_very_high kept for both UFs
    tiers = {
        r[0]
        for r in con.execute(
            f"SELECT DISTINCT risk_tier FROM read_parquet('{out_dir / 'hazards_mapped_br.parquet'}')"
        ).fetchall()
    }
    assert tiers == {"R4_very_high"}

    # Confirm muni_index_br merged Censo 2022 from muni_stats_SC + AdaptaBrasil + DOU count
    sc_row = con.execute(
        f"""
        SELECT name_norm, has_uf_pack, censo_2022_population, est_pop_high_risk,
               hazard_polygon_count, critical_facilities_inside_risk, dams_count,
               adapta_flood_2050_pess, s2id_federal_recognitions
        FROM read_parquet('{out_dir / "muni_index_br.parquet"}')
        WHERE code_muni = 4202404
        """
    ).fetchone()
    assert sc_row == ("BLUMENAU", True, 361261, 48200, 1, 1, 1, pytest.approx(0.93), 1)

    rj_row = con.execute(
        f"""
        SELECT name_norm, has_uf_pack, dou_recognitions_current_year
        FROM read_parquet('{out_dir / "muni_index_br.parquet"}')
        WHERE code_muni = 3303906
        """
    ).fetchone()
    assert rj_row == ("PETROPOLIS", False, 1)

    assert zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    assert set(WEB_PARQUET_FILES).issubset(names)
    assert {"atlas_risco_br.pmtiles", "web_manifest.json"}.issubset(names)

    # Also test CLI `risco dados compilar-web-nacional`
    cli_out = tmp_path / "web_cli_out"
    monkeypatch.setenv("ATLAS_RISCO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ATLAS_RISCO_STATES_DIR", str(states_dir))
    res = CliRunner().invoke(
        main,
        ["dados", "compilar-web-nacional", "--out-dir", str(cli_out), "--max-zoom", "12"],
    )
    assert res.exit_code == 0, res.output
    assert (cli_out / "atlas_risco_br.pmtiles").exists()


def test_pmtiles_range_cors_and_municipality_search_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from starlette.testclient import TestClient

    from atlas_risco.engine import AtlasEngine
    from atlas_risco.etl.build_pmtiles import build_national_web_pack
    from atlas_risco.web.exporter import export_static_site
    from atlas_risco.web.server import create_app

    _install_tippecanoe_fallback_if_missing(monkeypatch)
    data_dir, states_dir = _create_wbs10_workspace(tmp_path)
    web_pack = tmp_path / "web_national"
    build_national_web_pack(data_dir, states_dir, web_pack, max_zoom=12)

    monkeypatch.setenv("ATLAS_RISCO_WEB_PACK_DIR", str(web_pack))
    engine = AtlasEngine(data_dir=data_dir, states_dir=states_dir)
    app = create_app(engine)
    client = TestClient(app)

    # 1. Municipality search (accent-insensitive + City/UF + IBGE code)
    r_pet = client.get("/api/municipalities", params={"q": "petrop"})
    assert r_pet.status_code == 200
    assert r_pet.json()["results"][0]["code_muni"] == 3303906

    r_blu = client.get("/api/municipalities", params={"q": "Blumenau/SC"})
    assert r_blu.status_code == 200
    blu_hit = r_blu.json()["results"][0]
    assert blu_hit["code_muni"] == 4202404
    assert blu_hit["has_uf_pack"] is True

    r_mcz = client.get("/api/municipalities", params={"q": "Maceio/AL"})
    assert r_mcz.status_code == 200
    assert r_mcz.json()["results"][0]["code_muni"] == 2704302

    # 2. Bootstrap exposes PMTiles & DuckDB-Wasm capability flags
    r_boot = client.get("/api/bootstrap")
    assert r_boot.status_code == 200
    boot = r_boot.json()
    assert len(boot["cities"]) == 6
    assert boot["has_pmtiles"] is True
    assert boot["pmtiles_url"] == "/api/pmtiles"
    assert boot["has_duckdb_wasm"] is True
    assert boot["installed_uf_count"] == 1

    # 3. HTTP Range & CORS on /api/pmtiles and /data/*.parquet
    r_head = client.head("/api/pmtiles", headers={"Origin": "https://example.org"})
    assert r_head.status_code == 200
    assert r_head.headers.get("accept-ranges") == "bytes"
    assert r_head.headers.get("access-control-allow-origin") == "*"

    r_range = client.get(
        "/api/pmtiles",
        headers={"Range": "bytes=0-63", "Origin": "https://example.org"},
    )
    assert r_range.status_code == 206
    assert r_range.headers.get("accept-ranges") == "bytes"
    assert r_range.headers.get("content-range", "").startswith("bytes 0-63/")
    assert r_range.headers.get("access-control-allow-origin") == "*"
    assert r_range.content[:8] == b"PMTiles\x03"
    assert len(r_range.content) == 64

    r_bad = client.get("/api/pmtiles", headers={"Range": "bytes=999999999-1000000100"})
    assert r_bad.status_code == 416

    r_pq = client.get("/data/muni_index_br.parquet", headers={"Range": "bytes=0-3"})
    assert r_pq.status_code == 206
    assert r_pq.content == b"PAR1"

    # 4. Static exporter copies PMTiles + 6 Parquets + rewrites bootstrap
    site_out = tmp_path / "site_out"
    exp = export_static_site(engine, out_dir=site_out, refresh_live=False, web_pack_dir=web_pack)
    assert len(exp["cities_exported"]) == 6
    assert "atlas_risco_br.pmtiles" in exp["copied_pack_files"]
    assert (site_out / "data" / "atlas_risco_br.pmtiles").is_file()
    static_boot = json.loads((site_out / "data" / "bootstrap.json").read_text(encoding="utf-8"))
    assert len(static_boot["cities"]) == 6
    assert static_boot["has_pmtiles"] is True
    assert static_boot["pmtiles_url"] == "./data/atlas_risco_br.pmtiles"
    assert static_boot["has_duckdb_wasm"] is True
    assert "pmtiles@" in (site_out / "index.html").read_text(encoding="utf-8")


def test_duckdb_wasm_scalar_sql_contract_and_js_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atlas_risco.engine import AtlasEngine
    from atlas_risco.etl.build_pmtiles import build_national_web_pack
    from atlas_risco.web.exporter import export_static_site

    _install_tippecanoe_fallback_if_missing(monkeypatch)
    data_dir, states_dir = _create_wbs10_workspace(tmp_path)
    web_pack = tmp_path / "web_national"
    build_national_web_pack(data_dir, states_dir, web_pack, max_zoom=12)

    # Fresh pure-scalar DuckDB connection WITHOUT `LOAD spatial;` (mirrors @duckdb/duckdb-wasm)
    con = duckdb.connect(":memory:")
    hits = con.execute(
        f"""
        SELECT code_muni, name_muni, uf, has_uf_pack
        FROM read_parquet('{web_pack / "muni_index_br.parquet"}')
        WHERE name_norm LIKE '%BLUMENAU%'
        ORDER BY has_uf_pack DESC, censo_2022_population DESC
        LIMIT 12
        """
    ).fetchall()
    assert hits == [(4202404, "Blumenau", "SC", True)]

    m_row = con.execute(
        f"""
        SELECT code_muni, censo_2022_population, est_pop_high_risk,
               hazard_polygon_count, adapta_flood_2050_pess, dou_recognitions_current_year
        FROM read_parquet('{web_pack / "muni_index_br.parquet"}')
        WHERE code_muni = 4202404
        """
    ).fetchone()
    assert m_row == (4202404, 361261, 48200, 1, pytest.approx(0.93), 0)

    cep_row = con.execute(
        f"""
        SELECT cep, code_muni, lon, lat, spread_radius_m, is_general_cep
        FROM read_parquet('{web_pack / "cep_centroids_br.parquet"}')
        WHERE cep = '89010000' LIMIT 1
        """
    ).fetchone()
    assert cep_row == ("89010000", 4202404, pytest.approx(-49.066), pytest.approx(-26.919), 100.0, False)

    fac_rows = con.execute(
        f"""
        SELECT facility_id, facility_type, hazard_categories_csv, in_high_risk_polygon
        FROM read_parquet('{web_pack / "facilities_exposed_br.parquet"}')
        WHERE code_muni = 4202404
        """
    ).fetchall()
    assert fac_rows == [("INEP_42", "school", "flood", True)]

    dam_rows = con.execute(
        f"""
        SELECT dam_id, name, has_public_breach_polygon, lon, lat
        FROM read_parquet('{web_pack / "dams_br.parquet"}')
        WHERE code_muni = 4202404
        """
    ).fetchall()
    assert len(dam_rows) == 1 and dam_rows[0][0] == "SNISB_42"

    haz_rows = con.execute(
        f"""
        SELECT polygon_id, risk_tier, geom_json
        FROM read_parquet('{web_pack / "hazards_mapped_br.parquet"}')
        WHERE xmin <= -49.066 AND xmax >= -49.066 AND ymin <= -26.919 AND ymax >= -26.919
        """
    ).fetchall()
    assert len(haz_rows) == 1
    assert haz_rows[0][0] == "SC_BLU_R4_01"
    assert json.loads(haz_rows[0][2])["type"] == "Polygon"

    s2id_rows = con.execute(
        f"""
        SELECT protocol_s2id, record_source, portaria_dou, dou_url
        FROM read_parquet('{web_pack / "s2id_history_br.parquet"}')
        WHERE code_muni = 3303906
        """
    ).fetchall()
    assert s2id_rows[0][1] == "DOU_PORTARIA_MIDR"
    assert s2id_rows[0][2] == "Portaria nº 890/2026"

    engine = AtlasEngine(data_dir=data_dir, states_dir=states_dir)
    site_out = tmp_path / "site_wasm"
    export_static_site(engine, out_dir=site_out, refresh_live=False, web_pack_dir=web_pack)
    assert (site_out / "duckdb_client.js").is_file()
    index_html = (site_out / "index.html").read_text(encoding="utf-8")
    assert "./duckdb_client.js" in index_html
    assert "/static/duckdb_client.js" not in index_html


def test_national_live_snapshot_api_and_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.testclient import TestClient

    from atlas_risco.engine import AtlasEngine
    from atlas_risco.etl.build_pmtiles import build_national_web_pack
    from atlas_risco.live.cache import write_cached_json
    from atlas_risco.live.national_snapshot import build_national_live_snapshot
    from atlas_risco.web.exporter import export_static_site
    from atlas_risco.web.server import create_app

    _install_tippecanoe_fallback_if_missing(monkeypatch)
    cache_dir = tmp_path / "live_cache"
    monkeypatch.setenv("ATLAS_RISCO_CACHE_DIR", str(cache_dir))

    write_cached_json(
        "cemaden_wsalertas2",
        {
            "atualizado": "2026-12-07 08:00:00",
            "alertas": [
                {
                    "status": 1,
                    "codibge": 4202404,
                    "cod_alerta": "BLU01",
                    "evento": "Risco Hidrológico",
                    "nivel": "Alto",
                    "municipio": "Blumenau",
                    "uf": "SC",
                    "datahoracriacao": "2026-12-07 07:45:00",
                }
            ],
        },
    )
    write_cached_json(
        "cemaden_pluvio_311_24",
        {
            "atualizado": "2026-12-07 08:00:00",
            "estacao": [
                {
                    "idestacao": 101,
                    "codestacao": "420240401A",
                    "codibge": 4202404,
                    "nomeestacao": "Garcia",
                    "latitude": -26.92,
                    "longitude": -49.06,
                    "acumulado": 54.2,
                    "status": "Ativo",
                },
                {
                    "idestacao": 102,
                    "codestacao": "330390601A",
                    "codibge": 3303906,
                    "nomeestacao": "Quitandinha",
                    "latitude": -22.51,
                    "longitude": -43.18,
                    "acumulado": 31.0,
                    "status": "Ativo",
                },
            ],
        },
    )
    write_cached_json(
        "inmet_avisos_ativos",
        {
            "hoje": [
                {
                    "codigo": "AV99",
                    "descricao": "Chuvas Intensas",
                    "severidade": "Perigo",
                    "geocodes": "4202404,3303906",
                    "inicio": "2026-12-07T06:00:00Z",
                    "fim": "2026-12-07T23:59:00Z",
                    "poligono": json.dumps(
                        {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [-49.2, -27.1],
                                    [-48.9, -27.1],
                                    [-48.9, -26.8],
                                    [-49.2, -26.8],
                                    [-49.2, -27.1],
                                ]
                            ],
                        }
                    ),
                }
            ],
            "futuro": [],
        },
    )

    snap = build_national_live_snapshot(offline=True)
    assert snap["summary"]["active_cemaden_alerts_count"] == 1
    assert snap["summary"]["active_inmet_alerts_count"] == 1
    assert snap["summary"]["reporting_gauges_count"] == 2
    assert snap["summary"]["gauges_over_30mm_count"] == 2
    assert snap["summary"]["gauges_over_50mm_count"] == 1
    assert snap["summary"]["municipalities_with_alerts_count"] == 2
    assert snap["muni_rain_max_24h"]["4202404"]["max_24h_mm"] == pytest.approx(54.2)
    assert len(snap["inmet_geojson"]["features"]) == 1

    data_dir, states_dir = _create_wbs10_workspace(tmp_path)
    web_pack = tmp_path / "web_national"
    build_national_web_pack(data_dir, states_dir, web_pack, max_zoom=12)
    monkeypatch.setenv("ATLAS_RISCO_WEB_PACK_DIR", str(web_pack))
    engine = AtlasEngine(data_dir=data_dir, states_dir=states_dir)

    client = TestClient(create_app(engine))
    r_nl = client.get("/api/live-national", params={"offline": "1"})
    assert r_nl.status_code == 200
    assert r_nl.json()["summary"]["reporting_gauges_count"] == 2

    site_out = tmp_path / "site_live_nat"
    exp = export_static_site(engine, out_dir=site_out, refresh_live=False, web_pack_dir=web_pack)
    assert exp["live_national_summary"]["active_cemaden_alerts_count"] == 1
    assert (site_out / "data" / "live_national.json").is_file()
    boot = json.loads((site_out / "data" / "bootstrap.json").read_text(encoding="utf-8"))
    assert boot["has_live_national"] is True
