// patient.js — single-patient detail page: summary tiles, active
// alerts for this patient, and a vitals history table.

const params = new URLSearchParams(location.search);
const PATIENT_ID = params.get("id");

function apiUrl(path) {
  return path;
}

function wsUrl() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}/ws`;
}

function fmt(value, digits = 0) {
  if (value === null || value === undefined) return "--";
  return Number(value).toFixed(digits);
}

function fmtTime(iso) {
  return new Date(iso).toLocaleTimeString();
}

// Same trace-building approach as ward.js's card sparklines, reused
// here per-vital across a longer history window for the detail view.
function buildSparkline(values, colorVar) {
  const width = 200;
  const height = 40;
  const pad = 3;

  if (!values || values.length < 2) {
    return `<line x1="0" y1="${height / 2}" x2="${width}" y2="${height / 2}" stroke="${colorVar}" stroke-dasharray="2 4" opacity="0.25" />`;
  }

  const clean = values.filter((v) => v != null);
  if (clean.length < 2) return "";

  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const range = max - min || 1;

  const points = clean.map((v, i) => {
    const x = (i / (clean.length - 1)) * width;
    const y = height - pad - ((v - min) / range) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return `<polyline points="${points.join(" ")}" fill="none" stroke="${colorVar}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" />`;
}

let latestHistory = []; // populated by loadHistory(), used for sparklines
let currentPatient = null; // populated by loadPatient(), used by the discharge-summary editor

function trendProjectionDisplay(vitals) {
  const p2 = vitals.trend_projected_news2_2h;
  const p6 = vitals.trend_projected_news2_6h;
  if (p2 == null && p6 == null) return "Insufficient history";
  const arrow = { worsening: "&uarr;", improving: "&darr;", stable: "&rarr;" }[vitals.trend_direction] || "";
  return `${p2 ?? "--"} / ${p6 ?? "--"} ${arrow}`;
}

function trendDirectionColorClass(direction) {
  return { worsening: "vital-bp-color", improving: "vital-hr-color", stable: "" }[direction] || "";
}

function renderSummary(vitals) {
  const grid = document.getElementById("summaryGrid");
  if (!vitals) {
    grid.innerHTML = `<div class="summary-tile"><div class="label">No data yet</div></div>`;
    return;
  }

  // history is newest-first from the API; reverse for chronological
  // left-to-right traces, matching how a real monitor reads.
  const chron = [...latestHistory].reverse();
  const trace = (field, colorVar) => buildSparkline(chron.map((h) => h[field]), colorVar);

  const tiles = [
    ["Heart Rate", `${fmt(vitals.heart_rate)} bpm`, "vital-hr-color", trace("heart_rate", "var(--vital-hr)")],
    ["SpO2", `${fmt(vitals.spo2)}%`, "vital-spo2-color", trace("spo2", "var(--vital-spo2)")],
    ["Resp Rate", `${fmt(vitals.resp_rate)}/min`, "vital-resp-color", trace("resp_rate", "var(--vital-resp)")],
    ["Temperature", `${fmt(vitals.temperature, 1)}°C`, "vital-temp-color", trace("temperature", "var(--vital-temp)")],
    ["Systolic BP", `${fmt(vitals.systolic_bp)} mmHg`, "vital-bp-color", trace("systolic_bp", "var(--vital-bp)")],
    ["NEWS2 Score", `${vitals.news2_score ?? "--"}`, "", ""],
    ["ML Risk", vitals.ml_risk_score != null ? `${(vitals.ml_risk_score * 100).toFixed(0)}%` : "--", "", ""],
    ["Trend (2h / 6h)", trendProjectionDisplay(vitals), trendDirectionColorClass(vitals.trend_direction), ""],
  ];
  grid.innerHTML = tiles
    .map(
      ([label, value, colorClass, sparkline]) => `
      <div class="summary-tile">
        <div class="label">${label}</div>
        <div class="value ${colorClass}">${value}</div>
        ${sparkline ? `<svg class="trace-strip" viewBox="0 0 200 40" preserveAspectRatio="none" style="margin-top:8px;margin-bottom:0;">${sparkline}</svg>` : ""}
      </div>
    `
    )
    .join("");
}

function renderAlerts(alerts) {
  const el = document.getElementById("alertsList");
  const forPatient = alerts.filter((a) => a.patient_id === PATIENT_ID);
  if (forPatient.length === 0) {
    el.innerHTML = `<div class="no-alerts">No active alerts.</div>`;
    return;
  }
  const user = getStoredUser();
  el.innerHTML = forPatient
    .map((a) => {
      const sevClass = a.severity === "critical" ? "alert-severity-critical" : "alert-severity-warning";
      const sourceLabel = alertSourceLabel(a.source);
      const ackControl = canAcknowledgeAlerts(user?.role)
        ? `<button data-ack-id="${a.id}">Acknowledge</button>`
        : `<span class="ack-disabled-note">View only</span>`;
      return `
        <div class="alert-row">
          <span class="${sevClass}">${a.severity.toUpperCase()}</span>
          <span>${a.message}</span>
          <span style="color:#888;font-size:0.8rem;">${sourceLabel}</span>
          ${ackControl}
        </div>
      `;
    })
    .join("");

  el.querySelectorAll("[data-ack-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await authFetch(apiUrl(`/api/alerts/${btn.dataset.ackId}/acknowledge`), { method: "POST" });
      if (res.status === 403) {
        alert("Your role does not have permission to acknowledge alerts.");
      }
      loadAlerts();
    });
  });
}

function renderHistory(history) {
  const body = document.getElementById("historyBody");
  body.innerHTML = history
    .map(
      (v) => `
      <tr>
        <td>${fmtTime(v.timestamp)}</td>
        <td>${fmt(v.heart_rate)}</td>
        <td>${fmt(v.spo2)}</td>
        <td>${fmt(v.resp_rate)}</td>
        <td>${fmt(v.temperature, 1)}</td>
        <td>${fmt(v.systolic_bp)}</td>
        <td>${v.news2_score ?? "--"}</td>
        <td>${v.ml_risk_score != null ? (v.ml_risk_score * 100).toFixed(0) + "%" : "--"}</td>
      </tr>
    `
    )
    .join("");
}

async function loadReports() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/reports`));
  if (res.status === 403) {
    document.getElementById("reportsSection").classList.add("hidden");
    return;
  }
  const reports = await res.json();
  renderReportsUploadArea();
  renderReportsList(reports);
}

function renderReportsUploadArea() {
  const user = getStoredUser();
  const area = document.getElementById("reportsUploadArea");
  if (user?.role !== "nurse") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload">
      <input type="file" id="reportFileInput" accept="image/*" capture="environment" />
      <button id="reportUploadBtn">Upload &amp; Run OCR</button>
      <span id="reportUploadStatus" style="font-family:var(--font-mono);font-size:0.78rem;color:var(--text-muted);"></span>
    </div>
  `;

  document.getElementById("reportUploadBtn").addEventListener("click", async () => {
    const input = document.getElementById("reportFileInput");
    const statusEl = document.getElementById("reportUploadStatus");
    if (!input.files || input.files.length === 0) {
      statusEl.textContent = "Choose a photo first.";
      return;
    }

    const btn = document.getElementById("reportUploadBtn");
    btn.disabled = true;
    statusEl.textContent = "Uploading and running OCR (a few seconds)…";

    const formData = new FormData();
    formData.append("file", input.files[0]);

    try {
      const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/reports`), {
        method: "POST",
        body: formData, // NOTE: don't set Content-Type manually -- the
                        // browser needs to set the multipart boundary itself
      });
      if (!res.ok) {
        statusEl.textContent = "Upload failed.";
      } else {
        statusEl.textContent = "Done.";
        input.value = "";
        loadReports();
      }
    } catch (e) {
      statusEl.textContent = "Could not reach the server.";
    } finally {
      btn.disabled = false;
    }
  });
}

function renderReportsList(reports) {
  const list = document.getElementById("reportsList");
  if (reports.length === 0) {
    list.innerHTML = `<div class="no-alerts">No diagnostic reports uploaded yet.</div>`;
    return;
  }

  list.innerHTML = reports
    .map((r) => {
      const statusClass = `ocr-status-${r.ocr_status}`;
      let body;
      if (r.ocr_status === "completed") {
        body = `<div class="report-ocr-text">${(r.ocr_text || "(no text detected)").replace(/</g, "&lt;")}</div>`;
      } else if (r.ocr_status === "pending") {
        body = `<div class="report-ocr-text">Processing…</div>`;
      } else {
        body = `<div class="report-ocr-text" style="color:var(--risk-high);">OCR failed: ${(r.ocr_error || "unknown error").replace(/</g, "&lt;")}</div>`;
      }
      return `
        <div class="report-card">
          <div class="report-card-header">
            <span>Uploaded by ${r.uploaded_by_name} &middot; ${fmtTime(r.created_at)}</span>
            <span class="${statusClass}">${r.ocr_status.toUpperCase()}</span>
          </div>
          ${body}
          <img class="report-thumb" data-report-id="${r.id}" alt="Report photo (click to load)" />
        </div>
      `;
    })
    .join("");

  // Images are loaded via authenticated fetch + blob URL rather than a
  // plain <img src="...">, since the image endpoint requires a bearer
  // token that a plain <img> tag can't send.
  list.querySelectorAll(".report-thumb").forEach((img) => {
    authFetch(apiUrl(`/api/reports/${img.dataset.reportId}/image`))
      .then((res) => res.blob())
      .then((blob) => {
        img.src = URL.createObjectURL(blob);
      })
      .catch(() => {
        img.alt = "Could not load image";
      });
  });
}

