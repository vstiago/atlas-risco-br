"""Deterministic read-only DuckDB 2.0 spatial risk engine backed by GeoParquet 1.1."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from atlas_risco.constants import (
    PILOT_MUNICIPALITIES,
    RISK_TIER_RANK,
    is_offline_mode,
    resolve_data_dir,
    resolve_states_dir,
    strip_accents,
)
from atlas_risco.geocoder import resolve_address_local, resolve_cep, resolve_coordinates
from atlas_risco.live.activation import classify_polygon_activation
from atlas_risco.live.cache import list_live_cache_files
from atlas_risco.live.cemaden import (
    get_cemaden_alerts_for_municipality,
    get_cemaden_gauges_for_municipality,
)
from atlas_risco.live.inmet import get_inmet_alerts_for_municipality
from atlas_risco.live.inpe import get_inpe_hotspots_for_municipality
from atlas_risco.live.rain_forecast import fetch_municipality_rain_forecast
from atlas_risco.models import (
    ActiveAlertItem,
    ActiveAlertsOutput,
    CheckLocationRiskOutput,
    ClimateProjectionSummary,
    CriticalExposureOutput,
    CriticalFacilityExposureItem,
    DataProvenance,
    DatasetFileStatus,
    DatasetStatusOutput,
    DisasterHistoryItem,
    DisasterHistoryOutput,
    HazardClimateProjection,
    MunicipalityRiskProfile,
    NearbyDamHit,
    RainConditionsSummary,
    ResolvedLocation,
    StructuralHazardHit,
)
from atlas_risco.snapshots import download_national_core, list_installed_uf_packs


class AtlasEngine:
    """Thread-safe local-first DuckDB spatial engine for Brazilian disaster & climate risk."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        states_dir: str | Path | None = None,
    ) -> None:
        self._explicit_data_dir = data_dir is not None
        self.data_dir = resolve_data_dir(data_dir)
        self._explicit_states_dir = Path(states_dir) if states_dir is not None else None
        self._local = threading.local()
        self._init_lock = threading.Lock()
        self._spatial_ready = False
        self._manifest_cache: dict[str, Any] | None = None
        self._schema_cache: dict[str, set[str]] = {}
        self._muni_search_cache: tuple[str, list[dict[str, Any]]] | None = None

    def _ensure_base_data(self, *, offline: bool = False) -> None:
        """Auto-bootstrap national-core.zip on first online query when installed from PyPI without data/."""
        if self._muni_pq().exists():
            return
        if (
            self._explicit_data_dir
            or is_offline_mode(offline)
            or os.environ.get("ATLAS_RISCO_NO_AUTO_BOOTSTRAP", "").strip() == "1"
        ):
            return
        with self._init_lock:
            if self._muni_pq().exists():
                return
            print(
                f"[atlas-risco-br] Inicializando base nacional em {self.data_dir} (national-core.zip)...",
                file=sys.stderr,
            )
            download_national_core(self.data_dir)
            self._manifest_cache = None
            self._muni_search_cache = None

    def _web_pack_dir(self, explicit: Path | None = None) -> Path | None:
        candidates: list[Path] = []
        if explicit is not None:
            candidates.append(explicit)
        env_dir = os.environ.get("ATLAS_RISCO_WEB_PACK_DIR", "").strip()
        if env_dir:
            candidates.append(Path(env_dir))
        candidates.append(self.data_dir.parent / "web_national")
        candidates.append(Path("data/web_national"))
        seen: set[str] = set()
        for cand in candidates:
            key = str(cand)
            if key in seen:
                continue
            seen.add(key)
            if (cand / "atlas_risco_br.pmtiles").is_file():
                return cand
        return None

    def search_municipalities(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        """Search across all Brazilian municipalities (5,570+) accent-insensitively."""
        raw_q = (query or "").strip()
        if not raw_q:
            return []

        if not self._muni_pq().exists():
            self._ensure_base_data(offline=is_offline_mode())

        muni_pq = self._muni_pq()
        if not muni_pq.exists():
            return []

        try:
            mtime = muni_pq.stat().st_mtime_ns
        except OSError:
            mtime = 0
        installed_ufs = sorted(
            str(p["uf"]).upper() for p in list_installed_uf_packs(self._state_roots())
        )
        pack_dir = self._web_pack_dir()
        idx_pq = (pack_dir / "muni_index_br.parquet") if pack_dir is not None else None
        idx_mtime = idx_pq.stat().st_mtime_ns if (idx_pq is not None and idx_pq.is_file()) else 0
        cache_key = f"{muni_pq}:{mtime}:{','.join(installed_ufs)}:{idx_mtime}"

        if self._muni_search_cache is None or self._muni_search_cache[0] != cache_key:
            con = self._conn()
            installed_set = set(installed_ufs)
            pop_overrides: dict[int, int] = {}
            if idx_pq is not None and idx_pq.is_file():
                for cm_val, pop_val in con.execute(
                    f"SELECT code_muni, censo_2022_population FROM read_parquet('{idx_pq}')"
                ).fetchall():
                    if pop_val:
                        pop_overrides[int(cm_val)] = int(pop_val)

            rows = con.execute(
                f"""
                SELECT CAST(code_muni AS INTEGER), name_muni, uf,
                       centroid_lat, centroid_lon, is_pilot,
                       has_sgb_mapping, has_bater_mapping,
                       COALESCE(censo_2022_population, 0)
                FROM read_parquet('{muni_pq}')
                """
            ).fetchall()
            records: list[dict[str, Any]] = []
            for r in rows:
                cm = int(r[0])
                uf_str = str(r[2]).upper()
                pop_val = max(int(r[8] or 0), pop_overrides.get(cm, 0))
                records.append(
                    {
                        "code_muni": cm,
                        "code_str": str(cm),
                        "name_norm": strip_accents(str(r[1])),
                        "name_muni": str(r[1]),
                        "uf": uf_str,
                        "centroid_lat": float(r[3]) if r[3] is not None else None,
                        "centroid_lon": float(r[4]) if r[4] is not None else None,
                        "is_pilot": bool(r[5]),
                        "has_uf_pack": uf_str in installed_set or bool(r[5]),
                        "has_sgb_mapping": bool(r[6]),
                        "has_bater_mapping": bool(r[7]),
                        "_pop": pop_val,
                    }
                )
            self._muni_search_cache = (cache_key, records)

        records = self._muni_search_cache[1]
        cap = max(1, min(50, int(limit)))

        if raw_q.isdigit():
            matches = [
                (
                    0 if rec["code_str"] == raw_q else 1,
                    not rec["has_uf_pack"],
                    -rec["_pop"],
                    rec["name_norm"],
                    rec,
                )
                for rec in records
                if rec["code_str"].startswith(raw_q)
            ]
        else:
            uf_filter: str | None = None
            city_raw = raw_q
            uf_match = re.match(r"^(.+?)\s*(?:/|-|,)\s*([A-Za-z]{2})$", raw_q)
            if uf_match:
                city_raw = uf_match.group(1).strip()
                uf_filter = uf_match.group(2).strip().upper()
            q_norm = strip_accents(city_raw)
            if not q_norm:
                return []
            matches = []
            for rec in records:
                if uf_filter and rec["uf"] != uf_filter:
                    continue
                nm = rec["name_norm"]
                if nm == q_norm:
                    rank = 0
                elif nm.startswith(q_norm):
                    rank = 1
                elif f" {q_norm}" in nm:
                    rank = 2
                elif q_norm in nm:
                    rank = 3
                else:
                    continue
                matches.append((rank, not rec["has_uf_pack"], -rec["_pop"], nm, rec))

        matches.sort(key=lambda item: item[:4])
        return [
            {
                "code_muni": m[4]["code_muni"],
                "name_muni": m[4]["name_muni"],
                "uf": m[4]["uf"],
                "centroid_lat": m[4]["centroid_lat"],
                "centroid_lon": m[4]["centroid_lon"],
                "is_pilot": m[4]["is_pilot"],
                "has_uf_pack": m[4]["has_uf_pack"],
                "has_sgb_mapping": m[4]["has_sgb_mapping"],
                "has_bater_mapping": m[4]["has_bater_mapping"],
            }
            for m in matches[:cap]
        ]

    def _parquet_columns(self, pq_path: Path) -> set[str]:
        if not pq_path.exists():
            return set()
        try:
            mtime = pq_path.stat().st_mtime_ns
        except OSError:
            return set()
        key = f"{pq_path}:{mtime}"
        cached = self._schema_cache.get(key)
        if cached is not None:
            return cached
        con = self._conn()
        cols = {
            str(r[0])
            for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path}')").fetchall()
        }
        self._schema_cache[key] = cols
        return cols

    @staticmethod
    def _build_hazard_projection(
        indicator_id: int,
        hazard_name: str,
        present_score: float | None,
        present_class: str | None,
        y2030_opt: float | None,
        y2030_pess: float | None,
        y2050_opt: float | None,
        y2050_opt_class: str | None,
        y2050_pess: float | None,
        y2050_pess_class: str | None,
    ) -> HazardClimateProjection | None:
        if all(v is None for v in (present_score, y2030_opt, y2030_pess, y2050_opt, y2050_pess)):
            return None

        def _f(v: float | None) -> float | None:
            return round(float(v), 4) if v is not None else None

        delta: float | None = None
        trend: str = "unavailable"
        if present_score is not None and y2050_pess is not None:
            delta = round(float(y2050_pess) - float(present_score), 4)
            if delta >= 0.03:
                trend = "increasing"
            elif delta <= -0.03:
                trend = "decreasing"
            else:
                trend = "stable"

        return HazardClimateProjection(
            indicator_id=indicator_id,
            hazard_name=hazard_name,
            present_score=_f(present_score),
            present_class=present_class,
            y2030_optimistic=_f(y2030_opt),
            y2030_pessimistic=_f(y2030_pess),
            y2050_optimistic=_f(y2050_opt),
            y2050_optimistic_class=y2050_opt_class,
            y2050_pessimistic=_f(y2050_pess),
            y2050_pessimistic_class=y2050_pess_class,
            delta_2050_pessimistic=delta,
            trend_2050=trend,  # type: ignore[arg-type]
        )

    def _load_climate_projections(
        self, con: duckdb.DuckDBPyConnection, code_muni: int
    ) -> ClimateProjectionSummary | None:
        muni_pq = self._muni_pq()
        cols = self._parquet_columns(muni_pq)
        if "adapta_landslide_present" not in cols:
            return None

        wanted = [
            "adapta_landslide_present",
            "adapta_landslide_present_class",
            "adapta_landslide_2030_opt",
            "adapta_landslide_2030_pess",
            "adapta_landslide_2050_opt",
            "adapta_landslide_2050_opt_class",
            "adapta_landslide_2050_pess",
            "adapta_landslide_2050_pess_class",
            "adapta_flood_present",
            "adapta_flood_present_class",
            "adapta_flood_2030_opt",
            "adapta_flood_2030_pess",
            "adapta_flood_2050_opt",
            "adapta_flood_2050_opt_class",
            "adapta_flood_2050_pess",
            "adapta_flood_2050_pess_class",
            "adapta_drought_present",
            "adapta_drought_present_class",
            "adapta_drought_2030_opt",
            "adapta_drought_2030_pess",
            "adapta_drought_2050_opt",
            "adapta_drought_2050_opt_class",
            "adapta_drought_2050_pess",
            "adapta_drought_2050_pess_class",
        ]
        select_expr = ", ".join(c if c in cols else f"NULL AS {c}" for c in wanted)
        row = con.execute(
            f"SELECT {select_expr} FROM read_parquet('{muni_pq}') WHERE code_muni = ? LIMIT 1",
            [int(code_muni)],
        ).fetchone()
        if not row:
            return None

        landslide = self._build_hazard_projection(60001, "Deslizamento de terra", *row[0:8])
        flood = self._build_hazard_projection(60041, "Inundações, enxurradas e alagamentos", *row[8:16])
        drought = self._build_hazard_projection(2, "Estresse hídrico / seca", *row[16:24])
        if landslide is None and flood is None and drought is None:
            return None
        return ClimateProjectionSummary(
            source_agency="AdaptaBrasil MCTI / INPE",
            scenarios_note=(
                "Índices de ameaça [0–1]: baseline 2015/2020 vs. 2030/2050 "
                "(RCP 4.5 / RCP 8.5 para geo-hidrologia; SSP2-4.5 / SSP5-8.5 para seca)."
            ),
            landslide=landslide,
            flood_flash_flood=flood,
            water_stress_drought=drought,
        )

    def _state_roots(self) -> list[Path]:
        raw: list[Path] = []
        if self._explicit_states_dir is not None:
            raw.append(self._explicit_states_dir)
        raw.append(self.data_dir / "states")
        if not self._explicit_data_dir:
            raw.append(resolve_states_dir())
        dedup: list[Path] = []
        seen: set[Path] = set()
        for r in raw:
            if r not in seen:
                seen.add(r)
                dedup.append(r)
        return dedup

    def _find_uf_dir(self, uf: str) -> Path | None:
        uf_norm = uf.strip().upper()
        for root in self._state_roots():
            cand = root / uf_norm
            if (cand / f"hazard_polygons_{uf_norm}.parquet").exists() and (
                cand / "manifest.json"
            ).exists():
                return cand
        return None

    def _conn(self) -> duckdb.DuckDBPyConnection:
        con = getattr(self._local, "con", None)
        if con is None:
            con = duckdb.connect(":memory:", read_only=False)
            with self._init_lock:
                if not self._spatial_ready:
                    try:
                        con.execute("LOAD spatial;")
                    except duckdb.Error:
                        con.execute("INSTALL spatial; LOAD spatial;")
                    self._spatial_ready = True
                else:
                    con.execute("LOAD spatial;")
            self._local.con = con
        return con

    def _manifest(self) -> dict[str, Any]:
        if self._manifest_cache is None:
            mp = self.data_dir / "manifest.json"
            if mp.exists():
                self._manifest_cache = json.loads(mp.read_text(encoding="utf-8"))
            else:
                self._manifest_cache = {"snapshot_tag": "unknown", "files": {}}
        return self._manifest_cache

    @property
    def snapshot_tag(self) -> str:
        return str(self._manifest().get("snapshot_tag", "data-v0.1.0"))

    def _muni_pq(self) -> Path:
        return self.data_dir / "municipalities_br.parquet"

    def _hazards_pq(self) -> Path:
        return self.data_dir / "hazard_polygons_pilot.parquet"

    def _facilities_pq(self) -> Path:
        return self.data_dir / "critical_facilities_pilot.parquet"

    def _dams_pq(self) -> Path:
        return self.data_dir / "dams_pilot.parquet"

    def _s2id_pq(self) -> Path:
        return self.data_dir / "s2id_history_br.parquet"

    def _cep_pq(self) -> Path:
        return self.data_dir / "cep_centroids_pilot.parquet"

    def _hazards_file_for_muni(self, muni: dict[str, Any]) -> Path | None:
        uf_dir = self._find_uf_dir(muni["uf"])
        if uf_dir is not None:
            cand = uf_dir / f"hazard_polygons_{muni['uf']}.parquet"
            if cand.exists():
                return cand
        if muni["is_pilot"] and self._hazards_pq().exists():
            return self._hazards_pq()
        return None

    def _facilities_file_for_muni(self, muni: dict[str, Any]) -> Path | None:
        uf_dir = self._find_uf_dir(muni["uf"])
        if uf_dir is not None:
            cand = uf_dir / f"critical_facilities_{muni['uf']}.parquet"
            if cand.exists():
                return cand
        if muni["is_pilot"] and self._facilities_pq().exists():
            return self._facilities_pq()
        return None

    def _dams_file_for_muni(self, muni: dict[str, Any]) -> Path | None:
        uf_dir = self._find_uf_dir(muni["uf"])
        if uf_dir is not None:
            cand = uf_dir / f"dams_{muni['uf']}.parquet"
            if cand.exists():
                return cand
        if muni["is_pilot"] and self._dams_pq().exists():
            return self._dams_pq()
        return None

    def _cep_files(self) -> list[Path]:
        files: list[Path] = []
        seen_ufs: set[str] = set()
        for pack in list_installed_uf_packs(self._state_roots()):
            uf = str(pack["uf"]).upper()
            if uf in seen_ufs:
                continue
            cand = Path(str(pack["path"])) / f"cep_centroids_{uf}.parquet"
            if cand.exists():
                files.append(cand)
                seen_ufs.add(uf)
        if self._cep_pq().exists():
            files.append(self._cep_pq())
        return files

    def _resolve_municipality_row(
        self,
        muni_query: int | str,
        uf: str | None = None,
        *,
        offline: bool = False,
    ) -> dict[str, Any]:
        if not self._muni_pq().exists():
            self._ensure_base_data(offline=offline)
        con = self._conn()
        muni_pq = self._muni_pq()
        if not muni_pq.exists():
            raise FileNotFoundError(f"Base municipal não encontrada em {muni_pq}")

        q_str = str(muni_query).strip()
        if q_str.isdigit() and len(q_str) == 7:
            row = con.execute(
                f"""
                SELECT code_muni, name_muni, uf, is_pilot, has_sgb_mapping, has_bater_mapping,
                       censo_2022_population, censo_2022_households,
                       est_pop_high_risk, est_dom_high_risk, centroid_lon, centroid_lat
                FROM read_parquet('{muni_pq}')
                WHERE code_muni = ?
                LIMIT 1
                """,
                [int(q_str)],
            ).fetchone()
        else:
            norm_q = strip_accents(q_str)
            uf_norm = uf.strip().upper() if uf else None
            rows = con.execute(
                f"""
                SELECT code_muni, name_muni, uf, is_pilot, has_sgb_mapping, has_bater_mapping,
                       censo_2022_population, censo_2022_households,
                       est_pop_high_risk, est_dom_high_risk, centroid_lon, centroid_lat
                FROM read_parquet('{muni_pq}')
                {"WHERE uf = ?" if uf_norm else ""}
                """,
                [uf_norm] if uf_norm else [],
            ).fetchall()
            exact = [r for r in rows if strip_accents(r[1]) == norm_q]
            if not exact:
                exact = [r for r in rows if norm_q in strip_accents(r[1])]
            if not exact:
                raise LookupError(f"Município '{muni_query}' não encontrado.")
            if len(exact) > 1 and not uf_norm:
                opts = ", ".join(f"{r[1]}/{r[2]} ({r[0]})" for r in exact[:5])
                raise ValueError(
                    f"Município ambíguo '{muni_query}': informe --uf ou código IBGE ({opts})."
                )
            row = exact[0]

        if row is None:
            raise LookupError(f"Código IBGE '{muni_query}' não encontrado.")

        code_muni = int(row[0])
        uf_val = str(row[2])
        is_pilot = bool(row[3])
        has_sgb = bool(row[4])
        has_bater = bool(row[5])
        c_pop = int(row[6] or 0)
        c_dom = int(row[7] or 0)
        e_pop = int(row[8] or 0)
        e_dom = int(row[9] or 0)
        has_uf_pack = False
        has_pilot_pack = bool(is_pilot) and self._hazards_pq().exists()
        coverage_source = "pilot_pack" if has_pilot_pack else "municipal_only"

        uf_dir = self._find_uf_dir(uf_val)
        if uf_dir is not None:
            stats_pq = uf_dir / f"muni_stats_{uf_val}.parquet"
            has_uf_pack = True
            coverage_source = "uf_pack"
            if stats_pq.exists():
                srow = con.execute(
                    f"""
                    SELECT has_sgb_mapping, has_bater_mapping, censo_2022_population,
                           censo_2022_households, est_pop_high_risk, est_dom_high_risk
                    FROM read_parquet('{stats_pq}')
                    WHERE code_muni = ?
                    LIMIT 1
                    """,
                    [code_muni],
                ).fetchone()
                if srow:
                    has_sgb = bool(srow[0])
                    has_bater = bool(srow[1])
                    c_pop = int(srow[2] or 0)
                    c_dom = int(srow[3] or 0)
                    e_pop = int(srow[4] or 0)
                    e_dom = int(srow[5] or 0)

        return {
            "code_muni": code_muni,
            "name_muni": str(row[1]),
            "uf": uf_val,
            "is_pilot": is_pilot,
            "has_pilot_pack": has_pilot_pack,
            "has_uf_pack": has_uf_pack,
            "coverage_source": coverage_source,
            "has_sgb_mapping": has_sgb,
            "has_bater_mapping": has_bater,
            "censo_2022_population": c_pop,
            "censo_2022_households": c_dom,
            "est_pop_high_risk": e_pop,
            "est_dom_high_risk": e_dom,
            "centroid_lon": float(row[10]),
            "centroid_lat": float(row[11]),
        }

    @staticmethod
    def _coverage_caveat(muni: dict[str, Any], resolved: ResolvedLocation | None = None) -> str:
        parts: list[str] = []
        has_pilot_pack = bool(muni.get("has_pilot_pack", muni["is_pilot"]))
        if not has_pilot_pack and not muni.get("has_uf_pack"):
            if muni["is_pilot"]:
                parts.append(
                    f"Base municipal carregada sem polígonos submunicipais locais para {muni['name_muni']}/{muni['uf']}. "
                    f"Instale os setores de risco do estado com `risco dados baixar --uf {muni['uf']}`."
                )
            else:
                parts.append(
                    f"{muni['name_muni']}/{muni['uf']} não integra o pacote vetorial piloto v0.1 "
                    f"e ainda não possui pacote estadual {muni['uf']} instalado "
                    f"(instale com `risco dados baixar --uf {muni['uf']}`; cobertura piloto pré-carregada para Porto Alegre/RS, "
                    "Petrópolis/RJ, São Sebastião/SP, Recife/PE, Maceió/AL e Brumadinho/MG)."
                )
        if not muni["has_sgb_mapping"] and not muni["has_bater_mapping"]:
            parts.append(
                "MUNICÍPIO SEM MAPEAMENTO DE SETORES R3/R4 (SGB) OU BATER NA BASE OFICIAL: "
                "ausência de polígonos NÃO significa ausência de risco."
            )
        elif not muni["has_sgb_mapping"]:
            parts.append(
                "Município sem setorização R3/R4 SGB/CPRM publicada (coberto por suscetibilidade/BATER/ANA quando aplicável)."
            )
        if resolved and resolved.uncertainty_warning:
            parts.append(resolved.uncertainty_warning)
        if not parts:
            src_label = f"estadual ({muni['uf']})" if muni.get("has_uf_pack") else "piloto"
            parts.append(
                f"Base vetorial {src_label} carregada para {muni['name_muni']}/{muni['uf']}. "
                "Áreas não mapeadas ainda podem apresentar risco local não inventariado."
            )
        return " ".join(parts)

    # ------------------------------------------------------------------
    # Tool 1: check_location_risk
    # ------------------------------------------------------------------
    def check_location_risk(
        self,
        *,
        lat: float | None = None,
        lon: float | None = None,
        cep: str | None = None,
        address: str | None = None,
        proximity_radius_m: int = 500,
        include_live_alerts: bool = False,
        offline: bool = False,
        simulated_rain_24h_mm: float | None = None,
    ) -> CheckLocationRiskOutput:
        off = is_offline_mode(offline)
        self._ensure_base_data(offline=off)
        con = self._conn()
        if lat is not None and lon is not None:
            resolved = resolve_coordinates(con, self.data_dir, lat, lon)
        elif cep:
            resolved = resolve_cep(con, self.data_dir, cep, cep_files=self._cep_files())
        elif address:
            resolved = resolve_address_local(con, self.data_dir, address)
        else:
            raise ValueError("Informe (lat, lon), cep ou address.")

        muni = self._resolve_municipality_row(resolved.code_muni, offline=off)
        caveat = self._coverage_caveat(muni, resolved)

        live_bundle: ActiveAlertsOutput | None = None
        if include_live_alerts or simulated_rain_24h_mm is not None:
            live_bundle = self.get_active_alerts(
                muni_query=resolved.code_muni,
                point_lat=resolved.lat,
                point_lon=resolved.lon,
                offline=offline or (not include_live_alerts),
            )

        # Refuse street-level polygon containment assertions on general municipal CEPs
        if resolved.precision == "general_municipality_cep":
            return CheckLocationRiskOutput(
                resolved_location=resolved,
                in_mapped_high_risk_area=False,
                highest_structural_risk=None,
                coverage_caveat=caveat,
                structural_hazards=[],
                nearby_high_dpa_dams=[],
                rain_conditions=live_bundle.rain_conditions if live_bundle else None,
                active_alerts=live_bundle.active_alerts if live_bundle else None,
            )

        eff_radius = max(int(proximity_radius_m), int(round(resolved.uncertainty_radius_m)))
        # Convert metric radius to generous degree bbox filter (~0.01 deg/km + 0.01 pad)
        deg_pad = max(0.02, (eff_radius / 111_000.0) * 1.5 + 0.01)

        hits: list[StructuralHazardHit] = []
        haz_pq = self._hazards_file_for_muni(muni)
        if haz_pq is not None and haz_pq.exists():
            rows = con.execute(
                f"""
                WITH pt AS (
                    SELECT
                        ST_Point(?, ?) AS pt_4326,
                        ST_Transform(ST_Point(?, ?), 'EPSG:4326', 'EPSG:5880', always_xy := true) AS pt_5880
                )
                SELECT
                    h.polygon_id,
                    h.source_id,
                    h.source_agency,
                    h.survey_date,
                    h.hazard_category,
                    h.cobrade_code,
                    h.risk_tier,
                    h.sector_locality,
                    h.surveyed_people_exposed,
                    h.censo2022_est_pop_exposed,
                    h.recommended_interventions,
                    ST_Intersects(h.geom, pt.pt_4326) AS intersects,
                    ROUND(
                        ST_Distance(
                            ST_Transform(h.geom, 'EPSG:4326', 'EPSG:5880', always_xy := true),
                            pt.pt_5880
                        ),
                        1
                    ) AS dist_m
                FROM read_parquet('{haz_pq}') h, pt
                WHERE h.bbox.xmin <= ? AND h.bbox.xmax >= ?
                  AND h.bbox.ymin <= ? AND h.bbox.ymax >= ?
                  AND ST_DWithin(
                        ST_Transform(h.geom, 'EPSG:4326', 'EPSG:5880', always_xy := true),
                        pt.pt_5880,
                        ?
                  )
                ORDER BY intersects DESC, dist_m ASC
                LIMIT 50
                """,
                [
                    resolved.lon,
                    resolved.lat,
                    resolved.lon,
                    resolved.lat,
                    resolved.lon + deg_pad,
                    resolved.lon - deg_pad,
                    resolved.lat + deg_pad,
                    resolved.lat - deg_pad,
                    float(eff_radius),
                ],
            ).fetchall()

            for r in rows:
                (
                    pid,
                    sid,
                    sagency,
                    sdate,
                    hcat,
                    cob,
                    rtier,
                    loc_txt,
                    surv_ppl,
                    c22_ppl,
                    interv,
                    intersects,
                    dist_m,
                ) = r
                dyn_state, dyn_reason = classify_polygon_activation(
                    str(hcat),
                    live_bundle.rain_conditions if live_bundle else None,
                    live_bundle.active_alerts if live_bundle else None,
                    simulated_rain_24h_mm=simulated_rain_24h_mm,
                )
                hits.append(
                    StructuralHazardHit(
                        polygon_id=str(pid),
                        match_relation="inside_polygon" if intersects else "within_proximity_buffer",
                        distance_m=0.0 if intersects else float(dist_m),
                        hazard_category=hcat,
                        cobrade_code=cob,
                        risk_tier=rtier,
                        dynamic_state=dyn_state,
                        activation_reason=dyn_reason,
                        sector_locality=loc_txt,
                        surveyed_people_exposed=surv_ppl,
                        censo2022_est_pop_exposed=c22_ppl,
                        recommended_interventions=interv,
                        provenance=DataProvenance(
                            source_id=str(sid),
                            source_agency=str(sagency),
                            reference_date=str(sdate),
                            snapshot_tag=self.snapshot_tag,
                            is_live_data=False,
                            cache_state="offline_compiled",
                        ),
                    )
                )

        # Nearby dams within 25 km
        dam_hits: list[NearbyDamHit] = []
        dams_pq = self._dams_file_for_muni(muni)
        if dams_pq is not None and dams_pq.exists():
            dam_pad = 0.28
            drows = con.execute(
                f"""
                WITH pt AS (
                    SELECT ST_Transform(ST_Point(?, ?), 'EPSG:4326', 'EPSG:5880', always_xy := true) AS pt_5880
                )
                SELECT
                    d.dam_id, d.name, d.purpose, d.risk_category_cri, d.potential_damage_dpa,
                    d.has_public_breach_polygon, d.source_id, d.source_agency,
                    ROUND(
                        ST_Distance(
                            ST_Transform(d.geom, 'EPSG:4326', 'EPSG:5880', always_xy := true),
                            pt.pt_5880
                        ) / 1000.0,
                        2
                    ) AS dist_km
                FROM read_parquet('{dams_pq}') d, pt
                WHERE d.bbox.xmin <= ? AND d.bbox.xmax >= ?
                  AND d.bbox.ymin <= ? AND d.bbox.ymax >= ?
                  AND ST_DWithin(
                        ST_Transform(d.geom, 'EPSG:4326', 'EPSG:5880', always_xy := true),
                        pt.pt_5880,
                        25000.0
                  )
                ORDER BY dist_km ASC
                LIMIT 20
                """,
                [
                    resolved.lon,
                    resolved.lat,
                    resolved.lon + dam_pad,
                    resolved.lon - dam_pad,
                    resolved.lat + dam_pad,
                    resolved.lat - dam_pad,
                ],
            ).fetchall()
            for d in drows:
                dam_hits.append(
                    NearbyDamHit(
                        dam_id=str(d[0]),
                        name=str(d[1]),
                        purpose=str(d[2]),
                        risk_category_cri=d[3],
                        potential_damage_dpa=d[4],
                        has_public_breach_polygon=bool(d[5]),
                        distance_km=float(d[8]),
                        provenance=DataProvenance(
                            source_id=str(d[6]),
                            source_agency=str(d[7]),
                            reference_date=self._manifest().get("built_at_utc", "")[:10],
                            snapshot_tag=self.snapshot_tag,
                            is_live_data=False,
                            cache_state="offline_compiled",
                        ),
                    )
                )

        inside_hits = [h for h in hits if h.match_relation == "inside_polygon"]
        in_high_risk = any(
            h.risk_tier in ("R4_very_high", "R3_high", "zas_self_rescue", "zss_secondary")
            for h in inside_hits
        )
        highest_tier = None
        if inside_hits:
            highest_tier = max(
                (h.risk_tier for h in inside_hits),
                key=lambda t: RISK_TIER_RANK.get(t or "", 0),
            )
        elif hits:
            highest_tier = max(
                (h.risk_tier for h in hits),
                key=lambda t: RISK_TIER_RANK.get(t or "", 0),
            )

        return CheckLocationRiskOutput(
            resolved_location=resolved,
            in_mapped_high_risk_area=in_high_risk,
            highest_structural_risk=highest_tier,
            coverage_caveat=caveat,
            structural_hazards=hits,
            nearby_high_dpa_dams=dam_hits,
            rain_conditions=live_bundle.rain_conditions if live_bundle else None,
            active_alerts=live_bundle.active_alerts if live_bundle else None,
        )

    # ------------------------------------------------------------------
    # Tool 2: get_municipality_risk_profile
    # ------------------------------------------------------------------
    def get_municipality_risk_profile(
        self,
        muni_query: int | str,
        uf: str | None = None,
    ) -> MunicipalityRiskProfile:
        con = self._conn()
        muni = self._resolve_municipality_row(muni_query, uf=uf)
        cm = muni["code_muni"]

        by_cat: dict[str, int] = {}
        by_tier: dict[str, int] = {}
        haz_count = 0
        haz_pq = self._hazards_file_for_muni(muni)
        if haz_pq is not None and haz_pq.exists():
            for cat, cnt in con.execute(
                f"SELECT hazard_category, COUNT(*) FROM read_parquet('{haz_pq}') WHERE code_muni = ? GROUP BY 1",
                [cm],
            ).fetchall():
                by_cat[str(cat)] = int(cnt)
                haz_count += int(cnt)
            for tier, cnt in con.execute(
                f"SELECT risk_tier, COUNT(*) FROM read_parquet('{haz_pq}') WHERE code_muni = ? GROUP BY 1",
                [cm],
            ).fetchall():
                by_tier[str(tier)] = int(cnt)

        fac_inside = 0
        fac_pq = self._facilities_file_for_muni(muni)
        if fac_pq is not None and fac_pq.exists():
            row_fac = con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{fac_pq}') WHERE code_muni = ? AND in_high_risk_polygon",
                [cm],
            ).fetchone()
            fac_inside = int(row_fac[0]) if row_fac else 0

        dams_cnt = 0
        dams_pq = self._dams_file_for_muni(muni)
        if dams_pq is not None and dams_pq.exists():
            row_dam = con.execute(
                f"SELECT COUNT(*) FROM read_parquet('{dams_pq}') WHERE code_muni = ?",
                [cm],
            ).fetchone()
            dams_cnt = int(row_dam[0]) if row_dam else 0

        s2id_total, s2id_rec, s2id_2020, dou_cur = (0, 0, 0, 0)
        s2id_pq = self._s2id_pq()
        if s2id_pq.exists():
            s2id_cols = self._parquet_columns(s2id_pq)
            cur_year = datetime.now(UTC).year
            dou_expr = (
                "COALESCE(SUM(CASE WHEN record_source = 'DOU_PORTARIA_MIDR' "
                f"AND year >= {cur_year} THEN 1 ELSE 0 END), 0)"
                if "record_source" in s2id_cols
                else "0"
            )
            row = con.execute(
                f"""
                SELECT
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status = 'Reconhecido' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN year >= 2020 THEN 1 ELSE 0 END), 0),
                    {dou_expr}
                FROM read_parquet('{s2id_pq}')
                WHERE code_muni = ?
                """,
                [cm],
            ).fetchone()
            if row:
                s2id_total, s2id_rec, s2id_2020, dou_cur = (
                    int(row[0]),
                    int(row[1]),
                    int(row[2]),
                    int(row[3]),
                )

        climate_summary = self._load_climate_projections(con, cm)
        built_date = str(self._manifest().get("built_at_utc", ""))[:10] or "2026-12-06"
        provs = [
            DataProvenance(
                source_id=f"ATLAS_RISCO_{'UF_' + muni['uf'] if muni.get('has_uf_pack') else 'PILOT'}_GEO",
                source_agency="SGB/CPRM + IBGE/CEMADEN BATER + ANA + ANM + Censo 2022",
                reference_date=built_date,
                snapshot_tag=self.snapshot_tag,
                is_live_data=False,
                cache_state="offline_compiled",
            ),
            DataProvenance(
                source_id="MIDR_S2ID_ATLAS_DIGITAL",
                source_agency="MIDR/SEDEC + CEPED/UFSC (Atlas Digital 1991–2025)",
                reference_date="2026-08-06",
                snapshot_tag=self.snapshot_tag,
                is_live_data=False,
                cache_state="offline_compiled",
            ),
        ]
        if climate_summary is not None:
            provs.append(
                DataProvenance(
                    source_id="ADAPTABRASIL_MCTI",
                    source_agency="AdaptaBrasil MCTI / INPE (Projeções 2030/2050)",
                    reference_date=built_date,
                    snapshot_tag=self.snapshot_tag,
                    is_live_data=False,
                    cache_state="offline_compiled",
                )
            )
        if dou_cur > 0:
            provs.append(
                DataProvenance(
                    source_id="DOU_PORTARIAS_MIDR",
                    source_agency="MIDR/SEDEC — Portarias de Reconhecimento no DOU",
                    reference_date=built_date,
                    snapshot_tag=self.snapshot_tag,
                    is_live_data=False,
                    cache_state="offline_compiled",
                )
            )

        return MunicipalityRiskProfile(
            code_muni=cm,
            name_muni=muni["name_muni"],
            uf=muni["uf"],
            is_pilot=muni["is_pilot"],
            has_sgb_mapping=muni["has_sgb_mapping"],
            has_bater_mapping=muni["has_bater_mapping"],
            censo_2022_population=muni["censo_2022_population"],
            censo_2022_households=muni["censo_2022_households"],
            centroid_lat=muni["centroid_lat"],
            centroid_lon=muni["centroid_lon"],
            coverage_caveat=self._coverage_caveat(muni),
            hazard_polygon_count=haz_count,
            hazard_counts_by_category=by_cat,
            hazard_counts_by_tier=by_tier,
            estimated_population_in_high_risk=muni["est_pop_high_risk"],
            estimated_households_in_high_risk=muni["est_dom_high_risk"],
            critical_facilities_inside_risk=fac_inside,
            dams_registered_in_muni_or_25km=dams_cnt,
            s2id_total_records=s2id_total,
            s2id_federal_recognitions=s2id_rec,
            s2id_recent_events_since_2020=s2id_2020,
            dou_recognitions_current_year=dou_cur,
            climate_projections=climate_summary,
            coverage_source=muni["coverage_source"],
            provenance=provs,
        )

    # ------------------------------------------------------------------
    # Tool 3: list_disaster_history
    # ------------------------------------------------------------------
    def list_disaster_history(
        self,
        muni_query: int | str,
        *,
        uf: str | None = None,
        since_year: int | None = None,
        cobrade: str | None = None,
        only_recognized: bool = False,
        limit: int = 50,
    ) -> DisasterHistoryOutput:
        con = self._conn()
        muni = self._resolve_municipality_row(muni_query, uf=uf)
        cm = muni["code_muni"]

        clauses = ["code_muni = ?"]
        params: list[Any] = [cm]
        if since_year is not None:
            clauses.append("year >= ?")
            params.append(int(since_year))
        if cobrade:
            clauses.append("REPLACE(cobrade_code, '.', '') LIKE ?")
            params.append(f"{cobrade.replace('.', '').strip()}%")
        if only_recognized:
            clauses.append("status = 'Reconhecido'")
        where_sql = " AND ".join(clauses)

        s2id_pq = self._s2id_pq()
        if not s2id_pq.exists():
            raise FileNotFoundError(f"Histórico S2iD não encontrado em {s2id_pq}")

        agg = con.execute(
            f"""
            SELECT COUNT(*),
                   COALESCE(SUM(CASE WHEN status = 'Reconhecido' THEN 1 ELSE 0 END), 0)
            FROM read_parquet('{s2id_pq}')
            WHERE {where_sql}
            """,
            params,
        ).fetchone()
        total_cnt, rec_cnt = (int(agg[0]), int(agg[1])) if agg else (0, 0)

        tip_rows = con.execute(
            f"""
            SELECT tipologia, COUNT(*)
            FROM read_parquet('{s2id_pq}')
            WHERE {where_sql}
            GROUP BY 1 ORDER BY 2 DESC
            """,
            params,
        ).fetchall()
        by_tip = {str(r[0]): int(r[1]) for r in tip_rows}

        s2id_cols = self._parquet_columns(s2id_pq)
        rec_src_expr = "record_source" if "record_source" in s2id_cols else "'S2ID_ATLAS_DIGITAL'"
        port_expr = "portaria_dou" if "portaria_dou" in s2id_cols else "NULL::VARCHAR"
        url_expr = "dou_url" if "dou_url" in s2id_cols else "NULL::VARCHAR"

        rows = con.execute(
            f"""
            SELECT protocol_s2id, event_date, register_date, year, cobrade_code,
                   tipologia, disaster_group, status, deaths, injured,
                   homeless_desabrigados, displaced_desalojados,
                   {rec_src_expr} AS record_source,
                   {port_expr} AS portaria_dou,
                   {url_expr} AS dou_url
            FROM read_parquet('{s2id_pq}')
            WHERE {where_sql}
            ORDER BY year DESC, event_date DESC
            LIMIT ?
            """,
            [*params, int(limit)],
        ).fetchall()

        records = [
            DisasterHistoryItem(
                protocol_s2id=str(r[0]),
                event_date=str(r[1]) if r[1] else None,
                register_date=str(r[2]) if r[2] else None,
                year=int(r[3]),
                cobrade_code=str(r[4]),
                tipologia=str(r[5]),
                disaster_group=str(r[6]),
                status=str(r[7]),
                deaths=int(r[8] or 0),
                injured=int(r[9] or 0),
                homeless_desabrigados=int(r[10] or 0),
                displaced_desalojados=int(r[11] or 0),
                record_source=str(r[12] or "S2ID_ATLAS_DIGITAL"),
                portaria_dou=str(r[13]) if r[13] else None,
                dou_url=str(r[14]) if r[14] else None,
            )
            for r in rows
        ]

        provs = [
            DataProvenance(
                source_id="MIDR_S2ID_ATLAS_DIGITAL",
                source_agency="MIDR/SEDEC + CEPED/UFSC (Atlas Digital de Desastres 1991–2025)",
                reference_date="2026-08-06",
                snapshot_tag=self.snapshot_tag,
                is_live_data=False,
                cache_state="offline_compiled",
            )
        ]
        if any(rec.record_source == "DOU_PORTARIA_MIDR" for rec in records):
            built_date = str(self._manifest().get("built_at_utc", ""))[:10] or "2026-12-06"
            provs.append(
                DataProvenance(
                    source_id="DOU_PORTARIAS_MIDR",
                    source_agency="MIDR/SEDEC — Portarias de Reconhecimento no DOU",
                    reference_date=built_date,
                    snapshot_tag=self.snapshot_tag,
                    is_live_data=False,
                    cache_state="offline_compiled",
                )
            )

        return DisasterHistoryOutput(
            code_muni=cm,
            name_muni=muni["name_muni"],
            uf=muni["uf"],
            total_matching_records=total_cnt,
            federal_recognitions_count=rec_cnt,
            summary_by_tipologia=by_tip,
            records=records,
            provenance=provs,
        )

    # ------------------------------------------------------------------
    # Tool 4: get_critical_exposure
    # ------------------------------------------------------------------
    def get_critical_exposure(
        self,
        muni_query: int | str,
        *,
        uf: str | None = None,
        facility_type: str | None = None,
        include_250m_buffer: bool = True,
    ) -> CriticalExposureOutput:
        con = self._conn()
        muni = self._resolve_municipality_row(muni_query, uf=uf)
        cm = muni["code_muni"]

        inside: list[CriticalFacilityExposureItem] = []
        buf250: list[CriticalFacilityExposureItem] = []
        fac_pq = self._facilities_file_for_muni(muni)

        if fac_pq is not None and fac_pq.exists():
            ft_clause = "AND facility_type = ?" if facility_type else ""
            params: list[Any] = [cm]
            if facility_type:
                params.append(facility_type)

            rows = con.execute(
                f"""
                SELECT facility_id, facility_type, name, lat, lon,
                       intersecting_hazard_categories, highest_risk_tier,
                       in_high_risk_polygon, distance_to_nearest_r3_r4_m
                FROM read_parquet('{fac_pq}')
                WHERE code_muni = ? {ft_clause}
                  AND (in_high_risk_polygon OR distance_to_nearest_r3_r4_m <= 250.0)
                ORDER BY in_high_risk_polygon DESC, distance_to_nearest_r3_r4_m ASC
                """,
                params,
            ).fetchall()

            for r in rows:
                item = CriticalFacilityExposureItem(
                    facility_id=str(r[0]),
                    facility_type=r[1],
                    name=str(r[2]),
                    lat=float(r[3]),
                    lon=float(r[4]),
                    intersecting_hazard_categories=list(r[5] or []),
                    highest_risk_tier=r[6],
                    distance_to_nearest_r3_r4_m=float(r[8]),
                )
                if bool(r[7]):
                    inside.append(item)
                elif include_250m_buffer:
                    buf250.append(item)

        built_date = str(self._manifest().get("built_at_utc", ""))[:10] or "2026-12-06"
        return CriticalExposureOutput(
            code_muni=cm,
            name_muni=muni["name_muni"],
            uf=muni["uf"],
            censo_2022_total_population=muni["censo_2022_population"],
            censo_2022_total_households=muni["censo_2022_households"],
            estimated_population_in_high_risk_polygons=muni["est_pop_high_risk"],
            estimated_households_in_high_risk_polygons=muni["est_dom_high_risk"],
            estimation_methodology=(
                "Interseção areal em EPSG:5880 (SIRGAS 2000 / Policônica do Brasil) dos setores censitários "
                "do Censo Demográfico IBGE 2022 com a união geométrica (ST_Union_Agg) dos polígonos R3/R4/ZAS, "
                "evitando dupla contagem; equipamentos CNES (2026-04) e INEP (2025)."
            ),
            facilities_inside_risk_areas=inside,
            facilities_within_250m_buffer=buf250,
            provenance=[
                DataProvenance(
                    source_id="IBGE_CENSO_2022_EXPOSURE",
                    source_agency="IBGE Censo 2022 + CNES 2026-04 + INEP 2025",
                    reference_date=built_date,
                    snapshot_tag=self.snapshot_tag,
                    is_live_data=False,
                    cache_state="offline_compiled",
                )
            ],
        )

    # ------------------------------------------------------------------
    # Tool 5: get_active_alerts
    # ------------------------------------------------------------------
    def get_active_alerts(
        self,
        *,
        muni_query: int | str | None = None,
        uf: str | None = None,
        point_lat: float | None = None,
        point_lon: float | None = None,
        offline: bool = False,
    ) -> ActiveAlertsOutput:
        off = is_offline_mode(offline)
        self._ensure_base_data(offline=off)
        if muni_query is None:
            # Default to Petrópolis if omitted in quick inspection, or return pilot aggregate
            muni_query = 3303906

        muni = self._resolve_municipality_row(muni_query, uf=uf, offline=off)
        cm = muni["code_muni"]

        inmet_alerts, _, inmet_prov = get_inmet_alerts_for_municipality(
            cm, point_lat=point_lat, point_lon=point_lon, offline=off
        )
        cemaden_alerts, cem_alert_prov = get_cemaden_alerts_for_municipality(cm, offline=off)
        stations, max_24h, cem_upd, is_stale, cem_pluv_prov = get_cemaden_gauges_for_municipality(
            cm, offline=off
        )
        # Zero-PII: ALWAYS query Open-Meteo strictly with municipality centroid!
        om_rain, om_prov = fetch_municipality_rain_forecast(
            cm, muni["centroid_lat"], muni["centroid_lon"], offline=off
        )
        inpe_cnt, inpe_max_rf, inpe_alerts, inpe_prov = get_inpe_hotspots_for_municipality(
            cm, offline=off
        )

        # Effective rainfall fusion (CEMADEN valid <6h measured + Open-Meteo quantitative analysis/forecast)
        valid_cem_24 = max_24h if (max_24h is not None and not is_stale) else None
        past_24 = om_rain["past_24h_mm"] if om_rain else 0.0
        past_72 = om_rain["past_72h_mm"] if om_rain else 0.0
        next_3 = om_rain["next_3h_mm"] if om_rain else 0.0
        next_24 = om_rain["next_24h_mm"] if om_rain else 0.0
        next_72 = om_rain["next_72h_mm"] if om_rain else 0.0

        eff_24 = round(max(valid_cem_24 or 0.0, past_24, next_24), 1)
        eff_72 = round(max(past_72, (valid_cem_24 or 0.0) + next_24, next_72), 1)

        rain_summary = RainConditionsSummary(
            code_muni=cm,
            cemaden_max_24h_mm=max_24h,
            cemaden_station_count=len(stations),
            cemaden_updated_utc=cem_upd,
            cemaden_is_stale=is_stale,
            open_meteo_past_24h_mm=om_rain["past_24h_mm"] if om_rain else None,
            open_meteo_past_72h_mm=om_rain["past_72h_mm"] if om_rain else None,
            open_meteo_next_3h_mm=om_rain["next_3h_mm"] if om_rain else None,
            open_meteo_next_24h_mm=om_rain["next_24h_mm"] if om_rain else None,
            open_meteo_next_72h_mm=om_rain["next_72h_mm"] if om_rain else None,
            effective_24h_mm=eff_24,
            effective_72h_mm=eff_72,
            effective_3h_mm=next_3,
        )

        combined_alerts: list[ActiveAlertItem] = [*cemaden_alerts, *inmet_alerts, *inpe_alerts]
        return ActiveAlertsOutput(
            code_muni=cm,
            name_muni=muni["name_muni"],
            uf=muni["uf"],
            offline_mode=off,
            rain_conditions=rain_summary,
            active_alerts=combined_alerts,
            inpe_fire_hotspots_24h=inpe_cnt,
            inpe_max_fire_risk=inpe_max_rf,
            provenance=[inmet_prov, cem_alert_prov, cem_pluv_prov, om_prov, inpe_prov],
        )

    # ------------------------------------------------------------------
    # Tool 6: get_dataset_status
    # ------------------------------------------------------------------
    def get_dataset_status(self) -> DatasetStatusOutput:
        manifest = self._manifest()
        files_meta = manifest.get("files") or {}
        expected = [
            "municipalities_br.parquet",
            "hazard_polygons_pilot.parquet",
            "dams_pilot.parquet",
            "critical_facilities_pilot.parquet",
            "cep_centroids_pilot.parquet",
            "s2id_history_br.parquet",
        ]
        statuses: list[DatasetFileStatus] = []
        for fn in expected:
            p = self.data_dir / fn
            m = files_meta.get(fn) or {}
            statuses.append(
                DatasetFileStatus(
                    filename=fn,
                    exists=p.exists(),
                    size_bytes=p.stat().st_size if p.exists() else 0,
                    row_count=m.get("row_count"),
                    sha256=m.get("sha256"),
                )
            )

        try:
            import geocodebr  # type: ignore[import-not-found] # noqa: F401

            has_geocodebr = True
        except ImportError:
            has_geocodebr = False

        return DatasetStatusOutput(
            data_dir=str(self.data_dir),
            snapshot_tag=self.snapshot_tag,
            built_at_utc=manifest.get("built_at_utc"),
            pilot_municipalities=[
                {
                    "code_muni": cm,
                    "name": str(meta["name"]),
                    "uf": str(meta["uf"]),
                    "archetype": str(meta["archetype"]),
                }
                for cm, meta in PILOT_MUNICIPALITIES.items()
            ],
            files=statuses,
            live_cache_files=list_live_cache_files(),
            installed_uf_packs=list_installed_uf_packs(self._state_roots()),
            geocodebr_available=has_geocodebr,
        )

    # ------------------------------------------------------------------
    # Web Browser Map Export / API Helpers
    # ------------------------------------------------------------------
    def get_web_bootstrap(
        self,
        city_codes: list[int] | None = None,
        *,
        web_pack_dir: Path | None = None,
        static_export: bool = False,
        has_live_national: bool = False,
    ) -> dict[str, Any]:
        codes = list(city_codes) if city_codes else list(PILOT_MUNICIPALITIES.keys())
        profiles = [self.get_municipality_risk_profile(cm).model_dump(mode="json") for cm in codes]
        pack_dir = self._web_pack_dir(web_pack_dir)
        has_pmtiles = pack_dir is not None and (pack_dir / "atlas_risco_br.pmtiles").is_file()
        parquet_names = (
            "muni_index_br.parquet",
            "cep_centroids_br.parquet",
            "s2id_history_br.parquet",
            "dams_br.parquet",
            "facilities_exposed_br.parquet",
            "hazards_mapped_br.parquet",
        )
        has_duckdb_wasm = pack_dir is not None and all((pack_dir / fn).is_file() for fn in parquet_names)
        total_munis = 0
        muni_pq = self._muni_pq()
        if muni_pq.exists():
            row_m = self._conn().execute(f"SELECT COUNT(*) FROM read_parquet('{muni_pq}')").fetchone()
            total_munis = int(row_m[0]) if row_m else 0
        installed_ufs = list_installed_uf_packs(self._state_roots())
        uf_count = len(installed_ufs)
        if pack_dir is not None and (pack_dir / "web_manifest.json").is_file():
            try:
                wman = json.loads((pack_dir / "web_manifest.json").read_text(encoding="utf-8"))
                uf_count = max(uf_count, int(wman.get("installed_uf_count") or 0))
            except Exception:
                pass
        pmtiles_url = (
            "./data/atlas_risco_br.pmtiles"
            if (static_export and has_pmtiles)
            else ("/api/pmtiles" if has_pmtiles else None)
        )
        return {
            "snapshot_tag": self.snapshot_tag,
            "built_at_utc": self._manifest().get("built_at_utc"),
            "installed_uf_count": uf_count,
            "total_municipalities": total_munis,
            "has_pmtiles": has_pmtiles,
            "pmtiles_url": pmtiles_url,
            "has_duckdb_wasm": has_duckdb_wasm,
            "has_live_national": True if not static_export else has_live_national,
            "cities": profiles,
        }

    def get_city_web_bundle(self, code_muni: int) -> dict[str, Any]:
        con = self._conn()
        muni = self._resolve_municipality_row(code_muni)
        profile = self.get_municipality_risk_profile(code_muni).model_dump(mode="json")
        history = self.list_disaster_history(code_muni, limit=40).model_dump(mode="json")
        exposure = self.get_critical_exposure(code_muni).model_dump(mode="json")

        # Hazard GeoJSON
        haz_features: list[dict[str, Any]] = []
        haz_pq = self._hazards_file_for_muni(muni)
        if haz_pq is not None and haz_pq.exists():
            rows = con.execute(
                f"""
                SELECT polygon_id, source_id, source_agency, survey_date,
                       hazard_category, cobrade_code, risk_tier, sector_locality,
                       surveyed_people_exposed, censo2022_est_pop_exposed,
                       censo2022_est_dom_exposed, recommended_interventions,
                       ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.00008))
                FROM read_parquet('{haz_pq}')
                WHERE code_muni = ?
                """,
                [int(code_muni)],
            ).fetchall()
            for r in rows:
                haz_features.append(
                    {
                        "type": "Feature",
                        "geometry": json.loads(r[12]),
                        "properties": {
                            "polygon_id": r[0],
                            "source_id": r[1],
                            "source_agency": r[2],
                            "survey_date": r[3],
                            "hazard_category": r[4],
                            "cobrade_code": r[5],
                            "risk_tier": r[6],
                            "sector_locality": r[7],
                            "surveyed_people_exposed": r[8],
                            "censo2022_est_pop_exposed": r[9],
                            "censo2022_est_dom_exposed": r[10],
                            "recommended_interventions": r[11],
                        },
                    }
                )

        # Exposed Facilities GeoJSON
        fac_features: list[dict[str, Any]] = []
        fac_pq = self._facilities_file_for_muni(muni)
        if fac_pq is not None and fac_pq.exists():
            frows = con.execute(
                f"""
                SELECT facility_id, facility_type, name, lon, lat,
                       intersecting_hazard_categories, highest_risk_tier,
                       in_high_risk_polygon, distance_to_nearest_r3_r4_m
                FROM read_parquet('{fac_pq}')
                WHERE code_muni = ?
                  AND (in_high_risk_polygon OR distance_to_nearest_r3_r4_m <= 250.0)
                """,
                [int(code_muni)],
            ).fetchall()
            for r in frows:
                fac_features.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [float(r[3]), float(r[4])]},
                        "properties": {
                            "facility_id": r[0],
                            "facility_type": r[1],
                            "name": r[2],
                            "intersecting_hazard_categories": list(r[5] or []),
                            "highest_risk_tier": r[6],
                            "in_high_risk_polygon": bool(r[7]),
                            "distance_to_nearest_r3_r4_m": float(r[8]),
                        },
                    }
                )

        # Dams GeoJSON (within municipality or 25 km)
        dam_features: list[dict[str, Any]] = []
        dams_pq = self._dams_file_for_muni(muni)
        if dams_pq is not None and dams_pq.exists():
            drows = con.execute(
                f"""
                SELECT dam_id, name, purpose, risk_category_cri, potential_damage_dpa,
                       has_public_breach_polygon, source_agency, lon, lat
                FROM read_parquet('{dams_pq}')
                WHERE code_muni = ?
                """,
                [int(code_muni)],
            ).fetchall()
            for r in drows:
                dam_features.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [float(r[7]), float(r[8])]},
                        "properties": {
                            "dam_id": r[0],
                            "name": r[1],
                            "purpose": r[2],
                            "risk_category_cri": r[3],
                            "potential_damage_dpa": r[4],
                            "has_public_breach_polygon": bool(r[5]),
                            "source_agency": r[6],
                        },
                    }
                )

        # Compact CEP dictionary for zero-backend static lookup
        cep_index: dict[str, list[Any]] = {}
        uf_dir = self._find_uf_dir(muni["uf"])
        cep_pq = (
            (uf_dir / f"cep_centroids_{muni['uf']}.parquet")
            if uf_dir is not None and (uf_dir / f"cep_centroids_{muni['uf']}.parquet").exists()
            else self._cep_pq()
        )
        if cep_pq.exists():
            crows = con.execute(
                f"""
                SELECT cep, lon, lat, spread_radius_m, is_general_cep
                FROM read_parquet('{cep_pq}')
                WHERE code_muni = ?
                """,
                [int(code_muni)],
            ).fetchall()
            for c, lon, lat, spr, gen in crows:
                cep_index[str(c)] = [
                    round(float(lon), 6),
                    round(float(lat), 6),
                    round(float(spr or 150.0), 1),
                    bool(gen),
                ]

        return {
            "profile": profile,
            "exposure": exposure,
            "history": history,
            "hazards_geojson": {"type": "FeatureCollection", "features": haz_features},
            "facilities_geojson": {"type": "FeatureCollection", "features": fac_features},
            "dams_geojson": {"type": "FeatureCollection", "features": dam_features},
            "cep_index": cep_index,
        }

    def get_city_live_web_bundle(self, code_muni: int, *, offline: bool = False) -> dict[str, Any]:
        off = is_offline_mode(offline)
        alerts_out = self.get_active_alerts(muni_query=code_muni, offline=off)
        stations, _, _, _, _ = get_cemaden_gauges_for_municipality(code_muni, offline=off)
        _, inmet_polys, _ = get_inmet_alerts_for_municipality(code_muni, offline=off)

        gauge_features = [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(st["lon"]), float(st["lat"])],
                },
                "properties": st,
            }
            for st in stations
            if st.get("lat") is not None and st.get("lon") is not None
        ]

        return {
            "alerts": alerts_out.model_dump(mode="json"),
            "gauges_geojson": {"type": "FeatureCollection", "features": gauge_features},
            "inmet_geojson": {"type": "FeatureCollection", "features": inmet_polys},
        }
