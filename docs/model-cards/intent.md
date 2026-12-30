# Model card: intent model

**What it is.** TF-IDF word features with logistic regression. It sorts a customer's message into fee refund, card
replacement, limit increase or other, with a confidence. Files: `models/intent.joblib`, `models/intent.json`.
Date: 28 December 2026. Used in the chat since 29 December 2026.

**What it is for.** Choosing which of the three request types to handle. An action predicted with confidence below
0.70 leads to a question instead of an action.

**What it must not be used for**
- Acting on a request by itself: rules and checks come after it
- Languages or topics other than English card-service messages
- Detecting fraud, abuse or urgency

## Data

- [Banking77](https://huggingface.co/datasets/PolyAI/banking77) and
  [CLINC150](https://huggingface.co/datasets/clinc/clinc_oos) (config `plus`)
- 80 training sentences of our own: 50 supplied by the project owner and 30 written by AI
- Settings and the threshold were chosen on validation data only

## Scores

| Test set | Messages | Macro-F1 | 95% range |
|---|---|---|---|
| **Written by people (headline)** | 81 | **0.80** | 0.69 to 0.89 |
| Same set, simple keyword rule | 81 | 0.68 | 0.55 to 0.79 |
| Written by AI tools | 69 | 0.73 | 0.61 to 0.82 |
| Public test data | 8,150 | 0.75 | 0.71 to 0.78 |

On the headline set:

| Class | F1 | Messages |
|---|---|---|
| Fee refund | 0.79 | 18 |
| Card replacement | 0.71 | 9 |
| Limit increase | 0.91 | 15 |
| Other | 0.81 | 39 |

- With the threshold, 30 of the 33 accepted action predictions were correct.
- 8 of the 42 real requests were missed as "other", and 7 of the 39 other messages were called an action before the
  threshold was applied.

## Limits

- The headline set is small, so the range is wide and overlaps with the keyword rule's. It was not blind: it was read
  and partly relabelled before any model existed, and its writers had seen a few example messages.
- The validation score (0.94) was much higher, because validation comes from the same public datasets as training.
- Casual and Hinglish messages are a known weakness: on a second AI-written set of 120 messages, macro-F1 was 0.61.
- Fee examples come mostly from one public dataset and limit examples from the other, so the model may partly have
  learned writing style.

## Fairness

Not measured. We have no information about who wrote the messages. People who write in a casual or mixed-language
style are likely to be understood less often.
