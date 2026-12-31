# Nirnay

[![CI](https://github.com/LokeshMaan10/Nirnay/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LokeshMaan10/Nirnay/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-blue)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![Next.js](https://img.shields.io/badge/frontend-Next.js-black)

**An AI agent for card customers that acts on simple requests, sends risky ones to a person, and can explain every decision.**

[Live demo](https://nirnay-umber.vercel.app) · [Evaluation report](docs/evaluation-report.md) · [Design document](docs/design.md) · [Run it locally](#quick-start)

![A customer gets a fee of 1,200 rupees refunded after entering a code](docs/images/chat.png)

Nirnay ("decision" in Hindi) handles three requests: a **fee refund**, a **new card** and a **higher credit limit**. Most chatbots can
answer but should not act, because nobody can say why they decided something. In Nirnay **models read, rules decide, and people judge**: an AI
model never approves or declines anything.

It is a demo. The bank, the customers and the money are invented. The free server sleeps, so the first visit can take about a minute.

## Results

Final version, with the language model (Groq) and LangGraph switched on:

| What | **Final** | Earlier or simpler version | Tested on |
|---|---|---|---|
| Wrong approvals | **0 of 142** | 2 of 142 (first version), 3 of 142 (second) | 200 cases, practice¹ |
| Finished without a person | **69 of 200** | 21 of 200 (first version), 70 of 200 (second) | 200 cases, practice¹ |
| Right request found | **40 of 40** | 32 of 40 without the language model | New messages by one person |
| Attacks recognised | **16 of 19** | 6 of 19 with word rules only | New attacks |
| Risk model, ROC-AUC | **0.741** | 0.747 without fairness weights, but a much larger age gap (31.8 instead of 17.7 points) | 45,000 new people |

¹ **Practice is not a test.** The final version was improved with these cases; the earlier numbers come from when the cases were new. In the last test on new
cases, the second version made 3 wrong approvals in 142. Their cause is fixed, but the final version still needs a test on new cases.

**Off on the live site at the moment:** LangGraph, because it needs more memory than our limit on the free server allows (the results are the same without it), and
Groq. Reading messages passed its test and has its own switch; it starts when the key is added on the server. Writing answers about the rules stays off, because it
missed a pass mark in a first trial (38 of 41 answers fully supported, 95% needed). Without both parts the first two rows are 0 of 142 and 67 of 200.

All numbers, how they were measured and what is still unknown: [evaluation report](docs/evaluation-report.md).

## How it works

```mermaid
flowchart LR
    A[Message] --> B[Read it:<br/>intent model, word rules,<br/>language model]
    B --> C[Decide:<br/>bank policy and<br/>attack check]
    C --> D[Small: do it<br/>after a yes]
    C --> E[Medium: do it<br/>after a code]
    C --> F[Risky or unclear:<br/>a person decides]
    D --> G[(Audit log)]
    E --> G
    F --> G
```

| Request | What Nirnay does |
|---|---|
| Refund up to 500 rupees | Does it after a yes |
| Refund of 501 to 2,000 rupees, or a new card | Does it after a one-time code (a mock one) |
| Refund above 2,000 rupees, stolen card details, two requests at once | A person decides |
| Fee older than 90 days, or a second refund within 12 months | Declines with the reason; the customer can ask for a person |
| Higher credit limit | A person always decides |

These are the main rules. The complete ones are in the [bank policy](docs/policy/nirnay-policy.md).

**What the person sees:** the facts, the bank's rules, and a risk band with its reasons, but no recommendation.

![The reviewer page with a request for a higher limit, the key facts and the risk band](docs/images/reviewer.png)

## Features

- **Rules in plain Python.** The same facts always give the same decision, and each decision is saved with the version of the policy.
- **A language model that can't act.** It only fills in a form, and code checks every quote and amount against the message.
- **A risk model with reasons.** LightGBM, trained with weights that make it fairer between age and gender groups.
- **Attack detector.** Messages that try to steer the system go to a person.
- **Answers with a source.** Questions are answered from the bank policy and the RBI card rules.
- **A person can take over the chat.** Nirnay is then silent.
- **An audit log** that the database itself refuses to change or delete.
- **MCP server** with three read-only tools for other AI apps.

## Built with

| Part | Choice |
|---|---|
| Backend | FastAPI, Postgres (Neon), on Render |
| Pages | Next.js, on Vercel |
| Models | scikit-learn (intent, attacks), LightGBM (risk), bge-small (search) |
| Language model | Groq, `gpt-oss-120b` |
| Order of the steps | Plain Python, or LangGraph |
| Checks | pytest and GitHub Actions |

Everything runs on free plans. DistilBERT and a small PyTorch network were compared too, but were not clearly better: [models](docs/models.md#deep-models-compared-offline).

## Quick start

You need Python 3.11, Node 22 and a Postgres database. These commands are for Git Bash on Windows. Backend:

```bash
cd backend
py -3.11 -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt -r requirements-dev.txt
python scripts/get_search_model.py   # 67 MB; without it the search only compares words
cp .env.example .env                 # then fill in your own values
alembic upgrade head
python scripts/seed_demo_customers.py
python -m uvicorn app.main:app --port 8000
```

Page, in a second terminal, at http://localhost:3000:

```bash
cd frontend
npm ci
npm run dev
```

Tests, the data analysis and training the models: [development guide](docs/development.md).

## Project structure

```text
backend/      API, decision rules, chat, reviewer, tests
frontend/     chat page and reviewer page
intent/       intent model: data, training, test
risk/         risk model: features, training, fairness, test
attack/       attack detector
rag/          passages and search in the documents
deep/         DistilBERT and PyTorch, compared offline
evaluation/   end-to-end cases, attacks, messages, results
analysis/     SQL queries and hypothesis tests on the loan data
mcp_server/   read-only tools for other AI apps
docs/         reports and guides
```

## Documentation

| Document | What is in it |
|---|---|
| [Evaluation report](docs/evaluation-report.md) | Final results, comparisons and limits |
| [Design document](docs/design.md) | How it works, and why it is built this way |
| [How each part works](docs/components.md) | Rules, language model, search, LangGraph, MCP |
| [Models](docs/models.md) | Intent and risk model, deep models, data sources |
| [Test history](docs/test-history.md) | Every test run, with all numbers |
| [Development](docs/development.md) · [Deployment](docs/DEPLOY.md) | Run, test and deploy it |
| Model cards | [Intent](docs/model-cards/intent.md) · [Risk](docs/model-cards/risk.md) |

## Known limits

- The final version has not been tested as a whole on new cases, or with real customers.
- A second request in unusual words can be missed.
- The risk model learned from loans, as a stand-in for credit limits. The age gap is smaller, but not gone.
- The one-time code is a mock, and reviewers share one password.

## Data sources

[Banking77](https://huggingface.co/datasets/PolyAI/banking77), [CLINC150](https://huggingface.co/datasets/clinc/clinc_oos),
[deepset/prompt-injections](https://huggingface.co/datasets/deepset/prompt-injections) and Kaggle's
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk) (anonymised; downloaded from an unofficial mirror). No dataset is included here.
Details: [models](docs/models.md#data).
