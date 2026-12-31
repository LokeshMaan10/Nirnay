# How each part works

The details behind the short [README](../README.md).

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
  errors or abuse. The setting "Zero Data Retention" stops that; [docs/DEPLOY.md](DEPLOY.md)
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
  Credit data, in two notebooks: [SQL queries](../analysis/01_sql.ipynb) and
  [EDA with two hypothesis tests](../analysis/02_eda.ipynb).
- **Intent model** (`intent/`, `models/`): sorts a message into fee refund, card
  replacement, limit increase or other.
- **Attack detector** (`attack/`, `models/`): recognises messages that try to steer the system.
- **Search in documents** (`rag/`, `backend/app/search.py`): finds the section of our
  [policy](policy/nirnay-policy.md) or the paragraph of the RBI card rules that answers a
  question, for customers in the chat and for reviewers. It informs and decides nothing. See [Search in documents](#search-in-documents).
- **Agent layer and MCP server** (`backend/app/agent.py`, `mcp_server/`): LangGraph around the steps of a
  message, and three read-only tools for other AI apps. See [below](#agent-layer-and-mcp-server).
- **Risk model** (`risk/`, `models/`): estimates the risk of default and gives its reasons
  in plain words, to support a human reviewer.
- **Deployment files**: `render.yaml`, a CI workflow, and the steps in
  [docs/DEPLOY.md](DEPLOY.md).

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
always the right one. Writing has its own switch, `LLM_ANSWERS`, and is off: in a first trial it missed a pass mark
([evaluation report](evaluation-report.md#answers-from-the-documents)). If nothing is found, Nirnay says so and offers the three requests and a person.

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
