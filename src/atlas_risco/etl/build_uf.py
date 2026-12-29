"""Single-UF (27-state) vectorized ETL compiler + national core builder for GeoParquet 1.1.

Usage:
    uv run python -m atlas_risco.etl.build_uf --uf SE --out-dir ~/.local/share/atlas-risco-br/states
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import h3

from atlas_risco.constants import ALL_UFS, classify_hazard_category, strip_accents
from atlas_risco.etl.build_pilot import (
    ANA_FLOOD_REACHES_LAYER,
    ANA_SNISB_LAYER,
    ANM_BREACH_LAYER,
    ANM_DAMS_LAYER,
    CNEFE_BASE,
    GEOBR_BASE,
    IBGE_CENSO2022_GPKG_BASE,
    MIDR_ATLAS_CSV,
    SNAPSHOT_TAG,
    _fetch_anm_breach_kmz_features,
    _fetch_arcgis_geojson,
    _fetch_sgb_wfs_features,
    _load_bater_morador,
    _normalize_risco_tier,
    _parse_int,
    _sha256_file,
    _upgrade_to_geoparquet_1_1,
)
from atlas_risco.http_client import download_file, fetch_json


def tile_bbox(
    bbox: tuple[float, float, float, float], max_span_deg: float = 3.0
) -> list[tuple[float, float, float, float]]:
    """Split a large geographic bounding box into sub-tiles <= max_span_deg for ArcGIS APIs."""
    xmin, ymin, xmax, ymax = bbox
    nx = max(1, math.ceil((xmax - xmin) / max_span_deg))
    ny = max(1, math.ceil((ymax - ymin) / max_span_deg))
    dx = (xmax - xmin) / nx
    dy = (ymax - ymin) / ny
    tiles: list[tuple[float, float, float, float]] = []
    for ix in range(nx):
        for iy in range(ny):
            tiles.append(
                (
                    round(xmin + ix * dx, 6),
                    round(ymin + iy * dy, 6),
                    round(xmin + (ix + 1) * dx, 6),
                    round(ymin + (iy + 1) * dy, 6),
                )
            )
    return tiles


def build_uf(
    uf: str,
    out_dir: Path,
    cache_dir: Path,
    *,
    include_susceptibility: bool = True,
    snapshot_tag: str = SNAPSHOT_TAG,
) -> dict[str, Any]:
    """Compile GeoParquet 1.1 hazard, demographic, facility, dam, and CEP packs for one UF."""
    uf_norm = uf.strip().upper()
    if uf_norm not in ALL_UFS:
        raise ValueError(f"UF inválida '{uf}'. Valores válidos: {', '.join(ALL_UFS)}")

    uf_out = out_dir / uf_norm
    uf_out.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=f"atlas_risco_uf_{uf_norm}_"))

    try:
        con = duckdb.connect(":memory:")
        con.execute("INSTALL spatial; LOAD spatial;")

        print(f"[{uf_norm} 1/6] Downloading & loading geobr v2.0.0 base parquets...")
        muni_raw = download_file(
            f"{GEOBR_BASE}/municipalities_2025_simplified.parquet",
            cache_dir / "municipalities_2025_simplified.parquet",
        )
        bater_raw = download_file(
            f"{GEOBR_BASE}/disasterriskareas_2010.parquet",
            cache_dir / "disasterriskareas_2010.parquet",
        )
        health_raw = download_file(
            f"{GEOBR_BASE}/healthfacilities_202604.parquet",
            cache_dir / "healthfacilities_202604.parquet",
        )
        schools_raw = download_file(
            f"{GEOBR_BASE}/schools_2025.parquet",
            cache_dir / "schools_2025.parquet",
        )
        cep_raw = download_file(
            f"{CNEFE_BASE}/municipio_cep.parquet",
            cache_dir / "municipio_cep.parquet",
        )

        con.execute(
            f"""
            CREATE TABLE uf_munis AS
            SELECT
                CAST(code_muni AS INTEGER) AS code_muni,
                name_muni,
                abbrev_state AS uf,
                ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))) AS geom
            FROM read_parquet('{muni_raw}')
            WHERE abbrev_state = '{uf_norm}'
            """
        )
        muni_count = int((con.execute("SELECT COUNT(*) FROM uf_munis").fetchone() or (0,))[0])
        if muni_count == 0:
            raise RuntimeError(f"Nenhum município encontrado para UF={uf_norm}")

        ext_row = con.execute(
            """
            SELECT MIN(ST_XMin(geom)), MIN(ST_YMin(geom)),
                   MAX(ST_XMax(geom)), MAX(ST_YMax(geom))
            FROM uf_munis
            """
        ).fetchone()
        assert ext_row is not None
        tight_bbox = (float(ext_row[0]), float(ext_row[1]), float(ext_row[2]), float(ext_row[3]))
        pad_bbox = (
            tight_bbox[0] - 0.25,
            tight_bbox[1] - 0.25,
            tight_bbox[2] + 0.25,
            tight_bbox[3] + 0.25,
        )

        print(f"[{uf_norm} 2/6] Fetching SGB/CPRM risco_geologico R3/R4 & high susceptibility...")
        sgb_feats = _fetch_sgb_wfs_features(
            "gestao-territorial:risco_geologico",
            f"uf = '{uf_norm}'",
            sort_by="num_setor",
        )
        print(f"   {uf_norm} SGB risco_geologico sectors: {len(sgb_feats)}")
        sgb_munis_norm: set[str] = {
            strip_accents((f.get("properties") or {}).get("municipio") or "")
            for f in sgb_feats
            if (f.get("properties") or {}).get("municipio")
        }

        suscet_feats: list[dict[str, Any]] = []
        if include_susceptibility:
            for lyr, extra_filter in (
                ("gestao-territorial:suscet_corrida_de_massa", "classe IN ('Alta', 'Suscetível')"),
                ("gestao-territorial:suscet_enxurrada", "classe IN ('Alta', 'Suscetível')"),
                ("gestao-territorial:suscet_inundacao", "classe IN ('Alta', 'Suscetível')"),
                (
                    "gestao-territorial:suscet_movimento_de_massa",
                    "classe = 'Alta' AND area_km2 >= 0.01",
                ),
            ):
                try:
                    batch = _fetch_sgb_wfs_features(
                        lyr,
                        f"uf = '{uf_norm}' AND {extra_filter}",
                        sort_by="fid",
                    )
                    for feat in batch:
                        feat.setdefault("properties", {})["_layer"] = lyr
                    suscet_feats.extend(batch)
                    print(f"   {uf_norm} {lyr}: {len(batch)}")
                except Exception as exc:
                    print(f"   Warning: {uf_norm} {lyr} skipped ({exc})")

        # Maceió subsidence & instability features belong to AL
        maceio_sub_ndjson = work_dir / "maceio_subsidence_raw.jsonl"
        maceio_sub_ndjson.write_text("", encoding="utf-8")
        if uf_norm == "AL":
            maceio_cnt = 0
            with maceio_sub_ndjson.open("w", encoding="utf-8") as fh:
                for lid, label in ((27, "Feição de Instabilidade"), (32, "Abaciamento / Subsidência")):
                    u_mcz = (
                        f"https://geoportal.sgb.gov.br/server/rest/services/sigs_especiais/"
                        f"sig_maceio/MapServer/{lid}/query?where=1%3D1&outFields=*&f=json"
                    )
                    try:
                        payload = fetch_json(u_mcz, timeout=30.0, retries=2)
                        for idx, feat in enumerate(payload.get("features") or []):
                            rings = (feat.get("geometry") or {}).get("rings")
                            if not rings:
                                continue
                            attrs = feat.get("attributes") or {}
                            grau = strip_accents(str(attrs.get("grau_inten") or ""))
                            tier = "R4_very_high" if ("ALTO" in grau or lid == 32) else "R3_high"
                            desc = attrs.get("descricao") or attrs.get("depressao") or label
                            oid = attrs.get("objectid") or idx
                            fh.write(
                                json.dumps(
                                    {
                                        "polygon_id": f"SGB_MCZ_{lid}_{oid}",
                                        "code_muni": 2704302,
                                        "name_muni": "Maceió",
                                        "uf": "AL",
                                        "source_id": "SGB_MACEIO_SUBSIDENCIA",
                                        "source_agency": "Serviço Geológico do Brasil (SGB/CPRM — Ação Emergencial Maceió)",
                                        "survey_date": "2019-03-01",
                                        "hazard_category": "erosion_subsidence",
                                        "cobrade_code": "1.1.4.3.1",
                                        "risk_tier": tier,
                                        "sector_locality": f"{label} ({attrs.get('grau_inten') or 'Crítica'})",
                                        "recommended_interventions": str(desc)[:400],
                                        "geom_json": json.dumps(
                                            {"type": "Polygon", "coordinates": rings}
                                        ),
                                    },
                                    ensure_ascii=False,
                                )
                                + "\n"
                            )
                            maceio_cnt += 1
                    except Exception as exc:
                        print(f"   Warning: sig_maceio layer {lid} skipped ({exc})")
            print(f"   {uf_norm} Maceió subsidence polygons: {maceio_cnt}")

        print(f"[{uf_norm} 3/6] Querying ANA flood reaches & SNISB + ANM dams/breach polygons...")
        ana_reaches: dict[int, dict[str, Any]] = {}
        anm_breach_meta: dict[int, dict[str, Any]] = {}
        snisb_dams: dict[str, dict[str, Any]] = {}
        anm_dams: dict[int, dict[str, Any]] = {}

        tight_tiles = {idx: tb for idx, tb in enumerate(tile_bbox(tight_bbox, max_span_deg=3.0))}
        for tb in tight_tiles.values():
            for feat in _fetch_arcgis_geojson(ANA_FLOOD_REACHES_LAYER, bbox=tb):
                oid = feat.get("properties", {}).get("OBJECTID") or hash(json.dumps(feat["geometry"]))
                ana_reaches[int(oid)] = feat

        for pb in tile_bbox(pad_bbox, max_span_deg=3.0):
            for feat in _fetch_arcgis_geojson(ANM_BREACH_LAYER, bbox=pb, include_anm_sectigo=True):
                oid = feat.get("properties", {}).get("OBJECTID") or hash(json.dumps(feat))
                anm_breach_meta[int(oid)] = feat
            for feat in _fetch_arcgis_geojson(ANA_SNISB_LAYER, bbox=pb):
                cd = str(
                    feat.get("properties", {}).get("BAR_CD_SNISB")
                    or feat.get("properties", {}).get("BAR_CD")
                )
                snisb_dams[cd] = feat
            for feat in _fetch_arcgis_geojson(ANM_DAMS_LAYER, bbox=pb, include_anm_sectigo=True):
                oid = feat.get("properties", {}).get("OBJECTID")
                if oid is not None:
                    anm_dams[int(oid)] = feat

        anm_breach_kmz_feats = _fetch_anm_breach_kmz_features(tight_tiles, cache_dir, cache_key=uf_norm)
        print(
            f"   {uf_norm} ANA reaches={len(ana_reaches)}, ANM breach KMZ={len(anm_breach_kmz_feats)}, "
            f"SNISB dams={len(snisb_dams)}, ANM dams={len(anm_dams)}"
        )

        # Stage NDJSON files
        sgb_ndjson = work_dir / "sgb_raw.jsonl"
        with sgb_ndjson.open("w", encoding="utf-8") as fh:
            for idx, feat in enumerate(sgb_feats):
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                muni_norm = strip_accents(p.get("municipio") or "")
                cat = classify_hazard_category(p.get("tipolo_g1"), p.get("cobrade_01"))
                fh.write(
                    json.dumps(
                        {
                            "polygon_id": str(p.get("num_setor") or f"SGB_{uf_norm}_{idx}"),
                            "uf": uf_norm,
                            "muni_norm": muni_norm,
                            "source_id": "SGB_RISCO_GEOLOGICO",
                            "source_agency": "Serviço Geológico do Brasil (SGB/CPRM)",
                            "survey_date": str(p.get("data_setor") or "2024-01-01")[:10],
                            "hazard_category": cat,
                            "cobrade_code": p.get("cobrade_01"),
                            "risk_tier": _normalize_risco_tier(p.get("grau_risco")),
                            "sector_locality": p.get("local"),
                            "surveyed_people_exposed": _parse_int(p.get("num_pess")),
                            "recommended_interventions": p.get("sug_interv"),
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        suscet_ndjson = work_dir / "suscet_raw.jsonl"
        with suscet_ndjson.open("w", encoding="utf-8") as fh:
            for idx, feat in enumerate(suscet_feats):
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                muni_norm = strip_accents(p.get("municipio") or "")
                cat = classify_hazard_category(p.get("processo"), default="flash_flood")
                fh.write(
                    json.dumps(
                        {
                            "polygon_id": f"SGB_SUSCET_{uf_norm}_{p.get('fid', idx)}_{cat}",
                            "uf": uf_norm,
                            "muni_norm": muni_norm,
                            "source_id": "SGB_SUSCETIBILIDADE",
                            "source_agency": "Serviço Geológico do Brasil (SGB/CPRM)",
                            "survey_date": f"{p.get('ano') or 2021}-01-01",
                            "hazard_category": cat,
                            "cobrade_code": None,
                            "risk_tier": "susceptible_high",
                            "sector_locality": f"Carta de Suscetibilidade ({p.get('processo')} - {p.get('classe')})",
                            "surveyed_people_exposed": None,
                            "recommended_interventions": p.get("projeto"),
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        ana_ndjson = work_dir / "ana_reaches_raw.jsonl"
        with ana_ndjson.open("w", encoding="utf-8") as fh:
            for oid, feat in ana_reaches.items():
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                fh.write(
                    json.dumps(
                        {
                            "polygon_id": f"ANA_TRECHO_{oid}",
                            "source_id": "ANA_VULNERABILIDADE_INUNDACOES",
                            "source_agency": "Agência Nacional de Águas e Saneamento Básico (ANA)",
                            "survey_date": "2014-12-01",
                            "hazard_category": "flood",
                            "cobrade_code": "1.2.1.0.0",
                            "risk_tier": "river_corridor",
                            "sector_locality": (
                                f"Corredor Fluvial 250m — {p.get('NORIOCOMP') or 'Curso d’água'} "
                                f"(Vuln: {p.get('VULNERABILIDADE') or 'N/D'})"
                            ),
                            "recommended_interventions": f"Frequência: {p.get('FREQUENCIA')}; Impacto: {p.get('IMPACTO')}",
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        anm_breach_ndjson = work_dir / "anm_breach_raw.jsonl"
        breach_dam_names: set[str] = set()
        for feat in anm_breach_meta.values():
            b_name = str((feat.get("properties") or {}).get("Barragem") or "").strip()
            if b_name:
                breach_dam_names.add(strip_accents(b_name))
        with anm_breach_ndjson.open("w", encoding="utf-8") as fh:
            for idx, feat in enumerate(anm_breach_kmz_feats):
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                zona_raw = strip_accents(str(p.get("Zona") or ""))
                tier = "zas_self_rescue" if "ZAS" in zona_raw else "zss_secondary"
                barragem = str(p.get("Barragem") or "").strip()
                if barragem:
                    breach_dam_names.add(strip_accents(barragem))
                fh.write(
                    json.dumps(
                        {
                            "polygon_id": f"ANM_MANCHA_{p.get('IDBarragem') or idx}_{zona_raw or 'ZAS'}_{idx}",
                            "source_id": "ANM_SIGBM_MANCHAS",
                            "source_agency": "Agência Nacional de Mineração (ANM / SIGBM)",
                            "survey_date": str(p.get("Data") or "2024-01-01")[:10],
                            "hazard_category": "dam_breach_zas",
                            "cobrade_code": "2.4.1.0.0",
                            "risk_tier": tier,
                            "sector_locality": f"Mancha de Barragem: {barragem} ({p.get('Zona') or 'ZAS/ZSS'})",
                            "recommended_interventions": (
                                f"Empreendedor: {p.get('Empreend') or 'N/D'}; "
                                f"Modo falha: {p.get('ModFalha') or 'N/D'}"
                            ),
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        print(f"[{uf_norm} 4/6] Compiling hazard polygons & intersecting IBGE Censo 2022...")
        con.execute(
            """
            CREATE TABLE hazards_stage (
                polygon_id VARCHAR,
                code_muni INTEGER,
                name_muni VARCHAR,
                uf VARCHAR,
                source_id VARCHAR,
                source_agency VARCHAR,
                survey_date VARCHAR,
                hazard_category VARCHAR,
                cobrade_code VARCHAR,
                risk_tier VARCHAR,
                sector_locality VARCHAR,
                surveyed_people_exposed INTEGER,
                bater2010_people INTEGER,
                recommended_interventions VARCHAR,
                geom GEOMETRY
            )
            """
        )

        if sgb_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                INSERT INTO hazards_stage
                SELECT
                    s.polygon_id, m.code_muni, m.name_muni, m.uf,
                    s.source_id, s.source_agency, s.survey_date, s.hazard_category,
                    s.cobrade_code, s.risk_tier, s.sector_locality, s.surveyed_people_exposed,
                    NULL::INTEGER, s.recommended_interventions,
                    ST_CollectionExtract(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), 3) AS geom
                FROM read_json_auto('{sgb_ndjson}', maximum_object_size=536870912) s
                JOIN uf_munis m ON ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), m.geom)
                """
            )

        if maceio_sub_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                INSERT INTO hazards_stage
                SELECT
                    s.polygon_id, s.code_muni, s.name_muni, s.uf,
                    s.source_id, s.source_agency, s.survey_date, s.hazard_category,
                    s.cobrade_code, s.risk_tier, s.sector_locality, NULL::INTEGER,
                    NULL::INTEGER, s.recommended_interventions,
                    ST_CollectionExtract(
                        ST_MakeValid(
                            ST_Transform(ST_GeomFromGeoJSON(s.geom_json), 'EPSG:31985', 'EPSG:4326', always_xy := true)
                        ),
                        3
                    ) AS geom
                FROM read_json_auto('{maceio_sub_ndjson}', maximum_object_size=536870912) s
                """
            )

        if suscet_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                INSERT INTO hazards_stage
                SELECT
                    s.polygon_id, m.code_muni, m.name_muni, m.uf,
                    s.source_id, s.source_agency, s.survey_date, s.hazard_category,
                    s.cobrade_code, s.risk_tier, s.sector_locality, NULL::INTEGER,
                    NULL::INTEGER, s.recommended_interventions,
                    ST_CollectionExtract(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), 3) AS geom
                FROM read_json_auto('{suscet_ndjson}', maximum_object_size=536870912) s
                JOIN uf_munis m ON ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), m.geom)
                """
            )

        bater_morador = _load_bater_morador(cache_dir)
        bater_rows = con.execute(
            f"""
            SELECT CAST(code_muni AS INTEGER), name_muni, abbrev_state, geo_bater, origem, acuracia, obs,
                   ST_AsWKB(ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))))
            FROM read_parquet('{bater_raw}')
            WHERE abbrev_state = '{uf_norm}'
            """
        ).fetchall()
        bater_munis_uf: set[int] = set()
        for cm, nm, b_uf, geo_bater, origem, acuracia, obs, wkb in bater_rows:
            bater_munis_uf.add(int(cm))
            _, ppl = bater_morador.get(str(geo_bater), (0, 0))
            cat = classify_hazard_category(obs, default="landslide")
            con.execute(
                "INSERT INTO hazards_stage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ST_GeomFromWKB(?))",
                [
                    f"BATER_{geo_bater}",
                    int(cm),
                    nm,
                    b_uf,
                    "IBGE_CEMADEN_BATER_2018",
                    "IBGE + CEMADEN (Base Territorial Estatística de Áreas de Risco)",
                    "2017-04-30",
                    cat,
                    None,
                    "R3_high",
                    f"Área BATER {geo_bater} ({origem or 'Setor'}; Acurácia: {acuracia or 'N/D'})",
                    ppl or None,
                    ppl or None,
                    obs,
                    bytes(wkb),
                ],
            )

        if ana_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                INSERT INTO hazards_stage
                SELECT
                    a.polygon_id || '_' || CAST(m.code_muni AS VARCHAR),
                    m.code_muni, m.name_muni, m.uf,
                    a.source_id, a.source_agency, a.survey_date, a.hazard_category,
                    a.cobrade_code, a.risk_tier, a.sector_locality, NULL::INTEGER,
                    NULL::INTEGER, a.recommended_interventions,
                    ST_CollectionExtract(
                        ST_MakeValid(
                            ST_Intersection(
                                ST_Transform(
                                    ST_Buffer(
                                        ST_Transform(ST_GeomFromGeoJSON(a.geom_json), 'EPSG:4326', 'EPSG:5880', always_xy := true),
                                        250.0
                                    ),
                                    'EPSG:5880', 'EPSG:4326', always_xy := true
                                ),
                                m.geom
                            )
                        ),
                        3
                    ) AS geom
                FROM read_json_auto('{ana_ndjson}', maximum_object_size=536870912) a
                CROSS JOIN uf_munis m
                WHERE ST_Intersects(
                    ST_Transform(
                        ST_Buffer(
                            ST_Transform(ST_GeomFromGeoJSON(a.geom_json), 'EPSG:4326', 'EPSG:5880', always_xy := true),
                            250.0
                        ),
                        'EPSG:5880', 'EPSG:4326', always_xy := true
                    ),
                    m.geom
                )
                """
            )

        if anm_breach_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                INSERT INTO hazards_stage
                SELECT
                    b.polygon_id || '_' || CAST(m.code_muni AS VARCHAR),
                    m.code_muni, m.name_muni, m.uf,
                    b.source_id, b.source_agency, b.survey_date, b.hazard_category,
                    b.cobrade_code, b.risk_tier, b.sector_locality, NULL::INTEGER,
                    NULL::INTEGER, b.recommended_interventions,
                    ST_CollectionExtract(
                        ST_MakeValid(ST_Intersection(ST_MakeValid(ST_GeomFromGeoJSON(b.geom_json)), m.geom)),
                        3
                    ) AS geom
                FROM read_json_auto('{anm_breach_ndjson}', maximum_object_size=536870912) b
                CROSS JOIN uf_munis m
                WHERE ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(b.geom_json)), m.geom)
                """
            )

        con.execute(
            "DELETE FROM hazards_stage WHERE geom IS NULL OR ST_IsEmpty(geom) OR ST_Area(geom) = 0"
        )

        print(f"[{uf_norm} 5/6] Downloading Censo 2022 {uf_norm} GeoPackage & computing exposure...")
        gpkg_url = f"{IBGE_CENSO2022_GPKG_BASE}/{uf_norm}/{uf_norm}_setores_CD2022.gpkg"
        gpkg_path = download_file(gpkg_url, cache_dir / f"{uf_norm}_setores_CD2022.gpkg", timeout=480.0)
        con.execute(
            f"""
            CREATE TABLE censo_tracts_uf AS
            SELECT
                s.CD_SETOR AS cd_setor,
                TRY_CAST(s.CD_MUN AS INTEGER) AS code_muni,
                COALESCE(TRY_CAST(s.v0001 AS DOUBLE), 0.0) AS v0001,
                COALESCE(TRY_CAST(s.v0002 AS DOUBLE), 0.0) AS v0002,
                ST_Transform(ST_MakeValid(s.geom), 'EPSG:4674', 'EPSG:5880', always_xy := true) AS geom_5880
            FROM ST_Read('{gpkg_path}') s
            JOIN uf_munis m ON TRY_CAST(s.CD_MUN AS INTEGER) = m.code_muni
            """
        )

        con.execute(
            """
            CREATE TABLE hazards_enriched AS
            WITH h5880 AS (
                SELECT
                    rowid AS hid,
                    *,
                    ST_MakeValid(ST_Transform(geom, 'EPSG:4326', 'EPSG:5880', always_xy := true)) AS geom_5880
                FROM hazards_stage
            ),
            weights AS (
                SELECT
                    h.hid,
                    CAST(ROUND(SUM(
                        t.v0001 * (ST_Area(ST_Intersection(t.geom_5880, h.geom_5880)) / NULLIF(ST_Area(t.geom_5880), 0.0))
                    )) AS INTEGER) AS censo2022_est_pop_exposed,
                    CAST(ROUND(SUM(
                        t.v0002 * (ST_Area(ST_Intersection(t.geom_5880, h.geom_5880)) / NULLIF(ST_Area(t.geom_5880), 0.0))
                    )) AS INTEGER) AS censo2022_est_dom_exposed
                FROM h5880 h
                JOIN censo_tracts_uf t
                  ON h.code_muni = t.code_muni
                 AND ST_Intersects(t.geom_5880, h.geom_5880)
                GROUP BY h.hid
            )
            SELECT
                h.polygon_id, h.code_muni, h.name_muni, h.uf,
                h.source_id, h.source_agency, h.survey_date, h.hazard_category,
                h.cobrade_code, h.risk_tier, h.sector_locality,
                h.surveyed_people_exposed, h.bater2010_people,
                COALESCE(w.censo2022_est_pop_exposed, 0) AS censo2022_est_pop_exposed,
                COALESCE(w.censo2022_est_dom_exposed, 0) AS censo2022_est_dom_exposed,
                h.recommended_interventions,
                {'xmin': ST_XMin(h.geom), 'ymin': ST_YMin(h.geom), 'xmax': ST_XMax(h.geom), 'ymax': ST_YMax(h.geom)} AS bbox,
                h.geom
            FROM h5880 h
            LEFT JOIN weights w ON h.hid = w.hid
            """
        )

        con.execute(
            """
            CREATE TABLE muni_high_risk_union AS
            SELECT
                code_muni,
                ST_MakeValid(
                    ST_Union_Agg(
                        ST_MakeValid(ST_Transform(geom, 'EPSG:4326', 'EPSG:5880', always_xy := true))
                    )
                ) AS union_5880
            FROM hazards_enriched
            WHERE risk_tier IN ('R4_very_high', 'R3_high', 'zas_self_rescue')
            GROUP BY code_muni
            """
        )
        con.execute(
            """
            CREATE TABLE muni_exposure_summary AS
            WITH totals AS (
                SELECT code_muni,
                       CAST(ROUND(SUM(v0001)) AS INTEGER) AS censo_2022_population,
                       CAST(ROUND(SUM(v0002)) AS INTEGER) AS censo_2022_households
                FROM censo_tracts_uf
                GROUP BY code_muni
            ),
            exposed AS (
                SELECT
                    u.code_muni,
                    CAST(ROUND(SUM(
                        t.v0001 * (ST_Area(ST_Intersection(t.geom_5880, u.union_5880)) / NULLIF(ST_Area(t.geom_5880), 0.0))
                    )) AS INTEGER) AS est_pop_high_risk,
                    CAST(ROUND(SUM(
                        t.v0002 * (ST_Area(ST_Intersection(t.geom_5880, u.union_5880)) / NULLIF(ST_Area(t.geom_5880), 0.0))
                    )) AS INTEGER) AS est_dom_high_risk
                FROM muni_high_risk_union u
                JOIN censo_tracts_uf t
                  ON u.code_muni = t.code_muni
                 AND ST_Intersects(t.geom_5880, u.union_5880)
                GROUP BY u.code_muni
            )
            SELECT
                t.code_muni,
                t.censo_2022_population,
                t.censo_2022_households,
                COALESCE(e.est_pop_high_risk, 0) AS est_pop_high_risk,
                COALESCE(e.est_dom_high_risk, 0) AS est_dom_high_risk
            FROM totals t
            LEFT JOIN exposed e ON t.code_muni = e.code_muni
            """
        )

        haz_file = f"hazard_polygons_{uf_norm}.parquet"
        haz_out = uf_out / haz_file
        con.execute(
            f"""
            COPY (
                SELECT * FROM hazards_enriched
                ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
            ) TO '{haz_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
            """
        )
        _upgrade_to_geoparquet_1_1(haz_out)

        print(f"[{uf_norm} 6/6] Compiling facilities, dams, CEPs & muni_stats_{uf_norm}...")
        con.execute(
            f"""
            CREATE TABLE facilities_stage AS
            SELECT
                'CNES_' || CAST(co_cnes AS VARCHAR) AS facility_id,
                TRY_CAST(code_muni AS INTEGER) AS code_muni,
                name_muni,
                abbrev_state AS uf,
                CASE
                    WHEN tp_unidade IN (5, 7, 15, 20, 21, 73) THEN 'hospital_upa'
                    ELSE 'ubs_health_clinic'
                END AS facility_type,
                COALESCE(NULLIF(TRIM(no_fantasia), ''), no_razao_social, 'Estabelecimento de Saúde') AS name,
                ST_GeomFromWKB(ST_AsWKB(geometry)) AS geom
            FROM read_parquet('{health_raw}')
            WHERE abbrev_state = '{uf_norm}'
              AND TRY_CAST(code_muni AS INTEGER) IS NOT NULL
              AND tp_unidade IN (1, 2, 5, 7, 15, 20, 21, 73)
              AND geometry IS NOT NULL
            UNION ALL
            SELECT
                'INEP_' || CAST(TRY_CAST(code_school AS BIGINT) AS VARCHAR) AS facility_id,
                TRY_CAST(code_muni AS INTEGER) AS code_muni,
                name_muni,
                abbrev_state AS uf,
                'school' AS facility_type,
                COALESCE(NULLIF(TRIM(name_school), ''), 'Escola') AS name,
                ST_GeomFromWKB(ST_AsWKB(geometry)) AS geom
            FROM read_parquet('{schools_raw}')
            WHERE abbrev_state = '{uf_norm}'
              AND TRY_CAST(code_muni AS INTEGER) IS NOT NULL
              AND TRY_CAST(code_school AS BIGINT) IS NOT NULL
              AND COALESCE(tp_situacao_funcionamento, 1) = 1
              AND geometry IS NOT NULL
            """
        )
        con.execute(
            "DELETE FROM facilities_stage WHERE geom IS NULL OR ST_IsEmpty(geom) OR NOT isfinite(ST_X(geom)) OR NOT isfinite(ST_Y(geom))"
        )
        con.execute(
            """
            CREATE TABLE facilities_enriched AS
            WITH f5880 AS (
                SELECT
                    *,
                    ST_X(geom) AS lon,
                    ST_Y(geom) AS lat,
                    ST_Transform(geom, 'EPSG:4326', 'EPSG:5880', always_xy := true) AS geom_5880
                FROM facilities_stage
            ),
            h5880 AS (
                SELECT
                    code_muni, hazard_category, risk_tier,
                    ST_Transform(geom, 'EPSG:4326', 'EPSG:5880', always_xy := true) AS geom_5880
                FROM hazards_enriched
            ),
            hits AS (
                SELECT
                    f.facility_id,
                    LIST(DISTINCT h.hazard_category) AS intersecting_hazard_categories,
                    MAX(CASE h.risk_tier
                        WHEN 'R4_very_high' THEN 6
                        WHEN 'zas_self_rescue' THEN 5
                        WHEN 'R3_high' THEN 4
                        WHEN 'zss_secondary' THEN 3
                        WHEN 'susceptible_high' THEN 2
                        WHEN 'river_corridor' THEN 1
                        ELSE 0
                    END) AS max_rank
                FROM f5880 f
                JOIN h5880 h ON f.code_muni = h.code_muni AND ST_Intersects(f.geom_5880, h.geom_5880)
                GROUP BY f.facility_id
            ),
            dists AS (
                SELECT
                    f.facility_id,
                    MIN(ST_Distance(f.geom_5880, h.geom_5880)) AS dist_r3_r4_m
                FROM f5880 f
                JOIN h5880 h
                  ON f.code_muni = h.code_muni
                 AND h.risk_tier IN ('R4_very_high', 'R3_high', 'zas_self_rescue')
                GROUP BY f.facility_id
            )
            SELECT
                f.facility_id, f.code_muni, f.name_muni, f.uf, f.facility_type, f.name,
                f.lon, f.lat,
                COALESCE(ht.intersecting_hazard_categories, []::VARCHAR[]) AS intersecting_hazard_categories,
                CASE ht.max_rank
                    WHEN 6 THEN 'R4_very_high'
                    WHEN 5 THEN 'zas_self_rescue'
                    WHEN 4 THEN 'R3_high'
                    WHEN 3 THEN 'zss_secondary'
                    WHEN 2 THEN 'susceptible_high'
                    WHEN 1 THEN 'river_corridor'
                    ELSE NULL
                END AS highest_risk_tier,
                COALESCE(ht.max_rank >= 3, FALSE) AS in_high_risk_polygon,
                ROUND(COALESCE(d.dist_r3_r4_m, 99999.0), 1) AS distance_to_nearest_r3_r4_m,
                {'xmin': f.lon, 'ymin': f.lat, 'xmax': f.lon, 'ymax': f.lat} AS bbox,
                f.geom
            FROM f5880 f
            LEFT JOIN hits ht ON f.facility_id = ht.facility_id
            LEFT JOIN dists d ON f.facility_id = d.facility_id
            """
        )
        fac_file = f"critical_facilities_{uf_norm}.parquet"
        fac_out = uf_out / fac_file
        con.execute(
            f"""
            COPY (
                SELECT * FROM facilities_enriched
                ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
            ) TO '{fac_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
            """
        )
        _upgrade_to_geoparquet_1_1(fac_out)

        dams_ndjson = work_dir / "dams_raw.jsonl"
        with dams_ndjson.open("w", encoding="utf-8") as fh:
            for cd, feat in snisb_dams.items():
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                nm = str(p.get("BAR_NM_NOME") or "Barragem SNISB").strip()
                fh.write(
                    json.dumps(
                        {
                            "dam_id": f"SNISB_{cd}",
                            "name": nm,
                            "purpose": str(p.get("USO_PRINCIPAL") or "Uso múltiplo / Hídrico"),
                            "risk_category_cri": str(p.get("CLR_DS") or p.get("NIVEL_PERIGO") or "N/D"),
                            "potential_damage_dpa": str(p.get("BAR_DS_CLASSE") or p.get("DPA") or "N/D"),
                            "has_public_breach_polygon": strip_accents(nm) in breach_dam_names,
                            "source_id": "ANA_SNISB",
                            "source_agency": "Agência Nacional de Águas (ANA / SNISB)",
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            for oid, feat in anm_dams.items():
                geom = feat.get("geometry")
                if not geom:
                    continue
                p = feat.get("properties") or {}
                nm = str(p.get("NMBarragem") or "Barragem de Mineração").strip()
                fh.write(
                    json.dumps(
                        {
                            "dam_id": f"ANM_{oid}",
                            "name": nm,
                            "purpose": f"Mineração ({p.get('NMMinerio') or 'Rejeito'})",
                            "risk_category_cri": str(p.get("DSCategoriaRisco") or "N/D"),
                            "potential_damage_dpa": str(p.get("DSDanoPotencialAssociado") or "N/D"),
                            "has_public_breach_polygon": True,
                            "source_id": "ANM_SIGBM",
                            "source_agency": "Agência Nacional de Mineração (ANM / SIGBM)",
                            "geom_json": json.dumps(geom),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        dams_file = f"dams_{uf_norm}.parquet"
        dams_out = uf_out / dams_file
        if dams_ndjson.stat().st_size > 0:
            con.execute(
                f"""
                CREATE TABLE dams_enriched AS
                WITH raw AS (
                    SELECT *, ST_GeomFromGeoJSON(geom_json) AS geom
                    FROM read_json_auto('{dams_ndjson}', maximum_object_size=536870912)
                ),
                nearest AS (
                    SELECT
                        r.dam_id, m.code_muni, m.uf,
                        ROW_NUMBER() OVER (PARTITION BY r.dam_id ORDER BY ST_Distance(r.geom, m.geom)) AS rn
                    FROM raw r
                    CROSS JOIN uf_munis m
                )
                SELECT
                    r.dam_id, n.code_muni, n.uf, r.name, r.purpose,
                    r.risk_category_cri, r.potential_damage_dpa,
                    r.has_public_breach_polygon, r.source_id, r.source_agency,
                    ST_X(r.geom) AS lon, ST_Y(r.geom) AS lat,
                    {{'xmin': ST_X(r.geom), 'ymin': ST_Y(r.geom), 'xmax': ST_X(r.geom), 'ymax': ST_Y(r.geom)}} AS bbox,
                    r.geom
                FROM raw r
                JOIN nearest n ON r.dam_id = n.dam_id AND n.rn = 1
                """
            )
        else:
            con.execute(
                """
                CREATE TABLE dams_enriched (
                    dam_id VARCHAR, code_muni INTEGER, uf VARCHAR, name VARCHAR,
                    purpose VARCHAR, risk_category_cri VARCHAR, potential_damage_dpa VARCHAR,
                    has_public_breach_polygon BOOLEAN, source_id VARCHAR, source_agency VARCHAR,
                    lon DOUBLE, lat DOUBLE,
                    bbox STRUCT(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE),
                    geom GEOMETRY
                )
                """
            )
        con.execute(
            "DELETE FROM dams_enriched WHERE geom IS NULL OR ST_IsEmpty(geom) OR NOT isfinite(lon) OR NOT isfinite(lat)"
        )
        con.execute(
            f"""
            COPY (
                SELECT * FROM dams_enriched
                ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
            ) TO '{dams_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
            """
        )
        _upgrade_to_geoparquet_1_1(dams_out)

        cep_file = f"cep_centroids_{uf_norm}.parquet"
        cep_out = uf_out / cep_file
        con.execute(
            f"""
            CREATE TABLE cep_stage AS
            SELECT
                LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') AS cep,
                TRY_CAST(code_muni AS INTEGER) AS code_muni,
                municipio AS name_muni,
                estado AS uf,
                TRY_CAST(lon AS DOUBLE) AS lon,
                TRY_CAST(lat AS DOUBLE) AS lat,
                COALESCE(TRY_CAST(desvio_metros AS DOUBLE), 150.0) AS spread_radius_m,
                COALESCE(TRY_CAST(n_casos AS INTEGER), 1) AS address_count,
                (
                    LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') LIKE '%000'
                    OR COALESCE(TRY_CAST(desvio_metros AS DOUBLE), 0.0) >= 1500.0
                ) AS is_general_cep
            FROM read_parquet('{cep_raw}')
            WHERE estado = '{uf_norm}'
              AND TRY_CAST(code_muni AS INTEGER) IS NOT NULL
              AND TRY_CAST(lon AS DOUBLE) IS NOT NULL
              AND TRY_CAST(lat AS DOUBLE) IS NOT NULL
            """
        )
        cep_rows = con.execute(
            "SELECT cep, code_muni, name_muni, uf, lon, lat, spread_radius_m, address_count, is_general_cep FROM cep_stage"
        ).fetchall()
        con.execute(
            """
            CREATE TABLE cep_enriched (
                cep VARCHAR, code_muni INTEGER, name_muni VARCHAR, uf VARCHAR,
                lon DOUBLE, lat DOUBLE, spread_radius_m DOUBLE,
                address_count INTEGER, is_general_cep BOOLEAN, h3_r7 VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO cep_enriched VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (c, cm, nm, c_uf, lon, lat, rad, cnt, gen, h3.latlng_to_cell(lat, lon, 7))
                for c, cm, nm, c_uf, lon, lat, rad, cnt, gen in cep_rows
            ],
        )
        con.execute(
            f"COPY (SELECT * FROM cep_enriched ORDER BY code_muni, cep) TO '{cep_out}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )

        # muni_stats_<UF>.parquet (per-municipality SGB/BATER flags & deduplicated Censo 2022 metrics)
        muni_rows = con.execute("SELECT code_muni, name_muni, uf FROM uf_munis").fetchall()
        cov_rows = [
            (
                int(cm),
                strip_accents(str(nm)) in sgb_munis_norm,
                int(cm) in bater_munis_uf,
            )
            for cm, nm, _ in muni_rows
        ]
        con.execute(
            """
            CREATE TABLE uf_cov_flags (
                code_muni INTEGER,
                has_sgb_mapping BOOLEAN,
                has_bater_mapping BOOLEAN
            )
            """
        )
        con.executemany("INSERT INTO uf_cov_flags VALUES (?, ?, ?)", cov_rows)

        stats_file = f"muni_stats_{uf_norm}.parquet"
        stats_out = uf_out / stats_file
        con.execute(
            f"""
            COPY (
                SELECT
                    m.code_muni,
                    m.name_muni,
                    m.uf,
                    COALESCE(cf.has_sgb_mapping, FALSE) AS has_sgb_mapping,
                    COALESCE(cf.has_bater_mapping, FALSE) AS has_bater_mapping,
                    COALESCE(ex.censo_2022_population, 0) AS censo_2022_population,
                    COALESCE(ex.censo_2022_households, 0) AS censo_2022_households,
                    COALESCE(ex.est_pop_high_risk, 0) AS est_pop_high_risk,
                    COALESCE(ex.est_dom_high_risk, 0) AS est_dom_high_risk
                FROM uf_munis m
                LEFT JOIN uf_cov_flags cf ON m.code_muni = cf.code_muni
                LEFT JOIN muni_exposure_summary ex ON m.code_muni = ex.code_muni
                ORDER BY m.code_muni
            ) TO '{stats_out}' (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )

        artifacts = [haz_file, stats_file, fac_file, dams_file, cep_file]
        file_meta: dict[str, dict[str, Any]] = {}
        total_bytes = 0
        for name in artifacts:
            p = uf_out / name
            sz = p.stat().st_size
            total_bytes += sz
            rc = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{p}')").fetchone() or (0,))[0])
            file_meta[name] = {
                "size_bytes": sz,
                "size_mb": round(sz / 1_048_576, 3),
                "row_count": rc,
                "sha256": _sha256_file(p),
            }

        manifest = {
            "schema_version": "0.2.0",
            "geoparquet_version": "1.1.0",
            "crs": "OGC:CRS84",
            "uf": uf_norm,
            "municipality_count": muni_count,
            "include_susceptibility": include_susceptibility,
            "snapshot_tag": snapshot_tag,
            "built_at_utc": datetime.now(UTC).isoformat(),
            "total_size_mb": round(total_bytes / 1_048_576, 3),
            "files": file_meta,
        }
        (uf_out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return manifest
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def build_national_core(
    out_dir: Path,
    cache_dir: Path,
    *,
    snapshot_tag: str = SNAPSHOT_TAG,
) -> dict[str, Any]:
    """Compile national municipalities_br.parquet + s2id_history_br.parquet (all 5,570 munis)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_nat_"))

    try:
        con = duckdb.connect(":memory:")
        con.execute("INSTALL spatial; LOAD spatial;")

        muni_raw = download_file(
            f"{GEOBR_BASE}/municipalities_2025_simplified.parquet",
            cache_dir / "municipalities_2025_simplified.parquet",
        )
        bater_raw = download_file(
            f"{GEOBR_BASE}/disasterriskareas_2010.parquet",
            cache_dir / "disasterriskareas_2010.parquet",
        )
        atlas_csv = download_file(
            MIDR_ATLAS_CSV, cache_dir / "BD_Atlas_1991_2025_v1.1_2026.08.06_Consolidado.csv"
        )

        # Collect nationwide SGB municipality pairs in lightweight WFS query (no geometry needed)
        sgb_feats = _fetch_sgb_wfs_features(
            "gestao-territorial:risco_geologico",
            "uf IS NOT NULL",
            sort_by="num_setor",
        )
        sgb_all_pairs = {
            (
                str((f.get("properties") or {}).get("uf") or "").strip().upper(),
                strip_accents((f.get("properties") or {}).get("municipio") or ""),
            )
            for f in sgb_feats
            if (f.get("properties") or {}).get("municipio")
        }
        bater_munis = {
            int(r[0])
            for r in con.execute(
                f"SELECT DISTINCT CAST(code_muni AS INTEGER) FROM read_parquet('{bater_raw}')"
            ).fetchall()
        }
        all_munis = con.execute(
            f"SELECT CAST(code_muni AS INTEGER), name_muni, abbrev_state FROM read_parquet('{muni_raw}')"
        ).fetchall()
        cov_rows = [
            (
                int(cm),
                (str(uf).strip().upper(), strip_accents(str(nm))) in sgb_all_pairs,
                int(cm) in bater_munis,
            )
            for cm, nm, uf in all_munis
        ]
        con.execute(
            "CREATE TABLE cov_flags (code_muni INTEGER, has_sgb_mapping BOOLEAN, has_bater_mapping BOOLEAN)"
        )
        con.executemany("INSERT INTO cov_flags VALUES (?, ?, ?)", cov_rows)

        muni_out = out_dir / "municipalities_br.parquet"
        con.execute(
            f"""
            CREATE TABLE munis_final AS
            WITH base AS (
                SELECT
                    CAST(m.code_muni AS INTEGER) AS code_muni,
                    m.name_muni,
                    m.abbrev_state AS uf,
                    FALSE AS is_pilot,
                    COALESCE(cf.has_sgb_mapping, FALSE) AS has_sgb_mapping,
                    COALESCE(cf.has_bater_mapping, FALSE) AS has_bater_mapping,
                    0 AS censo_2022_population,
                    0 AS censo_2022_households,
                    0 AS est_pop_high_risk,
                    0 AS est_dom_high_risk,
                    ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(m.geometry))) AS geom
                FROM read_parquet('{muni_raw}') m
                LEFT JOIN cov_flags cf ON CAST(m.code_muni AS INTEGER) = cf.code_muni
            )
            SELECT
                code_muni, name_muni, uf, is_pilot, has_sgb_mapping, has_bater_mapping,
                censo_2022_population, censo_2022_households, est_pop_high_risk, est_dom_high_risk,
                ST_X(ST_PointOnSurface(geom)) AS centroid_lon,
                ST_Y(ST_PointOnSurface(geom)) AS centroid_lat,
                {{'xmin': ST_XMin(geom), 'ymin': ST_YMin(geom), 'xmax': ST_XMax(geom), 'ymax': ST_YMax(geom)}} AS bbox,
                geom
            FROM base
            """
        )
        con.execute(
            f"""
            COPY (
                SELECT * FROM munis_final
                ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
            ) TO '{muni_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
            """
        )
        _upgrade_to_geoparquet_1_1(muni_out)

        s2id_ndjson = work_dir / "s2id_clean.jsonl"
        with (
            atlas_csv.open("r", encoding="latin1", errors="replace") as f_in,
            s2id_ndjson.open("w", encoding="utf-8") as f_out,
        ):
            reader = csv.DictReader(f_in, delimiter=";")
            for row in reader:
                cm = _parse_int(row.get("Cod_IBGE_Mun"))
                if not cm:
                    continue
                dt_ev = (row.get("Data_Evento") or "").strip()
                dt_rg = (row.get("Data_Registro") or "").strip()
                yr = _parse_int(dt_ev.split("/")[-1]) if "/" in dt_ev else None
                if yr is None and "/" in dt_rg:
                    yr = _parse_int(dt_rg.split("/")[-1])
                if yr is None:
                    continue
                ev_iso = (
                    f"{dt_ev[6:10]}-{dt_ev[3:5]}-{dt_ev[0:2]}"
                    if len(dt_ev) == 10 and dt_ev[2] == "/"
                    else dt_ev
                )
                rg_iso = (
                    f"{dt_rg[6:10]}-{dt_rg[3:5]}-{dt_rg[0:2]}"
                    if len(dt_rg) == 10 and dt_rg[2] == "/"
                    else dt_rg
                )
                f_out.write(
                    json.dumps(
                        {
                            "protocol_s2id": (row.get("Protocolo_S2iD") or "").strip(),
                            "code_muni": cm,
                            "name_muni": (row.get("Nome_Municipio") or "").strip(),
                            "uf": (row.get("Sigla_UF") or "").strip().upper(),
                            "event_date": ev_iso,
                            "register_date": rg_iso,
                            "year": yr,
                            "cobrade_code": (row.get("Cod_Cobrade") or "").strip(),
                            "tipologia": (
                                row.get("descricao_tipologia") or row.get("tipologia") or ""
                            ).strip(),
                            "disaster_group": (row.get("grupo_de_desastre") or "").strip(),
                            "status": (row.get("Status") or "").strip(),
                            "deaths": _parse_int(row.get("DH_MORTOS")) or 0,
                            "injured": _parse_int(row.get("DH_FERIDOS")) or 0,
                            "homeless_desabrigados": _parse_int(row.get("DH_DESABRIGADOS")) or 0,
                            "displaced_desalojados": _parse_int(row.get("DH_DESALOJADOS")) or 0,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

        s2id_out = out_dir / "s2id_history_br.parquet"
        con.execute(
            f"""
            COPY (
                SELECT * FROM read_json_auto('{s2id_ndjson}', maximum_object_size=536870912)
                ORDER BY code_muni, year DESC, event_date DESC
            ) TO '{s2id_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 32768)
            """
        )

        try:
            from atlas_risco.etl.adaptabrasil import enrich_municipalities_with_adaptabrasil

            enrich_municipalities_with_adaptabrasil(muni_out, cache_dir)
        except Exception as exc:
            print(f"   Warning: AdaptaBrasil enrichment skipped ({exc})")

        try:
            from atlas_risco.etl.dou_portarias import merge_dou_into_s2id_parquet

            merge_dou_into_s2id_parquet(s2id_out, muni_out, cache_dir, max_pages=10)
        except Exception as exc:
            print(f"   Warning: DOU Portaria enrichment skipped ({exc})")

        file_meta: dict[str, dict[str, Any]] = {}
        for fn in ("municipalities_br.parquet", "s2id_history_br.parquet"):
            p = out_dir / fn
            rc = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{p}')").fetchone() or (0,))[0])
            file_meta[fn] = {
                "size_bytes": p.stat().st_size,
                "size_mb": round(p.stat().st_size / 1_048_576, 3),
                "row_count": rc,
                "sha256": _sha256_file(p),
            }
        manifest = {
            "schema_version": "0.2.0",
            "geoparquet_version": "1.1.0",
            "crs": "OGC:CRS84",
            "snapshot_tag": snapshot_tag,
            "built_at_utc": datetime.now(UTC).isoformat(),
            "files": file_meta,
        }
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return manifest
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile per-UF GeoParquet 1.1 risk packs.")
    parser.add_argument("--uf", help="2-letter Brazilian UF (e.g. SE, ES, RS, SP).")
    parser.add_argument(
        "--national-core",
        action="store_true",
        help="Compile national municipalities_br + s2id_history_br core.",
    )
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(tempfile.gettempdir()) / "atlas_risco_etl_cache",
    )
    parser.add_argument("--no-susceptibility", action="store_true")
    parser.add_argument("--package-zip", type=Path, default=None)
    parser.add_argument("--snapshot-tag", type=str, default=SNAPSHOT_TAG)
    args = parser.parse_args()

    if args.national_core:
        manifest = build_national_core(args.out_dir, args.cache_dir, snapshot_tag=args.snapshot_tag)
        if args.package_zip:
            import zipfile

            args.package_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(args.package_zip, "w", compression=zipfile.ZIP_STORED) as zf:
                for fn in ("municipalities_br.parquet", "s2id_history_br.parquet", "manifest.json"):
                    fp = args.out_dir / fn
                    if fp.exists():
                        zf.write(fp, arcname=fn)
            manifest["package_zip"] = {
                "zip_path": str(args.package_zip),
                "size_bytes": args.package_zip.stat().st_size,
                "sha256": _sha256_file(args.package_zip),
            }
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return

    if not args.uf:
        parser.error("Informe --uf <UF> ou --national-core.")

    manifest = build_uf(
        args.uf,
        args.out_dir,
        args.cache_dir,
        include_susceptibility=not args.no_susceptibility,
        snapshot_tag=args.snapshot_tag,
    )
    if args.package_zip:
        from atlas_risco.snapshots import package_uf_zip

        pkg_info = package_uf_zip(args.out_dir / args.uf.strip().upper(), args.package_zip)
        manifest["package_zip"] = pkg_info
    print("=== UF ETL COMPLETE ===")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
