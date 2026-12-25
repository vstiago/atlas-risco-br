// @ts-check
/* Client-side DuckDB-Wasm browser query engine for nationwide Zero-PII lookups (WBS 10.3). */

/**
 * @typedef {Record<string, unknown>} DuckDbRow
 */

/**
 * @typedef {object} DuckDbResultTable
 * @property {number} numRows
 * @property {(idx: number) => { toJSON: () => Record<string, unknown> }} get
 */

/**
 * @typedef {object} DuckDbConnection
 * @property {(sql: string) => Promise<DuckDbResultTable>} query
 * @property {() => Promise<void>} close
 */

/**
 * @typedef {object} DuckDbInstance
 * @property {(mainModule: string, pthreadWorker?: string) => Promise<void>} instantiate
 * @property {(name: string, url: string, protocol: number, directIO: boolean) => Promise<void>} registerFileURL
 * @property {() => Promise<DuckDbConnection>} connect
 */

/**
 * @typedef {object} DuckDbModule
 * @property {() => unknown} getJsDelivrBundles
 * @property {(bundles: unknown) => Promise<{ mainWorker: string, mainModule: string, pthreadWorker?: string }>} selectBundle
 * @property {new (level: number) => unknown} ConsoleLogger
 * @property {{ WARNING: number }} LogLevel
 * @property {new (logger: unknown, worker: Worker) => DuckDbInstance} AsyncDuckDB
 * @property {{ HTTP: number }} DuckDBDataProtocol
 */

