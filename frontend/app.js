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
  profile: null,      // profil topographique reel de l'axe
  tomo: null,         // tomographie du sous-sol
  vip: null,          // analyse VIP InSAR avant/apres
  measure: { mode: null, points: [] },
  sr: null,           // resultat AI Super-Resolution 4x
  scanwin: null,      // fenetre optimale de scan orbital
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
  const modeSel = $("orb_mode");
  if (cfg.prospection_modes) {
    let idx = 0;
    for (const [key, label] of Object.entries(cfg.prospection_modes)) {
      idx += 1;
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = idx + ". " + label;
      if (key === "general") opt.selected = true;
      modeSel.appendChild(opt);
    }
  }
  const terrSel = $("orb_terrain");
  if (cfg.orbital_terrains) {
    for (const [key, label] of Object.entries(cfg.orbital_terrains)) {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = label;
      if (key === "sable_sec") opt.selected = true;
      terrSel.appendChild(opt);
    }
  }
  const bandSel = $("orb_band");
  if (cfg.sar_bands) {
    for (const [key, label] of Object.entries(cfg.sar_bands)) {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = label;
      bandSel.appendChild(opt);
    }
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
      showTab(btn.dataset.view);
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
  bindConverter();
  bindMeasureTools();
  bindSpectralFilter();
  bindTomography();
  bindVip();
  bindSentinel();
  bind3D();
  bindCommander();
  initLeaflet();
}

/* ------------------------------------------------------------------ */
/* Convertisseur de coordonnees (decimal / DMS / UTM)                  */
/* ------------------------------------------------------------------ */

function bindConverter() {
  $("btn_convert").addEventListener("click", async () => {
    const text = $("coord_input").value.trim();
    if (!text) return;
    try {
      const out = await api("/api/geo/convert", {
        method: "POST", body: JSON.stringify({ text }),
      });
      setSite(out.lat, out.lon, { zoom: 15 });
      $("coord_out").innerHTML =
        `<b>Decimal</b> ${out.decimal} &nbsp; <b>DMS</b> ${out.dms}<br>` +
        `<b>UTM</b> ${out.utm.label} (bande ${out.utm.band}) — ` +
        `détecté : ${out.source_format}`;
      setStatus("Coordonnées converties et carte centrée");
    } catch (err) {
      $("coord_out").textContent = "❌ " + err.message;
    }
  });
  $("coord_input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("btn_convert").click();
  });
  // affichage live des formats du point courant
  const showCurrent = async () => {
    const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
    if (isNaN(lat) || isNaN(lon)) return;
    try {
      const out = await api("/api/geo/convert", {
        method: "POST", body: JSON.stringify({ text: `${lat}, ${lon}` }),
      });
      const el = $("coord_out");
      if (!el.dataset.locked) {
        el.innerHTML = `Point courant — <b>DMS</b> ${out.dms} &nbsp; ` +
          `<b>UTM</b> ${out.utm.label}`;
      }
    } catch (_) {}
  };
  ["lat", "lon"].forEach((id) => $(id).addEventListener("change", showCurrent));
  showCurrent();
}

/* ------------------------------------------------------------------ */
/* Outils de mesure : axe de prospection + surface + profil            */
/* ------------------------------------------------------------------ */