async function loadOrders() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/orders`));
  if (res.status === 403) return;
  const orders = await res.json();
  renderOrdersCreateArea();
  renderOrdersList(orders);
}

function renderOrdersCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("ordersCreateArea");
  if (user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="orderType" class="login-input" style="max-width:160px;">
          <option value="lab">Lab</option>
          <option value="radiology">Radiology</option>
        </select>
        <input type="text" id="orderTestName" placeholder="Test name (e.g. CBC, Chest X-ray)" class="login-input" style="flex:1; min-width:200px;" />
        <select id="orderPriority" class="login-input" style="max-width:140px;">
          <option value="routine">Routine</option>
          <option value="urgent">Urgent</option>
          <option value="stat">STAT</option>
        </select>
      </div>
      <div id="labFields" style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <select id="orderSampleType" class="login-input" style="max-width:160px;">
          <option value="">Sample type</option>
          <option value="blood">Blood</option>
          <option value="urine">Urine</option>
          <option value="sputum">Sputum</option>
          <option value="stool">Stool</option>
          <option value="other">Other</option>
        </select>
        <input type="text" id="orderContainerType" placeholder="Container/tube type" class="login-input" style="max-width:180px;" />
      </div>
      <div id="radiologyFields" style="display:none; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <select id="orderModality" class="login-input" style="max-width:150px;">
          <option value="">Modality</option>
          <option value="x-ray">X-ray</option>
          <option value="ct">CT</option>
          <option value="mri">MRI</option>
          <option value="ultrasound">Ultrasound</option>
        </select>
        <input type="text" id="orderBodyRegion" placeholder="Body region / view" class="login-input" style="max-width:180px;" />
        <label style="display:flex; align-items:center; gap:6px; font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
          <input type="checkbox" id="orderContrast" /> Contrast required
        </label>
        <input type="text" id="orderContraindications" placeholder="Contraindications (renal function, allergies)" class="login-input" style="flex:1; min-width:200px;" />
        <input type="date" id="orderCompareDate" title="Compare with prior study from" class="login-input" style="max-width:170px;" />
      </div>
      <label style="display:flex; align-items:center; gap:6px; margin-top:10px; font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
        <input type="checkbox" id="orderIsRepeat" /> Repeat / re-test (previous result rejected or unclear)
      </label>
      <button id="orderCreateBtn" style="margin-top:10px; max-width:160px;">Place Order</button>
    </div>
  `;

  const toggleFields = () => {
    const isLab = document.getElementById("orderType").value === "lab";
    document.getElementById("labFields").style.display = isLab ? "flex" : "none";
    document.getElementById("radiologyFields").style.display = isLab ? "none" : "flex";
  };
  document.getElementById("orderType").addEventListener("change", toggleFields);
  toggleFields();

  document.getElementById("orderCreateBtn").addEventListener("click", async () => {
    const testName = document.getElementById("orderTestName").value.trim();
    if (!testName) { alert("Enter a test name."); return; }
    const orderType = document.getElementById("orderType").value;
    const payload = {
      order_type: orderType,
      test_name: testName,
      priority: document.getElementById("orderPriority").value,
      is_repeat: document.getElementById("orderIsRepeat").checked,
    };
    if (orderType === "lab") {
      payload.sample_type = document.getElementById("orderSampleType").value || null;
      payload.container_type = document.getElementById("orderContainerType").value.trim() || null;
    } else {
      payload.modality = document.getElementById("orderModality").value || null;
      payload.body_region = document.getElementById("orderBodyRegion").value.trim() || null;
      payload.contrast_required = document.getElementById("orderContrast").checked;
      payload.contrast_contraindications = document.getElementById("orderContraindications").value.trim() || null;
      payload.compare_with_date = document.getElementById("orderCompareDate").value || null;
    }
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/orders`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      document.getElementById("orderTestName").value = "";
      loadOrders();
    } else {
      alert("Could not place order.");
    }
  });
}

function renderOrdersList(orders) {
  const list = document.getElementById("ordersList");
  const user = getStoredUser();
  const canManage = user?.role === "nurse" || user?.role === "doctor";

  if (orders.length === 0) {
    list.innerHTML = `<div class="no-alerts">No orders placed yet.</div>`;
    return;
  }

  list.innerHTML = orders
    .map((o) => {
      let actions = "";
      if (canManage && o.status !== "completed" && o.status !== "cancelled") {
        actions = `
          <div class="order-actions">
            ${o.status === "ordered" ? `<button data-order-action="in_progress" data-order-id="${o.id}" class="bed-btn">Mark In Progress</button>` : ""}
            <button data-order-action="cancel" data-order-id="${o.id}" class="bed-btn bed-btn-danger">Cancel</button>
            <button data-order-action="enter-result" data-order-id="${o.id}" class="bed-btn bed-btn-primary">Enter Result</button>
          </div>
          <div id="resultForm-${o.id}" class="hidden" style="margin-top:8px; display:flex; gap:8px;">
            <input type="text" id="resultText-${o.id}" placeholder="Result text" class="login-input" style="flex:1;" />
            <button data-order-action="submit-result" data-order-id="${o.id}" class="bed-btn bed-btn-primary">Save</button>
          </div>
        `;
      }
      const details = [
        o.sample_type ? `Sample: ${o.sample_type}${o.container_type ? ` (${o.container_type})` : ""}` : null,
        o.modality ? `Modality: ${o.modality}${o.body_region ? ` — ${o.body_region}` : ""}` : null,
        o.contrast_required ? `Contrast required${o.contrast_contraindications ? ` — contraindications: ${o.contrast_contraindications}` : ""}` : null,
        o.compare_with_date ? `Compare with study from ${o.compare_with_date}` : null,
        o.order_type === "lab" ? `Collection: ${(o.collection_status || "not_collected").replace("_", " ")}${o.collected_by ? ` by ${o.collected_by}` : ""}` : null,
        o.order_type === "radiology" && o.performed_by ? `Performed by ${o.performed_by}` : null,
        o.is_repeat ? "⟳ Repeat / re-test" : null,
        o.due_at ? `Due by ${fmtTime(o.due_at)}` : null,
      ].filter(Boolean);

      const flagColors = { normal: "var(--risk-low)", low: "var(--risk-medium)", high: "var(--risk-medium)", critical_low: "var(--risk-high)", critical_high: "var(--risk-high)" };
      const flagBadge = o.abnormal_flag
        ? `<span style="color:${flagColors[o.abnormal_flag] || "var(--text-muted)"}; font-weight:700; margin-left:8px;">${o.abnormal_flag.replace("_", " ").toUpperCase()}</span>`
        : "";

      return `
        <div class="order-card">
          <div class="order-card-header">
            <span>${o.order_type.toUpperCase()} &middot; ${o.test_name} &middot; <span class="order-priority-${o.priority}">${o.priority.toUpperCase()}</span></span>
            <span class="order-status-${o.status}">${o.status.replace("_", " ").toUpperCase()}</span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
            Ordered by ${o.ordered_by_name} &middot; ${fmtTime(o.created_at)}
          </div>
          ${details.length > 0 ? `<div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-muted); margin-top:6px; line-height:1.6;">${details.join(" &middot; ")}</div>` : ""}
          ${o.findings || o.impression ? `
            <div class="order-result-text">
              ${o.findings ? `<strong>Findings:</strong> ${o.findings.replace(/</g, "&lt;")}<br/>` : ""}
              ${o.impression ? `<strong>Impression:</strong> ${o.impression.replace(/</g, "&lt;")}` : ""}
            </div>` : ""}
          ${o.result_text ? `<div class="order-result-text">${o.result_text.replace(/</g, "&lt;")}${o.result_value !== null && o.result_value !== undefined ? ` <strong>(${o.result_value} ${o.result_unit || ""})</strong>` : ""}${flagBadge} <div style="color:var(--text-faint); margin-top:4px;">— ${o.result_entered_by}</div></div>` : ""}
          ${actions}
        </div>
      `;
    })
    .join("");

  list.querySelectorAll("[data-order-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const orderId = btn.dataset.orderId;
      const action = btn.dataset.orderAction;

      if (action === "enter-result") {
        document.getElementById(`resultForm-${orderId}`).classList.toggle("hidden");
        return;
      }
      if (action === "submit-result") {
        const text = document.getElementById(`resultText-${orderId}`).value.trim();
        if (!text) return;
        await authFetch(apiUrl(`/api/orders/${orderId}/result`), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ result_text: text }),
        });
        loadOrders();
        return;
      }
      if (action === "in_progress") {
        await authFetch(apiUrl(`/api/orders/${orderId}/status`), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "in_progress" }),
        });
        loadOrders();
        return;
      }
      if (action === "cancel") {
        if (!confirm("Cancel this order?")) return;
        await authFetch(apiUrl(`/api/orders/${orderId}/status`), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "cancelled" }),
        });
        loadOrders();
      }
    });
  });
}

async function loadMedications() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/medications`));
  if (res.status === 403) return;
  const meds = await res.json();
  renderMedsCreateArea();
  renderMedsList(meds);
}

function renderMedsCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("medsCreateArea");
  if (user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="medName" placeholder="Medicine name" class="login-input" style="flex:1; min-width:160px;" />
        <input type="text" id="medDosage" placeholder="Dosage (e.g. 500mg)" class="login-input" style="max-width:140px;" />
        <select id="medRoute" class="login-input" style="max-width:140px;">
          <option value="oral">Oral</option>
          <option value="IV">IV</option>
          <option value="IM">IM</option>
          <option value="subcutaneous">Subcutaneous</option>
          <option value="topical">Topical</option>
        </select>
        <input type="text" id="medFrequency" placeholder="Frequency (e.g. q6h)" class="login-input" style="max-width:160px;" />
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <select id="medPriority" class="login-input" style="max-width:140px;">
          <option value="routine">Routine</option>
          <option value="urgent">Urgent</option>
          <option value="stat">STAT</option>
        </select>
        <input type="text" id="medScheduledTimes" placeholder="Dose times e.g. 08:00,14:00,20:00 (optional, for MAR)" class="login-input" style="flex:1; min-width:220px;" />
      </div>
      <div style="display:flex; gap:8px; margin-top:8px;">
        <span style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); align-self:center;">Standard timing:</span>
        <button type="button" data-preset="08:00,14:00,20:00,02:00" class="bed-btn" style="font-size:0.72rem; padding:5px 10px;">6-hourly</button>
        <button type="button" data-preset="08:00,14:00,20:00" class="bed-btn" style="font-size:0.72rem; padding:5px 10px;">TDS</button>
        <button type="button" data-preset="08:00,20:00" class="bed-btn" style="font-size:0.72rem; padding:5px 10px;">BD</button>
      </div>
      <button id="medCreateBtn" style="margin-top:10px; max-width:160px;">Order Medication</button>
    </div>
  `;
  area.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("medScheduledTimes").value = btn.dataset.preset;
    });
  });
  document.getElementById("medCreateBtn").addEventListener("click", async () => {
    const payload = {
      medicine_name: document.getElementById("medName").value.trim(),
      dosage: document.getElementById("medDosage").value.trim(),
      route: document.getElementById("medRoute").value,
      frequency: document.getElementById("medFrequency").value.trim(),
      priority: document.getElementById("medPriority").value,
      scheduled_times: document.getElementById("medScheduledTimes").value.trim() || null,
    };
    if (!payload.medicine_name || !payload.dosage || !payload.frequency) {
      alert("Fill in medicine name, dosage, and frequency.");
      return;
    }
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/medications`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      ["medName", "medDosage", "medFrequency", "medScheduledTimes"].forEach((id) => (document.getElementById(id).value = ""));
      loadMedications();
      loadMar();
    } else {
      alert("Could not order medication.");
    }
  });
}

function renderMedsList(meds) {
  const list = document.getElementById("medsList");
  const user = getStoredUser();
  if (meds.length === 0) {
    list.innerHTML = `<div class="no-alerts">No medications ordered yet.</div>`;
    return;
  }
  list.innerHTML = meds
    .map((m) => {
      let action = "";
      if (m.status === "dispensed" && user?.role === "nurse") {
        action = `<button data-admin-id="${m.id}" class="bed-btn bed-btn-primary" style="margin-top:8px;">Mark Administered</button>`;
      }
      return `
        <div class="order-card">
          <div class="order-card-header">
            <span>${m.medicine_name} &middot; ${m.dosage} &middot; ${m.route} &middot; ${m.frequency}</span>
            <span class="order-status-${m.status === "administered" ? "completed" : m.status === "discontinued" ? "cancelled" : "ordered"}">${m.status.toUpperCase()}</span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
            Ordered by ${m.ordered_by_name}
            ${m.dispensed_by ? ` &middot; dispensed by ${m.dispensed_by}` : ""}
            ${m.administered_by ? ` &middot; administered by ${m.administered_by}` : ""}
          </div>
          ${m.pharmacist_notes ? `<div class="order-result-text">${m.pharmacist_notes.replace(/</g, "&lt;")}</div>` : ""}
          ${action}
        </div>
      `;
    })
    .join("");

  list.querySelectorAll("[data-admin-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(apiUrl(`/api/medications/${btn.dataset.adminId}/administer`), { method: "POST" });
      loadMedications();
    });
  });
}

// ---- Specialist referrals ----
async function loadReferrals() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/referrals`));
  if (res.status === 403) return;
  const referrals = await res.json();
  renderReferralsCreateArea();
  renderReferralsList(referrals);
}

function renderReferralsCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("referralsCreateArea");
  if (user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  const specialties = [
    "general_medicine", "cardiology", "neurology", "nephrology",
    "general_surgery", "orthopedics", "pulmonology", "gastroenterology",
  ];
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="refSpecialty" class="login-input" style="max-width:220px;">
          ${specialties.map((s) => `<option value="${s}">${specialtyLabel(s)}</option>`).join("")}
        </select>
        <input type="text" id="refReason" placeholder="Reason for referral" class="login-input" style="flex:1; min-width:200px;" />
      </div>
      <button id="refCreateBtn" style="margin-top:10px; max-width:160px;">Refer Patient</button>
    </div>
  `;
  document.getElementById("refCreateBtn").addEventListener("click", async () => {
    const payload = {
      specialty: document.getElementById("refSpecialty").value,
      reason: document.getElementById("refReason").value.trim(),
    };
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/referrals`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      document.getElementById("refReason").value = "";
      loadReferrals();
    } else {
      alert("Could not create referral.");
    }
  });
}

function renderReferralsList(referrals) {
  const list = document.getElementById("referralsList");
  if (referrals.length === 0) {
    list.innerHTML = `<div class="no-alerts">No referrals yet.</div>`;
    return;
  }
  list.innerHTML = referrals
    .map(
      (r) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${specialtyLabel(r.specialty)}</span>
          <span class="order-status-${r.status === "completed" ? "completed" : r.status === "accepted" ? "in_progress" : "ordered"}">${r.status.toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem; margin-bottom:6px;">${r.reason || ""}</div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
          Referred by ${r.referred_by_name}
          ${r.assigned_doctor_name ? ` &middot; assigned to ${r.assigned_doctor_name}` : ""}
        </div>
        ${r.consultant_notes ? `<div class="order-result-text">${r.consultant_notes.replace(/</g, "&lt;")}</div>` : ""}
      </div>
    `
    )
    .join("");
}


async function loadTreatmentRecord() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/treatments`));
  if (!res.ok) return;
  const rows = await res.json();
  const user = getStoredUser();
  const create = document.getElementById("treatmentCreateArea");
  if (user && ["doctor","nurse","ot","icu","allied_service"].includes(user.role)) {
    create.innerHTML = `<div class="reports-upload" style="display:flex;gap:8px;flex-wrap:wrap;">
      <select id="txType" class="login-input"><option>Medication</option><option>Procedure</option><option>Nursing Care</option><option>Physiotherapy</option><option>Operation</option><option>ICU Care</option><option>Other</option></select>
      <input id="txDescription" class="login-input" placeholder="Treatment given / procedure / intervention" style="min-width:300px;">
      <input id="txOutcome" class="login-input" placeholder="Outcome">
      <button id="txSave">Add Treatment</button></div>`;
    document.getElementById("txSave").onclick = async () => {
      const description=document.getElementById("txDescription").value.trim();
      if(!description) return alert("Enter the treatment.");
      const r=await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/treatments`),{
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({treatment_type:document.getElementById("txType").value,description,
          outcome:document.getElementById("txOutcome").value.trim()||null})
      });
      if(r.ok) loadTreatmentRecord();
    };
  } else create.innerHTML="";
  document.getElementById("treatmentList").innerHTML = rows.length ? rows.map(x=>`
    <div class="order-card"><div class="order-card-header"><span>${x.treatment_type}</span><span>${new Date(x.treatment_date).toLocaleString()}</span></div>
    <div>${x.description}</div><div style="font-family:var(--font-mono);font-size:.75rem;margin-top:6px;">By ${x.performed_by || "--"} · Outcome: ${x.outcome || "--"}</div></div>`).join("") :
    `<div class="no-alerts">No treatment records yet.</div>`;
}

