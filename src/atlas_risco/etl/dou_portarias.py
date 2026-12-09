"""DOU / SEDEC-MIDR current-year recognition Portaria parser & S2iD merger."""

from __future__ import annotations

import concurrent.futures
import hashlib
import html as html_lib
import io
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
from pypdf import PdfReader

from atlas_risco.constants import strip_accents
from atlas_risco.etl.build_pilot import _sha256_file
from atlas_risco.http_client import fetch_bytes

MIDR_NOTICIAS_URL = "https://www.gov.br/mdr/pt-br/noticias"

PORTUGUESE_MONTHS: dict[str, int] = {
    "JANEIRO": 1,
    "FEVEREIRO": 2,
    "MARCO": 3,
    "MARÇO": 3,
    "ABRIL": 4,
    "MAIO": 5,
    "JUNHO": 6,
    "JULHO": 7,
    "AGOSTO": 8,
    "SETEMBRO": 9,
    "OUTUBRO": 10,
    "NOVEMBRO": 11,
    "DEZEMBRO": 12,
}

STATE_NAME_TO_UF: dict[str, str] = {
    "ACRE": "AC",
    "ALAGOAS": "AL",
    "AMAPA": "AP",
    "AMAZONAS": "AM",
    "BAHIA": "BA",
    "CEARA": "CE",
    "DISTRITO FEDERAL": "DF",
    "ESPIRITO SANTO": "ES",
    "GOIAS": "GO",
    "MARANHAO": "MA",
    "MATO GROSSO DO SUL": "MS",
    "MATO GROSSO": "MT",
    "MINAS GERAIS": "MG",
    "PARA": "PA",
    "PARAIBA": "PB",
    "PARANA": "PR",
    "PERNAMBUCO": "PE",
    "PIAUI": "PI",
    "RIO DE JANEIRO": "RJ",
    "RIO GRANDE DO NORTE": "RN",
    "RIO GRANDE DO SUL": "RS",
    "RONDONIA": "RO",
    "RORAIMA": "RR",
    "SANTA CATARINA": "SC",
    "SAO PAULO": "SP",
    "SERGIPE": "SE",
    "TOCANTINS": "TO",
}

STATE_DEMONYM_TO_UF: dict[str, str] = {
    "ACREAN": "AC",
    "ALAGOAN": "AL",
    "AMAPAENS": "AP",
    "AMAZONENS": "AM",
    "BAIAN": "BA",
    "CEARENS": "CE",
    "BRASILIENS": "DF",
    "CAPIXAB": "ES",
    "GOIAN": "GO",
    "MARANHENS": "MA",
    "SUL-MATO-GROSSENS": "MS",
    "MATO-GROSSENS": "MT",
    "MINEIR": "MG",
    "PARAENS": "PA",
    "PARAIBAN": "PB",
    "PARANAENS": "PR",
    "PERNAMBUCAN": "PE",
    "PIAUIENS": "PI",
    "FLUMINENS": "RJ",
    "POTIGUAR": "RN",
    "NORTE-RIO-GRANDENS": "RN",
    "GAUCH": "RS",
    "RONDONIENS": "RO",
    "RORAIMENS": "RR",
    "CATARINENS": "SC",
    "PAULIST": "SP",
    "SERGIPAN": "SE",
    "TOCANTINENS": "TO",
}

COBRADE_TO_METADATA: dict[str, tuple[str, str]] = {
    "14110": ("Estiagem", "Climatológico"),
    "14120": ("Seca", "Climatológico"),
    "14131": ("Incêndio Florestal", "Climatológico"),
    "12100": ("Inundações", "Hidrológico"),
    "12200": ("Enxurradas", "Hidrológico"),
    "12300": ("Alagamentos", "Hidrológico"),
    "11321": ("Deslizamentos", "Geológico"),
    "11331": ("Corrida de Massa", "Geológico"),
    "11410": ("Erosão", "Geológico"),
    "13213": ("Granizo", "Meteorológico"),
    "13214": ("Chuvas Intensas", "Meteorológico"),
    "13215": ("Vendaval", "Meteorológico"),
    "13111": ("Ciclone", "Meteorológico"),
}


