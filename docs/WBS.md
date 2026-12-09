# `atlas-risco-br` — Hierarchical Work Breakdown Structure (WBS)

> **Thesis:** *Compile messy Brazilian geospatial and disaster data once into GeoParquet 1.1 → query deterministically, cheaply, and offline via DuckDB, Python SDK, CLI, MCP v2, and interactive Web Map.*

---

## Architecture Tree (`0.0 atlas-risco-br`)

```mermaid
flowchart TD
    W0["0.0 atlas-risco-br"]
    R1["Release v0.1.0: 6-City Pilot & Live Rain Map (Done)"]
    R2["Release v0.2.0: Nationwide 27-UF & Static Scale (Done)"]

    W0 --> R1
    W0 --> R2

    R1 --> W1["1.0 Foundation, Packaging & CI/CD (#1 Done)"]
    R1 --> W2["2.0 Contracts, Taxonomy & Life-Safety (#2 Done)"]
    R1 --> W3["3.0 Primary Pilot ETL Compiler (#3 Done)"]
    R1 --> W4["4.0 Offline DuckDB Engine & Zero-PII Geocoder (#4 Done)"]
    R1 --> W5["5.0 Live Layer B: Alerts & Rain Trigger (#5 Done)"]
    R1 --> W6["6.0 Click CLI & Stateless MCP v2 (#6 Done)"]
    R1 --> W7["7.0 Interactive Web Map & Static Export (#7 Done)"]
    R1 --> W8["8.0 QA, Privacy Audit & v0.1.0 Release (#8 Done)"]

    R2 --> W9["9.0 27-UF State Pipeline & Snapshots (#9 Done)"]
    R2 --> W10["10.0 PMTiles & DuckDB-Wasm Browser (#10 Done)"]
    R2 --> W11["11.0 AdaptaBrasil 2030/2050 & DOU Portarias (#11 Done)"]

    W9 --> W91["9.1 Single-UF Vectorized ETL (build_uf.py)"]
    W9 --> W92["9.2 SHA-256 Packager & Release Pull (snapshots.py)"]
    W9 --> W93["9.3 Partition-Aware AtlasEngine & Multi-UF CEP"]
    W9 --> W94["9.4 CLI 'risco dados' Subcommands"]
    W9 --> W95["9.5 27-UF Matrix Actions & Release Publisher"]
    W9 --> W96["9.6 Scheduled Full 27-UF Release Publish"]
```

---

## Status Legend
- `[x]` Completed & verified
- `[~]` In progress in current `v0.2.0` foundation sprint
- `[ ]` Planned backlog

---

## Release 1: `v0.1.0` — 6-City Pilot Engine, CLI, MCP v2 & Live Rain Map (Completed)

> **Pilot Cohort (6 Risk Archetypes):** `4314902` Porto Alegre/RS (fluvial/urban floods), `3303906` Petrópolis/RJ (steep-slope landslides + CEMADEN), `3550704` São Sebastião/SP (Serra do Mar debris flows/flash floods), `2611606` Recife/PE (urban hillsides + lowland floods), `2704302` Maceió/AL (evaporite subsidence R4 + hillsides), `3109006` Brumadinho/MG (ANM mining dam-breach ZAS/ZSS + SNISB high-DPA dams).

- `[x]` **1.0 Foundation, Packaging & CI/CD Split** *(GitHub Issue `#1`)*
  - `[x]` **1.1 Lean Python `>=3.12` Packaging (`pyproject.toml`, `uv.lock`)**
    - `[x]` `1.1.1` Restrict core runtime dependencies to `duckdb>=2.0.1`, `pydantic>=2.12.0`, `mcp>=2.3.0,<3.0.0`, `click>=8.1.0` (zero heavy GDAL/GeoPandas wheels).
    - `[x]` `1.1.2` Configure optional extras `[geocode]` (`geocodebr>=0.2.0`), `[etl]` (`openpyxl`, `h3`, `pyarrow`), and `[dev]` (`pytest`, `pytest-asyncio`, `ruff`, `httpx`).
    - `[x]` `1.1.3` Register CLI console scripts `risco = "atlas_risco.cli:main"` and `atlas-risco-mcp = "atlas_risco.mcp_server:main"`.
  - `[x]` **1.2 Repository Governance & Documentation**
    - `[x]` `1.2.1` Add MIT `LICENSE`, architecture `README.md`, and `.gitignore` tracking curated `data/pilot/*.parquet` while excluding local caches.
    - `[x]` `1.2.2` Maintain hierarchical WBS tree (`docs/WBS.md`) mapped 1:1 to GitHub Milestones and Issues.
  - `[x]` **1.3 Decoupled GitHub Actions Workflows**
    - `[x]` `1.3.1` `.github/workflows/ci.yml`: deterministic offline `ruff` + `pytest` gate on every push/PR (`ATLAS_RISCO_OFFLINE=1`).
    - `[x]` `1.3.2` `.github/workflows/etl-snapshot.yml`: isolated weekly/manual GeoParquet compiler separated from core CI.
    - `[x]` `1.3.3` `.github/workflows/pages.yml`: scheduled 30-min static live-rain exporter & GitHub Pages deployment (with `configure-pages@v5`).

