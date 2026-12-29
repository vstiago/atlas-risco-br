"""Zero-PII local geocoder: offline CNEFE 2022 CEP centroids + optional geocodebr adapter."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import duckdb

from atlas_risco.models import ResolvedLocation


def _optional_h3_r7(lat: float, lon: float) -> str | None:
    try:
        import h3  # type: ignore[import-not-found]

        return str(h3.latlng_to_cell(lat, lon, 7))
    except Exception:
        return None


def normalize_cep(cep: str) -> str:
    digits = re.sub(r"\D", "", cep or "")
    if len(digits) != 8:
        raise ValueError(f"CEP inválido '{cep}': informe 8 dígitos (ex.: 25685-000).")
    return digits


def resolve_coordinates(
    con: duckdb.DuckDBPyConnection,
    data_dir: Path,
    lat: float,
    lon: float,
) -> ResolvedLocation:
    """Resolve (lat, lon) strictly offline against municipalities_br.parquet."""
    muni_pq = data_dir / "municipalities_br.parquet"
    row = con.execute(
        f"""
        SELECT code_muni, name_muni, uf
        FROM read_parquet('{muni_pq}')
        WHERE bbox.xmin <= ? AND bbox.xmax >= ?
          AND bbox.ymin <= ? AND bbox.ymax >= ?
          AND ST_Intersects(geom, ST_Point(?, ?))
        LIMIT 1
        """,
        [lon, lon, lat, lat, lon, lat],
    ).fetchone()

    if row is None:
        row = con.execute(
            f"""
            SELECT code_muni, name_muni, uf
            FROM read_parquet('{muni_pq}')
            ORDER BY ST_Distance(geom, ST_Point(?, ?)) ASC
            LIMIT 1
            """,
            [lon, lat],
        ).fetchone()

    if row is None:
        raise ValueError("Nenhuma malha municipal carregada para resolver coordenadas.")

    return ResolvedLocation(
        lat=float(lat),
        lon=float(lon),
        precision="exact_coordinates",
        uncertainty_radius_m=0.0,
        uncertainty_warning=None,
        code_muni=int(row[0]),
        name_muni=str(row[1]),
        uf=str(row[2]),
        h3_r7=_optional_h3_r7(lat, lon),
    )


def resolve_cep(
    con: duckdb.DuckDBPyConnection,
    data_dir: Path,
    cep: str,
    *,
    cep_files: list[Path] | None = None,
) -> ResolvedLocation:
    """Resolve 8-digit Brazilian CEP offline via local CNEFE 2022 CEP centroids."""
    clean_cep = normalize_cep(cep)
    candidates = [
        p
        for p in (cep_files if cep_files is not None else [data_dir / "cep_centroids_pilot.parquet"])
        if p.exists()
    ]
    if not candidates:
        raise FileNotFoundError(f"Nenhum arquivo de CEPs encontrado (buscado em {data_dir}).")

    files_sql = ", ".join(f"'{p}'" for p in candidates)
    row = con.execute(
        f"""
        SELECT cep, code_muni, name_muni, uf, lon, lat, spread_radius_m, address_count, is_general_cep, h3_r7
        FROM read_parquet([{files_sql}], union_by_name=true)
        WHERE cep = ?
        LIMIT 1
        """,
        [clean_cep],
    ).fetchone()

    if row is None:
        raise LookupError(
            f"CEP {clean_cep[:5]}-{clean_cep[5:]} não encontrado nos pacotes locais instalados (CNEFE 2022). "
            "Baixe o pacote do estado com `risco dados baixar --uf <UF>` ou informe --lat/--lon."
        )

    _, code_muni, name_muni, uf, lon, lat, spread_m, addr_count, is_general, h3_r7 = row
    spread = float(spread_m or 150.0)
    if bool(is_general):
        return ResolvedLocation(
            lat=float(lat),
            lon=float(lon),
            precision="general_municipality_cep",
            uncertainty_radius_m=spread,
            uncertainty_warning=(
                f"CEP geral ou de alta dispersão ({clean_cep[:5]}-{clean_cep[5:]}, raio ~{int(spread)} m, "
                f"{int(addr_count)} endereços): não permite afirmar interseção pontual em encosta/setor. "
                "Informe coordenadas exatas ou endereço completo."
            ),
            code_muni=int(code_muni),
            name_muni=str(name_muni),
            uf=str(uf),
            h3_r7=str(h3_r7) if h3_r7 else _optional_h3_r7(float(lat), float(lon)),
        )

    eff_radius = max(150.0, spread)
    return ResolvedLocation(
        lat=float(lat),
        lon=float(lon),
        precision="cep_centroid",
        uncertainty_radius_m=eff_radius,
        uncertainty_warning=(
            f"Centroide de CEP CNEFE 2022 ({int(addr_count)} endereços, dispersão ~{int(spread)} m): "
            f"aplicado raio mínimo de incerteza de {int(eff_radius)} m ao redor do centroide."
        ),
        code_muni=int(code_muni),
        name_muni=str(name_muni),
        uf=str(uf),
        h3_r7=str(h3_r7) if h3_r7 else _optional_h3_r7(float(lat), float(lon)),
    )


def resolve_address_local(
    con: duckdb.DuckDBPyConnection,
    data_dir: Path,
    address: str,
) -> ResolvedLocation:
    """Resolve free-form Brazilian street address strictly offline via optional geocodebr."""
    try:
        import geocodebr  # type: ignore[import-not-found]
        import pyarrow as pa  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Geocodificação de logradouros exige o extra opcional local `[geocode]`: "
            'instale com `uv add "atlas-risco-br[geocode]"` ou informe `--cep` / `--lat --lon`.'
        ) from exc

    # Parse heuristic "Logradouro, numero - Bairro, Municipio - UF, CEP"
    parts = [p.strip() for p in re.split(r"[,;-]+", address) if p.strip()]
    logradouro = parts[0] if parts else address
    numero = None
    cep = None
    uf = None
    municipio = None

    m_cep = re.search(r"\b(\d{5}-?\d{3})\b", address)
    if m_cep:
        cep = m_cep.group(1)
    m_num = re.search(r"\b(\d{1,5})\b", parts[1] if len(parts) > 1 else "")
    if m_num:
        numero = m_num.group(1)
    m_uf = re.search(
        r"\b(AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)\b",
        address.upper(),
    )
    if m_uf:
        uf = m_uf.group(1)
    if len(parts) >= 2 and not uf:
        municipio = parts[-1]
    elif len(parts) >= 3 and uf:
        municipio = parts[-2]

    tbl = pa.table(
        {
            "estado": [uf or ""],
            "municipio": [municipio or ""],
            "logradouro": [logradouro],
            "numero": [numero or ""],
            "cep": [cep or ""],
        }
    )
    campos = geocodebr.definir_campos(
        estado="estado",
        municipio="municipio",
        logradouro="logradouro",
        numero="numero",
        cep="cep",
    )
    res: Any = geocodebr.geocode(tbl, campos_endereco=campos, verboso=False, cache=True)
    d = res.to_pydict()
    lats = d.get("lat") or []
    lons = d.get("lon") or []
    if not lats or lats[0] is None or lons[0] is None:
        raise LookupError(f"Não foi possível geocodificar localmente o endereço: {address}")

    loc = resolve_coordinates(con, data_dir, float(lats[0]), float(lons[0]))
    prec_raw = str((d.get("precisao") or [""])[0]).lower()
    is_exact = "numero" in prec_raw
    return ResolvedLocation(
        lat=loc.lat,
        lon=loc.lon,
        precision="cnefe_house_number" if is_exact else "cnefe_street",
        uncertainty_radius_m=30.0 if is_exact else 150.0,
        uncertainty_warning=None
        if is_exact
        else "Precisão ao nível de logradouro (CNEFE/geocodebr): aplicado raio de incerteza de 150 m.",
        code_muni=loc.code_muni,
        name_muni=loc.name_muni,
        uf=loc.uf,
        h3_r7=loc.h3_r7,
    )
