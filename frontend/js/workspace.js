requireAuth();

document.addEventListener("DOMContentLoaded", async () => {
  const user = getStoredUser();
  if (!user) return;
  document.getElementById("workspaceName").textContent = user.fullName || "VitalX User";
  document.getElementById("workspacePosition").textContent =
    `${user.positionTitle || roleLabel(user.role)}${user.department ? " · " + user.department : ""}${user.unit ? " · " + user.unit : ""}`;
  const role = document.getElementById("workspaceRole");
  role.textContent = roleLabel(user.role);
  role.className = `role-pill role-${user.role}`;

  const tools = user.tools || [];
  const features = user.features || [];
  document.getElementById("workspaceSummary").innerHTML = [
    summaryTile("Security role", roleLabel(user.role)),
    summaryTile("Position", user.positionTitle || "Staff"),
    summaryTile("Tools", tools.length),
    summaryTile("Features", features.length),
  ].join("");

  document.getElementById("workspaceTools").innerHTML = tools.map(t =>
    `<div class="workspace-chip"><strong>${t}</strong><span>Assigned to this position</span></div>`
  ).join("") || `<div class="no-alerts">No tools assigned.</div>`;

  document.getElementById("workspaceFeatures").innerHTML = features.map(f =>
    `<div class="workspace-feature"><span class="workspace-feature-dot"></span><span>${f}</span></div>`
  ).join("") || `<div class="no-alerts">No feature profile assigned.</div>`;
});

function summaryTile(label, value) {
  return `<div class="summary-tile"><div class="label">${label}</div><div class="value">${value}</div></div>`;
}
