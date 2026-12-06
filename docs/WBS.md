# `atlas-risco-br` — Work Breakdown Structure (WBS)

> **Thesis:** *Compile messy Brazilian geospatial/hazard data once into GeoParquet 1.1 → query deterministically, cheaply, and offline via DuckDB, Python SDK, CLI, MCP v2, and interactive Web Map.*

---

## Pilot Cohort (`v0.1.0`)

| IBGE Code | Municipality / UF | Primary Risk Archetypes Covered |
|---|---|---|
| `4314902` | **Porto Alegre / RS** | Fluvial/urban floods, ANA 2025 RS Flood Risk, S2iD 2024 Calamidade, dense CNES/INEP facilities |
| `3303906` | **Petrópolis / RJ** | Steep-slope landslides, dense BATER + SGB R3/R4, active CEMADEN alerts |
| `3550704` | **São Sebastião / SP** | Coastal Serra do Mar flash floods & debris flows (*corrida de massa / enxurrada*) |
| `2611606` | **Recife / PE** | Urban hillside landslides + coastal/lowland floods |
| `2704302` | **Maceió / AL** | Geological evaporite subsidence/collapse (Pinheiro/Mutange/Bebedouro/Bom Parto R4) + floods/hillsides |
| `3109006` | **Brumadinho / MG** | ANM mining dam-breach inundation polygons (`Manchas_Inundação_das_Barragens` ZAS/ZSS) + SNISB high-DPA dams |

---

## Release 1: `v0.1.0` — 6-City Pilot Engine, CLI, MCP v2 & Live Rain Map

### WBS 1.0 — Foundation, Packaging & CI/CD Split
- **GitHub Issue:** `#1` (`wbs:foundation`)
- **Deliverables:**
  - `LICENSE` (MIT), `README.md`, `.gitignore`, `docs/WBS.md`
  - Lean `pyproject.toml` (`requires-python = ">=3.12"`, core deps: `duckdb>=2.0.1`, `pydantic>=2.12.0`, `mcp>=2.3.0,<3.0.0`, `click>=8.1.0`)
  - Optional extras: `[geocode]` (`geocodebr>=0.2.0`), `[etl]` (`openpyxl`, `h3`), `[dev]` (`pytest`, `pytest-asyncio`, `ruff`, `httpx`)
  - `.github/workflows/ci.yml` (offline `ruff` + `pytest`, zero `.gov.br` calls)
  - `.github/workflows/etl-snapshot.yml` (weekly cron + `workflow_dispatch` ETL compiler)
  - `.github/workflows/pages.yml` (static web map build & GitHub Pages deployment)
- **Acceptance Criteria:** `uv sync --all-extras` succeeds cleanly; core wheel installs with zero heavy GIS C-libraries (`geopandas`/`gdal`/`libspatialite`).

### WBS 2.0 — Domain Contracts, Taxonomy & Life-Safety Guardrails
- **GitHub Issue:** `#2` (`wbs:foundation`)
- **Deliverables:**
  - `src/atlas_risco/constants.py`: 6-city pilot metadata, COBRADE-to-`HazardCategory` normalization (mapping subsidence/colapso to `erosion_subsidence`), rain-watch thresholds, official emergency numbers (`199`, `193`, `192`).
  - `src/atlas_risco/safety.py`: Mandatory `SafetyNotice` builder and CLI/Markdown safety banners pointing to Defesa Civil (`199`), Bombeiros (`193`), SAMU (`192`), and *Defesa Civil Alerta* (Cell Broadcast).
  - `src/atlas_risco/models.py`: Strict Pydantic v2 input/output models (`CheckLocationRiskInput/Output`, `MunicipalityRiskProfile`, `DisasterHistoryOutput`, `CriticalExposureOutput`, `ActiveAlertsOutput`, `DatasetStatusOutput`, `DataProvenance`).
  - `src/atlas_risco/http_client.py`: Resilient HTTP/SSL client with browser `User-Agent`, retries, and bundled `SectigoPublicServerAuthenticationCAOVR36` intermediate CA PEM for strict TLS verification against `geo.anm.gov.br`.
- **Acceptance Criteria:** Every public response model embeds `SafetyNotice` and explicit `DataProvenance` distinguishing static structural layers from live feeds.

