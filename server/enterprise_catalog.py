"""Enterprise Sri Lankan government-hospital people, organization and access catalogue."""

POSITIONS = [
    # Leadership
    ("Hospital Director", "Leadership"), ("Deputy Director", "Leadership"),
    ("Medical Administrator", "Leadership"), ("Deputy Medical Administrator", "Leadership"),
    ("Chief Nursing Officer", "Leadership"), ("Chief Accounting/Finance Officer", "Leadership"),
    ("Administrative Officer", "Leadership"), ("Planning Officer", "Leadership"),
    ("Quality Management Officer", "Leadership"), ("Health Informatics Officer", "Leadership"),
    # Medical
    ("Consultant", "Medical"), ("Specialist Medical Officer", "Medical"), ("Medical Officer", "Medical"),
    ("Intern Medical Officer", "Medical"), ("Postgraduate Trainee", "Medical"),
    ("Surgeon", "Medical"), ("Consultant Surgeon", "Medical"), ("Physician", "Medical"), ("Anaesthetist", "Medical"),
    ("Obstetrician", "Medical"), ("Obstetric Medical Officer", "Medical"), ("Gynaecologist", "Medical"), ("Paediatrician", "Medical"), ("Paediatric Medical Officer", "Medical"),
    ("Psychiatrist", "Medical"), ("Cardiologist", "Medical"), ("Neurologist", "Medical"),
    ("Nephrologist", "Medical"), ("Oncologist", "Medical"), ("Orthopaedic Specialist", "Medical"),
    ("ENT Specialist", "Medical"), ("Ophthalmologist", "Medical"), ("Dermatologist", "Medical"),
    ("Radiologist", "Medical"), ("Pathologist", "Medical"), ("Dental Surgeon", "Dental"),
    # Nursing
    ("Chief Nursing Officer", "Nursing"), ("Nursing Administrator", "Nursing"), ("Ward Sister", "Nursing"),
    ("Nursing Officer", "Nursing"), ("ICU Nursing Officer", "Nursing"), ("ICU Nurse-in-charge", "Nursing"),
    ("OT Nursing Officer", "Nursing"), ("Scrub Nurse", "Nursing"), ("Circulating Nurse", "Nursing"),
    ("Recovery/PACU Nurse", "Nursing"), ("Emergency Nursing Officer", "Nursing"), ("Triage Nurse", "Nursing"),
    ("Infection Control Nurse", "Nursing"), ("Paediatric Nurse", "Nursing"), ("NICU Nurse", "Nursing"),
    ("Psychiatric Nursing Officer", "Nursing"), ("Midwife", "Nursing"), ("Labour-room Nurse", "Nursing"), ("Maternity Ward Nurse", "Nursing"), ("Neonatal Staff", "Nursing"), ("Nursing Student/Trainee", "Nursing"),
    # Diagnostics
    ("Laboratory Manager", "Laboratory"), ("Medical Laboratory Technologist", "Laboratory"),
    ("Laboratory Assistant", "Laboratory"), ("Specimen Collection Staff", "Laboratory"),
    ("Radiographer", "Radiology"), ("Radiology Assistant", "Radiology"), ("Cardiographer", "Radiology"),
    # Pharmacy/blood/OT/ICU/emergency
    ("Chief/Senior Pharmacist", "Pharmacy"), ("Pharmacist", "Pharmacy"), ("Dispenser", "Pharmacy"), ("Pharmacy Assistant", "Pharmacy"),
    ("Blood Bank Medical Officer", "Blood Bank"), ("Transfusion Medicine Specialist", "Blood Bank"),
    ("Blood Bank Officer", "Blood Bank"), ("MLT", "Blood Bank"), ("MLT — Blood Bank", "Blood Bank"), ("Donor Registration Officer", "Blood Bank"),
    ("Blood Collection Staff", "Blood Bank"), ("Component Processing Staff", "Blood Bank"), ("Blood Inventory Officer", "Blood Bank"),
    ("OT Manager", "Operating Theatre"), ("Surgical Medical Officer", "Operating Theatre"),
    ("Theatre Technician", "Operating Theatre"), ("OT Assistant", "Operating Theatre"), ("CSSD Liaison", "Operating Theatre"),
    ("ICU Consultant", "ICU"), ("ICU Medical Officer", "ICU"), ("ICU Technician", "ICU"), ("Critical-care Support Staff", "ICU"),
    ("Emergency Consultant", "Emergency"), ("Emergency Medical Officer", "Emergency"),
    ("Emergency Registrar/Trainee", "Emergency"), ("Emergency Technician", "Emergency"), ("Resuscitation Team Member", "Emergency"),
    # Allied/mental/dental/records/admin/IT/governance
    ("Physiotherapist", "Allied Health"), ("Occupational Therapist", "Allied Health"),
    ("Speech & Language Therapist", "Allied Health"), ("Audiology Staff", "Allied Health"),
    ("Dietitian/Nutritionist", "Allied Health"), ("Counsellor", "Allied Health"), ("Social Worker", "Allied Health"),
    ("Consultant Dental Surgeon", "Dental"), ("Dental Therapist/Technician", "Dental"), ("Dental Assistant", "Dental"),
    ("Medical Records Officer", "Medical Records"), ("Medical Records Clerk", "Medical Records"), ("BHT/File Clerk", "Medical Records"),
    ("Record Retrieval Officer", "Medical Records"), ("Record Scanning Officer", "Medical Records"), ("Medical Coding Officer", "Medical Records"),
    ("Statistics Officer", "Medical Records"), ("Release-of-Information Officer", "Medical Records"), ("Medical Statistics Officer", "Statistics"),
    ("HR/Establishment Officer", "Administration"), ("Management Assistant", "Administration"), ("Finance Officer", "Finance"),
    ("Accountant", "Finance"), ("Procurement Officer", "Procurement"), ("Storekeeper", "Stores"), ("Inventory Officer", "Stores"),
    ("System Administrator", "IT"), ("Database Administrator", "IT"), ("Network Administrator", "IT"),
    ("Application Support Officer", "IT"), ("Biomedical/IoT Administrator", "IT"), ("Information Security Officer", "Cybersecurity"),
    ("Data Protection/Privacy Officer", "Privacy"), ("Quality Management Officer", "Quality"),
    ("Infection Control Consultant/Medical Officer", "Infection Control"), ("Infection Control Assistant", "Infection Control"),
    ("AMS Lead", "Antimicrobial Stewardship"), ("Microbiologist", "Antimicrobial Stewardship"), ("Infectious Disease Representative", "Antimicrobial Stewardship"), ("Infectious Disease Clinical Representative", "Antimicrobial Stewardship"),
    ("Biomedical Engineer", "Biomedical Division"), ("Biomedical Technician", "Biomedical Division"), ("Biomedical Equipment Officer", "Biomedical Division"),
    ("CSSD Manager", "CSSD"), ("Sterilization Technician", "CSSD"), ("CSSD Assistant", "CSSD"),
    ("Ambulance Dispatcher", "Transport"), ("Ambulance Driver", "Transport"), ("Ambulance Crew", "Transport"), ("Transport Officer", "Transport"),
    ("Public Health Officer", "Public Health"), ("Disease Surveillance Officer", "Public Health"), ("Immunization Officer", "Public Health"), ("AMR/Stewardship Coordinator", "Public Health"),
    ("Medico-Legal Officer", "Legal"), ("Evidence Custodian", "Legal"), ("Mortuary Officer", "Mortuary"), ("Mortuary Assistant", "Mortuary"),
    ("Legal/Compliance Officer", "Legal"), ("Disaster Management Officer", "Disaster Management"),
    ("Housekeeping Supervisor", "Support Services"), ("Housekeeping Staff", "Support Services"), ("Linen Manager", "Support Services"),
    ("Laundry Staff", "Support Services"), ("Waste Management Officer", "Support Services"), ("Waste Staff", "Support Services"),
    ("Diet Service/Kitchen Staff", "Support Services"), ("Security Officer/Guard", "Support Services"), ("Patient Relations Officer", "Support Services"),
    ("Public Relations Officer", "Support Services"),
    # HIS application roles
    ("Hospital Application Administrator", "HIS Administration"), ("Integration Administrator", "HIS Administration"),
    ("FHIR/HL7 Interface Administrator", "HIS Administration"), ("PACS Administrator", "HIS Administration"),
    ("LIS Administrator", "HIS Administration"), ("Pharmacy System Administrator", "HIS Administration"), ("Reporting Administrator", "HIS Administration"),
]

