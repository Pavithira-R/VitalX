// sterilization.js — sterilization chart (CSSD), named explicitly in
// the MoH manual's own daily supervision checklist (Ch.20 §20.4).

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function renderCreateArea() {
  const user = getStoredUser();
  const area = document.getElementById("sterilCreateArea");
  if (!["nurse", "mlt"].includes(user?.role)) {
    area.innerHTML = `<div class="no-alerts">View only for your role.</div>`;
    return;
  }
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="sterilEquipment" placeholder="Equipment / instrument set" class="login-input" style="flex:1; min-width:200px;" />
        <select id="sterilMethod" class="login-input" style="max-width:160px;">
          <option value="autoclave">Autoclave</option>
          <option value="boiling">Boiling</option>
          <option value="chemical">Chemical</option>
        </select>
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:10px;">
        <input type="text" id="sterilBatch" placeholder="Batch number (optional)" class="login-input" style="max-width:200px;" />
        <label style="display:flex; align-items:center; gap:6px; font-family:var(--font-mono); font-size:0.78rem; color:var(--text-muted);">
          <input type="checkbox" id="sterilConfirmed" checked /> Cycle confirmed
        </label>
      </div>
      <button id="sterilSaveBtn" style="margin-top:10px; max-width:160px;">Log Entry</button>
    </div>
  `;
  document.getElementById("sterilSaveBtn").addEventListener("click", async () => {
    const equipment = document.getElementById("sterilEquipment").value.trim();
    if (!equipment) { alert("Enter the equipment/instrument set."); return; }
    const res = await authFetch(`/api/wards/${getCurrentWardId()}/sterilization`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        equipment, method: document.getElementById("sterilMethod").value,
        batch_number: document.getElementById("sterilBatch").value.trim() || null,
        cycle_confirmed: document.getElementById("sterilConfirmed").checked,
      }),
    });
    if (res.ok) {
      document.getElementById("sterilEquipment").value = "";
      document.getElementById("sterilBatch").value = "";
      loadSterilizationLog();
    } else {
      alert("Could not log the sterilization entry.");
    }
  });
}

async function loadSterilizationLog() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/sterilization`);
  if (!res.ok) return;
  const entries = await res.json();
  const list = document.getElementById("sterilList");
  if (entries.length === 0) {
    list.innerHTML = `<div class="no-alerts">No sterilization entries logged yet.</div>`;
    return;
  }
  list.innerHTML = entries
    .map(
      (e) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${e.equipment} &middot; ${e.method}</span>
          <span style="color:${e.cycle_confirmed ? "var(--risk-low)" : "var(--risk-medium)"}; font-family:var(--font-mono); font-size:0.75rem;">
            ${e.cycle_confirmed ? "CONFIRMED" : "UNCONFIRMED"}
          </span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">
          ${e.batch_number ? `Batch ${e.batch_number} &middot; ` : ""}${e.sterilized_by} &middot; ${new Date(e.created_at).toLocaleString()}
        </div>
      </div>
    `
    )
    .join("");
}

if (requireAuth()) {
  const user = getStoredUser();
  if (!["nurse", "mlt", "doctor"].includes(user?.role)) {
    document.body.innerHTML = "<p style='padding:24px'>Nurse or lab staff access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    renderCreateArea();
    loadSterilizationLog();
  }
}