### WBS 3.0 — Multi-Source Primary ETL Compiler (`data/pilot/` GeoParquet 1.1)
- **GitHub Issue:** `#3` (`wbs:etl`)
- **Deliverables:**
  - `src/atlas_risco/etl/build_pilot.py` compiling real primary sources into `data/pilot/`:
    1. `municipalities_br.parquet` (5,570 municipalities from `ipea/geobr_prep_data` v2.0.0 with `is_pilot`, `has_sgb_mapping`, `has_bater_mapping`, centroids, Censo 2022 totals)
    2. `hazard_polygons_pilot.parquet` (SGB `risco_geologico` R3/R4 + SGB high-susceptibility + IBGE/CEMADEN BATER + ANA `250 m` flood-reach corridors in `EPSG:5880` + ANM mining dam-breach ZAS/ZSS polygons, enriched with deduplicated Censo 2022 areal-weighted exposed population & households)
    3. `dams_pilot.parquet` (ANA SNISB + ANM SIGBM dams within 25 km of pilot municipalities)
    4. `critical_facilities_pilot.parquet` (CNES `healthfacilities_202604` + INEP `schools_2025` pre-tagged with intersecting hazards and `EPSG:5880` metric distances)
    5. `cep_centroids_pilot.parquet` (CNEFE 2022 8-digit CEP centroids, spread radius, and `is_general_cep` flag)
    6. `s2id_history_br.parquet` (1991–2025 MIDR/CEPED Atlas Digital consolidated CSV across all 5,570 municipalities)
    7. `manifest.json` (SHA-256 checksums, row counts, CRS, GeoParquet 1.1 validation, source timestamps)
- **Acceptance Criteria:** All spatial files are valid GeoParquet 1.1 (`OGC:CRS84`, `bbox` struct, Hilbert-sorted, ZSTD compressed), total `data/pilot/` < 50 MB, zero fabricated polygons.

### WBS 4.0 — Deterministic Offline DuckDB Engine & Zero-PII Local Geocoder
- **GitHub Issue:** `#4` (`wbs:engine`)
- **Deliverables:**
  - `src/atlas_risco/geocoder.py`: Two-tier offline resolver (built-in `cep_centroids_pilot.parquet` with `street_cep` 150 m uncertainty buffer & `general_municipality_cep` guard + optional `geocodebr` street+number adapter).
  - `src/atlas_risco/engine.py`: Read-only DuckDB `spatial` query engine using `bbox` struct pushdown predicates and `EPSG:5880` (`always_xy := true`) metric buffers/distances, plus municipality coverage caveats (`has_sgb_mapping` / `has_bater_mapping`).
- **Acceptance Criteria:** Sub-50 ms deterministic offline queries across all 6 pilot cities; zero outbound network calls during offline mode.

### WBS 5.0 — Dynamic Layer B: Live Alerts & Measured/Predicted Rainfall Engine
- **GitHub Issue:** `#5` (`wbs:live-rain`)
- **Deliverables:**
  - `src/atlas_risco/live/cache.py`: Local JSON TTL cache (`~/.cache/atlas-risco-br/live/`) with graceful offline fallback (`cached_fallback` / `unavailable_offline`).
  - `src/atlas_risco/live/inmet.py`: `apiprevmet3.inmet.gov.br/avisos/ativos` parser (GeoJSON polygons + IBGE `geocodes`).
  - `src/atlas_risco/live/cemaden.py`: `painelalertas.cemaden.gov.br/wsAlertas2` + `resources.cemaden.gov.br/dados/311_24.json` parser with strict `<6h` `atualizado` staleness detection.
  - `src/atlas_risco/live/inpe.py`: `dataserver-coids.inpe.br` daily `focos_diario_br_YYYYMMDD.csv` hotspot fetcher.
  - `src/atlas_risco/live/rain_forecast.py`: Open-Meteo hourly past-72h + next-72h quantitative rainfall (`mm`) queried strictly by **municipality centroid** (zero-PII/LGPD invariant).
  - `src/atlas_risco/live/activation.py`: 3-state `DynamicActivationState` classifier (`baseline_structural`, `pluviometric_watch`, `official_alert_active`) that keeps non-pluvial hazards (`erosion_subsidence`, `dam_breach_zas`) immune from synthetic rain triggers.