DEPARTMENTS = [
    "Hospital Administration", "Director's Office", "Medical Administration", "Nursing Division", "General Medicine",
    "Cardiology", "Neurology", "Nephrology", "General Surgery", "Orthopaedics", "Obstetrics & Gynaecology", "Paediatrics",
    "Psychiatry", "Oncology", "ENT", "Ophthalmology", "Dermatology", "Anaesthesiology", "Emergency / ETU", "ICU",
    "Operating Theatre", "Radiology", "Laboratory", "Haematology", "Biochemistry", "Microbiology", "Histopathology",
    "Serology", "Molecular/PCR", "Blood Bank", "Pharmacy", "Allied Health", "Dental", "Medical Records", "Statistics",
    "Finance", "Administration", "HR / Establishment", "Stores & Procurement", "Digital Health / IT", "Cybersecurity",
    "Privacy & Compliance", "Quality Management", "Infection Control", "Antimicrobial Stewardship", "Biomedical Division",
    "CSSD", "Transport", "Public Health", "Legal / Medico-Legal", "Mortuary", "Support Services", "HIS Administration"
]

ROLE_PERMISSIONS = {
    "hospital_admin": ["admin:all","staff:manage","users:manage","roles:manage","permissions:manage","masterdata:manage","audit:read","clinical:oversight","security:manage","backup:manage","system:health"],
    "doctor": ["patient:read","clinical:write","prescribe","discharge","specialist:refer","lab:order","radiology:order","treatment:write","clinical:privileges"],
    "nurse": ["patient:read","vitals:write","nursing:write","medication:administer","adt:manage","treatment:write"],
    "mlt": ["lab:receive","lab:test","lab:result","specimen:manage"], "pathology": ["lab:verify","lab:report"],
    "radiology": ["radiology:register","radiology:perform","radiology:report"], "pharmacist": ["pharmacy:verify","pharmacy:dispense","inventory:manage"],
    "biomedical_engineer": ["biomed:registry","biomed:calibration","biomed:maintenance","biomed:breakdown","biomed:service"],
    "biomedical_technician": ["biomed:maintenance","biomed:breakdown","biomed:service"], "health_informatics": ["his:configure","integration:manage","terminology:manage","dataquality:manage"],
    "records_officer": ["records:manage","statistics:manage","release:approved"], "quality_officer": ["quality:manage","incident:review","patient_safety:manage"],
    "privacy_officer": ["privacy:manage","disclosure:review"], "finance_officer": ["finance:manage","procurement:approve"], "storekeeper": ["stores:receive","stores:issue","inventory:manage"],
    "blood_bank": ["blood:donor","blood:screen","blood:crossmatch","blood:issue","blood:transfusion"], "ot": ["ot:request","ot:schedule","ot:record"],
    "icu": ["icu:monitor","icu:admit","icu:transfer"], "allied_service": ["service:referral","service:complete"],
    "reception": ["registration:create","patient:search","opd:queue"], "dispatcher": ["ambulance:dispatch","transfer:manage"],
    "ambulance_crew": ["ambulance:tracking","transfer:handover"], "receiving_nurse": ["transfer:receive","patient:read"],
    "housekeeping": ["housekeeping:tasks"], "patient": ["patient:self:read"]
}


