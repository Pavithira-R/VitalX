// compliance.js — admin Compliance & Quality Assurance dashboard, built
// against the MoH DH/PU/RH management manual gap analysis: quality
// indicators (Annexure I), supervision checklist (Ch.20), essential
// drugs (Annexure II), notifiable disease notifications (Ch.10 §10.5),
// medico-legal cases (Ch.12), ADR reports (Ch.19 §19.10), drug
// condemnation board approval (Ch.19 §19.11), and the annual bed/staff
// return (Ch.10 §10.8).

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function wardUrl(path) {
  return `/api/wards/${getCurrentWardId()}${path}`;
}

function wardUrl(path) {
  return `/api/wards/${getCurrentWardId()}${path}`;
}

// ---- Ward management ----
async function loadWards() {
  const res = await authFetch("/api/wards");
  const wards = await res.json();
  document.getElementById("wardsList").innerHTML = wards
    .map((w) => `<span class="role-pill" style="margin:3px; display:inline-block;">${w.name} — ${w.ward_type} (${w.institution_type})</span>`)
    .join("");
}

function renderCreateWardArea() {
  const area = document.getElementById("createWardArea");
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="newWardName" placeholder="Ward name" class="login-input" style="flex:1; min-width:180px;" />
        <select id="newWardType" class="login-input" style="max-width:150px;">
          <option value="general">General</option>
          <option value="surgical">Surgical</option>
          <option value="medical">Medical</option>
          <option value="maternity">Maternity</option>
          <option value="pediatric">Pediatric</option>
          <option value="icu">ICU</option>
        </select>
        <select id="newWardInstitution" class="login-input" style="max-width:150px;">
          <option value="small_dh">Small DH</option>
          <option value="large_dh">Large DH</option>
          <option value="pu">Peripheral Unit</option>
          <option value="rh">Rural Hospital</option>
        </select>
        <input type="number" id="newWardBedCount" placeholder="Bed count" value="6" min="1" class="login-input" style="max-width:120px;" />
      </div>
      <button id="createWardBtn" style="margin-top:10px; max-width:160px;">Create Ward</button>
    </div>
  `;
  document.getElementById("createWardBtn").addEventListener("click", async () => {
    const name = document.getElementById("newWardName").value.trim();
    if (!name) { alert("Enter a ward name."); return; }
    const res = await authFetch("/api/admin/wards", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name, ward_type: document.getElementById("newWardType").value,
        institution_type: document.getElementById("newWardInstitution").value,
        bed_count: parseInt(document.getElementById("newWardBedCount").value, 10) || 6,
      }),
    });
    if (res.ok) {
      document.getElementById("newWardName").value = "";
      loadWards();
    } else {
      alert("Could not create the ward.");
    }
  });
}

// ---- IMMR + HAI rate ----
function initImmrSelectors() {
  const yearSelect = document.getElementById("immrYear");
  const currentYear = new Date().getFullYear();
  yearSelect.innerHTML = [currentYear, currentYear - 1].map((y) => `<option value="${y}">${y}</option>`).join("");
  document.getElementById("immrQuarter").value = Math.ceil((new Date().getMonth() + 1) / 3);
  document.getElementById("loadImmrBtn").addEventListener("click", loadImmr);
}

async function loadImmr() {
  const year = document.getElementById("immrYear").value;
  const quarter = document.getElementById("immrQuarter").value;
  const res = await authFetch(wardUrl(`/immr?year=${year}&quarter=${quarter}`));
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById("immrGrid").innerHTML = [
    ["Admissions", data.admissions], ["Discharges", data.discharges], ["Deaths", data.deaths_total],
    ["Deaths within 24h", data.deaths_within_24h], ["Referred for Inquest", data.deaths_referred_for_inquest],
    ["Patient-Days", data.patient_days ?? "--"],
  ].map(([label, value]) => `<div class="summary-tile"><div class="label">${label}</div><div class="value">${value}</div></div>`).join("");
}

async function loadHaiRate() {
  const res = await authFetch(wardUrl("/hai-rate"));
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById("haiRateGrid").innerHTML = [
    ["HAI Cases", data.hai_cases], ["Total Admissions", data.total_admissions],
    ["HAI Rate", data.hai_rate_pct !== null ? `${data.hai_rate_pct}%` : "--"],
  ].map(([label, value]) => `<div class="summary-tile"><div class="label">${label}</div><div class="value">${value}</div></div>`).join("");
}

// ---- Inpatient Disease Register ----
async function loadDiseaseRegister() {
  const res = await authFetch(wardUrl("/inpatient-disease-register"));
  if (!res.ok) return;
  const rows = await res.json();
  const body = document.getElementById("diseaseRegisterBody");
  body.innerHTML = rows.length === 0
    ? `<tr><td colspan="7" style="color:var(--text-faint);">No ICD-coded patients yet.</td></tr>`
    : rows.map((p) => `
        <tr>
          <td>${p.mrn || "--"}</td>
          <td>${p.name}</td>
          <td>${p.age ?? "--"}</td>
          <td>${p.gender || "--"}</td>
          <td>${p.icd_code}</td>
          <td>${p.diagnosis || "--"}</td>
          <td style="color:${p.discharged_at ? "var(--risk-low)" : "var(--text-muted)"};">${p.discharged_at ? new Date(p.discharged_at).toLocaleDateString() : "current"}</td>
        </tr>
      `).join("");
}

// ---- HAI cases ----
async function loadHaiCases() {
  const res = await authFetch(wardUrl("/hai-cases"));
  if (!res.ok) return;
  const cases = await res.json();
  const el = document.getElementById("haiCasesList");
  el.innerHTML = cases.length === 0
    ? `<div class="no-alerts">No HAI cases logged for this ward.</div>`
    : cases.map((c) => `
        <div class="order-card">
          <div class="order-card-header">
            <span>${c.infection_type.replace("_", " ")} &middot; ${c.patient_name} (Bed ${c.bed_number})</span>
            <span style="color:${c.icn_sign_off ? "var(--risk-low)" : "var(--risk-medium)"}; font-family:var(--font-mono); font-size:0.75rem;">
              ${c.icn_sign_off ? "ICN SIGNED OFF" : "AWAITING ICN REVIEW"}
            </span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
            Onset ${c.onset_date} &middot; ${c.surveillance_method.replace("_", " ")}${c.suspected_source ? ` &middot; Source: ${c.suspected_source}` : ""}
          </div>
          ${!c.icn_sign_off ? `<button data-case-id="${c.id}" class="bed-btn bed-btn-primary" style="margin-top:8px;">ICN Sign Off</button>` : ""}
        </div>
      `).join("");
  el.querySelectorAll("[data-case-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const notes = prompt("ICN notes (optional):") || null;
      await authFetch(`/api/hai-cases/${btn.dataset.caseId}/icn-sign-off`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ icn_notes: notes }),
      });
      loadHaiCases();
    });
  });
}

// ---- Inter-institutional referrals ----
async function loadFacilityReferrals() {
  const res = await authFetch(wardUrl("/facility-referrals"));
  if (!res.ok) return;
  const referrals = await res.json();
  const el = document.getElementById("facilityReferralsList");
  el.innerHTML = referrals.length === 0
    ? `<div class="no-alerts">No inter-institutional referrals for this ward.</div>`
    : referrals.map((r) => `
        <div class="order-card">
          <div class="order-card-header">
            <span>${r.direction === "back_referral" ? "BACK-REFERRAL" : "OUTBOUND"} &middot; ${r.patient_name} (Bed ${r.bed_number}) &middot; ${r.receiving_institution}</span>
            <span class="order-status-${r.status === "acknowledged" ? "completed" : r.status === "transferred" ? "in_progress" : "ordered"}">${r.status.toUpperCase()}</span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">${r.reason}${r.transport_arrangement ? ` &middot; Transport: ${r.transport_arrangement}` : ""}</div>
        </div>
      `).join("");
}

// ---- ABC drug analysis ----
async function loadAbcAnalysis() {
  const res = await authFetch(wardUrl("/abc-analysis"));
  if (!res.ok) return;
  const items = await res.json();
  const el = document.getElementById("abcAnalysisList");
  if (items.length === 0) {
    el.innerHTML = `<div class="no-alerts">No dispensing history yet to categorize.</div>`;
    return;
  }
  const catColor = { A: "var(--risk-high)", B: "var(--risk-medium)", C: "var(--text-muted)" };
  el.innerHTML = items
    .map((i) => `<span class="role-pill" style="margin:3px; display:inline-block; color:${catColor[i.category]};">
        ${i.category}: ${i.medicine_name} (${i.dispense_count}, ${i.cumulative_pct}% cumulative)
      </span>`)
    .join("");
}

// ---- Cold chain log ----
async function loadColdChain() {
  const res = await authFetch(wardUrl("/cold-chain"));
  if (!res.ok) return;
  const entries = await res.json();
  const el = document.getElementById("coldChainList");
  el.innerHTML = entries.length === 0
    ? `<div class="no-alerts">No cold-chain temperature entries logged.</div>`
    : entries.slice(0, 20).map((e) => `
        <div class="order-card">
          <div class="order-card-header">
            <span>${e.unit_name} &middot; ${e.temperature_c}°C</span>
            <span style="color:${e.within_range ? "var(--risk-low)" : "var(--risk-high)"}; font-family:var(--font-mono); font-size:0.75rem;">
              ${e.within_range ? "WITHIN RANGE" : "OUT OF RANGE"}
            </span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${e.recorded_by} &middot; ${new Date(e.created_at).toLocaleString()}</div>
        </div>
      `).join("");
}

// ---- Training log ----
async function loadTrainingLog() {
  const res = await authFetch(wardUrl("/training"));
  if (!res.ok) return;
  const entries = await res.json();
  const el = document.getElementById("trainingLogList");
  el.innerHTML = entries.length === 0
    ? `<div class="no-alerts">No ward conferences or training sessions logged.</div>`
    : entries.map((e) => `
        <div class="order-card">
          <div class="order-card-header">
            <span>${e.title} &middot; ${e.training_type.replace("_", " ")}</span>
            <span style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted);">${e.training_date}</span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">Conducted by ${e.conducted_by}${e.attendees ? ` &middot; Attendees: ${e.attendees}` : ""}</div>
        </div>
      `).join("");
}

function renderTrainingCreateArea() {
  const area = document.getElementById("trainingCreateArea");
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="trainingTitle" placeholder="Title" class="login-input" style="flex:1; min-width:180px;" />
        <select id="trainingType" class="login-input" style="max-width:170px;">
          <option value="ward_conference">Ward Conference</option>
          <option value="orientation">Orientation</option>
          <option value="in_service">In-Service Training</option>
        </select>
        <input type="date" id="trainingDate" class="login-input" style="max-width:170px;" />
      </div>
      <input type="text" id="trainingAttendees" placeholder="Attendees (names or count)" class="login-input" style="margin-top:10px;" />
      <button id="trainingSaveBtn" style="margin-top:10px; max-width:160px;">Log Training</button>
    </div>
  `;
  document.getElementById("trainingDate").valueAsDate = new Date();
  document.getElementById("trainingSaveBtn").addEventListener("click", async () => {
    const title = document.getElementById("trainingTitle").value.trim();
    if (!title) { alert("Enter a title."); return; }
    await authFetch(wardUrl("/training"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title, training_type: document.getElementById("trainingType").value,
        training_date: document.getElementById("trainingDate").value,
        attendees: document.getElementById("trainingAttendees").value.trim() || null,
      }),
    });
    document.getElementById("trainingTitle").value = "";
    document.getElementById("trainingAttendees").value = "";
    loadTrainingLog();
  });
}

