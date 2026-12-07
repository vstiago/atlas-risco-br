"""Unit and integration tests for WBS 11.1 (AdaptaBrasil) & WBS 11.2 (DOU Portarias)."""

from __future__ import annotations

from pathlib import Path

import duckdb

from atlas_risco.constants import PILOT_CODES
from atlas_risco.etl.adaptabrasil import (
    ADAPTA_COLUMN_TYPES,
    enrich_municipalities_with_adaptabrasil,
    normalize_adaptabrasil_value,
)


def test_normalize_adaptabrasil_value_sentinels() -> None:
    assert normalize_adaptabrasil_value(0.58419, "Alto") == (0.5842, "Alto")
    assert normalize_adaptabrasil_value(0.0, "Muito baixo") == (0.0, "Muito baixo")
    assert normalize_adaptabrasil_value(999, "Dado indisponível") == (None, None)
    assert normalize_adaptabrasil_value(None, "Alto") == (None, None)
    assert normalize_adaptabrasil_value(True, "Alto") == (None, None)
    assert normalize_adaptabrasil_value(float("nan"), "Alto") == (None, None)


def test_enrich_municipalities_with_adaptabrasil_idempotent(tmp_path: Path) -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    muni_pq = tmp_path / "municipalities_br.parquet"
    con.execute(
        """
        CREATE TABLE m_src AS
        SELECT 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
               TRUE AS is_pilot, TRUE AS has_sgb_mapping, TRUE AS has_bater_mapping,
               278881 AS censo_2022_population, 100000 AS censo_2022_households,
               5000 AS est_pop_high_risk, 1500 AS est_dom_high_risk,
               -43.1786 AS centroid_lon, -22.505 AS centroid_lat,
               {'xmin': -43.3, 'ymin': -22.6, 'xmax': -43.0, 'ymax': -22.4} AS bbox,
               ST_MakeEnvelope(-43.3, -22.6, -43.0, -22.4) AS geom
        """
    )
    con.execute(f"COPY m_src TO '{muni_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)")

    override = {
        3303906: {
            "adapta_landslide_present": 0.72,
            "adapta_landslide_present_class": "Alto",
            "adapta_landslide_2030_opt": 0.76,
            "adapta_landslide_2030_pess": 0.81,
            "adapta_landslide_2050_opt": 0.82,
            "adapta_landslide_2050_opt_class": "Muito alto",
            "adapta_landslide_2050_pess": 0.89,
            "adapta_landslide_2050_pess_class": "Muito alto",
            "adapta_flood_present": 0.65,
            "adapta_flood_present_class": "Alto",
            "adapta_flood_2030_opt": 0.69,
            "adapta_flood_2030_pess": 0.73,
            "adapta_flood_2050_opt": 0.74,
            "adapta_flood_2050_opt_class": "Alto",
            "adapta_flood_2050_pess": 0.80,
            "adapta_flood_2050_pess_class": "Muito alto",
            "adapta_drought_present": 0.25,
            "adapta_drought_present_class": "Baixo",
            "adapta_drought_2030_opt": 0.30,
            "adapta_drought_2030_pess": 0.35,
            "adapta_drought_2050_opt": 0.34,
            "adapta_drought_2050_opt_class": "Médio",
            "adapta_drought_2050_pess": 0.42,
            "adapta_drought_2050_pess_class": "Médio",
        }
    }

    res1 = enrich_municipalities_with_adaptabrasil(muni_pq, tmp_path / "cache", table_override=override)
    assert res1["row_count"] == 1
    assert res1["adaptabrasil_matched"] == 1
    assert res1["columns_added"] == len(ADAPTA_COLUMN_TYPES)

    # Re-running must be idempotent without duplicate columns
    res2 = enrich_municipalities_with_adaptabrasil(muni_pq, tmp_path / "cache", table_override=override)
    assert res2["row_count"] == 1
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{muni_pq}')").fetchall()]
    assert len(cols) == len(set(cols))
    assert "adapta_landslide_2050_pess" in cols


def test_pilot_municipalities_have_real_adaptabrasil_scores(pilot_data_dir: Path) -> None:
    muni_pq = pilot_data_dir / "municipalities_br.parquet"
    con = duckdb.connect(":memory:")
    total = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{muni_pq}')").fetchone()[0])
    assert total >= 5570

    rows = con.execute(
        f"""
        SELECT code_muni, adapta_landslide_present, adapta_landslide_2050_pess,
               adapta_flood_present, adapta_flood_2050_pess,
               adapta_drought_present, adapta_drought_2050_pess
        FROM read_parquet('{muni_pq}')
        WHERE is_pilot
        """
    ).fetchall()
    assert len(rows) == len(PILOT_CODES)
    for cm, l0, l50, f0, f50, d0, d50 in rows:
        for val in (l0, l50, f0, f50, d0, d50):
            assert val is not None, f"Missing AdaptaBrasil score for pilot {cm}"
            assert 0.0 <= float(val) <= 1.0
