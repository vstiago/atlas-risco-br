"""CLI (`risco`), Starlette web API, and static GitHub Pages exporter tests."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from click.testing import CliRunner
from starlette.testclient import TestClient

from atlas_risco.cli import main as cli_main
from atlas_risco.engine import AtlasEngine
from atlas_risco.web.exporter import SITE_URL, export_static_site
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

    for route in ("/favicon.ico", "/llms.txt", "/manifest.webmanifest", "/og-image.png", "/sitemap.xml"):
        r_asset = client.get(route)
        assert r_asset.status_code == 200, f"Expected 200 for {route}, got {r_asset.status_code}"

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
    assert "./llms.txt" in html
    assert "./manifest.webmanifest" in html
    assert "./icons/icon.svg" in html
    assert "./favicon.ico" in html
    assert "./icons/icon-192.png" in html
    assert "/static/" not in html
    assert 'property="og:image"' in html
    assert f"{SITE_URL}og-image.png" in html
    assert 'name="twitter:card" content="summary_large_image"' in html

    # Validate JSON-LD structured data
    ld_match = re.search(
        r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
        html,
        flags=re.DOTALL,
    )
    assert ld_match is not None, "Missing JSON-LD script block in exported index.html"
    ld_data = json.loads(ld_match.group(1))
    assert ld_data["@type"] == "WebApplication"
    assert ld_data["url"] == SITE_URL
    assert ld_data["isAccessibleForFree"] is True

    # Validate sitemap.xml
    sitemap_path = out_dir / "sitemap.xml"
    assert sitemap_path.is_file()
    sitemap_root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [el.text for el in sitemap_root.findall("sm:url/sm:loc", ns)]
    assert SITE_URL in locs

    # Validate llms.txt, og-image.png, favicon.ico
    llms_text = (out_dir / "llms.txt").read_text(encoding="utf-8")
    assert "atlas-risco-br" in llms_text
    assert "check_location_risk" in llms_text
    assert "ATLAS_RISCO_OFFLINE=1" in llms_text
    assert (out_dir / "og-image.png").is_file()
    assert (out_dir / "og-image.png").stat().st_size > 10_000
    assert (out_dir / "favicon.ico").is_file()
    assert (out_dir / "favicon.ico").stat().st_size > 0

    # Validate manifest.webmanifest and every referenced icon exists
    manifest_path = out_dir / "manifest.webmanifest"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["start_url"] == "./"
    assert manifest["theme_color"] == "#156599"
    assert len(manifest["icons"]) == 4
    for icon in manifest["icons"]:
        icon_file = out_dir / icon["src"].lstrip("./")
        assert icon_file.is_file(), f"Manifest icon missing in export: {icon['src']}"

    assert (out_dir / "data" / "city_2704302.json").exists()
    assert (out_dir / "data" / "live_3109006.json").exists()


def test_eco_wbs_1_4_wave1_regressions() -> None:
    from importlib import resources
    from typing import get_args, get_type_hints

    from atlas_risco.constants import DynamicActivationState, HazardCategory, RiskTier
    from atlas_risco.models import (
        ActiveAlertItem,
        CriticalFacilityExposureItem,
        ResolvedLocation,
    )

    static_dir = Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = (static_dir / "styles.css").read_text(encoding="utf-8")
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")
    manifest = json.loads((static_dir / "manifest.webmanifest").read_text(encoding="utf-8"))

    assert "fonts.googleapis.com" not in index_html
    assert "fonts.gstatic.com" not in index_html
    assert '"IBM Plex' not in styles_css
    assert 'href="tel:199"' in index_html
    assert 'href="tel:193"' in index_html
    assert 'href="tel:192"' in index_html
    assert 'id="mobile-legend-toggle"' in index_html
    assert manifest["id"] == "/atlas-risco-br/"

    for dict_name in (
        "PRECISION_LABELS",
        "RISK_TIER_LABELS",
        "HAZARD_LABELS",
        "DYNAMIC_STATE_LABELS",
        "FACILITY_LABELS",
        "SEVERITY_LABELS",
        "AGENCY_LABELS",
    ):
        assert dict_name in app_js

    resolved_hints = get_type_hints(ResolvedLocation)
    alert_hints = get_type_hints(ActiveAlertItem)
    facility_hints = get_type_hints(CriticalFacilityExposureItem)
    expected_enum_keys = (
        set(get_args(resolved_hints["precision"]))
        | set(get_args(RiskTier))
        | set(get_args(HazardCategory))
        | set(get_args(DynamicActivationState))
        | set(get_args(facility_hints["facility_type"]))
        | set(get_args(alert_hints["severity"]))
        | set(get_args(alert_hints["agency"]))
    )
    for key in sorted(expected_enum_keys):
        assert f"{key}:" in app_js, f"Missing PT-BR label mapping for enum key: {key}"

    assert "5.570" not in app_js
    assert "0 estados" not in app_js
    assert "${ufCount} estados" not in app_js
    assert "cidades piloto" in app_js
    assert "emergency-banner" in app_js
    assert 'href="tel:199"' in app_js
    assert "display: grid;" in styles_css
    assert ">Agora</span>" in index_html
    assert 'simVal.textContent = "Agora"' in app_js


def test_eco_wbs_2_5_wave2_regressions() -> None:
    from importlib import resources

    static_dir = Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = (static_dir / "styles.css").read_text(encoding="utf-8")
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")

    # Unified ecobr:theme without external font CDNs
    assert 'content="light dark"' in index_html
    assert "vendor/ecobr/theme-init.js" in index_html
    assert "ecobr:theme" in (static_dir / "vendor" / "ecobr" / "theme-init.js").read_text(encoding="utf-8")
    assert "ecobr:theme" in app_js
    assert ':root[data-theme="dark"]' in styles_css
    assert "prefers-color-scheme: dark" in styles_css
    assert "tiles.openfreemap.org/styles/dark" in app_js
    assert "tiles.openfreemap.org/styles/positron" in app_js

    # Compact topbar controls, ecosystem switcher (same tab), and about-data dialog
    for required_id in (
        'id="eco-switcher"',
        'id="city-select"',
        'id="btn-theme-toggle"',
        'id="btn-about-data"',
        'id="about-data-modal"',
        'id="tab-mobile-map"',
        'id="tab-mobile-report"',
        'id="mobile-layers-toggle"',
        'id="mobile-rain-toggle"',
        'id="mobile-legend-toggle"',
        'id="rain-sim-toggle"',
        'id="rain-sim-body"',
        'id="btn-alerts-guide"',
        'id="btn-footer-alerts-guide"',
        'id="alerts-guide-modal"',
    ):
        assert required_id in index_html

    for guide_token in ("40199", "Alerta Extremo", "Alerta Severo"):
        assert guide_token in index_html
    assert "zero-pii" not in index_html.lower()
    for js_token in ("isPluvialInmetEvent", "isHeatwaveInmetEvent", "alert-instructions"):
        assert js_token in app_js

    assert "Ecossistema BR ▾" in index_html
    assert '<nav class="eco-switcher-menu"' in index_html
    assert 'role="menu"' not in index_html
    assert 'role="menuitem"' not in index_html
    assert "https://vstiago.github.io/campo-br/" in index_html
    assert "https://vstiago.github.io/dev/" in index_html

    sibling_links = re.findall(r'<a[^>]*href="https://vstiago\.github\.io/[^"]*"[^>]*>', index_html)
    assert len(sibling_links) >= 6
    for link in sibling_links:
        assert 'target="_blank"' not in link

    assert 'id="eco-companion-card"' in app_js
    for companion_url in (
        "https://vstiago.github.io/campo-br/zarc/",
        "https://vstiago.github.io/campo-br/garantia-safra/",
        "https://vstiago.github.io/campo-br/renegociacao-credito/",
        "https://vstiago.github.io/estudante-br/escolas/",
        "https://vstiago.github.io/saude-br/unidades-sus/",
    ):
        assert companion_url in app_js
    assert not re.search(
        r'href="https://vstiago\.github\.io/[^"]*"[^>]*target="_blank"', app_js
    )

    # Inspector risk semaphore, keyboard fly-to, non-mutating city list, dark map controls, and print reset
    assert "risk-semaphore" in app_js
    assert "tech-details" in app_js
    assert 'tabindex="0" role="button"' in app_js
    assert "state.bootstrap.cities.push" not in app_js
    assert ".city-pill.brazil-pill" not in styles_css
    assert ".maplibregl-ctrl-group" in styles_css
    assert ".about-modal a" in styles_css
    assert "@media print" in styles_css
    print_section = styles_css.split("@media print", 1)[1]
    assert ':root:not([data-theme="light"])' in print_section
    media_1180 = styles_css.split("@media (max-width: 1180px)", 1)[1].split(
        "@media (max-width: 960px)", 1
    )[0]
    assert ".search-input-wrap" in media_1180 and "min-width: 0;" in media_1180
    assert "font-variant-numeric: tabular-nums" in styles_css
    assert "offline_mode" in app_js and "liveLoading" in app_js
    assert 'data-mobile-view="map"' in index_html
    inline_scripts = [
        m.group(2)
        for m in re.finditer(r"<script([^>]*)>(.*?)</script>", index_html, flags=re.DOTALL)
        if "application/ld+json" not in m.group(1) and m.group(2).strip()
    ]
    for blk in inline_scripts:
        assert "/static/" not in blk

    import shutil
    import subprocess

    node_bin = shutil.which("node")
    if node_bin is not None:
        harness = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const appCode = fs.readFileSync(process.argv[1], "utf8");
const elements = {};
function makeEl(id) {
  const listeners = {};
  const attrs = {};
  const clsSet = new Set();
  return {
    id,
    value: "",
    textContent: "",
    innerHTML: "",
    hidden: false,
    open: false,
    children: [],
    dataset: {},
    style: {},
    classList: {
      toggle(c, f) {
        if (f === undefined) {
          if (clsSet.has(c)) clsSet.delete(c);
          else clsSet.add(c);
        } else if (f) clsSet.add(c);
        else clsSet.delete(c);
      },
      add(c) { clsSet.add(c); },
      remove(c) { clsSet.delete(c); },
      contains(c) { return clsSet.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    removeAttribute(k) { delete attrs[k]; },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch(ev, o) { (listeners[ev] || []).forEach((fn) => fn(o || {})); },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    closest() { return null; },
    contains() { return false; },
    focus() {},
  };
}

const sandbox = {
  window: {
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    matchMedia: () => ({ matches: false, addEventListener: () => {} }),
    addEventListener: () => {},
    requestAnimationFrame: (cb) => cb(),
    location: { href: "https://vstiago.github.io/atlas-risco-br/" },
  },
  document: {
    documentElement: makeEl("html"),
    getElementById(id) { return (elements[id] = elements[id] || makeEl(id)); },
    createElement(tag) { return makeEl(tag); },
    querySelectorAll() { return []; },
    addEventListener() {},
  },
  URLSearchParams,
  URL,
  console,
  Set,
  Map,
  RegExp,
  Math,
  Array,
  Object,
  String,
  Boolean,
  Number,
  Date,
  JSON,
};
sandbox.window.document = sandbox.document;
const strippedCode = appCode.replace(/\\nbootstrap\\(\\)\\.catch[\\s\\S]*$/, "\\n");
assert.notEqual(strippedCode, appCode, "Expected bootstrap() footer in app.js");
const ctx = vm.runInNewContext(
  strippedCode + "\\n;({ state, renderInspector, setupUiChrome, isPluvialInmetEvent, isHeatwaveInmetEvent, escapeHtml })",
  sandbox,
);

ctx.state.cityBundle = {
  profile: {
    code_muni: 3303906,
    name_muni: "Petrópolis",
    uf: "RJ",
    hazard_polygon_count: 12,
    coverage_caveat: "ok",
  },
  exposure: { facilities_inside_risk_areas: [], facilities_within_250m_buffer: [] },
  history: { disaster_events_total: 0 },
};
ctx.state.simRainMm = null;

// 1. Async live loading shows neutral status instead of flashing Offline
ctx.state.liveLoading = true;
ctx.state.liveBundle = null;
ctx.renderInspector();
const outEl = elements["inspector-content"];
assert.ok(outEl.innerHTML.includes("Atualizando alertas..."));
assert.ok(!outEl.innerHTML.includes("Dados ao Vivo Indisponíveis"));

// 2. Explicit offline_mode surfaces Dados ao Vivo Indisponíveis instead of green Estável
ctx.state.liveLoading = false;
ctx.state.liveBundle = {
  alerts: { offline_mode: true, active_alerts: [], rain_conditions: { effective_24h_mm: 0 } },
};
ctx.renderInspector();
assert.ok(outEl.innerHTML.includes("Dados ao Vivo Indisponíveis"));
assert.ok(!outEl.innerHTML.includes("Sem Alerta Ativo"));

// 3. 3h and 72h rain thresholds trigger Monitoramento Preventivo
ctx.state.liveBundle = {
  alerts: {
    offline_mode: false,
    active_alerts: [],
    rain_conditions: { effective_24h_mm: 5, effective_3h_mm: 21, effective_72h_mm: 20 },
  },
};
ctx.renderInspector();
assert.ok(outEl.innerHTML.includes("Limiar de chuva"));

ctx.state.liveBundle = {
  alerts: {
    offline_mode: false,
    active_alerts: [],
    rain_conditions: { effective_24h_mm: 5, effective_3h_mm: 5, effective_72h_mm: 85 },
  },
};
ctx.renderInspector();
assert.ok(outEl.innerHTML.includes("Limiar de chuva"));

// 4. INMET classifier parity, apostrophe escaping, and non-pluvial heatwave UI wording
assert.equal(ctx.isPluvialInmetEvent("Declínio de Temperatura"), false);
assert.equal(ctx.isPluvialInmetEvent("Tempestade de Poeira"), false);
assert.equal(ctx.isPluvialInmetEvent("Onda de Calor — ausência de chuva"), false);
assert.equal(ctx.isPluvialInmetEvent("Onda de Calor", "Risco de chuva isolada"), false);
assert.equal(ctx.isPluvialInmetEvent("Onda de Calor e Chuvas Intensas"), true);
assert.equal(ctx.isHeatwaveInmetEvent("Onda de Calor e Chuvas Intensas"), true);
assert.equal(ctx.escapeHtml("<img onerror='x'>"), "&lt;img onerror=&#39;x&#39;&gt;");

ctx.state.liveBundle = {
  alerts: {
    offline_mode: false,
    active_alerts: [
      {
        agency: "INMET",
        event_type: "Onda de Calor",
        severity: "extreme",
        headline: "Onda de Calor — Grande Perigo",
        onset_utc: "2026-12-20T15:00:00Z",
        expires_utc: "2026-12-22T23:59:00Z",
      },
    ],
    rain_conditions: { effective_24h_mm: 0, effective_3h_mm: 0, effective_72h_mm: 0 },
  },
};
ctx.renderInspector();
assert.ok(outEl.innerHTML.includes("Aviso Meteorológico (Não-Pluvial)"));
assert.ok(outEl.innerHTML.includes("Onda de calor / térmico"));
assert.ok(!outEl.innerHTML.includes("saia do local"));
assert.ok(outEl.innerHTML.includes("tel:199"));
assert.ok(outEl.innerHTML.includes("(BRT)"));

// Mixed alert renders both Pluvial and thermal badges
ctx.state.liveBundle.alerts.active_alerts = [
  {
    agency: "INMET",
    event_type: "Onda de Calor e Chuvas Intensas",
    severity: "high",
    headline: "Onda de Calor e Chuvas Intensas — Perigo",
  },
];
ctx.renderInspector();
assert.ok(outEl.innerHTML.includes(">Pluvial<"));
assert.ok(outEl.innerHTML.includes("Onda de calor / térmico"));
assert.ok(outEl.innerHTML.includes("saia do local"));

// 5. Desktop collapse followed by mobile rain toggle opens un-collapsed panel
ctx.setupUiChrome();
elements["rain-sim-toggle"].dispatch("click");
assert.equal(elements["rain-sim-body"].hidden, true);
assert.equal(elements["rain-sim-panel"].classList.contains("is-collapsed"), true);
elements["mobile-rain-toggle"].dispatch("click");
assert.equal(elements["rain-sim-panel"].classList.contains("is-open"), true);
assert.equal(elements["rain-sim-body"].hidden, false);
assert.equal(elements["rain-sim-panel"].classList.contains("is-collapsed"), false);

// 6. Alerts guide modal open/close bindings
elements["btn-alerts-guide"].dispatch("click");
assert.equal(elements["alerts-guide-modal"].getAttribute("open"), "");
elements["btn-close-alerts-guide"].dispatch("click");
assert.equal(elements["alerts-guide-modal"].getAttribute("open"), null);
elements["btn-footer-alerts-guide"].dispatch("click");
assert.equal(elements["alerts-guide-modal"].getAttribute("open"), "");
elements["alerts-guide-modal"].dispatch("click", { target: elements["alerts-guide-modal"] });
assert.equal(elements["alerts-guide-modal"].getAttribute("open"), null);
"""
        proc = subprocess.run(
            [node_bin, "-e", harness, str(static_dir / "app.js")],
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.returncode == 0


def test_eco_wbs_3_6_ecobr_kit_adoption(engine: AtlasEngine, tmp_path: Path) -> None:
    import shutil
    import subprocess
    from importlib import resources

    from ecobr_kit.audit import WebAuditConfig, audit_web_dir
    from ecobr_kit.sync import sync_web_assets
    from ecobr_kit.versions import VersionCheckConfig, check_project_versions

    static_dir = Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))
    vendor_dir = static_dir / "vendor" / "ecobr"

    sync_res = sync_web_assets(vendor_dir, profile="tier1", check=True)
    assert sync_res.ok, f"Ativos vendored tier1 fora de sincronia: {sync_res}"

    audit_issues = audit_web_dir(
        WebAuditConfig(
            web_dir=static_dir,
            check_sw=False,
            allow_unsafe_inline_scripts=False,
            allowed_hosts=(
                "unpkg.com",
                "cdn.jsdelivr.net",
                "tiles.openfreemap.org",
                "tile.openstreetmap.org",
            ),
            check_manifest=True,
        )
    )
    errors = [issue for issue in audit_issues if issue.level == "error"]
    assert not errors, f"Auditoria ecobr-kit falhou para Atlas: {errors}"

    root_dir = Path(__file__).resolve().parents[1]
    version_cfg = VersionCheckConfig(
        root=root_dir,
        init_file_rel="src/atlas_risco/__init__.py",
        mcp_server_rel=None,
        server_json_rel="server.json",
        expected_mcp_name="io.github.vstiago/atlas-risco-br",
        glama_json_rel="glama.json",
        expected_maintainer="vstiago",
        readme_rel="README.md",
        require_mcp_name_in_readme=True,
        extra_regex_checks={
            "src/atlas_risco/web/static/llms.txt": r"Pacote PyPI:\s*`atlas-risco-br`\s*\(`v([^`,]+)`",
        },
    )
    assert check_project_versions(version_cfg) == []

    out_dir = tmp_path / "atlas_export_w3"
    export_static_site(engine, out_dir=out_dir, refresh_live=False)

    not_found_html = (out_dir / "404.html").read_text(encoding="utf-8")
    assert "/static/" not in not_found_html
    assert 'class="btn-home" href="/atlas-risco-br/"' in not_found_html
    assert "/atlas-risco-br/vendor/ecobr/theme-init.js" in not_found_html
    assert "/atlas-risco-br/vendor/ecobr/tokens.css" in not_found_html
    assert "tel:199" in not_found_html
    assert "tel:193" in not_found_html
    assert "tel:192" in not_found_html
    assert (out_dir / "ecobr-bridge.js").is_file()
    for fname in (
        "tokens.css",
        "theme-init.js",
        "prefs.js",
        "qrcode.js",
        "pii-guard.js",
        "share-card.js",
        "report-core.js",
        "ecosystem.json",
    ):
        assert (out_dir / "vendor" / "ecobr" / fname).is_file(), f"Missing exported vendor file: {fname}"

    client = TestClient(create_app(engine))
    assert client.get("/404.html").status_code == 200
    nf_resp = client.get("/rota-inexistente")
    assert nf_resp.status_code == 404
    assert "Atlas Risco BR" in nf_resp.text
    assert 'class="btn-home" href="/"' in nf_resp.text
    api_nf = client.get("/api/rota-inexistente")
    assert api_nf.status_code == 404
    assert api_nf.json() == {"error": "Not found"}

    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = (static_dir / "styles.css").read_text(encoding="utf-8")
    assert "about-modal-note" in index_html
    assert 'class="caveat-box" style=' not in index_html
    assert styles_css.index(".search-input-wrap") < styles_css.index("@media (max-width: 1180px)")
    assert 'data-eco-site="atlas"' in index_html
    assert 'http-equiv="Content-Security-Policy"' in index_html
    assert "/static/vendor/ecobr/tokens.css" in index_html
    assert "/static/ecobr-bridge.js" in index_html
    for eid in (
        'id="btn-font-dec"',
        'id="btn-font-reset"',
        'id="btn-font-inc"',
        'id="print-dossier-header"',
        'id="print-dossier-footer"',
    ):
        assert eid in index_html, f"Missing {eid} in index.html"

    node_bin = shutil.which("node")
    if node_bin is not None:
        js_files = [
            static_dir / "app.js",
            static_dir / "ecobr-bridge.js",
            *sorted(vendor_dir.glob("*.js")),
        ]
        for js_fp in js_files:
            subprocess.run([node_bin, "--check", str(js_fp)], capture_output=True, text=True, check=True)

        esm_script = """
import assert from "node:assert/strict";
import { containsPiiInInput } from "./vendor/ecobr/pii-guard.js";
import { encodeQrMatrix } from "./vendor/ecobr/qrcode.js";
import { buildSafeCardPayload, CARD_PALETTES } from "./vendor/ecobr/share-card.js";

assert.equal(CARD_PALETTES.atlas.accent, "#156599");
assert.equal(containsPiiInInput({ lat: -23.55051990123, lng: -46.63330800123456 }), null);
assert.equal(containsPiiInInput({ lat: "-23.55051990123", lng: "-46.63330800123456" }), null);
const cardRes = buildSafeCardPayload({
  siteId: "atlas",
  appName: "atlas-risco-br",
  slug: "",
  title: "Petrópolis/RJ (IBGE 3303906)",
  category: "Atlas Risco BR · Painel Municipal",
  competencia: "data-v2026.12.06",
  highlights: [
    "Situação: Monitoramento Preventivo",
    "Chuva 24h: 35 mm · Alertas ativos: 1",
  ],
  legalBasis: "Informativo não-oficial. Emergência: Defesa Civil 199 · Bombeiros 193 · SAMU 192.",
  shareUrl: "https://vstiago.github.io/atlas-risco-br/#muni=3303906",
});
assert.equal(cardRes.ok, true);
assert.equal(cardRes.payload.routeLabel, "vstiago.github.io/atlas-risco-br/");
assert.ok(cardRes.payload.legalBasis.includes("199"));
assert.ok(cardRes.payload.legalBasis.includes("193"));
assert.ok(cardRes.payload.legalBasis.includes("192"));
assert.ok(encodeQrMatrix(cardRes.payload.qrUrl).size >= 21);
assert.equal(
  buildSafeCardPayload({
    siteId: "atlas",
    appName: "atlas-risco-br",
    slug: "",
    title: "Petrópolis/RJ (IBGE 3303906)",
    shareUrl: "https://vstiago.github.io/atlas-risco-br/?a=1&s=12345678900",
  }).ok,
  false,
);
console.log(JSON.stringify({ ok: true }));
"""
        esm_proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", esm_script],
            cwd=static_dir,
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(esm_proc.stdout)["ok"] is True

        vm_harness = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const appCode = fs.readFileSync(process.argv[1], "utf8");
