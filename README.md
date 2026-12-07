# `atlas-risco-br`

> **Open-source, local-first Brazilian Climate & Disaster Risk Engine (`GeoParquet 1.1` / `DuckDB` + Python SDK + CLI + Stateless MCP v2 + Nationwide PMTiles + Client-Side DuckDB-Wasm Map)**

> **AVISO DE SEGURANÇA DE VIDA (Life-Safety Disclaimer):**
> Ferramenta informativa **não-oficial** baseada em dados públicos compilados. A ausência de polígono mapeado **NÃO garante ausência de risco**. Não substitui alertas oficiais nem ordens de evacuação. Em emergência, acione imediatamente a **Defesa Civil (199)**, **Corpo de Bombeiros (193)** ou **SAMU (192)** e siga os avisos do **Defesa Civil Alerta** (Cell Broadcast).

- Live Nationwide Web Explorer: https://vstiago.github.io/atlas-risco-br/

---

## Core Thesis

**Compile messy Brazilian geospatial and hazard data once → query deterministically, cheaply, and offline.**

`atlas-risco-br` separates:
1. **Layer A (Offline Compiled GeoParquet 1.1 across all 27 UFs):** Official structural risk polygons (SGB/CPRM R3/R4 *Setorização*, SGB High Susceptibility, IBGE/CEMADEN BATER, ANA 250 m flood corridors, ANM mining dam-breach ZAS/ZSS), ANA SNISB/ANM dams, Censo 2022 areal-weighted exposed population/households, CNES hospitals/UBS, INEP schools, CNEFE 2022 CEP centroids (`928,481` CEPs nationwide), AdaptaBrasil MCTI/INPE `2030`/`2050` climate-threat indices (`5,570` municipalities), and MIDR/S2iD + current-year (`2026`) DOU SEDEC/MIDR emergency recognition *Portarias* (`76,873` records).
2. **Layer B (Optional Live Refresh + Graceful Offline Fallback):** INMET severe-weather CAP polygons (`apiprevmet3.inmet.gov.br`), CEMADEN active geo/hydro alerts (`wsAlertas2`) & 24h rain gauges (`311_24.json` with `<6h` staleness detection), INPE active fire hotspots (`focos_diario_br`), Open-Meteo past-72h + next-72h rainfall (`mm`) queried strictly at municipality centroids (**Zero-PII / LGPD safe**), plus a 15-minute national `live_national.json` overlay for static deployments.

## `v0.2.0` Nationwide PMTiles + DuckDB-Wasm + 6-City Pilot Cohort

In addition to all **5,573 IBGE municipalities across all 27 UFs** accessible in the static browser explorer via **PMTiles v3 (`56.38 MB`, `z3–z12`)** and client-side **DuckDB-Wasm** over HTTP Range requests (`37.87 MB` across 6 scalar Parquets, zero server required), `data/pilot/` ships with curated baselines for 6 representative risk archetypes:

| IBGE | Municipality / UF | Risk Archetypes Exercised |
|---|---|---|
| `4314902` | **Porto Alegre / RS** | Fluvial/urban floods, ANA 2025 RS Flood Risk, May 2024 S2iD Calamidade, dense facilities |
| `3303906` | **Petrópolis / RJ** | Steep-slope landslides, dense BATER + SGB R3/R4, active CEMADEN monitoring |
| `3550704` | **São Sebastião / SP** | Coastal Serra do Mar flash floods & debris flows (*corrida de massa / enxurrada*) |
| `2611606` | **Recife / PE** | Urban hillside landslides & coastal/lowland floods |
| `2704302` | **Maceió / AL** | Geological evaporite subsidence/collapse (R4) + urban landslides/floods |
| `3109006` | **Brumadinho / MG** | ANM mining dam-breach inundation polygons (ZAS/ZSS) + SNISB high-DPA dams |

## Installation

```bash
# Core engine, CLI, MCP v2 server, and local MapLibre web explorer
uv add atlas-risco-br

# Optional: full offline street + house-number CNEFE geocoding via IPEA's geocodebr
uv add "atlas-risco-br[geocode]"

# Optional: full 27-UF ETL, AdaptaBrasil, DOU Portaria PDF parsing, and PMTiles compilation
uv add "atlas-risco-br[etl]"
```

