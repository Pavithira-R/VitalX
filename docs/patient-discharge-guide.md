# Patient discharge guide

A one-page guide in Sinhala, Tamil or English for patients going home. It is an added feature in the existing VitalX hospital system.

**Demonstration only.** All patients are synthetic. Do not use it for patient care.

## Flow

```mermaid
flowchart LR
    A[Saved discharge record] -->|follow-up and warning text only| B[FastAPI]
    B --> C[Gemini: plain-language draft]
    C --> D[Schema validation]
    D --> E[Gemini: separate translation back to English]
    E --> F[Staff compare, edit, approve]
    A -->|clinic, date, time, medicines| F
    F --> G[(Approved guide in SQLite)]
    G --> H[A4 print page]
```

## Rules the server enforces

- Only approved guides can be printed.
- If the discharge record changes, the guide must be approved again.
- Clinic, date, time and medicines print from the saved record. Those fields are not sent to Gemini.
- Missing appointment details must be confirmed by staff. The page then says "Ask the ward staff before you leave".
- Doctors can open any patient's guide. Nurses can open guides for their own ward.
- If Gemini is unavailable, staff can write the guide by hand.

Do not type patient names or ID numbers into the follow-up or warning text, because that text is sent to Gemini.

## API

All routes need a doctor or nurse login.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/patients/{id}/guide` | Source record, missing details and approved guides |
| POST | `/api/patients/{id}/guide/draft` | Create a draft |
| POST | `/api/patients/{id}/guide/approve` | Approve a draft or a manual guide |
| GET | `/api/patients/{id}/guide/print?language=si` | Data for the print page |

## Settings

Set these in `.env`:

| Name | Meaning |
|---|---|
| `GEMINI_API_KEY` | Needed for drafts. Manual guides work without it. |
| `GEMINI_MODEL` | Optional. Comma-separated models, tried in order. |

## Run and test

Python 3.12, Windows PowerShell, from the project folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r server\requirements.txt
copy .env.example .env
cd server
..\.venv\Scripts\python migrate.py
..\.venv\Scripts\python seed_all.py
..\.venv\Scripts\python -m pytest tests
..\.venv\Scripts\python -m uvicorn main:app --port 8000
```

Sign in at http://localhost:8000 as `doctor1` / `doctor123`, open http://localhost:8000/patient.html?id=VX-DEMO-DISCHARGE-001 and choose **ADT History**.

## Known limits

- Fluent readers must check the fixed Sinhala and Tamil headings and every draft.
- Medicines print as staff typed them, usually in English, to avoid a mistranslated dose.
- The wider demo has open endpoints and shared demo passwords. Do not use it with real data.