// ---- Quality indicators ----
async function loadQualityIndicators() {
  const res = await authFetch(wardUrl("/quality-indicators"));
  const rows = await res.json();
  const body = document.getElementById("qualityIndicatorsBody");
  body.innerHTML = rows
    .map(
      (r, i) => `
      <tr>
        <td>${r.area}</td>
        <td>${r.indicator}</td>
        <td style="font-family:var(--font-mono); font-size:0.78rem;">${r.standard}</td>
        <td style="font-family:var(--font-mono); font-size:0.78rem;">${r.deficiency}</td>
        <td><input type="text" class="login-input" id="actionTaken-${i}" placeholder="Action taken..." style="padding:6px 8px; font-size:0.78rem;" /></td>
      </tr>
    `
    )
    .join("");
}

// ---- Supervision checklist ----
async function loadSupervision() {
  const res = await authFetch(wardUrl("/supervision-checklist"));
  const items = await res.json();
  const body = document.getElementById("supervisionBody");
  body.innerHTML = items
    .map((item) => {
      const overdue = !item.last_completed_at || isOverdue(item.last_completed_at, item.frequency);
      return `
      <tr>
        <td>${item.item_name}</td>
        <td style="text-transform:capitalize;">${item.frequency}</td>
        <td style="font-family:var(--font-mono); font-size:0.75rem; color:${overdue ? "var(--risk-high)" : "var(--risk-low)"};">
          ${item.last_completed_at ? `${new Date(item.last_completed_at).toLocaleString()} (${item.last_completed_by})` : "Never completed"}
        </td>
        <td><button data-item-id="${item.id}" class="bed-btn">Mark Done</button></td>
      </tr>
    `;
    })
    .join("");
  body.querySelectorAll("[data-item-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(wardUrl("/supervision-checklist/complete"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: btn.dataset.itemId }),
      });
      loadSupervision();
    });
  });
}

