import pytest


def test_health_is_200_with_expected_keys(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] in ("ok", "down")
    assert set(body) == {"status", "db", "models", "reader", "agent"}
    assert body["models"] == dict.fromkeys(("intent", "risk", "attack", "search"), "ok")
    assert body["reader"] == "off"  # no test has a key


@pytest.mark.db
def test_health_reports_database_ok(client):
    assert client.get("/health").json()["db"] == "ok"


def test_docs_list_both_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/health" in paths
    assert "/chat" in paths
