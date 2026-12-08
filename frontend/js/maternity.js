// maternity.js — Birth Register + Monthly Maternity Return, for
// maternity wards (Ch.10 §10.7-10.8 of the MoH manual).

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

async function loadMaternityReturn() {
  const now = new Date();
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/maternity-return?year=${now.getFullYear()}&month=${now.getMonth() + 1}`);
  if (!res.ok) return;
  const data = await res.json();
  const el = document.getElementById("maternityReturnGrid");
  el.innerHTML = [
    ["Total Deliveries", data.total_deliveries],
    ["Live Births", data.live_births],
    ["Still Births", data.still_births],
    ["LSCS (Caesarean)", data.lscs_count],
    ["Multiple Births", data.multiple_births],
  ]
    .map(([label, value]) => `<div class="summary-tile"><div class="label">${label}</div><div class="value">${value}</div></div>`)
    .join("");
}

function renderBirthCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("birthCreateArea");
  if (user?.role !== "nurse" && user?.role !== "doctor") {
    area.innerHTML = "";
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <select id="birthMother" class="login-input"><option value="">Select mother (current patient)...</option></select>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <input type="date" id="birthDate" class="login-input" style="max-width:170px;" />
        <select id="birthType" class="login-input" style="max-width:150px;">
          <option value="normal">Normal</option>
          <option value="assisted">Assisted</option>
          <option value="lscs">LSCS (Caesarean)</option>
        </select>
        <select id="birthOutcome" class="login-input" style="max-width:150px;">
          <option value="live_birth">Live Birth</option>
          <option value="still_birth">Still Birth</option>
        </select>
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <input type="number" id="birthWeight" placeholder="Birth weight (g)" class="login-input" style="max-width:170px;" />
        <input type="number" id="birthGestation" placeholder="Gestation (weeks)" class="login-input" style="max-width:170px;" />
        <input type="number" id="birthTwinGroup" placeholder="Twin/multiple group # (optional)" class="login-input" style="max-width:220px;" />
      </div>
      <textarea id="birthNotes" placeholder="Notes" class="login-input" style="min-height:50px; margin-top:10px;"></textarea>
      <button id="birthSaveBtn" style="margin-top:10px; max-width:160px;">Log Delivery</button>
    </div>
  `;
  authFetch(`/api/wards/${getCurrentWardId()}/patients`).then((r) => r.json()).then((patients) => {
    const select = document.getElementById("birthMother");
    select.innerHTML =
      `<option value="">Select mother (current patient)...</option>` +
      patients.map((p) => `<option value="${p.id}">${p.name} (Bed ${p.bed_number})</option>`).join("");
  });
  document.getElementById("birthDate").valueAsDate = new Date();
  document.getElementById("birthSaveBtn").addEventListener("click", async () => {
    const motherId = document.getElementById("birthMother").value;
    if (!motherId) { alert("Select the mother."); return; }
    const payload = {
      delivery_date: document.getElementById("birthDate").value,
      delivery_type: document.getElementById("birthType").value,
      outcome: document.getElementById("birthOutcome").value,
      birth_weight_g: document.getElementById("birthWeight").value ? Number(document.getElementById("birthWeight").value) : null,
      gestation_weeks: document.getElementById("birthGestation").value ? parseInt(document.getElementById("birthGestation").value, 10) : null,
      twin_group: document.getElementById("birthTwinGroup").value ? parseInt(document.getElementById("birthTwinGroup").value, 10) : null,
      notes: document.getElementById("birthNotes").value.trim() || null,
    };
    const res = await authFetch(`/api/patients/${motherId}/birth-record`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (res.ok) {
      document.getElementById("birthNotes").value = "";
      document.getElementById("birthWeight").value = "";
      loadBirthRegister();
      loadMaternityReturn();
    } else {
      alert("Could not log the delivery.");
    }
  });
}

async function loadBirthRegister() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/birth-register`);
  if (!res.ok) return;
  const records = await res.json();
  const body = document.getElementById("birthRegisterBody");
  if (records.length === 0) {
    body.innerHTML = `<tr><td colspan="8" style="color:var(--text-faint);">No births recorded for this ward yet.</td></tr>`;
    return;
  }
  body.innerHTML = records
    .map(
      (r) => `
      <tr>
        <td>${r.delivery_date}</td>
        <td>${r.mother_name}</td>
        <td>${r.bed_number}</td>
        <td>${r.delivery_type.toUpperCase()}</td>
        <td style="color:${r.outcome === "still_birth" ? "var(--risk-high)" : "var(--risk-low)"};">${r.outcome.replace("_", " ")}</td>
        <td>${r.birth_weight_g ?? "--"}</td>
        <td>${r.gestation_weeks ? `${r.gestation_weeks}w` : "--"}${r.twin_group ? " (multiple)" : ""}</td>
        <td>${r.attended_by}</td>
      </tr>
    `
    )
    .join("");
}

if (requireAuth()) {
  const user = getStoredUser();
  if (!["nurse", "doctor", "hospital_admin"].includes(user?.role)) {
    document.body.innerHTML = "<p style='padding:24px'>Nurse, doctor, or admin access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadMaternityReturn();
    renderBirthCreateArea();
    loadBirthRegister();
  }
}
