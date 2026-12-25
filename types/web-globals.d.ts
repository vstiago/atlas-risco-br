/* Ambient browser global declarations for Atlas Risco BR static web client. */

interface AtlasCardPalette {
  appName: string;
  accent: string;
  accentSoft: string;
  accentInk: string;
  accentBorder: string;
  defaultBaseUrl: string;
}

interface AtlasShareCardInput {
  siteId?: string;
  appName?: string;
  slug?: string;
  title?: string;
  subtitle?: string;
  category?: string;
  competencia?: string;
  highlights?: readonly string[];
  legalBasis?: string;
  shareUrl?: string;
  defaultBaseUrl?: string;
}

interface AtlasSafeCardPayload {
  siteId: string;
  appName: string;
  slug: string;
  title: string;
  subtitle: string;
  category: string;
  competencia: string;
  highlights: string[];
  legalBasis: string;
  qrUrl: string;
  routeLabel: string;
}

type AtlasSafeCardResult =
  | { ok: true; payload: AtlasSafeCardPayload }
  | { ok: false; error: string };

type AtlasDownloadCardResult =
  | { ok: true; dataUrl: string; filename: string }
  | { ok: false; error: string };

interface AtlasPiiOptions {
  ignoreLabels?: readonly string[];
  extraForbiddenKeys?: Iterable<string>;
  allowedKeys?: Iterable<string>;
  rejectEmptyForbiddenKeys?: boolean;
}

type AtlasThemeMode = "auto" | "light" | "dark";
type AtlasEffectiveTheme = "light" | "dark";
type AtlasFontScale = "sm" | "md" | "lg" | "xl";

interface AtlasThemeState {
  mode: AtlasThemeMode;
  resolved: AtlasEffectiveTheme;
}

interface AtlasEcoPrefsOptions {
  cycle?: "tri" | "binary";
  legacyThemeKey?: string;
  legacyFontKey?: string;
  themeButton?: HTMLElement | null;
  fontDecBtn?: HTMLElement | null;
  fontResetBtn?: HTMLElement | null;
  fontIncBtn?: HTMLElement | null;
  onThemeChange?: ((state: AtlasThemeState) => void) | null;
  win?: Window | null;
  doc?: Document | null;
}

interface AtlasEcoPrefsController {
  getThemeMode: () => AtlasThemeMode;
  getResolvedTheme: () => AtlasEffectiveTheme;
  setThemeMode: (nextMode: AtlasThemeMode | string, opts?: { persist?: boolean }) => AtlasThemeState;
  cycleTheme: () => AtlasThemeState;
  getFontScale: () => AtlasFontScale;
  setFontScale: (nextScale: AtlasFontScale | string, opts?: { persist?: boolean }) => AtlasFontScale;
  stepFontScale: (delta: number) => AtlasFontScale;
  syncFromStorage: () => void;
  destroy: () => void;
}

interface AtlasPrintDossierOptions {
  headerEl?: HTMLElement | null;
  footerEl?: HTMLElement | null;
  appName?: string;
  title?: string;
  category?: string;
  competencia?: string;
  paramsLines?: Array<{ label?: string; value?: unknown }>;
  paramsSummary?: string;
  shareUrl?: string;
  includeQr?: boolean;
  legalNotice?: string;
  generatedAtLabel?: string;
  darkColor?: string;
  doc?: Document | null;
}

interface AtlasShareQrOptions {
  size?: number;
  label?: string;
  darkColor?: string;
  lightColor?: string;
  doc?: Document | null;
}

