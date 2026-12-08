requireAuth();
async function load(){const r=await authFetch('/api/enterprise/command-centre');if(!r.ok)throw new Error('Command Centre requires Hospital Director access');const d=await r.json();
 const wards=d.wards||[];const beds=d.beds||[];const alerts=d.alerts||[];const occupied=beds.filter(b=>b.patient_id).length;const blocked=beds.filter(b=>b.status==='blocked').length;const cleaning=beds.filter(b=>b.status==='cleaning').length;
 document.getElementById('grid').innerHTML=[['Beds',`${occupied}/${beds.length}`,'ok'],['Blocked beds',blocked,'warn'],['Cleaning',cleaning,'warn'],['Active alerts',alerts.length,alerts.length?'danger':'ok']].map(x=>`<div class="cc-card"><h3>${x[0]}</h3><div class="big ${x[2]}">${x[1]}</div></div>`).join('');
 document.getElementById('alerts').innerHTML=alerts.map(a=>`<tr><td>${a.patient_id||'—'}</td><td>${a.severity||'—'}</td><td>${a.source||'—'}</td><td>${a.message||'—'}</td></tr>`).join('')||'<tr><td colspan="4">No active alerts</td></tr>';
 document.getElementById('wards').innerHTML=wards.map(w=>{const wb=beds.filter(b=>b.ward_id===w.id);const occ=wb.filter(b=>b.patient_id).length;return `<tr><td>${w.name||w.id}</td><td>${wb.length}</td><td>${occ}</td><td>${Math.max(0,wb.length-occ)}</td></tr>`}).join('')||'<tr><td colspan="4">No ward data</td></tr>';
}
load().catch(e=>document.getElementById('grid').innerHTML=`<div class="cc-card danger">${e.message}</div>`);setInterval(()=>load().catch(()=>{}),30000);
