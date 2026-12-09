# DISCHARGE GUIDE

The patient discharge guide is a one-page A4 sheet for patients going home, in Sinhala, Tamil or English. It shows where and when the follow-up visit is, what to do next, and which signs mean the patient must return to hospital at once.

Gemini drafts the next steps and warning signs from the saved discharge summary. Doctors and nurses check, edit and approve the draft. Only approved guides can be printed.

All patients are synthetic. Do not use the guide for patient care.

## Workflow

1. Save the discharge summary with the follow-up clinic, date and time.
2. Open the patient's **ADT History** tab and go to **Patient discharge guide**.
3. Choose the language. VitalX suggests the patient's recorded language when it can.
4. Choose **Generate patient guide**, or **Write manually** if Gemini is not available.
5. Compare the draft with the saved record and the English translation of the draft. Edit if needed.
6. Tick the check box and choose **Approve guide**.
7. Choose **Open print page** and print on A4.

Demo: sign in as `doctor1` and open `patient.html?id=VX-DEMO-DISCHARGE-001`.

## Safety rules

- Only approved guides can be printed.
- If the discharge summary changes, the guide must be approved again.
- Clinic, date, time and medicines print from the saved record. They are never sent to Gemini.
- Only the follow-up and warning text is sent to Gemini, with storage turned off. Patient names and ID numbers are not sent.
- A second Gemini request translates the draft back to English without seeing the record, so staff can check a language they do not read.
- Numbers that differ between the draft and the record are flagged.
- Missing appointment details must be confirmed by staff. The page then says "Ask the ward staff before you leave".
- Each Gemini model is tried once, then the next one. If none answers, staff write the guide manually.

Do not type patient names or ID numbers into the follow-up or warning text.

## Access

- Doctors can open any patient's guide.
- Nurses can open guides for patients in their own ward.
- No guide is made when the discharge outcome is death.

## Configuration

Set in `.env`:

- `GEMINI_API_KEY`: needed for drafts. Manual guides work without it.
- `GEMINI_MODEL`: optional. Comma-separated Gemini models, tried in order.

## API

All routes need a doctor or nurse login.

- `GET /api/patients/{id}/guide`: source record, missing details and approved guides.
- `POST /api/patients/{id}/guide/draft`: create a draft.
- `POST /api/patients/{id}/guide/approve`: approve a draft or a manual guide.
- `GET /api/patients/{id}/guide/print?language=si`: data for the print page.

## Files

- `server/discharge_guide.py`: drafting, approval and print rules.
- `server/appointments.py`: follow-up date and time checks.
- `frontend/js/discharge-guide.js`: review screen.
- `frontend/patient-guide.html`, `frontend/js/patient-guide.js`: A4 print page.
- `frontend/fonts/`: Noto Sans Sinhala and Tamil (SIL Open Font License).
- `server/tests/test_discharge_guide.py`: tests. They do not call Gemini.

## Language review

Native speakers read printed sample guides. The Tamil was found correct and natural. The Sinhala was found correct but more formal than everyday speech.

## Limitations

- Sinhala drafts should use plainer, everyday words.
- The fixed Sinhala and Tamil headings need a wider language review.
- Medicines print as staff typed them, usually in English, to avoid a mistranslated dose.
