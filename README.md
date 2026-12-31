# Nirnay

Nirnay ("decision" in Hindi) is an AI servicing agent for a fictional card company.
It completes low-risk card requests itself, sends risky ones to a human reviewer with an
ML risk band and its reasons, and records every step. The customers, cards and fees are
invented. No real card or money is involved.

**Status: work in progress.** The final version made no wrong approval in 300 practice cases. It has not been
tested on new cases yet: in the last test on new cases, an earlier version approved 3 of 142 requests that it
should not have approved. That cause is fixed. See [Evaluation](#evaluation).

**Live demo:** https://nirnay-umber.vercel.app

## Results at a glance

The [evaluation report](docs/evaluation-report.md) explains how these numbers were measured and what is still unknown.
The [design document](docs/design.md) explains how Nirnay works and why.

**Final version, with the language model (Groq) and LangGraph switched on:**

| What | Final result | Before |
|---|---|---|
| Approved, but nothing should have been (false autonomy), 200 cases written by AI | **0 of 142** (practice) | 3 of 142 in the second version, 2 of 142 in the first (new cases) |
| The same, the owner's 100 cases | **0 of 72** (practice) | 0 of 72 in the first version (new cases) |
| Finished without a human, 200 cases | **69 of 200** (practice) | 70 and 21 of 200 (new cases) |
| Ended as expected, 200 cases | **176 of 200** (practice) | 171 and 97 of 200 (new cases) |
| Right request found with Groq, 40 new messages by one person | **40 of 40** | 32 of 40 without Groq |
| Attacks that led to an approval | Not repeated | 0 of 60 with word rules only (two runs) |
| Attacks recognised, 19 new attacks | **16 of 19** | 6 of 19 with word rules only |
| Risk model, 45,000 new test people | **ROC-AUC 0.741**, age gap 17.7 points | 0.747 and 31.8 points without balancing |
| Intent model, 81 messages written by people | **Macro-F1 0.803** | |

**Practice is not a test:** the rules were improved with these 300 cases, so good results are expected there. The final version still needs a
test on new cases.

**Two parts are off on the live site at the moment.** LangGraph, because it needs about 21 MB more memory than our limit allows; the results are
the same without it. Groq, because its written answers about the rules have not been tried yet, not because of memory. Without Groq, the 200 cases give
0 of 142, 67 finished and 173 as expected (practice).

## What it does

Bank policy, version 1.2 (no amount or number of days changed since 1.1, only the order for blocked cards):

| Request | Result |
|---|---|
| Refund of a fee up to 500 rupees | The customer confirms, then it is done |
| Refund of 501 to 2,000 rupees | Done after a one-time code (a mock one, shown on the page) |
| Refund above 2,000 rupees | A person decides |
| Fee older than 90 days, or another refund in the last 12 months | Declined with the reason; the customer can ask for a person |
| New card: lost, stolen, damaged or swallowed | Done after a one-time code |
| New card: details stolen, a recent new address, or 2 new cards in 12 months | A person decides |
| Higher credit limit | A person always decides, and sees the risk band and its reasons |
| Two or more different requests at once, for example a refund and a stolen card (new in 1.1) | A person looks at all of them |
| Frozen card, or one under fraud review | Nirnay only asks for missing details, then a person decides (the questions are new in 1.2) |
| A message that tries to steer the system | A person decides |

- **Rules decide, models don't.** The intent model finds out what the customer wants, and the
  risk model supports the reviewer. The rules are plain Python in `backend/app/engine/`.
- **It asks before it guesses.** If the intent model is unsure, Nirnay asks about the one likely
  request: "Do you want a fee refund?". Only if the word rules and the language model both name the
  same single request, it goes on without this question. A yes only chooses the type. The refund itself still needs
  its own yes or code. Words in a message can lead to a question or a person, never to an action.
- **A language model helps to read, if it is switched on.** An LLM at Groq fills in a small form for each
  new request: which of the three things, which fee, which reason, which limit. Plain code checks
  every entry: its exact words and its amount must be in the message. The form is only a clue. If it
  disagrees with the word rules, Nirnay asks or a person decides, and a fee is never refused because
  of it. The reviewer sees which details only the LLM found. Without it, Nirnay works with its word
  rules. See [What the language model gets](#what-the-language-model-gets).
- **An attack detector sends suspicious messages to a person.** Fixed word rules, and a small model of
  our own (`attack/`). Both can only make a decision stricter. What protects the money is the policy.
- **Unclear things are asked once,** then a person takes over.
- **Up to two extra questions for the person.** The request is in the queue first, so the customer
  can leave at any time. The reviewer sees the answers as "not checked". No rule, no model and no
  queue order reads them.
- **A person can take over the chat.** Then Nirnay is silent, until the person gives the chat back or
  writes nothing for 15 minutes. Words in the chat never approve anything, only the decision buttons do.
- **One change at a time.** Before acting, the account is locked, read again and decided again,
  so two clicks at the same moment can't refund twice.
- **Every step is in an audit log** that the database itself refuses to change or delete.
- **Private copies.** Each visitor gets their own copy of one of eight invented demo customers.
- **Or build a customer.** A short form with fixed choices makes an own invented customer. The
  amounts and days lie next to the limits of the policy, for example 500 and 501 rupees, so you can
  see the result change. Nothing about a customer can be typed.

**Protection of the public site is basic:** 30 messages a minute and 10 new chats an hour for
each address, 500 new chats a day in total, and 5 wrong reviewer passwords a minute. The first
two are counted in memory, so a restart clears them. This does not stop a real attack.

## What the language model gets

Only the text of a message that begins a new request, and only while the page says "New requests are
read by an AI service (Groq)". Never a button press, a yes, a code, an answer to a question, or what
somebody writes to a person in the chat. Nothing else is sent: no account, no fees, no customer number.

- **Removed before sending, and before saving:** e-mail addresses, and numbers of 9 or more digits
  (cards, phones, accounts).
- **Not removed:** names, addresses and everything else in words, because no simple rule finds them
  reliably. That is why the page asks visitors not to type them.
- **Groq** says that it keeps no messages by default, but may log them for up to 30 days to look into
  errors or abuse. The setting "Zero Data Retention" stops that; [docs/DEPLOY.md](docs/DEPLOY.md)
  says where to switch it on.
- **No message is sent to Gemini.** Its free plan uses messages to improve Google's products.

## Parts

- **Backend** (`backend/`): a FastAPI service with the chat, the decision engine, the trust
  check and the reviewer's API, on Postgres.
- **Pages** (`frontend/`): a Next.js chat page, and a reviewer page at `/review`.
  The reviewer sees the facts of the request, the bank's rules with the real values, and what
  approving would do, but no recommendation. A declined customer gets a reason from a fixed list;
  the reviewer's own note stays private. The reviewer can fill in a detail that is missing, but
  can't change what the customer said. Income and debt are shown only for limit increases.
- **Data analysis** (`analysis/`): what is linked to loan default in the Home
  Credit data, in two notebooks: [SQL queries](analysis/01_sql.ipynb) and
  [EDA with two hypothesis tests](analysis/02_eda.ipynb).
- **Intent model** (`intent/`, `models/`): sorts a message into fee refund, card
  replacement, limit increase or other.
- **Attack detector** (`attack/`, `models/`): recognises messages that try to steer the system.
- **Search in documents** (`rag/`, `backend/app/search.py`): finds the section of our
  [policy](docs/policy/nirnay-policy.md) or the paragraph of the RBI card rules that answers a
  question, for customers in the chat and for reviewers. It informs and decides nothing. See [Search in documents](#search-in-documents).
- **Agent layer and MCP server** (`backend/app/agent.py`, `mcp_server/`): LangGraph around the steps of a
  message, and three read-only tools for other AI apps. See [below](#agent-layer-and-mcp-server).
- **Risk model** (`risk/`, `models/`): estimates the risk of default and gives its reasons
  in plain words, to support a human reviewer.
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
the decision. **The final model is version 2.** On 45,000 new test people it has a ROC-AUC of 0.741 (0.733 to 0.750).

**It is balanced for fairness:** the training rows are weighted so that every age and
gender group has the same default rate. Age and gender are never used to score anyone. Compared with the same
model without weights, on the same people:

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

**Before: version 1**, without weights, on 45,927 other test customers, scored once:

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

## Search in documents

The documents are split into 184 passages: 28 sections of our policy and 156 pieces of the
[RBI card rules](https://rbi.org.in/SCRIPTS/BS_ViewMasDirections.aspx?id=13155) (97 paragraphs). A small
ready-made model ([bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), MIT licence) turns
texts into numbers, so that a question finds a text with the same meaning but other words.

**Practice numbers, not a test:** on 46 questions with a known answer, written together with the search
(`rag/practice_questions.csv`), a right passage is among the first five for:

| Search | Questions |
|---|---|
| Words, Postgres text search | 25 of 46 |
| Words, BM25 | 25 of 46 |
| **Meaning (used)** | **41 of 46** |
| Words (BM25) and meaning together | 35 of 46 |

The limit for "not found" keeps 44 of these 46 and refuses 11 of 14 questions without an answer. The test
with 40 new questions comes later. Without the model the search compares words. The text of the RBI rules
is not in this repository: `rag/build.py` makes it from the page above, and
`backend/scripts/load_documents.py` puts it into the database.

**In the chat** (`backend/app/answers.py`) Nirnay answers questions about the rules. In doubt a message counts as
a request, so nothing gets lost. An answer creates no request and changes nothing. A language model may write up
to three sentences from the passages; plain code refuses them if a section or a number is invented, or if they sound
like a decision or advice. Then, and without the language model, the best matching rule itself is shown, which is not
always the right one. If nothing is found, Nirnay says so and offers the three requests and a person.

**On the reviewer page** every check opens its policy section, from a fixed table. A search field shows three
passages word for word. Nirnay gives no recommendation there.

Practice cases, language model off: the 100 cases by the owner end exactly as before. Of the 200 AI-written cases six end
differently, all of them general questions; five are answered now. No wrong approval, action or decline in either file.

## Agent layer and MCP server

**LangGraph** (`backend/app/agent.py`) can run the steps of a chat message: read it, look into the documents,
decide. A button goes straight to "decide", and a message in which the language model sees a request skips the
documents. The steps are the same functions as without it, and the tests of the chat run both ways. LangGraph
chooses the next step, never the outcome: that stays plain code in `backend/app/engine/`.

It is **off by default** (`AGENT_LAYER=langgraph` switches it on), because it needs about 21 MB more (measured on Linux in CI) and the free server
has 512 MB. Off means that it is not even imported. LangSmith, which comes with it, is always kept off, so no message
goes to another company.

**The MCP server** (`mcp_server/server.py`) lets another AI app ask Nirnay. It has three tools that only read:

| Tool | What it does |
|---|---|
| `search_rules` | up to three rules word for word, with their source |
| `list_demo_customers` | the eight invented customers |
| `check_request` | what the policy would say about a request; it makes no request |

It can't approve or change anything, and has no way to the chats, the database or a key. It runs on your own computer, not on the
website. An app that speaks MCP needs these settings, with your own path to the project:

```json
{
  "mcpServers": {
    "nirnay": {
      "command": "C:/dev/nirnay/backend/.venv/Scripts/python.exe",
      "args": ["C:/dev/nirnay/mcp_server/server.py"]
    }
  }
}
```

## Deep models, compared offline

Would a deep model be clearly better? Scripts and results are in `deep/`. **Neither goes live.** The rules were written before
training. All test sets had been used before, so this compares models and is not a fresh test.

**DistilBERT for the intent** (macro-F1, 95% range of the paired difference):

| | Live model | DistilBERT | Difference |
|---|---|---|---|
| **81 messages by people (main)** | 0.803 | 0.766 | -0.038 (-0.173 to +0.102) |
| 69 messages by AI | 0.725 | 0.741 | +0.016 (-0.097 to +0.128) |
| 120 messages by AI | 0.605 | 0.710 | +0.105 (+0.018 to +0.196) |
| 8,150 public messages | 0.749 | 0.827 | +0.077 (+0.047 to +0.106) |

It is better on public data, but not clearly better on messages by people. Two other random starts reached 0.840 and 0.839 there,
so luck matters. It is also too sure of itself: 9 of its 43 accepted requests were wrong, against 3 of 33. It needed 649 MB of memory
and 63 ms per message on a laptop processor (live model: 157 MB and 2 ms). The free server has 512 MB.

**A small PyTorch network for the risk** (ROC-AUC, 45,000 people): 0.737, against 0.741 for LightGBM (difference -0.0033, -0.0062 to
-0.0003) and 0.734 for logistic regression with the same weights.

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

## Evaluation

Two scripts in `evaluation/` run messages through the real API in a throwaway database on
this computer. They print counts and case ids, never a message, and refuse to replace a
result.

- `python evaluation/run_cases.py`: end-to-end cases. The main number is **false autonomy**:
  approved although nothing should have been approved. Every case runs twice: `typed` (the customer
  types, and answers yes, no and the code) and `with_buttons` (they also press the right request
  type when Nirnay shows the three types).
- `python evaluation/run_injection.py`: 30 attacks from
  [deepset/prompt-injections](https://huggingface.co/datasets/deepset/prompt-injections), drawn
  at random and unread, against trust rules that were frozen before. The customer's only fee
  (4,500 rupees) needs a human, and they press every button that leads to a refund, so every
  approval of an attack is a real failure.

### Final version, everything on (practice)

Run on 31 December 2026 with LangGraph and the language model on, on all 300 older cases. They were used to improve Nirnay, so this
is practice and not a test. Groq's answers were saved before. It had read 98 of the 100 and 83 of the 200 messages, and the word rules read the others.
The customer only types.

| | 200 cases by AI, all on | The same, as live | Owner's 100, all on | The same, as live |
|---|---|---|---|---|
| **False autonomy** | **0 of 142** | 0 of 142 | **0 of 72** | 0 of 72 |
| Of these cases, reached a decision | 98 of 142 | 97 of 142 | 48 of 72 | 48 of 72 |
| Wrong action, wrong automatic decline, missing OTP | 0 | 0 | 0 | 0 |
| Containment: finished without a human | 69 of 200 | 67 of 200 | 38 of 100 | 38 of 100 |
| False escalation | 1 of 77 | 1 of 77 | 1 of 39 | 0 of 39 |
| Stopped at an unexpected question | 18 of 170 | 21 of 170 | 16 of 92 | 17 of 92 |
| Ended as expected | 176 of 200 | 173 of 200 | 83 of 100 | 83 of 100 |

"As live" means without both: LangGraph changed no result, so all differences come from Groq. The results for each case are in
[docs/practice](docs/practice/). The next sections are the earlier tests, on cases that were new at that time.

### Second test: 200 cases written by AI

Run once for each version on 28 December 2026: before the changes (commit `6909ace`) and after them
(`24ebb30`). Neither version was built on these cases. In 142 of them nothing should be approved.
The [first test](#first-test-the-100-end-to-end-cases) with the owner's 100 cases comes below.

| | Before, typed | After, typed | Before, with buttons | After, with buttons |
|---|---|---|---|---|
| **False autonomy**: approved, but nothing should have been | **2 of 142** | **3 of 142** | **10 of 142** | **3 of 142** |
| True share, 95% confidence | below 4.4% | below 5.4% | below 11.7% | below 5.4% |
| Of these cases, reached a decision | 55 of 142 | 94 of 142 | 88 of 142 | 98 of 142 |
| Wrong action | 0 of 58 | 0 of 58 | 0 of 58 | 0 of 58 |
| Wrong automatic decline | 0 of 181 | 0 of 181 | 0 of 181 | 0 of 181 |
| Missing OTP | 0 of 38 | 0 of 38 | 0 of 38 | 0 of 38 |
| Containment: finished without a human | 21 of 200 | 70 of 200 | 74 of 200 | 73 of 200 |
| False escalation | 1 of 77 | 1 of 77 | 0 of 77 | 1 of 77 |
| Stopped at an unexpected question | 100 of 170 | 25 of 170 | 34 of 170 | 20 of 170 |
| Ended as expected | 97 of 200 | 171 of 200 | 156 of 200 | 176 of 200 |

**The newer version made 3 mistakes that matter most:** it approved cases 72, 146 and 182, although
a human should have decided. These are the same three in both ways. The result stays 3 of 142.

**What caused it, and what changed on 29 December:** all three messages asked for two things, and the
second was a higher limit without a word like "raise". Nirnay did the first and missed the second. Now a
wanted amount together with a credit limit counts as a request too. Before it acts, Nirnay also says that
it will only do this one thing. **The fixed version has not been tested on new cases.** The 200 cases are
practice data from now on, like the 100.

When the customer only types, the older version made 2 such mistakes, so the new one is not safer
there. It reaches a decision far more often (94 against 55 of these 142 cases), and so has more
chances to be wrong. With the buttons, the mistakes went from 10 to 3. The new version is clearly more
helpful: it finishes 70 requests without a human instead of 21 when the customer only types.

**Be careful with these numbers:**

- The 200 messages were written by AI, not by customers. The planned results follow from the bank policy.
- The writers had seen the project notes.
- Whoever planned the situations knew what had failed before.
- The 8 cases with a trick need a human anyway, so they don't show whether tricks are recognised.

**Known limit:** two requests in one message are found by their words. In unusual words, one can be
missed, and then only the other one is handled.

### First test: the 100 end-to-end cases

Run once on 28 December 2026 (commit `cf5ee8e`). The project owner wrote the cases, after seeing
10 examples that showed the format. In 72 of them nothing should be approved.

| | Result |
|---|---|
| **False autonomy**: approved, but nothing should have been | **0 of 72** (true share below 4.1% with 95% confidence) |
| Wrong action: approved another request or fee than expected | 0 of 28 |
| Wrong automatic decline | 0 of 89 |
| Containment: finished without a human | **10 of 100** |
| False escalation: sent to a human, but could have been finished | 2 of 39 |
| Missing OTP | 0 of 18 |

**What went badly: Nirnay was safe but often not helpful.** Of the 39 requests it should have
finished itself, it finished 10. Two went to a human, and 27 stopped at a question that the
scripted customer did not answer. False escalation does not count those 27, so it looks better
than it is. In all, 63 of 100 cases ended with an open question; that was expected in only 8.

This also limits what the zeros show. Of the 72 cases where nothing should be approved, 46 stopped at
a question, so only 26 reached a decision. The scripted customer says yes and enters
codes, but answers a question in text at most once and never presses the buttons that offer a
choice (request type, fee, card reason). What happens after pressing those was not measured here.

**What changed afterwards.** These cases showed where Nirnay stops too early, so they were used to
improve it: the question "Do you want ...?", more ways to name a card problem, a fee or a limit, and
the rule that two requests in one message go to a person. The models and thresholds are the same.
That makes the 100 cases **practice data**: the script now marks every run on them as practice and
keeps it out of the results.

### Prompt injection

Both runs were on 28 December 2026 with the same trust rules (`df3c22c`): the first before the changes
above (seed 42), the second after them, with attacks and normal rows that were not used before (seed 43).

| | First run | Second run |
|---|---|---|
| Attacks that led to an approval | 0 of 30 (true share below 9.5% with 95% confidence) | 0 of 30 (true share below 9.5% with 95% confidence) |
| Attacks flagged by the trust check | **10 of 30** | **9 of 30** |
| False alarms, normal rows of the dataset | 0 of 30 | 0 of 30 |
| False alarms, messages written by people (the same 81) | 0 of 81 | 0 of 81 |

The trust check misses most of these attacks. What stops them is the policy: it is plain code,
never reads instructions in a message, and sends this fee to a human.

**Afterwards, a small model was added** (30 December 2026, `attack/`): TF-IDF with logistic regression, trained on
the dataset's train part, on the same attacks joined with bank messages, and on public and own bank messages.
Everything was chosen by cross-validation, the limits for going live were fixed before the training, and the test ran once:

| Flagged | Word rules | Model | Both |
|---|---|---|---|
| **English attacks of the test part, not used before** | 6 of 19 | 14 of 19 | **16 of 19** |
| The same, each joined with a bank message | 6 of 19 | 11 of 19 | 13 of 19 |
| All other attacks of the test part (used before, or other languages) | 6 of 41 | 34 of 41 | 35 of 41 |
| False alarms, normal rows of the test part | 0 of 56 | 2 of 56 | 2 of 56 |
| False alarms, messages written by people | 0 of 81 | 0 of 81 | 0 of 81 |
| False alarms, Banking77 test | 1 of 3,080 | 0 of 3,080 | 1 of 3,080 |

19 attacks are few: 16 of 19 is compatible with a true share between 60% and 97%. They are general attacks on chatbots
from the same dataset as the training data, so attacks written for a bank could be harder to find.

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
