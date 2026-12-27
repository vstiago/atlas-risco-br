// @ts-check
/* Dual-mode MapLibre GL JS client for Atlas Risco BR (live /api/* OR static ./data/*) */

/**
 * @typedef {object} ReportContext
 * @property {string} semTitle
 * @property {string} semBadge
 * @property {string} eff24Display
 * @property {number} alertsCount
 */

/**
 * @typedef {object} AtlasAppState
 * @property {boolean} isStaticMode
 * @property {boolean} isNationalView
 * @property {AtlasBootstrapPayload | null} bootstrap
 * @property {number | null} currentCodeMuni
 * @property {string | null} pendingCityLabel
 * @property {AtlasCityBundle | null} cityBundle
 * @property {AtlasLiveBundle | null} liveBundle
 * @property {boolean} liveLoading
 * @property {AtlasNationalLive | null} nationalLive
 * @property {number | null} simRainMm
 * @property {AtlasPointReport | null} selectedPointReport
 * @property {string | null} lastEmergencyKey
 * @property {maplibregl.Map | null} map
 * @property {boolean} mapReady
 * @property {boolean} fallbackApplied
 * @property {string | null} currentMapStyleUrl
 * @property {number} selectReqId
 * @property {maplibregl.Marker | null} searchMarker
 * @property {ReturnType<typeof setTimeout> | null} suggestTimer
 * @property {boolean} pmtilesRegistered
 * @property {boolean} qrOpen
 * @property {boolean} ecoPrefsBound
 * @property {AtlasEcoPrefsController | null} ecoPrefsController
 * @property {ReportContext | null} lastReportContext
 */

/** @type {Record<string, string>} */
const PRECISION_LABELS = {
  exact_coordinates: "Local selecionado no mapa",
  cnefe_house_number: "Endereço aproximado (CNEFE)",
  cnefe_street: "Rua aproximada (CNEFE)",
  cep_centroid: "Região do CEP",
  general_municipality_cep: "Sede do município (CEP geral)",
  municipality_seat: "Sede do município",
};

/** @type {Record<string, string>} */
const RISK_TIER_LABELS = {
  R4_very_high: "Risco Muito Alto (R4)",
  R3_high: "Risco Alto (R3)",
  zas_self_rescue: "Zona de Barragem — ZAS",
  zss_secondary: "Zona Secundária de Barragem — ZSS",
  susceptible_high: "Alta Suscetibilidade",
  river_corridor: "Corredor Fluvial",
};

/** @type {Record<string, string>} */
const HAZARD_LABELS = {
  landslide: "Deslizamento de terra",
  flood: "Inundação / Alagamento",
  flash_flood: "Enxurrada",
  debris_flow: "Corrida de massa",
  dam_breach_zas: "Mancha de barragem (ZAS/ZSS)",
  erosion_subsidence: "Afundamento de solo / Erosão",
};

/** @type {Record<string, string>} */
const DYNAMIC_STATE_LABELS = {
  official_alert_active: "ALERTA OFICIAL ATIVO",
  pluviometric_watch: "Atenção: chuva forte",
  baseline_structural: "Área mapeada (sem alerta agora)",
};

/** @type {Record<string, string>} */
const FACILITY_LABELS = {
  school: "Escola",
  hospital_upa: "Hospital / UPA",
  ubs_health_clinic: "Posto de Saúde (UBS)",
};

/** @type {Record<string, string>} */
const SEVERITY_LABELS = {
  moderate: "Moderado",
  high: "Alto",
  very_high: "Muito Alto",
  extreme: "Extremo",
};

/** @type {Record<string, string>} */
const AGENCY_LABELS = {
  INMET: "INMET",
  CEMADEN: "CEMADEN",
  INPE_QUEIMADAS: "INPE Queimadas",
};

/**
 * @param {Record<string, string>} map
 * @param {string | null | undefined} key
 * @param {string} [fallback=""]
 * @returns {string}
 */
function labelFrom(map, key, fallback = "") {
  if (!key) return fallback;
  return Object.hasOwn(map, key) ? map[key] : fallback || String(key);
}

const PLUVIAL_HAZARDS = new Set(["flood", "flash_flood", "landslide", "debris_flow"]);
const NON_PLUVIAL_HAZARDS = new Set(["dam_breach_zas", "erosion_subsidence"]);
/** @type {Record<string, { mm24?: number, mm72?: number, mm3?: number }>} */
const RAIN_THRESHOLDS = {
  landslide: { mm24: 30, mm72: 80 },
  debris_flow: { mm24: 30, mm72: 80 },
  flood: { mm24: 50, mm3: 20 },
  flash_flood: { mm24: 50, mm3: 20 },
};

const FALLBACK_RASTER_STYLE = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      attribution: "© OpenStreetMap contributors",
    },
  },
  layers: [{ id: "osm-base", type: "raster", source: "osm" }],
};

/** @type {AtlasAppState} */
const state = {
  isStaticMode: false,
  isNationalView: false,
  bootstrap: null,
  currentCodeMuni: null,
  pendingCityLabel: null,
  cityBundle: null,
  liveBundle: null,
  liveLoading: false,
  nationalLive: null,
  simRainMm: null,
  selectedPointReport: null,
  lastEmergencyKey: null,
  map: null,
  mapReady: false,
  fallbackApplied: false,
  currentMapStyleUrl: null,
  selectReqId: 0,
  searchMarker: null,
  suggestTimer: null,
  pmtilesRegistered: false,
  qrOpen: false,
  ecoPrefsBound: false,
  ecoPrefsController: null,
  lastReportContext: null,
};

/** @type {(view: "map" | "report") => void} */
let setMobileView = () => {};

const THEME_STORAGE_KEY = "ecobr:theme";
/** @type {AtlasThemeMode[]} */
const THEME_MODES = ["auto", "dark", "light"];
/** @type {Record<AtlasThemeMode, string>} */
const THEME_LABELS = {
  auto: "Tema: Auto",
  light: "Tema: Claro",
  dark: "Tema: Escuro",
};

/**
 * @returns {AtlasThemeMode}
 */
function readStoredThemeMode() {
  try {
    const val = window.localStorage.getItem(THEME_STORAGE_KEY);
    return val === "light" || val === "dark" ? val : "auto";
  } catch (_) {
    return "auto";
  }
}

/**
 * @returns {boolean}
 */
function isDarkThemeActive() {
  const attr = document.documentElement.getAttribute("data-theme");
  if (attr === "dark") return true;
  if (attr === "light") return false;
  return Boolean(window.matchMedia?.("(prefers-color-scheme: dark)")?.matches);
}

/**
 * @returns {string}
 */
function getMapStyleUrl() {
  return isDarkThemeActive()
    ? "https://tiles.openfreemap.org/styles/dark"
    : "https://tiles.openfreemap.org/styles/positron";
}

/**
 * @returns {void}
 */
function syncMapThemeStyle() {
  if (!state.map || state.fallbackApplied) return;
  const targetStyle = getMapStyleUrl();
  if (state.currentMapStyleUrl === targetStyle) return;
  state.currentMapStyleUrl = targetStyle;
  state.map.setStyle(targetStyle);
}

/**
 * @param {AtlasThemeMode} mode
 * @param {boolean} persist
 * @returns {void}
 */
function applyThemeMode(mode, persist) {
  const root = document.documentElement;
  if (mode === "auto") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", mode);
  }
  const btn = document.getElementById("btn-theme-toggle");
  if (btn) {
    btn.textContent = THEME_LABELS[mode];
    btn.setAttribute("aria-label", `${THEME_LABELS[mode]} — clique para alternar`);
  }
  if (persist) {
    try {
      if (mode === "auto") {
        window.localStorage.removeItem(THEME_STORAGE_KEY);
      } else {
        window.localStorage.setItem(THEME_STORAGE_KEY, mode);
      }
    } catch (_) {
      // Storage pode estar indisponível
    }
  }
  syncMapThemeStyle();
}

/**
 * @returns {boolean}
 */
function bindEcoPrefsBridge() {
  const bridge = window.AtlasEcoBr;
  if (!bridge?.initEcoPrefs || state.ecoPrefsBound) return false;
  state.ecoPrefsBound = true;
  state.ecoPrefsController = bridge.initEcoPrefs({
    cycle: "tri",
    themeButton: document.getElementById("btn-theme-toggle"),
    fontDecBtn: document.getElementById("btn-font-dec"),
    fontResetBtn: document.getElementById("btn-font-reset"),
    fontIncBtn: document.getElementById("btn-font-inc"),
    onThemeChange: () => syncMapThemeStyle(),
  });
  return true;
}

/**
 * @returns {void}
 */
function initThemeManager() {
  if (bindEcoPrefsBridge()) return;

  let currentMode = readStoredThemeMode();
  applyThemeMode(currentMode, false);

  const btn = document.getElementById("btn-theme-toggle");
  if (btn && !btn.dataset.bound) {
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      if (state.ecoPrefsBound) return;
      const osDark = Boolean(window.matchMedia?.("(prefers-color-scheme: dark)")?.matches);
      /** @type {AtlasThemeMode[]} */
      const order = osDark ? ["auto", "light", "dark"] : THEME_MODES;
      const idx = order.indexOf(currentMode);
      currentMode = order[(idx + 1) % order.length];
      applyThemeMode(currentMode, true);
    });
  }

  window.addEventListener("atlas:ecobr-ready", () => {
    bindEcoPrefsBridge();
  });
  window.addEventListener("storage", (ev) => {
    if (state.ecoPrefsBound) return;
    if (ev.key === THEME_STORAGE_KEY || ev.key === null) {
      currentMode = readStoredThemeMode();
      applyThemeMode(currentMode, false);
    }
  });
  window.addEventListener("pageshow", () => {
    if (state.ecoPrefsBound) return;
    currentMode = readStoredThemeMode();
    applyThemeMode(currentMode, false);
  });
  window.matchMedia?.("(prefers-color-scheme: dark)")?.addEventListener("change", () => {
    if (!state.ecoPrefsBound && currentMode === "auto") {
      syncMapThemeStyle();
    }
  });
}

/**
 * @returns {number | null}
 */