## Quickstart

```bash
# 1. Inspect local GeoParquet pack & provenance
risco status

# 2. Check a coordinate or 8-digit CEP offline (never leaves your device!)
risco check --lat -22.5050 --lon -43.1786
risco check --cep 25685-000 --live-alerts

# 3. Municipality risk summary (incl. AdaptaBrasil 2030/2050 & DOU recognitions), S2iD history & Censo 2022 exposure
risco municipio 4314902
risco historico 4314902 --since 2020
risco exposicao 2611606

# 4. Live measured + forecast rain & INMET/CEMADEN/INPE alerts (with offline cache fallback)
risco alertas 3303906

# 5. Interactive Web Browser Map (MapLibre GL JS + PMTiles + 5,570-muni search + 24h rain simulator)
risco mapa --port 8765

# 6. Export standalone static bundle (with PMTiles + DuckDB-Wasm + 15-min national live rain)
risco export-web --out-dir ./site --web-pack-dir data/web_national --refresh-live

# 7. Run Stateless MCP v2 Server (stdio or streamable-http, 6 read-only tools)
atlas-risco-mcp

# 8. Expand & refresh 27-UF datasets, AdaptaBrasil projections, DOU Portarias, and PMTiles pack
risco dados listar
risco dados baixar --uf SC --nacional     # pulls uf-SC.zip + national-core.zip & verifies SHA-256
risco dados compilar-uf --uf SE --package-zip /tmp/uf-SE.zip  # requires [etl]
risco dados atualizar-adaptabrasil       # refreshes AdaptaBrasil MCTI 2030/2050 indices
risco dados atualizar-dou --max-pages 10 # merges current-year SEDEC/MIDR DOU Portarias
risco dados compilar-web-nacional --out-dir data/web_national --package-zip dist/web-pmtiles-wasm-pack.zip
risco dados verificar
```

## Scaling to All 27 States (5,573 Municipalities)

While `data/pilot/` ships inside git with the 6-city pilot pack (`23.4 MB`) alongside **all 5,573 municipalities**, **AdaptaBrasil MCTI `2030`/`2050` climate-threat indices**, **76,873 MIDR/S2iD + DOU Portaria records**, and **live INMET/CEMADEN/INPE/Open-Meteo feeds**, sub-municipal layers for every Brazilian state (`AC`–`TO`) live as modular GeoParquet 1.1 packs (`states/<UF>/`) plus the compiled web release asset `web-pmtiles-wasm-pack.zip`:

- Compiled per UF in parallel via [`.github/workflows/etl-snapshot.yml`](.github/workflows/etl-snapshot.yml) (which also compiles `web-pmtiles-wasm-pack.zip` and publishes to GitHub Releases `data-v*`).
- Discovered automatically by `AtlasEngine` across `~/.local/share/atlas-risco-br/states/<UF>` (`ATLAS_RISCO_STATES_DIR`).
- Pulled automatically every 15 minutes by [`.github/workflows/pages.yml`](.github/workflows/pages.yml) to power the nationwide browser explorer (`https://vstiago.github.io/atlas-risco-br/`).

## Architecture & WBS

See [docs/WBS.md](docs/WBS.md) for the hierarchical 3-level Work Breakdown Structure tree covering both `v0.1.0` and `v0.2.0` nationwide deliverables.

## License & Data Attribution

Code is licensed under the **MIT License**. Compiled data packs preserve explicit source provenance and attribution for **IBGE**, **CEMADEN/MCTI**, **SGB/CPRM**, **ANA/SNIRH**, **ANM/SIGBM**, **MIDR/SEDEC & CEPED/UFSC**, **AdaptaBrasil MCTI / INPE**, **Diário Oficial da União (DOU / gov.br MIDR)**, **CNES/DataSUS**, **INEP**, **INMET**, **INPE Queimadas**, and **Open-Meteo**.