# ---------------------------------------------------------------------------
# VitalX position access profiles
# ---------------------------------------------------------------------------
# A position is the human/job role.  The security role remains a small,
# enforceable set of application roles; this prevents 158 job titles from
# becoming 158 independent authorization implementations.
DIVISION_ACCESS = {
    "Leadership": {
        "role": "hospital_admin",
        "tools": ["Command Centre", "Staff Directory", "Roster", "Quality", "Finance", "Audit Log"],
        "features": ["Hospital command dashboard", "Staff and account control", "KPI oversight", "Audit and compliance"],
    },
    "Medical": {
        "role": "doctor",
        "tools": ["Patient Chart", "Orders", "Prescribing", "Referrals", "Discharge"],
        "features": ["Clinical documentation", "Diagnostic ordering", "Medication prescribing", "Specialist workflow"],
    },
    "Nursing": {
        "role": "nurse",
        "tools": ["Ward Board", "Vitals", "Medication Administration", "Care Plans", "Handover", "Tasks"],
        "features": ["Nursing assessment", "Care planning", "Medication administration", "Shift handover", "Risk screening"],
    },
    "Laboratory": {
        "role": "mlt",
        "tools": ["LIS Queue", "Specimen Tracking", "Result Entry", "QC"],
        "features": ["Collection and accessioning", "Specimen rejection/recollection", "Result verification workflow", "Turnaround monitoring"],
    },
    "Radiology": {
        "role": "radiology",
        "tools": ["Radiology Worklist", "Modality Queue", "PACS", "Reporting"],
        "features": ["Study performance", "DICOM/PACS reference", "Structured reporting", "Critical-result workflow"],
    },
    "Pharmacy": {
        "role": "pharmacist",
        "tools": ["Prescription Queue", "Verification", "Dispensing", "Inventory", "ADR"],
        "features": ["Clinical verification", "Dispensing", "Batch/expiry control", "Controlled-drug register", "Medication reconciliation"],
    },
    "Blood Bank": {
        "role": "blood_bank",
        "tools": ["Donor Register", "Screening", "Crossmatch", "Inventory", "Issue", "Transfusion"],
        "features": ["Donor workflow", "Component processing", "Crossmatch", "Emergency release", "Transfusion reaction tracking"],
    },
    "Operating Theatre": {
        "role": "ot",
        "tools": ["OT Schedule", "Pre-op", "WHO Checklist", "Operation Note", "PACU"],
        "features": ["Surgical booking", "Team assignment", "Anaesthesia record", "Implant/specimen tracking", "Recovery workflow"],
    },
    "ICU": {
        "role": "icu",
        "tools": ["ICU Board", "Observations", "Ventilator", "Infusions", "Lines", "Fluid Balance"],
        "features": ["Critical-care observations", "Ventilator documentation", "Infusion management", "Device/line tracking", "ICU transfer"],
    },
    "Emergency": {
        "role": "doctor",
        "tools": ["Triage", "Resuscitation", "Emergency Orders", "Transfers", "Medico-Legal Flag"],
        "features": ["Emergency triage", "Resuscitation record", "Trauma workflow", "Rapid diagnostics", "Transfer/admission"],
    },
    "Allied Health": {
        "role": "allied_service",
        "tools": ["Referral Queue", "Assessment", "Therapy Notes", "Care Goals"],
        "features": ["Allied-health assessment", "Treatment plans", "Progress notes", "Interdisciplinary referrals"],
    },
    "Dental": {
        "role": "doctor",
        "tools": ["Dental Chart", "Procedure Notes", "Orders", "Discharge"],
        "features": ["Dental assessment", "Procedure documentation", "Imaging/lab ordering", "Follow-up"],
    },
    "Medical Records": {
        "role": "records_officer",
        "tools": ["BHT Tracker", "Scanning", "Coding", "Archive", "Release of Information"],
        "features": ["File movement", "Scanning/indexing", "ICD coding", "Archive/retention", "Approved disclosure"],
    },
    "Statistics": {
        "role": "records_officer",
        "tools": ["Statistics", "Returns", "KPI Reports", "Data Quality"],
        "features": ["Daily/monthly returns", "Bed occupancy", "Morbidity/mortality", "Data-quality checks"],
    },
    "Administration": {
        "role": "hospital_admin",
        "tools": ["HR", "Roster", "Procurement", "Documents", "Approvals"],
        "features": ["Personnel administration", "Leave/attendance", "Procurement workflow", "Administrative approvals"],
    },
    "Finance": {
        "role": "finance_officer",
        "tools": ["Billing", "Receipts", "Refunds", "Payer Accounts", "Finance Reports"],
        "features": ["Patient billing", "Cashier reconciliation", "Payer balances", "Refund/waiver controls"],
    },
    "Procurement": {
        "role": "finance_officer",
        "tools": ["Purchase Requests", "RFQ", "Quotation Comparison", "Purchase Orders", "GRN"],
        "features": ["Tender/RFQ workflow", "Supplier management", "PO approval", "Goods receiving"],
    },
    "Stores": {
        "role": "storekeeper",
        "tools": ["Stock Ledger", "Bin Cards", "Issue", "Transfer", "Stock Count"],
        "features": ["Batch/expiry", "Reorder levels", "Stock transfers", "Reconciliation", "Disposal"],
    },
    "IT": {
        "role": "health_informatics",
        "tools": ["System Health", "Users", "Integrations", "Terminology", "Data Quality"],
        "features": ["HIS configuration", "Interface monitoring", "Database/network operations", "Application support"],
    },
    "Cybersecurity": {
        "role": "health_informatics",
        "tools": ["Security Events", "Access Reviews", "MFA", "Privileged Accounts", "Incident Response"],
        "features": ["Suspicious-access monitoring", "Access certification", "Security incident workflow", "Privileged-access oversight"],
    },
    "Privacy": {
        "role": "privacy_officer",
        "tools": ["Disclosure Review", "Consent", "Privacy Requests", "Audit"],
        "features": ["Data-access review", "Release authorization", "Privacy incidents", "Consent governance"],
    },
    "Quality": {
        "role": "quality_officer",
        "tools": ["Incidents", "CAPA", "Audits", "Quality Indicators", "Patient Safety"],
        "features": ["Near-miss reporting", "Root-cause analysis", "Corrective actions", "Quality dashboards"],
    },
    "Infection Control": {
        "role": "quality_officer",
        "tools": ["HAI Surveillance", "Isolation", "Outbreaks", "Hand Hygiene", "PPE Audits"],
        "features": ["Isolation management", "HAI investigation", "Outbreak tracking", "Infection-control rounds"],
    },
    "Antimicrobial Stewardship": {
        "role": "doctor",
        "tools": ["AMS Review", "Microbiology", "Antibiotic Audit", "AMR Dashboard"],
        "features": ["Antibiotic review", "Culture-guided stewardship", "AMR surveillance", "Interdisciplinary review"],
    },
    "Biomedical Division": {
        "role": "biomedical_engineer",
        "tools": ["Equipment Registry", "Calibration", "Maintenance", "Breakdown Calls", "Service History"],
        "features": ["Asset lifecycle", "Preventive maintenance", "Calibration", "Breakdown management", "Warranty tracking"],
    },
    "CSSD": {
        "role": "ot",
        "tools": ["Instrument Sets", "Sterilization Cycles", "Indicators", "Issue/Return"],
        "features": ["Autoclave cycle records", "Failed-cycle workflow", "Instrument traceability", "Surgical set release"],
    },
    "Transport": {
        "role": "dispatcher",
        "tools": ["Dispatch Board", "Vehicle Status", "Crew Roster", "Trip Log", "Handover"],
        "features": ["Ambulance dispatch", "Driver/crew assignment", "Inter-facility transfer", "Vehicle tracking"],
    },
    "Public Health": {
        "role": "quality_officer",
        "tools": ["Surveillance", "Disease Notifications", "Immunization", "AMR"],
        "features": ["Disease surveillance", "Immunization reporting", "Public-health alerts", "AMR coordination"],
    },
    "Legal": {
        "role": "privacy_officer",
        "tools": ["MLC Register", "Evidence", "Chain of Custody", "Court Documents"],
        "features": ["Medico-legal case tracking", "Evidence custody", "Restricted records", "Court workflow"],
    },
    "Mortuary": {
        "role": "privacy_officer",
        "tools": ["Mortuary Register", "Body Identification", "Storage", "Release"],
        "features": ["Death workflow", "Medico-legal hold", "Next-of-kin verification", "Body release"],
    },
    "Disaster Management": {
        "role": "hospital_admin",
        "tools": ["Incident Command", "Surge Capacity", "Evacuation", "Emergency Roster"],
        "features": ["Disaster activation", "Surge planning", "Evacuation coordination", "Command reporting"],
    },
    "Support Services": {
        "role": "housekeeping",
        "tools": ["Task Board", "Work Orders", "Linen", "Waste", "Patient Services"],
        "features": ["Housekeeping tasks", "Laundry/linen tracking", "Waste workflows", "Patient-support requests"],
    },
    "HIS Administration": {
        "role": "health_informatics",
        "tools": ["Application Admin", "FHIR/HL7", "PACS", "LIS", "Pharmacy", "Reporting"],
        "features": ["Interface administration", "Application configuration", "Integration monitoring", "Reporting administration"],
    },
}

