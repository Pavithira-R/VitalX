"""
database.py — SQLite storage for patients, vitals readings, and alerts.

Deliberately simple (no ORM) since this is a demo-scoped server, not the
full Postgres/Redis/RabbitMQ backend from the original architecture.
Swap this module out for the real backend later without touching the
rest of the server code, since everything else talks to it only through
the functions defined here.
"""

import sqlite3
import os
import uuid
import json
from enterprise_catalog import POSITIONS, DEPARTMENTS, ROLE_PERMISSIONS, position_access_profile, position_slug, position_division, resolve_position_division
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager

from config import DB_PATH

db_dir = os.path.dirname(DB_PATH)
if db_dir:
    os.makedirs(db_dir, exist_ok=True)


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,  -- 'nurse','doctor','hospital_admin','pharmacist','radiology','pathology','mlt','reception','dispatcher','ambulance_crew','receiving_nurse','patient'
            ward_id TEXT NOT NULL DEFAULT 'ward-1',
            specialty TEXT  -- for doctors only: 'cardiology','neurology','general_surgery', etc. NULL for other roles.
        );

        CREATE TABLE IF NOT EXISTS patients (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            bed_number TEXT NOT NULL,
            ward_id TEXT NOT NULL DEFAULT 'ward-1',
            surgery_type TEXT,
            is_real INTEGER NOT NULL DEFAULT 0,  -- 1 if fed by real ESP32 hardware
            admission_date TEXT NOT NULL,
            discharged_at TEXT,                   -- NULL while still admitted
            acuity_level TEXT NOT NULL DEFAULT 'medium',  -- 'low', 'medium', 'high'
            isolation_required INTEGER NOT NULL DEFAULT 0,
            age INTEGER,
            gender TEXT,
            blood_group TEXT,
            allergies TEXT,
            current_medications_at_admission TEXT,
            pre_existing_conditions TEXT,
            emergency_contact_name TEXT,
            emergency_contact_phone TEXT,
            emergency_contact_relationship TEXT,
            admission_type TEXT,
            chief_complaint TEXT
        );

        CREATE TABLE IF NOT EXISTS beds (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            bed_number TEXT NOT NULL,
            room_number TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'vacant',  -- 'vacant', 'occupied', 'reserved', 'cleaning'
            current_patient_id TEXT,                -- NULL unless status='occupied'
            isolation_capable INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            UNIQUE(ward_id, bed_number)
        );

        CREATE TABLE IF NOT EXISTS adt_events (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            event_type TEXT NOT NULL,   -- 'admit', 'discharge', 'transfer'
            from_bed_id TEXT,
            to_bed_id TEXT,
            performed_by_name TEXT NOT NULL,
            notes TEXT,
            timestamp TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            order_type TEXT NOT NULL,    -- 'lab' or 'radiology'
            test_name TEXT NOT NULL,
            priority TEXT NOT NULL DEFAULT 'routine',  -- 'routine', 'urgent', 'stat'
            status TEXT NOT NULL DEFAULT 'ordered',    -- 'ordered', 'in_progress', 'completed', 'cancelled'
            ordered_by_id TEXT NOT NULL,
            ordered_by_name TEXT NOT NULL,
            result_text TEXT,
            remarks TEXT,
            result_file_path TEXT,
            result_entered_by TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS medication_orders (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            medicine_name TEXT NOT NULL,
            dosage TEXT NOT NULL,
            route TEXT NOT NULL,          -- 'oral','IV','IM','subcutaneous','topical'
            frequency TEXT NOT NULL,      -- e.g. 'twice daily', 'q6h', 'once'
            status TEXT NOT NULL DEFAULT 'ordered',  -- 'ordered','dispensed','administered','discontinued'
            ordered_by_id TEXT NOT NULL,
            ordered_by_name TEXT NOT NULL,
            pharmacist_notes TEXT,
            dispensed_by TEXT,
            dispensed_at TEXT,
            administered_by TEXT,
            administered_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ward_inventory (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            medicine_name TEXT NOT NULL,
            quantity_on_hand INTEGER NOT NULL DEFAULT 0,
            unit TEXT NOT NULL DEFAULT 'units',
            reorder_threshold INTEGER NOT NULL DEFAULT 10,
            updated_at TEXT NOT NULL,
            UNIQUE(ward_id, medicine_name)
        );

        CREATE TABLE IF NOT EXISTS referrals (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            specialty TEXT NOT NULL,       -- 'cardiology','neurology','nephrology','general_surgery', etc.
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending',  -- 'pending','accepted','completed'
            referred_by_id TEXT NOT NULL,
            referred_by_name TEXT NOT NULL,
            assigned_doctor_id TEXT,
            assigned_doctor_name TEXT,
            consultant_notes TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_beds_ward ON beds(ward_id);
        CREATE INDEX IF NOT EXISTS idx_adt_patient ON adt_events(patient_id);
        CREATE INDEX IF NOT EXISTS idx_meds_patient ON medication_orders(patient_id);
        CREATE INDEX IF NOT EXISTS idx_referrals_patient ON referrals(patient_id);
        CREATE INDEX IF NOT EXISTS idx_orders_patient ON orders(patient_id);

        CREATE TABLE IF NOT EXISTS vitals (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            timestamp TEXT NOT NULL,
            heart_rate REAL,
            heart_rate_source TEXT,   -- 'live' or 'simulated'
            spo2 REAL,
            spo2_source TEXT,
            resp_rate REAL,
            resp_rate_source TEXT,
            temperature REAL,
            temperature_source TEXT,
            systolic_bp REAL,
            systolic_bp_source TEXT,
            accel_g REAL,
            accel_source TEXT,
            restless INTEGER,
            fall_detected INTEGER,
            news2_score INTEGER,
            news2_risk TEXT,
            ml_risk_score REAL,
            ml_using_real_model INTEGER,
            trend_projected_news2_2h INTEGER,   -- linear-extrapolated NEWS2 score 2h ahead
            trend_projected_news2_6h INTEGER,   -- linear-extrapolated NEWS2 score 6h ahead
            trend_direction TEXT                -- 'improving','stable','worsening'
        );

        CREATE TABLE IF NOT EXISTS alerts (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            source TEXT NOT NULL,       -- 'news2' or 'ml_model'
            severity TEXT NOT NULL,     -- 'warning' or 'critical'
            message TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            acknowledged INTEGER NOT NULL DEFAULT 0,
            acknowledged_by TEXT
        );

        CREATE TABLE IF NOT EXISTS diagnostic_reports (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            uploaded_by_id TEXT NOT NULL,
            uploaded_by_name TEXT NOT NULL,
            image_path TEXT NOT NULL,
            ocr_text TEXT,
            ocr_status TEXT NOT NULL DEFAULT 'pending',  -- 'pending', 'completed', 'failed'
            ocr_error TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_reports_patient ON diagnostic_reports(patient_id);

        CREATE INDEX IF NOT EXISTS idx_vitals_patient_ts ON vitals(patient_id, timestamp);
        CREATE TABLE IF NOT EXISTS monitoring_devices (
            id TEXT PRIMARY KEY,
            device_name TEXT NOT NULL,
            device_type TEXT NOT NULL DEFAULT 'esp32_patient_monitor',
            mac_address TEXT,
            status TEXT NOT NULL DEFAULT 'offline',
            assigned_ref_no TEXT,
            assigned_patient_id TEXT,
            last_seen TEXT,
            battery_percent REAL,
            wifi_rssi INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS monitoring_sessions (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            ref_no TEXT,
            patient_id TEXT,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            started_by TEXT,
            ended_by TEXT
        );

        CREATE TABLE IF NOT EXISTS ecg_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            sample_rate INTEGER NOT NULL DEFAULT 250,
            samples_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_monitor_sessions_ref ON monitoring_sessions(ref_no);
        CREATE INDEX IF NOT EXISTS idx_monitor_sessions_patient ON monitoring_sessions(patient_id);
        CREATE INDEX IF NOT EXISTS idx_ecg_session_ts ON ecg_samples(session_id, timestamp);

        CREATE INDEX IF NOT EXISTS idx_alerts_patient ON alerts(patient_id, acknowledged);

        -- Free-text clinical documentation (doctor progress notes, nurse
        -- notes, shift handovers). One table with a `note_type`
        -- discriminator rather than separate tables per note type.
        CREATE TABLE IF NOT EXISTS clinical_notes (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            author_id TEXT NOT NULL,
            author_name TEXT NOT NULL,
            author_role TEXT NOT NULL,
            note_type TEXT NOT NULL DEFAULT 'progress',  -- 'progress','nursing','handover'
            subjective TEXT,
            objective TEXT,
            assessment TEXT,
            plan TEXT,
            content TEXT,      -- used when note_type='nursing' or 'handover' (free text, not SOAP)
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_notes_patient ON clinical_notes(patient_id, created_at);

        -- Medication Administration Record. medication_orders gains a
        -- `scheduled_times` column (comma-separated HH:MM, set by the
        -- prescribing doctor); each dose given/missed is logged here so
        -- the nurse's MAR view is a real schedule-vs-actual chart.
        CREATE TABLE IF NOT EXISTS medication_administrations (
            id TEXT PRIMARY KEY,
            medication_order_id TEXT NOT NULL REFERENCES medication_orders(id),
            patient_id TEXT NOT NULL,
            scheduled_time TEXT,     -- 'HH:MM' slot this administration corresponds to, or NULL for PRN/ad-hoc
            status TEXT NOT NULL,    -- 'given' or 'missed'
            administered_by TEXT NOT NULL,
            administered_at TEXT NOT NULL,
            notes TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_mar_order ON medication_administrations(medication_order_id);

        -- Basic nursing risk screens taken at/after admission.
        CREATE TABLE IF NOT EXISTS risk_assessments (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            assessment_type TEXT NOT NULL,  -- 'fall_risk' or 'pressure_ulcer'
            score INTEGER NOT NULL,
            risk_level TEXT NOT NULL,       -- 'low','medium','high'
            assessed_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_risk_patient ON risk_assessments(patient_id, created_at);

        -- General-purpose accountability trail: who did what, when.
        CREATE TABLE IF NOT EXISTS audit_log (
            id TEXT PRIMARY KEY,
            actor_id TEXT,
            actor_name TEXT NOT NULL,
            actor_role TEXT,
            action TEXT NOT NULL,        -- e.g. 'create_user','admit_patient','dispense_medication'
            entity_type TEXT,            -- e.g. 'patient','user','medication_order'
            entity_id TEXT,
            details TEXT,
            timestamp TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(timestamp);

        -- Staff duty roster (shift-wise). One row per staff member per
        -- shift, not a full leave/HR system.
        CREATE TABLE IF NOT EXISTS shifts (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            user_name TEXT NOT NULL,
            role TEXT NOT NULL,
            ward_id TEXT NOT NULL DEFAULT 'ward-1',
            shift_date TEXT NOT NULL,     -- 'YYYY-MM-DD'
            shift_type TEXT NOT NULL,     -- 'morning','evening','night'
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_shifts_date ON shifts(shift_date);

        -- Return/wastage adjustments against ward inventory (audit trail
        -- for anything that leaves stock outside a normal dispense).
        CREATE TABLE IF NOT EXISTS inventory_adjustments (
            id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES ward_inventory(id),
            change_qty INTEGER NOT NULL,   -- negative for wastage, positive for a return to stock
            reason TEXT NOT NULL,          -- 'return' or 'wastage'
            notes TEXT,
            performed_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_inv_adj_item ON inventory_adjustments(item_id);

        -- Restock requests: the reorder/purchase-request workflow a
        -- pharmacist triggers off a low-stock flag, for admin to fulfill.
        CREATE TABLE IF NOT EXISTS restock_requests (
            id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES ward_inventory(id),
            medicine_name TEXT NOT NULL,
            requested_qty INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',  -- 'pending' or 'fulfilled'
            requested_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            fulfilled_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_restock_status ON restock_requests(status);

        -- Wound / pressure-ulcer assessment chart -- distinct from the
        -- single fall/pressure-ulcer risk *score* already captured in
        -- risk_assessments; this is the ongoing wound-care documentation
        -- (location, stage, size, drainage, dressing) a real ward chart needs.
        CREATE TABLE IF NOT EXISTS wound_assessments (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            location TEXT NOT NULL,
            stage TEXT,                -- e.g. 'Stage 1'..'Stage 4', 'unstageable', 'surgical'
            length_cm REAL,
            width_cm REAL,
            drainage TEXT,             -- 'none','serous','sanguineous','purulent', etc.
            dressing_applied TEXT,
            notes TEXT,
            assessed_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_wound_patient ON wound_assessments(patient_id, created_at);

        -- Fluid balance (intake/output) chart -- a standard nursing chart
        -- that was entirely missing; running totals are computed from
        -- these individual entries rather than stored redundantly.
        CREATE TABLE IF NOT EXISTS fluid_balance_entries (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            entry_type TEXT NOT NULL,   -- 'intake' or 'output'
            category TEXT NOT NULL,     -- intake: 'oral','iv','other'; output: 'urine','drain','vomit','other'
            volume_ml REAL NOT NULL,
            recorded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_fluid_patient ON fluid_balance_entries(patient_id, created_at);

        -- Bed turnaround time: how long a bed actually spent in
        -- 'cleaning' before being marked vacant again.
        CREATE TABLE IF NOT EXISTS bed_turnaround_log (
            id TEXT PRIMARY KEY,
            bed_id TEXT NOT NULL,
            bed_number TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            cleaning_minutes REAL NOT NULL,
            completed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_turnaround_ward ON bed_turnaround_log(ward_id);

        -- ==================================================================
        -- Multi-ward support: a registry of wards, each with a type
        -- (general/surgical/medical/maternity/pediatric/icu) and an
        -- institution tier (large_dh/small_dh/pu/rh) that determines
        -- which staffing norms apply. Every existing table already
        -- carries a ward_id column -- this just gives that ID a name
        -- and metadata instead of it being an untracked free string.
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS wards (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ward_type TEXT NOT NULL DEFAULT 'general',       -- 'general','surgical','medical','maternity','pediatric','icu'
            institution_type TEXT NOT NULL DEFAULT 'small_dh', -- 'large_dh','small_dh','pu','rh'
            created_at TEXT NOT NULL
        );

        -- Notifiable-disease reference list (Quarantine and Prevention of
        -- Diseases Ordinance) and the ward-level notification log against it.
        CREATE TABLE IF NOT EXISTS notifiable_diseases (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            immediate_notify INTEGER NOT NULL DEFAULT 0  -- cholera/plague/yellow fever/suspected polio: phone/telegram immediately
        );

        CREATE TABLE IF NOT EXISTS disease_notifications (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            ward_id TEXT NOT NULL,
            disease_name TEXT NOT NULL,
            notified_by TEXT NOT NULL,
            notified_to TEXT NOT NULL,   -- 'MOH','RE','DPDHS','DDG(PHS)','STD/AIDS programme', etc.
            notified_at TEXT NOT NULL,
            notes TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_notify_ward ON disease_notifications(ward_id, notified_at);

        -- Medico-legal case flagging (Ch.12): MLR exams, postmortems,
        -- dying declarations, and the conflict-of-interest referral rule.
        CREATE TABLE IF NOT EXISTS medico_legal_cases (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            case_type TEXT NOT NULL,          -- 'mlr_exam','postmortem','dying_declaration','police_custody_death'
            conflict_of_interest INTEGER NOT NULL DEFAULT 0,
            referred_to TEXT,                 -- JMO / another institution's MO, required when conflict_of_interest=1
            reason TEXT,
            notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        -- Adverse Drug Reaction reporting (to D/MT&S and D/NDQAL) --
        -- distinct from the pre-emptive allergy check already in place;
        -- this logs a reaction that actually occurred.
        CREATE TABLE IF NOT EXISTS adverse_drug_reactions (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            medicine_name TEXT NOT NULL,
            batch_number TEXT,
            manufacturer TEXT,
            reaction_description TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'moderate',  -- 'mild','moderate','severe'
            reported_by TEXT NOT NULL,
            reported_at TEXT NOT NULL
        );

        -- Sterilization chart (CSSD) -- named explicitly in the manual's
        -- own daily supervision checklist.
        CREATE TABLE IF NOT EXISTS sterilization_log (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            equipment TEXT NOT NULL,
            method TEXT NOT NULL,          -- 'autoclave','boiling','chemical'
            batch_number TEXT,
            cycle_confirmed INTEGER NOT NULL DEFAULT 0,
            sterilized_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_steril_ward ON sterilization_log(ward_id, created_at);

        -- Essential Drugs List reference (Annexure II) -- used to flag
        -- any essential drug entirely absent from inventory, not just
        -- low on an existing entry.
        CREATE TABLE IF NOT EXISTS essential_drugs (
            id TEXT PRIMARY KEY,
            medicine_name TEXT NOT NULL UNIQUE,
            category TEXT
        );

        -- Structured supervision checklist (Ch.20): reference items +
        -- a completion log, tracked as "item / frequency / last done".
        CREATE TABLE IF NOT EXISTS supervision_checklist_items (
            id TEXT PRIMARY KEY,
            item_name TEXT NOT NULL,
            frequency TEXT NOT NULL   -- 'daily','monthly'
        );

        CREATE TABLE IF NOT EXISTS supervision_checklist_log (
            id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES supervision_checklist_items(id),
            ward_id TEXT NOT NULL,
            completed_by TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            notes TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_supervision_ward ON supervision_checklist_log(ward_id, item_id);

        -- Birth register (maternity wards): births >28 weeks gestation,
        -- feeding the Monthly Maternity Return.
        CREATE TABLE IF NOT EXISTS birth_records (
            id TEXT PRIMARY KEY,
            mother_patient_id TEXT NOT NULL REFERENCES patients(id),
            ward_id TEXT NOT NULL,
            delivery_date TEXT NOT NULL,
            delivery_type TEXT NOT NULL,      -- 'normal','assisted','lscs' (caesarean)
            outcome TEXT NOT NULL,            -- 'live_birth','still_birth'
            birth_weight_g REAL,
            gestation_weeks INTEGER,
            twin_group INTEGER,               -- NULL for singleton; shared integer for multiples from the same delivery
            attended_by TEXT NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_birth_ward ON birth_records(ward_id, delivery_date);

        -- ==================================================================
        -- OPD (Outpatient Department) module -- the largest gap flagged in
        -- the manual comparison. A lightweight but real encounter model:
        -- ticket issued at registration, seen by a doctor, disposed
        -- (discharged home / admitted / referred out).
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS opd_visits (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            ticket_number TEXT NOT NULL,
            patient_name TEXT NOT NULL,
            patient_age INTEGER,
            patient_gender TEXT,
            nic TEXT,
            phone TEXT,
            visit_type TEXT NOT NULL DEFAULT 'first_visit',  -- 'first_visit' or 'subsequent_visit'
            is_fever_case INTEGER NOT NULL DEFAULT 0,
            chief_complaint TEXT,
            diagnosis TEXT,
            icd_code TEXT,
            seen_by_id TEXT,
            seen_by_name TEXT,
            disposal TEXT,           -- 'discharged','admitted','referred', NULL while still waiting
            disposal_bed_id TEXT,    -- set when disposal='admitted'
            disposal_notes TEXT,
            registered_by TEXT NOT NULL,
            registered_at TEXT NOT NULL,
            seen_at TEXT,
            disposed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_opd_ward_date ON opd_visits(ward_id, registered_at);


        -- OPD master patient/encounter model and clinician consultation record.
        CREATE TABLE IF NOT EXISTS opd_patients (
            id TEXT PRIMARY KEY,
            nic TEXT UNIQUE,
            name TEXT NOT NULL,
            dob TEXT,
            gender TEXT,
            contact TEXT,
            address TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_opd_patients_name ON opd_patients(name);

        CREATE TABLE IF NOT EXISTS consultations (
            id TEXT PRIMARY KEY,
            ref_no TEXT NOT NULL UNIQUE,
            patient_id TEXT NOT NULL REFERENCES opd_patients(id),
            doctor_id TEXT NOT NULL,
            doctor_name TEXT NOT NULL,
            department TEXT NOT NULL,
            diagnosis TEXT,
            prescription TEXT,
            notes TEXT,
            referral TEXT,
            admission_decision TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_consultations_patient ON consultations(patient_id);
        CREATE INDEX IF NOT EXISTS idx_consultations_doctor ON consultations(doctor_id);

        -- Inter-hospital ambulance transfer workflow.
        CREATE TABLE IF NOT EXISTS ambulances (
            id TEXT PRIMARY KEY,
            vehicle_number TEXT UNIQUE NOT NULL,
            ambulance_type TEXT NOT NULL DEFAULT 'basic',
            status TEXT NOT NULL DEFAULT 'available',
            latitude REAL,
            longitude REAL,
            crew_name TEXT,
            crew_phone TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transfer_requests (
            id TEXT PRIMARY KEY,
            ref_no TEXT NOT NULL,
            patient_id TEXT,
            requesting_doctor_id TEXT NOT NULL,
            requesting_doctor_name TEXT NOT NULL,
            reason TEXT NOT NULL,
            urgency TEXT NOT NULL DEFAULT 'routine',
            required_care_level TEXT NOT NULL DEFAULT 'general',
            destination_hospital TEXT NOT NULL,
            destination_contact TEXT,
            pickup_location TEXT NOT NULL,
            destination_location TEXT,
            patient_summary TEXT,
            status TEXT NOT NULL DEFAULT 'requested',
            ambulance_id TEXT,
            eta_minutes INTEGER,
            bed_confirmed INTEGER NOT NULL DEFAULT 0,
            receiving_team_notified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            dispatched_at TEXT,
            arrived_at TEXT,
            completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_transfer_ref ON transfer_requests(ref_no);
        CREATE INDEX IF NOT EXISTS idx_transfer_status ON transfer_requests(status);

        CREATE TABLE IF NOT EXISTS transfer_tracking (
            id TEXT PRIMARY KEY,
            transfer_id TEXT NOT NULL REFERENCES transfer_requests(id),
            latitude REAL,
            longitude REAL,
            status TEXT,
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_transfer_tracking ON transfer_tracking(transfer_id, recorded_at);

        CREATE TABLE IF NOT EXISTS transfer_handover (
            id TEXT PRIMARY KEY,
            transfer_id TEXT NOT NULL UNIQUE REFERENCES transfer_requests(id),
            crew_signed_by TEXT,
            receiving_signed_by TEXT,
            patient_condition TEXT,
            handover_notes TEXT,
            signed_at TEXT NOT NULL
        );

        -- ==================================================================
        -- Formal HAI (Hospital-Acquired Infection) surveillance, separate
        -- from the isolation_required precaution flag: this is the actual
        -- case log an Infection Control Nurse/Committee reviews. The
        -- manual's 48-hour rule (onset after admission) is what makes an
        -- infection "hospital-acquired" rather than community-acquired.
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS hai_cases (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            ward_id TEXT NOT NULL,
            infection_type TEXT NOT NULL,      -- 'surgical_site','urinary_tract','respiratory','bloodstream','other'
            onset_date TEXT NOT NULL,
            surveillance_method TEXT NOT NULL, -- 'lab_based' or 'clinical_based'
            suspected_source TEXT,
            icn_sign_off INTEGER NOT NULL DEFAULT 0,
            icn_notes TEXT,
            reported_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_hai_ward ON hai_cases(ward_id, onset_date);

        -- ==================================================================
        -- Inter-institutional referral (RH -> PU -> DH -> higher level),
        -- distinct from the existing intra-hospital specialty referral.
        -- Includes explicit back-referral linkage.
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS facility_referrals (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id),
            ward_id TEXT NOT NULL,
            direction TEXT NOT NULL,             -- 'outbound' (we refer out) or 'back_referral' (patient returns to lower-level facility)
            receiving_institution TEXT NOT NULL,
            reason TEXT NOT NULL,
            transport_arrangement TEXT,
            back_referral_of TEXT,               -- id of the outbound facility_referrals row this is a back-referral for, if any
            status TEXT NOT NULL DEFAULT 'pending',  -- 'pending','transferred','acknowledged'
            referred_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_facility_referral_ward ON facility_referrals(ward_id, created_at);

        -- ==================================================================
        -- Vaccine cold-chain temperature log (twice-daily fridge checks)
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS cold_chain_log (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            unit_name TEXT NOT NULL,    -- e.g. 'Vaccine fridge 1', 'Polio freezer'
            temperature_c REAL NOT NULL,
            within_range INTEGER NOT NULL,
            recorded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cold_chain_ward ON cold_chain_log(ward_id, created_at);

        -- ==================================================================
        -- Ward conference / in-service training log
        -- ==================================================================
        CREATE TABLE IF NOT EXISTS training_log (
            id TEXT PRIMARY KEY,
            ward_id TEXT NOT NULL,
            title TEXT NOT NULL,
            training_type TEXT NOT NULL,  -- 'ward_conference','orientation','in_service'
            conducted_by TEXT NOT NULL,
            attendees TEXT,                -- free text list of names/count
            training_date TEXT NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_training_ward ON training_log(ward_id, training_date);


        -- Government-hospital blood bank: component inventory, requests,
        -- crossmatches, issue/return and transfusion records. No billing.
        CREATE TABLE IF NOT EXISTS blood_units (
            id TEXT PRIMARY KEY,
            donation_number TEXT UNIQUE NOT NULL,
            component TEXT NOT NULL, -- whole_blood, rbc, ffp, platelets, cryoprecipitate
            blood_group TEXT NOT NULL,
            volume_ml REAL,
            collection_date TEXT NOT NULL,
            expiry_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'available', -- available,reserved,issued,transfused,quarantined,discarded
            storage_location TEXT,
            donor_type TEXT DEFAULT 'voluntary',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blood_units_group ON blood_units(blood_group, component, status);

        CREATE TABLE IF NOT EXISTS blood_requests (
            id TEXT PRIMARY KEY,
            request_number TEXT UNIQUE NOT NULL,
            patient_id TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            admission_id TEXT,
            component TEXT NOT NULL,
            blood_group TEXT,
            units_requested INTEGER NOT NULL DEFAULT 1,
            urgency TEXT NOT NULL DEFAULT 'routine',
            clinical_indication TEXT,
            status TEXT NOT NULL DEFAULT 'pending', -- pending,approved,crossmatched,reserved,issued,completed,cancelled
            requested_by TEXT NOT NULL,
            requested_by_name TEXT NOT NULL,
            approved_by TEXT,
            approved_by_name TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blood_req_patient ON blood_requests(patient_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_blood_req_status ON blood_requests(status, urgency);

        CREATE TABLE IF NOT EXISTS blood_crossmatches (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL REFERENCES blood_requests(id),
            unit_id TEXT NOT NULL REFERENCES blood_units(id),
            patient_blood_group TEXT,
            result TEXT NOT NULL, -- compatible,incompatible,pending
            performed_by TEXT NOT NULL,
            notes TEXT,
            performed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crossmatch_request ON blood_crossmatches(request_id);

        CREATE TABLE IF NOT EXISTS blood_issues (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL REFERENCES blood_requests(id),
            unit_id TEXT NOT NULL REFERENCES blood_units(id),
            issued_by TEXT NOT NULL,
            issued_at TEXT NOT NULL,
            received_by TEXT,
            received_at TEXT,
            return_reason TEXT,
            status TEXT NOT NULL DEFAULT 'issued' -- issued,returned,transfused,wasted
        );

        CREATE TABLE IF NOT EXISTS transfusion_records (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL REFERENCES blood_requests(id),
            unit_id TEXT NOT NULL REFERENCES blood_units(id),
            patient_id TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            started_by TEXT NOT NULL,
            completed_by TEXT,
            pre_observations TEXT,
            post_observations TEXT,
            reaction TEXT,
            notes TEXT,
            status TEXT NOT NULL DEFAULT 'in_progress'
        );
        CREATE INDEX IF NOT EXISTS idx_transfusion_patient ON transfusion_records(patient_id, started_at);

        -- OT / ICU / allied-service registers are intentionally lightweight
        -- operational records; clinical detail remains in patient notes/orders.
        CREATE TABLE IF NOT EXISTS theatre_cases (
            id TEXT PRIMARY KEY,
            case_number TEXT UNIQUE NOT NULL,
            patient_id TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            procedure_name TEXT NOT NULL,
            scheduled_date TEXT NOT NULL,
            ot_room TEXT,
            priority TEXT NOT NULL DEFAULT 'routine',
            status TEXT NOT NULL DEFAULT 'requested',
            surgeon TEXT,
            anaesthetist TEXT,
            preop_notes TEXT,
            anaesthesia_notes TEXT,
            operative_notes TEXT,
            recovery_notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_theatre_date ON theatre_cases(scheduled_date, status);

        CREATE TABLE IF NOT EXISTS icu_admissions (
            id TEXT PRIMARY KEY,
            admission_number TEXT UNIQUE NOT NULL,
            patient_id TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            bed_number TEXT,
            indication TEXT,
            acuity TEXT NOT NULL DEFAULT 'high',
            status TEXT NOT NULL DEFAULT 'active',
            admitted_by TEXT NOT NULL,
            admitted_at TEXT NOT NULL,
            discharged_at TEXT,
            discharge_notes TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_icu_active ON icu_admissions(status, ward_id);

        CREATE TABLE IF NOT EXISTS emergency_cases (
            id TEXT PRIMARY KEY,
            case_number TEXT UNIQUE NOT NULL,
            patient_id TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            triage_level TEXT NOT NULL, -- red,orange,yellow,green,blue
            chief_complaint TEXT NOT NULL,
            arrival_mode TEXT,
            assigned_area TEXT,
            status TEXT NOT NULL DEFAULT 'active', -- active,observed,admitted,transferred,discharged
            clinical_notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_emergency_status ON emergency_cases(ward_id,status,triage_level);

        CREATE TABLE IF NOT EXISTS service_referrals (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            ward_id TEXT NOT NULL,
            service_type TEXT NOT NULL, -- physiotherapy,nutrition,dietary,infection_control,medical_records,mortuary,housekeeping
            priority TEXT NOT NULL DEFAULT 'routine',
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'requested',
            requested_by TEXT NOT NULL,
            assigned_to TEXT,
            notes TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_service_referrals ON service_referrals(service_type, status, ward_id);

        -- Enterprise people / permissions / master-data extensions.
        CREATE TABLE IF NOT EXISTS staff_profiles (
            user_id TEXT PRIMARY KEY REFERENCES users(id),
            employee_number TEXT UNIQUE,
            position_title TEXT,
            department TEXT,
            unit TEXT,
            professional_registration TEXT,
            qualification TEXT,
            phone TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            joined_date TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS role_permissions (
            role TEXT NOT NULL,
            permission TEXT NOT NULL,
            PRIMARY KEY(role, permission)
        );
        CREATE TABLE IF NOT EXISTS user_permissions (
            user_id TEXT NOT NULL,
            permission TEXT NOT NULL,
            granted INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(user_id, permission)
        );
        CREATE TABLE IF NOT EXISTS clinical_privileges (
            user_id TEXT NOT NULL,
            privilege TEXT NOT NULL,
            granted INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(user_id, privilege)
        );
        CREATE TABLE IF NOT EXISTS medicines (
            id TEXT PRIMARY KEY,
            generic_name TEXT NOT NULL,
            brand_name TEXT,
            strength TEXT,
            dosage_form TEXT,
            route TEXT,
            category TEXT,
            unit TEXT,
            reorder_level INTEGER DEFAULT 10,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS lab_tests (
            id TEXT PRIMARY KEY,
            test_code TEXT UNIQUE,
            test_name TEXT NOT NULL,
            section TEXT NOT NULL,
            specimen TEXT,
            turnaround_hours REAL,
            normal_range TEXT,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS radiology_tests (
            id TEXT PRIMARY KEY,
            test_code TEXT UNIQUE,
            test_name TEXT NOT NULL,
            modality TEXT NOT NULL,
            contrast_required INTEGER NOT NULL DEFAULT 0,
            preparation TEXT,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS treatment_records (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            treatment_date TEXT NOT NULL,
            treatment_type TEXT NOT NULL,
            description TEXT NOT NULL,
            performed_by TEXT,
            outcome TEXT,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS biomedical_equipment (
            id TEXT PRIMARY KEY,
            equipment_code TEXT UNIQUE NOT NULL,
            equipment_name TEXT NOT NULL,
            category TEXT NOT NULL,
            manufacturer TEXT,
            model TEXT,
            serial_number TEXT,
            location TEXT,
            status TEXT NOT NULL DEFAULT 'operational',
            calibration_due TEXT,
            next_service_due TEXT,
            assigned_engineer TEXT,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS biomedical_service_calls (
            id TEXT PRIMARY KEY,
            equipment_id TEXT,
            equipment_code TEXT,
            issue_type TEXT NOT NULL,
            description TEXT NOT NULL,
            priority TEXT NOT NULL DEFAULT 'routine',
            status TEXT NOT NULL DEFAULT 'open',
            reported_by TEXT NOT NULL,
            assigned_engineer TEXT,
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            resolution TEXT
        );
        CREATE TABLE IF NOT EXISTS patient_guides (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            language TEXT NOT NULL,          -- 'si', 'ta', 'en'
            status TEXT NOT NULL,            -- 'draft', 'approved'
            origin TEXT NOT NULL,            -- 'gemini', 'manual'
            model TEXT,
            draft_json TEXT,                 -- model output before staff edits
            approved_json TEXT,              -- text staff approved
            source_json TEXT NOT NULL,       -- discharge record fields at review time
            source_revision TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            approved_by_id TEXT,
            approved_by_name TEXT,
            approved_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_patient_guides_patient ON patient_guides(patient_id, language, status);
        CREATE TABLE IF NOT EXISTS discharge_summaries (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL UNIQUE,
            discharge_diagnosis TEXT,
            hospital_course TEXT,
            treatments_given TEXT,
            procedures_done TEXT,
            investigations TEXT,
            medications_on_discharge TEXT,
            condition_on_discharge TEXT,
            follow_up TEXT,
            warnings TEXT,
            disposition TEXT,
            prepared_by TEXT,
            prepared_at TEXT
        );
        CREATE TABLE IF NOT EXISTS specialist_directory (
            id TEXT PRIMARY KEY,
            specialist_name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            department TEXT,
            registration_no TEXT,
            clinic_days TEXT,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS organization_nodes (
            id TEXT PRIMARY KEY, node_type TEXT NOT NULL, name TEXT NOT NULL, code TEXT, parent_id TEXT,
            address TEXT, district TEXT, province TEXT, contact_phone TEXT, active INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_org_parent ON organization_nodes(parent_id);
        CREATE TABLE IF NOT EXISTS positions (
            id TEXT PRIMARY KEY, title TEXT NOT NULL UNIQUE, division TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS user_roles (
            user_id TEXT NOT NULL, role TEXT NOT NULL, primary_role INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, role)
        );
        CREATE TABLE IF NOT EXISTS user_permission_overrides (
            user_id TEXT NOT NULL, permission TEXT NOT NULL, granted INTEGER NOT NULL,
            PRIMARY KEY(user_id, permission)
        );
        CREATE TABLE IF NOT EXISTS clinical_privilege_catalog (
            privilege TEXT PRIMARY KEY, specialty TEXT, description TEXT, active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS login_history (
            id TEXT PRIMARY KEY,
            user_id TEXT,
            username TEXT,
            success INTEGER NOT NULL,
            ip_address TEXT,
            timestamp TEXT NOT NULL
        );
        """)
        _run_migrations(conn)


def _run_migrations(conn):
    """
    Lightweight schema migration: CREATE TABLE IF NOT EXISTS above only
    handles brand-new tables, not new COLUMNS added to a table that
    already existed from a previous run of this demo. This checks for
    each column this project has added over time and ALTERs it in if
    missing, so an existing ward_monitor.db from an older version of
    this code doesn't crash on startup -- no manual DB deletion needed.
    """
    def ensure_column(table, column, ddl_type_and_default):
        existing_cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in existing_cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type_and_default}")

    ensure_column("patients", "discharged_at", "TEXT")
    ensure_column("discharge_summaries", "follow_up_date", "TEXT")
    ensure_column("discharge_summaries", "follow_up_time", "TEXT")
    ensure_column("discharge_summaries", "follow_up_clinic", "TEXT")
    ensure_column("patients", "acuity_level", "TEXT NOT NULL DEFAULT 'medium'")
    ensure_column("patients", "isolation_required", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("users", "specialty", "TEXT")
    ensure_column("users", "account_status", "TEXT NOT NULL DEFAULT 'active'")
    ensure_column("users", "last_login_at", "TEXT")
    ensure_column("users", "mfa_enabled", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("users", "employee_number", "TEXT")
    ensure_column("users", "position_title", "TEXT")
    ensure_column("users", "department", "TEXT")
    ensure_column("users", "professional_registration", "TEXT")
    ensure_column("users", "qualification", "TEXT")
    ensure_column("users", "phone", "TEXT")
    ensure_column("orders", "remarks", "TEXT")
    ensure_column("orders", "result_file_path", "TEXT")
    ensure_column("vitals", "trend_projected_news2_2h", "INTEGER")
    ensure_column("vitals", "trend_projected_news2_6h", "INTEGER")
    ensure_column("vitals", "trend_direction", "TEXT")
    ensure_column("vitals", "diastolic_bp", "REAL")
    ensure_column("vitals", "pain", "REAL")
    ensure_column("vitals", "gcs", "INTEGER")
    ensure_column("vitals", "blood_glucose", "REAL")
    ensure_column("vitals", "urine_output_ml", "REAL")
    ensure_column("vitals", "oxygen_flow_lpm", "REAL")
    ensure_column("vitals", "oxygen_device", "TEXT")
    ensure_column("patients", "age", "INTEGER")
    ensure_column("patients", "gender", "TEXT")
    ensure_column("patients", "blood_group", "TEXT")
    ensure_column("patients", "allergies", "TEXT")
    ensure_column("patients", "current_medications_at_admission", "TEXT")
    ensure_column("patients", "pre_existing_conditions", "TEXT")
    ensure_column("patients", "emergency_contact_name", "TEXT")
    ensure_column("patients", "emergency_contact_phone", "TEXT")
    ensure_column("patients", "emergency_contact_relationship", "TEXT")
    ensure_column("patients", "admission_type", "TEXT")
    ensure_column("patients", "chief_complaint", "TEXT")

    # Extended demographics captured by the full admission form (admit.html)
    ensure_column("patients", "first_name", "TEXT")
    ensure_column("patients", "middle_name", "TEXT")
    ensure_column("patients", "last_name", "TEXT")
    ensure_column("patients", "preferred_name", "TEXT")
    ensure_column("patients", "nic", "TEXT")
    ensure_column("patients", "dob", "TEXT")
    ensure_column("patients", "legal_sex", "TEXT")
    ensure_column("patients", "gender_identity", "TEXT")
    ensure_column("patients", "phone", "TEXT")
    ensure_column("patients", "email", "TEXT")
    ensure_column("patients", "marital_status", "TEXT")
    ensure_column("patients", "address", "TEXT")
    ensure_column("patients", "preferred_language", "TEXT")
    ensure_column("patients", "interpreter_needed", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("patients", "employment_status", "TEXT")
    ensure_column("patients", "employer_info", "TEXT")
    ensure_column("patients", "ec_phone_secondary", "TEXT")
    ensure_column("patients", "ec_phone_work", "TEXT")
    ensure_column("patients", "ec_address", "TEXT")
    ensure_column("patients", "referring_physician", "TEXT")
    ensure_column("patients", "attending_physician_id", "TEXT")
    ensure_column("patients", "attending_physician_name", "TEXT")
    ensure_column("patients", "advance_directive", "TEXT")
    ensure_column("patients", "past_surgeries", "TEXT")
    # Doctor-facing clinical fields: diagnosis is the active problem list (free text)
    ensure_column("patients", "diagnosis", "TEXT")
    ensure_column("patients", "discharge_summary", "TEXT")
    # Consent / digital signature capture from the admission form
    ensure_column("patients", "consent_to_treat", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("patients", "privacy_acknowledged", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("patients", "financial_agreement", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("patients", "signatory_name", "TEXT")
    ensure_column("patients", "signatory_relationship", "TEXT")
    ensure_column("patients", "consent_signed_at", "TEXT")
    # Nursing risk screens (latest score cached on the patient row for
    # quick display; full history lives in risk_assessments)
    ensure_column("patients", "fall_risk_level", "TEXT")
    ensure_column("patients", "pressure_ulcer_risk_level", "TEXT")

    # MAR: doctor-specified dose times, e.g. "08:00,14:00,20:00"
    ensure_column("medication_orders", "scheduled_times", "TEXT")
    # Priority so STAT medications float to the top of the pharmacy queue
    ensure_column("medication_orders", "priority", "TEXT NOT NULL DEFAULT 'routine'")

    # Order (lab/radiology) fields called out in the department gap list
    ensure_column("orders", "is_critical", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("orders", "sample_type", "TEXT")
    ensure_column("orders", "modality", "TEXT")
    ensure_column("orders", "body_region", "TEXT")

    # MLT: sample collection workflow + specimen tracking
    ensure_column("orders", "container_type", "TEXT")
    ensure_column("orders", "specimen_id", "TEXT")
    ensure_column("orders", "collection_status", "TEXT NOT NULL DEFAULT 'not_collected'")  # 'not_collected','collected','received_in_lab'
    ensure_column("orders", "collected_by", "TEXT")
    ensure_column("orders", "collected_at", "TEXT")

    # Radiology: contrast + structured report fields, separate from the free-text result
    ensure_column("orders", "contrast_required", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("orders", "contrast_contraindications", "TEXT")
    ensure_column("orders", "findings", "TEXT")
    ensure_column("orders", "impression", "TEXT")
    ensure_column("orders", "compare_with_date", "TEXT")

    # Cross-cutting: repeat/re-test flag, and a due-by time for TAT tracking
    # (ordered time vs due time vs completed time)
    ensure_column("orders", "is_repeat", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("orders", "due_at", "TEXT")

    # Radiology: who performed the scan (radiographer/technologist) vs
    # who writes the report (radiologist, tracked via result_entered_by)
    ensure_column("orders", "performed_by", "TEXT")
    ensure_column("orders", "performed_at", "TEXT")

    # Lab: a structured primary result value, so it can be checked
    # against a reference range and auto-flagged (in addition to the
    # free-text result_text, which still holds the full narrative)
    ensure_column("orders", "result_value", "REAL")
    ensure_column("orders", "result_unit", "TEXT")
    ensure_column("orders", "abnormal_flag", "TEXT")  # 'normal','low','high','critical_low','critical_high'

    # Pharmacy: controlled/narcotic substance flag + running-balance register
    ensure_column("ward_inventory", "is_controlled_substance", "INTEGER NOT NULL DEFAULT 0")

    # Doctor credential tracking (admin-facing)
    ensure_column("users", "license_expiry", "TEXT")  # 'YYYY-MM-DD', doctors only

    # Referral turnaround tracking: created -> accepted -> completed
    ensure_column("referrals", "accepted_at", "TEXT")

    # IMMR / ICD coding (lightweight subset, see ICD_CODES below)
    ensure_column("patients", "icd_code", "TEXT")

    # Maternity ward fields (nullable -- only populated for OB patients)
    ensure_column("patients", "gravida", "INTEGER")
    ensure_column("patients", "para", "INTEGER")
    ensure_column("patients", "edd", "TEXT")             # expected date of delivery
    ensure_column("patients", "gestation_weeks", "INTEGER")

    # Discharge handover rule (Ch.3 §3.7)
    ensure_column("patients", "discharge_handover_method", "TEXT")  # 'self','relative','consent_required','next_of_kin_notified'
    ensure_column("patients", "discharge_handover_notes", "TEXT")

    # Discharge disposition -- separate from handover_method, since the
    # manual's IMMR needs deaths (and deaths within 24h of admission)
    # tracked distinctly from the ordinary home-discharge handover.
    ensure_column("patients", "discharge_disposition", "TEXT")  # 'home','death','transferred'
    ensure_column("patients", "death_referred_for_inquest", "INTEGER NOT NULL DEFAULT 0")

    # Bin-card reorder quantity, alongside the existing reorder_threshold
    ensure_column("ward_inventory", "reorder_quantity", "INTEGER")

    # Formal drug condemning workflow (Gen.47, 3-member board approval)
    ensure_column("inventory_adjustments", "board_approved", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("inventory_adjustments", "approved_by", "TEXT")

    # Patient search / identification
    ensure_column("patients", "mrn", "TEXT")  # auto-generated Medical Record Number

    # ADT: inter-ward transfer reason codes
    ensure_column("adt_events", "transfer_reason", "TEXT")

    # Bed & ward management: bed type breakdown (general/HDU/ICU/isolation)
    ensure_column("beds", "bed_type", "TEXT NOT NULL DEFAULT 'general'")
    ensure_column("beds", "cleaning_started_at", "TEXT")  # for turnaround-time tracking

    # Staff & task management: nurse-to-patient assignment (symmetric to
    # the doctor's attending_physician_id, closing the earlier-noted gap
    # that no per-nurse assignment model existed)
    ensure_column("patients", "assigned_nurse_id", "TEXT")
    ensure_column("patients", "assigned_nurse_name", "TEXT")

    # Alerts: escalation tracking (nurse -> doctor -> rapid response)
    ensure_column("alerts", "escalated_to", "TEXT")
    ensure_column("alerts", "escalated_at", "TEXT")
    ensure_column("alerts", "escalated_by", "TEXT")
    ensure_column("alerts", "acknowledged_at", "TEXT")

    # Pharmacy: expiry/batch tracking for the reorder+expiry alert widget
    ensure_column("ward_inventory", "expiry_date", "TEXT")
    ensure_column("ward_inventory", "batch_number", "TEXT")

    # OPD/ambulance schema additions for older databases.
    ensure_column("opd_visits", "patient_id", "TEXT")
    ensure_column("opd_visits", "reception_id", "TEXT")
    ensure_column("opd_visits", "ref_no", "TEXT")
    ensure_column("opd_visits", "department", "TEXT")
    ensure_column("opd_visits", "dob", "TEXT")
    ensure_column("opd_visits", "address", "TEXT")
    ensure_column("opd_visits", "vitals_json", "TEXT")
    ensure_column("opd_visits", "prescription", "TEXT")
    ensure_column("opd_visits", "referral", "TEXT")
    ensure_column("opd_visits", "admission_decision", "TEXT")
    ensure_column("opd_visits", "status", "TEXT DEFAULT 'waiting'")

    # Backfill reference numbers/status for any legacy OPD rows.
    conn.execute("UPDATE opd_visits SET ref_no='OPD-LEGACY-' || ticket_number WHERE ref_no IS NULL OR ref_no=''" )
    conn.execute("UPDATE opd_visits SET status=CASE WHEN disposal IS NULL THEN 'waiting' ELSE disposal END WHERE status IS NULL OR status=''" )


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def create_user(user_id, username, password_hash, full_name, role, ward_id="ward-1", specialty=None):
    with get_db() as conn:
        existing = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if existing:
            return  # don't clobber an existing account (e.g. on server restart)
        conn.execute(
            "INSERT INTO users (id, username, password_hash, full_name, role, ward_id, specialty) VALUES (?,?,?,?,?,?,?)",
            (user_id, username, password_hash, full_name, role, ward_id, specialty),
        )


def get_user_by_username(username):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return dict(row) if row else None


def get_user_access_profile(user_id):
    """Resolve the user's detailed position into tools/features and a security role."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT u.id,u.username,u.full_name,u.role,u.specialty,
                   COALESCE(sp.position_title,u.position_title) AS position_title,
                   COALESCE(sp.department,u.department) AS department,
                   COALESCE(sp.unit,'') AS unit
            FROM users u LEFT JOIN staff_profiles sp ON sp.user_id=u.id
            WHERE u.id=?
        """, (user_id,)).fetchone()
    if not row:
        return {"role": None, "position": None, "tools": [], "features": []}
    data = dict(row)
    position = data.get("position_title") or data.get("role") or "Staff"
    division = resolve_position_division(position, data.get("department"))
    profile = position_access_profile(position, division)
    # The live account role remains authoritative for enforcement. Position
    # profiles add detail without creating 158 separate authorization engines.
    profile["role"] = data.get("role") or profile["role"]
    profile["position"] = data.get("position_title") or profile["position"]
    profile["department"] = data.get("department") or profile["division"]
    profile["unit"] = data.get("unit") or ""
    profile["specialty"] = data.get("specialty") or profile.get("specialty")
    profile["roles"] = get_user_roles(user_id)
    profile["permission_overrides"] = get_user_permission_overrides(user_id)
    profile["clinical_privileges"] = get_user_privileges(user_id)
    return profile


def seed_position_accounts(ward_id="ward-1", password_hasher=None):
    """Create demo staff accounts for catalogue positions that do not yet
    have a matching staff profile.

    These are explicitly labelled VitalX demo accounts. Existing real/demo
    accounts are never overwritten. The position title is the human role;
    the compact application role controls API authorization.
    """
    if password_hasher is None:
        import auth
        password_hasher = auth.hash_password
    created = []
    seen_titles = set()
    for title, division in POSITIONS:
        if title in seen_titles:
            continue
        seen_titles.add(title)
        profile = position_access_profile(title, division)
        with get_db() as conn:
            existing = conn.execute("""
                SELECT u.id FROM users u
                LEFT JOIN staff_profiles sp ON sp.user_id=u.id
                WHERE COALESCE(sp.position_title,u.position_title)=?
                LIMIT 1
            """, (title,)).fetchone()
        if existing:
            continue

        slug = position_slug(title)
        username = f"vx_{slug}"
        # Guarantee uniqueness if a short slug collides.
        suffix = 2
        candidate = username
        while get_user_by_username(candidate):
            candidate = f"{username}_{suffix}"
            suffix += 1
        username = candidate

        user_id = str(uuid.uuid4())
        full_name = f"VitalX Demo — {title}"
        db_password = "VitalX@2026"
        create_user(user_id, username, password_hasher(db_password), full_name,
                    profile["role"], ward_id, profile.get("specialty"))
        employee_number = f"VX-DEMO-{slug[:24].upper()}"
        upsert_staff_profile(user_id, employee_number, title, division, title)
        set_user_roles(user_id, [profile["role"]], profile["role"])

        privileges = []
        if profile["role"] == "doctor":
            privileges.append("prescribing")
            if any(k in title.lower() for k in ("surgeon", "surgical")):
                privileges.append("surgery")
            if "anaesthet" in title.lower():
                privileges.append("anaesthesia")
            if "cardiologist" in title.lower():
                privileges.extend(["ecg_interpretation", "echo"])
        if profile["role"] == "radiology":
            privileges.append("radiology_report")
        if profile["role"] == "pathology":
            privileges.append("lab_verify")
        if profile["role"] == "blood_bank":
            privileges.extend(["blood_crossmatch", "blood_issue"])
        if privileges:
            set_user_privileges(user_id, sorted(set(privileges)))
        created.append({
            "id": user_id, "username": username, "password": db_password,
            "full_name": full_name, "position": title, "division": division,
            "role": profile["role"],
        })
    return created


def get_all_users():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT u.id,u.username,u.full_name,u.role,u.ward_id,u.specialty,
                   u.account_status,u.last_login_at,
                   COALESCE(sp.position_title,u.position_title) AS position_title,
                   COALESCE(sp.department,u.department) AS department,
                   COALESCE(sp.unit,'') AS unit
            FROM users u LEFT JOIN staff_profiles sp ON sp.user_id=u.id
            ORDER BY COALESCE(sp.position_title,u.position_title),u.full_name
        """).fetchall()
        result=[]
        for row in rows:
            item=dict(row)
            item["roles"]=get_user_roles(item["id"])
            pos=item.get("position_title") or item["role"]
            division=resolve_position_division(pos, item.get("department"))
            profile=position_access_profile(pos, division)
            item["tools"]=profile["tools"]
            item["features"]=profile["features"]
            result.append(item)
        return result


def get_doctors_by_specialty(specialty):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, username, full_name, specialty FROM users WHERE role='doctor' AND specialty=?",
            (specialty,),
        ).fetchall()
        return [dict(r) for r in rows]


def insert_report(patient_id, uploaded_by_id, uploaded_by_name, image_path):
    report_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            "INSERT INTO diagnostic_reports "
            "(id, patient_id, uploaded_by_id, uploaded_by_name, image_path, ocr_status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
            (report_id, patient_id, uploaded_by_id, uploaded_by_name, image_path, _now_iso()),
        )
    return report_id


def update_report_ocr_result(report_id, ocr_text=None, status="completed", error=None):
    with get_db() as conn:
        conn.execute(
            "UPDATE diagnostic_reports SET ocr_text=?, ocr_status=?, ocr_error=? WHERE id=?",
            (ocr_text, status, error, report_id),
        )


def get_reports_for_patient(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM diagnostic_reports WHERE patient_id=? ORDER BY created_at DESC",
            (patient_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_report(report_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM diagnostic_reports WHERE id=?", (report_id,)).fetchone()
        return dict(row) if row else None


def get_ward_summary(ward_id):
    """
    Ward-wide statistics for the admin dashboard: patient count, active
    alert counts by severity, and average NEWS2 across the most recent
    reading per patient.
    """
    with get_db() as conn:
        patient_count = conn.execute(
            "SELECT COUNT(*) as c FROM patients WHERE ward_id=?", (ward_id,)
        ).fetchone()["c"]

        alert_rows = conn.execute(
            """SELECT alerts.severity, COUNT(*) as c
               FROM alerts JOIN patients ON alerts.patient_id = patients.id
               WHERE patients.ward_id=? AND alerts.acknowledged=0
               GROUP BY alerts.severity""",
            (ward_id,),
        ).fetchall()
        alert_counts = {row["severity"]: row["c"] for row in alert_rows}

        # Average NEWS2 across each patient's single latest reading
        latest_scores = conn.execute(
            """SELECT v.news2_score FROM vitals v
               INNER JOIN (
                   SELECT patient_id, MAX(timestamp) as max_ts
                   FROM vitals GROUP BY patient_id
               ) latest ON v.patient_id = latest.patient_id AND v.timestamp = latest.max_ts
               INNER JOIN patients p ON v.patient_id = p.id
               WHERE p.ward_id=? AND v.news2_score IS NOT NULL""",
            (ward_id,),
        ).fetchall()
        scores = [row["news2_score"] for row in latest_scores]
        avg_news2 = sum(scores) / len(scores) if scores else None

        report_count = conn.execute(
            """SELECT COUNT(*) as c FROM diagnostic_reports r
               JOIN patients p ON r.patient_id = p.id WHERE p.ward_id=?""",
            (ward_id,),
        ).fetchone()["c"]

        return {
            "patient_count": patient_count,
            "active_critical_alerts": alert_counts.get("critical", 0),
            "active_warning_alerts": alert_counts.get("warning", 0),
            "average_news2": round(avg_news2, 1) if avg_news2 is not None else None,
            "total_diagnostic_reports": report_count,
        }


def upsert_patient(patient_id, name, bed_number, ward_id, surgery_type, is_real, acuity_level="medium", isolation_required=False):
    with get_db() as conn:
        existing = conn.execute("SELECT id FROM patients WHERE id=?", (patient_id,)).fetchone()
        if existing:
            return
        conn.execute(
            "INSERT INTO patients (id, name, bed_number, ward_id, surgery_type, is_real, admission_date, acuity_level, isolation_required) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (patient_id, name, bed_number, ward_id, surgery_type, int(is_real), _now_iso(), acuity_level, int(isolation_required)),
        )


def get_ward_patients(ward_id, include_discharged=False):
    with get_db() as conn:
        if include_discharged:
            rows = conn.execute("SELECT * FROM patients WHERE ward_id=?", (ward_id,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM patients WHERE ward_id=? AND discharged_at IS NULL", (ward_id,)
            ).fetchall()
        return [dict(r) for r in rows]


def get_patient(patient_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
        return dict(row) if row else None


def insert_vitals(patient_id, vitals: dict):
    vitals_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO vitals (
                id, patient_id, timestamp, heart_rate, heart_rate_source,
                spo2, spo2_source, resp_rate, resp_rate_source,
                temperature, temperature_source, systolic_bp, systolic_bp_source,
                accel_g, accel_source, restless, fall_detected,
                news2_score, news2_risk, ml_risk_score, ml_using_real_model,
                diastolic_bp, pain, gcs, blood_glucose, urine_output_ml, oxygen_flow_lpm, oxygen_device
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                vitals_id, patient_id, _now_iso(),
                vitals.get("heart_rate"), vitals.get("heart_rate_source"),
                vitals.get("spo2"), vitals.get("spo2_source"),
                vitals.get("resp_rate"), vitals.get("resp_rate_source"),
                vitals.get("temperature"), vitals.get("temperature_source"),
                vitals.get("systolic_bp"), vitals.get("systolic_bp_source"),
                vitals.get("accel_g"), vitals.get("accel_source"),
                int(vitals.get("restless", False)), int(vitals.get("fall_detected", False)),
                vitals.get("news2_score"), vitals.get("news2_risk"),
                vitals.get("ml_risk_score"), int(vitals.get("ml_using_real_model", False)),
                vitals.get("diastolic_bp"), vitals.get("pain"), vitals.get("gcs"),
                vitals.get("blood_glucose", vitals.get("glucose")), vitals.get("urine_output_ml", vitals.get("urine_output")),
                vitals.get("oxygen_flow_lpm", vitals.get("oxygen_flow")), vitals.get("oxygen_device"),
            ),
        )
    return vitals_id


def get_latest_vitals(patient_id):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM vitals WHERE patient_id=? ORDER BY timestamp DESC LIMIT 1",
            (patient_id,),
        ).fetchone()
        return dict(row) if row else None


def get_vitals_history(patient_id, limit=200):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM vitals WHERE patient_id=? ORDER BY timestamp DESC LIMIT ?",
            (patient_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def update_vitals_trend(vitals_id, trend_projected_news2_2h, trend_projected_news2_6h, trend_direction):
    with get_db() as conn:
        conn.execute(
            "UPDATE vitals SET trend_projected_news2_2h=?, trend_projected_news2_6h=?, trend_direction=? WHERE id=?",
            (trend_projected_news2_2h, trend_projected_news2_6h, trend_direction, vitals_id),
        )


def insert_alert(patient_id, source, severity, message):
    alert_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            "INSERT INTO alerts (id, patient_id, source, severity, message, timestamp, acknowledged) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            (alert_id, patient_id, source, severity, message, _now_iso()),
        )
    return alert_id


def get_active_alerts(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT alerts.*, patients.name as patient_name, patients.bed_number
               FROM alerts JOIN patients ON alerts.patient_id = patients.id
               WHERE patients.ward_id=? AND alerts.acknowledged=0
               ORDER BY alerts.timestamp DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def acknowledge_alert(alert_id, acknowledged_by="nurse"):
    with get_db() as conn:
        conn.execute(
            "UPDATE alerts SET acknowledged=1, acknowledged_by=?, acknowledged_at=? WHERE id=?",
            (acknowledged_by, _now_iso(), alert_id),
        )


def get_alert(alert_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        return dict(row) if row else None


# ======================================================================
# Bed management & ADT (admission / discharge / transfer)
# ======================================================================

def create_bed(bed_id, ward_id, bed_number, room_number, isolation_capable=False):
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM beds WHERE ward_id=? AND bed_number=?", (ward_id, bed_number)
        ).fetchone()
        if existing:
            return existing["id"]
        conn.execute(
            "INSERT INTO beds (id, ward_id, bed_number, room_number, status, isolation_capable, updated_at) "
            "VALUES (?, ?, ?, ?, 'vacant', ?, ?)",
            (bed_id, ward_id, bed_number, room_number, int(isolation_capable), _now_iso()),
        )
        return bed_id


def get_ward_beds(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT beds.*, patients.name as patient_name, patients.surgery_type,
                      patients.acuity_level, patients.isolation_required, patients.age as patient_age
               FROM beds LEFT JOIN patients
                 ON beds.current_patient_id = patients.id
               WHERE beds.ward_id=?
               ORDER BY beds.bed_number""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_bed(bed_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM beds WHERE id=?", (bed_id,)).fetchone()
        return dict(row) if row else None


def get_bed_by_patient(patient_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM beds WHERE current_patient_id=?", (patient_id,)).fetchone()
        return dict(row) if row else None


def _set_bed_status(conn, bed_id, status, patient_id=None):
    conn.execute(
        "UPDATE beds SET status=?, current_patient_id=?, updated_at=? WHERE id=?",
        (status, patient_id, _now_iso(), bed_id),
    )


def _log_adt_event(conn, patient_id, event_type, from_bed_id, to_bed_id, performed_by_name, notes=None, transfer_reason=None):
    conn.execute(
        "INSERT INTO adt_events (id, patient_id, event_type, from_bed_id, to_bed_id, performed_by_name, notes, timestamp, transfer_reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), patient_id, event_type, from_bed_id, to_bed_id, performed_by_name, notes, _now_iso(), transfer_reason),
    )


def admit_patient(patient_id, name, bed_id, surgery_type, acuity_level, isolation_required, performed_by_name, age=None, details=None):
    """
    Admits a new patient into a specific (must be vacant) bed. Returns
    False if the bed isn't actually vacant -- caller should surface
    this as a 409 Conflict rather than silently overwriting an
    occupied bed.

    `details` is an optional dict for the trimmed admission-form fields
    (gender, blood_group, allergies, current_medications_at_admission,
    pre_existing_conditions, emergency_contact_name/phone/relationship,
    admission_type, chief_complaint) -- kept as a dict rather than
    growing the positional signature further as more fields get added.
    """
    details = details or {}
    with get_db() as conn:
        bed = conn.execute("SELECT * FROM beds WHERE id=?", (bed_id,)).fetchone()
        if not bed or bed["status"] not in ("vacant", "isolation"):
            return False
        if bed["status"] == "isolation" and not isolation_required:
            return False

        mrn = _generate_mrn(conn)
        conn.execute(
            """INSERT INTO patients (
                id, name, bed_number, ward_id, surgery_type, is_real, admission_date,
                acuity_level, isolation_required, age, gender, blood_group, allergies,
                current_medications_at_admission, pre_existing_conditions,
                emergency_contact_name, emergency_contact_phone, emergency_contact_relationship,
                admission_type, chief_complaint, mrn,
                first_name, middle_name, last_name, preferred_name, nic, dob,
                legal_sex, gender_identity, phone, email, marital_status, address,
                preferred_language, interpreter_needed, employment_status, employer_info,
                ec_phone_secondary, ec_phone_work, ec_address, referring_physician,
                attending_physician_id, attending_physician_name, advance_directive,
                past_surgeries, diagnosis, consent_to_treat, privacy_acknowledged,
                financial_agreement, signatory_name, signatory_relationship, consent_signed_at,
                gravida, para, edd, gestation_weeks, icd_code
            ) VALUES (?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,
                      ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,
                      ?,?,?,?,?)""",
            (
                patient_id, name, bed["bed_number"], bed["ward_id"], surgery_type, _now_iso(),
                acuity_level, int(isolation_required), age,
                details.get("gender"), details.get("blood_group"), details.get("allergies"),
                details.get("current_medications_at_admission"), details.get("pre_existing_conditions"),
                details.get("emergency_contact_name"), details.get("emergency_contact_phone"),
                details.get("emergency_contact_relationship"), details.get("admission_type"),
                details.get("chief_complaint"), mrn,
                details.get("first_name"), details.get("middle_name"), details.get("last_name"),
                details.get("preferred_name"), details.get("nic"), details.get("dob"),
                details.get("legal_sex"), details.get("gender_identity"), details.get("phone"),
                details.get("email"), details.get("marital_status"), details.get("address"),
                details.get("preferred_language"), int(details.get("interpreter_needed", False)),
                details.get("employment_status"), details.get("employer_info"),
                details.get("ec_phone_secondary"), details.get("ec_phone_work"), details.get("ec_address"),
                details.get("referring_physician"), details.get("attending_physician_id"),
                details.get("attending_physician_name"), details.get("advance_directive"),
                details.get("past_surgeries"), details.get("diagnosis"),
                int(details.get("consent_to_treat", False)), int(details.get("privacy_acknowledged", False)),
                0, details.get("signatory_name"),
                details.get("signatory_relationship"),
                _now_iso() if details.get("signatory_name") else None,
                details.get("gravida"), details.get("para"), details.get("edd"),
                details.get("gestation_weeks"), details.get("icd_code"),
            ),
        )
        _set_bed_status(conn, bed_id, "occupied", patient_id)
        _log_adt_event(conn, patient_id, "admit", None, bed_id, performed_by_name)
        return True


def _generate_mrn(conn):
    """MRN-YYYY-###### -- simple, human-readable, unique enough for a demo."""
    year = datetime.now(timezone.utc).year
    count = conn.execute("SELECT COUNT(*) as c FROM patients WHERE mrn LIKE ?", (f"MRN-{year}-%",)).fetchone()["c"]
    return f"MRN-{year}-{count + 1:06d}"


def discharge_patient(patient_id, performed_by_name, notes=None):
    with get_db() as conn:
        bed = conn.execute("SELECT * FROM beds WHERE current_patient_id=?", (patient_id,)).fetchone()
        conn.execute(
            "UPDATE patients SET discharged_at=? WHERE id=?", (_now_iso(), patient_id)
        )
        if bed:
            # Real workflow: bed goes to 'cleaning' before it's available
            # again, not straight back to 'vacant'.
            _set_bed_status(conn, bed["id"], "cleaning", None)
            conn.execute("UPDATE beds SET cleaning_started_at=? WHERE id=?", (_now_iso(), bed["id"]))
            _log_adt_event(conn, patient_id, "discharge", bed["id"], None, performed_by_name, notes)
        else:
            _log_adt_event(conn, patient_id, "discharge", None, None, performed_by_name, notes)


def transfer_patient(patient_id, to_bed_id, performed_by_name, notes=None, transfer_reason=None, isolation_required=False):
    """Returns False if the destination bed isn't vacant."""
    with get_db() as conn:
        to_bed = conn.execute("SELECT * FROM beds WHERE id=?", (to_bed_id,)).fetchone()
        if not to_bed or to_bed["status"] not in ("vacant", "isolation"):
            return False
        patient = conn.execute("SELECT isolation_required FROM patients WHERE id=?", (patient_id,)).fetchone()
        if to_bed["status"] == "isolation" and not (isolation_required or (patient and patient["isolation_required"])):
            return False

        from_bed = conn.execute("SELECT * FROM beds WHERE current_patient_id=?", (patient_id,)).fetchone()

        conn.execute(
            "UPDATE patients SET bed_number=?, ward_id=? WHERE id=?",
            (to_bed["bed_number"], to_bed["ward_id"], patient_id),
        )
        _set_bed_status(conn, to_bed_id, "occupied", patient_id)
        if from_bed:
            _set_bed_status(conn, from_bed["id"], "cleaning", None)
            conn.execute("UPDATE beds SET cleaning_started_at=? WHERE id=?", (_now_iso(), from_bed["id"]))

        _log_adt_event(
            conn, patient_id, "transfer",
            from_bed["id"] if from_bed else None, to_bed_id, performed_by_name, notes,
            transfer_reason=transfer_reason,
        )
        return True


def mark_bed_clean(bed_id):
    with get_db() as conn:
        bed = conn.execute("SELECT * FROM beds WHERE id=?", (bed_id,)).fetchone()
        if not bed or bed["status"] != "cleaning":
            return False
        if bed["cleaning_started_at"]:
            try:
                started = datetime.fromisoformat(bed["cleaning_started_at"])
                minutes = (datetime.now(timezone.utc) - started).total_seconds() / 60
                conn.execute(
                    """INSERT INTO bed_turnaround_log (id, bed_id, bed_number, ward_id, cleaning_minutes, completed_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (str(uuid.uuid4()), bed_id, bed["bed_number"], bed["ward_id"], minutes, _now_iso()),
                )
            except (TypeError, ValueError):
                pass
        conn.execute("UPDATE beds SET cleaning_started_at=NULL WHERE id=?", (bed_id,))
        _set_bed_status(conn, bed_id, "vacant", None)
        return True


def reserve_bed(bed_id):
    with get_db() as conn:
        bed = conn.execute("SELECT * FROM beds WHERE id=?", (bed_id,)).fetchone()
        if not bed or bed["status"] != "vacant":
            return False
        _set_bed_status(conn, bed_id, "reserved", None)
        return True


def unreserve_bed(bed_id):
    with get_db() as conn:
        bed = conn.execute("SELECT * FROM beds WHERE id=?", (bed_id,)).fetchone()
        if not bed or bed["status"] != "reserved":
            return False
        _set_bed_status(conn, bed_id, "vacant", None)
        return True


def set_bed_state(bed_id, state):
    """Atomically set an administrative bed state for an unoccupied bed."""
    allowed={"vacant","reserved","cleaning","maintenance","blocked","isolation"}
    if state not in allowed: return False
    with get_db() as conn:
        bed=conn.execute("SELECT * FROM beds WHERE id=?",(bed_id,)).fetchone()
        if not bed or bed["current_patient_id"]:
            return False
        conn.execute("UPDATE beds SET status=?,updated_at=?,cleaning_started_at=? WHERE id=?",
                     (state,_now_iso(),_now_iso() if state=="cleaning" else None,bed_id))
        return True


def get_adt_history(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM adt_events WHERE patient_id=? ORDER BY timestamp DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Lab / radiology orders
# ======================================================================

def create_order(patient_id, order_type, test_name, priority, ordered_by_id, ordered_by_name,
                  sample_type=None, container_type=None, modality=None, body_region=None,
                  contrast_required=False, contrast_contraindications=None, is_repeat=False,
                  compare_with_date=None):
    order_id = str(uuid.uuid4())
    # Due-by time for TAT tracking (ordered vs due vs completed), scaled to priority.
    hours = {"stat": 1, "urgent": 4}.get(priority, 24)
    due_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO orders (
                id, patient_id, order_type, test_name, priority, status,
                ordered_by_id, ordered_by_name, created_at, due_at,
                sample_type, container_type, modality, body_region,
                contrast_required, contrast_contraindications, is_repeat, compare_with_date
            ) VALUES (?, ?, ?, ?, ?, 'ordered', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (order_id, patient_id, order_type, test_name, priority, ordered_by_id, ordered_by_name,
             _now_iso(), due_at, sample_type, container_type, modality, body_region,
             int(contrast_required), contrast_contraindications, int(is_repeat), compare_with_date),
        )
    return order_id


def mark_sample_collected(order_id, collected_by, status="collected"):
    """MLT/nursing sample-collection workflow: not_collected -> collected -> received_in_lab."""
    with get_db() as conn:
        conn.execute(
            "UPDATE orders SET collection_status=?, collected_by=?, collected_at=? WHERE id=?",
            (status, collected_by, _now_iso(), order_id),
        )


def mark_order_performed(order_id, performed_by):
    """Radiology workflow: the radiographer/technologist who performed the
    scan, tracked separately from result_entered_by (the reporting radiologist)."""
    with get_db() as conn:
        conn.execute(
            "UPDATE orders SET performed_by=?, performed_at=? WHERE id=?",
            (performed_by, _now_iso(), order_id),
        )


# Reference ranges for common lab tests, used to auto-flag a structured
# result_value as normal/high/low/critical. Deliberately a small,
# hardcoded table for the tests this demo actually orders -- a real
# lab system would have a full LOINC-backed range table, keyed by
# patient age/sex too, which is out of scope here.
LAB_REFERENCE_RANGES = {
    "hb": {"unit": "g/dL", "low": 12.0, "high": 16.0, "critical_low": 7.0, "critical_high": None},
    "hemoglobin": {"unit": "g/dL", "low": 12.0, "high": 16.0, "critical_low": 7.0, "critical_high": None},
    "wbc": {"unit": "x10^9/L", "low": 4.0, "high": 11.0, "critical_low": 2.0, "critical_high": 30.0},
    "platelets": {"unit": "x10^9/L", "low": 150, "high": 450, "critical_low": 50, "critical_high": None},
    "glucose": {"unit": "mmol/L", "low": 4.0, "high": 7.8, "critical_low": 2.5, "critical_high": 22.0},
    "creatinine": {"unit": "umol/L", "low": 60, "high": 110, "critical_low": None, "critical_high": 400},
    "sodium": {"unit": "mmol/L", "low": 135, "high": 145, "critical_low": 120, "critical_high": 160},
    "potassium": {"unit": "mmol/L", "low": 3.5, "high": 5.1, "critical_low": 2.5, "critical_high": 6.5},
    "troponin": {"unit": "ng/L", "low": 0, "high": 14, "critical_low": None, "critical_high": 100},
    "troponin i": {"unit": "ng/L", "low": 0, "high": 14, "critical_low": None, "critical_high": 100},
    "hba1c": {"unit": "%", "low": 4.0, "high": 5.6, "critical_low": None, "critical_high": 10.0},
    "crp": {"unit": "mg/L", "low": 0, "high": 5, "critical_low": None, "critical_high": 100},
}


def compute_abnormal_flag(test_name, value):
    """Looks up a reference range by (case-insensitive, substring) test
    name match and returns 'normal'/'low'/'high'/'critical_low'/'critical_high',
    or None if no matching range is known or no value was given."""
    if value is None or not test_name:
        return None
    key = test_name.strip().lower()
    range_def = LAB_REFERENCE_RANGES.get(key)
    if not range_def:
        # fall back to a substring match, e.g. "CBC - Hb" contains "hb"
        for name, r in LAB_REFERENCE_RANGES.items():
            if name in key:
                range_def = r
                break
    if not range_def:
        return None
    if range_def["critical_low"] is not None and value < range_def["critical_low"]:
        return "critical_low"
    if range_def["critical_high"] is not None and value > range_def["critical_high"]:
        return "critical_high"
    if value < range_def["low"]:
        return "low"
    if value > range_def["high"]:
        return "high"
    return "normal"


def get_patient_orders(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_order(order_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        return dict(row) if row else None


def update_order_status(order_id, status):
    with get_db() as conn:
        completed_at = _now_iso() if status == "completed" else None
        conn.execute(
            "UPDATE orders SET status=?, completed_at=COALESCE(?, completed_at) WHERE id=?",
            (status, completed_at, order_id),
        )


def enter_order_result(order_id, result_text, entered_by_name):
    with get_db() as conn:
        conn.execute(
            "UPDATE orders SET result_text=?, result_entered_by=?, status='completed', completed_at=? WHERE id=?",
            (result_text, entered_by_name, _now_iso(), order_id),
        )


def get_ward_pending_orders(ward_id, overdue_hours=2):
    """
    Orders still 'ordered' or 'in_progress' after `overdue_hours` --
    used to flag pending/overdue orders per the requested feature.
    STAT-priority orders are flagged overdue much sooner (30 min).
    """
    with get_db() as conn:
        rows = conn.execute(
            """SELECT orders.*, patients.name as patient_name, patients.bed_number
               FROM orders JOIN patients ON orders.patient_id = patients.id
               WHERE patients.ward_id=? AND orders.status IN ('ordered', 'in_progress')
               ORDER BY orders.created_at ASC""",
            (ward_id,),
        ).fetchall()
        results = []
        now = datetime.now(timezone.utc)
        for row in rows:
            d = dict(row)
            created = datetime.fromisoformat(d["created_at"])
            age_hours = (now - created).total_seconds() / 3600
            threshold = 0.5 if d["priority"] == "stat" else overdue_hours
            d["is_overdue"] = age_hours >= threshold
            results.append(d)
        return results


def get_department_order_queue(ward_id, order_type):
    """
    Orders of a given type (lab/radiology) still awaiting department
    action. Deliberately selects only non-clinical patient context
    (name, age, bed, surgery/reason) -- NOT vitals -- since department
    staff (radiology/pathology/MLT) need to know WHO the patient is
    and WHAT to test, not their live clinical monitoring data.
    """
    with get_db() as conn:
        rows = conn.execute(
            """SELECT orders.*, patients.name as patient_name, patients.bed_number,
                      patients.age as patient_age, patients.surgery_type as patient_surgery_type
               FROM orders JOIN patients ON orders.patient_id = patients.id
               WHERE patients.ward_id=? AND orders.order_type=?
                 AND orders.status IN ('ordered', 'in_progress')
               ORDER BY
                 CASE orders.priority WHEN 'stat' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END,
                 orders.created_at ASC""",
            (ward_id, order_type),
        ).fetchall()
        return [dict(r) for r in rows]


def enter_order_result_full(order_id, result_text, remarks, entered_by_name, result_file_path=None,
                             findings=None, impression=None, result_value=None, result_unit=None):
    with get_db() as conn:
        order = conn.execute("SELECT test_name FROM orders WHERE id=?", (order_id,)).fetchone()
        abnormal_flag = compute_abnormal_flag(order["test_name"], result_value) if order else None
        conn.execute(
            """UPDATE orders SET result_text=?, remarks=?, result_file_path=COALESCE(?, result_file_path),
               findings=?, impression=?, result_value=?, result_unit=?, abnormal_flag=?,
               result_entered_by=?, status='completed', completed_at=? WHERE id=?""",
            (result_text, remarks, result_file_path, findings, impression, result_value, result_unit,
             abnormal_flag, entered_by_name, _now_iso(), order_id),
        )
    return abnormal_flag


# ======================================================================
# Medication ordering & pharmacy management
# ======================================================================

def create_medication_order(patient_id, medicine_name, dosage, route, frequency, ordered_by_id, ordered_by_name,
                             priority="routine", scheduled_times=None):
    order_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO medication_orders
               (id, patient_id, medicine_name, dosage, route, frequency, status,
                ordered_by_id, ordered_by_name, created_at, priority, scheduled_times)
               VALUES (?, ?, ?, ?, ?, ?, 'ordered', ?, ?, ?, ?, ?)""",
            (order_id, patient_id, medicine_name, dosage, route, frequency, ordered_by_id, ordered_by_name,
             _now_iso(), priority, scheduled_times),
        )
    return order_id


def get_patient_medications(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM medication_orders WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_medication_order(order_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM medication_orders WHERE id=?", (order_id,)).fetchone()
        return dict(row) if row else None


def _check_allergy_conflict(allergies_text, medicine_name):
    """
    Basic case-insensitive keyword match between the patient's recorded
    allergies and the medicine being dispensed. NOT a real drug
    interaction/allergy database (e.g. it won't know that amoxicillin
    is a penicillin derivative) -- it's a simple safety net that
    catches the common, direct case (patient's allergy list literally
    names the same drug or a close variant), clearly short of a real
    clinical decision support system.
    """
    if not allergies_text or not medicine_name:
        return None
    allergy_tokens = [a.strip().lower() for a in allergies_text.split(",") if a.strip()]
    medicine_lower = medicine_name.lower()
    for token in allergy_tokens:
        # Strip a trailing parenthetical like "(rash)" before matching.
        token_name = token.split("(")[0].strip()
        if not token_name:
            continue
        if token_name in medicine_lower or medicine_lower in token_name:
            return token  # return the original (with severity note) for display
    return None


def get_ward_medication_queue(ward_id):
    """
    All 'ordered' (not yet dispensed) medication orders in the ward --
    the pharmacist's queue. Includes patient age and a basic allergy
    conflict flag (see _check_allergy_conflict) so the pharmacist sees
    a warning BEFORE dispensing, not just logged after the fact.
    """
    with get_db() as conn:
        rows = conn.execute(
            """SELECT medication_orders.*, patients.name as patient_name, patients.bed_number,
                      patients.age as patient_age, patients.allergies as patient_allergies
               FROM medication_orders JOIN patients ON medication_orders.patient_id = patients.id
               WHERE patients.ward_id=? AND medication_orders.status='ordered'
               ORDER BY
                 CASE medication_orders.priority WHEN 'stat' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END,
                 medication_orders.created_at ASC""",
            (ward_id,),
        ).fetchall()
        results = []
        for row in rows:
            d = dict(row)
            d["allergy_conflict"] = _check_allergy_conflict(d.get("patient_allergies"), d["medicine_name"])
            results.append(d)
        return results


def dispense_medication(order_id, dispensed_by_name, pharmacist_notes=None):
    """
    Marks a medication order dispensed and decrements ward inventory if
    a matching inventory item exists (by medicine_name). Returns a dict
    with a warning if inventory would go negative -- dispensing still
    proceeds (a pharmacist's real-world call, not something software
    should silently block), but the shortfall is flagged.
    """
    with get_db() as conn:
        order = conn.execute("SELECT * FROM medication_orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"success": False, "error": "Medication order not found"}

        conn.execute(
            "UPDATE medication_orders SET status='dispensed', dispensed_by=?, dispensed_at=?, pharmacist_notes=? WHERE id=?",
            (dispensed_by_name, _now_iso(), pharmacist_notes, order_id),
        )

        patient = conn.execute("SELECT ward_id FROM patients WHERE id=?", (order["patient_id"],)).fetchone()
        warning = None
        if patient:
            inv = conn.execute(
                "SELECT * FROM ward_inventory WHERE ward_id=? AND medicine_name=?",
                (patient["ward_id"], order["medicine_name"]),
            ).fetchone()
            if inv:
                new_qty = inv["quantity_on_hand"] - 1
                conn.execute(
                    "UPDATE ward_inventory SET quantity_on_hand=?, updated_at=? WHERE id=?",
                    (new_qty, _now_iso(), inv["id"]),
                )
                if new_qty <= inv["reorder_threshold"]:
                    warning = f"Low stock: {order['medicine_name']} at {new_qty} {inv['unit']} (reorder threshold {inv['reorder_threshold']})"
        return {"success": True, "warning": warning}


def administer_medication(order_id, administered_by_name):
    with get_db() as conn:
        order = conn.execute("SELECT * FROM medication_orders WHERE id=?", (order_id,)).fetchone()
        if not order or order["status"] != "dispensed":
            return False
        conn.execute(
            "UPDATE medication_orders SET status='administered', administered_by=?, administered_at=? WHERE id=?",
            (administered_by_name, _now_iso(), order_id),
        )
        return True


def discontinue_medication(order_id):
    with get_db() as conn:
        conn.execute("UPDATE medication_orders SET status='discontinued' WHERE id=?", (order_id,))


def get_inventory_item(item_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM ward_inventory WHERE id=?", (item_id,)).fetchone()
        return dict(row) if row else None


def get_ward_inventory(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT * FROM ward_inventory WHERE ward_id=?
               ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END, expiry_date ASC, medicine_name""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def upsert_inventory_item(ward_id, medicine_name, quantity_on_hand, unit="units", reorder_threshold=10, reorder_quantity=None):
    item_id = str(uuid.uuid4())
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM ward_inventory WHERE ward_id=? AND medicine_name=?", (ward_id, medicine_name)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE ward_inventory SET quantity_on_hand=?, unit=?, reorder_threshold=?, reorder_quantity=?, updated_at=? WHERE id=?",
                (quantity_on_hand, unit, reorder_threshold, reorder_quantity, _now_iso(), existing["id"]),
            )
            return existing["id"]
        conn.execute(
            "INSERT INTO ward_inventory (id, ward_id, medicine_name, quantity_on_hand, unit, reorder_threshold, reorder_quantity, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (item_id, ward_id, medicine_name, quantity_on_hand, unit, reorder_threshold, reorder_quantity, _now_iso()),
        )
        return item_id


# ======================================================================
# Specialist referrals (cardiology, neurology, etc.)
# ======================================================================

def create_referral(patient_id, specialty, reason, referred_by_id, referred_by_name):
    referral_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO referrals (id, patient_id, specialty, reason, status,
               referred_by_id, referred_by_name, created_at)
               VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (referral_id, patient_id, specialty, reason, referred_by_id, referred_by_name, _now_iso()),
        )
    return referral_id


def get_patient_referrals(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM referrals WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_referral(referral_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM referrals WHERE id=?", (referral_id,)).fetchone()
        return dict(row) if row else None


def get_pending_referrals_for_specialty(ward_id, specialty):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT referrals.*, patients.name as patient_name, patients.bed_number
               FROM referrals JOIN patients ON referrals.patient_id = patients.id
               WHERE patients.ward_id=? AND referrals.specialty=? AND referrals.status='pending'
               ORDER BY referrals.created_at ASC""",
            (ward_id, specialty),
        ).fetchall()
        return [dict(r) for r in rows]


def get_accepted_referrals_for_doctor(doctor_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT referrals.*, patients.name as patient_name, patients.bed_number
               FROM referrals JOIN patients ON referrals.patient_id = patients.id
               WHERE referrals.assigned_doctor_id=? AND referrals.status='accepted'
               ORDER BY referrals.created_at ASC""",
            (doctor_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def accept_referral(referral_id, doctor_id, doctor_name):
    with get_db() as conn:
        referral = conn.execute("SELECT * FROM referrals WHERE id=?", (referral_id,)).fetchone()
        if not referral or referral["status"] != "pending":
            return False
        conn.execute(
            "UPDATE referrals SET status='accepted', assigned_doctor_id=?, assigned_doctor_name=?, accepted_at=? WHERE id=?",
            (doctor_id, doctor_name, _now_iso(), referral_id),
        )
        return True


def complete_referral(referral_id, consultant_notes):
    with get_db() as conn:
        conn.execute(
            "UPDATE referrals SET status='completed', consultant_notes=?, completed_at=? WHERE id=?",
            (consultant_notes, _now_iso(), referral_id),
        )


# ======================================================================
# Bed occupancy forecasting
# ======================================================================

def get_occupancy_forecast(ward_id, lookback_days=7):
    """
    Honest, simple statistical forecast -- NOT a trained ML model.
    Computes historical admission and discharge RATES (events/hour)
    from real adt_events over the last `lookback_days`, then projects
    forward: occupied(t) = current_occupied + (admit_rate - discharge_rate) * t,
    clamped to [0, total_beds].

    Explicitly flags low-confidence results when there isn't enough
    ADT history yet (common in a fresh demo run) rather than presenting
    a guess as if it were reliable.
    """
    with get_db() as conn:
        total_beds = conn.execute("SELECT COUNT(*) as c FROM beds WHERE ward_id=?", (ward_id,)).fetchone()["c"]
        current_occupied = conn.execute(
            "SELECT COUNT(*) as c FROM beds WHERE ward_id=? AND status='occupied'", (ward_id,)
        ).fetchone()["c"]

        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        events = conn.execute(
            """SELECT adt_events.event_type, adt_events.timestamp FROM adt_events
               JOIN patients ON adt_events.patient_id = patients.id
               WHERE patients.ward_id=? AND adt_events.timestamp >= ?
                 AND adt_events.event_type IN ('admit', 'discharge')""",
            (ward_id, cutoff),
        ).fetchall()

        admit_count = sum(1 for e in events if e["event_type"] == "admit")
        discharge_count = sum(1 for e in events if e["event_type"] == "discharge")
        window_hours = lookback_days * 24

        admit_rate_per_hour = admit_count / window_hours
        discharge_rate_per_hour = discharge_count / window_hours
        net_rate_per_hour = admit_rate_per_hour - discharge_rate_per_hour

        def project(hours_ahead):
            projected = current_occupied + net_rate_per_hour * hours_ahead
            return max(0, min(total_beds, round(projected)))

        # With very little ADT history, a rate computed from e.g. 1-2
        # events is not meaningful -- say so rather than present false
        # precision.
        low_confidence = (admit_count + discharge_count) < 5

        return {
            "total_beds": total_beds,
            "current_occupied": current_occupied,
            "lookback_days": lookback_days,
            "observed_admits": admit_count,
            "observed_discharges": discharge_count,
            "projected_occupied_24h": project(24),
            "projected_occupied_48h": project(48),
            "low_confidence": low_confidence,
            "note": (
                "Not enough admission/discharge history yet for a reliable forecast -- "
                "this improves automatically as more ADT events occur."
                if low_confidence else
                "Linear projection from observed admission/discharge rates over the lookback window."
            ),
        }


# ======================================================================
# Audit log
# ======================================================================

def log_audit(actor_id, actor_name, actor_role, action, entity_type=None, entity_id=None, details=None):
    with get_db() as conn:
        conn.execute(
            """INSERT INTO audit_log (id, actor_id, actor_name, actor_role, action, entity_type, entity_id, details, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid.uuid4()), actor_id, actor_name, actor_role, action, entity_type, entity_id, details, _now_iso()),
        )


def get_audit_log(limit=200, action=None, actor_name=None):
    query = "SELECT * FROM audit_log WHERE 1=1"
    params = []
    if action:
        query += " AND action=?"
        params.append(action)
    if actor_name:
        query += " AND actor_name LIKE ?"
        params.append(f"%{actor_name}%")
    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)
    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Clinical notes (doctor progress/SOAP notes, nursing notes, handovers)
# ======================================================================

def create_clinical_note(patient_id, author_id, author_name, author_role, note_type,
                          subjective=None, objective=None, assessment=None, plan=None, content=None):
    note_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO clinical_notes
               (id, patient_id, author_id, author_name, author_role, note_type,
                subjective, objective, assessment, plan, content, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (note_id, patient_id, author_id, author_name, author_role, note_type,
             subjective, objective, assessment, plan, content, _now_iso()),
        )
    return note_id


def get_patient_notes(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM clinical_notes WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def update_patient_diagnosis(patient_id, diagnosis):
    with get_db() as conn:
        conn.execute("UPDATE patients SET diagnosis=? WHERE id=?", (diagnosis, patient_id))


def update_discharge_summary(patient_id, discharge_summary):
    with get_db() as conn:
        conn.execute("UPDATE patients SET discharge_summary=? WHERE id=?", (discharge_summary, patient_id))


def set_attending_physician(patient_id, physician_id, physician_name):
    with get_db() as conn:
        conn.execute(
            "UPDATE patients SET attending_physician_id=?, attending_physician_name=? WHERE id=?",
            (physician_id, physician_name, patient_id),
        )


def get_all_doctors():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, username, full_name, specialty FROM users WHERE role='doctor' ORDER BY full_name"
        ).fetchall()
        return [dict(r) for r in rows]


def get_doctor_task_list(doctor_id, ward_id):
    """
    A doctor's personal worklist: their patients (by attending_physician_id),
    overdue orders they placed, and referrals awaiting their acceptance.
    """
    with get_db() as conn:
        my_patients = conn.execute(
            "SELECT * FROM patients WHERE attending_physician_id=? AND discharged_at IS NULL",
            (doctor_id,),
        ).fetchall()

        overdue_orders = conn.execute(
            """SELECT orders.*, patients.name as patient_name, patients.bed_number
               FROM orders JOIN patients ON orders.patient_id = patients.id
               WHERE orders.ordered_by_id=? AND orders.status IN ('ordered','in_progress')
               ORDER BY orders.created_at ASC""",
            (doctor_id,),
        ).fetchall()

        return {
            "my_patients": [dict(r) for r in my_patients],
            "my_pending_orders": [dict(r) for r in overdue_orders],
        }


# ======================================================================
# Medication Administration Record (MAR)
# ======================================================================

def set_medication_schedule(order_id, scheduled_times):
    """scheduled_times: comma-separated 'HH:MM' string, e.g. '08:00,14:00,20:00'."""
    with get_db() as conn:
        conn.execute("UPDATE medication_orders SET scheduled_times=? WHERE id=?", (scheduled_times, order_id))


def log_medication_administration(medication_order_id, patient_id, status, administered_by, scheduled_time=None, notes=None):
    admin_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO medication_administrations
               (id, medication_order_id, patient_id, scheduled_time, status, administered_by, administered_at, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (admin_id, medication_order_id, patient_id, scheduled_time, status, administered_by, _now_iso(), notes),
        )
    return admin_id


def get_patient_mar(patient_id):
    with get_db() as conn:
        meds = conn.execute(
            """SELECT * FROM medication_orders WHERE patient_id=?
               AND status IN ('dispensed','administered') ORDER BY created_at DESC""",
            (patient_id,),
        ).fetchall()
        results = []
        for m in meds:
            d = dict(m)
            admin_rows = conn.execute(
                "SELECT * FROM medication_administrations WHERE medication_order_id=? ORDER BY administered_at DESC",
                (m["id"],),
            ).fetchall()
            d["administrations"] = [dict(r) for r in admin_rows]
            d["scheduled_times_list"] = [t.strip() for t in (m["scheduled_times"] or "").split(",") if t.strip()]
            results.append(d)
        return results


# ======================================================================
# Nursing risk screens (fall risk, pressure ulcer)
# ======================================================================

def create_risk_assessment(patient_id, assessment_type, score, risk_level, assessed_by):
    assessment_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO risk_assessments (id, patient_id, assessment_type, score, risk_level, assessed_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (assessment_id, patient_id, assessment_type, score, risk_level, assessed_by, _now_iso()),
        )
        column = "fall_risk_level" if assessment_type == "fall_risk" else "pressure_ulcer_risk_level"
        conn.execute(f"UPDATE patients SET {column}=? WHERE id=?", (risk_level, patient_id))
    return assessment_id


def get_patient_risk_assessments(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM risk_assessments WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Staff duty roster
# ======================================================================

def upsert_shift(user_id, user_name, role, ward_id, shift_date, shift_type):
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM shifts WHERE user_id=? AND shift_date=? AND shift_type=?",
            (user_id, shift_date, shift_type),
        ).fetchone()
        if existing:
            return existing["id"]
        shift_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO shifts (id, user_id, user_name, role, ward_id, shift_date, shift_type, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (shift_id, user_id, user_name, role, ward_id, shift_date, shift_type, _now_iso()),
        )
        return shift_id


def get_shifts(ward_id, shift_date=None):
    with get_db() as conn:
        if shift_date:
            rows = conn.execute(
                "SELECT * FROM shifts WHERE ward_id=? AND shift_date=? ORDER BY shift_type, user_name",
                (ward_id, shift_date),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM shifts WHERE ward_id=? ORDER BY shift_date DESC, shift_type, user_name",
                (ward_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def delete_shift(shift_id):
    with get_db() as conn:
        conn.execute("DELETE FROM shifts WHERE id=?", (shift_id,))


# ======================================================================
# Pharmacy: expiry tracking & dispensing history
# ======================================================================

def update_inventory_expiry(item_id, expiry_date, batch_number):
    with get_db() as conn:
        conn.execute(
            "UPDATE ward_inventory SET expiry_date=?, batch_number=? WHERE id=?",
            (expiry_date, batch_number, item_id),
        )


def get_expiring_inventory(ward_id, within_days=30):
    cutoff = (datetime.now(timezone.utc) + timedelta(days=within_days)).date().isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """SELECT * FROM ward_inventory WHERE ward_id=? AND expiry_date IS NOT NULL
               AND expiry_date <= ? ORDER BY expiry_date ASC""",
            (ward_id, cutoff),
        ).fetchall()
        return [dict(r) for r in rows]


def get_dispensing_history(ward_id, limit=100):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT medication_orders.*, patients.name as patient_name, patients.bed_number
               FROM medication_orders JOIN patients ON medication_orders.patient_id = patients.id
               WHERE patients.ward_id=? AND medication_orders.status IN ('dispensed','administered')
               ORDER BY medication_orders.dispensed_at DESC LIMIT ?""",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Department queue stats (radiology / pathology / MLT)
# ======================================================================

def get_department_stats(ward_id, order_type):
    with get_db() as conn:
        today = datetime.now(timezone.utc).date().isoformat()
        rows = conn.execute(
            """SELECT orders.created_at, orders.completed_at FROM orders
               JOIN patients ON orders.patient_id = patients.id
               WHERE patients.ward_id=? AND orders.order_type=? AND orders.status='completed'
                 AND orders.completed_at >= ?""",
            (ward_id, order_type, today),
        ).fetchall()
        completed_today = len(rows)
        tats = []
        for r in rows:
            try:
                created = datetime.fromisoformat(r["created_at"])
                completed = datetime.fromisoformat(r["completed_at"])
                tats.append((completed - created).total_seconds() / 60)
            except (TypeError, ValueError):
                continue
        avg_tat_minutes = round(sum(tats) / len(tats), 1) if tats else None

        pending_count = conn.execute(
            """SELECT COUNT(*) as c FROM orders JOIN patients ON orders.patient_id = patients.id
               WHERE patients.ward_id=? AND orders.order_type=? AND orders.status IN ('ordered','in_progress')""",
            (ward_id, order_type),
        ).fetchone()["c"]

        return {
            "completed_today": completed_today,
            "average_tat_minutes": avg_tat_minutes,
            "pending_count": pending_count,
        }


def mark_order_critical(order_id):
    with get_db() as conn:
        conn.execute("UPDATE orders SET is_critical=1 WHERE id=?", (order_id,))


# ======================================================================
# Hospital-wide admin summary extras
# ======================================================================

def get_low_stock_and_expiring(ward_id, expiry_within_days=30):
    with get_db() as conn:
        low_stock = conn.execute(
            "SELECT * FROM ward_inventory WHERE ward_id=? AND quantity_on_hand <= reorder_threshold",
            (ward_id,),
        ).fetchall()
    expiring = get_expiring_inventory(ward_id, expiry_within_days)
    return {"low_stock": [dict(r) for r in low_stock], "expiring_soon": expiring}


def get_adt_summary_today(ward_id):
    with get_db() as conn:
        today = datetime.now(timezone.utc).date().isoformat()
        rows = conn.execute(
            """SELECT adt_events.event_type, COUNT(*) as c FROM adt_events
               JOIN patients ON adt_events.patient_id = patients.id
               WHERE patients.ward_id=? AND adt_events.timestamp >= ?
               GROUP BY adt_events.event_type""",
            (ward_id, today),
        ).fetchall()
        counts = {r["event_type"]: r["c"] for r in rows}
        return {
            "admissions_today": counts.get("admit", 0),
            "discharges_today": counts.get("discharge", 0),
            "transfers_today": counts.get("transfer", 0),
        }


# ======================================================================
# Pharmacy: return/wastage adjustments and restock requests
# ======================================================================

def adjust_inventory(item_id, change_qty, reason, performed_by, notes=None):
    """reason: 'return' (adds back to stock) or 'wastage' (removes from stock)."""
    adj_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            "UPDATE ward_inventory SET quantity_on_hand = MAX(0, quantity_on_hand + ?) WHERE id=?",
            (change_qty, item_id),
        )
        conn.execute(
            """INSERT INTO inventory_adjustments (id, item_id, change_qty, reason, notes, performed_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (adj_id, item_id, change_qty, reason, notes, performed_by, _now_iso()),
        )
    return adj_id


def get_pending_condemnations(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT inventory_adjustments.*, ward_inventory.medicine_name
               FROM inventory_adjustments JOIN ward_inventory ON inventory_adjustments.item_id = ward_inventory.id
               WHERE ward_inventory.ward_id=? AND inventory_adjustments.reason='condemned'
                 AND inventory_adjustments.board_approved=0
               ORDER BY inventory_adjustments.created_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def approve_condemnation(adjustment_id, approved_by, board_members):
    with get_db() as conn:
        conn.execute(
            "UPDATE inventory_adjustments SET board_approved=1, approved_by=? WHERE id=?",
            (f"{approved_by} (board: {board_members})", adjustment_id),
        )

def get_inventory_adjustments(ward_id, limit=100):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT inventory_adjustments.*, ward_inventory.medicine_name
               FROM inventory_adjustments JOIN ward_inventory ON inventory_adjustments.item_id = ward_inventory.id
               WHERE ward_inventory.ward_id=? ORDER BY inventory_adjustments.created_at DESC LIMIT ?""",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def set_controlled_substance(item_id, is_controlled):
    with get_db() as conn:
        conn.execute("UPDATE ward_inventory SET is_controlled_substance=? WHERE id=?", (int(is_controlled), item_id))


def get_controlled_substance_register(ward_id):
    """
    Running-balance register for controlled/narcotic medicines: current
    stock plus every dispense and adjustment affecting it, most recent first.
    """
    with get_db() as conn:
        items = conn.execute(
            "SELECT * FROM ward_inventory WHERE ward_id=? AND is_controlled_substance=1",
            (ward_id,),
        ).fetchall()
        register = []
        for item in items:
            dispenses = conn.execute(
                """SELECT medication_orders.dispensed_at as ts, medication_orders.dosage,
                          patients.name as patient_name, medication_orders.dispensed_by as actor
                   FROM medication_orders JOIN patients ON medication_orders.patient_id = patients.id
                   WHERE medication_orders.medicine_name=? AND medication_orders.status IN ('dispensed','administered')
                     AND patients.ward_id=?""",
                (item["medicine_name"], ward_id),
            ).fetchall()
            adjustments = conn.execute(
                "SELECT created_at as ts, change_qty, reason, performed_by as actor FROM inventory_adjustments WHERE item_id=?",
                (item["id"],),
            ).fetchall()
            events = [{"type": "dispense", "timestamp": d["ts"], "detail": f"{d['dosage']} to {d['patient_name']}", "actor": d["actor"]} for d in dispenses]
            events += [{"type": a["reason"], "timestamp": a["ts"], "detail": f"{a['change_qty']:+d} units", "actor": a["actor"]} for a in adjustments]
            events.sort(key=lambda e: e["timestamp"] or "", reverse=True)
            register.append({
                "item_id": item["id"], "medicine_name": item["medicine_name"],
                "quantity_on_hand": item["quantity_on_hand"], "unit": item["unit"],
                "events": events[:20],
            })
        return register


def create_restock_request(item_id, medicine_name, requested_qty, requested_by):
    request_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO restock_requests (id, item_id, medicine_name, requested_qty, status, requested_by, created_at)
               VALUES (?, ?, ?, ?, 'pending', ?, ?)""",
            (request_id, item_id, medicine_name, requested_qty, requested_by, _now_iso()),
        )
    return request_id


def get_restock_requests(status=None):
    with get_db() as conn:
        if status:
            rows = conn.execute("SELECT * FROM restock_requests WHERE status=? ORDER BY created_at DESC", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM restock_requests ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def fulfill_restock_request(request_id):
    with get_db() as conn:
        conn.execute(
            "UPDATE restock_requests SET status='fulfilled', fulfilled_at=? WHERE id=?",
            (_now_iso(), request_id),
        )


# ======================================================================
# Admin: isolation bed usage, staffing ratios, referral TAT, credentials
# ======================================================================

def get_isolation_bed_usage(ward_id):
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) as c FROM beds WHERE ward_id=?", (ward_id,)).fetchone()["c"]
        isolation_capable = conn.execute(
            "SELECT COUNT(*) as c FROM beds WHERE ward_id=? AND isolation_capable=1", (ward_id,)
        ).fetchone()["c"]
        isolation_in_use = conn.execute(
            """SELECT COUNT(*) as c FROM patients WHERE ward_id=? AND discharged_at IS NULL AND isolation_required=1""",
            (ward_id,),
        ).fetchone()["c"]
        return {"total_beds": total, "isolation_capable_beds": isolation_capable, "isolation_patients_current": isolation_in_use}


def get_staffing_ratios(ward_id):
    """
    Headcount-based ratio (active patients : on-roster staff by role) --
    a demo-level approximation of the compliance metric, not a
    shift-accurate calculation (no per-shift patient assignment exists).
    """
    with get_db() as conn:
        patient_count = conn.execute(
            "SELECT COUNT(*) as c FROM patients WHERE ward_id=? AND discharged_at IS NULL", (ward_id,)
        ).fetchone()["c"]
        nurse_count = conn.execute("SELECT COUNT(*) as c FROM users WHERE role='nurse' AND ward_id=?", (ward_id,)).fetchone()["c"]
        doctor_count = conn.execute("SELECT COUNT(*) as c FROM users WHERE role='doctor' AND ward_id=?", (ward_id,)).fetchone()["c"]
        return {
            "patient_count": patient_count,
            "nurse_count": nurse_count,
            "doctor_count": doctor_count,
            "patients_per_nurse": round(patient_count / nurse_count, 1) if nurse_count else None,
            "patients_per_doctor": round(patient_count / doctor_count, 1) if doctor_count else None,
        }


def get_referral_tat(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT referrals.created_at, referrals.accepted_at, referrals.completed_at
               FROM referrals JOIN patients ON referrals.patient_id = patients.id
               WHERE patients.ward_id=?""",
            (ward_id,),
        ).fetchall()
        accept_times, complete_times = [], []
        for r in rows:
            try:
                created = datetime.fromisoformat(r["created_at"])
                if r["accepted_at"]:
                    accept_times.append((datetime.fromisoformat(r["accepted_at"]) - created).total_seconds() / 60)
                if r["completed_at"]:
                    ref_point = datetime.fromisoformat(r["accepted_at"]) if r["accepted_at"] else created
                    complete_times.append((datetime.fromisoformat(r["completed_at"]) - ref_point).total_seconds() / 60)
            except (TypeError, ValueError):
                continue
        return {
            "avg_minutes_to_accept": round(sum(accept_times) / len(accept_times), 1) if accept_times else None,
            "avg_minutes_accept_to_complete": round(sum(complete_times) / len(complete_times), 1) if complete_times else None,
            "total_referrals": len(rows),
        }


def set_license_expiry(user_id, expiry_date):
    with get_db() as conn:
        conn.execute("UPDATE users SET license_expiry=? WHERE id=?", (expiry_date, user_id))


def get_doctor_credentials(within_days=60):
    """Doctors whose license_expiry is within the given window (or already past)."""
    cutoff = (datetime.now(timezone.utc) + timedelta(days=within_days)).date().isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, username, full_name, specialty, license_expiry FROM users
               WHERE role='doctor' AND license_expiry IS NOT NULL AND license_expiry <= ?
               ORDER BY license_expiry ASC""",
            (cutoff,),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Nurse worklist (symmetric to the doctor's My Tasks): patients whose
# vitals haven't been checked recently, and scheduled medication doses
# that are due now or overdue against the MAR.
# ======================================================================

def get_nurse_tasks(ward_id, nurse_id=None, stale_hours=4):
    with get_db() as conn:
        patients = conn.execute(
            "SELECT id, name, bed_number FROM patients WHERE ward_id=? AND discharged_at IS NULL", (ward_id,)
        ).fetchall()

        vitals_due = []
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=stale_hours)).isoformat()
        for p in patients:
            latest = conn.execute(
                "SELECT timestamp FROM vitals WHERE patient_id=? ORDER BY timestamp DESC LIMIT 1", (p["id"],)
            ).fetchone()
            if not latest or latest["timestamp"] < cutoff:
                vitals_due.append({
                    "patient_id": p["id"], "patient_name": p["name"], "bed_number": p["bed_number"],
                    "last_reading_at": latest["timestamp"] if latest else None,
                })

        meds_due = []
        now = datetime.now(timezone.utc)
        today_str = now.date().isoformat()
        active_meds = conn.execute(
            """SELECT medication_orders.*, patients.name as patient_name, patients.bed_number
               FROM medication_orders JOIN patients ON medication_orders.patient_id = patients.id
               WHERE patients.ward_id=? AND medication_orders.status IN ('dispensed','administered')
                 AND medication_orders.scheduled_times IS NOT NULL AND medication_orders.scheduled_times != ''""",
            (ward_id,),
        ).fetchall()
        for m in active_meds:
            given_today = conn.execute(
                """SELECT scheduled_time FROM medication_administrations
                   WHERE medication_order_id=? AND administered_at >= ?""",
                (m["id"], today_str),
            ).fetchall()
            given_slots = {g["scheduled_time"] for g in given_today if g["scheduled_time"]}
            for slot in [t.strip() for t in m["scheduled_times"].split(",") if t.strip()]:
                if slot in given_slots:
                    continue
                try:
                    hour, minute = map(int, slot.split(":"))
                    slot_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                except ValueError:
                    continue
                if slot_dt <= now:
                    meds_due.append({
                        "medication_order_id": m["id"], "patient_id": m["patient_id"],
                        "patient_name": m["patient_name"], "bed_number": m["bed_number"],
                        "medicine_name": m["medicine_name"], "dosage": m["dosage"],
                        "scheduled_time": slot, "overdue": (now - slot_dt).total_seconds() > 1800,
                    })

        return {"vitals_due": vitals_due, "meds_due": meds_due, "my_patients": get_nurse_patients(nurse_id, ward_id) if nurse_id else []}


# ======================================================================
# Patient search (by name, MRN, bed, NIC)
# ======================================================================

def search_patients(ward_id, query):
    like = f"%{query}%"
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, name, mrn, bed_number, nic, discharged_at FROM patients
               WHERE ward_id=? AND discharged_at IS NULL
                 AND (name LIKE ? OR mrn LIKE ? OR bed_number LIKE ? OR nic LIKE ?)
               ORDER BY name LIMIT 20""",
            (ward_id, like, like, like, like),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Nurse-to-patient assignment (symmetric to attending_physician_id)
# ======================================================================

def assign_nurse(patient_id, nurse_id, nurse_name):
    with get_db() as conn:
        conn.execute(
            "UPDATE patients SET assigned_nurse_id=?, assigned_nurse_name=? WHERE id=?",
            (nurse_id, nurse_name, patient_id),
        )


def get_nurse_patients(nurse_id, ward_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM patients WHERE ward_id=? AND assigned_nurse_id=? AND discharged_at IS NULL",
            (ward_id, nurse_id),
        ).fetchall()
        return [dict(r) for r in rows]


def get_all_nurses(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, username, full_name FROM users WHERE role='nurse' AND ward_id=? ORDER BY full_name", (ward_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Alert escalation
# ======================================================================

def escalate_alert(alert_id, escalated_to, escalated_by):
    with get_db() as conn:
        conn.execute(
            "UPDATE alerts SET escalated_to=?, escalated_at=?, escalated_by=? WHERE id=?",
            (escalated_to, _now_iso(), escalated_by, alert_id),
        )


def get_alert_response_stats(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT alerts.timestamp, alerts.acknowledged_at FROM alerts
               JOIN patients ON alerts.patient_id = patients.id
               WHERE patients.ward_id=? AND alerts.acknowledged_at IS NOT NULL""",
            (ward_id,),
        ).fetchall()
        times = []
        for r in rows:
            try:
                created = datetime.fromisoformat(r["timestamp"])
                acked = datetime.fromisoformat(r["acknowledged_at"])
                times.append((acked - created).total_seconds() / 60)
            except (TypeError, ValueError):
                continue
        return {
            "avg_response_minutes": round(sum(times) / len(times), 1) if times else None,
            "total_acknowledged": len(times),
        }


# ======================================================================
# Bed capacity by type & turnaround time
# ======================================================================

def get_bed_capacity_by_type(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT bed_type,
                      COUNT(*) as total,
                      SUM(CASE WHEN status='vacant' THEN 1 ELSE 0 END) as vacant,
                      SUM(CASE WHEN status='occupied' THEN 1 ELSE 0 END) as occupied
               FROM beds WHERE ward_id=? GROUP BY bed_type""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def set_bed_type(bed_id, bed_type):
    with get_db() as conn:
        conn.execute("UPDATE beds SET bed_type=? WHERE id=?", (bed_type, bed_id))


def get_avg_bed_turnaround(ward_id):
    with get_db() as conn:
        row = conn.execute(
            "SELECT AVG(cleaning_minutes) as avg_min, COUNT(*) as n FROM bed_turnaround_log WHERE ward_id=?",
            (ward_id,),
        ).fetchone()
        return {"avg_turnaround_minutes": round(row["avg_min"], 1) if row["avg_min"] is not None else None, "sample_size": row["n"]}


# ======================================================================
# Admin analytics: length of stay & readmission rate
# ======================================================================

def get_average_length_of_stay(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT admission_date, discharged_at FROM patients WHERE ward_id=? AND discharged_at IS NOT NULL",
            (ward_id,),
        ).fetchall()
        durations = []
        for r in rows:
            try:
                admitted = datetime.fromisoformat(r["admission_date"])
                discharged = datetime.fromisoformat(r["discharged_at"])
                durations.append((discharged - admitted).total_seconds() / 3600)
            except (TypeError, ValueError):
                continue
        return {
            "avg_length_of_stay_hours": round(sum(durations) / len(durations), 1) if durations else None,
            "discharged_count": len(rows),
        }


def get_readmission_rate(ward_id, within_days=30):
    """
    Percentage of admissions where the same patient (matched by NIC,
    when present) had a prior discharge within the lookback window.
    Patients without an NIC on file can't be matched across admissions,
    so they're excluded from the denominator rather than assumed unique.
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT nic, admission_date FROM patients WHERE ward_id=? AND nic IS NOT NULL AND nic != '' ORDER BY nic, admission_date",
            (ward_id,),
        ).fetchall()
        by_nic = {}
        for r in rows:
            by_nic.setdefault(r["nic"], []).append(r["admission_date"])

        total_matchable = sum(len(v) for v in by_nic.values())
        readmissions = 0
        for nic, dates in by_nic.items():
            parsed = sorted(datetime.fromisoformat(d) for d in dates if d)
            for i in range(1, len(parsed)):
                if (parsed[i] - parsed[i - 1]).days <= within_days:
                    readmissions += 1

        return {
            "readmission_rate_pct": round(100 * readmissions / total_matchable, 1) if total_matchable else None,
            "readmissions": readmissions,
            "matchable_admissions": total_matchable,
        }


# ======================================================================
# Wound / pressure-ulcer assessment chart
# ======================================================================

def create_wound_assessment(patient_id, location, stage, length_cm, width_cm, drainage, dressing_applied, notes, assessed_by):
    assessment_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO wound_assessments
               (id, patient_id, location, stage, length_cm, width_cm, drainage, dressing_applied, notes, assessed_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (assessment_id, patient_id, location, stage, length_cm, width_cm, drainage, dressing_applied, notes, assessed_by, _now_iso()),
        )
    return assessment_id


def get_wound_assessments(patient_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM wound_assessments WHERE patient_id=? ORDER BY created_at DESC", (patient_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Fluid balance (intake/output) chart
# ======================================================================

def create_fluid_entry(patient_id, entry_type, category, volume_ml, recorded_by):
    entry_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO fluid_balance_entries (id, patient_id, entry_type, category, volume_ml, recorded_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (entry_id, patient_id, entry_type, category, volume_ml, recorded_by, _now_iso()),
        )
    return entry_id


def get_fluid_balance(patient_id, since_hours=24):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM fluid_balance_entries WHERE patient_id=? AND created_at >= ? ORDER BY created_at DESC",
            (patient_id, cutoff),
        ).fetchall()
        entries = [dict(r) for r in rows]
        total_intake = sum(e["volume_ml"] for e in entries if e["entry_type"] == "intake")
        total_output = sum(e["volume_ml"] for e in entries if e["entry_type"] == "output")
        return {
            "entries": entries,
            "total_intake_ml": total_intake,
            "total_output_ml": total_output,
            "balance_ml": total_intake - total_output,
            "window_hours": since_hours,
        }


# ======================================================================
# Multi-ward registry
# ======================================================================

def create_ward(ward_id, name, ward_type="general", institution_type="small_dh"):
    with get_db() as conn:
        existing = conn.execute("SELECT id FROM wards WHERE id=?", (ward_id,)).fetchone()
        if existing:
            return ward_id
        conn.execute(
            "INSERT INTO wards (id, name, ward_type, institution_type, created_at) VALUES (?, ?, ?, ?, ?)",
            (ward_id, name, ward_type, institution_type, _now_iso()),
        )
        return ward_id


def get_all_wards():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM wards ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def get_ward(ward_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM wards WHERE id=?", (ward_id,)).fetchone()
        return dict(row) if row else None


# ======================================================================
# Reference data seeding (notifiable diseases, essential drugs, ICD
# codes, supervision checklist items) -- idempotent, called at startup.
# ======================================================================

# Notifiable disease list per the manual (Ch.10 §10.5); the four marked
# True require immediate phone/telegram notification rather than the
# standard Form Health 544 batch process.
NOTIFIABLE_DISEASES = [
    ("Cholera", True), ("Plague", True), ("Yellow fever", True), ("Suspected poliomyelitis", True),
    ("Typhoid fever", False), ("Paratyphoid fever", False), ("Bacillary dysentery", False),
    ("Viral hepatitis", False), ("Diphtheria", False), ("Whooping cough", False), ("Tetanus", False),
    ("Tuberculosis", False), ("Leprosy", False), ("Measles", False), ("Chickenpox", False),
    ("Meningococcal meningitis", False), ("Rabies", False), ("Anthrax", False), ("Leptospirosis", False),
    ("Dengue fever", False), ("Malaria", False), ("Filariasis", False), ("HIV/AIDS", False),
    ("Food poisoning", False), ("Puerperal sepsis", False),
]

# Essential Drugs List (Annexure II) -- a representative subset of the
# manual's ~45-item mandated-availability list, matched against the
# medicine names this demo's inventory/orders actually use.
ESSENTIAL_DRUGS = [
    ("Paracetamol", "analgesic"), ("Aspirin", "analgesic"), ("Diclofenac", "analgesic"),
    ("Amoxicillin", "antibiotic"), ("Ampicillin", "antibiotic"), ("Cloxacillin", "antibiotic"),
    ("Ciprofloxacin", "antibiotic"), ("Metronidazole", "antibiotic"), ("Gentamicin", "antibiotic"),
    ("Cephalexin", "antibiotic"), ("Co-trimoxazole", "antibiotic"),
    ("Salbutamol", "respiratory"), ("Hydrocortisone", "steroid"), ("Prednisolone", "steroid"),
    ("Adrenaline", "emergency"), ("Atropine", "emergency"), ("Diazepam", "sedative"),
    ("Furosemide", "diuretic"), ("Omeprazole", "antacid"), ("Ranitidine", "antacid"),
    ("Insulin", "endocrine"), ("Metformin", "endocrine"), ("Glibenclamide", "endocrine"),
    ("Digoxin", "cardiac"), ("Atenolol", "cardiac"), ("Amlodipine", "cardiac"),
    ("Warfarin", "anticoagulant"), ("Heparin", "anticoagulant"),
    ("Normal saline", "iv_fluid"), ("Dextrose", "iv_fluid"), ("Ringer's lactate", "iv_fluid"),
    ("Oxytocin", "obstetric"), ("Magnesium sulphate", "obstetric"), ("Iron and folic acid", "obstetric"),
    ("ORS", "rehydration"), ("Vitamin K", "vitamin"), ("Chlorhexidine", "antiseptic"),
    ("Povidone iodine", "antiseptic"), ("Morphine", "controlled"), ("Pethidine", "controlled"),
]

# Small ICD-10 subset covering the conditions this demo actually admits
# for -- a real deployment would load the full ICD-10 table, but this
# is enough to make the IMMR export mean something.
ICD_CODES = [
    ("K35", "Acute appendicitis"), ("K80", "Cholelithiasis / cholecystitis"),
    ("J18", "Pneumonia, organism unspecified"), ("S72", "Fracture of femur"),
    ("I21", "Acute myocardial infarction"), ("I63", "Cerebral infarction (stroke)"),
    ("E10", "Type 1 diabetes mellitus"), ("E11", "Type 2 diabetes mellitus"),
    ("H25", "Age-related cataract"), ("J44", "COPD"), ("N39", "Urinary tract infection"),
    ("O80", "Normal delivery"), ("O82", "Delivery by caesarean section"), ("P07", "Preterm/low birth weight"),
    ("A09", "Gastroenteritis"), ("J45", "Asthma"), ("I10", "Essential hypertension"),
    ("N17", "Acute kidney injury"), ("K29", "Gastritis and duodenitis"), ("R10", "Abdominal pain"),
]

# Supervision checklist items (Ch.20 §20.4-20.5) -- daily and monthly.
SUPERVISION_CHECKLIST_ITEMS = [
    ("Ward and premises cleanliness", "daily"),
    ("Essential drug availability", "daily"),
    ("Sterilization chart entries up to date", "daily"),
    ("Staff attendance / punctuality", "daily"),
    ("Labour monitoring records (if applicable)", "daily"),
    ("Boiled/safe water supply", "monthly"),
    ("Ward-round timing compliance", "monthly"),
    ("Statutory returns submitted on time", "monthly"),
    ("Health education activity conducted", "monthly"),
    ("Registers up to date (BHT, notification, inventory)", "monthly"),
]




def seed_reference_data():
    """Idempotent -- INSERT OR IGNORE against unique names, safe to call on every startup."""
    with get_db() as conn:
        for name, immediate in NOTIFIABLE_DISEASES:
            conn.execute(
                "INSERT OR IGNORE INTO notifiable_diseases (id, name, immediate_notify) VALUES (?, ?, ?)",
                (str(uuid.uuid4()), name, int(immediate)),
            )
        for name, category in ESSENTIAL_DRUGS:
            conn.execute(
                "INSERT OR IGNORE INTO essential_drugs (id, medicine_name, category) VALUES (?, ?, ?)",
                (str(uuid.uuid4()), name, category),
            )
        for item_name, frequency in SUPERVISION_CHECKLIST_ITEMS:
            existing = conn.execute(
                "SELECT id FROM supervision_checklist_items WHERE item_name=?", (item_name,)
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO supervision_checklist_items (id, item_name, frequency) VALUES (?, ?, ?)",
                    (str(uuid.uuid4()), item_name, frequency),
                )


def get_icd_codes():
    return [{"code": c, "description": d} for c, d in ICD_CODES]


# ======================================================================
# Notifiable disease workflow
# ======================================================================

def get_notifiable_diseases():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM notifiable_diseases ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def match_notifiable_disease(diagnosis_text):
    """Case-insensitive substring match against the notifiable list --
    used to prompt (not force) notification when a diagnosis is saved."""
    if not diagnosis_text:
        return None
    text = diagnosis_text.lower()
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM notifiable_diseases").fetchall()
        for r in rows:
            if r["name"].lower() in text:
                return dict(r)
    return None


def create_disease_notification(patient_id, ward_id, disease_name, notified_by, notified_to, notes=None):
    notification_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO disease_notifications (id, patient_id, ward_id, disease_name, notified_by, notified_to, notified_at, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (notification_id, patient_id, ward_id, disease_name, notified_by, notified_to, _now_iso(), notes),
        )
    return notification_id


def get_disease_notifications(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT disease_notifications.*, patients.name as patient_name, patients.bed_number
               FROM disease_notifications JOIN patients ON disease_notifications.patient_id = patients.id
               WHERE disease_notifications.ward_id=? ORDER BY disease_notifications.notified_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Medico-legal case flagging
# ======================================================================

def create_medico_legal_case(patient_id, case_type, conflict_of_interest, referred_to, reason, notes, created_by):
    case_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO medico_legal_cases
               (id, patient_id, case_type, conflict_of_interest, referred_to, reason, notes, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (case_id, patient_id, case_type, int(conflict_of_interest), referred_to, reason, notes, created_by, _now_iso()),
        )
    return case_id


def get_medico_legal_cases(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT medico_legal_cases.*, patients.name as patient_name, patients.bed_number
               FROM medico_legal_cases JOIN patients ON medico_legal_cases.patient_id = patients.id
               WHERE patients.ward_id=? ORDER BY medico_legal_cases.created_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Adverse Drug Reaction reporting
# ======================================================================

def create_adr(patient_id, medicine_name, batch_number, manufacturer, reaction_description, severity, reported_by):
    adr_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO adverse_drug_reactions
               (id, patient_id, medicine_name, batch_number, manufacturer, reaction_description, severity, reported_by, reported_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (adr_id, patient_id, medicine_name, batch_number, manufacturer, reaction_description, severity, reported_by, _now_iso()),
        )
    return adr_id


def get_adrs(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT adverse_drug_reactions.*, patients.name as patient_name, patients.bed_number
               FROM adverse_drug_reactions JOIN patients ON adverse_drug_reactions.patient_id = patients.id
               WHERE patients.ward_id=? ORDER BY adverse_drug_reactions.reported_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Sterilization chart (CSSD)
# ======================================================================

def log_sterilization(ward_id, equipment, method, batch_number, cycle_confirmed, sterilized_by):
    log_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO sterilization_log (id, ward_id, equipment, method, batch_number, cycle_confirmed, sterilized_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (log_id, ward_id, equipment, method, batch_number, int(cycle_confirmed), sterilized_by, _now_iso()),
        )
    return log_id


def get_sterilization_log(ward_id, limit=100):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM sterilization_log WHERE ward_id=? ORDER BY created_at DESC LIMIT ?",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_sterilization_today_count(ward_id):
    today = datetime.now(timezone.utc).date().isoformat()
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as c FROM sterilization_log WHERE ward_id=? AND created_at >= ?",
            (ward_id, today),
        ).fetchone()
        return row["c"]


# ======================================================================
# Essential Drugs List compliance
# ======================================================================

def get_essential_drugs():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM essential_drugs ORDER BY medicine_name").fetchall()
        return [dict(r) for r in rows]


def get_essential_drugs_missing(ward_id):
    """Essential-list drugs that don't exist in inventory at all (not
    just low) -- the gap the ordinary low-stock check can't catch."""
    with get_db() as conn:
        stocked_names = {r["medicine_name"].lower() for r in conn.execute(
            "SELECT medicine_name FROM ward_inventory WHERE ward_id=?", (ward_id,)
        ).fetchall()}
        essentials = conn.execute("SELECT * FROM essential_drugs ORDER BY medicine_name").fetchall()
        return [dict(e) for e in essentials if e["medicine_name"].lower() not in stocked_names]


# ======================================================================
# Supervision checklist
# ======================================================================

def get_supervision_checklist_items():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM supervision_checklist_items ORDER BY frequency, item_name").fetchall()
        return [dict(r) for r in rows]


def log_supervision_check(item_id, ward_id, completed_by, notes=None):
    log_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO supervision_checklist_log (id, item_id, ward_id, completed_by, completed_at, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (log_id, item_id, ward_id, completed_by, _now_iso(), notes),
        )
    return log_id


def get_supervision_status(ward_id):
    """Each checklist item + when it was last completed for this ward, so
    the UI can flag anything overdue against its stated frequency."""
    with get_db() as conn:
        items = conn.execute("SELECT * FROM supervision_checklist_items ORDER BY frequency, item_name").fetchall()
        results = []
        for item in items:
            last = conn.execute(
                "SELECT completed_by, completed_at FROM supervision_checklist_log WHERE item_id=? AND ward_id=? ORDER BY completed_at DESC LIMIT 1",
                (item["id"], ward_id),
            ).fetchone()
            results.append({
                "id": item["id"], "item_name": item["item_name"], "frequency": item["frequency"],
                "last_completed_by": last["completed_by"] if last else None,
                "last_completed_at": last["completed_at"] if last else None,
            })
        return results


# ======================================================================
# Birth register + Monthly Maternity Return (maternity wards)
# ======================================================================

def create_birth_record(mother_patient_id, ward_id, delivery_date, delivery_type, outcome,
                         birth_weight_g, gestation_weeks, twin_group, attended_by, notes=None):
    record_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO birth_records
               (id, mother_patient_id, ward_id, delivery_date, delivery_type, outcome,
                birth_weight_g, gestation_weeks, twin_group, attended_by, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record_id, mother_patient_id, ward_id, delivery_date, delivery_type, outcome,
             birth_weight_g, gestation_weeks, twin_group, attended_by, notes, _now_iso()),
        )
    return record_id


def get_birth_records(ward_id, limit=200):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT birth_records.*, patients.name as mother_name, patients.bed_number
               FROM birth_records JOIN patients ON birth_records.mother_patient_id = patients.id
               WHERE birth_records.ward_id=? ORDER BY birth_records.delivery_date DESC LIMIT ?""",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_monthly_maternity_return(ward_id, year, month):
    start = f"{year:04d}-{month:02d}-01"
    end_month = month + 1 if month < 12 else 1
    end_year = year if month < 12 else year + 1
    end = f"{end_year:04d}-{end_month:02d}-01"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM birth_records WHERE ward_id=? AND delivery_date >= ? AND delivery_date < ?",
            (ward_id, start, end),
        ).fetchall()
        records = [dict(r) for r in rows]
        return {
            "year": year, "month": month,
            "total_deliveries": len(records),
            "live_births": sum(1 for r in records if r["outcome"] == "live_birth"),
            "still_births": sum(1 for r in records if r["outcome"] == "still_birth"),
            "lscs_count": sum(1 for r in records if r["delivery_type"] == "lscs"),
            "multiple_births": sum(1 for r in records if r["twin_group"] is not None),
            "records": records,
        }


# ======================================================================
# BHT renewal reminder (long-stay patients, Ch.3 §3.7)
# ======================================================================

def get_bht_renewal_due(ward_id, stay_days=90):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=stay_days)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, name, bed_number, admission_date FROM patients
               WHERE ward_id=? AND discharged_at IS NULL AND admission_date <= ?
               ORDER BY admission_date ASC""",
            (ward_id, cutoff),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Annual bed strength & staff return
# ======================================================================

def get_annual_bed_staff_return(ward_id):
    with get_db() as conn:
        bed_rows = conn.execute(
            "SELECT bed_type, COUNT(*) as c FROM beds WHERE ward_id=? GROUP BY bed_type", (ward_id,)
        ).fetchall()
        staff_rows = conn.execute(
            "SELECT role, COUNT(*) as c FROM users WHERE ward_id=? GROUP BY role", (ward_id,)
        ).fetchall()
        return {
            "as_of": _now_iso(),
            "beds_by_type": {r["bed_type"]: r["c"] for r in bed_rows},
            "total_beds": sum(r["c"] for r in bed_rows),
            "staff_by_role": {r["role"]: r["c"] for r in staff_rows},
            "total_staff": sum(r["c"] for r in staff_rows),
        }


# ======================================================================
# Quality indicator tabulation (Annexure I format)
# ======================================================================

def get_quality_indicators(ward_id):
    """
    Area/Activity | Indicator | Standard | Deficiency Identified --
    pulled from data already collected elsewhere in the system. The
    admin fills in "Action Taken" in the UI; that's not stored here.
    """
    dept_stats = {}
    for order_type in ("lab", "radiology"):
        dept_stats[order_type] = get_department_stats(ward_id, order_type)
    referral_tat = get_referral_tat(ward_id)
    alert_stats = get_alert_response_stats(ward_id)
    steril_today = get_sterilization_today_count(ward_id)
    missing_essential = get_essential_drugs_missing(ward_id)
    low_stock = get_low_stock_and_expiring(ward_id)
    notifications = get_disease_notifications(ward_id)

    rows = [
        {
            "area": "Diagnostic TAT (Lab)",
            "indicator": "Average turnaround time",
            "standard": "\u2264 240 min (routine)",
            "deficiency": f"{dept_stats['lab']['average_tat_minutes']} min avg" if dept_stats["lab"]["average_tat_minutes"] else "No completed orders yet",
        },
        {
            "area": "Diagnostic TAT (Radiology)",
            "indicator": "Average turnaround time",
            "standard": "\u2264 240 min (routine)",
            "deficiency": f"{dept_stats['radiology']['average_tat_minutes']} min avg" if dept_stats["radiology"]["average_tat_minutes"] else "No completed orders yet",
        },
        {
            "area": "Referral response",
            "indicator": "Average time to accept",
            "standard": "\u2264 30 min",
            "deficiency": f"{referral_tat['avg_minutes_to_accept']} min avg" if referral_tat["avg_minutes_to_accept"] else "No referrals yet",
        },
        {
            "area": "Alert response",
            "indicator": "Average acknowledgment time",
            "standard": "\u2264 15 min (critical)",
            "deficiency": f"{alert_stats['avg_response_minutes']} min avg" if alert_stats["avg_response_minutes"] else "No acknowledged alerts yet",
        },
        {
            "area": "Sterilization",
            "indicator": "Sterilization chart entries today",
            "standard": "\u2265 1 entry/day",
            "deficiency": "No entries logged today" if steril_today == 0 else f"{steril_today} entries logged",
        },
        {
            "area": "Essential drugs",
            "indicator": "Essential drugs available in inventory",
            "standard": "100% of Annexure II list stocked",
            "deficiency": f"{len(missing_essential)} essential drug(s) entirely absent" if missing_essential else "All essential drugs stocked",
        },
        {
            "area": "Drug stock",
            "indicator": "Low stock / expiring items",
            "standard": "0 items below reorder threshold",
            "deficiency": f"{len(low_stock['low_stock'])} low, {len(low_stock['expiring_soon'])} expiring soon",
        },
        {
            "area": "Disease notification",
            "indicator": "Notifiable disease cases notified",
            "standard": "100% notified within 24h of diagnosis",
            "deficiency": f"{len(notifications)} notification(s) on record",
        },
    ]
    return rows


# ======================================================================
# Staffing norms by institution type (Ch.3 §3.8 table)
# ======================================================================

STAFFING_NORMS = {
    "large_dh": {"patients_per_nurse": 6, "patients_per_attendant": 12},
    "small_dh": {"patients_per_nurse": 6, "patients_per_attendant": 12},
    "pu": {"patients_per_nurse": 10, "patients_per_attendant": None},
    "rh": {"patients_per_nurse": None, "patients_per_attendant": 6},
}


def get_staffing_norm_compliance(ward_id):
    ward = get_ward(ward_id)
    institution_type = ward["institution_type"] if ward else "small_dh"
    norm = STAFFING_NORMS.get(institution_type, STAFFING_NORMS["small_dh"])
    actual = get_staffing_ratios(ward_id)
    target = norm["patients_per_nurse"]
    within_norm = None
    if target is not None and actual["patients_per_nurse"] is not None:
        within_norm = actual["patients_per_nurse"] <= target
    return {
        "institution_type": institution_type,
        "target_patients_per_nurse": target,
        "actual_patients_per_nurse": actual["patients_per_nurse"],
        "within_norm": within_norm,
    }


# ======================================================================
# OPD (Outpatient Department) module
# ======================================================================

def _generate_opd_reference(conn, hospital_code="OPD"):
    """Generate OPD-YYYY-MMDD-00001 style references using a daily sequence."""
    now = datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM opd_visits WHERE registered_at LIKE ?",
        (f"{day}%",),
    ).fetchone()
    sequence = int(row["c"] or 0) + 1
    # Re-check in case an existing row was deleted; keep incrementing until unique.
    while True:
        ref = f"{hospital_code}-{now:%Y-%m%d}-{sequence:05d}"
        exists = conn.execute("SELECT 1 FROM opd_visits WHERE ref_no=?", (ref,)).fetchone()
        if not exists:
            return ref
        sequence += 1


def _get_or_create_opd_patient(conn, patient_name, patient_age, patient_gender, nic, phone, address=None, dob=None):
    now = _now_iso()
    if nic:
        row = conn.execute("SELECT * FROM opd_patients WHERE nic=?", (nic,)).fetchone()
        if row:
            conn.execute(
                "UPDATE opd_patients SET name=?, gender=COALESCE(?,gender), contact=COALESCE(?,contact), address=COALESCE(?,address), dob=COALESCE(?,dob), updated_at=? WHERE id=?",
                (patient_name, patient_gender, phone, address, dob, now, row["id"]),
            )
            return row["id"]
    patient_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO opd_patients (id,nic,name,dob,gender,contact,address,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (patient_id, nic, patient_name, dob, patient_gender, phone, address, now, now),
    )
    return patient_id


def create_opd_visit(ward_id, patient_name, patient_age, patient_gender, nic, phone,
                     visit_type, is_fever_case, chief_complaint, registered_by,
                     department="general_medicine", address=None, dob=None, reception_id=None):
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        patient_id = _get_or_create_opd_patient(
            conn, patient_name, patient_age, patient_gender, nic, phone, address, dob
        )
        ref_no = _generate_opd_reference(conn)
        visit_id = str(uuid.uuid4())
        registered_at = _now_iso()
        conn.execute(
            """INSERT INTO opd_visits
               (id, ward_id, ticket_number, ref_no, patient_id, reception_id, patient_name, patient_age,
                patient_gender, nic, phone, address, dob, department, visit_type,
                is_fever_case, chief_complaint, registered_by, registered_at, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (visit_id, ward_id, ref_no, ref_no, patient_id, reception_id, patient_name, patient_age,
             patient_gender, nic, phone, address, dob, department, visit_type,
             int(is_fever_case), chief_complaint, registered_by, registered_at, "waiting"),
        )
    return {"id": visit_id, "ref_no": ref_no, "ticket_number": ref_no, "patient_id": patient_id,
            "registered_at": registered_at}


def get_opd_queue(ward_id, department=None):
    """Visits waiting for consultation; doctors can filter to their department."""
    with get_db() as conn:
        if department:
            rows = conn.execute(
                "SELECT * FROM opd_visits WHERE ward_id=? AND department=? AND disposal IS NULL ORDER BY registered_at ASC",
                (ward_id, department),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM opd_visits WHERE ward_id=? AND disposal IS NULL ORDER BY registered_at ASC",
                (ward_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_opd_visit(visit_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM opd_visits WHERE id=?", (visit_id,)).fetchone()
        return dict(row) if row else None


def ensure_live_test_opd(ref_no="OPD-LIVE-TEST-001", device_id="ESP32-PM-001"):
    """Create/reuse a dedicated demo OPD visit for the physical ESP32 live test.
    This is intentionally separate from real patient registration and is for
    demonstrations/integration testing only.
    """
    with get_db() as conn:
        row=conn.execute("SELECT * FROM opd_visits WHERE ref_no=?", (ref_no,)).fetchone()
        if row:
            return dict(row)
        patient_id="LIVE-TEST-PATIENT-001"
        now=_now_iso()
        patient=conn.execute("SELECT id FROM opd_patients WHERE id=?", (patient_id,)).fetchone()
        if not patient:
            conn.execute("""INSERT INTO opd_patients(id,nic,name,dob,gender,contact,address,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                         (patient_id, "TEST-NIC-001", "Live Test Patient", "1990-01-01", "Other",
                          "0000000000", "ESP32 Live Test", now, now))
        visit_id=str(uuid.uuid4())
        conn.execute("""INSERT INTO opd_visits
            (id,ward_id,ticket_number,ref_no,patient_id,reception_id,patient_name,patient_age,
             patient_gender,nic,phone,address,dob,department,visit_type,is_fever_case,
             chief_complaint,registered_by,registered_at,status)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (visit_id,"ward-1",ref_no,ref_no,patient_id,None,"Live Test Patient",36,"Other",
             "TEST-NIC-001","0000000000","ESP32 Live Test","1990-01-01","general_medicine",
             "first_visit",0,"ESP32 live sensor integration test","SYSTEM",now,"waiting"))
        return dict(conn.execute("SELECT * FROM opd_visits WHERE id=?", (visit_id,)).fetchone())

def get_opd_by_ref(ref_no):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM opd_visits WHERE ref_no=? OR ticket_number=?", (ref_no, ref_no)).fetchone()
        if not row:
            return None
        visit = dict(row)
        if visit.get("patient_id"):
            patient = conn.execute("SELECT * FROM opd_patients WHERE id=?", (visit["patient_id"],)).fetchone()
            visit["patient"] = dict(patient) if patient else None
            history = conn.execute(
                "SELECT ref_no, department, chief_complaint, registered_at, diagnosis, prescription, referral, admission_decision, status FROM opd_visits WHERE patient_id=? ORDER BY registered_at DESC LIMIT 20",
                (visit["patient_id"],),
            ).fetchall()
            visit["visit_history"] = [dict(r) for r in history]
            consultation = conn.execute("SELECT * FROM consultations WHERE ref_no=?", (visit["ref_no"],)).fetchone()
            visit["consultation"] = dict(consultation) if consultation else None
        return visit


def search_opd_visits(query=None, nic=None, date_str=None, ward_id=None):
    with get_db() as conn:
        clauses, params = [], []
        if ward_id:
            clauses.append("v.ward_id=?"); params.append(ward_id)
        if query:
            q=f"%{query}%"
            clauses.append("(v.ref_no LIKE ? OR v.ticket_number LIKE ? OR v.patient_name LIKE ?)"); params.extend([q,q,q])
        if nic:
            clauses.append("v.nic=?"); params.append(nic)
        if date_str:
            clauses.append("v.registered_at LIKE ?"); params.append(f"{date_str}%")
        where = " AND ".join(clauses) if clauses else "1=1"
        rows = conn.execute(
            f"SELECT v.*, p.address, p.dob FROM opd_visits v LEFT JOIN opd_patients p ON p.id=v.patient_id WHERE {where} ORDER BY v.registered_at DESC LIMIT 100",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def see_opd_patient(visit_id, seen_by_id, seen_by_name, diagnosis, icd_code):
    with get_db() as conn:
        conn.execute(
            "UPDATE opd_visits SET seen_by_id=?, seen_by_name=?, diagnosis=?, icd_code=?, seen_at=?, status='in_consultation' WHERE id=?",
            (seen_by_id, seen_by_name, diagnosis, icd_code, _now_iso(), visit_id),
        )


def save_opd_consultation(ref_no, doctor_id, doctor_name, department, diagnosis=None,
                          prescription=None, notes=None, referral=None, admission_decision=None,
                          vitals=None):
    with get_db() as conn:
        visit = conn.execute("SELECT * FROM opd_visits WHERE ref_no=?", (ref_no,)).fetchone()
        if not visit:
            raise ValueError("OPD reference number not found")
        if visit["department"] and department != visit["department"]:
            raise PermissionError("Doctor department does not match this OPD visit")
        now = _now_iso()
        existing = conn.execute("SELECT id FROM consultations WHERE ref_no=?", (ref_no,)).fetchone()
        if existing:
            conn.execute(
                """UPDATE consultations SET doctor_id=?, doctor_name=?, department=?, diagnosis=?, prescription=?, notes=?, referral=?, admission_decision=?, updated_at=? WHERE ref_no=?""",
                (doctor_id, doctor_name, department, diagnosis, prescription, notes, referral, admission_decision, now, ref_no),
            )
        else:
            conn.execute(
                """INSERT INTO consultations (id,ref_no,patient_id,doctor_id,doctor_name,department,diagnosis,prescription,notes,referral,admission_decision,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (str(uuid.uuid4()), ref_no, visit["patient_id"], doctor_id, doctor_name, department,
                 diagnosis, prescription, notes, referral, admission_decision, now, now),
            )
        conn.execute(
            """UPDATE opd_visits SET diagnosis=?, prescription=?, referral=?, admission_decision=?, vitals_json=?, seen_by_id=?, seen_by_name=?, seen_at=COALESCE(seen_at,?), status=? WHERE ref_no=?""",
            (diagnosis, prescription, referral, admission_decision, json.dumps(vitals) if vitals is not None else visit["vitals_json"],
             doctor_id, doctor_name, now, "completed" if admission_decision in ("discharged","admitted","referred") else "in_consultation", ref_no),
        )
    return get_opd_by_ref(ref_no)


def dispose_opd_visit(visit_id, disposal, disposal_bed_id, disposal_notes):
    with get_db() as conn:
        conn.execute(
            "UPDATE opd_visits SET disposal=?, disposal_bed_id=?, disposal_notes=?, admission_decision=?, status=?, disposed_at=? WHERE id=?",
            (disposal, disposal_bed_id, disposal_notes, disposal, disposal, _now_iso(), visit_id),
        )


def get_opd_register(ward_id, date_str=None):
    date_str = date_str or datetime.now(timezone.utc).date().isoformat()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM opd_visits WHERE ward_id=? AND registered_at LIKE ? ORDER BY registered_at ASC",
            (ward_id, f"{date_str}%"),
        ).fetchall()
        return [dict(r) for r in rows]


def get_opd_daily_summary(ward_id, date_str=None):
    visits = get_opd_register(ward_id, date_str)
    return {
        "date": date_str or datetime.now(timezone.utc).date().isoformat(),
        "total_visits": len(visits),
        "first_visits": sum(1 for v in visits if v["visit_type"] == "first_visit"),
        "subsequent_visits": sum(1 for v in visits if v["visit_type"] == "subsequent_visit"),
        "fever_cases": sum(1 for v in visits if v["is_fever_case"]),
        "discharged": sum(1 for v in visits if v["disposal"] == "discharged"),
        "admitted": sum(1 for v in visits if v["disposal"] == "admitted"),
        "referred": sum(1 for v in visits if v["disposal"] == "referred"),
        "still_waiting": sum(1 for v in visits if v["disposal"] is None),
    }


def get_opd_quarterly_return(ward_id, year, quarter):
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 3
    start = f"{year:04d}-{start_month:02d}-01"
    end = f"{year:04d}-{end_month:02d}-01" if end_month <= 12 else f"{year + 1:04d}-01-01"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM opd_visits WHERE ward_id=? AND registered_at >= ? AND registered_at < ?",
            (ward_id, start, end),
        ).fetchall()
        visits = [dict(r) for r in rows]
        return {
            "year": year, "quarter": quarter,
            "total_visits": len(visits),
            "first_visits": sum(1 for v in visits if v["visit_type"] == "first_visit"),
            "subsequent_visits": sum(1 for v in visits if v["visit_type"] == "subsequent_visit"),
            "fever_cases": sum(1 for v in visits if v["is_fever_case"]),
            "discharged": sum(1 for v in visits if v["disposal"] == "discharged"),
            "admitted": sum(1 for v in visits if v["disposal"] == "admitted"),
            "referred": sum(1 for v in visits if v["disposal"] == "referred"),
        }


def create_ambulance(vehicle_number, ambulance_type="basic", crew_name=None, crew_phone=None):
    with get_db() as conn:
        aid=str(uuid.uuid4())
        conn.execute("INSERT INTO ambulances (id,vehicle_number,ambulance_type,status,crew_name,crew_phone,updated_at) VALUES (?,?,?,?,?,?,?)",
                     (aid,vehicle_number,ambulance_type,"available",crew_name,crew_phone,_now_iso()))
        return dict(conn.execute("SELECT * FROM ambulances WHERE id=?", (aid,)).fetchone())


def list_ambulances():
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM ambulances ORDER BY vehicle_number").fetchall()]


def create_transfer_request(data):
    with get_db() as conn:
        tid=str(uuid.uuid4())
        now=_now_iso()
        conn.execute("""INSERT INTO transfer_requests
            (id,ref_no,patient_id,requesting_doctor_id,requesting_doctor_name,reason,urgency,required_care_level,destination_hospital,destination_contact,pickup_location,destination_location,patient_summary,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tid,data["ref_no"],data.get("patient_id"),data["requesting_doctor_id"],data["requesting_doctor_name"],data["reason"],data["urgency"],data["required_care_level"],data["destination_hospital"],data.get("destination_contact"),data["pickup_location"],data.get("destination_location"),data.get("patient_summary"),now))
        return dict(conn.execute("SELECT * FROM transfer_requests WHERE id=?",(tid,)).fetchone())


def list_transfer_requests(status=None):
    with get_db() as conn:
        if status:
            rows=conn.execute("SELECT * FROM transfer_requests WHERE status=? ORDER BY created_at DESC",(status,)).fetchall()
        else:
            rows=conn.execute("SELECT * FROM transfer_requests ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def get_transfer(transfer_id):
    with get_db() as conn:
        row=conn.execute("SELECT * FROM transfer_requests WHERE id=?",(transfer_id,)).fetchone()
        if not row:return None
        d=dict(row)
        d["tracking"]=[dict(x) for x in conn.execute("SELECT * FROM transfer_tracking WHERE transfer_id=? ORDER BY recorded_at",(transfer_id,)).fetchall()]
        h=conn.execute("SELECT * FROM transfer_handover WHERE transfer_id=?",(transfer_id,)).fetchone()
        d["handover"]=dict(h) if h else None
        return d


def recommend_ambulance(required_care_level="general"):
    """Return the best available ambulance for the requested acuity.
    Preference order is exact care capability, then basic transport.
    If GPS is populated, callers can use latitude/longitude for distance-aware
    selection; this demo keeps the matching deterministic and local.
    """
    required = (required_care_level or "general").lower()
    rank = {"icu": 0, "hdu": 1, "neonatal": 0, "general": 2, "basic": 3}
    with get_db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM ambulances WHERE status='available'").fetchall()]
    compatible = []
    for a in rows:
        typ=(a.get("ambulance_type") or "basic").lower()
        if required in ("icu", "hdu", "neonatal") and typ not in (required, "icu" if required=="hdu" else required):
            continue
        compatible.append(a)
    compatible.sort(key=lambda a: rank.get((a.get("ambulance_type") or "basic").lower(), 9))
    return compatible[0] if compatible else None


def dispatch_transfer(transfer_id, ambulance_id, eta_minutes=None):
    with get_db() as conn:
        now=_now_iso()
        amb=conn.execute("SELECT * FROM ambulances WHERE id=?",(ambulance_id,)).fetchone()
        if not amb: raise ValueError("Ambulance not found")
        if amb["status"] != "available": raise ValueError("Ambulance is not available")
        conn.execute("UPDATE ambulances SET status='en_route', updated_at=? WHERE id=?",(now,ambulance_id))
        conn.execute("UPDATE transfer_requests SET ambulance_id=?, status='dispatched', eta_minutes=?, dispatched_at=? WHERE id=?",(ambulance_id,eta_minutes,now,transfer_id))
    return get_transfer(transfer_id)


def update_transfer_location(transfer_id, latitude, longitude, status=None):
    with get_db() as conn:
        now=_now_iso()
        conn.execute("INSERT INTO transfer_tracking (id,transfer_id,latitude,longitude,status,recorded_at) VALUES (?,?,?,?,?,?)",
                     (str(uuid.uuid4()),transfer_id,latitude,longitude,status,now))
        if status:
            conn.execute("UPDATE transfer_requests SET status=? WHERE id=?",(status,transfer_id))
    return get_transfer(transfer_id)


def set_transfer_bed_status(transfer_id, confirmed):
    with get_db() as conn:
        conn.execute("UPDATE transfer_requests SET bed_confirmed=?, receiving_team_notified=? WHERE id=?",(int(confirmed),int(confirmed),transfer_id))
    return get_transfer(transfer_id)


def complete_transfer(transfer_id, crew_signed_by, receiving_signed_by, patient_condition, handover_notes):
    with get_db() as conn:
        now=_now_iso()
        conn.execute("""INSERT OR REPLACE INTO transfer_handover
            (id,transfer_id,crew_signed_by,receiving_signed_by,patient_condition,handover_notes,signed_at)
            VALUES (?,?,?,?,?,?,?)""",(str(uuid.uuid4()),transfer_id,crew_signed_by,receiving_signed_by,patient_condition,handover_notes,now))
        row=conn.execute("SELECT ambulance_id FROM transfer_requests WHERE id=?",(transfer_id,)).fetchone()
        if row and row["ambulance_id"]:
            conn.execute("UPDATE ambulances SET status='available',updated_at=? WHERE id=?",(now,row["ambulance_id"]))
        conn.execute("UPDATE transfer_requests SET status='completed',completed_at=?,arrived_at=? WHERE id=?",(now,now,transfer_id))
    return get_transfer(transfer_id)


# ======================================================================
# IMMR (Indoor Morbidity & Mortality Return) -- quarterly
# ======================================================================

def get_immr(ward_id, year, quarter):
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 3
    start = f"{year:04d}-{start_month:02d}-01"
    end = f"{year:04d}-{end_month:02d}-01" if end_month <= 12 else f"{year + 1:04d}-01-01"
    with get_db() as conn:
        discharged = conn.execute(
            """SELECT icd_code, diagnosis, admission_date, discharged_at, discharge_disposition,
                      death_referred_for_inquest FROM patients
               WHERE ward_id=? AND discharged_at >= ? AND discharged_at < ?""",
            (ward_id, start, end),
        ).fetchall()
        admitted = conn.execute(
            "SELECT COUNT(*) as c FROM patients WHERE ward_id=? AND admission_date >= ? AND admission_date < ?",
            (ward_id, start, end),
        ).fetchone()["c"]

        by_code = {}
        deaths_within_24h = 0
        total_deaths = 0
        deaths_referred_inquest = 0
        for r in discharged:
            code = r["icd_code"] or "UNCODED"
            by_code.setdefault(code, {"diagnosis": r["diagnosis"] or code, "discharges": 0, "deaths": 0})
            by_code[code]["discharges"] += 1
            if r["discharge_disposition"] == "death":
                total_deaths += 1
                by_code[code]["deaths"] += 1
                if r["death_referred_for_inquest"]:
                    deaths_referred_inquest += 1
                try:
                    admitted_dt = datetime.fromisoformat(r["admission_date"])
                    discharged_dt = datetime.fromisoformat(r["discharged_at"])
                    if (discharged_dt - admitted_dt).total_seconds() <= 24 * 3600:
                        deaths_within_24h += 1
                except (TypeError, ValueError):
                    pass

        try:
            patient_days = sum(
                (datetime.fromisoformat(r["discharged_at"]) - datetime.fromisoformat(r["admission_date"])).days
                for r in discharged if r["admission_date"] and r["discharged_at"]
            )
        except (TypeError, ValueError):
            patient_days = None

        return {
            "year": year, "quarter": quarter,
            "admissions": admitted,
            "discharges": len(discharged),
            "deaths_total": total_deaths,
            "deaths_within_24h": deaths_within_24h,
            "deaths_referred_for_inquest": deaths_referred_inquest,
            "patient_days": patient_days,
            "by_icd_code": [{"code": k, **v} for k, v in sorted(by_code.items())],
        }


def get_inpatient_disease_register(ward_id):
    """BHT/MRN, age, sex, discharge month, per diagnosis code -- the
    register view that feeds the IMMR above."""
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, mrn, name, age, gender, icd_code, diagnosis, admission_date, discharged_at
               FROM patients WHERE ward_id=? AND icd_code IS NOT NULL
               ORDER BY icd_code, discharged_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# HAI (Hospital-Acquired Infection) surveillance
# ======================================================================

def create_hai_case(patient_id, ward_id, infection_type, onset_date, surveillance_method,
                     suspected_source, reported_by):
    case_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO hai_cases
               (id, patient_id, ward_id, infection_type, onset_date, surveillance_method, suspected_source, reported_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (case_id, patient_id, ward_id, infection_type, onset_date, surveillance_method, suspected_source, reported_by, _now_iso()),
        )
    return case_id


def get_hai_cases(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT hai_cases.*, patients.name as patient_name, patients.bed_number
               FROM hai_cases JOIN patients ON hai_cases.patient_id = patients.id
               WHERE hai_cases.ward_id=? ORDER BY hai_cases.created_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def icn_sign_off_hai(case_id, icn_notes):
    with get_db() as conn:
        conn.execute("UPDATE hai_cases SET icn_sign_off=1, icn_notes=? WHERE id=?", (icn_notes, case_id))


def get_hai_rate(ward_id):
    with get_db() as conn:
        total_admissions = conn.execute(
            "SELECT COUNT(*) as c FROM patients WHERE ward_id=?", (ward_id,)
        ).fetchone()["c"]
        hai_count = conn.execute(
            "SELECT COUNT(*) as c FROM hai_cases WHERE ward_id=?", (ward_id,)
        ).fetchone()["c"]
        return {
            "hai_cases": hai_count,
            "total_admissions": total_admissions,
            "hai_rate_pct": round(100 * hai_count / total_admissions, 2) if total_admissions else None,
        }


# ======================================================================
# Inter-institutional referral (RH -> PU -> DH, with back-referral)
# ======================================================================

def create_facility_referral(patient_id, ward_id, direction, receiving_institution, reason,
                              transport_arrangement, back_referral_of, referred_by):
    referral_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO facility_referrals
               (id, patient_id, ward_id, direction, receiving_institution, reason, transport_arrangement,
                back_referral_of, status, referred_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
            (referral_id, patient_id, ward_id, direction, receiving_institution, reason,
             transport_arrangement, back_referral_of, referred_by, _now_iso()),
        )
    return referral_id


def get_facility_referrals(ward_id):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT facility_referrals.*, patients.name as patient_name, patients.bed_number
               FROM facility_referrals JOIN patients ON facility_referrals.patient_id = patients.id
               WHERE facility_referrals.ward_id=? ORDER BY facility_referrals.created_at DESC""",
            (ward_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_facility_referral_status(referral_id, status):
    with get_db() as conn:
        conn.execute("UPDATE facility_referrals SET status=? WHERE id=?", (status, referral_id))


# ======================================================================
# ABC analysis for annual drug estimation
# ======================================================================

def get_abc_analysis(ward_id, days=365):
    """
    Categorizes each medicine by consumption value over the lookback
    window: A = top items making up 80% of cumulative dispensed
    quantity, B = next 15%, C = the remaining 5% -- the manual's
    cost-based categorization, approximated here by quantity dispensed
    since this demo doesn't track unit cost.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """SELECT medicine_name, COUNT(*) as dispense_count FROM medication_orders
               JOIN patients ON medication_orders.patient_id = patients.id
               WHERE patients.ward_id=? AND medication_orders.status IN ('dispensed','administered')
                 AND medication_orders.dispensed_at >= ?
               GROUP BY medicine_name ORDER BY dispense_count DESC""",
            (ward_id, cutoff),
        ).fetchall()
        items = [dict(r) for r in rows]
        total = sum(i["dispense_count"] for i in items)
        if total == 0:
            return []
        cumulative = 0
        for item in items:
            cumulative += item["dispense_count"]
            pct = 100 * cumulative / total
            item["cumulative_pct"] = round(pct, 1)
            item["category"] = "A" if pct <= 80 else ("B" if pct <= 95 else "C")
        return items


# ======================================================================
# Vaccine cold-chain temperature log
# ======================================================================

def log_cold_chain(ward_id, unit_name, temperature_c, within_range, recorded_by):
    log_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO cold_chain_log (id, ward_id, unit_name, temperature_c, within_range, recorded_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (log_id, ward_id, unit_name, temperature_c, int(within_range), recorded_by, _now_iso()),
        )
    return log_id


def get_cold_chain_log(ward_id, limit=100):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM cold_chain_log WHERE ward_id=? ORDER BY created_at DESC LIMIT ?",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


# ======================================================================
# Ward conference / in-service training log
# ======================================================================

def log_training(ward_id, title, training_type, conducted_by, attendees, training_date, notes):
    log_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """INSERT INTO training_log (id, ward_id, title, training_type, conducted_by, attendees, training_date, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (log_id, ward_id, title, training_type, conducted_by, attendees, training_date, notes, _now_iso()),
        )
    return log_id


def get_training_log(ward_id, limit=100):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM training_log WHERE ward_id=? ORDER BY training_date DESC LIMIT ?",
            (ward_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_monitor_device(device_id):
    with get_db() as conn:
        row=conn.execute("SELECT * FROM monitoring_devices WHERE id=?", (device_id,)).fetchone()
        return dict(row) if row else None


def upsert_monitor_device(device_id, device_name=None, mac_address=None, status="online", battery_percent=None, wifi_rssi=None, ref_no=None):
    now=_now_iso()
    with get_db() as conn:
        existing=conn.execute("SELECT id FROM monitoring_devices WHERE id=?", (device_id,)).fetchone()
        if existing:
            conn.execute("""UPDATE monitoring_devices SET device_name=COALESCE(?,device_name), mac_address=COALESCE(?,mac_address), status=?, assigned_ref_no=COALESCE(?,assigned_ref_no), last_seen=?, battery_percent=?, wifi_rssi=?, updated_at=? WHERE id=?""",
                         (device_name, mac_address, status, ref_no, now, battery_percent, wifi_rssi, now, device_id))
        else:
            conn.execute("""INSERT INTO monitoring_devices(id,device_name,device_type,mac_address,status,assigned_ref_no,last_seen,battery_percent,wifi_rssi,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                         (device_id, device_name or device_id, "esp32_patient_monitor", mac_address, status, ref_no, now, battery_percent, wifi_rssi, now, now))
    return get_monitor_device(device_id)


def assign_monitor_device(device_id, ref_no):
    visit=get_opd_by_ref(ref_no)
    if not visit:
        raise ValueError("OPD reference number not found")
    patient_id=visit.get("patient_id")
    now=_now_iso()
    with get_db() as conn:
        conn.execute("""UPDATE monitoring_devices SET assigned_ref_no=?, assigned_patient_id=?, status='assigned', updated_at=? WHERE id=?""",
                     (ref_no, patient_id, now, device_id))
    return get_monitor_device(device_id)


def start_monitor_session(device_id, ref_no, started_by=None):
    visit=get_opd_by_ref(ref_no)
    if not visit:
        raise ValueError("OPD reference number not found")
    patient_id=visit.get("patient_id")
    # Bridge the OPD master patient into the existing ward-vitals model so
    # live monitoring can reuse NEWS2, alerts, history and WebSocket cards.
    with get_db() as conn:
        existing=conn.execute("SELECT id FROM patients WHERE id=?", (patient_id,)).fetchone()
        if not existing:
            conn.execute("""INSERT INTO patients(id,name,bed_number,ward_id,surgery_type,is_real,admission_date,acuity_level,age,gender,chief_complaint)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                         (patient_id, visit.get("patient_name") or (visit.get("patient") or {}).get("name") or "OPD Patient",
                          "OPD", visit.get("ward_id") or "ward-1", "OPD Monitoring", 1, _now_iso(), "medium",
                          visit.get("patient_age"), visit.get("patient_gender"), visit.get("chief_complaint")))
    session_id="MON-"+datetime.now(timezone.utc).strftime("%Y%m%d")+"-"+uuid.uuid4().hex[:8].upper()
    now=_now_iso()
    with get_db() as conn:
        conn.execute("UPDATE monitoring_sessions SET status='ended', ended_at=? WHERE device_id=? AND status='active'", (now,device_id))
        conn.execute("""INSERT INTO monitoring_sessions(id,device_id,ref_no,patient_id,started_at,status,started_by)
                       VALUES(?,?,?,?,?,?,?)""", (session_id,device_id,ref_no,patient_id,now,"active",started_by))
        conn.execute("UPDATE monitoring_devices SET assigned_ref_no=?, assigned_patient_id=?, status='monitoring', updated_at=? WHERE id=?", (ref_no,patient_id,now,device_id))
    return get_monitor_session(session_id)


def get_monitor_session(session_id):
    with get_db() as conn:
        row=conn.execute("SELECT * FROM monitoring_sessions WHERE id=?", (session_id,)).fetchone()
        return dict(row) if row else None


def get_active_monitor_session(device_id):
    with get_db() as conn:
        row=conn.execute("SELECT * FROM monitoring_sessions WHERE device_id=? AND status='active' ORDER BY started_at DESC LIMIT 1", (device_id,)).fetchone()
        return dict(row) if row else None


def end_monitor_session(session_id, ended_by=None):
    now=_now_iso()
    with get_db() as conn:
        row=conn.execute("SELECT device_id FROM monitoring_sessions WHERE id=?", (session_id,)).fetchone()
        conn.execute("UPDATE monitoring_sessions SET status='ended', ended_at=?, ended_by=? WHERE id=?", (now,ended_by,session_id))
        if row:
            conn.execute("UPDATE monitoring_devices SET status='assigned', updated_at=? WHERE id=?", (now,row["device_id"]))
    return get_monitor_session(session_id)


def insert_ecg_samples(session_id, samples, sample_rate=250):
    if not samples:
        return None
    ts=_now_iso()
    with get_db() as conn:
        cur=conn.execute("INSERT INTO ecg_samples(session_id,timestamp,sample_rate,samples_json) VALUES(?,?,?,?)",
                         (session_id,ts,int(sample_rate),json.dumps(samples)))
        return cur.lastrowid


def get_ecg_samples(session_id, limit=60):
    with get_db() as conn:
        rows=conn.execute("SELECT id,timestamp,sample_rate,samples_json FROM ecg_samples WHERE session_id=? ORDER BY id DESC LIMIT ?", (session_id,limit)).fetchall()
    out=[]
    for r in reversed(rows):
        d=dict(r)
        d["samples"]=json.loads(d.pop("samples_json"))
        out.append(d)
    return out


def get_monitoring_summary(ref_no=None, session_id=None):
    with get_db() as conn:
        if session_id:
            row=conn.execute("SELECT * FROM monitoring_sessions WHERE id=?",(session_id,)).fetchone()
        else:
            row=conn.execute("SELECT * FROM monitoring_sessions WHERE ref_no=? ORDER BY started_at DESC LIMIT 1",(ref_no,)).fetchone()
        if not row: return None
        d=dict(row)
        if d.get("patient_id"):
            p=conn.execute("SELECT * FROM opd_patients WHERE id=?",(d["patient_id"],)).fetchone()
            d["patient"]=dict(p) if p else None
        return d


# ======================================================================
# Government hospital Blood Bank
# ======================================================================

def _next_number(prefix, table, column):
    with get_db() as conn:
        count = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"] + 1
    return f"{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{count:05d}"


def add_blood_unit(donation_number, component, blood_group, collection_date,
                   expiry_date, volume_ml=None, storage_location=None,
                   donor_type="voluntary"):
    unit_id = str(uuid.uuid4())
    now = _now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO blood_units
            (id, donation_number, component, blood_group, volume_ml,
             collection_date, expiry_date, status, storage_location, donor_type,
             created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (unit_id, donation_number, component, blood_group, volume_ml,
             collection_date, expiry_date, "available", storage_location,
             donor_type, now, now))
    return get_blood_unit(unit_id)


def get_blood_unit(unit_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM blood_units WHERE id=?", (unit_id,)).fetchone()
        return dict(row) if row else None


def list_blood_units(status=None, blood_group=None, component=None):
    sql = "SELECT * FROM blood_units WHERE 1=1"
    params = []
    if status:
        sql += " AND status=?"; params.append(status)
    if blood_group:
        sql += " AND blood_group=?"; params.append(blood_group)
    if component:
        sql += " AND component=?"; params.append(component)
    sql += " ORDER BY expiry_date ASC, blood_group, component"
    with get_db() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def blood_inventory_summary():
    with get_db() as conn:
        rows = conn.execute("""SELECT blood_group, component, status, COUNT(*) AS units
                               FROM blood_units GROUP BY blood_group, component, status
                               ORDER BY blood_group, component""").fetchall()
        expiring = conn.execute("""SELECT COUNT(*) AS c FROM blood_units
                                   WHERE status='available'
                                     AND date(expiry_date) <= date('now','+7 day')""").fetchone()["c"]
    return {"inventory": [dict(r) for r in rows], "expiring_7_days": expiring}


def create_blood_request(patient_id, ward_id, component, blood_group, units_requested,
                         urgency, clinical_indication, requested_by, requested_by_name,
                         admission_id=None):
    request_id = str(uuid.uuid4())
    number = _next_number("BR", "blood_requests", "request_number")
    now = _now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO blood_requests
            (id, request_number, patient_id, ward_id, admission_id, component, blood_group,
             units_requested, urgency, clinical_indication, status, requested_by,
             requested_by_name, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (request_id, number, patient_id, ward_id, admission_id, component, blood_group,
             int(units_requested), urgency, clinical_indication, "pending", requested_by,
             requested_by_name, now, now))
    return get_blood_request(request_id)


def get_blood_request(request_id):
    with get_db() as conn:
        row = conn.execute("""SELECT br.*, p.name AS patient_name, p.bed_number
                              FROM blood_requests br
                              JOIN patients p ON p.id=br.patient_id
                              WHERE br.id=?""", (request_id,)).fetchone()
        return dict(row) if row else None


def list_blood_requests(ward_id=None, patient_id=None, statuses=None):
    sql = """SELECT br.*, p.name AS patient_name, p.bed_number
             FROM blood_requests br JOIN patients p ON p.id=br.patient_id WHERE 1=1"""
    params = []
    if ward_id:
        sql += " AND br.ward_id=?"; params.append(ward_id)
    if patient_id:
        sql += " AND br.patient_id=?"; params.append(patient_id)
    if statuses:
        marks = ",".join("?" for _ in statuses)
        sql += f" AND br.status IN ({marks})"; params.extend(statuses)
    sql += " ORDER BY CASE br.urgency WHEN 'critical' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END, br.created_at DESC"
    with get_db() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def update_blood_request_status(request_id, status, user_id=None, user_name=None):
    now = _now_iso()
    with get_db() as conn:
        if status == "approved":
            conn.execute("""UPDATE blood_requests SET status=?, approved_by=?, approved_by_name=?, updated_at=?
                            WHERE id=?""", (status, user_id, user_name, now, request_id))
        else:
            conn.execute("UPDATE blood_requests SET status=?, updated_at=? WHERE id=?", (status, now, request_id))
    return get_blood_request(request_id)


def add_crossmatch(request_id, unit_id, result, patient_blood_group, performed_by, notes=None):
    cm_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute("""INSERT INTO blood_crossmatches
            (id, request_id, unit_id, patient_blood_group, result, performed_by, notes, performed_at)
            VALUES (?,?,?,?,?,?,?,?)""",
            (cm_id, request_id, unit_id, patient_blood_group, result, performed_by, notes, _now_iso()))
        if result == "compatible":
            conn.execute("UPDATE blood_units SET status='reserved', updated_at=? WHERE id=? AND status='available'",
                         (_now_iso(), unit_id))
            conn.execute("UPDATE blood_requests SET status='reserved', updated_at=? WHERE id=?",
                         (_now_iso(), request_id))
    return get_crossmatches(request_id)[-1]


def get_crossmatches(request_id):
    with get_db() as conn:
        rows = conn.execute("""SELECT cm.*, bu.donation_number, bu.component, bu.blood_group, bu.expiry_date
                               FROM blood_crossmatches cm JOIN blood_units bu ON bu.id=cm.unit_id
                               WHERE cm.request_id=? ORDER BY cm.performed_at""", (request_id,)).fetchall()
        return [dict(r) for r in rows]


def issue_blood_unit(request_id, unit_id, issued_by, received_by=None):
    issue_id = str(uuid.uuid4())
    now = _now_iso()
    with get_db() as conn:
        unit = conn.execute("SELECT status FROM blood_units WHERE id=?", (unit_id,)).fetchone()
        if not unit or unit["status"] not in ("reserved", "available"):
            raise ValueError("Blood unit is not available for issue")
        conn.execute("""INSERT INTO blood_issues
            (id, request_id, unit_id, issued_by, issued_at, received_by, received_at, status)
            VALUES (?,?,?,?,?,?,?,?)""",
            (issue_id, request_id, unit_id, issued_by, now, received_by,
             now if received_by else None, "issued"))
        conn.execute("UPDATE blood_units SET status='issued', updated_at=? WHERE id=?", (now, unit_id))
        conn.execute("UPDATE blood_requests SET status='issued', updated_at=? WHERE id=?", (now, request_id))
    return issue_id


def create_transfusion(request_id, unit_id, patient_id, started_by,
                       pre_observations=None, notes=None):
    tid = str(uuid.uuid4())
    now = _now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO transfusion_records
            (id, request_id, unit_id, patient_id, started_at, started_by,
             pre_observations, notes, status)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (tid, request_id, unit_id, patient_id, now, started_by,
             pre_observations, notes, "in_progress"))
        conn.execute("UPDATE blood_units SET status='transfused', updated_at=? WHERE id=?", (now, unit_id))
    return get_transfusion(tid)


def get_transfusion(transfusion_id):
    with get_db() as conn:
        row=conn.execute("""SELECT tr.*, bu.donation_number, bu.component, bu.blood_group
                            FROM transfusion_records tr JOIN blood_units bu ON bu.id=tr.unit_id
                            WHERE tr.id=?""",(transfusion_id,)).fetchone()
        return dict(row) if row else None


def complete_transfusion(transfusion_id, completed_by, post_observations=None,
                         reaction=None, notes=None):
    with get_db() as conn:
        conn.execute("""UPDATE transfusion_records
                       SET completed_at=?, completed_by=?, post_observations=?,
                           reaction=?, notes=COALESCE(?,notes), status='completed'
                       WHERE id=?""",
                     (_now_iso(), completed_by, post_observations, reaction, notes, transfusion_id))
        row=conn.execute("SELECT request_id FROM transfusion_records WHERE id=?",(transfusion_id,)).fetchone()
        if row:
            conn.execute("UPDATE blood_requests SET status='completed', updated_at=? WHERE id=?",
                         (_now_iso(), row["request_id"]))
    return get_transfusion(transfusion_id)


# ======================================================================
# Operating Theatre / ICU / allied services
# ======================================================================

def create_theatre_case(patient_id, ward_id, procedure_name, scheduled_date,
                        created_by, ot_room=None, priority="routine",
                        surgeon=None, anaesthetist=None):
    cid=str(uuid.uuid4())
    num=_next_number("OT","theatre_cases","case_number")
    now=_now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO theatre_cases
            (id,case_number,patient_id,ward_id,procedure_name,scheduled_date,ot_room,priority,
             status,surgeon,anaesthetist,created_by,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid,num,patient_id,ward_id,procedure_name,scheduled_date,ot_room,priority,
             "requested",surgeon,anaesthetist,created_by,now,now))
    return get_theatre_case(cid)

def get_theatre_case(case_id):
    with get_db() as conn:
        row=conn.execute("""SELECT tc.*, p.name patient_name, p.bed_number
                            FROM theatre_cases tc JOIN patients p ON p.id=tc.patient_id
                            WHERE tc.id=?""",(case_id,)).fetchone()
        return dict(row) if row else None

def list_theatre_cases(ward_id=None, date=None):
    sql="""SELECT tc.*, p.name patient_name, p.bed_number FROM theatre_cases tc
           JOIN patients p ON p.id=tc.patient_id WHERE 1=1"""
    params=[]
    if ward_id: sql+=" AND tc.ward_id=?"; params.append(ward_id)
    if date: sql+=" AND tc.scheduled_date=?"; params.append(date)
    sql+=" ORDER BY tc.scheduled_date, CASE tc.priority WHEN 'emergency' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END"
    with get_db() as conn: return [dict(r) for r in conn.execute(sql,params).fetchall()]

def update_theatre_case(case_id, status, operative_notes=None, recovery_notes=None,
                        anaesthesia_notes=None):
    now=_now_iso()
    with get_db() as conn:
        conn.execute("""UPDATE theatre_cases SET status=?,
                        operative_notes=COALESCE(?,operative_notes),
                        recovery_notes=COALESCE(?,recovery_notes),
                        anaesthesia_notes=COALESCE(?,anaesthesia_notes),
                        updated_at=? WHERE id=?""",
                     (status,operative_notes,recovery_notes,anaesthesia_notes,now,case_id))
    return get_theatre_case(case_id)

def create_icu_admission(patient_id, ward_id, bed_number, indication, acuity, admitted_by):
    iid=str(uuid.uuid4()); num=_next_number("ICU","icu_admissions","admission_number"); now=_now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO icu_admissions
            (id,admission_number,patient_id,ward_id,bed_number,indication,acuity,status,admitted_by,admitted_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (iid,num,patient_id,ward_id,bed_number,indication,acuity,"active",admitted_by,now))
    return get_icu_admission(iid)

def get_icu_admission(iid):
    with get_db() as conn:
        row=conn.execute("""SELECT ia.*,p.name patient_name,p.bed_number ward_bed
                            FROM icu_admissions ia JOIN patients p ON p.id=ia.patient_id
                            WHERE ia.id=?""",(iid,)).fetchone()
        return dict(row) if row else None

def list_icu_admissions(ward_id=None, active_only=False):
    sql="""SELECT ia.*,p.name patient_name,p.bed_number ward_bed FROM icu_admissions ia
           JOIN patients p ON p.id=ia.patient_id WHERE 1=1"""
    params=[]
    if ward_id: sql+=" AND ia.ward_id=?"; params.append(ward_id)
    if active_only: sql+=" AND ia.status='active'"
    sql+=" ORDER BY ia.admitted_at DESC"
    with get_db() as conn: return [dict(r) for r in conn.execute(sql,params).fetchall()]

def discharge_icu_admission(iid, discharged_by, notes=None):
    now=_now_iso()
    with get_db() as conn:
        conn.execute("UPDATE icu_admissions SET status='discharged', discharged_at=?, discharge_notes=? WHERE id=?",
                     (now,notes,iid))
    return get_icu_admission(iid)

def create_service_referral(patient_id, ward_id, service_type, reason, requested_by,
                            priority="routine", assigned_to=None):
    rid=str(uuid.uuid4())
    with get_db() as conn:
        conn.execute("""INSERT INTO service_referrals
            (id,patient_id,ward_id,service_type,priority,reason,status,requested_by,assigned_to,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (rid,patient_id,ward_id,service_type,priority,reason,"requested",requested_by,assigned_to,_now_iso()))
    return get_service_referral(rid)

def get_service_referral(rid):
    with get_db() as conn:
        row=conn.execute("""SELECT sr.*,p.name patient_name,p.bed_number
                            FROM service_referrals sr JOIN patients p ON p.id=sr.patient_id WHERE sr.id=?""",(rid,)).fetchone()
        return dict(row) if row else None

def list_service_referrals(ward_id=None, service_type=None):
    sql="""SELECT sr.*,p.name patient_name,p.bed_number FROM service_referrals sr
           JOIN patients p ON p.id=sr.patient_id WHERE 1=1"""
    params=[]
    if ward_id: sql+=" AND sr.ward_id=?"; params.append(ward_id)
    if service_type: sql+=" AND sr.service_type=?"; params.append(service_type)
    sql+=" ORDER BY sr.created_at DESC"
    with get_db() as conn: return [dict(r) for r in conn.execute(sql,params).fetchall()]

def update_service_referral(rid, status, assigned_to=None, notes=None):
    completed=_now_iso() if status=="completed" else None
    with get_db() as conn:
        conn.execute("""UPDATE service_referrals SET status=?,assigned_to=COALESCE(?,assigned_to),
                        notes=COALESCE(?,notes),completed_at=COALESCE(?,completed_at) WHERE id=?""",
                     (status,assigned_to,notes,completed,rid))
    return get_service_referral(rid)


def assign_monitor_device_to_patient(device_id, patient_id):
    patient=get_patient(patient_id)
    if not patient or patient.get("discharged_at"):
        raise ValueError("Patient is not currently admitted")
    if patient.get("bed_number") == "OPD":
        raise ValueError("Live monitoring is available only for ward/ICU patients")
    now=_now_iso()
    with get_db() as conn:
        existing=conn.execute("SELECT id FROM monitoring_devices WHERE id=?",(device_id,)).fetchone()
        if not existing:
            conn.execute("""INSERT INTO monitoring_devices
                (id,device_name,device_type,status,assigned_patient_id,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?)""",
                (device_id,device_id,"esp32_patient_monitor","assigned",patient_id,now,now))
        else:
            conn.execute("""UPDATE monitoring_devices SET assigned_patient_id=?,assigned_ref_no=NULL,
                            status='assigned',updated_at=? WHERE id=?""",(patient_id,now,device_id))
    return get_monitor_device(device_id)

def start_monitor_session_patient(device_id, patient_id, started_by=None):
    patient=get_patient(patient_id)
    if not patient or patient.get("discharged_at"):
        raise ValueError("Patient is not currently admitted")
    if patient.get("bed_number") == "OPD":
        raise ValueError("Live monitoring is available only for ward/ICU patients")
    session_id="MON-"+datetime.now(timezone.utc).strftime("%Y%m%d")+"-"+uuid.uuid4().hex[:8].upper()
    now=_now_iso()
    with get_db() as conn:
        conn.execute("UPDATE monitoring_sessions SET status='ended',ended_at=? WHERE device_id=? AND status='active'",(now,device_id))
        conn.execute("""INSERT INTO monitoring_sessions(id,device_id,ref_no,patient_id,started_at,status,started_by)
                        VALUES(?,?,?,?,?,?,?)""",(session_id,device_id,None,patient_id,now,"active",started_by))
        conn.execute("""UPDATE monitoring_devices SET assigned_patient_id=?,assigned_ref_no=NULL,
                        status='monitoring',updated_at=? WHERE id=?""",(patient_id,now,device_id))
    return get_monitor_session(session_id)


# ======================================================================
# Emergency Department register and triage
# ======================================================================
def create_emergency_case(patient_id, ward_id, triage_level, chief_complaint,
                          arrival_mode, assigned_area, created_by):
    cid=str(uuid.uuid4()); num=_next_number("ER","emergency_cases","case_number"); now=_now_iso()
    with get_db() as conn:
        conn.execute("""INSERT INTO emergency_cases
            (id,case_number,patient_id,ward_id,triage_level,chief_complaint,arrival_mode,
             assigned_area,status,created_by,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid,num,patient_id,ward_id,triage_level,chief_complaint,arrival_mode,
             assigned_area,"active",created_by,now,now))
    return get_emergency_case(cid)

def get_emergency_case(cid):
    with get_db() as conn:
        row=conn.execute("""SELECT ec.*,p.name patient_name,p.bed_number FROM emergency_cases ec
                            JOIN patients p ON p.id=ec.patient_id WHERE ec.id=?""",(cid,)).fetchone()
        return dict(row) if row else None

def list_emergency_cases(ward_id=None, active_only=True):
    sql="""SELECT ec.*,p.name patient_name,p.bed_number FROM emergency_cases ec
           JOIN patients p ON p.id=ec.patient_id WHERE 1=1"""
    params=[]
    if ward_id: sql+=" AND ec.ward_id=?"; params.append(ward_id)
    if active_only: sql+=" AND ec.status='active'"
    sql+=" ORDER BY CASE ec.triage_level WHEN 'red' THEN 0 WHEN 'orange' THEN 1 WHEN 'yellow' THEN 2 ELSE 3 END, ec.created_at"
    with get_db() as conn:return [dict(r) for r in conn.execute(sql,params).fetchall()]

def update_emergency_case(cid,status,notes=None):
    with get_db() as conn:
        conn.execute("""UPDATE emergency_cases SET status=?,clinical_notes=COALESCE(?,clinical_notes),
                        updated_at=? WHERE id=?""",(status,notes,_now_iso(),cid))
    return get_emergency_case(cid)


# ======================================================================
# Enterprise HIS extensions: staff, permissions, master data, discharge
# ======================================================================

def upsert_staff_profile(user_id, employee_number, position_title, department,
                         unit=None, registration=None, qualification=None,
                         phone=None, joined_date=None):
    with get_db() as conn:
        conn.execute("""
            INSERT INTO staff_profiles
              (user_id, employee_number, position_title, department, unit,
               professional_registration, qualification, phone, joined_date, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
              employee_number=excluded.employee_number,
              position_title=excluded.position_title,
              department=excluded.department,
              unit=excluded.unit,
              professional_registration=excluded.professional_registration,
              qualification=excluded.qualification,
              phone=excluded.phone,
              joined_date=excluded.joined_date
        """, (user_id, employee_number, position_title, department, unit,
              registration, qualification, phone, joined_date, _now_iso()))
        conn.execute("""UPDATE users SET employee_number=?, position_title=?,
                        department=?, professional_registration=?, qualification=?,
                        phone=? WHERE id=?""",
                     (employee_number, position_title, department, registration,
                      qualification, phone, user_id))

def get_staff_directory():
    with get_db() as conn:
        rows=conn.execute("""
          SELECT u.id,u.username,u.full_name,u.role,u.ward_id,u.specialty,
                 u.account_status,u.last_login_at,u.employee_number,
                 COALESCE(sp.position_title,u.position_title) position_title,
                 COALESCE(sp.department,u.department) department,
                 COALESCE(sp.unit,'') unit,
                 COALESCE(sp.professional_registration,u.professional_registration) professional_registration,
                 COALESCE(sp.qualification,u.qualification) qualification,
                 COALESCE(sp.phone,u.phone) phone
          FROM users u LEFT JOIN staff_profiles sp ON sp.user_id=u.id
          ORDER BY u.full_name
        """).fetchall()
        result=[]
        for row in rows:
            item=dict(row)
            pos=item.get("position_title") or item.get("role")
            division=resolve_position_division(pos, item.get("department"))
            profile=position_access_profile(pos, division)
            item["tools"]=profile["tools"]
            item["features"]=profile["features"]
            item["roles"]=get_user_roles(item["id"])
            result.append(item)
        return result

def set_account_status(user_id, status):
    with get_db() as conn:
        conn.execute("UPDATE users SET account_status=? WHERE id=?", (status,user_id))

def record_login(user_id, username, success, ip_address=None):
    with get_db() as conn:
        conn.execute("""INSERT INTO login_history
          (id,user_id,username,success,ip_address,timestamp)
          VALUES (?,?,?,?,?,?)""",
          (str(uuid.uuid4()),user_id,username,int(success),ip_address,_now_iso()))
        if success:
            conn.execute("UPDATE users SET last_login_at=? WHERE id=?", (_now_iso(),user_id))

def get_login_history(limit=100):
    with get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM login_history ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()]

def replace_role_permissions(role, permissions):
    with get_db() as conn:
        conn.execute("DELETE FROM role_permissions WHERE role=?", (role,))
        conn.executemany("INSERT OR IGNORE INTO role_permissions(role,permission) VALUES(?,?)",
                         [(role,p) for p in permissions])

def get_role_permissions(role):
    with get_db() as conn:
        return [r["permission"] for r in conn.execute(
            "SELECT permission FROM role_permissions WHERE role=? ORDER BY permission",(role,)
        ).fetchall()]

def set_user_privileges(user_id, privileges):
    with get_db() as conn:
        conn.execute("DELETE FROM clinical_privileges WHERE user_id=?", (user_id,))
        conn.executemany("""INSERT INTO clinical_privileges(user_id,privilege,granted)
                            VALUES(?,?,1)""", [(user_id,p) for p in privileges])

def get_user_privileges(user_id):
    with get_db() as conn:
        return [r["privilege"] for r in conn.execute(
            "SELECT privilege FROM clinical_privileges WHERE user_id=? AND granted=1",(user_id,)
        ).fetchall()]

def seed_his_master_data():
    medicines = [
      ("Paracetamol","Panadol","500 mg","tablet","oral","Analgesic","tablet"),
      ("Amoxicillin","Amoxil","500 mg","capsule","oral","Antibiotic","capsule"),
      ("Ceftriaxone","Rocephin","1 g","vial","IV","Antibiotic","vial"),
      ("Omeprazole","Losec","20 mg","capsule","oral","Gastrointestinal","capsule"),
      ("Metformin","Glucophage","500 mg","tablet","oral","Antidiabetic","tablet"),
      ("Atorvastatin","Lipitor","20 mg","tablet","oral","Lipid lowering","tablet"),
      ("Enoxaparin","Clexane","40 mg/0.4 mL","prefilled syringe","subcutaneous","Anticoagulant","syringe"),
      ("Salbutamol","Ventolin","2.5 mg/2.5 mL","nebule","inhaled","Bronchodilator","nebule"),
      ("Furosemide","Lasix","20 mg/2 mL","ampoule","IV","Diuretic","ampoule"),
      ("Insulin regular","Actrapid","100 IU/mL","vial","subcutaneous","Insulin","vial"),
      ("Aspirin","Disprin","75 mg","tablet","oral","Antiplatelet","tablet"),
      ("Atorvastatin","Lipitor","40 mg","tablet","oral","Lipid lowering","tablet"),
    ]
    labs = [
      ("FBC-001","Full Blood Count","Haematology","EDTA blood","4 h","WBC 4-11 x10^9/L"),
      ("LFT-001","Liver Function Test","Biochemistry","Serum","8 h","ALT 7-56 U/L"),
      ("RFT-001","Renal Function Test","Biochemistry","Serum","6 h","Creatinine 0.6-1.2 mg/dL"),
      ("HBA1C-001","HbA1c","Biochemistry","EDTA blood","24 h","< 6.5 %"),
      ("TROP-001","Troponin I","Biochemistry","Serum","2 h","< 0.04 ng/mL"),
      ("BC-001","Blood Culture","Microbiology","Blood","72 h","No growth"),
      ("URINE-001","Urinalysis","Clinical Pathology","Urine","4 h","Negative"),
      ("PT-001","PT/INR","Haematology","Citrated plasma","4 h","INR 0.8-1.2"),
      ("CRP-001","C-Reactive Protein","Biochemistry","Serum","6 h","< 5 mg/L"),
      ("COVID-001","SARS-CoV-2 PCR","Molecular/PCR","Nasopharyngeal swab","24 h","Not detected"),
    ]
    radiology = [
      ("XR-CHEST","Chest X-ray","X-ray",0,"No preparation"),
      ("CT-HEAD","CT Brain Non-Contrast","CT",0,"No preparation"),
      ("US-ABD","Ultrasound Abdomen","Ultrasound",0,"Fasting 6 hours"),
      ("CTPA","CT Pulmonary Angiogram","CT",1,"Check renal function and contrast allergy"),
      ("MRI-BRAIN","MRI Brain","MRI",0,"Screen for metal implants"),
      ("ECHO","Transthoracic Echocardiogram","Ultrasound",0,"No preparation"),
      ("ECG","12-lead ECG","Cardiology",0,"No preparation"),
    ]
    with get_db() as conn:
        for x in medicines:
            conn.execute("""INSERT OR IGNORE INTO medicines
              (id,generic_name,brand_name,strength,dosage_form,route,category,unit)
              VALUES(?,?,?,?,?,?,?,?)""",(str(uuid.uuid4()),)+x)
        for code,name,section,spec,tat,nr in labs:
            conn.execute("""INSERT OR IGNORE INTO lab_tests
              (id,test_code,test_name,section,specimen,turnaround_hours,normal_range)
              VALUES(?,?,?,?,?,?,?)""",(str(uuid.uuid4()),code,name,section,spec,tat,nr))
        for code,name,modality,contrast,prep in radiology:
            conn.execute("""INSERT OR IGNORE INTO radiology_tests
              (id,test_code,test_name,modality,contrast_required,preparation)
              VALUES(?,?,?,?,?,?)""",(str(uuid.uuid4()),code,name,modality,contrast,prep))
        specialists=[
          ("Dr. Ravi Perera","General Medicine","Medical Ward"),
          ("Dr. Nadia Wickrama","Cardiology","Cardiology Unit"),
          ("Dr. Sanjay Fonseka","Neurology","Neurology Unit"),
          ("Dr. Chamari De Silva","General Surgery","Surgical Ward"),
          ("Dr. Kasun Jayawardena","Radiology","Radiology"),
          ("Dr. Malini Jayasuriya","Haematology","Blood Bank"),
          ("Dr. Dilshan Bandara","Paediatrics","Paediatric Ward"),
          ("Dr. Nadeesha Wijesinghe","Obstetrics & Gynaecology","Maternity"),
          ("Dr. Harsha Fernando","Orthopaedics","Orthopaedic Unit"),
        ]
        for name,spec,dept in specialists:
            conn.execute("""INSERT OR IGNORE INTO specialist_directory
              (id,specialist_name,specialty,department) VALUES(?,?,?,?)""",
              (str(uuid.uuid4()),name,spec,dept))
        equipment=[
          ("BM-001","Mindray Patient Monitor","Patient Monitoring","Mindray","uMEC 10","SN-MD-001","Surgical Ward","operational"),
          ("BM-002","Dräger Ventilator","Ventilator","Dräger","Savina 300","SN-DR-002","ICU","operational"),
          ("BM-003","GE ECG Machine","ECG","GE","MAC 2000","SN-GE-003","ETU","maintenance"),
          ("BM-004","Infusion Pump","Infusion Pump","B. Braun","Infusomat","SN-BB-004","Ward 01","operational"),
          ("BM-005","Autoclave","Sterilizer","Getinge","HS33","SN-GT-005","CSSD","operational"),
        ]
        for code,name,cat,mfg,model,serial,loc,status in equipment:
            conn.execute("""INSERT OR IGNORE INTO biomedical_equipment
              (id,equipment_code,equipment_name,category,manufacturer,model,serial_number,location,status)
              VALUES(?,?,?,?,?,?,?,?,?)""",
              (str(uuid.uuid4()),code,name,cat,mfg,model,serial,loc,status))

def seed_enterprise_catalog():
    with get_db() as conn:
        # Sri Lankan administrative hierarchy used by the demo hospital.
        hierarchy = [("ministry","Ministry of Health","MOH",None),("province","Western Province","WP",None),
                     ("district","Colombo District","COL",None),("hospital","Colombo Government Teaching Hospital","CGTH",None)]
        parent=None
        for node_type,name,code,_ in hierarchy:
            row=conn.execute("SELECT id FROM organization_nodes WHERE node_type=? AND code=?",(node_type,code)).fetchone()
            if row: parent=row[0]
            else:
                nid=str(uuid.uuid4()); conn.execute("INSERT INTO organization_nodes(id,node_type,name,code,parent_id,province,district) VALUES(?,?,?,?,?,?,?)",
                    (nid,node_type,name,code,parent,"Western Province" if node_type in ("district","hospital") else None,"Colombo" if node_type=="hospital" else None)); parent=nid
        for title, division in POSITIONS:
            conn.execute("INSERT OR IGNORE INTO positions(id,title,division) VALUES(?,?,?)", (str(uuid.uuid4()), title, division))
        for dept in DEPARTMENTS:
            conn.execute("INSERT OR IGNORE INTO organization_nodes(id,node_type,name,parent_id) VALUES(?,?,?,?)", (str(uuid.uuid4()), "department", dept, parent))
        for role, perms in ROLE_PERMISSIONS.items():
            conn.executemany("INSERT OR IGNORE INTO role_permissions(role,permission) VALUES(?,?)", [(role,p) for p in perms])
        privileges = [
            ("prescribing", None, "Medication prescribing within credentialed scope"),
            ("discharge", None, "Authorize inpatient discharge"), ("ecg_interpretation", "Cardiology", "Interpret ECG"),
            ("echo", "Cardiology", "Perform/interpret echocardiography"), ("stress_testing", "Cardiology", "Supervise stress testing"),
            ("cardiac_procedures", "Cardiology", "Credentialed cardiac procedures"), ("surgery", "Surgery", "Credentialed surgical procedures"),
            ("anaesthesia", "Anaesthesiology", "Credentialed anaesthesia procedures"), ("blood_crossmatch", "Blood Bank", "Perform blood crossmatch"),
            ("blood_issue", "Blood Bank", "Issue blood components"), ("radiology_report", "Radiology", "Approve radiology reports"),
            ("lab_verify", "Pathology", "Verify laboratory results"),
        ]
        conn.executemany("INSERT OR IGNORE INTO clinical_privilege_catalog(privilege,specialty,description) VALUES(?,?,?)", privileges)

def get_enterprise_catalog():
    with get_db() as conn:
        return {
            "positions":[dict(r) for r in conn.execute("SELECT * FROM positions WHERE active=1 ORDER BY division,title")],
            "departments":[dict(r) for r in conn.execute("SELECT * FROM organization_nodes WHERE node_type='department' AND active=1 ORDER BY name")],
            "roles":[{"role":r,"permissions":get_role_permissions(r)} for r in sorted(ROLE_PERMISSIONS)],
            "clinical_privileges":[dict(r) for r in conn.execute("SELECT * FROM clinical_privilege_catalog WHERE active=1 ORDER BY specialty,privilege")],
        }

def set_user_roles(user_id, roles, primary_role=None):
    with get_db() as conn:
        conn.execute("DELETE FROM user_roles WHERE user_id=?", (user_id,))
        if roles:
            primary = primary_role or roles[0]
            conn.executemany("INSERT INTO user_roles(user_id,role,primary_role) VALUES(?,?,?)", [(user_id,r,int(r==primary)) for r in roles])

def get_user_roles(user_id):
    with get_db() as conn:
        return [r["role"] for r in conn.execute("SELECT role FROM user_roles WHERE user_id=? ORDER BY primary_role DESC, role", (user_id,)).fetchall()]

def set_user_permission_override(user_id, permission, granted):
    with get_db() as conn:
        conn.execute("INSERT INTO user_permission_overrides(user_id,permission,granted) VALUES(?,?,?) ON CONFLICT(user_id,permission) DO UPDATE SET granted=excluded.granted", (user_id,permission,int(granted)))

def get_user_permission_overrides(user_id):
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT permission,granted FROM user_permission_overrides WHERE user_id=?", (user_id,)).fetchall()]

def get_his_masters():
    with get_db() as conn:
        return {
          "medicines":[dict(r) for r in conn.execute("SELECT * FROM medicines WHERE active=1 ORDER BY generic_name")],
          "lab_tests":[dict(r) for r in conn.execute("SELECT * FROM lab_tests WHERE active=1 ORDER BY section,test_name")],
          "radiology_tests":[dict(r) for r in conn.execute("SELECT * FROM radiology_tests WHERE active=1 ORDER BY modality,test_name")],
          "specialists":[dict(r) for r in conn.execute("SELECT * FROM specialist_directory WHERE active=1 ORDER BY specialty,specialist_name")],
          "biomedical_equipment":[dict(r) for r in conn.execute("SELECT * FROM biomedical_equipment ORDER BY equipment_name")],
        }

def add_treatment(patient_id, treatment_type, description, performed_by, outcome=None, notes=None, treatment_date=None):
    with get_db() as conn:
        tid=str(uuid.uuid4())
        conn.execute("""INSERT INTO treatment_records
          (id,patient_id,treatment_date,treatment_type,description,performed_by,outcome,notes)
          VALUES(?,?,?,?,?,?,?,?)""",
          (tid,patient_id,treatment_date or _now_iso(),treatment_type,description,performed_by,outcome,notes))
        return tid

def get_treatments(patient_id):
    with get_db() as conn:
        return [dict(r) for r in conn.execute(
          "SELECT * FROM treatment_records WHERE patient_id=? ORDER BY treatment_date DESC",(patient_id,)
        ).fetchall()]

def save_discharge_summary(patient_id, data):
    with get_db() as conn:
        conn.execute("""INSERT INTO discharge_summaries
          (id,patient_id,discharge_diagnosis,hospital_course,treatments_given,procedures_done,
           investigations,medications_on_discharge,condition_on_discharge,follow_up,warnings,
           disposition,prepared_by,prepared_at,follow_up_date,follow_up_time,follow_up_clinic)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(patient_id) DO UPDATE SET
           discharge_diagnosis=excluded.discharge_diagnosis,hospital_course=excluded.hospital_course,
           treatments_given=excluded.treatments_given,procedures_done=excluded.procedures_done,
           investigations=excluded.investigations,medications_on_discharge=excluded.medications_on_discharge,
           condition_on_discharge=excluded.condition_on_discharge,follow_up=excluded.follow_up,
           warnings=excluded.warnings,disposition=excluded.disposition,prepared_by=excluded.prepared_by,
           prepared_at=excluded.prepared_at,follow_up_date=excluded.follow_up_date,
           follow_up_time=excluded.follow_up_time,follow_up_clinic=excluded.follow_up_clinic""",
          (str(uuid.uuid4()),patient_id,data.get("discharge_diagnosis"),data.get("hospital_course"),
           data.get("treatments_given"),data.get("procedures_done"),data.get("investigations"),
           data.get("medications_on_discharge"),data.get("condition_on_discharge"),data.get("follow_up"),
           data.get("warnings"),data.get("disposition"),data.get("prepared_by"),data.get("prepared_at") or _now_iso(),
           data.get("follow_up_date"),data.get("follow_up_time"),data.get("follow_up_clinic")))

def get_discharge_summary(patient_id):
    with get_db() as conn:
        row=conn.execute("SELECT * FROM discharge_summaries WHERE patient_id=?",(patient_id,)).fetchone()
        return dict(row) if row else None


def create_biomedical_call(equipment_code, issue_type, description, reported_by, priority="routine"):
    with get_db() as conn:
        cid=str(uuid.uuid4())
        row=conn.execute("SELECT id FROM biomedical_equipment WHERE equipment_code=?",(equipment_code,)).fetchone()
        conn.execute("""INSERT INTO biomedical_service_calls
          (id,equipment_id,equipment_code,issue_type,description,priority,reported_by,created_at)
          VALUES(?,?,?,?,?,?,?,?)""",
          (cid,row["id"] if row else None,equipment_code,issue_type,description,priority,reported_by,_now_iso()))
        return cid

def list_biomedical_calls(status=None):
    with get_db() as conn:
        if status:
            rows=conn.execute("SELECT * FROM biomedical_service_calls WHERE status=? ORDER BY created_at DESC",(status,)).fetchall()
        else:
            rows=conn.execute("SELECT * FROM biomedical_service_calls ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]
