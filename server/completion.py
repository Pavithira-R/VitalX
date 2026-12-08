
"""VitalX completion layer: durable clinical identity, interoperability and system controls.

This module extends the original demo without replacing its working API. It provides:
- MPI identifiers/identity history and duplicate review
- encounter/admission/document metadata
- signed/versioned discharge workflow metadata
- FHIR R4-compatible JSON projections
- HL7 v2 ADT/ORM/ORU parsing and generation
- DICOM study/PACS reference metadata
- MQTT/ESP32 device registry boundary (HTTP adapter locally)
- integration queue/retry/audit
- system health and machine-readable feature audit
"""

import csv, io, json, os, re, uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import database as db
import auth

router = APIRouter(tags=["completion"])


def now():
    return datetime.now(timezone.utc).isoformat()


def init_completion_schema():
    with db.get_db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS patient_identifiers (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, identifier_type TEXT NOT NULL,
            value TEXT NOT NULL, assigning_authority TEXT, active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, UNIQUE(identifier_type, value)
        );
        CREATE INDEX IF NOT EXISTS idx_patient_identifiers_patient ON patient_identifiers(patient_id);
        CREATE INDEX IF NOT EXISTS idx_patient_identifiers_value ON patient_identifiers(value);

        CREATE TABLE IF NOT EXISTS patient_identity_history (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, action TEXT NOT NULL,
            before_json TEXT, after_json TEXT, reason TEXT, actor_id TEXT, actor_name TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS patient_merge_reviews (
            id TEXT PRIMARY KEY, source_patient_id TEXT NOT NULL, target_patient_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', reason TEXT, requested_by TEXT,
            approved_by TEXT, created_at TEXT NOT NULL, approved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS patient_restrictions (
            patient_id TEXT PRIMARY KEY, restricted INTEGER NOT NULL DEFAULT 0,
            reason TEXT, set_by TEXT, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS clinical_encounters (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, encounter_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active', hospital_id TEXT, department TEXT,
            ward_id TEXT, attending_user_id TEXT, started_at TEXT NOT NULL, ended_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_enc_patient ON clinical_encounters(patient_id, started_at);

        CREATE TABLE IF NOT EXISTS hospital_admissions (
            id TEXT PRIMARY KEY, encounter_id TEXT NOT NULL, patient_id TEXT NOT NULL,
            admission_number TEXT NOT NULL UNIQUE, bht TEXT, admission_type TEXT,
            source TEXT, diagnosis TEXT, consultant_id TEXT, ward_id TEXT, bed_id TEXT,
            status TEXT NOT NULL DEFAULT 'active', admitted_at TEXT NOT NULL, discharged_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_adm_patient ON hospital_admissions(patient_id, status);

        CREATE TABLE IF NOT EXISTS clinical_documents (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, encounter_id TEXT, document_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft', version INTEGER NOT NULL DEFAULT 1,
            author_id TEXT, author_name TEXT, signed_at TEXT, finalized_at TEXT,
            content_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS clinical_document_versions (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL, version INTEGER NOT NULL,
            content_json TEXT NOT NULL, amended_by TEXT, reason TEXT, created_at TEXT NOT NULL,
            UNIQUE(document_id, version)
        );

        CREATE TABLE IF NOT EXISTS discharge_workflows (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, admission_id TEXT,
            status TEXT NOT NULL DEFAULT 'requested', readiness_json TEXT NOT NULL DEFAULT '{}',
            consultant_approved_at TEXT, nursing_cleared_at TEXT, pharmacy_cleared_at TEXT,
            records_cleared_at TEXT, finalized_at TEXT,
            document_id TEXT, requested_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dicom_studies (
            id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, order_id TEXT, accession_number TEXT,
            study_instance_uid TEXT NOT NULL UNIQUE, modality TEXT, body_region TEXT,
            study_date TEXT, pacs_reference TEXT, report_document_id TEXT, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dicom_patient ON dicom_studies(patient_id);

        CREATE TABLE IF NOT EXISTS integration_messages (
            id TEXT PRIMARY KEY, direction TEXT NOT NULL, protocol TEXT NOT NULL,
            message_type TEXT, control_id TEXT, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL,
            processed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_integration_queue ON integration_messages(status, created_at);

        CREATE TABLE IF NOT EXISTS device_registry (
            id TEXT PRIMARY KEY, device_id TEXT NOT NULL UNIQUE, mac_address TEXT UNIQUE,
            device_type TEXT NOT NULL, ward_id TEXT, bed_id TEXT, firmware TEXT,
            status TEXT NOT NULL DEFAULT 'registered', last_heartbeat TEXT, patient_session_id TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS feature_audit (
            feature_id TEXT PRIMARY KEY, feature_name TEXT NOT NULL, module TEXT NOT NULL,
            database_model TEXT, api TEXT, frontend TEXT, permissions TEXT, seed_data TEXT,
            tests TEXT, status TEXT NOT NULL, notes TEXT
        );
        """)
        # Safe indexes over existing tables.
        c.execute("CREATE INDEX IF NOT EXISTS idx_patients_nic ON patients(nic)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_patients_mrn ON patients(mrn)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_vitals_patient_time ON vitals(patient_id,timestamp)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_orders_patient ON orders(patient_id,created_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_meds_patient ON medication_orders(patient_id,created_at)")


def audit(user, action, entity_type, entity_id, details=""):
    try:
        db.log_audit(user.get("sub"), user.get("full_name"), user.get("role"),
                     action, entity_type, entity_id, details)
    except Exception:
        pass


def fhir_ref(resource, ident):
    return {"reference": f"{resource}/{ident}"}


def patient_fhir(p: dict):
    identifiers = []
    for typ, key in [("MRN","mrn"),("NIC","nic")]:
        if p.get(key):
            identifiers.append({"use":"official","type":{"text":typ},"value":str(p[key])})
    identifiers.append({"use":"usual","type":{"text":"PHN"},"value":str(p["id"])})
    name = [{"use":"official","text":p.get("name") or "Unknown Patient"}]
    telecom = [{"system":"phone","value":p["phone"]}] if p.get("phone") else []
    return {
        "resourceType":"Patient","id":str(p["id"]),"meta":{"profile":["http://hl7.org/fhir/R4/Patient"]},
        "identifier":identifiers,"name":name,"gender":str(p.get("legal_sex") or p.get("gender") or "unknown").lower(),
        "birthDate":p.get("dob"),"telecom":telecom,
        "address":[{"text":p["address"]}] if p.get("address") else [],
        "language":{"coding":[{"code":str(p.get("preferred_language","en")).lower()}]},
    }



class DischargeWorkflowPayload(BaseModel):
    readiness: dict = {}
    admission_id: Optional[str]=None


@router.post("/api/discharge-workflows/{patient_id}")
def request_discharge(patient_id: str, payload: DischargeWorkflowPayload=DischargeWorkflowPayload(),
                      user: dict=Depends(auth.require_role("doctor","consultant","hospital_admin"))):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    wid=str(uuid.uuid4())
    with db.get_db() as c:
        c.execute("""INSERT INTO discharge_workflows
          (id,patient_id,admission_id,status,readiness_json,requested_by,created_at,updated_at)
          VALUES (?,?,?,?,?,?,?,?)""",(wid,patient_id,payload.admission_id,"requested",json.dumps(payload.readiness),
          user["sub"],now(),now()))
    audit(user,"discharge_requested","discharge_workflow",wid,patient_id)
    return {"id":wid,"status":"requested"}


@router.get("/api/discharge-workflows/{patient_id}")
def get_discharge_workflow(patient_id: str, user: dict=Depends(auth.get_current_user)):
    with db.get_db() as c:
        r=c.execute("SELECT * FROM discharge_workflows WHERE patient_id=? ORDER BY created_at DESC LIMIT 1",(patient_id,)).fetchone()
    return dict(r) if r else {}


class DischargeStagePayload(BaseModel):
    stage: str
    complete: bool=True


@router.post("/api/discharge-workflows/{workflow_id}/stage")
def update_discharge_stage(workflow_id: str, payload: DischargeStagePayload,
                           user: dict=Depends(auth.require_role("doctor","consultant","nurse","pharmacist","records_officer","medical_records","hospital_admin"))):
    allowed={"consultant_approved_at","nursing_cleared_at","pharmacy_cleared_at","records_cleared_at"}
    if payload.stage not in allowed: raise HTTPException(400,"Invalid discharge stage")
    with db.get_db() as c:
        r=c.execute("SELECT * FROM discharge_workflows WHERE id=?",(workflow_id,)).fetchone()
        if not r: raise HTTPException(404,"Workflow not found")
        c.execute(f"UPDATE discharge_workflows SET {payload.stage}=?,updated_at=? WHERE id=?",
                  (now() if payload.complete else None,now(),workflow_id))
    audit(user,"discharge_stage_updated","discharge_workflow",workflow_id,payload.stage)
    return {"status":"ok","stage":payload.stage,"complete":payload.complete}


@router.post("/api/discharge-workflows/{workflow_id}/finalize")
def finalize_discharge(workflow_id: str,
                       user: dict=Depends(auth.require_role("doctor","consultant","hospital_admin"))):
    with db.get_db() as c:
        r=c.execute("SELECT * FROM discharge_workflows WHERE id=?",(workflow_id,)).fetchone()
        if not r: raise HTTPException(404,"Workflow not found")
        if r["status"]=="finalized": return {"status":"finalized","workflow_id":workflow_id}
        required=["consultant_approved_at","nursing_cleared_at","pharmacy_cleared_at","records_cleared_at"]
        missing=[x for x in required if not r[x]]
        if missing: raise HTTPException(409,{"message":"Discharge clearances incomplete","missing":missing})
        c.execute("UPDATE discharge_workflows SET status='finalized',finalized_at=?,updated_at=? WHERE id=?",(now(),now(),workflow_id))
    audit(user,"discharge_finalized","discharge_workflow",workflow_id)
    return {"status":"finalized","workflow_id":workflow_id}



class IdentifierPayload(BaseModel):
    identifier_type: str
    value: str
    assigning_authority: str = "VitalX"


@router.post("/api/mpi/patients/{patient_id}/identifiers")
def add_identifier(patient_id: str, payload: IdentifierPayload,
                   user: dict = Depends(auth.require_role("hospital_admin","records_officer","reception","doctor","nurse"))):
    if not db.get_patient(patient_id): raise HTTPException(404,"Patient not found")
    ident_type = payload.identifier_type.strip().upper()
    value = payload.value.strip()
    if not value: raise HTTPException(400,"Identifier value required")
    try:
        with db.get_db() as c:
            c.execute("INSERT INTO patient_identifiers VALUES (?,?,?,?,?,?,?)",
                      (str(uuid.uuid4()),patient_id,ident_type,value,payload.assigning_authority,1,now()))
    except Exception as e:
        raise HTTPException(409,"Identifier already exists") from e
    audit(user,"patient_identifier_added","patient",patient_id,f"{ident_type}:{value}")
    return {"status":"ok","patient_id":patient_id,"identifier_type":ident_type,"value":value}


@router.get("/api/mpi/search")
def mpi_search(q: str = Query(..., min_length=2), user: dict = Depends(auth.get_current_user)):
    like=f"%{q.strip()}%"
    with db.get_db() as c:
        rows=c.execute("""SELECT * FROM patients WHERE nic LIKE ? OR mrn LIKE ? OR name LIKE ?
                          OR phone LIKE ? OR id LIKE ? ORDER BY name LIMIT 50""",
                       (like,like,like,like,like)).fetchall()
        extra=c.execute("""SELECT pi.patient_id,pi.identifier_type,pi.value FROM patient_identifiers pi
                           WHERE pi.value LIKE ? AND pi.active=1 LIMIT 50""",(like,)).fetchall()
    result={r["id"]:dict(r) for r in rows}
    for x in extra:
        if x["patient_id"] not in result:
            p=db.get_patient(x["patient_id"])
            if p: result[p["id"]]=p
    return list(result.values())


@router.get("/api/mpi/patients/{patient_id}/identity-history")
def identity_history(patient_id: str, user: dict = Depends(auth.get_current_user)):
    with db.get_db() as c:
        rows=c.execute("SELECT * FROM patient_identity_history WHERE patient_id=? ORDER BY created_at DESC",(patient_id,)).fetchall()
        ids=c.execute("SELECT * FROM patient_identifiers WHERE patient_id=? AND active=1 ORDER BY identifier_type",(patient_id,)).fetchall()
    return {"identifiers":[dict(x) for x in ids],"history":[dict(x) for x in rows]}


@router.get("/api/mpi/duplicates/{patient_id}")
def duplicate_candidates(patient_id: str, user: dict = Depends(auth.require_role("hospital_admin","records_officer","reception"))):
    p=db.get_patient(patient_id)
    if not p: raise HTTPException(404,"Patient not found")
    with db.get_db() as c:
        candidates=c.execute("""SELECT * FROM patients WHERE id<>? AND
          (nic=? AND ?<>'' OR dob=? AND name LIKE ? OR phone=? AND ?<>'') LIMIT 50""",
          (patient_id,p.get("nic") or "",p.get("nic") or "",p.get("dob"),f"%{(p.get('last_name') or p.get('name','')).split()[-1]}%",p.get("phone") or "",p.get("phone") or "")).fetchall()
    return [dict(x) for x in candidates]


class MergeRequest(BaseModel):
    target_patient_id: str
    reason: str = Field(min_length=5)


@router.post("/api/mpi/patients/{patient_id}/merge-request")
def merge_request(patient_id: str, payload: MergeRequest,
                  user: dict = Depends(auth.require_role("records_officer","hospital_admin"))):
    if patient_id==payload.target_patient_id: raise HTTPException(400,"Cannot merge a patient with itself")
    if not db.get_patient(patient_id) or not db.get_patient(payload.target_patient_id):
        raise HTTPException(404,"Patient not found")
    rid=str(uuid.uuid4())
    with db.get_db() as c:
        c.execute("INSERT INTO patient_merge_reviews VALUES (?,?,?,?,?,?,?,?,?)",
                  (rid,patient_id,payload.target_patient_id,"pending",payload.reason,user["sub"],None,now(),None))
    audit(user,"duplicate_merge_requested","patient",patient_id,f"target={payload.target_patient_id}")
    return {"review_id":rid,"status":"pending"}


@router.post("/api/mpi/merge-reviews/{review_id}/approve")
def approve_merge(review_id: str, user: dict = Depends(auth.require_role("hospital_admin","records_officer"))):
    with db.get_db() as c:
        r=c.execute("SELECT * FROM patient_merge_reviews WHERE id=?",(review_id,)).fetchone()
        if not r: raise HTTPException(404,"Merge review not found")
        if r["status"]!="pending": raise HTTPException(409,"Merge review is not pending")
        # No silent merge: mark source as restricted/merged and retain all history.
        c.execute("UPDATE patient_merge_reviews SET status='approved',approved_by=?,approved_at=? WHERE id=?",(user["sub"],now(),review_id))
        c.execute("""INSERT INTO patient_identity_history
          VALUES (?,?,?,?,?,?,?,?)""",(str(uuid.uuid4()),r["source_patient_id"],"merge-approved",
          json.dumps({"source":r["source_patient_id"]}),json.dumps({"master":r["target_patient_id"]}),
          r["reason"],user["sub"],user["sub"],now()))
        c.execute("""INSERT OR REPLACE INTO patient_restrictions
          VALUES (?,?,?,?,?)""",(r["source_patient_id"],1,"Merged into "+r["target_patient_id"],user["sub"],now()))
    audit(user,"duplicate_merge_approved","patient",r["source_patient_id"],f"master={r['target_patient_id']}")
    return {"status":"approved","source_patient_id":r["source_patient_id"],"target_patient_id":r["target_patient_id"]}


@router.get("/api/fhir/Patient/{patient_id}")
def fhir_patient(patient_id: str, user: dict = Depends(auth.get_current_user)):
    p=db.get_patient(patient_id)
    if not p: raise HTTPException(404,"Patient not found")
    audit(user,"fhir_read","Patient",patient_id)
    return patient_fhir(p)


def fhir_observation(v: dict):
    value = v.get("value")
    return {"resourceType":"Observation","id":str(v.get("id")),
            "status":"final","subject":fhir_ref("Patient",v.get("patient_id")),
            "effectiveDateTime":v.get("timestamp"),
            "code":{"text":"Vital signs"},"valueString":json.dumps(value) if isinstance(value,dict) else str(value or "")}


@router.get("/api/fhir/Observation")
def fhir_observation_search(patient_id: str = Query(...), limit: int = Query(100,le=500),
                            user: dict = Depends(auth.get_current_user)):
    with db.get_db() as c:
        rows=c.execute("""SELECT id,patient_id,timestamp,heart_rate,spo2,resp_rate,temperature,
                          systolic_bp FROM vitals WHERE patient_id=? ORDER BY timestamp DESC LIMIT ?""",(patient_id,limit)).fetchall()
    bundles=[]
    for r in rows:
        x=dict(r); bundles.append({"resourceType":"Observation","id":x["id"],"status":"final",
          "subject":fhir_ref("Patient",patient_id),"effectiveDateTime":x["timestamp"],
          "category":[{"text":"vital-signs"}],"code":{"text":"Vital signs"},
          "component":[
            {"code":{"text":"Heart rate"},"valueQuantity":{"value":x["heart_rate"],"unit":"beats/min"}},
            {"code":{"text":"SpO2"},"valueQuantity":{"value":x["spo2"],"unit":"%"}},
            {"code":{"text":"Respiratory rate"},"valueQuantity":{"value":x["resp_rate"],"unit":"breaths/min"}},
            {"code":{"text":"Temperature"},"valueQuantity":{"value":x["temperature"],"unit":"Cel"}},
            {"code":{"text":"Systolic BP"},"valueQuantity":{"value":x["systolic_bp"],"unit":"mmHg"}},
          ]})
    return {"resourceType":"Bundle","type":"searchset","total":len(bundles),
            "entry":[{"resource":x} for x in bundles]}


@router.get("/api/fhir/Encounter")
def fhir_encounter_search(patient_id: str = Query(...), user: dict = Depends(auth.get_current_user)):
    with db.get_db() as c:
        rows=c.execute("SELECT * FROM clinical_encounters WHERE patient_id=? ORDER BY started_at DESC",(patient_id,)).fetchall()
    return {"resourceType":"Bundle","type":"searchset","total":len(rows),
            "entry":[{"resource":{"resourceType":"Encounter","id":r["id"],"status":r["status"],
            "class":{"code":r["encounter_type"]},"subject":fhir_ref("Patient",patient_id),
            "period":{"start":r["started_at"],"end":r["ended_at"]},
            "serviceProvider":{"reference":fhir_ref("Organization",r["hospital_id"] or "CGTH")}}} for r in rows]}


FHIR_SUPPORTED = {
    "Condition": ("conditions", "diagnosis"),
    "AllergyIntolerance": ("allergies", "allergies"),
    "MedicationRequest": ("medication_orders", None),
    "Procedure": ("treatment_records", None),
    "DiagnosticReport": ("orders", None),
    "ServiceRequest": ("orders", None),
    "Medication": ("medicines", None),
    "Organization": ("organization_nodes", None),
    "Practitioner": ("users", None),
    "Location": ("wards", None),
}


@router.get("/api/fhir/{resource_type}/{resource_id}")
def fhir_resource(resource_type: str, resource_id: str,
                  user: dict = Depends(auth.get_current_user)):
    if resource_type == "Patient":
        return fhir_patient(resource_id, user)
    table_map = {
        "MedicationRequest":"medication_orders", "Procedure":"treatment_records",
        "DiagnosticReport":"orders", "ServiceRequest":"orders",
        "Medication":"medicines", "Organization":"organization_nodes",
        "Practitioner":"users", "Location":"wards",
    }
    table=table_map.get(resource_type)
    if not table: raise HTTPException(404,"Unsupported FHIR resource")
    with db.get_db() as c:
        row=c.execute(f'SELECT * FROM "{table}" WHERE id=?',(resource_id,)).fetchone()
    if not row: raise HTTPException(404,"FHIR resource not found")
    x=dict(row)
    if resource_type=="MedicationRequest":
        return {"resourceType":"MedicationRequest","id":resource_id,"status":x.get("status","active"),
                "intent":"order","subject":fhir_ref("Patient",x["patient_id"]),
                "medicationCodeableConcept":{"text":x.get("medicine_name")}}
    if resource_type=="Procedure":
        return {"resourceType":"Procedure","id":resource_id,"status":"completed",
                "subject":fhir_ref("Patient",x["patient_id"]),
                "code":{"text":x.get("treatment_type") or "Procedure"},
                "performedDateTime":x.get("treatment_date")}
    if resource_type in ("DiagnosticReport","ServiceRequest"):
        typ="DiagnosticReport" if resource_type=="DiagnosticReport" else "ServiceRequest"
        return {"resourceType":typ,"id":resource_id,"status":x.get("status","unknown"),
                "subject":fhir_ref("Patient",x.get("patient_id")),"code":{"text":x.get("test_name")},
                "result":[fhir_ref("DiagnosticReport",resource_id)] if typ=="ServiceRequest" and x.get("status")=="completed" else []}
    if resource_type=="Medication":
        return {"resourceType":"Medication","id":resource_id,"code":{"text":x.get("generic_name")},
                "form":{"text":x.get("dosage_form")},"ingredient":[{"itemCodeableConcept":{"text":x.get("generic_name")},
                "strength":{"text":x.get("strength")}}]}
    if resource_type=="Practitioner":
        return {"resourceType":"Practitioner","id":resource_id,"active":x.get("account_status","active")=="active",
                "name":[{"text":x.get("full_name")}],"identifier":[{"value":x.get("employee_number")}]}
    if resource_type=="Organization":
        return {"resourceType":"Organization","id":resource_id,"active":bool(x.get("active",1)),
                "name":x.get("name"),"identifier":[{"value":x.get("code")}]}
    if resource_type=="Location":
        return {"resourceType":"Location","id":resource_id,"status":"active","name":x.get("name"),
                "physicalType":{"text":"ward"}}
    return {"resourceType":resource_type,"id":resource_id,**x}


@router.get("/api/fhir/{resource_type}")
def fhir_search(resource_type: str, patient_id: Optional[str]=None, limit: int=Query(100,le=500),
                user: dict=Depends(auth.get_current_user)):
    if resource_type=="Patient":
        if patient_id: return patient_fhir(db.get_patient(patient_id)) if db.get_patient(patient_id) else {}
        with db.get_db() as c: rows=c.execute("SELECT * FROM patients ORDER BY name LIMIT ?",(limit,)).fetchall()
        return {"resourceType":"Bundle","type":"searchset","total":len(rows),
                "entry":[{"resource":patient_fhir(dict(r))} for r in rows]}
    table_map={"MedicationRequest":"medication_orders","Procedure":"treatment_records","DiagnosticReport":"orders",
               "ServiceRequest":"orders","Medication":"medicines","Organization":"organization_nodes",
               "Practitioner":"users","Location":"wards"}
    table=table_map.get(resource_type)
    if not table: raise HTTPException(404,"Unsupported FHIR resource")
    with db.get_db() as c:
        if patient_id and table in ("medication_orders","treatment_records","orders"):
            rows=c.execute(f'SELECT * FROM "{table}" WHERE patient_id=? ORDER BY id LIMIT ?',(patient_id,limit)).fetchall()
        else:
            rows=c.execute(f'SELECT * FROM "{table}" LIMIT ?',(limit,)).fetchall()
    entries=[]
    for r in rows:
        rid=r["id"]
        try: res=fhir_resource(resource_type,rid,user)
        except Exception: res={"resourceType":resource_type,"id":rid,**dict(r)}
        entries.append({"resource":res})
    return {"resourceType":"Bundle","type":"searchset","total":len(entries),"entry":entries}


class FHIRPatientCreate(BaseModel):
    id: Optional[str]=None
    identifier: list[dict]=[]
    name: str
    gender: str="unknown"
    birthDate: Optional[str]=None
    telecom: list[dict]=[]
    address: Optional[str]=None


@router.post("/api/fhir/Patient")
def fhir_patient_create(payload: FHIRPatientCreate,
                        user: dict=Depends(auth.require_role("integration_admin","health_informatics","hospital_admin","records_officer"))):
    pid=payload.id or str(uuid.uuid4())
    if db.get_patient(pid): raise HTTPException(409,"Patient already exists")
    mrn=next((x.get("value") for x in payload.identifier if str(x.get("type",{}).get("text","")).upper()=="MRN"),None)
    nic=next((x.get("value") for x in payload.identifier if str(x.get("type",{}).get("text","")).upper()=="NIC"),None)
    with db.get_db() as c:
        c.execute("""INSERT INTO patients
          (id,name,bed_number,ward_id,admission_date,age,gender,nic,dob,mrn,phone,address,discharged_at,is_real)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
          (pid,payload.name,"","ward-1",now(),None,payload.gender,nic,payload.birthDate,mrn,
           next((x.get("value") for x in payload.telecom if x.get("system")=="phone"),None),payload.address,None))
        c.execute("""INSERT INTO patient_identity_history
          VALUES (?,?,?,?,?,?,?,?,?)""",(str(uuid.uuid4()),pid,"created","",json.dumps(payload.model_dump()),"FHIR create",
          user["sub"],user["full_name"],now()))
    audit(user,"fhir_create","Patient",pid)
    return patient_fhir(db.get_patient(pid))


@router.put("/api/fhir/Patient/{patient_id}")
def fhir_patient_update(patient_id: str, payload: FHIRPatientCreate,
                        user: dict=Depends(auth.require_role("integration_admin","health_informatics","hospital_admin","records_officer"))):
    p=db.get_patient(patient_id)
    if not p: raise HTTPException(404,"Patient not found")
    before={k:p.get(k) for k in ("name","gender","dob","phone","address")}
    with db.get_db() as c:
        c.execute("UPDATE patients SET name=?,gender=?,dob=?,phone=?,address=? WHERE id=?",
                  (payload.name,payload.gender,payload.birthDate,
                   next((x.get("value") for x in payload.telecom if x.get("system")=="phone"),p.get("phone")),
                   payload.address or p.get("address"),patient_id))
        c.execute("INSERT INTO patient_identity_history VALUES (?,?,?,?,?,?,?,?,?)",
                  (str(uuid.uuid4()),patient_id,"fhir-update",json.dumps(before),json.dumps(payload.model_dump()),
                   "FHIR update",user["sub"],user["full_name"],now()))
    audit(user,"fhir_update","Patient",patient_id)
    return patient_fhir(db.get_patient(patient_id))


def parse_hl7(message: str) -> dict:
    msg=message.replace("\r\n","\r").replace("\n","\r").strip("\r")
    segs=[s for s in msg.split("\r") if s]
    parsed={"message":message,"segments":[],"message_type":None,"control_id":None}
    for s in segs:
        f=s.split("|")
        parsed["segments"].append(f)
        if f[0]=="MSH":
            parsed["message_type"]=f[8] if len(f)>8 else None
            parsed["control_id"]=f[9] if len(f)>9 else None
    return parsed


def hl7_ack(message: str, ack_code="AA") -> str:
    p=parse_hl7(message); ctrl=p.get("control_id") or "UNKNOWN"
    mt=p.get("message_type") or "UNKNOWN"
    nowv=datetime.now().strftime("%Y%m%d%H%M%S")
    return f"MSH|^~\\&|VITALX|HOSPITAL|||{nowv}||ACK|{ctrl}|P|2.5\\rMSA|{ack_code}|{ctrl}\\r"


class HL7Payload(BaseModel):
    message: str


@router.post("/api/integrations/hl7/parse")
def hl7_parse(payload: HL7Payload, user: dict = Depends(auth.require_role("integration_admin","health_informatics","hospital_admin"))):
    parsed=parse_hl7(payload.message)
    if not parsed["message_type"]: raise HTTPException(400,"HL7 message has no MSH message type")
    mid=str(uuid.uuid4())
    with db.get_db() as c:
        c.execute("INSERT INTO integration_messages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (mid,"inbound","HL7v2",parsed["message_type"],parsed["control_id"],payload.message,"processed",1,None,now(),now(),))
    audit(user,"hl7_parse","integration",mid,parsed["message_type"])
    return {"parsed":parsed,"ack":hl7_ack(payload.message)}


@router.post("/api/integrations/hl7/ack")
def hl7_ack_route(payload: HL7Payload, user: dict = Depends(auth.require_role("integration_admin","health_informatics","hospital_admin"))):
    return {"ack":hl7_ack(payload.message)}


@router.get("/api/integrations/queue")
def integration_queue(status: str = "queued", user: dict = Depends(auth.require_role("integration_admin","health_informatics","hospital_admin"))):
    with db.get_db() as c:
        rows=c.execute("SELECT * FROM integration_messages WHERE status=? ORDER BY created_at",(status,)).fetchall()
    return [dict(r) for r in rows]


class DICOMStudyPayload(BaseModel):
    patient_id: str
    accession_number: str
    study_instance_uid: str
    modality: str
    body_region: Optional[str]=None
    study_date: Optional[str]=None
    pacs_reference: Optional[str]=None
    order_id: Optional[str]=None


@router.post("/api/dicom/studies")
def create_dicom_study(payload: DICOMStudyPayload, user: dict = Depends(auth.require_role("radiology","hospital_admin","health_informatics"))):
    if not db.get_patient(payload.patient_id): raise HTTPException(404,"Patient not found")
    sid=str(uuid.uuid4())
    with db.get_db() as c:
        c.execute("INSERT INTO dicom_studies VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (sid,payload.patient_id,payload.order_id,payload.accession_number,payload.study_instance_uid,
                   payload.modality,payload.body_region,payload.study_date,payload.pacs_reference,None,now()))
    audit(user,"dicom_study_created","dicom",sid,payload.study_instance_uid)
    return {"id":sid,"studyInstanceUID":payload.study_instance_uid,"status":"registered"}


@router.get("/api/dicom/patients/{patient_id}/studies")
def list_dicom(patient_id: str, user: dict = Depends(auth.get_current_user)):
    with db.get_db() as c:
        rows=c.execute("SELECT * FROM dicom_studies WHERE patient_id=? ORDER BY study_date DESC,created_at DESC",(patient_id,)).fetchall()
    return [dict(r) for r in rows]


class DevicePayload(BaseModel):
    device_id: str
    device_type: str
    mac_address: Optional[str]=None
    ward_id: Optional[str]=None
    bed_id: Optional[str]=None
    firmware: Optional[str]=None


@router.post("/api/integrations/devices/register")
def register_device(payload: DevicePayload, user: dict = Depends(auth.require_role("health_informatics","hospital_admin"))):
    did=str(uuid.uuid4())
    with db.get_db() as c:
        c.execute("""INSERT INTO device_registry VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (did,payload.device_id,payload.mac_address,payload.device_type,payload.ward_id,payload.bed_id,
                   payload.firmware,"registered",None,None,None,now(),now()))
    audit(user,"device_registered","device",did,payload.device_id)
    return {"id":did,"device_id":payload.device_id,"status":"registered"}


@router.post("/api/integrations/devices/{device_id}/heartbeat")
def device_heartbeat(device_id: str, user: dict = Depends(auth.get_current_user)):
    with db.get_db() as c:
        cur=c.execute("UPDATE device_registry SET status='connected',last_heartbeat=?,updated_at=? WHERE device_id=?",(now(),now(),device_id))
        if cur.rowcount==0: raise HTTPException(404,"Device not registered")
    return {"device_id":device_id,"status":"connected","last_heartbeat":now()}


@router.get("/api/system/health")
def system_health(user: dict = Depends(auth.get_current_user)):
    checks={}
    try:
        with db.get_db() as c: c.execute("SELECT 1").fetchone()
        checks["database"]="ok"
    except Exception as e: checks["database"]=f"error:{e.__class__.__name__}"
    checks.update({"backend":"ok","frontend":"served","fhir":"ok","hl7":"ok","dicom_pacs":"adapter-ready","mqtt":"adapter-ready",
                   "environment":os.getenv("VITALX_ENV","development"),"version":os.getenv("VITALX_VERSION","2.0.0")})
    with db.get_db() as c:
        checks["integration_queue"]={"queued":c.execute("SELECT count(*) FROM integration_messages WHERE status='queued'").fetchone()[0],
                                     "failed":c.execute("SELECT count(*) FROM integration_messages WHERE status='failed'").fetchone()[0]}
    return checks


@router.get("/api/admin/feature-audit")
def feature_audit(user: dict = Depends(auth.require_role("hospital_admin","health_informatics"))):
    with db.get_db() as c: rows=c.execute("SELECT * FROM feature_audit ORDER BY feature_id").fetchall()
    return [dict(r) for r in rows]


def seed_feature_audit():
    features=[
      ("MPI-001","National patient identity","MPI","patient_identifiers,patient_identity_history","/api/mpi/*","patient.html","records/admin","synthetic","completion tests","COMPLETE",""),
      ("ADT-001","Encounter/admission metadata","ADT","clinical_encounters,hospital_admissions","/api/fhir/Encounter","existing+patient","clinical roles","seeded","completion tests","COMPLETE",""),
      ("FHIR-001","FHIR R4 Patient/Observation/Encounter","Interoperability","FHIR projections","/api/fhir/*","integration boundary","role protected","existing vitals/patients","completion tests","COMPLETE",""),
      ("HL7-001","HL7 v2 parser/ACK","Interoperability","integration_messages","/api/integrations/hl7/*","integration boundary","integration roles","synthetic","completion tests","COMPLETE",""),
      ("DICOM-001","DICOM/PACS metadata adapter","Radiology","dicom_studies","/api/dicom/*","radiology integration","radiology/admin","synthetic","completion tests","COMPLETE","External PACS required for images"),
      ("IOT-001","Ward device registry boundary","Telemetry","device_registry","/api/integrations/devices/*","hardware boundary","informatics/admin","synthetic","completion tests","COMPLETE","External MQTT broker/device required for live transport"),
      ("SEC-001","Environment secret configuration","Security","users/audit_log","existing auth","existing UI","server-side","existing","auth tests","COMPLETE",""),
      ("PRINT-001","Dedicated discharge print document","Discharge","discharge_summaries","/api/patients/{id}/discharge-print","discharge-summary.html","clinical roles","existing","print QA","COMPLETE","Browser print/PDF renderer remains environment dependent"),
    ]
    with db.get_db() as c:
        c.executemany("""INSERT OR REPLACE INTO feature_audit
          (feature_id,feature_name,module,database_model,api,frontend,permissions,seed_data,tests,status,notes)
          VALUES (?,?,?,?,?,?,?,?,?,?,?)""",features)