function isOverdue(lastCompletedAt, frequency) {
  const hoursSince = (Date.now() - new Date(lastCompletedAt).getTime()) / (1000 * 60 * 60);
  return frequency === "daily" ? hoursSince > 24 : hoursSince > 24 * 30;
}

// ---- Essential drugs missing ----
async function loadEssentialDrugsMissing() {
  const res = await authFetch(wardUrl("/essential-drugs-missing"));
  const missing = await res.json();
  const el = document.getElementById("essentialDrugsMissing");
  if (missing.length === 0) {
    el.innerHTML = `<div class="no-alerts">All essential drugs (Annexure II) are stocked.</div>`;
    return;
  }
  el.innerHTML = missing
    .map((d) => `<span class="role-pill" style="margin:3px; display:inline-block; color:var(--risk-high); border-color:rgba(211,39,62,0.3);">${d.medicine_name} (${d.category})</span>`)
    .join("");
}

// ---- Notifiable disease notifications ----
async function loadNotifications() {
  const res = await authFetch(wardUrl("/disease-notifications"));
  const notifications = await res.json();
  const el = document.getElementById("notificationsList");
  if (notifications.length === 0) {
    el.innerHTML = `<div class="no-alerts">No notifiable disease notifications on record for this ward.</div>`;
    return;
  }
  el.innerHTML = notifications
    .map(
      (n) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${n.disease_name} &middot; ${n.patient_name} (Bed ${n.bed_number})</span>
          <span style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted);">${new Date(n.notified_at).toLocaleString()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
          Notified to ${n.notified_to} by ${n.notified_by}${n.notes ? ` — ${n.notes}` : ""}
        </div>
      </div>
    `
    )
    .join("");
}

// ---- Medico-legal cases ----
async function loadMedicoLegal() {
  const res = await authFetch(wardUrl("/medico-legal"));
  const cases = await res.json();
  const el = document.getElementById("medicoLegalList");
  if (cases.length === 0) {
    el.innerHTML = `<div class="no-alerts">No medico-legal cases on record for this ward.</div>`;
    return;
  }
  const typeLabels = { mlr_exam: "MLR Exam", postmortem: "Postmortem", dying_declaration: "Dying Declaration", police_custody_death: "Police Custody Death" };
  el.innerHTML = cases
    .map(
      (c) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${typeLabels[c.case_type] || c.case_type} &middot; ${c.patient_name} (Bed ${c.bed_number})</span>
          <span style="font-family:var(--font-mono); font-size:0.75rem; color:${c.conflict_of_interest ? "var(--risk-high)" : "var(--text-muted)"};">
            ${c.conflict_of_interest ? "CONFLICT OF INTEREST" : new Date(c.created_at).toLocaleDateString()}
          </span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
          ${c.referred_to ? `Referred to: ${c.referred_to} &middot; ` : ""}${c.reason || ""}
        </div>
      </div>
    `
    )
    .join("");
}

