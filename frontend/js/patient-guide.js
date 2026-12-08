// patient-guide.js — A4 print view of an approved patient guide.
// The server returns data only for an approved, up-to-date guide.
// All record content is inserted as text, never as HTML.

// Fixed labels. Sinhala and Tamil wording must be checked by fluent readers
// before patient use.
const LABELS = {
  en: {
    weekdays: ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
    title: "Your guide for going home", visit: "Your next clinic visit",
    clinic: "Clinic", date: "Date", time: "Time", ask: "Ask the ward staff before you leave",
    steps: "What to do next", danger: "Come back to the hospital at once if you have",
    medicines: "Your medicines", approved: "Checked by", demo: "Demonstration with synthetic data. Not for patient care.",
  },
  si: {
    weekdays: ["ඉරිදා", "සඳුදා", "අඟහරුවාදා", "බදාදා", "බ්‍රහස්පතින්දා", "සිකුරාදා", "සෙනසුරාදා"],
    title: "නිවසට යාමේදී ඔබට උපදෙස්", visit: "ඔබේ ඊළඟ සායන දිනය",
    clinic: "සායනය", date: "දිනය", time: "වේලාව", ask: "පිටව යාමට පෙර වාට්ටුවේ කාර්ය මණ්ඩලයෙන් විමසන්න",
    steps: "ඔබ ඊළඟට කළ යුතු දේ", danger: "මෙම ලක්ෂණ ඇත්නම් වහාම රෝහලට එන්න",
    medicines: "ඔබේ බෙහෙත්", approved: "පරීක්ෂා කළේ", demo: "ආදර්ශනයක් පමණි. සැබෑ රෝගී තොරතුරු නොවේ.",
  },
  ta: {
    weekdays: ["ஞாயிறு", "திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி"],
    title: "வீடு திரும்புவதற்கான உங்கள் வழிகாட்டி", visit: "உங்கள் அடுத்த கிளினிக் வருகை",
    clinic: "கிளினிக்", date: "திகதி", time: "நேரம்", ask: "வெளியேறும் முன் வார்டு ஊழியர்களிடம் கேளுங்கள்",
    steps: "அடுத்து நீங்கள் செய்ய வேண்டியவை", danger: "இந்த அறிகுறிகள் இருந்தால் உடனடியாக மருத்துவமனைக்கு வாருங்கள்",
    medicines: "உங்கள் மருந்துகள்", approved: "சரிபார்த்தவர்", demo: "செயல்விளக்கம் மட்டுமே. உண்மையான நோயாளர் தகவல் அல்ல.",
  },
};

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function block(title, className, ...children) {
  const section = el("section", undefined, className);
  section.append(el("h2", title), ...children);
  return section;
}

function list(tag, items) {
  const node = el(tag);
  node.append(...items.map((item) => el("li", item)));
  return node;
}

function renderGuide(guide) {
  const t = LABELS[guide.language];
  const { source, text } = guide;
  document.documentElement.lang = guide.language;
  document.title = `VitalX patient guide (${guide.language})`;

  // Appointment values are shown as saved; only the weekday is computed.
  // Weekday names are listed above because browsers may lack Sinhala ones.
  const weekday = source.follow_up_date
    && t.weekdays[new Date(`${source.follow_up_date}T00:00:00Z`).getUTCDay()];
  const visit = el("dl");
  [[t.clinic, source.follow_up_clinic],
    [t.date, source.follow_up_date && `${source.follow_up_date} (${weekday})`],
    [t.time, source.follow_up_time]].forEach(([label, value]) => visit.append(el("dt", label), el("dd", value || t.ask)));

  const header = el("header");
  const heading = el("div");
  heading.append(el("h1", t.title), el("p", guide.patient_name));
  header.append(heading, el("p", "VitalX Government Hospital"));

  const parts = [header, block(t.visit, "visit", visit), block(t.steps, "", list("ol", text.next_steps))];
  if (text.warning_signs.length) parts.push(block(t.danger, "danger", list("ul", text.warning_signs)));
  if (source.medications_on_discharge) {
    parts.push(block(t.medicines, "", el("p", source.medications_on_discharge, "medicines")));
  }
  const footer = el("footer");
  footer.append(el("div", `${t.approved}: ${guide.approved_by}, ${guide.approved_at.slice(0, 10)}`), el("div", t.demo));
  document.getElementById("sheet").replaceChildren(...parts, footer);
}

(async () => {
  if (!requireAuth()) return;
  const params = new URLSearchParams(location.search);
  const sheet = document.getElementById("sheet");
  try {
    const res = await authFetch(`/api/patients/${encodeURIComponent(params.get("patientId"))}/guide/print?language=${encodeURIComponent(params.get("language"))}`);
    const data = await res.json();
    if (!res.ok) {
      sheet.textContent = typeof data.detail === "string" ? data.detail : "This guide cannot be opened.";
      return;
    }
    renderGuide(data);
    await document.fonts.ready;
    const button = document.getElementById("print");
    button.disabled = false;
    button.onclick = () => window.print();
  } catch (e) {
    sheet.textContent = "This guide could not be loaded.";
  }
})();