- `[x]` **2.0 Domain Contracts, COBRADE Taxonomy & Life-Safety Guardrails** *(GitHub Issue `#2`)*
  - `[x]` **2.1 Risk Taxonomy & Thresholds (`src/atlas_risco/constants.py`)**
    - `[x]` `2.1.1` Map COBRADE codes & SGB/BATER/S2iD typology strings via `classify_hazard_category()` (including `erosion_subsidence` and `dam_breach_zas`).
    - `[x]` `2.1.2` Define pluvial vs non-pluvial hazard sets (`PLUVIAL_HAZARDS`, `NON_PLUVIAL_HAZARDS`) and 3h/24h/72h rain watch thresholds.
  - `[x]` **2.2 Mandatory Life-Safety Notices (`src/atlas_risco/safety.py`)**
    - `[x]` `2.2.1` Build structured `SafetyNotice` pointing to **Defesa Civil (`199`)**, **Bombeiros (`193`)**, **SAMU (`192`)**, and *Defesa Civil Alerta* (Cell Broadcast).
    - `[x]` `2.2.2` Surface non-official advisory disclaimer ("absence of polygon ≠ absence of risk") across SDK, CLI, MCP, and Web UI.
  - `[x]` **2.3 Pydantic v2 Schemas & Provenance (`src/atlas_risco/models.py`)**
    - `[x]` `2.3.1` Define strict schemas: `CheckLocationRiskOutput`, `MunicipalityRiskProfile`, `DisasterHistoryOutput`, `CriticalExposureOutput`, `ActiveAlertsOutput`, `DatasetStatusOutput`.
    - `[x]` `2.3.2` Attach explicit `DataProvenance` distinguishing offline compiled snapshots from live `Layer B` feeds and `cache_state`.
  - `[x]` **2.4 Strict TLS & Resilient Gov HTTP Client (`src/atlas_risco/http_client.py`)**
    - `[x]` `2.4.1` Bundle `SectigoPublicServerAuthenticationCAOVR36` (`sectigo_ov_r36.pem`) for `CERT_REQUIRED` TLS against `geo.anm.gov.br`.
    - `[x]` `2.4.2` Implement browser `User-Agent` headers (for `apiprevmet3.inmet.gov.br`) and deterministic 4xx bailout / backoff retries.

