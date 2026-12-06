"""atlas-risco-br: Open-source, local-first Brazilian Climate & Disaster Risk Engine."""

from __future__ import annotations

from atlas_risco.engine import AtlasEngine
from atlas_risco.models import (
    ActiveAlertsOutput,
    CheckLocationRiskInput,
    CheckLocationRiskOutput,
    CriticalExposureOutput,
    DataProvenance,
    DatasetStatusOutput,
    DisasterHistoryOutput,
    MunicipalityRiskProfile,
)
from atlas_risco.safety import SafetyNotice

__version__ = "0.1.0"
__all__ = [
    "__version__",
    "AtlasEngine",
    "SafetyNotice",
    "DataProvenance",
    "CheckLocationRiskInput",
    "CheckLocationRiskOutput",
    "MunicipalityRiskProfile",
    "DisasterHistoryOutput",
    "CriticalExposureOutput",
    "ActiveAlertsOutput",
    "DatasetStatusOutput",
]
