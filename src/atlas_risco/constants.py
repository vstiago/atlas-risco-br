"""Core constants, pilot municipalities, COBRADE taxonomy, and rain thresholds."""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path
from typing import Final, Literal

HazardCategory = Literal[
    "flood",
    "flash_flood",
    "landslide",
    "debris_flow",
    "dam_breach_zas",
    "erosion_subsidence",
]

RiskTier = Literal[
    "R4_very_high",
    "R3_high",
    "susceptible_high",
    "zas_self_rescue",
    "zss_secondary",
    "river_corridor",
]

DynamicActivationState = Literal[
    "baseline_structural",
    "pluviometric_watch",
    "official_alert_active",
]

PLUVIAL_HAZARDS: Final[frozenset[str]] = frozenset(
    {"flood", "flash_flood", "landslide", "debris_flow"}
)
NON_PLUVIAL_HAZARDS: Final[frozenset[str]] = frozenset(
    {"dam_breach_zas", "erosion_subsidence"}
)

# Rain Watch thresholds (mm) for dynamic pluviometric state classification
RAIN_WATCH_THRESHOLDS: Final[dict[str, dict[str, float]]] = {
    "landslide": {"mm_24h": 30.0, "mm_72h": 80.0},
    "debris_flow": {"mm_24h": 30.0, "mm_72h": 80.0},
    "flood": {"mm_3h": 20.0, "mm_24h": 50.0},
    "flash_flood": {"mm_3h": 20.0, "mm_24h": 50.0},
}

RISK_TIER_RANK: Final[dict[str, int]] = {
    "R4_very_high": 6,
    "zas_self_rescue": 5,
    "R3_high": 4,
    "zss_secondary": 3,
    "susceptible_high": 2,
    "river_corridor": 1,
}

PILOT_MUNICIPALITIES: Final[dict[int, dict[str, str | float]]] = {
    4314902: {
        "name": "Porto Alegre",
        "uf": "RS",
        "archetype": "Fluvial & urban floods (Guaíba basin, ANA 2025 RS Flood Risk, S2iD 2024)",
        "lat": -30.0346,
        "lon": -51.2177,
    },
    3303906: {
        "name": "Petrópolis",
        "uf": "RJ",
        "archetype": "Steep-slope landslides & flash floods (dense BATER + SGB R3/R4 + CEMADEN)",
        "lat": -22.5050,
        "lon": -43.1786,
    },
    3550704: {
        "name": "São Sebastião",
        "uf": "SP",
        "archetype": "Coastal Serra do Mar debris flows & flash floods (corrida de massa / enxurrada)",
        "lat": -23.7600,
        "lon": -45.4097,
    },
    2611606: {
        "name": "Recife",
        "uf": "PE",
        "archetype": "Urban hillside landslides & coastal/lowland floods (BATER + SGB R3/R4)",
        "lat": -8.0476,
        "lon": -34.8770,
    },
    2704302: {
        "name": "Maceió",
        "uf": "AL",
        "archetype": "Geological evaporite subsidence/collapse R4 + urban hillsides & floods",
        "lat": -9.6658,
        "lon": -35.7353,
    },
    3109006: {
        "name": "Brumadinho",
        "uf": "MG",
        "archetype": "Mining dam-breach ZAS/ZSS polygons (ANM Manchas) & high-DPA SNISB dams",
        "lat": -20.1422,
        "lon": -44.2008,
    },
}

PILOT_CODES: Final[tuple[int, ...]] = tuple(PILOT_MUNICIPALITIES.keys())
PILOT_UFS: Final[tuple[str, ...]] = ("RS", "RJ", "SP", "PE", "AL", "MG")
ALL_UFS: Final[tuple[str, ...]] = (
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
    "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
    "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
)
DEFAULT_GITHUB_REPO: Final[str] = "vstiago/atlas-risco-br"

DEFAULT_BROWSER_UA: Final[str] = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

EMERGENCY_CONTACTS: Final[dict[str, str]] = {
    "defesa_civil": "199",
    "bombeiros": "193",
    "samu": "192",
    "defesa_civil_alerta": "Cell Broadcast (4G/5G sem cadastro)",
}

SAFETY_DISCLAIMER_PT: Final[str] = (
    "AVISO DE SEGURANÇA DE VIDA: Ferramenta informativa não-oficial baseada em dados públicos compilados. "
    "A ausência de polígono mapeado NÃO garante ausência de risco. Não substitui alertas oficiais nem ordens de evacuação. "
    "Em emergência, acione imediatamente a Defesa Civil (199), Corpo de Bombeiros (193) ou SAMU (192) "
    "e siga os avisos do Defesa Civil Alerta (Cell Broadcast)."
)


def strip_accents(text: str) -> str:
    """Normalize Portuguese text to uppercase ASCII without diacritics for lexical matching."""
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).upper().strip()


def classify_hazard_category(
    tipologia: str | None,
    cobrade: str | None = None,
    default: HazardCategory = "landslide",
) -> HazardCategory:
    """Normalize SGB/BATER/S2iD typology strings & COBRADE codes into canonical HazardCategory."""
    t = strip_accents(tipologia or "")
    c = (cobrade or "").strip().replace(".", "")

    if any(
        kw in t
        for kw in ("SUBSID", "AFUND", "COLAPSO", "SOLAP", "EROS", "CARCAVA", "CAVIDAD")
    ) or c.startswith(("114", "115")):
        return "erosion_subsidence"
    if "CORRIDA" in t or c.startswith("1133"):
        return "debris_flow"
    if "ENXURRADA" in t or c.startswith("122"):
        return "flash_flood"
    if any(kw in t for kw in ("INUNDA", "ALAGAM", "ENCHENTE", "MAR")) or c.startswith(("121", "123")):
        return "flood"
    if any(kw in t for kw in ("BARRAG", "ROMPIMENTO", "MANCHA")) or c.startswith("241"):
        return "dam_breach_zas"
    if any(kw in t for kw in ("DESLIZ", "MOVIMENTO", "MASSA", "QUEDA", "ROCHA", "TOMBAM", "ESCORREG")) or c.startswith("113"):
        return "landslide"
    return default


def resolve_data_dir(explicit: str | Path | None = None) -> Path:
    """Locate compiled GeoParquet snapshot directory deterministically."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit))
    env_dir = os.environ.get("ATLAS_RISCO_DATA_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    # Repo-local checkout path
    repo_pilot = Path(__file__).resolve().parents[2] / "data" / "pilot"
    candidates.extend(
        [
            repo_pilot,
            Path.cwd() / "data" / "pilot",
            Path.home() / ".local" / "share" / "atlas-risco-br" / "pilot",
        ]
    )
    for cand in candidates:
        if (cand / "manifest.json").exists() or (cand / "municipalities_br.parquet").exists():
            return cand
    return repo_pilot


def resolve_states_dir(explicit_states_dir: str | Path | None = None) -> Path:
    """Locate default directory storing downloaded/compiled per-UF GeoParquet partitions."""
    if explicit_states_dir is not None:
        return Path(explicit_states_dir)
    env_dir = os.environ.get("ATLAS_RISCO_STATES_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".local" / "share" / "atlas-risco-br" / "states"


def is_offline_mode(offline_flag: bool = False) -> bool:
    """Return True if forced offline via CLI flag or ATLAS_RISCO_OFFLINE=1."""
    if offline_flag:
        return True
    val = os.environ.get("ATLAS_RISCO_OFFLINE", "").strip().lower()
    return val in {"1", "true", "yes", "on"}