def load_muni_lookup(muni_pq: Path) -> dict[tuple[str, str], tuple[int, str, str]]:
    """Build normalized {(UF, STRIPPED_NAME): (code_muni, official_name, UF)} map."""
    con = duckdb.connect(":memory:")
    rows = con.execute(
        f"SELECT CAST(code_muni AS INTEGER), name_muni, uf FROM read_parquet('{muni_pq}')"
    ).fetchall()
    out: dict[tuple[str, str], tuple[int, str, str]] = {}
    for cm, nm, uf in rows:
        uf_u = str(uf or "").strip().upper()
        nm_s = str(nm or "").strip()
        norm = strip_accents(nm_s)
        if uf_u and norm:
            out[(uf_u, norm)] = (int(cm), nm_s, uf_u)
    return out


def normalize_cobrade_and_tipologia(
    text_or_tipologia: str | None,
    cobrade_raw: str | None = None,
) -> tuple[str, str, str]:
    """Map COBRADE digits or disaster keywords into (cobrade_code, tipologia, disaster_group)."""
    digits = re.sub(r"\D", "", cobrade_raw or "")
    if len(digits) == 5 and digits in COBRADE_TO_METADATA:
        tip, grp = COBRADE_TO_METADATA[digits]
        return digits, tip, grp

    cleaned = (text_or_tipologia or "").replace("\x00", "ti")
    t = strip_accents(cleaned)
    m_code = re.search(r"(\d\.\d\.\d\.\d\.\d|\b\d{5}\b)", cleaned)
    if m_code:
        cd = re.sub(r"\D", "", m_code.group(1))
        if cd in COBRADE_TO_METADATA:
            tip, grp = COBRADE_TO_METADATA[cd]
            return cd, tip, grp

    if "ESTIAGEM" in t:
        return "14110", "Estiagem", "Climatológico"
    if "SECA" in t:
        return "14120", "Seca", "Climatológico"
    if "ENXURRADA" in t:
        return "12200", "Enxurradas", "Hidrológico"
    if "INUNDAC" in t or "ENCHENTE" in t:
        return "12100", "Inundações", "Hidrológico"
    if "ALAGAM" in t:
        return "12300", "Alagamentos", "Hidrológico"
    if "DESLIZ" in t or "MOVIMENTO DE MASSA" in t or "SOTERRAM" in t:
        return "11321", "Deslizamentos", "Geológico"
    if "VENDAVAL" in t or "CICLONE" in t or "TORNADO" in t:
        return "13215", "Vendaval", "Meteorológico"
    if "GRANIZO" in t:
        return "13213", "Granizo", "Meteorológico"
    if "INCENDIO" in t or "QUEIMADA" in t:
        return "14131", "Incêndio Florestal", "Climatológico"
    if "EROS" in t:
        return "11410", "Erosão", "Geológico"
    return "13214", "Chuvas Intensas", "Meteorológico"


def _parse_pt_date_to_iso(text: str | None) -> str | None:
    if not text:
        return None
    m_num = re.search(r"(\d{2})/(\d{2})/(\d{4})", text)
    if m_num:
        dd, mm, yyyy = m_num.groups()
        return f"{yyyy}-{mm}-{dd}"
    m_pt = re.search(
        r"(\d{1,2})\s+de\s+([a-zA-ZçÇ]+)\s+de\s+(\d{4})",
        text,
        re.I,
    )
    if m_pt:
        dd_s, mon_raw, yyyy = m_pt.groups()
        mon = PORTUGUESE_MONTHS.get(strip_accents(mon_raw))
        if mon:
            return f"{yyyy}-{mon:02d}-{int(dd_s):02d}"
    return None


def _extract_portaria_header(text: str) -> tuple[str | None, str | None]:
    m = re.search(
        r"PORTARIA\s+(?:MIDR\s+)?N[º°o\.]*\s*([\d\.]+)(?:\s*,?\s*DE\s+([^\n.;]+?\d{4}))?",
        text,
        re.I,
    )
    if not m:
        return None, None
    num = m.group(1).replace(".", "").strip()
    dt_iso = _parse_pt_date_to_iso(m.group(2)) if m.group(2) else None
    label = f"Portaria nº {num}" + (f" ({dt_iso})" if dt_iso else "")
    return label, dt_iso


