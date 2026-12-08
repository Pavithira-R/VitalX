// auth.js — shared across all pages. Handles token storage,
// authenticated fetch, and redirecting to login when not authenticated.
//
// Token is stored in localStorage. VitalX runs on the hospital's own
// machine or network, so standard browser storage is used here.

const AUTH_TOKEN_KEY = "ward_monitor_token";
const AUTH_USER_KEY = "ward_monitor_user";
const CURRENT_WARD_KEY = "ward_monitor_current_ward";

// The currently-selected ward, independent of which ward the logged-in
// user's account is nominally assigned to -- lets a nurse/doctor switch
// between Surgical/Maternity/Medical wards from the sidebar. Falls back
// to the user's own assigned ward, then to "ward-1".
function getCurrentWardId() {
  const stored = localStorage.getItem(CURRENT_WARD_KEY);
  if (stored) return stored;
  const user = getStoredUser();
  return user?.wardId || "ward-1";
}

function setCurrentWardId(wardId) {
  localStorage.setItem(CURRENT_WARD_KEY, wardId);
}

function getToken() {
  return localStorage.getItem(AUTH_TOKEN_KEY);
}

function getStoredUser() {
  const raw = localStorage.getItem(AUTH_USER_KEY);
  return raw ? JSON.parse(raw) : null;
}

function setAuth(token, user) {
  localStorage.setItem(AUTH_TOKEN_KEY, token);
  localStorage.setItem(AUTH_USER_KEY, JSON.stringify(user));
}

function clearAuth() {
  localStorage.removeItem(AUTH_TOKEN_KEY);
  localStorage.removeItem(AUTH_USER_KEY);
  localStorage.removeItem(CURRENT_WARD_KEY);
}

function requireAuth() {
  if (!getToken()) {
    window.location.href = "login.html";
    return false;
  }
  return true;
}

// Wraps fetch() to attach the bearer token automatically, and bounces
// to the login page on a 401 (expired/invalid token).
async function authFetch(url, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}), Authorization: `Bearer ${token}` };
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    clearAuth();
    window.location.href = "login.html";
    throw new Error("Session expired");
  }
  return res;
}

function logout() {
  clearAuth();
  window.location.href = "login.html";
}

function roleLabel(role) {
  const labels = {
    nurse: "Nurse",
    doctor: "Doctor",
    hospital_admin: "Hospital Director",
    pharmacist: "Pharmacist",
    radiology: "Radiology",
    pathology: "Pathology",
    mlt: "MLT",
    reception: "Reception",
    dispatcher: "Ambulance Dispatcher",
    ambulance_crew: "Ambulance Crew",
    receiving_nurse: "Receiving Nurse",
    blood_bank: "Blood Bank",
    ot: "Operating Theatre",
    icu: "ICU",
    allied_service: "Allied Services",
    biomedical_engineer: "Biomedical Engineer",
    biomedical_technician: "Biomedical Technician",
    health_informatics: "Health Informatics",
    records_officer: "Medical Records",
    quality_officer: "Quality Management",
    privacy_officer: "Data Protection / Privacy",
    finance_officer: "Finance",
    storekeeper: "Stores & Procurement",
    patient: "Patient",
  };
  return labels[role] || role;
}

function alertSourceLabel(source) {
  const labels = { news2: "NEWS2 (rule-based)", ml_model: "ML model", trend: "Trend projection" };
  return labels[source] || source;
}

function specialtyLabel(specialty) {
  const labels = {
    general_medicine: "General Medicine",
    cardiology: "Cardiology",
    neurology: "Neurology",
    nephrology: "Nephrology",
    general_surgery: "General Surgery",
    orthopedics: "Orthopedics",
    pulmonology: "Pulmonology",
    gastroenterology: "Gastroenterology",
  };
  return labels[specialty] || specialty;
}

// Roles allowed to acknowledge alerts -- must match the server's
// auth.require_role("nurse", "doctor") check on /api/alerts/{id}/acknowledge.
// Kept in sync manually since this is a demo without a shared schema;
// the server is the actual source of truth/enforcement either way.
function canAcknowledgeAlerts(role) {
  return role === "nurse" || role === "doctor";
}

