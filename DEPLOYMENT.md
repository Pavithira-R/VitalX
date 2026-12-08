# DEPLOYMENT

## Development/demo

1. Create a Python 3.12 environment.
2. Install `server/requirements.txt`.
3. Set `VITALX_ENV=development` and a development `VITALX_SECRET_KEY`.
4. Run `python server/migrate.py`.
5. Run `python server/seed_all.py`.
6. Run `python -m uvicorn main:app --host 0.0.0.0 --port 8000` from `server/`.

## Production baseline

- Use a strong secret from a secrets manager as `VITALX_SECRET_KEY`.
- Set `VITALX_ENV=production`.
- Use an organization-approved database and backup strategy; SQLite is supplied for demonstration/development.
- Restrict CORS to approved origins.
- Put the service behind TLS and an approved reverse proxy/load balancer.
- Apply OS/container hardening, monitoring, log retention and access controls.
- Do not deploy the included development credentials.
- Review and approve clinical workflows, terminology, retention and interoperability mappings before real clinical use.

## Docker

Copy `.env.example` to `.env`, set a strong secret, then run:

```bash
docker compose -f deployment/docker-compose.yml up --build -d
```

The compose example persists the SQLite file in a named volume at `/data`.
