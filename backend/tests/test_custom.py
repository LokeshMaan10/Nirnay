"""A customer that a visitor builds from fixed choices."""

from datetime import timedelta
from itertools import product

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import custom, service
from app.db import get_engine
from app.engine import Account, Fee, Request, decide
from app.ml import risk as risk_model
from app.models import DemoSession
from app.profiles import PROFILES
from tests.conftest import JUST_JOINED

LATE = {"fee": "late fee", "amount": 300, "charged": 5}
AMOUNTS = (300, 500, 501, 1_200, 2_000, 2_001, 4_500)
DAYS = (5, 90, 91, 120)


# ---------- the choices, no database needed ----------


def test_the_form_has_the_choices_of_the_brief(client_without_db):
    form = {c["name"]: c for c in client_without_db.get("/custom-choices").json()}
    values = {name: [o["value"] for o in c["options"]] for name, c in form.items()}
    assert values == {
        "credit_limit": [50_000, 30_000, 100_000, 200_000],
        "status": ["active", "frozen"],
        "fee": ["none", "late fee", "annual fee", "foreign transaction fee"],
        "amount": list(AMOUNTS),
        "charged": list(DAYS),
        "refunded": [0, 60, 400],
        "address_changed": [0, 10, 60],
        "new_cards": [0, 1, 2],
        "money": ["new", "few", "some", "many"],
    }
    assert [name for name, c in form.items() if c["needs_fee"]] == ["amount", "charged"]
    assert "risk" not in str(form).lower()
    first = {name: None if form[name]["needs_fee"] else v[0] for name, v in values.items()}
    assert first == JUST_JOINED


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"customer_id": None, "custom": None},
        {"customer_id": 1, "custom": JUST_JOINED},
        {"custom": {}},
        {"custom": {**JUST_JOINED, "credit_limit": 50_001}},
        {"custom": {**JUST_JOINED, "credit_limit": "50000"}},
        {"custom": {**JUST_JOINED, "status": "fraud_review"}},
        {"custom": {**JUST_JOINED, "refunded": 61}},
        {"custom": {**JUST_JOINED, "address_changed": -10}},
        {"custom": {**JUST_JOINED, "new_cards": 3}},
        {"custom": {**JUST_JOINED, "new_cards": True}},
        {"custom": {**JUST_JOINED, "money": "HIGH"}},
        {"custom": {**JUST_JOINED, "name": "somebody"}},
        {"custom": {**JUST_JOINED, "amount": 300}},  # without a fee
        {"custom": {**JUST_JOINED, "charged": 5}},
        {"custom": {**JUST_JOINED, "fee": "late fee"}},  # without its amount
        {"custom": {**JUST_JOINED, **LATE, "amount": 301}},
        {"custom": {**JUST_JOINED, **LATE, "charged": 89}},
        {"custom": {**JUST_JOINED, **LATE, "fee": "over-limit fee"}},
    ],
)
def test_anything_else_is_refused(client_without_db, body):
    assert client_without_db.post("/sessions", json=body).status_code == 422


def test_the_demo_customers_are_not_touched():
    assert list(PROFILES) == [
        "small_fee",
        "medium_fee",
        "large_fee",
        "two_fees",
        "old_fee",
        "recent_refund",
        "new_address",
        "frozen",
    ]
    for key, profile in PROFILES.items():
        assert custom.profile_of(key, None) is profile
    assert custom.profile_of(custom.KEY, None) is None


# ---------- real database ----------

EVERY_OPTION = [
    (name, value) for name, choice in custom.CHOICES.items() for value in choice.options
]


def account_for(chosen):
    """Written separately from custom.build, to compare with."""
    today = service.now().date()

    def ago(days):
        return today - timedelta(days=days)

    fees = []
    if chosen["fee"] != "none":
        fees.append(Fee(1, chosen["amount"], ago(chosen["charged"]), None, chosen["fee"]))
    if chosen["refunded"]:
        day = chosen["refunded"]
        fees.append(Fee(2, 250, ago(day + 30), ago(day), "cash withdrawal fee"))
    changed = chosen["address_changed"]
    return Account(
        chosen["status"],
        tuple(fees),
        ago(changed) if changed else None,
        tuple(ago(d) for d in (40, 200)[: chosen["new_cards"]]),
        chosen["credit_limit"],
    )


@pytest.mark.db
@pytest.mark.parametrize(("name", "value"), EVERY_OPTION)
def test_every_option_makes_the_right_account(build, name, value):
    chosen = {**JUST_JOINED, **(LATE if name in ("amount", "charged") else {}), name: value}
    if name == "fee" and value != "none":
        chosen = {**chosen, "amount": 300, "charged": 5}
    chat = build(**chosen)
    assert chat.view["customer"] == "New customer, built by a visitor"
    expected = account_for(chosen)
    card, fees = chat.card, chat.fees
    assert (card.status, card.credit_limit) == (expected.status, expected.credit_limit)
    assert card.address_changed_on == expected.address_changed_on
    assert tuple(card.replaced_on) == expected.replaced_on
    assert [(f.kind, f.amount, f.charged_on, f.refunded_on) for f in fees] == [
        (f.kind, f.amount, f.charged_on, f.refunded_on) for f in expected.fees
    ]
    assert "money" not in str(chat.view).lower()


@pytest.mark.db
def test_somebody_who_has_just_joined(build, understand):
    chat = build()
    assert chat.view["card"] == {"status": "active", "credit_limit": 50_000, "fees": []}
    understand("card_replacement")
    chat.say("I lost my card")
    assert chat.prompt["kind"] == "otp"


