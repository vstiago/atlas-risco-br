"""National PMTiles vector tile pyramid + DuckDB-Wasm scalar Parquet compiler (WBS 10.1)."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from atlas_risco.constants import resolve_data_dir, resolve_states_dir, strip_accents
from atlas_risco.etl.adaptabrasil import ADAPTA_SPECS
from atlas_risco.snapshots import list_installed_uf_packs, sha256_file

WEB_PARQUET_FILES: tuple[str, ...] = (
    "muni_index_br.parquet",
    "cep_centroids_br.parquet",
    "s2id_history_br.parquet",
    "dams_br.parquet",
    "facilities_exposed_br.parquet",
    "hazards_mapped_br.parquet",
)
PMTILES_FILENAME = "atlas_risco_br.pmtiles"


def _sql_quote_paths(paths: list[Path]) -> str:
    quoted = ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    return f"[{quoted}]"


def _sql_uf_list(ufs: set[str]) -> str:
    return ", ".join(f"'{u}'" for u in sorted(ufs))


def _table_columns(con: duckdb.DuckDBPyConnection, pq_path: Path) -> set[str]:
    return {
        str(r[0])
        for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path}')").fetchall()
    }


def _run_tippecanoe(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Falha ao executar {' '.join(args[:2])} (exit={proc.returncode}): {proc.stderr.strip()}"
        )


def build_national_web_pack(
    data_dir: Path,
    states_dir: Path | None,
    out_dir: Path,
    *,
    package_zip: Path | None = None,
    snapshot_tag: str | None = None,
    max_zoom: int = 14,
    simplify_tol: float = 0.0001,
) -> dict[str, Any]:
    """Compile national PMTiles vector pyramid + 6 scalar DuckDB-Wasm Parquet files."""
    if not shutil.which("tippecanoe") or not shutil.which("tile-join"):
        raise RuntimeError(
            "Utilitários tippecanoe e tile-join não encontrados no PATH. "
            "Instale com `sudo apt-get install -y tippecanoe`."
        )

    muni_pq = data_dir / "municipalities_br.parquet"
    s2id_pq = data_dir / "s2id_history_br.parquet"
    if not muni_pq.exists():
        raise FileNotFoundError(f"Base municipal não encontrada: {muni_pq}")
    if not s2id_pq.exists():
        raise FileNotFoundError(f"Base S2iD não encontrada: {s2id_pq}")

    resolved_tag = snapshot_tag
    manifest_in = data_dir / "manifest.json"
    if resolved_tag is None and manifest_in.exists():
        try:
            resolved_tag = json.loads(manifest_in.read_text(encoding="utf-8")).get("snapshot_tag")
        except Exception:
            resolved_tag = None
    resolved_tag = str(resolved_tag or "v0.2.0-national")

    state_roots = (
        [states_dir]
        if states_dir is not None
        else [data_dir / "states", resolve_states_dir()]
    )
    installed_packs = list_installed_uf_packs(state_roots)
    installed_ufs = {str(p["uf"]).upper() for p in installed_packs}

    haz_files: list[Path] = []
    fac_files: list[Path] = []
    dam_files: list[Path] = []
    cep_files: list[Path] = []
    stat_files: list[Path] = []
    for p in installed_packs:
        uf = str(p["uf"]).upper()
        pdir = Path(str(p["path"]))
        for target, fname in (
            (haz_files, f"hazard_polygons_{uf}.parquet"),
            (fac_files, f"critical_facilities_{uf}.parquet"),
            (dam_files, f"dams_{uf}.parquet"),
            (cep_files, f"cep_centroids_{uf}.parquet"),
            (stat_files, f"muni_stats_{uf}.parquet"),
        ):
            cand = pdir / fname
            if cand.exists():
                target.append(cand)

    pilot_haz = data_dir / "hazard_polygons_pilot.parquet"
    pilot_fac = data_dir / "critical_facilities_pilot.parquet"
    pilot_dam = data_dir / "dams_pilot.parquet"
    pilot_cep = data_dir / "cep_centroids_pilot.parquet"
    not_installed_filter = (
        f"uf NOT IN ({_sql_uf_list(installed_ufs)})" if installed_ufs else "TRUE"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_pmtiles_"))

    try:
        con = duckdb.connect(":memory:")
        con.execute("INSTALL spatial; LOAD spatial;")

        # 1. hazards_mapped_br.parquet (scalar bbox + simplified geom_json, excludes statewide susceptibility)
        haz_parts: list[str] = []
        if haz_files:
            haz_parts.append(
                f"""
                SELECT polygon_id, CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       source_id, source_agency, survey_date, hazard_category, cobrade_code,
                       risk_tier, sector_locality,
                       CAST(surveyed_people_exposed AS INTEGER) AS surveyed_people_exposed,
                       CAST(COALESCE(censo2022_est_pop_exposed, 0) AS INTEGER) AS censo2022_est_pop_exposed,
                       CAST(COALESCE(censo2022_est_dom_exposed, 0) AS INTEGER) AS censo2022_est_dom_exposed,
                       recommended_interventions,
                       CAST(bbox.xmin AS DOUBLE) AS xmin,
                       CAST(bbox.ymin AS DOUBLE) AS ymin,
                       CAST(bbox.xmax AS DOUBLE) AS xmax,
                       CAST(bbox.ymax AS DOUBLE) AS ymax,
                       ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, {float(simplify_tol)})) AS geom_json
                FROM read_parquet({_sql_quote_paths(haz_files)})
                WHERE risk_tier <> 'susceptible_high'
                  AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                """
            )
        if pilot_haz.exists():
            haz_parts.append(
                f"""
                SELECT polygon_id, CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       source_id, source_agency, survey_date, hazard_category, cobrade_code,
                       risk_tier, sector_locality,
                       CAST(surveyed_people_exposed AS INTEGER) AS surveyed_people_exposed,
                       CAST(COALESCE(censo2022_est_pop_exposed, 0) AS INTEGER) AS censo2022_est_pop_exposed,
                       CAST(COALESCE(censo2022_est_dom_exposed, 0) AS INTEGER) AS censo2022_est_dom_exposed,
                       recommended_interventions,
                       CAST(bbox.xmin AS DOUBLE) AS xmin,
                       CAST(bbox.ymin AS DOUBLE) AS ymin,
                       CAST(bbox.xmax AS DOUBLE) AS xmax,
                       CAST(bbox.ymax AS DOUBLE) AS ymax,
                       ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, {float(simplify_tol)})) AS geom_json
                FROM read_parquet('{pilot_haz}')
                WHERE ({not_installed_filter})
                  AND risk_tier <> 'susceptible_high'
                  AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                """
            )
        haz_out = out_dir / "hazards_mapped_br.parquet"
        if haz_parts:
            con.execute(
                f"""
                COPY (
                    SELECT *
                    FROM ({" UNION ALL ".join(haz_parts)})
                    WHERE geom_json IS NOT NULL
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY polygon_id, code_muni ORDER BY source_id) = 1
                    ORDER BY code_muni, xmin, ymin
                ) TO '{haz_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 8192)
                """
            )
        else:
            con.execute(
                f"""
                COPY (
                    SELECT
                        NULL::VARCHAR AS polygon_id, NULL::INTEGER AS code_muni,
                        NULL::VARCHAR AS name_muni, NULL::VARCHAR AS uf,
                        NULL::VARCHAR AS source_id, NULL::VARCHAR AS source_agency,
                        NULL::VARCHAR AS survey_date, NULL::VARCHAR AS hazard_category,
                        NULL::VARCHAR AS cobrade_code, NULL::VARCHAR AS risk_tier,
                        NULL::VARCHAR AS sector_locality, NULL::INTEGER AS surveyed_people_exposed,
                        NULL::INTEGER AS censo2022_est_pop_exposed, NULL::INTEGER AS censo2022_est_dom_exposed,
                        NULL::VARCHAR AS recommended_interventions,
                        NULL::DOUBLE AS xmin, NULL::DOUBLE AS ymin,
                        NULL::DOUBLE AS xmax, NULL::DOUBLE AS ymax,
                        NULL::VARCHAR AS geom_json
                    WHERE FALSE
                ) TO '{haz_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
                """
            )

        # 2. facilities_exposed_br.parquet
        fac_parts: list[str] = []
        if fac_files:
            fac_parts.append(
                f"""
                SELECT facility_id, CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       facility_type, name,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat,
                       array_to_string(COALESCE(intersecting_hazard_categories, []::VARCHAR[]), ',') AS hazard_categories_csv,
                       highest_risk_tier,
                       COALESCE(in_high_risk_polygon, FALSE) AS in_high_risk_polygon,
                       CAST(COALESCE(distance_to_nearest_r3_r4_m, 99999.0) AS DOUBLE) AS distance_to_nearest_r3_r4_m
                FROM read_parquet({_sql_quote_paths(fac_files)})
                WHERE COALESCE(in_high_risk_polygon, FALSE)
                   OR COALESCE(distance_to_nearest_r3_r4_m, 99999.0) <= 250.0
                """
            )
        if pilot_fac.exists():
            fac_parts.append(
                f"""
                SELECT facility_id, CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       facility_type, name,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat,
                       array_to_string(COALESCE(intersecting_hazard_categories, []::VARCHAR[]), ',') AS hazard_categories_csv,
                       highest_risk_tier,
                       COALESCE(in_high_risk_polygon, FALSE) AS in_high_risk_polygon,
                       CAST(COALESCE(distance_to_nearest_r3_r4_m, 99999.0) AS DOUBLE) AS distance_to_nearest_r3_r4_m
                FROM read_parquet('{pilot_fac}')
                WHERE ({not_installed_filter})
                  AND (COALESCE(in_high_risk_polygon, FALSE)
                       OR COALESCE(distance_to_nearest_r3_r4_m, 99999.0) <= 250.0)
                """
            )
        fac_out = out_dir / "facilities_exposed_br.parquet"
        if fac_parts:
            con.execute(
                f"""
                COPY (
                    SELECT *
                    FROM ({" UNION ALL ".join(fac_parts)})
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY facility_id ORDER BY code_muni) = 1
                    ORDER BY code_muni, facility_id
                ) TO '{fac_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
                """
            )
        else:
            con.execute(
                f"""
                COPY (
                    SELECT
                        NULL::VARCHAR AS facility_id, NULL::INTEGER AS code_muni,
                        NULL::VARCHAR AS name_muni, NULL::VARCHAR AS uf,
                        NULL::VARCHAR AS facility_type, NULL::VARCHAR AS name,
                        NULL::DOUBLE AS lon, NULL::DOUBLE AS lat,
                        NULL::VARCHAR AS hazard_categories_csv,
                        NULL::VARCHAR AS highest_risk_tier,
                        NULL::BOOLEAN AS in_high_risk_polygon,
                        NULL::DOUBLE AS distance_to_nearest_r3_r4_m
                    WHERE FALSE
                ) TO '{fac_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
                """
            )

        # 3. dams_br.parquet
        dam_parts: list[str] = []
        if dam_files:
            dam_parts.append(
                f"""
                SELECT dam_id, CAST(code_muni AS INTEGER) AS code_muni, uf, name, purpose,
                       risk_category_cri, potential_damage_dpa,
                       COALESCE(has_public_breach_polygon, FALSE) AS has_public_breach_polygon,
                       source_id, source_agency,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat
                FROM read_parquet({_sql_quote_paths(dam_files)})
                WHERE isfinite(lon) AND isfinite(lat)
                """
            )
        if pilot_dam.exists():
            dam_parts.append(
                f"""
                SELECT dam_id, CAST(code_muni AS INTEGER) AS code_muni, uf, name, purpose,
                       risk_category_cri, potential_damage_dpa,
                       COALESCE(has_public_breach_polygon, FALSE) AS has_public_breach_polygon,
                       source_id, source_agency,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat
                FROM read_parquet('{pilot_dam}')
                WHERE ({not_installed_filter}) AND isfinite(lon) AND isfinite(lat)
                """
            )
        dam_out = out_dir / "dams_br.parquet"
        if dam_parts:
            con.execute(
                f"""
                COPY (
                    SELECT *
                    FROM ({" UNION ALL ".join(dam_parts)})
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY dam_id ORDER BY code_muni) = 1
                    ORDER BY code_muni, dam_id
                ) TO '{dam_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
                """
            )
        else:
            con.execute(
                f"""
                COPY (
                    SELECT
                        NULL::VARCHAR AS dam_id, NULL::INTEGER AS code_muni, NULL::VARCHAR AS uf,
                        NULL::VARCHAR AS name, NULL::VARCHAR AS purpose,
                        NULL::VARCHAR AS risk_category_cri, NULL::VARCHAR AS potential_damage_dpa,
                        NULL::BOOLEAN AS has_public_breach_polygon,
                        NULL::VARCHAR AS source_id, NULL::VARCHAR AS source_agency,
                        NULL::DOUBLE AS lon, NULL::DOUBLE AS lat
                    WHERE FALSE
                ) TO '{dam_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
                """
            )

        # 4. cep_centroids_br.parquet
        cep_parts: list[str] = []
        if cep_files:
            cep_parts.append(
                f"""
                SELECT LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') AS cep,
                       CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat,
                       CAST(COALESCE(spread_radius_m, 150.0) AS DOUBLE) AS spread_radius_m,
                       CAST(COALESCE(address_count, 1) AS INTEGER) AS address_count,
                       COALESCE(is_general_cep, FALSE) AS is_general_cep
                FROM read_parquet({_sql_quote_paths(cep_files)})
                WHERE isfinite(lon) AND isfinite(lat)
                """
            )
        if pilot_cep.exists():
            cep_parts.append(
                f"""
                SELECT LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') AS cep,
                       CAST(code_muni AS INTEGER) AS code_muni, name_muni, uf,
                       CAST(lon AS DOUBLE) AS lon, CAST(lat AS DOUBLE) AS lat,
                       CAST(COALESCE(spread_radius_m, 150.0) AS DOUBLE) AS spread_radius_m,
                       CAST(COALESCE(address_count, 1) AS INTEGER) AS address_count,
                       COALESCE(is_general_cep, FALSE) AS is_general_cep
                FROM read_parquet('{pilot_cep}')
                WHERE ({not_installed_filter}) AND isfinite(lon) AND isfinite(lat)
                """
            )
        cep_out = out_dir / "cep_centroids_br.parquet"
        if cep_parts:
            con.execute(
                f"""
                COPY (
                    SELECT *
                    FROM ({" UNION ALL ".join(cep_parts)})
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY cep ORDER BY address_count DESC) = 1
                    ORDER BY cep
                ) TO '{cep_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 32768)
                """
            )
        else:
            con.execute(
                f"""
                COPY (
                    SELECT
                        NULL::VARCHAR AS cep, NULL::INTEGER AS code_muni,
                        NULL::VARCHAR AS name_muni, NULL::VARCHAR AS uf,
                        NULL::DOUBLE AS lon, NULL::DOUBLE AS lat,
                        NULL::DOUBLE AS spread_radius_m, NULL::INTEGER AS address_count,
                        NULL::BOOLEAN AS is_general_cep
                    WHERE FALSE
                ) TO '{cep_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
                """
            )

        # 5. s2id_history_br.parquet (scalar copy compatible with DuckDB-Wasm)
        s2id_cols = _table_columns(con, s2id_pq)
        rec_expr = "COALESCE(record_source, 'S2ID_ATLAS_DIGITAL')" if "record_source" in s2id_cols else "'S2ID_ATLAS_DIGITAL'"
        port_expr = "portaria_dou" if "portaria_dou" in s2id_cols else "NULL::VARCHAR"
        url_expr = "dou_url" if "dou_url" in s2id_cols else "NULL::VARCHAR"
        s2id_out = out_dir / "s2id_history_br.parquet"
        con.execute(
            f"""
            COPY (
                SELECT
                    CAST(protocol_s2id AS VARCHAR) AS protocol_s2id,
                    CAST(code_muni AS INTEGER) AS code_muni,
                    name_muni,
                    uf,
                    CAST(event_date AS VARCHAR) AS event_date,
                    CAST(register_date AS VARCHAR) AS register_date,
                    CAST(year AS INTEGER) AS year,
                    cobrade_code,
                    tipologia,
                    disaster_group,
                    status,
                    CAST(COALESCE(deaths, 0) AS INTEGER) AS deaths,
                    CAST(COALESCE(injured, 0) AS INTEGER) AS injured,
                    CAST(COALESCE(homeless_desabrigados, 0) AS INTEGER) AS homeless_desabrigados,
                    CAST(COALESCE(displaced_desalojados, 0) AS INTEGER) AS displaced_desalojados,
                    {rec_expr} AS record_source,
                    {port_expr} AS portaria_dou,
                    {url_expr} AS dou_url
                FROM read_parquet('{s2id_pq}')
                ORDER BY code_muni, year DESC, event_date DESC
            ) TO '{s2id_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 32768)
            """
        )

        # 6. muni_index_br.parquet (national directory + Censo 2022 + AdaptaBrasil + precomputed counts)
        muni_cols = _table_columns(con, muni_pq)
        muni_raw_rows = con.execute(
            f"SELECT CAST(code_muni AS INTEGER), name_muni, uf FROM read_parquet('{muni_pq}')"
        ).fetchall()
        con.execute(
            "CREATE TEMP TABLE muni_norm_helper (code_muni INTEGER, name_norm VARCHAR, has_uf_pack BOOLEAN)"
        )
        con.executemany(
            "INSERT INTO muni_norm_helper VALUES (?, ?, ?)",
            [
                (int(cm), strip_accents(str(nm)), str(uf).upper() in installed_ufs)
                for cm, nm, uf in muni_raw_rows
            ],
        )

        if stat_files:
            con.execute(
                f"""
                CREATE TEMP TABLE uf_muni_stats AS
                SELECT CAST(code_muni AS INTEGER) AS code_muni,
                       has_sgb_mapping,
                       has_bater_mapping,
                       CAST(censo_2022_population AS INTEGER) AS censo_2022_population,
                       CAST(censo_2022_households AS INTEGER) AS censo_2022_households,
                       CAST(est_pop_high_risk AS INTEGER) AS est_pop_high_risk,
                       CAST(est_dom_high_risk AS INTEGER) AS est_dom_high_risk
                FROM read_parquet({_sql_quote_paths(stat_files)})
                QUALIFY ROW_NUMBER() OVER (PARTITION BY code_muni ORDER BY censo_2022_population DESC) = 1
                """
            )
        else:
            con.execute(
                """
                CREATE TEMP TABLE uf_muni_stats (
                    code_muni INTEGER, has_sgb_mapping BOOLEAN, has_bater_mapping BOOLEAN,
                    censo_2022_population INTEGER, censo_2022_households INTEGER,
                    est_pop_high_risk INTEGER, est_dom_high_risk INTEGER
                )
                """
            )

        adapta_selects: list[str] = []
        for spec in ADAPTA_SPECS:
            c = spec.col_prefix
            adapta_selects.append(
                f"CAST(m.{c} AS DOUBLE) AS {c}" if c in muni_cols else f"NULL::DOUBLE AS {c}"
            )
            if spec.include_class:
                cc = f"{c}_class"
                adapta_selects.append(
                    f"CAST(m.{cc} AS VARCHAR) AS {cc}"
                    if cc in muni_cols
                    else f"NULL::VARCHAR AS {cc}"
                )
        adapta_sql = ",\n                    ".join(adapta_selects)

        if "bbox" in muni_cols:
            bbox_sql = (
                "CAST(m.bbox.xmin AS DOUBLE) AS xmin, CAST(m.bbox.ymin AS DOUBLE) AS ymin, "
                "CAST(m.bbox.xmax AS DOUBLE) AS xmax, CAST(m.bbox.ymax AS DOUBLE) AS ymax"
            )
        else:
            bbox_sql = (
                "CAST(m.centroid_lon - 0.1 AS DOUBLE) AS xmin, "
                "CAST(m.centroid_lat - 0.1 AS DOUBLE) AS ymin, "
                "CAST(m.centroid_lon + 0.1 AS DOUBLE) AS xmax, "
                "CAST(m.centroid_lat + 0.1 AS DOUBLE) AS ymax"
            )

        cur_year = datetime.now(UTC).year
        muni_idx_out = out_dir / "muni_index_br.parquet"
        con.execute(
            f"""
            COPY (
                WITH haz_agg AS (
                    SELECT code_muni, COUNT(*)::INTEGER AS hazard_polygon_count
                    FROM read_parquet('{haz_out}')
                    GROUP BY code_muni
                ),
                fac_agg AS (
                    SELECT code_muni,
                           SUM(CASE WHEN in_high_risk_polygon THEN 1 ELSE 0 END)::INTEGER AS critical_facilities_inside_risk
                    FROM read_parquet('{fac_out}')
                    GROUP BY code_muni
                ),
                dam_src AS (
                    SELECT dam_id, code_muni, lon, lat FROM read_parquet('{dam_out}')
                ),
                dam_agg AS (
                    SELECT m.code_muni, COUNT(DISTINCT d.dam_id)::INTEGER AS dams_count
                    FROM read_parquet('{muni_pq}') m
                    JOIN dam_src d
                      ON d.code_muni = m.code_muni
                      OR (
                          ABS(d.lat - m.centroid_lat) <= 0.35
                          AND ABS(d.lon - m.centroid_lon) <= 0.45
                          AND 6371000.0 * 2.0 * ASIN(SQRT(
                              POWER(SIN(RADIANS(d.lat - m.centroid_lat) / 2.0), 2)
                              + COS(RADIANS(m.centroid_lat)) * COS(RADIANS(d.lat))
                              * POWER(SIN(RADIANS(d.lon - m.centroid_lon) / 2.0), 2)
                          )) <= 25000.0
                      )
                    GROUP BY m.code_muni
                ),
                s2id_agg AS (
                    SELECT code_muni,
                           COUNT(*)::INTEGER AS s2id_total_records,
                           SUM(CASE WHEN status = 'Reconhecido' THEN 1 ELSE 0 END)::INTEGER AS s2id_federal_recognitions,
                           SUM(CASE WHEN year >= 2020 THEN 1 ELSE 0 END)::INTEGER AS s2id_recent_events_since_2020,
                           SUM(CASE WHEN record_source = 'DOU_PORTARIA_MIDR' AND year >= {cur_year} THEN 1 ELSE 0 END)::INTEGER AS dou_recognitions_current_year
                    FROM read_parquet('{s2id_out}')
                    GROUP BY code_muni
                )
                SELECT
                    CAST(m.code_muni AS INTEGER) AS code_muni,
                    m.name_muni,
                    nh.name_norm,
                    m.uf,
                    COALESCE(m.is_pilot, FALSE) AS is_pilot,
                    nh.has_uf_pack,
                    COALESCE(ms.has_sgb_mapping, m.has_sgb_mapping, FALSE) AS has_sgb_mapping,
                    COALESCE(ms.has_bater_mapping, m.has_bater_mapping, FALSE) AS has_bater_mapping,
                    COALESCE(NULLIF(ms.censo_2022_population, 0), m.censo_2022_population, 0)::INTEGER AS censo_2022_population,
                    COALESCE(NULLIF(ms.censo_2022_households, 0), m.censo_2022_households, 0)::INTEGER AS censo_2022_households,
                    CASE WHEN nh.has_uf_pack THEN COALESCE(ms.est_pop_high_risk, 0) ELSE COALESCE(m.est_pop_high_risk, 0) END::INTEGER AS est_pop_high_risk,
                    CASE WHEN nh.has_uf_pack THEN COALESCE(ms.est_dom_high_risk, 0) ELSE COALESCE(m.est_dom_high_risk, 0) END::INTEGER AS est_dom_high_risk,
                    CAST(m.centroid_lon AS DOUBLE) AS centroid_lon,
                    CAST(m.centroid_lat AS DOUBLE) AS centroid_lat,
                    {bbox_sql},
                    COALESCE(ha.hazard_polygon_count, 0)::INTEGER AS hazard_polygon_count,
                    COALESCE(fa.critical_facilities_inside_risk, 0)::INTEGER AS critical_facilities_inside_risk,
                    COALESCE(da.dams_count, 0)::INTEGER AS dams_count,
                    COALESCE(sa.s2id_total_records, 0)::INTEGER AS s2id_total_records,
                    COALESCE(sa.s2id_federal_recognitions, 0)::INTEGER AS s2id_federal_recognitions,
                    COALESCE(sa.s2id_recent_events_since_2020, 0)::INTEGER AS s2id_recent_events_since_2020,
                    COALESCE(sa.dou_recognitions_current_year, 0)::INTEGER AS dou_recognitions_current_year,
                    {adapta_sql}
                FROM read_parquet('{muni_pq}') m
                JOIN muni_norm_helper nh ON CAST(m.code_muni AS INTEGER) = nh.code_muni
                LEFT JOIN uf_muni_stats ms ON CAST(m.code_muni AS INTEGER) = ms.code_muni
                LEFT JOIN haz_agg ha ON CAST(m.code_muni AS INTEGER) = ha.code_muni
                LEFT JOIN fac_agg fa ON CAST(m.code_muni AS INTEGER) = fa.code_muni
                LEFT JOIN dam_agg da ON CAST(m.code_muni AS INTEGER) = da.code_muni
                LEFT JOIN s2id_agg sa ON CAST(m.code_muni AS INTEGER) = sa.code_muni
                ORDER BY m.code_muni
            ) TO '{muni_idx_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 4096)
            """
        )

        # 7. Export GeoJSONSeq layers and build PMTiles vector pyramid with tippecanoe + tile-join
        pm_parts: list[Path] = []

        if "geom" in muni_cols:
            munis_jsonl = work_dir / "munis.geojsonl"
            m_count = 0
            with munis_jsonl.open("w", encoding="utf-8") as fh:
                m_rows = con.execute(
                    f"""
                    SELECT m.code_muni, idx.name_muni, idx.uf, idx.has_uf_pack,
                           idx.hazard_polygon_count, idx.est_pop_high_risk,
                           idx.s2id_federal_recognitions, idx.dou_recognitions_current_year,
                           idx.adapta_flood_2050_pess, idx.adapta_landslide_2050_pess,
                           idx.adapta_drought_2050_pess,
                           ST_AsGeoJSON(ST_SimplifyPreserveTopology(m.geom, 0.0008)) AS geom_json
                    FROM read_parquet('{muni_pq}') m
                    JOIN read_parquet('{muni_idx_out}') idx ON CAST(m.code_muni AS INTEGER) = idx.code_muni
                    WHERE m.geom IS NOT NULL AND NOT ST_IsEmpty(m.geom)
                    """
                ).fetchall()
                for r in m_rows:
                    if not r[11]:
                        continue
                    feat = {
                        "type": "Feature",
                        "geometry": json.loads(r[11]),
                        "properties": {
                            "code_muni": int(r[0]),
                            "name_muni": r[1],
                            "uf": r[2],
                            "has_uf_pack": bool(r[3]),
                            "hazard_polygon_count": int(r[4] or 0),
                            "est_pop_high_risk": int(r[5] or 0),
                            "s2id_federal_recognitions": int(r[6] or 0),
                            "dou_recognitions_current_year": int(r[7] or 0),
                            "adapta_flood_2050_pess": float(r[8]) if r[8] is not None else None,
                            "adapta_landslide_2050_pess": float(r[9]) if r[9] is not None else None,
                            "adapta_drought_2050_pess": float(r[10]) if r[10] is not None else None,
                        },
                    }
                    fh.write(json.dumps(feat, ensure_ascii=False) + "\n")
                    m_count += 1
            if m_count > 0:
                m_pm = work_dir / "munis.pmtiles"
                _run_tippecanoe(
                    [
                        "tippecanoe",
                        "--force",
                        "-P",
                        "-o",
                        str(m_pm),
                        "-l",
                        "municipalities",
                        "-Z3",
                        "-z10",
                        "--detect-shared-borders",
                        "--coalesce-smallest-as-needed",
                        str(munis_jsonl),
                    ]
                )
                pm_parts.append(m_pm)

        haz_jsonl = work_dir / "hazards.geojsonl"
        h_count = 0
        with haz_jsonl.open("w", encoding="utf-8") as fh:
            for r in con.execute(
                f"""
                SELECT polygon_id, code_muni, name_muni, uf, source_id, hazard_category,
                       risk_tier, sector_locality, censo2022_est_pop_exposed, geom_json
                FROM read_parquet('{haz_out}')
                WHERE geom_json IS NOT NULL
                """
            ).fetchall():
                feat = {
                    "type": "Feature",
                    "geometry": json.loads(r[9]),
                    "properties": {
                        "polygon_id": r[0],
                        "code_muni": int(r[1]),
                        "name_muni": r[2],
                        "uf": r[3],
                        "source_id": r[4],
                        "hazard_category": r[5],
                        "risk_tier": r[6],
                        "sector_locality": r[7],
                        "censo2022_est_pop_exposed": int(r[8] or 0),
                    },
                }
                fh.write(json.dumps(feat, ensure_ascii=False) + "\n")
                h_count += 1
        if h_count > 0:
            h_pm = work_dir / "hazards.pmtiles"
            _run_tippecanoe(
                [
                    "tippecanoe",
                    "--force",
                    "-P",
                    "-o",
                    str(h_pm),
                    "-l",
                    "hazards",
                    "-Z6",
                    f"-z{int(max_zoom)}",
                    "--drop-densest-as-needed",
                    "--extend-zooms-if-still-dropping",
                    str(haz_jsonl),
                ]
            )
            pm_parts.append(h_pm)

        dam_jsonl = work_dir / "dams.geojsonl"
        d_count = 0
        with dam_jsonl.open("w", encoding="utf-8") as fh:
            for r in con.execute(
                f"""
                SELECT dam_id, code_muni, uf, name, purpose, risk_category_cri,
                       potential_damage_dpa, has_public_breach_polygon, source_agency, lon, lat
                FROM read_parquet('{dam_out}')
                """
            ).fetchall():
                feat = {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [float(r[9]), float(r[10])]},
                    "properties": {
                        "dam_id": r[0],
                        "code_muni": int(r[1]),
                        "uf": r[2],
                        "name": r[3],
                        "purpose": r[4],
                        "risk_category_cri": r[5],
                        "potential_damage_dpa": r[6],
                        "has_public_breach_polygon": bool(r[7]),
                        "source_agency": r[8],
                    },
                }
                fh.write(json.dumps(feat, ensure_ascii=False) + "\n")
                d_count += 1
        if d_count > 0:
            d_pm = work_dir / "dams.pmtiles"
            _run_tippecanoe(
                [
                    "tippecanoe",
                    "--force",
                    "-P",
                    "-o",
                    str(d_pm),
                    "-l",
                    "dams",
                    "-Z5",
                    f"-z{int(max_zoom)}",
                    "--drop-densest-as-needed",
                    "-r1",
                    str(dam_jsonl),
                ]
            )
            pm_parts.append(d_pm)

        fac_jsonl = work_dir / "facilities.geojsonl"
        f_count = 0
        with fac_jsonl.open("w", encoding="utf-8") as fh:
            for r in con.execute(
                f"""
                SELECT facility_id, code_muni, uf, facility_type, name,
                       highest_risk_tier, in_high_risk_polygon,
                       distance_to_nearest_r3_r4_m, lon, lat
                FROM read_parquet('{fac_out}')
                """
            ).fetchall():
                feat = {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [float(r[8]), float(r[9])]},
                    "properties": {
                        "facility_id": r[0],
                        "code_muni": int(r[1]),
                        "uf": r[2],
                        "facility_type": r[3],
                        "name": r[4],
                        "highest_risk_tier": r[5],
                        "in_high_risk_polygon": bool(r[6]),
                        "distance_to_nearest_r3_r4_m": float(r[7] or 0.0),
                    },
                }
                fh.write(json.dumps(feat, ensure_ascii=False) + "\n")
                f_count += 1
        if f_count > 0:
            f_pm = work_dir / "facilities.pmtiles"
            _run_tippecanoe(
                [
                    "tippecanoe",
                    "--force",
                    "-P",
                    "-o",
                    str(f_pm),
                    "-l",
                    "facilities",
                    "-Z8",
                    f"-z{int(max_zoom)}",
                    "--drop-densest-as-needed",
                    "-r1",
                    str(fac_jsonl),
                ]
            )
            pm_parts.append(f_pm)

        if not pm_parts:
            raise RuntimeError("Nenhuma camada vetorial disponível para compilar atlas_risco_br.pmtiles.")

        pmtiles_out = out_dir / PMTILES_FILENAME
        _run_tippecanoe(
            [
                "tile-join",
                "--force",
                "--no-tile-size-limit",
                "-n",
                "atlas_risco_br",
                "-o",
                str(pmtiles_out),
                *[str(p) for p in pm_parts],
            ]
        )

        files_meta: dict[str, dict[str, Any]] = {}
        for fn in WEB_PARQUET_FILES:
            fp = out_dir / fn
            rc = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{fp}')").fetchone()[0])
            files_meta[fn] = {
                "size_bytes": fp.stat().st_size,
                "size_mb": round(fp.stat().st_size / 1_048_576, 3),
                "row_count": rc,
                "sha256": sha256_file(fp),
            }
        files_meta[PMTILES_FILENAME] = {
            "size_bytes": pmtiles_out.stat().st_size,
            "size_mb": round(pmtiles_out.stat().st_size / 1_048_576, 3),
            "sha256": sha256_file(pmtiles_out),
        }

        manifest: dict[str, Any] = {
            "schema_version": "0.2.0",
            "snapshot_tag": resolved_tag,
            "built_at_utc": datetime.now(UTC).isoformat(),
            "installed_ufs": sorted(installed_ufs),
            "installed_uf_count": len(installed_ufs),
            "max_zoom": int(max_zoom),
            "files": files_meta,
        }
        manifest_out = out_dir / "web_manifest.json"
        manifest_out.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        if package_zip is not None:
            package_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(package_zip, "w", compression=zipfile.ZIP_STORED) as zf:
                for fn in (*WEB_PARQUET_FILES, PMTILES_FILENAME, "web_manifest.json"):
                    zf.write(out_dir / fn, arcname=fn)
            manifest["package_zip"] = {
                "zip_path": str(package_zip),
                "size_bytes": package_zip.stat().st_size,
                "size_mb": round(package_zip.stat().st_size / 1_048_576, 3),
                "sha256": sha256_file(package_zip),
            }

        return manifest
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compile nationwide PMTiles + scalar DuckDB-Wasm Parquet pack."
    )
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--states-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=Path("data/web_national"))
    parser.add_argument("--package-zip", type=Path, default=None)
    parser.add_argument("--snapshot-tag", type=str, default=None)
    parser.add_argument("--max-zoom", type=int, default=14)
    args = parser.parse_args()

    manifest = build_national_web_pack(
        resolve_data_dir(args.data_dir),
        args.states_dir,
        args.out_dir,
        package_zip=args.package_zip,
        snapshot_tag=args.snapshot_tag,
        max_zoom=args.max_zoom,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