async function renderEnterpriseDischarge(patient) {
  const el=document.getElementById("dischargeSummaryArea");
  if(!el) return;
  const user=getStoredUser();
  const existing=await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/enterprise-discharge-summary`)).then(r=>r.json()).catch(()=>({}));
  if(user?.role !== "doctor") {
    el.innerHTML=existing && existing.discharge_diagnosis ? `<div class="order-card"><b>Discharge diagnosis:</b> ${existing.discharge_diagnosis}<br><b>Condition:</b> ${existing.condition_on_discharge || "--"}<br><b>Follow-up:</b> ${existing.follow_up || "--"}</div>` : "";
    return;
  }
  el.innerHTML=`<div class="reports-upload" style="display:grid;gap:8px;">
    <h3>Structured Discharge Summary</h3>
    <input id="dsDx" class="login-input" placeholder="Discharge diagnosis" value="${existing.discharge_diagnosis||patient.diagnosis||""}">
    <textarea id="dsCourse" class="login-input" placeholder="Hospital course">${existing.hospital_course||""}</textarea>
    <textarea id="dsTreat" class="login-input" placeholder="Treatments given">${existing.treatments_given||""}</textarea>
    <textarea id="dsProc" class="login-input" placeholder="Procedures / operations">${existing.procedures_done||""}</textarea>
    <textarea id="dsInv" class="login-input" placeholder="Investigations and key results">${existing.investigations||""}</textarea>
    <textarea id="dsMeds" class="login-input" placeholder="Medicines on discharge">${existing.medications_on_discharge||""}</textarea>
    <textarea id="dsCond" class="login-input" placeholder="Condition on discharge">${existing.condition_on_discharge||""}</textarea>
    <textarea id="dsFollow" class="login-input" placeholder="Follow-up clinic / date / instructions">${existing.follow_up||""}</textarea>
    <div style="display:grid;grid-template-columns:2fr 1fr 1fr;gap:8px;">
      <label>Follow-up clinic<input id="dsClinic" class="login-input" maxlength="80"></label>
      <label>Appointment date<input id="dsDate" type="date" class="login-input"></label>
      <label>Appointment time<input id="dsTime" type="time" class="login-input"></label>
    </div>
    <textarea id="dsWarn" class="login-input" placeholder="Warnings and return instructions">${existing.warnings||""}</textarea>
    <button id="dsSave">Save &amp; Prepare Print Summary</button>
    <button id="dsPrint" class="bed-btn">Open Printable Summary</button>
  </div>`;
  dsClinic.value=existing.follow_up_clinic||"";
  dsDate.value=existing.follow_up_date||"";
  dsTime.value=existing.follow_up_time||"";
  document.getElementById("dsSave").onclick=async()=>{
    const p={discharge_diagnosis:dsDx.value,hospital_course:dsCourse.value,treatments_given:dsTreat.value,
      procedures_done:dsProc.value,investigations:dsInv.value,medications_on_discharge:dsMeds.value,
      condition_on_discharge:dsCond.value,follow_up:dsFollow.value,warnings:dsWarn.value,disposition:patient.discharge_disposition||"home",
      follow_up_clinic:dsClinic.value.trim(),follow_up_date:dsDate.value,follow_up_time:dsTime.value};
    const r=await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/enterprise-discharge-summary`),{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(p)});
    if(r.ok){ alert("Discharge summary saved."); renderDischargeGuide(true); }
    else alert("Discharge summary was not saved. Check the appointment date and time.");
  };
  document.getElementById("dsPrint").onclick=()=>window.open(`discharge-summary.html?patientId=${encodeURIComponent(PATIENT_ID)}`,"_blank");
}

// ---- ADT history (admit/discharge/transfer log) ----
async function loadAdtHistory() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/adt-history`));
  if (res.status === 403) return;
  const events = await res.json();
  renderAdtHistory(events);
}

function renderDischargeSummary(patient) {
  const el = document.getElementById("dischargeSummaryArea");
  if (!el) return;
  const user = getStoredUser();
  if (user?.role === "doctor") {
    el.innerHTML = `
      <div class="reports-upload" style="flex-direction:column; align-items:stretch; margin-bottom:16px;">
        <div style="font-family:var(--font-mono); font-size:0.8rem; color:var(--text-muted); margin-bottom:8px;">Discharge Summary / Planning</div>
        <textarea id="dischargeSummaryText" class="login-input" style="min-height:80px;" placeholder="Discharge diagnosis, condition on discharge, follow-up plan, medications on discharge...">${patient.discharge_summary || ""}</textarea>
        <button id="dischargeSummarySaveBtn" style="margin-top:10px; max-width:160px;">Save Summary</button>
      </div>
    `;
    document.getElementById("dischargeSummarySaveBtn").addEventListener("click", async () => {
      const discharge_summary = document.getElementById("dischargeSummaryText").value.trim();
      await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/discharge-summary`), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ discharge_summary }),
      });
    });
  } else if (patient.discharge_summary) {
    el.innerHTML = `
      <div class="order-card" style="margin-bottom:16px;">
        <div class="order-card-header"><span>Discharge Summary / Planning</span></div>
        <div style="font-family:var(--font-mono); font-size:0.82rem; line-height:1.6;">${patient.discharge_summary}</div>
      </div>
    `;
  } else {
    el.innerHTML = "";
  }
}

function renderAdtHistory(events) {
  const list = document.getElementById("adtHistoryList");
  if (events.length === 0) {
    list.innerHTML = `<div class="no-alerts">No admission/discharge/transfer events recorded.</div>`;
    return;
  }
  list.innerHTML = events
    .map(
      (e) => `
      <div class="adt-event-row">
        <span class="adt-event-type adt-event-${e.event_type}">${e.event_type}</span>
        <span>${new Date(e.timestamp).toLocaleString()}</span>
        <span>by ${e.performed_by_name}</span>
        <span>${e.notes || ""}</span>
      </div>
    `
    )
    .join("");
}

// ---- Tab switching ----
function initTabs() {
  const tabBar = document.getElementById("tabBar");
  if (!tabBar) return;
  tabBar.querySelectorAll(".tab-button").forEach((btn) => {
    btn.addEventListener("click", () => {
      tabBar.querySelectorAll(".tab-button").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.querySelector(`[data-tab-panel="${btn.dataset.tab}"]`).classList.add("active");
    });
  });
}

async function loadPatient() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}`));
  const patient = await res.json();
  currentPatient = patient;
  document.getElementById("patientName").textContent = `${patient.name}${patient.age ? `, ${patient.age}y` : ""} — Bed ${patient.bed_number}`;
  renderPatientInfoBanner(patient);
  renderSummary(patient.latestVitals);
  renderDischargeSummary(patient);
  renderEnterpriseDischarge(patient);
  renderDischargeGuide();
  loadTreatmentRecord();
}

function renderPatientInfoBanner(patient) {
  const el = document.getElementById("patientInfoBanner");
  if (!el) return;
  const user = getStoredUser();

  const hasAllergies = patient.allergies && patient.allergies.trim().length > 0;
  const allergyBlock = hasAllergies
    ? `<div style="background:rgba(255,59,92,0.1); border:1px solid rgba(255,59,92,0.4); border-radius:var(--radius-sm); padding:10px 14px; margin-bottom:10px; font-family:var(--font-mono); font-size:0.85rem; color:var(--risk-high);">
         ⚠ ALLERGIES: ${patient.allergies}
       </div>`
    : `<div style="color:var(--text-faint); font-family:var(--font-mono); font-size:0.8rem; margin-bottom:10px;">No known allergies recorded.</div>`;

  const flags = [
    patient.isolation_required ? `<span style="color:var(--risk-high);">⚠ ISOLATION</span>` : null,
    patient.fall_risk_level ? `Fall risk: <strong>${patient.fall_risk_level.toUpperCase()}</strong>` : null,
    patient.pressure_ulcer_risk_level ? `Pressure ulcer risk: <strong>${patient.pressure_ulcer_risk_level.toUpperCase()}</strong>` : null,
  ].filter(Boolean);

  const details = [
    patient.mrn ? `MRN: ${patient.mrn}` : null,
    patient.gender ? `Gender: ${patient.gender}` : null,
    patient.blood_group ? `Blood group: ${patient.blood_group}` : null,
    patient.admission_type ? `Admission: ${patient.admission_type}` : null,
    patient.chief_complaint ? `Complaint: ${patient.chief_complaint}` : null,
    patient.pre_existing_conditions ? `Pre-existing: ${patient.pre_existing_conditions}` : null,
    patient.current_medications_at_admission ? `Home meds: ${patient.current_medications_at_admission}` : null,
    patient.emergency_contact_name ? `Emergency contact: ${patient.emergency_contact_name} (${patient.emergency_contact_relationship || "--"}) ${patient.emergency_contact_phone || ""}` : null,
    patient.attending_physician_name ? `Attending: ${patient.attending_physician_name}` : null,
    patient.assigned_nurse_name ? `Assigned nurse: ${patient.assigned_nurse_name}` : null,
  ].filter(Boolean);

  const diagnosisBlock =
    user?.role === "doctor"
      ? `<div style="display:flex; gap:8px; margin-bottom:14px;">
           <input type="text" id="diagnosisInput" class="login-input" placeholder="Active diagnosis / problem list" value="${(patient.diagnosis || "").replace(/"/g, "&quot;")}" style="flex:2;" />
           <input type="text" id="icdCodeInput" class="login-input" placeholder="ICD-10 code" value="${patient.icd_code || ""}" style="max-width:120px;" list="icdCodeOptions" />
           <datalist id="icdCodeOptions"></datalist>
           <button id="diagnosisSaveBtn" class="bed-btn bed-btn-primary" style="white-space:nowrap;">Save</button>
         </div>
         <div id="notifiableDiseasePrompt"></div>`
      : patient.diagnosis
      ? `<div style="font-family:var(--font-mono); font-size:0.85rem; margin-bottom:14px;"><strong>Diagnosis:</strong> ${patient.diagnosis}${patient.icd_code ? ` (${patient.icd_code})` : ""}</div>`
      : "";

  const nurseAssignBlock =
    user?.role === "nurse"
      ? `<div style="display:flex; gap:8px; margin-bottom:14px; align-items:center;">
           <select id="nurseAssignSelect" class="login-input" style="max-width:240px;"><option value="">Assign a nurse...</option></select>
           <button id="nurseAssignBtn" class="bed-btn bed-btn-primary" style="white-space:nowrap;">Assign to Me / Selected</button>
         </div>`
      : "";

  el.innerHTML = `
    ${allergyBlock}
    ${flags.length > 0 ? `<div style="font-family:var(--font-mono); font-size:0.8rem; margin-bottom:10px; display:flex; gap:16px;">${flags.join(" &middot; ")}</div>` : ""}
    ${diagnosisBlock}
    ${nurseAssignBlock}
    ${details.length > 0 ? `<div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted); line-height:1.8; margin-bottom:18px;">${details.join(" &middot; ")}</div>` : ""}
  `;

  if (user?.role === "doctor") {
    authFetch(apiUrl("/api/reference/icd-codes")).then((r) => r.json()).then((codes) => {
      const datalist = document.getElementById("icdCodeOptions");
      if (datalist) datalist.innerHTML = codes.map((c) => `<option value="${c.code}">${c.description}</option>`).join("");
    });
    document.getElementById("diagnosisSaveBtn").addEventListener("click", async () => {
      const diagnosis = document.getElementById("diagnosisInput").value.trim();
      const icd_code = document.getElementById("icdCodeInput").value.trim() || null;
      const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/diagnosis`), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ diagnosis, icd_code }),
      });
      const result = await res.json();
      const promptEl = document.getElementById("notifiableDiseasePrompt");
      if (result.notifiable_disease_match && promptEl) {
        const match = result.notifiable_disease_match;
        promptEl.innerHTML = `
          <div style="background:var(--risk-medium-bg); border:1px solid rgba(194,118,12,0.3); border-radius:var(--radius-sm); padding:10px 14px; margin-bottom:14px; font-family:var(--font-mono); font-size:0.8rem;">
            ⚠ "${match.name}" is a notifiable disease${match.immediate_notify ? " requiring IMMEDIATE phone/telegram notification" : ""}.
            <button id="fileNotificationBtn" class="bed-btn" style="margin-left:8px;">File Notification</button>
          </div>
        `;
        document.getElementById("fileNotificationBtn").addEventListener("click", async () => {
          const notifiedTo = prompt("Notify to (e.g. MOH, RE, DPDHS):", "MOH");
          if (!notifiedTo) return;
          await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/notify-disease`), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ disease_name: match.name, notified_to: notifiedTo }),
          });
          promptEl.innerHTML = `<div style="color:var(--risk-low); font-family:var(--font-mono); font-size:0.8rem; margin-bottom:14px;">✓ Notification filed.</div>`;
        });
      } else if (promptEl) {
        promptEl.innerHTML = "";
      }
    });
  }

  if (user?.role === "nurse") {
    authFetch("/api/nurses").then((r) => r.json()).then((nurses) => {
      const select = document.getElementById("nurseAssignSelect");
      if (!select) return;
      select.innerHTML =
        `<option value="">Assign a nurse...</option>` +
        nurses.map((n) => `<option value="${n.id}" data-name="${n.full_name}" ${n.id === user.id ? "selected" : ""}>${n.full_name}${n.id === user.id ? " (me)" : ""}</option>`).join("");
    });
    document.getElementById("nurseAssignBtn").addEventListener("click", async () => {
      const select = document.getElementById("nurseAssignSelect");
      const opt = select.options[select.selectedIndex];
      const nurseId = select.value || user.id;
      const nurseName = select.value ? opt.dataset.name : user.fullName;
      await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/assigned-nurse`), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nurse_id: nurseId, nurse_name: nurseName }),
      });
      loadPatient();
    });
  }
}

