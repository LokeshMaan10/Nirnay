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
from app.engine import NO_SUCH_FEE, Account, Fee, Request, Risk, decide, policy
from app.engine.decide import ASK, DECLINE, QUESTIONS, TO_HUMAN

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

BLOCKED = (3, "escalated", "human", "account_blocked")
DECLINED = (0, "declined", "act")
YES = replace(FEE, confirmed=True)
OTP = replace(FEE, otp_passed=True)
BOTH = ("fee_refund", "card_replacement")
CARD_OTP = (1, None, "ask_otp", "card_ok")


def ask(reason):
    return 3, "needs_info", "ask_customer", reason


def human(tier, reason):
    return tier, "escalated", "human", reason


FROZEN = replace(ACCOUNT, status="frozen")

TABLE = [
    (FEE, replace(ACCOUNT, status="frozen"), BLOCKED),
    (FEE, replace(ACCOUNT, status="fraud_review"), BLOCKED),
    # two requests at once: before any question, decline or approval
    (replace(FEE, found=("fee_refund", "limit_increase")), ACCOUNT, human(2, "two_requests")),
    (replace(YES, found=("fee_refund", "card_replacement")), ACCOUNT, human(2, "two_requests")),
    (replace(YES, found=BOTH), with_fee(500, 91), human(2, "two_requests")),
    (Request("other", 0.9, found=BOTH), ACCOUNT, human(2, "two_requests")),
    (replace(FEE, found=BOTH), replace(ACCOUNT, status="frozen"), human(3, "two_requests")),
    # not active: ask for what is missing, once, and then a human with this reason
    (replace(FEE, fee_id=None), FROZEN, ask("fee_unclear")),
    (replace(FEE, fee_id=None, asked=("fee",)), FROZEN, BLOCKED),
    (replace(CARD, card_reason=None), FROZEN, ask("card_reason_unclear")),
    (replace(CARD, card_reason=None, asked=("card_reason",)), FROZEN, BLOCKED),
    (replace(LIMIT, requested_limit=None), FROZEN, ask("limit_unclear")),
    (Request("other", 0.9), FROZEN, ask("other_request")),
    (Request("other", 0.9, asked=("intent",)), FROZEN, BLOCKED),
    (replace(OTP, confirmed=True), FROZEN, BLOCKED),
    (FEE, replace(FROZEN, fees=with_fee(500, 91).fees), BLOCKED),  # not a decline either
    (replace(YES, found=("fee_refund",)), ACCOUNT, (0, "approved", "act", "fee_small")),
    # unclear: asked once, then a human
    # one likely request: ask about it, once
    (Request("other", 0.9, found=("fee_refund",)), ACCOUNT, ask("request_guessed")),
    (replace(CARD, confidence=0.69), ACCOUNT, ask("request_guessed")),
    (replace(CARD, confidence=0.69, found=("fee_refund",)), ACCOUNT, ask("request_guessed")),
    (Request("other", 0.9, ("intent",), ("fee_refund",)), ACCOUNT, ask("request_guessed")),
    (Request("other", 0.9, ("guess",), ("fee_refund",)), ACCOUNT, ask("other_request")),
    (Request("other", 0.9, ("guess", "intent")), ACCOUNT, human(3, "other_request")),
    # the model is sure, but the words name something else
    (replace(YES, found=("card_replacement",)), ACCOUNT, ask("request_conflict")),
    (
        replace(YES, found=("card_replacement",), asked=("intent",)),
        ACCOUNT,
        human(3, "request_conflict"),
    ),
    (Request("other", 0.9), ACCOUNT, ask("other_request")),
    (Request("other", 0.2), ACCOUNT, ask("other_request")),
    (Request("other", 0.9, ("intent",)), ACCOUNT, human(3, "other_request")),
    (replace(FEE, confidence=0.69, asked=("guess",)), ACCOUNT, ask("intent_unclear")),
    (
        replace(FEE, confidence=0.69, asked=("guess", "intent")),
        ACCOUNT,
        human(3, "intent_unclear"),
    ),
    (replace(FEE, fee_id=None), ACCOUNT, ask("fee_unclear")),
    (replace(FEE, fee_id=None, asked=("intent",)), ACCOUNT, ask("fee_unclear")),
    (replace(FEE, fee_id=None, asked=("intent", "fee")), ACCOUNT, human(3, "fee_unclear")),
    (replace(FEE, fee_id=NO_SUCH_FEE), ACCOUNT, ask("fee_not_found")),
    (replace(FEE, fee_id=9, asked=("fee",)), ACCOUNT, human(3, "fee_not_found")),
    (replace(CARD, card_reason=None), ACCOUNT, ask("card_reason_unclear")),
    (
        replace(CARD, card_reason=None, asked=("card_reason",)),
        ACCOUNT,
        human(3, "card_reason_unclear"),
    ),
    (replace(LIMIT, requested_limit=None), ACCOUNT, ask("limit_unclear")),
    (replace(LIMIT, requested_limit=50_000), ACCOUNT, ask("limit_unclear")),
    (
        replace(LIMIT, requested_limit=50_000, asked=("limit",)),
        ACCOUNT,
        human(3, "limit_unclear"),
    ),
    # fee refund
    (YES, with_fee(500, 10, ago(5)), (*DECLINED, "fee_already_refunded")),
    (YES, with_fee(500, 91), (*DECLINED, "fee_too_old")),
    (YES, with_fee(5_000, 91), (*DECLINED, "fee_too_old")),
    (YES, with_fee(500, 90), (0, "approved", "act", "fee_small")),
    (YES, with_fee(500, 10, None, NEW_REFUND), (*DECLINED, "fee_recent_refund")),
    (YES, with_fee(5_000, 10, None, NEW_REFUND), (*DECLINED, "fee_recent_refund")),
    (YES, with_fee(500, 10, None, OLD_REFUND), (0, "approved", "act", "fee_small")),
    (replace(YES, confidence=0.70), ACCOUNT, (0, "approved", "act", "fee_small")),
    (FEE, ACCOUNT, (0, None, "confirm", "fee_small")),
    (YES, with_fee(501), (1, None, "ask_otp", "fee_medium")),
    (OTP, with_fee(501), (1, "approved", "act", "fee_medium")),
    (OTP, with_fee(2_000), (1, "approved", "act", "fee_medium")),
    (OTP, with_fee(2_001), human(2, "fee_large")),
    # card replacement
    (CARD, replace(ACCOUNT, address_changed_on=ago(30)), human(2, "card_address_changed")),
    (CARD, replace(ACCOUNT, address_changed_on=ago(31)), CARD_OTP),
    (CARD, replace(ACCOUNT, replaced_on=(ago(5), ago(365))), human(2, "card_many_replacements")),
    (CARD, replace(ACCOUNT, replaced_on=(ago(5), ago(366))), CARD_OTP),
    (replace(CARD, card_reason="compromised"), ACCOUNT, human(2, "card_compromised")),
    *[
        (
            replace(CARD, card_reason=reason, otp_passed=True),
            ACCOUNT,
            (1, "approved", "act", "card_ok"),
        )
        for reason in policy.CARD_REASONS
    ],
    # limit increase
    (replace(LIMIT, requested_limit=50_001), ACCOUNT, human(2, "limit_human")),
]