@pytest.mark.db
def test_refunds_like_the_policy_says(build, understand):
    """Every amount, day and earlier refund, compared with decide()."""
    understand("fee_refund")
    seen = set()
    for amount, charged, refunded in product(AMOUNTS, DAYS, (0, 60, 400)):
        chosen = {
            **JUST_JOINED,
            "fee": "annual fee",
            "amount": amount,
            "charged": charged,
            "refunded": refunded,
        }
        chat = build(**chosen)
        chat.say("Please refund the annual fee")
        request = chat.requests[0]
        decision = decide(
            Request("fee_refund", 0.95, (), ("fee_refund",), 1),
            account_for(chosen),
            service.now().date(),
        )
        got = (request.tier, request.outcome, request.reason)
        assert got == (decision.tier, decision.outcome, decision.reason), chosen

        # The same once more in plain words, so that a wrong decide() would show too.
        if charged > 90:
            expected = "fee_too_old"
        elif refunded == 60:
            expected = "fee_recent_refund"
        elif amount <= 500:
            expected = "fee_small"
        else:
            expected = "fee_medium" if amount <= 2_000 else "fee_large"
        assert request.reason == expected, chosen
        seen.add(expected)
    assert len(seen) == 5


@pytest.mark.db
@pytest.mark.parametrize(
    ("chosen", "reason"),
    [
        ({}, "card_ok"),
        ({"address_changed": 60, "new_cards": 1}, "card_ok"),
        ({"address_changed": 10}, "card_address_changed"),
        ({"new_cards": 2}, "card_many_replacements"),
        ({"status": "frozen"}, "account_blocked"),
    ],
)
def test_new_cards_like_the_policy_says(build, understand, chosen, reason):
    understand("card_replacement")
    chat = build(**chosen)
    chat.say("I lost my card")
    assert chat.requests[0].reason == reason
    decision = decide(
        Request("card_replacement", 0.95, (), ("card_replacement",), None, "lost"),
        account_for({**JUST_JOINED, **chosen}),
        service.now().date(),
    )
    assert decision.reason == reason


@pytest.mark.db
@pytest.mark.parametrize("money", custom.MONEY)
def test_limit_increase_for_each_money_situation(build, understand, reviewer, money):
    understand("limit_increase")
    chat = build(money=money)
    chat.say("raise my limit to 90,000")
    assert chat.requests[0].reason == "limit_human"
    body = reviewer.open(chat.requests[0].id)
    assert body["customer"] == "New customer, built by a visitor"
    facts = {line["label"]: line["value"] for line in body["summary"]}
    assert facts["Payments"] == "not known"
    income = {"new": "4,20,000", "few": "9,00,000", "some": "4,80,000", "many": "3,00,000"}
    assert facts["Yearly income"] == f"{income[money]} rupees"
    assert (facts["Debt still owed"] == "no loans on record") == (money == "new")
    assert body["risk"]["band"] == risk_model.score(custom.MONEY[money]).band
    assert "money" not in chat.client.get(f"/sessions/{chat.id}").text

    saved = reviewer.act(chat.requests[0].id, "approve").json()
    assert saved["summary"] == body["summary"]
    assert chat.card.credit_limit == 90_000


@pytest.mark.db
def test_the_shared_row_is_hidden(client, customers, db_session):
    row = db_session.scalar(text("SELECT id FROM customers WHERE profile = 'built'"))
    listed = client.get("/customers").json()
    assert len(listed) == 8 and row not in [c["id"] for c in listed]
    assert client.post("/sessions", json={"customer_id": row}).status_code == 404


@pytest.mark.db
def test_old_sessions_without_choices_still_open(start, understand, reviewer):
    chat = start("new_address")
    with Session(get_engine()) as db:
        assert db.get(DemoSession, service.uuid.UUID(chat.id)).custom is None
        saved = text("SELECT count(*) FROM demo_sessions WHERE id = :id AND custom IS NULL")
        assert db.scalar(saved, {"id": chat.id}) == 1  # really empty, not the word null
    assert chat.client.get(f"/sessions/{chat.id}").json()["customer"].startswith("Demo customer 7")


@pytest.mark.db
def test_built_customers_count_for_the_limit(client, customers, monkeypatch):
    from app import limits

    monkeypatch.setattr(limits.sessions, "count", 10)
    codes = [client.post("/sessions", json={"custom": JUST_JOINED}).status_code for _ in range(11)]
    assert codes == [201] * 10 + [429]


@pytest.mark.db
@pytest.mark.parametrize("status", ["active", "frozen"])
@pytest.mark.parametrize("text", ["refund my late fee", "I want a fee refund"])
def test_a_card_without_any_fee(build, understand, reviewer, status, text):
    """Asking which fee is meant would have no answer."""
    understand("fee_refund")
    chat = build(status=status)
    chat.say(text)
    assert chat.reply == (
        "I can't see any fee on your card. If you think there is one, you can talk to a person."
    )
    assert [b["label"] for b in chat.prompt["buttons"]] == ["Talk to a person"]
    assert (chat.requests[0].tier, chat.requests[0].outcome) == (3, "needs_info")
    chat.press("person")
    body = reviewer.open(chat.requests[0].id)
    assert body["missing"] is None and body["buttons"] == ["close"]
    assert body["to_check"][-1] == "There is no fee on this card, so this can only be closed."