- `[x]` **3.0 Multi-Source Primary ETL Compiler — 6-City Pilot (`data/pilot/`)** *(GitHub Issue `#3`)*
  - `[x]` **3.1 Base Boundaries & Lookup Tables**
    - `[x]` `3.1.1` Compile 5,573 IBGE municipalities (`ipea/geobr_prep_data` v2.0.0) into `municipalities_br.parquet` with Censo 2022 population & households.
    - `[x]` `3.1.2` Tag nationwide `has_sgb_mapping` and `has_bater_mapping` flags.
  - `[x]` **3.2 Structural Hazard Polygons (`hazard_polygons_pilot.parquet`)**
    - `[x]` `3.2.1` Ingest SGB/CPRM `risco_geologico` R3/R4 sectors & `suscet_*` high-susceptibility polygons via paginated GeoServer WFS 2.0 (`sortBy`).
    - `[x]` `3.2.2` Ingest SGB `sig_maceio` Pinheiro/Mutange subsidence & instability layers (reprojected `EPSG:31985` → `OGC:CRS84`).
    - `[x]` `3.2.3` Ingest IBGE/CEMADEN BATER polygons enriched with `PARBR2018_VariaveisMorador.xlsx` resident counts.
    - `[x]` `3.2.4` Ingest ANA flood-vulnerable reaches (`250 m` buffered in metric `EPSG:5880` with `always_xy := true`).
    - `[x]` `3.2.5` Recover ANM dam-breach ZAS/ZSS vector polygons (`Manchas_Inundação_das_Barragens`) via small-batch `f=kmz` KML parsing (`_fetch_anm_breach_kmz_features`).
  - `[x]` **3.3 Pre-Computed Censo 2022 Exposure**
    - `[x]` `3.3.1` Compute areal-weighted exposed population/households per polygon from IBGE Censo 2022 UF GeoPackages (`EPSG:5880`).
    - `[x]` `3.3.2` Deduplicate overlapping R3/R4/ZAS sectors via `ST_Union_Agg` per municipality to prevent double-counting.
  - `[x]` **3.4 Critical Facilities, Dams & Offline CEPs**
    - `[x]` `3.4.1` Pre-tag 3,758 CNES health facilities + active INEP schools (`critical_facilities_pilot.parquet`) with intersecting hazards and metric distances.
    - `[x]` `3.4.2` Compile 805 ANA SNISB + ANM SIGBM dams within 25 km (`dams_pilot.parquet`) and 23,565 CNEFE 2022 CEP centroids (`cep_centroids_pilot.parquet`).
  - `[x]` **3.5 S2iD Disaster History & GeoParquet 1.1 Verification**
    - `[x]` `3.5.1` Parse MIDR/CEPED Atlas Digital CSV (`1991–2025`, 76,190 records across 5,256 municipalities) into `s2id_history_br.parquet`.
    - `[x]` `3.5.2` Upgrade Parquet `geo` metadata in-place to GeoParquet `1.1.0` (`covering.bbox` + `ST_Hilbert` + ZSTD) and emit SHA-256 `manifest.json` (`23.42 MB` total).

- `[x]` **4.0 Deterministic Offline DuckDB Engine & Zero-PII Geocoder** *(GitHub Issue `#4`)*
  - `[x]` **4.1 Thread-Safe Spatial Query Engine (`src/atlas_risco/engine.py`)**
    - `[x]` `4.1.1` Thread-local DuckDB connections with `spatial` extension, GeoParquet `bbox` struct pushdown, and `EPSG:5880` distance queries.
    - `[x]` `4.1.2` Expose 6 deterministic query methods (`check_location_risk`, `get_municipality_risk_profile`, `list_disaster_history`, `get_critical_exposure`, `get_active_alerts`, `get_dataset_status`).
  - `[x]` **4.2 Two-Tier Zero-PII Local Geocoder (`src/atlas_risco/geocoder.py`)**
    - `[x]` `4.2.1` Offline 8-digit CEP resolver with automatic minimum 150 m uncertainty buffer (`cep_centroid`) and `general_municipality_cep` guard.
    - `[x]` `4.2.2` Optional street+number offline resolver via `geocodebr` (`pip install "atlas-risco-br[geocode]"`).
  - `[x]` **4.3 Honest Coverage Caveats**
    - `[x]` `4.3.1` Distinguish unmapped municipalities, pilot-covered cities, and CEP dispersion warnings explicitly in responses.

- `[x]` **5.0 Dynamic Layer B: Live Alerts & Measured/Predicted Rainfall** *(GitHub Issue `#5`)*
  - `[x]` **5.1 Local TTL File Cache & Offline Fallback (`src/atlas_risco/live/cache.py`)**
    - `[x]` `5.1.1` Cache upstream responses in `~/.cache/atlas-risco-br/live/` with explicit `live`, `cached_fallback`, `stale_warning`, and `unavailable_offline` states.
  - `[x]` **5.2 Agency Alert & Gauge Connectors**
    - `[x]` `5.2.1` `inmet.py`: CAP alert polygons & IBGE `geocodes` from `apiprevmet3.inmet.gov.br/avisos/ativos`.
    - `[x]` `5.2.2` `cemaden.py`: active alerts (`wsAlertas2`) + 24h rain gauge JSONP (`311_24.json`) with `>6h` `atualizado` staleness check.
    - `[x]` `5.2.3` `inpe.py`: daily active fire hotspots CSV (`focos_diario_br_YYYYMMDD.csv`).
  - `[x]` **5.3 Zero-PII Centroid Forecast & 3-State Classifier**
    - `[x]` `5.3.1` `rain_forecast.py`: Open-Meteo 72h historical + 72h forecast precipitation (`mm`) queried strictly at municipality centroids (zero user PII sent over the network).
    - `[x]` `5.3.2` `activation.py`: classify polygons into `baseline_structural`, `pluviometric_watch`, or `official_alert_active` while preserving structural non-pluvial hazards (`erosion_subsidence`, `dam_breach_zas`).