async function loadAlerts() {
  // Fetch ward-wide active alerts, filter client-side to this patient.
  // (Simple enough for a demo; a real build would have a per-patient endpoint.)
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/alerts`));
  const alerts = await res.json();
  renderAlerts(alerts);
}

async function loadHistory() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/vitals?limit=50`));
  const history = await res.json();
  latestHistory = history;
  renderHistory(history);
}

function connectWebSocket() {
  const statusEl = document.getElementById("connectionStatus");
  const ws = new WebSocket(wsUrl());

  ws.onopen = () => {
    statusEl.textContent = "Live";
    statusEl.className = "status-badge status-connected";
  };
  ws.onclose = () => {
    statusEl.textContent = "Disconnected — retrying…";
    statusEl.className = "status-badge status-disconnected";
    setTimeout(connectWebSocket, 2000);
  };
  ws.onerror = () => ws.close();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "vitals_update" && msg.patientId === PATIENT_ID) {
      renderSummary(msg.vitals);
      loadHistory(); // simplest correct approach for a demo-scale table
    }
    if (msg.type === "new_alert" && msg.alert.patientId === PATIENT_ID) {
      loadAlerts();
    }
  };
}

async function initialLoad() {
  await loadHistory(); // populate latestHistory first, so sparklines have data on first paint
  await loadPatient();
  await loadAlerts();
  await loadReports();
  await loadOrders();
  await loadMedications();
  await loadBloodBank();
  await loadMar();
  await loadNotes();
  await loadWoundAssessments();
  await loadFluidBalance();
  await loadMedicoLegal();
  await loadAdrsForPatient();
  await loadHaiForPatient();
  await loadFacilityReferralsForPatient();
  renderManualVitalsArea();
  renderRiskAssessmentArea();
  await loadReferrals();
  await loadAdtHistory();
}

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  if (el) el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

// ---- Medication Administration Record ----
async function loadMar() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/mar`));
  if (res.status === 403) return;
  const meds = await res.json();
  renderMar(meds);
}

function renderMar(meds) {
  const list = document.getElementById("marList");
  const user = getStoredUser();
  const canLog = user?.role === "nurse";
  if (meds.length === 0) {
    list.innerHTML = `<div class="no-alerts">No dispensed medications to chart yet.</div>`;
    return;
  }
  list.innerHTML = meds
    .map((m) => {
      const givenToday = m.administrations.filter((a) => a.status === "given").length;
      const missedToday = m.administrations.filter((a) => a.status === "missed").length;
      return `
      <div class="order-card">
        <div class="order-card-header">
          <span>${m.medicine_name} &middot; ${m.dosage} &middot; ${m.route} &middot; ${m.frequency}</span>
          <span class="order-status-${m.status === "administered" ? "completed" : "in_progress"}">${m.status.toUpperCase()}</span>
        </div>
        ${m.scheduled_times_list.length > 0 ? `
          <div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted); margin-bottom:8px;">
            Scheduled: ${m.scheduled_times_list.join(", ")} &middot; ${givenToday} given, ${missedToday} missed
          </div>` : `<div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-faint); margin-bottom:8px;">No fixed schedule set (PRN/ad-hoc)</div>`}
        ${canLog ? `
          <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
            <select id="marTime-${m.id}" class="login-input" style="max-width:130px;">
              ${m.scheduled_times_list.length > 0 ? m.scheduled_times_list.map((t) => `<option value="${t}">${t}</option>`).join("") : `<option value="">Ad-hoc dose</option>`}
            </select>
            <button data-mar-id="${m.id}" data-status="given" class="bed-btn bed-btn-primary">Mark Given</button>
            <button data-mar-id="${m.id}" data-status="missed" class="bed-btn bed-btn-danger">Mark Missed</button>
          </div>` : ""}
        ${m.administrations.length > 0 ? `
          <div style="margin-top:10px; font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
            ${m.administrations.slice(0, 5).map((a) => `${a.status.toUpperCase()} ${a.scheduled_time ? `(${a.scheduled_time})` : ""} by ${a.administered_by} at ${fmtTime(a.administered_at)}`).join("<br/>")}
          </div>` : ""}
      </div>
    `;
    })
    .join("");

  if (canLog) {
    list.querySelectorAll("[data-mar-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const medId = btn.dataset.marId;
        const status = btn.dataset.status;
        const scheduledTime = document.getElementById(`marTime-${medId}`).value || null;
        await authFetch(apiUrl(`/api/medications/${medId}/mar-log`), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status, scheduled_time: scheduledTime }),
        });
        loadMar();
      });
    });
  }
}

// ---- Clinical notes ----
async function loadNotes() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/notes`));
  if (res.status === 403) return;
  const notes = await res.json();
  renderNotesCreateArea();
  renderNotesList(notes);
}

function renderNotesCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("notesCreateArea");
  if (user?.role !== "doctor" && user?.role !== "nurse") {
    area.innerHTML = "";
    return;
  }
  const isDoctor = user.role === "doctor";
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <select id="noteType" class="login-input" style="max-width:220px;">
        ${isDoctor ? `<option value="progress">Progress Note (SOAP)</option>` : `<option value="nursing">Nursing Note</option>`}
        <option value="handover">Shift Handover (SBAR)</option>
      </select>
      <div id="soapFields" style="display:${isDoctor ? "block" : "none"}; margin-top:10px;">
        <textarea id="noteSubjective" placeholder="Subjective" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="noteObjective" placeholder="Objective" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="noteAssessment" placeholder="Assessment" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="notePlan" placeholder="Plan" class="login-input" style="min-height:50px;"></textarea>
      </div>
      <div id="sbarFields" style="display:none; margin-top:10px;">
        <textarea id="noteSituation" placeholder="Situation" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="noteBackground" placeholder="Background" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="noteSbarAssessment" placeholder="Assessment" class="login-input" style="min-height:50px; margin-bottom:8px;"></textarea>
        <textarea id="noteRecommendation" placeholder="Recommendation" class="login-input" style="min-height:50px;"></textarea>
      </div>
      <textarea id="noteContent" placeholder="Note text" class="login-input" style="min-height:70px; margin-top:10px; display:${isDoctor ? "none" : "block"};"></textarea>
      <button id="noteCreateBtn" style="margin-top:10px; max-width:160px;">Save Note</button>
    </div>
  `;
  const soapEl = document.getElementById("soapFields");
  const sbarEl = document.getElementById("sbarFields");
  const contentEl = document.getElementById("noteContent");

  document.getElementById("noteType").addEventListener("change", (e) => {
    const val = e.target.value;
    soapEl.style.display = isDoctor && val === "progress" ? "block" : "none";
    sbarEl.style.display = val === "handover" ? "block" : "none";
    contentEl.style.display = val === "nursing" || (!isDoctor && val !== "handover") ? "block" : "none";
  });
  // initialize visibility for the default selection
  document.getElementById("noteType").dispatchEvent(new Event("change"));

  document.getElementById("noteCreateBtn").addEventListener("click", async () => {
    const noteType = document.getElementById("noteType").value;
    let payload;
    if (isDoctor && noteType === "progress") {
      payload = {
        note_type: noteType,
        subjective: document.getElementById("noteSubjective").value.trim() || null,
        objective: document.getElementById("noteObjective").value.trim() || null,
        assessment: document.getElementById("noteAssessment").value.trim() || null,
        plan: document.getElementById("notePlan").value.trim() || null,
      };
    } else if (noteType === "handover") {
      // SBAR reuses the same subjective/objective/assessment/plan columns
      // as SOAP -- it's the same shape (four labeled sections), just
      // relabeled for a handover's Situation/Background/Assessment/Recommendation.
      payload = {
        note_type: noteType,
        subjective: document.getElementById("noteSituation").value.trim() || null,
        objective: document.getElementById("noteBackground").value.trim() || null,
        assessment: document.getElementById("noteSbarAssessment").value.trim() || null,
        plan: document.getElementById("noteRecommendation").value.trim() || null,
      };
    } else {
      payload = { note_type: noteType, content: document.getElementById("noteContent").value.trim() || null };
    }

    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/notes`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      ["noteSubjective", "noteObjective", "noteAssessment", "notePlan", "noteContent",
       "noteSituation", "noteBackground", "noteSbarAssessment", "noteRecommendation"].forEach((id) => {
        const elm = document.getElementById(id);
        if (elm) elm.value = "";
      });
      loadNotes();
    } else {
      alert("Could not save note.");
    }
  });
}

function renderNotesList(notes) {
  const list = document.getElementById("notesList");
  if (notes.length === 0) {
    list.innerHTML = `<div class="no-alerts">No clinical notes recorded yet.</div>`;
    return;
  }
  const typeLabels = { progress: "Progress Note (SOAP)", nursing: "Nursing Note", handover: "Shift Handover (SBAR)" };
  list.innerHTML = notes
    .map((n) => {
      let body;
      if (n.note_type === "progress") {
        body = [
          n.subjective ? `<strong>S:</strong> ${n.subjective}` : null,
          n.objective ? `<strong>O:</strong> ${n.objective}` : null,
          n.assessment ? `<strong>A:</strong> ${n.assessment}` : null,
          n.plan ? `<strong>P:</strong> ${n.plan}` : null,
        ].filter(Boolean).join("<br/>");
      } else if (n.note_type === "handover") {
        body = [
          n.subjective ? `<strong>Situation:</strong> ${n.subjective}` : null,
          n.objective ? `<strong>Background:</strong> ${n.objective}` : null,
          n.assessment ? `<strong>Assessment:</strong> ${n.assessment}` : null,
          n.plan ? `<strong>Recommendation:</strong> ${n.plan}` : null,
        ].filter(Boolean).join("<br/>");
      } else {
        body = n.content || "";
      }
      return `
      <div class="order-card">
        <div class="order-card-header">
          <span>${typeLabels[n.note_type] || n.note_type}</span>
          <span style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${fmtTime(n.created_at)} ${new Date(n.created_at).toLocaleDateString()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.82rem; margin-bottom:6px; line-height:1.6;">${body}</div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${n.author_name} (${roleLabel(n.author_role)})</div>
      </div>
    `;
    })
    .join("");
}

// ---- Manual vitals entry (spot-check obs, for patients off the live feed) ----
function renderManualVitalsArea() {
  const user = getStoredUser();
  const area = document.getElementById("manualVitalsArea");
  if (!area) return;
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="font-family:var(--font-mono); font-size:0.8rem; color:var(--text-muted); margin-bottom:8px;">Manual Vitals Entry (spot-check / obs round)</div>
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="number" id="mvHr" placeholder="HR (bpm)" class="login-input" style="max-width:120px;" />
        <input type="number" id="mvSpo2" placeholder="SpO2 (%)" class="login-input" style="max-width:120px;" />
        <input type="number" id="mvRr" placeholder="RR (/min)" class="login-input" style="max-width:120px;" />
        <input type="number" step="0.1" id="mvTemp" placeholder="Temp (°C)" class="login-input" style="max-width:120px;" />
        <input type="number" id="mvSbp" placeholder="Systolic BP" class="login-input" style="max-width:120px;" />
      </div>
      <button id="mvSaveBtn" style="margin-top:10px; max-width:160px;">Record Vitals</button>
    </div>
  `;
  document.getElementById("mvSaveBtn").addEventListener("click", async () => {
    const numOrNull = (id) => {
      const v = document.getElementById(id).value;
      return v === "" ? null : Number(v);
    };
    const payload = {
      heart_rate: numOrNull("mvHr"), spo2: numOrNull("mvSpo2"), resp_rate: numOrNull("mvRr"),
      temperature: numOrNull("mvTemp"), systolic_bp: numOrNull("mvSbp"),
    };
    if (Object.values(payload).every((v) => v === null)) {
      alert("Enter at least one reading.");
      return;
    }
    await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/vitals/manual`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    ["mvHr", "mvSpo2", "mvRr", "mvTemp", "mvSbp"].forEach((id) => (document.getElementById(id).value = ""));
    loadHistory();
  });
}

// ---- Fall risk / pressure ulcer risk screening ----
function renderRiskAssessmentArea() {
  const user = getStoredUser();
  const area = document.getElementById("riskAssessmentArea");
  if (!area) return;
  if (user?.role !== "nurse") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="font-family:var(--font-mono); font-size:0.8rem; color:var(--text-muted); margin-bottom:8px;">Nursing Risk Screen</div>
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="riskType" class="login-input" style="max-width:180px;">
          <option value="fall_risk">Fall Risk</option>
          <option value="pressure_ulcer">Pressure Ulcer Risk</option>
        </select>
        <input type="number" id="riskScore" placeholder="Score" class="login-input" style="max-width:100px;" />
        <select id="riskLevel" class="login-input" style="max-width:140px;">
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
        </select>
      </div>
      <button id="riskSaveBtn" style="margin-top:10px; max-width:160px;">Save Assessment</button>
    </div>
  `;
  document.getElementById("riskSaveBtn").addEventListener("click", async () => {
    const payload = {
      assessment_type: document.getElementById("riskType").value,
      score: parseInt(document.getElementById("riskScore").value, 10) || 0,
      risk_level: document.getElementById("riskLevel").value,
    };
    await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/risk-assessments`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    document.getElementById("riskScore").value = "";
    loadPatient(); // refresh banner with the new risk level
  });
}

// ---- Wound / pressure-ulcer assessment chart ----
async function loadWoundAssessments() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/wound-assessments`));
  if (res.status === 403) return;
  const assessments = await res.json();
  renderWoundCreateArea();
  renderWoundList(assessments);
}

function renderWoundCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("woundCreateArea");
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="woundLocation" placeholder="Location (e.g. sacrum, left heel)" class="login-input" style="flex:1; min-width:180px;" />
        <select id="woundStage" class="login-input" style="max-width:160px;">
          <option value="">Stage</option>
          <option value="Stage 1">Stage 1</option>
          <option value="Stage 2">Stage 2</option>
          <option value="Stage 3">Stage 3</option>
          <option value="Stage 4">Stage 4</option>
          <option value="Unstageable">Unstageable</option>
          <option value="Surgical">Surgical</option>
        </select>
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <input type="number" step="0.1" id="woundLength" placeholder="Length (cm)" class="login-input" style="max-width:140px;" />
        <input type="number" step="0.1" id="woundWidth" placeholder="Width (cm)" class="login-input" style="max-width:140px;" />
        <select id="woundDrainage" class="login-input" style="max-width:160px;">
          <option value="">Drainage</option>
          <option value="none">None</option>
          <option value="serous">Serous</option>
          <option value="sanguineous">Sanguineous</option>
          <option value="purulent">Purulent</option>
        </select>
        <input type="text" id="woundDressing" placeholder="Dressing applied" class="login-input" style="flex:1; min-width:160px;" />
      </div>
      <textarea id="woundNotes" placeholder="Additional notes" class="login-input" style="min-height:50px; margin-top:10px;"></textarea>
      <button id="woundSaveBtn" style="margin-top:10px; max-width:160px;">Save Assessment</button>
    </div>
  `;
  document.getElementById("woundSaveBtn").addEventListener("click", async () => {
    const location = document.getElementById("woundLocation").value.trim();
    if (!location) { alert("Enter a wound location."); return; }
    const numOrNull = (id) => { const v = document.getElementById(id).value; return v === "" ? null : Number(v); };
    const payload = {
      location,
      stage: document.getElementById("woundStage").value || null,
      length_cm: numOrNull("woundLength"),
      width_cm: numOrNull("woundWidth"),
      drainage: document.getElementById("woundDrainage").value || null,
      dressing_applied: document.getElementById("woundDressing").value.trim() || null,
      notes: document.getElementById("woundNotes").value.trim() || null,
    };
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/wound-assessments`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      ["woundLocation", "woundLength", "woundWidth", "woundDressing", "woundNotes"].forEach((id) => (document.getElementById(id).value = ""));
      loadWoundAssessments();
    } else {
      alert("Could not save wound assessment.");
    }
  });
}

function renderWoundList(assessments) {
  const list = document.getElementById("woundList");
  if (assessments.length === 0) {
    list.innerHTML = `<div class="no-alerts">No wound assessments recorded yet.</div>`;
    return;
  }
  list.innerHTML = assessments
    .map(
      (w) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${w.location}${w.stage ? ` — ${w.stage}` : ""}</span>
          <span style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${fmtTime(w.created_at)}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem; line-height:1.6;">
          ${w.length_cm || w.width_cm ? `Size: ${w.length_cm || "?"} x ${w.width_cm || "?"} cm<br/>` : ""}
          ${w.drainage ? `Drainage: ${w.drainage}<br/>` : ""}
          ${w.dressing_applied ? `Dressing: ${w.dressing_applied}<br/>` : ""}
          ${w.notes ? `${w.notes}<br/>` : ""}
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-top:6px;">${w.assessed_by}</div>
      </div>
    `
    )
    .join("");
}

