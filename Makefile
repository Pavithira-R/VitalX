.PHONY: migrate seed run test simulate health
migrate:
	cd server && python migrate.py
seed:
	cd server && python seed_all.py
run:
	cd server && python -m uvicorn main:app --host 0.0.0.0 --port 8000
simulate:
	cd server && python simulate.py --duration 5 --interval 3
test:
	python tests/final_acceptance.py
health:
	python tests/final_acceptance.py --health-only
