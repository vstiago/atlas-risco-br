"""AdaptaBrasil MCTI municipal climate-threat connector (present, 2030, 2050 RCP/SSP scenarios)."""

from __future__ import annotations

import concurrent.futures
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from atlas_risco.etl.build_pilot import _sha256_file, _upgrade_to_geoparquet_1_1
from atlas_risco.http_client import fetch_json

ADAPTABRASIL_API_BASE = (
    "https://sistema.adaptabrasil.mcti.gov.br/api/mapa-dados/BR/municipio"
)


@dataclass(frozen=True)
class AdaptaIndicatorSpec:
    col_prefix: str
    indicator_id: int
    year: int
    scenario: str
    include_class: bool = False


ADAPTA_SPECS: tuple[AdaptaIndicatorSpec, ...] = (
    # Deslizamento de terra (id=60001): 2015 baseline + 2030/2050 RCP4.5(40) & RCP8.5(41)
    AdaptaIndicatorSpec("adapta_landslide_present", 60001, 2015, "null", include_class=True),
    AdaptaIndicatorSpec("adapta_landslide_2030_opt", 60001, 2030, "40", include_class=False),
    AdaptaIndicatorSpec("adapta_landslide_2030_pess", 60001, 2030, "41", include_class=False),
    AdaptaIndicatorSpec("adapta_landslide_2050_opt", 60001, 2050, "40", include_class=True),
    AdaptaIndicatorSpec("adapta_landslide_2050_pess", 60001, 2050, "41", include_class=True),
    # Inundações, enxurradas e alagamentos (id=60041): 2015 baseline + 2030/2050 RCP4.5(40) & RCP8.5(41)
    AdaptaIndicatorSpec("adapta_flood_present", 60041, 2015, "null", include_class=True),
    AdaptaIndicatorSpec("adapta_flood_2030_opt", 60041, 2030, "40", include_class=False),
    AdaptaIndicatorSpec("adapta_flood_2030_pess", 60041, 2030, "41", include_class=False),
    AdaptaIndicatorSpec("adapta_flood_2050_opt", 60041, 2050, "40", include_class=True),
    AdaptaIndicatorSpec("adapta_flood_2050_pess", 60041, 2050, "41", include_class=True),
    # Risco de estresse hídrico (id=2): 2020 baseline + 2030/2050 SSP2-4.5(49) & SSP5-8.5(50)
    AdaptaIndicatorSpec("adapta_drought_present", 2, 2020, "null", include_class=True),
    AdaptaIndicatorSpec("adapta_drought_2030_opt", 2, 2030, "49", include_class=False),
    AdaptaIndicatorSpec("adapta_drought_2030_pess", 2, 2030, "50", include_class=False),
    AdaptaIndicatorSpec("adapta_drought_2050_opt", 2, 2050, "49", include_class=True),
    AdaptaIndicatorSpec("adapta_drought_2050_pess", 2, 2050, "50", include_class=True),
)

ADAPTA_COLUMN_TYPES: tuple[tuple[str, str], ...] = tuple(
    col_def
    for spec in ADAPTA_SPECS
    for col_def in (
        ((spec.col_prefix, "DOUBLE"), (f"{spec.col_prefix}_class", "VARCHAR"))
        if spec.include_class
        else ((spec.col_prefix, "DOUBLE"),)
    )
)


def normalize_adaptabrasil_value(value: Any, rangelabel: Any) -> tuple[float | None, str | None]:
    """Normalize raw AdaptaBrasil API value + rangelabel, turning sentinels into None."""
    label = str(rangelabel).strip() if rangelabel is not None else ""
    if label.lower() in {"dado indisponível", "dado indisponivel", "sem dado", "indisponível"}:
        return None, None
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, None
    fval = float(value)
    if not math.isfinite(fval):
        return None, None
    return round(fval, 4), (label or None)


def _fetch_single_spec(
    spec: AdaptaIndicatorSpec,
    cache_dir: Path,
    *,
    overwrite: bool = False,
) -> tuple[AdaptaIndicatorSpec, list[dict[str, Any]]]:
    adapta_cache = cache_dir / "adaptabrasil"
    adapta_cache.mkdir(parents=True, exist_ok=True)
    cache_file = adapta_cache / f"{spec.col_prefix}.json"
    if cache_file.exists() and cache_file.stat().st_size > 10 and not overwrite:
        return spec, json.loads(cache_file.read_text(encoding="utf-8"))

    url = (
        f"{ADAPTABRASIL_API_BASE}/{spec.indicator_id}/{spec.year}/{spec.scenario}/adaptabrasil"
    )
    rows = fetch_json(url, timeout=45.0, retries=4)
    if not isinstance(rows, list):
        raise RuntimeError(f"Unexpected AdaptaBrasil response at {url}: {type(rows)}")
    cache_file.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return spec, rows


