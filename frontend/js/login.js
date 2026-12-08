// login.js — handles the login form submit.

// If already logged in, skip straight to the ward view.
if (getToken()) {
  window.location.href = "index.html";
}

document.getElementById("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = document.getElementById("username").value.trim();
  const password = document.getElementById("password").value;
  const errorEl = document.getElementById("loginError");
  const loader = document.getElementById("loginLoader");
  const button = document.getElementById("loginButton");
  errorEl.classList.add("hidden");
  button.disabled = true;
  button.classList.add("is-loading");

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });

    if (!res.ok) {
      errorEl.textContent = "Invalid username or password.";
      errorEl.classList.remove("hidden");
      button.disabled = false;
      button.classList.remove("is-loading");
      return;
    }

    const data = await res.json();
    setAuth(data.token, data.user);
    // The VitalX brand loader is intentionally shown only after credentials
    // have been accepted and immediately before the role-specific redirect.
    loader.classList.remove("hidden");
    document.body.classList.add("login-transitioning");
    const landing = {
      hospital_admin: "admin.html",
      pharmacist: "pharmacy.html",
      radiology: "department.html?dept=radiology",
      pathology: "department.html?dept=pathology",
      mlt: "department.html?dept=mlt",
      biomedical_engineer: "biomedical.html",
      biomedical_technician: "biomedical.html",
      doctor: "index.html",
      nurse: "index.html",
      blood_bank: "blood-bank.html",
      ot: "theatre.html",
      icu: "icu.html",
      allied_service: "services.html",
      dispatcher: "ambulance.html",
      ambulance_crew: "ambulance.html",
      receiving_nurse: "emergency.html",
      quality_officer: "workspace.html",
      privacy_officer: "workspace.html",
      records_officer: "workspace.html",
      finance_officer: "workspace.html",
      storekeeper: "workspace.html",
      housekeeping: "workspace.html",
      health_informatics: "workspace.html",
      reception: "opd.html",
    }[data.user.role] || "workspace.html";
    window.setTimeout(() => { window.location.href = landing; }, 520);
  } catch (err) {
    errorEl.textContent = "Could not reach the server. Is it running?";
    errorEl.classList.remove("hidden");
    button.disabled = false;
    button.classList.remove("is-loading");
  }
});
