"""VitalX full clinical demonstration dataset.

Creates a deterministic set of demo patients and linked clinical records so
an evaluator can exercise discharge printing, operating theatre and ICU flows.
All records are explicitly marked as DEMO data. Idempotent.
"""
import uuid
from datetime import datetime, timedelta, timezone
import database as db

WARD = "ward-1"
NOW = datetime.now(timezone.utc)

PATIENTS = {
    "VX-DEMO-DISCHARGE-001": {
        "name": "Kavindu Perera", "age": 46, "gender": "male", "blood_group": "O+",
        "bed": "D-01", "chief": "Acute calculous cholecystitis", "diagnosis": "Acute calculous cholecystitis; status post laparoscopic cholecystectomy",
        "allergies": "No known drug allergies", "conditions": "Hypertension", "admission_type": "elective",
        "admitted": NOW - timedelta(days=5), "discharged": NOW - timedelta(days=1),
    },
    "VX-DEMO-OT-001": {
        "name": "Sachini Fernando", "age": 39, "gender": "female", "blood_group": "A+",
        "bed": "S-02", "chief": "Symptomatic uterine fibroids", "diagnosis": "Symptomatic uterine fibroids",
        "allergies": "Penicillin (rash)", "conditions": "Iron deficiency anaemia", "admission_type": "elective",
        "admitted": NOW - timedelta(days=1), "discharged": None,
    },
    "VX-DEMO-ICU-001": {
        "name": "Dinesh Jayawardena", "age": 67, "gender": "male", "blood_group": "B+",
        "bed": "ICU-01", "chief": "Severe community-acquired pneumonia with respiratory failure", "diagnosis": "Severe community-acquired pneumonia; acute hypoxaemic respiratory failure",
        "allergies": "No known drug allergies", "conditions": "Type 2 Diabetes; Hypertension", "admission_type": "emergency",
        "admitted": NOW - timedelta(hours=28), "discharged": None,
    },
    "VX-DEMO-ICU-002": {
        "name": "Malini Rathnayake", "age": 58, "gender": "female", "blood_group": "O-",
        "bed": "ICU-02", "chief": "Septic shock requiring vasopressor support", "diagnosis": "Sepsis due to pyelonephritis; resolved shock",
        "allergies": "Sulfa drugs (hives)", "conditions": "Chronic kidney disease stage 2", "admission_type": "urgent",
        "admitted": NOW - timedelta(days=4), "discharged": NOW - timedelta(days=2),
    },
}


