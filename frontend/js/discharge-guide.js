// discharge-guide.js — patient discharge guide: draft, staff review, approval.
// Loaded by patient.html; patient.js supplies apiUrl and PATIENT_ID and calls
// renderDischargeGuide().
// The server enforces every rule; this file only presents them.

const GUIDE_LANGUAGES = { si: "Sinhala", ta: "Tamil", en: "English" };
const GUIDE_FIELD_NAMES = { follow_up_date: "date", follow_up_time: "time", follow_up_clinic: "clinic" };

const guideEsc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const guideUrl = (suffix = "") => apiUrl(`/api/patients/${encodeURIComponent(PATIENT_ID)}/guide${suffix}`);
const guideLines = (id) => document.getElementById(id).value.split("\n").map((s) => s.trim()).filter(Boolean);

async function guideRequest(suffix, body) {
  const options = body && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await authFetch(guideUrl(suffix), options || {});
  const data = await res.json().catch(() => ({}));
  if (res.ok) return data;
  // Validation errors arrive as a list; staff need the limits, not field paths.
  const message = typeof data.detail === "string" ? data.detail
    : "Check the guide text: 1 to 6 next steps, up to 10 warning signs, 300 characters per line.";
  throw Object.assign(new Error(message), { status: res.status });
}

// Pass force=true after the discharge record is saved. Otherwise an open
// review is left alone, so background refreshes cannot discard staff edits.
async function renderDischargeGuide(force = false, notice = "") {
  const area = document.getElementById("dischargeGuideArea");
  if (!area || (!force && area.querySelector("#guideText"))) return;
  let guide;
  try {
    guide = await guideRequest("");
  } catch (e) {
    area.innerHTML = e.status === 403 ? "" : `<p class="guide-note">${guideEsc(e.message)}</p>`;
    return;
  }
  const options = Object.entries(GUIDE_LANGUAGES).map(([code, name]) =>
    `<option value="${code}" ${code === guide.suggested_language ? "selected" : ""}>${name}</option>`).join("");
  const approved = guide.approved.map((g) => `
    <li><b>${GUIDE_LANGUAGES[g.language]}</b> approved by ${guideEsc(g.approved_by_name)},
      ${new Date(g.approved_at).toLocaleString()}
      ${g.current ? `<button class="bed-btn" data-print="${g.language}">Open print page</button>`
        : `<span class="guide-warn">Discharge record changed. Review and approve again.</span>`}</li>`).join("");
  area.innerHTML = `
    <div class="guide-panel">
      <h3>Patient discharge guide</h3>
      <p class="guide-note">One page for the patient, based on the saved discharge summary.
        Preferred language on record: <b>${guideEsc(guide.preferred_language || "not recorded")}</b></p>
      ${notice ? `<p class="guide-ok" role="status">${guideEsc(notice)}</p>` : ""}
      ${approved ? `<ul class="guide-approved">${approved}</ul>` : ""}
      ${guide.source.follow_up ? `
      <div class="guide-actions">
        <label for="guideLanguage">Guide language</label>
        <select id="guideLanguage" class="login-input">
          <option value="" ${guide.suggested_language ? "" : "selected"}>Choose…</option>${options}</select>
        <button id="guideGenerate" class="guide-primary">Generate patient guide</button>
        <button id="guideManual" class="bed-btn">Write manually</button>
      </div>` : `<p class="guide-warn">Save the follow-up instructions first.</p>`}
      <p id="guideStatus" class="guide-warn" role="alert"></p>
      <p id="guideWait" class="guide-note" role="status" hidden></p>
      <div id="guideReview"></div>
    </div>`;
  area.querySelectorAll("[data-print]").forEach((b) => {
    b.onclick = () => window.open(
      `patient-guide.html?patientId=${encodeURIComponent(PATIENT_ID)}&language=${b.dataset.print}`, "_blank");
  });
  if (!guide.source.follow_up) return;

  const select = document.getElementById("guideLanguage");
  const generate = document.getElementById("guideGenerate");
  const manual = document.getElementById("guideManual");
  const status = document.getElementById("guideStatus");
  const wait = document.getElementById("guideWait");
  const review = document.getElementById("guideReview");
  const chosen = () => {
    status.textContent = select.value ? "" : "Choose the guide language first.";
    return select.value;
  };
  select.onchange = () => { review.innerHTML = ""; status.textContent = ""; };
  manual.onclick = () => chosen() && showGuideReview(guide, select.value, null);
  generate.onclick = async () => {
    const language = chosen();
    if (!language) return;
    [select, generate, manual].forEach((el) => { el.disabled = true; });
    review.innerHTML = "";
    const startedAt = Date.now();
    let lastElapsed = -1;
    const updateProgress = () => {
      const elapsed = Math.floor((Date.now() - startedAt) / 1000);
      if (elapsed === lastElapsed) return;
      lastElapsed = elapsed;
      generate.textContent = `Drafting… (${elapsed}s)`;
      if (elapsed >= 20 && wait.hidden) {
        wait.textContent = "Gemini is busy. You can wait for it to finish.";
        wait.hidden = false;
      }
    };
    updateProgress();
    const timer = setInterval(updateProgress, 250);
    try {
      const result = await guideRequest("/draft", { language });
      if (result.source_revision !== guide.source_revision) {
        await renderDischargeGuide(true, "The discharge record was updated. Generate the guide again.");
        return;
      }
      showGuideReview(guide, language, result);
    } catch (e) {
      status.textContent = e.message;
      if (e.status === 503) showGuideReview(guide, language, null);
    } finally {
      clearInterval(timer);
      wait.textContent = "";
      wait.hidden = true;
      [select, generate, manual].forEach((el) => { el.disabled = false; });
      generate.textContent = "Generate patient guide";
    }
  };
}

