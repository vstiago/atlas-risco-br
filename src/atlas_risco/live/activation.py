"""3-state DynamicActivationState classifier (baseline / pluviometric_watch / official_alert_active)."""

from __future__ import annotations

import unicodedata

from atlas_risco.constants import (
    NON_PLUVIAL_HAZARDS,
    RAIN_WATCH_THRESHOLDS,
    DynamicActivationState,
)
from atlas_risco.models import ActiveAlertItem, RainConditionsSummary

_NON_PLUVIAL_INMET_TERMS = (
    "onda de calor",
    "baixa umidade",
    "umidade relativa",
    "geada",
    "declinio de temperatura",
    "onda de frio",
    "nevoeiro",
    "ressaca",
)

_PLUVIAL_INMET_TERMS = (
    "chuva",
    "tempestade",
    "alagament",
    "inundac",
    "enxurrad",
    "granizo",
)


def _normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return stripped.lower()


def is_heatwave_inmet_event(event_type: str, headline: str = "") -> bool:
    """Return True when an INMET warning represents a heatwave ('Onda de Calor')."""
    return "onda de calor" in _normalize_text(f"{event_type} {headline}")


def is_pluvial_inmet_event(event_type: str, headline: str = "") -> bool:
    """Return False for non-pluvial INMET warnings (heatwave, frost, fog, dry air) unless pluvial terms exist."""
    norm = _normalize_text(f"{event_type} {headline}")
    if any(term in norm for term in _PLUVIAL_INMET_TERMS):
        return True
    if any(term in norm for term in _NON_PLUVIAL_INMET_TERMS):
        return False
    return True


def classify_polygon_activation(
    hazard_category: str,
    rain: RainConditionsSummary | None,
    alerts: list[ActiveAlertItem] | None,
    *,
    simulated_rain_24h_mm: float | None = None,
) -> tuple[DynamicActivationState, str | None]:
    """Compute visual/analytical 3-state activation without fabricating rain alerts for non-pluvial hazards."""
    # 1. Official government alert active
    if alerts:
        for al in alerts:
            if al.agency == "CEMADEN":
                ev = _normalize_text(al.event_type)
                if hazard_category in ("landslide", "debris_flow") and ("massa" in ev or "desliz" in ev):
                    return "official_alert_active", f"Alerta oficial CEMADEN vigente: {al.headline}"
                if hazard_category in ("flood", "flash_flood") and "hidrol" in ev:
                    return "official_alert_active", f"Alerta oficial CEMADEN vigente: {al.headline}"
            if al.agency == "INMET" and al.severity in ("high", "extreme"):
                if hazard_category not in NON_PLUVIAL_HAZARDS and is_pluvial_inmet_event(
                    al.event_type, al.headline
                ):
                    return "official_alert_active", f"Aviso oficial INMET ({al.severity}): {al.headline}"

    # 2. Non-pluvial hazards (Maceió evaporite subsidence, Brumadinho dam-breach ZAS) stay structural
    if hazard_category in NON_PLUVIAL_HAZARDS:
        return (
            "baseline_structural",
            "Risco estrutural não-pluviométrico (não acionado automaticamente por limiar de chuva).",
        )

    # 3. Pluviometric watch (measured CEMADEN 24h OR Open-Meteo past-72h/next-24h OR user simulation)
    thresholds = RAIN_WATCH_THRESHOLDS.get(hazard_category)
    if not thresholds:
        return "baseline_structural", None

    mm_24 = simulated_rain_24h_mm if simulated_rain_24h_mm is not None else (
        rain.effective_24h_mm if rain else 0.0
    )
    mm_72 = (
        max(mm_24, rain.effective_72h_mm if rain else 0.0)
        if simulated_rain_24h_mm is not None
        else (rain.effective_72h_mm if rain else 0.0)
    )
    mm_3 = rain.effective_3h_mm if (rain and simulated_rain_24h_mm is None) else mm_24 * 0.35

    if "mm_24h" in thresholds and mm_24 >= thresholds["mm_24h"]:
        tag = "Simulação" if simulated_rain_24h_mm is not None else "Chuva 24h"
        return (
            "pluviometric_watch",
            f"{tag} ({mm_24:.1f} mm/24h) >= limiar de atenção ({thresholds['mm_24h']:.0f} mm).",
        )
    if "mm_72h" in thresholds and mm_72 >= thresholds["mm_72h"]:
        return (
            "pluviometric_watch",
            f"Acumulado 72h ({mm_72:.1f} mm) >= limiar de atenção ({thresholds['mm_72h']:.0f} mm).",
        )
    if "mm_3h" in thresholds and mm_3 >= thresholds["mm_3h"]:
        return (
            "pluviometric_watch",
            f"Chuva prevista 3h ({mm_3:.1f} mm) >= limiar de enxurrada ({thresholds['mm_3h']:.0f} mm).",
        )

    return "baseline_structural", None