- `[x]` **6.0 Click CLI (`risco`) & Stateless MCP v2 Server (`atlas-risco-mcp`)** *(GitHub Issue `#6`)*
  - `[x]` **6.1 Click CLI (`src/atlas_risco/cli.py`)**
    - `[x]` `6.1.1` Commands: `check`, `municipio`, `historico`, `exposicao`, `alertas`, `status`, `mapa`, `export-web` with `--json` & Portuguese safety banners.
  - `[x]` **6.2 Stateless MCP v2 Server (`src/atlas_risco/mcp_server.py`)**
    - `[x]` `6.2.1` Expose 6 read-only `MCPServer` tools (`mcp>=2.3.0`) with `ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)`.

- `[x]` **7.0 Interactive Web Browser Map (`risco mapa` & `risco export-web`)** *(GitHub Issue `#7`)*
  - `[x]` **7.1 Threadpool Starlette/Uvicorn Server (`src/atlas_risco/web/server.py`)**
    - `[x]` `7.1.1` Sync `def` API routes (`/api/bootstrap`, `/api/city/{id}`, `/api/live/{id}`, `/api/check`) running safely across AnyIO worker threads.
  - `[x]` **7.2 Static Site Exporter (`src/atlas_risco/web/exporter.py`)**
    - `[x]` `7.2.1` Generate GitHub/Cloudflare Pages bundle (`index.html`, `styles.css`, `app.js`, `.nojekyll`, `data/bootstrap.json`, per-city bundles).
  - `[x]` **7.3 MapLibre GL JS Explorer (`src/atlas_risco/web/static/`)**
    - `[x]` `7.3.1` Dual-mode client (`risco mapa` API or static `./data/*`) with 6-city switcher, CEP/lat-lon/map-click inspector, 24h rain simulation slider (`0–150 mm`), facility/dam/rain-gauge layers, and persistent `199 / 193 / 192` footer.

- `[x]` **8.0 QA, LGPD Privacy Audit, Live Browser QA & `v0.1.0` Release** *(GitHub Issue `#8`)*
  - `[x]` `8.1` Automated pytest suite across geometry/CRS, engine, Zero-PII geocoder, live/rain simulation, MCP v2, and CLI/web (`16 passed`).
  - `[x]` `8.2` Clean `ruff check src tests` and live Chromium QA across all 6 pilot cities + 95 mm simulation slider.
  - `[x]` `8.3` Commit & push `v0.1.0` (`7fbee05`), publish WBS issues `#1`–`#11`, and close `#1`–`#8`.

---

## Release 2: `v0.2.0` — Nationwide 27-UF Expansion & Automated Releases (Completed)

