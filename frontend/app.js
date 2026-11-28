/* GeoDetect — tableau de bord interactif */
"use strict";

const state = {
  survey: null,       // payload complet de la prospection
  detections: null,   // {gpr, magnetic, fused}
  summary: null,
  detectionSeconds: null,
  satellite: null,    // acquisition satellite {id, geo, layers...}
  fusion: null,       // resultat de fusion {detections, zones, summary}
  satLayer: "composite",
};

const $ = (id) => document.getElementById(id);
const statusEl = $("status");

function setStatus(txt, busy = false) {
  statusEl.textContent = txt;
  statusEl.classList.toggle("busy", busy);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).error || msg; } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

/* ------------------------------------------------------------------ */
/* Initialisation des controles                                        */
/* ------------------------------------------------------------------ */

async function init() {
  const cfg = await api("/api/config");
  const soilSel = $("soil");
  for (const [key, label] of Object.entries(cfg.soil_types)) {
    const opt = document.createElement("option");
    opt.value = key;
    opt.textContent = label;
    if (key === cfg.defaults.soil) opt.selected = true;
    soilSel.appendChild(opt);
  }
  bindRanges();
  bindTabs();
  bindActions();
}

function bindRanges() {
  $("void_ratio").addEventListener("input", (e) => {
    $("void_ratio_val").textContent = e.target.value + "%";
  });
  $("noise_level").addEventListener("input", (e) => {
    $("noise_val").textContent = e.target.value + "%";
  });
  $("detection_threshold").addEventListener("input", (e) => {
    $("thresh_val").textContent = (e.target.value / 100).toFixed(2);
  });
  ["show_truth", "show_dets"].forEach((id) =>
    $(id).addEventListener("change", redrawAll));
  window.addEventListener("resize", redrawAll);
}

function bindTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      $("view-" + btn.dataset.view).classList.add("active");
      redrawAll();
    });
  });
  document.querySelectorAll(".layer-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".layer-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.satLayer = btn.dataset.layer;
      drawSatellite();
    });
  });
}

function bindActions() {
  $("btn_survey").addEventListener("click", runSurvey);
  $("btn_detect").addEventListener("click", runDetect);
  $("btn_satellite").addEventListener("click", acquireSatellite);
  $("btn_fusion").addEventListener("click", runFusion);
  initLeaflet();
}

function collectParams() {
  return {
    soil: $("soil").value,
    width: parseFloat($("width").value),
    depth: parseFloat($("depth").value),
    site_length: parseFloat($("site_length").value),
    n_objects: parseInt($("n_objects").value, 10),
    void_ratio: parseInt($("void_ratio").value, 10) / 100,
    antenna_freq_mhz: parseInt($("antenna_freq_mhz").value, 10),
    noise_level: parseInt($("noise_level").value, 10) / 100,
    water_table: $("water_table").checked,
    detection_threshold: parseInt($("detection_threshold").value, 10) / 100,
    seed: parseInt($("seed").value, 10) || 42,
  };
}

/* ------------------------------------------------------------------ */
/* Prospection + detection                                             */
/* ------------------------------------------------------------------ */

