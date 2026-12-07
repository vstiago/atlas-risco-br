"""Unit and integration tests for WBS 11.1 (AdaptaBrasil) & WBS 11.2 (DOU Portarias)."""

from __future__ import annotations

from pathlib import Path

import duckdb

from atlas_risco.constants import PILOT_CODES
from atlas_risco.etl.adaptabrasil import (
    ADAPTA_COLUMN_TYPES,
    enrich_municipalities_with_adaptabrasil,
    normalize_adaptabrasil_value,
)


def test_normalize_adaptabrasil_value_sentinels() -> None:
    assert normalize_adaptabrasil_value(0.58419, "Alto") == (0.5842, "Alto")
    assert normalize_adaptabrasil_value(0.0, "Muito baixo") == (0.0, "Muito baixo")
    assert normalize_adaptabrasil_value(999, "Dado indisponível") == (None, None)
    assert normalize_adaptabrasil_value(None, "Alto") == (None, None)
    assert normalize_adaptabrasil_value(True, "Alto") == (None, None)
    assert normalize_adaptabrasil_value(float("nan"), "Alto") == (None, None)


def test_enrich_municipalities_with_adaptabrasil_idempotent(tmp_path: Path) -> None:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL spatial; LOAD spatial;")
    muni_pq = tmp_path / "municipalities_br.parquet"
    con.execute(
        """
        CREATE TABLE m_src AS
        SELECT 3303906 AS code_muni, 'Petrópolis' AS name_muni, 'RJ' AS uf,
               TRUE AS is_pilot, TRUE AS has_sgb_mapping, TRUE AS has_bater_mapping,
               278881 AS censo_2022_population, 100000 AS censo_2022_households,
               5000 AS est_pop_high_risk, 1500 AS est_dom_high_risk,
               -43.1786 AS centroid_lon, -22.505 AS centroid_lat,
               {'xmin': -43.3, 'ymin': -22.6, 'xmax': -43.0, 'ymax': -22.4} AS bbox,
               ST_MakeEnvelope(-43.3, -22.6, -43.0, -22.4) AS geom
        """
    )
    con.execute(f"COPY m_src TO '{muni_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)")

    override = {
        3303906: {
            "adapta_landslide_present": 0.72,
            "adapta_landslide_present_class": "Alto",
            "adapta_landslide_2030_opt": 0.76,
            "adapta_landslide_2030_pess": 0.81,
            "adapta_landslide_2050_opt": 0.82,
            "adapta_landslide_2050_opt_class": "Muito alto",
            "adapta_landslide_2050_pess": 0.89,
            "adapta_landslide_2050_pess_class": "Muito alto",
            "adapta_flood_present": 0.65,
            "adapta_flood_present_class": "Alto",
            "adapta_flood_2030_opt": 0.69,
            "adapta_flood_2030_pess": 0.73,
            "adapta_flood_2050_opt": 0.74,
            "adapta_flood_2050_opt_class": "Alto",
            "adapta_flood_2050_pess": 0.80,
            "adapta_flood_2050_pess_class": "Muito alto",
            "adapta_drought_present": 0.25,
            "adapta_drought_present_class": "Baixo",
            "adapta_drought_2030_opt": 0.30,
            "adapta_drought_2030_pess": 0.35,
            "adapta_drought_2050_opt": 0.34,
            "adapta_drought_2050_opt_class": "Médio",
            "adapta_drought_2050_pess": 0.42,
            "adapta_drought_2050_pess_class": "Médio",
        }
    }

    res1 = enrich_municipalities_with_adaptabrasil(muni_pq, tmp_path / "cache", table_override=override)
    assert res1["row_count"] == 1
    assert res1["adaptabrasil_matched"] == 1
    assert res1["columns_added"] == len(ADAPTA_COLUMN_TYPES)

    # Re-running must be idempotent without duplicate columns
    res2 = enrich_municipalities_with_adaptabrasil(muni_pq, tmp_path / "cache", table_override=override)
    assert res2["row_count"] == 1
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{muni_pq}')").fetchall()]
    assert len(cols) == len(set(cols))
    assert "adapta_landslide_2050_pess" in cols