POSITION_OVERRIDES = {
    "Hospital Director": {"role": "hospital_admin"},
    "Chief Accounting/Finance Officer": {"role": "finance_officer"},
    "Finance Officer": {"role": "finance_officer"},
    "Accountant": {"role": "finance_officer"},
    "Storekeeper": {"role": "storekeeper"},
    "Inventory Officer": {"role": "storekeeper"},
    "Procurement Officer": {"role": "finance_officer"},
    "Health Informatics Officer": {"role": "health_informatics"},
    "Information Security Officer": {"role": "health_informatics"},
    "Data Protection/Privacy Officer": {"role": "privacy_officer"},
    "Quality Management Officer": {"role": "quality_officer"},
    "Pathologist": {"role": "pathology"},
    "Microbiologist": {"role": "pathology"},
    "Radiologist": {"role": "radiology"},
    "Radiographer": {"role": "radiology"},
    "Radiology Assistant": {"role": "radiology"},
    "Cardiographer": {"role": "radiology"},
    "Pharmacist": {"role": "pharmacist"},
    "Chief/Senior Pharmacist": {"role": "pharmacist"},
    "Dispenser": {"role": "pharmacist"},
    "Pharmacy Assistant": {"role": "pharmacist"},
    "Biomedical Engineer": {"role": "biomedical_engineer"},
    "Biomedical Technician": {"role": "biomedical_technician"},
    "Biomedical Equipment Officer": {"role": "biomedical_engineer"},
    "Ambulance Driver": {"role": "ambulance_crew"},
    "Ambulance Crew": {"role": "ambulance_crew"},
    "Receiving Nurse": {"role": "receiving_nurse"},
    "Ambulance Dispatcher": {"role": "dispatcher"},
    "Medical Records Officer": {"role": "records_officer"},
    "Medical Statistics Officer": {"role": "records_officer"},
    "Statistics Officer": {"role": "records_officer"},
}