// Builds the set of nav links relevant to the logged-in user's role,
// so each department only sees links that matter to them.
function getNavLinksForRole(role) {
  const links = [{ href: "workspace.html", label: "My Workspace" }];
  if (role === "nurse" || role === "doctor") links.push({ href: "index.html", label: "Ward" });
  if (role === "nurse" || role === "doctor") links.push({ href: "beds.html", label: "Beds" });
  if (role === "nurse" || role === "doctor") links.push({ href: "tasks.html", label: "My Tasks" });
  if (role === "nurse" || role === "doctor") links.push({ href: "maternity.html", label: "Birth Register" });
  if (role === "nurse" || role === "mlt") links.push({ href: "sterilization.html", label: "Sterilization" });
  if (["reception", "doctor", "hospital_admin", "nurse"].includes(role)) links.push({ href: "opd.html", label: "OPD" });
  if (["reception","doctor","nurse","hospital_admin"].includes(role)) links.push({ href: "emergency.html", label: "Emergency" });
  if (["doctor", "nurse", "hospital_admin", "reception"].includes(role)) links.push({ href: "monitoring.html", label: "Live Monitoring" });
  if (["doctor", "dispatcher", "ambulance_crew", "receiving_nurse", "hospital_admin"].includes(role)) links.push({ href: "ambulance.html", label: "Ambulance Transfers" });
  if (role === "pharmacist") links.push({ href: "pharmacy.html", label: "Pharmacy" });
  if (["blood_bank","doctor","nurse","hospital_admin"].includes(role)) links.push({ href: "blood-bank.html", label: "Blood Bank" });
  if (["ot","doctor","nurse","hospital_admin"].includes(role)) links.push({ href: "theatre.html", label: "Operating Theatre" });
  if (["icu","doctor","nurse","hospital_admin"].includes(role)) links.push({ href: "icu.html", label: "ICU" });
  if (["allied_service","doctor","nurse","hospital_admin"].includes(role)) links.push({ href: "services.html", label: "Allied Services" });
  if (role === "doctor") links.push({ href: "consultant.html", label: "Referrals" });
  if (role === "radiology") links.push({ href: "department.html?dept=radiology", label: "Radiology Queue" });
  if (role === "pathology") links.push({ href: "department.html?dept=pathology", label: "Pathology Queue" });
  if (role === "mlt") links.push({ href: "department.html?dept=mlt", label: "Lab Queue" });
  if (role === "hospital_admin") links.push({ href: "admin.html", label: "Director Control Center" });
  if (role === "hospital_admin") links.push({ href: "enterprise-his.html", label: "Enterprise HIS" });
  if (role === "hospital_admin") links.push({ href: "command-centre.html", label: "Command Centre" });
  if (["biomedical_engineer","biomedical_technician"].includes(role)) links.push({ href: "biomedical.html", label: "Biomedical Division" });
  if (role === "hospital_admin") links.push({ href: "compliance.html", label: "Compliance" });
  if (role === "housekeeping") links.push({ href: "services.html", label: "Support Services" });
  return links;
}

// Icon glyphs for the sidebar nav, keyed by href (kept deliberately
// simple/monochrome-friendly rather than pulling in an icon library).
function navIconFor(href) {
  const icons = {
    "workspace.html": "✦",
    "index.html": "🩺",
    "beds.html": "🛏",
    "admit.html": "📋",
    "pharmacy.html": "💊",
    "blood-bank.html": "🩸",
    "theatre.html": "🔪",
    "icu.html": "🫀",
    "services.html": "🧑‍⚕️",
    "consultant.html": "🔁",
    "tasks.html": "✅",
    "maternity.html": "👶",
    "sterilization.html": "🧼",
    "opd.html": "🩹",
    "emergency.html": "🚨",
    "monitoring.html": "📈",
    "ambulance.html": "🚑",
    "admin.html": "⚙",
    "enterprise-his.html": "▦",
    "command-centre.html": "⌘",
    "compliance.html": "📜",
  };
  if (icons[href]) return icons[href];
  if (href.startsWith("department.html")) {
    if (href.includes("radiology")) return "🩻";
    if (href.includes("pathology")) return "🧪";
    if (href.includes("mlt")) return "🧫";
    return "🧾";
  }
  return "•";
}

// Injects the fixed glass sidebar (logo, role-aware nav, user + sign
// out) into every authenticated page. Runs automatically on load so
// no individual HTML file needs to declare sidebar markup -- one
// change here reaches all nine pages. Skipped on login.html and
// whenever there's no signed-in user yet.
function renderSidebar() {
  const user = getStoredUser();
  const path = window.location.pathname.split("/").pop() || "index.html";
  if (!user || path === "login.html") return;

  document.body.classList.add("has-sidebar");

  const links = getNavLinksForRole(user.role);
  const navHtml = links
    .map((l) => {
      const linkPage = l.href.split("?")[0];
      const isActive = linkPage === path;
      return `<a href="${l.href}" class="sidebar-nav-link${isActive ? " active" : ""}">
                <span class="icon">${navIconFor(l.href)}</span>${l.label}
              </a>`;
    })
    .join("");

  const canSearch = user.role === "nurse" || user.role === "doctor";
  const searchHtml = canSearch
    ? `<div class="sidebar-search-wrap">
         <input type="text" id="sidebarSearch" class="sidebar-search" placeholder="Search patients..." autocomplete="off" />
         <div id="sidebarSearchResults" class="sidebar-search-results hidden"></div>
       </div>`
    : "";
  const bellHtml = canSearch
    ? `<button id="sidebarAlertBell" class="sidebar-bell" title="Active alerts">
         🔔 <span id="sidebarAlertCount" class="sidebar-bell-count hidden">0</span>
       </button>`
    : "";

  const canSwitchWard = ["nurse", "doctor", "hospital_admin", "pharmacist", "radiology", "pathology", "mlt"].includes(user.role);
  const wardSwitcherHtml = canSwitchWard
    ? `<div class="sidebar-search-wrap"><select id="sidebarWardSwitcher" class="sidebar-search"><option value="">Loading wards...</option></select></div>`
    : "";

  const sidebar = document.createElement("aside");
  sidebar.className = "sidebar";
  sidebar.innerHTML = `
    <div class="sidebar-logo"><span class="brand-mark">V</span><span>VitalX</span></div>
    ${wardSwitcherHtml}
    ${searchHtml}
    ${bellHtml}
    <nav class="sidebar-nav">${navHtml}</nav>
    <div class="sidebar-tools">${(user.tools || []).slice(0, 5).map(t => `<span>${t}</span>`).join("")}</div>
    <div class="sidebar-footer">
      <div class="sidebar-user"><strong>${user.fullName}</strong><br/><span class="sidebar-position">${user.positionTitle || roleLabel(user.role)}</span><br/><span class="role-pill role-${user.role}">${roleLabel(user.role)}</span></div>
      <button class="sidebar-logout" onclick="logout()">Sign out</button>
    </div>
  `;
  document.body.prepend(sidebar);

  if (canSwitchWard) wireWardSwitcher();
  if (canSearch) {
    wireSidebarSearch();
    wireSidebarAlertBell();
  }
}

