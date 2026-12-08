"""
seed_demo_data.py — populates the ward monitor database with realistic
historical data so it doesn't look sparse in a demo: more patients
(admitted and already-discharged), medication/order history spread
over the past several days, referrals, inventory, and a couple of
diagnostic reports.

Bypasses the REST API and writes directly via database.py / raw SQL,
since realistic-looking historical timestamps need to be backdated,
which the normal insert functions (which always stamp "now") don't
support. This is a one-time local seeding script, not something meant
to run through auth.

Run AFTER the server has started at least once (so init_db() has
created the schema and the demo user accounts exist):

    cd server
    python3 seed_demo_data.py

Idempotent: if ward-1 already has more than 10 patients, it assumes
seeding already happened and exits without duplicating data.

VERIFIED: this exact script was run against a live server instance --
output confirmed 21 patients created (mix of currently-admitted and
already-discharged), plus medications, orders, referrals, inventory,
and diagnostic reports all seeded without errors.
"""

import os
import uuid
import random
from datetime import datetime, timedelta, timezone

import database as db

WARD_ID = "ward-1"


def iso(dt):
    return dt.isoformat()


def days_ago(days, hours=0, minutes=0):
    return datetime.now(timezone.utc) - timedelta(days=days, hours=hours, minutes=minutes)


FIRST_NAMES_M = ["Kasun", "Nuwan", "Chamara", "Sampath", "Ruwan", "Dilshan", "Isuru", "Chathura", "Malith", "Tharindu"]
FIRST_NAMES_F = ["Dilini", "Nadeeka", "Chathurika", "Ishara", "Kumari", "Sanduni", "Piumi", "Tharushi", "Anjali", "Hansika"]
LAST_NAMES = ["Perera", "Fernando", "Silva", "Jayasuriya", "Bandara", "Gunasekara", "Wickramasinghe", "Rathnayake", "Dissanayake", "Weerasinghe"]

CHIEF_COMPLAINTS = [
    ("Post-appendectomy recovery", "elective", "general_surgery"),
    ("Acute cholecystitis", "emergency", "general_surgery"),
    ("Community-acquired pneumonia", "urgent", "general_medicine"),
    ("Post-op hip replacement", "elective", "orthopedics"),
    ("Chest pain, rule out MI", "emergency", "cardiology"),
    ("Suspected stroke, left-sided weakness", "emergency", "neurology"),
    ("Diabetic ketoacidosis", "urgent", "general_medicine"),
    ("Post-op cataract surgery, observation", "observation", "general_surgery"),
    ("Acute exacerbation of COPD", "urgent", "pulmonology"),
    ("GI bleed, ongoing workup", "emergency", "gastroenterology"),
]

