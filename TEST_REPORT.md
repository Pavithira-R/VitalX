# TEST REPORT

## Executed in the build environment

- Python syntax compilation of all server modules: passed.
- Node.js syntax check of all frontend JavaScript modules: passed.
- SQLite `PRAGMA integrity_check`: passed after rebuilding a stale/corrupt vitals primary-key index found in the supplied demo database.
- Database migration of added vital fields: passed.
- Synthetic dataset expansion to 560 patients: passed.
- Bed occupancy reconciliation checks: passed for the packaged database.
- Vital insertion round-trip for HR/SpO2/RR/temperature/SBP/DBP/pain/GCS/glucose/urine output/oxygen: passed.
- Simulator short run: passed through the application database path; 12 observations were written for a 3-patient test run. The environment lacked the optional `python-jose` dependency, so the simulator used its explicit database-writer fallback rather than the FastAPI scoring import.
- Bed transition integration test: passed — admit -> occupied, transfer -> old bed cleaning/new bed occupied, discharge -> cleaning, clean -> available; test records were removed afterward.

## Not executed in this sandbox

A full FastAPI/HTTP integration suite and browser print-preview/PDF rendering require the project's Python dependencies and a browser runtime. The sandbox could not download missing dependencies because outbound package installation was unavailable. These limitations are recorded rather than claimed as passing tests.
