# `atlas-risco-br`

> **Open-source, local-first Brazilian Climate & Disaster Risk Engine (`GeoParquet 1.1` / `DuckDB` + Python SDK + CLI + Stateless MCP v2 + Interactive Live-Rain Web Map)**

> **AVISO DE SEGURANÇA DE VIDA (Life-Safety Disclaimer):**
> Ferramenta informativa **não-oficial** baseada em dados públicos compilados. A ausência de polígono mapeado **NÃO garante ausência de risco**. Não substitui alertas oficiais nem ordens de evacuação. Em emergência, acione imediatamente a **Defesa Civil (199)**, **Corpo de Bombeiros (193)** ou **SAMU (192)** e siga os avisos do **Defesa Civil Alerta** (Cell Broadcast).

---

## Core Thesis

**Compile messy Brazilian geospatial and hazard data once → query deterministically, cheaply, and offline.**

`atlas-risco-br` separates:
1. **Layer A (Offline Compiled GeoParquet 1.1):** Official structural risk polygons (SGB/CPRM R3/R4 *Setorização*, SGB High Susceptibility, IBGE/CEMADEN BATER, ANA 250 m flood corridors, ANM mining dam-breach ZAS/ZSS), ANA SNISB dam points, Censo 2022 areal-weighted exposed population/households, CNES hospitals/UBS, INEP schools, CNEFE 2022 CEP centroids, and MIDR/S2iD historical disaster declarations (1991–2025).
2. **Layer B (Optional Live Refresh + Graceful Offline Fallback):** INMET severe-weather CAP polygons (`apiprevmet3.inmet.gov.br`), CEMADEN active geo/hydro alerts (`wsAlertas2`) & 24h rain gauges (`311_24.json` with `<6h` staleness detection), INPE active fire hotspots (`focos_diario_br`), and Open-Meteo quantitative past-72h + next-72h rainfall (`mm`) queried strictly at municipality centroids (**Zero-PII / LGPD safe**).

## v0.1.0 Pilot Cohort (6 Representative High-Risk Municipalities)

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
```

## Quickstart

```bash
# 1. Inspect local GeoParquet pack & provenance
risco status

# 2. Check a coordinate or 8-digit CEP offline (never leaves your device!)
risco check --lat -22.5050 --lon -43.1786
risco check --cep 25685-000 --live-alerts

# 3. Municipality risk summary, S2iD history & Censo 2022 + facility exposure
risco municipio 4314902
risco historico 4314902 --since 2020
risco exposicao 2611606

# 4. Live measured + forecast rain & INMET/CEMADEN/INPE alerts (with offline cache fallback)
risco alertas 3303906

# 5. Interactive Web Browser Map (MapLibre GL JS + 3-state live rain styling + rain simulator)
risco mapa --port 8765

# 6. Export standalone static bundle for GitHub Pages / Cloudflare Pages
risco export-web --out-dir ./site --refresh-live

# 7. Run Stateless MCP v2 Server (stdio or streamable-http, 6 read-only tools)
atlas-risco-mcp

# 8. Expand to any Brazilian state (27 UFs) — download prebuilt release or compile locally
risco dados listar
risco dados baixar --uf SE          # pulls uf-SE.zip (~few MB) + verifies SHA-256
risco dados compilar-uf --uf SE --package-zip /tmp/uf-SE.zip  # requires [etl] extra
risco dados verificar --uf SE
```

## Scaling to All 27 States (5,570 Municipalities)

While `data/pilot/` ships inside git with the 6-city pilot pack (`23.4 MB`) alongside **all 5,573 municipalities**, **76,190 MIDR/S2iD disaster records**, and **live INMET/CEMADEN/INPE/Open-Meteo feeds**, sub-municipal layers for any full state (`AC`–`TO`) live as modular GeoParquet 1.1 packs (`states/<UF>/`):

- Generated per UF in parallel via [`.github/workflows/etl-snapshot.yml`](.github/workflows/etl-snapshot.yml) (`~2–20 MB` per state, `~130–155 MB` core nationwide).
- Discovered automatically by `AtlasEngine` across `~/.local/share/atlas-risco-br/states/<UF>` (`ATLAS_RISCO_STATES_DIR`).

## Architecture & WBS

See [docs/WBS.md](docs/WBS.md) for the hierarchical 3-level Work Breakdown Structure tree, `v0.1.0` deliverables, and `v0.2.0` nationwide roadmap.

## License & Data Attribution

Code is licensed under the **MIT License**. Compiled data packs preserve explicit source provenance and attribution for **IBGE**, **CEMADEN/MCTI**, **SGB/CPRM**, **ANA/SNIRH**, **ANM/SIGBM**, **MIDR/SEDEC & CEPED/UFSC**, **CNES/DataSUS**, **INEP**, **INMET**, **INPE Queimadas**, and **Open-Meteo**.