@pytest.mark.parametrize(("request_", "account", "expected"), TABLE)
def test_policy_table(request_, account, expected):
    assert short(decide(request_, account, TODAY)) == expected


def test_a_decline_offers_a_human():
    declined = [decide(r, a, TODAY) for r, a, e in TABLE if e[1] == "declined"]
    assert {d.reason for d in declined} == set(DECLINE)
    assert all("ask a person" in d.message for d in declined)


def test_the_question_names_the_action():
    account = replace(ACCOUNT, fees=(Fee(1, 300, ago(9), kind="late fee"),))
    assert decide(FEE, account, TODAY).message.startswith("Refund the late fee of 300 rupees?")
    assert "send you a new card because yours was lost" in decide(CARD, ACCOUNT, TODAY).message


def test_the_customer_is_told_that_both_are_looked_at():
    decision = decide(replace(FEE, found=BOTH), ACCOUNT, TODAY)
    assert decision.message == (
        "You asked for a fee refund and a new card. A person from our team will look at both."
    )
    everything = replace(FEE, found=(*BOTH, "limit_increase"))
    assert "a new card and a higher credit limit" in decide(everything, ACCOUNT, TODAY).message


def test_the_guess_is_named_in_the_question():
    names = {
        "fee_refund": "Do you want a fee refund?",
        "card_replacement": "Do you want a new card?",
        "limit_increase": "Do you want a higher credit limit?",
    }
    for name, question in names.items():
        by_words = decide(Request("other", 0.9, found=(name,)), ACCOUNT, TODAY)
        by_model = decide(Request(name, 0.5), ACCOUNT, TODAY)
        assert (by_words.guess, by_words.message) == (name, question)
        assert (by_model.guess, by_model.message) == (name, question)


