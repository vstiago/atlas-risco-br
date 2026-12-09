# Guia de Publicação — PyPI, Official MCP Registry & Diretórios (`v0.2.1`)

Este repositório já está pré-configurado com empacotamento zero-bloat (`~130 KB`), manifestos de registro MCP e workflow CI/CD via **GitHub Actions OIDC** (sem necessidade de copiar tokens de longa duração).

---

## 1. Configuração Única: PyPI Trusted Publisher (OIDC)

Antes de publicar a primeira tag `v0.2.1`, cadastre o Trusted Publisher na sua conta do [PyPI](https://pypi.org/manage/account/publishing/) *(se o projeto `atlas-risco-br` ainda não existir no PyPI, use "Add a new pending publisher")*:

| Campo no PyPI | Valor exato |
|---|---|
| **PyPI Project Name** | `atlas-risco-br` |
| **Owner** | `vstiago` |
| **Repository name** | `atlas-risco-br` |
| **Workflow name** | `release.yml` |
| **Environment name** | `pypi` |

Verificação rápida:
- No GitHub (`Settings → Environments`), você pode opcionalmente criar o environment `pypi` com proteção por tag/branch `main` ou revisão manual.
- O pacote roda via `pypa/gh-action-pypi-publish@release/v1` em [.github/workflows/release.yml](../.github/workflows/release.yml).

---

## 2. Disparando um Release (`PyPI` + `Official MCP Registry`)

Toda tag semântica `vX.Y.Z` (ex.: `v0.2.1`) dispara automaticamente os 3 estágios de [.github/workflows/release.yml](../.github/workflows/release.yml):

1. **`build`**: confere alinhamento entre `pyproject.toml`, `src/atlas_risco/__init__.py`, `server.json`, `README.md` (`<!-- mcp-name: io.github.vstiago/atlas-risco-br -->`) e tag Git; roda `ruff`, `mypy` + `pytest`; e garante artefatos `< 1 MB` via `uv build`.
2. **`publish-pypi`**: publica o wheel (`~133 KB`) e o source tarball (`~116 KB`) em `https://pypi.org/project/atlas-risco-br/`.
3. **`publish-mcp-registry`**: baixa o `mcp-publisher` (`v1.8.23`) com verificação **Sigstore (`cosign`)**, autentica por `github-oidc` (`io.github.vstiago/*`) e registra [server.json](../server.json) em `https://registry.modelcontextprotocol.io/`.

Comandos locais para criar o release quando o Trusted Publisher no PyPI estiver configurado:

```bash
git checkout main
git pull
git tag v0.2.1
git push origin v0.2.1
```

> **Nota:** Tags de snapshot de dados (`data-v2026.12.06`) não disparam `release.yml` — apenas tags `v*`.

---

## 3. Verificação e Diretórios MCP Secundários

Depois que a action `Release to PyPI & Official MCP Registry` concluir:

1. **Testar instalação zero-config com `uvx`:**
   ```bash
   uvx --from atlas-risco-br risco status
   uvx --from atlas-risco-br risco check --cep 25685-000 --live-alerts
   uvx atlas-risco-br   # inicia o servidor MCP via stdio
   ```
   Na primeira consulta online, o pacote baixa e valida automaticamente o `national-core.zip` (`~11 MB`) em `~/.local/share/atlas-risco-br/pilot/`.

2. **Conferir o Official MCP Registry (sincroniza com GitHub MCP Registry & PulseMCP):**
   ```bash
   curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.vstiago/atlas-risco-br" | jq .
   ```

3. **Glama (`https://glama.ai/mcp/servers`):**
   - O arquivo [glama.json](../glama.json) já declara `vstiago` como maintainer. Acesse **Add Server** com `https://github.com/vstiago/atlas-risco-br` e depois **Claim ownership** autenticado no GitHub como `@vstiago`.

4. **mcp.so (`https://mcp.so/submit`):**
   - Submeta o repositório `https://github.com/vstiago/atlas-risco-br` com nome `atlas-risco-br` e comando `uvx atlas-risco-br`.

5. **Smithery (`https://smithery.ai`):**
   - O arquivo [smithery.yaml](../smithery.yaml) declara o comando `uvx atlas-risco-br` (`stdio`) e as opções `offline` e `statesDir`. Acesse **Add Server / Import GitHub Repo** informando `vstiago/atlas-risco-br`.

6. **Awesome Lists (opcional):**
   - Abra um PR adicionando `vstiago/atlas-risco-br` em repositórios comunitários como `punkpeye/awesome-mcp-servers` (categoria GIS / Climate / Government Open Data).