// ---- Fluid balance (intake / output) chart ----
async function loadFluidBalance() {
  const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/fluid-balance?since_hours=24`));
  if (res.status === 403) return;
  const balance = await res.json();
  renderFluidSummary(balance);
  renderFluidCreateArea();
  renderFluidList(balance.entries);
}

function renderFluidSummary(balance) {
  const el = document.getElementById("fluidSummaryArea");
  el.innerHTML = `
    <div class="summary-grid" style="margin-bottom:16px;">
      <div class="summary-tile"><div class="label">Intake (24h)</div><div class="value">${balance.total_intake_ml} mL</div></div>
      <div class="summary-tile"><div class="label">Output (24h)</div><div class="value">${balance.total_output_ml} mL</div></div>
      <div class="summary-tile"><div class="label">Balance (24h)</div><div class="value">${balance.balance_ml > 0 ? "+" : ""}${balance.balance_ml} mL</div></div>
    </div>
  `;
}

function renderFluidCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("fluidCreateArea");
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="fluidType" class="login-input" style="max-width:140px;">
          <option value="intake">Intake</option>
          <option value="output">Output</option>
        </select>
        <select id="fluidCategory" class="login-input" style="max-width:160px;">
          <option value="oral">Oral</option>
          <option value="iv">IV</option>
          <option value="urine">Urine</option>
          <option value="drain">Drain</option>
          <option value="vomit">Vomit</option>
          <option value="other">Other</option>
        </select>
        <input type="number" id="fluidVolume" placeholder="Volume (mL)" class="login-input" style="max-width:140px;" />
        <button id="fluidSaveBtn">Log Entry</button>
      </div>
    </div>
  `;
  document.getElementById("fluidSaveBtn").addEventListener("click", async () => {
    const volume = parseFloat(document.getElementById("fluidVolume").value);
    if (!volume || volume <= 0) { alert("Enter a volume in mL."); return; }
    const payload = {
      entry_type: document.getElementById("fluidType").value,
      category: document.getElementById("fluidCategory").value,
      volume_ml: volume,
    };
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/fluid-balance`), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      document.getElementById("fluidVolume").value = "";
      loadFluidBalance();
    } else {
      alert("Could not log fluid entry.");
    }
  });
}

function renderFluidList(entries) {
  const list = document.getElementById("fluidList");
  if (entries.length === 0) {
    list.innerHTML = `<div class="no-alerts">No fluid entries in the last 24 hours.</div>`;
    return;
  }
  list.innerHTML = entries
    .map(
      (e) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${e.entry_type === "intake" ? "IN" : "OUT"} &middot; ${e.category} &middot; ${e.volume_ml} mL</span>
          <span style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${fmtTime(e.created_at)}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${e.recorded_by}</div>
      </div>
    `
    )
    .join("");
}

// ---- Medico-legal cases ----
async function loadMedicoLegal() {
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/medico-legal`));
  if (res.status === 403) return;
  const allCases = await res.json();
  renderMedicoLegalCreateArea();
  renderMedicoLegalList(allCases.filter((c) => c.patient_id === PATIENT_ID));
}

function renderMedicoLegalCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("medicoLegalCreateArea");
  if (user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <select id="mlrCaseType" class="login-input" style="max-width:220px;">
        <option value="mlr_exam">MLR Exam</option>
        <option value="postmortem">Postmortem</option>
        <option value="dying_declaration">Dying Declaration</option>
        <option value="police_custody_death">Police Custody Death</option>
      </select>
      <label style="display:flex; align-items:center; gap:6px; margin-top:10px; font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
        <input type="checkbox" id="mlrConflict" /> Conflict of interest (I know the patient/accused, or staff negligence alleged)
      </label>
      <input type="text" id="mlrReferredTo" placeholder="Referred to (JMO / another institution's MO)" class="login-input" style="margin-top:10px;" />
      <textarea id="mlrReason" placeholder="Reason / circumstances" class="login-input" style="min-height:50px; margin-top:10px;"></textarea>
      <button id="mlrSaveBtn" style="margin-top:10px; max-width:180px;">Log Medico-Legal Case</button>
    </div>
  `;
  document.getElementById("mlrSaveBtn").addEventListener("click", async () => {
    const conflict = document.getElementById("mlrConflict").checked;
    const caseType = document.getElementById("mlrCaseType").value;
    const referredTo = document.getElementById("mlrReferredTo").value.trim() || null;
    if ((conflict || caseType === "police_custody_death") && !referredTo) {
      alert("A conflict-of-interest or police-custody case must be referred to another institution's MO.");
      return;
    }
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/medico-legal`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ case_type: caseType, conflict_of_interest: conflict, referred_to: referredTo, reason: document.getElementById("mlrReason").value.trim() || null }),
    });
    if (res.ok) {
      document.getElementById("mlrReferredTo").value = "";
      document.getElementById("mlrReason").value = "";
      loadMedicoLegal();
    } else {
      const err = await res.json().catch(() => ({}));
      alert(err.detail || "Could not log medico-legal case.");
    }
  });
}

function renderMedicoLegalList(cases) {
  const list = document.getElementById("medicoLegalListPatient");
  const typeLabels = { mlr_exam: "MLR Exam", postmortem: "Postmortem", dying_declaration: "Dying Declaration", police_custody_death: "Police Custody Death" };
  if (cases.length === 0) {
    list.innerHTML = `<div class="no-alerts">No medico-legal cases recorded for this patient.</div>`;
    return;
  }
  list.innerHTML = cases
    .map(
      (c) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${typeLabels[c.case_type] || c.case_type}</span>
          <span style="font-family:var(--font-mono); font-size:0.72rem; color:${c.conflict_of_interest ? "var(--risk-high)" : "var(--text-faint)"};">${c.conflict_of_interest ? "CONFLICT OF INTEREST" : fmtTime(c.created_at)}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem;">${c.reason || ""}${c.referred_to ? `<br/>Referred to: ${c.referred_to}` : ""}</div>
      </div>
    `
    )
    .join("");
}

// ---- Adverse Drug Reactions ----
async function loadAdrsForPatient() {
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/adverse-drug-reactions`));
  if (res.status === 403) return;
  const allAdrs = await res.json();
  renderAdrCreateArea();
  renderAdrList(allAdrs.filter((a) => a.patient_id === PATIENT_ID));
}

function renderAdrCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("adrCreateArea");
  if (!["nurse", "doctor", "pharmacist"].includes(user?.role)) {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="adrMedicine" placeholder="Medicine name" class="login-input" style="flex:1; min-width:160px;" />
        <input type="text" id="adrBatch" placeholder="Batch number" class="login-input" style="max-width:150px;" />
        <input type="text" id="adrManufacturer" placeholder="Manufacturer" class="login-input" style="max-width:170px;" />
        <select id="adrSeverity" class="login-input" style="max-width:130px;">
          <option value="mild">Mild</option>
          <option value="moderate" selected>Moderate</option>
          <option value="severe">Severe</option>
        </select>
      </div>
      <textarea id="adrDescription" placeholder="Reaction description" class="login-input" style="min-height:60px; margin-top:10px;"></textarea>
      <button id="adrSaveBtn" style="margin-top:10px; max-width:160px;">Report ADR</button>
    </div>
  `;
  document.getElementById("adrSaveBtn").addEventListener("click", async () => {
    const medicine = document.getElementById("adrMedicine").value.trim();
    const description = document.getElementById("adrDescription").value.trim();
    if (!medicine || !description) { alert("Enter the medicine name and reaction description."); return; }
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/adverse-drug-reaction`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        medicine_name: medicine, batch_number: document.getElementById("adrBatch").value.trim() || null,
        manufacturer: document.getElementById("adrManufacturer").value.trim() || null,
        reaction_description: description, severity: document.getElementById("adrSeverity").value,
      }),
    });
    if (res.ok) {
      ["adrMedicine", "adrBatch", "adrManufacturer", "adrDescription"].forEach((id) => (document.getElementById(id).value = ""));
      loadAdrsForPatient();
    } else {
      alert("Could not report the ADR.");
    }
  });
}

function renderAdrList(adrs) {
  const list = document.getElementById("adrListPatient");
  if (adrs.length === 0) {
    list.innerHTML = `<div class="no-alerts">No adverse drug reactions reported for this patient.</div>`;
    return;
  }
  list.innerHTML = adrs
    .map(
      (a) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${a.medicine_name}</span>
          <span class="order-priority-${a.severity === "severe" ? "stat" : a.severity === "moderate" ? "urgent" : "routine"}">${a.severity.toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem;">${a.reaction_description}</div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-top:6px;">Reported by ${a.reported_by}</div>
      </div>
    `
    )
    .join("");
}

// ---- Hospital-Acquired Infection (patient-level) ----
async function loadHaiForPatient() {
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/hai-cases`));
  if (res.status === 403) return;
  const allCases = await res.json();
  renderHaiCreateArea();
  renderHaiListPatient(allCases.filter((c) => c.patient_id === PATIENT_ID));
}

function renderHaiCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("haiCreateArea");
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="haiType" class="login-input" style="max-width:180px;">
          <option value="surgical_site">Surgical Site</option>
          <option value="urinary_tract">Urinary Tract</option>
          <option value="respiratory">Respiratory</option>
          <option value="bloodstream">Bloodstream</option>
          <option value="other">Other</option>
        </select>
        <input type="date" id="haiOnsetDate" class="login-input" style="max-width:170px;" />
        <select id="haiMethod" class="login-input" style="max-width:170px;">
          <option value="clinical_based">Clinical-based</option>
          <option value="lab_based">Lab-based</option>
        </select>
      </div>
      <input type="text" id="haiSource" placeholder="Suspected source (optional)" class="login-input" style="margin-top:10px;" />
      <button id="haiSaveBtn" style="margin-top:10px; max-width:160px;">Log HAI Case</button>
    </div>
  `;
  document.getElementById("haiOnsetDate").valueAsDate = new Date();
  document.getElementById("haiSaveBtn").addEventListener("click", async () => {
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/hai-case`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        infection_type: document.getElementById("haiType").value,
        onset_date: document.getElementById("haiOnsetDate").value,
        surveillance_method: document.getElementById("haiMethod").value,
        suspected_source: document.getElementById("haiSource").value.trim() || null,
      }),
    });
    if (res.ok) {
      document.getElementById("haiSource").value = "";
      loadHaiForPatient();
    } else {
      alert("Could not log the HAI case.");
    }
  });
}

function renderHaiListPatient(cases) {
  const list = document.getElementById("haiListPatient");
  if (cases.length === 0) {
    list.innerHTML = `<div class="no-alerts">No HAI cases recorded for this patient.</div>`;
    return;
  }
  list.innerHTML = cases
    .map(
      (c) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${c.infection_type.replace("_", " ")}</span>
          <span style="color:${c.icn_sign_off ? "var(--risk-low)" : "var(--risk-medium)"}; font-family:var(--font-mono); font-size:0.72rem;">${c.icn_sign_off ? "ICN SIGNED OFF" : "AWAITING REVIEW"}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">Onset ${c.onset_date} &middot; ${c.surveillance_method.replace("_", " ")}</div>
      </div>
    `
    )
    .join("");
}

// ---- Inter-institutional referral (patient-level) ----
async function loadFacilityReferralsForPatient() {
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/facility-referrals`));
  if (res.status === 403) return;
  const allReferrals = await res.json();
  renderFacilityReferralCreateArea();
  renderFacilityReferralListPatient(allReferrals.filter((r) => r.patient_id === PATIENT_ID));
}

function renderFacilityReferralCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("facilityReferralCreateArea");
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <select id="facRefDirection" class="login-input" style="max-width:160px;">
          <option value="outbound">Outbound Referral</option>
          <option value="back_referral">Back-Referral</option>
        </select>
        <input type="text" id="facRefInstitution" placeholder="Receiving institution" class="login-input" style="flex:1; min-width:180px;" />
      </div>
      <textarea id="facRefReason" placeholder="Reason for referral" class="login-input" style="min-height:50px; margin-top:10px;"></textarea>
      <input type="text" id="facRefTransport" placeholder="Transport arrangement (optional)" class="login-input" style="margin-top:10px;" />
      <button id="facRefSaveBtn" style="margin-top:10px; max-width:180px;">Log Referral</button>
    </div>
  `;
  document.getElementById("facRefSaveBtn").addEventListener("click", async () => {
    const institution = document.getElementById("facRefInstitution").value.trim();
    const reason = document.getElementById("facRefReason").value.trim();
    if (!institution || !reason) { alert("Enter the receiving institution and reason."); return; }
    const res = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/facility-referral`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        direction: document.getElementById("facRefDirection").value, receiving_institution: institution,
        reason, transport_arrangement: document.getElementById("facRefTransport").value.trim() || null,
      }),
    });
    if (res.ok) {
      document.getElementById("facRefInstitution").value = "";
      document.getElementById("facRefReason").value = "";
      loadFacilityReferralsForPatient();
    } else {
      alert("Could not log the referral.");
    }
  });
}

function renderFacilityReferralListPatient(referrals) {
  const list = document.getElementById("facilityReferralListPatient");
  if (referrals.length === 0) {
    list.innerHTML = `<div class="no-alerts">No inter-institutional referrals for this patient.</div>`;
    return;
  }
  list.innerHTML = referrals
    .map(
      (r) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${r.direction === "back_referral" ? "Back-Referral" : "Outbound"} to ${r.receiving_institution}</span>
          <span class="order-status-${r.status === "acknowledged" ? "completed" : r.status === "transferred" ? "in_progress" : "ordered"}">${r.status.toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem;">${r.reason}</div>
      </div>
    `
    )
    .join("");
}


// ---- Blood Bank / transfusion ----
async function loadBloodBank() {
  const user = getStoredUser();
  const res = await authFetch(apiUrl(`/api/wards/${getCurrentWardId()}/blood-requests?patient_id=${encodeURIComponent(PATIENT_ID)}`));
  if (!res.ok) return;
  const requests = await res.json();
  renderBloodRequestArea(user);
  const histRes = await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/transfusions`));
  const history = histRes.ok ? await histRes.json() : [];
  const historyEl = document.getElementById("bloodHistory");
  historyEl.innerHTML = `
    <h3 style="margin-top:22px;">Requests</h3>
    ${requests.length ? requests.map(r => `
      <div class="order-card">
        <div class="order-card-header"><span>${r.request_number} · ${r.component} · ${r.units_requested} unit(s)</span><span>${r.status.toUpperCase()}</span></div>
        <div style="font-family:var(--font-mono);font-size:.75rem;color:var(--text-muted);">${r.urgency.toUpperCase()} · Group ${r.blood_group || "Unknown"} · ${r.clinical_indication || "No indication recorded"}</div>
      </div>`).join("") : `<div class="no-alerts">No blood requests for this patient.</div>`}
    <h3 style="margin-top:22px;">Transfusion History</h3>
    ${history.length ? history.map(t => `<div class="order-card"><div class="order-card-header"><span>${t.donation_number} · ${t.component} · ${t.blood_group}</span><span>${t.status.toUpperCase()}</span></div><div style="font-family:var(--font-mono);font-size:.75rem;">Started ${fmtTime(t.started_at)}${t.reaction ? " · Reaction: "+t.reaction : " · No reaction recorded"}</div></div>`).join("") : `<div class="no-alerts">No transfusions recorded.</div>`}
  `;
}
function renderBloodRequestArea(user) {
  const area=document.getElementById("bloodRequestArea");
  if (!area) return;
  if (!["doctor","nurse"].includes(user?.role)) { area.innerHTML=""; return; }
  area.innerHTML=`<div class="reports-upload" style="flex-direction:column;align-items:stretch;">
    <div style="display:flex;gap:10px;flex-wrap:wrap;">
      <select id="bloodComponent" class="login-input"><option value="rbc">Red Cell Concentrate</option><option value="whole_blood">Whole Blood</option><option value="ffp">FFP</option><option value="platelets">Platelets</option><option value="cryoprecipitate">Cryoprecipitate</option></select>
      <input id="bloodGroup" class="login-input" placeholder="Blood group (e.g. O+)" value="">
      <input id="bloodUnits" class="login-input" type="number" min="1" value="1" style="max-width:100px;">
      <select id="bloodUrgency" class="login-input"><option value="routine">Routine</option><option value="urgent">Urgent</option><option value="critical">Critical</option></select>
    </div>
    <textarea id="bloodIndication" class="login-input" placeholder="Clinical indication" style="margin-top:10px;"></textarea>
    <button id="bloodRequestBtn" class="bed-btn bed-btn-primary" style="margin-top:10px;max-width:190px;">Request Blood</button>
  </div>`;
  document.getElementById("bloodRequestBtn").onclick=async()=>{
    const r=await authFetch(apiUrl(`/api/patients/${PATIENT_ID}/blood-requests`),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
      component:document.getElementById("bloodComponent").value,
      blood_group:document.getElementById("bloodGroup").value.trim()||null,
      units_requested:Number(document.getElementById("bloodUnits").value),
      urgency:document.getElementById("bloodUrgency").value,
      clinical_indication:document.getElementById("bloodIndication").value.trim()||null
    })});
    if(!r.ok){alert(await r.text());return;} loadBloodBank();
  };
}

if (!PATIENT_ID) {
  document.body.innerHTML = "<p style='padding:24px'>No patient ID given. Go back to the ward view.</p>";
} else if (requireAuth()) {
  renderUserBadge();
  initTabs();
  initialLoad();
  connectWebSocket();
}