function haversineM(lat1, lon1, lat2, lon2) {
  const R = 6371000, rad = Math.PI / 180;
  const a = Math.sin((lat2 - lat1) * rad / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin((lon2 - lon1) * rad / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

function polygonAreaM2(points) {
  // projection locale equirectangulaire autour du premier point
  if (points.length < 3) return 0;
  const lat0 = points[0].lat, rad = Math.PI / 180;
  const xy = points.map((p) => [
    (p.lon - lat0 * 0) * 111320 * Math.cos(lat0 * rad),
    (p.lat - lat0) * 111320,
  ]);
  let area = 0;
  for (let i = 0; i < xy.length; i++) {
    const [x1, y1] = xy[i], [x2, y2] = xy[(i + 1) % xy.length];
    area += x1 * y2 - x2 * y1;
  }
  return Math.abs(area) / 2;
}

function bindMeasureTools() {
  const setMode = (mode) => {
    state.measure.mode = state.measure.mode === mode ? null : mode;
    state.measure.points = [];
    $("btn_tool_axis").classList.toggle("active", state.measure.mode === "axis");
    $("btn_tool_area").classList.toggle("active", state.measure.mode === "area");
    if (!state.measure.mode) {
      $("measure_info").classList.add("hidden");
    } else {
      $("measure_info").classList.remove("hidden");
      $("measure_info").textContent = state.measure.mode === "axis"
        ? "Axe : cliquez le point de départ puis le point d'arrivée sur la carte."
        : "Surface : cliquez au moins 3 sommets, fermez avec le bouton ✕.";
    }
  };
  $("btn_tool_axis").addEventListener("click", () => setMode("axis"));
  $("btn_tool_area").addEventListener("click", () => setMode("area"));
  $("btn_tool_clear").addEventListener("click", () => {
    state.measure.mode = null;
    state.measure.points = [];
    $("btn_tool_axis").classList.remove("active");
    $("btn_tool_area").classList.remove("active");
    $("measure_info").classList.add("hidden");
    if (mapState.measureLayer) mapState.measureLayer.clearLayers();
    state.profile = null;
    drawTopo();
  });
}

function addMeasurePoint(latlng) {
  const pts = state.measure.points;
  pts.push({ lat: latlng.lat, lon: latlng.lng });
  if (mapState.measureLayer) mapState.measureLayer.clearLayers();

  let lineCoords = pts.map((p) => [p.lat, p.lon]);
  let closed = false;
  if (state.measure.mode === "area" && pts.length >= 3) closed = true;
  if (closed) {
    L.polygon(lineCoords, {
      color: "#f59e0b", weight: 2, fillColor: "#f59e0b", fillOpacity: 0.12,
    }).addTo(mapState.measureLayer);
  } else if (lineCoords.length >= 2) {
    L.polyline(lineCoords, { color: "#f59e0b", weight: 3, dashArray: "6 4" })
      .addTo(mapState.measureLayer);
  }
  for (const p of pts) {
    L.circleMarker([p.lat, p.lon], {
      radius: 5, color: "#f59e0b", fillOpacity: 0.9,
    }).addTo(mapState.measureLayer);
  }

  if (state.measure.mode === "axis" && pts.length >= 2) {
    const d = haversineM(pts[0].lat, pts[0].lon, pts[1].lat, pts[1].lon);
    $("measure_info").innerHTML =
      `Axe de prospection : <b>${(d / 1000).toFixed(3)} km</b> (${Math.round(d)} m) — ` +
      `profil d'élévation en cours…`;
    fetchProfile(pts[0], pts[1]);
    state.measure.mode = null;
    $("btn_tool_axis").classList.remove("active");
  } else if (state.measure.mode === "area" && pts.length >= 3) {
    const a = polygonAreaM2(pts);
    let perim = 0;
    for (let i = 0; i < pts.length; i++) {
      const q = pts[(i + 1) % pts.length];
      perim += haversineM(pts[i].lat, pts[i].lon, q.lat, q.lon);
    }
    $("measure_info").innerHTML =
      `Surface : <b>${a < 10000 ? a.toFixed(0) + " m²" : (a / 10000).toFixed(3) + " ha"}</b> ` +
      `— périmètre ${Math.round(perim)} m — ${pts.length} sommets (fermez avec ✕)`;
  }
}

async function fetchProfile(p1, p2) {
  try {
    const prof = await api(
      `/api/profile?lat1=${p1.lat}&lon1=${p1.lon}&lat2=${p2.lat}&lon2=${p2.lon}&n=40`);
    state.profile = prof;
    $("topo_hint").textContent = "Profil d'élévation réel — " +
      `${(prof.distance_m / 1000).toFixed(2)} km, D+ ${prof.gain_m} m, D− ${prof.loss_m} m ` +
      `(${prof.source})`;
    drawTopo();
    showTab("topo");
  } catch (err) {
    $("measure_info").textContent = "Profil indisponible : " + err.message;
  }
}

function drawTopo() {
  const canvas = $("topo_canvas");
  const prof = state.profile;
  if (!prof || !prof.points) {
    drawEmpty(canvas, "Tracez un axe sur la carte (outil 📏 Axe) pour le profil d'élévation");
    return;
  }
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b"; ctx.fillRect(0, 0, W, H);
  const mL = 46, mB = 26;
  const pw = W - mL - 8, ph = H - mB - 8;
  const pts = prof.points;
  const dTot = prof.distance_m || 1;
  const zMin = prof.min_m, zMax = prof.max_m, span = (zMax - zMin) || 1;

  // aire du profil
  ctx.beginPath();
  ctx.moveTo(mL, 8 + ph);
  for (const p of pts) {
    const x = mL + (p.distance_m / dTot) * pw;
    const y = 8 + (1 - (p.elevation_m - zMin) / span) * ph;
    ctx.lineTo(x, y);
  }
  ctx.lineTo(mL + pw, 8 + ph);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, 8, 0, 8 + ph);
  grad.addColorStop(0, "rgba(56,189,248,0.55)");
  grad.addColorStop(1, "rgba(56,189,248,0.05)");
  ctx.fillStyle = grad; ctx.fill();
  ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 2;
  ctx.beginPath();
  pts.forEach((p, k) => {
    const x = mL + (p.distance_m / dTot) * pw;
    const y = 8 + (1 - (p.elevation_m - zMin) / span) * ph;
    k ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  });
  ctx.stroke(); ctx.lineWidth = 1;

  ctx.fillStyle = "#7d8ca3"; ctx.font = "11px system-ui";
  for (let k = 0; k <= 4; k++) {
    const x = mL + (k / 4) * pw;
    ctx.fillText(((k / 4) * dTot / 1000).toFixed(1) + " km", x - 14, H - 8);
    const y = 8 + (k / 4) * ph;
    ctx.fillText(Math.round(zMax - (k / 4) * span) + " m", 6, y + 4);
  }
  ctx.fillStyle = "#d7e2f0"; ctx.font = "12px system-ui";
  ctx.fillText("Profil d'élévation réel — " + prof.source, mL, H - 8);
}

/* ------------------------------------------------------------------ */
/* Filtres spectraux (fausses couleurs sur les tuiles)                 */
/* ------------------------------------------------------------------ */

const SPECTRAL_PRESETS = {
  none: "",
  ndvi: "hue-rotate(55deg) saturate(2.4) contrast(1.18) brightness(1.02)",
  iron_oxide: "sepia(0.9) saturate(3.2) hue-rotate(-28deg) contrast(1.22)",
  hydrothermal: "hue-rotate(-45deg) saturate(2.0) contrast(1.12)",
  false_ir: "hue-rotate(130deg) saturate(1.8) contrast(1.1)",
};

function bindSpectralFilter() {
  $("spectral_filter").addEventListener("change", (e) => {
    if (!window.map || !mapState.ready) return;
    const pane = mapState.map.getPane("tilePane");
    pane.style.filter = SPECTRAL_PRESETS[e.target.value] || "";
    pane.style.transition = "filter 0.3s";
  });
}

/* ------------------------------------------------------------------ */
/* Tomographie du sous-sol                                             */
/* ------------------------------------------------------------------ */

function bindTomography() {
  $("tomo_depth").addEventListener("input", (e) => {
    $("tomo_depth_val").textContent = e.target.value + " m";
  });
  $("btn_tomo").addEventListener("click", runOrbitalScan);
}

async function runOrbitalScan() {
  try {
    setStatus("Scan orbital en cours…", true);
    const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
    const depth = Math.max(1, Math.min(100, parseFloat($("tomo_depth").value) || 10));
    let band = $("orb_band").value;
    if (band === "auto") band = depth <= 8 ? "L" : "P";
    const body = {
      lat, lon,
      length_m: parseFloat($("tomo_length").value) || 40,
      max_depth_m: depth,
      terrain: $("orb_terrain").value,
      band,
      mode: $("orb_mode").value || "general",
    };
    if (state.measure.points.length >= 2) {
      const [p1, p2] = state.measure.points;
      body.axis = [p1.lat, p1.lon, p2.lat, p2.lon];
      body.length_m = haversineM(p1.lat, p1.lon, p2.lat, p2.lon);
    }
    const orb = await api("/api/orbital", {
      method: "POST", body: JSON.stringify(body),
    });
    state.tomo = orb;
    if (orb.blocked) {
      $("tomo_hint").textContent = "Scan orbital bloqué — " + orb.message;
    } else {
      $("tomo_hint").textContent =
        `Mode : ${orb.prospection_mode_label} — terrain ${orb.terrain_label} ` +
        `(atténuation SAR ${orb.terrain_props.atten_sar_db_m} dB/m) — ` +
        `${orb.band_label} — canaux réels : ${orb.channels_used.join(", ")} — ` +
        `seuil Z > ${orb.z_threshold} — axe : ${orb.axis.source}`;
    }
    renderTomoTargets();
    renderTomoAlert();
    drawTacticalGrid();
    $("btn_superres").disabled = !!orb.blocked;
    refreshMapOverlays();
    drawTomography();
    showTab("tomo");
    updateExportLinks();
    setStatus(orb.blocked ? "\u26a0 " + orb.message
      : "Scan orbital : " + orb.conclusion);
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

function tomoColor(val) {
  const a = Math.min(1, Math.abs(val));
  if (val >= 0) {
    return [Math.round(30 + 225 * a), Math.round(20 + 150 * a * a), Math.round(40 * (1 - a))];
  }
  return [Math.round(15 * (1 - a)), Math.round(40 + 100 * a), Math.round(130 + 125 * a)];
}

function drawTomography() {
  const canvas = $("tomo_canvas");
  const tomo = state.tomo;
  if (!tomo) {
    drawEmpty(canvas, "Cliquez sur « Scan orbital » pour la carte des anomalies Z-score");
    return;
  }
  if (tomo.blocked) {
    drawEmpty(canvas, "\u26a0 " + tomo.message);
    return;
  }
  if (!tomo.section) {
    drawEmpty(canvas, tomo.conclusion || "Aucune donnée de section");
    return;
  }
  const grid = tomo.section.composite;
  const nx = tomo.grid.nx, nz = tomo.grid.nz;
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b"; ctx.fillRect(0, 0, W, H);
  const mL = 46, mB = 26;
  const pw = W - mL - 8, ph = H - mB - 8;

  let vmax = 1e-9;
  for (const row of grid) for (const v of row) if (v > vmax) vmax = v;
  const cw = pw / nx, ch = ph / nz;
  for (let j = 0; j < nz; j++) {
    for (let i = 0; i < nx; i++) {
      const [r, g, b] = tomoColor(grid[j][i] / vmax);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(mL + i * cw, 8 + j * ch, Math.ceil(cw), Math.ceil(ch));
    }
  }

  // cibles (x = distance sur l'axe, y = distance perpendiculaire)
  const xMin = tomo.grid.x_min_m != null ? tomo.grid.x_min_m : -tomo.length_m / 2;
  const xMax = tomo.grid.x_max_m != null ? tomo.grid.x_max_m : tomo.length_m / 2;
  const yMin = tomo.grid.y_min_m != null ? tomo.grid.y_min_m : -tomo.grid.cross_width_m / 2;
  const yMax = tomo.grid.y_max_m != null ? tomo.grid.y_max_m : tomo.grid.cross_width_m / 2;
  ctx.lineWidth = 2;
  ctx.font = "bold 11px system-ui";
  for (const t of tomo.targets) {
    const px = mL + ((t.x_m - xMin) / (xMax - xMin)) * pw;
    const py = 8 + ((t.y_m - yMin) / (yMax - yMin)) * ph;
    ctx.strokeStyle = t.color;
    ctx.beginPath();
    ctx.arc(px, py, 9, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = t.color;
    ctx.fillText(t.nature_label.split(" ")[0], px - 10, py - 13);
  }
  ctx.lineWidth = 1;

  // axes
  ctx.fillStyle = "#7d8ca3"; ctx.font = "11px system-ui";
  for (let k = 0; k <= 4; k++) {
    const x = mL + (k / 4) * pw;
    const xv = xMin + (k / 4) * (xMax - xMin);
    ctx.fillText(Math.round(xv) + " m", x - 10, H - 8);
    const y = 8 + (k / 4) * ph;
    const yv = yMin + (k / 4) * (yMax - yMin);
    ctx.fillText(Math.round(yv) + " m", 6, y + 4);
  }
  ctx.fillStyle = "#d7e2f0"; ctx.font = "12px system-ui";
  ctx.fillText("Carte des anomalies Z-score (données réelles) — " +
    tomo.terrain_label + " — bande " + tomo.band + " — seuil Z > " +
    (tomo.z_threshold || 2.8), mL, H - 8);
}

function signatureHtml(t) {
  const s = t.signature || {};
  const parts = [];
  if (s.forme) parts.push("forme " + s.forme);
  if (s.z_score_max != null) {
    parts.push("Z max " + s.z_score_max + " (seuil " + (s.seuil_z || 2.8) + ")");
  }
  if (s.canal) parts.push("canal : " + s.canal);
  if (s.concordance_canaux != null) {
    parts.push("concordance " + Math.round(s.concordance_canaux * 100) + "%");
  }
  return parts.length ? parts.join(" · ") : "—";
}

function renderTomoTargets() {
  const el = $("tomo_targets");
  const tomo = state.tomo;
  if (!tomo || !tomo.targets.length) { el.innerHTML = ""; return; }
  el.innerHTML = "<h2 style='font-size:14px;color:var(--accent);margin:8px 0'>"
    + "Anomalies statistiques détectées (" + tomo.targets.length + ")</h2>"
    + "<table><thead><tr><th>Nature estimée</th><th>X sur axe</th><th>Y transverse</th>"
    + "<th>Taille</th><th>Z-score max</th><th>Canal réel</th><th>Géométrie régulière</th>"
    + "<th>Confiance</th><th>Concordance</th>"
    + "<th>Signature détaillée</th><th>Recommandations</th></tr></thead><tbody>"
    + tomo.targets.map((t) => {
  const m = t.measured || {};
  return `
      <tr>
        <td><span class="badge" style="border-color:${t.color};color:${t.color}">${t.nature_label}</span></td>
        <td>${t.x_m} m</td>
        <td>${t.y_m} m</td>
        <td>${t.size_m} m</td>
        <td>${m.z_score_max != null ? m.z_score_max : "n/d"}</td>
        <td>${m.canal_label || "n/d"}</td>
        <td>${t.geometrie_pct}% (${t.forme})</td>
        <td><span class="conf-bar"><span style="width:${t.confidence_pct}%"></span></span>${t.confidence_pct}%</td>
        <td>${m.concordance_canaux != null
    ? Math.round(m.concordance_canaux * 100) + "%" : "n/d"}</td>
        <td>${signatureHtml(t)}</td>
        <td class="reco-cell">${(t.recommandations || [])
    .map((r) => "• " + r).join("<br>")}</td>
      </tr>`;
    }).join("")
    + "</tbody></table>";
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
  if (name === "3d") {
    setTimeout(() => draw3D(), 60);
  }
}

/* ------------------------------------------------------------------ */
/* Rendu                                                               */
/* ------------------------------------------------------------------ */

function redrawAll() {
  drawGPR();
  drawMag();
  drawSatellite();
  drawTopo();
  drawTomography();
  draw3D();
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
  measureLayer: null,
  tomoLayer: null,
};

function initLeaflet() {
  if (typeof L === "undefined" || mapState.ready) return;
  const el = document.getElementById("leaflet_map");
  const map = L.map(el, {
    worldCopyJump: true,
    preferCanvas: true,
    zoomAnimation: true,
    fadeAnimation: true,
    markerZoomAnimation: true,
    zoomSnap: 0.25,
    zoomDelta: 0.5,
  }).setView(
    [parseFloat($("lat").value) || 45, parseFloat($("lon").value) || 2], 5);

  const esri = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 19, updateWhenIdle: false, keepBuffer: 4,
      attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics" });
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 19, updateWhenIdle: false, keepBuffer: 4,
      attribution: "&copy; OpenStreetMap contributors" });
  esri.addTo(map);

  mapState.map = map;
  window.map = map;
  mapState.baseLayers = { "Satellite (Esri World Imagery)": esri,
                          "Plan (OpenStreetMap)": osm };

  mapState.marker = L.marker([45, 2], { draggable: true }).addTo(map);
  mapState.marker.on("dragend", () => {
    const p = mapState.marker.getLatLng();
    setSite(p.lat, p.lng);
  });
  mapState.circle = L.circle([45, 2], {
    radius: (parseFloat($("radius_km").value) || 10) * 1000,
    color: "#38bdf8", weight: 2, fillColor: "#38bdf8", fillOpacity: 0.08,
  }).addTo(map);

  map.on("click", (e) => {
    if (state.measure.mode) {
      addMeasurePoint(e.latlng);
      return;
    }
    setSite(e.latlng.lat, e.latlng.lng);
  });

  map.on("mousemove", (e) => {
    const el = $("cursor_coords");
    if (el) el.textContent = "Latitude " + e.latlng.lat.toFixed(5)
      + "  |  Longitude " + e.latlng.lng.toFixed(5);
  });

  mapState.detectionsLayer = L.layerGroup().addTo(map);
  mapState.zonesLayer = L.layerGroup().addTo(map);
  mapState.measureLayer = L.layerGroup().addTo(map);
  mapState.tomoLayer = L.layerGroup().addTo(map);
  mapState.tacticalLayer = L.layerGroup().addTo(map);
  mapState.layerControl = L.control.layers(mapState.baseLayers, {
    "Détections locales": mapState.detectionsLayer,
    "Zones prometteuses": mapState.zonesLayer,
    "Grille tactique": mapState.tacticalLayer,
  }, { collapsed: true }).addTo(map);

  ["lat", "lon", "radius_km"].forEach((id) =>
    $(id).addEventListener("change", () =>
      setSite(parseFloat($("lat").value), parseFloat($("lon").value))));

  mapState.ready = true;
}

function updateStudyCircle() {
  if (!window.map || !mapState.ready) return;
  const lat = parseFloat($("lat").value) || 0;
  const lon = parseFloat($("lon").value) || 0;
  const rKm = Math.max(0.5, parseFloat($("radius_km").value) || 10);
  mapState.marker.setLatLng([lat, lon]);
  mapState.circle.setLatLng([lat, lon]).setRadius(rKm * 1000);
}

/* Recentre la carte sur un nouveau site et reinitialise les resultats */
function setSite(lat, lon, opts = {}) {
  if (!isFinite(lat) || !isFinite(lon)) return;
  lat = Math.max(-85, Math.min(85, lat));
  lon = ((lon + 180) % 360 + 360) % 360 - 180;
  $("lat").value = lat.toFixed(4);
  $("lon").value = lon.toFixed(4);
  updateStudyCircle();
  if (window.map && mapState.ready) {
    const zoom = opts.zoom || Math.max(10, mapState.map.getZoom());
    mapState.map.setView([lat, lon], zoom);
    const el = $("cursor_coords");
    if (el) el.textContent = "Latitude " + lat.toFixed(5)
      + "  |  Longitude " + lon.toFixed(5);
  }
  clearResults();
  refreshRealValues();
}

/* Vide le cache et les anciens resultats pour relancer les calculs reels */
function clearResults() {
  if (window.map && mapState.ready) {
    for (const key of Object.keys(mapState.overlays)) {
      mapState.map.removeLayer(mapState.overlays[key]);
    }
    mapState.overlays = {};
    [mapState.detectionsLayer, mapState.zonesLayer, mapState.measureLayer,
     mapState.tomoLayer, mapState.tacticalLayer].forEach(
      (g) => { if (g) g.clearLayers(); });
    resetLayerControl();
  }
  state.satellite = null;
  state.fusion = null;
  state.detections = null;
  state.summary = null;
  state.tomo = null;
  state.vip = null;
  state.profile = null;
  state.satLayer = "composite";
  state.measure = { mode: null, points: [] };
  state.sr = null;
  state.scanwin = null;
  ["btn_tool_axis", "btn_tool_area"].forEach((id) => $(id).classList.remove("active"));
  $("sat_summary").classList.add("hidden");
  $("zones_list").innerHTML = "";
  $("tomo_targets").innerHTML = "";
  $("tomo_alert").classList.add("hidden");
  $("scanwin").classList.add("hidden");
  $("sr_compare").classList.add("hidden");
  $("btn_superres").disabled = true;
  $("det_table").querySelector("tbody").innerHTML = "";
  $("measure_info").classList.add("hidden");
  ["btn_kml", "btn_gpx", "btn_csv", "btn_report", "btn_pdf"].forEach((id) =>
    $(id).classList.add("hidden"));
  redrawAll();
}

function resetLayerControl() {
  if (!mapState.ready) return;
  mapState.map.removeControl(mapState.layerControl);
  mapState.layerControl = L.control.layers(mapState.baseLayers, {
    "D\u00e9tections locales": mapState.detectionsLayer,
    "Zones prometteuses": mapState.zonesLayer,
    "Cibles tomographie": mapState.tomoLayer,
    "Mesures (axe/surface)": mapState.measureLayer,
    "Grille tactique": mapState.tacticalLayer,
  }, { collapsed: true }).addTo(mapState.map);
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
  if (!window.map || !mapState.ready || !state.satellite) return;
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

  const ms = sat.layers.multispectral;
  if (ms.sub_layers) {
    for (const [key, label] of [
      ["ndvi", "NDVI (v\u00e9g\u00e9tation)"],
      ["iron_oxide", "Oxydes de fer"],
      ["hydrothermal_alteration", "Alt\u00e9ration hydrothermale"],
    ]) {
      if (ms.sub_layers[key]) {
        overlayDefs.push(["sub_" + key, label, ms.sub_layers[key].data, false]);
      }
    }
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
  mapState.tomoLayer.clearLayers();
  if (state.tomo) {
    for (const t of state.tomo.targets) {
      if (!t.geo) continue;
      L.circleMarker([t.geo.lat, t.geo.lon], {
        radius: 8, color: t.color, weight: 2.5, fillColor: t.color,
        fillOpacity: 0.25,
      }).bindTooltip(
        `${t.nature_label} — ` +
        (t.depth_m != null ? `profondeur ${t.depth_m} m, ` : "profondeur n/d, ") +
        (t.volume_m3 != null ? `volume ${t.volume_m3} m³, ` : "") +
        `confiance ${t.confidence_pct}%`
      ).addTo(mapState.tomoLayer);
    }
  }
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
    "Cibles tomographie": mapState.tomoLayer,
    "Mesures (axe/surface)": mapState.measureLayer,
  }, { collapsed: true }).addTo(mapState.map);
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
    const badge = $("sentinel_badge");
    if (sat.sentinel && sat.sentinel.source) {
      badge.classList.remove("hidden");
      badge.textContent = "🛰️ Source : " + sat.sentinel.source +
        " — NDVI " + sat.sentinel.ndvi_mean + ", oxydes de fer " +
        sat.sentinel.iron_oxide_index_mean + ", altération " +
        sat.sentinel.alteration_index_mean;
      $("sat_hint").textContent =
        "Multispectral : " + sat.sentinel.source + " (vrais indices NDVI, " +
        "oxydes de fer, altération) ; autres couches : simulation + " +
        "mesures réelles (ERA5, WMM-2025).";
    } else {
      badge.classList.add("hidden");
      if (sat.sentinel && sat.sentinel.error) {
        $("sat_hint").textContent += " Sentinel réel : " + sat.sentinel.error;
      }
    }
    updateStudyCircle();
    refreshMapOverlays();
    updateExportLinks();
    if (window.map && mapState.ready) mapState.map.fitBounds(getStudyBounds().bounds);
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

function updateExportLinks() {
  const sat = state.satellite;
  if (!sat) return;
  const q = [];
  if (state.survey) q.push("survey_id=" + state.survey.id);
  if (state.tomo && state.tomo.mode === "orbital") q.push("orb_id=" + state.tomo.id);
  else if (state.tomo) q.push("tomo_id=" + state.tomo.id);
  if (state.vip && state.vip.id) q.push("vip_id=" + state.vip.id);
  const qs = q.length ? "?" + q.join("&") : "";
  const base = `/api/satellite/${sat.id}/export`;
  $("btn_kml").href = base + "?format=kml" + (qs ? "&" + qs.slice(1) : "");
  $("btn_gpx").href = base + "?format=gpx" + (qs ? "&" + qs.slice(1) : "");
  $("btn_csv").href = base + "?format=csv" + (qs ? "&" + qs.slice(1) : "");
  $("btn_report").href = `/api/satellite/${sat.id}/report.html${qs}`;
  ["btn_kml", "btn_gpx", "btn_csv", "btn_report", "btn_pdf"].forEach((id) =>
    $(id).classList.remove("hidden"));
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
  } else if (state.satLayer.startsWith("sub_") && sat.layers.multispectral.sub_layers) {
    const sub = sat.layers.multispectral.sub_layers[state.satLayer.slice(4)];
    if (sub) {
      grid = sub.data; label = sub.label; unit = sub.unit;
    }
  }
  if (!grid) {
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

/* ------------------------------------------------------------------ */
/* Mode VIP - Orbital Intelligence & machine a remonter le temps        */
/* ------------------------------------------------------------------ */

function bindVip() {
  $("btn_vip").addEventListener("click", runVipCompare);
}

async function runVipCompare() {
  const lat = parseFloat($("lat").value);
  const lon = parseFloat($("lon").value);
  if (isNaN(lat) || isNaN(lon)) {
    setStatus("Erreur : coordonn\u00e9es GPS invalides");
    return;
  }
  const dateBefore = $("vip_date_before").value;
  const dateAfter = $("vip_date_after").value;
  if (!dateBefore || !dateAfter) {
    setStatus("Erreur : choisissez les deux dates \u00e0 comparer");
    return;
  }
  try {
    setStatus("Analyse InSAR avant / apr\u00e8s en cours\u2026", true);
    const out = await api("/api/vip/compare", {
      method: "POST",
      body: JSON.stringify({
        lat, lon,
        date_before: dateBefore,
        date_after: dateAfter,
        radius_km: parseFloat($("radius_km").value) || 10,
        seed: 42,
      }),
    });
    state.vip = out;
    drawDeformation();
    renderVipZones();
    showTab("vip");
    setStatus("VIP : " + out.zones.length + " zone(s) de changement \u2014 risque "
      + out.diagnostic.risk_level);
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

/* bleu = soul\u00e8vement / apport (mm positifs), rouge = affaissement / excavation */
function vipColor(val, amax) {
  const a = Math.min(1, Math.abs(val) / (amax || 1));
  if (val < 0) {
    return [Math.round(90 + 165 * a), Math.round(30 + 40 * a), Math.round(30 + 20 * a)];
  }
  return [Math.round(30 * (1 - a)), Math.round(60 + 100 * a), Math.round(150 + 105 * a)];
}

function drawDeformation() {
  const canvas = $("vip_canvas");
  const vip = state.vip;
  if (!vip || !vip.deformation_mm) {
    drawEmpty(canvas, "Comparez deux dates (avant / apr\u00e8s) pour la d\u00e9formation InSAR");
    return;
  }
  const grid = vip.deformation_mm;
  const n = grid.length;
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#05070b"; ctx.fillRect(0, 0, W, H);
  const mL = 46, mB = 26;
  const pw = W - mL - 8, ph = H - mB - 8;
  let amax = 1e-9;
  for (const row of grid) for (const v of row) amax = Math.max(amax, Math.abs(v));
  const cw = pw / n, ch = ph / n;
  for (let j = 0; j < n; j++) {
    for (let i = 0; i < n; i++) {
      const [r, g, b] = vipColor(grid[j][i], amax);
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(mL + i * cw, 8 + j * ch, Math.ceil(cw), Math.ceil(ch));
    }
  }
  const spanM = vip.grid.span_km * 1000;
  const mPerLon = 111320 * Math.max(0.05, Math.cos(vip.lat * Math.PI / 180));
  for (const z of vip.zones) {
    const px = mL + (((z.longitude - vip.lon) * mPerLon) + spanM / 2) / spanM * pw;
    const py = 8 + (spanM / 2 - (z.latitude - vip.lat) * 111320) / spanM * ph;
    ctx.strokeStyle = z.color; ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(px, py, Math.max(5, (z.radius_m / spanM) * pw), 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.lineWidth = 1;
  ctx.fillStyle = "#7d8ca3"; ctx.font = "11px system-ui";
  for (let k = 0; k <= 4; k++) {
    const x = mL + (k / 4) * pw, y = 8 + (k / 4) * ph;
    ctx.fillText((vip.grid.span_km * k / 4).toFixed(1) + " km", x - 12, H - 8);
    ctx.fillText((vip.grid.span_km * (1 - k / 4)).toFixed(1) + " km", 6, y + 4);
  }
  ctx.fillStyle = "#d7e2f0"; ctx.font = "12px system-ui";
  ctx.fillText("InSAR " + vip.date_before + " -> " + vip.date_after
    + " (" + vip.days_elapsed + " j) \u2014 bleu = soul\u00e8vement / apport, "
    + "rouge = affaissement / excavation", mL, H - 8);
}

function renderVipZones() {
  const el = $("vip_zones");
  const vip = state.vip;
  if (!vip || !vip.zones.length) { el.innerHTML = ""; return; }
  el.innerHTML = "<h2 style='font-size:14px;color:var(--accent);margin:8px 0'>"
    + "Zones de changement (" + vip.zones.length + ")</h2>"
    + "<table><thead><tr><th>Nature</th><th>Position</th><th>D\u00e9placement</th>"
    + "<th>Rayon</th><th>Surface</th><th>Coh\u00e9rence</th><th>Confiance</th>"
    + "<th>Description</th></tr></thead><tbody>"
    + vip.zones.map((z) => `
      <tr>
        <td><span class="badge" style="border-color:${z.color};color:${z.color}">${z.type_label}</span></td>
        <td>${z.latitude.toFixed(4)}, ${z.longitude.toFixed(4)}</td>
        <td>${z.displacement_mm} mm</td>
        <td>${z.radius_m} m</td>
        <td>${z.area_m2} m\u00b2</td>
        <td>${Math.round(z.coherence * 100)}%</td>
        <td><span class="conf-bar"><span style="width:${z.confidence_pct}%"></span></span>${z.confidence_pct}%</td>
        <td>${z.description}</td>
      </tr>`).join("")
    + "</tbody></table>";
  renderVipAdvisor(vip.diagnostic);
}

let advisorTimer = null;
function renderVipAdvisor(diag) {
  const card = $("vip_advisor");
  if (!card) return;
  card.classList.remove("hidden");
  const risk = diag.risk_level || "faible";
  const chip = `<span class="vip-risk ${risk}">Risque ${risk}</span>`;
  card.querySelector("h3").innerHTML =
    "\u{1F916} AI Geo-Advisor \u2014 diagnostic strat\u00e9gique " + chip;
  const textEl = $("vip_advisor_text");
  if (advisorTimer) clearInterval(advisorTimer);
  textEl.textContent = "";
  let i = 0;
  const full = diag.text || "";
  advisorTimer = setInterval(() => {
    i += 4;
    textEl.textContent = full.slice(0, i);
    if (i >= full.length) clearInterval(advisorTimer);
  }, 12);
  $("vip_reco").innerHTML = (diag.recommendations || [])
    .map((r) => `<li>${r}</li>`).join("");
}

/* ------------------------------------------------------------------ */
/* Configuration connexion reelle Copernicus / Sentinel Hub            */
/* ------------------------------------------------------------------ */

function updateSentinelStatus(st) {
  const el = $("sent_status");
  if (!el) return;
  if (st && st.configured) {
    el.innerHTML = "\u{1F7E2} Connect\u00e9 \u2014 " + st.data_source +
      (st.client_id_hint ? " (ID " + st.client_id_hint + ")" : "");
  } else {
    el.textContent = "\u26AA Non configur\u00e9 \u2014 indices simul\u00e9s. " +
      "Saisissez Client ID / Client Secret (compte gratuit Copernicus Data Space) " +
      "ou renseignez le fichier .env.";
  }
}

function bindSentinel() {
  $("btn_sent_save").addEventListener("click", async () => {
    const clientId = $("sent_client_id").value.trim();
    const clientSecret = $("sent_client_secret").value.trim();
    if (!clientId || !clientSecret) {
      $("sent_status").textContent = "\u274C Client ID et Client Secret requis";
      return;
    }
    try {
      setStatus("Connexion Copernicus\u2026", true);
      const out = await api("/api/sentinel/config", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, client_secret: clientSecret }),
      });
      $("sent_client_secret").value = "";
      updateSentinelStatus({ configured: true, data_source: out.source });
      setStatus("Sentinel Hub connect\u00e9 \u2014 les prochaines acquisitions " +
        "utilisateuront Sentinel-2 r\u00e9el");
    } catch (err) {
      $("sent_status").textContent = "\u274C " + err.message;
      setStatus("Erreur : " + err.message);
    }
  });
  api("/api/sentinel/status").then(updateSentinelStatus).catch(() => {});
}

/* ------------------------------------------------------------------ */
/* Visualisation 3D du sous-sol (Three.js : rotation, zoom, survol)    */
/* ------------------------------------------------------------------ */

const v3d = { ready: false, renderer: null, scene: null, camera: null,
              group: null, targets: [], labels: [], yaw: 0.7, pitch: 0.55,
              dist: 1.7, vscale: 12, dragging: false, lastX: 0, lastY: 0,
              raycaster: null };

function clearV3DLabels() {
  const holder = $("v3d_labels");
  if (holder) holder.innerHTML = "";
  v3d.labels = [];
}

function updateV3DLabels() {
  if (!v3d.ready || !v3d.labels.length) return;
  const canvas = $("v3d_canvas");
  const W = canvas.clientWidth || 600, H = canvas.clientHeight || 420;
  const vec = new THREE.Vector3();
  for (const item of v3d.labels) {
    vec.copy(item.mesh.position).project(v3d.camera);
    if (vec.z > 1 || vec.z < -1) {
      item.el.style.display = "none";
      continue;
    }
    item.el.style.display = "block";
    item.el.style.left = ((vec.x * 0.5 + 0.5) * W) + "px";
    item.el.style.top = ((-vec.y * 0.5 + 0.5) * H) + "px";
  }
}

const V3D_LAYERS = [
  { depth: [0.00, 0.33], color: 0x8a6b3d, name: "Couche superficielle" },
  { depth: [0.33, 0.66], color: 0x6b5a4a, name: "Couche interm\u00e9diaire" },
  { depth: [0.66, 1.00], color: 0x4a5568, name: "Substratum rocheux" },
];

function bind3D() {
  const canvas = $("v3d_canvas");
  canvas.addEventListener("mousedown", (e) => {
    v3d.dragging = true; v3d.lastX = e.clientX; v3d.lastY = e.clientY;
  });
  window.addEventListener("mouseup", () => { v3d.dragging = false; });
  canvas.addEventListener("mousemove", (e) => {
    if (v3d.dragging) {
      v3d.yaw += (e.clientX - v3d.lastX) * 0.01;
      v3d.pitch = Math.max(0.05, Math.min(1.45,
        v3d.pitch + (e.clientY - v3d.lastY) * 0.01));
      v3d.lastX = e.clientX; v3d.lastY = e.clientY;
      render3D();
    } else {
      hover3D(e);
    }
  });
  canvas.addEventListener("mouseleave", () => $("v3d_tooltip").classList.add("hidden"));
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    v3d.dist = Math.max(0.6, Math.min(4, v3d.dist * (e.deltaY > 0 ? 1.1 : 0.9)));
    render3D();
  }, { passive: false });
  $("v3d_vscale").addEventListener("input", (e) => {
    v3d.vscale = parseInt(e.target.value, 10);
    build3DScene();
    render3D();
  });
  $("btn_v3d_reset").addEventListener("click", () => {
    v3d.yaw = 0.7; v3d.pitch = 0.55; v3d.dist = 1.7;
    render3D();
  });
  window.addEventListener("resize", () => {
    if (v3d.ready && $("view-3d").classList.contains("active")) {
      resize3D(); render3D();
    }
  });
}

function init3D() {
  if (v3d.ready) return true;
  if (typeof THREE === "undefined") {
    drawEmpty($("v3d_canvas"),
      "Three.js non charg\u00e9 (connexion Internet requise pour la 3D)");
    return false;
  }
  const canvas = $("v3d_canvas");
  v3d.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  v3d.renderer.setClearColor(0x05070b);
  v3d.scene = new THREE.Scene();
  v3d.camera = new THREE.PerspectiveCamera(50, 2, 0.01, 100);
  v3d.scene.add(new THREE.AmbientLight(0xffffff, 0.55));
  const dir = new THREE.DirectionalLight(0xffffff, 0.8);
  dir.position.set(1, 2, 1.5);
  v3d.scene.add(dir);
  v3d.raycaster = new THREE.Raycaster();
  v3d.ready = true;
  resize3D();
  return true;
}

function resize3D() {
  const canvas = $("v3d_canvas");
  const W = canvas.clientWidth || 600, H = canvas.clientHeight || 420;
  v3d.renderer.setPixelRatio(window.devicePixelRatio || 1);
  v3d.renderer.setSize(W, H, false);
  v3d.camera.aspect = W / H;
  v3d.camera.updateProjectionMatrix();
}

function disposeGroup() {
  if (!v3d.group) return;
  v3d.group.traverse((o) => {
    if (o.geometry) o.geometry.dispose();
    if (o.material) o.material.dispose();
  });
  v3d.scene.remove(v3d.group);
  v3d.group = null;
}

function build3DScene() {
  if (!init3D()) return;
  disposeGroup();
  clearV3DLabels();
  const group = new THREE.Group();
  v3d.group = group;
  v3d.targets = [];
  v3d.labels = [];
  const tomo = state.tomo;
  const length = tomo && tomo.length_m ? tomo.length_m : 40;
  const maxDepth = tomo && tomo.max_depth_m ? tomo.max_depth_m : 10;
  const width = length * 0.5;
  const zSpan = Math.max(0.3, Math.min(0.8, width / length));
  const height = (v3d.vscale / 12) * 0.6;
  const yToScene = (d) => -(d / maxDepth) * height;
  const xToScene = (x) => (x / length - 0.5) * 1.0;

  for (const layer of V3D_LAYERS) {
    const yTop = yToScene(layer.depth[0] * maxDepth);
    const yBot = yToScene(layer.depth[1] * maxDepth);
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(1.0, Math.abs(yTop - yBot), zSpan),
      new THREE.MeshStandardMaterial({ color: layer.color, transparent: true,
                                       opacity: 0.22, depthWrite: false }));
    mesh.position.set(0, (yTop + yBot) / 2, 0);
    group.add(mesh);
  }

  const surf = new THREE.Mesh(
    new THREE.BoxGeometry(1.02, 0.015, zSpan + 0.02),
    new THREE.MeshStandardMaterial({ color: 0x4d7c0f, transparent: true,
                                     opacity: 0.55 }));
  surf.position.y = 0.008;
  group.add(surf);

  const frame = new THREE.LineSegments(
    new THREE.EdgesGeometry(
      new THREE.BoxGeometry(1.02, height + 0.03, zSpan + 0.02)),
    new THREE.LineBasicMaterial({ color: 0x38bdf8 }));
  frame.position.y = -height / 2;
  group.add(frame);

  if (tomo && tomo.targets) {
    for (const t of tomo.targets) {
      const color = parseInt((t.color || "#ef4444").slice(1), 16);
      let mesh;
      const size = Math.max(0.03, Math.min(0.2, t.size_m / length));
      if (t.nature === "cavite") {
        mesh = new THREE.Mesh(new THREE.SphereGeometry(size * 1.2, 18, 14),
          new THREE.MeshStandardMaterial({ color, transparent: true,
                                           opacity: 0.75 }));
      } else if (t.nature === "nappe_eau") {
        mesh = new THREE.Mesh(new THREE.CylinderGeometry(size, size,
          0.9 * zSpan, 20),
          new THREE.MeshStandardMaterial({ color, transparent: true,
                                           opacity: 0.5 }));
        mesh.rotation.z = Math.PI / 2;
      } else {
        const h = Math.max(0.025, size * 0.6);
        mesh = new THREE.Mesh(new THREE.BoxGeometry(size * 1.6, h, size * 1.1),
          new THREE.MeshStandardMaterial({ color, transparent: true,
                                           opacity: 0.85 }));
      }
      const depth = (t.depth_m == null) ? maxDepth * 0.06 : t.depth_m;
      const zOff = Math.max(-zSpan / 2, Math.min(zSpan / 2,
        ((t.y_m || 0) / Math.max(1, length)) * zSpan * 2));
      mesh.position.set(xToScene(t.x_m), yToScene(depth), zOff);
      mesh.userData = { target: t };
      group.add(mesh);
      v3d.targets.push(mesh);
      const lbl = document.createElement("div");
      lbl.className = "v3d-label";
      lbl.textContent = t.nature_label
        + ((t.depth_m == null) ? " \u2014 prof. n/d" : " \u2014 " + t.depth_m + " m");
      $("v3d_labels").appendChild(lbl);
      v3d.labels.push({ el: lbl, mesh });
    }
  }
  v3d.scene.add(group);
}

function render3D() {
  if (!v3d.ready) return;
  const r = v3d.dist, theta = v3d.yaw, phi = v3d.pitch;
  v3d.camera.position.set(r * Math.cos(phi) * Math.sin(theta),
                          r * Math.sin(phi),
                          r * Math.cos(phi) * Math.cos(theta));
  v3d.camera.lookAt(0, -0.35, 0);
  v3d.renderer.render(v3d.scene, v3d.camera);
  updateV3DLabels();
}

function hover3D(e) {
  if (!v3d.ready || !v3d.targets.length) return;
  const rect = $("v3d_canvas").getBoundingClientRect();
  const mouse = new THREE.Vector2(
    ((e.clientX - rect.left) / rect.width) * 2 - 1,
    -((e.clientY - rect.top) / rect.height) * 2 + 1);
  v3d.raycaster.setFromCamera(mouse, v3d.camera);
  const hits = v3d.raycaster.intersectObjects(v3d.targets);
  const tip = $("v3d_tooltip");
  if (hits.length) {
    const t = hits[0].object.userData.target;
    tip.innerHTML = "<b>" + t.nature_label + "</b><br>Profondeur " +
      (t.depth_m != null ? t.depth_m + " m" : "n/d (analyse de surface)") +
      " \u2014 taille " + t.size_m + " m" +
      (t.volume_m3 != null ? " \u2014 volume " + t.volume_m3 + " m\u00b3" : "") +
      "<br>Confiance " + t.confidence_pct + "%" +
      (t.geometrie_pct != null
        ? "<br>G\u00e9om\u00e9trie r\u00e9guli\u00e8re " + t.geometrie_pct + "%"
        : "");
    tip.style.left = (e.clientX - rect.left + 14) + "px";
    tip.style.top = (e.clientY - rect.top + 10) + "px";
    tip.classList.remove("hidden");
  } else {
    tip.classList.add("hidden");
  }
}

function draw3D() {
  const canvas = $("v3d_canvas");
  if (!canvas) return;
  if (!init3D()) { clearV3DLabels(); return; }
  resize3D();
  build3DScene();
  render3D();
}

/* ------------------------------------------------------------------ */
/* Commander : alertes, grille tactique, super-resolution, fenetre     */
/* ------------------------------------------------------------------ */

const ALERT_COLORS = { elevee: "#ef4444", moyenne: "#f59e0b",
                       "a confirmer": "#a78bfa" };

function renderTomoAlert() {
  const el = $("tomo_alert");
  const targets = (state.tomo && state.tomo.targets) || [];
  const alerts = targets.filter((t) => t.alert ||
    ["cavite", "metal_ferreux", "metal_non_ferreux"].includes(t.nature));
  if (!alerts.length) { el.classList.add("hidden"); el.innerHTML = ""; return; }
  el.classList.remove("hidden");
  el.innerHTML = "<h3>\u{1F6A8} Fiche d'alerte automatique \u2014 "
    + alerts.length + " cible(s) \u00e0 v\u00e9rifier sur le terrain</h3>"
    + alerts.map((t) => `
      <div class="alert-item">
        <div class="alert-head">
          <b>${t.nature_label}</b>
          <span class="alert-chip" style="background:${ALERT_COLORS[t.alert_level] || "#64748b"}22;border-color:${ALERT_COLORS[t.alert_level] || "#64748b"}">
            ${t.alert_level || "\u00e0 confirmer"}</span>
          <span>${t.confidence_pct}% de confiance</span>
        </div>
        <div class="hint">${t.morphologie || ""} \u2014 profondeur ${t.depth_m} m,
          dimensions ~${t.size_m} m, volume ~${t.volume_m3} m\u00b3
          ${t.geo ? "\u2014 " + t.geo.lat.toFixed(6) + ", " + t.geo.lon.toFixed(6) : ""}</div>
        <ul>${(t.recommandations || []).map((r) => "<li>" + r + "</li>").join("")}</ul>
      </div>`).join("");
}

function drawTacticalGrid() {
  if (!mapState.ready) return;
  mapState.tacticalLayer.clearLayers();
  const targets = (state.tomo && state.tomo.targets) || [];
  const top = targets.slice(0, 3);
  for (let i = 0; i < top.length; i++) {
    const t = top[i];
    const tac = t.tactical || (t.geo
      ? { spacing_m: 5, points: [
          { role: "centre", lat: t.geo.lat, lon: t.geo.lon }] }
      : null);
    if (!tac) continue;
    const pts = tac.points;
    const byRole = {};
    pts.forEach((p) => { byRole[p.role] = p; });
    if (byRole.nord && byRole.sud) {
      L.polyline([[byRole.nord.lat, byRole.nord.lon],
                  [byRole.sud.lat, byRole.sud.lon]],
        { color: "#fbbf24", weight: 1.5, dashArray: "4 4" })
        .addTo(mapState.tacticalLayer);
    }
    if (byRole.est && byRole.ouest) {
      L.polyline([[byRole.est.lat, byRole.est.lon],
                  [byRole.ouest.lat, byRole.ouest.lon]],
        { color: "#fbbf24", weight: 1.5, dashArray: "4 4" })
        .addTo(mapState.tacticalLayer);
    }
    pts.forEach((p) => {
      const isCenter = p.role === "centre";
      L.circleMarker([p.lat, p.lon], {
        radius: isCenter ? 6 : 4, color: "#fbbf24", weight: 2,
        fillColor: isCenter ? "#f59e0b" : "#0b1220", fillOpacity: 0.9,
      }).bindTooltip("W" + (i + 1) + " " + p.role.toUpperCase()
        + " \u2014 " + p.lat.toFixed(6) + ", " + p.lon.toFixed(6)
        + " (" + (tac.spacing_m || 5) + " m)")
        .addTo(mapState.tacticalLayer);
    });
  }
}

async function runSuperRes() {
  if (!state.tomo || !state.tomo.id) {
    setStatus("Lancez d'abord un scan orbital");
    return;
  }
  try {
    setStatus("AI Super-R\u00e9solution 4x en cours\u2026", true);
    const sr = await api("/api/commander/superres", {
      method: "POST",
      body: JSON.stringify({ orb_id: state.tomo.id, factor: 4 }),
    });
    state.sr = sr;
    $("sr_compare").classList.remove("hidden");
    $("sr_wipe").value = 50;
    drawSRComparator();
    setStatus("Super-r\u00e9solution 4x : nettet\u00e9 + " + sr.gain_pct + "% ("
      + sr.n_before.nx + "\u00d7" + sr.n_before.nz + " \u2192 "
      + sr.n_after.nx + "\u00d7" + sr.n_after.nz + ")");
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

function srColor(q) {
  const t = Math.max(0, Math.min(255, q)) / 255;
  return [Math.round(255 * Math.min(1, Math.max(0, 1.6 * t - 0.3))),
          Math.round(255 * Math.min(1, Math.max(0, 1.8 * t))),
          Math.round(255 * Math.min(1, Math.max(0, 1.4 - 1.8 * t)))];
}

function drawSRComparator() {
  const sr = state.sr;
  if (!sr) return;
  const canvas = $("sr_canvas");
  const nx = sr.n_after.nx, nz = sr.n_after.nz;
  canvas.width = nx; canvas.height = nz;
  const ctx = canvas.getContext("2d");
  const img = ctx.createImageData(nx, nz);
  const wipe = (parseInt($("sr_wipe").value, 10) / 100) * nx;
  const bnx = sr.n_before.nx, bnz = sr.n_before.nz;
  for (let j = 0; j < nz; j++) {
    const bj = Math.min(bnz - 1, Math.floor(j * bnz / nz));
    for (let i = 0; i < nx; i++) {
      const k = j * nx + i;
      const q = i < wipe
        ? sr.before_flat[bj * bnx + Math.min(bnx - 1, Math.floor(i * bnx / nx))]
        : sr.after_flat[k];
      const rgb = srColor(q);
      img.data[k * 4] = rgb[0]; img.data[k * 4 + 1] = rgb[1];
      img.data[k * 4 + 2] = rgb[2]; img.data[k * 4 + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  const pct = parseInt($("sr_wipe").value, 10);
  $("sr_wipe_line").style.left = pct + "%";
  $("sr_metrics").textContent = sr.method
    + " \u2014 \u00e9nergie de contours : " + sr.energy_before + " \u2192 "
    + sr.energy_after + " (gain + " + sr.gain_pct + "%)"
    + " \u2014 entr\u00e9es : " + sr.inputs.join(", ");
}

async function runScanWindow() {
  try {
    setStatus("Analyse des conditions orbitales\u2026", true);
    const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
    const terrain = $("orb_terrain").value || "sol_aride";
    const sw = await api("/api/commander/scan_window?lat=" + lat
      + "&lon=" + lon + "&terrain=" + encodeURIComponent(terrain));
    state.scanwin = sw;
    renderScanWin(sw);
    if (sw.status === "ok") {
      setStatus("Fen\u00eatre de scan : indice de p\u00e9n\u00e9trabilit\u00e9 "
        + sw.current.index + "% \u2014 " + sw.current.verdict);
    } else {
      setStatus("Conditions orbitales indisponibles : " + (sw.error || "?"));
    }
  } catch (err) {
    setStatus("Erreur : " + err.message);
  }
}

function renderScanWin(sw) {
  const el = $("scanwin");
  if (!sw || sw.status !== "ok") {
    el.classList.remove("hidden");
    el.innerHTML = "<h3>\u{1F9CA} Fen\u00eatre optimale de scan orbital</h3>"
      + "<p class=\"hint\">Donn\u00e9es indisponibles : "
      + (sw && sw.error ? sw.error : "?")
      + " (connexion Internet requise)</p>";
    return;
  }
  const idx = sw.current.index;
  const col = idx >= 75 ? "#22c55e" : idx >= 55 ? "#f59e0b"
            : idx >= 35 ? "#f97316" : "#ef4444";
  const f = sw.current.factors;
  el.classList.remove("hidden");
  el.innerHTML = "<h3>\u{1F9CA} Fen\u00eatre optimale de scan orbital (donn\u00e9es r\u00e9elles Open-Meteo)</h3>"
    + "<div class=\"scanwin-gauge\">"
    + "<span class=\"scanwin-index\" style=\"color:" + col + "\">" + idx + "%</span>"
    + "<span class=\"scanwin-verdict\">" + sw.current.verdict + "</span></div>"
    + "<div class=\"scanwin-factors\">"
    + "<span>Humidit\u00e9 du sol : " + f.soil_moisture_pct + " %</span>"
    + "<span>Pluie 72 h : " + f.precip_72h_mm + " mm</span>"
    + "<span>Pluie 24 h (pr\u00e9vu) : " + f.precip_24h_mm + " mm</span>"
    + "<span>Amplitude thermique jour/nuit : " + f.thermal_amplitude_c + " K</span>"
    + "<span>Score SAR : " + f.sar_score + " / thermique : " + f.thermal_score
    + " / m\u00e9t\u00e9o : " + f.weather_score + "</span></div>"
    + (sw.best_day ? "<div class=\"scanwin-best\">\u{1F4C5} Meilleur jour (7 jours) : <b>"
        + sw.best_day.date + "</b> \u2014 indice " + sw.best_day.index
        + "%, pluie " + sw.best_day.precip_mm + " mm, amplitude "
        + sw.best_day.amplitude_c + " K</div>" : "")
    + "<ul>" + sw.current.advice.map((a) => "<li>" + a + "</li>").join("") + "</ul>";
}

function signatureChartCanvas() {
  const targets = (state.tomo && state.tomo.targets) || [];
  if (!targets.length) return null;
  const metrics = [
    ["Z-score max", (t) => t.measured.z_score_max || 0],
    ["G\u00e9om\u00e9trie r\u00e9guli\u00e8re (%)", (t) => t.geometrie_pct || 0],
    ["Concordance canaux (%)",
      (t) => Math.round((t.measured.concordance_canaux || 0) * 100)],
  ];
  const c = document.createElement("canvas");
  c.width = 900; c.height = 70 + targets.length * 90;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#0b1220"; ctx.fillRect(0, 0, c.width, c.height);
  const norm = metrics.map(([, get]) => {
    const vals = targets.map(get).map(Math.abs);
    return Math.max(1e-6, ...vals);
  });
  ctx.font = "13px sans-serif";
  targets.forEach((t, ti) => {
    const y0 = 50 + ti * 90;
    ctx.fillStyle = "#e2e8f0";
    ctx.fillText(t.nature_label.slice(0, 52) + " (conf. "
      + t.confidence_pct + "%)", 10, y0);
    metrics.forEach(([label, get], mi) => {
      const v = get(t);
      const w = (Math.abs(v) / norm[mi]) * 380;
      const x0 = 200, yy = y0 + 16 + mi * 15;
      ctx.fillStyle = v >= 0 ? "#38bdf8" : "#ef4444";
      ctx.fillRect(x0, yy, Math.max(2, w), 9);
      ctx.fillStyle = "#94a3b8";
      ctx.fillText(label + " : " + v, 590, yy + 9);
    });
  });
  return c;
}

function dataSourceLabel() {
  const s = state.satellite && state.satellite.sentinel;
  if (s && s.source) return s.source + " (Sentinel-2 r\u00e9el)";
  if (state.satellite) {
    return "couches satellitaires d\u00e9terministes + donn\u00e9es r\u00e9elles ouvertes "
      + "(Open-Meteo / NASA POWER / WMM-2025)";
  }
  return "simulation locale";
}

async function buildPdfReport() {
  const ctor = window.jspdf && window.jspdf.jsPDF;
  if (!ctor) {
    setStatus("jsPDF non charg\u00e9 (connexion Internet requise pour le PDF)");
    return;
  }
  if (!state.tomo) {
    setStatus("Lancez d'abord un scan orbital");
    return;
  }
  try {
    setStatus("G\u00e9n\u00e9ration du rapport PDF avec images\u2026", true);
    const doc = new ctor({ unit: "pt", format: "a4" });
    const W = doc.internal.pageSize.getWidth();
    const M = 40;
    const CW = W - 2 * M;
    let y = M;

    doc.setFontSize(17);
    doc.text("GeoDetect \u2014 Rapport d'analyse complet", M, y); y += 20;
    doc.setFontSize(9);
    doc.text("G\u00e9n\u00e9r\u00e9 le " + new Date().toLocaleString("fr-FR")
      + " \u2014 GeoDetect AI Super-Resolution & Tactical Field Commander", M, y);
    y += 16;

    const lat = parseFloat($("lat").value), lon = parseFloat($("lon").value);
    let conv = null;
    try {
      conv = await api("/api/geo/convert?text="
        + encodeURIComponent(lat + "," + lon));
    } catch (_) { conv = null; }
    const radius = $("radius_km").value;
    const metaLines = [
      "Coordonn\u00e9es d\u00e9cimales : " + lat.toFixed(6) + ", " + lon.toFixed(6),
      "DMS : " + (conv ? conv.dms : "n/d"),
      "UTM : " + (conv && conv.utm ? conv.utm.label : "n/d"),
      "Rayon d'\u00e9tude : " + radius + " km",
      "Source des donn\u00e9es : " + dataSourceLabel(),
      "Mode de ciblage : " + (state.tomo.prospection_mode_label || "-")
        + " \u2014 terrain : " + (state.tomo.terrain_label || "-")
        + " \u2014 bande SAR : " + (state.tomo.band_label || "-"),
      "P\u00e9n\u00e9tration orbitale : SAR "
        + state.tomo.penetration.sar_m + " m, thermique "
        + state.tomo.penetration.thermal_m + " m, gravimag "
        + state.tomo.penetration.gravmag_m + " m",
    ];
    if (state.scanwin && state.scanwin.status === "ok") {
      metaLines.push("Indice de p\u00e9n\u00e9trabilit\u00e9 orbitale : "
        + state.scanwin.current.index + "% \u2014 "
        + state.scanwin.current.verdict
        + (state.scanwin.best_day
          ? " \u2014 meilleur jour : " + state.scanwin.best_day.date : ""));
    }
    metaLines.push("Constat : " + (state.tomo.conclusion ||
      (state.tomo.targets.length ? "anomalies d\u00e9tect\u00e9es"
        : "0 anomalie d\u00e9tect\u00e9e \u2014 Terrain naturel homog\u00e8ne")));
    metaLines.forEach((l) => { doc.text(l, M, y); y += 13; });

    if (state.tomo.blocked) {
      y += 8;
      doc.setFontSize(12); doc.setTextColor(190, 30, 30);
      doc.text("SCAN BLOQU\u00c9 : " + state.tomo.message, M, y);
      doc.setTextColor(0); y += 14; doc.setFontSize(9);
      (state.tomo.reasons || []).forEach((r) => {
        const wrapped = doc.splitTextToSize("\u2022 " + r, CW);
        wrapped.forEach((wl) => { doc.text(wl, M, y); y += 11; });
      });
    }

    const alerts = state.tomo.targets.filter((t) => t.alert);
    if (alerts.length) {
      y += 8;
      doc.setFontSize(12); doc.setTextColor(190, 30, 30);
      doc.text("FICHE D'ALERTE \u2014 " + alerts.length
        + " cible(s) \u00e0 v\u00e9rifier (cavit\u00e9 / m\u00e9tal)", M, y);
      doc.setTextColor(0); y += 14; doc.setFontSize(9);
      alerts.forEach((t, i) => {
        doc.text((i + 1) + ". " + t.nature_label + " \u2014 "
          + (t.morphologie || "") + " \u2014 prof. "
          + (t.depth_m != null ? t.depth_m + " m" : "n/d")
          + " \u2014 dim. " + t.size_m + " m \u2014 confiance "
          + t.confidence_pct + "%", M, y); y += 12;
      });
      doc.setFontSize(10);
    }

    if (!state.tomo.targets.length) {
      y += 10;
      doc.setFontSize(12);
      doc.text("Constat : " + (state.tomo.conclusion ||
        "0 anomalie d\u00e9tect\u00e9e \u2014 Terrain naturel homog\u00e8ne"), M, y);
      y += 14;
      doc.setFontSize(9);
      const note = doc.splitTextToSize(
        "Analyse statistique Z-score (seuil > " + (state.tomo.z_threshold || 2.8)
        + ", confiance \u2265 " + (state.tomo.confidence_min || 75)
        + "%) sur donn\u00e9es r\u00e9elles uniquement \u2014 aucune donn\u00e9e "
        + "al\u00e9atoire n'est utilis\u00e9e par le moteur de d\u00e9tection.", CW);
      note.forEach((wl) => { doc.text(wl, M, y); y += 11; });
    } else {
      y += 10;
      doc.setFontSize(12);
      doc.text("Anomalies d\u00e9tect\u00e9es (" + state.tomo.targets.length + ")", M, y);
      y += 14;
      const cols = ["#", "Nature", "Forme", "Prof. (m)", "Dim. (m)",
                    "Vol. (m3)", "Z max", "Conf."];
      const cwid = [20, 128, 66, 44, 44, 44, 40, 46];
      let x = M;
      doc.setFontSize(8);
      cols.forEach((c, i) => { doc.text(c, x, y); x += cwid[i]; });
      y += 4;
      doc.setDrawColor(120);
      doc.line(M, y, M + cwid.reduce((a, b) => a + b, 0), y); y += 11;
      state.tomo.targets.forEach((t, i) => {
        x = M;
        const m = t.measured || {};
        const row = [String(i + 1), t.nature_label.slice(0, 36), t.forme,
                     t.depth_m != null ? String(t.depth_m) : "n/d",
                     String(t.size_m),
                     t.volume_m3 != null ? String(t.volume_m3) : "n/d",
                     m.z_score_max != null ? String(m.z_score_max) : "n/d",
                     t.confidence_pct + "%"];
        row.forEach((cell, ci) => { doc.text(cell, x, y); x += cwid[ci]; });
        y += 12;
      });

      doc.setFontSize(9);
      y += 8;
      doc.text("Recommandations techniques d'intervention :", M, y); y += 13;
      state.tomo.targets.slice(0, 4).forEach((t) => {
        doc.text("- " + t.nature_label + " ("
          + (t.depth_m != null ? "prof. " + t.depth_m + " m" : "prof. n/d")
          + ") :", M, y);
        y += 11;
        (t.recommandations || []).forEach((r) => {
          const wrapped = doc.splitTextToSize("  \u2022 " + r, CW);
          wrapped.forEach((wl) => { doc.text(wl, M, y); y += 11; });
        });
        y += 3;
      });
    }

    const addImagePage = (title, dataUrl, capH) => {
      doc.addPage();
      doc.setFontSize(12);
      doc.text(title, M, 50);
      if (dataUrl) {
        const h = Math.min(capH || 620, 680);
        doc.addImage(dataUrl, "JPEG", M, 62, CW, h);
      } else {
        doc.setFontSize(9);
        doc.text("Capture indisponible.", M, 80);
      }
    };

    let mapUrl = null;
    try {
      const mc = await html2canvas($("map-holder"),
        { useCORS: true, scale: 1.5, backgroundColor: "#0b1220",
          logging: false });
      mapUrl = mc.toDataURL("image/jpeg", 0.85);
    } catch (_) { mapUrl = null; }
    const mh = $("map-holder");
    addImagePage("Carte satellite \u2014 cible + grille tactique + rayon d'\u00e9tude",
      mapUrl, CW * (mh.clientHeight / Math.max(1, mh.clientWidth)));

    let tomoUrl = null;
    try {
      const tc = $("tomo_canvas");
      if (tc && tc.width) tomoUrl = tc.toDataURL("image/jpeg", 0.9);
    } catch (_) { tomoUrl = null; }
    addImagePage("Coupe tomographique 2D (scan orbital)", tomoUrl, 300);

    let v3Url = null;
    try {
      const vc = $("v3d_canvas");
      if (vc && vc.width && v3d.ready) v3Url = vc.toDataURL("image/jpeg", 0.9);
    } catch (_) { v3Url = null; }
    addImagePage("Vue 3D du sous-sol (cube g\u00e9ologique + cibles)", v3Url, 300);

    const sigCanvas = signatureChartCanvas();
    addImagePage("Signatures physiques des cibles",
      sigCanvas ? sigCanvas.toDataURL("image/jpeg", 0.9) : null, 420);

    doc.addPage();
    doc.setFontSize(12);
    doc.text("Grille tactique de v\u00e9rification terrain (5 waypoints par cible)", M, 50);
    doc.setFontSize(8);
    let ty = 70;
    state.tomo.targets.slice(0, 3).forEach((t, i) => {
      doc.setFontSize(9);
      doc.text("Cible #" + (i + 1) + " \u2014 " + t.nature_label
        + " (confiance " + t.confidence_pct + "%)", M, ty); ty += 12;
      doc.setFontSize(8);
      (t.tactical ? t.tactical.points : []).forEach((p) => {
        doc.text("  " + p.role.toUpperCase() + " : " + p.lat.toFixed(6)
          + ", " + p.lon.toFixed(6), M, ty); ty += 11;
      });
      ty += 8;
    });
    doc.setFontSize(8);
    doc.setTextColor(110);
    doc.text("Waypoints inclus dans les exports KML (Google Earth) et GPX (GPS mobile).",
      M, ty + 6);

    doc.save("geodetect_rapport_complet.pdf");
    setStatus("Rapport PDF complet g\u00e9n\u00e9r\u00e9 (images + tableaux + recommandations)");
  } catch (err) {
    setStatus("Erreur PDF : " + err.message);
  }
}

function bindCommander() {
  $("btn_pdf").addEventListener("click", buildPdfReport);
  $("btn_superres").addEventListener("click", runSuperRes);
  $("btn_scanwin").addEventListener("click", runScanWindow);
  $("sr_wipe").addEventListener("input", drawSRComparator);
  $("btn_search").addEventListener("click", runMapSearch);
  $("map_search").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runMapSearch();
  });
  $("btn_fullscreen").addEventListener("click", toggleMapFullscreen);
  document.addEventListener("fullscreenchange", () => {
    const holder = $("map-holder");
    const fs = document.fullscreenElement === holder;
    holder.classList.toggle("is-fullscreen", fs);
    if (window.map && mapState.ready) setTimeout(() => mapState.map.invalidateSize(), 120);
  });
}

function toggleMapFullscreen() {
  const holder = $("map-holder");
  if (document.fullscreenElement) {
    document.exitFullscreen();
  } else if (holder.requestFullscreen) {
    holder.requestFullscreen();
  }
}

async function runMapSearch() {
  const q = ($("map_search").value || "").trim();
  if (!q) return;
  try {
    setStatus("Recherche : " + q + "…", true);
    try {
      const conv = await api("/api/geo/convert?text="
        + encodeURIComponent(q));
      setSite(conv.lat, conv.lon, { zoom: 15 });
      setStatus("Coordonnées reconnues : " + conv.dms);
      return;
    } catch (_) {}
    const res = await fetch("https://nominatim.openstreetmap.org/search"
      + "?format=json&limit=1&accept-language=fr&q="
      + encodeURIComponent(q));
    const hits = await res.json();
    if (!hits.length) {
      setStatus("Lieu introuvable : " + q);
      return;
    }
    const hit = hits[0];
    setSite(parseFloat(hit.lat), parseFloat(hit.lon), { zoom: 14 });
    setStatus("Lieu trouvé : " + hit.display_name.split(",").slice(0, 3).join(","));
  } catch (err) {
    setStatus("Erreur de recherche : " + err.message);
  }
}


init();
