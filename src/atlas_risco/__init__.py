"""atlas-risco-br: Open-source, local-first Brazilian Climate & Disaster Risk Engine."""

from __future__ import annotations

from atlas_risco.engine import AtlasEngine
from atlas_risco.models import (
    ActiveAlertsOutput,
    CheckLocationRiskInput,
    CheckLocationRiskOutput,
    ClimateProjectionSummary,
    CriticalExposureOutput,
    DataProvenance,
    DatasetStatusOutput,
    DisasterHistoryOutput,
    HazardClimateProjection,
    MunicipalityRiskProfile,
)
from atlas_risco.safety import SafetyNotice

__version__ = "0.2.1"
__all__ = [
    "__version__",
    "AtlasEngine",
    "SafetyNotice",
    "DataProvenance",
    "CheckLocationRiskInput",
    "CheckLocationRiskOutput",
    "ClimateProjectionSummary",
    "HazardClimateProjection",
    "MunicipalityRiskProfile",
    "DisasterHistoryOutput",
    "CriticalExposureOutput",
    "ActiveAlertsOutput",
    "DatasetStatusOutput",
]
