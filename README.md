# VitalX – Hospital Information System for Sri Lankan Government Hospitals

> **Demonstration only.** All patients, staff and records are synthetic. VitalX is not certified or clinically validated software and must not be used for patient care.

---

## 1. What VitalX Is

VitalX is a web-based hospital information system for Sri Lankan government hospitals. It brings patient registration, wards and beds, live vital-sign monitoring, clinical records, diagnostics, pharmacy, theatre, ICU, emergency and hospital administration into one application.

Patient care is shown as free, as in Sri Lankan government hospitals. VitalX has no patient billing, cashier, insurance or payment steps.

---

## 2. Features

| Area | Features |
| :--- | :--- |
| **Patients** | Registration, MRN and BHT numbers, admission, transfer and discharge history, master patient index with duplicate review |
| **Wards and beds** | Ward views, bed board, nurse task lists, handover |
| **Monitoring** | Live vital signs over WebSocket, NEWS2 early-warning score, risk and trend estimates, alerts |
| **Clinical records** | Clinical notes, treatment records, wound care, fluid balance, medication administration record (MAR), referrals |
| **Diagnostics** | Laboratory and radiology orders and reports |
| **Pharmacy** | Medicine master, ward stock with batch and expiry, prescriptions and dispensing |
| **Departments** | OPD, emergency, operating theatre, ICU, maternity, blood bank, ambulance transfers, sterilisation, allied services |
| **Discharge** | Structured discharge summary, printable summary, patient discharge guide |
| **Administration** | Command centre, staff, roles and permissions, biomedical equipment, compliance, reports, audit history |
| **Integration** | FHIR R4 resource views, HL7 v2 message parsing, DICOM study metadata and device heartbeat endpoints |
| **Hardware** | ESP32 bedside device firmware |

Each staff member signs in with their own account, and each role sees its own workspace.

---

## 3. Tech Stack

- **Backend:** Python 3.12, FastAPI, WebSocket
- **Frontend:** HTML, CSS and JavaScript (no build step)
- **Database:** SQLite
- **Decision support:** NEWS2 scoring, scikit-learn risk models
- **Discharge guide drafts:** Gemini, through the `google-genai` SDK
- **Fonts:** Noto Sans Sinhala and Noto Sans Tamil, bundled for printing

---

## 4. Installation & Setup

**Requirements:** Python 3.12 (tested on Windows 11 with Python 3.12.10).

1. **Clone the repository:**
   ```bash
   git clone https://github.com/Pavithira-R/VitalX.git
   cd VitalX
   ```

2. **Create a virtual environment and install dependencies** (Windows PowerShell):
   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r server\requirements.txt
   copy .env.example .env
   ```
   On macOS or Linux, use `.venv/bin/python` and `cp`.

3. **Create and fill the database, then start the server:**
   ```powershell
   cd server
   ..\.venv\Scripts\python migrate.py
   ..\.venv\Scripts\python seed_all.py
   ..\.venv\Scripts\python -m uvicorn main:app --port 8000
   ```

4. **Open** http://localhost:8000 and sign in.

### Configuration

Settings are read from `.env`:

| Name | Description |
| :--- | :--- |
| `VITALX_SECRET_KEY` | Secret for signing logins. Use a long random value. |
| `VITALX_DB_PATH` | SQLite database file |
| `VITALX_CORS_ORIGINS` | Allowed browser origins |
| `GEMINI_API_KEY` | For discharge guide drafts. Without it, staff write guides by hand. |
| `GEMINI_MODEL` | Optional. Gemini models to try in order, separated by commas. |

Never commit `.env`. It is listed in `.gitignore`.

---

## 5. Demo Accounts

Shared demonstration passwords. Change them before any real use.

| Username | Password | Role |
| :--- | :--- | :--- |
| `doctor1` | `doctor123` | Medical Officer |
| `nurse1` | `nurse123` | Nursing Officer |
| `admin1` | `admin123` | Hospital administration |
| `pharm1` | `pharm123` | Pharmacist |
| `reception1` | `recept123` | Reception and registration |
| `icu1` | `icu123` | ICU nurse |
| `ot1` | `ot123` | Operating theatre |
| `bloodbank1` | `blood123` | Blood bank |

More role accounts are listed in `server/demo_accounts.py`.

---

## 6. Simulator & Tests

**Live vital-signs simulator.** Run it in a second terminal while the server is running:

```powershell
cd server
..\.venv\Scripts\python simulate.py --duration 5 --interval 3
```

It writes synthetic readings for the admitted patients. Use `--patients 10` for a short test.

**Automated tests:**

```powershell
cd server
..\.venv\Scripts\python -m pytest tests
```

---

## 7. Project Structure

```text
VitalX/
│
├── README.md                     # This file
├── .env.example                  # Settings template (copy to .env)
├── DISCHARGE_GUIDE.md            # Patient discharge guide
│
├── frontend/                     # Web pages, no build step
│   ├── *.html                    # One page per area (ward, patient, OPD, ICU, ...)
│   ├── patient-guide.html        # A4 print page for the discharge guide
│   ├── js/                       # Page scripts
│   │   ├── discharge-guide.js    # Discharge guide review screen
│   │   └── patient-guide.js      # Print page and Sinhala/Tamil labels
│   ├── css/style.css             # Styles
│   └── fonts/                    # Noto Sans Sinhala and Tamil (OFL)
│
├── server/                       # FastAPI application
│   ├── main.py                   # App entry point and API routes
│   ├── database.py               # SQLite access
│   ├── config.py                 # Loads settings from .env
│   ├── demo_accounts.py          # Demo wards and accounts
│   ├── discharge_guide.py        # Discharge guide drafting, approval and printing
│   ├── appointments.py           # Follow-up date and time checks
│   ├── news2.py                  # NEWS2 early-warning score
│   ├── simulate.py               # Live vital-signs simulator
│   ├── migrate.py, seed_all.py   # Database setup and demo data
│   └── tests/                    # Automated tests
│
├── ml/                           # Risk model training and evaluation
├── hardware/                     # ESP32 bedside device firmware
└── deployment/                   # Dockerfile and docker-compose
```

### Other documentation

- [Patient discharge guide](DISCHARGE_GUIDE.md)
- [Installation](INSTALLATION.md) and [deployment](DEPLOYMENT.md)
- [User guide](USER_GUIDE.md) and [admin guide](ADMIN_GUIDE.md)
- [Security](SECURITY.md) and [interoperability](INTEROPERABILITY.md)
