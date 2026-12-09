"""Compile primary official Brazilian hazard, demographic, facility, and history sources into GeoParquet 1.1.

Usage:
    uv run python -m atlas_risco.etl.build_pilot --out-dir data/pilot
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import html
import io
import json
import re
import shutil
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import h3
import openpyxl
import pyarrow.parquet as pq

from atlas_risco.constants import (
    PILOT_CODES,
    PILOT_MUNICIPALITIES,
    PILOT_UFS,
    classify_hazard_category,
    strip_accents,
)
from atlas_risco.http_client import download_file, fetch_bytes, fetch_json

SNAPSHOT_TAG = f"data-v{datetime.now(UTC).strftime('%Y.%m.%d')}"

GEOBR_BASE = "https://github.com/ipea/geobr_prep_data/releases/download/v2.0.0"
CNEFE_BASE = "https://github.com/ipeaGIT/padronizacao_cnefe/releases/download/v0.5.0"
SGB_WFS = "https://geoservicos.sgb.gov.br/geoserver/ows"
IBGE_BATER_MORADOR_XLSX = (
    "https://geoftp.ibge.gov.br/organizacao_do_territorio/tipologias_do_territorio/"
    "populacao_em_areas_de_risco_no_brasil/Tabelas/PARBR2018_VariaveisMorador.xlsx"
)
IBGE_CENSO2022_GPKG_BASE = (
    "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/"
    "Agregados_por_Setores_Censitarios/malha_com_atributos/setores/gpkg/UF"
)
ANA_FLOOD_REACHES_LAYER = (
    "https://portal1.snirh.gov.br/server/rest/services/"
    "dados_abertos/Trechos_de_Curso_de_Agua_Inundaveis/MapServer/0"
)
ANA_SNISB_LAYER = (
    "https://portal1.snirh.gov.br/server/rest/services/SNISB/Barragens_SNISB/MapServer/0"
)
ANA_RS_FLOOD_LAYER = (
    "https://portal1.snirh.gov.br/server/rest/services/SOE/risco_inundacao_rs/MapServer/0"
)
ANM_BREACH_LAYER = (
    "https://geo.anm.gov.br/arcgis/rest/services/Producao/"
    "Manchas_Inunda%C3%A7%C3%A3o_das_Barragens/MapServer/1"
)
ANM_DAMS_LAYER = (
    "https://geo.anm.gov.br/arcgis/rest/services/Producao/"
    "Barragens_Dashboard_Publico/FeatureServer/0"
)
MIDR_ATLAS_CSV = (
    "https://atlasdigital.mdr.gov.br/arquivos/2026/"
    "BD_Atlas_1991_2025_v1.1_2026.08.06_Consolidado.csv"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _upgrade_to_geoparquet_1_1(parquet_path: Path) -> None:
    """Upgrade DuckDB GeoParquet 1.0 metadata in-place to GeoParquet 1.1 with bbox covering."""
    table = pq.read_table(parquet_path)
    meta = dict(table.schema.metadata or {})
    raw_geo = meta.get(b"geo")
    if not raw_geo:
        geo: dict[str, Any] = {
            "version": "1.1.0",
            "primary_column": "geom",
            "columns": {"geom": {"encoding": "WKB", "geometry_types": []}},
        }
    else:
        geo = json.loads(raw_geo.decode("utf-8"))
    geo["version"] = "1.1.0"
    primary = geo.get("primary_column", "geom")
    col_meta = geo.setdefault("columns", {}).setdefault(primary, {})
    col_meta["encoding"] = "WKB"
    col_meta["edges"] = "planar"
    col_meta["covering"] = {
        "bbox": {
            "xmin": ["bbox", "xmin"],
            "ymin": ["bbox", "ymin"],
            "xmax": ["bbox", "xmax"],
            "ymax": ["bbox", "ymax"],
        }
    }
    meta[b"geo"] = json.dumps(geo, separators=(",", ":")).encode("utf-8")
    pq.write_table(
        table.replace_schema_metadata(meta),
        parquet_path,
        compression="zstd",
        row_group_size=16384,
    )


def _fetch_sgb_wfs_features(
    type_name: str,
    cql_filter: str,
    *,
    sort_by: str = "uf",
    page_size: int = 2000,
) -> list[dict[str, Any]]:
    """Paginate GeoServer WFS 2.0 GeoJSON safely."""
    features: list[dict[str, Any]] = []
    start = 0
    while True:
        params = {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "typeNames": type_name,
            "CQL_FILTER": cql_filter,
            "sortBy": sort_by,
            "srsName": "EPSG:4326",
            "count": str(page_size),
            "startIndex": str(start),
            "outputFormat": "application/json",
        }
        url = f"{SGB_WFS}?{urllib.parse.urlencode(params)}"
        payload = fetch_json(url, timeout=45.0, retries=3)
        batch = payload.get("features") or []
        features.extend(batch)
        if len(batch) < page_size:
            break
        start += page_size
    return features


def _fetch_arcgis_geojson(
    layer_url: str,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    where: str = "1=1",
    page_size: int = 1000,
    include_anm_sectigo: bool = False,
) -> list[dict[str, Any]]:
    """Query an ArcGIS MapServer/FeatureServer layer as paginated GeoJSON."""
    features: list[dict[str, Any]] = []
    offset = 0
    try:
        while True:
            params: dict[str, str] = {
                "where": where,
                "outFields": "*",
                "outSR": "4326",
                "resultOffset": str(offset),
                "resultRecordCount": str(page_size),
                "f": "geojson",
            }
            if bbox is not None:
                xmin, ymin, xmax, ymax = bbox
                params.update(
                    {
                        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
                        "geometryType": "esriGeometryEnvelope",
                        "inSR": "4326",
                        "spatialRel": "esriSpatialRelIntersects",
                    }
                )
            url = f"{layer_url}/query?{urllib.parse.urlencode(params)}"
            payload = fetch_json(
                url, timeout=60.0, retries=5, include_anm_sectigo=include_anm_sectigo
            )
            if "error" in payload:
                raise RuntimeError(f"ArcGIS error at {layer_url}: {payload['error']}")
            batch = payload.get("features") or []
            features.extend(batch)
            exceeded = bool(payload.get("exceededTransferLimit"))
            if not exceeded and len(batch) < page_size:
                break
            if not batch:
                break
            offset += len(batch)
        return features
    except RuntimeError:
        if bbox is not None and max(bbox[2] - bbox[0], bbox[3] - bbox[1]) > 0.75 and offset == 0:
            xmin, ymin, xmax, ymax = bbox
            mx = round((xmin + xmax) / 2.0, 6)
            my = round((ymin + ymax) / 2.0, 6)
            quads = [
                (xmin, ymin, mx, my),
                (mx, ymin, xmax, my),
                (xmin, my, mx, ymax),
                (mx, my, xmax, ymax),
            ]
            print(f"   Warning: ArcGIS query failed on bbox {bbox}; subdividing into 4 quadrants...")
            merged: list[dict[str, Any]] = []
            seen_keys: set[str] = set()
            for q in quads:
                for feat in _fetch_arcgis_geojson(
                    layer_url,
                    bbox=q,
                    where=where,
                    page_size=page_size,
                    include_anm_sectigo=include_anm_sectigo,
                ):
                    props = feat.get("properties") or {}
                    oid = props.get("OBJECTID")
                    key = (
                        str(oid)
                        if oid is not None
                        else json.dumps(feat.get("geometry"), sort_keys=True)
                    )
                    if key not in seen_keys:
                        seen_keys.add(key)
                        merged.append(feat)
            return merged
        raise


def _parse_kml_ring(coord_text: str | None) -> list[list[float]]:
    if not coord_text:
        return []
    ring: list[list[float]] = []
    for token in coord_text.strip().split():
        parts = token.split(",")
        if len(parts) < 2:
            continue
        try:
            ring.append([round(float(parts[0]), 6), round(float(parts[1]), 6)])
        except ValueError:
            continue
    if len(ring) < 3:
        return []
    if ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    return ring if len(ring) >= 4 else []


def _parse_anm_kmz_placemarks(kmz_bytes: bytes) -> list[dict[str, Any]]:
    """Extract GeoJSON-like polygon features and attribute metadata from ANM MapServer KMZ."""
    with zipfile.ZipFile(io.BytesIO(kmz_bytes)) as zf:
        kml_name = next((n for n in zf.namelist() if n.lower().endswith(".kml")), "doc.kml")
        kml_bytes = zf.read(kml_name)
    root = ET.fromstring(kml_bytes)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    out: list[dict[str, Any]] = []
    for pm in root.findall(".//k:Placemark", ns):
        pm_name = (pm.findtext("k:name", default="", namespaces=ns) or "").strip()
        desc = pm.findtext("k:description", default="", namespaces=ns) or ""
        fields = {
            html.unescape(k).strip(): html.unescape(v).strip()
            for k, v in re.findall(r"<td>(.*?)</td>\s*<td>(.*?)</td>", desc, flags=re.S)
        }
        polys: list[list[list[list[float]]]] = []
        for poly_el in pm.findall(".//k:Polygon", ns):
            outer_txt = poly_el.findtext(".//k:outerBoundaryIs//k:coordinates", default="", namespaces=ns)
            outer_ring = _parse_kml_ring(outer_txt)
            if not outer_ring:
                continue
            rings = [outer_ring]
            for inner_el in poly_el.findall(".//k:innerBoundaryIs//k:coordinates", ns):
                inner_ring = _parse_kml_ring(inner_el.text)
                if inner_ring:
                    rings.append(inner_ring)
            polys.append(rings)
        if not polys:
            continue
        geom: dict[str, Any] = (
            {"type": "Polygon", "coordinates": polys[0]}
            if len(polys) == 1
            else {"type": "MultiPolygon", "coordinates": polys}
        )
        dt_raw = fields.get("Data de Atualização da Mancha", "")
        survey_date = (
            f"{dt_raw[6:10]}-{dt_raw[3:5]}-{dt_raw[0:2]}"
            if len(dt_raw) >= 10 and dt_raw[2] == "/" and dt_raw[5] == "/"
            else "2024-01-01"
        )
        out.append(
            {
                "properties": {
                    "IDBarragem": fields.get("ID da Barragem") or "",
                    "Barragem": fields.get("Nome da Barragem") or pm_name,
                    "Zona": fields.get("Zona do Polígono") or "ZAS",
                    "Empreend": fields.get("Empreendedor") or "N/D",
                    "ModFalha": fields.get("Modo da Falha") or "N/D",
                    "Data": survey_date,
                },
                "geometry": geom,
            }
        )
    return out


def _fetch_anm_breach_kmz_features(
    tight_bboxes: dict[int, tuple[float, float, float, float]],
    cache_dir: Path,
    *,
    cache_key: str = "pilot",
) -> list[dict[str, Any]]:
    """Fetch ANM dam-breach vector polygons via f=kmz in small concurrent OID batches (cached)."""
    cache_file = cache_dir / f"anm_breach_{cache_key}_kmz.json"
    if cache_file.exists() and cache_file.stat().st_size > 10:
        return list(json.loads(cache_file.read_text(encoding="utf-8")))

    oids: set[int] = set()
    for bbox in tight_bboxes.values():
        meta_feats = _fetch_arcgis_geojson(
            ANM_BREACH_LAYER, bbox=bbox, include_anm_sectigo=True
        )
        for feat in meta_feats:
            oid = (feat.get("properties") or {}).get("OBJECTID")
            if oid is not None:
                oids.add(int(oid))

    sorted_oids = sorted(oids)
    batches = [sorted_oids[i : i + 5] for i in range(0, len(sorted_oids), 5)]

    def _fetch_batch(batch: list[int]) -> list[dict[str, Any]]:
        try:
            url = (
                f"{ANM_BREACH_LAYER}/query?"
                + urllib.parse.urlencode(
                    {
                        "objectIds": ",".join(str(x) for x in batch),
                        "outFields": "OBJECTID,IDBarragem,Barragem,Zona,Empreend,ModFalha,Data",
                        "maxAllowableOffset": "0.00008",
                        "f": "kmz",
                    }
                )
            )
            kmz_bytes = fetch_bytes(url, timeout=60.0, retries=2, include_anm_sectigo=True)
            return _parse_anm_kmz_placemarks(kmz_bytes)
        except Exception:
            out_batch: list[dict[str, Any]] = []
            for single_oid in batch:
                try:
                    url = (
                        f"{ANM_BREACH_LAYER}/query?"
                        + urllib.parse.urlencode(
                            {
                                "objectIds": str(single_oid),
                                "outFields": "OBJECTID,IDBarragem,Barragem,Zona,Empreend,ModFalha,Data",
                                "maxAllowableOffset": "0.0001",
                                "f": "kmz",
                            }
                        )
                    )
                    kmz_bytes = fetch_bytes(url, timeout=60.0, retries=2, include_anm_sectigo=True)
                    out_batch.extend(_parse_anm_kmz_placemarks(kmz_bytes))
                except Exception as exc:
                    print(f"   Warning: ANM KMZ OID {single_oid} skipped ({exc})")
            return out_batch

    features: list[dict[str, Any]] = []
    if batches:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for batch_res in pool.map(_fetch_batch, batches):
                features.extend(batch_res)

    cache_file.write_text(json.dumps(features, ensure_ascii=False), encoding="utf-8")
    return features


def _parse_int(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return int(float(str(val).replace(",", ".")))
    except ValueError:
        return None


def _load_bater_morador(cache_dir: Path) -> dict[str, tuple[int, int]]:
    """Return {geo_bater: (households_m001, people_m004)} from IBGE PARBR2018 XLSX."""
    xlsx_path = download_file(
        IBGE_BATER_MORADOR_XLSX, cache_dir / "PARBR2018_VariaveisMorador.xlsx"
    )
    wb = openpyxl.load_workbook(xlsx_path, read_only=True)
    ws = wb["SQL Results"]
    out: dict[str, tuple[int, int]] = {}
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None)
    if not header:
        return out
    idx_cod = header.index("COD_BATER")
    idx_m001 = header.index("M001")
    idx_m004 = header.index("M004")
    for row in rows:
        cod = row[idx_cod]
        if cod is None:
            continue
        out[str(cod).strip()] = (int(row[idx_m001] or 0), int(row[idx_m004] or 0))
    return out


def _normalize_risco_tier(grau: str | None) -> str:
    g = strip_accents(grau or "")
    if "MUITO" in g or "R4" in g:
        return "R4_very_high"
    return "R3_high"


def build_pilot(
    out_dir: Path,
    cache_dir: Path,
    *,
    snapshot_tag: str = SNAPSHOT_TAG,
) -> dict[str, Any]:
    """Run full primary-source ETL for the 6-municipality pilot cohort."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_build_"))

    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")

    pilot_codes_sql = ", ".join(str(c) for c in PILOT_CODES)

    print("[1/7] Downloading & staging geobr v2.0.0 base parquets...")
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

    # Load pilot municipality polygons & expanded 25 km bboxes
    con.execute(
        f"""
        CREATE TABLE pilot_munis AS
        SELECT
            CAST(code_muni AS INTEGER) AS code_muni,
            name_muni,
            abbrev_state AS uf,
            ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))) AS geom
        FROM read_parquet('{muni_raw}')
        WHERE CAST(code_muni AS INTEGER) IN ({pilot_codes_sql})
        """
    )
    pilot_bboxes: dict[int, tuple[float, float, float, float]] = {}
    pilot_tight_bboxes: dict[int, tuple[float, float, float, float]] = {}
    for cm, xmin, ymin, xmax, ymax in con.execute(
        """
        SELECT code_muni,
               ST_XMin(geom), ST_YMin(geom),
               ST_XMax(geom), ST_YMax(geom)
        FROM pilot_munis
        """
    ).fetchall():
        pilot_tight_bboxes[int(cm)] = (float(xmin), float(ymin), float(xmax), float(ymax))
        pilot_bboxes[int(cm)] = (
            float(xmin) - 0.25,
            float(ymin) - 0.25,
            float(xmax) + 0.25,
            float(ymax) + 0.25,
        )

    print("[2/7] Fetching SGB/CPRM risco_geologico R3/R4 + high susceptibility...")
    ufs_cql = ",".join(f"'{u}'" for u in PILOT_UFS)
    sgb_feats = _fetch_sgb_wfs_features(
        "gestao-territorial:risco_geologico",
        f"uf IN ({ufs_cql})",
        sort_by="num_setor",
    )
    print(f"   Fetched {len(sgb_feats)} SGB risco_geologico features across pilot UFs.")

    # Track all UF+name pairs mapped by SGB nationwide (compact metadata lookup)
    sgb_all_pairs: set[tuple[str, str]] = set()
    for f in sgb_feats:
        p = f.get("properties") or {}
        if p.get("uf") and p.get("municipio"):
            sgb_all_pairs.add((p["uf"].strip().upper(), strip_accents(p["municipio"])))

    # Fetch SGB high susceptibility for our 6 pilot municipalities
    pilot_name_cql = " OR ".join(
        f"(uf='{meta['uf']}' AND municipio='{str(meta['name']).upper()}')"
        for meta in PILOT_MUNICIPALITIES.values()
    )
    suscet_feats: list[dict[str, Any]] = []
    for lyr, extra_filter in (
        ("gestao-territorial:suscet_corrida_de_massa", "classe IN ('Alta', 'Suscetível')"),
        ("gestao-territorial:suscet_enxurrada", "classe IN ('Alta', 'Suscetível')"),
        ("gestao-territorial:suscet_inundacao", "classe IN ('Alta', 'Suscetível')"),
        (
            "gestao-territorial:suscet_movimento_de_massa",
            "classe = 'Alta' AND area_km2 >= 0.01",
        ),
    ):
        batch = _fetch_sgb_wfs_features(
            lyr,
            f"({pilot_name_cql}) AND {extra_filter}",
            sort_by="fid",
        )
        print(f"   Fetched {len(batch)} features from {lyr}.")
        for feat in batch:
            feat.setdefault("properties", {})["_layer"] = lyr
        suscet_feats.extend(batch)

    # Fetch SGB Maceio Pinheiro/Mutange subsidence & instability polygons (EPSG:31985 Esri JSON, NO outSR=4326)
    maceio_sub_ndjson = work_dir / "maceio_subsidence_raw.jsonl"
    maceio_sub_count = 0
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
                                "geom_json": json.dumps({"type": "Polygon", "coordinates": rings}),
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    maceio_sub_count += 1
            except Exception as exc:
                print(f"   Warning: sig_maceio layer {lid} skipped ({exc})")
    print(f"   Fetched {maceio_sub_count} Maceió SGB subsidence/instability polygons.")

    print("[3/7] Fetching ANA flood-vulnerable reaches & SNISB + ANM dams/breach polygons...")
    ana_reaches: dict[int, dict[str, Any]] = {}
    anm_breaches: dict[int, dict[str, Any]] = {}
    snisb_dams: dict[str, dict[str, Any]] = {}
    anm_dams: dict[int, dict[str, Any]] = {}

    for _cm, bbox in pilot_bboxes.items():
        for feat in _fetch_arcgis_geojson(ANA_FLOOD_REACHES_LAYER, bbox=bbox):
            oid = feat.get("properties", {}).get("OBJECTID") or hash(json.dumps(feat["geometry"]))
            ana_reaches[int(oid)] = feat
        for feat in _fetch_arcgis_geojson(
            ANM_BREACH_LAYER, bbox=bbox, include_anm_sectigo=True
        ):
            oid = feat.get("properties", {}).get("OBJECTID") or hash(json.dumps(feat["geometry"]))
            anm_breaches[int(oid)] = feat
        for feat in _fetch_arcgis_geojson(ANA_SNISB_LAYER, bbox=bbox):
            cd = str(feat.get("properties", {}).get("BAR_CD_SNISB") or feat.get("properties", {}).get("BAR_CD"))
            snisb_dams[cd] = feat
        for feat in _fetch_arcgis_geojson(
            ANM_DAMS_LAYER, bbox=bbox, include_anm_sectigo=True
        ):
            oid = feat.get("properties", {}).get("OBJECTID")
            if oid is not None:
                anm_dams[int(oid)] = feat

    print(
        f"   ANA reaches={len(ana_reaches)}, ANM breach polys={len(anm_breaches)}, "
        f"SNISB dams={len(snisb_dams)}, ANM dams={len(anm_dams)}"
    )

    # Also check ANA 2025 RS Flood Risk summary for Porto Alegre
    rs_flood_feats = _fetch_arcgis_geojson(ANA_RS_FLOOD_LAYER, where="OBJECTID > 0")
    print(f"   ANA 2025 RS Flood Risk municipal points fetched: {len(rs_flood_feats)}")

    # Build raw staged JSONL files for DuckDB spatial ingestion
    pilot_pair_set = {
        (str(m["uf"]), strip_accents(str(m["name"]))) for m in PILOT_MUNICIPALITIES.values()
    }
    sgb_ndjson = work_dir / "sgb_raw.jsonl"
    with sgb_ndjson.open("w", encoding="utf-8") as fh:
        for idx, feat in enumerate(sgb_feats):
            geom = feat.get("geometry")
            if not geom:
                continue
            p = feat.get("properties") or {}
            uf = (p.get("uf") or "").strip().upper()
            muni_norm = strip_accents(p.get("municipio") or "")
            if (uf, muni_norm) not in pilot_pair_set:
                continue
            cat = classify_hazard_category(p.get("tipolo_g1"), p.get("cobrade_01"))
            rec = {
                "polygon_id": str(p.get("num_setor") or f"SGB_{uf}_{idx}"),
                "uf": uf,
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
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    suscet_ndjson = work_dir / "suscet_raw.jsonl"
    with suscet_ndjson.open("w", encoding="utf-8") as fh:
        for idx, feat in enumerate(suscet_feats):
            geom = feat.get("geometry")
            if not geom:
                continue
            p = feat.get("properties") or {}
            uf = str(p.get("uf") or "").strip().upper()
            muni_norm = strip_accents(p.get("municipio") or "")
            if (uf, muni_norm) not in pilot_pair_set:
                continue
            cat = classify_hazard_category(p.get("processo"), default="flash_flood")
            rec = {
                "polygon_id": f"SGB_SUSCET_{uf}_{p.get('fid', idx)}_{cat}",
                "uf": uf,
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
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    ana_ndjson = work_dir / "ana_reaches_raw.jsonl"
    with ana_ndjson.open("w", encoding="utf-8") as fh:
        for oid, feat in ana_reaches.items():
            geom = feat.get("geometry")
            if not geom:
                continue
            p = feat.get("properties") or {}
            rec = {
                "polygon_id": f"ANA_TRECHO_{oid}",
                "source_id": "ANA_VULNERABILIDADE_INUNDACOES",
                "source_agency": "Agência Nacional de Águas e Saneamento Básico (ANA)",
                "survey_date": "2014-12-01",
                "hazard_category": "flood",
                "cobrade_code": "1.2.1.0.0",
                "risk_tier": "river_corridor",
                "sector_locality": f"Corredor Fluvial 250m — {p.get('NORIOCOMP') or 'Curso d’água'} (Vuln: {p.get('VULNERABILIDADE') or 'N/D'})",
                "recommended_interventions": f"Frequência: {p.get('FREQUENCIA')}; Impacto: {p.get('IMPACTO')}",
                "geom_json": json.dumps(geom),
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    anm_breach_kmz_feats = _fetch_anm_breach_kmz_features(pilot_tight_bboxes, cache_dir)
    print(f"   Fetched {len(anm_breach_kmz_feats)} ANM dam-breach vector polygons via KMZ.")
    anm_breach_ndjson = work_dir / "anm_breach_raw.jsonl"
    breach_dam_names: set[str] = set()
    for feat in anm_breaches.values():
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
            rec = {
                "polygon_id": f"ANM_MANCHA_{p.get('IDBarragem') or idx}_{zona_raw or 'ZAS'}_{idx}",
                "source_id": "ANM_SIGBM_MANCHAS",
                "source_agency": "Agência Nacional de Mineração (ANM / SIGBM)",
                "survey_date": str(p.get("Data") or "2024-01-01")[:10],
                "hazard_category": "dam_breach_zas",
                "cobrade_code": "2.4.1.0.0",
                "risk_tier": tier,
                "sector_locality": f"Mancha de Barragem: {barragem} ({p.get('Zona') or 'ZAS/ZSS'})",
                "recommended_interventions": f"Empreendedor: {p.get('Empreend') or 'N/D'}; Modo falha: {p.get('ModFalha') or 'N/D'}",
                "geom_json": json.dumps(geom),
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print("[4/7] Compiling unified hazard polygons in DuckDB & normalizing to OGC:CRS84...")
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
                s.polygon_id,
                m.code_muni,
                m.name_muni,
                m.uf,
                s.source_id,
                s.source_agency,
                s.survey_date,
                s.hazard_category,
                s.cobrade_code,
                s.risk_tier,
                s.sector_locality,
                s.surveyed_people_exposed,
                NULL::INTEGER AS bater2010_people,
                s.recommended_interventions,
                ST_CollectionExtract(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), 3) AS geom
            FROM read_json_auto('{sgb_ndjson}', maximum_object_size=536870912) s
            JOIN pilot_munis m ON s.uf = m.uf
            WHERE ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), m.geom)
            """
        )

    if maceio_sub_ndjson.stat().st_size > 0:
        con.execute(
            f"""
            INSERT INTO hazards_stage
            SELECT
                s.polygon_id,
                s.code_muni,
                s.name_muni,
                s.uf,
                s.source_id,
                s.source_agency,
                s.survey_date,
                s.hazard_category,
                s.cobrade_code,
                s.risk_tier,
                s.sector_locality,
                NULL::INTEGER,
                NULL::INTEGER,
                s.recommended_interventions,
                ST_CollectionExtract(
                    ST_MakeValid(
                        ST_Transform(
                            ST_GeomFromGeoJSON(s.geom_json),
                            'EPSG:31985',
                            'EPSG:4326',
                            always_xy := true
                        )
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
                s.polygon_id,
                m.code_muni,
                m.name_muni,
                m.uf,
                s.source_id,
                s.source_agency,
                s.survey_date,
                s.hazard_category,
                s.cobrade_code,
                s.risk_tier,
                s.sector_locality,
                NULL::INTEGER,
                NULL::INTEGER,
                s.recommended_interventions,
                ST_CollectionExtract(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), 3) AS geom
            FROM read_json_auto('{suscet_ndjson}', maximum_object_size=536870912) s
            JOIN pilot_munis m ON s.uf = m.uf
            WHERE ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(s.geom_json)), m.geom)
            """
        )

    # IBGE/CEMADEN BATER + PARBR2018_VariaveisMorador.xlsx
    bater_morador = _load_bater_morador(cache_dir)
    bater_rows = con.execute(
        f"""
        SELECT CAST(code_muni AS INTEGER), name_muni, abbrev_state, geo_bater, origem, acuracia, obs,
               ST_AsWKB(ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))))
        FROM read_parquet('{bater_raw}')
        WHERE CAST(code_muni AS INTEGER) IN ({pilot_codes_sql})
        """
    ).fetchall()
    for cm, nm, uf, geo_bater, origem, acuracia, obs, wkb in bater_rows:
        _, ppl = bater_morador.get(str(geo_bater), (0, 0))
        cat = classify_hazard_category(obs, default="landslide")
        con.execute(
            """
            INSERT INTO hazards_stage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ST_GeomFromWKB(?))
            """,
            [
                f"BATER_{geo_bater}",
                int(cm),
                nm,
                uf,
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
        # Buffer LineString flood reaches in metric EPSG:5880 by 250 m!
        con.execute(
            f"""
            INSERT INTO hazards_stage
            SELECT
                a.polygon_id || '_' || CAST(m.code_muni AS VARCHAR),
                m.code_muni,
                m.name_muni,
                m.uf,
                a.source_id,
                a.source_agency,
                a.survey_date,
                a.hazard_category,
                a.cobrade_code,
                a.risk_tier,
                a.sector_locality,
                NULL::INTEGER,
                NULL::INTEGER,
                a.recommended_interventions,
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
            CROSS JOIN pilot_munis m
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
                m.code_muni,
                m.name_muni,
                m.uf,
                b.source_id,
                b.source_agency,
                b.survey_date,
                b.hazard_category,
                b.cobrade_code,
                b.risk_tier,
                b.sector_locality,
                NULL::INTEGER,
                NULL::INTEGER,
                b.recommended_interventions,
                ST_CollectionExtract(
                    ST_MakeValid(ST_Intersection(ST_MakeValid(ST_GeomFromGeoJSON(b.geom_json)), m.geom)),
                    3
                ) AS geom
            FROM read_json_auto('{anm_breach_ndjson}', maximum_object_size=536870912) b
            CROSS JOIN pilot_munis m
            WHERE ST_Intersects(ST_MakeValid(ST_GeomFromGeoJSON(b.geom_json)), m.geom)
            """
        )

    # Remove empty/degenerate geometries
    con.execute("DELETE FROM hazards_stage WHERE geom IS NULL OR ST_IsEmpty(geom) OR ST_Area(geom) = 0")

    print("[5/7] Downloading Censo 2022 UF GeoPackages & computing areal-weighted exposure...")
    con.execute(
        """
        CREATE TABLE censo_tracts_pilot (
            cd_setor VARCHAR,
            code_muni INTEGER,
            v0001 DOUBLE,
            v0002 DOUBLE,
            geom_5880 GEOMETRY
        )
        """
    )
    for cm, meta in PILOT_MUNICIPALITIES.items():
        uf = str(meta["uf"])
        gpkg_url = f"{IBGE_CENSO2022_GPKG_BASE}/{uf}/{uf}_setores_CD2022.gpkg"
        gpkg_path = download_file(gpkg_url, cache_dir / f"{uf}_setores_CD2022.gpkg", timeout=180.0)
        con.execute(
            f"""
            INSERT INTO censo_tracts_pilot
            SELECT
                CD_SETOR,
                CAST(CD_MUN AS INTEGER) AS code_muni,
                COALESCE(CAST(v0001 AS DOUBLE), 0.0),
                COALESCE(CAST(v0002 AS DOUBLE), 0.0),
                ST_Transform(ST_MakeValid(geom), 'EPSG:4674', 'EPSG:5880', always_xy := true) AS geom_5880
            FROM ST_Read('{gpkg_path}')
            WHERE CD_MUN = '{cm}'
            """
        )

    # Pre-compute polygon-level Censo 2022 areal-weighted exposed pop & households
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
            JOIN censo_tracts_pilot t
              ON h.code_muni = t.code_muni
             AND ST_Intersects(t.geom_5880, h.geom_5880)
            GROUP BY h.hid
        )
        SELECT
            h.polygon_id,
            h.code_muni,
            h.name_muni,
            h.uf,
            h.source_id,
            h.source_agency,
            h.survey_date,
            h.hazard_category,
            h.cobrade_code,
            h.risk_tier,
            h.sector_locality,
            h.surveyed_people_exposed,
            h.bater2010_people,
            COALESCE(w.censo2022_est_pop_exposed, 0) AS censo2022_est_pop_exposed,
            COALESCE(w.censo2022_est_dom_exposed, 0) AS censo2022_est_dom_exposed,
            h.recommended_interventions,
            {'xmin': ST_XMin(h.geom), 'ymin': ST_YMin(h.geom), 'xmax': ST_XMax(h.geom), 'ymax': ST_YMax(h.geom)} AS bbox,
            h.geom
        FROM h5880 h
        LEFT JOIN weights w ON h.hid = w.hid
        """
    )

    # Deduplicated municipal high-risk exposed population & households via ST_Union_Agg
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
            FROM censo_tracts_pilot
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
            JOIN censo_tracts_pilot t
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

    hazard_out = out_dir / "hazard_polygons_pilot.parquet"
    con.execute(
        f"""
        COPY (
            SELECT * FROM hazards_enriched
            ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
        ) TO '{hazard_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
        """
    )
    _upgrade_to_geoparquet_1_1(hazard_out)

    print("[6/7] Compiling critical_facilities_pilot, dams_pilot, cep_centroids_pilot & municipalities_br...")
    # Critical Facilities (CNES Hospitals/UPAs/UBS + INEP Schools)
    con.execute(
        f"""
        CREATE TABLE facilities_stage AS
        SELECT
            'CNES_' || CAST(co_cnes AS VARCHAR) AS facility_id,
            CAST(code_muni AS INTEGER) AS code_muni,
            name_muni,
            abbrev_state AS uf,
            CASE
                WHEN tp_unidade IN (5, 7, 15, 20, 21, 73) THEN 'hospital_upa'
                ELSE 'ubs_health_clinic'
            END AS facility_type,
            COALESCE(NULLIF(TRIM(no_fantasia), ''), no_razao_social, 'Estabelecimento de Saúde') AS name,
            ST_GeomFromWKB(ST_AsWKB(geometry)) AS geom
        FROM read_parquet('{health_raw}')
        WHERE CAST(code_muni AS INTEGER) IN ({pilot_codes_sql})
          AND tp_unidade IN (1, 2, 5, 7, 15, 20, 21, 73)
          AND geometry IS NOT NULL
        UNION ALL
        SELECT
            'INEP_' || CAST(CAST(code_school AS BIGINT) AS VARCHAR) AS facility_id,
            CAST(code_muni AS INTEGER) AS code_muni,
            name_muni,
            abbrev_state AS uf,
            'school' AS facility_type,
            COALESCE(NULLIF(TRIM(name_school), ''), 'Escola') AS name,
            ST_GeomFromWKB(ST_AsWKB(geometry)) AS geom
        FROM read_parquet('{schools_raw}')
        WHERE CAST(code_muni AS INTEGER) IN ({pilot_codes_sql})
          AND COALESCE(tp_situacao_funcionamento, 1) = 1
          AND geometry IS NOT NULL
        """
    )
    con.execute(
        "DELETE FROM facilities_stage WHERE geom IS NULL OR ST_IsEmpty(geom) OR NOT isfinite(ST_X(geom)) OR NOT isfinite(ST_Y(geom))"
    )

    # Pre-tag every facility with intersecting hazards & exact metric distance to nearest R3/R4/ZAS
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
                code_muni,
                hazard_category,
                risk_tier,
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
            f.facility_id,
            f.code_muni,
            f.name_muni,
            f.uf,
            f.facility_type,
            f.name,
            f.lon,
            f.lat,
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
    fac_out = out_dir / "critical_facilities_pilot.parquet"
    con.execute(
        f"""
        COPY (
            SELECT * FROM facilities_enriched
            ORDER BY code_muni, ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
        ) TO '{fac_out}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
        """
    )
    _upgrade_to_geoparquet_1_1(fac_out)

    # Dams (ANA SNISB + ANM SIGBM)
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

    dams_out = out_dir / "dams_pilot.parquet"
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
                    r.dam_id,
                    m.code_muni,
                    m.uf,
                    ROW_NUMBER() OVER (PARTITION BY r.dam_id ORDER BY ST_Distance(r.geom, m.geom)) AS rn
                FROM raw r
                CROSS JOIN pilot_munis m
            )
            SELECT
                r.dam_id,
                n.code_muni,
                n.uf,
                r.name,
                r.purpose,
                r.risk_category_cri,
                r.potential_damage_dpa,
                r.has_public_breach_polygon,
                r.source_id,
                r.source_agency,
                ST_X(r.geom) AS lon,
                ST_Y(r.geom) AS lat,
                {{'xmin': ST_X(r.geom), 'ymin': ST_Y(r.geom), 'xmax': ST_X(r.geom), 'ymax': ST_Y(r.geom)}} AS bbox,
                r.geom
            FROM raw r
            JOIN nearest n ON r.dam_id = n.dam_id AND n.rn = 1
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

    # CNEFE 2022 CEP centroids (compact offline CEP lookup without runtime geocodebr)
    cep_out = out_dir / "cep_centroids_pilot.parquet"
    con.execute(
        f"""
        CREATE TABLE cep_stage AS
        SELECT
            LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') AS cep,
            CAST(code_muni AS INTEGER) AS code_muni,
            municipio AS name_muni,
            estado AS uf,
            CAST(lon AS DOUBLE) AS lon,
            CAST(lat AS DOUBLE) AS lat,
            COALESCE(CAST(desvio_metros AS DOUBLE), 150.0) AS spread_radius_m,
            COALESCE(CAST(n_casos AS INTEGER), 1) AS address_count,
            (
                LPAD(REGEXP_REPLACE(CAST(cep AS VARCHAR), '[^0-9]', '', 'g'), 8, '0') LIKE '%000'
                OR COALESCE(CAST(desvio_metros AS DOUBLE), 0.0) >= 1500.0
            ) AS is_general_cep
        FROM read_parquet('{cep_raw}')
        WHERE CAST(code_muni AS INTEGER) IN ({pilot_codes_sql})
          AND lon IS NOT NULL AND lat IS NOT NULL
        """
    )
    cep_rows = con.execute("SELECT cep, code_muni, name_muni, uf, lon, lat, spread_radius_m, address_count, is_general_cep FROM cep_stage").fetchall()
    con.execute(
        """
        CREATE TABLE cep_enriched (
            cep VARCHAR,
            code_muni INTEGER,
            name_muni VARCHAR,
            uf VARCHAR,
            lon DOUBLE,
            lat DOUBLE,
            spread_radius_m DOUBLE,
            address_count INTEGER,
            is_general_cep BOOLEAN,
            h3_r7 VARCHAR
        )
        """
    )
    con.executemany(
        "INSERT INTO cep_enriched VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (c, cm, nm, uf, lon, lat, rad, cnt, gen, h3.latlng_to_cell(lat, lon, 7))
            for c, cm, nm, uf, lon, lat, rad, cnt, gen in cep_rows
        ],
    )
    con.execute(f"COPY (SELECT * FROM cep_enriched ORDER BY code_muni, cep) TO '{cep_out}' (FORMAT PARQUET, COMPRESSION ZSTD)")

    # Build nationwide municipalities_br.parquet (compact simplified polygons + coverage flags + Censo 2022 pilot totals)
    bater_munis = {
        int(r[0])
        for r in con.execute(f"SELECT DISTINCT CAST(code_muni AS INTEGER) FROM read_parquet('{bater_raw}')").fetchall()
    }
    all_munis = con.execute(
        f"""
        SELECT CAST(code_muni AS INTEGER) AS code_muni, name_muni, abbrev_state AS uf
        FROM read_parquet('{muni_raw}')
        """
    ).fetchall()
    cov_rows = [
        (
            int(cm),
            (uf, strip_accents(nm)) in sgb_all_pairs or int(cm) in PILOT_CODES,
            int(cm) in bater_munis,
            int(cm) in PILOT_CODES,
        )
        for cm, nm, uf in all_munis
    ]
    con.execute(
        "CREATE TABLE muni_flags (code_muni INTEGER, has_sgb_mapping BOOLEAN, has_bater_mapping BOOLEAN, is_pilot BOOLEAN)"
    )
    con.executemany("INSERT INTO muni_flags VALUES (?, ?, ?, ?)", cov_rows)

    muni_out = out_dir / "municipalities_br.parquet"
    con.execute(
        f"""
        CREATE TABLE munis_final AS
        WITH base AS (
            SELECT
                CAST(m.code_muni AS INTEGER) AS code_muni,
                m.name_muni,
                m.abbrev_state AS uf,
                f.is_pilot,
                f.has_sgb_mapping,
                f.has_bater_mapping,
                COALESCE(e.censo_2022_population, 0) AS censo_2022_population,
                COALESCE(e.censo_2022_households, 0) AS censo_2022_households,
                COALESCE(e.est_pop_high_risk, 0) AS est_pop_high_risk,
                COALESCE(e.est_dom_high_risk, 0) AS est_dom_high_risk,
                ST_X(ST_Centroid(ST_GeomFromWKB(ST_AsWKB(m.geometry)))) AS centroid_lon,
                ST_Y(ST_Centroid(ST_GeomFromWKB(ST_AsWKB(m.geometry)))) AS centroid_lat,
                CASE
                    WHEN f.is_pilot THEN ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(m.geometry)))
                    ELSE ST_MakeValid(ST_SimplifyPreserveTopology(ST_GeomFromWKB(ST_AsWKB(m.geometry)), 0.002))
                END AS geom
            FROM read_parquet('{muni_raw}') m
            JOIN muni_flags f ON CAST(m.code_muni AS INTEGER) = f.code_muni
            LEFT JOIN muni_exposure_summary e ON CAST(m.code_muni AS INTEGER) = e.code_muni
        )
        SELECT
            code_muni,
            name_muni,
            uf,
            is_pilot,
            has_sgb_mapping,
            has_bater_mapping,
            censo_2022_population,
            censo_2022_households,
            est_pop_high_risk,
            est_dom_high_risk,
            centroid_lon,
            centroid_lat,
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

    print("[7/7] Compiling MIDR / S2iD Atlas Digital history (1991–2025, all 5,570 municipalities)...")
    atlas_csv = download_file(
        MIDR_ATLAS_CSV, cache_dir / "BD_Atlas_1991_2025_v1.1_2026.08.06_Consolidado.csv"
    )
    s2id_ndjson = work_dir / "s2id_clean.jsonl"
    with atlas_csv.open("r", encoding="latin1", errors="replace") as f_in, s2id_ndjson.open(
        "w", encoding="utf-8"
    ) as f_out:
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
                        "tipologia": (row.get("descricao_tipologia") or row.get("tipologia") or "").strip(),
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

    # Generate manifest.json with file checksums, sizes, and counts
    artifacts = [
        "municipalities_br.parquet",
        "hazard_polygons_pilot.parquet",
        "dams_pilot.parquet",
        "critical_facilities_pilot.parquet",
        "cep_centroids_pilot.parquet",
        "s2id_history_br.parquet",
    ]
    file_meta: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    for name in artifacts:
        p = out_dir / name
        if not p.exists():
            continue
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
        "schema_version": "0.1.0",
        "geoparquet_version": "1.1.0",
        "crs": "OGC:CRS84",
        "snapshot_tag": snapshot_tag,
        "built_at_utc": datetime.now(UTC).isoformat(),
        "total_size_mb": round(total_bytes / 1_048_576, 2),
        "pilot_municipalities": [
            {"code_muni": cm, "name": meta["name"], "uf": meta["uf"], "archetype": meta["archetype"]}
            for cm, meta in PILOT_MUNICIPALITIES.items()
        ],
        "sources": {
            "SGB_RISCO_GEOLOGICO": "https://geoservicos.sgb.gov.br/geoserver/ows",
            "IBGE_CEMADEN_BATER_2018": IBGE_BATER_MORADOR_XLSX,
            "ANA_VULNERABILIDADE_INUNDACOES": ANA_FLOOD_REACHES_LAYER,
            "ANA_SNISB": ANA_SNISB_LAYER,
            "ANM_SIGBM_MANCHAS": ANM_BREACH_LAYER,
            "IBGE_CENSO_2022": IBGE_CENSO2022_GPKG_BASE,
            "IPEA_GEOBR_PREP": GEOBR_BASE,
            "IPEA_CNEFE_2022": CNEFE_BASE,
            "MIDR_ATLAS_DIGITAL_S2ID": MIDR_ATLAS_CSV,
        },
        "files": file_meta,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    shutil.rmtree(work_dir, ignore_errors=True)
    con.close()
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile atlas-risco-br GeoParquet 1.1 pilot pack.")
    parser.add_argument("--out-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("/tmp/atlas_risco_etl_cache"),
    )
    args = parser.parse_args()
    manifest = build_pilot(args.out_dir, args.cache_dir)
    print("\n=== ETL COMPLETE ===")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
