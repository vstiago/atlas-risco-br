"""Verifica consistência da versão e metadados do Official MCP Registry em todo o repositório."""

from __future__ import annotations

import sys
from pathlib import Path

from ecobr_kit.versions import VersionCheckConfig, check_project_versions

ROOT_DIR = Path(__file__).resolve().parents[1]


def main() -> int:
    config = VersionCheckConfig(
        root=ROOT_DIR,
        init_file_rel="src/atlas_risco/__init__.py",
        mcp_server_rel=None,
        server_json_rel="server.json",
        expected_mcp_name="io.github.vstiago/atlas-risco-br",
        glama_json_rel="glama.json",
        expected_maintainer="vstiago",
        readme_rel="README.md",
        require_mcp_name_in_readme=True,
        extra_regex_checks={
            "src/atlas_risco/web/static/llms.txt": r"Pacote PyPI:\s*`atlas-risco-br`\s*\(`v([^`,]+)`",
        },
    )
    errors = check_project_versions(config)
    if errors:
        for err in errors:
            print(f"ERRO: {err}", file=sys.stderr)
        return 1
    print("OK: todas as versões e metadados MCP estão sincronizados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
