"""Static web bundle exporter (`risco export-web`) for GitHub Pages / Cloudflare Pages."""

from __future__ import annotations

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
        "live_national_summary": national_live.get("summary"),
        "snapshot_tag": engine.snapshot_tag,
    }
