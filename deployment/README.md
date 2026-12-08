# VitalX deployment

VitalX is a synthetic Sri Lankan government/public-hospital HIS demonstration build.
It is not represented as a Ministry of Health-certified product.

## Local development

```bash
cd server
python -m pip install -r requirements.txt
python migrate.py
python seed_all.py
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`.

## Simulator

```bash
cd server
python simulate.py --duration 5 --interval 3
```

The simulator discovers every active synthetic inpatient by default and writes observations through the application processing/database path. `--patients N` limits a development run.

## Docker

Create `.env` from `.env.example`, replace `VITALX_SECRET_KEY`, then:

```bash
docker compose -f deployment/docker-compose.yml up --build -d
```

For a production environment, use the organization's approved database, secrets manager, TLS termination, backups, logging, monitoring and network controls.