// Populates and wires the ward switcher. Switching reloads the current
// page so every fetch on it picks up the newly-selected ward -- simpler
// and less error-prone than trying to live-refetch every open widget.
async function wireWardSwitcher() {
  const select = document.getElementById("sidebarWardSwitcher");
  try {
    const res = await authFetch("/api/wards");
    const wards = await res.json();
    const current = getCurrentWardId();
    select.innerHTML = wards.map((w) => `<option value="${w.id}" ${w.id === current ? "selected" : ""}>${w.name}</option>`).join("");
    if (!wards.some((w) => w.id === current) && wards.length > 0) {
      setCurrentWardId(wards[0].id);
    }
  } catch (e) {
    select.innerHTML = `<option value="ward-1">Surgical Ward</option>`;
  }
  select.addEventListener("change", () => {
    setCurrentWardId(select.value);
    window.location.reload();
  });
}

// Debounced patient search (by name/MRN/bed/NIC), rendered as a
// dropdown under the sidebar search box. Available on any page, so a
// nurse/doctor can jump straight to a patient without going back to
// the ward grid first.
function wireSidebarSearch() {
  const input = document.getElementById("sidebarSearch");
  const results = document.getElementById("sidebarSearchResults");
  let debounceTimer = null;

  input.addEventListener("input", () => {
    clearTimeout(debounceTimer);
    const q = input.value.trim();
    if (q.length < 2) {
      results.classList.add("hidden");
      results.innerHTML = "";
      return;
    }
    debounceTimer = setTimeout(async () => {
      try {
        const res = await authFetch(`/api/wards/${getCurrentWardId()}/search?q=${encodeURIComponent(q)}`);
        const matches = await res.json();
        if (matches.length === 0) {
          results.innerHTML = `<div class="sidebar-search-empty">No matches</div>`;
        } else {
          results.innerHTML = matches
            .map((p) => `<a href="patient.html?id=${encodeURIComponent(p.id)}" class="sidebar-search-item">
                            <strong>${p.name}</strong><br/>
                            <span>Bed ${p.bed_number}${p.mrn ? ` &middot; ${p.mrn}` : ""}</span>
                          </a>`)
            .join("");
        }
        results.classList.remove("hidden");
      } catch (e) {
        // non-critical widget
      }
    }, 250);
  });

  document.addEventListener("click", (e) => {
    if (!input.contains(e.target) && !results.contains(e.target)) {
      results.classList.add("hidden");
    }
  });
}

// Persistent alert count badge, polled independently of whatever page
// you're on -- so a critical alert is visible even from Pharmacy or
// Admin without navigating back to the ward grid.
function wireSidebarAlertBell() {
  const bell = document.getElementById("sidebarAlertBell");
  const countEl = document.getElementById("sidebarAlertCount");

  async function refreshCount() {
    try {
      const res = await authFetch(`/api/wards/${getCurrentWardId()}/alerts`);
      const alerts = await res.json();
      if (alerts.length > 0) {
        countEl.textContent = alerts.length;
        countEl.classList.remove("hidden");
        const hasCritical = alerts.some((a) => a.severity === "critical");
        bell.classList.toggle("sidebar-bell-critical", hasCritical);
      } else {
        countEl.classList.add("hidden");
        bell.classList.remove("sidebar-bell-critical");
      }
    } catch (e) {
      // non-critical widget
    }
  }

  bell.addEventListener("click", () => {
    window.location.href = "index.html";
  });

  refreshCount();
  setInterval(refreshCount, 10000);
}

document.addEventListener("DOMContentLoaded", renderSidebar);
