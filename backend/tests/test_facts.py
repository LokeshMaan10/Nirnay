"""What the reviewer page says about a request. All accounts are invented."""

import re
import threading
from dataclasses import replace
from datetime import date, timedelta
from random import Random

import pytest
from sqlalchemy.orm import Session

from app import facts, service
from app.db import get_engine
from app.engine import Account, Fee, Request, decide, policy
from app.models import ServiceRequest
from app.profiles import PROFILES

TODAY = date(2026, 6, 15)
ACCOUNT = Account("active", (Fee(1, 300, TODAY, None, "late fee"),), None, (), 50_000)
MONEY = ("income", "debt", "card limits", "salary")


def ago(days):
    return TODAY - timedelta(days=days)


def request(intent, reason="customer_asked_person", trust=(0, None), found=None, **fields):
    found = [intent] if found is None and intent != "other" else found or []
    return ServiceRequest(
        intent=intent,
        reason=reason,
        trust_tier=trust[0],
        trust_reason=trust[1],
        fields={"texts": [], "found": found, **fields},
    )


def states(lines):
    return [line.state for line in lines]


def values(lines):
    return {line.label: line.value for line in lines}


# ---------- the rules agree with the engine ----------

# reason of the engine -> words of the rule that must show it
RULE = {
    "account_blocked": "The card is",
    "trust_check": "The trust check gave a warning",
    "fee_large": "a person decides above",
    "fee_too_old": "days old",
    "fee_already_refunded": "This fee was already refunded",
    "fee_recent_refund": "Another fee was refunded",
    "card_compromised": "Someone else may have",
    "card_address_changed": "The address changed",
    "card_many_replacements": "New cards in the last",
    "limit_human": "A person decides every limit increase",
}


def test_reasons_that_are_facts_agree_with_the_rules():
    random = Random(5)
    for _ in range(3_000):
        account, wanted, _ = random_case(random)
        item = request("fee_refund", **wanted)
        reasons = facts.decline_messages(item, account, TODAY)
        against = " ".join(
            line.text for line in facts.checks(item, account, TODAY) if line.state == "against"
        )
        assert ("fee_too_old" in reasons) == ("days old" in against)
        assert ("fee_refund_used" in reasons) == ("Another fee was refunded" in against)


def random_case(random):
    def days(limit):  # often exactly on the limit, or one day next to it
        return random.choice([0, limit - 1, limit, limit + 1, random.randrange(800)])

    fees = []
    for number in range(random.randint(1, 3)):
        charged = days(policy.FEE_MAX_AGE_DAYS)
        refunded = random.choice([None, None, days(policy.FEE_REFUND_WAIT_DAYS)])
        if refunded is not None:
            charged = max(charged, refunded)
        amount = random.choice([1, 499, 500, 501, 1_999, 2_000, 2_001, 4_500])
        fees.append(
            Fee(number + 1, amount, ago(charged), None if refunded is None else ago(refunded))
        )
    account = Account(
        random.choice(["active"] * 6 + ["frozen", "fraud_review"]),
        tuple(fees),
        random.choice([None, ago(days(policy.ADDRESS_CHANGE_DAYS))]),
        tuple(ago(days(policy.REPLACEMENT_WINDOW_DAYS)) for _ in range(random.randrange(4))),
        50_000,
    )
    wanted = {
        "fee_id": random.choice([None, 0, 1, 1, 1]),
        "card_reason": random.choice([None, "lost", "stolen", "damaged", "compromised"]),
        "requested_limit": random.choice([None, 49_999, 50_000, 50_001, 90_000]),
    }
    return account, wanted, random.choice([0] * 6 + [2, 3])


def test_the_rules_agree_with_the_engine():
    random, seen = Random(12), set()
    for _ in range(6_000):
        account, wanted, trust = random_case(random)
        intent = random.choice(["fee_refund", "card_replacement", "limit_increase"])
        decision = decide(
            Request(intent, 0.9, ("fee", "card_reason", "limit"), (intent,), **wanted),
            account,
            TODAY,
            trust,
        )
        lines = facts.checks(
            request(intent, trust=(trust, "show_prompt" if trust else None), **wanted),
            account,
            TODAY,
        )
        flagged = [line.text for line in lines if line.state in ("person", "against")]
        seen.add(decision.reason)
        if decision.reason in RULE and decision.outcome in ("escalated", "declined"):
            assert any(RULE[decision.reason] in text for text in flagged), (decision, lines)
            state = "against" if decision.outcome == "declined" else "person"
            assert state in states(lines)
        elif decision.outcome != "escalated":  # it would act, maybe after a yes or a code
            assert flagged == [] and "unknown" not in states(lines), (decision, lines)
    assert set(RULE) <= seen  # every rule was reached


