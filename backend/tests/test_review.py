"""The reviewer page: sign in, queue, and every kind of decision."""

import threading
import uuid

import pytest
from sqlalchemy.orm import Session

from app import limits, review, service
from app.config import get_settings
from app.db import get_engine

PASSWORD, SECRET = "invented-password", "invented-secret"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "reviewer_password", PASSWORD)
    monkeypatch.setattr(get_settings(), "session_secret", SECRET)


# ---------- signing in, no database needed ----------


@pytest.mark.parametrize("missing", ["reviewer_password", "session_secret"])
def test_the_page_is_off_without_both_values(client_without_db, on, monkeypatch, missing):
    monkeypatch.setattr(get_settings(), missing, " ")
    login = client_without_db.post("/review/login", json={"password": PASSWORD})
    assert login.status_code == 503
    headers = {"Authorization": f"Bearer {review.make_token()}"}
    assert client_without_db.get("/review/queue", headers=headers).status_code == 503


def test_token_needs_the_right_signature_and_time(client_without_db, on, monkeypatch):
    response = client_without_db.post("/review/login", json={"password": PASSWORD})
    token = response.json()["token"]
    assert review.is_token(token)
    expires, signature = token.split(".")
    for bad in ("", ".", "x", expires, f"{int(expires) + 1}.{signature}", f"{expires}.é"):
        assert not review.is_token(bad)
        headers = {"Authorization": f"Bearer {bad}".encode()}
        assert client_without_db.get("/review/queue", headers=headers).status_code == 401
    assert client_without_db.get("/review/queue").status_code == 401
    assert client_without_db.post("/review/requests/1", json={}).status_code == 401
    now = review.time.time()
    monkeypatch.setattr(review.time, "time", lambda: now + review.TOKEN_SECONDS + 1)
    assert not review.is_token(token)


def test_five_wrong_passwords_a_minute(client_without_db, on, monkeypatch):
    def login(password, address="a"):
        headers = {"cf-connecting-ip": address}
        body = {"password": password}
        return client_without_db.post("/review/login", json=body, headers=headers).status_code

    clock = [0.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: clock[0])
    assert [login("wrong", str(n)) for n in range(6)] == [401] * 5 + [429]
    assert login(PASSWORD) == 429
    clock[0] = 61.0
    assert login(PASSWORD) == 200


# ---------- real database ----------


class Reviewer:
    def __init__(self, client):
        self.client = client
        self.headers = {"Authorization": f"Bearer {review.make_token()}"}

    def queue(self):
        return self.client.get("/review/queue", headers=self.headers).json()

    def open(self, request_id):
        return self.client.get(f"/review/requests/{request_id}", headers=self.headers).json()

    def act(self, request_id, action, note="checked"):
        body = {"action": action, "note": note}
        url = f"/review/requests/{request_id}"
        return self.client.post(url, json=body, headers=self.headers)


@pytest.fixture
def reviewer(client, on):
    return Reviewer(client)


@pytest.mark.db
def test_queue_order(start, understand, reviewer):
    def ask(intent, profile, text):
        understand(intent)
        chat = start(profile)
        chat.say(text)
        return chat.requests[0].id

    large_fee = ask("fee_refund", "large_fee", "refund my annual fee")
    low_risk = ask("limit_increase", "small_fee", "raise my limit to 90,000")
    high_risk = ask("limit_increase", "new_address", "raise my limit to 90,000")
    compromised = ask("card_replacement", "small_fee", "someone stole my card details")
    mine = [large_fee, low_risk, high_risk, compromised]
    items = [item for item in reviewer.queue() if item["id"] in mine]
    assert [item["id"] for item in items] == [compromised, high_risk, large_fee, low_risk]
    assert [item["band"] for item in items] == [None, "High", None, "Low"]


@pytest.mark.db
def test_approving_a_large_fee_starts_the_wait(start, understand, reviewer):
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund my annual fee")
    request_id = chat.requests[0].id
    before = reviewer.open(request_id)
    assert before["buttons"] == ["approve", "decline"] and "4,500" in before["action"]
    assert before["risk"] is None

    after = reviewer.act(request_id, "approve", "known customer").json()
    assert (after["outcome"], after["buttons"]) == ("approved", [])
    assert chat.fees[0].refunded_on == service.now().date()
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert "A person approved" in view["messages"][-1]["text"]
    assert view["waiting_for_person"] == []
    assert chat.steps[-1] == ("reviewer", "act", "approved", "reviewer_approved")
    assert after["audit"][-1]["note"] == "known customer"

    with chat.change() as (card, _):  # another fee: now inside the 12 months
        new = service.Fee(card_id=card.id, kind="late fee", amount=100)
        new.charged_on = service.now().date()
        Session.object_session(card).add(new)
    chat.say("refund the late fee of 100")
    assert chat.requests[1].reason == "fee_recent_refund"