// ---- ADR reports ----
async function loadAdrs() {
  const res = await authFetch(wardUrl("/adverse-drug-reactions"));
  const adrs = await res.json();
  const el = document.getElementById("adrList");
  if (adrs.length === 0) {
    el.innerHTML = `<div class="no-alerts">No adverse drug reactions reported for this ward.</div>`;
    return;
  }
  el.innerHTML = adrs
    .map(
      (a) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${a.medicine_name} &middot; ${a.patient_name} (Bed ${a.bed_number})</span>
          <span class="order-priority-${a.severity === "severe" ? "stat" : a.severity === "moderate" ? "urgent" : "routine"}">${a.severity.toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.78rem;">${a.reaction_description}</div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-top:6px;">
          ${a.batch_number ? `Batch: ${a.batch_number} &middot; ` : ""}${a.manufacturer ? `Mfr: ${a.manufacturer} &middot; ` : ""}Reported by ${a.reported_by}
        </div>
      </div>
    `
    )
    .join("");
}

// ---- Pending drug condemnations ----
async function loadCondemnations() {
  const res = await authFetch(wardUrl("/pending-condemnations"));
  const items = await res.json();
  const el = document.getElementById("condemnationsList");
  if (items.length === 0) {
    el.innerHTML = `<div class="no-alerts">No condemned-drug entries awaiting board approval.</div>`;
    return;
  }
  el.innerHTML = items
    .map(
      (c) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${c.medicine_name} &middot; ${c.change_qty} units</span>
          <span class="order-priority-stat">AWAITING BOARD APPROVAL</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted); margin-bottom:8px;">
          Logged by ${c.performed_by} &middot; ${new Date(c.created_at).toLocaleString()}${c.notes ? ` &middot; ${c.notes}` : ""}
        </div>
        <button data-adj-id="${c.id}" class="bed-btn bed-btn-primary">Approve (Gen.47)</button>
      </div>
    `
    )
    .join("");
  el.querySelectorAll("[data-adj-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const boardMembers = prompt("Names of the 3 approving board members:");
      if (!boardMembers) return;
      await authFetch(`/api/inventory-adjustments/${btn.dataset.adjId}/approve`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ board_members: boardMembers }),
      });
      loadCondemnations();
    });
  });
}

