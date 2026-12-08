// ward.js — ward view: patient cards, live vitals, alert banner.
// No framework. Plain fetch() for initial load, native WebSocket for
// live push, matching the "one process, nothing to build" goal of the
// demo stack.

const WARD_ID = getCurrentWardId();
const API_BASE = ""; // same origin, server serves both API and frontend
let patients = {}; // patientId -> patient object (with latestVitals)
let activeAlerts = {}; // alertId -> alert object
let hrHistory = {}; // patientId -> array of recent heart_rate values, for the sparkline trace
const HR_HISTORY_LENGTH = 20;
let myPatientIds = null;   // Set of patient IDs attending to the logged-in doctor, or null if not applicable
let filterMyPatients = false; // doctor-only "My Patients" toggle
let sortMode = "bed"; // "bed" or "risk" -- ward grid sort order

const RISK_RANK = { high: 0, medium: 1, "low-medium": 2, low: 3, unknown: 4 };

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

function wsUrl() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}/ws`;
}

function news2Class(risk) {
  if (!risk) return "news2-unknown";
  return `news2-${risk}`;
}

function riskBorderClass(risk) {
  if (!risk) return "risk-border-unknown";
  return `risk-border-${risk}`;
}

function sourceTag(source) {
  if (!source) return "";
  const cls = source === "live" ? "source-live" : "source-simulated";
  const label = source === "live" ? "LIVE" : "SIM";
  return `<span class="source-tag ${cls}">${label}</span>`;
}

function fmt(value, digits = 0) {
  if (value === null || value === undefined) return "--";
  return Number(value).toFixed(digits);
}

// Builds a smooth SVG polyline from a rolling window of heart-rate
// values -- the card's "live trace", the signature visual element.
function buildSparkline(values) {
  const width = 260;
  const height = 34;
  const pad = 3;

  if (!values || values.length < 2) {
    // Flat baseline while data accumulates, so the layout doesn't jump
    return `<line x1="0" y1="${height / 2}" x2="${width}" y2="${height / 2}" class="trace-line" stroke-dasharray="2 4" opacity="0.3" />`;
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;

  const points = values.map((v, i) => {
    const x = (i / (values.length - 1)) * width;
    const y = height - pad - ((v - min) / range) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return `<polyline class="trace-line" points="${points.join(" ")}" />`;
}

let hasRenderedOnce = false;

function renderWard() {
  const grid = document.getElementById("wardGrid");
  let visible = Object.values(patients);
  if (filterMyPatients && myPatientIds) {
    visible = visible.filter((p) => myPatientIds.has(p.id));
  }
  if (sortMode === "risk") {
    visible = visible.sort((a, b) => {
      const rankA = RISK_RANK[a.latestVitals?.news2_risk] ?? RISK_RANK.unknown;
      const rankB = RISK_RANK[b.latestVitals?.news2_risk] ?? RISK_RANK.unknown;
      return rankA - rankB;
    });
  } else {
    visible = visible.sort((a, b) => a.bed_number.localeCompare(b.bed_number, undefined, { numeric: true }));
  }
  const cards = visible.map(renderPatientCard).join("");
  grid.innerHTML = cards || `<div class="no-alerts" style="grid-column:1/-1;">No patients match this filter.</div>`;
  grid.classList.toggle("animate-in", !hasRenderedOnce);
  hasRenderedOnce = true;
}

function renderPatientCard(patient) {
  const v = patient.latestVitals || {};
  const news2 = v.news2_score;
  const risk = v.news2_risk;
  const trace = buildSparkline(hrHistory[patient.id]);

  return `
    <a class="patient-card ${riskBorderClass(risk)}" href="patient.html?id=${encodeURIComponent(patient.id)}">
      <div class="patient-card-header">
        <div class="news2-badge ${news2Class(risk)}">${news2 ?? "--"}</div>
        <div>
          <div class="patient-card-title">${patient.name} ${patient.isolation_required ? `<span style="color:var(--risk-high); font-size:0.75rem;">⚠ ISOLATION</span>` : ""}</div>
          <div class="patient-card-sub">Bed ${patient.bed_number}${patient.age ? `, ${patient.age}y` : ""} &middot; ${patient.surgery_type || ""}</div>
        </div>
      </div>
      <svg class="trace-strip" viewBox="0 0 260 34" preserveAspectRatio="none">${trace}</svg>
      <div class="vitals-row">
        <div class="vital-item"><span class="vital-label">HR</span> <span class="vital-value vital-hr-color">${fmt(v.heart_rate)} bpm ${sourceTag(v.heart_rate_source)}</span></div>
        <div class="vital-item"><span class="vital-label">SpO2</span> <span class="vital-value vital-spo2-color">${fmt(v.spo2)}% ${sourceTag(v.spo2_source)}</span></div>
        <div class="vital-item"><span class="vital-label">RR</span> <span class="vital-value vital-resp-color">${fmt(v.resp_rate)}/min ${sourceTag(v.resp_rate_source)}</span></div>
        <div class="vital-item"><span class="vital-label">Temp</span> <span class="vital-value vital-temp-color">${fmt(v.temperature, 1)}°C ${sourceTag(v.temperature_source)}</span></div>
        <div class="vital-item"><span class="vital-label">BP sys</span> <span class="vital-value vital-bp-color">${fmt(v.systolic_bp)} ${sourceTag(v.systolic_bp_source)}</span></div>
        <div class="vital-item"><span class="vital-label">ML risk</span> <span class="vital-value">${v.ml_risk_score != null ? (v.ml_risk_score * 100).toFixed(0) + "%" : "--"}</span></div>
      </div>
    </a>
  `;
}

function renderAlertBanner() {
  const banner = document.getElementById("alertBanner");
  let alerts = Object.values(activeAlerts);
  if (filterMyPatients && myPatientIds) {
    alerts = alerts.filter((a) => myPatientIds.has(a.patientId));
  }
  if (alerts.length === 0) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }
  banner.classList.remove("hidden");
  banner.innerHTML = alerts.map(renderAlertRow).join("");

  // Wire up acknowledge + escalate buttons after render
  banner.querySelectorAll("[data-ack-id]").forEach((btn) => {
    btn.addEventListener("click", () => acknowledgeAlert(btn.dataset.ackId));
  });
  banner.querySelectorAll("[data-escalate-id]").forEach((btn) => {
    btn.addEventListener("click", () => escalateAlert(btn.dataset.escalateId));
  });
}

function renderAlertRow(alert) {
  const sevClass = alert.severity === "critical" ? "alert-severity-critical" : "alert-severity-warning";
  const sourceLabel = alertSourceLabel(alert.source);
  const user = getStoredUser();
  const ackControl = canAcknowledgeAlerts(user?.role)
    ? `<button data-ack-id="${alert.id}">Acknowledge</button>`
    : `<span class="ack-disabled-note">View only</span>`;
  const escalateControl =
    canAcknowledgeAlerts(user?.role) && alert.severity === "critical"
      ? `<button data-escalate-id="${alert.id}" style="background:transparent; border:1px solid var(--risk-high); color:var(--risk-high);">Escalate</button>`
      : "";
  return `
    <div class="alert-row">
      <span class="${sevClass}">${alert.severity.toUpperCase()}</span>
      <span>${alert.patientName} (Bed ${alert.bedNumber})</span>
      <span>${alert.message}</span>
      <span style="color:#888;font-size:0.8rem;">${sourceLabel}</span>
      ${escalateControl}
      ${ackControl}
    </div>
  `;
}

async function escalateAlert(alertId) {
  const target = confirm("Escalate to Rapid Response Team? Click Cancel to escalate to the on-duty Doctor instead.")
    ? "rapid_response"
    : "doctor";
  await authFetch(apiUrl(`/api/alerts/${alertId}/escalate`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ escalated_to: target }),
  });
}

async function acknowledgeAlert(alertId) {
  const previous = activeAlerts[alertId];
  delete activeAlerts[alertId]; // optimistic UI update
  renderAlertBanner();
  try {
    const res = await authFetch(apiUrl(`/api/alerts/${alertId}/acknowledge`), { method: "POST" });
    if (res.status === 403) {
      // Shouldn't normally happen since the button is hidden for
      // roles that can't acknowledge, but the server is the real
      // enforcement point -- restore the alert if it does.
      activeAlerts[alertId] = previous;
      renderAlertBanner();
      alert("Your role does not have permission to acknowledge alerts.");
    }
  } catch (e) {
    console.error("Failed to acknowledge alert", e);
    // In a full offline-first build this would queue and retry (see
    // the Flutter app's offline_queue.dart for the equivalent pattern).
  }
}

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  const specialtyTag = user.specialty ? ` &middot; ${specialtyLabel(user.specialty)}` : "";
  el.innerHTML = `${user.fullName}${specialtyTag} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;

  const navEl = document.getElementById("navLinks");
  if (navEl) {
    navEl.innerHTML = getNavLinksForRole(user.role)
      .filter((l) => l.href !== "index.html") // don't link to the page we're already on
      .map((l) => `<a href="${l.href}" class="back-link" style="margin-right:0;">${l.label}</a>`)
      .join("");
  }

  if (user.role === "doctor") {
    const toggleEl = document.getElementById("myPatientsToggle");
    if (toggleEl) {
      toggleEl.classList.remove("hidden");
      toggleEl.addEventListener("click", () => {
        filterMyPatients = !filterMyPatients;
        toggleEl.textContent = filterMyPatients ? "Showing: My Patients" : "Showing: All Patients";
        toggleEl.classList.toggle("status-connected", filterMyPatients);
        renderWard();
        renderAlertBanner();
      });
    }
  }

  const sortToggleEl = document.getElementById("sortModeToggle");
  if (sortToggleEl) {
    sortToggleEl.classList.remove("hidden");
    sortToggleEl.addEventListener("click", () => {
      sortMode = sortMode === "bed" ? "risk" : "bed";
      sortToggleEl.textContent = sortMode === "risk" ? "Sort: Sickest First" : "Sort: By Bed";
      renderWard();
    });
  }
}

