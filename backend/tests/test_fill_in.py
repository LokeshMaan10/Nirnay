"""The reviewer fills in what is missing, so that a request can be approved or declined."""

import threading

import pytest
from sqlalchemy.orm import Session

from app import service
from app.db import get_engine
from app.models import DemoSession

pytestmark = pytest.mark.db


def fill(reviewer, request_id, name, value):
    url = f"/review/requests/{request_id}/details"
    return reviewer.client.post(url, json={"name": name, "value": value}, headers=reviewer.headers)


def give_up(chat, text):
    """The customer writes something and then asks for a person."""
    chat.say(text)
    chat.press("person")
    return chat.requests[-1].id


def test_it_needs_a_login(client_without_db, on):
    body = {"name": "limit", "value": "90000"}
    assert client_without_db.post("/review/requests/1/details", json=body).status_code == 401


def test_a_card_reason(start, understand, reviewer):
    understand("card_replacement")
    chat = start("frozen")
    number = give_up(chat, "I need a new card")
    before = reviewer.open(number)
    assert before["buttons"] == ["close"] and before["decline_reasons"] == []
    assert before["missing"]["name"] == "card_reason" and len(before["missing"]["options"]) == 5
    assert "Fill in what is missing" in before["to_check"][0]

    after = fill(reviewer, number, "card_reason", "stolen")
    assert after.status_code == 200
    after = after.json()
    assert after["missing"] is None and after["buttons"] == ["approve", "decline"]
    assert after["action"] == "Send a new card (reason: stolen)" and after["decline_reasons"]
    facts = {line["label"]: line["value"] for line in after["summary"]}
    assert facts["Reason for a new card"] == "stolen"
    assert facts["Filled in by a person"] == "the reason for a new card"
    # Nothing has happened yet.
    assert chat.requests[0].waiting_for == "human" and chat.card.replaced_on == []
    assert chat.steps[-1] == ("reviewer", "none", "escalated", "detail_filled_in")
    assert chat.audit[-1].input["filled_in"] == {"card_reason": "stolen"}

    assert reviewer.act(number, "approve").json()["outcome"] == "approved"
    assert len(chat.card.replaced_on) == 1
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert view["ending"]["text"] == "done"


def test_a_fee(start, understand, reviewer):
    understand("fee_refund")
    chat, other = start("two_fees"), start("small_fee")
    number = give_up(chat, "refund my fee")
    missing = reviewer.open(number)["missing"]
    assert [o["value"] for o in missing["options"]] == [str(fee.id) for fee in chat.fees]
    for value in (str(other.fees[0].id), "0", "", "late fee", "-1"):
        assert fill(reviewer, number, "fee", value).status_code == 422
    assert fill(reviewer, number, "fee", str(chat.fees[1].id)).status_code == 200
    assert reviewer.act(number, "approve").status_code == 200
    assert [fee.refunded_on is not None for fee in chat.fees] == [False, True]


def test_a_limit_and_the_risk(start, understand, reviewer):
    understand("limit_increase")
    chat = start("new_address")
    number = give_up(chat, "I want a higher credit limit")
    missing = reviewer.open(number)["missing"]
    assert (missing["name"], missing["above"], missing["options"]) == ("limit", 40_000, [])
    for value in ("40000", "39999", "0", "-1", "9" * 9, "90,000", "9e4", "٩٠٠٠٠", str(10**30)):
        assert fill(reviewer, number, "limit", value).status_code == 422
    after = fill(reviewer, number, "limit", "90000").json()
    assert after["limit_change"]["text"] == "40,000 → 90,000 rupees"
    assert after["risk"]["band"] == "High" and chat.card.credit_limit == 40_000
    assert reviewer.act(number, "approve").status_code == 200 and chat.card.credit_limit == 90_000


def test_the_kind_of_request_and_then_the_detail(start, understand, reviewer):
    understand("other")
    chat = start("small_fee")
    number = give_up(chat, "good morning")
    body = reviewer.open(number)
    assert body["missing"]["name"] == "intent" and body["risk"] is None
    body = fill(reviewer, number, "intent", "limit_increase").json()
    assert body["missing"]["name"] == "limit" and body["buttons"] == ["close"]
    assert body["risk"]["band"] and body["title"] == "Higher credit limit"  # calculated now
    body = fill(reviewer, number, "limit", "60000").json()
    assert body["buttons"] == ["approve", "decline"]
    assert chat.requests[0].fields["texts"] == ["good morning"]  # as the customer wrote it
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert [s["state"] for s in view["progress"]] == ["done", "done", "now"]


