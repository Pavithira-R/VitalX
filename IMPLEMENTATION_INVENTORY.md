# VitalX Implementation Inventory

Generated from repository inspection before modification.

## Existing repository
- Backend: FastAPI/Python, SQLite
- Frontend: static HTML/CSS/JavaScript served by FastAPI
- ML: scikit-learn/joblib pipeline plus heuristic fallback
- Hardware: ESP32/PlatformIO boundary
- HTML pages inspected: 28
- Python modules inspected: 17
- Existing SQLite tables at inspection: 73
- Existing API route handlers at inspection: 208
- Existing seed modules: `seed_demo_data.py`, `seed_full_demo_data.py`, `expand_master_data.py`, `expand_sri_lankan_demo.py`

## Already substantially implemented
Authentication/RBAC, ward/bed ADT, patient detail, vitals/NEWS2, alerts, simulation, medications/MAR, lab/radiology orders, referrals, OPD, ETU, ICU, OT, maternity, blood bank, biomedical, infection/quality reporting, enterprise catalog, audit log, discharge summary and dedicated discharge-print route.

## Incomplete or missing before this build
- No standards-compliant FHIR API boundary.
- No HL7 v2 parser/ACK queue.
- No DICOM study metadata/PACS adapter table.
- No durable MPI identifier/history/merge-review model.
- No durable encounter/admission abstraction separate from legacy patient row.
- No discharge clearance/finalization state machine.
- No device registry independent of legacy monitoring tables.
- JWT secret was source-code default rather than environment-backed.
- No one-command migration/seed entry point.
- Simulator was limited to six demo patients and had no CLI controls.
- No machine-readable completion audit.

## Added in this build
- `server/completion.py`
- `server/migrate.py`
- `server/seed_all.py`
- `server/migrations/001_completion.sql`
- `server/FEATURE_AUDIT.json`
- `server/test_credentials.txt` (development credentials only)
- `server/tests/test_completion.py`
- environment-backed JWT secret
- expanded role vocabulary
- MPI duplicate review/identity history
- FHIR R4-compatible Patient/Observation/Encounter and additional resource projections
- HL7 v2 parse/ACK/integration queue
- DICOM/PACS metadata boundary
- device registration/heartbeat boundary
- discharge workflow request/clearance/finalization API
- system health endpoint
- configurable all-admitted-patient simulator CLI