async function loadMyPatientIds() {
  const user = getStoredUser();
  if (user?.role !== "doctor") return;
  try {
    const res = await authFetch(apiUrl("/api/doctors/me/tasks"));
    const tasks = await res.json();
    myPatientIds = new Set((tasks.my_patients || []).map((p) => p.id));
  } catch (e) {
    // non-critical
  }
}

async function loadInitialData() {
  const [patientsRes, alertsRes] = await Promise.all([
    authFetch(apiUrl(`/api/wards/${WARD_ID}/patients`)),
    authFetch(apiUrl(`/api/wards/${WARD_ID}/alerts`)),
    loadMyPatientIds(),
  ]);
  const patientList = await patientsRes.json();
  const alertList = await alertsRes.json();

  patients = {};
  patientList.forEach((p) => (patients[p.id] = p));

  activeAlerts = {};
  alertList.forEach((a) => {
    activeAlerts[a.id] = {
      id: a.id,
      patientName: a.patient_name,
      bedNumber: a.bed_number,
      source: a.source,
      severity: a.severity,
      message: a.message,
    };
  });

  renderWard();
  renderAlertBanner();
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
    setTimeout(connectWebSocket, 2000); // simple auto-reconnect
  };

  ws.onerror = () => ws.close();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);

    if (msg.type === "vitals_update") {
      if (patients[msg.patientId]) {
        patients[msg.patientId].latestVitals = msg.vitals;

        if (msg.vitals.heart_rate != null) {
          if (!hrHistory[msg.patientId]) hrHistory[msg.patientId] = [];
          hrHistory[msg.patientId].push(msg.vitals.heart_rate);
          if (hrHistory[msg.patientId].length > HR_HISTORY_LENGTH) {
            hrHistory[msg.patientId].shift();
          }
        }

        renderWard();
      }
      const mlTag = document.getElementById("mlModeStatus");
      if (mlTag && msg.vitals.ml_using_real_model !== undefined) {
        mlTag.textContent = msg.vitals.ml_using_real_model ? "ML: trained model" : "ML: heuristic (untrained)";
      }
    }

    if (msg.type === "new_alert") {
      activeAlerts[msg.alert.id] = msg.alert;
      renderAlertBanner();
    }
  };
}

