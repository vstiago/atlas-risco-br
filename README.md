# `atlas-risco-br`

<!-- mcp-name: io.github.vstiago/atlas-risco-br -->

> **Open-source, local-first Brazilian Climate & Disaster Risk Engine (`GeoParquet 1.1` / `DuckDB` + Python SDK + CLI + Stateless MCP v2 + Nationwide PMTiles + Client-Side DuckDB-Wasm Map)**

> **AVISO DE SEGURANÇA DE VIDA (Life-Safety Disclaimer):**
> Ferramenta informativa **não-oficial** baseada em dados públicos compilados. A ausência de polígono mapeado **NÃO garante ausência de risco**. Não substitui alertas oficiais nem ordens de evacuação. Em emergência, acione imediatamente a **Defesa Civil (199)**, **Corpo de Bombeiros (193)** ou **SAMU (192)** e siga os avisos do **Defesa Civil Alerta** (Cell Broadcast).

- Live Nationwide Web Explorer: https://vstiago.github.io/atlas-risco-br/
- Official MCP Registry ID: `io.github.vstiago/atlas-risco-br`
- Latest Compiled Data Snapshot (`27 UFs`): https://github.com/vstiago/atlas-risco-br/releases/tag/data-v2026.12.06

---

## Core Thesis

**Compile messy Brazilian geospatial and hazard data once → query deterministically, cheaply, and offline.**

`atlas-risco-br` separates:
1. **Layer A (Offline Compiled GeoParquet 1.1 across all 27 UFs):** Official structural risk polygons (SGB/CPRM R3/R4 *Setorização*, SGB High Susceptibility, IBGE/CEMADEN BATER, ANA flood corridors, ANM mining dam-breach ZAS/ZSS), ANA SNISB/ANM dams, Censo 2022 areal-weighted exposed population/households, CNES hospitals/UBS, INEP schools, CNEFE 2022 CEP centroids (`928,481` CEPs nationwide), AdaptaBrasil MCTI/INPE `2030`/`2050` climate-threat indices (`5,570` municipalities), and MIDR/S2iD + current-year (`2026`) DOU SEDEC/MIDR emergency recognition *Portarias* (`76,873` records).
2. **Layer B (Optional Live Refresh + Graceful Offline Fallback):** INMET severe-weather CAP polygons (`apiprevmet3.inmet.gov.br`), CEMADEN active geo/hydro alerts (`wsAlertas2`) & 24h rain gauges (`311_24.json` with `<6h` staleness detection), INPE active fire hotspots (`focos_diario_br`), Open-Meteo past-72h + next-72h rainfall (`mm`) queried strictly at municipality centroids (**Zero-PII / LGPD safe**), plus a national `live_national.json` overlay refreshed every 3 hours for GitHub Pages.

## `v0.2.1` Nationwide PMTiles + DuckDB-Wasm + PyPI & MCP Registry

In addition to all **5,573 IBGE municipalities across all 27 UFs** accessible in the static browser explorer via **PMTiles v3 (`56.38 MB`, `z3–z12`)** and client-side **DuckDB-Wasm** over HTTP Range requests (`37.87 MB` across 6 scalar Parquets, zero server required), `data/pilot/` ships in the git repository with curated baselines for 6 representative risk archetypes:

| IBGE | Municipality / UF | Risk Archetypes Exercised |
|---|---|---|
| `4314902` | **Porto Alegre / RS** | Fluvial/urban floods, ANA 2025 RS Flood Risk, May 2024 S2iD Calamidade, dense facilities |
| `3303906` | **Petrópolis / RJ** | Steep-slope landslides, dense BATER + SGB R3/R4, active CEMADEN monitoring |
| `3550704` | **São Sebastião / SP** | Coastal Serra do Mar flash floods & debris flows (*corrida de massa / enxurrada*) |
| `2611606` | **Recife / PE** | Urban hillside landslides & coastal/lowland floods |
| `2704302` | **Maceió / AL** | Geological evaporite subsidence/collapse (R4) + urban landslides/floods |
| `3109006` | **Brumadinho / MG** | ANM mining dam-breach inundation polygons (ZAS/ZSS) + SNISB high-DPA dams |

## Installation

Wheels stay minimal (`~130 KB` code + assets) and **never bundle multi-MB Parquet snapshots**. On your first online query outside a git checkout, `atlas-risco-br` automatically downloads and SHA-256 verifies `national-core.zip` (`~11 MB`, covering all `5,573` municipalities, AdaptaBrasil `2030`/`2050`, and `76,873` S2iD/DOU records) into `~/.local/share/atlas-risco-br/pilot/`.