const elements = {};
function makeEl(id) {
  const listeners = {};
  const attrs = {};
  const clsSet = new Set();
  return {
    id,
    value: "",
    textContent: "",
    innerHTML: "",
    hidden: false,
    open: false,
    children: [],
    dataset: {},
    style: {},
    classList: {
      toggle(c, f) {
        if (f === undefined) {
          if (clsSet.has(c)) clsSet.delete(c);
          else clsSet.add(c);
        } else if (f) clsSet.add(c);
        else clsSet.delete(c);
      },
      add(c) { clsSet.add(c); },
      remove(c) { clsSet.delete(c); },
      contains(c) { return clsSet.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    removeAttribute(k) { delete attrs[k]; },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch(ev, o) { (listeners[ev] || []).forEach((fn) => fn(o || {})); },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    closest() { return null; },
    contains() { return false; },
    focus() {},
  };
}

const winListeners = {};
const sandbox = {
  window: {
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    matchMedia: () => ({ matches: false, addEventListener: () => {} }),
    addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
    dispatchEvent: (ev) => { (winListeners[ev?.type] || []).forEach((fn) => fn(ev)); },
    requestAnimationFrame: (cb) => cb(),
    location: { href: "https://vstiago.github.io/atlas-risco-br/?cep=25620000#muni=3303906", hash: "#muni=3303906", search: "?cep=25620000" },
  },
  document: {
    documentElement: makeEl("html"),
    getElementById(id) { return (elements[id] = elements[id] || makeEl(id)); },
    createElement(tag) { return makeEl(tag); },
    querySelectorAll() { return []; },
    addEventListener() {},
  },
  URLSearchParams,
  URL,
  console,
  Set,
  Map,
  RegExp,
  Math,
  Array,
  Object,
  String,
  Boolean,
  Number,
  Date,
  JSON,
};
sandbox.window.document = sandbox.document;
const strippedCode = appCode.replace(/\\nbootstrap\\(\\)\\.catch[\\s\\S]*$/, "\\n");
const ctx = vm.runInNewContext(
  strippedCode + "\\n;({ state, parseMuniFromLocation, buildMuniShareUrl, buildAtlasReportData, renderInspector, initThemeManager, updatePrintDossier })",
  sandbox,
);

assert.equal(ctx.parseMuniFromLocation(), 3303906);
const cleanUrl = ctx.buildMuniShareUrl(3303906);
assert.equal(cleanUrl, "https://vstiago.github.io/atlas-risco-br/#muni=3303906");
assert.ok(!cleanUrl.includes("cep"));

ctx.initThemeManager();
assert.equal(ctx.state.ecoPrefsBound, false);
assert.equal(elements["btn-theme-toggle"].dataset.bound, "1");

let initEcoPrefsCalls = 0;
let capturedDossier = null;
sandbox.window.AtlasEcoBr = {
  initEcoPrefs(opts) {
    initEcoPrefsCalls += 1;
    return { opts };
  },
  populatePrintDossier(payload) {
    capturedDossier = payload;
  },
};
sandbox.window.dispatchEvent({ type: "atlas:ecobr-ready" });
assert.equal(ctx.state.ecoPrefsBound, true);
assert.equal(initEcoPrefsCalls, 1);

ctx.state.cityBundle = {
  profile: {
    code_muni: 3303906,
    name_muni: "Petrópolis",
    uf: "RJ",
    hazard_polygon_count: 12,
    coverage_caveat: "ok",
  },
  exposure: {
    censo_2022_total_population: 278881,
    estimated_population_in_high_risk_polygons: 42000,
    facilities_inside_risk_areas: [],
    facilities_within_250m_buffer: [],
  },
  history: { disaster_events_total: 4, federal_recognitions_count: 3 },
};
ctx.renderInspector();
const outHtml = elements["inspector-content"].innerHTML;
assert.ok(outHtml.includes('id="inspector-share-bar"'));
assert.ok(outHtml.includes('id="btn-download-muni-card"'));
assert.ok(outHtml.includes('id="btn-print-muni-dossier"'));
const rep = ctx.buildAtlasReportData();
assert.ok(rep.plainSummary.includes("199") && rep.plainSummary.includes("193") && rep.plainSummary.includes("192"));
ctx.updatePrintDossier();
assert.ok(capturedDossier && capturedDossier.title.includes("Petrópolis"));
assert.ok(
  capturedDossier.legalNotice.includes("199") &&
    capturedDossier.legalNotice.includes("193") &&
    capturedDossier.legalNotice.includes("192"),
);
console.log(JSON.stringify({ ok: true }));
"""
        vm_proc = subprocess.run(
            [node_bin, "-e", vm_harness, str(static_dir / "app.js")],
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(vm_proc.stdout)["ok"] is True


def test_eco_wbs_4_3_gis_self_host_export_and_sha256_gate(
    engine: AtlasEngine,
    pilot_data_dir: Path,
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    import hashlib

    import pytest
    from ecobr_kit.audit import WebAuditConfig, audit_web_dir

    import atlas_risco.web.exporter as exporter_mod

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)

    # 1. Default export preserves unpkg CDN for backwards compatibility & wheel size constraints
    out_default = tmp_path / "site_default"
    res_default = export_static_site(engine, out_dir=out_default, refresh_live=False)
    assert res_default["vendored_gis_files"] == []
    default_html = (out_default / "index.html").read_text(encoding="utf-8")
    assert exporter_mod.VENDORED_GIS_FILES["pmtiles.js"][0] in default_html

    # 2. Tampered / mismatched files fail atomically without leaving partial staged files
    gis_dir = tmp_path / "vendor_gis"
    gis_dir.mkdir(parents=True, exist_ok=True)
    fixtures = {
        "maplibre-gl.css": b"/* maplibre-gl mock css */\n.maplibregl-map{}\n",
        "maplibre-gl.js": b"// maplibre-gl mock js\nwindow.maplibregl = {};\n",
        "pmtiles.js": b"// pmtiles mock js\nwindow.pmtiles = {};\n",
    }
    for fname, content in fixtures.items():
        (gis_dir / fname).write_bytes(content)

    patched_partial_bad = dict(exporter_mod.VENDORED_GIS_FILES)
    patched_partial_bad["maplibre-gl.css"] = (
        patched_partial_bad["maplibre-gl.css"][0],
        hashlib.sha256(fixtures["maplibre-gl.css"]).hexdigest(),
    )
    with mp.context() as partial_mp:
        partial_mp.setattr(exporter_mod, "VENDORED_GIS_FILES", patched_partial_bad)
        out_bad = tmp_path / "site_bad"
        with pytest.raises(ValueError, match="SHA-256 inválido"):
            export_static_site(engine, out_dir=out_bad, refresh_live=False, vendor_gis_dir=gis_dir)
        assert not (out_bad / "vendor" / "gis").exists()

    runner = CliRunner()
    cli_fail = runner.invoke(
        cli_main,
        [
            "--data-dir",
            str(pilot_data_dir),
            "export-web",
            "--out-dir",
            str(tmp_path / "site_cli_bad"),
            "--vendor-gis-dir",
            str(gis_dir),
        ],
    )
    assert cli_fail.exit_code != 0

    # Missing GIS file raises FileNotFoundError & fails CLI cleanly
    missing_gis_dir = tmp_path / "vendor_gis_missing"
    missing_gis_dir.mkdir(parents=True, exist_ok=True)
    (missing_gis_dir / "maplibre-gl.css").write_bytes(fixtures["maplibre-gl.css"])
    (missing_gis_dir / "maplibre-gl.js").write_bytes(fixtures["maplibre-gl.js"])
    with pytest.raises(FileNotFoundError, match="pmtiles.js"):
        export_static_site(engine, out_dir=tmp_path / "site_missing", vendor_gis_dir=missing_gis_dir)
    cli_missing = runner.invoke(
        cli_main,
        [
            "--data-dir",
            str(pilot_data_dir),
            "export-web",
            "--out-dir",
            str(tmp_path / "site_cli_missing"),
            "--vendor-gis-dir",
            str(missing_gis_dir),
        ],
    )
    assert cli_missing.exit_code != 0

    # 3. Real workflow pages.yml & ADR-001 must pin all 3 real SHA-256 digests + --vendor-gis-dir
    repo_root = Path(__file__).resolve().parents[1]
    adr_path = repo_root / "docs" / "ADR-001-gis-self-hosting.md"
    assert adr_path.is_file()
    pages_yml = (repo_root / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "--vendor-gis-dir" in pages_yml
    for _fname, (_url, real_sha) in exporter_mod.VENDORED_GIS_FILES.items():
        assert real_sha in pages_yml

    # 4. With valid SHA-256 digests, exporter & CLI self-host GIS files, keep ecobr assets, and pass strict CSP audit
    patched_manifest = {
        fname: (cdn_url, hashlib.sha256(fixtures[fname]).hexdigest())
        for fname, (cdn_url, _sha) in exporter_mod.VENDORED_GIS_FILES.items()
    }
    mp.setattr(exporter_mod, "VENDORED_GIS_FILES", patched_manifest)

    out_ok = tmp_path / "site_ok"
    res_ok = export_static_site(engine, out_dir=out_ok, refresh_live=False, vendor_gis_dir=gis_dir)
    assert res_ok["vendored_gis_files"] == ["maplibre-gl.css", "maplibre-gl.js", "pmtiles.js"]
    for fname, content in fixtures.items():
        staged = out_ok / "vendor" / "gis" / fname
        assert staged.is_file()
        assert staged.read_bytes() == content
    assert (out_ok / "vendor" / "ecobr" / "tokens.css").is_file()

    ok_html = (out_ok / "index.html").read_text(encoding="utf-8")
    assert "unpkg.com" not in ok_html
    assert "./vendor/gis/maplibre-gl.css" in ok_html
    assert "./vendor/gis/maplibre-gl.js" in ok_html
    assert "./vendor/gis/pmtiles.js" in ok_html
    assert "https://cdn.jsdelivr.net" in ok_html
    assert "  ;" not in ok_html and " ;" not in ok_html
    assert "style-src 'self' 'unsafe-inline';" in ok_html

    audit_errors = [
        issue
        for issue in audit_web_dir(
            WebAuditConfig(
                web_dir=out_ok,
                check_manifest=True,
                check_sw=False,
                allow_unsafe_inline_scripts=False,
                require_csp=True,
                allowed_hosts=(
                    "cdn.jsdelivr.net",
                    "tiles.openfreemap.org",
                    "tile.openstreetmap.org",
                ),
            )
        )
        if issue.level == "error"
    ]
    assert audit_errors == []

    # Happy path via Click CLI (`risco export-web --vendor-gis-dir ...`)
    out_cli_ok = tmp_path / "site_cli_ok"
    cli_ok = runner.invoke(
        cli_main,
        [
            "--data-dir",
            str(pilot_data_dir),
            "export-web",
            "--out-dir",
            str(out_cli_ok),
            "--vendor-gis-dir",
            str(gis_dir),
        ],
    )
    assert cli_ok.exit_code == 0, cli_ok.output
    cli_payload = json.loads(cli_ok.output)
    assert cli_payload["vendored_gis_files"] == ["maplibre-gl.css", "maplibre-gl.js", "pmtiles.js"]
    assert "unpkg.com" not in (out_cli_ok / "index.html").read_text(encoding="utf-8")


