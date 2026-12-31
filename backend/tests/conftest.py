import os
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

# Before the app is loaded, and stronger than backend/.env: no test ever has a real key.
os.environ.update(GROQ_API_KEY="", LLM_READER="on", LLM_ANSWERS="on", LLM_A_DAY="80")

from app import limits, ml, reader, review
from app.config import get_settings
from app.db import get_db, get_engine
from app.main import app
from app.ml import attack
from app.ml import intent as intent_model
from app.models import AuditLog, Card, Customer, Fee, ServiceRequest
from app.profiles import PROFILES
from tests.groq import groq  # noqa: F401  a fixture for all tests


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Every real call of httpx fails. The test client does not use this way out."""

    def refuse(self, request):
        raise AssertionError("A test tried to use the internet")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    reader.forget_all()


def has_test_database() -> bool:
    """Only a database on this computer. The audit log refuses deletes, so test rows stay
    for ever and must never end up in Neon."""
    url = get_settings().sqlalchemy_url
    return bool(url) and urlsplit(url).hostname in ("localhost", "127.0.0.1")


def pytest_collection_modifyitems(config, items):
    if has_test_database():
        return
    skip = pytest.mark.skip(reason="DATABASE_URL is not a database on this computer")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def no_limits(monkeypatch):
    """All tests come from one address. The tests of the limits set their own."""
    for limit in (limits.messages, limits.sessions, limits.wrong_passwords):
        limit.clear()
    monkeypatch.setattr(limits, "SESSIONS_A_DAY", 10**9)
    monkeypatch.setattr(limits.sessions, "count", 10**9)
    monkeypatch.setattr(limits.messages, "count", 10**9)


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def client_without_db(client):
    """A client whose database dependency hands back nothing.

    For tests that must be rejected before the database is ever touched.
    """

    def no_db():
        yield None

    app.dependency_overrides[get_db] = no_db
    return client


@pytest.fixture
def db_session():
    with Session(get_engine(), expire_on_commit=False) as session:
        yield session


@pytest.fixture(scope="session")
def customers():
    """The invented demo customers: {profile: id}."""
    from scripts.seed_demo_customers import main

    main()
    with Session(get_engine()) as session:
        rows = session.scalars(select(Customer).where(Customer.profile.in_(PROFILES)))
        return {row.profile: row.id for row in rows}


@pytest.fixture
def understand(monkeypatch):
    """Replace the intent model by a fixed answer, so a test is about the rules only."""

    def fixed(intent: str, confidence: float = 0.95):
        sure = intent == "other" or confidence >= 0.7
        result = intent_model.IntentResult(True, intent, confidence, sure)
        monkeypatch.setattr(intent_model, "classify", lambda text: result)

    return fixed


JUST_JOINED = {
    "credit_limit": 50_000,
    "status": "active",
    "fee": "none",
    "amount": None,
    "charged": None,
    "refunded": 0,
    "address_changed": 0,
    "new_cards": 0,
    "money": "new",
}


class Chat:
    """A visitor who talks to the real API."""

    def __init__(self, client, customer_id=None, chosen=None):
        self.client = client
        body = {"custom": chosen} if chosen else {"customer_id": customer_id}
        response = client.post("/sessions", json=body)
        assert response.status_code == 201, response.text
        self.view = response.json()
        self.id = self.view["session_id"]

    def post(self, client_id=None, **body):
        body = {"session_id": self.id, "client_id": client_id or str(uuid.uuid4()), **body}
        return self.client.post("/chat", json=body)

    def send(self, **body):
        response = self.post(**body)
        assert response.status_code == 200, response.text
        self.view = response.json()
        return self.view

    def say(self, text):
        return self.send(text=text)

    def press(self, action, value=""):
        """Like the page: a value is looked up in the buttons that are shown."""
        if not value and action in ("person", "fee"):
            value = next(b["value"] for b in self.prompt["buttons"] if b["action"] == action)
        return self.send(button={"action": action, "value": value})

    def extra(self, label):
        """Press a button of the extra question: chat.extra("Yes") or chat.extra("Skip")."""
        buttons = self.view["extra"]["buttons"]
        value = next(b["value"] for b in buttons if b["label"] == label)
        return self.send(button={"action": "extra", "value": value})

    def skip_questions(self):
        while self.view["extra"]:
            self.extra("Skip")

    @property
    def prompt(self):
        return self.view["prompt"]

    @property
    def reply(self):
        return self.view["messages"][-1]["text"]

    def _rows(self, query):
        with Session(get_engine()) as session:
            return session.scalars(query).all()

    @property
    def requests(self):
        query = select(ServiceRequest).where(ServiceRequest.session_id == uuid.UUID(self.id))
        return self._rows(query.order_by(ServiceRequest.id))

    @property
    def audit(self):
        query = select(AuditLog).where(AuditLog.session_id == uuid.UUID(self.id))
        return self._rows(query.order_by(AuditLog.id))

    @property
    def steps(self):
        return [(row.actor, row.next_step, row.outcome, row.reason) for row in self.audit]

    @property
    def card(self):
        return self._rows(select(Card).where(Card.session_id == uuid.UUID(self.id)))[0]

    @property
    def fees(self):
        return self._rows(select(Fee).where(Fee.card_id == self.card.id).order_by(Fee.id))

    @contextmanager
    def change(self):
        """Prepare a special situation: with chat.change() as (card, fees): ..."""
        with Session(get_engine()) as session:
            card = session.scalar(select(Card).where(Card.session_id == uuid.UUID(self.id)))
            fees = session.scalars(select(Fee).where(Fee.card_id == card.id).order_by(Fee.id))
            yield card, fees.all()
            session.commit()


@pytest.fixture
def start(client, customers):
    if not (intent_model.is_loaded() and attack.is_loaded()):
        ml.load_models()
    return lambda profile: Chat(client, customers[profile])


@pytest.fixture
def build(client, customers):
    """Start a chat as a built customer: build(fee="late fee", amount=300, charged=5)."""
    if not (intent_model.is_loaded() and attack.is_loaded()):
        ml.load_models()
    return lambda **chosen: Chat(client, chosen={**JUST_JOINED, **chosen})


PASSWORD, SECRET = "invented-password", "invented-secret"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "reviewer_password", PASSWORD)
    monkeypatch.setattr(get_settings(), "session_secret", SECRET)


class Reviewer:
    def __init__(self, client):
        self.client = client
        self.headers = {"Authorization": f"Bearer {review.make_token()}"}

    def queue(self):
        return self.client.get("/review/queue", headers=self.headers).json()

    def open(self, request_id):
        return self.client.get(f"/review/requests/{request_id}", headers=self.headers).json()

    def act(self, request_id, action, note="checked", decline_reason=None):
        body = {"action": action, "note": note, "decline_reason": decline_reason}
        url = f"/review/requests/{request_id}"
        return self.client.post(url, json=body, headers=self.headers)

    def chat(self, request_id, action="take_over"):
        url = f"/review/requests/{request_id}/chat"
        return self.client.post(url, json={"action": action}, headers=self.headers)

    def write(self, request_id, text, client_id=None):
        body = {"text": text, "client_id": client_id or str(uuid.uuid4())}
        url = f"/review/requests/{request_id}/messages"
        return self.client.post(url, json=body, headers=self.headers)


@pytest.fixture
def reviewer(client, on):
    return Reviewer(client)