POSITION_DIVISION_OVERRIDES = {
    "Health Informatics Officer": "IT",
    "Chief Nursing Officer": "Leadership",
    "Quality Management Officer": "Quality",
}

SPECIALTY_BY_POSITION = {
    "Cardiologist": "cardiology", "Neurologist": "neurology", "Nephrologist": "nephrology",
    "Oncologist": "oncology", "Orthopaedic Specialist": "orthopedics", "ENT Specialist": "ent",
    "Ophthalmologist": "ophthalmology", "Dermatologist": "dermatology",
    "Anaesthetist": "anaesthesiology", "Obstetrician": "obstetrics_gynaecology",
    "Gynaecologist": "obstetrics_gynaecology", "Paediatrician": "paediatrics",
    "Psychiatrist": "psychiatry", "Surgeon": "general_surgery", "Consultant Surgeon": "general_surgery", "Physician": "general_medicine",
    "Consultant": "general_medicine", "Specialist Medical Officer": "general_medicine",
    "Intern Medical Officer": "general_medicine", "Postgraduate Trainee": "general_medicine",
    "Medical Officer": "general_medicine", "ICU Consultant": "intensive_care",
    "Emergency Consultant": "emergency_medicine", "Emergency Medical Officer": "emergency_medicine",
    "Surgical Medical Officer": "general_surgery", "Consultant Surgeon": "general_surgery", "Obstetric Medical Officer": "obstetrics_gynaecology", "Paediatric Medical Officer": "paediatrics", "Blood Bank Medical Officer": "transfusion_medicine",
    "Transfusion Medicine Specialist": "transfusion_medicine",
}

