// beds.js — bed occupancy dashboard with full ADT workflow.

let beds = [];
let expandedBedId = null; // which bed card currently has an open admit/transfer form

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function canPerformAdt(role) {
  return role === "nurse" || role === "doctor";
}

async function loadBeds() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/beds`);
  beds = await res.json();
  renderBeds();
}

function statusBorderClass(status) {
  return {
    vacant: "risk-border-low", available: "risk-border-low",
    occupied: "risk-border-unknown", reserved: "risk-border-medium", cleaning: "risk-border-medium",
    maintenance: "risk-border-medium", blocked: "risk-border-high", isolation: "risk-border-medium",
  }[status] || "";
}

function renderBeds() {
  const grid = document.getElementById("bedsGrid");
  const user = getStoredUser();
  const canAct = canPerformAdt(user?.role);

  grid.innerHTML = beds.map((bed) => renderBedCard(bed, canAct)).join("");
  wireBedCardEvents(canAct);
}

function renderBedCard(bed, canAct) {
  const isExpanded = expandedBedId === bed.id;

  let body = "";
  if (bed.status === "occupied") {
    body = `
      <div class="patient-card-sub" style="margin-bottom:10px;">
        ${bed.patient_name}${bed.patient_age ? `, ${bed.patient_age}y` : ""} &middot; ${bed.surgery_type || ""} &middot;
        acuity: ${bed.acuity_level || "--"} ${bed.isolation_required ? "&middot; isolation" : ""}
      </div>
      ${canAct ? `
        <div style="display:flex; gap:8px;">
          <button data-action="discharge" data-bed-id="${bed.id}" data-patient-id="${bed.current_patient_id}" class="bed-btn bed-btn-danger">Discharge</button>
          <button data-action="transfer-open" data-bed-id="${bed.id}" data-patient-id="${bed.current_patient_id}" class="bed-btn">Transfer</button>
        </div>
      ` : ""}
      ${isExpanded ? renderTransferForm(bed) : ""}
    `;
  } else if (bed.status === "vacant" || bed.status === "isolation") {
    body = canAct ? `
      <div style="display:flex; gap:8px;">
        <button data-action="admit-open" data-bed-id="${bed.id}" class="bed-btn bed-btn-primary">Quick Admit</button>
        <a href="admit.html?bedId=${bed.id}" class="bed-btn" style="text-decoration:none;">Full Admission Form</a>
        <button data-action="reserve" data-bed-id="${bed.id}" class="bed-btn">Reserve</button>
      </div>
      ${isExpanded ? renderAdmitForm(bed) : ""}
    ` : `<div class="patient-card-sub">Vacant</div>`;
  } else if (bed.status === "reserved") {
    body = canAct ? `<button data-action="unreserve" data-bed-id="${bed.id}" class="bed-btn">Unreserve</button>` : `<div class="patient-card-sub">Reserved</div>`;
  } else if (bed.status === "cleaning") {
    body = canAct ? `<button data-action="mark-clean" data-bed-id="${bed.id}" class="bed-btn bed-btn-primary">Mark Clean</button>` : `<div class="patient-card-sub">Cleaning</div>`;
  } else if (["maintenance","blocked"].includes(bed.status)) {
    body = canAct ? `<div class="patient-card-sub">${bed.status === "maintenance" ? "Maintenance" : "Blocked"}</div>` : `<div class="patient-card-sub">${bed.status === "maintenance" ? "Maintenance" : "Blocked"}</div>`;
  }

  return `
    <div class="patient-card ${statusBorderClass(bed.status)}" style="cursor:default;">
      <div class="patient-card-header">
        <div class="news2-badge news2-unknown" style="font-size:0.8rem;">${bed.bed_number}</div>
        <div>
          <div class="patient-card-title">Room ${bed.room_number} <span style="font-family:var(--font-mono); font-size:0.7rem; color:var(--text-muted); font-weight:400;">(${(bed.bed_type || "general").toUpperCase()})</span></div>
          <div class="patient-card-sub">${bed.status === "vacant" ? "AVAILABLE" : bed.status.toUpperCase()} ${bed.isolation_capable ? "&middot; isolation-capable" : ""}</div>
        </div>
      </div>
      ${body}
      ${canAct ? `
        <div style="margin-top:10px; padding-top:10px; border-top:1px solid var(--border-subtle); display:flex; gap:8px; align-items:center;">
          <select data-action="set-bed-type" data-bed-id="${bed.id}" class="login-input" style="max-width:150px; padding:6px 8px; font-size:0.75rem;">
            <option value="general" ${bed.bed_type === "general" ? "selected" : ""}>General</option>
            <option value="hdu" ${bed.bed_type === "hdu" ? "selected" : ""}>HDU</option>
            <option value="icu" ${bed.bed_type === "icu" ? "selected" : ""}>ICU</option>
            <option value="isolation" ${bed.bed_type === "isolation" ? "selected" : ""}>Isolation</option>
          </select>
          <select data-action="set-bed-state" data-bed-id="${bed.id}" class="login-input" style="max-width:150px; padding:6px 8px; font-size:0.75rem;">
            <option value="vacant" ${bed.status === "vacant" ? "selected" : ""}>Available</option>
            <option value="isolation" ${bed.status === "isolation" ? "selected" : ""}>Isolation</option>
            <option value="maintenance" ${bed.status === "maintenance" ? "selected" : ""}>Maintenance</option>
            <option value="blocked" ${bed.status === "blocked" ? "selected" : ""}>Blocked</option>
          </select>
        </div>
      ` : ""}
    </div>
  `;
}

function renderAdmitForm(bed) {
  return `
    <div class="inline-form" data-form-for="${bed.id}">
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
        <input type="text" placeholder="Patient name" id="admitName-${bed.id}" class="login-input" />
        <input type="number" placeholder="Age" id="admitAge-${bed.id}" class="login-input" min="0" max="130" />
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
        <select id="admitGender-${bed.id}" class="login-input">
          <option value="">Gender</option>
          <option value="male">Male</option>
          <option value="female">Female</option>
          <option value="other">Other</option>
        </select>
        <select id="admitBloodGroup-${bed.id}" class="login-input">
          <option value="">Blood group</option>
          ${["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"].map((g) => `<option value="${g}">${g}</option>`).join("")}
        </select>
      </div>
      <select id="admitAdmissionType-${bed.id}" class="login-input">
        <option value="elective">Elective</option>
        <option value="emergency">Emergency</option>
        <option value="urgent">Urgent</option>
        <option value="transfer">Direct Transfer</option>
        <option value="observation">Observation</option>
      </select>
      <input type="text" placeholder="Chief complaint / reason for admission" id="admitComplaint-${bed.id}" class="login-input" />
      <textarea placeholder="Known allergies (e.g. 'Penicillin (rash), Latex') -- leave blank if none known" id="admitAllergies-${bed.id}" class="login-input" style="min-height:44px;"></textarea>
      <textarea placeholder="Current medications (free text)" id="admitCurrentMeds-${bed.id}" class="login-input" style="min-height:36px;"></textarea>
      <textarea placeholder="Pre-existing conditions" id="admitConditions-${bed.id}" class="login-input" style="min-height:36px;"></textarea>
      <div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:8px;">
        <input type="text" placeholder="Emergency contact name" id="admitEcName-${bed.id}" class="login-input" />
        <input type="text" placeholder="Phone" id="admitEcPhone-${bed.id}" class="login-input" />
        <input type="text" placeholder="Relationship" id="admitEcRel-${bed.id}" class="login-input" />
      </div>
      <select id="admitAcuity-${bed.id}" class="login-input">
        <option value="low">Low acuity</option>
        <option value="medium" selected>Medium acuity</option>
        <option value="high">High acuity</option>
      </select>
      <label style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted); display:flex; align-items:center; gap:6px;">
        <input type="checkbox" id="admitIsolation-${bed.id}" /> Isolation required
      </label>
      <label style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted); display:flex; align-items:center; gap:6px;">
        <input type="checkbox" id="admitSimulate-${bed.id}" checked /> Simulate vitals feed (demo)
      </label>
      <div style="display:flex; gap:8px; margin-top:8px;">
        <button data-action="admit-confirm" data-bed-id="${bed.id}" class="bed-btn bed-btn-primary">Confirm Admit</button>
        <button data-action="cancel-form" class="bed-btn">Cancel</button>
      </div>
    </div>
  `;
}

function renderTransferForm(bed) {
  const vacantBeds = beds.filter((b) => b.status === "vacant");
  if (vacantBeds.length === 0) {
    return `<div class="inline-form"><span style="color:var(--text-faint); font-size:0.8rem;">No vacant beds available to transfer to.</span></div>`;
  }
  return `
    <div class="inline-form" data-form-for="${bed.id}">
      <select id="transferDest-${bed.id}" class="login-input">
        ${vacantBeds.map((b) => `<option value="${b.id}">Bed ${b.bed_number} (Room ${b.room_number})</option>`).join("")}
      </select>
      <select id="transferReason-${bed.id}" class="login-input">
        <option value="">Reason (optional)</option>
        <option value="clinical_deterioration">Clinical deterioration</option>
        <option value="clinical_improvement">Clinical improvement / step-down</option>
        <option value="isolation_required">Isolation required</option>
        <option value="bed_request">Bed/room request</option>
        <option value="equipment_availability">Equipment availability</option>
        <option value="other">Other</option>
      </select>
      <div style="display:flex; gap:8px; margin-top:8px;">
        <button data-action="transfer-confirm" data-bed-id="${bed.id}" data-patient-id="${bed.current_patient_id}" class="bed-btn bed-btn-primary">Confirm Transfer</button>
        <button data-action="cancel-form" class="bed-btn">Cancel</button>
      </div>
    </div>
  `;
}

function wireBedCardEvents(canAct) {
  if (!canAct) return;

  document.querySelectorAll("[data-action='set-bed-type']").forEach((el) => {
    el.addEventListener("change", async () => {
      await authFetch(`/api/beds/${el.dataset.bedId}/type`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bed_type: el.value }),
      });
      loadBeds();
      loadCapacity();
    });
  });

  document.querySelectorAll("[data-action]").forEach((el) => {
    el.addEventListener("click", async () => {
      const action = el.dataset.action;

      if (action === "admit-open" || action === "transfer-open") {
        expandedBedId = el.dataset.bedId;
        renderBeds();
        return;
      }
      if (action === "cancel-form") {
        expandedBedId = null;
        renderBeds();
        return;
      }

      if (action === "admit-confirm") {
        const bedId = el.dataset.bedId;
        const payload = {
          name: document.getElementById(`admitName-${bedId}`).value.trim(),
          age: document.getElementById(`admitAge-${bedId}`).value ? parseInt(document.getElementById(`admitAge-${bedId}`).value, 10) : null,
          gender: document.getElementById(`admitGender-${bedId}`).value || null,
          blood_group: document.getElementById(`admitBloodGroup-${bedId}`).value || null,
          admission_type: document.getElementById(`admitAdmissionType-${bedId}`).value,
          chief_complaint: document.getElementById(`admitComplaint-${bedId}`).value.trim() || null,
          surgery_type: document.getElementById(`admitComplaint-${bedId}`).value.trim(),
          allergies: document.getElementById(`admitAllergies-${bedId}`).value.trim() || null,
          current_medications_at_admission: document.getElementById(`admitCurrentMeds-${bedId}`).value.trim() || null,
          pre_existing_conditions: document.getElementById(`admitConditions-${bedId}`).value.trim() || null,
          emergency_contact_name: document.getElementById(`admitEcName-${bedId}`).value.trim() || null,
          emergency_contact_phone: document.getElementById(`admitEcPhone-${bedId}`).value.trim() || null,
          emergency_contact_relationship: document.getElementById(`admitEcRel-${bedId}`).value.trim() || null,
          acuity_level: document.getElementById(`admitAcuity-${bedId}`).value,
          isolation_required: document.getElementById(`admitIsolation-${bedId}`).checked,
          simulate_vitals: document.getElementById(`admitSimulate-${bedId}`).checked,
        };
        if (!payload.name) { alert("Patient name is required."); return; }
        const res = await authFetch(`/api/beds/${bedId}/admit`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
        });
        if (!res.ok) { alert("Admit failed -- bed may no longer be vacant."); }
        expandedBedId = null;
        loadBeds();
      }

      if (action === "discharge") {
        if (!confirm("Discharge this patient?")) return;
        const disposition = prompt("Discharge disposition: home / death / transferred", "home") || "home";
        const handoverMethod = disposition === "home"
          ? prompt("Handover method: self / relative / consent_required / next_of_kin_notified", "relative")
          : null;
        let referredForInquest = false;
        if (disposition === "death") {
          referredForInquest = confirm("Referred for inquest (medico-legal)?");
        }
        const dischargeRes = await authFetch(`/api/patients/${el.dataset.patientId}/discharge`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            discharge_disposition: disposition, handover_method: handoverMethod || null,
            death_referred_for_inquest: referredForInquest,
          }),
        });
        if (dischargeRes.ok) {
          // Open the structured Sri Lankan hospital discharge summary for printing.
          window.open(`discharge-summary.html?patientId=${encodeURIComponent(el.dataset.patientId)}`, "_blank");
        } else {
          alert("Discharge failed. Please review the patient record.");
        }
        loadBeds();
      }

      if (action === "transfer-confirm") {
        const bedId = el.dataset.bedId;
        const toBedId = document.getElementById(`transferDest-${bedId}`).value;
        const transferReason = document.getElementById(`transferReason-${bedId}`).value || null;
        const res = await authFetch(`/api/patients/${el.dataset.patientId}/transfer`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ to_bed_id: toBedId, transfer_reason: transferReason }),
        });
        if (!res.ok) alert("Transfer failed -- destination bed may no longer be vacant.");
        expandedBedId = null;
        loadBeds();
      }

      if (action === "mark-clean") {
        await authFetch(`/api/beds/${el.dataset.bedId}/mark-clean`, { method: "POST" });
        loadBeds();
      }

      if (action === "reserve") {
        await authFetch(`/api/beds/${el.dataset.bedId}/reserve`, { method: "POST" });
        loadBeds();
      }

      if (action === "unreserve") {
        await authFetch(`/api/beds/${el.dataset.bedId}/unreserve`, { method: "POST" });
        loadBeds();
      }
    });
  });
}

async function loadForecast() {
  try {
    const res = await authFetch(`/api/wards/${getCurrentWardId()}/forecast`);
    const f = await res.json();
    renderForecast(f);
  } catch (e) {
    // non-critical widget
  }
}

function renderForecast(f) {
  const el = document.getElementById("forecastWidget");
  const confidenceNote = f.low_confidence
    ? `<span style="color:var(--risk-medium);">Low confidence — ${f.note}</span>`
    : f.note;
  el.innerHTML = `
    <div class="summary-tile">
      <div class="label">Current Occupancy</div>
      <div class="value">${f.current_occupied} / ${f.total_beds}</div>
    </div>
    <div class="summary-tile">
      <div class="label">Projected in 24h</div>
      <div class="value">${f.projected_occupied_24h} / ${f.total_beds}</div>
    </div>
    <div class="summary-tile">
      <div class="label">Projected in 48h</div>
      <div class="value">${f.projected_occupied_48h} / ${f.total_beds}</div>
    </div>
    <div class="summary-tile" style="grid-column: span 2;">
      <div class="label">Forecast Basis (${f.lookback_days}-day lookback)</div>
      <div style="font-family:var(--font-mono); font-size:0.78rem; margin-top:6px; line-height:1.5;">
        ${f.observed_admits} admits, ${f.observed_discharges} discharges observed.<br/>
        ${confidenceNote}
      </div>
    </div>
  `;
}

async function loadCapacity() {
  try {
    const res = await authFetch(`/api/wards/${getCurrentWardId()}/bed-capacity`);
    const capacity = await res.json();
    renderCapacity(capacity);
  } catch (e) {
    // non-critical widget
  }
}

function renderCapacity(capacity) {
  const el = document.getElementById("capacityWidget");
  const typeLabels = { general: "General", hdu: "HDU", icu: "ICU", isolation: "Isolation" };
  if (capacity.length === 0) {
    el.innerHTML = "";
    return;
  }
  el.innerHTML = capacity
    .map(
      (c) => `
      <div class="summary-tile">
        <div class="label">${typeLabels[c.bed_type] || c.bed_type}</div>
        <div class="value">${c.occupied} / ${c.total}</div>
      </div>
    `
    )
    .join("");
}

if (requireAuth()) {
  renderUserBadge();
  loadBeds();
  loadForecast();
  loadCapacity();
  setInterval(loadBeds, 5000); // simple polling refresh -- beds change infrequently, no need for a websocket channel
  setInterval(loadForecast, 15000);
  setInterval(loadCapacity, 15000);
}