interface AtlasEcoBrBridge {
  readonly CARD_PALETTES: Readonly<Record<string, AtlasCardPalette>>;
  readonly applyThemeMode: (
    mode?: AtlasThemeMode | string,
    opts?: {
      doc?: Document | null;
      win?: Window | null;
      themeButton?: HTMLElement | null;
      onThemeChange?: ((state: AtlasThemeState) => void) | null;
    },
  ) => AtlasThemeState;
  readonly buildSafeCardPayload: (input?: AtlasShareCardInput) => AtlasSafeCardResult;
  readonly containsPiiInInput: (
    value: unknown,
    seen?: Set<object>,
    opts?: AtlasPiiOptions,
  ) => string | null;
  readonly copyTextToClipboard: (
    text: unknown,
    opts?: { nav?: Navigator | null; doc?: Document | null },
  ) => Promise<boolean>;
  readonly createQrSvgElement: (
    doc: Document,
    text: string,
    opts?: { size?: number; label?: string; darkColor?: string; lightColor?: string },
  ) => SVGElement;
  readonly downloadResultCardPng: (
    payload: AtlasSafeCardPayload,
    opts?: {
      format?: "square" | "landscape";
      filename?: string;
      palette?: AtlasCardPalette | null;
      doc?: Document | null;
    },
  ) => AtlasDownloadCardResult;
  readonly getStoredTheme: (opts?: { win?: Window | null; legacyThemeKey?: string }) => AtlasThemeMode;
  readonly initEcoPrefs: (opts?: AtlasEcoPrefsOptions) => AtlasEcoPrefsController;
  readonly populatePrintDossier: (opts?: AtlasPrintDossierOptions) => void;
  readonly renderShareQrInto: (
    containerEl: HTMLElement | null | undefined,
    shareUrl: string,
    opts?: AtlasShareQrOptions,
  ) => boolean;
}

interface AtlasDynamicStateResult {
  state: string;
  reason: string | null;
}

interface AtlasGeoJsonGeometry {
  type: string;
  coordinates: unknown;
}

interface AtlasGeoJsonFeature<P = Record<string, unknown>> {
  type: "Feature";
  geometry: AtlasGeoJsonGeometry;
  properties: P;
}

interface AtlasGeoJsonFeatureCollection<P = Record<string, unknown>> {
  type: "FeatureCollection";
  features: AtlasGeoJsonFeature<P>[];
}

interface AtlasHazardProjection {
  indicator_id: number;
  hazard_name: string;
  present_score: number | null;
  present_class: string | null;
  y2030_optimistic: number | null;
  y2030_pessimistic: number | null;
  y2050_optimistic: number | null;
  y2050_optimistic_class: string | null;
  y2050_pessimistic: number | null;
  y2050_pessimistic_class: string | null;
  delta_2050_pessimistic: number | null;
  trend_2050: "increasing" | "decreasing" | "stable" | "unavailable";
}

interface AtlasClimateSummary {
  source_agency: string;
  scenarios_note: string;
  landslide: AtlasHazardProjection | null;
  flood_flash_flood: AtlasHazardProjection | null;
  water_stress_drought: AtlasHazardProjection | null;
}

interface AtlasMunicipalityHit {
  code_muni: number;
  name_muni: string;
  uf: string;
  centroid_lat?: number;
  centroid_lon?: number;
  is_pilot?: boolean;
  has_uf_pack?: boolean;
  has_sgb_mapping?: boolean;
  has_bater_mapping?: boolean;
}

interface AtlasCityProfile {
  code_muni: number;
  name_muni: string;
  uf: string;
  is_pilot: boolean;
  has_sgb_mapping: boolean;
  has_bater_mapping: boolean;
  censo_2022_population: number;
  censo_2022_households: number;
  centroid_lat: number;
  centroid_lon: number;
  coverage_caveat: string;
  hazard_polygon_count: number;
  estimated_population_in_high_risk: number;
  estimated_households_in_high_risk: number;
  critical_facilities_inside_risk: number;
  dams_registered_in_muni_or_25km: number;
  s2id_total_records: number;
  s2id_federal_recognitions: number;
  s2id_recent_events_since_2020: number;
  dou_recognitions_current_year: number;
  climate_projections: AtlasClimateSummary | null;
  coverage_source?: string;
}

interface AtlasFacility {
  facility_id: string | number;
  facility_type: string;
  name: string;
  lon: number;
  lat: number;
  intersecting_hazard_categories: string[];
  highest_risk_tier: string | null;
  in_high_risk_polygon: boolean;
  distance_to_nearest_r3_r4_m: number;
}

interface AtlasCityExposure {
  code_muni: number;
  name_muni: string;
  uf: string;
  censo_2022_total_population: number;
  estimated_population_in_high_risk_polygons: number;
  facilities_inside_risk_areas: AtlasFacility[];
  facilities_within_250m_buffer: AtlasFacility[];
}

interface AtlasDisasterRecord {
  protocol_s2id?: string;
  event_date?: string | null;
  register_date?: string | null;
  year?: number;
  cobrade_code?: string;
  tipologia?: string;
  disaster_group?: string;
  status?: string;
  deaths?: number;
  injured?: number;
  homeless_desabrigados?: number;
  displaced_desalojados?: number;
  record_source?: string;
  portaria_dou?: string | null;
  dou_url?: string | null;
}

