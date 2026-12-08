function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

const DEPARTMENTS = [
  ["general_medicine", "General Medicine"], ["cardiology", "Cardiology"],
  ["neurology", "Neurology"], ["nephrology", "Nephrology"],
  ["general_surgery", "General Surgery"], ["orthopedics", "Orthopedics"],
  ["pulmonology", "Pulmonology"], ["gastroenterology", "Gastroenterology"]
];

function wardUrl(path) { return `/api/wards/${getCurrentWardId()}${path}`; }
function renderUserBadge() {
  const u=getStoredUser(); if(!u)return;
  document.getElementById("userBadge").innerHTML=`${esc(u.fullName)} <span class="role-pill role-${u.role}">${roleLabel(u.role)}</span>`;
}

function setupTabs() {
  const u=getStoredUser(), bar=document.getElementById("tabBar");
  const tabs=[];
  if(u.role==="reception") tabs.push(["register","Register Patient"]);
  if(u.role==="doctor") tabs.push(["doctor","Doctor Dashboard"]);
  if(["reception","doctor","nurse","hospital_admin"].includes(u.role)) tabs.push(["search","Search Records"],["daily","Daily Register"]);
  if(u.role==="hospital_admin") tabs.push(["quarterly","Quarterly Return"]);
  bar.innerHTML=tabs.map(([id,label],i)=>`<button class="tab-button${i===0?" active":""}" data-tab="${id}">${label}</button>`).join("");
  document.querySelectorAll(".tab-panel").forEach(p=>p.classList.remove("active"));
  if(tabs[0]) document.querySelector(`[data-tab-panel="${tabs[0][0]}"]`).classList.add("active");
  bar.querySelectorAll(".tab-button").forEach(btn=>btn.addEventListener("click",()=>{
    bar.querySelectorAll(".tab-button").forEach(x=>x.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(x=>x.classList.remove("active"));
    btn.classList.add("active"); document.querySelector(`[data-tab-panel="${btn.dataset.tab}"]`).classList.add("active");
    if(btn.dataset.tab==="daily") loadDailyRegister();
  }));
}

function renderRegisterForm() {
  const area=document.getElementById("opdRegisterArea");
  if(getStoredUser()?.role!=="reception") { area.innerHTML=`<div class="no-alerts">Only the Reception role can create an OPD register entry.</div>`; return; }
  area.innerHTML=`
    <div class="opd-card">
      <div class="opd-grid">
        <input id="opdName" class="login-input" placeholder="Patient full name *" required>
        <input id="opdNic" class="login-input" placeholder="NIC / ID">
        <input id="opdDob" class="login-input" type="date" title="Date of birth">
        <select id="opdGender" class="login-input"><option value="">Gender</option><option>Male</option><option>Female</option><option>Other</option></select>
        <input id="opdPhone" class="login-input" placeholder="Contact number">
        <input id="opdAddress" class="login-input" placeholder="Address">
        <select id="opdDepartment" class="login-input">${DEPARTMENTS.map(d=>`<option value="${d[0]}">${d[1]}</option>`).join("")}</select>
        <select id="opdVisitType" class="login-input"><option value="first_visit">First Visit</option><option value="subsequent_visit">Subsequent Visit</option></select>
        <label class="opd-wide" style="display:flex;gap:8px;align-items:center;font-family:var(--font-mono);font-size:.8rem;"><input id="opdFever" type="checkbox"> Fever / priority case</label>
        <textarea id="opdComplaint" class="login-input opd-wide" placeholder="Chief complaint *" style="min-height:90px;"></textarea>
      </div>
      <div class="opd-actions"><button id="opdRegisterBtn" class="bed-btn bed-btn-primary">Register & Generate Reference</button></div>
      <div id="opdTicketResult"></div>
    </div>`;
  document.getElementById("opdRegisterBtn").onclick=registerPatient;
}

async function registerPatient(){
  const name=document.getElementById("opdName").value.trim(), complaint=document.getElementById("opdComplaint").value.trim();
  if(!name||!complaint){alert("Patient name and chief complaint are required.");return;}
  const payload={patient_name:name, patient_age:null, patient_gender:document.getElementById("opdGender").value||null,
    dob:document.getElementById("opdDob").value||null, nic:document.getElementById("opdNic").value.trim()||null,
    phone:document.getElementById("opdPhone").value.trim()||null, address:document.getElementById("opdAddress").value.trim()||null,
    department:document.getElementById("opdDepartment").value, visit_type:document.getElementById("opdVisitType").value,
    is_fever_case:document.getElementById("opdFever").checked, chief_complaint:complaint};
  const res=await authFetch(wardUrl("/opd/register"),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  if(!res.ok){const e=await res.json().catch(()=>({}));alert(e.detail||"Could not register patient.");return;}
  const r=await res.json();
  const sms=`OPD reference: ${r.ref_no}. Please keep this number and present it at the doctor consultation.`;
  document.getElementById("opdTicketResult").innerHTML=`<div id="printToken" class="ref-token"><div style="font-family:var(--font-mono);font-size:.75rem;">OPD PATIENT TOKEN</div><div class="ref-display">${esc(r.ref_no)}</div><div style="margin-top:8px;">Please present this reference number to the doctor.</div><div style="font-family:var(--font-mono);font-size:.78rem;margin-top:8px;">${new Date(r.registered_at).toLocaleString()}</div><div class="opd-actions"><button class="bed-btn" onclick="window.print()">Print Token</button><button class="bed-btn" onclick='navigator.clipboard.writeText(${JSON.stringify(sms)});alert("SMS text copied")'>Copy SMS Text</button></div></div>`;
  ["opdName","opdNic","opdDob","opdPhone","opdAddress","opdComplaint"].forEach(id=>document.getElementById(id).value="");
}

async function searchByReference(){
  const ref=document.getElementById("refSearch").value.trim(); if(!ref)return;
  const res=await authFetch(`/api/opd/reference/${encodeURIComponent(ref)}`); const el=document.getElementById("opdPatientResult");
  if(!res.ok){el.innerHTML=`<div class="no-alerts">Patient not found or not assigned to your department.</div>`;return;}
  const v=await res.json(); renderDoctorPatient(v,el);
}

function renderDoctorPatient(v,el){
  const p=v.patient||{};
  const c=v.consultation||{};
  const u=getStoredUser();
  el.innerHTML=`
    <div class="opd-card">
      <div class="order-card-header"><span class="ref-display" style="font-size:1.2rem;">${esc(v.ref_no)}</span><span class="order-status-in_progress">${esc(v.status||"waiting")}</span></div>
      <div class="patient-detail-grid">
        ${[["Name",p.name||v.patient_name],["NIC / ID",p.nic||v.nic],["DOB",p.dob||v.dob],["Contact",p.contact||v.phone],["Department",v.department],["Registered",new Date(v.registered_at).toLocaleString()],["Complaint",v.chief_complaint],["Registered By",v.registered_by]].map(x=>`<div class="data-box"><div class="label">${esc(x[0])}</div><div class="value">${esc(x[1]||"—")}</div></div>`).join("")}
      </div>
      <h3>Visit History</h3>
      <table class="history-table"><thead><tr><th>Reference</th><th>Date</th><th>Department</th><th>Diagnosis</th><th>Status</th></tr></thead><tbody>${(v.visit_history||[]).map(h=>`<tr><td>${esc(h.ref_no)}</td><td>${new Date(h.registered_at).toLocaleString()}</td><td>${esc(h.department)}</td><td>${esc(h.diagnosis||"—")}</td><td>${esc(h.status||"—")}</td></tr>`).join("")||`<tr><td colspan="5">No previous visits.</td></tr>`}</tbody></table>
      <h3 style="margin-top:22px;">Doctor Consultation</h3>
      <div class="opd-grid">
        <input id="dx" class="login-input" placeholder="Diagnosis" value="${esc(c.diagnosis||v.diagnosis||"")}">
        <textarea id="rx" class="login-input" placeholder="Prescription / medicines">${esc(c.prescription||v.prescription||"")}</textarea>
        <div class="opd-wide" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;"><input id="vbp" class="login-input" placeholder="BP (e.g. 120/80)"><input id="vhr" class="login-input" placeholder="Heart rate"><input id="vspo2" class="login-input" placeholder="SpO2 %"><input id="vtemp" class="login-input" placeholder="Temperature °C"></div><textarea id="notes" class="login-input opd-wide" placeholder="Clinical notes / findings">${esc(c.notes||"")}</textarea>
        <input id="referral" class="login-input" placeholder="Referral (if required)" value="${esc(c.referral||v.referral||"")}">
        <select id="decision" class="login-input"><option value="">Disposition</option><option value="discharged">Discharge Home</option><option value="admitted">Admit</option><option value="referred">Refer / Transfer</option></select>
      </div>
      <div class="opd-actions"><button id="saveConsult" class="bed-btn bed-btn-primary">Save Consultation</button><button id="openMonitor" class="bed-btn">Live Patient Monitor</button><button id="openTransfer" class="bed-btn">Create Ambulance Transfer</button></div>
    </div>`;
  document.getElementById("saveConsult").onclick=async()=>{
    const vitals={bp:document.getElementById("vbp").value.trim()||null,heart_rate:document.getElementById("vhr").value.trim()||null,spo2:document.getElementById("vspo2").value.trim()||null,temperature:document.getElementById("vtemp").value.trim()||null}; const payload={diagnosis:document.getElementById("dx").value.trim()||null,prescription:document.getElementById("rx").value.trim()||null,notes:document.getElementById("notes").value.trim()||null,referral:document.getElementById("referral").value.trim()||null,admission_decision:document.getElementById("decision").value||null,vitals};
    const rr=await authFetch(`/api/opd/reference/${encodeURIComponent(v.ref_no)}/consultation`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    if(!rr.ok){const e=await rr.json().catch(()=>({}));alert(e.detail||"Could not save consultation");return;} alert("Consultation saved against "+v.ref_no); searchByReference();
  };
  document.getElementById("openMonitor").onclick=()=>{window.location.href=`monitoring.html?ref=${encodeURIComponent(v.ref_no)}`;};
  document.getElementById("openTransfer").onclick=()=>{localStorage.setItem("transfer_ref_no",v.ref_no);window.location.href="ambulance.html";};
}

async function searchRecords(){
  const q=document.getElementById("recordSearch").value.trim(),nic=document.getElementById("nicSearch").value.trim(),date=document.getElementById("dateSearch").value;
  const params=new URLSearchParams(); if(q)params.set("query",q);if(nic)params.set("nic",nic);if(date)params.set("date",date);
  const res=await authFetch(wardUrl(`/opd/search?${params}`));const el=document.getElementById("recordSearchResults"); if(!res.ok){el.innerHTML=`<div class="no-alerts">Search failed.</div>`;return;}
  const rows=await res.json(); el.innerHTML=rows.length?`<table class="history-table"><thead><tr><th>Reference</th><th>Patient</th><th>NIC</th><th>Department</th><th>Date</th><th>Status</th></tr></thead><tbody>${rows.map(r=>`<tr><td><a href="#" data-ref="${esc(r.ref_no)}">${esc(r.ref_no)}</a></td><td>${esc(r.patient_name)}</td><td>${esc(r.nic||"—")}</td><td>${esc(r.department)}</td><td>${new Date(r.registered_at).toLocaleString()}</td><td>${esc(r.status||"—")}</td></tr>`).join("")}</tbody></table>`:`<div class="no-alerts">No OPD records found.</div>`;
  el.querySelectorAll("[data-ref]").forEach(a=>a.onclick=e=>{e.preventDefault();document.getElementById("refSearch").value=a.dataset.ref;document.querySelector('[data-tab="doctor"]')?.click();searchByReference();});
}

async function loadDailyRegister(){
  const [rr,sr]=await Promise.all([authFetch(wardUrl("/opd/register-view")),authFetch(wardUrl("/opd/daily-summary"))]);
  if(rr.ok){const rows=await rr.json();document.getElementById("opdRegisterBody").innerHTML=rows.length?rows.map(v=>`<tr><td>${esc(v.ref_no)}</td><td>${esc(v.patient_name)}</td><td>${esc(v.department)}</td><td>${esc(v.chief_complaint||"—")}</td><td>${esc(v.status||"—")}</td><td>${new Date(v.registered_at).toLocaleString()}</td></tr>`).join(""):`<tr><td colspan="6">No visits today.</td></tr>`;}
  if(sr.ok){const s=await sr.json();document.getElementById("opdSummaryGrid").innerHTML=[["Total Visits",s.total_visits],["First Visits",s.first_visits],["Subsequent",s.subsequent_visits],["Fever Cases",s.fever_cases],["Discharged",s.discharged],["Admitted",s.admitted],["Referred",s.referred],["Waiting",s.still_waiting]].map(([l,v])=>`<div class="summary-tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");}
}

async function loadQuarterly(){const y=document.getElementById("quarterYear").value,q=document.getElementById("quarterNum").value;const r=await authFetch(wardUrl(`/opd/quarterly-return?year=${y}&quarter=${q}`));if(!r.ok)return;const d=await r.json();document.getElementById("quarterlyReturnGrid").innerHTML=[["Total Visits",d.total_visits],["First Visits",d.first_visits],["Subsequent",d.subsequent_visits],["Fever Cases",d.fever_cases],["Discharged",d.discharged],["Admitted",d.admitted],["Referred",d.referred]].map(([l,v])=>`<div class="summary-tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");}

if(requireAuth()){
  renderUserBadge(); setupTabs(); renderRegisterForm();
  document.getElementById("refSearchBtn")?.addEventListener("click",searchByReference);
  document.getElementById("refSearch")?.addEventListener("keydown",e=>{if(e.key==="Enter")searchByReference();});
  document.getElementById("recordSearchBtn")?.addEventListener("click",searchRecords);
  const y=document.getElementById("quarterYear");if(y){const now=new Date().getFullYear();y.innerHTML=[now,now-1].map(v=>`<option>${v}</option>`).join("");document.getElementById("quarterNum").value=Math.ceil((new Date().getMonth()+1)/3);document.getElementById("loadQuarterBtn").onclick=loadQuarterly;}
}
