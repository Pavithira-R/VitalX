// pharmacy.js — medication dispensing queue + ward inventory management.

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

async function loadMedQueue() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/medications/queue`);
  if (res.status === 403) {
    document.body.innerHTML = "<p style='padding:24px'>Pharmacist access required. <a href='index.html'>Back to ward</a></p>";
    return;
  }
  const queue = await res.json();
  renderMedQueue(queue);
}

function renderMedQueue(queue) {
  const list = document.getElementById("medQueueList");
  if (queue.length === 0) {
    list.innerHTML = `<div class="no-alerts">No medications awaiting dispense.</div>`;
    return;
  }
  list.innerHTML = queue
    .map(
      (m) => `
      <div class="order-card" ${m.allergy_conflict ? 'style="border-color: var(--risk-high); box-shadow: 0 0 0 1px rgba(255,59,92,0.15);"' : ""}>
        <div class="order-card-header">
          <span>${m.medicine_name} &middot; ${m.dosage} &middot; ${m.route} &middot; ${m.frequency} &middot; <span class="order-priority-${m.priority}">${m.priority.toUpperCase()}</span></span>
          <span class="order-status-ordered">ORDERED</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-faint); margin-bottom:8px;">
          ${m.patient_name} (Bed ${m.bed_number})${m.patient_age ? `, Age ${m.patient_age}` : ""} &middot; ordered by ${m.ordered_by_name}
        </div>
        ${m.allergy_conflict ? `
          <div style="background:rgba(255,59,92,0.1); border:1px solid rgba(255,59,92,0.4); border-radius:var(--radius-sm); padding:8px 12px; margin-bottom:10px; font-family:var(--font-mono); font-size:0.78rem; color:var(--risk-high);">
            ⚠ ALLERGY CONFLICT: patient's recorded allergy list includes "${m.allergy_conflict}" -- verify before dispensing.
          </div>
        ` : ""}
        <div style="display:flex; gap:8px;">
          <input type="text" id="notes-${m.id}" placeholder="Pharmacist notes (optional)" class="login-input" style="flex:1;" />
          <button data-med-id="${m.id}" class="bed-btn bed-btn-primary">Dispense</button>
        </div>
      </div>
    `
    )
    .join("");

  list.querySelectorAll("[data-med-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const medId = btn.dataset.medId;
      const notes = document.getElementById(`notes-${medId}`).value.trim();
      const res = await authFetch(`/api/medications/${medId}/dispense`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pharmacist_notes: notes }),
      });
      const data = await res.json();
      if (data.warning) alert(data.warning);
      loadMedQueue();
      loadInventory();
    });
  });
}

async function loadInventory() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/inventory`);
  const items = await res.json();
  const body = document.getElementById("inventoryBody");
  const today = new Date();
  body.innerHTML = items
    .map((i) => {
      const low = i.quantity_on_hand <= i.reorder_threshold;
      const expiringSoon = i.expiry_date && (new Date(i.expiry_date) - today) / (1000 * 60 * 60 * 24) <= 30;
      let statusHtml;
      if (low && expiringSoon) statusHtml = `<span class="order-priority-stat">LOW STOCK</span> &middot; <span class="order-priority-urgent">EXPIRING</span>`;
      else if (low) statusHtml = `<span class="order-priority-stat">LOW STOCK</span>`;
      else if (expiringSoon) statusHtml = `<span class="order-priority-urgent">EXPIRING</span>`;
      else statusHtml = `<span class="order-status-completed">OK</span>`;
      if (i.is_controlled_substance) statusHtml += ` &middot; <span style="color:#7c4fbf;">CONTROLLED</span>`;
      return `
        <tr>
          <td>${i.medicine_name}</td>
          <td>${i.quantity_on_hand}</td>
          <td>${i.unit}</td>
          <td>${i.reorder_threshold}${i.reorder_quantity ? ` (reorder ${i.reorder_quantity})` : ""}</td>
          <td>${i.expiry_date || "--"}${i.batch_number ? ` (${i.batch_number})` : ""}</td>
          <td>${statusHtml}</td>
          <td style="white-space:nowrap;">
            <button data-adjust-id="${i.id}" data-adjust-reason="return" class="bed-btn" title="Return to stock">+ Return</button>
            <button data-adjust-id="${i.id}" data-adjust-reason="wastage" class="bed-btn bed-btn-danger" title="Log wastage">− Waste</button>
            <button data-adjust-id="${i.id}" data-adjust-reason="condemned" class="bed-btn bed-btn-danger" title="Condemn (requires board approval)">Condemn</button>
            ${low ? `<button data-restock-id="${i.id}" data-restock-name="${i.medicine_name}" data-restock-qty="${i.reorder_quantity || ""}" class="bed-btn bed-btn-primary">Request Restock</button>` : ""}
          </td>
        </tr>
      `;
    })
    .join("");

  body.querySelectorAll("[data-adjust-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const reason = btn.dataset.adjustReason;
      const verb = reason === "return" ? "return to" : reason === "condemned" ? "condemn (removes from" : "remove from";
      const qtyStr = prompt(`Quantity to ${verb} stock:`, "1");
      const qty = parseInt(qtyStr, 10);
      if (!qty || qty <= 0) return;
      let notes = null;
      if (reason === "condemned") notes = prompt("Reason for condemning (expired, damaged, etc.):") || null;
      await authFetch(`/api/inventory/${btn.dataset.adjustId}/adjust`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ change_qty: reason === "return" ? qty : -qty, reason, notes }),
      });
      if (reason === "condemned") alert("Logged. This now awaits 3-member board approval (Gen.47) on the Compliance page before it's finalized.");
      loadInventory();
      loadAdjustments();
    });
  });

  body.querySelectorAll("[data-restock-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const defaultQty = btn.dataset.restockQty || "50";
      const qtyStr = prompt(`Quantity of ${btn.dataset.restockName} to request:`, defaultQty);
      const qty = parseInt(qtyStr, 10);
      if (!qty || qty <= 0) return;
      await authFetch(`/api/inventory/${btn.dataset.restockId}/restock-request`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requested_qty: qty }),
      });
      alert("Restock request sent to admin.");
    });
  });
}

