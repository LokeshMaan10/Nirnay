"""Input checks and technical behaviour of the chat API. The policy is in test_policy_in_chat."""

import uuid

import pytest
from sqlalchemy.exc import DataError, OperationalError

from app import limits, service
from app.db import get_db
from app.main import app
from app.ml import intent as intent_model

IDS = {"session_id": str(uuid.uuid4()), "client_id": str(uuid.uuid4())}
YES = {"action": "yes"}

# --- no database needed -------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {**IDS, "text": ""},
        {**IDS, "text": "   "},
        {**IDS, "text": "x" * 2001},
        {**IDS, "text": "a\x00b"},
        {**IDS, "button": {"action": "fee", "value": "\x00"}},
        {**IDS, "button": {"action": "fee", "value": "1" * 41}},
        {**IDS, "button": {"action": "approve"}},
        {**IDS, "text": "yes", "button": YES},  # both
        {**IDS},  # neither
        {"client_id": IDS["client_id"], "text": "hello"},
        {"session_id": IDS["session_id"], "text": "hello"},
        {**IDS, "session_id": "1", "text": "hello"},
    ],
)
def test_bad_input_is_rejected_with_422(client_without_db, body):
    assert client_without_db.post("/chat", json=body).status_code == 422


@pytest.mark.parametrize("customer_id", [0, -1, 2_147_483_648, 10**30, "x", None])
def test_impossible_customer_id_is_rejected_with_422(client_without_db, customer_id):
    response = client_without_db.post("/sessions", json={"customer_id": customer_id})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("error", "code", "detail"),
    [
        (OperationalError, 503, "Service temporarily unavailable"),
        (DataError, 500, "Something went wrong"),
    ],
)
def test_database_errors_give_plain_json_without_details(client, error, code, detail):
    def broken_db():
        raise error("SELECT 1", {}, Exception("postgresql://user:hunter2@secret-host/db"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    response = client.post("/chat", json={**IDS, "text": "hello"})
    assert (response.status_code, response.json()) == (code, {"detail": detail})


def test_limit_counts_in_a_window(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: clock[0])
    limit = limits.Limit(2, 60)
    limit.check("a")
    limit.check("a")
    with pytest.raises(limits.HTTPException):
        limit.check("a")
    limit.check("b")  # another address
    clock[0] = 60.0
    limit.check("a")


# --- real database ------------------------------------------------------------


@pytest.mark.db
def test_unknown_customer_or_session_is_404(client, customers):
    assert client.post("/sessions", json={"customer_id": 2_147_483_647}).status_code == 404
    assert client.post("/chat", json={**IDS, "text": "hello"}).status_code == 404
    assert client.get(f"/sessions/{uuid.uuid4()}").status_code == 404


@pytest.mark.db
def test_every_visitor_gets_a_private_copy(start, understand):
    understand("fee_refund")
    first, second = start("small_fee"), start("small_fee")
    assert first.id != second.id
    first.say("refund my fee")
    first.press("yes")
    assert first.fees[0].refunded_on is not None
    assert second.fees[0].refunded_on is None
    second.say("refund my fee")
    assert second.prompt["kind"] == "confirm"


@pytest.mark.db
def test_sending_the_same_message_again_saves_it_once(start, understand):
    understand("other")
    chat, body = start("small_fee"), {"client_id": str(uuid.uuid4()), "text": "hello"}
    first, again = chat.post(**body), chat.post(**body)
    assert again.json() == first.json()
    assert len(again.json()["messages"]) == 2
    assert len(chat.requests) == 1


@pytest.mark.db
def test_the_answer_with_the_code_can_be_fetched_again(start, understand):
    understand("card_replacement")
    chat, body = start("small_fee"), {"client_id": str(uuid.uuid4()), "text": "I lost my card"}
    code = chat.post(**body).json()["prompt"]["demo_sms"]
    assert chat.post(**body).json()["prompt"]["demo_sms"] == code
    assert chat.client.get(f"/sessions/{chat.id}").json()["prompt"]["demo_sms"] == code


@pytest.mark.db
def test_without_the_intent_model_the_types_are_offered(start, monkeypatch):
    chat = start("small_fee")
    monkeypatch.setattr(intent_model, "_model", None)
    chat.say("Please help me with this")
    assert chat.prompt["kind"] == "intent"
    chat.press("intent", "fee_refund")
    assert chat.prompt["kind"] == "confirm"
    assert chat.audit[0].model_versions["intent"] is None


@pytest.mark.db
def test_buttons_are_checked_again_by_the_server(start, understand):
    understand("fee_refund")
    chat, other = start("two_fees"), start("two_fees")
    chat.say("refund my fee")
    before = chat.steps
    for button in (
        {"action": "fee", "value": str(other.fees[0].id)},  # somebody else's fee
        {"action": "fee", "value": "abc"},
        YES,  # nothing to confirm yet
        {"action": "code", "value": "123456"},
        {"action": "intent", "value": "limit_increase"},
        {"action": "person", "value": "1"},
    ):
        assert chat.post(button=button).status_code == 409, button
    assert chat.steps == before
    assert other.fees[0].refunded_on is None


@pytest.mark.db
def test_a_failure_saves_nothing_but_an_audit_row(start, understand, monkeypatch):
    understand("fee_refund")
    chat = start("small_fee")
    chat.say("refund my fee")
    messages = len(chat.view["messages"])

    real = service.say

    def broken(db, session, role, text, client_id=None):
        if role == "assistant":  # by now the fee is marked as refunded
            raise RuntimeError("secret detail")
        real(db, session, role, text, client_id)

    monkeypatch.setattr(service, "say", broken)
    response = chat.post(button=YES)
    monkeypatch.setattr(service, "say", real)

    assert response.status_code == 500 and "secret" not in response.text
    assert chat.fees[0].refunded_on is None
    assert len(chat.client.get(f"/sessions/{chat.id}").json()["messages"]) == messages
    last = chat.audit[-1]
    assert (last.outcome, last.input) == ("failed", {"error": "RuntimeError"})
    chat.press("yes")  # and it still works afterwards
    assert chat.fees[0].refunded_on is not None


@pytest.mark.db
def test_limits_for_a_public_site(client, customers, monkeypatch):
    body = {"customer_id": customers["small_fee"]}
    monkeypatch.setattr(limits.sessions, "count", 10)
    codes = [client.post("/sessions", json=body).status_code for _ in range(11)]
    assert codes == [201] * 10 + [429]
    other = {"cf-connecting-ip": "192.0.2.1"}
    assert client.post("/sessions", json=body, headers=other).status_code == 201

    monkeypatch.setattr(limits.messages, "count", 30)
    codes = [client.post("/chat", json={**IDS, "text": "x"}).status_code for _ in range(31)]
    assert codes == [404] * 30 + [429]

    monkeypatch.setattr(limits, "SESSIONS_A_DAY", 1)
    other = {"cf-connecting-ip": "192.0.2.2"}
    assert client.post("/sessions", json=body, headers=other).status_code == 429


@pytest.mark.db
def test_health_and_old_customers(client, db_session, customers):
    from app.models import Customer

    old = Customer(label="Placeholder customer 1", is_placeholder=True)
    db_session.add(old)
    db_session.commit()
    listed = client.get("/customers").json()
    assert len(listed) == 8 and old.id not in [row["id"] for row in listed]
    assert client.post("/sessions", json={"customer_id": old.id}).status_code == 404
    db_session.delete(old)
    db_session.commit()
    assert client.get("/health").json()["db"] == "ok"
