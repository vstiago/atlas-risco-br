"""Starlette + Uvicorn local server for `risco mapa` (zero extra deps beyond mcp)."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from atlas_risco.constants import is_offline_mode
from atlas_risco.engine import AtlasEngine


def _static_dir() -> Path:
    return Path(str(resources.files("atlas_risco").joinpath("web").joinpath("static")))


def create_app(engine: AtlasEngine) -> Starlette:
    static_path = _static_dir()

    async def index(_request: Request) -> FileResponse:
        return FileResponse(static_path / "index.html")

    def api_bootstrap(_request: Request) -> JSONResponse:
        return JSONResponse(engine.get_web_bootstrap())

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

    routes = [
        Route("/", index),
        Route("/api/bootstrap", api_bootstrap),
        Route("/api/city/{code_muni:int}", api_city),
        Route("/api/live/{code_muni:int}", api_live),
        Route("/api/check", api_check),
        Mount("/static", StaticFiles(directory=str(static_path)), name="static"),
    ]
    return Starlette(routes=routes)


def run_server(engine: AtlasEngine, *, host: str = "127.0.0.1", port: int = 8765) -> None:
    app = create_app(engine)
    uvicorn.run(app, host=host, port=port, log_level="warning")