def ensure_patient(pid, x):
    if db.get_patient(pid):
        return
    with db.get_db() as conn:
        conn.execute("""INSERT INTO patients
          (id,name,bed_number,ward_id,surgery_type,is_real,admission_date,discharged_at,
           acuity_level,isolation_required,age,gender,blood_group,allergies,current_medications_at_admission,
           pre_existing_conditions,admission_type,chief_complaint,diagnosis,discharge_summary,
           first_name,last_name,preferred_name,nic,phone,address,preferred_language,
           attending_physician_name,consent_to_treat,privacy_acknowledged,financial_agreement,signatory_name)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (pid,x["name"],x["bed"],WARD,"DEMO",0,x["admitted"].isoformat(),x["discharged"].isoformat() if x["discharged"] else None,
           "high" if "ICU" in x["bed"] else "medium",0,x["age"],x["gender"],x["blood_group"],x["allergies"],
           "",x["conditions"],x["admission_type"],x["chief"],x["diagnosis"],"",
           x["name"].split()[0],x["name"].split()[-1],x["name"].split()[0],f"DEMO-NIC-{pid[-4:]}","0770000000", "VitalX Demo Address, Sri Lanka", "English",
           "Dr. Ravi Perera",1,1,1,"Demo Next of Kin"))
        conn.execute("INSERT INTO adt_events (id,patient_id,event_type,performed_by_name,notes,timestamp) VALUES (?,?,?,?,?,?)",
                     (str(uuid.uuid4()),pid,"admit","VitalX Demo Admission Desk","Demo admission record",x["admitted"].isoformat()))
        if x["discharged"]:
            conn.execute("INSERT INTO adt_events (id,patient_id,event_type,performed_by_name,notes,timestamp) VALUES (?,?,?,?,?,?)",
                         (str(uuid.uuid4()),pid,"discharge","Dr. Ravi Perera","Demo discharge record",x["discharged"].isoformat()))


def add_demo_clinical(pid, discharged=False):
    # Avoid duplicate clinical records on subsequent starts.
    if db.get_patient_notes(pid):
        return
    doctor = db.get_user_by_username("doctor1")
    nurse = db.get_user_by_username("nurse1")
    doctor_id, doctor_name = doctor["id"], doctor["full_name"]
    nurse_id, nurse_name = nurse["id"], nurse["full_name"]
    base = NOW - timedelta(days=2)
    db.create_clinical_note(pid, doctor_id, doctor_name, "doctor", "progress",
        "Patient reviewed. Pain controlled. Vitals stable. Continue treatment plan and multidisciplinary care.")
    db.create_clinical_note(pid, nurse_id, nurse_name, "nurse", "nursing",
        "Nursing assessment completed. Falls precautions reviewed. Oral intake adequate. Patient education provided.")
    db.add_treatment(pid, "Supportive care", "IV fluids, analgesia and routine postoperative monitoring", nurse_name, "Improved", "DEMO record", base.isoformat())
    db.add_treatment(pid, "Clinical review", "Consultant ward round and medication reconciliation", doctor_name, "Stable", "DEMO record", (base+timedelta(hours=8)).isoformat())
    # Orders and medication history
    for name, result in [
        ("Complete Blood Count", "WBC 8.7 x10^9/L; Hb 12.9 g/dL; platelets 251 x10^9/L — satisfactory."),
        ("Basic Metabolic Panel", "Na 138 mmol/L; K 4.1 mmol/L; creatinine 0.9 mg/dL — stable."),
        ("Liver Function Test", "ALT 31 U/L; AST 27 U/L; bilirubin 0.7 mg/dL — within expected range."),
    ]:
        oid=str(uuid.uuid4())
        with db.get_db() as conn:
            conn.execute("""INSERT INTO orders (id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,remarks,created_at,completed_at)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
              (oid,pid,"lab",name,"routine","completed",doctor_id,doctor_name,result,"DEMO result",(base+timedelta(hours=1)).isoformat(),(base+timedelta(hours=4)).isoformat()))
    with db.get_db() as conn:
        conn.execute("""INSERT INTO orders (id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,remarks,modality,body_region,created_at,completed_at)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (str(uuid.uuid4()),pid,"radiology","Chest X-ray","routine","completed",doctor_id,doctor_name,
           "No focal consolidation. Cardiomediastinal silhouette within normal limits.","DEMO radiology result","X-ray","Chest",base.isoformat(),(base+timedelta(hours=3)).isoformat()))
    # Additional enterprise discharge-package demo data: pathology, ECG, imaging,
    # reconciliation, referral and patient-education evidence.
    extra_orders = [
        ("lab", "Coagulation Profile", "PT 12.1 sec; INR 1.0; aPTT 30 sec — acceptable for procedure.", "routine"),
        ("lab", "C-Reactive Protein", "CRP 18 mg/L — improving trend.", "routine"),
        ("radiology", "Ultrasound Abdomen", "Post-operative appearances satisfactory; no collection or biliary dilatation.", "routine"),
        ("radiology", "12-lead ECG", "Sinus rhythm; no acute ST-T changes.", "routine"),
    ]
    for typ, name, result, priority in extra_orders:
        with db.get_db() as conn:
            conn.execute("""INSERT INTO orders (id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,remarks,modality,body_region,created_at,completed_at)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (str(uuid.uuid4()),pid,typ,name,priority,"completed",doctor_id,doctor_name,result,"DEMO enterprise discharge result",
               "Ultrasound" if "Ultrasound" in name else ("ECG" if "ECG" in name else None),
               "Abdomen" if "Abdomen" in name else "Heart",
               (base+timedelta(hours=5)).isoformat(),(base+timedelta(hours=7)).isoformat()))
    if not db.get_patient_referrals(pid):
        db.create_referral(pid, "Surgery", "Post-operative wound review and histopathology follow-up", doctor_id, doctor_name)
    db.create_clinical_note(pid, doctor_id, doctor_name, "doctor", "discharge",
        "Discharge criteria reviewed: haemodynamically stable, tolerating oral intake, mobilising independently, pain controlled. Medication reconciliation and return precautions discussed.")
    db.create_clinical_note(pid, nurse_id, nurse_name, "nurse", "education",
        "Patient and next of kin educated regarding wound care, medicines, diet, activity, follow-up and emergency warning signs. Understanding confirmed.")
    for med in [("Paracetamol","1 g","oral","q6h"),("Omeprazole","20 mg","oral","once daily"),("Enoxaparin","40 mg","subcutaneous","once daily"),("Amlodipine","5 mg","oral","once daily")]:
        mid=str(uuid.uuid4())
        with db.get_db() as conn:
            conn.execute("""INSERT INTO medication_orders
              (id,patient_id,medicine_name,dosage,route,frequency,status,ordered_by_id,ordered_by_name,pharmacist_notes,dispensed_by,dispensed_at,administered_by,administered_at,created_at)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (mid,pid,*med,"administered",doctor_id,doctor_name,"DEMO verified","Pharmacist Dilani Rathnayake",
               (base+timedelta(hours=2)).isoformat(),nurse_name,(base+timedelta(hours=3)).isoformat(),base.isoformat()))
    db.insert_vitals(pid,{"heart_rate":78,"heart_rate_source":"simulated","spo2":97,"spo2_source":"simulated","resp_rate":16,"resp_rate_source":"simulated","temperature":36.8,"temperature_source":"simulated","systolic_bp":126,"systolic_bp_source":"simulated","news2_score":0,"news2_risk":"low","ml_risk_score":0.08,"ml_using_real_model":False})


def seed_demo_beds():
    desired=[("S-02","OT-ROOM-02","VX-DEMO-OT-001",False),("ICU-01","ICU-01","VX-DEMO-ICU-001",True),("ICU-02","ICU-02","VX-DEMO-ICU-002",True),("D-01","DISCH-01",None,False)]
    for bed_number,room,patient_id,iso in desired:
        beds=db.get_ward_beds(WARD)
        bed=next((b for b in beds if b.get("bed_number")==bed_number),None)
        if not bed:
            db.create_bed(str(uuid.uuid4()),WARD,bed_number,room_number=room,isolation_capable=iso)
            bed=next((b for b in db.get_ward_beds(WARD) if b.get("bed_number")==bed_number),None)
        if bed and patient_id:
            with db.get_db() as conn:
                conn.execute("UPDATE beds SET status='occupied',current_patient_id=?,updated_at=? WHERE id=?",(patient_id,NOW.isoformat(),bed["id"]))

def seed_theatre():
    with db.get_db() as conn:
        if conn.execute("SELECT 1 FROM theatre_cases WHERE patient_id IN ('VX-DEMO-DISCHARGE-001','VX-DEMO-OT-001') LIMIT 1").fetchone(): return
    cases = [
        ("VX-DEMO-DISCHARGE-001","Laparoscopic cholecystectomy",NOW-timedelta(days=2),"OT-1","urgent","Consultant Surgeon — Demo","Anaesthetist — Demo","Completed laparoscopic cholecystectomy; minimal blood loss; specimen sent to histopathology.","General anaesthesia; uncomplicated airway; stable haemodynamics.","Recovered in PACU; Aldrete criteria met; transferred to surgical ward."),
        ("VX-DEMO-OT-001","Total abdominal hysterectomy with bilateral salpingectomy",NOW+timedelta(days=1),"OT-2","routine","Consultant Gynaecologist — Demo","Anaesthetist — Demo",None,"Pre-anaesthetic assessment complete; planned general anaesthesia.",None),
    ]
    for pid,proc,dt,room,priority,surgeon,anaes,op,an,rec in cases:
        c=db.create_theatre_case(pid,WARD,"DEMO",dt.date().isoformat(),"Dr. Ravi Perera",room,priority,surgeon,anaes)
        db.update_theatre_case(c["id"],"completed" if op else "scheduled",op,rec,an)
        with db.get_db() as conn:
            conn.execute("UPDATE theatre_cases SET procedure_name=? WHERE id=?",(proc,c["id"]))


def seed_icu():
    with db.get_db() as conn:
        if not conn.execute("SELECT 1 FROM icu_admissions WHERE admission_number LIKE 'ICU-DEMO-%' LIMIT 1").fetchone():
            active=db.create_icu_admission("VX-DEMO-ICU-001",WARD,"ICU-01","Severe community-acquired pneumonia with acute hypoxaemic respiratory failure","critical","Dr. Ravi Perera")
            with conn:
                conn.execute("UPDATE icu_admissions SET admission_number='ICU-DEMO-001' WHERE id=?",(active["id"],))
            old=db.create_icu_admission("VX-DEMO-ICU-002",WARD,"ICU-02","Septic shock requiring vasopressor support","high","Dr. Ravi Perera")
            with conn:
                conn.execute("UPDATE icu_admissions SET admission_number='ICU-DEMO-002',status='discharged',discharged_at=?,discharge_notes=? WHERE id=?",
                             ((NOW-timedelta(days=2)).isoformat(),"Improved after antimicrobial therapy and haemodynamic support; transferred to medical ward.",old["id"]))
        # A completed short ICU/PACU-level admission for the discharge-demo
        # patient makes the printable summary exercise both OT and critical-care history.
        if not conn.execute("SELECT 1 FROM icu_admissions WHERE admission_number='ICU-DEMO-003'").fetchone():
            postop=db.create_icu_admission("VX-DEMO-DISCHARGE-001",WARD,"ICU-03","Post-operative high-dependency monitoring after laparoscopic cholecystectomy","high","Dr. Ravi Perera")
            conn.execute("UPDATE icu_admissions SET admission_number='ICU-DEMO-003',status='discharged',discharged_at=?,discharge_notes=? WHERE id=?",
                         ((NOW-timedelta(days=3)).isoformat(),"Observed overnight in critical-care recovery; no complications; transferred to surgical ward.",postop["id"]))
        # Add detailed ICU clinical markers as notes/treatments.
    if not db.get_patient_notes("VX-DEMO-ICU-001"):
        doctor=db.get_user_by_username("doctor1"); nurse=db.get_user_by_username("icu1")
        db.create_clinical_note("VX-DEMO-ICU-001",doctor["id"],doctor["full_name"],"doctor","icu_daily",
            "ICU day 2. GCS 14/15. HFNC 40 L/min at FiO2 0.45. MAP maintained >65 mmHg. Fluid balance +420 mL. Continue antibiotics and respiratory support.")
        db.create_clinical_note("VX-DEMO-ICU-001",nurse["id"],nurse["full_name"],"icu","icu_nursing",
            "Hourly observations recorded. Central line and urinary catheter sites clean. Pressure injury prevention bundle active. Sedation not required.")
        for typ,desc in [
            ("Ventilator/respiratory support","HFNC 40 L/min, FiO2 45%; target SpO2 92–96%."),
            ("Line management","Right internal jugular central venous catheter checked; dressing clean and intact."),
            ("Fluid balance","24-hour intake 2,450 mL; output 2,030 mL; net +420 mL."),
            ("Critical care review","SOFA-style bedside assessment completed; continue ICU monitoring."),
        ]:
            db.add_treatment("VX-DEMO-ICU-001",typ,desc,doctor["full_name"],"Ongoing","DEMO ICU record",NOW.isoformat())
        for hr,spo2,rr,temp,bp in [(82,94,24,37.8,112),(80,95,22,37.5,116),(78,96,20,37.2,120)]:
            db.insert_vitals("VX-DEMO-ICU-001",{"heart_rate":hr,"heart_rate_source":"simulated","spo2":spo2,"spo2_source":"simulated","resp_rate":rr,"resp_rate_source":"simulated","temperature":temp,"temperature_source":"simulated","systolic_bp":bp,"systolic_bp_source":"simulated","news2_score":5,"news2_risk":"medium","ml_risk_score":0.58,"ml_using_real_model":False})


def seed_discharge():
    pid="VX-DEMO-DISCHARGE-001"
    if not db.get_discharge_summary(pid):
        db.save_discharge_summary(pid,{
            "discharge_diagnosis":"Acute calculous cholecystitis — status post uncomplicated laparoscopic cholecystectomy",
            "hospital_course":"Admitted with right upper quadrant pain, fever and ultrasound evidence of acute calculous cholecystitis. Received IV fluids, analgesia and peri-operative antibiotics. Underwent laparoscopic cholecystectomy under general anaesthesia. Post-operative recovery was uncomplicated; tolerating diet, mobilising independently and pain controlled on oral medication.",
            "treatments_given":"IV fluids; analgesia; antiemetic as required; peri-operative antimicrobial prophylaxis; VTE prophylaxis; wound care and mobilisation.",
            "procedures_done":"Laparoscopic cholecystectomy (OT-DEMO-001); specimen sent for histopathology; PACU recovery.",
            "investigations":"CBC: WBC 8.7, Hb 12.9, platelets 251. BMP: Na 138, K 4.1, creatinine 0.9. LFT: ALT 31, AST 27, bilirubin 0.7. Chest X-ray: no acute abnormality.",
            "medications_on_discharge":"Paracetamol 1 g orally every 6 hours as needed for pain; Omeprazole 20 mg orally once daily for 7 days. Continue usual antihypertensive medicines.",
            "condition_on_discharge":"Afebrile, haemodynamically stable, pain controlled, tolerating oral diet, wounds clean and dry.",
            "follow_up":"Surgical clinic in 7–10 days for wound review and histopathology result. Primary-care follow-up for hypertension.",
            "warnings":"Return immediately for fever, worsening abdominal pain, persistent vomiting, jaundice, wound redness/discharge, chest pain, breathing difficulty or collapse.",
            "disposition":"home",
            "prepared_by":"Dr. Ravi Perera",
        })


def main():
    db.init_db()
    # The enterprise catalogue is already seeded by server startup; keep the
    # call here too so the standalone script is safe to run by itself.
    db.seed_reference_data(); db.seed_his_master_data(); db.seed_enterprise_catalog()
    for pid,x in PATIENTS.items(): ensure_patient(pid,x)
    seed_demo_beds()
    add_demo_clinical("VX-DEMO-DISCHARGE-001",True)
    add_demo_clinical("VX-DEMO-OT-001",False)
    add_demo_clinical("VX-DEMO-ICU-001",False)
    add_demo_clinical("VX-DEMO-ICU-002",True)
    seed_theatre(); seed_icu(); seed_discharge()
    print("[vitalx-demo] Full clinical demo data ready: discharge, OT and ICU")

if __name__ == "__main__": main()