async function loadAdjustments() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/inventory-adjustments`);
  const adjustments = await res.json();
  const body = document.getElementById("adjustmentsBody");
  body.innerHTML = adjustments
    .map(
      (a) => `
      <tr>
        <td style="font-family:var(--font-mono); font-size:0.75rem;">${new Date(a.created_at).toLocaleString()}</td>
        <td>${a.medicine_name}</td>
        <td>${a.change_qty > 0 ? "+" : ""}${a.change_qty}</td>
        <td>${a.reason}</td>
        <td>${a.performed_by}</td>
      </tr>
    `
    )
    .join("");
}

async function loadControlledRegister() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/controlled-register`);
  const register = await res.json();
  const el = document.getElementById("controlledRegisterList");
  if (register.length === 0) {
    el.innerHTML = `<div class="no-alerts">No medicines flagged as controlled substances.</div>`;
    return;
  }
  el.innerHTML = register
    .map(
      (item) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${item.medicine_name}</span>
          <span style="font-family:var(--font-mono); font-size:0.85rem;">${item.quantity_on_hand} ${item.unit} on hand</span>
        </div>
        ${item.events.length > 0 ? `
          <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-top:8px; line-height:1.7;">
            ${item.events.map((e) => `${e.type.toUpperCase()} ${e.detail} — ${e.actor}, ${new Date(e.timestamp).toLocaleString()}`).join("<br/>")}
          </div>` : `<div class="no-alerts">No dispenses or adjustments logged yet.</div>`}
      </div>
    `
    )
    .join("");
}

function renderColdChainCreateArea() {
  const area = document.getElementById("coldChainCreateArea");
  area.innerHTML = `
    <div class="reports-upload" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <input type="text" id="coldChainUnit" placeholder="Unit (e.g. Vaccine fridge 1)" class="login-input" style="flex:1; min-width:180px;" />
        <input type="number" step="0.1" id="coldChainTemp" placeholder="Temp (°C)" class="login-input" style="max-width:140px;" />
      </div>
      <button id="coldChainSaveBtn" style="margin-top:10px; max-width:160px;">Log Reading</button>
    </div>
  `;
  document.getElementById("coldChainSaveBtn").addEventListener("click", async () => {
    const unit = document.getElementById("coldChainUnit").value.trim();
    const temp = parseFloat(document.getElementById("coldChainTemp").value);
    if (!unit || isNaN(temp)) { alert("Enter the unit name and temperature."); return; }
    const withinRange = temp >= 0 && temp <= 8;
    await authFetch(`/api/wards/${getCurrentWardId()}/cold-chain`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ unit_name: unit, temperature_c: temp, within_range: withinRange }),
    });
    document.getElementById("coldChainTemp").value = "";
    loadColdChain();
  });
}

async function loadColdChain() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/cold-chain`);
  if (!res.ok) return;
  const entries = await res.json();
  const el = document.getElementById("coldChainListArea");
  el.innerHTML = entries.length === 0
    ? `<div class="no-alerts">No cold-chain entries logged yet.</div>`
    : entries.slice(0, 15).map((e) => `
        <div class="order-card">
          <div class="order-card-header">
            <span>${e.unit_name} &middot; ${e.temperature_c}°C</span>
            <span style="color:${e.within_range ? "var(--risk-low)" : "var(--risk-high)"}; font-family:var(--font-mono); font-size:0.75rem;">${e.within_range ? "OK" : "OUT OF RANGE"}</span>
          </div>
          <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint);">${e.recorded_by} &middot; ${new Date(e.created_at).toLocaleString()}</div>
        </div>
      `).join("");
}

