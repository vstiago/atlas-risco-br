"""Integration tests across all 6 pilot municipalities + unmapped non-pilot caveat."""

from __future__ import annotations

from pathlib import Path

import duckdb

from atlas_risco.constants import PILOT_CODES
from atlas_risco.engine import AtlasEngine


def test_all_six_pilot_municipalities_have_data_and_censo2022(engine: AtlasEngine) -> None:
    for cm in PILOT_CODES:
        prof = engine.get_municipality_risk_profile(cm)
        assert prof.is_pilot is True
        assert prof.censo_2022_population > 10_000
        assert prof.hazard_polygon_count > 0, f"Expected hazard polygons for pilot {cm}"
        assert prof.s2id_total_records > 0, f"Expected S2iD records for pilot {cm}"
        assert "199" in prof.safety_notice.emergency_contacts.values()

        exp = engine.get_critical_exposure(cm)
        assert exp.censo_2022_total_population == prof.censo_2022_population
        assert exp.estimated_population_in_high_risk_polygons <= exp.censo_2022_total_population


def test_maceio_subsidence_and_brumadinho_dam_breach_polygons(
    engine: AtlasEngine, pilot_data_dir: Path
) -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    haz_pq = pilot_data_dir / "hazard_polygons_pilot.parquet"

    # Maceió (2704302) must have erosion_subsidence polygons
    mcz_pt = con.execute(
        f"""
        SELECT ST_X(ST_PointOnSurface(geom)), ST_Y(ST_PointOnSurface(geom))
        FROM read_parquet('{haz_pq}')
        WHERE code_muni = 2704302 AND hazard_category = 'erosion_subsidence'
        LIMIT 1
        """
    ).fetchone()
    assert mcz_pt is not None, "Expected Maceió SGB subsidence polygon"
    mcz_res = engine.check_location_risk(lat=float(mcz_pt[1]), lon=float(mcz_pt[0]), offline=True)
    assert mcz_res.in_mapped_high_risk_area is True
    assert any(h.hazard_category == "erosion_subsidence" for h in mcz_res.structural_hazards)

    # Brumadinho (3109006) must have dam_breach_zas polygons + nearby dams with public breach map
    bru_pt = con.execute(
        f"""
        SELECT ST_X(ST_PointOnSurface(geom)), ST_Y(ST_PointOnSurface(geom))
        FROM read_parquet('{haz_pq}')
        WHERE code_muni = 3109006 AND hazard_category = 'dam_breach_zas'
        LIMIT 1
        """
    ).fetchone()
    assert bru_pt is not None, "Expected Brumadinho ANM dam_breach_zas polygon"
    bru_res = engine.check_location_risk(lat=float(bru_pt[1]), lon=float(bru_pt[0]), offline=True)
    assert bru_res.in_mapped_high_risk_area is True
    assert any(h.hazard_category == "dam_breach_zas" for h in bru_res.structural_hazards)
    assert any(d.has_public_breach_polygon for d in bru_res.nearby_high_dpa_dams)


def test_porto_alegre_2024_history_and_facilities(engine: AtlasEngine) -> None:
    hist = engine.list_disaster_history("Porto Alegre", uf="RS", since_year=2023)
    assert hist.code_muni == 4314902
    assert hist.total_matching_records > 0

    exp = engine.get_critical_exposure(4314902)
    assert len(exp.facilities_inside_risk_areas) + len(exp.facilities_within_250m_buffer) > 0


def test_non_pilot_municipality_triggers_explicit_caveat(engine: AtlasEngine) -> None:
    # Campinas / SP (3509502) is outside the 6-city v0.1 pilot
    prof = engine.get_municipality_risk_profile(3509502)
    assert prof.is_pilot is False
    assert "não integra o pacote vetorial piloto" in prof.coverage_caveat

    # Coordinate near Campinas center
    res = engine.check_location_risk(lat=prof.centroid_lat, lon=prof.centroid_lon, offline=True)
    assert res.in_mapped_high_risk_area is False
    assert "não integra o pacote vetorial piloto" in res.coverage_caveat