- **Acceptance Criteria:** Offline fallback succeeds cleanly without exceptions; CEMADEN staleness guard triggers on >6h old feeds; user coordinates/CEP never leave the device.

### WBS 6.0 — Click CLI (`risco`) & Stateless MCP v2 Server (`atlas-risco-mcp`)
- **GitHub Issue:** `#6` (`wbs:cli-mcp`)
- **Deliverables:**
  - `src/atlas_risco/cli.py`: `risco` CLI with `check`, `municipio`, `historico`, `exposicao`, `alertas`, `status`, `mapa`, `export-web` (`--json` + formatted terminal output with life-safety banner).
  - `src/atlas_risco/mcp_server.py`: `from mcp.server import MCPServer` exposing 6 strictly read-only tools (`check_location_risk`, `get_municipality_risk_profile`, `list_disaster_history`, `get_critical_exposure`, `get_active_alerts`, `get_dataset_status`) with `ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)`.
- **Acceptance Criteria:** Verified end-to-end via `mcp.Client` and `click.testing.CliRunner`.

### WBS 7.0 — Interactive Web Browser Map (`risco mapa` & `risco export-web`)
- **GitHub Issue:** `#7` (`wbs:web-map`)
- **Deliverables:**
  - `src/atlas_risco/web/server.py`: Starlette + Uvicorn local server (`/`, `/api/bootstrap`, `/api/city/{code_muni}`, `/api/check`, `/api/live/{code_muni}`) using packages already bundled by `mcp`.
  - `src/atlas_risco/web/exporter.py`: `risco export-web` static site generator (HTML/CSS/JS + GeoJSON + live/fallback JSON) ready for GitHub Pages.
  - `src/atlas_risco/web/static/{index.html,styles.css,app.js}`: MapLibre GL JS explorer with 6-city switcher, local CEP/lat-lon search, 3-state polygon styling, live rain gauge + INMET overlays, rain-simulation slider (`MODO SIMULAÇÃO`), critical facility & S2iD inspector drawer, and persistent `199 / 193 / 192` footer.
- **Acceptance Criteria:** Dual-mode JS works both against `risco mapa` API and exported static files; live browser QA passes with zero console errors.

### WBS 8.0 — QA, LGPD Privacy Audit, Live Browser Verification & Release
- **GitHub Issue:** `#8` (`wbs:qa`)
- **Deliverables:**
  - Full `pytest` suite (`test_geometry_and_crs.py`, `test_engine_pilot.py`, `test_geocoder_privacy.py`, `test_live_and_rain.py`, `test_mcp_v2.py`, `test_web_and_cli.py`)
  - Clean `ruff check src tests`
  - Live browser verification of all 6 pilot cities + CEP lookup + rain simulation slider
  - Pushed repository, closed `#1`–`#8`, open `#9`–`#11` in `v0.2.0` milestone.

---

## Release 2: `v0.2.0` — Nationwide Expansion & Automated Releases (Roadmap)

### WBS 9.0 — Nationwide 27-UF Partitioned GeoParquet Build & Scheduled GitHub Releases
- **GitHub Issue:** `#9` (`roadmap:v0.2`, `wbs:etl`)
- **Scope:** Compile per-UF GeoParquet packs (`uf=AC`..`uf=TO`) for all 5,570 municipalities, publish immutable `data-vYYYY.MM.DD` GitHub Release assets, and add `risco data pull --uf XX` / `risco data verify`.

### WBS 10.0 — PMTiles Vector Tile Pyramid & DuckDB-Wasm Browser Mode
- **GitHub Issue:** `#10` (`roadmap:v0.2`, `wbs:web-map`)
- **Scope:** Generate national Tippecanoe/PMTiles vector layers for sub-second nationwide map rendering and optional zero-backend DuckDB-Wasm queries in static GitHub Pages.

### WBS 11.0 — AdaptaBrasil MCTI Climate Projections & DOU Current-Year S2iD Portarias
- **GitHub Issue:** `#11` (`roadmap:v0.2`, `wbs:etl`)
- **Scope:** Integrate AdaptaBrasil MCTI municipal geo-hydrological projection indices (2030/2050 scenarios) and parse *Diário Oficial da União* (`in.gov.br`) SEDEC/MIDR recognition *Portarias* to bridge the current-year `s2id.mi.gov.br` geo-block gap.
