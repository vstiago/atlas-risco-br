"""Static web bundle exporter (`risco export-web`) for GitHub Pages / Cloudflare Pages."""

from __future__ import annotations

import json
import shutil
from importlib import resources
from pathlib import Path
from typing import Any

from atlas_risco.constants import PILOT_MUNICIPALITIES
from atlas_risco.engine import AtlasEngine


def export_static_site(
    engine: AtlasEngine,
    *,
    out_dir: Path,
    refresh_live: bool = False,
    city_codes: list[int] | None = None,
) -> dict[str, Any]:
    """Export standalone static HTML/CSS/JS + per-city GeoJSON & live rain JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data_out = out_dir / "data"
    data_out.mkdir(parents=True, exist_ok=True)

    # Ensure GitHub Pages serves static assets verbatim without Jekyll filtering
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    static_src = Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))
    for fname in ("index.html", "styles.css", "app.js"):
        content = (static_src / fname).read_text(encoding="utf-8")
        if fname == "index.html":
            # Rewrite /static/ paths to relative paths for static hosting
            content = content.replace("/static/styles.css", "./styles.css").replace(
                "/static/app.js", "./app.js"
            )
        (out_dir / fname).write_text(content, encoding="utf-8")

    # Also keep /static/ copy clean
    static_copy = out_dir / "static"
    if static_copy.exists():
        shutil.rmtree(static_copy)

    codes = list(city_codes) if city_codes else list(PILOT_MUNICIPALITIES.keys())
    bootstrap = engine.get_web_bootstrap(city_codes=codes)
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
        "snapshot_tag": engine.snapshot_tag,
    }
