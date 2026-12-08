// consultant.js — a specialist doctor's referral queue: pending
// referrals to their specialty, and their own accepted/in-progress cases.

function renderUserBadge() {
  const user = getStoredUser();
  if (!user) return;
  const el = document.getElementById("userBadge");
  const specialtyTag = user.specialty ? ` &middot; ${specialtyLabel(user.specialty)}` : "";
  el.innerHTML = `${user.fullName}${specialtyTag} <span class="role-pill role-${user.role}">${roleLabel(user.role)}</span>`;

  const heading = document.getElementById("pendingHeading");
  if (heading && user.specialty) {
    heading.textContent = `Pending Referrals to ${specialtyLabel(user.specialty)}`;
  }
}

async function loadPending() {
  const res = await authFetch(`/api/wards/${getCurrentWardId()}/referrals/pending`);
  const referrals = await res.json();
  renderPending(referrals);
}

function renderPending(referrals) {
  const list = document.getElementById("pendingList");
  if (referrals.length === 0) {
    list.innerHTML = `<div class="no-alerts">No pending referrals to your specialty.</div>`;
    return;
  }
  list.innerHTML = referrals
    .map(
      (r) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${r.patient_name} (Bed ${r.bed_number})</span>
          <span class="order-status-ordered">PENDING</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem; margin-bottom:8px;">
          ${r.reason || "(no reason given)"}
        </div>
        <div style="font-family:var(--font-mono); font-size:0.72rem; color:var(--text-faint); margin-bottom:8px;">
          Referred by ${r.referred_by_name} &middot; ${fmtTimeSimple(r.created_at)}
        </div>
        <button data-referral-id="${r.id}" class="bed-btn bed-btn-primary">Accept Case</button>
      </div>
    `
    )
    .join("");

  list.querySelectorAll("[data-referral-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await authFetch(`/api/referrals/${btn.dataset.referralId}/accept`, { method: "POST" });
      loadPending();
      loadAccepted();
    });
  });
}

async function loadAccepted() {
  const res = await authFetch("/api/doctors/me/referrals");
  const referrals = await res.json();
  renderAccepted(referrals);
}

function renderAccepted(referrals) {
  const list = document.getElementById("acceptedList");
  if (referrals.length === 0) {
    list.innerHTML = `<div class="no-alerts">No accepted cases awaiting completion.</div>`;
    return;
  }
  list.innerHTML = referrals
    .map(
      (r) => `
      <div class="order-card">
        <div class="order-card-header">
          <span>${r.patient_name} (Bed ${r.bed_number})</span>
          <span class="order-status-in_progress">ACCEPTED</span>
        </div>
        <div style="font-family:var(--font-mono); font-size:0.8rem; margin-bottom:8px;">
          ${r.reason || "(no reason given)"}
        </div>
        <div style="display:flex; gap:8px;">
          <input type="text" id="notes-${r.id}" placeholder="Consultant notes / findings" class="login-input" style="flex:1;" />
          <button data-complete-id="${r.id}" class="bed-btn bed-btn-primary">Complete</button>
        </div>
      </div>
    `
    )
    .join("");

  list.querySelectorAll("[data-complete-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const referralId = btn.dataset.completeId;
      const notes = document.getElementById(`notes-${referralId}`).value.trim();
      if (!notes) { alert("Enter consultant notes before completing."); return; }
      await authFetch(`/api/referrals/${referralId}/complete`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ consultant_notes: notes }),
      });
      loadAccepted();
    });
  });
}

function fmtTimeSimple(iso) {
  return new Date(iso).toLocaleString();
}

if (requireAuth()) {
  const user = getStoredUser();
  if (user?.role !== "doctor") {
    document.body.innerHTML = "<p style='padding:24px'>Doctor access required. <a href='index.html'>Back to ward</a></p>";
  } else if (!user.specialty) {
    document.body.innerHTML = "<p style='padding:24px'>Your account has no specialty set -- ask a hospital admin to add one. <a href='index.html'>Back to ward</a></p>";
  } else {
    renderUserBadge();
    loadPending();
    loadAccepted();
    setInterval(loadPending, 5000);
  }
}