def test_pilot_municipalities_have_real_adaptabrasil_scores(pilot_data_dir: Path) -> None:
    muni_pq = pilot_data_dir / "municipalities_br.parquet"
    con = duckdb.connect(":memory:")
    total = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{muni_pq}')").fetchone()[0])
    assert total >= 5570

    rows = con.execute(
        f"""
        SELECT code_muni, adapta_landslide_present, adapta_landslide_2050_pess,
               adapta_flood_present, adapta_flood_2050_pess,
               adapta_drought_present, adapta_drought_2050_pess
        FROM read_parquet('{muni_pq}')
        WHERE is_pilot
        """
    ).fetchall()
    assert len(rows) == len(PILOT_CODES)
    for cm, l0, l50, f0, f50, d0, d50 in rows:
        for val in (l0, l50, f0, f50, d0, d50):
            assert val is not None, f"Missing AdaptaBrasil score for pilot {cm}"
            assert 0.0 <= float(val) <= 1.0


def test_dou_portaria_parsers_and_s2id_merge(tmp_path: Path, monkeypatch) -> None:
    from atlas_risco.etl import dou_portarias as dp

    lookup = {
        ("PA", "IGARAPE-MIRI"): (1503309, "Igarapé-Miri", "PA"),
        ("PA", "PORTEL"): (1505809, "Portel", "PA"),
        ("SP", "GUAPIARA"): (3517604, "Guapiara", "SP"),
        ("RS", "PORTO ALEGRE"): (4314902, "Porto Alegre", "RS"),
    }

    # 1. Signed SEI/MIDR PDF text extraction (including \x00 'ti' ligature seen in real PDFs)
    class _FakePage:
        def __init__(self, text: str) -> None:
            self._t = text

        def extract_text(self) -> str:
            return self._t

    class _FakeReader:
        def __init__(self, _stream) -> None:
            self.pages = [
                _FakePage(
                    "Ministério da Integração e do Desenvolvimento Regional\n"
                    "Portaria Nº 4202, de 27 de novembro de 2026\n"
                    "UF Município Desastre Decreto Data Processo\n"
                    "PA Igarapé-Miri Es\x00agem – 1.4.1.1.0 184 19/11/2026 59051.049059/2026-91\n"
                    "PA Portel Es\x00agem – 1.4.1.1.0 6.006 10/11/2026 59051.048963/2026-89\n"
                )
            ]

    monkeypatch.setattr(dp, "PdfReader", _FakeReader)
    pdf_recs = dp.parse_signed_portaria_pdf(
        b"%PDF-1.4\n%%EOF", "https://www.gov.br/mdr/Portaria4202.pdf", lookup
    )
    assert len(pdf_recs) == 2
    assert pdf_recs[0]["code_muni"] == 1503309
    assert pdf_recs[0]["cobrade_code"] == "14110"
    assert pdf_recs[0]["tipologia"] == "Estiagem"
    assert pdf_recs[0]["event_date"] == "2026-11-19"
    assert pdf_recs[0]["register_date"] == "2026-11-27"
    assert pdf_recs[0]["portaria_dou"] == "Portaria nº 4202 (2026-11-27)"

    # 2. Direct in.gov.br HTML parser
    dou_html = """
    <div class="texto-dou">
      <p>PORTARIA Nº 4.300, DE 03 DE DEZEMBRO DE 2026</p>
      <p>RS Porto Alegre Inundações – 1.2.1.0.0 99 01/12/2026 59051.000123/2026-01</p>
    </div>
    """
    html_recs = dp.parse_dou_portaria_html(
        dou_html, "https://www.in.gov.br/web/dou/-/portaria-n-4300", lookup
    )
    assert len(html_recs) == 1
    assert html_recs[0]["code_muni"] == 4314902
    assert html_recs[0]["cobrade_code"] == "12100"

    # 3. Gov.br/mdr bulletin prose fallback parser
    bulletin_html = """
    <html><body>
    <span>Publicado em 02/12/2026</span>
    <div id="parent-fieldname-text">
      <p>O MIDR reconheceu a situação de emergência na cidade paulista de Guapiara, castigada por fortes chuvas.</p>
      <p><a href="https://www.gov.br/mdr/Portaria4214.pdf">Portaria n.º 4.214</a></p>
    </div>
    </body></html>
    """
    b_parsed = dp.parse_midr_bulletin_html(
        bulletin_html, "https://www.gov.br/mdr/pt-br/noticias/guapiara", lookup
    )
    assert b_parsed["pub_date"] == "2026-12-02"
    assert len(b_parsed["records"]) == 1
    assert b_parsed["records"][0]["code_muni"] == 3517604
    assert b_parsed["records"][0]["cobrade_code"] == "13214"

    # 4. Idempotent S2iD Parquet merge
    con = duckdb.connect(":memory:")
    muni_pq = tmp_path / "municipalities_br.parquet"
    s2id_pq = tmp_path / "s2id_history_br.parquet"
    con.execute(
        f"""
        COPY (
            SELECT 3517604 AS code_muni, 'Guapiara' AS name_muni, 'SP' AS uf
        ) TO '{muni_pq}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"""
        COPY (
            SELECT 'OLD_1' AS protocol_s2id, 3517604 AS code_muni, 'Guapiara' AS name_muni, 'SP' AS uf,
                   DATE '2024-01-10' AS event_date, DATE '2024-01-20' AS register_date,
                   2024 AS year, '13214' AS cobrade_code, 'Chuvas Intensas' AS tipologia,
                   'Meteorológico' AS disaster_group, 'Reconhecido' AS status,
                   0 AS deaths, 0 AS injured, 0 AS homeless_desabrigados, 0 AS displaced_desalojados
        ) TO '{s2id_pq}' (FORMAT PARQUET)
        """
    )
    m1 = dp.merge_dou_into_s2id_parquet(
        s2id_pq, muni_pq, tmp_path / "cache", records=b_parsed["records"]
    )
    m2 = dp.merge_dou_into_s2id_parquet(
        s2id_pq, muni_pq, tmp_path / "cache", records=b_parsed["records"]
    )
    assert m1["total_rows"] == 2 and m1["dou_portaria_rows"] == 1
    assert m2["total_rows"] == 2 and m2["dou_portaria_rows"] == 1


def test_dou_multiparagraph_single_state_bulletin_and_dateline_strip() -> None:
    from atlas_risco.etl.dou_portarias import parse_midr_bulletin_html

    lookup = {
        ("PB", "DAMIAO"): (2505402, "Damião", "PB"),
        ("PB", "LIVRAMENTO"): (2508505, "Livramento", "PB"),
        ("PB", "PATOS"): (2510808, "Patos", "PB"),
        ("DF", "BRASILIA"): (5300108, "Brasília", "DF"),
    }
    html = """
    <html><body>
    <span>Publicado em 02/12/2026</span>
    <div id="parent-fieldname-text">
      <div property="rnews:articleBody">
        <p>Brasília (DF) - O MIDR reconheceu emergência em cidades da Paraíba afetadas pela estiagem.</p>
        <p><a href="https://www.gov.br/mdr/PortariaAssinada4212.pdf">Portaria n.º 4.212</a></p>
        <p>Estão na lista os municípios de Damião, Livramento e Patos para apoio imediato.</p>
        <div><p>Como solicitar recursos</p></div>
      </div>
    </div>
    </body></html>
    """
    parsed = parse_midr_bulletin_html(html, "https://www.gov.br/mdr/pt-br/noticias/pb-estiagem", lookup)
    codes = sorted(r["code_muni"] for r in parsed["records"])
    assert codes == [2505402, 2508505, 2510808]
    assert all(r["cobrade_code"] == "14110" and r["portaria_dou"] == "Portaria nº 4212" for r in parsed["records"])