interface AtlasCityHistory {
  code_muni: number;
  name_muni: string;
  uf: string;
  total_matching_records: number;
  federal_recognitions_count: number;
  records: AtlasDisasterRecord[];
}

interface AtlasHazardProperties {
  polygon_id?: string;
  source_id?: string;
  source_agency?: string;
  survey_date?: string | null;
  hazard_category: string;
  cobrade_code?: string;
  risk_tier: string;
  sector_locality?: string | null;
  surveyed_people_exposed?: number | null;
  censo2022_est_pop_exposed?: number | null;
  censo2022_est_dom_exposed?: number | null;
  recommended_interventions?: string | null;
  dynamic_state?: string;
  activation_reason?: string | null;
}

interface AtlasCityBundle {
  profile: AtlasCityProfile;
  exposure: AtlasCityExposure;
  history: AtlasCityHistory;
  hazards_geojson: AtlasGeoJsonFeatureCollection<AtlasHazardProperties>;
  facilities_geojson: AtlasGeoJsonFeatureCollection<Record<string, unknown>>;
  dams_geojson: AtlasGeoJsonFeatureCollection<Record<string, unknown>>;
  cep_index?: Record<string, [number, number, number?, boolean?]>;
}

interface AtlasActiveAlert {
  agency: string;
  event_type?: string;
  severity: string;
  headline: string;
  onset_utc?: string | null;
  expires_utc?: string | null;
  instructions?: string | null;
}

interface AtlasRainConditions {
  cemaden_max_24h_mm: number | null;
  cemaden_station_count: number;
  cemaden_updated_utc?: string | null;
  cemaden_is_stale: boolean;
  open_meteo_past_72h_mm: number | null;
  open_meteo_next_24h_mm: number | null;
  effective_24h_mm: number;
  effective_72h_mm: number;
  effective_3h_mm: number;
}

interface AtlasLiveAlerts {
  code_muni: number;
  offline_mode: boolean;
  rain_conditions: AtlasRainConditions;
  active_alerts: AtlasActiveAlert[];
  inpe_fire_hotspots_24h: number;
}

interface AtlasLiveBundle {
  alerts: AtlasLiveAlerts;
  gauges_geojson: AtlasGeoJsonFeatureCollection<Record<string, unknown>>;
  inmet_geojson: AtlasGeoJsonFeatureCollection<Record<string, unknown>>;
}

interface AtlasNationalLiveSummary {
  municipalities_with_alerts_count?: number;
  reporting_gauges_count?: number;
  active_cemaden_alerts_count?: number;
  active_inmet_alerts_count?: number;
  gauges_over_30mm_count?: number;
}

interface AtlasNationalLive {
  offline_mode?: boolean;
  cemaden_updated_utc?: string | null;
  cemaden_is_stale?: boolean;
  summary?: AtlasNationalLiveSummary;
  cemaden_alerts_by_muni?: Record<string, AtlasActiveAlert[]>;
  inmet_alert_ids_by_muni?: Record<string, string[]>;
  inmet_alerts_by_id?: Record<string, AtlasActiveAlert>;
  muni_rain_max_24h?: Record<string, { max_24h_mm?: number | null; station_count?: number }>;
  gauges_geojson?: AtlasGeoJsonFeatureCollection<{ codibge?: string | number }>;
  inmet_geojson?: AtlasGeoJsonFeatureCollection<{ alert_id?: string }>;
}

interface AtlasBootstrapPayload {
  snapshot_tag: string;
  installed_uf_count?: number;
  total_municipalities?: number;
  has_pmtiles?: boolean;
  pmtiles_url?: string;
  has_duckdb_wasm?: boolean;
  has_live_national?: boolean;
  cities: AtlasMunicipalityHit[];
}

interface AtlasCepHit {
  cep: string;
  code_muni: number;
  name_muni: string;
  uf: string;
  lon: number;
  lat: number;
  spread_radius_m: number;
  address_count: number;
  is_general_cep: boolean;
}

interface AtlasCepMeta {
  isGeneral?: boolean;
  spreadRadiusM?: number;
}

interface AtlasStructuralHazardHit {
  polygon_id?: string;
  match_relation: string;
  distance_m: number;
  hazard_category: string;
  risk_tier: string;
  dynamic_state: string;
  activation_reason: string | null;
  sector_locality?: string | null;
  censo2022_est_pop_exposed?: number | null;
}

