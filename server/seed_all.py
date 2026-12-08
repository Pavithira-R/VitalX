"""One-command development seed.

Safe to rerun: the existing seed modules are idempotent and the completion
schema uses CREATE IF NOT EXISTS/UPSERT semantics.
"""
import os, uuid
import database as db
import auth
from completion import init_completion_schema, seed_feature_audit

DEMO_ACCOUNTS=[
("hospital_admin","VitalX Development Admin","Hospital Administrator","hospital_admin"),
("icu_doctor","VitalX ICU Doctor","ICU Doctor","icu_doctor"),
("ward_doctor","VitalX Ward Doctor","Doctor","doctor"),
("nurse_medical","VitalX Medical Ward Nurse","Staff Nurse","staff_nurse"),
("nurse_surgical","VitalX Surgical Ward Nurse","Staff Nurse","staff_nurse"),
("icu_nurse","VitalX ICU Nurse","ICU Nurse","icu_nurse"),
("pharm_dispenser","VitalX Pharmacist","Pharmacist","pharmacist"),
("lab_technologist","VitalX Laboratory Technologist","MLT","mlt"),
("radiologist","VitalX Radiologist","Radiologist","radiology"),
("ot_nurse","VitalX OT Nurse","OT Nurse","ot"),
("medical_records","VitalX Medical Records","Medical Records Officer","medical_records"),
("store_keeper","VitalX Store Keeper","Store Keeper","store_keeper"),
]


def main():
    db.init_db(); db.seed_reference_data(); db.seed_his_master_data(); db.seed_enterprise_catalog()
    init_completion_schema(); seed_feature_audit()
    # The clinical seeders link records to these wards and staff accounts.
    from demo_accounts import ensure_demo_wards_and_accounts
    ensure_demo_wards_and_accounts()
    import seed_demo_data, seed_full_demo_data
    seed_demo_data.main(); seed_full_demo_data.main()
    import expand_final_demo
    expand_final_demo.main()
    path=os.path.join(os.path.dirname(__file__),"test_credentials.txt")
    with open(path,"w",encoding="utf-8") as f:
        f.write("=== VITALX SRI LANKA GOVERNMENT HIS - LOCAL TEST ACCOUNTS ===\n\n")
        for username,full_name,role_label,role in DEMO_ACCOUNTS:
            uid=str(uuid.uuid4())
            existing=db.get_user_by_username(username)
            if not existing:
                db.create_user(uid,username,auth.hash_password("VitalX-Demo-2026!"),full_name,role,"ward-1",None)
            f.write(f"Role: {role_label}\nUsername: {username}\nPassword: VitalX-Demo-2026!\n\n")
    print(f"Seed complete. Credentials: {path}")

if __name__=="__main__":
    main()