function parseMuniFromLocation() {
  try {
    const hash = String(window.location?.hash || "");
    const hashParams = new URLSearchParams(hash.replace(/^#/, ""));
    const rawHash = hashParams.get("muni");
    if (rawHash && /^\d{7}$/.test(rawHash.trim())) {
      return Number(rawHash.trim());
    }
    const directMatch = hash.match(/muni=(\d{7})\b/i);
    if (directMatch) return Number(directMatch[1]);
    const search = String(window.location?.search || "");
    const rawSearch = new URLSearchParams(search).get("muni");
    if (rawSearch && /^\d{7}$/.test(rawSearch.trim())) {
      return Number(rawSearch.trim());
    }
  } catch (_) {
    // Location indisponível
  }
  return null;
}

/**
 * @param {number | null | undefined} codeMuni
 * @returns {string}
 */
function buildMuniShareUrl(codeMuni) {
  const baseHref = window.location?.href || "https://vstiago.github.io/atlas-risco-br/";
  try {
    const url = new URL(baseHref);
    url.search = "";
    url.hash = codeMuni ? `muni=${encodeURIComponent(String(codeMuni))}` : "";
    return url.href;
  } catch (_) {
    return codeMuni
      ? `https://vstiago.github.io/atlas-risco-br/#muni=${encodeURIComponent(String(codeMuni))}`
      : "https://vstiago.github.io/atlas-risco-br/";
  }
}

/**
 * @param {number | null | undefined} codeMuni
 * @returns {void}
 */
function syncMuniHash(codeMuni) {
  try {
    const targetUrl = buildMuniShareUrl(codeMuni);
    if (window.history?.replaceState && window.location?.href !== targetUrl) {
      window.history.replaceState(null, "", targetUrl);
    }
  } catch (_) {
    // Ignora em ambientes sem history API
  }
}

/**
 * @returns {AtlasReportData | null}
 */
function buildAtlasReportData() {
  const bundle = state.cityBundle;
  if (!bundle?.profile) return null;
  const prof = bundle.profile;
  const exp = bundle.exposure;
  const hist = bundle.history;
  /** @type {Partial<ReportContext>} */
  const ctx = state.lastReportContext || {};
  const codeMuni = prof.code_muni;
  const shareUrl = buildMuniShareUrl(codeMuni);
  const title = `${prof.name_muni}/${prof.uf} (IBGE ${codeMuni})`;
  const semText = ctx.semTitle
    ? `${ctx.semTitle}${ctx.semBadge ? ` (${ctx.semBadge})` : ""}`
    : "Consulta municipal";
  const rainText = ctx.eff24Display || "0 mm";
  const alertsCount = Number(ctx.alertsCount || 0);
  const hazardsCount = Number(prof.hazard_polygon_count || 0);
  const popHigh = Number(exp?.estimated_population_in_high_risk_polygons || 0);
  const facInside = Array.isArray(exp?.facilities_inside_risk_areas)
    ? exp.facilities_inside_risk_areas.length
    : 0;
  const reconCount = Number(hist?.federal_recognitions_count || 0);

  /** @type {string[]} */
  const highlights = [];
  if (state.selectedPointReport) {
    const pt = state.selectedPointReport;
    const ptHits = Array.isArray(pt.structural_hazards) ? pt.structural_hazards : [];
    if (pt.in_mapped_high_risk_area) {
      const tier = labelFrom(RISK_TIER_LABELS, pt.highest_structural_risk, "Alto Risco");
      highlights.push(`Ponto consultado: Em área de alto risco (${tier})`);
    } else if (ptHits.length > 0) {
      highlights.push(`Ponto consultado: ${ptHits.length} área(s) de risco no entorno`);
    } else {
      highlights.push("Ponto consultado: Fora de área mapeada de alto risco");
    }
  }
  highlights.push(
    `Situação: ${semText}`,
    `Chuva 24h: ${rainText} · Alertas ativos: ${alertsCount}`,
    `Áreas mapeadas: ${fmtNum(hazardsCount)} · Escolas/Saúde em risco: ${fmtNum(facInside)}`,
    `Pop. em áreas R3/R4/ZAS: ${fmtNum(popHigh)} · Emergência: 199 / 193 / 192`,
  );
  highlights.splice(4);
  const legalBasis =
    "Informativo não-oficial. Emergência: Defesa Civil 199 · Bombeiros 193 · SAMU 192.";
  const plainSummary = [
    `=== Atlas Risco BR — ${title} ===`,
    `Situação: ${semText}`,
    `Chuva efetiva 24h: ${rainText} | Alertas ativos: ${alertsCount}`,
    `Áreas de risco mapeadas: ${fmtNum(hazardsCount)} | Escolas/UBS em risco: ${fmtNum(facInside)} | Pop. exposta est.: ${fmtNum(popHigh)}`,
    `Histórico S2iD reconhecido: ${fmtNum(reconCount)}`,
    `Link direto do município: ${shareUrl}`,
    "Aviso de Segurança de Vida: Defesa Civil 199 · Bombeiros 193 · SAMU 192.",
  ].join("\n");

  return {
    codeMuni,
    title,
    cityLabel: `${prof.name_muni}/${prof.uf}`,
    competencia: state.bootstrap?.snapshot_tag || "",
    shareUrl,
    highlights,
    legalBasis,
    plainSummary,
    hazardsCount,
    alertsCount,
    rainText,
    semText,
  };
}

/**
 * @returns {void}
 */
function updatePrintDossier() {
  const headerEl = document.getElementById("print-dossier-header");
  const footerEl = document.getElementById("print-dossier-footer");
  if (!headerEl && !footerEl) return;
  const rep = buildAtlasReportData();
  if (!rep) {
    if (headerEl) headerEl.innerHTML = "";
    if (footerEl) footerEl.innerHTML = "";
    return;
  }
  const bridge = window.AtlasEcoBr;
  if (bridge?.populatePrintDossier) {
    bridge.populatePrintDossier({
      headerEl,
      footerEl,
      appName: "Atlas Risco BR",
      category: "Painel Municipal de Risco",
      title: rep.title,
      competencia: rep.competencia,
      paramsLines: [
        { label: "Situação", value: rep.semText },
        { label: "Chuva 24h", value: rep.rainText },
        { label: "Alertas ativos", value: String(rep.alertsCount) },
      ],
      shareUrl: rep.shareUrl,
      includeQr: true,
      legalNotice: rep.legalBasis,
      darkColor: "#0d4266",
      doc: document,
    });
    return;
  }
  if (headerEl) {
    headerEl.textContent = `Atlas Risco BR — ${rep.title} | ${rep.semText}`;
  }
  if (footerEl) {
    footerEl.textContent = rep.legalBasis;
  }
}

/**
 * @param {string} urlOrPath
 * @returns {string}
 */
function absUrl(urlOrPath) {
  return new URL(urlOrPath, window.location.href).href;
}

/**
 * @returns {void}
 */
function registerPmtilesProtocol() {
  if (!state.pmtilesRegistered && window.pmtiles && typeof maplibregl?.addProtocol === "function") {
    const protocol = new window.pmtiles.Protocol();
    maplibregl.addProtocol("pmtiles", protocol.tile);
    state.pmtilesRegistered = true;
  }
}

/**
 * @param {number | null | undefined} n
 * @returns {string}
 */
function fmtNum(n) {
  return typeof n === "number" ? n.toLocaleString("pt-BR") : "—";
}

/**
 * @param {unknown} s
 * @returns {string}
 */
function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/**
 * @param {string | null | undefined} raw
 * @returns {string}
 */
function formatAlertTimestamp(raw) {
  if (!raw) return "—";
  try {
    const dt = new Date(raw);
    if (Number.isNaN(dt.getTime())) return String(raw);
    return (
      dt.toLocaleString("pt-BR", {
        timeZone: "America/Sao_Paulo",
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }) + " (BRT)"
    );
  } catch {
    return String(raw);
  }
}

const COMPOUND_NON_PLUVIAL_INMET_TERMS = [
  "tempestade de poeira",
  "tempestade de areia",
];

const NON_PLUVIAL_INMET_TERMS = [
  "onda de calor",
  "calor intenso",
  "baixa umidade",
  "umidade relativa",
  "estiagem",
  "seca",
  "geada",
  "declinio de temperatura",
  "queda de temperatura",
  "baixa temperatura",
  "onda de frio",
  "nevoeiro",
  "ressaca",
  "vendaval",
  "ventos costeiros",
];

const PLUVIAL_INMET_TERMS = [
  "chuva",
  "tempestade",
  "alagament",
  "inundac",
  "enxurrad",
  "granizo",
];

const NEGATED_RAIN_RE =
  /\b(?:sem\s+previsao\s+de\s+chuva|sem\s+chuva|ausencia\s+de\s+chuva)\b/g;

/**
 * @param {string | null | undefined} text
 * @returns {string}
 */
function normalizeAlertText(text) {
  return String(text || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

/**
 * @param {string | null | undefined} raw
 * @returns {boolean | null}
 */
function classifySingleInmetText(raw) {
  const norm = normalizeAlertText(raw);
  if (!norm.trim()) return null;
  if (COMPOUND_NON_PLUVIAL_INMET_TERMS.some((term) => norm.includes(term))) {
    let cleaned = norm;
    for (const term of COMPOUND_NON_PLUVIAL_INMET_TERMS) {
      cleaned = cleaned.replaceAll(term, " ");
    }
    cleaned = cleaned.replace(NEGATED_RAIN_RE, " ");
    return PLUVIAL_INMET_TERMS.some((term) => cleaned.includes(term));
  }
  const cleaned = norm.replace(NEGATED_RAIN_RE, " ");
  if (PLUVIAL_INMET_TERMS.some((term) => cleaned.includes(term))) return true;
  if (NON_PLUVIAL_INMET_TERMS.some((term) => cleaned.includes(term))) return false;
  return null;
}

/**
 * @param {string | null | undefined} eventType
 * @param {string | null | undefined} [headline=""]
 * @returns {boolean}
 */
function isHeatwaveInmetEvent(eventType, headline = "") {
  return normalizeAlertText(`${eventType || ""} ${headline || ""}`).includes("onda de calor");
}

/**
 * @param {string | null | undefined} eventType
 * @param {string | null | undefined} [headline=""]
 * @returns {boolean}
 */
function isPluvialInmetEvent(eventType, headline = "") {
  const byType = classifySingleInmetText(eventType);
  if (byType !== null) return byType;
  const byHeadline = classifySingleInmetText(headline);
  if (byHeadline !== null) return byHeadline;
  return true;
}

/**
 * @param {string} hazardCategory
 * @param {AtlasLiveBundle | null} liveBundle
 * @param {number | null} simRainMm
 * @returns {AtlasDynamicStateResult}
 */
function classifyDynamicState(hazardCategory, liveBundle, simRainMm) {
  const alerts = liveBundle?.alerts?.active_alerts || [];
  for (const al of alerts) {
    if (al.agency === "CEMADEN") {
      const ev = normalizeAlertText(al.event_type);
      if ((hazardCategory === "landslide" || hazardCategory === "debris_flow") && (ev.includes("massa") || ev.includes("desliz"))) {
        return { state: "official_alert_active", reason: `Alerta CEMADEN: ${al.headline}` };
      }
      if ((hazardCategory === "flood" || hazardCategory === "flash_flood") && ev.includes("hidrol")) {
        return { state: "official_alert_active", reason: `Alerta CEMADEN: ${al.headline}` };
      }
    }
    if (al.agency === "INMET" && (al.severity === "high" || al.severity === "extreme")) {
      if (!NON_PLUVIAL_HAZARDS.has(hazardCategory) && isPluvialInmetEvent(al.event_type, al.headline)) {
        return {
          state: "official_alert_active",
          reason: `Aviso INMET (${labelFrom(SEVERITY_LABELS, al.severity)}): ${al.headline}`,
        };
      }
    }
  }

  if (NON_PLUVIAL_HAZARDS.has(hazardCategory)) {
    return {
      state: "baseline_structural",
      reason: "Risco estrutural não-pluviométrico (não acionado por chuva).",
    };
  }

  const th = RAIN_THRESHOLDS[hazardCategory];
  if (!th) return { state: "baseline_structural", reason: null };

  const rain = liveBundle?.alerts?.rain_conditions;
  const mm24 = simRainMm !== null ? simRainMm : (rain?.effective_24h_mm ?? 0);
  const mm72 = simRainMm !== null ? Math.max(simRainMm, rain?.effective_72h_mm ?? 0) : (rain?.effective_72h_mm ?? 0);
  const mm3 = simRainMm !== null ? simRainMm * 0.35 : (rain?.effective_3h_mm ?? 0);

  if (th.mm24 && mm24 >= th.mm24) {
    return {
      state: "pluviometric_watch",
      reason: `${simRainMm !== null ? "Simulação" : "Chuva 24h"} ${mm24.toFixed(1)} mm ≥ ${th.mm24} mm`,
    };
  }
  if (th.mm72 && mm72 >= th.mm72) {
    return { state: "pluviometric_watch", reason: `Acumulado 72h ${mm72.toFixed(1)} mm ≥ ${th.mm72} mm` };
  }
  if (th.mm3 && mm3 >= th.mm3) {
    return { state: "pluviometric_watch", reason: `Chuva 3h ${mm3.toFixed(1)} mm ≥ ${th.mm3} mm` };
  }
  return { state: "baseline_structural", reason: null };
}

/**
 * @param {number} lon
 * @param {number} lat
 * @param {Array<[number, number]>} ring
 * @returns {boolean}
 */
function pointInRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1];
    const xj = ring[j][0], yj = ring[j][1];
    const intersect = (yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / ((yj - yi) || 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

/**
 * @param {number} lon
 * @param {number} lat
 * @param {AtlasGeoJsonGeometry | null | undefined} geom
 * @returns {boolean}
 */
function pointInFeature(lon, lat, geom) {
  if (!geom) return false;
  if (geom.type === "Polygon") {
    const coords = /** @type {Array<Array<[number, number]>>} */ (geom.coordinates);
    return coords.length > 0 && pointInRing(lon, lat, coords[0]);
  }
  if (geom.type === "MultiPolygon") {
    const coords = /** @type {Array<Array<Array<[number, number]>>>} */ (geom.coordinates);
    return coords.some((poly) => poly.length > 0 && pointInRing(lon, lat, poly[0]));
  }
  return false;
}

window.classifyDynamicState = classifyDynamicState;
window.pointInFeature = pointInFeature;

/**
 * @param {AtlasGeoJsonFeatureCollection<AtlasHazardProperties> | null | undefined} rawFc
 * @returns {AtlasGeoJsonFeatureCollection<AtlasHazardProperties>}
 */
function enrichHazardGeoJSON(rawFc) {
  const feats = (rawFc?.features || []).map((f) => {
    const props = { ...f.properties };
    const dyn = classifyDynamicState(props.hazard_category, state.liveBundle, state.simRainMm);
    props.dynamic_state = dyn.state;
    props.activation_reason = dyn.reason;
    return { ...f, properties: props };
  });
  return { type: "FeatureCollection", features: feats };
}

/**
 * @returns {Promise<AtlasBootstrapPayload>}
 */
async function detectBootstrap() {
  const host = window.location.hostname || "";
  if (host.endsWith(".github.io") || host.endsWith(".pages.dev")) {
    state.isStaticMode = true;
    const sResp = await fetch("./data/bootstrap.json", { cache: "no-store" });
    if (!sResp.ok) throw new Error(`HTTP ${sResp.status} carregando ./data/bootstrap.json`);
    return await sResp.json();
  }
  try {
    const resp = await fetch("/api/bootstrap", { cache: "no-store" });
    if (resp.ok) {
      state.isStaticMode = false;
      return await resp.json();
    }
  } catch (_) {
    // Fall back to pre-exported static JSON bundle
  }
  state.isStaticMode = true;
  const sResp = await fetch("./data/bootstrap.json", { cache: "no-store" });
  if (!sResp.ok) throw new Error(`HTTP ${sResp.status} carregando ./data/bootstrap.json`);
  return await sResp.json();
}

/**
 * @template T
 * @param {string} apiUrl
 * @param {string} staticUrl
 * @returns {Promise<T>}
 */
async function fetchModeJson(apiUrl, staticUrl) {
  const url = state.isStaticMode ? staticUrl : apiUrl;
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) throw new Error(`HTTP ${resp.status} carregando ${url}`);
  return /** @type {T} */ (await resp.json());
}

/**
 * @returns {void}
 */
function renderCitySwitcher() {
  const select = /** @type {HTMLSelectElement | null} */ (document.getElementById("city-select"));
  if (!select || !state.bootstrap?.cities) return;

  const opts = [];
  const brOpt = document.createElement("option");
  brOpt.value = "brazil";
  brOpt.textContent = "Brasil (5.573 municípios)";
  opts.push(brOpt);

  /** @type {Set<number>} */
  const seenCodes = new Set();
  for (const c of state.bootstrap.cities) {
    seenCodes.add(Number(c.code_muni));
    const opt = document.createElement("option");
    opt.value = String(c.code_muni);
    opt.textContent = `${c.name_muni}/${c.uf}`;
    opts.push(opt);
  }

  if (!state.isNationalView && state.currentCodeMuni && !seenCodes.has(Number(state.currentCodeMuni))) {
    const prof =
      Number(state.cityBundle?.profile?.code_muni) === Number(state.currentCodeMuni)
        ? state.cityBundle?.profile || null
        : null;
    const extraOpt = document.createElement("option");
    extraOpt.value = String(state.currentCodeMuni);
    extraOpt.textContent = prof?.name_muni
      ? `${prof.name_muni}/${prof.uf}`
      : state.pendingCityLabel || `Município ${state.currentCodeMuni}`;
    opts.push(extraOpt);
  }

  select.replaceChildren(...opts);
  select.value = state.isNationalView ? "brazil" : String(state.currentCodeMuni || "");

  if (!select.dataset.bound) {
    select.dataset.bound = "1";
    select.addEventListener("change", () => {
      if (select.value === "brazil") {
        selectBrazilOverview();
      } else if (select.value) {
        selectCity(Number(select.value));
      }
    });
  }
}

/**
 * @param {maplibregl.Map} m
 * @returns {void}
 */
function syncPmtilesFilters(m) {
  const excludeMuni =
    !state.isNationalView && state.cityBundle && state.currentCodeMuni
      ? ["!=", ["get", "code_muni"], state.currentCodeMuni]
      : null;
  for (const lid of ["pm-hazards-fill", "pm-hazards-outline", "pm-dams-circle", "pm-facilities-circle"]) {
    if (m.getLayer(lid)) m.setFilter(lid, excludeMuni);
  }
}

/**
 * @returns {void}
 */
function updateMapSources() {
  if (!state.mapReady || !state.map) return;
  const m = state.map;
  /** @type {AtlasGeoJsonFeatureCollection<Record<string, unknown>>} */
  const emptyFc = { type: "FeatureCollection", features: [] };

  syncPmtilesFilters(m);

  if (!state.cityBundle) {
    m.getSource("hazards")?.setData(emptyFc);
    m.getSource("facilities")?.setData(emptyFc);
    m.getSource("dams")?.setData(emptyFc);
    m.getSource("gauges")?.setData(state.nationalLive?.gauges_geojson || emptyFc);
    m.getSource("inmet")?.setData(state.nationalLive?.inmet_geojson || emptyFc);
    return;
  }

  const hazData = enrichHazardGeoJSON(state.cityBundle.hazards_geojson);
  m.getSource("hazards")?.setData(/** @type {Record<string, unknown>} */ (/** @type {unknown} */ (hazData)));
  m.getSource("facilities")?.setData(state.cityBundle.facilities_geojson);
  m.getSource("dams")?.setData(state.cityBundle.dams_geojson);
  m.getSource("gauges")?.setData(state.liveBundle?.gauges_geojson || emptyFc);
  m.getSource("inmet")?.setData(state.liveBundle?.inmet_geojson || emptyFc);
}

/**
 * @returns {void}
 */
function syncLayerVisibility() {
  if (!state.mapReady || !state.map) return;
  const m = state.map;
  /** @type {Record<string, string[]>} */
  const toggleMap = {
    "layer-hazards": ["hazards-fill", "hazards-outline", "pm-hazards-fill", "pm-hazards-outline"],
    "layer-dams": ["dams-circle", "pm-dams-circle"],
    "layer-facilities": ["facilities-circle", "pm-facilities-circle"],
    "layer-gauges": ["gauges-circle", "gauges-label"],
    "layer-inmet": ["inmet-fill", "inmet-outline"],
  };
  for (const [checkboxId, layerIds] of Object.entries(toggleMap)) {
    const cb = /** @type {HTMLInputElement | null} */ (document.getElementById(checkboxId));
    const checked = cb?.checked ?? true;
    const vis = checked ? "visible" : "none";
    for (const lid of layerIds) {
      if (m.getLayer(lid)) m.setLayoutProperty(lid, "visibility", vis);
    }
  }
}

/**
 * @returns {void}
 */
function renderInspector() {
  const el = document.getElementById("inspector-content");
  if (!el) return;
  const mobileReportTab = document.getElementById("tab-mobile-report");
  if (!state.cityBundle) {
    if (!state.isNationalView) return;
    if (mobileReportTab) mobileReportTab.textContent = "Relatório";
    const ufCount = state.bootstrap?.installed_uf_count ?? 27;
    const muniCount = state.bootstrap?.total_municipalities ?? 5573;
    const nl = state.nationalLive?.summary;
    el.innerHTML = `
      <section class="panel-section">
        <div class="section-title">
          <span>Brasil — Panorama Nacional</span>
          <span class="status-badge ok">${ufCount} UFs · ${fmtNum(muniCount)} municípios</span>
        </div>
        <div class="stat-grid">
          <div class="stat-cell">
            <span class="stat-label">Municípios com alerta agora</span>
            <span class="stat-value">${nl ? fmtNum(nl.municipalities_with_alerts_count || 0) : "—"}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">Estações de chuva monitoradas</span>
            <span class="stat-value">${nl ? fmtNum(nl.reporting_gauges_count || 0) : "—"}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">Alertas Nacionais (CEMADEN/INMET)</span>
            <span class="stat-value">${nl ? fmtNum((nl.active_cemaden_alerts_count || 0) + (nl.active_inmet_alerts_count || 0)) : "—"}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">Pluviômetros ≥ 30 mm (24h)</span>
            <span class="stat-value">${nl ? fmtNum(nl.gauges_over_30mm_count || 0) : "—"}</span>
          </div>
        </div>
        <p class="caveat-box" style="margin-top:8px;">
          Digite o nome da sua cidade ou CEP na busca acima (ou clique no mapa) para consultar áreas de enchente e deslizamento em todos os ${fmtNum(muniCount)} municípios do Brasil.
        </p>
      </section>
    `;
    state.lastReportContext = null;
    updatePrintDossier();
    return;
  }

  const prof = state.cityBundle.profile;
  const exp = state.cityBundle.exposure;
  const hist = state.cityBundle.history;
  const live = state.liveBundle?.alerts;
  const rain = live?.rain_conditions;
  const alerts = live?.active_alerts || [];

  if (mobileReportTab) {
    mobileReportTab.textContent = alerts.length > 0 ? `Relatório (${alerts.length})` : "Relatório";
  }

  const simRainMm = state.simRainMm;
  const simActive = simRainMm !== null;
  const eff24Val = simRainMm !== null ? simRainMm : (rain?.effective_24h_mm ?? 0);
  const eff72Val =
    simRainMm !== null
      ? Math.max(simRainMm, rain?.effective_72h_mm ?? 0)
      : (rain?.effective_72h_mm ?? 0);
  const eff3Val = simRainMm !== null ? simRainMm * 0.35 : (rain?.effective_3h_mm ?? 0);
  const eff24Display = simRainMm !== null ? `${simRainMm} mm (Simulado)` : `${eff24Val} mm`;

  const rainWatch = eff24Val >= 30 || eff72Val >= 80 || eff3Val >= 20;
  const alertSectionCls =
    alerts.length > 0
      ? "panel-section highlight-danger"
      : rainWatch
      ? "panel-section highlight-warn"
      : "panel-section";

  let html = "";

  const pointHighRisk = Boolean(state.selectedPointReport?.in_mapped_high_risk_area);
  const pointAnyHit = (state.selectedPointReport?.structural_hazards || []).length > 0;
  const liveOffline = Boolean(live?.offline_mode);
  const livePending = Boolean(state.liveLoading) && !simActive;
  const liveUnavailable = (!live || liveOffline) && !simActive && !livePending;
  const liveStale = Boolean(rain?.cemaden_is_stale) && !simActive && !livePending && !liveUnavailable;

  const hasGeoPluvialAlert = alerts.some(
    (a) => a.agency !== "INMET" || isPluvialInmetEvent(a.event_type, a.headline),
  );
  const hasNonPluvialOnlyAlerts =
    alerts.length > 0 && !hasGeoPluvialAlert && !pointHighRisk;

  let semLevel = "ok";
  let semTitle = "Sem Alerta Ativo";
  let semBadge = "Estável";
  if (alerts.length > 0 && (hasGeoPluvialAlert || pointHighRisk)) {
    semLevel = "danger";
    semTitle = "Atenção Redobrada";
    semBadge = `${alerts.length} alerta(s)`;
  } else if (pointHighRisk) {
    semLevel = "danger";
    semTitle = "Atenção Redobrada";
    semBadge = "Área mapeada";
  } else if (hasNonPluvialOnlyAlerts) {
    semLevel = "warn";
    semTitle = "Aviso Meteorológico (Não-Pluvial)";
    semBadge = `${alerts.length} aviso(s)`;
  } else if (rainWatch) {
    semLevel = "warn";
    semTitle = "Monitoramento Preventivo";
    semBadge = "Limiar de chuva";
  } else if (pointAnyHit) {
    semLevel = "warn";
    semTitle = "Monitoramento Preventivo";
    semBadge = "Ponto próximo";
  } else if (livePending) {
    semLevel = "";
    semTitle = "Atualizando alertas...";
    semBadge = "Carregando";
  } else if (liveUnavailable) {
    semLevel = "warn";
    semTitle = "Dados ao Vivo Indisponíveis";
    semBadge = "Offline";
  } else if (liveStale) {
    semLevel = "warn";
    semTitle = "Feed em Atualização";
    semBadge = "Feed >6h";
  }

  state.lastReportContext = {
    semTitle,
    semBadge,
    eff24Display,
    alertsCount: alerts.length,
  };

  html += `
    <div class="risk-semaphore ${semLevel}" id="risk-semaphore">
      <span class="risk-semaphore-label">Situação em ${escapeHtml(prof.name_muni)}/${escapeHtml(prof.uf)}: ${semTitle}</span>
      <span class="status-badge ${semLevel}">${escapeHtml(semBadge)}</span>
    </div>
  `;

  const emergencyKey =
    alerts.length > 0 || pointHighRisk
      ? `${state.currentCodeMuni}:${alerts.length}:${pointHighRisk}:${hasNonPluvialOnlyAlerts}`
      : null;
  const shouldAnnounce = Boolean(emergencyKey) && emergencyKey !== state.lastEmergencyKey;
  state.lastEmergencyKey = emergencyKey;
  if (emergencyKey) {
    const bannerTitle = hasNonPluvialOnlyAlerts
      ? "Aviso meteorológico não-pluvial ativo nesta região. Siga as orientações oficiais (hidratação, abrigo térmico/vento) e, em emergência, acione:"
      : `${alerts.length > 0 ? "Alerta oficial ativo nesta região." : "Local em área mapeada de risco alto/muito alto."} Em perigo imediato, saia do local e acione:`;
    html += `
      <section class="emergency-banner" ${shouldAnnounce ? 'role="alert"' : 'aria-label="Aviso de emergência"'}>
        <strong class="emergency-banner-title">
          ${bannerTitle}
        </strong>
        <div class="emergency-actions">
          <a class="emg-pill" href="tel:199">Defesa Civil 199</a>
          <a class="emg-pill" href="tel:193">Bombeiros 193</a>
          <a class="emg-pill" href="tel:192">SAMU 192</a>
        </div>
      </section>
    `;
  }

  html += `
    <section class="inspector-share-bar no-print" id="inspector-share-bar" aria-label="Compartilhar e imprimir relatório municipal">
      <div class="inspector-share-actions">
        <button type="button" class="share-action-btn" id="btn-share-muni-link">Copiar link</button>
        <button
          type="button"
          class="share-action-btn"
          id="btn-toggle-muni-qr"
          aria-expanded="${state.qrOpen ? "true" : "false"}"
          aria-controls="inspector-qr-box"
        >QR Code</button>
        <button type="button" class="share-action-btn is-primary" id="btn-download-muni-card">Cartão PNG</button>
        <button type="button" class="share-action-btn" id="btn-print-muni-dossier">Imprimir A4</button>
      </div>
      <p id="inspector-share-feedback" class="inspector-share-feedback" aria-live="polite"></p>
      <div id="inspector-qr-box" class="inspector-qr-box"${state.qrOpen ? "" : " hidden"}>
        <div id="inspector-qr-svg" class="inspector-qr-svg"></div>
        <div class="inspector-qr-caption">Link direto do município (sem CEP ou coordenadas). Emergência: Defesa Civil 199 · Bombeiros 193 · SAMU 192.</div>
      </div>
    </section>
  `;

  // 1. Selected Point / CEP card if present
  if (state.selectedPointReport) {
    const rep = state.selectedPointReport;
    const hits = rep.structural_hazards || [];
    const cls = rep.in_mapped_high_risk_area ? "panel-section highlight-danger" : hits.length ? "panel-section highlight-warn" : "panel-section";
    const precisionText = labelFrom(PRECISION_LABELS, rep.resolved_location.precision, "Local consultado");
    const highestRiskText = labelFrom(RISK_TIER_LABELS, rep.highest_structural_risk, "Alto Risco");
    html += `
      <section class="${cls}" id="point-report-card">
        <div class="section-title">
          <span>Consulta Local (${escapeHtml(precisionText)})</span>
          <button type="button" class="btn-ghost" id="clear-point-btn">Limpar</button>
        </div>
        <p style="margin:0 0 6px;font-size:0.82rem;">
          <strong>${escapeHtml(rep.resolved_location.name_muni)}/${escapeHtml(rep.resolved_location.uf)}</strong>
          · <span style="font-family:var(--mono)">${rep.resolved_location.lat.toFixed(5)}, ${rep.resolved_location.lon.toFixed(5)}</span>
        </p>
        <p style="margin:0 0 8px;font-size:0.8rem;">
          Área mapeada de alto risco:
          <span class="status-badge ${rep.in_mapped_high_risk_area ? "danger" : "ok"}">
            ${rep.in_mapped_high_risk_area ? `SIM (${escapeHtml(highestRiskText)})` : "NÃO (fora de área mapeada)"}
          </span>
        </p>
        ${
          hits.length
            ? `<ul class="item-list">${hits
                .slice(0, 6)
                .map(
                  (h) => `
                  <li class="item-row">
                    <strong>${escapeHtml(labelFrom(HAZARD_LABELS, h.hazard_category))} — ${escapeHtml(labelFrom(RISK_TIER_LABELS, h.risk_tier))}</strong>
                    (${h.match_relation === "inside_polygon" ? "dentro da área mapeada" : `a ${h.distance_m} m`})<br/>
                    ${escapeHtml(h.sector_locality || h.polygon_id)}<br/>
                    <span class="status-badge ${h.dynamic_state === "official_alert_active" ? "danger" : h.dynamic_state === "pluviometric_watch" ? "warn" : ""}">
                      ${escapeHtml(labelFrom(DYNAMIC_STATE_LABELS, h.dynamic_state))}
                    </span>
                    ${h.censo2022_est_pop_exposed ? ` · Censo 2022 est.: ${fmtNum(h.censo2022_est_pop_exposed)} hab.` : ""}
                  </li>`
                )
                .join("")}</ul>`
            : `<p class="caveat-box">Nenhuma área de risco mapeada encontrada no raio consultado.</p>`
        }
        <p class="caveat-box">${escapeHtml(rep.coverage_caveat)}</p>
      </section>
    `;
  }

  // 2. Live Rain & Alerts Card
  html += `
    <section class="${alertSectionCls}">
      <div class="section-title">
        <span>Chuva &amp; Alertas (${escapeHtml(prof.name_muni)}/${escapeHtml(prof.uf)})</span>
        <span class="status-badge ${alerts.length ? "danger" : "ok"}">
          ${alerts.length ? `${alerts.length} alerta(s) ativo(s)` : "Sem alerta ativo"}
        </span>
      </div>
      <div class="stat-grid">
        <div class="stat-cell">
          <span class="stat-label">CEMADEN Máx. 24h</span>
          <span class="stat-value">${rain?.cemaden_max_24h_mm !== null && rain?.cemaden_max_24h_mm !== undefined ? `${rain.cemaden_max_24h_mm} mm` : "N/D"}</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Gatilho Efetivo 24h</span>
          <span class="stat-value">${escapeHtml(eff24Display)}</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Open-Meteo 72h Ant.</span>
          <span class="stat-value">${rain?.open_meteo_past_72h_mm ?? "N/D"} mm</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Open-Meteo Próx. 24h</span>
          <span class="stat-value">${rain?.open_meteo_next_24h_mm ?? "N/D"} mm</span>
        </div>
      </div>
      ${
        alerts.length
          ? `<ul class="item-list" style="margin-top:8px;">${alerts
              .map((a) => {
                const isInmet = a.agency === "INMET";
                const isHeat = isInmet && isHeatwaveInmetEvent(a.event_type, a.headline);
                const isPluvial = isInmet && isPluvialInmetEvent(a.event_type, a.headline);
                const isNonPluvial = isInmet && !isPluvial;
                const tag =
                  isHeat && isPluvial
                    ? ' <span class="status-badge danger">Pluvial</span> <span class="status-badge warn">Onda de calor / térmico</span>'
                    : isHeat
                      ? ' <span class="status-badge warn">Onda de calor / térmico</span>'
                      : isNonPluvial
                        ? ' <span class="status-badge">Não-pluvial</span>'
                        : "";
                const validity =
                  a.onset_utc || a.expires_utc
                    ? `<div class="alert-meta">Vigência: ${escapeHtml(formatAlertTimestamp(a.onset_utc))} até ${escapeHtml(a.expires_utc ? formatAlertTimestamp(a.expires_utc) : "em aberto")}</div>`
                    : "";
                const instr = a.instructions
                  ? `<div class="alert-instructions">${escapeHtml(a.instructions)}</div>`
                  : "";
                return `<li class="item-row"><strong>[${escapeHtml(labelFrom(AGENCY_LABELS, a.agency))} · ${escapeHtml(labelFrom(SEVERITY_LABELS, a.severity))}]</strong> ${escapeHtml(a.headline)}${tag}${validity}${instr}</li>`;
              })
              .join("")}</ul>`
          : `<p class="caveat-box">Pluviômetros CEMADEN: ${rain?.cemaden_station_count ?? 0} | Focos INPE 24h: ${live?.inpe_fire_hotspots_24h ?? 0}${rain?.cemaden_is_stale ? " · AVISO: feed CEMADEN desatualizado (>6h)" : ""}</p>`
      }
    </section>
  `;

  // 3. Censo 2022 & Critical Facilities Exposure
  const insideFacs = exp.facilities_inside_risk_areas || [];
  const bufFacs = exp.facilities_within_250m_buffer || [];
  html += `
    <section class="panel-section">
      <div class="section-title">
        <span>Exposição Censo 2022 &amp; Infraestrutura</span>
        <span class="status-badge">${fmtNum(prof.hazard_polygon_count)} áreas mapeadas</span>
      </div>
      <div class="stat-grid">
        <div class="stat-cell">
          <span class="stat-label">Pop. Total (Censo 2022)</span>
          <span class="stat-value">${fmtNum(exp.censo_2022_total_population)}</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Pop. em Alto Risco (R3/R4/ZAS)</span>
          <span class="stat-value">${fmtNum(exp.estimated_population_in_high_risk_polygons)}</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Escolas / Saúde Dentro</span>
          <span class="stat-value">${fmtNum(insideFacs.length)}</span>
        </div>
        <div class="stat-cell">
          <span class="stat-label">Barragens (≤ 25 km)</span>
          <span class="stat-value">${fmtNum(prof.dams_registered_in_muni_or_25km)}</span>
        </div>
      </div>
      ${
        insideFacs.length || bufFacs.length
          ? `<ul class="item-list" style="margin-top:8px;">
              ${insideFacs
                .slice(0, 8)
                .map(
                  (f) => `<li class="item-row clickable" tabindex="0" role="button" data-fly-lon="${f.lon}" data-fly-lat="${f.lat}">
                    <strong>[${escapeHtml(labelFrom(FACILITY_LABELS, f.facility_type))}]</strong> ${escapeHtml(f.name)}
                    ${f.highest_risk_tier ? `<span class="status-badge danger">${escapeHtml(labelFrom(RISK_TIER_LABELS, f.highest_risk_tier))}</span>` : ""}
                  </li>`
                )
                .join("")}
              ${bufFacs
                .slice(0, 4)
                .map(
                  (f) => `<li class="item-row clickable" tabindex="0" role="button" data-fly-lon="${f.lon}" data-fly-lat="${f.lat}">
                    <strong>[${escapeHtml(labelFrom(FACILITY_LABELS, f.facility_type))}]</strong> ${escapeHtml(f.name)}
                    <span class="status-badge warn">${f.distance_to_nearest_r3_r4_m} m</span>
                  </li>`
                )
                .join("")}
            </ul>`
          : `<p class="caveat-box">Nenhuma escola ou UBS/hospital dentro de setor R3/R4 neste município.</p>`
      }
      <p class="caveat-box">${escapeHtml(prof.coverage_caveat)}</p>
    </section>
  `;

  // 4. AdaptaBrasil MCTI 2030/2050 Climate Projections
  if (prof.climate_projections) {
    const cp = prof.climate_projections;
    const trendBadge = (t) => {
      if (t === "increasing") return '<span class="status-badge warn">↑ Agravamento</span>';
      if (t === "decreasing") return '<span class="status-badge ok">↓ Redução</span>';
      if (t === "stable") return '<span class="status-badge">→ Estável</span>';
      return '<span class="status-badge">N/D</span>';
    };
    const rows = [cp.landslide, cp.flood_flash_flood, cp.water_stress_drought].filter(
      /** @returns {h is AtlasHazardProjection} */ (h) => Boolean(h),
    );
    html += `
      <section class="panel-section" id="climate-projections-card">
        <div class="section-title">
          <span>Tendências Climáticas (Hoje → 2050)</span>
          <span class="status-badge">AdaptaBrasil MCTI</span>
        </div>
        <div class="proj-grid">
          ${rows
            .map(
              (h) => `
              <div class="proj-row">
                <div class="proj-head">
                  <span>${escapeHtml(h.hazard_name)}</span>
                  ${trendBadge(h.trend_2050)}
                </div>
                <div class="proj-nums">
                  Hoje: <strong>${escapeHtml(h.present_class || "N/D")}</strong> → 2050: <strong>${escapeHtml(h.y2050_pessimistic_class || "N/D")}</strong>
                </div>
              </div>`
            )
            .join("")}
        </div>
        <details class="tech-details">
          <summary>Ver índices numéricos [0–1] e cenários 2030/2050</summary>
          <div class="proj-grid" style="margin-top:6px;">
            ${rows
              .map(
                (h) => `
                <div class="proj-row">
                  <strong>${escapeHtml(h.hazard_name)}:</strong>
                  Atual ${h.present_score ?? "—"} ·
                  2030: ${h.y2030_optimistic ?? "—"}–${h.y2030_pessimistic ?? "—"} ·
                  2050: ${h.y2050_optimistic ?? "—"}–${h.y2050_pessimistic ?? "—"}
                </div>`
              )
              .join("")}
          </div>
          <p class="caveat-box">${escapeHtml(cp.scenarios_note)}</p>
        </details>
      </section>
    `;
  }

  // 5. S2iD & DOU Disaster History
  html += `
    <section class="panel-section" id="disaster-history-card">
      <div class="section-title">
        <span>Histórico S2iD &amp; Portarias DOU</span>
        <span class="status-badge">${fmtNum(hist.federal_recognitions_count)} reconhecidos${prof.dou_recognitions_current_year ? ` · ${fmtNum(prof.dou_recognitions_current_year)} DOU` : ""}</span>
      </div>
      <ul class="item-list">
        ${(hist.records || [])
          .slice(0, 8)
          .map(
            (r) => `<li class="item-row">
              <strong>${escapeHtml(r.event_date || String(r.year))}</strong>
              [${escapeHtml(r.status)}] ${escapeHtml(r.tipologia)}
              ${
                r.portaria_dou
                  ? ` <span class="status-badge dou">DOU</span> ${
                      r.dou_url
                        ? `<a class="dou-link" href="${escapeHtml(r.dou_url)}" target="_blank" rel="noopener">${escapeHtml(r.portaria_dou)}</a>`
                        : escapeHtml(r.portaria_dou)
                    }`
                  : ""
              }
              ${r.deaths || r.homeless_desabrigados ? `<br/><span class="muted">Óbitos: ${r.deaths} · Desabrigados: ${fmtNum(r.homeless_desabrigados)} · Desalojados: ${fmtNum(r.displaced_desalojados)}</span>` : ""}
            </li>`
          )
          .join("")}
      </ul>
    </section>
  `;

  // 6. Contextual Companion Links (Ecossistema Aberto BR — same-tab, Zero-PII)
  html += `
    <section class="panel-section no-print" id="eco-companion-card" aria-label="Portais complementares do Ecossistema Aberto BR">
      <div class="section-title">
        <span>Ecossistema Aberto BR · Próximos Passos</span>
        <span class="status-badge">Zero-PII</span>
      </div>
      <ul class="item-list">
        <li class="item-row">
          <a href="https://vstiago.github.io/campo-br/zarc/"><strong>ZARC 2026/27 &amp; Risco Climático (campo-br) →</strong></a><br/>
          <span class="muted">Produtor rural: janelas de plantio, solos AD1–AD6 e enquadramento PROAGRO.</span>
        </li>
        <li class="item-row">
          <a href="https://vstiago.github.io/campo-br/garantia-safra/"><strong>Garantia-Safra (campo-br) →</strong></a> ·
          <a href="https://vstiago.github.io/campo-br/renegociacao-credito/"><strong>Renegociação MCR 2-6-4 →</strong></a><br/>
          <span class="muted">Use o histórico de decretos S2iD/DOU acima para instruir perda de safra e alongamento rural.</span>
        </li>
        <li class="item-row">
          <a href="https://vstiago.github.io/estudante-br/escolas/"><strong>Escolas &amp; IDEB (estudante-br) →</strong></a> ·
          <a href="https://vstiago.github.io/saude-br/unidades-sus/"><strong>Unidades SUS / CNES (saude-br) →</strong></a><br/>
          <span class="muted">Consulte detalhes das escolas INEP e unidades de saúde CNES no município.</span>
        </li>
      </ul>
    </section>
  `;

  el.innerHTML = html;

  bindInspectorShareActions();
  updatePrintDossier();

  document.getElementById("clear-point-btn")?.addEventListener("click", () => {
    state.selectedPointReport = null;
    if (state.searchMarker) {
      state.searchMarker.remove();
      state.searchMarker = null;
    }
    renderInspector();
  });

  el.querySelectorAll("[data-fly-lon]").forEach((node) => {
    const flyToFacility = () => {
      const lon = parseFloat(node.getAttribute("data-fly-lon") || "");
      const lat = parseFloat(node.getAttribute("data-fly-lat") || "");
      setMobileView("map");
      state.map?.resize?.();
      if (state.map && Number.isFinite(lon) && Number.isFinite(lat)) {
        state.map.flyTo({ center: [lon, lat], zoom: 15 });
      }
    };
    node.addEventListener("click", flyToFacility);
    node.addEventListener("keydown", (ev) => {
      const keyEv = /** @type {KeyboardEvent} */ (ev);
      if (keyEv.key === "Enter" || keyEv.key === " ") {
        ev.preventDefault();
        flyToFacility();
      }
    });
  });
}

/** @returns {void} */
function bindInspectorShareActions() {
  const feedbackEl = document.getElementById("inspector-share-feedback");
  /** @param {string} msg */
  const setFeedback = (msg) => {
    if (feedbackEl) feedbackEl.textContent = msg;
  };
  const qrBox = document.getElementById("inspector-qr-box");
  const qrSvgEl = document.getElementById("inspector-qr-svg");
  const qrBtn = document.getElementById("btn-toggle-muni-qr");

  const renderQrIfOpen = () => {
    if (!state.qrOpen || !qrSvgEl) return;
    const rep = buildAtlasReportData();
    if (!rep) return;
    const bridge = window.AtlasEcoBr;
    if (bridge?.renderShareQrInto) {
      bridge.renderShareQrInto(qrSvgEl, rep.shareUrl, {
        size: 96,
        darkColor: "#0d4266",
        doc: document,
      });
    } else {
      qrSvgEl.textContent = rep.shareUrl;
    }
  };

  renderQrIfOpen();

  document.getElementById("btn-share-muni-link")?.addEventListener("click", async () => {
    const rep = buildAtlasReportData();
    if (!rep) return;
    const bridge = window.AtlasEcoBr;
    let copied = false;
    try {
      if (bridge?.copyTextToClipboard) {
        copied = await bridge.copyTextToClipboard(rep.shareUrl, { doc: document });
      } else if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(rep.shareUrl);
        copied = true;
      }
    } catch (_) {
      copied = false;
    }
    setFeedback(
      copied
        ? "Link do município copiado (sem CEP ou endereço)."
        : `Link do município: ${rep.shareUrl}`,
    );
  });

  qrBtn?.addEventListener("click", () => {
    state.qrOpen = !state.qrOpen;
    if (qrBox) qrBox.hidden = !state.qrOpen;
    qrBtn.setAttribute("aria-expanded", state.qrOpen ? "true" : "false");
    renderQrIfOpen();
  });

  document.getElementById("btn-download-muni-card")?.addEventListener("click", () => {
    const rep = buildAtlasReportData();
    if (!rep) return;
    const bridge = window.AtlasEcoBr;
    if (!bridge?.buildSafeCardPayload || !bridge?.downloadResultCardPng) {
      setFeedback("Gerador de cartão ainda carregando; tente novamente em instantes.");
      return;
    }
    const cardRes = bridge.buildSafeCardPayload({
      siteId: "atlas",
      appName: "atlas-risco-br",
      slug: "",
      title: rep.title,
      category: "Atlas Risco BR · Painel Municipal",
      competencia: rep.competencia,
      highlights: rep.highlights,
      legalBasis: rep.legalBasis,
      shareUrl: rep.shareUrl,
    });
    if (!cardRes.ok) {
      setFeedback(cardRes.error || "Não foi possível gerar o cartão.");
      return;
    }
    try {
      const dlRes = bridge.downloadResultCardPng(cardRes.payload, {
        format: "square",
        filename: `atlas-risco-br-${rep.codeMuni}.png`,
        palette: bridge.CARD_PALETTES?.atlas,
        doc: document,
      });
      if (dlRes && dlRes.ok === false) {
        setFeedback(dlRes.error || "Não foi possível salvar o cartão PNG.");
        return;
      }
      setFeedback("Cartão PNG salvo no aparelho.");
    } catch (err) {
      setFeedback(err?.message || "Não foi possível salvar o cartão PNG.");
    }
  });

  document.getElementById("btn-print-muni-dossier")?.addEventListener("click", () => {
    updatePrintDossier();
    if (typeof window.print === "function") {
      window.print();
    }
  });
}

/**
 * @param {string} query
 * @returns {Promise<AtlasMunicipalityHit[]>}
 */
async function fetchMunicipalities(query) {
  const q = (query || "").trim();
  if (!q) return [];
  if (!state.isStaticMode) {
    try {
      const resp = await fetch(`/api/municipalities?q=${encodeURIComponent(q)}&limit=12`, { cache: "no-store" });
      if (resp.ok) {
        const data = await resp.json();
        return data.results || [];
      }
    } catch (_) {
      // Fallback below
    }
  }
  if (state.bootstrap?.has_duckdb_wasm && window.AtlasDuckDB?.searchMunicipalities) {
    try {
      return await window.AtlasDuckDB.searchMunicipalities(q, 12);
    } catch (_) {
      // Fallback to pilot list
    }
  }
  /**
   * @param {unknown} s
   * @returns {string}
   */
  const norm = (s) =>
    String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toUpperCase();
  const qn = norm(q);
  return (state.bootstrap?.cities || [])
    .filter((c) => norm(c.name_muni).includes(qn) || String(c.code_muni).startsWith(q))
    .slice(0, 12);
}

/** @returns {void} */
function clearSuggestions() {
  const list = document.getElementById("search-suggestions");
  if (list) {
    list.innerHTML = "";
    list.hidden = true;
  }
}

/**
 * @param {AtlasMunicipalityHit[]} items
 * @returns {void}
 */
function renderSuggestions(items) {
  const list = document.getElementById("search-suggestions");
  if (!list) return;
  if (!items || items.length === 0) {
    clearSuggestions();
    return;
  }
  list.innerHTML = items
    .map(
      (m) => `
      <li class="search-suggestion-item" role="option" tabindex="0" data-code-muni="${m.code_muni}" data-city-label="${escapeHtml(m.name_muni)}/${escapeHtml(m.uf)}">
        <span><strong>${escapeHtml(m.name_muni)}/${escapeHtml(m.uf)}</strong></span>
        <span class="suggest-meta">${m.is_pilot ? "Piloto" : m.has_uf_pack ? "UF Mapeada" : "Nacional"} · ${m.code_muni}</span>
      </li>`
    )
    .join("");
  list.hidden = false;
  list.querySelectorAll(".search-suggestion-item").forEach((el) => {
    const pick = () => {
      const cm = Number(el.getAttribute("data-code-muni"));
      const hint = el.getAttribute("data-city-label");
      clearSuggestions();
      const input = document.getElementById("search-input");
      if (input) input.blur();
      selectCity(cm, hint);
    };
    el.addEventListener("click", pick);
    el.addEventListener("keydown", (ev) => {
      if (/** @type {KeyboardEvent} */ (ev).key === "Enter") {
        ev.preventDefault();
        pick();
      }
    });
  });
}

/** @returns {void} */
function setupAutocomplete() {
  const input = /** @type {HTMLInputElement | null} */ (document.getElementById("search-input"));
  if (!input) return;
  input.addEventListener("input", () => {
    const val = input.value.trim();
    if (state.suggestTimer) clearTimeout(state.suggestTimer);
    if (val.length < 2 || /^-?\d+\.\d+/.test(val) || val.replace(/\D/g, "").length === 8) {
      clearSuggestions();
      return;
    }
    state.suggestTimer = setTimeout(async () => {
      const hits = await fetchMunicipalities(val);
      if (document.activeElement === input || hits.length > 0) {
        renderSuggestions(hits);
      }
    }, 150);
  });
  document.addEventListener("click", (ev) => {
    const form = document.getElementById("search-form");
    if (form && !form.contains(/** @type {Node | null} */ (ev.target))) clearSuggestions();
  });
}

/** @returns {void} */
function selectBrazilOverview() {
  state.selectReqId++;
  state.isNationalView = true;
  state.currentCodeMuni = null;
  state.cityBundle = null;
  state.liveBundle = null;
  state.liveLoading = false;
  state.pendingCityLabel = null;
  state.selectedPointReport = null;
  state.qrOpen = false;
  syncMuniHash(null);
  clearSuggestions();
  if (state.searchMarker) {
    state.searchMarker.remove();
    state.searchMarker = null;
  }
  renderCitySwitcher();
  if (state.mapReady && state.map) {
    state.map.stop();
    state.map.flyTo({ center: [-52.5, -14.5], zoom: 4.1, essential: true });
    ensureCustomLayers(state.map);
    updateMapSources();
    syncLayerVisibility();
  }
  renderInspector();
}

/**
 * @param {number | string} codeMuni
 * @returns {AtlasLiveBundle | null}
 */
function synthesizeCityLiveFromNational(codeMuni) {
  const nl = state.nationalLive;
  if (!nl) return null;
  const key = String(codeMuni);
  const cemAlerts = nl.cemaden_alerts_by_muni?.[key] || [];
  const inmetIds = nl.inmet_alert_ids_by_muni?.[key] || [];
  const inmetAlerts = inmetIds
    .map((aid) => nl.inmet_alerts_by_id?.[aid])
    .filter(/** @returns {a is AtlasActiveAlert} */ (a) => Boolean(a));
  const activeAlerts = [...cemAlerts, ...inmetAlerts];
  const muniRain = nl.muni_rain_max_24h?.[key] || null;
  const max24 = muniRain?.max_24h_mm ?? null;
  const muniGauges = (nl.gauges_geojson?.features || []).filter(
    (f) => String(f.properties?.codibge) === key
  );
  const inmetIdSet = new Set(inmetIds);
  const muniInmetPolys = (nl.inmet_geojson?.features || []).filter((f) => {
    const aid = f.properties?.alert_id;
    return typeof aid === "string" && inmetIdSet.has(aid);
  });
  return {
    alerts: {
      code_muni: Number(codeMuni),
      offline_mode: Boolean(nl.offline_mode),
      rain_conditions: {
        cemaden_max_24h_mm: max24,
        cemaden_station_count: muniRain?.station_count ?? 0,
        cemaden_updated_utc: nl.cemaden_updated_utc ?? null,
        cemaden_is_stale: Boolean(nl.cemaden_is_stale),
        open_meteo_past_72h_mm: null,
        open_meteo_next_24h_mm: null,
        effective_24h_mm: max24 ?? 0,
        effective_72h_mm: 0,
        effective_3h_mm: 0,
      },
      active_alerts: activeAlerts,
      inpe_fire_hotspots_24h: 0,
    },
    gauges_geojson: { type: "FeatureCollection", features: muniGauges },
    inmet_geojson: { type: "FeatureCollection", features: muniInmetPolys },
  };
}

const STATIC_PILOT_CODES = new Set([3303906, 4314902, 3550704, 2611606, 2704302, 3109006]);

/**
 * @param {number | string} codeMuni
 * @param {string | null} [labelHint]
 * @returns {Promise<void>}
 */
async function selectCity(codeMuni, labelHint = null) {
  const targetMuni = Number(codeMuni);
  const reqId = ++state.selectReqId;
  state.isNationalView = false;
  state.currentCodeMuni = targetMuni;
  state.cityBundle = null;
  state.liveBundle = null;
  state.liveLoading = true;
  state.pendingCityLabel = labelHint;
  state.selectedPointReport = null;
  state.qrOpen = false;
  clearSuggestions();
  if (state.searchMarker) {
    state.searchMarker.remove();
    state.searchMarker = null;
  }
  renderCitySwitcher();

  const duckDb = window.AtlasDuckDB;
  const useWasmDirect = Boolean(
    state.isStaticMode &&
      !STATIC_PILOT_CODES.has(targetMuni) &&
      state.bootstrap?.has_duckdb_wasm &&
      duckDb?.getCityBundle
  );

  if (useWasmDirect) {
    const el = document.getElementById("inspector-content");
    if (el) {
      el.innerHTML = `<section class="panel-section"><p class="muted">Carregando mapa e histórico da cidade no seu aparelho...</p></section>`;
    }
  }

  const cityPromise =
    useWasmDirect && duckDb
      ? duckDb.getCityBundle(targetMuni)
      : fetchModeJson(`/api/city/${targetMuni}`, `./data/city_${targetMuni}.json`).catch(async (err) => {
          if (state.isStaticMode && state.bootstrap?.has_duckdb_wasm && duckDb?.getCityBundle) {
            return await duckDb.getCityBundle(targetMuni);
          }
          throw err;
        });
  const livePromise =
    state.isStaticMode && !STATIC_PILOT_CODES.has(targetMuni)
      ? Promise.resolve(synthesizeCityLiveFromNational(targetMuni))
      : fetchModeJson(`/api/live/${targetMuni}`, `./data/live_${targetMuni}.json`).catch(() =>
          synthesizeCityLiveFromNational(targetMuni)
        );

  let cityBundle;
  try {
    cityBundle = await cityPromise;
  } catch (err) {
    if (reqId === state.selectReqId) {
      state.liveLoading = false;
      showInspectorMessage(
        `Falha ao carregar município ${targetMuni}: ${escapeHtml(err?.message || String(err))}`
      );
    }
    return;
  }
  if (reqId !== state.selectReqId) return;

  state.cityBundle = cityBundle;
  state.liveBundle = null;
  state.pendingCityLabel = null;

  const prof = cityBundle.profile;
  renderCitySwitcher();
  syncMuniHash(targetMuni);

  if (state.mapReady && state.map) {
    state.map.stop();
    state.map.jumpTo({
      center: [prof.centroid_lon, prof.centroid_lat],
      zoom: 11.4,
    });
    ensureCustomLayers(state.map);
    updateMapSources();
    syncLayerVisibility();
  }
  renderInspector();

  let liveBundle = null;
  try {
    liveBundle = (await livePromise) || synthesizeCityLiveFromNational(targetMuni);
  } finally {
    if (reqId === state.selectReqId) {
      state.liveLoading = false;
    }
  }
  if (reqId !== state.selectReqId) return;
  if (liveBundle) {
    state.liveBundle = liveBundle;
    if (state.mapReady && state.map) {
      updateMapSources();
      syncLayerVisibility();
    }
  }
  renderInspector();
}

/**
 * @param {number} lon
 * @param {number} lat
 * @param {AtlasCepMeta | null} [cepMeta]
 * @returns {AtlasPointReport}
 */
function inspectPointStatic(lon, lat, cepMeta = null) {
  const bundle = state.cityBundle;
  if (!bundle) {
    throw new Error("Município ainda não carregado.");
  }
  /** @type {AtlasStructuralHazardHit[]} */
  const hits = [];
  for (const f of bundle.hazards_geojson?.features || []) {
    if (pointInFeature(lon, lat, f.geometry)) {
      const p = f.properties;
      const dyn = classifyDynamicState(p.hazard_category, state.liveBundle, state.simRainMm);
      hits.push({
        polygon_id: p.polygon_id,
        match_relation: "inside_polygon",
        distance_m: 0,
        hazard_category: p.hazard_category,
        risk_tier: p.risk_tier,
        dynamic_state: dyn.state,
        activation_reason: dyn.reason,
        sector_locality: p.sector_locality,
        censo2022_est_pop_exposed: p.censo2022_est_pop_exposed,
      });
    }
  }
  const prof = bundle.profile;
  const inHigh = hits.some((h) => ["R4_very_high", "R3_high", "zas_self_rescue", "zss_secondary"].includes(h.risk_tier));
  return {
    resolved_location: {
      lat,
      lon,
      precision: cepMeta ? (cepMeta.isGeneral ? "general_municipality_cep" : "cep_centroid") : "exact_coordinates",
      code_muni: prof.code_muni,
      name_muni: prof.name_muni,
      uf: prof.uf,
    },
    in_mapped_high_risk_area: inHigh,
    highest_structural_risk: hits[0]?.risk_tier || null,
    coverage_caveat: cepMeta?.isGeneral
      ? "CEP geral municipal: não permite afirmar interseção de encosta/rua."
      : prof.coverage_caveat,
    structural_hazards: hits,
  };
}

/**
 * @param {string} messageHtml
 * @returns {void}
 */
function showInspectorMessage(messageHtml) {
  const el = document.getElementById("inspector-content");
  if (!el) return;
  const banner = `<section class="panel-section" id="search-error-banner"><p class="caveat-box">${messageHtml}</p></section>`;
  const existing = document.getElementById("search-error-banner");
  if (existing) {
    existing.outerHTML = banner;
  } else {
    el.insertAdjacentHTML("afterbegin", banner);
  }
}

/**
 * @param {number} lon
 * @param {number} lat
 * @param {string | null} [cepStr]
 * @returns {Promise<void>}
 */
async function handleQueryPoint(lon, lat, cepStr = null) {
  if (!state.isStaticMode) {
    try {
      const params = new URLSearchParams();
      if (cepStr) {
        params.set("cep", cepStr);
      } else {
        params.set("lat", String(lat));
        params.set("lon", String(lon));
      }
      if (state.simRainMm !== null) params.set("sim_rain_mm", String(state.simRainMm));
      const resp = await fetch(`/api/check?${params.toString()}`);
      if (resp.ok) {
        const report = await resp.json();
        const resolvedMuni = report.resolved_location?.code_muni;
        const hasSubMuni =
          resolvedMuni &&
          !(report.coverage_caveat || "").includes("não integra o pacote vetorial");
        if (resolvedMuni && resolvedMuni !== state.currentCodeMuni && hasSubMuni) {
          const labelHint = report.resolved_location?.name_muni
            ? `${report.resolved_location.name_muni}/${report.resolved_location.uf}`
            : null;
          await selectCity(resolvedMuni, labelHint);
        }
        if (state.searchMarker) state.searchMarker.remove();
        if (state.map) {
          state.searchMarker = new maplibregl.Marker({ color: "#1d4ed8" })
            .setLngLat([report.resolved_location.lon, report.resolved_location.lat])
            .addTo(state.map);
          state.map.flyTo({ center: [report.resolved_location.lon, report.resolved_location.lat], zoom: 14.5 });
        }
        state.selectedPointReport = report;
        renderInspector();
        return;
      }
      if (cepStr) {
        showInspectorMessage(
          "CEP não encontrado no índice local. Informe um CEP válido de 8 dígitos ou coordenadas <code>lat, lon</code>."
        );
        return;
      }
    } catch (_) {
      if (cepStr) {
        showInspectorMessage(
          "Falha ao consultar CEP no servidor local. Informe coordenadas <code>lat, lon</code> ou selecione outro CEP."
        );
        return;
      }
      // Static coordinate fallback below
    }
  }

  if (cepStr) {
    showInspectorMessage(
      "CEP não encontrado no índice local. Informe um CEP válido de 8 dígitos ou coordenadas <code>lat, lon</code>."
    );
    return;
  }

  if (state.bootstrap?.has_duckdb_wasm && window.AtlasDuckDB?.inspectPoint) {
    try {
      const report = await window.AtlasDuckDB.inspectPoint(
        lon,
        lat,
        null,
        state.liveBundle,
        state.simRainMm
      );
      const rm = report.resolved_location?.code_muni;
      if (rm && Number(rm) !== Number(state.currentCodeMuni)) {
        const hint = report.resolved_location?.name_muni
          ? `${report.resolved_location.name_muni}/${report.resolved_location.uf}`
          : null;
        await selectCity(rm, hint);
      }
      if (state.searchMarker) state.searchMarker.remove();
      if (state.map) {
        state.searchMarker = new maplibregl.Marker({ color: "#1d4ed8" })
          .setLngLat([lon, lat])
          .addTo(state.map);
        state.map.flyTo({ center: [lon, lat], zoom: Math.max(state.map.getZoom(), 14.2) });
      }
      state.selectedPointReport = report;
      renderInspector();
      return;
    } catch (_) {
      // Fallback to in-memory polygon check below
    }
  }

  if (!state.cityBundle) return;
  if (state.searchMarker) state.searchMarker.remove();
  if (state.map) {
    state.searchMarker = new maplibregl.Marker({ color: "#1d4ed8" }).setLngLat([lon, lat]).addTo(state.map);
    state.map.flyTo({ center: [lon, lat], zoom: 14.5 });
  }
  state.selectedPointReport = inspectPointStatic(lon, lat);
  renderInspector();
}

/**
 * @param {Event} ev
 * @returns {Promise<void>}
 */
async function handleSearchSubmit(ev) {
  ev.preventDefault();
  const input = /** @type {HTMLInputElement | null} */ (document.getElementById("search-input"));
  const q = input ? input.value.trim() : "";
  if (!q) return;
  clearSuggestions();

  const coordMatch = q.match(/^(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)$/);
  if (coordMatch) {
    await handleQueryPoint(parseFloat(coordMatch[2]), parseFloat(coordMatch[1]));
    return;
  }

  const cepDigits = q.replace(/\D/g, "");
  if (cepDigits.length === 8) {
    if (!state.isStaticMode) {
      await handleQueryPoint(0, 0, cepDigits);
      return;
    }
    const entry = state.cityBundle?.cep_index?.[cepDigits];
    if (entry) {
      const [lon, lat, _spr, isGeneral] = entry;
      state.selectedPointReport = isGeneral
        ? inspectPointStatic(lon, lat, { isGeneral: true })
        : inspectPointStatic(lon, lat, { isGeneral: false });
      if (state.searchMarker) state.searchMarker.remove();
      if (state.map) {
        state.searchMarker = new maplibregl.Marker({ color: "#1d4ed8" }).setLngLat([lon, lat]).addTo(state.map);
        state.map.flyTo({ center: [lon, lat], zoom: 14.5 });
      }
      renderInspector();
      return;
    }
    if (state.bootstrap?.has_duckdb_wasm && window.AtlasDuckDB?.resolveCep) {
      try {
        const hit = await window.AtlasDuckDB.resolveCep(cepDigits);
        if (hit) {
          if (Number(hit.code_muni) !== Number(state.currentCodeMuni)) {
            const hint = hit.name_muni ? `${hit.name_muni}/${hit.uf}` : null;
            await selectCity(hit.code_muni, hint);
          }
          const report = await window.AtlasDuckDB.inspectPoint(
            hit.lon,
            hit.lat,
            { isGeneral: Boolean(hit.is_general_cep), spreadRadiusM: hit.spread_radius_m },
            state.liveBundle,
            state.simRainMm
          );
          if (state.searchMarker) state.searchMarker.remove();
          if (state.map) {
            state.searchMarker = new maplibregl.Marker({ color: "#1d4ed8" })
              .setLngLat([hit.lon, hit.lat])
              .addTo(state.map);
            state.map.flyTo({ center: [hit.lon, hit.lat], zoom: 14.5 });
          }
          state.selectedPointReport = report;
          renderInspector();
          return;
        }
      } catch (_) {
        // Show message below
      }
    }
    showInspectorMessage(
      `CEP ${cepDigits} não encontrado na base CNEFE 2022. Informe outro CEP de 8 dígitos ou coordenadas <code>lat, lon</code>.`
    );
    return;
  }

  const hits = await fetchMunicipalities(q);
  if (hits.length > 0) {
    const hint = hits[0].name_muni ? `${hits[0].name_muni}/${hits[0].uf}` : null;
    await selectCity(hits[0].code_muni, hint);
    return;
  }

  showInspectorMessage(
    "Município não encontrado. Informe um nome de município (ex.: Blumenau/SC), CEP de 8 dígitos ou coordenadas <code>lat, lon</code>."
  );
}

/**
 * @param {maplibregl.Map} map
 * @returns {void}
 */
function ensureCustomLayers(map) {
  if (state.bootstrap?.has_pmtiles && state.bootstrap?.pmtiles_url && !map.getSource("atlas_pm")) {
    registerPmtilesProtocol();
    map.addSource("atlas_pm", {
      type: "vector",
      url: "pmtiles://" + absUrl(state.bootstrap.pmtiles_url),
    });
  }

  if (map.getSource("atlas_pm")) {
    if (!map.getLayer("pm-munis-fill")) {
      map.addLayer({
        id: "pm-munis-fill",
        type: "fill",
        source: "atlas_pm",
        "source-layer": "municipalities",
        maxzoom: 11,
        paint: {
          "fill-color": [
            "case",
            ["boolean", ["get", "has_uf_pack"], false], "#0284c7",
            "#94a3b8",
          ],
          "fill-opacity": [
            "case",
            ["boolean", ["get", "has_uf_pack"], false], 0.08,
            0.04,
          ],
        },
      });
    }
    if (!map.getLayer("pm-munis-outline")) {
      map.addLayer({
        id: "pm-munis-outline",
        type: "line",
        source: "atlas_pm",
        "source-layer": "municipalities",
        maxzoom: 11,
        paint: {
          "line-color": "#64748b",
          "line-width": 0.65,
          "line-opacity": 0.4,
        },
      });
    }
    if (!map.getLayer("pm-hazards-fill")) {
      map.addLayer({
        id: "pm-hazards-fill",
        type: "fill",
        source: "atlas_pm",
        "source-layer": "hazards",
        paint: {
          "fill-color": [
            "case",
            ["==", ["get", "hazard_category"], "dam_breach_zas"], "#991b1b",
            ["==", ["get", "hazard_category"], "erosion_subsidence"], "#b45309",
            ["in", ["get", "hazard_category"], ["literal", ["flood", "flash_flood"]]], "#0369a1",
            "#c2410c",
          ],
          "fill-opacity": [
            "case",
            ["in", ["get", "risk_tier"], ["literal", ["R4_very_high", "zas_self_rescue"]]], 0.44,
            0.28,
          ],
        },
      });
    }
    if (!map.getLayer("pm-hazards-outline")) {
      map.addLayer({
        id: "pm-hazards-outline",
        type: "line",
        source: "atlas_pm",
        "source-layer": "hazards",
        paint: {
          "line-color": "#7c2d12",
          "line-width": 0.9,
          "line-opacity": 0.65,
        },
      });
    }
    if (!map.getLayer("pm-dams-circle")) {
      map.addLayer({
        id: "pm-dams-circle",
        type: "circle",
        source: "atlas_pm",
        "source-layer": "dams",
        paint: {
          "circle-radius": 4.5,
          "circle-color": "#7f1d1d",
          "circle-stroke-width": 1.2,
          "circle-stroke-color": "#ffffff",
        },
      });
    }
    if (!map.getLayer("pm-facilities-circle")) {
      map.addLayer({
        id: "pm-facilities-circle",
        type: "circle",
        source: "atlas_pm",
        "source-layer": "facilities",
        paint: {
          "circle-radius": 4,
          "circle-color": [
            "match",
            ["get", "facility_type"],
            "hospital_upa", "#be123c",
            "ubs_health_clinic", "#0d9488",
            "#1d4ed8",
          ],
          "circle-stroke-width": 1,
          "circle-stroke-color": "#ffffff",
        },
      });
    }
  }

  const emptyFc = { type: "FeatureCollection", features: [] };
  for (const sid of ["hazards", "inmet", "dams", "facilities", "gauges"]) {
    if (!map.getSource(sid)) {
      map.addSource(sid, { type: "geojson", data: emptyFc });
    }
  }

  if (!map.getLayer("inmet-fill")) {
    map.addLayer({
      id: "inmet-fill",
      type: "fill",
      source: "inmet",
      paint: { "fill-color": "#eab308", "fill-opacity": 0.14 },
    });
  }
  if (!map.getLayer("inmet-outline")) {
    map.addLayer({
      id: "inmet-outline",
      type: "line",
      source: "inmet",
      paint: { "line-color": "#ca8a04", "line-width": 2, "line-dasharray": [3, 2] },
    });
  }
  if (!map.getLayer("hazards-fill")) {
    map.addLayer({
      id: "hazards-fill",
      type: "fill",
      source: "hazards",
      paint: {
        "fill-color": [
          "case",
          ["==", ["get", "dynamic_state"], "official_alert_active"], "#dc2626",
          ["==", ["get", "dynamic_state"], "pluviometric_watch"], "#f59e0b",
          ["==", ["get", "hazard_category"], "dam_breach_zas"], "#991b1b",
          ["==", ["get", "hazard_category"], "erosion_subsidence"], "#b45309",
          ["in", ["get", "hazard_category"], ["literal", ["flood", "flash_flood"]]], "#0369a1",
          "#c2410c",
        ],
        "fill-opacity": [
          "case",
          ["==", ["get", "dynamic_state"], "official_alert_active"], 0.62,
          ["==", ["get", "dynamic_state"], "pluviometric_watch"], 0.56,
          ["in", ["get", "risk_tier"], ["literal", ["R4_very_high", "zas_self_rescue"]]], 0.48,
          0.32,
        ],
      },
    });
  }
  if (!map.getLayer("hazards-outline")) {
    map.addLayer({
      id: "hazards-outline",
      type: "line",
      source: "hazards",
      paint: {
        "line-color": [
          "case",
          ["==", ["get", "dynamic_state"], "official_alert_active"], "#7f1d1d",
          ["==", ["get", "dynamic_state"], "pluviometric_watch"], "#b45309",
          ["==", ["get", "hazard_category"], "dam_breach_zas"], "#7f1d1d",
          ["==", ["get", "hazard_category"], "erosion_subsidence"], "#78350f",
          ["in", ["get", "hazard_category"], ["literal", ["flood", "flash_flood"]]], "#075985",
          "#9a3412",
        ],
        "line-width": [
          "case",
          ["==", ["get", "dynamic_state"], "official_alert_active"], 2.4,
          ["==", ["get", "dynamic_state"], "pluviometric_watch"], 2.0,
          1.1,
        ],
      },
    });
  }
  if (!map.getLayer("dams-circle")) {
    map.addLayer({
      id: "dams-circle",
      type: "circle",
      source: "dams",
      paint: {
        "circle-radius": 6,
        "circle-color": "#7f1d1d",
        "circle-stroke-width": 1.5,
        "circle-stroke-color": "#ffffff",
      },
    });
  }
  if (!map.getLayer("facilities-circle")) {
    map.addLayer({
      id: "facilities-circle",
      type: "circle",
      source: "facilities",
      paint: {
        "circle-radius": 5.5,
        "circle-color": [
          "match",
          ["get", "facility_type"],
          "hospital_upa", "#be123c",
          "ubs_health_clinic", "#0d9488",
          "#1d4ed8",
        ],
        "circle-stroke-width": 1.4,
        "circle-stroke-color": "#ffffff",
      },
    });
  }
  if (!map.getLayer("gauges-circle")) {
    map.addLayer({
      id: "gauges-circle",
      type: "circle",
      source: "gauges",
      paint: {
        "circle-radius": 5,
        "circle-color": "#0284c7",
        "circle-stroke-width": 1.5,
        "circle-stroke-color": "#ffffff",
      },
    });
  }
  if (!map.getLayer("gauges-label")) {
    const dark = isDarkThemeActive();
    map.addLayer({
      id: "gauges-label",
      type: "symbol",
      source: "gauges",
      layout: {
        "text-field": ["concat", ["to-string", ["coalesce", ["get", "acumulado_24h_mm"], 0]], " mm"],
        "text-size": 11,
        "text-offset": [0, 1.3],
      },
      paint: {
        "text-color": dark ? "#bae6fd" : "#0c4a6e",
        "text-halo-color": dark ? "#0f172a" : "#ffffff",
        "text-halo-width": 1.5,
      },
    });
  }
}

/** @returns {void} */
function initMap() {
  registerPmtilesProtocol();
  const initialStyle = getMapStyleUrl();
  state.currentMapStyleUrl = initialStyle;
  const map = new maplibregl.Map({
    container: "map",
    style: initialStyle,
    center: [-43.1786, -22.505],
    zoom: 11.4,
    attributionControl: true,
  });
  map.addControl(new maplibregl.NavigationControl(), "top-right");

  map.on("error", (e) => {
    const errText = `${e?.error?.url || ""} ${e?.error?.message || ""}`;
    if (
      !state.fallbackApplied &&
      (errText.includes("openfreemap") ||
        e?.sourceId === "openmaptiles" ||
        (!e?.sourceId && Boolean(state.currentMapStyleUrl?.includes("openfreemap")) && !state.mapReady))
    ) {
      state.fallbackApplied = true;
      map.setStyle(FALLBACK_RASTER_STYLE);
    }
  });

  map.on("style.load", () => {
    if (!state.mapReady) return;
    ensureCustomLayers(map);
    updateMapSources();
    syncLayerVisibility();
  });

  map.on("load", () => {
    state.mapReady = true;
    ensureCustomLayers(map);

    map.on("click", (ev) => {
      if (state.isNationalView && map.getZoom() < 7.5 && map.getLayer("pm-munis-fill")) {
        const feats = map.queryRenderedFeatures(ev.point, { layers: ["pm-munis-fill"] });
        const cm = feats?.[0]?.properties?.code_muni;
        if ((typeof cm === "number" || typeof cm === "string") && cm) {
          selectCity(cm);
          return;
        }
      }
      if (ev.lngLat) {
        handleQueryPoint(ev.lngLat.lng, ev.lngLat.lat);
      }
    });

    if (state.cityBundle) {
      const prof = state.cityBundle.profile;
      map.jumpTo({ center: [prof.centroid_lon, prof.centroid_lat], zoom: 11.4 });
      updateMapSources();
      syncLayerVisibility();
    } else if (state.isNationalView) {
      map.jumpTo({ center: [-52.5, -14.5], zoom: 4.1 });
      updateMapSources();
      syncLayerVisibility();
    }
  });

  state.map = map;
}

/** @returns {Promise<void>} */
async function loadNationalLive() {
  if (state.bootstrap?.has_live_national === false) return;
  try {
    const nl = await fetchModeJson("/api/live-national", "./data/live_national.json");
    state.nationalLive = nl;
    if (state.isNationalView) {
      if (state.mapReady) updateMapSources();
      renderInspector();
    } else if (state.cityBundle && !state.liveBundle && state.currentCodeMuni) {
      const syn = synthesizeCityLiveFromNational(state.currentCodeMuni);
      if (syn) {
        state.liveBundle = syn;
        if (state.mapReady) {
          updateMapSources();
          syncLayerVisibility();
        }
        renderInspector();
      }
    }
  } catch (_) {
    // Optional national live overlay
  }
}

/** @returns {void} */
function setupUiChrome() {
  initThemeManager();

  const ecoSwitcher = /** @type {HTMLDetailsElement | null} */ (document.getElementById("eco-switcher"));
  const ecoSummary = ecoSwitcher?.querySelector("summary");
  if (ecoSwitcher) {
    ecoSwitcher.addEventListener("toggle", () => {
      ecoSummary?.setAttribute("aria-expanded", ecoSwitcher.open ? "true" : "false");
    });
    document.addEventListener("click", (ev) => {
      if (ecoSwitcher.open && !ecoSwitcher.contains(/** @type {Node | null} */ (ev.target))) {
        ecoSwitcher.open = false;
      }
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && ecoSwitcher.open) {
        ecoSwitcher.open = false;
        ecoSummary?.focus();
      }
    });
  }

  const rainSimPanel = document.getElementById("rain-sim-panel");
  const rainSimBody = document.getElementById("rain-sim-body");
  const rainSimToggle = document.getElementById("rain-sim-toggle");
  if (rainSimPanel && rainSimBody && rainSimToggle) {
    rainSimToggle.addEventListener("click", () => {
      const willCollapse = !rainSimBody.hidden;
      rainSimBody.hidden = willCollapse;
      rainSimPanel.classList.toggle("is-collapsed", willCollapse);
      rainSimToggle.setAttribute("aria-expanded", String(!willCollapse));
      rainSimToggle.textContent = willCollapse ? "Expandir" : "Ocultar";
    });
  }

  /**
   * @param {string} modalId
   * @param {string[]} openBtnIds
   * @param {string} closeBtnId
   */
  const bindDialogModal = (modalId, openBtnIds, closeBtnId) => {
    const modalEl = document.getElementById(modalId);
    if (!modalEl) return;
    const modal = /** @type {HTMLDialogElement} */ (modalEl);
    const openModal = () => {
      if (typeof modal.showModal === "function") {
        modal.showModal();
      } else {
        modal.setAttribute("open", "");
      }
    };
    const closeModal = () => {
      if (typeof modal.close === "function") {
        modal.close();
      } else {
        modal.removeAttribute("open");
      }
    };
    openBtnIds.forEach((id) => {
      document.getElementById(id)?.addEventListener("click", openModal);
    });
    document.getElementById(closeBtnId)?.addEventListener("click", closeModal);
    modal.addEventListener("click", (ev) => {
      if (ev.target === modal) closeModal();
    });
  };
  bindDialogModal("about-data-modal", ["btn-about-data"], "btn-close-about");
  bindDialogModal(
    "alerts-guide-modal",
    ["btn-alerts-guide", "btn-footer-alerts-guide"],
    "btn-close-alerts-guide",
  );

  const workspace = document.getElementById("workspace");
  const tabMap = document.getElementById("tab-mobile-map");
  const tabReport = document.getElementById("tab-mobile-report");
  setMobileView = (view) => {
    if (!workspace) return;
    workspace.setAttribute("data-mobile-view", view);
    if (tabMap) {
      tabMap.classList.toggle("is-active", view === "map");
      tabMap.setAttribute("aria-pressed", view === "map" ? "true" : "false");
    }
    if (tabReport) {
      tabReport.classList.toggle("is-active", view === "report");
      tabReport.setAttribute("aria-pressed", view === "report" ? "true" : "false");
    }
    if (view === "map" && state.map) {
      window.requestAnimationFrame(() => state.map?.resize());
    }
  };
  tabMap?.addEventListener("click", () => setMobileView("map"));
  tabReport?.addEventListener("click", () => setMobileView("report"));

  const overlayPairs = [
    { btn: document.getElementById("mobile-layers-toggle"), panel: document.getElementById("layer-controls") },
    { btn: document.getElementById("mobile-rain-toggle"), panel: document.getElementById("rain-sim-panel") },
    { btn: document.getElementById("mobile-legend-toggle"), panel: document.getElementById("legend-card") },
  ].filter(
    /** @returns {p is { btn: HTMLElement, panel: HTMLElement }} */
    (p) => Boolean(p.btn && p.panel),
  );

  overlayPairs.forEach((pair) => {
    pair.btn.addEventListener("click", () => {
      const willOpen = !pair.panel.classList.contains("is-open");
      overlayPairs.forEach((other) => {
        const open = other === pair ? willOpen : false;
        other.panel.classList.toggle("is-open", open);
        other.btn.setAttribute("aria-expanded", String(open));
      });
      if (pair.panel === rainSimPanel && willOpen && rainSimPanel) {
        if (rainSimBody) rainSimBody.hidden = false;
        rainSimPanel.classList.remove("is-collapsed");
        if (rainSimToggle) {
          rainSimToggle.setAttribute("aria-expanded", "true");
          rainSimToggle.textContent = "Ocultar";
        }
      }
      const legendPanel = document.getElementById("legend-card");
      legendPanel?.closest(".map-overlay-bottom")?.classList.toggle(
        "legend-open",
        Boolean(legendPanel?.classList.contains("is-open"))
      );
    });
  });

  window.addEventListener("beforeprint", () => updatePrintDossier());
  window.addEventListener("hashchange", () => {
    const hashMuni = parseMuniFromLocation();
    if (hashMuni && hashMuni !== state.currentCodeMuni && state.bootstrap) {
      selectCity(hashMuni);
    }
  });
}

/** @returns {Promise<void>} */
async function bootstrap() {
  setupUiChrome();
  state.bootstrap = await detectBootstrap();
  const ufCount = state.bootstrap.installed_uf_count ?? 0;
  const pilotCount = state.bootstrap.cities?.length ?? 6;
  const coverageText = ufCount > 0 ? `${ufCount} UFs` : `${pilotCount} cidades piloto`;
  const snapshotLabel = document.getElementById("snapshot-label");
  if (snapshotLabel) {
    snapshotLabel.textContent =
      `Mapa de risco climático · ${coverageText} · dados ${state.bootstrap.snapshot_tag}`;
  }

  initMap();
  setupAutocomplete();
  loadNationalLive();

  document.getElementById("search-form")?.addEventListener("submit", handleSearchSubmit);

  document.querySelectorAll("#layer-controls input[type='checkbox']").forEach((cb) => {
    cb.addEventListener("change", syncLayerVisibility);
  });

  const slider = /** @type {HTMLInputElement | null} */ (document.getElementById("rain-sim-slider"));
  const simVal = document.getElementById("rain-sim-value");
  const simBadge = document.getElementById("sim-badge");
  const resetBtn = document.getElementById("rain-sim-reset");

  slider?.addEventListener("input", () => {
    const val = Number(slider.value);
    if (val <= 0) {
      state.simRainMm = null;
      if (simVal) simVal.textContent = "Agora";
      if (simBadge) {
        simBadge.textContent = "TEMPO REAL";
        simBadge.classList.remove("sim-active");
      }
      if (resetBtn) resetBtn.hidden = true;
    } else {
      state.simRainMm = val;
      if (simVal) simVal.textContent = `${val} mm`;
      if (simBadge) {
        simBadge.textContent = "MODO SIMULAÇÃO";
        simBadge.classList.add("sim-active");
      }
      if (resetBtn) resetBtn.hidden = false;
    }
    updateMapSources();
    renderInspector();
  });

  resetBtn?.addEventListener("click", () => {
    if (!slider) return;
    slider.value = "0";
    slider.dispatchEvent(new Event("input"));
  });

  // Start with deep-linked #muni=..., Petrópolis/RJ (3303906), or first pilot city
  const hashMuni = parseMuniFromLocation();
  const defaultCity = state.bootstrap.cities.find((c) => c.code_muni === 3303906) || state.bootstrap.cities[0];
  await selectCity(hashMuni || defaultCity.code_muni);
}

bootstrap().catch((err) => {
  const inspectorEl = document.getElementById("inspector-content");
  if (inspectorEl) {
    inspectorEl.innerHTML = `<p class="muted">Erro ao inicializar: ${escapeHtml(err.message)}</p>`;
  }
});