@pytest.mark.db
def test_limit_increase_shows_band_and_reasons_only(start, understand, reviewer):
    understand("limit_increase")
    chat = start("new_address")
    chat.say("raise my limit to 90,000")
    request_id = chat.requests[0].id
    body = reviewer.open(request_id)
    assert body["risk"]["band"] == "High" and body["risk"]["raises"]
    assert body["support_line"] == review.SUPPORT_LINE
    assert "probab" not in str(body).lower() and "0.27" not in str(body)
    reviewer.act(request_id, "approve")
    assert chat.card.credit_limit == 90_000


@pytest.mark.db
def test_approving_a_new_card(start, understand, reviewer):
    understand("card_replacement")
    chat = start("small_fee")
    chat.say("someone stole my card details")
    assert reviewer.act(chat.requests[0].id, "approve").status_code == 200
    assert chat.card.replaced_on == [service.now().date()]


@pytest.mark.db
def test_declining_changes_nothing_and_is_final(start, understand, reviewer):
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund my annual fee")
    request_id = chat.requests[0].id
    assert reviewer.act(request_id, "decline").json()["outcome"] == "declined"
    assert chat.fees[0].refunded_on is None
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert view["prompt"] is None  # a person has decided: no second "Ask a person"
    again = reviewer.act(request_id, "approve")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Someone has already handled this request",
    )


@pytest.mark.db
def test_unclear_requests_can_only_be_closed(start, understand, reviewer):
    understand("other")
    chat = start("small_fee")
    chat.say("good morning")
    chat.press("person")
    request_id = chat.requests[0].id
    assert reviewer.open(request_id)["buttons"] == ["close"]
    assert reviewer.act(request_id, "approve").status_code == 409
    assert reviewer.act(request_id, "close").json()["outcome"] == "closed"


@pytest.mark.db
def test_two_requests_show_both_and_can_only_be_closed(start, understand, reviewer):
    understand("fee_refund")
    chat = start("new_address")
    chat.say("someone stole my card details. Also raise my limit to 90,000")
    request_id = chat.requests[0].id
    item = next(i for i in reviewer.queue() if i["id"] == request_id)
    assert item["title"] == "New card and Higher credit limit" and item["band"] == "High"
    body = reviewer.open(request_id)
    assert body["why"] == "The customer asked for more than one thing."
    assert body["buttons"] == ["close"] and body["risk"]["band"] == "High"
    assert reviewer.act(request_id, "approve").status_code == 409
    assert reviewer.act(request_id, "close").status_code == 200
    view = chat.client.get(f"/sessions/{chat.id}").json()
    assert "one request at a time" in view["messages"][-1]["text"]
    assert chat.card.replaced_on == [] and chat.card.credit_limit == 40_000


@pytest.mark.db
def test_a_note_is_required(start, understand, reviewer):
    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund my annual fee")
    assert reviewer.act(chat.requests[0].id, "approve", "  ").status_code == 422
    assert reviewer.act(2**70, "approve").status_code == 404
    assert reviewer.act(2_000_000_000, "approve").status_code == 404


@pytest.mark.db
def test_approving_checks_that_it_is_still_possible(start, understand, reviewer):
    understand("fee_refund")
    chat = start("large_fee")
    for _ in range(2):  # the same request twice
        chat.say("refund my annual fee")
    first, second = (r.id for r in chat.requests)
    assert reviewer.act(first, "approve").status_code == 200
    assert reviewer.open(second)["obstacle"] == "This fee has already been refunded"
    assert reviewer.act(second, "approve").status_code == 409
    assert reviewer.act(second, "decline").status_code == 200

    understand("card_replacement")
    chat = start("new_address")
    for _ in range(2):
        chat.say("I lost my card")
    first, second = (r.id for r in chat.requests)
    assert reviewer.act(first, "approve").status_code == 200
    assert reviewer.act(second, "approve").status_code == 409

    understand("limit_increase")
    chat = start("small_fee")
    chat.say("raise my limit to 90,000")
    chat.say("raise my limit to 80,000")
    first, second = (r.id for r in chat.requests)
    assert reviewer.act(first, "approve").status_code == 200
    assert reviewer.act(second, "approve").status_code == 409
    assert chat.card.credit_limit == 90_000


@pytest.mark.db
def test_reviewer_and_customer_at_the_same_moment(start, understand, reviewer):
    """The reviewer refunds one fee while the customer says yes to another one."""
    understand("fee_refund")
    chat = start("two_fees")
    with chat.change() as (_, fees):
        fees[1].amount = 4_500  # goes to a human
    chat.say("refund the cash withdrawal fee")
    chat.say("refund the late fee")
    waiting = chat.requests[0].id
    session_id = uuid.UUID(chat.id)

    def customer():
        with Session(get_engine()) as db:
            service.handle(db, session_id, uuid.uuid4(), button=service.Button("yes"))
            db.commit()

    with Session(get_engine()) as db:
        review.act(db, waiting, "approve", "checked")  # not committed yet
        thread = threading.Thread(target=customer)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive()
        db.commit()
    thread.join(timeout=10)
    assert [fee.refunded_on is not None for fee in chat.fees] == [False, True]
    assert chat.requests[1].reason == "fee_recent_refund"
