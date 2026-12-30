# Model card: risk model

**What it is.** A LightGBM model that estimates how likely a customer is to default on a loan. It gives a
probability, a band (Low, Medium, High) and its main reasons in plain words.
Files: `models/risk_v2.txt`, `models/risk_v2.json` (live), `models/risk.txt`, `models/risk.json` (version 1). Date: 28 December 2026.

There are two versions. **Version 2 is the live choice**, described at the end. The project owner accepted a small loss
in ranking for smaller gaps between age and gender groups. Version 2 does not beat plain logistic regression, and its
risk is off for people aged 60 or more (too high) and for men (too low). The sections up to "Limits" are about version 1.

**What it is for.** Decision support. When a customer asks for a higher credit limit, a human reviewer sees the
score and the reasons, and the queue is ordered by it. The reviewer decides.

**What it must not be used for**
- Approving or declining anything without a human
- Real lending, or as a credit score
- Telling a customer *why* they would default: the reasons describe the model, not the person
- Any use where age or gender groups must be treated equally, without fixing the gaps below first

## Data

Anonymised public data from Kaggle's
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk), taken from an unofficial
Hugging Face mirror: 307,511 loan applicants, 8.07% with repayment difficulties. It measures **loan default**, so it is
only a **proxy** for the risk of a higher card limit.

- Split before any analysis: 215,257 train, 46,127 validation, 46,127 test. 200 demo customers were taken out of the
  test part and never scored, leaving 45,927.
- 45 features: external credit scores, income, time in job, credit bureau history and earlier applications.
- Left out on purpose: gender, age, education, car, phone change, family status, housing, region ratings and data
  about the customer's social circle.

## Scores (45,927 test customers, one run)

| Model | ROC-AUC (95% range) | PR-AUC (95% range) |
|---|---|---|
| Guessing | 0.500 | 0.081 |
| Logistic regression | 0.745 (0.737 to 0.753) | 0.229 (0.217 to 0.242) |
| **LightGBM (version 1)** | **0.753 (0.745 to 0.761)** | **0.240 (0.228 to 0.253)** |

- LightGBM's lead over logistic regression: 0.0081 ROC-AUC (0.0058 to 0.0104). Small but reliable.
- **A rule was changed after a result.** The first rule asked for a lead of 0.01 on validation. LightGBM reached 0.0071, and the
  rule was lowered to 0.005 before more features were tried. The final lead would still have failed the first rule.
- Combining it with other models did not help: a stack of three scored 0.7528 against 0.7529.
- Calibration: in 10 equal groups, the average prediction is at most 0.61 percentage points from the real default rate.

| Band | Share of people | Real default rate |
|---|---|---|
| Low | 50.5% | 2.99% |
| Medium | 29.4% | 7.98% |
| High | 20.1% | 21.00% |

Even in High, about four in five people did not default.

## Fairness

**Leaving out gender and age did not make the model neutral.** Other facts, such as years in the job, can still carry age.

| Group | People | Real default rate | Average prediction | ROC-AUC | Did not default, but put in High |
|---|---|---|---|---|---|
| Women | 30,297 | 7.0% | 7.5% | 0.752 | 15.1% |
| Men | 15,630 | 10.2% | 9.2% | 0.743 | 21.6% |
| Age 20-29 | 6,688 | 10.9% | 12.8% | 0.742 | **37.1%** |
| Age 30-39 | 12,437 | 9.8% | 8.9% | 0.752 | 20.1% |
| Age 40-49 | 11,301 | 7.5% | 7.2% | 0.759 | 13.7% |
| Age 50-59 | 10,128 | 6.5% | 6.4% | 0.735 | 11.2% |
| Age 60+ | 5,373 | 4.8% | 5.1% | 0.702 | **6.3%** |

- A reliable customer in their twenties is about six times as likely to be put in High as one aged 60 or more.
- Part of the gap follows real differences in default rate, but not all: risk is **overstated** for people in their
  twenties (12.8% predicted, 10.9% real) and **understated** for men (9.2% predicted, 10.2% real).
- The model ranks people aged 60 or more least well (ROC-AUC 0.702).
- In version 1 the gaps are reported, not fixed. They are a reason why the band may only order the queue.

## Limits

- The external credit scores matter most, and we don't know how they were made. Without them ROC-AUC on validation
  falls from 0.753 to 0.701.
- The people in the data had applied for a loan at one lender. Card customers may differ.
- The data has no calendar dates we use, so nothing is known about how the model holds up over time.
- All reported scores come from data with the same source as the training data.

## Version 2 (live): rebalanced by age and gender

Files: `models/risk_v2.txt`, `models/risk_v2.json`. Same features and settings. The training rows were weighted so that
every age and gender group has the same default rate. Age and gender are used only to calculate those weights and to
check the gaps. They are not features and are not needed to score anyone.

Tested once on 45,000 people that none of the models below was trained on:

| Model | ROC-AUC (95% range) | Defaults caught in High | Age gap | Gender gap |
|---|---|---|---|---|
| LightGBM without weights | 0.747 (0.740 to 0.755) | 50.8% | 31.8 points | 5.6 points |
| **LightGBM with weights (version 2)** | **0.741 (0.733 to 0.750)** | **49.3%** | **17.7 points** | **2.0 points** |
| Logistic regression without weights | 0.741 (0.733 to 0.750) | 50.0% | 30.5 points | 4.7 points |
| Logistic regression with weights | 0.734 (0.726 to 0.743) | 49.3% | 19.1 points | 1.5 points |

*Gap: the largest minus the smallest share, across groups, of people who did not default but were put in High.*

**What it costs**
- 0.0065 ROC-AUC (0.0042 to 0.0087) and 1.5 points of the defaults caught in High.
- **It does not beat plain logistic regression** (difference -0.0003, range -0.0037 to +0.0030).
- Risk is **overstated for people aged 60 or more** by 2.1 points (7.2% predicted, 5.0% real) and for ages 50-59 by 1.0.
- Risk is **understated for men** by 1.6 points (8.4% predicted, 10.0% real) and for ages 30-39 by 1.3.

**What to keep in mind**
- The gaps are smaller, not gone: 30.8% of people in their twenties who did not default are still put in High.
- Part of the smaller gap comes from marking **more** older people High, not only fewer young ones: for people aged 60 or
  more who did not default, the share rises from 6.5% to 14.7%.
- The 45,000 test people were part of the training rows when the settings were chosen for version 1. The models here
  never trained on them, but the settings were picked partly with their help.
