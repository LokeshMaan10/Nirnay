# Nirnay

Nirnay ("decision" in Hindi) is an AI servicing agent for a fictional card company.
It is meant to complete low-risk card requests itself, send risky ones to a human
reviewer with an ML risk score and its reasons, and record every decision.

**Status: work in progress.** Nothing is decided or acted on yet.

**Live demo:** not deployed yet.

## What exists now

- **Backend** (`backend/`): a FastAPI service with `GET /health`, `GET /customers`
  and `POST /chat`. It saves each message to Postgres and returns a fixed reply.
- **Chat page** (`frontend/`): a Next.js page where you pick a placeholder
  customer and send messages.
- **Data analysis** (`analysis/`): what is linked to loan default in the Home
  Credit data, in two notebooks: [SQL queries](analysis/01_sql.ipynb) and
  [EDA with two hypothesis tests](analysis/02_eda.ipynb).
- **Intent model** (`intent/`, `models/`): sorts a message into fee refund, card
  replacement, limit increase or other. It is not connected to the chat yet.
- **Deployment files**: `render.yaml`, a CI workflow, and the steps in
  [docs/DEPLOY.md](docs/DEPLOY.md).

## Run it locally (Windows, Git Bash)

You need Python 3.11.9, Node 22 and a Postgres database. Use two terminals.

Backend, at http://localhost:8000 (API docs at http://localhost:8000/docs):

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

## Intent model

TF-IDF word features with logistic regression. An action predicted with confidence
below 0.70 should lead to a question instead of an action. The threshold was chosen
on validation data only.

| Test set | Messages | Macro-F1 | 95% range |
|---|---|---|---|
| **Written by people (headline)** | 81 | **0.80** | 0.69 to 0.89 |
| Same set, simple keyword rule | 81 | 0.68 | 0.55 to 0.79 |
| Written by AI tools | 69 | 0.73 | 0.61 to 0.82 |
| Public test data | 8,150 | 0.75 | 0.71 to 0.78 |

**Limits.** The set written by people is small, so the range is wide and overlaps with
the keyword rule's. It was not blind: it was read and partly relabelled before any
model existed, and its writers had seen a few example messages. With the threshold,
30 of the 33 accepted action predictions on that set were correct.

**Version 2 is an experiment and is not in use.** Adding 159 training messages written by
AI raised macro-F1 on another AI-written set (0.61 to 0.79), but by only 0.006 on the 81
messages written by people, so version 1 stays.

The scripts run in this order, in the analysis environment: `intent/prepare_data.py`,
`intent/train.py`, `intent/evaluate.py`. Our own training and test sentences are not
published yet, so the scripts can't be run from this repository alone.

## Tests

```bash
cd backend && ruff check . && pytest -v
cd frontend && npm run lint && npm run build
```

Backend tests marked `db` need `DATABASE_URL` and are skipped without it. In CI
they run against a temporary Postgres, and a skipped test fails the build.

## Data

**Intent model.** [Banking77](https://huggingface.co/datasets/PolyAI/banking77) and
[CLINC150](https://huggingface.co/datasets/clinc/clinc_oos) (config `plus`), plus 80
training sentences of our own: 50 supplied by the project owner and 30 limit-increase
requests written by AI.

**Risk model** (not built yet). It will use data from Kaggle's
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk)
competition. The copy used here was downloaded from an unofficial Hugging Face
mirror, `Rohanerk/home-credit-default-risk`. No dataset is included in this
repository.
