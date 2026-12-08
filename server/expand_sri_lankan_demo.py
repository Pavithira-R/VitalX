import sqlite3, uuid, random, datetime, os
DB='ward_monitor.db'
random.seed(20260811)
conn=sqlite3.connect(DB)
conn.row_factory=sqlite3.Row
cur=conn.cursor()
now=datetime.datetime(2026,8,11,20,0,0)

def uid(): return str(uuid.uuid4())
def iso(dt): return dt.strftime('%Y-%m-%dT%H:%M:%S')
def dstr(dt): return dt.strftime('%Y-%m-%d')

def insert_ignore(table, cols, vals):
    cur.execute(f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in vals)})", vals)

# Expanded Sri Lankan government hospital ward structure
ward_defs = [
('ward-04','Paediatric Ward','paediatric'),('ward-05','NICU','nicu'),('ward-06','ICU','icu'),('ward-07','Emergency Treatment Unit','emergency'),
('ward-08','Orthopaedic Ward','orthopaedic'),('ward-09','Cardiology Ward','cardiology'),('ward-10','Neurology Ward','neurology'),('ward-11','Oncology Ward','oncology'),
('ward-12','Renal Ward','renal'),('ward-13','Psychiatric Ward','psychiatry'),('ward-14','ENT & Ophthalmology Ward','ent_ophthalmology'),('ward-15','Isolation Ward','isolation'),
('ward-16','Rehabilitation Ward','rehabilitation'),('ward-17','Female Medical Ward','medical'),('ward-18','Male Medical Ward','medical'),('ward-19','Female Surgical Ward','surgical'),
('ward-20','Male Surgical Ward','surgical'),('ward-21','High Dependency Unit','hdu'),('ward-22','Stroke Unit','stroke'),('ward-23','Burns Unit','burns'),
('ward-24','Infectious Diseases Ward','infectious'),('ward-25','Geriatric Ward','geriatric'),('ward-26','General Surgery Ward','surgical'),('ward-27','Urology Ward','urology'),
('ward-28','Neurosurgery Ward','neurosurgery'),('ward-29','Obstetric Ward','obstetric'),('ward-30','Postnatal Ward','postnatal'),('ward-31','Day Procedure Unit','day_procedure'),
('ward-32','Palliative Care Ward','palliative'),('ward-33','Coronary Care Unit','ccu'),
]
for wid,name,wtype in ward_defs:
    insert_ignore('wards',['id','name','ward_type','institution_type','created_at'],[wid,name,wtype,'base_hospital',iso(now)])

# Add beds to every expanded ward; 12 beds each, with isolation-capable beds where appropriate.
for wid,name,wtype in ward_defs:
    existing={r['bed_number'] for r in cur.execute('select bed_number from beds where ward_id=?',(wid,))}
    for i in range(1,13):
        bn=f'{i:02d}';
        if bn in existing: continue
        insert_ignore('beds',['id','ward_id','bed_number','room_number','status','current_patient_id','isolation_capable','updated_at','bed_type'],
                      [uid(),wid,bn,f'{wid[-2:]}-{((i-1)//2)+1:02d}','vacant',None,1 if (wtype in ('isolation','infectious') and i<=6) else 0,iso(now),'icu' if wtype in ('icu','ccu','hdu','nicu') else 'general'])

