# Development

Run, analyse and test the project on your own computer.

## Run it locally (Windows, Git Bash)

You need Python 3.11.9, Node 22 and a Postgres database. Use two terminals.

Backend, at http://localhost:8000 (API docs at http://localhost:8000/docs):

```bash
cd backend
py -3.11 -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt -r requirements-dev.txt
python scripts/get_search_model.py   # 67 MB; without it the search only compares words
cp .env.example .env        # then put your own Postgres URL in .env, the two reviewer values, and a Groq key if you have one
alembic upgrade head
python scripts/seed_demo_customers.py
python -m uvicorn app.main:app --port 8000
```

Chat page, at http://localhost:3000:

```bash
cd frontend
npm ci
npm run dev
```

The page expects the backend at `http://localhost:8000`. To use another address,
copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_API_URL`.

If the database connection times out, your network may be blocking port 5432.
Try another network.

## Run the analysis

Put `application_train.csv`, `bureau.csv` and `previous_application.csv` in
`data/raw/home_credit/`, then from the project root:

```bash
py -3.11 -m venv .venv-analysis
source .venv-analysis/Scripts/activate
python -m pip install -r analysis/requirements.txt
python analysis/make_split.py    # 70/15/15 split, before any analysis
python analysis/load_data.py     # builds data/home_credit.duckdb
jupyter lab analysis
```

The notebooks use the train split only and show grouped results only.

## Tests

```bash
cd backend && ruff check . && pytest -v
cd frontend && npm run lint && npm run build
```

Backend tests marked `db` need a Postgres database **on this computer** and are skipped
otherwise. They leave rows behind, because the audit log refuses deletes, so they never run
against a remote database. For example, with Docker:

```bash
docker run -d --name nirnay-test-db -e POSTGRES_PASSWORD=test -e POSTGRES_DB=nirnay_test -p 127.0.0.1:5440:5432 postgres:16
export DATABASE_URL=postgresql://postgres:test@localhost:5440/nirnay_test
cd backend && alembic upgrade head && pytest -v
```

In CI they run against a temporary Postgres, and a skipped test fails the build.
