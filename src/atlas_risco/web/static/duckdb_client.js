/* Client-side DuckDB-Wasm browser query engine for nationwide Zero-PII lookups (WBS 10.3). */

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

  let _initPromise = null;
  let _dbInstance = null;

  function normAscii(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toUpperCase()
      .replace(/[^A-Z0-9\s/-]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function sqlStr(val) {
    return "'" + String(val ?? "").replaceAll("'", "''") + "'";
  }

  function sanitizePlain(obj) {
    const out = {};
    for (const [k, v] of Object.entries(obj)) {
      out[k] = typeof v === "bigint" ? Number(v) : v;
    }
    return out;
  }

  async function ensureDb(baseDataUrl = "./data") {
    if (_dbInstance) return _dbInstance;
    if (_initPromise) return _initPromise;

    _initPromise = (async () => {
      const duckdb = await import(DUCKDB_ESM);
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

  async function queryRows(sql, baseDataUrl = "./data") {
    const db = await ensureDb(baseDataUrl);
    const conn = await db.connect();
    try {
      const result = await conn.query(sql);
      const rows = [];
      for (let i = 0; i < result.numRows; i++) {
        rows.push(sanitizePlain(result.get(i).toJSON()));
      }
      return rows;
    } finally {
      await conn.close();
    }
  }

  function buildHazardProj(id, name, pScore, pClass, y30o, y30p, y50o, y50oc, y50p, y50pc) {
    if (pScore == null && y30o == null && y30p == null && y50o == null && y50p == null) {
      return null;
    }
    let delta = null;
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
      present_score: pScore != null ? Number(pScore) : null,
      present_class: pClass || null,
      y2030_optimistic: y30o != null ? Number(y30o) : null,
      y2030_pessimistic: y30p != null ? Number(y30p) : null,
      y2050_optimistic: y50o != null ? Number(y50o) : null,
      y2050_optimistic_class: y50oc || null,
      y2050_pessimistic: y50p != null ? Number(y50p) : null,
      y2050_pessimistic_class: y50pc || null,
      delta_2050_pessimistic: delta,
      trend_2050: trend,
    };
  }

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

  function buildCoverageCaveat(m) {
    if (m.is_pilot) {
      return "Município piloto com cobertura vetorial completa (SGB R3/R4, BATER, ANA, ANM, Censo 2022, infraestruturas críticas e CEPs).";
    }
    if (m.has_uf_pack) {
      return `Município coberto pelo pacote estadual GeoParquet de ${m.uf} (SGB, BATER, ANA, ANM, Censo 2022, escolas/UBS e CEPs via DuckDB-Wasm).`;
    }
    return "Cobertura municipal apenas (S2iD + AdaptaBrasil 2030/2050 + alertas ativos). Ausência de polígono R3/R4 não garante ausência de risco local.";
  }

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

    return await queryRows(`
      SELECT code_muni, name_muni, uf, centroid_lat, centroid_lon,
             is_pilot, has_uf_pack, has_sgb_mapping, has_bater_mapping
      FROM (
        SELECT *, ${rankSql} AS match_rank
        FROM read_parquet('muni_index_br.parquet')
        WHERE ${whereSql}
      ) t
      ORDER BY match_rank ASC, has_uf_pack DESC, censo_2022_population DESC, name_norm ASC
      LIMIT ${cap}
    `);
  }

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
    const profile = {
      code_muni: m.code_muni,
      name_muni: m.name_muni,
      uf: m.uf,
      is_pilot: Boolean(m.is_pilot),
      has_sgb_mapping: Boolean(m.has_sgb_mapping),
      has_bater_mapping: Boolean(m.has_bater_mapping),
      censo_2022_population: m.censo_2022_population || 0,
      censo_2022_households: m.censo_2022_households || 0,
      centroid_lat: m.centroid_lat,
      centroid_lon: m.centroid_lon,
      coverage_caveat: caveat,
      hazard_polygon_count: m.hazard_polygon_count || hazRows.length,
      estimated_population_in_high_risk: m.est_pop_high_risk || 0,
      estimated_households_in_high_risk: m.est_dom_high_risk || 0,
      critical_facilities_inside_risk: m.critical_facilities_inside_risk || 0,
      dams_registered_in_muni_or_25km: m.dams_count || damRows.length,
      s2id_total_records: m.s2id_total_records || 0,
      s2id_federal_recognitions: m.s2id_federal_recognitions || 0,
      s2id_recent_events_since_2020: m.s2id_recent_events_since_2020 || 0,
      dou_recognitions_current_year: m.dou_recognitions_current_year || 0,
      climate_projections: buildClimateSummary(m),
      coverage_source: m.has_uf_pack ? "uf_pack" : m.is_pilot ? "pilot_pack" : "municipal_only",
    };

    const parsedFacs = facRows.map((f) => ({
      facility_id: f.facility_id,
      facility_type: f.facility_type,
      name: f.name,
      lon: Number(f.lon),
      lat: Number(f.lat),
      intersecting_hazard_categories: f.hazard_categories_csv
        ? String(f.hazard_categories_csv).split(",").filter(Boolean)
        : [],
      highest_risk_tier: f.highest_risk_tier || null,
      in_high_risk_polygon: Boolean(f.in_high_risk_polygon),
      distance_to_nearest_r3_r4_m: Number(f.distance_to_nearest_r3_r4_m || 0),
    }));

    const insideFacs = parsedFacs.filter((f) => f.in_high_risk_polygon);
    const bufFacs = parsedFacs
      .filter((f) => !f.in_high_risk_polygon && f.distance_to_nearest_r3_r4_m <= 250.0)
      .sort((a, b) => a.distance_to_nearest_r3_r4_m - b.distance_to_nearest_r3_r4_m);

    const exposure = {
      code_muni: m.code_muni,
      name_muni: m.name_muni,
      uf: m.uf,
      censo_2022_total_population: m.censo_2022_population || 0,
      estimated_population_in_high_risk_polygons: m.est_pop_high_risk || 0,
      facilities_inside_risk_areas: insideFacs,
      facilities_within_250m_buffer: bufFacs,
    };

    const history = {
      code_muni: m.code_muni,
      name_muni: m.name_muni,
      uf: m.uf,
      total_matching_records: m.s2id_total_records || s2idRows.length,
      federal_recognitions_count: m.s2id_federal_recognitions || 0,
      records: s2idRows,
    };

    const hazards_geojson = {
      type: "FeatureCollection",
      features: hazRows
        .filter((h) => Boolean(h.geom_json))
        .map((h) => ({
          type: "Feature",
          geometry: JSON.parse(h.geom_json),
          properties: {
            polygon_id: h.polygon_id,
            source_id: h.source_id,
            source_agency: h.source_agency,
            survey_date: h.survey_date,
            hazard_category: h.hazard_category,
            cobrade_code: h.cobrade_code,
            risk_tier: h.risk_tier,
            sector_locality: h.sector_locality,
            surveyed_people_exposed: h.surveyed_people_exposed,
            censo2022_est_pop_exposed: h.censo2022_est_pop_exposed,
            censo2022_est_dom_exposed: h.censo2022_est_dom_exposed,
            recommended_interventions: h.recommended_interventions,
          },
        })),
    };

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
    return rows.length ? rows[0] : null;
  }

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

    const hits = [];
    for (const r of polyRows) {
      if (!r.geom_json) continue;
      const geom = JSON.parse(r.geom_json);
      const inside = typeof window.pointInFeature === "function"
        ? window.pointInFeature(x, y, geom)
        : false;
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
      const dyn =
        typeof window.classifyDynamicState === "function"
          ? window.classifyDynamicState(r.hazard_category, liveBundle, simRainMm)
          : { state: "baseline_structural", reason: null };

      hits.push({
        polygon_id: r.polygon_id,
        match_relation: relation,
        distance_m: distM,
        hazard_category: r.hazard_category,
        risk_tier: r.risk_tier,
        dynamic_state: dyn.state,
        activation_reason: dyn.reason,
        sector_locality: r.sector_locality,
        censo2022_est_pop_exposed: r.censo2022_est_pop_exposed,
      });
    }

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
        code_muni: muni.code_muni,
        name_muni: muni.name_muni,
        uf: muni.uf,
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
