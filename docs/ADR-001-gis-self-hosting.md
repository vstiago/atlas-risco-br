# ADR-001: Auto-hospedagem de assets GIS no GitHub Pages (vs. PyPI Wheel & DuckDB-Wasm)

- **Status:** Aceito (ECO-WBS 4.3 · 2026-12-16)
- **Contexto:** O painel web estático do `atlas-risco-br` utilizava `unpkg.com` para carregar `maplibre-gl@4.7.1` (`CSS` + `JS`) e `pmtiles@3.2.0`, enquanto o runtime analítico `@duckdb/duckdb-wasm@1.29.0` e os tiles cartográficos dependem de origens externas configuradas na CSP.

## Restrições Técnicas

1. **Limite de tamanho de distribuição PyPI (`< 1 MB`):** O workflow `.github/workflows/release.yml` exige que tanto o `wheel` quanto o `sdist` de `atlas-risco-br` permaneçam estritamente abaixo de `1_000_000` bytes para manter a instalação rápida via `uvx atlas-risco-br` e `pip`. O pacote atual já ocupa ~865 KB, restando apenas ~135 KB de margem. Embutir `maplibre-gl` e `pmtiles` (`920.359 B` brutos / `~233 KB` comprimidos) dentro de `src/atlas_risco/web/static/` ultrapassaria o teto de 1 MB.
2. **Privacidade e Zero-Rastreamento em Runtime:** Depender de múltiplos CDNs para o núcleo visual do mapa introduz superfície desnecessária de terceiros em produção no GitHub Pages e impede remoção de `https://unpkg.com` da política CSP.
3. **Invariante de compatibilidade do exportador:** Chamadas locais `risco export-web` sem `--vendor-gis-dir` precisam continuar funcionais em modo offline / desenvolvimento sem exigir acesso à rede durante os testes unitários.

## Decisão

Adotar **auto-hospedagem exclusiva no estágio de build do GitHub Pages** (`pages.yml` + `risco export-web --vendor-gis-dir vendor_gis`):

1. **Pinagem SHA-256 em build time (Pages only):** `.github/workflows/pages.yml` baixa `maplibre-gl@4.7.1` (`maplibre-gl.css`, `maplibre-gl.js`) e `pmtiles@3.2.0` (`pmtiles.js`) com fallback entre `unpkg.com` e `cdn.jsdelivr.net`, validando cada arquivo por SHA-256 antes de acionar `risco export-web --vendor-gis-dir vendor_gis`.
2. **Estágio verificado em `exporter.py`:** Quando `--vendor-gis-dir` é informado, `export_static_site` valida novamente os 3 digests SHA-256, copia os ativos para `site/vendor/gis/`, reescreve `site/index.html` para `./vendor/gis/...` e remove todas as ocorrências de `https://unpkg.com` da diretiva CSP (`script-src`, `style-src`, `connect-src`).
3. **Sem impacto no PyPI wheel/sdist:** Nenhum ativo GIS terceirizado é versionado dentro de `src/atlas_risco/web/static/`, preservando wheel e sdist abaixo de `1_000_000` bytes.

## Exceções Explícitas Documentadas

- **`@duckdb/duckdb-wasm@1.29.0` (CDN `https://cdn.jsdelivr.net`):** Os binários `.wasm` + workers totalizam ~35–40 MiB e não podem ser distribuídos via PyPI nem embutidos no pacote sem violar os limites de empacotamento; portanto permanecem explicitamente permitidos na CSP (`script-src` com `'wasm-unsafe-eval'` e `connect-src`) apenas para consultas GeoParquet client-side.
- **Tiles cartográficos (`tiles.openfreemap.org`, `tile.openstreetmap.org`):** Permanecem na CSP apenas para fontes, sprites e tiles vetoriais/raster do mapa base no navegador.
- **Dados meteorológicos públicos (INMET, CEMADEN, INPE, Open-Meteo):** **Não** integram a CSP do navegador no GitHub Pages — são pré-coletados em build time pelo workflow agendado a cada 3 horas (`--refresh-live`, usando apenas centroides IBGE municipais) e servidos estaticamente via `'self'` (`data/live_national.json` e `data/live_<cm>.json`).

## Consequências e Procedimento de Atualização

- Para atualizar `maplibre-gl` ou `pmtiles`:
  1. Atualizar a versão e os hashes SHA-256 em `VENDORED_GIS_FILES` (`src/atlas_risco/web/exporter.py`), `src/atlas_risco/web/static/index.html` e `.github/workflows/pages.yml`.
  2. Validar `uv run pytest` e verificar que `! grep -q "unpkg.com" site/index.html` no job `pages.yml`.
