"""
main.py — the whole demo server in one process.

Combines what the original architecture split across the Raspberry Pi
gateway AND the Node.js backend: ingestion, NEWS2 scoring, ML scoring,
storage, REST API, WebSocket push, and serving the frontend's static
files. Runs on a laptop, on the local WiFi network.

Run with:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Then open http://localhost:8000 in a browser (or from another device
on the same WiFi: http://<laptop's-LAN-IP>:8000).
"""

import asyncio
import json
import os
import uuid as uuid_module
from typing import Optional
from datetime import datetime, timezone

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends, status, UploadFile, File, Form, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import database as db
import news2
import ml_inference
import auth
import ocr_service
import trend_prediction
from simulator import build_default_ward, run_simulator
import seed_demo_data
import seed_full_demo_data
from enterprise_catalog import POSITIONS, position_access_profile
from enterprise_features import MODULES, catalog_summary
from completion import router as completion_router, init_completion_schema, seed_feature_audit

app = FastAPI(title="VitalX Hospital Information System", version=os.getenv("VITALX_VERSION", "2.0.0"))
app.include_router(completion_router)

@app.get("/api/enterprise/features")
def enterprise_features(current_user: dict = Depends(auth.get_current_user)):
    return {"summary": catalog_summary(), "modules": MODULES}

@app.get("/api/enterprise/features/{module_id}")
def enterprise_feature_module(module_id: str, current_user: dict = Depends(auth.get_current_user)):
    module = next((m for m in MODULES if m["id"] == module_id), None)
    if not module:
        raise HTTPException(status_code=404, detail="Enterprise feature module not found")
    return module

@app.get("/api/enterprise/command-centre")
def enterprise_command_centre(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    # Reuse existing operational endpoints/data so the command centre is a
    # view over live HIS data rather than a second data model.
    return {
        "summary": catalog_summary(),
        "beds": [bed for ward in db.get_all_wards() for bed in db.get_ward_beds(ward["id"])],
        "alerts": [alert for ward in db.get_all_wards() for alert in db.get_active_alerts(ward["id"])],
        "wards": db.get_all_wards(),
    }


# CORS wide open — this is a local-network demo, not a production
# deployment. Tighten this before any real deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

WARD_ID = "ward-1"

# --------------------------------------------------------------------
# WebSocket connection manager — broadcasts live updates to every
# connected browser (ward view, patient detail pages, etc.)
# --------------------------------------------------------------------
class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict):
        dead = []
        for ws in self.active:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


# --------------------------------------------------------------------
# Core scoring pipeline — shared by both the real-hardware ingest
# endpoint and the simulator. This is the one place NEWS2 + ML run,
# so both data sources are scored identically.
# --------------------------------------------------------------------
async def process_reading(patient_id: str, reading: dict, source: str):
    patient = db.get_patient(patient_id)
    if not patient or patient.get("discharged_at"):
        return

    heart_rate = reading.get("heart_rate")
    spo2 = reading.get("spo2")
    resp_rate = reading.get("resp_rate")
    temperature = reading.get("temperature")
    systolic_bp = reading.get("systolic_bp")

    news2_input = news2.VitalsInput(
        respiration_rate=resp_rate,
        spo2=spo2,
        systolic_bp=systolic_bp,
        heart_rate=heart_rate,
        temperature=temperature,
    )
    news2_result = news2.calculate_news2(news2_input)

    ml_result = ml_inference.predict_risk(
        heart_rate=heart_rate, spo2=spo2, resp_rate=resp_rate,
        temperature=temperature, systolic_bp=systolic_bp,
    )

    vitals_record = {
        "heart_rate": heart_rate, "heart_rate_source": reading.get("heart_rate_source", source),
        "spo2": spo2, "spo2_source": reading.get("spo2_source", source),
        "resp_rate": resp_rate, "resp_rate_source": reading.get("resp_rate_source", source),
        "temperature": temperature, "temperature_source": reading.get("temperature_source", source),
        "systolic_bp": systolic_bp, "systolic_bp_source": reading.get("systolic_bp_source", source),
        "accel_g": reading.get("accel_g"), "accel_source": reading.get("accel_source", source),
        "restless": reading.get("restless", False),
        "fall_detected": reading.get("fall_detected", False),
        "news2_score": news2_result.total_score,
        "news2_risk": news2_result.risk_level,
        "ml_risk_score": ml_result["risk_score"],
        "ml_using_real_model": ml_result["using_real_model"],
    }
    vitals_id = db.insert_vitals(patient_id, vitals_record)

    # --- Trend-based deterioration prediction ---
    # Extrapolates the recent trajectory (not just this single reading)
    # forward 2h/6h. Needs a handful of prior readings to fit a trend,
    # so this is None early in a patient's stay -- handled gracefully.
    trend_result = None
    history = db.get_vitals_history(patient_id, limit=trend_prediction.MAX_READINGS_CONSIDERED)
    trend_result = trend_prediction.project_deterioration(history)
    if trend_result:
        db.update_vitals_trend(
            vitals_id,
            trend_result["trend_projected_news2_2h"],
            trend_result["trend_projected_news2_6h"],
            trend_result["trend_direction"],
        )
        vitals_record["trend_projected_news2_2h"] = trend_result["trend_projected_news2_2h"]
        vitals_record["trend_projected_news2_6h"] = trend_result["trend_projected_news2_6h"]
        vitals_record["trend_direction"] = trend_result["trend_direction"]

    # --- Alert generation, with simple deduplication ---
    # The original architecture uses RabbitMQ for this; for the demo,
    # an in-process check against already-active (unacknowledged)
    # alerts for the same patient+source achieves the same practical
    # goal: don't spam a new alert every 3s while a condition persists.
    active_alerts = db.get_active_alerts(patient["ward_id"])
    has_active_news2_alert = any(
        a["patient_id"] == patient_id and a["source"] == "news2" for a in active_alerts
    )
    has_active_ml_alert = any(
        a["patient_id"] == patient_id and a["source"] == "ml_model" for a in active_alerts
    )
    has_active_trend_alert = any(
        a["patient_id"] == patient_id and a["source"] == "trend" for a in active_alerts
    )

    # Prototype device-safety alerts. These thresholds are intentionally
    # configurable in code and are not a clinical diagnosis engine.
    device_alerts = []
    if reading.get("fall_detected"):
        device_alerts.append(("fall", "critical", "Possible fall detected by MPU6050"))
    if spo2 is not None and spo2 < 90:
        device_alerts.append(("spo2", "critical", f"SpO2 below configured threshold ({spo2:.1f}%)"))
    if heart_rate is not None and (heart_rate < 40 or heart_rate > 130):
        device_alerts.append(("heart_rate", "warning", f"Heart rate outside configured monitoring range ({heart_rate:.0f} BPM)"))
    if temperature is not None and (temperature < 35.0 or temperature > 39.0):
        device_alerts.append(("temperature", "warning", f"Temperature outside configured monitoring range ({temperature:.1f} C)"))
    for source_name, severity, message in device_alerts:
        active_same = any(a["patient_id"] == patient_id and a["source"] == source_name for a in active_alerts)
        if not active_same:
            alert_id = db.insert_alert(patient_id, source_name, severity, message)
            await _broadcast_alert(alert_id, patient, source_name, severity, message)

    # NEWS2 path: fires at score >= 7 (standard "high risk" threshold),
    # independent of the ML path entirely -- per the architecture
    # principle that a bug in the ML model can never suppress this.
    if news2_result.total_score >= 7 and not has_active_news2_alert:
        alert_id = db.insert_alert(
            patient_id, "news2", "critical",
            f"NEWS2 score {news2_result.total_score} (high risk)",
        )
        await _broadcast_alert(alert_id, patient, "news2", "critical",
                                f"NEWS2 score {news2_result.total_score} (high risk)")

    # ML path: fires independently at a probability threshold. Runs in
    # parallel, never gates or suppresses the NEWS2 alert above.
    ML_ALERT_THRESHOLD = 0.7
    if ml_result["risk_score"] >= ML_ALERT_THRESHOLD and not has_active_ml_alert:
        model_tag = "trained model" if ml_result["using_real_model"] else "heuristic (untrained)"
        alert_id = db.insert_alert(
            patient_id, "ml_model", "warning",
            f"Elevated deterioration risk ({ml_result['risk_score']:.2f}) — {model_tag}",
        )
        await _broadcast_alert(alert_id, patient, "ml_model", "warning",
                                f"Elevated deterioration risk ({ml_result['risk_score']:.2f}) — {model_tag}")

    # Trend path: fires when the projected 2h-ahead NEWS2 crosses the
    # high-risk threshold WHILE the current reading hasn't yet -- this
    # is the actual "catch it before the rule-based system does"
    # scenario the trend model exists for.
    if trend_result and trend_result["early_warning"] and not has_active_trend_alert:
        alert_id = db.insert_alert(
            patient_id, "trend",
            "warning",
            f"Trend projection: NEWS2 may reach {trend_result['trend_projected_news2_2h']} within 2h "
            f"(currently {trend_result['current_news2']}) — {trend_result['trend_direction']}",
        )
        await _broadcast_alert(
            alert_id, patient, "trend", "warning",
            f"Trend projection: NEWS2 may reach {trend_result['trend_projected_news2_2h']} within 2h "
            f"(currently {trend_result['current_news2']}) — {trend_result['trend_direction']}",
        )

    await manager.broadcast({
        "type": "vitals_update",
        "patientId": patient_id,
        "vitals": vitals_record,
    })


async def _broadcast_alert(alert_id, patient, source, severity, message):
    await manager.broadcast({
        "type": "new_alert",
        "alert": {
            "id": alert_id,
            "patientId": patient["id"],
            "patientName": patient["name"],
            "bedNumber": patient["bed_number"],
            "source": source,
            "severity": severity,
            "message": message,
        },
    })


# Mutable registry of currently-active simulated patients, keyed by
# patient_id. The simulator loop reads this fresh each cycle (via
# get_active_sim_patients below), so admitting/discharging a simulated
# patient through the ADT endpoints takes effect immediately.
SIM_PATIENTS = {}


def get_active_sim_patients():
    return list(SIM_PATIENTS.values())


