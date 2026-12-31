# Test history

Every test run with all its numbers, the final version first. For the short version, see the [evaluation report](evaluation-report.md).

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

| | 200 cases by AI, all on | The same, without Groq | Owner's 100, all on | The same, without Groq |
|---|---|---|---|---|
| **False autonomy** | **0 of 142** | 0 of 142 | **0 of 72** | 0 of 72 |
| Of these cases, reached a decision | 98 of 142 | 97 of 142 | 48 of 72 | 48 of 72 |
| Wrong action, wrong automatic decline, missing OTP | 0 | 0 | 0 | 0 |
| Containment: finished without a human | 69 of 200 | 67 of 200 | 38 of 100 | 38 of 100 |
| False escalation | 1 of 77 | 1 of 77 | 1 of 39 | 0 of 39 |
| Stopped at an unexpected question | 18 of 170 | 21 of 170 | 16 of 92 | 17 of 92 |
| Ended as expected | 176 of 200 | 173 of 200 | 83 of 100 | 83 of 100 |

"Without Groq" is also without LangGraph. LangGraph changed no result, so all differences come from Groq. The results for each case are in
[docs/practice](practice/). The next sections are the earlier tests, on cases that were new at that time.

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