- `[x]` **9.0 Nationwide 27-UF Partitioned Pipeline & Snapshot Manager** *(GitHub Issue `#9`)*
  - `[x]` **9.1 Single-UF Vectorized ETL Compiler (`src/atlas_risco/etl/build_uf.py`)**
    - `[x]` `9.1.1` Add `tile_bbox()` envelope tiling (`<= 3 deg`) for safe ArcGIS pagination across large Brazilian states (`AM`, `PA`, `MT`, `MG`, `BA`).
    - `[x]` `9.1.2` Compile per-state GeoParquet 1.1 packs into `states/<UF>/`: `hazard_polygons_<UF>.parquet`, `muni_stats_<UF>.parquet` (deduplicated Censo 2022 `ST_Union_Agg`), `critical_facilities_<UF>.parquet`, `dams_<UF>.parquet`, `cep_centroids_<UF>.parquet`, and `manifest.json`.
    - `[x]` `9.1.3` Add `build_national_core()` to compile standalone national `municipalities_br.parquet` + `s2id_history_br.parquet` release artifacts.
  - `[x]` **9.2 State Archive Packager, SHA-256 Verifier & GitHub Release Downloader (`src/atlas_risco/snapshots.py`)**
    - `[x]` `9.2.1` Implement `package_uf_zip()` and safe atomic `install_uf_zip()` with full SHA-256 checksum validation and zip-slip protection.
    - `[x]` `9.2.2` Implement `verify_uf_pack()`, `list_installed_uf_packs()`, and `download_uf_pack()` targeting GitHub Releases `data-v*`.
  - `[x]` **9.3 Partition-Aware `AtlasEngine` & Multi-UF CEP Resolver (`engine.py`, `geocoder.py`, `constants.py`, `models.py`)**
    - `[x]` `9.3.1` Auto-discover installed UF packs in `<data_dir>/states/<UF>` and `~/.local/share/atlas-risco-br/states/<UF>` (`ATLAS_RISCO_STATES_DIR`).
    - `[x]` `9.3.2` Prefer installed UF packs seamlessly for any municipality (exposing `coverage_source = "uf_pack"`), falling back cleanly to `pilot_pack` or `municipal_only`.
    - `[x]` `9.3.3` Scan all installed `cep_centroids_*.parquet` partitions transparently in `resolve_cep()`.
  - `[x]` **9.4 `risco dados` CLI Subcommands (`src/atlas_risco/cli.py`)**
    - `[x]` `9.4.1` `risco dados listar [--json]`
    - `[x]` `9.4.2` `risco dados compilar-uf --uf <UF> [--out-dir ...] [--package-zip ...]`
    - `[x]` `9.4.3` `risco dados instalar-zip <ZIP_PATH>`
    - `[x]` `9.4.4` `risco dados baixar [--uf <UF> | --nacional] [--tag latest]`
    - `[x]` `9.4.5` `risco dados verificar [--uf <UF>] [--json]`
  - `[x]` **9.5 27-UF Matrix GitHub Actions Workflow (`.github/workflows/etl-snapshot.yml`)**
    - `[x]` `9.5.1` Parameterized `prepare-matrix` (`ALL`, `WEB_ONLY`, or comma-separated UFs) + parallel 27-UF `build-uf-pack` matrix (`max-parallel: 6`, `fail-fast: false`).
    - `[x]` `9.5.2` `publish-release` job generating `SHA256SUMS.txt` and publishing `uf-<UF>.zip` assets to GitHub Releases `data-vYYYY.MM.DD`.
  - `[x]` **9.6 Live Full-Brazil Validation & First Public `data-v*` Release**
    - `[x]` `9.6.1` Verify `SE` (Sergipe, all 75 municipalities) live ETL compile, SHA-256 zip round-trip, and non-pilot CLI queries (`2800308` Aracaju/SE).
    - `[x]` `9.6.2` Execute full 27-UF GitHub Actions matrix run (`workflow_dispatch` `ufs=ALL`) and verify `risco dados baixar --uf <UF>` across all 27 states.

- `[x]` **10.0 PMTiles Nationwide Vector Tile Pyramid & DuckDB-Wasm Browser Mode** *(GitHub Issue `#10`)*
  - `[x]` **10.1 National Vector Tile Compilation (`src/atlas_risco/etl/build_pmtiles.py`)**
    - `[x]` `10.1.1` Compile nationwide Tippecanoe `atlas_risco_br.pmtiles` (`56.38 MB`, `z3–z12`: `municipalities`, `hazards`, `dams`, `facilities`) + 6 scalar DuckDB-Wasm Parquet files (`37.87 MB` total across `5,573` munis, `928,481` CEPs, `76,873` S2iD/DOU rows, `28,965` dams, `33,732` exposed facilities, and `45,811` mapped hazard polygons) via `risco dados compilar-web-nacional`.
  - `[x]` **10.2 Zero-Backend Static Hosting via HTTP Range Requests**
    - `[x]` `10.2.1` Register `pmtiles@3.2.0` protocol adapter, `"Brasil (27 UFs)"` overview switcher, 5,570-municipality autocomplete, and RFC 7233 `206` Range/CORS endpoints (`/api/pmtiles`, `/data/*`, `/api/municipalities`) plus static `risco export-web --web-pack-dir` asset bundling.
  - `[x]` **10.3 Client-Side DuckDB-Wasm Inspector (`src/atlas_risco/web/static/duckdb_client.js`)**
    - `[x]` `10.3.1` Query remote GeoParquet `bbox` row groups (`@duckdb/duckdb-wasm@1.29.0` over HTTP Range, zero spatial extension) directly from the browser for instant city profiles, CEP lookups, and point checks across all 5,573 municipalities.
  - `[x]` **10.4 National Live-Rain Overlay Snapshot (`src/atlas_risco/live/national_snapshot.py`)**
    - `[x]` `10.4.1` Publish compact national CEMADEN gauge + INMET warning snapshot (`live_national.json` / `/api/live-national`, 15-min `pages.yml` cron) plus `build-web-pack` job in `etl-snapshot.yml` publishing `web-pmtiles-wasm-pack.zip`.