@pytest.mark.parametrize(
    ("fee", "state", "text"),
    [
        (Fee(1, 500, ago(90)), "ok", "The fee is 500 rupees (up to 500 needs no code)"),
        (
            Fee(1, 501, ago(1)),
            "ok",
            "The fee is 501 rupees (up to 2,000 the policy asks for",
        ),
        (Fee(1, 2_001, ago(1)), "person", "The fee is 2,001 rupees (a person decides above 2,000)"),
        (Fee(1, 500, ago(90)), "ok", "The fee is 90 days old (at most 90)"),
        (Fee(1, 500, ago(91)), "against", "The fee is 91 days old (at most 90)"),
        (Fee(1, 9, ago(9), ago(1)), "against", "already refunded: 14 Jun 2026, 1 day ago"),
    ],
)
def test_the_texts_name_the_value_and_the_rule(fee, state, text):
    lines = facts.checks(request("fee_refund", fee_id=1), replace(ACCOUNT, fees=(fee,)), TODAY)
    assert any(line.state == state and text in line.text for line in lines), lines


def test_numbers_come_from_the_policy(monkeypatch):
    monkeypatch.setattr(policy, "FEE_MAX_AGE_DAYS", 7)
    monkeypatch.setattr(policy, "FEE_OTP_UP_TO", 250)
    fee = Fee(1, 300, ago(8))
    lines = facts.checks(request("fee_refund", fee_id=1), replace(ACCOUNT, fees=(fee,)), TODAY)
    text = " ".join(line.text for line in lines)
    assert "at most 7" in text and "above 250" in text
    assert states(lines)[2:4] == ["person", "against"]


def test_unclear_things_are_unknown_and_not_ok():
    lines = facts.checks(request("fee_refund", fee_id=None), ACCOUNT, TODAY)
    assert states(lines) == ["ok", "ok", "unknown", "unknown", "unknown", "ok"]
    assert states(facts.checks(request("card_replacement"), ACCOUNT, TODAY))[2] == "unknown"
    assert states(facts.checks(request("limit_increase"), ACCOUNT, TODAY))[3] == "unknown"


def test_two_requests_and_unclear_ones_only_get_the_general_rules():
    both = ["fee_refund", "limit_increase"]
    two = request("fee_refund", "two_requests", found=both, fee_id=1, requested_limit=90_000)
    assert len(facts.checks(two, ACCOUNT, TODAY)) == 2
    assert len(facts.checks(request("other"), ACCOUNT, TODAY)) == 2
    lines = values(facts.summary(two, ACCOUNT, PROFILES["new_address"], TODAY))
    assert lines["Fee"] == "Late fee" and lines["Limit wanted"] == "90,000 rupees"
    assert not any(word in str(lines).lower() for word in MONEY)
    assert facts.summary(request("other"), ACCOUNT, PROFILES["small_fee"], TODAY) == []


# ---------- the summary ----------


def test_limit_summary():
    wanted = request("limit_increase", requested_limit=90_000)
    account = replace(ACCOUNT, credit_limit=40_000)
    assert values(facts.summary(wanted, account, PROFILES["new_address"], TODAY)) == {
        "Limit now": "40,000 rupees",
        "Limit wanted": "90,000 rupees",
        "Difference": "50,000 rupees, 2.25 times as high",
        "Yearly income": "3,00,000 rupees",
        "Debt still owed": "5,60,000 rupees",
        "Debt compared with a year's income": "187%",
        "Share of card limits in use": "90%",
        "Payments": "8 of the last 12 bills paid on time "
        "(invented; not used by the rules or the models)",
    }


