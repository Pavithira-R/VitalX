"""Final deterministic synthetic-data expansion for the VitalX public-hospital demo.

Adds enough interconnected synthetic records to exceed the requested demonstration
scale without altering real-patient records. Safe to rerun: records are keyed by
VX-BULK-* identifiers and are only created when absent.
"""
from datetime import datetime, timedelta, timezone
import sqlite3, uuid, os

BASE = os.path.dirname(__file__)
DB = os.path.join(BASE, "ward_monitor.db")
WARDS = [
    ("medical-ward-01", "Medical Ward 01"), ("medical-ward-02", "Medical Ward 02"),
    ("surgical-ward-01", "Surgical Ward 01"), ("surgical-ward-02", "Surgical Ward 02"),
    ("orthopaedic", "Orthopaedic Ward"), ("paediatric", "Paediatric Ward"),
    ("gyn", "Gynaecology Ward"), ("maternity", "Maternity Ward"), ("icu", "ICU"),
    ("hdu", "HDU"), ("nicu", "NICU"), ("etu", "ETU"), ("isolation", "Isolation Ward"),
    ("ent-eye", "ENT/Eye Ward"),
]
NAMES = [
    "Amaya Perera", "Nethmi Fernando", "Sahan Jayasinghe", "Tharindu Silva", "Ishara Wickramasinghe",
    "Kasun Bandara", "Dinithi Gunasekara", "Ravindu Senanayake", "Sachini Herath", "Chathura Dias",
    "Hiruni Samarasinghe", "Pasindu Rathnayake", "Malsha Weerasinghe", "Dulanjan de Silva", "Piumi Karunaratne",
]
DIAG = [
    ("Community acquired pneumonia", "J18.9"), ("Type 2 diabetes mellitus", "E11.9"),
    ("Essential hypertension", "I10"), ("Acute gastroenteritis", "K52.9"),
    ("Iron deficiency anaemia", "D50.9"), ("Acute appendicitis", "K35.8"),
    ("Closed fracture of lower limb", "S82.90"), ("Urinary tract infection", "N39.0"),
    ("Asthma exacerbation", "J45.901"), ("Post-operative observation", "Z48.89"),
]
BLOOD = ["O+", "A+", "B+", "AB+", "O-", "A-", "B-"]


def now(): return datetime.now(timezone.utc)