def fetch_adaptabrasil_table(
    cache_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[int, dict[str, Any]]:
    """Fetch all 15 AdaptaBrasil municipal layers and return {code_muni: {col: val}}."""
    by_muni: dict[int, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = [
            pool.submit(_fetch_single_spec, spec, cache_dir, overwrite=overwrite)
            for spec in ADAPTA_SPECS
        ]
        for fut in concurrent.futures.as_completed(futures):
            spec, rows = fut.result()
            for item in rows:
                ibge_raw = str(item.get("geocod_ibge") or "").strip()
                if not ibge_raw.isdigit():
                    continue
                cm = int(ibge_raw)
                entry = by_muni.setdefault(cm, {})
                score, cls_label = normalize_adaptabrasil_value(
                    item.get("value"), item.get("rangelabel")
                )
                entry[spec.col_prefix] = score
                if spec.include_class:
                    entry[f"{spec.col_prefix}_class"] = cls_label
    return by_muni


def _ensure_spatial(con: duckdb.DuckDBPyConnection) -> None:
    try:
        con.execute("LOAD spatial;")
    except duckdb.Error:
        con.execute("INSTALL spatial; LOAD spatial;")


def enrich_municipalities_with_adaptabrasil(
    muni_pq: Path,
    cache_dir: Path,
    *,
    overwrite: bool = False,
    table_override: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Attach AdaptaBrasil MCTI 2030/2050 climate threat columns to municipalities_br.parquet."""
    if not muni_pq.exists():
        raise FileNotFoundError(f"Arquivo municipal não encontrado: {muni_pq}")

    table = (
        table_override
        if table_override is not None
        else fetch_adaptabrasil_table(cache_dir, overwrite=overwrite)
    )
    con = duckdb.connect(":memory:")
    _ensure_spatial(con)

    col_defs = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{muni_pq}')").fetchall()]
    base_cols = [c for c in col_defs if not str(c).startswith("adapta_")]
    if "geom" not in base_cols:
        raise RuntimeError(f"{muni_pq} não contém coluna geométrica 'geom'")

    # Keep geom as the trailing column for crisp schema ordering
    non_geom_base = [c for c in base_cols if c != "geom"]

    ddl_cols = ", ".join(f"{cname} {ctype}" for cname, ctype in ADAPTA_COLUMN_TYPES)
    con.execute(f"CREATE TABLE adapta_tbl (code_muni INTEGER, {ddl_cols})")

    adapta_col_names = [cname for cname, _ in ADAPTA_COLUMN_TYPES]
    placeholders = ", ".join(["?"] * (1 + len(adapta_col_names)))
    rows_to_insert = [
        tuple([int(cm), *[vals.get(c) for c in adapta_col_names]])
        for cm, vals in sorted(table.items())
    ]
    if rows_to_insert:
        con.executemany(f"INSERT INTO adapta_tbl VALUES ({placeholders})", rows_to_insert)

    select_parts = [f"m.{c}" for c in non_geom_base] + [
        f"a.{c}" for c in adapta_col_names
    ] + ["m.geom"]
    select_sql = ",\n                    ".join(select_parts)

    tmp_fd, tmp_name = tempfile.mkstemp(
        dir=str(muni_pq.parent), prefix=".muni_adapta_", suffix=".parquet"
    )
    import os

    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    tmp_path.unlink(missing_ok=True)
    try:
        con.execute(
            f"""
            COPY (
                SELECT
                    {select_sql}
                FROM read_parquet('{muni_pq}') m
                LEFT JOIN adapta_tbl a ON CAST(m.code_muni AS INTEGER) = a.code_muni
                ORDER BY m.code_muni, ST_Hilbert(m.geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
            ) TO '{tmp_path}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)
            """
        )
        _upgrade_to_geoparquet_1_1(tmp_path)
        tmp_path.replace(muni_pq)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    rc = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{muni_pq}')").fetchone() or (0,))[0])
    matched = int(
        (
            con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{muni_pq}') WHERE adapta_flood_2050_pess IS NOT NULL"
            ).fetchone()
            or (0,)
        )[0]
    )
    sz = muni_pq.stat().st_size
    sha = _sha256_file(muni_pq)

    manifest_path = muni_pq.parent / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("files", {})["municipalities_br.parquet"] = {
            "size_bytes": sz,
            "size_mb": round(sz / 1_048_576, 3),
            "row_count": rc,
            "sha256": sha,
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return {
        "muni_parquet": str(muni_pq),
        "row_count": rc,
        "adaptabrasil_matched": matched,
        "columns_added": len(ADAPTA_COLUMN_TYPES),
        "size_mb": round(sz / 1_048_576, 3),
        "sha256": sha,
    }