async function runSurvey() {
  try {
    setStatus("Simulation en cours…", true);
    const params = collectParams();
    const survey = await api("/api/survey", {
      method: "POST",
      body: JSON.stringify(params),
    });
    state.survey = survey;
    state.detections = null;
    state.summary = null;
    $("btn_detect").disabled = false;
    $("btn_csv").classList.add("hidden");
    setStatus("Prospection #" + survey.id + " prête (" +
      survey.sim_seconds + " s)");
    redrawAll();
    showTab("gpr");
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

async function runDetect() {
  if (!state.survey) return;
  try {
    setStatus("Analyse / détection…", true);
    const out = await api(`/api/survey/${state.survey.id}/detect`, {
      method: "POST",
      body: JSON.stringify({
        detection_threshold: parseInt($("detection_threshold").value, 10) / 100,
      }),
    });
    state.detections = out.detections;
    state.summary = out.summary;
    state.detectionSeconds = out.detection_seconds;
    state.survey.detections = out.detections;
    if (state.satellite) $("btn_fusion").disabled = false;
    renderSummary();
    renderTable();
    $("btn_csv").href = `/api/survey/${state.survey.id}/report.csv`;
    $("btn_csv").classList.remove("hidden");
    setStatus(`${out.summary.total} cible(s) détectée(s) en ${out.detection_seconds} s`);
    redrawAll();
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

function showTab(name) {
  document.querySelectorAll(".tab").forEach((b) =>
    b.classList.toggle("active", b.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.remove("active"));
  $("view-" + name).classList.add("active");
}

/* ------------------------------------------------------------------ */
/* Rendu                                                               */
/* ------------------------------------------------------------------ */

function redrawAll() {
  drawGPR();
  drawMag();
  drawSatellite();
  if (state.detections) renderTable();
}

/* ------------------------------------------------------------------ */
/* ------------------------------------------------------------------ */
/* Zone GPS : carte satellite interactive (Leaflet + Esri World        */
/* Imagery / OpenStreetMap) + overlays geophysiques                    */
/* ------------------------------------------------------------------ */

const mapState = {
  ready: false,
  map: null,
  marker: null,
  circle: null,
  layerControl: null,
  baseLayers: {},
  overlays: {},          // key -> L.imageOverlay
  detectionsLayer: null,
  zonesLayer: null,
};

function initLeaflet() {
  if (typeof L === "undefined" || mapState.ready) return;
  const el = document.getElementById("leaflet_map");
  const map = L.map(el, { worldCopyJump: true }).setView(
    [parseFloat($("lat").value) || 45, parseFloat($("lon").value) || 2], 5);

  const esri = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 19,
      attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics" });
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" });
  esri.addTo(map);

  mapState.map = map;
  mapState.baseLayers = { "Satellite (Esri World Imagery)": esri,
                          "Plan (OpenStreetMap)": osm };

  mapState.marker = L.marker([45, 2], { draggable: true }).addTo(map);
  mapState.marker.on("dragend", () => {
    const p = mapState.marker.getLatLng();
    $("lat").value = p.lat.toFixed(4);
    $("lon").value = p.lng.toFixed(4);
    updateStudyCircle();
    refreshRealValues();
  });
  mapState.circle = L.circle([45, 2], {
    radius: (parseFloat($("radius_km").value) || 10) * 1000,
    color: "#38bdf8", weight: 2, fillColor: "#38bdf8", fillOpacity: 0.08,
  }).addTo(map);

  map.on("click", (e) => {
    $("lat").value = e.latlng.lat.toFixed(4);
    $("lon").value = e.latlng.lng.toFixed(4);
    updateStudyCircle();
    refreshRealValues();
  });

  mapState.detectionsLayer = L.layerGroup().addTo(map);
  mapState.zonesLayer = L.layerGroup().addTo(map);
  mapState.layerControl = L.control.layers(mapState.baseLayers, {
    "Détections locales": mapState.detectionsLayer,
    "Zones prometteuses": mapState.zonesLayer,
  }, { collapsed: false }).addTo(map);

  ["lat", "lon", "radius_km"].forEach((id) =>
    $(id).addEventListener("change", updateStudyCircle));

  mapState.ready = true;
}

function updateStudyCircle() {
  if (!mapState.ready) return;
  const lat = parseFloat($("lat").value) || 0;
  const lon = parseFloat($("lon").value) || 0;
  const rKm = Math.max(0.5, parseFloat($("radius_km").value) || 10);
  mapState.marker.setLatLng([lat, lon]);
  mapState.circle.setLatLng([lat, lon]).setRadius(rKm * 1000);
}

function getStudyBounds() {
  const lat = parseFloat($("lat").value) || 0;
  const lon = parseFloat($("lon").value) || 0;
  const rKm = Math.max(0.5, parseFloat($("radius_km").value) || 10);
  const dLat = rKm / 111.32;
  const dLon = rKm / (111.32 * Math.max(0.05, Math.cos(lat * Math.PI / 180)));
  return { lat, lon, rKm, bounds: [[lat - dLat, lon - dLon], [lat + dLat, lon + dLon]] };
}

/* Rendu d'une grille vers une image PNG (overlay transparent) */
function gridToDataUrl(grid, diverging) {
  const n = grid.length;
  const cv = document.createElement("canvas");
  cv.width = n; cv.height = n;
  const ctx = cv.getContext("2d");
  const img = ctx.createImageData(n, n);
  const flat = grid.flat();
  let vmin, vmax;
  if (diverging) {
    const amax = Math.max(...flat.map(Math.abs), 1e-9);
    vmin = -amax; vmax = amax;
  } else {
    vmin = Math.min(...flat); vmax = Math.max(...flat);
  }
  const span = vmax - vmin || 1;
  for (let j = 0; j < n; j++) {
    for (let i = 0; i < n; i++) {
      const val = (grid[j][i] - vmin) / span * 2 - 1;
      const [r, g, b] = satColor(val, diverging);
      const k = (j * n + i) * 4;
      img.data[k] = r; img.data[k + 1] = g; img.data[k + 2] = b;
      img.data[k + 3] = 140;   // transparence pour l'overlay
    }
  }
  ctx.putImageData(img, 0, 0);
  return cv.toDataURL();
}

/* Superpose les couches geophysiques et les detections sur la carte */
function refreshMapOverlays() {
  if (!mapState.ready || !state.satellite) return;
  const sat = state.satellite;

  for (const key of Object.keys(mapState.overlays)) {
    mapState.map.removeLayer(mapState.overlays[key]);
  }
  mapState.overlays = {};

  const b = sat.geo.bbox;
  const bounds = [[b.lat_max, b.lon_min], [b.lat_min, b.lon_max]];
  const overlayDefs = [];

  if (state.fusion) {
    overlayDefs.push(["composite", "Composite de promesse",
      state.fusion.promise_grid, false]);
  }
  const diverging = { magnetic: true, thermal: true, gravity: true };
  for (const key of ["multispectral", "thermal", "magnetic", "gravity"]) {
    const layer = sat.layers[key];
    overlayDefs.push([key, layer.label, layer.data, !!diverging[key]]);
  }

  const overlayMap = {};
  for (const [key, label, grid, div] of overlayDefs) {
    const url = gridToDataUrl(grid, div);
    const ov = L.imageOverlay(url, bounds, { opacity: 0.55 });
    mapState.overlays[key] = ov;
    overlayMap[label] = ov;
  }

  mapState.detectionsLayer.clearLayers();
  mapState.zonesLayer.clearLayers();
  if (state.fusion) {
    for (const d of state.fusion.detections) {
      const color = d.type === "metal" ? "#f87171" :
        d.type === "vide" ? "#fbbf24" : "#38bdf8";
      L.circleMarker([d.geo.lat, d.geo.lon], {
        radius: 7, color, weight: 2, fillOpacity: 0.25,
      }).bindTooltip(
        `${d.type_label || d.type} — z=${d.z_m} m` +
        (d.satellite_score != null ? ` — sat ${d.satellite_score}/100` : "")
      ).addTo(mapState.detectionsLayer);
    }
    for (const z of state.fusion.zones) {
      L.circleMarker([z.lat, z.lon], {
        radius: 11, color: "#4ade80", weight: 3, fillOpacity: 0.1,
      }).bindTooltip(`Zone #${z.rank} — ${z.promise_score}/100`)
        .addTo(mapState.zonesLayer);
    }
  }

  mapState.map.removeControl(mapState.layerControl);
  mapState.layerControl = L.control.layers(mapState.baseLayers, {
    ...overlayMap,
    "Détections locales": mapState.detectionsLayer,
    "Zones prometteuses": mapState.zonesLayer,
  }, { collapsed: false }).addTo(map);
}

/* ------------------------------------------------------------------ */
/* Valeurs mesurees reelles (Open-Meteo, NASA POWER, WMM-2025)         */
/* ------------------------------------------------------------------ */

async function refreshRealValues() {
  if (!mapState.ready) return;
  const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
  const radiusKm = parseFloat($("radius_km").value) || 10;
  try {
    const res = await api(`/api/real/all?lat=${lat}&lon=${lon}&radius_km=${radiusKm}`);
    renderRealValues(res.parts || {}, res.errors || {}, res.status);
  } catch (err) {
    renderRealValues({}, { erreur: err.message }, "indisponible");
  }
}

function renderRealValues(parts, errors, status) {
  const bodies = [$("real_values_body"), $("real_values_sat_body")];
  for (const body of bodies.filter(Boolean)) {
    let html = "";
    if (parts.geomag) {
      const g = parts.geomag;
      html += `<table>
        <tr><td class="k">Champ magnétique total F</td><td class="v">${g.total_intensity_nt} nT</td></tr>
        <tr><td class="k">Déclinaison D / Inclinaison I</td>
            <td class="v">${g.declination_deg}° / ${g.inclination_deg}°</td></tr>
        <tr><td class="k" colspan="2"><span class="src">${g.source}</span></td></tr>
      </table>`;
    } else if (errors.elevation || errors.thermal || status === "indisponible") {
      html += `<p class="src">Données indisponibles : ${Object.values(errors)[0] || "réseau"}</p>`;
    }
    if (parts.thermal) {
      const t = parts.thermal;
      html += `<table>
        <tr><td class="k">Température du sol (moy. ${t.period_days || "—"} j)</td>
            <td class="v">${t.mean_c} °C</td></tr>
        <tr><td class="k">Min / Max</td><td class="v">${t.min_c} / ${t.max_c} °C</td></tr>
        <tr><td class="k" colspan="2"><span class="src">${t.source}</span></td></tr>
      </table>`;
    }
    if (parts.elevation) {
      const e = parts.elevation;
      html += `<table>
        <tr><td class="k">Élévation réelle (min / moy / max)</td>
            <td class="v">${e.min_m} / ${e.mean_m} / ${e.max_m} m</td></tr>
        <tr><td class="k" colspan="2"><span class="src">${e.source}</span></td></tr>
      </table>`;
    }
    if (parts.bouguer) {
      const b = parts.bouguer;
      html += `<table>
        <tr><td class="k">Anomalie de Bouguer (moy. / min / max)</td>
            <td class="v">${b.mean_mgal} / ${b.min_mgal} / ${b.max_mgal} mGal</td></tr>
        <tr><td class="k" colspan="2"><span class="src">${b.method}</span></td></tr>
      </table>`;
    }
    if (!html) html = "<p class='src'>Aucune valeur pour l'instant.</p>";
    body.innerHTML = html;
    body.parentElement.classList.remove("hidden");
  }
}

/* ------------------------------------------------------------------ */
/* Acquisition satellite + fusion                                      */
/* ------------------------------------------------------------------ */

async function acquireSatellite() {
  try {
    setStatus("Acquisition des couches satellite…", true);
    const body = {
      lat: parseFloat($("lat").value),
      lon: parseFloat($("lon").value),
      radius_km: parseFloat($("radius_km").value),
    };
    const sat = await api("/api/satellite", {
      method: "POST", body: JSON.stringify(body),
    });
    state.satellite = sat;
    state.fusion = null;
    $("btn_fusion").disabled = !state.detections;
    setStatus("Couches acquises (" + sat.geo.lat + "°, " + sat.geo.lon +
      "°) — source : " + (sat.source === "satellite+reel" ?
      "simulation + données réelles" : "simulation"));
    renderRealValues(sat.real_parts || {},
      (sat.real && sat.real.details) || {}, sat.real ? sat.real.status : "simulation");
    const realOn = sat.source === "satellite+reel";
    $("sat_hint").textContent = realOn
      ? "Gravimétrie = anomalie de Bouguer réelle (élévation Copernicus DEM) ; " +
        "thermique et magnétisme enrichis de mesures réelles (ERA5, WMM-2025)."
      : "Couches simulées (données réelles indisponibles pour cette zone).";
    updateStudyCircle();
    refreshMapOverlays();
    if (mapState.ready) mapState.map.fitBounds(getStudyBounds().bounds);
    showTab("sat");
    redrawAll();
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

async function runFusion() {
  if (!state.satellite || !state.detections) return;
  try {
    setStatus("Fusion multi-capteurs…", true);
    const out = await api(`/api/satellite/${state.satellite.id}/fusion`, {
      method: "POST",
      body: JSON.stringify({ survey_id: state.survey.id, top_zones: 5 }),
    });
    state.fusion = out;
    renderSatSummary();
    renderZones();
    renderTable();
    refreshMapOverlays();
    setStatus("Fusion : score global " + out.summary.global_score + "/100");
    drawSatellite();
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

function renderSatSummary() {
  const el = $("sat_summary");
  if (!state.fusion) { el.classList.add("hidden"); return; }
  const s = state.fusion.summary;
  const cls = s.global_score >= 70 ? "score-high" :
              s.global_score >= 45 ? "score-mid" : "score-low";
  el.classList.remove("hidden");
  el.innerHTML = `
    <div class="global-score">Score de corrélation global
      <span class="big ${cls}">${s.global_score}/100</span></div>
    <div class="row"><span>Coherence locale (detections × satellite)</span>
      <span>${s.local_coherence}/100</span></div>
    <div class="row"><span>Intensité des anomalies régionales</span>
      <span>${s.zone_strength}/100</span></div>
    <div class="row"><span>Detections corrélées / zones prometteuses</span>
      <span>${s.n_detections} / ${s.n_zones}</span></div>`;
}

function renderZones() {
  const el = $("zones_list");
  if (!state.fusion) { el.innerHTML = ""; return; }
  el.innerHTML = "<h2 style='font-size:14px;color:var(--accent);margin:6px 0'>Zones les plus prometteuses</h2>" +
    state.fusion.zones.map((z) => `
      <div class="zone-card">
        <span class="rank">${z.rank}</span>
        <span>${z.lat.toFixed(4)}°, ${z.lon.toFixed(4)}°</span>
        <span class="score">${z.promise_score}/100</span>
      </div>`).join("");
}

/* ------------------------------------------------------------------ */
/* Canvas satellite (couches + fusion)                                 */
/* ------------------------------------------------------------------ */

function satColor(val, diverging) {
  if (diverging) return magColor(val);
  // sequentiel : bleu fonce -> vert -> jaune -> rouge
  const a = Math.min(1, Math.max(0, val));
  if (a < 0.5) {
    const t = a / 0.5;
    return [Math.round(20 + 30 * t), Math.round(40 + 160 * t), Math.round(120 - 80 * t)];
  }
  const t = (a - 0.5) / 0.5;
  return [Math.round(50 + 205 * t), Math.round(200 - 40 * t), Math.round(40 - 10 * t)];
}

function drawSatellite() {
  const canvas = $("sat_canvas");
  const sat = state.satellite;
  if (!sat) {
    drawEmpty(canvas, "Acquérez les couches satellite (bouton 3)");
    return;
  }
  const n = sat.n;
  const diverging = state.satLayer === "magnetic" || state.satLayer === "thermal";

  // grille affichee : composite ou couche choisie
  let grid, label, unit;
  if (state.satLayer === "composite") {
    if (!state.fusion) {
      drawEmpty(canvas, "Cliquez sur \u00ab Fusionner multi-capteurs \u00bb (bouton 4) pour le composite");
      return;
    }
    grid = state.fusion.promise_grid;
    label = "Composite de promesse (fusion multi-capteurs)";
    unit = "score 0-1";
  } else {
    const layer = sat.layers[state.satLayer];
    grid = layer.data;
    label = layer.label;
    unit = layer.unit;
  }

  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b";
  ctx.fillRect(0, 0, W, H);

  const marginLeft = 46, marginBottom = 26;
  const plotW = W - marginLeft - 8;
  const plotH = H - marginBottom - 8;

  const flat = grid.flat();
  let vmin, vmax;
  if (diverging) {
    const amax = Math.max(...flat.map(Math.abs), 1e-9);
    vmin = -amax; vmax = amax;
  } else {
    vmin = Math.min(...flat); vmax = Math.max(...flat);
  }
  const span = vmax - vmin || 1;

  const cellW = plotW / n, cellH = plotH / n;
  for (let j = 0; j < n; j++) {
    for (let i = 0; i < n; i++) {
      const val = (grid[j][i] - vmin) / span * 2 - 1;
      const [r, g, b] = satColor(val, diverging);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(marginLeft + i * cellW, 8 + j * cellH,
        Math.ceil(cellW), Math.ceil(cellH));
    }
  }

  // axes lat/lon
  const bbox = sat.geo.bbox;
  ctx.fillStyle = "#7d8ca3";
  ctx.font = "10px system-ui";
  for (let k = 0; k <= 4; k++) {
    const lat = bbox.lat_max - (bbox.lat_max - bbox.lat_min) * k / 4;
    const y = 8 + (k / 4) * plotH;
    ctx.fillText(lat.toFixed(2) + "°", 4, y + 4);
    const lon = bbox.lon_min + (bbox.lon_max - bbox.lon_min) * k / 4;
    const x = marginLeft + (k / 4) * plotW;
    ctx.fillText(lon.toFixed(2) + "°", x - 12, H - 8);
  }

  // titre + unite
  ctx.fillStyle = "#d7e2f0";
  ctx.font = "12px system-ui";
  ctx.fillText(label + " — " + unit, marginLeft, H - 8);

  // zones prometteuses
  if (state.fusion) {
    ctx.lineWidth = 2;
    ctx.font = "bold 11px system-ui";
    for (const z of state.fusion.zones) {
      const px = marginLeft + ((z.lon - bbox.lon_min) /
        (bbox.lon_max - bbox.lon_min)) * plotW;
      const py = 8 + ((bbox.lat_max - z.lat) /
        (bbox.lat_max - bbox.lat_min)) * plotH;
      ctx.strokeStyle = "#4ade80";
      ctx.beginPath(); ctx.arc(px, py, 11, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = "#4ade80";
      ctx.fillText(String(z.rank), px - 3, py - 14);
    }
    // detections locales projettees
    for (const d of state.fusion.detections) {
      const px = marginLeft + ((d.geo.lon - bbox.lon_min) /
        (bbox.lon_max - bbox.lon_min)) * plotW;
      const py = 8 + ((bbox.lat_max - d.geo.lat) /
        (bbox.lat_max - bbox.lat_min)) * plotH;
      ctx.strokeStyle = d.type === "metal" ? "#f87171" :
        d.type === "vide" ? "#fbbf24" : "#38bdf8";
      ctx.beginPath(); ctx.arc(px, py, 5, 0, Math.PI * 2); ctx.stroke();
    }
    ctx.lineWidth = 1;
  }
}

function renderSummary() {
  const s = state.summary;
  const el = $("summary");
  el.classList.remove("hidden");
  el.innerHTML = `
    <div class="row"><span>Cibles détectées</span><span class="big">${s.total}</span></div>
    <div class="row"><span>Vides / cavités</span><span style="color:var(--void)">${s.voids}</span></div>
    <div class="row"><span>Corps métalliques</span><span style="color:var(--metal)">${s.metals}</span></div>`;
}

function renderTable() {
  const tbody = $("det_table").querySelector("tbody");
  tbody.innerHTML = "";
  const fusionByPos = new Map();
  if (state.fusion) {
    for (const d of state.fusion.detections) {
      fusionByPos.set(d.x_m + "|" + d.z_m, d);
    }
  }
  const fused = state.detections.fused || [];
  fused.forEach((d, i) => {
    const tr = document.createElement("tr");
    const cls = d.type === "vide" ? "void" : d.type === "metal" ? "metal" : "other";
    const confPct = Math.round(d.confidence * 100);
    const fd = fusionByPos.get(d.x_m + "|" + d.z_m);
    const satScore = fd && fd.satellite_score != null ? fd.satellite_score : null;
    tr.innerHTML = `
      <td>${i + 1}</td>
      <td><span class="badge ${cls}">${d.type_label || d.type}</span></td>
      <td>${d.x_m}</td>
      <td>${d.y_m ?? "—"}</td>
      <td>${d.z_m}</td>
      <td><span class="conf-bar"><span style="width:${confPct}%"></span></span>${confPct}%</td>
      <td>${(d.methods || []).join(" + ")}</td>
      <td>${satScore != null ? satScore + "/100" : "—"}</td>
      <td>${d.anomaly_nT ? d.anomaly_nT + " nT" : (d.amplitude ?? "—")}</td>`;
    tbody.appendChild(tr);
  });
}

/* ------------------------- Canvas GPR ------------------------------ */

function drawGPR() {
  const canvas = $("gpr_canvas");
  const survey = state.survey;
  if (!survey || !survey.gpr_data) {
    drawEmpty(canvas, "Lancez d'abord une prospection (bouton 1)");
    return;
  }
  const meta = survey.gpr_meta;
  const data = survey.gpr_data;
  const nTr = meta.n_traces, nS = meta.n_samples;
  const dt = meta.dt_ns, dx = meta.x_step;
  const model = survey.model;
  const v = model.v_m_ns;

  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b";
  ctx.fillRect(0, 0, W, H);

  const marginLeft = 46, marginBottom = 26;
  const plotW = W - marginLeft - 8;
  const plotH = H - marginBottom - 8;

  // amplitude max pour la normalisation couleur
  let amax = 1e-9;
  for (let t = 0; t < nTr; t += 4)
    for (let k = 0; k < nS; k += 4) {
      const a = Math.abs(data[t][k]);
      if (a > amax) amax = a;
    }

  // rendu par pixels (colonne = trace, ligne = temps) via ImageData
  const colW = plotW / nTr, rowH = plotH / nS;
  const img = ctx.createImageData(Math.max(1, Math.round(colW)), 1);
  for (let t = 0; t < nTr; t++) {
    const x0 = marginLeft + t * colW;
    const w = Math.max(1, Math.ceil(colW));
    for (let k = 0; k < nS; k++) {
      const y0 = 8 + (k / nS) * plotH;
      const h = Math.max(1, Math.ceil(rowH));
      const val = data[t][k] / amax;
      const [r, g, b] = gprColor(val);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(x0, y0, w, h);
    }
  }
  void img;

  // axe de profondeur (conversion t -> z)
  const maxDepth = (nS * dt * v) / 2;
  ctx.strokeStyle = "#3a4a63";
  ctx.fillStyle = "#7d8ca3";
  ctx.font = "11px system-ui";
  ctx.lineWidth = 1;
  for (let z = 0; z <= maxDepth; z += 0.5) {
    const k = (2 * z / v) / dt;
    const y = 8 + (k / nS) * plotH;
    ctx.beginPath();
    ctx.moveTo(marginLeft, y);
    ctx.lineTo(marginLeft + plotW, y);
    ctx.globalAlpha = 0.12;
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.fillText(z.toFixed(1) + " m", 6, y + 4);
  }
  // axe x
  const widthM = model.width;
  for (let x = 0; x <= widthM; x += 5) {
    const px = marginLeft + (x / widthM) * plotW;
    ctx.globalAlpha = 0.12;
    ctx.beginPath();
    ctx.moveTo(px, 8); ctx.lineTo(px, 8 + plotH); ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.fillText(x + " m", px - 8, H - 8);
  }

  // vérité terrain
  if ($("show_truth").checked) {
    ctx.strokeStyle = "rgba(74,222,128,0.75)";
    ctx.setLineDash([5, 4]);
    for (const obj of model.objects) {
      if (model.water_table_z === null && obj.z > maxDepth) continue;
      const y = 8 + ((2 * obj.z / v) / dt / nS) * plotH;
      const px = marginLeft + (obj.x / widthM) * plotW;
      ctx.beginPath();
      ctx.arc(px, y, Math.max(4, (obj.r / widthM) * plotW), 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  // detections GPR
  if ($("show_dets").checked && state.detections) {
    for (const d of state.detections.gpr) {
      const px = marginLeft + (d.x_m / widthM) * plotW;
      const y = 8 + ((2 * d.z_m / v) / dt / nS) * plotH;
      ctx.strokeStyle = d.type === "metal" ? "#f87171" :
        d.type === "vide" ? "#fbbf24" : "#38bdf8";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(px, y, 9, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      if (d.type === "metal") {
        ctx.moveTo(px - 4, y - 4); ctx.lineTo(px + 4, y + 4);
        ctx.moveTo(px + 4, y - 4); ctx.lineTo(px - 4, y + 4);
      } else {
        ctx.arc(px, y, 3.5, 0, Math.PI * 2);
      }
      ctx.stroke();
      ctx.lineWidth = 1;
    }
  }
}

function gprColor(val) {
  // bleu (negatif) -> noir -> rouge/blanc (positif), style radargramme
  const a = Math.min(1, Math.abs(val));
  if (val >= 0) {
    return [Math.round(40 + 215 * a), Math.round(10 + 160 * a * a), Math.round(20 + 60 * a)];
  }
  return [Math.round(10 + 40 * a), Math.round(20 + 120 * a * a), Math.round(90 + 165 * a)];
}

/* ------------------------- Canvas magnetique ----------------------- */

function drawMag() {
  const canvas = $("mag_canvas");
  const survey = state.survey;
  if (!survey || !survey.mag_data) {
    drawEmpty(canvas, "Lancez d'abord une prospection (bouton 1)");
    return;
  }
  const meta = survey.mag_meta;
  const data = survey.mag_data;
  const ny = data.length, nx = data[0].length;

  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b";
  ctx.fillRect(0, 0, W, H);

  const marginLeft = 46, marginBottom = 26;
  const plotW = W - marginLeft - 8;
  const plotH = H - marginBottom - 8;

  let amax = 1e-9;
  for (const row of data) for (const val of row) {
    const a = Math.abs(val);
    if (a > amax) amax = a;
  }

  const cellW = plotW / nx, cellH = plotH / ny;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const val = data[j][i] / amax;
      const [r, g, b] = magColor(val);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(marginLeft + i * cellW, 8 + j * cellH,
        Math.ceil(cellW), Math.ceil(cellH));
    }
  }

  // échelle de couleur
  const barX = W - 60, barY = 20, barH = plotH - 20, barW = 12;
  for (let y = 0; y < barH; y++) {
    const val = 1 - 2 * (y / barH);
    const [r, g, b] = magColor(val);
    ctx.fillStyle = `rgb(${r},${g},${b})`;
    ctx.fillRect(barX, barY + y, barW, 1.5);
  }
  ctx.fillStyle = "#7d8ca3";
  ctx.font = "10px system-ui";
  ctx.fillText("+" + Math.round(amax) + " nT", barX - 4, barY - 4);
  ctx.fillText("−" + Math.round(amax) + " nT", barX - 4, barY + barH + 12);

  // axes
  const widthM = survey.model.width;
  ctx.fillStyle = "#7d8ca3";
  for (let x = 0; x <= widthM; x += 5) {
    const px = marginLeft + (x / widthM) * plotW;
    ctx.fillText(x + " m", px - 8, H - 8);
  }
  for (let y = 0; y <= meta.site_length; y += 5) {
    const py = 8 + (y / meta.site_length) * plotH;
    ctx.fillText(y + " m", 6, py + 4);
  }
  // ligne du profil GPR
  const py = 8 + (meta.site_length ? 0.5 : 0.5) * plotH;
  ctx.strokeStyle = "rgba(56,189,248,0.6)";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(marginLeft, py); ctx.lineTo(marginLeft + plotW, py);
  ctx.stroke();
  ctx.setLineDash([]);

  // detections magnetiques + GPR projetees
  if ($("show_dets").checked && state.detections) {
    ctx.lineWidth = 2;
    for (const d of state.detections.magnetic) {
      const px = marginLeft + (d.x_m / widthM) * plotW;
      const pjy = 8 + (d.y_m / meta.site_length) * plotH;
      ctx.strokeStyle = "#f87171";
      ctx.beginPath();
      ctx.arc(px, pjy, 9, 0, Math.PI * 2);
      ctx.moveTo(px - 5, pjy - 5); ctx.lineTo(px + 5, pjy + 5);
      ctx.moveTo(px + 5, pjy - 5); ctx.lineTo(px - 5, pjy + 5);
      ctx.stroke();
    }
    // detections GPR (y = ligne de profil)
    for (const d of state.detections.gpr) {
      if (d.y_m !== null) continue;
      const px = marginLeft + (d.x_m / widthM) * plotW;
      const pjy = py;
      ctx.strokeStyle = d.type === "vide" ? "#fbbf24" : "rgba(56,189,248,0.9)";
      ctx.beginPath();
      ctx.arc(px, pjy, 6, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.lineWidth = 1;
  }
}

function magColor(val) {
  // bleu (negatif) -> noir -> rouge/jaune (positif)
  const a = Math.min(1, Math.abs(val));
  if (val >= 0) {
    return [Math.round(30 + 225 * a), Math.round(20 + 170 * a * a), Math.round(30 * (1 - a))];
  }
  return [Math.round(20 * (1 - a)), Math.round(30 + 90 * a), Math.round(120 + 135 * a)];
}

function drawEmpty(canvas, msg) {
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth || 600, H = canvas.clientHeight || 400;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b";
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = "#7d8ca3";
  ctx.font = "14px system-ui";
  ctx.textAlign = "center";
  ctx.fillText(msg, W / 2, H / 2);
  ctx.textAlign = "start";
}

init();