def position_access_profile(title, division):
    """Return the application role plus user-facing tools/features for a job title."""
    base = DIVISION_ACCESS.get(division, {
        "role": "hospital_admin",
        "tools": ["Staff Directory"],
        "features": ["Personnel record"],
    })
    override = POSITION_OVERRIDES.get(title, {})
    return {
        "role": override.get("role", base["role"]),
        "tools": list(base["tools"]),
        "features": list(base["features"]),
        "division": division,
        "position": title,
        "specialty": SPECIALTY_BY_POSITION.get(title),
    }

def position_slug(title):
    import re
    value = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return value[:48] or "staff"

def position_division(title):
    for item_title, division in POSITIONS:
        if item_title == title:
            return division
    return None

def resolve_position_division(title, department=None):
    """Infer an access division for legacy/specific titles outside the catalogue."""
    if title in POSITION_DIVISION_OVERRIDES:
        return POSITION_DIVISION_OVERRIDES[title]
    exact = position_division(title)
    if exact:
        return exact
    text = f"{title or ''} {department or ''}".lower()
    keyword_map = [
        (("radiolog", "radiograph", "pacs", "cardiograph"), "Radiology"),
        (("patholog", "laboratory", "mlt", "microbiolog", "specimen"), "Laboratory"),
        (("pharmac", "dispenser"), "Pharmacy"),
        (("blood bank", "transfusion"), "Blood Bank"),
        (("operating theatre", "theatre", "surgic"), "Operating Theatre"),
        (("icu", "intensiv", "critical care"), "ICU"),
        (("emergency", "receiving", "triage"), "Emergency"),
        (("nurs", "midwife", "ward sister"), "Nursing"),
        (("allied health", "physio", "therap"), "Allied Health"),
        (("physiotherap", "occupational therap", "speech", "audiolog", "dietitian", "counsell", "social work"), "Allied Health"),
        (("dental",), "Dental"),
        (("record", "coding", "bht", "statistics"), "Medical Records"),
        (("finance", "account"), "Finance"),
        (("procurement",), "Procurement"),
        (("store", "inventory"), "Stores"),
        (("biomedical",), "Biomedical Division"),
        (("cssd", "steril"), "CSSD"),
        (("ambulance", "transport", "dispatcher"), "Transport"),
        (("quality",), "Quality"),
        (("privacy", "data protection"), "Privacy"),
        (("infection control",), "Infection Control"),
        (("it", "informatics", "system administrator", "database administrator", "network administrator"), "IT"),
    ]
    for keywords, division in keyword_map:
        if any(k in text for k in keywords):
            return division
    if any(k in text for k in ("director", "administrator", "planning", "management", "administrative")):
        return "Leadership"
    return "Medical" if "doctor" in text or "consultant" in text or "physician" in text else "Support Services"