def main():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    created = 0
    # Use existing ward IDs where present; never require a particular master-data seed.
    ward_rows = {r[0]: r[0] for r in c.execute("SELECT id FROM wards")}
    usable = [wid for wid, _ in WARDS if wid in ward_rows]
    if not usable:
        usable = [r[0] for r in c.execute("SELECT id FROM wards LIMIT 14")]
    doctors = [r for r in c.execute("SELECT id,full_name FROM users WHERE role IN ('doctor','consultant','surgeon','icu_doctor') LIMIT 20")]
    nurses = [r for r in c.execute("SELECT id,full_name FROM users WHERE role IN ('nurse','staff_nurse','icu_nurse','nurse_in_charge') LIMIT 20")]
    if not doctors: doctors=[{"id":"demo-doctor","full_name":"Dr. Demo Clinician"}]
    if not nurses: nurses=[{"id":"demo-nurse","full_name":"Demo Nursing Officer"}]
    total = c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    target = 560
    for i in range(max(0, target-total)):
        pid = f"VX-BULK-{i+1:04d}"
        if c.execute("SELECT 1 FROM patients WHERE id=?", (pid,)).fetchone(): continue
        name = NAMES[i % len(NAMES)] + f" {i//len(NAMES)+1}"
        age = 1 + (i * 7) % 87
        gender = "female" if i % 2 else "male"
        dx, icd = DIAG[i % len(DIAG)]
        admitted = now() - timedelta(days=2 + (i % 120))
        discharged = admitted + timedelta(days=1 + (i % 8))
        ward = usable[i % len(usable)] if usable else None
        doc = doctors[i % len(doctors)]
        nurse = nurses[i % len(nurses)]
        mrn = f"VXMRN{202600000+i:07d}"
        nic = f"DEMO-NIC-{i+1:06d}"
        dob = (now() - timedelta(days=age*365)).date().isoformat()
        c.execute("""INSERT INTO patients
        (id,name,bed_number,ward_id,surgery_type,is_real,admission_date,discharged_at,acuity_level,
         isolation_required,age,gender,blood_group,allergies,current_medications_at_admission,
         pre_existing_conditions,emergency_contact_name,emergency_contact_phone,emergency_contact_relationship,
         admission_type,chief_complaint,first_name,last_name,preferred_name,nic,dob,legal_sex,phone,address,
         preferred_language,attending_physician_id,attending_physician_name,diagnosis,discharge_summary,
         consent_to_treat,privacy_acknowledged,signatory_name,signatory_relationship,consent_signed_at,
         fall_risk_level,pressure_ulcer_risk_level,icd_code,mrn,assigned_nurse_id,assigned_nurse_name,
         discharge_handover_method,discharge_disposition)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pid,name,"OPD",ward,"DEMO",0,admitted.isoformat(),discharged.isoformat(),"medium",0,age,gender,BLOOD[i%len(BLOOD)],
         "No known drug allergies","", "None documented", f"Demo NOK {i+1}", f"077{i%10000000:07d}", "Next of kin",
         "routine","Synthetic clinical presentation",name.split()[0],name.split()[1],name.split()[0],nic,dob,gender,
         f"071{i%10000000:07d}","Synthetic address, Sri Lanka","English",doc[0],doc[1],dx,
         f"Synthetic demo discharge: treated for {dx}; condition improved; follow-up arranged.",1,1,"Demo Next of Kin","next_of_kin",admitted.isoformat(),
         "low" if i%3 else "medium","low",icd,mrn,nurse[0],nurse[1],"routine","home"))
        created += 1
        # ADT history makes the patient clinically traceable.
        c.execute("INSERT INTO adt_events (id,patient_id,event_type,performed_by_name,notes,timestamp) VALUES (?,?,?,?,?,?)",
                  (str(uuid.uuid4()),pid,"admit",doc[1],"Synthetic demonstration admission",admitted.isoformat()))
        c.execute("INSERT INTO adt_events (id,patient_id,event_type,performed_by_name,notes,timestamp) VALUES (?,?,?,?,?,?)",
                  (str(uuid.uuid4()),pid,"discharge",doc[1],"Synthetic demonstration discharge",discharged.isoformat()))
        c.execute("""INSERT INTO clinical_notes (id,patient_id,author_id,author_name,author_role,note_type,subjective,objective,assessment,plan,content,created_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (str(uuid.uuid4()),pid,doc[0],doc[1],"doctor","progress",
                     "Synthetic patient reports improvement.",f"Age {age}; diagnosis {dx}.",dx,"Continue treatment and arrange follow-up.",f"Demo note for {dx}.",admitted.isoformat()))
        c.execute("""INSERT INTO discharge_summaries (id,patient_id,discharge_diagnosis,hospital_course,treatments_given,procedures_done,investigations,medications_on_discharge,condition_on_discharge,follow_up,warnings,disposition,prepared_by,prepared_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (str(uuid.uuid4()),pid,dx,
                     f"Managed as an inpatient for {dx}. Clinical condition improved with treatment.","Supportive care and guideline-based treatment.","None / as documented","Synthetic laboratory and imaging review completed.","Paracetamol 500 mg PO as needed; continue documented medicines.","Clinically stable at discharge.","Follow-up at appropriate clinic in 1-2 weeks.","Return for deterioration, breathing difficulty, persistent fever or other warning symptoms.","home",doc[1],discharged.isoformat()))
        # Two linked clinical orders per bulk patient; completed results make reporting useful.
        for j,(typ,test) in enumerate([("lab","Full Blood Count"),("radiology","Chest X-ray")]):
            oid=str(uuid.uuid4())
            c.execute("""INSERT INTO orders (id,patient_id,order_type,test_name,priority,status,ordered_by_id,ordered_by_name,result_text,result_entered_by,created_at,completed_at,remarks,is_critical,sample_type,modality,body_region,findings,impression)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (oid,pid,typ,test,"routine","completed",doc[0],doc[1],
                         "Synthetic normal / clinically correlated result",doc[1],admitted.isoformat(),admitted.isoformat(),"DEMO DATA",0,
                         "Blood" if typ=="lab" else None,"X-ray" if typ=="radiology" else None,"Chest" if typ=="radiology" else None,
                         "Synthetic finding","Synthetic impression"))
        mid=str(uuid.uuid4())
        c.execute("""INSERT INTO medication_orders (id,patient_id,medicine_name,dosage,route,frequency,status,ordered_by_id,ordered_by_name,pharmacist_notes,dispensed_by,dispensed_at,created_at,priority)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (mid,pid,"Paracetamol","500 mg","oral","as needed","administered",doc[0],doc[1],"DEMO", "Demo Pharmacist",admitted.isoformat(),admitted.isoformat(),"routine"))
    c.commit()
    # Completion-layer encounters for bulk patients, if the schema is available.
    try:
        for r in c.execute("SELECT id,ward_id,admission_date,discharged_at,diagnosis,mrn FROM patients WHERE id LIKE 'VX-BULK-%'"):
            enc_id="ENC-"+r[0]
            if not c.execute("SELECT 1 FROM clinical_encounters WHERE id=?",(enc_id,)).fetchone():
                c.execute("INSERT INTO clinical_encounters (id,patient_id,encounter_type,status,department,ward_id,started_at,ended_at) VALUES (?,?,?,?,?,?,?,?)",
                          (enc_id,r[0],"inpatient","finished","Clinical Services",r[1],r[2],r[3]))
                adm_id="ADM-"+r[0]
                c.execute("INSERT INTO hospital_admissions (id,encounter_id,patient_id,admission_number,bht,admission_type,source,diagnosis,ward_id,status,admitted_at,discharged_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (adm_id,enc_id,r[0],"ADM"+r[0][-4:],r[5],"routine","OPD",r[4],r[1],"discharged",r[2],r[3]))
        c.commit()
    except sqlite3.OperationalError:
        pass
    print(f"Final demo expansion complete: created {created} synthetic patients; total patients={c.execute('SELECT COUNT(*) FROM patients').fetchone()[0]}")
    c.close()

if __name__ == "__main__": main()