- `[x]` **11.0 AdaptaBrasil MCTI Projections & DOU Current-Year S2iD Portarias** *(GitHub Issue `#11`)*
  - `[x]` **11.1 AdaptaBrasil MCTI API/Export Connector (`src/atlas_risco/etl/adaptabrasil.py`)**
    - `[x]` `11.1.1` Ingest 15 AdaptaBrasil indicators (24 `adapta_*` columns across `2030`/`2050` RCP4.5/RCP8.5 & SSP2-4.5/SSP5-8.5 scenarios) into `municipalities_br.parquet` across `5,570` municipalities (`risco dados atualizar-adaptabrasil`).
  - `[x]` **11.2 DOU SEDEC/MIDR Portaria Parser (`src/atlas_risco/etl/dou_portarias.py`)**
    - `[x]` `11.2.1` Parse current-year (`2026`) SEDEC/MIDR emergency recognition bulletins and signed PDF *Portarias* (bypassing `s2id.mi.gov.br` non-BR blocks) and merge `683` current-year DOU records idempotently into `s2id_history_br.parquet` (`76,873` rows via `risco dados atualizar-dou`).
  - `[x]` **11.3 Schema, CLI & Map Panel Exposure**
    - `[x]` `11.3.1` Extend `MunicipalityRiskProfile` (`climate_projections`, `dou_recognitions_current_year`), `DisasterHistoryItem` (`record_source`, `portaria_dou`, `dou_url`), CLI `municipio`/`historico`, and web inspector drawer cards (`#climate-projections-card` & DOU Portaria badges).

---

## Release 2.1: `v0.2.1` — PyPI Package, MCP Registry Distribution & CI Cost Optimization

- `[x]` **12.0 PyPI Packaging, MCP Directories & GitHub Schedule Optimization**
  - `[x]` **12.1 Schedule Tuning & Static 27-UF Badge Fix**
    - `[x]` `12.1.1` Reduce `.github/workflows/pages.yml` cron from 15 minutes to 3 hours (`0 */3 * * *`) and `.github/workflows/etl-snapshot.yml` from weekly to monthly (`17 4 1 * *`).
    - `[x]` `12.1.2` Read `installed_uf_count` from `web_manifest.json` in `AtlasEngine.get_web_bootstrap()` so GitHub Pages reports `PMTiles (27 UFs)`.
  - `[x]` **12.2 Zero-Bloat PyPI Wheel (`v0.2.1`) & First-Run `national-core.zip` Auto-Bootstrap**
    - `[x]` `12.2.1` Default `resolve_data_dir()` to `~/.local/share/atlas-risco-br/pilot` outside git checkouts, add `install_national_core_zip()` / `download_national_core()` in `snapshots.py`, and wire `_ensure_base_data()` with strict stderr-only logging and offline guards.
    - `[x]` `12.2.2` Configure minimal `sdist` (`~114 KB`) and wheel (`~131 KB`), add `atlas-risco-br` MCP `uvx` script alias, and extend `risco dados baixar --nacional --todas-ufs`.
  - `[x]` **12.3 MCP Registry & Automated OIDC Publishing**
    - `[x]` `12.3.1` Add validated Official MCP Registry `server.json` (`2025-12-11` schema), `glama.json`, `smithery.yaml`, non-root `Dockerfile`, `<!-- mcp-name: io.github.vstiago/atlas-risco-br -->` README marker, `docs/PUBLISHING.md`, `mypy` typecheck gate, and `.github/workflows/release.yml` (PyPI + MCP Registry OIDC).

