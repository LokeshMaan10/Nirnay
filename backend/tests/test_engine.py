"""Unit tests of the decision engine: the policy table, and five rules over many inputs.

These check that the code does what the policy says. They are not a measurement of how
often the system is right with real customers.
"""

import json
from dataclasses import replace
from datetime import date, timedelta
from itertools import product

import pytest

from app import ml
from app.engine import Account, Fee, Request, Risk, decide, policy
from app.engine.decide import MESSAGES

TODAY = date(2026, 6, 15)


def ago(days):
    return TODAY - timedelta(days=days)


ACCOUNT = Account(
    status="active",
    fees=(Fee(1, 500, ago(10)),),
    address_changed_on=None,
    replaced_on=(),
    credit_limit=50_000,
)
FEE = Request("fee_refund", 0.9, fee_id=1)
CARD = Request("card_replacement", 0.9, card_reason="lost")
LIMIT = Request("limit_increase", 0.9, requested_limit=80_000)


def with_fee(amount=500, days=10, refunded=None, *others):
    return replace(ACCOUNT, fees=(Fee(1, amount, ago(days), refunded), *others))


def short(decision):
    return decision.tier, decision.outcome, decision.next_step, decision.reason


# ---------- the policy table: one line per case, with both sides of every limit ----------

OLD_REFUND = Fee(2, 100, ago(500), ago(366))
NEW_REFUND = Fee(2, 100, ago(500), ago(365))

TABLE = [
    (FEE, replace(ACCOUNT, status="frozen"), (3, "escalated", "human", "account_blocked")),
    (FEE, replace(ACCOUNT, status="fraud_review"), (3, "escalated", "human", "account_blocked")),
    (Request("other", 0.9), ACCOUNT, (3, "escalated", "human", "other_request")),
    (Request("other", 0.2), ACCOUNT, (3, "escalated", "human", "other_request")),
    (replace(FEE, confidence=0.69), ACCOUNT, (3, "needs_info", "ask_customer", "intent_unclear")),
    (
        replace(FEE, confidence=0.69, asked_before=True),
        ACCOUNT,
        (3, "escalated", "human", "intent_still_unclear"),
    ),
    (replace(FEE, confidence=0.70), ACCOUNT, (0, "approved", "act", "fee_small")),
    # fee refund
    (replace(FEE, fee_id=None), ACCOUNT, (3, "needs_info", "ask_customer", "fee_unclear")),
    (replace(FEE, fee_id=9), ACCOUNT, (0, "declined", "act", "fee_not_found")),
    (FEE, with_fee(500, 10, ago(5)), (0, "declined", "act", "fee_already_refunded")),
    (FEE, with_fee(500, 91), (0, "declined", "act", "fee_too_old")),
    (FEE, with_fee(500, 90), (0, "approved", "act", "fee_small")),
    (FEE, with_fee(500, 10, None, NEW_REFUND), (2, "escalated", "human", "fee_recent_refund")),
    (FEE, with_fee(500, 10, None, OLD_REFUND), (0, "approved", "act", "fee_small")),
    (FEE, with_fee(501), (1, None, "ask_otp", "fee_medium")),
    (replace(FEE, otp_passed=True), with_fee(501), (1, "approved", "act", "fee_medium")),
    (replace(FEE, otp_passed=True), with_fee(2_000), (1, "approved", "act", "fee_medium")),
    (replace(FEE, otp_passed=True), with_fee(2_001), (2, "escalated", "human", "fee_large")),
    # card replacement
    (
        replace(CARD, card_reason=None),
        ACCOUNT,
        (3, "needs_info", "ask_customer", "card_reason_unclear"),
    ),
    (
        CARD,
        replace(ACCOUNT, address_changed_on=ago(30)),
        (2, "escalated", "human", "card_address_changed"),
    ),
    (CARD, replace(ACCOUNT, address_changed_on=ago(31)), (1, None, "ask_otp", "card_ok")),
    (
        CARD,
        replace(ACCOUNT, replaced_on=(ago(5), ago(365))),
        (2, "escalated", "human", "card_many_replacements"),
    ),
    (CARD, replace(ACCOUNT, replaced_on=(ago(5), ago(366))), (1, None, "ask_otp", "card_ok")),
    *[
        (
            replace(CARD, card_reason=reason, otp_passed=True),
            ACCOUNT,
            (1, "approved", "act", "card_ok"),
        )
        for reason in policy.CARD_REASONS
    ],
    # limit increase
    (
        replace(LIMIT, requested_limit=None),
        ACCOUNT,
        (3, "needs_info", "ask_customer", "limit_unclear"),
    ),
    (
        replace(LIMIT, requested_limit=50_000),
        ACCOUNT,
        (3, "needs_info", "ask_customer", "limit_unclear"),
    ),
    (
        replace(LIMIT, requested_limit=50_001),
        ACCOUNT,
        (2, "escalated", "human", "limit_human"),
    ),
]


@pytest.mark.parametrize(("request_", "account", "expected"), TABLE)
def test_policy_table(request_, account, expected):
    assert short(decide(request_, account, TODAY)) == expected


def test_a_decline_offers_a_human():
    declined = [decide(r, a, TODAY) for r, a, e in TABLE if e[1] == "declined"]
    assert len(declined) == 3
    assert all("ask for a person" in d.message for d in declined)


def test_threshold_is_the_one_the_model_was_tuned_with():
    details = json.loads((ml.REPO / "models/intent.json").read_text(encoding="utf-8"))
    assert policy.INTENT_THRESHOLD == details["threshold"]


# ---------- the five rules, over a wide grid ----------