// ---- Annual bed/staff return ----
async function loadAnnualReturn() {
  const res = await authFetch(wardUrl("/annual-return"));
  const data = await res.json();
  const el = document.getElementById("annualReturnArea");
  const bedRows = Object.entries(data.beds_by_type).map(([type, count]) => `<div>${type}: <strong>${count}</strong></div>`).join("");
  const staffRows = Object.entries(data.staff_by_role).map(([role, count]) => `<div>${roleLabel(role)}: <strong>${count}</strong></div>`).join("");
  el.innerHTML = `
    <div class="summary-grid">
      <div class="summary-tile"><div class="label">Total Beds</div><div class="value">${data.total_beds}</div></div>
      <div class="summary-tile"><div class="label">Total Staff</div><div class="value">${data.total_staff}</div></div>
    </div>
    <div style="display:flex; gap:60px; margin-top:16px; font-family:var(--font-mono); font-size:0.85rem;">
      <div><strong>Beds by type</strong>${bedRows}</div>
      <div><strong>Staff by role</strong>${staffRows}</div>
    </div>
    <div style="font-family:var(--font-mono); font-size:0.7rem; color:var(--text-faint); margin-top:12px;">As of ${new Date(data.as_of).toLocaleString()}</div>
  `;
}

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role !== "hospital_admin") {
    document.body.innerHTML = "<p style='padding:24px'>Admin access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadWards();
    renderCreateWardArea();
    loadQualityIndicators();
    initImmrSelectors();
    loadImmr();
    loadHaiRate();
    loadDiseaseRegister();
    loadHaiCases();
    loadFacilityReferrals();
    loadAbcAnalysis();
    loadColdChain();
    renderTrainingCreateArea();
    loadTrainingLog();
    loadSupervision();
    loadEssentialDrugsMissing();
    loadNotifications();
    loadMedicoLegal();
    loadAdrs();
    loadCondemnations();
    loadAnnualReturn();
  }
}