async function loadDispensingHistory() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/dispensing-history`);
  const history = await res.json();
  const body = document.getElementById("dispensingHistoryBody");
  body.innerHTML = history
    .map(
      (h) => `
      <tr>
        <td style="font-family:var(--font-mono); font-size:0.75rem;">${h.dispensed_at ? new Date(h.dispensed_at).toLocaleString() : "--"}</td>
        <td>${h.patient_name} (Bed ${h.bed_number})</td>
        <td>${h.medicine_name}</td>
        <td>${h.dosage}</td>
        <td>${h.dispensed_by || "--"}</td>
      </tr>
    `
    )
    .join("");
}

document.getElementById("inventoryForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    medicine_name: document.getElementById("invMedicine").value.trim(),
    quantity_on_hand: parseInt(document.getElementById("invQuantity").value, 10),
    unit: document.getElementById("invUnit").value.trim() || "units",
    reorder_threshold: parseInt(document.getElementById("invThreshold").value, 10) || 10,
    reorder_quantity: document.getElementById("invReorderQty").value ? parseInt(document.getElementById("invReorderQty").value, 10) : null,
    expiry_date: document.getElementById("invExpiry").value || null,
    batch_number: document.getElementById("invBatch").value.trim() || null,
    is_controlled_substance: document.getElementById("invControlled").checked,
  };
  await authFetch(`/api/wards/${getCurrentWardId()}/inventory`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  document.getElementById("inventoryForm").reset();
  document.getElementById("invUnit").value = "tablets";
  document.getElementById("invThreshold").value = "10";
  loadInventory();
  loadControlledRegister();
});

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role !== "pharmacist") {
    document.body.innerHTML = "<p style='padding:24px'>Pharmacist access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadMedQueue();
    loadInventory();
    loadDispensingHistory();
    loadAdjustments();
    loadControlledRegister();
    renderColdChainCreateArea();
    loadColdChain();
    setInterval(loadMedQueue, 5000);
  }
}