function showGuideReview(guide, language, result) {
  const { source, missing } = guide;
  const draft = result?.draft;
  const numbers = result?.number_check;
  const fact = (label, value) =>
    `<dt>${label}</dt><dd>${value ? guideEsc(value) : `<span class="guide-warn">Missing</span>`}</dd>`;
  const missingNames = missing.map((f) => GUIDE_FIELD_NAMES[f]).join(", ");
  const review = document.getElementById("guideReview");
  review.innerHTML = `
    <div class="guide-columns">
      <section>
        <h4>Saved discharge record</h4>
        <dl>${fact("Clinic", source.follow_up_clinic)}${fact("Date", source.follow_up_date)}
          ${fact("Time", source.follow_up_time)}${fact("Follow-up", source.follow_up)}
          ${fact("Warning signs", source.warnings)}${fact("Medicines", source.medications_on_discharge)}</dl>
        <p class="guide-note">Clinic, date, time and medicines print exactly as saved here.</p>
        ${draft?.english_meaning.length ? `<h4>What the draft says in English</h4>
          <ol>${draft.english_meaning.map((s) => `<li>${guideEsc(s)}</li>`).join("")}</ol>
          <p class="guide-note">Translated back by a separate Gemini request that did not see the record.
            Not updated when you edit. A fluent reader should check the ${GUIDE_LANGUAGES[language]} text.</p>`
          : draft && language !== "en" ? `<p class="guide-warn">The English check is unavailable.
            A fluent ${GUIDE_LANGUAGES[language]} reader must check this draft.</p>` : ""}
      </section>
      <section id="guideText">
        <h4>${GUIDE_LANGUAGES[language]} guide ${draft ? "(Gemini draft)" : "(manual)"}</h4>
        <label for="guideSteps">What to do next, one per line</label>
        <textarea id="guideSteps" lang="${language}" class="login-input" rows="7"></textarea>
        <label for="guideWarnings">Return to hospital at once if, one per line</label>
        <textarea id="guideWarnings" lang="${language}" class="login-input" rows="9"></textarea>
        ${numbers?.added.length ? `<p class="guide-warn">Numbers not in the record: ${numbers.added.join(", ")}</p>` : ""}
        ${numbers?.missing.length ? `<p class="guide-warn">Numbers missing from the draft: ${numbers.missing.join(", ")}</p>` : ""}
        ${missing.length ? `<label class="guide-check"><input type="checkbox" id="guideMissing">
          Appointment ${missingNames} not recorded. Print “ask the ward staff” instead.</label>` : ""}
        <label class="guide-check"><input type="checkbox" id="guideChecked">
          I compared this guide with the discharge record.</label>
        <button id="guideApprove" class="guide-primary" disabled>Approve guide</button>
        <p id="guideApproveStatus" class="guide-warn" role="alert"></p>
      </section>
    </div>`;
  // Set as values, never as HTML.
  document.getElementById("guideSteps").value = (draft?.next_steps || []).join("\n");
  document.getElementById("guideWarnings").value = (draft?.warning_signs || []).join("\n");

  const approve = document.getElementById("guideApprove");
  const boxes = [...review.querySelectorAll(".guide-check input")];
  const refresh = () => { approve.disabled = !boxes.every((b) => b.checked); };
  boxes.forEach((b) => { b.onchange = refresh; });
  approve.onclick = async () => {
    approve.disabled = true;
    try {
      await guideRequest("/approve", {
        language,
        text: { next_steps: guideLines("guideSteps"), warning_signs: guideLines("guideWarnings") },
        source_revision: guide.source_revision,
        draft_id: result?.draft_id || null,
        acknowledge_missing: missing.length > 0,
      });
      await renderDischargeGuide(true, `${GUIDE_LANGUAGES[language]} guide approved. It can now be printed.`);
    } catch (e) {
      document.getElementById("guideApproveStatus").textContent = e.message;
      refresh();
    }
  };
}
