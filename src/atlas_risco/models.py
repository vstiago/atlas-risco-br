"""Strict Pydantic v2 input/output contracts for atlas-risco-br."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from atlas_risco.constants import DynamicActivationState, HazardCategory, RiskTier
from atlas_risco.safety import SafetyNotice, default_safety_notice


class DataProvenance(BaseModel):
    source_id: str
    source_agency: str
    reference_date: date | datetime | str
    snapshot_tag: str
    is_live_data: bool
    cache_state: Literal[
        "offline_compiled",
        "live_fresh",
        "cached_fallback",
        "stale_warning",
        "unavailable_offline",
    ]


class RainConditionsSummary(BaseModel):
    code_muni: int
    cemaden_max_24h_mm: float | None = None
    cemaden_station_count: int = 0
    cemaden_updated_utc: str | None = None
    cemaden_is_stale: bool = False
    open_meteo_past_24h_mm: float | None = None
    open_meteo_past_72h_mm: float | None = None
    open_meteo_next_3h_mm: float | None = None
    open_meteo_next_24h_mm: float | None = None
    open_meteo_next_72h_mm: float | None = None
    effective_24h_mm: float = 0.0
    effective_72h_mm: float = 0.0
    effective_3h_mm: float = 0.0
    query_scope: str = "municipality_centroid_zero_pii"


class ActiveAlertItem(BaseModel):
    alert_id: str
    agency: Literal["INMET", "CEMADEN", "INPE_QUEIMADAS"]
    event_type: str
    severity: Literal["moderate", "high", "very_high", "extreme"]
    spatial_scope: Literal["alert_polygon_intersects_point", "municipality_wide"]
    onset_utc: datetime | str | None = None
    expires_utc: datetime | str | None = None
    headline: str
    instructions: str | None = None
    provenance: DataProvenance


# --- Tool 1: check_location_risk ---
class CheckLocationRiskInput(BaseModel):
    lat: float | None = Field(None, ge=-34.0, le=6.0, description="Latitude WGS84/SIRGAS2000")
    lon: float | None = Field(None, ge=-74.5, le=-28.5, description="Longitude WGS84/SIRGAS2000")
    cep: str | None = Field(
        None,
        pattern=r"^\d{5}-?\d{3}$",
        description="8-digit Brazilian CEP (resolved locally)",
    )
    address: str | None = Field(
        None,
        description="Street address (requires local [geocode] extra; never transmitted)",
    )
    proximity_radius_m: int = Field(500, ge=0, le=5000, description="Proximity buffer in meters")
    include_live_alerts: bool = Field(
        False,
        description="Also retrieve municipality-wide live INMET/CEMADEN/INPE/rain state",
    )

    @model_validator(mode="after")
    def _validate_location_locator(self) -> CheckLocationRiskInput:
        has_coords = self.lat is not None or self.lon is not None
        if has_coords and (self.lat is None or self.lon is None):
            raise ValueError("Both 'lat' and 'lon' must be provided together.")
        if not has_coords and not self.cep and not self.address:
            raise ValueError("Provide either (lat, lon), 'cep', or 'address'.")
        return self


class ResolvedLocation(BaseModel):
    lat: float
    lon: float
    precision: Literal[
        "exact_coordinates",
        "cnefe_house_number",
        "cnefe_street",
        "cep_centroid",
        "general_municipality_cep",
        "municipality_seat",
    ]
    uncertainty_radius_m: float = 0.0
    uncertainty_warning: str | None = None
    code_muni: int
    name_muni: str
    uf: str
    h3_r7: str | None = None


class StructuralHazardHit(BaseModel):
    polygon_id: str
    match_relation: Literal["inside_polygon", "within_proximity_buffer"]
    distance_m: float
    hazard_category: HazardCategory
    cobrade_code: str | None = None
    risk_tier: RiskTier
    dynamic_state: DynamicActivationState = "baseline_structural"
    activation_reason: str | None = None
    sector_locality: str | None = None
    surveyed_people_exposed: int | None = None
    censo2022_est_pop_exposed: int | None = None
    recommended_interventions: str | None = None
    provenance: DataProvenance


class NearbyDamHit(BaseModel):
    dam_id: str
    name: str
    purpose: str
    risk_category_cri: str | None = None
    potential_damage_dpa: str | None = None
    distance_km: float
    has_public_breach_polygon: bool
    provenance: DataProvenance


class CheckLocationRiskOutput(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    resolved_location: ResolvedLocation
    in_mapped_high_risk_area: bool
    highest_structural_risk: RiskTier | None = None
    coverage_caveat: str
    structural_hazards: list[StructuralHazardHit] = Field(default_factory=list)
    nearby_high_dpa_dams: list[NearbyDamHit] = Field(default_factory=list)
    rain_conditions: RainConditionsSummary | None = None
    active_alerts: list[ActiveAlertItem] | None = None


class HazardClimateProjection(BaseModel):
    indicator_id: int
    hazard_name: str
    present_score: float | None = None
    present_class: str | None = None
    y2030_optimistic: float | None = None
    y2030_pessimistic: float | None = None
    y2050_optimistic: float | None = None
    y2050_optimistic_class: str | None = None
    y2050_pessimistic: float | None = None
    y2050_pessimistic_class: str | None = None
    delta_2050_pessimistic: float | None = None
    trend_2050: Literal["increasing", "stable", "decreasing", "unavailable"] = "unavailable"


class ClimateProjectionSummary(BaseModel):
    source_agency: str = "AdaptaBrasil MCTI / INPE"
    scenarios_note: str = (
        "Cenários Otimista (RCP4.5 / SSP2-4.5) e Pessimista (RCP8.5 / SSP5-8.5) em escala 0–1 para 2030 e 2050."
    )
    landslide: HazardClimateProjection | None = None
    flood_flash_flood: HazardClimateProjection | None = None
    water_stress_drought: HazardClimateProjection | None = None


# --- Tool 2: get_municipality_risk_profile ---
class MunicipalityRiskProfile(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    code_muni: int
    name_muni: str
    uf: str
    is_pilot: bool
    has_sgb_mapping: bool
    has_bater_mapping: bool
    censo_2022_population: int
    censo_2022_households: int
    centroid_lat: float
    centroid_lon: float
    coverage_caveat: str
    hazard_polygon_count: int
    hazard_counts_by_category: dict[str, int] = Field(default_factory=dict)
    hazard_counts_by_tier: dict[str, int] = Field(default_factory=dict)
    estimated_population_in_high_risk: int = 0
    estimated_households_in_high_risk: int = 0
    critical_facilities_inside_risk: int = 0
    dams_registered_in_muni_or_25km: int = 0
    s2id_total_records: int = 0
    s2id_federal_recognitions: int = 0
    s2id_recent_events_since_2020: int = 0
    dou_recognitions_current_year: int = 0
    climate_projections: ClimateProjectionSummary | None = None
    coverage_source: Literal["uf_pack", "pilot_pack", "municipal_only"] = "municipal_only"
    provenance: list[DataProvenance] = Field(default_factory=list)


# --- Tool 3: list_disaster_history ---
class DisasterHistoryItem(BaseModel):
    protocol_s2id: str
    event_date: date | str | None = None
    register_date: date | str | None = None
    year: int
    cobrade_code: str
    tipologia: str
    disaster_group: str
    status: str
    deaths: int = 0
    injured: int = 0
    homeless_desabrigados: int = 0
    displaced_desalojados: int = 0
    record_source: str = "S2ID_ATLAS_DIGITAL"
    portaria_dou: str | None = None
    dou_url: str | None = None


class DisasterHistoryOutput(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    code_muni: int
    name_muni: str
    uf: str
    total_matching_records: int
    federal_recognitions_count: int
    summary_by_tipologia: dict[str, int] = Field(default_factory=dict)
    records: list[DisasterHistoryItem] = Field(default_factory=list)
    provenance: list[DataProvenance] = Field(default_factory=list)


# --- Tool 4: get_critical_exposure ---
class CriticalFacilityExposureItem(BaseModel):
    facility_id: str
    facility_type: Literal["hospital_upa", "ubs_health_clinic", "school"]
    name: str
    lat: float
    lon: float
    intersecting_hazard_categories: list[HazardCategory] = Field(default_factory=list)
    highest_risk_tier: RiskTier | None = None
    distance_to_nearest_r3_r4_m: float


class CriticalExposureOutput(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    code_muni: int
    name_muni: str
    uf: str
    censo_2022_total_population: int
    censo_2022_total_households: int
    estimated_population_in_high_risk_polygons: int
    estimated_households_in_high_risk_polygons: int
    estimation_methodology: str
    facilities_inside_risk_areas: list[CriticalFacilityExposureItem] = Field(default_factory=list)
    facilities_within_250m_buffer: list[CriticalFacilityExposureItem] = Field(default_factory=list)
    provenance: list[DataProvenance] = Field(default_factory=list)


# --- Tool 5: get_active_alerts ---
class ActiveAlertsOutput(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    code_muni: int | None = None
    name_muni: str | None = None
    uf: str | None = None
    offline_mode: bool = False
    rain_conditions: RainConditionsSummary | None = None
    active_alerts: list[ActiveAlertItem] = Field(default_factory=list)
    inpe_fire_hotspots_24h: int = 0
    inpe_max_fire_risk: float | None = None
    provenance: list[DataProvenance] = Field(default_factory=list)


# --- Tool 6: get_dataset_status ---
class DatasetFileStatus(BaseModel):
    filename: str
    exists: bool
    size_bytes: int = 0
    row_count: int | None = None
    sha256: str | None = None


class DatasetStatusOutput(BaseModel):
    safety_notice: SafetyNotice = Field(default_factory=default_safety_notice)
    data_dir: str
    snapshot_tag: str
    built_at_utc: str | None = None
    pilot_municipalities: list[dict[str, str | int]] = Field(default_factory=list)
    files: list[DatasetFileStatus] = Field(default_factory=list)
    live_cache_files: list[str] = Field(default_factory=list)
    installed_uf_packs: list[dict[str, Any]] = Field(default_factory=list)
    geocodebr_available: bool = False
