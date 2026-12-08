"""Idempotent VitalX database migration entry point."""
import database as db
from completion import init_completion_schema, seed_feature_audit

if __name__ == "__main__":
    db.init_db()
    db.seed_reference_data()
    db.seed_his_master_data()
    db.seed_enterprise_catalog()
    init_completion_schema()
    seed_feature_audit()
    print("VitalX migrations complete.")