def _make_record(
    *,
    code_muni: int,
    name_muni: str,
    uf: str,
    event_date: str | None,
    register_date: str | None,
    cobrade_code: str,
    tipologia: str,
    disaster_group: str,
    protocol_s2id: str,
    portaria_dou: str | None,
    dou_url: str | None,
) -> dict[str, Any]:
    ref_dt = register_date or event_date or f"{datetime.now().year}-01-01"
    year = int(ref_dt[:4]) if ref_dt[:4].isdigit() else datetime.now().year
    return {
        "protocol_s2id": protocol_s2id,
        "code_muni": int(code_muni),
        "name_muni": name_muni,
        "uf": uf,
        "event_date": event_date or ref_dt,
        "register_date": ref_dt,
        "year": year,
        "cobrade_code": cobrade_code,
        "tipologia": tipologia,
        "disaster_group": disaster_group,
        "status": "Reconhecido",
        "deaths": 0,
        "injured": 0,
        "homeless_desabrigados": 0,
        "displaced_desalojados": 0,
        "record_source": "DOU_PORTARIA_MIDR",
        "portaria_dou": portaria_dou,
        "dou_url": dou_url,
    }


def _extract_structured_lines(
    text: str,
    *,
    source_url: str,
    muni_lookup: dict[tuple[str, str], tuple[int, str, str]],
    fallback_date: str | None = None,
) -> list[dict[str, Any]]:
    portaria_label, header_dt = _extract_portaria_header(text)
    reg_dt = header_dt or _parse_pt_date_to_iso(text) or fallback_date
    out: list[dict[str, Any]] = []

    row_pat = re.compile(
        r"^(AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)\s+"
        r"(.+?)\s+(\d{2}/\d{2}/\d{4})\s+(\d{5}\.\d+/\d{4}-\d{2})\s*$"
    )
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line.replace("\x00", "ti")).strip()
        if not line:
            continue
        m_row = row_pat.match(line)
        if not m_row:
            # Also handle lines where Decreto or another column appears between date & protocol
            m_alt = re.match(
                r"^(AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)\s+"
                r"(.+?)\s+(\d{2}/\d{2}/\d{4})\b.*?\b(\d{5}\.\d+/\d{4}-\d{2})\b",
                line,
            )
            if not m_alt:
                continue
            uf, middle, ev_dt_raw, proc = m_alt.groups()
        else:
            uf, middle, ev_dt_raw, proc = m_row.groups()

        ev_iso = _parse_pt_date_to_iso(ev_dt_raw)
        # Middle has "<Municipio> <Desastre – X.X.X.X.X> [Decreto]"
        uf_keys = sorted(
            (k[1] for k in muni_lookup if k[0] == uf),
            key=len,
            reverse=True,
        )
        mid_norm = strip_accents(middle)
        matched_muni: tuple[int, str, str] | None = None
        rest_after = middle
        for mk in uf_keys:
            if mid_norm.startswith(mk + " ") or mid_norm == mk:
                matched_muni = muni_lookup[(uf, mk)]
                rest_after = middle[len(mk) :].strip()
                break
        if matched_muni is None:
            continue

        cob, tip, grp = normalize_cobrade_and_tipologia(rest_after or middle)
        out.append(
            _make_record(
                code_muni=matched_muni[0],
                name_muni=matched_muni[1],
                uf=matched_muni[2],
                event_date=ev_iso,
                register_date=reg_dt or ev_iso,
                cobrade_code=cob,
                tipologia=tip,
                disaster_group=grp,
                protocol_s2id=proc.strip(),
                portaria_dou=portaria_label,
                dou_url=source_url,
            )
        )

    # Also match semicolon/dash prose form common in DOU Portaria text paragraphs:
    # "Município de <Nome> - <UF>" or "<Nome>/<UF> ... COBRADE ..."
    if not out:
        for uf, m_norm in sorted(muni_lookup, key=lambda kv: len(kv[1]), reverse=True):
            pat = re.compile(
                rf"\b{re.escape(m_norm)}\s*(?:-|/|–|\()\s*{uf}\b",
                re.I,
            )
            m_hit = pat.search(strip_accents(text))
            if m_hit:
                cm, nm, uf_u = muni_lookup[(uf, m_norm)]
                snippet = text[max(0, m_hit.start() - 120) : min(len(text), m_hit.end() + 200)]
                cob, tip, grp = normalize_cobrade_and_tipologia(snippet)
                p_num = re.sub(r"\D", "", portaria_label or "") or hashlib.md5(source_url.encode()).hexdigest()[:8]
                out.append(
                    _make_record(
                        code_muni=cm,
                        name_muni=nm,
                        uf=uf_u,
                        event_date=reg_dt,
                        register_date=reg_dt,
                        cobrade_code=cob,
                        tipologia=tip,
                        disaster_group=grp,
                        protocol_s2id=f"DOU_{p_num}_{cm}",
                        portaria_dou=portaria_label,
                        dou_url=source_url,
                    )
                )
    return out