def test_missing_values_are_never_zero():
    wanted = request("limit_increase", requested_limit=None)
    no_loans = values(facts.summary(wanted, ACCOUNT, PROFILES["two_fees"], TODAY))
    assert no_loans["Debt still owed"] == "no loans on record"
    assert no_loans["Debt compared with a year's income"] == "no loans on record"
    assert no_loans["Share of card limits in use"] == "no other cards on record"
    assert no_loans["Limit wanted"] == "not known" and "Difference" not in no_loans
    for profile in (None, replace(PROFILES["two_fees"], risk={}, bills_on_time=None)):
        lines = values(facts.summary(wanted, ACCOUNT, profile, TODAY))
        assert [v for k, v in lines.items() if "Limit" not in k] == ["not known"] * 5
    fee = facts.summary(request("fee_refund", fee_id=0), ACCOUNT, None, TODAY)
    assert values(fee) == {"Fee": "not known", "Payments": "not known"}
    card = values(facts.summary(request("card_replacement"), ACCOUNT, None, TODAY))
    assert card["Reason for a new card"] == "not known" and card["Address changed"] == "never"


def test_payment_records():
    assert {key: profile.bills_on_time for key, profile in PROFILES.items()} == {
        "small_fee": 11,
        "medium_fee": 12,
        "large_fee": 12,
        "two_fees": 11,
        "old_fee": 11,
        "recent_refund": 10,
        "new_address": 8,
        "frozen": 8,
    }


# ---------- what to check ----------


def test_to_check_is_short_and_recommends_nothing():
    random = Random(3)
    for _ in range(3_000):
        account, wanted, trust = random_case(random)
        intent = random.choice(["fee_refund", "card_replacement", "limit_increase", "other"])
        reason = random.choice(["two_requests", "otp_failed", "customer_asked_person"])
        found = ["fee_refund", "limit_increase"] if reason == "two_requests" else None
        item = request(intent, reason, (trust, "show_prompt"), found, **wanted)
        clear = random.random() < 0.8
        lines = facts.to_check(item, account, TODAY, clear)
        assert 1 <= len(lines) <= 3
        words = " ".join(lines).lower()
        assert not re.search(r"recommend|suggest|should|please|better to|score", words)


@pytest.mark.parametrize(
    ("item", "account", "text"),
    [
        (request("card_replacement", card_reason="compromised"), ACCOUNT, "does not block the old"),
        (
            request("card_replacement", card_reason="lost"),
            replace(ACCOUNT, address_changed_on=ago(30)),
            "the customer made this address change",
        ),
        (request("limit_increase", requested_limit=90_000), ACCOUNT, "risk band alone is not"),
        (
            request("fee_refund", fee_id=1),
            replace(ACCOUNT, fees=(Fee(1, 300, ago(91)),)),
            "Approving would be an exception",
        ),
        (
            request("fee_refund", "account_blocked", found=["fee_refund", "limit_increase"]),
            replace(ACCOUNT, status="frozen"),
            "also asked for a higher credit limit",
        ),
    ],
)
def test_what_to_check(item, account, text):
    assert text in " ".join(facts.to_check(item, account, TODAY, True))


# ---------- through the real API ----------

pytest_db = pytest.mark.db
ASK = {
    "fee_refund": "Please refund my fee",
    "card_replacement": "someone stole my card details",
    "limit_increase": "raise my limit to 900,000",
}


def to_person(start, understand, profile, intent, text=None):
    """A request of this kind that waits for a person, whatever the customer."""
    understand(intent)
    chat = start(profile)
    chat.say(text or ASK[intent])
    if chat.prompt and chat.prompt["kind"] == "fee":
        chat.press("fee")
    if chat.requests[0].waiting_for in ("confirm", "otp"):
        chat_id = chat.requests[0].id
        with Session(get_engine()) as db:  # as if it needed a person
            db.get(ServiceRequest, chat_id).waiting_for = "human"
            db.commit()
    elif chat.requests[0].waiting_for != "human":
        chat.press("person")
    return chat, chat.requests[0].id


