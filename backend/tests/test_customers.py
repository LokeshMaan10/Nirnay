import pytest
from sqlalchemy.exc import OperationalError

from app.db import get_db
from app.main import app


def test_database_down_gives_503_without_details(client):
    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception("could not connect to secret-host"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    response = client.get("/customers")

    assert response.status_code == 503
    assert response.json() == {"detail": "Service temporarily unavailable"}


@pytest.mark.db
def test_customers_are_listed_by_id_with_only_id_and_label(client, two_customers):
    response = client.get("/customers")

    assert response.status_code == 200
    body = response.json()
    assert all(set(row) == {"id", "label"} for row in body)
    ids = [row["id"] for row in body]
    assert ids == sorted(ids)
    labels = {row["id"]: row["label"] for row in body}
    assert [labels[i] for i in two_customers] == ["pytest customer 1", "pytest customer 2"]