def parse_dou_portaria_html(
    html_text: str,
    dou_url: str,
    muni_lookup: dict[tuple[str, str], tuple[int, str, str]],
) -> list[dict[str, Any]]:
    """Parse direct `in.gov.br/web/dou/-/` HTML Portaria page into structured recognition records."""
    m = re.search(r'<div[^>]*class="[^"]*texto-dou[^"]*"[^>]*>(.*?)</div>', html_text, re.S)
    block = m.group(1) if m else html_text
    block = re.sub(r"</tr>|</p>|<br\s*/?>", "\n", block, flags=re.I)
    block = re.sub(r"</td>|</th>", " ", block, flags=re.I)
    clean = html_lib.unescape(re.sub(r"<[^>]+>", " ", block))
    clean = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in clean.splitlines() if ln.strip())
    return _extract_structured_lines(clean, source_url=dou_url, muni_lookup=muni_lookup)


def parse_signed_portaria_pdf(
    pdf_bytes: bytes,
    pdf_url: str,
    muni_lookup: dict[tuple[str, str], tuple[int, str, str]],
    *,
    fallback_date: str | None = None,
) -> list[dict[str, Any]]:
    """Extract SEDEC/MIDR Portaria rows from signed vector-text PDF via pypdf."""
    if not pdf_bytes.lstrip().startswith(b"%PDF"):
        return []
    reader = PdfReader(io.BytesIO(pdf_bytes))
    full_text = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    if not full_text.strip():
        return []
    return _extract_structured_lines(
        full_text,
        source_url=pdf_url,
        muni_lookup=muni_lookup,
        fallback_date=fallback_date,
    )


