# Models

The live models, the ones we only compared, and the data. For the short version, see the [evaluation report](evaluation-report.md).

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

More detail: [model card](model-cards/intent.md).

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

See the notebooks for [version 1](../risk/01_results.ipynb) and [version 2](../risk/02_version_2.ipynb),
and the [model card](model-cards/risk.md) for limits.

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