async function loadOverdueOrders() {
  const user = getStoredUser();
  if (!(user?.role === "nurse" || user?.role === "doctor")) return; // matches server-side require_role on this endpoint

  try {
    const res = await authFetch(apiUrl(`/api/wards/${WARD_ID}/orders/pending`));
    if (!res.ok) return;
    const orders = await res.json();
    const overdue = orders.filter((o) => o.is_overdue);
    renderOverdueBanner(overdue);
  } catch (e) {
    // non-critical widget -- fail silently rather than disrupt the main ward view
  }
}

function renderOverdueBanner(overdue) {
  const banner = document.getElementById("overdueOrdersBanner");
  if (!banner) return;
  if (overdue.length === 0) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }
  banner.classList.remove("hidden");
  banner.innerHTML = overdue
    .map(
      (o) => `
      <div class="alert-row">
        <span class="alert-severity-warning">OVERDUE</span>
        <span>${o.patient_name} (Bed ${o.bed_number})</span>
        <span>${o.order_type.toUpperCase()} &middot; ${o.test_name} &middot; ${o.priority.toUpperCase()}</span>
      </div>
    `
    )
    .join("");
}

// index.html is the nurse/doctor ward view. Other roles land here too
// (login always redirects to index.html first), so send them straight
// to the page that's actually theirs instead of showing a broken,
// permission-denied ward grid.
function redirectToRoleHome() {
  const user = getStoredUser();
  if (!user) return false;
  const roleHome = {
    pharmacist: "pharmacy.html",
    hospital_admin: "admin.html",
    radiology: "department.html?dept=radiology",
    pathology: "department.html?dept=pathology",
    mlt: "department.html?dept=mlt",
    blood_bank: "blood-bank.html",
    ot: "theatre.html",
    icu: "icu.html",
    allied_service: "services.html",
  };
  if (roleHome[user.role]) {
    window.location.href = roleHome[user.role];
    return true;
  }
  return false;
}

if (requireAuth() && !redirectToRoleHome()) {
  renderUserBadge();
  loadInitialData();
  loadOverdueOrders();
  setInterval(loadOverdueOrders, 15000); // lightweight polling, separate from the websocket vitals/alerts stream
  connectWebSocket();
}
