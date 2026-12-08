// department.js — shared page for radiology, pathology, and MLT staff.
// The order_type queried depends on role: radiology staff see
// 'radiology' orders; pathology and MLT both see 'lab' orders (MLT
// does the bench work, pathology reviews/signs off -- both are
// allowed to submit results here, matching the server's permission
// check in main.py's _check_order_result_permission).

function orderTypeForRole(role) {
  return role === "radiology" ? "radiology" : "lab"; // pathology, mlt both work lab orders
}

function fmtTimeSimple(iso) {
  return iso ? new Date(iso).toLocaleString() : "--";
}

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;

  document.getElementById("pageTitle").textContent = `${roleLabel(user.role)} Queue`;
  document.getElementById("queueHeading").textContent = `Pending ${orderTypeForRole(user.role) === "radiology" ? "Radiology" : "Lab"} Orders`;
}

async function loadQueue() {
  const user = getStoredUser();
  const orderType = orderTypeForRole(user.role);
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/orders/queue?order_type=${orderType}`);
  if (res.status === 403) {
    document.body.innerHTML = "<p style='padding:24px'>Access required for this department. <a href='index.html'>Back to ward</a></p>";
    return;
  }
  const queue = await res.json();
  renderQueue(queue);
  loadStats(orderType);
}

async function loadStats(orderType) {
  try {
    const res = await authFetch(`/api/wards/${getCurrentWardId()}/orders/queue-stats?order_type=${orderType}`);
    const stats = await res.json();
    renderStats(stats);
  } catch (e) {
    // non-critical widget
  }
}

function renderStats(stats) {
  const el = document.getElementById("statsStrip");
  if (!el) return;
  el.innerHTML = `
    <div class="summary-tile"><div class="label">Pending</div><div class="value">${stats.pending_count}</div></div>
    <div class="summary-tile"><div class="label">Completed Today</div><div class="value">${stats.completed_today}</div></div>
    <div class="summary-tile"><div class="label">Avg TAT (min)</div><div class="value">${stats.average_tat_minutes ?? "--"}</div></div>
  `;
}

function renderQueue(queue) {
  const list = document.getElementById("queueList");
  const user = getStoredUser();
  const canCollect = ["nurse", "mlt", "pathology"].includes(user?.role);
  if (queue.length === 0) {
    list.innerHTML = `<div class="no-alerts">No pending orders in your queue.</div>`;
    return;
  }
  list.innerHTML = queue
    .map((o) => {
      const isLab = o.order_type === "lab";
      const overdue = o.due_at && new Date(o.due_at).getTime() < Date.now();
      const details = [
        isLab && o.sample_type ? `Sample: ${o.sample_type}${o.container_type ? ` (${o.container_type})` : ""}` : null,
        !isLab && o.modality ? `Modality: ${o.modality}${o.body_region ? ` — ${o.body_region}` : ""}` : null,
        !isLab && o.contrast_required ? `Contrast required${o.contrast_contraindications ? ` — ${o.contrast_contraindications}` : ""}` : null,
        !isLab && o.compare_with_date ? `Compare with study from ${o.compare_with_date}` : null,
        o.is_repeat ? "⟳ Repeat / re-test" : null,
        o.specimen_id ? `Specimen ID: ${o.specimen_id}` : null,
      ].filter(Boolean);

      const collectionRow = isLab
        ? `<div style="font-family:var(--font-mono); font-size:0.75rem; margin:8px 0; display:flex; align-items:center; gap:10px;">
            <span style="color:${o.collection_status === "not_collected" ? "var(--risk-medium)" : "var(--risk-low)"};">
              Collection: ${o.collection_status.replace("_", " ")}${o.collected_by ? ` (${o.collected_by})` : ""}
            </span>
            ${canCollect && o.collection_status === "not_collected" ? `<button data-collect-id="${o.id}" data-collect-status="collected" class="bed-btn">Mark Collected</button>` : ""}
            ${canCollect && o.collection_status === "collected" ? `<button data-collect-id="${o.id}" data-collect-status="received_in_lab" class="bed-btn">Mark Received in Lab</button>` : ""}
          </div>`
        : `<div style="font-family:var(--font-mono); font-size:0.75rem; margin:8px 0; display:flex; align-items:center; gap:10px;">
            <span style="color:${o.performed_by ? "var(--risk-low)" : "var(--risk-medium)"};">
              ${o.performed_by ? `Performed by ${o.performed_by} (${fmtTimeSimple(o.performed_at)})` : "Not yet performed"}
            </span>
            ${user?.role === "radiology" && !o.performed_by ? `<button data-perform-id="${o.id}" class="bed-btn">Mark Performed</button>` : ""}
          </div>`;

      const resultFields = isLab
        ? `<textarea id="resultText-${o.id}" placeholder="Findings / result" class="login-input" style="width:100%; min-height:60px; font-family:var(--font-mono); font-size:0.82rem;"></textarea>
           <div style="display:flex; gap:10px; margin-top:8px;">
             <input type="number" step="any" id="resultValue-${o.id}" placeholder="Result value (optional)" class="login-input" style="max-width:180px;" />
             <input type="text" id="resultUnit-${o.id}" placeholder="Unit" class="login-input" style="max-width:120px;" />
           </div>`
        : `
          <textarea id="findings-${o.id}" placeholder="Findings" class="login-input" style="width:100%; min-height:50px; font-family:var(--font-mono); font-size:0.82rem;"></textarea>
          <textarea id="impression-${o.id}" placeholder="Impression" class="login-input" style="width:100%; min-height:40px; margin-top:8px; font-family:var(--font-mono); font-size:0.82rem;"></textarea>
        `;

      return `
      <div class="order-card" ${overdue ? 'style="border-color: var(--risk-high);"' : ""}>
        <div class="order-card-header">
          <span>${o.patient_name} (Bed ${o.bed_number}) &middot; ${o.test_name} &middot; <span class="order-priority-${o.priority}">${o.priority.toUpperCase()}</span></span>
          <span class="order-status-${o.status}">${overdue ? "OVERDUE" : o.status.replace("_", " ").toUpperCase()}</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-bottom:6px;">
          ${o.patient_age ? `Age ${o.patient_age} &middot; ` : ""}${o.patient_surgery_type || ""} &middot;
          Ordered by ${o.ordered_by_name} &middot; ${new Date(o.created_at).toLocaleString()}${o.due_at ? ` &middot; due by ${new Date(o.due_at).toLocaleString()}` : ""}
        </div>
        ${details.length > 0 ? `<div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-muted); margin-bottom:6px;">${details.join(" &middot; ")}</div>` : ""}
        ${collectionRow}
        ${resultFields}
        <input type="text" id="remarks-${o.id}" placeholder="Additional remarks (optional)" class="login-input" style="margin-top:8px;" />
        <input type="file" id="file-${o.id}" accept="image/*,application/pdf" style="margin-top:8px; font-family:var(--font-body); font-size:0.8rem; color:var(--text-muted);" />
        <label style="display:flex; align-items:center; gap:6px; margin-top:8px; font-family:var(--font-mono); font-size:0.75rem; color:var(--risk-high);">
          <input type="checkbox" id="critical-${o.id}" /> Flag as critical result (alerts the ward immediately)
        </label>
        <div style="margin-top:10px;">
          <button data-order-id="${o.id}" class="bed-btn bed-btn-primary">Submit Result</button>
        </div>
      </div>
    `;
    })
    .join("");

  list.querySelectorAll("[data-collect-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(`/api/orders/${btn.dataset.collectId}/collect`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: btn.dataset.collectStatus }),
      });
      loadQueue();
    });
  });

  list.querySelectorAll("[data-perform-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(`/api/orders/${btn.dataset.performId}/mark-performed`, { method: "POST" });
      loadQueue();
    });
  });

  list.querySelectorAll("[data-order-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const orderId = btn.dataset.orderId;
      const findingsEl = document.getElementById(`findings-${orderId}`);
      const impressionEl = document.getElementById(`impression-${orderId}`);
      const isStructured = !!findingsEl;
      const resultText = isStructured
        ? findingsEl.value.trim()
        : document.getElementById(`resultText-${orderId}`).value.trim();
      const remarks = document.getElementById(`remarks-${orderId}`).value.trim();
      const isCritical = document.getElementById(`critical-${orderId}`).checked;
      const fileInput = document.getElementById(`file-${orderId}`);
      if (!resultText) { alert("Enter findings/result before submitting."); return; }

      const formData = new FormData();
      formData.append("result_text", resultText);
      formData.append("remarks", remarks);
      formData.append("is_critical", isCritical);
      if (isStructured) {
        formData.append("findings", findingsEl.value.trim());
        formData.append("impression", impressionEl.value.trim());
      } else {
        const valueEl = document.getElementById(`resultValue-${orderId}`);
        const unitEl = document.getElementById(`resultUnit-${orderId}`);
        if (valueEl && valueEl.value !== "") formData.append("result_value", valueEl.value);
        if (unitEl && unitEl.value.trim()) formData.append("result_unit", unitEl.value.trim());
      }
      if (fileInput.files && fileInput.files.length > 0) {
        formData.append("file", fileInput.files[0]);
      }

      const res = await authFetch(`/api/orders/${orderId}/result`, { method: "POST", body: formData });
      if (!res.ok) {
        alert("Could not submit result.");
        return;
      }
      const updated = await res.json();
      if (updated.abnormal_flag && updated.abnormal_flag !== "normal") {
        alert(`Note: result flagged as ${updated.abnormal_flag.replace("_", " ").toUpperCase()} against the reference range.`);
      }
      loadQueue();
    });
  });
}

if (requireAuth()) {
  const user = getStoredUser();
  if (!["radiology", "pathology", "mlt"].includes(user?.role)) {
    document.body.innerHTML = "<p style='padding:24px'>This page is for radiology, pathology, or MLT staff. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadQueue();
    setInterval(loadQueue, 5000);
  }
}