(() => {
  const DUCKDB_ESM = "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/+esm";
  const PARQUET_FILES = [
    "muni_index_br.parquet",
    "cep_centroids_br.parquet",
    "s2id_history_br.parquet",
    "dams_br.parquet",
    "facilities_exposed_br.parquet",
    "hazards_mapped_br.parquet",
  ];

  /** @type {Promise<DuckDbInstance> | null} */
  let _initPromise = null;
  /** @type {DuckDbInstance | null} */
  let _dbInstance = null;

  /**
   * @param {unknown} s
   * @returns {string}
   */
  function normAscii(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toUpperCase()
      .replace(/[^A-Z0-9\s/-]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  /**
   * @param {unknown} val
   * @returns {string}
   */
  function sqlStr(val) {
    return "'" + String(val ?? "").replaceAll("'", "''") + "'";
  }

  /**
   * @param {Record<string, unknown>} obj
   * @returns {DuckDbRow}
   */
  function sanitizePlain(obj) {
    /** @type {DuckDbRow} */
    const out = {};
    for (const [k, v] of Object.entries(obj)) {
      out[k] = typeof v === "bigint" ? Number(v) : v;
    }
    return out;
  }

  /**
   * @param {string} [baseDataUrl="./data"]
   * @returns {Promise<DuckDbInstance>}
   */
  async function ensureDb(baseDataUrl = "./data") {
    if (_dbInstance) return _dbInstance;
    if (_initPromise) return _initPromise;

    _initPromise = (async () => {
      const duckdb = /** @type {DuckDbModule} */ (await import(DUCKDB_ESM));
      const bundles = duckdb.getJsDelivrBundles();
      const bundle = await duckdb.selectBundle(bundles);

      const workerBlob = new Blob([`importScripts("${bundle.mainWorker}");`], {
        type: "text/javascript",
      });
      const workerUrl = URL.createObjectURL(workerBlob);
      const worker = new Worker(workerUrl);
      const logger = new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING);
      const db = new duckdb.AsyncDuckDB(logger, worker);
      await db.instantiate(bundle.mainModule, bundle.pthreadWorker);

      for (const fname of PARQUET_FILES) {
        const fullUrl = new URL(`${baseDataUrl}/${fname}`, window.location.href).href;
        await db.registerFileURL(fname, fullUrl, duckdb.DuckDBDataProtocol.HTTP, false);
      }

      _dbInstance = db;
      return db;
    })();

    try {
      return await _initPromise;
    } catch (err) {
      _initPromise = null;
      throw err;
    }
  }

  /**
   * @param {string} sql
   * @param {string} [baseDataUrl="./data"]
   * @returns {Promise<DuckDbRow[]>}
   */
  async function queryRows(sql, baseDataUrl = "./data") {
    const db = await ensureDb(baseDataUrl);
    const conn = await db.connect();
    try {
      const result = await conn.query(sql);
      /** @type {DuckDbRow[]} */
      const rows = [];
      for (let i = 0; i < result.numRows; i++) {
        rows.push(sanitizePlain(result.get(i).toJSON()));
      }
      return rows;
    } finally {
      await conn.close();
    }
  }

  /**
   * @param {unknown} v
   * @returns {string | null}
   */
  function asOptStr(v) {
    return v != null && v !== "" ? String(v) : null;
  }

  /**
   * @param {unknown} v
   * @returns {number | null}
   */
  function asOptNum(v) {
    return v != null ? Number(v) : null;
  }

  /**
   * @param {number} id
   * @param {string} name
   * @param {unknown} pScore
   * @param {unknown} pClass
   * @param {unknown} y30o
   * @param {unknown} y30p
   * @param {unknown} y50o
   * @param {unknown} y50oc
   * @param {unknown} y50p
   * @param {unknown} y50pc
   * @returns {AtlasHazardProjection | null}
   */
  function buildHazardProj(id, name, pScore, pClass, y30o, y30p, y50o, y50oc, y50p, y50pc) {
    if (pScore == null && y30o == null && y30p == null && y50o == null && y50p == null) {
      return null;
    }
    /** @type {number | null} */
    let delta = null;
    /** @type {"increasing" | "decreasing" | "stable" | "unavailable"} */
    let trend = "unavailable";
    if (pScore != null && y50p != null) {
      delta = Math.round((Number(y50p) - Number(pScore)) * 10000) / 10000;
      if (delta >= 0.03) trend = "increasing";
      else if (delta <= -0.03) trend = "decreasing";
      else trend = "stable";
    }
    return {
      indicator_id: id,
      hazard_name: name,
      present_score: asOptNum(pScore),
      present_class: asOptStr(pClass),
      y2030_optimistic: asOptNum(y30o),
      y2030_pessimistic: asOptNum(y30p),
      y2050_optimistic: asOptNum(y50o),
      y2050_optimistic_class: asOptStr(y50oc),
      y2050_pessimistic: asOptNum(y50p),
      y2050_pessimistic_class: asOptStr(y50pc),
      delta_2050_pessimistic: delta,
      trend_2050: trend,
    };
  }

  /**
   * @param {DuckDbRow} m
   * @returns {AtlasClimateSummary | null}
   */
  function buildClimateSummary(m) {
    const landslide = buildHazardProj(
      60001,
      "Deslizamento de terra",
      m.adapta_landslide_present,
      m.adapta_landslide_present_class,
      m.adapta_landslide_2030_opt,
      m.adapta_landslide_2030_pess,
      m.adapta_landslide_2050_opt,
      m.adapta_landslide_2050_opt_class,
      m.adapta_landslide_2050_pess,
      m.adapta_landslide_2050_pess_class
    );
    const flood = buildHazardProj(
      60041,
      "Inundações, enxurradas e alagamentos",
      m.adapta_flood_present,
      m.adapta_flood_present_class,
      m.adapta_flood_2030_opt,
      m.adapta_flood_2030_pess,
      m.adapta_flood_2050_opt,
      m.adapta_flood_2050_opt_class,
      m.adapta_flood_2050_pess,
      m.adapta_flood_2050_pess_class
    );
    const drought = buildHazardProj(
      2,
      "Estresse hídrico / seca",
      m.adapta_drought_present,
      m.adapta_drought_present_class,
      m.adapta_drought_2030_opt,
      m.adapta_drought_2030_pess,
      m.adapta_drought_2050_opt,
      m.adapta_drought_2050_opt_class,
      m.adapta_drought_2050_pess,
      m.adapta_drought_2050_pess_class
    );
    if (!landslide && !flood && !drought) return null;
    return {
      source_agency: "AdaptaBrasil MCTI / INPE",
      scenarios_note:
        "Índices de ameaça [0–1]: baseline 2015/2020 vs. 2030/2050 (RCP 4.5 / RCP 8.5 para geo-hidrologia; SSP2-4.5 / SSP5-8.5 para seca).",
      landslide,
      flood_flash_flood: flood,
      water_stress_drought: drought,
    };
  }

  /**
   * @param {DuckDbRow} m
   * @returns {string}
   */
  function buildCoverageCaveat(m) {
    if (m.is_pilot) {
      return "Município piloto com cobertura vetorial completa (SGB R3/R4, BATER, ANA, ANM, Censo 2022, infraestruturas críticas e CEPs).";
    }
    if (m.has_uf_pack) {
      return `Município coberto pelo pacote estadual GeoParquet de ${String(m.uf || "")} (SGB, BATER, ANA, ANM, Censo 2022, escolas/UBS e CEPs via DuckDB-Wasm).`;
    }
    return "Cobertura municipal apenas (S2iD + AdaptaBrasil 2030/2050 + alertas ativos). Ausência de polígono R3/R4 não garante ausência de risco local.";
  }

  /**
   * @param {string} query
   * @param {number} [limit=12]
   * @returns {Promise<AtlasMunicipalityHit[]>}
   */
  async function searchMunicipalities(query, limit = 12) {
    const raw = String(query || "").trim();
    if (!raw) return [];
    const cap = Math.max(1, Math.min(50, Number(limit) || 12));

    let whereSql = "";
    let rankSql = "1";
    if (/^\d+$/.test(raw)) {
      whereSql = `CAST(code_muni AS VARCHAR) LIKE ${sqlStr(raw + "%")}`;
      rankSql = `CASE WHEN CAST(code_muni AS VARCHAR) = ${sqlStr(raw)} THEN 0 ELSE 1 END`;
    } else {
      let ufFilter = null;
      let cityRaw = raw;
      const m = raw.match(/^(.+?)\s*(?:\/|-|,)\s*([A-Za-z]{2})$/);
      if (m) {
        cityRaw = m[1].trim();
        ufFilter = m[2].trim().toUpperCase();
      }
      const qn = normAscii(cityRaw);
      if (!qn) return [];
      const ufCond = ufFilter ? `AND uf = ${sqlStr(ufFilter)}` : "";
      whereSql = `name_norm LIKE ${sqlStr("%" + qn + "%")} ${ufCond}`;
      rankSql = `CASE
        WHEN name_norm = ${sqlStr(qn)} THEN 0
        WHEN name_norm LIKE ${sqlStr(qn + "%")} THEN 1
        WHEN name_norm LIKE ${sqlStr("% " + qn + "%")} THEN 2
        ELSE 3
      END`;
    }

    return /** @type {AtlasMunicipalityHit[]} */ (
      /** @type {unknown} */ (
        await queryRows(`
      SELECT code_muni, name_muni, uf, centroid_lat, centroid_lon,
             is_pilot, has_uf_pack, has_sgb_mapping, has_bater_mapping
      FROM (
        SELECT *, ${rankSql} AS match_rank
        FROM read_parquet('muni_index_br.parquet')
        WHERE ${whereSql}
      ) t
      ORDER BY match_rank ASC, has_uf_pack DESC, censo_2022_population DESC, name_norm ASC
      LIMIT ${cap}
    `)
      )
    );
  }

  /**
   * @param {number | string} codeMuni
   * @returns {Promise<AtlasCityBundle>}
   */
  async function getCityBundle(codeMuni) {
    const cm = Math.trunc(Number(codeMuni));
    if (!Number.isFinite(cm) || cm <= 0) {
      throw new Error(`Código IBGE inválido: ${codeMuni}`);
    }

    const muniRows = await queryRows(`
      SELECT * FROM read_parquet('muni_index_br.parquet')
      WHERE code_muni = ${cm}
      LIMIT 1
    `);
    if (!muniRows.length) {
      throw new Error(`Município ${cm} não encontrado em muni_index_br.parquet`);
    }
    const m = muniRows[0];

    const [s2idRows, facRows, damRows, hazRows] = await Promise.all([
      queryRows(`
        SELECT protocol_s2id, event_date, register_date, year, cobrade_code,
               tipologia, disaster_group, status, deaths, injured,
               homeless_desabrigados, displaced_desalojados,
               record_source, portaria_dou, dou_url
        FROM read_parquet('s2id_history_br.parquet')
        WHERE code_muni = ${cm}
        ORDER BY year DESC, event_date DESC
        LIMIT 40
      `),
      queryRows(`
        SELECT facility_id, facility_type, name, lon, lat,
               hazard_categories_csv, highest_risk_tier,
               in_high_risk_polygon, distance_to_nearest_r3_r4_m
        FROM read_parquet('facilities_exposed_br.parquet')
        WHERE code_muni = ${cm}
      `),
      queryRows(`
        SELECT dam_id, name, purpose, risk_category_cri, potential_damage_dpa,
               has_public_breach_polygon, source_agency, lon, lat
        FROM read_parquet('dams_br.parquet')
        WHERE code_muni = ${cm}
      `),
      queryRows(`
        SELECT polygon_id, source_id, source_agency, survey_date,
               hazard_category, cobrade_code, risk_tier, sector_locality,
               surveyed_people_exposed, censo2022_est_pop_exposed,
               censo2022_est_dom_exposed, recommended_interventions, geom_json
        FROM read_parquet('hazards_mapped_br.parquet')
        WHERE code_muni = ${cm}
      `),
    ]);

    const caveat = buildCoverageCaveat(m);
    /** @type {AtlasCityProfile} */
    const profile = {
      code_muni: Number(m.code_muni),
      name_muni: String(m.name_muni || ""),
      uf: String(m.uf || ""),
      is_pilot: Boolean(m.is_pilot),
      has_sgb_mapping: Boolean(m.has_sgb_mapping),
      has_bater_mapping: Boolean(m.has_bater_mapping),
      censo_2022_population: Number(m.censo_2022_population || 0),
      censo_2022_households: Number(m.censo_2022_households || 0),
      centroid_lat: Number(m.centroid_lat || 0),
      centroid_lon: Number(m.centroid_lon || 0),
      coverage_caveat: caveat,
      hazard_polygon_count: Number(m.hazard_polygon_count || hazRows.length),
      estimated_population_in_high_risk: Number(m.est_pop_high_risk || 0),
      estimated_households_in_high_risk: Number(m.est_dom_high_risk || 0),
      critical_facilities_inside_risk: Number(m.critical_facilities_inside_risk || 0),
      dams_registered_in_muni_or_25km: Number(m.dams_count || damRows.length),
      s2id_total_records: Number(m.s2id_total_records || 0),
      s2id_federal_recognitions: Number(m.s2id_federal_recognitions || 0),
      s2id_recent_events_since_2020: Number(m.s2id_recent_events_since_2020 || 0),
      dou_recognitions_current_year: Number(m.dou_recognitions_current_year || 0),
      climate_projections: buildClimateSummary(m),
      coverage_source: m.has_uf_pack ? "uf_pack" : m.is_pilot ? "pilot_pack" : "municipal_only",
    };

    /** @type {AtlasFacility[]} */
    const parsedFacs = facRows.map((f) => ({
      facility_id: String(f.facility_id ?? ""),
      facility_type: String(f.facility_type ?? ""),
      name: String(f.name ?? ""),
      lon: Number(f.lon),
      lat: Number(f.lat),
      intersecting_hazard_categories: f.hazard_categories_csv
        ? String(f.hazard_categories_csv).split(",").filter(Boolean)
        : [],
      highest_risk_tier: asOptStr(f.highest_risk_tier),
      in_high_risk_polygon: Boolean(f.in_high_risk_polygon),
      distance_to_nearest_r3_r4_m: Number(f.distance_to_nearest_r3_r4_m || 0),
    }));

    const insideFacs = parsedFacs.filter((f) => f.in_high_risk_polygon);
    const bufFacs = parsedFacs
      .filter((f) => !f.in_high_risk_polygon && f.distance_to_nearest_r3_r4_m <= 250.0)
      .sort((a, b) => a.distance_to_nearest_r3_r4_m - b.distance_to_nearest_r3_r4_m);

    /** @type {AtlasCityExposure} */
    const exposure = {
      code_muni: profile.code_muni,
      name_muni: profile.name_muni,
      uf: profile.uf,
      censo_2022_total_population: profile.censo_2022_population,
      estimated_population_in_high_risk_polygons: Number(m.est_pop_high_risk || 0),
      facilities_inside_risk_areas: insideFacs,
      facilities_within_250m_buffer: bufFacs,
    };

    /** @type {AtlasCityHistory} */
    const history = {
      code_muni: profile.code_muni,
      name_muni: profile.name_muni,
      uf: profile.uf,
      total_matching_records: Number(m.s2id_total_records || s2idRows.length),
      federal_recognitions_count: Number(m.s2id_federal_recognitions || 0),
      records: /** @type {AtlasDisasterRecord[]} */ (s2idRows),
    };

    /** @type {AtlasGeoJsonFeatureCollection<AtlasHazardProperties>} */
    const hazards_geojson = {
      type: "FeatureCollection",
      features: hazRows
        .filter((h) => Boolean(h.geom_json))
        .map((h) => ({
          type: "Feature",
          geometry: /** @type {AtlasGeoJsonGeometry} */ (JSON.parse(String(h.geom_json))),
          properties: {
            polygon_id: String(h.polygon_id ?? ""),
            source_id: String(h.source_id ?? ""),
            source_agency: String(h.source_agency ?? ""),
            survey_date: asOptStr(h.survey_date),
            hazard_category: String(h.hazard_category ?? ""),
            cobrade_code: String(h.cobrade_code ?? ""),
            risk_tier: String(h.risk_tier ?? ""),
            sector_locality: asOptStr(h.sector_locality),
            surveyed_people_exposed: asOptNum(h.surveyed_people_exposed),
            censo2022_est_pop_exposed: asOptNum(h.censo2022_est_pop_exposed),
            censo2022_est_dom_exposed: asOptNum(h.censo2022_est_dom_exposed),
            recommended_interventions: asOptStr(h.recommended_interventions),
          },
        })),
    };

    /** @type {AtlasGeoJsonFeatureCollection<Record<string, unknown>>} */
    const facilities_geojson = {
      type: "FeatureCollection",
      features: parsedFacs.map((f) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [f.lon, f.lat] },
        properties: {
          facility_id: f.facility_id,
          facility_type: f.facility_type,
          name: f.name,
          intersecting_hazard_categories: f.intersecting_hazard_categories,
          highest_risk_tier: f.highest_risk_tier,
          in_high_risk_polygon: f.in_high_risk_polygon,
          distance_to_nearest_r3_r4_m: f.distance_to_nearest_r3_r4_m,
        },
      })),
    };

    /** @type {AtlasGeoJsonFeatureCollection<Record<string, unknown>>} */
    const dams_geojson = {
      type: "FeatureCollection",
      features: damRows.map((d) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [Number(d.lon), Number(d.lat)] },
        properties: {
          dam_id: d.dam_id,
          name: d.name,
          purpose: d.purpose,
          risk_category_cri: d.risk_category_cri,
          potential_damage_dpa: d.potential_damage_dpa,
          has_public_breach_polygon: Boolean(d.has_public_breach_polygon),
          source_agency: d.source_agency,
        },
      })),
    };

    return {
      profile,
      exposure,
      history,
      hazards_geojson,
      facilities_geojson,
      dams_geojson,
      cep_index: {},
    };
  }

  /**
   * @param {string} cep8
   * @returns {Promise<AtlasCepHit | null>}
   */
  async function resolveCep(cep8) {
    const clean = String(cep8 || "").replace(/\D/g, "").padStart(8, "0");
    if (!/^\d{8}$/.test(clean)) return null;
    const rows = await queryRows(`
      SELECT cep, code_muni, name_muni, uf, lon, lat,
             spread_radius_m, address_count, is_general_cep
      FROM read_parquet('cep_centroids_br.parquet')
      WHERE cep = ${sqlStr(clean)}
      LIMIT 1
    `);
    return rows.length
      ? /** @type {AtlasCepHit} */ (/** @type {unknown} */ (rows[0]))
      : null;
  }

  /**
   * @param {number} lon1
   * @param {number} lat1
   * @param {number} lon2
   * @param {number} lat2
   * @returns {number}
   */
  function haversineMeters(lon1, lat1, lon2, lat2) {
    const R = 6371000.0;
    const rad = Math.PI / 180.0;
    const dLat = (lat2 - lat1) * rad;
    const dLon = (lon2 - lon1) * rad;
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  /**
   * @param {number} lon
   * @param {number} lat
   * @param {AtlasCepMeta | null} [cepMeta=null]
   * @param {AtlasLiveBundle | null} [liveBundle=null]
   * @param {number | null} [simRainMm=null]
   * @returns {Promise<AtlasPointReport>}
   */
  async function inspectPoint(lon, lat, cepMeta = null, liveBundle = null, simRainMm = null) {
    const x = Number(lon);
    const y = Number(lat);
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      throw new Error(`Coordenadas inválidas: ${lat}, ${lon}`);
    }

    let munis = await queryRows(`
      SELECT code_muni, name_muni, uf, is_pilot, has_uf_pack, centroid_lat, centroid_lon
      FROM read_parquet('muni_index_br.parquet')
      WHERE xmin <= ${x} AND xmax >= ${x} AND ymin <= ${y} AND ymax >= ${y}
      ORDER BY (POWER(centroid_lon - (${x}), 2) + POWER(centroid_lat - (${y}), 2)) ASC
      LIMIT 1
    `);
    if (!munis.length) {
      munis = await queryRows(`
        SELECT code_muni, name_muni, uf, is_pilot, has_uf_pack, centroid_lat, centroid_lon
        FROM read_parquet('muni_index_br.parquet')
        ORDER BY (POWER(centroid_lon - (${x}), 2) + POWER(centroid_lat - (${y}), 2)) ASC
        LIMIT 1
      `);
    }
    const muni = munis[0] || {
      code_muni: 0,
      name_muni: "Localidade",
      uf: "BR",
      is_pilot: false,
      has_uf_pack: false,
    };

    const cepRadiusM =
      cepMeta && !cepMeta.isGeneral ? Math.max(150, Number(cepMeta.spreadRadiusM || 150)) : 0;
    const padDeg = cepRadiusM > 0 ? cepRadiusM / 111320.0 + 0.001 : 0.0005;

    const polyRows = await queryRows(`
      SELECT polygon_id, code_muni, hazard_category, risk_tier,
             sector_locality, censo2022_est_pop_exposed,
             xmin, ymin, xmax, ymax, geom_json
      FROM read_parquet('hazards_mapped_br.parquet')
      WHERE xmin <= ${x + padDeg} AND xmax >= ${x - padDeg}
        AND ymin <= ${y + padDeg} AND ymax >= ${y - padDeg}
    `);

    /** @type {AtlasStructuralHazardHit[]} */
    const hits = [];
    for (const r of polyRows) {
      if (!r.geom_json) continue;
      const geom = /** @type {AtlasGeoJsonGeometry} */ (JSON.parse(String(r.geom_json)));
      const inside = typeof window.pointInFeature === "function"
        ? window.pointInFeature(x, y, geom)
        : false;
      /** @type {string | null} */
      let relation = null;
      let distM = 0;

      if (inside) {
        relation = "inside_polygon";
      } else if (cepRadiusM > 0) {
        const cx = Math.min(Math.max(x, Number(r.xmin)), Number(r.xmax));
        const cy = Math.min(Math.max(y, Number(r.ymin)), Number(r.ymax));
        distM = Math.round(haversineMeters(x, y, cx, cy));
        if (distM <= cepRadiusM) {
          relation = "within_cep_buffer";
        }
      }

      if (!relation) continue;
      const hazardCategory = String(r.hazard_category ?? "");
      const dyn =
        typeof window.classifyDynamicState === "function"
          ? window.classifyDynamicState(hazardCategory, liveBundle, simRainMm)
          : { state: "baseline_structural", reason: null };

      hits.push({
        polygon_id: String(r.polygon_id ?? ""),
        match_relation: relation,
        distance_m: distM,
        hazard_category: hazardCategory,
        risk_tier: String(r.risk_tier ?? ""),
        dynamic_state: dyn.state,
        activation_reason: dyn.reason,
        sector_locality: asOptStr(r.sector_locality),
        censo2022_est_pop_exposed: asOptNum(r.censo2022_est_pop_exposed),
      });
    }

    /** @type {Record<string, number>} */
    const tierOrder = {
      R4_very_high: 0,
      zas_self_rescue: 1,
      R3_high: 2,
      zss_secondary: 3,
      river_corridor: 4,
    };
    hits.sort((a, b) => (tierOrder[a.risk_tier] ?? 9) - (tierOrder[b.risk_tier] ?? 9));

    const inHigh = hits.some((h) =>
      ["R4_very_high", "R3_high", "zas_self_rescue", "zss_secondary"].includes(h.risk_tier)
    );
    const precision = cepMeta
      ? cepMeta.isGeneral
        ? "general_municipality_cep"
        : "cep_centroid"
      : "exact_coordinates";
    const caveat = cepMeta?.isGeneral
      ? "CEP geral municipal: não permite afirmar interseção em escala de rua/encosta."
      : buildCoverageCaveat(muni);

    return {
      resolved_location: {
        lat: y,
        lon: x,
        precision,
        code_muni: Number(muni.code_muni),
        name_muni: String(muni.name_muni || ""),
        uf: String(muni.uf || ""),
      },
      in_mapped_high_risk_area: inHigh,
      highest_structural_risk: hits[0]?.risk_tier || null,
      coverage_caveat: caveat,
      structural_hazards: hits,
    };
  }

  window.AtlasDuckDB = {
    ensureDb,
    searchMunicipalities,
    getCityBundle,
    resolveCep,
    inspectPoint,
  };
})();