# --------------------------------------------------------------------
# Startup: init DB, register simulated patients, launch simulator loop
# --------------------------------------------------------------------
@app.on_event("startup")
async def startup():
    db.init_db()
    init_completion_schema()
    seed_feature_audit()
    db.seed_reference_data()
    db.seed_his_master_data()
    db.seed_enterprise_catalog()

    # Ward registry -- ward-1 keeps its existing extensive simulated
    # data untouched below; ward-2/ward-3 are new, lighter-weight demo
    # wards so multi-ward switching and the maternity-specific features
    # have somewhere real to show up.
    db.create_ward(WARD_ID, "Surgical Ward", ward_type="surgical", institution_type="small_dh")
    db.create_ward("ward-2", "Maternity Ward", ward_type="maternity", institution_type="small_dh")
    db.create_ward("ward-3", "Medical Ward", ward_type="medical", institution_type="small_dh")

    # Seed demo accounts for the three roles -- clearly demo-only
    # credentials, printed at startup so they're easy to find.
    import uuid
    demo_users = [
        ("nurse1", "nurse123", "Nurse Amara Silva", "nurse", None),
        ("doctor1", "doctor123", "Dr. Ravi Perera", "doctor", "general_medicine"),
        ("cardio1", "cardio123", "Dr. Nadia Wickrama", "doctor", "cardiology"),
        ("neuro1", "neuro123", "Dr. Sanjay Fonseka", "doctor", "neurology"),
        ("admin1", "admin123", "Admin Priya Fernando", "hospital_admin", None),
        ("pharm1", "pharm123", "Pharmacist Dilani Rathnayake", "pharmacist", None),
        ("radiology1", "radio123", "Radiologist Kasun Jayawardena", "radiology", None),
        ("pathology1", "path123", "Pathologist Chamari De Silva", "pathology", None),
        ("mlt1", "mlt123", "MLT Nimal Gunasekara", "mlt", None),
        ("reception1", "recept123", "Receptionist Kanchana Perera", "reception", None),
        ("dispatch1", "dispatch123", "Dispatcher Ruwan Silva", "dispatcher", None),
        ("ambulance1", "ambulance123", "Ambulance Crew Nuwan Perera", "ambulance_crew", None),
        ("receive1", "receive123", "Receiving Nurse Ishara Fernando", "receiving_nurse", None),
        ("bloodbank1", "blood123", "Blood Bank Officer Malini Jayasuriya", "blood_bank", None),
        ("ot1", "ot123", "Operating Theatre Officer Tharindu Silva", "ot", None),
        ("icu1", "icu123", "ICU Nurse Harini Perera", "icu", None),
        ("services1", "service123", "Allied Services Officer Nadeesha Fernando", "allied_service", None),
        ("biomed1", "biomed123", "Biomedical Engineer Pradeep Wijeratne", "biomedical_engineer", None),
        ("biomedtech1", "biomedtech123", "Biomedical Technician Suresh Kumara", "biomedical_technician", None),
        ("informatics1", "health123", "Health Informatics Officer Thilini Jayawardena", "health_informatics", None),
        ("records1", "records123", "Medical Records Officer Geethani Perera", "records_officer", None),
        ("quality1", "quality123", "Quality Management Officer Anura Bandara", "quality_officer", None),
        ("privacy1", "privacy123", "Data Protection Officer Shalini Fernando", "privacy_officer", None),
        ("finance1", "finance123", "Finance Officer Mahesh Silva", "finance_officer", None),
        ("stores1", "stores123", "Storekeeper Roshan De Silva", "storekeeper", None),
    ]
    for username, password, full_name, role, specialty in demo_users:
        db.create_user(str(uuid.uuid4()), username, auth.hash_password(password), full_name, role, WARD_ID, specialty)

    # Link every demo login to a staff position/department so the account
    # is backed by a real person record rather than being a bare role label.
    position_map = {
        "nurse1": ("Nursing Officer", "Nursing Division", "Surgical Ward"),
        "doctor1": ("Medical Officer", "General Medicine", "Medical Ward"),
        "cardio1": ("Consultant Cardiologist", "Cardiology", "Cardiology Unit"),
        "neuro1": ("Consultant Neurologist", "Neurology", "Neurology Unit"),
        "admin1": ("Hospital Director", "Hospital Administration", "Director's Office"),
        "pharm1": ("Pharmacist", "Pharmacy", "Main Pharmacy"),
        "radiology1": ("Consultant Radiologist", "Radiology", "Radiology Department"),
        "pathology1": ("Pathologist", "Laboratory", "Pathology"),
        "mlt1": ("Medical Laboratory Technologist", "Laboratory", "Haematology"),
        "reception1": ("Reception / Registration Officer", "OPD", "Registration"),
        "dispatch1": ("Ambulance Dispatcher", "Transport", "Ambulance Control"),
        "ambulance1": ("Ambulance Crew", "Transport", "Ambulance"),
        "receive1": ("Receiving Nurse", "Emergency / ETU", "Receiving"),
        "bloodbank1": ("Blood Bank Officer", "Blood Bank", "Transfusion Service"),
        "ot1": ("Operating Theatre Officer", "Operating Theatre", "Main OT"),
        "icu1": ("ICU Nursing Officer", "ICU", "ICU"),
        "services1": ("Allied Health Officer", "Allied Health", "Physiotherapy"),
        "biomed1": ("Biomedical Engineer", "Biomedical Division", "Medical Equipment"),
        "biomedtech1": ("Biomedical Technician", "Biomedical Division", "Workshop"),
        "informatics1": ("Health Informatics Officer", "Digital Health / IT", "HIS"),
        "records1": ("Medical Records Officer", "Medical Records", "BHT / Statistics"),
        "quality1": ("Quality Management Officer", "Quality Management", "Patient Safety"),
        "privacy1": ("Data Protection Officer", "Privacy & Compliance", "Privacy Office"),
        "finance1": ("Finance Officer", "Finance", "Accounts"),
        "stores1": ("Storekeeper", "Stores & Procurement", "Medical Stores"),
    }
    for username, pos in position_map.items():
        u = db.get_user_by_username(username)
        if u:
            db.upsert_staff_profile(u["id"], f"DEMO-{username.upper()}", pos[0], pos[1], pos[2])

    # Populate a linked Sri Lankan demo dataset once: patients, ADT history,
    # medicines/MAR, laboratory/radiology orders, referrals, treatments,
    # inventory and diagnostic reports. It is idempotent after the first run.
    seed_demo_data.main()
    # Full demonstration clinical dataset: a complete printable discharge,
    # operating-theatre cases and ICU history. Idempotent and DEMO-labelled.
    seed_full_demo_data.main()

    # Seed explicit role membership and representative clinical privileges.
    privilege_map = {
        "doctor1": ["prescribing", "discharge"],
        "cardio1": ["prescribing", "ecg_interpretation", "echo", "stress_testing", "cardiac_procedures"],
        "neuro1": ["prescribing"],
        "radiology1": ["radiology_report"],
        "pathology1": ["lab_verify"],
        "bloodbank1": ["blood_crossmatch", "blood_issue"],
    }
    for username, pos in position_map.items():
        u = db.get_user_by_username(username)
        if u:
            db.set_user_roles(u["id"], [u["role"]], u["role"])
            if username in privilege_map:
                db.set_user_privileges(u["id"], privilege_map[username])

    # Create demo accounts only for catalogue positions not already represented
    # by the existing staff/demo accounts above. This keeps the position
    # catalogue complete without duplicating specific consultants already present.
    db.seed_position_accounts(WARD_ID, auth.hash_password)

    # Seed a small, clearly marked demo blood-bank stock if empty.
    if not db.list_blood_units():
        demo_units = [
            ("DEMO-O+-001", "rbc", "O+", "2026-08-01", "2026-09-12"),
            ("DEMO-O+-002", "rbc", "O+", "2026-08-02", "2026-09-13"),
            ("DEMO-A+-001", "rbc", "A+", "2026-08-03", "2026-09-15"),
            ("DEMO-B+-001", "rbc", "B+", "2026-08-03", "2026-09-15"),
            ("DEMO-AB+-001", "ffp", "AB+", "2026-08-04", "2027-02-04"),
            ("DEMO-O--001", "rbc", "O-", "2026-08-04", "2026-09-16"),
        ]
        for dn, comp, grp, collected, expiry in demo_units:
            db.add_blood_unit(dn, comp, grp, collected, expiry, 300, "Blood Bank Refrigerator 01", "voluntary")
    # Development-only credential manifest; never write this in production/test deployments.
    if os.getenv("VITALX_ENV", "development").lower() in {"development", "dev", "local"}:
        cred_path = os.path.join(os.path.dirname(__file__), "test_credentials.txt")
        with open(cred_path, "w", encoding="utf-8") as fh:
            fh.write("=== VITALX SRI LANKA GOVERNMENT HIS - LOCAL TEST ACCOUNTS ===\n\n")
            for username, password, full_name, role, specialty in demo_users:
                fh.write(f"Role: {role}\nUsername: {username}\nPassword: {password}\n\n")
        print(f"[startup] Development credentials written to {cred_path}")
    print("[startup] Demo accounts ready:")
    for username, password, full_name, role, specialty in demo_users:
        specialty_note = f" ({specialty})" if specialty else ""
        print(f"  {role:15s} username={username:12s} password={password}{specialty_note}")

    sim_patients = build_default_ward(WARD_ID)
    for p in sim_patients:
        db.upsert_patient(p.patient_id, p.name, p.bed_number, WARD_ID, "Post-op recovery", is_real=False)
        SIM_PATIENTS[p.patient_id] = p

    # Register one real-hardware patient slot too, even with no ESP32
    # currently attached -- so /api/ingest has somewhere to write to
    # the moment real hardware does come online.
    db.upsert_patient("real-esp32-1", "Live Test Patient", "0", WARD_ID, "N/A (bench test)", is_real=True)

    # Seed beds: one per existing simulated/real patient (so the ward
    # starts fully "occupied" matching current behavior), plus two
    # extra vacant beds so admit/transfer workflows have somewhere to go.
    for p in sim_patients:
        bed_id = str(uuid.uuid4())
        db.create_bed(bed_id, WARD_ID, p.bed_number, room_number=f"R{p.bed_number}")
        bed = db.get_ward_beds(WARD_ID)
        # link this bed to its already-admitted patient
        matching_bed = next((b for b in bed if b["bed_number"] == p.bed_number), None)
        if matching_bed:
            with db.get_db() as conn:
                conn.execute(
                    "UPDATE beds SET status='occupied', current_patient_id=? WHERE id=?",
                    (p.patient_id, matching_bed["id"]),
                )
    real_bed_id = str(uuid.uuid4())
    db.create_bed(real_bed_id, WARD_ID, "0", room_number="R0")
    with db.get_db() as conn:
        conn.execute(
            "UPDATE beds SET status='occupied', current_patient_id=? WHERE id=?",
            ("real-esp32-1", real_bed_id),
        )
    db.create_bed(str(uuid.uuid4()), WARD_ID, "7", room_number="R7", isolation_capable=True)
    db.create_bed(str(uuid.uuid4()), WARD_ID, "8", room_number="R8")

    # --- Seed the two additional demo wards (lightweight, not simulated) ---
    db.create_user(str(uuid.uuid4()), "midwife1", auth.hash_password("midwife123"),
                    "Midwife Sunethra Ranasinghe", "nurse", "ward-2", None)
    db.create_user(str(uuid.uuid4()), "medward1", auth.hash_password("medward123"),
                    "Nurse Chamila Perera", "nurse", "ward-3", None)

    for bed_num, room in [("M1", "MR1"), ("M2", "MR2"), ("M3", "MR3"), ("M4", "MR4")]:
        db.create_bed(str(uuid.uuid4()), "ward-2", bed_num, room_number=room)
    for bed_num, room in [("D1", "DR1"), ("D2", "DR2"), ("D3", "DR3"), ("D4", "DR4")]:
        db.create_bed(str(uuid.uuid4()), "ward-3", bed_num, room_number=room)

    # One demo maternity patient with a completed delivery, so the Birth
    # Register / Monthly Maternity Return aren't empty on first look.
    existing_ob_patient = db.get_ward_patients("ward-2")
    if not existing_ob_patient:
        ob_bed = next((b for b in db.get_ward_beds("ward-2") if b["bed_number"] == "M1"), None)
        if ob_bed:
            ob_patient_id = str(uuid.uuid4())
            db.admit_patient(
                ob_patient_id, "Nimali Rajapaksa", ob_bed["id"], "Post-partum observation",
                "medium", False, "Midwife Sunethra Ranasinghe", age=28,
                details={
                    "gender": "female", "admission_type": "elective",
                    "chief_complaint": "Admission for delivery",
                    "gravida": 2, "para": 1, "gestation_weeks": 39,
                },
            )
            db.create_birth_record(
                ob_patient_id, "ward-2", datetime.now(timezone.utc).date().isoformat(),
                "normal", "live_birth", 3100, 39, None, "Midwife Sunethra Ranasinghe",
                notes="Uncomplicated vaginal delivery",
            )

    asyncio.create_task(run_simulator(WARD_ID, get_active_sim_patients, process_reading, interval_seconds=3))
    print(f"[startup] Simulator running for {len(sim_patients)} patients in {WARD_ID}")
    print(f"[startup] ML mode: {'trained model' if ml_inference.is_using_real_model() else 'heuristic fallback (no trained model found yet)'}")


# --------------------------------------------------------------------
# Auth endpoints
# --------------------------------------------------------------------
class LoginPayload(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def login(payload: LoginPayload):
    user = db.get_user_by_username(payload.username)
    valid = bool(user and user.get("account_status", "active") == "active" and auth.verify_password(payload.password, user["password_hash"]))
    if not valid:
        if user:
            db.record_login(user["id"], payload.username, False)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username/password or inactive account")
    db.record_login(user["id"], payload.username, True)

    token = auth.create_access_token(
        user["id"], user["username"], user["role"], user["full_name"], user.get("specialty")
    )
    access = db.get_user_access_profile(user["id"])
    return {
        "token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "fullName": user["full_name"],
            "role": user["role"],
            "wardId": user["ward_id"],
            "specialty": user.get("specialty"),
            "positionTitle": access.get("position"),
            "department": access.get("department"),
            "unit": access.get("unit"),
            "roles": access.get("roles", [user["role"]]),
            "tools": access.get("tools", []),
            "features": access.get("features", []),
            "clinicalPrivileges": access.get("clinical_privileges", []),
        },
    }


@app.get("/api/auth/me")
def get_me(current_user: dict = Depends(auth.get_current_user)):
    access = db.get_user_access_profile(current_user["sub"])
    return {
        "id": current_user["sub"],
        "username": current_user["username"],
        "fullName": current_user["full_name"],
        "role": current_user["role"],
        "positionTitle": access.get("position"),
        "department": access.get("department"),
        "unit": access.get("unit"),
        "roles": access.get("roles", [current_user["role"]]),
        "tools": access.get("tools", []),
        "features": access.get("features", []),
        "clinicalPrivileges": access.get("clinical_privileges", []),
    }


