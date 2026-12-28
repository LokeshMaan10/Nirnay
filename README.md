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
- **Risk model** (`risk/`, `models/`): estimates the risk of default and gives its reasons
  in plain words, to support a human reviewer. It is not connected to anything yet.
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

More detail: [model card](docs/model-cards/intent.md).

## Risk model

A LightGBM model estimates how likely a customer is to default on a loan, as a **proxy** for
the risk of a higher credit limit. A human reviewer sees the score with its reasons and makes
the decision. **Version 2 is the live choice**; version 1 came first. Version 1 on 45,927 test
customers, scored once:

| Model | ROC-AUC (95% range) | PR-AUC (95% range) |
|---|---|---|
| Guessing | 0.500 | 0.081 |
| Logistic regression | 0.745 (0.737 to 0.753) | 0.229 (0.217 to 0.242) |
| LightGBM (version 1) | 0.753 (0.745 to 0.761) | 0.240 (0.228 to 0.253) |

- **A small, reliable lead.** LightGBM beats logistic regression by 0.008 ROC-AUC (0.006 to 0.010).
- **Combining models did not help.** Of nine ways tried on validation, including voting,
  averaging and stacking, none clearly beat LightGBM alone.
- **The probabilities can be read as probabilities.** Over 10 equal groups they are at most
  0.61 percentage points from the real default rate.
- **Risk bands.** Real default rates: Low 3.0%, Medium 8.0%, High 21.0%.
- **It is not neutral between groups.** Gender and age are not features. Still, among people who
  did not default, 37.1% of those in their twenties were put in High, against 6.3% of those
  aged 60 or more, and 21.6% of men against 15.1% of women.

**Version 2 shrinks those gaps** by weighting the training rows so that every age and
gender group has the same default rate. Age and gender are never used to score anyone. On
45,000 new test people, compared with the same model without weights:

| | Without weights | Version 2 |
|---|---|---|
| Age gap (points) | 31.8 | 17.7 |
| Gender gap (points) | 5.6 | 2.0 |
| ROC-AUC | 0.747 | 0.741 |
| Defaults caught in High | 50.8% | 49.3% |

*Gap: largest minus smallest share, across groups, of people who did not default but were put
in High.* The gaps are smaller, not gone, and there is a price. Version 2 no longer beats plain
logistic regression (0.741), and it overstates the risk of people aged 60 or more by about 2
points and understates that of men by 1.6. The project owner accepted this small loss for the smaller gaps.

See the notebooks for [version 1](risk/01_results.ipynb) and [version 2](risk/02_version_2.ipynb),
and the [model card](docs/model-cards/risk.md) for limits.

To run it, after the analysis steps above and in the same environment:

```bash
python risk/features.py                          # one row of features per person
python risk/tune.py L                            # then G and C: 3-fold cross-validation
python risk/stack.py live                        # then noexternal, plus and steps
python risk/choose.py                            # checks, risk bands, saves the model
python risk/ensembles.py                         # nine ways of combining models
python risk/evaluate.py                          # final test; refuses to run twice
python risk/rebalance.py                         # version 2: new test people and weights
python risk/train_v2.py                          # version 2: trains, checks, saves
python risk/evaluate_v2.py                       # version 2: final test; refuses to run twice
python risk/explain.py                           # reasons for one made-up customer (version 2)
python risk/test_explain.py                      # tests for the reasons
```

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

**Risk model.** Anonymised data from Kaggle's
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk)
competition. The copy used here was downloaded from an unofficial Hugging Face
mirror, `Rohanerk/home-credit-default-risk`. No dataset is included in this
repository.
