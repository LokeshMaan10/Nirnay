"""The progress line must be true, and "New chats left" must agree with the limit."""

import pytest
from sqlalchemy.orm import Session

from app import limits
from app.db import get_engine
from app.ml import intent as intent_model
from app.models import ServiceRequest

ALL_DONE = "Understood done, Rules checked done"


def line(view):
    return ", ".join(f"{s['label']} {s['state']}" for s in view["progress"])


pytestmark = pytest.mark.db


def test_nothing_before_the_first_message(start):
    chat = start("small_fee")
    assert chat.view["progress"] == [] and chat.view["ending"] is None


def test_a_refund_with_a_yes(start, understand):
    understand("fee_refund")
    chat = start("small_fee")
    chat.say("refund the late fee")
    assert line(chat.view) == f"{ALL_DONE}, Your OK now, Done todo"
    assert chat.view["ending"] is None
    chat.press("yes")
    assert line(chat.view) == f"{ALL_DONE}, Your OK done, Done done"
    assert chat.view["ending"] == {"title": "Fee refund", "text": "done"}


def test_a_refund_with_a_code(start, understand):
    understand("fee_refund")
    chat = start("medium_fee")
    chat.say("refund the foreign transaction fee")
    assert line(chat.view) == f"{ALL_DONE}, Your code now, Done todo"
    chat.press("code", chat.prompt["demo_sms"])
    assert line(chat.view) == f"{ALL_DONE}, Your code done, Done done"


@pytest.mark.parametrize(
    ("intent", "confidence", "text", "kind"),
    [("other", 0.9, "good morning", "intent"), ("fee_refund", 0.5, "hm", "guess")],
)
def test_not_understood_yet(start, understand, intent, confidence, text, kind):
    understand(intent, confidence)
    chat = start("small_fee")
    chat.say(text)
    assert chat.prompt["kind"] == kind
    nothing = "Understood now, Rules checked todo, Your OK todo, Done todo"
    assert line(chat.view) == nothing
    chat.press("person")  # still unclear, so nothing may be ticked
    assert line(chat.view) == "Understood missed, Rules checked missed, With a person now"


def test_unclear_with_a_fee_in_the_words(start, understand):
    """The fee is known, but not that a refund is wanted: no tick for the rules."""
    understand("fee_refund", 0.5)
    chat = start("small_fee")
    chat.say("the late fee")
    chat.press("person")
    assert line(chat.view) == "Understood missed, Rules checked missed, With a person now"


@pytest.mark.parametrize(
    ("intent", "profile", "text", "kind"),
    [
        ("fee_refund", "two_fees", "refund my fee", "fee"),
        ("card_replacement", "small_fee", "I need a new card", "card_reason"),
        ("limit_increase", "small_fee", "raise my limit", "limit"),
    ],
)
def test_a_missing_detail(start, understand, intent, profile, text, kind):
    understand(intent)
    chat = start(profile)
    chat.say(text)
    assert chat.prompt["kind"] == kind
    assert line(chat.view) == "Understood done, Rules checked now, Your OK todo, Done todo"
    chat.press("person")
    assert line(chat.view) == "Understood done, Rules checked missed, With a person now"


@pytest.mark.parametrize(
    ("action", "last", "end"),
    [
        ("approve", "Decided done", "done"),
        ("decline", "Refused by a person ended", "refused by a person"),
    ],
)
def test_with_a_person(start, understand, reviewer, action, last, end):
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund the annual fee")
    assert line(chat.view) == f"{ALL_DONE}, With a person now"
    reason = "fee_correct" if action == "decline" else None
    reviewer.act(chat.requests[0].id, action, decline_reason=reason)
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert line(view) == f"{ALL_DONE}, With a person done, {last}"
    assert view["ending"] == {"title": "Fee refund", "text": end}


def test_two_requests_are_closed(start, understand, reviewer):
    understand("fee_refund")
    chat = start("small_fee")
    chat.say("someone stole my card details. Also raise my limit to 90,000")
    assert line(chat.view) == f"{ALL_DONE}, With a person now"
    reviewer.act(chat.requests[0].id, "close")
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert line(view).endswith("Closed by a person ended")
    assert view["ending"] == {
        "title": "New card and Higher credit limit",
        "text": "closed by a person",
    }


def test_refused_and_then_a_person(start, understand):
    understand("fee_refund")
    chat = start("old_fee")
    chat.say("refund the late fee")
    assert line(chat.view) == f"{ALL_DONE}, Refused ended"
    assert chat.view["ending"] == {"title": "Fee refund", "text": "refused"}
    assert "90 days" in chat.reply  # the whole answer is only in the chat
    chat.press("person")
    assert line(chat.view) == f"{ALL_DONE}, With a person now"


