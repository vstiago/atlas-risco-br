"""CLI (`risco`), Starlette web API, and static GitHub Pages exporter tests."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner
from starlette.testclient import TestClient

from atlas_risco.cli import main as cli_main
from atlas_risco.engine import AtlasEngine
from atlas_risco.web.exporter import export_static_site
from atlas_risco.web.server import create_app


def test_cli_commands_offline(pilot_data_dir: Path, tmp_path: Path) -> None:
    runner = CliRunner()

    res_status = runner.invoke(cli_main, ["--data-dir", str(pilot_data_dir), "status"])
    assert res_status.exit_code == 0
    assert "AVISO DE SEGURANÇA DE VIDA" in res_status.output
    assert "hazard_polygons_pilot.parquet" in res_status.output

    res_muni = runner.invoke(
        cli_main, ["--data-dir", str(pilot_data_dir), "municipio", "2704302", "--json"]
    )
    assert res_muni.exit_code == 0
    assert '"code_muni": 2704302' in res_muni.output

    res_alerts = runner.invoke(
        cli_main, ["--data-dir", str(pilot_data_dir), "alertas", "3303906", "--offline", "--json"]
    )
    assert res_alerts.exit_code == 0
    assert '"offline_mode": true' in res_alerts.output

    out_site = tmp_path / "site_out"
    res_exp = runner.invoke(
        cli_main, ["--data-dir", str(pilot_data_dir), "export-web", "--out-dir", str(out_site)]
    )
    assert res_exp.exit_code == 0
    assert (out_site / "index.html").exists()
    assert (out_site / "data" / "bootstrap.json").exists()


def test_starlette_web_api_and_static_export(engine: AtlasEngine, tmp_path: Path) -> None:
    app = create_app(engine)
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "Atlas Risco BR" in r_home.text
    assert "Defesa Civil 199" in r_home.text

    r_boot = client.get("/api/bootstrap")
    assert r_boot.status_code == 200
    cities = r_boot.json()["cities"]
    assert len(cities) == 6

    for cm in (4314902, 3303906, 3550704, 2611606, 2704302, 3109006):
        rc = client.get(f"/api/city/{cm}")
        assert rc.status_code == 200
        body = rc.json()
        assert len(body["hazards_geojson"]["features"]) > 0

        rl = client.get(f"/api/live/{cm}?offline=1")
        assert rl.status_code == 200

    r_chk = client.get("/api/check?lat=-22.505&lon=-43.178&sim_rain_mm=80&offline=1")
    assert r_chk.status_code == 200
    assert r_chk.json()["resolved_location"]["code_muni"] == 3303906

    out_dir = tmp_path / "static_pages"
    export_static_site(engine, out_dir=out_dir, refresh_live=False)
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "./styles.css" in html
    assert "./app.js" in html
    assert (out_dir / "data" / "city_2704302.json").exists()
    assert (out_dir / "data" / "live_3109006.json").exists()
