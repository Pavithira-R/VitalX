# INSTALLATION

## Requirements

Python 3.12+ and Node.js for optional frontend syntax checks.

## Install

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r server/requirements.txt
```

## Initialize

```bash
python server/migrate.py
python server/seed_all.py
```

The seed is intended for a development/demo environment. It creates synthetic users, wards, beds, patients and clinical records.

## Run

```bash
cd server
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```