@pytest.mark.parametrize("profile", ["small_fee", "medium_fee"])
def test_stopped_by_the_customer(start, understand, profile):
    understand("fee_refund")
    chat = start(profile)
    chat.say("refund my fee")
    chat.press("no")
    assert line(chat.view) == f"{ALL_DONE}, Stopped by you ended"
    assert chat.view["ending"] == {"title": "Fee refund", "text": "stopped"}


def test_three_wrong_codes(start, understand):
    understand("fee_refund")
    chat = start("medium_fee")
    chat.say("refund the foreign transaction fee")
    wrong = "000000" if chat.prompt["demo_sms"] != "000000" else "111111"
    for _ in range(3):
        chat.press("code", wrong)
    assert line(chat.view) == f"{ALL_DONE}, With a person now"


def test_the_newest_request_counts_and_keeps_its_own_ending(start, understand, reviewer):
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund the annual fee")
    understand("card_replacement")
    chat.say("I lost my card")
    assert line(chat.view) == f"{ALL_DONE}, Your code now, Done todo"
    chat.press("code", chat.prompt["demo_sms"])
    ending = chat.view["ending"]
    # News about the older request comes last in the chat, but is not the end of the newest.
    reviewer.act(chat.requests[0].id, "decline", decline_reason="fee_correct")
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert view["ending"] == ending == {"title": "New card", "text": "done"}
    assert line(view).endswith("Done done")


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("I want a fee refund", "fee_refund"),
        ("I need a new card", "card_replacement"),
        ("I want a higher credit limit", "limit_increase"),
    ],
)
@pytest.mark.parametrize("profile", ["small_fee", "two_fees", "new_address"])
def test_quick_start_with_the_real_model(start, text, intent, profile):
    """Each button leads to the right request, or to the question about the right one."""
    chat = start(profile)
    assert intent_model.is_loaded()
    chat.say(text)
    request = chat.requests[0]
    if chat.prompt and chat.prompt["kind"] == "guess":
        assert request.fields["guess"]["request"] == intent
        chat.press("guess", "yes")
        request = chat.requests[0]
    assert request.intent == intent and chat.prompt["kind"] != "intent"


# ---------- new chats left ----------


@pytest.fixture
def ten(monkeypatch):
    clock = [1_000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(limits.sessions, "count", 10)
    return clock


def test_chats_left(client, customers, ten):
    body = {"customer_id": customers["small_fee"]}

    def left(address="testclient"):
        return client.get("/chats-left", headers={"cf-connecting-ip": address}).json()

    def new(address="testclient"):
        return client.post(
            "/sessions", json=body, headers={"cf-connecting-ip": address}
        ).status_code

    for _ in range(20):  # asking uses nothing up
        assert left() == {"left": 10, "of": 10, "minutes": None}
    for n in range(10):
        assert new() == 201
        assert left()["left"] == 9 - n
        ten[0] += 60  # one a minute
    assert left() == {"left": 0, "of": 10, "minutes": 50}
    assert new() == 429
    assert left("192.0.2.7")["left"] == 10 and new("192.0.2.7") == 201  # not shared

    ten[0] = 1_000.0 + 3_599
    assert left() == {"left": 0, "of": 10, "minutes": 1} and new() == 429
    ten[0] = 1_000.0 + 3_600
    assert left() == {"left": 1, "of": 10, "minutes": None}
    assert new() == 201 and new() == 429


def test_the_limit_per_day(client, customers, ten, monkeypatch, db_session):
    from sqlalchemy import func, select

    from app.models import DemoSession
    from app.service import now, timedelta

    since = now() - timedelta(days=1)
    query = select(func.count()).select_from(DemoSession).where(DemoSession.created_at > since)
    started = db_session.scalar(query)
    monkeypatch.setattr(limits, "SESSIONS_A_DAY", started + 2)
    body = {"customer_id": customers["small_fee"]}
    assert client.get("/chats-left").json() == {"left": 2, "of": 10, "minutes": None}
    assert [client.post("/sessions", json=body).status_code for _ in range(3)] == [201, 201, 429]
    full = client.get("/chats-left")
    assert full.json() == {"left": 0, "of": 10, "minutes": None}  # full for today
    assert "testclient" not in full.text


def test_an_old_request_does_not_break_the_queue(start, understand, reviewer):
    """Before policy 1.1 there was no "found". One such row must not hide all the others."""
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund the annual fee")
    number = chat.requests[0].id
    with Session(get_engine()) as db:
        request = db.get(ServiceRequest, number)
        request.fields = {k: v for k, v in request.fields.items() if k != "found"}
        db.commit()
    assert next(i for i in reviewer.queue() if i["id"] == number)["title"] == "Fee refund"
