// admin.js — admin console: ward summary, create account, list accounts.

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  el.innerHTML = `${user.fullName} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;
}

function summaryTile(label, value) {
  return `<div class="summary-tile"><div class="label">${label}</div><div class="value">${value}</div></div>`;
}

async function loadSummary() {
  const res = await authFetch(`/api/admin/summary?ward_id=${getCurrentWardId()}`);
  if (res.status === 403) {
    document.body.innerHTML = "<p style='padding:24px'>Admin access required. <a href='index.html'>Back to ward</a></p>";
    return;
  }
  const s = await res.json();
  const adt = await (await authFetch(`/api/admin/adt-summary?ward_id=${getCurrentWardId()}`)).json().catch(() => ({}));
  const grid = document.getElementById("summaryGrid");
  grid.innerHTML = [
    summaryTile("Total Patients", s.patient_count),
    summaryTile("Critical Alerts", s.active_critical_alerts),
    summaryTile("Warning Alerts", s.active_warning_alerts),
    summaryTile("Avg NEWS2 (ward)", s.average_news2 ?? "--"),
    summaryTile("Diagnostic Reports", s.total_diagnostic_reports),
    summaryTile("ML Mode", s.ml_using_real_model ? "Trained model" : "Heuristic"),
    summaryTile("Admissions Today", adt.admissions_today ?? "--"),
    summaryTile("Discharges Today", adt.discharges_today ?? "--"),
    summaryTile("Transfers Today", adt.transfers_today ?? "--"),
  ].join("");
}

async function loadAnalyticsWidgets() {
  const [alos, readmission, alertResponse] = await Promise.all([
    authFetch(`/api/admin/length-of-stay?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
    authFetch(`/api/admin/readmission-rate?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
    authFetch(`/api/admin/alert-response-stats?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
  ]);
  const grid = document.getElementById("analyticsGrid");
  grid.innerHTML = [
    summaryTile("Avg Length of Stay (hrs)", alos.avg_length_of_stay_hours ?? "--"),
    summaryTile("Discharged Patients", alos.discharged_count ?? "--"),
    summaryTile("Readmission Rate (30d)", readmission.readmission_rate_pct !== null && readmission.readmission_rate_pct !== undefined ? `${readmission.readmission_rate_pct}%` : "--"),
    summaryTile("Avg Alert Response (min)", alertResponse.avg_response_minutes ?? "--"),
    summaryTile("Alerts Acknowledged", alertResponse.total_acknowledged ?? "--"),
  ].join("");
}

document.getElementById("exportAuditBtn").addEventListener("click", async () => {
  const res = await authFetch("/api/admin/audit-log/export");
  if (!res.ok) { alert("Could not export audit log."); return; }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "audit_log.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
});

