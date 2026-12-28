"""Tests for the reasons. Made-up customers only, no dataset needed.

    python risk/test_explain.py
"""

import explain
from explain import MADE_UP, SMALLEST, RiskModel


def sentences(result):
    return [*result["raises"], *result["lowers"]]


def test_empty_customer():
    for version in explain.FILES:
        result = RiskModel(version).explain({})
        assert 0 < result["probability"] < 1
        assert "No credit bureau record" not in sentences(result)  # unknown is not the same as none


def test_every_fact_can_be_unknown():
    for fact in [*explain.FACTS, "no_bureau", "no_earlier"]:
        text = explain.say(fact, {})
        assert "not known" in text or text == "No external credit score is available"
        assert explain.say(fact, {f: float("nan") for f in explain.FACT_OF}) == text


def test_only_bureau_flag_and_income():
    customer = {"has_bureau_record": 1, "AMT_INCOME_TOTAL": 100000}
    for version in explain.FILES:
        RiskModel(version).explain(customer)
    assert explain.say("history", customer) == "Length of the bureau record is not known"
    assert explain.say("income", customer) == "Yearly income is 100,000"


def test_any_single_value_can_be_missing():
    model = RiskModel()
    for name in MADE_UP:
        model.explain({k: v for k, v in MADE_UP.items() if k != name})


def test_small_reasons_are_hidden():
    model = RiskModel()
    parts = model.explain(MADE_UP)["parts"]
    big = [f for f in parts if abs(parts[f]) >= SMALLEST]
    assert 0 < len(sentences(model.explain(MADE_UP))) <= len(big)


def test_nothing_stands_out():
    model, before = RiskModel(), explain.SMALLEST
    explain.SMALLEST = 100  # nothing can be this big
    try:
        result = model.explain(MADE_UP)
    finally:
        explain.SMALLEST = before
    assert sentences(result) == [] and result["note"] == "No single fact stands out"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("PASS", name)
