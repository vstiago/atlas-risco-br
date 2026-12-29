"""GeoParquet 1.1 compliance, Brazil coordinate axis-order, and EPSG:5880 metric distance tests."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from atlas_risco.engine import AtlasEngine

SPATIAL_FILES = (
    "municipalities_br.parquet",
    "hazard_polygons_pilot.parquet",
    "dams_pilot.parquet",
    "critical_facilities_pilot.parquet",
)


def test_geoparquet_1_1_metadata_and_bbox_covering(pilot_data_dir: Path) -> None:
    for fn in SPATIAL_FILES:
        path = pilot_data_dir / fn
        assert path.exists(), f"Missing GeoParquet artifact: {path}"
        meta = pq.read_schema(path).metadata or {}
        assert b"geo" in meta, f"Missing 'geo' metadata key in {fn}"
        geo = json.loads(meta[b"geo"].decode("utf-8"))
        assert geo["version"] == "1.1.0", f"Expected GeoParquet 1.1.0 in {fn}, got {geo['version']}"
        col_meta = geo["columns"][geo["primary_column"]]
        assert col_meta["encoding"] == "WKB"
        assert "covering" in col_meta and "bbox" in col_meta["covering"]


def test_brazil_lon_lat_axis_order(pilot_data_dir: Path) -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    for fn in SPATIAL_FILES:
        path = pilot_data_dir / fn
        bounds = con.execute(
            f"SELECT MIN(bbox.xmin), MAX(bbox.xmax), MIN(bbox.ymin), MAX(bbox.ymax) FROM read_parquet('{path}')"
        ).fetchone()
        assert bounds is not None
        xmin, xmax, ymin, ymax = bounds
        assert -75.0 <= xmin <= xmax <= -28.0, f"Longitude out of Brazil bounds in {fn}: {xmin}..{xmax}"
        assert -34.5 <= ymin <= ymax <= 6.0, f"Latitude out of Brazil bounds in {fn}: {ymin}..{ymax}"


def test_epsg_5880_metric_distance_accuracy(engine: AtlasEngine, pilot_data_dir: Path) -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    # Pick a Petrópolis polygon centroid and verify inside=0m and ~1km east offset is ~1000m
    row = con.execute(
        f"""
        SELECT ST_X(ST_PointOnSurface(geom)), ST_Y(ST_PointOnSurface(geom))
        FROM read_parquet('{pilot_data_dir / "hazard_polygons_pilot.parquet"}')
        WHERE code_muni = 3303906
        LIMIT 1
        """
    ).fetchone()
    assert row is not None
    lon, lat = float(row[0]), float(row[1])
    inside = engine.check_location_risk(lat=lat, lon=lon, proximity_radius_m=500, offline=True)
    assert any(
        h.match_relation == "inside_polygon" and h.distance_m == 0.0 for h in inside.structural_hazards
    )

    # Offset ~0.009 degrees (~920-1000 m at 22.5S) in EPSG:5880 measurement
    dist_row = con.execute(
        """
        SELECT ST_Distance(
            ST_Transform(ST_Point(?, ?), 'EPSG:4326', 'EPSG:5880', always_xy := true),
            ST_Transform(ST_Point(?, ?), 'EPSG:4326', 'EPSG:5880', always_xy := true)
        )
        """,
        [lon, lat, lon + 0.01, lat],
    ).fetchone()
    assert dist_row is not None
    d_m = dist_row[0]
    assert 900.0 <= float(d_m) <= 1150.0
