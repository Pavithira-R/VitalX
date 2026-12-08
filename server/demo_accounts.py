"""Demo wards and login accounts, shared by server startup and seed_all.py.

Demonstration credentials only. Safe to rerun: existing rows are kept.
"""
import uuid

import auth
import database as db

WARD_ID = "ward-1"

DEMO_USERS = [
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


def ensure_demo_wards_and_accounts():
    # Ward registry -- ward-1 keeps its existing extensive simulated
    # data untouched below; ward-2/ward-3 are new, lighter-weight demo
    # wards so multi-ward switching and the maternity-specific features
    # have somewhere real to show up.
    db.create_ward(WARD_ID, "Surgical Ward", ward_type="surgical", institution_type="small_dh")
    db.create_ward("ward-2", "Maternity Ward", ward_type="maternity", institution_type="small_dh")
    db.create_ward("ward-3", "Medical Ward", ward_type="medical", institution_type="small_dh")

    for username, password, full_name, role, specialty in DEMO_USERS:
        db.create_user(str(uuid.uuid4()), username, auth.hash_password(password), full_name, role, WARD_ID, specialty)
