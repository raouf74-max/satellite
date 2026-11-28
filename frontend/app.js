/* GeoDetect — tableau de bord interactif */
"use strict";

const state = {
  survey: null,       // payload complet de la prospection
  detections: null,   // {gpr, magnetic, fused}
  summary: null,
  detectionSeconds: null,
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
}

function bindActions() {
  $("btn_survey").addEventListener("click", runSurvey);
  $("btn_detect").addEventListener("click", runDetect);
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
  if (state.detections) renderTable();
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
  const fused = state.detections.fused || [];
  fused.forEach((d, i) => {
    const tr = document.createElement("tr");
    const cls = d.type === "vide" ? "void" : d.type === "metal" ? "metal" : "other";
    const confPct = Math.round(d.confidence * 100);
    tr.innerHTML = `
      <td>${i + 1}</td>
      <td><span class="badge ${cls}">${d.type_label || d.type}</span></td>
      <td>${d.x_m}</td>
      <td>${d.y_m ?? "—"}</td>
      <td>${d.z_m}</td>
      <td><span class="conf-bar"><span style="width:${confPct}%"></span></span>${confPct}%</td>
      <td>${(d.methods || []).join(" + ")}</td>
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