def test_what_the_customer_said_is_used_and_never_replaced(start, understand, reviewer):
    """The type is unclear, but the text names the reason."""
    understand("other")
    chat = start("small_fee")
    number = give_up(chat, "somebody stole it yesterday, my card was stolen")
    if reviewer.open(number)["missing"]:
        body = fill(reviewer, number, "intent", "card_replacement").json()
        assert body["missing"] is None and "stolen" in body["action"]
    for name, value in (("card_reason", "lost"), ("intent", "fee_refund"), ("fee", "1")):
        assert fill(reviewer, number, name, value).status_code == 409
    assert chat.requests[0].fields["card_reason"] == "stolen"


@pytest.mark.parametrize("way", ["talk to a person", "take over"])
def test_a_guess_that_was_not_confirmed(start, understand, reviewer, way):
    """The fee is known, but nobody has said yes to "Do you want a fee refund?"."""
    understand("fee_refund", 0.5)
    chat = start("small_fee")
    chat.say("please refund the late fee")
    assert chat.prompt["kind"] == "guess"
    number = chat.requests[0].id
    if way == "take over":
        with Session(get_engine()) as db:
            service.take_over(db, db.get(DemoSession, chat.requests[0].session_id))
            db.commit()
    else:
        chat.press("person")

    body = reviewer.open(number)
    assert body["missing"]["name"] == "intent" and body["action"] is None
    assert body["buttons"] == ["close"] and body["decline_reasons"] == []
    assert body["title"] == "Fee refund (not confirmed)"
    assert "Fill in what is missing" in body["to_check"][0]
    item = next(i for i in reviewer.queue() if i["id"] == number)
    assert item["title"] == "Fee refund (not confirmed)"
    assert reviewer.act(number, "approve").status_code == 409
    assert reviewer.act(number, "decline", decline_reason="other").status_code == 409
    assert chat.requests[0].waiting_for == "human" and chat.fees[0].refunded_on is None

    body = fill(reviewer, number, "intent", "fee_refund").json()
    assert body["missing"] is None and body["buttons"] == ["approve", "decline"]
    assert body["title"] == "Fee refund" and body["action"].startswith("Refund: Late fee")
    assert reviewer.act(number, "approve").status_code == 200
    assert chat.fees[0].refunded_on is not None


def test_a_guess_that_was_wrong(start, understand, reviewer):
    """The person picks another kind, so the guessed action is never offered."""
    understand("fee_refund", 0.5)
    chat = start("small_fee")
    number = give_up(chat, "please refund the late fee")
    body = fill(reviewer, number, "intent", "card_replacement").json()
    assert body["title"] == "New card" and body["buttons"] == ["close"]
    assert body["missing"]["name"] == "card_reason"
    body = fill(reviewer, number, "card_reason", "lost").json()
    assert body["action"] == "Send a new card (reason: lost)"
    assert reviewer.act(number, "approve").status_code == 200
    assert chat.fees[0].refunded_on is None and len(chat.card.replaced_on) == 1


def test_income_only_for_a_limit(start, understand, reviewer):
    """The words named a limit, but a person found out that it is about a fee."""
    understand("fee_refund", 0.5)
    chat = start("large_fee")
    number = give_up(chat, "raise my limit")
    assert reviewer.open(number)["risk"] is not None
    body = fill(reviewer, number, "intent", "fee_refund").json()
    assert body["risk"] is None and body["is_limit_increase"] is False
    assert "Yearly income" not in str(body["summary"])


def test_two_requests_can_only_be_closed(start, understand, reviewer):
    understand("fee_refund")
    chat = start("frozen")
    chat.say("refund the late fee and raise my limit to 90,000")
    number = chat.requests[0].id
    body = reviewer.open(number)
    assert body["missing"] is None and body["buttons"] == ["close"]
    for name in ("intent", "fee", "card_reason", "limit"):
        assert fill(reviewer, number, name, "fee_refund").status_code == 409


def test_not_after_the_decision_and_not_for_an_unknown_request(start, understand, reviewer):
    understand("card_replacement")
    chat = start("small_fee")
    number = give_up(chat, "I need a new card")
    reviewer.act(number, "close")
    assert fill(reviewer, number, "card_reason", "lost").status_code == 409
    assert fill(reviewer, 2**62, "card_reason", "lost").status_code == 404
    assert fill(reviewer, 2**70, "card_reason", "lost").status_code == 404


def test_two_reviewers_fill_in_at_once(start, understand, reviewer):
    understand("card_replacement")
    chat = start("small_fee")
    number = give_up(chat, "I need a new card")
    together, codes = threading.Barrier(4), []

    def one(value):
        together.wait()
        codes.append(fill(reviewer, number, "card_reason", value).status_code)

    threads = [
        threading.Thread(target=one, args=(v,)) for v in ("lost", "stolen", "damaged", "swallowed")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(codes) == [200, 409, 409, 409]
    assert [row.reason for row in chat.audit].count("detail_filled_in") == 1