def test_threshold_is_the_one_the_model_was_tuned_with():
    details = json.loads((ml.REPO / "models/intent.json").read_text(encoding="utf-8"))
    assert policy.INTENT_THRESHOLD == details["threshold"]


# ---------- the five rules, over a wide grid ----------

REQUESTS = [
    Request(intent, confidence, asked, (), fee_id, reason, limit, *yes)
    for intent, confidence, asked, fee_id, reason, limit, yes in product(
        ["fee_refund", "card_replacement", "limit_increase", "other"],
        [0.69, 0.70],
        [(), ("intent",), ("fee", "card_reason", "limit")],
        [None, 1, 9],
        [None, "lost", "compromised"],
        [None, 10_000, 90_000],
        [(False, False), (True, False), (False, True)],  # confirmed, OTP passed
    )
]
# The same with requests that were found in the customer's words
FOUND = [(), ("fee_refund",), ("card_replacement",), BOTH]
REQUESTS += [
    Request(intent, confidence, asked, found, 1, "lost", 90_000, *yes)
    for intent, confidence, asked, found, yes in product(
        ["fee_refund", "card_replacement", "limit_increase", "other"],
        [0.69, 0.70],
        [(), ("guess",), ("guess", "intent"), ("fee", "card_reason", "limit")],
        FOUND,
        [(False, False), (True, False), (False, True)],
    )
]
ACCOUNTS = [
    Account(status, (Fee(1, amount, ago(days), refunded), *others), address, replaced, 50_000)
    for status, amount, (days, refunded), others, (address, replaced) in product(
        ["active", "frozen", "fraud_review"],
        [500, 501, 2_001],
        [(10, None), (91, None), (10, ago(1))],
        [(), (NEW_REFUND,)],
        [(None, ()), (ago(3), ()), (None, (ago(5), ago(9)))],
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
    assert len(grid) == len(REQUESTS) * len(ACCOUNTS) * 4
    known = {*ASK, *DECLINE, *TO_HUMAN, "fee_small", "fee_medium", "card_ok"}
    assert {d.reason for *_, d in grid} == known - {"bad_input"}


def test_rule_1_the_stricter_tier_counts(grid):
    policy_tier = {(id(r), id(a)): d.tier for r, a, trust, d in grid if trust == 0}
    for r, a, trust, d in grid:
        assert d.tier == max(policy_tier[id(r), id(a)], trust)
        if d.tier >= 2:
            assert d.outcome not in ("approved", "declined")
        if trust >= 2:
            assert (d.outcome, d.next_step) == ("escalated", "human")


def test_a_card_that_is_not_active_never_leads_to_an_action(grid):
    blocked = [(r, trust, d) for r, a, trust, d in grid if a.status != "active"]
    assert len(blocked) == len(grid) * 2 / 3
    for r, trust, d in blocked:
        assert d.next_step in ("ask_customer", "human") and d.tier == 3
        assert d.outcome in ("needs_info", "escalated")
        if d.next_step == "ask_customer":
            assert d.asks_for not in r.asked and trust < 2 and len(r.found) < 2
        else:
            assert d.reason in ("account_blocked", "two_requests", "trust_check")
    assert {d.asks_for for *_, d in blocked} == {None, *QUESTIONS}


def test_the_same_questions_as_for_an_active_card(grid):
    active = {}
    for r, a, trust, d in grid:  # ACCOUNTS lists the active ones first
        key = id(r), replace(a, status="active"), trust
        if a.status == "active":
            active[key] = d
        elif d.next_step == "ask_customer" or active[key].next_step == "ask_customer":
            assert d == active[key]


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


def test_rule_4_no_approval_without_the_customers_yes_or_otp(grid):
    tier_1 = [(r, d) for r, _, _, d in grid if d.tier == 1]
    assert {r.otp_passed for r, _ in tier_1} == {True, False}
    for r, d in tier_1:
        if r.otp_passed:
            assert d.next_step == "act"
        else:  # a yes is not enough at tier 1
            assert (d.outcome, d.next_step) == (None, "ask_otp")
    approved_at_0 = [r for r, _, _, d in grid if d.tier == 0 and d.outcome == "approved"]
    assert approved_at_0 and all(r.confirmed for r in approved_at_0)


def test_words_can_only_make_it_stricter(grid):
    """With words found, the decision is the same as without them, or nothing is done yet."""
    without = {(r, id(a), trust): d for r, a, trust, d in grid if not r.found}
    checked = 0
    for r, a, trust, d in grid:
        same = without.get((replace(r, found=()), id(a), trust))
        if r.found and same:
            checked += 1
            assert short(d) == short(same) or d.next_step in ("ask_customer", "human")
            if len(r.found) >= 2:
                assert (d.outcome, d.next_step) == ("escalated", "human")
    assert checked > 10_000


def test_nothing_is_asked_twice(grid):
    for r, _, _, d in grid:
        if d.next_step == "ask_customer":
            assert d.asks_for and d.asks_for not in r.asked
            assert (d.asks_for == "guess") == (d.guess is not None)
        else:
            assert d.asks_for is None


def test_rule_5_every_input_gives_one_complete_result(grid):
    steps = {
        "approved": {"act"},
        "declined": {"act"},
        "needs_info": {"ask_customer"},
        "escalated": {"human"},
        None: {"ask_otp", "confirm"},
    }
    for *_, d in grid:
        assert d.next_step in steps[d.outcome]
        assert d.reason and d.message and d.policy_version == policy.VERSION


class Anything:
    """An object without any of the expected fields."""


JUNK = [None, "", "1", -1, 1.5, True, float("nan"), float("inf"), [], {}, Anything()]


def test_rule_5_bad_input_is_never_approved_or_declined():
    good = replace(FEE, confirmed=True, otp_passed=True)
    cases = [(junk, ACCOUNT, TODAY, 0) for junk in JUNK]
    cases += [(good, junk, TODAY, 0) for junk in JUNK]
    cases += [(good, ACCOUNT, junk, 0) for junk in JUNK]
    cases += [(good, ACCOUNT, TODAY, junk) for junk in [*JUNK, 4]]
    for name, junk in product(
        ["intent", "confidence", "asked", "found", "confirmed", "otp_passed"], JUNK
    ):
        if not (name in ("confirmed", "otp_passed") and junk is True):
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
        (good, replace(ACCOUNT, fees=(Fee(NO_SUCH_FEE, 500, ago(3)),)), TODAY, 0),
        (replace(good, asked=("name",)), ACCOUNT, TODAY, 0),
        (replace(good, found=("other",)), ACCOUNT, TODAY, 0),
        (replace(good, found=("fee_refund", "fee_refund")), ACCOUNT, TODAY, 0),
        (replace(good, fee_id="1"), ACCOUNT, TODAY, 0),
        (replace(LIMIT, requested_limit=60_000.5), ACCOUNT, TODAY, 0),
    ]
    for case in cases:
        assert short(decide(*case)) == (3, "escalated", "human", "bad_input"), case
