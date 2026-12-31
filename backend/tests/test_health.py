import pytest

from app.routers import health


def test_health_is_200_with_expected_keys(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] in ("ok", "down")
    assert set(body) == {"status", "db", "models", "reader", "answers", "agent", "memory_mb"}
    assert body["models"] == dict.fromkeys(("intent", "risk", "attack", "search"), "ok")
    assert body["reader"] == body["answers"] == "off"  # no test has a key


@pytest.mark.db
def test_health_reports_database_ok(client):
    assert client.get("/health").json()["db"] == "ok"


def test_docs_list_both_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/health" in paths
    assert "/chat" in paths


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Name:\tpython\nVmHWM:\t  405504 kB\nVmRSS:\t  382976 kB\n", {"now": 374, "peak": 396}),
        ("VmRSS:\t  382976 kB\n", {"now": 374}),
        ("VmRSS:\tunknown\n", {}),
        (None, {}),
    ],
)
def test_memory(tmp_path, monkeypatch, text, expected):
    file = tmp_path / "status"
    if text is not None:
        file.write_text(text)
    monkeypatch.setattr(health, "PROCESS", file)
    assert health.memory_mb() == expected
