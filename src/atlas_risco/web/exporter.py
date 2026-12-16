"""Static web bundle exporter (`risco export-web`) for GitHub Pages / Cloudflare Pages."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

from atlas_risco.constants import PILOT_MUNICIPALITIES
from atlas_risco.engine import AtlasEngine

SITE_URL = "https://vstiago.github.io/atlas-risco-br/"
_STATIC_ATTR_RE = re.compile(r'(["\'])/static/')
_CSP_UNPKG_RE = re.compile(r"\s+https://unpkg\.com(?=[;\s\"'])")

VENDORED_GIS_FILES: dict[str, tuple[str, str]] = {
    "maplibre-gl.css": (
        "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css",
        "576b085fdd9487a65a19215328c1e086c07ce5bf6da09b666b3806d3d008dae9",
    ),
    "maplibre-gl.js": (
        "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js",
        "be9633c4d870e26fb37f1cfe5c5a77181667114003ea16207ac7850d8da8add1",
    ),
    "pmtiles.js": (
        "https://unpkg.com/pmtiles@3.2.0/dist/pmtiles.js",
        "367c19f8936d1d6c1b1820b0dee053f793fc29277655c3e471f5ed4d37b5f045",
    ),
}


def _stage_vendored_gis(
    vendor_gis_dir: Path,
    out_dir: Path,
    *,
    verify_hashes: bool = True,
) -> list[str]:
    if not vendor_gis_dir.is_dir():
        raise FileNotFoundError(f"Diretório de assets GIS não encontrado: {vendor_gis_dir}")
    required_entries = sorted(VENDORED_GIS_FILES.items())
    for fname, _info in required_entries:
        src_fp = vendor_gis_dir / fname
        if not src_fp.is_file():
            raise FileNotFoundError(f"Asset GIS obrigatório ausente em {vendor_gis_dir}: {fname}")

    payloads: list[tuple[str, bytes]] = []
    for fname, (_cdn_url, expected_sha) in required_entries:
        data = (vendor_gis_dir / fname).read_bytes()
        if verify_hashes:
            actual_sha = hashlib.sha256(data).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(
                    f"SHA-256 inválido para {fname}: obtido {actual_sha}, esperado {expected_sha}."
                )
        payloads.append((fname, data))

    gis_out = out_dir / "vendor" / "gis"
    gis_out.mkdir(parents=True, exist_ok=True)
    for fname, data in payloads:
        (gis_out / fname).write_bytes(data)
    return [fname for fname, _ in payloads]


def _rewrite_index_for_vendored_gis(html: str) -> str:
    rewritten = html
    for fname, (cdn_url, _sha) in VENDORED_GIS_FILES.items():
        if cdn_url not in rewritten:
            raise ValueError(f"Referência esperada ausente em index.html: {cdn_url}")
        rewritten = rewritten.replace(cdn_url, f"./vendor/gis/{fname}")
    rewritten = _CSP_UNPKG_RE.sub("", rewritten)
    if "unpkg.com" in rewritten:
        raise ValueError("Referência residual a unpkg.com detectada após reescrita de index.html.")
    return rewritten


def build_sitemap_xml(site_url: str = SITE_URL, lastmod: str | None = None) -> str:
    """Build standard XML sitemap listing the canonical Atlas Risco BR site URL."""
    date_str = lastmod or datetime.now(UTC).date().isoformat()
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url>\n"
        f"    <loc>{site_url}</loc>\n"
        f"    <lastmod>{date_str}</lastmod>\n"
        "    <changefreq>weekly</changefreq>\n"
        "    <priority>1.0</priority>\n"
        "  </url>\n"
        "</urlset>\n"
    )


def export_static_site(
    engine: AtlasEngine,
    *,
    out_dir: Path,
    refresh_live: bool = False,
    city_codes: list[int] | None = None,
    web_pack_dir: Path | None = None,
    vendor_gis_dir: Path | None = None,
    verify_gis_hashes: bool = True,
) -> dict[str, Any]:
    """Export standalone static HTML/CSS/JS + PMTiles/Parquet pack & per-city GeoJSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data_out = out_dir / "data"
    data_out.mkdir(parents=True, exist_ok=True)

    # Ensure GitHub Pages serves static assets verbatim without Jekyll filtering
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    static_src = Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))
    for fname in (
        "index.html",
        "404.html",
        "styles.css",
        "app.js",
        "ecobr-bridge.js",
        "duckdb_client.js",
        "llms.txt",
        "manifest.webmanifest",
    ):
        src_file = static_src / fname
        if not src_file.exists():
            continue
        content = src_file.read_text(encoding="utf-8")
        if fname == "index.html":
            # Rewrite all /static/... references to relative ./... paths for static hosting
            content = _STATIC_ATTR_RE.sub(r"\1./", content)
        elif fname == "404.html":
            # GitHub Pages serves 404.html at arbitrary nested paths under /atlas-risco-br/
            content = _STATIC_ATTR_RE.sub(r"\1/atlas-risco-br/", content)
            content = content.replace(
                'class="btn-home" href="/"',
                'class="btn-home" href="/atlas-risco-br/"',
            )
        (out_dir / fname).write_text(content, encoding="utf-8")

    for bin_fname in ("og-image.png", "favicon.ico"):
        src_bin = static_src / bin_fname
        if src_bin.exists():
            shutil.copy2(src_bin, out_dir / bin_fname)

    for sub_dir_name in ("icons", "vendor"):
        sub_src = static_src / sub_dir_name
        if sub_src.is_dir():
            sub_out = out_dir / sub_dir_name
            if sub_out.exists():
                shutil.rmtree(sub_out)
            shutil.copytree(sub_src, sub_out)

    vendored_gis_files: list[str] = []
    if vendor_gis_dir is not None:
        vendored_gis_files = _stage_vendored_gis(
            vendor_gis_dir, out_dir, verify_hashes=verify_gis_hashes
        )
        index_out = out_dir / "index.html"
        if index_out.is_file():
            index_out.write_text(
                _rewrite_index_for_vendored_gis(index_out.read_text(encoding="utf-8")),
                encoding="utf-8",
            )

    (out_dir / "sitemap.xml").write_text(build_sitemap_xml(), encoding="utf-8")

    # Also keep /static/ copy clean
    static_copy = out_dir / "static"
    if static_copy.exists():
        shutil.rmtree(static_copy)

    resolved_pack = engine._web_pack_dir(web_pack_dir)
    copied_pack_files: list[str] = []
    if resolved_pack is not None:
        pack_candidates = (
            "atlas_risco_br.pmtiles",
            "web_manifest.json",
            "muni_index_br.parquet",
            "cep_centroids_br.parquet",
            "s2id_history_br.parquet",
            "dams_br.parquet",
            "facilities_exposed_br.parquet",
            "hazards_mapped_br.parquet",
        )
        for fn in pack_candidates:
            src_fp = resolved_pack / fn
            if src_fp.exists():
                shutil.copy2(src_fp, data_out / fn)
                copied_pack_files.append(fn)

    codes = list(city_codes) if city_codes else list(PILOT_MUNICIPALITIES.keys())
    from atlas_risco.live.national_snapshot import build_national_live_snapshot

    national_live = build_national_live_snapshot(offline=not refresh_live)
    (data_out / "live_national.json").write_text(
        json.dumps(national_live, ensure_ascii=False), encoding="utf-8"
    )

    bootstrap = engine.get_web_bootstrap(
        city_codes=codes,
        web_pack_dir=resolved_pack,
        static_export=True,
        has_live_national=True,
    )
    (data_out / "bootstrap.json").write_text(
        json.dumps(bootstrap, ensure_ascii=False), encoding="utf-8"
    )

    exported_cities: list[int] = []
    for cm in codes:
        city_bundle = engine.get_city_web_bundle(cm)
        (data_out / f"city_{cm}.json").write_text(
            json.dumps(city_bundle, ensure_ascii=False), encoding="utf-8"
        )
        live_bundle = engine.get_city_live_web_bundle(cm, offline=not refresh_live)
        (data_out / f"live_{cm}.json").write_text(
            json.dumps(live_bundle, ensure_ascii=False), encoding="utf-8"
        )
        exported_cities.append(cm)

    return {
        "out_dir": str(out_dir),
        "refresh_live": refresh_live,
        "cities_exported": exported_cities,
        "web_pack_dir": str(resolved_pack) if resolved_pack is not None else None,
        "copied_pack_files": copied_pack_files,
        "vendored_gis_files": vendored_gis_files,
        "live_national_summary": national_live.get("summary"),
        "snapshot_tag": engine.snapshot_tag,
    }