@pytest_db
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("intent", ASK)
def test_every_customer_and_request(start, understand, reviewer, profile, intent):
    chat, request_id = to_person(start, understand, profile, intent)
    body = reviewer.open(request_id)
    assert body["buttons"] == ["approve", "decline"]
    assert body["summary"] and len(body["checks"]) >= 4 and 1 <= len(body["to_check"]) <= 3
    assert {line["state"] for line in body["checks"]} <= {"ok", "person", "against", "unknown"}

    for line in body["checks"]:
        del line["rules"]  # the public text of a rule may say "income"; it is about no customer
    text = str({k: v for k, v in body.items() if k != "decline_reasons"}).lower()
    assert ("yearly income" in text) == (intent == "limit_increase")
    if intent != "limit_increase":
        assert not any(word in text for word in MONEY)
    assert not re.search(r"probab|gender|\bage\b(?! of)|birth|recommend", text)
    public = chat.client.get(f"/sessions/{chat.id}").text.lower()
    assert "bills" not in public and not any(word in public for word in MONEY)

    keys = {line["key"] for line in body["decline_reasons"]}
    expected = {key for key, (intents, _) in facts.DECLINE_REASONS.items() if intent in intents}
    if profile != "old_fee":
        expected.discard("fee_too_old")
    if profile != "recent_refund":
        expected.discard("fee_refund_used")
    assert "other" in keys and keys == expected


DECLINES = [
    (intent, key, text)
    for key, (intents, text) in facts.DECLINE_REASONS.items()
    for intent in intents
]


@pytest_db
@pytest.mark.parametrize(("intent", "key", "text"), DECLINES)
def test_the_customer_reads_the_reason_but_not_the_note(
    start,
    understand,
    reviewer,
    intent,
    key,
    text,
):
    chat, request_id = to_person(start, understand, "large_fee", intent)
    if key in ("fee_too_old", "fee_refund_used"):  # only offered when true
        make_fees(chat, age=91, other_refund=1)
    [shown] = [
        r["message"] for r in reviewer.open(request_id)["decline_reasons"] if r["key"] == key
    ]
    after = reviewer.act(request_id, "decline", "xyzzy private", decline_reason=key).json()
    view = chat.client.get(f"/sessions/{chat.id}")
    assert view.json()["messages"][-1]["text"] == shown
    assert shown == f"A person looked at your request and declined it. {text}"
    assert "xyzzy" not in view.text and "xyzzy" not in str(after["messages"])
    assert chat.audit[-1].input["decline_reason"] == key
    assert after["audit"][-1]["note"] == "xyzzy private"


def make_fees(chat, age, other_refund=None):
    """The fee of the customer is this old, and another one was refunded so many days ago."""
    today = service.now().date()
    with chat.change() as (card, fees):
        fees[0].charged_on = today - timedelta(days=age)
        if other_refund is not None:
            day = today - timedelta(days=other_refund)
            other = service.Fee(card_id=card.id, kind="late fee", amount=100)
            other.charged_on = other.refunded_on = day
            Session.object_session(card).add(other)


@pytest_db
@pytest.mark.parametrize(
    ("key", "rule", "age", "other_refund", "is_true"),
    [
        ("fee_too_old", "days old (at most 90)", 89, None, False),
        ("fee_too_old", "days old (at most 90)", 90, None, False),
        ("fee_too_old", "days old (at most 90)", 91, None, True),
        ("fee_refund_used", "Another fee was refunded", 12, None, False),
        ("fee_refund_used", "Another fee was refunded", 12, 364, True),
        ("fee_refund_used", "Another fee was refunded", 12, 365, True),
        ("fee_refund_used", "Another fee was refunded", 12, 366, False),
    ],
)
def test_an_untrue_reason_is_not_offered_and_refused(
    start, understand, reviewer, key, rule, age, other_refund, is_true
):
    chat, request_id = to_person(start, understand, "large_fee", "fee_refund")
    make_fees(chat, age, other_refund)
    body = reviewer.open(request_id)
    assert (key in [r["key"] for r in body["decline_reasons"]]) == is_true
    against = [line["text"] for line in body["checks"] if line["state"] == "against"]
    assert any(rule in text for text in against) == is_true  # the rules say the same

    response = reviewer.act(request_id, "decline", decline_reason=key)
    assert response.status_code == (200 if is_true else 422)
    assert chat.requests[0].waiting_for == (None if is_true else "human")
    if not is_true:
        assert [row.actor for row in chat.audit].count("reviewer") == 0
        assert reviewer.act(request_id, "decline", decline_reason="other").status_code == 200


