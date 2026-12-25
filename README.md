# Nirnay

Nirnay ("decision" in Hindi) is an AI servicing agent for a fictional card company.
It is meant to complete low-risk card requests itself, send risky ones to a human
reviewer with an ML risk score and its reasons, and record every decision.

**Status: work in progress.** Only the backend foundation exists so far: an API
that stores chat messages. Nothing is decided or acted on yet.

## Run the backend locally (Windows, Git Bash)

```bash
cd backend
py -3.11 -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env        # then put your own Postgres URL in .env
alembic upgrade head
python scripts/seed_placeholder_customers.py
python -m uvicorn app.main:app --port 8000
```

API docs are then at http://localhost:8000/docs.

## Tests

```bash
cd backend
pytest -v
```

Tests marked `db` need `DATABASE_URL` and are skipped without it.
