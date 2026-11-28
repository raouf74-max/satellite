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
  bindGeoMap();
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
  drawGeoMap();
  drawSatellite();
  if (state.detections) renderTable();
}

/* ------------------------------------------------------------------ */
/* Zone GPS : carte du monde interactive                               */
/* ------------------------------------------------------------------ */

/* Contours tres simplifies des continents [lon, lat] (schema indicatif) */
const WORLD = [
  // Afrique
  [[-17,15],[-10,31],[0,36],[10,37],[20,33],[32,31],[35,27],[43,12],[51,12],[43,0],[40,-5],[35,-20],[30,-28],[20,-35],[16,-29],[12,-18],[9,-1],[8,4],[-8,5],[-17,15]],
  // Europe + Asie
  [[-10,36],[0,44],[10,45],[20,40],[25,40],[30,45],[40,47],[50,45],[52,38],[48,30],[57,25],[67,24],[70,20],[77,8],[80,13],[88,21],[92,17],[98,8],[100,3],[103,1],[105,10],[109,13],[110,20],[117,23],[122,30],[122,37],[127,40],[130,43],[135,48],[141,53],[143,59],[155,60],[162,58],[170,60],[180,64],[180,70],[165,70],[150,71],[135,74],[110,76],[90,76],[75,73],[68,69],[58,70],[45,68],[35,66],[30,70],[25,71],[15,68],[10,63],[5,58],[0,51],[-5,50],[-10,43],[-10,36]],
  // Amerique du Nord
  [[-168,66],[-160,58],[-150,59],[-140,60],[-130,54],[-125,49],[-122,37],[-114,29],[-105,20],[-97,16],[-90,15],[-83,9],[-77,8],[-81,25],[-76,35],[-70,42],[-60,47],[-55,52],[-65,60],[-80,62],[-95,68],[-120,70],[-140,70],[-160,65],[-168,66]],
  // Groenland
  [[-45,60],[-25,70],[-20,76],[-35,82],[-55,80],[-55,68],[-45,60]],
  // Amerique du Sud
  [[-77,8],[-70,12],[-60,10],[-50,0],[-44,-2],[-35,-6],[-40,-20],[-48,-28],[-58,-34],[-65,-45],[-70,-54],[-74,-50],[-71,-38],[-70,-18],[-80,-5],[-77,8]],
  // Australie
  [[114,-22],[122,-18],[130,-12],[137,-12],[142,-11],[146,-18],[150,-25],[153,-30],[150,-37],[140,-38],[130,-32],[118,-35],[114,-22]],
  // Antarctique (bande)
  [[-180,-71],[-120,-73],[-60,-70],[0,-70],[60,-68],[120,-67],[180,-71],[180,-85],[-180,-85],[-180,-71]],
];

function bindGeoMap() {
  const canvas = $("geo_map");
  canvas.addEventListener("click", (e) => {
    const rect = canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    const geo = pxToGeo(canvas, px, py);
    if (!geo) return;
    $("lat").value = geo.lat.toFixed(4);
    $("lon").value = geo.lon.toFixed(4);
    drawGeoMap();
  });
  ["lat", "lon"].forEach((id) =>
    $(id).addEventListener("input", drawGeoMap));
}

function pxToGeo(canvas, px, py) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  return {
    lon: (px / w) * 360 - 180,
    lat: 90 - (py / h) * 180,
  };
}

function geoToPx(canvas, lat, lon) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  return {
    x: ((lon + 180) / 360) * w,
    y: ((90 - lat) / 180) * h,
  };
}

function drawGeoMap() {
  const canvas = $("geo_map");
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth || 268, H = canvas.clientHeight || 170;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0a1a2f";
  ctx.fillRect(0, 0, W, H);

  // continents
  ctx.fillStyle = "#1d3a2f";
  ctx.strokeStyle = "#2e5a48";
  ctx.lineWidth = 1;
  for (const poly of WORLD) {
    ctx.beginPath();
    poly.forEach(([lon, lat], idx) => {
      const p = geoToPx(canvas, lat, lon);
      if (idx === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    });
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }

  // graticule
  ctx.strokeStyle = "rgba(125,140,163,0.25)";
  ctx.lineWidth = 0.5;
  for (let latStep = -60; latStep <= 60; latStep += 30) {
    const p = geoToPx(canvas, latStep, 0);
    ctx.beginPath(); ctx.moveTo(0, p.y); ctx.lineTo(W, p.y); ctx.stroke();
  }
  for (let lonStep = -150; lonStep <= 150; lonStep += 30) {
    const p = geoToPx(canvas, 0, lonStep);
    ctx.beginPath(); ctx.moveTo(p.x, 0); ctx.lineTo(p.x, H); ctx.stroke();
  }

  // marqueur du point selectionne
  const lat = parseFloat($("lat").value) || 0;
  const lon = parseFloat($("lon").value) || 0;
  const p = geoToPx(canvas, lat, lon);
  ctx.strokeStyle = "#38bdf8";
  ctx.fillStyle = "rgba(56,189,248,0.35)";
  ctx.lineWidth = 2;
  ctx.beginPath(); ctx.arc(p.x, p.y, 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  // rayon approximatif (cercle projetee)
  const radiusKm = parseFloat($("radius_km").value) || 10;
  const rDeg = radiusKm / 111.32;
  const rp = geoToPx(canvas, lat + rDeg, lon);
  ctx.beginPath();
  ctx.ellipse(p.x, p.y, Math.abs(rp.y - p.y), Math.abs(rp.y - p.y), 0, 0, Math.PI * 2);
  ctx.strokeStyle = "rgba(56,189,248,0.5)";
  ctx.stroke();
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
    setStatus("Couches satellite acquises (" + sat.geo.lat + "°, " +
      sat.geo.lon + "°, r=" + sat.geo.radius_km + " km)");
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
