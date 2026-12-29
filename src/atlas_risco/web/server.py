"""Lightweight Starlette + Uvicorn local server for the MapLibre interactive explorer."""

from __future__ import annotations

import mimetypes
import re
from collections.abc import Iterator
from importlib import resources
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from atlas_risco.constants import is_offline_mode
from atlas_risco.engine import AtlasEngine

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _static_dir() -> Path:
    return Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))


def _iter_file_range(
    file_path: Path, start: int, length: int, chunk_size: int = 65536
) -> Iterator[bytes]:
    with file_path.open("rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _serve_range_file(request: Request, file_path: Path, media_type: str) -> Response:
    total = file_path.stat().st_size
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=300",
    }
    range_header = request.headers.get("range")
    if range_header:
        match = _RANGE_RE.match(range_header.strip())
        if not match or (not match.group(1) and not match.group(2)):
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
            )
        start_raw, end_raw = match.group(1), match.group(2)
        if not start_raw:
            suffix = int(end_raw)
            if suffix <= 0 or total == 0:
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
                )
            start = max(0, total - suffix)
            end = total - 1
        else:
            start = int(start_raw)
            end = int(end_raw) if end_raw else total - 1
            if start >= total or start > end:
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
                )
            end = min(end, total - 1)

        length = end - start + 1
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Content-Length": str(length),
        }
        if request.method == "HEAD":
            return Response(status_code=206, media_type=media_type, headers=headers)
        return StreamingResponse(
            _iter_file_range(file_path, start, length),
            status_code=206,
            media_type=media_type,
            headers=headers,
        )

    headers = {**base_headers, "Content-Length": str(total)}
    if request.method == "HEAD":
        return Response(status_code=200, media_type=media_type, headers=headers)
    return StreamingResponse(
        _iter_file_range(file_path, 0, total),
        status_code=200,
        media_type=media_type,
        headers=headers,
    )


def create_app(engine: AtlasEngine) -> Starlette:
    static_path = _static_dir()

    async def index(_request: Request) -> FileResponse:
        return FileResponse(static_path / "index.html")

    async def not_found_page(_request: Request) -> FileResponse:
        return FileResponse(static_path / "404.html")

    async def favicon(_request: Request) -> FileResponse:
        return FileResponse(static_path / "favicon.ico", media_type="image/x-icon")

    async def llms_txt(_request: Request) -> FileResponse:
        return FileResponse(static_path / "llms.txt", media_type="text/plain; charset=utf-8")

    async def manifest_webmanifest(_request: Request) -> FileResponse:
        return FileResponse(
            static_path / "manifest.webmanifest",
            media_type="application/manifest+json",
        )

    async def og_image(_request: Request) -> FileResponse:
        return FileResponse(static_path / "og-image.png", media_type="image/png")

    async def sitemap_xml(_request: Request) -> Response:
        from atlas_risco.web.exporter import build_sitemap_xml

        return Response(content=build_sitemap_xml(), media_type="application/xml")

    def api_bootstrap(_request: Request) -> JSONResponse:
        return JSONResponse(engine.get_web_bootstrap())

    def api_municipalities(request: Request) -> JSONResponse:
        q = request.query_params.get("q", "")
        try:
            limit = max(1, min(50, int(request.query_params.get("limit", "15"))))
        except ValueError:
            limit = 15
        return JSONResponse({"results": engine.search_municipalities(q, limit=limit)})

    def api_city(request: Request) -> JSONResponse:
        code_muni = int(request.path_params["code_muni"])
        try:
            bundle = engine.get_city_web_bundle(code_muni)
            return JSONResponse(bundle)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)

    def api_live(request: Request) -> JSONResponse:
        code_muni = int(request.path_params["code_muni"])
        offline = is_offline_mode(request.query_params.get("offline") == "1")
        try:
            bundle = engine.get_city_live_web_bundle(code_muni, offline=offline)
            return JSONResponse(bundle)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    def api_live_national(request: Request) -> JSONResponse:
        from atlas_risco.live.national_snapshot import build_national_live_snapshot

        offline = is_offline_mode(request.query_params.get("offline") == "1")
        try:
            return JSONResponse(build_national_live_snapshot(offline=offline))
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    def api_check(request: Request) -> JSONResponse:
        qp = request.query_params
        lat = float(qp["lat"]) if qp.get("lat") else None
        lon = float(qp["lon"]) if qp.get("lon") else None
        cep = qp.get("cep") or None
        sim_rain = float(qp["sim_rain_mm"]) if qp.get("sim_rain_mm") else None
        include_live = qp.get("live") != "0"
        offline = is_offline_mode(qp.get("offline") == "1")
        try:
            res = engine.check_location_risk(
                lat=lat,
                lon=lon,
                cep=cep,
                include_live_alerts=include_live,
                offline=offline,
                simulated_rain_24h_mm=sim_rain,
            )
            return JSONResponse(res.model_dump(mode="json"))
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    def api_pmtiles(request: Request) -> Response:
        pack_dir = engine._web_pack_dir()
        if pack_dir is None:
            return JSONResponse({"error": "PMTiles pack not compiled"}, status_code=404)
        pm_path = pack_dir / "atlas_risco_br.pmtiles"
        if not pm_path.is_file():
            return JSONResponse({"error": "PMTiles file missing"}, status_code=404)
        return _serve_range_file(request, pm_path, "application/vnd.pmtiles")

    def api_data_file(request: Request) -> Response:
        pack_dir = engine._web_pack_dir()
        if pack_dir is None:
            return JSONResponse({"error": "Web pack directory not configured"}, status_code=404)
        rel = str(request.path_params["filename"]).lstrip("/")
        root = pack_dir.resolve()
        target = (root / rel).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return JSONResponse({"error": "Asset not found"}, status_code=404)
        mime, _ = mimetypes.guess_type(target.name)
        return _serve_range_file(request, target, mime or "application/octet-stream")

    routes = [
        Route("/", index),
        Route("/404.html", not_found_page),
        Route("/favicon.ico", favicon),
        Route("/llms.txt", llms_txt),
        Route("/manifest.webmanifest", manifest_webmanifest),
        Route("/og-image.png", og_image),
        Route("/sitemap.xml", sitemap_xml),
        Route("/api/bootstrap", api_bootstrap),
        Route("/api/municipalities", api_municipalities),
        Route("/api/city/{code_muni:int}", api_city),
        Route("/api/live/{code_muni:int}", api_live),
        Route("/api/live-national", api_live_national),
        Route("/api/check", api_check),
        Route("/api/pmtiles", api_pmtiles, methods=["GET", "HEAD"]),
        Route("/data/{filename:path}", api_data_file, methods=["GET", "HEAD"]),
        Mount("/static", StaticFiles(directory=str(static_path)), name="static"),
    ]
    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["GET", "HEAD", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["Accept-Ranges", "Content-Range", "Content-Length", "ETag"],
        )
    ]

    async def not_found_handler(request: Request, exc: Exception) -> Response:
        if request.url.path.startswith(("/api/", "/data/")):
            return JSONResponse({"error": "Not found"}, status_code=404)
        nf_path = static_path / "404.html"
        if nf_path.is_file():
            return FileResponse(nf_path, media_type="text/html", status_code=404)
        return Response("Not found", status_code=404, media_type="text/plain")

    return Starlette(
        routes=routes,
        middleware=middleware,
        exception_handlers={404: not_found_handler},
    )


def run_server(engine: AtlasEngine, *, host: str = "127.0.0.1", port: int = 8765) -> None:
    app = create_app(engine)
    uvicorn.run(app, host=host, port=port, log_level="warning")