@pytest_db
def test_wrong_reasons_are_refused(start, understand, reviewer):
    chat, request_id = to_person(start, understand, "large_fee", "fee_refund")
    for key in (None, "limit_income", "card_not_needed", "risk_high", ""):
        response = reviewer.act(request_id, "decline", decline_reason=key)
        assert response.status_code == 422, key
    assert reviewer.act(request_id, "approve", decline_reason="other").status_code == 422
    assert reviewer.act(request_id, "close", decline_reason="other").status_code == 422
    assert chat.requests[0].waiting_for == "human" and chat.fees[0].refunded_on is None
    assert reviewer.act(request_id, "decline", decline_reason="other").status_code == 200
    # Handled already: this comes first, also with a reason that does not fit.
    assert reviewer.act(request_id, "decline", decline_reason="limit_income").status_code == 409


@pytest_db
def test_a_finished_request_shows_what_the_reviewer_saw(start, understand, reviewer):
    chat, request_id = to_person(start, understand, "large_fee", "fee_refund")
    before = reviewer.open(request_id)
    reviewer.act(request_id, "approve")
    with chat.change() as (card, _):
        card.status = "frozen"
    after = reviewer.open(request_id)
    assert after["summary"] == before["summary"] and after["checks"] == before["checks"]
    assert after["card"]["status"] == "frozen"  # the account today
    assert after["to_check"] == after["decline_reasons"] == after["buttons"] == []
    assert chat.audit[-1].input["checks"] == before["checks"]


@pytest_db
def test_an_old_finished_request_without_saved_facts(start, understand, reviewer):
    chat, request_id = to_person(start, understand, "large_fee", "fee_refund")
    with Session(get_engine()) as db:  # finished the way it was done before this change
        item = db.get(ServiceRequest, request_id)
        item.waiting_for, item.outcome, item.review_note = None, "approved", "old"
        service.audit(db, item, "reviewer", "act", "reviewer_approved", {"note": "old"}, "approved")
        db.commit()
    body = reviewer.open(request_id)
    assert body["outcome"] == "approved" and body["audit"][-1]["note"] == "old"
    for name in ("summary", "checks", "to_check", "history", "decline_reasons"):
        assert body[name] == []


@pytest_db
def test_history_is_only_this_chat(start, understand, reviewer):
    to_person(start, understand, "large_fee", "fee_refund")  # another visitor, same customer
    understand("fee_refund")
    chat = start("large_fee")
    for _ in range(12):
        chat.say("Please refund the annual fee")
    ids = [r.id for r in chat.requests]
    history = reviewer.open(ids[-1])["history"]
    assert [line["id"] for line in history] == ids[-2:-12:-1]
    assert history[0]["title"] == "Fee refund" and history[0]["outcome"] == "waiting for a person"
    reviewer.act(ids[-2], "decline", decline_reason="fee_correct")
    assert reviewer.open(ids[-1])["history"][0]["outcome"] == "declined by a person"


@pytest_db
def test_history_names_automatic_decisions(start, understand, reviewer):
    understand("fee_refund")
    chat = start("small_fee")
    chat.say("Please refund the late fee")
    chat.press("yes")
    chat.say("Please refund the late fee")  # declined: refunded already
    chat.press("person")
    body = reviewer.open(chat.requests[1].id)
    assert [line["outcome"] for line in body["history"]] == ["approved automatically"]
    assert "The rules said no. Approving would be an exception." in body["to_check"]


@pytest_db
def test_the_queue_counts_from_the_moment_it_came_to_a_person(start, understand, reviewer):
    understand("fee_refund")
    chat = start("old_fee")
    chat.say("Please refund the late fee")
    chat.press("person")
    [item] = [i for i in reviewer.queue() if i["id"] == chat.requests[0].id]
    assert item["waiting_since"] > item["created_at"]
    assert service.datetime.fromisoformat(item["waiting_since"]) == chat.audit[-1].created_at


@pytest_db
def test_two_reviewers_at_the_same_moment(start, understand, reviewer):
    chat, request_id = to_person(start, understand, "large_fee", "fee_refund")
    together, codes = threading.Barrier(6), []

    def press(number):
        together.wait()
        what = ("approve", "a", None) if number % 2 else ("decline", "d", "fee_correct")
        response = reviewer.act(request_id, *what[:2], decline_reason=what[2])
        codes.append(response.status_code)

    threads = [threading.Thread(target=press, args=(n,)) for n in range(6)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(codes) == [200] + [409] * 5
    rows = [row for row in chat.audit if row.actor == "reviewer"]
    assert len(rows) == 1
    assert (chat.fees[0].refunded_on is not None) == (rows[0].outcome == "approved")
