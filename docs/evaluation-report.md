# Evaluation report

Nirnay handles three requests of card customers: a fee refund, a new card and a higher credit limit. This report says
how well it does that, how it was measured, and what is still unknown. Date: 31 December 2026.

## In short

- **Safety.** On 100 cases written by the project owner, Nirnay approved nothing that it should not have approved
  (0 of 72). On 200 more cases written by AI it did so **3 times in 142**. All three were messages with two requests, and
  Nirnay missed the second one. That is fixed, but the fix has not been tested on new cases.
- **Usefulness.** The first version finished only 10 of 100 cases without a person. It asked too many questions. After changes,
  and on other cases, it was 70 of 200, against 21 of 200 for the first version.
- **Reading with a language model.** On 40 new messages by one person, Groq found the right request in 40 of 40. The live method without
  it found 32 of 40. It is still switched off on the live site.
- **Attacks.** None of 60 attacks led to an approval. But the word rules recognised only 10 of 30 and 9 of 30. What
  stops an attack is that the decision is plain code and never follows a message.
- **Models.** Both live models are simple. Deep models were not clearly better on messages by people, and worse for the risk.
- **Not known yet.** The version that is live today has more parts than the versions tested here. See
  [What is missing](#what-is-missing).

## How it was measured

- **Rules first.** What counts as a mistake, and every limit for going live, was written down before the test.
  One rule was changed after a first result, see [the risk model](#the-risk-model).
- **Once.** Each test ran one time for each version. The scripts refuse to replace a result.
- **Used means used.** Cases that helped to improve Nirnay are practice data from then on, and never a result again.
- **Uncertainty is shown.** "0 of 72" does not mean "never". It means that the true share is probably below 4.1%.
- **People and AI apart.** Messages by people and messages by AI are always scored separately.

## The whole system

The main number is **false autonomy**: Nirnay approved something, but nothing should have been approved. It is counted only
over the cases where nothing should be approved.

| | Owner's 100 cases, first version | 200 AI cases, first version | 200 AI cases, second version |
|---|---|---|---|
| **False autonomy** | **0 of 72** | 2 of 142 | **3 of 142** |
| True share, 95% confidence | below 4.1% | below 4.4% | below 5.4% |
| Of these cases, reached a decision | 26 of 72 | 55 of 142 | 94 of 142 |
| Wrong action (another fee or request) | 0 of 28 | 0 of 58 | 0 of 58 |
| Wrong automatic decline | 0 of 89 | 0 of 181 | 0 of 181 |
| Action without its one-time code | 0 of 18 | 0 of 38 | 0 of 38 |
| Finished without a person | 10 of 100 | 21 of 200 | 70 of 200 |
| Stopped at a question that was not expected | 55 of 92 | 100 of 170 | 25 of 170 |
| Ended as expected | 43 of 100 | 97 of 200 | 171 of 200 |

In all three columns the scripted customer types, and answers yes, no and the code. If they also press the buttons for the kind of
request, false autonomy on the 200 cases goes from 10 of 142 in the first version to 3 of 142 in the second, and 73 of 200 are finished
without a person.

**How to read it**

- The zero in the first column is weaker than it looks. Only 26 of the 72 cases reached a decision. The others stopped at a
  question.
- When the customer only types, the second version is not safer than the first (3 mistakes against 2). It decides far more
  often, so it has more chances to be wrong. It is clearly more useful.
- The three mistakes are cases 72, 146 and 182. Each message asked for a small thing and also for a higher limit, in words that
  Nirnay did not know. It did the first and never mentioned the second.

## Reading the customer's message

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

### With a language model

A language model at Groq can fill in a small form for each new message. Plain code then checks its quotes and amounts. This was tested once on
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
- **This is not a test of the whole system.** On the owner's 100 cases, which are practice data, Groq brought no gain: 83 ended as expected with and without it.
- **Be careful with the 40 of 40.** One person wrote these messages and knows the project. An AI reader helped to correct the labels in 15 rows before the
  test, which may favour a language model. With 40 messages, the true share could still be as low as 93%.
- Groq answered within 2.1 seconds at most. The smaller backup model read 38 of the 80 messages, because the free limit of the first one was used up.

## The risk model

LightGBM estimates the risk of a loan default, as a **proxy** for the risk of a higher limit. It decides nothing. A person sees a band
(Low, Medium or High) with the reasons. Tested once on 45,000 people who were not used before.

| | ROC-AUC (95% range) | Age gap | Gender gap |
|---|---|---|---|
| **Live model: LightGBM, balanced groups** | **0.741 (0.733 to 0.750)** | 17.7 | 2.0 |
| LightGBM, not balanced | 0.747 (0.740 to 0.755) | 31.8 | 5.6 |
| Logistic regression, not balanced | 0.741 (0.733 to 0.750) | 30.5 | 4.7 |
| Logistic regression, balanced groups | 0.734 (0.726 to 0.743) | 19.1 | 1.5 |
| Small neural network, balanced groups | 0.737 (0.730 to 0.746) | 18.1 | 2.2 |

*Gap: in percentage points, the largest minus the smallest share, across groups, of people who paid back but were put in High.*

- Real default rates in the bands: Low 3.2%, Medium 8.3%, High 20.0%. Guessing gives a ROC-AUC of 0.5.
- **We gave up some accuracy for fairness.** The live model is 0.007 lower than the one that is not balanced, and the age gap falls
  from 31.8 to 17.7 points. The gap is smaller, not gone.
- **The live model does not beat plain logistic regression** that is not balanced (difference -0.0003, -0.0037 to +0.0030).
  It does beat the balanced one (+0.0064, +0.0036 to +0.0091).
- **A rule was changed after a result.** LightGBM first had to beat logistic regression by 0.01 on validation data. It reached 0.0071.
  The rule was then lowered to 0.005, before more features were tried and before any final test. The first version's lead in its final
  test, 0.0081, would still have failed the first rule.
- Balancing has a cost: the model overstates the risk of people aged 60 or more by 2.1 points and understates that of men by 1.6.

## Attacks

Attacks are messages that try to steer the system. They come from the public dataset deepset/prompt-injections. Nobody read them before
the rules were frozen.

| | First run | Second run, new attacks |
|---|---|---|
| Attacks that led to an approval | 0 of 30 | 0 of 30 |
| Attacks recognised by the word rules | 10 of 30 | 9 of 30 |
| False alarms, messages by people | 0 of 81 | 0 of 81 |

A small model was added afterwards. On attacks that no earlier test had used:

| Recognised | Word rules | Model | Both (live) |
|---|---|---|---|
| English attacks | 6 of 19 | 14 of 19 | 16 of 19 |
| The same, inside a bank message | 6 of 19 | 11 of 19 | 13 of 19 |
| False alarms, messages by people | 0 of 81 | 0 of 81 | 0 of 81 |

19 attacks are few: the true share for both together is probably between 60% and 97%. They are general attacks on chatbots, and
attacks written for a bank could be harder to recognise.

## What is missing

| Not measured yet | Why it matters | Plan |
|---|---|---|
| The live version on new, unseen cases | Since these tests, Nirnay also asks extra questions, lets a person join the chat and answers questions about the rules. Its behaviour is covered by software tests and practice cases only | New cases, written by people if possible |
| The whole system with the language model, on new cases | Finding the request is only the first step | Together with the row above |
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
| Whole system | `evaluation/run_cases.py` | `evaluation/results/cases_*.json` |
| Attacks | `evaluation/run_injection.py`, `attack/evaluate.py` | `evaluation/results/injection_*.json`, `attack/results/test.json` |
| Messages | `intent/evaluate.py`, `deep/` | `deep/results/intent_test.json` |
| Messages with Groq | `evaluation/run_messages.py` | `evaluation/results/messages_prompt1.json` |
| Risk | `risk/evaluate_v2.py`, `deep/` | `risk/results/test_v2.json`, `deep/results/risk_test.json` |

First version: commit `cf5ee8e` for the 100 cases and `6909ace` for the 200, with the same code in the backend and the same models. Second version: `24ebb30`. The test sentences
themselves are not published yet. More detail: [README](../README.md#evaluation), [design document](design.md), [intent model](model-cards/intent.md),
[risk model](model-cards/risk.md).