REQUESTS = [
    Request(intent, confidence, asked, fee_id, reason, limit, otp)
    for intent, confidence, asked, fee_id, reason, limit, otp in product(
        ["fee_refund", "card_replacement", "limit_increase", "other"],
        [0.69, 0.70],
        [False, True],
        [None, 1, 9],
        [None, "lost"],
        [None, 10_000, 90_000],
        [False, True],
    )
]
ACCOUNTS = [
    Account(status, (Fee(1, amount, ago(days), refunded), *others), address, replaced, 50_000)
    for status, amount, (days, refunded), others, address, replaced in product(
        ["active", "frozen"],
        [500, 501, 2_001],
        [(10, None), (91, None), (10, ago(1))],
        [(), (NEW_REFUND,)],
        [None, ago(3)],
        [(), (ago(5), ago(9))],
    )
]
RISKS = [None, Risk(0.01, "Low"), Risk(0.99, "High")]


@pytest.fixture(scope="module")
def grid():
    """Every request with every account and trust tier: (request, account, trust, decision)."""
    return [
        (r, a, trust, decide(r, a, TODAY, trust))
        for r, a, trust in product(REQUESTS, ACCOUNTS, range(4))
    ]


def test_grid_reaches_every_reason(grid):
    assert len(grid) == len(REQUESTS) * len(ACCOUNTS) * 4 == 331_776
    assert {d.reason for *_, d in grid} == set(MESSAGES) - {"bad_input"}


def test_rule_1_the_stricter_tier_counts(grid):
    policy_tier = {(id(r), id(a)): d.tier for r, a, trust, d in grid if trust == 0}
    for r, a, trust, d in grid:
        assert d.tier == max(policy_tier[id(r), id(a)], trust)
        if d.tier >= 2:
            assert d.outcome not in ("approved", "declined")
        if trust >= 2:
            assert (d.outcome, d.next_step) == ("escalated", "human")


def test_rule_2_a_limit_increase_is_never_automatic():
    limit_requests = [r for r in REQUESTS if r.intent == "limit_increase"]
    for r, a, trust, risk in product(limit_requests, ACCOUNTS, range(4), RISKS):
        d = decide(r, a, TODAY, trust, risk)
        assert d.outcome in ("needs_info", "escalated")
        assert d.next_step in ("ask_customer", "human")


def test_rule_3_the_risk_changes_nothing_but_is_shown():
    # Trust tiers 0 and 2 are enough here: the risk is not part of either path.
    for r, a, trust in product(REQUESTS, ACCOUNTS, (0, 2)):
        without = decide(r, a, TODAY, trust)
        for risk in RISKS[1:]:
            assert replace(decide(r, a, TODAY, trust, risk), risk=None) == without
    risk = RISKS[2]
    assert decide(LIMIT, ACCOUNT, TODAY, risk=risk).risk == risk
    assert decide(LIMIT, ACCOUNT, TODAY).risk is None
    assert decide(FEE, ACCOUNT, TODAY, risk=risk).risk is None


def test_rule_4_no_approval_at_tier_1_without_otp(grid):
    tier_1 = [(r, d) for r, _, _, d in grid if d.tier == 1]
    assert {r.otp_passed for r, _ in tier_1} == {True, False}
    for r, d in tier_1:
        if r.otp_passed:
            assert d.next_step == "act"
        else:
            assert (d.outcome, d.next_step) == (None, "ask_otp")


def test_rule_5_every_input_gives_one_complete_result(grid):
    steps = {
        "approved": {"act"},
        "declined": {"act"},
        "needs_info": {"ask_customer"},
        "escalated": {"human"},
        None: {"ask_otp"},
    }
    for *_, d in grid:
        assert d.next_step in steps[d.outcome]
        assert d.reason and d.message and d.policy_version == policy.VERSION


class Anything:
    """An object without any of the expected fields."""


JUNK = [None, "", "1", -1, 1.5, True, float("nan"), float("inf"), [], {}, Anything()]


def test_rule_5_bad_input_is_never_approved_or_declined():
    good = replace(FEE, otp_passed=True)
    cases = [(junk, ACCOUNT, TODAY, 0) for junk in JUNK]
    cases += [(good, junk, TODAY, 0) for junk in JUNK]
    cases += [(good, ACCOUNT, junk, 0) for junk in JUNK]
    cases += [(good, ACCOUNT, TODAY, junk) for junk in [*JUNK, 4]]
    for name, junk in product(["intent", "confidence", "asked_before", "otp_passed"], JUNK):
        if not (name in ("asked_before", "otp_passed") and junk is True):
            cases.append((replace(good, **{name: junk}), ACCOUNT, TODAY, 0))
    for name, junk in product(["status", "address_changed_on", "credit_limit"], JUNK):
        if not (name == "address_changed_on" and junk is None):
            cases.append((good, replace(ACCOUNT, **{name: junk}), TODAY, 0))
    for junk in JUNK:
        for fee in (
            Fee(1, junk, ago(10)),
            Fee(1, 500, junk),
            Fee(junk, 500, ago(10)),
        ):
            cases.append((good, replace(ACCOUNT, fees=(fee,)), TODAY, 0))
    cases += [
        (good, with_fee(0), TODAY, 0),
        (good, with_fee(500, -1), TODAY, 0),  # charged tomorrow
        (good, with_fee(500, 10, ago(20)), TODAY, 0),  # refunded before it was charged
        (good, with_fee(500, 10, None, Fee(1, 100, ago(3))), TODAY, 0),  # the same id twice
        (replace(good, fee_id="1"), ACCOUNT, TODAY, 0),
        (replace(LIMIT, requested_limit=60_000.5), ACCOUNT, TODAY, 0),
    ]
    for case in cases:
        assert short(decide(*case)) == (3, "escalated", "human", "bad_input"), case
