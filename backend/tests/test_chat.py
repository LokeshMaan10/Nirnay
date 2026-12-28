import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DataError, OperationalError

from app.db import get_db
from app.main import app
from app.models import Conversation, Message
from app.routers.chat import FIXED_REPLY

# --- no database needed -------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   ", "x" * 2001, "a\x00b"])
def test_bad_text_is_rejected_with_422(client_without_db, text):
    response = client_without_db.post("/chat", json={"customer_id": 1, "text": text})
    assert response.status_code == 422


def test_text_of_exactly_2000_characters_passes_validation(client_without_db):
    # With no database the handler then fails, but not with a 422.
    with pytest.raises(AttributeError):
        client_without_db.post("/chat", json={"customer_id": 1, "text": "x" * 2000})


def test_missing_customer_id_is_rejected_with_422(client_without_db):
    assert client_without_db.post("/chat", json={"text": "hello"}).status_code == 422


@pytest.mark.parametrize("customer_id", [0, -1, 2_147_483_648, 10**30])
def test_impossible_customer_id_is_rejected_with_422(client_without_db, customer_id):
    body = {"customer_id": customer_id, "text": "hello"}
    assert client_without_db.post("/chat", json=body).status_code == 422


def test_other_database_errors_give_plain_json_without_details(client):
    def broken_db():
        raise DataError("INSERT secret", {}, Exception("secret-host"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    response = client.post("/chat", json={"customer_id": 1, "text": "hello"})
    assert (response.status_code, response.json()) == (500, {"detail": "Something went wrong"})


def test_database_down_gives_503_without_details(client):
    secret = "postgresql://user:hunter2@secret-host.example/db"

    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception(f"could not connect to {secret}"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    response = client.post("/chat", json={"customer_id": 1, "text": "hello"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Service temporarily unavailable"}
    assert "secret-host" not in response.text
    assert "hunter2" not in response.text


# --- real database ------------------------------------------------------------


@pytest.mark.db
def test_chat_saves_both_rows(client, db_session, two_customers):
    customer_id = two_customers[0]
    response = client.post("/chat", json={"customer_id": customer_id, "text": "  hello  "})

    assert response.status_code == 201
    body = response.json()
    assert body["reply"] == FIXED_REPLY

    conversation_id = uuid.UUID(body["conversation_id"])
    conversation = db_session.get(Conversation, conversation_id)
    assert conversation is not None
    assert conversation.customer_id == customer_id

    rows = db_session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    ).all()
    assert [(m.role, m.text) for m in rows] == [
        ("customer", "hello"),  # whitespace trimmed
        ("assistant", FIXED_REPLY),
    ]
    assert rows[0].id == body["message_id"]


@pytest.mark.db
def test_second_message_joins_the_same_conversation(client, db_session, two_customers):
    customer_id = two_customers[0]
    first = client.post("/chat", json={"customer_id": customer_id, "text": "one"}).json()
    second = client.post(
        "/chat",
        json={
            "customer_id": customer_id,
            "conversation_id": first["conversation_id"],
            "text": "two",
        },
    )

    assert second.status_code == 201
    assert second.json()["conversation_id"] == first["conversation_id"]
    rows = db_session.scalars(
        select(Message).where(Message.conversation_id == uuid.UUID(first["conversation_id"]))
    ).all()
    assert len(rows) == 4


@pytest.mark.db
def test_unknown_customer_is_404(client):
    response = client.post("/chat", json={"customer_id": 2_000_000_000, "text": "hello"})
    assert response.status_code == 404


@pytest.mark.db
def test_unknown_conversation_is_404(client, two_customers):
    response = client.post(
        "/chat",
        json={
            "customer_id": two_customers[0],
            "conversation_id": str(uuid.uuid4()),
            "text": "hello",
        },
    )
    assert response.status_code == 404


@pytest.mark.db
def test_another_customers_conversation_is_404_and_saves_nothing(client, db_session, two_customers):
    owner, intruder = two_customers
    conversation_id = client.post("/chat", json={"customer_id": owner, "text": "mine"}).json()[
        "conversation_id"
    ]

    response = client.post(
        "/chat",
        json={"customer_id": intruder, "conversation_id": conversation_id, "text": "sneaky"},
    )

    assert response.status_code == 404
    rows = db_session.scalars(
        select(Message).where(Message.conversation_id == uuid.UUID(conversation_id))
    ).all()
    assert len(rows) == 2


@pytest.mark.db
def test_sending_the_same_message_again_saves_it_once(client, db_session, two_customers):
    body = {"customer_id": two_customers[0], "text": "hello", "client_id": str(uuid.uuid4())}
    first, again = (client.post("/chat", json=body) for _ in range(2))
    assert again.json() == first.json()
    conversation_id = uuid.UUID(first.json()["conversation_id"])
    rows = db_session.scalars(select(Message).where(Message.conversation_id == conversation_id))
    assert len(rows.all()) == 2