# Sri Lankan staff names and ward-specific nurse/demo users.
first_m=['Kasun','Dilan','Chamod','Nuwan','Tharindu','Isuru','Lahiru','Ravindu','Sahan','Malith','Praveen','Supun','Chathura','Pasindu','Dinuka','Gayan','Akila','Roshan']
first_f=['Sanduni','Nimali','Tharushi','Hiruni','Sachini','Dilani','Chathurika','Ishara','Madushika','Piumi','Hansika','Shashika','Udari','Nethmi','Ayesha','Sewwandi','Manori','Kavindi']
last=['Perera','Fernando','Silva','Jayasinghe','Bandara','Wijesinghe','Gunawardena','Ranatunga','Senanayake','Rajapaksa','Dissanayake','Herath','Ekanayake','Karunaratne','Wickramasinghe','Abeysekera','Samarasinghe','Weerasinghe']
# reuse an existing password hash for demo ward accounts
nurse_hash=cur.execute("select password_hash from users where username='nurse1'").fetchone()['password_hash']
for idx,(wid,name,wtype) in enumerate(ward_defs, start=4):
    username=f'ward{idx}nurse'
    if cur.execute('select 1 from users where username=?',(username,)).fetchone(): continue
    fn=(first_f[(idx-4)%len(first_f)] if idx%2==0 else first_m[(idx-4)%len(first_m)])
    ln=last[(idx-4)%len(last)]
    full=f'Nursing Officer {fn} {ln}'
    uidv=uid()
    cur.execute('insert into users(id,username,password_hash,full_name,role,ward_id,specialty,account_status,mfa_enabled,employee_number,position_title,department,professional_registration,qualification,phone) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (uidv,username,nurse_hash,full,'nurse',wid,'Ward Nursing','active',0,f'EMP-W{idx:03d}','Nursing Officer','Nursing Division',f'SLNC-{idx:05d}','Diploma in Nursing',f'077{idx:06d}'))
    cur.execute('insert into user_roles(user_id,role,primary_role) values(?,?,1)',(uidv,'nurse'))
    insert_ignore('staff_profiles',['user_id','employee_number','position_title','department','unit','professional_registration','qualification','phone','active','joined_date','created_at'],
                  [uidv,f'EMP-W{idx:03d}','Nursing Officer','Nursing Division',name,f'SLNC-{idx:05d}','Diploma in Nursing',f'077{idx:06d}',1,'2023-01-10',iso(now)])

# Doctors/specialists assigned across new wards.
doc_specs=[
('Dr. Harsha Wijeratne','Consultant Paediatrician','Paediatrics'),('Dr. Thilini Perera','Consultant Neonatologist','Neonatology'),('Dr. Ruwan Jayawardena','Consultant Intensivist','Critical Care'),
('Dr. Suresh Fernando','Emergency Consultant','Emergency Medicine'),('Dr. Mahesh Bandara','Consultant Orthopaedic Surgeon','Orthopaedics'),('Dr. Nadeesha Silva','Consultant Cardiologist','Cardiology'),
('Dr. Amila Senanayake','Consultant Neurologist','Neurology'),('Dr. Chathura Herath','Consultant Oncologist','Oncology'),('Dr. Ramesh Gunasekara','Consultant Nephrologist','Nephrology'),
('Dr. Fathima Nazeer','Consultant Psychiatrist','Psychiatry'),('Dr. Dineth Ekanayake','Consultant ENT Surgeon','ENT'),('Dr. Shalini Fernando','Consultant Ophthalmologist','Ophthalmology'),
('Dr. Anura Karunaratne','Consultant Infectious Disease Physician','Infectious Diseases'),('Dr. Malini Rajapaksa','Consultant Geriatrician','Geriatrics'),('Dr. Pradeep Weerasinghe','Consultant Urologist','Urology'),
('Dr. Kaveesha Dissanayake','Consultant Neurosurgeon','Neurosurgery'),('Dr. Shyamala Wickramasinghe','Consultant Obstetrician','Obstetrics'),('Dr. Menaka Abeysekera','Consultant Palliative Medicine','Palliative Care')]
for i,(name,pos,spec) in enumerate(doc_specs, start=1):
    username=f'spec{i:02d}'
    if cur.execute('select 1 from users where username=?',(username,)).fetchone(): continue
    u=uid(); wid=ward_defs[(i-1)%len(ward_defs)][0]
    cur.execute('insert into users(id,username,password_hash,full_name,role,ward_id,specialty,account_status,mfa_enabled,employee_number,position_title,department,professional_registration,qualification,phone) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
      (u,username,nurse_hash,name,'doctor',wid,spec,'active',1,f'MED-{i:04d}',pos,spec,f'SLMC-{90000+i}','MBBS, MD',f'071{300000+i:06d}'))
    cur.execute('insert into user_roles(user_id,role,primary_role) values(?,?,1)',(u,'doctor'))
    insert_ignore('staff_profiles',['user_id','employee_number','position_title','department','unit','professional_registration','qualification','phone','active','joined_date','created_at'],
      [u,f'MED-{i:04d}',pos,spec,'Clinical Services',f'SLMC-{90000+i}','MBBS, MD',f'071{300000+i:06d}',1,'2021-06-01',iso(now)])

# Patient generation with comprehensive demographics and linked clinical records.
conditions = [
('Community acquired pneumonia','J18.9','Pneumonia'),('Acute coronary syndrome','I24.9','Cardiology'),('Type 2 diabetes mellitus with hyperglycaemia','E11.65','Diabetes'),
('Essential hypertension','I10','Hypertension'),('Ischaemic stroke','I63.9','Stroke'),('Chronic kidney disease stage 4','N18.4','Renal'),('Acute appendicitis','K35.80','Surgery'),
('Fracture of neck of femur','S72.00','Orthopaedics'),('Bronchial asthma exacerbation','J45.901','Respiratory'),('Cellulitis of lower limb','L03.116','Infection'),
('Major depressive disorder','F32.9','Psychiatry'),('Breast carcinoma','C50.9','Oncology'),('Benign prostatic hyperplasia','N40.0','Urology'),('Severe pre-eclampsia','O14.9','Obstetrics'),
('Preterm newborn','P07.3','NICU'),('Acute gastroenteritis','A09','Paediatrics'),('Burn injury','T30.0','Burns'),('Chronic obstructive pulmonary disease exacerbation','J44.1','Respiratory'),
('Upper gastrointestinal bleeding','K92.2','Medicine'),('Sepsis due to urinary tract infection','A41.9','Infectious Diseases')]
meds=[r['generic_name'] for r in cur.execute('select generic_name from medicines order by generic_name').fetchall()]
if not meds: meds=['Paracetamol','Amoxicillin','Ceftriaxone','Metformin','Amlodipine','Omeprazole','Salbutamol','Insulin regular']
ward_beds={w[0]:[r['id'] for r in cur.execute("select id from beds where ward_id=? order by bed_number",(w[0],))] for w in ward_defs}
# add 240 patients: 8 per expanded ward
patients=[]
for wi,(wid,wname,wtype) in enumerate(ward_defs):
    for j in range(8):
        n=wi*8+j+1
        gender='female' if n%2==0 else 'male'
        fn=(first_f[(n+wi)%len(first_f)] if gender=='female' else first_m[(n+wi)%len(first_m)])
        ln=last[(n*3+wi)%len(last)]
        # middle name is common Sri Lankan family/initial style
        mn=['Kumari','Pradeep','Chandana','Madhavi','Lakshan','Dilrukshi'][n%6]
        age=1+(n*7+wi*3)%84
        birth=now.date()-datetime.timedelta(days=age*365+((n*13)%330))
        adm=now-datetime.timedelta(days=(n%18))
        cond,icd,service=conditions[(n+wi)%len(conditions)]
        acuity=['low','medium','high'][n%3]
        isolation=1 if wtype in ('isolation','infectious') or 'sepsis' in cond.lower() else 0
        pid=uid(); mrn=f'BHT-{2026:04d}-{n:05d}'
        bedid=ward_beds[wid][j]
        bed=cur.execute('select bed_number from beds where id=?',(bedid,)).fetchone()['bed_number']
        phone=f'07{(10+n)%10}{1000000+n:07d}'[:10]
        ec=f'077{200000+n:07d}'[:10]
        allergies=['No known drug allergies','Penicillin','NSAIDs','Sulphur drugs'][n%4]
        meds_at=', '.join(random.sample(meds,min(2,len(meds))))
        precond=['None','Hypertension','Type 2 diabetes mellitus','Asthma','Chronic kidney disease'][n%5]
        surgeries=['None','Appendicectomy','Cataract surgery','Caesarean section','ORIF of fracture'][n%5]
        employment=['Employed','Self-employed','Student','Retired','Unemployed'][n%5]
        consent_at=iso(adm+datetime.timedelta(hours=2))
        # attending doctor from existing/new doctors
        doc=cur.execute("select id,full_name from users where role='doctor' order by username limit 1 offset ?",((n+wi)%20,)).fetchone()
        nurse=cur.execute("select id,full_name from users where role='nurse' and ward_id=? order by username limit 1",(wid,)).fetchone()
        patient_data = {
            "id":pid,"name":f"{fn} {mn} {ln}","bed_number":bed,"ward_id":wid,"surgery_type":None,"is_real":0,"admission_date":iso(adm),"discharged_at":None,
            "acuity_level":acuity,"isolation_required":isolation,"age":age,"gender":gender,"blood_group":["O+","A+","B+","AB+","O-"][n%5],
            "allergies":allergies,"current_medications_at_admission":meds_at,"pre_existing_conditions":precond,
            "emergency_contact_name":f"{first_f[(n+5)%len(first_f)]} {last[(n+7)%len(last)]}","emergency_contact_phone":ec,"emergency_contact_relationship":"Spouse" if age>20 else "Parent",
            "admission_type":["emergency","elective","transfer","clinic"][n%4],"chief_complaint":cond,"first_name":fn,"middle_name":mn,"last_name":ln,"preferred_name":fn,
            "nic":f"199{n%10}{(n*7)%100:02d}{(n*11)%100:02d}V","dob":dstr(birth),"legal_sex":gender,"gender_identity":gender,"phone":phone,
            "email":f"patient{n}@demo.gov.lk","marital_status":["Single","Married","Widowed"][n%3],
            "address":f'{10+(n%20)} {"Temple Road" if n%2 else "Station Road"}, Colombo {1+(n%15)}',"preferred_language":"Sinhala" if n%3==0 else ("Tamil" if n%3==1 else "English"),
            "interpreter_needed":0,"employment_status":employment,"employer_info":"Sri Lankan resident","ec_phone_secondary":ec,"ec_phone_work":ec,"ec_address":None,
            "referring_physician":"GP Referral","attending_physician_id":doc["id"] if doc else None,"attending_physician_name":doc["full_name"] if doc else "Medical Officer",
            "advance_directive":None,"past_surgeries":surgeries,"diagnosis":cond,"discharge_summary":None,"consent_to_treat":1,"privacy_acknowledged":1,"financial_agreement":1,
            "signatory_name":f"{fn} {mn} {ln}","signatory_relationship":"self","consent_signed_at":consent_at,"fall_risk_level":"high" if n%7==0 else "low",
            "pressure_ulcer_risk_level":"medium" if n%5==0 else "low","icd_code":icd,"gravida":None,"para":None,"edd":None,"gestation_weeks":None,
            "discharge_handover_method":None,"discharge_handover_notes":None,"discharge_disposition":None,"death_referred_for_inquest":0,"mrn":mrn,
            "assigned_nurse_id":nurse["id"] if nurse else None,"assigned_nurse_name":nurse["full_name"] if nurse else None
        }
        cols=list(patient_data.keys())
        cur.execute(f"insert into patients ({','.join(cols)}) values ({','.join('?' for _ in cols)})", [patient_data[c] for c in cols])
        patients.append((pid,wid,bed,bedid,cond,icd,doc,nurse,adm,age,gender))
        # link bed occupancy: every 4th patient remains vacant/discharged later; others occupied
        if n%4!=0:
            cur.execute("update beds set status='occupied',current_patient_id=?,updated_at=? where id=?",(pid,iso(now),bedid))
        # ADT admission event
        cur.execute('insert into adt_events(id,patient_id,event_type,from_bed_id,to_bed_id,performed_by_name,notes,timestamp,transfer_reason) values(?,?,?,?,?,?,?,?,?)',
          (uid(),pid,'admission',None,bedid,'Medical Records Demo','Initial admission to ward',iso(adm),None))
        # vitals 2 points
        for k in range(2):
            ts=adm+datetime.timedelta(hours=4+k*12)
            hr=68+(n*3+k*2)%52; spo=94+(n+k)%6; rr=14+(n%8); temp=36.4+((n+k)%8)/10; sbp=105+(n*5+k)%55
            news=0 if spo>=96 and temp<38 else 2
            cur.execute('insert into vitals(id,patient_id,timestamp,heart_rate,heart_rate_source,spo2,spo2_source,resp_rate,resp_rate_source,temperature,temperature_source,systolic_bp,systolic_bp_source,news2_score,news2_risk,ml_risk_score,trend_direction) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (uid(),pid,iso(ts),hr,'bedside',spo,'pulse-ox',rr,'manual',round(temp,1),'thermometer',sbp,'NIBP',news,'low' if news<3 else 'medium',round(min(.95,news/10+.08),2),'stable' if k==0 else 'improving'))
        # clinical notes
        cur.execute('insert into clinical_notes(id,patient_id,author_id,author_name,author_role,note_type,subjective,objective,assessment,plan,content,created_at) values(?,?,?,?,?,?,?,?,?,?,?,?)',
          (uid(),pid,doc['id'] if doc else 'demo-doctor',doc['full_name'] if doc else 'Medical Officer','doctor','admission',f'Patient reports {cond.lower()} symptoms.',f'Vitals monitored; bed {bed}.',f'{cond} ({icd}).',f'Continue ward management under {service}; review investigations and response to treatment.',f'Admission assessment for {cond}.',iso(adm+datetime.timedelta(hours=3))))
        # treatments: 3 each
        for tt,desc,out in [('Medication','Symptomatic and condition-specific medication commenced','Tolerated'),('Nursing care','Regular observations, hydration assessment and nursing care','Stable'),('Clinical review',f'Specialist/medical review for {service}','Plan continued')]:
            cur.execute('insert into treatment_records(id,patient_id,treatment_date,treatment_type,description,performed_by,outcome,notes) values(?,?,?,?,?,?,?,?)',
              (uid(),pid,dstr(adm),tt,desc,doc['full_name'] if doc else 'Medical Officer',out,'Demo linked treatment record'))
        # medication orders 2
        for mi,m in enumerate(random.sample(meds,min(2,len(meds)))):
            route='oral' if mi==0 else 'IV'; dose='500 mg' if mi==0 else '1 g'; freq='8 hourly' if mi==0 else '12 hourly'
            moid=uid()
            cur.execute('insert into medication_orders(id,patient_id,medicine_name,dosage,route,frequency,status,ordered_by_id,ordered_by_name,pharmacist_notes,created_at,scheduled_times,priority) values(?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (moid,pid,m,dose,route,freq,'administered',doc['id'] if doc else 'demo-doctor',doc['full_name'] if doc else 'Medical Officer','Verified for demo patient',iso(adm+datetime.timedelta(hours=2)), '06:00,14:00,22:00','routine'))
            cur.execute('insert into medication_administrations(id,medication_order_id,patient_id,scheduled_time,status,administered_by,administered_at,notes) values(?,?,?,?,?,?,?,?)',
              (uid(),moid,pid,iso(adm+datetime.timedelta(hours=6+mi)),'given',nurse['full_name'] if nurse else 'Nursing Officer',iso(adm+datetime.timedelta(hours=6+mi)),'No adverse reaction documented'))
        # laboratory order/result
        test=cur.execute('select * from lab_tests order by id limit 1 offset ?',((n+wi)%10,)).fetchone()
        if test:
            oid=uid(); result='Normal' if n%3 else 'Raised';
            cur.execute('insert into orders(id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,result_entered_by,created_at,completed_at,remarks,sample_type,specimen_id,collection_status,collected_by,collected_at,result_value,result_unit,abnormal_flag) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
             (oid,pid,'laboratory',test['test_name'],'routine','completed',doc['id'] if doc else 'demo-doctor',doc['full_name'] if doc else 'Medical Officer',result,'MLT Demo',iso(adm+datetime.timedelta(hours=4)),iso(adm+datetime.timedelta(hours=7)),'Linked demo laboratory result',test['specimen'],'SP-'+str(n), 'collected','MLT Demo',iso(adm+datetime.timedelta(hours=4)),round(4.0+(n%10)/3,2),'units','H' if n%3==0 else 'N'))
        # radiology every other patient
        if n%2==0:
            rt=cur.execute('select * from radiology_tests order by id limit 1 offset ?',((n+wi)%7,)).fetchone()
            if rt:
                oid=uid();
                cur.execute('insert into orders(id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,result_entered_by,created_at,completed_at,remarks,modality,body_region,findings,impression,performed_by,performed_at,contrast_required) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                 (oid,pid,'radiology',rt['test_name'],'routine','completed',doc['id'] if doc else 'demo-doctor',doc['full_name'] if doc else 'Medical Officer','Report available','Dr. Radiology','2026-08-11T10:00:00','2026-08-11T12:00:00','Demo radiology report',rt['modality'],service,'No acute abnormality in demo study.','No urgent finding.','Radiographer Demo','2026-08-11T11:30:00',rt['contrast_required']))
        # discharge 1 in 4 patients, with full summary
        if n%4==0:
            discharge=adm+datetime.timedelta(days=min(5, max(1,n%7+1)))
            cur.execute('update patients set discharged_at=?,discharge_summary=?,discharge_disposition=?,discharge_handover_method=?,discharge_handover_notes=? where id=?',
              (iso(discharge),f'{cond}. Patient improved with ward treatment and is fit for discharge.','home','verbal + written','Follow-up instructions explained to patient/family.',pid))
            cur.execute('update beds set status="vacant",current_patient_id=NULL,updated_at=? where id=?',(iso(discharge),bedid))
            cur.execute('insert into discharge_summaries(id,patient_id,discharge_diagnosis,hospital_course,treatments_given,procedures_done,investigations,medications_on_discharge,condition_on_discharge,follow_up,warnings,disposition,prepared_by,prepared_at) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (uid(),pid,cond,f'Admitted to {wname} with {cond}. Monitored clinically with documented improvement.','Medication therapy; nursing observations; specialist review.','None documented for this demo encounter.','Laboratory evaluation; clinical monitoring.','Continue prescribed medicines as directed.', 'Stable, ambulatory/appropriate for home as documented.','Clinic follow-up in 1–2 weeks.','Return for fever, worsening pain, breathlessness, bleeding or other deterioration.','Home','Dr. Demo Medical Officer',iso(discharge)))
            cur.execute('insert into adt_events(id,patient_id,event_type,from_bed_id,to_bed_id,performed_by_name,notes,timestamp,transfer_reason) values(?,?,?,?,?,?,?,?,?)',
              (uid(),pid,'discharge',bedid,None,'Medical Records Demo','Discharged home with printed discharge summary',iso(discharge),None))

conn.commit()
print('Expanded wards:',cur.execute('select count(*) from wards').fetchone()[0])
print('Beds:',cur.execute('select count(*) from beds').fetchone()[0])
print('Patients:',cur.execute('select count(*) from patients').fetchone()[0])
print('Treatments:',cur.execute('select count(*) from treatment_records').fetchone()[0])
print('Vitals:',cur.execute('select count(*) from vitals').fetchone()[0])
print('Medication orders:',cur.execute('select count(*) from medication_orders').fetchone()[0])
print('Medication administrations:',cur.execute('select count(*) from medication_administrations').fetchone()[0])
print('Clinical notes:',cur.execute('select count(*) from clinical_notes').fetchone()[0])
print('Orders:',cur.execute('select count(*) from orders').fetchone()[0])
print('Discharge summaries:',cur.execute('select count(*) from discharge_summaries').fetchone()[0])
print('Users:',cur.execute('select count(*) from users').fetchone()[0])
conn.close()