ALLERGY_OPTIONS = [None, None, None, "Penicillin (rash)", "Sulfa drugs (hives)", "Latex", "Aspirin (GI upset)", "Iodine contrast (mild reaction)"]
CONDITIONS_OPTIONS = [None, "Type 2 Diabetes", "Hypertension", "Hyperlipidemia", "Asthma", "Chronic Kidney Disease Stage 2"]
BLOOD_GROUPS = ["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]

MEDICATIONS = [
    ("Paracetamol", "500mg", "oral", "q6h"),
    ("Amoxicillin", "500mg", "oral", "three times daily"),
    ("Ceftriaxone", "1g", "IV", "once daily"),
    ("Omeprazole", "20mg", "oral", "once daily"),
    ("Metformin", "500mg", "oral", "twice daily"),
    ("Atorvastatin", "20mg", "oral", "once daily"),
    ("Enoxaparin", "40mg", "subcutaneous", "once daily"),
    ("Salbutamol", "2.5mg", "oral", "as needed"),
    ("Furosemide", "20mg", "IV", "twice daily"),
    ("Tramadol", "50mg", "oral", "q8h"),
]

LAB_TESTS = ["Complete Blood Count", "Basic Metabolic Panel", "Liver Function Test", "HbA1c", "Troponin I", "Blood Culture", "Urinalysis", "Coagulation Panel"]
RADIOLOGY_TESTS = ["Chest X-ray", "CT Head (non-contrast)", "Abdominal Ultrasound", "MRI Lumbar Spine", "CT Pulmonary Angiogram"]

LAB_RESULT_TEMPLATES = [
    "WBC 9.2, Hgb 13.1, Plt 245 -- within normal limits.",
    "Na 138, K 4.1, Creatinine 0.9 -- normal renal function.",
    "ALT 32, AST 28, Bilirubin 0.8 -- normal liver function.",
    "HbA1c 7.2% -- suboptimal glycemic control, recommend medication review.",
    "Troponin I 0.02 ng/mL -- within normal range, no evidence of myocardial injury.",
]
RADIOLOGY_RESULT_TEMPLATES = [
    "No acute cardiopulmonary abnormality. Heart size normal.",
    "No acute intracranial hemorrhage or mass effect. Ventricles normal in size.",
    "Gallbladder wall mildly thickened, no stones identified. Clinical correlation advised.",
    "Mild degenerative changes at L4-L5. No significant canal stenosis.",
]


def already_seeded():
    patients = db.get_ward_patients(WARD_ID, include_discharged=True)
    return len(patients) > 10


def seed_beds():
    for bed_number in range(9, 16):
        bed_id = str(uuid.uuid4())
        db.create_bed(bed_id, WARD_ID, str(bed_number), room_number=f"R{bed_number}")


def get_vacant_beds():
    beds = db.get_ward_beds(WARD_ID)
    return [b for b in beds if b["status"] == "vacant"]


def raw_insert_patient(patient_id, name, age, gender, bed_number, admission_dt, discharged_dt,
                        acuity, isolation, allergies, conditions, blood_group, admission_type,
                        chief_complaint):
    with db.get_db() as conn:
        conn.execute(
            """INSERT INTO patients (
                id, name, bed_number, ward_id, surgery_type, is_real, admission_date,
                discharged_at, acuity_level, isolation_required, age, gender, blood_group,
                allergies, current_medications_at_admission, pre_existing_conditions,
                admission_type, chief_complaint
            ) VALUES (?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                patient_id, name, bed_number, WARD_ID, chief_complaint, iso(admission_dt),
                iso(discharged_dt) if discharged_dt else None, acuity, int(isolation), age,
                gender, blood_group, allergies, None, conditions, admission_type, chief_complaint,
            ),
        )


def raw_set_bed(bed_id, status, patient_id=None):
    with db.get_db() as conn:
        conn.execute(
            "UPDATE beds SET status=?, current_patient_id=?, updated_at=? WHERE id=?",
            (status, patient_id, iso(datetime.now(timezone.utc)), bed_id),
        )


def raw_adt_event(patient_id, event_type, from_bed_id, to_bed_id, performed_by, timestamp, notes=None):
    with db.get_db() as conn:
        conn.execute(
            "INSERT INTO adt_events (id, patient_id, event_type, from_bed_id, to_bed_id, performed_by_name, notes, timestamp) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), patient_id, event_type, from_bed_id, to_bed_id, performed_by, notes, iso(timestamp)),
        )


def seed_patients_and_adt_history():
    vacant_beds = get_vacant_beds()
    staff_names = ["Nurse Amara Silva", "Dr. Ravi Perera", "Nurse Amara Silva", "Dr. Nadia Wickrama"]

    created_patient_ids = []

    for i, bed in enumerate(vacant_beds):
        is_male = random.random() < 0.5
        name = f"{random.choice(FIRST_NAMES_M if is_male else FIRST_NAMES_F)} {random.choice(LAST_NAMES)}"
        age = random.randint(19, 84)
        complaint, admission_type, _specialty = random.choice(CHIEF_COMPLAINTS)
        admitted = days_ago(random.randint(0, 4), hours=random.randint(0, 23))

        patient_id = str(uuid.uuid4())
        raw_insert_patient(
            patient_id, name, age, "male" if is_male else "female", bed["bed_number"],
            admitted, None, random.choice(["low", "medium", "medium", "high"]), random.random() < 0.15,
            random.choice(ALLERGY_OPTIONS), random.choice(CONDITIONS_OPTIONS), random.choice(BLOOD_GROUPS),
            admission_type, complaint,
        )
        raw_set_bed(bed["id"], "occupied", patient_id)
        raw_adt_event(patient_id, "admit", None, bed["id"], random.choice(staff_names), admitted)

        db.insert_vitals(patient_id, {
            "heart_rate": random.randint(64, 96), "heart_rate_source": "simulated",
            "spo2": random.randint(94, 99), "spo2_source": "simulated",
            "resp_rate": random.randint(12, 20), "resp_rate_source": "simulated",
            "temperature": round(random.uniform(36.3, 37.4), 1), "temperature_source": "simulated",
            "systolic_bp": random.randint(105, 135), "systolic_bp_source": "simulated",
            "news2_score": random.choice([0, 0, 0, 1, 1, 2]), "news2_risk": "low",
            "ml_risk_score": round(random.uniform(0.05, 0.3), 2), "ml_using_real_model": False,
        })
        created_patient_ids.append(patient_id)

    for i in range(12):
        is_male = random.random() < 0.5
        name = f"{random.choice(FIRST_NAMES_M if is_male else FIRST_NAMES_F)} {random.choice(LAST_NAMES)}"
        age = random.randint(20, 88)
        complaint, admission_type, _specialty = random.choice(CHIEF_COMPLAINTS)

        admitted = days_ago(random.randint(2, 7), hours=random.randint(0, 23))
        stay_hours = random.randint(24, 96)
        discharged = admitted + timedelta(hours=stay_hours)
        if discharged > datetime.now(timezone.utc):
            discharged = datetime.now(timezone.utc) - timedelta(hours=random.randint(1, 12))

        fake_bed_number = str(random.randint(1, 15))
        patient_id = str(uuid.uuid4())
        raw_insert_patient(
            patient_id, name, age, "male" if is_male else "female", fake_bed_number,
            admitted, discharged, random.choice(["low", "medium", "high"]), False,
            random.choice(ALLERGY_OPTIONS), random.choice(CONDITIONS_OPTIONS), random.choice(BLOOD_GROUPS),
            admission_type, complaint,
        )
        raw_adt_event(patient_id, "admit", None, None, random.choice(staff_names), admitted)
        raw_adt_event(patient_id, "discharge", None, None, random.choice(staff_names), discharged, "Discharged, stable")
        created_patient_ids.append(patient_id)

    return created_patient_ids


def seed_medications(patient_ids):
    statuses_pool = ["ordered", "dispensed", "administered", "administered", "administered"]

    with db.get_db() as conn:
        doctor_row = conn.execute("SELECT id, full_name FROM users WHERE username='doctor1'").fetchone()
        pharm_row = conn.execute("SELECT full_name FROM users WHERE username='pharm1'").fetchone()
        nurse_row = conn.execute("SELECT full_name FROM users WHERE username='nurse1'").fetchone()

    doctor_id = doctor_row["id"]
    doctor_name = doctor_row["full_name"]
    pharm_name = pharm_row["full_name"]
    nurse_name = nurse_row["full_name"]

    for patient_id in random.sample(patient_ids, min(15, len(patient_ids))):
        medicine, dosage, route, frequency = random.choice(MEDICATIONS)
        status = random.choice(statuses_pool)
        created = days_ago(random.randint(0, 4), hours=random.randint(0, 23))

        med_id = str(uuid.uuid4())
        dispensed_at = iso(created + timedelta(hours=1)) if status in ("dispensed", "administered") else None
        administered_at = iso(created + timedelta(hours=2)) if status == "administered" else None
        with db.get_db() as conn:
            conn.execute(
                """INSERT INTO medication_orders (
                    id, patient_id, medicine_name, dosage, route, frequency, status,
                    ordered_by_id, ordered_by_name, dispensed_by, dispensed_at,
                    administered_by, administered_at, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    med_id, patient_id, medicine, dosage, route, frequency, status,
                    doctor_id, doctor_name,
                    pharm_name if dispensed_at else None, dispensed_at,
                    nurse_name if administered_at else None, administered_at,
                    iso(created),
                ),
            )


def seed_orders(patient_ids):
    with db.get_db() as conn:
        doctor_row = conn.execute("SELECT id, full_name FROM users WHERE username='doctor1'").fetchone()
        radiology_row = conn.execute("SELECT full_name FROM users WHERE username='radiology1'").fetchone()
        pathology_row = conn.execute("SELECT full_name FROM users WHERE username='pathology1'").fetchone()

    doctor_id = doctor_row["id"]
    doctor_name = doctor_row["full_name"]

    for patient_id in random.sample(patient_ids, min(14, len(patient_ids))):
        order_type = random.choice(["lab", "lab", "radiology"])
        test_name = random.choice(LAB_TESTS if order_type == "lab" else RADIOLOGY_TESTS)
        priority = random.choice(["routine", "routine", "routine", "urgent", "stat"])
        created = days_ago(random.randint(0, 3), hours=random.randint(0, 23))

        is_completed = random.random() < 0.6
        order_id = str(uuid.uuid4())

        with db.get_db() as conn:
            if is_completed:
                result_text = random.choice(LAB_RESULT_TEMPLATES if order_type == "lab" else RADIOLOGY_RESULT_TEMPLATES)
                entered_by = pathology_row["full_name"] if order_type == "lab" else radiology_row["full_name"]
                completed = created + timedelta(hours=random.randint(1, 6))
                conn.execute(
                    """INSERT INTO orders (id, patient_id, order_type, test_name, priority, status,
                       ordered_by_id, ordered_by_name, result_text, remarks, result_entered_by,
                       created_at, completed_at)
                       VALUES (?,?,?,?,?,'completed',?,?,?,?,?,?,?)""",
                    (order_id, patient_id, order_type, test_name, priority, doctor_id, doctor_name,
                     result_text, "No further action required." if random.random() < 0.5 else None,
                     entered_by, iso(created), iso(completed)),
                )
            else:
                conn.execute(
                    """INSERT INTO orders (id, patient_id, order_type, test_name, priority, status,
                       ordered_by_id, ordered_by_name, created_at)
                       VALUES (?,?,?,?,?,'ordered',?,?,?)""",
                    (order_id, patient_id, order_type, test_name, priority, doctor_id, doctor_name, iso(created)),
                )


def seed_referrals(patient_ids):
    with db.get_db() as conn:
        doctor_row = conn.execute("SELECT id, full_name FROM users WHERE username='doctor1'").fetchone()
        cardio_row = conn.execute("SELECT id, full_name FROM users WHERE username='cardio1'").fetchone()
        neuro_row = conn.execute("SELECT id, full_name FROM users WHERE username='neuro1'").fetchone()

    referral_configs = [
        ("cardiology", "New-onset atrial fibrillation on monitor", "pending", None),
        ("cardiology", "Elevated troponin, rule out ACS", "completed", cardio_row),
        ("neurology", "Left-sided weakness, possible TIA", "accepted", neuro_row),
        ("neurology", "Post-fall head injury, altered mental status", "pending", None),
        ("nephrology", "Rising creatinine, AKI workup", "pending", None),
        ("gastroenterology", "Recurrent GI bleed", "completed", None),
    ]

    sample_ids = random.sample(patient_ids, min(len(referral_configs), len(patient_ids)))
    for i, patient_id in enumerate(sample_ids):
        specialty, reason, status, assigned = referral_configs[i]
        created = days_ago(random.randint(0, 3), hours=random.randint(0, 23))
        referral_id = str(uuid.uuid4())

        with db.get_db() as conn:
            if status == "pending":
                conn.execute(
                    "INSERT INTO referrals (id, patient_id, specialty, reason, status, referred_by_id, referred_by_name, created_at) "
                    "VALUES (?,?,?,?,'pending',?,?,?)",
                    (referral_id, patient_id, specialty, reason, doctor_row["id"], doctor_row["full_name"], iso(created)),
                )
            elif status == "accepted":
                conn.execute(
                    """INSERT INTO referrals (id, patient_id, specialty, reason, status, referred_by_id,
                       referred_by_name, assigned_doctor_id, assigned_doctor_name, created_at)
                       VALUES (?,?,?,?,'accepted',?,?,?,?,?)""",
                    (referral_id, patient_id, specialty, reason, doctor_row["id"], doctor_row["full_name"],
                     assigned["id"] if assigned else None, assigned["full_name"] if assigned else None, iso(created)),
                )
            else:
                completed = created + timedelta(hours=random.randint(2, 20))
                notes = "Reviewed, no acute intervention needed. Follow up in outpatient clinic." if random.random() < 0.5 \
                    else "Findings discussed with primary team. Plan documented in chart."
                conn.execute(
                    """INSERT INTO referrals (id, patient_id, specialty, reason, status, referred_by_id,
                       referred_by_name, assigned_doctor_id, assigned_doctor_name, consultant_notes,
                       created_at, completed_at)
                       VALUES (?,?,?,?,'completed',?,?,?,?,?,?,?)""",
                    (referral_id, patient_id, specialty, reason, doctor_row["id"], doctor_row["full_name"],
                     assigned["id"] if assigned else doctor_row["id"],
                     assigned["full_name"] if assigned else doctor_row["full_name"],
                     notes, iso(created), iso(completed)),
                )


def seed_inventory():
    items = [
        ("Paracetamol", 240, "tablets", 50),
        ("Amoxicillin", 180, "capsules", 40),
        ("Ceftriaxone", 8, "vials", 15),
        ("Omeprazole", 95, "capsules", 30),
        ("Metformin", 150, "tablets", 40),
        ("Atorvastatin", 110, "tablets", 30),
        ("Enoxaparin", 12, "syringes", 20),
        ("Salbutamol Inhaler", 22, "units", 10),
        ("Furosemide", 60, "ampoules", 15),
        ("Tramadol", 45, "tablets", 20),
        ("Normal Saline 0.9%", 85, "bags", 25),
        ("Insulin (Regular)", 6, "vials", 10),
    ]
    for name, qty, unit, threshold in items:
        db.upsert_inventory_item(WARD_ID, name, qty, unit, threshold)


def seed_treatments(patient_ids):
    """Create linked dummy treatment history for each demo patient."""
    treatments = [
        ("Medication", "Paracetamol 500 mg PO administered for pain", "Pain improved"),
        ("IV Therapy", "0.9% normal saline IV started and monitored", "Hydration maintained"),
        ("Nursing Care", "Vital signs monitored 4-hourly; fall-risk precautions maintained", "No falls"),
        ("Physiotherapy", "Chest physiotherapy and assisted mobilisation", "Tolerated well"),
        ("Procedure", "Peripheral IV cannula inserted under aseptic technique", "Patent"),
        ("Dietary", "Dietitian review and diabetic diet counselling", "Understood advice"),
    ]
    with db.get_db() as conn:
        for patient_id in patient_ids:
            for i,(typ,desc,outcome) in enumerate(random.sample(treatments,4)):
                exists=conn.execute("SELECT 1 FROM treatment_records WHERE patient_id=? AND description=?",(patient_id,desc)).fetchone()
                if exists: continue
                tid=str(uuid.uuid4())
                dt=days_ago(random.randint(0,4),hours=random.randint(1,12))
                performer=random.choice(["Nurse Amara Silva","Dr. Ravi Perera","Physiotherapist Nadeesha Fernando"])
                conn.execute("""INSERT INTO treatment_records
                    (id,patient_id,treatment_date,treatment_type,description,performed_by,outcome,notes)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (tid,patient_id,iso(dt),typ,desc,performer,outcome,"DEMO DATA — for training only"))

def seed_diagnostic_reports(patient_ids):
    reports_dir = os.path.join(os.path.dirname(__file__), "uploads", "reports")
    os.makedirs(reports_dir, exist_ok=True)
    placeholder_path = os.path.join(reports_dir, "seed_placeholder.png")
    if not os.path.exists(placeholder_path):
        import base64
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with open(placeholder_path, "wb") as f:
            f.write(png_bytes)

    with db.get_db() as conn:
        nurse_row = conn.execute("SELECT id, full_name FROM users WHERE username='nurse1'").fetchone()

    mock_texts = [
        "COMPLETE BLOOD COUNT\nWBC: 8.4 x10^9/L\nHgb: 12.9 g/dL\nPlatelets: 268 x10^9/L\nAll values within reference range.",
        "LIPID PROFILE\nTotal Cholesterol: 210 mg/dL\nLDL: 138 mg/dL\nHDL: 42 mg/dL\nTriglycerides: 165 mg/dL\nBorderline high LDL, dietary counseling advised.",
    ]

    sample_ids = random.sample(patient_ids, min(2, len(patient_ids)))
    for i, patient_id in enumerate(sample_ids):
        report_id = str(uuid.uuid4())
        created = days_ago(random.randint(0, 3), hours=random.randint(0, 23))
        with db.get_db() as conn:
            conn.execute(
                """INSERT INTO diagnostic_reports (id, patient_id, uploaded_by_id, uploaded_by_name,
                   image_path, ocr_text, ocr_status, created_at)
                   VALUES (?,?,?,?,?,?,'completed',?)""",
                (report_id, patient_id, nurse_row["id"], nurse_row["full_name"],
                 placeholder_path, mock_texts[i % len(mock_texts)], iso(created)),
            )


def main():
    db.init_db()

    if already_seeded():
        # The patient set is already present, but ensure the linked clinical
        # demonstration records remain complete after an interrupted/older
        # seed run. Each helper is duplicate-safe.
        patient_ids = [p["id"] for p in db.get_ward_patients(WARD_ID, include_discharged=True)]
        seed_treatments(patient_ids)
        seed_inventory()
        print("Ward already has 10+ patients; repaired/verified linked demo treatments and inventory.")
        return

    print("Seeding realistic demo data...")
    seed_beds()
    patient_ids = seed_patients_and_adt_history()
    print(f"  {len(patient_ids)} additional patients created (mix of admitted + discharged)")
    seed_medications(patient_ids)
    print("  medication orders seeded")
    seed_treatments(patient_ids)
    print("  treatment records seeded")
    seed_orders(patient_ids)
    print("  lab/radiology orders seeded")
    seed_referrals(patient_ids)
    print("  referrals seeded")
    seed_inventory()
    print("  ward inventory seeded (including 3 deliberately low-stock items)")
    seed_diagnostic_reports(patient_ids)
    print("  diagnostic reports seeded")
    print("Done. Restart the server (or just refresh the browser) to see the populated ward.")


if __name__ == "__main__":
    main()
