// tasks.js — consolidated worklist page, shared by doctors and nurses.
// Doctors see their pending orders + patients (by attending physician).
// Nurses see patients due for a vitals check + medication doses due
// against the MAR. Ward-wide for nurses, since there's no per-nurse
// bed-assignment model in this system.

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function fmtTime(iso) {
  if (!iso) return "--";
  return new Date(iso).toLocaleString();
}

// ---- Doctor worklist ----
async function loadDoctorTasks() {
  const res = await authFetch(`/api/doctors/me/tasks?ward_id=${getCurrentWardId()}`);
  if (res.status === 403) return;
  const tasks = await res.json();
  renderPendingOrders(tasks.my_pending_orders || []);
  renderMyPatients(tasks.my_patients || []);
}

function renderPendingOrders(orders) {
  const list = document.getElementById("pendingOrdersList");
  if (orders.length === 0) {
    list.innerHTML = `<div class="no-alerts">No pending orders awaiting results.</div>`;
    return;
  }
  const now = Date.now();
  list.innerHTML = orders
    .map((o) => {
      const overdue = o.due_at && new Date(o.due_at).getTime() < now;
      return `
      <a href="patient.html?id=${encodeURIComponent(o.patient_id)}" class="order-card" style="display:block; text-decoration:none; color:inherit; ${overdue ? "border-color: var(--risk-high);" : ""}">
        <div class="order-card-header">
          <span>${o.patient_name} (Bed ${o.bed_number}) &middot; ${o.order_type.toUpperCase()} &middot; ${o.test_name} &middot; <span class="order-priority-${o.priority}">${o.priority.toUpperCase()}</span></span>
          <span class="order-status-${o.status}">${overdue ? "OVERDUE" : o.status.replace("_", " ").toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
          Ordered ${fmtTime(o.created_at)}${o.due_at ? ` &middot; due by ${fmtTime(o.due_at)}` : ""}
        </div>
      </a>
    `;
    })
    .join("");
}

function renderMyPatients(patients) {
  const list = document.getElementById("myPatientsList");
  if (patients.length === 0) {
    list.innerHTML = `<div class="no-alerts">No patients currently assigned to you as attending physician.</div>`;
    return;
  }
  list.innerHTML = patients
    .map(
      (p) => `
      <a href="patient.html?id=${encodeURIComponent(p.id)}" class="order-card" style="display:block; text-decoration:none; color:inherit;">
        <div class="order-card-header">
          <span>${p.name} &middot; Bed ${p.bed_number}${p.age ? `, ${p.age}y` : ""}</span>
          <span style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted);">${p.acuity_level ? p.acuity_level.toUpperCase() : ""}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
          ${p.diagnosis || p.chief_complaint || p.surgery_type || "No diagnosis recorded"}
        </div>
      </a>
    `
    )
    .join("");
}

// ---- Nurse worklist ----
async function loadNurseTasks() {
  const res = await authFetch(`/api/nurses/me/tasks?ward_id=${getCurrentWardId()}`);
  if (res.status === 403) return;
  const tasks = await res.json();
  renderVitalsDue(tasks.vitals_due || []);
  renderMedsDue(tasks.meds_due || []);
  loadBhtRenewalDue();
}

async function loadBhtRenewalDue() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/bht-renewal-due`);
  if (!res.ok) return;
  const patients = await res.json();
  const section = document.getElementById("bhtRenewalSection");
  const list = document.getElementById("bhtRenewalList");
  if (!section || !list) return;
  if (patients.length === 0) {
    section.classList.add("hidden");
    return;
  }
  section.classList.remove("hidden");
  list.innerHTML = patients
    .map((p) => {
      const days = Math.floor((Date.now() - new Date(p.admission_date).getTime()) / (1000 * 60 * 60 * 24));
      return `
      <a href="patient.html?id=${encodeURIComponent(p.id)}" class="order-card" style="display:block; text-decoration:none; color:inherit; border-color: var(--risk-medium);">
        <div class="order-card-header">
          <span>${p.name} (Bed ${p.bed_number})</span>
          <span class="order-priority-urgent">${days} days admitted — BHT renewal due</span>
        </div>
      </a>
    `;
    })
    .join("");
}

function renderVitalsDue(patients) {
  const list = document.getElementById("vitalsDueList");
  if (patients.length === 0) {
    list.innerHTML = `<div class="no-alerts">All patients have a recent vitals reading.</div>`;
    return;
  }
  list.innerHTML = patients
    .map(
      (p) => `
      <a href="patient.html?id=${encodeURIComponent(p.patient_id)}" class="order-card" style="display:block; text-decoration:none; color:inherit; border-color: var(--risk-medium);">
        <div class="order-card-header">
          <span>${p.patient_name} (Bed ${p.bed_number})</span>
          <span class="order-priority-urgent">${p.last_reading_at ? `Last reading ${fmtTime(p.last_reading_at)}` : "No readings yet"}</span>
        </div>
      </a>
    `
    )
    .join("");
}

function renderMedsDue(meds) {
  const list = document.getElementById("medsDueList");
  if (meds.length === 0) {
    list.innerHTML = `<div class="no-alerts">No scheduled doses currently due.</div>`;
    return;
  }
  list.innerHTML = meds
    .map(
      (m) => `
      <a href="patient.html?id=${encodeURIComponent(m.patient_id)}" class="order-card" style="display:block; text-decoration:none; color:inherit; ${m.overdue ? "border-color: var(--risk-high);" : ""}">
        <div class="order-card-header">
          <span>${m.patient_name} (Bed ${m.bed_number}) &middot; ${m.medicine_name} ${m.dosage} &middot; ${m.scheduled_time}</span>
          <span class="${m.overdue ? "order-priority-stat" : "order-priority-urgent"}">${m.overdue ? "OVERDUE" : "DUE"}</span>
        </div>
      </a>
    `
    )
    .join("");
}

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role === "doctor") {
    document.getElementById("vitalsDueSection").classList.add("hidden");
    document.getElementById("medsDueSection").classList.add("hidden");
    renderUserBadge();
    loadDoctorTasks();
    setInterval(loadDoctorTasks, 15000);
  } else if (user?.role === "nurse") {
    document.getElementById("pendingOrdersSection").classList.add("hidden");
    document.getElementById("myPatientsSection").classList.add("hidden");
    renderUserBadge();
    loadNurseTasks();
    setInterval(loadNurseTasks, 15000);
  } else {
    document.body.innerHTML = "<p style='padding:24px'>Nurse or doctor access required. <a href='index.html'>Back to ward</a></p>";
  }
}