interface AtlasPointReport {
  resolved_location: {
    lat: number;
    lon: number;
    precision: string;
    code_muni: number;
    name_muni: string;
    uf: string;
  };
  in_mapped_high_risk_area: boolean;
  highest_structural_risk: string | null;
  coverage_caveat: string;
  structural_hazards: AtlasStructuralHazardHit[];
}

interface AtlasReportData {
  codeMuni: number;
  title: string;
  cityLabel: string;
  competencia: string;
  shareUrl: string;
  highlights: string[];
  legalBasis: string;
  plainSummary: string;
  hazardsCount: number;
  alertsCount: number;
  rainText: string;
  semText: string;
}

interface AtlasDuckDBClient {
  ensureDb: (baseDataUrl?: string) => Promise<unknown>;
  searchMunicipalities: (query: string, limit?: number) => Promise<AtlasMunicipalityHit[]>;
  getCityBundle: (codeMuni: number | string) => Promise<AtlasCityBundle>;
  resolveCep: (cep8: string) => Promise<AtlasCepHit | null>;
  inspectPoint: (
    lon: number,
    lat: number,
    cepMeta?: AtlasCepMeta | null,
    liveBundle?: AtlasLiveBundle | null,
    simRainMm?: number | null,
  ) => Promise<AtlasPointReport>;
}

interface Window {
  pmtiles?: {
    Protocol: new () => { tile: (...args: unknown[]) => unknown };
  };
  AtlasEcoBr?: AtlasEcoBrBridge;
  AtlasDuckDB?: AtlasDuckDBClient;
  classifyDynamicState?: (
    hazardCategory: string,
    liveBundle: AtlasLiveBundle | null,
    simRainMm: number | null,
  ) => AtlasDynamicStateResult;
  pointInFeature?: (
    lon: number,
    lat: number,
    geom: AtlasGeoJsonGeometry | null | undefined,
  ) => boolean;
}

declare namespace maplibregl {
  interface MapOptions {
    container: string | HTMLElement;
    style: string | Record<string, unknown>;
    center: [number, number];
    zoom: number;
    attributionControl?: boolean;
  }

  interface MapGeoJSONSource {
    setData(data: AtlasGeoJsonFeatureCollection<Record<string, unknown>> | Record<string, unknown>): void;
  }

  interface MapEvent {
    point?: { x: number; y: number };
    lngLat?: { lng: number; lat: number };
    sourceId?: string;
    error?: { url?: string; message?: string };
  }

  class Map {
    constructor(options: MapOptions);
    addControl(control: NavigationControl | ScaleControl, position?: string): this;
    setStyle(style: string | Record<string, unknown>): this;
    getSource(id: string): MapGeoJSONSource | undefined;
    addSource(id: string, source: Record<string, unknown>): this;
    getLayer(id: string): Record<string, unknown> | undefined;
    addLayer(layer: Record<string, unknown>): this;
    setFilter(layerId: string, filter: unknown[] | null): this;
    setLayoutProperty(layerId: string, name: string, value: unknown): this;
    queryRenderedFeatures(
      point?: { x: number; y: number },
      options?: { layers?: string[] },
    ): Array<{ properties?: Record<string, unknown> }>;
    getZoom(): number;
    flyTo(options: { center: [number, number]; zoom?: number; essential?: boolean }): this;
    jumpTo(options: { center: [number, number]; zoom?: number }): this;
    stop(): this;
    resize(): this;
    on(type: string, listener: (ev: MapEvent) => void): this;
  }

  class Marker {
    constructor(options?: { color?: string });
    setLngLat(lngLat: [number, number]): this;
    addTo(map: Map): this;
    remove(): this;
  }

  class NavigationControl {
    constructor(options?: Record<string, unknown>);
  }

  class Popup {
    constructor(options?: Record<string, unknown>);
    setLngLat(lngLat: [number, number]): this;
    setHTML(html: string): this;
    addTo(map: Map): this;
    remove(): this;
  }

  class ScaleControl {
    constructor(options?: Record<string, unknown>);
  }

  class LngLatBounds {
    constructor(sw?: [number, number], ne?: [number, number]);
    extend(coord: [number, number]): this;
  }

  function addProtocol(customProtocol: string, loadFn: (...args: unknown[]) => unknown): void;
}