# Hospital admin only -- concrete example of a route only one role can reach.
@app.get("/api/admin/users")
def list_users(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return db.get_all_users()


class CreateUserPayload(BaseModel):
    username: str
    password: str
    full_name: str
    role: str  # 'nurse','doctor','hospital_admin','pharmacist','radiology','pathology','mlt','reception'
    ward_id: str = WARD_ID
    specialty: Optional[str] = None  # required (validated) when role='doctor'
    license_expiry: Optional[str] = None
    employee_number: Optional[str] = None
    position_title: Optional[str] = None
    department: Optional[str] = None
    unit: Optional[str] = None
    professional_registration: Optional[str] = None
    qualification: Optional[str] = None
    phone: Optional[str] = None


@app.post("/api/admin/users")
def create_user(
    payload: CreateUserPayload,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    if payload.role not in auth.VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {', '.join(auth.VALID_ROLES)}")
    if payload.role == "doctor" and payload.specialty and payload.specialty not in auth.DOCTOR_SPECIALTIES:
        raise HTTPException(400, f"Invalid specialty. Must be one of: {', '.join(auth.DOCTOR_SPECIALTIES)}")
    existing = db.get_user_by_username(payload.username)
    if existing:
        raise HTTPException(409, f"Username '{payload.username}' already exists")

    user_id = str(uuid_module.uuid4())
    db.create_user(
        user_id, payload.username, auth.hash_password(payload.password),
        payload.full_name, payload.role, payload.ward_id,
        specialty=payload.specialty if payload.role == "doctor" else None,
    )
    if payload.role == "doctor" and payload.license_expiry:
        db.set_license_expiry(user_id, payload.license_expiry)
    db.upsert_staff_profile(user_id, payload.employee_number or f"STAFF-{user_id[:8].upper()}",
                            payload.position_title or payload.role.replace("_"," ").title(),
                            payload.department or "Unassigned", payload.unit,
                            payload.professional_registration, payload.qualification, payload.phone)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "create_user", "user", user_id, f"Created account '{payload.username}' ({payload.role})")
    return {"id": user_id, "username": payload.username, "role": payload.role}


@app.get("/api/admin/position-access")
def admin_position_access(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return [
        {
            "position": title,
            "division": division,
            **position_access_profile(title, division),
        }
        for title, division in POSITIONS
    ]


@app.get("/api/admin/summary")
def admin_summary(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    summary = db.get_ward_summary(ward_id)
    summary["ml_using_real_model"] = ml_inference.is_using_real_model()
    return summary


# --------------------------------------------------------------------
# Diagnostic reports: nurse captures/uploads a photo, server runs OCR
# via Google Cloud Vision, doctor (and nurse) can review the result.
# --------------------------------------------------------------------
REPORTS_DIR = os.path.join(os.path.dirname(__file__), "uploads", "reports")
os.makedirs(REPORTS_DIR, exist_ok=True)


@app.post("/api/patients/{patient_id}/reports")
async def upload_report(
    patient_id: str,
    file: UploadFile = File(...),
    current_user: dict = Depends(auth.require_role("nurse")),
):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")

    image_bytes = await file.read()
    ext = os.path.splitext(file.filename or "")[1] or ".jpg"
    filename = f"{uuid_module.uuid4()}{ext}"
    filepath = os.path.join(REPORTS_DIR, filename)
    with open(filepath, "wb") as f:
        f.write(image_bytes)

    report_id = db.insert_report(
        patient_id, current_user["sub"], current_user["full_name"], filepath,
    )

    # Run OCR synchronously for the demo -- simple and predictable.
    # A production build would queue this (it can take a few seconds)
    # so the upload response returns instantly.
    try:
        ocr_text = ocr_service.run_ocr(image_bytes, filename=file.filename or "report.jpg")
        db.update_report_ocr_result(report_id, ocr_text=ocr_text, status="completed")
    except ocr_service.OcrRequestError as e:
        db.update_report_ocr_result(report_id, ocr_text=None, status="failed", error=str(e))

    return db.get_report(report_id)


@app.get("/api/patients/{patient_id}/reports")
def list_reports(
    patient_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    return db.get_reports_for_patient(patient_id)


@app.get("/api/reports/{report_id}/image")
def get_report_image(
    report_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    from fastapi.responses import FileResponse
    report = db.get_report(report_id)
    if not report or not os.path.exists(report["image_path"]):
        raise HTTPException(404, "Report image not found")
    return FileResponse(report["image_path"])


# --------------------------------------------------------------------
# REST API
# --------------------------------------------------------------------
class IngestPayload(BaseModel):
    device_id: str = "ESP32-PM-001"
    session_id: Optional[str] = None
    patient_id: Optional[str] = None
    ref_no: Optional[str] = None
    mac_address: Optional[str] = None
    heart_rate: Optional[float] = None
    spo2: Optional[float] = None
    temperature: Optional[float] = None
    accel_g: Optional[float] = None
    gyro_mag: Optional[float] = None
    restless: Optional[bool] = False
    fall_detected: Optional[bool] = False
    ecg_samples: Optional[list[float]] = None
    ecg_sample_rate: int = 250
    battery_percent: Optional[float] = None
    wifi_rssi: Optional[int] = None


async def _resolve_monitor_patient(payload: IngestPayload):
    # Ward-only architecture: device assignment is authoritative. Legacy
    # OPD references are not used to start patient monitoring.
    device = db.upsert_monitor_device(
        payload.device_id, mac_address=payload.mac_address,
        battery_percent=payload.battery_percent, wifi_rssi=payload.wifi_rssi,
        ref_no=None,
    )
    session = db.get_monitor_session(payload.session_id) if payload.session_id else db.get_active_monitor_session(payload.device_id)
    if not session and payload.patient_id and not device.get("assigned_patient_id"):
        try:
            device = db.assign_monitor_device_to_patient(payload.device_id, payload.patient_id)
        except ValueError:
            pass
    if not session and device.get("assigned_patient_id"):
        try:
            session = db.start_monitor_session_patient(
                payload.device_id, device["assigned_patient_id"], started_by="ESP32"
            )
        except ValueError:
            session = None
    if not session or not session.get("patient_id"):
        return device, None, None
    patient = db.get_patient(session["patient_id"])
    if not patient or patient.get("discharged_at") or patient.get("bed_number") == "OPD":
        return device, None, None
    return device, session, session["patient_id"]


@app.post("/api/ingest")
async def ingest(payload: IngestPayload):
    device, session, patient_id = await _resolve_monitor_patient(payload)
    if not patient_id:
        return {"status": "waiting_for_assignment", "device_id": payload.device_id}

    reading = {
        "heart_rate": payload.heart_rate,
        "heart_rate_source": "live" if payload.heart_rate is not None else "unavailable",
        "spo2": payload.spo2,
        "spo2_source": "live" if payload.spo2 is not None else "unavailable",
        "temperature": payload.temperature,
        "temperature_source": "live" if payload.temperature is not None else "unavailable",
        "accel_g": payload.accel_g,
        "accel_source": "live",
        "restless": payload.restless,
        "fall_detected": payload.fall_detected,
        "systolic_bp": None,
        "systolic_bp_source": "unavailable",
        "resp_rate": None,
        "resp_rate_source": "unavailable",
    }
    await process_reading(patient_id, reading, source="live")
    if session and payload.ecg_samples:
        db.insert_ecg_samples(session["id"], payload.ecg_samples, payload.ecg_sample_rate)
        await manager.broadcast({
            "type": "ecg_update",
            "patientId": patient_id,
            "refNo": session.get("ref_no"),
            "sessionId": session["id"],
            "sampleRate": payload.ecg_sample_rate,
            "samples": payload.ecg_samples,
        })
    await manager.broadcast({"type":"device_status","deviceId":payload.device_id,"status":"online","lastSeen":datetime.now(timezone.utc).isoformat()})
    return {"status": "ok", "patient_id": patient_id, "session_id": session["id"] if session else None}


@app.get("/api/monitor/live-test-patient")
def get_live_test_patient(current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin"))):
    raise HTTPException(410, "OPD live-test monitoring has been retired. Use a ward patient.")

class MonitorAssignPayload(BaseModel):
    device_id: str
    ref_no: str

class MonitorPatientAssignPayload(BaseModel):
    device_id: str
    patient_id: str

@app.post("/api/monitor/devices/assign-patient")
def assign_monitor_patient(payload: MonitorPatientAssignPayload,
                           current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin"))):
    try:
        return db.assign_monitor_device_to_patient(payload.device_id.strip(), payload.patient_id.strip())
    except ValueError as exc:
        raise HTTPException(400, str(exc))

class MonitorPatientSessionPayload(BaseModel):
    device_id: str
    patient_id: str

@app.post("/api/monitor/sessions/start-patient")
def start_monitor_session_patient(payload: MonitorPatientSessionPayload,
                                  current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin"))):
    try:
        return db.start_monitor_session_patient(payload.device_id.strip(), payload.patient_id.strip(),
                                                current_user["full_name"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))

@app.post("/api/monitor/devices/assign")
def assign_monitor_device(payload: MonitorAssignPayload, current_user: dict = Depends(auth.require_role("doctor", "nurse", "reception", "hospital_admin"))):
    try:
        return db.assign_monitor_device(payload.device_id.strip(), payload.ref_no.strip())
    except ValueError as exc:
        raise HTTPException(404, str(exc))

class MonitorSessionPayload(BaseModel):
    device_id: str
    ref_no: str

@app.post("/api/monitor/sessions/start")
def start_monitor_session(payload: MonitorSessionPayload, current_user: dict = Depends(auth.require_role("doctor", "nurse", "reception", "hospital_admin"))):
    try:
        return db.start_monitor_session(payload.device_id.strip(), payload.ref_no.strip(), current_user["full_name"])
    except ValueError as exc:
        raise HTTPException(404, str(exc))

@app.post("/api/monitor/sessions/{session_id}/end")
def end_monitor_session(session_id: str, current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin"))):
    return db.end_monitor_session(session_id, current_user["full_name"])

@app.get("/api/monitor/session")
def get_monitor_session(ref_no: Optional[str] = None, patient_id: Optional[str] = None,
                        current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin", "icu"))):
    if ref_no:
        raise HTTPException(410, "OPD-linked monitoring is retired; use admitted patient ID.")
    if not patient_id:
        raise HTTPException(400, "patient_id is required")
    patient=db.get_patient(patient_id)
    if not patient or patient.get("bed_number")=="OPD" or patient.get("discharged_at"):
        raise HTTPException(404, "No active ward/ICU patient monitoring session found")
    with db.get_db() as conn:
        row=conn.execute("""SELECT * FROM monitoring_sessions WHERE patient_id=?
                            ORDER BY started_at DESC LIMIT 1""",(patient_id,)).fetchone()
        if not row: raise HTTPException(404, "No monitoring session found")
        return dict(row)

@app.get("/api/monitor/session/{session_id}/ecg")
def get_monitor_ecg(session_id: str, limit: int = 60, current_user: dict = Depends(auth.require_role("doctor", "nurse", "hospital_admin"))):
    return db.get_ecg_samples(session_id, min(max(limit,1),300))


@app.get("/api/wards/{ward_id}/patients")
def get_ward_patients(ward_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    patients = db.get_ward_patients(ward_id)
    for p in patients:
        p["latestVitals"] = db.get_latest_vitals(p["id"])
    return patients


@app.get("/api/patients/{patient_id}")
def get_patient_detail(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    patient["latestVitals"] = db.get_latest_vitals(patient_id)
    return patient


@app.get("/api/patients/{patient_id}/vitals")
def get_patient_vitals(patient_id: str, limit: int = 100, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_vitals_history(patient_id, limit=limit)


@app.get("/api/wards/{ward_id}/alerts")
def get_ward_alerts(ward_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_active_alerts(ward_id)


# --------------------------------------------------------------------
# Bed management & ADT (admission / discharge / transfer)
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/beds")
def get_ward_beds(ward_id: str, current_user: dict = Depends(auth.get_current_user)):
    return db.get_ward_beds(ward_id)


class AdmitPayload(BaseModel):
    name: str
    age: Optional[int] = None
    surgery_type: str = ""
    acuity_level: str = "medium"       # 'low', 'medium', 'high'
    isolation_required: bool = False
    simulate_vitals: bool = True         # spin up a stable simulated feed for this bed

    # Trimmed clinical-context fields (already sent by the quick-admit
    # form on beds.html)
    gender: Optional[str] = None
    blood_group: Optional[str] = None
    allergies: Optional[str] = None
    current_medications_at_admission: Optional[str] = None
    pre_existing_conditions: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    emergency_contact_relationship: Optional[str] = None
    admission_type: Optional[str] = None
    chief_complaint: Optional[str] = None

    # Full admission-form fields (admit.html) -- all optional so the
    # quick-admit form on beds.html can keep sending just the trimmed set.
    first_name: Optional[str] = None
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    preferred_name: Optional[str] = None
    nic: Optional[str] = None
    dob: Optional[str] = None
    legal_sex: Optional[str] = None
    gender_identity: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    marital_status: Optional[str] = None
    address: Optional[str] = None
    preferred_language: Optional[str] = None
    interpreter_needed: bool = False
    employment_status: Optional[str] = None
    employer_info: Optional[str] = None
    ec_phone_secondary: Optional[str] = None
    ec_phone_work: Optional[str] = None
    ec_address: Optional[str] = None
    referring_physician: Optional[str] = None
    attending_physician_id: Optional[str] = None
    attending_physician_name: Optional[str] = None
    advance_directive: Optional[str] = None
    past_surgeries: Optional[str] = None
    diagnosis: Optional[str] = None
    consent_to_treat: bool = False
    privacy_acknowledged: bool = False
    # Deprecated legacy field. Patient billing is not part of the government-hospital workflow.
    financial_agreement: bool = False
    signatory_name: Optional[str] = None
    signatory_relationship: Optional[str] = None

    # Maternity ward fields (only meaningful for OB admissions)
    gravida: Optional[int] = None
    para: Optional[int] = None
    edd: Optional[str] = None
    gestation_weeks: Optional[int] = None
    icd_code: Optional[str] = None


@app.post("/api/beds/{bed_id}/admit")
def admit_to_bed(
    bed_id: str,
    payload: AdmitPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    patient_id = str(uuid_module.uuid4())
    details = payload.dict(exclude={"name", "age", "surgery_type", "acuity_level", "isolation_required", "simulate_vitals"})
    success = db.admit_patient(
        patient_id, payload.name, bed_id, payload.surgery_type,
        payload.acuity_level, payload.isolation_required, current_user["full_name"],
        age=payload.age, details=details,
    )
    if not success:
        raise HTTPException(409, "That bed is not vacant.")

    if payload.simulate_vitals:
        # New simulated patients start on the 'stable' scenario --
        # a demo admit shouldn't dramatically deteriorate by default.
        from simulator import SimulatedPatient
        bed = db.get_bed(bed_id)
        SIM_PATIENTS[patient_id] = SimulatedPatient(
            patient_id=patient_id, name=payload.name, bed_number=bed["bed_number"], scenario="stable",
        )

    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "admit_patient", "patient", patient_id, f"Admitted {payload.name} to bed {bed_id}")
    return db.get_patient(patient_id)


class DischargePayload(BaseModel):
    handover_method: Optional[str] = None  # 'self','relative','consent_required','next_of_kin_notified'
    handover_notes: Optional[str] = None
    discharge_disposition: str = "home"    # 'home','death','transferred'
    death_referred_for_inquest: bool = False


@app.post("/api/patients/{patient_id}/discharge")
def discharge_patient(
    patient_id: str,
    payload: DischargePayload = DischargePayload(),
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    if payload.discharge_disposition not in ("home", "death", "transferred"):
        raise HTTPException(400, "discharge_disposition must be 'home', 'death', or 'transferred'")
    db.discharge_patient(patient_id, current_user["full_name"])
    # Ensure every completed discharge has a printable structured summary,
    # even if the doctor did not separately open the summary editor first.
    existing_summary = db.get_discharge_summary(patient_id)
    if not existing_summary:
        meds = db.get_patient_medications(patient_id)
        treatments = db.get_treatments(patient_id)
        orders = db.get_patient_orders(patient_id)
        db.save_discharge_summary(patient_id, {
            "discharge_diagnosis": patient.get("diagnosis") or patient.get("chief_complaint"),
            "hospital_course": "Inpatient stay completed; see clinical notes, ADT and investigation history.",
            "treatments_given": "\n".join(t.get("description","") for t in treatments[:20]) or "No treatment records entered.",
            "procedures_done": "See treatment/procedure record.",
            "investigations": "\n".join(f"{o.get('order_type','').upper()}: {o.get('test_name','')} — {o.get('result_text') or o.get('status','')}" for o in orders[:30]) or "No investigations recorded.",
            "medications_on_discharge": "\n".join(f"{m.get('medicine_name')} {m.get('dosage')} {m.get('route')} {m.get('frequency')}" for m in meds[:20]) or "Medication list not recorded.",
            "condition_on_discharge": "Stable / clinically appropriate for documented disposition.",
            "follow_up": "Follow-up with relevant clinic / specialist as documented by the treating team.",
            "warnings": "Return for worsening symptoms, new breathing difficulty, chest pain, collapse or other emergency symptoms.",
            "disposition": payload.discharge_disposition,
            "prepared_by": current_user["full_name"],
        })
    with db.get_db() as conn:
        conn.execute(
            """UPDATE patients SET discharge_handover_method=?, discharge_handover_notes=?,
               discharge_disposition=?, death_referred_for_inquest=? WHERE id=?""",
            (payload.handover_method, payload.handover_notes, payload.discharge_disposition,
             int(payload.death_referred_for_inquest), patient_id),
        )
    SIM_PATIENTS.pop(patient_id, None)  # stop generating vitals for a discharged patient
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "discharge_patient", "patient", patient_id, f"Discharged {patient['name']} ({payload.handover_method or 'handover not recorded'})")
    return {"status": "ok"}


class TransferPayload(BaseModel):
    to_bed_id: str
    notes: str = ""
    transfer_reason: Optional[str] = None  # e.g. 'clinical deterioration', 'isolation required', 'bed request'
    isolation_required: bool = False


@app.post("/api/patients/{patient_id}/transfer")
def transfer_patient(
    patient_id: str,
    payload: TransferPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    success = db.transfer_patient(patient_id, payload.to_bed_id, current_user["full_name"], payload.notes, payload.transfer_reason, payload.isolation_required)
    if not success:
        raise HTTPException(409, "Destination bed is not vacant.")

    # Keep the simulated feed's bed_number in sync with the move.
    if patient_id in SIM_PATIENTS:
        new_bed = db.get_bed(payload.to_bed_id)
        SIM_PATIENTS[patient_id].bed_number = new_bed["bed_number"]

    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "transfer_patient", "patient", patient_id, payload.transfer_reason)
    return {"status": "ok"}


@app.post("/api/beds/{bed_id}/mark-clean")
def mark_bed_clean(bed_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    success = db.mark_bed_clean(bed_id)
    if not success:
        raise HTTPException(409, "Bed is not currently in 'cleaning' status.")
    return {"status": "ok"}


class BedTypePayload(BaseModel):
    bed_type: str  # 'general', 'hdu', 'icu', 'isolation'


@app.post("/api/beds/{bed_id}/type")
def set_bed_type(
    bed_id: str,
    payload: BedTypePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    if payload.bed_type not in ("general", "hdu", "icu", "isolation"):
        raise HTTPException(400, "bed_type must be 'general', 'hdu', 'icu', or 'isolation'")
    db.set_bed_type(bed_id, payload.bed_type)
    return {"status": "ok"}


class BedStatePayload(BaseModel):
    state: str


@app.post("/api/beds/{bed_id}/state")
def set_bed_state(bed_id: str, payload: BedStatePayload, current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin"))):
    state = payload.state.strip().lower()
    if state not in {"vacant","reserved","cleaning","maintenance","blocked","isolation"}:
        raise HTTPException(400, "Invalid bed state")
    if not db.set_bed_state(bed_id, state):
        raise HTTPException(409, "Bed state cannot be changed while the bed has an active patient or is not in a compatible state.")
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"], "bed_state_changed", "bed", bed_id, state)
    return {"status":"ok","state":state}


@app.get("/api/wards/{ward_id}/bed-capacity")
def get_bed_capacity(ward_id: str, current_user: dict = Depends(auth.get_current_user)):
    return db.get_bed_capacity_by_type(ward_id)


@app.get("/api/wards/{ward_id}/bed-turnaround")
def get_bed_turnaround(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin", "nurse", "doctor")),
):
    return db.get_avg_bed_turnaround(ward_id)


@app.post("/api/beds/{bed_id}/reserve")
def reserve_bed(bed_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    success = db.reserve_bed(bed_id)
    if not success:
        raise HTTPException(409, "Bed is not currently vacant.")
    return {"status": "ok"}


@app.post("/api/beds/{bed_id}/unreserve")
def unreserve_bed(bed_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    success = db.unreserve_bed(bed_id)
    if not success:
        raise HTTPException(409, "Bed is not currently reserved.")
    return {"status": "ok"}


@app.get("/api/patients/{patient_id}/adt-history")
def get_adt_history(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_adt_history(patient_id)


# --------------------------------------------------------------------
# Lab / radiology orders
# --------------------------------------------------------------------
class CreateOrderPayload(BaseModel):
    order_type: str   # 'lab' or 'radiology'
    test_name: str
    priority: str = "routine"  # 'routine', 'urgent', 'stat'

    # MLT-specific
    sample_type: Optional[str] = None      # 'blood', 'urine', 'sputum', etc.
    container_type: Optional[str] = None
    is_repeat: bool = False                 # repeat/re-test flag

    # Radiology-specific
    modality: Optional[str] = None          # 'x-ray', 'ct', 'mri', 'ultrasound'
    body_region: Optional[str] = None
    contrast_required: bool = False
    contrast_contraindications: Optional[str] = None
    compare_with_date: Optional[str] = None  # "compare with study from [date]"


@app.post("/api/patients/{patient_id}/orders")
def create_order(
    patient_id: str,
    payload: CreateOrderPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    if payload.order_type not in ("lab", "radiology"):
        raise HTTPException(400, "order_type must be 'lab' or 'radiology'")
    if payload.priority not in ("routine", "urgent", "stat"):
        raise HTTPException(400, "priority must be 'routine', 'urgent', or 'stat'")

    order_id = db.create_order(
        patient_id, payload.order_type, payload.test_name, payload.priority,
        current_user["sub"], current_user["full_name"],
        sample_type=payload.sample_type, container_type=payload.container_type,
        modality=payload.modality, body_region=payload.body_region,
        contrast_required=payload.contrast_required,
        contrast_contraindications=payload.contrast_contraindications,
        is_repeat=payload.is_repeat, compare_with_date=payload.compare_with_date,
    )
    return db.get_order(order_id)


@app.get("/api/patients/{patient_id}/orders")
def list_patient_orders(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_patient_orders(patient_id)


class OrderStatusPayload(BaseModel):
    status: str  # 'ordered', 'in_progress', 'completed', 'cancelled'


@app.post("/api/orders/{order_id}/status")
def update_order_status(
    order_id: str,
    payload: OrderStatusPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.status not in ("ordered", "in_progress", "completed", "cancelled"):
        raise HTTPException(400, "Invalid status")
    db.update_order_status(order_id, payload.status)
    return db.get_order(order_id)


ORDER_RESULTS_DIR = os.path.join(os.path.dirname(__file__), "uploads", "order_results")
os.makedirs(ORDER_RESULTS_DIR, exist_ok=True)


def _check_order_result_permission(order_type: str, role: str):
    """
    Real-world mapping: nurses/doctors can always enter a result (e.g.
    a quick bedside reading); radiology staff only for radiology
    orders; pathology and MLT (medical lab technician) staff only for
    lab orders (MLT typically performs the bench work, pathology
    reviews/signs off -- both are allowed to enter results here for
    demo simplicity rather than modeling that internal handoff).
    """
    if role in ("nurse", "doctor"):
        return True
    if order_type == "radiology" and role == "radiology":
        return True
    if order_type == "lab" and role in ("pathology", "mlt"):
        return True
    return False


@app.post("/api/orders/{order_id}/result")
async def enter_order_result(
    order_id: str,
    result_text: str = Form(...),
    remarks: str = Form(""),
    is_critical: bool = Form(False),
    findings: str = Form(""),
    impression: str = Form(""),
    result_value: Optional[float] = Form(None),
    result_unit: str = Form(""),
    file: UploadFile = File(None),
    current_user: dict = Depends(auth.get_current_user),
):
    order = db.get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    if not _check_order_result_permission(order["order_type"], current_user["role"]):
        raise HTTPException(
            403,
            f"Role '{current_user['role']}' cannot enter results for {order['order_type']} orders.",
        )

    file_path = None
    if file is not None:
        image_bytes = await file.read()
        ext = os.path.splitext(file.filename or "")[1] or ".jpg"
        filename = f"{uuid_module.uuid4()}{ext}"
        file_path = os.path.join(ORDER_RESULTS_DIR, filename)
        with open(file_path, "wb") as f:
            f.write(image_bytes)

    abnormal_flag = db.enter_order_result_full(
        order_id, result_text, remarks or None, current_user["full_name"], file_path,
        findings or None, impression or None, result_value, result_unit or None,
    )
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "enter_order_result", "order", order_id, f"{order['order_type']} result for {order['test_name']}")

    # A critical *lab value* (auto-flagged against the reference range)
    # raises the same real-time alert as a manually-flagged critical result.
    if is_critical or abnormal_flag in ("critical_low", "critical_high"):
        db.mark_order_critical(order_id)
        patient = db.get_patient(order["patient_id"])
        if patient:
            reason = f"critical value ({abnormal_flag.replace('_', ' ')})" if abnormal_flag in ("critical_low", "critical_high") else "flagged critical"
            alert_id = db.insert_alert(
                order["patient_id"], "critical_result", "critical",
                f"CRITICAL {order['order_type']} result: {order['test_name']} for {patient['name']} (Bed {patient['bed_number']}) — {reason}",
            )
            await _broadcast_alert(alert_id, patient, "critical_result", "critical",
                                    f"CRITICAL {order['order_type']} result: {order['test_name']}")

    return db.get_order(order_id)


class CollectionPayload(BaseModel):
    status: str = "collected"  # 'collected' or 'received_in_lab'


@app.post("/api/orders/{order_id}/collect")
def mark_sample_collected(
    order_id: str,
    payload: CollectionPayload,
    current_user: dict = Depends(auth.require_role("nurse", "mlt", "pathology")),
):
    if payload.status not in ("collected", "received_in_lab"):
        raise HTTPException(400, "status must be 'collected' or 'received_in_lab'")
    order = db.get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    db.mark_sample_collected(order_id, current_user["full_name"], payload.status)
    return db.get_order(order_id)


@app.post("/api/orders/{order_id}/mark-performed")
def mark_order_performed(
    order_id: str,
    current_user: dict = Depends(auth.require_role("radiology")),
):
    """Radiographer/technologist marks the scan as performed, separate
    from the radiologist who later writes the report."""
    order = db.get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    if order["order_type"] != "radiology":
        raise HTTPException(400, "Only radiology orders track a 'performed by' step.")
    db.mark_order_performed(order_id, current_user["full_name"])
    return db.get_order(order_id)


@app.get("/api/orders/{order_id}/result-file")
def get_order_result_file(order_id: str, current_user: dict = Depends(auth.get_current_user)):
    from fastapi.responses import FileResponse
    order = db.get_order(order_id)
    if not order or not order.get("result_file_path") or not os.path.exists(order["result_file_path"]):
        raise HTTPException(404, "No result file for this order")
    return FileResponse(order["result_file_path"])


@app.get("/api/wards/{ward_id}/orders/queue")
def get_department_queue(
    ward_id: str,
    order_type: str,
    current_user: dict = Depends(auth.get_current_user),
):
    """A department's own queue of pending orders -- e.g. radiology
    staff see only radiology orders, pathology/MLT see only lab orders."""
    if not _check_order_result_permission(order_type, current_user["role"]):
        raise HTTPException(403, f"Role '{current_user['role']}' cannot view the {order_type} queue.")
    return db.get_department_order_queue(ward_id, order_type)


# --------------------------------------------------------------------
# Medication ordering & pharmacy management
# --------------------------------------------------------------------
class MedicationOrderPayload(BaseModel):
    medicine_name: str
    dosage: str
    route: str        # 'oral', 'IV', 'IM', 'subcutaneous', 'topical'
    frequency: str     # e.g. 'twice daily', 'q6h', 'once'
    priority: str = "routine"          # 'routine', 'urgent', 'stat'
    scheduled_times: Optional[str] = None   # comma-separated 'HH:MM', for the MAR view


@app.post("/api/patients/{patient_id}/medications")
def order_medication(
    patient_id: str,
    payload: MedicationOrderPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    if payload.priority not in ("routine", "urgent", "stat"):
        raise HTTPException(400, "priority must be 'routine', 'urgent', or 'stat'")
    order_id = db.create_medication_order(
        patient_id, payload.medicine_name, payload.dosage, payload.route, payload.frequency,
        current_user["sub"], current_user["full_name"], payload.priority, payload.scheduled_times,
    )
    return db.get_medication_order(order_id)


@app.get("/api/patients/{patient_id}/medications")
def list_patient_medications(
    patient_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "pharmacist")),
):
    return db.get_patient_medications(patient_id)


@app.get("/api/wards/{ward_id}/medications/queue")
def get_medication_queue(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    return db.get_ward_medication_queue(ward_id)


class DispensePayload(BaseModel):
    pharmacist_notes: str = ""


@app.post("/api/medications/{order_id}/dispense")
def dispense_medication(
    order_id: str,
    payload: DispensePayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    result = db.dispense_medication(order_id, current_user["full_name"], payload.pharmacist_notes or None)
    if not result["success"]:
        raise HTTPException(404, result.get("error", "Could not dispense"))
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "dispense_medication", "medication_order", order_id, None)
    return {"status": "ok", "warning": result.get("warning")}


@app.post("/api/medications/{order_id}/administer")
def administer_medication(
    order_id: str,
    current_user: dict = Depends(auth.require_role("nurse")),
):
    success = db.administer_medication(order_id, current_user["full_name"])
    if not success:
        raise HTTPException(409, "Medication must be 'dispensed' before it can be administered.")
    return {"status": "ok"}


@app.post("/api/medications/{order_id}/discontinue")
def discontinue_medication(
    order_id: str,
    current_user: dict = Depends(auth.require_role("doctor", "pharmacist")),
):
    db.discontinue_medication(order_id)
    return {"status": "ok"}


@app.get("/api/wards/{ward_id}/inventory")
def get_inventory(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("pharmacist", "hospital_admin")),
):
    return db.get_ward_inventory(ward_id)


class InventoryItemPayload(BaseModel):
    medicine_name: str
    quantity_on_hand: int
    unit: str = "units"
    reorder_threshold: int = 10
    reorder_quantity: Optional[int] = None  # bin-card standard reorder quantity, alongside the reorder level
    expiry_date: Optional[str] = None   # 'YYYY-MM-DD'
    batch_number: Optional[str] = None
    is_controlled_substance: bool = False


@app.post("/api/wards/{ward_id}/inventory")
def upsert_inventory(
    ward_id: str,
    payload: InventoryItemPayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    item_id = db.upsert_inventory_item(
        ward_id, payload.medicine_name, payload.quantity_on_hand, payload.unit,
        payload.reorder_threshold, payload.reorder_quantity,
    )
    if payload.expiry_date or payload.batch_number:
        db.update_inventory_expiry(item_id, payload.expiry_date, payload.batch_number)
    db.set_controlled_substance(item_id, payload.is_controlled_substance)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Specialist referrals
# --------------------------------------------------------------------
class ReferralPayload(BaseModel):
    specialty: str
    reason: str = ""


@app.post("/api/patients/{patient_id}/referrals")
def create_referral(
    patient_id: str,
    payload: ReferralPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    if payload.specialty not in auth.DOCTOR_SPECIALTIES:
        raise HTTPException(400, f"Invalid specialty. Must be one of: {', '.join(auth.DOCTOR_SPECIALTIES)}")
    referral_id = db.create_referral(patient_id, payload.specialty, payload.reason, current_user["sub"], current_user["full_name"])
    return db.get_referral(referral_id)


@app.get("/api/patients/{patient_id}/referrals")
def list_patient_referrals(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_patient_referrals(patient_id)


@app.get("/api/wards/{ward_id}/referrals/pending")
def get_pending_referrals(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    """A specialist doctor's own referral queue, filtered to their specialty."""
    specialty = current_user.get("specialty")
    if not specialty:
        return []
    return db.get_pending_referrals_for_specialty(ward_id, specialty)


@app.get("/api/doctors/me/referrals")
def get_my_accepted_referrals(current_user: dict = Depends(auth.require_role("doctor"))):
    return db.get_accepted_referrals_for_doctor(current_user["sub"])


@app.post("/api/referrals/{referral_id}/accept")
def accept_referral(referral_id: str, current_user: dict = Depends(auth.require_role("doctor"))):
    success = db.accept_referral(referral_id, current_user["sub"], current_user["full_name"])
    if not success:
        raise HTTPException(409, "Referral is not in a pending state.")
    return {"status": "ok"}


class CompleteReferralPayload(BaseModel):
    consultant_notes: str


@app.post("/api/referrals/{referral_id}/complete")
def complete_referral(
    referral_id: str,
    payload: CompleteReferralPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    db.complete_referral(referral_id, payload.consultant_notes)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Doctors directory (for attending-physician assignment) & task list
# --------------------------------------------------------------------
@app.get("/api/doctors")
def list_doctors(current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_all_doctors()


@app.get("/api/nurses")
def list_nurses(ward_id: str = WARD_ID, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_all_nurses(ward_id)


@app.get("/api/wards/{ward_id}/search")
def search_patients(
    ward_id: str,
    q: str,
    current_user: dict = Depends(auth.get_current_user),
):
    if len(q.strip()) < 2:
        return []
    return db.search_patients(ward_id, q.strip())


class AssignNursePayload(BaseModel):
    nurse_id: str
    nurse_name: str


@app.post("/api/patients/{patient_id}/assigned-nurse")
def set_assigned_nurse(
    patient_id: str,
    payload: AssignNursePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    db.assign_nurse(patient_id, payload.nurse_id, payload.nurse_name)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "assign_nurse", "patient", patient_id, f"Assigned {payload.nurse_name}")
    return {"status": "ok"}


@app.get("/api/doctors/me/tasks")
def get_my_tasks(ward_id: str = WARD_ID, current_user: dict = Depends(auth.require_role("doctor"))):
    """A doctor's personal worklist: their patients + their own pending orders."""
    return db.get_doctor_task_list(current_user["sub"], ward_id)


@app.get("/api/nurses/me/tasks")
def get_nurse_tasks(ward_id: str = WARD_ID, current_user: dict = Depends(auth.require_role("nurse"))):
    """
    A nurse's worklist: patients whose vitals haven't been checked
    recently, scheduled medication doses due now or overdue, and their
    assigned patients.
    """
    return db.get_nurse_tasks(ward_id, nurse_id=current_user["sub"])


class AttendingPhysicianPayload(BaseModel):
    physician_id: str
    physician_name: str


@app.post("/api/patients/{patient_id}/attending-physician")
def set_attending_physician(
    patient_id: str,
    payload: AttendingPhysicianPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    db.set_attending_physician(patient_id, payload.physician_id, payload.physician_name)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Clinical notes (progress/SOAP notes, nursing notes, handovers) and
# the doctor-facing diagnosis / discharge-summary fields
# --------------------------------------------------------------------
class ClinicalNotePayload(BaseModel):
    note_type: str = "progress"  # 'progress' (SOAP), 'nursing', 'handover'
    subjective: Optional[str] = None
    objective: Optional[str] = None
    assessment: Optional[str] = None
    plan: Optional[str] = None
    content: Optional[str] = None


@app.post("/api/patients/{patient_id}/notes")
def create_note(
    patient_id: str,
    payload: ClinicalNotePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.note_type not in ("progress", "nursing", "handover"):
        raise HTTPException(400, "note_type must be 'progress', 'nursing', or 'handover'")
    note_id = db.create_clinical_note(
        patient_id, current_user["sub"], current_user["full_name"], current_user["role"],
        payload.note_type, payload.subjective, payload.objective, payload.assessment, payload.plan, payload.content,
    )
    return {"id": note_id}


@app.get("/api/patients/{patient_id}/notes")
def list_notes(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_patient_notes(patient_id)


class DiagnosisPayload(BaseModel):
    diagnosis: str
    icd_code: Optional[str] = None


@app.post("/api/patients/{patient_id}/diagnosis")
def update_diagnosis(
    patient_id: str,
    payload: DiagnosisPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    db.update_patient_diagnosis(patient_id, payload.diagnosis)
    if payload.icd_code:
        with db.get_db() as conn:
            conn.execute("UPDATE patients SET icd_code=? WHERE id=?", (payload.icd_code, patient_id))
    # Surface a possible notifiable-disease match so the frontend can
    # prompt the doctor/nurse to file a notification -- this doesn't
    # notify automatically, since who to notify depends on judgment.
    match = db.match_notifiable_disease(payload.diagnosis)
    return {"status": "ok", "notifiable_disease_match": match}


class DischargeSummaryPayload(BaseModel):
    discharge_summary: str


@app.post("/api/patients/{patient_id}/discharge-summary")
def update_discharge_summary(
    patient_id: str,
    payload: DischargeSummaryPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    db.update_discharge_summary(patient_id, payload.discharge_summary)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Manual (spot-check) vitals entry -- for patients not on the
# continuous simulated/live feed, matching real intermittent-obs rounds.
# --------------------------------------------------------------------
class ManualVitalsPayload(BaseModel):
    heart_rate: Optional[float] = None
    spo2: Optional[float] = None
    resp_rate: Optional[float] = None
    temperature: Optional[float] = None
    systolic_bp: Optional[float] = None


@app.post("/api/patients/{patient_id}/vitals/manual")
async def record_manual_vitals(
    patient_id: str,
    payload: ManualVitalsPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    reading = {
        "heart_rate": payload.heart_rate, "heart_rate_source": "manual",
        "spo2": payload.spo2, "spo2_source": "manual",
        "resp_rate": payload.resp_rate, "resp_rate_source": "manual",
        "temperature": payload.temperature, "temperature_source": "manual",
        "systolic_bp": payload.systolic_bp, "systolic_bp_source": "manual",
    }
    await process_reading(patient_id, reading, source="manual")
    return db.get_latest_vitals(patient_id)


# --------------------------------------------------------------------
# Medication Administration Record (MAR)
# --------------------------------------------------------------------
class SchedulePayload(BaseModel):
    scheduled_times: str  # comma-separated 'HH:MM'


@app.post("/api/medications/{order_id}/schedule")
def set_medication_schedule(
    order_id: str,
    payload: SchedulePayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    db.set_medication_schedule(order_id, payload.scheduled_times)
    return {"status": "ok"}


class MarLogPayload(BaseModel):
    status: str  # 'given' or 'missed'
    scheduled_time: Optional[str] = None
    notes: Optional[str] = None


@app.post("/api/medications/{order_id}/mar-log")
def log_mar_entry(
    order_id: str,
    payload: MarLogPayload,
    current_user: dict = Depends(auth.require_role("nurse")),
):
    if payload.status not in ("given", "missed"):
        raise HTTPException(400, "status must be 'given' or 'missed'")
    order = db.get_medication_order(order_id)
    if not order:
        raise HTTPException(404, "Medication order not found")
    db.log_medication_administration(
        order_id, order["patient_id"], payload.status, current_user["full_name"],
        payload.scheduled_time, payload.notes,
    )
    return {"status": "ok"}


@app.get("/api/patients/{patient_id}/mar")
def get_patient_mar(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_patient_mar(patient_id)


# --------------------------------------------------------------------
# Nursing risk screens (fall risk, pressure ulcer)
# --------------------------------------------------------------------
class RiskAssessmentPayload(BaseModel):
    assessment_type: str  # 'fall_risk' or 'pressure_ulcer'
    score: int
    risk_level: str        # 'low', 'medium', 'high'


@app.post("/api/patients/{patient_id}/risk-assessments")
def create_risk_assessment(
    patient_id: str,
    payload: RiskAssessmentPayload,
    current_user: dict = Depends(auth.require_role("nurse")),
):
    if payload.assessment_type not in ("fall_risk", "pressure_ulcer"):
        raise HTTPException(400, "assessment_type must be 'fall_risk' or 'pressure_ulcer'")
    if payload.risk_level not in ("low", "medium", "high"):
        raise HTTPException(400, "risk_level must be 'low', 'medium', or 'high'")
    assessment_id = db.create_risk_assessment(patient_id, payload.assessment_type, payload.score, payload.risk_level, current_user["full_name"])
    return {"id": assessment_id}


@app.get("/api/patients/{patient_id}/risk-assessments")
def list_risk_assessments(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_patient_risk_assessments(patient_id)


# --------------------------------------------------------------------
# Wound / pressure-ulcer assessment chart
# --------------------------------------------------------------------
class WoundAssessmentPayload(BaseModel):
    location: str
    stage: Optional[str] = None
    length_cm: Optional[float] = None
    width_cm: Optional[float] = None
    drainage: Optional[str] = None
    dressing_applied: Optional[str] = None
    notes: Optional[str] = None


@app.post("/api/patients/{patient_id}/wound-assessments")
def create_wound_assessment(
    patient_id: str,
    payload: WoundAssessmentPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    assessment_id = db.create_wound_assessment(
        patient_id, payload.location, payload.stage, payload.length_cm, payload.width_cm,
        payload.drainage, payload.dressing_applied, payload.notes, current_user["full_name"],
    )
    return {"id": assessment_id}


@app.get("/api/patients/{patient_id}/wound-assessments")
def list_wound_assessments(patient_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_wound_assessments(patient_id)


# --------------------------------------------------------------------
# Fluid balance (intake / output) chart
# --------------------------------------------------------------------
class FluidEntryPayload(BaseModel):
    entry_type: str   # 'intake' or 'output'
    category: str      # intake: 'oral','iv','other'; output: 'urine','drain','vomit','other'
    volume_ml: float


@app.post("/api/patients/{patient_id}/fluid-balance")
def create_fluid_entry(
    patient_id: str,
    payload: FluidEntryPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.entry_type not in ("intake", "output"):
        raise HTTPException(400, "entry_type must be 'intake' or 'output'")
    if payload.volume_ml <= 0:
        raise HTTPException(400, "volume_ml must be positive")
    entry_id = db.create_fluid_entry(patient_id, payload.entry_type, payload.category, payload.volume_ml, current_user["full_name"])
    return {"id": entry_id}


@app.get("/api/patients/{patient_id}/fluid-balance")
def get_fluid_balance(
    patient_id: str,
    since_hours: int = 24,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    return db.get_fluid_balance(patient_id, since_hours)


# --------------------------------------------------------------------
# Hospital admin: audit log & staff duty roster
# --------------------------------------------------------------------
@app.get("/api/admin/audit-log")
def get_audit_log(
    limit: int = 200,
    action: Optional[str] = None,
    actor_name: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_audit_log(limit=limit, action=action, actor_name=actor_name)


@app.get("/api/admin/low-stock")
def get_low_stock(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    """Hospital-wide (currently single-ward) low-stock + expiring-soon widget."""
    return db.get_low_stock_and_expiring(ward_id)


@app.get("/api/admin/adt-summary")
def get_adt_summary(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_adt_summary_today(ward_id)


@app.get("/api/admin/isolation-usage")
def get_isolation_usage(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_isolation_bed_usage(ward_id)


@app.get("/api/admin/staffing-ratios")
def get_staffing_ratios(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_staffing_ratios(ward_id)


@app.get("/api/admin/referral-tat")
def get_referral_tat(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_referral_tat(ward_id)


@app.get("/api/admin/credentials-expiring")
def get_credentials_expiring(
    within_days: int = 60,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_doctor_credentials(within_days)


@app.get("/api/admin/length-of-stay")
def get_length_of_stay(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_average_length_of_stay(ward_id)


@app.get("/api/admin/readmission-rate")
def get_readmission_rate(
    ward_id: str = WARD_ID,
    within_days: int = 30,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_readmission_rate(ward_id, within_days)


@app.get("/api/admin/alert-response-stats")
def get_alert_response_stats(
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_alert_response_stats(ward_id)


# --------------------------------------------------------------------
# Multi-ward registry
# --------------------------------------------------------------------
@app.get("/api/wards")
def list_wards(current_user: dict = Depends(auth.get_current_user)):
    return db.get_all_wards()


class CreateWardPayload(BaseModel):
    name: str
    ward_type: str = "general"          # 'general','surgical','medical','maternity','pediatric','icu'
    institution_type: str = "small_dh"  # 'large_dh','small_dh','pu','rh'
    bed_count: int = 6


@app.post("/api/admin/wards")
def create_ward(
    payload: CreateWardPayload,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    if payload.ward_type not in ("general", "surgical", "medical", "maternity", "pediatric", "icu"):
        raise HTTPException(400, "Invalid ward_type")
    if payload.institution_type not in ("large_dh", "small_dh", "pu", "rh"):
        raise HTTPException(400, "Invalid institution_type")
    ward_id = f"ward-{str(uuid_module.uuid4())[:8]}"
    db.create_ward(ward_id, payload.name, payload.ward_type, payload.institution_type)
    for i in range(1, payload.bed_count + 1):
        db.create_bed(str(uuid_module.uuid4()), ward_id, str(i), room_number=f"R{i}")
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "create_ward", "ward", ward_id, f"Created '{payload.name}' ({payload.ward_type}, {payload.bed_count} beds)")
    return {"id": ward_id}


@app.get("/api/wards/{ward_id}/staffing-norm-compliance")
def get_staffing_norm_compliance(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin", "nurse", "doctor")),
):
    return db.get_staffing_norm_compliance(ward_id)


@app.get("/api/reference/icd-codes")
def list_icd_codes(current_user: dict = Depends(auth.require_role("doctor"))):
    return db.get_icd_codes()


# --------------------------------------------------------------------
# Notifiable disease workflow
# --------------------------------------------------------------------
@app.get("/api/reference/notifiable-diseases")
def list_notifiable_diseases(current_user: dict = Depends(auth.get_current_user)):
    return db.get_notifiable_diseases()


class DiseaseNotificationPayload(BaseModel):
    disease_name: str
    notified_to: str  # 'MOH','RE','DPDHS','DDG(PHS)','STD/AIDS programme'
    notes: Optional[str] = None


@app.post("/api/patients/{patient_id}/notify-disease")
def notify_disease(
    patient_id: str,
    payload: DiseaseNotificationPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    notification_id = db.create_disease_notification(
        patient_id, patient["ward_id"], payload.disease_name, current_user["full_name"], payload.notified_to, payload.notes
    )
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "notify_disease", "patient", patient_id, f"{payload.disease_name} -> {payload.notified_to}")
    return {"id": notification_id}


@app.get("/api/wards/{ward_id}/disease-notifications")
def list_disease_notifications(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    return db.get_disease_notifications(ward_id)


# --------------------------------------------------------------------
# Medico-legal case flagging
# --------------------------------------------------------------------
class MedicoLegalCasePayload(BaseModel):
    case_type: str  # 'mlr_exam','postmortem','dying_declaration','police_custody_death'
    conflict_of_interest: bool = False
    referred_to: Optional[str] = None
    reason: Optional[str] = None
    notes: Optional[str] = None


@app.post("/api/patients/{patient_id}/medico-legal")
def create_medico_legal_case(
    patient_id: str,
    payload: MedicoLegalCasePayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    if payload.case_type not in ("mlr_exam", "postmortem", "dying_declaration", "police_custody_death"):
        raise HTTPException(400, "Invalid case_type")
    if (payload.conflict_of_interest or payload.case_type == "police_custody_death") and not payload.referred_to:
        raise HTTPException(400, "referred_to is required for a conflict-of-interest or police-custody case (must go to another institution's MO)")
    case_id = db.create_medico_legal_case(
        patient_id, payload.case_type, payload.conflict_of_interest, payload.referred_to,
        payload.reason, payload.notes, current_user["full_name"],
    )
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "medico_legal_case", "patient", patient_id, payload.case_type)
    return {"id": case_id}


@app.get("/api/wards/{ward_id}/medico-legal")
def list_medico_legal_cases(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("doctor", "hospital_admin")),
):
    return db.get_medico_legal_cases(ward_id)


# --------------------------------------------------------------------
# Adverse Drug Reaction reporting
# --------------------------------------------------------------------
class AdrPayload(BaseModel):
    medicine_name: str
    batch_number: Optional[str] = None
    manufacturer: Optional[str] = None
    reaction_description: str
    severity: str = "moderate"  # 'mild','moderate','severe'


@app.post("/api/patients/{patient_id}/adverse-drug-reaction")
def report_adr(
    patient_id: str,
    payload: AdrPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "pharmacist")),
):
    if payload.severity not in ("mild", "moderate", "severe"):
        raise HTTPException(400, "severity must be 'mild', 'moderate', or 'severe'")
    adr_id = db.create_adr(
        patient_id, payload.medicine_name, payload.batch_number, payload.manufacturer,
        payload.reaction_description, payload.severity, current_user["full_name"],
    )
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "report_adr", "patient", patient_id, f"{payload.medicine_name} ({payload.severity})")
    return {"id": adr_id}


@app.get("/api/wards/{ward_id}/adverse-drug-reactions")
def list_adrs(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "pharmacist", "hospital_admin")),
):
    return db.get_adrs(ward_id)


# --------------------------------------------------------------------
# Sterilization chart (CSSD)
# --------------------------------------------------------------------
class SterilizationPayload(BaseModel):
    equipment: str
    method: str = "autoclave"  # 'autoclave','boiling','chemical'
    batch_number: Optional[str] = None
    cycle_confirmed: bool = True


@app.post("/api/wards/{ward_id}/sterilization")
def log_sterilization(
    ward_id: str,
    payload: SterilizationPayload,
    current_user: dict = Depends(auth.require_role("nurse", "mlt")),
):
    log_id = db.log_sterilization(
        ward_id, payload.equipment, payload.method, payload.batch_number,
        payload.cycle_confirmed, current_user["full_name"],
    )
    return {"id": log_id}


@app.get("/api/wards/{ward_id}/sterilization")
def get_sterilization_log(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "mlt", "hospital_admin")),
):
    return db.get_sterilization_log(ward_id)


# --------------------------------------------------------------------
# Essential Drugs List compliance
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/essential-drugs-missing")
def get_essential_drugs_missing(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("pharmacist", "hospital_admin")),
):
    return db.get_essential_drugs_missing(ward_id)


# --------------------------------------------------------------------
# Supervision checklist
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/supervision-checklist")
def get_supervision_status(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_supervision_status(ward_id)


class SupervisionCheckPayload(BaseModel):
    item_id: str
    notes: Optional[str] = None


@app.post("/api/wards/{ward_id}/supervision-checklist/complete")
def complete_supervision_check(
    ward_id: str,
    payload: SupervisionCheckPayload,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    log_id = db.log_supervision_check(payload.item_id, ward_id, current_user["full_name"], payload.notes)
    return {"id": log_id}


# --------------------------------------------------------------------
# Birth register + Monthly Maternity Return
# --------------------------------------------------------------------
class BirthRecordPayload(BaseModel):
    delivery_date: str  # 'YYYY-MM-DD'
    delivery_type: str  # 'normal','assisted','lscs'
    outcome: str         # 'live_birth','still_birth'
    birth_weight_g: Optional[float] = None
    gestation_weeks: Optional[int] = None
    twin_group: Optional[int] = None
    notes: Optional[str] = None


@app.post("/api/patients/{patient_id}/birth-record")
def create_birth_record(
    patient_id: str,
    payload: BirthRecordPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.delivery_type not in ("normal", "assisted", "lscs"):
        raise HTTPException(400, "Invalid delivery_type")
    if payload.outcome not in ("live_birth", "still_birth"):
        raise HTTPException(400, "Invalid outcome")
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    record_id = db.create_birth_record(
        patient_id, patient["ward_id"], payload.delivery_date, payload.delivery_type, payload.outcome,
        payload.birth_weight_g, payload.gestation_weeks, payload.twin_group, current_user["full_name"], payload.notes,
    )
    return {"id": record_id}


@app.get("/api/wards/{ward_id}/birth-register")
def list_birth_records(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    return db.get_birth_records(ward_id)


@app.get("/api/wards/{ward_id}/maternity-return")
def get_maternity_return(
    ward_id: str,
    year: int,
    month: int,
    current_user: dict = Depends(auth.require_role("hospital_admin", "nurse", "doctor")),
):
    return db.get_monthly_maternity_return(ward_id, year, month)


# --------------------------------------------------------------------
# BHT renewal reminder & annual bed/staff return
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/bht-renewal-due")
def get_bht_renewal_due(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    return db.get_bht_renewal_due(ward_id)


@app.get("/api/wards/{ward_id}/annual-return")
def get_annual_return(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_annual_bed_staff_return(ward_id)


# --------------------------------------------------------------------
# Quality indicator tabulation (Annexure I format)
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/quality-indicators")
def get_quality_indicators(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_quality_indicators(ward_id)


# --------------------------------------------------------------------
# OPD (Outpatient Department) module
# --------------------------------------------------------------------
class OpdRegisterPayload(BaseModel):
    patient_name: str
    patient_age: Optional[int] = None
    patient_gender: Optional[str] = None
    dob: Optional[str] = None
    nic: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    visit_type: str = "first_visit"
    is_fever_case: bool = False
    chief_complaint: Optional[str] = None
    department: str = "general_medicine"


@app.post("/api/wards/{ward_id}/opd/register")
def register_opd_visit(
    ward_id: str,
    payload: OpdRegisterPayload,
    current_user: dict = Depends(auth.require_role("reception")),
):
    if payload.visit_type not in ("first_visit", "subsequent_visit"):
        raise HTTPException(400, "visit_type must be 'first_visit' or 'subsequent_visit'")
    if not payload.patient_name.strip():
        raise HTTPException(400, "Patient name is required")
    result = db.create_opd_visit(
        ward_id, payload.patient_name.strip(), payload.patient_age, payload.patient_gender,
        payload.nic.strip() if payload.nic else None, payload.phone, payload.visit_type,
        payload.is_fever_case, payload.chief_complaint, current_user["full_name"],
        payload.department, payload.address, payload.dob, current_user["sub"],
    )
    return result


@app.get("/api/wards/{ward_id}/opd/queue")
def get_opd_queue(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("doctor", "hospital_admin", "nurse")),
):
    department = current_user.get("specialty") if current_user.get("role") == "doctor" else None
    return db.get_opd_queue(ward_id, department)


@app.get("/api/opd/reference/{ref_no}")
def get_opd_by_reference(
    ref_no: str,
    current_user: dict = Depends(auth.require_role("doctor", "hospital_admin", "reception", "nurse", "dispatcher", "receiving_nurse")),
):
    visit = db.get_opd_by_ref(ref_no.strip())
    if not visit:
        raise HTTPException(404, "OPD reference number not found")
    if current_user.get("role") == "doctor" and current_user.get("specialty") != visit.get("department"):
        raise HTTPException(403, "This OPD visit belongs to another department")
    return visit


@app.get("/api/wards/{ward_id}/opd/search")
def search_opd(
    ward_id: str,
    query: Optional[str] = None,
    nic: Optional[str] = None,
    date: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("doctor", "hospital_admin", "reception", "nurse")),
):
    results = db.search_opd_visits(query=query, nic=nic, date_str=date, ward_id=ward_id)
    if current_user.get("role") == "doctor":
        results = [r for r in results if r.get("department") == current_user.get("specialty")]
    return results


class OpdConsultationPayload(BaseModel):
    diagnosis: Optional[str] = None
    prescription: Optional[str] = None
    notes: Optional[str] = None
    referral: Optional[str] = None
    admission_decision: Optional[str] = None
    vitals: Optional[dict] = None


@app.post("/api/opd/reference/{ref_no}/consultation")
def save_opd_consultation(
    ref_no: str,
    payload: OpdConsultationPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    visit = db.get_opd_by_ref(ref_no.strip())
    if not visit:
        raise HTTPException(404, "OPD reference number not found")
    department = current_user.get("specialty")
    if visit.get("department") != department:
        raise HTTPException(403, "Doctor department does not match this OPD visit")
    if payload.admission_decision not in (None, "discharged", "admitted", "referred"):
        raise HTTPException(400, "admission_decision must be discharged, admitted, referred, or blank")
    try:
        return db.save_opd_consultation(
            ref_no.strip(), current_user["sub"], current_user["full_name"], department,
            payload.diagnosis, payload.prescription, payload.notes, payload.referral,
            payload.admission_decision, payload.vitals,
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(404, str(exc))


class OpdSeenPayload(BaseModel):
    diagnosis: Optional[str] = None
    icd_code: Optional[str] = None


@app.post("/api/opd/{visit_id}/seen")
def mark_opd_seen(
    visit_id: str,
    payload: OpdSeenPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    visit = db.get_opd_visit(visit_id)
    if not visit:
        raise HTTPException(404, "OPD visit not found")
    if visit.get("department") != current_user.get("specialty"):
        raise HTTPException(403, "This OPD visit belongs to another department")
    db.see_opd_patient(visit_id, current_user["sub"], current_user["full_name"], payload.diagnosis, payload.icd_code)
    return db.get_opd_visit(visit_id)


class OpdDisposalPayload(BaseModel):
    disposal: str
    disposal_bed_id: Optional[str] = None
    disposal_notes: Optional[str] = None


@app.post("/api/opd/{visit_id}/dispose")
def dispose_opd_visit(
    visit_id: str,
    payload: OpdDisposalPayload,
    current_user: dict = Depends(auth.require_role("doctor", "reception", "nurse")),
):
    if payload.disposal not in ("discharged", "admitted", "referred"):
        raise HTTPException(400, "disposal must be 'discharged', 'admitted', or 'referred'")
    visit = db.get_opd_visit(visit_id)
    if not visit:
        raise HTTPException(404, "OPD visit not found")
    if current_user.get("role") == "doctor" and visit.get("department") != current_user.get("specialty"):
        raise HTTPException(403, "This OPD visit belongs to another department")
    db.dispose_opd_visit(visit_id, payload.disposal, payload.disposal_bed_id, payload.disposal_notes)
    return db.get_opd_visit(visit_id)


@app.get("/api/wards/{ward_id}/opd/register-view")
def get_opd_register_view(
    ward_id: str,
    date: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("reception", "doctor", "hospital_admin", "nurse")),
):
    rows = db.get_opd_register(ward_id, date)
    if current_user.get("role") == "doctor":
        rows = [r for r in rows if r.get("department") == current_user.get("specialty")]
    return rows


@app.get("/api/wards/{ward_id}/opd/daily-summary")
def get_opd_daily_summary(
    ward_id: str,
    date: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("reception", "doctor", "hospital_admin", "nurse")),
):
    summary = db.get_opd_daily_summary(ward_id, date)
    return summary


@app.get("/api/wards/{ward_id}/opd/quarterly-return")
def get_opd_quarterly_return(
    ward_id: str,
    year: int,
    quarter: int,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    if quarter not in (1, 2, 3, 4):
        raise HTTPException(400, "quarter must be 1-4")
    return db.get_opd_quarterly_return(ward_id, year, quarter)


# --------------------------------------------------------------------
# Ambulance automation / inter-hospital transfer module
# --------------------------------------------------------------------
class TransferRequestPayload(BaseModel):
    ref_no: str
    reason: str
    urgency: str = "routine"
    required_care_level: str = "general"
    destination_hospital: str
    destination_contact: Optional[str] = None
    pickup_location: str
    destination_location: Optional[str] = None
    patient_summary: Optional[str] = None


@app.post("/api/transfers")
def create_transfer_request(
    payload: TransferRequestPayload,
    current_user: dict = Depends(auth.require_role("doctor")),
):
    if payload.urgency not in ("critical", "urgent", "routine"):
        raise HTTPException(400, "Invalid urgency")
    if payload.required_care_level not in ("ICU", "general", "neonatal", "HDU", "basic"):
        raise HTTPException(400, "Invalid required care level")
    visit = db.get_opd_by_ref(payload.ref_no.strip())
    if not visit:
        raise HTTPException(404, "Linked OPD reference number not found")
    if visit.get("department") != current_user.get("specialty"):
        raise HTTPException(403, "Doctor department does not match the linked OPD visit")
    return db.create_transfer_request({
        **payload.model_dump(), "ref_no": payload.ref_no.strip(), "patient_id": visit.get("patient_id"),
        "requesting_doctor_id": current_user["sub"], "requesting_doctor_name": current_user["full_name"],
    })


@app.get("/api/transfers")
def list_transfers(
    status_filter: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("doctor", "dispatcher", "ambulance_crew", "receiving_nurse", "hospital_admin")),
):
    return db.list_transfer_requests(status_filter)


@app.get("/api/transfers/{transfer_id}")
def transfer_detail(
    transfer_id: str,
    current_user: dict = Depends(auth.require_role("doctor", "dispatcher", "ambulance_crew", "receiving_nurse", "hospital_admin")),
):
    item=db.get_transfer(transfer_id)
    if not item: raise HTTPException(404,"Transfer not found")
    return item


class AmbulancePayload(BaseModel):
    vehicle_number: str
    ambulance_type: str = "basic"
    crew_name: Optional[str] = None
    crew_phone: Optional[str] = None


@app.post("/api/ambulances")
def create_ambulance(payload: AmbulancePayload, current_user: dict = Depends(auth.require_role("hospital_admin", "dispatcher"))):
    if payload.ambulance_type not in ("basic", "ICU", "neonatal", "HDU"):
        raise HTTPException(400,"Invalid ambulance type")
    try: return db.create_ambulance(payload.vehicle_number, payload.ambulance_type, payload.crew_name, payload.crew_phone)
    except Exception as exc: raise HTTPException(409, str(exc))


@app.get("/api/ambulances")
def list_ambulances(current_user: dict = Depends(auth.require_role("doctor", "dispatcher", "ambulance_crew", "hospital_admin"))):
    return db.list_ambulances()


class DispatchPayload(BaseModel):
    ambulance_id: str
    eta_minutes: Optional[int] = None


@app.get("/api/transfers/{transfer_id}/match-ambulance")
def match_ambulance(transfer_id: str, current_user: dict = Depends(auth.require_role("dispatcher"))):
    item = db.get_transfer(transfer_id)
    if not item:
        raise HTTPException(404, "Transfer not found")
    ambulance = db.recommend_ambulance(item.get("required_care_level"))
    if not ambulance:
        raise HTTPException(404, "No suitable available ambulance")
    return ambulance


@app.post("/api/transfers/{transfer_id}/dispatch")
def dispatch_transfer(transfer_id: str, payload: DispatchPayload, current_user: dict = Depends(auth.require_role("dispatcher"))):
    try: return db.dispatch_transfer(transfer_id, payload.ambulance_id, payload.eta_minutes)
    except ValueError as exc: raise HTTPException(400,str(exc))


class TrackingPayload(BaseModel):
    latitude: float
    longitude: float
    status: Optional[str] = None


@app.post("/api/transfers/{transfer_id}/tracking")
def update_transfer_tracking(transfer_id: str, payload: TrackingPayload, current_user: dict = Depends(auth.require_role("ambulance_crew", "dispatcher"))):
    return db.update_transfer_location(transfer_id, payload.latitude, payload.longitude, payload.status)


class BedAvailabilityPayload(BaseModel):
    confirmed: bool


@app.post("/api/transfers/{transfer_id}/bed-availability")
def update_bed_availability(transfer_id: str, payload: BedAvailabilityPayload, current_user: dict = Depends(auth.require_role("receiving_nurse", "hospital_admin"))):
    return db.set_transfer_bed_status(transfer_id, payload.confirmed)


class HandoverPayload(BaseModel):
    crew_signed_by: str
    receiving_signed_by: str
    patient_condition: Optional[str] = None
    handover_notes: Optional[str] = None


@app.post("/api/transfers/{transfer_id}/handover")
def complete_transfer(transfer_id: str, payload: HandoverPayload, current_user: dict = Depends(auth.require_role("ambulance_crew", "receiving_nurse"))):
    return db.complete_transfer(transfer_id, payload.crew_signed_by, payload.receiving_signed_by, payload.patient_condition, payload.handover_notes)


# --------------------------------------------------------------------
# IMMR (quarterly) + Inpatient Disease Register
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/immr")
def get_immr(
    ward_id: str,
    year: int,
    quarter: int,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    if quarter not in (1, 2, 3, 4):
        raise HTTPException(400, "quarter must be 1-4")
    return db.get_immr(ward_id, year, quarter)


@app.get("/api/wards/{ward_id}/inpatient-disease-register")
def get_inpatient_disease_register(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_inpatient_disease_register(ward_id)


# --------------------------------------------------------------------
# HAI (Hospital-Acquired Infection) surveillance
# --------------------------------------------------------------------
class HaiCasePayload(BaseModel):
    infection_type: str  # 'surgical_site','urinary_tract','respiratory','bloodstream','other'
    onset_date: str
    surveillance_method: str  # 'lab_based' or 'clinical_based'
    suspected_source: Optional[str] = None


@app.post("/api/patients/{patient_id}/hai-case")
def create_hai_case(
    patient_id: str,
    payload: HaiCasePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.surveillance_method not in ("lab_based", "clinical_based"):
        raise HTTPException(400, "surveillance_method must be 'lab_based' or 'clinical_based'")
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    case_id = db.create_hai_case(
        patient_id, patient["ward_id"], payload.infection_type, payload.onset_date,
        payload.surveillance_method, payload.suspected_source, current_user["full_name"],
    )
    return {"id": case_id}


@app.get("/api/wards/{ward_id}/hai-cases")
def list_hai_cases(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    return db.get_hai_cases(ward_id)


class IcnSignOffPayload(BaseModel):
    icn_notes: Optional[str] = None


@app.post("/api/hai-cases/{case_id}/icn-sign-off")
def icn_sign_off(
    case_id: str,
    payload: IcnSignOffPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    db.icn_sign_off_hai(case_id, payload.icn_notes)
    return {"status": "ok"}


@app.get("/api/wards/{ward_id}/hai-rate")
def get_hai_rate(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_hai_rate(ward_id)


# --------------------------------------------------------------------
# Inter-institutional referral (distinct from intra-hospital referrals)
# --------------------------------------------------------------------
class FacilityReferralPayload(BaseModel):
    direction: str = "outbound"  # 'outbound' or 'back_referral'
    receiving_institution: str
    reason: str
    transport_arrangement: Optional[str] = None
    back_referral_of: Optional[str] = None


@app.post("/api/patients/{patient_id}/facility-referral")
def create_facility_referral(
    patient_id: str,
    payload: FacilityReferralPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.direction not in ("outbound", "back_referral"):
        raise HTTPException(400, "direction must be 'outbound' or 'back_referral'")
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    referral_id = db.create_facility_referral(
        patient_id, patient["ward_id"], payload.direction, payload.receiving_institution,
        payload.reason, payload.transport_arrangement, payload.back_referral_of, current_user["full_name"],
    )
    return {"id": referral_id}


@app.get("/api/wards/{ward_id}/facility-referrals")
def list_facility_referrals(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    return db.get_facility_referrals(ward_id)


class FacilityReferralStatusPayload(BaseModel):
    status: str  # 'pending','transferred','acknowledged'


@app.post("/api/facility-referrals/{referral_id}/status")
def update_facility_referral_status(
    referral_id: str,
    payload: FacilityReferralStatusPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    if payload.status not in ("pending", "transferred", "acknowledged"):
        raise HTTPException(400, "Invalid status")
    db.update_facility_referral_status(referral_id, payload.status)
    return {"status": "ok"}


# --------------------------------------------------------------------
# ABC drug analysis
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/abc-analysis")
def get_abc_analysis(
    ward_id: str,
    days: int = 365,
    current_user: dict = Depends(auth.require_role("pharmacist", "hospital_admin")),
):
    return db.get_abc_analysis(ward_id, days)


# --------------------------------------------------------------------
# Vaccine cold-chain log
# --------------------------------------------------------------------
class ColdChainPayload(BaseModel):
    unit_name: str
    temperature_c: float
    within_range: bool


@app.post("/api/wards/{ward_id}/cold-chain")
def log_cold_chain(
    ward_id: str,
    payload: ColdChainPayload,
    current_user: dict = Depends(auth.require_role("nurse", "pharmacist")),
):
    log_id = db.log_cold_chain(ward_id, payload.unit_name, payload.temperature_c, payload.within_range, current_user["full_name"])
    return {"id": log_id}


@app.get("/api/wards/{ward_id}/cold-chain")
def get_cold_chain_log(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "pharmacist", "hospital_admin")),
):
    return db.get_cold_chain_log(ward_id)


# --------------------------------------------------------------------
# Ward conference / in-service training log
# --------------------------------------------------------------------
class TrainingLogPayload(BaseModel):
    title: str
    training_type: str = "ward_conference"  # 'ward_conference','orientation','in_service'
    attendees: Optional[str] = None
    training_date: str
    notes: Optional[str] = None


@app.post("/api/wards/{ward_id}/training")
def log_training(
    ward_id: str,
    payload: TrainingLogPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    if payload.training_type not in ("ward_conference", "orientation", "in_service"):
        raise HTTPException(400, "Invalid training_type")
    log_id = db.log_training(
        ward_id, payload.title, payload.training_type, current_user["full_name"],
        payload.attendees, payload.training_date, payload.notes,
    )
    return {"id": log_id}


@app.get("/api/wards/{ward_id}/training")
def get_training_log(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor", "hospital_admin")),
):
    return db.get_training_log(ward_id)


@app.get("/api/admin/audit-log/export")
def export_audit_log_csv(
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    """Custom report export (CSV) -- the audit log is the highest-value
    one to export for a government-hospital accountability framing."""
    import csv
    import io
    entries = db.get_audit_log(limit=5000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["timestamp", "actor_name", "actor_role", "action", "entity_type", "entity_id", "details"])
    for e in entries:
        writer.writerow([e["timestamp"], e["actor_name"], e["actor_role"], e["action"], e["entity_type"], e["entity_id"], e["details"]])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_log.csv"},
    )


class ShiftPayload(BaseModel):
    user_id: str
    user_name: str
    role: str
    shift_date: str    # 'YYYY-MM-DD'
    shift_type: str    # 'morning', 'evening', 'night'
    ward_id: str = WARD_ID


@app.get("/api/admin/shifts")
def list_shifts(
    shift_date: Optional[str] = None,
    ward_id: str = WARD_ID,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    return db.get_shifts(ward_id, shift_date)


@app.post("/api/admin/shifts")
def create_shift(
    payload: ShiftPayload,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    if payload.shift_type not in ("morning", "evening", "night"):
        raise HTTPException(400, "shift_type must be 'morning', 'evening', or 'night'")
    shift_id = db.upsert_shift(payload.user_id, payload.user_name, payload.role, payload.ward_id, payload.shift_date, payload.shift_type)
    return {"id": shift_id}


@app.delete("/api/admin/shifts/{shift_id}")
def remove_shift(shift_id: str, current_user: dict = Depends(auth.require_role("hospital_admin"))):
    db.delete_shift(shift_id)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Pharmacy: expiry/batch tracking & dispensing history
# --------------------------------------------------------------------
class InventoryExpiryPayload(BaseModel):
    expiry_date: Optional[str] = None  # 'YYYY-MM-DD'
    batch_number: Optional[str] = None


@app.post("/api/inventory/{item_id}/expiry")
def set_inventory_expiry(
    item_id: str,
    payload: InventoryExpiryPayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    db.update_inventory_expiry(item_id, payload.expiry_date, payload.batch_number)
    return {"status": "ok"}


@app.get("/api/wards/{ward_id}/dispensing-history")
def get_dispensing_history(
    ward_id: str,
    limit: int = 100,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    return db.get_dispensing_history(ward_id, limit)


class InventoryAdjustPayload(BaseModel):
    change_qty: int          # negative for wastage/condemned, positive for a return to stock
    reason: str               # 'return', 'wastage', or 'condemned'
    notes: Optional[str] = None


@app.post("/api/inventory/{item_id}/adjust")
def adjust_inventory(
    item_id: str,
    payload: InventoryAdjustPayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    if payload.reason not in ("return", "wastage", "condemned"):
        raise HTTPException(400, "reason must be 'return', 'wastage', or 'condemned'")
    adj_id = db.adjust_inventory(item_id, payload.change_qty, payload.reason, current_user["full_name"], payload.notes)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 f"inventory_{payload.reason}", "ward_inventory", item_id, payload.notes)
    return {"status": "ok", "id": adj_id}


@app.get("/api/wards/{ward_id}/pending-condemnations")
def get_pending_condemnations(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    """Condemned-drug entries awaiting the 3-member board approval
    required by the manual (Gen.47 form, biannual)."""
    return db.get_pending_condemnations(ward_id)


class ApproveCondemnationPayload(BaseModel):
    board_members: str  # free text: names of the 3 approving board members


@app.post("/api/inventory-adjustments/{adjustment_id}/approve")
def approve_condemnation(
    adjustment_id: str,
    payload: ApproveCondemnationPayload,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    db.approve_condemnation(adjustment_id, current_user["full_name"], payload.board_members)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "approve_condemnation", "inventory_adjustment", adjustment_id, payload.board_members)
    return {"status": "ok"}


@app.get("/api/wards/{ward_id}/inventory-adjustments")
def list_inventory_adjustments(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    return db.get_inventory_adjustments(ward_id)


class ControlledSubstancePayload(BaseModel):
    is_controlled_substance: bool


@app.post("/api/inventory/{item_id}/controlled")
def set_controlled_substance(
    item_id: str,
    payload: ControlledSubstancePayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    db.set_controlled_substance(item_id, payload.is_controlled_substance)
    return {"status": "ok"}


@app.get("/api/wards/{ward_id}/controlled-register")
def get_controlled_register(
    ward_id: str,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    return db.get_controlled_substance_register(ward_id)


class RestockRequestPayload(BaseModel):
    requested_qty: int


@app.post("/api/inventory/{item_id}/restock-request")
def request_restock(
    item_id: str,
    payload: RestockRequestPayload,
    current_user: dict = Depends(auth.require_role("pharmacist")),
):
    item = db.get_inventory_item(item_id)
    if not item:
        raise HTTPException(404, "Inventory item not found")
    request_id = db.create_restock_request(item_id, item["medicine_name"], payload.requested_qty, current_user["full_name"])
    return {"id": request_id}


@app.get("/api/admin/restock-requests")
def list_restock_requests(
    status: Optional[str] = None,
    current_user: dict = Depends(auth.require_role("hospital_admin", "pharmacist")),
):
    return db.get_restock_requests(status)


@app.post("/api/admin/restock-requests/{request_id}/fulfill")
def fulfill_restock_request(
    request_id: str,
    current_user: dict = Depends(auth.require_role("hospital_admin")),
):
    db.fulfill_restock_request(request_id)
    return {"status": "ok"}


# --------------------------------------------------------------------
# Department queue stats (radiology / pathology / MLT) & critical flag
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/orders/queue-stats")
def get_queue_stats(
    ward_id: str,
    order_type: str,
    current_user: dict = Depends(auth.get_current_user),
):
    if not _check_order_result_permission(order_type, current_user["role"]):
        raise HTTPException(403, f"Role '{current_user['role']}' cannot view {order_type} queue stats.")
    return db.get_department_stats(ward_id, order_type)


@app.post("/api/orders/{order_id}/mark-critical")
async def mark_order_critical(
    order_id: str,
    current_user: dict = Depends(auth.get_current_user),
):
    order = db.get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    if not _check_order_result_permission(order["order_type"], current_user["role"]):
        raise HTTPException(403, f"Role '{current_user['role']}' cannot flag this order.")
    db.mark_order_critical(order_id)
    patient = db.get_patient(order["patient_id"])
    if patient:
        alert_id = db.insert_alert(
            order["patient_id"], "critical_result", "critical",
            f"CRITICAL {order['order_type']} result: {order['test_name']} for {patient['name']} (Bed {patient['bed_number']})",
        )
        await _broadcast_alert(alert_id, patient, "critical_result", "critical",
                                f"CRITICAL {order['order_type']} result: {order['test_name']}")
    return {"status": "ok"}


# --------------------------------------------------------------------
# Bed occupancy forecasting
# --------------------------------------------------------------------
@app.get("/api/wards/{ward_id}/forecast")
def get_occupancy_forecast(
    ward_id: str,
    current_user: dict = Depends(auth.get_current_user),
):
    return db.get_occupancy_forecast(ward_id)


@app.get("/api/wards/{ward_id}/orders/pending")
def get_pending_orders(ward_id: str, current_user: dict = Depends(auth.require_role("nurse", "doctor"))):
    return db.get_ward_pending_orders(ward_id)


@app.post("/api/alerts/{alert_id}/acknowledge")
def acknowledge_alert(
    alert_id: str,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    db.acknowledge_alert(alert_id, acknowledged_by=current_user["full_name"])
    return {"status": "ok"}


class EscalatePayload(BaseModel):
    escalated_to: str = "doctor"  # 'doctor' or 'rapid_response'


@app.post("/api/alerts/{alert_id}/escalate")
async def escalate_alert(
    alert_id: str,
    payload: EscalatePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    """Nurse -> doctor -> rapid response escalation chain. Raises a
    fresh critical alert so it surfaces the same way any other critical
    alert does, in addition to tagging the original alert as escalated."""
    alert = db.get_alert(alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found")
    db.escalate_alert(alert_id, payload.escalated_to, current_user["full_name"])
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                  "escalate_alert", "alert", alert_id, f"Escalated to {payload.escalated_to}")
    patient = db.get_patient(alert["patient_id"])
    if patient:
        label = "Rapid Response Team" if payload.escalated_to == "rapid_response" else "Doctor"
        new_alert_id = db.insert_alert(
            alert["patient_id"], "escalation", "critical",
            f"ESCALATED to {label} by {current_user['full_name']}: {alert['message']}",
        )
        await _broadcast_alert(new_alert_id, patient, "escalation", "critical",
                                f"Escalated to {label}: {alert['message']}")
    return {"status": "ok"}



# --------------------------------------------------------------------
# Government hospital Blood Bank — no billing
# --------------------------------------------------------------------

class BloodUnitPayload(BaseModel):
    donation_number: str
    component: str
    blood_group: str
    collection_date: str
    expiry_date: str
    volume_ml: Optional[float] = None
    storage_location: Optional[str] = None
    donor_type: str = "voluntary"


class BloodRequestPayload(BaseModel):
    component: str
    blood_group: Optional[str] = None
    units_requested: int = 1
    urgency: str = "routine"
    clinical_indication: Optional[str] = None
    admission_id: Optional[str] = None


class BloodStatusPayload(BaseModel):
    status: str


class CrossmatchPayload(BaseModel):
    unit_id: str
    result: str
    patient_blood_group: Optional[str] = None
    notes: Optional[str] = None


class BloodIssuePayload(BaseModel):
    unit_id: str
    received_by: Optional[str] = None


class TransfusionStartPayload(BaseModel):
    unit_id: str
    pre_observations: Optional[str] = None
    notes: Optional[str] = None


class TransfusionCompletePayload(BaseModel):
    post_observations: Optional[str] = None
    reaction: Optional[str] = None
    notes: Optional[str] = None


@app.get("/api/blood-bank/summary")
def blood_bank_summary(current_user: dict = Depends(auth.get_current_user)):
    if current_user.get("role") not in ("blood_bank", "doctor", "nurse", "hospital_admin"):
        raise HTTPException(403, "Blood Bank access denied")
    return db.blood_inventory_summary()


@app.get("/api/blood-bank/units")
def blood_bank_units(
    status_filter: Optional[str] = None,
    blood_group: Optional[str] = None,
    component: Optional[str] = None,
    current_user: dict = Depends(auth.get_current_user),
):
    if current_user.get("role") not in ("blood_bank", "doctor", "nurse", "hospital_admin"):
        raise HTTPException(403, "Blood Bank access denied")
    return db.list_blood_units(status_filter, blood_group, component)


@app.post("/api/blood-bank/units")
def blood_bank_add_unit(
    payload: BloodUnitPayload,
    current_user: dict = Depends(auth.require_role("blood_bank", "hospital_admin")),
):
    try:
        unit = db.add_blood_unit(
            payload.donation_number, payload.component, payload.blood_group,
            payload.collection_date, payload.expiry_date, payload.volume_ml,
            payload.storage_location, payload.donor_type,
        )
    except Exception as e:
        raise HTTPException(400, str(e))
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "add_blood_unit", "blood_unit", unit["id"], payload.donation_number)
    return unit


@app.get("/api/wards/{ward_id}/blood-requests")
def blood_requests(
    ward_id: str,
    patient_id: Optional[str] = None,
    current_user: dict = Depends(auth.get_current_user),
):
    if current_user.get("role") not in ("blood_bank", "doctor", "nurse", "hospital_admin"):
        raise HTTPException(403, "Blood request access denied")
    return db.list_blood_requests(ward_id=ward_id, patient_id=patient_id)


@app.post("/api/patients/{patient_id}/blood-requests")
def create_blood_request(
    patient_id: str,
    payload: BloodRequestPayload,
    current_user: dict = Depends(auth.require_role("doctor", "nurse")),
):
    patient = db.get_patient(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    req = db.create_blood_request(
        patient_id, patient["ward_id"], payload.component, payload.blood_group or patient.get("blood_group"),
        payload.units_requested, payload.urgency, payload.clinical_indication,
        current_user["sub"], current_user["full_name"], payload.admission_id,
    )
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "create_blood_request", "blood_request", req["id"], req["request_number"])
    return req


@app.post("/api/blood-bank/requests/{request_id}/status")
def blood_request_status(
    request_id: str,
    payload: BloodStatusPayload,
    current_user: dict = Depends(auth.require_role("blood_bank", "doctor", "hospital_admin")),
):
    if payload.status not in ("approved", "cancelled"):
        raise HTTPException(400, "Invalid status")
    req = db.update_blood_request_status(request_id, payload.status,
                                          current_user["sub"], current_user["full_name"])
    if not req:
        raise HTTPException(404, "Request not found")
    return req


@app.get("/api/blood-bank/requests/{request_id}/crossmatches")
def blood_crossmatches(
    request_id: str,
    current_user: dict = Depends(auth.get_current_user),
):
    if current_user.get("role") not in ("blood_bank", "doctor", "nurse", "hospital_admin"):
        raise HTTPException(403, "Blood Bank access denied")
    return db.get_crossmatches(request_id)


@app.post("/api/blood-bank/requests/{request_id}/crossmatch")
def blood_crossmatch(
    request_id: str,
    payload: CrossmatchPayload,
    current_user: dict = Depends(auth.require_role("blood_bank")),
):
    if payload.result not in ("compatible", "incompatible", "pending"):
        raise HTTPException(400, "Invalid crossmatch result")
    try:
        return db.add_crossmatch(request_id, payload.unit_id, payload.result,
                                 payload.patient_blood_group, current_user["full_name"], payload.notes)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/blood-bank/requests/{request_id}/issue")
def blood_issue(
    request_id: str,
    payload: BloodIssuePayload,
    current_user: dict = Depends(auth.require_role("blood_bank")),
):
    try:
        issue_id = db.issue_blood_unit(request_id, payload.unit_id,
                                       current_user["full_name"], payload.received_by)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "issue_blood", "blood_request", request_id, payload.unit_id)
    return {"id": issue_id, "status": "issued"}


@app.post("/api/blood-bank/requests/{request_id}/transfusion")
def blood_transfusion_start(
    request_id: str,
    payload: TransfusionStartPayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    req = db.get_blood_request(request_id)
    if not req:
        raise HTTPException(404, "Request not found")
    try:
        return db.create_transfusion(request_id, payload.unit_id, req["patient_id"],
                                     current_user["full_name"], payload.pre_observations, payload.notes)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/blood-bank/transfusions/{transfusion_id}/complete")
def blood_transfusion_complete(
    transfusion_id: str,
    payload: TransfusionCompletePayload,
    current_user: dict = Depends(auth.require_role("nurse", "doctor")),
):
    return db.complete_transfusion(transfusion_id, current_user["full_name"],
                                   payload.post_observations, payload.reaction, payload.notes)


@app.get("/api/patients/{patient_id}/transfusions")
def patient_transfusions(
    patient_id: str,
    current_user: dict = Depends(auth.get_current_user),
):
    if current_user.get("role") not in ("blood_bank", "doctor", "nurse", "hospital_admin"):
        raise HTTPException(403, "Transfusion access denied")
    # Reuse the database connection directly for a read-only patient history.
    with db.get_db() as conn:
        rows=conn.execute("""SELECT tr.*,bu.donation_number,bu.component,bu.blood_group
                             FROM transfusion_records tr JOIN blood_units bu ON bu.id=tr.unit_id
                             WHERE tr.patient_id=? ORDER BY tr.started_at DESC""",(patient_id,)).fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------
# Operating Theatre, ICU and allied clinical services
# --------------------------------------------------------------------

class TheatreCasePayload(BaseModel):
    procedure_name: str
    scheduled_date: str
    ot_room: Optional[str] = None
    priority: str = "routine"
    surgeon: Optional[str] = None
    anaesthetist: Optional[str] = None


class TheatreUpdatePayload(BaseModel):
    status: str
    operative_notes: Optional[str] = None
    recovery_notes: Optional[str] = None
    anaesthesia_notes: Optional[str] = None


@app.get("/api/wards/{ward_id}/theatre")
def theatre_list(ward_id: str, current_user: dict = Depends(auth.get_current_user)):
    if current_user.get("role") not in ("ot","doctor","nurse","hospital_admin"):
        raise HTTPException(403, "Operating Theatre access denied")
    return db.list_theatre_cases(ward_id)


@app.post("/api/patients/{patient_id}/theatre")
def theatre_create(patient_id: str, payload: TheatreCasePayload,
                   current_user: dict = Depends(auth.require_role("doctor"))):
    patient=db.get_patient(patient_id)
    if not patient: raise HTTPException(404,"Patient not found")
    return db.create_theatre_case(patient_id, patient["ward_id"], payload.procedure_name,
                                  payload.scheduled_date, current_user["full_name"],
                                  payload.ot_room,payload.priority,payload.surgeon,payload.anaesthetist)


@app.post("/api/theatre/{case_id}/status")
def theatre_status(case_id: str, payload: TheatreUpdatePayload,
                   current_user: dict = Depends(auth.require_role("ot","doctor"))):
    return db.update_theatre_case(case_id,payload.status,payload.operative_notes,
                                  payload.recovery_notes,payload.anaesthesia_notes)


class ICUAdmissionPayload(BaseModel):
    bed_number: str
    indication: str
    acuity: str = "high"


@app.get("/api/wards/{ward_id}/icu")
def icu_list(ward_id: str, current_user: dict = Depends(auth.get_current_user)):
    if current_user.get("role") not in ("icu","doctor","nurse","hospital_admin"):
        raise HTTPException(403, "ICU access denied")
    return db.list_icu_admissions(ward_id, active_only=False)


@app.post("/api/patients/{patient_id}/icu")
def icu_admit(patient_id: str, payload: ICUAdmissionPayload,
              current_user: dict = Depends(auth.require_role("doctor","icu"))):
    patient=db.get_patient(patient_id)
    if not patient: raise HTTPException(404,"Patient not found")
    return db.create_icu_admission(patient_id,patient["ward_id"],payload.bed_number,
                                   payload.indication,payload.acuity,current_user["full_name"])


@app.post("/api/icu/{admission_id}/discharge")
def icu_discharge(admission_id: str,
                  current_user: dict = Depends(auth.require_role("doctor","icu"))):
    return db.discharge_icu_admission(admission_id,current_user["full_name"])


class ServiceReferralPayload(BaseModel):
    service_type: str
    reason: Optional[str] = None
    priority: str = "routine"
    assigned_to: Optional[str] = None


@app.get("/api/wards/{ward_id}/service-referrals")
def service_referrals(ward_id: str, service_type: Optional[str] = None,
                      current_user: dict = Depends(auth.get_current_user)):
    if current_user.get("role") not in ("allied_service","doctor","nurse","hospital_admin"):
        raise HTTPException(403, "Allied service access denied")
    return db.list_service_referrals(ward_id,service_type)


@app.post("/api/patients/{patient_id}/service-referrals")
def service_referral_create(patient_id: str, payload: ServiceReferralPayload,
                            current_user: dict = Depends(auth.require_role("doctor","nurse"))):
    patient=db.get_patient(patient_id)
    if not patient: raise HTTPException(404,"Patient not found")
    return db.create_service_referral(patient_id,patient["ward_id"],payload.service_type,
                                      payload.reason,current_user["full_name"],payload.priority,payload.assigned_to)


@app.post("/api/service-referrals/{referral_id}/status")
def service_referral_status(referral_id: str, payload: BloodStatusPayload,
                            current_user: dict = Depends(auth.require_role("allied_service","doctor","nurse"))):
    return db.update_service_referral(referral_id,payload.status,current_user["full_name"],None)



# --------------------------------------------------------------------
# Emergency Department
# --------------------------------------------------------------------
class EmergencyPayload(BaseModel):
    patient_id: str
    triage_level: str
    chief_complaint: str
    arrival_mode: Optional[str] = None
    assigned_area: Optional[str] = None

class EmergencyUpdatePayload(BaseModel):
    status: str
    notes: Optional[str] = None

@app.get("/api/wards/{ward_id}/emergency")
def emergency_list(ward_id: str, current_user: dict = Depends(auth.get_current_user)):
    if current_user.get("role") not in ("doctor","nurse","reception","hospital_admin"):
        raise HTTPException(403,"Emergency access denied")
    return db.list_emergency_cases(ward_id, active_only=False)

@app.post("/api/wards/{ward_id}/emergency")
def emergency_create(ward_id: str, payload: EmergencyPayload,
                     current_user: dict = Depends(auth.require_role("doctor","nurse","reception"))):
    patient=db.get_patient(payload.patient_id)
    if not patient: raise HTTPException(404,"Patient not found")
    if patient.get("ward_id") != ward_id: raise HTTPException(400,"Patient is not in this ward")
    if payload.triage_level not in ("red","orange","yellow","green","blue"):
        raise HTTPException(400,"Invalid triage level")
    return db.create_emergency_case(payload.patient_id,ward_id,payload.triage_level,
                                    payload.chief_complaint,payload.arrival_mode,
                                    payload.assigned_area,current_user["full_name"])

@app.post("/api/emergency/{case_id}/status")
def emergency_status(case_id: str, payload: EmergencyUpdatePayload,
                     current_user: dict = Depends(auth.require_role("doctor","nurse"))):
    if payload.status not in ("active","observed","admitted","transferred","discharged"):
        raise HTTPException(400,"Invalid status")
    return db.update_emergency_case(case_id,payload.status,payload.notes)


# --------------------------------------------------------------------
# Enterprise administration / staff / master-data / treatment routes
# --------------------------------------------------------------------
from fastapi.responses import HTMLResponse
import html as _html

class StaffProfilePayload(BaseModel):
    employee_number: str
    position_title: str
    department: str
    unit: Optional[str] = None
    professional_registration: Optional[str] = None
    qualification: Optional[str] = None
    phone: Optional[str] = None

class AccountStatusPayload(BaseModel):
    status: str

class TreatmentPayload(BaseModel):
    treatment_type: str
    description: str
    outcome: Optional[str] = None
    notes: Optional[str] = None
    treatment_date: Optional[str] = None

class EnterpriseDischargePayload(BaseModel):
    discharge_diagnosis: Optional[str] = None
    hospital_course: Optional[str] = None
    treatments_given: Optional[str] = None
    procedures_done: Optional[str] = None
    investigations: Optional[str] = None
    medications_on_discharge: Optional[str] = None
    condition_on_discharge: Optional[str] = None
    follow_up: Optional[str] = None
    warnings: Optional[str] = None
    disposition: str = "home"

@app.get("/api/admin/staff-directory")
def admin_staff_directory(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return db.get_staff_directory()

@app.post("/api/admin/users/{user_id}/profile")
def admin_staff_profile(user_id: str, payload: StaffProfilePayload,
                        current_user: dict = Depends(auth.require_role("hospital_admin"))):
    db.upsert_staff_profile(user_id, payload.employee_number, payload.position_title,
                            payload.department, payload.unit, payload.professional_registration,
                            payload.qualification, payload.phone)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "update_staff_profile", "user", user_id, payload.position_title)
    return {"status":"ok"}

@app.post("/api/admin/users/{user_id}/status")
def admin_account_status(user_id: str, payload: AccountStatusPayload,
                         current_user: dict = Depends(auth.require_role("hospital_admin"))):
    if payload.status not in ("active","locked","disabled"):
        raise HTTPException(400,"status must be active, locked or disabled")
    if user_id == current_user["sub"] and payload.status != "active":
        raise HTTPException(400,"Director cannot disable the current account")
    db.set_account_status(user_id,payload.status)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "account_status", "user", user_id, payload.status)
    return {"status":"ok"}

@app.get("/api/admin/master-data")
def admin_master_data(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return db.get_his_masters()

@app.get("/api/admin/roles")
def admin_roles(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    permission_catalog = {
      "hospital_admin":["admin:all","staff:manage","users:manage","masterdata:manage","audit:read","clinical:oversight"],
      "doctor":["patient:read","clinical:write","prescribe","discharge","specialist:refer","lab:order","radiology:order"],
      "nurse":["patient:read","vitals:write","nursing:write","medication:administer","adt:manage"],
      "mlt":["lab:receive","lab:test","lab:result","specimen:manage"],
      "pathology":["lab:verify","lab:report"],
      "radiology":["radiology:register","radiology:perform","radiology:report"],
      "pharmacist":["pharmacy:verify","pharmacy:dispense","inventory:manage"],
      "biomedical_engineer":["biomed:registry","biomed:calibration","biomed:maintenance","biomed:breakdown"],
      "biomedical_technician":["biomed:maintenance","biomed:breakdown","biomed:service"],
      "health_informatics":["his:configure","integration:manage","dataquality:manage"],
      "records_officer":["records:manage","statistics:manage","release:approved"],
      "quality_officer":["quality:manage","incident:review","patient_safety:manage"],
      "privacy_officer":["privacy:manage","disclosure:review"],
      "finance_officer":["finance:manage","procurement:approve"],
      "storekeeper":["stores:receive","stores:issue","inventory:manage"],
    }
    for role, perms in permission_catalog.items():
        db.replace_role_permissions(role, perms)
    return [{"role":r,"permissions":db.get_role_permissions(r)} for r in auth.VALID_ROLES]

@app.get("/api/admin/enterprise-catalog")
def admin_enterprise_catalog(current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return db.get_enterprise_catalog()

class UserAccessPayload(BaseModel):
    roles: list[str] = []
    permissions: dict[str, bool] = {}
    clinical_privileges: list[str] = []

@app.get("/api/admin/users/{user_id}/access")
def admin_user_access(user_id: str, current_user: dict = Depends(auth.require_role("hospital_admin"))):
    u=db.get_user_by_username("") if False else None
    return {"roles": db.get_user_roles(user_id), "permission_overrides": db.get_user_permission_overrides(user_id), "clinical_privileges": db.get_user_privileges(user_id)}

@app.post("/api/admin/users/{user_id}/access")
def admin_set_user_access(user_id: str, payload: UserAccessPayload, current_user: dict = Depends(auth.require_role("hospital_admin"))):
    invalid=[r for r in payload.roles if r not in auth.VALID_ROLES]
    if invalid: raise HTTPException(400, f"Invalid roles: {', '.join(invalid)}")
    db.set_user_roles(user_id, payload.roles, payload.roles[0] if payload.roles else None)
    for perm, granted in payload.permissions.items():
        db.set_user_permission_override(user_id, perm, granted)
    invalid_priv=[p for p in payload.clinical_privileges if p not in {x["privilege"] for x in db.get_enterprise_catalog()["clinical_privileges"]}]
    if invalid_priv: raise HTTPException(400, f"Invalid clinical privileges: {', '.join(invalid_priv)}")
    db.set_user_privileges(user_id, payload.clinical_privileges)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"], "update_user_access", "user", user_id, json.dumps(payload.model_dump()))
    return {"status":"ok"}

@app.get("/api/admin/login-history")
def admin_login_history(limit: int = 100, current_user: dict = Depends(auth.require_role("hospital_admin"))):
    return db.get_login_history(max(1,min(limit,500)))

@app.get("/api/patients/{patient_id}/treatments")
def patient_treatments(patient_id: str, current_user: dict = Depends(auth.get_current_user)):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    return db.get_treatments(patient_id)

@app.post("/api/patients/{patient_id}/treatments")
def create_patient_treatment(patient_id: str, payload: TreatmentPayload,
                             current_user: dict = Depends(auth.require_role("doctor","nurse","ot","icu","allied_service"))):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    tid=db.add_treatment(patient_id,payload.treatment_type,payload.description,
                         current_user["full_name"],payload.outcome,payload.notes,payload.treatment_date)
    db.log_audit(current_user["sub"], current_user["full_name"], current_user["role"],
                 "add_treatment","patient",patient_id,payload.description[:200])
    return {"id":tid}

@app.post("/api/patients/{patient_id}/enterprise-discharge-summary")
def save_enterprise_discharge(patient_id: str, payload: EnterpriseDischargePayload,
                              current_user: dict = Depends(auth.require_role("doctor"))):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    data=payload.model_dump()
    data["prepared_by"]=current_user["full_name"]
    db.save_discharge_summary(patient_id,data)
    # Keep the legacy one-field summary populated for existing screens.
    legacy = "; ".join(x for x in [payload.discharge_diagnosis,payload.hospital_course,
                                   payload.treatments_given,payload.follow_up] if x)
    db.update_discharge_summary(patient_id,legacy)
    return {"status":"ok"}

@app.get("/api/patients/{patient_id}/enterprise-discharge-summary")
def get_enterprise_discharge(patient_id: str, current_user: dict = Depends(auth.get_current_user)):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    return db.get_discharge_summary(patient_id) or {}

@app.get("/api/patients/{patient_id}/discharge-print", response_class=HTMLResponse)
def discharge_print(patient_id: str, current_user: dict = Depends(auth.get_current_user)):
    p=db.get_patient(patient_id)
    if not p: raise HTTPException(404,"Patient not found")
    summary=db.get_discharge_summary(patient_id) or {}
    meds=db.get_patient_medications(patient_id)
    treatments=db.get_treatments(patient_id)
    theatre_cases=[x for x in db.list_theatre_cases(p.get("ward_id")) if x.get("patient_id")==patient_id]
    icu_cases=[x for x in db.list_icu_admissions(p.get("ward_id"), active_only=False) if x.get("patient_id")==patient_id]
    esc=lambda x:_html.escape(str(x or "—"))
    med_html="".join(f"<li>{esc(x.get('medicine_name'))} — {esc(x.get('dosage'))}, {esc(x.get('route'))}, {esc(x.get('frequency'))}</li>" for x in meds[:30])
    tx_html="".join(f"<tr><td>{esc(x.get('treatment_date'))}</td><td>{esc(x.get('treatment_type'))}</td><td>{esc(x.get('description'))}</td><td>{esc(x.get('performed_by'))}</td></tr>" for x in treatments[:50])
    ot_html="".join(f"<tr><td>{esc(x.get('case_number'))}</td><td>{esc(x.get('procedure_name'))}</td><td>{esc(x.get('scheduled_date'))}</td><td>{esc(x.get('ot_room'))}</td><td>{esc(x.get('surgeon'))}</td><td>{esc(x.get('anaesthetist'))}</td><td>{esc(x.get('status'))}</td></tr>" for x in theatre_cases)
    icu_html="".join(f"<tr><td>{esc(x.get('admission_number'))}</td><td>{esc(x.get('bed_number'))}</td><td>{esc(x.get('indication'))}</td><td>{esc(x.get('acuity'))}</td><td>{esc(x.get('admitted_at'))}</td><td>{esc(x.get('status'))}</td><td>{esc(x.get('discharge_notes'))}</td></tr>" for x in icu_cases)
    html_doc=f"""<!doctype html><html><head><meta charset='utf-8'><title>Discharge Summary — {esc(p['name'])}</title>
    <style>body{{font-family:Arial,sans-serif;max-width:850px;margin:30px auto;color:#222}}h1{{font-size:24px}}h2{{border-bottom:1px solid #bbb;padding-bottom:4px}}.head{{display:grid;grid-template-columns:1fr 1fr;gap:8px;background:#f4f6f8;padding:15px}}.box{{white-space:pre-wrap;line-height:1.5}}table{{width:100%;border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:7px;text-align:left}}.sign{{margin-top:60px;display:flex;justify-content:space-between}}@media print{{.no-print{{display:none}}}}</style></head>
    <body><button class='no-print' onclick='window.print()'>Print Discharge Summary</button>
    <h1>VitalX Hospital Information System — Discharge Summary</h1><p><b>DEMONSTRATION RECORD</b> — This report contains synthetic training/demo data.</p>
    <div class='head'><div><b>Patient:</b> {esc(p['name'])}<br><b>MRN:</b> {esc(p.get('mrn') or p.get('id'))}<br><b>Age / Sex:</b> {esc(p.get('age'))} / {esc(p.get('gender'))}</div>
    <div><b>Ward:</b> {esc(p.get('ward_id'))}<br><b>Bed:</b> {esc(p.get('bed_number'))}<br><b>Blood Group:</b> {esc(p.get('blood_group'))}</div></div>
    <h2>Discharge Diagnosis</h2><div class='box'>{esc(summary.get('discharge_diagnosis') or p.get('diagnosis'))}</div>
    <h2>Hospital Course</h2><div class='box'>{esc(summary.get('hospital_course'))}</div>
    <h2>Treatments / Procedures</h2><div class='box'>{esc(summary.get('treatments_given'))}<br>{esc(summary.get('procedures_done'))}</div>
    <h2>Investigations</h2><div class='box'>{esc(summary.get('investigations'))}</div>
    <h2>Medicines on Discharge / Recent MAR</h2><ul>{med_html or '<li>None recorded</li>'}</ul>
    <h2>Treatment Record</h2><table><tr><th>Date</th><th>Type</th><th>Description</th><th>Performed by</th></tr>{tx_html or '<tr><td colspan=4>No treatment records</td></tr>'}</table>
    <h2>Operating Theatre Record</h2><table><tr><th>Case</th><th>Procedure</th><th>Date</th><th>OT</th><th>Surgeon</th><th>Anaesthetist</th><th>Status</th></tr>{ot_html or '<tr><td colspan=7>No theatre record</td></tr>'}</table>
    <h2>ICU / Critical Care Record</h2><table><tr><th>Admission</th><th>Bed</th><th>Indication</th><th>Acuity</th><th>Admitted</th><th>Status</th><th>Discharge / Transfer Notes</th></tr>{icu_html or '<tr><td colspan=7>No ICU record</td></tr>'}</table>
    <h2>Condition on Discharge</h2><div class='box'>{esc(summary.get('condition_on_discharge'))}</div>
    <h2>Follow-up</h2><div class='box'>{esc(summary.get('follow_up'))}</div>
    <h2>Warnings / Return Instructions</h2><div class='box'>{esc(summary.get('warnings'))}</div>
    <p><b>Disposition:</b> {esc(summary.get('disposition') or p.get('discharge_disposition'))}</p>
    <div class='sign'><div>________________________<br>Consultant / Medical Officer</div><div>________________________<br>Patient / Relative</div></div>
    </body></html>"""
    return HTMLResponse(html_doc)


@app.get("/api/biomedical/equipment")
def biomedical_equipment(current_user: dict = Depends(auth.require_role("biomedical_engineer","biomedical_technician","hospital_admin"))):
    return db.get_his_masters()["biomedical_equipment"]

class BiomedicalCallPayload(BaseModel):
    equipment_code: str
    issue_type: str
    description: str
    priority: str = "routine"

@app.get("/api/biomedical/calls")
def biomedical_calls(current_user: dict = Depends(auth.require_role("biomedical_engineer","biomedical_technician","hospital_admin"))):
    return db.list_biomedical_calls()

@app.post("/api/biomedical/calls")
def biomedical_call(payload: BiomedicalCallPayload,
                    current_user: dict = Depends(auth.get_current_user)):
    allowed=("biomedical_engineer","biomedical_technician","nurse","doctor","icu","ot","hospital_admin")
    if current_user.get("role") not in allowed:
        raise HTTPException(403,"Biomedical service call access denied")
    cid=db.create_biomedical_call(payload.equipment_code,payload.issue_type,payload.description,
                                  current_user["full_name"],payload.priority)
    db.log_audit(current_user["sub"],current_user["full_name"],current_user["role"],
                 "biomedical_service_call","equipment",payload.equipment_code,payload.description[:200])
    return {"id":cid,"status":"open"}

# --------------------------------------------------------------------
# WebSocket — live push to the frontend
# --------------------------------------------------------------------
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # We don't expect the client to send anything meaningful;
            # just keep the connection alive and handle disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# --------------------------------------------------------------------
# Serve the frontend's static files (mounted LAST so it doesn't shadow
# the /api and /ws routes above)
# --------------------------------------------------------------------
app.mount("/", StaticFiles(directory="../frontend", html=True), name="frontend")
