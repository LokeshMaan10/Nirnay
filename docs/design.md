# Design document

How Nirnay works, why it is built this way, and what we decided against. It describes the full system, with everything switched on.
Two parts are off on the live site at the moment, see [below](#what-is-switched-off-and-why). The numbers are in the
[evaluation report](evaluation-report.md). Date: 31 December 2026.

## The problem

Card customers wait for a person even for simple requests. A chatbot can answer at once, but a bank can't let it act if nobody can
explain what it decided and why.

Nirnay finishes low-risk requests itself, hands the others to a person with the facts, and records every step. It handles three
requests: a **fee refund**, a **new card** and a **higher credit limit**. It is a demo: one invented bank, invented customers, and
no real money.

## The main idea

**Models read, rules decide, people judge.**

| Part | What it may do | What it may never do |
|---|---|---|
| Intent model, word rules, language model | Find out what the customer wants | Approve or decline |
| Policy (plain Python) | Approve, decline, ask, or call a person | Approve or decline a higher limit |
| Attack check | Send a request to a person | Make a decision less strict |
| Risk model | Show the reviewer a band and its reasons, and order the queue | Change a decision |
| Reviewer | Decide everything else | Change what the customer said |

A mistake of a model can therefore lead to a question too many, a person too many, or a question about the wrong request. It can't break
the policy, and nothing is refunded or sent before the customer says yes or enters a code. A customer who confirms the wrong thing, or a second request that is missed, remains
possible. In the 300 practice cases the final version made no such mistake. An earlier version did in 3 of 142 new cases, and the final version has not been
tested on new cases yet.

## What happens to a message

```mermaid
flowchart TD
    A[Customer writes] --> B[Read the message:<br/>intent model, word rules,<br/>language model]
    B --> C{A question<br/>about the rules?}
    C -- yes --> D[Show the rule<br/>with its source]
    C -- no --> E[Policy and attack check:<br/>the stricter one counts]
    E --> F[Tier 0:<br/>act after a yes]
    E --> G[Tier 1:<br/>act after a code]
    E --> H[Tier 2 and 3:<br/>a person]
    E --> I[Something is missing:<br/>ask once]
    F --> J[(Audit log)]
    G --> J
    H --> J
    I --> J
```

LangGraph runs these steps as a graph. It chooses the next step, never the outcome:

1. **Read.** This can take seconds, so it runs before the account is locked.
2. **Decide.** The account is locked and read again, so two clicks at the same moment can't refund twice.
3. **Act or hand over.** The change and its audit row are saved together, or not at all.

**Tier and outcome are two things.** The tier says how much freedom Nirnay has (0 to 3). The outcome says what happened: approved, declined,
more information needed, or sent to a person. A fee that is too old is tier 0 and declined: the system may act alone, and its action
is to say no.

The amounts and days of the policy are in one file, `backend/app/engine/policy.py`, with a version number that is saved with each decision. The
same rules in words: [bank policy](policy/nirnay-policy.md).

## Decisions and their reasons

| Decision | Why | What it costs |
|---|---|---|
| Rules decide, not a language model | Every result can be explained, tested and repeated | New wordings and cases need new rules |
| Higher limits always go to a person | A wrong limit can harm the customer for a long time | No automation there |
| Ask before acting | The reading models make mistakes | One more step for the customer |
| Two requests in one message go to a person | Doing one and forgetting the other is the worst mistake we found | More work for people |
| The reviewer gets facts, but no recommendation | Nobody tested whether one would be right, and people tend to follow it | The reviewer has to think longer |
| Age and gender are no features of the risk model | They must not count against a customer | Slightly lower accuracy |
| The training data is balanced by age and gender | Without it, reliable young customers were put in High far more often | ROC-AUC falls from 0.747 to 0.741 |
| Simple models run live | They fit into 512 MB, and deep models were not clearly better on messages by people | Unusual wording is missed more often |
| The database refuses to change the audit log | A log that can be edited proves nothing | Mistakes in it stay too |

## The language model

A model at Groq reads each new message. In the test it found the right request in 40 of 40 messages by one person, against 32 of 40 without it.
It gets only the text of a message that starts a new request or asks a
question about the rules, never account data. Long numbers and e-mail addresses are removed first.

- **It fills in a form, not an answer.** Plain code then checks that every quote and every amount is really in the message.
- **It can't start an action.** If it disagrees with the word rules, Nirnay asks, or a person decides.
- **It can fail.** If it is switched off, Groq is down or the free limit is used up, the word rules go on alone.
- **The strict check has a price.** In the test, 15 details were missed. In 12 of them the model had read the right value, but its quotes did
  not pass the check. The word rules knew 8 of these 12. For the others Nirnay asks the customer.

## What is switched off, and why

All three parts are built, and each has its own switch.

| Part | With it on | Why it is off on the live site |
|---|---|---|
| **Groq reads messages** | Clearly better at finding the request | It passed its test, and it starts when the key is added on the server |
| **Groq writes answers about the rules** | More useful answers than the rule word for word | It missed a pass mark in a first trial: 38 of 41 answers were fully supported, and 95% was needed |
| **LangGraph** | The same result in all 300 practice cases | Memory: about 21 MB more, a peak of 418 MB against our own limit of 400 MB. The plain code runs the same steps without it |

## Answers from documents

A question is compared by meaning with 184 passages of the bank policy and the RBI card rules. If the best one is not close enough,
Nirnay says that it found nothing. If it is allowed to, the language model then writes a short answer. Plain code refuses it
if it names a section or a number that is not in the passages. Without a written answer, as on the live site, the best matching rule is shown word for word. That is not always the right one.

## Technology

| Part | Choice | Reason |
|---|---|---|
| Backend | FastAPI on Render | Python, like the models |
| Pages | Next.js on Vercel | Free, with a chat page and a reviewer page |
| Database | Postgres on Neon | Row locks, triggers, and one place for all data |
| Intent and attack models | TF-IDF with logistic regression | Small and fast |
| Risk model | LightGBM | Handles missing values, and gives reasons without another package |
| Language model | Groq | Free, and it can be set to keep no messages |
| Step order | LangGraph | It shows the steps as a graph. It chooses the next step, never the outcome |
| Other AI apps | MCP server with three read-only tools | It can look things up, but change nothing |

**Memory is the tightest limit.** The free server has 512 MB, and our own limit is 400 MB. The live server used 382 MB after a few messages.
That is without LangGraph, which
needs about 21 MB more.

## What we tried and did not use

| Idea | Result |
|---|---|
| DistilBERT for the intent | Not clearly better on messages by people, and it needs 649 MB |
| A small neural network for the risk | Slightly worse than LightGBM |
| Combining several risk models | No clear gain in nine ways tried |
| 159 more training messages written by AI | Better on messages by AI, but not clearly on messages by people |
| Word search together with search by meaning | Worse than meaning alone on practice questions (35 against 41 of 46) |
| Gemini as the live language model | Its free plan may use messages to improve Google's products |

## Known weak points

- A second request in unusual words can be missed.
- The final version has not been tested as a whole on new cases.
- The limits against abuse are basic. Most are counted in memory, so a restart clears them.
- The risk model learned from loans, not from credit limits. The gap between age groups is smaller, but not gone.
- The free server sleeps when nobody uses it, so the first visit is slow.
- There is one shared password for reviewers, and the one-time code is a mock shown on the page.

A real bank would need, among other things: real accounts and logins, codes sent to a phone, a legal and fairness review, tests
with messages by real customers, and monitoring.