```bash
# Run the MCP server directly without permanent installation (recommended for AI clients)
uvx atlas-risco-br

# Or invoke the CLI directly with uvx
uvx --from atlas-risco-br risco status

# Install CLI + Python library + MCP server into a project or global tool environment
uv tool install atlas-risco-br
# or: pip install atlas-risco-br

# Pull sub-municipal vector layers (SGB R3/R4, BATER, ANA, ANM, Censo 2022, schools/UBS, CEPs) for any state (AC..TO)
risco dados baixar --nacional --uf SC

# Optional: full offline street + house-number CNEFE geocoding via IPEA's geocodebr
pip install "atlas-risco-br[geocode]"

# Optional: full 27-UF ETL, AdaptaBrasil, DOU Portaria PDF parsing, and PMTiles compilation
pip install "atlas-risco-br[etl]"
```

## MCP Server Setup (`Claude Desktop`, `Cursor`, `Claude Code`, `VS Code`)

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "atlas-risco-br": {
      "command": "uvx",
      "args": ["atlas-risco-br"]
    }
  }
}
```

### Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "atlas-risco-br": {
      "command": "uvx",
      "args": ["atlas-risco-br"]
    }
  }
}
```

### Claude Code (CLI)

```bash
claude mcp add atlas-risco-br -- uvx atlas-risco-br
```

### VS Code / GitHub Copilot (`.vscode/mcp.json`)

```json
{
  "servers": {
    "atlas-risco-br": {
      "type": "stdio",
      "command": "uvx",
      "args": ["atlas-risco-br"]
    }
  }
}
```

### Strict Air-Gapped / Offline Mode

Download your state pack(s) once (`risco dados baixar --nacional --uf RJ`), then run with `"ATLAS_RISCO_OFFLINE": "1"` to guarantee zero outbound HTTP requests:

```json
{
  "mcpServers": {
    "atlas-risco-br": {
      "command": "atlas-risco-mcp",
      "env": {
        "ATLAS_RISCO_OFFLINE": "1",
        "ATLAS_RISCO_STATES_DIR": "/path/to/states"
      }
    }
  }
}
```

### MCP Tools Reference (Read-Only, `mcp>=2.3.0`)

All 6 MCP tools carry `readOnlyHint=True`, `destructiveHint=False`, and `idempotentHint=True`, and embed mandatory `Defesa Civil (199) / Bombeiros (193) / SAMU (192)` safety metadata and provenance timestamps.

| Tool | Purpose | Key Parameters |
|---|---|---|
| `check_location_risk` | Deterministic polygon intersection against structural risk sectors (R3/R4, BATER, ANA, ANM ZAS/ZSS) and SNISB dams within radius | `lat`, `lon`, `cep`, `address`, `proximity_radius_m` (`500`), `include_live_alerts` (`false`) |
| `get_municipality_risk_profile` | Municipal structural risk summary, SGB/BATER coverage caveats, Censo 2022 exposed population, AdaptaBrasil `2030`/`2050` trends, S2iD/DOU counts | `muni_query` (name or 7-digit IBGE code), `uf` |
| `list_disaster_history` | Official disaster declarations & federal *Situação de Emergência* / *Calamidade Pública* decrees (S2iD `1991–2025` + `2026` DOU *Portarias*) | `muni_query`, `uf`, `since_year`, `cobrade`, `only_recognized`, `limit` |
| `get_critical_exposure` | Deduplicated Censo 2022 exposed population/households plus CNES hospitals/UBS and INEP schools inside or within 250 m of high-risk sectors | `muni_query`, `uf`, `facility_type`, `include_250m_buffer` |
| `get_active_alerts` | Live (or cached offline) INMET CAP warnings, CEMADEN geo/hydro alerts + 24h rain gauges, INPE 24h fire hotspots, Open-Meteo 72h centroid rainfall | `muni_query`, `uf`, `offline` |
| `get_dataset_status` | Installed GeoParquet 1.1 packs, SHA-256 verification status, snapshot tag, installed UFs, live cache health, and `geocodebr` availability | *(none)* |

## CLI Usage

```bash
# 1. Inspect local GeoParquet pack & provenance
risco status

# 2. Check a coordinate or 8-digit CEP locally (Zero-PII: coordinates never leave your device)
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

# 6. Export standalone static bundle (PMTiles + DuckDB-Wasm + national live rain)
risco export-web --out-dir ./site --web-pack-dir data/web_national --refresh-live

# 7. Manage per-UF GeoParquet packs & ETL refreshes
risco dados listar
risco dados baixar --uf SC --nacional     # pulls uf-SC.zip + national-core.zip & verifies SHA-256
risco dados compilar-uf --uf SE --package-zip /tmp/uf-SE.zip  # requires [etl]
risco dados atualizar-adaptabrasil       # refreshes AdaptaBrasil MCTI 2030/2050 indices
risco dados atualizar-dou --max-pages 10 # merges current-year SEDEC/MIDR DOU Portarias
risco dados compilar-web-nacional --out-dir data/web_national --package-zip dist/web-pmtiles-wasm-pack.zip
risco dados verificar
```