async function loadQualityWidgets() {
  const [isolation, staffing, referralTat] = await Promise.all([
    authFetch(`/api/admin/isolation-usage?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
    authFetch(`/api/admin/staffing-ratios?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
    authFetch(`/api/admin/referral-tat?ward_id=${getCurrentWardId()}`).then((r) => r.json()).catch(() => ({})),
  ]);
  const grid = document.getElementById("qualityGrid");
  grid.innerHTML = [
    summaryTile("Isolation Beds In Use", `${isolation.isolation_patients_current ?? "--"} / ${isolation.isolation_capable_beds ?? "--"}`),
    summaryTile("Patients / Nurse", staffing.patients_per_nurse ?? "--"),
    summaryTile("Patients / Doctor", staffing.patients_per_doctor ?? "--"),
    summaryTile("Avg. Time to Accept Referral (min)", referralTat.avg_minutes_to_accept ?? "--"),
    summaryTile("Avg. Referral Completion (min)", referralTat.avg_minutes_accept_to_complete ?? "--"),
    summaryTile("Total Referrals", referralTat.total_referrals ?? "--"),
  ].join("");
}

async function loadRestockRequests() {
  const res = await authFetch("/api/admin/restock-requests?status=pending");
  const requests = await res.json();
  const el = document.getElementById("restockList");
  if (requests.length === 0) {
    el.innerHTML = `<div class="no-alerts">No pending restock requests.</div>`;
    return;
  }
  el.innerHTML = requests
    .map(
      (r) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${r.medicine_name} &middot; requested ${r.requested_qty} units</span>
          <span class="order-status-ordered">PENDING</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.75rem; color:var(--text-faint); margin-bottom:8px;">
          Requested by ${r.requested_by} &middot; ${new Date(r.created_at).toLocaleString()}
        </div>
        <button data-request-id="${r.id}" class="bed-btn bed-btn-primary">Mark Fulfilled</button>
      </div>
    `
    )
    .join("");
  el.querySelectorAll("[data-request-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(`/api/admin/restock-requests/${btn.dataset.requestId}/fulfill`, { method: "POST" });
      loadRestockRequests();
    });
  });
}

async function loadCredentials() {
  const res = await authFetch("/api/admin/credentials-expiring?within_days=60");
  const doctors = await res.json();
  const el = document.getElementById("credentialsList");
  if (doctors.length === 0) {
    el.innerHTML = `<div class="no-alerts">No doctor credentials expiring within 60 days.</div>`;
    return;
  }
  el.innerHTML = doctors
    .map((d) => {
      const expired = new Date(d.license_expiry) < new Date();
      return `
      <div class="order-card">
        <div class="order-card-header">
          <span>Dr. ${d.full_name}${d.specialty ? ` (${specialtyLabel(d.specialty)})` : ""}</span>
          <span class="${expired ? "order-priority-stat" : "order-priority-urgent"}">${expired ? "EXPIRED" : "EXPIRING"} ${d.license_expiry}</span>
        </div>
      </div>
    `;
    })
    .join("");
}

async function loadLowStock() {
  const res = await authFetch(`/api/admin/low-stock?ward_id=${getCurrentWardId()}`);
  const data = await res.json();
  const el = document.getElementById("lowStockList");
  const rows = [];
  data.low_stock.forEach((item) => rows.push(`
    <div class="order-card">
      <div class="order-card-header">
        <span>${item.medicine_name}</span>
        <span class="order-priority-stat">LOW STOCK</span>
      </div>
      <div style="font-family:var(--font-mono); font-size:0.8rem;">${item.quantity_on_hand} ${item.unit} on hand (reorder at ${item.reorder_threshold})</div>
    </div>
  `));
  data.expiring_soon.forEach((item) => rows.push(`
    <div class="order-card">
      <div class="order-card-header">
        <span>${item.medicine_name}</span>
        <span class="order-priority-urgent">EXPIRING</span>
      </div>
      <div style="font-family:var(--font-mono); font-size:0.8rem;">Expires ${item.expiry_date}${item.batch_number ? ` &middot; batch ${item.batch_number}` : ""}</div>
    </div>
  `));
  el.innerHTML = rows.length > 0 ? rows.join("") : `<div class="no-alerts">No low-stock or expiring items.</div>`;
}

async function loadShiftUserOptions() {
  const res = await authFetch("/api/admin/users");
  const users = await res.json();
  const select = document.getElementById("shiftUser");
  select.innerHTML = users
    .filter((u) => u.role !== "hospital_admin")
    .map((u) => `<option value="${u.id}" data-name="${u.full_name}" data-role="${u.role}">${u.full_name} (${roleLabel(u.role)})</option>`)
    .join("");
}

async function loadShifts() {
  const res = await authFetch(`/api/admin/shifts?ward_id=${getCurrentWardId()}`);
  const shifts = await res.json();
  const body = document.getElementById("shiftsBody");
  body.innerHTML = shifts
    .map(
      (s) => `
      <tr>
        <td>${s.shift_date}</td>
        <td>${s.shift_type}</td>
        <td>${s.user_name}</td>
        <td><span class="role-pill role-${s.role}">${roleLabel(s.role)}</span></td>
        <td><button data-shift-id="${s.id}" class="bed-btn bed-btn-danger">Remove</button></td>
      </tr>
    `
    )
    .join("");
  body.querySelectorAll("[data-shift-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(`/api/admin/shifts/${btn.dataset.shiftId}`, { method: "DELETE" });
      loadShifts();
    });
  });
}

document.getElementById("shiftForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const select = document.getElementById("shiftUser");
  const opt = select.options[select.selectedIndex];
  if (!opt) return;
  const payload = {
    user_id: select.value,
    user_name: opt.dataset.name,
    role: opt.dataset.role,
    shift_date: document.getElementById("shiftDate").value,
    shift_type: document.getElementById("shiftType").value,
    ward_id: getCurrentWardId(),
  };
  if (!payload.shift_date) { alert("Pick a date."); return; }
  await authFetch("/api/admin/shifts", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  loadShifts();
});

async function loadAuditLog() {
  const res = await authFetch("/api/admin/audit-log?limit=100");
  const entries = await res.json();
  const body = document.getElementById("auditBody");
  body.innerHTML = entries
    .map(
      (e) => `
      <tr>
        <td style="font-family:var(--font-mono); font-size:0.75rem;">${new Date(e.timestamp).toLocaleString()}</td>
        <td>${e.actor_name}${e.actor_role ? ` (${roleLabel(e.actor_role)})` : ""}</td>
        <td>${e.action}</td>
        <td style="font-family:var(--font-mono); font-size:0.75rem;">${e.details || ""}</td>
      </tr>
    `
    )
    .join("");
}

async function loadUsers() {
  const res = await authFetch("/api/admin/users");
  const users = await res.json();
  const body = document.getElementById("usersBody");
  body.innerHTML = users
    .map(
      (u) => `
      <tr>
        <td>${u.full_name}</td>
        <td>${u.username}</td>
        <td><span class="role-pill role-${u.role}">${roleLabel(u.role)}</span></td>
        <td>${u.specialty ? specialtyLabel(u.specialty) : "--"}</td>
      </tr>
    `
    )
    .join("");
}

document.getElementById("newRole").addEventListener("change", (e) => {
  document.getElementById("specialtyRow").style.display = e.target.value === "doctor" ? "grid" : "none";
});
document.getElementById("specialtyRow").style.display = "none"; // hidden until "doctor" is selected

document.getElementById("createUserForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errorEl = document.getElementById("createUserError");
  const successEl = document.getElementById("createUserSuccess");
  errorEl.classList.add("hidden");
  successEl.classList.add("hidden");

  const role = document.getElementById("newRole").value;
  const payload = {
    full_name: document.getElementById("newFullName").value.trim(),
    username: document.getElementById("newUsername").value.trim(),
    password: document.getElementById("newPassword").value,
    role,
    specialty: role === "doctor" ? document.getElementById("newSpecialty").value : null,
    license_expiry: role === "doctor" ? (document.getElementById("newLicenseExpiry").value || null) : null,
    employee_number: document.getElementById("newEmployeeNumber").value.trim() || null,
    position_title: document.getElementById("newPositionTitle").value.trim() || null,
    department: document.getElementById("newDepartment").value.trim() || null,
    unit: document.getElementById("newUnit").value.trim() || null,
    professional_registration: document.getElementById("newRegistration").value.trim() || null,
    qualification: document.getElementById("newQualification").value.trim() || null,
    phone: document.getElementById("newPhone").value.trim() || null,
  };

  try {
    const res = await authFetch("/api/admin/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      errorEl.textContent = data.detail || "Could not create account.";
      errorEl.classList.remove("hidden");
      return;
    }

    successEl.textContent = `Account "${payload.username}" created.`;
    successEl.classList.remove("hidden");
    document.getElementById("createUserForm").reset();
    loadUsers();
    loadShiftUserOptions();
  } catch (err) {
    errorEl.textContent = "Could not reach the server.";
    errorEl.classList.remove("hidden");
  }
});

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role !== "hospital_admin") {
    document.body.innerHTML = "<p style='padding:24px'>Admin access required. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadSummary();
    loadUsers();
    loadQualityWidgets();
    loadAnalyticsWidgets();
    loadRestockRequests();
    loadCredentials();
    loadLowStock();
    loadShiftUserOptions();
    loadShifts();
    loadAuditLog();
  }
}


function wirePositionCatalogue(accessCatalog) {
  const datalist = document.getElementById("positionCatalogue");
  const input = document.getElementById("newPositionTitle");
  const roleSelect = document.getElementById("newRole");
  const department = document.getElementById("newDepartment");
  const unit = document.getElementById("newUnit");
  const preview = document.getElementById("positionAccessPreview");
  const roleEl = document.getElementById("positionAccessRole");
  const toolsEl = document.getElementById("positionAccessTools");
  const featuresEl = document.getElementById("positionAccessFeatures");
  if (!datalist || !input) return;

  datalist.innerHTML = accessCatalog.map(x => `<option value="${x.position}">${x.division}</option>`).join("");

  function applyPosition() {
    const match = accessCatalog.find(x => x.position.toLowerCase() === input.value.trim().toLowerCase());
    if (!match) {
      preview.classList.add("hidden");
      return;
    }
    roleSelect.value = match.role;
    department.value = match.division;
    if (!unit.value) unit.value = match.position;
    roleSelect.dispatchEvent(new Event("change"));
    preview.classList.remove("hidden");
    roleEl.textContent = `Security role: ${roleLabel(match.role)}`;
    toolsEl.innerHTML = `Tools: ${(match.tools || []).map(t => `<span>${t}</span>`).join("")}`;
    featuresEl.innerHTML = `Features: ${(match.features || []).map(t => `<span>${t}</span>`).join("")}`;
  }
  input.addEventListener("change", applyPosition);
  input.addEventListener("blur", applyPosition);
}

async function loadEnterpriseAdmin() {
  const [staffRes, masterRes, rolesRes, loginRes, catalogRes, accessRes] = await Promise.all([
    authFetch("/api/admin/staff-directory"),
    authFetch("/api/admin/master-data"),
    authFetch("/api/admin/roles"),
    authFetch("/api/admin/login-history?limit=100"),
    authFetch("/api/admin/enterprise-catalog"),
    authFetch("/api/admin/position-access")
  ]);
  const staff = await staffRes.json();
  const masters = await masterRes.json();
  const roles = await rolesRes.json();
  const logins = await loginRes.json();
  const catalog = await catalogRes.json();
  const accessCatalog = await accessRes.json();
  wirePositionCatalogue(accessCatalog);

  document.getElementById("enterpriseCatalogGrid").innerHTML = [
    summaryTile("Positions", catalog.positions.length),
    summaryTile("Departments", catalog.departments.length),
    summaryTile("Login Roles", catalog.roles.length),
    summaryTile("Clinical Privileges", catalog.clinical_privileges.length),
    summaryTile("Position Access Profiles", accessCatalog.length),
    summaryTile("Staff Accounts", staff.length),
  ].join("");
  document.getElementById("enterpriseCatalogLists").innerHTML = `
    <div class="order-card"><div class="order-card-header"><span>Complete Position Catalogue</span><span>${catalog.positions.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.72rem;line-height:1.8;">${catalog.positions.map(x => `${x.title} — ${x.division}`).join(" · ")}</div></div>
    <div class="order-card"><div class="order-card-header"><span>Hospital Departments</span><span>${catalog.departments.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.72rem;line-height:1.8;">${catalog.departments.map(x => x.name).join(" · ")}</div></div>
    <div class="order-card"><div class="order-card-header"><span>Clinical Privilege Catalogue</span><span>${catalog.clinical_privileges.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.72rem;line-height:1.8;">${catalog.clinical_privileges.map(x => `${x.privilege}${x.specialty ? ` [${x.specialty}]` : ""}`).join(" · ")}</div></div>`;

  const groupedAccess = accessCatalog.reduce((acc, x) => {
    (acc[x.division] ||= []).push(x);
    return acc;
  }, {});
  const accessHtml = Object.entries(groupedAccess).map(([division, items]) => `
    <div class="order-card">
      <div class="order-card-header"><span>${division}</span><span>${items.length} positions</span></div>
      <div class="vital-chip-row">
        ${items.map(x => `<span class="access-chip"><strong>${x.position}</strong><small>${roleLabel(x.role)} · ${x.tools.slice(0,4).join(" · ")}</small></span>`).join("")}
      </div>
    </div>`).join("");
  document.getElementById("enterpriseCatalogLists").insertAdjacentHTML("beforeend",
    `<div class="order-card"><div class="order-card-header"><span>Position → Security Role → Tools</span><span>Enterprise access matrix</span></div>${accessHtml}</div>`);

  const roleGrid = document.getElementById("roleSummaryGrid");
  const roleCounts = {};
  staff.forEach(x => roleCounts[x.role] = (roleCounts[x.role] || 0) + 1);
  roleGrid.innerHTML = Object.entries(roleCounts).map(([r,c]) => summaryTile(roleLabel(r), c)).join("");

  document.getElementById("staffDirectoryBody").innerHTML = staff.map(u => `
    <tr>
      <td><strong>${u.full_name}</strong><br><small>${u.username}</small></td>
      <td>${u.position_title || "--"}</td>
      <td>${u.department || "--"}${u.unit ? " / " + u.unit : ""}</td>
      <td><span class="role-pill role-${u.role}">${roleLabel(u.role)}</span></td>
      <td><div class="staff-chip-list">${(u.tools || []).slice(0,5).map(x => `<span>${x}</span>`).join("")}</div></td>
      <td><div class="staff-feature-list">${(u.features || []).slice(0,3).map(x => `<span>${x}</span>`).join("")}</div></td>
      <td>${u.employee_number || "--"}</td>
      <td><span class="order-status-${u.account_status === "active" ? "ordered" : "cancelled"}">${(u.account_status || "active").toUpperCase()}</span></td>
      <td>${u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "Never"}</td>
      <td>${u.role !== "hospital_admin" ? `<button class="bed-btn" onclick="toggleStaffAccount('${u.id}','${u.account_status || "active"}')">${u.account_status === "active" ? "Lock" : "Activate"}</button>` : ""}</td>
    </tr>`).join("");

  document.getElementById("masterDataGrid").innerHTML = [
    summaryTile("Medicines", masters.medicines.length),
    summaryTile("Laboratory Tests", masters.lab_tests.length),
    summaryTile("Radiology / Cardiology Tests", masters.radiology_tests.length),
    summaryTile("Specialists", masters.specialists.length),
    summaryTile("Biomedical Equipment", masters.biomedical_equipment.length),
    summaryTile("Configured Roles", roles.filter(x => x.permissions && x.permissions.length).length),
  ].join("");

  const md = document.getElementById("masterDataLists");
  md.innerHTML = `
    <div class="order-card"><div class="order-card-header"><span>Medicines</span><span>${masters.medicines.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.78rem;">${masters.medicines.map(x => `${x.generic_name} ${x.strength || ""} (${x.dosage_form || ""})`).join(" · ")}</div></div>
    <div class="order-card"><div class="order-card-header"><span>Laboratory — MLT workflow</span><span>${masters.lab_tests.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.78rem;">${masters.lab_tests.map(x => `${x.test_code}: ${x.test_name} [${x.section}]`).join(" · ")}</div></div>
    <div class="order-card"><div class="order-card-header"><span>Radiology / Diagnostic Tests</span><span>${masters.radiology_tests.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.78rem;">${masters.radiology_tests.map(x => `${x.test_code}: ${x.test_name} [${x.modality}]`).join(" · ")}</div></div>
    <div class="order-card"><div class="order-card-header"><span>Specialists</span><span>${masters.specialists.length}</span></div>
    <div style="font-family:var(--font-mono);font-size:.78rem;">${masters.specialists.map(x => `${x.specialist_name} — ${x.specialty}`).join(" · ")}</div></div>`;

  document.getElementById("biomedBody").innerHTML = masters.biomedical_equipment.map(x => `
    <tr><td>${x.equipment_code}</td><td>${x.equipment_name}</td><td>${x.category}</td><td>${x.manufacturer || "--"} ${x.model || ""}</td>
    <td>${x.location || "--"}</td><td>${x.status}</td><td>${x.calibration_due || "--"}</td><td>${x.assigned_engineer || "Biomedical Division"}</td></tr>
  `).join("");

  document.getElementById("loginHistoryBody").innerHTML = logins.map(x => `
    <tr><td>${new Date(x.timestamp).toLocaleString()}</td><td>${x.username || "--"}</td>
    <td>${x.success ? "SUCCESS" : "FAILED"}</td><td>${x.ip_address || "--"}</td></tr>
  `).join("");
}

async function toggleStaffAccount(id, status) {
  const next = status === "active" ? "locked" : "active";
  const r = await authFetch(`/api/admin/users/${id}/status`, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({status:next})
  });
  if (!r.ok) { alert("Could not change account status."); return; }
  loadEnterpriseAdmin();
}

loadEnterpriseAdmin();