def _strip_accents_preserve_case(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _detect_ufs_in_clause(clause_ascii: str) -> list[str]:
    found: list[str] = []
    # Explicit state names require capitalized first letter (avoids preposition 'para' matching Pará!)
    for st_name in sorted(STATE_NAME_TO_UF, key=len, reverse=True):
        if any(
            m.group(0)[0].isupper()
            for m in re.finditer(rf"\b{re.escape(st_name)}\b", clause_ascii, re.I)
        ):
            uf = STATE_NAME_TO_UF[st_name]
            if uf not in found:
                found.append(uf)
    for dem_stem, uf in STATE_DEMONYM_TO_UF.items():
        if re.search(rf"\b{re.escape(dem_stem)}[OA]?S?\b", clause_ascii.upper()):
            if uf not in found:
                found.append(uf)
    for m_uf in re.finditer(r"\(([A-Z]{2})\)|/([A-Z]{2})\b", clause_ascii):
        cand = m_uf.group(1) or m_uf.group(2)
        if cand in STATE_NAME_TO_UF.values() and cand not in found:
            found.append(cand)
    return found


def parse_midr_bulletin_html(
    html_text: str,
    bulletin_url: str,
    muni_lookup: dict[tuple[str, str], tuple[int, str, str]],
) -> dict[str, Any]:
    """Parse an official `gov.br/mdr` recognition news bulletin into PDF/DOU links + prose records."""
    body_idx = html_text.find('id="parent-fieldname-text"')
    has_article_body = body_idx >= 0
    if has_article_body:
        slice_start = html_text.find(">", body_idx) + 1
        end_markers = [
            pos
            for pos in (
                html_text.lower().find("como solicitar recursos", slice_start),
                html_text.find('id="viewlet-below-content-body"', slice_start),
                slice_start + 30000,
            )
            if pos > slice_start
        ]
        body_html = html_text[slice_start : min(end_markers)]
    else:
        body_html = html_text

    raw_links = re.findall(r'href=["\']([^"\']+)["\']', body_html, re.I)
    pdf_links: list[str] = []
    dou_links: list[str] = []
    for lk in raw_links:
        if "portaria" in lk.lower() and lk.lower().endswith(".pdf"):
            if lk not in pdf_links:
                pdf_links.append(lk)
        elif has_article_body and "in.gov.br" in lk.lower() and "portaria" in lk.lower():
            if lk not in dou_links:
                dou_links.append(lk)

    meta_dt = re.search(
        r'(?:article:published_time|DC\.date\.created|DC\.date\.modified)[^>]*content=["\'](\d{4}-\d{2}-\d{2})',
        html_text,
        re.I,
    )
    pub_m = re.search(r"Publicado em(?:<[^>]+>|\s)*(\d{2}/\d{2}/\d{4})", html_text, re.I)
    pub_dt = (
        meta_dt.group(1)
        if meta_dt
        else (
            _parse_pt_date_to_iso(pub_m.group(1))
            if pub_m
            else _parse_pt_date_to_iso(html_text[:45000])
        )
    )

    paragraphs = []
    for raw_p in re.findall(r"<p[^>]*>(.*?)</p>", body_html, re.S):
        txt_p = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", raw_p))).strip()
        txt_p = re.sub(r"^\s*Bras[íi]lia\s*(?:\(DF\)|/DF)?\s*[-–—]\s*", "", txt_p, flags=re.I)
        if txt_p:
            paragraphs.append(txt_p)
    full_body = " ".join(paragraphs)

    portaria_nums = [
        p.replace(".", "").strip()
        for p in re.findall(r"Portaria\s+n[\s\u00ba\u00b0\u2070o\.]*(\d[\d\.]*)", full_body, re.I)
        if p.replace(".", "").strip()
    ]
    portaria_label = (
        f"Portaria nº {', '.join(portaria_nums[:3])}"
        if portaria_nums
        else None
    )

    article_ufs = _detect_ufs_in_clause(_strip_accents_preserve_case(full_body))
    article_cob, article_tip, article_grp = normalize_cobrade_and_tipologia(full_body)

    records: list[dict[str, Any]] = []
    seen_munis: set[int] = set()

    # Pre-group municipalities by UF sorted by longest name first
    by_uf: dict[str, list[tuple[str, tuple[int, str, str]]]] = {}
    for (uf_k, norm_k), info in muni_lookup.items():
        by_uf.setdefault(uf_k, []).append((norm_k, info))
    for uf_k in by_uf:
        by_uf[uf_k].sort(key=lambda pair: len(pair[0]), reverse=True)

    for para in paragraphs:
        for clause in re.split(r"[.;]", para):
            c_clean = clause.strip()
            if len(c_clean) < 10:
                continue
            c_ascii = _strip_accents_preserve_case(c_clean)
            clause_ufs = _detect_ufs_in_clause(c_ascii)
            if clause_ufs:
                candidate_ufs = clause_ufs
                cob, tip, grp = normalize_cobrade_and_tipologia(c_clean + " " + para)
            elif len(article_ufs) == 1:
                candidate_ufs = article_ufs
                cob, tip, grp = article_cob, article_tip, article_grp
            else:
                continue

            # Strip explicit state phrases like ", no Rio de Janeiro" before matching city names
            masked_ascii = re.sub(
                r"\b(?:est|estado)\w*\s+d[oaes]\s+(?:Rio de Janeiro|Sao Paulo|Goias|Amapa)\b"
                r"|,\s*n[oa]\s+(?:Rio de Janeiro|Sao Paulo|Goias|Amapa)\b",
                " ",
                c_ascii,
                flags=re.I,
            )
            for uf_cand in candidate_ufs:
                for m_norm, (cm, nm_off, uf_off) in by_uf.get(uf_cand, []):
                    if len(m_norm) < 3:
                        continue
                    rx = re.compile(rf"\b{re.escape(m_norm)}\b", re.I)
                    hit = next(
                        (m for m in rx.finditer(masked_ascii) if m.group(0)[0].isupper()),
                        None,
                    )
                    if hit is not None:
                        if cm not in seen_munis:
                            seen_munis.add(cm)
                            p_tag = (
                                re.sub(r"\D", "", portaria_nums[0])
                                if portaria_nums
                                else hashlib.md5(bulletin_url.encode()).hexdigest()[:8]
                            )
                            records.append(
                                _make_record(
                                    code_muni=cm,
                                    name_muni=nm_off,
                                    uf=uf_off,
                                    event_date=pub_dt,
                                    register_date=pub_dt,
                                    cobrade_code=cob,
                                    tipologia=tip,
                                    disaster_group=grp,
                                    protocol_s2id=f"DOU_{p_tag}_{cm}",
                                    portaria_dou=portaria_label,
                                    dou_url=bulletin_url,
                                )
                            )
                        masked_ascii = rx.sub(" ", masked_ascii)

    return {
        "bulletin_url": bulletin_url,
        "pub_date": pub_dt,
        "pdf_links": pdf_links,
        "dou_links": dou_links,
        "records": records,
    }


def harvest_current_year_dou_portarias(
    muni_pq: Path,
    cache_dir: Path,
    *,
    max_pages: int = 10,
    target_year: int | None = None,
    overwrite: bool = False,
) -> list[dict[str, Any]]:
    """Crawl `gov.br/mdr` recognition bulletins + linked signed PDFs/DOU pages for target_year."""
    yr = target_year or datetime.now().year
    muni_lookup = load_muni_lookup(muni_pq)
    dou_cache = cache_dir / "dou_bulletins"
    dou_cache.mkdir(parents=True, exist_ok=True)

    def _fetch_list_page(pg: int) -> list[str]:
        list_url = f"{MIDR_NOTICIAS_URL}?b_start:int={pg * 30}"
        try:
            list_html = fetch_bytes(list_url, timeout=20.0, retries=2).decode(
                "utf-8", errors="replace"
            )
        except Exception as exc:
            print(f"   Warning: MIDR news page {pg} skipped ({exc})")
            return []
        core_idx = list_html.find('id="content-core"')
        core_slice = list_html[core_idx : core_idx + 80000] if core_idx >= 0 else list_html
        found: list[str] = []
        for lk in re.findall(
            r'href=["\'](https://www\.gov\.br/mdr/pt-br/noticias[^"\']+)["\']', core_slice
        ):
            low = lk.lower()
            if any(bad in low for bad in ("b_start", "/rss", "/atom", ".css", ".js")):
                continue
            if ("reconhec" in low or "calamidade" in low) and any(
                k in low for k in ("emergencia", "desastre", "calamidade", "chuva", "seca", "estiagem")
            ):
                if lk not in found:
                    found.append(lk)
        return found

    bulletin_urls: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for page_links in pool.map(_fetch_list_page, range(max_pages)):
            for lk in page_links:
                if lk not in bulletin_urls:
                    bulletin_urls.append(lk)

    dou_direct_blocked = False

    def _process_bulletin(b_url: str) -> list[dict[str, Any]]:
        nonlocal dou_direct_blocked
        key = hashlib.sha256(b_url.encode("utf-8")).hexdigest()[:16]
        b_cache = dou_cache / f"{key}.html"
        try:
            if b_cache.exists() and b_cache.stat().st_size > 200 and not overwrite:
                b_html = b_cache.read_text(encoding="utf-8")
            else:
                b_html = fetch_bytes(b_url, timeout=20.0, retries=2).decode("utf-8", errors="replace")
                b_cache.write_text(b_html, encoding="utf-8")
        except Exception:
            return []

        parsed = parse_midr_bulletin_html(b_html, b_url, muni_lookup)
        if parsed["pub_date"] and not str(parsed["pub_date"]).startswith(str(yr)):
            return []

        pdf_records: list[dict[str, Any]] = []
        for pdf_url in parsed["pdf_links"]:
            pkey = hashlib.sha256(pdf_url.encode("utf-8")).hexdigest()[:16]
            p_cache = dou_cache / f"{pkey}.bin"
            try:
                if p_cache.exists() and p_cache.stat().st_size > 100 and not overwrite:
                    pb = p_cache.read_bytes()
                else:
                    pb = fetch_bytes(pdf_url, timeout=15.0, retries=2)
                    p_cache.write_bytes(pb)
                pdf_records.extend(
                    parse_signed_portaria_pdf(
                        pb, pdf_url, muni_lookup, fallback_date=parsed["pub_date"]
                    )
                )
            except Exception:
                continue

        dou_records: list[dict[str, Any]] = []
        if not pdf_records and not dou_direct_blocked:
            for d_url in parsed["dou_links"][:2]:
                try:
                    dh = fetch_bytes(d_url, timeout=5.0, retries=1).decode("utf-8", errors="replace")
                    dou_records.extend(parse_dou_portaria_html(dh, d_url, muni_lookup))
                except Exception:
                    dou_direct_blocked = True
                    break

        covered_munis = {r["code_muni"] for r in pdf_records + dou_records}
        combined = pdf_records + dou_records + [
            r for r in parsed["records"] if r["code_muni"] not in covered_munis
        ]
        return [r for r in combined if int(r["year"]) == int(yr)]

    dedup: dict[tuple[int, int, str, str], dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for recs in pool.map(_process_bulletin, bulletin_urls):
            for rec in recs:
                dkey = (
                    int(rec["code_muni"]),
                    int(rec["year"]),
                    str(rec["cobrade_code"]),
                    str(rec.get("portaria_dou") or rec.get("register_date") or ""),
                )
                dedup[dkey] = rec

    return sorted(
        dedup.values(),
        key=lambda r: (int(r["code_muni"]), str(r["register_date"])),
        reverse=True,
    )


def merge_dou_into_s2id_parquet(
    s2id_pq: Path,
    muni_pq: Path,
    cache_dir: Path,
    *,
    records: list[dict[str, Any]] | None = None,
    max_pages: int = 10,
    target_year: int | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Merge current-year DOU Portaria recognitions idempotently into s2id_history_br.parquet."""
    if not s2id_pq.exists():
        raise FileNotFoundError(f"Arquivo S2iD não encontrado: {s2id_pq}")

    dou_records = (
        records
        if records is not None
        else harvest_current_year_dou_portarias(
            muni_pq,
            cache_dir,
            max_pages=max_pages,
            target_year=target_year,
            overwrite=overwrite,
        )
    )

    con = duckdb.connect(":memory:")
    existing_cols = {
        r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{s2id_pq}')").fetchall()
    }
    rec_src_expr = "record_source" if "record_source" in existing_cols else "'S2ID_ATLAS_DIGITAL'"
    port_expr = "portaria_dou" if "portaria_dou" in existing_cols else "NULL::VARCHAR"
    url_expr = "dou_url" if "dou_url" in existing_cols else "NULL::VARCHAR"

    con.execute(
        f"""
        CREATE TABLE s2id_merged AS
        SELECT
            protocol_s2id, code_muni, name_muni, uf, event_date, register_date, year,
            cobrade_code, tipologia, disaster_group, status,
            deaths, injured, homeless_desabrigados, displaced_desalojados,
            {rec_src_expr} AS record_source,
            {port_expr} AS portaria_dou,
            {url_expr} AS dou_url
        FROM read_parquet('{s2id_pq}')
        WHERE {rec_src_expr} <> 'DOU_PORTARIA_MIDR'
        """
    )

    if dou_records:
        con.executemany(
            """
            INSERT INTO s2id_merged VALUES (
                ?, ?, ?, ?, TRY_CAST(? AS DATE), TRY_CAST(? AS DATE), ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?
            )
            """,
            [
                (
                    r["protocol_s2id"],
                    int(r["code_muni"]),
                    r["name_muni"],
                    r["uf"],
                    r["event_date"],
                    r["register_date"],
                    int(r["year"]),
                    r["cobrade_code"],
                    r["tipologia"],
                    r["disaster_group"],
                    r["status"],
                    int(r.get("deaths") or 0),
                    int(r.get("injured") or 0),
                    int(r.get("homeless_desabrigados") or 0),
                    int(r.get("displaced_desalojados") or 0),
                    "DOU_PORTARIA_MIDR",
                    r.get("portaria_dou"),
                    r.get("dou_url"),
                )
                for r in dou_records
            ],
        )

    tmp_fd, tmp_name = tempfile.mkstemp(
        dir=str(s2id_pq.parent), prefix=".s2id_dou_", suffix=".parquet"
    )
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    tmp_path.unlink(missing_ok=True)
    try:
        con.execute(
            f"""
            COPY (
                SELECT * FROM s2id_merged
                ORDER BY code_muni, year DESC, event_date DESC
            ) TO '{tmp_path}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 32768)
            """
        )
        tmp_path.replace(s2id_pq)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    total_rows = int((con.execute(f"SELECT COUNT(*) FROM read_parquet('{s2id_pq}')").fetchone() or (0,))[0])
    dou_rows = int(
        (
            con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{s2id_pq}') WHERE record_source = 'DOU_PORTARIA_MIDR'"
            ).fetchone()
            or (0,)
        )[0]
    )
    sz = s2id_pq.stat().st_size
    sha = _sha256_file(s2id_pq)

    manifest_path = s2id_pq.parent / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("files", {})["s2id_history_br.parquet"] = {
            "size_bytes": sz,
            "size_mb": round(sz / 1_048_576, 3),
            "row_count": total_rows,
            "sha256": sha,
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return {
        "s2id_parquet": str(s2id_pq),
        "total_rows": total_rows,
        "dou_portaria_rows": dou_rows,
        "size_mb": round(sz / 1_048_576, 3),
        "sha256": sha,
    }
