"""Tests for per-UF state partitioning, SHA-256 zip packaging, engine discovery, and `risco dados` CLI."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import duckdb
import pytest
from click.testing import CliRunner

from atlas_risco.cli import main as cli_main
from atlas_risco.engine import AtlasEngine
from atlas_risco.etl.build_uf import tile_bbox
from atlas_risco.snapshots import (
    install_uf_zip,
    list_installed_uf_packs,
    package_uf_zip,
    sha256_file,
    verify_uf_pack,
)


def _write_synthetic_se_pack(uf_dir: Path) -> None:
    """Create a minimal valid GeoParquet pack for UF=SE centered on Aracaju (2800308)."""
    uf_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")

    haz_pq = uf_dir / "hazard_polygons_SE.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                'SGB_SE_ARACAJU_1' AS polygon_id,
                2800308 AS code_muni,
                'Aracaju' AS name_muni,
                'SE' AS uf,
                'SGB_RISCO_GEOLOGICO' AS source_id,
                'Serviço Geológico do Brasil (SGB/CPRM)' AS source_agency,
                '2024-05-01' AS survey_date,
                'flood' AS hazard_category,
                '1.2.1.0.0' AS cobrade_code,
                'R4_very_high' AS risk_tier,
                'Zona Norte — Aracaju' AS sector_locality,
                420 AS surveyed_people_exposed,
                NULL::INTEGER AS bater2010_people,
                480 AS censo2022_est_pop_exposed,
                160 AS censo2022_est_dom_exposed,
                'Drenagem urbana prioritária' AS recommended_interventions,
                {{'xmin': -37.09, 'ymin': -10.95, 'xmax': -37.05, 'ymax': -10.90}} AS bbox,
                ST_GeomFromText('POLYGON((-37.09 -10.95, -37.05 -10.95, -37.05 -10.90, -37.09 -10.90, -37.09 -10.95))') AS geom
        ) TO '{haz_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    stats_pq = uf_dir / "muni_stats_SE.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                2800308 AS code_muni,
                'Aracaju' AS name_muni,
                'SE' AS uf,
                TRUE AS has_sgb_mapping,
                TRUE AS has_bater_mapping,
                602757 AS censo_2022_population,
                235000 AS censo_2022_households,
                480 AS est_pop_high_risk,
                160 AS est_dom_high_risk
        ) TO '{stats_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    fac_pq = uf_dir / "critical_facilities_SE.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                'CNES_28001' AS facility_id,
                2800308 AS code_muni,
                'Aracaju' AS name_muni,
                'SE' AS uf,
                'hospital_upa' AS facility_type,
                'Hospital Zona Norte SE' AS name,
                -37.07 AS lon,
                -10.925 AS lat,
                ['flood']::VARCHAR[] AS intersecting_hazard_categories,
                'R4_very_high' AS highest_risk_tier,
                TRUE AS in_high_risk_polygon,
                0.0 AS distance_to_nearest_r3_r4_m,
                {{'xmin': -37.07, 'ymin': -10.925, 'xmax': -37.07, 'ymax': -10.925}} AS bbox,
                ST_Point(-37.07, -10.925) AS geom
        ) TO '{fac_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    dams_pq = uf_dir / "dams_SE.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                'SNISB_SE_1' AS dam_id,
                2800308 AS code_muni,
                'SE' AS uf,
                'Barragem Poxim Teste' AS name,
                'Abastecimento' AS purpose,
                'Médio' AS risk_category_cri,
                'Alto' AS potential_damage_dpa,
                FALSE AS has_public_breach_polygon,
                'ANA_SNISB' AS source_id,
                'Agência Nacional de Águas (ANA / SNISB)' AS source_agency,
                -37.15 AS lon,
                -10.91 AS lat,
                {{'xmin': -37.15, 'ymin': -10.91, 'xmax': -37.15, 'ymax': -10.91}} AS bbox,
                ST_Point(-37.15, -10.91) AS geom
        ) TO '{dams_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    cep_pq = uf_dir / "cep_centroids_SE.parquet"
    con.execute(
        f"""
        COPY (
            SELECT
                '49010000' AS cep,
                2800308 AS code_muni,
                'Aracaju' AS name_muni,
                'SE' AS uf,
                -37.07 AS lon,
                -10.925 AS lat,
                80.0 AS spread_radius_m,
                25 AS address_count,
                FALSE AS is_general_cep,
                '8775e1c00ffffff' AS h3_r7
        ) TO '{cep_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )

    files_meta = {}
    total_bytes = 0
    for fn in (
        "hazard_polygons_SE.parquet",
        "muni_stats_SE.parquet",
        "critical_facilities_SE.parquet",
        "dams_SE.parquet",
        "cep_centroids_SE.parquet",
    ):
        p = uf_dir / fn
        total_bytes += p.stat().st_size
        rc = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{p}')").fetchone() or (0,))[0])
        files_meta[fn] = {
            "size_bytes": p.stat().st_size,
            "size_mb": round(p.stat().st_size / 1_048_576, 3),
            "row_count": rc,
            "sha256": sha256_file(p),
        }

    manifest = {
        "schema_version": "0.2.0",
        "geoparquet_version": "1.1.0",
        "crs": "OGC:CRS84",
        "uf": "SE",
        "municipality_count": 75,
        "include_susceptibility": True,
        "snapshot_tag": "data-v2026.12.06",
        "built_at_utc": "2026-12-06T12:00:00+00:00",
        "total_size_mb": round(total_bytes / 1_048_576, 3),
        "files": files_meta,
    }
    (uf_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def test_tile_bbox_bounds() -> None:
    tiles = tile_bbox((-73.9, -11.2, -66.5, -7.1), max_span_deg=3.0)
    assert len(tiles) == 6
    for xmin, ymin, xmax, ymax in tiles:
        assert xmax - xmin <= 3.01
        assert ymax - ymin <= 3.01


def test_uf_pack_packaging_verification_engine_and_cli(pilot_data_dir: Path, tmp_path: Path) -> None:
    build_root = tmp_path / "build_states"
    _write_synthetic_se_pack(build_root / "SE")

    # Package & install atomically
    zip_path = tmp_path / "uf-SE.zip"
    pkg_info = package_uf_zip(build_root / "SE", zip_path)
    assert pkg_info["size_bytes"] > 0

    install_root = tmp_path / "installed_states"
    installed = install_uf_zip(zip_path, install_root)
    assert installed["valid"] is True
    assert installed["uf"] == "SE"

    packs = list_installed_uf_packs([install_root])
    assert len(packs) == 1
    assert packs[0]["uf"] == "SE"

    # Point engine to pilot_data_dir (for municipalities_br & s2id) + isolated install_root
    eng = AtlasEngine(data_dir=pilot_data_dir, states_dir=install_root)
    prof = eng.get_municipality_risk_profile(2800308)
    assert prof.coverage_source == "uf_pack"
    assert prof.censo_2022_population == 602757
    assert prof.hazard_polygon_count == 1
    assert "não integra o pacote vetorial piloto" not in prof.coverage_caveat

    exp = eng.get_critical_exposure(2800308)
    assert len(exp.facilities_inside_risk_areas) == 1
    assert exp.facilities_inside_risk_areas[0].name == "Hospital Zona Norte SE"

    chk = eng.check_location_risk(cep="49010-000", offline=True)
    assert chk.resolved_location.code_muni == 2800308
    assert chk.in_mapped_high_risk_area is True
    assert chk.highest_structural_risk == "R4_very_high"
    assert len(chk.nearby_high_dpa_dams) == 1

    status = eng.get_dataset_status()
    assert any(p["uf"] == "SE" for p in status.installed_uf_packs)

    # CLI commands against custom --states-dir
    runner = CliRunner()
    res_list = runner.invoke(
        cli_main,
        [
            "--data-dir",
            str(pilot_data_dir),
            "--states-dir",
            str(install_root),
            "dados",
            "listar",
            "--json",
        ],
    )
    assert res_list.exit_code == 0
    assert '"uf": "SE"' in res_list.output

    res_ver = runner.invoke(
        cli_main,
        [
            "--data-dir",
            str(pilot_data_dir),
            "--states-dir",
            str(install_root),
            "dados",
            "verificar",
            "--uf",
            "SE",
            "--json",
        ],
    )
    assert res_ver.exit_code == 0
    assert '"valid": true' in res_ver.output

    # Tampering check: corrupting a file must fail verify_uf_pack
    (install_root / "SE" / "cep_centroids_SE.parquet").write_bytes(b"corrupted")
    bad_ver = verify_uf_pack(install_root / "SE")
    assert bad_ver["valid"] is False

    # Zip-slip guard check
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "bad")
    with pytest.raises(ValueError, match=r"(?i)path traversal|insegura"):
        install_uf_zip(bad_zip, install_root)

    # Combined allowlist rejects rogue.json in both install_uf_zip and install_national_core_zip
    from atlas_risco.snapshots import install_national_core_zip

    rogue_zip = tmp_path / "rogue.zip"
    with zipfile.ZipFile(rogue_zip, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("rogue.json", '{"bad": true}')
    with pytest.raises(ValueError, match="não permitido"):
        install_uf_zip(rogue_zip, install_root)
    with pytest.raises(ValueError, match="não permitido"):
        install_national_core_zip(rogue_zip, tmp_path / "core_rogue_out")

    # verify_uf_pack blocks traversal filenames inside manifest.json
    unsafe_dir = tmp_path / "unsafe_pack"
    unsafe_dir.mkdir()
    (unsafe_dir / "manifest.json").write_text(
        json.dumps({"uf": "SE", "files": {"../escape.parquet": {"sha256": "0" * 64}}}),
        encoding="utf-8",
    )
    unsafe_ver = verify_uf_pack(unsafe_dir)
    assert unsafe_ver["valid"] is False
    assert unsafe_ver["files"] == [
        {"filename": "../escape.parquet", "ok": False, "reason": "unsafe_path"}
    ]


def test_zero_row_geoparquet_1_1_upgrade(tmp_path: Path) -> None:
    from atlas_risco.etl.build_pilot import _upgrade_to_geoparquet_1_1

    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    empty_pq = tmp_path / "empty_geo.parquet"
    con.execute(
        "CREATE TABLE empty_g (id VARCHAR, bbox STRUCT(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE), geom GEOMETRY)"
    )
    con.execute(f"COPY (SELECT * FROM empty_g) TO '{empty_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    _upgrade_to_geoparquet_1_1(empty_pq)

    import pyarrow.parquet as pq

    meta = pq.read_table(empty_pq).schema.metadata or {}
    assert b"geo" in meta
    geo = json.loads(meta[b"geo"].decode("utf-8"))
    assert geo["version"] == "1.1.0"
    assert geo["columns"]["geom"]["covering"]["bbox"]["xmin"] == ["bbox", "xmin"]


def test_large_json_object_ingest(tmp_path: Path) -> None:
    ndjson_path = tmp_path / "large_suscet.jsonl"
    big_payload = "x" * 18_500_000  # >16 MiB DuckDB default maximum_object_size
    ndjson_path.write_text(json.dumps({"id": "BIG_1", "blob": big_payload}) + "\n", encoding="utf-8")

    con = duckdb.connect(":memory:")
    row = con.execute(
        f"SELECT id, length(blob) FROM read_json_auto('{ndjson_path}', maximum_object_size=536870912)"
    ).fetchone()
    assert row == ("BIG_1", 18_500_000)

    # Also verify build_uf and build_pilot pass maximum_object_size on every read_json_auto call
    from pathlib import Path as _P

    for src_name in ("build_uf.py", "build_pilot.py"):
        src_text = (
            _P(__file__).resolve().parents[1] / "src" / "atlas_risco" / "etl" / src_name
        ).read_text(encoding="utf-8")
        for line in src_text.splitlines():
            if "read_json_auto(" in line:
                assert "maximum_object_size=" in line, f"{src_name} missing maximum_object_size: {line}"


def test_empty_point_filtered_before_hilbert() -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    con.execute("CREATE TABLE facilities_stage (id VARCHAR, geom GEOMETRY)")
    con.execute(
        "INSERT INTO facilities_stage VALUES ('ok', ST_Point(-56.09, -15.60)), ('empty', ST_GeomFromText('POINT EMPTY'))"
    )
    con.execute(
        "DELETE FROM facilities_stage WHERE geom IS NULL OR ST_IsEmpty(geom) OR NOT isfinite(ST_X(geom)) OR NOT isfinite(ST_Y(geom))"
    )
    rows = con.execute(
        """
        SELECT id FROM facilities_stage
        ORDER BY ST_Hilbert(geom, ST_Extent(ST_MakeEnvelope(-74.0, -34.0, -28.0, 6.0)))
        """
    ).fetchall()
    assert rows == [("ok",)]


def test_snapshots_hardening_issue_32(tmp_path: Path) -> None:
    import hashlib

    from atlas_risco.snapshots import install_national_core_zip

    def _sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    # 1. Non-ASCII sha256 in tampered manifest.json returns valid=False (never raises TypeError)
    pack_non_ascii = tmp_path / "pack_non_ascii"
    pack_non_ascii.mkdir()
    sample_data = b"parquet-bytes"
    (pack_non_ascii / "a.parquet").write_bytes(sample_data)
    (pack_non_ascii / "manifest.json").write_text(
        json.dumps({"uf": "SE", "files": {"a.parquet": {"sha256": "é" * 64}}}),
        encoding="utf-8",
    )
    ver_na = verify_uf_pack(pack_non_ascii)
    assert ver_na["valid"] is False
    assert ver_na["files"][0]["reason"] == "sha256_mismatch"

    # 2. Symlink to sibling file inside uf_dir is rejected
    pack_sym = tmp_path / "pack_sym"
    pack_sym.mkdir()
    real_pq = pack_sym / "real.parquet"
    real_pq.write_bytes(sample_data)
    (pack_sym / "alias.parquet").symlink_to(real_pq)
    (pack_sym / "manifest.json").write_text(
        json.dumps({"uf": "SE", "files": {"alias.parquet": {"sha256": _sha(sample_data)}}}),
        encoding="utf-8",
    )
    ver_sym = verify_uf_pack(pack_sym)
    assert ver_sym["valid"] is False
    assert ver_sym["files"][0]["reason"] == "symlink_not_allowed"

    # 3. Symlink manifest.json is rejected
    pack_sym_man = tmp_path / "pack_sym_man"
    pack_sym_man.mkdir()
    (pack_sym_man / "manifest.json").symlink_to(pack_non_ascii / "manifest.json")
    ver_sym_man = verify_uf_pack(pack_sym_man)
    assert ver_sym_man["valid"] is False
    assert "symlink" in ver_sym_man["error"]

    # 4. Non-dict meta entry in manifest["files"] is rejected safely
    pack_bad_meta = tmp_path / "pack_bad_meta"
    pack_bad_meta.mkdir()
    (pack_bad_meta / "a.parquet").write_bytes(sample_data)
    (pack_bad_meta / "manifest.json").write_text(
        json.dumps({"uf": "SE", "files": {"a.parquet": "not-a-dict"}}),
        encoding="utf-8",
    )
    ver_bad_meta = verify_uf_pack(pack_bad_meta)
    assert ver_bad_meta["valid"] is False
    assert ver_bad_meta["files"][0]["reason"] == "invalid_meta"

    # 5. install_national_core_zip: missing manifest.json rejected
    muni_bytes = b"muni-ok"
    s2id_bytes = b"s2id-ok"
    no_man_zip = tmp_path / "no_man.zip"
    with zipfile.ZipFile(no_man_zip, "w") as zf:
        zf.writestr("municipalities_br.parquet", muni_bytes)
        zf.writestr("s2id_history_br.parquet", s2id_bytes)
    with pytest.raises(ValueError, match="manifest.json obrigatório"):
        install_national_core_zip(no_man_zip, tmp_path / "out_no_man")

    # 6. install_national_core_zip: missing sha256 entry for extracted file rejected
    no_sha_zip = tmp_path / "no_sha.zip"
    with zipfile.ZipFile(no_sha_zip, "w") as zf:
        zf.writestr("municipalities_br.parquet", muni_bytes)
        zf.writestr("s2id_history_br.parquet", s2id_bytes)
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "snapshot_tag": "data-v1",
                    "files": {"municipalities_br.parquet": {"sha256": _sha(muni_bytes)}},
                }
            ),
        )
    with pytest.raises(ValueError, match="SHA-256 obrigatórios"):
        install_national_core_zip(no_sha_zip, tmp_path / "out_no_sha")

    # 7. install_national_core_zip: tampered file raises ValueError WITHOUT leaking either hash
    expected_muni_sha = _sha(b"different-content")
    actual_muni_sha = _sha(muni_bytes)
    tampered_zip = tmp_path / "tampered.zip"
    with zipfile.ZipFile(tampered_zip, "w") as zf:
        zf.writestr("municipalities_br.parquet", muni_bytes)
        zf.writestr("s2id_history_br.parquet", s2id_bytes)
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "snapshot_tag": "data-v1",
                    "files": {
                        "municipalities_br.parquet": {"sha256": expected_muni_sha},
                        "s2id_history_br.parquet": {"sha256": _sha(s2id_bytes)},
                    },
                }
            ),
        )
    with pytest.raises(ValueError, match="Falha na verificação SHA-256") as exc_info:
        install_national_core_zip(tampered_zip, tmp_path / "out_tampered")
    err_msg = str(exc_info.value)
    assert expected_muni_sha not in err_msg
    assert actual_muni_sha not in err_msg

    # 8. install_national_core_zip: non-ASCII sha256 fails cleanly with ValueError (no TypeError)
    non_ascii_core_zip = tmp_path / "non_ascii_core.zip"
    with zipfile.ZipFile(non_ascii_core_zip, "w") as zf:
        zf.writestr("municipalities_br.parquet", muni_bytes)
        zf.writestr("s2id_history_br.parquet", s2id_bytes)
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "snapshot_tag": "data-v1",
                    "files": {
                        "municipalities_br.parquet": {"sha256": "á" * 64},
                        "s2id_history_br.parquet": {"sha256": _sha(s2id_bytes)},
                    },
                }
            ),
        )
    with pytest.raises(ValueError, match="Falha na verificação SHA-256"):
        install_national_core_zip(non_ascii_core_zip, tmp_path / "out_non_ascii_core")

    # 9. Case-mismatched / case-colliding zip entries rejected in both installers
    upper_man_zip = tmp_path / "upper_man.zip"
    with zipfile.ZipFile(upper_man_zip, "w") as zf:
        zf.writestr("MANIFEST.JSON", "{}")
    with pytest.raises(ValueError, match="minúsculo"):
        install_uf_zip(upper_man_zip, tmp_path / "out_upper_uf")
    with pytest.raises(ValueError, match="minúsculo"):
        install_national_core_zip(upper_man_zip, tmp_path / "out_upper_core")

    upper_pq_zip = tmp_path / "upper_pq.zip"
    with zipfile.ZipFile(upper_pq_zip, "w") as zf:
        zf.writestr("DATA.PARQUET", b"x")
    with pytest.raises(ValueError, match="minúsculo"):
        install_uf_zip(upper_pq_zip, tmp_path / "out_upper_pq")

    collide_zip = tmp_path / "collide.zip"
    with zipfile.ZipFile(collide_zip, "w") as zf:
        zf.writestr("a.parquet", b"1")
        zf.writestr("A.parquet", b"2")
    with pytest.raises(ValueError, match="Colisão"):
        install_uf_zip(collide_zip, tmp_path / "out_collide")
