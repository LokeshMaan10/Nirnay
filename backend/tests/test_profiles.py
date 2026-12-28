"""The invented demo customers: the inputs of the risk model must agree with each other."""

import re

import pytest

from app import ml, profiles
from app.extract import kinds_in
from app.ml import risk

EVERY = pytest.mark.parametrize("key", profiles.PROFILES)


@EVERY
def test_derived_inputs_agree(key):
    f = profiles.PROFILES[key].risk
    scores = [f[k] for k in ("EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3") if k in f]
    assert f["external_average"] == pytest.approx(sum(scores) / len(scores))
    assert (f["external_lowest"], f["external_highest"]) == (min(scores), max(scores))
    assert f["external_missing"] == 3 - len(scores)
    if f["has_bureau_record"]:
        assert f["debt_to_credit"] == pytest.approx(f["total_debt"] / f["total_credit"])
        assert f["debt_to_income"] == pytest.approx(f["total_debt"] / f["AMT_INCOME_TOTAL"])
        closed = f["bureau_loans"] - f["bureau_active_loans"]
        assert f["closed_share"] == pytest.approx(closed / f["bureau_loans"])
        assert f["active_cards"] <= f["cards"] <= f["bureau_loans"]
        assert f["loans_last_year"] <= f["bureau_loans"]
        assert (f["loans_last_year"] > 0) == (f["years_since_newest_loan"] <= 1)
        assert f["years_since_newest_loan"] <= f["years_since_oldest_loan"]
        assert f["loan_types"] <= f["bureau_loans"]
    if f["has_earlier_application"]:
        shares = f["approved_share"] + f["refused_share"] + f["cancelled_share"]
        assert shares == pytest.approx(1)
        assert min(f["approved_share"], f["refused_share"], f["cancelled_share"]) >= 0
        assert f["applications_last_year"] <= f["earlier_applications"]
        assert (f["applications_last_year"] > 0) == (f["years_since_latest_application"] <= 1)
        assert f["latest_refused"] <= f["refused_share"] * f["earlier_applications"]


@EVERY
def test_every_input_is_one_the_model_knows(key):
    ml.load_models()
    assert set(profiles.PROFILES[key].risk) <= set(risk._model.features)


def test_the_profiles_show_all_three_bands():
    ml.load_models()
    assert {risk.score(p.risk).band for p in profiles.PROFILES.values()} == {
        "Low",
        "Medium",
        "High",
    }


def test_there_are_eight_and_every_fee_can_be_recognised():
    assert len(profiles.PROFILES) == 8
    assert all(kinds_in(fee.kind) for p in profiles.PROFILES.values() for fee in p.fees)


def test_labels_are_not_names():
    for key in profiles.PROFILES:
        assert re.match(r"Demo customer \d: an? |Demo customer \d: two ", profiles.full_label(key))
