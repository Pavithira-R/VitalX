// admit.js — full patient admission form (admit.html). Loads vacant
// beds + doctors for the dropdowns, drives the tab bar, and submits
// the whole form to the same /api/beds/{bedId}/admit endpoint the
// quick-admit form on beds.html uses (that endpoint now accepts every
// field this form collects).

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function getQueryParam(name) {
  return new URLSearchParams(window.location.search).get(name);
}

// ---- Tab bar ----
document.querySelectorAll(".tab-button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".admission-section").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.querySelector(`[data-tab-panel="${btn.dataset.tab}"]`).classList.add("active");
  });
});

async function loadWardTypeAndToggleMaternity() {
  try {
    const res = await authFetch("/api/wards");
    const wards = await res.json();
    const current = wards.find((w) => w.id === getCurrentWardId());
    if (current?.ward_type === "maternity") {
      document.getElementById("maternityTabBtn").classList.remove("hidden");
    }
  } catch (e) {
    // non-critical
  }
}

async function loadVacantBeds() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/beds`);
  const beds = await res.json();
  const vacant = beds.filter((b) => b.status === "vacant");
  const select = document.getElementById("bedSelect");
  if (vacant.length === 0) {
    select.innerHTML = `<option value="">No vacant beds</option>`;
    return;
  }
  select.innerHTML = vacant.map((b) => `<option value="${b.id}">Bed ${b.bed_number} (Room ${b.room_number})</option>`).join("");
  const preselect = getQueryParam("bedId");
  if (preselect && vacant.some((b) => b.id === preselect)) {
    select.value = preselect;
  }
}

async function loadDoctors() {
  const res = await authFetch("/api/doctors");
  const doctors = await res.json();
  const select = document.getElementById("attendingPhysician");
  if (doctors.length === 0) {
    select.innerHTML = `<option value="">No doctors on file</option>`;
    return;
  }
  select.innerHTML =
    `<option value="">Select</option>` +
    doctors.map((d) => `<option value="${d.id}" data-name="${d.full_name}">${d.full_name}${d.specialty ? ` (${specialtyLabel(d.specialty)})` : ""}</option>`).join("");
}

function val(id) {
  return document.getElementById(id).value.trim();
}

document.getElementById("admissionForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errorEl = document.getElementById("formError");
  errorEl.classList.add("hidden");

  const bedId = val("bedSelect");
  if (!bedId) {
    errorEl.textContent = "Select a vacant bed.";
    errorEl.classList.remove("hidden");
    document.querySelector('[data-tab="admission-details"]').click();
    return;
  }

  const consentToTreat = document.getElementById("consentToTreat").checked;
  const privacyAcknowledged = document.getElementById("privacyAcknowledged").checked;
  if (!consentToTreat || !privacyAcknowledged || !val("signatoryName")) {
    errorEl.textContent = "Clinical consent, privacy acknowledgement, and a signatory name are required.";
    errorEl.classList.remove("hidden");
    document.querySelector('[data-tab="consent"]').click();
    return;
  }

  const first = val("firstName");
  const last = val("lastName");
  const middle = val("middleName");
  const fullName = [first, middle, last].filter(Boolean).join(" ");

  const attendingSelect = document.getElementById("attendingPhysician");
  const attendingOpt = attendingSelect.options[attendingSelect.selectedIndex];

  let age = null;
  const dob = val("dob");
  if (dob) {
    const dobDate = new Date(dob);
    if (!isNaN(dobDate)) {
      const diff = Date.now() - dobDate.getTime();
      age = Math.floor(diff / (1000 * 60 * 60 * 24 * 365.25));
    }
  }

  const payload = {
    name: fullName || "Unnamed Patient",
    age,
    surgery_type: val("chiefComplaint"),
    acuity_level: val("acuityLevel") || "medium",
    isolation_required: document.getElementById("isolationRequired").checked,
    simulate_vitals: document.getElementById("simulateVitals").checked,

    gender: val("legalSex") || null,
    blood_group: val("bloodGroup") || null,
    allergies: val("allergies") || null,
    current_medications_at_admission: val("currentMedications") || null,
    pre_existing_conditions: val("preExistingConditions") || null,
    emergency_contact_name: val("ecName") || null,
    emergency_contact_phone: val("ecPhonePrimary") || null,
    emergency_contact_relationship: val("ecRelationship") || null,
    admission_type: val("admissionType") || null,
    chief_complaint: val("chiefComplaint") || null,

    first_name: first || null,
    middle_name: middle || null,
    last_name: last || null,
    preferred_name: val("preferredName") || null,
    nic: val("nic") || null,
    dob: dob || null,
    legal_sex: val("legalSex") || null,
    gender_identity: val("genderIdentity") || null,
    phone: val("phone") || null,
    email: val("email") || null,
    marital_status: val("maritalStatus") || null,
    address: val("address") || null,
    preferred_language: val("preferredLanguage") || null,
    interpreter_needed: document.getElementById("interpreterNeeded").checked,
    employment_status: val("employmentStatus") || null,
    employer_info: val("employerInfo") || null,
    ec_phone_secondary: val("ecPhoneSecondary") || null,
    ec_phone_work: val("ecPhoneWork") || null,
    ec_address: val("ecAddress") || null,
    referring_physician: val("referringPhysician") || null,
    attending_physician_id: attendingSelect.value || null,
    attending_physician_name: attendingSelect.value ? attendingOpt.dataset.name : null,
    advance_directive: val("advanceDirective") || null,
    past_surgeries: val("pastSurgeries") || null,

    gravida: val("gravida") ? parseInt(val("gravida"), 10) : null,
    para: val("para") ? parseInt(val("para"), 10) : null,
    edd: val("edd") || null,
    gestation_weeks: val("gestationWeeks") ? parseInt(val("gestationWeeks"), 10) : null,

    consent_to_treat: consentToTreat,
    privacy_acknowledged: privacyAcknowledged,
    signatory_name: val("signatoryName") || null,
    signatory_relationship: val("signatoryRelationship") || null,
  };

  if (!payload.name || !payload.nic || !payload.dob || !payload.legal_sex) {
    errorEl.textContent = "First/last name, NIC, date of birth, and legal sex are required.";
    errorEl.classList.remove("hidden");
    document.querySelector('[data-tab="demographics"]').click();
    return;
  }
  if (!payload.emergency_contact_name || !payload.emergency_contact_relationship || !payload.emergency_contact_phone) {
    errorEl.textContent = "Emergency contact name, relationship, and primary phone are required.";
    errorEl.classList.remove("hidden");
    document.querySelector('[data-tab="emergency-contact"]').click();
    return;
  }
  if (!payload.chief_complaint) {
    errorEl.textContent = "Primary complaint / reason for admission is required.";
    errorEl.classList.remove("hidden");
    document.querySelector('[data-tab="admission-details"]').click();
    return;
  }

  const res = await authFetch(`/api/beds/${bedId}/admit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    errorEl.textContent = data.detail || "Could not admit patient -- bed may no longer be vacant.";
    errorEl.classList.remove("hidden");
    return;
  }

  window.location.href = "beds.html";
});

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    document.body.innerHTML = "<p style='padding:24px'>Nurse or doctor access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadVacantBeds();
    loadDoctors();
    loadWardTypeAndToggleMaternity();
  }
}
