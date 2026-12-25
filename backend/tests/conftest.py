import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, get_engine
from app.main import app
from app.models import Conversation, Customer, Message


def pytest_collection_modifyitems(config, items):
    """Skip tests marked `db` when no database is configured."""
    if get_settings().sqlalchemy_url:
        return
    skip = pytest.mark.skip(reason="DATABASE_URL is not set")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def client():
    with TestClient(app) as c:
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


@pytest.fixture
def two_customers(db_session):
    """Two throwaway customers; everything they own is deleted afterwards."""
    customers = [Customer(label=f"pytest customer {n}", is_placeholder=True) for n in (1, 2)]
    db_session.add_all(customers)
    db_session.commit()
    ids = [c.id for c in customers]
    yield ids
    db_session.rollback()
    conversation_ids = select(Conversation.id).where(Conversation.customer_id.in_(ids))
    db_session.execute(delete(Message).where(Message.conversation_id.in_(conversation_ids)))
    db_session.execute(delete(Conversation).where(Conversation.customer_id.in_(ids)))
    db_session.execute(delete(Customer).where(Customer.id.in_(ids)))
    db_session.commit()