## Security & Privacy (LGPD Zero-PII)

* **Local Geocoding & Spatial Queries:** Coordinates, CEPs, and street addresses are resolved and intersected **strictly locally** against GeoParquet files (`DuckDB` + `ST_Intersects`) or in your browser tab (`DuckDB-Wasm` + `PMTiles`).
* **Centroid-Only Weather Fetching:** Outbound live requests to Open-Meteo / INMET / CEMADEN query strictly at the municipality's public IBGE centroid or municipal code — user coordinates or CEPs never leave the device (`test_lgpd_zero_pii_outbound_urls_when_live_enabled`).

## Scaling to All 27 States (5,573 Municipalities)

* Compiled per UF via [`.github/workflows/etl-snapshot.yml`](.github/workflows/etl-snapshot.yml) (scheduled monthly `17 4 1 * *`, or anytime via `workflow_dispatch`) and published to GitHub Releases `data-v*`.
* Discovered automatically by `AtlasEngine` across `~/.local/share/atlas-risco-br/states/<UF>` (`ATLAS_RISCO_STATES_DIR`).
* Pulled every 3 hours (`0 */3 * * *`) by [`.github/workflows/pages.yml`](.github/workflows/pages.yml) to update national CEMADEN/INMET overlays at `https://vstiago.github.io/atlas-risco-br/`.

## Publishing & Documentation

* [docs/WBS.md](docs/WBS.md) — 3-level Work Breakdown Structure covering `v0.1.0` through `v0.2.1`.
* [docs/PUBLISHING.md](docs/PUBLISHING.md) — OIDC Trusted Publishing guide for PyPI, Official MCP Registry, Glama, and Smithery.

## Ecossistema Aberto BR

Infraestrutura cívica aberta, determinística e Zero-PII para o Brasil (CLI + SDK Python + MCP):

* **[`vstiago/direitos-br`](https://github.com/vstiago/direitos-br)** — Motor determinístico, zero-PII e servidor MCP (SDK v2) para direitos e benefícios sociais federais do Brasil.
* **[`vstiago/mei-br`](https://github.com/vstiago/mei-br)** — Hub determinístico, offline e zero-PII para MEI e ME no Brasil (LC 123/2006, LC 238/2026 e CGSN 196/198) em PWA, CLI, API REST e MCP.
* **[`vstiago/estudante-br`](https://github.com/vstiago/estudante-br)** — Plataforma 100% offline e zero-PII para estudantes (SISU, Cotas, FIES, ProUni, Técnico/CNCT, Básica/IDEB, Pós/Sucupira, Estágio e Meia-Entrada).
* **[`vstiago/saude-br`](https://github.com/vstiago/saude-br)** — Hub offline e zero-PII (`v0.9.2`, 32 módulos em 5 categorias, 30 tools MCP, estritamente não médico) para acesso ao SUS, ANVISA/CMED, Farmácia Popular, receitas/controlados, TFD, OPM/SIGTAP, CONITEC/PCDT, importação PF, planos ANS (Rol TUSS/DUT e operadoras), PNI 2026 e direitos do paciente.
* **[`vstiago/campo-br`](https://github.com/vstiago/campo-br)** — Hub offline e zero-PII (`v0.7.0`, 26 módulos PWA, 26 tools MCP) para o produtor rural: Raio-X, ZARC 2026/27, FUNRURAL, Reforma Tributária no campo, Plano Safra/PROAGRO, ITR/VTN, IRPF/LCDPR, Segurado Especial, Trabalho Rural e PNAE/PAA.
* **[`vstiago/atlas-risco-br`](https://github.com/vstiago/atlas-risco-br)** — Motor determinístico, local-first e servidor MCP (SDK v2) para risco climático e de desastres no Brasil (`GeoParquet 1.1` / `DuckDB` + alertas CEMADEN/INMET).

## License & Data Attribution

Code is licensed under the **MIT License**. Compiled data packs preserve explicit source provenance and attribution for **IBGE**, **CEMADEN/MCTI**, **SGB/CPRM**, **ANA/SNIRH**, **ANM/SIGBM**, **MIDR/SEDEC & CEPED/UFSC**, **AdaptaBrasil MCTI / INPE**, **Diário Oficial da União (DOU / gov.br MIDR)**, **CNES/DataSUS**, **INEP**, **INMET**, **INPE Queimadas**, and **Open-Meteo**.
