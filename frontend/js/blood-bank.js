const wardId=getCurrentWardId();
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));}
async function loadSummary(){
 const [s,u,r]=await Promise.all([authFetch("/api/blood-bank/summary"),authFetch(`/api/blood-bank/units?status_filter=available`),authFetch(`/api/wards/${wardId}/blood-requests`)]);
 const sum=await s.json(), units=await u.json(), req=await r.json();
 const total=units.length;
 document.getElementById("summary").innerHTML=[
  ["Available Units",total],["Expiring ≤7 days",sum.expiring_7_days||0],
  ["Pending Requests",req.filter(x=>["pending","approved","reserved"].includes(x.status)).length],
  ["Urgent/Critical",req.filter(x=>["urgent","critical"].includes(x.urgency)&&!["completed","cancelled"].includes(x.status)).length]
 ].map(x=>`<div class="card"><div class="muted">${x[0]}</div><div class="metric">${x[1]}</div></div>`).join("");
 document.getElementById("requests").innerHTML=req.length?`<table class="table"><thead><tr><th>Request</th><th>Patient</th><th>Component</th><th>Group</th><th>Units</th><th>Urgency</th><th>Status</th><th>Action</th></tr></thead><tbody>${req.map(x=>`<tr><td>${esc(x.request_number)}</td><td>${esc(x.patient_name)}<br><span class="muted">${esc(x.bed_number)}</span></td><td>${esc(x.component)}</td><td>${esc(x.blood_group||"Unknown")}</td><td>${x.units_requested}</td><td><span class="badge ${x.urgency==='critical'?'critical':x.urgency==='urgent'?'urgent':''}">${esc(x.urgency)}</span></td><td>${esc(x.status)}</td><td>${x.status==='pending'?`<button class="bed-btn" onclick="approveReq('${x.id}')">Approve</button>`:""}</td></tr>`).join("")}</tbody></table>`:"<p class='muted'>No blood requests.</p>";
 document.getElementById("inventory").innerHTML=`<table class="table"><thead><tr><th>Unit</th><th>Component</th><th>Group</th><th>Expiry</th><th>Status</th><th>Location</th></tr></thead><tbody>${units.map(x=>`<tr><td>${esc(x.donation_number)}<br><small>${esc(x.id)}</small></td><td>${esc(x.component)}</td><td>${esc(x.blood_group)}</td><td>${esc(x.expiry_date)}</td><td><span class="badge ${x.status==='available'?'ok':''}">${esc(x.status)}</span></td><td>${esc(x.storage_location)}</td></tr>`).join("")}</tbody></table>`;
}
async function approveReq(id){await authFetch(`/api/blood-bank/requests/${id}/status`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({status:"approved"})});loadSummary();}
document.getElementById("addUnit").onclick=async()=>{const b={donation_number:donation.value,component:component.value,blood_group:group.value,collection_date:collection.value,expiry_date:expiry.value,storage_location:location.value};const r=await authFetch("/api/blood-bank/units",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)});document.getElementById("stockMsg").textContent=r.ok?"Unit registered.":"Unable to register unit.";loadSummary();};
document.getElementById("crossmatch").onclick=async()=>{const r=await authFetch(`/api/blood-bank/requests/${requestId.value}/crossmatch`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({unit_id:unitId.value,result:crossResult.value})});alert(r.ok?"Crossmatch recorded.":await r.text());loadSummary();};
document.getElementById("issue").onclick=async()=>{const r=await authFetch(`/api/blood-bank/requests/${requestId.value}/issue`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({unit_id:unitId.value})});alert(r.ok?"Blood unit issued.":await r.text());loadSummary();};
loadSummary();
