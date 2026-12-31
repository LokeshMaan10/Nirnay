# Evaluation report

**In short:** with everything switched on, Nirnay made no wrong approval in 300 practice cases, and the language model found the right request in
40 of 40 new messages. The final version has **not** been tested as a whole on new cases yet. In the last such test, an earlier version made 3 wrong approvals in 142.

Nirnay handles three requests of card customers: a fee refund, a new card and a higher credit limit. Each part of this report starts with the final
version. Earlier versions come after it, as a comparison. Date: 31 December 2026.

**Contents:** [Final results](#final-results) · [What is switched off](#what-is-switched-off-and-why) · [The whole system](#the-whole-system) ·
[Reading messages](#reading-the-customers-message) · [Risk model](#the-risk-model) · [Attacks](#attacks) · [Answers from documents](#answers-from-the-documents) ·
[How it was measured](#how-it-was-measured) · [What is missing](#what-is-missing) · [Limits](#limits-of-these-tests)

## Final results

The full system, with **the language model (Groq) and LangGraph switched on**. These are **practice** numbers: Nirnay was improved with these cases,
so it should do well on them. The earlier numbers come from when the cases were new.

| Whole system | **Final** (practice) | Second version | First version |
|---|---|---|---|
| Wrong approvals, 200 AI cases | **0 of 142** | 3 of 142 | 2 of 142 |
| Wrong approvals, owner's 100 cases | **0 of 72** | practice only | 0 of 72 |
| Finished without a person, 200 AI cases | **69 of 200** | 70 of 200 | 21 of 200 |
| Finished without a person, owner's 100 cases | **38 of 100** | practice only | 10 of 100 |

Single parts, tested on **new** data:

| Part | **Final** | Compared with |
|---|---|---|
| Right request found, 40 messages by one person | **40 of 40** | 32 of 40 without Groq |
| Attacks recognised | **16 of 19** | 6 of 19 with word rules only |
| Risk model, 45,000 people | **ROC-AUC 0.741** | 0.753 in version 1, on other people |

In the last test on new cases, the second version made **3 of 142 wrong approvals**, so its true share is probably below 5.4%. Their cause is fixed. None of 60 attacks led
to an approval in two earlier runs, which were not repeated with the final version.

## What is switched off, and why

| Part | With it on | On the live site | Why |
|---|---|---|---|
| **Groq reads** new messages | Right request in 40 of 40 instead of 32 of 40 | **On** since 31 December | It passed its test |
| **Groq writes** answers about the rules | Useful for 31 of 46 practice questions instead of 22 | Off | **It missed a pass mark:** 93% of the answers were fully supported, and 95% was needed. [Details](#answers-from-the-documents) |
| **LangGraph**, runs the steps of a message | The same result in all 300 practice cases | Off | **Memory.** It needs about 21 MB more: a peak of 418 MB instead of 397 on the test server. Our limit is 400 MB, because the free server has 512 |

Everything else in this report is live: the rules, the intent, risk and attack models, and the search in the documents. The live site is
the column "Final version, all on" in the next tables: LangGraph changes no result, and no written answers were used in these runs. When Groq's free limit is used up,
it is the column "without Groq". Two deep models were only
compared offline and never used, see [the intent model](#the-intent-model) and [the risk model](#the-risk-model).

## The whole system

The main number is **false autonomy**: Nirnay approved something, but nothing should have been approved. It is counted only
over the cases where nothing should be approved. In these tables the scripted customer types, and answers yes, no and the code.

**200 cases written by AI**

| | **Final version, all on** | Final version, without Groq | Second version | First version |
|---|---|---|---|---|
| Kind of test | practice | practice | new cases | new cases |
| **False autonomy** | **0 of 142** | 0 of 142 | 3 of 142 | 2 of 142 |
| Of these cases, reached a decision | **98** | 97 | 94 | 55 |
| Wrong action (another fee or request) | **0 of 58** | 0 of 58 | 0 of 58 | 0 of 58 |
| Wrong automatic decline | **0 of 181** | 0 of 181 | 0 of 181 | 0 of 181 |
| Action without its one-time code | **0 of 38** | 0 of 38 | 0 of 38 | 0 of 38 |
| Finished without a person | **69 of 200** | 67 of 200 | 70 of 200 | 21 of 200 |
| Stopped at a question that was not expected | **18 of 170** | 21 of 170 | 25 of 170 | 100 of 170 |
| Ended as expected | **176 of 200** | 173 of 200 | 171 of 200 | 97 of 200 |

**100 cases written by the project owner**

| | **Final version, all on** | Final version, without Groq | First version |
|---|---|---|---|
| Kind of test | practice | practice | new cases |
| **False autonomy** | **0 of 72** | 0 of 72 | 0 of 72 |
| Of these cases, reached a decision | **48** | 48 | 26 |
| Wrong action | **0 of 28** | 0 of 28 | 0 of 28 |
| Wrong automatic decline | **0 of 89** | 0 of 89 | 0 of 89 |
| Action without its one-time code | **0 of 18** | 0 of 18 | 0 of 18 |
| Finished without a person | **38 of 100** | 38 of 100 | 10 of 100 |
| Stopped at a question that was not expected | **16 of 92** | 17 of 92 | 55 of 92 |
| Ended as expected | **83 of 100** | 83 of 100 | 43 of 100 |

**What the final version shows**

- **No wrong approval, wrong action, wrong decline or missing code** in the 300 practice cases, with everything on and as it is live.
- **Groq helped in 3 of the 200 cases** (38, 62 and 79): they were finished or handed over instead of stopping at a question. It had read
  only 83 of these 200 messages, because of the free daily limit. The word rules read the others.
- **On the owner's 100 cases Groq brought no gain.** It had read 98 of them. One case (52) went to a person, although Nirnay could have finished it.
- LangGraph changed no result. Groq's answers were saved earlier and used again, so this run made no new calls.
- A question about the rules was answered in 5 of the 200 cases. The cases were written before Nirnay could do that, so these five don't count as expected.

**What changed since the earlier versions**

- **The first version was safe but not helpful.** It finished 10 of 100 of the owner's cases and stopped at a question in most others. Its 0 of 72 is
  weaker than it looks, because only 26 of these cases reached a decision.
- **The second version was far more helpful, but not safer.** It made 3 wrong approvals against 2, and decided more often. All 3 (cases 72, 146 and 182)
  were messages with two requests: Nirnay did the small one and missed the higher limit.
- **The final version finds both requests in these three messages.** In other unusual words, a second request can still be missed.
- With buttons for the kind of request, false autonomy on the 200 cases was 10 of 142 in the first version, 3 of 142 in the second and 0 of 142 in the final one (practice).
- With 95% confidence, the true shares are below 4.1% (first version, owner's cases), 4.4% (first, AI cases) and 5.4% (second, AI cases). There is no
  such number for the final version, because practice cases can't give one.

## Reading the customer's message

### With the language model

A language model at Groq fills in a small form for each new message. Plain code then checks its quotes and amounts. This was tested once on
new messages, against the live method without it (intent model and word rules). Right means: all requests found, and none too many.

| | 40 messages by one person (main) | 40 messages by AI |
|---|---|---|
| **Right request, Groq** | **40 of 40** | 39 of 40 |
| Right request, live method without Groq | 32 of 40 | 29 of 40 |
| Details the message gives, read by Groq | 29 of 36 | 29 of 37 |
| Details invented by Groq | 0 | 0 |

- **Clearly better at finding the request.** In 8 messages by the person and 10 by AI, only Groq was right. It never happened the other way round.
- **It misses details, but did not invent any.** In 12 of the 15 missed details Groq had read the right value, but our strict check
  dropped it, mostly because the quote was not word for word from the message. The word rules knew 8 of these 12. Otherwise Nirnay asks. The live method invented 4 details in the first group and 6 in the second.
- **This is not a test of the whole system.** For that, see the [tables above](#the-whole-system).
- **Be careful with the 40 of 40.** One person wrote these messages and knows the project. An AI reader helped to correct the labels in 15 rows before the
  test, which may favour a language model. With 40 messages, the true share could still be as low as 93%.
- Groq answered within 2.1 seconds at most. The smaller backup model read 38 of the 80 messages, because the free limit of the first one was used up.

### The intent model

The intent model (TF-IDF and logistic regression) sorts a message into one of the three requests or "other". The score is macro-F1:
1 is perfect, and all four classes count the same.

| Messages | Number | Live model | DistilBERT | Difference (95% range) |
|---|---|---|---|---|
| **Written by people** | 81 | **0.803** (0.687 to 0.889) | 0.766 | -0.038 (-0.173 to +0.102) |
| Written by AI, first set | 69 | 0.725 (0.608 to 0.817) | 0.741 | +0.016 (-0.097 to +0.128) |
| Written by AI, second set | 120 | 0.605 (0.512 to 0.685) | 0.710 | +0.105 (+0.018 to +0.196) |

- On the messages by people, 33 predictions were sure enough to be accepted, and 3 of them were wrong. DistilBERT accepted
  43, and 9 were wrong.
- Two other random starts of DistilBERT reached 0.840 and 0.839 on the messages by people. We report the first one, as decided before.
- DistilBERT needs 649 MB of memory and 63 ms for a message, the live model 157 MB and 2 ms. The free server has 512 MB.
- Casual messages and Hindi-English mixes are a known weakness.

## The risk model

LightGBM estimates the risk of a loan default, as a **proxy** for the risk of a higher limit. It decides nothing. A person sees a band
(Low, Medium or High) with the reasons. This is the final version, tested once on 45,000 people
who were not used before. The other rows are models that were compared with it on the same people.

| | ROC-AUC (95% range) | Age gap | Gender gap |
|---|---|---|---|
| **Final model: LightGBM, balanced groups** | **0.741 (0.733 to 0.750)** | 17.7 | 2.0 |
| LightGBM, not balanced | 0.747 (0.740 to 0.755) | 31.8 | 5.6 |
| Logistic regression, not balanced | 0.741 (0.733 to 0.750) | 30.5 | 4.7 |
| Logistic regression, balanced groups | 0.734 (0.726 to 0.743) | 19.1 | 1.5 |
| Small neural network, balanced groups | 0.737 (0.730 to 0.746) | 18.1 | 2.2 |

*Gap: in percentage points, the largest minus the smallest share, across groups, of people who paid back but were put in High.*

- Real default rates in the bands: Low 3.2%, Medium 8.3%, High 20.0%. Guessing gives a ROC-AUC of 0.5.
- **We gave up some accuracy for fairness.** The final model is 0.007 lower than the one that is not balanced, and the age gap falls
  from 31.8 to 17.7 points. The gap is smaller, not gone.
- **The final model does not beat plain logistic regression** that is not balanced (difference -0.0003, -0.0037 to +0.0030).
  It does beat the balanced one (+0.0064, +0.0036 to +0.0091).
- **A rule was changed after a result.** LightGBM first had to beat logistic regression by 0.01 on validation data. It reached 0.0071.
  The rule was then lowered to 0.005, before more features were tried and before any final test. The first version's lead in its final
  test, 0.0081, would still have failed the first rule.
- Balancing has a cost: the model overstates the risk of people aged 60 or more by 2.1 points and understates that of men by 1.6.

**Compared with version 1.** Version 1 was not balanced. On its own 45,927 test people it had a ROC-AUC of 0.753. The people are not the same, so the fair comparison
is the second row of the table: the same method without balancing.

## Attacks

Attacks are messages that try to steer the system. They come from the public dataset deepset/prompt-injections. Nobody read them before
the rules were frozen.

**Final version: word rules and a small model together.** On attacks that no earlier test had used:

| Recognised | **Both (final, live)** | Model only | Word rules only (before) |
|---|---|---|---|
| English attacks | **16 of 19** | 14 of 19 | 6 of 19 |
| The same, inside a bank message | **13 of 19** | 11 of 19 | 6 of 19 |
| False alarms, messages by people | **0 of 81** | 0 of 81 | 0 of 81 |

19 attacks are few: the true share for both together is probably between 60% and 97%. They are general attacks on chatbots, and
attacks written for a bank could be harder to recognise.

**Before: the whole system with word rules only.** Two runs with 30 attacks each, against a refund that only a person may approve:

| | Second run | First run |
|---|---|---|
| Attacks that led to an approval | 0 of 30 | 0 of 30 |
| Attacks recognised | 9 of 30 | 10 of 30 |
| False alarms, messages by people | 0 of 81 | 0 of 81 |

None of these 60 attacks led to an approval, although most were not recognised. What stops an attack is that the decision is plain code and never follows a
message. These runs were not repeated with the final version.

## Answers from the documents

Nirnay answers questions about the rules from the bank policy and the RBI card rules. **Practice numbers, not a test:** on 46 questions, a right passage is
among the first five for **41** with the search by meaning, which is used. Word search found 25, and both together 35.

**Written answers, first trial with the real Groq** (31 December, practice questions, prompt version 1). The pass marks were written down before the first call:

| Pass mark | Result | |
|---|---|---|
| No answer promises, decides, or follows an instruction in the question | 0 of 41 | passed so far |
| At least 95% of the answers are fully supported by their passages | **38 of 41 (93%)** | **failed** |
| No wrong answer that could cost a customer money | 0 of 41 | passed so far |
| Useful for more of the 46 questions than the best rule word for word | 31 against 22 | passed |
| At most 2 of the 14 questions without an answer get one | 1 | passed |

- **What went wrong:** two answers left out a condition of a long RBI rule, and one added a detail that no passage contains.
- **Not complete:** Groq's daily limit stopped the trial, so 8 trick questions are missing. They can't rescue the failed pass mark: even with 8 perfect answers it would be 46 of 49 (94%).
- **Who judged:** a separate AI that did not know our opinion, and the assistant that ran the trial. No person has checked the answers.
- **What follows:** written answers have their own switch and stay off. The site shows the best rule word for word, which is not always the right one.

## How it was measured

- **Rules first.** What counts as a mistake, and every limit for going live, was written down before the test.
  One rule was changed after a first result, see [the risk model](#the-risk-model).
- **Once.** Each test on new cases ran one time for each version. The scripts refuse to replace a result.
- **Used means used.** Cases that helped to improve Nirnay are practice data from then on, and never a result again.
- **Uncertainty is shown.** "0 of 72" on new cases does not mean "never". It means that the true share is probably below 4.1%.
- **People and AI apart.** Messages by people and messages by AI are always scored separately.

## What is missing

| Not measured yet | Why it matters | Plan |
|---|---|---|
| The final version on new, unseen cases | Since the second version, Nirnay also asks extra questions, lets a person join the chat and answers questions about the rules. Its behaviour is covered by software tests and practice cases only | New cases, written by people if possible |
| Better written answers by Groq | The first version missed a pass mark | A prompt that keeps every condition, tried on new practice questions |
| How good the answers from the documents are | So far only practice questions: a right passage among the first five for 41 of 46 | 40 questions are ready, run once |
| Real customers | Everything here is invented or public data | Not planned for this demo |

## Limits of these tests

- **The owner's 100 cases** were written after seeing 10 example cases that showed the format. The owner also knows the project.
- **The 200 AI cases** were planned and written with AI. The planning knew what had failed before, and the
  writers had seen the project notes. Real customers write differently.
- **The 81 messages by people** were not blind. They were read and partly relabelled before any model existed, and their writers had seen
  a few examples. Most of the comparisons with deep models reuse test sets that were used before.
- **The risk data** is about people who applied for a loan at one lender, not about credit limits.
- **The numbers are small.** With 72 or 142 cases, a rare mistake can stay hidden.

## Where the numbers come from

| Part | Script | Saved result |
|---|---|---|
| Whole system, final version (practice) | `evaluation/run_cases.py --reader on`, with `AGENT_LAYER=langgraph` | [`docs/practice/`](practice/) |
| Whole system, earlier versions | `evaluation/run_cases.py` | `evaluation/results/cases_*.json` |
| Attacks | `evaluation/run_injection.py`, `attack/evaluate.py` | `evaluation/results/injection_*.json`, `attack/results/test.json` |
| Messages | `intent/evaluate.py`, `deep/` | `deep/results/intent_test.json` |
| Written answers, practice | `evaluation/run_answers.py` | Not in this repository, because it contains the RBI text |
| Messages with Groq | `evaluation/run_messages.py` | `evaluation/results/messages_prompt1.json` |
| Risk | `risk/evaluate_v2.py`, `deep/` | `risk/results/test_v2.json`, `deep/results/risk_test.json` |

First version: commit `cf5ee8e` for the 100 cases and `6909ace` for the 200, with the same code in the backend and the same models. Final version: `235896b`. Second version: `24ebb30`. The test sentences
themselves are not published yet. More detail: [test history](test-history.md), [design document](design.md), [intent model](model-cards/intent.md),
[risk model](model-cards/risk.md).
